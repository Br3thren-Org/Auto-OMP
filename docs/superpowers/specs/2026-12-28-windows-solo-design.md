# Auto-OMP on Windows, part 1: one agent

Status: built on `feat/windows-solo`, and accepted on a clean Windows 11 Pro machine (see "Acceptance"). Not tried on
Windows 10.

## Problem

Auto-OMP runs on Linux only. It is bash, and it leans on systemd and tmux. omp itself has a native Windows
version, and somebody wants to run Auto-OMP there from PowerShell, without WSL.

## Goal

On Windows 10 or 11, `auto-omp.ps1` runs one omp agent on a goal the way `auto-omp.sh` does on Linux: same
commands, same settings, same files in `~/.omp/auto-omp`. The agent carries on after a crash, a closed
window and a reboot, is nudged when it stalls, and stops being nudged when only the operator can help.

It is done when, on the test machine:

1. a real goal is worked to its end, with omp killed once and the machine rebooted once on the way;
2. every rule in "What must behave the same" has a test that passes there;
3. somebody who follows only `docs/windows.md` gets from a fresh Windows to a running agent.

## Order of work

You chose one agent first, then teams.

| Part | What | Design |
| --- | --- | --- |
| 1 | `auto-omp.ps1`: one agent | this document |
| 2 | `auto-team.ps1`: teams, tried out with 4 agents | its own document, once part 1 works |

`auto-claude` is in neither part. Nobody has asked for it on Windows.

## What replaces what

