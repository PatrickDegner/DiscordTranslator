import asyncio
import logging
import os
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from argostranslate import translate as argos_translate
import discord
from dotenv import load_dotenv


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("discord_translator")
PRESERVED_TOKEN_PATTERN = re.compile(r"<a?:[A-Za-z0-9_]+:\d+>|https?://[^\s<>]+")
REPEATED_WORD_PATTERN = re.compile(r"\b([\w']+)(?:\s+\1){4,}\b", re.IGNORECASE)


class TranslationClient(Protocol):
    def translate(self, text: str) -> str: ...


@dataclass(frozen=True)
class TranslationRoute:
    source_channel_id: int
    target_channel_id: int
    source_language: str
    target_language: str


@dataclass(frozen=True)
class MessageCopy:
    message_id: int
    channel_id: int
    is_origin: bool
    is_reply: bool = False


class MessageStore:
    def __init__(self, path: str = "translator_state.sqlite3") -> None:
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS message_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT
            );
            CREATE TABLE IF NOT EXISTS message_copies (
                group_id INTEGER NOT NULL REFERENCES message_groups(id) ON DELETE CASCADE,
                message_id INTEGER NOT NULL UNIQUE,
                channel_id INTEGER NOT NULL,
                position INTEGER NOT NULL,
                is_origin INTEGER NOT NULL DEFAULT 0,
                is_reply INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (group_id, position)
            );
            CREATE TABLE IF NOT EXISTS reaction_users (
                group_id INTEGER NOT NULL REFERENCES message_groups(id) ON DELETE CASCADE,
                emoji_key TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                PRIMARY KEY (group_id, emoji_key, user_id, message_id)
            );
            """
        )
        columns = {
            row[1]
            for row in self.connection.execute("PRAGMA table_info(message_copies)")
        }
        if "is_reply" not in columns:
            self.connection.execute(
                "ALTER TABLE message_copies ADD COLUMN is_reply INTEGER NOT NULL DEFAULT 0"
            )
        self.connection.commit()

    def create_group(self, message_id: int, channel_id: int) -> int:
        cursor = self.connection.execute("INSERT INTO message_groups DEFAULT VALUES")
        group_id = int(cursor.lastrowid)
        self.connection.execute(
            """
            INSERT INTO message_copies
                (group_id, message_id, channel_id, position, is_origin)
            VALUES (?, ?, ?, 0, 1)
            """,
            (group_id, message_id, channel_id),
        )
        self.connection.commit()
        return group_id

    def add_copy(
        self,
        group_id: int,
        message_id: int,
        channel_id: int,
        *,
        is_reply: bool = False,
    ) -> None:
        position = self.connection.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM message_copies WHERE group_id = ?",
            (group_id,),
        ).fetchone()[0]
        self.connection.execute(
            """
            INSERT OR IGNORE INTO message_copies
                (group_id, message_id, channel_id, position, is_origin, is_reply)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (group_id, message_id, channel_id, position, int(is_reply)),
        )
        self.connection.commit()

    def group_for_message(
        self,
        message_id: int,
    ) -> tuple[int, list[MessageCopy]] | None:
        row = self.connection.execute(
            "SELECT group_id FROM message_copies WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        if row is None:
            return None

        group_id = int(row[0])
        rows = self.connection.execute(
            """
            SELECT message_id, channel_id, position, is_origin, is_reply
            FROM message_copies WHERE group_id = ? ORDER BY position
            """,
            (group_id,),
        ).fetchall()
        return group_id, [
            MessageCopy(int(mid), int(cid), bool(origin), bool(is_reply))
            for mid, cid, _, origin, is_reply in rows
        ]

    def copy_in_channel(
        self,
        message_id: int,
        channel_id: int,
    ) -> MessageCopy | None:
        group = self.group_for_message(message_id)
        if group is None:
            return None
        return next(
            (copy for copy in group[1] if copy.channel_id == channel_id),
            None,
        )

    def forget_group(self, group_id: int) -> None:
        self.connection.execute("DELETE FROM message_groups WHERE id = ?", (group_id,))
        self.connection.commit()

    def forget_copy(self, message_id: int) -> None:
        self.connection.execute(
            "DELETE FROM reaction_users WHERE message_id = ?",
            (message_id,),
        )
        self.connection.execute(
            "DELETE FROM message_copies WHERE message_id = ? AND is_origin = 0",
            (message_id,),
        )
        self.connection.commit()

    def add_reaction(
        self,
        group_id: int,
        emoji_key: str,
        user_id: int,
        message_id: int,
    ) -> None:
        self.connection.execute(
            """
            INSERT OR IGNORE INTO reaction_users
                (group_id, emoji_key, user_id, message_id)
            VALUES (?, ?, ?, ?)
            """,
            (group_id, emoji_key, user_id, message_id),
        )
        self.connection.commit()

    def remove_reaction(
        self,
        group_id: int,
        emoji_key: str,
        user_id: int,
        message_id: int,
    ) -> bool:
        self.connection.execute(
            """
            DELETE FROM reaction_users
            WHERE group_id = ? AND emoji_key = ? AND user_id = ? AND message_id = ?
            """,
            (group_id, emoji_key, user_id, message_id),
        )
        row = self.connection.execute(
            "SELECT 1 FROM reaction_users WHERE group_id = ? AND emoji_key = ? LIMIT 1",
            (group_id, emoji_key),
        ).fetchone()
        self.connection.commit()
        return row is not None

    def close(self) -> None:
        self.connection.close()


class ArgosTranslator:
    def __init__(
        self,
        *,
        source: str,
        target: str,
        translate: Callable[[str, str, str], str] = argos_translate.translate,
    ) -> None:
        self.source = source
        self.target = target
        self.translate_text = translate

    def translate(self, text: str) -> str:
        path = translation_path(self.source, self.target)
        if path is None:
            raise ValueError(
                f"No installed Argos Translate route from {self.source} to {self.target}."
            )
        for source, target in zip(path, path[1:]):
            text = self.translate_text(text, source, target)
        return text


def required_channel_id(name: str) -> int:
    value = os.getenv(name, "").strip()
    try:
        channel_id = int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be set to a Discord channel ID.") from exc
    if channel_id <= 0:
        raise ValueError(f"{name} must be a positive Discord channel ID.")
    return channel_id


def configured_channels() -> list[tuple[int, str]]:
    return configured_channels_for_prefix("")


def configured_channels_for_prefix(prefix: str) -> list[tuple[int, str]]:
    channels: list[tuple[int, str]] = []
    for suffix in ("A", "B", "C"):
        id_name = f"{prefix}CHANNEL_{suffix}_ID"
        language_name = f"{prefix}CHANNEL_{suffix}_LANGUAGE"
        id_value = os.getenv(id_name, "").strip()
        language = os.getenv(language_name, "").strip()
        if not id_value and not language:
            if suffix in ("A", "B"):
                raise ValueError(f"{id_name} and {language_name} must be set.")
            continue
        if not id_value or not language:
            raise ValueError(f"{id_name} and {language_name} must both be set.")
        channels.append((required_channel_id(id_name), language))

    _validate_unique_channel_ids(channels)
    return channels


def configured_channel_groups() -> dict[str, list[tuple[int, str]]]:
    group_names_value = os.getenv("TRANSLATION_GROUPS", "").strip()
    if not group_names_value:
        return {"default": configured_channels()}

    group_names = [name.strip() for name in group_names_value.split(",")]
    if any(not name for name in group_names):
        raise ValueError("TRANSLATION_GROUPS must be a comma-separated list of names.")
    if any(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) is None for name in group_names):
        raise ValueError(
            "Translation group names must start with a letter and contain only "
            "letters, numbers, or underscores."
        )
    normalized_names = [name.casefold() for name in group_names]
    if len(normalized_names) != len(set(normalized_names)):
        raise ValueError("TRANSLATION_GROUPS must not contain duplicate names.")

    groups = {
        name: configured_channels_for_prefix(f"{name.upper()}_")
        for name in group_names
    }
    all_channel_ids = [channel_id for channels in groups.values() for channel_id, _ in channels]
    if len(all_channel_ids) != len(set(all_channel_ids)):
        raise ValueError("Each channel ID must belong to only one translation group.")
    return groups


