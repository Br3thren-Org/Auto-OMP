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

They are bash scripts (plus one small Python helper) with no install step: clone the repo and run them from its directory.

## Requirements

- Linux with systemd user services. To keep runs alive after you log out, enable lingering once:
  `loginctl enable-linger $USER`.
- `bash`, `git`, `tmux` (3.3 or later for the clickable team view), `python3`, and the agent CLI you use: `omp` and/or `claude` on `PATH` (or point
  `AUTO_OMP_BIN` / `AUTO_CLAUDE_BIN` at them).
- For teams: `gh` (authenticated) if your repo uses GitHub Actions, because the agents fix CI with it.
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
the agent budget: `AUTO_AGENT_BUDGET` if set, else the number in `~/.config/auto-omp/budget`, else 4.
Set it once to your provider's limit:

```bash
./auto-team.sh budget 24   # writes ~/.config/auto-omp/budget (systemd services read it too)
./auto-team.sh budget      # shows the budget and how much is in use
```

- an `auto-claude.sh` run counts as 4 (a main agent plus up to 3 subagents)
- an `auto-omp.sh` run counts as `AUTO_OMP_AGENTS` (default 4)
- a team counts as 1 per agent, so a 24-agent roster needs a budget of 24

A run counts while its tmux session is up and it isn't marked done.

## Teams: `auto-team.sh`

A team puts several omp agents on one repo at once: one integrator plus any number of builders,
reviewers and auditors, described by a roster file (or just a number of coders).

```bash
./auto-team.sh start  ~/code/my-app @GOAL.md @team.roster   # a team from a roster file
./auto-team.sh start  ~/code/my-app @GOAL.md 3              # an integrator ("tester") + 3 coders
./auto-team.sh status ~/code/my-app            # every agent's state, claims, review queue, recent log
./auto-team.sh view   ~/code/my-app            # every agent in one clickable window
./auto-team.sh attach ~/code/my-app backend_a  # one agent (default: the integrator)
./auto-team.sh stop   ~/code/my-app            # stops the agents and the autopilot
./auto-team.sh resume ~/code/my-app
```

Without a third argument, `start` reuses the team's last roster (or 3 coders for a new team).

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
    others' work in batches. It also does the items tagged `[tester]`.
  - `builder`: claims backlog items, preferring its lanes, and implements them on `team/<item>`
    branches. When nothing is claimable it pre-reviews queued work.
  - `reviewer`: pre-reviews queued work first and builds only when there is nothing to review.
  - `auditor`: checks what was gated onto main since its last audit (tests, acceptance criteria, spec
    drift, untested claims, security) and reports findings to the integrator, which turns them into
    backlog items. When there is nothing to audit it reviews or builds.
  - `gatekeeper`: runs the fast lane (below): lands reviewed items that need no live stack on main,
    and reviews items itself when none are reviewed yet. Optional; at most one is useful.
- **lanes:** the backlog areas the agent prefers (the first field in an item's parentheses, e.g.
  `(core, M, P0)`), or `*` for any. Agents take another lane's items only when theirs has none.
