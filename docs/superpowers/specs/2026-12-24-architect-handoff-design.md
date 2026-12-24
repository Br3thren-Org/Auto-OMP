# Architect handoff

Status: draft for review. Nothing here is built.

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
auto-team.sh architect <repo> --resume      # after it gave up: send the architect back once more
auto-team.sh doctor <repo> --handoff        # the checks the handoff runs; starts and stops nothing
```

It is done when multi-site's handoff could be repeated with only a brief and a roster, and
`ops/auto-omp/handoff.sh`, `check-backlog.py` and the systemd unit are no longer needed.

## Decisions already taken

- **The team starts at once** when the architect's work passes the checks. `--hold` makes it wait
  for the operator.
- **The strict backlog check also runs on every cycle the autopilot plans.** The planner is rerun
  once with the errors; if the backlog still fails, the team is not started and an alert is shown.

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
   `@route architect` line, else `@route planner`, else omp's default.
4. It enables the team's pilot unit. From here the pilot owns the handoff, so it survives a logout
   or a reboot like the rest of the team.

The roster and the brief are read from the copies taken at step 1. The architect cannot change what
the pilot will use.

### The contract

Appended to the brief, generated from the roster. It tells the architect exactly what will be
checked, so that it can run the same checks itself:

- Write `docs/goals/cycle-K/GOAL.md` and `BACKLOG.md` on `main`, where K is the next free cycle
  number (1 for a new project). The backlog format is spelled out, with one example line.
- Use only the roster's lanes as area names. The team table is printed.
- Give the team enough to start on: at least as many items with no `needs:` and no `[tester]` as
  there are builders and reviewers.
- The fast gate (`@fast-gate`, default `make test`) must pass in a fresh checkout of `main`, with
  the agents' `PATH`, which is printed.
- Leave `main` checked out with nothing uncommitted or untracked, and push if there is a remote.
- If the roster has `@handoff-check`, that command must exit 0 in the same fresh checkout.
- `auto-team.sh doctor <repo> --handoff` runs every one of these checks. Run it before finishing.
- Never ask questions, never edit the check command's file.

### The checks: `doctor --handoff`

`doctor <repo> --handoff` is `doctor --gate` plus three checks. It prints the usual `ok`, `warn`
and `FAIL` lines, starts and stops nothing, and is what the pilot runs. The operator and the
architect can run it too.

| Check | New? | FAIL when |
|---|---|---|
| tree | new, `--handoff` only | the main checkout is not on `main`, or has uncommitted or untracked files |
| backlog | existing | no backlog on `main`, or no open item |
| backlog format | new, in every `doctor` | see "The strict backlog check" |
| coverage | existing | an area with open items has no agent |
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
    a repair goal. It names the brief, says this is repair N of M, forbids weakening a test or a
    gate to pass, and carries the FAIL lines and the last 60 lines of the gate's and the check's
    output.
  - A FAIL and no repairs left: record `failed` with the first FAIL line. Nothing is started.
- **the run is failed or blocked:** nothing to do. The run's own marker already shows as the
  integrator's problem in `status` and the view, because the architect runs under the integrator's
  run name.

The state is one line in `~/.omp/auto-team/<name>/architect`: `working`, `checking`,
`repair N of M`, `held`, or `failed: <reason>`.

If the team was recorded with the autopilot off (`AUTO_TEAM_AUTOPLAN=0`), the pilot still runs for
the handoff and disables its own unit once the team is started or held.

Operator commands in this phase:

- `stop` and `resume` work as for a team: they stop or resume the solo run and the pilot.
- `architect <repo> --resume` after `failed`: clears the repair count and sends the architect back
  with the current failures.
- `start <repo> @docs/goals/cycle-K/GOAL.md` after `held`, or after fixing a failure by hand.
  `start` sets `PHASE=team`.

### What the operator sees

- `status` prints `phase: architect (repair 1 of 2, 1h12m)` under the autopilot line.
- `list` shows the phase in place of `running`.
- The view's header shows `ARCHITECT` where it shows `BUILDING`. The integrator's row shows what
  the architect is doing, since it is the same run. The other agents show as stopped.
- `failed` and `held` are shown as the team's alert, with the command to run next.

## The strict backlog check

A new mode of `team-backlog.py`, `lint`, used by `doctor` (as the "backlog format" line) and by
`auto-plan.sh`. It reads the backlog the way the team does, with the same parser, and reports what
the parser would silently drop or misread.

It has two levels. What a planner or an architect writes is held to all of the rules below: that
is `lint` itself, as `auto-plan.sh` and the pilot run it, and `doctor --handoff`. A plain `doctor`,
and so every `start`, fails only on what the team's parser would get wrong (rules 1 and 6, and an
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
  needs that cannot hold), the pilot does not start the team. It writes the FAIL lines to
  `~/.omp/auto-team/<name>/plan-failed`, which `status`, `list` and the view show as the alert.
  Every pass it checks again. When the backlog passes, because the operator fixed it, the pilot
  removes the file and starts the team. `doctor` shows the same lines that keep it held. It does
  not plan again by itself: a new plan would take the next cycle number and leave the broken one
  behind.
- A solo Claude run (`auto-claude.sh`) reads its backlog as text, so it carries on after exit 3
  and logs that the backlog is not in the team's format.

The planner prompt is also corrected where it has gone stale: it says agents "prefer items in their
own lanes", and lanes are now an order the tool enforces.

## Changes by file

| File | Change |
|---|---|
| `auto-team.sh` | `architect` command; `PHASE` in the team file; the pilot's architect step and its plan-failed wait; `doctor --handoff`; `@handoff-check`, `@handoff-repairs` in the roster settings; the header comment |
| `team-backlog.py` | `lint` mode; its result as a line of `doctor` mode |
| `team-route.py` | `architect` as a `@route` target, falling back to `planner` |
| `auto-plan.sh` | `lint`, one repair run, exit 3; the stale lane wording |
| `team-state.py`, `team-ui.py` | the phase and the two new alerts in the snapshot, `status`, `list` and the header |
| `README.md` | a section "Starting from a brief: `architect`", and the check table |
| `tests/fakes/omp` | an architect behaviour: with `FAKE_OMP_ARCHITECT=<script>` it runs the script in the checkout and completes its goal |

The pilot's loop sleeps 120 seconds between passes with no way to shorten it, which is why its
logic has no tests today. It gets `AUTO_TEAM_PILOT_POLL` (default 120) so the tests can drive it.

## Errors

- **The architect never completes.** The solo runner's watchdog nudges an idle goal and marks a run
  blocked or failed after repeated errors. Those markers show as the alert. The pilot waits.
- **`doctor --handoff` cannot run a check** (the remote is down, Docker is stopped): that is a FAIL
  like any other and uses up a repair, which the architect cannot fix. The repair goal says so:
  "if a failure is outside the repository, say so in `docs/goals/BLOCKERS.md` and stop". After the
  last repair the state is `failed`, and `architect --resume` tries again once the cause is gone.
- **`start` fails after the checks pass** (budget taken by another team in the meantime): the state
  becomes `failed: could not start the team`, with `start`'s last line.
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
second failure exits 3; the pilot then shows the alert, starts nothing, and starts the team once
the file is fixed.

## Rollout

- Merging changes nothing for a running team except two things: `doctor` gains the "backlog
  format" line, and the next planned cycle is linted. Each running pilot must be restarted to pick
  up the plan-failed wait, when it is not planning.
- multi-site keeps working with its `ops/auto-omp/` files in place. Removing `handoff.sh` and
  `check-backlog.py` from that repository is a separate change there, after this has been used
  once.

## Risks

- **A lint rule that is too strict stops an unattended run.** The planner is repaired once and then
  the team does not start. The run over the three existing repositories is the guard against this.
  If a planner's backlog fails after that, the alert names the line.
- **The architect games a check.** It can edit the gate itself (`Makefile`) to pass. multi-site's
  watcher had the same hole. The repair goal forbids it, and nothing enforces it.
- **`doctor --handoff` takes as long as the gate plus the check.** The pilot is busy for that time
  and does nothing else, which is harmless in this phase since no team is running.
