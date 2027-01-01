# Autopilot: the next cycle starts by itself

When a team finishes its backlog, the autopilot plans another cycle and starts the team on it, without end
unless you say otherwise.

- **To stop after some cycles:** `AUTO_TEAM_MAX_CYCLES=N` in front of `start`. It counts every cycle the
  autopilot has planned for this repo, also before a restart; with a cap set, `status` shows how many (`the
  autopilot has planned 3 of at most 5`). At the cap the autopilot says so once in its log and plans nothing new. It
  keeps running, and the agents stay up, idle, until you `stop` the team or start it with a higher number.
  `start` and `architect` refuse anything but a whole number.
- **To plan nothing:** `AUTO_TEAM_AUTOPLAN=0` in front of `start`.
- **To aim it:** write `docs/goals/ROADMAP.md` on `main`. Every cycle is then planned as the next step along
  it, and the planner keeps to its standards and limits. Without one, or when every phase of it is met, the
  planner chooses freely: open blockers, gaps, hardening, test depth.

## The planner

`auto-plan.sh <repo> <omp|claude> [previous-goal]` runs a one-shot planner agent. It reads the repo
(docs, progress, backlog and blockers files, git log, the previous goal) and commits two files:

- `docs/goals/cycle-N/GOAL.md`: the mission, the loop, the gates, a milestone tag every 10 items and
  the Definition of Done
- `docs/goals/cycle-N/BACKLOG.md`: 30 to 60 prioritised items (for a team of more than 8, up to three per
  agent, at most 100) in the form
  `- [ ] cN-NNN (<area>, S|M|L, P0|P1|P2): <title> — <acceptance criterion>`. `[stack]` marks items that can't
  be checked without real running services (browser tests that stub the backend can), and `[tester]` marks
  items only the integrator may do.

It fails if the backlog has fewer than 10 open items.

The planned backlog is then held to the planner's format, as `doctor --handoff` holds one (see
[doctor](doctor.md)). If a line fails, the planner runs once more, on the list of problems.
If one still fails after that, `auto-plan.sh` prints the lines and the `GOAL.md` path and exits with
status 3; with fewer than 10 open items it is no plan (status 1), whatever else is wrong with it.

## The handover

- **Teams (on by default):** `start` enables `auto-team-pilot@<repo>.service`. Every 2 minutes, from 10
  minutes after the team starts, it reads each agent's goal state from omp's session file
  (`auto-omp.sh goal-state <dir>`). It runs the handover once the integrator has completed its goal and
  either every other agent has too, or the board (claims, queue, fresh review locks, inboxes) has stayed empty
  for 10 minutes. The second case stops an agent that keeps its goal open with nothing left to do from
  blocking the next cycle. The handover:
  1. stop every agent of the team, also one that the roster no longer names
  2. archive the old claims, queue, review locks and inboxes, and the page check's pictures (the three newest
     archives that have some keep them)
  3. put the checkouts back on main
  4. plan the next cycle and restart the team on it

  If planning fails, it tries again 20 minutes later. Log: `~/.omp/auto-team/<repo>/pilot.log`.
  `stop` turns the pilot off and `resume` turns it back on. Disable it with `AUTO_TEAM_AUTOPLAN=0`, or
  cap it with `AUTO_TEAM_MAX_CYCLES=N`. With the autopilot off, `status` shows nothing of this
  log any more, except while an architect prepares the repository.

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
    problem: autopilot: the team did not start: fatal: '/home/you/code/my-app-coder1' already exists (all that this start printed is in /home/you/.omp/auto-team/my-app/pilot.log) — fix that, then: ./auto-team.sh start /home/you/code/my-app @/home/you/code/my-app/docs/goals/cycle-2/GOAL.md
  ```

  A `start` that was killed (`kill -9`) could not say why it ended. `status` and the view then
  say so themselves, whether the autopilot is on or off: `the team did not start: it was killed before every agent was
  running`, with the command to run.

  If you start the team while the pilot plans, your start counts: once it has ended, the pilot leaves that
  team alone and says so in its log. The team keeps the goal you gave it, and the planned
  `docs/goals/cycle-N/GOAL.md` isn't used. The planned `docs/goals/cycle-N/BACKLOG.md` is on main all the
  same, and the team takes its items from it, because `T todo` reads the newest backlog there. If your start
  changed nothing (it was refused, say), the pilot starts the team on its own plan.

  A `start`, `resume` or `architect` that you type in the seconds in which the pilot stops the finished team is refused
  with `another start of this team is under way; try again when it has finished`. Type it again a moment
  later. The same goes for the moments in which it acts on an architect's finished work.

  A `start`, `resume` or `architect` of yours that hangs (you suspended it with Ctrl-Z, or it waits in a git hook) holds
  the pilot up, because the pilot can't know what will come of it. After 5 minutes (`AUTO_TEAM_PILOT_HELD`,
  in seconds, see [All settings](settings.md#in-the-environment)) the pilot says so in its log and `status` shows it as a
  problem. End the command and run it again, or `stop` the team. When the command has ended, the pilot says that
  too and goes on.

  `stop` ends a `start`, `resume` or `architect` that is under way, yours or the pilot's, and then stops all agents. If
  the command is still there after 30 seconds, `stop` names its process and how to end it, and stops the
  agents all the same.

  Only a `start` that gets through ends the wait. `resume` does not: such a team has no run of its
  cycle to continue, so `resume` starts nothing and prints the same `start` command. After a start
  of your own that ended early, the reason is where you ran it.

  When the pilot itself can't go on (the repository has gone, a file can't be written, git fails), it writes one
  line with the reason to its log, `the autopilot failed: ...`, and ends. `status` shows that line as a problem, also while an architect is at work.
  systemd starts the pilot again after a minute, and it tries again; it repeats the line only if something else has
  been logged since. Once a pass gets through it logs `the autopilot works again`. git's own error is in the
  service's log: `journalctl --user -u auto-team-pilot@<repo>`. On Windows Task Scheduler does this, and git's own error is in
  `~/.omp/auto-team/<repo>/pilot-errors.log`. If `status` says `autopilot: activating` there for more than two minutes, Windows
  can't start it: most likely Auto-OMP or Python is no longer where it was. `stop` the team from the new place first, which also
  ends an open view: that keeps the old place as well. Then `start` it from there, on its recorded goal:
  `start <repo> @~/.omp/auto-team/<repo>/goal.md`, with that path written out. It sets the autopilot up anew, and the agents, whose goals name the old
  place too; their claims, branches and worktrees stay. `resume` and `retry` refuse such a team, on Linux as well, and print the
  command. They also put right the git hooks that keep the batch small: these name the old place, and until then every commit in the repository fails.
- **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
  queued, it plans with `AUTO_PLAN_CLAUDE_MODEL`. It then queues a short goal pointing at the new plan,
  which keeps it under the `/goal` length limit. Cap it with `AUTO_CLAUDE_MAX_CYCLES=N`. It reads
  the backlog as text, so it carries on after status 3 and logs that the backlog is not in the
  team's format.

Each cycle builds on the last, so check in now and then: the planner picks the work, and nobody reviews
its choices.
