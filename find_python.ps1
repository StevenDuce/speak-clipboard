# Finds the Python that runs Speak Clipboard. Dot-sourced by install.ps1 and speak.ps1.
# Order: an explicit path (install.ps1 -Python), $env:SPEAK_CLIPBOARD_PYTHON, the Python that
# install.ps1 -Python recorded in %LOCALAPPDATA%\speak-clipboard\runtime.json, then the installed
# Speech Studio's active release. Speech Studio is not recorded, so its updates are picked up.

$SpeakRuntimeFile = Join-Path $env:LOCALAPPDATA 'speak-clipboard\runtime.json'

function Get-StudioPython {
    $studio = Join-Path $env:USERPROFILE 'SpeechStudioApp'
    $activeFile = Join-Path $studio 'active.json'
    if (-not (Test-Path $activeFile)) { return $null }
    $active = Get-Content $activeFile -Raw | ConvertFrom-Json
    Join-Path $studio "releases\$($active.current.directory)\Scripts\python.exe"
}

function Get-RecordedPython {
    if (-not (Test-Path $SpeakRuntimeFile)) { return $null }
    try { (Get-Content $SpeakRuntimeFile -Raw | ConvertFrom-Json).python } catch { $null }
}

function Save-SpeakPython([string]$Path) {
    $dir = Split-Path $SpeakRuntimeFile
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $json = @{ python = $Path } | ConvertTo-Json
    [IO.File]::WriteAllText($SpeakRuntimeFile, $json, (New-Object Text.UTF8Encoding $false))
}

function Resolve-SpeakPython([string]$Explicit) {
    if ($Explicit) {
        if (-not (Test-Path $Explicit -PathType Leaf)) { throw "Python not found: $Explicit" }
        return (Resolve-Path $Explicit).Path
    }
    foreach ($candidate in @($env:SPEAK_CLIPBOARD_PYTHON, (Get-RecordedPython), (Get-StudioPython))) {
        if ($candidate -and (Test-Path $candidate -PathType Leaf)) { return $candidate }
    }
    throw ("No Python found for Speak Clipboard. Install Speech Studio, or run " +
           "install.ps1 -Python <python.exe that has kokoro_onnx> (see README).")
}
