# Teams on Windows, Step 6, Part 1: The Agents' Commands, Landing, Start and Stop

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On Windows a team can be started and stopped, and its agents can claim, submit, review and land. On Linux nothing changes.

**Architecture:** `autoteam/system/windows.py` offers what `system/linux.py` offers. Where Linux has signals, sessions and systemd scopes it has named events and job objects. The rest of the package stops naming Linux programs itself and asks `system` for them. `auto-omp.ps1` learns the two things that only a team needs: asking for each session's model, and starting a fresh session. `auto-team.ps1` is the command for people; agents call `python <Auto-OMP>/autoteam`.

**Tech Stack:** Python 3.10+ standard library (`ctypes`, `msvcrt`), PowerShell 7.4+, psmux 3.4.0, Git for Windows, Task Scheduler; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 6 of its table, "What is different on Windows")

## Step 6 comes in three parts

It is as big as two of the steps before, so it is three pull requests. Each leaves a working program.

| Part | What works on Windows after it | Proven by |
| --- | --- | --- |
| 1, this plan | the agents' commands, `heavy`, landing, `add`, `wontfix`, `land-commit`, `start`, `stop`, `resume`, `cancel`, `retry`, `route`, `budget` | the shared tests on Windows, `tests/windows` |
| 2 | the autopilot, the architect and its handoff, the planner, all of `doctor`; the agents' texts name the team's own gate and nothing that only Linux has | `test_pilot`, `test_handoff`, `test_plan`, `test_doctor`, `test_lint` on Windows |
| 3 | `status`, `logs`, `report`, `rate`, `attach`, the live view; `docs/windows.md` for teams | `test_status`, `test_ui`, then the real team of 4 of the spec's goal 2, on `autoomp-win` |

Until part 3 is done, `docs/windows.md` goes on saying that there are no teams on Windows. Until part 2 is done, a team on Windows is started with `AUTO_TEAM_AUTOPLAN=0`. Without it all agents start, and `start` then ends with an error that says so.

## Global Constraints

- Python standard library only, 3.10 or later. PowerShell 7.4 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats. One is new, on Windows only: `~/.omp/auto-team/<repo>/.lock`, because a directory can't be locked there.
- **On Linux nothing changes:** `tests/compare.py` against `ac77d17` shows no difference, and the whole suite passes.
- Only `autoteam/system/` knows which system it is on. No `os.name`, `sys.platform`, `if WINDOWS` anywhere else in the package. (`tests/` may.)
- Both modules of `system` offer the same names with the same arguments. What a system lacks does nothing there and says so in its docstring.
- Everything a command starts on Windows ends with it: it belongs to a job object that ends its processes when it is closed, also when the program is killed.
- A process number on Windows is no proof of who a process is: it is given again as soon as it is free. A parent counts only if it is older than its child.
- Paths in what the program says, and in commands it hands to a shell, have forward slashes on Windows too: agents run them in a bash.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`).
- Comments say why, in plain words, in the style of the files around them.

**Where tests run.** Linux tests on dev-box only, over ssh, never inside an omp session (`docs/development.md` says why). Windows tests in the desktop session of the VM `autoomp-win`, with ordinary rights: Task Scheduler and psmux behave differently over ssh. Never use `/work/src/Auto-OMP` or a real run of the VM's user. No test may take its fakes off its `PATH`.

**On Windows the fakes are easily lost, and then a real omp starts.** While this was written a test put a folder on its `PATH` with a `:`. Windows took the first two entries for one, found the real `schtasks` and the real `omp.exe`, and a real agent worked in the test's directory for 38 minutes. Since then `tests/harness.py` starts nothing whose `PATH` doesn't have the fakes first (`only_fakes`); keep that. And a program that has a fake is started by its full path (`shutil.which`): given a bare name, Windows looks in System32 before it looks at `PATH`.

## What was found out before this was written

On `autoomp-win` (Windows 11, Python 3.12.10, psmux 3.4.0, omp 19.8.15), 30 December:

| Question | Answer |
| --- | --- |
| Which shell runs an agent's commands? | omp's own bash 5.3, inside `omp.exe`. What it starts has `omp.exe` itself as its parent. Quotes, blanks and backslashes arrive as they were written |
| How do agents call the team's program? | `python <Auto-OMP>/autoteam claim c1-001`. That is the text they get for `T` |
| Does a roster's command line survive the way into Git's bash? | Yes, if the argument has a blank in it. Python puts quotes only around such an argument, and Git's bash takes the quotes in any other for its own: `"$@"` arrived broken. `shell()` therefore puts a blank in front |
| How long does it take to start Git's bash, or to ask psmux something? | 200 ms, 40 ms |
| Can a program be told to end? | Not by a signal. An event with the program's number in its name does it, and a thread that waits for it |
| Can the autopilot run as a task? | Yes: started in 0.2 s, ended in 0.2 s, no window, nothing left (part 2 has the code, it is in the prototype) |

And the faults that the shared tests showed in the prototype, each fixed in the code below:

1. **`T submit` that never ended.** To end its own session an agent's command looks for the omp above it, parent by parent. A process keeps the number of a parent that has long ended, and Windows gives that number to another process: the way up went round for ever. It could also have led to another agent's omp, and ended that session.
2. **`start` on a running team did not know its agents:** the run's settings had the router's command without bash's quoting, and reading them back lost its blanks.
3. **`T queue | head -1`** ended with `[Errno 22]` instead of quietly.
4. **Git's warnings about line ends** stood in the output of landings.
5. **A command in a message** (`git -C ...`) had backslashes, which bash takes away.

**How far the prototype got.** All of the code below ran, on both systems:

| Check | Result |
| --- | --- |
| `tests/windows` on Windows: the runner, and `system/windows.py` alone | 85 tests, OK, 20 of them new |
| `tests/test_claims.py` and `tests/test_lint.py` on Windows, not a line changed | 16 and 17 tests, OK |
| `tests/test_agents.py`, `tests/test_steer.py`, `tests/test_landing.py` on Windows | of 85 tests 30 are of Linux alone; 52 of the other 55 pass, and what fails is in the tests: `>/dev/full`, a file name that Windows does not allow, a session file the test looks for in Linux's place |
| `tests/test_life.py`, `tests/test_habits.py` on Windows | of 59 tests 19 are of Linux alone; 15 of the other 40 pass. The others call `sed`, `flock` or a bash script in omp's place, move a directory that an agent stands in, or read `status`, which is part 3. Task 4 finishes them |
| Four agents that commit, submit, tell and read at once | 800 rounds in 400 s, twice: no error, nothing hung, and all 800 items queued (counted the second time) |
| The whole suite on Linux | 601 tests, OK (1 skipped as before); after the last small changes `test_doctor`, `test_claims` and `test_steer` again, OK |
| `tests/compare.py` on Linux, `ac77d17` against the prototype | 564 steps, 0 differ |

It is a prototype all the same: where it disagrees with Linux and the table of differences doesn't say so, Linux is right.

## Differences from Linux that are meant

| What | Linux | Windows |
| --- | --- | --- |
| A test or build that leaves a process behind (a preview server) | it goes on | it ends with the command |
| A landing that is killed while its gate runs | the gate goes on and holds the landing lock until it ends | the gate ends too, and the lock is free |
| `T heavy` | nice 10, all of them together at most 70% of the machine | low priority, no common limit |
| A time limit (`@gate-timeout`) | TERM, and KILL 30 s later | ended at once |
| `@render` | the page check | `doctor` and `start` refuse the roster and say that Windows has no page check |
| Moving a repository, or removing a worktree, while an agent stands in it | possible | Windows refuses it: stop the team first |
| Files that are handed to a command (`T heavy cat <(...)`) | arrive | not possible |

## Review Focus

1. **Whose session ends.** `T fresh`, `T submit`, a reroute: only the caller's own omp may end, whatever numbers Windows has given again. Tasks 2 and 4.
2. **A program that is killed, not told to end** (Task Manager, a logout, a crash): no lock, no gate and no half-written file may stay in a way that stops the team. Tasks 2 and 4.
3. **Names and places people really have:** a user name with a blank or an umlaut, a project in `C:\Users\Jo Do\my app`, OneDrive, a short name (`RUNNER~1`), another drive. Tasks 2, 3 and 4.
4. **Four agents at the same files at once:** a claim goes to one agent, a message is never lost, although Windows refuses to replace a file that somebody reads. Task 4.
5. **Line ends:** Git for Windows turns them into CRLF in a checkout by default. A backlog, a roster or a goal file with CRLF reads the same, and no commit of the program changes every line of a file. Task 4.

## Files

| File | Job |
| --- | --- |
| `autoteam/system/windows.py` | new: locks, terminals, processes, being told to end, commands with all they start |
| `autoteam/system/limit.py` | new: what `timeout` and `nice` are on Linux, as a program of its own |
| `autoteam/system/linux.py` | what the package named itself until now: how the program and the runner are started, `ancestors`, `begin`, `patiently`, `unread` |
| `autoteam/texts.py` | `SELF` (what is said) and `CALL` (what a shell runs) |
| `auto-omp.ps1` | the router, fresh sessions, Python on the agents' `PATH` |
| `auto-team.ps1` | new: starts the program for people |
| `tests/harness.py` | the tests' environment on both systems |
| `tests/windows/test_system.py` | new: 15 tests of `system/windows.py` alone, 10 s |
| `tests/windows/test_windows_runner.py` | 5 more: the router, a fresh session |
| `tests/windows/test_team.py` | new: what the shared tests that only Linux can run leave open |
| `tests/windows/stress.py` | new: four agents at once, run by hand |
| `.github/workflows/windows.yml` | runs them, and the shared tests that take no more than minutes |

---

### Task 1: One place for what is Linux

**Files:**
- Modify: `autoteam/system/linux.py`, `autoteam/texts.py`, `autoteam/board.py`, `autoteam/life.py`, `autoteam/gates.py`, `autoteam/gitrepo.py`, `autoteam/architect.py`, `autoteam/pilot.py`, `autoteam/planner.py`, `autoteam/doctor.py`, `autoteam/status.py`, `autoteam/steering.py`, `autoteam/view.py`, `autoteam/budget.py`, `autoteam/roster.py`, `autoteam/cli.py`
- Test: none is new. Everything there is must still pass.

**Interfaces, produced in `system` for all later tasks:**

```python
ROOT: str                 # Auto-OMP's directory
PROGRAM: list[str]        # how this program is started, for Popen
TYPED: str                # what agents and the operator are told to run
RUNNER: list[str]         # what starts and stops one agent, for Popen
PYTHON: str               # what runs the team's own scripts
PYTHON3: str              # the name the agents' commands use for it
INSTALL_PYTHON: str       # what doctor says when it is missing
def begin()               # what a command needs first of all
def patiently(do, *args)  # replace, remove or read a file, whoever has it open
def unread(error) -> bool # does it say that nobody reads our output any more
def ancestors(pid)        # (number, name) of what started a process, from the nearest on
# texts.py
SELF = system.TYPED
CALL: str                 # PROGRAM as a shell's words
```

- [ ] **Step 1: `system/linux.py`:**

```diff
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -11,3 +11,24 @@ import time

-from ..texts import SELF
+ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
+PROGRAM = [f"{ROOT}/auto-team.sh"]  # how this program is started
+TYPED = PROGRAM[0]  # what agents and the operator are told to run
+RUNNER = [f"{ROOT}/auto-omp.sh"]  # what starts and stops one agent
+
+PYTHON = PYTHON3 = "python3"  # what runs the team's scripts, and as the agents' commands name it
+PAGE_CHECK = True  # whether team-render.py works here
+INSTALL_PYTHON = "install one there, or link one as ~/.local/bin/python3, where the agents look first"
+
+
+def begin():
+    """What a command needs first of all: nothing here."""
+
+
+def unread(error):
+    """Whether it says that nobody reads the program's output any more: here that ends it by a signal."""
+    return False
+
+
+def patiently(do, *args):
+    """Replace, remove or read a file, whoever has it open."""
+    return do(*args)

