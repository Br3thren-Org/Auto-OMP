#Requires -Version 7.4
# Run a team of omp agents on one repo, on Windows: 'auto-team.ps1 help' lists the commands (autoteam\help.txt). The program is
# the Python package autoteam\ beside this file; this only starts it. Quote a file: '@goal.md'.
$PSNativeCommandArgumentPassing = 'Standard'; $PSNativeCommandUseErrorActionPreference = $false
# Windows has a python.exe that only opens the Store. Last the folder of Python's own installer, which is not on PATH over ssh.
foreach ($python in (Get-Command python, py, "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -CommandType Application -All -ErrorAction Ignore).Source) {
  if ($python -like '*\WindowsApps\*' -or (& $python --version 2>$null) -notmatch '^Python 3\.') { continue }
  # What it says is UTF-8. PowerShell reads it in the window's own code page, an old one, if the caller sends it on (| Select-String, $x = ...).
  $encoding = [Console]::OutputEncoding
  try {
    try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch {}  # there may be no window
    & $python -X utf8 (Join-Path $PSScriptRoot 'autoteam') @args
  } finally { try { [Console]::OutputEncoding = $encoding } catch {} }
  exit $LASTEXITCODE
}
[Console]::Error.WriteLine('auto-team: Python 3 not found. Install it, then open a new window: winget install Python.Python.3.12')
exit 1
