# Auto-OMP

Run coding agents unattended, 24/7, on one goal per project. systemd supervises them, so they survive
crashes, logouts and reboots.

| Script | What it runs |
| --- | --- |
| `auto-team.sh` | A team of omp agents on one repo: a tester/integrator plus 3 coders (the main setup) |
| `auto-omp.sh` | A single omp (oh-my-pi) agent in goal mode |
| `auto-claude.sh` | A single Claude Code agent with `/goal`, on the OpenScale plan |
| `auto-plan.sh` | A one-shot planner that writes the next cycle's goal and backlog |
| `agent-budget.sh` | Shared helper that keeps every run inside the 4-agent plan limit |

All of them are bash scripts with no install step: run them from this directory.

## Setup (already done on this machine)

### omp

- **Models:** everything runs on `openscale/deepseek/deepseek-v4.1-flash`, which is unlimited on the
  OpenScale plan: the agents, omp's roles (`modelRoles` in `~/.omp/agent/config.yml`), the steerer advisor
  and the planner. Mistral no longer allows third-party harnesses, so nothing uses it.
- **Advisors** (`~/.omp/agent/WATCHDOG.yml`): only the `steerer`. It runs after the main agent's turn
  ends, checks the work against the goal and raises the next step, so it never adds a request alongside
  a running turn. The per-turn GLM `architect` advisor was removed with Mistral; review now comes from
  the steerer, the coders' pre-reviews and the tester's gates.
- omp reads its config only at startup, so restart the runs after changing it.

### Claude Code (for `auto-claude.sh`)

- **Profile:** `~/.claude-openscale/` is a separate Claude Code profile (`CLAUDE_CONFIG_DIR`), so your normal
  `claude` keeps using your Claude subscription. Run it interactively with `claude-os` (`~/.local/bin/claude-os`).
- **Models** (`~/.claude-openscale/settings.json`, all via `https://api.openscale.so/anthropic`):
  - main work, subagents, background tasks and the `/goal` evaluator: `deepseek/deepseek-v4.1-flash`
  - plan mode (`model: opusplan`) and the `architect` subagent: `z-ai/glm-5.3-flash`
- **Limits:** at most 3 subagents at once (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=3`) and no nested
  subagents (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`), so main agent + 3 = 4.
- **Plugins:** superpowers, code-review, feature-dev, code-simplifier, commit-commands, pr-review-toolkit,
  hookify, frontend-design, playwright. **MCP:** context7.
- **Architect subagent:** `~/.claude-openscale/agents/architect.md` (GLM, read-only) plans before features and
  reviews after them.

## Agent budget

The OpenScale plan runs at most 4 requests at once, and it queues any extra calls on its side.
Before starting, every runner checks that the live runs fit in `AUTO_AGENT_BUDGET` (default 4):

