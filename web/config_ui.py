import asyncio
import concurrent.futures
import gettext
import hmac
import html
import json
import logging
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Callable
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import aiohttp
import discord
import pycountry
from dotenv import dotenv_values

from main import (
    channel_groups_from_ui, channel_settings_from_data, glossary_from_ui,
    read_private_translation_settings, single_channels_from_ui,
)


WEB_ROOT = Path(__file__).resolve().parent
ROOT = WEB_ROOT.parent
ENV_PATH = ROOT / ".env"
HTML_PATH = WEB_ROOT / "config_ui.html"
I18N_PATH = WEB_ROOT / "i18n.js"
LOGO_PATH = WEB_ROOT / "Translate.jpg"
MAX_BODY = 64 * 1024
SERVER_ACCESS_FILENAME = "admin_web_server_users.json"
PRIVATE_TRANSLATION_USERS_FILENAME = "private_translation_users.json"
OAUTH_STATE_TTL_SECONDS = 600
ADMIN_SESSION_TTL_SECONDS = 8 * 60 * 60
MAX_PENDING_OAUTH_STATES = 256
OAUTH_STATE_COOKIE = "translator_oauth_state"
ADMIN_SESSION_COOKIE = "translator_admin_session"
DISCORD_OAUTH_SETTINGS = (
    "DISCORD_OAUTH_CLIENT_ID",
    "DISCORD_OAUTH_CLIENT_SECRET",
    "DISCORD_OAUTH_REDIRECT_URI",
    "ADMIN_WEB_OWNER_ID",
)
POPULAR_LANGUAGE_CODES = (
    "en", "zh", "hi", "es", "fr", "ar", "bn", "pt", "ru", "ur",
    "id", "de", "ja", "mr", "te", "tr", "ta", "vi", "ko", "it",
    "fa", "th", "gu", "pl", "uk", "nl", "ro", "sw", "pa", "yue", "el",
)


def read_settings(path: Path) -> dict[str, str]:
    return {key: value or "" for key, value in dotenv_values(path).items()}


def effective_web_settings(path: Path) -> dict[str, str]:
    settings = read_settings(path)
    for key in (*DISCORD_OAUTH_SETTINGS, "ADMIN_WEB_HOST", "ADMIN_WEB_PORT", "PRIVATE_TRANSLATION_ENABLED"):
        if key in os.environ:
            settings[key] = os.environ[key]
    return settings


def normalize_admin_web_users(users: object, owner_id: str) -> dict[str, str]:
    if not isinstance(users, list):
        raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
    normalized: dict[str, str] = {}
    for entry in users:
        if not isinstance(entry, dict):
            raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
        raw_id = entry.get("id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
            raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
        user_id = str(raw_id)
        if not user_id.isascii() or not user_id.isdecimal() or len(user_id) > 20 or int(user_id) <= 0:
            raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
        user_id = str(int(user_id))
        if user_id == owner_id:
            raise ValueError("Die Hauptadmin-ID ist festgelegt und kann hier nicht hinzugefügt werden.")
        if user_id in normalized:
            raise ValueError("Die Nutzerliste enthält eine Discord-Benutzer-ID mehrfach.")
        name = entry.get("name", "")
        if not isinstance(name, str) or len(name.strip()) > 80:
            raise ValueError("Die Bezeichnung muss höchstens 80 Zeichen lang sein.")
        normalized[user_id] = name.strip()
    return normalized


def valid_discord_id(value: object) -> bool:
    return (
        isinstance(value, str) and value.isascii() and value.isdecimal()
        and len(value) <= 20 and int(value) > 0 and str(int(value)) == value
    )


def read_server_access(path: Path, owner_id: str) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Die gespeicherten Server-Zugriffe sind ungültig.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("servers"), dict):
        raise ValueError("Die gespeicherten Server-Zugriffe sind ungültig.")
    result = {}
    for server_id, users in data["servers"].items():
        if not valid_discord_id(server_id):
            raise ValueError("Die gespeicherten Server-Zugriffe sind ungültig.")
        result[server_id] = normalize_admin_web_users(users, owner_id)
    return result


def save_server_access(path: Path, access: dict[str, dict[str, str]]) -> None:
    data = {"servers": {
        server_id: [{"id": user_id, "name": name} for user_id, name in sorted(
            users.items(), key=lambda entry: int(entry[0])
        )]
        for server_id, users in access.items()
    }}
    atomic_write_json(path, data, ".translator-server-users-")


