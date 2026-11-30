"""Unit tests for speak_core (no audio). Run: python -m unittest discover -s tests"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import speak_core as core  # noqa: E402


class CleanForSpeech(unittest.TestCase):
    def test_markdown_is_read_naturally(self):
        text = (
            "## Result\n"
            "Fixed the **bug** in [Bar.tsx:42](app/components/Bar.tsx:42), see "
            "`C:\\Base\\Claude\\scripts\\run.ps1` and https://example.com/x.\n\n"
            "- First item -> done\n- Second *item* café\n"
        )
        self.assertEqual(
            core.clean_for_speech(text),
            "Result.\nFixed the bug in Bar.tsx:42, see run.ps1 and link.\n"
            "First item to done.\nSecond item café.",
        )

    def test_code_blocks_are_announced_not_read(self):
        self.assertEqual(core.clean_for_speech("Run:\n```ps1\nGet-Process\n```\nDone"),
                         "Run:\n(code block).\nDone.")
        self.assertEqual(core.clean_for_speech("Start\n```py\nprint(1)"), "Start.\n(code block).")

    def test_tables_become_lists(self):
        self.assertEqual(core.clean_for_speech("| Name | Value |\n| --- | --- |\n| a | 1 |"),
                         "Name, Value.\na, 1.")

    def test_empty_text(self):
        self.assertEqual(core.clean_for_speech("  \n "), "")


class Pieces(unittest.TestCase):
    def test_first_piece_is_short_then_longer(self):
        text = " ".join(f"Sentence number {i} is here." for i in range(20))
        parts = core.pieces(text)
        self.assertLessEqual(len(parts[0]), core.FIRST_CHARS)
        self.assertTrue(all(len(p) <= core.PIECE_CHARS for p in parts))
        self.assertEqual(" ".join(parts), text)


class Settings(unittest.TestCase):
    def test_round_trip_and_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            self.assertEqual(core.load_config(path), core.normalize({}))
            core.save_config({"voice": "bm_daniel", "speed": 9, "volume": -1, "hotkey": "?",
                              "unknown": 1}, path)
            cfg = core.load_config(path)
            self.assertEqual(cfg["voice"], "bm_daniel")
            self.assertEqual((cfg["speed"], cfg["volume"], cfg["hotkey"]), (2.0, 0.0, "C"))
            self.assertNotIn("unknown", cfg)

    def test_voice_names(self):
        self.assertEqual(core.describe_voice("af_heart"), "Aurora - af_heart - American female")
        self.assertEqual(core.describe_voice("bm_lewis"), "bm_lewis - British male")
        self.assertEqual(core.lang_for("bf_emma"), "en-gb")


if __name__ == "__main__":
    unittest.main()
