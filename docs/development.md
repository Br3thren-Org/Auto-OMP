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
| `tests/compare.py` | Runs the same team commands with two checkouts and shows where they behave differently |

## The Windows version

`auto-omp.ps1` does on Windows what `auto-omp.sh` does on Linux. A change to one of these files needs the
same change in the other:

| Linux | Windows |
| --- | --- |
| `auto-omp.sh` | `auto-omp.ps1` |
| `agent-budget.sh` | `agent-budget.ps1` |
| `guard/` | `guard/windows/`: each refusal twice, for Git's `sh` and as `.cmd` for cmd and PowerShell |
| `tests/test_runner.py`, `tests/test_habits.py` | `tests/windows/` |

Both use the same `omp_session.py`, `remind.ts`, `remind-card.md` and `strict-lookups.yml`. The other
scripts have no Windows version.

## Tests and benchmark

```bash
python3 -B -m unittest discover tests          # about 21 minutes; needs git and tmux
python3 -B tests/bench.py                      # this checkout
git worktree add /tmp/base 22a2a01             # the commit to compare with
python3 -B tests/bench.py --scripts /tmp/base --trials 3 team
OLD_TEAM=/tmp/base/auto-team.sh python3 -B -m unittest tests.test_landing tests.test_agents
```

With `OLD_TEAM`, the tests that run two team commands at once run one of them from that older checkout: both
have to work on one team while a new version goes live.

Both use a fake omp (`tests/fakes/omp`) and a fake `systemctl` in a temporary HOME, with their own tmux
sockets: no network, no charges, and nothing outside that directory is touched. The benchmark's numbers
measure the orchestration only; they say nothing about how fast or good a real model is. The tests that
draw pages need Chromium or Chrome and are skipped without one. `ui` also reports
the view updater's steady-state process starts when `strace` is available (traced separately with
`--seccomp-bpf`, so it doesn't distort the CPU figure), alongside the whole-machine count.

Don't run the team tests, the benchmark or `tests/compare.py` from inside an omp session: some team
commands end the topmost omp above the shell that calls them, so the tests would end the very session
that runs them.

The Windows tests need Windows, with PowerShell 7, Git, Python 3 and [psmux](https://github.com/psmux/psmux)
on `PATH`. From the top of the repo:

```powershell
python -B -m unittest discover -s tests/windows -t . -v    # about 11 minutes
python -B -m unittest tests.windows.test_windows_runner.Runner.test_resume_continues
```

They use a fake omp and a fake Task Scheduler in a temporary home, with psmux data of their own. GitHub runs
them on every pull request that touches the files of the Windows version (`.github/workflows/windows.yml`).

## Editing the scripts while runs are live

The runners execute their scripts continuously, and bash reads a script as it runs. Never edit a `.sh` file in
place while it may be running: write a copy, check it with `bash -n`, and `mv` it over the original.

The agents start the team commands all the time, and each start reads `autoteam/` and the `team-*.py` files it
needs. They belong together: put a new version of all of them in place in one quick step, not file by file.

A running team pilot keeps its old code until `systemctl --user restart auto-team-pilot@<repo>`; don't restart it
while it is planning, because that kills the planner. `architect` and `architect --resume` restart it themselves.
An open view keeps its old updater, while its keys and buttons run the new code. Closing the view and opening it again
doesn't change that: "Close view" only detaches, and the view and its updater go on. End it, then open it again:
`tmux -L auto-team-view-<name> kill-server`, then `auto-team.sh view <repo>`. That ends only the view, not the agents.
