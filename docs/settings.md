# All settings

- [In the roster](#in-the-roster): how a team works
- [In the environment](#in-the-environment): how the scripts run
- [On Windows](#on-windows): what is different there
- [In omp and Claude Code](models.md): the models themselves

## In the roster

Optional lines of a [roster file](teams.md#the-roster), one setting per line. Of a setting given twice the last
line counts, except `@render-paths` and `@protect`, whose lines add up. A running team keeps its own copy
of the roster, in `~/.omp/auto-team/<repo>/roster`; use a changed file with your next `start`.

**Gates and landing** ([How work lands](landing.md))

| Setting | Does | Default |
| --- | --- | --- |
| `@fast-gate <command>` | the fast lane's gate | `make test` |
| `@gate-retries N` | reruns of a failed fast gate before it counts as failed | 1 |
| `@gate-timeout N` | ends a fast gate, and a page check, that runs longer than N minutes and counts it as failed (a page check as "could not run") | 0: no limit |
| `@land-max N` | the most reviewed fast-lane items `T land` gates together | 6 |
| `@batch-cap N` | minutes the integrator's live batch may stay open | 60 |

**Work and sessions** ([Teams](teams.md))

| Setting | Does | Default |
| --- | --- | --- |
| `@needs <program>...` | the programs the agents need on `PATH`, e.g. `@needs uv node docker`. `doctor` and `start` fail when one is missing, instead of every agent installing its own copy | none |
| `@area-cap N` | at most N items of one area in progress at once, which keeps agents from colliding in the same module. Submitted items no longer count | no limit |
| `@context-cap N` | compacts an agent's context above N tokens; 0 leaves it to omp | 150000 |
| `@fresh off` | one long session per agent instead of a fresh one per item | on |

**Models and advisors** ([Models](models.md))

| Setting | Does | Default |
| --- | --- | --- |
| `@model <tier> <provider/model>` | what `fast`, `balanced` and `strong` mean | none |
| `@route <who> <tier or model>` | who gets which: a name, a kind, `*`, `planner`, `architect` or an item rule | omp's default model |
| `@fallback <tier> <provider/model>` | the model to use if the tier's isn't available | none: the agent fails |
| `@escalate-after N` | rejections of an item before it is reworked on `strong`; 0 turns it off | 1 |
| `@advisor <kind or *> <model or off>` | a second model that guides these agents | the `steerer` only |
| `@advisor-every N` | the guide reviews every Nth turn | 3 |

**Checks of your own**

| Setting | Does | Default |
| --- | --- | --- |
| `@handoff-check <command>` | has to pass on an [architect's work](architect.md) before the team starts | none |
| `@handoff-repairs N` | how often the architect is sent back | 2 |
| `@render <command>` | the [page check](page-check.md) at every landing | off |
| `@render-paths <path>...` | runs it only for landings that change these | every landing |
| `@protect <path>...` | files only you may change | none |

**Tool habits** ([Keeping tool habits](tool-habits.md))

| Setting | Does | Default |
| --- | --- | --- |
| `@remind general` or `@remind <file>` | a reminder card in the goal that comes back while the agent works | off |
| `@remind-every N` | how often, in tool results | 15 |
| `@lookups strict` | refuses `cat`, `grep`, `find` and the like in the shell in favour of omp's tools | off |

## In the environment

**When you start.** These are read by the command you type and kept with the run, so they go in front of
it: `AUTO_OMP_MODEL=openscale/deepseek/deepseek-v4.1-flash ./auto-omp.sh start ...`

| `auto-omp.sh start` | Does | Default |
| --- | --- | --- |
| `AUTO_OMP_MODEL` | the model, as `provider/model`. A team takes its models from the [roster](#in-the-roster) instead | omp's |
| `AUTO_OMP_AGENTS` | how many agents the run counts as in the [agent budget](models.md#agent-budget) | 4 |
| `AUTO_OMP_CONFIG` | an extra omp config overlay | none |
| `AUTO_OMP_REMIND`, `AUTO_OMP_REMIND_EVERY` | the [reminder card](tool-habits.md) and how often it comes back | off, 15 |
| `AUTO_OMP_LOOKUPS` | `strict` for [strict lookups](tool-habits.md) | off |
| `AUTO_OMP_APPROVAL_MODE` | omp's approval mode | `yolo` |
| `AUTO_OMP_ALLOW_SUDO` | 1 lets the agent use `sudo` | 0 |
| `AUTO_OMP_IDLE_MINUTES` | idle time before the watchdog nudges | 10 |
| `AUTO_OMP_WATCH_SECONDS` | how often the watchdog looks | 60 |
| `AUTO_OMP_RESTART_DELAY` | seconds before a crashed omp is started again | 30 |
| `AUTO_OMP_MAX_RESTARTS` | quick exits in a row before the run is marked FAILED; 0: no limit | 10 |
| `AUTO_OMP_BIN` | the omp program | `omp` on `PATH` |

A team's agents take the watchdog, restart, approval and sudo settings from the `auto-team.sh start` that
starts them. The autopilot's later starts don't have your shell, so for a team set these as described under
"For the services".

| `auto-team.sh start` and `architect` | Does | Default |
| --- | --- | --- |
| `AUTO_TEAM_AUTOPLAN` | 0 turns the [autopilot](autopilot.md) off for this team | 1 |
| `AUTO_TEAM_MAX_CYCLES` | the most cycles the autopilot plans, a whole number; 0: no limit | 0 |
| `AUTO_TEAM_PREFLIGHT` | 0 starts without the [checks](doctor.md) | 1 |

The autopilot's two settings are kept across restarts of the team until you give another value.

| `auto-claude.sh start` | Does | Default |
| --- | --- | --- |
| `AUTO_CLAUDE_AUTOPLAN` | 1 plans the next goal when one is met | 0 |
| `AUTO_CLAUDE_MAX_CYCLES` | the most goals it plans; 0: no limit | 0 |
| `AUTO_CLAUDE_PERMISSION_MODE` | Claude Code's permission mode | `bypassPermissions` |
| `AUTO_CLAUDE_IDLE_MINUTES` | idle time before it types "continue" | 15 |
| `AUTO_CLAUDE_RESTART_DELAY` | seconds before a crashed session is started again | 30 |
| `AUTO_CLAUDE_BIN` | the Claude Code program | `claude` on `PATH` |

**For the services.** These are read inside the systemd services too, by the agents, the autopilot or the
planner, and a service gets nothing from your shell. Set them for all of them, then restart the runs:

```bash
systemctl --user set-environment AUTO_TEAM_HEAVY_SLOTS=4            # until you log out for good or reboot
mkdir -p ~/.config/environment.d
echo 'AUTO_TEAM_HEAVY_SLOTS=4' >>~/.config/environment.d/auto-omp.conf   # from the next boot on
```

For the ones marked "shell too", also `export` the same value in your shell: the commands you type read them
as well, and would otherwise look in another place, or count and limit differently, than the runs.

| Variable | Does | Default |
| --- | --- | --- |
| `AUTO_TEAM_HEAVY_SLOTS` | how many `T heavy` commands run at once | a quarter of the CPU cores, at least 2 |
| `AUTO_TEAM_HEAVY_CPU` | the most CPU all heavy commands get together, in percent of one core; shell too | 70% of the machine |
| `AUTO_TEAM_WAIT` | the longest `T wait` waits, in seconds | 300 |
| `AUTO_TEAM_FRESH` | 0 is `@fresh off` for every team | 1 |
| `AUTO_TEAM_PILOT_HELD` | how long a `start`, `resume` or `architect` of yours may hold the [autopilot](autopilot.md#the-handover) up before it says so, in seconds | 300 |
| `AUTO_PLAN_OMP_MODEL`, `AUTO_PLAN_OMP_FALLBACK` | the [planner's](models.md#planner) model with omp, and a second one if it fails | the roster's, else omp's |
| `AUTO_PLAN_CLAUDE_MODEL` | the planner's model with Claude | `sonnet` |
| `AUTO_AGENT_BUDGET` | the [agent budget](models.md#agent-budget), over the number `budget N` wrote; shell too | 4 |
| `AUTO_OMP_LOG_DIR` | where omp runs keep state and logs; shell too | `~/.omp/auto-omp` |
| `AUTO_TEAM_HOME` | where teams keep theirs, as a full path; shell too | `~/.omp/auto-team` |
| `AUTO_CLAUDE_PROFILE`, `AUTO_CLAUDE_STATE_DIR` | Claude Code's profile, and the runs' state; shell too | `~/.claude-auto`, `<profile>/auto-claude` |

`AUTO_TEAM_CHROME` names the page check's browser. Put it in the roster's `@render` line
([which browser](page-check.md#turning-it-on)).

## On Windows

**One agent.** [`auto-omp.ps1`](windows.md) takes every variable in the table of `auto-omp.sh start`, with the same
defaults, and `AUTO_AGENT_BUDGET` and `AUTO_OMP_LOG_DIR`. Set them in the window before the command:

```powershell
$env:AUTO_OMP_MODEL = 'provider/model'
```

- `AUTO_OMP_ALLOW_SUDO` is about `sudo`, `gsudo` and `runas` there.
- `AUTO_AGENT_BUDGET` and `AUTO_OMP_LOG_DIR` are not kept with the run. Set them the same in every window
  you use, or put the budget in the file `~\.config\auto-omp\budget`. Two runs need
  different names even with different `AUTO_OMP_LOG_DIR` folders, because the task is named after the run.
- An API key set with `$env:` does not reach the run ([what does](windows.md#settings)).
- There are no Claude Code runs, so none of the variables that begin with `AUTO_CLAUDE_`, nor `AUTO_PLAN_CLAUDE_MODEL`.

**Teams** ([guide](windows.md#a-team-of-agents)) take the same roster lines, except:

| Setting | On Windows |
| --- | --- |
| `@fast-gate` | has to be there, as Windows has no `make`: for example `@fast-gate python -m unittest`. Git's bash runs it |
| `@render`, `@render-paths`, `AUTO_TEAM_CHROME` | no page check: `doctor` and `start` refuse a roster with an `@render` line |
| `@gate-timeout` | ends the gate at once, without 30 seconds to clean up |
| `AUTO_TEAM_HEAVY_CPU` | does nothing: heavy commands run at low priority, without a common limit |

Set what belongs to `auto-team.ps1 start` and `architect` in the window before the command. The autopilot's two are kept with the team:

```powershell
$env:AUTO_TEAM_MAX_CYCLES = '2'
```

What is listed under "For the services" is read by the agents and the autopilot, which Task Scheduler starts. They get nothing
from your window. Set it for your account, then `stop` and `resume` the team. Windows that you open from then on have it too:

```powershell
[Environment]::SetEnvironmentVariable('AUTO_TEAM_HEAVY_SLOTS', '4', 'User')
```
