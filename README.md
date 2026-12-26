# Auto-OMP

Run coding agents unattended, 24/7, on one goal per project. systemd supervises them, so they survive
crashes, logouts and reboots.

| Script | What it runs |
| --- | --- |
| `auto-team.sh` | A team of omp agents on one repo, from 2 agents to a 24-agent roster |
| `auto-omp.sh` | A single omp (oh-my-pi) agent in goal mode |
| `auto-claude.sh` | A single Claude Code agent driven by `/goal` |
| `auto-plan.sh` | A one-shot planner that writes the next cycle's goal and backlog |
| `agent-budget.sh` | Shared helper that keeps every run inside a concurrent-agent limit |
| `team-backlog.py` | Helper for `auto-team.sh`: lists claimable backlog items and checks claims |
| `team-route.py` | Helper: picks the model for an agent's next session from the roster |
| `team-state.py` | Helper: the team's state from its files, for `status`, `view`, `logs` and `report` |
| `team-render.py` | Checks a built site's pages as a browser draws them, for a team's `@render` line or by hand |
| `team-ui.py` | Helper: the overview screen `view` opens |
| `team-grid.py` | Helper: even layouts for the view's grid, 1 to 32 tiles |
| `team-sys.py` | Helper: the host's CPU, memory, GPUs, disk, network and busiest processes, for the overview's system panel |
| `team-rate.py` | Helper: tokens per second from omp's session files, for `rate` and the view's monitors |
| `remind.ts`, `remind-card.md` | The reminder card: the omp extension that repeats it, and the general card |
| `strict-lookups.yml` | The omp config overlay behind strict lookups |
| `omp_session.py` | Helper: reads omp's session files (goal state, failing calls) |

They are bash scripts (plus small Python helpers, standard library only) with no install step: clone the repo and run them from its directory.

## Requirements

- Linux with systemd user services. To keep runs alive after you log out, enable lingering once:
  `loginctl enable-linger $USER`.
- `bash`, `git`, `tmux` (3.3 or later for the clickable team view), `python3`, and the agent CLI you use: `omp` and/or `claude` on `PATH` (or point
  `AUTO_OMP_BIN` / `AUTO_CLAUDE_BIN` at them).
- For teams: `gh` (authenticated) if your repo uses GitHub Actions, because the agents fix CI with it.
- Only for teams whose roster has an `@render` line that runs `team-render.py`: Chromium or Chrome
  (`npx playwright install chromium` gets one).
- Projects must be git repositories. A remote is strongly recommended.

The scripts install their own systemd unit templates into `~/.config/systemd/user/` the first time you
start a run.

## Configuring models

By default Auto-OMP doesn't choose models: each agent uses whatever its CLI is configured with. A team's
roster can give roles or kinds of work their own model ([Choosing models per role](#choosing-models-per-role)),
and a solo omp run takes `AUTO_OMP_MODEL=<provider/model>`.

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

- With omp, `auto-plan.sh` uses `AUTO_PLAN_OMP_MODEL` if it is set, else the roster's `@route planner`
  line, else omp's default model. Set
  `AUTO_PLAN_OMP_FALLBACK` to try a second model if the first fails.
- With Claude it uses `AUTO_PLAN_CLAUDE_MODEL` (default `sonnet`) in the same profile as `auto-claude.sh`.

## Agent budget

Many providers cap concurrent requests. Before starting, every runner checks that the live runs fit in
the agent budget: `AUTO_AGENT_BUDGET` if set, else the number in `~/.config/auto-omp/budget`, else 4.
Set it once to your provider's limit:

```bash
./auto-team.sh budget 24   # writes ~/.config/auto-omp/budget (systemd services read it too)
./auto-team.sh budget      # shows the budget and how much is in use
```

- an `auto-claude.sh` run counts as 4 (a main agent plus up to 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per agent, so a 24-agent roster needs a budget of 24

A run counts while its tmux session is up and it isn't marked done or failed.

## Teams: `auto-team.sh`

A team puts several omp agents on one repo at once: one integrator plus any number of builders,
reviewers and auditors, described by a roster file (or just a number of coders).

```bash
./auto-team.sh start  ~/code/my-app @GOAL.md @team.roster   # a team from a roster file
./auto-team.sh start  ~/code/my-app @GOAL.md 3              # an integrator ("tester") + 3 coders
./auto-team.sh architect ~/code/my-app @brief.md @team.roster   # no backlog yet: one agent writes it, then the team starts
./auto-team.sh doctor ~/code/my-app @team.roster            # check the repo and this machine first
./auto-team.sh list                            # every team on this machine: agents up, cycle, autopilot
./auto-team.sh status ~/code/my-app            # every agent's state, claims, review queue, recent log
./auto-team.sh view   ~/code/my-app            # the overview: state, model and problem of every agent
./auto-team.sh logs   ~/code/my-app backend_a --follow   # what one agent is doing, as text
./auto-team.sh cancel ~/code/my-app backend_a  # stop one agent (its claim and branch are kept)
./auto-team.sh retry  ~/code/my-app backend_a  # start a stopped, blocked or failed agent again
./auto-team.sh add    ~/code/my-app "api, S, P1: Title — criterion"   # new backlog items, see "Steering"
./auto-team.sh wontfix ~/code/my-app c8-031 "why"   # close an open item without doing it
./auto-team.sh land-commit ~/code/my-app hotfix/login   # land your own branch or commit on main
./auto-team.sh route  ~/code/my-app            # which model each agent's next session gets, and why
./auto-team.sh report ~/code/my-app 24         # the last 24 h: time per stage, calls, retries, tokens
./auto-team.sh attach ~/code/my-app backend_a  # one agent (default: the integrator)
./auto-team.sh stop   ~/code/my-app            # stops the agents and the autopilot
./auto-team.sh resume ~/code/my-app
```

Without a third argument, `start` reuses the team's last roster (or 3 coders for a new team).

### Starting from a brief: `architect`

A team needs a backlog before it can do anything, and writing the first one is a job for one agent,
not for the whole team. `architect` puts one agent on your brief, checks what it leaves behind and
starts the team on it:

```bash
./auto-team.sh architect ~/code/my-app @brief.md @team.roster
# Architect running on /home/you/code/my-app ('./auto-team.sh attach /home/you/code/my-app' to watch it, './auto-team.sh status /home/you/code/my-app' to check on it).
# When its work passes the checks ('./auto-team.sh doctor /home/you/code/my-app --handoff'), the team of 4 starts by itself.
```

The brief is a file (`@brief.md`) or a quoted string: what to build and for whom, what it is built
with, and whatever the architect must not decide for itself. The roster is the team that follows,
given as for `start`: a roster file, a number of coders, or nothing (the recorded team's roster, or
3 coders for a new repo). Both are copied when you run the command, so editing your files afterwards
changes nothing.

Only the architect runs: a solo omp run in the main checkout, on `main`. The roster's agents and
their worktrees come with the team. The command refuses while a team or a solo run is live on the
repo, and when the agent budget can't hold the architect (a solo run: `AUTO_OMP_AGENTS`, default 4)
or the team that follows.

From there the team's pilot service owns the handoff (it runs for this with `AUTO_TEAM_AUTOPLAN=0`
too). Every 2 minutes it looks whether the architect has completed its goal. Once it has, the pilot
runs `doctor <repo> --handoff` (see "Before you start: doctor"), and one of five things follows:

1. **No check fails:** the architect is stopped and the team starts on the new cycle's `GOAL.md`.
   Warnings don't hold it back.
2. **No check fails and you gave `--hold`:** the architect is stopped and nothing starts until you
   run `start`.
3. **A check fails:** the architect is started again on the `FAIL` and `warn` lines, with the last
   60 lines of the gate's or the project's check's output when that is what failed. When it is done
   the checks run again. This happens at most `@handoff-repairs` times (default 2).
4. **A check still fails after the last repair:** nothing starts. The handoff has given up and waits
   for you: see `architect --resume` below.
5. **No check fails but the team can't be started** (another run took the agent budget meanwhile,
   say): nothing runs, and the handoff has given up with `start`'s reason. A start that fails
   further on, with the team already recorded, shows as `the team did not start` instead, with the
   `start` command to run (see "Autopilot").

A failure outside the repo (a remote that doesn't answer, Docker not running, a program that isn't
installed) uses up repairs on something the architect can't fix: it is told to write such a failure
in `docs/goals/BLOCKERS.md` and stop. So check first what you can: `doctor <repo> @team.roster`
tests the remote and the `@needs` programs before there is a backlog (its `backlog` line fails
until there is one).

**`--hold`** is for reading the backlog before a whole team works from it. When the checks pass,
`status` says so and gives the command:

```text
phase: architect (held, 38m)
  problem: architect: the architect's work passes the checks and waits for you — read it, then: auto-team.sh start /home/you/code/my-app @/home/you/code/my-app/docs/goals/cycle-1/GOAL.md
```

Commit on `main` what you want changed, then run that `start`. Without a third argument it takes
the roster `architect` copied. A `start` by hand ends the architect's part in every other state
too: after its usual checks it stops the architect if it is still running, and the team starts on
the goal you give.

**What the architect is told.** Its goal is your brief, followed by what its work is checked for,
written from the roster (`~/.omp/auto-team/<repo>/architect.md` has the text):

1. `docs/goals/cycle-N/GOAL.md` and `BACKLOG.md` are on `main`, N being one past the newest
   `cycle-N` directory on `main` (1 in a new project). `GOAL.md` stays under 3500 characters,
   because every agent's request carries it.
2. Every backlog item is one line from the first column, in the planner's format:
   `- [ ] cN-001 (<area>, S|M|L, P0|P1|P2): <title> — <acceptance criterion>`, with
   `needs: <ids>.` directly after the long dash when other items must land first. Each id is used
   once, the only tags are `[stack]` and `[tester]`, and the criterion has 15 characters or more.
3. The areas are the roster's lanes. If every agent takes any area (`*`), the architect chooses the
   names, one per module.
4. At least as many items without `needs:` and without `[tester]` as the roster has builders and
   reviewers, so that all of them can start at once.
5. The fast gate (`@fast-gate`, default `make test`) passes in a fresh checkout of `main` within
   `@gate-timeout` minutes (15 if the roster sets none), with the `PATH` the agents get
   (`~/.local/bin:/usr/local/bin:/usr/bin:/bin`), not yours.
6. The main checkout is on `main` with nothing uncommitted or untracked, and is pushed if there is a
   remote.
7. Only with `@render` in the roster: the page check finds nothing in the same fresh checkout, after
   the gate and with as much time again.
8. Only with `@handoff-check` in the roster: that command exits 0 in the same fresh checkout, and
   its file is never edited.

It is also told to run `doctor <repo> --handoff` itself until no line is `FAIL`, and never to ask
questions. Of these points, an area that no builder or reviewer has as a lane, too few items to
start on, a short criterion and a long `GOAL.md` are warnings in `doctor --handoff`. The push
itself is not checked, only that origin would take `main` (`git push --dry-run`), so an architect
that didn't push holds nothing back: the team's first landing pushes `main` with all that is on it.
Everything else is a `FAIL`.

**In the roster**, three lines are for the handoff:

```text
# the project's own check of the prepared repo: it must exit 0 on main
@handoff-check ./scripts/check-handoff.sh
# how many times the architect is sent back to fix what the checks fail (default 2)
@handoff-repairs 3

@model strong anthropic/claude-opus-5-5:high
@fallback strong openscale/deepseek/deepseek-v4.1-flash
@route architect strong
```

- `@handoff-check <command>` is for what only your project knows: that the spec files exist, that
  each module has items. It runs after the gate and the page check, in the same checkout, with the
  same time limit and `PATH`. If its first word is a file that is on `main` when you run `architect`
  (as above; not `bash scripts/...` or `make ...`), a change to that file since then is a `FAIL`
  too, so the architect can't pass the check by editing it. A check you want as advice only doesn't
  belong here: every `FAIL` goes back to the architect.
- `@handoff-repairs N`: with 0 the architect is never sent back, and the first `FAIL` waits for you.
- `@route architect <tier | provider/model>` is the architect's model. Without it the architect
  runs on the `@route planner` line's, and without that on omp's default; `@route *` is for the
  team's agents only. The tier's `@fallback` applies as it does for them.

**What `status` shows.** A `phase:` line says where the handoff stands and how long ago you ran
`architect`. The architect is on the integrator's row, whose checkout it works in; the other agents
are stopped until the team starts. `list` says `architect` where it says `running` or `stopped`,
and the view's first line `ARCHITECT`.

```text
phase: architect (repair 1 of 2, 1h12m)
  lead         integrator running  active  fake/strong                  Writing the first cycle
  core_a       builder    stopped  none    -                            stopped
  cli_a        builder    stopped  none    -                            stopped
  keeper       gatekeeper stopped  none    -                            stopped
```

| `phase: architect (...)` | What is happening | What you do |
| --- | --- | --- |
| `working` | The architect is at work on the brief | Nothing; `attach <repo>` shows it |
| `checking` | Its goal is complete and `doctor --handoff` is running, for as long as the gate and the checks take | Nothing |
| `repair 1 of 2` | A check failed and the architect is at work on it; `pilot.log` has what failed | Nothing |
| `held` | The checks passed and `--hold` keeps the team back | Read the backlog, then run the `start` in the `problem:` line |
| `failed` | The handoff gave up; the `problem:` line has the reason | Fix it, then `architect <repo> --resume` |
| `not started` | `architect` did not get as far as starting the agent | Run `architect` again |

When the team has started there is no `phase:` line any more. An architect whose calls keep failing
shows as any agent's does (`problem: lead: auth: Invalid API key — fix the key, then retry`, with
`BLOCKED` on its row) while the phase stays `working`: fix the cause, then `resume <repo>`.
`~/.omp/auto-team/<repo>/pilot.log` has every line the checks printed each time they ran, and
`handoff-gate.log`, `handoff-render.log` and `handoff-check.log` beside it all that the gate, the page
check and the handoff check printed the last time.

