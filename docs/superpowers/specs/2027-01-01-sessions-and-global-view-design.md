# Several Single Sessions, One View of Everything, and a Web Frontend

**Status:** draft for the operator. Nothing of it is built. Once it is approved, each step gets its own plan and pull request.

## What was asked for

> Allow auto-omp (single session) to have multiple concurrent sessions, for a small project here and there or small things within the same project,
> and a way to view them all like `auto-team view`, where it mounts to a global watcher and shows all the agents working. Eventually a web frontend for
> the team view, `status` and everything relating to it, as well as the single sessions.

Three steps, each of use by itself:

| Step | Gives | Needs |
| --- | --- | --- |
| A | several single sessions at once, also in one project | part 2 of the Windows work merged (both change `auto-omp.ps1`) |
| B | one live view of all single sessions and all teams | A |
| C | the same in a browser | B's snapshot |

## How it is today

- Single sessions in different projects already run side by side, as far as the agent budget goes (20 on dev-box; a session counts as 4 unless
  `AUTO_OMP_AGENTS` says otherwise).
- **One session per folder.** The run is named after the folder (`omp-<last part of the path>`), and the runner finds omp's records by the folder: `--continue`,
  the watchdog and `goal-state` all take the newest session there.
- **Two projects whose folders have the same name clash.** `~/a/app` and `~/b/app` are both `omp-app`: the second can't start while the first runs, and takes the
  place of its record when it doesn't.
- `auto-omp.sh list` is one line per run. There is no live view of single sessions, and `auto-team.sh view` shows one team.

## Step A: several sessions

```bash
auto-omp.sh start ~/code/app @goal.md                     # as today: the project's main session, in the project's folder
auto-omp.sh start ~/code/app "Fix the login" --name login # one more, in a copy of its own
auto-omp.sh start ~/code/app "Explain the cache" --name ask --here   # one more, in the same folder
auto-omp.sh attach ~/code/app login                       # status, stop, resume, goal-state the same way
auto-omp.sh finish ~/code/app login                       # merge its branch, then remove its copy
auto-omp.sh list                                          # all of them, with project and name
```

**A session with a name gets its own copy by default:** a git worktree `~/code/app--login` beside the project, on the branch `session/login`, which begins at the
project's current commit. `.env` is copied, as for a team's agents. Its goal ends with a short note: you work in a copy, commit on this branch, don't push and
don't merge.

**`--here`** lets it work in the project's own folder. Two sessions that change files there can break each other's work, so this is for questions, reviews and work
that nobody else touches. A folder that is no git repository has only this way; `start --name` says so and names the option.

**Starting twice by mistake stays refused.** `start` without a name on a project that has a session at work ends as today, and now prints the line with `--name`.

**Telling sessions apart.** The run is `omp-app--login`: files, tmux server, service and budget follow from that name, as today. A session with `--here` gets omp's
`--session-dir`, a folder of its own below `~/.omp/auto-omp/`, because omp would otherwise take the newest session of the project for it. Sessions in their own copy
have their own folder already. Main sessions keep the names, files and records they have: a run from before goes on.

**Two projects with the same folder name.** If `omp-app` belongs to another folder that still exists, the new run gets six letters of its path's checksum at the end
(`omp-app-3f9c1a`). A command finds a run by the folder that is recorded, never by the name alone. Teams have the same clash; that is not changed here.

**`finish`** ends the session if it is done or stopped, merges `session/<name>` into the branch that the project has checked out, then removes copy and branch.

| It refuses, and changes nothing, if | It says |
| --- | --- |
| the session is at work | stop it, or wait |
| the copy has changes that aren't committed | which files |
| the project's folder has changes that aren't committed | commit or stash them |
| the merge conflicts | the files; the merge is undone, the branch stays |
| a team runs in this project | the team lands its own work; the branch stays, merge it when the team has stopped |

`finish --drop` removes copy and branch without a merge. It prints the commits that are lost and wants `--yes`. `finish` runs no tests: the goal says whether the
session has to.

