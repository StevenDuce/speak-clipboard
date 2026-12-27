"""Speak Clipboard: choose and shape a local voice, and hear copied text with one key.

Copy any text (for example with the Copy button under a Claude response), press
Ctrl+Alt+C, and it is read aloud. Press the hotkey again to stop.

The window picks the voice (Kokoro neural voices from Speech Studio, or a Windows
voice), mixes two voices, and sets speed and volume. Changes are saved at once to
%LOCALAPPDATA%\\speak-clipboard\\config.json, which speak.py uses too.

Minimizing the window keeps the app (and the hotkey) running. Closing it, or Quit, ends the app.
Run with Speech Studio's pythonw.exe; install.ps1 makes the shortcuts.
  voice_app.pyw [--minimized]
"""
from __future__ import annotations

import collections
import ctypes
import ctypes.wintypes as wt
import logging
import queue
import random
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import speak_core as core  # noqa: E402
from speak import stop_previous as stop_command_line_voice  # noqa: E402

TITLE = "Speak Clipboard"
SAMPLE = "This is how the text you copy will sound when you press the hotkey."
KEYS = [chr(c) for c in range(ord("A"), ord("Z") + 1)] + [str(d) for d in range(10)]
STARTUP_LINK = (Path.home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup"
                / f"{TITLE}.lnk")
ICON_PATH = HERE / "assets" / "speak-clipboard.ico"  # drawn by make_icon.py
APP_ID = "SpeakClipboard.App"  # own taskbar identity, so Windows shows this icon, not Python's

# Design tokens: a light bench with one graphite display; colour comes only from the voices.
BENCH = "#E4E7EA"     # window
PLATE = "#F3F5F6"     # settings panel
GRAPHITE = "#1F242B"  # text, primary button, the display
GRAPHITE_HOVER = "#39414B"
PENCIL = "#5E6873"    # secondary text, neutral slider fill
GROOVE = "#C9CFD5"    # borders, empty slider track
DISPLAY_TEXT = "#F3F5F6"
DISPLAY_MUTED = "#9AA5B1"
DISPLAY_IDLE = "#3A424C"  # resting level bars

DISPLAY_FONT = "Bahnschrift SemiBold"
READOUT_FONT = "Bahnschrift SemiCondensed"
UI_FONT = "Segoe UI Variable Text"

BARS = 58

user32 = ctypes.windll.user32
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY, WM_QUIT, WM_APP_REKEY = 0x0312, 0x0012, 0x8001
HOTKEY_ID = 0x5C01

core.APP_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(filename=core.LOG_PATH, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("voice_app")
# phonemizer resets its own level on each call, so keep its chatter out of the app log this way.
logging.getLogger("phonemizer").propagate = False
logging.getLogger("kokoro_onnx").setLevel(logging.ERROR)


def animations_enabled() -> bool:
    """Windows' 'Animation effects' setting (Settings > Accessibility > Visual effects)."""
    flag = wt.BOOL(True)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(flag), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(flag.value)


class HotkeyThread(threading.Thread):
    """Owns the global Ctrl+Alt+<key> hotkey (RegisterHotKey on its own message loop)."""

    def __init__(self, key: str, events: queue.Queue):
        super().__init__(daemon=True)
        self.key, self.events = key, events
        self.thread_id = 0
        self.started_loop = threading.Event()

    def _register(self) -> None:
        user32.UnregisterHotKey(None, HOTKEY_ID)
        if user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord(self.key)):
            self.events.put(("hotkey", f"Ctrl+Alt+{self.key}"))
        else:
            self.events.put(("hotkey-error", f"Ctrl+Alt+{self.key} is taken by another program. "
                                             "Choose another letter under Hotkey."))

    def run(self) -> None:
        self.thread_id = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create the message queue
        self.started_loop.set()
        self._register()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.events.put(("press", ""))
            elif msg.message == WM_APP_REKEY:
                self._register()
        user32.UnregisterHotKey(None, HOTKEY_ID)

    def set_key(self, key: str) -> None:
        self.key = key
        self.started_loop.wait(2)
        user32.PostThreadMessageW(self.thread_id, WM_APP_REKEY, 0, 0)

    def quit(self) -> None:
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


