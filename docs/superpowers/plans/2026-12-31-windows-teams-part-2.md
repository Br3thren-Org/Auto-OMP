# Teams on Windows, Step 6, Part 2: The Autopilot, the Architect, the Planner and Doctor

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On Windows a finished team is followed by the next cycle without anybody's help, an architect can prepare a project, and `doctor` says before a start what would keep the team from landing. On Linux nothing changes but one thing that is meant: agents of a team whose gate has no `make test` are told to run that gate.

**Architecture:** What systemd does for the autopilot on Linux, Task Scheduler does on Windows: a task that Windows starts each minute and that has no second instance runs `system/keep.py`, which runs the autopilot without a window and ends it when a named event says so. The rest of the package asks `system` for what differs. `doctor` looks at the gate before a start where there is no `make`. An agent's own task starts through `conhost --headless`, so no window flashes up at night.

**Tech Stack:** Python 3.10+ standard library (`ctypes`, `msvcrt`, `winreg`), PowerShell 7.4+, psmux 3.4.0, Git for Windows, Task Scheduler; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 6 of its table, "What is different on Windows")

## Where this part stands

| Part | What works on Windows after it | State |
| --- | --- | --- |
| 1 | the agents' commands, landing, `start`, `stop`, `resume` | merged (#38) |
| 2, this plan | the autopilot, the architect and its handoff, the planner, all of `doctor`, what agents are told, and `status` | |
| 3 | `list`, `logs`, `report`, `rate`, `attach`, the live view; the commands that `status` and `help` name (`auto-team.sh` now); `docs/windows.md` for teams; the real team of 4 | |

Two things are in this part that the plan of part 1 did not have here. `status` was to come with part 3, but an autopilot that has a problem says so only there. And each agent that starts shows a window for a moment: with an autopilot that happens at night, or while somebody types.

## Global Constraints

- Python standard library only, 3.10 or later. PowerShell 7.4 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats. One is new, on Windows only: `~/.omp/auto-team/<repo>/pilot-errors.log`.
- **On Linux nothing changes but what the table below means:** `tests/compare.py` against `d32bc0f` shows 0 steps that differ and one that is meant (`goals-of-another-gate`), and the whole suite passes.
- Only `autoteam/system/` knows which system it is on. No `os.name`, `sys.platform`, `if WINDOWS` anywhere else in the package. (`tests/` may.)
- Both modules of `system` offer the same names with the same arguments. What a system lacks does nothing there and says so in its docstring.
- Everything a command starts on Windows ends with it: it belongs to a job object. The agents are no part of that: Task Scheduler starts them, so they outlive the autopilot.
- No window opens at any moment, whatever the autopilot runs.
- A process number on Windows is no proof of who a process is. A parent counts only if it is older than its child.
- Paths in what the program says, and in commands it hands to a shell, have forward slashes on Windows too.
- A program that has a fake is started by its full path (`shutil.which`): given a bare name, Windows looks in System32 before `PATH`.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`). Nothing may depend on `PYTHONUTF8`.
- Comments say why, in plain words, in the style of the files around them.

**Where tests run.** Linux tests on dev-box only, over ssh, never inside an omp session (`docs/development.md` says why). Windows tests in the desktop session of the VM `autoomp-win`, with ordinary rights, as GitHub's machines run them: without `PYTHONUTF8`, and with a `TEMP` that has a short name. At most two modules side by side: four blocked the VM for 20 minutes. Never use `/work/src/Auto-OMP` or a real run of the VM's user. No test may take its fakes off its `PATH`: a real `omp.exe` with a paid account is installed there.

## What was found out before this was written

Two prototypes, one for the autopilot and one for `doctor`, were built on the VM (Windows 11, Python 3.12.10, PowerShell 7 from the Store, real Task Scheduler) and then put together. What the design rests on:

| Question | Answer |
| --- | --- |
| Does a window ever open? | With a plain `pythonw` yes: below it `sys._base_executable` is `pythonw.exe` too, the autopilot had no console, and **each `git` that it ran opened a window of its own**. So `PYTHON` is never pythonw, and `keep.py` gives the autopilot a console without a window |
| Does Task Scheduler start a task again that has failed? | `RestartOnFailure` does not, for an exit status of 1. A trigger that repeats each minute, with `IgnoreNew`, does, and it covers the logon as well |
| `/run` while an instance runs; `/delete` while one runs | 0 and nothing starts; 0 and the instance goes on. A task of the same name made after that is another one, and its `/run` starts a second instance beside the first. Hence the event: whoever finds it there ends |
| A restart of Windows with a team at work | the autopilot was back 23 to 50 s after Windows had begun, each agent once, and it left the team alone |
| A checkout in which a program has a file open | `git switch` ends with status 0 and a warning, and **the old file stays**. It looks like the next agent's change, who may commit it |
| `git push --dry-run` without a saved login | Git's credential manager opened a window ("Connect to GitHub"), although `GIT_TERMINAL_PROMPT=0` was set. With `GCM_INTERACTIVE=never` it says so in 0.7 s |
| `python3` on a Windows without one | a stub that only names the Store. `shutil.which` finds it, so `@needs python3` was "ok" |
| `PATH=... command` in Git's bash | breaks a Windows `PATH` at each `;` and `:`. The `PATH` has to be in the environment when the process starts |
| How long may a command line be? | 32,767 characters. The planner's prompt has the project's roadmap in it, so on Windows it goes in as omp's input |
| `conhost.exe --headless pwsh ...` as an agent's task | no window, also where Windows Terminal is the default. psmux' session, its size and `attach` are as before. conhost drops the exit status (nothing here reads it) and **puts a variable's value for `%NAME%` in a path**, with no way to prevent it: a path with two `%` keeps the old form |

**How far the prototype got.** All code below ran on both systems:

| Check | Result |
| --- | --- |
| The whole suite on Linux, Python 3.12 | 609 tests, OK (1 skipped as before) |
| Seven modules on Linux with Python 3.10 and 3.14 | 211 tests each, OK |
| `tests/compare.py` on Linux, `d32bc0f` against the prototype | 565 steps, 0 differ, one meant |
| Each task's state by itself, on Linux | OK, with the modules its task names |
| The modules on Windows, without `PYTHONUTF8` and with a short `TEMP` | `tests/windows` whole, `test_pilot`, `test_handoff`, `test_life`, `test_landing`, `test_agents`, `test_steer`, `test_habits`, `test_claims`, `test_lint`, `test_goals`, `test_plan`, `test_doctor`: OK; of the shared tests some are of Linux alone and say why |
| The states after tasks 1 to 3 on Windows | OK, with the modules their tasks name for the shared tests and `doctor` |
| A team of three with the real Task Scheduler and a stand-in for omp | 21 checks, all OK: a finished team is followed by the next cycle, `keep.py` killed, stopped while it plans, an architect hands over; no window at any moment |
| The same over a forced restart of Windows | the autopilot is back 23 to 50 s after Windows has begun, each agent once, and it leaves the team alone; no window |

Not run: `tests/bench.py`, `tests/windows/stress.py` and GitHub's machines (task 6), and the state after task 4 by itself on Windows.

It is a prototype all the same: where it disagrees with Linux and the table of differences doesn't say so, Linux is right.

## Decisions

Each could have gone another way. The cost is what happens if it was wrong.

1. **Agents are told `make test` if the gate has it, else the whole gate.** The spec says "the team's own gate, on both systems". But a gate can hold isolation tests, builds and a browser's tests, as BrowserScope's does, and each builder would run all that for every item. *Cost:* a team whose gate is wider than its `make test` learns the rest only when it lands, as today. "Has it" is read as today: `cd web && make test` counts too.
2. **`start` and `architect` with a number of coders are refused on Windows** if there is no `make`: such a team has no gate that can run. The refusal prints the roster to save. *Cost:* one more step before the first start; the guide (part 3) begins with a roster.
3. **`AUTO_TEAM_PREFLIGHT=0` skips the look at the gate too.** Who sets it asked for no checks, and the first landing fails with the gate's own words. *Cost:* a team that works and lands nothing until somebody looks.
4. **An autopilot that a stop ends finishes with the agent it is starting,** for up to 75 s, as systemd has it. This also holds for `T land` and `T heavy` below a program of ours. *Cost:* a stop can take that long.
5. **A roster may begin with the mark (BOM) that PowerShell 5 and other Windows programs write.** It was refused with `bad name '\ufefflead'`. This changes Linux as well: there such a roster is accepted now, too. *Cost:* none known.
6. **The words `auto-team.sh ...` in `status`, its problems and `help` stay until part 3.** *Cost:* until then a hint in `status` names a command that Windows does not have; `auto-team.ps1` is what is meant.

## Differences from Linux that are meant

| What | Linux | Windows |
| --- | --- | --- |
| The autopilot | a systemd user service, back 60 s after it has ended | a task that Windows starts each minute while the user is logged in |
| What its programs say of their own (git's errors) | the service's journal | `pilot-errors.log`, begun anew at the autopilot's next start once it is longer than 100 kB |
| A gate that can't start, or needs a `make` that isn't there | seen by `--gate` or the first landing | `doctor`, `start` and `architect` refuse it and name the line to write |
| The host rule that agents get | sudo, SELinux, `/etc` | administrator, registry, Defender, `C:/Windows` |
| A script that isn't marked as executable | can't be a command | can: Git's bash runs it |
| The planner's prompt | omp's last argument | omp's input |
| The page check (`@render`) | there | refused, as in part 1 |

Two things change on Linux as well:

- A roster may begin with a BOM (decision 5).
- Where git can't replace or remove a file of an agent's checkout, as in a directory of root's, a handover waits up to 5 s for that checkout and says so in `pilot.log`. Before, the old file stayed without a word of the autopilot's.

## Review Focus

1. **Python or Auto-OMP is no longer where the autopilot's task says.** Windows starts nothing and says nothing. `status` has to say `activating`, and `resume` or `start` has to repair it. Task 4, `test_a_task_from_before_auto_omp_or_python_moved`.
2. **A roster written by a Windows program:** a mark before the first line, CRLF. It reads the same, and no message carries a stray `\r`. Task 3, `test_a_roster_that_notepad_has_saved`.
3. **A machine that does have `make`** (Chocolatey, GitHub's own runners): nothing is refused there, a number of coders neither. Task 3, `test_where_there_is_a_make_nothing_is_refused`.
4. **A stop at the worst moment:** between `/run` and the event, while the autopilot starts the next cycle, while it plans, while its own start waits for it. Nothing may come up a minute later. Task 4, class `Kept` and `WithATeam`.
5. **An editor or a virus scanner that holds a file** while the team goes over to the next cycle: no agent begins with an old file that looks like its own change. Task 4, `test_a_checkout_in_which_a_program_has_a_file_open`.

Not tried, and nobody should claim it: Windows 10, two people with autopilots on one machine, a power cut, sleep and hibernation, a Python from the Store or conda, a real Docker Desktop, a real `gh`.

## Files

| File | Job |
| --- | --- |
| `autoteam/system/keep.py` | new: what the autopilot's task runs |
| `autoteam/system/windows.py`, `linux.py` | the autopilot; the agents' `PATH`; the locks and terminals that `status` asks for; the words that differ |
| `autoteam/system/limit.py` | a third use: run a command as the agents would |
| `autoteam/roster.py`, `goals.py` | `Team.tests`, and the texts that name it |
| `autoteam/doctor.py`, `architect.py` | the look at the gate |
| `autoteam/pilot.py`, `planner.py`, `life.py` | what they named themselves until now |
| `team-state.py` | asks `system` for locks and terminals |
| `auto-omp.ps1` | an agent's task without a window |
| `tests/harness.py`, `tests/windows/shared/autoteam`, `tests/windows/fake_schtasks.py`, `tests/fakes/omp` | the tests' environment for all of this on both systems |
| `tests/test_goals.py`, `tests/windows/test_doctor.py`, `tests/windows/test_pilot.py` | new |

**The tests are beside this plan,** one patch for each task: `docs/superpowers/plans/2026-12-31-windows-teams-part-2/task-<n>-tests.patch`, 2,700 lines together. A task begins by applying its patch (`git apply`), seeing the new tests fail as said, and reading them: they are the contract, and part of what is reviewed. What a shared test checks does not change; what may change is how it starts things: a script put before a real program (`Env.wrap`), a pattern for what is asked of systemd or Task Scheduler (`asks`), held locks instead of `flock`.

---

### Task 1: What agents are told

**Files:**
- Modify: `autoteam/roster.py`, `autoteam/goals.py`, `autoteam/agents.py`, `autoteam/landing.py`, `autoteam/system/linux.py`, `autoteam/system/windows.py`, `docs/teams.md`
- Test: `tests/test_goals.py` (new), `tests/compare.py`

**Interfaces:**
- Produces: `Team.tests: str`, what an agent types to run the tests, right with and without `T heavy` before it; `roster.has_make_test(gate) -> bool`; in both modules of `system` the words `AS_ADMIN`, `NO_CHANGES`, `IN_THE_WAY`, `BE_ADMIN`.

It comes first because it changes what each later comparison shows. In `compare.py` the gates of the scenarios get a `make test` that never runs, so that the texts stay the same; one new scenario, `goals-of-another-gate`, has a gate without it, and its difference is meant.

- [ ] **Step 1: The tests.** `git apply docs/superpowers/plans/2026-12-31-windows-teams-part-2/task-1-tests.patch`, then `tests.test_goals` on Linux. Expected: FAIL, `'Team' object has no attribute 'tests'`.
- [ ] **Step 2: The gate's name and the words:**

```diff
--- a/autoteam/roster.py
+++ b/autoteam/roster.py
@@ -9,7 +9,7 @@ from typing import NamedTuple
 from .board import read, write
 from .gitrepo import Stop, git, here
 from .system import units
-from .texts import q
+from .texts import q, quoted
 
 route = importlib.import_module("team-route")  # no name an import statement takes
 TEAM_HOME = os.environ.get("AUTO_TEAM_HOME") or os.path.expanduser("~/.omp/auto-team").replace(os.sep, "/")
@@ -184,6 +184,21 @@ class Team(NamedTuple):
     gate_timeout: int = 0  # minutes, 0 for no limit
     land_max: int = 6
 
