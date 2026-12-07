# Auto-OMP

Run coding agents unattended, 24/7, on one goal per project. systemd supervises them, so they survive
crashes, logouts and reboots.

| Script | What it runs |
| --- | --- |
| `auto-team.sh` | A team of omp agents on one repo: a tester/integrator plus N coders (default 3) |
| `auto-omp.sh` | A single omp (oh-my-pi) agent in goal mode |
| `auto-claude.sh` | A single Claude Code agent driven by `/goal` |
| `auto-plan.sh` | A one-shot planner that writes the next cycle's goal and backlog |
| `agent-budget.sh` | Shared helper that keeps every run inside a concurrent-agent limit |

All of them are bash scripts with no install step: clone the repo and run them from its directory.

## Requirements

- Linux with systemd user services. To keep runs alive after you log out, enable lingering once:
  `loginctl enable-linger $USER`.
- `bash`, `git`, `tmux`, and the agent CLI you use: `omp` and/or `claude` on `PATH` (or point
  `AUTO_OMP_BIN` / `AUTO_CLAUDE_BIN` at them).
- For teams: `gh` (authenticated) if your repo uses GitHub Actions, because the coders fix CI with it.
- Projects must be git repositories. A remote is strongly recommended.

The scripts install their own systemd unit templates into `~/.config/systemd/user/` the first time you
start a run.

## Configuring models

Auto-OMP doesn't choose models: each agent uses whatever its CLI is configured with.

### omp

- Set the models in `~/.omp/agent/config.yml` (`modelRoles`, fallback chains, retry settings).
- Advisors (`~/.omp/agent/WATCHDOG.yml`) are optional. If you use them, an agent-end advisor such as a
  "steerer" works best for unattended runs: it reviews the work after each turn and raises the next
  step, without adding requests alongside a running turn.
- omp reads its config only at startup, so restart the runs after changing it.

### Claude Code

- `auto-claude.sh` runs Claude Code under its own profile directory (`CLAUDE_CONFIG_DIR`), so your
  normal `claude` setup is untouched. The default is `~/.claude-auto`; set `AUTO_CLAUDE_PROFILE` to use
  another directory. Create it and give it a `settings.json` before the first start.
- Configure that profile's `settings.json` as you like: API endpoint, models, plugins, MCP servers,
  subagent limits (`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`).
- The runner's goal condition expects an **`architect` subagent** in the profile
  (`<profile>/agents/architect.md`). It plans before features and reviews after them, and the goal is
  only met once its latest review finds no important issues. Create one, or edit `GOAL_SUFFIX` in
  `auto-claude.sh`.

### Planner

- With omp, `auto-plan.sh` uses omp's default model, or `AUTO_PLAN_OMP_MODEL` if it is set. Set
  `AUTO_PLAN_OMP_FALLBACK` to try a second model if the first fails.
- With Claude it uses `AUTO_PLAN_CLAUDE_MODEL` (default `sonnet`) in the same profile as `auto-claude.sh`.

## Agent budget

Many providers cap concurrent requests. Before starting, every runner checks that the live runs fit in
`AUTO_AGENT_BUDGET` (default 4):