class LevelStrip:
    """The display's level bars: real loudness while Kokoro speaks, resting otherwise."""

    def __init__(self, parent, width: int, height: int):
        self.canvas = tk.Canvas(parent, width=width, height=height, bg=GRAPHITE,
                                highlightthickness=0, bd=0)
        self.w, self.h = width, height
        self.canvas.bind("<Configure>", self._resized)
        self.levels = collections.deque([0.0] * BARS, maxlen=BARS)
        self.color = core.voice_color("af_heart")
        self.animate = animations_enabled()
        self.last_real = 0.0
        self._at_rest = True
        self.draw()

    def _resized(self, event) -> None:
        self.w, self.h = event.width, event.height
        self.draw()

    def push(self, level: float) -> None:
        self.levels.append(min(1.0, (level / 0.22) ** 0.6))
        self.last_real = time.monotonic()
        self._at_rest = False

    def tick(self, speaking: bool) -> None:
        if not speaking and self._at_rest:
            return
        if speaking:
            self._at_rest = False
            if time.monotonic() - self.last_real > 0.4:
                # No level data (Windows voice, or still synthesizing the first words): a gentle pulse.
                self.levels.append(0.15 + 0.25 * random.random() if self.animate else 0.3)
        else:
            # Settle back to rest after speaking: the one movement that is not live audio.
            self.levels.append(0.0)
            if not self.animate:
                self.levels.extend([0.0] * BARS)
        self.draw()
        if not speaking and all(level <= 0.02 for level in self.levels):
            self._at_rest = True

    def draw(self) -> None:
        c = self.canvas
        c.delete("all")
        gap = 3
        bar = (self.w - gap * (BARS - 1)) / BARS
        mid = self.h / 2
        for i, level in enumerate(self.levels):
            x = i * (bar + gap)
            half = max(1.5, level * (self.h / 2 - 2))
            c.create_rectangle(x, mid - half, x + bar, mid + half, width=0,
                               fill=self.color if level > 0.02 else DISPLAY_IDLE)


