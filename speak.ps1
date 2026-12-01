<#
.SYNOPSIS
  Speak text aloud with the Speak Clipboard voice, from PowerShell or any agent.
  Passes all arguments to speak.py, run with the Python install.ps1 used (Speech Studio's,
  unless -Python was given; see find_python.ps1). See speak.py --help.

.EXAMPLE
  powershell -NoProfile -File speak.ps1 --text "Analysis finished"
  powershell -NoProfile -File speak.ps1 --file report.md
  Get-Content notes.md -Raw -Encoding UTF8 | .\speak.ps1
  powershell -NoProfile -File speak.ps1 --stop

.NOTES
  Piped text is handed to Python through a temporary UTF-8 file, because Windows
  PowerShell 5.1 pipes to programs in the console code page and loses accents.
  From another program, prefer --file or --text over piping into powershell.exe.
#>
. (Join-Path $PSScriptRoot 'find_python.ps1')
$python = Resolve-SpeakPython
$speak = Join-Path $PSScriptRoot 'speak.py'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false   # speak.py prints UTF-8

# Read piped text only when no other source or action is named: a caller that leaves its stdin
# pipe open (as many agents do) would otherwise wait here forever, even with --text.
$named = @($args | Where-Object { "$_" -match '^--(text|file|clipboard|stop|toggle|list-voices|help)(=|$)|^-h$' })
$piped = if (-not $named -and $MyInvocation.ExpectingInput) { (@($input) | Out-String) } else { $null }
if ($piped -and $piped.Trim()) {
    $tmp = [IO.Path]::Combine([IO.Path]::GetTempPath(), "speak-clipboard-$PID.txt")
    [IO.File]::WriteAllText($tmp, $piped, (New-Object Text.UTF8Encoding $false))
    try { & $python -I $speak --file $tmp @args } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
} else {
    & $python -I $speak @args
}
exit $LASTEXITCODE