@@ -113,2 +134,10 @@ def processes():

+def ancestors(pid):
+    """What started a process, and what started that: (its number, its name) of each, from the nearest on."""
+    while (p := process(pid)) and p[0] > 1:
+        pid = p[0]
+        if p := process(pid):
+            yield pid, p[1]
+
+
 def below(pid):
@@ -416,3 +445,3 @@ def agents_path():
     """The PATH the agents' units run with. agent-budget.sh has it, for bash too."""
-    with open(os.path.join(os.path.dirname(SELF), "agent-budget.sh"), encoding="utf-8") as f:
+    with open(os.path.join(ROOT, "agent-budget.sh"), encoding="utf-8") as f:
         return re.search("^AGENT_PATH='(.*)'$", f.read(), re.M)[1].replace("%h", os.path.expanduser("~"))
```

- [ ] **Step 2: The modules ask `system`:**

```diff
--- a/autoteam/architect.py
+++ b/autoteam/architect.py
@@ -15,3 +15,3 @@ from .roster import TEAM_HOME, Roster, agent_dir, check_roster, read_team, repo_
 from .system import cleaning_up, restart_pilot, stop_pilot
-from .texts import SELF, q
+from .texts import CALL, SELF

@@ -49,3 +49,3 @@ def send_back(top, home):
     write(f"{home}/architect", "working\n")
-    status = restart_pilot(os.path.basename(top), q(SELF))
+    status = restart_pilot(os.path.basename(top), CALL)
     if not status:
@@ -127,3 +127,3 @@ def begin(top, home, brief, spec, hold):
         write(f"{home}/started", f"{int(time.time())}\n")
-        status = restart_pilot(name, q(SELF))
+        status = restart_pilot(name, CALL)
         if status:
--- a/autoteam/board.py
+++ b/autoteam/board.py
@@ -11,3 +11,3 @@ from typing import NamedTuple

-from .system import lock
+from .system import lock, patiently

@@ -25,5 +25,7 @@ def read(path):
     """A file's text, or "" if there is none: another agent may just have removed it."""
-    try:
+    def text():
         with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
             return f.read()
+    try:
+        return patiently(text)
     except FileNotFoundError:
@@ -53,3 +55,3 @@ def drop(path):
     with contextlib.suppress(FileNotFoundError):
-        remove(path)
+        patiently(remove, path)

@@ -103,3 +105,3 @@ class Board:
         write(new, text)
-        os.replace(new, path)
+        patiently(os.replace, new, path)

--- a/autoteam/budget.py
+++ b/autoteam/budget.py
@@ -13,3 +13,3 @@ from .texts import SELF

-FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "auto-omp/budget")
+FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "auto-omp/budget").replace(os.sep, "/")
 CLAUDE_DIR = os.environ.get("AUTO_CLAUDE_STATE_DIR") or os.path.join(
--- a/autoteam/cli.py
+++ b/autoteam/cli.py
@@ -32,2 +32,3 @@ from .pilot import pilot  # noqa: E402
 from .planner import planner  # noqa: E402
+from .system import begin, unread  # noqa: E402
 from .texts import SELF  # noqa: E402
@@ -105,2 +106,3 @@ def main():
         s.reconfigure(encoding="utf-8", errors="surrogateescape")
+    begin()
     # As in a shell: a reader that stops early (| head), or Ctrl-C, ends the program without a word.
@@ -124,2 +126,4 @@ def main():
     except (Stop, OSError) as e:  # OSError: a full disk, a directory that may not be written to
+        if unread(e):
+            os._exit(141)
         with contextlib.suppress(OSError):  # stdout itself may be what failed
--- a/autoteam/doctor.py
+++ b/autoteam/doctor.py
@@ -14,7 +14,7 @@ from .gitrepo import Stop, backlog_ref, git, here, push_error
 from .roster import SPACE, TEAM_HOME, Roster, Team, check_roster, load_team, repo_root, team_file
-from .system import agents_path, cleaning_up, gently, held_back, limited, output_of, run_apart, shell, timed_out, within
-from .texts import SELF, q
+from .system import INSTALL_PYTHON, PAGE_CHECK, PYTHON, PYTHON3, agents_path, cleaning_up, gently, held_back, limited, output_of, run_apart, shell, timed_out, within
+from .texts import ROOT, SELF, q

 USAGE = "doctor <repo> [@roster-file] [--gate | --handoff]"
-SCRIPTS = os.path.dirname(SELF)
+SCRIPTS = ROOT

@@ -100,3 +100,5 @@ def checks(repo, roster, mode, report):
                 report.say("FAIL", f"tools: '{tool}' (@needs in the roster) is not on PATH; install it before the start, or every agent that misses it installs its own")
-        if r.value("render"):
+        if r.value("render") and not PAGE_CHECK:
+            report.say("FAIL", "page check: there is none on this system, so nothing would ever land; take the @render lines out of the roster")
+        elif r.value("render"):
             check_render(r, report)
@@ -112,3 +114,3 @@ def printed(argv, **options):
     status, out = output_of(argv, **options)
-    return status, out.decode("utf-8", "surrogateescape").rstrip("\n")
+    return status, out.decode("utf-8", "surrogateescape").replace("\r\n", "\n").rstrip("\n")

@@ -165,3 +167,3 @@ def backlog_tool(verb, file, name, size, strict, roster):
     on the file, it is a finding and not the end of this program."""
-    r = subprocess.run(["python3", "-B", f"{SCRIPTS}/team-backlog.py", verb, name, str(size), str(int(strict)),
+    r = subprocess.run([PYTHON, "-B", f"{SCRIPTS}/team-backlog.py", verb, name, str(size), str(int(strict)),
                         *(f"{a.name}:{a.kind}:{a.lanes}" for a in roster.agents)], stdin=file, stdout=subprocess.PIPE)
@@ -226,4 +228,4 @@ def check_python(report):
     path = agents_path()
-    fix = "the team's commands need 3.10 or later; install one there, or link one as ~/.local/bin/python3, where the agents look first"
-    own = shutil.which("python3", path=path)
+    fix = f"the team's commands need 3.10 or later; {INSTALL_PYTHON}"
+    own = shutil.which(PYTHON3, path=path)
     if not own:
@@ -232,6 +234,6 @@ def check_python(report):
     # Through a shell, which has a status for a python3 that cannot be started at all.
-    status, version = printed(["bash", "-c", 'PATH=$1 exec "$0" -c "$2"', own, path,
+    status, version = printed([*shell('PATH=$1 exec "$0" -c "$2"'), own, path,
                                'import sys; print("%d.%d.%d" % tuple(sys.version_info[:3])); sys.exit(sys.version_info < (3, 10))'], stderr=subprocess.DEVNULL)
     if not status:
-        report.say("ok", f"python: the agents' python3 is {version} ({own})")
+        report.say("ok", f"python: the agents' {PYTHON3} is {version} ({own})")
     elif version:
--- a/autoteam/gates.py
+++ b/autoteam/gates.py
@@ -16,4 +16,4 @@ from .board import clear, drop, read, write
 from .gitrepo import Stop, git, land_from, push_error, short
-from .system import limited, shell
-from .texts import SELF, q, some_of
+from .system import PROGRAM, limited, shell
+from .texts import q, some_of

@@ -151,3 +151,3 @@ def fast_gate(team, log, run):
         with open(log, "ab") as out:
-            if not run([SELF, "heavy", *limited(team.gate_timeout, shell(team.fast_gate))], stdout=out, stderr=out):
+            if not run([*PROGRAM, "heavy", *limited(team.gate_timeout, shell(team.fast_gate))], stdout=out, stderr=out):
                 return 0
@@ -184,3 +184,3 @@ def render_check(team, directory, log, name, run):
     with open(log, "ab") as out:
-        rc = run([SELF, "heavy", *limited(team.gate_timeout, ["bash", "-c", KEEP_STATUS, "_", team.render, status])],
+        rc = run([*PROGRAM, "heavy", *limited(team.gate_timeout, ["bash", "-c", KEEP_STATUS, "_", team.render, status])],
                  stdout=out, stderr=out, env={**os.environ, "AUTO_TEAM_SHOTS": shots})
@@ -280,3 +280,3 @@ def put_aside(log):
           f"{some_of([q(name) for name in names])}. It is in {f}, as a change to {short('HEAD')}. If you changed nothing there yourself, "
-          f"leave it. To get it back once the landing has ended: git -C {q(os.getcwd())} apply --whitespace=nowarn {q(f)}")
+          f"leave it. To get it back once the landing has ended: git -C {q(os.getcwd().replace(os.sep, '/'))} apply --whitespace=nowarn {q(f)}")

--- a/autoteam/gitrepo.py
+++ b/autoteam/gitrepo.py
@@ -11,3 +11,3 @@ from .board import drop, read, write
 from .system import as_shell, held_back, limited
-from .texts import SELF, q
+from .texts import CALL

@@ -139,3 +139,3 @@ def install_batch_guard():
         if not os.path.exists(f) or "auto-team batch guard" in read(f):
-            write(f, f"#!/bin/sh\n# auto-team batch guard: no new items into an over-cap team/batch\nexec {q(SELF)} __batch-guard\n")
+            write(f, f"#!/bin/sh\n# auto-team batch guard: no new items into an over-cap team/batch\nexec {CALL} __batch-guard\n")
             os.chmod(f, os.stat(f).st_mode | 0o111)
--- a/autoteam/life.py
+++ b/autoteam/life.py
@@ -16,7 +16,7 @@ from .goals import goal, watchdog
 from .roster import RUNS_DIR, TEAM_HOME, Roster, agent_dir, check_roster, gen_roster, read_team, repo_root, route, run_name, safe, save_team, team_file, team_of
-from .system import (arguments, as_shell, cap_heavy_commands, cleaning_up, end_later, end_terminal, held_back, lock_directory, process, say_anyway,
+from .system import (RUNNER, ancestors, arguments, as_shell, cap_heavy_commands, cleaning_up, end_later, end_terminal, held_back, lock_directory, patiently, say_anyway,
                      start_pilot, stop_pilot, tell_to_end, terminal_alive, try_lock, working_directory)
-from .texts import SELF, q
+from .texts import CALL, SELF, q

-OMP = os.path.join(os.path.dirname(SELF), "auto-omp.sh")
+OMP = RUNNER[-1]
 UNDER_WAY = "another start of this team is under way; try again when it has finished"
@@ -32,9 +32,3 @@ def session_pid():
     """The calling session's process: the topmost omp above this one (omp's helpers are called omp too)."""
-    top, pid = None, os.getppid()
-    while pid > 1 and (p := process(pid)):
-        parent, name = p
-        if name == "omp":
-            top = pid
-        pid = parent
-    return top
+    return next((pid for pid, name in reversed([*ancestors(os.getpid())]) if name == "omp"), None)

@@ -109,3 +103,3 @@ def runner(verb, directory, *args, **options):
     with held_back():
-        return subprocess.run([OMP, verb, directory, *args], **options)
+        return subprocess.run([*RUNNER, verb, directory, *args], **options)

@@ -117,2 +111,7 @@ def is_up(run):

+def asked(run):
+    """Whom a run asks for the model of each session, "" if nobody."""
+    return (read_team(f"{run}.env") or {}).get("ROUTER", "")
+
+
 def running(repo):
@@ -129,3 +128,3 @@ def running(repo):
         directory = read(f"{run}.dir").rstrip("\n")
-        asks = (read_team(f"{run}.env") or {}).get("ROUTER", "")
+        asks = asked(run)
         ours = " __route " in asks if os.path.realpath(directory) in trees else f" __route {q(repo)} " in asks and not os.path.exists(directory)
@@ -246,3 +245,3 @@ def run_settings(team, habits, who, **more):
     return {**os.environ, "AUTO_OMP_REMIND": habits.card, "AUTO_OMP_REMIND_EVERY": habits.every, "AUTO_OMP_LOOKUPS": habits.lookups,
-            "AUTO_OMP_ROUTER": " ".join(map(q, (SELF, "__route", team.repo, who))) + " ", **more}
+            "AUTO_OMP_ROUTER": f"{CALL} __route {q(team.repo)} {who} ", **more}

@@ -313,4 +312,4 @@ def start_locked(top, home, project, spec):
                 with held_back():
-                    os.replace(new, f"{home}/roster")
-                    os.replace(new_goal, f"{home}/goal.md")
+                    patiently(os.replace, new, f"{home}/roster")
+                    patiently(os.replace, new_goal, f"{home}/goal.md")
                     write(failed, command)
@@ -331,3 +330,3 @@ def start_locked(top, home, project, spec):
                 begun = False
-                refused = settings["AUTOPLAN"] == "1" and start_pilot(name, q(SELF))
+                refused = settings["AUTOPLAN"] == "1" and start_pilot(name, CALL)
             if refused:
@@ -493,3 +492,3 @@ def resume_locked(team, name, home, architect):
         with held_back():
-            status = start_pilot(name, q(SELF))
+            status = start_pilot(name, CALL)
         if status:
@@ -605,3 +604,3 @@ def show_route(repo, *change):
         write(f"{f}.tmp", "".join(line + "\n" for line in lines))
-        os.replace(f"{f}.tmp", f)
+        patiently(os.replace, f"{f}.tmp", f)
         print(f"{a.name}: {to}, from its next session")
@@ -630,3 +629,3 @@ def write_advisors(team, home):
         write(f"{f}.tmp", watchdog(team, a.kind, f"{home}/{a.id}.md"))
-        os.replace(f"{f}.tmp", f)
+        patiently(os.replace, f"{f}.tmp", f)

--- a/autoteam/pilot.py
+++ b/autoteam/pilot.py
@@ -18,3 +18,3 @@ from .planner import FORMAT, PLAN
 from .roster import TEAM_HOME, agent_dir, load_team, read_team, settings_of, team_file
-from .system import lock_directory, output_of, stop_pilot
+from .system import PROGRAM, lock_directory, output_of, stop_pilot
 from .texts import SELF, duration
@@ -200,3 +200,3 @@ class Pilot:
         while True:
-            status, out = output_of([SELF, "start", repo, f"@{goal}", f"@{self.team.roster.path}"], stderr=subprocess.STDOUT,
+            status, out = output_of([*PROGRAM, "start", repo, f"@{goal}", f"@{self.team.roster.path}"], stderr=subprocess.STDOUT,
                                     env={**os.environ, "AUTO_TEAM_PREFLIGHT": "0"})
@@ -421,3 +421,3 @@ class Pilot:
             self.note(f"the architect's goal is complete; running the checks ('{SELF} doctor {repo} --handoff')")
-        status, out = output_of([SELF, "doctor", repo, f"@{self.team.roster.path}", "--handoff"], stderr=subprocess.STDOUT)
+        status, out = output_of([*PROGRAM, "doctor", repo, f"@{self.team.roster.path}", "--handoff"], stderr=subprocess.STDOUT)
         said = out.decode("utf-8", "surrogateescape").rstrip("\n")
--- a/autoteam/planner.py
+++ b/autoteam/planner.py
@@ -11,5 +11,5 @@ from .roster import TEAM_HOME, Roster, repo_root, route
 from .system import cleaning_up, run_apart, within
-from .texts import SELF, in_order
+from .texts import ROOT, SELF, in_order

-PLAN = os.path.join(os.path.dirname(SELF), "auto-plan.sh")
+PLAN = f"{ROOT}/auto-plan.sh"
 FORMAT = 3  # the status for a plan that is still not in the team's format after its one repair
--- a/autoteam/roster.py
+++ b/autoteam/roster.py
@@ -13,4 +13,4 @@ from .texts import q
 route = importlib.import_module("team-route")  # no name an import statement takes
-TEAM_HOME = os.environ.get("AUTO_TEAM_HOME") or os.path.expanduser("~/.omp/auto-team")
-RUNS_DIR = os.environ.get("AUTO_OMP_LOG_DIR") or os.path.expanduser("~/.omp/auto-omp")
+TEAM_HOME = os.environ.get("AUTO_TEAM_HOME") or os.path.expanduser("~").replace(os.sep, "/") + "/.omp/auto-team"
+RUNS_DIR = os.environ.get("AUTO_OMP_LOG_DIR") or os.path.expanduser("~").replace(os.sep, "/") + "/.omp/auto-omp"
 SPACE = " \t\n\v\f\r\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2008\u2009\u200a\u2028\u2029\u205f\u3000"  # bash's [[:space:]]: no-break ones stay
--- a/autoteam/status.py
+++ b/autoteam/status.py
@@ -14,5 +14,5 @@ from .budget import live_runs, setting
 from .gitrepo import Stop, git, here, newest_cycle
-from .life import OMP, find_agent, is_up
+from .life import find_agent, is_up
 from .roster import RUNS_DIR, TEAM_HOME, agent_dir, recorded, repo_root, run_name
-from .system import become, pilot_state
+from .system import RUNNER, become, pilot_state
 from .texts import SELF, duration, in_order
@@ -142,3 +142,3 @@ def attach(repo, who="tester"):
     top, _, roster = known(repo)
-    become([OMP, "attach", agent_dir(top, find_agent(roster, who or "tester").id)])
+    become([*RUNNER, "attach", agent_dir(top, find_agent(roster, who or "tester").id)])

--- a/autoteam/steering.py
+++ b/autoteam/steering.py
@@ -12,5 +12,4 @@ from .gates import forget_records, gate_and_check, landing_log, pictures, tail
 from .gitrepo import Stop, backlog_ref, check_no_main_checkout, commit_backlog, git, main_now, move_main, push_main, short, valid_item
-from .life import OMP
 from .roster import RUNS_DIR, agent_dir, run_name, safe, team_of
-from .system import cleaning_up, held_back, in_a_run, lock, run_apart
+from .system import RUNNER, cleaning_up, held_back, in_a_run, lock, run_apart
 from .texts import SELF
@@ -76,3 +75,3 @@ def warn_at_the_end(team, ids, path):
     """Say so if the cycle is ending: what was added will most likely not be built in it."""
-    if subprocess.run([OMP, "goal-state", team.repo], stdout=subprocess.PIPE).stdout.strip() != b"complete":
+    if subprocess.run([*RUNNER, "goal-state", team.repo], stdout=subprocess.PIPE).stdout.strip() != b"complete":
         return
@@ -154,3 +153,3 @@ def land_commit(repo, *args):
                 # Beside the repo like the agents' worktrees; the dot keeps it apart from any agent's name.
-                checkout = tempfile.mkdtemp(prefix=os.path.basename(team.repo) + "-land.", dir=os.path.dirname(team.repo))
+                checkout = tempfile.mkdtemp(prefix=os.path.basename(team.repo) + "-land.", dir=os.path.dirname(team.repo)).replace(os.sep, "/")
             return land_in(checkout, team, name, rev, base, log, gate)
--- a/autoteam/texts.py
+++ b/autoteam/texts.py
@@ -3,6 +3,6 @@ import contextlib
 import locale
-import os
 import re

-SELF = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auto-team.sh")  # what they are told to run
+from .system import PROGRAM, ROOT, TYPED as SELF  # noqa: F401  SELF: what they are told to run
+
 ODD = r"[\x00-\x1f\x7f\udc80-\udcff]"  # what bash only writes as $'...'
@@ -21,2 +21,5 @@ def q(s):

+CALL = " ".join(map(q, PROGRAM))  # the program in a command line that a shell runs
+
+
 def quoted(s):
--- a/autoteam/view.py
+++ b/autoteam/view.py
@@ -16,3 +16,3 @@ from .status import followed, known, state
 from .system import arguments, become, cleaning_up, end_terminal, lock, outlive_readers, processes, tell_to_end, tmux
-from .texts import SELF, q
+from .texts import CALL, PROGRAM, ROOT, SELF, q

@@ -20,3 +20,3 @@ grid = importlib.import_module("team-grid")
 MOST = 32  # tiles on one page of the grid; the usage of view in cli.py says it too
-UI = os.path.join(os.path.dirname(SELF), "team-ui.py")
+UI = f"{ROOT}/team-ui.py"
 BASE = "#[bg=colour236 fg=colour250]"
@@ -64,3 +64,3 @@ def updaters(repo, v):
 def start_updater(repo, v):
-    tell(v, "run-shell", "-b", esc(words(SELF, "__names", repo, v)) + " >/dev/null 2>&1")
+    tell(v, "run-shell", "-b", esc(words(*PROGRAM, "__names", repo, v)) + " >/dev/null 2>&1")

@@ -88,3 +88,3 @@ def build(repo, v, ids):
     drop(snapshot)  # the updater writes the first snapshot: don't show an old one or take two
-    overview = words("python3", "-B", UI, snapshot, SELF, repo, v)
+    overview = words("python3", "-B", UI, snapshot, PROGRAM[-1], repo, v)
     size = shutil.get_terminal_size()
@@ -97,3 +97,3 @@ def build(repo, v, ids):
     tell(v, "set", "-g", "@overview", overview, ";", "set", "-w", "-t", "view:=overview", "remain-on-exit", "on")
-    me = f"{q(SELF)} __ui {q(repo)} {v}"
+    me = f"{CALL} __ui {q(repo)} {v}"

@@ -332,3 +332,3 @@ class View:
             a = find_agent(self.roster, arg)
-            self.window(f"logs-{a.name}", words(SELF, "logs", self.repo, a.id, "--follow"))
+            self.window(f"logs-{a.name}", words(*PROGRAM, "logs", self.repo, a.id, "--follow"))
         elif act == "detach":
```

- [ ] **Step 3: Run on Linux.** The whole suite with `OLD_TEAM=/tmp/ao-step4/auto-team.sh`, and `tests/compare.py /tmp/ao-step5` (a checkout of `ac77d17`). Expected: OK, and 0 differ, none of them meant either.
- [ ] **Step 4: Commit** `refactor(team): only system/ knows what the program, the runner and python are called`

---

### Task 2: `system/windows.py`

**Files:**
- Create: `autoteam/system/windows.py`, `autoteam/system/limit.py`, `tests/windows/test_system.py`

**Interfaces:**
- Consumes: nothing of the package
- Produces: every name of task 1 and every other that the package imports from `system`, as `linux.py` has them. `start_pilot` and `restart_pilot` end the program with an error, `stop_pilot` does nothing, `pilot_state` returns `""`: part 2 replaces them.

- [ ] **Step 1: Write `tests/windows/test_system.py`.** Run it in the VM. Expected: it cannot import `autoteam.system.windows`.

```python
"""autoteam/system/windows.py on its own: locks, commands that end with all they started, being told to end, processes."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
if os.name == "nt":
    from autoteam import system


def python(code, *args, **options):
    """A program of its own that has the module as `system`."""
    head = f"import os, sys, time\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\n"
    return subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", head + code, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **options)


