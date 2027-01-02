# Working on Auto-OMP

## The files

| File | What it does |
| --- | --- |
| `auto-team.sh` | A team of omp agents on one repo; also the tool the agents call (`T`). A few lines that start `autoteam/`, nothing else |
| `autoteam/` | The Python package behind every team command, the autopilot, the planner and the git hook of the batch cap; `auto-team.sh` and `auto-plan.sh` start it. `cli.py` lists the commands and where each one is; only `system/` knows which system it runs on |
| `autoteam/help.txt` | What `auto-team.sh help` prints: a change to the help is made here |
| `autoteam/status.py` | What is printed once: `status`, `list`, `logs`, `report`, `rate`, and `attach` |
| `autoteam/view.py` | The live view: its windows, grid, keys and buttons, and the process that keeps it current |
| `autoteam/goals.py` | What the team's agents, their advisors and the architect are told: a change to these texts is made here |
| `autoteam/planner.py` | The planner, with its prompt: a change to what it is told is made here |
| `auto-team.ps1` | What `auto-team.sh` is on Linux, for people on Windows; agents call `python <Auto-OMP>/autoteam` there |
| `auto-omp.sh` | A single omp agent in goal mode |
| `auto-claude.sh` | A single Claude Code agent driven by `/goal` |
| `auto-plan.sh` | A one-shot planner that writes the next cycle's goal and backlog; it starts `autoteam/planner.py` |
| `agent-budget.sh` | Shared helper that keeps every run inside a concurrent-agent limit |
| `team-backlog.py` | Module and helper: the backlog's rules (what an agent may claim, adding and closing items, checking a backlog); `doctor` and the planner run it as a program too |
| `team-route.py` | Module: picks the model for an agent's next session from the roster |
| `team-state.py` | Module: the team's state from its files, for `status`, `view`, `logs` and `report` |
| `team-render.py` | Checks a built site's pages as a browser draws them, for a team's `@render` line or by hand |
| `team-ui.py` | The overview screen, a program of its own in the view's first window |
| `team-grid.py` | Module: even layouts for the view's grid, 1 to 32 tiles |
| `team-sys.py` | Helper: the host's CPU, memory, GPUs, disk, network and busiest processes, for the overview's system panel |
| `team-rate.py` | Module: tokens per second from omp's session files, for `rate` and the view's monitors |
| `remind.ts`, `remind-card.md` | The reminder card: the omp extension that repeats it, and the general card |
| `strict-lookups.yml` | The omp config overlay behind strict lookups |
| `omp_session.py` | Helper: reads omp's session files (goal state, failing calls) |
| `guard/` | Stand-ins for `sudo`, `su` and the like that refuse, first on every agent's `PATH` |
| `tests/run.py` | Runs the tests side by side, each part in a service of its own: what `make test` calls. Its own tests are in `tests/test_run.py` |
| `tests/compare.py` | Runs the same team commands with two checkouts and shows where they behave differently |

## The Windows version

`auto-omp.ps1` does on Windows what `auto-omp.sh` does on Linux. A change to one of these files needs the
same change in the other:

| Linux | Windows |
| --- | --- |
| `auto-omp.sh` | `auto-omp.ps1` |
| `agent-budget.sh` | `agent-budget.ps1` |
| `guard/` | `guard/windows/`: each refusal twice, for Git's `sh` and as `.cmd` for cmd and PowerShell |
| `tests/test_runner.py` | `tests/windows/test_windows_runner.py` |
| `auto-team.sh` | `auto-team.ps1` |
| `autoteam/system/linux.py` | `autoteam/system/windows.py`: the same functions with the same arguments |

Both use the same `omp_session.py`, `remind.ts`, `remind-card.md`, `strict-lookups.yml` and `autoteam/`. The other
scripts have no Windows version.

Teams work on Windows as on Linux, except for what the two tables below name. There is no page check and no system panel in the view.

What systemd does for the autopilot, Task Scheduler does there. `start` makes the task `\Auto-OMP\auto-team-pilot <repo>`, which Windows starts each minute
while you are logged in, and which has no second instance: so an autopilot that has ended, crashed or been killed runs again within a minute, and after a logon
too. The task runs `autoteam/system/keep.py` with `pythonw`, which has no window. That runs the autopilot itself in a console without a window (or each
git that it starts would open one), and ends it when `stop` says so by an event. `stop` deletes the task.

