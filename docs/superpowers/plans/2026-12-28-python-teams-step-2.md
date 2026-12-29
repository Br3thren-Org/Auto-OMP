# Teams in Python, Step 2: Landing

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The six commands that change `main` or run its tests, `heavy land land-batch land-commit add wontfix`, run from the Python package `autoteam/`, on Linux, with the same behaviour as today.

**Architecture:** As in step 1: `auto-team.sh` hands the names on with `exec python3 -X utf8 autoteam`, and bash and Python work on one team side by side with the same files and locks. What starts, guards and ends processes goes to `autoteam/system/`; what may keep a change off `main` goes to `gates.py`; the landings themselves to `landing.py`, the operator's commands to `steering.py`. `tests/compare.py` compares old and new; it has 21 new scenarios for this step.

**Tech Stack:** Python 3.10+ standard library, git, coreutils' `timeout` and `nice`, procps, systemd; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 2 of its table)

## Global Constraints

- Python standard library only, 3.10 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats.
- Nothing changes for whoever uses it: the same commands, files and messages. The bash code is the specification. The only differences allowed are those in `MEANT` and `OUTSIDE` in `tests/compare.py`. Another one needs a ruling, never a changed scenario.
- Only `autoteam/system/` knows which system it is on: no `/proc`, `fcntl`, `os.getuid`, tmux, `signal`, `nice`, `timeout`, `pkill` or systemd elsewhere. (`cli.py` keeps its two `signal.signal` lines.)
- Everything is imported when the program starts, nothing later.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`).
- A command's old bash code goes in the task that moves it. No shims, no second copy, except functions that bash commands not yet moved still call.
- A function of the package has the name of the bash function it replaces, unless said otherwise: read that one first. Line numbers below are those of `auto-team.sh` at `db8804d`. `git show db8804d:auto-team.sh` has them after lines have moved.
- Comments say why, in plain words, in the style of the files around them. The long comments of `land`, `land-batch`, `render_check` and `leaving_nothing` hold what was learnt from real failures: they move with the code.

**Tests run on dev-box only, over ssh, never inside an omp session** (`docs/development.md` says why), with `/home/pure/.local/share/mise/installs/python/3.12/bin` first on `PATH`. The old checkout for the comparison: `git worktree add --detach /tmp/ao-step1 db8804d`. Never use `/work/src/Auto-OMP`: a live team may run from it. The whole suite is `python3 -B -m unittest discover tests` (20 minutes); the whole comparison takes 5.

## Differences that are meant

Each is in `MEANT` already, except the last, which no scenario of `tests/compare.py` shows. All other steps must be the same.

| What | bash | Python |
| --- | --- | --- |
| `todo` and `claim` below the top of a checkout | find no backlog: `todo` knows no items, `claim` checks nothing | work as at the top |
| `T land-batch` with an item that is not in the queue | moves `main`, then stops without a word; the items named after it keep claim and entry | finishes, and logs the item as accepted |
| `T land 001` | lands `c1-001` | says that `001` is not in the queue |
| `T land` without a recorded team | `unbound variable` | `no team recorded for <repo>` |
| `add`, `land-commit` with a directory that is no repository | two errors, the second one meaningless | the first one |
| `T land` when tracked files in its checkout are changed while it runs | throws the changes away after a page check; after a failed gate it carries them along, or git refuses to switch | puts them aside as `land-<time>.patch` in both cases, and says so with the command that brings them back |

The first one is a fault found in step 1 and fixed here, because it is one option of one git call.

Known, and left as it is: a page check that commits everything it finds (`git add -A`) in the gatekeeper's or integrator's checkout takes files there that were not tracked, and `T land` then puts the checkout back without them (scenario `page-check-leaves`). `T land-batch` says how to get them back. That needs a decision of its own.

## Review Focus

1. **What a landing says is seen while it runs, and is there if it is killed.** A landing takes minutes, and Python keeps output that goes into a pipe to itself. Task 4.
2. **An old and a new program landing on one team at once:** one after the other, both land, and `main` has both. Task 4.
3. **A backlog with CRLF line ends, without a last newline or with a byte that is not UTF-8:** `add`, `wontfix` and the DONE marks leave every other line as it was, byte for byte. Task 2.
4. **A second Ctrl-C while `land-commit` cleans up:** the gate is ended and the temporary checkout goes all the same. Task 3.
5. **The autopilot must not end the integrator's session during a landing:** it knows one by `auto-team.sh land` in the process list, which is now `autoteam land`. Task 1.

## Files

| File | Job |
| --- | --- |
| `autoteam/system/linux.py` | locks that can be waited for, tried and passed on; running a command as this program, beside it or apart from it; cleaning up on a signal; slots' `nice` and slice; time limits |
| `autoteam/heavy.py` | `heavy`: the CPU slots |
| `autoteam/gates.py` | what may keep a change off `main`: `@protect`, the fast gate, the page check. Today's `landing.py`, renamed, and more |
| `autoteam/landing.py` | `land`, `land-batch` |
| `autoteam/steering.py` | `add`, `wontfix`, `land-commit`: the operator's. Not in the spec's table: `landing.py` would be twice as long with them |
| `autoteam/gitrepo.py` | also: committing to `main` without a checkout, pushing |
| `autoteam/roster.py` | also: the settings a landing needs |
| `team-backlog.py` | `add` and `wontfix` become functions; their command line modes go. `doctor` and `lint` stay |
| `auto-team.sh` | hands the six names on; loses their code |
| `tests/compare.py` | has the scenarios already, tried with `db8804d` against itself: 361 steps, 0 differ |
| `tests/test_landing.py` | new: the Review Focus, and what else no test covers |

`doctor` stays in bash until step 3 and runs the page check itself. So `render_check`, `leaving_nothing`, `gate_apart`, `end_apart`, `push_error` and `safe` stay in bash until then, beside their Python versions. Nothing else exists twice.

---

### Task 1: What runs commands, and `heavy`

**Files:**
- Create: `autoteam/heavy.py`, `tests/test_landing.py`
- Rename: `autoteam/landing.py` to `autoteam/gates.py` (`git mv`)
- Modify: `autoteam/system/linux.py`, `gates.py`, `agents.py`, `gitrepo.py`, `roster.py`, `cli.py`, `auto-team.sh` (the `case` at 175; 463; delete 201-242's `exec_heavy` and `run_heavy`, and 3137-3152)

**Interfaces — Produces:**

```python
# system (linux.py): the code is in step 2
def lock(path, waiting="")          # context manager, yields the open file; waiting: said if somebody else has it
def try_lock(path)                  # the open file that has the lock, or None
def run_through(argv) -> int        # run a command in this program's place, signals and all
def run_holding(held, argv, **options) -> int   # the command has the lock on the open file held too; it must be T heavy
def run_apart(argv, **options) -> int           # in a session of its own, which is ended if this program is
def cleaning_up(clean)              # context manager: clean() at the end, also on INT, TERM and HUP
def heavy_command(run, argv) -> list; def limited(minutes, argv) -> list; def shell(command) -> list
def as_shell(status) -> int; def cpus() -> int

