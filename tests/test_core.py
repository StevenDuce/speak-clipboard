"""Unit tests for speak_core (no audio). Run: python -m unittest discover -s tests"""
import sys
import tempfile
import unittest
from threading import Event
from unittest.mock import Mock, patch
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
        self.assertEqual(core.pieces(text), [text])
        parts = list(core.synthesis_parts(text))
        self.assertLessEqual(len(parts[0]), core.FIRST_CHARS)
        self.assertTrue(all(len(p) <= core.KOKORO_CHARS for p in parts))
        self.assertEqual(" ".join(parts), text)

    def test_room_for_long_reply_and_overflow(self):
        sample = "lantern " * 10239 + "harbors."
        self.assertEqual(core.PIECE_CHARS, 81920)
        self.assertEqual(len(sample), core.PIECE_CHARS)
        self.assertEqual(core.pieces(sample), [sample])
        self.assertEqual(core.pieces(sample + " Last line."), [sample, "Last line."])
        self.assertEqual(core.pieces("A" * 81921), ["A" * 81920, "A"])

    def test_long_passage_and_final_words(self):
        sentence = " ".join(f"lantern{i}" for i in range(8000)) + " harbor clear."
        parts = core.pieces(sentence)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= core.PIECE_CHARS for p in parts))
        self.assertEqual(" ".join(parts), sentence)
        spoken = list(core.synthesis_parts(sentence))
        self.assertTrue(all(0 < len(p) <= 220 for p in spoken))
        self.assertEqual(" ".join(spoken), sentence)

    def test_unbroken_text_and_paragraphs(self):
        text = ("夜" * 6000) + "\nThe last bell rang.\n" + "R" * 5000
        spoken = list(core.synthesis_parts(text))
        self.assertTrue(all(0 < len(p) <= 220 for p in spoken))
        self.assertEqual("".join(spoken).replace(" ", ""), "".join(text.split()))


class WindowsVoice(unittest.TestCase):
    def test_windows_passages_and_stop(self):
        voice = Mock()
        client = Mock()
        client.Dispatch.return_value = voice
        modules = {"pythoncom": Mock(), "win32com": Mock(client=client), "win32com.client": client}
        passage = "lantern " * 10239 + "harbors."
        text = passage + " Last line."
        with patch.dict(sys.modules, modules):
            voice.WaitUntilDone.return_value = True
            core.Speaker()._run_sapi(text, core.DEFAULTS, Event())
            calls = [call.args for call in voice.Speak.call_args_list]
            self.assertEqual(calls, [(passage, 1), ("Last line.", 1)])
            voice.Speak.reset_mock()
            stop = Event()
            voice.WaitUntilDone.side_effect = lambda ms: stop.set()
            core.Speaker()._run_sapi(text, core.DEFAULTS, stop)
            calls = [call.args for call in voice.Speak.call_args_list]
            self.assertEqual(calls, [(passage, 1), ("", 3)])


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

    def test_speaker_idle_unload_releases_model_after_timeout(self):
        sp = core.Speaker()
        sp._kokoro = object()
        sp._kokoro_key = ("m", "v")
        sp._last_used = 100.0
        self.assertFalse(sp.unload_if_idle(180, now=200.0))
        self.assertIsNotNone(sp._kokoro)
        self.assertTrue(sp.unload_if_idle(180, now=280.1))
        self.assertIsNone(sp._kokoro)
        self.assertFalse(sp.unload_if_idle(180, now=500.0))


if __name__ == "__main__":
    unittest.main()