+    @property
+    def tests(self):
+        """What agents are told to run on an item, as they type it: `make test` if the fast gate has that in it, as the rest of such a
+        gate (isolation tests, builds, a browser's) is too much for every item; else all of the gate. Whole, also behind `T heavy`,
+        which takes a program and its arguments."""
+        gate = self.fast_gate
+        if has_make_test(gate):
+            return "make test"
+        return gate if re.fullmatch(r"(?!\w+=)[\w@%+.,:/=-]+( +[\w@%+.,:/=-]+)*", gate) else f"bash -c {quoted(gate)}"
+
+
+def has_make_test(gate):
+    """Whether a gate has `make test` as a command of its own: not as a part of `make test-isolation`."""
+    return bool(re.search(r"(?<![\w./-])make test(?![\w./:-])", gate))
+
 
 def team_file(repo):
     return os.path.join(TEAM_HOME, os.path.basename(repo) + ".team")
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -515,3 +515,12 @@ def timed_out(status):
 def shell(command):
     """What runs a roster's command line."""
     return ["bash", "-c", command]
+
+
+# The words of the agents' rule on the host (goals.py) that are this system's own.
+AS_ADMIN = "sudo, su, pkexec or any other way to act as root"
+NO_CHANGES = """\
+setenforce or SELinux changes, no chmod/chown outside the repo, no packages, no system services or
+  files under /etc or /usr"""
+IN_THE_WAY = "podman, user namespaces, SELinux, permissions"
+BE_ADMIN = "use sudo"
--- a/autoteam/system/windows.py
+++ b/autoteam/system/windows.py
@@ -852,6 +852,16 @@ def agents_path():
     return ";".join(p for p in parts if p)
 
 
+# The words of the agents' rule on the host (goals.py) that are this system's own.
+AS_ADMIN = "runas, sudo, gsudo, Start-Process -Verb RunAs or any other way to act as administrator"
+NO_CHANGES = """\
+registry, firewall, Defender or execution policy changes, no icacls/takeown outside the repo, no
+  installing of programs (winget, choco, scoop, an .msi), no services or scheduled tasks, no files under
+  C:/Windows or C:/Program Files"""
+IN_THE_WAY = "permissions, Defender, Docker Desktop, virtualisation"
+BE_ADMIN = "act as administrator"
+
+
 # ---- the autopilot ----
 def start_pilot(name, program):
     """Part 2 has it."""
```

- [ ] **Step 3: The texts:**

```diff
--- a/autoteam/agents.py
+++ b/autoteam/agents.py
@@ -320,7 +320,7 @@ def review():
 --- you are reviewing {e.item} ---{again}
 1. Commit or stash anything in your worktree, then: git switch -c review/{e.item} {e.branch} && git rebase main
    (resolve any conflicts so the item still does what its note says).
-2. {SELF} heavy make test must be green. Check the change against {e.item}'s acceptance criterion in the
+2. {SELF} heavy {team(h).tests} must be green. Check the change against {e.item}'s acceptance criterion in the
    backlog, and fix small problems with extra commits on review/{e.item} (never a leaked key: reject it,
    as your leaked key rule says).
 3. Then: {SELF} reviewed {e.item} "<what you checked or fixed, what the integrator must still verify live>"
--- a/autoteam/goals.py
+++ b/autoteam/goals.py
@@ -1,9 +1,10 @@
 """What an agent is told when it starts: its role, with the rules it needs, and what its advisors watch for."""
+import os
 import re
 
 from .board import read
 from .roster import agent_dir
-from .system import agents_path
+from .system import AS_ADMIN, BE_ADMIN, IN_THE_WAY, NO_CHANGES, PROGRAM, agents_path
 from .texts import SELF
 
 # The wording holds what was learnt from real runs, and every request of an agent carries all of it: change a line only
@@ -80,10 +81,9 @@ branch that does, `T land` leaves such an item out (PROTECTED: run the `T reject
 the top of the blockers file."""
 
 
-HOST_RULE = """\
-- NEVER use sudo, su, pkexec or any other way to act as root, and never change the host: no
-  setenforce or SELinux changes, no chmod/chown outside the repo, no packages, no system services or
-  files under /etc or /usr. If the host blocks you (podman, user namespaces, SELinux, permissions),
+HOST_RULE = f"""\
+- NEVER use {AS_ADMIN}, and never change the host: no
+  {NO_CHANGES}. If the host blocks you ({IN_THE_WAY}),
   stop debugging it: record the exact error as a blocker and work on something else. The machine's
   owner fixes the host."""
 
@@ -167,11 +167,11 @@ Every time you finish a step, work in this order:
       branches `git branch --merged team/batch` lists. Otherwise `git switch -C team/batch main`.
       For each queued item, oldest first: review it
       (`git log/diff main...<branch>` and its note), `git merge --no-ff <branch>`, where <branch> is the
-      entry's `branch:` line (resolve conflicts yourself), and run `make test`. If the item is wrong or
-      `make test` fails, undo that merge (`git reset --hard ORIG_HEAD`) and `T reject <item> "<reason>"`.
+      entry's `branch:` line (resolve conflicts yourself), and run `{team.tests}`. If the item is wrong or
+      `{team.tests}` fails, undo that merge (`git reset --hard ORIG_HEAD`) and `T reject <item> "<reason>"`.
       Entries marked `reviewed-by:` were already rebased onto main, conflict-resolved, tested with
-      `make test` and reviewed by another agent on a `review/<item>` branch: prefer them, just skim
-      them, and run `make test` once after merging them rather than after each one.
+      `{team.tests}` and reviewed by another agent on a `review/<item>` branch: prefer them, just skim
+      them, and run `{team.tests}` once after merging them rather than after each one.
    b. Run the full live gates ONCE on team/batch: build, stack, integration, isolation, and every browser
       or live check the batch's notes ask for.
    c. If they pass: record each item's evidence in the progress file on team/batch and commit, then
@@ -223,9 +223,9 @@ Rules:
 - NEVER run containers or anything that starts them: no docker/podman/compose, and no `make` targets
   that build images or start/stop the stack (dev, up, build, down, reset, clean, wait, restart, health,
   test-integration, test-isolation, e2e, sim-day, *-image and the like). They would clash with the
-  integrator's stack. Allowed: editing, `make test` (lint, typecheck, unit), frontend install/typecheck/
+  integrator's stack. Allowed: editing, `{team.tests}` (lint, typecheck, unit), frontend install/typecheck/
   build, and other checks that need no containers.
-- Run heavy commands through `T heavy` (e.g. `T heavy make test`): it waits for one of a few shared CPU
+- Run heavy commands through `T heavy` (e.g. `T heavy {team.tests}`): it waits for one of a few shared CPU
   slots, so {len(team.agents) - 1} agents don't overload the machine at once.
 - CI (GitHub Actions) items are claimable by anyone: read failed runs with `gh run list` / `gh run view <id> --log-failed`,
   fix the workflow or code, reproduce what you can without containers, then prove it on GitHub: push
@@ -242,7 +242,7 @@ Rules:
 - Subagents are disabled. Never stop to ask questions."""
 
 
-def claim_steps(a):
+def claim_steps(team, a):
     """For builders and reviewers: the claim-and-build steps, numbered from a."""
     return f"""\
 {a}. `T todo` lists the items you can claim now: open, unclaimed, every `needs:` item DONE on main, and
@@ -254,18 +254,18 @@ def claim_steps(a):
    Items tagged [stack] are yours too: write the code, unit tests and any live/integration/e2e tests
    without running containers (run the ones that need no stack yourself), and in the submit note give the integrator the exact live commands to run
    and what they must show. The integrator runs them in its batch gate.
-{a + 1}. `git switch -c team/<item> main`, write the tests first, implement the item, get `T heavy make test`
+{a + 1}. `git switch -c team/<item> main`, write the tests first, implement the item, get `T heavy {team.tests}`
    green, commit (`feat(<item>): ...`), then `git rebase main`.
 {a + 2}. `T submit <item> "<what changed, how it was tested, what the integrator must check live>"`, then go
    straight back to step 1. Don't wait for the review."""
 
 
-def review_step(a):
+def review_step(team, a):
     """For builders, reviewers and auditors: reviewing a queued item, as step a."""
     return f"""\
 {a}. `T review` hands you the oldest queued item that isn't yours and isn't being reviewed. Follow its
    instructions: rebase it onto main on a `review/<item>` branch, resolve conflicts, get
-   `T heavy make test` green, check it against the item's acceptance criterion and fix small problems.
+   `T heavy {team.tests}` green, check it against the item's acceptance criterion and fix small problems.
    Then `T reviewed <item> "<notes>"`, or, if it needs real rework, `T reject <item> "<specific reason>"`
    (it goes back to its author). Then go back to step 1."""
 
@@ -305,15 +305,15 @@ Loop:
 """
     if agent.kind == "builder":
         return head + f"""\
-{claim_steps(2)}
-{review_step(5)}
+{claim_steps(team, 2)}
+{review_step(team, 5)}
 6. If there is nothing to claim, nothing to review and your inbox is empty, run `T wait` (it returns as
    soon as something turns up, or after 5 minutes) and go back to step 1.
 Stop only when `T todo` says the backlog is finished, `T review` finds nothing and your inbox is empty."""
     if agent.kind == "reviewer":
         return head + f"""\
-{review_step(2)}
-{claim_steps(3)}
+{review_step(team, 2)}
+{claim_steps(team, 3)}
 6. If there is nothing to review, nothing to claim and your inbox is empty, run `T wait` (it returns as
    soon as something turns up, or after 5 minutes) and go back to step 1.
 Reviewing comes first: other agents' work waits on you. Never review your own items.
@@ -339,14 +339,14 @@ review fix. Stop only when `T todo` says the backlog is finished and the queue h
     # auditor
     return head + f"""\
 2. `T audit` shows the commits gated onto main since your last audit. Check them in your worktree
-   (`git switch --detach main`): run `T heavy make test`; compare each DONE item with its acceptance
+   (`git switch --detach main`): run `T heavy {team.tests}`; compare each DONE item with its acceptance
    criterion and the spec; look for spec drift (changes not recorded in the decisions file), progress
    claims without a passing test, tests that assert nothing, regressions, and security or tenant-safety
    gaps. Then `T audited`.
 3. Report each real finding, with evidence, to the integrator: `T tell {team.agents[0].name} "<item or commit: what is
    wrong, the evidence, the fix you suggest>"`. Don't fix it yourself and don't edit the backlog files;
    the integrator turns findings into backlog items.
-{review_step(4)}
+{review_step(team, 4)}
 5. With nothing to audit or review, claim an item in your lanes as in a builder's loop (`T todo`,
    `T claim`, branch, tests, `T submit`).
 6. Otherwise run `T wait` and go back to step 1.
@@ -418,7 +418,7 @@ def watchdog(team, kind, goal_file):
 You advise one agent of an autonomous team that builds this repo without a human watching.
 Its full role, rules and the project goal are in {goal_file}; read it when you need to check something.
 Only flag what matters: quote the evidence and give the concrete next step in a sentence or two.
-Never tell it to stop, to wait for a human, or to use sudo. Don't repeat a note it has acted on.
+Never tell it to stop, to wait for a human, or to {BE_ADMIN}. Don't repeat a note it has acted on.
 """
     stopped = focus + """\
 It has just stopped. If its goal isn't finished, or the last piece of work is untested,
@@ -427,7 +427,7 @@ unsubmitted or off-scope, raise a concern with the exact next step (often: T wai
     working = focus + "Review its recent turns while it works. Stay quiet when it's on track.\n"
     says = "    enabled: false\n" if model == "off" else f'    model: "{model}"\n' if model else ""
     out = f"""\
-# Written by auto-team.sh from the roster; rewritten on every start.
+# Written by {os.path.basename(PROGRAM[-1])} from the roster; rewritten on every start.
 instructions: |
 {indented(shared, 2)}advisors:
   - name: steerer
--- a/autoteam/landing.py
+++ b/autoteam/landing.py
@@ -297,7 +297,7 @@ def land_batch(*items):
             n = git("rev-list", "--count", "HEAD..main", check=True).stdout.rstrip("\n")
             if git("merge", "-q", "--no-edit", "-m", f"merge main into {branch}", "main").returncode:
                 git("merge", "--abort")
-                raise Stop(f"main gained {n} commit(s) that conflict with {branch}: git merge main, resolve, make test, then T land-batch again")
+                raise Stop(f"main gained {n} commit(s) that conflict with {branch}: git merge main, resolve, {t.tests}, then T land-batch again")
             print(f"merged {n} new commit(s) from main into {branch} (fast-lane landings, already gated)")
         # main moves to this commit, whatever the page check does to the checkout after it.
         base, head = (git("rev-parse", at, check=True).stdout.rstrip("\n") for at in ("main", "HEAD"))
```

- [ ] **Step 4: `docs/teams.md`:**

```diff
--- a/docs/teams.md
+++ b/docs/teams.md
@@ -62,7 +62,8 @@ More on [`architect`](architect.md), [`doctor`](doctor.md), [`view`, `status`, `
 The role prompts assume a few conventions. Adapt your repo to them, or edit the prompts in
 `autoteam/goals.py`:
 
-- **`make test`** runs the fast checks (lint, types, unit tests) without containers.
+- **`make test`** runs the fast checks (lint, types, unit tests) without containers. If your `@fast-gate` has no
+  `make test` in it, the agents are told to run the whole gate on each item instead.
 - **Slow or live checks** (image builds, a compose stack, integration, browser tests against the stack)
   are run only by the integrator. The others are told never to start containers. If some of your browser
   tests stub the backend, give them a command that needs no stack and add it to `@fast-gate`: those items
```

- [ ] **Step 5: Run on Linux** `tests.test_goals tests.test_agents tests.test_landing tests.test_plan tests.test_lint` and the whole of `tests/compare.py /tmp/ao-part1` (a checkout of `d32bc0f`). Expected: OK; 565 steps, 0 differ, one meant. **On Windows** `tests.test_goals tests.test_agents`. Expected: OK.
- [ ] **Step 6: Commit** `feat(team): agents are told the team's own tests, and the host rule names what this system has`

---

### Task 2: `status` on Windows, and the tests' environment

**Files:**
- Modify: `team-state.py`, `autoteam/system/linux.py`, `autoteam/system/windows.py`
- Create: `tests/windows/shared/autoteam`
- Test: `tests/harness.py`, `tests/fakes/omp`, `tests/windows/fake_schtasks.py`, `tests/test_status.py`

**Interfaces:**
- Produces in `system`: `lock_held(path) -> bool` and `server_alive(server) -> bool`, beside `terminal_alive(server, session)`; `ANSWER = 3`. On Linux the code moves from `team-state.py` word for word.
- Produces for the tests: `Env.wrap(name, text) -> PATH`, `Env.pilot_on()`, `Env.planner`, `Env.with_agents_path()`, `Env.stand_in()`; `PilotEnv` with `begin`, `pilot`, `sessions`, `asked_of_pilot`; `asks(what, name)`, `tell(p, sig)`, `alive(pid)`, `kill(p)`, `suspend(p)`, `Pipe`; `fake_program(path, script)`, whose script gets its arguments as they were written.

Two things a reviewer should know. `lock_held` on Windows reads the locked byte, which is refused while somebody has the lock; so a look can never make a `start` be refused. And the fake Task Scheduler starts programs without any input or output, as the real one does: given `NUL`, `conhost --headless` starts nothing and says 0 (task 5).

- [ ] **Step 1: The tests.** Apply `task-2-tests.patch`; `tests.test_status` on Linux. Expected: ERROR, `cannot import name 'server_alive' from 'autoteam.system'`.
- [ ] **Step 2: What `status` asks:**

```diff
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -79,7 +79,30 @@ def lock_directory(path):
         os.close(fd)
 
 
-ANSWER = 3  # seconds a tmux server has to answer (team-state.py has the same)
+def lock_held(path):
+    """Whether somebody holds the lock on a file or directory. Read from /proc/locks, so looking can't get in the way."""
+    try:
+        ino = os.stat(path).st_ino
+        with open("/proc/locks") as f:
+            return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
+    except OSError:
+        return False
+
+
+ANSWER = 3  # seconds a tmux server has to answer: one that hangs must not hold up status or the view for good
+
+
+def server_alive(server):
+    """Whether a tmux server of that name listens: one connect, no process. It may have outlived its sessions (terminal_alive)."""
+    with socket.socket(socket.AF_UNIX) as s:
+        s.settimeout(1)
+        try:
+            s.connect(os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server))
+            return True
+        except (TimeoutError, BlockingIOError):  # it hangs, and so many have asked it that it takes no more
+            return True
+        except OSError:
+            return False
 
 
 def terminal_alive(server, session):
