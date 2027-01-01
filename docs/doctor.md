# Before you start: `doctor`

```bash
./auto-team.sh doctor ~/code/my-app @team.roster          # the quick checks, as `start` runs them
./auto-team.sh doctor ~/code/my-app @team.roster --gate   # and runs your gate on main
```

(`T` below is the team tool, `auto-team.sh`, as the agents call it.)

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
- **Python:** the `python3` that the agents get, on their `PATH` (`~/.local/bin:/usr/local/bin:/usr/bin:/bin`)
  and not on yours, is 3.10 or later. `FAIL` if it is older, missing or does not run: the agents'
  team commands need it.
- **Push:** `git push --dry-run origin main` works (the repo's `pre-push` hook is not run). `FAIL` with
  git's reason if not, or if origin doesn't answer within 30 seconds; `warn` if there is no `origin`.
- **Workflow scope:** when `main` has files under `.github/workflows/` and git pushes to GitHub over
  https with `gh`'s token, that token needs the `workflow` scope, or GitHub rejects every push that
  changes a workflow. `FAIL` with the fix (`gh auth refresh -s workflow`).
- **Docker:** when an open item is tagged `[stack]`, `docker info` must answer. `FAIL` otherwise.
- **Tools:** every program on the roster's `@needs` line is on `PATH`. One `FAIL` per missing program.
- **Render** (only with `@render`, see [Checking the drawn pages](page-check.md)): the command's first word is a
  program on the agents' `PATH` (settings before it, such as `PATH=/opt/tools:$PATH`, count) or an
  executable file on `main`, and if the command is `team-render.py`, a browser starts. `FAIL`
  otherwise, with how to get a browser. The agents have neither your `PATH` nor the
  `AUTO_TEAM_CHROME` of your shell, so neither counts here: a program or a browser that only your
  shell finds gets a `warn` line of its own, with what to write in the roster. It also reads the
  `@render-paths`: `warn` for one that matches no file on `main`, `FAIL` for one git refuses.
- **Protect** (only with `@protect`): the same for its paths. A path that git refuses, such as one
  that starts with `/`, is a `FAIL` because it stops every `T submit`, `T reviewed` and landing. One
  that matches nothing is a `warn`: a typo protects nothing, but its files may be still to come.
- **Habits** (only with `@remind` or `@lookups`, see [Keeping tool habits](tool-habits.md)): which are on. `FAIL` for a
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
lane and `@needs` checks and says so. On Windows it then looks for `make`, the gate of a team that
you start with a number of coders. It also works while the team runs.

`start` runs the same checks (without the gate and the page check) before it records or launches
anything. On a `FAIL` it prints the lines and starts nothing (a team that is already running keeps
its goal and roster); warnings are printed and the team starts. `AUTO_TEAM_PREFLIGHT=0` skips the
checks. The autopilot's own restarts always skip them, so a remote that is down for a minute, or a
reminder card that is gone, can't end an unattended run.
