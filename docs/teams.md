# Teams: `auto-team.sh`

A team puts several omp agents on one repo at once: one integrator plus any number of builders,
reviewers and auditors, described by a roster file (or just a number of coders).

On this page: [the commands](#the-commands),
[what the team expects from your repo](#what-the-team-expects-from-your-repo), [the roster](#the-roster),
[claiming work](#claiming-work), [fresh sessions](#fresh-sessions-and-context-size) and
[how it runs](#how-it-runs). How a finished item reaches `main` is in [How work lands](landing.md).

On Windows the command is `auto-team.ps1`, and files are given in quotes: `'@team.roster'`. Begin with
[the guide for Windows](windows.md#a-team-of-agents); this page holds there too, except for
[what is different](windows.md#what-is-different-from-linux).

`T` in these guides is the team tool, `auto-team.sh`, as the agents call it: `T submit` is
`auto-team.sh submit`, run by an agent in its own worktree.

## The commands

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
./auto-team.sh add    ~/code/my-app "api, S, P1: Title — criterion"   # new backlog items
./auto-team.sh wontfix ~/code/my-app c8-031 "why"   # close an open item without doing it
./auto-team.sh land-commit ~/code/my-app hotfix/login   # land your own branch or commit on main
./auto-team.sh route  ~/code/my-app            # which model each agent's next session gets, and why
./auto-team.sh report ~/code/my-app 24         # the last 24 h: time per stage, calls, retries, tokens, the advisors' too
./auto-team.sh attach ~/code/my-app backend_a  # one agent (default: the integrator)
./auto-team.sh stop   ~/code/my-app            # stops the agents and the autopilot, and a start or resume that is under way
./auto-team.sh resume ~/code/my-app
```

Without a third argument, `start` reuses the team's last roster (or 3 coders for a new team).

If the team is running, `start` stops all of its agents and then starts the new ones, so every agent gets
the new goal and settings. Claims, branches, worktrees and unread messages stay, as with `stop`; what an
agent was doing at that moment is cut off. While something is landing on `main`, or another `start` of the
team is under way, it refuses and the team runs on: try again when that has finished. If `start` ends
early, some agents may be stopped and others still on the old goal; run it again, and it stops those first.
If the integrator can't be started, `start` ends there with the reason, and no agent runs. Any other agent
that can't be started is named with the reason, and the team starts without it.

`stop` ends a `start`, `resume` or `architect` that is under way first: that one finishes with the agent it is
at and ends, and then every agent is stopped. If it is still there after 30 seconds (suspended with Ctrl-Z,
say), `stop` prints its process number and how to end it, and stops the agents all the same; such a start may go
on launching agents when it wakes up. While `stop` is at work, a new `start` or `resume` is refused, and so is
one of the two while the other is under way. After `stop` has ended a `start` early, `resume` starts nothing: it
prints the `start` command that starts the team.

Teams are told apart by the repository's directory name. If a team of another repository with the same name
is running, `start` refuses and says where: stop that team first, or rename one of the directories.

More on [`architect`](architect.md), [`doctor`](doctor.md), [`view`, `status`, `logs` and `rate`](view.md), [`add`,
`wontfix` and `land-commit`](steering.md), and [`route`](models.md#choosing-models-per-role).

## What the team expects from your repo

The role prompts assume a few conventions. Adapt your repo to them, or edit the prompts in
`autoteam/goals.py`:

- **`make test`** runs the fast checks (lint, types, unit tests) without containers. If your `@fast-gate` has no
  `make test` in it, the agents are told to run the whole gate on each item instead. Such a gate must need no
  containers either, as only the integrator may start any.
- **Slow or live checks** (image builds, a compose stack, integration, browser tests against the stack)
  are run only by the integrator. The others are told never to start containers. If some of your browser
  tests stub the backend, give them a command that needs no stack and add it to `@fast-gate`: those items
  then land through the fast lane instead of waiting for a live batch.
- **A backlog** in `docs/goals/cycle-N/BACKLOG.md` (the planner writes this layout), with lines like
  `- [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance criterion`, plus
  progress and blockers files that only the integrator edits. `todo`, lanes, `needs:` and the area cap
  all work from that backlog, so `start` refuses to start a team without one (see [doctor](doctor.md)).
  [`architect`](architect.md) has an agent write the first one.
- **Branch `main`** is the integration branch.

## The roster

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
    [Claiming work](#claiming-work)).
  - `builder`: claims backlog items in the order of its lanes and implements them on `team/<item>`
    branches. When nothing is claimable it pre-reviews queued work.
  - `reviewer`: pre-reviews queued work first and builds only when there is nothing to review.
  - `auditor`: checks what was gated onto main since its last audit (tests, acceptance criteria, spec
    drift, untested claims, security) and reports findings to the integrator, which turns them into
    backlog items. When there is nothing to audit it reviews or builds.
  - `gatekeeper`: runs the [fast lane](landing.md#the-fast-lane): lands reviewed items that need no live stack on main,
    and reviews items itself when none are reviewed yet. Optional; at most one is useful.
- **lanes:** the backlog areas the agent works in (the first field in an item's parentheses, e.g.
  `(core, M, P0)`), in the order it takes them, or `*` for any. The order counts: `backend` above
  gets an `auth` item only when there is no `core` item it could claim, and an item from any other
  area only when `core` and `auth` both have none. In a list, `*` stands for every area not named
  in it, so `core,*` means "core first, then anything" and `*,docs` means "docs last".
- **role:** a sentence that goes into the agent's prompt, together with its lanes.
- **Settings** are optional lines that start with `@`, such as `@area-cap 3` above.
  [All settings](settings.md#in-the-roster) lists every one with its default.

A number instead of a roster (`start ... 3`) means an integrator called `tester` plus that many
builders called `coder1`, `coder2`, ...

## Claiming work

- `T todo` lists the items an agent can claim now: open, unclaimed, every `needs:` item already DONE
  (`[x]`) on main, and its area under the cap. It lists them in the order of the agent's lanes, and
  within a lane by priority (`P0` first), then in backlog order: the first row is always one the
  agent may claim, and the rows of later lanes and other areas are marked as not claimable yet.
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
- **Shared CPU.** The others run the team's tests (`make test`, or the whole fast gate if that has none)
  through `T heavy`, such as `T heavy make test`, which waits for one of a few shared slots
  (`AUTO_TEAM_HEAVY_SLOTS`, default a quarter of the CPU cores, since pytest, mypy, vitest and `tsc` each
  use several). Every heavy command runs at nice 10 in the systemd user slice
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
  rebases it onto main on a `review/<item>` branch, resolves conflicts, gets the team's tests green
  (`make test`, or the whole fast gate if that has none), checks the item against its acceptance criterion
  and fixes small problems. It then marks the item `reviewed`, or rejects it back to its author.

## Fresh sessions and context size

A long-lived agent accumulates its whole history: after a day, contexts of 300k-700k tokens are
normal on a 1M-token model, every turn re-reads them, and old history causes drift. So:

- **One item per session.** `submit`, `reviewed`, `reject`, `audited` and `land` end the agent's omp
  session about 20 s later, and its runner starts a fresh one from the role goal. Claims, branches, the
  worktree and the inbox carry over, and `T mine` shows a fresh session any unfinished claim or
  review; `T review` hands it that review again before any other, and hands a session that is about to
  end none. The integrator runs `T fresh` itself after each batch. `@fresh off` in the roster (or
  `AUTO_TEAM_FRESH=0`, [set for the services](settings.md#in-the-environment)) turns this off.
- **A context cap.** The team's omp overlay sets `compaction.thresholdTokens` to `@context-cap`
  (default 150000), so a long item compacts instead of growing without limit.

## How it runs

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
  | `todo` | everyone | list the items you can claim now, in the order of your lanes, urgent ones first |
  | `claim <item>` / `release <item>` / `claims` | everyone | take, give back or list items |
  | `submit <item> "<note>"` | everyone but the integrator | queue a branch for the integrator (must be `team/<item>`, ahead of main) |
  | `mine` | everyone | your claims, and which are still in progress; says so if there are unread messages. If one of them (a rejection) calls for another model, this session ends, as with `inbox` |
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
