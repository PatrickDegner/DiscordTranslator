import os
import sys
import unittest
from unittest.mock import Mock

import discord
from dotenv import load_dotenv

from main import ChannelTranslator, MessageStore, configured_translator_factory, normalized_language_code


def display(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, errors="backslashreplace").decode(encoding))


@unittest.skipUnless(os.environ.get("RUN_LIVE_LLM_EVAL") == "1", "Live LLM evaluation is opt-in")
class LiveTranslationEval(unittest.IsolatedAsyncioTestCase):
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
                local = translator.single_channel_translation(text, ("en", "de"), result)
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
