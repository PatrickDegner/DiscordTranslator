import asyncio
import gettext
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import discord
import pycountry
from dotenv import dotenv_values

from main import channel_groups_from_ui


ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
HTML_PATH = ROOT / "config_ui.html"
MAX_BODY = 64 * 1024
POPULAR_LANGUAGE_CODES = (
    "en", "zh", "hi", "es", "fr", "ar", "bn", "pt", "ru", "ur",
    "id", "de", "ja", "mr", "te", "tr", "ta", "vi", "ko", "it",
    "fa", "th", "gu", "pl", "uk", "nl", "ro", "sw", "pa", "yue",
)


def read_settings(path: Path) -> dict[str, str]:
    return {key: value or "" for key, value in dotenv_values(path).items()}


def public_settings(settings: dict[str, str], channels_path: Path) -> dict:
    names = [name.strip() for name in settings.get("TRANSLATION_GROUPS", "").split(",") if name.strip()]
    groups = []
    for name in names or ["default"]:
        prefix = f"{name.upper()}_" if names else ""
        channels = [
            {"id": settings.get(f"{prefix}CHANNEL_{suffix}_ID", ""),
             "language": settings.get(f"{prefix}CHANNEL_{suffix}_LANGUAGE", "")}
            for suffix in ("A", "B", "C")
        ]
        groups.append({"name": name, "channels": channels})
    if channels_path.exists():
        try:
            data = json.loads(channels_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Die gespeicherte Channel-Konfiguration ist ungültig.") from exc
        if not isinstance(data, dict):
            raise ValueError("Die gespeicherte Channel-Konfiguration ist ungültig.")
        channel_groups_from_ui(data.get("groups"))
        groups = data["groups"]
    return {"groups": groups}


def save_settings(channels_path: Path, data: object) -> None:
    if not isinstance(data, dict):
        raise ValueError("Ungültige Einstellungen.")
    groups = data.get("groups")
    channel_groups_from_ui(groups)

    channels_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".translator-channels-", dir=channels_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"groups": groups}, file, ensure_ascii=False, indent=2)
            file.write("\n")
        os.replace(temp_name, channels_path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def available_languages() -> list[dict[str, str]]:
    translations = gettext.translation(
        "iso639-3", pycountry.LOCALES_DIR, languages=["de"], fallback=True,
    )
    languages = []
    for code in POPULAR_LANGUAGE_CODES:
        language = pycountry.languages.get(**{"alpha_2" if len(code) == 2 else "alpha_3": code})
        if language is None:
            raise ValueError(f"Unknown language code: {code}")
        languages.append(
            {"code": code, "name": language.name, "localized": translations.gettext(language.name)}
        )
    return sorted(
        languages,
        key=lambda language: language["localized"].casefold(),
    )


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

    def log_message(self, format: str, *args: object) -> None:
        logging.info("UI: " + format, *args)

    def authorized(self) -> bool:
        return (
            self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
            and hmac.compare_digest(self.headers.get("X-UI-Token", ""), self.server.token)
        )

    def send_json(self, status: int, value: dict) -> None:
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        if self.path == "/" and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
            content = HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/api/settings" and self.authorized():
            try:
                with self.server.settings_lock:
                    settings = public_settings(
                        read_settings(self.server.env_path), self.server.channels_path,
                    )
            except (ValueError, OSError) as exc:
                self.send_json(500, {"error": str(exc)})
                return
            self.send_json(200, settings)
        elif self.path == "/api/languages" and self.authorized():
            self.send_json(200, {"languages": available_languages()})
        else:
            self.send_json(403, {"error": "Zugriff verweigert."})

    def do_POST(self) -> None:
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if (self.path not in ("/api/settings", "/api/channels") or not self.authorized()
                or self.headers.get("Origin") != origin):
            self.send_json(403, {"error": "Zugriff verweigert."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                raise ValueError("Ungültige Anfragelänge.")
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/channels":
                with self.server.settings_lock:
                    settings = read_settings(self.server.env_path)
                token = os.environ.get("DISCORD_BOT_TOKEN", settings.get("DISCORD_BOT_TOKEN", "")).strip()
                if not token:
                    raise ValueError("Bitte DISCORD_BOT_TOKEN in der .env setzen.")
                self.send_json(200, {"servers": asyncio.run(discover_channels(token))})
                return
            with self.server.settings_lock:
                save_settings(self.server.channels_path, data)
        except (ValueError, UnicodeDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})
            return
        except OSError:
            logging.exception("Could not save settings.")
            self.send_json(500, {"error": "Einstellungen konnten nicht gespeichert werden."})
            return
        except RuntimeError as exc:
            self.send_json(502, {"error": str(exc)})
            return
        self.send_json(200, {"message": "Gespeichert. Starte den Bot neu, um Änderungen zu übernehmen."})


class ConfigServer(ThreadingHTTPServer):
    def __init__(self, env_path: Path = ENV_PATH) -> None:
        super().__init__(("127.0.0.1", 0), ConfigHandler)
        self.token = secrets.token_urlsafe(32)
        self.env_path = env_path
        self.channels_path = env_path.with_name("settings.json")
        self.settings_lock = threading.Lock()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with ConfigServer() as server:
        url = f"http://127.0.0.1:{server.server_port}/#{server.token}"
        print(f"Einstellungen öffnen: {url}", flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nOberfläche beendet.")


if __name__ == "__main__":
    main()