@unittest.skipUnless(os.name == "nt", "Windows only")
class System(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = d.name.replace("\\", "/")

    def until(self, condition, what, most=15):
        end = time.time() + most
        while not condition():
            self.assertLess(time.time(), end, f"waited for {what}")
            time.sleep(0.05)

    def read(self, path):
        try:
            with open(path) as f:
                return f.read()
        except OSError:  # not there yet, or just being written
            return ""

    def gone(self, pid):
        return pid not in system.processes()

    def pid_in(self, name):
        path = f"{self.dir}/{name}"
        self.until(lambda: self.read(path).strip(), f"{name} to be written")
        return int(self.read(path))

    # ---- locks ----
    def test_a_lock_keeps_others_out_and_ends_with_its_holder(self):
        path = f"{self.dir}/lock"
        p = python("with system.lock(sys.argv[1]):\n    print('has it', flush=True)\n    time.sleep(60)", path)
        self.assertEqual(p.stdout.readline(), "has it\n")
        self.assertIsNone(system.try_lock(path))
        with open(path) as f:  # it can be read all the same
            self.assertEqual(f.read(), "")
        p.kill()
        p.communicate()
        with system.lock(path):
            pass

    def test_who_waits_for_a_lock_says_so_and_gets_it(self):
        path = f"{self.dir}/lock"
        with system.lock(path):
            p = python("with system.lock(sys.argv[1], 'waiting'):\n    print('has it')", path)
            self.assertEqual(p.stdout.readline(), "waiting\n")
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(1)
        self.assertEqual(p.communicate(timeout=10)[0], "has it\n")

    def test_a_directory_is_one_s_own(self):
        with system.lock_directory(self.dir) as ours:
            self.assertTrue(ours)
            p = python("with system.lock_directory(sys.argv[1]) as ours:\n    print(ours)", self.dir)
            self.assertEqual(p.communicate(timeout=10)[0], "False\n")
        with system.lock_directory(self.dir) as ours:
            self.assertTrue(ours)

    def test_a_file_that_somebody_reads_is_replaced_when_he_is_done(self):
        for name in "old", "new":
            with open(f"{self.dir}/{name}", "w") as f:
                f.write(name)
        p = python("with open(sys.argv[1]):\n    print('reads', flush=True)\n    time.sleep(0.5)", f"{self.dir}/old")
        self.addCleanup(p.communicate)
        p.stdout.readline()
        with self.assertRaises(PermissionError):
            os.replace(f"{self.dir}/new", f"{self.dir}/old")
        system.patiently(os.replace, f"{self.dir}/new", f"{self.dir}/old")
        self.assertEqual(self.read(f"{self.dir}/old"), "new")

    # ---- commands ----
    def test_a_command_arrives_in_bash_as_it_was_written(self):
        for command, said in (('printf "[%s]" "a b" \'c"d\' "e\\\\f"', '[a b][c"d][e\\f]'), ('"echo"', "\n"), ("x='1 2'\necho $x | sed s/1/9/", "9 2\n"), ("exit 7", "")):
            with self.subTest(command):
                status, out = system.output_of(system.shell(command))
                self.assertEqual((status, out.decode()), (7 if command == "exit 7" else 0, said))

    def test_what_windows_cannot_start_goes_through_bash_with_its_arguments(self):
        with open(f"{self.dir}/said.sh", "w", newline="\n") as f:
            f.write('#!/bin/sh\nprintf "[%s]" "$@"\n')
        status, out = system.output_of(system.program([f"{self.dir}/said.sh", "a b", 'c"d', "e\\", "$HOME", "*"]))
        self.assertEqual((status, out.decode()), (0, '[a b][c"d][e\\][$HOME][*]'))

    def test_nothing_that_a_command_started_stays_behind(self):
        leave = f"trap '' TERM; sleep 60 & cat /proc/$!/winpid >{self.dir}/left; exit 3"
        self.assertEqual(system.run_through(system.shell(leave)), 3)
        left = self.pid_in("left")
        self.until(lambda: self.gone(left), "the sleep to end")

    def test_a_command_ends_with_the_program_that_runs_it(self):
        gate = f"cat /proc/$$/winpid >{self.dir}/gate; exec sleep 60"
        p = python("with open(sys.argv[1] + '/lock', 'a') as f:\n    system.run_holding(f, system.shell(sys.argv[2]))", self.dir, gate)
        gate = self.pid_in("gate")
        p.kill()
        p.communicate()
        self.until(lambda: self.gone(gate), "the gate to end")

    def test_a_time_limit_and_the_status_it_leaves(self):
        began = time.monotonic()
        status = system.run_apart(system.within(1, system.shell(f"cat /proc/$$/winpid >{self.dir}/slow; exec sleep 60")))
        self.assertTrue(system.timed_out(status), status)
        self.assertLess(time.monotonic() - began, 15)
        slow = self.pid_in("slow")
        self.until(lambda: self.gone(slow), "the command to end")
        self.assertEqual(system.run_apart(system.within(30, system.shell("exit 5"))), 5)
        self.assertEqual(system.limited(0, ["x"]), ["x"])
        self.assertEqual(system.run_apart(system.gently(system.shell("exit 6"))), 6)

    # ---- being told to end ----
    CLEAN = "system.begin()\nwith system.cleaning_up(lambda: print('cleaned', flush=True)):\n    print('up', flush=True)\n"

    def test_a_program_that_is_told_to_end_cleans_up_and_takes_its_command_along(self):
        p = python(self.CLEAN + "    system.run_apart(system.shell(sys.argv[1]))", f"cat /proc/$$/winpid >{self.dir}/gate; exec sleep 60")
        self.assertEqual(p.stdout.readline(), "up\n")
        gate = self.pid_in("gate")
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("cleaned\n", 143))
        self.until(lambda: self.gone(gate), "the gate to end")

    def test_it_is_told_only_when_it_can_hear(self):
        p = python(self.CLEAN + "    with system.held_back():\n        system.output_of([sys.executable, '-c', 'import time; time.sleep(2)'])\n        print('through', flush=True)\n    print('never')")
        self.assertEqual(p.stdout.readline(), "up\n")
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("through\ncleaned\n", 143))

    def test_one_that_cleans_nothing_up_ends_at_once(self):
        for code in "system.begin()\nprint('up', flush=True)\ntime.sleep(60)", "print('up', flush=True)\ntime.sleep(60)":  # the second does not listen
            p = python(code)
            self.assertEqual(p.stdout.readline(), "up\n")
            system.tell_to_end(p.pid)
            self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("", 143))

    def test_a_process_is_ended_later_and_nobody_waits_for_that(self):
        p = python("time.sleep(60)")
        teller = python(f"system.end_later({p.pid}, 1)")
        began = time.monotonic()
        teller.communicate(timeout=10)
        self.assertLess(time.monotonic() - began, 5)
        p.communicate(timeout=15)

    # ---- processes ----
    def test_what_is_known_of_a_process(self):
        os.makedirs(f"{self.dir}/a b/\u00fc")
        p = python("print('up', flush=True)\ntime.sleep(60)", "one two", 'th"ree', cwd=f"{self.dir}/a b/\u00fc")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        p.stdout.readline()
        self.assertEqual(system.process(p.pid), (os.getpid(), "python"))
        self.assertEqual(system.arguments(p.pid)[-2:], ["one two", 'th"ree'])
        self.assertEqual(os.path.realpath(system.working_directory(p.pid)), os.path.realpath(f"{self.dir}/a b/\u00fc"))
        self.assertEqual((system.process(4_000_000_000), system.arguments(4_000_000_000), system.working_directory(4_000_000_000)), (None, [], ""))
        self.assertIn(("python", system.arguments(p.pid)), list(system.below(os.getpid())))

    def test_a_number_that_another_process_has_now_is_no_parent(self):
        """Windows gives a number again as soon as it is free, and who has a parent keeps its number: this went round for ever."""
        import autoteam.system.windows as windows
        every, began = windows.processes, windows.created
        self.addCleanup(lambda: vars(windows).update(processes=every, created=began))
        windows.processes = lambda: {10: (20, "python"), 20: (30, "bash"), 30: (10, "omp")}
        windows.created = {10: 300, 20: 200, 30: 400}.get
        self.assertEqual(list(windows.ancestors(10)), [(20, "bash")])
        self.assertEqual([name for name, _ in windows.below(30)], [])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Write `autoteam/system/windows.py`.** (The part on the autopilot, from `# ---- the autopilot ----` on, comes with part 2; here only the four functions as said above.)

