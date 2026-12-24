# Architect handoff

Status: built on `feat/architect-handoff`. Where the build departed from the first draft, this text
follows the code.

## Problem

A team needs a backlog before it can do anything useful, and writing the first one is a job for one
agent, not twenty.

- KQL-Gen's team was started with no backlog. One agent reported "backlog missing" and began the
  scaffold on its own while several others each installed .NET.
- For multi-site the first cycle was prepared by one architect agent. To run it unattended I wrote
  `handoff.sh` (244 lines), `check-backlog.py` (195 lines) and a systemd unit by hand, in the
  project's repository. They wait for the architect, check its work, send it back with the failure
  log up to twice, and then start the team. None of it is reusable, and its polling loop was never
  tested.
- `doctor` now refuses to start a team without a backlog, so the KQL-Gen start can no longer happen
  silently. Nothing yet produces the backlog.

## Goal

One command takes a repository from a brief to a running team, unattended:

```bash
auto-team.sh architect <repo> <brief | @brief-file> [N | @roster-file] [--hold]
auto-team.sh architect <repo> --resume      # after it gave up: check again, send the architect back once more
auto-team.sh doctor <repo> --handoff        # the checks the handoff runs; starts and stops nothing
```

It is done when multi-site's handoff could be repeated with only a brief and a roster, and
`ops/auto-omp/handoff.sh`, `check-backlog.py` and the systemd unit are no longer needed.

## Decisions already taken

- **The team starts at once** when the architect's work passes the checks. `--hold` makes it wait
  for the operator.
- **The strict backlog check also runs on every cycle the autopilot plans.** The planner is rerun
  once with the errors. If the backlog still fails in a way the team's tools would misread, the
  team is not started and an alert is shown; if only the planner's format is at fault, the team
  starts (see "Planned cycles").

## Not in scope

- A soft class of failure. multi-site's watcher started the team even if only `make stack-test`
  failed. Here every FAIL goes back to the architect. A project that wants a check to be advisory
  leaves it out of `@handoff-check`.
- Project-specific rules such as "at least 10 items per site" or "these spec files must exist".
  They go in the project's own `@handoff-check` command.
- A time limit for the architect. The solo runner's idle watchdog and restart limits already apply.

## How it works

```mermaid
flowchart TD
  A[architect command] --> B[solo run on brief + contract]
  B -->|goal complete| C[checks: doctor --handoff]
  C -->|all ok| D{--hold?}
  D -->|no| E[start the team on the new cycle]
  D -->|yes| F[held: waits for start]
  C -->|a FAIL, repairs left| G[restart the architect with the failures]
  G --> C
  C -->|a FAIL, no repairs left| H[failed: alert, nothing started]
```

### The command

`architect` does what `start` does up to the point of launching agents, then launches one.

1. It validates the roster (`roster_check`), records the team (`<name>.team`, the roster copy and
   the brief under `~/.omp/auto-team/<name>/`) with a new field `PHASE=architect`, and refuses if a
   team or a solo run is already live on the repository, or if the roster's team would not fit the
   agent budget.
2. It writes the architect's goal: the brief, followed by the contract below.
3. It starts a solo run in the main checkout with `auto-omp.sh start`, on the model from a new
   `@route architect` line, else `@route planner`, else omp's default. Each session asks the
   roster's routes for it, as a team agent's does, so the tier's `@fallback` applies.
4. It enables the team's pilot unit and restarts it, so that a pilot left running by an older
   script does not read the architect's completed goal as a finished team (`architect --resume`
   does the same). From here the pilot owns the handoff, so it survives a logout
   or a reboot like the rest of the team.

The roster and the brief are read from the copies taken at step 1. The architect cannot change what
the pilot will use.

### The contract

Appended to the brief, generated from the roster. It tells the architect exactly what will be
checked, so that it can run the same checks itself:

- Write `docs/goals/cycle-K/GOAL.md` and `BACKLOG.md` on `main`, where K is the next free cycle
  number (1 for a new project). The backlog format is spelled out, in its two forms (with and
  without `needs:`).
- Use only the roster's lanes as area names; when the roster names none (every agent takes `*`),
  choose one area name per module. The team table is printed.
- Give the team enough to start on: at least as many items with no `needs:` and no `[tester]` as
  there are builders and reviewers.
- The fast gate (`@fast-gate`, default `make test`) must pass in a fresh checkout of `main`, with
  the agents' `PATH`, which is printed.
- Leave `main` checked out with nothing uncommitted or untracked, and push if there is a remote.
- If the roster has `@handoff-check`, that command must exit 0 in the same fresh checkout.
- `auto-team.sh doctor <repo> --handoff` runs every one of these checks but one: the push itself is
  not checked, only that origin would take `main` (`git push --dry-run`). The team's first landing
  pushes `main` if the architect did not. Run it before finishing.
- Never ask questions, never edit the check command's file.

### The checks: `doctor --handoff`

`doctor <repo> --handoff` is `doctor --gate` plus three checks of its own (tree, cycle, handoff
check), with the backlog held to the planner's format. It prints the usual `ok`, `warn`
and `FAIL` lines, starts and stops nothing, and is what the pilot runs. The operator and the
architect can run it too.

| Check | New? | FAIL when |
|---|---|---|
| tree | new, `--handoff` only | the main checkout is not on `main`, or has uncommitted or untracked files |
| cycle | new, `--handoff` only, while `handoff-cycle` is recorded | the newest backlog on `main` is not that of the cycle `architect` told the agent to write |
| backlog | existing | no backlog on `main`, or no open item |
| backlog format | new, in every `doctor`; all its rules only with `--handoff` | see "The strict backlog check" |
| coverage | existing | never: an area with open items that no agent has as a lane is a warning |
| push, workflow scope, docker, `@needs` | existing | as today |
| gate | existing | the fast gate fails in a temporary worktree of `main` |
| handoff check | new, `--handoff` only | the `@handoff-check` command exits non-zero, or its file was changed |

Two details:

- **The agents' `PATH`.** With `--handoff` the gate and the handoff check run with the `PATH` that
  the agents' units get, whoever calls `doctor`. Today the gate uses the caller's `PATH`, so it can
  pass from a login shell and fail for the team.
- **The check command's file.** If the first word of `@handoff-check` is a file that was tracked
  when `architect` was run, the check fails if that file differs from the commit recorded then. The
  architect is told to restore it. This replaces multi-site's `seal`.

The handoff check runs after the gate, in the same temporary worktree, under the same time limit as
the gate (`@gate-timeout`, else 15 minutes).

### The pilot's part

The pilot's loop gains one step, taken when `PHASE=architect`. Each pass it reads the solo run's
goal state:

- **active or paused:** the architect is working.
- **none:** the architect's session has not begun yet. Only sessions written after the architect
  was last started are read (`auto-omp.sh goal-state <dir> <since>`), because straight after a
  restart the newest session is still the previous, completed one. An architect that finishes
  between two passes is therefore still seen.
- **complete:** run `doctor --handoff`.
  - All ok: without `--hold`, set `PHASE=team` and run `start` on the new cycle's `GOAL.md` with
    the recorded roster (preflight skipped, since it has just run). With `--hold`, record `held`.
  - A FAIL, and fewer than `@handoff-repairs` repairs so far (default 2): restart the solo run with
    a repair goal. It names the architect's first goal file (`architect.md`: the brief and the
    contract), says this is repair N of M, forbids weakening a test or a gate to pass, and carries
    the FAIL and warn lines and, for the gate or the check when that is what failed, the last 60
    lines of its output.
  - A FAIL and no repairs left: record `failed` with the first FAIL line (and, when more than one
    line fails, how many and of which checks). Nothing is started.
- **the run is failed or blocked:** nothing to do. The run's own marker already shows as the
  integrator's problem in `status` and the view, because the architect runs under the integrator's
  run name.

