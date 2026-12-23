import asyncio
import http.client
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from http.cookies import SimpleCookie
import urllib.parse
from unittest.mock import AsyncMock, Mock, patch

import discord

from web.config_ui import (
    ADMIN_SESSION_COOKIE, DISCORD_OAUTH_SETTINGS, ENV_PATH, HTML_PATH, I18N_PATH, LOGO_PATH,
    OAUTH_STATE_COOKIE, ConfigServer, available_languages,
    catalog_from_client, configuration_data, discover_channels, discord_oauth_user, discord_username, effective_web_settings,
    live_discovery,
    read_settings, save_configuration, save_server_access,
)
from main import build_group_translation_routes, load_channel_groups, run_application


def example_settings() -> dict:
    return {
        "groups": [{"name": "chat", "channels": [
            {"id": "10", "language": "en"}, {"id": "20", "language": "de"},
            {"id": "", "language": ""},
        ]}],
    }


def write_oauth_settings(path: Path, owner_id: str = "456") -> None:
    path.write_text(
        "DISCORD_BOT_TOKEN=bot-secret\n"
        "GEMINI_API_KEY=api-secret\n"
        "DISCORD_OAUTH_CLIENT_ID=123\n"
        "DISCORD_OAUTH_CLIENT_SECRET=oauth-secret\n"
        "DISCORD_OAUTH_REDIRECT_URI=https://admin.example.test/oauth/callback\n"
        f"ADMIN_WEB_OWNER_ID={owner_id}\n"
        "ADMIN_WEB_HOST=127.0.0.1\n"
        "ADMIN_WEB_PORT=8484\n",
        encoding="utf-8",
    )