--- a/autoteam/system/windows.py
+++ b/autoteam/system/windows.py
@@ -6,6 +6,7 @@ import contextlib
 import ctypes
 import errno
 import functools
+import glob
 import msvcrt
 import os
 import posixpath
@@ -128,8 +129,22 @@ def lock_directory(path):
             f.close()
 
 
+def lock_held(path):
+    """Whether somebody holds the lock on a file or directory. A byte that is locked can't be read, and reading takes no lock itself, so
+    looking can't get in the way."""
+    try:
+        with open(os.path.join(path, ".lock") if os.path.isdir(path) else path, "rb", buffering=0) as f:
+            f.seek(FAR)
+            f.read(1)
+    except PermissionError:
+        return True
+    except OSError:
+        return False
+    return False
+
+
 # ---- terminal sessions ----
-ANSWER = 3  # seconds a psmux server has to answer (team-state.py has the same)
+ANSWER = 3  # seconds a psmux server has to answer
 
 
 @functools.cache
@@ -149,6 +164,13 @@ def tmux(server, *args, **options):
                           env=environment(PSMUX_NO_WARM="1"), **{"stdout": subprocess.PIPE, **options})
 
 
+def server_alive(server):
+    """Whether a psmux server of that name has been started and has not ended: no process. One that was killed has left its file, which only the
+    next question to it takes away (terminal_alive)."""
+    at = os.environ.get("PSMUX_DATA_DIR") or os.path.expanduser(r"~\.psmux")
+    return bool(glob.glob(f"{glob.escape(os.path.join(at, label(server)))}__*.port"))
+
+
 def terminal_alive(server, session):
     """Whether a psmux server of that name has that session. One that hangs counts as running: it has not said no."""
     try:  # without a pipe: what a server that hangs has started may hold it open, and that has no time limit
--- a/team-state.py
+++ b/team-state.py
@@ -16,7 +16,6 @@ import os
 import hashlib
 import re
 import select
-import socket
 import statistics
 import subprocess
 import sys
@@ -26,6 +25,9 @@ sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
 import omp_session as omp  # noqa: E402
 import importlib  # noqa: E402
 
+from autoteam.roster import safe  # noqa: E402
+from autoteam.system import ANSWER, lock_held, server_alive as alive, terminal_alive  # noqa: E402
+
 route = importlib.import_module("team-route")
 backlog = route.backlog
 rate = importlib.import_module("team-rate")
@@ -51,47 +53,13 @@ def mtime(*parts):
 
 
 def git(repo, *args):
-    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
+    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, encoding="utf-8", errors="replace")
     return r.stdout if r.returncode == 0 else ""
 
 
-def safe(name):  # autoteam/roster.py's safe()
-    return re.sub(rb"[^A-Za-z0-9_-]", b"_", os.fsencode(name)).decode().rstrip("_")  # bytes, like tr
-
-
-def alive(server):
-    """Is a tmux server listening? One connect, no process."""
-    path = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server)
-    with socket.socket(socket.AF_UNIX) as s:
-        s.settimeout(1)
-        try:
-            s.connect(path)
-            return True
-        except (TimeoutError, BlockingIOError):  # it hangs, and so many have asked it that it takes no more
-            return True
-        except OSError:
-            return False
-
-
 ASK_AGAIN = 30  # seconds for which a server that had its session is taken to have it still
 
 
-def has_session(server, session):
-    """Whether a tmux server has that session: one can outlive its last session, for days, and the view's mirrors start one
-    for a moment when they look for an agent that is down. One that hangs has not said no, and its agent may still be at work."""
-    return alive(server) and tmux(server, "has-session", "-t", session).returncode in (0, NO_ANSWER)
-
-
-def lock_held(path):
-    """Does somebody hold the flock on a file or directory? Read from /proc/locks, so looking can't get in the way."""
-    try:
-        ino = os.stat(path).st_ino
-        with open("/proc/locks") as f:
-            return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
-    except OSError:
-        return False
-
-
 class Session:
     """An agent's newest session, read incrementally: each update parses only what was appended."""
     FIRST = 32 << 20  # read at most this much of a session that's new to us
@@ -324,7 +292,7 @@ class Team:
             self.seen_up.pop(run, None)
             return False
         if time.time() - self.seen_up.get(run, 0) > ASK_AGAIN:
-            if not has_session("auto-" + run, run):
+            if not terminal_alive("auto-" + run, run):
                 self.seen_up.pop(run, None)
                 return False
             self.seen_up[run] = time.time()
@@ -527,14 +495,13 @@ def label(a):
     return omp.clean(" · ".join(p for p in parts if p), 70).replace("#", "♯")
 
 
-ANSWER = 3  # seconds an agent's tmux server has to answer, as in autoteam/system/linux.py: one that hangs must not hold up status or the view for good
-NO_ANSWER = 124  # then this is the status, as timeout has it
+NO_ANSWER = 124  # the status of a tmux server that has not answered in time, as timeout has it
 
 
 def tmux(server, *args):
     argv = ["tmux", "-L", server, *args]
     try:
-        return subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=ANSWER)
+        return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", timeout=ANSWER)
     except OSError as ex:
         return subprocess.CompletedProcess(argv, 127, "", str(ex))
     except subprocess.TimeoutExpired:
```

- [ ] **Step 3: Run on Linux** `tests.test_status tests.test_team tests.test_ui tests.test_doctor tests.test_habits tests.test_steer`. **On Windows** `tests.test_habits tests.test_claims tests.windows.test_windows_runner`. Expected: OK.
- [ ] **Step 4: Commit** `feat(windows): status sees the team's terminals and locks, and the tests run what Linux starts by scripts`

---

### Task 3: Doctor and the planner

