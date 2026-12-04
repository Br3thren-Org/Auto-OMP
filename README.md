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

### auto-omp.sh (legacy)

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