**After it gave up**, `status` shows the first failing check (and, when several fail, how many and
which) and the way on:

```text
phase: architect (failed, 1h35m)
  problem: architect: the handoff gave up: handoff check: './check.sh' failed on main with the agents' PATH (/home/you/.local/bin:/usr/local/bin:/usr/bin:/bin); fix on main what it reports, and leave the check as i — fix it (/home/you/.omp/auto-team/my-app/pilot.log has what the checks printed), then: auto-team.sh architect /home/you/code/my-app --resume (auto-team.sh doctor /home/you/code/my-app --handoff runs the checks)
```

Fix what the architect could not: by hand on `main`, or outside the repo (the remote, Docker, a
missing program, the agent budget). `doctor <repo> --handoff` shows whether it is enough, and
starts nothing. Then:

```bash
./auto-team.sh architect ~/code/my-app --resume
# The checks run again within two minutes ('./auto-team.sh status /home/you/code/my-app' shows how they went). If they fail, the architect is sent back once more.
```

If the checks pass now, the team starts (or is held). If they don't, the architect gets one more
repair, whatever `@handoff-repairs` says, and the handoff gives up again if that isn't enough. The
command is refused while the handoff has not given up. To start over instead, run `architect` again
with a brief (after `stop`, if the architect is still at work): a new agent, which is told to write
the cycle after the newest `docs/goals/cycle-N` on `main`.

**`stop` and `resume`** act on the architect's run and the pilot; nothing else is running. `stop`
stops both. `resume` continues both while the phase is `working`, `checking` or a repair: the
architect carries on in its session, and checks that were cut off run again. In the other states
there is no run to continue, so `resume` starts nothing and prints the command that is the way on:

```bash
./auto-team.sh resume ~/code/my-app
# Nothing to resume: the handoff gave up ('./auto-team.sh status /home/you/code/my-app' shows why). Fix that, then './auto-team.sh architect /home/you/code/my-app --resume' has the checks run again.
```

### Before you start: doctor

`doctor <repo> [@roster-file] [--gate | --handoff]` checks what a team needs before it costs
anything. It prints one line per check, starting with `ok`, `warn` or `FAIL` and saying how to fix
what isn't ok, and exits with status 1 if any line is `FAIL`:

- **Backlog:** the newest `docs/goals/cycle-N/BACKLOG.md` on `main` exists and has an open item. `FAIL`
  otherwise: the agents would have nothing to claim.