def build_group_translation_routes(
    groups: dict[str, list[tuple[int, str]]],
) -> list[TranslationRoute]:
    return [
        route
        for channels in groups.values()
        for route in build_translation_routes(channels)
    ]


def _validate_unique_channel_ids(channels: list[tuple[int, str]]) -> None:
    channel_ids = [channel_id for channel_id, _ in channels]
    if len(channel_ids) != len(set(channel_ids)):
        raise ValueError("Each configured channel must have a unique channel ID.")


def build_translation_routes(
    channels: list[tuple[int, str]],
) -> list[TranslationRoute]:
    return [
        TranslationRoute(source_id, target_id, source_language, target_language)
        for source_id, source_language in channels
        for target_id, target_language in channels
        if source_id != target_id
    ]


def split_message(text: str, limit: int = 1900) -> list[str]:
    chunks = []
    while len(text) > limit:
        split_at = text.rfind(" ", 0, limit)
        if split_at <= 0:
            split_at = limit
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip()
    if text:
        chunks.append(text)
    return chunks


def translate_preserving_tokens(
    text: str,
    translate: Callable[[str], str],
) -> str:
    def translate_prose(prose: str) -> str:
        translated = translate(prose)
        if REPEATED_WORD_PATTERN.search(translated):
            logger.warning(
                "Ignoring excessively repetitive translation output; "
                "keeping the original text."
            )
            return prose
        return translated

    translated_parts: list[str] = []
    start = 0
    for match in PRESERVED_TOKEN_PATTERN.finditer(text):
        prose = text[start:match.start()]
        translated_parts.append(translate_prose(prose) if prose.strip() else prose)
        translated_parts.append(match.group())
        start = match.end()

    prose = text[start:]
    translated_parts.append(translate_prose(prose) if prose.strip() else prose)
    return "".join(translated_parts)


