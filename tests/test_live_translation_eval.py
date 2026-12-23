import os
import sys
import unittest
from unittest.mock import Mock

import discord
from dotenv import load_dotenv

from main import (
    ChannelTranslator, ConversationContext, GlossaryEntry, MessageStore,
    configured_translator_factory, normalized_language_code,
)


def display(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, errors="backslashreplace").decode(encoding))


@unittest.skipUnless(os.environ.get("RUN_LIVE_LLM_EVAL") == "1", "Live LLM evaluation is opt-in")
class LiveTranslationEval(unittest.IsolatedAsyncioTestCase):
    async def test_gaming_slang_and_conversation_context(self) -> None:
        load_dotenv()
        store = MessageStore(":memory:")
        self.addCleanup(store.close)
        translator = ChannelTranslator(
            Mock(spec=discord.Client), [], store,
            translator_factory=configured_translator_factory(),
        )
        cases = (
            (
                "MMO tank and aggro",
                "The tank pulled aggro from the boss.",
                ConversationContext(replied_to="The healer is ready for the raid."),
                (("tank",), ("aggro",)),
            ),
            (
                "Gaming cooldown and respawn",
                "I'll wait for my cooldown before I respawn.",
                ConversationContext(recent_messages=("The boss defeated our team.",)),
                (("cooldown", "abklingzeit"), ("respawn", "wiederbele", "wiedereinstieg")),
            ),
            (
                "Buff and nerf",
                "The last patch nerfed my character, but the healer got a buff.",
                ConversationContext(recent_messages=("Let's discuss the game update.",)),
                (("nerf", "abgeschwächt", "geschwächt"), ("buff", "verstärkt", "stärkung")),
            ),
            (
                "Military tank",
                "The tank crossed the bridge during the military parade.",
                ConversationContext(recent_messages=("The army is holding a parade.",)),
                (("panzer",), ("brücke",)),
            ),
        )
        for label, text, context, checks in cases:
            with self.subTest(case=label):
                result = await translator.translate_message(text, "en", ["de"], context=context)
                output = result.translations["de"]
                display(f"\n{label}: {output}")
                self.assertEqual(normalized_language_code(result.detected_language or ""), "en")
                for alternatives in checks:
                    self.assertTrue(
                        any(word in output.casefold() for word in alternatives),
                        f"{label}: expected one of {alternatives!r}, got {output!r}",
                    )

        result = await translator.translate_message(
            "The tank completed the quest.", "en", ["de"],
            context=ConversationContext(recent_messages=("The raid is over.",)),
            glossary=(GlossaryEntry("en", "de", "quest", "Aufgabe"),),
        )
        display(f"\nGaming glossary: {result.translations['de']}")
        self.assertIn("aufgabe", result.translations["de"].casefold())

    async def test_single_channel_language_pair(self) -> None:
        load_dotenv()
        store = MessageStore(":memory:")
        self.addCleanup(store.close)
        translator = ChannelTranslator(
            Mock(spec=discord.Client), [], store,
            translator_factory=configured_translator_factory(),
        )
        cases = (
            ("The red car is parked in front of the house.", "en", (("rot",), ("auto", "wagen"), ("haus",))),
            ("Der rote Wagen steht vor dem Haus.", "de", (("red",), ("car", "vehicle"), ("house",))),
            ("Le train arrive demain matin.", "fr", ()),
        )
        for text, expected_language, words in cases:
            with self.subTest(text=text):
                result = await translator.translate_message(text, "en", ["de", "en"])
                local = "\n".join(translator.single_channel_chunks(text, ("en", "de"), result))
                display(f"\nSingle channel: detected={result.detected_language}, reply={local!r}")
                self.assertIsNotNone(result.detected_language)
                self.assertEqual(normalized_language_code(result.detected_language or ""), expected_language)
                if words:
                    self.assertTrue(local)
                    for alternatives in words:
                        self.assertTrue(any(word in local.casefold() for word in alternatives))
                else:
                    self.assertEqual(local, "")

    async def test_synthetic_messages(self) -> None:
        load_dotenv()
        factory = configured_translator_factory()
        store = MessageStore(":memory:")
        self.addCleanup(store.close)
        translator = ChannelTranslator(Mock(spec=discord.Client), [], store, translator_factory=factory)
        cases = (
            (
                "German in English channel",
                "Guten Morgen, der Server wird morgen neu gestartet.",
                "en", "de",
                {"en": (("server",), ("restart", "reboot"), ("tomorrow",)),
                 "ru": (("сервер",), ("перезагруз", "перезапуст", "перезапуск", "перезапущ"), ("завтра",))},
                (),
            ),
            (
                "English in German channel",
                "Please close the door before you leave the room.",
                "de", "en",
                {"de": (("tür",), ("schließ", "schliess", "schlies", "zumach")),
                 "ru": (("двер",), ("закрой", "закры"))},
                (),
            ),
            (
                "Russian in German channel",
                "Привет, я вернусь завтра после работы.",
                "de", "ru",
                {"de": (("morgen",), ("arbeit",)),
                 "en": (("tomorrow",), ("work",))},
                (),
            ),
            (
                "Protected tokens",
                "Hallo <@123> https://example.test `sample` wir starten morgen.",
                "en", "de",
                {"en": (("tomorrow",),), "ru": (("завтра",),)},
                ("<@123>", "https://example.test", "`sample`"),
            ),
        )
        for label, text, channel_language, expected_language, checks, protected in cases:
            try:
                result = await translator.translate_message(text, channel_language, ["de", "en", "ru"])
            except RuntimeError as exc:
                self.fail(f"Live provider request failed for {label}: {exc}")
            display(f"\n{label}: detected={result.detected_language}")
            for language, output in result.translations.items():
                display(f"  {language}: {output}")
            with self.subTest(case=label):
                self.assertIsNotNone(result.detected_language)
                self.assertEqual(normalized_language_code(result.detected_language or ""), expected_language)
                self.assertEqual(result.translations[expected_language], text)
                for language, groups in checks.items():
                    output = result.translations[language].casefold()
                    for alternatives in groups:
                        self.assertTrue(
                            any(word in output for word in alternatives),
                            f"{label} {language}: expected one of {alternatives!r}, got {output!r}",
                        )
                for output in result.translations.values():
                    for token in protected:
                        self.assertIn(token, output)

        try:
            ambiguous = await translator.translate_message("ok", "en", ["de", "en", "ru"])
        except RuntimeError as exc:
            self.fail(f"Live provider request failed for ambiguous input: {exc}")
        display(f"\nAmbiguous short input: detected={ambiguous.detected_language}")
        for language, output in ambiguous.translations.items():
            display(f"  {language}: {output}")
        self.assertEqual(set(ambiguous.translations), {"de", "en", "ru"})
        self.assertTrue(all(output.strip() for output in ambiguous.translations.values()))
