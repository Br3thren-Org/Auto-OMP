# Auto-OMP on Windows, part 1 (one agent) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On Windows 10 or 11, `auto-omp.ps1` runs one omp agent on a goal the way `auto-omp.sh` does on Linux.

**Architecture:** A Task Scheduler task per run (made with `schtasks`) starts `auto-omp.ps1 __launch`, which starts a psmux server for that run. In it, `auto-omp.ps1 __loop` runs omp and starts it again when it ends too early. A hidden second process, `__watch`, asks the shared `omp_session.py` what to do and types into psmux. State files in `~/.omp/auto-omp` have the names they have on Linux.

**Tech Stack:** PowerShell 7.4+, `schtasks.exe`, psmux 3.4.0, Python 3 standard library, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-windows-solo-design.md`. For behaviour, `auto-omp.sh` is the reference: where this plan is silent, do what it does.

## Global Constraints

- Nothing on Linux changes, except that `omp_session.py` also understands Windows. `tests/test_runner.py` stays green.
- No administrator rights. A task runs with `LeastPrivilege` and `InteractiveToken`, starts when its user logs in, and has no time limit. No start at boot without a logon.
- The scripts install nothing. A missing program is named with the command that installs it: `winget install Microsoft.PowerShell`, `winget install Git.Git`, `winget install Python.Python.3.12`, `winget install marlocarlo.psmux`, and for omp `irm https://omp.sh/install.ps1 | iex` (in PowerShell 7).
- File names, event names, `status` and `list` words, environment variables and defaults are those of `auto-omp.sh`. `AUTO_OMP_ROUTER` is left out: only teams use it.
- A run's settings are `NAME=value` lines, read as text, never executed. Files are UTF-8 without BOM.
- `pwsh` is always addressed by `(Get-Command pwsh).Source`, never by `$PSHOME` or the process path: a winget install puts it in a versioned folder that disappears with the next update.
- Never name a function like a PowerShell alias (`Type`, `Start`, `Kill`...): the alias wins without a warning.
- Every message says what happened and what to do next, in plain words, and starts with `auto-omp: ` when it is an error. Errors exit 1.
- Tests never touch the user's tasks, psmux servers, home directory or omp settings, and never reach the network.

## Review Focus

1. **A goal with quotes, line breaks, backslashes before quotes and non-English letters**, or one longer than Windows can pass (32,767 characters): the first arrives unchanged, the second is refused before anything is changed. (Task 2: `test_a_goal_arrives_word_for_word`, `test_a_goal_too_long_for_windows_is_refused`.)
2. **A project path with spaces, on another drive, or typed in another case than on disk:** the run starts there and its session is found. (Task 1: `test_windows_session_folders`; Task 2: `test_a_project_path_with_spaces`.)
3. **omp is not an `.exe`** (`omp.cmd`, `omp.ps1` from another installer): a goal with line breaks would be cut there, so `start` refuses and names the installer. (Task 2: `test_an_omp_that_is_a_script_is_refused`.)
4. **Nobody is logged in when `start` or `resume` is called** (over SSH): the task cannot run. The command must say so instead of reporting success. (Task 2: `test_a_task_that_does_not_run_is_reported`.)
5. **The watcher outlives its loop** and types into a later run: it has to end with the loop, also when the loop is killed. (Task 3: `test_the_watcher_ends_with_its_loop`.)

---

## File Structure

