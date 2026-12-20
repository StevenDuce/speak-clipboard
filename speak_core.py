"""Shared core of Speak Clipboard: text cleanup, settings, and a local speaker.

Everything runs on this computer. The voice is Kokoro (neural, from the installed
Speech Studio) or, as a fallback, the Windows built-in voices (SAPI). No network,
no admin rights.

Used by:
  speak.py        command line, for people and agents ("speak this text")
  voice_app.pyw   the window with voice settings and the Ctrl+Alt hotkey
"""
from __future__ import annotations

import gc
import json
import os
import queue
import re
import threading
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path

APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "speak-clipboard"
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "app.log"

STUDIO = Path.home() / "SpeechStudioApp"

DEFAULTS = {
    "engine": "kokoro",      # kokoro | sapi
    "voice": "af_heart",     # Kokoro voice id (af_heart = Speech Studio's "Aurora")
    "blend_voice": "",       # optional second Kokoro voice mixed in
    "blend": 0.0,            # share of the second voice, 0.0 .. 1.0
    "speed": 1.0,            # 0.5 .. 2.0
    "volume": 1.0,           # 0.0 .. 1.0
    "sapi_voice": "",        # Windows voice name; empty = system default
    "hotkey": "C",           # Ctrl+Alt+<letter or digit>
    "kokoro_model": "",      # empty = Speech Studio's resources\voices\kokoro-v1.0
    "kokoro_voices": "",
    "idle_unload_s": 180,    # seconds after speaking before releasing Kokoro RAM (0 = keep loaded)
}

# Speech Studio's names for its nine favourite Kokoro voices.
STUDIO_NAMES = {
    "af_heart": "Aurora", "af_bella": "Ember", "af_nicole": "Luna", "bf_emma": "Willow",
    "am_michael": "Atlas", "am_fenrir": "Orion", "am_puck": "Jasper", "bm_george": "Rowan",
    "bm_daniel": "Sterling",
}
ACCENT = {"a": "American", "b": "British"}
GENDER = {"f": "female", "m": "male"}

# Speech Studio's colour for each of those voices (voice_claude/kokoro_files.py).
STUDIO_COLORS = {
    "af_heart": "#e8bd69", "af_bella": "#f6987b", "af_nicole": "#b7a4ef", "bf_emma": "#85d2af",
    "am_michael": "#83baf0", "am_fenrir": "#80cdd5", "am_puck": "#dca679", "bm_george": "#91bda3",
    "bm_daniel": "#b0b8d8",
}


def voice_name(voice_id: str) -> str:
    """'af_heart' -> 'Aurora'; a voice Speech Studio does not name -> 'Alloy' from 'af_alloy'."""
    return STUDIO_NAMES.get(voice_id) or voice_id.split("_", 1)[-1].capitalize()


def voice_kind(voice_id: str) -> str:
    """'af_heart' -> 'American female'."""
    return f"{ACCENT.get(voice_id[:1], '')} {GENDER.get(voice_id[1:2], '')}".strip()


