from __future__ import annotations

import asyncio
from collections.abc import Callable
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from main import (
    GeminiTranslator,
    OpenAITranslator,
    ChannelSettings,
    ChannelTranslator,
    MessageStore,
    SingleChannel,
    TranslationClient,
    TranslationBatch,
    TranslationRoute,
    build_group_translation_routes,
    build_translation_routes,
    channel_settings_from_data,
    configured_translator_factory,
    log_bot_ready,
    message_group_in_guild,
    retry_discord_request,
    routes_for_available_guilds,
    run_bot,
    required_channel_id,
    split_message,
    TRANSLATION_SEGMENT_MARKER,
    translate_preserving_tokens,
)


class HelperTests(unittest.TestCase):
    def test_single_channel_settings_reject_cross_server_duplicates_and_bad_server_ids(self) -> None:
        entry = {"id": "10", "languages": ["en", "de"]}
        self.assertEqual(
            channel_settings_from_data({"groups": [], "single_channels": {"1": [entry]}}).single_channels,
            {10: SingleChannel(1, ("en", "de"))},
        )
        for servers in ({"1": [entry], "2": [entry]}, {"01": [entry]}, {"1": "invalid"}):
            with self.subTest(servers=servers), self.assertRaises(ValueError):
                channel_settings_from_data({"groups": [], "single_channels": servers})

    def test_required_channel_id_parses_positive_integer(self) -> None:
        with patch.dict(os.environ, {"TEST_CHANNEL_ID": " 12345 "}):
            self.assertEqual(required_channel_id("TEST_CHANNEL_ID"), 12345)

    def test_required_channel_id_rejects_missing_or_invalid_value(self) -> None:
        for value in ("", "not-an-id", "0", "-1"):
            with self.subTest(value=value), patch.dict(
                os.environ, {"TEST_CHANNEL_ID": value}
            ):
                with self.assertRaises(ValueError):
                    required_channel_id("TEST_CHANNEL_ID")

    def test_configured_groups_keep_channel_sets_separate(self) -> None:
        groups = {
            "@1/chat": [(10, "ru"), (20, "en")],
            "@1/important": [(30, "ru"), (40, "en")],
        }
        routes = build_group_translation_routes(groups)
        self.assertEqual(
            {
                (route.source_channel_id, route.target_channel_id)
                for route in routes
            },
            {(10, 20), (20, 10), (30, 40), (40, 30)},
        )

    def test_route_builder_creates_every_direction_for_three_channels(self) -> None:
        routes = build_translation_routes([(10, "ru"), (20, "en"), (30, "de")])

        self.assertEqual(len(routes), 6)
        self.assertEqual(
            {(route.source_channel_id, route.target_channel_id) for route in routes},
            {(10, 20), (10, 30), (20, 10), (20, 30), (30, 10), (30, 20)},
        )

    def test_split_message_respects_limit_and_reassembles_text(self) -> None:
        text = "one two three four five"
        chunks = split_message(text, limit=9)

        self.assertTrue(all(len(chunk) <= 9 for chunk in chunks))
        self.assertEqual(" ".join(chunks), text)

    def test_split_message_handles_empty_and_unbroken_text(self) -> None:
        self.assertEqual(split_message(""), [])
        self.assertEqual(split_message("abcdefgh", limit=3), ["abc", "def", "gh"])

    def test_local_header_preserves_first_line_markdown_and_normalizes_language_codes(self) -> None:
        markdown = "## Status\n\n- Item\n```text\nexample\n```"
        self.assertEqual(
            ChannelTranslator.format_local_translation(markdown, "German", "eng"),
            ["🌐 DE → EN\n\n" + markdown],
        )
        self.assertEqual(
            ChannelTranslator.format_local_translation("# Heading", "yue", "eo"),
            ["🌐 YUE → EO\n\n# Heading"],
        )
        chunks = ChannelTranslator.format_local_translation("word " * 800, "de", "en")
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 1900 for chunk in chunks))
        self.assertEqual(sum("🌐" in chunk for chunk in chunks), 1)

    def test_translation_preserves_custom_emotes_and_urls(self) -> None:
        calls: list[str] = []
        emote = "<a:dance:123456789012345678>"

        def fake_translate(text: str) -> str:
            calls.append(text)
            return text.upper()

        url = "https://example.test/hello"
        translated = translate_preserving_tokens(
            f"привет {emote} {url} мир",
            fake_translate,
        )

        self.assertEqual(translated, f"ПРИВЕТ {emote} {url} МИР")
        self.assertEqual(calls, [f"привет{TRANSLATION_SEGMENT_MARKER}мир"])

    def test_media_and_emoji_only_skip_translation(self) -> None:
        messages = (
            "❤️ 👨‍👩‍👧‍👦 🇩🇪 1️⃣ 👍🏽 !",
            "😀 https://tenor.com/view/example-gif-123",
            "<a:dance:123456789012345678> https://example.test/animation.gif",
            "123, 45.67",
            "<@123> <@!456> <@&789> <#123> <t:123:F> </help:123> @everyone @here",
            "`print('hello')`",
            "```python\nprint('hello')\n```",
        )
        for message in messages:
            with self.subTest(message=message):
                def unexpected_call(text: str) -> str:
                    self.fail(f"Translation called for {text!r}")

                self.assertEqual(translate_preserving_tokens(message, unexpected_call), message)

    def test_only_translates_text_around_discord_markup_and_code(self) -> None:
        calls: list[str] = []
        text = "hello <@123> `print('hello')` <t:123:F> world"

        def fake_translate(part: str) -> str:
            calls.append(part)
            return part.upper()

        self.assertEqual(
            translate_preserving_tokens(text, fake_translate),
            "HELLO <@123> `print('hello')` <t:123:F> WORLD",
        )
        self.assertEqual(
            calls,
            [f"hello{TRANSLATION_SEGMENT_MARKER}world"],
        )

    def test_translation_falls_back_when_batch_marker_is_not_preserved(self) -> None:
        calls: list[str] = []
        marker = TRANSLATION_SEGMENT_MARKER

        def fake_translate(text: str) -> str:
            calls.append(text)
            if marker in text:
                return "HELLOWORLD"
            return text.upper()

        self.assertEqual(
            translate_preserving_tokens("hello <@123> world", fake_translate),
            "HELLO <@123> WORLD",
        )
        self.assertEqual(calls, [f"hello{marker}world", "hello", "world"])

    def test_text_with_emoji_is_still_translated(self) -> None:
        calls: list[str] = []

        def fake_translate(text: str) -> str:
            calls.append(text)
            return text.upper()

        self.assertEqual(translate_preserving_tokens("hello 👍🏽", fake_translate), "HELLO 👍🏽")
        self.assertEqual(calls, ["hello 👍🏽"])

    def test_non_latin_text_is_still_translated(self) -> None:
        calls: list[str] = []
        self.assertEqual(
            translate_preserving_tokens("你好 123", lambda text: calls.append(text) or "hello 123"),
            "hello 123",
        )
        self.assertEqual(calls, ["你好 123"])

    def test_translation_discards_pathologically_repeated_model_output(self) -> None:
        repeated_output = " ".join(["hi"] * 100)

        with self.assertLogs("discord_translator", level="WARNING"):
            translated = translate_preserving_tokens("hi", lambda _: repeated_output)

        self.assertEqual(translated, "hi")

    def test_translation_keeps_normal_repeated_words(self) -> None:
        translated = translate_preserving_tokens(
            "very very nice",
            lambda _: "very very nice",
        )

        self.assertEqual(translated, "very very nice")

    def test_ready_log_matches_all_format_arguments(self) -> None:
        with self.assertLogs("discord_translator", level="INFO") as captured:
            log_bot_ready("test-bot", [(10, "en"), (20, "ru")])

        self.assertIn("10 (en) <-> 20 (ru)", captured.output[0])


class FakeMessage:
    def __init__(
        self,
        message_id: int,
        channel: FakeChannel,
        content: str,
        *,
        author: SimpleNamespace | None = None,
        attachments: list[object] | None = None,
        embeds: list[object] | None = None,
    ) -> None:
        self.id = message_id
        self.channel = channel
        self.content = content
        self.reference: SimpleNamespace | None = None
        self.author = author or SimpleNamespace(bot=True, display_name="Translator")
        self.attachments = attachments or []
        self.embeds = embeds or []
        self.reactions_added: list[object] = []
        self.reactions_removed: list[tuple[object, object]] = []
        self.send_kwargs: dict[str, object] = {}
        self.deleted = False

    async def edit(self, *, content: str, attachments: list[object], **kwargs: object) -> None:
        self.content = content
        self.attachments = attachments

    async def delete(self) -> None:
        self.deleted = True

    async def add_reaction(self, emoji: object) -> None:
        self.reactions_added.append(emoji)

    async def remove_reaction(self, emoji: object, member: object) -> None:
        self.reactions_removed.append((emoji, member))