```python
"""Windows: locks, terminal sessions and processes. What Linux does with signals, sessions and scopes is done here with events
and job objects: everything a command starts belongs to its job, and ends when the job does."""
import _thread
import contextlib
import ctypes
import errno
import functools
import msvcrt
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes as w

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE)).replace("\\", "/")
PYTHON = sys.executable.replace("\\", "/")
PROGRAM = [PYTHON, "-X", "utf8", f"{ROOT}/autoteam"]  # how this program is started
TYPED = f'python "{ROOT}/autoteam"' if " " in ROOT else f"python {ROOT}/autoteam"  # what agents and the operator are told to run
RUNNER = [shutil.which("pwsh") or "pwsh", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", f"{ROOT}/auto-omp.ps1"]  # what starts and stops one agent
PYTHON3 = "python"  # as the agents' commands name it
PAGE_CHECK = False  # whether team-render.py works here
INSTALL_PYTHON = "winget install Python.Python.3.12"
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
for name, result, *takes in (
        ("CreateEventW", w.HANDLE, w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR), ("OpenEventW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR), ("SetEvent", w.BOOL, w.HANDLE),
        ("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD), ("CloseHandle", w.BOOL, w.HANDLE), ("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD),
        ("TerminateProcess", w.BOOL, w.HANDLE, w.UINT), ("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD),
        ("ReadProcessMemory", w.BOOL, w.HANDLE, w.LPCVOID, w.LPVOID, ctypes.c_size_t, w.LPVOID),
        ("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR), ("SetInformationJobObject", w.BOOL, w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD),
        ("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE), ("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT), ("LocalFree", w.HLOCAL, w.HLOCAL),
        ("GetProcessTimes", w.BOOL, w.HANDLE, *[ctypes.POINTER(w.FILETIME)] * 4)):
    getattr(kernel, name).restype, getattr(kernel, name).argtypes = result, takes


def patiently(do, *args):
    """What another program that has the file open keeps Windows from doing, tried again for up to a second: replacing or
    removing a file, and reading one that is just being removed."""
    until = time.monotonic() + 1
    while True:
        try:
            return do(*args)
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.01)


# ---- locks ----
FAR = 1 << 40  # where in a file its lock is: a byte that is locked can't be read, and nobody reads that far


def take(f):
    f.seek(FAR)
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False
    finally:
        f.seek(0, os.SEEK_END)


@contextlib.contextmanager
def lock(path, waiting=""):
    """Hold the lock on a file: it ends with the process, however that ends. waiting is said if somebody else has it."""
    with open(path, "a") as f:
        if not take(f):
            if waiting:
                print(waiting, flush=True)
            while not take(f):
                time.sleep(0.05)
        yield f


def try_lock(path):
    """The open file that holds the lock for as long as it is open, or None if somebody else has the lock."""
    f = open(path, "a")
    if take(f):
        return f
    f.close()
    return None


@contextlib.contextmanager
def lock_directory(path):
    """Hold the lock on a directory, here with a file in it: yields whether it is ours, False if somebody else has it."""
    f = try_lock(os.path.join(path, ".lock"))
    try:
        yield bool(f)
    finally:
        if f:
            f.close()


# ---- terminal sessions ----
ANSWER = 3  # seconds a psmux server has to answer (team-state.py has the same)


@functools.cache
def psmux():
    """Over ssh the folder that winget puts it in is not on PATH."""
    return shutil.which("psmux") or os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\psmux.exe")


def label(server):
    """As auto-omp.ps1 names a run's server: psmux ends every server that begins with <label>__, so there is no __ in one."""
    return re.sub("_(?=_)", "+", server.lower())


def tmux(server, *args, **options):
    """Have a psmux server do something, or say something: subprocess.run's answer, as text."""
    return subprocess.run([psmux(), "-L", label(server), *args], stdout=subprocess.PIPE, encoding="utf-8", errors="surrogateescape",
                          env={**os.environ, "PSMUX_NO_WARM": "1"}, **options)


def terminal_alive(server, session):
    """Whether a psmux server of that name has that session. One that hangs counts as running: it has not said no."""
    try:
        return not tmux(server, "has-session", "-t", session.lower(), stderr=subprocess.DEVNULL, timeout=ANSWER).returncode
    except subprocess.TimeoutExpired:
        return True
    except FileNotFoundError:
        return False


def end_terminal(server):
    """End a psmux server and all that runs in it."""
    with contextlib.suppress(FileNotFoundError):
        tmux(server, "kill-server", stderr=subprocess.DEVNULL)


def in_a_run():
    """Whether an agent is calling: each one runs in a psmux server of its own, which auto-omp.ps1 names after its run."""
    return "/auto-omp-" in os.environ.get("TMUX", "")


# ---- processes ----
class Entry(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD), ("name", w.WCHAR * 260)]


def processes():
    """Every process, as {its number: (its parent, its name without .exe)}."""
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    shot, e, found = kernel.CreateToolhelp32Snapshot(2, 0), Entry(), {}
    e.size = ctypes.sizeof(e)
    more = kernel.Process32FirstW(shot, ctypes.byref(e))
    while more:
        found[e.pid] = e.parent, re.sub(r"\.exe$", "", e.name, flags=re.I)
        more = kernel.Process32NextW(shot, ctypes.byref(e))
    kernel.CloseHandle(shot)
    return found


def process(pid):
    """A process as (its parent, its name), or None once it has gone."""
    return processes().get(pid)


@contextlib.contextmanager
def opened(pid, rights):
    h = kernel.OpenProcess(rights, False, pid)
    try:
        yield h
    finally:
        if h:
            kernel.CloseHandle(h)


def arguments(pid):
    """A process's command line, [] once it has gone or if it is another user's."""
    with opened(pid, 0x1000) as h:  # QUERY_LIMITED_INFORMATION
        size = w.ULONG()
        if not h or ntdll.NtQueryInformationProcess(w.HANDLE(h), 60, None, 0, ctypes.byref(size)) == 0 or not size.value:
            return []
        said = ctypes.create_string_buffer(size.value)
        if ntdll.NtQueryInformationProcess(w.HANDLE(h), 60, said, size, ctypes.byref(size)):
            return []
        length = int.from_bytes(said[:2], "little")  # a UNICODE_STRING, with its text behind it
        line = said[ctypes.sizeof(ctypes.c_void_p) * 2:][:length].decode("utf-16-le", "surrogatepass")
    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.restype, split.argtypes = ctypes.POINTER(w.LPWSTR), [w.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    count = ctypes.c_int()
    parts = split(line, ctypes.byref(count)) if line.strip() else None
    if not parts:
        return []
    try:
        return parts[:count.value]
    finally:
        kernel.LocalFree(ctypes.cast(parts, w.HLOCAL))


def working_directory(pid):
    """Where a process stands, "" if it has gone or is another user's. Windows has no call for it: it is in the process's own memory."""
    with opened(pid, 0x410) as h:  # QUERY_INFORMATION and VM_READ
        def at(address, size):
            data = ctypes.create_string_buffer(size)
            return data.raw if kernel.ReadProcessMemory(h, address, data, size, None) else bytes(size)
        basic = (ctypes.c_void_p * 6)()
        if not h or ntdll.NtQueryInformationProcess(w.HANDLE(h), 0, basic, ctypes.sizeof(basic), None) or not basic[1]:
            return ""
        parameters = int.from_bytes(at(basic[1] + 0x20, 8), "little")
        length, text = int.from_bytes(at(parameters + 0x38, 2), "little"), int.from_bytes(at(parameters + 0x40, 8), "little")
        return at(text, length).decode("utf-16-le", "replace").rstrip("\\").replace("\\", "/") if text else ""


def created(pid):
    """When a process began, 0 if it has gone or can't be asked. Windows gives a number to another process as soon as its own has
    ended, and a process keeps the number of a parent that has long gone: whoever has that number now is the parent only if it is
    the older of the two. Else a way up could lead to another agent's omp, or go round for ever."""
    times = [w.FILETIME() for _ in range(4)]
    with opened(pid, 0x1000) as h:  # QUERY_LIMITED_INFORMATION
        if not h or not kernel.GetProcessTimes(h, *map(ctypes.byref, times)):
            return 0
    return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime


def ancestors(pid):
    """What started a process, and what started that: (its number, its name) of each, from the nearest on."""
    every, began = processes(), created(pid)
    while pid in every and every[pid][0] in every:
        pid = every[pid][0]
        before, began = began, created(pid)
        if not 0 < began <= before:
            return
        yield pid, every[pid][1]


def below(pid):
    """What a process has started, and what that has: (its name, its command line) of each."""
    every, todo = processes(), [pid]
    for parent in todo:
        for child, (of, name) in every.items():
            if of == parent and child not in todo and 0 < created(parent) <= created(child):
                todo.append(child)
                yield name, arguments(child)


def sessions_in(directory):
    """The omp sessions that work in a directory: not omp's helpers, which are called omp too."""
    every = processes()
    for pid, (parent, name) in every.items():
        if name == "omp" and every.get(parent, (0, ""))[1] != "omp" and os.path.normcase(working_directory(pid)) == os.path.normcase(directory):
            yield pid


# ---- being told to end ----
def ending(pid):
    return f"Global\\auto-team-end-{pid}"


def tell_to_end(pid):
    """A program of ours is told by an event (begin), which it heeds as Linux programs do a TERM; any other is ended."""
    event = kernel.OpenEventW(2, False, ending(pid))  # EVENT_MODIFY_STATE
    if event:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
        return
    with opened(pid, 1) as h:  # PROCESS_TERMINATE
        if h:
            kernel.TerminateProcess(h, 143)


def begin():
    """What a command needs first of all: its lines end as on Linux, because agents read them in a bash, and it can be told to end."""
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(newline="\n")
    # Git for Windows turns line ends into CRLF in a checkout and warns of each file that has others: not an error, and no news.
    n = int(os.environ.get("GIT_CONFIG_COUNT") or 0)
    os.environ.update({"GIT_CONFIG_COUNT": str(n + 1), f"GIT_CONFIG_KEY_{n}": "core.safecrlf", f"GIT_CONFIG_VALUE_{n}": "false"})
    event = kernel.CreateEventW(None, True, False, ending(os.getpid()))

    def wait():
        kernel.WaitForSingleObject(event, 0xFFFFFFFF)
        if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
            os._exit(143)
        _thread.interrupt_main(signal.SIGTERM)
    threading.Thread(target=wait, daemon=True).start()


def end_later(pid, seconds):
    """End a process after that time. What waits for it must outlive this program and the agent's shell, and whoever reads
    their output must not wait for it."""
    subprocess.Popen([sys.executable, "-S", "-c", f"import os, time; time.sleep({float(seconds)}); os.kill({pid}, 15)"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


ENDS = (signal.SIGINT, signal.SIGTERM, signal.SIGBREAK)  # what tells a program to end


def heeded():
    """Those that end this program: one that its caller has it ignore stays ignored."""
    return [sig for sig in ENDS if signal.getsignal(sig) is not signal.SIG_IGN]


def ignore_ends():
    """From here on nothing tells this program to end."""
    for sig in ENDS:
        signal.signal(sig, signal.SIG_IGN)


@contextlib.contextmanager
def held_back():
    """What tells this program to end meanwhile is only noted, and does it at the end of this."""
    got, before = [], {sig: signal.getsignal(sig) for sig in heeded()}
    for sig in before:
        signal.signal(sig, lambda s, _: got.append(s))
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)
        if got:
            if before[got[0]] is signal.SIG_DFL:
                os._exit(128 + got[0])
            signal.raise_signal(got[0])


@contextlib.contextmanager
def cleaning_up(clean):
    """Run what follows, then clean(), however that ends. Also when the program is told to end: it then ends with 128 and
    the signal's number, as on Linux, and nothing cuts clean() short."""
    told = []

    def end(sig, _):
        told.append(sig)
        if len(told) == 1:  # a second one has nothing to add
            raise SystemExit(128 + sig)
    for sig in heeded():
        signal.signal(sig, end)
    try:
        try:
            yield
        finally:
            ignore_ends()
    finally:
        clean()


def unread(error):
    """Whether it says that nobody reads the program's output any more. Windows has no signal for it."""
    return isinstance(error, OSError) and error.filename is None and (isinstance(error, BrokenPipeError) or error.errno == errno.EINVAL)


def outlive_readers():
    """Here a pipe that nobody reads any more is always an error to deal with."""


def say_anyway(text):
    """Print a line that may be lost: if nobody reads what the program says any more (| head), that does not end it here."""
    with contextlib.suppress(OSError):
        sys.stdout.flush()
        os.write(sys.stdout.fileno(), f"{text}\n".encode("utf-8", "surrogateescape"))


# ---- commands and all they start ----
class Limits(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sets", ctypes.c_size_t * 2), ("active", w.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


CUT = 0xC000013A  # the status of a program that Ctrl-C ended


def as_shell(status):
    """A status as a shell has it. One of Windows' own for a program that crashed counts as 1, as bash has at most 255."""
    return 130 if status == CUT else status if 0 <= status <= 255 else 1


def program(argv):
    """What Windows can start itself (an .exe, npm.cmd) it does; the rest (a script, a word of bash's) goes through bash."""
    found = shutil.which(argv[0])
    return [found, *argv[1:]] if found and re.search(r"\.(exe|com|cmd|bat)$", found, re.I) else shell(" ".join(map(shlex.quote, argv)))


class Apart:
    """A command with everything it starts, in a job: what is left of it ends with this object, or with this program."""

    def __init__(self, argv, **options):
        self.job, limits = kernel.CreateJobObjectW(None, None), Limits()
        limits.flags = 0x2000  # KILL_ON_JOB_CLOSE
        kernel.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        # It is held until it belongs to the job, or what it starts first would not.
        flags = options.pop("creationflags", 0) | 4  # CREATE_SUSPENDED
        self.child = subprocess.Popen(argv, creationflags=flags, **options)
        kernel.AssignProcessToJobObject(self.job, int(self.child._handle))
        ntdll.NtResumeProcess(w.HANDLE(int(self.child._handle)))

    def wait(self, most=None):
        """Its status, None after so many seconds. In small steps: a wait of Windows' own lets nothing tell this program to end."""
        until = most and time.monotonic() + most
        while True:
            with contextlib.suppress(subprocess.TimeoutExpired):
                return as_shell(self.child.wait(0.2))
            if until and time.monotonic() >= until:
                return None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        kernel.TerminateJobObject(self.job, 1)
        kernel.CloseHandle(self.job)
        self.child.wait()


def run_through(argv):
    """Run a command and end as it ends. Nothing that it started stays behind."""
    with Apart(program(argv), creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS) as command:
        return command.wait()


def run_holding(held, argv, env=None, **options):
    """Run a command under the lock on the open file held. If this program is killed, the command ends with it: so whoever gets the
    lock then finds nothing of it at work."""
    with Apart(argv, env=env, **options) as command:
        return command.wait()


def run_apart(argv, **options):
    """Run a command that ends, with all it started, when this program is told to end."""
    with Apart(argv, stdin=subprocess.DEVNULL, **options) as command:
        return command.wait()


def output_of(argv, **options):
    """Run a command: (its status, what it printed). It ends when this program is told to end."""
    with Apart(argv, stdout=subprocess.PIPE, **options) as command:
        while True:
            with contextlib.suppress(subprocess.TimeoutExpired):
                out = command.child.communicate(timeout=0.2)[0]
                return as_shell(command.child.returncode), out


LIMIT = os.path.join(HERE, "limit.py")


def limited(minutes, argv):
    """A command that is ended after so many minutes; 0 for no limit."""
    return within(minutes * 60, argv) if minutes else argv


def within(seconds, argv):
    """A command that is ended after so many seconds; its status is then 124."""
    return [sys.executable, "-S", LIMIT, str(seconds), *argv]


def run_limited(seconds, *argv):
    """What limit.py does."""
    with Apart(program(argv)) as command:
        status = command.wait(float(seconds))
    return 124 if status is None else status


def timed_out(status):
    return status == 124


def gently(argv):
    """A test or build command that gives way to the agents: T heavy's own (run_through) do."""
    return [sys.executable, "-S", LIMIT, "gently", *argv]


def heavy_command(run, argv):
    """Here a job of its own is enough (run_through): it ends with the agent's terminal."""
    return list(argv)


def cap_heavy_commands():
    """Windows has no common limit for them: they run at a lower priority."""


def cpus():
    return os.cpu_count()


@functools.cache
def bash():
    """Git's own, by its full path: a bare bash can be WSL's."""
    git = shutil.which("git")
    top = os.path.dirname(os.path.dirname(git)) if git else r"C:\Program Files\Git"
    for f in (rf"{top}\bin\bash.exe", rf"{os.path.dirname(top)}\bin\bash.exe"):  # git may be in cmd, bin or mingw64\bin
        if os.path.isfile(f):
            return f
    raise FileNotFoundError(f"Git's bash is not beside {git}: install Git for Windows (winget install Git.Git)")


def shell(command):
    """What runs a roster's command line. With a blank in it: Python quotes only such an argument, and Git's bash takes the quotes in
    any other for its own."""
    return [bash(), "-c", " " + command]


def become(argv):
    """End as another program ends, which has the terminal until then."""
    sys.stdout.flush()
    sys.stderr.flush()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    os._exit(as_shell(subprocess.call(argv)))


def agents_path():
    """The PATH that the agents' tasks run with: the account's."""
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")):
        with contextlib.suppress(OSError), winreg.OpenKey(root, key) as k:
            parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).strip(";"))
    return ";".join(p for p in parts if p)


# ---- the autopilot ----
def start_pilot(name, program):
    """Part 2 has it."""
    sys.exit("auto-team: the autopilot does not run on Windows yet: start the team with $env:AUTO_TEAM_AUTOPLAN = 0")


restart_pilot = start_pilot


def stop_pilot(name):
    """None can be running."""


def pilot_state(name, quiet=False):
    """Nobody has an answer."""
    return ""
```

