# Auto-OMP

Run coding agents unattended, 24/7, on one goal per project: one agent, or a team that builds, reviews
and lands work on `main`. systemd supervises them, so they survive crashes, logouts and reboots. omp agents
and teams also run on Windows, where they carry on when you log in again.

| You want | Use | Guide |
| --- | --- | --- |
| One omp (oh-my-pi) agent on a goal | `auto-omp.sh` | [One omp agent](docs/solo-omp.md) |
| One omp agent on a goal, on Windows | `auto-omp.ps1` | [omp agents on Windows](docs/windows.md) |
| One Claude Code agent on a goal | `auto-claude.sh` | [One Claude Code agent](docs/solo-claude.md) |
| A team of omp agents on one repo, from 2 agents to a 24-agent roster | `auto-team.sh` | [Teams](docs/teams.md) |
| A team of omp agents on Windows, tried with 4 | `auto-team.ps1` | [A team on Windows](docs/windows.md#a-team-of-agents) |

The runners for one agent are bash scripts, and one PowerShell script for Windows. The team commands are a Python
program (standard library only), which `auto-team.sh` starts, and `auto-team.ps1` on Windows.
There is no install step: clone the repo and run them from its directory.

**Before you point it at a project:** every tool call is approved, shell commands included. Read the
[cautions](#cautions) first.

## Requirements

On Windows: Windows 10 or 11 (tried on 11), PowerShell 7, Git, Python 3 (3.10 or later for teams), psmux and omp.
Only the live view of a team also needs the Python package `windows-curses`.
[The Windows guide](docs/windows.md#install) installs them step by step. On Linux:

- Linux with systemd user services. To keep runs alive after you log out, enable lingering once:
  `loginctl enable-linger $USER`.
- `bash`, `git`, `tmux` (3.3 or later for the clickable team view), `python3` (3.10 or later for teams),
  and the agent CLI you use: `omp` and/or `claude` on `PATH` (or point `AUTO_OMP_BIN` /
  `AUTO_CLAUDE_BIN` at them), already set up with a model.
- Projects must be git repositories. A remote is strongly recommended.
- For teams: `gh` (authenticated) if your repo uses GitHub Actions, because the agents fix CI with it.
- Only for teams whose roster has an `@render` line that runs `team-render.py`: Chromium or Chrome
  (`npx playwright install chromium` gets one).

The scripts install their own systemd unit templates into `~/.config/systemd/user/` the first time you
start a run.

## Quick start: one agent

This is for Linux. On Windows, follow [its guide](docs/windows.md#your-first-run).

```bash
git clone https://github.com/Br3thren-Org/Auto-OMP.git ~/Auto-OMP && cd ~/Auto-OMP
./auto-omp.sh start  ~/code/my-app "Add a --json flag to every command, with tests. Commit each one."
./auto-omp.sh attach ~/code/my-app     # watch it, or type to it (leave with Ctrl-b d)
./auto-omp.sh status ~/code/my-app     # is it running, and its recent log
./auto-omp.sh stop   ~/code/my-app
```

The run ends by itself when the goal is complete, so say in the goal what "done" means. For anything longer
than a sentence, put the goal in a file and pass `@goal.md`.

## Quick start: a team

This is for Linux. On Windows, follow [its guide](docs/windows.md#a-team-of-agents).

A team works through a backlog. If your repo has none, let one agent write it from a short brief: it
prepares the repo, its work is checked, and then the team starts by itself.

1. Write `brief.md`: what to build and for whom, what it is built with, and what must not be decided for
   you. The repo needs at least one commit on `main` and nothing uncommitted.
2. Start:

   ```bash
   ./auto-team.sh architect ~/code/my-app @brief.md 3    # then an integrator and 3 coders
   ./auto-team.sh status    ~/code/my-app                # where it stands, and any problem
   ./auto-team.sh view      ~/code/my-app                # the live overview (q leaves it, the team goes on)
   ./auto-team.sh stop      ~/code/my-app                # stops the agents and the autopilot
   ```

   Add `--hold` to read the backlog before the team starts on it.

Three things to know before you leave it alone:

- **It doesn't stop when the backlog is done.** The [autopilot](docs/autopilot.md) plans another cycle and
  starts the team on it. `AUTO_TEAM_MAX_CYCLES=1` in front of the first command allows one more cycle, and
  `AUTO_TEAM_AUTOPLAN=0` none.
- **The agent budget is 4 until you change it,** which is just enough for this team. Set it to what your
  provider allows at once: `./auto-team.sh budget 24`.
- **Your own team** (specialists, reviewers, a page check, a model per role) goes in a
  [roster file](docs/teams.md#the-roster), which you pass as `@team.roster` instead of the `3`.

## How a team works

```mermaid
flowchart LR
  A[Backlog on main] --> B[Builders: one branch per item]
  B --> C[Review by another agent]
  C --> D[Fast lane: gate, then main]
  C --> E[Live lane: integrator's batch, then main]
  D --> F{Backlog done?}
  E --> F
  F -->|no| A
  F -->|yes| G[Autopilot plans the next cycle]
  G --> A
```

Each agent has a git worktree of its own. A builder's work reaches `main` only after another agent has
reviewed it and the gate has passed (`make test` unless you say otherwise).

## Settings you are likely to change

The first column goes in the roster, one per line. [All settings](docs/settings.md) has the rest, and the
environment variables.

| Setting | Does | Default |
| --- | --- | --- |
| `@fast-gate <command>` | what has to pass before an item lands | `make test` |
| `@gate-timeout <minutes>` | ends a gate that hangs | no limit |
| `@needs <program>...` | programs every agent needs; a start fails without them | none |
| `@model`, `@route` | [which model](docs/models.md#choosing-models-per-role) works on what | omp's default for all |
| `@protect <path>...` | [files only you may change](docs/page-check.md#turning-it-on) | none |
| `@render <command>` | [draws your web pages](docs/page-check.md) at every landing and refuses a broken one | off |
| `@remind general`, `@lookups strict` | [keep agents using omp's own tools](docs/tool-habits.md) | off |

## Guides

| Guide | What is in it |
| --- | --- |
| [Teams](docs/teams.md) | commands, the roster, what your repo needs, how items are claimed |
| [Starting from a brief](docs/architect.md) | `architect`: one agent prepares the repo, then the team starts |
| [Before you start](docs/doctor.md) | `doctor`: every check, and what to do about it |
| [How work lands](docs/landing.md) | the fast lane, the live lane, and what happens when a gate fails |
| [Watching the team](docs/view.md) | `view`, `status`, `logs`, `rate` |
| [Steering a running team](docs/steering.md) | `add`, `wontfix`, `land-commit` |
| [Autopilot](docs/autopilot.md) | how the next cycle is planned, and how to aim or stop it |
| [Models, advisors and the agent budget](docs/models.md) | a model per role, a second model as guide, limits |
| [Checking the drawn pages](docs/page-check.md) | `@render`, approved pictures, `@protect` |
| [Keeping tool habits](docs/tool-habits.md) | the reminder card and strict lookups |
| [One omp agent](docs/solo-omp.md), [one Claude Code agent](docs/solo-claude.md) | the solo runners |
| [omp agents on Windows](docs/windows.md) | what to install, the first run, a team of four, what differs from Linux |
| [All settings](docs/settings.md) | every roster line and environment variable |
| [Working on Auto-OMP](docs/development.md) | the files, the tests, changing scripts while runs are live |

`auto-team.sh`, `auto-team.ps1`, `auto-omp.sh`, `auto-omp.ps1` and `auto-claude.sh` print their commands when you run them
without arguments.

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with
  a remote.
- The agents commit with your global git identity (`git config --global user.name/user.email`).
- Smaller or cheaper models can mistype long absolute paths. Keep project paths short and check the work
  occasionally.
- If you point Claude Code at a third-party endpoint or a non-Claude model, Anthropic doesn't support
  that setup: tool calling and thinking behaviour depend on the provider.
