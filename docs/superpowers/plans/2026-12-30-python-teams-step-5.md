# Teams in Python, Step 5: The Operator's Commands, and the End of the Bash

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `status`, `list`, `logs`, `report`, `rate`, `attach`, `view` and the help run from the Python package `autoteam/`, and `auto-team.sh` is a few lines that start it.

**Architecture:** `status.py` has what is printed once, `view.py` the live view, its keys and buttons, and its updater. `team-state.py`, `team-rate.py` and `team-grid.py` are used as modules and no longer through a process each time; `team-ui.py` stays a program of its own, in the view's first window. The help text becomes a file of the package.

**Tech Stack:** Python 3.10+ standard library, git, tmux 3.3+, systemd; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 5 of its table)

## Global Constraints

- Python standard library only, 3.10 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats.
- Nothing changes for whoever uses it: the same commands, output, keys, buttons and colours. The bash code is the specification. The only differences allowed are those in the table below and in `MEANT` in `tests/compare.py`. Another one needs a ruling, never a changed scenario.
- Only `autoteam/system/` knows which system it is on. One exception, ruled here: `view.py` writes tmux's own language (formats, bindings, hooks), because it is most of what the view is. It reaches tmux only through `system.tmux` and `system.become`. Step 6 puts psmux's four substitutions there.
- Everything a command needs is imported before it does anything: the package may be replaced under a running autopilot or view. What reads omp's sessions is imported for the watching commands only (`WATCHING` in `cli.py`): the agents' commands must not become slower.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`).
- What a command has in bash goes in the task that moves it. No shims, no second copy.
- Line numbers below are those of `auto-team.sh` at `993fb1b`. `git show 993fb1b:auto-team.sh` has them after lines have moved.
- Comments say why, in plain words, in the style of the files around them. The view's comments hold what was learnt from tmux's oddities: they move with the code.

**Tests run on dev-box only, over ssh, never inside an omp session** (`docs/development.md` says why), with `/home/pure/.local/share/mise/installs/python/3.12/bin` first on `PATH`. The old checkout for the comparison: `git worktree add --detach /tmp/ao-step4 993fb1b`. Never use `/work/src/Auto-OMP`: live teams run from it. No test may take `tests/fakes` off its `PATH`.

## Differences that are meant

| What | bash | Python |
| --- | --- | --- |
| `rate` for a project outside the home directory | 0 for every agent: it looks in a session directory that doesn't exist. Seen on dev-box, where every project is in `/work` | the real numbers. The view's status bar has always had them |
| `status` and the view, for an agent whose tmux server is still there without a session | `running`, for days. Seen on dev-box with two of KQL-Gen's agents | `stopped`, as in `list` and `budget` |
| `status` after a start that was killed, with the autopilot off | nothing | `the team did not start: it was killed before every agent was running`, and the command to run |
| `status` in an architect's part whose autopilot fails or is held up | nothing | the autopilot's own line, as in a team's part |
| `status` with the autopilot off | the last lines of an autopilot's log from before, and a failure in it as a problem | neither: nobody will write a better line after it |
| `stop` or `start` while a `resume` is under way | both go on; `stop` can leave agents running | `stop` ends the `resume` first, as it does with a `start`; `start` and `resume` refuse each other |
| `status nowhere` and the like | two errors, the second because the first left a name empty | the first one |
| A team whose record is broken, in `list` | bash's own errors, one per agent, before the line that says it | one error before that line |
| The view's `detach` without a client | may pick the updater, which has no terminal, and detach nobody | the terminal used last |
| The view's updater told to end | its tmux client stays without it, and the view's server can then not end either: both are left for good | its client ends with it (after `kill -9` not, as in bash) |
| `Ctrl-C` in `logs --follow` and `rate --watch` | ends with status 0 or 130 | 130, as with every other command |
| `status`, for what agents have written (inboxes, the queue, both logs) | as it is, terminal escapes and a `\r` too | each control character but tab and line end is a space, as in the rest of `status`; nothing is cut or joined |
| `status` for a team whose repository has moved, after the autopilot's lines | `cd`'s own error | our error, which names the place and says that the claims and the queue can't be shown. Status 1 in both |
| A `resume` told to end | ends by the signal, after the agent it is at | the same agent, then status 143, as `start`; a shell shows 143 for both |
| `resume` in the moments in which the autopilot or a `stop` holds the team | goes on | refused, as `start` is |
| The autopilot of a team whose record has no `REPO` | `KeyError: 'REPO'` in its log (since step 4) | its log names the file and what is missing |
| The help, for `stop` | ends a start that is under way first | ends a start or resume |
| An agent's terminal server that hangs | `status`, `list`, `budget`, the view's updater and whatever else asks it wait for ever | a few seconds. The agent counts as running: the server has not said that the session is gone |
| A command for which `env` can't be started (no process left) | the bash code has its environment; what had moved to Python by step 4 went on without `PATH`, `HOME` and `TMUX`, and `land-commit` was not refused to an agent | our error, status 1, and nothing is done |

## Review Focus

1. **The view that is open while the package is replaced,** and one that an older version built: `view` must find its updater, end it if the team has changed, and never leave two. Task 2.
2. **A repository or an agent's directory that is gone, a roster changed under an open view, no team at all:** `list`, `status` and `view` say so and go on. Tasks 1 and 2.
3. **What comes out of a session is not trusted:** no text of a model reaches tmux as a format or a command, or the terminal as an escape. `test_model_text_never_reaches_tmux_as_a_command` stays as it is. Tasks 1 and 2.
4. **The agents' own commands stay fast:** `T claims` starts 30 times an hour per agent. Task 2.
5. **Text that is cut,** in an inbox of more than 2,000 bytes or a log without a line end, and names in the caller's order. Task 1.

## Files

| File | Job |
| --- | --- |
| `autoteam/status.py` | new: `status`, `list`, `logs`, `report`, `rate`, `attach`. Not in the spec's table |
| `autoteam/view.py` | new: the live view |
| `autoteam/help.txt` | new: what `auto-team.sh help` prints |
| `autoteam/cli.py` | the watching commands and the help |
| `autoteam/roster.py` | a team's record without standing in its repository |
| `autoteam/system/linux.py` | `tmux`, `become`, the autopilot's state |
| `autoteam/life.py` | `resume` takes the lock of a start |
| `team-state.py` | a module: its command line goes. Sessions, killed starts |
| `team-rate.py` | takes its arguments from the caller |
| `auto-team.sh` | from 632 lines to 8 |
| `tests/compare.py` | has the nine new scenarios already, tried with `993fb1b` against itself |
| `tests/test_status.py` | new |

**What was tried before this was written down.** All of the code below ran as a prototype:

| Check | Result |
| --- | --- |
| The new scenarios, bash against Python | 46 steps, 0 differ but the one meant. For the view they compare all of tmux's options, keys, hooks, windows and tiles after every action |
| The whole comparison | 564 steps, 0 differ but those meant |
| The whole suite | 585 tests, OK (1 skipped as before), after five existing tests were adapted: task 3 names them |
| `tests/test_status.py` | 7 tests, all pass; the seventh came after the run of the suite above. Five fail with bash, each on one of the differences. The other two hold for both: a broken record, and a view that the version before opened |
| The updater's end | it was changed last: `tests.test_status` and the view's 10 tests passed after it, the view's scenarios are at 0, and no tmux process is left |
| Python 3.10 and 3.14 | 103 tests of the view, `status`, the team and the planner, OK on both |

**What it costs,** a team of 20 agents, both versions with their Python compiled, median of 5 to 9:

| | bash | Python |
| --- | --- | --- |
| `status` | 800 ms | 145 ms |
| `T claims` | 45 ms | 42 ms |
| `list` | 100 ms | 87 ms |
| `view`, until it is there | 180 ms | 149 ms |
| The grid of 20 tiles | 129 ms | 105 ms |
| The next page of the grid | 79 ms | 85 ms |
| Evening the tiles after a resize | 37 ms | 58 ms |
| The view's updater, memory | 26 MB | 21 MB |
| `tests/bench.py team`, a whole team at work | 199.4 s | 199.5 s |

It is a prototype all the same: where it disagrees with bash and the table doesn't say so, bash is right.

---

### Task 1: What is printed once

**Files:**
- Create: `autoteam/status.py`, `tests/test_status.py`
- Modify: `autoteam/roster.py`, `autoteam/gitrepo.py`, `autoteam/texts.py`, `autoteam/planner.py`, `autoteam/system/linux.py`, `autoteam/cli.py`, `team-state.py`, `team-rate.py`, `auto-team.sh:303-350,591-627`
- Test: `tests/test_render_gate.py:477-480` (how it makes a `state.Team`)

**Interfaces:**
- Consumes: `team_of`, `run_name`, `agent_dir` (roster), `live_runs`, `limit` (budget), `is_up`, `find_agent`, `OMP` (life), `agents.claims`, `agents.queue`
- Produces:

```python
# roster.py
def recorded(repo) -> tuple                       # (the team file's settings, its Roster), wherever the caller stands
# gitrepo.py
def newest_cycle(at, repo=".") -> str
# texts.py
def in_order(names) -> list                       # as a shell's * sorts them in the caller's language
# system
def pilot_state(name) -> str                      # systemd's word for a team's autopilot, "" without an answer
def become(argv)                                  # end as another program, which has the terminal from then on
# team-state.py
class Team: __init__(self, repo, roster, runs, home, batch_cap=60, autopilot=True)
# team-rate.py
def main(args) -> int
# status.py
def followed(repo, settings, roster) -> state.Team
```

- [ ] **Step 1: Write the failing tests.** `tests/test_status.py`. Here only `test_rate_...` and `test_a_record_...`, with the class's helpers. The test of a view across versions comes in task 2, the other four in task 3.

```python
"""What status, list and rate say of a team when something is odd, and a resume that is told to end."""
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

ITEM = "c1-001 (core, S, P0): Only — works"