- [ ] **Step 3: `autoteam/system/limit.py`:**

```python
"""limit.py <seconds | gently> <command...>: run a command on Windows with a time limit, or at a low priority, and end as it ends."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from autoteam.system.windows import run_limited, run_through  # noqa: E402

how, *argv = sys.argv[1:]
os._exit(run_through(argv) if how == "gently" else run_limited(how, *argv))
```

- [ ] **Step 4: Run** `tests.windows.test_system`. Expected: 15 tests, OK, about 10 s, and no `ResourceWarning`.
- [ ] **Step 5: A name with a blank and an umlaut.** Add a test that copies the package to `<temp>/Jo Dö/Auto-OMP`, runs `shell(CALL + " budget")` there in Git's bash and `limited(1, ...)`, and reads the answer. See it pass; if it doesn't, the quoting in `CALL`, `TYPED` or `shell()` is wrong.
- [ ] **Step 6: Commit** `feat(windows): locks, processes and commands that end with all they started`

---

### Task 3: The runner, for a team

**Files:**
- Modify: `auto-omp.ps1`
- Test: `tests/windows/test_windows_runner.py`

**Interfaces:**
- Consumes: `T fresh` (task 2 has what ends the session)
- Produces: `AUTO_OMP_ROUTER` as `auto-omp.sh` takes it: a command for a bash that prints `model<TAB>tier<TAB>reason<TAB>fallback`. In `<run>.env` it is one word of bash's, because `life.running` reads it too. `<run>.route`, `<run>.rerouted` and the event `fresh` as on Linux.

`auto-omp.sh`'s `choose_model` and the lines on a missing `.started` are the specification.

- [ ] **Step 1: The tests,** at the end of the class `Runner`:

```python
    # ---- for a team ----
    def routes(self, e, *fields):
        """What a team answers when the runner asks it for a session's model, as AUTO_OMP_ROUTER."""
        return "cat '" + e.write("it's/route", "\t".join(fields) + "\n").replace("\\", "/").replace("'", "'\\''") + "'"

    def route(self, e):
        return e.read(e.runs, f"{RUN}.route").rstrip("\n").split("\t")

    def test_a_router_chooses_the_model_of_a_session(self):
        for models, fields, model, route in (
                ("fake/default fake/strong", ("fake/strong", "strong", "size:L", "fake/fast"), "fake/strong", ["fake/strong", "strong", "size:L", "fake/strong"]),
                ("fake/default fake/fast", ("fake/strong", "strong", "size:L", "fake/fast"), "fake/fast",
                 ["fake/fast", "strong", "size:L; fallback: fake/strong isn't available", "fake/strong"]),
                ("fake/default", ("", "default", "no rule", ""), "", ["", "default", "no rule", ""])):
            with self.subTest(route), WinEnv(FAKE_OMP_MODELS=models) as e:
                self.started(e, AUTO_OMP_ROUTER=self.routes(e, *fields))
                self.assertEqual(values(e.calls()[0], "--model"), [model] * bool(model))
                self.assertEqual(self.route(e), route)

    def test_a_router_without_an_answer_leaves_omps_default(self):
        with WinEnv() as e:
            self.started(e, AUTO_OMP_ROUTER="echo no >&2; exit 3")
            self.assertEqual((values(e.calls()[0], "--model"), self.route(e)), ([], ["", "default", "the router failed, so omp's default", ""]))
            self.assertIn("the model router failed; using omp's default model (no)", e.read(e.runs, f"{RUN}.log"))

    def test_a_model_without_a_fallback_that_is_there_fails_the_run(self):
        with WinEnv() as e:
            e.omp("start", e.project, "Build it", check=False, AUTO_OMP_ROUTER=self.routes(e, "fake/strong", "strong", "why", "fake/fast"))
            e.until(lambda: e.read(e.runs, f"{RUN}.failed"), 20, "the run to fail")
            self.assertEqual(e.read(e.runs, f"{RUN}.failed"), "config: model fake/strong isn't available, nor is its fallback fake/fast (see 'omp models')\n")
            self.assertEqual(e.calls(), [])

    def test_a_continued_session_keeps_its_model(self):
        with WinEnv(FAKE_OMP_MODELS="fake/default fake/fast fake/strong") as e:
            router = self.routes(e, "fake/fast", "fast", "size:S", "")
            self.started(e, AUTO_OMP_ROUTER=router, AUTO_OMP_RESTART_DELAY="0")
            self.routes(e, "fake/strong", "strong", "size:L", "")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 1, 20, "omp's next start")
            self.assertIn("--continue", e.calls()[1])
            self.assertEqual(values(e.calls()[1], "--model"), ["fake/fast"])
            self.routes(e, "fake/strong", "override", "set by hand", "")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 2, 20, "omp's third start")
            self.assertEqual(values(e.calls()[2], "--model"), ["fake/strong"])

    def test_an_agent_that_asks_for_a_fresh_session_gets_one(self):
        with WinEnv() as e:
            e.sh("git", "init", "-q", "-b", "main", e.project)
            once = e.write("once.py", f"""import os, subprocess, sys
if not os.path.exists({e.tmp!r} + "/asked"):
    open({e.tmp!r} + "/asked", "w").close()
    sys.exit(subprocess.run([sys.executable, "-X", "utf8", {ROOT!r} + "/autoteam", "fresh", "1"]).returncode)
""")
            self.started(e, FAKE_OMP_RUN=json.dumps([[sys.executable, once]]), AUTO_OMP_RESTART_DELAY="600")
            e.until(lambda: len(e.calls()) > 1, 30, "a new session")
            self.assertIn("This session ends in 1 s; a fresh one starts from your role goal", e.ran()[0]["out"])
            self.assertEqual([goal_sent(c) for c in e.calls()], ["Build it"] * 2)
            self.assertEqual([x["event"] for x in e.events(RUN)], ["start", "exit", "fresh", "start"])
            self.assertEqual(e.read(e.runs, f"{RUN}.ending").strip(), str(e.pids()[0][1]))
```

  Expected: all five fail. The first four because no model is asked for, the last because the runner waits 600 s.
- [ ] **Step 2: `auto-omp.ps1`:**

```diff
--- a/auto-omp.ps1
+++ b/auto-omp.ps1
@@ -385,2 +385,42 @@ function Test-ModelAvailable($binary, $model, $extra) {

+# Git's bash, by its full path: a bare bash can be WSL's.
+function Get-Bash {
+  $top = Split-Path (Split-Path (Find-Program 'git'))
+  foreach ($file in "$top\bin\bash.exe", "$(Split-Path $top)\bin\bash.exe") { if (Test-Path -LiteralPath $file) { return $file } }
+}
+
+# The model for the session about to start, as auto-omp.sh chooses it: the model, the tier, why, what was asked for before any
+# fallback, and Failed if the model isn't available and nothing may replace it. A continued session keeps its model unless one
+# was set by hand.
+function Select-Model($name, $set, $how, $extra) {
+  $s = Join-Path $StateDir $name
+  $model = $set.FIXED_MODEL; $fallback = ''
+  $tier, $reason = $model ? ('override', 'AUTO_OMP_MODEL') : ('default', "omp's default")
+  if ($set.ROUTER) {
+    $bash = Get-Bash
+    $line = $bash ? (Invoke-Captured $bash @('-c', $set.ROUTER) 60) : $null
+    if ($line) { $model, $tier, $reason, $fallback = $line.TrimEnd("`r", "`n") -split "`t" }
+    else {
+      $reason = "the router failed, so omp's default"
+      Add-Log $name "the model router failed; using omp's default model$($Trouble ? " ($Trouble)" : '')"
+    }
+  }
+  $wanted = "$model"
+  if ((Test-Path -LiteralPath "$s.rerouted") -and (Read-Text "$s.rerouted").TrimEnd("`r", "`n") -ceq $wanted) { [IO.File]::Delete("$s.rerouted") }  # the reroute arrived
+  if ($how -eq 'continue' -and $tier -ne 'override' -and (Test-Path -LiteralPath "$s.route")) {
+    $old = (Read-Text "$s.route").TrimEnd("`r", "`n") -split "`t"
+    if (-not $old[0] -or (Test-ModelAvailable $set.OMP_BIN $old[0] $extra)) { return @{ Model = $old[0]; Tier = $old[1]; Reason = $old[2]; Wanted = $old[3] } }
+    Add-Log $name "the session's model $($old[0]) isn't available any more; choosing again"
+  }
+  if ($model -and -not (Test-ModelAvailable $set.OMP_BIN $model $extra)) {
+    if (-not $fallback -or -not (Test-ModelAvailable $set.OMP_BIN $fallback $extra)) {
+      return @{ Failed = "config: model $model isn't available$($fallback ? ", nor is its fallback $fallback" : '') (see 'omp models')" }
+    }
+    Add-Log $name "model $model isn't available; using the configured fallback $fallback"
+    $reason += "; fallback: $model isn't available"; $model = $fallback
+  }
+  Write-Text "$s.route" "$model`t$tier`t$reason`t$wanted`n"
+  @{ Model = $model; Tier = $tier; Reason = $reason; Wanted = $wanted }
+}
+
 # Types one line into the run's session.