The state is one line in `~/.omp/auto-team/<name>/architect`: `working`, `checking`,
`repair N of M`, `held`, or `failed: <reason>`. Beside it are `handoff-since` (when the architect
was last started), `handoff-repairs` (repairs so far), `handoff-cycle` (the cycle it was told to
write), `handoff-seal` (the commit and path of the check command's file), `architect.md` and
`repair.md` (its first goal and its last repair goal), and `handoff-gate.log` and
`handoff-check.log` (all that the gate and the check last printed). `start` and a new `architect`
remove the first four and the state.

If the team was recorded with the autopilot off (`AUTO_TEAM_AUTOPLAN=0`), the pilot still runs for
the handoff and disables its own unit once the team is started or held, also when the operator's
own `start` made it a team.

Operator commands in this phase:

- `stop` stops the solo run and the pilot; none of the roster's agents is running. `resume`
  continues both while the state is `working`, `checking` or a repair. With no state file, or in
  `held` or `failed`, there is no run to continue: it starts nothing and prints the command that is
  the way on (`architect` again, `start`, `architect --resume`).
- `architect <repo> --resume` after `failed` (it is refused otherwise): sets the repair count to
  one below the limit and the state to `working`. The pilot then runs the checks again, since the
  goal it reads is still complete: if they pass the team starts (or is held), and if they fail the
  architect is sent back once more, whatever the roster's number.
- `start <repo> @docs/goals/cycle-K/GOAL.md` after `held`, or after fixing a failure by hand.
  `start` sets `PHASE=team`.

### What the operator sees

- `status` prints `phase: architect (repair 1 of 2, 1h12m)` under the autopilot line. A `failed`
  state is printed without its reason, which is in the alert, and a missing state file reads
  `not started`.
- `list` shows the phase in place of `running`.
- The view's header shows `ARCHITECT` where it shows `BUILDING`. The integrator's row shows what
  the architect is doing, since it is the same run. The other agents show as stopped.
- `failed` and `held` are shown as the team's alert, with the command to run next.

## The strict backlog check

A new mode of `team-backlog.py`, `lint`, used by `doctor` (as the "backlog format" line) and by
`auto-plan.sh`. It reads the backlog the way the team does, with the same parser, and reports what
the parser would silently drop or misread.
`doctor` takes no line from the helper for no pass: if it prints neither its `backlog:` verdict nor
a `backlog format:` line (it stopped on an error), that is a FAIL saying the check did not finish.

It has two levels. What a planner or an architect writes is held to all of the rules below: that
is `lint` itself, as `auto-plan.sh` runs it, and `doctor --handoff`. A plain `doctor`,
and so every `start`, and the pilot when it decides whether to hold a team back from a plan, fail
only on what the team's parser would get wrong (rules 1 and 6, and an
id used twice); the rest is one warning there. A backlog written by hand that the team reads
correctly must not stop a `start`, and a `start` with the goal given as text needs no `GOAL.md`.

FAIL:

1. A line that looks like an item but is not one to the parser: indented, a `*` or `+` bullet, or a
   malformed checkbox.
2. An open item that does not match
   `- [ ] <id> (<area>, S|M|L, P0|P1|P2)[ [stack]][ [tester]]: <title> — <acceptance>`.
3. An id that is not `c<K>-<digits>` for the cycle directory the file is in, or that appears twice
   in the file, open or closed.
4. A tag other than `[stack]` or `[tester]`.
5. `needs:` anywhere but directly after the long dash, or not in the form
   `needs: <id>, <id>. <acceptance>`.
6. A `needs:` id of this cycle that is not in this file, an item that needs itself, or a cycle of
   needs. The team ignores an id it cannot find, so the dependency would silently not hold. Ids of
   earlier cycles are left alone.
7. No `GOAL.md` beside the backlog.

warn:

- An acceptance text shorter than 15 characters. It is a warning, not a FAIL, because the team's
  tools read such a line correctly and a hand-written backlog must not stop a `start` over it.
- Fewer items that can be claimed at the start than there are builders and reviewers.
- `GOAL.md` over 3,500 characters. It is sent with every agent's request.

Closed lines, and open lines an integrator has marked `BLOCKED(...)`, are only checked for
duplicate ids. Integrators edit them by hand and their form varies.

Before this lands, `lint` is run over every existing `docs/goals/cycle-*/BACKLOG.md` on `main` of
multi-site, KQL-Gen and BrowserScope. A FAIL on an open item of a backlog the team worked through
without trouble means the rule is wrong, not the backlog.

## Planned cycles

`auto-plan.sh` today accepts any plan with 10 lines starting `- [ ]`.

- After the planner writes a cycle, `auto-plan.sh` runs `lint` on it.
- On a FAIL it runs the planner once more, with the same models, on a repair prompt: the FAIL
  lines, and an instruction to edit only that cycle's two files, commit and push.
- If it still fails, `auto-plan.sh` exits 3 and prints the `GOAL.md` path as usual. A plan with
  fewer than 10 open items is no plan at all and exits 1, as before.
- On exit 3 the pilot checks the backlog the way a plain `doctor` does. If only the planner's
  format is at fault (an unknown tag, another cycle's id, a misplaced `needs:`), the team can read
  what it needs, so the pilot says so in its log and starts the team: an idle team costs more than
  a cycle worked from loosely written lines.
- If the team's tools would misread the backlog (a line they would not see, an id used twice,
  needs that cannot hold), the pilot does not start the team. It writes the `GOAL.md` path and the
  FAIL lines to `~/.omp/auto-team/<name>/plan-failed`, which `status` and the view show as the alert.
  Every pass it checks again. When the backlog passes, because the operator fixed it, the pilot
  removes the file and starts the team. `doctor` shows the same lines that keep it held. It does
  not plan again by itself: a new plan would take the next cycle number and leave the broken one
  behind.
- A solo Claude run (`auto-claude.sh`) reads its backlog as text, so it carries on after exit 3
  and logs that the backlog is not in the team's format.