| File | Responsibility |
|---|---|
| `omp_session.py` (changed) | also finds the home directory and omp's session folder on Windows |
| `auto-omp.ps1` (new) | the commands, the loop, the watcher |
| `agent-budget.ps1` (new) | the budget and which runs are live (dot-sourced) |
| `guard/windows/` (new) | `sudo`, `gsudo`, `runas`: each as a `.cmd` (for PowerShell and cmd) and as a file without extension (for omp's bash) |
| `tests/windows/harness.py`, `launcher.cs`, `fake_omp.py`, `fake_schtasks.py` (new) | an isolated home, a fake omp and a fake Task Scheduler |
| `tests/windows/test_windows_runner.py` (new) | the tests |
| `.github/workflows/windows.yml` (new) | runs them for pull requests |
| `docs/windows.md` (new), `README.md`, `docs/development.md` | how to use it, and what belongs to what |

**Where to work:** the clone `/tmp/ao-windows` on this machine, branch `feat/windows-solo`. Windows tests run on the VM: `bash /tmp/win-vm/wintest.sh [unittest names]` copies the working tree there and runs them. Linux tests run in the clone. Never touch `/work/src/Auto-OMP` on dev-box.

---

### Task 1: `omp_session.py` finds sessions on Windows

**Files:** Modify `omp_session.py` (`session_dir`). Test: `tests/test_runner.py`, class `Decisions` or a new class beside it.

**Interfaces:**
- Produces: `folder_name(project: str, home: str, windows: bool) -> str`, omp's name for a project's session folder.
- `session_dir(project)` keeps its signature.

What omp does, seen on Windows with omp 19.8.15: inside the home directory the relative path with every separator as `-`; outside it, the whole path with `\` and `:` as `-`, between `--` and `--`.

- [ ] **Step 1: Write the failing test**

```python
class SessionFolders(unittest.TestCase):
    def test_windows_session_folders(self):
        home = r"C:\Users\pure"
        for project, want in ((r"C:\Users\pure\code\home-app", "-code-home-app"),
                              (r"c:\users\Pure\code\home-app", "-code-home-app"),
                              (r"C:\trial\my proj", "--C--trial-my proj--"),
                              (r"X:\Code\my.app_1", "--X--Code-my.app_1--"),
                              (r"C:\Users\pure2\app", "--C--Users-pure2-app--")):
            self.assertEqual(omp_session.folder_name(project, home, True), want, project)

    def test_linux_session_folders_are_as_they_were(self):
        self.assertEqual(omp_session.folder_name("/home/u/code/a:b", "/home/u", False), "-code-a:b")
        self.assertEqual(omp_session.folder_name("/work/src/app", "/home/u", False), "-work-src-app")
```

- [ ] **Step 2: Run it.** `python3 -B -m unittest tests.test_runner.SessionFolders` → ERROR, no attribute `folder_name`.
- [ ] **Step 3: Implement**

```python
def folder_name(project, home, windows=os.name == "nt"):
    """omp's name for a project's session folder."""
    if not windows:
        return (project[len(home):] if home and project.startswith(home + "/") else project).replace("/", "-")
    if home and project.casefold().startswith(home.casefold() + "\\"):
        return project[len(home):].replace("\\", "-")
    return "--" + re.sub(r"[\\/:]", "-", project) + "--"
```

`session_dir` takes `home` from `os.path.expanduser("~")` on Windows and from `HOME` elsewhere, uses `folder_name` for `exact`, and compares the dash-stripped names case-insensitively on Windows only.

- [ ] **Step 4: Run** `python3 -B -m unittest tests.test_runner` → OK.
- [ ] **Step 5: Commit** `feat(session): find omp's session folders on Windows`.

---

### Task 2: `auto-omp.ps1`: start, run, restart, stop

**Files:** Create `auto-omp.ps1`, `agent-budget.ps1`, `tests/windows/{__init__.py,harness.py,launcher.cs,fake_omp.py,fake_schtasks.py,test_windows_runner.py}`.

**Interfaces:**
- Consumes: `omp_session.py goal-state <project> [since]`.
- Produces, in `auto-omp.ps1`: `Stop-WithError($message)`, `Get-RunName($project)`, `Read-Settings($file) -> hashtable`, `Write-Text($file, $text)`, `Add-Event($name, $event, $fields)`, `Invoke-Mux($name, ...)` (psmux on the run's own server), `Test-Live($name)`, `Set-RunFailed($name, $reason)`, `Invoke-Captured($file, [string[]]$arguments, $seconds) -> string or $null`. Commands `start resume attach stop status list goal-state __launch __loop`.
- Produces, in `agent-budget.ps1`: `Get-AgentBudget`, `Get-LiveRuns -> objects with Agents, Name`, `Test-Budget($want, $skip) -> $true, or $false after printing why`.
- Produces, in the harness: `WinEnv` with `omp(*args, check=True, **env)`, `mux(name, *args)`, `until`, `read`, `write`, `events(name)`, `calls()` (what fake omp was started with: a list of argument lists), `runs`, `project`.

The pieces that Windows makes different, to be used as they are:

```powershell
#Requires -Version 7.4
$ErrorActionPreference = 'Stop'; $PSNativeCommandUseErrorActionPreference = $false
$PSNativeCommandArgumentPassing = 'Standard'
$env:PYTHONUTF8 = '1'; $env:PSMUX_NO_WARM = '1'
$Utf8 = [Text.UTF8Encoding]::new($false)
$StateDir = $env:AUTO_OMP_LOG_DIR ? $env:AUTO_OMP_LOG_DIR : (Join-Path $HOME '.omp' 'auto-omp')

function Get-TaskName($name) { "\Auto-OMP\$name" }

function Get-TaskXml($name) {
  $e = { param($t) [Security.SecurityElement]::Escape($t) }
  $me = & $e ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
  $command = & $e (Get-Command pwsh -CommandType Application | Select-Object -First 1).Source
  $arguments = & $e "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" __launch $name `"$StateDir`""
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
```

- The XML is written as UTF-16 (`[Text.Encoding]::Unicode`) to a temporary file for `schtasks /create /tn <task> /xml <file> /f`, then removed. `start`: `/create`, `/run`. `stop`: `/change /disable`, then `psmux kill-server`. `resume`: `/create` again (pwsh may have moved), then `/run`. Whether a run starts at logon: `Settings/Enabled` in `schtasks /query /tn <task> /xml`; `schtasks`' own texts are translated, so only its exit status and its XML are ever read.
- After `/run`, `start` and `resume` wait up to 20 seconds for the psmux session (or a `.done` or `.failed` file). If none comes: `the run is set up but did not start: Windows starts it only while <user> is logged in at this machine (a Remote Desktop session counts, SSH does not). It starts at the next logon.`, exit 1.
- `__launch <name> <state dir>` sets `$StateDir` from its argument, because a task does not inherit the environment `start` had. It does nothing for a run marked done, removes `.failed` and `.blocked`, and runs `psmux -L auto-<name> new-session -d -s <name> -c <project> -- <pwsh> -NoProfile -ExecutionPolicy Bypass -File <script> __loop <name> <state dir>`.
- `__loop` ends with `auto-omp finished. Press Enter to close.` and waits for Enter, as on Linux, so that the last message stays on the screen.
- Commands read `$args`; there is no `param()` block, so a goal may begin with a dash.
- The help text and every example quote the goal file: `'@goal.md'`. PowerShell itself refuses an unquoted `@goal.md`, before the script runs.

- [ ] **Step 1: The harness.** Windows PowerShell 5.1 builds one small program from `launcher.cs`; copied as `omp.exe` and `schtasks.exe` it runs the `.py` of the same name beside it with the command line it was given, untouched:

```csharp
using System; using System.Diagnostics; using System.IO;
class Launcher {
  static int Main() {
    string me = Process.GetCurrentProcess().MainModule.FileName, line = Environment.CommandLine;
    int end = line[0] == '"' ? line.IndexOf('"', 1) + 1 : line.IndexOf(' ');
    string rest = end <= 0 || end >= line.Length ? "" : line.Substring(end);
    var p = Process.Start(new ProcessStartInfo(Environment.GetEnvironmentVariable("FAKE_PYTHON"),
      "\"" + Path.ChangeExtension(me, ".py") + "\"" + rest) { UseShellExecute = false });
    p.WaitForExit(); return p.ExitCode;
  }
}
```

  `WinEnv` makes a temporary directory with `h` (home), `h\my app` (the project, with a space on purpose), `bin` (the two programs) and `mux`; sets `USERPROFILE`, `PSMUX_DATA_DIR`, `FAKE_PYTHON`, `FAKE_DIR`, `AUTO_AGENT_BUDGET=50`, and `PATH` with `bin` first; removes every inherited `AUTO_*`, `PI_*`, `TMUX*` and `OMP_*`. On leaving it kills the psmux servers in `mux` (`psmux kill-server -a`) and then deletes the directory.
  `fake_schtasks.py` keeps each task's XML in `FAKE_DIR/tasks`, logs its calls, changes `Settings/Enabled`, prints the XML, answers 1 for a task it doesn't have, and for `/run` starts `"<Command>" <Arguments>` and waits for it. With `FAKE_NO_LOGON` set, `/run` answers 0 and starts nothing, which is what the real one does when nobody is logged in.
  `fake_omp.py` answers `models find ... --json` from `FAKE_OMP_MODELS`; otherwise it appends its argument list as JSON to `FAKE_DIR/calls`, writes a session file as omp does (folder name from `omp_session.folder_name`), appends each line typed to it to `FAKE_DIR/typed`, and then does what `FAKE_OMP_DO` says: `stay` (the default), `complete` (goal complete, exit 0), `quit` (exit 0 with the goal active), `crash` (exit 3 at once).

- [ ] **Step 2: Write the failing tests.** The names say the rule; each asserts on files, on `calls()`, or on what the command printed.

```python
GOAL = 'Say "hi" and \'bye\' in C:\\dir\\ or \\"there\\"\n\n$HOME %PATH% `x` a&b|c<d>e ^ über Ελλάδα 日本語 ✓\nlast line'

class Runner(unittest.TestCase):
    def test_a_goal_arrives_word_for_word(self):
        with WinEnv() as e:
            e.omp("start", e.project, GOAL)
            e.until(e.calls, 20, "omp's start")
            argv = e.calls()[0]
            self.assertEqual(argv[argv.index("--goal") + 1].rstrip("\n"), GOAL)
            self.assertEqual(argv[argv.index("--approval-mode") + 1], "yolo")
            self.assertNotIn("--model", argv)

    def test_it_carries_on_after_a_crash(self):
        with WinEnv(AUTO_OMP_RESTART_DELAY="1") as e:
            e.omp("start", e.project, "Build it")
            e.until(e.calls, 20, "omp's start")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertIn("--continue", e.calls()[1])
            self.assertNotIn("--goal", e.calls()[1])

    def test_a_crash_loop_ends_as_failed(self):
        with WinEnv(FAKE_OMP_DO="crash", AUTO_OMP_RESTART_DELAY="0", AUTO_OMP_MAX_RESTARTS="3") as e:
            e.omp("start", e.project, "Build it", check=False)
            e.until(lambda: e.read(e.runs, "omp-my_app.failed"), 30, "failed")
            self.assertEqual(len(e.calls()), 3)
            self.assertIn("omp exited 3 times in a row", e.omp("status", e.project).stdout)
```

  And, in the same style: `test_from_a_goal_file`, `test_a_goal_too_long_for_windows_is_refused` (30,001 characters; no file, no task), `test_a_project_path_with_spaces`, `test_a_completed_goal_marks_the_run_done` (and `__launch` then starts nothing), `test_a_clean_exit_with_an_unfinished_goal_starts_again`, `test_stop_ends_everything_and_stays_off` (task disabled, no session, fake omp's process gone), `test_resume_continues`, `test_a_second_start_is_refused_while_it_runs`, `test_the_agent_budget_counts_live_runs`, `test_an_omp_that_is_a_script_is_refused`, `test_a_missing_program_is_named_with_its_install_command`, `test_a_task_that_does_not_run_is_reported`, `test_the_task_asks_for_no_rights_and_has_no_time_limit` (reads the XML), `test_list_and_goal_state`.

- [ ] **Step 3: Run them on the VM** → they fail because there is no `auto-omp.ps1`.
- [ ] **Step 4: Implement** both scripts, function by function from `auto-omp.sh` and `agent-budget.sh`. In `start` every check comes before the first change. The loop's restart rules (what counts as quick, the doubling up to 600 seconds, `.done`, `.failed`, the events) are those of `run_loop`.
- [ ] **Step 5: Run them again** → OK, twice in a row, and afterwards no `omp.exe`, `psmux.exe` or `python.exe` of the tests is left on the VM.
- [ ] **Step 6: Commit** `feat(windows): auto-omp.ps1 runs one agent`.

---

### Task 3: The watcher, the refusals and the tool habits

**Files:** Modify `auto-omp.ps1`, `tests/windows/*`. Create `guard/windows/{sudo,gsudo,runas}` and the same three as `.cmd`.

**Interfaces:**
- Consumes: Task 2's functions; `omp_session.py check <project> <idle minutes> <since>`, whose answer is `<action>\t<detail>`.
- Produces: the command `__watch <name> <state dir> <loop's process id>`; `Test-ModelAvailable($binary, $model, $extra) -> bool`; `Send-Line($name, $text)`.

- `__loop` starts `__watch` with `Start-Process -WindowStyle Hidden` and stops it in a `finally`. `__watch` itself ends as soon as the process with the given id is gone, looking every second and not only once per `AUTO_OMP_WATCH_SECONDS`.
- `Send-Line`: `psmux -L auto-<name> send-keys -t <name> -l <text>`, 300 ms, `send-keys -t <name> Enter`.
- A refusal without extension is `#!/bin/sh` with the text of `guard/sudo` and Windows' words (administrator, services, registry); the `.cmd` prints the same to stderr and exits 1. `AUTO_OMP_ALLOW_SUDO=1` leaves the folder off `PATH`.
- Reminder card and strict lookups: exactly the arguments, checks, messages and order of `auto-omp.sh`, with the same `remind.ts`, `remind-card.md` and `strict-lookups.yml`.

- [ ] **Step 1: Write the failing tests:** `test_a_paused_goal_is_resumed` (`/goal resume` in `typed`), `test_an_idle_goal_gets_the_nudge_as_one_line`, `test_a_refused_key_blocks_and_resume_tries_again`, `test_the_watcher_ends_with_its_loop` (kill the loop; within 5 seconds no `__watch` is left), `test_a_model_that_is_not_there_fails_without_a_start`, `test_explicit_model`, `test_sudo_and_runas_are_refused` (from `cmd`, from `pwsh`, and through Git's `sh`), `test_allow_sudo`, `test_the_card_ends_the_goal_and_goes_to_omp`, `test_strict_lookups_come_before_your_overlay`, `test_settings_that_make_no_sense_change_nothing`.

```python
    def test_an_idle_goal_gets_the_nudge_as_one_line(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", AUTO_OMP_IDLE_MINUTES="0.02") as e:
            e.omp("start", e.project, "Build it")
            e.until(e.typed, 30, "the nudge")
            self.assertEqual(e.typed()[0], "Continue the active goal: pick the next open item and keep working. "
                                           "Do not stop to report unless the goal is complete.")
            self.assertTrue(e.events("omp-my_app", "nudge"))
```

- [ ] **Step 2: Run them** → they fail. **Step 3: Implement. Step 4: Run all Windows tests** → OK.
- [ ] **Step 5: Commit** `feat(windows): the watchdog, the refusals and the tool habits`.

---

### Task 4: Tests on every pull request, and the guide

**Files:** Create `.github/workflows/windows.yml`, `docs/windows.md`. Modify `README.md`, `docs/development.md`, `docs/settings.md`.

- [ ] **Step 1: The workflow.** On pull requests and on pushes to `main` that touch `auto-omp.*`, `agent-budget.*`, `omp_session.py`, `guard/windows/**`, `remind*`, `strict-lookups.yml`, `tests/windows/**` or the workflow. `permissions: contents: read`, `runs-on: windows-latest`, `timeout-minutes: 20`. It downloads `psmux-v3.4.0-windows-x64.zip` from psmux's release, checks it against SHA-256 `a66b6be7c13c6fa0dc3660a267b9e34eaa91a4eb7f07fbd55a0468018bd0f721`, puts it on `PATH`, and runs `python -B -m unittest discover -s tests/windows -t . -v`. Actions are pinned to a commit.
- [ ] **Step 2: `docs/windows.md`**, for somebody who has never used Auto-OMP: what to install and in which order (PowerShell 7 first, omp from inside it); setting up a model in omp; the first run, with the goal file in quotes; `attach` and how to leave; what is different from Linux (starts at logon and not at boot, why, and what an unattended PC needs; no teams yet; settings are given as `$env:NAME = 'value'`); what to do when a run doesn't start. Style: `docs/solo-omp.md`.
- [ ] **Step 3:** a row for Windows in the README's first table, its requirements and its guide list; in `docs/development.md` a table of bash files and their PowerShell counterparts with the sentence that a change to one needs the same change in the other, and how to run the Windows tests; in `docs/settings.md` which variables Windows doesn't have.
- [ ] **Step 4: Check** every command in `docs/windows.md` on the VM, and every link.
- [ ] **Step 5: Commit** `docs(windows): the guide, and tests on every pull request`.

---

### Acceptance, by the controller

1. Whole-branch review, one round of fixes, one re-review of those.
2. From the VM's snapshot `fresh-windows`, following only `docs/windows.md`: a real goal of several steps with the real model. omp is killed once and the machine restarted once on the way. The goal must be complete, no step done twice, the task without administrator rights, and `stop` must leave nothing running.
3. The Linux tests that touch changed files, then the pull request, whose Windows check must be green.