A team that was started before Windows had the autopilot has it off for good if that start was given `AUTO_TEAM_AUTOPLAN=0`, as was needed then: the setting
is recorded with the team, and every `start` without one keeps it. One `start` with `AUTO_TEAM_AUTOPLAN=1` switches it on.

An agent's task starts `conhost.exe --headless pwsh ... auto-omp.ps1 __launch ...`: a console without a window. A task of an older version starts `cmd /c pwsh ...`,
which shows a window for a moment. It works as before, and gets the new form at the run's next `start` or `resume`. If the path of Auto-OMP or of the logs has
two `%` in it, the old form stays, because conhost would read a variable there. It also stays on a Windows before 11, where nobody has tried
`--headless`, which is undocumented. Task Scheduler shows the result 0 for every start: conhost keeps the program's own.

Three kinds of files are only there: `~/.omp/auto-team/<repo>/.lock`, which `start`, `architect`, `resume` and `stop` hold while they work on that team,
and which stays, `~/.omp/auto-team/<repo>/pilot-errors.log`, which has what the autopilot's programs say of their own (git's errors, a traceback) and begins
anew at its next start once it is longer than 100 kB, and `~/.omp/auto-omp/<run>.lock`, which is there while `auto-omp.ps1` starts, resumes or stops that run, and has the number of its process in it.

The view is the same program on both, but psmux can do less than tmux, so `autoteam/system/windows.py` does these things in another way:

- psmux has no mouse bindings. Each button is an empty window called `do-<button>`: a click goes there, and a hook goes back and does what the button says.
- A tile runs `autoteam/system/mirror.py`, which attaches to the agent again and again. On Linux that is a line of shell.
- The updater asks the view's psmux server over its port, with the files `<server>.port` and `.key` from psmux' data folder, and not through a control client.
  psmux documents none of this. So `TRIED` in `windows.py` names the version the view was tried with, and `view` says so if another one is installed.
  To go to another version, run `tests.windows.test_view` with it, and change `TRIED`, `.github/workflows/windows.yml`, `docs/windows.md` and `docs/view.md`.
- psmux carries out a command for a tile by selecting it, and leaves it selected if another window is in front. So the updater speaks to the tiles only
  while the grid is in front (`to_tile`), and tells them the rest when it comes there.
- While the grid is open, an agent's screen has the size of the terminal that was used last, as psmux has no `ignore-size`.

What is different on purpose:

| What | Linux | Windows |
| --- | --- | --- |
| A test or build that leaves a process behind (a preview server) | it goes on | it ends with the command |
| A landing that is killed while its gate runs | the gate goes on and holds the landing lock until it ends | the gate ends too, and the lock is free |
| `T heavy` | nice 10, all of them together at most 70% of the machine | low priority, no common limit |
| A time limit (`@gate-timeout`) | TERM, and KILL 30 s later | ended at once |
| `@render` | the page check | `doctor` and `start` refuse the roster and say that Windows has no page check |
| Moving a repository or a worktree while an agent stands in it | possible | Windows refuses this, and only this (removing: see the next row): stop the team first |
| Removing a worktree while an agent stands in it | it is gone | its files are gone too, and what was not committed with them. Only the empty directory stays, and the next `start` fills it again |
| A run of another project whose directory has the same name, and that isn't up | a team's `start` replaces it | `start` replaces only a team's agent that was stopped or has finished. It refuses a solo run, and an agent that Task Scheduler would start again (after a logout, or a failed run), and says how to remove it |
| Files that are handed to a command (`T heavy cat <(...)`) | arrive | not possible |
| A router (what a run asks for its next model) that hangs | the session waits for it | it is ended after 60 s, and omp's default model is taken |
| What an agent's session leaves when it ends for a fresh one | omp ends it, but not what has a session of its own (`setsid`) | it is ended, a detached process too, if the processes that started it still run. One whose own parent had ended before goes on until `stop` |

What the checks and the planner do differently there:

