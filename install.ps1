<#
.SYNOPSIS
  Install Speak Clipboard for this user: a Start-menu shortcut, optionally start with Windows.
  No admin rights. Uses the Python of the installed Speech Studio (it has Kokoro and the voices),
  or, with -Python, any Python that has the same packages.

.EXAMPLE
  powershell -NoProfile -File install.ps1              # Start-menu shortcut, then start the app
  powershell -NoProfile -File install.ps1 -Startup     # also start it when Windows starts
  powershell -NoProfile -File install.ps1 -NoStart     # install only
  powershell -NoProfile -File install.ps1 -Python C:\venv\Scripts\python.exe -KokoroDir C:\voices\kokoro-v1.0
                                                       # without the installed Speech Studio
#>
param([switch]$Startup, [switch]$NoStart, [string]$Python, [string]$KokoroDir)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
. (Join-Path $here 'find_python.ps1')

# 1. The Python: -Python (recorded for speak.ps1 and later installs), else the one found before
#    (see find_python.ps1), else Speech Studio's active release.
$exe = Resolve-SpeakPython $Python
if ($Python) { Save-SpeakPython $exe }
$pythonw = Join-Path (Split-Path $exe) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to $exe" }
"Python: $exe"

# 2. Check that everything the app needs imports.
& $exe -I -c "import kokoro_onnx, sounddevice, numpy, customtkinter, win32com.client, win32clipboard" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "$exe lacks a package the app needs (kokoro_onnx, sounddevice, customtkinter or pywin32)." }

# 3. The Kokoro model: -KokoroDir is saved in the app's settings; otherwise the settings (or
#    Speech Studio's resources\voices\kokoro-v1.0) decide.
if ($KokoroDir) {
    $files = @((Join-Path $KokoroDir 'kokoro-v1.0.onnx'), (Join-Path $KokoroDir 'voices-v1.0.bin'))
    foreach ($f in $files) { if (-not (Test-Path $f -PathType Leaf)) { throw "Kokoro file not found: $f" } }
    & $exe -I -c "import sys; sys.path.insert(0, sys.argv[1]); import speak_core as c; cfg = c.load_config(); cfg['kokoro_model'], cfg['kokoro_voices'] = sys.argv[2], sys.argv[3]; c.save_config(cfg)" $here $files[0] $files[1]
    if ($LASTEXITCODE -ne 0) { throw 'The Kokoro location was not saved (see the error above).' }
}
$model = & $exe -I -c "import sys; sys.path.insert(0, sys.argv[1]); import speak_core as c; print(c.kokoro_files(c.load_config())[0])" $here
if (-not (Test-Path $model)) { Write-Warning "Kokoro model not found ($model): the app will use the Windows voices. Pass -KokoroDir." }

# 4. Shortcuts (made by the app itself, so they carry its taskbar identity and icon).
$app = '"' + (Join-Path $here 'voice_app.pyw') + '"'
$shortcutArgs = @((Join-Path $here 'voice_app.pyw'), '--install-shortcuts')
if ($Startup) { $shortcutArgs += '--startup' }
& $exe -I @shortcutArgs
if ($LASTEXITCODE -ne 0) { throw 'The shortcuts were not made (see the error above).' }

# 5. Start it (a copy that is already running is brought forward instead).
if (-not $NoStart) {
    Start-Process -FilePath $pythonw -ArgumentList $app -WorkingDirectory $here
    'Started. Copy any text, then press Ctrl+Alt+C to hear it.'
}