| Linux | Windows | Why |
| --- | --- | --- |
| bash | PowerShell 7 (`pwsh`) | Windows' own PowerShell 5.1 passes arguments that contain quotes wrongly, and a goal is one long argument |
| systemd user service | a Task Scheduler task per run, `\Auto-OMP\<run>`, which starts `pwsh` through `cmd.exe` | built in; needs no administrator to start at logon; `cmd.exe` finds PowerShell also after an update has moved it |
| tmux | [psmux](https://github.com/psmux/psmux) | same commands, one separate server per run (`-L`), ends the whole process tree on `kill-server`; MIT licence |
| `guard/` (refuses `sudo`, `su`, ...) | `guard/windows/` (refuses `sudo`, `gsudo`, `runas`) | an agent must not act as administrator |
| `python3` helpers | the same file, `omp_session.py` | the rules about stalls and errors stay in one place |
| `remind.ts`, `remind-card.md`, `strict-lookups.yml` | the same files | omp runs its shell tool in its own bash on Windows too |

omp can also be driven without a terminal (`omp --mode rpc`). That is the way out if psmux fails the trial.
It is not the first choice, because `attach` would then need a screen of our own.

## Starting again after a reboot

A run starts when its user logs in and ends when they log out. Locking the screen or disconnecting Remote
Desktop does not end it. An ordinary user can set this up; no administrator is needed.

Starting at boot, before anybody logs in, is left out. The trial showed that it works, and what it costs:

- **On an administrator's account the agent becomes an administrator.** The task was registered to run with limited
  rights, and Windows still gave it full ones: it could write to `C:\Windows`. Agents approve every command
  themselves, and most personal PCs have only an administrator's account.
- Saved Git passwords cannot be read, so `git push` over HTTPS fails.

`docs/windows.md` says so, and that a machine which must work unattended after a reboot needs a user that is logged
in automatically.

## What must behave the same

Each of these is a test. They are the rules of `auto-omp.sh`, not new ones.

- `start` sends the goal, from text or `@file`; every later launch runs `omp --continue`.
- `start` refuses when the run is live, when the agent budget is used up, or when a setting makes no sense, and
  then changes nothing.
- omp ending with status 0 and its goal finished marks the run done, and it does not start again by itself. With
  the goal unfinished it is started again.
- omp ending within a minute of its start is started again with a growing delay, and after 10 times in a row the
  run fails with the reason.
- A paused goal is resumed. A session idle for 10 minutes with an active goal gets the nudge.
- An error another try can't fix (refused key, billing, unknown model) marks the run blocked, with no more nudges
  until `resume`.
- `stop` ends omp and everything it started, and the run stays off after a reboot.
- A run is never ended by Task Scheduler itself. By default it stops a task after three days, and on battery power.
- The reminder card and strict lookups work as on Linux.
- `status`, `list` and `goal-state` print what they print on Linux.

## Files

- `auto-omp.ps1`: the commands and the loop that runs inside psmux.
- `agent-budget.ps1`: counts live runs. Same budget file, `~/.config/auto-omp/budget`.
- `guard/windows/`: the refusals.
- `omp_session.py`, changed: finds the home directory and omp's session folder on Windows. Linux behaviour stays,
  and its existing tests prove it.
- `tests/windows/`: the tests, in Python like the others, with a fake omp. They use task names, psmux data and a
  home directory of their own, so they touch no real run.
- `docs/windows.md`: what to install, first run, what differs from Linux. One line and a link in the README.

A run's settings are stored as plain `NAME=value` lines and never executed. On Linux that file is sourced by bash.

## Requirements on Windows

Windows 10 or 11, PowerShell 7, Git, Python 3, psmux (`winget install marlocarlo.psmux`) and omp. omp's installer
has to be run in PowerShell 7: there it took 13 seconds, in Windows' own PowerShell it had not finished after 12 minutes. `start` checks for each and prints the command that
installs the missing one. It installs nothing itself.

## Keeping two versions in step

Most changes to the runner will have to be made twice, in bash and in PowerShell. Two things keep that honest:

- a table in `docs/development.md` that names the PowerShell counterpart of each bash file;
- the Windows tests run on GitHub's Windows machines for every pull request that touches these files. The repository
  is public, so that is free.

Teams are nine times the size of this runner. Before part 2 is designed, one question has to be answered: port
`auto-team.sh` to PowerShell, or move its logic into Python once and use it from both systems.

## The trial

On a Windows 11 Pro VM (build 26200) with PowerShell 7.7.1, psmux 3.4.0 and omp 19.8.15, 28 December 2026.

| Question | Result |
| --- | --- |
| Does omp run in psmux, started by a scheduled task? | Yes, with ordinary rights. |
| Does `attach` work, and again after the window was closed? | Yes. The run stays up both times. |
| Can the runner type to it? | Typed text arrives in omp's search box. The nudge and `/goal resume` are still open. |
| Does `stop` end everything? | Yes: omp, its helpers and a test server it had started were gone. |
| Can an ordinary user register the task? | At logon yes, at boot no ("Access is denied"). |
| What works after a boot without a logon? | omp starts and the internet works. Saved Git passwords cannot be read, and the run has administrator rights. |
| Does a long goal arrive whole? | Yes: 3,438 characters with quotes, line breaks and non-English letters, unchanged. |
| Do the refusals work? | Yes: `sudo` and `runas`, from omp's shell tool and from PowerShell started by it. |
| Does a run go on after omp was killed? | Yes: omp leaves the goal paused, a typed `/goal resume` and the nudge work. |
| Where are the sessions? | Named by omp's own rules, which `omp_session.py` now follows: temp directory, home, then the whole path; junctions and short names resolved, a `subst` letter kept. |

## Acceptance

28 December 2026, from a clean Windows 11 Pro, with the commands of `docs/windows.md`, the real omp and a real model: a
goal of six steps, one commit each. omp was killed after step 2 and Windows restarted after step 4. All six commits were
there, none twice; the project's 24 tests passed; omp ran without administrator rights; the reminder card came back 18
times and strict lookups refused `cat`; after `stop` nothing was left running, and removing the run left no trace.

omp's sign-in was not part of it: the model was set up with a settings file.

## Decided while building

- A run belongs to one project folder. A second project whose folder has the same name is refused, where Linux shares
  the run.
- psmux gets its own label for each run, because its `kill-server` ends every server whose name begins alike.
- `start` on a finished or failed run closes its old window; Linux says "already running".

## Not included

Starting at boot without a logon, Windows Server, Windows on ARM, WSL, an installer, and starting several agents from
one command.