- **role:** a sentence that goes into the agent's prompt, together with its lanes.
- **Settings** (optional lines): `@fast-gate <command>` (the fast lane's gate, default `make test`),
  `@gate-retries N` (reruns of a failed fast gate before it counts as failed, default 1),
  `@land-max N` (most reviewed fast-lane items `T land` gates together, default 6),
  `@batch-cap N` (minutes the integrator's live batch may stay open, default 60),
  `@context-cap N` (default 150000), `@fresh off`, plus `@advisor` lines (below).
- **`@area-cap N`** (optional): at most N items of one area may be in progress at once, which keeps
  agents from colliding in the same module. Submitted items no longer count.

A number instead of a roster (`start ... 3`) means an integrator called `tester` plus that many
builders called `coder1`, `coder2`, ...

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
- **Slow or live checks** (image builds, a compose stack, integration, browser tests) are run only by
  the integrator. The others are told never to start containers.
- **A backlog** in `docs/goals/cycle-N/BACKLOG.md` (the planner writes this layout), with lines like
  `- [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance criterion`, plus
  progress and blockers files that only the integrator edits. Without that backlog the team still
  runs, but `todo`, lanes, `needs:` and the area cap have nothing to work from.
- **Branch `main`** is the integration branch.

### Claiming work

- `T todo` (where `T` is `auto-team.sh`) lists the items an agent can claim now: open, unclaimed,
  every `needs:` item already DONE (`[x]`) on main, and its area under the cap. It lists them in
  backlog order, the agent's own lanes first.
- `T claim` enforces the same rules. It refuses an item whose `needs:` aren't DONE, an area at its
  cap, and `[tester]` items to anyone but the integrator. Without the `[tester]` tag, a builder could
  claim an item only the integrator can finish, and the cycle would never end.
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

### Fresh sessions and context size

A long-lived agent accumulates its whole history: after a day, contexts of 300k-700k tokens are
normal on a 1M-token model, every turn re-reads them, and old history causes drift. So:

- **One item per session.** `submit`, `reviewed`, `reject`, `audited` and `land` end the agent's omp
  session about 20 s later, and its runner starts a fresh one from the role goal. Claims, branches, the
  worktree and the inbox carry over, and `T mine` shows a fresh session any unfinished claim. The
  integrator runs `T fresh` itself after each batch. `@fresh off` in the roster (or
  `AUTO_TEAM_FRESH=0`) turns this off.
- **A context cap.** The team's omp overlay sets `compaction.thresholdTokens` to `@context-cap`
  (default 150000), so a long item compacts instead of growing without limit.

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
  | `todo` | everyone | list the items you can claim now, your lanes first |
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

`view` opens every agent in one window, and everything in it works with the mouse:

- **The grid:** every agent is a tile. Its top border shows the agent's name and what it is doing,
  updated every 3 s: the item it is building or reviewing (or the integrator's batch), followed by
  omp's own one-line summary of its current step, or "waiting". Each tile is a live view of that
  agent's session, whose tmux window is renamed the same way, so `attach` shows it too.
- **Agent buttons are coloured by state:** pink while one of its advisors is waiting on the advisor
  model (the label starts with 👁), blue building, purple reviewing, orange gating a batch, teal busy
  with something else, grey waiting, red stopped. `status` prints the same activity column.
- **Click a tile** to enlarge it to the full window. Clicks and typing then go to that agent.
- **◀ Show all agents** (top bar, green) shrinks it back to the grid.
- **Agent buttons** (the rows under the top bar) enlarge any agent directly, including while another
  is enlarged. The enlarged agent's button is green.
- **✕ Close view** (top right) closes the window. The agents keep running. Close it when you aren't
  watching: mirroring every agent's live screen costs about a core.
- **⚡ monitor** (top bar, yellow), refreshed every 15 s over the last 5 minutes, for the workers'
  provider: output tokens/s, uncached input tokens/s, cache-read tokens/s, the cache hit rate (cache
  reads over everything the model was sent) and how many agents produced output.
- **👁 monitor** (top bar, pink, next to it): the same figures for the advisors' provider, kept apart
  because an advisor sends the agent's whole context, often to another provider with a smaller
  cache, and would drag the workers' hit rate down. Advisor calls are those in advisor sessions and
  those in an agent's own session that went to another provider than the workers'.

`auto-team.sh rate <repo> [seconds] [--watch | --short | --short-advisors]` prints the same figures in
detail (default: the last minute): workers and advisors on separate lines, each with uncached input,
cache reads and writes, output, hit rate and providers, and a bar per agent. `--short` and
`--short-advisors` are the two one-line monitors (default: the last 5 minutes). It reads token usage from omp's
session files, so it is the real rate, not a sum of the live counters (which only show while an agent
is streaming).

The view runs on its own tmux server. Its keyboard prefix is Ctrl-a, so Ctrl-b still reaches the
agent's own tmux. Ctrl-b d detaches only that tile, and it reattaches after a few seconds. The button
rows are laid out for the terminal width at the time the view is first opened.

## Autopilot: the next cycle starts by itself

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It reads the repo
(docs, progress, backlog and blockers files, git log, the previous goal) and commits two files:

- `docs/goals/cycle-N/GOAL.md`: the mission, the loop, the gates, a milestone tag every 10 items and
  the Definition of Done
- `docs/goals/cycle-N/BACKLOG.md`: 30 to 60 prioritised items in the form
  `- [ ] cN-NNN (<area>, S|M|L): <title> — <acceptance criterion>`. `[stack]` marks items that need
  containers or a browser, and `[tester]` marks items only the integrator may do.

It fails if the backlog has fewer than 10 open items.

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes, from 10
  minutes after the team starts, it reads each agent's goal state from omp's session file
  (`auto-omp.sh goal-state <dir>`). It runs the handover once the integrator has completed its goal and
  either every other agent has too, or the board (claims, queue, fresh review locks, inboxes) has stayed empty
  for 10 minutes. The second case stops an agent that keeps its goal open with nothing left to do from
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
- **No root:** agents run in yolo mode, so on a machine with passwordless sudo they could change the
  host. Every run puts `guard/` first on omp's `PATH`: its `sudo`, `su`, `pkexec`, `doas`, `run0` and
  `setenforce` refuse and tell the agent to record a blocker instead, and every team prompt forbids
  acting as root or changing the host. It is a guard, not a sandbox (`/usr/bin/sudo` still works);
  the real fix is not giving the agents' user passwordless sudo. It applies to runs (re)started
  after this version; `AUTO_OMP_ALLOW_SUDO=1` at start opts out.
- State and logs live in `~/.omp/auto-omp/`.

Overrides: `AUTO_OMP_AGENTS` (default 4), `AUTO_OMP_ALLOW_SUDO` (default 0), `AUTO_OMP_CONFIG` (extra omp config overlay),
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
