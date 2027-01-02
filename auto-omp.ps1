#Requires -Version 7.4
# Run omp in goal mode, unattended, on Windows: the counterpart of auto-omp.sh. Task Scheduler starts the run when you
# log in, and psmux holds its screen, so it survives crashes, closed windows and reboots.
#
#   .\auto-omp.ps1 start   <project-dir> <goal-text | '@goal-file'>   # new goal
#   .\auto-omp.ps1 attach  <project-dir>    # watch / steer it (detach: Ctrl-b d)
#   .\auto-omp.ps1 status  <project-dir>    # does it run + recent log
#   .\auto-omp.ps1 stop    <project-dir>    # stop and don't start at logon
#   .\auto-omp.ps1 resume  <project-dir>    # restart a stopped run (--continue)
#   .\auto-omp.ps1 list
#   .\auto-omp.ps1 goal-state <project-dir> [since-epoch]   # active | paused | complete | none
#                                           # (with a time: only sessions written since then count)
#
# Quote the goal file, or PowerShell refuses it before this script runs:
#   .\auto-omp.ps1 start C:\code\my-app '@goal.md'
#
# The first launch sends the goal; every later launch (crash, reboot, resume) runs `omp --continue` in the
# project so the same session carries on. omp exiting 0 with its goal complete (or with no goal) marks the run
# done: it will not start again until you `start` or `resume` it. A clean exit with the goal still active or
# paused restarts like a crash, so end a run on purpose with `stop`, not by quitting omp.
#
# The run ends when you log out and carries on when you log in again. Locking the screen or disconnecting
# Remote Desktop does not end it.
#
# omp exiting within a minute of its start is restarted with a growing delay (AUTO_OMP_RESTART_DELAY, default 30
# seconds), and after AUTO_OMP_MAX_RESTARTS times in a row (default 10; 0: no limit) the run fails.
#
# Idle watchdog: omp's goal mode can stall with the goal still active, and a restarted omp leaves its goal paused.
# A second process looks every AUTO_OMP_WATCH_SECONDS (default 60): it resumes a paused goal, and types a nudge into a
# session that has sat idle with an active goal for AUTO_OMP_IDLE_MINUTES (default 10).
#
# Failing calls: after a temporary error the pause before each nudge doubles (up to an hour). An error another try
# can't fix (refused key, billing, unknown model) that outlasts a nudge marks the run blocked: no more nudges until
# you `resume` it.
#
# Model: omp's default, or AUTO_OMP_MODEL=<provider/model>. It must be available when a session starts; if it isn't,
# the run fails instead of sitting at omp's empty prompt.
#
# Agent budget: a run counts as AUTO_OMP_AGENTS agents (default 4: main agent + 3 subagents) and won't start if
# live runs would exceed AUTO_AGENT_BUDGET (4).
# AUTO_OMP_CONFIG=<file> passes an extra omp config overlay (--config) to the run.
#
# Tool habits (both off by default): AUTO_OMP_REMIND=general or =<file> ends the goal with a short card and repeats it
# every AUTO_OMP_REMIND_EVERY tool results (default 15) while the agent works (remind.ts); AUTO_OMP_LOOKUPS=strict
# refuses cat, grep, find and the like in bash in favour of omp's own tools.
#
# Keeping the agent from acting as administrator: sudo, gsudo and runas refuse and say why (guard\windows). A guard, not a
# sandbox. AUTO_OMP_ALLOW_SUDO=1 opts out.

$ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $false
$PSNativeCommandArgumentPassing = 'Standard'
$env:PYTHONUTF8 = '1'; $env:PSMUX_NO_WARM = '1'
$Utf8 = [Text.UTF8Encoding]::new($false)
# Whoever reads this through a pipe (a team, Git's bash) takes it for UTF-8. PowerShell writes the console's code page there, which is an
# old one, until psmux changes it. Not [Console]::OutputEncoding: that would change it for the caller's window.
function Get-Writer($stream) { $writer = [IO.StreamWriter]::new($stream, $Utf8); $writer.AutoFlush = $true; $writer }
if ([Console]::IsOutputRedirected) { [Console]::SetOut((Get-Writer ([Console]::OpenStandardOutput()))) }
if ([Console]::IsErrorRedirected) { [Console]::SetError((Get-Writer ([Console]::OpenStandardError()))) }
$StateDir = $env:AUTO_OMP_LOG_DIR ? $env:AUTO_OMP_LOG_DIR : (Join-Path $HOME '.omp' 'auto-omp')
$SessionPy = Join-Path $PSScriptRoot 'omp_session.py'
$RemindExt = Join-Path $PSScriptRoot 'remind.ts'; $GeneralCard = Join-Path $PSScriptRoot 'remind-card.md'
$StrictLookups = Join-Path $PSScriptRoot 'strict-lookups.yml'
$Nudge = 'Continue the active goal: pick the next open item and keep working. Do not stop to report unless the goal is complete.'
$MaxGoal = 30000  # Windows allows 32,767 characters for a whole command line

. (Join-Path $PSScriptRoot 'agent-budget.ps1')

function Stop-WithError($message) { [Console]::Error.WriteLine("auto-omp: $message"); exit 1 }

# As PowerShell sees it: relative to the current location, which is not the process's working directory.
function Get-FullPath($path) {
  [IO.Path]::TrimEndingDirectorySeparator($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($path))
}
# What went wrong, without PowerShell's "Exception calling ..." around it.
function Get-Reason($problem) { $problem.Exception.GetBaseException().Message.TrimEnd('.') }

# The task gets this path as an argument and runs somewhere else.
try { $StateDir = Get-FullPath $StateDir } catch { Stop-WithError "cannot use AUTO_OMP_LOG_DIR ${StateDir}: $(Get-Reason $_)" }

function Get-Project($path) {
  if (-not $path -or -not (Test-Path -LiteralPath $path -PathType Container)) { Stop-WithError "no such directory: $path" }
  Get-FullPath $path
}

function Get-RunName($project) {
  $leaf = Split-Path -Leaf ([IO.Path]::GetFullPath($project))  # that writes short names (RUNNER~1) out
  # As the folder is written on disk.
  $parent = [IO.Path]::GetDirectoryName($project)
  if ($parent -and [IO.Directory]::Exists($project)) { $leaf = [IO.DirectoryInfo]::new($parent).GetDirectories($leaf).Name ?? $leaf }
  'omp-' + ($leaf -creplace '[^A-Za-z0-9_-]', '_').TrimEnd('_')
}

# The project that start recorded for a run, or nothing.
function Get-Owner($name) {
  $file = Join-Path $StateDir "$name.dir"
  if (Test-Path -LiteralPath $file) { (Read-Text $file).TrimEnd("`r", "`n") }
}

# GetFullPath again because of the short names. Not -eq: that also takes two ways to write an accent for the same.
function Test-SameFolder($one, $other) { [string]::Equals([IO.Path]::GetFullPath($one), [IO.Path]::GetFullPath($other), 'OrdinalIgnoreCase') }