- **Backlog format:** the backlog is read the way the team's tools read it. `FAIL` for what they
  would get wrong: a line that looks like an item but that they would not see (indented, a `*` or
  `+` bullet, a malformed checkbox), an id used twice, and needs that cannot hold (an id of this
  cycle that isn't in the backlog, an item that needs itself, a circle of needs). At most 8 such
  lines are printed. One `warn` names the open items that the team reads but that are not in the
  planner's format (`- [ ] cN-NNN (<area>, S|M|L, P0|P1|P2)[ [stack]][ [tester]]: <title> — <acceptance>`,
  with this cycle's ids and `needs: <ids>.` directly after the long dash). Also a `warn`: an
  acceptance criterion under 15 characters, fewer items that can be claimed at the start than the
  roster has builders and reviewers, and a `GOAL.md` over 3500 characters.
- **Coverage:** `warn` for each area with open items that no builder or reviewer has as a lane (or `*`),
  and for each lane in the roster that no backlog item uses, which is usually a typo.
- **Push:** `git push --dry-run origin main` works (the repo's `pre-push` hook is not run). `FAIL` with
  git's reason if not, or if origin doesn't answer within 30 seconds; `warn` if there is no `origin`.
- **Workflow scope:** when `main` has files under `.github/workflows/` and git pushes to GitHub over
  https with `gh`'s token, that token needs the `workflow` scope, or GitHub rejects every push that
  changes a workflow. `FAIL` with the fix (`gh auth refresh -s workflow`).
- **Docker:** when an open item is tagged `[stack]`, `docker info` must answer. `FAIL` otherwise.
- **Tools:** every program on the roster's `@needs` line is on `PATH`. One `FAIL` per missing program.
- **Render** (only with `@render`, see "Checking the drawn pages"): the command's first word is a
  program on the agents' `PATH` (settings before it, such as `PATH=/opt/tools:$PATH`, count) or an
  executable file on `main`, and if the command is `team-render.py`, a browser starts. `FAIL`
  otherwise, with how to get a browser. The agents have neither your `PATH` nor the
  `AUTO_TEAM_CHROME` of your shell, so neither counts here: a program or a browser that only your
  shell finds gets a `warn` line of its own, with what to write in the roster. It also reads the
  `@render-paths`: `warn` for one that matches no file on `main`, `FAIL` for one git refuses.
- **Protect** (only with `@protect`): the same for its paths. A path that git refuses, such as one
  that starts with `/`, is a `FAIL` because it stops every `T submit`, `T reviewed` and landing. One
  that matches nothing is a `warn`: a typo protects nothing, but its files may be still to come.
- **Habits** (only with `@remind` or `@lookups`, see "Keeping tool habits"): which are on. `FAIL` for a
  card that is missing or empty, or a value the setting doesn't take.
- **Gate** (only with `--gate`): the fast gate passes on `main`. It runs in a temporary worktree, not
  in your checkout, so it must not depend on files git doesn't track (other than `.env`, which is
  copied in). `FAIL` with its last 5 lines if it fails or runs longer than `@gate-timeout` minutes (15
  if the roster sets none).
- **Page check** (only with `--gate` and `@render`): the `@render` command finds nothing on `main`. It
  runs after the gate in the same worktree, with a CPU slot and the whole time limit of its own, and
  as at the team's landings: with the `PATH` the agents get (`~/.local/bin:/usr/local/bin:/usr/bin:/bin`)
  and without your shell's `AUTO_TEAM_CHROME`. `FAIL` with its last 5 lines if it found something or
  could not run. It lands nothing, blames nobody and keeps no pictures. If the team's status says that
  the page check could not run, a run that works here ends that.

`--handoff` checks a repo that a team is to start on with nobody reading the backlog first. It is
what the pilot runs on an architect's work, and you (or the architect) can run it at any time: it
starts and stops nothing. It is `--gate`, and:

- **Tree:** the main checkout is on `main` with nothing uncommitted or untracked. `FAIL` otherwise:
  the team starts from `main` as it is committed.
- **Cycle** (only during an architect's handoff): the newest backlog on `main` is that of the cycle
  the architect was told to write. `FAIL` otherwise, so an older cycle that is still open can't
  pass for work that was never written.
- **Backlog format** holds every open item to the planner's format: each line that isn't in it is a
  `FAIL` instead of the one warning, and so is a backlog without a `GOAL.md` beside it.
- **Gate** runs with the `PATH` the agents get, not yours, as the page check always does, so a gate
  that passes only from your login shell fails here as it would for the team.
- **Handoff check:** the roster's `@handoff-check` command exits 0 on `main`, in the gate's
  worktree and time limit. `FAIL` with its last 5 lines if not, and if its file was changed since
  `architect` was run (the line names the commit to restore it from).

All that they printed is kept in `~/.omp/auto-team/<repo>/`: the gate's output in `handoff-gate.log`,
the page check's in `handoff-render.log` and the handoff check's in `handoff-check.log`.

Without a roster file it uses the roster of the team recorded for the repo; with neither, it skips the
lane and `@needs` checks and says so. It also works while the team runs.

`start` runs the same checks (without the gate and the page check) before it records or launches
anything. On a `FAIL` it prints the lines and starts nothing (a team that is already running keeps
its goal and roster); warnings are printed and the team starts. `AUTO_TEAM_PREFLIGHT=0` skips the
checks. The autopilot's own restarts always skip them, so a remote that is down for a minute, or a
reminder card that is gone, can't end an unattended run.

### The roster

One agent per line: `name | kind | lanes | role`. `#` starts a comment.

```text
@area-cap 3
lead      | integrator | *             | Runs the gates, keeps the backlog and progress files, pushes
backend   | builder    | core,auth     | Data model, tenancy and authentication
frontend  | builder    | ui            | Screens and components
reviewer  | reviewer   | *             | Independent code review
critic    | auditor    | *             | Audits merged work against the spec and the tests
```

- **name:** lowercase letters, digits and `_`, at most 16 characters. It names the agent's worktree
  (`my-app-backend`) and is how agents address each other.
- **kind:**
  - `integrator`: exactly one. It works in the main checkout on `main`, is the only agent that runs the
    container stack, edits the backlog, progress and blockers files, tags and pushes, and gates the
    others' work in batches. It also does the items tagged `[tester]`, and of the rest it claims
    only `[stack]` items while builders are running: everything else is left to them (see
    "Claiming work").
  - `builder`: claims backlog items in the order of its lanes and implements them on `team/<item>`
    branches. When nothing is claimable it pre-reviews queued work.
  - `reviewer`: pre-reviews queued work first and builds only when there is nothing to review.
  - `auditor`: checks what was gated onto main since its last audit (tests, acceptance criteria, spec
    drift, untested claims, security) and reports findings to the integrator, which turns them into
    backlog items. When there is nothing to audit it reviews or builds.
  - `gatekeeper`: runs the fast lane (below): lands reviewed items that need no live stack on main,
    and reviews items itself when none are reviewed yet. Optional; at most one is useful.
- **lanes:** the backlog areas the agent works in (the first field in an item's parentheses, e.g.
  `(core, M, P0)`), in the order it takes them, or `*` for any. The order counts: `backend` above
  gets an `auth` item only when there is no `core` item it could claim, and an item from any other
  area only when `core` and `auth` both have none. In a list, `*` stands for every area not named
  in it, so `core,*` means "core first, then anything" and `*,docs` means "docs last".
- **role:** a sentence that goes into the agent's prompt, together with its lanes.
- **Settings** (optional lines): `@fast-gate <command>` (the fast lane's gate, default `make test`),
  `@gate-retries N` (reruns of a failed fast gate before it counts as failed, default 1),
  `@land-max N` (most reviewed fast-lane items `T land` gates together, default 6),
  `@gate-timeout N` (end a fast gate that runs longer than N minutes and count it as failed, default 0: no limit),
  `@batch-cap N` (minutes the integrator's live batch may stay open, default 60),
  `@context-cap N` (default 150000), `@fresh off`, plus `@advisor` lines (below),
  `@handoff-check` and `@handoff-repairs` (see "Starting from a brief"), `@render`, `@render-paths`
  and `@protect` (see "Checking the drawn pages"), and `@remind`, `@remind-every` and `@lookups` (see
  "Keeping tool habits").
- **`@needs <program>...`** (optional): the programs the agents need on `PATH`, e.g. `@needs uv node docker`.
  `doctor` and `start` fail when one is missing, instead of every agent installing its own copy.
- **`@area-cap N`** (optional): at most N items of one area may be in progress at once, which keeps
  agents from colliding in the same module. Submitted items no longer count.

A number instead of a roster (`start ... 3`) means an integrator called `tester` plus that many
builders called `coder1`, `coder2`, ...

### Choosing models per role

Without these lines every agent runs on omp's default model, as before. With them, the roster says
what `fast`, `balanced` and `strong` mean and who gets which:

```text
@model fast     openscale/deepseek/deepseek-v4.1-flash      # any provider/model that omp knows
@model balanced anthropic/claude-sonnet-5-5
@model strong   anthropic/claude-opus-5-5:high              # an omp thinking level may follow

@route *          balanced
@route gatekeeper fast          # lands reviewed items: bounded, mostly tool calls
@route auditor    strong        # high-risk review
@route planner    strong        # auto-plan.sh, when it plans the next cycle
@route size:L     strong        # a claimed item's size, also prio:P0, area:billing, tag:stack
@route critic     openai/gpt-5.2   # an explicit model instead of a tier

@escalate-after 1               # default 1; 0 turns escalation off
@fallback strong  openscale/deepseek/deepseek-v4.1-flash    # only if the tier's model isn't available
```

`@route` takes an agent's name, a kind, `*`, `planner`, `architect` (see "Starting from a brief"), or an
item rule. A model is chosen when a session
starts, and the first of these that applies wins:

1. **An override:** `auto-team.sh route <repo> <agent> <tier | provider/model>`, from the agent's next
   session until you set it to `auto`. Use `cancel` and `retry` to apply it right away.
2. **Escalation:** an item that was rejected `@escalate-after` times (a failed gate or review; a conflict
   with main doesn't count) is reworked on `strong`, if the roster defines it. Only that item: once it is
   submitted the agent goes back to its usual model.
3. **Item rules** for the item the agent has claimed (the last matching line).
4. The agent's **name**, then its **kind**, then **`*`**.

If `T claim` or a rejection gives an agent work that belongs on another model, it ends the session and the
next one continues that claim on the right model. That costs one extra session start, and is off
with `@fresh off`.

**Fallback isn't escalation.** Before a session starts, the runner checks (without a provider call) that
omp knows the exact model. If it doesn't, the runner uses the tier's `@fallback`; without one the agent is
marked FAILED. Auto-OMP never picks another provider by itself. omp has its own fallback for calls that
fail mid-session (`retry.modelFallback` in its config), which Auto-OMP leaves alone; the overview shows
the model that really answered.

`start` refuses a roster with mistakes in these lines. Each session's model, tier and reason are in
`~/.omp/auto-omp/<run>.events.jsonl`.

### Advisors: a second model guiding each agent

omp can pair a session with an advisor: a second model that reads the agent's turns and injects notes
when it drifts. The team uses this to let a cheap or local model guide the workers. On every
`start`, each agent gets `<its checkout>/.omp/WATCHDOG.yml`, which `.git/info/exclude` keeps out of
git. Two advisors are defined:

- `steerer` runs when the agent stops. If the goal isn't finished, or the last piece of work is
  untested, unsubmitted or off-scope, it wakes the agent with the next step.
- `guide` reviews every few turns while the agent works. It exists only when the roster names a model.

Both get instructions written for the agent's kind. For example, builders get flagged for work they
haven't claimed or for tests they say pass but never ran. Integrators get flagged for merging without
running the gates or for letting the queue pile up. Choose the models in the roster:

```text
@advisor *          local/inkling-2-mini   # every agent without a more specific line
@advisor integrator local/qwen4            # a stronger model for the integrator
@advisor auditor    off                    # no advisors for auditors
@advisor-every 3                           # the guide reviews every 3rd turn (default 3)
```

The model is any `provider/model` that omp knows (add a local endpoint in `~/.omp/agent/models.yml`).
If no `@advisor` line matches, only the `steerer` runs, on omp's `advisor` model role. Advisors never
make the agent wait for them. A team of 24 can still send a local server about one review per agent
every few turns, so raise `@advisor-every` if it can't keep up.
`auto-team.sh advisors <repo>` rewrites the files from the roster; running agents pick them up when
they restart.

### What the team expects from your repo

The role prompts assume a few conventions. Adapt your repo to them, or edit the prompts in
`auto-team.sh`:

- **`make test`** runs the fast checks (lint, types, unit tests) without containers.
- **Slow or live checks** (image builds, a compose stack, integration, browser tests against the stack)
  are run only by the integrator. The others are told never to start containers. If some of your browser
  tests stub the backend, give them a command that needs no stack and add it to `@fast-gate`: those items
  then land through the fast lane instead of waiting for a live batch.
- **A backlog** in `docs/goals/cycle-N/BACKLOG.md` (the planner writes this layout), with lines like
  `- [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance criterion`, plus
  progress and blockers files that only the integrator edits. `todo`, lanes, `needs:` and the area cap
  all work from that backlog, so `start` refuses to start a team without one (see
  [doctor](#before-you-start-doctor)).
- **Branch `main`** is the integration branch.

### Claiming work

- `T todo` (where `T` is `auto-team.sh`) lists the items an agent can claim now: open, unclaimed,
  every `needs:` item already DONE (`[x]`) on main, and its area under the cap. It lists them in the
  order of the agent's lanes, backlog order within a lane: the first row is always one the agent may
  claim, and the rows of later lanes and other areas are marked as not claimable yet.
- `T claim` enforces the same rules. It refuses an item whose `needs:` aren't DONE, an area at its
  cap, and `[tester]` items to anyone but the integrator. Without the `[tester]` tag, a builder could
  claim an item only the integrator can finish, and the cycle would never end.
- **Lanes are enforced, in roster order.** `T claim` refuses an item while an earlier lane of the
  agent has one it could claim right now, and names that item. With lanes `shared,platform`, a
  `platform` item is refused until no `shared` item is claimable (all claimed, done, blocked, waiting
  on `needs:` or at the cap), and an item from any other area until `platform` has none either.
  Agents with lanes `*` take any item. Work that isn't in the backlog (an ad hoc fix) can always be
  claimed.
- **The integrator claims only `[tester]` and `[stack]` items.** `T claim` refuses it every other
  backlog item and its `T todo` doesn't list them: builders take those, and the integrator's time
  goes to gating. An untagged item that only the integrator can do has to be tagged `[tester]`
  first. The rule holds while a builder or reviewer is running. Once none is (the roster has none,
  or they have all finished, failed or been cancelled), the integrator may claim anything, so an
  item that turns up late still gets done.
- Items are marked DONE on main the moment they land (`T land` / `T land-batch` do it), because that
  is what makes their dependants claimable.
- `T claim` prints the item's backlog line and, if the repo has one, `docs/goals/roles/<area>.md`: a
  short brief for that kind of work (where the code is, how to verify it, mistakes to avoid). With
  briefs, builders can be generalists (lanes `*`) that take the most important item in any area and
  work it as the right specialist.
- **Agents wait instead of finishing.** With `needs:` chains, most of a big team has nothing to claim
  at first. An agent with nothing to do runs `T wait`, which returns as soon as there is a message, an
  item to review, a claimable item or (for auditors) new commits on main, or after 5 minutes
  (`AUTO_TEAM_WAIT`). Agents finish their goal only when `T todo` reports the backlog finished.
- **Shared CPU.** The others run `make test` as `T heavy make test`, which waits for one of a few
  shared slots (`AUTO_TEAM_HEAVY_SLOTS`, default a quarter of the CPU cores, since pytest, mypy,
  vitest and `tsc` each use several). Every heavy command runs at nice 10 in the systemd user slice
  `auto-team-heavy.slice`, which caps them together at `AUTO_TEAM_HEAVY_CPU` percent of one core
  (default 70% of the machine) with a low CPU weight, so tests and builds can't starve the agents or
  the desktop. The agents themselves run at nice 5. The integrator's gates don't wait.
- **Keeping a laptop responsive:** more builders than the gatekeeper and integrator can land only add
  load, so size the team to what lands (watch `T queue`: a long queue of reviewed items means fewer
  builders would do); make the fast gate not repeat checks (`@fast-gate`); and close the view when
  you aren't watching, since redrawing every agent's screen costs about a core.
- `[stack]` items are implemented by builders too: they write the code and the live tests, and the
  submit note lists the exact live checks, which the integrator runs in its batch gate.
- **CI fixes need no local containers,** so anyone can claim them. The agent reads the failed run with
  `gh`, fixes it, pushes only its own `team/<item>` branch, runs the workflow on it with
  `gh workflow run <workflow> --ref team/<item>`, deletes the remote branch once it passes and submits
  with the run URL. The integrator doesn't debug CI; it notes failing runs on main in the progress
  file and keeps gating.
- **Pre-review.** `T review` hands an agent the oldest queued item that isn't its own. The reviewer
  rebases it onto main on a `review/<item>` branch, resolves conflicts, gets `make test` green, checks
  the item against its acceptance criterion and fixes small problems. It then marks the item
  `reviewed`, or rejects it back to its author.

### Fast lane and batch gating

Most items don't need the live stack, so they shouldn't wait for it. Items **not** tagged `[stack]`
or `[tester]` take the **fast lane**: once reviewed, `T land` (no arguments) takes every reviewed fast
item, oldest first, up to `@land-max` (default 6), merges them onto main, runs the
fast gate once for the whole group (`@fast-gate`, default `make test`) in a CPU slot, rerunning it once if it fails so a
timing flake under load doesn't reject a good batch (`@gate-retries N`, default 1; a real fault fails
every run), moves main forward, marks them DONE,
pushes and accepts them. A roster `gatekeeper` does this full time; without one, the integrator does it
before each batch. If the gate fails with several items, `T land` narrows the group down itself:
it halves it until the culprit fails alone, lands the items that pass on the way, then gives the
rest one more try without the culprit (if they fail too, main or a flake is the likelier cause, so it
stops and leaves them queued). Items that conflict are left out. It prints LANDED, CONFLICT and
FAILED lines, and the gatekeeper rejects the culprit with the evidence. `T land --only <item>...`
lands exactly the named items. Landings take a lock, so they never race each other or the
integrator. The integrator's live batch is time-capped (`@batch-cap`, default 60 minutes; `T queue` and
the `lead` tile show its age): past the cap it stops debugging, rejects the items a failing check
points at, turns a failure no item owns into a P0 backlog item, and lands the rest. The cap is enforced, not
just asked for: git hooks in the repo (`pre-merge-commit`, `pre-commit`, written only where the
project has none of its own) refuse new item merges into an over-cap `team/batch`, while merging
main in stays allowed, and refuse any other commit on it except reverts and `docs/goals/` edits (a
failing item goes back to its builder instead of being debugged on the batch). The autopilot
reminds the integrator through its inbox once the batch passes the cap, and 30 minutes past it ends
the integrator's session (at most once every 30 minutes) with a note to land, reject or file what's
there. It never ends it in the middle of a test, gate, build or stack command, so the run isn't
wasted; a running command holds the restart off for at most 45 minutes. The note carries the
FAILED lines and test summaries from the ended session's output, and from the second ended session
on the same batch it says not to rebuild the stack or rerun the full suites, only the failing tests.
A failure in a test whose file and covered code no batch item changed (`git diff --stat
main...team/batch -- ...`) is main's, typically a fast-lane landing the live gates never ran on:
the integrator files it as a P0 item and lands the batch anyway instead of bisecting.

Because the fast lane moves main at any time, **nobody checks out main**: the integrator works on
`team/batch` and the others on their own branches.

The **live lane**, `[stack]` and `[tester]` items, is gated in batches because live gates are slow:

1. `git switch -C team/batch main`, then merge up to about 12 queued items, oldest first. When more than
   20 are queued it takes up to about 25, reviewed ones first, so one gate run covers more work.
   Reviewed items get a skim and the rest a full review. It runs `make test` along the way and rejects
   any item that breaks it.
2. Run the full live gates once on `team/batch`.
3. If they pass: record the evidence in the progress file on `team/batch`, then
   `T land-batch <item>...`. It merges any newer main (fast-lane landings) into the batch, moves main
   to it, marks the items DONE, pushes and accepts them. The integrator then deletes the merged
   branches and starts a fresh session (`T fresh`).
4. If they fail: find the culprit (rebuild without it, or bisect), reject it with the evidence and gate
   the rest again.

One integrator gates the live lane for the whole team. With most items in the fast lane, batches stay
small, and dependants of fast items unlock within minutes instead of waiting hours for a live gate.

### Checking the drawn pages

A test suite can pass while a page is unreadable: one block closed in the wrong place, and the text
beside it is squeezed into a column a word wide. If your project builds web pages, you can have every
landing draw them in a real browser first and refuse the item that breaks one. It is off until the
roster has an `@render` line, and only then does the machine that runs the team need a browser: a
Chromium or Chrome on `PATH`, or the one `npx playwright install chromium` downloads.

**What it finds.** `team-render.py`, the checker that comes with Auto-OMP, loads every `.html` file of
a built site at each width and in each colour scheme you name, and looks for three things:

- **`wider than the window`**: the page can be scrolled sideways.
- **`squeezed text`**: a text of four words or more is drawn about one word a line, on four lines or
  more.
- **`differs from its approved picture`**: only for the pages you have approved a picture of (below).

**What it can't see.** The first two find a page that is too wide and text squeezed to about a word a
line, and nothing else. An ugly page that isn't collapsed passes: wrong colours, blocks on top of each
other, a missing section, a gap where a picture should be. They leave some things alone on purpose:

- a page that cuts off what sticks out (`overflow-x: hidden` or `clip` on `html` or `body`) can't be
  scrolled sideways, so it isn't too wide, even if something is cut off at its edge
- narrow table cells, and lines the author broke (`<br>`, an address, a list of days)
- a page that sends the browser on to another is measured as it stood; the other page isn't followed

Images that load only when they are scrolled to are loaded before the page is measured. The checker is
for pages a browser can load from a directory. A site that needs a running backend needs a command of
its own in `@render`.

#### Turning it on

For a static site that `npm run build` builds into `sites/recreation/dist`:

```text
@fast-gate npm test && npm run build
@gate-timeout 20
@render python3 /home/you/Auto-OMP/team-render.py check --site sites/recreation/dist --approved docs/design/approved --out "$AUTO_TEAM_SHOTS"
@render-paths sites/ docs/design/approved/
@protect docs/design/approved/
```

- **`@render <command>`** runs in the landing's checkout at `T land`, `T land-batch` and `land-commit`,
  after the fast gate. Any command will do; only its exit status counts. 0: nothing found. 1: it
  found something, and what it printed is the evidence. Anything else, or running past
  `@gate-timeout`: it could not run. A command that ends with 1 for another reason blames an item for
  it, so write `(npm run build || exit 2) && python3 ...` if it builds something first.
- **Several sites** need a `--site` each: `--site sites/recreation/dist --site sites/haptic/dist`. A
  pattern doesn't work: the shell turns `--site sites/*/dist` into one `--site` and stray words, and
  the check can't run.
- **`@gate-timeout <minutes>`** is off by default, and without it a command that hangs holds up every
  landing for good, with nothing in `status`. Set it well above what the gate takes when the machine is
  busy: it ends a run of the gate, or of the check, that takes longer.
- **`@render-paths <path>...`** runs it only for landings that change one of these paths. Without the
  line it runs at every landing.
- **`@protect <path>...`** names files that only you may change. A check against approved pictures is
  worth nothing if the agent whose page is refused can replace the picture. The line is useful
  without `@render` too, for deploy scripts for instance. `T submit` and `T reviewed` refuse a branch that
  changes such a file, `T land` leaves the item out (`PROTECTED: ...`) and `T land-batch` refuses the
  batch; each names the files. `land-commit` is yours and lands them. The architect and the
  autopilot's planner are not bound by it, because they commit to `main` directly.

  ```text
  auto-team: team/c1-004 changes files the team may not change: docs/design/approved/recreation/capabilities--390--light.png. Take them out (git checkout main -- <file>, then commit) and submit again. If the item cannot be done without them, T tell lead what is needed: the operator changes those files.
  ```

The agents learn all this from their goals, which are written when the team starts, so use a changed
roster with your next `start`. Run `doctor <repo> @team.roster --gate` before it: it says whether the
command, the browser and the paths are right, and runs the check once on `main`.

**How paths are read.** `@render-paths` and `@protect` take git's pathspecs, from the top of the
repository. `docs/design/` is everything below that directory, and several lines of one kind add up.
Four things surprise:

- A space ends a path. Write a name that has one as a pattern: `docs/my?dir/*` for `docs/my dir/`.
- `*` also matches `/`, so `docs/*.png` is every `.png` below `docs/`, however deep.
- `docs/**/*.png` does not cover `docs/top.png`. `:(glob)docs/**/*.png` does.
- A `#` starts no comment on these lines: `@protect ops/ # scripts` also protects `scripts`.

`doctor` and `start` refuse a path that git doesn't take. If one gets into the roster of a running
team, `status` and the view say so (`problem: roster: git does not take the @protect line ...`) from the
first time an agent runs into it until you have corrected the line. Until then such an `@protect`
line stops every `T submit`, `T reviewed` and landing, and such an `@render-paths` line has the check run
at every landing.

**Which browser.** The checker uses `AUTO_TEAM_CHROME`, else a Chromium or Chrome on `PATH`, else the
newest one Playwright downloaded. The agents don't get your shell's variables, so if you need
`AUTO_TEAM_CHROME`, put it in the roster: `@render AUTO_TEAM_CHROME=/opt/chromium/chrome python3 ...`.
`team-render.py browser` starts the browser and says which it is:

```text
/home/you/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell HeadlessChrome/159.0.8154.6
```

Name the browser in the `@render` line once you have approved pictures, and approve with the same one:
`AUTO_TEAM_CHROME=<that path> python3 ~/Auto-OMP/team-render.py approve ...`. The newest browser in
Playwright's cache changes when anybody, an agent too, installs a newer one, and approved pictures are
only compared with pages drawn by the browser that made them.

#### Running it by hand

```bash
python3 ~/Auto-OMP/team-render.py check --site sites/recreation/dist
```

This is what it prints for a page whose text column has collapsed (the first two of 16 lines), with
exit status 1. A clean site prints nothing and exits with 0; 2 means that it could not run, and why
is on stderr.

```text
recreation /capabilities/ 1440 light: squeezed text: 13 words on 13 lines in a column 0 px wide: li.net > div.net__body.prose > p "Static and dynamic analysis of binaries, incl..."
recreation /capabilities/ 1440 light: squeezed text: 5 words on 5 lines in a column 22 px wide: li.net > div.net__body.prose > p.todo "TODO(owner): add representative engagement de..."
```

A line gives the site, the page, the width and the colour scheme, then what was found, the element it
was found in and its first words. A site is called after its directory, or after the one above it if
that is `dist`; `--site <dir>=<name>` gives it another name. Repeat `--site` for several sites. The
widths are 1440 and 390 pixels and the schemes light and dark unless you say otherwise
(`--widths 1440,390,320`, `--schemes light`). `--out <dir>` keeps a picture of each page that has a
finding. `team-render.py --help` has the exact rules.

#### Approving a picture

Approve a page once its design has settled and you want to sign off every change to it. In a clone or
worktree of your own, on a branch from `main`, build the site and take the pictures:

```bash
npm run build
python3 ~/Auto-OMP/team-render.py approve --site sites/recreation/dist --page /capabilities/ --approved docs/design/approved
# docs/design/approved/recreation/capabilities--1440--light.png
# docs/design/approved/recreation/capabilities--1440--dark.png
# docs/design/approved/recreation/capabilities--390--light.png
# docs/design/approved/recreation/capabilities--390--dark.png
# docs/design/approved/BROWSER
```

Look at them. The checker holds every later version of the page to these pictures, so a fault you miss
here is approved with the rest. Then commit all five files, fetch the branch into the team's repo and
land it:

```bash
./auto-team.sh land-commit ~/code/my-app approve/capabilities
```

From then on a landing is refused when more than 0.5% of the picture's pixels differ (`--tolerance`
sets another share) or the page has another height or width:

```text
recreation /capabilities/ 390 light: differs from its approved picture: 0.6% of the picture differs, within 76,940 289x42: recreation/capabilities--390--light.png
```

What that costs you:

- **Every later change to an approved page has to be approved again, the wanted ones too.** The team
  can't do that itself. The new picture can't land before the new page, nor the page before the
  picture, so land them together: branch from the item's branch (`team/<item>`, or `review/<item>` if
  its reviewer added commits), build, `approve`, commit and `land-commit` that branch. If the item is
  still in the queue, the next `T land` marks it DONE. If it was sent back, its author has nothing
  left to hand in, so close it: `auto-team.sh release <item>` in the author's worktree, then
  `auto-team.sh wontfix <repo> <item> "landed with its new picture"`.
- **Pages without a picture aren't compared**, and a change smaller than the tolerance isn't found: a
  few words on a long page can be under 0.5%.
- **The pictures belong to one machine and one browser.** Another browser or other fonts draw the same
  page differently, so approve on the machine that runs the team. `BROWSER` holds the browser's
  version. After a browser update the check can't run until you have made every picture again
  (`approve --all --approved docs/design/approved` with a `--site` for each site), looked at them and
  landed them.
- A page that moves by script, or shows a video or an animated image, can differ from its own picture.
  Don't approve such a page.

#### What happens at a landing

**A finding is a failed gate.** `T land` narrows the group down as it does for the fast gate, lands
the items that pass and names the one that doesn't. The gatekeeper sees this, and rejects the item with
the findings, which its author can act on (the lines in the middle are left out here):

```text
narrowing down: trying c1-001
...
LANDED: c1-001 (main 401c310)
recreation /capabilities/ 1440 light: squeezed text: 13 words on 13 lines in a column 0 px wide: li.net > div.net__body.prose > p "Static and dynamic analysis of binaries, incl..."
...
FAILED: c1-002 fails the page check alone (full log: /home/you/code/my-app/.git/auto-team/land-1798157759.log; its pictures: /home/you/code/my-app/.git/auto-team/shots/1798157759-c1-002). If c1-002 is at fault: T reject c1-002 "<the failing test and output, or the page check's findings>"; if main or a flake is (the failure has nothing to do with c1-002): rerun T land, and if it persists T tell lead the evidence.
```

At `T land-batch` the integrator gets the findings and `main` stays where it is:

```text
auto-team: the page check found problems with team/batch, so main is not moved (full log: /home/you/code/my-app/.git/auto-team/land-batch-1798157771.log; its pictures: /home/you/code/my-app/.git/auto-team/shots/1798157771-c1-002): reject the item at fault (T reject <item> "<the finding>") and take it out of the batch (git revert -m 1 <its merge>), or fix it on the batch, then T land-batch again.
```

A finding that is already on `main`, for instance after `land-commit --no-gate`, fails every landing that
changes `@render-paths` until it is fixed on `main`.

**A check that could not run blames nobody.** No browser, a site that wasn't built, a page that didn't
load within 15 seconds, the time limit: the items that change `@render-paths` stay in the queue, and
the others in the same landing still land. The gatekeeper runs the command at the end of the line,
which tells the integrator:

```text
PAGE CHECK COULD NOT RUN: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2). Held back: c1-003. Nothing is wrong with them: leave them queued, a T land takes them once the check runs. Pass this on once: T tell lead 'the page check could not run: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2). Held back: c1-003. Nothing is wrong with them.'
```

For 10 minutes after each check that could not run, `T land` fills its group with the items that need no
check, however many older ones are waiting for it, and `T wait` doesn't wake the gatekeeper for those
alone. After that, or when nothing else is left to land, they are tried again.

`status` and the view show it to you as the team's problem. Fix the cause and run
`doctor <repo> --gate`: once the check runs there, the problem line goes and the next `T land` takes
the items. A landing whose check runs ends it too. To let work through without the check, take the
`@render` line out of the team's roster (`~/.omp/auto-team/<repo>/roster`).

```text
  problem: page check: could not run for c1-002: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2) — fix the @render command (auto-team.sh doctor /home/you/code/my-app --gate runs it); until it runs, nothing that touches sites/ docs/design/approved/ lands
```

**What was built before it.** At `T land` and `land-commit` the fast gate has just run in the same
checkout, so the check can use what the gate built. At `T land-batch` nothing was built just before:
the check sees what the integrator's checkout holds, which may be old. If items tagged `[stack]` can
change your pages, build in the command: `@render (npm run build || exit 2) && python3 ...`.

**Where the pictures are.** With `--out "$AUTO_TEAM_SHOTS"`, the pages with a finding are kept in
`.git/auto-team/shots/<time>-<items>/`, next to the approved picture they differ from
(`...--approved.png`). They are for you; no agent is asked to look at them. When the autopilot plans
the next cycle it moves them to `.git/auto-team/archive/<time>/shots/`. Of the archives that have
pictures, the three newest keep them. What can't be deleted (a command that runs as root made it) is
named in `pilot.log`, for you to delete.

**How long it takes.** On our machine, 31 pages at three widths in light and dark (186 page loads) took
8 to 11 seconds, and the same pages at two widths, each compared with an approved picture (124
pictures), 20 to 22. How long a landing takes has no fixed limit: each run of the gate and each run of
the check waits for a CPU slot and then has the whole `@gate-timeout` to itself (and 30 seconds more if
it ignores being told to stop), a gate that fails is run again up to `@gate-retries` times, and
`T land` repeats both for each smaller group while it looks for the item at fault.

### Steering a running team

Three commands let you change course without stopping the team, editing the backlog by hand or
checking out main. Each one waits for a landing in progress, commits straight onto main, pushes it
and leaves a line in the team log (`status` shows the latest). They work on a stopped team too, and
like a landing they refuse while some checkout has main checked out.

**Add work.** An item is a backlog line without its checkbox and id: the area, the size (`S`, `M` or
`L`), the priority (`P0`, `P1` or `P2`), `[stack]` or `[tester]` if it needs the live stack or the
integrator, then the title, a long dash and the acceptance criterion (which may start with
`needs: <ids>.`). Give several items, or `@file` with one item per line.

```bash
./auto-team.sh add ~/code/my-app \
  "api, M, P1: Rate-limit the login endpoint — a sixth attempt within a minute gets a 429" \
  "web, S, P2 [stack]: Say when to retry — needs: c8-012. The login form shows the wait"
# added to docs/goals/cycle-8/BACKLOG.md on main (3f2a9c1): c8-050 c8-051
```

The items go at the end of the newest cycle's backlog with the next free ids, which the command
prints; items the integrator has filed on `team/batch` that haven't landed yet count as taken. If
one item is malformed, none is added. A title or criterion can't contain `DONE(`, `WONTFIX(`,
`BLOCKED(`, `[stack]` or `[tester]`, because the team would read those as the item's state or lane.
Every agent still running gets a message, so agents sitting in `T wait` wake up and find the items
in `T todo`.

Late in a cycle, mind the warning: once the integrator has completed the cycle's goal, the items
are still added but will most likely not be built in that cycle. The planner of the next cycle reads
the old backlog and may take open items up, but it chooses freely and nothing carries them over, so
check the next backlog and add them again if they are missing.

**Drop work.** `wontfix` closes an open item with your reason. It counts as DONE from then on:
nobody can claim it, and items that `needs:` it are no longer held back.

```bash
./auto-team.sh wontfix ~/code/my-app c8-031 "replaced by c8-050"
```

It refuses an item somebody has claimed or handed in for review, and names who: that work has to be
released or rejected first, or left to land. An agent claiming the item at the same moment either
gets there first, and `wontfix` refuses, or is refused itself.

**Land your own work.** `land-commit` takes a branch or commit that is in the repo (fetch it there
if you work in a clone of your own), merges it onto main, runs the team's fast gate on the result (and
its page check, if the roster has one) and, if it passes, moves main there. `--no-gate` skips both.
It goes round the team's review and `@protect`, so it is refused in an agent's session: agents land
with `T submit`, and the integrator with `T land-batch`.

```bash
./auto-team.sh land-commit ~/code/my-app hotfix/login
./auto-team.sh land-commit ~/code/my-app 4be7d20 --no-gate   # you have already tested it
```

On a merge conflict or a failing gate it prints the end of the output, exits 1 and leaves main as it
was. The merge and the gate happen in a temporary checkout beside the repo (`<repo>-land.*`, with
the repo's `.env`). It is a fresh checkout: a gate that relies on installed dependencies or build
output has to produce them itself, or you test the merge yourself and pass `--no-gate`.

The checkout is removed when the command ends, also when it fails or is interrupted (Ctrl-c, `kill`,
a dropped SSH connection): the gate is stopped first, and main stays as it was. Only a `kill -9` or
a power loss leaves it behind, possibly with the gate still running in it. That blocks nothing;
stop the gate if it runs, then remove the checkout with
`git -C <repo> worktree remove --force <repo>-land.XXXXXX`.

### Fresh sessions and context size

A long-lived agent accumulates its whole history: after a day, contexts of 300k-700k tokens are
normal on a 1M-token model, every turn re-reads them, and old history causes drift. So:

- **One item per session.** `submit`, `reviewed`, `reject`, `audited` and `land` end the agent's omp
  session about 20 s later, and its runner starts a fresh one from the role goal. Claims, branches, the
  worktree and the inbox carry over, and `T mine` shows a fresh session any unfinished claim or
  review; `T review` hands it that review again before any other, and hands a session that is about to
  end none. The integrator runs `T fresh` itself after each batch. `@fresh off` in the roster (or
  `AUTO_TEAM_FRESH=0`) turns this off.
- **A context cap.** The team's omp overlay sets `compaction.thresholdTokens` to `@context-cap`
  (default 150000), so a long item compacts instead of growing without limit.

### Keeping tool habits

Rules written in the goal hold for a whole session, but habits fade: in a long turn an agent drifts from
omp's `read`, `grep` and `glob` to `cat`, `rg` and `ls` in the shell, one call at a time. omp sends the goal
again only when the agent ends its turn, which can take hundreds of calls. Two options work against
that. Both are off by default, for teams and for solo runs:

| | Team (a line in the roster) | Solo run (when you `start` it) |
| --- | --- | --- |
| Reminder card | `@remind general` | `AUTO_OMP_REMIND=general` |
| Your own card | `@remind ops/card.md` (from the top of the repo) | `AUTO_OMP_REMIND=card.md` |
| How often (default 15) | `@remind-every 15` | `AUTO_OMP_REMIND_EVERY=15` |
| Strict lookups | `@lookups strict` | `AUTO_OMP_LOOKUPS=strict` |

- **The reminder card** is a short text at the end of every agent's goal that comes back every 15 tool
  results while the agent works. It arrives beside a tool's output, so nothing is interrupted. The
  general card ([`remind-card.md`](remind-card.md)) is about looking things up with the right tool and
  asking for several things at once. Write your own for what your agents forget, such as which skill to
  use before which work; copy the general lines into it if you want those too. Keep it to 5 to 10 lines:
  every repeat stays in the context.
- **Strict lookups** refuses a shell command that only looks something up (`cat`, `head`, `tail`, `nl`,
  `sed -n`, `grep`, `rg`, `find`, `ls`) and names the tool to use instead. A filter behind a pipe
  (`make test | tail -5`) still works. It switches on omp's bash interceptor, so omp's built-in rules
  apply too: `sed -i` goes to `edit`, `echo ... > file` to `write`, and a dev server or watcher has to be
  started as a named service. It only covers shell commands; skills and other habits need the card.

What they did in a trial of 16 runs (one agent, the same four backlog items each time, about 60 model
calls a run, DeepSeek V4.1 Flash, four runs per row):

| | Lookups with the proper tools | First half, second half | Tokens per run | Time per run |
| --- | --- | --- | --- | --- |
| Neither | 21% | 27%, 9% | 7.4M | 42 min |
| The card in the goal only | 66% | 76%, 54% | 8.6M | 46 min |
| The card, repeated | 84% | 86%, 78% | 9.7M | 48 min |
| Strict lookups, no card | 100% | 100%, 100% | 10.2M | 52 min |

So both cost tokens (most of them cached) and time, and whether the work itself gets better is not shown.
Both together, other models and cards about skills were not tried.

They take effect at the next start of the team or run. The architect gets them as well; the autopilot's
planner and Claude Code runs (`auto-claude.sh`) do not. `doctor` says which are on, and fails a card that
is missing or empty. A run keeps a copy of its card, so a changed card also counts from the next start. The
agents can edit a card in the repo: name it in `@protect` if only you should.

A `start` by hand refuses a roster whose card is missing or whose setting makes no sense. The autopilot
starts its next cycle anyway, and so do you with `AUTO_TEAM_PREFLIGHT=0`: that line is left out, and
`status` and the view say so until a start has nothing to leave out:

```text
  problem: habits: the team runs without it: @remind: no such card, or nothing in it: /home/you/code/my-app/ops/card.md (it takes 'general', or a file in the repo) — put that right (the card, or the line in /home/you/.omp/auto-team/my-app/roster); it counts from the next start
```

### How it runs

- Each agent is an `auto-omp.sh` run (its own systemd service and tmux server) with
  `AUTO_OMP_AGENTS=1`. Subagents are off: the team passes an overlay config that sets
  `task.maxRecursionDepth: 0`, which removes omp's `task` tool, so a roster of N is exactly N agents,
  and the context cap (`~/.omp/auto-team/<repo>/omp.yml`).
  Teams of more than 6 start their agents 2 seconds apart.
- Starting a team stops a solo run on the same repo; the integrator picks up any uncommitted work.
- Each agent's goal is its role prompt (kind, role, lanes, the team list and the loop) followed by your
  goal. They are written to `~/.omp/auto-team/<repo>/` (`tester.md` for the integrator, `<name>.md` for
  the others, `goal.md`, and a copy of the roster). The team's settings are in
  `~/.omp/auto-team/<repo>.team` (`AUTO_TEAM_HOME` moves both).
- Coordination state (claims, review queue, review locks, inboxes, audit marks, CPU slots, event log)
  lives in `.git/auto-team/`, shared by every worktree. The agents call these subcommands themselves:

  | Command | Used by | Does |
  | --- | --- | --- |
  | `todo` | everyone | list the items you can claim now, in the order of your lanes |
  | `claim <item>` / `release <item>` / `claims` | everyone | take, give back or list items |
  | `submit <item> "<note>"` | everyone but the integrator | queue a branch for the integrator (must be `team/<item>`, ahead of main) |
  | `mine` | everyone | your claims, and which are still in progress |
  | `queue` / `next` | integrator, gatekeeper | list the review queue with each item's lane / show the oldest entry |
  | `land [--only] [<item>...]` | gatekeeper (or integrator) | land every reviewed fast-lane item (up to `@land-max`) under one fast gate, narrowing down failures itself: merge, gate, move main, mark DONE, push |
  | `land-batch [<item>...]` | integrator | move main to the gated `team/batch` and mark its items DONE |
  | `fresh` | everyone | end this session; a fresh one starts from the role goal |
  | `accept <item>` / `reject <item> "<why>"` | integrator, reviewers | close an item / send it back to its author |
  | `review` / `reviewed <item> "<notes>"` | everyone but the integrator | pre-review a queued item on `review/<item>` |
  | `inbox` / `tell <agent> "<message>"` | everyone | read your messages / message another agent |
  | `wait` | everyone | block until there is something to do (at most 5 minutes) |
  | `heavy <command...>` | everyone but the integrator | run a heavy command in a shared CPU slot |
  | `audit` / `audited` | auditors | commits on main since the last audit / mark them audited |

  The full log is `.git/auto-team/log`.

### Watching the team: `view`

`view` opens the overview, which fits an 80x24 (or narrower) SSH terminal:

```text
app  BUILDING  up 2h05m  cycle 4  autopilot on
! coder1: auth: Invalid API key — fix the key, then retry
workers 2 running 1 waiting 1 BLOCKED 0 FAILED 0 stopped
tasks 10/40 done · 2 in progress · 3 queued (1 reviewed) · 2 blocked
  agent  state    item    for  model           doing
  lead   gate     batch…  12m  fake/strong     Running the live gates
> coder1 BLOCKED  c4-015  31m  fake/balanced   auth: Invalid API key
```

`cycle` is the cycle the team is working on: the N of the newest `docs/goals/cycle-N`, as in its item ids.

The second line is the team's most pressing problem. A push that origin rejects comes first: when a
landing can't push, the line (and `status`) says how many commits `main` is ahead of origin and quotes
git's reason, followed by whatever else is wrong. It stays until a push succeeds, a later landing's or
one you make by hand. The work is landed locally in the meantime.
A [page check](#checking-the-drawn-pages) that could not run shows there too, and so does a line of the
roster that git refuses, each followed by whatever else is wrong.

Token counts are measured, for each agent's current session. Cost is omp's own estimate from its price table.

| Key | Does |
| --- | --- |
| ↑ ↓ (or j k, or a click) | select an agent |
| Enter | open that agent's live session in a window |
| l | follow its logs (Ctrl-c closes them) |
| c / r | cancel / retry it, after y. Offered only when the runner can do it |
| g | the grid: every agent's live screen at once |
| s | the system panel on / off |
| m | order its processes by memory, and back to CPU |
| ? | all keys and what the states mean |
| q | detach; the agents keep running, and `view` comes back to the same place |
| Ctrl-a o, Ctrl-a g, Ctrl-a ? | the overview, the grid, the help, from any window |
| Ctrl-a + / Ctrl-a - | one more / one fewer tile per page of the grid |
| Ctrl-a t | type the number of tiles per page, 1 to 32 |
| Ctrl-a n / Ctrl-a p | the grid's next / previous page |

An agent's screen has one size. While you have an agent's own window open in front, its screen is the size
of that window; otherwise it is the size of its tile in the grid, so the grid shows each screen whole. The
change takes a moment when you move between the two.

The overview is always there to come back to: if its program ends it starts again within a few seconds,
and if its window is closed it is built again.

The top bar has the same as buttons. **BLOCKED** means the agent's calls keep failing with an error that
retrying can't fix (a refused key, billing, an unknown model): fix the cause, then press r. **FAILED** means
the runner gave up starting it. `retrying` is a temporary provider error; the runner tries again by itself.

- `cancel` stops the agent and the tests it started through `T heavy`. Its claim, branch and worktree are
  kept, and `retry` continues the same session. It is refused while a landing is in progress.
- **The grid** (`view --grid` opens it directly): click a tile to enlarge it, then clicks and typing go to
  that agent; "◀ All agents" shrinks it back. The agent buttons are coloured by state. The grid shows up to 32
  agents at once in even tiles, laid out for the terminal's size; `view --grid 4` (or any number from 1 to
  32) shows that many per page, with ◀ ▶ to page through the rest. Mirroring every agent's live screen
  costs CPU (fewer tiles cost less), so close the window (Ctrl-a &) when you aren't using it.
- **The system panel** (the overview only, never the grid) shows the host under the agents, in the
  rows they leave free: the busiest processes on the left and, to their right, the meters over a cell
  for each CPU thread.

  ```text
      pid  cpu%    mem  agent   name       cpu  17%        ███░░░░░░░░░░░░░░░░░  load 2.8 4.0 6.7 · 32 cores · 64°C · ccd 64° 40°
  2818263    53   260M  pure_b  node       mem  16.1/125G  ███░░░░░░░░░░░░░░░░░  avail 109G · swap 46.5M/8.0G
  2692371     8   432M  hap_b   omp        gpu  3%         █░░░░░░░░░░░░░░░░░░░  amd · vram 17.3/31.9G · 24°C
  2725691     8   491M  flex_b  omp        disk 31.2G/1.8T ░░░░░░░░░░░░░░░░░░░░  /work · net ↓28.9K/s ↑143K/s
   100834     6   4.7M  -       btop        0 ███████████░░░░░░░░░  53%    8 ██░░░░░░░░░░░░░░░░░░   8%   16 ███░░░░░░░░░░░░░░░░░  17%
  2818486     5  70.2M  pure_b  npm         1 █████████████░░░░░░░  65%    9 ██░░░░░░░░░░░░░░░░░░   9%   17 ███░░░░░░░░░░░░░░░░░  15%
  ```

  `cpu` is the whole machine, with the load averages and its temperature. The temperature is the
  package's, followed by what the sensor reports beneath it: each chiplet (`ccd`) on AMD, the range
  over the cores on Intel. The thread cells are numbered down each column, and on an Intel host with
  one CPU each cell ends with its core's temperature; AMD has no sensor per core. A process's `cpu%`
  is of one core, so it can pass 100, and `agent` names the agent whose worktree it runs in (the
  integrator for the main checkout). `disk` is the filesystem holding the repo, and `net` counts the
  physical network cards. A GPU line appears for each AMD, Intel and Nvidia card: AMD and Intel are
  read from `/sys` (Intel's figure is the time it was not idle), Nvidia through `nvidia-smi`.
  The two halves need a terminal 131 columns wide; a narrower one has the meters above the processes,
  with the threads as a one-row strip (`thr`), which is also what a host with more threads than fit as
  cells gets. Agents come first: a shorter terminal shows fewer processes and thread rows, then only
  the meters, and a full team at 80x24 leaves the panel no room. It is read every 2 seconds on Linux
  only and costs under 1% of one core while it is on, also when another window is showing, so `s`
  turns it off.
- **⚡ and 👁 monitors** (top bar, on terminals at least 170 columns wide, or 220 in the grid): the workers' and the advisors'
  input, output and cached tokens/s and cache hit rate over 5 minutes, for each LLM provider
  (for example `openscale` and `openai`), kept apart because an advisor sends the agent's whole
  context, often to another provider.

The view only shows state; closing or killing it changes nothing. It reads the claims and queue in
`.git/auto-team`, the runner's files and omp's session records, never the agents' screens. It runs on its
own tmux server with its own settings (your `tmux.conf` isn't loaded there).

**Without tmux windows:** `status` prints the same per agent, `status <repo> --json` gives the whole snapshot
for scripts, and `logs` and `report` are plain text. (The agents themselves still each live in a tmux server.)

`auto-team.sh rate <repo> [seconds] [--watch | --short | --short-advisors]` prints the same figures in
detail (default: the last minute): workers and advisors on separate lines, each with uncached input,
cache reads and writes, output, hit rate and providers, then one line per LLM provider with its
in/out/cached tokens/s (and an `each llm` summary across workers and advisors), and a bar per agent. `--short` and
`--short-advisors` are the two one-line monitors (default: the last 5 minutes), with one segment per
LLM provider (input, output, cached, hit rate). It reads token usage from omp's
session files, so it is the real rate, not a sum of the live counters (which only show while an agent
is streaming).

The view's keyboard prefix is Ctrl-a, so Ctrl-b still reaches the agent's own tmux. Ctrl-b d detaches
only that mirror, and it reattaches.

## Autopilot: the next cycle starts by itself

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It reads the repo
(docs, progress, backlog and blockers files, git log, the previous goal) and commits two files:

- `docs/goals/cycle-N/GOAL.md`: the mission, the loop, the gates, a milestone tag every 10 items and
  the Definition of Done
- `docs/goals/cycle-N/BACKLOG.md`: 30 to 60 prioritised items in the form
  `- [ ] cN-NNN (<area>, S|M|L, P0|P1|P2): <title> — <acceptance criterion>`. `[stack]` marks items that can't
  be checked without real running services (browser tests that stub the backend can), and `[tester]` marks items only the integrator may do.

It fails if the backlog has fewer than 10 open items.

The planned backlog is then held to the planner's format, as `doctor --handoff` holds one (see
"Before you start: doctor"). If a line fails, the planner runs once more, on the list of problems.
If one still fails after that, `auto-plan.sh` prints the lines and the `GOAL.md` path and exits with
status 3; with fewer than 10 open items it is no plan (status 1), whatever else is wrong with it.

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes, from 10
  minutes after the team starts, it reads each agent's goal state from omp's session file
  (`auto-omp.sh goal-state <dir>`). It runs the handover once the integrator has completed its goal and
  either every other agent has too, or the board (claims, queue, fresh review locks, inboxes) has stayed empty
  for 10 minutes. The second case stops an agent that keeps its goal open with nothing left to do from
  blocking the next cycle. The handover:
  1. stop the team and archive the old claims, queue, review locks and inboxes, and the page check's
     pictures (the three newest archives that have some keep them)
  2. put the checkouts back on main
  3. plan the next cycle and restart the team on it

  If planning fails, it tries again 20 minutes later. Log: `~/.omp/auto-team/<repo>/pilot.log`.
  `stop` turns the pilot off and `resume` turns it back on. Disable it with `AUTO_TEAM_AUTOPLAN=0`, or
  cap it with `AUTO_TEAM_MAX_CYCLES=N`.

  After status 3 the pilot holds the team back only for what a plain `doctor` fails: a line the
  team's tools would not see, an id used twice, needs that cannot hold. Then `status` and the view
  show the first such line and what to do:

  ```text
    problem: autopilot: the plan for cycle 2 is not in the team's format: line 11: the team would not see this item; an item starts at the first column with '- [ ] <id> ': - [ ] c2-011 (core, S, P0): Indented — it does what — fix /home/you/code/my-app/docs/goals/cycle-2/BACKLOG.md on main; the team starts when it passes (auto-team.sh doctor shows every problem)
  ```

  `doctor <repo>` lists the lines to fix; commit the fix on `main` and the team starts within 2
  minutes. The pilot plans nothing meanwhile: a new plan would take the next cycle number and leave
  this one behind. Lines that are only out of the planner's format (an unknown tag, another cycle's
  id, a misplaced `needs:`) don't hold the team back: the pilot logs them and starts it.

  While a `start` of the team is under way the pilot leaves the team alone, and it goes on doing so
  when that start ends before every agent is running, whether the pilot ran it (a worktree that
  can't be made, the agent budget taken) or you did. It plans and starts nothing more, and the
  problem line gives the reason and the command to run once that is fixed:

  ```text
    problem: autopilot: the team did not start: fatal: '/home/you/code/my-app-coder1' is a missing but already registered worktree; use 'add -f' to override, or 'prune' or 'remove' to clear (all that this start printed is in /home/you/.omp/auto-team/my-app/pilot.log) — fix that, then: ./auto-team.sh start /home/you/code/my-app @/home/you/code/my-app/docs/goals/cycle-2/GOAL.md
  ```

  Only a `start` that gets through ends the wait. `resume` does not: such a team has no run of its
  cycle to continue, so `resume` starts nothing and prints the same `start` command. After a start
  of your own that ended early, the reason is where you ran it.
- **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
  queued, it plans with `AUTO_PLAN_CLAUDE_MODEL`. It then queues a short goal pointing at the new plan,
  which keeps it under the `/goal` length limit. Cap it with `AUTO_CLAUDE_MAX_CYCLES=N`. It reads
  the backlog as text, so it carries on after status 3 and logs that the backlog is not in the
  team's format.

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
  - **Failing calls:** after a temporary error (rate limit, overload, network) the pause before each nudge
    doubles, up to an hour. A refused key, a billing error or an unknown model that outlasts one nudge marks
    the run BLOCKED and stops the nudges; `status` shows why, and `resume` tries again.
- **Restarts:** a session that was ended for a fresh one restarts at once. omp exiting within a minute
  of its start is restarted after 30 s, 60 s, 2 min and so on up to 10 min, and after
  `AUTO_OMP_MAX_RESTARTS` times in a row the run is marked FAILED. A reboot tries a failed run again.
- **No root:** agents run in yolo mode, so on a machine with passwordless sudo they could change the
  host. Every run puts `guard/` first on omp's `PATH`: its `sudo`, `su`, `pkexec`, `doas`, `run0` and
  `setenforce` refuse and tell the agent to record a blocker instead, and every team prompt forbids
  acting as root or changing the host. It is a guard, not a sandbox (`/usr/bin/sudo` still works);
  the real fix is not giving the agents' user passwordless sudo. It applies to runs (re)started
  after this version; `AUTO_OMP_ALLOW_SUDO=1` at start opts out.
- State and logs live in `~/.omp/auto-omp/`.

Overrides: `AUTO_OMP_MODEL` (default: omp's), `AUTO_OMP_MAX_RESTARTS` (default 10; 0: no limit),
`AUTO_OMP_WATCH_SECONDS` (how often the watchdog looks, default 60), `AUTO_OMP_AGENTS` (default 4), `AUTO_OMP_ALLOW_SUDO` (default 0), `AUTO_OMP_CONFIG` (extra omp config overlay),
`AUTO_OMP_IDLE_MINUTES` (default 10), `AUTO_OMP_APPROVAL_MODE` (default `yolo`), `AUTO_OMP_RESTART_DELAY`
(default 30), `AUTO_OMP_LOG_DIR`, `AUTO_OMP_BIN`, and `AUTO_OMP_REMIND`, `AUTO_OMP_REMIND_EVERY` and
`AUTO_OMP_LOOKUPS` (all off by default, see "Keeping tool habits").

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

## Tests and benchmark

```bash
python3 -B -m unittest discover tests          # about 17 minutes; needs git and tmux
python3 -B tests/bench.py                      # this checkout
git worktree add /tmp/base 22a2a01             # the commit to compare with
python3 -B tests/bench.py --scripts /tmp/base --trials 3 team
```

Both use a fake omp (`tests/fakes/omp`) and a fake `systemctl` in a temporary HOME, with their own tmux
sockets: no network, no charges, and nothing outside that directory is touched. The benchmark's numbers
measure the orchestration only; they say nothing about how fast or good a real model is. The tests that
draw pages need Chromium or Chrome and are skipped without one. `ui` also reports
the view updater's steady-state process starts when `strace` is available (traced separately with
`--seccomp-bpf`, so it doesn't distort the CPU figure), alongside the whole-machine count.

## Editing the scripts while runs are live

The runners, the pilot and the planner execute these scripts continuously, and bash reads a script as
it runs. Never edit one in place while it may be running: write a copy, check it with `bash -n`, and
`mv` it over the original. A running team pilot keeps its old code until
`systemctl --user restart auto-team-pilot@<repo>`; don't restart it while it is planning, because that
kills the planner. `architect` and `architect --resume` restart it themselves.

## Cautions

- Every tool call is approved, shell commands included. Only use projects that live in git, ideally with
  a remote.
- The agents commit with your global git identity (`git config --global user.name/user.email`).
- Smaller or cheaper models can mistype long absolute paths. Keep project paths short and check the work
  occasionally.
- If you point Claude Code at a third-party endpoint or a non-Claude model, Anthropic doesn't support
  that setup: tool calling and thinking behaviour depend on the provider.
