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
./auto-claude.sh watch  ~/code/my-app                # follow the live log (Ctrl-C leaves it running)
./auto-claude.sh steer  ~/code/my-app "Use SQLite, not Postgres"   # redirect it
./auto-claude.sh status ~/code/my-app
./auto-claude.sh stop   ~/code/my-app                # stop, and don't restart at boot
./auto-claude.sh resume ~/code/my-app
./auto-claude.sh list
```

How it works:

- Each run is a systemd user service, `auto-claude@<project>.service`, that runs
  `claude -p "/goal <your goal>"` in the project with all permissions bypassed.
- `/goal` keeps Claude working until its evaluator (DeepSeek) judges the goal met. The runner adds the
  condition "implemented, tested, and the architect's latest review found no important issues", and tells
  Claude to consult the architect and commit after milestones.
- If Claude crashes, systemd restarts it 30 seconds later with `--continue`, so the same conversation carries
  on. After a reboot it starts again automatically.
- `steer` queues your message and restarts the run. Claude handles the message first, then goes back to the
  goal. If that turn crashes, the message is re-queued.
- A clean exit means the goal was met. The run is marked done and won't restart until you `start` or
  `resume` it.
- State, goal and logs live in `~/.claude-openscale/auto-claude/`.

Overrides: `AUTO_CLAUDE_PERMISSION_MODE` (default `bypassPermissions`), `AUTO_CLAUDE_RESTART_DELAY`
(default `30`), `AUTO_CLAUDE_PROFILE`, `AUTO_CLAUDE_STATE_DIR`, `AUTO_CLAUDE_BIN`.

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with a
  remote.
- The agent commits with your global git identity (`git config --global user.name/user.email`).
- DeepSeek has mistyped long absolute paths in testing. Keep project paths short and check the work
  occasionally.
- Anthropic doesn't support routing Claude Code to non-Claude models. Tool calling and thinking behaviour
  depend on OpenScale.