**Limits.** A name has letters, digits, `-` and `_`, at most 24. The budget counts as today, so small sessions are best started with `AUTO_OMP_AGENTS=1`; with the
default of 4, five sessions fill a budget of 20.

**Where the code goes.** `auto-omp.sh` and `auto-omp.ps1`, and `omp_session.py` for the session folder. Windows gets step A in the same pull request.

## Step B: one view of everything

`auto-team.sh view` without a project, or `auto-omp.sh view`, opens it. It is a tmux server of its own like a team's view, and closing it ends nothing.

```text
ALL  3 projects · 2 teams · 14 agents running · 1 BLOCKED · budget 18/20
! app/login: billing: insufficient credit: pay it, then retry
  project       session   state     for   model            doing
  BrowserScope  team 10   building  2h05  cycle 11         12/30 done · 3 queued
> app           main      busy      14m   fake/strong      Running the tests
  app           login     BLOCKED    3m   fake/balanced    billing: insufficient credit
  notes         main      done      1h    fake/fast        goal complete
```

- **One row for each single session and one for each team.** Enter on a session opens its live screen; Enter on a team opens that team's own view, unchanged, and
  Ctrl-a o leads back here. `auto-claude.sh` runs are rows as well.
- **The grid** (`g`) has the live screens of all agents at work, a team's too, up to 32 per page, with the project's name in front.
- **It follows.** What is started or removed while it is open appears or goes within a few seconds. (A team's view has a fixed roster; this one has none.)
- `l`, `c`, `r` (logs, cancel, retry) act on the selected session. On a team's row they are off: that is done in the team's view.
- Finished and stopped sessions stay for a day, then `a` shows them.

**How.** One process, the global watcher, reads what is there today: the runs' files, omp's session records, each team's snapshot. It writes one file,
`~/.omp/auto-team/all.json`, whose layout has a version number. The overview only shows that file, as a team's does. `auto-team.sh status --all --json` prints it
for scripts. Where a team's own updater runs, its `state.json` is used instead of being worked out twice.

On Windows the live view comes with part 3 of the Windows work, and this with it or right after.

## Step C: in the browser

`auto-team.sh web` serves a page with the overview of everything, a page for each team (stage, agents, backlog, problems, token rates, the autopilot's log, the last
landings) and one for each single session (goal, state, model, log).

- **First it only shows.** Starting, stopping and typing to agents from a browser comes later, as a step of its own with its own design.
- **Only this machine:** it listens on 127.0.0.1. From elsewhere one uses an SSH tunnel. Agents run without asking for permission, so whoever could type to them
  could run anything as this user: opening it to a network needs a login and encryption, and a decision of its own.
- **All that it shows is untrusted** (goals, model output, file names): it is escaped, and the page loads nothing from other servers.
- It reads `all.json` and the teams' `state.json`, and sends changes to the page as they come. Python's standard library on the server's side; what the page is made
  with is for its own design, with pictures to choose from.

## Decisions to check

| Decision | The other way | Cost if it is wrong |
| --- | --- | --- |
| A named session gets its own copy; `--here` shares the folder | share by default | one has to merge with `finish`; a project with much that git ignores (`node_modules`) needs an install per copy |
| `finish` merges only when asked to | merge by itself when the goal is complete | one more command per session |
| A second `start` without a name is refused | give it a name by itself | typing `--name` |
| A team is one row in the global view | a row per agent | one more key press to see a team's agents; the grid has them all |
| The web page only shows, and only on this machine | control from anywhere | the terminal is still needed to act |

## Not in this

Sessions that talk to each other or share a backlog (that is a team), a limit per project, teams of the same folder name, remote machines in one view.

## How it is tested

With the fakes that the runner and the view have today: two and three sessions in one project at once, a crash and a restart of each, `--here` with two sessions whose
watchdogs must not mix them up, two projects of one name, each refusal of `finish`, a run from before this change, and 30 sessions in the view within its present cost
per second. Both systems for step A. With real agents once for each step, before its pull request.
