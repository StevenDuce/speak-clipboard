"""Speak text aloud with a local voice (command line).

Text comes from --text, --file, --clipboard, or standard input (UTF-8).
Settings (voice, speed, volume, engine) come from the Speak Clipboard config
(%LOCALAPPDATA%\\speak-clipboard\\config.json, set in the voice app) unless
overridden here. One command-line utterance plays at a time: a new one, or
--stop, ends the previous one.

Examples (run with Speech Studio's Python, or through speak.ps1):
  speak.py --text "Analysis finished"
  speak.py --clipboard
  speak.py --file report.md --voice bm_daniel --speed 0.95
  type notes.md | speak.py
  speak.py --stop
  speak.py --list-voices
  speak.py --file report.md --print-only     (show the cleaned text, say nothing)

Exit codes: 0 done or stopped, 2 no text, 1 failure.
"""
from __future__ import annotations

import argparse
import ctypes
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import speak_core as core  # noqa: E402

PID_FILE = Path(tempfile.gettempdir()) / "speak-clipboard.pid"


def _is_python(pid: int) -> bool:
    """True if pid is a running python process (guards against a reused PID)."""
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return False
        return Path(buf.value).name.lower().startswith("python")
    finally:
        kernel32.CloseHandle(handle)


def stop_previous() -> bool:
    try:
        old = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return False
    PID_FILE.unlink(missing_ok=True)
    if old == os.getpid() or not _is_python(old):
        return False
    subprocess.run(["taskkill", "/PID", str(old), "/T", "/F"],
                   capture_output=True, creationflags=0x08000000)  # CREATE_NO_WINDOW
    return True


def read_clipboard() -> str:
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        return ""
    finally:
        win32clipboard.CloseClipboard()


def main() -> int:
    ap = argparse.ArgumentParser(description="Speak text aloud with a local voice.")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--text")
    src.add_argument("--file")
    src.add_argument("--clipboard", action="store_true")
    ap.add_argument("--stop", action="store_true", help="stop the command-line voice and exit")
    ap.add_argument("--toggle", action="store_true", help="stop if speaking, else speak")
    ap.add_argument("--list-voices", action="store_true")
    ap.add_argument("--print-only", action="store_true", help="print the cleaned text, say nothing")
    ap.add_argument("--no-clean", action="store_true", help="speak the text as given")
    ap.add_argument("--engine", choices=["kokoro", "sapi"])
    ap.add_argument("--voice", help="Kokoro voice id (af_heart, bm_daniel, ...)")
    ap.add_argument("--blend-voice", help="second Kokoro voice to mix in")
    ap.add_argument("--blend", type=float, help="share of the second voice, 0..1")
    ap.add_argument("--speed", type=float, help="0.5..2.0")
    ap.add_argument("--volume", type=float, help="0..1")
    ap.add_argument("--sapi-voice", help="Windows voice name for --engine sapi")
    args = ap.parse_args()

    if args.stop:
        print("stopped" if stop_previous() else "nothing speaking")
        return 0
    if args.toggle and stop_previous():
        print("stopped")
        return 0

    cfg = core.load_config()
    for key in ("engine", "voice", "blend_voice", "blend", "speed", "volume", "sapi_voice"):
        value = getattr(args, key)
        if value is not None:
            cfg[key] = value
    cfg = core.normalize(cfg)

    speaker = core.Speaker(on_state=lambda state, detail="": detail and print(detail, file=sys.stderr))
    if args.list_voices:
        try:
            print("Kokoro voices (--voice):")
            for v in speaker.kokoro_voices(cfg):
                print("  " + core.describe_voice(v))
        except Exception as exc:  # noqa: BLE001
            print(f"  (Kokoro not available: {exc})")
        print("Windows voices (--engine sapi --sapi-voice):")
        for v in core.sapi_voices():
            print("  " + v)
        return 0

    if args.text is not None:
        text = args.text
    elif args.file:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    elif args.clipboard:
        text = read_clipboard()
    elif not sys.stdin.isatty():
        text = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace").read()
    else:
        text = ""

    spoken = text.strip() if args.no_clean else core.clean_for_speech(text)
    if args.print_only:
        sys.stdout.reconfigure(encoding="utf-8")
        print(spoken)
        return 0
    if not spoken:
        print("No text to speak.", file=sys.stderr)
        return 2

    stop_previous()
    PID_FILE.write_text(str(os.getpid()))
    errors: list[str] = []
    speaker.on_state = lambda state, detail="": state == "error" and errors.append(detail)
    try:
        speaker.speak_blocking(spoken, cfg, clean=False)
    finally:
        try:
            if PID_FILE.read_text().strip() == str(os.getpid()):
                PID_FILE.unlink()
        except OSError:
            pass
    for e in errors:
        print(e, file=sys.stderr)
    return 1 if errors and not any("using a Windows voice" in e for e in errors) else 0


if __name__ == "__main__":
    sys.exit(main())
