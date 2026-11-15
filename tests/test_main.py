from __future__ import annotations

from collections.abc import Callable
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import discord

from main import (
    ArgosTranslator,
    ChannelTranslator,
    MessageStore,
    TranslationClient,
    TranslationRoute,
    build_group_translation_routes,
    build_translation_routes,
    configured_channel_groups,
    configured_channels,
    log_bot_ready,
    required_channel_id,
    split_message,
    translate_preserving_tokens,
    translation_path,
    validate_translation_route,
)


class HelperTests(unittest.TestCase):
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

    def test_configured_channels_accepts_optional_channel_c(self) -> None:
        settings = {
            "CHANNEL_A_ID": "10",
            "CHANNEL_A_LANGUAGE": "ru",
            "CHANNEL_B_ID": "20",
            "CHANNEL_B_LANGUAGE": "en",
            "CHANNEL_C_ID": "30",
            "CHANNEL_C_LANGUAGE": "de",
        }
        with patch.dict(os.environ, settings, clear=True):
            channels = configured_channels()

        self.assertEqual(channels, [(10, "ru"), (20, "en"), (30, "de")])

    def test_configured_channels_rejects_partial_or_duplicate_channels(self) -> None:
        base = {
            "CHANNEL_A_ID": "10",
            "CHANNEL_A_LANGUAGE": "ru",
            "CHANNEL_B_ID": "20",
            "CHANNEL_B_LANGUAGE": "en",
        }
        with patch.dict(
            os.environ,
            {**base, "CHANNEL_C_ID": "30"},
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "must both be set"):
                configured_channels()
        with patch.dict(
            os.environ,
            {**base, "CHANNEL_C_ID": "10", "CHANNEL_C_LANGUAGE": "de"},
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "unique channel ID"):
                configured_channels()

    def test_configured_groups_keep_channel_sets_separate(self) -> None:
        settings = {
            "TRANSLATION_GROUPS": "chat,important",
            "CHAT_CHANNEL_A_ID": "10",
            "CHAT_CHANNEL_A_LANGUAGE": "ru",
            "CHAT_CHANNEL_B_ID": "20",
            "CHAT_CHANNEL_B_LANGUAGE": "en",
            "IMPORTANT_CHANNEL_A_ID": "30",
            "IMPORTANT_CHANNEL_A_LANGUAGE": "ru",
            "IMPORTANT_CHANNEL_B_ID": "40",
            "IMPORTANT_CHANNEL_B_LANGUAGE": "en",
        }
        with patch.dict(os.environ, settings, clear=True):
            groups = configured_channel_groups()
            routes = build_group_translation_routes(groups)

        self.assertEqual(
            groups,
            {
                "chat": [(10, "ru"), (20, "en")],
                "important": [(30, "ru"), (40, "en")],
            },
        )
        self.assertEqual(
            {
                (route.source_channel_id, route.target_channel_id)
                for route in routes
            },
            {(10, 20), (20, 10), (30, 40), (40, 30)},
        )

    def test_configured_groups_reject_shared_channel_ids(self) -> None:
        settings = {
            "TRANSLATION_GROUPS": "chat,important",
            "CHAT_CHANNEL_A_ID": "10",
            "CHAT_CHANNEL_A_LANGUAGE": "ru",
            "CHAT_CHANNEL_B_ID": "20",
            "CHAT_CHANNEL_B_LANGUAGE": "en",
            "IMPORTANT_CHANNEL_A_ID": "20",
            "IMPORTANT_CHANNEL_A_LANGUAGE": "ru",
            "IMPORTANT_CHANNEL_B_ID": "40",
            "IMPORTANT_CHANNEL_B_LANGUAGE": "en",
        }
        with patch.dict(os.environ, settings, clear=True):
            with self.assertRaisesRegex(ValueError, "only one translation group"):
                configured_channel_groups()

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
        self.assertEqual(calls, ["привет ", " мир"])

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

    def test_validate_translation_route_accepts_installed_route(self) -> None:
        with patch("main.translation_path", return_value=["en", "ru"]):
            validate_translation_route("en", "ru")

    def test_validate_translation_route_rejects_missing_route(self) -> None:
        with patch("main.translation_path", return_value=None):
            with self.assertRaisesRegex(ValueError, "No installed Argos Translate route"):
                validate_translation_route("en", "ru")

    def test_translation_path_finds_one_intermediate_language(self) -> None:
        source = MagicMock(code="ru")
        intermediate = MagicMock(code="en")
        target = MagicMock(code="de")
        source.get_translation.side_effect = lambda language: (
            object() if language is intermediate else None
        )
        intermediate.get_translation.side_effect = lambda language: (
            object() if language is target else None
        )

        with patch(
            "main.argos_translate.get_installed_languages",
            return_value=[source, intermediate, target],
        ):
            self.assertEqual(translation_path("ru", "de"), ["ru", "en", "de"])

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
        translator = ChannelTranslator(
            fake_client,
            routes,
            store,
            translator_factory=translator_factory or DirectionalTranslator,
        )
        return translator, fake_client, store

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

    async def test_same_language_route_passes_text_through(self) -> None:
        class UnexpectedTranslator:
            def __init__(self, **kwargs: str) -> None:
                self.fail("Same-language routes should not invoke Argos.")

        translator, client, _ = self.make_translator(
            channels=[(10, "en"), (20, "en")],
            translator_factory=UnexpectedTranslator,
        )
        source = make_source_message(client.channels[10], content="Hello")

        await translator.on_message(source)

        self.assertEqual(client.channels[20].sent[0].content, "Hello")

    async def test_attachment_preview_is_not_forwarded_a_second_time(self) -> None:
        class Attachment:
            url = "https://cdn.example.test/image.png?width=100"
            filename = "image.png"

            async def to_file(self, *, use_cached: bool) -> SimpleNamespace:
                return SimpleNamespace(filename=self.filename)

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

            async def to_file(self, *, use_cached: bool) -> SimpleNamespace:
                return SimpleNamespace(filename=self.filename)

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


class ArgosTranslatorTests(unittest.TestCase):
    def test_calls_local_translation_with_configured_language_codes(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake_translate(text: str, source: str, target: str) -> str:
            calls.append((text, source, target))
            return "Привет"

        translator = ArgosTranslator(
            source="en",
            target="ru",
            translate=fake_translate,
        )

        with patch("main.translation_path", return_value=["en", "ru"]):
            translated = translator.translate("Hello")

        self.assertEqual(translated, "Привет")
        self.assertEqual(calls, [("Hello", "en", "ru")])

    def test_translates_through_an_intermediate_language(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake_translate(text: str, source: str, target: str) -> str:
            calls.append((text, source, target))
            return f"{text}/{target}"

        translator = ArgosTranslator(
            source="ru",
            target="de",
            translate=fake_translate,
        )
        with patch("main.translation_path", return_value=["ru", "en", "de"]):
            translated = translator.translate("Привет")

        self.assertEqual(translated, "Привет/en/de")
        self.assertEqual(calls, [("Привет", "ru", "en"), ("Привет/en", "en", "de")])

    def test_surfaces_local_model_errors(self) -> None:
        def fail_translation(text: str, source: str, target: str) -> str:
            raise RuntimeError("model unavailable")

        translator = ArgosTranslator(
            source="en",
            target="ru",
            translate=fail_translation,
        )

        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            translator.translate("Hello")


if __name__ == "__main__":
    unittest.main()