def translation_path(source_code: str, target_code: str) -> list[str] | None:
    languages = {
        language.code: language
        for language in argos_translate.get_installed_languages()
    }
    source = languages.get(source_code)
    target = languages.get(target_code)
    if source is None or target is None:
        return None
    if source_code == target_code:
        return [source_code]
    if source.get_translation(target) is not None:
        return [source_code, target_code]

    for intermediate_code, intermediate in languages.items():
        if intermediate_code in (source_code, target_code):
            continue
        if (
            source.get_translation(intermediate) is not None
            and intermediate.get_translation(target) is not None
        ):
            return [source_code, intermediate_code, target_code]
    return None


def validate_translation_route(source_code: str, target_code: str) -> None:
    if translation_path(source_code, target_code) is None:
        raise ValueError(
            f"No installed Argos Translate route from {source_code} to {target_code}. "
            f"Find a compatible model with "
            f"'argospm search --from-lang {source_code} --to-lang {target_code}', "
            "or install both directions through an intermediate language."
        )


def log_bot_ready(
    client_user: object,
    channels: list[tuple[int, str]],
) -> None:
    channel_summary = " <-> ".join(
        f"{channel_id} ({language})" for channel_id, language in channels
    )
    logger.info(
        "Logged in as %s; translating between %s.",
        client_user,
        channel_summary,
    )