class App:
    def __init__(self, root: ctk.CTk, minimized: bool):
        self.root = root
        self.cfg = core.load_config()
        self.events: queue.Queue = queue.Queue()
        self.speaker = core.Speaker(
            on_state=lambda s, d="": self.events.put(("state", (s, d))),
            on_level=lambda level: self.events.put(("level", level)),
        )
        self.hotkey_text = f"Ctrl+Alt+{self.cfg['hotkey']}"
        self._load_voices()
        self._build()
        self._refresh()
        self.hotkeys = HotkeyThread(self.cfg["hotkey"], self.events)
        self.hotkeys.start()
        self.status.configure(text=self._ready_text())
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.after(100, self._poll)
        if minimized:
            root.after(100, root.iconify)

    # --- Data -------------------------------------------------------------------
    def _load_voices(self) -> None:
        try:
            ids = core.kokoro_voice_ids(self.cfg)
        except Exception as exc:  # noqa: BLE001
            log.warning("no Kokoro voices: %s", exc)
            ids = []
        if self.cfg["voice"] not in ids:
            ids.append(self.cfg["voice"])
        # Speech Studio's nine named voices first, then the rest by name.
        ids.sort(key=lambda v: (v not in core.STUDIO_NAMES, core.voice_name(v)))
        self.voice_ids = ids
        self.label_of = {v: f"{core.voice_name(v)} ({core.voice_kind(v)})" for v in ids}
        self.id_of = {label: v for v, label in self.label_of.items()}
        try:
            self.sapi_names = core.sapi_voices()
        except Exception as exc:  # noqa: BLE001
            log.warning("no Windows voices: %s", exc)
            self.sapi_names = []

    # --- Layout -----------------------------------------------------------------
    def _font(self, family: str, size: int, weight: str = "normal") -> ctk.CTkFont:
        return ctk.CTkFont(family=family, size=size, weight=weight)

    def _build(self) -> None:
        r = self.root
        r.title(TITLE)
        r.configure(fg_color=BENCH)
        r.resizable(False, False)
        ui, small = self._font(UI_FONT, 13), self._font(UI_FONT, 12)
        readout = self._font(READOUT_FONT, 15)

        # The display: the voice's name and its level strip.
        display = ctk.CTkFrame(r, fg_color=GRAPHITE, corner_radius=14)
        display.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 0))
        self.name = ctk.CTkLabel(display, text="", text_color=DISPLAY_TEXT, anchor="w",
                                 font=self._font(DISPLAY_FONT, 34))
        self.name.grid(row=0, column=0, sticky="w", padx=22, pady=(16, 0))
        self.kind = ctk.CTkLabel(display, text="", text_color=DISPLAY_MUTED, anchor="w", font=small)
        self.kind.grid(row=1, column=0, sticky="w", padx=22)
        display.grid_columnconfigure(0, weight=1)
        self.strip = LevelStrip(display, width=420, height=46)
        self.strip.canvas.grid(row=2, column=0, sticky="ew", padx=22, pady=(10, 18))

        # Status and the two actions.
        self.status = ctk.CTkLabel(r, text="Loading the voice. This takes a few seconds.",
                                   text_color=GRAPHITE, font=ui, anchor="w", justify="left",
                                   wraplength=440)
        self.status.grid(row=1, column=0, sticky="w", padx=24, pady=(14, 8))
        actions = ctk.CTkFrame(r, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="w", padx=22)
        ctk.CTkButton(actions, text="Speak clipboard", command=self.speak_clipboard, font=ui,
                      fg_color=GRAPHITE, hover_color=GRAPHITE_HOVER, text_color=DISPLAY_TEXT,
                      corner_radius=8, height=36, width=150).grid(row=0, column=0)
        ctk.CTkButton(actions, text="Stop", command=self.stop, font=ui, fg_color="transparent",
                      hover_color=GROOVE, text_color=GRAPHITE, border_color=GROOVE, border_width=1,
                      corner_radius=8, height=36, width=90).grid(row=0, column=1, padx=10)

        # The voice settings.
        plate = ctk.CTkFrame(r, fg_color=PLATE, corner_radius=12)
        plate.grid(row=3, column=0, sticky="ew", padx=20, pady=(18, 0))
        plate.grid_columnconfigure(1, weight=1)

        def label(row: int, text: str) -> None:
            ctk.CTkLabel(plate, text=text, text_color=PENCIL, font=small, anchor="w").grid(
                row=row, column=0, sticky="w", padx=(18, 12), pady=(14, 7) if row == 0 else 7)

        menu = dict(fg_color=BENCH, button_color=BENCH, button_hover_color=GROOVE,
                    text_color=GRAPHITE, dropdown_fg_color=PLATE, dropdown_hover_color=BENCH,
                    dropdown_text_color=GRAPHITE, font=ui, dropdown_font=ui, corner_radius=8,
                    height=32, dynamic_resizing=False)
        slider = dict(button_color=GRAPHITE, button_hover_color=GRAPHITE_HOVER, height=16)

        label(0, "Voice")
        self.voice = ctk.CTkOptionMenu(plate, values=[self.label_of[v] for v in self.voice_ids],
                                       command=lambda _v: self._changed(), width=300, **menu)
        self.voice.grid(row=0, column=1, columnspan=2, sticky="w", pady=(14, 7))

        label(1, "Mix with")
        self.blend_voice = ctk.CTkOptionMenu(
            plate, values=["None"] + [self.label_of[v] for v in self.voice_ids],
            command=lambda _v: self._changed(), width=300, **menu)
        self.blend_voice.grid(row=1, column=1, columnspan=2, sticky="w", pady=7)

        # Mix: the track is drawn in the two voices' colours, split where the thumb sits.
        self.mix_label = ctk.CTkLabel(plate, text="Mix", text_color=PENCIL, font=small, anchor="w")
        self.mix_label.grid(row=2, column=0, sticky="w", padx=(18, 12), pady=7)
        self.mix = ctk.CTkSlider(plate, from_=0, to=100, number_of_steps=20, width=230,
                                 command=lambda _v: self._changed(), **slider)
        self.mix.grid(row=2, column=1, sticky="w", pady=7)
        self.mix_out = ctk.CTkLabel(plate, text="", font=readout, text_color=GRAPHITE, width=60, anchor="e")
        self.mix_out.grid(row=2, column=2, sticky="e", padx=(0, 18))

        label(3, "Speed")
        self.speed = ctk.CTkSlider(plate, from_=0.5, to=2.0, number_of_steps=30, width=230,
                                   progress_color=PENCIL, fg_color=GROOVE,
                                   command=lambda _v: self._changed(), **slider)
        self.speed.grid(row=3, column=1, sticky="w", pady=7)
        self.speed_out = ctk.CTkLabel(plate, text="", font=readout, text_color=GRAPHITE, width=60, anchor="e")
        self.speed_out.grid(row=3, column=2, sticky="e", padx=(0, 18))

        label(4, "Volume")
        self.volume = ctk.CTkSlider(plate, from_=0, to=100, number_of_steps=20, width=230,
                                    progress_color=PENCIL, fg_color=GROOVE,
                                    command=lambda _v: self._changed(), **slider)
        self.volume.grid(row=4, column=1, sticky="w", pady=7)
        self.volume_out = ctk.CTkLabel(plate, text="", font=readout, text_color=GRAPHITE, width=60, anchor="e")
        self.volume_out.grid(row=4, column=2, sticky="e", padx=(0, 18))

        label(5, "Sample")
        sample_row = ctk.CTkFrame(plate, fg_color="transparent")
        sample_row.grid(row=5, column=1, columnspan=2, sticky="w", pady=(7, 16))
        self.sample = ctk.CTkEntry(sample_row, width=176, height=32, font=small, fg_color=BENCH,
                                   border_color=GROOVE, text_color=GRAPHITE, corner_radius=8)
        self.sample.insert(0, SAMPLE)
        self.sample.grid(row=0, column=0)
        ctk.CTkButton(sample_row, text="Play sample", command=self.play_sample, font=ui,
                      fg_color="transparent", hover_color=BENCH, text_color=GRAPHITE,
                      border_color=GROOVE, border_width=1, corner_radius=8, height=32,
                      width=96).grid(row=0, column=1, padx=(8, 0))

        # Less frequent settings.
        foot = ctk.CTkFrame(r, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=22, pady=(14, 18))
        foot.grid_columnconfigure(3, weight=1)
        ctk.CTkLabel(foot, text="Hotkey  Ctrl+Alt+", text_color=PENCIL, font=small).grid(row=0, column=0)
        self.key = ctk.CTkOptionMenu(foot, values=KEYS, width=58, command=lambda _v: self._key_changed(),
                                     **{**menu, "fg_color": PLATE, "button_color": PLATE})
        self.key.grid(row=0, column=1, padx=(4, 18))
        check = dict(font=small, text_color=GRAPHITE, fg_color=GRAPHITE, hover_color=GRAPHITE_HOVER,
                     border_color=PENCIL, border_width=1, corner_radius=4, checkbox_width=18,
                     checkbox_height=18)
        self.startup = ctk.CTkCheckBox(foot, text="Start with Windows", command=self._startup_changed,
                                       **check)
        self.startup.grid(row=0, column=2, sticky="w")
        self.use_sapi = ctk.CTkCheckBox(foot, text="Use a Windows voice instead",
                                        command=self._changed, **check)
        self.use_sapi.grid(row=1, column=0, columnspan=3, sticky="w", pady=(12, 0))
        self.sapi_voice = ctk.CTkOptionMenu(foot, values=["Windows default"] + self.sapi_names,
                                            command=lambda _v: self._changed(), width=230,
                                            **{**menu, "fg_color": PLATE, "button_color": PLATE})
        self.sapi_voice.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ctk.CTkButton(foot, text="Quit", command=self.quit, font=ui, fg_color="transparent",
                      hover_color=GROOVE, text_color=PENCIL, corner_radius=8, height=32,
                      width=70).grid(row=1, column=4, sticky="e", pady=(12, 0))

        # Current values.
        self.voice.set(self.label_of[self.cfg["voice"]])
        other = self.cfg["blend_voice"]
        self.blend_voice.set(self.label_of.get(other, "None"))
        self.mix.set(round((1 - self.cfg["blend"]) * 100) if other else 50)
        self.speed.set(self.cfg["speed"])
        self.volume.set(self.cfg["volume"] * 100)
        self.key.set(self.cfg["hotkey"])
        (self.startup.select if STARTUP_LINK.exists() else self.startup.deselect)()
        (self.use_sapi.select if self.cfg["engine"] == "sapi" else self.use_sapi.deselect)()
        self.sapi_voice.set(self.cfg["sapi_voice"] if self.cfg["sapi_voice"] in self.sapi_names
                            else "Windows default")

    # --- Settings ---------------------------------------------------------------
    def _refresh(self) -> None:
        """Show the current settings in the display, readouts and visible rows."""
        cfg = self.cfg
        if cfg["engine"] == "sapi":
            self.name.configure(text="Windows voice")
            self.kind.configure(text=cfg["sapi_voice"] or "The Windows default voice")
            self.strip.color = "#C9CFD5"
        else:
            a, b, share_b = cfg["voice"], cfg["blend_voice"], cfg["blend"]
            if b and share_b > 0:
                self.name.configure(text=f"{core.voice_name(a)} + {core.voice_name(b)}")
                self.kind.configure(text=f"{round((1 - share_b) * 100)}% {core.voice_kind(a)} ({a}), "
                                         f"{round(share_b * 100)}% {core.voice_kind(b)} ({b})")
                self.strip.color = core.mix_color(core.voice_color(a), core.voice_color(b), share_b)
            else:
                self.name.configure(text=core.voice_name(a))
                self.kind.configure(text=f"{core.voice_kind(a)} voice ({a})")
                self.strip.color = core.voice_color(a)
        self.strip.draw()

        if cfg["blend_voice"]:
            a, b = cfg["voice"], cfg["blend_voice"]
            for w in (self.mix_label, self.mix, self.mix_out):
                w.grid()
            self.mix.configure(progress_color=core.voice_color(a), fg_color=core.voice_color(b))
            self.mix_out.configure(text=f"{round((1 - cfg['blend']) * 100)} / {round(cfg['blend'] * 100)}")
        else:
            for w in (self.mix_label, self.mix, self.mix_out):
                w.grid_remove()
        self.speed_out.configure(text=f"{cfg['speed']:.2f}×")
        self.volume_out.configure(text=f"{round(cfg['volume'] * 100)}%")
        if cfg["engine"] == "sapi":
            self.sapi_voice.grid()
        else:
            self.sapi_voice.grid_remove()

    def _changed(self) -> None:
        blend_label = self.blend_voice.get()
        blend_voice = self.id_of.get(blend_label, "")
        sapi = self.sapi_voice.get()
        self.cfg.update(
            engine="sapi" if self.use_sapi.get() else "kokoro",
            voice=self.id_of.get(self.voice.get(), self.cfg["voice"]),
            blend_voice=blend_voice,
            blend=round(1 - self.mix.get() / 100, 2) if blend_voice else 0.0,
            speed=round(self.speed.get(), 2),
            volume=round(self.volume.get() / 100, 2),
            sapi_voice="" if sapi == "Windows default" else sapi,
        )
        self._refresh()
        try:
            core.save_config(self.cfg)
        except OSError as exc:
            self.status.configure(text=f"Settings were not saved: {exc}")

    def _key_changed(self) -> None:
        self.cfg["hotkey"] = self.key.get()
        core.save_config(self.cfg)
        self.hotkeys.set_key(self.cfg["hotkey"])

    def _startup_changed(self) -> None:
        try:
            if self.startup.get():
                make_shortcut(STARTUP_LINK, minimized=True)
            else:
                STARTUP_LINK.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            self.status.configure(text=f"Start with Windows was not changed: {exc}")
            (self.startup.select if STARTUP_LINK.exists() else self.startup.deselect)()

    # --- Actions ----------------------------------------------------------------
    def speak(self, text: str) -> None:
        stop_command_line_voice()
        self.speaker.speak(text, self.cfg)

    def speak_clipboard(self) -> None:
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        if not text.strip():
            self.status.configure(text=f"The clipboard has no text. Copy something, then press "
                                       f"{self.hotkey_text}.")
            return
        self.speak(text)

    def play_sample(self) -> None:
        self.speak(self.sample.get() or SAMPLE)

    def stop(self) -> None:
        threading.Thread(target=self.speaker.stop, daemon=True).start()

    def toggle(self) -> None:
        if self.speaker.is_speaking:
            self.stop()
        else:
            self.speak_clipboard()

    def quit(self) -> None:
        self.speaker.stop(wait=1)
        self.hotkeys.quit()
        self.root.destroy()

    def _warm_up(self) -> None:
        if self.cfg["engine"] == "kokoro":
            try:
                self.speaker.kokoro(self.cfg)
            except Exception as exc:  # noqa: BLE001
                log.exception("warm-up failed")
                self.events.put(("state", ("error", f"The natural voice could not load ({exc}). "
                                                    "A Windows voice will read instead.")))
                return
        self.events.put(("state", ("ready", "")))

    def _ready_text(self) -> str:
        return f"Copy any text, then press {self.hotkey_text} to hear it."

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "press":
                    self.toggle()
                elif kind == "level":
                    self.strip.push(value)
                elif kind == "hotkey":
                    self.hotkey_text = value
                    if not self.speaker.is_speaking:
                        self.status.configure(text=self._ready_text())
                elif kind == "hotkey-error":
                    self.status.configure(text=value)
                    log.warning(value)
                elif kind == "state":
                    state, detail = value
                    if state == "loading":
                        self.status.configure(text="Loading the voice. This takes a few seconds.")
                    elif state == "speaking":
                        self.status.configure(text=f"Reading aloud. Press {self.hotkey_text} again to stop.")
                    elif state in ("ready", "done", "stopped"):
                        self.status.configure(text=self._ready_text())
                    elif state == "error":
                        self.status.configure(text=detail)
                        log.warning(detail)
        except queue.Empty:
            pass
        speaking = self.speaker.is_speaking
        self.strip.tick(speaking)
        if not speaking:
            self.speaker.unload_if_idle(self.cfg.get("idle_unload_s", 180))
        interval = 60 if (speaking or not self.strip._at_rest) else 200
        self.root.after(interval, self._poll)