| What | Linux | Windows |
| --- | --- | --- |
| A gate whose first program isn't there, or that has a `make test` and there is no `make` | seen by `--gate` or the first landing | `doctor` and `start` refuse it and name a line to write instead. `architect` refuses only one that needs the missing `make`: another script is its own to write |
| The agents' `PATH` and `python` | the fixed `PATH` of their units | the account's `PATH`, with the folder of Python before it if the account's has none, as `auto-omp.ps1` does it |
| A script of the repository that isn't marked as executable | can't be a command | can: Git's bash runs it |
| A push that needs a password | git can't ask | Git's credential manager is kept from opening its window (`GCM_INTERACTIVE=never`), and `doctor` says that the push fails and how to sign in |
| `start` or `architect` with a number of coders | their gate is `make test` | refused, as Windows has no `make`: it prints the roster to save, with a line for the gate, and is then given that file |
| The planner's prompt | omp's last argument | omp's input, as a command line holds only 32,767 characters |

Known limits on Windows:

- A `.cmd` or `.bat` that has no bash script of the same name beside it gets its arguments through cmd, which reads `|`, `%` and `&` in them as its own.
  npm's commands have such a script.
- When an agent's command goes through several scripts in Git's bash that replace each other (`exec`), its omp may not be found. `T fresh` says so then,
  and the session goes on.
- A program that runs as administrator below an agent is not seen as its work, and doesn't end with the session.
- PowerShell 7 from the Microsoft Store (where winget may get it from): Windows keeps it out of the job that ends a test or build with all it
  started. So it is looked for when the command ends, runs out of time or is told to end, and is ended with all below it. Two cases remain. If the
  program itself is killed (Task Manager), what its gate had running in such a PowerShell goes on, or stays suspended if the kill came while it was
  being ended, although the landing lock is free. And one that was started by a process that had ended before the command did, and that was not the
  command itself, is not found. The PowerShell from GitHub has neither: it stays in the job (tried with the .zip of 7.4.6; the .msi should do the
  same). A Python from the Store probably leaves the job as well, and is found and ended in the same way; that has not been tried.
- Agents have `PYTHONUTF8=1` in their environment (`auto-omp.ps1` sets it), and a person who types `land-commit` or `doctor --gate` doesn't. So a gate
  whose Python reads UTF-8 files without naming the encoding can pass in an agent's landing and fail there.
- If the clock is set back while a team runs, a process may look older than the one that started it. A session is then not ended when it should be;
  the command says so.
- The project's git hooks that a landing or the autopilot sets off have `NoDefaultCurrentDirectoryInExePath` in their environment, which keeps Auto-OMP
  from starting a `git.exe` or `python.bat` of the project for the real one. A `cmd /c build` in such a hook finds no `build.bat` beside it then: write
  `.\build`. Gates, `T heavy` and the planner's agent don't have it.
- `doctor` and the landings keep Git's credential manager from asking for a login in a window. A program that the user has set for it (`GIT_ASKPASS`,
  `core.askPass`, `SSH_ASKPASS`) can still open one.
- omp has one shared daemon for all of a user's sessions. If an agent's omp had started it, `stop` ends it too: other sessions lose what ran in it, and
  start a new one.

## Tests and benchmark

```bash
make test                                      # all, about 3.5 minutes; needs git and tmux
make test T="tests.test_life tests.test_pilot" # only these modules, classes or tests
python3 -B tests/bench.py                      # this checkout
git worktree add /tmp/base 22a2a01             # the commit to compare with
python3 -B tests/bench.py --scripts /tmp/base --trials 3 team
OLD_TEAM=/tmp/base/auto-team.sh make test T="tests.test_landing tests.test_agents"
```

`make test` (`tests/run.py`) runs its parts side by side, each in a service of its own of your systemd user manager: a module, or one test of a
module that takes long (the list is in `tests/run.py`). It prints the parts that failed, with all they said, and a last line with the number of tests. A part that dies,
takes more than 10 minutes or has no test in it has failed too. The exit status is 0 only if nothing failed. Ctrl-C ends everything that it started.
Several runs at once, from several worktrees, don't disturb each other. All runs of one user together have at most as many parts at work as three quarters of
the cores (at least 4; `AO_TESTS_SLOTS=<n>` sets another number, and then belongs to every run), and take turns: a run that has to wait for others says so once. On 32 cores six runs at
once take 9 minutes, and fourteen 22, so a command of an agent's has to be allowed that long. If the run is killed all the same, its parts end, and only its directory `/tmp/ao...`
stays. Below `T heavy` the parts have its cap and its low priority. A part's 10 minutes begin when it starts. The tests get `PATH`, `OLD_TEAM` and `AUTO_TEAM_CHROME` of your environment and not the
rest. Without a systemd user manager, as in a container, it says so and runs the tests without services.

