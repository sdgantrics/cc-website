"""Phrase truncation drops a trailing stop word and keeps at least two words."""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "site" / "assets" / "js" / "translator.js"
TAGLINE = (
    "The AI-powered platform that delivers a seamless, end-to-end "
    "single source of truth for every jobsite."
)


def phrase_from(text: str) -> str:
    src = JS.read_text()
    start = src.index("  function phraseFrom")
    end = src.index("  function norm")
    script = src[start:end] + "\nprocess.stdout.write(phraseFrom(process.argv[1]));\n"
    out = subprocess.check_output(["node", "-e", script, text], text=True)
    return out


class TranslatorPhraseTest(unittest.TestCase):
    def test_long_tagline_does_not_end_on_a_stop_word(self):
        self.assertEqual(phrase_from(TAGLINE), "The AI-powered platform that delivers")

    def test_short_phrase_keeps_two_words(self):
        self.assertEqual(phrase_from("On site"), "On site")
        self.assertEqual(phrase_from("Go a an the of for to with"), "Go a")

    def test_truncated_phrase_strips_trailing_stop_words_and_punctuation(self):
        self.assertEqual(
            phrase_from("Please send the update to the, field office tomorrow morning."),
            "Please send the update",
        )