def make_icon() -> Path | None:
    """The app icon (assets/speak-clipboard.ico); drawn by make_icon.py when missing."""
    if ICON_PATH.exists():
        return ICON_PATH
    try:
        import make_icon as icon_maker

        icon_maker.main()
        return ICON_PATH
    except Exception as exc:  # noqa: BLE001
        log.warning("icon not made: %s", exc)
        return None


def pythonw() -> Path:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def make_shortcut(link: Path, *, minimized: bool = False) -> None:
    import win32com.client

    link.parent.mkdir(parents=True, exist_ok=True)
    shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(link))
    shortcut.TargetPath = str(pythonw())
    shortcut.Arguments = f'"{HERE / "voice_app.pyw"}"' + (" --minimized" if minimized else "")
    shortcut.WorkingDirectory = str(HERE)
    shortcut.Description = "Hear copied text in a local voice (Ctrl+Alt hotkey)"
    icon = make_icon()
    if icon:
        shortcut.IconLocation = str(icon)
    shortcut.Save()
    # The same AppUserModelID as the running app, so the taskbar shows this shortcut's name and icon.
    import pythoncom
    from win32comext.propsys import propsys, pscon

    store = propsys.SHGetPropertyStoreFromParsingName(str(link), None, 2, propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_ID, pythoncom.VT_LPWSTR))
    store.Commit()