**Below an agent, run the tests only with `make test`.** Some team commands (`fresh`, `claim`, `submit` ...) end the topmost omp above the shell that
calls them, and the tests call them: with `python3 -m unittest` an agent would end its own session. What runs in a service has no omp above it. So the tests'
environment (`Env` in `tests/harness.py`) refuses to start below omp, and that goes for the benchmark and `tests/compare.py` too: run those two from a
terminal of your own. `make test` itself refuses only where there is an omp above it and no systemd user manager. In a terminal without omp,
`python3 -B -m unittest tests.test_life` works as well, one test after the other.

With `OLD_TEAM`, the tests that run two team commands at once run one of them from that older checkout: both
have to work on one team while a new version goes live.

The tests and the benchmark use a fake omp (`tests/fakes/omp`), `systemctl` and `docker` in a temporary HOME, with their own tmux
sockets: no network, no charges, and nothing outside that directory is touched. The benchmark's numbers
measure the orchestration only; they say nothing about how fast or good a real model is. The tests that
draw pages need Chromium or Chrome and are skipped without one. `ui` also reports
the view updater's steady-state process starts when `strace` is available (traced separately with
`--seccomp-bpf`, so it doesn't distort the CPU figure), alongside the whole-machine count.

The Windows tests need Windows, with PowerShell 7, Git, Python 3 and [psmux](https://github.com/psmux/psmux)
on `PATH`. The view's also need `python -m pip install windows-curses`, and are skipped without it. From the top of the repo:

```powershell
python -B -m unittest discover -s tests/windows -t . -v    # about an hour
python -B -m unittest tests.windows.test_windows_runner.Runner.test_resume_continues
python -B -m unittest tests.test_claims tests.test_lint tests.test_agents tests.test_steer    # about 24 minutes
python -B -m unittest tests.test_landing tests.test_life tests.test_habits                 # about 35 minutes
python -B -m unittest tests.test_pilot                                                     # about 30 minutes
python -B -m unittest tests.test_handoff                                                   # about 30 minutes
python -B -m unittest tests.test_doctor tests.test_plan tests.test_goals                   # about 12 minutes
python -B -m unittest tests.test_status tests.test_ui                                      # a few minutes
python -B tests/windows/stress.py                          # four agents at once, about 8 minutes
```

They use a fake omp and a fake Task Scheduler in a temporary home, with psmux data of their own. GitHub runs
`tests/windows`, `tests.test_claims`, `tests.test_lint`, `tests.test_goals`, `tests.test_plan`, `tests.test_status` and `tests.test_ui` on every pull request that touches the files of the Windows
version (`.github/workflows/windows.yml`). The other shared tests take 5 to 30 minutes each: run them by hand on a Windows machine
before you merge a change to `autoteam/`. They need its desktop session, as Task Scheduler and psmux behave
differently over ssh. Several can run side by side, but `tests.windows.test_pilot` has to run alone: it fails if anybody opens a terminal meanwhile.

A test of something that only Linux has is marked `@linux("why")` in the shared tests, and `tests/windows/test_team.py` tests what
that leaves open. A test puts a program of its own before the real one with `Env.wrap` on both systems, and `asks` gives the pattern for what the program asks of
systemd or of Task Scheduler.

## Editing the scripts while runs are live

The runners execute their scripts continuously, and bash reads a script as it runs. Never edit a `.sh` file in
place while it may be running: write a copy, check it with `bash -n`, and `mv` it over the original.

The agents start the team commands all the time, and each start reads `autoteam/` and the `team-*.py` files it
needs. They belong together: put a new version of all of them in place in one quick step, not file by file.

A running team pilot keeps its old code until `systemctl --user restart auto-team-pilot@<repo>` (on Windows until its `pythonw` is ended in Task Manager); don't restart it
while it is planning, because that kills the planner. `architect` and `architect --resume` restart it themselves.
An open view keeps its old updater, while its keys and buttons run the new code. Closing the view and opening it again
doesn't change that: "Close view" only detaches, and the view and its updater go on. End it, then open it again:
`tmux -L auto-team-view-<name> kill-server`, then `auto-team.sh view <repo>` (on Windows `psmux -L auto-team-view-<name> kill-server`, with the name in small letters). That ends only the view, not the agents.