# A run belongs to one folder, but folders called the same share its name, files and task. So a command for another one of
# them ends here.
function Assert-OwnRun($name, $project) {
  $owner = Get-Owner $name
  if (-not $owner -or (Test-SameFolder $owner $project)) { return }
  Stop-WithError @"
the run '$name' belongs to another project: $owner
A run is named after its project's folder, and only A-Z, a-z, 0-9, - and _ count in that name, upper and lower case alike.
Give this project's folder another name, or use that path, if it is the same folder.
Or, if you no longer want the other run, remove it with these commands:
  $(Get-Hint stop $owner)
  schtasks /delete /tn '$(Get-TaskName $name)' /f
  Get-ChildItem -LiteralPath $(Get-Literal $StateDir) -Filter '$name.*' | Remove-Item
"@
}

# The run that start recorded for a project, as its name and the project's full path. The folder itself may be gone: such a
# run can still be stopped.
function Get-RecordedRun($path) {
  if (-not $path) { Stop-WithError 'no such directory: ' }
  $there = Test-Path -LiteralPath $path -PathType Container
  try { $project = Get-FullPath $path } catch { $project = [IO.Path]::GetFullPath($path) }  # on a drive that is not there
  $name = Get-RunName $project; $owner = Get-Owner $name
  if (-not $there -and -not ($owner -and (Test-SameFolder $owner $project))) { Stop-WithError "no such directory: $path" }
  if (-not $owner) { Stop-WithError "no run recorded for ${path}: use start" }
  Assert-OwnRun $name $project
  $name, $project
}