# gates.py: today's landing.py. Every function is called at the top of the checkout it is about.
def protected_in(team, base, head, *options)    # and the others: without here(), with team.dir for the records

# gitrepo.py
def push_error(text) -> str         # moves here from landing.py: push_main needs it as well

# roster.py
class Team:                         # new fields, with the defaults of load_team (396-421)
    dir: str                        # <common dir>/auto-team
    settings: dict                  # the team file's own: AUTOPLAN, MAX_CYCLES, CYCLE
    fast_gate: str = "make test"; gate_retries: int = 1; gate_timeout: int = 0; land_max: int = 6
def load_team(repo) -> Team         # Stop("no team recorded for <repo>"); team(here) uses it when there is one
```

- [ ] **Step 1: Write the failing tests** in `tests/test_landing.py`, with `TeamCase` of `tests/harness.py`.

```python
"""What landing does that no other test covers."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import TeamCase, item  # noqa: E402


class Landing(TeamCase, unittest.TestCase):
    def test_the_autopilot_sees_a_heavy_command(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        T = f"{e.scripts}/auto-team.sh"
        p = subprocess.Popen([T, "heavy", "sh", "-c", "echo up; exec sleep 30"], cwd=e.repo, env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.terminate)  # which ends the sleep too
        self.assertEqual(p.stdout.readline(), "up\n")
        ask = 'source <(sed -n "/^integrator_running() {/,/^}/p" "$0"); integrator_running "$1"'
        self.assertRegex(e.sh("bash", "-c", ask, T, str(os.getpid())).stdout, r"auto-?team\S* heavy")

    def test_the_backlog_is_found_below_the_top_of_a_checkout(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core") + " needs: c1-001"])
        below = f"{e.repo}-coder1/src"
        os.mkdir(below)
        T = f"{e.scripts}/auto-team.sh"
        self.assertIn("c1-001", e.sh(T, "todo", cwd=below).stdout)
        r = e.sh(T, "claim", "c1-002", cwd=below, check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("c1-002 needs c1-001, not DONE on main yet", r.stderr)
```

- [ ] **Step 2: Run them.** Expected: the second fails (`no docs/goals/...`). The first passes while `heavy` is bash, and fails after step 5 until line 463 is changed. Show both in the report.
- [ ] **Step 3: Write `system/linux.py`.** This code is tested: `T heavy` with it passes `test_render_gate` and `test_steer` (61 tests), and a small driver showed for TERM, KILL, INT and HUP that the lock stays with the gate of a killed landing, that what a gate leaves behind has neither lock nor slot, and that `run_apart` ends a gate that ignores TERM.

`lock` replaces the one that is there; `ENDS` and what follows is new. Imports: `contextlib fcntl os signal socket subprocess time`.

```python
@contextlib.contextmanager
def lock(path, waiting=""):
    """Hold the lock on a file, the one flock(1) takes: it ends with the process, however that ends. waiting is
    said if somebody else has it."""
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (fcntl.LOCK_NB if waiting else 0))
        except BlockingIOError:
            print(waiting, flush=True)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield f


def try_lock(path):
    """The open file that holds the lock for as long as it is open, or None if somebody else has the lock."""
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


HEAVY_SLICE = "auto-team-heavy.slice"  # auto-team.sh writes it at the start of a team
ENDS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # what tells a program to end


def ignore_ends():
    """From here on nothing tells this program to end, nor what it starts. A signal that has come already is dealt
    with first, by the handler there was."""
    for sig in ENDS:
        signal.signal(sig, signal.SIG_IGN)


def as_shell(status):
    """A status as a shell has it: 128 and the signal's number for a program that died of one."""
    return 128 - status if status < 0 else status


def run_through(argv):
    """Run a command and end as it ends: this program only stands between it and the caller. A TERM or HUP that
    reaches this program alone is passed on. An INT comes from a terminal, which sends it to the command as well,
    unless that has moved to a process group of its own (timeout does): then it is passed on too."""
    got, child = [], None

    def pass_on(sig, _):
        got.append(sig)
        with contextlib.suppress(ProcessLookupError):
            if child and (sig != signal.SIGINT or os.getpgid(child.pid) != os.getpgrp()):
                os.kill(child.pid, sig)
    for sig in ENDS:
        signal.signal(sig, pass_on)
    child = subprocess.Popen(argv)
    if got and got[-1] != signal.SIGINT:  # it came while the command was being started
        child.send_signal(got[-1])
    status = as_shell(child.wait())
    # Ended by the signal this program had too: it ends the same way, so that a caller sees an interruption.
    if got and status == 128 + got[-1]:
        signal.signal(got[-1], signal.SIG_DFL)
        os.kill(os.getpid(), got[-1])
    return status


