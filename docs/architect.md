# Starting from a brief: `architect`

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

If you end the command while it is still starting the architect (Ctrl-C, or its terminal closes), or systemd
refuses the pilot, the architect is stopped again: nobody would check its work. `status` then says
`not started`, and you run `architect` again.

From there the team's pilot service owns the handoff (it runs for this with `AUTO_TEAM_AUTOPLAN=0`
too). Every 2 minutes it looks whether the architect has completed its goal. Once it has, the pilot
runs `doctor <repo> --handoff` (see [doctor](doctor.md)), and one of five things follows:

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
   `start` command to run (see [Autopilot](autopilot.md)).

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
| `not started` | `architect` did not get as far as starting the agent, or was ended before the pilot watched it | Run `architect` again |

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
architect carries on in its session, and checks that were cut off run again. If Auto-OMP or Python
has moved since, it refuses in `working` and in a repair, because the architect's goal names the old place, and
prints the `architect` command that begins anew on the same brief. In the other states
there is no run to continue, so `resume` starts nothing and prints the command that is the way on:

```bash
./auto-team.sh resume ~/code/my-app
# Nothing to resume: the handoff gave up ('./auto-team.sh status /home/you/code/my-app' shows why). Fix that, then './auto-team.sh architect /home/you/code/my-app --resume' has the checks run again.
```