class DashboardBrowserTests(unittest.TestCase):
    def test_glossary_and_private_access_controls(self) -> None:
        candidates = [
            shutil.which("chromium"), shutil.which("chromium-browser"), shutil.which("google-chrome"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ]
        browser = next((path for path in candidates if path and Path(path).is_file()), None)
        if not browser:
            self.skipTest("Chrome, Chromium, or Edge is required for the dashboard browser test")

        fixture = """
        <script>
        const privateSettings = {users: [], enabled: false};
        const accessSettings = {users: []};
        let savedSettings = null;
        const languageNames = {en: "English", de: "German", fr: "French", es: "Spanish", el: "Greek"};
        window.fetch = async (path, options = {}) => {
          if (path === "/api/private-translation-users" && location.search === "?not-owner")
            return new Response("{}", {status: 403});
          const responses = {
            "/api/servers": {servers: location.search === "?no-servers" ? [] : [{id: "1", name: "Example"}]},
            "/api/languages": {languages: Object.entries(languageNames).map(([code, name]) =>
              ({code, name, names: {en: name, de: name, ru: name}}))},
            "/api/settings": {groups: [], single_channels: [{id: "10", languages: ["en", "de", "fr"]}], glossary: [{
              source_language: "en", target_language: "de", source_term: "quest", target_term: "Aufgabe"
            }]},
            "/api/access-users": accessSettings,
            "/api/private-translation-users": privateSettings,
            "/api/channels": {servers: []}
          };
          if (path === "/api/private-translation-users" && options.method === "PUT")
            Object.assign(privateSettings, JSON.parse(options.body));
          if (path === "/api/access-users" && options.method === "PUT")
            Object.assign(accessSettings, JSON.parse(options.body));
          if (path === "/api/settings" && options.method === "POST")
            savedSettings = JSON.parse(options.body);
          if (path === "/api/discord-user") {
            const {id} = JSON.parse(options.body);
            return id === "9999"
              ? new Response(JSON.stringify({error: "Discord user not found."}), {status: 404})
              : new Response(JSON.stringify({id, name: "Friend"}), {status: 200});
          }
          const result = responses[path];
          return new Response(JSON.stringify(result), {status: 200});
        };
        </script>
        """
        check = """
        <script>
        const timer = setInterval(async () => {
          if (location.search === "?no-servers") {
            if (document.querySelector("#global-settings").hidden) return;
            clearInterval(timer);
            document.querySelector("#global-settings").click();
            if (!document.querySelector("#global-settings-dialog").open) {
              document.body.dataset.testResult = "settings-not-open"; return;
            }
            document.querySelector("#private-enabled").checked = true;
            document.querySelector("#private-enabled-form").requestSubmit();
            for (let i = 0; i < 100 && document.querySelector("#private-enabled-form button").disabled; i++)
              await new Promise(resolve => setTimeout(resolve, 10));
            document.querySelector("#private-user-id").value = "1234";
            document.querySelector("#private-user-form").requestSubmit();
            for (let i = 0; i < 100 && !privateSettings.users.length; i++)
              await new Promise(resolve => setTimeout(resolve, 10));
            document.body.dataset.testResult = privateSettings.enabled &&
              privateSettings.users[0]?.name === "Friend" ? "pass" : "no-server-add-failed";
            return;
          }
          if (document.querySelector("#save").disabled) return;
          clearInterval(timer);
          if (location.search === "?not-owner") {
            document.body.dataset.testResult = document.querySelector("#global-settings").hidden
              ? "pass" : "settings-visible-to-non-owner";
            return;
          }
          const source = document.querySelector(".source_term");
          const target = document.querySelector(".target_term");
          if (!source || !target) { document.body.dataset.testResult = "missing"; return; }
          source.value = "adventure";
          const language = document.querySelector("#ui-language");
          for (const locale of ["de", "ru", "en"]) {
            language.value = locale;
            language.dispatchEvent(new Event("change", {bubbles: true}));
          }
          if (!source.isConnected || !target.isConnected || source.value !== "adventure" ||
              target.value !== "Aufgabe") {
            document.body.dataset.testResult = "lost"; return;
          }
          document.querySelector("#tab-single").click();
          const single = document.querySelector("#single-channels fieldset");
          const addLanguage = single.querySelector(".add-single-language");
          if (single.querySelectorAll(".single-language").length !== 3) {
            document.body.dataset.testResult = "languages-load-failed"; return;
          }
          for (const code of ["es", "el"]) {
            addLanguage.click();
            const picker = [...single.querySelectorAll(".single-language")].at(-1);
            picker.querySelector('[role="combobox"]').click();
            const option = [...picker.querySelectorAll(".language-option")].find(item => item.textContent.endsWith(`(${code})`));
            if (!option) { document.body.dataset.testResult = "language-option-missing"; return; }
            option.click();
          }
          if (!addLanguage.disabled || single.querySelectorAll(".single-language").length !== 5) {
            document.body.dataset.testResult = "language-limit-failed"; return;
          }
          document.querySelector("#form").requestSubmit();
          for (let i = 0; i < 100 && !savedSettings; i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          if (savedSettings?.single_channels[0].languages.join(",") !== "en,de,fr,es,el") {
            document.body.dataset.testResult = "language-save-failed"; return;
          }
          single.querySelector(".remove-single-language").click();
          if (addLanguage.disabled || single.querySelectorAll(".single-language").length !== 4) {
            document.body.dataset.testResult = "language-remove-failed"; return;
          }
          document.querySelector("#tab-access").click();
          for (let i = 0; i < 100 && document.querySelector("#access-user-panel").hidden; i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          document.querySelector("#access-user-id").value = "5678";
          document.querySelector("#access-user-form").requestSubmit();
          for (let i = 0; i < 100 && !accessSettings.users.length; i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          if (accessSettings.users.length !== 1 || accessSettings.users[0].name !== "Friend") {
            document.body.dataset.testResult = "access-add-failed"; return;
          }
          for (let i = 0; i < 100 && document.querySelector("#access-user-form button").disabled; i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          document.querySelector("#access-user-id").value = "9999";
          document.querySelector("#access-user-form").requestSubmit();
          for (let i = 0; i < 100 && !document.querySelector("#access-user-status").classList.contains("error"); i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          if (accessSettings.users.length !== 1 ||
              !document.querySelector("#access-user-status").classList.contains("error")) {
            document.body.dataset.testResult = "access-lookup-failure"; return;
          }
          document.querySelector("#server-selector").value = "";
          document.querySelector("#global-settings").click();
          if (!document.querySelector("#global-settings-dialog").open) {
            document.body.dataset.testResult = "settings-not-open"; return;
          }
          document.querySelector("#private-enabled").checked = true;
          document.querySelector("#private-enabled-form").requestSubmit();
          for (let i = 0; i < 100 && document.querySelector("#private-enabled-form button").disabled; i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          if (!privateSettings.enabled) {
            document.body.dataset.testResult = "enable-failed"; return;
          }
          document.querySelector("#private-user-id").value = "1234";
          document.querySelector("#private-user-form").requestSubmit();
          for (let i = 0; i < 100 && !document.querySelector("#private-user-list button"); i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          const row = document.querySelector("#private-user-list");
          if (!row.textContent.includes("Friend") || !row.querySelector("button")) {
            document.body.dataset.testResult = "private-add-failed"; return;
          }
          row.querySelector("button").click();
          for (let i = 0; i < 100 && row.querySelector("button"); i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          if (row.querySelector("button")) {
            document.body.dataset.testResult = "private-remove-failed"; return;
          }
          document.querySelector("#private-user-id").value = "9999";
          document.querySelector("#private-user-form").requestSubmit();
          for (let i = 0; i < 100 && !document.querySelector("#private-user-status").classList.contains("error"); i++)
            await new Promise(resolve => setTimeout(resolve, 10));
          document.body.dataset.testResult = privateSettings.users.length === 0 &&
            document.querySelector("#private-user-status").classList.contains("error") ? "pass" : "lookup-failure";
        }, 10);
        </script>
        """
        html = HTML_PATH.read_text(encoding="utf-8").replace("</head>", fixture + "</head>")
        html = html.replace("</body>", check + "</body>")

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if urllib.parse.urlsplit(self.path).path == "/":
                    data = html.encode("utf-8")
                    content_type = "text/html; charset=utf-8"
                elif self.path == "/i18n.js":
                    data = I18N_PATH.read_bytes()
                    content_type = "text/javascript; charset=utf-8"
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, _format: str, *_args: object) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as profile:
                for query in ("", "?no-servers", "?not-owner"):
                    with self.subTest(query=query):
                        result = subprocess.run(
                            [browser, "--headless", "--disable-gpu", "--no-first-run",
                             f"--user-data-dir={profile}", "--virtual-time-budget=5000", "--dump-dom",
                             f"http://127.0.0.1:{server.server_port}/{query}"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertTrue('data-test-result="pass"' in result.stdout,
                                        f"Dashboard controls failed: {result.stdout[result.stdout.find('<body'):][:200]}")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class ConfigTests(unittest.TestCase):
    def test_website_assets_and_configuration_paths(self) -> None:
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(ENV_PATH, root / ".env")
        self.assertEqual(HTML_PATH, root / "web" / "config_ui.html")
        self.assertEqual(LOGO_PATH, root / "web" / "Translate.jpg")
        self.assertTrue(HTML_PATH.is_file())
        self.assertTrue(LOGO_PATH.is_file())

    def test_standalone_module_starts_without_import_errors(self) -> None:
        root = Path(__file__).resolve().parent.parent
        env = {**os.environ, **{key: "" for key in DISCORD_OAUTH_SETTINGS}}
        result = subprocess.run(
            [sys.executable, "-m", "web.config_ui"],
            cwd=root, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Discord OAuth is not configured", result.stderr)

    def test_roundtrip_does_not_change_env_or_save_other_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            channels_path = path.with_name("settings.json")
            path.write_text(
                "DISCORD_BOT_TOKEN=bot-secret\nGEMINI_API_KEY=api-secret\n"
                "GEMINI_MODEL=example-model\nMESSAGE_STORE_PATH=state.sqlite3\n",
                encoding="utf-8",
            )
            before = path.read_bytes()
            data = {"servers": {"1": example_settings()["groups"]}}
            save_configuration(channels_path, data)
            data["servers"]["1"][0]["channels"][1]["language"] = "ru"
            save_configuration(channels_path, data)
            saved = read_settings(path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(saved["DISCORD_BOT_TOKEN"], "bot-secret")
            self.assertEqual(saved["GEMINI_API_KEY"], "api-secret")
            self.assertNotIn("replacement", channels_path.read_text(encoding="utf-8"))
            self.assertEqual(load_channel_groups(channels_path), {"@1/chat": [(10, "en"), (20, "ru")]})
            public = json.dumps(configuration_data(channels_path))
            self.assertNotIn("bot-secret", public)
            self.assertNotIn("api-secret", public)

    def test_invalid_configuration_does_not_change_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            channels_path = path.with_name("settings.json")
            data = {"servers": {"1": example_settings()["groups"]}}
            save_configuration(channels_path, data)
            channels_before = channels_path.read_bytes()
            data["servers"]["1"][0]["channels"][1]["id"] = "10"
            with self.assertRaises(ValueError):
                save_configuration(channels_path, data)
            self.assertFalse(path.exists())
            self.assertEqual(channels_path.read_bytes(), channels_before)

    def test_multiple_channels_roundtrip_and_create_all_routes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = {"servers": {"1": example_settings()["groups"]}}
            data["servers"]["1"][0]["channels"].extend([
                {"id": "30", "language": "fr"},
                {"id": "40", "language": "es"},
                {"id": "50", "language": "it"},
            ])
            save_configuration(path, data)
            groups = load_channel_groups(path)
            self.assertEqual(groups["@1/chat"], [
                (10, "en"), (20, "de"), (30, "fr"), (40, "es"), (50, "it"),
            ])
            routes = build_group_translation_routes(groups)
            self.assertEqual(len(routes), 20)
            self.assertEqual(
                {(route.source_channel_id, route.target_channel_id) for route in routes},
                {(source, target) for source in (10, 20, 30, 40, 50)
                 for target in (10, 20, 30, 40, 50) if source != target},
            )
            self.assertEqual(configuration_data(path), data)

    def test_additional_channels_reject_partial_or_duplicate_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = {"servers": {"1": example_settings()["groups"]}}
            groups = data["servers"]["1"]
            groups[0]["channels"].append({"id": "30", "language": ""})
            with self.assertRaises(ValueError):
                save_configuration(path, data)
            groups[0]["channels"][-1] = {"id": "20", "language": "fr"}
            with self.assertRaises(ValueError):
                save_configuration(path, data)
            groups[0]["channels"][-1] = {"id": "30", "language": "fr"}
            groups.append({"name": "other", "channels": [
                {"id": "30", "language": "fr"}, {"id": "40", "language": "es"},
            ]})
            with self.assertRaisesRegex(ValueError, "only one translation group"):
                save_configuration(path, data)
            self.assertFalse(path.exists())

    def test_missing_settings_start_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(configuration_data(path), {"servers": {}})
            self.assertEqual(load_channel_groups(path), {})

    def test_invalid_saved_file_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_channel_groups(path)

    def test_language_list_includes_names_and_codes(self) -> None:
        languages = {language["code"]: language for language in available_languages()}
        self.assertEqual(len(languages), 31)
        self.assertEqual(languages["de"]["localized"], "Deutsch")
        self.assertEqual(languages["en"]["name"], "English")
        self.assertEqual(languages["de"]["names"], {
            "de": "Deutsch", "en": "German", "ru": "немецкий",
        })
        self.assertTrue(all(set(language["names"]) == {"de", "en", "ru"} for language in languages.values()))
        self.assertEqual(languages["yue"]["name"], "Yue Chinese")
        self.assertEqual(languages["el"]["names"], {
            "de": "Griechisch", "en": "Greek", "ru": "греческий",
        })
        self.assertNotIn("eo", languages)

    def test_existing_language_outside_list_remains_configured(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = {"servers": {"1": example_settings()["groups"]}}
            data["servers"]["1"][0]["channels"][0]["language"] = "eo"
            save_configuration(path, data)
            self.assertEqual(configuration_data(path)["servers"]["1"][0]["channels"][0]["language"], "eo")

    def test_admin_website_requires_complete_oauth_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text("ADMIN_WEB_HOST=127.0.0.1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "website is disabled"):
                ConfigServer(path, port=0)
            write_oauth_settings(path)
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "DISCORD_OAUTH_CLIENT_SECRET=oauth-secret\n", ""
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "configuration is incomplete"):
                ConfigServer(path, port=0)

    def test_public_oauth_redirect_requires_https(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            write_oauth_settings(path)
            content = path.read_text(encoding="utf-8").replace(
                "https://admin.example.test/oauth/callback",
                "http://admin.example.test/oauth/callback",
            )
            path.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                ConfigServer(path, port=0)

    def test_process_environment_overrides_admin_website_settings(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            write_oauth_settings(path)
            with patch.dict(
                os.environ,
                {
                    "ADMIN_WEB_OWNER_ID": "789",
                    "ADMIN_WEB_HOST": "0.0.0.0",
                    "ADMIN_WEB_PORT": "9000",
                },
            ):
                settings = effective_web_settings(path)
        self.assertEqual(settings["ADMIN_WEB_OWNER_ID"], "789")
        self.assertEqual(settings["ADMIN_WEB_HOST"], "0.0.0.0")
        self.assertEqual(settings["ADMIN_WEB_PORT"], "9000")


class FakeOAuthResponse:
    def __init__(self, status: int, payload: object) -> None:
        self.status = status
        self.payload = payload

    async def __aenter__(self) -> "FakeOAuthResponse":
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    async def json(self, **kwargs: object) -> object:
        return self.payload


class FakeOAuthSession:
    def __init__(
        self,
        responses: list[FakeOAuthResponse],
        requests: list[tuple],
        **kwargs: object,
    ) -> None:
        self.responses = iter(responses)
        self.requests = requests
        self.options = kwargs

    async def __aenter__(self) -> "FakeOAuthSession":
        return self

    async def __aexit__(self, *args: object) -> None:
        pass

    def post(self, url: str, *, data: dict[str, str]) -> FakeOAuthResponse:
        self.requests.append(("POST", url, data))
        return next(self.responses)

    def get(self, url: str, *, headers: dict[str, str], **kwargs: object) -> FakeOAuthResponse:
        self.requests.append(("GET", url, headers))
        return next(self.responses)


class DiscordOAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_username_lookup_uses_user_id_and_bot_authorization(self) -> None:
        requests = []
        options = {}

        def create_session(**kwargs: object) -> FakeOAuthSession:
            options.update(kwargs)
            return FakeOAuthSession(
                [FakeOAuthResponse(200, {"id": "1234", "username": "friend", "global_name": "Friend"})],
                requests,
                **kwargs,
            )

        with patch("web.config_ui.aiohttp.ClientSession", side_effect=create_session):
            self.assertEqual(await discord_username("1234", "test-token"), "friend")
        self.assertEqual(requests, [
            ("GET", "https://discord.com/api/v10/users/1234", {"Authorization": "Bot test-token"}),
        ])
        self.assertFalse(options["trust_env"])

    async def test_bot_username_lookup_reports_discord_errors_and_invalid_responses(self) -> None:
        cases = (
            (FakeOAuthResponse(404, {}), LookupError, "Discord user not found"),
            (FakeOAuthResponse(429, {}), RuntimeError, "rate limiting"),
            (FakeOAuthResponse(403, {}), RuntimeError, "Could not look up"),
            (FakeOAuthResponse(200, {"id": "456", "username": "wrong"}), RuntimeError, "invalid user response"),
            (FakeOAuthResponse(200, {"id": "1234", "username": ""}), RuntimeError, "invalid user response"),
        )
        for response, error, message in cases:
            with self.subTest(status=response.status, payload=response.payload), \
                 patch("web.config_ui.aiohttp.ClientSession",
                       side_effect=lambda **kwargs: FakeOAuthSession([response], [], **kwargs)):
                with self.assertRaisesRegex(error, message):
                    await discord_username("1234", "test-token")

    async def test_exchanges_code_and_uses_bearer_identity_endpoint(self) -> None:
        requests = []
        session_options = {}
        responses = [
            FakeOAuthResponse(200, {"access_token": "oauth-access", "token_type": "Bearer"}),
            FakeOAuthResponse(
                200,
                {"id": "1234567890", "global_name": "Translator Admin", "username": "admin"},
            ),
        ]

        def create_session(**kwargs: object) -> FakeOAuthSession:
            session_options.update(kwargs)
            return FakeOAuthSession(responses, requests, **kwargs)

        with patch("web.config_ui.aiohttp.ClientSession", side_effect=create_session):
            user = await discord_oauth_user(
                "authorization-code",
                client_id="application-id",
                client_secret="client-secret",
                redirect_uri="https://admin.example.test/oauth/callback",
            )

        self.assertEqual(user, {"id": "1234567890", "name": "Translator Admin"})
        self.assertEqual(session_options["trust_env"], False)
        self.assertEqual(requests[0][0], "POST")
        self.assertEqual(requests[0][1], "https://discord.com/api/oauth2/token")
        self.assertEqual(
            requests[0][2],
            {
                "client_id": "application-id",
                "client_secret": "client-secret",
                "grant_type": "authorization_code",
                "code": "authorization-code",
                "redirect_uri": "https://admin.example.test/oauth/callback",
            },
        )
        self.assertEqual(
            requests[1],
            (
                "GET",
                "https://discord.com/api/users/@me",
                {"Authorization": "Bearer oauth-access"},
            ),
        )

    async def test_reports_safe_error_code_for_token_exchange_failure(self) -> None:
        responses = [
            FakeOAuthResponse(
                403,
                {"error": "invalid_client", "error_description": "do-not-log-this"},
            ),
        ]
        with patch(
            "web.config_ui.aiohttp.ClientSession",
            side_effect=lambda **kwargs: FakeOAuthSession(responses, [], **kwargs),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "HTTP 403, invalid_client"
            ) as raised:
                await discord_oauth_user(
                    "authorization-code",
                    client_id="application-id",
                    client_secret="client-secret",
                    redirect_uri="https://admin.example.test/oauth/callback",
                )
        self.assertNotIn("do-not-log-this", str(raised.exception))

    async def test_rejects_malformed_token_response(self) -> None:
        responses = [
            FakeOAuthResponse(200, {"access_token": "oauth-access", "token_type": []}),
        ]
        with patch(
            "web.config_ui.aiohttp.ClientSession",
            side_effect=lambda **kwargs: FakeOAuthSession(responses, [], **kwargs),
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid token response"):
                await discord_oauth_user(
                    "authorization-code",
                    client_id="application-id",
                    client_secret="client-secret",
                    redirect_uri="https://admin.example.test/oauth/callback",
                )


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_catalog_uses_cached_discord_channels(self) -> None:
        cached = Mock(spec=discord.TextChannel)
        cached.id, cached.name, cached.category = 40, "cached", None
        cached.permissions_for.return_value = SimpleNamespace(view_channel=True)
        guild = SimpleNamespace(
            id=1, name="Server", unavailable=False, me=object(), text_channels=[cached],
            fetch_channels=AsyncMock(),
        )
        client = SimpleNamespace(is_ready=lambda: True, guilds=[guild])

        self.assertEqual(await catalog_from_client(client), [{
            "id": "1", "name": "Server", "channels": [{"id": "40", "name": "cached", "category": ""}],
        }])
        guild.fetch_channels.assert_not_awaited()

    async def test_live_discovery_uses_bot_loop_and_reports_not_ready(self) -> None:
        client = SimpleNamespace(is_ready=lambda: False, guilds=[])
        discover = live_discovery(client, asyncio.get_running_loop())
        with self.assertRaisesRegex(RuntimeError, "not ready"):
            await asyncio.to_thread(discover)
        client.is_ready = lambda: True
        self.assertEqual(await asyncio.to_thread(discover), [])

    async def test_server_uses_live_bot_data_and_reconnects_only_on_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            channel = Mock(spec=discord.TextChannel)
            channel.id, channel.name, channel.category, channel.category_id = 10, "general", None, None
            channel.permissions_for.return_value = SimpleNamespace(view_channel=True)
            guild = SimpleNamespace(
                id=1, name="Server", unavailable=False, me=object(), text_channels=[channel],
                fetch_channels=AsyncMock(return_value=[channel]),
            )
            client = SimpleNamespace(is_ready=lambda: True, guilds=[guild])
            with ConfigServer(env_path, port=0) as server, \
                 patch("web.config_ui.discover_channels", new_callable=AsyncMock) as fallback:
                server.live_discovery = live_discovery(client, asyncio.get_running_loop())
                first = await asyncio.to_thread(server.discover_servers)
                self.assertEqual(first[0]["channels"][0]["name"], "general")
                channel.name = "renamed"
                second = await asyncio.to_thread(server.discover_servers)
                self.assertEqual(second[0]["channels"][0]["name"], "renamed")
                guild.fetch_channels.assert_not_awaited()
                fallback.return_value = [{
                    "id": "1", "name": "Server",
                    "channels": [{"id": "20", "name": "fresh", "category": ""}],
                }]
                with patch.dict(os.environ, {}, clear=True):
                    refreshed = await asyncio.to_thread(server.discover_servers, refresh=True)
                self.assertEqual(refreshed[0]["channels"][0]["name"], "fresh")
                guild.fetch_channels.assert_not_awaited()
                fallback.assert_awaited_once_with("bot-secret")
                self.assertEqual((await asyncio.to_thread(server.discover_servers))[0]["channels"][0]["name"], "renamed")

    async def test_returns_only_visible_text_channels(self) -> None:
        class FakeChannel:
            def __init__(self, channel_id: int, visible: bool) -> None:
                self.id = channel_id
                self.name = f"channel-{channel_id}"
                self.category = SimpleNamespace(name="General")
                self.visible = visible

            def permissions_for(self, member: object) -> SimpleNamespace:
                return SimpleNamespace(view_channel=self.visible)

        class FakeClient:
            def __init__(self, **kwargs: object) -> None:
                self.user = SimpleNamespace(id=55)
                self.guilds = [SimpleNamespace(
                    id=1, name="Server", unavailable=False, me=None,
                    fetch_member=AsyncMock(return_value=object()),
                    text_channels=[FakeChannel(10, True), FakeChannel(20, False)],
                )]
                self.closed = asyncio.Event()

            async def __aenter__(self) -> "FakeClient":
                return self

            async def __aexit__(self, *args: object) -> None:
                await self.close()

            async def login(self, token: str) -> None:
                self.token = token

            async def connect(self) -> None:
                await self.closed.wait()

            async def wait_until_ready(self) -> None:
                pass

            def is_ready(self) -> bool:
                return True

            async def close(self) -> None:
                self.closed.set()

        with patch("web.config_ui.discord.Client", FakeClient):
            servers = await discover_channels("test-token")
        self.assertEqual(servers, [{"id": "1", "name": "Server", "channels": [
            {"id": "10", "name": "channel-10", "category": "General"},
        ]}])


class ApplicationStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_unconfigured_website_does_not_prevent_bot_start(self) -> None:
        with patch("web.config_ui.effective_web_settings", return_value={}), \
             patch("web.config_ui.ConfigServer") as server, \
             patch("main.run_bot", new_callable=AsyncMock) as bot:
            await run_application()
        server.assert_not_called()
        bot.assert_awaited_once()

    async def test_incomplete_website_configuration_prevents_bot_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("DISCORD_OAUTH_CLIENT_ID=123\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True), \
                 patch("web.config_ui.ENV_PATH", env_path), \
                 patch("web.config_ui.ConfigServer", side_effect=lambda: ConfigServer(env_path, port=0)), \
                 patch("main.run_bot", new_callable=AsyncMock) as bot:
                with self.assertRaisesRegex(ValueError, "Discord OAuth configuration is incomplete"):
                    await run_application()
            bot.assert_not_awaited()

    async def test_website_bind_failure_prevents_bot_start(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with patch.dict(os.environ, {}, clear=True), \
                 patch("web.config_ui.ENV_PATH", env_path), \
                 patch("web.config_ui.ConfigServer", side_effect=OSError("address in use")), \
                 patch("main.run_bot", new_callable=AsyncMock) as bot:
                with self.assertRaisesRegex(ValueError, "Could not start admin website.*address in use"):
                    await run_application()
            bot.assert_not_awaited()

    async def test_website_closes_when_bot_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with patch.dict(os.environ, {}, clear=True):
                server = ConfigServer(env_path, port=0)
                with patch("web.config_ui.ENV_PATH", env_path), \
                     patch("web.config_ui.ConfigServer", return_value=server), \
                     patch("main.run_bot", new_callable=AsyncMock, side_effect=ValueError("bot failed")):
                    with self.assertRaisesRegex(ValueError, "bot failed"):
                        await run_application()
                self.assertEqual(server.fileno(), -1)

    async def test_website_is_available_while_bot_runs_and_closes_on_cancellation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            started = asyncio.Event()

            async def bot(_server) -> None:
                started.set()
                await asyncio.Event().wait()

            with patch.dict(os.environ, {}, clear=True):
                server = ConfigServer(env_path, port=0)
                with patch("web.config_ui.ENV_PATH", env_path), \
                     patch("web.config_ui.ConfigServer", return_value=server), \
                     patch("main.run_bot", side_effect=bot):
                    task = asyncio.create_task(run_application())
                    try:
                        await asyncio.wait_for(started.wait(), timeout=5)

                        def get_login_status() -> int:
                            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                            try:
                                conn.request("GET", "/login", headers={"Host": "admin.example.test"})
                                response = conn.getresponse()
                                response.read()
                                return response.status
                            finally:
                                conn.close()

                        self.assertEqual(await asyncio.to_thread(get_login_status), 302)
                    finally:
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                self.assertEqual(server.fileno(), -1)


class HttpTests(unittest.TestCase):
    def test_standalone_catalog_is_reused_until_manual_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with ConfigServer(env_path, port=0) as server, \
                 patch.dict(os.environ, {}, clear=True), \
                 patch("web.config_ui.discover_channels", new_callable=AsyncMock) as discover:
                discover.side_effect = [
                    [{"id": "1", "name": "first", "channels": []}],
                    [{"id": "2", "name": "second", "channels": []}],
                ]
                self.assertEqual(server.discover_servers()[0]["id"], "1")
                with patch("web.config_ui.time.monotonic", return_value=time.monotonic() + 3600):
                    self.assertEqual(server.discover_servers()[0]["id"], "1")
                self.assertEqual(server.discover_servers(refresh=True)[0]["id"], "2")
                self.assertEqual(server.discover_servers()[0]["id"], "2")
                self.assertEqual(discover.await_count, 2)

    def test_live_catalog_opens_a_second_connection_only_on_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with ConfigServer(env_path, port=0) as server, \
                 patch("web.config_ui.discover_channels", new_callable=AsyncMock) as fallback:
                server.live_discovery = Mock(return_value=[{"id": "1", "name": "server", "channels": []}])
                server.discover_servers()
                server.discover_servers()
                self.assertEqual(server.live_discovery.call_args_list, [unittest.mock.call(), unittest.mock.call()])
                fallback.assert_not_awaited()
                fallback.return_value = [{"id": "1", "name": "refreshed", "channels": []}]
                with patch.dict(os.environ, {}, clear=True):
                    self.assertEqual(server.discover_servers(refresh=True)[0]["name"], "refreshed")
                fallback.assert_awaited_once_with("bot-secret")

    def test_access_control_and_save(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with ConfigServer(env_path, port=0) as server:
                server.server_catalog = [{
                    "id": "1", "name": "server",
                    "channels": [{"id": "10", "name": "one"}, {"id": "20", "name": "two"}],
                }]
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    self.addCleanup(conn.close)
                    host = "admin.example.test"
                    origin = "https://admin.example.test"
                    conn.request("GET", "/login", headers={"Host": "attacker.example"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    self.assertIsNone(response.getheader("Set-Cookie"))
                    response.read()
                    conn.request("GET", "/api/settings", headers={"Host": host})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 401)
                    response.read()

                    conn.request("GET", "/i18n.js", headers={"Host": host})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("Content-Type"), "text/javascript; charset=utf-8")
                    self.assertEqual(response.read(), I18N_PATH.read_bytes())
                    conn.request("GET", "/i18n.js", headers={"Host": "attacker.example"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
                    conn.request("GET", "/logged-out", headers={"Host": host})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    logged_out = response.read().decode("utf-8")
                    self.assertIn('data-i18n="signedOut"', logged_out)
                    self.assertIn('src="/i18n.js"', logged_out)

                    for path in ("/logo.jpg", "/favicon.ico"):
                        conn.request("GET", path, headers={"Host": host})
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(response.getheader("Content-Type"), "image/jpeg")
                        self.assertEqual(response.read(), LOGO_PATH.read_bytes())
                    conn.request("GET", "/logo.jpg", headers={"Host": "attacker.example"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()

                    conn.request("GET", "/", headers={"Host": host})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 303)
                    self.assertEqual(response.getheader("Location"), "/login")
                    response.read()

                    conn.request("GET", "/login", headers={"Host": host})
                    response = conn.getresponse()
                    self.assertEqual(response.status, 302)
                    authorization_url = urllib.parse.urlsplit(response.getheader("Location"))
                    authorization_query = urllib.parse.parse_qs(authorization_url.query)
                    self.assertEqual(authorization_url.netloc, "discord.com")
                    self.assertEqual(authorization_query["scope"], ["identify"])
                    self.assertEqual(
                        authorization_query["redirect_uri"],
                        ["https://admin.example.test/oauth/callback"],
                    )
                    state_cookie = SimpleCookie()
                    state_cookie.load(response.getheader("Set-Cookie"))
                    state = state_cookie[OAUTH_STATE_COOKIE].value
                    self.assertIn("Secure", response.getheader("Set-Cookie"))
                    response.read()

                    callback_path = "/oauth/callback?" + urllib.parse.urlencode({
                        "code": "authorization-code",
                        "state": state,
                        "iss": "https://discord.com",
                    })
                    with patch(
                        "web.config_ui.discord_oauth_user",
                        new_callable=AsyncMock,
                        return_value={"id": "456", "name": "Owner"},
                    ):
                        conn.request(
                            "GET",
                            callback_path,
                            headers={
                                "Host": host,
                                "Cookie": f"{OAUTH_STATE_COOKIE}={state}",
                            },
                        )
                        response = conn.getresponse()
                    self.assertEqual(response.status, 303)
                    self.assertEqual(response.getheader("Location"), "/")
                    session_cookie = SimpleCookie()
                    for set_cookie in response.headers.get_all("Set-Cookie"):
                        session_cookie.load(set_cookie)
                    self.assertIn(ADMIN_SESSION_COOKIE, session_cookie)
                    self.assertTrue(session_cookie[ADMIN_SESSION_COOKIE]["httponly"])
                    session_id = session_cookie[ADMIN_SESSION_COOKIE].value
                    response.read()
                    headers = {
                        "Host": host,
                        "Cookie": f"{ADMIN_SESSION_COOKIE}={session_id}",
                        "X-Guild-ID": "1",
                    }

                    conn.request("GET", "/", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    page = response.read().decode("utf-8")
                    self.assertIn('<link rel="icon" type="image/jpeg" href="/logo.jpg">', page)
                    self.assertIn('<img src="/logo.jpg"', page)
                    conn.request("GET", "/api/settings", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    payload = response.read().decode()
                    self.assertNotIn("api-secret", payload)
                    self.assertNotIn("bot-secret", payload)
                    conn.request("GET", "/api/languages", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertIn(
                        "de",
                        {language["code"] for language in json.loads(response.read())["languages"]},
                    )
                    conn.request("GET", "/api/access-users", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read())["users"], [])
                    access_headers = {**headers, "Origin": origin}
                    conn.request(
                        "PUT",
                        "/api/access-users",
                        json.dumps({"users": [{"id": "999", "name": "Helper"}]}),
                        access_headers,
                    )
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(
                        json.loads(response.read())["users"],
                        [{"id": "999", "name": "Helper"}],
                    )
                    self.assertEqual(
                        json.loads(
                            (env_path.with_name("admin_web_server_users.json")).read_text()
                        )["servers"]["1"],
                        [{"id": "999", "name": "Helper"}],
                    )
                    conn.request(
                        "PUT",
                        "/api/access-users",
                        json.dumps({"users": [{"id": "456", "name": "Owner"}]}),
                        access_headers,
                    )
                    response = conn.getresponse()
                    self.assertEqual(response.status, 400)
                    response.read()

                    headers["Origin"] = "https://attacker.example"
                    conn.request("POST", "/api/settings", json.dumps(example_settings()), headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
                    headers["Origin"] = origin
                    conn.request("POST", "/api/settings", json.dumps(example_settings()), headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    response.read()

                    with patch("web.config_ui.discover_channels", new_callable=AsyncMock) as discover:
                        discover.return_value = [{"id": "1", "name": "server", "channels": []}]
                        with patch.dict(os.environ, {}, clear=True):
                            conn.request(
                                "POST", "/api/channels", '{"refresh": true}', headers,
                            )
                            response = conn.getresponse()
                            self.assertEqual(response.status, 200)
                            self.assertEqual(json.loads(response.read())["servers"][0]["name"], "server")
                            discover.assert_awaited_once_with("bot-secret")
                            discover.reset_mock()
                            with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "env-token"}):
                                conn.request("POST", "/api/channels", '{"refresh": true}', headers)
                                response = conn.getresponse()
                                self.assertEqual(response.status, 200)
                                response.read()
                                discover.assert_awaited_once_with("env-token")

                    conn.request("POST", "/logout", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    response.read()
                    conn.request("GET", "/api/settings", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 401)
                    response.read()
                finally:
                    server.shutdown()
                    thread.join()

    def test_denies_non_owner_and_replayed_oauth_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            with ConfigServer(env_path, port=0) as server:
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    self.addCleanup(conn.close)
                    headers = {"Host": "admin.example.test"}
                    conn.request("GET", "/login", headers=headers)
                    response = conn.getresponse()
                    cookie = SimpleCookie()
                    cookie.load(response.getheader("Set-Cookie"))
                    state = cookie[OAUTH_STATE_COOKIE].value
                    response.read()
                    callback = "/oauth/callback?" + urllib.parse.urlencode({
                        "code": "code",
                        "state": state,
                        "iss": "https://discord.com",
                    })
                    with patch("web.config_ui.discord_oauth_user", new_callable=AsyncMock) as exchange:
                        conn.request(
                            "GET",
                            callback,
                            headers={
                                **headers,
                                "Cookie": f"{OAUTH_STATE_COOKIE}=wrong-state",
                            },
                        )
                        response = conn.getresponse()
                        self.assertEqual(response.status, 400)
                        self.assertIn('data-i18n="expiredSignIn"', response.read().decode("utf-8"))
                        self.assertIn("Max-Age=0", response.getheader("Set-Cookie"))
                        exchange.assert_not_called()

                    invalid_issuer_callback = "/oauth/callback?" + urllib.parse.urlencode({
                        "code": "code",
                        "state": state,
                        "iss": "https://attacker.example",
                    })
                    with patch("web.config_ui.discord_oauth_user", new_callable=AsyncMock) as exchange:
                        conn.request(
                            "GET",
                            invalid_issuer_callback,
                            headers={
                                **headers,
                                "Cookie": f"{OAUTH_STATE_COOKIE}={state}",
                            },
                        )
                        response = conn.getresponse()
                        self.assertEqual(response.status, 400)
                        self.assertIn('data-i18n="invalidSignIn"', response.read().decode("utf-8"))
                        exchange.assert_not_called()

                    with patch(
                        "web.config_ui.discord_oauth_user",
                        new_callable=AsyncMock,
                        return_value={"id": "999", "name": "Not owner"},
                    ):
                        conn.request(
                            "GET",
                            callback,
                            headers={
                                **headers,
                                "Cookie": f"{OAUTH_STATE_COOKIE}={state}",
                            },
                        )
                        response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    self.assertNotIn(
                        ADMIN_SESSION_COOKIE,
                        response.getheader("Set-Cookie", ""),
                    )
                    response.read()

                    conn.request(
                        "GET",
                        callback,
                        headers={
                            **headers,
                            "Cookie": f"{OAUTH_STATE_COOKIE}={state}",
                        },
                    )
                    response = conn.getresponse()
                    self.assertEqual(response.status, 400)
                    response.read()
                finally:
                    server.shutdown()
                    thread.join()

    def test_allowlisted_user_can_login_but_cannot_manage_access(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            write_oauth_settings(env_path)
            save_server_access(
                env_path.with_name("admin_web_server_users.json"),
                {"1": {"999": "Helper"}},
            )
            with ConfigServer(env_path, port=0) as server:
                server.server_catalog = [{"id": "1", "name": "server", "channels": []}]
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    conn = http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=5
                    )
                    self.addCleanup(conn.close)
                    host = "admin.example.test"
                    conn.request("GET", "/login", headers={"Host": host})
                    response = conn.getresponse()
                    oauth_cookie = SimpleCookie()
                    oauth_cookie.load(response.getheader("Set-Cookie"))
                    state = oauth_cookie[OAUTH_STATE_COOKIE].value
                    response.read()
                    callback = "/oauth/callback?" + urllib.parse.urlencode({
                        "code": "authorization-code",
                        "state": state,
                        "iss": "https://discord.com",
                    })
                    with patch(
                        "web.config_ui.discord_oauth_user",
                        new_callable=AsyncMock,
                        return_value={"id": "999", "name": "Helper"},
                    ):
                        conn.request(
                            "GET",
                            callback,
                            headers={
                                "Host": host,
                                "Cookie": f"{OAUTH_STATE_COOKIE}={state}",
                            },
                        )
                        response = conn.getresponse()
                    self.assertEqual(response.status, 303)
                    session_cookie = SimpleCookie()
                    for set_cookie in response.headers.get_all("Set-Cookie"):
                        session_cookie.load(set_cookie)
                    session_id = session_cookie[ADMIN_SESSION_COOKIE].value
                    response.read()

                    headers = {
                        "Host": host,
                        "Cookie": f"{ADMIN_SESSION_COOKIE}={session_id}",
                        "X-Guild-ID": "1",
                    }
                    conn.request("GET", "/api/settings", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    response.read()
                    conn.request("GET", "/api/access-users", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
                    conn.request(
                        "PUT",
                        "/api/access-users",
                        json.dumps({"users": []}),
                        {**headers, "Origin": "https://admin.example.test"},
                    )
                    response = conn.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()

                    owner_conn = http.client.HTTPConnection(
                        "127.0.0.1", server.server_port, timeout=5
                    )
                    self.addCleanup(owner_conn.close)
                    owner_conn.request("GET", "/login", headers={"Host": host})
                    response = owner_conn.getresponse()
                    owner_oauth_cookie = SimpleCookie()
                    owner_oauth_cookie.load(response.getheader("Set-Cookie"))
                    owner_state = owner_oauth_cookie[OAUTH_STATE_COOKIE].value
                    response.read()
                    owner_callback = "/oauth/callback?" + urllib.parse.urlencode({
                        "code": "owner-code",
                        "state": owner_state,
                        "iss": "https://discord.com",
                    })
                    with patch(
                        "web.config_ui.discord_oauth_user",
                        new_callable=AsyncMock,
                        return_value={"id": "456", "name": "Owner"},
                    ):
                        owner_conn.request(
                            "GET",
                            owner_callback,
                            headers={
                                "Host": host,
                                "Cookie": f"{OAUTH_STATE_COOKIE}={owner_state}",
                            },
                        )
                        response = owner_conn.getresponse()
                    owner_session_cookie = SimpleCookie()
                    for set_cookie in response.headers.get_all("Set-Cookie"):
                        owner_session_cookie.load(set_cookie)
                    owner_session_id = owner_session_cookie[ADMIN_SESSION_COOKIE].value
                    response.read()
                    owner_headers = {
                        "Host": host,
                        "Origin": "https://admin.example.test",
                        "Cookie": f"{ADMIN_SESSION_COOKIE}={owner_session_id}",
                        "X-Guild-ID": "1",
                    }
                    owner_conn.request(
                        "PUT",
                        "/api/access-users",
                        json.dumps({"users": []}),
                        owner_headers,
                    )
                    response = owner_conn.getresponse()
                    self.assertEqual(response.status, 200)
                    response.read()

                    conn.request("GET", "/api/settings", headers=headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 401)
                    response.read()
                finally:
                    server.shutdown()
                    thread.join()


class ServerScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.env_path = Path(directory.name) / ".env"
        write_oauth_settings(self.env_path)
        save_configuration(self.env_path.with_name("settings.json"), {
            "servers": {"1": example_settings()["groups"]},
        })
        save_server_access(
            self.env_path.with_name("admin_web_server_users.json"), {"1": {"999": "Helper"}},
        )
        self.server = ConfigServer(self.env_path, port=0)
        self.addCleanup(self.server.server_close)
        self.server.server_catalog = [
            {"id": "1", "name": "First", "channels": [
                {"id": "10", "name": "a"}, {"id": "20", "name": "b"},
            ]},
            {"id": "2", "name": "Second", "channels": [
                {"id": "30", "name": "c"}, {"id": "40", "name": "d"},
            ]},
        ]
        self.server.sessions = {
            "owner": ("456", time.monotonic() + 600),
            "helper": ("999", time.monotonic() + 600),
            "unapproved": ("888", time.monotonic() + 600),
        }
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(
        self, method: str, path: str, session: str, guild: str = "", data: object = None,
    ) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            headers = {
                "Host": "admin.example.test",
                "Origin": "https://admin.example.test",
                "Cookie": f"{ADMIN_SESSION_COOKIE}={session}",
                "X-Guild-ID": guild,
            }
            conn.request(method, path, None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_manual_refresh_uses_fresh_connection_for_authorized_server(self) -> None:
        self.server.live_discovery = Mock(return_value=self.server.server_catalog)
        fresh = [
            {"id": "1", "name": "First", "channels": [{"id": "11", "name": "fresh"}]},
            {"id": "2", "name": "Second", "channels": []},
        ]
        with patch.dict(os.environ, {}, clear=True), \
             patch("web.config_ui.discover_channels", new_callable=AsyncMock, return_value=fresh) as discover:
            status, data = self.request("POST", "/api/channels", "helper", "1", {"refresh": True})
        self.assertEqual(status, 200)
        self.assertEqual(data["servers"], [fresh[0]])
        discover.assert_awaited_once_with("bot-secret")
        self.server.live_discovery.assert_called_once_with()

    def test_isolation_and_per_server_revocation(self) -> None:
        code, result = self.request("GET", "/api/servers", "helper")
        self.assertEqual(code, 200)
        self.assertEqual([server["id"] for server in result["servers"]], ["1"])
        self.assertEqual(self.request("GET", "/api/servers", "unapproved")[0], 401)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "2")[0], 403)
        self.assertEqual(self.request("GET", "/api/settings", "owner", "3")[0], 403)
        self.assertEqual(self.request("GET", "/api/access-users", "helper", "1")[0], 403)

        mixed = {"groups": [{"name": "mixed", "channels": [
            {"id": "10", "language": "en"}, {"id": "30", "language": "de"},
        ]}]}
        settings_path = self.env_path.with_name("settings.json")
        before = settings_path.read_bytes()
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", mixed)[0], 400)
        self.assertEqual(settings_path.read_bytes(), before)
        code, result = self.request("GET", "/api/settings", "helper", "1")
        self.assertEqual(code, 200)
        self.assertEqual(result["groups"], example_settings()["groups"])
        self.assertNotIn("legacy_groups", result)

        second = {"groups": [{"name": "chat", "channels": [
            {"id": "30", "language": "en"}, {"id": "40", "language": "fr"},
        ]}]}
        self.assertEqual(self.request("POST", "/api/settings", "owner", "2", second)[0], 200)
        self.assertEqual(load_channel_groups(settings_path), {
            "@1/chat": [(10, "en"), (20, "de")],
            "@2/chat": [(30, "en"), (40, "fr")],
        })
        self.assertEqual(self.request("PUT", "/api/access-users", "owner", "2", {
            "users": [{"id": "999", "name": "Helper"}],
        })[0], 200)
        self.assertEqual(self.request("PUT", "/api/access-users", "owner", "1", {"users": []})[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[0], 403)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "2")[1]["groups"], second["groups"])
        self.assertEqual(self.request("PUT", "/api/access-users", "owner", "2", {"users": []})[0], 200)
        self.assertEqual(self.request("GET", "/api/servers", "helper")[0], 401)
        self.assertEqual(self.request("POST", "/api/legacy", "owner", "1", {})[0], 404)

    def test_private_translation_access_is_global_and_owner_managed(self) -> None:
        endpoint = "/api/private-translation-users"
        self.assertEqual(self.request("GET", endpoint, "helper")[0], 403)
        self.assertEqual(self.request("PUT", endpoint, "helper", data={"users": []})[0], 403)
        self.assertEqual(self.request("GET", endpoint, "owner"), (200, {"enabled": False, "users": []}))
        users = [{"id": "1234", "name": "Friend"}]
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"users": users}),
                         (200, {"enabled": False, "users": users}))
        path = self.env_path.with_name("private_translation_users.json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"users": users})
        self.assertEqual(self.request("GET", endpoint, "owner", "2"),
                         (200, {"enabled": False, "users": users}))
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"users": [{"id": "456"}]})[0], 400)
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"users": [{"id": "bad"}]})[0], 400)
        self.assertEqual(self.request("GET", endpoint, "owner")[1]["users"], users)
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"users": []})[0], 200)
        self.assertEqual(self.request("GET", endpoint, "owner")[1]["users"], [])

    def test_discord_user_lookup_is_owner_only_and_not_server_scoped(self) -> None:
        endpoint = "/api/discord-user"
        with patch("web.config_ui.discord_username", new_callable=AsyncMock, return_value="friend") as lookup:
            self.assertEqual(self.request("POST", endpoint, "helper", data={"id": "1234"})[0], 403)
            self.assertEqual(self.request("POST", endpoint, "missing", data={"id": "1234"})[0], 401)
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            try:
                conn.request("POST", endpoint, json.dumps({"id": "1234"}), {
                    "Host": "admin.example.test",
                    "Origin": "https://other.example.test",
                    "Cookie": f"{ADMIN_SESSION_COOKIE}=owner",
                })
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
            finally:
                conn.close()
            for user_id in ("0", "01234", "bad", "1" * 21, 1234):
                self.assertEqual(self.request("POST", endpoint, "owner", data={"id": user_id})[0], 400)
            lookup.assert_not_awaited()
            self.assertEqual(self.request("POST", endpoint, "owner", data={"id": "1234"}),
                             (200, {"id": "1234", "name": "friend"}))
            lookup.assert_awaited_once_with("1234", "bot-secret")
            lookup.side_effect = LookupError("Discord user not found.")
            self.assertEqual(self.request("POST", endpoint, "owner", data={"id": "9999"}),
                             (404, {"error": "Discord user not found."}))
            lookup.side_effect = RuntimeError("Could not look up the Discord user. Please try again later.")
            self.assertEqual(self.request("POST", endpoint, "owner", data={"id": "1234"})[0], 502)

    def test_resolved_username_can_be_saved_for_both_access_types(self) -> None:
        requests = []
        with patch.dict(os.environ, {}, clear=True), \
             patch("web.config_ui.aiohttp.ClientSession", side_effect=lambda **kwargs: FakeOAuthSession(
                 [FakeOAuthResponse(200, {"id": "1234", "username": "friend"})], requests, **kwargs,
             )):
            code, user = self.request("POST", "/api/discord-user", "owner", data={"id": "1234"})
        self.assertEqual((code, user), (200, {"id": "1234", "name": "friend"}))
        existing = {"id": "999", "name": "Helper"}
        self.assertEqual(self.request("PUT", "/api/access-users", "owner", "1",
                                      {"users": [existing, user]})[1]["users"], [existing, user])
        self.assertEqual(self.request("PUT", "/api/private-translation-users", "owner",
                                      data={"users": [user]})[1]["users"], [user])
        self.assertEqual(requests[0][2], {"Authorization": "Bot bot-secret"})

    def test_private_translation_enablement_migrates_and_preserves_users(self) -> None:
        endpoint = "/api/private-translation-users"
        path = self.env_path.with_name("private_translation_users.json")
        users = [{"id": "1234", "name": "Friend"}]
        path.write_text(json.dumps({"users": users}), encoding="utf-8")
        self.server.private_translation_default_enabled = True
        self.assertEqual(self.request("GET", endpoint, "owner")[1], {"enabled": True, "users": users})
        self.assertEqual(self.request("PUT", endpoint, "helper", data={"enabled": False})[0], 403)
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"enabled": False})[1],
                         {"enabled": False, "users": users})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"enabled": False, "users": users})
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"users": []})[1],
                         {"enabled": False, "users": []})
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"enabled": "true"})[0], 400)
        self.assertEqual(self.request("PUT", endpoint, "owner", data={"enabled": True})[1],
                         {"enabled": True, "users": []})

    def test_single_channels_are_scoped_validated_and_preserved_for_old_clients(self) -> None:
        settings_path = self.env_path.with_name("settings.json")
        first = {"groups": [], "single_channels": [{"id": "10", "languages": ["en", "de"]}]}
        before = settings_path.read_bytes()
        overlapping = {**first, "groups": example_settings()["groups"]}
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", overlapping)[0], 400)
        self.assertEqual(settings_path.read_bytes(), before)
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", first)[0], 200)
        second = {"groups": [], "single_channels": [{"id": "30", "languages": ["fr", "ru"]}]}
        self.assertEqual(self.request("POST", "/api/settings", "owner", "2", second)[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[1]["single_channels"],
                         first["single_channels"])

        multi = {"groups": [], "single_channels": [{"id": "10", "languages": ["en", "de", "fr", "es", "el"]}]}
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", multi)[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[1]["single_channels"],
                         multi["single_channels"])
        self.assertEqual(self.request("GET", "/api/settings", "helper", "2")[0], 403)
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {"groups": []})[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "owner", "2")[1]["single_channels"],
                         second["single_channels"])
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[1]["single_channels"],
                         multi["single_channels"])

        invalid = [
            [{"id": "30", "languages": ["en", "de"]}],
            [{"id": "10", "languages": ["en", "English"]}],
            [{"id": "10", "languages": ["en", "de", "fr", "es", "it", "ru"]}],
            [{"id": "10", "languages": ["en", "de", "French", "fr"]}],
            [{"id": "10", "languages": ["en"]}],
            [{"id": "0", "languages": ["en", "de"]}],
            [{"id": "10", "languages": ["en", "de"]}, {"id": "010", "languages": ["fr", "de"]}],
        ]
        before = settings_path.read_bytes()
        for entries in invalid:
            with self.subTest(entries=entries):
                self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {
                    "groups": [], "single_channels": entries,
                })[0], 400)
                self.assertEqual(settings_path.read_bytes(), before)
        overlapping = {"groups": [{"name": "chat", "channels": [
            {"id": "10", "language": "en"}, {"id": "20", "language": "de"},
        ]}]}
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", overlapping)[0], 400)
        self.assertEqual(settings_path.read_bytes(), before)
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {
            "groups": [], "single_channels": [],
        })[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "owner", "2")[1]["single_channels"],
                         second["single_channels"])

    def test_glossaries_are_scoped_and_preserved_for_old_clients(self) -> None:
        first = [{"source_language": "en", "target_language": "de",
                  "source_term": "quest", "target_term": "Aufgabe"}]
        second = [{"source_language": "fr", "target_language": "ru",
                   "source_term": "chat", "target_term": "кот"}]
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {
            "groups": [], "glossary": first,
        })[0], 200)
        self.assertEqual(self.request("POST", "/api/settings", "owner", "2", {
            "groups": [], "glossary": second,
        })[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[1]["glossary"], first)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "2")[0], 403)
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {"groups": []})[0], 200)
        self.assertEqual(self.request("GET", "/api/settings", "helper", "1")[1]["glossary"], first)
        self.assertEqual(self.request("GET", "/api/settings", "owner", "2")[1]["glossary"], second)
        before = self.env_path.with_name("settings.json").read_bytes()
        self.assertEqual(self.request("POST", "/api/settings", "helper", "1", {
            "groups": [], "glossary": [{**first[0], "target_term": ""}],
        })[0], 400)
        self.assertEqual(self.env_path.with_name("settings.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