class FakeChannel:
    def __init__(self, channel_id: int) -> None:
        self.id = channel_id
        self.guild = SimpleNamespace(id=1, unavailable=False)
        self.messages: dict[int, FakeMessage] = {}
        self.sent: list[FakeMessage] = []
        self.available_webhooks: list[FakeWebhook] = []
        self.webhook_forbidden = False
        self.next_message_id = channel_id * 100

    async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
        return self.record_message(content, kwargs)

    async def fetch_message(self, message_id: int) -> FakeMessage:
        return self.messages[message_id]

    def record_message(
        self,
        content: str,
        kwargs: dict[str, object],
    ) -> FakeMessage:
        self.next_message_id += 1
        message = FakeMessage(self.next_message_id, self, content)
        message.send_kwargs = kwargs
        self.messages[message.id] = message
        self.sent.append(message)
        return message

    async def webhooks(self) -> list[FakeWebhook]:
        if self.webhook_forbidden:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"message": "Missing Permissions", "code": 50013},
            )
        return self.available_webhooks

    async def create_webhook(self, *, name: str) -> FakeWebhook:
        if self.webhook_forbidden:
            raise discord.Forbidden(
                SimpleNamespace(status=403, reason="Forbidden"),
                {"message": "Missing Permissions", "code": 50013},
            )
        webhook = FakeWebhook(self, name=name)
        self.available_webhooks.append(webhook)
        return webhook


class FakeWebhook:
    def __init__(self, channel: FakeChannel, *, name: str) -> None:
        self.channel = channel
        self.name = name
        self.user = SimpleNamespace(id=999)

    async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
        return self.channel.record_message(content, kwargs)

    async def fetch_message(self, message_id: int) -> FakeMessage:
        return await self.channel.fetch_message(message_id)


class FakeClient:
    def __init__(self) -> None:
        self.channels = {channel_id: FakeChannel(channel_id) for channel_id in (10, 20, 30)}
        self.user = SimpleNamespace(id=999)

    def get_channel(self, channel_id: int) -> FakeChannel | None:
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int) -> FakeChannel:
        return self.channels[channel_id]


def make_source_message(
    channel: FakeChannel,
    *,
    message_id: int = 123,
    content: str = "Hello",
    attachments: list[object] | None = None,
    embeds: list[object] | None = None,
    reference: SimpleNamespace | None = None,
) -> FakeMessage:
    author = SimpleNamespace(
        bot=False,
        display_name="Tester",
        display_avatar=SimpleNamespace(url="https://example.test/avatar.png"),
    )
    message = FakeMessage(
        message_id,
        channel,
        content,
        author=author,
        attachments=attachments,
        embeds=embeds,
    )
    message.reference = reference
    channel.messages[message_id] = message
    return message