function Get-Literal($text) { "'$($text -replace "'", "''")'" }

# A command to copy, for this script and this project.
function Get-Hint($command, $project) { "& $(Get-Literal $PSCommandPath) $command $(Get-Literal $project)" }

function Read-Settings($file) {
  $settings = @{}
  foreach ($line in (Read-Text $file) -split '\r?\n') { $key, $value = $line -split '=', 2; $settings[$key] = $value }
  $settings
}

# The loop and the commands use these files at the same time, so both sides let the other one in. Not a temporary file and
# a move, as on Linux: Windows refuses to replace a file that somebody is reading.
function Open-Shared($file, $mode, $access) { [IO.FileStream]::new($file, $mode, $access, 'ReadWrite, Delete') }

function Read-Text($file) {
  $reader = [IO.StreamReader]::new((Open-Shared $file Open Read), $Utf8)
  try { $reader.ReadToEnd() } finally { $reader.Dispose() }
}

function Write-Text($file, $text) {
  $stream = Open-Shared $file OpenOrCreate Write
  try { $stream.Write($Utf8.GetBytes($text)); $stream.SetLength($stream.Position) } finally { $stream.Dispose() }
}

# Each line goes to the end in one step, also while another process appends to or reads the file.
function Add-Line($file, $text) {
  $stream = [IO.FileSystemAclExtensions]::Create([IO.FileInfo]::new($file), 'Append', 'AppendData', 'ReadWrite', 1, 'None', $null)
  try { $stream.Write($Utf8.GetBytes("$text`n")) } finally { $stream.Dispose() }
}

function Add-Log($name, $text) {
  $now = [DateTimeOffset]::Now.ToString('yyyy-MM-ddTHH:mm:sszzz', [cultureinfo]::InvariantCulture)
  Add-Line (Join-Path $StateDir "$name.log") "[$now] $text"
}

# One line in the run's event file (JSON, no prompts or output).
function Add-Event($name, $event, $fields) {
  $record = [ordered]@{ t = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(); event = $event }
  foreach ($key in $fields.Keys) { $record[$key] = "$($fields[$key])" }
  Add-Line (Join-Path $StateDir "$name.events.jsonl") (ConvertTo-Json $record -Compress)
}

$NoModel = "isn't available (see 'omp models')"

# What to do about the reason a run ended for. <resume> is how to say that it can be resumed. One with a router asks for the
# model again then.
function Get-Cure($name, $reason, $resume) {
  if ($reason.EndsWith($NoModel) -and -not (Select-String -LiteralPath (Join-Path $StateDir "$name.env") -Pattern "^ROUTER='" -Quiet -ErrorAction Ignore)) {
    return 'Set AUTO_OMP_MODEL to one that it lists, then start the run again (resume keeps the old model)'
  }
  "Fix it, then$resume"
}

function Set-RunFailed($name, $reason) {
  Write-Text (Join-Path $StateDir "$name.failed") "$reason`n"
  Add-Event $name 'failed' @{ reason = $reason }
  $text = "FAILED: $reason. $(Get-Cure $name $reason ' resume this run')."
  Add-Log $name $text
  Write-Host $text
}

# What a program prints, or $null if it fails or takes longer than <seconds>; $script:Trouble then says why.
function Invoke-Captured($file, [string[]]$arguments, $seconds) {
  $script:Trouble = ''
  $info = [Diagnostics.ProcessStartInfo]::new($file)
  foreach ($a in $arguments) { $info.ArgumentList.Add($a) }
  $info.RedirectStandardInput = $info.RedirectStandardOutput = $info.RedirectStandardError = $info.CreateNoWindow = $true
  $info.StandardOutputEncoding = $info.StandardErrorEncoding = $Utf8
  try { $process = [Diagnostics.Process]::Start($info) } catch { $script:Trouble = Get-Reason $_; return $null }
  $process.StandardInput.Close()
  $text = $process.StandardOutput.ReadToEndAsync(); $errors = $process.StandardError.ReadToEndAsync()
  if (-not $text.Wait($seconds * 1000) -or -not $process.WaitForExit(5000)) {
    $process.Kill($true); $script:Trouble = "no answer within $seconds seconds"; return $null
  }
  if ($process.ExitCode -eq 0) { return $text.Result }
  $last = $errors.Wait(1000) ? ($errors.Result.Trim() -split '\r?\n')[-1] : ''
  $script:Trouble = $last ? $last : "exit code $($process.ExitCode)"
  $null
}

function Find-Program($name) {
  (Get-Command $name -CommandType Application, ExternalScript -ErrorAction Ignore | Select-Object -First 1).Source
}

# Over ssh the folder that winget puts it in is not on PATH.
$Psmux = Find-Program 'psmux'
if (-not $Psmux) {
  $Psmux = "$env:LOCALAPPDATA\Microsoft\WinGet\Links\psmux.exe"
  if (-not (Test-Path -LiteralPath $Psmux)) { $Psmux = $null }
}
$InstallPsmux = 'winget install marlocarlo.psmux'

# Before a command's first change: without psmux it could not see or end a run.
function Assert-Mux { if (-not $Psmux) { Stop-WithError "psmux not found. Install it, then open a new window: $InstallPsmux" } }

# Windows has a python.exe that only opens the Store, so ask each for its version. Last the folder that Python's installer
# uses for one user: over ssh it is not on PATH.
function Get-Python {
  $installed = "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe"
  foreach ($name in 'python', 'py', $installed) {
    foreach ($found in Get-Command $name -CommandType Application -All -ErrorAction Ignore) {
      if ((Invoke-Captured $found.Source @('--version') 20) -match '^Python 3\.') { return $found.Source }
    }
  }
}
$InstallPython = 'winget install Python.Python.3.12'

# Stops with the install commands of what is missing. Returns omp's path. <recorded> is the omp of a run that exists.
function Get-Programs($recorded) {
  $missing = [ordered]@{}
  # Not a pwsh.cmd, which conhost doesn't start. Only a PowerShell from the Store can miss itself here: any other finds itself in its own folder, which
  # it puts first on its PATH, whatever the account's has. Then Start-Run's message is all there is.
  if (-not (Find-Program 'pwsh.exe')) { $missing['PowerShell 7 (pwsh)'] = 'winget install Microsoft.PowerShell' }
  if (-not $Psmux) { $missing['psmux'] = $InstallPsmux }
  if (-not (Find-Program 'git')) { $missing['Git'] = 'winget install Git.Git' }
  if (-not (Get-Python)) { $missing['Python 3'] = $InstallPython }
  if ($recorded -and -not (Test-Path -LiteralPath $recorded -PathType Leaf)) {
    Stop-WithError "the omp this run was started with is gone: $recorded. Install it there again, or begin anew with start"
  }
  $omp = $recorded ? $recorded : (Find-Program ($env:AUTO_OMP_BIN ? $env:AUTO_OMP_BIN : 'omp'))
  if (-not $omp) {
    if ($env:AUTO_OMP_BIN) { Stop-WithError "AUTO_OMP_BIN: no such program: $env:AUTO_OMP_BIN" }
    $missing['omp'] = 'irm https://omp.sh/install.ps1 | iex   (in PowerShell 7)'
  }
  if ($missing.Count) {
    $lines = foreach ($name in $missing.Keys) { "  ${name}: $($missing[$name])" }
    Stop-WithError "not found on PATH. Install what is missing, then open a new window:`n$($lines -join "`n")"
  }
  if ([IO.Path]::GetExtension($omp) -ne '.exe') {
    Stop-WithError "$omp is a script, and a goal would not arrive whole through it. Remove this omp with the tool that installed it (for example: npm uninstall -g @oh-my-pi/pi-coding-agent), install omp.exe (irm https://omp.sh/install.ps1 | iex) and open a new window. Or set AUTO_OMP_BIN to an omp.exe"
  }
  $omp
}

# A number from the environment, or its default.
function Get-Number($variable, $default, $pattern = '[0-9]{1,9}', $what = 'a whole number') {
  $value = [Environment]::GetEnvironmentVariable($variable)
  if (-not $value) { return $default }
  if ($value -notmatch "^$pattern\z") { Stop-WithError "$variable must be $what, not '$value'" }
  $value
}

# <text> is the goal as omp gets it, with the card. On the command line each quote in it takes a backslash more, and
# backslashes before a quote or at the end are doubled.
function Assert-GoalFits($text, $card) {
  $length = $text.Length
  if ($text -match '[\s"]') { $length = ($text -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1').Length + 2 }
  if ($length -gt $MaxGoal) {
    Stop-WithError "the goal is too long for Windows: $length characters with quoting$($card ? ' and the reminder card' : ''), and $MaxGoal fit. Put the details in a file in the project and name that file in the goal"
  }
}

# --- psmux and Task Scheduler ---

# One psmux server per run, so stopping one can't take others down. psmux stores a session as <label>__<session>, and ends
# every one that begins with <label>__. So there is no __ in a label: 'app' would take 'app (2)' with it, whose run is
# omp-app__2. The + stands for a _ before another _, and can't be in a run's name.
function Invoke-Mux($name) { & $Psmux -L "auto-$((Get-SessionName $name) -replace '_(?=_)', '+')" @args }

# psmux tells 'App' from 'app', the run's files and its task don't.
function Get-SessionName($name) { $name.ToLowerInvariant() }

function Test-Live($name) { Invoke-Mux $name has-session -t (Get-SessionName $name) *> $null; $LASTEXITCODE -eq 0 }

function Stop-Session($name) {
  if (-not (Test-Live $name)) { return }
  Invoke-Mux $name kill-server *> $null
  if (Test-Live $name) { Stop-WithError "psmux could not end '$name'. End it in Task Manager (psmux.exe)" }
}

function Exit-Run {
  if ($RunLock) { $RunLock.Dispose() }
  if ($NoStateDir) { try { [IO.Directory]::Delete($StateDir) } catch {} }  # only an empty one goes: nothing was started
}

# start, resume and stop of one run go one after the other, as systemctl has it on Linux: also beside one whose caller was killed.
# The file lasts as long as this process, however that ends. What this process starts doesn't have it.
function Enter-Run($name) {
  $file = Join-Path $StateDir "$name.lock"; $clock = [Diagnostics.Stopwatch]::StartNew()
  $script:NoStateDir = -not (Test-Path -LiteralPath $StateDir)
  while ($true) {
    try { $null = [IO.Directory]::CreateDirectory($StateDir); $script:RunLock = [IO.FileStream]::new($file, 'OpenOrCreate', 'Write', 'Read', 1, [IO.FileOptions]::DeleteOnClose); break }
    catch {
      $problem = $_.Exception.GetBaseException()
      $held = $problem.HResult -eq -2147024864  # a sharing violation
      # While Windows is deleting the file access is denied too, and a start that was refused takes the folder away that it has made.
      $passing = $problem -is [UnauthorizedAccessException] -or $problem -is [IO.DirectoryNotFoundException]
      if (-not $held -and (-not $passing -or $clock.Elapsed.TotalSeconds -gt 2)) { Stop-WithError "cannot write to ${StateDir}: $(Get-Reason $_)" }
    }
    if ($clock.Elapsed.TotalSeconds -gt 60) {
      $who = try { Read-Text $file } catch { '' }
      Stop-WithError "another start, resume or stop has been at work on '$name' for 60 seconds. Try again when it has finished, or, if it hangs, end it: Stop-Process -Id $who"
    }
    Start-Sleep -Milliseconds 100
  }
  $script:RunLock.SetLength(0)  # after a power cut an older one can still be there, with a longer number
  $script:RunLock.Write($Utf8.GetBytes("$PID")); $script:RunLock.Flush()
}

# What Task Scheduler has started for a run and is still opening its session (after a logon, or a start that was killed) comes first:
# beside it a task has no second instance, and schtasks /run says nothing of that. Not schtasks /end: it ends the task's own program alone.
function Wait-Launch($name) {
  $clock = [Diagnostics.Stopwatch]::StartNew()
  $calls = (Get-Quoted $StateDir), (Get-CmdQuoted $StateDir) | ForEach-Object { "__launch $name $_" }
  while ($launch = Get-CimInstance Win32_Process -Filter "Name='conhost.exe' or Name='cmd.exe'" -ErrorAction Ignore | Where-Object { $line = "$($_.CommandLine)"; $calls.Where({ $line.Contains($_) }) }) {
    if ($clock.Elapsed.TotalSeconds -gt 30) { Stop-WithError "Task Scheduler has been launching '$name' for 30 seconds. If that hangs, end it: taskkill /t /f /pid $(@($launch)[0].ProcessId)" }
    Start-Sleep -Milliseconds 200
  }
}

function Get-TaskName($name) { "\Auto-OMP\$name" }

# A path as an argument of a command line: a backslash at its end (D:\) would swallow the quote.
function Get-Quoted($path) { '"' + ($path -replace '\\$', '\\') + '"' }

# In quotes cmd leaves all of a path alone but %NAME%, so each % stands outside of them. The backslashes before it are doubled
# then, because they come before a quote.
function Get-CmdQuoted($path) { (Get-Quoted $path) -replace '(\\*)%', '$1$1"^%"' }

# pwsh without a path: it is looked for at every logon, as an update of PowerShell can remove the path it has today. conhost gives it a
# console that has no window; -WindowStyle Hidden alone shows one for a moment. Its --headless is undocumented: it was tried on Windows 11
# (build 26200), and nobody has tried it on Windows 10, so an older Windows than 11 (build 22000) keeps cmd and the moment's window, which
# every task of an older version has. So does a path with a %NAME% in it: conhost puts that variable's value there, and there is no way to
# write one that it leaves alone.
function Get-TaskXml($name) {
  $e = { param($t) [Security.SecurityElement]::Escape($t) }
  $me = & $e ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
  $line = { param($quote) "pwsh -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $(& $quote $PSCommandPath) __launch $name $(& $quote $StateDir)" }
  $program, $arguments = [Environment]::OSVersion.Version.Build -lt 22000 -or "$PSCommandPath $StateDir" -match '%.+%' ? ('cmd.exe', "/d /s /c `"$(& $line Get-CmdQuoted)`"") : ('conhost.exe', "--headless $(& $line Get-Quoted)")
  $command = & $e (Join-Path ([Environment]::SystemDirectory) $program); $arguments = & $e $arguments
  @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Auto-OMP goal runner ($name)</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>$me</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>$me</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>$command</Command><Arguments>$arguments</Arguments></Exec></Actions>
</Task>
"@
}

# Is the run's task enabled, and which auto-omp.ps1 does it start? $null if there is no such task, or it can't be read. The
# XML is all that is read: schtasks' own texts are translated.
function Get-Task($name) {
  $encoding = [Console]::OutputEncoding
  try {
    [Console]::OutputEncoding = $Utf8  # schtasks writes a ? for each letter that the window's own code page lacks
    $xml = (& schtasks /query /tn (Get-TaskName $name) /xml 2> $null) -join "`n"
  } finally { [Console]::OutputEncoding = $encoding }
  if ($LASTEXITCODE -ne 0) { return $null }
  $task = ([xml]$xml.Trim()).Task
  [pscustomobject]@{
    Enabled = $task.Settings.Enabled -ne 'false'  # left out: enabled
    Script  = ($task.Actions.Exec.Arguments -replace '(\\*)\1"\^%"', '$1%') -match '-File "(.+)" __launch ' ? $Matches[1] : ''
  }
}

# What keeps an enabled task from starting its run, and the cure; nothing if all is well.
function Get-TaskTrouble($task, $project) {
  if ($task.Enabled -and -not (Test-Path -LiteralPath $task.Script)) {
    "Auto-OMP is no longer at $($task.Script), so this run does not start at logon. To repair it: $(Get-Hint resume $project)"
  }
}

# Register the task, run it, and see that the run comes up.
function Start-Run($name) {
  $task = Get-TaskName $name; $s = Join-Path $StateDir $name
  $file = Join-Path ([IO.Path]::GetTempPath()) "auto-omp-$PID.xml"
  [IO.File]::WriteAllText($file, (Get-TaskXml $name), [Text.Encoding]::Unicode)
  & schtasks /create /tn $task /xml $file /f > $null
  $code = $LASTEXITCODE
  Remove-Item -LiteralPath $file
  if ($code -ne 0) { Stop-WithError "Task Scheduler did not accept the task $task (see the message above)" }
  & schtasks /run /tn $task > $null
  if ($LASTEXITCODE -ne 0) { Stop-WithError "Task Scheduler could not run the task $task (see the message above)" }
  $clock = [Diagnostics.Stopwatch]::StartNew()
  while (-not ((Test-Live $name) -or (Test-Path -LiteralPath "$s.done") -or (Test-Path -LiteralPath "$s.failed"))) {
    if ($clock.Elapsed.TotalSeconds -gt 20) {
      Stop-WithError "the run is set up but did not start: Windows starts it only while $env:USERNAME is logged in at this machine (a Remote Desktop session counts, SSH does not). It starts at the next logon. If you are logged in there, most likely pwsh.exe is not on your account's PATH, as with a portable PowerShell: add its folder to that PATH, then resume this run. Or, if the task $task starts conhost.exe (Task Scheduler shows it), this Windows' conhost does not take --headless, which is undocumented"
    }
    Start-Sleep -Milliseconds 250
  }
  if (Test-Path -LiteralPath "$s.failed") { Stop-WithError "the run failed: $((Read-Text "$s.failed").Trim())" }
}

# --- inside psmux ---

# active, paused, complete or none; $null if it can't be read.
function Get-GoalState($project) {
  $python = Get-Python
  if ($python) { (Invoke-Captured $python @('-B', $SessionPy, 'goal-state', $project) 60)?.Trim() }
}

# Is <model> one omp can use? $false only when omp lists its models and this isn't among them.
function Test-ModelAvailable($binary, $model, $extra) {
  $find = $model -creplace ':(off|minimal|low|medium|high|xhigh|max|persistent|auto)$', ''
  $list = Invoke-Captured $binary (@('models', 'find', $find, '--json') + $extra) 60
  try { $known = ConvertFrom-Json $list -AsHashtable } catch { return $true }
  if ($null -eq $known.models) { return $true }
  $selectors = @($known.models | ForEach-Object { $_.selector })
  $model -in $selectors -or ($model -replace ':[a-z]+$', '') -in $selectors
}

# Git's bash, by its full path: a bare bash can be WSL's. Looked for above the git on PATH, or, if that only calls the real one
# as Scoop's does, above that.
function Get-Bash {
  $git = Find-Program 'git'
  foreach ($top in { $git }, { (Invoke-Captured $git @('--exec-path') 20)?.Trim() }) {
    $top = & $top
    while ($top -and ($top = Split-Path $top)) { if (Test-Path -LiteralPath "$top\bin\bash.exe") { return "$top\bin\bash.exe" } }
  }
}

# The model for the session about to start, as auto-omp.sh chooses it: the model, the tier, why, and Failed if the model isn't
# available and nothing may replace it. <run>.route records them, with what was asked for before any fallback. A continued
# session keeps its model unless one was set by hand.
function Select-Model($name, $set, $how, $extra) {
  $s = Join-Path $StateDir $name
  $model = $set.FIXED_MODEL; $fallback = ''
  $tier, $reason = $model ? ('override', 'AUTO_OMP_MODEL') : ('default', "omp's default")
  if ($set.ROUTER) {
    $bash = Get-Bash
    # With a blank before it: only such an argument gets quotes, and Git's bash takes the quotes in any other for its own.
    $said = $bash ? (Invoke-Captured $bash @('-c', " $($set.ROUTER)") 60) : $null
    if ($null -ne $said) { $model, $tier, $reason, $fallback = ($said -split '\r?\n')[0] -split "`t", 4 }
    else {
      $reason = "the router failed, so omp's default"
      Add-Log $name "the model router failed; using omp's default model ($($bash ? $Trouble : "Git's bash not found"))"
    }
  }
  $wanted = $model
  if ((Test-Path -LiteralPath "$s.rerouted") -and (Read-Text "$s.rerouted").TrimEnd("`r", "`n") -ceq "$wanted") { [IO.File]::Delete("$s.rerouted") }  # the reroute arrived
  if ($how -eq 'continue' -and $tier -ne 'override' -and (Test-Path -LiteralPath "$s.route")) {
    $old, $oldTier, $oldReason, $null = (Read-Text "$s.route").TrimEnd("`r", "`n") -split "`t"
    if (-not $old -or (Test-ModelAvailable $set.OMP_BIN $old $extra)) { return @{ Model = $old; Tier = $oldTier; Reason = $oldReason } }
    Add-Log $name "the session's model $old isn't available any more; choosing again"
  }
  if ($model -and -not (Test-ModelAvailable $set.OMP_BIN $model $extra)) {
    if (-not $fallback) { return @{ Failed = "config: model $model $NoModel" } }
    if (-not (Test-ModelAvailable $set.OMP_BIN $fallback $extra)) {
      return @{ Failed = "config: model $model isn't available, nor is its fallback $fallback (see 'omp models')" }
    }
    Add-Log $name "model $model isn't available; using the configured fallback $fallback"
    $reason += "; fallback: $model isn't available"; $model = $fallback
  }
  Write-Text "$s.route" "$model`t$tier`t$reason`t$wanted`n"
  @{ Model = $model; Tier = $tier; Reason = $reason }
}

# The folder of the Python that the team's commands need as `python`, if PATH has none, or only the one that opens the Store. Not a
# virtual environment's, which its project may remove.
function Get-PythonFolder {
  $python = Get-Python
  if ($python -and $python -ne (Find-Program 'python')) {
    $real = (Invoke-Captured $python @('-c', 'import sys; print(sys._base_executable)') 20)?.Trim()  # $python can be py.exe
    if ($real) { Split-Path $real }
  }
}

# Types one line into the run's session.
function Send-Line($name, $text) {
  Invoke-Mux $name send-keys -t (Get-SessionName $name) -l $text *> $null
  Start-Sleep -Milliseconds 300
  Invoke-Mux $name send-keys -t (Get-SessionName $name) Enter *> $null
}

# The watchdog, a process of its own beside the loop. omp records the goal as paused whenever it is stopped (restart,
# reboot, crash) and --continue keeps it paused, so resume it; and nudge a stalled goal, unless its calls keep failing.
function Invoke-Watch($name, $loopId) {
  $loop = Get-Process -Id $loopId -ErrorAction Ignore
  if (-not $loop) { return }
  $s = Join-Path $StateDir $name
  try {
    $null = $loop.Handle  # from here on this process is meant, also if its id is given to another one
    $set = Read-Settings "$s.env"
    $pause = [int]($set.WATCH_SECONDS ? $set.WATCH_SECONDS : 60) * 1000
    $idle = $set.IDLE_MINUTES ? $set.IDLE_MINUTES : '10'
    $project = (Read-Text "$s.dir").TrimEnd("`r", "`n")
  } catch {
    Add-Log $name "the watchdog could not start: $(Get-Reason $_). A paused or idle goal stays so until you resume this run"
    return
  }
  $python = $null; $said = $false
  while (-not $loop.WaitForExit($pause)) {
    try {
      $python ??= Get-Python
      if (-not $python) { throw "Python 3 not found. Install it: $InstallPython" }
      $since = (Test-Path -LiteralPath "$s.launched") ? (Read-Text "$s.launched").Trim() : '0'
      $verdict = Invoke-Captured $python @('-B', $SessionPy, 'check', $project, $idle, $since) 60
      if (-not $verdict) { $python = $null; throw "Python or omp_session.py failed: $($Trouble ? $Trouble : 'it said nothing')" }
      if ($loop.HasExited) { return }  # the session may be another loop's by now
      $action, $detail = $verdict.Trim() -split "`t", 2
      if ($action -ne 'blocked') { [IO.File]::Delete("$s.blocked") }
      switch ($action) {
        'paused' { Add-Log $name 'goal paused (omp was restarted); resuming it'; Send-Line $name '/goal resume' }
        'idle' { Add-Log $name 'session idle with an active goal; nudging'; Add-Event $name 'nudge' @{}; Send-Line $name $Nudge }
        'blocked' {
          if (Test-Path -LiteralPath "$s.blocked") { break }
          Write-Text "$s.blocked" "$detail`n"
          Add-Event $name 'blocked' @{ reason = $detail }
          Add-Log $name "BLOCKED, no more nudges: $detail. Fix it, then resume this run."
        }
      }
      $said = $false
    } catch {
      # Once, not at every check. The log itself can be what fails; then the next check says it.
      if (-not $said) { try { Add-Log $name "the watchdog cannot check the goal: $(Get-Reason $_). It keeps trying"; $said = $true } catch {} }
    }
  }
}

function Start-Watcher($name) {
  $arguments = "-NoProfile -ExecutionPolicy Bypass -File $(Get-Quoted $PSCommandPath) __watch $name $(Get-Quoted $StateDir) $PID"
  Start-Process (Find-Program pwsh) $arguments -WindowStyle Hidden -PassThru
}

# The supervised loop.
function Invoke-Loop($name) {
  $s = Join-Path $StateDir $name
  $set = Read-Settings "$s.env"
  $set.ROUTER = $set.ROUTER -replace "^'|'$" -replace "'\\''", "'"
  if ($set.ROUTER) {
    $folder = Get-PythonFolder
    if ($folder) { $env:PATH = "$folder;$env:PATH" }
  }
  # First on PATH: sudo, gsudo and runas that refuse and say why. A guard, not a sandbox: the real ones still work with
  # their extension (runas.exe, sudo.exe) or full path.
  if ($set.ALLOW_SUDO -ne '1') { $env:PATH = (Join-Path $PSScriptRoot 'guard' 'windows') + ';' + $env:PATH }
  $project = (Read-Text "$s.dir").TrimEnd("`r", "`n")
  Set-Location -LiteralPath $project
  $delay = [int]$set.RESTART_DELAY; $max = [int]$set.MAX_RESTARTS; $quick = 0
  [string[]]$extra = $set.OMP_CONFIG ? ('--config', $set.OMP_CONFIG) : @()
  # Before your overlay, which has the last word.
  [string[]]$habits = ($set.LOOKUPS -eq 'strict') ? ('--config', $StrictLookups) : @()
  if ($set.REMIND_EVERY) {
    $env:OMP_REMIND_CARD = "$s.card.md"; $env:OMP_REMIND_EVERY = $set.REMIND_EVERY
    $habits += '-e', $RemindExt
  }
  while ($true) {
    $how = (Test-Path -LiteralPath "$s.started") ? 'continue' : 'new'
    $chosen = Select-Model $name $set $how $extra
    if ($chosen.Failed) { Set-RunFailed $name $chosen.Failed; return }
    $model, $tier, $reason = $chosen.Model, $chosen.Tier, $chosen.Reason
    Add-Event $name 'start' ([ordered]@{ how = $how; model = $model ? $model : 'default'; tier = $tier; reason = $reason })
    # When omp was launched, in seconds: the watchdog doesn't count errors from before.
    Write-Text "$s.launched" "$([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000)`n"
    [string[]]$arguments = @()
    if ($how -eq 'continue') {
      Add-Log $name "resuming omp (--continue) on $($model ? $model : 'its default model')"
      $arguments += '--continue'
    } else {
      Add-Log $name "starting omp with goal on $($model ? $model : 'its default model') ($reason)"
      Write-Text "$s.started" ''
      $arguments += '--goal', (Read-Text "$s.goal.md").TrimEnd("`r", "`n")
    }
    $arguments += '--approval-mode', $set.APPROVAL_MODE
    if ($model) { $arguments += '--model', $model }
    $arguments += $habits + $extra
    $clock = [Diagnostics.Stopwatch]::StartNew()
    # An omp that can't be started, as while it is being updated, counts as a crash (127, as in a shell).
    try { & $set.OMP_BIN @arguments; $code = $LASTEXITCODE }
    catch {
      $code = 127
      if ($how -eq 'new') { [IO.File]::Delete("$s.started") }  # the goal was never sent
      Add-Log $name "omp could not be started: $(Get-Reason $_)"; Write-Host "omp could not be started: $(Get-Reason $_)"
    }
    $ran = [int][Math]::Floor($clock.Elapsed.TotalSeconds)
    Add-Log $name "omp exited with code $code"
    Add-Event $name 'exit' ([ordered]@{ code = $code; seconds = $ran })
    if ($code -eq 0) {
      # A clean exit with the goal still unfinished isn't the end of the run (omp has been seen disposing its
      # session mid-goal): restart it like a crash. Use `stop` to end a run on purpose.
      $goal = Get-GoalState $project
      if ($goal -in 'complete', 'none') {
        Write-Text "$s.done" ''
        Write-Host "omp exited cleanly; run marked done (won't start at logon)."
        return
      }
      Add-Log $name "goal is $($goal ? "still $goal" : 'unknown (Python or omp_session.py did not answer)') after a clean exit; restarting"
    }
    if ($code -ne 127 -and -not (Test-Path -LiteralPath "$s.started")) {
      # The session was ended on purpose for a fresh one (T fresh): nothing to wait for.
      $quick = 0; Add-Event $name 'fresh' @{}
      Write-Host 'Starting a fresh session...'; Start-Sleep -Seconds 1
      continue
    }
    $quick = $ran -lt 60 ? $quick + 1 : 0
    if ($max -gt 0 -and $quick -ge $max) {
      Set-RunFailed $name "restarts: omp exited $quick times in a row within a minute of starting (last code $code)"
      return
    }
    $wait = $delay
    for ($k = 1; $k -lt $quick -and $wait -lt 600; $k++) { $wait *= 2 }
    if ($wait -gt 600 -and $delay -le 600) { $wait = 600 }
    Add-Event $name 'restart' ([ordered]@{ code = $code; delay = $wait })
    Write-Host "omp exited with code $code; restarting in ${wait}s (Ctrl-C to abort)..."
    Start-Sleep -Seconds $wait
  }
}

# --- commands ---

# `pwsh -File` splits an argument like '- fix: it' at the colon. The process's own command line still has it whole, but is
# this call's only if pwsh was started to run this script and nothing else.
$words = @($args)
$line = [Environment]::GetCommandLineArgs()
$at = [Array]::FindIndex($line, [Predicate[string]] { param($word) $word -and [IO.Path]::GetFullPath($word) -eq $PSCommandPath })
if ($at -eq 1 -or ($at -gt 1 -and $line[$at - 1] -match '^(--?|/)f(i|il|ile)?$' -and
    -not ($line[1..($at - 1)] -match '^(--?|/)(c|co|com.*|cwa|noe.*)$'))) { $words = @($line | Select-Object -Skip ($at + 1)) }
$command = $words[0]; $rest = @($words | Select-Object -Skip 1)

$RunLock = $null; $NoStateDir = $false
try { switch ($command) {
  'start' {
    if ($rest.Count -lt 2) { Stop-WithError "usage: auto-omp.ps1 start <project-dir> <goal-text | '@goal-file'>" }
    if ($rest.Count -gt 2) { Stop-WithError 'the goal has to be one argument: put it in quotes' }
    $project = Get-Project $rest[0]; $goal = "$($rest[1])"
    $name = Get-RunName $project; $s = Join-Path $StateDir $name
    Enter-Run $name  # first of all: a team's start that follows a killed one looks for this lock
    $omp = Get-Programs
    if ($env:AUTO_OMP_MODEL -and $env:AUTO_OMP_MODEL -notmatch '^[^/]+/.+$') { Stop-WithError "AUTO_OMP_MODEL must be <provider>/<model> (see 'omp models')" }
    $config = $env:AUTO_OMP_CONFIG
    if ($config) {
      if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { Stop-WithError "AUTO_OMP_CONFIG: no such config overlay: $config" }
      $config = Get-FullPath $config
    }
    $card = $env:AUTO_OMP_REMIND; $every = ''; $cardText = ''
    if ($card) {
      if ($card -ceq 'general') { $card = $GeneralCard }
      try { $cardText = Read-Text (Get-FullPath $card) } catch {}
      if ($cardText -notmatch '\S') { Stop-WithError "AUTO_OMP_REMIND: no such card, or nothing in it: $card (it takes a file, or 'general')" }
      $every = $env:AUTO_OMP_REMIND_EVERY ? $env:AUTO_OMP_REMIND_EVERY : '15'
      if ($every -notmatch '^[1-9][0-9]*\z') { Stop-WithError 'AUTO_OMP_REMIND_EVERY must be a number of tool results, 1 or more' }
    }
    if ($env:AUTO_OMP_LOOKUPS -and $env:AUTO_OMP_LOOKUPS -cne 'strict') { Stop-WithError "AUTO_OMP_LOOKUPS must be 'strict', or unset" }
    $agents = Get-Number AUTO_OMP_AGENTS 4
    $settings = [ordered]@{
      OMP_BIN       = $omp
      APPROVAL_MODE = $env:AUTO_OMP_APPROVAL_MODE ? $env:AUTO_OMP_APPROVAL_MODE : 'yolo'
      RESTART_DELAY = Get-Number AUTO_OMP_RESTART_DELAY 30
      IDLE_MINUTES  = Get-Number AUTO_OMP_IDLE_MINUTES 10 '[0-9]{1,9}([.][0-9]{1,9})?' 'a number of minutes, such as 10 or 0.5'
      AGENTS        = $agents
      OMP_CONFIG    = $config
      ALLOW_SUDO    = $env:AUTO_OMP_ALLOW_SUDO
      MAX_RESTARTS  = Get-Number AUTO_OMP_MAX_RESTARTS 10
      WATCH_SECONDS = Get-Number AUTO_OMP_WATCH_SECONDS 60 '[1-9][0-9]{0,5}' 'a whole number of seconds, 1 or more'
      FIXED_MODEL   = $env:AUTO_OMP_MODEL
      REMIND_EVERY  = $every
      LOOKUPS       = $env:AUTO_OMP_LOOKUPS
      ROUTER        = $env:AUTO_OMP_ROUTER ? "'$($env:AUTO_OMP_ROUTER -replace "'", "'\''")'" : ''  # as a word of bash's: the team reads it too
    }
    $file = ''
    if ($goal.StartsWith('@')) {
      $file = $goal.Substring(1)
      if (-not $file -or -not (Test-Path -LiteralPath $file -PathType Leaf)) { Stop-WithError "cannot read goal file $file" }
      try { $goal = Read-Text (Get-FullPath $file) } catch { Stop-WithError "cannot read goal file ${file}: $(Get-Reason $_)" }
    }
    # Format characters, such as a zero-width space, are no text either.
    if ($goal -notmatch '[^\s\p{Cc}\p{Cf}]') { Stop-WithError ($file ? "there is no goal in $file" : 'the goal is empty: say what to build') }
    $goal = $goal.TrimEnd("`r", "`n")
    if ($card) { $goal = "$goal`n`n$cardText".TrimEnd("`r", "`n") }
    Assert-GoalFits $goal $card
    if (-not (Test-Budget $agents $name)) { Stop-WithError "not starting '$name' (stop a run, or lower AUTO_OMP_AGENTS)" }

    Wait-Launch $name
    $live = Test-Live $name; $done = Test-Path -LiteralPath "$s.done"
    # A team's agent takes the place of any team's agent of that name, as on Linux: of its own team's in any case (one that a killed
    # start has still brought up), of another's once that has stopped: Task Scheduler does not start it any more.
    $ofTeams = $env:AUTO_OMP_ROUTER -and (Test-Path -LiteralPath "$s.env") -and (Read-Settings "$s.env").ROUTER
    if (-not $ofTeams -or $live -or (-not $done -and (Get-Task $name).Enabled)) { Assert-OwnRun $name $project }
    # The window of a run that ended stays open until somebody presses Enter in it.
    if ($live -and -not $ofTeams -and -not $done -and -not (Test-Path -LiteralPath "$s.failed")) {
      Stop-WithError "already running: watch it with  $(Get-Hint attach $project)  (or stop it first)"
    }
    try {
      Stop-Session $name
      Write-Text "$s.goal.md" "$goal`n"
      Write-Text "$s.dir" "$project`n"
      Write-Text "$s.env" (($settings.Keys | ForEach-Object { "$_=$($settings[$_])`n" }) -join '')
      foreach ($x in 'started', 'done', 'failed', 'blocked', 'route', 'rerouted', 'card.md') { [IO.File]::Delete("$s.$x") }
      # The run's own copy: sessions it starts later must not depend on the file still being there.
      if ($card) { Write-Text "$s.card.md" $cardText }
    } catch { Stop-WithError "cannot write to ${StateDir}: $(Get-Reason $_)" }
    Start-Run $name
    "Started '$name' in $project (carries on at logon)"
    "  watch:  $(Get-Hint attach $project)   (detach with Ctrl-b d)"
    "  stop:   $(Get-Hint stop $project)"
    "  log:    $s.log"
  }
  'resume' {
    if (-not $rest.Count) { Stop-WithError 'usage: auto-omp.ps1 resume <project-dir>' }
    $null = Get-Project $rest[0]
    $name, $project = Get-RecordedRun $rest[0]; $s = Join-Path $StateDir $name
    Enter-Run $name
    Assert-OwnRun $name $project  # meanwhile another may have taken the name
    Wait-Launch $name
    try { $set = Read-Settings "$s.env"; if (-not $set.OMP_BIN) { throw 'nothing in it' } }
    catch { Stop-WithError "cannot read this run's settings, $s.env: $(Get-Reason $_). Begin anew with start" }
    $null = Get-Programs $set.OMP_BIN
    if (-not (Test-Budget ($set.AGENTS ? $set.AGENTS : 4) $name)) { Stop-WithError "not resuming '$name'" }
    Stop-Session $name
    foreach ($x in 'done', 'failed', 'blocked') { Remove-Item -LiteralPath "$s.$x" -ErrorAction Ignore }
    Start-Run $name
    "Resumed '$name'"
  }
  'attach' {
    if (-not $rest.Count) { Stop-WithError 'usage: auto-omp.ps1 attach <project-dir>' }
    Assert-Mux
    $name, $project = Get-RecordedRun $rest[0]
    if (-not (Test-Live $name)) { Stop-WithError "'$name' is not running. Start it again with  $(Get-Hint resume $project)" }
    # From inside another psmux session too: these say which one this window belongs to. PSMUX_SESSION stays, as psmux knows by it that its
    # terminal is a psmux: else it asks that for its colours, and types the answers that come too late into the run.
    $outer = @{}; $inner = @{ TMUX = $null; TMUX_PANE = $null; PSMUX_TARGET_SESSION = $null; PSMUX_ALLOW_NESTING = '1' }
    foreach ($x in $inner.Keys) { $outer[$x] = [Environment]::GetEnvironmentVariable($x); [Environment]::SetEnvironmentVariable($x, $inner[$x]) }
    try { Invoke-Mux $name attach -t (Get-SessionName $name) } finally { foreach ($x in $outer.Keys) { [Environment]::SetEnvironmentVariable($x, $outer[$x]) } }
    exit $LASTEXITCODE
  }
  'stop' {
    if (-not $rest.Count) { Stop-WithError 'usage: auto-omp.ps1 stop <project-dir>' }
    Assert-Mux
    $name, $project = Get-RecordedRun $rest[0]
    Enter-Run $name
    Assert-OwnRun $name $project  # meanwhile another may have taken the name
    # A launch that is under way sees the disabled task and ends the session it opened.
    & schtasks /change /tn (Get-TaskName $name) /disable *> $null
    $refused = $LASTEXITCODE -ne 0
    Stop-Session $name
    if ($refused) {
      $task = Get-Task $name
      if (-not $task) { Stop-WithError "'$name' is stopped, but Windows could neither disable nor show its task $(Get-TaskName $name). If Task Scheduler lists it, disable it there, or the run starts again at the next logon" }
      if ($task.Enabled) { Stop-WithError "'$name' is stopped, but Windows did not disable its task $(Get-TaskName $name): it starts again at the next logon. Disable it in Task Scheduler" }
    }
    "stopped (won't start at logon; $(Get-Hint resume $project) to continue)"
  }
  'status' {
    if (-not $rest.Count) { Stop-WithError 'usage: auto-omp.ps1 status <project-dir>' }
    Assert-Mux
    $name, $project = Get-RecordedRun $rest[0]; $s = Join-Path $StateDir $name
    $done = Test-Path -LiteralPath "$s.done"
    $task = Get-Task $name
    $trouble = $task ? (Get-TaskTrouble $task $project) : "Windows shows no task for this run. To repair it: $(Get-Hint resume $project)"
    "${name}"
    "  starts at logon: $($task.Enabled -and -not $done -and -not $trouble ? 'yes' : 'no')"
    # The session of a run that ended stays open until somebody presses Enter in it.
    "  running now:     $((Test-Live $name) -and -not $done -and -not (Test-Path -LiteralPath "$s.failed") ? 'yes' : 'no')"
    if ($done) { '(run marked done)' } elseif ($trouble) { $trouble }
    foreach ($x in 'blocked', 'failed') {
      if (Test-Path -LiteralPath "$s.$x") {
        $reason = (Read-Text "$s.$x").Trim()
        "$($x.ToUpperInvariant()): $reason. $(Get-Cure $name $reason ": $(Get-Hint resume $project)")"
      }
    }
    if (Test-Path -LiteralPath "$s.route") {
      $model, $tier, $reason, $null = (Read-Text "$s.route").TrimEnd() -split "`t"
      "model: $($model ? $model : 'omp default') (${tier}: $reason)"
    }
    '--- log ---'
    if (Test-Path -LiteralPath "$s.log") { Get-Content -LiteralPath "$s.log" -Tail 15 } else { '(no log yet)' }
  }
  'list' {
    $found = (Test-Path -LiteralPath $StateDir) ? @(Get-ChildItem -LiteralPath $StateDir -Filter *.dir -File) : @()
    if ($found.Count) { Assert-Mux }
    foreach ($file in $found) {
      $name = $file.BaseName; $s = Join-Path $StateDir $name
      $state = if (Test-Path -LiteralPath "$s.done") { 'done' }
      elseif (Test-Path -LiteralPath "$s.failed") { 'failed' }
      elseif (Test-Live $name) { (Test-Path -LiteralPath "$s.blocked") ? 'blocked' : 'running' }
      else { 'stopped' }
      $project = Get-Owner $name; $task = Get-Task $name
      $trouble = $state -eq 'done' ? '' : (Get-TaskTrouble $task $project)
      $boot = -not $task ? '' : $trouble ? 'broken' : $task.Enabled ? 'enabled' : 'disabled'
      '{0,-28} {1,-8} boot:{2,-9} {3}' -f $name, $state, $boot, $project
      if ($trouble) { "  $trouble" }
    }
    if (-not $found.Count) { 'no runs recorded' }
  }
  'goal-state' {
    if (-not $rest.Count -or ($rest.Count -gt 1 -and "$($rest[1])" -notmatch '^[0-9]+([.][0-9]+)?$')) {
      Stop-WithError 'usage: auto-omp.ps1 goal-state <project-dir> [since-epoch]'
    }
    $project = Get-Project $rest[0]; $python = Get-Python
    if (-not $python) { Stop-WithError "Python 3 not found. Install it, then open a new window: $InstallPython" }
    $since = @($rest | Select-Object -Skip 1 -First 1)
    & $python -B $SessionPy goal-state $project @since
    if ($LASTEXITCODE -ne 0) { Stop-WithError "omp_session.py could not read the goal's state (see the message above)" }
  }
  '__launch' {  # called by Task Scheduler: <name> <state dir>, as it doesn't have the environment of `start`
    $name = $rest[0]; $StateDir = $rest[1]; $s = Join-Path $StateDir $name
    if (-not (Test-Path -LiteralPath "$s.dir")) { Stop-WithError "no state for $name" }
    if (Test-Path -LiteralPath "$s.done") { "$name is marked done; not launching"; exit 0 }
    try {
      if (-not $Psmux) { throw "psmux not found. Install it: $InstallPsmux" }
      foreach ($x in 'failed', 'blocked') { [IO.File]::Delete("$s.$x") }  # a logon is a new try
      if ((Get-Task $name).Enabled -eq $false -or (Test-Live $name)) { exit 0 }
      $project = (Read-Text "$s.dir").TrimEnd("`r", "`n")
      Invoke-Mux $name new-session -d -s (Get-SessionName $name) -c $project '--' (Find-Program pwsh) -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath __loop $name $StateDir
      if ($LASTEXITCODE -ne 0) { throw "psmux could not open a session (exit code $LASTEXITCODE)" }
      # As tmux has it. With the mouse on, a turn of the wheel over the run's screen leaves psmux in its copy mode, also once nobody looks at it
      # any more, and that takes what the watchdog types (Send-Line) for its own keys.
      Invoke-Mux $name set -g mouse off *> $null
      # Stopped in the meantime: that `stop` may have looked before there was a session to end.
      if ((Get-Task $name).Enabled -eq $false) { Stop-Session $name }
    } catch { Set-RunFailed $name (Get-Reason $_); exit 1 }
  }
  '__loop' {
    $name = $rest[0]; $StateDir = $rest[1]
    try { $watcher = Start-Watcher $name; Invoke-Loop $name }
    catch { Set-RunFailed $name (Get-Reason $_) }
    finally { if ($watcher) { $watcher.Kill($true) } }  # before the prompt below, which it would type into
    Write-Host "`nauto-omp finished. Press Enter to close."
    $null = [Console]::ReadLine()
  }
  '__watch' {  # started by __loop: <name> <state dir> <the loop's process id>
    $StateDir = $rest[1]
    Invoke-Watch $rest[0] $rest[2]
  }
  default {
    foreach ($text in [IO.File]::ReadLines($PSCommandPath) | Select-Object -Skip 1) {
      if (-not $text.StartsWith('#')) { break }
      $text -replace '^# ?', ''
    }
    exit 1
  }
} } finally { Exit-Run }  # called from a window this script has no process of its own that ends
exit 0  # or a window is left with the exit code of the last program that ran here