def run_holding(held, argv, **options):
    """Run a command that has the lock on the open file held as well, so that somebody who waits for the lock waits
    for the command too if this program is killed. It must be T heavy, which passes no open file on: a process that
    its own command leaves behind has no lock."""
    # Not subprocess.run: that kills the command when this program is interrupted, and the lock would be free.
    return as_shell(subprocess.Popen(argv, pass_fds=(held.fileno(),), **options).wait())


def run_apart(argv, **options):
    """Run a command in a session of its own. If this program is told to end meanwhile (cleaning_up), all of that
    session is ended first. It has none of this program's locks: one that hangs, or leaves a process behind, holds
    up nobody."""
    child = subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, **options)
    try:
        return as_shell(child.wait())
    except BaseException:
        ignore_ends()
        end_session(child)
        raise


def end_session(leader):
    """TERM to all of a session, then KILL to what is left of it after 10 s. By the session, not the process group:
    timeout, which T heavy runs, moves to a group of its own."""
    for sig in ("-TERM", "-KILL"):
        if subprocess.run(["pkill", sig, "-s", str(leader.pid)]).returncode:
            return  # nothing is left of it
        for _ in range(100):
            leader.poll()  # else it stays in the process list
            if subprocess.run(["pgrep", "-s", str(leader.pid)], stdout=subprocess.DEVNULL).returncode:
                return
            time.sleep(0.1)


@contextlib.contextmanager
def cleaning_up(clean):
    """Run what follows, then clean(), however that ends. On INT, TERM and HUP too: the program then ends with 128 and
    the signal's number, as a shell does, and none of them cuts clean() short."""
    told = []

    def end(sig, _):
        told.append(sig)
        if len(told) == 1:  # a second one has nothing to add
            raise SystemExit(128 + sig)
    for sig in ENDS:
        signal.signal(sig, end)
    try:
        try:
            yield
        finally:
            ignore_ends()
    finally:  # also if the first signal comes just now
        clean()


def cpus():
    return len(os.sched_getaffinity(0))


