<#
.SYNOPSIS
  Uninstall Speak Clipboard for this user: quit the app and remove its shortcuts.
  The code folder stays where it is. Settings stay unless -RemoveSettings is given.

.EXAMPLE
  powershell -NoProfile -File uninstall.ps1
  powershell -NoProfile -File uninstall.ps1 -RemoveSettings   # also delete %LOCALAPPDATA%\speak-clipboard
#>
param([switch]$RemoveSettings)
$ErrorActionPreference = 'Stop'

# 1. Quit the running app and any command-line voice (only this tool's processes).
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' or Name='python.exe'" |
    Where-Object { ($_.CommandLine -match 'voice_app\.pyw') -or
                   (($_.CommandLine -match 'speak-clipboard') -and ($_.CommandLine -match 'speak\.py')) } |
    ForEach-Object {
        # The venv launcher and its interpreter both match; each is stopped on its own.
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        "Stopped process $($_.ProcessId)"
    }

# 2. Shortcuts.
$programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
foreach ($link in @((Join-Path $programs 'Speak Clipboard.lnk'), (Join-Path $programs 'Startup\Speak Clipboard.lnk'))) {
    if (Test-Path $link) { Remove-Item $link; "Removed $link" }
}

# 3. Settings, log and icon (only when asked).
$data = Join-Path $env:LOCALAPPDATA 'speak-clipboard'
if ($RemoveSettings -and (Test-Path $data)) { Remove-Item $data -Recurse; "Removed $data" }
elseif (Test-Path $data) { "Settings kept in $data" }
'Uninstalled. The code folder was not touched.'
