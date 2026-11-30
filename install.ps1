<#
.SYNOPSIS
  Install Speak Clipboard for this user: a Start-menu shortcut, optionally start with Windows.
  No admin rights. Uses the Python of the installed Speech Studio (it has Kokoro and the voices).

.EXAMPLE
  powershell -NoProfile -File install.ps1              # Start-menu shortcut, then start the app
  powershell -NoProfile -File install.ps1 -Startup     # also start it when Windows starts
  powershell -NoProfile -File install.ps1 -NoStart     # install only
#>
param([switch]$Startup, [switch]$NoStart)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot

# 1. Speech Studio's Python (its active release), which has kokoro_onnx, sounddevice, customtkinter.
$studio = Join-Path $env:USERPROFILE 'SpeechStudioApp'
$activeFile = Join-Path $studio 'active.json'
if (-not (Test-Path $activeFile)) { throw "Speech Studio not found ($activeFile). Install it first." }
$active = Get-Content $activeFile -Raw | ConvertFrom-Json
$scripts = Join-Path $studio "releases\$($active.current.directory)\Scripts"
$python = Join-Path $scripts 'python.exe'
$pythonw = Join-Path $scripts 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "Speech Studio's pythonw.exe not found: $pythonw" }

# 2. Check that everything the app needs imports.
& $python -I -c "import kokoro_onnx, sounddevice, numpy, customtkinter, win32com.client, win32clipboard" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Speech Studio's Python lacks a package the app needs (kokoro_onnx, sounddevice, customtkinter or pywin32)." }
$model = Join-Path $studio 'resources\voices\kokoro-v1.0\kokoro-v1.0.onnx'
if (-not (Test-Path $model)) { Write-Warning "Kokoro model not found ($model): the app will use the Windows voices." }

# 3. Shortcuts (made by the app itself, so they carry its taskbar identity and icon).
$app = '"' + (Join-Path $here 'voice_app.pyw') + '"'
$shortcutArgs = @((Join-Path $here 'voice_app.pyw'), '--install-shortcuts')
if ($Startup) { $shortcutArgs += '--startup' }
& $python -I @shortcutArgs
if ($LASTEXITCODE -ne 0) { throw 'The shortcuts were not made (see the error above).' }

# 4. Start it.
if (-not $NoStart) {
    Start-Process -FilePath $pythonw -ArgumentList $app -WorkingDirectory $here
    'Started. Copy any text, then press Ctrl+Alt+C to hear it.'
}