@@ -451,5 +491,7 @@ function Invoke-Loop($name) {
   Set-Location -LiteralPath $project
+  $set.ROUTER = $set.ROUTER -replace "^'|'$" -replace "'\\''", "'"
   $delay = [int]$set.RESTART_DELAY; $max = [int]$set.MAX_RESTARTS; $quick = 0
-  $model = $set.FIXED_MODEL
-  $tier, $reason = $model ? ('override', 'AUTO_OMP_MODEL') : ('default', "omp's default")
+  # The team's commands need it.
+  $python = Get-Python
+  if ($python) { $env:PATH = (Split-Path $python) + ';' + $env:PATH }
   [string[]]$extra = $set.OMP_CONFIG ? ('--config', $set.OMP_CONFIG) : @()
@@ -463,7 +505,5 @@ function Invoke-Loop($name) {
     $how = (Test-Path -LiteralPath "$s.started") ? 'continue' : 'new'
-    if ($model -and -not (Test-ModelAvailable $set.OMP_BIN $model $extra)) {
-      Set-RunFailed $name "config: model $model $NoModel"
-      return
-    }
-    Write-Text "$s.route" "$model`t$tier`t$reason`t$model`n"
+    $chosen = Select-Model $name $set $how $extra
+    if ($chosen.Failed) { Set-RunFailed $name $chosen.Failed; return }
+    $model, $tier, $reason = $chosen.Model, $chosen.Tier, $chosen.Reason
     Add-Event $name 'start' ([ordered]@{ how = $how; model = $model ? $model : 'default'; tier = $tier; reason = $reason })
@@ -505,2 +545,8 @@ function Invoke-Loop($name) {
     }
+    if (-not (Test-Path -LiteralPath "$s.started") -and $code -ne 127) {
+      # The session was ended on purpose for a fresh one (T fresh): nothing to wait for.
+      $quick = 0; Add-Event $name 'fresh' @{}
+      Write-Host 'Starting a fresh session...'; Start-Sleep -Seconds 1
+      continue
+    }
     $quick = $ran -lt 60 ? $quick + 1 : 0
@@ -570,2 +616,3 @@ switch ($command) {
       LOOKUPS       = $env:AUTO_OMP_LOOKUPS
+      ROUTER        = $env:AUTO_OMP_ROUTER ? "'$($env:AUTO_OMP_ROUTER -replace "'", "'\''")'" : ''  # as a word of bash's: the team reads it too
     }
@@ -590,3 +637,3 @@ switch ($command) {
       Write-Text "$s.env" (($settings.Keys | ForEach-Object { "$_=$($settings[$_])`n" }) -join '')
-      foreach ($x in 'started', 'done', 'failed', 'blocked', 'route', 'card.md') { [IO.File]::Delete("$s.$x") }
+      foreach ($x in 'started', 'done', 'failed', 'blocked', 'route', 'rerouted', 'card.md') { [IO.File]::Delete("$s.$x") }
       # The run's own copy: sessions it starts later must not depend on the file still being there.
```

- [ ] **Step 3: Run** `tests.windows.test_windows_runner`. Expected: 70 tests, OK, about 10 minutes.
- [ ] **Step 4: Commit** `feat(windows): auto-omp.ps1 asks a team for the model of each session, and starts a fresh one when told`

---

### Task 4: A team on Windows

**Files:**
- Create: `auto-team.ps1`
- Modify: `tests/harness.py`, `tests/test_claims.py`, `tests/test_agents.py`, `tests/test_landing.py`, `tests/test_steer.py`, `tests/test_life.py`, `tests/test_habits.py`, `tests/test_lint.py`, `.github/workflows/windows.yml`, `docs/development.md`

**Interfaces:**
- Produces, in `tests/harness.py`, for this part and the next two:

```python
WINDOWS: bool
Env.T, Env.SELF, Env.RUNNER            # the program for Popen and a shell; what it calls itself; the runner
def held(path)                         # context: the program's lock on a file is somebody else's
def tell(p)                            # tell a program of ours to end, as a stop does
def fake_program(path, script)         # a program made of a bash script, found on a PATH
def real(name)                         # where a program really is, for a bash script
def linux(why)                         # decorator: a test of what only Linux has
```

- [ ] **Step 1: `auto-team.ps1`:**

```powershell
#Requires -Version 7.4
# Run a team of omp agents on one repo, on Windows: 'auto-team.ps1 help' lists the commands (autoteam\help.txt). The program is
# the Python package autoteam\ beside this file; this only starts it. Quote a file: '@goal.md'.
$PSNativeCommandArgumentPassing = 'Standard'; $PSNativeCommandUseErrorActionPreference = $false
# Windows has a python.exe that only opens the Store. Last the folder of Python's own installer, which is not on PATH over ssh.
foreach ($python in (Get-Command python, py, "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -CommandType Application -All -ErrorAction Ignore).Source) {
  if ($python -like '*\WindowsApps\*' -or (& $python --version 2>$null) -notmatch '^Python 3\.') { continue }
  & $python -X utf8 (Join-Path $PSScriptRoot 'autoteam') @args
  exit $LASTEXITCODE
}
[Console]::Error.WriteLine('auto-team: Python 3 not found. Install it, then open a new window: winget install Python.Python.3.12')
exit 1
```

- [ ] **Step 2: The tests' environment.** It is one class for both systems. On Windows the fakes are `.exe` files that start the `.py` beside them (`tests/windows/launcher.cs`), and files are written with the line ends the test names.

```diff
--- a/tests/harness.py
+++ b/tests/harness.py
@@ -2,7 +2,12 @@
 and fake systemctl. Nothing here reaches the real user manager, tmux server, omp config or network."""
+import builtins
+import contextlib
 import os
+import shlex
 import shutil
 import subprocess
+import sys
 import tempfile
 import time
+import unittest

@@ -17,2 +22,24 @@ keeper | gatekeeper | * | Fast lane
 LEAD = "lead | integrator | * | Owns main\n"
+WINDOWS = os.name == "nt"
+if WINDOWS:
+    sys.path.insert(0, ROOT)
+    from autoteam.system import bash  # noqa: E402
+    from tests.windows.harness import launcher  # noqa: E402
+    _open = builtins.open
+
+    def unix_open(file, mode="r", *args, newline=None, **options):
+        """The tests write files as they are to be read: no line end is changed."""
+        return _open(file, mode, *args, newline="\n" if newline is None and "b" not in mode and mode != "r" else newline, **options)
+    builtins.open = unix_open
+
+    class GuardedPopen(subprocess.Popen):
+        """Starts nothing for a test that has lost its fakes."""
+        def __init__(self, argv, *args, env=None, **options):
+            if env and "FAKE_DIR" in env:
+                only_fakes(env, env["FAKE_DIR"])
+            super().__init__(argv, *args, env=env, **options)
+    subprocess.Popen = GuardedPopen
+    os.environ["PATH"] += os.pathsep + os.path.dirname(bash())  # many tests write their commands in it
+else:
+    import fcntl

@@ -36,2 +63,57 @@ class Env:

+        if WINDOWS:
+            self._on_windows()
+
+    @property
+    def T(self):
+        """The program, for a shell and for Popen."""
+        return f"{self.tmp}/fakes/T.exe" if WINDOWS else f"{self.scripts}/auto-team.sh"
+
+    @property
+    def SELF(self):
+        """What it calls itself."""
+        return f"python {self.scripts}/autoteam".replace("\\", "/") if WINDOWS else self.T
+
+    @property
+    def RUNNER(self):
+        """What starts and stops one agent."""
+        if not WINDOWS:
+            return [f"{self.scripts}/auto-omp.sh"]
+        from autoteam.system import RUNNER
+        return [*RUNNER[:-1], f"{self.scripts}/auto-omp.ps1"]
+
+    def _on_windows(self):
+        """The fakes are .exe files, which start the .py beside them; psmux keeps its servers' files where it is told to."""
+        fakes = os.path.join(self.tmp, "fakes")
+        os.makedirs(fakes)
+        for name, program in (("omp", f"{TESTS}/windows/fake_omp.py"), ("schtasks", f"{TESTS}/windows/fake_schtasks.py")):
+            shutil.copy(launcher(), os.path.join(fakes, name + ".exe"))
+            shutil.copy(program, os.path.join(fakes, name + ".py"))
+        shutil.copy(os.path.join(ROOT, "omp_session.py"), fakes)
+        shutil.copy(launcher(), os.path.join(fakes, "T.exe"))
+        with open(os.path.join(fakes, "T.py"), "w", encoding="utf-8") as f:
+            f.write(f"import runpy, sys\nsys.argv[0] = {self.scripts + '/autoteam'!r}\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
+        shutil.copy(launcher(), os.path.join(fakes, "docker.exe"))  # the tests' machine need not have it
+        with open(os.path.join(fakes, "docker.py"), "w") as f:
+            f.write("print('fake docker')\n")
+        self.tmp, self.home, self.repo, self.runs = (p.replace("\\", "/") for p in (self.tmp, self.home, self.repo, self.runs))
+        self.env = {k: v for k, v in self.env.items() if not k.upper().startswith(("PSMUX", "FAKE_DIR"))}
+        self.env.update(USERPROFILE=self.home.replace("/", "\\"), PATH=fakes + os.pathsep + os.environ["PATH"], FAKE_PYTHON=sys.executable, FAKE_DIR=self.tmp,
+                        PSMUX_DATA_DIR=os.path.join(self.tmp, "t"), PSMUX_NO_WARM="1", PYTHONUTF8="1")
+
+    def _end_windows(self):
+        subprocess.run(["psmux", "kill-server", "-a"], env=self.env, capture_output=True)
+        # Windows deletes nothing that a process still uses, so this also shows that none is left.
+        until = time.time() + 20
+        while os.path.exists(self.tmp):
+            for d, _, files in os.walk(self.tmp):  # git writes its objects read-only
+                for f in files:
+                    try:
+                        os.chmod(os.path.join(d, f), 0o600)
+                    except OSError:
+                        pass
+            shutil.rmtree(self.tmp, ignore_errors=True)
+            if time.time() > until:
+                raise AssertionError(f"processes that use {self.tmp} are left")
+
     def __enter__(self):
@@ -40,2 +122,4 @@ class Env:
     def __exit__(self, *_):
+        if WINDOWS:
+            return self._end_windows()
         socks = os.path.join(self.tmp, "t", f"tmux-{os.getuid()}")
@@ -47,3 +131,6 @@ class Env:
     def sh(self, *argv, cwd=None, check=True, **env):
-        r = subprocess.run(argv, cwd=cwd or self.repo, env={**self.env, **env}, capture_output=True, text=True,
+        env = {**self.env, **env}
+        if WINDOWS:  # as its shell finds a program
+            argv = (shutil.which(argv[0], path=env["PATH"]) or argv[0], *argv[1:])
+        r = subprocess.run(argv, cwd=cwd or self.repo, env=env, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
                            stdin=subprocess.DEVNULL, timeout=300)
@@ -54,8 +141,11 @@ class Env:
     def team(self, *argv, **kw):
-        return self.sh(os.path.join(self.scripts, "auto-team.sh"), *argv, **kw)
+        return self.sh(self.T, *argv, **kw)

     def omp(self, *argv, **kw):
-        return self.sh(os.path.join(self.scripts, "auto-omp.sh"), *argv, **kw)
+        return self.sh(*self.RUNNER, *argv, **kw)

     def tmux(self, server, *argv, **kw):
+        if WINDOWS:
+            from autoteam.system import label
+            return self.sh("psmux", "-L", label(server), *argv, **kw)
         return self.sh("tmux", "-L", server, *argv, **kw)
@@ -73,3 +163,3 @@ class Env:
     def write(self, name, text):
-        p = os.path.join(self.tmp, name)
+        p = f"{self.tmp}/{name}"
         with open(p, "w") as f:
@@ -101,2 +191,55 @@ def item(n, area, tags="", rest="works"):

+def only_fakes(env, tmp):
+    """Refuse an environment in which a program would find the real omp or Task Scheduler: a test that put a folder on its PATH
+    with a : has started both, for a model that costs money. (On Linux DBUS_SESSION_BUS_ADDRESS keeps systemd out of reach.)"""
+    for name in "omp", "schtasks":
+        found = (shutil.which(name, path=env["PATH"]) or "nothing").replace("\\", "/")
+        if not found.startswith(tmp + "/"):
+            raise AssertionError(f"this test's PATH has {found} for {name}, not the fake one")
+
+
+@contextlib.contextmanager
+def held(path):
+    """Hold the lock on a file that the program takes."""
+    with open(path, "a") as f:
+        if WINDOWS:
+            from autoteam.system import take
+            assert take(f), path
+        else:
+            fcntl.flock(f, fcntl.LOCK_EX)
+        yield f
+
+
+def tell(p):
+    """Tell a program of ours to end, as a stop does."""
+    if WINDOWS:
+        from autoteam.system import processes, tell_to_end
+        for pid in [n for n, (parent, name) in processes().items() if parent == p.pid] or [p.pid]:  # T.exe only starts it
+            tell_to_end(pid)
+    else:
+        p.terminate()
+
+
+def real(name):
+    """Where a program really is, for a script of bash's."""
+    return shlex.quote(shutil.which(name).replace("\\", "/"))
+
+
+def fake_program(path, script):
+    """A program of that path that runs a script of bash's, so that the team's program finds it on a PATH."""
+    os.makedirs(os.path.dirname(path), exist_ok=True)
+    with open(path, "w") as f:
+        f.write(script)
+    os.chmod(path, 0o755)
+    if WINDOWS:
+        shutil.copy(launcher(), path + ".exe")
+        with open(path + ".py", "w") as f:
+            f.write(f"import subprocess, sys\nsys.exit(subprocess.run([{bash()!r}, {path!r}, *sys.argv[1:]]).returncode)\n")
+
+
+def linux(why):
+    """For a test of what only Linux has."""
+    return unittest.skipIf(WINDOWS, f"Linux only: {why}")
+
+
 class TeamCase:
@@ -115,3 +258,3 @@ class TeamCase:
         cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
-        return e.sh(os.path.join(e.scripts, "auto-team.sh"), *argv, cwd=cwd, check=False, **env)
+        return e.sh(e.T, *argv, cwd=cwd, check=False, **env)
```

- [ ] **Step 3: The shared tests.** What a test checks does not change. Three kinds of changes, and no others:
  1. A path to `auto-team.sh` becomes `e.T` (to run) or `e.SELF` (in a text); `fcntl.flock` becomes `held(...)`; `p.terminate()` becomes `tell(p)`; a script that stands in for a program is made with `fake_program`.
  2. A test of something that only Linux has gets `@linux("<why>")`. These, and no others without a ruling:

     | File | Why | Tests |
     | --- | --- | --- |
     | `test_agents` | arguments that are no text; Windows' are always text | `a_message_arrives_as_it_was_sent` |
     | `test_agents` | it names its process through /proc; tests/windows has its own | `work_for_another_model_ends_the_session`, `a_finished_audit_ends_the_session` |
     | `test_agents` | a signal only Linux has | `a_wait_that_is_interrupted_says_nothing` |
     | `test_agents` | Windows has no page check | `who_is_woken_for_an_item_whose_page_check_could_not_run` |
     | `test_landing` | it names its process through /proc; tests/windows has its own | `the_autopilot_sees_a_heavy_command` |
     | `test_landing` | arguments that are no text; Windows' are always text | `a_change_to_the_backlog_leaves_every_other_line_as_it_was` |
     | `test_landing` | a signal only Linux has | `wontfix_gives_the_claim_back_when_it_is_cut_short`, `a_second_interruption_does_not_cut_the_clean_up_short`, `a_signal_the_caller_ignores_does_not_end_the_command`, `a_command_that_may_not_be_signalled_is_waited_for`, `a_signal_while_a_gate_starts_ends_the_gate_too` |
     | `test_landing` | ulimit, umask and file modes | `a_claim_whose_owner_cannot_be_written_is_no_claim`, `a_review_whose_owner_cannot_be_written_is_not_taken`, `the_checkout_of_land_commit_goes_as_far_as_it_can`, `an_edit_that_cannot_be_put_aside_stays_and_ends_the_landing` |
     | `test_landing` | it ends itself by a signal between two lines | `wontfix_told_to_end_while_it_takes_the_claim_leaves_none` |
     | `test_landing` | it looks at what the hook leaves through /proc | `land_commit_does_not_wait_for_what_a_hook_of_its_merge_leaves_behind` |
     | `test_landing` | Windows has no page check | `an_edit_made_before_a_page_check_is_put_aside_however_the_check_ends`, `a_page_check_does_not_take_what_it_or_the_gate_has_staged`, `what_a_page_check_leaves_goes_and_nothing_else`, `a_finding_is_one_whatever_the_check_does_to_the_directory_of_its_pictures` |
     | `test_landing` | open files that are handed on | `the_caller_s_open_files_reach_the_command_and_no_others`, `a_command_does_not_get_the_lock_its_landing_holds` |
     | `test_landing` | a python3 that a version manager puts first | `heavy_does_not_wait_for_a_job_of_the_shell_whose_place_it_takes`, `a_command_gets_the_environment_of_the_caller` |
     | `test_steer` | it names its process through /proc; tests/windows has its own | `land_commit_is_refused_to_an_agent` |
     | `test_steer` | a signal only Linux has | `land_commit_stopped_by_a_signal_stops_its_gate_and_leaves_nothing_behind`, `land_commit_ends_a_gate_that_ignores_being_told_to_stop` |
     | `test_life` | it waits in systemctl, or reads what systemd was told | `a_second_start_is_refused_while_one_is_under_way`, `a_start_that_ends_while_it_stops_the_team_can_be_made_again`, `a_start_leaves_a_team_of_another_repository_of_the_same_name_alone`, `a_cancel_holds_the_landing_lock_until_the_agent_has_stopped`, `a_start_told_to_end_holds_the_autopilot_and_can_be_made_again`, `what_tells_a_start_or_a_resume_to_end_waits_until_the_autopilot_runs`, `a_start_ends_when_systemd_refuses_the_autopilot`, `a_resume_ends_when_systemd_refuses_the_autopilot`, `a_resume_told_to_end_finishes_the_agent_it_is_at` |
     | `test_life` | links need a right on Windows that few have | `a_repository_with_an_odd_name_behind_a_link`, `a_link_on_main_does_not_lead_the_env_file_out_of_a_worktree` |
     | `test_life` | a python3 that a version manager puts first | `agents_get_the_omp_that_the_caller_s_shell_finds` |
     | `test_life` | open files that are handed on | `a_goal_may_come_through_a_pipe` |
     | `test_life` | ulimit, umask and file modes | `an_env_file_that_cannot_be_copied_whole_is_not_there`, `a_goal_that_cannot_be_written_is_not_one_that_cannot_be_read`, `copies_have_the_mode_that_the_caller_s_umask_allows` |
     | `test_life` | it names its process through /proc; tests/windows has its own | `fresh_ends_the_session_that_asks` |

  3. Where the system's own words differ (`Is a directory`, `Permission denied`), the test takes both.
- [ ] **Step 4: Tests for what the marked ones leave open on Windows,** in a new `tests/windows/test_team.py`, with `TeamCase`:
  - a second `start` on a running team: "Stopping the running team first" names all of them, and each has a new session;
  - `stop` while a `start` is under way (told with `tell`): the start ends after the agent it is at, `start-failed` ends on `(status 143)`, no agent is left, the same `start` then brings all of them up;
  - a second `start` while one is under way is refused, and so is a `resume`;
  - `land-commit` from an agent's session is refused (the command runs in a pane of the run's psmux);
  - a rejected item whose roster has `@route` rules ends the session of the builder who takes it, and only that one: the other agents' omp processes are the same as before;
  - `land-commit` told to end while its gate runs: the gate is gone, the temporary checkout too, `main` as before;
  - a repository in `<home>/Jo Dö/my app`: start, claim, submit, review, land.
- [ ] **Step 5: Run on Windows** the seven modules and `tests.windows`; they may run side by side. **On Linux** the whole suite, `tests/compare.py /tmp/ao-step5`, and `tests/bench.py team` for old and new. Expected: OK; 0 differ; no more than a tenth slower.
- [ ] **Step 6: Four agents at once.** `tests/windows/stress.py`, which the workflow does not run. The agents are not running, so no session ends in it: `test_team.py` has that. Expected with 200 rounds each: about 7 minutes, `800 items queued, nothing wrong`.

```python
"""Four agents that commit, submit, tell and read their inbox at once: stress.py [rounds]. A program that hangs is shown with
all that runs beside it."""
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from harness import LEAD, Env, bash, item  # noqa: E402

ROUNDS, AGENTS = int((sys.argv[1:] or ["200"])[0]), 4
ROUND = ('git switch -q -c team/$1 main && echo $1 >$1 && git add $1 && git commit -qm $1 && "$0" submit $1 x && "$0" tell $2 hi && "$0" inbox')
SHOW = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'git|bash|python|T.exe|sh.exe' } | "
        "ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.CommandLine)\" }")
wrong = []


def agent(e, n):
    for i in range(ROUNDS):
        p = subprocess.Popen([bash(), "-c", ROUND, e.T, f"c1-{n}{i:03}", f"c{(n + 1) % AGENTS}"], cwd=f"{e.repo}-c{n}", env=e.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            out = p.communicate(timeout=60)[0]
        except subprocess.TimeoutExpired:
            wrong.append(f"agent {n}, round {i} hangs:\n" + subprocess.run(["powershell", "-NoProfile", "-Command", SHOW], capture_output=True, text=True).stdout)
            return
        if p.returncode:
            wrong.append(f"agent {n}, round {i}: status {p.returncode}\n{out}")


with Env(FAKE_OMP_IDLE="1") as env:
    env.git_repo([item(1, "core")])
    roster = LEAD + "".join(f"c{n} | builder | * | Coder\n" for n in range(AGENTS))
    env.team("start", env.repo, "Build it", "@" + env.write("roster", roster), AUTO_TEAM_PREFLIGHT="0")
    env.team("stop", env.repo)
    began = time.time()
    agents = [threading.Thread(target=agent, args=(env, n)) for n in range(AGENTS)]
    for a in agents:
        a.start()
    for a in agents:
        a.join()
    queued = len(os.listdir(f"{env.repo}/.git/auto-team/ready"))
    print("\n".join(wrong) or f"{ROUNDS * AGENTS} rounds in {time.time() - began:.0f} s, {queued} items queued, nothing wrong", flush=True)
sys.exit(bool(wrong) or queued != ROUNDS * AGENTS)
```

- [ ] **Step 7: The workflow** runs `tests/windows` and `tests.test_claims tests.test_lint` for changes to `autoteam/**`, `auto-team.ps1`, `team-*.py` and `tests/harness.py` too. The others take 10 to 20 minutes each: they run in the VM before a merge, and `docs/development.md` says how.
- [ ] **Step 8: Commit** `feat(windows): a team can be started, claims, reviews and lands`

---

## Putting it on the live copy

Nothing of this part has to go live on dev-box: on Linux it changes no behaviour. When it does, with a later part or for its own sake, step 5's plan has the way. It is shorter now: only `autoteam/` changes, swapped in one step; `auto-team.sh`, `auto-omp.sh` and `team-*.py` stay. An autopilot or an updater that runs on keeps its old code until it is restarted.
