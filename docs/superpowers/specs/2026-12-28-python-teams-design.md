# Teams in Python, for Linux and Windows

Status: steps 1 to 5 of six are merged and live on dev-box (#28, #30, #32, #34, #36). Step 6 comes in three parts: the first is merged (#38), the second is planned. The operator chose Python for both systems over a second version in PowerShell and
over Go. A trial of what is new on Windows has passed; its results are at the end.

## Problem

`auto-team.sh` is 3,450 lines of bash on top of systemd, tmux, `flock` and `/proc`. Windows has none of these, so
teams run on Linux only. A second version for Windows would mean making every fix twice.

## Goal

One team program in Python that runs on Linux and on Windows. On Linux nothing changes for whoever uses it: the same
commands, roster, files and messages. On Windows a team of 4 agents works through a backlog from `start` to the end of
the cycle.

It is done when:

1. on Linux the tests of the team commands pass against the Python program, `auto-team.sh` contains no logic any more,
   and `tests/bench.py` is no worse than before by more than a tenth;
2. on Windows a real team of 4 agents (integrator, two builders, gatekeeper) finishes a cycle: every item reviewed by
   another agent, landed once, one rejection worked off, one agent killed and the machine restarted on the way;
3. somebody who follows only `docs/windows.md` gets there from a clean Windows.

## Decisions

- **Python, standard library only,** 3.10 or later. The eight `team-*.py` helpers and `omp_session.py`, about 4,900
  lines, stay and are used directly instead of through a process each time. One exception on Windows: the live view
  needs `curses`, which Python for Windows lacks. The package `windows-curses` provides it, and only `view` asks for it.
- **`auto-team.sh` stays the command** on Linux, and the path agents call. It becomes a few lines that start the
  Python program. Windows gets `auto-team.ps1` for people, and agents call Python directly
  (`python <Auto-OMP>/autoteam`), because starting PowerShell takes 0.4 s each time. omp has a bash of its own on
  Windows, so an agent's commands look the same on both systems.
- **The files stay as they are:** `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats. So
  bash and Python can work on one team at the same time while the move goes on, and the helpers need no change.
- **The solo runners stay:** `auto-omp.sh` and `auto-omp.ps1` start and stop each agent, as today.
- **`auto-claude.sh` and `auto-plan.sh`:** the first is not touched. The planner is part of the autopilot, so its logic
  moves too.

## Structure

A package `autoteam/` beside the scripts. Each module has one job, and only `system/` knows which system it is on.

| Module | Job |
| --- | --- |
| `cli.py`, `help.txt` | the commands and their arguments, the help text |
| `roster.py` | reads and checks the roster and its settings |
| `board.py` | claims, queue, rejects, inboxes, team log: the files under `.git/auto-team` |
| `gitrepo.py` | every git call: worktrees, merges, moving `main`, pushing |
| `gates.py` | the fast gate, the page check and `@protect`, for landings and the doctor |
| `landing.py` | `land`, `land-batch`, reruns, finding the item at fault |
| `steering.py` | `add`, `wontfix`, `land-commit`: the operator's changes to main |
| `heavy.py` | the CPU slots and running a command so that nothing of it stays behind |
| `goals.py` | what agents, their advisors and the architect are told: goals, rules |
| `texts.py` | small pieces of messages: quoting, lists, durations |
| `budget.py` | the agent budget and the runs that count against it |
| `life.py` | `start`, `stop`, `resume`, `cancel`, `retry`, worktrees, advisors, routes, fresh sessions |
| `architect.py` | the `architect` command and the architect's run |
| `planner.py` | the planner behind `auto-plan.sh`, with its prompt |
| `batch.py` | the integrator's batch cap: the git hook, and what the autopilot does about a batch over it |
| `pilot.py` | the autopilot: watching, the handover to the next cycle, the checks of the architect's work |
| `doctor.py` | the checks before a start |
| `status.py` | what is printed once: `status`, `list`, `logs`, `report`, `rate`, and `attach` |
| `view.py` | the live view's windows, grid, keys and buttons, and what keeps it current |
| `system/linux.py`, `system/windows.py` | the same functions for each system, below |

| `system` offers | Linux | Windows |
| --- | --- | --- |
| a lock that ends with its process | `fcntl.flock` | `msvcrt.locking` |
| run a command and end all it started | a systemd scope in the heavy slice | a job object |
| keep the autopilot running | a systemd user service | a Task Scheduler task that is started each minute and has no second instance |
| start and stop an agent | `auto-omp.sh` | `auto-omp.ps1` |
| terminal sessions | `tmux` | `psmux` |
| the shell for `@fast-gate` and other roster commands | `bash` | Git's `bash.exe`, by its full path: a bare `bash` can be WSL's |
| replace a file others may be reading | rename | rename, tried again for up to a second |

Locks by `flock(1)` in bash and `fcntl.flock` in Python are the same lock, so both can share a team during the move.

## The move, in six steps

Each step is a pull request of its own, built and reviewed on its own, and leaves a working program. A command that
has moved is passed on by `auto-team.sh` to Python; the rest stays in bash until its step.

| Step | What moves | Proven by |
| --- | --- | --- |
| 1 | the package, `system/linux.py`, roster, board, and what agents call most: `todo claim release claims mine inbox tell wait queue next submit accept reject review reviewed audit audited` | `test_claims`, `test_team` |
| 2 | landing: `heavy land land-batch land-commit`, the gates, the page check, `@protect`, `add`, `wontfix` | `test_render_gate`, `test_steer`, `test_team` |
| 3 | `start stop resume cancel retry fresh route advisors budget`, the texts, `doctor` | `test_doctor`, `test_habits`, `test_lint`, `test_team` |
| 4 | the autopilot, the architect, the planner | `test_handoff`, `test_plan`, `test_team` |
| 5 | `view status list logs report rate attach`; the bash goes | `test_ui`, `test_team`, `tests/bench.py` |
| 6 | Windows: `system/windows.py`, `auto-team.ps1`, what `auto-omp.ps1` still lacks for teams (a model router, fresh sessions), the view's substitutions, the guide | the same tests on Windows where they apply, then the real team of 4 |

About 230 tests call the team commands from outside, as an agent or the operator does. They are the contract: a step
may change how a test starts things, not what it expects. Where bash behaviour turns out to be untested and matters, the
test is written against bash first.

### While teams are running

- The live copy is updated only between steps, when the operator says so, and never while its team lands or plans.
- A running team can go on across an update, because agents start the command afresh each time and the files don't
  change. A running autopilot keeps its old code until it is restarted.
- Going back is one `git revert` of a step: the files are the same.

## What is different on Windows

- A team starts when its user logs in, like the single agent, and for the same reasons.
- **The gate:** Windows has no `make`. `start` refuses a team whose `@fast-gate` cannot run and names the line to add,
  for example `@fast-gate python -m unittest`. The agents' texts say `make test` if the gate has it in it, and else name
  the team's own gate, on both systems: a gate can also hold builds and a browser's tests, which are too much for every
  item. A team from a number of coders is refused for the same reason, with the roster to save instead.
- **Heavy commands** wait for a slot and run at low priority, but there is no common CPU limit of 70% as on Linux.
- **Left out:** the page check (`@render`) and the view's system panel. `doctor` and the view say so.
- **The view:** psmux 3.4.0 lacks four things the view uses, and each has another way:

  | Missing | Instead |
  | --- | --- |
  | exact window targets (`view:=grid`) | the window's id |
  | comparisons in formats (`#{e\|>=:...}`) | worked out in Python before the format is set |
  | the hook `session-window-changed` | `after-select-window` |
  | reading back `pane-border-status` | not read back |

- Tried with 4 agents. More should work, but nobody has tried.

## Risks

- **Behaviour that no test covers changes on Linux.** Against it: moving in steps, tests written against bash first, a
  review of every step that compares the two line by line, and small checks with the fake omp on the live copy after each
  update.
- **Two languages at once during the move.** Roster reading exists twice until step 5. No step ends without all moved
  commands working, so the move can stop after any of them.
- **`windows-curses` is made by others.** It follows new Python versions late. Without it everything but `view` works.
- **psmux is young.** Its version is pinned in the tests, and the guide names it.

## The trial

On the Windows 11 VM, 28 December 2026, Python 3.12.10, psmux 3.4.0, omp 19.8.15.

| Question | Result |
| --- | --- |
| Starting Python, PowerShell, git | 52 ms (123 ms with common modules), 417 ms, 72 ms |
| Does a lock end with its holder? | Yes, at once. |
| Does everything a command started end with it? | Yes, with a job object, also inside a scheduled task. |
| Four workers claiming and landing 40 items at once | Twice: 40 merges, none twice, none lost, the repository clean, 20 s. |
| Four idle omps, each in its own psmux | About 1 GB of memory, 4% of one core. Ending one leaves the others alone. |
| The view's grid: tiles that show each agent's own screen | Works, with titles, zoom, exact layouts and mouse bindings, except for the four points above. |
| The overview screen | Works with `windows-curses`, keys included. |
| Replacing a file while somebody reads it | Refused by Windows, so it has to be tried again. |

Not tried: four real agents working at once. The model's request limit was in use by another team.

## Not included

macOS, `auto-claude` on Windows, new team features, and any change to how teams work on Linux.