class TranslatorTests(unittest.IsolatedAsyncioTestCase):
    def make_translator(
        self,
        *,
        client: FakeClient | None = None,
        channels: list[tuple[int, str]] | None = None,
        translator_factory: Callable[..., TranslationClient] | None = None,
    ) -> tuple[ChannelTranslator, FakeClient, MessageStore]:
        fake_client = client or FakeClient()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        store = MessageStore(os.path.join(temp_dir.name, "state.sqlite3"))
        self.addCleanup(store.close)

        routes = build_translation_routes(channels or [(10, "en"), (20, "ru"), (30, "de")])
        factory = translator_factory or DirectionalTranslator

        def batch_factory(*, source: str, target: str):
            instance = factory(source=source, target=target)
            if hasattr(instance, "translate_many"):
                return instance

            class TestBatchAdapter:
                def translate_many(self, segments, targets):
                    return TranslationBatch(source, {
                        language: [
                            segment if language == source else
                            factory(source=source, target=language).translate(segment)
                            for segment in segments
                        ]
                        for language in targets
                    })

            return TestBatchAdapter()

        translator = ChannelTranslator(
            fake_client,
            routes,
            store,
            translator_factory=batch_factory,
        )
        return translator, fake_client, store

    async def test_server_boundaries_for_routes_and_saved_messages(self) -> None:
        _, client, store = self.make_translator()
        client.channels[10].guild = SimpleNamespace(id=1, unavailable=False)
        client.channels[20].guild = SimpleNamespace(id=1, unavailable=False)
        client.channels[30].guild = SimpleNamespace(id=2, unavailable=False)
        routes = routes_for_available_guilds(client, {
            "@1/chat": [(10, "en"), (20, "de"), (30, "fr")],
            "@2/incorrect": [(10, "en"), (30, "fr")],
        })
        self.assertEqual(
            {(route.source_channel_id, route.target_channel_id) for route in routes},
            {(10, 20), (20, 10)},
        )
        group_id = store.create_group(123, 10)
        store.add_copy(group_id, 456, 20)
        self.assertTrue(message_group_in_guild(client, store, 123, 1))
        store.add_copy(group_id, 789, 30)
        self.assertFalse(message_group_in_guild(client, store, 123, 1))
        self.assertFalse(message_group_in_guild(client, store, 789, 2))
        self.assertFalse(message_group_in_guild(client, store, 123, None))
        client.channels.pop(30)
        self.assertFalse(message_group_in_guild(client, store, 123, 1))

    async def test_translates_to_every_other_channel(self) -> None:
        translator, client, store = self.make_translator()
        source = make_source_message(client.channels[10])

        await translator.on_message(source)

        self.assertEqual(len(client.channels[20].sent), 1)
        self.assertEqual(len(client.channels[30].sent), 1)
        self.assertEqual(client.channels[20].sent[0].content, "en>ru:Hello")
        self.assertEqual(client.channels[30].sent[0].content, "en>de:Hello")
        self.assertEqual(
            client.channels[20].sent[0].send_kwargs["username"],
            "Tester",
        )
        group = store.group_for_message(source.id)
        self.assertIsNotNone(group)
        self.assertEqual(len(group[1]), 3)

    async def test_one_openai_request_translates_all_channels_and_replies_locally(self) -> None:
        class Attachment:
            filename = "image.png"

            async def to_file(self, *, use_cached: bool) -> discord.File:
                return discord.File(io.BytesIO(b"image"), filename=self.filename)

        fake_client = FakeClient()
        fake_client.channels[40] = FakeChannel(40)
        translator, client, store = self.make_translator(
            client=fake_client,
            channels=[(10, "en"), (20, "de"), (30, "ru"), (40, "ru")],
            translator_factory=lambda *, source, target: OpenAITranslator(
                source=source, target=target, api_key="secret", model="test-model",
            ),
        )
        original = "Hallo <@123> https://example.test `code` Welt"
        result = {
            "detected_language": "de",
            "translations": {"de": ["Hallo", "Welt"], "en": ["Hello", "world"], "ru": ["Привет", "мир"]},
        }
        response = json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(result, ensure_ascii=False),
        }}]}).encode()
        source = make_source_message(client.channels[10], content=original, attachments=[Attachment()])
        with patch("main.urllib.request.urlopen", return_value=io.BytesIO(response)) as urlopen:
            await translator.on_message(source)

        self.assertEqual(urlopen.call_count, 1)
        body = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(json.loads(body["messages"][1]["content"]), {
            "segments": ["Hallo", "Welt"], "target_languages": ["de", "en", "ru"],
        })
        self.assertEqual(client.channels[20].sent[0].content, original)
        for channel in (30, 40):
            self.assertEqual(
                client.channels[channel].sent[0].content,
                "Привет <@123> https://example.test `code` мир",
            )
        local = client.channels[10].sent[0]
        self.assertEqual(local.content, "🌐 DE → EN\n\nHello <@123> https://example.test `code` world")
        self.assertIs(local.send_kwargs["reference"], source)
        self.assertFalse(local.send_kwargs["mention_author"])
        self.assertNotIn("files", local.send_kwargs)
        self.assertEqual(client.channels[20].sent[0].send_kwargs["files"][0].filename, "image.png")
        self.assertEqual(len(store.group_for_message(source.id)[1]), 5)

    async def test_local_reply_tracks_edits_and_is_removed_when_no_longer_needed(self) -> None:
        calls = []

        class ChangingLanguageTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                text = segments[0]
                calls.append(text)
                detected = "en" if text == "Hello" else "de"
                return TranslationBatch(detected, {
                    language: [text if language == detected else f"{language}:{text}"]
                    for language in targets
                })

        translator, client, store = self.make_translator(
            channels=[(10, "en"), (20, "de")],
            translator_factory=ChangingLanguageTranslator,
        )
        source = make_source_message(client.channels[10], content="Hello")
        await translator.on_message(source)
        self.assertEqual(client.channels[10].sent, [])

        payload = SimpleNamespace(message_id=source.id, channel_id=source.channel.id)
        source.content = "Hallo"
        await translator.on_raw_message_edit(payload)
        local = client.channels[10].sent[0]
        self.assertEqual(local.content, "🌐 DE → EN\n\nen:Hallo")
        self.assertIs(local.send_kwargs["reference"], source)
        self.assertEqual(client.channels[20].sent[0].content, "Hallo")

        source.content = "Guten Tag"
        await translator.on_raw_message_edit(payload)
        self.assertEqual(local.content, "🌐 DE → EN\n\nen:Guten Tag")
        self.assertEqual(len(client.channels[10].sent), 1)

        source.content = "Hello"
        await translator.on_raw_message_edit(payload)
        self.assertTrue(local.deleted)
        self.assertIsNone(store.group_for_message(local.id))
        self.assertIsNotNone(store.group_for_message(source.id))
        source.content = "Hallo"
        await translator.on_raw_message_edit(payload)
        new_local = client.channels[10].sent[1]
        await translator.on_raw_message_delete(SimpleNamespace(message_id=source.id))
        self.assertTrue(new_local.deleted)
        self.assertTrue(client.channels[20].sent[0].deleted)
        self.assertIsNone(store.group_for_message(source.id))
        self.assertEqual(calls, ["Hello", "Hallo", "Guten Tag"])

    async def test_uncertain_language_does_not_create_local_reply(self) -> None:
        class UncertainTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                return TranslationBatch(None, {language: [f"{language}:{segments[0]}"] for language in targets})

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "de")], translator_factory=UncertainTranslator,
        )
        await translator.on_message(make_source_message(client.channels[10], content="ok"))
        self.assertEqual(client.channels[10].sent, [])
        self.assertEqual(client.channels[20].sent[0].content, "de:ok")

    async def test_does_not_reply_when_detected_language_differs_but_text_is_unchanged(self) -> None:
        class SameTextTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                return TranslationBatch("de", {language: list(segments) for language in targets})

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "de")], translator_factory=SameTextTranslator,
        )
        await translator.on_message(make_source_message(client.channels[10], content="OK"))
        self.assertEqual(client.channels[10].sent, [])
        self.assertEqual(client.channels[20].sent[0].content, "OK")

    async def test_language_codes_and_names_are_compared_as_equivalent(self) -> None:
        requested = []

        class AliasTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                requested.append(targets)
                return TranslationBatch("eng", {language: [f"{language}:{segments[0]}"] for language in targets})

        translator, client, _ = self.make_translator(
            channels=[(10, "English"), (20, "de"), (30, "en")], translator_factory=AliasTranslator,
        )
        await translator.on_message(make_source_message(client.channels[10], content="Hello"))
        self.assertEqual(client.channels[10].sent, [])
        self.assertEqual(client.channels[20].sent[0].content, "de:Hello")
        self.assertEqual(client.channels[30].sent[0].content, "Hello")
        self.assertEqual(requested, [["de", "en"]])

    async def test_single_channel_translates_both_directions_and_tracks_edits(self) -> None:
        calls = []

        class DetectingTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                text = segments[0]
                calls.append((text, targets))
                detected = {"Hello": "eng", "Hallo": "de", "Bonjour": "fr"}.get(text)
                return TranslationBatch(detected, {
                    language: [f"{language}:{text}"] for language in targets
                })

        translator, client, store = self.make_translator(translator_factory=DetectingTranslator)
        translator.routes.clear()
        translator.single_channels = {10: ("en", "de")}
        source = make_source_message(client.channels[10], content="Hello", attachments=[object()])
        await translator.on_message(source)
        local = client.channels[10].sent[0]
        self.assertEqual(local.content, "🌐 EN → DE\n\nde:Hello")
        self.assertIs(local.send_kwargs["reference"], source)
        self.assertNotIn("files", local.send_kwargs)
        self.assertEqual(calls, [("Hello", ["de", "en"])])

        payload = SimpleNamespace(message_id=source.id, channel_id=10)
        source.content = "Hallo"
        await translator.on_raw_message_edit(payload)
        self.assertEqual(local.content, "🌐 DE → EN\n\nen:Hallo")
        emoji = SimpleNamespace(id=None, name="👍")
        await translator.on_raw_reaction_add(SimpleNamespace(user_id=1234, message_id=source.id, emoji=emoji))
        self.assertEqual(local.reactions_added, [emoji])

        source.content = "Bonjour"
        await translator.on_raw_message_edit(payload)
        self.assertTrue(local.deleted)
        source.content = "Hello"
        await translator.on_raw_message_edit(payload)
        replacement = client.channels[10].sent[-1]
        self.assertEqual(replacement.content, "🌐 EN → DE\n\nde:Hello")
        await translator.on_raw_message_delete(SimpleNamespace(message_id=source.id))
        self.assertTrue(replacement.deleted)
        self.assertIsNone(store.group_for_message(source.id))

    async def test_single_channel_skips_unknown_and_protected_text_but_tracks_edits(self) -> None:
        calls = []

        class UncertainTranslator:
            def __init__(self, **kwargs):
                pass

            def translate_many(self, segments, targets):
                calls.append(segments[0])
                detected = "de" if segments[0] == "Hallo" else None
                return TranslationBatch(detected, {language: [f"{language}:{segments[0]}"] for language in targets})

        translator, client, _ = self.make_translator(translator_factory=UncertainTranslator)
        translator.routes.clear()
        translator.single_channels = {10: ("en", "de")}
        source = make_source_message(client.channels[10], content="ok")
        await translator.on_message(source)
        self.assertEqual(client.channels[10].sent, [])
        source.content = "Hallo"
        await translator.on_raw_message_edit(SimpleNamespace(message_id=source.id, channel_id=10))
        self.assertEqual(client.channels[10].sent[0].content, "🌐 DE → EN\n\nen:Hallo")
        await translator.on_message(make_source_message(client.channels[10], message_id=124, content="`hello`"))
        self.assertEqual(calls, ["ok", "Hallo"])

    async def test_invalid_batch_response_logs_failure_without_sending_copies(self) -> None:
        translator, client, store = self.make_translator(
            channels=[(10, "en"), (20, "de")],
            translator_factory=lambda *, source, target: OpenAITranslator(
                source=source, target=target, api_key="secret", model="test-model",
            ),
        )
        source = make_source_message(client.channels[10])
        body = json.dumps({"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"detected_language": "en", "translations": {}}),
        }}]}).encode()
        with patch("main.urllib.request.urlopen", return_value=io.BytesIO(body)), \
             self.assertLogs("discord_translator", level="ERROR"):
            await translator.on_message(source)
        self.assertEqual(client.channels[10].sent + client.channels[20].sent, [])
        self.assertIsNone(store.group_for_message(source.id))

    async def test_reuses_cached_translation_for_same_language_and_text(self) -> None:
        translations: list[tuple[str, str, str]] = []

        class CountingTranslator:
            def __init__(self, *, source: str, target: str) -> None:
                self.source = source
                self.target = target

            def translate(self, text: str) -> str:
                translations.append((self.source, self.target, text))
                return f"{self.source}>{self.target}:{text}"

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru"), (30, "ru")],
            translator_factory=CountingTranslator,
        )
        await translator.on_message(make_source_message(client.channels[10], message_id=501))
        await translator.on_message(make_source_message(client.channels[10], message_id=502))

        self.assertEqual(len(translations), 1)
        self.assertEqual(len(client.channels[20].sent), 2)
        self.assertEqual(len(client.channels[30].sent), 2)
        self.assertEqual(
            [message.content for message in client.channels[20].sent],
            ["en>ru:Hello", "en>ru:Hello"],
        )

    async def test_translates_to_more_than_three_channels(self) -> None:
        fake_client = FakeClient()
        fake_client.channels[40] = FakeChannel(40)
        translator, client, _ = self.make_translator(
            client=fake_client,
            channels=[(10, "en"), (20, "ru"), (30, "de"), (40, "fr")],
        )
        await translator.on_message(make_source_message(client.channels[10]))

        self.assertEqual(
            [client.channels[channel].sent[0].content for channel in (20, 30, 40)],
            ["en>ru:Hello", "en>de:Hello", "en>fr:Hello"],
        )

    async def test_rate_limited_send_is_queued_without_retranslation_or_attachment_loss(self) -> None:
        rate_limited = asyncio.Event()
        release = asyncio.Event()
        other_channel_received = asyncio.Event()
        attempts: list[tuple[str, bytes]] = []
        translations: list[str] = []
        delay_values: list[float] = []

        class Attachment:
            async def to_file(self, *, use_cached: bool) -> discord.File:
                return discord.File(io.BytesIO(b"image-data"), filename="image.gif")

        class CountingTranslator:
            def __init__(self, *, source: str, target: str) -> None:
                self.direction = f"{source}>{target}"

            def translate(self, text: str) -> str:
                translations.append(f"{self.direction}:{text}")
                return f"{self.direction}:{text}"

        class LimitedWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                files = kwargs.get("files", [])
                file_contents = b"".join(file.fp.read() for file in files)
                attempts.append((content, file_contents))
                if len(attempts) <= 2:
                    response = SimpleNamespace(
                        status=429, reason="Too Many Requests", headers={"Retry-After": "20"},
                    )
                    raise discord.HTTPException(response, {"message": "rate limited"})
                return await super().send(content, **kwargs)

        class NotifyingWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                message = await super().send(content, **kwargs)
                if len(self.channel.sent) == 2:
                    other_channel_received.set()
                return message

        async def wait_for_release(delay: float) -> None:
            delay_values.append(delay)
            rate_limited.set()
            await release.wait()

        client = FakeClient()
        client.channels[20].available_webhooks = [LimitedWebhook(client.channels[20], name="Channel Translator")]
        client.channels[30].available_webhooks = [NotifyingWebhook(client.channels[30], name="Channel Translator")]
        translator, client, store = self.make_translator(client=client, translator_factory=CountingTranslator)
        first = make_source_message(client.channels[10], message_id=200, content="First", attachments=[Attachment()])
        second = make_source_message(client.channels[10], message_id=201, content="Second")

        with patch("main.asyncio.sleep", side_effect=wait_for_release):
            first_task = asyncio.create_task(translator.on_message(first))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            second_task = asyncio.create_task(translator.on_message(second))
            await asyncio.wait_for(other_channel_received.wait(), timeout=2)
            self.assertEqual(client.channels[20].sent, [])
            release.set()
            await asyncio.wait_for(asyncio.gather(first_task, second_task), timeout=2)

        self.assertEqual(delay_values, [20, 20])
        self.assertEqual([item[1] for item in attempts[:3]], [b"image-data"] * 3)
        self.assertEqual(
            [message.content for message in client.channels[20].sent],
            ["en>ru:First", "en>ru:Second"],
        )
        self.assertEqual(translations.count("en>ru:First"), 1)
        self.assertEqual(len(store.group_for_message(first.id)[1]), 3)

    async def test_delete_waits_for_queued_delivery_and_removes_copy(self) -> None:
        rate_limited = asyncio.Event()
        release = asyncio.Event()
        deleting = asyncio.Event()

        class LimitedWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                if not rate_limited.is_set():
                    response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                    raise discord.HTTPException(response, {"message": "rate limited"})
                return await super().send(content, **kwargs)

        async def wait_for_release(delay: float) -> None:
            rate_limited.set()
            await release.wait()

        client = FakeClient()
        client.channels[20].available_webhooks = [LimitedWebhook(client.channels[20], name="Channel Translator")]
        translator, client, store = self.make_translator(client=client, channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10])

        async def delete_source() -> None:
            deleting.set()
            await translator.on_raw_message_delete(SimpleNamespace(message_id=source.id))

        with patch("main.asyncio.sleep", side_effect=wait_for_release):
            send_task = asyncio.create_task(translator.on_message(source))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            delete_task = asyncio.create_task(delete_source())
            await asyncio.wait_for(deleting.wait(), timeout=2)
            self.assertFalse(delete_task.done())
            release.set()
            await asyncio.wait_for(asyncio.gather(send_task, delete_task), timeout=2)

        self.assertTrue(client.channels[20].sent[0].deleted)
        self.assertIsNone(store.group_for_message(source.id))

    async def test_edit_waits_for_queued_delivery_before_updating_it(self) -> None:
        rate_limited = asyncio.Event()
        release = asyncio.Event()
        editing = asyncio.Event()

        class LimitedWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                if not rate_limited.is_set():
                    response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                    raise discord.HTTPException(response, {"message": "rate limited"})
                return await super().send(content, **kwargs)

        async def wait_for_release(delay: float) -> None:
            rate_limited.set()
            await release.wait()

        client = FakeClient()
        client.channels[20].available_webhooks = [LimitedWebhook(client.channels[20], name="Channel Translator")]
        translator, client, store = self.make_translator(client=client, channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10], content="Before")

        async def edit_source() -> None:
            editing.set()
            await translator.on_raw_message_edit(
                SimpleNamespace(message_id=source.id, channel_id=source.channel.id)
            )

        with patch("main.asyncio.sleep", side_effect=wait_for_release):
            send_task = asyncio.create_task(translator.on_message(source))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            source.content = "After"
            edit_task = asyncio.create_task(edit_source())
            await asyncio.wait_for(editing.wait(), timeout=2)
            self.assertFalse(edit_task.done())
            release.set()
            await asyncio.wait_for(asyncio.gather(send_task, edit_task), timeout=2)

        self.assertEqual(len(client.channels[20].sent), 1)
        self.assertEqual(client.channels[20].sent[0].content, "en>ru:After")
        self.assertEqual(len(store.group_for_message(source.id)[1]), 2)

    async def test_retry_resumes_at_failed_chunk(self) -> None:
        attempts: list[str] = []

        class LimitedWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                attempts.append(content)
                if len(attempts) == 2:
                    response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                    raise discord.HTTPException(response, {"message": "rate limited"})
                return await super().send(content, **kwargs)

        client = FakeClient()
        client.channels[20].available_webhooks = [LimitedWebhook(client.channels[20], name="Channel Translator")]
        translator, client, store = self.make_translator(client=client, channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10], content="a" * 2100)
        with patch("main.asyncio.sleep", new_callable=AsyncMock) as sleep:
            await translator.on_message(source)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(attempts[1], attempts[2])
        self.assertEqual(len(client.channels[20].sent), 2)
        self.assertEqual(len(store.group_for_message(source.id)[1]), 3)
        sleep.assert_awaited_once_with(15.0)

    async def test_rate_limited_edit_does_not_overwrite_newer_edit(self) -> None:
        translator, client, _ = self.make_translator(channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10], content="Before")
        await translator.on_message(source)
        copied = client.channels[20].sent[0]
        original_edit = copied.edit
        rate_limited = asyncio.Event()
        release = asyncio.Event()
        attempts = 0

        async def edit_with_limit(**kwargs: object) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                raise discord.HTTPException(response, {"message": "rate limited"})
            await original_edit(**kwargs)

        async def wait_for_release(delay: float) -> None:
            rate_limited.set()
            await release.wait()

        payload = SimpleNamespace(message_id=source.id, channel_id=source.channel.id)
        with patch.object(copied, "edit", side_effect=edit_with_limit), \
             patch("main.asyncio.sleep", side_effect=wait_for_release):
            source.content = "First edit"
            first = asyncio.create_task(translator.on_raw_message_edit(payload))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            source.content = "Second edit"
            second = asyncio.create_task(translator.on_raw_message_edit(payload))
            await asyncio.wait({second}, timeout=0.1)
            release.set()
            await asyncio.wait_for(asyncio.gather(first, second), timeout=2)

        self.assertEqual(copied.content, "en>ru:Second edit")

    async def test_delete_waits_for_rate_limited_edit(self) -> None:
        translator, client, store = self.make_translator(channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10], content="Before")
        await translator.on_message(source)
        copied = client.channels[20].sent[0]
        original_edit = copied.edit
        rate_limited = asyncio.Event()
        release = asyncio.Event()
        attempts = 0

        async def edit_with_limit(**kwargs: object) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                raise discord.HTTPException(response, {"message": "rate limited"})
            await original_edit(**kwargs)

        async def wait_for_release(delay: float) -> None:
            rate_limited.set()
            await release.wait()

        payload = SimpleNamespace(message_id=source.id, channel_id=source.channel.id)
        with patch.object(copied, "edit", side_effect=edit_with_limit), \
             patch("main.asyncio.sleep", side_effect=wait_for_release):
            source.content = "After"
            edit = asyncio.create_task(translator.on_raw_message_edit(payload))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            delete = asyncio.create_task(translator.on_raw_message_delete(payload))
            await asyncio.wait({delete}, timeout=0.1)
            self.assertFalse(delete.done())
            release.set()
            await asyncio.wait_for(asyncio.gather(edit, delete), timeout=2)

        self.assertTrue(copied.deleted)
        self.assertIsNone(store.group_for_message(source.id))
        self.assertEqual(translator.group_locks, {})

    async def test_shutdown_cancels_pending_delivery(self) -> None:
        rate_limited = asyncio.Event()
        never_released = asyncio.Event()

        class LimitedWebhook(FakeWebhook):
            async def send(self, content: str = "", **kwargs: object) -> FakeMessage:
                response = SimpleNamespace(status=429, reason="Rate limited", headers={})
                raise discord.HTTPException(response, {"message": "rate limited"})

        async def wait_for_release(delay: float) -> None:
            rate_limited.set()
            await never_released.wait()

        client = FakeClient()
        client.channels[20].available_webhooks = [LimitedWebhook(client.channels[20], name="Channel Translator")]
        translator, client, _ = self.make_translator(client=client, channels=[(10, "en"), (20, "ru")])
        source = make_source_message(client.channels[10])
        with patch("main.asyncio.sleep", side_effect=wait_for_release):
            task = asyncio.create_task(translator.handle_event(lambda: translator.on_message(source)))
            await asyncio.wait_for(rate_limited.wait(), timeout=2)
            await translator.close()
            self.assertTrue(task.cancelled())
        self.assertEqual(client.channels[20].sent, [])

    async def test_translates_back_in_each_direction(self) -> None:
        translator, client, _ = self.make_translator()
        source = make_source_message(client.channels[30], content="Hallo")

        await translator.on_message(source)

        self.assertEqual(client.channels[10].sent[0].content, "de>en:Hallo")
        self.assertEqual(client.channels[20].sent[0].content, "de>ru:Hallo")

    async def test_reply_uses_reply_author_webhook_and_quotes_parent(self) -> None:
        translator, client, store = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        parent = make_source_message(client.channels[10], message_id=100, content="Parent")
        await translator.on_message(parent)

        reply = make_source_message(
            client.channels[10],
            message_id=101,
            content="A reply",
            reference=SimpleNamespace(message_id=parent.id, resolved=parent),
        )
        reply.author.display_name = "Acaer"
        await translator.on_message(reply)

        translated_reply = client.channels[20].sent[1]
        self.assertEqual(
            translated_reply.content,
            "> **Tester:** Parent\nen>ru:A reply",
        )
        self.assertEqual(translated_reply.send_kwargs["username"], "Acaer")
        self.assertNotIn("reference", translated_reply.send_kwargs)
        group = store.group_for_message(reply.id)
        self.assertIsNotNone(group)
        self.assertTrue(group[1][1].is_reply)

    async def test_edit_preserves_reply_author_and_parent_quote(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        parent = make_source_message(client.channels[10], message_id=110, content="Parent")
        await translator.on_message(parent)
        reply = make_source_message(
            client.channels[10],
            message_id=111,
            content="Before",
            reference=SimpleNamespace(message_id=parent.id, resolved=parent),
        )
        reply.author.display_name = "Acaer"
        await translator.on_message(reply)
        translated_reply = client.channels[20].sent[1]

        reply.content = "After"
        await translator.on_raw_message_edit(
            SimpleNamespace(message_id=reply.id, channel_id=reply.channel.id)
        )

        self.assertEqual(
            translated_reply.content,
            "> **Tester:** Parent\nen>ru:After",
        )
        self.assertEqual(translated_reply.send_kwargs["username"], "Acaer")

    async def test_ignores_bot_other_channel_and_empty_messages(self) -> None:
        translator, client, _ = self.make_translator()
        bot_message = make_source_message(client.channels[10], message_id=1)
        bot_message.author.bot = True
        unknown = make_source_message(client.channels[10], message_id=2)
        unknown.channel = SimpleNamespace(id=99)
        empty = make_source_message(client.channels[10], message_id=3, content="  ")

        await translator.on_message(bot_message)
        await translator.on_message(unknown)
        await translator.on_message(empty)

        self.assertEqual(client.channels[20].sent + client.channels[30].sent, [])

    async def test_translation_failure_is_logged_and_not_sent(self) -> None:
        class FailingTranslator:
            def __init__(self, **kwargs: str) -> None:
                pass

            def translate(self, text: str) -> str:
                raise RuntimeError("model failure")

        translator, client, _ = self.make_translator(
            translator_factory=FailingTranslator,
        )
        source = make_source_message(client.channels[10])

        with self.assertLogs("discord_translator", level="ERROR"):
            await translator.on_message(source)

        self.assertEqual(client.channels[20].sent + client.channels[30].sent, [])

    async def test_gemini_503_retry_sends_only_one_copy(self) -> None:
        from urllib.error import HTTPError

        body = json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [{
            "text": json.dumps({"detected_language": "en", "translations": {"de": ["Hallo"], "en": ["Hello"]}}),
        }]}}]}).encode()
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "de")],
            translator_factory=lambda *, source, target: GeminiTranslator(
                source=source, target=target, api_key="secret", model="gemini-test",
            ),
        )
        source = make_source_message(client.channels[10], content="Hello")
        unavailable = HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[unavailable, io.BytesIO(body)]), \
             patch("main.time.sleep"), patch("main.random.uniform", return_value=0):
            await translator.on_message(source)
        self.assertEqual([message.content for message in client.channels[20].sent], ["Hallo"])

    async def test_fallback_translation_is_sent_to_destination(self) -> None:
        from urllib.error import HTTPError

        body = json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [{
            "text": json.dumps({"detected_language": "en", "translations": {"de": ["Hallo"], "en": ["Hello"]}}),
        }]}}]}).encode()
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "de")],
            translator_factory=lambda *, source, target: GeminiTranslator(
                source=source, target=target, api_key="secret", model="primary", fallback_model="backup",
            ),
        )
        source = make_source_message(client.channels[10], content="Hello")
        unavailable = HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[unavailable, unavailable, unavailable, io.BytesIO(body)]), \
             patch("main.time.sleep"), patch("main.random.uniform", return_value=0):
            await translator.on_message(source)
        self.assertEqual([message.content for message in client.channels[20].sent], ["Hallo"])

    async def test_same_language_route_passes_text_through(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "en")],
        )
        source = make_source_message(client.channels[10], content="Hello")

        await translator.on_message(source)

        self.assertEqual(client.channels[20].sent[0].content, "Hello")

    async def test_emoji_and_gif_links_forward_without_translation_calls(self) -> None:
        calls: list[str] = []

        class GifAttachment:
            filename = "loop.gif"

            async def to_file(self, *, use_cached: bool) -> discord.File:
                return discord.File(io.BytesIO(b"gif"), filename=self.filename)

        class CountingTranslator:
            def __init__(self, **kwargs: str) -> None:
                pass

            def translate(self, text: str) -> str:
                calls.append(text)
                return text

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")], translator_factory=CountingTranslator,
        )
        for index, content in enumerate((
            "🇬🇧 👩‍💻", "https://tenor.com/view/gif-123",
            "123 <@456> <t:123:F>", "```python\nprint('hello')\n```",
        )):
            source = make_source_message(client.channels[10], message_id=200 + index, content=content)
            await translator.on_message(source)
            self.assertEqual(client.channels[20].sent[-1].content, content)
        gif = make_source_message(
            client.channels[10], message_id=204, content="", attachments=[GifAttachment()],
        )
        await translator.on_message(gif)
        self.assertEqual(client.channels[20].sent[-1].send_kwargs["files"][0].filename, "loop.gif")
        self.assertEqual(calls, [])

    async def test_attachment_preview_is_not_forwarded_a_second_time(self) -> None:
        class Attachment:
            url = "https://cdn.example.test/image.png?width=100"
            filename = "image.png"

            async def to_file(self, *, use_cached: bool) -> discord.File:
                return discord.File(io.BytesIO(b"image"), filename=self.filename)

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        source = make_source_message(
            client.channels[10],
            attachments=[Attachment()],
            embeds=[
                SimpleNamespace(
                    image=SimpleNamespace(url="https://cdn.example.test/image.png?width=200"),
                    thumbnail=SimpleNamespace(url="https://example.test/thumb.png"),
                )
            ],
        )

        await translator.on_message(source)

        self.assertEqual(translator.media_urls(source), [])
        self.assertEqual(len(client.channels[20].sent), 1)
        self.assertEqual(
            client.channels[20].sent[0].content,
            "en>ru:Hello",
        )
        self.assertEqual(
            [file.filename for file in client.channels[20].sent[0].send_kwargs["files"]],
            ["image.png"],
        )

    async def test_attachment_embed_is_filtered_across_discord_cdn_hosts(self) -> None:
        class Attachment:
            url = "https://cdn.discordapp.com/attachments/10/123/loop.gif?ex=1"
            filename = "loop.gif"

            async def to_file(self, *, use_cached: bool) -> discord.File:
                return discord.File(io.BytesIO(b"gif"), filename=self.filename)

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        source = make_source_message(
            client.channels[10],
            content="",
            attachments=[Attachment()],
            embeds=[
                SimpleNamespace(
                    image=SimpleNamespace(
                        url="https://media.discordapp.net/attachments/10/123/loop.gif?width=320"
                    ),
                    thumbnail=SimpleNamespace(url=None),
                )
            ],
        )

        await translator.on_message(source)

        sent = client.channels[20].sent[0]
        self.assertEqual(sent.content, "")
        self.assertEqual(
            [file.filename for file in sent.send_kwargs["files"]],
            ["loop.gif"],
        )

    async def test_linked_gif_is_not_repeated_as_embed_image_and_thumbnail(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        gif_link = "https://tenor.com/view/example-gif-123"
        source = make_source_message(
            client.channels[10],
            content=gif_link,
            embeds=[
                SimpleNamespace(
                    image=SimpleNamespace(
                        url="https://media.tenor.com/example.gif"
                    ),
                    thumbnail=SimpleNamespace(
                        url="https://media.tenor.com/example-preview.png"
                    ),
                )
            ],
        )

        await translator.on_message(source)

        self.assertEqual(translator.media_urls(source), [])
        self.assertEqual(len(client.channels[20].sent), 1)
        sent = client.channels[20].sent[0]
        self.assertIn(gif_link, sent.content)
        self.assertNotIn("media.tenor.com", sent.content)

    def test_embed_only_message_forwards_one_media_url(self) -> None:
        translator = ChannelTranslator(
            FakeClient(),
            build_translation_routes([(10, "en"), (20, "ru")]),
            MessageStore(":memory:"),
            translator_factory=DirectionalTranslator,
        )
        self.addCleanup(translator.store.close)
        source = SimpleNamespace(
            attachments=[],
            content="",
            embeds=[
                SimpleNamespace(
                    image=SimpleNamespace(url="https://example.test/animation.gif"),
                    thumbnail=SimpleNamespace(url="https://example.test/preview.png"),
                )
            ],
        )

        self.assertEqual(
            translator.media_urls(source),
            ["https://example.test/animation.gif"],
        )

    async def test_uses_webhook_sender_name_and_avatar(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        source = make_source_message(client.channels[10])
        source.author.display_avatar = SimpleNamespace(url="https://example.test/avatar.png")

        await translator.on_message(source)

        sent = client.channels[20].sent[0]
        self.assertEqual(sent.send_kwargs["username"], "Tester")
        self.assertEqual(
            sent.send_kwargs["avatar_url"],
            "https://example.test/avatar.png",
        )
        self.assertEqual(sent.content, "en>ru:Hello")

    async def test_falls_back_to_bot_message_without_webhook_permission(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        client.channels[20].webhook_forbidden = True
        source = make_source_message(client.channels[10])

        with self.assertLogs("discord_translator", level="WARNING"):
            await translator.on_message(source)

        sent = client.channels[20].sent[0]
        self.assertEqual(sent.content, "**Tester**\nen>ru:Hello")
        self.assertNotIn("username", sent.send_kwargs)

    async def test_edit_and_delete_propagate_to_copies(self) -> None:
        translator, client, store = self.make_translator(
            channels=[(10, "en"), (20, "ru"), (30, "de")],
        )
        source = make_source_message(client.channels[10], content="Before")
        await translator.on_message(source)
        copied = client.channels[20].sent[0]
        second_copy = client.channels[30].sent[0]

        source.content = "After"
        await translator.on_raw_message_edit(
            SimpleNamespace(message_id=source.id, channel_id=source.channel.id)
        )

        self.assertEqual(copied.content, "en>ru:After")
        self.assertEqual(second_copy.content, "en>de:After")

        await translator.on_raw_message_delete(SimpleNamespace(message_id=source.id))

        self.assertTrue(copied.deleted)
        self.assertTrue(second_copy.deleted)
        self.assertIsNone(store.group_for_message(source.id))

    async def test_deleting_a_translation_copy_removes_the_entire_group(self) -> None:
        translator, client, store = self.make_translator(
            channels=[(10, "en"), (20, "ru"), (30, "de")],
        )
        source = make_source_message(client.channels[10], content="Keep in sync")
        await translator.on_message(source)
        russian_copy = client.channels[20].sent[0]
        german_copy = client.channels[30].sent[0]

        await translator.on_raw_message_delete(
            SimpleNamespace(message_id=russian_copy.id)
        )

        self.assertTrue(source.deleted)
        self.assertTrue(german_copy.deleted)
        self.assertIsNone(store.group_for_message(source.id))
        self.assertIsNone(store.group_for_message(german_copy.id))

    async def test_reactions_are_added_and_removed_from_copies(self) -> None:
        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "ru")],
        )
        source = make_source_message(client.channels[10])
        await translator.on_message(source)
        copied = client.channels[20].sent[0]
        emoji = SimpleNamespace(id=None, name="🔥")
        payload = SimpleNamespace(
            user_id=1234,
            message_id=source.id,
            emoji=emoji,
        )

        await translator.on_raw_reaction_add(payload)
        await translator.on_raw_reaction_remove(payload)

        self.assertEqual(copied.reactions_added, [emoji])
        self.assertEqual(len(copied.reactions_removed), 1)
        self.assertEqual(copied.reactions_removed[0][0], emoji)

    async def test_message_store_survives_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = os.path.join(temp_dir, "state.sqlite3")
            store = MessageStore(path)
            group_id = store.create_group(1, 10)
            store.add_copy(group_id, 2, 20)
            store.close()

            reopened = MessageStore(path)
            try:
                group = reopened.group_for_message(2)
            finally:
                reopened.close()

        self.assertIsNotNone(group)
        self.assertEqual(
            [(copy.message_id, copy.channel_id, copy.is_origin) for copy in group[1]],
            [(1, 10, True), (2, 20, False)],
        )