**Files:**
- Modify: `autoteam/doctor.py`, `autoteam/architect.py`, `autoteam/planner.py`, `autoteam/pilot.py` (the planner's name only), `autoteam/board.py`, `autoteam/steering.py`, `autoteam/gitrepo.py`, `autoteam/roster.py`, `team-route.py`, `autoteam/system/limit.py`, `autoteam/system/linux.py`, `autoteam/system/windows.py`
- Test: `tests/windows/test_doctor.py` (new), `tests/test_doctor.py`, `tests/test_plan.py`

**Interfaces:**
- Consumes: `has_make_test` (task 1); `fake_program`, `with_agents_path`, `alive`, `tell` (task 2).
- Produces in `system`: `PLANNER: list[str]`, `PLAN_TYPED`, `PLAN_NAME`; `as_agents(*without) -> list[str]`, what runs a command with the agents' `PATH` and without the variables named; `run_given(argv, text, **options)`, `run_apart` for a command that takes a long text; `which(name)`, `removable(path)`, `login_hint(said)`; `OTHER_GATE`, `FILE_MODES`, `NO_WINDOW`, `KILL`.
- Produces in `doctor`: `check_gate(roster, report)`, `lacks_make(roster) -> str`; in `roster`: `is_generated(path)`.

`check_gate` judges the gate's first program, and `make` if the gate has a `make test` anywhere. It judges no other command of a chain, because an earlier one can bring the program (`. .venv/bin/activate && pytest`), and a false refusal is worse than a gate that fails under `--gate`. An architect is refused only for a missing `make`: a script that the gate names and that isn't there yet is the architect's to write.

- [ ] **Step 1: The tests.** Apply `task-3-tests.patch`. On Windows `tests.windows.test_doctor`. Expected: most of its 17 tests FAIL: nothing says anything about the gate, `system` has no `which` and no `run_given`, the planner gives its prompt as an argument. On Linux `tests.test_doctor.Checks`. Expected: one FAIL, `bad name '\ufefflead'`.
- [ ] **Step 2: What `system` offers:**

```diff
--- a/autoteam/system/limit.py
+++ b/autoteam/system/limit.py
@@ -1,11 +1,12 @@
-"""limit.py <seconds | gently> <command...>: run a command on Windows with a time limit, or at a low priority, and end as it ends."""
+"""limit.py <seconds | gently | agents <PATH> <variable,...>> <command...>: run a command on Windows with a time limit, at a low
+priority, or as the agents would (as_agents), and end as it ends."""
 import os
 import signal
 import sys
 
 signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl-C ends it without a word: its output may be a gate's log
 sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
-from autoteam.system.windows import run_limited, run_through  # noqa: E402
+from autoteam.system.windows import run_as_agents, run_limited, run_through  # noqa: E402
 
 how, *argv = sys.argv[1:]
-os._exit(run_through(argv) if how == "gently" else run_limited(how, *argv))
+os._exit(run_through(argv) if how == "gently" else run_as_agents(*argv) if how == "agents" else run_limited(how, *argv))
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -3,6 +3,7 @@ import contextlib
 import fcntl
 import os
 import re
+import shutil
 import signal
 import socket
 import subprocess
@@ -17,6 +18,7 @@ RUNNER = [os.path.join(ROOT, "auto-omp.sh")]  # what starts and stops one agent
 PYTHON = PYTHON3 = "python3"  # what runs the team's scripts, and as the agents' commands name it
 UTF8 = {}  # what a Python script needs in its environment to read and print UTF-8: nothing here, the locale says it
 PAGE_CHECK = True  # whether team-render.py works here
+KILL = "kill -9"  # what ends a process that heeds nothing
 INSTALL_PYTHON = "install one there, or link one as ~/.local/bin/python3, where the agents look first"
 
 
@@ -540,6 +542,19 @@ def shell(command):
     return ["bash", "-c", command]
 
 
+# ---- the checks, the planner, and what agents are told ----
+PLANNER = [os.path.join(ROOT, "auto-plan.sh")]  # how the planner is started
+PLAN_TYPED, PLAN_NAME = PLANNER[0], "auto-plan.sh"  # what the operator types for it, and what it is called
+FILE_MODES = True  # whether a script must be marked as one that may be run
+OTHER_GATE = ""  # the line for a roster whose gate can't be started here: "", as only a landing or --gate finds that out
+NO_WINDOW = {}  # what keeps git from asking for a password in a window: nothing here needs it
+
+
+def login_hint(said):
+    """What to do about a push that git says needs a login: nothing here that its own words don't say."""
+    return ""
+
+
 # The words of the agents' rule on the host (goals.py) that are this system's own.
 AS_ADMIN = "sudo, su, pkexec or any other way to act as root"
 NO_CHANGES = """\
@@ -547,3 +562,23 @@ setenforce or SELinux changes, no chmod/chown outside the repo, no packages, no
   files under /etc or /usr"""
 IN_THE_WAY = "podman, user namespaces, SELinux, permissions"
 BE_ADMIN = "use sudo"
+
+
+def which(name):
+    """Where a program of that name is on this program's PATH, None if it isn't."""
+    return shutil.which(name)
+
+
+def removable(path):
+    """Take away what alone keeps a file from being removed. Whether to try again: never here, where that is its directory's matter."""
+    return False
+
+
+def as_agents(*without):
+    """What runs a command as an agent's session would, whoever runs this: with the agents' PATH, and without the variables named."""
+    return ["env", *(word for name in without for word in ("-u", name)), f"PATH={agents_path()}"]
+
+
+def run_given(argv, text, **options):
+    """run_apart for a command that takes a long text, here as its last argument."""
+    return run_apart([*argv, text], **options)
--- a/autoteam/system/windows.py
+++ b/autoteam/system/windows.py
@@ -16,6 +16,7 @@ import shutil
 import signal
 import subprocess
 import sys
+import tempfile
 import threading
 import time
 import winreg
@@ -33,7 +34,8 @@ RUNNER = [shutil.which("pwsh") or "pwsh", "-NoLogo", "-NoProfile", "-ExecutionPo
 PYTHON3 = "python"  # as the agents' commands name it
 UTF8 = {"PYTHONIOENCODING": "utf-8"}  # what a Python script needs in its environment to read and print UTF-8: else it takes the account's code page
 PAGE_CHECK = False  # whether team-render.py works here
-INSTALL_PYTHON = "winget install Python.Python.3.12"
+KILL = "Stop-Process -Force -Id"  # what ends a process that heeds nothing: PowerShell's, as Git's kill knows only its own numbers
+INSTALL_PYTHON = "install it, then open a new window: winget install Python.Python.3.12"
 kernel = ctypes.WinDLL("kernel32", use_last_error=True)
 ntdll = ctypes.WinDLL("ntdll")
 for name, result, *takes in (
@@ -866,12 +868,30 @@ def become(argv):
 
 
 def agents_path():
-    """The PATH that the agents' tasks run with: the account's."""
+    """The PATH that the agents' tasks run with: the account's, and before it the folder of the Python that runs this, if the account's
+    has no `python`, or only the one that opens the Store (auto-omp.ps1 does the same)."""
     parts = []
     for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")):
         with contextlib.suppress(OSError), winreg.OpenKey(root, key) as k:
             parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).strip(";"))
-    return ";".join(p for p in parts if p)
+    path = ";".join(p for p in parts if p)
+    python = shutil.which(PYTHON3, path=path)
+    if not python or opens_store(python):
+        path = f"{os.path.dirname(PYTHON)};{path}".replace("/", "\\")
+    return path
+
+
+# ---- the checks, the planner, and what agents are told ----
+PLANNER = [*PROGRAM, "__plan"]  # how the planner is started
+PLAN_TYPED, PLAN_NAME = f"{TYPED} __plan", "autoteam __plan"  # what the operator types for it, and what it is called
+FILE_MODES = False  # whether a script must be marked as one that may be run: Git's bash runs each that is there
+OTHER_GATE = "@fast-gate python -m unittest"  # the line for a roster whose gate can't be started here: Windows has no make, the usual one
+NO_WINDOW = {"GCM_INTERACTIVE": "never"}  # what keeps git from asking for a password in a window: its credential manager heeds no GIT_TERMINAL_PROMPT
+
+
+def login_hint(said):
+    """What to do about a push that git says needs a login, if these are the words of Windows' credential manager when it may not ask (NO_WINDOW)."""
+    return " (no login is saved: run 'git push --dry-run origin main' once by hand in this repository, and sign in)" if "user interactivity has been disabled" in said else ""
 
 
 # The words of the agents' rule on the host (goals.py) that are this system's own.
@@ -884,6 +904,48 @@ IN_THE_WAY = "permissions, Defender, Docker Desktop, virtualisation"
 BE_ADMIN = "act as administrator"
 
 
+def opens_store(program):
+    """Whether it is the python.exe or python3.exe that Windows has where none is installed, which only names the Store."""
+    return bool(re.search(r"\\WindowsApps\\python3?\.exe$", program, re.I)) and subprocess.run(
+        [program, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW).returncode != 0
+
+
+def which(name):
+    """Where a program of that name is on this program's PATH, None if it isn't."""
+    found = shutil.which(name)
+    return None if found and opens_store(found) else found
+
+
+def removable(path):
+    """Take away what alone keeps a file from being removed, here that it is read-only. Whether to try again."""
+    os.chmod(path, 0o600)
+    return True
+
+
+def as_agents(*without):
+    """What runs a command as an agent's session would, whoever runs this: with the agents' PATH and the PYTHONUTF8 that auto-omp.ps1
+    gives them, and without the variables named. Not `PATH=... command` in Git's bash: that takes the ; and : of a Windows PATH for its own."""
+    return [sys.executable, "-S", LIMIT, "agents", agents_path(), ",".join(without)]
+
+
+def run_as_agents(path, without, *argv):
+    """What limit.py does for it."""
+    for name in without.split(","):
+        os.environ.pop(name, None)
+    os.environ.update(PATH=path, PYTHONUTF8="1")
+    return run_through(argv)
+
+
+def run_given(argv, text, **options):
+    """run_apart for a command that takes a long text, here as its input: a command line has at most 32,767 characters, and what a
+    planner is told grows with the project's roadmap. From a file: a pipe would have to be written while the command is waited for."""
+    with tempfile.TemporaryFile() as f:
+        f.write(text.encode("utf-8", "surrogateescape"))
+        f.seek(0)
+        with Apart(argv, stdin=f, **options) as command:
+            return command.wait()
+
+
 # ---- the autopilot ----
 def start_pilot(name, program):
     """Part 2 has it."""
```

- [ ] **Step 3: `doctor` and the architect:**

```diff
--- a/autoteam/architect.py
+++ b/autoteam/architect.py
@@ -8,6 +8,7 @@ import time
 
 from .board import drop, read, write
 from .budget import fits, live_runs
+from .doctor import lacks_make
 from .gitrepo import Stop, git, newest_cycle
 from .goals import architect_goal
 from .life import LEFT, OMP, choose_roster, contents, create, habits_or_without, kept_settings, only_one, run_settings, runner
@@ -85,7 +86,7 @@ def begin(top, home, brief, spec, hold):
             os.environ["AUTO_OMP_CONFIG"] = os.path.realpath(overlay)
         os.chdir(top)
         roster = Roster(new)
-        wrong, size = roster.habits(top).why, len(roster.agents)
+        wrong, size = roster.habits(top).why or lacks_make(roster), len(roster.agents)
         if wrong:
             raise Stop(f"roster: {wrong}")
         # Nothing may be running on this repository: the architect works in the main checkout.
--- a/autoteam/doctor.py
+++ b/autoteam/doctor.py
@@ -12,8 +12,9 @@ import tempfile
 from .board import clear, drop, read, write
 from .gates import leaving_nothing, render_check, split
 from .gitrepo import Stop, backlog_ref, git, here, push_error
-from .roster import SPACE, TEAM_HOME, Roster, Team, check_roster, load_team, repo_root, team_file
-from .system import INSTALL_PYTHON, PAGE_CHECK, PYTHON, PYTHON3, ROOT, UTF8, agents_path, cleaning_up, environment, gently, held_back, limited, output_of, run_apart, shell, timed_out, within
+from .roster import SPACE, TEAM_HOME, Roster, Team, check_roster, has_make_test, is_generated, load_team, repo_root, team_file
+from .system import (FILE_MODES, INSTALL_PYTHON, NO_WINDOW, OTHER_GATE, PAGE_CHECK, PYTHON, PYTHON3, ROOT, UTF8, agents_path, as_agents, cleaning_up, environment, gently,
+                     held_back, limited, output_of, run_apart, shell, timed_out, which, within)
 from .texts import SELF, q
 
 USAGE = "doctor <repo> [@roster-file] [--gate | --handoff]"
@@ -94,10 +95,11 @@ def checks(repo, roster, mode, report):
         check_docker(stack, report)
     if roster:
         for tool in split(r.value("needs").split("#")[0]):
-            if shutil.which(tool):
+            if which(tool):
                 report.say("ok", f"tools: {tool} is on PATH")
             else:
                 report.say("FAIL", f"tools: '{tool}' (@needs in the roster) is not on PATH; install it before the start, or every agent that misses it installs its own")
+        check_gate(r, report)
         if r.value("render") and not PAGE_CHECK:
             report.say("FAIL", "page check: there is none on this system, so nothing would ever land; take the @render lines out of the roster")
         elif r.value("render"):
@@ -121,7 +123,7 @@ def printed_apart(argv, **options):
     with tempfile.TemporaryFile() as f:
         status = run_apart(argv, stdout=f, stderr=f, **options)
         f.seek(0)
-        return status, f.read().decode("utf-8", "surrogateescape").rstrip("\n")
+        return status, f.read().decode("utf-8", "surrogateescape").replace(os.linesep, "\n").rstrip("\n")
 
 
 def check_tree(report):
@@ -218,28 +220,29 @@ def check_backlog(ref, roster, strict, report):
                            "(the error is above)")
     elif "backlog format" not in seen:
         report.say("FAIL", f"backlog format: the check of {name} did not finish, so nothing says the team can read every line of it; the error is above "
-                           "(in a terminal, or in the log of whoever ran this), and it is one of team-backlog.py or of python3 on this machine rather "
+                           f"(in a terminal, or in the log of whoever ran this), and it is one of team-backlog.py or of {PYTHON3} on this machine rather "
                            "than a line to fix: put that right and run this again")
     return stack
 
 
 def check_python(report):
-    """The python3 that the agents' team commands run with (autoteam/): the one on their PATH, not the caller's."""
+    """The Python that the agents' team commands run with (autoteam/): the one on their PATH, not the caller's."""
     path = agents_path()
     fix = f"the team's commands need 3.10 or later; {INSTALL_PYTHON}"
     own = shutil.which(PYTHON3, path=path)
     if not own:
-        report.say("FAIL", f"python: there is no python3 on the agents' PATH ({path}), and {fix}")
+        report.say("FAIL", f"python: there is no {PYTHON3} on the agents' PATH ({path}), and {fix}")
         return
+    own = own.replace(os.sep, "/")
     # Through a shell, which has a status for a python3 that cannot be started at all.
-    status, version = printed([*shell('PATH=$1 exec "$0" -c "$2"'), own, path,
+    status, version = printed([*as_agents(), *shell('exec "$0" -c "$1"'), own,
                                'import sys; print("%d.%d.%d" % tuple(sys.version_info[:3])); sys.exit(sys.version_info < (3, 10))'], stderr=subprocess.DEVNULL)
     if not status:
         report.say("ok", f"python: the agents' {PYTHON3} is {version} ({own})")
     elif version:
-        report.say("FAIL", f"python: the agents' python3 ({own}) is {version}, and {fix}")
+        report.say("FAIL", f"python: the agents' {PYTHON3} ({own}) is {version}, and {fix}")
     else:
-        report.say("FAIL", f"python: the agents' python3 ({own}) does not run (status {status}), and {fix}")
+        report.say("FAIL", f"python: the agents' {PYTHON3} ({own}) does not run (status {status}), and {fix}")
 
 
 def check_push(report):
@@ -251,7 +254,7 @@ def check_push(report):
         return
     url = r.stdout.rstrip("\n")
     status, out = printed(within(30, ["git", "push", "--dry-run", "--no-verify", "origin", "main"]),
-                          stderr=subprocess.STDOUT, env=environment(GIT_TERMINAL_PROMPT="0"))
+                          stderr=subprocess.STDOUT, env=environment(GIT_TERMINAL_PROMPT="0", **NO_WINDOW))
     if not status:
         report.say("ok", f"push: 'git push --dry-run origin main' works ({url})")
     else:
@@ -260,7 +263,7 @@ def check_push(report):
     # GitHub refuses a push that adds or changes a workflow file unless the token has the workflow scope, which a dry
     # run doesn't show: from that commit on, every push of main is rejected.
     if (re.match(r"https://([^/@]*@)?github\.com/", url) and git("ls-tree", "--name-only", "main", ".github/workflows/").stdout
-            and "gh auth git-credential" in git("config", "--get-urlmatch", "credential.helper", url).stdout):
+            and re.search(r"gh(\.exe)?'? auth git-credential", git("config", "--get-urlmatch", "credential.helper", url).stdout)):
         check_scope(report)
 
 
@@ -297,7 +300,7 @@ def check_paths(check, setting, otherwise, roster, report):
         if path.startswith("#"):
             report.say("warn", f"{check}: '{' '.join(paths[i:])}' on the roster's @{setting} line is read as paths: a # starts no comment there; take it out")
             return False
-        if path.startswith("/"):
+        if path.startswith("/") or os.path.isabs(path):
             # git takes the full path of a file in the checkout it runs in, but the agents have checkouts of their own.
             status, why = 128, "it starts at the root of this machine"
         else:
@@ -317,10 +320,10 @@ def empty_tree():
     return git("hash-object", "-t", "tree", os.devnull).stdout.rstrip("\n")
 
 
-def as_agents():
+def as_landings():
     """What runs a command as the team's landings run the page check, whoever runs this: with the agents' PATH, and
     without an AUTO_TEAM_CHROME that only the caller's shell has."""
-    return ["env", "-u", "AUTO_TEAM_CHROME", f"PATH={agents_path()}"]
+    return as_agents("AUTO_TEAM_CHROME")
 
 
 def found(sets, word, runner=()):
@@ -341,22 +344,65 @@ def ask_browser(sets, runner=()):
 SETTING = re.compile(rf"""[A-Za-z_][A-Za-z0-9_]*=([^{SPACE}"']|"[^"]*"|'[^']*')*[{SPACE}]+""")
 
 
+def begins(command):
+    """What stands before a roster's command, its environment (AUTO_TEAM_CHROME=/opt/chromium python3 ...), and its first word."""
+    rest = command
+    while m := SETTING.match(rest):
+        rest = rest[m.end():]
+    return command[:len(command) - len(rest)], split(rest)[0]
+
+
+def check_gate(roster, report):
+    """Where there is no `make`, a gate that cannot start is the usual one, and nothing would ever land. So its first program is looked
+    for before the start, and the `make` that agents are told to use if the gate has a `make test` anywhere."""
+    if not OTHER_GATE:
+        return
+    gate = roster.value("fast-gate", "make test")
+    sets, word = begins(gate)
+    why, mine = cannot_start(sets, word, "fast-gate")
+    if not why and has_make_test(gate):
+        why, mine = cannot_start(sets, "make", "fast-gate")
+    if why:
+        report.say("FAIL", f"gate: {no_gate(roster, why)}")
+    if mine:
+        report.say("warn", f"gate: {mine}")
+
+
+def no_gate(roster, why):
+    """What to do about a gate that cannot start."""
+    if is_generated(roster.path) and not roster.value("fast-gate"):
+        lines = "".join(f"\n      {line}" for line in [*read(roster.path).split("\n")[1:-1], OTHER_GATE])
+        return ("a team from a number of coders has the gate 'make test', and there is no make on the agents' PATH, so nothing would ever land. Save these "
+                f"lines as a file, with the command that runs this project's tests in the last one, and give @<file> instead of the number:{lines}")
+    without = "" if roster.value("fast-gate") else " (what a roster without a @fast-gate line has)"
+    return (f"cannot start: {why}. The roster's gate is '{roster.value('fast-gate', 'make test')}'{without}, and nothing would ever land. Write the line that runs this "
+            f"project's tests into the roster, for example: {OTHER_GATE}")
+
+
+def lacks_make(roster):
+    """What is wrong with a gate that needs `make` where there is none, "" if nothing is. An architect can write the script that a gate
+    names, but not this."""
+    gate = roster.value("fast-gate", "make test")
+    sets, word = begins(gate)
+    if not OTHER_GATE or word != "make" and not has_make_test(gate):
+        return ""
+    why = cannot_start(sets, "make", "fast-gate")[0]
+    return why and no_gate(roster, why)
+
+
 def check_render(roster, report):
     """The roster's @render command as far as it can be told without running it, and its @render-paths. It is looked at as
-    the team's landings run it (as_agents). What only the caller's shell has gets a line of its own."""
-    command = rest = roster.value("render")
+    the team's landings run it (as_landings). What only the caller's shell has gets a line of its own."""
+    command = roster.value("render")
     draws = ""
-    # What stands before the command is its environment (AUTO_TEAM_CHROME=/opt/chromium python3 ...).
-    while m := SETTING.match(rest):
-        rest = rest[m.end():]
-    sets = command[:len(command) - len(rest)]
+    sets, word = begins(command)
     # What is wrong comes before the command: a handoff that gives up on this line shows only its start.
-    why, mine = cannot_start(sets, split(rest)[0])
+    why, mine = cannot_start(sets, word, "render")
     if why:
         why = f"cannot start: {why}"
     elif "team-render.py" in command:
         chrome = os.environ.get("AUTO_TEAM_CHROME", "")
-        status, said = ask_browser(sets, as_agents())
+        status, said = ask_browser(sets, as_landings())
         if status:
             why = f"no browser to draw with: {said.removeprefix('team-render: ')}"
         else:
@@ -385,29 +431,30 @@ def that_changes(roster):
     return f" that changes {paths}" if paths else ""
 
 
-def cannot_start(sets, word):
-    """Why the agents cannot start the program word of the @render command, and what only the caller's shell has of it.
-    sets: the settings before it."""
+def cannot_start(sets, word, setting):
+    """Why the agents cannot start the program word of the roster's command for that setting, and what only the caller's
+    shell has of it. sets: the settings before it."""
     if not re.fullmatch("[A-Za-z0-9_@%+.,:/-]+", word):
         return "", ""  # quotes, a variable, a group: what the shell makes of it shows only when it runs (--gate)
-    if "/" in word and not word.startswith("/"):
+    absolute = word.startswith("/") or os.path.isabs(word)
+    if "/" in word and not absolute:
         on_main = git("ls-tree", "main", "--", word.removeprefix("./")).stdout
-        if on_main.startswith(("100755 ", "120000 ")):
+        if on_main.startswith(("100755 ", "120000 ") if FILE_MODES else ("100", "120000 ")):
             return "", ""
         if on_main.startswith("100644 "):
             return (f"{word} is on main but may not be run; name what runs it first (bash {word}), or make it executable "
                     f"(git update-index --chmod=+x {word}) and commit that"), ""
         return f"main has no file {word}; commit it there, or correct the line", ""
     kind = subprocess.run([*shell('type -t -- "$0"'), word], stdout=subprocess.PIPE).stdout.strip()
-    if kind in (b"builtin", b"keyword") or found(sets, word, as_agents()):
+    if kind in (b"builtin", b"keyword") or found(sets, word, as_landings()):
         return "", ""
     fix = "; install it, or correct the line"
-    if word.startswith("/"):
+    if absolute:
         return f"there is no program {word}{fix}", ""
     path, own, mine = agents_path(), found(sets, word), ""
     if own:
         mine = (f"your shell finds {word} at {own}, on a PATH the agents do not have; install it where they look, or give its directory in the line "
-                f"(@render PATH={own.rpartition('/')[0]}:$PATH {word} ...)")
+                f"(@{setting} PATH={own.rpartition('/')[0]}:$PATH {word} ...)")
     return f"there is no program {word} on the agents' PATH ({path}){' with the settings before it' if sets else ''}{fix}", mine
 
 
@@ -443,7 +490,7 @@ def run_gates(repo, roster, mode, report):
     # what ends the team's alert.) All they print is kept, for whoever has to fix what they fail.
     handoff, runner, on_main, kept = mode == "handoff", [], "on main", ""
     if handoff:
-        runner, on_main = ["env", f"PATH={agents_path()}"], f"on main with the agents' PATH ({agents_path()})"
+        runner, on_main = as_agents(), f"on main with the agents' PATH ({agents_path()})"
         kept = f" All it printed is in {kept_in}/handoff-gate.log."
         os.makedirs(kept_in, exist_ok=True)
         for name in ("gate", "render", "check"):
@@ -477,7 +524,7 @@ def run_gates(repo, roster, mode, report):
     passed, out = run("gate", roster.value("fast-gate", "make test"), f"fix main first, because every landing runs this gate.{kept}")
     if handoff:
         write(f"{kept_in}/handoff-gate.log", out + "\n")
-    if roster.value("render"):
+    if roster.value("render") and PAGE_CHECK:
         check_pages(repo, roster, limit, passed, f"{kept_in}/handoff-render.log" if handoff else "", report)
     command = roster.value("handoff-check")
     if handoff and command:
@@ -510,7 +557,7 @@ def check_pages(repo, roster, limit, gate_passed, keep, report):
     team = Team(repo, "", directory, "", render=command, gate_timeout=limit)
     go(tree)
     check = leaving_nothing(None, lambda: render_check(team, directory, log, "main",
-                                                       lambda argv, **options: run_apart([*as_agents(), *argv], **options)))
+                                                       lambda argv, **options: run_apart([*as_landings(), *argv], **options)))
     go(repo)
     said, kept, cleared = read(log), "", ""
     if keep:
--- a/autoteam/roster.py
+++ b/autoteam/roster.py
@@ -53,7 +53,7 @@ def last_field(text):
 class Roster:
     def __init__(self, path):
         self.path, self.agents, self.values, self.numbers, self.advisors = path, [], {}, {}, {}
-        with open(path, encoding="utf-8", errors="surrogateescape", newline="\n") as f:
+        with open(path, encoding="utf-8-sig", errors="surrogateescape", newline="\n") as f:
             for line in f.read().split("\n"):
                 self._setting(line)
                 self._agent(line.split("#")[0])
@@ -135,7 +135,7 @@ def check_roster(path):
     if not os.path.isfile(path):
         raise Stop(f"no roster file: {path}")
     seen, leads = set(), 0
-    for line in read(path).split("\n"):
+    for line in read(path).removeprefix("\ufeff").split("\n"):  # the mark that some programs on Windows put before a text
         line = line.split("#")[0].strip(SPACE)
         if not line or line.startswith("@"):
             continue
@@ -275,9 +275,17 @@ def team_of(repo, moved=False):
     return load_team(top)
 
 
+GENERATED = "# generated:"
+
+
+def is_generated(path):
+    """Whether a roster is as gen_roster writes it, from a number of coders."""
+    return read(path).startswith(GENERATED)
+
+
 def gen_roster(coders, path):
     with open(path, "w", encoding="utf-8") as f:
-        f.write(f"# generated: an integrator plus {coders} coders\ntester | integrator | * | Tester and integrator\n")
+        f.write(f"{GENERATED} an integrator plus {coders} coders\ntester | integrator | * | Tester and integrator\n")
         f.writelines(f"coder{n} | builder | * | Coder\n" for n in range(1, coders + 1))
 
 
--- a/team-route.py
+++ b/team-route.py
@@ -32,7 +32,7 @@ def load(path):
     """The roster's agents (the integrator first, with id "tester") and its routing lines."""
     r = {"agents": [], "model": {}, "fallback": {}, "route": [], "escalate": 1}
     errors = []
-    with open(path, encoding="utf-8", errors="replace") as f:
+    with open(path, encoding="utf-8-sig", errors="replace") as f:
         lines = [l.split("#")[0].strip() for l in f]
     for l in lines:
         if not l:
```

- [ ] **Step 4: The planner, and the small ones:**

```diff
--- a/autoteam/board.py
+++ b/autoteam/board.py
@@ -9,7 +9,7 @@ import time
 from datetime import datetime
 from typing import NamedTuple
 
-from .system import lock, patiently
+from .system import lock, patiently, removable
 
 
 class Entry(NamedTuple):
@@ -61,8 +61,12 @@ def clear(directory):
     a line for each thing that stays for a reason of its own, not for those it lies in."""
     stay = {}
 
-    def failed(_, path, e):
+    def failed(do, path, e):
         e = e[1] if isinstance(e, tuple) else e  # onerror's
+        if isinstance(e, PermissionError):
+            with contextlib.suppress(OSError):
+                if removable(path):
+                    return do(path)
         inside = e.errno == errno.ENOTEMPTY and any(p.startswith(path + os.sep) for p in stay)
         if not inside and not isinstance(e, FileNotFoundError):  # something still running may remove its files itself
             stay[path] = f"auto-team: cannot remove {path}: {e.strerror or e}"
--- a/autoteam/gitrepo.py
+++ b/autoteam/gitrepo.py
@@ -8,7 +8,7 @@ import tempfile
 import time
 
 from .board import drop, read, write
-from .system import as_shell, environment, held_back, limited, output_until_told
+from .system import as_shell, environment, held_back, limited, login_hint, output_until_told
 from .texts import CALL
 
 
@@ -148,7 +148,7 @@ def push_error(text):
     refs = [l for l in lines if l.startswith(" ! ")]
     errors = [l for l in lines if l.startswith(("fatal:", "error:"))]
     why = refs[-1][3:] if refs else errors[0] if errors else lines[-1] if lines else ""
-    return " ".join(why.split())
+    return " ".join(why.split()) + login_hint(why)
 
 
 def check_no_main_checkout():
--- a/autoteam/pilot.py
+++ b/autoteam/pilot.py
@@ -14,9 +14,9 @@ from .doctor import lint_main
 from .gitrepo import Failed, Stop, git, here, install_batch_guard
 from .goals import repair_goal
 from .life import UNDER_WAY, runner, running
-from .planner import FORMAT, PLAN
+from .planner import FORMAT
 from .roster import TEAM_HOME, agent_dir, load_team, read_team, settings_of, team_file
-from .system import PROGRAM, lock_directory, output_of, stop_pilot
+from .system import PLANNER, PROGRAM, lock_directory, output_of, stop_pilot
 from .texts import SELF, duration
 
 RETRY = 1200  # seconds after a planning that failed
@@ -318,7 +318,7 @@ class Pilot:
                     runner("stop", d, stdout=log, stderr=log)
                 self.archive_board()
                 self.back_to_main(dirs, log)
-            status, out = output_of([PLAN, repo, "omp", f"{self.home}/goal.md"], stderr=log)
+            status, out = output_of([*PLANNER, repo, "omp", f"{self.home}/goal.md"], stderr=log)
         goal = out.decode("utf-8", "surrogateescape").rstrip("\n")
         if status not in (0, FORMAT):
             self.no_plan(n)
--- a/autoteam/planner.py
+++ b/autoteam/planner.py
@@ -1,7 +1,6 @@
 """The planner: one agent, run once, that writes the next cycle's goal and backlog. auto-plan.sh is its command: it says what
-the planner is given, and auto-claude.sh calls it too."""
+the planner is given, and auto-claude.sh calls it too. Windows has no such script: the autopilot calls `autoteam __plan`."""
 import os
-import posixpath
 import re
 import sys
 
@@ -9,10 +8,9 @@ from .board import read
 from .doctor import backlog_tool, go
 from .gitrepo import Stop, git
 from .roster import TEAM_HOME, Roster, repo_root, route
-from .system import ROOT, cleaning_up, run_apart, within
+from .system import PLAN_TYPED, cleaning_up, run_given, within
 from .texts import in_order
 
-PLAN = posixpath.join(ROOT, "auto-plan.sh")
 FORMAT = 3  # the status for a plan that is still not in the team's format after its one repair
 
 
@@ -22,7 +20,7 @@ def planner(*args):
     with cleaning_up(lambda: None):
         try:
             if len(args) < 2:
-                raise Stop(f"usage: {PLAN} <repo> <omp|claude> [previous-goal-file]")
+                raise Stop(f"usage: {PLAN_TYPED} <repo> <omp|claude> [previous-goal-file]")
             return plan(*args[:3])
         except (Stop, OSError) as e:
             sys.exit(f"auto-plan: {e}")
@@ -114,7 +112,7 @@ def run_omp(model, prompt, goal):
     """Whether that model answered and the goal's file is there."""
     name = model or "the omp default model"
     say(f"planning with {name}")
-    if not run_apart(within(3600, ["omp", "-p", "--approval-mode", "yolo", *(["--model", model] if model else []), prompt]), stdout=sys.stderr) and os.path.isfile(goal):
+    if not run_given(within(3600, ["omp", "-p", "--approval-mode", "yolo", *(["--model", model] if model else [])]), prompt, stdout=sys.stderr) and os.path.isfile(goal):
         return True
     say(f"{name} failed")
     return False
@@ -122,8 +120,8 @@ def run_omp(model, prompt, goal):
 
 def run_claude(prompt):
     env = {**os.environ, "CLAUDE_CONFIG_DIR": os.environ.get("AUTO_CLAUDE_PROFILE") or os.path.expanduser("~/.claude-auto")}
-    return not run_apart(within(3600, ["claude", "-p", "--permission-mode", "bypassPermissions",
-                                       "--model", os.environ.get("AUTO_PLAN_CLAUDE_MODEL") or "sonnet", prompt]), stdout=sys.stderr, env=env)
+    return not run_given(within(3600, ["claude", "-p", "--permission-mode", "bypassPermissions",
+                                       "--model", os.environ.get("AUTO_PLAN_CLAUDE_MODEL") or "sonnet"]), prompt, stdout=sys.stderr, env=env)
 
 
 def prompt(n, rel, roster, prev_text):
--- a/autoteam/steering.py
+++ b/autoteam/steering.py
@@ -11,7 +11,7 @@ from .board import Board, clear, read
 from .gates import forget_records, gate_and_check, landing_log, pictures, tail
 from .gitrepo import Stop, backlog_ref, check_no_main_checkout, commit_backlog, git, main_now, move_main, push_main, short, valid_item
 from .roster import RUNS_DIR, agent_dir, run_name, safe, team_of
-from .system import RUNNER, cleaning_up, held_back, in_a_run, lock, run_apart
+from .system import PLAN_NAME, RUNNER, cleaning_up, held_back, in_a_run, lock, run_apart
 from .texts import SELF
 
 backlog = importlib.import_module("team-backlog")  # no name an import statement takes
@@ -47,7 +47,7 @@ def add(repo, *new):
     with steer(repo) as team:
         ref = backlog_ref(git("rev-parse", "main", errors=None).stdout.rstrip("\n"))
         if not ref:
-            raise Stop("no docs/goals/cycle-*/BACKLOG.md on main to add to: commit one first (auto-plan.sh writes a cycle's)")
+            raise Stop(f"no docs/goals/cycle-*/BACKLOG.md on main to add to: commit one first ({PLAN_NAME} writes a cycle's)")
         path = ref.partition(":")[2]
         cycle = path.removeprefix("docs/goals/cycle-").partition("/")[0]
         text = git("show", ref, check=True).stdout
```

- [ ] **Step 5: Run on Linux** `tests.test_doctor tests.test_plan tests.test_steer tests.test_claims tests.test_pilot` and `tests/compare.py /tmp/ao-part1 --only doctor --only doctor-gate --only doctor-handoff --only start-refused-by-the-checks --only planner`. **On Windows** `tests.windows.test_doctor tests.test_doctor tests.test_plan`. Expected: OK, 0 differ.
- [ ] **Step 6: Commit** `feat(windows): doctor, the planner, and a gate that can't start is refused`

---

### Task 4: The autopilot and the architect

**Files:**
- Create: `autoteam/system/keep.py`
- Modify: `autoteam/system/windows.py`, `autoteam/system/linux.py`, `autoteam/pilot.py`, `autoteam/life.py`, `docs/autopilot.md`
- Test: `tests/windows/test_pilot.py` (new), `tests/test_pilot.py`, `tests/test_handoff.py`, `tests/test_life.py`, `tests/test_habits.py`, `tests/windows/test_team.py`, `tests/harness.py` (`later` has no user left and goes)

**Interfaces:**
- Consumes: `PLANNER`, `KILL` (task 3), `PilotEnv`, `asks`, `Pipe` (task 2).
- Produces in `system`: `start_pilot(name, program) -> status`, `restart_pilot(name, program) -> status`, `stop_pilot(name)`, `pilot_state(name, quiet=False)` in systemd's words, `PILOT_ERRORS`, `mode_for_a_copy(f)`. On Windows also `pilot_task(name)`, `pilot_event(name)`, `schtasks(*args, quiet=False)`, `told(h)` and `WITHIN`, which `keep.py` uses.

How it fits together:

```mermaid
flowchart TD
  start["start / resume"] -->|"/create, /run"| task["task auto-team-pilot repo, each minute, one instance"]
  task --> keep["keep.py in pythonw: makes the event"]
  keep -->|"console without a window, job"| pilot["the autopilot"]
  pilot -->|"through Task Scheduler"| agents["the agents: not in the job"]
  stop["stop"] -->|"/delete, sets the event"| keep
  keep -->|"told to end, 80 s"| pilot
```

What a reviewer should look at hardest: `start_pilot`, `stop_pilot` and `keep.py` together (a stop between `/run` and the event; an autopilot that stops itself; its own start while it is being stopped, `WITHIN`; a second instance after delete and create); `end_open`, by which every program of ours that a command runs now gets up to 75 s to end; and `back_to_main`, whose `checkout -f` is only right because the checkout was clean just before the switch.

- [ ] **Step 1: The tests.** Apply `task-4-tests.patch`. On Windows `tests.windows.test_pilot`. Expected: all 14 tests FAIL or ERROR (`write_pilot_task`, `start_pilot` have nothing in them yet).
- [ ] **Step 2: The task and what it runs:**

```diff
--- /dev/null
+++ b/autoteam/system/keep.py
@@ -0,0 +1,38 @@
+"""keep.py <team>: what the task of a team's autopilot runs on Windows (start_pilot). It runs the autopilot in a console without a window, ends it
+when a stop says so, and keeps what its programs say of their own, as git's errors: Windows has no journal for that. If this is
+killed, the autopilot ends too. Once one has ended, Task Scheduler starts the next within a minute."""
+import ctypes
+import os
+import subprocess
+import sys
+
+sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
+from autoteam.board import now  # noqa: E402
+from autoteam.roster import TEAM_HOME  # noqa: E402
+from autoteam.system.windows import PROGRAM, WITHIN, Apart, environment, kernel, pilot_event, pilot_task, schtasks, tell_to_end, w  # noqa: E402
+
+MOST = 100_000  # bytes: a longer log begins anew with the next autopilot. One that fails each minute writes that much in some hours
+
+
+def keep(name):
+    event = kernel.CreateEventW(None, True, False, pilot_event(name))
+    if ctypes.get_last_error() == 183:  # ALREADY_EXISTS: another one keeps it
+        return
+    if schtasks("/query", "/tn", pilot_task(name), quiet=True):  # a stop has deleted the task before there was an event for it to set
+        return
+    path = f"{TEAM_HOME}/{name}/pilot-errors.log"
+    if os.path.exists(path) and os.path.getsize(path) > MOST:
+        os.truncate(path, 0)
+    with open(path, "ab") as log:
+        with Apart([*PROGRAM, "__pilot", name], stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW,
+                   env=environment(**{WITHIN: name})) as pilot:
+            kernel.WaitForMultipleObjects(2, (w.HANDLE * 2)(event, int(pilot.child._handle)), False, 0xFFFFFFFF)
+            status = pilot.child.poll()
+            if status is None:
+                tell_to_end(pilot.child.pid)
+                pilot.wait(80)  # systemd's 90 s are what a stop waits
+            else:
+                log.write(f"[{now()}] the autopilot has ended (status {status})\n".encode())
+
+
+keep(sys.argv[1])
--- a/autoteam/system/linux.py
+++ b/autoteam/system/linux.py
@@ -36,6 +36,11 @@ def patiently(do, *args):
     return do(*args)
 
 
+def mode_for_a_copy(f):
+    """The mode that a copy of an open file is to have."""
+    return os.fstat(f.fileno()).st_mode & 0o777
+
+
 def emptied(directory):
     """Whether a directory that is still there has been removed: never here, where that takes it away whoever stands in it."""
     return False
@@ -432,6 +437,9 @@ def cap_heavy_commands():
     write_unit(HEAVY_SLICE, f"[Unit]\nDescription=Auto-OMP team: tests and builds (T heavy)\n\n[Slice]\nCPUQuota={most}%\nCPUWeight=40\nIOWeight=40\n", quiet=True)
 
 
+PILOT_ERRORS = "the log of the autopilot's service"  # where systemd puts what the autopilot's programs say of their own
+
+
 def pilot_unit(name):
     return f"auto-team-pilot@{name}.service"
 
--- a/autoteam/system/windows.py
+++ b/autoteam/system/windows.py
@@ -7,6 +7,8 @@ import ctypes
 import errno
 import functools
 import glob
+import hashlib
+import html
 import msvcrt
 import os
 import posixpath
@@ -25,7 +27,8 @@ from ctypes import wintypes as w
 HERE = os.path.dirname(os.path.abspath(__file__))
 ROOT = os.path.dirname(os.path.dirname(HERE)).replace("\\", "/")
 # Not a virtual environment's: Git hooks and runs keep this path, and a project removes its .venv when it likes. Outside of one it is sys.executable.
-PYTHON = sys._base_executable.replace("\\", "/")
+# Nor the pythonw that keep.py runs in: that has no console, and each program it starts would open a window.
+PYTHON = re.sub(r"pythonw(?=[^/]*$)", "python", sys._base_executable.replace("\\", "/"))
 PROGRAM = [PYTHON, "-X", "utf8", posixpath.join(ROOT, "autoteam")]  # how this program is started
 # What agents and the operator are told to run: with quotes that bash and PowerShell both take, if there is more than letters in it.
 TYPED = "python " + (f'"{PROGRAM[-1]}"' if re.search(r"[^\w:/.~-]", ROOT) else PROGRAM[-1])
@@ -40,7 +43,7 @@ kernel = ctypes.WinDLL("kernel32", use_last_error=True)
 ntdll = ctypes.WinDLL("ntdll")
 for name, result, *takes in (
         ("CreateEventW", w.HANDLE, w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR), ("OpenEventW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR), ("SetEvent", w.BOOL, w.HANDLE),
-        ("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD), ("CloseHandle", w.BOOL, w.HANDLE), ("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD),
+        ("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD), ("WaitForMultipleObjects", w.DWORD, w.DWORD, ctypes.POINTER(w.HANDLE), w.BOOL, w.DWORD), ("CloseHandle", w.BOOL, w.HANDLE), ("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD),
         ("TerminateProcess", w.BOOL, w.HANDLE, w.UINT), ("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD),
         ("ReadProcessMemory", w.BOOL, w.HANDLE, w.LPCVOID, w.LPVOID, ctypes.c_size_t, w.LPVOID),
         ("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR), ("SetInformationJobObject", w.BOOL, w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD),
@@ -74,6 +77,11 @@ def patiently(do, *args):
             time.sleep(0.01)
 
 
+def mode_for_a_copy(f):
+    """Not the file's own: a read-only one can be neither replaced nor removed here, and the next start does both with its copy."""
+    return 0o666
+
+
 def emptied(directory):
     """Whether a directory that is still there has been removed: while a process stands in it, only what is in it goes, and it stays."""
     return os.path.isdir(directory) and not os.listdir(directory)
@@ -409,12 +417,18 @@ def tell_to_end(pid):
 def told_to_end(h):
     """tell_to_end for an opened process. Whether it could be told: then it ends the commands that it runs (Apart) itself, and then
     itself, also if it has nothing to clean up (end_open)."""
+    ours = told(h)
+    if not ours:
+        kernel.TerminateProcess(h, 143)
+    return ours
+
+
+def told(h):
+    """Tell an opened process to end, if it is a program of ours. Whether it is."""
     event = kernel.OpenEventW(2, False, ending(kernel.GetProcessId(h), began(h)))  # EVENT_MODIFY_STATE
     if event:
         kernel.SetEvent(event)
         kernel.CloseHandle(event)
-    else:
-        kernel.TerminateProcess(h, 143)
     return bool(event)
 
 
@@ -643,16 +657,20 @@ def program(argv):
     return [found, *argv[1:]]
 
 
+ENOUGH = 75  # seconds that a program of ours has to end by itself, once told: less than keep.py gives the autopilot
 OPEN = []  # the commands that run just now, each started while those before it ran
 
 
 def end_open(*_):
     """What being told to end does while a command runs, if it would else end this program on the spot: the commands end first, and then
-    the program on the spot all the same, with nothing else of it run. Not as cleaning_up does it: a landing would go on from its gate."""
+    the program on the spot all the same, with nothing else of it run. Not as cleaning_up does it: a landing would go on from its gate.
+    A program of ours is told as well: the autopilot's start of a team finishes with the agent it is at, and records that it was cut short."""
     ignore_ends()  # a second word has nothing to add
     try:
         for command in OPEN[::-1]:
             with contextlib.suppress(OSError):  # the others end all the same
+                if command.child and told(int(command.child._handle)):
+                    command.wait(ENOUGH)
                 command.__exit__()
     finally:
         os._exit(143)
@@ -947,20 +965,117 @@ def run_given(argv, text, **options):
 
 
 # ---- the autopilot ----
+PILOT_ERRORS = "pilot-errors.log, beside this log"  # where keep.py puts what the autopilot's programs say of their own
+WITHIN = "AUTO_TEAM_PILOT"  # in the environment of an autopilot and all it starts: whose it is
+
+
+def pilot_task(name):
+    return f"\\Auto-OMP\\auto-team-pilot {name}"
+
+
+def pilot_event(name):
+    """What is there while a team's autopilot runs, and set to end it. Each user has autopilots of his own, and Windows takes no
+    backslash in such a name, and no more than 260 letters."""
+    whose = f"{os.path.expanduser('~')}/{name}".replace("\\", "/").lower()
+    return "Global\\auto-team-pilot-" + hashlib.sha256(whose.encode("utf-8", "surrogatepass")).hexdigest()
+
+
+def schtasks(*args, quiet=False):
+    """Ask Task Scheduler. Returns its status. By its path: Windows looks in System32 before PATH, and a test would get the real one."""
+    r = subprocess.run([shutil.which("schtasks") or "schtasks", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
+                       encoding="oem", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)  # keep.py has no console: it would open one
+    if r.returncode and not quiet:
+        print(r.stderr.strip(), file=sys.stderr)
+    return r.returncode
+
+
+def write_pilot_task(name):
+    """A task that Windows starts each minute, and that has no second instance: so an autopilot that has ended, however it did, or has been
+    ended with its keep.py, runs again within a minute, as systemd has it, and after a logon too. It runs while the user is logged in."""
+    x = html.escape
+    # pythonw has no window, and every Python for Windows has it beside python.exe: python.org's, the Store's, uv's, NuGet's.
+    command, *arguments = posixpath.join(posixpath.dirname(PYTHON), "pythonw.exe"), "-X", "utf8", posixpath.join(ROOT, "autoteam/system/keep.py"), name
+    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
+<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
+  <RegistrationInfo><Description>Auto-Team autopilot ({x(name)})</Description></RegistrationInfo>
+  <Triggers><TimeTrigger><Repetition><Interval>PT1M</Interval></Repetition><StartBoundary>2020-01-01T00:00:00</StartBoundary></TimeTrigger></Triggers>
+  <Settings>
+    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
+    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
+    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
+    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
+  </Settings>
+  <Actions><Exec><Command>{x(command)}</Command><Arguments>{x(subprocess.list2cmdline(arguments))}</Arguments></Exec></Actions>
+</Task>
+"""
+    fd, path = tempfile.mkstemp(suffix=".xml")
+    try:
+        with open(fd, "w", encoding="utf-16") as f:
+            f.write(xml)
+        return schtasks("/create", "/tn", pilot_task(name), "/xml", path, "/f")
+    finally:
+        os.remove(path)
+
+
+def kept(name):
+    """What a team's keep.py is at: "active", "deactivating" once it has been told to end, "" if there is none."""
+    event = kernel.OpenEventW(0x100000, False, pilot_event(name))  # SYNCHRONIZE
+    if not event:
+        return ""
+    told = kernel.WaitForSingleObject(event, 0) == 0
+    kernel.CloseHandle(event)
+    return "deactivating" if told else "active"
+
+
+def until_kept(name, states, most):
+    """Whether kept() says one of these within so many seconds."""
+    until = time.monotonic() + most
+    while kept(name) not in states:
+        if time.monotonic() > until:
+            return False
+        time.sleep(0.05)
+    return True
+
+
 def start_pilot(name, program):
-    """Part 2 has it."""
-    sys.exit("auto-team: the autopilot does not run on Windows yet: start the team with $env:AUTO_TEAM_AUTOPLAN = 0")
+    """Have a team's autopilot run from now on, also after the next logon. One that is running already stays as it is. Returns a
+    status, 0 once it runs."""
+    status = write_pilot_task(name)
+    if status or kept(name) == "deactivating" and os.environ.get(WITHIN) == name:  # that one waits for this very start, which ends with it
+        return status
+    until_kept(name, ("active", ""), 90)
+    # Not one /run: beside an instance that is just ending it starts nothing, and its status is 0 all the same.
+    for _ in range(10):
+        if kept(name) == "active":
+            return 0
+        status = schtasks("/run", "/tn", pilot_task(name))
+        if status:
+            return status
+        until_kept(name, ("active",), 2)
+    print(f"auto-team: the autopilot is set up but did not start: Windows starts it only while {os.environ.get('USERNAME')} is logged in at this machine (a Remote "
+          f"Desktop session counts, SSH does not). It starts within a minute of the next logon. If you are logged in there, see the task {pilot_task(name)} in Task "
+          "Scheduler", file=sys.stderr)
+    return 1
 
 
 def restart_pilot(name, program):
-    """Part 2 has it."""
-    start_pilot(name, program)
+    """The same, but one that is running starts anew: an older one may not know what this program records for it."""
+    stop_pilot(name)
+    return start_pilot(name, program)
 
 
 def stop_pilot(name):
-    """None can be running."""
+    """End a team's autopilot, for good. It is waited for, as systemd does: a start of its own finishes with the agent it is at. An
+    autopilot that calls this for itself ends in here."""
+    if schtasks("/delete", "/tn", pilot_task(name), "/f", quiet=True) and not schtasks("/query", "/tn", pilot_task(name), quiet=True):
+        print(f"auto-team: Windows did not delete the task {pilot_task(name)}, which starts the autopilot again within a minute: delete it in Task Scheduler", file=sys.stderr)
+    event = kernel.OpenEventW(2, False, pilot_event(name))  # EVENT_MODIFY_STATE
+    if event:
+        kernel.SetEvent(event)
+        kernel.CloseHandle(event)
+        until_kept(name, ("",), 90)
 
 
 def pilot_state(name, quiet=False):
-    """Nobody has an answer."""
-    return ""
+    """The state of a team's autopilot in systemd's words: active, deactivating, inactive, or activating if Windows starts it within a minute."""
+    return kept(name) or ("inactive" if schtasks("/query", "/tn", pilot_task(name), quiet=True) else "activating")
```

- [ ] **Step 3: The autopilot at work:**

```diff
--- a/autoteam/life.py
+++ b/autoteam/life.py
@@ -14,8 +14,8 @@ from .budget import fits
 from .gitrepo import Stop, git, here, install_batch_guard
 from .goals import goal, watchdog
 from .roster import RUNS_DIR, TEAM_HOME, Roster, agent_dir, check_roster, gen_roster, read_team, repo_root, route, run_name, safe, save_team, team_file, team_of, unquote
-from .system import (PAGE_CHECK, RUNNER, ancestors, arguments, as_shell, cap_heavy_commands, cleaning_up, emptied, end_later, end_terminal, environment, held_back,
-                     lock_directory, patiently, runner_at_work, say_anyway, start_pilot, stop_pilot, tell_to_end, terminal_alive, try_lock, working_directory)
+from .system import (KILL, PAGE_CHECK, RUNNER, ancestors, arguments, as_shell, cap_heavy_commands, cleaning_up, emptied, end_later, end_terminal, environment, held_back,
+                     lock_directory, mode_for_a_copy, patiently, runner_at_work, say_anyway, start_pilot, stop_pilot, tell_to_end, terminal_alive, try_lock, working_directory)
 from .texts import CALL, SELF, q
 
 OMP = RUNNER[-1]
@@ -221,7 +221,7 @@ def no_start(top, home):
             if ours or late:
                 if not ours:
                     if told and is_start(told, name):
-                        print(f"process {told} is still there after {most} s and may go on launching agents when it wakes up: end it with 'kill -9 {told}', "
+                        print(f"process {told} is still there after {most} s and may go on launching agents when it wakes up: end it with '{KILL} {told}', "
                               f"then run '{SELF} stop {top}' again. Stopping the agents all the same.")
                     else:
                         print(f"Another command (start, resume, architect or stop) has been working on this team for {most} s. If it is a start, it may go on launching "
@@ -346,11 +346,7 @@ def start_locked(top, home, project, spec):
             with held_back():  # what ends the program in here would leave a team without its autopilot, and no reason
                 drop(failed)  # every agent is started: the pilot may read this team from now on
                 begun = False
-                try:
-                    refused = settings["AUTOPLAN"] == "1" and start_pilot(name, CALL)
-                except SystemExit as e:  # this system has no autopilot
-                    sys.exit(f"{e}\nThe agents have started all the same, and work without it. '{SELF} stop {top}' stops them. To go on, start the team "
-                             "again with AUTO_TEAM_AUTOPLAN=0, which gives every agent a new session; without that 'resume' is refused too.")
+                refused = settings["AUTOPLAN"] == "1" and start_pilot(name, CALL)
             if refused:
                 sys.exit(refused)
             print(f"Team of {up} running on {top}. '{SELF} status {top}' to check on it, '{SELF} view {top}' to watch it.")
@@ -367,7 +363,7 @@ def start_locked(top, home, project, spec):
 def contents(path):
     """What is in a file, or comes through a pipe, and the file's mode."""
     with open(path, "rb") as f:
-        return f.read(), os.fstat(f.fileno()).st_mode & 0o777
+        return f.read(), mode_for_a_copy(f)
 
 
 def create(path, text, mode):
--- a/autoteam/pilot.py
+++ b/autoteam/pilot.py
@@ -16,8 +16,8 @@ from .goals import repair_goal
 from .life import UNDER_WAY, runner, running
 from .planner import FORMAT
 from .roster import TEAM_HOME, agent_dir, load_team, read_team, settings_of, team_file
-from .system import PLANNER, PROGRAM, lock_directory, output_of, stop_pilot
-from .texts import SELF, duration
+from .system import PILOT_ERRORS, PLANNER, PROGRAM, environment, lock_directory, output_of, patiently, stop_pilot
+from .texts import SELF, duration, q
 
 RETRY = 1200  # seconds after a planning that failed
 HELD_UP = "holds the autopilot up"
@@ -44,7 +44,7 @@ def reason(error):
     if isinstance(error, (Stop, OSError)):
         return str(error)
     if isinstance(error, Failed):
-        return f"{error} (git's own error is in the log of the autopilot's service)"
+        return f"{error} (git's own error is in {PILOT_ERRORS})"
     return f"{type(error).__name__}: {error}"
 
 
@@ -123,6 +123,11 @@ class Pilot:
     def log(self, text):
         write(f"{self.home}/pilot.log", text + "\n", "a")
 
+    def for_a_program(self):
+        """The log, opened for a program that adds to it. For each one anew: on Windows a program writes from the end that the file had
+        when it was opened, over all that has been noted since."""
+        return open(f"{self.home}/pilot.log", "ab")
+
     def note(self, text):
         self.log(f"[{now()}] {text}")
 
@@ -138,7 +143,7 @@ class Pilot:
 
     def replace(self, path, text):
         write(f"{path}.new", text)
-        os.replace(f"{path}.new", path)
+        patiently(os.replace, f"{path}.new", path)
 
     def architects_part(self):
         """Whether this pass is about an architect's work, and not about a team."""
@@ -199,7 +204,7 @@ class Pilot:
         command = f"{SELF} start {repo} @{goal}"
         while True:
             status, out = output_of([*PROGRAM, "start", repo, f"@{goal}", f"@{self.team.roster.path}"], stderr=subprocess.STDOUT,
-                                    env={**os.environ, "AUTO_TEAM_PREFLIGHT": "0"})
+                                    env=environment(AUTO_TEAM_PREFLIGHT="0"))
             said = out.decode("utf-8", "surrogateescape").rstrip("\n")
             self.log(said)
             if not status:
@@ -307,17 +312,18 @@ class Pilot:
     def next_cycle(self, busy):
         repo, n = self.team.repo, self.cycle() + 1
         dirs = [agent_dir(repo, a.id) for a in self.team.agents]
-        with open(f"{self.home}/pilot.log", "ab") as log:
-            with self.if_alone() as ours:
-                if not ours or self.by_hand():  # the finished team was the one before
-                    return
-                self.idle = 0
-                self.name_active(busy)
-                self.note(f"team finished its goal; stopping it and planning cycle {n}")
-                for d in [*dirs, *(d for d in running(repo).values() if d not in dirs)]:
+        with self.if_alone() as ours:
+            if not ours or self.by_hand():  # the finished team was the one before
+                return
+            self.idle = 0
+            self.name_active(busy)
+            self.note(f"team finished its goal; stopping it and planning cycle {n}")
+            for d in [*dirs, *(d for d in running(repo).values() if d not in dirs)]:
+                with self.for_a_program() as log:
                     runner("stop", d, stdout=log, stderr=log)
-                self.archive_board()
-                self.back_to_main(dirs, log)
+            self.archive_board()
+            self.back_to_main(dirs)
+        with self.for_a_program() as log:
             status, out = output_of([*PLANNER, repo, "omp", f"{self.home}/goal.md"], stderr=log)
         goal = out.decode("utf-8", "surrogateescape").rstrip("\n")
         if status not in (0, FORMAT):
@@ -371,13 +377,13 @@ class Pilot:
             # What cannot go there is no reason to plan nothing.
             if os.path.exists(path):
                 try:
-                    os.rename(path, f"{old}/{os.path.basename(path)}")
+                    patiently(os.rename, path, f"{old}/{os.path.basename(path)}")
                 except OSError as e:
                     self.log(f"auto-team: {e}")
         # The page check's pictures are large: of the archives that have some, the three newest keep them. (A handover made
         # again after a failed planning archives none, and must not push out the last.)
-        for shots in sorted(glob.glob(f"{glob.escape(t)}/archive/*/shots/"))[:-3]:
-            shots = shots.rstrip("/")
+        for shots in sorted(filter(os.path.isdir, glob.glob(f"{glob.escape(t)}/archive/*/shots")))[:-3]:
+            shots = shots.replace(os.sep, "/")
             # What cannot be deleted (a command that ran as root made it) is no reason to plan nothing.
             left = clear(shots)
             if left:
@@ -386,10 +392,22 @@ class Pilot:
         for d in ("claims", "ready"):
             os.makedirs(f"{t}/{d}", exist_ok=True)
 
-    def back_to_main(self, dirs, log):
+    def back_to_main(self, dirs):
+        def changed(d, errors=None):
+            return git("-C", d, "status", "--porcelain", "--untracked-files=no", errors=errors).stdout
         for d in dirs:
-            if not git("-C", d, "status", "--porcelain", "--untracked-files=no", errors=None).stdout:
-                git("-C", d, "switch", "-q", *([] if d == dirs[0] else ["--detach"]), "main", errors=log)
+            if not changed(d):
+                with self.for_a_program() as log:
+                    git("-C", d, "switch", "-q", *([] if d == dirs[0] else ["--detach"]), "main", errors=log)
+                    # Windows replaces no file that somebody has open. Git says so and goes on, with status 0, and the old file would look
+                    # like a change of the next agent's, who may commit it.
+                    for _ in range(5):
+                        if not changed(d, errors=subprocess.DEVNULL):  # where there is no checkout git has said so
+                            break
+                        time.sleep(1)
+                        git("-C", d, "checkout", "-q", "-f", errors=log)
+                    else:
+                        self.note(f"a program that still runs has files in {d} open, so they are not main's (above): end it, then 'git -C {q(d)} checkout -f'")
             elif d == dirs[0]:
                 self.note("main checkout has uncommitted changes; the next integrator will pick them up")
             else:
@@ -411,7 +429,7 @@ class Pilot:
         # Nothing yet: 'architect' is still starting it. held, failed: the operator's move.
         if was in ("", "held") or was.startswith("failed:"):
             return
-        with open(f"{self.home}/pilot.log", "ab") as log:
+        with self.for_a_program() as log:
             if goal_state(repo, since or "0", stderr=log) != "complete":
                 return
         with self.if_alone() as ours:
@@ -431,7 +449,7 @@ class Pilot:
                 self.send_back(at, said)
                 return
             # Its session stays open after the goal, in the checkout the integrator starts in.
-            with open(f"{self.home}/pilot.log", "ab") as log:
+            with self.for_a_program() as log:
                 runner("stop", repo, stdout=subprocess.DEVNULL, stderr=log)
             goal = f"{repo}/docs/goals/cycle-{self.state('handoff-cycle')}/GOAL.md"
             if self.team.settings.get("HOLD") == "1":
@@ -473,7 +491,7 @@ class Pilot:
 
 
 def goal_state(directory, *since, stderr=None):
-    return runner("goal-state", directory, *since, stdout=subprocess.PIPE, stderr=stderr).stdout.decode().rstrip("\n")
+    return runner("goal-state", directory, *since, stdout=subprocess.PIPE, stderr=stderr).stdout.decode().rstrip()
 
 
 def board_busy(team_dir):
@@ -483,6 +501,6 @@ def board_busy(team_dir):
     fresh, board = time.time() - 120 * 60, glob.escape(team_dir)
     for f in glob.glob(f"{board}/reviewing/*/") + glob.glob(f"{board}/inbox-*.md"):
         with contextlib.suppress(FileNotFoundError):  # an agent has just taken it away
-            if os.path.getmtime(f) > fresh if f.endswith("/") else os.path.getsize(f):
+            if os.path.getmtime(f) > fresh if os.path.isdir(f) else os.path.getsize(f):
                 return True
     return False
--- a/docs/autopilot.md
+++ b/docs/autopilot.md
@@ -106,7 +106,9 @@ status 3; with fewer than 10 open items it is no plan (status 1), whatever else
   line with the reason to its log, `the autopilot failed: ...`, and ends. `status` shows that line as a problem, also while an architect is at work.
   systemd starts the pilot again after a minute, and it tries again; it repeats the line only if something else has
   been logged since. Once a pass gets through it logs `the autopilot works again`. git's own error is in the
-  service's log: `journalctl --user -u auto-team-pilot@<repo>`.
+  service's log: `journalctl --user -u auto-team-pilot@<repo>`. On Windows Task Scheduler does this, and git's own error is in
+  `~/.omp/auto-team/<repo>/pilot-errors.log`. If `status` says `autopilot: activating` there for more than two minutes, Windows
+  can't start it: most likely Auto-OMP or Python is no longer where it was. `resume` sets it up anew.
 - **auto-claude (opt in):** start with `AUTO_CLAUDE_AUTOPLAN=1`. When a goal is met and nothing is
   queued, it plans with `AUTO_PLAN_CLAUDE_MODEL`. It then queues a short goal pointing at the new plan,
   which keeps it under the `/goal` length limit. Cap it with `AUTO_CLAUDE_MAX_CYCLES=N`. It reads
```

- [ ] **Step 4: Run on Linux** `tests.test_pilot tests.test_handoff tests.test_life tests.test_habits`, and `tests/compare.py /tmp/ao-part1` with `--only` for each of `start`, `stop-and-resume`, `architect`, `pilot-hands-over`, `pilot-ends`, `pilot-checks-the-architects-work`. **On Windows** the same four modules and `tests.windows.test_pilot tests.windows.test_team tests.windows.test_system`. Expected: OK, 0 differ. After each run look for what it left on the VM: a real task, a real omp.
- [ ] **Step 5: Commit** `feat(windows): the autopilot and the architect`

---

### Task 5: An agent starts without a window

**Files:**
- Modify: `auto-omp.ps1`, `.github/workflows/windows.yml`, `docs/development.md`
- Test: `tests/windows/test_windows_runner.py`

**Interfaces:** none new. A task of the old form goes on working: it is waited for, stopped, resumed and shown as before, and gets the new form at the run's next `start` or `resume`.

- [ ] **Step 1: The tests.** Apply `task-5-tests.patch`. On Windows `tests.windows.test_windows_runner`. Expected: 93 tests, and only `test_a_task_from_before_goes_on_and_gets_the_new_form_at_the_next_start` FAILS, for `start` and for `resume`.
- [ ] **Step 2: The task's new form:**

```diff
--- a/auto-omp.ps1
+++ b/auto-omp.ps1
@@ -327,10 +327,11 @@ function Enter-Run($name) {
 }
 
 # What Task Scheduler has started for a run and is still opening its session (after a logon, or a start that was killed) comes first:
-# beside it a task has no second instance, and schtasks /run says nothing of that. Not schtasks /end: it ends cmd alone.
+# beside it a task has no second instance, and schtasks /run says nothing of that. Not schtasks /end: it ends the task's own program alone.
 function Wait-Launch($name) {
   $clock = [Diagnostics.Stopwatch]::StartNew()
-  while ($launch = Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" -ErrorAction Ignore | Where-Object { "$($_.CommandLine)".Contains((Get-LaunchArguments $name)) }) {
+  $calls = (Get-Quoted $StateDir), (Get-CmdQuoted $StateDir) | ForEach-Object { "__launch $name $_" }
+  while ($launch = Get-CimInstance Win32_Process -Filter "Name='conhost.exe' or Name='cmd.exe'" -ErrorAction Ignore | Where-Object { $line = "$($_.CommandLine)"; $calls.Where({ $line.Contains($_) }) }) {
     if ($clock.Elapsed.TotalSeconds -gt 30) { Stop-WithError "Task Scheduler has been launching '$name' for 30 seconds. If that hangs, end it: taskkill /t /f /pid $(@($launch)[0].ProcessId)" }
     Start-Sleep -Milliseconds 200
   }
@@ -345,14 +346,16 @@ function Get-Quoted($path) { '"' + ($path -replace '\\$', '\\') + '"' }
 # then, because they come before a quote.
 function Get-CmdQuoted($path) { (Get-Quoted $path) -replace '(\\*)%', '$1$1"^%"' }
 
-function Get-LaunchArguments($name) { "__launch $name $(Get-CmdQuoted $StateDir)" }
-
-# cmd starts pwsh, because it looks for it at every logon: an update of PowerShell can remove the path it has today.
+# pwsh without a path: it is looked for at every logon, as an update of PowerShell can remove the path it has today. conhost gives it a
+# console that has no window; -WindowStyle Hidden alone shows one for a moment. But conhost puts a variable's value for %NAME%, also in a
+# path, and there is no way to write one that it leaves alone. So a path like that keeps cmd and the moment's window, which every task
+# of an older version has.
 function Get-TaskXml($name) {
   $e = { param($t) [Security.SecurityElement]::Escape($t) }
   $me = & $e ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
-  $command = & $e (Join-Path ([Environment]::SystemDirectory) 'cmd.exe')
-  $arguments = & $e "/d /s /c `"pwsh -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $(Get-CmdQuoted $PSCommandPath) $(Get-LaunchArguments $name)`""
+  $line = { param($quote) "pwsh -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $(& $quote $PSCommandPath) __launch $name $(& $quote $StateDir)" }
+  $program, $arguments = "$PSCommandPath $StateDir" -match '%.+%' ? ('cmd.exe', "/d /s /c `"$(& $line Get-CmdQuoted)`"") : ('conhost.exe', "--headless $(& $line Get-Quoted)")
+  $command = & $e (Join-Path ([Environment]::SystemDirectory) $program); $arguments = & $e $arguments
   @"
 <?xml version="1.0" encoding="UTF-16"?>
 <Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
```

- [ ] **Step 3: The workflow and `docs/development.md`.** `test_doctor` and `test_pilot` of `tests/windows` become a job of their own, and the two short shared modules join the third:

````diff
--- a/.github/workflows/windows.yml
+++ b/.github/workflows/windows.yml
@@ -14,6 +14,8 @@ on:
       - tests/harness.py
       - tests/test_claims.py
       - tests/test_lint.py
+      - tests/test_goals.py
+      - tests/test_plan.py
       - 'tests/windows/**'
       - .github/workflows/windows.yml
       - .gitattributes
@@ -27,7 +29,8 @@ jobs:
     strategy:
       fail-fast: false
       matrix:  # side by side: one after the other they take most of an hour
-        tests: [tests.windows.test_windows_runner tests.windows.test_system, tests.windows.test_team, tests.test_claims tests.test_lint]
+        tests: [tests.windows.test_windows_runner tests.windows.test_system, tests.windows.test_team, tests.windows.test_doctor tests.windows.test_pilot,
+                tests.test_claims tests.test_lint tests.test_goals tests.test_plan]
     runs-on: windows-latest
     timeout-minutes: 45
     steps:
--- a/docs/development.md
+++ b/docs/development.md
@@ -48,12 +48,21 @@ Both use the same `omp_session.py`, `remind.ts`, `remind-card.md`, `strict-looku
 scripts have no Windows version.
 
 Teams on Windows are not finished. The agents' commands with `heavy` and landing, `add`, `wontfix`, `land-commit`, `start`,
-`stop`, `resume`, `cancel`, `retry`, `route`, `advisors` and `budget` work. `doctor` makes the checks that `start` needs, and has not been
-tried further. The autopilot, the architect, the planner, `status`, `list`, `logs`, `report`, `rate`, `attach` and the view don't work yet. So a
-team is started there with `AUTO_TEAM_AUTOPLAN=0`.
+`stop`, `resume`, `cancel`, `retry`, `route`, `advisors` and `budget` work. So do `doctor`, with `--gate` and `--handoff`, the planner
+(`autoteam __plan`, as there is no `auto-plan.sh`), the autopilot, the architect and `status`. `list`, `logs`, `report`, `rate`, `attach` and the view have not been tried or don't work yet.
 
-Two kinds of files are only there: `~/.omp/auto-team/<repo>/.lock`, which `start`, `architect`, `resume` and `stop` hold while they work on that team,
-and which stays, and `~/.omp/auto-omp/<run>.lock`, which is there while `auto-omp.ps1` starts, resumes or stops that run, and has the number of its process in it.
+What systemd does for the autopilot, Task Scheduler does there. `start` makes the task `\Auto-OMP\auto-team-pilot <repo>`, which Windows starts each minute
+while you are logged in, and which has no second instance: so an autopilot that has ended, crashed or been killed runs again within a minute, and after a logon
+too. The task runs `autoteam/system/keep.py` with `pythonw`, which has no window. That runs the autopilot itself in a console without a window (or each
+git that it starts would open one), and ends it when `stop` says so by an event. `stop` deletes the task.
+
+An agent's task starts `conhost.exe --headless pwsh ... auto-omp.ps1 __launch ...`: a console without a window. A task of an older version starts `cmd /c pwsh ...`,
+which shows a window for a moment. It works as before, and gets the new form at the run's next `start` or `resume`. If the path of Auto-OMP or of the logs has
+two `%` in it, the old form stays, because conhost would read a variable there. Task Scheduler shows the result 0 for every start: conhost keeps the program's own.
+
+Three kinds of files are only there: `~/.omp/auto-team/<repo>/.lock`, which `start`, `architect`, `resume` and `stop` hold while they work on that team,
+and which stays, `~/.omp/auto-team/<repo>/pilot-errors.log`, which has what the autopilot's programs say of their own (git's errors, a traceback) and begins
+anew at its next start once it is longer than 100 kB, and `~/.omp/auto-omp/<run>.lock`, which is there while `auto-omp.ps1` starts, resumes or stops that run, and has the number of its process in it.
 
 What is different on purpose:
 
@@ -71,6 +80,17 @@ What is different on purpose:
 | A router (what a run asks for its next model) that hangs | the session waits for it | it is ended after 60 s, and omp's default model is taken |
 | What an agent's session leaves when it ends for a fresh one | omp ends it, but not what has a session of its own (`setsid`) | it is ended, a detached process too, if the processes that started it still run. One whose own parent had ended before goes on until `stop` |
 
+What the checks and the planner do differently there:
+
+| What | Linux | Windows |
+| --- | --- | --- |
+| A gate whose first program isn't there, or that has a `make test` and there is no `make` | seen by `--gate` or the first landing | `doctor` and `start` refuse it and name a line to write instead |
+| The agents' `PATH` and `python` | the fixed `PATH` of their units | the account's `PATH`, with the folder of Python before it if the account's has none, as `auto-omp.ps1` does it |
+| A script of the repository that isn't marked as executable | can't be a command | can: Git's bash runs it |
+| A push that needs a password | git can't ask | Git's credential manager is kept from opening its window (`GCM_INTERACTIVE=never`), and `doctor` says that the push fails and how to sign in |
+| `start` or `architect` with a number of coders | their gate is `make test` | refused, as Windows has no `make`: it prints the roster to save, with a line for the gate, and is then given that file |
+| The planner's prompt | omp's last argument | omp's input, as a command line holds only 32,767 characters |
+
 Known limits on Windows:
 
 - A `.cmd` or `.bat` that has no bash script of the same name beside it gets its arguments through cmd, which reads `|`, `%` and `&` in them as its own.
@@ -123,6 +143,8 @@ python -B -m unittest discover -s tests/windows -t . -v    # about 40 minutes
 python -B -m unittest tests.windows.test_windows_runner.Runner.test_resume_continues
 python -B -m unittest tests.test_claims tests.test_lint tests.test_agents tests.test_steer    # about 24 minutes
 python -B -m unittest tests.test_landing tests.test_life tests.test_habits                 # about 35 minutes
+python -B -m unittest tests.test_pilot tests.test_handoff                                  # about 45 minutes
+python -B -m unittest tests.test_doctor tests.test_plan tests.test_goals                   # about 12 minutes
 python -B tests/windows/stress.py                          # four agents at once, about 8 minutes
 ```
 
@@ -133,7 +155,8 @@ before you merge a change to `autoteam/`. They need its desktop session, as Task
 differently over ssh. Several can run side by side.
 
 A test of something that only Linux has is marked `@linux("why")` in the shared tests, and `tests/windows/test_team.py` tests what
-that leaves open. One that waits for a part of the Windows version that is still missing calls `later("why")`.
+that leaves open. A test puts a program of its own before the real one with `Env.wrap` on both systems, and `asks` gives the pattern for what the program asks of
+systemd or of Task Scheduler.
 
 ## Editing the scripts while runs are live
 
@@ -143,7 +166,7 @@ place while it may be running: write a copy, check it with `bash -n`, and `mv` i
 The agents start the team commands all the time, and each start reads `autoteam/` and the `team-*.py` files it
 needs. They belong together: put a new version of all of them in place in one quick step, not file by file.
 
-A running team pilot keeps its old code until `systemctl --user restart auto-team-pilot@<repo>`; don't restart it
+A running team pilot keeps its old code until `systemctl --user restart auto-team-pilot@<repo>` (on Windows until its `pythonw` is ended in Task Manager); don't restart it
 while it is planning, because that kills the planner. `architect` and `architect --resume` restart it themselves.
 An open view keeps its old updater, while its keys and buttons run the new code. Closing the view and opening it again
 doesn't change that: "Close view" only detaches, and the view and its updater go on. End it, then open it again:
````

- [ ] **Step 4: Run on Windows** `tests.windows.test_windows_runner` and `tests.windows.test_team`. Expected: OK.
- [ ] **Step 5: Commit** `feat(windows): an agent starts without a window`

---

### Task 6: The whole proof

No code. Whoever leads the work does it, on the commit that is to be merged.

- [ ] **Step 1: Linux:** the whole suite with `OLD_TEAM` set, `tests/compare.py /tmp/ao-part1` whole, seven modules with Python 3.10 and 3.14, `tests/bench.py team` for old and new. Expected: OK; 565 steps, 0 differ, one meant; no more than a tenth slower.
- [ ] **Step 2: Windows,** without `PYTHONUTF8` and with a short `TEMP`: all of `tests.windows`, `test_pilot`, `test_handoff`, `test_life`, `test_landing`, `test_agents`, `test_steer`, `test_habits`, `test_claims`, `test_lint`, `test_goals`, `test_plan`, `test_doctor`; then `tests/windows/stress.py`.
- [ ] **Step 3: The real Task Scheduler, with a stand-in for omp.** A team of three finishes; the autopilot stops it, a planner writes the next cycle, the team starts on it; `keep.py` is killed; stop; stop while it plans; an architect hands over to its team; windows are watched for at every 10 ms. Then the same over a forced restart of Windows. Expected: nothing comes twice, nothing is left, no window.
- [ ] **Step 4: The pull request.** GitHub runs the new jobs there for the first time: wait for them before saying that it can be merged. Its machines have a `make` and another Python.

## Putting it on the live copy

Not part of this plan. On Linux it changes nothing for the five teams recorded on dev-box: each has `make test` in its gate, or no `@fast-gate` line, which means the same, so their agents are told what they are told today. When it goes live, step 5's plan has the way: `autoteam/`, `team-state.py` and `team-route.py` are swapped in one step, and a running autopilot and an open view keep their old code until they are restarted.
