import asyncio
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from config_ui import (
    ConfigServer, available_languages, discover_channels, public_settings, read_settings,
    save_settings,
)
from main import build_group_translation_routes, load_channel_groups


def example_settings() -> dict:
    return {
        "groups": [{"name": "chat", "channels": [
            {"id": "10", "language": "en"}, {"id": "20", "language": "de"},
            {"id": "", "language": ""},
        ]}],
    }


class ConfigTests(unittest.TestCase):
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
            data = example_settings()
            data.update({"token": "replacement", "model": "replacement"})
            save_settings(channels_path, data)
            data["groups"][0]["channels"][1]["language"] = "ru"
            save_settings(channels_path, data)
            saved = read_settings(path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(saved["DISCORD_BOT_TOKEN"], "bot-secret")
            self.assertEqual(saved["GEMINI_API_KEY"], "api-secret")
            self.assertNotIn("replacement", channels_path.read_text(encoding="utf-8"))
            self.assertNotIn("CHAT_CHANNEL_A_ID", saved)
            self.assertNotIn("TRANSLATION_GROUPS", saved)
            with patch.dict(os.environ, {"CHANNEL_A_ID": "999"}, clear=True):
                self.assertEqual(load_channel_groups(channels_path), {"chat": [(10, "en"), (20, "ru")]})
            public = json.dumps(public_settings(saved, channels_path))
            self.assertNotIn("bot-secret", public)
            self.assertNotIn("api-secret", public)

    def test_invalid_configuration_does_not_change_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            channels_path = path.with_name("settings.json")
            data = example_settings()
            save_settings(channels_path, data)
            channels_before = channels_path.read_bytes()
            data["groups"][0]["channels"][1]["id"] = "10"
            with self.assertRaises(ValueError):
                save_settings(channels_path, data)
            self.assertFalse(path.exists())
            self.assertEqual(channels_path.read_bytes(), channels_before)

    def test_multiple_channels_roundtrip_and_create_all_routes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = example_settings()
            data["groups"][0]["channels"].extend([
                {"id": "30", "language": "fr"},
                {"id": "40", "language": "es"},
                {"id": "50", "language": "it"},
            ])
            save_settings(path, data)
            groups = load_channel_groups(path)
            self.assertEqual(groups["chat"], [
                (10, "en"), (20, "de"), (30, "fr"), (40, "es"), (50, "it"),
            ])
            routes = build_group_translation_routes(groups)
            self.assertEqual(len(routes), 20)
            self.assertEqual(
                {(route.source_channel_id, route.target_channel_id) for route in routes},
                {(source, target) for source in (10, 20, 30, 40, 50)
                 for target in (10, 20, 30, 40, 50) if source != target},
            )
            self.assertEqual(public_settings({}, path)["groups"], data["groups"])

    def test_additional_channels_reject_partial_or_duplicate_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = example_settings()
            data["groups"][0]["channels"].append({"id": "30", "language": ""})
            with self.assertRaises(ValueError):
                save_settings(path, data)
            data["groups"][0]["channels"][-1] = {"id": "20", "language": "fr"}
            with self.assertRaises(ValueError):
                save_settings(path, data)
            data["groups"][0]["channels"][-1] = {"id": "30", "language": "fr"}
            data["groups"].append({"name": "other", "channels": [
                {"id": "30", "language": "fr"}, {"id": "40", "language": "es"},
            ]})
            with self.assertRaisesRegex(ValueError, "only one translation group"):
                save_settings(path, data)
            self.assertFalse(path.exists())

    def test_existing_unprefixed_group_is_loaded(self) -> None:
        settings = {"CHANNEL_A_ID": "10", "CHANNEL_A_LANGUAGE": "en",
                    "CHANNEL_B_ID": "20", "CHANNEL_B_LANGUAGE": "de"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            self.assertEqual(public_settings(settings, path)["groups"][0]["channels"][0]["id"], "10")
            with patch.dict(os.environ, settings, clear=True):
                self.assertEqual(load_channel_groups(path), {"default": [(10, "en"), (20, "de")]})

    def test_invalid_saved_file_does_not_fall_back_to_env(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_channel_groups(path)

    def test_saving_migrated_channels_keeps_legacy_values_inactive(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            channels_path = path.with_name("settings.json")
            path.write_text(
                "CHANNEL_A_ID=10\nCHANNEL_A_LANGUAGE=en\n"
                "CHANNEL_B_ID=20\nCHANNEL_B_LANGUAGE=de\n",
                encoding="utf-8",
            )
            data = example_settings()
            save_settings(channels_path, data)
            settings = read_settings(path)
            self.assertEqual(settings["CHANNEL_A_ID"], "10")
            self.assertEqual(public_settings(settings, channels_path)["groups"][0]["name"], "chat")

    def test_language_list_includes_names_and_codes(self) -> None:
        languages = {language["code"]: language for language in available_languages()}
        self.assertEqual(len(languages), 30)
        self.assertEqual(languages["de"]["localized"], "Deutsch")
        self.assertEqual(languages["en"]["name"], "English")
        self.assertEqual(languages["yue"]["name"], "Yue Chinese")
        self.assertNotIn("eo", languages)

    def test_existing_language_outside_list_remains_configured(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = example_settings()
            data["groups"][0]["channels"][0]["language"] = "eo"
            save_settings(path, data)
            self.assertEqual(public_settings({}, path)["groups"][0]["channels"][0]["language"], "eo")


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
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

            async def close(self) -> None:
                self.closed.set()

        with patch("config_ui.discord.Client", FakeClient):
            servers = await discover_channels("test-token")
        self.assertEqual(servers, [{"id": "1", "name": "Server", "channels": [
            {"id": "10", "name": "channel-10", "category": "General"},
        ]}])


class HttpTests(unittest.TestCase):
    def test_access_control_and_save(self) -> None:
        with tempfile.TemporaryDirectory() as directory, ConfigServer(Path(directory) / ".env") as server:
            server.env_path.write_text(
                "DISCORD_BOT_TOKEN=bot-secret\nGEMINI_API_KEY=api-secret\n",
                encoding="utf-8",
            )
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                self.addCleanup(conn.close)
                conn.request("GET", "/api/settings")
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                headers = {"X-UI-Token": server.token, "Content-Type": "application/json"}
                conn.request("POST", "/api/settings", json.dumps(example_settings()), headers)
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                headers["Origin"] = f"http://127.0.0.1:{server.server_port}"
                conn.request("POST", "/api/settings", json.dumps(example_settings()), headers)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                response.read()
                conn.request("GET", "/api/settings", headers={"X-UI-Token": server.token})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                payload = response.read().decode()
                self.assertNotIn("api-secret", payload)
                self.assertNotIn("bot-secret", payload)
                conn.request("GET", "/api/languages", headers={"X-UI-Token": server.token})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("de", {language["code"] for language in json.loads(response.read())["languages"]})
                with patch("config_ui.discover_channels", new_callable=AsyncMock) as discover:
                    discover.return_value = [{"name": "server", "channels": []}]
                    with patch.dict(os.environ, {}, clear=True):
                        conn.request("POST", "/api/channels", json.dumps({"token": "ignored"}), headers)
                        response = conn.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(json.loads(response.read())["servers"][0]["name"], "server")
                        discover.assert_awaited_once_with("bot-secret")
                        discover.reset_mock()
                        with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "env-token"}):
                            conn.request("POST", "/api/channels", "{}", headers)
                            response = conn.getresponse()
                            self.assertEqual(response.status, 200)
                            response.read()
                            discover.assert_awaited_once_with("env-token")
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
