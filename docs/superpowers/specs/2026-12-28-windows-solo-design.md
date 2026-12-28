# Auto-OMP on Windows, part 1: one agent

Status: design, nothing is built. The trial below comes first, on a real Windows machine; if it fails, this
design comes back to the operator before anything else is written.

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
| systemd user service | a Task Scheduler task per run, `\Auto-OMP\<run>` | built in; needs no administrator to start at logon |
| tmux | [psmux](https://github.com/psmux/psmux) | same commands, one separate server per run (`-L`), ends the whole process tree on `kill-server`; MIT licence |
| `guard/` (refuses `sudo`, `su`, ...) | `guard/windows/` (refuses `sudo`, `gsudo`, `runas`) | an agent must not act as administrator |
| `python3` helpers | the same file, `omp_session.py` | the rules about stalls and errors stay in one place |
| `remind.ts`, `remind-card.md`, `strict-lookups.yml` | the same files | omp runs its shell tool in its own bash on Windows too |

omp can also be driven without a terminal (`omp --mode rpc`). That is the way out if psmux fails the trial.
It is not the first choice, because `attach` would then need a screen of our own.

## Starting again after a reboot

On Linux a run starts at boot only if the operator has enabled lingering, a separate step. Windows is the same:

- **Default: at logon.** The run starts when its user logs in and ends when they log out. Locking the screen or
  disconnecting Remote Desktop does not end it. No administrator needed.
- **`auto-omp.ps1 boot <project-dir> on`: at boot,** before anybody logs in. Needs an administrator once.
  Windows then runs the task without the user's password, and
  [Microsoft's documentation](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-logontype-simpletype)
  says such a task has "no access to either the network or encrypted files". Ordinary internet connections
  should still work, but saved Git passwords are encrypted for the logged-in user, so `git push` over HTTPS may
  fail. The trial settles which of the two is true, and `docs/windows.md` says it plainly.

`boot` is the only command Linux doesn't have.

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

Windows 10 or 11, PowerShell 7, Git, Python 3, psmux and omp. `start` checks for each and prints the command
that installs the missing one. It installs nothing itself.

## Keeping two versions in step

Most changes to the runner will have to be made twice, in bash and in PowerShell. Two things keep that honest:

- a table in `docs/development.md` that names the PowerShell counterpart of each bash file;
- the Windows tests run on GitHub's Windows machines for every pull request that touches these files. The repository
  is public, so that is free.

Teams are nine times the size of this runner. Before part 2 is designed, one question has to be answered: port
`auto-team.sh` to PowerShell, or move its logic into Python once and use it from both systems.

## The trial that comes first

On the Windows VM, by hand, before any of the files above are written:

| Question | Passes when |
| --- | --- |
| Does omp run in psmux, started by a scheduled task? | its screen is there with `attach`, and a second attach works after closing the window |
| Can the runner type to it? | a typed `/goal resume` and the nudge arrive as one line and are acted on |
| Does a long goal arrive whole? | 3,500 characters with quotes, line breaks and non-English letters are in the session file unchanged |
| Does `stop` end everything? | omp, and a test server it started, are gone |
| What works after a boot without a logon? | known for each of: a model call, `git push` over HTTPS with a saved password, `git push` over SSH |
| Do the refusals work? | `sudo` and `runas` from omp's shell tool print the refusal |
| Where are the sessions? | `omp_session.py` can be pointed at the right folder for `C:\` and `D:\` projects |

The first four decide whether this design stands. The others only change details in it.

## Not included

Windows Server, Windows on ARM, WSL, an installer, and starting several agents from one command.
