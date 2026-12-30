# Teams in Python, Step 4: The Autopilot

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** What works without an operator runs from the Python package `autoteam/`: the autopilot, the architect and its handoff, the planner, and the git hook that holds the integrator to the batch cap.

**Architecture:** As before, `auto-team.sh` hands the names on, and `auto-plan.sh` becomes a few lines that do the same. The planner goes to `planner.py`, the batch cap to `batch.py`, the `architect` command to `architect.py`, the autopilot to `pilot.py`. The autopilot still runs `start`, `doctor`, the planner and `auto-omp.sh` as programs of their own: each has its own way to end and its own directory, and an update counts for them at once.

**Tech Stack:** Python 3.10+ standard library, git, coreutils' `timeout`, tmux, systemd; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 4 of its table)

## Global Constraints

- Python standard library only, 3.10 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats. One is new: `~/.omp/auto-team/<repo>/starting`, there only while a start is under way (task 4).
- Nothing changes for whoever uses it: the same commands, files, messages and log lines. The bash code is the specification. The only differences allowed are those in `MEANT` and `OUTSIDE` in `tests/compare.py` and in the table below. Another one needs a ruling, never a changed scenario.
- **What the architect and the planner are told stays the same to the byte.** The wording holds what was learnt from real runs.
- **The autopilot runs unattended for days.** Whatever it cannot do it logs, and it goes on or ends with an error, so that systemd starts it again. It never waits for ever, never plans over a team that runs, and never stops a team that somebody has just started.
- Only `autoteam/system/` knows which system it is on: no `/proc`, `fcntl`, `os.getuid`, tmux, `signal`, `nice`, `timeout`, `pkill` or systemd elsewhere. (`cli.py` keeps its two `signal.signal` lines.)
- Everything is imported when the program starts, nothing later: the package may be replaced under a running autopilot.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`).
- A command's old bash code goes in the task that moves it. No shims, no second copy, except functions that bash commands not yet moved still call.
- Line numbers below are those of `auto-team.sh` and `auto-plan.sh` at `a4af9d8`. `git show a4af9d8:auto-team.sh` has them after lines have moved.
- Comments say why, in plain words, in the style of the files around them. The long comments of `__pilot` and `architect_goal` hold what was learnt from real failures: they move with the code.

**Tests run on dev-box only, over ssh, never inside an omp session** (`docs/development.md` says why), with `/home/pure/.local/share/mise/installs/python/3.12/bin` first on `PATH`. The old checkout for the comparison: `git worktree add --detach /tmp/ao-step3 a4af9d8`. Never use `/work/src/Auto-OMP`: a live team may run from it.

**No test may take `tests/fakes` off its `PATH`.** While this plan was written a scenario did, got the real `systemctl` of dev-box and enabled two units there. Since then the test environment also keeps the real user manager out of reach (`tests/harness.py`, with this plan).

## Differences that are meant

| What | bash | Python |
| --- | --- | --- |
| `stop` while a `start` of the team is under way | stops what is up; the `start` goes on and leaves the rest of the team running | ends the `start` first (it finishes with the agent it is at), then stops everybody. An `architect` that is starting too. If it is still there after 30 seconds, `stop` names the process and stops the agents all the same |
| `stop` during the first `start` of a repository, before that has recorded a team | `no team recorded`; the `start` goes on | ends the `start`, then says the same |
| `start` or `architect` while `stop` is at work | both go on | the `start` is refused, as a second `start` is |
| `architect` while a `start` is under way, and the other way round | both go on, and stop each other's agents | the second one is refused, as a second `start` is |
| The handover to the next cycle, with agents that the roster no longer names | they run on beside the next cycle's team | stopped with the others |
| The autopilot's own start is refused because the operator's gets through at that moment | `status` names a failed start beside a running team, until the next start | nothing is left behind, and the log says so |
| The operator starts the team while the autopilot reads a repaired backlog | the autopilot stops that team and starts its own | leaves it alone |
| The autopilot at `AUTO_TEAM_MAX_CYCLES` | ends; systemd starts it again every three minutes, to log the same line again (eight times in one of the operator's logs) | says it once and stays |
| `auto-plan.sh` told to end while the planner runs | ends, and leaves the planner running for up to an hour | ends the planner first |
| `git commit` on `team/batch` without a recorded team | refused with `unbound variable` | the cap is 60 minutes, as it is in every other command |
| `architect <repo> @<file>` with a file that cannot be read | `cp`'s own error, then ours | ours |
| A roster with Windows line ends | the carriage return is part of the gate in the planner's prompt | it is not |
| A roster that gives the integrator lanes of its own | the planner names them as areas | it doesn't: an integrator takes any area |
| The failed tests that an ended integrator session hands to the next one | not found if omp's directory is elsewhere (`PI_CODING_AGENT_DIR`) | found |
| Blanks at the end of the `@fast-gate` line, or a last such line with nothing on it, in the planner's prompt | the blanks are in the prompt; no gate is named | no blanks; the line before counts, as in every other command |
| Agents without a lanes field, in the planner's warning on how few items can be claimed at the start | not counted | counted: they can claim any item |
| `docs/goals/cycle-08`, `cycle-011` | octal numbers: 011 is 9, and 08 an error, after which the planner took the number once more | decimal numbers |
| A directory like `docs/goals/cycle-my-cycle-20` | counts as cycle 20 | is no cycle, as everywhere else |
| `auto-plan.sh` without its arguments | the usage names the script as it was typed | with its full path, as all moved commands do |
| `architect` with `AUTO_OMP_AGENTS=many` | `unbound variable` | says what it takes |
| `architect` from outside the repository with a relative `AUTO_OMP_BIN`, `AUTO_TEAM_HOME` or `PATH` entry | the run or its autopilot started and could not work | refused, or that `PATH` entry is passed over |
| A `start` or `architect` typed while the autopilot stops a finished team or acts on the architect's work | the autopilot stops it, or plans over it | refused for some seconds; typed again it goes through |
| A `start` by hand that is still at its checks when the autopilot finds the team finished, or finishes planning | stopped, or planned over | the autopilot waits for it and leaves its team alone |
| The autopilot's own start is refused because of a command by hand that then comes to nothing itself | the team stays down until the operator starts it | the autopilot starts the team again |
| Planning fails and somebody has started the team meanwhile | `planning failed ... retrying`, which `status` shows as a problem | the log says that the team is left alone |
| The autopilot is switched on by a `start` by hand while the architect's work is checked | the autopilot took itself out; that team had none | it stays |
| A `start` or `architect` by hand that hangs | the autopilot stops or plans over it, or waits without a word | the autopilot waits, says so after 5 minutes (`AUTO_TEAM_PILOT_HELD`, new) and when it is over; `status` shows it |
| A `start` that was killed before every agent was running (a reboot, a power cut) | the autopilot waits for ever, and `status` shows nothing | while an autopilot runs, its next pass records that, and `status` shows the problem and the command; the autopilot still waits for a start. Without one (`AUTO_TEAM_AUTOPLAN=0`, or the first `start` of a repository, which switches it on last) `status` shows nothing, as before |
| `architect` ended (Ctrl-C, a closed terminal, TERM) while its agent starts, or before the autopilot runs | the agent works on, nobody checks its work, and `architect` again is refused | the agent and the autopilot are stopped, `status` says `not started`, and `architect` again works |
| `architect` when systemd refuses the autopilot | the same: the agent works on, and only systemd's error is said | the agent is stopped, and the command says so; its status is systemd's as before |
| Whatever ends a pass of the autopilot with an error | only in the service's journal, every few minutes | also one line in `pilot.log`, `the autopilot failed: ...`, which `status` shows, and one when a pass gets through again |
| `AUTO_TEAM_MAX_CYCLES` that is no whole number | recorded; the autopilot ends with an error at every pass that finds the team finished | `start` and `architect` refuse it before they change anything. With one that is recorded already the autopilot says so once in its log, plans nothing and stays |
| The autopilot leaves alone what somebody has started | mostly without a word | a log line says so |
| `still-active agents` at the last cycle | said again and again | said once |
| Something of the old cycle's board that cannot be moved to the archive | passed over without a word | logged; the handover goes on too |
| A recorded roster that was edited by hand into one that `start` refuses | the planner reads it in its own way | as the other commands: its prompt may have another number of agents or another area |

The ones about `git commit` and `cp` are in `MEANT`. Most of those on `stop`, `start`, `architect` and the autopilot have a test in `tests/test_pilot.py`, as has `auto-plan.sh` told to end. The rows on rosters and on omp's sessions follow from how every moved command reads them. The rows from the blanks after `@fast-gate` on were added while the step was built.

## Review Focus

1. **A start by hand at any moment:** while the autopilot looks at the finished team, plans, reads a repaired backlog, or runs its own `start`. The operator's team stays as it is, nobody plans over it, and no false alarm stays. Tasks 3 and 4.
2. **The repository moves, or the package is replaced, under a running autopilot.** The first is read anew at every pass (`here()` remembers where it is: its cache is cleared), the second changes nothing until it is restarted. Task 3.
3. **A planner that fails, hangs, writes nothing, or a backlog the team cannot read:** each ends in a log line that says what to do, and no agent stays behind. Tasks 1 and 3.
4. **An old hook and an old unit:** hooks and units written by steps 1 to 3 call `auto-team.sh __batch-guard` and `__pilot`, and work on unchanged. Tasks 2 and 3.
5. **`auto-claude.sh` calls `auto-plan.sh`** and reads its last line and its status 3. Task 1.

## Files

| File | Job |
| --- | --- |
| `autoteam/planner.py` | new: the planner. Not in the spec's table: `auto-claude.sh` uses it without a team |
| `autoteam/batch.py` | new: the batch cap, for git's hook and the autopilot. Not in the spec's table either |
| `autoteam/architect.py` | new: the `architect` command and its run |
| `autoteam/pilot.py` | new: the autopilot |
| `autoteam/goals.py` | also: what the architect is told |
| `autoteam/doctor.py` | `team-backlog.py` is asked in one place, for the doctor, the planner and the autopilot |
| `autoteam/life.py` | the lock of a start for `architect` and `stop` too; the settings a run starts with |
| `autoteam/gitrepo.py`, `autoteam/system/linux.py` | the newest cycle; processes and their command lines, restarting the autopilot |
| `auto-plan.sh` | keeps its description and hands on |
| `auto-team.sh` | hands the names on; from 1,309 to about 640 lines |
| `tests/compare.py` | has the 14 new scenarios already, tried with `a4af9d8` against itself: 518 steps, 0 differ |
| `tests/test_pilot.py` | new: the Review Focus, and the differences above |

**What was tried before this was written down.** All of the code below ran as a prototype:

| Check | Result |
| --- | --- |
| The new scenarios, bash against Python | 61 steps, 0 differ but the four meant |
| The whole comparison | 518 steps, 0 differ |
| The whole suite | 543 tests, 1 skipped as before, 1 failure: one in `tests/test_life.py` expects another file name in an error. Task 4 has the change, with which that test passes |
| Python 3.10 and 3.14 | 49 tests of the autopilot, the architect and the planner, OK on both |
| Goals and prompts of 600 made-up teams | 1,200 goals of architects and 579 prompts of planners, not one byte different |
| `tests/test_pilot.py` | 8 tests, all pass with Python. Seven fail with bash, each on one of the differences; the eighth (a repository that moves) holds for both |

**What it costs,** measured with the prototype:

| | bash | Python |
| --- | --- | --- |
| The autopilot's memory | 2 MB | 11 MB |
| Its CPU time for a pass (one every 2 minutes) | 48 ms | 30 ms |
| `git commit` in a team's repository, with the hook | 12 ms | 72 ms |
| `tests/bench.py team` | 200.1 s | 200.9 s |

It is a prototype all the same: where it disagrees with bash and the table doesn't say so, bash is right.

---

### Task 1: The planner

**Files:**
- Create: `autoteam/planner.py`, `tests/test_pilot.py`
- Modify: `auto-plan.sh` (everything after its description), `autoteam/doctor.py`, `autoteam/cli.py`

**Interfaces:**
- Consumes: `run_apart`, `within`, `cleaning_up` (system), `Roster`, `route`, `repo_root` (roster), `git` (gitrepo)
- Produces:

```python
# doctor.py
def backlog_tool(verb, file, name, size, strict, roster) -> tuple   # (whether it passes, team-backlog.py's lines)
def committed(ref)                                                  # context manager: a file from git, open
def lint_main(roster) -> tuple                                      # the same for main's newest backlog, as a plain doctor holds it
# planner.py
PLAN: str       # auto-plan.sh's path
FORMAT = 3      # the status for a plan still out of the team's format
```

- [ ] **Step 1: Write the failing test.** `tests/test_pilot.py` begins with this; the other tests of its class come with tasks 2 to 4.

```python
"""The autopilot, the architect and 'stop' when several of them act at once, and when they are told to end."""
import os
import shlex
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402  (not its classes by name: their tests would run here too)
from test_handoff import GOOD, PLAN, ROSTER, Env  # noqa: E402