class DirectionalTranslator:
    def __init__(self, *, source: str, target: str) -> None:
        self.source = source
        self.target = target

    def translate(self, text: str) -> str:
        return f"{self.source}>{self.target}:{text}"

    def translate_many(self, segments: list[str], targets: list[str]) -> TranslationBatch:
        return TranslationBatch(self.source, {
            target: [
                segment if target == self.source else f"{self.source}>{target}:{segment}"
                for segment in segments
            ]
            for target in targets
        })


class DiscordRetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_rate_limits_using_minimum_and_server_delay(self) -> None:
        response = SimpleNamespace(status=429, reason="Rate limited", headers={})
        operation = AsyncMock(side_effect=[
            discord.HTTPException(response, {"message": "rate limited"}),
            discord.RateLimited(32),
            "sent",
        ])
        with patch("main.asyncio.sleep", new_callable=AsyncMock) as sleep:
            result = await retry_discord_request(operation)
        self.assertEqual(result, "sent")
        self.assertEqual([call.args[0] for call in sleep.await_args_list], [15.0, 32.0])

    async def test_does_not_retry_other_http_errors(self) -> None:
        response = SimpleNamespace(status=403, reason="Forbidden", headers={})
        operation = AsyncMock(side_effect=discord.Forbidden(response, {"message": "forbidden"}))
        with patch("main.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(discord.Forbidden):
                await retry_discord_request(operation)
        sleep.assert_not_awaited()


class BatchTranslationTests(unittest.TestCase):
    def test_both_providers_request_one_structured_batch(self) -> None:
        translated = json.dumps({
            "detected_language": "de", "translations": {"en": ["Hello"], "ru": ["Привет"]},
        }, ensure_ascii=False)
        providers = (
            (
                GeminiTranslator(source="en", target="en", api_key="secret", model="test-model"),
                {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": translated}]}}]},
            ),
            (
                OpenAITranslator(source="en", target="en", api_key="secret", model="test-model"),
                {"choices": [{"finish_reason": "stop", "message": {"content": translated}}]},
            ),
        )
        for translator, response in providers:
            with self.subTest(provider=type(translator).__name__), \
                 patch("main.urllib.request.urlopen", return_value=io.BytesIO(
                     json.dumps(response, ensure_ascii=False).encode()
                 )) as urlopen:
                result = translator.translate_many(["Hallo"], ["en", "ru"])
                self.assertEqual(result.detected_language, "de")
                self.assertEqual(result.translations, {"en": ["Hello"], "ru": ["Привет"]})
                self.assertEqual(urlopen.call_count, 1)
                body = json.loads(urlopen.call_args.args[0].data)
                if isinstance(translator, GeminiTranslator):
                    self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
                    payload = body["contents"][0]["parts"][0]["text"]
                else:
                    self.assertEqual(body["response_format"]["type"], "json_object")
                    payload = body["messages"][1]["content"]
                self.assertEqual(json.loads(payload), {
                    "segments": ["Hallo"], "target_languages": ["en", "ru"],
                })

    def test_incomplete_or_invalid_batch_is_rejected(self) -> None:
        translator = OpenAITranslator(source="en", target="en", api_key="secret", model="test-model")
        results = (
            "not JSON",
            json.dumps({"translations": {"en": ["Hello"]}}),
            json.dumps({"detected_language": "unknown", "translations": {"en": ["Hello"]}}),
            json.dumps({"detected_language": "de", "translations": {}}),
            json.dumps({"detected_language": "de", "translations": {"en": []}}),
            json.dumps({"detected_language": "de", "translations": {"en": [""]}}),
        )
        for result in results:
            body = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": result}}]}).encode()
            with self.subTest(result=result), patch("main.urllib.request.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(RuntimeError):
                    translator.translate_many(["Hallo"], ["en"])


class GeminiTranslatorTests(unittest.TestCase):
    def test_translates_with_configured_model_and_languages(self) -> None:
        import io
        import json

        payload = {"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": "Привет"}]
        }}]}
        response = io.BytesIO(json.dumps(payload).encode())
        translator = GeminiTranslator(source="en", target="ru", api_key="secret", model="gemini-test")
        with patch("main.urllib.request.urlopen", return_value=response) as urlopen:
            self.assertEqual(translator.translate(" Hello "), " Привет ")
        request = urlopen.call_args.args[0]
        body = json.loads(request.data)
        self.assertIn("from en to ru", body["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(body["contents"][0]["parts"][0]["text"], "Hello")
        self.assertEqual(request.get_header("X-goog-api-key"), "secret")
        self.assertIn("/gemini-test:generateContent", request.full_url)

    def test_rejects_empty_or_incomplete_responses(self) -> None:
        import io

        translator = GeminiTranslator(source="en", target="ru", api_key="secret", model="gemini-test")
        for body in (b'{}', b'{"candidates":[{"finishReason":"MAX_TOKENS"}]}'):
            with self.subTest(body=body), patch("main.urllib.request.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(RuntimeError):
                    translator.translate("Hello")

    def test_api_errors_do_not_expose_key(self) -> None:
        from urllib.error import HTTPError

        translator = GeminiTranslator(source="en", target="ru", api_key="secret", model="gemini-test")
        error = HTTPError("https://example.test/secret", 429, "Too Many Requests", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=error) as urlopen, \
             patch("main.time.sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, r"HTTP 429") as caught:
                translator.translate("Hello")
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(urlopen.call_count, 1)
        sleep.assert_not_called()

    def test_retries_temporary_503_and_returns_translation(self) -> None:
        from urllib.error import HTTPError

        body = b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"Hallo"}]}}]}'
        translator = GeminiTranslator(source="en", target="de", api_key="secret", model="gemini-test")
        unavailable = HTTPError("https://example.test/secret", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[unavailable, io.BytesIO(body)]) as urlopen, \
             patch("main.time.sleep") as sleep, patch("main.random.uniform", return_value=0):
            self.assertEqual(translator.translate("Hello"), "Hallo")
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(2)

    def test_stops_after_repeated_503_errors(self) -> None:
        from urllib.error import HTTPError

        translator = GeminiTranslator(source="en", target="de", api_key="secret", model="gemini-test")
        error = HTTPError("https://example.test/secret", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=error) as urlopen, \
             patch("main.time.sleep") as sleep, patch("main.random.uniform", return_value=0):
            with self.assertRaisesRegex(RuntimeError, r"HTTP 503") as caught:
                translator.translate("Hello")
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])
        self.assertNotIn("secret", str(caught.exception))

    def test_switches_to_fallback_after_three_primary_503s(self) -> None:
        from urllib.error import HTTPError

        body = b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"Hallo"}]}}]}'
        translator = GeminiTranslator(
            source="en", target="de", api_key="secret", model="primary", fallback_model="backup",
        )
        error = HTTPError("https://example.test/secret", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[error, error, error, io.BytesIO(body), io.BytesIO(body)]) as urlopen, \
             patch("main.time.sleep") as sleep, patch("main.random.uniform", return_value=0):
            self.assertEqual(translator.translate("Hello"), "Hallo")
            self.assertEqual(translator.translate("Again"), "Hallo")
        urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertEqual(
            [url.rsplit("/", 1)[-1] for url in urls],
            ["primary:generateContent", "primary:generateContent",
             "primary:generateContent", "backup:generateContent", "primary:generateContent"],
        )
        requests = [call.args[0] for call in urlopen.call_args_list]
        self.assertEqual(requests[0].data, requests[3].data)
        self.assertEqual(requests[3].get_header("X-goog-api-key"), "secret")
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])

    def test_primary_success_after_one_503_does_not_use_fallback(self) -> None:
        from urllib.error import HTTPError

        body = b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"Hallo"}]}}]}'
        translator = GeminiTranslator(
            source="en", target="de", api_key="secret", model="primary", fallback_model="backup",
        )
        error = HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[error, io.BytesIO(body)]) as urlopen, \
             patch("main.time.sleep"), patch("main.random.uniform", return_value=0):
            self.assertEqual(translator.translate("Hello"), "Hallo")
        self.assertTrue(all("/primary:generateContent" in call.args[0].full_url
                            for call in urlopen.call_args_list))

    def test_retries_fallback_503_without_returning_to_primary(self) -> None:
        from urllib.error import HTTPError

        translator = GeminiTranslator(
            source="en", target="de", api_key="secret", model="primary", fallback_model="backup",
        )
        error = HTTPError("https://example.test/secret", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=error) as urlopen, \
             patch("main.time.sleep") as sleep, patch("main.random.uniform", return_value=0):
            with self.assertRaisesRegex(RuntimeError, r"HTTP 503"):
                translator.translate("Hello")
        urls = [call.args[0].full_url.rsplit("/", 1)[-1] for call in urlopen.call_args_list]
        self.assertEqual(urls, ["primary:generateContent"] * 3 + ["backup:generateContent"] * 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4, 2, 4])

    def test_third_fallback_attempt_can_succeed(self) -> None:
        from urllib.error import HTTPError

        body = b'{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"Hallo"}]}}]}'
        translator = GeminiTranslator(
            source="en", target="de", api_key="secret", model="primary", fallback_model="backup",
        )
        error = HTTPError("https://example.test", 503, "Unavailable", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=[error] * 5 + [io.BytesIO(body)]) as urlopen, \
             patch("main.time.sleep") as sleep, patch("main.random.uniform", return_value=0):
            self.assertEqual(translator.translate("Hello"), "Hallo")
        urls = [call.args[0].full_url.rsplit("/", 1)[-1] for call in urlopen.call_args_list]
        self.assertEqual(urls, ["primary:generateContent"] * 3 + ["backup:generateContent"] * 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4, 2, 4])

    def test_fallback_does_not_mask_other_http_errors(self) -> None:
        from urllib.error import HTTPError

        translator = GeminiTranslator(
            source="en", target="de", api_key="secret", model="primary", fallback_model="backup",
        )
        error = HTTPError("https://example.test/secret", 429, "Rate limited", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=error) as urlopen, \
             patch("main.time.sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, r"HTTP 429"):
                translator.translate("Hello")
        self.assertEqual(urlopen.call_count, 1)
        sleep.assert_not_called()

    def test_rejects_invalid_or_duplicate_fallback_model(self) -> None:
        for model in ("bad/model", "primary"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                GeminiTranslator(
                    source="en", target="de", api_key="secret", model="primary", fallback_model=model,
                )

    def test_preserves_spaces_around_urls(self) -> None:
        import io

        body = (
            '{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'
            f'"Hallo{TRANSLATION_SEGMENT_MARKER}Hallo"'
            '}]}}]}'
        ).encode()
        translator = GeminiTranslator(source="en", target="de", api_key="secret", model="gemini-test")
        with patch("main.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(body)) as urlopen:
            translated = translate_preserving_tokens("Hello https://example.test Hello", translator.translate)
        self.assertEqual(translated, "Hallo https://example.test Hallo")
        self.assertEqual(urlopen.call_count, 1)

class OpenAITranslatorTests(unittest.TestCase):
    def test_sends_configured_model_and_preserves_whitespace(self) -> None:
        body = b'{"choices":[{"finish_reason":"stop","message":{"content":"Hallo"}}]}'
        translator = OpenAITranslator(source="en", target="de", api_key="secret", model="gpt-test")
        with patch("main.urllib.request.urlopen", return_value=io.BytesIO(body)) as urlopen:
            self.assertEqual(translator.translate(" Hello "), " Hallo ")
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")
        self.assertEqual(payload["model"], "gpt-test")
        self.assertIn("from en to de", payload["messages"][0]["content"])
        self.assertEqual(payload["messages"][1], {"role": "user", "content": "Hello"})
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 60)

    def test_empty_input_does_not_make_a_request(self) -> None:
        translator = OpenAITranslator(source="en", target="de", api_key="secret", model="gpt-test")
        with patch("main.urllib.request.urlopen") as urlopen:
            self.assertEqual(translator.translate("  "), "  ")
        urlopen.assert_not_called()

    def test_rejects_unsuccessful_or_invalid_responses(self) -> None:
        translator = OpenAITranslator(source="en", target="de", api_key="secret", model="gpt-test")
        bodies = (
            b'not-json',
            b'{}',
            b'{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}',
            b'{"choices":[{"finish_reason":"stop","message":{"refusal":"No","content":null}}]}',
            b'{"choices":[{"finish_reason":"stop","message":{"content":""}}]}',
            b'{"choices":[{"finish_reason":"stop","message":{"content":42}}]}',
        )
        for body in bodies:
            with self.subTest(body=body), patch("main.urllib.request.urlopen", return_value=io.BytesIO(body)):
                with self.assertRaises(RuntimeError):
                    translator.translate("Hello")

    def test_http_errors_do_not_expose_key(self) -> None:
        from urllib.error import HTTPError

        translator = OpenAITranslator(source="en", target="de", api_key="secret", model="gpt-test")
        error = HTTPError("https://example.test/secret", 429, "Rate limited", {}, None)
        with patch("main.urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(RuntimeError, r"HTTP 429") as caught:
                translator.translate("Hello")
        self.assertNotIn("secret", str(caught.exception))

    def test_429_reports_safe_actionable_reason(self) -> None:
        from urllib.error import HTTPError

        translator = OpenAITranslator(source="en", target="de", api_key="secret", model="gpt-test")
        cases = (
            (b'{"error":{"code":"credit_balance_exhausted","message":"secret"}}', "credit balance"),
            (b'{"error":{"code":"project_spend_limit_exceeded"}}', "project_spend_limit_exceeded"),
            (b'{"error":{"type":"insufficient_quota"}}', "quota or spending limit"),
            (b'{"error":{"code":"slow_down"}}', "Rate limit"),
            (b'{"error":{"type":"rate_limit_error"}}', "Rate limit"),
            (b'{"error":{"code":"secret","message":"secret"}}', "billing, quota, and rate limits"),
            (b'not-json', "billing, quota, and rate limits"),
        )
        for body, expected in cases:
            error = HTTPError("https://example.test/secret", 429, "Error", {}, io.BytesIO(body))
            with self.subTest(body=body), patch("main.urllib.request.urlopen", side_effect=error):
                with self.assertRaises(RuntimeError) as caught:
                    translator.translate("Hello")
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))
                self.assertTrue(error.closed)


class TranslatorConfigurationTests(unittest.TestCase):
    def test_selects_provider_and_ignores_other_provider_settings(self) -> None:
        settings = {
            "TRANSLATION_PROVIDER": " OPENAI ", "OPENAI_API_KEY": "openai-key",
            "OPENAI_MODEL": "gpt-test", "GEMINI_MODEL": "invalid/model",
        }
        with patch.dict(os.environ, settings, clear=True):
            translator = configured_translator_factory()(source="en", target="de")
        self.assertIsInstance(translator, OpenAITranslator)
        self.assertEqual(translator.model, "gpt-test")
        self.assertEqual(translator.api_key, "openai-key")

    def test_rejects_invalid_provider_missing_key_and_empty_model(self) -> None:
        cases = (
            ({"TRANSLATION_PROVIDER": "other"}, "TRANSLATION_PROVIDER"),
            ({"TRANSLATION_PROVIDER": "openai"}, "OPENAI_API_KEY"),
            ({"TRANSLATION_PROVIDER": "google"}, "GEMINI_API_KEY"),
            ({"TRANSLATION_PROVIDER": "openai", "OPENAI_API_KEY": "key", "OPENAI_MODEL": " "},
             "OPENAI_MODEL"),
        )
        for settings, message in cases:
            with self.subTest(settings=settings), patch.dict(os.environ, settings, clear=True):
                with self.assertRaisesRegex(ValueError, message):
                    configured_translator_factory()(source="en", target="de")


class BotConfigurationTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_channels_reload_and_verify_guilds(self) -> None:
        from web.config_ui import save_configuration

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            client = FakeClient()
            store = MessageStore(":memory:")
            events = {}
            translators = []

            def save(entries):
                save_configuration(path, {"groups": [], "single_channels": {"1": entries}})

            def register(func):
                events[func.__name__] = func
                return func

            def create_translator(*args, **kwargs):
                translator = ChannelTranslator(*args, **kwargs)
                translators.append(translator)
                return translator

            async def wait_for_singles(expected):
                async def wait():
                    while translators[0].single_channels != expected:
                        await asyncio.sleep(0.01)
                await asyncio.wait_for(wait(), timeout=2)

            async def start(_token):
                await events["on_ready"]()
                await wait_for_singles({10: ("en", "de")})
                await events["on_message"](make_source_message(client.channels[10], message_id=101))
                self.assertEqual(client.channels[10].sent[0].content, "🌐 EN → DE\n\nen>de:Hello")
                lock = translators[0].channel_queues[10]
                save([{"id": "20", "languages": ["en", "fr"]}])
                await wait_for_singles({20: ("en", "fr")})
                await events["on_message"](make_source_message(client.channels[10], message_id=102))
                await events["on_message"](make_source_message(client.channels[20], message_id=103))
                self.assertEqual(len(client.channels[10].sent), 1)
                self.assertEqual(client.channels[20].sent[0].content, "🌐 EN → FR\n\nen>fr:Hello")
                self.assertIs(translators[0].channel_queues[10], lock)
                client.channels[20].guild = SimpleNamespace(id=2, unavailable=False)
                with self.assertLogs("discord_translator", level="WARNING"):
                    await events["on_guild_channel_create"](client.channels[20])
                await wait_for_singles({})
                await events["on_message"](make_source_message(client.channels[20], message_id=104))
                self.assertEqual(len(client.channels[20].sent), 1)

            startup_client = SimpleNamespace(
                event=register, start=start, user=client.user,
                get_channel=client.get_channel, fetch_channel=client.fetch_channel,
            )
            save([{"id": "10", "languages": ["en", "de"]}])
            with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test-token"}, clear=True), \
                 patch("main.load_dotenv"), \
                 patch("main.CHANNEL_SETTINGS_PATH", path), \
                 patch("main.CHANNEL_SETTINGS_POLL_SECONDS", 0.01), \
                 patch("main.configured_translator_factory", return_value=DirectionalTranslator), \
                 patch("main.discord.Client", return_value=startup_client), \
                 patch("main.ChannelTranslator", side_effect=create_translator), \
                 patch("main.MessageStore", return_value=store):
                await run_bot()

    async def test_saved_channel_changes_reload_without_restart(self) -> None:
        from web.config_ui import save_configuration

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            client = FakeClient()
            store = MessageStore(":memory:")
            events = {}
            translators = []

            def save(channels):
                save_configuration(path, {"groups": [], "servers": {
                    "1": [{"name": "chat", "channels": [
                        {"id": str(channel_id), "language": language}
                        for channel_id, language in channels
                    ]}],
                }})

            def register(func):
                events[func.__name__] = func
                return func

            def create_translator(*args, **kwargs):
                translator = ChannelTranslator(*args, **kwargs)
                translators.append(translator)
                return translator

            async def wait_for_routes(expected):
                async def wait():
                    while {
                        (route.source_channel_id, route.target_channel_id, route.target_language)
                        for routes in translators[0].routes.values()
                        for route in routes
                    } != expected:
                        await asyncio.sleep(0.01)
                await asyncio.wait_for(wait(), timeout=2)

            async def start(_token):
                await events["on_ready"]()
                await wait_for_routes({(10, 20, "de"), (20, 10, "en")})
                original_lock = translators[0].channel_queues[20]

                save([(10, "en"), (20, "de"), (30, "ru")])
                await wait_for_routes({
                    (10, 20, "de"), (10, 30, "ru"), (20, 10, "en"),
                    (20, 30, "ru"), (30, 10, "en"), (30, 20, "de"),
                })
                await events["on_message"](make_source_message(client.channels[10], message_id=101))
                self.assertEqual(len(client.channels[20].sent), 1)
                self.assertEqual(len(client.channels[30].sent), 1)
                self.assertIs(translators[0].channel_queues[20], original_lock)

                save([(10, "en"), (30, "fr")])
                await wait_for_routes({(10, 30, "fr"), (30, 10, "en")})
                await events["on_message"](make_source_message(client.channels[10], message_id=102))
                await events["on_message"](make_source_message(client.channels[20], message_id=103))
                self.assertEqual(len(client.channels[20].sent), 1)
                self.assertEqual(len(client.channels[30].sent), 2)

                with self.assertLogs("discord_translator", level="ERROR") as captured:
                    path.write_text("{", encoding="utf-8")
                    async def wait_for_error():
                        while not captured.output:
                            await asyncio.sleep(0.01)
                    await asyncio.wait_for(wait_for_error(), timeout=2)
                    await events["on_ready"]()
                await wait_for_routes({(10, 30, "fr"), (30, 10, "en")})

                with self.assertLogs("discord_translator", level="ERROR") as captured:
                    path.unlink()
                    await asyncio.wait_for(wait_for_error(), timeout=2)
                await wait_for_routes({(10, 30, "fr"), (30, 10, "en")})

                client.channels[30].guild = SimpleNamespace(id=2, unavailable=False)
                await events["on_guild_channel_create"](client.channels[30])
                await wait_for_routes(set())
                client.channels[30].guild = SimpleNamespace(id=1, unavailable=False)
                save([(10, "en"), (20, "de")])
                await wait_for_routes({(10, 20, "de"), (20, 10, "en")})
                self.assertIs(translators[0].channel_queues[20], original_lock)

            startup_client = SimpleNamespace(
                event=register, start=start, user=client.user,
                get_channel=client.get_channel, fetch_channel=client.fetch_channel,
            )
            save([(10, "en"), (20, "de")])
            with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test-token"}, clear=True), \
                 patch("main.load_dotenv"), \
                 patch("main.CHANNEL_SETTINGS_PATH", path), \
                 patch("main.CHANNEL_SETTINGS_POLL_SECONDS", 0.01), \
                 patch("main.configured_translator_factory", return_value=DirectionalTranslator), \
                 patch("main.discord.Client", return_value=startup_client), \
                 patch("main.ChannelTranslator", side_effect=create_translator), \
                 patch("main.MessageStore", return_value=store):
                await run_bot()

    async def test_bot_blocks_cross_server_routes_and_synchronization(self) -> None:
        client = FakeClient()
        client.channels[10].guild = SimpleNamespace(id=1, unavailable=False)
        client.channels[20].guild = SimpleNamespace(id=1, unavailable=False)
        client.channels[30].guild = SimpleNamespace(id=2, unavailable=False)
        store = MessageStore(":memory:")
        group_id = store.create_group(800, 10)
        store.add_copy(group_id, 801, 30)
        events = {}

        def register(func):
            events[func.__name__] = func
            return func

        async def start(_token):
            await events["on_message"](make_source_message(client.channels[10], message_id=100))
            self.assertFalse(client.channels[20].sent)
            await events["on_ready"]()
            await events["on_message"](make_source_message(client.channels[10], message_id=101))
            self.assertEqual(len(client.channels[20].sent), 1)
            self.assertFalse(client.channels[30].sent)
            payload = SimpleNamespace(message_id=800, guild_id=1)
            await events["on_raw_message_delete"](payload)
            await events["on_raw_reaction_add"](payload)
            await events["on_raw_message_edit"](payload)
            await events["on_raw_bulk_message_delete"](
                SimpleNamespace(message_ids={800}, guild_id=1),
            )
            self.assertIsNotNone(store.group_for_message(800))

        startup_client = SimpleNamespace(
            event=register, start=start, user=client.user,
            get_channel=client.get_channel, fetch_channel=client.fetch_channel,
        )
        with patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test-token"}, clear=True), \
             patch("main.load_dotenv"), \
             patch("main.load_channel_settings", return_value=ChannelSettings({"@1/chat": [(10, "en"), (20, "de"), (30, "fr")]}, {})), \
             patch("main.configured_translator_factory", return_value=DirectionalTranslator), \
             patch("main.discord.Client", return_value=startup_client), \
             patch("main.MessageStore", return_value=store):
            await run_bot()

    async def test_fallback_model_is_loaded_from_environment(self) -> None:
        client = SimpleNamespace(event=lambda func: func, start=AsyncMock())
        settings = {
            "DISCORD_BOT_TOKEN": "test-token", "GEMINI_API_KEY": "test-key",
            "GEMINI_MODEL": "primary", "GEMINI_FALLBACK_MODEL": "backup",
            "MESSAGE_STORE_PATH": ":memory:",
        }
        with patch.dict(os.environ, settings, clear=True), patch("main.load_dotenv"), \
             patch("main.load_channel_settings", return_value=ChannelSettings({"@1/chat": [(10, "en"), (20, "de")]}, {})), \
             patch("main.discord.Client", return_value=client), patch("main.ChannelTranslator") as channel_translator:
            channel_translator.return_value.close = AsyncMock()
            await run_bot()
        factory = channel_translator.call_args.kwargs["translator_factory"]
        translator = factory(source="en", target="de")
        self.assertEqual(translator.model, "primary")
        self.assertEqual(translator.fallback_model, "backup")

    async def test_openai_provider_is_used_by_bot(self) -> None:
        client = SimpleNamespace(event=lambda func: func, start=AsyncMock())
        settings = {
            "DISCORD_BOT_TOKEN": "test-token", "TRANSLATION_PROVIDER": "openai",
            "OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "gpt-test",
            "MESSAGE_STORE_PATH": ":memory:",
        }
        with patch.dict(os.environ, settings, clear=True), patch("main.load_dotenv"), \
             patch("main.load_channel_settings", return_value=ChannelSettings({"@1/chat": [(10, "en"), (20, "de")]}, {})), \
             patch("main.discord.Client", return_value=client), patch("main.ChannelTranslator") as channel_translator:
            channel_translator.return_value.close = AsyncMock()
            await run_bot()
        factory = channel_translator.call_args.kwargs["translator_factory"]
        self.assertIsInstance(factory(source="en", target="de"), OpenAITranslator)


if __name__ == "__main__":
    unittest.main()