- an `auto-claude.sh` run counts as 4 (main agent + 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per worker, so tester + 3 coders = 4

A run counts while its tmux session is up and it isn't marked done.

## Teams: `auto-team.sh`

A team puts all 4 slots on one repo at once.

```bash
./auto-team.sh start  ~/Documents/Projects/BrowserScope @GOAL.md   # tester + 3 coders (optional 3rd arg: coders)
./auto-team.sh status ~/Documents/Projects/BrowserScope            # agents, claims, review queue, recent log
./auto-team.sh view   ~/Documents/Projects/BrowserScope            # all four: coders left, tester right
./auto-team.sh attach ~/Documents/Projects/BrowserScope coder2     # one agent (or: tester)
./auto-team.sh stop   ~/Documents/Projects/BrowserScope            # stops the agents and the autopilot
./auto-team.sh resume ~/Documents/Projects/BrowserScope
```

### Roles

- **Tester/integrator:** works in the main checkout (branch `main`) and is the only agent that runs the
  container stack, edits the backlog, progress and blockers files, tags milestones and pushes. It also
  does the backlog items tagged `[tester]`, plus stack work that needs hands-on debugging against the
  running stack.
- **Coders (default 3):** each works in a worktree next to the repo (`BrowserScope-coder1`, and so on).
  A coder claims an item and implements it on `team/<item>`, branched fresh from main. It runs
  unit-level checks only (`make test`, no containers, so nothing clashes with the tester's stack), then
  submits it. That includes `[stack]` items: the coder writes the code and the live tests, and its submit
  note lists the exact live checks, which the tester runs in its batch gate. Rejected items come back
  through its inbox.
- **CI belongs to the coders.** GitHub Actions fixes need no containers: a coder reads the failed run
  with `gh`, fixes it, pushes only its own `team/<item>` branch, runs the workflow on it with
  `gh workflow run <workflow> --ref team/<item>`, deletes the remote branch once it passes and submits
  with the run URL. The tester doesn't debug CI; it notes failing runs on main in the progress file and
  keeps gating.
- **Coders become reviewers** when nothing is left to claim. `review` hands one the oldest queued item that
  isn't its own. The coder rebases it onto main on a `review/<item>` branch and resolves conflicts. It
  gets `make test` green, checks the item against its acceptance criterion and fixes small problems.
  It then marks the item `reviewed` (or rejects it to its author). A coder stops only when there is
  nothing to claim, nothing to review and its inbox is empty.

### Batch gating

The live gates (image build, stack, integration, isolation, browser checks) are slow, so the tester runs
them once per batch rather than once per item:

1. `git switch -C team/batch main`, then merge up to about 12 queued items, oldest first (up to about
   25 when more than 20 are queued, reviewed ones first, since one gate run then covers twice the work). Reviewed
   items get a skim; the rest get a full review. It runs `make test` along the way and rejects any
   item that breaks it.
2. Run the full live gates once on `team/batch`.
3. If they pass: fast-forward main to `team/batch`, record the evidence in the progress and backlog files,
   push, `accept` each item and delete its `team/` and `review/` branches. main only ever moves to
   gated commits, because the coders branch from it.
4. If they fail: find the culprit (rebuild without it, or bisect), reject it with the evidence and gate
   the rest again.

### Tester-only items

The planner tags items only the tester may do with `[tester]`: mainly editing the blockers, progress or
backlog files, tagging or releasing. Coders skip them, and `claim` refuses them to coders. It checks the
newest `docs/goals/cycle-*/BACKLOG.md` on main. Without the tag, a coder could claim such an item and
then never be able to finish it, and the cycle would never end.

### How it runs

- Each worker is an `auto-omp.sh` run (its own systemd service and tmux server) with
  `AUTO_OMP_AGENTS=1`. Subagents are off: `--config ~/.omp/auto-team/no-subagents.yml` sets
  `task.maxRecursionDepth: 0`, which removes omp's `task` tool, so the team is exactly 4 agents.
- Starting a team stops a solo run on the same repo; the tester picks up any uncommitted work.
- Each worker's goal is a role prompt followed by your goal. They are written to `~/.omp/auto-team/<repo>/`
  (`tester.md`, `coderN.md`, `goal.md`). The team's settings are in `~/.omp/auto-team/<repo>.team`.
- Coordination state (claims, review queue, review locks, inboxes, event log) lives in
  `.git/auto-team/`, shared by every worktree. The agents call these subcommands themselves:

  | Command | Used by | Does |
  | --- | --- | --- |
  | `claim <item>` / `release <item>` / `claims` | everyone | take, give back or list items |
  | `submit <item> "<note>"` | coders | queue a branch for the tester (must be `team/<item>`, ahead of main) |
  | `queue` / `next` | tester | list the review queue / show the oldest entry |
  | `accept <item>` / `reject <item> "<why>"` | tester, reviewers | close an item / send it back to its author |
  | `review` / `reviewed <item> "<notes>"` | idle coders | pre-review a queued item on `review/<item>` |
  | `inbox` | coders | rejected items to fix |

  The full log is `.git/auto-team/log`.
- `view` opens one tmux window on its own server (prefix **Ctrl-a**, mouse on). The three coders are
  stacked on the left and the tester runs full height on the right. Each pane is a live attachment to
  that agent's session: click a pane to type into it. Detach the whole view with **Ctrl-a d**. Ctrl-b
  keys go to the agent's own tmux, so Ctrl-b d detaches only that pane, and it reattaches after a few
  seconds.

## Autopilot: the next cycle starts by itself

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It reads the repo (docs,
progress, backlog and blockers files, git log, the previous goal) and commits two files:

- `docs/goals/cycle-N/GOAL.md`: the mission, the loop, the gates, a milestone tag every 10 items and
  the Definition of Done
- `docs/goals/cycle-N/BACKLOG.md`: 30 to 60 prioritised items in the form
  `- [ ] cN-NNN (<area>, S|M|L): <title> — <acceptance criterion>`. `[stack]` marks items that need
  containers or a browser, and `[tester]` marks items only the tester may do.

With omp it plans with DeepSeek (`AUTO_PLAN_OMP_MODEL`); set `AUTO_PLAN_OMP_FALLBACK` to try a second model if that fails.
It fails if the backlog has fewer than 10 open items.

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes, from 10
  minutes after the team starts, it reads each agent's goal state from omp's session file
  (`auto-omp.sh goal-state <dir>`). It runs the handover once the tester has completed its goal and
  either every coder has too, or the board (claims, queue, fresh review locks, inboxes) has stayed empty
  for 10 minutes. The second case stops a coder that keeps its goal open with nothing left to do from
  blocking the next cycle. The handover:
  1. stop the team and archive the old claims, queue and inboxes
  2. put the checkouts back on main
  3. plan the next cycle and restart the team on it

  If planning fails, it tries again 20 minutes later. Log: `~/.omp/auto-team/<repo>/pilot.log`.
  `stop` turns the pilot off and `resume` turns it back on. Disable it with `AUTO_TEAM_AUTOPLAN=0`, or
  cap it with `AUTO_TEAM_MAX_CYCLES=N`.
- **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
  queued, it plans with DeepSeek (`AUTO_PLAN_CLAUDE_MODEL`, default `sonnet`). It then queues a short
  goal pointing at the new plan, which keeps it under the `/goal` length limit. Cap it with
  `AUTO_CLAUDE_MAX_CYCLES=N`.

Each cycle builds on the last, so check in now and then: the planner picks the work, and nobody reviews
its choices.

## Solo omp: `auto-omp.sh`

```bash
./auto-omp.sh start  ~/code/my-app @goal.md   # or a goal string
./auto-omp.sh attach ~/code/my-app            # the live omp session (detach: Ctrl-b d)
./auto-omp.sh status ~/code/my-app            # service status and recent log
./auto-omp.sh goal-state ~/code/my-app        # active | paused | complete | none
./auto-omp.sh stop   ~/code/my-app            # stop, and don't restart at boot
./auto-omp.sh resume ~/code/my-app
./auto-omp.sh list
```

- Each run is a systemd user service, `auto-omp@<project>.service`, running omp in goal mode in its own
  tmux server (`tmux -L auto-omp-<project>`). The first launch sends the goal. Every later launch (crash,
  reboot, `resume`) runs `omp --continue`, so the same session carries on.
- omp exiting cleanly with its goal complete marks the run done: it won't restart at boot until you
  `start` or `resume` it. A clean exit while the goal is still active or paused restarts like a crash,
  because omp has been seen closing its session mid-goal. To end a run on purpose, use `stop`; quitting
  omp by hand just restarts it.
- **Watchdog**, checked every minute:
  - **Paused goals:** omp pauses a goal whenever it is stopped, and `--continue` keeps it paused. The
    watchdog types `/goal resume`, so a run always picks up where it left off. Pausing by hand while
    attached therefore doesn't stick; stop the run instead.
  - **Stalls:** omp's goal mode can sit idle with the goal still active, because its auto-continue tick is
    dropped while an agent-end advisor is running. After `AUTO_OMP_IDLE_MINUTES` (default 10) of
    idleness with an active goal, the watchdog types a nudge.
- State and logs live in `~/.omp/auto-omp/`.

Overrides: `AUTO_OMP_AGENTS` (default 4), `AUTO_OMP_CONFIG` (extra omp config overlay),
`AUTO_OMP_IDLE_MINUTES` (default 10), `AUTO_OMP_APPROVAL_MODE` (default `yolo`), `AUTO_OMP_RESTART_DELAY`
(default 30), `AUTO_OMP_LOG_DIR`, `AUTO_OMP_BIN`.

## Solo Claude Code: `auto-claude.sh`

```bash
./auto-claude.sh start  ~/code/my-app "Build out the app described in SPEC.md"
./auto-claude.sh start  ~/code/my-app @goal.md       # goal from a file
./auto-claude.sh attach ~/code/my-app                # the live Claude session (detach: Ctrl-b d)
./auto-claude.sh steer  ~/code/my-app "Use SQLite, not Postgres"   # type a message into it
./auto-claude.sh queue  ~/code/my-app @next-goal.md  # run this goal once the current one is met
./auto-claude.sh status ~/code/my-app                # service, goal state, supervisor log
./auto-claude.sh stop   ~/code/my-app                # stop, and don't restart at boot
./auto-claude.sh resume ~/code/my-app
./auto-claude.sh list
```

- Each run is a systemd user service, `auto-claude@<project>.service`. It starts an interactive Claude
  Code session in its own tmux server (`tmux -L auto-claude-<project>`), with all permissions bypassed.
  The first message is `/goal <your goal>`.
- When attached, you're in the real session: watch it, type to it, or interrupt it with Esc. Detach with
  **Ctrl-b d**. Typing `/exit` quits Claude and stops the supervisor until you `resume`.
- `/goal` keeps Claude working until its evaluator (DeepSeek) judges the goal met. The runner adds the
  condition "implemented, tested, and the architect's latest review found no important issues", and tells
  Claude to consult the architect and commit after milestones.
- Every run has a fixed session id. After a crash (30 s delay), a reboot or a `resume`, it reopens that
  same conversation with `--resume <id>` and re-arms the goal if it isn't met yet.
- A watcher reads the transcript. Once the goal is met, the next queued goal (if any) is sent as a new
  `/goal` in the same session. With an empty queue the run is marked done: the session stays open to
  attach to, but it won't be relaunched at boot. Queuing onto a finished run resumes it straight away.
- **A goal with an end point stops at that end point.** To keep a run busy 24/7, queue follow-up goals,
  turn on the autopilot, or make the goal open-ended (e.g. "work through docs/BACKLOG.md until it is empty").
- Idle watchdog: if the goal is unmet but the session has sat idle for 15 minutes (last message is a
  finished reply, no tool running), the runner types a "continue" nudge into it.
- `/goal` conditions are limited to 4000 characters, the runner's suffix included; `start` and `queue`
  refuse longer goals. Put long specs in a file in the project and point the goal at it.
- The runner pre-trusts the project and skips onboarding in the profile, so no dialog can block an
  unattended start.
- State, goal and the supervisor log live in `~/.claude-openscale/auto-claude/`.

Overrides: `AUTO_CLAUDE_PERMISSION_MODE` (default `bypassPermissions`), `AUTO_CLAUDE_RESTART_DELAY`
(default `30`), `AUTO_CLAUDE_IDLE_MINUTES` (default `15`), `AUTO_CLAUDE_PROFILE`, `AUTO_CLAUDE_STATE_DIR`,
`AUTO_CLAUDE_BIN`.

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with a
  remote.
- The agents commit with your global git identity (`git config --global user.name/user.email`).
- DeepSeek has mistyped long absolute paths in testing. Keep project paths short and check the work
  occasionally.
- Anthropic doesn't support routing Claude Code to non-Claude models. Tool calling and thinking behaviour
  depend on OpenScale.