AGENTS = "", "-coder1", "-coder2", "-keeper"


class Pilot(test_handoff.Case):
    def home(self, e, *name):
        return os.path.join(e.home, ".omp/auto-team/app", *name)

    def up(self, e):
        return [a for a in (*AGENTS, "-new") if not e.tmux("auto-omp-app" + a, "has-session", check=False).returncode]

    def wrap(self, e, name, text):
        """Put a program of that name before the real one, which it then becomes. Returns the PATH that has it."""
        os.makedirs(e.tmp + "/bin", exist_ok=True)
        os.chmod(e.write("bin/" + name, f'#!/bin/bash\nPATH={shlex.quote(e.env["PATH"])}\n{text}\nexec {name} "$@"\n'), 0o755)
        return f"{e.tmp}/bin:{e.env['PATH']}"

    def hold(self, e, name, when):
        """The same: when it is called with arguments like <when> it makes the file "at" and waits for the file "go"."""
        return self.wrap(e, name, f'case "$*" in {when}) : >{e.tmp}/at; until [[ -e {e.tmp}/go || ! -d {e.tmp} ]]; do sleep 0.05; done ;; esac')

    def held(self, e):
        e.until(lambda: os.path.exists(e.tmp + "/at"), 90, "the program to get there")

    def go(self, e):
        open(e.tmp + "/go", "w").close()

    def begin(self, e, *args, **env):
        p = subprocess.Popen([e.scripts + "/auto-team.sh", *args], env={**e.env, **env}, cwd=e.repo, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def a_team(self, e, items=("c1-001 (core, S, P0): Only — it does what the only item says",)):
        e.git_repo(items)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def finish(self, e):
        """What the pilot reads of a team that has completed its goal, of agents that do nothing (FAKE_OMP_IDLE)."""
        for a in AGENTS:
            d = f"{e.home}/.omp/agent/sessions/-app{a}"
            os.makedirs(d, exist_ok=True)
            with open(d + "/s.jsonl", "w") as f:
                f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"complete"}}}\n')
        with open(self.home(e, "started"), "w") as f:
            f.write("0")
        with open(e.home + "/next-backlog", "w") as f:
            f.write(GOOD)

    ON = dict(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.3", FAKE_OMP_IDLE="1", FAKE_OMP_PLAN=PLAN)

    def test_a_planner_told_to_end_leaves_no_agent(self):
        with Env(FAKE_OMP_PLAN='echo $$ >"$HOME/planner"; exec sleep 300') as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            p = subprocess.Popen([e.scripts + "/auto-plan.sh", e.repo, "omp"], env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
            p.terminate()
            self.assertIn(p.wait(30), (143, -signal.SIGTERM))
            e.until(lambda: not os.path.exists("/proc/" + e.read(e.home, "planner").strip()), 15, "the planner to end")


if __name__ == "__main__":
    unittest.main()
```

Run: `python3 -B -m unittest tests.test_pilot`. Expected: FAIL, `timed out after 15s waiting for the planner to end`.

- [ ] **Step 2: Ask `team-backlog.py` in one place.** In `doctor.py`, `check_backlog` uses what the others need too:

```diff
--- a/autoteam/doctor.py
+++ b/autoteam/doctor.py
@@ -2,2 +2,3 @@
 isn't ok, how to fix it."""
+import contextlib
 import os
@@ -161,2 +162,29 @@ def goal_size(ref):
 
+def backlog_tool(verb, file, name, size, strict, roster):
+    """Have team-backlog.py look at an open backlog: (whether it passes, its lines). In a process of its own: if that stops
+    on the file, it is a finding and not the end of this program."""
+    r = subprocess.run(["python3", "-B", f"{SCRIPTS}/team-backlog.py", verb, name, str(size), str(int(strict)),
+                        *(f"{a.name}:{a.kind}:{a.lanes}" for a in roster.agents)], stdin=file, stdout=subprocess.PIPE)
+    return not r.returncode, r.stdout.decode("utf-8", "surrogateescape").split("\n")[:-1]
+
+
+@contextlib.contextmanager
+def committed(ref):
+    """A file from git, open. Not through a pipe: a program that ends before it has read it all would end this one."""
+    with tempfile.TemporaryFile() as f:
+        f.write(git("show", ref, errors=None).stdout.encode("utf-8", "surrogateescape"))
+        f.seek(0)
+        yield f
+
+
+def lint_main(roster):
+    """What a plain doctor fails in main's newest backlog, no more and no less: (whether it passes, the lines)."""
+    ref = backlog_ref()
+    if not ref:
+        return False, ["FAIL backlog: no docs/goals/cycle-N/BACKLOG.md on main; commit the cycle's BACKLOG.md there"]
+    size = goal_size(ref)
+    with committed(ref) as f:
+        return backlog_tool("lint", f, ref.removeprefix("main:"), size if size >= 0 else -2, False, roster)
+
+
 def check_backlog(ref, roster, strict, report):
@@ -173,11 +201,6 @@ def check_backlog(ref, roster, strict, report):
         size = -2
-    # A process of its own: if it stops on the file, that is a FAIL and not the end of the checks. It does not get the text
-    # through a pipe: one that ends before it has read it all would end this program.
-    with tempfile.TemporaryFile() as f:
-        f.write(git("show", ref, errors=None).stdout.encode("utf-8", "surrogateescape"))
-        f.seek(0)
-        r = subprocess.run(["python3", "-B", f"{SCRIPTS}/team-backlog.py", "doctor", name, str(size), str(int(strict)),
-                            *(f"{a.name}:{a.kind}:{a.lanes}" for a in roster.agents)], stdin=f, stdout=subprocess.PIPE)
+    with committed(ref) as f:
+        lines = backlog_tool("doctor", f, name, size, strict, roster)[1]
     stack, seen = 0, set()
-    for line in r.stdout.decode("utf-8", "surrogateescape").split("\n")[:-1]:
+    for line in lines:
         level, _, text = line.partition(" ")
```

- [ ] **Step 3: Write `autoteam/planner.py`.** Its two prompts are those of `auto-plan.sh`: copy them by program, not by hand, and compare as in step 5.

```python
"""The planner: one agent, run once, that writes the next cycle's goal and backlog. auto-plan.sh is its command: it says what
the planner is given, and auto-claude.sh calls it too."""
import os
import re
import subprocess
import sys

from .board import read
from .doctor import backlog_tool
from .gitrepo import Stop, git
from .roster import TEAM_HOME, Roster, repo_root, route
from .system import cleaning_up, run_apart, within
from .texts import SELF

PLAN = os.path.join(os.path.dirname(SELF), "auto-plan.sh")
FORMAT = 3  # the status for a plan that is still not in the team's format after its one repair


def planner(*args):
    """The command: plan the next cycle and print the path of its GOAL.md."""
    # Told to end, it ends the agent first (run_apart).
    with cleaning_up(lambda: None):
        try:
            if len(args) < 2:
                raise Stop(f"usage: {PLAN} <repo> <omp|claude> [previous-goal-file]")
            return plan(*args[:3])
        except (Stop, OSError) as e:
            sys.exit(f"auto-plan: {e}")


def say(text):
    print(f"auto-plan: {text}", file=sys.stderr)


def plan(repo, harness, previous=""):
    top = repo_root(repo)
    if harness not in ("omp", "claude"):
        raise Stop("harness must be omp or claude")
    done = read(previous).rstrip("\n") if os.path.isfile(previous) else "(none recorded)"
    os.chdir(top)
    n = 1 + max((int(m[1]) for d in os.listdir("docs/goals") if os.path.isdir(f"docs/goals/{d}") and (m := re.fullmatch("cycle-([0-9]+)", d))),
                default=0) if os.path.isdir("docs/goals") else 1
    rel, recorded = f"docs/goals/cycle-{n}", f"{TEAM_HOME}/{os.path.basename(top)}/roster"
    goal, backlog = f"{rel}/GOAL.md", f"{rel}/BACKLOG.md"
    roster = Roster(recorded if os.path.isfile(recorded) else os.devnull)
    models = models_for(recorded) if harness == "omp" else []

    def run(prompt):
        return any(run_omp(m, prompt, goal) for m in models) if harness == "omp" else run_claude(prompt)

    def written():
        return os.path.isfile(goal) and os.path.isfile(backlog)

    def commit(message):
        git("add", goal, backlog, check=True)
        git("commit", "-q", "-m", message, "--", goal, backlog, check=True)

    def problems():
        """What the team's tools would misread, by line, and what is only odd: the FAIL and the warn lines."""
        with open(backlog, "rb") as f:
            passes, lines = backlog_tool("lint", f, backlog, os.path.getsize(goal), True, roster)
        fails = [l for l in lines if l.startswith("FAIL")]
        # No FAIL line means that the check itself stopped on the file, which the planner can't be asked to fix.
        if not passes and not fails:
            raise Stop(f"could not check {backlog} (the error is above); it must be UTF-8 text: fix it and commit it before a team starts on this cycle")
        return fails, [l for l in lines if l.startswith("warn")]
    if not run(prompt(n, rel, roster, done)):
        raise Stop(f"planner ({harness}) failed" + (" with every model" if harness == "omp" else ""))
    if not written():
        raise Stop(f"planner did not write {rel}/GOAL.md and BACKLOG.md")
    # Commit the plan ourselves if the planner forgot (only these two paths).
    if git("ls-files", "--error-unmatch", goal, backlog).returncode:
        commit(f"plan: cycle {n} goal and backlog")
    fails, odd = problems()
    if fails:
        say("the backlog is not in the team's format; sending it back to the planner once")
        print("\n".join(fails), file=sys.stderr)
        run(repair(n, rel, "\n".join(fails)))
        if not written():
            raise Stop(f"the planner removed {rel}/GOAL.md or BACKLOG.md while repairing the backlog; get them back from the last commit "
                       f"that has them (git -C {top} log --oneline -- {rel})")
        if git("status", "--porcelain", "--", goal, backlog).stdout:
            commit(f"plan: repair cycle {n} backlog")
        fails, odd = problems()
        if fails:
            say(f"{backlog} is still not in the team's format after one repair. Fix the lines below in it and commit it before a team starts on this cycle:")
            print("\n".join(fails), file=sys.stderr)
    if odd and not fails:
        print("\n".join(odd), file=sys.stderr)
    # Counted after the repair: an item the team could not see at first counts once it is fixed, and a backlog with too few
    # items the team can see is no plan, whatever else is wrong with it.
    items = len(re.findall(r"^- \[ \]", read(backlog), re.M))
    if items < 10:
        raise Stop(f"{backlog} has only {items} open items")
    print(f"{top}/{goal}")
    return FORMAT if fails else 0


def models_for(roster):
    """What to try, one after the other; "" is omp's own default. AUTO_PLAN_OMP_MODEL wins, else the roster's
    "@route planner" line with that tier's "@fallback"."""
    asked, routed, fallback = os.environ.get("AUTO_PLAN_OMP_MODEL", ""), "", ""
    if not asked and os.path.isfile(roster):
        routed, _, _, fallback = route.resolve(route.load(roster)[0], os.devnull, os.devnull, "planner")
    other = os.environ.get("AUTO_PLAN_OMP_FALLBACK") or fallback
    return [asked or routed] + ([other] if other else [])


def run_omp(model, prompt, goal):
    """Whether that model answered and the goal's file is there."""
    name = model or "the omp default model"
    say(f"planning with {name}")
    if not run_apart(within(3600, ["omp", "-p", "--approval-mode", "yolo", *(["--model", model] if model else []), prompt]), stdout=sys.stderr) and os.path.isfile(goal):
        return True
    say(f"{name} failed")
    return False


def run_claude(prompt):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": os.environ.get("AUTO_CLAUDE_PROFILE") or os.path.expanduser("~/.claude-auto")}
    return not run_apart(within(3600, ["claude", "-p", "--permission-mode", "bypassPermissions",
                                       "--model", os.environ.get("AUTO_PLAN_CLAUDE_MODEL") or "sonnet", prompt]), stdout=sys.stderr, env=env)


def prompt(n, rel, roster, prev_text):
    """What the planner is told: the team's lanes and gate, the roadmap and the goal before are part of it."""
    count = len(roster.agents)
    max_items = min(count * 3, 100) if count > 8 else 60
    min_items = max_items * 2 // 3 if count > 8 else 30
    # Area briefs (docs/goals/roles/<area>.md, printed to agents when they claim an item) name areas too.
    briefs = re.findall(r"^docs/goals/roles/(.*)\.md$", git("ls-tree", "--name-only", "main", "docs/goals/roles/").stdout, re.M)
    areas = {l for a in roster.agents for l in a.lanes.split(",")} - {"", "*"} | {b for b in briefs if b != "README"}
    area_rule = f"""
     Use these area names, which are the team's lanes (agents take items in their own lanes first, in the order the roster lists them): {",".join(sorted(areas))}. Add a new area only for work none of them fits.""" if areas else ""
    # What the fast lane already proves, so the planner doesn't send that work to the live lane.
    gate = roster.value("fast-gate")
    gate_rule = f" Every item without [stack] lands after this gate passes, so whatever it covers needs no [stack]: {gate}" if gate else ""
    kept = git("show", "main:docs/goals/ROADMAP.md")
    roadmap = (read("docs/goals/ROADMAP.md") if kept.returncode else kept.stdout).rstrip("\n")
    roadmap_rule = f"""
   The project has a roadmap, docs/goals/ROADMAP.md, printed below. Plan this cycle as the next step along it: pick the unfinished roadmap work that matters most now, and keep the roadmap's standards and limits. If every phase of the roadmap is met, choose freely as above.

Roadmap (docs/goals/ROADMAP.md):
---
{roadmap}
---
""" if roadmap else ""
    return f"""You are the planner for an autonomous coding team that works on this repository 24/7. Its previous goal is finished. Plan the next cycle. You are running unattended: never ask questions, decide.

1. Study the repository: README, docs (ADRs, architecture, capabilities), progress, backlog and blockers files, the git log, the code layout, and the previous goal below. Check what was actually finished and what is still open, blocked or WONTFIX.
2. Choose the most valuable next goal for this project's users: open blockers, real gaps, hardening, reliability, performance, test depth, UX, docs, and WONTFIX items that have become feasible. Don't repeat finished work.{roadmap_rule}
3. Write two files:
   - {rel}/BACKLOG.md: {min_items} to {max_items} concrete items, each small enough for one agent to implement and test in about two hours, ordered by priority and grouped by area, one per line in this format:
     - [ ] c{n}-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
     P0 items are required for the cycle's Definition of Done, P1 are expected, P2 are nice to have. Write "needs: c{n}-NNN, ..." only for items that must be DONE on main first (agents can't claim an item until its needs are DONE); leave it out when there are none, and avoid long chains so many agents can work in parallel.{area_rule}
     Add [stack] only to items whose acceptance can't be checked without real running services: the container stack, a sandbox, host networking, or a measurement on them. It puts an item in a slow batch, so never add it just because the item concerns that area. Unit and contract tests, builds, and browser or accessibility tests that stub the backend's replies are not [stack] when the repository can run them without the stack. If one small part of an item needs live services, split that part into its own [stack] item.{gate_rule}
     Add [tester] to items that only the integrator may do: work that is mainly editing the backlog, progress or blockers files, tagging, releasing or pushing. The other agents skip them; the integrator does them itself.
   - {rel}/GOAL.md, under 3500 characters: the mission (2 to 4 sentences); the loop (pick the highest-priority OPEN item in {rel}/BACKLOG.md, implement it, test it, mark it [x] with DONE(<sha>) or WONTFIX(<reason>), commit); the quality bar and gates, reusing the project's existing gates and conventions; a milestone tag cycle-{n}.N every 10 finished items; and the Definition of Done: every item DONE or WONTFIX with a reason, the full gates green, and a summary of the cycle added to the progress file.
4. Change no code. Commit only those two files, with explicit paths, even if other files are modified: git add {rel}/GOAL.md {rel}/BACKLOG.md && git commit -m "plan: cycle {n} goal and backlog". Push if the repository has a remote.
5. Reply with the path {rel}/GOAL.md and nothing else.

Previous goal:
---
{prev_text}"""


def repair(n, rel, fails):
    return f"""You are the planner for an autonomous coding team. You wrote {rel}/BACKLOG.md and {rel}/GOAL.md for its next cycle, and the team's tools cannot read the backlog as it is. You are running unattended: never ask questions.

Fix every problem below in those two files and change nothing else. An item is one line:
  - [ ] c{n}-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
with 'needs: ...' left out when there are none, and [stack] or [tester] after the parentheses when it applies.
Then: git add {rel}/GOAL.md {rel}/BACKLOG.md && git commit -m "plan: repair cycle {n} backlog". Push if the repository has a remote.

The problems:
{fails}"""
```

- [ ] **Step 4: Hand it on.** `COMMANDS` gets `"__plan": (planner, 0, "", sys.maxsize),  # auto-plan.sh`. `auto-plan.sh` keeps its description (lines 1-24) and ends with

```bash
set -euo pipefail

# The planner itself is autoteam/planner.py. It starts omp or claude, which get this shell's environment and not what
# starting python3 makes of it (autoteam/cli.py).
exec {env}< <(env -0); AUTO_TEAM_ENV=$env exec python3 -X utf8 "$(dirname "$(realpath "$0")")/autoteam" __plan "$@"
```

- [ ] **Step 5: Run** `tests.test_plan tests.test_pilot tests.test_doctor tests.test_handoff` and the comparison with `--only planner --only planner-of-a-big-team --only doctor`. Expected: OK, 0 differ. Then compare the prompts of made-up teams, with as many kinds of rosters, briefs, roadmaps and earlier cycles as you can think of: run both `auto-plan.sh` with an `omp` that only writes down its arguments. Expected: no byte differs but the carriage return of the table. The script needn't stay.
- [ ] **Step 6: Commit** `feat(team): the planner runs from Python`

---

### Task 2: The batch cap's hook, and the architect

**Files:**
- Create: `autoteam/batch.py`, `autoteam/architect.py`
- Modify: `autoteam/goals.py`, `life.py`, `gitrepo.py`, `system/linux.py`, `cli.py`, `auto-team.sh` (616-722 go; `start_architect repair_goal architect_goal next_cycle lanes_of_team` stay until task 3 where the autopilot calls them), `tests/test_life.py`, `tests/test_pilot.py`

**Interfaces — Produces:**

```python
# batch.py
def guard() -> int                                         # git's hook: 1 refuses the commit
# architect.py
def start_architect(team, home, goal_file) -> tuple        # (whether it started, what auto-omp.sh said)
# goals.py
def architect_goal(team, brief, cycle) -> str
def repair_goal(team, home, attempt, of, printed) -> str
# life.py
def only_one(home)                                         # context manager: one start of a team at a time, or Stop
def kept_settings(recorded) -> dict                        # AUTOPLAN, MAX_CYCLES, CYCLE
def run_settings(team, habits, who, **more) -> dict        # the environment auto-omp.sh starts a run with
# gitrepo.py
def newest_cycle(at) -> str                                # "" without one
# system
def lock_directory(path, wait=False)                       # was try_lock_directory
def arguments(pid) -> list
def restart_pilot(name, program) -> int
```

- [ ] **Step 1: Write the failing test.**

```python
    def test_an_architect_and_a_start_wait_for_each_other(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            path = self.hold(e, "systemctl", "*enable*omp-app.service*")
            for first, second in ((("start", e.repo, "y"), ("architect", e.repo, "Prepare it")), (("architect", e.repo, "Prepare it"), ("start", e.repo, "y"))):
                with self.subTest(first=first[0]):
                    p = self.begin(e, *first, PATH=path)
                    self.held(e)
                    r = e.team(*second, check=False)
                    self.assertEqual((r.returncode, r.stderr), (1, "auto-team: another start of this team is under way; try again when it has finished\n"))
                    self.go(e)
                    self.assertEqual(p.wait(60), 0)
                    e.team("stop", e.repo)
                    os.remove(e.tmp + "/go"); os.remove(e.tmp + "/at")
```

Expected with bash: both parts FAIL.

- [ ] **Step 2: The system's part.**

```diff
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -39,5 +39,5 @@ def try_lock(path):
 @contextlib.contextmanager
-def try_lock_directory(path):
+def lock_directory(path, wait=False):
     """Hold the lock on a directory itself, which needs no file for it: yields whether it is ours, False if somebody else
-    has it. What this program starts does not have it."""
+    has it and this is not to wait for it. What this program starts does not have it."""
     fd = os.open(path, os.O_RDONLY)
@@ -45,3 +45,3 @@ def try_lock_directory(path):
         try:
-            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
+            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
             ours = True
@@ -80,2 +80,43 @@ def process(pid):
 
+def arguments(pid):
+    """A process's command line, [] once it has gone."""
+    try:
+        with open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="surrogateescape", newline="") as f:
+            return f.read().split("\0")[:-1]
+    except (FileNotFoundError, ProcessLookupError):
+        return []
+
+
+def processes():
+    """Every process, as {its number: (its parent, its name)}."""
+    return {int(n): p for n in os.listdir("/proc") if n.isdigit() and (p := process(n))}
+
+
+def below(pid):
+    """What a process has started, and what that has: (its name, its command line) of each."""
+    every = processes()
+    todo = [pid]
+    for parent in todo:
+        for child, (of, name) in every.items():
+            if of == parent:
+                todo.append(child)
+                yield name, arguments(child)
+
+
+def sessions_in(directory):
+    """The omp sessions that work in a directory: not omp's helpers, which are called omp too."""
+    every = processes()
+    for pid, (parent, name) in every.items():
+        if name == "omp" and every.get(parent, (0, ""))[1] != "omp":
+            with contextlib.suppress(OSError):  # it has gone, or is another user's
+                if os.readlink(f"/proc/{pid}/cwd") == directory:
+                    yield pid
+
+
+def tell_to_end(pid):
+    """TERM, if it is still there."""
+    with contextlib.suppress(ProcessLookupError):
+        os.kill(pid, signal.SIGTERM)
+
+
 def end_later(pid, seconds):
@@ -291,2 +332,11 @@ def start_pilot(name, program):
     as it is. program: how a shell calls auto-team.sh. Returns systemd's status."""
+    return write_pilot_unit(program) or systemctl("enable", "-q", "--now", pilot_unit(name))
+
+
+def restart_pilot(name, program):
+    """The same, but one that is running starts anew: an older one may not know what this program records for it."""
+    return write_pilot_unit(program) or systemctl("enable", "-q", pilot_unit(name)) or systemctl("restart", pilot_unit(name))
+
+
+def write_pilot_unit(program):
     return write_unit(pilot_unit(""), f"""\
@@ -304,3 +354,3 @@ ExecStart={program} __pilot %i
 WantedBy=default.target
-""") or systemctl("enable", "-q", "--now", pilot_unit(name))
+""")
 
```

`below`, `sessions_in` and `processes` come with task 3, `tell_to_end` with task 4.

- [ ] **Step 3: The hook.** `batch.py`, of which this task writes the first part:

```python
"""The cap on the integrator's live batch (team/batch): the git hook that takes no new item into one that is too old, and
what the autopilot does about it."""
import json
import os
import re
import sys
import time

import omp_session

from .board import Board, drop, read, write
from .gitrepo import BATCH, batch_age, git, here
from .roster import RUNS_DIR, run_name, team
from .system import arguments, below, end_later, sessions_in
from .texts import duration

WASTED = r"(auto-team\.sh|autoteam) (heavy|land)|pytest|make |npm |npx |playwright|docker|podman|uv run"  # what a restart would throw away
FAILURE = re.compile(r"(FAILED \S+.*|ERROR \S+::.*|=+ .*\b\d+ (failed|error).*=+|\s*\d+ (failed|flaky)\b.*|\s*✘ .*|\s*\d+\) \[.*\] › .*)")


def guard():
    """Git's hook (install_batch_guard): refuse new item merges into an over-cap team/batch, and fixes on it."""
    if git("branch", "--show-current").stdout != "team/batch\n":
        return 0
    # What is being merged: MERGE_HEAD when committing a resolved merge (pre-commit). In pre-merge-commit git hasn't written
    # it yet, so the revisions are read off the git merge command line.
    merging = f"{git('rev-parse', '--git-dir').stdout.rstrip()}/MERGE_HEAD"
    if os.path.isfile(merging):
        heads = read(merging).split()
    else:
        typed = arguments(os.getppid())
        if "merge" not in typed[1:]:
            return guard_commit(typed)
        asked = [a for a in typed[typed.index("merge", 1) + 1:] if not a.startswith("-")]
        heads = [r.stdout.rstrip() for a in asked if not (r := git("rev-parse", "-q", "--verify", f"{a}^{{commit}}")).returncode]
    if heads and not any(git("merge-base", "--is-ancestor", h, "main").returncode for h in heads):
        return 0  # merging main (or something already on it) in
    return over_cap("so no new items go into it.\n"
                    "  Abort this merge (git merge --abort). Land what passes (T land-batch <items>), T reject what fails, file an\n"
                    "  unowned failure as a P0 backlog item, then T fresh and start a new batch.")


def guard_commit(typed):
    """Over the cap only reverts and backlog and progress edits (docs/goals/) may go on the batch: fixing a failing item
    there is the debugging the cap exists to stop."""
    said = f" {' '.join(typed)} "
    if " revert " in said or " cherry-pick " in said:
        return 0
    if all(f.startswith("docs/goals/") for f in git("diff", "--cached", "--name-only").stdout.splitlines()):
        return 0
    return over_cap("so it takes no fixes:\n"
                    "  only reverts and docs/goals/ edits. Don't debug items on the batch: T reject the item with the failing\n"
                    "  output (its builder fixes it) and take it out (git revert -m 1 <its merge>), T land-batch what passes,\n"
                    "  file a failure no item owns as a P0 backlog item, then T fresh and start a new batch.")


def over_cap(then):
    age, cap = batch_age(), team(here()).batch_cap
    if age is None or age <= cap:
        return 0
    print(f"auto-team: team/batch has been open {duration(age)}, past the {cap}-minute cap, {then}", file=sys.stderr)
    return 1
```

- [ ] **Step 4: `life.py` and `gitrepo.py`.**

```diff
--- a/autoteam/gitrepo.py
+++ b/autoteam/gitrepo.py
@@ -79,6 +79,11 @@ def main_now():
 
+def newest_cycle(at):
+    """The number of the newest docs/goals/cycle-N, as it is written there; "" without one."""
+    return max(re.findall(r"^docs/goals/cycle-([0-9]+)$", git("ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M), key=int, default="")
+
+
 def newest_backlog(at):
     """The object name of the newest cycle's BACKLOG.md, whether there is one or not; "" without a cycle."""
-    cycles = re.findall(r"^docs/goals/cycle-([0-9]+)$", git("ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M)
-    return f"{at}:docs/goals/cycle-{max(cycles, key=int)}/BACKLOG.md" if cycles else ""
+    cycle = newest_cycle(at)
+    return f"{at}:docs/goals/cycle-{cycle}/BACKLOG.md" if cycle else ""
 
```

```python
def kept_settings(recorded):
    """A team recorded for the repository keeps its autopilot settings and its count of cycles."""
    return {"AUTOPLAN": os.environ.get("AUTO_TEAM_AUTOPLAN") or recorded.get("AUTOPLAN") or "1",
            "MAX_CYCLES": os.environ.get("AUTO_TEAM_MAX_CYCLES") or recorded.get("MAX_CYCLES") or "0", "CYCLE": recorded.get("CYCLE") or "0"}


def run_settings(team, habits, who, **more):
    """The environment auto-omp.sh is to start a run with: its habits, and whom it asks for the model of each session."""
    return {**os.environ, "AUTO_OMP_REMIND": habits.card, "AUTO_OMP_REMIND_EVERY": habits.every, "AUTO_OMP_LOOKUPS": habits.lookups,
            "AUTO_OMP_ROUTER": " ".join(map(q, (SELF, "__route", team.repo, who))) + " ", **more}
```

`start` calls both instead of what it has. `only_one` is the lock that `start` takes today, in a function; the lines about `starting` come with task 4:

```python
@contextlib.contextmanager
def only_one(home):
    """One start of a team at a time, an architect's too: two (the operator's and the autopilot's) would stop each other's
    agents. The lock is on the team's directory itself; the file says to 'stop' whom to tell."""
    with lock_directory(home) as ours:
        if not ours:
            raise Stop("another start of this team is under way; try again when it has finished")
        write(f"{home}/starting", f"{os.getpid()}\n")
        try:
            yield
        finally:
            drop(f"{home}/starting")
```

- [ ] **Step 5: What the architect is told,** in `goals.py`. Copy the texts by program here too.

```python
def architect_goal(team, brief, cycle):
    """The operator's brief, then what the handoff will check. Every request of the architect carries this text and it is told
    nothing else, so each point is one that doctor --handoff holds its work to, in the words team-backlog.py reads a backlog by."""
    at_once = max(sum(a.kind in ("builder", "reviewer") for a in team.agents), 1)
    lanes = [l for l in dict.fromkeys(l for a in team.agents for l in a.lanes.split(",")) if l != "*"]
    area = (f"The area of an item is one of the team's lanes: {', '.join(lanes)}. Agents take items in their own lanes first." if lanes else
            "The area of an item is a name you choose, one per module (letters, digits, - or _): every agent\n   of this team takes any area.")
    checks, own = "", team.roster.value("handoff-check")
    if team.render:
        checks += (f"\n7. The page check, `{team.render}`, runs in that fresh checkout after the gate, with as much time"
                   "\n   again, and exits 0: it draws the project's pages and prints what is wrong with them.")
    if own:
        checks += f"\n{8 if team.render else 7}. `{own}` exits 0 in that fresh checkout, within the same time. Never edit that command or its file."
    return brief.rstrip("\n") + f"""

# What follows you

You are the architect: one agent preparing this repository for a team of {len(team.agents)} coding agents, which
takes over once your work passes the checks below. You work alone, in this checkout, on `main`.
You are running unattended: never ask questions, decide.

The team:
{team_table(team)}

When your goal is complete these checks run, and the team starts only if none of them fails. If one
fails you are sent back with its output. So run them yourself before you finish:

    {SELF} doctor {team.repo} --handoff

It prints one line per check. Do what each FAIL line says, and each warn line where you can, commit,
and run it again until no line is FAIL. Then stop: your goal is complete. If a FAIL is about
something outside this repository (a remote that does not answer, Docker not running, a program
that is not installed), you cannot fix it: write it in `docs/goals/BLOCKERS.md`, commit, and stop.

What your work is held to:

1. `docs/goals/cycle-{cycle}/GOAL.md` and `docs/goals/cycle-{cycle}/BACKLOG.md` are on `main`. GOAL.md says what
   this cycle is to achieve, in under 3500 characters: every agent's request carries it.
2. Every backlog item is one line, starting at the first column, in exactly one of these two forms:
       - [ ] c{cycle}-001 (<area>, S|M|L, P0|P1|P2): <title> — <acceptance criterion>
       - [ ] c{cycle}-002 (<area>, S|M|L, P0|P1|P2): <title> — needs: c{cycle}-001, c{cycle}-NNN. <acceptance criterion>
   The ids count up from c{cycle}-001, each used once. "needs:" names the items of this backlog that must
   land before the item can be started; leave it out when there are none. A tag goes between the
   closing parenthesis and the colon, as in "P1) [stack]: <title>": [stack] only if the criterion
   cannot be checked without live services, and [tester] only for work on the backlog, progress or
   blockers files, tagging or releasing. There are no other tags. One long dash per line, with a
   space on each side. The criterion says how a reviewer checks the item, in 15 characters or more.
3. {area}
4. At least {at_once} {"items" if at_once > 1 else "item"} without "needs:" and without [tester], so that every builder and reviewer can
   start at once.
5. `{team.fast_gate}` passes within {team.gate_timeout or 15} minutes in a fresh checkout of `main`, with this PATH:
   {agents_path()}
6. The main checkout is on `main` with nothing uncommitted or untracked. Push if there is a remote.{checks}
"""


def repair_goal(team, home, attempt, of, printed):
    """What the architect is sent back with when doctor --handoff fails its work. Its first goal file stays the contract: main
    has moved since, so that text is not written again."""
    failed = "\n".join([l for l in printed.split("\n") if l.startswith(("FAIL", "warn", "      "))][:60])
    text = f"""\
# Goal: finish the architect's work so that the handoff checks pass

You are the architect of this repository. Your full instructions are in `{home}/architect.md`: read
that file in full first. You declared the work complete, but the checks it lists failed. This is
repair {attempt} of {of}. You are running unattended: never ask questions.

Fix the cause of every FAIL below, not the check: never weaken a test or a gate to make it pass, and
never edit the handoff check's own file. If a failure is outside this repository (a remote that
does not answer, Docker not running, a missing program), write it in `docs/goals/BLOCKERS.md`,
commit, and stop: you cannot fix it. Run `{SELF} doctor {team.repo} --handoff` yourself until it passes,
commit with explicit paths, push if there is a remote, and stop.

## What failed

```text
{failed}
```
"""
    # More of what the gate and the two checks printed than their FAIL lines carry, for each that failed.
    for check, kept in (("gate", "gate"), ("page check", "render"), ("handoff check", "check")):
        said = read(f"{home}/handoff-{kept}.log")
        if said and re.search(f"^FAIL *{check}:", printed, re.M):
            last = "\n".join(said.removesuffix("\n").split("\n")[-60:]).rstrip("\n")
            text += f"\n## The last lines of the {check}\n\n```text\n{last}\n```\n"
    return text
```

- [ ] **Step 6: Write `autoteam/architect.py`.**

```python
"""The architect: one agent that prepares the repository before the team starts, as a solo run in the main checkout. What
comes after its goal is complete is the autopilot's (pilot.py)."""
import os
import re
import subprocess
import sys
import time

from .board import drop, read, write
from .budget import fits, live_runs
from .gitrepo import Stop, git, newest_cycle
from .goals import architect_goal
from .life import OMP, choose_roster, contents, create, habits_or_without, kept_settings, only_one, run_settings, runner
from .roster import TEAM_HOME, Roster, agent_dir, check_roster, read_team, repo_root, run_name, save_team, team_file, team_of
from .system import cleaning_up, restart_pilot
from .texts import SELF, q

USAGE = f"architect <repo> <brief | @brief-file> [coders | @roster-file] [--hold]   |   {SELF} architect <repo> --resume"
LEFT = ("architect", "handoff-since", "handoff-repairs", "handoff-seal", "handoff-cycle")  # what its part leaves in the team's directory


def architect(repo, brief, *options):
    top = repo_root(repo)
    home = f"{TEAM_HOME}/{os.path.basename(top)}"
    if brief == "--resume" and not options:
        return send_back(top, home)
    given = [o for o in options if o != "--hold"]
    if not brief or brief.startswith("--") or len(given) > 1:
        raise Stop(f"usage: {SELF} {USAGE}")
    os.makedirs(home, exist_ok=True)
    with only_one(home):
        begin(top, home, brief, *given, hold="--hold" in options)


def send_back(top, home):
    """After the handoff gave up."""
    team = team_of(top)
    if team.settings.get("PHASE") != "architect":
        raise Stop(f"no architect is recorded for {top} ('{SELF} status {top}' shows its team)")
    if not read(f"{home}/architect").startswith("failed:"):
        raise Stop(f"the architect has not given up ('{SELF} status {top}' says where it is)")
    # One more repair than the roster allows, however many it has had. The pilot takes it from here: the goal it reads is
    # still complete, so it runs the checks first.
    most = team.roster.number("handoff-repairs", 2)
    write(f"{home}/handoff-repairs", f"{most - 1 if most else -1}\n")
    write(f"{home}/architect", "working\n")
    status = restart_pilot(os.path.basename(top), q(SELF))
    if not status:
        print(f"The checks run again within two minutes ('{SELF} status {top}' shows how they went). If they fail, the architect is sent back once more.")
    return status


def begin(top, home, brief, spec="", hold=False):
    # As in start: the roster and the brief replace the recorded ones only once nothing can refuse.
    new, new_brief = f"{home}/roster.new", f"{home}/brief.md.new"

    def tidy():
        drop(new)
        drop(new_brief)
    tidy()  # one that was killed may have left them
    with cleaning_up(tidy):
        if brief.startswith("@"):
            copy(brief[1:], new_brief)
        else:
            write(new_brief, brief + "\n")
        recorded = read_team(team_file(top)) or {}
        if spec.startswith("@"):
            copy(spec[1:], new)
        elif spec and not re.fullmatch("[1-9][0-9]?", spec):
            raise Stop(f"usage: {SELF} {USAGE}")
        else:
            choose_roster(spec, recorded, new)
        check_roster(new)
        os.chdir(top)
        roster = Roster(new)
        wrong, size = roster.habits(top).why, len(roster.agents)
        if wrong:
            raise Stop(f"roster: {wrong}")
        # Nothing may be running on this repository: the architect works in the main checkout.
        live = {run for _, run in live_runs()}
        for a in roster.agents:
            run = run_name(agent_dir(top, a.id))
            if f"omp:{run}" in live:
                raise Stop(f"'{run}' is running on this repository: stop it first ('{SELF} stop {top}', or '{OMP} stop {top}' for a solo run)")
        # The budget has to hold the team that follows, and the architect's own run now.
        if not fits(size):
            raise Stop(f"not enough agent budget for the team of {size} that follows the architect (see '{SELF} budget')")
        own = os.environ.get("AUTO_OMP_AGENTS") or "4"
        if not fits(int(own)):
            raise Stop(f"not enough agent budget for the architect, a solo run that counts as {own} agents (see '{SELF} budget', or set AUTO_OMP_AGENTS lower)")
        os.replace(new, f"{home}/roster")
        os.replace(new_brief, f"{home}/brief.md")
        save_team(top, f"{home}/roster", {**kept_settings(recorded), "PHASE": "architect", "HOLD": str(int(hold))})
        for f in (*LEFT, "repair.md", "plan-failed", "plan-failed.new", "start-failed"):
            drop(f"{home}/{f}")
        # The project's own check stays the operator's: doctor --handoff fails a change to its file since this commit.
        check = (roster.value("handoff-check").split() or [""])[0].removeprefix("./")
        if check and git("cat-file", "-t", f"main:{check}").stdout == "blob\n":
            write(f"{home}/handoff-seal", f"{git('rev-parse', 'main').stdout.rstrip()} {check}\n")
        # The cycle the architect is told to write is the one its work is checked for: main moves on, so the number is taken
        # once, here.
        cycle, team = int(newest_cycle("main") or 0) + 1, team_of(top)
        write(f"{home}/handoff-cycle", f"{cycle}\n")
        write(f"{home}/architect.md", architect_goal(team, read(f"{home}/brief.md"), cycle))
        started, said = start_architect(team, home, f"{home}/architect.md")
        if said:
            print(said, file=sys.stderr)
        if not started:
            raise Stop(f"the architect did not start (the reason is above); nothing is running. Fix that and run '{SELF} architect' again")
        write(f"{home}/architect", "working\n")
        write(f"{home}/started", f"{int(time.time())}\n")
        status = restart_pilot(os.path.basename(top), q(SELF))
        if status:
            return status
        print(f"Architect running on {top} ('{SELF} attach {top}' to watch it, '{SELF} status {top}' to check on it).")
        when = f"When its work passes the checks ('{SELF} doctor {top} --handoff'), the team"
        print(f"{when} waits for you: '{SELF} start {top} @{top}/docs/goals/cycle-{cycle}/GOAL.md'." if hold else f"{when} of {size} starts by itself.")


def copy(path, to):
    try:
        text = contents(path)
    except OSError:
        raise Stop(f"cannot read {path}") from None
    create(to, *text)


def start_architect(team, home, goal_file):
    """A new solo run on a goal, in place of any that is there: (whether it started, what auto-omp.sh said about it)."""
    habits = habits_or_without(team, home)
    runner("stop", team.repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    since = int(time.time())  # a session written from now on is this run's
    # Each session asks the roster for its model, as a team agent's does, so "@fallback" holds here too.
    r = runner("start", team.repo, f"@{goal_file}", env=run_settings(team, habits, "architect"), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if not r.returncode:  # after a start that was refused, the run before stays the one the pilot reads
        write(f"{home}/handoff-since", f"{since}\n")
    return not r.returncode, r.stderr.decode("utf-8", "surrogateescape").rstrip("\n")
```

- [ ] **Step 7: Hand them on.** `COMMANDS` gets

```python
    "architect": (architect, 2, USAGE, sys.maxsize),
    "__batch-guard": (batch.guard, 0, ""),  # git runs it (install_batch_guard)
```

and `architect` line buffering. In `auto-team.sh`, `__batch-guard` goes into the first branch of the `case` (git's variables pass through as they are) and `architect` into the second one, which hands on the caller's environment: its run needs the caller's `PATH`.

- [ ] **Step 8: Run** `tests.test_handoff tests.test_pilot tests.test_life tests.test_team tests.test_render_gate` and the comparison with `--only batch-guard --only batch-guard-by-kind --only architect --only architect-of-other-teams --only architect-phase --only start`. Expected: OK, 0 differ. Compare the architect's goal for made-up teams as in task 1.
- [ ] **Step 9: Commit** `feat(team): the architect and the batch cap's hook run from Python`

---

### Task 3: The autopilot

**Files:**
- Create: `autoteam/pilot.py`
- Modify: `autoteam/batch.py`, `system/linux.py`, `cli.py`, `auto-team.sh` (723-979 go, and what nobody calls any more), `tests/test_handoff.py`, `tests/test_landing.py`, `tests/test_pilot.py`

**Interfaces — Consumes:** everything tasks 1 and 2 produce. **Produces:** `pilot(name)`, `batch.enforce_cap(team, note)`, `batch.busy_with(pid) -> str`.

- [ ] **Step 1: Write the failing tests.**

```python
    def test_the_handover_stops_agents_that_no_roster_names(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            roster = self.home(e, "roster")
            text = e.read(roster)
            with open(roster, "w") as f:
                f.write(text.replace("coder2 | builder | * | Coder\n", ""))
            self.finish(e)
            path = self.hold(e, "git", "*'status --porcelain'*")  # its first look at a checkout, when all are stopped
            self.pilot(e, PATH=path)
            self.held(e)
            self.assertEqual(self.up(e), [])
            self.go(e)
            e.until(lambda: "Team of 3 running" in self.log(e), 60, "the team")
            e.team("stop", e.repo)

    def test_a_start_by_hand_at_the_moment_of_the_pilots_own_leaves_no_problem(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            # The pilot has seen that nobody started the team, and now finds the operator's start under way. That one is through
            # just before the pilot learns that its own was refused.
            by_hand = f"{e.tmp}/by-hand"
            path = self.wrap(e, "python3", f'case "$*" in *"/autoteam start "*) [[ -e {by_hand} ]] || {{ : >{by_hand}\n'
                             f'  AUTO_TEAM_PREFLIGHT=0 PATH={shlex.quote(self.hold(e, "systemctl", "*enable*omp-app-coder1.service*"))} {shlex.join([e.scripts + "/auto-team.sh", "start", e.repo, "By hand"])} >{by_hand} 2>&1 &\n'
                             f'  until [[ -e {e.tmp}/at ]]; do sleep 0.05; done; python3 "$@"; s=$?; : >{e.tmp}/go\n'
                             f'  until grep -q "Team of" {by_hand}; do sleep 0.05; done; exit $s; }} ;; esac')
            self.pilot(e, PATH=path, AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: "Team of" in e.read(by_hand), 90, "both starts to end")
            time.sleep(2)
            self.assertIn("another start of this team is under way", self.log(e))
            self.assertFalse(os.path.exists(self.home(e, "start-failed")))
            self.assertEqual((self.up(e), e.read(self.home(e, "goal.md"))), (list(AGENTS), "By hand\n"))
            self.assertNotIn("problem: autopilot", self.status(e))
            e.team("stop", e.repo)

    def test_a_start_by_hand_while_the_pilot_reads_a_repaired_backlog(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            with open(self.home(e, "plan-failed"), "w") as f:
                f.write(f"{e.repo}/docs/goals/cycle-1/GOAL.md\nFAIL x\n")
            once = f"{e.tmp}/once"
            path = self.wrap(e, "python3", f'case "$*" in *"team-backlog.py lint"*) [[ -e {once} ]] || {{ : >{once}; AUTO_TEAM_PREFLIGHT=0 '
                             f'{shlex.join([e.scripts + "/auto-team.sh", "start", e.repo, "By hand"])} >/dev/null 2>&1 </dev/null; echo done >{once}; }} ;; esac')
            self.pilot(e, PATH=path, AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: e.read(once) == "done\n", 90, "the start by hand")
            time.sleep(3)
            self.assertEqual((e.read(self.home(e, "goal.md")), self.log(e)), ("By hand\n", ""))
            self.assertIn("CYCLE=0\n", e.read(e.home, ".omp/auto-team/app.team"))
            e.team("stop", e.repo)

    def test_at_the_last_cycle_it_says_so_once_and_stays(self):
        with Env(**self.ON, AUTO_TEAM_MAX_CYCLES="1") as e:
            self.a_team(e)
            self.finish(e)
            f = e.home + "/.omp/auto-team/app.team"
            text = e.read(f)
            with open(f, "w") as out:
                out.write(text.replace("CYCLE=0", "CYCLE=1"))
            p = self.pilot(e)
            e.until(lambda: "reached AUTO_TEAM_MAX_CYCLES=1" in self.log(e), 60, "the last cycle")
            time.sleep(2)
            self.assertIsNone(p.poll())  # systemd would start it again, to say so again
            self.assertEqual(self.log(e).count("reached"), 1)
            self.assertEqual(self.up(e), list(AGENTS))
            with open(f, "w") as out:  # what a start with a higher number records
                out.write(text)
            e.until(lambda: "planned cycle 1" in self.log(e), 60, "the next cycle")
            e.team("stop", e.repo)

    def test_a_repository_that_moves_under_its_autopilot(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            e.team("stop", e.repo)
            with open(self.home(e, "started"), "w") as f:
                f.write(str(int(time.time())))
            self.pilot(e)
            time.sleep(1.5)  # it has read the team at the old place
            os.mkdir(e.home + "/new")
            for a in AGENTS:
                os.rename(e.repo + a, f"{e.home}/new/app{a}")
            e.repo = e.home + "/new/app"
            e.sh("git", "worktree", "repair", *(e.repo + a for a in AGENTS[1:]))
            e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0")
            for a in AGENTS:
                os.makedirs(f"{e.home}/.omp/agent/sessions/-new-app{a}", exist_ok=True)
                with open(f"{e.home}/.omp/agent/sessions/-new-app{a}/s.jsonl", "w") as f:
                    f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"complete"}}}\n')
            with open(e.home + "/next-backlog", "w") as f:
                f.write(GOOD)
            with open(self.home(e, "started"), "w") as f:
                f.write("0")
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the next cycle at the new place")
            self.assertTrue(os.path.isdir(e.repo + "/.git/auto-team/archive"))
            e.team("stop", e.repo)
```

Run them with bash. Expected: all FAIL but the last one, which holds for bash too and must go on holding: a program that remembers where it stands would fail it.

- [ ] **Step 2: Two tests that looked inside bash** ask from outside, or ask Python. What they expect stays.

```diff
--- a/tests/test_handoff.py
+++ b/tests/test_handoff.py
@@ -223,3 +223,3 @@ class PlannedCycle(Case):
                 # The start by hand is made while the pilot asks for the last agent's goal, so what the pilot knows is all
-                # of the old team. Its next sleep then says that it is through with this pass.
+                # of the old team. The first thing it asks git in its next pass says that it is through with this one.
                 os.mkdir(e.tmp + "/bin")
@@ -228,3 +228,3 @@ class PlannedCycle(Case):
                                                f'  said=$(python3 "$@"); AUTO_TEAM_PREFLIGHT=0 {shlex.join(start)} >/dev/null 2>&1; echo $? >{by_hand}; echo "$said"; exit\n}} ;; esac\n'),
-                                   ("sleep", f"[ ! -e {by_hand} ] || : >{passed}\n")):
+                                   ("git", f'case "$*" in *"config core.hooksPath") [ ! -e {by_hand} ] || : >{passed} ;; esac\n')):
                     os.chmod(e.write("bin/" + name, f'#!/bin/sh\nPATH={shlex.quote(e.env["PATH"])}\n{text}exec {name} "$@"\n'), 0o755)
--- a/tests/test_landing.py
+++ b/tests/test_landing.py
@@ -24,4 +24,4 @@ class Landing(TeamCase, unittest.TestCase):
         self.assertEqual(p.stdout.readline(), "up\n")
-        ask = 'source <(sed -n "/^integrator_running() {/,/^}/p" "$0"); integrator_running "$1"'
-        self.assertRegex(e.sh("bash", "-c", ask, T, str(os.getpid())).stdout, r"auto-?team\S* heavy")
+        ask = "import os, sys; sys.path.insert(0, sys.argv[1]); from autoteam import batch; print(batch.busy_with(int(sys.argv[2])))"
+        self.assertRegex(e.sh(sys.executable, "-c", ask, ROOT, str(os.getpid())).stdout, r"auto-?team\S* heavy")
 
```

- [ ] **Step 3: The rest of `batch.py`.**

```python
# ---- for the autopilot ----
def enforce_cap(team, note):
    """At the cap: one inbox reminder per batch. 30 minutes past it: end the integrator's session (at most once every 30
    minutes) so that a fresh one starts with step 3e, but never while it is running a test, gate or build (that would throw
    the run away); a run holds that off for at most 45 minutes."""
    age, cap, wait = batch_age(), team.batch_cap, f"{team.dir}/.cap-wait"
    run = f"{RUNS_DIR}/{run_name(team.repo)}"
    if age is None or age <= cap:
        drop(wait)
        return
    batch = git("log", "--format=%H", *BATCH).stdout.split()[-1]  # known by its first merge
    if read(f"{team.dir}/.cap-nudged").rstrip("\n") != batch:
        write(f"{team.dir}/.cap-nudged", batch + "\n")
        Board(team.dir).deliver("the autopilot", "tester", f"team/batch has been open {duration(age)}, past the {cap}-minute cap. Finish the command you are running, then do step 3e: T land-batch what passes, T reject each item a failing check points at (its builder fixes it; don't fix it on the batch), file a failure no item owns as a P0 backlog item, then T fresh. Your session is ended 30 minutes past the cap.")
        note(f"team/batch passed the {cap}-minute cap: reminded the integrator")
    if age <= cap + 30 or since(f"{run}.started") <= 1800:
        drop(wait)
        return
    pid = next(iter(sessions_in(team.repo)), None)
    if pid is None:
        return
    running = busy_with(pid)
    if running and since(wait) < 2700:
        if not os.path.exists(wait):
            write(wait, "")
            note(f"batch over cap; waiting for the integrator's running command to finish: {running}")
        return
    drop(wait)
    # How many sessions has this batch cost? Past the first, the next one must not start over.
    of, _, count = read(f"{team.dir}/.cap-kills").rstrip("\n").partition(" ")
    count = int(count) + 1 if of == batch else 1
    write(f"{team.dir}/.cap-kills", f"{batch} {count}\n")
    failures = session_failures(team.repo)
    note(f"team/batch open {duration(age)}, over the {cap}-minute cap: ending the integrator's session ({count} on this batch)")
    said = f"Your previous session was ended because team/batch has been open {duration(age)}, past the {cap}-minute cap. No new items can be merged into it and it takes no fixes. Do step 3e now: T reject each item a failing check points at, file any failure no item owns as a P0 backlog item, T land-batch the rest, then T fresh."
    if count > 1:
        said += f" This is session {count} ended on this batch without landing it. Don't rebuild the stack or rerun the full suites: the earlier runs already show what fails, so rerun only those tests."
    if failures:
        said += " Your last session's test output showed:\n" + "\n".join(f"    {f}" for f in failures) + "\nFor each failing test, `git diff --stat main...team/batch -- <test file> <the code it covers>`: if no batch item changed them, it fails on main too, so it is not the batch's. File it as a P0 backlog item with the output and land the batch anyway (step 3e)."
    board = Board(team.dir)
    board.deliver("the autopilot", "tester", said)
    board.log("autopilot ended the integrator's session (batch over cap)")
    drop(f"{run}.started")  # its runner starts a fresh one
    end_later(pid, 0)


def since(path):
    """Seconds since a file was written; 0 if it isn't there."""
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return 0


def busy_with(pid):
    """What the integrator is running that a restart would waste: a test, gate, build or stack command below its session
    (omp's own helper processes don't count). "" when idle."""
    for name, argv in below(pid):
        line = " ".join([*argv, ""])
        if name != "omp" and re.search(WASTED, line):
            return line[:80]
    return ""


def session_failures(repo):
    """The test failures the integrator's latest omp session saw: FAILED and ERROR lines and summaries from its tool output,
    each once, newest last. Handed to the next session so that it reruns only those."""
    seen = {}
    for path in omp_session.sessions(repo)[:1]:
        with open(path, encoding="utf-8", errors="replace") as f:
            for record in f:
                try:
                    said = json.loads(record).get("message") or {}
                except ValueError:
                    continue
                if said.get("role") == "toolResult":
                    for block in said.get("content") or []:
                        for line in (block.get("text") or "").splitlines():
                            if FAILURE.fullmatch(line):
                                seen.pop(line.strip()[:200], None)
                                seen[line.strip()[:200]] = True
    return list(seen)[-12:]
```

- [ ] **Step 4: Write `autoteam/pilot.py`.**

```python
"""The autopilot: systemd runs it for as long as a team is up. It waits until the team has finished, has the next cycle
planned and starts the team on it. For an architect it checks the finished work and starts the first team."""
import glob
import os
import re
import subprocess
import time

from .architect import start_architect
from .batch import enforce_cap
from .board import clear, drop, names, now, read, write
from .doctor import lint_main
from .gitrepo import Stop, git, here, install_batch_guard
from .goals import repair_goal
from .life import OMP, running, runner
from .planner import FORMAT, PLAN
from .roster import TEAM_HOME, agent_dir, load_team, read_team, team_file
from .system import lock_directory, output_of, stop_pilot
from .texts import SELF

RETRY = 1200  # seconds after a planning that failed


def pilot(name):
    p = Pilot(name)
    while not p.over:
        time.sleep(float(os.environ.get("AUTO_TEAM_PILOT_POLL") or 120))
        p.look()


class Pilot:
    def __init__(self, name):
        self.name, self.home = name, f"{TEAM_HOME}/{name}"
        self.over = False
        self.idle = 0  # passes since the integrator finished and the board was empty
        self.capped = False  # it has said that MAX_CYCLES is reached

    # ---- what every pass begins with ----
    def look(self):
        """One pass. Nothing is kept from the one before but what __init__ names: the operator may have started, stopped or
        moved the team since."""
        if not os.path.isfile(team_file(self.name)):
            raise Stop(f"no team recorded for {self.name}")
        # Before anything is read of the team: a start by hand that gets through later makes it another one.
        self.started = self.state("started")
        os.chdir(self.recorded()["REPO"])
        here.cache_clear()
        self.team = load_team(os.getcwd())
        autopilot = (self.team.settings.get("AUTOPLAN") or "1") == "1"
        if self.team.settings.get("PHASE") == "architect":
            self.architect()
            # With the autopilot off, the pilot was only here for the handoff.
            if autopilot or self.state("architect") != "held" and self.in_architects_part():
                return
        if not autopilot:
            # For good: a unit that only exits is started again by systemd every few minutes.
            stop_pilot(self.name)
            self.over = True
        elif self.team.settings.get("PHASE") != "architect":
            install_batch_guard()
            # A start of the team that is under way, or one that ended before every agent was running (the pilot's own or the
            # operator's): nothing here is a team to read yet. Wait for a start that gets through.
            if os.path.exists(f"{self.home}/start-failed"):
                pass
            elif os.path.exists(f"{self.home}/plan-failed"):
                self.wait_for_plan()
            else:
                enforce_cap(self.team, self.note)
                if self.finished():
                    self.next_cycle()

    def recorded(self):
        return read_team(team_file(self.name)) or {}

    def state(self, name):
        return read(f"{self.home}/{name}").rstrip("\n")

    def log(self, text):
        write(f"{self.home}/pilot.log", text + "\n", "a")

    def note(self, text):
        self.log(f"[{now()}] {text}")

    def replace(self, path, text):
        write(f"{path}.new", text)
        os.replace(f"{path}.new", path)

    def in_architects_part(self):
        return self.recorded().get("PHASE") == "architect"

    def by_hand(self):
        """Whether somebody has started the team since this pass began: a start got through ('started' is another), or it is
        under way or ended early ('start-failed'). It has the last word: a start of the pilot's would stop all of that team."""
        return os.path.exists(f"{self.home}/start-failed") or self.state("started") != self.started

    # ---- the team ----
    def start_team(self, goal):
        """The pilot's own start of the team. Returns why it did not start, "" if it did. start-failed then makes the pilot wait
        for the operator: 'start' writes it for the time it runs and leaves it when it ends early, and here it gets the
        command and start's last lines as the reason, also when 'start' refused before it wrote anything."""
        repo = self.team.repo
        command = f"{SELF} start {repo} @{goal}"
        status, out = output_of([SELF, "start", repo, f"@{goal}", f"@{self.team.roster.path}"], stderr=subprocess.STDOUT,
                                env={**os.environ, "AUTO_TEAM_PREFLIGHT": "0"})
        said = out.decode("utf-8", "surrogateescape").rstrip("\n")
        self.log(said)
        if not status:
            return ""
        lines = said.split("\n")
        with lock_directory(self.home, wait=True):  # a start by hand may be why this one was refused: how did that one end?
            theirs = self.state("start-failed").partition("\n")[0] not in ("", command)
            if theirs or self.state("started") != self.started:
                self.note("the team was started by hand at the same moment; leaving it as it is now")
            # Not while the architect's part is still recorded (the start was refused before it wrote anything): architect() reports that.
            elif not self.in_architects_part():
                self.replace(f"{self.home}/start-failed", "\n".join([command, *lines[-5:], f"(all that this start printed is in {self.home}/pilot.log)"]) + "\n")
                # 'status' and the view show this from start-failed. The line does not say "failed": they take a log that ends on
                # that word for a problem, and it would still end on it after the operator's start.
                self.note(f"the team did not start (above); nothing more is planned or started until that is fixed and you run '{command}'")
        return lines[-1]

    def count_cycle(self):
        f = team_file(self.name)
        self.replace(f, re.sub("^CYCLE=.*", f"CYCLE={self.cycle() + 1}", read(f), flags=re.M))

    def cycle(self):
        return int(self.team.settings.get("CYCLE") or 0)

    def lint(self):
        """What a plain doctor fails in the backlog on main, no more and no less: (whether it passes, the lines)."""
        return lint_main(self.team.roster)

    def refuse_plan(self, goal, lines):
        self.replace(f"{self.home}/plan-failed", "\n".join([goal, *(l for l in lines if l.startswith("FAIL"))]) + "\n")

    def wait_for_plan(self):
        """A plan the team's tools would misread: wait until a plain doctor passes the backlog on main, then start on it.
        Planning again would take the next cycle number and leave this one behind."""
        goal = self.state("plan-failed").partition("\n")[0]
        passes, lines = self.lint()
        if self.by_hand():
            return
        if not passes:
            self.refuse_plan(goal, lines)
            return
        drop(f"{self.home}/plan-failed")
        self.count_cycle()
        self.note(f"the backlog beside {goal} passes now; starting the team")
        self.start_team(goal)

    # ---- has it finished? ----
    def finished(self):
        # Give a fresh team time to open its new sessions before reading their state.
        if time.time() - int(self.state("started") or 0) <= int(os.environ.get("AUTO_TEAM_PILOT_SETTLE") or 600):
            return False
        if goal_state(self.team.repo) != "complete":
            self.idle = 0
            return False
        busy = [a.id for a in self.team.agents[1:] if goal_state(agent_dir(self.team.repo, a.id)) == "active"]
        if busy:
            # An agent can keep its goal open with nothing left to do (e.g. waiting on a tester-only item). Once the integrator
            # is done and the board has stayed empty for 10 minutes, hand over.
            self.idle = 0 if board_busy(self.team.dir) else self.idle + 1
            if self.idle < 5:
                return False
            self.note(f"integrator finished and the board has been empty for 10 minutes; still-active agents: {' '.join(busy)}")
        self.idle = 0
        most = int(self.team.settings.get("MAX_CYCLES") or 0)
        if most and self.cycle() >= most:
            # Not the end of this program: systemd would start it again, to say so again, every few minutes.
            if not self.capped:
                self.note(f"team finished; reached AUTO_TEAM_MAX_CYCLES={most}, not planning more")
            self.capped = True
            return False
        self.capped = False
        # A start by hand since the top of this pass: the finished team was the one before.
        return not self.by_hand()

    # ---- the handover ----
    def next_cycle(self):
        repo, n = self.team.repo, self.cycle() + 1
        dirs = [agent_dir(repo, a.id) for a in self.team.agents]
        self.note(f"team finished its goal; stopping it and planning cycle {n}")
        with open(f"{self.home}/pilot.log", "ab") as log:
            for d in [*dirs, *(d for d in running(repo).values() if d not in dirs)]:
                runner("stop", d, stdout=log, stderr=log)
            self.archive_board()
            self.back_to_main(dirs, log)
            status, out = output_of([PLAN, repo, "omp", f"{self.home}/goal.md"], stderr=log)
        goal = out.decode("utf-8", "surrogateescape").rstrip("\n")
        if status not in (0, FORMAT):
            self.note("planning failed (see above); retrying in about 20 minutes")
            write(f"{self.home}/started", f"{int(time.time())}\n")
            time.sleep(RETRY)
            return
        # Planning takes many minutes, and a start by hand meanwhile has the last word.
        if self.by_hand():
            self.note(f"the team was started by hand while cycle {n} was planned; leaving it as it is now. It keeps its goal, and {goal} is not used; "
                      f"but the planned backlog is on main, and the team takes its items from there: {os.path.dirname(goal)}/BACKLOG.md")
            return
        if status == FORMAT:
            # Still out of the planner's format after its one repair. Only what a plain doctor fails holds the team back: an idle
            # team costs more than a cycle worked from loosely written lines.
            passes, lines = self.lint()
            if not passes:
                self.refuse_plan(goal, lines)
                self.note(f"after one repair the team's tools would still misread the backlog beside {goal}; the team starts when the backlog on main passes "
                          f"('{SELF} doctor {repo}' shows the lines to fix)")
                return
            loose = next((re.sub(r"\): the team reads.*", ")", l.removeprefix("warn backlog format: ")) for l in lines if "not in the planner's format" in l),
                         "some lines are not in the planner's format")
            self.note(f"after one repair {loose} in the backlog beside {goal}; the team reads what it can, so it starts on this plan "
                      "(to tidy the lines, see their FAIL lines above in this log)")
        self.count_cycle()
        self.note(f"planned cycle {n}: {goal}; restarting the team")
        # Without the checks: a remote that is down for a minute must not end an unattended run.
        self.start_team(goal)

    def archive_board(self):
        """The old cycle's claims, queue, reviews, rejections, pictures and inboxes make way."""
        t = self.team.dir
        old = f"{t}/archive/{time.strftime('%Y%m%d-%H%M%S')}"
        for d in (old, f"{t}/claims", f"{t}/ready"):
            os.makedirs(d, exist_ok=True)
        for path in [*(f"{t}/{n}" for n in ("claims", "ready", "reviewing", "rejects", "shots")), *glob.glob(f"{glob.escape(t)}/inbox-*.md")]:
            if os.path.exists(path):
                os.rename(path, f"{old}/{os.path.basename(path)}")
        # The page check's pictures are large: of the archives that have some, the three newest keep them. (A handover made
        # again after a failed planning archives none, and must not push out the last.)
        for shots in sorted(glob.glob(f"{glob.escape(t)}/archive/*/shots/"))[:-3]:
            shots = shots.rstrip("/")
            # What cannot be deleted (a command that ran as root made it) is no reason to plan nothing.
            left = clear(shots)
            if left:
                self.log("\n".join(left))
                self.note(f"could not delete all of the page check's old pictures in {shots} (the reason is above); delete that directory by hand. The handover goes on")
        for d in ("claims", "ready"):
            os.makedirs(f"{t}/{d}", exist_ok=True)

    def back_to_main(self, dirs, log):
        for d in dirs:
            if not git("-C", d, "status", "--porcelain", "--untracked-files=no", errors=None).stdout:
                git("-C", d, "switch", "-q", *([] if d == dirs[0] else ["--detach"]), "main", errors=log)
            elif d == dirs[0]:
                self.note("main checkout has uncommitted changes; the next integrator will pick them up")
            else:
                self.note(f"{d} has uncommitted changes; left as is")

    # ---- the architect's part ----
    def architect(self):
        """Once the architect's goal is complete, run the handoff's checks and act on what they say. Each outcome is logged with
        what the operator runs next, and 'status' shows it."""
        repo, at = self.team.repo, f"{self.home}/architect"
        # Nothing yet: 'architect' is still starting it. held, failed: the operator's move.
        if self.state("architect") in ("", "held") or self.state("architect").startswith("failed:"):
            return
        if goal_state(repo, self.state("handoff-since") or "0") != "complete":
            return
        write(at, "checking\n")
        self.note(f"the architect's goal is complete; running the checks ('{SELF} doctor {repo} --handoff')")
        status, out = output_of([SELF, "doctor", repo, f"@{self.team.roster.path}", "--handoff"], stderr=subprocess.STDOUT)
        said = out.decode("utf-8", "surrogateescape").rstrip("\n")
        # The checks can take minutes: a start, a stop or a new architect by hand meanwhile has the last word.
        if self.state("architect") != "checking":
            self.note("the handoff was taken over by hand while the checks ran; leaving it as it is now")
            return
        self.log(said)
        again = f"'{SELF} architect {repo} --resume'"
        if not status:
            self.hand_over(at, again)
            return
        fails = [re.sub("^FAIL *", "", l) for l in said.split("\n") if l.startswith("FAIL")]
        if not fails:
            write(at, f"failed: the checks could not be run: {said.rpartition(chr(10))[2]}\n")
            self.note(f"the checks could not be run (above); nothing started. Fix that, then {again} runs them again")
            return
        had, most = int(self.state("handoff-repairs") or 0), self.team.roster.number("handoff-repairs", 2)
        if had >= most:
            # One line for 'status': the first FAIL, and before it which checks fail when there are more.
            why = fails[0]
            if len(fails) > 1:
                why = f"{len(fails)} FAIL lines ({', '.join(dict.fromkeys(f.partition(':')[0] for f in fails))}); the first: {why}"
            write(at, f"failed: {why}\n")
            self.note(f"the checks do not pass (above) and no repair is left; nothing started. Fix what the architect could not, then {again} runs the checks "
                      "again and sends the architect back once more")
            return
        # The repair that --resume grants beyond the roster's number is shown as the last one.
        nth, of = max(had + 1, 1), max(most, 1)
        self.replace(f"{self.home}/repair.md", repair_goal(self.team, self.home, nth, of, said))
        started, why = start_architect(self.team, self.home, f"{self.home}/repair.md")
        if started:
            write(f"{self.home}/handoff-repairs", f"{had + 1}\n")
            write(at, f"repair {nth} of {of}\n")
            self.note(f"the checks did not pass (above); sent the architect back with them (repair {nth} of {of})")
        else:
            self.log(why)
            write(at, f"failed: could not start the architect again: {why.rpartition(chr(10))[2]}\n")
            self.note(f"the checks did not pass and the architect did not start again (above); nothing is running. Fix that, then {again} sends it back")

    def hand_over(self, at, again):
        # Its session stays open after the goal, in the checkout the integrator starts in.
        repo = self.team.repo
        with open(f"{self.home}/pilot.log", "ab") as log:
            runner("stop", repo, stdout=subprocess.DEVNULL, stderr=log)
        goal = f"{repo}/docs/goals/cycle-{self.state('handoff-cycle')}/GOAL.md"
        if self.team.settings.get("HOLD") == "1":
            write(at, "held\n")
            self.note(f"the checks pass (above); the team waits for you, as --hold asked: '{SELF} start {repo} @{goal}' starts it")
            return
        why = self.start_team(goal)
        if not why:
            self.note(f"the checks pass; started the team on {goal}")
        elif self.in_architects_part():
            # Refused before it recorded anything. (Had 'start' recorded the team and ended the architect's part before it failed,
            # this is a team that did not start, which start_team has reported.)
            write(at, f"failed: could not start the team: {why}\n")
            self.note(f"the checks pass but the team did not start (above); nothing is running. Fix that, then {again} has it started again "
                      f"(or start it yourself: '{SELF} start {repo} @{goal}')")


def goal_state(directory, *since):
    return runner("goal-state", directory, *since, stdout=subprocess.PIPE).stdout.decode().rstrip("\n")


def board_busy(team_dir):
    """Is anything left on the board: claims, queued items, fresh review locks or unread inbox messages?"""
    if any(names(f"{team_dir}/{d}") for d in ("claims", "ready")):
        return True
    fresh = time.time() - 120 * 60
    return any(os.path.isdir(d) and os.path.getmtime(d) > fresh for d in glob.glob(f"{glob.escape(team_dir)}/reviewing/*")) \
        or any(os.path.getsize(f) for f in glob.glob(f"{glob.escape(team_dir)}/inbox-*.md"))
```

- [ ] **Step 5: Hand it on.** `COMMANDS` gets `"__pilot": (pilot, 1, "__pilot <name>"),  # systemd runs it`; in the `case` it goes into the second branch. The unit stays as it is, so that systemd doesn't read it again. Delete the bash and look for functions and variables without a user. Expected to go: `restart_pilot install_pilot_unit roster_check save_team batch_age install_batch_guard integrator_pid integrator_running session_failures load_own_team backlog_lint next_cycle architect_goal repair_goal start_architect habits_or_without backlog_ref goal_size lanes_of_team team_table habit_settings lanes_text`, `GOAL_MAX BACKLOG_PY UNIT_DIR ROUTE_PY`. The report says of each that stays who calls it.
- [ ] **Step 6: Run** `tests.test_handoff tests.test_pilot tests.test_landing tests.test_team tests.test_ui` and the comparison with `--only` for each `pilot-…` scenario. Expected: OK, 0 differ.
- [ ] **Step 7: Commit** `feat(team): the autopilot runs from Python`

---

### Task 4: `stop` ends a start, and what is left over

**Files:**
- Modify: `autoteam/life.py`, `system/linux.py`, `tests/test_life.py`, `tests/test_pilot.py`, `docs/`, `auto-team.sh` (its description)

- [ ] **Step 1: Write the failing test.**

```python
    def test_a_stop_ends_a_start_that_is_under_way(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            start = self.begin(e, "start", e.repo, "y", PATH=self.hold(e, "systemctl", "*enable*omp-app-coder1.service*"))
            self.held(e)
            stop = self.begin(e, "stop", e.repo)
            time.sleep(1)
            self.go(e)
            self.assertEqual((start.wait(60), stop.wait(60)), (143, 0))
            self.assertIn("A start of this team is under way: ending it first.", stop.stdout.read())
            time.sleep(1)
            self.assertEqual(self.up(e), [])
            self.assertIn("(status 143)", e.read(self.home(e, "start-failed")))  # the pilot has no team to read
            self.assertFalse(os.path.exists(self.home(e, "starting")))
            e.team("start", e.repo, "y")
            self.assertEqual(self.up(e), list(AGENTS))
```

Expected: FAIL, `(0, 0) != (143, 0)`: the `start` went on.

- [ ] **Step 2: Write it.** `only_one` keeps the number of the start's process in `starting` while it holds the lock (task 2 shows it), and `stop` uses it. The file alone says nothing: it counts only while the lock is held, so one that a killed start has left harms nobody.

```python
@contextlib.contextmanager
def no_start(home):
    """End a start that is under way, and let none begin meanwhile: it would go on launching agents behind a stop's back."""
    os.makedirs(home, exist_ok=True)
    with lock_directory(home) as ours:
        pid = 0 if ours else int(read(f"{home}/starting") or 0)
    if pid:
        print("A start of this team is under way: ending it first.", flush=True)
        tell_to_end(pid)  # it finishes with the agent it is at, and records that it was cut short
    with lock_directory(home, wait=True):
        yield


def stop(repo):
    team = team_of(repo, moved=True)  # the pilot and the agents in the worktrees still run
    name = os.path.basename(team.repo)
    stop_pilot(name)
    with no_start(f"{TEAM_HOME}/{name}"):
        dirs = checkouts(team)
        for d in dirs:
            runner("stop", d)
        for d in running(team.repo).values():
            if d not in dirs:
                runner("stop", d)
    end_terminal("auto-team-view-" + safe(name))
```

```python
def tell_to_end(pid):
    """TERM, if it is still there."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
```

`test_a_goal_that_cannot_be_written_is_not_one_that_cannot_be_read` then names `starting` in the system's error, the first file that a start writes, and makes the directory writable again before its second half.

- [ ] **Step 3: Documentation,** in plain words:
  - `docs/autopilot.md`: at the cap the autopilot says so once and waits; `stop` during a start; the handover stops every agent of the team.
  - `docs/development.md`: `auto-plan.sh`, `autoteam/` and `team-backlog.py` in the table of files; `goals.py` also has what the architect is told, `planner.py` the planner's prompt.
  - `docs/teams.md`: `stop` next to `start`.
  - The description at the top of `auto-team.sh`, where it says how the autopilot ends. `T help` prints it: its scenario is `meant` for that reason, and the diff is read.
  - The spec's status, and its table of modules: `planner.py`, `batch.py`, `architect.py`.
- [ ] **Step 4: Prove the whole step:** the whole suite with `OLD_TEAM=/tmp/ao-step3/auto-team.sh`; the whole comparison; `tests.test_pilot tests.test_plan tests.test_handoff` on Python 3.10 and 3.14; `tests/bench.py team` for old and new. Expected: OK, 0 differ, and no more than a tenth slower.
- [ ] **Step 5: Commit** `fix(team): stop ends a start that is under way`

---

## Putting it on the live copy

Steps 2 and 3 went live on dev-box on 29 December, after a real cycle on step 1. Since then the live copy is on the branch `live/step-3`: `1aa3e0c` (steps 2 and 3) and one commit more, `d65a7c7`, which is `2b3e973` on this step's branch. That commit is what the live copy must be at before this step, and what going back leads to. Neither `a4af9d8` nor `1aa3e0c` will do: with those a tmux server without a session counts as an agent, and a team of 20 is refused.

Only after a real cycle has run on steps 2 and 3, and with the operator's word, while the team neither lands nor plans and no `start` is under way. The way is that of step 3's plan, with these differences:

1. Before anything else: `git rev-parse --short HEAD` in the live copy says `d65a7c7`, and `git status --porcelain -uno` nothing.
2. Whether a planner runs is seen with two patterns, each time it is asked, also before going back: `pgrep -f '[a]uto-plan\.sh'` for the old one, and `pgrep -f '[a]utoteam __plan'` for the new one, whose `auto-plan.sh` becomes python3 as soon as it starts.
3. `team-backlog.py`, `team-state.py` and `auto-omp.sh` don't change in this step.
4. `autoteam/` first, swapped in one step; keep the old directory for going back.
5. Then `auto-plan.sh` and `auto-team.sh`, each renamed into place and never written in place: a running autopilot and `auto-claude` read these files as they go.
6. Before the autopilot of any real team is restarted: `stop` during the autopilot's own start, once, with a throwaway team under the real systemd. The tests have only a stand-in for it. See below.
7. Restart the autopilot of each running team, never while it plans: `systemctl --user restart auto-team-pilot@<repo>`. An old one runs on correctly, but in bash.
8. Look at `pilot.log` and `systemctl --user status auto-team-pilot@<repo>` after three minutes: it is up, and has nothing to say.

The throwaway team of 6: a new repository with a name that no other team has, three agents (an integrator, a builder, a gatekeeper), and on `main` a `docs/goals/cycle-1` with a `GOAL.md` and one well-formed item. The agent budget has to have room for it.

```bash
L=/work/src/Auto-OMP; R=~/throwaway-stop; H=~/.omp/auto-team/throwaway-stop
"$L/auto-team.sh" start "$R" @"$R/docs/goals/cycle-1/GOAL.md" @"$R.roster"     # the autopilot is on
printf '%s\n' "$R/docs/goals/cycle-1/GOAL.md" 'FAIL x' >"$H/plan-failed"       # a plan that has been repaired: the next pass starts the team on it
until [[ -e $H/starting ]]; do sleep 0.1; done; sleep 3                       # up to two minutes
time "$L/auto-team.sh" stop "$R"
```

What it must show:

- `stop` ends by itself, in less than its 30 seconds, and names no process that is still there.
- `systemctl --user list-units --all 'auto-omp@omp-throwaway-stop*' 'auto-team-pilot@throwaway-stop*'` names no active unit, also a minute later, when systemd would have started the autopilot again.
- `$H/starting` is gone. If the start was cut short, `$H/start-failed` ends on `(status 143)`; if there is no such file, the start was still at its checks or had just got through: try again with a longer or a shorter `sleep`.
- `start` with the same arguments brings all three agents up, and `stop` ends them.

Then remove the repository, its worktrees, `$H` and `$H.team`. If one of these fails, go back before a real team's autopilot runs the new code.

What proves the step: one cycle that ends, is planned and starts by itself. Until then keep the old files.

Going back: `auto-team.sh` and `auto-plan.sh` of `d65a7c7` first, then `autoteam/` swapped back, then restart the autopilots. All files are the same, so a cycle that is under way goes on.