def heavy_command(run, argv):
    """A test or build command at nice 10, and in the slice that caps them all together when the user's systemd can
    be reached. Its scope is named after the agent's run, so that stopping the agent stops its tests too
    (auto-omp.sh __kill)."""
    argv = ["nice", "-n", "10", *argv]
    units = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd/user")
    if os.path.isfile(f"{units}/{HEAVY_SLICE}") and not subprocess.run(
            ["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        scope = f"auto-heavy:{run}:{os.getpid()}-{time.monotonic_ns() % 32768}"
        return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={HEAVY_SLICE}", f"--unit={scope}", "--", *argv]
    return argv


def limited(minutes, argv):
    """A command that is told to end after so many minutes, and made to 30 s later; 0 for no limit."""
    return ["timeout", "--kill-after=30", f"{minutes}m", *argv] if minutes else argv


def shell(command):
    """What runs a roster's command line."""
    return ["bash", "-c", command]
```

Two traps this code avoids. `run_holding` does not use `subprocess.run`, which kills the command when this program is interrupted: the lock would be free while the gate still runs. `cleaning_up` does not ignore signals inside its handler: Python then prints a traceback for a second signal that has arrived already.

- [ ] **Step 4: Write `heavy.py`** (3137-3152):

```python
"""T heavy: tests and builds, a few at a time."""
import os
import random
import re
import sys

from .gitrepo import Stop, here
from .roster import run_name
from .system import cpus, heavy_command, lock, run_through, try_lock


def heavy(*command):
    """Run a command in one of the machine's shared slots and end as it ends. This program keeps the slot for as long
    as the command runs, and the command does not have it: a process that it leaves behind (a preview server, a
    browser) would keep the slot for as long as that lives."""
    h = here()
    top = os.path.join(h.team_dir, "slots")
    os.makedirs(top, exist_ok=True)
    # Tests and builds use several cores each (pytest, mypy, vitest, tsc, next build), so a quarter
    # of the cores as slots already fills the machine; the slice caps them together.
    slots = os.environ.get("AUTO_TEAM_HEAVY_SLOTS") or str(cpus() // 4)
    if not re.fullmatch("[0-9]+", slots):
        raise Stop(f"AUTO_TEAM_HEAVY_SLOTS is '{slots}', but it takes a whole number of commands")
    slots = max(2, int(slots))
    argv = heavy_command(run_name(h.top), command)
    for n in range(slots):
        slot = try_lock(os.path.join(top, str(n)))
        if slot:
            with slot:
                return run_through(argv)
    print(f"auto-team: all {slots} heavy-command slots are busy; waiting for one", file=sys.stderr, flush=True)
    with lock(os.path.join(top, str(random.randrange(slots)))):
        return run_through(argv)
```

`AUTO_TEAM_HEAVY_SLOTS` takes a whole number, as `AUTO_TEAM_WAIT` does; bash took anything else for 0, and so for 2.

- [ ] **Step 5: Hand `heavy` on.** `COMMANDS` gets `"heavy": (heavy, 1, "heavy <command...>", sys.maxsize)`, the `case` in `auto-team.sh` the name. In `integrator_running` (463) the pattern becomes `(auto-team\.sh|autoteam) (heavy|land)|pytest|...`. bash's `render_check` and `fast_gate` go on calling `"$SELF" heavy`.
- [ ] **Step 6: Rename `landing.py` to `gates.py`** and take `here()` out of it. `submit` and `reviewed` go to the top of the checkout first (`os.chdir(h.top)`, as bash did when there is a `@protect` line, and `wait` does already), so every git of `gates.py` runs without `cwd`. `line_refused` and `protect_unread` use `team.dir`. `render_waits(team)` loses its second argument.
- [ ] **Step 7: `newest_backlog` gets `--full-tree`** in its `git ls-tree`, which then takes `docs/goals/` from the top of the repository wherever it is run. `wait` keeps its `chdir`: the page check's paths need it.
- [ ] **Step 8: Run**

`python3 -B -m unittest tests.test_landing tests.test_agents tests.test_claims tests.test_steer tests.test_render_gate` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step1` — Expected: `0 differ`; `meant` are the step of `below-the-top` and nothing else.

- [ ] **Step 9: Commit** `feat(team): heavy commands run from Python`

---

### Task 2: The operator's backlog: `add` and `wontfix`

**Files:**
- Create: `autoteam/steering.py`
- Modify: `autoteam/gitrepo.py`, `team-backlog.py`, `cli.py`, `auto-team.sh` (delete 2734-2801 and `deliver`; `steer`, `commit_backlog` and `push_main` stay for the landings until their own tasks)
- Test: `tests/test_landing.py`, `tests/test_steer.py`

**Interfaces — Consumes:** `lock(path, waiting)`, `cleaning_up`, `load_team`. **Produces:**

```python
# gitrepo.py
def check_no_main_checkout() -> None                # Stop with bash's text (545-548)
def commit_backlog(ref, text, message) -> bool      # ref: "<commit>:<path>"; False if main is not at that commit any more
def push_main(team_dir) -> None                     # push_main: 589-603

# steering.py
def steer(repo)  # context manager, yields the Team: at the repo's top, nobody has main checked out, the landing lock is held
def add(repo, *new); def wontfix(repo, item, reason)

# team-backlog.py
def add(text, prefix, new) -> list[str]             # the new lines; BadItem(text) for a line that is none
def wontfix(text, iid, reason) -> str               # the whole new text; BadItem too
class BadItem(ValueError): ...
```

- [ ] **Step 1: Write the failing test.** `test_steer` and the scenarios `add`, `wontfix` and `push` cover the rest.

```python
    def test_a_change_to_the_backlog_leaves_every_other_line_as_it_was(self):
        for lines in (b"- [ ] c1-001 (core, S, P0): One \xe2\x80\x94 works\r\n- [ ] c1-002 (core, S, P0): Two \xff \xe2\x80\x94 works\r\nnotes\x0c more\r\n",
                      b"- [ ] c1-001 (core, S, P0): One \xe2\x80\x94 works\n- [ ] c1-002 (core, S, P0): Two \xe2\x80\x94 works"):
            with self.subTest(lines=lines):
                e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
                f = "docs/goals/cycle-1/BACKLOG.md"
                with open(f"{e.repo}/{f}", "wb") as out:
                    out.write(lines)
                e.sh("bash", "-c", f"git add -A && git commit -qm odd && git update-ref refs/heads/main HEAD")
                main = lambda: subprocess.run(["git", "show", f"main:{f}"], cwd=e.repo, env=e.env, capture_output=True, check=True).stdout
                e.team("wontfix", e.repo, "c1-001", "no")
                closed = lines.replace(b"- [ ] c1-001 (", b"- [x] c1-001 WONTFIX(no) (")
                self.assertEqual(main(), closed)
                e.team("add", e.repo, "core, S, P1: New — it works")
                end = b"" if closed.endswith(b"\n") else b"\n"
                added = closed + end + "- [ ] c1-003 (core, S, P1): New — it works\n".encode()
                self.assertEqual(main(), added)
                self.run_as(e, "lead", "land-batch", "c1-003")
                self.assertEqual(re.sub(rb" DONE\(\w+\)", b"", main()), added.replace(b"[ ] c1-003", b"[x] c1-003"))
```

- [ ] **Step 2: Run it.** It passes with bash: it pins what it does. Prove it against the new code by reading the backlog as text once (`text=True`), which changes CRLF.
- [ ] **Step 3: Write the code** (2734-2801, 1336-1345, 544-563, 575-603). Traps:
  - `steer` goes to the repository first (`git -C <repo> rev-parse --show-toplevel`, else `not a git repository: <repo>`) and only then calls `here()`, which is remembered. A worktree of an agent has no team of its own: `no team recorded for <its path>`. The team file's `REPO` is where it then stands.
  - The relative path of `@file` is the caller's: files are read before `steer`. Every item is checked before waiting for a landing and before anything changes. Lines of a file are trimmed and empty ones left out.
  - `add` numbers past `team/batch`'s copy of the same backlog too, if there is one (2752-2754).
  - `commit_backlog` never has a checkout: `hash-object -w --stdin`, `read-tree` and `update-index` with a `GIT_INDEX_FILE` of its own in the temporary directory, `write-tree`, `commit-tree`, and `update-ref` with the old commit. Nothing stays in the temporary directory, also when it fails.
  - `wontfix` holds the item's claim (`claims/<item>`, owner `operator`) while `main` changes, and gives it back however it ends: `cleaning_up`. It must not give back a claim it did not get.
  - Who is told by `add`: every agent whose run has neither `.done` nor `.failed` (2761-2767). The message is posted from `operator`.
  - `push_main`: no `origin`, no push, and the record goes. `timeout 120` ends it (status 124 is `no answer from origin within 120 s`); the last three lines of its output are shown; the record's time stays that of the first failure until origin has that commit (589-603). `push-failed` is read by `team-state.py`.
  - `add`'s warning at the end of a cycle asks `auto-omp.sh goal-state <repo>` and reads `AUTOPLAN`, `MAX_CYCLES` and `CYCLE` from the team file; it goes to stderr after the output (2769-2778).
  - An error of `team-backlog.py` is shown without `auto-team: ` before it, as `claim` does.
- [ ] **Step 4: `test_a_backlog_change_fails_when_main_moved_after_the_backlog_was_read`** hooks the helper's process, which is gone. Its stand-in becomes git, and nothing else in the test changes:

```python
            path = self.shim(e, '{real} "$@"; rc=$?\n'
                                f'[[ $1 != show || $2 != *BACKLOG.md ]] || {{real}} -C {e.repo} update-ref refs/heads/main refs/heads/op/next\nexit $rc\n', "git")
```

- [ ] **Step 5: Add both to the `case` and to `COMMANDS`** with bash's usage lines (2735, 2780): `add` needs 2 and takes any number, `wontfix` takes exactly 3 and says its usage for more. Delete the bash, and `add` and `wontfix` from `team-backlog.py`'s `main` and its text at the top.
- [ ] **Step 6: Run**

`python3 -B -m unittest tests.test_landing tests.test_steer tests.test_lint tests.test_doctor` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step1` — Expected: `0 differ`; new among `meant`: `T add /tmp ...`.

- [ ] **Step 7: Commit** `feat(team): add and wontfix run from Python`

---

### Task 3: The gates, and `land-commit`

**Files:**
- Modify: `autoteam/gates.py`, `steering.py`, `cli.py`, `auto-team.sh` (delete 2802-2853, `steer`, `drop_land_checkout` and `by_agent`)
- Test: `tests/test_landing.py`

**Interfaces — Consumes:** `steer`, `run_apart`, `cleaning_up`, `push_main`. **Produces:**

```python
# system
def in_a_run() -> bool              # by_agent: TMUX names the terminal of an auto-omp run
# gates.py
def fast_gate(team, log, run) -> int                       # 0, or how often it failed
class Checked(NamedTuple): status: int; why: str; shots: str
def render_check(team, directory, log, name, run) -> Checked   # directory: the team's
def leaving_nothing(check)                                 # returns what check() returned
def forget_records(team) -> None
def tail(path, lines) -> None                              # prints a log's last lines
```

- [ ] **Step 1: Write the failing test.** `test_steer` has eight tests of `land-commit`, `test_render_gate` two.

```python
    def test_a_second_interruption_does_not_cut_the_clean_up_short(self):
        e = self.team("coder1 | builder | * | Coder\n@fast-gate trap '' TERM; echo $$ >$HOME/gate; exec sleep 60\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch")
        before = e.sh("git", "worktree", "list").stdout
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "land-commit", e.repo, "op"], cwd=e.repo, env=e.env, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        gate = os.path.join(e.home, "gate")
        e.until(lambda: e.read(gate).strip(), 20, "the gate to start")
        for _ in range(3):  # the gate ignores TERM, so its end takes 10 s: time for more of them
            p.send_signal(signal.SIGINT)
            time.sleep(0.5)
        err = p.communicate(timeout=40)[1]
        self.assertEqual((p.returncode, err), (130, ""))
        self.assertFalse(os.path.exists(f"/proc/{e.read(gate).strip()}"))
        self.assertEqual(e.sh("git", "worktree", "list").stdout, before)
        self.assertEqual([d for d in os.listdir(e.home) if "-land." in d], [])
```

- [ ] **Step 2: Run it.** It passes with bash: it pins what it does. Prove it against the new code by letting `cleaning_up` leave the signals as they are once.
- [ ] **Step 3: Add the gates to `gates.py`.** This code is tested: run beside the bash functions in 28 cases (findings, pictures, signals, the time limit, odd output, odd file names, commits and branches of the command's own), it gave the same status, reason, record, log and files in all of them.

```python
# The shell around the command says nothing itself (bash's "Killed" for a command that died of a signal would be taken
# for the command's last line); the command's own output goes on as it was. It outlives the limit's TERM and waits for
# the command: timeout waits for this shell, so a command that ignores TERM is still there for its KILL 30 s later. And
# it writes no status for a run the limit ended, however the command took the TERM (one that then exits 0 has not passed).
KEEP_STATUS = 't=; trap "t=1" TERM; exec 3>&2 2>/dev/null; bash -c "$1" 2>&3 3>&-; s=$?; [ -n "$t" ] || echo "$s" >"$2"; exit "$s"'


def fast_gate(team, log, run):
    """Run the fast gate in the current checkout, its output added to log. A timing flake under load fails a different
    test each run: a failed gate is rerun (@gate-retries times) before it counts. Returns 0, or how often it failed.
    run(argv, **options) runs a command and returns its status (run_holding or run_apart)."""
    tries = 0
    while True:
        with open(log, "ab") as out:
            if not run([SELF, "heavy", *limited(team.gate_timeout, shell(team.fast_gate))], stdout=out, stderr=out):
                return 0
        tries += 1
        if tries > team.gate_retries:
            return tries
        again = f"the fast gate failed; rerunning it to rule out a flake ({tries} of {team.gate_retries})"
        print(again)
        write(log, again + "\n", "a")


class Checked(NamedTuple):
    """How the page check went."""
    status: int  # 0: no finding, 1: findings, 2: it could not run
    why: str     # why it could not run
    shots: str   # the directory of its pictures, kept only for a finding


def render_check(team, directory, log, name, run):
    """Run the page check in the current checkout the way the fast gate is run, its output added to log.
    AUTO_TEAM_SHOTS tells it where its pictures go. Only the command's own status blames anyone: it is written to a
    file beside the command, where what runs it (heavy, systemd-run, timeout) cannot stand in for it. When it could
    not run (any other status of its own than 0 and 1, its death by a signal, the time limit, or a wrapper that ended
    before the command did), render-failed keeps why for status and the view (when that began, the command, why,
    name) until a check runs again."""
    began = time.time()
    failed, status = f"{directory}/render-failed", f"{directory}/render-status.{os.getpid()}"
    shots = f"{directory}/shots/{int(began)}-{name[:120]}"
    if os.path.exists(shots):
        shots += f".{os.getpid()}"
    os.makedirs(shots)
    drop(status)
    before = os.path.getsize(log) if os.path.exists(log) else 0
    with open(log, "ab") as out:
        rc = run([SELF, "heavy", *limited(team.gate_timeout, ["bash", "-c", KEEP_STATUS, "_", team.render, status])],
                 stdout=out, stderr=out, env={**os.environ, "AUTO_TEAM_SHOTS": shots})
    own = read(status).strip()  # nothing: the command did not end by itself
    drop(status)
    if own != "1" or not os.listdir(shots):  # no finding, or one without a picture
        drop(shots)
        shots = ""
        if not os.listdir(f"{directory}/shots"):
            os.rmdir(f"{directory}/shots")
    if own in ("0", "1"):
        drop(failed)
        return Checked(int(own), "", shots)
    # A run the limit ended has no status of its own: timeout reports 124, or dies of its own KILL (137) with a command
    # that outlived TERM by 30 s. A 137 before the limit was reached is not the limit's: something else ended them all
    # (the kernel or systemd, out of memory, most likely), and the operator is told that, with the command's last line.
    minutes = team.gate_timeout
    if not own and minutes and (rc == 124 or rc == 137 and time.time() - began >= minutes * 60):
        why = f"it ran longer than {minutes} minute{'s' * (minutes != 1)}"
    else:
        rc = int(own or rc)
        why = f"{last_words(log, before) or 'it printed nothing'} ({f'status {rc}' if rc <= 128 else f'ended by signal {rc - 128}'})"
    since = read(failed).partition("\n")[0]  # the time stays that of the first failure: how long nothing has landed for it
    write(failed, f"{since if re.fullmatch('[0-9]+', since) else int(time.time())}\n{team.render}\n{why}\n{name}\n")
    return Checked(2, why, "")


def last_words(log, start):
    """The last line that says something of what was added to a log since it was start bytes long, as one line of plain
    text. heavy's own line about waiting for a slot doesn't count."""
    with open(log, "rb") as f:
        f.seek(start)
        text = f.read().decode("utf-8", "surrogateescape")
    last = ""
    for line in text.split("\n"):
        line = re.sub(r"[\x00-\x20\x7f]+", " ", re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line)).strip(" ")
        if line and not re.fullmatch(r"auto-team: all [0-9]+ heavy-command slots are busy; waiting for one", line):
            last = line
    return last[:300]


def untracked():
    return set(git("ls-files", "-z", "--others", "--exclude-standard").stdout.split("\0")) - {""}


def leaving_nothing(check):
    """Run check() in this checkout, which is on a commit and no branch, and take away what it left there: the checkout
    is put back on that commit (the command may have committed or checked out), its changes to tracked files go, and so
    do the files it made that git neither tracks nor ignores. What git ignores stays (a build, the node_modules), and
    so does what was there before: T land refuses a checkout with changes to tracked files, but not one with files of
    the agent's own (notes, a .env the project forgot to ignore), and the integrator lands from the main checkout."""
    at, had = git("rev-parse", "HEAD").stdout.strip(), untracked()
    result = check()
    git("switch", "-q", "--discard-changes", "--detach", at, errors=None)
    for f in untracked() - had:
        drop(f)
        if os.path.dirname(f):
            with contextlib.suppress(OSError):  # the first directory that is not empty
                os.removedirs(os.path.dirname(f))
    return result
```

- [ ] **Step 4: Write `land_commit`** (2802-2853). Traps:
  - The refusals come in bash's order: usage, `in_a_run()`, and only then `steer`.
  - The temporary checkout lies beside the repository and is called `<repo>-land.` and something (`docs/steering.md` says so): `tempfile.mkdtemp(prefix=..., dir=...)`. It goes however this ends: `cleaning_up`, with `git worktree remove --force`, `rmtree` and `git worktree prune`, from the repository's top.
  - `.env` is copied unless the checkout has one. It is a secret: the copy keeps the file's mode.
  - What lands is the merge commit made here, whatever the gate or the check does to the checkout. `main` is moved with the old commit named, after a look that it is still there.
  - The gate runs with `run_apart`: a gate that hangs must not hold the landing lock.
  - The log's name has the second it began in: `land-<seconds>.log`. A conflict shows the last 40 lines of git's output from it.
  - `render_check` gets `safe(name)` as the name; `roster.safe` does what bash's does.
- [ ] **Step 5: `test_a_check_that_runs_past_the_limit_cannot_run`** moves the clock with a `date` of its own, which only bash asks. In task 4 `land` is Python. Give the test, now, both clocks, so that it holds for either:

```python
            e.write("bin/sitecustomize.py", "import os, time\nreal = time.time\n\n\ndef moved_on():\n    try:\n        with open(os.path.expanduser('~/clock-ahead')) as f:\n"
                                            "            return real() + int(f.read())\n    except OSError:\n        return real()\n\n\ntime.time = moved_on\n")
            limit, longer = {"PATH": f"{shim}:{e.env['PATH']}", "PYTHONPATH": shim}, "it ran longer than 2 minutes"
```

`render_check` asks `time.time()` for this reason, not a monotonic clock.
- [ ] **Step 6: Hand `land-commit` on**, needs 2, any number more; its usage is `land-commit <repo> <branch-or-commit> [--no-gate]`, also for two names or none beside `--no-gate`. Delete the bash. `gate_apart`, `end_apart`, `render_check` and `leaving_nothing` stay for `doctor`.
- [ ] **Step 7: Run**

`python3 -B -m unittest tests.test_landing tests.test_steer tests.test_render_gate tests.test_doctor` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step1` — Expected: `0 differ`; new among `meant`: `T land-commit /tmp main`.

- [ ] **Step 8: Commit** `feat(team): the operator's landing runs from Python`

---

### Task 4: `land`

**Files:**
- Create: `autoteam/landing.py`
- Modify: `autoteam/board.py`, `gitrepo.py`, `cli.py`, `auto-team.sh` (delete 2859-3050, `item_lane`, `item_line`, `maybe_fresh`, `render_waits` and `render_needed`; what `land-batch` calls stays until task 5)
- Test: `tests/test_landing.py`

**Interfaces — Consumes:** Tasks 1 to 3. **Produces:**

```python
# gitrepo.py
def mark_done(label, items) -> None         # mark_done: 565-577; Stop if main moved
# board.Board
def accept(self, item, who, verb) -> None   # accept_item: 786-792. An item without an entry is no error
# landing.py
def land(*args)
class Attempt(NamedTuple):                  # how one group fared
    status: str         # "landed", "failed", "conflict", "cannot check", "protected"
    item: str = ""      # the one in conflict, or the one with files the team may not change
    files: tuple = ()   # those files
    what: str = ""      # what failed: "the fast gate" or "the page check"
    log: str = ""
    shots: str = ""
    why: str = ""       # why the page check could not run
```

- [ ] **Step 1: Write the failing tests.**

```python
    def hand_in(self, e, who, n):
        """An item built by who and reviewed by the gatekeeper."""
        T, i = f"{e.scripts}/auto-team.sh", f"c1-00{n}"
        e.sh("bash", "-c", f'git switch -q -c team/{i} main && echo {n} >{n} && git add {n} && git commit -qm {n} && "$0" submit {i} x', T, cwd=f"{e.repo}-{who}")
        e.sh("bash", "-c", f'"$0" review && git switch -q -c review/{i} team/{i} && "$0" reviewed {i} ok', T, cwd=f"{e.repo}-keeper")

    def test_a_landing_says_what_it_does_while_it_does_it(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate while [ ! -e $HOME/go ]; do sleep 0.1; done\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "land"], cwd=f"{e.repo}-keeper", env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        self.assertTrue(select.select([p.stdout], [], [], 15)[0], "nothing said while the gate runs")
        self.assertIn("running the fast gate", p.stdout.readline())
        e.write("h/go", "")
        self.assertIn("LANDED: c1-001", p.communicate(timeout=30)[0])

    def test_two_landings_at_once_go_one_after_the_other_whichever_program_runs(self):
        old = os.environ.get("OLD_TEAM") or None
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate echo in >>$HOME/gates; sleep 2; echo out >>$HOME/gates\n",
                      [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        self.hand_in(e, "coder1", 2)
        new = f"{e.scripts}/auto-team.sh"
        ps = [subprocess.Popen([T, "land", "--only", i], cwd=where, env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
              for T, i, where in ((old or new, "c1-001", f"{e.repo}-keeper"), (new, "c1-002", e.repo))]
        out = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0], out)
        self.assertEqual(e.read(e.home, "gates").split(), ["in", "out"] * 2)
        self.assertEqual(sum("waiting for the landing lock" in o for o in out), 1, out)
        self.assertEqual(e.sh("git", "show", "main:1", "main:2").stdout, "1\n2\n")
```

- [ ] **Step 2: Run them.** They pass with bash: they pin what it does. Prove the first against the new code by taking the line buffering out once.
- [ ] **Step 3: Write the code** (2859-3050; read its long comments first, they are the design). `cli.py` sets `sys.stdout.reconfigure(line_buffering=True)` for `land`, `land-batch`, `land-commit`, `add` and `wontfix`. Traps:
  - Checks before the lock, in bash's order: the kind of agent, `--only` without items, a dirty checkout, then every named item (id, queued, reviewed, lane). Without a recorded team: `load_team`'s `Stop`.
  - The queue and `main`'s backlog are read once for the choice (2879-2910). Items named twice stay twice, as today.
  - An item already in the integrator's open `team/batch` is skipped, also one that was named (2905-2908).
  - The group: named items first, then the oldest reviewed fast ones up to `land_max`; while `render_waits`, those that need the check come last or not at all, and are named (2881-2894).
  - The branch of an item is the one its entry named when the landing began; its commits are taken as they are when it is merged. `@protect` is looked at after each merge, against the commit before it, not in the branch's own diff (2925-2935).
  - The gate and the check get `run_holding` with the landing lock's file, so that a landing that is killed leaves the lock with its gate.
  - `main` moves to the merge commit made before the gate ran. Then in this order: `mark_done`, `push_main`, each item's `accept` and the deletion of its two branches, whose failure is no error.
  - The loop (2966-3014) decides what is tried next. Its rules, each with a test in `test_render_gate`: a conflict or a protected file takes the item out of the group, and only alone is it the item's own doing; a check that could not run holds back every item that needs it, and the whole group if that leaves it as it was; a failure halves the group, rounding up; after the first culprit the rest get one more try, and a second failure stops the landing.
  - At the end the checkout is at `main` without a branch, and the lock is given back before the summary is printed. A `Stop` on the way leaves the checkout as bash does.
  - The summary's lines are for a shell: reasons with `texts.quoted`, the command of `protect_list` with `texts.q` (3017-3047). `FAILED` is preceded by the log's last 40 lines.
  - Status 1 if anything failed, was in conflict, protected or held back, and then no fresh session.
- [ ] **Step 4: Hand `land` on**, needs 0, any number more, and delete the bash.
- [ ] **Step 5: Run**

`OLD_TEAM=/tmp/ao-step1/auto-team.sh python3 -B -m unittest tests.test_landing tests.test_agents` — Expected: OK.
`python3 -B -m unittest tests.test_render_gate tests.test_steer tests.test_claims tests.test_team` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step1` — Expected: `0 differ`; new among `meant`: `T land 001` and `T land  c1-001`.

- [ ] **Step 6: Commit** `feat(team): landing runs from Python`

---

### Task 5: `land-batch`, and what is left over

**Files:**
- Modify: `autoteam/landing.py`, `cli.py`, `auto-team.sh` (delete 3051-3136 and every function without a caller), `docs/development.md`, `docs/landing.md` and others that say which program does what
- Test: `tests/test_landing.py`

**Interfaces — Consumes:** everything above. **Produces:** `def land_batch(*items)`.

- [ ] **Step 1: Write the failing test.**

```python
    def test_a_batch_finishes_although_an_item_is_not_queued(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate true\n", [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        e.sh("git", "merge", "-q", "--no-ff", "-m", "Merge c1-001", "review/c1-001")
        r = self.run_as(e, "lead", "land-batch", "c1-002", "c1-001")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("with c1-002 c1-001 DONE", r.stdout)
        self.assertEqual(os.listdir(f"{e.repo}/.git/auto-team/ready"), [])
        self.assertEqual(e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout.count("[x]"), 2)
```

- [ ] **Step 2: Run it.** Expected: FAIL, `(1, '') != (0, '')`.
- [ ] **Step 3: Write the code** (3051-3136). Traps:
  - The items' ids are checked before the lock; they need not be queued. No items at all is a batch of notes.
  - `main` is merged into the batch if it has moved, and what lands is the commit after that merge, whatever the page check does to the checkout.
  - Past its cap the batch takes no commit but a revert: `past_cap` changes two of the refusals (3073-3083).
  - After a page check the checkout is the integrator's own and stays as it is. What to undo is worked out from what was untracked before, the branch, its new commits and the changed files (3087-3125); every command in it is quoted for a shell and loses no untracked file. `test_what_land_batch_says_to_undo_is_safe_to_run_and_keeps_what_is_not_tracked` runs them.
  - A finding's last 15 lines go to stderr, before the message.
  - The order at the end: move `main`, `mark_done`, `push_main`, accept every item, give the lock back, print.
- [ ] **Step 4: Hand `land-batch` on, delete the bash,** and look for functions and variables without a user, as at the end of step 1: `for f in $(grep -oE '^[a-z_]+\(\)' auto-team.sh | tr -d '()')`, counting the uses of each, comments aside. Expected to go now: `accept_item check_no_main_checkout commit_backlog fast_gate forget_records holding line_refused locked main_checkouts mark_done protect_list protect_unread protected_found protected_in push_main render_wanted some_of valid_item` and `RENDER_AGAIN`. The report says of each that stays who calls it.
- [ ] **Step 5: Documentation.** `docs/development.md`: `autoteam/` runs landings and steering too, and `OLD_TEAM` turns on the tests that run an old and a new program on one team. The comment at the top of `auto-team.sh` stays: `T help` prints it.
- [ ] **Step 6: Prove the whole step.**

`OLD_TEAM=/tmp/ao-step1/auto-team.sh python3 -B -m unittest discover tests` — Expected: OK, 1 skipped.
`python3 -B tests/compare.py /tmp/ao-step1` — Expected: `0 differ`, and `meant` are the six steps of the table above.
`python3 -B tests/bench.py team --trials 3`, here and with `--scripts /tmp/ao-step1` — Expected: no worse than before by more than a tenth (200 s).

- [ ] **Step 7: Commit** `feat(team): landing a batch runs from Python`

---

## Putting it on the live copy

Only after a real cycle has run on step 1; when that is enough is the operator's decision. Then, with the operator's word, and while the team neither lands nor plans:

1. Take the files from `git archive` of the merged commit, not from a working tree, and unpack them beside their places.
2. `team-backlog.py` first, renamed into place. From here to 4, `add` and `wontfix` of the old program fail and change nothing: the operator doesn't use them in this minute.
3. `autoteam/` as one directory, in one step, so that a command that starts just now finds one version of it and not none:

   ```bash
   python3 -c 'import ctypes, os, sys; a, b = map(os.fsencode, sys.argv[1:]); sys.exit(ctypes.CDLL(None).renameat2(-100, a, -100, b, 2) and "not swapped")' autoteam autoteam.new
   ```

   Tried on dev-box: 101 swaps while another process read from the directory 2,535 times, and it was never missing. Commands that are running have all they need in memory. One that starts in the very moment of the swap can load parts of both versions and end in an `ImportError` before it does anything: the agent repeats it.

   `autoteam.new` is the old directory now. Keep it until this step has proved itself, for going back, and remove it before the next swap.
4. `auto-team.sh` last, renamed into place. A landing that the old program has begun goes on; its gate then runs through the new `T heavy`, which is tested.
5. Restart the autopilot of each running team, never while it plans (that would cut the planning short):

   ```bash
   systemctl --user restart auto-team-pilot@<repo>
   ```

   A running one keeps its old code: it does not recognise `autoteam land` as a landing and could end the integrator's session in the middle of one. Starting the team again does not do it: `enable --now` leaves a running autopilot alone.
6. `T todo`, `T claims` and `T queue` in the live repo, and `T heavy true`: they change nothing. Then watch the first landing: `main` moves, the item is DONE and pushed, and its claim is gone.

The live copy is on the branch `live/step-1` since 29 December: step 1 and one commit (`15d41a3`) that keeps the old `T land` from dropping commits of `main`. The files of this step replace that commit, which they don't need. Going back is to `15d41a3`, not to `db8804d`.

Going back also needs a moment without a landing: a new landing that is under way would call the old `T heavy`, which gives its gate the landing lock. With the files of the commit before: `auto-team.sh` first, then `autoteam/` swapped back, then `team-backlog.py`. The autopilot can stay as it is: its new pattern knows both programs.