def voice_color(voice_id: str) -> str:
    """Speech Studio's colour, or a pastel of the same lightness derived from the id."""
    if voice_id in STUDIO_COLORS:
        return STUDIO_COLORS[voice_id]
    import colorsys
    import zlib

    hue = (zlib.crc32(voice_id.encode()) % 360) / 360
    r, g, b = colorsys.hsv_to_rgb(hue, 0.45, 0.88)
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def mix_color(a: str, b: str, share_b: float) -> str:
    """Blend two #rrggbb colours; share_b is the part of b (0..1)."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share_b):02x}" for x, y in zip(ca, cb))


def describe_voice(voice_id: str) -> str:
    """'af_heart' -> 'Aurora - af_heart - American female'."""
    accent = ACCENT.get(voice_id[:1], "")
    gender = GENDER.get(voice_id[1:2], "")
    label = f"{voice_id} - {accent} {gender}".strip()
    name = STUDIO_NAMES.get(voice_id)
    return f"{name} - {label}" if name else label


def kokoro_voice_ids(cfg: dict) -> list[str]:
    """The English Kokoro voices in the voices file, read without loading the model."""
    import numpy as np

    _, voices = kokoro_files(cfg)
    with np.load(voices) as bundle:
        return sorted(v for v in bundle.files if v[:1] in ACCENT and v[1:2] in GENDER)


def lang_for(voice_id: str) -> str:
    return "en-gb" if voice_id.startswith("b") else "en-us"


# --- Settings ------------------------------------------------------------------

def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = dict(DEFAULTS)
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            cfg.update({k: v for k, v in stored.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return normalize(cfg)


def normalize(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    out.update(cfg)
    out["engine"] = out["engine"] if out["engine"] in ("kokoro", "sapi") else "kokoro"
    out["speed"] = min(2.0, max(0.5, float(out["speed"])))
    out["volume"] = min(1.0, max(0.0, float(out["volume"])))
    out["blend"] = min(1.0, max(0.0, float(out["blend"])))
    hotkey = str(out["hotkey"]).upper()[:1]
    out["hotkey"] = hotkey if hotkey.isalnum() else "C"
    out["idle_unload_s"] = max(0, int(float(out.get("idle_unload_s", 180) or 0)))
    return out


def save_config(cfg: dict, path: Path = CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(normalize(cfg), indent=2), encoding="utf-8")
    os.replace(tmp, path)


def kokoro_files(cfg: dict) -> tuple[Path, Path]:
    folder = STUDIO / "resources" / "voices" / "kokoro-v1.0"
    model = Path(cfg.get("kokoro_model") or folder / "kokoro-v1.0.onnx")
    voices = Path(cfg.get("kokoro_voices") or folder / "voices-v1.0.bin")
    return model, voices


# --- Text cleanup ----------------------------------------------------------------

_FENCE = re.compile(r"^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.M | re.S)
_OPEN_FENCE = re.compile(r"^[ \t]*(```|~~~).*\Z", re.M | re.S)


def clean_for_speech(text: str) -> str:
    """Turn markdown (as Claude writes it) into text that reads well aloud."""
    s = text.replace("\r\n", "\n")
    s = _FENCE.sub(" (code block) ", s)
    s = _OPEN_FENCE.sub(" (code block) ", s)
    s = re.sub(r"<[^>\n]+>", " ", s)                                  # html tags
    s = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", s)                    # images -> alt text
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)                     # links -> link text
    s = re.sub(r"https?://[^\s)>\]]+", " link ", s)                    # bare urls
    s = re.sub(r"`([^`\n]+)`", r"\1", s)                               # inline code
    # Long paths -> their last part (C:\a\b\file.txt -> file.txt, a/b/c.ts -> c.ts).
    s = re.sub(r"(?i)\b[a-z]:[\\/][^\s,;:\"'()]*[\\/]([^\s\\/,;:\"'()]+)", r"\1", s)
    s = re.sub(r"(?:[\w.~-]+/){2,}([\w.-]+)", r"\1", s)
    s = re.sub(r"(?m)^\s*\|?\s*:?-{3,}.*$", "", s)                     # table separator rows
    s = re.sub(r"(?m)^[ \t]*\|", "", s)                                # table leading pipe
    s = re.sub(r"(?m)\|[ \t]*$", "", s)                                # table trailing pipe
    s = re.sub(r"[ \t]*\|[ \t]*", ", ", s)                             # table cells
    s = re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+(.*)$", r"\1.", s)         # headings end as a sentence
    s = re.sub(r"(?m)^[ \t]*>[ \t]?", "", s)                           # blockquotes
    s = re.sub(r"(?m)^[ \t]*[-*+][ \t]+\[[ xX]\][ \t]+", "", s)        # task boxes
    s = re.sub(r"(?m)^[ \t]*[-*+][ \t]+", "", s)                       # bullets
    s = re.sub(r"(?m)^[ \t]*(-{3,}|\*{3,}|_{3,})[ \t]*$", "", s)       # rules
    s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)                          # bold
    s = re.sub(r"(?<![\w*])[*_]([^*_\n]+)[*_](?![\w*])", r"\1", s)     # italic
    s = s.replace("~~", "")
    s = s.replace("->", " to ").replace("=>", " to ").replace("&", " and ")
    s = re.sub(r"(?m)([^\s.!?:;,])[ \t]*$", r"\1.", s)                 # a line without an end gets a pause
    s = re.sub(r"\n{2,}", "\n", s)
    s = re.sub(r"(?m)^[ \t]+", "", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


FIRST_CHARS = 60
PIECE_CHARS = 81_920  # 8 chars per token of a 10,240-token reply, with overflow to later passages
KOKORO_CHARS = 220  # keep individual calls within the model's phoneme budget


def pieces(text: str, *, limit: int = PIECE_CHARS, first: int | None = None) -> list[str]:
    """Group sentences and split overlong ones without discarding their tails."""
    first = limit if first is None else min(first, limit)
    out: list[str] = []
    buf = ""
    for sentence in re.split(r"(?<=[.!?;:])\s+|\n+", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        size = limit if out else first
        if buf and len(buf) + 1 + len(sentence) > size:
            out.append(buf)
            buf = ""
            size = limit
        if len(sentence) > size:
            if not out:
                cut = sentence.rfind(" ", 0, first + 1)
                if cut > 0:
                    out.append(sentence[:cut])
                    sentence = sentence[cut:].lstrip()
            parts = textwrap.wrap(sentence, width=limit, break_on_hyphens=False)
            out.extend(parts[:-1])
            buf = parts[-1] if parts else ""
        else:
            buf = f"{buf} {sentence}".strip()
    if buf:
        out.append(buf)
    return out


def synthesis_parts(text: str):
    """Read every passage with bounded, low-latency Kokoro calls."""
    for index, passage in enumerate(pieces(text)):
        first = FIRST_CHARS if index == 0 else KOKORO_CHARS
        yield from pieces(passage, limit=KOKORO_CHARS, first=first)


# --- Speaker ----------------------------------------------------------------------

@dataclass
class Speaker:
    """Speaks one text at a time on a background thread; stop() ends it within ~0.1 s.

    on_state(state, detail) is called from the worker thread with
    'loading', 'ready', 'speaking', 'done', 'stopped' or 'error'.
    """

    on_state: callable = lambda state, detail="": None
    on_level: callable = lambda level: None  # loudness (RMS) of each 0.1 s of Kokoro audio played
    _kokoro: object = None
    _kokoro_key: tuple = ()
    _last_used: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None

    # Kokoro -------------------------------------------------------------
    def kokoro(self, cfg: dict):
        """Load (once) and return the Kokoro model; raises if it is not available."""
        model, voices = kokoro_files(cfg)
        key = (str(model), str(voices))
        with self._lock:
            if self._kokoro is None or self._kokoro_key != key:
                if not model.is_file() or not voices.is_file():
                    raise FileNotFoundError(f"Kokoro files not found: {model} / {voices}")
                self.on_state("loading", "Loading the voice model...")
                from kokoro_onnx import Kokoro
                self._kokoro = Kokoro(str(model), str(voices))
                self._kokoro_key = key
            self._last_used = time.monotonic()
        return self._kokoro

    def unload_kokoro(self) -> bool:
        """Release cached Kokoro ONNX weights from RAM when idle."""
        with self._lock:
            if self.is_speaking or self._kokoro is None:
                return False
            self._kokoro = None
            self._kokoro_key = ()
        gc.collect()
        return True

    def unload_if_idle(self, idle_s: float, *, now: float | None = None) -> bool:
        """Unload cached Kokoro model if idle for at least idle_s seconds."""
        if idle_s <= 0 or self.is_speaking:
            return False
        cur = time.monotonic() if now is None else float(now)
        with self._lock:
            if self._kokoro is None or self._last_used <= 0:
                return False
            if (cur - self._last_used) < idle_s:
                return False
            self._kokoro = None
            self._kokoro_key = ()
        gc.collect()
        return True

    def kokoro_voices(self, cfg: dict) -> list[str]:
        return sorted(v for v in self.kokoro(cfg).get_voices() if v[:1] in ACCENT)

    def _style(self, kokoro, cfg: dict):
        voice = cfg["voice"]
        other, share = cfg.get("blend_voice") or "", float(cfg.get("blend") or 0)
        if not other or other == voice or share <= 0:
            return voice
        a = kokoro.get_voice_style(voice)
        b = kokoro.get_voice_style(other)
        return (a * (1 - share) + b * share).astype(a.dtype)

    # Control ------------------------------------------------------------
    @property
    def is_speaking(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self, wait: float = 2.0) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(wait)

    def speak(self, text: str, cfg: dict, *, clean: bool = True) -> None:
        """Start speaking (stops anything already speaking). Returns at once."""
        self.stop()
        spoken = clean_for_speech(text) if clean else text.strip()
        if not spoken:
            self.on_state("error", "Nothing to read: the text is empty.")
            return
        self._stop = threading.Event()
        stop = self._stop
        cfg = normalize(cfg)
        self._thread = threading.Thread(target=self._run, args=(spoken, cfg, stop), daemon=True)
        self._thread.start()

    def speak_blocking(self, text: str, cfg: dict, *, clean: bool = True) -> None:
        self.speak(text, cfg, clean=clean)
        while self.is_speaking:
            self._thread.join(0.2)

    # Worker -------------------------------------------------------------
    def _run(self, text: str, cfg: dict, stop: threading.Event) -> None:
        try:
            if cfg["engine"] == "kokoro":
                try:
                    kokoro = self.kokoro(cfg)
                except Exception as exc:  # noqa: BLE001 - any failure: fall back
                    self.on_state("error", f"Kokoro not available ({exc}); using a Windows voice.")
                    self._run_sapi(text, cfg, stop)
                else:
                    self._run_kokoro(kokoro, text, cfg, stop)
            else:
                self._run_sapi(text, cfg, stop)
            self._last_used = time.monotonic()
            self.on_state("stopped" if stop.is_set() else "done", "")
        except Exception as exc:  # noqa: BLE001
            self._last_used = time.monotonic()
            self.on_state("error", f"Speaking failed: {exc}")

    def _run_kokoro(self, kokoro, text: str, cfg: dict, stop: threading.Event) -> None:
        import numpy as np
        import sounddevice as sd

        style = self._style(kokoro, cfg)
        lang = lang_for(cfg["voice"])
        ready: queue.Queue = queue.Queue(maxsize=3)
        failure: list[Exception] = []

        def enqueue(item):
            # A stopped long reading may leave a full queue with no consumer.
            while not stop.is_set():
                try:
                    ready.put(item, timeout=0.1)
                    return
                except queue.Full:
                    continue

        def produce():
            try:
                for part in synthesis_parts(text):
                    if stop.is_set():
                        break
                    samples, rate = kokoro.create(part, voice=style, speed=cfg["speed"], lang=lang)
                    enqueue((np.asarray(samples, dtype=np.float32) * cfg["volume"], rate))
            except Exception as exc:  # noqa: BLE001
                failure.append(exc)
            finally:
                enqueue(None)

        threading.Thread(target=produce, daemon=True).start()
        self.on_state("speaking", "")
        stream = None
        try:
            while not stop.is_set():
                try:
                    item = ready.get(timeout=0.1)
                except queue.Empty:
                    continue
                if item is None:
                    break
                samples, rate = item
                if stream is None:
                    stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
                    stream.start()
                step = int(rate * 0.1)  # write 0.1 s at a time so stop() is quick
                for i in range(0, len(samples), step):
                    if stop.is_set():
                        break
                    chunk = samples[i:i + step]
                    self.on_level(float(np.sqrt(np.mean(chunk * chunk))) if len(chunk) else 0.0)
                    stream.write(chunk.reshape(-1, 1))
            if stream is not None and not stop.is_set():
                stream.write(np.zeros((int(stream.samplerate * 0.2), 1), dtype=np.float32))
        except Exception:
            stop.set()
            raise
        finally:
            if stream is not None:
                (stream.abort if stop.is_set() else stream.stop)()
                stream.close()
        if failure and not stop.is_set():
            raise failure[0]

    def _run_sapi(self, text: str, cfg: dict, stop: threading.Event) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            voice = win32com.client.Dispatch("SAPI.SpVoice")
            wanted = cfg.get("sapi_voice") or ""
            if wanted:
                for token in voice.GetVoices():
                    if token.GetDescription() == wanted:
                        voice.Voice = token
                        break
            voice.Rate = max(-10, min(10, round((cfg["speed"] - 1.0) * 10)))
            voice.Volume = round(cfg["volume"] * 100)
            self.on_state("speaking", "")
            for passage in pieces(text):
                if stop.is_set():
                    return
                voice.Speak(passage, 1)  # SVSFlagsAsync
                while not voice.WaitUntilDone(100):
                    if stop.is_set():
                        voice.Speak("", 3)  # async + purge: stops at once
                        return
        finally:
            pythoncom.CoUninitialize()


def sapi_voices() -> list[str]:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        return [t.GetDescription() for t in win32com.client.Dispatch("SAPI.SpVoice").GetVoices()]
    finally:
        pythoncom.CoUninitialize()
