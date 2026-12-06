# Auto-OMP

Run a coding agent unattended, 24/7, on one goal per project — supervised by systemd so it survives
crashes, logouts and reboots.

The main runner is **`auto-claude.sh`** (Claude Code on the OpenScale unlimited plan). `auto-omp.sh` is the
original oh-my-pi version, kept for reference.

## Setup (already done on this machine)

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

## Usage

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

How it works:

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
  or make the goal open-ended (e.g. "work through docs/BACKLOG.md until it is empty").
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

## Agent budget and teams

The OpenScale plan runs at most 4 requests at once (extra calls queue on their side). `agent-budget.sh`
makes every runner check that live runs fit in `AUTO_AGENT_BUDGET` (default 4) before starting:

- an `auto-claude.sh` run counts as 4 (main agent + 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per worker

`auto-team.sh` puts all 4 slots on one repo at once, with omp:

```bash
./auto-team.sh start  ~/Documents/Projects/BrowserScope @GOAL.md   # tester + 3 coders
./auto-team.sh status ~/Documents/Projects/BrowserScope            # agents, claims, review queue
./auto-team.sh attach ~/Documents/Projects/BrowserScope coder2     # or: tester
./auto-team.sh view   ~/Documents/Projects/BrowserScope            # all four: coders left, tester right
./auto-plan.sh  ~/Documents/Projects/BrowserScope omp              # plan a next cycle by hand
./auto-team.sh stop   ~/Documents/Projects/BrowserScope
./auto-team.sh resume ~/Documents/Projects/BrowserScope
```

- **Tester/integrator:** works in the main checkout and owns the container stack. It reviews and merges
  the coders' branches, runs every gate, updates the progress files, pushes, and does stack-heavy items
  itself when nothing is waiting for review.
- **Coders (default 3):** work in worktrees next to the repo (`BrowserScope-coder1`, and so on). Each
  claims an item, implements it on `team/<item>` with unit tests only (no containers, so nothing clashes
  with the tester's stack), and submits it for review. A rejected item comes back through their inbox.
- **Coders become reviewers** when nothing is left to claim. `review` hands one the oldest queued item that
  isn't its own. The coder rebases it onto main on a `review/<item>` branch, resolves conflicts, gets
  `make test` green, checks it against the acceptance criterion and fixes small problems, then marks it
  `reviewed` (or rejects it to its author). The tester merges reviewed items without redoing that work.
  Live gates stay with the tester, the only agent allowed to run the container stack.
- Each worker is an `auto-omp.sh` run with subagents disabled (`--config ~/.omp/auto-team/no-subagents.yml`
  sets `task.maxRecursionDepth: 0`, which removes omp's `task` tool), so the team is exactly 4 agents.
  Starting a team stops a solo run on the same repo; the tester picks up any uncommitted work.
- `view` opens one tmux window (its own server, prefix **Ctrl-a**) with the three coders stacked on the
  left and the tester full-height on the right. Each pane is a live attachment to that agent's session:
  click a pane to type into it. Detach the whole view with **Ctrl-a d**. Ctrl-b keys go to the agent's
  own tmux, so Ctrl-b d detaches only that pane, and it re-attaches after a few seconds.
- Coordination (claims, review queue, inboxes, log) lives in `.git/auto-team/` and works through
  `auto-team.sh claim|claims|release|submit|queue|next|accept|reject|inbox`, which the agents call.
- The WATCHDOG steerer (DeepSeek) runs only after a worker's turn ends, so it doesn't add a request on top.
  The architect advisor runs on Mistral, which isn't on the OpenScale plan.

## Autopilot: plan the next cycle when a goal is finished

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It studies the repo
(docs, progress and backlog files, blockers, git log, the previous goal) and writes and commits
`docs/goals/cycle-N/GOAL.md` (mission, loop, gates, milestone tags, Definition of Done) and
`docs/goals/cycle-N/BACKLOG.md` (30 to 60 prioritised items, `[stack]` marking ones that need containers, `[tester]` marking ones only the tester may do, such as reconciling the blockers file; `claim` refuses those to coders).

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes it checks
  the goal state of each agent, read from omp's session file (`auto-omp.sh goal-state <dir>`). Once the
  tester and every coder have completed their goals, it stops the team, archives the old claims and
  queue, puts the checkouts back on main, plans the next cycle with GLM (`AUTO_PLAN_OMP_MODEL`) and
  restarts the team on the new goal. Log: `~/.omp/auto-team/<repo>/pilot.log`. Turn it off with
  `AUTO_TEAM_AUTOPLAN=0`; cap the cycles with `AUTO_TEAM_MAX_CYCLES=N`.
- **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
  queued, it plans with DeepSeek (`AUTO_PLAN_CLAUDE_MODEL`, default `sonnet`) and queues a short goal
  pointing at the new plan, which keeps it under the `/goal` length limit. Cap with
  `AUTO_CLAUDE_MAX_CYCLES=N`.

Each cycle builds on the last, so check in now and then: the planner picks the work, and nobody reviews
its choices.

### auto-omp.sh watchdog

omp records a goal as paused whenever it is stopped (restart, reboot, crash), and `--continue` keeps it
paused. The watchdog types `/goal resume` into a paused session within a minute, so a run always picks up
where it left off. (Pausing by hand while attached therefore doesn't stick; stop the run instead.)


omp's goal mode can stall with the goal still active: its auto-continue tick is dropped while an
agent-end advisor (the WATCHDOG steerer) is still running, and nothing reschedules it. `auto-omp.sh`
now watches the session file and types a nudge after `AUTO_OMP_IDLE_MINUTES` (default `10`) of idleness
with an active goal. Existing runs pick this up the next time they launch (`resume`).

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with a
  remote.
- The agent commits with your global git identity (`git config --global user.name/user.email`).
- DeepSeek has mistyped long absolute paths in testing. Keep project paths short and check the work
  occasionally.
- Anthropic doesn't support routing Claude Code to non-Claude models. Tool calling and thinking behaviour
  depend on OpenScale.