- an `auto-claude.sh` run counts as 4 (a main agent plus up to 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per worker, so tester + 3 coders = 4

A run counts while its tmux session is up and it isn't marked done. Set `AUTO_AGENT_BUDGET` to your
provider's limit.

## Teams: `auto-team.sh`

A team puts several omp agents on one repo at once: one tester/integrator and N coders.

```bash
./auto-team.sh start  ~/code/my-app @GOAL.md   # tester + 3 coders (optional 3rd arg: number of coders)
./auto-team.sh status ~/code/my-app            # agents, claims, review queue, recent log
./auto-team.sh view   ~/code/my-app            # every agent in one window: coders left, tester right
./auto-team.sh attach ~/code/my-app coder2     # one agent (or: tester)
./auto-team.sh stop   ~/code/my-app            # stops the agents and the autopilot
./auto-team.sh resume ~/code/my-app
```

### What the team expects from your repo

The role prompts assume a few conventions. Adapt your repo to them, or edit the prompts in
`auto-team.sh`:

- **`make test`** runs the fast checks (lint, types, unit tests) without containers.
- **Slow or live checks** (image builds, a compose stack, integration, browser tests) are run only by
  the tester. Coders are told never to start containers.
- **A backlog file** with item IDs, such as the planner's `docs/goals/cycle-N/BACKLOG.md`, plus
  progress and blockers files that only the tester edits.
- **Branch `main`** is the integration branch.

### Roles

- **Tester/integrator:** works in the main checkout on `main`. It is the only agent that runs the
  container stack, edits the backlog, progress and blockers files, tags milestones and pushes. It also
  does the backlog items tagged `[tester]`, plus stack work that needs hands-on debugging.
- **Coders:** each works in a git worktree next to the repo (`my-app-coder1`, and so on). A coder
  claims an item and implements it on `team/<item>`, branched fresh from main. It runs only the fast
  checks, so nothing clashes with the tester's stack, then submits it. That includes `[stack]` items:
  the coder writes the code and the live tests, and its submit note lists the exact live checks, which
  the tester runs in its batch gate. Rejected items come back through its inbox.
- **CI belongs to the coders.** CI fixes need no local containers: a coder reads the failed run with
  `gh`, fixes it, pushes only its own `team/<item>` branch, runs the workflow on it with
  `gh workflow run <workflow> --ref team/<item>`, deletes the remote branch once it passes and submits
  with the run URL. The tester doesn't debug CI; it notes failing runs on main in the progress file and
  keeps gating.
- **Coders become reviewers** when nothing is left to claim. `review` hands one the oldest queued item
  that isn't its own. The coder rebases it onto main on a `review/<item>` branch, resolves conflicts,
  gets `make test` green, checks the item against its acceptance criterion and fixes small problems.
  It then marks the item `reviewed`, or rejects it to its author. A coder stops only when there is
  nothing to claim, nothing to review and its inbox is empty.

### Batch gating

Live gates are slow, so the tester runs them once per batch rather than once per item:

1. `git switch -C team/batch main`, then merge up to about 12 queued items, oldest first. When more than
   20 are queued it takes up to about 25, reviewed ones first, so one gate run covers more work.
   Reviewed items get a skim and the rest a full review. It runs `make test` along the way and rejects
   any item that breaks it.
2. Run the full live gates once on `team/batch`.
3. If they pass: fast-forward main to `team/batch`, record the evidence in the progress and backlog
   files, push, `accept` each item and delete its `team/` and `review/` branches. main only ever moves
   to gated commits, because the coders branch from it.
4. If they fail: find the culprit (rebuild without it, or bisect), reject it with the evidence and gate
   the rest again.

### Tester-only items

Items only the tester may do are tagged `[tester]` in the backlog: mainly editing the blockers,
progress or backlog files, tagging or releasing. Coders skip them, and `claim` refuses them to coders
(it checks the newest `docs/goals/cycle-*/BACKLOG.md` on main). Without the tag, a coder could claim
such an item and never be able to finish it, and the cycle would never end.

### How it runs

- Each worker is an `auto-omp.sh` run (its own systemd service and tmux server) with
  `AUTO_OMP_AGENTS=1`. Subagents are off: the team passes an overlay config that sets
  `task.maxRecursionDepth: 0`, which removes omp's `task` tool, so the team is exactly 1 + N agents.
- Starting a team stops a solo run on the same repo; the tester picks up any uncommitted work.
- Each worker's goal is a role prompt followed by your goal. They are written to
  `~/.omp/auto-team/<repo>/` (`tester.md`, `coderN.md`, `goal.md`). The team's settings are in
  `~/.omp/auto-team/<repo>.team` (`AUTO_TEAM_HOME` moves both).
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
- `view` opens one tmux window on its own server (prefix **Ctrl-a**, mouse on). The coders are stacked
  on the left and the tester runs full height on the right. Each pane is a live attachment to that
  agent's session: click a pane to type into it. Detach the whole view with **Ctrl-a d**. Ctrl-b keys go
  to the agent's own tmux, so Ctrl-b d detaches only that pane, and it reattaches after a few seconds.

## Autopilot: the next cycle starts by itself

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It reads the repo
(docs, progress, backlog and blockers files, git log, the previous goal) and commits two files:

- `docs/goals/cycle-N/GOAL.md`: the mission, the loop, the gates, a milestone tag every 10 items and
  the Definition of Done
- `docs/goals/cycle-N/BACKLOG.md`: 30 to 60 prioritised items in the form
  `- [ ] cN-NNN (<area>, S|M|L): <title> — <acceptance criterion>`. `[stack]` marks items that need
  containers or a browser, and `[tester]` marks items only the tester may do.

It fails if the backlog has fewer than 10 open items.

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes, from 10
  minutes after the team starts, it reads each agent's goal state from omp's session file
  (`auto-omp.sh goal-state <dir>`). It runs the handover once the tester has completed its goal and
  either every coder has too, or the board (claims, queue, fresh review locks, inboxes) has stayed empty
  for 10 minutes. The second case stops a coder that keeps its goal open with nothing left to do from
  blocking the next cycle. The handover:
  1. stop the team and archive the old claims, queue, review locks and inboxes
  2. put the checkouts back on main
  3. plan the next cycle and restart the team on it

  If planning fails, it tries again 20 minutes later. Log: `~/.omp/auto-team/<repo>/pilot.log`.
  `stop` turns the pilot off and `resume` turns it back on. Disable it with `AUTO_TEAM_AUTOPLAN=0`, or
  cap it with `AUTO_TEAM_MAX_CYCLES=N`.
- **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
  queued, it plans with `AUTO_PLAN_CLAUDE_MODEL`. It then queues a short goal pointing at the new plan,
  which keeps it under the `/goal` length limit. Cap it with `AUTO_CLAUDE_MAX_CYCLES=N`.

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
  because omp can close its session mid-goal. To end a run on purpose, use `stop`; quitting omp by hand
  just restarts it.
- **Watchdog**, checked every minute:
  - **Paused goals:** omp pauses a goal whenever it is stopped, and `--continue` keeps it paused. The
    watchdog types `/goal resume`, so a run always picks up where it left off. Pausing by hand while
    attached therefore doesn't stick; stop the run instead.
  - **Stalls:** omp's goal mode can sit idle with the goal still active (for example when its
    auto-continue tick is dropped while an agent-end advisor runs). After `AUTO_OMP_IDLE_MINUTES` of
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
- `/goal` keeps Claude working until its evaluator judges the goal met. The runner adds the condition
  "implemented, tested, and the architect's latest review found no important issues", and tells Claude
  to consult the architect and commit after milestones.
