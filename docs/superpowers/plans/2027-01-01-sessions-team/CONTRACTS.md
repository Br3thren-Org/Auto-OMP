# What the parts agree on

**A run's files** (`~/.omp/auto-omp/<run>.*`) get two more. `<run>.project` has the project's folder, `<run>.session` the session's name. A main session has
neither. `<run>.dir` stays the folder the agent works in: the copy, or with `--here` the project.

**`autoteam/sessions.py`**, which both runners call as `python3 -B <Auto-OMP>/autoteam __session <command> ...`. Each prints its result on stdout, or one
sentence on stderr and ends with 1:

| Command | Does | Prints |
| --- | --- | --- |
| `run <project> [<name>]` | finds the run that belongs to this folder (by what is recorded, never by the name alone), or the name a new one gets | the run's name |
| `copy <project> <name>` | makes or reuses the worktree `<project>--<name>` on `session/<name>` and copies `.env` | its folder |
| `finish <project> <name>` | the merge, or the refusal from the design's table | what was merged |
| `drop <project> <name> [--yes]` | removes copy and branch without a merge | the commits that are lost |

**Session folder.** A `--here` session has omp's `--session-dir ~/.omp/auto-omp/<run>.sessions`. `omp_session.py` and everything that calls `session_dir()` takes
the run's own folder where there is one.

**`~/.omp/auto-team/all.json`**, written by the global watcher, replaced as a whole:

```json
{"v": 1, "written": 0.0, "budget": {"used": 0, "total": 0}, "alert": null,
 "rows": [{"kind": "session|claude|team", "run": "omp-app--login", "project": "/home/you/code/app", "name": "app", "session": "login",
           "state": "busy|waiting|retrying|blocked|failed|done|stopped", "since": 0, "model": "", "doing": "", "problem": "", "agents": 1,
           "screens": [{"server": "auto-omp-app--login", "session": "omp-app--login", "label": "app/login"}], "can": ["logs", "cancel", "retry"]}]}
```

`autoteam/everything.py` has `collect() -> dict`, which makes it, and `watch()`, which keeps it current. Readers ignore fields they don't know.

**The screens.** `team-all.py` is the overview's program. `autoteam/view_all.py` has the tmux server `auto-team-view-all`, its windows, keys and grid. What it shares with a
team's view is moved out of `view.py` and used by both, not copied.


**The web server.** `auto-team.sh web [port]` (default 8765) runs `autoteam/web.py`, on 127.0.0.1 only, from the standard library. It only reads.

| Address | Gives |
| --- | --- |
| `/` and `/static/<file>` | the page's files from `web/`, and nothing outside that folder |
| `/api/all` | all.json |
| `/api/team/<name>` | that team's state.json, its last 50 landings and the end of the autopilot's log |
| `/api/session/<run>` | its row, its goal and the last 200 lines of its log |
| `/api/events` | server-sent events: `all` with the whole document whenever it has changed, and a comment every 15 s |

Every request whose `Host` is not 127.0.0.1, localhost or [::1] with the server's port is refused (a page on the internet could otherwise reach it through a name of
its own), and so is every method but GET and HEAD. Every answer has `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer` and `Cache-Control: no-store`. Names in addresses are looked up among what is recorded, never joined to a path.