class ChannelTranslator:
    def __init__(
        self,
        client: discord.Client,
        routes: list[TranslationRoute],
        store: MessageStore,
        *,
        translator_factory: Callable[..., TranslationClient] = ArgosTranslator,
    ) -> None:
        self.client = client
        self.routes: dict[int, list[TranslationRoute]] = {}
        for route in routes:
            self.routes.setdefault(route.source_channel_id, []).append(route)
        self.store = store
        self.translator_factory = translator_factory
        self.translation_lock = asyncio.Lock()
        self.webhooks: dict[int, discord.Webhook] = {}

    async def translate_message(self, content: str, route: TranslationRoute) -> str:
        async with self.translation_lock:
            translator = self.translator_factory(
                source=route.source_language,
                target=route.target_language,
            )
            return await asyncio.to_thread(
                translate_preserving_tokens,
                content,
                translator.translate,
            )

    @staticmethod
    def media_urls(message: discord.Message) -> list[str]:
        if message.attachments or re.search(r"https?://[^\s<>]+", message.content):
            return []

        for source_embed in message.embeds:
            image_url = source_embed.image.url
            thumbnail_url = source_embed.thumbnail.url
            for url in (image_url, thumbnail_url):
                if url:
                    return [url]
        return []

    @staticmethod
    async def message_files(message: discord.Message) -> list[discord.File]:
        files: list[discord.File] = []
        for attachment in message.attachments:
            try:
                files.append(await attachment.to_file(use_cached=True))
            except discord.HTTPException:
                logger.exception(
                    "Could not download attachment %s from message %s.",
                    attachment.filename,
                    message.id,
                )
        return files

    @staticmethod
    def format_chunks(author_name: str, text: str) -> list[str]:
        safe_name = discord.utils.escape_markdown(author_name)
        prefix = f"**{safe_name}**\n"
        chunks = split_message(text, max(1, 2000 - len(prefix)))
        if not chunks:
            return []
        chunks[0] = prefix + chunks[0]
        return chunks

    @staticmethod
    def format_webhook_chunks(text: str, reply_quote: str | None = None) -> list[str]:
        prefix = f"{reply_quote}\n" if reply_quote else ""
        chunks = split_message(text, max(1, 2000 - len(prefix)))
        if not chunks and prefix:
            chunks = [""]
        if chunks and prefix:
            chunks[0] = prefix + chunks[0]
        return chunks

    async def resolve_channel(self, channel_id: int) -> discord.TextChannel | None:
        channel = self.client.get_channel(channel_id)
        if channel is not None:
            return channel
        try:
            fetched = await self.client.fetch_channel(channel_id)
        except discord.HTTPException:
            logger.exception("Could not access channel %s.", channel_id)
            return None
        return fetched

    async def get_translation_webhook(
        self,
        channel: discord.TextChannel,
        *,
        create: bool = False,
    ) -> discord.Webhook | None:
        cached = self.webhooks.get(channel.id)
        if cached is not None:
            return cached

        try:
            available_webhooks = await channel.webhooks()
        except discord.Forbidden:
            if create:
                logger.warning(
                    "Missing Manage Webhooks permission in channel %s; "
                    "sending translations as the bot instead.",
                    channel.id,
                )
            return None
        except discord.HTTPException:
            logger.exception(
                "Could not list webhooks in channel %s; sending as the bot.",
                channel.id,
            )
            return None

        bot_user = self.client.user
        webhook = next(
            (
                item
                for item in available_webhooks
                if item.name == "Channel Translator"
                and bot_user is not None
                and item.user is not None
                and item.user.id == bot_user.id
            ),
            None,
        )
        if webhook is None and create:
            try:
                webhook = await channel.create_webhook(name="Channel Translator")
            except discord.Forbidden:
                logger.warning(
                    "Missing Manage Webhooks permission in channel %s; "
                    "sending translations as the bot instead.",
                    channel.id,
                )
                return None
            except discord.HTTPException:
                logger.exception(
                    "Could not create a translation webhook in channel %s; "
                    "sending as the bot.",
                    channel.id,
                )
                return None

        if webhook is not None:
            self.webhooks[channel.id] = webhook
        return webhook

    async def send_copy(
        self,
        target_channel: discord.TextChannel,
        author: discord.abc.User,
        translated_text: str,
        files: list[discord.File],
        group_id: int,
        *,
        reply_quote: str | None = None,
    ) -> None:
        webhook = await self.get_translation_webhook(target_channel, create=True)
        chunks = (
            self.format_webhook_chunks(translated_text, reply_quote)
            if webhook is not None
            else self.format_chunks(author.display_name, translated_text)
        )
        if not chunks and files:
            chunks = (
                [""]
                if webhook is not None
                else [f"**{discord.utils.escape_markdown(author.display_name)}**"]
            )
        if not chunks and not files:
            return

        file_batches = [files[index:index + 10] for index in range(0, len(files), 10)]
        batch_count = max(len(chunks), len(file_batches), 1)

        for index in range(batch_count):
            content = chunks[index] if index < len(chunks) else ""
            kwargs: dict[str, object] = {
                "allowed_mentions": discord.AllowedMentions.none(),
            }
            if index < len(file_batches):
                kwargs["files"] = file_batches[index]
            try:
                if webhook is not None:
                    sent_message = await webhook.send(
                        content=content,
                        username=author.display_name[:80],
                        avatar_url=author.display_avatar.url,
                        wait=True,
                        **kwargs,
                    )
                    if sent_message is None:
                        raise RuntimeError(
                            f"Webhook did not return a message in channel {target_channel.id}."
                        )
                else:
                    sent_message = await target_channel.send(
                        content=content,
                        **kwargs,
                    )
            except discord.HTTPException:
                logger.exception(
                    "Could not send translation to channel %s.",
                    target_channel.id,
                )
                break
            self.store.add_copy(
                group_id,
                sent_message.id,
                target_channel.id,
                is_reply=reply_quote is not None and index == 0,
            )

    async def translate_for_route(
        self,
        message: discord.Message,
        route: TranslationRoute,
    ) -> str:
        translated = ""
        if message.content.strip():
            content = message.content.strip()
            if route.source_language == route.target_language:
                translated = content
            else:
                translated = await self.translate_message(content, route)

        for media_url in self.media_urls(message):
            if media_url not in translated:
                translated = f"{translated}\n{media_url}".strip()
        return translated

    async def send_to_route(
        self,
        message: discord.Message,
        route: TranslationRoute,
        group_id: int,
        *,
        reply_quote: str | None = None,
    ) -> None:
        translated = await self.translate_for_route(message, route)
        files = await self.message_files(message)
        if not translated and not files:
            return

        target_channel = await self.resolve_channel(route.target_channel_id)
        if target_channel is None:
            return
        await self.send_copy(
            target_channel,
            message.author,
            translated,
            files,
            group_id,
            reply_quote=reply_quote,
        )

    async def resolve_reply_quote(
        self,
        message: discord.Message,
    ) -> str | None:
        reference = message.reference
        if reference is None or reference.message_id is None:
            return None

        parent_message = getattr(reference, "resolved", None)
        if parent_message is None:
            try:
                parent_message = await message.channel.fetch_message(reference.message_id)
            except discord.NotFound:
                return None
            except discord.HTTPException:
                logger.exception(
                    "Could not fetch replied-to message %s from channel %s.",
                    reference.message_id,
                    message.channel.id,
                )
                return None

        author_name = discord.utils.escape_markdown(parent_message.author.display_name)
        excerpt = parent_message.content.strip() or "[attachment]"
        excerpt = excerpt[:300]
        quoted_lines = excerpt.splitlines() or [""]
        return "\n".join(
            [f"> **{author_name}:** {quoted_lines[0]}"]
            + [f"> {line}" for line in quoted_lines[1:]]
        )

    async def on_message(self, message: discord.Message) -> None:
        source_routes = self.routes.get(message.channel.id)
        if message.author.bot or source_routes is None:
            return

        content = message.content.strip()
        if not content and not message.attachments and not self.media_urls(message):
            return

        group_id = self.store.create_group(message.id, message.channel.id)
        reply_quote = await self.resolve_reply_quote(message)
        for target_route in source_routes:
            try:
                await self.send_to_route(
                    message,
                    target_route,
                    group_id,
                    reply_quote=reply_quote,
                )
            except RuntimeError:
                logger.exception(
                    "Translation failed for message %s to channel %s.",
                    message.id,
                    target_route.target_channel_id,
                )

    async def fetch_channel_message(
        self,
        channel_id: int,
        message_id: int,
    ) -> tuple[discord.TextChannel, discord.Message] | None:
        channel = await self.resolve_channel(channel_id)
        if channel is None:
            return None
        webhook = await self.get_translation_webhook(channel)
        if webhook is not None:
            try:
                message = await webhook.fetch_message(message_id)
                return channel, message
            except discord.NotFound:
                pass
            except discord.HTTPException:
                logger.exception(
                    "Could not fetch webhook message %s from channel %s.",
                    message_id,
                    channel_id,
                )
        try:
            message = await channel.fetch_message(message_id)
        except discord.NotFound:
            return None
        except discord.HTTPException:
            logger.exception(
                "Could not fetch message %s from channel %s.",
                message_id,
                channel_id,
            )
            return None
        return channel, message

    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent) -> None:
        group = self.store.group_for_message(payload.message_id)
        source_routes = self.routes.get(payload.channel_id)
        if group is None or source_routes is None:
            return

        fetched = await self.fetch_channel_message(payload.channel_id, payload.message_id)
        if fetched is None:
            return
        _, edited_message = fetched
        if edited_message.author.bot:
            return

        group_id, copies = group
        for target_route in source_routes:
            targets = [
                copy
                for copy in copies
                if copy.channel_id == target_route.target_channel_id
                and not copy.is_origin
            ]
            is_reply = any(copy.is_reply for copy in targets)
            reply_quote = (
                await self.resolve_reply_quote(edited_message)
                if is_reply
                else None
            )
            translated = await self.translate_for_route(edited_message, target_route)
            files = await self.message_files(edited_message)
            target_channel = await self.resolve_channel(target_route.target_channel_id)
            if target_channel is None:
                continue
            webhook = await self.get_translation_webhook(target_channel)
            chunks = (
                self.format_webhook_chunks(translated, reply_quote)
                if webhook is not None
                else self.format_chunks(edited_message.author.display_name, translated)
            )
            if not chunks and files:
                chunks = (
                    [""]
                    if webhook is not None
                    else [f"**{discord.utils.escape_markdown(edited_message.author.display_name)}**"]
                )
            file_batches = [files[index:index + 10] for index in range(0, len(files), 10)]
            batch_count = max(len(chunks), len(file_batches))

            for index in range(batch_count):
                content = chunks[index] if index < len(chunks) else ""
                file_batch = file_batches[index] if index < len(file_batches) else []
                if index < len(targets):
                    target = await self.fetch_channel_message(
                        target_route.target_channel_id,
                        targets[index].message_id,
                    )
                    if target is None:
                        continue
                    _, copied_message = target
                    try:
                        await copied_message.edit(
                            content=content,
                            attachments=file_batch,
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except discord.HTTPException:
                        logger.exception(
                            "Could not update copied message %s.",
                            copied_message.id,
                        )
                else:
                    kwargs: dict[str, object] = {
                        "allowed_mentions": discord.AllowedMentions.none(),
                    }
                    if file_batch:
                        kwargs["files"] = file_batch
                    try:
                        if webhook is not None:
                            copied_message = await webhook.send(
                                content=content,
                                username=edited_message.author.display_name[:80],
                                avatar_url=edited_message.author.display_avatar.url,
                                wait=True,
                                **kwargs,
                            )
                            if copied_message is None:
                                raise RuntimeError(
                                    "Webhook did not return the updated copy."
                                )
                        else:
                            copied_message = await target_channel.send(
                                content=content,
                                **kwargs,
                            )
                    except discord.HTTPException:
                        logger.exception(
                            "Could not send an updated copy to channel %s.",
                            target_route.target_channel_id,
                        )
                        continue
                    self.store.add_copy(
                        group_id,
                        copied_message.id,
                        target_route.target_channel_id,
                    )

            for extra in targets[batch_count:]:
                target = await self.fetch_channel_message(
                    target_route.target_channel_id,
                    extra.message_id,
                )
                if target is not None:
                    try:
                        await target[1].delete()
                    except discord.HTTPException:
                        logger.exception("Could not delete extra copied message %s.", extra.message_id)
                self.store.forget_copy(extra.message_id)

    async def delete_message_copies(self, message_id: int) -> None:
        group = self.store.group_for_message(message_id)
        if group is None:
            return
        group_id, copies = group
        self.store.forget_group(group_id)
        for copied in copies:
            if copied.message_id == message_id:
                continue
            target = await self.fetch_channel_message(copied.channel_id, copied.message_id)
            if target is not None:
                try:
                    await target[1].delete()
                except discord.HTTPException:
                    logger.exception("Could not delete copied message %s.", copied.message_id)

    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        await self.delete_message_copies(payload.message_id)

    @staticmethod
    def reaction_key(emoji: discord.PartialEmoji) -> str:
        if emoji.id is not None:
            return f"custom:{emoji.id}"
        return f"unicode:{emoji.name}"

    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        bot_user = self.client.user
        if bot_user is None or payload.user_id == bot_user.id:
            return
        group = self.store.group_for_message(payload.message_id)
        if group is None:
            return

        group_id, copies = group
        emoji_key = self.reaction_key(payload.emoji)
        self.store.add_reaction(group_id, emoji_key, payload.user_id, payload.message_id)
        for copied in copies:
            if copied.message_id == payload.message_id:
                continue
            target = await self.fetch_channel_message(copied.channel_id, copied.message_id)
            if target is None:
                continue
            try:
                await target[1].add_reaction(payload.emoji)
            except discord.HTTPException:
                logger.exception("Could not mirror reaction to message %s.", copied.message_id)

    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        bot_user = self.client.user
        if bot_user is None or payload.user_id == bot_user.id:
            return
        group = self.store.group_for_message(payload.message_id)
        if group is None:
            return

        group_id, copies = group
        emoji_key = self.reaction_key(payload.emoji)
        still_used = self.store.remove_reaction(
            group_id,
            emoji_key,
            payload.user_id,
            payload.message_id,
        )
        if still_used:
            return

        bot_member = discord.Object(id=bot_user.id)
        for copied in copies:
            target = await self.fetch_channel_message(copied.channel_id, copied.message_id)
            if target is None:
                continue
            try:
                await target[1].remove_reaction(payload.emoji, bot_member)
            except discord.NotFound:
                continue
            except discord.HTTPException:
                logger.exception("Could not remove mirrored reaction from %s.", copied.message_id)

    async def on_raw_bulk_message_delete(
        self,
        payload: discord.RawBulkMessageDeleteEvent,
    ) -> None:
        for message_id in payload.message_ids:
            await self.delete_message_copies(message_id)


async def run_bot() -> None:
    load_dotenv()

    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise ValueError("DISCORD_BOT_TOKEN must be set in the .env file.")

    channel_groups = configured_channel_groups()
    routes = build_group_translation_routes(channel_groups)
    for route in routes:
        if route.source_language != route.target_language:
            validate_translation_route(route.source_language, route.target_language)

    intents = discord.Intents.default()
    intents.message_content = True
    intents.reactions = True
    client = discord.Client(intents=intents)
    store = MessageStore(os.getenv("MESSAGE_STORE_PATH", "translator_state.sqlite3"))
    translator = ChannelTranslator(client, routes, store)

    @client.event
    async def on_ready() -> None:
        for group_name, channels in channel_groups.items():
            logger.info("Translation group '%s':", group_name)
            log_bot_ready(client.user, channels)

    @client.event
    async def on_message(message: discord.Message) -> None:
        await translator.on_message(message)

    @client.event
    async def on_raw_message_edit(payload: discord.RawMessageUpdateEvent) -> None:
        await translator.on_raw_message_edit(payload)

    @client.event
    async def on_raw_message_delete(payload: discord.RawMessageDeleteEvent) -> None:
        await translator.on_raw_message_delete(payload)

    @client.event
    async def on_raw_bulk_message_delete(
        payload: discord.RawBulkMessageDeleteEvent,
    ) -> None:
        await translator.on_raw_bulk_message_delete(payload)

    @client.event
    async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
        await translator.on_raw_reaction_add(payload)

    @client.event
    async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent) -> None:
        await translator.on_raw_reaction_remove(payload)

    try:
        await client.start(token)
    finally:
        store.close()


if __name__ == "__main__":
    try:
        asyncio.run(run_bot())
    except (ValueError, discord.LoginFailure) as exc:
        raise SystemExit(str(exc)) from exc