START_MENU_LINK = STARTUP_LINK.parent.parent / f"{TITLE}.lnk"


def already_running() -> bool:
    """True when another copy runs; that copy's window is brought forward."""
    global _MUTEX  # held for the life of the process
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\SpeakClipboardApp")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    hwnd = user32.FindWindowW(None, TITLE)
    if hwnd:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
    return True


def main() -> None:
    if "--make-icon" in sys.argv:
        make_icon()
        return
    if "--install-shortcuts" in sys.argv:  # used by install.ps1
        make_shortcut(START_MENU_LINK)
        print(f"Shortcut: {START_MENU_LINK}")
        if "--startup" in sys.argv:
            make_shortcut(STARTUP_LINK, minimized=True)
            print(f"Shortcut: {STARTUP_LINK}")
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:  # noqa: BLE001
        pass
    if already_running():
        return
    ctk.set_appearance_mode("light")
    root = ctk.CTk()
    icon = make_icon()
    if icon:
        # Set now: customtkinter then skips its own icon. default= covers the app's other windows.
        root.iconbitmap(bitmap=str(icon), default=str(icon))
    try:
        App(root, minimized="--minimized" in sys.argv)
        root.mainloop()
    except Exception as exc:  # noqa: BLE001
        log.exception("app failed")
        messagebox.showerror(TITLE, f"Speak Clipboard stopped: {exc}\nLog: {core.LOG_PATH}")


if __name__ == "__main__":
    main()
