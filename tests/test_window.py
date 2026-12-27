"""The window's close button ends the app (no audio, no global hotkey). Windows only."""
import importlib.util
import sys
import tkinter as tk
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_app_module():
    loader = SourceFileLoader("voice_app", str(ROOT / "voice_app.pyw"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("voice_app", loader))
    loader.exec_module(module)
    return module


class CloseButton(unittest.TestCase):
    def test_close_button_ends_the_app(self):
        voice_app = load_app_module()
        root = voice_app.ctk.CTk()
        root.withdraw()
        with patch.object(voice_app, "HotkeyThread") as hotkeys:
            app = voice_app.App(root, minimized=False)
            with patch.object(app.speaker, "stop") as stop_speaking:
                root.tk.eval(root.protocol("WM_DELETE_WINDOW"))  # what Windows' X runs
        stop_speaking.assert_called_once()
        hotkeys.return_value.quit.assert_called_once()
        with self.assertRaises(tk.TclError):  # the window is gone, so mainloop returns
            root.winfo_exists()


if __name__ == "__main__":
    unittest.main()