- `start` writes the `start` command to `~/.omp/auto-team/<name>/start-failed` when it records the
  team and removes the file once every agent is started. While that file is there the pilot plans
  and starts nothing: until the integrator's new session exists, the newest goal in the main
  checkout is the completed one of the run before (an architect's, the last cycle's integrator's),
  and the pilot would read it as a finished team and plan over a cycle nobody worked. A `start`
  that ends early, the operator's or the pilot's own (here, after a held plan passes, or after a
  handoff), leaves the file and adds why: its own last lines when the pilot ran it, else a line
  saying where to look. A `start` of the pilot's that is refused before it records anything gets
  the file all the same, except during the architect's part, whose state reports it. With a
  reason in the file `status` and the view show it and the command as the alert; with the command
  alone a start is under way and nothing is shown. Only a `start` that gets through removes the
  file. `resume` does not start such a team: it prints the command and leaves the file.

The planner prompt is also corrected where it has gone stale: it says agents "prefer items in their
own lanes", and lanes are now an order the tool enforces.

## Changes by file

| File | Change |
|---|---|
| `auto-team.sh` | `architect` command; `PHASE` and `HOLD` in the team file; the pilot's architect step and its plan-failed and start-failed waits; `doctor --handoff`; `@handoff-check`, `@handoff-repairs` in the roster settings; the header comment |
| `team-backlog.py` | `lint` mode; its result as a line of `doctor` mode |
| `team-route.py` | `architect` as a `@route` target, falling back to `planner` |
| `auto-plan.sh` | `lint`, one repair run, exit 3; the stale lane wording |
| `team-state.py`, `team-ui.py` | the phase in the snapshot, `status`, `list` and the header; the four new alerts (held, failed, plan-failed, start-failed) in the snapshot, `status` and the view |
| `README.md` | a section "Starting from a brief: `architect`", and the check table |
| `tests/fakes/omp` | an architect behaviour: with `FAKE_OMP_ARCHITECT=<script>` a goal that is no team agent's runs the script in the checkout and completes; a planner behaviour: `omp -p` runs `FAKE_OMP_PLAN` in the checkout, with the prompt in `FAKE_OMP_PROMPT`, and exits with its status |

The pilot's loop sleeps 120 seconds between passes with no way to shorten it, which is why its
logic has no tests today. It gets `AUTO_TEAM_PILOT_POLL` (default 120) so the tests can drive it,
and `AUTO_TEAM_PILOT_SETTLE` (default 600) for the time it gives a fresh team before reading its state.

## Errors

- **The architect never completes.** The solo runner's watchdog nudges an idle goal and marks a run
  blocked or failed after repeated errors. Those markers show as the alert. The pilot waits.
- **`doctor --handoff` cannot run a check** (the remote is down, Docker is stopped): that is a FAIL
  like any other and uses up a repair, which the architect cannot fix. The repair goal says so:
  "if a failure is outside the repository, say so in `docs/goals/BLOCKERS.md` and stop". After the
  last repair the state is `failed`, and `architect --resume` tries again once the cause is gone.
- **`start` fails after the checks pass** (budget taken by another team in the meantime): the state
  becomes `failed: could not start the team`, with `start`'s last line. That is a `start` refused
  before it recorded anything. One that fails after it recorded the team and ended the architect's
  part leaves a team that did not start: the pilot holds on `start-failed` (see "Planned cycles").
- **The pilot is restarted mid-handoff.** All state is in files, so it carries on. A check that was
  interrupted runs again.

## Testing

New `tests/test_handoff.py`, on the existing harness with the fake omp:

- A valid backlog and a passing gate: the team starts, `PHASE` becomes `team`, and the architect's
  run was stopped first.
- `--hold`: nothing starts; `status` says held and names the `start` command.
- An invalid backlog: the architect is restarted with a goal that contains the FAIL lines; after
  the fix the team starts.
- Still failing after two repairs: state `failed`, alert shown, no agent started.
- The check command's file edited by the architect: FAIL, naming the file.
- The gate passes with the caller's `PATH` and fails with the agents': `doctor --handoff` FAILs.
- A goal that was complete before the architect started does not trigger the checks.
- `architect` refuses while a team is live, and when the team would not fit the budget.

In `tests/test_claims.py` or a new `tests/test_lint.py`: one test per FAIL rule and per warning,
and one that every item `lint` passes is read by `parse` with the same id, area and needs.

In `tests/test_plan.py`: a planner whose first backlog fails is rerun once with the errors; a
second failure exits 3. In `tests/test_handoff.py`: after exit 3 on a backlog the team would
misread, the pilot shows the alert, starts nothing, and starts the team once the file is fixed;
on one that is only out of the planner's format it starts the team.

## Rollout

- Merging changes nothing for a running team except two things: `doctor` gains the "backlog
  format" line, and the next planned cycle is linted. Each running pilot must be restarted to pick
  up the plan-failed wait, when it is not planning.
- multi-site keeps working with its `ops/auto-omp/` files in place. Removing `handoff.sh` and
  `check-backlog.py` from that repository is a separate change there, after this has been used
  once.

## Risks

- **A lint rule that is too strict stops an unattended run.** The planner is repaired once, and
  then the team does not start if a rule about what the team's tools misread still fails (the
  planner's-format rules no longer stop it). The run over the three existing repositories is the
  guard against this.
  If a planner's backlog fails after that, the alert names the line.
- **The architect games a check.** It can edit the gate itself (`Makefile`) to pass. multi-site's
  watcher had the same hole. The repair goal forbids it, and nothing enforces it.
- **`doctor --handoff` takes as long as the gate plus the check.** The pilot is busy for that time
  and does nothing else, which is harmless in this phase since no team is running.