- Every run has a fixed session id. After a crash (30 s delay), a reboot or a `resume`, it reopens that
  same conversation with `--resume <id>` and re-arms the goal if it isn't met yet.
- A watcher reads the transcript. Once the goal is met, the next queued goal (if any) is sent as a new
  `/goal` in the same session. With an empty queue the run is marked done: the session stays open to
  attach to, but it won't be relaunched at boot. Queuing onto a finished run resumes it straight away.
- **A goal with an end point stops at that end point.** To keep a run busy 24/7, queue follow-up goals,
  turn on the autopilot, or make the goal open-ended (e.g. "work through docs/BACKLOG.md until it is empty").
- Idle watchdog: if the goal is unmet but the session has sat idle for `AUTO_CLAUDE_IDLE_MINUTES` (last
  message is a finished reply, no tool running), the runner types a "continue" nudge into it.
- `/goal` conditions are limited to 4000 characters, the runner's suffix included; `start` and `queue`
  refuse longer goals. Put long specs in a file in the project and point the goal at it.
- The runner pre-trusts the project and skips onboarding in the profile, so no dialog can block an
  unattended start.
- State, goal and the supervisor log live in `<profile>/auto-claude/` (`AUTO_CLAUDE_STATE_DIR`).

Overrides: `AUTO_CLAUDE_PERMISSION_MODE` (default `bypassPermissions`), `AUTO_CLAUDE_RESTART_DELAY`
(default `30`), `AUTO_CLAUDE_IDLE_MINUTES` (default `15`), `AUTO_CLAUDE_PROFILE` (default
`~/.claude-auto`), `AUTO_CLAUDE_STATE_DIR`, `AUTO_CLAUDE_BIN`.

## Editing the scripts while runs are live

The runners, the pilot and the planner execute these scripts continuously, and bash reads a script as
it runs. Never edit one in place while it may be running: write a copy, check it with `bash -n`, and
`mv` it over the original. A running team pilot keeps its old code until
`systemctl --user restart auto-team-pilot@<repo>`; don't restart it while it is planning, because that
kills the planner.

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with
  a remote.
- The agents commit with your global git identity (`git config --global user.name/user.email`).
- Smaller or cheaper models can mistype long absolute paths. Keep project paths short and check the work
  occasionally.
- If you point Claude Code at a third-party endpoint or a non-Claude model, Anthropic doesn't support
  that setup: tool calling and thinking behaviour depend on the provider.