def atomic_write_json(path: Path, data: object, prefix: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=prefix, dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def safe_discord_error_code(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return None
    code = payload.get("error")
    if (
        not isinstance(code, str)
        or not code
        or len(code) > 64
        or not code.isascii()
        or not code.replace("_", "").replace("-", "").isalnum()
    ):
        return None
    return code


async def discord_oauth_user(
    code: str,
    *,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict[str, str]:
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as http:
            async with http.post(
                "https://discord.com/api/oauth2/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            ) as response:
                if response.status != 200:
                    try:
                        error_payload = await response.json(content_type=None)
                    except (aiohttp.ClientError, ValueError):
                        error_payload = None
                    error_code = safe_discord_error_code(error_payload)
                    detail = f"HTTP {response.status}"
                    if error_code is not None:
                        detail += f", {error_code}"
                    raise RuntimeError(
                        f"Discord OAuth token exchange failed ({detail})."
                    )
                token_result = await response.json()

            token_type = token_result.get("token_type") if isinstance(token_result, dict) else None
            if (
                not isinstance(token_result, dict)
                or not isinstance(token_result.get("access_token"), str)
                or not token_result["access_token"]
                or not isinstance(token_type, str)
                or token_type.casefold() != "bearer"
            ):
                raise RuntimeError("Discord OAuth returned an invalid token response.")

            async with http.get(
                "https://discord.com/api/users/@me",
                headers={"Authorization": f"Bearer {token_result['access_token']}"},
            ) as response:
                if response.status != 200:
                    raise RuntimeError(
                        f"Could not identify the Discord OAuth user (HTTP {response.status})."
                    )
                user_result = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        raise RuntimeError("Could not complete the Discord OAuth request.") from exc

    if not isinstance(user_result, dict):
        raise RuntimeError("Discord OAuth returned an invalid user response.")
    user_id = user_result.get("id")
    if isinstance(user_id, bool) or not isinstance(user_id, (str, int)):
        raise RuntimeError("Discord OAuth returned an invalid user ID.")
    user_id = str(user_id)
    if not user_id.isascii() or not user_id.isdecimal():
        raise RuntimeError("Discord OAuth returned an invalid user ID.")
    display_name = user_result.get("global_name") or user_result.get("username")
    if not isinstance(display_name, str) or not display_name.strip():
        display_name = user_id
    return {"id": str(int(user_id)), "name": display_name.strip()}


async def discord_username(user_id: str, token: str) -> str:
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as http:
            async with http.get(
                f"https://discord.com/api/v10/users/{user_id}",
                headers={"Authorization": f"Bot {token}"},
                allow_redirects=False,
            ) as response:
                if response.status == 404:
                    raise LookupError("Discord user not found.")
                if response.status == 429:
                    raise RuntimeError("Discord is rate limiting user lookups. Please try again later.")
                if response.status != 200:
                    logging.warning("Discord user lookup failed with HTTP %s.", response.status)
                    raise RuntimeError("Could not look up the Discord user. Please try again later.")
                user = await response.json()
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        raise RuntimeError("Could not look up the Discord user. Please try again later.") from exc
    if (
        not isinstance(user, dict) or user.get("id") != user_id
        or not isinstance(user.get("username"), str) or not user["username"].strip()
        or len(user["username"].strip()) > 80
    ):
        raise RuntimeError("Discord returned an invalid user response.")
    return user["username"].strip()


def configuration_data(channels_path: Path) -> dict:
    if channels_path.exists():
        try:
            data = json.loads(channels_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Die gespeicherte Channel-Konfiguration ist ungültig.") from exc
        channel_settings_from_data(data)
        return data
    return {"servers": {}}


def save_configuration(channels_path: Path, data: dict) -> None:
    channel_settings_from_data(data)
    atomic_write_json(channels_path, data, ".translator-channels-")


def available_languages() -> list[dict]:
    translations = {
        locale: gettext.translation(
            "iso639-3", pycountry.LOCALES_DIR, languages=[locale], fallback=True,
        )
        for locale in ("de", "ru")
    }
    languages = []
    for code in POPULAR_LANGUAGE_CODES:
        language = pycountry.languages.get(**{"alpha_2" if len(code) == 2 else "alpha_3": code})
        if language is None:
            raise ValueError(f"Unknown language code: {code}")
        names = {"en": language.name}
        names.update({locale: translation.gettext(language.name)
                      for locale, translation in translations.items()})
        if code == "el":
            names = {"en": "Greek", "de": "Griechisch", "ru": "греческий"}
        languages.append({"code": code, "name": names["en"], "localized": names["de"], "names": names})
    return sorted(
        languages,
        key=lambda language: language["localized"].casefold(),
    )


async def catalog_from_client(client: discord.Client) -> list[dict]:
    if not client.is_ready():
        raise RuntimeError("Discord bot is not ready; please try again.")
    servers = []
    for guild in client.guilds:
        if guild.unavailable:
            raise RuntimeError(f"Discord-Server {guild.name} ist derzeit nicht verfügbar.")
        member = guild.me
        if member is None:
            if client.user is None:
                raise RuntimeError("Das Discord-Botkonto konnte nicht geladen werden.")
            member = await guild.fetch_member(client.user.id)
        channels = [
            {"id": str(channel.id), "name": channel.name,
             "category": channel.category.name if channel.category else ""}
            for channel in guild.text_channels
            if channel.permissions_for(member).view_channel
        ]
        servers.append({"id": str(guild.id), "name": guild.name, "channels": channels})
    return servers


def live_discovery(
    client: discord.Client, loop: asyncio.AbstractEventLoop,
) -> Callable[[], list[dict]]:
    def discover() -> list[dict]:
        future = asyncio.run_coroutine_threadsafe(catalog_from_client(client), loop)
        try:
            return future.result(timeout=45)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise RuntimeError("Timed out loading Discord servers and channels.") from None
        except (discord.DiscordException, OSError) as exc:
            raise RuntimeError("Could not load Discord servers and channels.") from exc
    return discover


async def discover_channels(token: str) -> list[dict]:
    intents = discord.Intents(guilds=True)
    try:
        async with discord.Client(intents=intents) as client:
            await client.login(token)
            connection = asyncio.create_task(client.connect())
            ready = asyncio.create_task(client.wait_until_ready())
            try:
                done, _ = await asyncio.wait(
                    (connection, ready), timeout=45, return_when=asyncio.FIRST_COMPLETED,
                )
                if connection in done:
                    connection.result()
                    raise RuntimeError("Die Discord-Verbindung wurde vorzeitig beendet.")
                if ready not in done:
                    raise RuntimeError("Zeitüberschreitung beim Laden der Discord-Channels.")
                ready.result()
                return await catalog_from_client(client)
            finally:
                if not ready.done():
                    ready.cancel()
                await client.close()
                await connection
    except discord.LoginFailure:
        raise RuntimeError("Discord Bot Token ungültig.") from None
    except (discord.DiscordException, OSError, asyncio.TimeoutError):
        raise RuntimeError("Discord-Verbindung fehlgeschlagen. Bitte Token und Netzwerk prüfen.") from None


class ConfigHandler(BaseHTTPRequestHandler):
    server: "ConfigServer"
    server_version = "DiscordTranslatorUI"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        logging.info("UI: %s %s", self.command, urlsplit(self.path).path)

    def expected_host(self) -> bool:
        host = self.headers.get("Host", "")
        return hmac.compare_digest(host.casefold(), self.server.public_host.casefold())

    def cookie(self, name: str) -> str:
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        morsel = cookies.get(name)
        return morsel.value if morsel is not None else ""

    def authorized(self) -> bool:
        if not self.expected_host():
            return False
        session_id = self.cookie(ADMIN_SESSION_COOKIE)
        if not session_id:
            return False
        now = time.monotonic()
        with self.server.auth_lock:
            session = self.server.sessions.get(session_id)
            if session is None:
                return False
            user_id, expires_at = session
            if expires_at <= now:
                del self.server.sessions[session_id]
                return False
            allowed = (
                hmac.compare_digest(user_id, self.server.owner_id)
                or any(user_id in users for users in self.server.server_access.values())
            )
            if not allowed:
                del self.server.sessions[session_id]
            return allowed

    def is_owner_session(self) -> bool:
        session_id = self.cookie(ADMIN_SESSION_COOKIE)
        with self.server.auth_lock:
            session = self.server.sessions.get(session_id)
            return (
                session is not None
                and hmac.compare_digest(session[0], self.server.owner_id)
            )

    def session_user_id(self) -> str:
        with self.server.auth_lock:
            session = self.server.sessions.get(self.cookie(ADMIN_SESSION_COOKIE))
            return session[0] if session else ""

    def server_session_valid_locked(self, server_id: str) -> bool:
        session = self.server.sessions.get(self.cookie(ADMIN_SESSION_COOKIE))
        return bool(
            session and session[1] > time.monotonic()
            and (
                hmac.compare_digest(session[0], self.server.owner_id)
                or session[0] in self.server.server_access.get(server_id, {})
            )
        )

    def selected_server(self) -> dict | None:
        server_id = self.headers.get("X-Guild-ID", "")
        user_id = self.session_user_id()
        with self.server.auth_lock:
            allowed = (
                hmac.compare_digest(user_id, self.server.owner_id)
                or user_id in self.server.server_access.get(server_id, {})
            )
        if not valid_discord_id(server_id) or not allowed:
            self.send_json(403, {"error": "Kein Zugriff auf diesen Discord-Server."})
            return None
        server = next((item for item in self.server.discover_servers() if item["id"] == server_id), None)
        if server is None:
            self.send_json(403, {"error": "Dieser Discord-Server ist nicht verfügbar."})
        return server

    def security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )

    def send_json(
        self,
        status: int,
        value: dict,
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.security_headers()
        for name, header_value in extra_headers:
            self.send_header(name, header_value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_html(self, status: int, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.security_headers()
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_html_with_cookie(self, status: int, content: bytes, cookie: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.security_headers()
        self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_page(
        self, status: int, message: str, *, key: str, cookie: str | None = None,
    ) -> None:
        content = (
            "<!doctype html><html lang=\"de\"><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<title data-i18n=\"authTitle\">Discord Translator</title>"
            "<style>body{font-family:system-ui,sans-serif;background:#10131d;color:#eef0ff;"
            "max-width:36rem;margin:4rem auto;padding:1rem}select,a{font:inherit}"
            "a{color:#a7b7f9}select{background:#1b2030;color:inherit;padding:.5rem}</style><body>"
            "<label for=\"ui-language\" data-i18n=\"uiLanguage\">Website-Sprache</label> "
            "<select id=\"ui-language\" data-language-selector>"
            "<option value=\"de\">Deutsch</option><option value=\"en\">English</option>"
            "<option value=\"ru\">Русский</option></select>"
            f"<p data-i18n=\"{html.escape(key, quote=True)}\">{html.escape(message)}</p>"
            "<p><a href=\"/login\" data-i18n=\"signIn\">Sign in with Discord</a></p>"
            "<script src=\"/i18n.js\" defer></script>"
            "</body></html>"
        ).encode("utf-8")
        if cookie is None:
            self.send_html(status, content)
        else:
            self.send_html_with_cookie(status, content, cookie)

    def cookie_header(self, name: str, value: str, max_age: int) -> str:
        cookie = f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}"
        if self.server.cookie_secure:
            cookie += "; Secure"
        return cookie

    def send_redirect(
        self,
        location: str,
        *,
        status: int = 303,
        cookies: tuple[str, ...] = (),
    ) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.security_headers()
        for cookie in cookies:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def begin_oauth(self) -> None:
        state = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.server.auth_lock:
            self.server.oauth_states = {
                key: expires_at
                for key, expires_at in self.server.oauth_states.items()
                if expires_at > now
            }
            if len(self.server.oauth_states) >= MAX_PENDING_OAUTH_STATES:
                state_capacity_reached = True
            else:
                self.server.oauth_states[state] = now + OAUTH_STATE_TTL_SECONDS
                state_capacity_reached = False
        if state_capacity_reached:
            self.send_page(429, "Too many active Discord sign-in attempts. Please try again later.",
                           key="tooManySignIns")
            return
        query = urllib.parse.urlencode({
            "client_id": self.server.oauth_client_id,
            "redirect_uri": self.server.redirect_uri,
            "response_type": "code",
            "scope": "identify",
            "state": state,
        })
        self.send_redirect(
            f"https://discord.com/oauth2/authorize?{query}",
            status=302,
            cookies=(self.cookie_header(OAUTH_STATE_COOKIE, state, OAUTH_STATE_TTL_SECONDS),),
        )

    def finish_oauth(self, query: dict[str, list[str]]) -> None:
        clear_state_cookie = self.cookie_header(OAUTH_STATE_COOKIE, "", 0)
        states = query.get("state", [])
        codes = query.get("code", [])
        issuers = query.get("iss", [])
        state_cookie = self.cookie(OAUTH_STATE_COOKIE)
        if (
            len(states) != 1
            or not states[0]
            or len(issuers) != 1
            or issuers[0] != "https://discord.com"
        ):
            self.send_page(400, "Invalid sign-in request.", key="invalidSignIn", cookie=clear_state_cookie)
            return
        state = states[0]
        now = time.monotonic()
        with self.server.auth_lock:
            expires_at = self.server.oauth_states.get(state)
            state_is_valid = (
                expires_at is not None
                and expires_at > now
                and bool(state_cookie)
                and hmac.compare_digest(state_cookie, state)
            )
            if state_is_valid:
                del self.server.oauth_states[state]
        if not state_is_valid:
            self.send_page(400, "Sign-in request expired. Please try again.",
                           key="expiredSignIn", cookie=clear_state_cookie)
            return
        if query.get("error") or len(codes) != 1 or not codes[0]:
            self.send_page(403, "Discord sign-in was cancelled or denied.",
                           key="cancelledSignIn", cookie=clear_state_cookie)
            return
        try:
            user = asyncio.run(
                discord_oauth_user(
                    codes[0],
                    client_id=self.server.oauth_client_id,
                    client_secret=self.server.oauth_client_secret,
                    redirect_uri=self.server.redirect_uri,
                )
            )
        except RuntimeError as exc:
            logging.warning("Discord OAuth failed: %s", exc)
            self.send_page(502, "Discord sign-in failed. Please try again later.",
                           key="failedSignIn", cookie=clear_state_cookie)
            return
        user_id = user["id"]
        with self.server.auth_lock:
            allowed = (
                hmac.compare_digest(user_id, self.server.owner_id)
                or any(user_id in users for users in self.server.server_access.values())
            )
        if not allowed:
            self.send_page(403, "This Discord account is not authorized to use the admin website.",
                           key="deniedSignIn", cookie=clear_state_cookie)
            return

        session_id = secrets.token_urlsafe(32)
        with self.server.auth_lock:
            self.server.sessions = {
                key: session
                for key, session in self.server.sessions.items()
                if session[1] > now
            }
            self.server.sessions[session_id] = (
                user_id,
                now + ADMIN_SESSION_TTL_SECONDS,
            )
        self.send_redirect(
            "/",
            cookies=(
                clear_state_cookie,
                self.cookie_header(
                    ADMIN_SESSION_COOKIE,
                    session_id,
                    ADMIN_SESSION_TTL_SECONDS,
                ),
            ),
        )

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if not self.expected_host():
            self.send_json(403, {"error": "Zugriff verweigert."})
        elif parsed.path == "/login":
            if self.authorized():
                self.send_redirect("/")
            else:
                self.begin_oauth()
        elif parsed.path == "/oauth/callback":
            self.finish_oauth(parse_qs(parsed.query, keep_blank_values=True))
        elif parsed.path == "/i18n.js":
            try:
                content = I18N_PATH.read_bytes()
            except OSError:
                logging.exception("Could not read the admin website translations.")
                self.send_json(500, {"error": "Website-Übersetzungen konnten nicht geladen werden."})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript; charset=utf-8")
            self.security_headers()
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif parsed.path in ("/logo.jpg", "/favicon.ico"):
            try:
                content = LOGO_PATH.read_bytes()
            except OSError:
                logging.exception("Could not read the admin website logo.")
                self.send_json(500, {"error": "Website-Logo konnte nicht geladen werden."})
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.security_headers()
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif parsed.path == "/":
            if not self.authorized():
                self.send_redirect("/login")
                return
            try:
                self.send_html(200, HTML_PATH.read_bytes())
            except OSError:
                logging.exception("Could not read the admin website.")
                self.send_json(500, {"error": "Website konnte nicht geladen werden."})
        elif parsed.path == "/logged-out":
            self.send_page(200, "You have been signed out.", key="signedOut")
        elif parsed.path in (
            "/api/settings", "/api/languages", "/api/access-users", "/api/servers",
            "/api/private-translation-users",
        ):
            if not self.authorized():
                self.send_json(401, {"error": "Bitte erneut mit Discord anmelden."})
                return
            try:
                if parsed.path == "/api/languages":
                    self.send_json(200, {"languages": available_languages()})
                    return
                if parsed.path == "/api/private-translation-users":
                    if not self.is_owner_session():
                        self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
                        return
                    with self.server.auth_lock:
                        enabled, users = read_private_translation_settings(self.server.private_translation_users_path)
                    self.send_json(200, {"enabled": (
                        enabled if enabled is not None else self.server.private_translation_default_enabled
                    ), "users": [
                        {"id": user_id, "name": name}
                        for user_id, name in sorted(users.items(), key=lambda entry: int(entry[0]))
                    ]})
                    return
                if parsed.path == "/api/servers":
                    user_id = self.session_user_id()
                    servers = self.server.discover_servers()
                    with self.server.auth_lock:
                        allowed = {
                            server_id for server_id, users in self.server.server_access.items()
                            if user_id in users
                        }
                    self.send_json(200, {"servers": [
                        {"id": server["id"], "name": server["name"]}
                        for server in servers
                        if self.is_owner_session() or server["id"] in allowed
                    ]})
                    return
                server = self.selected_server()
                if server is None:
                    return
                server_id = server["id"]
                if parsed.path == "/api/access-users":
                    if not self.is_owner_session():
                        self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
                        return
                    with self.server.auth_lock:
                        users = [
                            {"id": user_id, "name": name}
                            for user_id, name in sorted(
                                self.server.server_access.get(server_id, {}).items(),
                                key=lambda entry: int(entry[0]),
                            )
                        ]
                    self.send_json(200, {"users": users})
                else:
                    with self.server.settings_lock:
                        data = configuration_data(self.server.channels_path)
                    self.send_json(200, {
                        "groups": data.get("servers", {}).get(server_id, []),
                        "single_channels": data.get("single_channels", {}).get(server_id, []),
                        "glossary": data.get("glossaries", {}).get(server_id, []),
                    })
            except (ValueError, OSError) as exc:
                self.send_json(500, {"error": str(exc)})
            except RuntimeError as exc:
                logging.exception("Could not load dashboard server data.")
                self.send_json(502, {"error": str(exc)})
        else:
            self.send_json(404, {"error": "Nicht gefunden."})

    def do_POST(self) -> None:
        if not self.expected_host() or self.headers.get("Origin") != self.server.public_origin:
            self.send_json(403, {"error": "Zugriff verweigert."})
            return
        if self.path not in ("/api/settings", "/api/channels", "/api/discord-user", "/logout"):
            self.send_json(404, {"error": "Nicht gefunden."})
            return
        if not self.authorized():
            self.send_json(401, {"error": "Bitte erneut mit Discord anmelden."})
            return
        if self.path == "/logout":
            session_id = self.cookie(ADMIN_SESSION_COOKIE)
            with self.server.auth_lock:
                self.server.sessions.pop(session_id, None)
            self.send_json(
                200,
                {"message": "Abgemeldet."},
                extra_headers=(
                    ("Set-Cookie", self.cookie_header(ADMIN_SESSION_COOKIE, "", 0)),
                ),
            )
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("Ungültige Anfragelänge.")
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/discord-user":
                if not self.is_owner_session():
                    self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
                    return
                if not isinstance(data, dict) or not valid_discord_id(data.get("id")):
                    raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
                with self.server.settings_lock:
                    settings = read_settings(self.server.env_path)
                token = os.environ.get("DISCORD_BOT_TOKEN", settings.get("DISCORD_BOT_TOKEN", "")).strip()
                if not token:
                    raise RuntimeError("Bitte DISCORD_BOT_TOKEN in der .env setzen.")
                try:
                    username = asyncio.run(discord_username(data["id"], token))
                except LookupError as exc:
                    self.send_json(404, {"error": str(exc)})
                    return
                if not self.authorized() or not self.is_owner_session():
                    self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
                    return
                self.send_json(200, {"id": data["id"], "name": username})
                return
            server = self.selected_server()
            if server is None:
                return
            server_id = server["id"]
            if self.path == "/api/channels":
                if not isinstance(data, dict) or not isinstance(data.get("refresh", False), bool):
                    raise ValueError("Ungültige Anfrage.")
                current = next(
                    (item for item in self.server.discover_servers(refresh=data.get("refresh", False))
                     if item["id"] == server_id),
                    None,
                )
                if current is None:
                    self.send_json(403, {"error": "Dieser Discord-Server ist nicht verfügbar."})
                    return
                self.send_json(200, {"servers": [current]})
                return
            if not isinstance(data, dict):
                raise ValueError("Ungültige Einstellungen.")
            visible = {int(channel["id"]) for channel in server["channels"]}
            with self.server.settings_lock:
                with self.server.auth_lock:
                    if not self.server_session_valid_locked(server_id):
                        self.send_json(403, {"error": "Kein Zugriff auf diesen Discord-Server."})
                        return
                    saved = configuration_data(self.server.channels_path)
                    groups = data.get("groups")
                    if not isinstance(groups, list):
                        raise ValueError("Ungültige Channel-Gruppen.")
                    parsed = channel_groups_from_ui(groups) if groups else {}
                    if any(channel_id not in visible for channels in parsed.values()
                           for channel_id, _ in channels):
                        raise ValueError("Alle Channels müssen auf diesem Server sichtbar sein.")
                    if "single_channels" in data:
                        singles = data["single_channels"]
                        parsed_singles = single_channels_from_ui(singles)
                        if any(channel_id not in visible for channel_id in parsed_singles):
                            raise ValueError("Alle Channels müssen auf diesem Server sichtbar sein.")
                        saved.setdefault("single_channels", {})[server_id] = singles
                    if "glossary" in data:
                        glossary_from_ui(data["glossary"])
                        saved.setdefault("glossaries", {})[server_id] = data["glossary"]
                    saved.setdefault("servers", {})[server_id] = groups
                    save_configuration(self.server.channels_path, saved)
        except (ValueError, UnicodeDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})
            return
        except OSError:
            logging.exception("Could not save settings.")
            self.send_json(500, {"error": "Einstellungen konnten nicht gespeichert werden."})
            return
        except RuntimeError as exc:
            logging.exception("Could not complete the dashboard Discord request.")
            self.send_json(502, {"error": str(exc)})
            return
        self.send_json(200, {"message": "Gespeichert. Der laufende Bot übernimmt Änderungen innerhalb von 20 Sekunden."})

    def do_PUT(self) -> None:
        if (
            not self.expected_host()
            or self.headers.get("Origin") != self.server.public_origin
        ):
            self.send_json(403, {"error": "Zugriff verweigert."})
            return
        path = urlsplit(self.path).path
        if path not in ("/api/access-users", "/api/private-translation-users"):
            self.send_json(404, {"error": "Nicht gefunden."})
            return
        if not self.authorized():
            self.send_json(401, {"error": "Bitte erneut mit Discord anmelden."})
            return
        if not self.is_owner_session():
            self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
            return
        try:
            server_id = ""
            if path == "/api/access-users":
                server = self.selected_server()
                if server is None:
                    return
                server_id = server["id"]
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("Ungültige Anfragelänge.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Die Nutzerliste muss gültige Discord-Benutzer-IDs enthalten.")
            if path == "/api/private-translation-users":
                if not data or any(key not in ("users", "enabled") for key in data):
                    raise ValueError("Invalid private translation settings.")
                if "enabled" in data and not isinstance(data["enabled"], bool):
                    raise ValueError("Invalid private translation settings.")
                users = (
                    normalize_admin_web_users(data["users"], self.server.owner_id)
                    if "users" in data else None
                )
            else:
                users = normalize_admin_web_users(data.get("users"), self.server.owner_id)
            with self.server.auth_lock:
                session = self.server.sessions.get(self.cookie(ADMIN_SESSION_COOKIE))
                if not session or session[1] <= time.monotonic() or not hmac.compare_digest(
                    session[0], self.server.owner_id,
                ):
                    self.send_json(403, {"error": "Nur der Hauptadmin darf Website-Zugriffe verwalten."})
                    return
                if path == "/api/private-translation-users":
                    enabled, saved_users = read_private_translation_settings(self.server.private_translation_users_path)
                    if users is None:
                        users = saved_users
                    if "enabled" in data:
                        enabled = data["enabled"]
                    private_settings: dict[str, object] = {
                        "users": [{"id": user_id, "name": name} for user_id, name in sorted(
                            users.items(), key=lambda entry: int(entry[0]),
                        )],
                    }
                    if enabled is not None:
                        private_settings["enabled"] = enabled
                    atomic_write_json(
                        self.server.private_translation_users_path, private_settings, ".translator-private-users-",
                    )
                else:
                    if not self.server_session_valid_locked(server_id):
                        self.send_json(403, {"error": "Kein Zugriff auf diesen Discord-Server."})
                        return
                    access = dict(self.server.server_access)
                    access[server_id] = users
                    save_server_access(self.server.server_access_path, access)
                    self.server.server_access = access
                    self.server.sessions = {
                        session_id: session
                        for session_id, session in self.server.sessions.items()
                        if session[1] > time.monotonic()
                        and (
                            hmac.compare_digest(session[0], self.server.owner_id)
                            or any(session[0] in allowed for allowed in access.values())
                        )
                    }
        except (ValueError, UnicodeDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})
            return
        except OSError:
            logging.exception("Could not save the website access list.")
            self.send_json(500, {"error": "Website-Zugriffe konnten nicht gespeichert werden."})
            return
        except RuntimeError as exc:
            self.send_json(502, {"error": str(exc)})
            return
        response: dict[str, object] = {
            "users": [
                {"id": user_id, "name": name}
                for user_id, name in sorted(users.items(), key=lambda entry: int(entry[0]))
            ]
        }
        if path == "/api/private-translation-users":
            response["enabled"] = (
                enabled if enabled is not None else self.server.private_translation_default_enabled
            )
        self.send_json(200, response)


class ConfigServer(ThreadingHTTPServer):
    def __init__(
        self,
        env_path: Path = ENV_PATH,
        *,
        host: str | None = None,
        port: int | None = None,
    ) -> None:
        settings = effective_web_settings(env_path)
        oauth_values = {
            key: settings.get(key, "").strip()
            for key in DISCORD_OAUTH_SETTINGS
        }
        configured = [bool(value) for value in oauth_values.values()]
        if not any(configured):
            raise ValueError("Discord OAuth is not configured; the admin website is disabled.")
        if not all(configured):
            missing = [key for key, value in oauth_values.items() if not value]
            raise ValueError(
                "Discord OAuth configuration is incomplete: " + ", ".join(missing) + "."
            )
        client_id = oauth_values["DISCORD_OAUTH_CLIENT_ID"]
        owner_id = oauth_values["ADMIN_WEB_OWNER_ID"]
        if not client_id.isdecimal() or int(client_id) <= 0:
            raise ValueError("DISCORD_OAUTH_CLIENT_ID must be a positive Discord application ID.")
        if not owner_id.isdecimal() or int(owner_id) <= 0:
            raise ValueError("ADMIN_WEB_OWNER_ID must be a positive Discord user ID.")
        owner_id = str(int(owner_id))
        server_access_path = env_path.with_name(SERVER_ACCESS_FILENAME)
        server_access = read_server_access(server_access_path, owner_id)

        redirect_uri = oauth_values["DISCORD_OAUTH_REDIRECT_URI"]
        parsed_redirect = urlsplit(redirect_uri)
        try:
            redirect_port = parsed_redirect.port
        except ValueError as exc:
            raise ValueError("DISCORD_OAUTH_REDIRECT_URI has an invalid port.") from exc
        if (
            parsed_redirect.scheme not in ("https", "http")
            or not parsed_redirect.hostname
            or parsed_redirect.username is not None
            or parsed_redirect.password is not None
            or parsed_redirect.path != "/oauth/callback"
            or parsed_redirect.query
            or parsed_redirect.fragment
        ):
            raise ValueError(
                "DISCORD_OAUTH_REDIRECT_URI must be an origin ending in /oauth/callback."
            )
        redirect_hostname = parsed_redirect.hostname
        if parsed_redirect.scheme != "https" and redirect_hostname.casefold() not in (
            "localhost", "127.0.0.1", "::1",
        ):
            raise ValueError("Discord OAuth redirect URIs must use HTTPS outside localhost.")
        try:
            redirect_hostname = redirect_hostname.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise ValueError("DISCORD_OAUTH_REDIRECT_URI has an invalid hostname.") from exc
        if ":" in redirect_hostname:
            redirect_hostname = f"[{redirect_hostname}]"
        if redirect_port is not None and not (
            parsed_redirect.scheme == "https" and redirect_port == 443
            or parsed_redirect.scheme == "http" and redirect_port == 80
        ):
            redirect_hostname = f"{redirect_hostname}:{redirect_port}"
        public_host = redirect_hostname
        public_origin = f"{parsed_redirect.scheme}://{public_host}"

        configured_host = settings.get("ADMIN_WEB_HOST", "").strip() or "127.0.0.1"
        configured_port = settings.get("ADMIN_WEB_PORT", "").strip() or "8484"
        try:
            bind_port = int(configured_port) if port is None else port
        except ValueError as exc:
            raise ValueError("ADMIN_WEB_PORT must be a number between 1 and 65535.") from exc
        if not 0 <= bind_port <= 65535 or (bind_port == 0 and port is None):
            raise ValueError("ADMIN_WEB_PORT must be a number between 1 and 65535.")
        if host is not None and not host.strip():
            raise ValueError("ADMIN_WEB_HOST must not be empty.")

        super().__init__((host or configured_host, bind_port), ConfigHandler)
        self.env_path = env_path
        self.channels_path = env_path.with_name("settings.json")
        self.server_access_path = server_access_path
        self.private_translation_users_path = env_path.with_name(PRIVATE_TRANSLATION_USERS_FILENAME)
        self.private_translation_default_enabled = settings.get("PRIVATE_TRANSLATION_ENABLED", "").strip().lower() == "true"
        self.oauth_client_id = client_id
        self.oauth_client_secret = oauth_values["DISCORD_OAUTH_CLIENT_SECRET"]
        self.redirect_uri = redirect_uri
        self.owner_id = owner_id
        self.public_host = public_host
        self.public_origin = public_origin
        self.cookie_secure = parsed_redirect.scheme == "https"
        self.settings_lock = threading.Lock()
        self.auth_lock = threading.Lock()
        self.server_access = server_access
        self.catalog_lock = threading.Lock()
        self.server_catalog: list[dict] | None = None
        self.live_discovery: Callable[[], list[dict]] | None = None
        self.oauth_states: dict[str, float] = {}
        self.sessions: dict[str, tuple[str, float]] = {}

    def discover_servers(self, *, refresh: bool = False) -> list[dict]:
        with self.catalog_lock:
            if self.live_discovery is not None and not refresh:
                return self.live_discovery()
            if not refresh and self.server_catalog is not None:
                return self.server_catalog
            with self.settings_lock:
                settings = read_settings(self.env_path)
            token = os.environ.get("DISCORD_BOT_TOKEN", settings.get("DISCORD_BOT_TOKEN", "")).strip()
            if not token:
                raise ValueError("Bitte DISCORD_BOT_TOKEN in der .env setzen.")
            servers = asyncio.run(discover_channels(token))
            self.server_catalog = servers
            return servers


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        server = ConfigServer()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Could not start admin website: {exc}") from exc
    with server:
        print(
            f"Admin website listening on {server.server_address[0]}:{server.server_port}. "
            f"Open {server.public_origin}/",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nAdmin website stopped.")


if __name__ == "__main__":
    main()