class Status(unittest.TestCase):
    def env(self, repo=None, **env):
        e = Env(FAKE_OMP_IDLE="1", **env)
        self.addCleanup(e.__exit__)
        if repo:
            e.repo = os.path.join(e.tmp, repo)
            os.makedirs(e.repo)
        e.git_repo([ITEM])
        return e

    def a_team(self, e):
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def shown(self, e):
        return {l.split()[0]: l.split()[2] for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  ") and len(l.split()) > 4}

    def test_a_terminal_server_without_a_session_is_no_running_agent(self):
        e = self.env()
        self.a_team(e)
        self.assertEqual(self.shown(e)["coder1"], "running")
        e.team("stop", e.repo)
        e.tmux("auto-omp-app-coder1", "-f", "/dev/null", "new-session", "-d", "-s", "x", "sleep 300", ";", "set", "-g", "exit-empty", "off")
        e.tmux("auto-omp-app-coder1", "kill-session", "-t", "x")
        self.assertEqual(self.shown(e)["coder1"], "stopped")

    def test_rate_counts_the_agents_of_a_project_outside_the_home_directory(self):
        e = self.env("work/app")
        self.a_team(e)
        d = os.path.join(e.home, ".omp/agent/sessions", "-" + e.repo.replace("/", "-") + "--")  # as omp names it
        os.makedirs(d, exist_ok=True)
        now = int(time.time() * 1000)
        with open(d + "/s.jsonl", "w") as f:
            f.write('{"type":"message","message":{"role":"assistant","provider":"fake","model":"m","stopReason":"stop","timestamp":%d,"completedAt":%d,'
                    '"usage":{"input":10,"output":600}}}\n' % (now, now))
        self.assertRegex(e.team("rate", e.repo, "60").stdout, r"(?m)^  lead +10\.0 ")

    def test_a_record_that_cannot_be_read_does_not_hide_the_other_teams(self):
        e = self.env()
        self.a_team(e)
        with open(os.path.join(e.home, ".omp/auto-team/aaa.team"), "w") as f:
            f.write("PHASE=team\n")
        out = e.team("list").stdout
        self.assertIn("aaa: can't be read (", out)
        self.assertRegex(out, r"(?m)^app +4/4 +running ")

    def test_a_start_that_was_killed_is_a_problem_also_without_an_autopilot(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team/app")
        with open(home + "/start-failed", "w") as f:
            f.write("auto-team.sh start app x\n")
        problem = lambda: [l for l in e.team("status", e.repo).stdout.splitlines() if "problem:" in l]
        self.assertRegex("".join(problem()), "the team did not start: it was killed .* fix that, then: auto-team.sh start app x")
        with subprocess.Popen(["flock", "-F", home, "sleep", "300"]) as under_way:  # as a start has it
            try:
                e.until(lambda: not problem(), 10, "status to see that a start is under way")
            finally:
                under_way.kill()

    def test_the_autopilots_own_failure_shows_in_an_architects_part_and_not_once_it_is_off(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team/app")
        with open(home + "/pilot.log", "w") as f:
            f.write("[2026-01-01T00:00:00+00:00] the autopilot failed: no room\n")
        self.assertNotIn("no room", e.team("status", e.repo).stdout)
        with open(home + "/architect", "w") as f:
            f.write("working\n")
        e.sh("sed", "-i", "s/^PHASE=.*/PHASE=architect/", home + ".team")
        self.assertRegex(e.team("status", e.repo).stdout, "problem: autopilot: .*the autopilot failed: no room")

    def test_stop_ends_a_resume_that_is_under_way(self):
        e = self.env()
        self.a_team(e)
        e.team("stop", e.repo)
        # The second agent's resume waits in systemctl until stop has been typed.
        os.makedirs(e.tmp + "/bin")
        with open(e.tmp + "/bin/systemctl", "w") as f:
            f.write(f'#!/bin/bash\ncase "$*" in *enable*app-coder1*) : >{e.tmp}/at; until [[ -e {e.tmp}/go ]]; do sleep 0.05; done ;; esac\n'
                    f'exec {os.path.dirname(os.path.abspath(__file__))}/fakes/systemctl "$@"\n')
        os.chmod(e.tmp + "/bin/systemctl", 0o755)
        env = {**e.env, "PATH": f"{e.tmp}/bin:{e.env['PATH']}"}
        p = subprocess.Popen([e.scripts + "/auto-team.sh", "resume", e.repo], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.kill)
        e.until(lambda: os.path.exists(e.tmp + "/at"), 30, "the second agent's resume")
        stop = subprocess.Popen([e.scripts + "/auto-team.sh", "stop", e.repo], env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1)
        open(e.tmp + "/go", "w").close()
        out = stop.communicate(timeout=60)[0]
        self.assertIn("is under way: ending it first", out)
        self.assertEqual(p.wait(30), 143)
        time.sleep(1)
        self.assertEqual([a for a in ("", "-coder1", "-coder2", "-keeper") if not e.tmux("auto-omp-app" + a, "has-session", check=False).returncode], [])

    @unittest.skipUnless(os.environ.get("OLD_TEAM"), "needs OLD_TEAM, the auto-team.sh of an older checkout")
    def test_a_view_that_the_version_before_opened_goes_on_with_one_updater(self):
        e = self.env()
        self.a_team(e)
        view = "auto-team-view-app"
        updaters = lambda: e.sh("pgrep", "-f", f"__names {e.repo} {view}$", check=False).stdout.split()
        e.sh(os.environ["OLD_TEAM"], "view", e.repo, check=False)  # it cannot attach here, but the view is there
        e.until(updaters, 10, "the updater")
        first = updaters()
        e.team("view", e.repo, check=False)
        self.assertEqual(updaters(), first)
        e.team("__ui", e.repo, view, "grid")
        self.assertEqual(e.tmux(view, "display", "-p", "-t", "view:", "#{window_name} #{window_panes}").stdout, "grid 4\n")
        e.sh("sed", "-i", "/^coder2/d", os.path.join(e.home, ".omp/auto-team/app/roster"))
        e.team("view", e.repo, check=False)  # another team: the view is built again
        e.until(lambda: len(updaters()) == 1 and updaters() != first, 10, "one new updater in the old one's place")
        self.assertEqual(e.tmux(view, "show", "-gv", "@agents").stdout, "tester coder1 keeper\n")
        e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
```

Run: `python3 -B -m unittest tests.test_status`. Expected: `test_rate_...` FAILS with `0.0`; `test_a_record_...` passes with both.

- [ ] **Step 2: The team's record without its repository,** the cycle of a repository by name, names in the caller's order:

```diff
--- a/autoteam/gitrepo.py
+++ b/autoteam/gitrepo.py
@@ -87,5 +87,5 @@ def main_now():

-def newest_cycle(at):
+def newest_cycle(at, repo="."):
     """The number of the newest docs/goals/cycle-N, as it is written there; "" without one."""
-    return max(re.findall(r"^docs/goals/cycle-([0-9]+)$", git("ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M), key=int, default="")
+    return max(re.findall(r"^docs/goals/cycle-([0-9]+)$", git("-C", repo, "ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M), key=int, default="")

--- a/autoteam/planner.py
+++ b/autoteam/planner.py
@@ -2,4 +2,2 @@
 the planner is given, and auto-claude.sh calls it too."""
-import contextlib
-import locale
 import os
@@ -13,3 +11,3 @@ from .roster import TEAM_HOME, Roster, repo_root, route
 from .system import cleaning_up, run_apart, within
-from .texts import SELF
+from .texts import SELF, in_order

@@ -138,7 +136,4 @@ def prompt(n, rel, roster, prev_text):
     areas = {area for name in names for area in name.split(",")} - {"", "*"}
-    # In the order sort gives them in the caller's language, or byte by byte if the system doesn't have that one.
-    with contextlib.suppress(locale.Error):
-        locale.setlocale(locale.LC_COLLATE, "")
     area_rule = f"""
-     Use these area names, which are the team's lanes (agents take items in their own lanes first, in the order the roster lists them): {",".join(sorted(areas, key=locale.strxfrm))}. Add a new area only for work none of them fits.""" if areas else ""
+     Use these area names, which are the team's lanes (agents take items in their own lanes first, in the order the roster lists them): {",".join(in_order(areas))}. Add a new area only for work none of them fits.""" if areas else ""
     # What the fast lane already proves, so the planner doesn't send that work to the live lane.
--- a/autoteam/roster.py
+++ b/autoteam/roster.py
@@ -210,18 +210,24 @@ def team(here):

-def load_team(repo):
-    recorded = read_team(team_file(repo))
-    if recorded is None:
+def recorded(repo):
+    """A team as its file has it, wherever the caller stands: (its settings, its Roster)."""
+    settings = read_team(team_file(repo))
+    if settings is None:
         raise Stop(f"no team recorded for {repo}")
-    h = here()
-    me, path = h.me, recorded.get("ROSTER", "")
+    path = settings.get("ROSTER", "")
     if not os.path.isfile(path):  # recorded before rosters existed (CODERS=N): it gets one
-        path = os.path.join(TEAM_HOME, os.path.basename(recorded["REPO"]), "roster")
+        path = os.path.join(TEAM_HOME, os.path.basename(settings["REPO"]), "roster")
         if not os.path.isfile(path):
             os.makedirs(os.path.dirname(path), exist_ok=True)
-            gen_roster(int(recorded.get("CODERS") or 3), path)
-    r = Roster(path)
+            gen_roster(int(settings.get("CODERS") or 3), path)
+    return settings, Roster(path)
+
+
+def load_team(repo):
+    settings, r = recorded(repo)
+    h = here()
+    me = h.me
     kind, lanes = next(((a.kind, a.lanes) for a in reversed(r.agents) if a.id == me), (own_kind(me), "*"))
-    return Team(recorded["REPO"], me, h.team_dir, kind, lanes, r.agents, r, r.number("area-cap", 0), r.whole("batch-cap", 60),
+    return Team(settings["REPO"], me, h.team_dir, kind, lanes, r.agents, r, r.number("area-cap", 0), r.whole("batch-cap", 60),
                 r.value("protect"), r.value("render"), r.value("render-paths"), r.value("fresh") != "off",
-                next((a.name for a in r.agents if a.kind == "gatekeeper"), ""), recorded, r.value("fast-gate", "make test"),
+                next((a.name for a in r.agents if a.kind == "gatekeeper"), ""), settings, r.value("fast-gate", "make test"),
                 r.whole("gate-retries", 1), r.number("gate-timeout", 0), r.whole("land-max", 6, "[1-9][0-9]*"))
@@ -241,6 +247,6 @@ def team_of(repo, moved=False):
     top = repo_root(repo)
-    recorded = read_team(team_file(top))
-    if recorded:
-        gone = moved and git("-C", recorded["REPO"], "rev-parse", "--git-dir").returncode
-        os.chdir(top if gone else recorded["REPO"])
+    settings = read_team(team_file(top))
+    if settings:
+        gone = moved and git("-C", settings["REPO"], "rev-parse", "--git-dir").returncode
+        os.chdir(top if gone else settings["REPO"])
     return load_team(top)
--- a/autoteam/texts.py
+++ b/autoteam/texts.py
@@ -1,2 +1,4 @@
 """Small pieces of what agents and the operator are told."""
+import contextlib
+import locale
 import os
@@ -32 +34,9 @@ def duration(minutes):
     return f"{minutes // 60}h{minutes % 60}m" if minutes >= 60 else f"{minutes}m"
+
+
+def in_order(names):
+    """Names in the order a shell's * and sort give them in the caller's language, or byte by byte if the system doesn't
+    have that one."""
+    with contextlib.suppress(locale.Error):
+        locale.setlocale(locale.LC_COLLATE, "")
+    return sorted(names, key=locale.strxfrm)
```

- [ ] **Step 3: The system's part:**

```diff
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -368,2 +368,20 @@ def stop_pilot(name):

+def pilot_state(name):
+    """What systemd says of a team's autopilot, in a word: active, inactive, failed ... "" without an answer."""
+    said = subprocess.run(["systemctl", "--user", "is-active", pilot_unit(name)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
+    return said.stdout.decode().strip()
+
+
+def tmux(server, *args, **options):
+    """Have a tmux server do something, or say something: subprocess.run's answer, as text."""
+    return subprocess.run(["tmux", "-L", server, *args], stdout=subprocess.PIPE, encoding="utf-8", errors="surrogateescape", **options)
+
+
+def become(argv):
+    """End as another program, which takes this one's place: for one that has the terminal, perhaps for days."""
+    sys.stdout.flush()
+    sys.stderr.flush()
+    os.execvp(argv[0], argv)
+
+
 def end_terminal(server):
```

- [ ] **Step 4: `team-rate.py` takes its arguments, `team-state.py` its team by name.**

```diff
--- a/team-rate.py
+++ b/team-rate.py
@@ -439,4 +439,4 @@ def lines(w, adv, agents, window, short=False, part="all"):

-def main():
-    args = sys.argv[1:]
+def main(args):
+    args = list(args)
     window, short, part, watch = 60, False, "all", False
@@ -494,3 +494,3 @@ if __name__ == "__main__":
     try:
-        sys.exit(main())
+        sys.exit(main(sys.argv[1:]))
     except (KeyboardInterrupt, BrokenPipeError):
--- a/tests/test_render_gate.py
+++ b/tests/test_render_gate.py
@@ -479,3 +479,3 @@ class RenderGate(Case):
                  "repo, roster, runs, home = sys.argv[2:6]\n"
-                 "team = state.Team(argparse.Namespace(repo=repo, roster=roster, runs=runs, home=home, batch_cap=60, autopilot=0))\n"
+                 "team = state.Team(repo, roster, runs, home, autopilot=False)\n"
                  "alerts = [team.snapshot()['alert']]\n"
```

In `team-state.py` `Team.__init__` becomes as below, `sys.dont_write_bytecode` goes (it would keep Python from keeping the compiled package), and so do `show`, `lines`, `logs` and `report` of its command line. `watch` stays there until task 2: `main` then makes `Team(a.repo, a.roster, a.runs, a.home, a.batch_cap, a.autopilot)`.

```python
    def __init__(self, repo, roster, runs, home, batch_cap=60, autopilot=True):
        self.repo, self.runs, self.name = repo, runs, os.path.basename(repo)
        self.home, self.cap, self.autopilot = home, batch_cap, autopilot
        self.roster = route.load(roster)[0]
        self.roster_path, self.roster_sig, self.render, self.paths = roster, None, False, {}
        self.dir = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "auto-team")
```

- [ ] **Step 5: Write `autoteam/status.py`:**

```python
"""What the operator asks about teams: status, list, logs, report, rate, and attach."""
import importlib
import json
import os
import re
import sys
import time

from . import agents
from .board import read
from .budget import limit, live_runs
from .gitrepo import Stop, newest_cycle
from .life import OMP, find_agent, is_up
from .roster import RUNS_DIR, TEAM_HOME, agent_dir, recorded, run_name, team_of
from .system import become, pilot_state
from .texts import SELF, duration, in_order

state = importlib.import_module("team-state")  # no name an import statement takes
throughput = importlib.import_module("team-rate")
UP = {"off": "stopped", "done": "finished", "blocked": "BLOCKED", "failed": "FAILED"}  # what status calls these; the rest is running


def followed(repo, settings, roster):
    """The team as team-state.py follows it."""
    return state.Team(repo, roster.path, RUNS_DIR, TEAM_HOME, roster.whole("batch-cap", 60), planned(settings))


def planned(settings):
    """Whether the autopilot plans the team's next cycles."""
    return (settings.get("AUTOPLAN") or "1") == "1"


def last_lines(path, count):
    return read(path).splitlines(keepends=True)[-count:]


def status(repo, how=""):
    team = team_of(repo)
    s, home = team.settings, f"{TEAM_HOME}/{os.path.basename(team.repo)}"
    snap = followed(team.repo, s, team.roster).snapshot()
    if how == "--json":
        print(json.dumps(snap, indent=1))
        return
    print(f"agents in use: {sum(n for n, _ in live_runs())} of {limit()[0]}   team size: {len(team.agents)}")
    most, architect = s.get("MAX_CYCLES", ""), s.get("PHASE") == "architect"
    print(f"autopilot: {pilot_state(os.path.basename(team.repo)) if planned(s) else 'off'}   cycle: {newest_cycle('main') or 'none'}"
          + (f"   (the autopilot has planned {s.get('CYCLE') or 0} of at most {most})" if re.fullmatch("[0-9]*[1-9][0-9]*", most) else ""))
    if architect:
        # One agent is preparing the repo (it shows below as the integrator, whose checkout it works in); the others start
        # with the team. The state is the pilot's: working, checking, repair N of M, held, failed.
        was, since = read(f"{home}/architect").rstrip("\n") or "not started", int(read(f"{home}/started") or time.time())
        print(f"phase: architect ({was.partition(':')[0]}, {duration(int((time.time() - since) / 60))})")
    if snap["alert"]:  # the team's problem line, which the view shows too
        print("  problem: " + state.omp.clean("{name}: {text} — {action}".format(**snap["alert"]), 1000))
    for a, member in zip(snap["agents"], team.agents):
        print(f"  {a['name']:<12} {a['kind']:<10} {UP.get(a['state'], 'running'):<8} {state.omp.goal_state(agent_dir(team.repo, member.id)):<7} "
              f"{state.omp.clean(a['model']) or '-':<28} {state.label(a)}")
    print(f"  (details: {SELF} logs {team.repo} <agent>; runner logs: {RUNS_DIR}/)")
    if planned(s) or architect:  # with the autopilot off, what its log ends with is of a cycle before
        print("".join(f"  pilot: {line}" for line in last_lines(f"{home}/pilot.log", 3)), end="")
    print("--- claims ---")
    agents.claims()
    print("--- waiting for the integrator ---")
    agents.queue()
    for f in sorted(f for f in os.listdir(team.dir) if re.fullmatch(r"inbox-.*\.md", f)) if os.path.isdir(team.dir) else []:
        print(f"--- unread: {f.removesuffix('.md')} ---")
        print(read(f"{team.dir}/{f}").encode("utf-8", "surrogateescape")[:2000].decode("utf-8", "surrogateescape"), end="")
    print("--- recent ---")
    print("".join(last_lines(f"{team.dir}/log", 8)), end="")


def list_teams():
    """Every team recorded on this machine, one per line."""
    names = in_order(f.removesuffix(".team") for f in os.listdir(TEAM_HOME) if f.endswith(".team") and f[0] != ".") if os.path.isdir(TEAM_HOME) else []
    for name in names:
        try:
            print(line_of(name))
        except (Stop, OSError, KeyError, ValueError) as e:  # one bad record doesn't hide the others
            sys.stdout.flush()
            print(f"auto-team: {e}", file=sys.stderr)
            print(f"{name}: can't be read ({TEAM_HOME}/{name}.team)")
    if not names:
        print("no teams recorded")


def line_of(name):
    s, roster = recorded(name)
    repo = s["REPO"]
    up = sum(is_up(run_name(agent_dir(repo, a.id))) for a in roster.agents)
    doing = "architect" if s.get("PHASE") == "architect" else "running" if up else "stopped"
    return (f"{name:<20} {f'{up}/{len(roster.agents)}':<6} {doing:<8} cycle:{newest_cycle('main', repo) or '-':<5} "
            f"autopilot:{(pilot_state(name) or 'unknown') if planned(s) else 'off':<9} {repo}")


def logs(repo, who, follow=""):
    team = team_of(repo)
    state.logs(followed(team.repo, team.settings, team.roster), who, bool(follow))


def report(repo, hours="24"):
    team = team_of(repo)
    if not re.fullmatch("[0-9]+", hours or "24"):
        raise Stop("hours must be a number")
    state.report(followed(team.repo, team.settings, team.roster), float(hours or 24))


def attach(repo, who="tester"):
    team = team_of(repo)
    become([OMP, "attach", agent_dir(team.repo, find_agent(team, who or "tester").id)])


def rate(repo, *args):
    team, seconds, how = team_of(repo), "", ""
    for a in args:
        if a in ("--watch", "--short", "--short-advisors"):
            how = a
        elif re.fullmatch("[0-9]+", a):
            seconds = a
        else:
            raise Stop("seconds must be a number")
    # The one-line monitors average over 5 minutes: over 1 a few big uncached calls swing them wildly.
    seconds = seconds or ("300" if how.startswith("--short") else "60")
    more = {"--short-advisors": ["--short", "--part", "advisors"]}.get(how, [how] if how else [])
    return throughput.main([*more, "--window", seconds, *(f"{a.name}={state.omp.session_dir(agent_dir(team.repo, a.id))}" for a in team.agents)])
```

- [ ] **Step 6: Hand the names on.** In `cli.py`, without the lines of `view`, `__names`, `__ui` and the help, which come in task 2:

```diff
--- a/autoteam/cli.py
+++ b/autoteam/cli.py
@@ -2,2 +2,3 @@
 import contextlib
+import importlib
 import os
@@ -71,2 +72,28 @@ COMMANDS = {  # name: (function, how many arguments it needs, its usage, and how
 }
+# Their modules read omp's sessions, with much that no agent's command needs: they are imported for these alone.
+WATCHING = {  # name: (where it is, how many arguments it needs, its usage, how many more it may be given)
+    "status": ("status.status", 1, "status <repo> [--json]", 1),
+    "list": ("status.list_teams", 0, "", 0),
+    "logs": ("status.logs", 2, "logs <repo> <agent> [--follow]", 1),
+    "report": ("status.report", 1, "report <repo> [hours]", 1),
+    "attach": ("status.attach", 1, "attach <repo> [agent]", 1),
+    "rate": ("status.rate", 1, "rate <repo> [seconds] [--watch | --short | --short-advisors]", sys.maxsize),
+    "view": ("view.view", 1, "view <repo> [--grid [tiles per page, 1-32]]", 2),
+    "__names": ("view.names", 2, "", 0),  # what keeps the view current
+    "__ui": ("view.ui", 2, "", 3),  # what its keys and buttons do
+}
+
+
+def command(name):
+    """A command as COMMANDS has it, or None."""
+    if name not in WATCHING:
+        return COMMANDS.get(name)
+    where, *rest = WATCHING[name]
+    module, _, function = where.partition(".")
+    return getattr(importlib.import_module(f"autoteam.{module}"), function), *rest
+
+
+def usage():
+    with open(os.path.join(os.path.dirname(__file__), "help.txt"), encoding="utf-8") as f:
+        print(f.read(), end="")

@@ -81,4 +108,8 @@ def main():
         signal.signal(signal.SIGPIPE, signal.SIG_DFL)
-    name, args = sys.argv[1], [os.fsencode(a).decode("utf-8", "surrogateescape") for a in sys.argv[2:]]
-    run, needs, usage, *more = COMMANDS[name]
+    name, *args = [os.fsencode(a).decode("utf-8", "surrogateescape") for a in sys.argv[1:]] or [""]
+    known = command(name)
+    if not known:
+        usage()
+        sys.exit(name != "help")
+    run, needs, how, *more = known
     if name in ("land", "land-batch", "land-commit", "add", "wontfix", "doctor", "start", "architect", "stop", "resume", "__pilot"):  # these take their time: what they say is seen at once, also in a pipe
@@ -87,3 +118,3 @@ def main():
         if len(args) < needs:
-            raise Stop(f"usage: {SELF} {usage}")
+            raise Stop(f"usage: {SELF} {how}")
         status = run(*args[:needs + sum(more)]) or 0
```

In `auto-team.sh` the six names go into the second line of the `case` at line 178, and their bash (303-350, 591-627) goes, with `rate_args`, `session_dir`, `human_min` and `cycle_no`, which nothing else calls.

- [ ] **Step 7: Run.** `tests.test_status tests.test_team tests.test_doctor tests.test_handoff tests.test_render_gate tests.test_habits tests.test_runner`, with `OLD_TEAM=/tmp/ao-step4/auto-team.sh`, and `tests/compare.py /tmp/ao-step4` with `--only` for `status status-of-the-autopilot list-of-teams logs report rate attach`. Expected: OK, and 0 differ.
- [ ] **Step 8: Commit** `feat(team): status, list, logs, report, rate and attach run from Python`

---

### Task 2: The view, and the end of the bash

**Files:**
- Create: `autoteam/view.py`, `autoteam/help.txt`
- Modify: `autoteam/cli.py`, `team-state.py`, `auto-team.sh` (all of it)
- Test: `tests/test_team.py:626`

**Interfaces:**
- Consumes: `followed`, `state` (status), `recorded`, `find_agent`, `tmux`, `become`, `end_terminal`, `processes`, `arguments`, `tell_to_end`, `lock` (system)
- Produces: `view.view(repo, how="", per="")`, `view.names(repo, server)`, `view.ui(repo, server, action="", arg="", client="")`. The names `__names` and `__ui` and their arguments stay: a view that is open calls them.

- [ ] **Step 1: See the comparison fail.** `tests/compare.py /tmp/ao-step4 --only view-built --only view-used` passes while the view is bash. It compares all of tmux's options, keys, hooks, windows and tiles after every action, so it is the test of this task. Let `view` in `auto-team.sh` do nothing for a moment and see that both scenarios differ. Add `test_a_view_that_the_version_before_opened_...` to `tests/test_status.py` (task 1 has the text); it needs `OLD_TEAM` and passes while the view is bash.
- [ ] **Step 2: Write `autoteam/view.py`:**

```python
"""The live view: a tmux server of its own with the overview (team-ui.py), the grid and each agent's screen, what its keys
and buttons do (__ui), and the updater that keeps it current (__names). It speaks to tmux in tmux's own language."""
import importlib
import os
import re
import shutil
import tempfile
import time
from subprocess import DEVNULL as QUIET, STDOUT

from .board import drop
from .gitrepo import Stop
from .life import find_agent
from .roster import TEAM_HOME, agent_dir, recorded, run_name, safe, team_of
from .status import followed, state
from .system import arguments, become, cleaning_up, end_terminal, lock, processes, tell_to_end, tmux
from .texts import SELF, q

grid = importlib.import_module("team-grid")
MOST = 32  # tiles on one page of the grid
UI = os.path.join(os.path.dirname(SELF), "team-ui.py")
BASE = "#[bg=colour236 fg=colour250]"


def esc(text):
    """tmux expands # in the commands it runs, so a # in a path has to be doubled."""
    return text.replace("#", "##")


def words(*argv):
    return "".join(q(a) + " " for a in argv)


def view(repo, how="", per=""):
    if how == "--grid" and per and not (re.fullmatch("[0-9]{1,2}", per) and 1 <= int(per) <= MOST):
        raise Stop(f"--grid takes 1 to {MOST} tiles per page")
    team = team_of(repo)
    repo, ids = team.repo, " ".join(a.id for a in team.agents)
    v = "auto-team-view-" + safe(os.path.basename(repo))
    if tmux(v, "show", "-gqv", "@agents", stderr=QUIET).stdout.rstrip("\n") != ids:
        end_terminal(v)
        # An updater from before (it may be an older version) would take the new view for its own.
        for pid in updaters(repo, v):
            tell_to_end(pid)
        build(repo, v, ids)
        start_updater(repo, v)
    elif not updaters(repo, v):
        start_updater(repo, v)  # it keeps the overview alive as well as current, so a view without one is half a view
    if how == "--grid":
        ui(repo, v, *(["size", per] if per else ["grid"]))
    os.environ.pop("TMUX", None)
    become(["tmux", "-L", v, "attach", "-t", "view"])


def updaters(repo, v):
    """The processes that keep this view current. bash calls them the same."""
    return [pid for pid in processes() if arguments(pid)[-3:] == ["__names", repo, v]]


def start_updater(repo, v):
    tell(v, "run-shell", "-b", esc(words(SELF, "__names", repo, v)) + " >/dev/null 2>&1")


def tell(v, *args):
    """What the view can't be without: if tmux refuses it, which it says itself, that is the end."""
    if tmux(v, *args).returncode:
        raise SystemExit(1)


def button(name, colour, text):
    return f"#[range=user|{name}]#[bg={colour} fg=colour231] {text} #[norange]{BASE} "


def has(window):
    """A format that is true if the view has that window."""
    return "#{W:#{?#{==:#{window_name},%s},1,}}" % window


def build(repo, v, ids):
    """The view's server, with everything but its updater."""
    snapshot = f"{TEAM_HOME}/{os.path.basename(repo)}/state.json"
    drop(snapshot)  # the updater writes the first snapshot: don't show an old one or take two
    overview = words("python3", "-B", UI, snapshot, SELF, repo, v)
    size = shutil.get_terminal_size()
    # Its own server without the user's tmux.conf: the settings below can't touch other sessions, and theirs (base-index,
    # key bindings) can't break the view.
    tell(v, "-f", "/dev/null", "new-session", "-d", "-s", "view", "-n", "overview", "-x", str(size.columns), "-y", str(size.lines), overview)
    # The overview is the way back from every other window, so it must outlive its program. The window stays when the program
    # ends, and the updater starts the program again, or builds the window again from @overview if it was closed. (Not
    # tmux's pane-died hook: tmux 3.4 can miss that its child has ended until another one does.)
    tell(v, "set", "-g", "@overview", overview, ";", "set", "-w", "-t", "view:=overview", "remain-on-exit", "on")
    me = f"{q(SELF)} __ui {q(repo)} {v}"

    def ours(action):
        return f'run-shell "{esc(f"{me} {action}")}"'
    top = f"#[align=left]{BASE} {esc(os.path.basename(repo))}  " + "#{?#{==:#{window_name},overview},," + button("overview", "colour28", "◀ Overview") + "}"
    top += "#{?#{==:#{window_name},grid},#{?window_zoomed_flag," + button("grid", "colour28", "◀ All agents") + ",}," + button("grid", "colour25", "▦ Grid") + "}"
    tiles = (button("less", "colour25", "−") + "#{@grid_per} per page " + button("more", "colour25", "+")
             + "#{?#{==:#{@grid_pages},1}," + button("prev", "colour25", "◀") + "#{@grid_at} " + button("next", "colour25", "▶") + ",}")
    top += "#{?#{&&:#{==:#{window_name},grid},#{!=:#{window_zoomed_flag},1}}," + tiles + ",}" + button("help", "colour240", "? Help")
    top += "#{?#{e|>=:#{client_width},#{?#{==:#{window_name},grid},220,170}},#[fg=colour220]#{@rate}" + BASE + "  #[fg=colour213]#{@adv}" + BASE + ",}"
    top += "#[align=right]" + button("close", "colour88", "✕ Close view")
    # assume-paste-time 0: tmux takes keys that arrive within a millisecond of each other for a paste and skips their
    # bindings, and a slow connection delivers typed keys in such bursts. Ctrl-a then did nothing but leave the next key to
    # be read as a command.
    tell(v, "set", "-g", "prefix", "C-a", ";", "unbind", "C-b", ";", "bind", "C-a", "send-prefix", ";", "set", "-g", "mouse", "on",
         ";", "set", "-s", "escape-time", "10", ";", "set", "-g", "assume-paste-time", "0",
         ";", "set", "-g", "status", "on", ";", "set", "-g", "status-position", "top", ";", "set", "-g", "status-style", "bg=colour236 fg=colour250",
         ";", "set", "-g", "pane-border-format", " #[bold]#{pane_title}#[nobold] #[fg=#{?#{@col},#{@col},colour250}]#{@doing}#[default] ",
         ";", "set", "-g", "pane-active-border-style", "fg=green", ";", "set", "-g", "allow-rename", "off",
         ";", "set", "-g", "automatic-rename", "off", ";", "set", "-g", "status-interval", "15", ";", "set", "-g", "status-format[0]", top,
         ";", "set", "-g", "@agents", ids, ";", "set", "-g", "@rate", "", ";", "set", "-g", "@adv", "", ";", "set", "-g", "@layout", me + " layout")
    # Older tmux has no allow-set-title; a failed option would abort the chain above, so set it apart at whichever scope
    # (session, window or pane) this tmux knows the option at.
    for scope in "-g", "-gw", "-gp":
        if not tmux(v, "show-options", scope, "allow-set-title", stderr=QUIET).returncode:
            tell(v, "set", scope, "allow-set-title", "off")
            break
    # Ctrl-a then: o overview, g grid, ? help, + - t tiles per page, n p pages. d detaches (tmux's own). Going to a window
    # that is open is tmux's own work: starting us for it would hold the key up. Only a grid that isn't built yet needs us.
    tell(v, "bind", "o", "if", "-F", has("overview"), "select-window -t view:=overview", ours("overview"))
    tell(v, "bind", "?", "if", "-F", has("overview"), "select-window -t view:=overview ; send-keys -t view:=overview ?", ours("help"))
    tell(v, "bind", "g", "if", "-F", has("grid"), "select-window -t view:=grid", ours("grid"))
    for key, more in ("+", "more"), ("=", "more"), ("-", "less"):
        tell(v, "bind", key, "run-shell", esc(f"{me} size {more}"))
    tell(v, "bind", "t", "command-prompt", "-N", "-p", f"Tiles per page (1-{MOST}):", ours("size '%%'"))
    for key, to, else_ in ("n", "next", "next-window"), ("p", "prev", "previous-window"):
        tell(v, "bind", key, "if", "-F", "#{==:#{window_name},grid}", ours(f"page {to}"), else_)
    # Click a tile in the grid: enlarge it. Anywhere else the click goes to the program in the pane.
    tell(v, "bind", "-n", "MouseDown1Pane", "if", "-F", "#{||:#{==:#{window_panes},1},#{||:#{window_zoomed_flag},#{!=:#{window_name},grid}}}",
         "select-pane -t = ; send-keys -M", "select-pane -t = ; resize-pane -Z")
    # A press within 0.3 s of the last one is not a MouseDown to tmux but a SecondClick, and the one after that a
    # TripleClick, wherever they land: unbound, every other quick click was lost.
    for press in "MouseDown1Status", "SecondClick1Status", "TripleClick1Status":
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(f"bind -n {press} {{\n{click(me)}}}\n")
            f.flush()
            r = tmux(v, "source-file", f.name, stderr=STDOUT)
        # A tmux that doesn't know the later presses by these names still gets the first.
        if r.returncode and press == "MouseDown1Status":
            raise Stop(f"tmux did not take the view's buttons: {r.stdout.partition(chr(10))[0]}")
    # The grid's agent buttons need more status rows. A window change sets the rows at once, as fit last laid them out
    # (@grid_rows), so nothing moves afterwards and no other window starts us. The grid then has its tiles evened for the
    # terminal as it is now, as a resize or an attach does.
    tell(v, "set-hook", "-g", "session-window-changed",
         "if -F '#{==:#{window_name},grid}' 'set -gF status \"#{?@grid_rows,#{@grid_rows},on}\" ; run-shell \"#{@layout}\"' 'set -g status on'")
    for hook in "client-resized", "client-attached":
        tell(v, "set-hook", "-g", hook, 'run-shell "#{@layout}"')


def click(me):
    """What a click on a button does. As with the keys, what needs nothing built is tmux's own work: the overview, the help,
    closing, the grid when it is open, and an agent on the grid's page (its tile is pane <agent> - @first). Starting us for
    those held every click up. tmux reads the binding from a file, because only there can its commands nest, and they must:
    the button under the pointer is looked up when a command runs, and by then an earlier one may have redrawn the bar. So
    one button is settled on before anything is done."""
    at = "#{mouse_status_range}"
    agent = "#{s/^p//:mouse_status_range}"
    tile = "#{e|-:%s,#{@first}}" % agent
    command = esc(f"{me} click") + f' "{at}" "#{{client_name}}"'
    us = "run-shell '" + command.replace("'", "'\"'\"'") + "'"
    return f"""\
  if -F '#{{==:{at},overview}}' {{ if -F '{has("overview")}' {{ select-window -t view:=overview }} {{ {us} }} }} {{
  if -F '#{{==:{at},help}}' {{ if -F '{has("overview")}' {{ select-window -t view:=overview ; send-keys -t view:=overview ? }} {{ {us} }} }} {{
  if -F '#{{==:{at},close}}' {{ detach-client }} {{
  if -F '#{{==:{at},grid}}' {{
    if -F '#{{==:#{{window_name}}#{{window_zoomed_flag}},grid1}}' {{ resize-pane -Z -t view:=grid ; run-shell "#{{@layout}}" }} {{
      if -F '{has("grid")}' {{ select-window -t view:=grid }} {{ {us} }}
    }}
  }} {{
  if -F '#{{m/r:^p[0-9]+$,{at}}}' {{
    if -F '#{{&&:#{{==:#{{window_name}},grid}},#{{&&:#{{e|>=:{tile},0}},#{{e|<:{tile},#{{window_panes}}}}}}}}' {{
      set -gF @grid_anchor '{agent}' ; run-shell -C 'select-pane -t view:=grid.{tile}' ; if -F '#{{!=:#{{window_zoomed_flag}},1}}' {{ resize-pane -Z }}
    }} {{ {us} }}
  }} {{
  if -F '#{{m/r:^(more|less|prev|next)$,{at}}}' {{ {us} }}
  }} }} }} }} }}
"""


def names(repo, v):
    """The updater: keep the snapshot, the tiles' titles and the windows' names current while the view is there."""
    settings, roster = recorded(repo)
    team = followed(settings["REPO"], settings, roster)
    # Told to end, it takes its own tmux client with it (watch): one that is left without its program hangs, and the view's server
    # then cannot end either.
    with cleaning_up(lambda: None):
        state.watch(team, v, f"{TEAM_HOME}/{os.path.basename(team.repo)}/state.json")


def ui(repo, v, act="", arg="", client=""):
    """What the view's keys and buttons do: <action> [agent | what was clicked | number] [client]."""
    settings, roster = recorded(repo)
    return View(settings["REPO"], roster, v).do(act, arg, client)


class View:
    """The grid shows `per` tiles on each of `pages` pages; tile t of page p is agent p * per + t."""

    def __init__(self, repo, roster, server):
        self.repo, self.roster, self.agents, self.server = repo, roster, roster.agents, server
        self.n = len(self.agents)
        self.most = min(self.n, MOST)
        at = self.ask("display", "-p", "#{?@grid_size,#{@grid_size},0} #{?@grid_page,#{@grid_page},0}").split()
        self.per, self.page = (int(w) if w.isdigit() else 0 for w in (at + ["", ""])[:2])
        if not 1 <= self.per <= self.most:
            self.per = self.most
        self.count()

    def count(self):
        self.pages = (self.n + self.per - 1) // self.per
        self.page = min(self.page, self.pages - 1)

    def tmux(self, *args):
        """Whether tmux did it. Its error goes to the caller."""
        return not tmux(self.server, *args).returncode

    def ask(self, *args):
        return tmux(self.server, *args, stderr=QUIET).stdout.rstrip("\n")

    def mirror(self, i, own=False):
        """Each mirror attaches to one agent's own tmux server and attaches again if that drops. An agent's screen has one
        size, and its grid tile decides it. The mirror in the agent's own window (own) attaches without a say in it; the
        updater gives it the say while that window is the one in front."""
        run = run_name(agent_dir(self.repo, self.agents[i].id))
        return (f"while :; do env -u TMUX tmux -L {q('auto-' + run)} attach{' -f ignore-size' if own else ''} -t {q(run)} 2>/dev/null || "
                f'{{ clear; echo "{self.agents[i].name} is not running. Ctrl-a o: overview"; sleep 5; }}; done')

    def overview(self):
        """Go to the overview; if its window was closed, the updater is building it again."""
        for _ in range(25):
            if not tmux(self.server, "select-window", "-t", "view:=overview", stderr=QUIET).returncode:
                return
            time.sleep(0.2)
        raise Stop(f"the overview is gone and nothing has built it again: close this view (✕) and run '{SELF} view {self.repo}'")

    def show_page(self, page):
        """Go to that page, building its tiles if they aren't the ones on screen."""
        self.tmux("set", "-g", "@grid_page", str(page))
        with lock(f"{TEAM_HOME}/{os.path.basename(self.repo)}/grid.lock"):
            # Keys pressed meanwhile have moved on: build only what is wanted now.
            self.per, self.page = map(int, self.ask("display", "-p", f"#{{?@grid_size,#{{@grid_size}},{self.per}}} #{{@grid_page}}").split())
            self.count()
            if self.ask("show", "-wqv", "-t", "view:=grid", "@tiles") != f"{self.per}:{self.page}":
                self.tiles()
            else:
                self.tmux("select-window", "-t", "view:=grid")
            self.fit()

    def tiles(self):
        first = self.page * self.per
        last = min(first + self.per, self.n)
        # Built on a big virtual screen so that every split fits, then given back to the client's size. Every tile in one call
        # to tmux: one call each cost a page of 20 about 0.4 s.
        new = self.ask("new-window", "-dP", "-F", "#{window_id}", "-t", "view:", "-n", "grid-next", self.mirror(first))
        build = ["set", "-w", "-t", new, "pane-border-status", "top", ";", "set", "-w", "-t", new, "@tiles", f"{self.per}:{self.page}",
                 ";", "set", "-w", "-t", new, "@first", str(first), ";", "resize-window", "-t", new, "-x", "400", "-y", "120",
                 ";", "select-pane", "-t", new + ".0", "-T", self.agents[first].name]
        for i in range(first + 1, last):
            build += [";", "split-window", "-t", new, self.mirror(i), ";", "select-pane", "-T", self.agents[i].name, ";", "select-layout", "-t", new, "tiled"]
        self.tmux(*build, ";", "select-pane", "-t", new + ".0", ";", "set", "-wu", "-t", new, "window-size", ";", "select-window", "-t", new)
        if tmux(self.server, "kill-window", "-t", "view:=grid", ";", "rename-window", "-t", new, "grid", stderr=QUIET).returncode:  # there was none
            self.tmux("rename-window", "-t", new, "grid")

    def fit(self):
        """Lay the grid out for the terminal as it is now: the rows of agent buttons, then even tiles."""
        name, first, width = (self.ask("display", "-p", "-t", "view:", "#{window_name} #{?@first,#{@first},0} #{window_width}").rsplit(" ", 2) + ["", ""])[:3]
        if name != "grid":
            if self.ask("show", "-gv", "status") != "on":
                self.tmux("set", "-g", "status", "on")
            return
        rows, row, used = [], "", 0
        for i, a in enumerate(self.agents):
            label = f" {a.name} "
            if used and used + len(label) + 1 > int(width) - 2:
                rows.append(row)
                row, used = "", 0
            zoomed = "#{&&:#{window_zoomed_flag},#{==:#{pane_index},%d}}" % (i - int(first))
            row += (f"#[range=user|p{i}]#{{?{zoomed},#[bg=colour28 fg=colour231 bold],#[bg=#{{?#{{@st{i}}},#{{@st{i}}},colour240}} fg=colour231]}}"
                    f"{label}#[norange]{BASE} ")
            used += len(label) + 1
        rows.append(row)
        if len(rows) > 4:
            rows[3:] = ["more agents than fit here: #[range=user|overview]#[bg=colour28 fg=colour231] open the overview #[norange]"]
        bar = [w for j, row in enumerate(rows, 1) for w in ("set", "-g", f"status-format[{j}]", f"#[align=left]{BASE} {row}", ";")]
        high = str(1 + len(rows))
        self.tmux(*bar, "set", "-g", "status", high, ";", "set", "-g", "@grid_rows", high, ";", "set", "-g", "@grid_per", str(self.per),
                  ";", "set", "-g", "@grid_pages", str(int(self.pages > 1)), ";", "set", "-g", "@grid_at", f"{self.page + 1}/{self.pages}")
        at = self.ask("display", "-p", "-t", "view:=grid", "#{window_width} #{window_height} #{window_panes} #{window_zoomed_flag}").split()
        # A new layout would shrink an enlarged tile again; the button that does that calls us after. tmux looks once more as
        # it lays the tiles out: one may have been enlarged since we looked.
        shape = grid.layout(*map(int, at[:3])) if at[3:] == ["0"] else None
        if shape:
            self.tmux("if", "-F", "-t", "view:=grid", "#{!=:#{window_zoomed_flag},1}", f"select-layout -t view:=grid '{shape}'")

    def window(self, name, command):
        """Go to that window, opening it if it isn't there."""
        if tmux(self.server, "select-window", "-t", f"view:={name}", stderr=QUIET).returncode:
            self.tmux("new-window", "-t", "view:", "-n", name, command)

    def do(self, act, arg, client):
        if act == "click":
            act, arg = {"more": ("size", arg), "less": ("size", arg), "prev": ("page", arg), "next": ("page", arg),
                        "close": ("detach", "")}.get(arg, (arg, arg))
            if re.fullmatch("p[0-9]{1,3}", act) and int(act[1:]) < self.n:
                return self.enlarge(int(act[1:]))
            if act == "grid" and self.ask("display", "-p", "-t", "view:", "#{window_name}#{window_zoomed_flag}") == "grid1":
                self.tmux("resize-pane", "-Z", "-t", "view:=grid")
                return self.fit()
            if act not in ("overview", "help", "grid", "size", "page", "detach"):
                return
        if act == "overview":
            self.overview()
        elif act == "help":
            self.overview()
            self.tmux("send-keys", "-t", "view:=overview", "?")
        elif act == "open":
            a = find_agent(self, arg)
            self.window(a.name, self.mirror(self.agents.index(a), own=True))
        elif act == "logs":
            a = find_agent(self, arg)
            self.window(f"logs-{a.name}", words(SELF, "logs", self.repo, a.id, "--follow"))
        elif act == "detach":
            client = client or self.latest_client()
            return bool(client) and not self.tmux("detach-client", "-t", client)
        elif act == "grid":
            if tmux(self.server, "select-window", "-t", "view:=grid", stderr=QUIET).returncode:
                self.show_page(0)
        elif act == "size":  # tiles per page: more, less or a number
            if arg not in ("more", "less") and not re.fullmatch("[0-9]{1,4}", arg):
                return
            want = {"more": self.per + 1, "less": self.per - 1}[arg] if arg in ("more", "less") else int(arg)
            self.per = max(1, min(want, self.most))
            self.tmux("set", "-g", "@grid_size", str(self.per))
            # Stay on the page of the agent last paged or clicked to, however often the size changes.
            self.show_page(int(self.ask("show", "-gqv", "@grid_anchor") or 0) // self.per)
        elif act == "page":
            want = (self.page + (-1 if arg == "prev" else 1)) % self.pages
            self.tmux("set", "-g", "@grid_anchor", str(want * self.per))
            self.show_page(want)
        elif act == "layout":
            self.fit()
        else:
            raise Stop(f"unknown view action '{act}'")

    def enlarge(self, i):
        """Show an agent's tile over the whole grid."""
        self.tmux("set", "-g", "@grid_anchor", str(i))
        if i // self.per != self.page:
            self.show_page(i // self.per)
        tile = f"view:=grid.{i % self.per}"
        self.tmux("select-pane", "-t", tile)
        if self.ask("display", "-p", "-t", "view:=grid", "#{window_zoomed_flag}") != "1":
            self.tmux("resize-pane", "-Z", "-t", tile)

    def latest_client(self):
        """The terminal that was used last. The updater attaches too, without a terminal."""
        rows = [l.split(" ", 2) for l in self.ask("list-clients", "-F", "#{client_activity} #{client_tty} #{client_name}").split("\n")]
        return max(((int(at), name) for at, tty, name in (r for r in rows if len(r) == 3) if tty), default=(0, ""))[1]
```

- [ ] **Step 3: The help.** Make it by program, from what the old one prints: `bash /tmp/ao-step4/auto-team.sh help >autoteam/help.txt`. `usage()` in `cli.py` prints it; an unknown command, or none, prints it too and ends with 1.
- [ ] **Step 4: `auto-team.sh` is now this, whole:**

```bash
#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7: 'auto-team.sh help' lists the commands (autoteam/help.txt). The program is the
# Python package autoteam/ beside this file; this only starts it. It takes this shell's place, so that the caller's processes
# look the same as without it: the program looks for the agent that calls it above itself. It gets the caller's environment in
# an open file, as starting python3 can change it (autoteam/cli.py). File names are UTF-8 to it in every locale (-X utf8), as
# they are to git.
exec {env}< <(env -0)
AUTO_TEAM_ENV=$env exec python3 -X utf8 "$(dirname "$(realpath "$0")")/autoteam" "$@"
```

Every command now gets the caller's environment in the open file, also those that agents call. It costs about a millisecond and one rule less.

- [ ] **Step 5: `team-state.py` has no command line any more:** `main` and the import of `argparse` go, and its description says what the module offers. `tests/test_team.py:626` looks for the updater as `__names <repo> `, and the test it is in tells the updater to end instead of killing it, and then looks that its tmux client is gone too:

```diff
--- a/tests/test_team.py
+++ b/tests/test_team.py
@@ -625,6 +625,7 @@ class View(unittest.TestCase):
             # The updater does that. Opening a view that has lost its updater starts one.
-            updater = lambda: subprocess.run(["pgrep", "-f", f"team-state.py watch --repo {e.repo} "], capture_output=True, text=True).stdout.split()
+            updater = lambda: subprocess.run(["pgrep", "-f", f"__names {e.repo} "], capture_output=True, text=True).stdout.split()
             for p in updater():
-                os.kill(int(p), signal.SIGKILL)
+                os.kill(int(p), signal.SIGTERM)
             e.until(lambda: not updater(), 5, "the updater's end")
+            self.assertNotIn("control-mode", e.tmux(VIEW, "list-clients", "-F", "#{client_flags}").stdout)  # nor is its client left
             e.tmux(VIEW, "kill-window", "-t", "view:=overview")
```
- [ ] **Step 6: Run.** `tests.test_team tests.test_ui tests.test_status tests.test_agents tests.test_claims tests.test_runner`, with `OLD_TEAM`, and the whole comparison. Expected: OK, and 0 differ.
- [ ] **Step 7: Look at it.** On dev-box, with a made-up team of the tests' environment and a real terminal (`ssh -t`): overview, grid, `+` and `-`, a click on a tile, an agent's window, its logs, `?`, detach. Nothing may flicker or shift that did not before.
- [ ] **Step 8: Commit** `feat(team): the view runs from Python, and auto-team.sh only starts it`

---

### Task 3: What status gets wrong, and a resume that is told to end

**Files:**
- Modify: `team-state.py`, `autoteam/status.py`, `autoteam/life.py`
- Test: `tests/test_status.py`

**Interfaces:**
- Consumes: `only_one`, `is_start`, `runner` (life), `cleaning_up` (system)
- Produces: `has_session(server, session)`, `lock_held(path)`, `Team.up(run)`, `Team.start_failed()` in `team-state.py`

- [ ] **Step 1: Add the other four tests to `tests/test_status.py`** (task 1 has the text). Run it. Expected: all four FAIL: a terminal server without a session, a start that was killed, the autopilot's own failure, `stop` during a `resume`.
- [ ] **Step 2: `team-state.py`:**

```diff
--- a/team-state.py
+++ b/team-state.py
@@ -1,10 +1,6 @@
-#!/usr/bin/env python3
-"""The state of a team, from its files (used by auto-team.sh status, view, logs and report).
+"""The state of a team, from its files (for auto-team.sh status, view, logs and report).

-  team-state.py show   <ctx...>                        the snapshot as JSON
-  team-state.py watch  <ctx...> --view <server> --out <state.json>   keep it current while the view exists
-  team-state.py lines  <ctx...>                        "index\\x1fname\\x1fkind\\x1fstate\\x1fmodel\\x1flabel" per agent
-  team-state.py logs   <ctx...> --agent <id> [--follow]
-  team-state.py report <ctx...> [--hours N]            time per stage, calls, retries and tokens per model
-  <ctx> is --repo R --roster F --runs D --home D [--batch-cap M] [--autopilot 0|1]
+  Team(...).snapshot()     where the team, its agents and its items stand, as a dictionary
+  watch(team, view, out)   write that to a file, and keep the view current, while the view exists
+  logs(team, agent, follow), report(team, hours)

@@ -14,3 +10,2 @@ from a session is cleaned to printable text, and # is replaced where tmux would
 """
-import argparse
 import collections
@@ -29,3 +24,2 @@ import time

-sys.dont_write_bytecode = True
 sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
@@ -39,2 +33,3 @@ COLOUR = {"advise": "colour163", "build": "colour25", "review": "colour91", "gat
           "off": "colour88", "blocked": "colour160", "failed": "colour160", "retrying": "colour136", "done": "colour22"}
+TROUBLE = re.compile("the autopilot failed: |holds the autopilot up")  # what autoteam/pilot.py logs when it cannot do its work
 FIX = {"auth": "fix the key, then retry", "billing": "top up or switch provider, then retry",
@@ -67,3 +62,3 @@ def safe(name):  # auto-team.sh's safe()
 def alive(server):
-    """Is a tmux server listening? One connect, no process. A run's server ends with its session."""
+    """Is a tmux server listening? One connect, no process."""
     path = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server)
@@ -78,2 +73,21 @@ def alive(server):

+ASK_AGAIN = 30  # seconds for which a server that had its session is taken to have it still
+
+
+def has_session(server, session):
+    """Whether a tmux server has that session: one can outlive its last session, for days, and the view's mirrors start one
+    for a moment when they look for an agent that is down."""
+    return alive(server) and not tmux(server, "has-session", "-t", session).returncode
+
+
+def lock_held(path):
+    """Does somebody hold the flock on a file or directory? Read from /proc/locks, so looking can't get in the way."""
+    try:
+        ino = os.stat(path).st_ino
+        with open("/proc/locks") as f:
+            return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
+    except OSError:
+        return False
+
+
 class Session:
@@ -210,13 +224,14 @@ class Session:
 class Team:
-    def __init__(self, a):
-        self.repo, self.runs, self.name = a.repo, a.runs, os.path.basename(a.repo)
-        self.home, self.cap, self.autopilot = a.home, a.batch_cap, a.autopilot
-        self.roster = route.load(a.roster)[0]
-        self.roster_path, self.roster_sig, self.render, self.paths = a.roster, None, False, {}
-        self.dir = os.path.join(git(a.repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "auto-team")
+    def __init__(self, repo, roster, runs, home, batch_cap=60, autopilot=True):
+        self.repo, self.runs, self.name = repo, runs, os.path.basename(repo)
+        self.home, self.cap, self.autopilot = home, batch_cap, autopilot
+        self.roster = route.load(roster)[0]
+        self.roster_path, self.roster_sig, self.render, self.paths = roster, None, False, {}
+        self.dir = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "auto-team")
         self.agents = []
         for ag in self.roster["agents"]:
-            d = a.repo if ag["id"] == "tester" else f"{a.repo}-{ag['id']}"
+            d = repo if ag["id"] == "tester" else f"{repo}-{ag['id']}"
             self.agents.append({**ag, "dir": d, "run": "omp-" + safe(os.path.basename(d)), "session": Session(d)})
         self.slow_at, self.slow, self.slow_sig = 0, (None, None, None, None), None
+        self.seen_up = {}  # run: when it was last found to have its session

@@ -291,9 +306,25 @@ class Team:
     def landing(self):
-        """Does someone hold the landing lock? Read from /proc/locks, so looking can't get in the way."""
-        try:
-            ino = os.stat(os.path.join(self.dir, ".land.lock")).st_ino
-            with open("/proc/locks") as f:
-                return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
-        except OSError:
+        """Does someone hold the landing lock?"""
+        return lock_held(os.path.join(self.dir, ".land.lock"))
+
+    def start_failed(self):
+        """What a start that ended early left: its command, then why. One that was killed could not say why: the command
+        stands there alone, as while a start is under way, but nobody has the lock."""
+        record = self.home, self.name, "start-failed"
+        lines = route.read(*record).splitlines()
+        if len(lines) == 1 and not lock_held(os.path.join(self.home, self.name)) and route.read(*record).splitlines() == lines:  # it hasn't got through meanwhile
+            lines.append("it was killed before every agent was running")
+        return lines
+
+    def up(self, run):
+        """Is an agent's terminal up? The view asks for every agent every 3 seconds, and only a new answer costs a process."""
+        if not alive("auto-" + run):
+            self.seen_up.pop(run, None)
             return False
+        if time.time() - self.seen_up.get(run, 0) > ASK_AGAIN:
+            if not has_session("auto-" + run, run):
+                self.seen_up.pop(run, None)
+                return False
+            self.seen_up[run] = time.time()
+        return True

@@ -313,3 +344,3 @@ class Team:
         s.update()
-        up = alive("auto-" + ag["run"])
+        up = self.up(ag["run"])
         used, tier, why, wanted = (route.read(run + ".route").split("\t") + [""] * 4)[:4]
@@ -414,3 +445,5 @@ class Team:
             pilot = route.read(self.home, self.name, "pilot.log").splitlines()[-1:]
-            if pilot and "failed" in pilot[0] and not arch:  # a handoff's outcome is in its state, below
+            # In an architect's part a handoff's outcome is in its state, below: there only the autopilot's own failure counts.
+            # With the autopilot off nobody will write a better line after an old one.
+            if pilot and (TROUBLE.search(pilot[0]) if arch else self.autopilot and ("failed" in pilot[0] or TROUBLE.search(pilot[0]))):
                 alert = {"agent": "autopilot", "name": "autopilot", "text": omp.clean(pilot[0]), "at": None, "action": f"see {self.home}/{self.name}/pilot.log"}
@@ -447,3 +480,3 @@ class Team:
         # last line that names an error on.
-        failed = route.read(self.home, self.name, "start-failed").splitlines()
+        failed = self.start_failed()
         if len(failed) > 1:
@@ -1028,38 +1061 @@ def report(team, hours):
     print("\nsessions: " + (", ".join(f"{n} {k}" for k, n in events.most_common()) or "no runner events recorded yet"))
-
-
-def main():
-    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
-    p.add_argument("cmd", choices=["show", "watch", "lines", "logs", "report"])
-    for a in ("--repo", "--roster", "--runs", "--home"):
-        p.add_argument(a, required=True)
-    p.add_argument("--batch-cap", type=int, default=60)
-    p.add_argument("--autopilot", type=int, default=1)
-    p.add_argument("--view")
-    p.add_argument("--out")
-    p.add_argument("--agent")
-    p.add_argument("--follow", action="store_true")
-    p.add_argument("--hours", type=float, default=24)
-    a = p.parse_args()
-    team = Team(a)
-    if a.cmd == "show":
-        print(json.dumps(team.snapshot(), indent=1))
-    elif a.cmd == "lines":
-        snap = team.snapshot()
-        if snap["alert"]:  # the team's problem line first, as agent "!"
-            print("!\x1f" + omp.clean("{name}: {text} — {action}".format(**snap["alert"]), 1000))
-        for x in snap["agents"]:
-            print("\x1f".join([str(x["index"]), x["name"], x["kind"], x["state"], omp.clean(x["model"]) or "-", label(x)]))
-    elif a.cmd == "watch":
-        watch(team, a.view, a.out)
-    elif a.cmd == "logs":
-        logs(team, a.agent, a.follow)
-    else:
-        report(team, a.hours)
-
-
-if __name__ == "__main__":
-    try:
-        main()
-    except (KeyboardInterrupt, BrokenPipeError):
-        pass
```

(The parts on `Team.__init__`, the description and `main` are of tasks 1 and 2.) `status.py` shows the autopilot's log only while somebody writes it: the `if planned(s) or architect:` in task 1's text belongs here.

- [ ] **Step 3: `resume` takes the lock of a start:**

```diff
--- a/autoteam/life.py
+++ b/autoteam/life.py
@@ -184,3 +184,3 @@ def only_one(home):
 def is_start(pid, name):
-    """Whether a process is a start or an architect of the team of that name. One that was killed leaves the file with its
+    """Whether a process is a start, a resume or an architect of the team of that name. One that was killed leaves the file with its
     number, which may be another process's by now."""
@@ -190,3 +190,3 @@ def is_start(pid, name):
     for program, command, repo in zip(args, args[1:], args[2:]):
-        if os.path.basename(program) == "autoteam" and command in ("start", "architect"):
+        if os.path.basename(program) == "autoteam" and command in ("start", "resume", "architect"):
             # A relative path is one from where the command was typed. After its checks a start stands in the repository, and from
@@ -219,3 +219,3 @@ def no_start(top, home):
                     else:
-                        print(f"Another command (start, architect or stop) has been working on this team for {most} s. If it is a start, it may go on launching "
+                        print(f"Another command (start, resume, architect or stop) has been working on this team for {most} s. If it is a start, it may go on launching "
                               f"agents: '{SELF} status {top}' shows those that are up. Stopping the agents all the same.")
@@ -479,2 +479,7 @@ def resume(repo):
         return
+    with only_one(home), cleaning_up(lambda: None):  # told to end, it still finishes with the agent it is at (runner)
+        resume_locked(team, name, home, architect)
+
+
+def resume_locked(team, name, home, architect):
     autopilot = (team.settings.get("AUTOPLAN") or "1") == "1"
```

- [ ] **Step 4: Five existing tests pin what this task changes.** Adapt them like this, and no others:

```diff
--- a/tests/test_doctor.py
+++ b/tests/test_doctor.py
@@ -1049,2 +1049,3 @@ class RejectedPush(Case):
                 f.write("[2026-01-01T03:00:00+00:00] planning failed (see above); retrying in about 20 minutes\n")
+            e.sh("sed", "-i", "s/^AUTOPLAN=.*/AUTOPLAN=1/", e.home + "/.omp/auto-team/app.team")  # with it off nobody plans any more
             a = self.alert(e)
--- a/tests/test_handoff.py
+++ b/tests/test_handoff.py
@@ -256,3 +256,7 @@ class PlannedCycle(Case):
                 f.write(command + "\n")
-            self.assertNotIn("problem: ", self.status(e))
+            with subprocess.Popen(["flock", "-F", os.path.dirname(failed), "sleep", "300"]) as under_way:  # as the start has it
+                try:
+                    e.until(lambda: "problem: " not in self.status(e), 10, "status to see that a start is under way")
+                finally:
+                    under_way.kill()
             self.assertIn("Nothing to resume", e.team("resume", e.repo).stdout)
--- a/tests/test_life.py
+++ b/tests/test_life.py
@@ -464,3 +464,3 @@ class Life(TeamCase, unittest.TestCase):
     def test_what_tells_a_start_or_a_resume_to_end_waits_until_the_autopilot_runs(self):
-        for command, ends in (("start", 143), ("resume", -signal.SIGTERM)):  # 143 for both in a shell
+        for command in "start", "resume":
             with self.subTest(command):
@@ -474,3 +474,3 @@ class Life(TeamCase, unittest.TestCase):
                 go()
-                self.assertEqual(p.wait(60), ends)
+                self.assertEqual(p.wait(60), 143)
                 self.assertTrue(os.path.exists(f"{e.home}/.fake-systemd/auto-team-pilot@app.service"))
@@ -548,3 +548,3 @@ class Life(TeamCase, unittest.TestCase):
         go()
-        self.assertEqual(p.wait(60), -signal.SIGTERM)  # 143 in a shell
+        self.assertEqual(p.wait(60), 143)
         self.assertEqual(p.stdout.read(), b"Resumed 'omp-app'\n")
--- a/tests/test_pilot.py
+++ b/tests/test_pilot.py
@@ -751,3 +751,3 @@ class Pilot(test_handoff.Case):
                         f.write(left)
-                    self.assertNotIn("problem: ", self.status(e))
+                    self.assertEqual("problem: autopilot: the team did not start: " in self.status(e), bool(left))
                     p = self.pilot(e)
```

  A killed start shows at once and no longer only when an autopilot has looked, so a test that means a start under way holds its lock. An old line of the autopilot counts only while the autopilot is on. A `resume` that is told to end ends with 143, as `start` does, instead of by the signal; a shell shows 143 for both.
- [ ] **Step 5: Run.** `tests.test_status tests.test_life tests.test_pilot tests.test_team tests.test_handoff tests.test_doctor`. Expected: OK.
- [ ] **Step 6: Clean up what nobody calls any more:** `team-route.py`'s `main` (`grep -rn "team-route" --include='*.sh' --include='*.py' .` shows no caller of its command line), and whatever else only the bash used.
- [ ] **Step 7: Documentation,** in plain words: `docs/development.md` (the table of files: `auto-team.sh`, `autoteam/`, `status.py`, `view.py`, `help.txt`; `team-state.py` is a module; the help is changed in `help.txt`), `README.md` where it says the scripts are bash, the spec's status and table of modules, `docs/autopilot.md` for a killed start.
- [ ] **Step 8: Prove the whole step:** the whole suite with `OLD_TEAM=/tmp/ao-step4/auto-team.sh`; the whole comparison; `tests.test_status tests.test_team tests.test_ui tests.test_life` on Python 3.10 and 3.14; `tests/bench.py team` and `T claims` for old and new, both with their Python compiled (`python3 -m compileall`): without that the comparison is not fair. Expected: OK, 0 differ, and no more than a tenth slower.
- [ ] **Step 9: Commit** `fix(team): status tells a running agent from an empty terminal, and stop ends a resume`

`tests/compare.py` was to leave in this step. It stays until step 6 is done: what Windows needs may change nothing on Linux, and this is what shows it.

---

## Putting it on the live copy

The cycle that steps 2 and 3 had to run first is done: `openports`, eight items, on 30 December, with `start` on the running team, `add`, `cancel`, `retry`, `stop`, `resume` and `land-commit` in between. So step 4 can go live whenever the operator says so. It comes first, by its own plan, which also has the test with a throwaway team. Steps 4 and 5 can go live together if the operator says so; then the checks of both plans apply.

Only with the operator's word, while no team lands or plans and no `start` or `resume` is under way. A `resume` of step 4 holds no lock, so free locks don't show it: look for its process too (`pgrep -af '[a]utoteam resume'`), and look right before step 2.

1. `git status --porcelain -uno` in the live copy says nothing. Note the commit it is at: that is the way back. The files that change are those of `git diff --stat <that commit> <the new one> -- . ':!docs' ':!tests'`.
2. `autoteam/` first, swapped in one step together with `team-state.py`, `team-rate.py`, `team-route.py` and `team-grid.py`. Keep the old files. `agent-budget.sh` has changed in a comment only: rename it into place too, never write it in place, because the runners read it.
3. Then, at once, `auto-team.sh`, renamed into place and never written in place: a bash that is reading it (an autopilot from before step 4, an open view's updater) reads on in the old file.
4. Restart the autopilots that run, never while one plans.
5. A view that is open goes on: its keys call `auto-team.sh __ui`, which is the new one from now on, but its updater runs the old code. Closing the view and opening it again doesn't change that: "Close view", `q` and Ctrl-a d only detach, and `view` then finds the updater alive and starts none. So once for each open view: `tmux -L auto-team-view-<name> kill-server`, then `auto-team.sh view <repo>`. That ends only the view, not the agents. Then check that each open view has its updater: `pgrep -af '__names <repo> auto-team-view-<name>'` shows one.
6. `list`, `status` and `rate` for every team, against what they said before. `rate` now shows numbers for the teams in `/work`.
7. Look for `the model router failed` in the runs' logs (`~/.omp/auto-omp/*.log`), with a time after the swap.

Between 2 and 3 nothing fails visibly. The old `auto-team.sh` runs `team-state.py`, `team-rate.py` and `team-grid.py` as programs, and the new ones do nothing when they are run and end with status 0: `status` shows no agents, `logs`, `report` and `rate` print nothing, and a `view` opened then has no updater until `view` is typed again. Keep that moment short, and don't trust what these commands say in it.

A command that is importing its modules at the moment of the swap can end in an `ImportError`. An agent runs its command again. A `__route` that fails so starts that session on omp's default model, which is what step 7 looks for.

Going back, under the same conditions: `auto-team.sh` first, then `autoteam/`, `team-state.py`, `team-rate.py`, `team-route.py` and `team-grid.py` together, and `agent-budget.sh`, then the autopilots. The four `team-*.py` get their executable bits back as they were (`git ls-tree <the old commit>`: 755 for the first three, 644 for `team-grid.py`). End each open view and open it again, as in step 5.
