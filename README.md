# Speak Clipboard

Long readings continue across as many passages as needed. Both Kokoro and Windows voices accept passages of up to 13,200 characters, slightly larger than a 13,000-character Voice Partner reply. This targets under 15 minutes per passage at ordinary speed. Voices, pauses and speed settings affect playback time. Kokoro starts with a short opening and reads the rest in parts of up to 220 characters.

Hear any copied text in a natural local voice. Copy it (for example with the Copy button under a
Claude response), press **Ctrl+Alt+C**, and it is read aloud. Press Ctrl+Alt+C again to stop.

A small window lets you pick the voice and shape it: choose one of the Kokoro voices, mix two
voices, and set the speed and volume. Everything runs on this laptop. There is no network and no
admin rights are needed.

## Why not a button under each Claude response?

The Claude desktop app does support that as a mod (a `ui.render` hook on `AssistantMessage`), but on
this laptop the Philips managed policy enforces `allowManagedHooksOnly`. That blocks every mod and
settings hook that IT has not force-enabled. A working mod was built and validated anyway; see the
end of this file. The Copy button plus a hotkey is the closest option that works today.

## Install

Requires the installed Speech Studio (`%USERPROFILE%\SpeechStudioApp`): its Python has Kokoro and
its `resources\voices\kokoro-v1.0` folder has the voices. Nothing else is installed.

```powershell
powershell -NoProfile -File C:\Base\Claude\speak-clipboard\install.ps1
```

This adds **Speak Clipboard** to the Start menu and starts it. Add `-Startup` to also start it with
Windows (or tick *Start with Windows* in the window). After a Speech Studio update, run it again.

**Without the installed Speech Studio** (for example a PC that runs it from source), name any
Python that has `kokoro_onnx`, `sounddevice`, `numpy`, `customtkinter` and `pywin32`, and the
folder that holds `kokoro-v1.0.onnx` and `voices-v1.0.bin`:

```powershell
powershell -NoProfile -File install.ps1 -Python C:\Steveabase\projects\voice-claude\.venv-media\Scripts\python.exe `
    -KokoroDir C:\Steveabase\projects\tts\voices\kokoro-v1.0
```

The Python is recorded in `%LOCALAPPDATA%\speak-clipboard\runtime.json` for `speak.ps1` and later
installs, and the Kokoro folder in the settings. `SPEAK_CLIPBOARD_PYTHON` overrides the recorded
Python. To go back to Speech Studio's Python, delete `runtime.json` and run `install.ps1` again.

## Use

- Copy text, then press **Ctrl+Alt+C**. Press it again to stop. Markdown is cleaned up for
  listening: code blocks are announced rather than read, links read as their text, long paths as
  their file name, and tables as lists.
- Use the **window** to pick the voice. *Voice* and *Mix with* blend two voices (the Mix slider
  sets the share), and *Speed* and *Volume* do what they say. *Play sample* lets you hear the
  change, and every change is saved at once.
- **Hotkey**: change the letter if Ctrl+Alt+C clashes with another program. Speech Studio's
  ReadAloud already uses Ctrl+Alt+R, S, D, T and the arrow keys.
- **Use a Windows voice instead** switches to Microsoft David or Zira. The app does this
  automatically if Kokoro cannot load.
- Minimize the window to keep the hotkey working in the background. Closing the window (**X**) or
  **Quit** ends the app and the hotkey.
- **If Ctrl+Alt+C does nothing, the app is not running** (for example after a restart with
  *Start with Windows* off). Start **Speak Clipboard** from the Start menu.

## For scripts and agents

`speak.ps1` (or `speak.py` run with Speech Studio's Python) speaks text with the same saved voice:

```powershell
powershell -NoProfile -File C:\Base\Claude\speak-clipboard\speak.ps1 --text "Analysis finished"
```

Other options: `--file report.md`, `--clipboard`, piped text, `--stop`, `--toggle`,
`--list-voices`, `--print-only` (shows the cleaned text without speaking), and
`--voice/--speed/--volume/--engine` to override the saved settings for one call. Exit codes:
0 = spoken or stopped, 2 = no text, 1 = failure. Only one command-line utterance plays at a time.

## Uninstall

```powershell
powershell -NoProfile -File C:\Base\Claude\speak-clipboard\uninstall.ps1
```

This quits the app and removes its Start-menu and Startup shortcuts. Add `-RemoveSettings` to also
delete `%LOCALAPPDATA%\speak-clipboard` (settings, log and icon). The code folder is left in place.

## How it works

| File | Role |
| --- | --- |
| `speak_core.py` | Markdown cleanup, settings, voice names and colours, and the `Speaker`. Kokoro synthesizes sentence by sentence on one thread while the previous sentence plays on another; stop takes effect within 0.1 s. Windows SAPI is the fallback. |
| `voice_app.pyw` | The window (customtkinter) and the global hotkey (`RegisterHotKey` on its own message loop). It keeps the Kokoro model loaded, so sound starts about a second after the key. |
| `speak.py`, `speak.ps1` | Command line. A cold start takes about 3.5 s to the first sound (model load). One utterance at a time, through `%TEMP%\speak-clipboard.pid`. |
| `find_python.ps1` | Picks the Python for `install.ps1` and `speak.ps1`: `-Python`, then `SPEAK_CLIPBOARD_PYTHON`, then the one recorded in `runtime.json`, then Speech Studio's active release. |
| `install.ps1`, `uninstall.ps1` | Shortcuts only, per user. The app makes them itself (`voice_app.pyw --install-shortcuts`), so they carry its AppUserModelID `SpeakClipboard.App`; with that, the taskbar shows "Speak Clipboard" and its icon instead of Python's. |
| `make_icon.py`, `assets/` | Draws the icon (a graphite clipboard with level bars in Aurora's gold): each size from 16 to 256 px separately, the small ones with bars on whole pixels. Run it again after changing the design. |
| `tests/test_core.py` | Unit tests: `python -I -m unittest discover -s tests` (Speech Studio's Python). |

Settings live in `%LOCALAPPDATA%\speak-clipboard\config.json`, and the app and command line share
them. Errors go to `app.log` in the same folder. Voice names and colours for Speech Studio's nine
favourite voices (Aurora = `af_heart`, Sterling = `bm_daniel`, ...) come from Speech Studio. The
other Kokoro English voices are named from their id.

Design: a light, quiet window with one graphite display that shows the voice's name in Bahnschrift
and a level strip drawn from the real audio levels, in the voice's Speech Studio colour (two mixed
voices blend their colours). The strip rests when nothing is speaking, and stays still if Windows
animations are turned off.

## The parked Claude mod

`C:\Users\310278680\.claude\dev-mods\bfa2e634-efc2-4fcc-b934-db702c23de78\speak-response\` holds
the per-response speaker-button mod (`claude plugin validate` passes). It would work only if IT
force-enabled it in managed settings. Its `scripts\speak.ps1` is an earlier, PowerShell-only
version of the speaker. This folder supersedes it.
