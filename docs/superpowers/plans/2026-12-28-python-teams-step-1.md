# Teams in Python, Step 1: What Agents Call Most

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The 17 commands `todo claim release claims mine inbox tell wait queue next submit accept reject review reviewed audit audited` run from the Python package `autoteam/`, on Linux, with the same behaviour as today.

**Architecture:** `auto-team.sh` stays the command. For the 17 names it does `exec python3 autoteam "$@"` as its first act; everything else stays in bash. The package reads and writes the same files and takes the same locks, so bash and Python work on one team side by side. `tests/compare.py` plays the same steps against the old and the new checkout and compares every status, output and file.

**Tech Stack:** Python 3.10+ standard library, git, tmux; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 1 of its table)

## Global Constraints

- Python standard library only, 3.10 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats.
- Nothing changes for whoever uses it: the same commands, files and messages. The bash code is the specification. The only differences allowed are the three in `MEANT` and `OUTSIDE` in `tests/compare.py`. Another one needs a ruling, never a changed scenario.
- Only `autoteam/system/` knows which system it is on: no `/proc`, `fcntl`, `os.getuid`, tmux or signal elsewhere.
- Everything is imported when the program starts, nothing later: `T wait` runs for 5 minutes, and an update must not mix two versions in it.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`) in arguments, files, git's output and what is printed.
- A command's old bash code goes in the task that moves it. No shims, no second copy, except functions that bash commands not yet moved still call.
- A function of the package has the name of the bash function it replaces, unless said otherwise: read that one first. Line numbers below are those of `auto-team.sh` at `90472ed`. `git show 90472ed:auto-team.sh` has them after lines have moved.
- Comments say why, in plain words, in the style of the files around them.

**Tests.** Python is `/home/pure/.local/share/mise/installs/python/3.12/bin/python3`; put its directory first on `PATH`. The old checkout for the comparison: `git worktree add --detach /tmp/ao-old 90472ed`. Never use `/work/src/Auto-OMP`: a live team runs from it.

## Review Focus

1. **Output into a pipe that closes early** (`T queue | head -1` with a long queue): it ends quietly, with no traceback. Task 1.
2. **A C locale or a byte that is not UTF-8** in a message or a note: it arrives as it was sent. Task 2.
3. **`T wait` interrupted** (the agent's tool call is aborted): it ends at once and prints no traceback. Task 4.
4. **A team file written in a C locale:** bash writes `ü` as `$'\303\274'`, and the team must still be found. Task 1.
5. **Two agents claiming one item in the same moment:** exactly one gets it, also when one of them runs the old bash code. Task 2.

## Files

| File | Job |
| --- | --- |
| `autoteam/__main__.py` | starts `cli.main()` |
| `autoteam/cli.py` | the commands: name to function, number of arguments, usage text; output, errors, exit status |
| `autoteam/system/__init__.py`, `linux.py` | locks, processes, terminal sessions |
| `autoteam/roster.py` | the team file and the roster |
| `autoteam/gitrepo.py` | running git; where the caller is; main's backlog |
| `autoteam/board.py` | the files under `.git/auto-team` |
| `autoteam/texts.py` | quoting, durations, lists of names |
| `autoteam/life.py` | fresh sessions, moving to another model (the start of the spec's `life.py`) |
| `autoteam/landing.py` | `@protect` and when the page check is wanted (the start of the spec's `landing.py`) |
| `autoteam/agents.py` | what the 17 commands do. The spec's table doesn't have this file: `board.py` would mix files with commands without it |
| `team-backlog.py` | `todo` and `check` become functions; their command line modes go, because nothing calls them any more |
| `auto-team.sh` | hands the moved commands on; loses their code |
| `tests/compare.py` | exists already, tried with bash against itself; leaves in step 5 |
| `tests/test_agents.py` | the Review Focus, and what else no test covers |
| `.gitignore` | `__pycache__/` |

---

### Task 1: The foundation, and the commands that only read

Moves `todo claims mine next audit queue`.

**Files:**
- Create: `autoteam/__init__.py` (empty), `__main__.py`, `cli.py`, `system/__init__.py`, `system/linux.py`, `roster.py`, `gitrepo.py`, `board.py`, `texts.py`, `agents.py`, `tests/test_agents.py`, `.gitignore`
- Modify: `auto-team.sh` (after line 170; delete 2905-2908, 2937-2950, 3237-3241, 3263-3282, 3436-3441), `team-backlog.py` (`main`)

**Interfaces — Produces:**

```python
# system (linux.py)
def lock(path): ...                # context manager: flock(LOCK_EX) on the file, created if missing
def terminal_alive(server) -> bool # connects to $TMUX_TMPDIR or /tmp /tmux-<uid>/<server>; no process
def process(pid) -> tuple[int, str] | None   # (parent, name) from /proc/<pid>/stat; the name may hold ")"

# gitrepo.py
class Stop(Exception): ...         # cli prints "auto-team: <text>" on stderr and exits 1 (bash's die)
def git(*args, cwd=None, check=False) -> subprocess.CompletedProcess
    # text, utf-8, surrogateescape; check=True: git's own error goes to stderr and the exit status is 1
class Here:                        # where the caller stands, from ONE git call
    top: str; common: str; main: str; team_dir: str; me: str
    # top: --show-toplevel, "" inside .git; common: --git-common-dir (absolute); main: its parent;
    # team_dir: common + "/auto-team"; me: "tester" if top == main, else top's name without "<main's name>-"
def here() -> Here                 # Stop("run this inside the repo or one of its worktrees") outside
def backlog_ref(at="main") -> str  # "<at>:docs/goals/cycle-<n>/BACKLOG.md", the highest n; "" without one
def valid_item(item) -> None       # Stop with the text of bash's valid_item
def batch_age() -> int | None      # minutes: batch_age

# roster.py: as below, and
class Team:                        # whoami_team and load_team
    repo: str; me: str; kind: str; lanes: str; agents: list[Agent]; roster: Roster | None
    area_cap: int; batch_cap: int; protect: str; render: str; render_paths: str
    fresh: bool; gatekeeper: str   # the first gatekeeper's name, or ""
def team(here) -> Team             # without a recorded team: builder (tester: integrator), lanes "*", caps 0 and 60
def run_name(directory) -> str     # "omp-" + safe(its last part): run_name, safe
def agent_dir(repo, agent_id) -> str

# board.py
class Entry(NamedTuple): path: str; item: str; coder: str; branch: str; reviewed_by: str
class Board:
    def __init__(self, team_dir)
    def entries(self) -> list[Entry]          # ready/ in name order
    def entry(self, item) -> Entry | None     # the oldest one for exactly this id
    def claims(self) -> list[tuple[str, str, str]]   # (item, owner, area) in name order; "" for a missing file
    def reviewer(self, item) -> str | None    # who holds reviewing/<item>; "" if nobody is named, None without one
    def unfinished_reviews(self, who) -> list[str]   # unfinished_reviews
    def log(self, text)                       # "[<date -Is>] <text>" appended

# team-backlog.py
class Caller(NamedTuple): me: str; lanes: str; role: str; cap: int   # role: worker, integrator or solo
def todo(text, team_dir, caller, count=False) -> str     # what the mode printed, without the last newline
def check(text, team_dir, caller, item) -> tuple[str, str]   # (area, ""), or ("", why not)

# agents.py
def item_line(item) -> str; def lane(item) -> str        # "live" or "fast": item_line, item_lane
def caller(team) -> Caller                               # claimer, builders_running
```

- [ ] **Step 1: Write the failing tests** in `tests/test_agents.py`. Base them on `Claims.team()` and `run_as()` of `tests/test_claims.py` (move the two into a mixin in `tests/harness.py` rather than copying them).

```python
    def test_a_reader_that_stops_early_is_no_error(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        ready = os.path.join(e.repo, ".git/auto-team/ready")
        for n in range(3000):  # more than a pipe holds
            with open(f"{ready}/{10**18 + n}-x-{n}", "w") as f:
                f.write(f"item: x-{n}\ncoder: coder1\nbranch: team/x-{n}\ncommit: abc\n\nnote\n")
        r = e.sh("bash", "-c", '"$0" queue | head -1', f"{e.scripts}/auto-team.sh", cwd=e.repo)
        self.assertTrue(r.stdout.startswith("[fast] item: x-0 "), r.stdout)
        self.assertEqual(r.stderr, "")

    def test_a_team_recorded_in_a_c_locale_is_found(self):
        e = self.team("coder1 | builder | core | Coder\n", [item(1, "ui"), item(2, "core")])
        f = os.path.join(e.home, ".omp/auto-team/app.team")
        os.rename(os.path.join(e.home, ".omp/auto-team/app/roster"), os.path.join(e.home, "röster"))
        text = re.sub(r"(?m)^ROSTER=.*$", lambda _: f"ROSTER=$'{e.home}/r\\303\\266ster'", e.read(f))
        with open(f, "w") as out:
            out.write(text)
        self.assertIn("your lanes, in order: core", self.run_as(e, "coder1", "todo").stdout)
```

`auto-team.sh` keeps its team's settings from bash. Both tests pass before the change too: they pin what bash does. Prove each against the Python code by breaking it once (no SIGPIPE handling; `shlex` alone in `unquote`) and say so in the report.

- [ ] **Step 2: Write `system/__init__.py`, `texts.py` and `roster.py`.** This code is tested: `q` and `unquote` agree with bash on 12,000 random words, `Roster` on 1,500 random rosters but for a stray `|` after a role.

```python
# autoteam/system/__init__.py
"""What differs between the systems: the same functions, from the module for the one this runs on."""
import sys

if sys.platform == "win32":
    from .windows import *  # noqa: F401,F403
else:
    from .linux import *  # noqa: F401,F403
```

```python
# autoteam/texts.py
"""Small pieces of what agents and the operator are told."""
import re


def q(s):
    """A word as bash's printf %q writes it: commands in messages are for a shell, and team files are read by one."""
    if not s:
        return "''"
    if re.search(r"[\x00-\x1f\x7f\udc80-\udcff]", s):
        named = {"\a": "\\a", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\v": "\\v", "\f": "\\f", "\r": "\\r", "\x1b": "\\E", "\\": "\\\\", "'": "\\'"}
        return "$'" + "".join(named.get(c) or ("\\%03o" % (ord(c) & 0xFF) if c < " " or c == "\x7f" or "\udc80" <= c <= "\udcff" else c) for c in s) + "'"
    s = re.sub(r"""([ '"\\|&;()<>!{}*\[\]?^$`,])""", r"\\\1", s)
    return re.sub(r"^([~#])|(?<=[:=])~", lambda m: "\\" + m.group(), s)


def quoted(s):
    """A word as bash's ${s@Q} writes it (for text without control characters)."""
    return "'" + s.replace("'", "'\\''") + "'"


def duration(minutes):
    return f"{minutes // 60}h{minutes % 60}m" if minutes >= 60 else f"{minutes}m"
```

```python
# autoteam/roster.py (add Team, team, run_name and agent_dir)
"""A team as recorded: its team file, and the roster with its agents and settings."""
import os
import re
import shlex
from typing import NamedTuple

PATHS = ("protect", "render-paths")  # settings whose lines add up; of every other one the last line counts


class Agent(NamedTuple):
    id: str  # the integrator's is always "tester": its worktree is the main checkout
    kind: str
    lanes: str
    name: str
    role: str


def unquote(word):
    """What bash reads from a word that printf %q wrote."""
    if word.startswith("$'") and word.endswith("'"):
        named = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r", b"E": b"\x1b"}
        return os.fsdecode(re.sub(rb"\\([0-7]{3}|.)", lambda m: bytes([int(m[1], 8)]) if len(m[1]) == 3 else named.get(m[1], m[1]),
                                  os.fsencode(word[2:-1]), flags=re.S))
    return "".join(shlex.split(word))


def read_team(path):
    """The settings in a team file (REPO, ROSTER, CYCLE ...), or None if there is none."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            pairs = (l.rstrip("\n").partition("=") for l in f)
            return {k: unquote(v) for k, _, v in pairs if k}
    except FileNotFoundError:
        return None


class Roster:
    def __init__(self, path):
        self.agents, self.values = [], {}
        with open(path, encoding="utf-8", errors="surrogateescape", newline="\n") as f:
            for line in f.read().split("\n"):
                self._setting(line)
                self._agent(line.split("#")[0])

    def _setting(self, line):
        m = re.match(r"\s*@(\S+)\s+(.*\S)\s*$", line, re.A)
        if m:
            key, val = m.groups()
            self.values[key] = f"{self.values[key]} {val}" if key in PATHS and key in self.values else val

    def _agent(self, line):
        if not line.strip() or line.lstrip().startswith("@"):
            return
        name, kind, lanes, role = ([p.strip() for p in line.split("|", 3)] + [""] * 3)[:4]
        if kind == "integrator":
            self.agents.insert(0, Agent("tester", kind, "*", name, role))
        else:
            self.agents.append(Agent(name, kind, lanes or "*", name, role))

    def value(self, key, default=""):
        return self.values.get(key, default)

    def number(self, key, default, least=0):
        """The number a setting starts with, or the default."""
        m = re.match(r"\d+", self.values.get(key, ""), re.A)
        return int(m[0]) if m and int(m[0]) >= least else default
```

A roster that is missing although the team file names one, or a team file without `ROSTER`, gets one written as in `load_team` and `gen_roster`.

- [ ] **Step 3: Write `cli.py` and `__main__.py`.**

```python
# autoteam/__main__.py
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from autoteam.cli import main  # noqa: E402

main()
```

```python
# autoteam/cli.py
"""The team commands: what is called what, what it takes, and how it ends."""
import os
import signal
import sys

from . import agents
from .gitrepo import Stop

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELF = os.path.join(HERE, "auto-team.sh")
COMMANDS = {  # name: (function, how many arguments it needs, its usage)
    "todo": (agents.todo, 0, ""),
    "claims": (agents.claims, 0, ""),
    "mine": (agents.mine, 0, ""),
    "next": (agents.next_entry, 0, ""),
    "queue": (agents.queue, 0, ""),
    "audit": (agents.audit, 0, ""),
}


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="surrogateescape")
    # As in a shell: a reader that stops early (| head), or Ctrl-C, ends the program without a word.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    name, args = sys.argv[1], [os.fsencode(a).decode("utf-8", "surrogateescape") for a in sys.argv[2:]]
    run, needs, usage = COMMANDS[name]
    try:
        if len(args) < needs:
            raise Stop(f"usage: {SELF} {usage}")
        status = run(*args[:needs]) or 0
        sys.stdout.flush()
    except Stop as e:
        sys.stdout.flush()
        print(f"auto-team: {e}", file=sys.stderr)
        status = 1
    except OSError as e:  # a full disk, a directory that may not be written to
        print(f"auto-team: {e}", file=sys.stderr)
        status = 1
    sys.stderr.flush()
    os._exit(status)  # everything is written: nothing is left for Python to say
```

Order of output matters where a command writes to both streams: flush stdout before anything goes to stderr, and before starting a git whose error is shown.

- [ ] **Step 4: Write the other modules and the six commands,** from the bash lines named above. Traps:
  - `queue` prints the first four lines of an entry joined by spaces, with a space after the last; `[being reviewed]` only without a reviewer (3263-3277).
  - The number of rounds of `git` matters: agents call these hundreds of times. `queue` and `wait` read main's backlog once, not once per entry as `item_lane` does.
  - `backlog_ref` sorts cycles by number (`cycle-10` after `cycle-9`) and takes the newest only if it has a `BACKLOG.md`.
  - `rev-list`, `log` and `diff` in `audit` fail quietly (3436-3441), and `log` is cut at 60 lines.
  - In `.git` there is no work tree: `Here.top` and `me` are `""`, and `claims` still works. `todo` then answers as if the caller were an agent called `""`.

- [ ] **Step 5: Hand the commands on,** right after `HERE=` in `auto-team.sh`, before anything else is read:

```bash
# The commands that have moved to Python (autoteam/). The program takes this shell's place, so that the
# caller's processes look the same as before: session_pid walks up from here.
case "${1:-}" in
  todo|claims|mine|next|queue|audit) exec python3 "$HERE/autoteam" "$@" ;;
esac
```

Delete those commands' cases and what only they called. `help` prints the comment at the top of `auto-team.sh`, so that comment stays where it is.

- [ ] **Step 6: Run**

`python3 -B -m unittest tests.test_agents tests.test_claims tests.test_lint` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-old` — Expected: `0 differ`; the only `meant` step is `cd / && T todo`, and those starting with `cd / && ` if their command has moved.

- [ ] **Step 7: Commit** `feat(team): the commands that only read run from Python`

---

### Task 2: Claims and messages

Moves `claim release inbox tell audited`.

**Files:**
- Create: `autoteam/life.py`
- Modify: `autoteam/board.py`, `agents.py`, `cli.py`, `system/linux.py`, `auto-team.sh` (delete 2909-2936, 3232-3236, 3369-3384, 3442-3445; `claimer`, `builders_running`, `backlog` and `reroute` with them)
- Test: `tests/test_agents.py`

**Interfaces — Consumes:** Task 1. **Produces:**

```python
# system
def end_later(pid, seconds) -> None    # TERM to pid after that time, from a process in a session of its own with no
                                       # open streams: it must outlive this program and the agent's shell
# board.Board
def claim(self, item, owner, area) -> bool   # os.mkdir decides who gets it
def release(self, item) -> None
def deliver(self, sender, to, text) -> None  # under lock(team_dir + "/.lock"); "## from <sender> (<date -Is>)\n<text>\n\n"
def take_inbox(self, who) -> str             # read and removed under the same lock

# life.py
def session_pid() -> int | None              # the topmost process called omp above this one
def fresh_session(delay) -> bool             # with bash's two refusals
def session_ending() -> bool
def maybe_fresh(team) -> None
def reroute(team) -> bool                    # team-route.py's load and resolve are called directly
```

- [ ] **Step 1: Write the failing tests.**

```python
    def test_one_item_goes_to_one_agent_whichever_program_asks(self):
        e = self.team("".join(f"c{n} | builder | * | Coder\n" for n in range(6)), [item(1, "core")])
        old = os.environ.get("OLD_TEAM")  # an older checkout's auto-team.sh, for the time both are in use
        for _ in range(8):
            ps = [subprocess.Popen([old if old and n % 2 else f"{e.scripts}/auto-team.sh", "claim", "c1-001"], cwd=f"{e.repo}-c{n}",
                                   env=e.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in range(6)]
            won = [n for n, p in enumerate(ps) if "claimed c1-001\n" in p.communicate()[0]]
            self.assertEqual(len(won), 1)
            self.assertEqual(self.owner(e, "c1-001"), f"c{won[0]}")
            self.run_as(e, "c0", "release", "c1-001")

    def test_a_message_arrives_as_it_was_sent(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        said = b"50% \\n 'it' \xc3\xbc \xff\n  end"
        for locale in ("C", "C.UTF-8"):
            subprocess.run([f"{e.scripts}/auto-team.sh", "tell", "coder1", said], cwd=e.repo, env={**e.env, "LC_ALL": locale}, check=True, capture_output=True)
            got = subprocess.run([f"{e.scripts}/auto-team.sh", "inbox"], cwd=f"{e.repo}-coder1", env={**e.env, "LC_ALL": locale}, capture_output=True).stdout
            self.assertEqual(got.split(b"\n", 1)[1], said + b"\n\n")

    def test_a_claim_without_a_recorded_team_shows_the_item(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        os.remove(os.path.join(e.home, ".omp/auto-team/app.team"))
        r = self.run_as(e, "coder1", "claim", "c1-001")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("Item 1 — works", r.stdout)
```

- [ ] **Step 2: Run them.** Only the last fails: `FRESH: unbound variable`. The other two pin what bash does.
- [ ] **Step 3: Write the code.** Traps:
  - `claim` checks the backlog, takes the claim, then checks again and gives it back if the item has gone (the operator's `wontfix`). Keep both checks and their order (2911-2935).
  - `claims/<item>/line` is written before `reroute`: the next session's model depends on it.
  - `reroute` stops the claim's output after its own two lines, with status 0. It needs `.route` and an `.env` with `ROUTER=...__route`; `.rerouted` is written only after `fresh_session` has worked.
  - `inbox` asks `reroute` before it reads: the messages must still be there for the next session.
  - `tell` takes an agent's id or name; with two matches the last wins. Nothing is logged of the text.
  - `audited` prints first and then calls `maybe_fresh`.
  - `fresh_session` and `session_pid` stay in bash as well, for `fresh` and `land`.
- [ ] **Step 4: Add the five to the `case` and to `COMMANDS`** (`claim`: 1, `claim <item>`; `release`: 1, `release <item>`; `tell`: 2, `tell <agent> "<message>"`), and delete the bash.
- [ ] **Step 5: Run**

`OLD_TEAM=/tmp/ao-old/auto-team.sh python3 -B -m unittest tests.test_agents tests.test_claims` — Expected: OK.
`python3 -B -m unittest tests.test_team` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-old` — Expected: `0 differ`.

- [ ] **Step 6: Commit** `feat(team): claims and messages run from Python`

---

### Task 3: Handing in and reviewing

Moves `submit accept reject review reviewed`.

**Files:**
- Create: `autoteam/landing.py`
- Modify: `autoteam/board.py`, `texts.py`, `agents.py`, `cli.py`, `auto-team.sh` (delete 3242-3262, 3283-3368 and `session_ending`; the `@protect` functions stay for `land` and `land-batch`)
- Test: `tests/test_agents.py`

**Interfaces — Consumes:** Tasks 1 and 2. **Produces:**

```python
# texts.py
def some_of(names, all_command="") -> str    # up to five of them, then how many more
# landing.py
class Protected(NamedTuple): files: str; short: str; undo: str     # PFILES, PSHORT, PUNDO
def protected_in(team, base, head, *options) -> list[str]
def protected_found(team, base, head, otherwise) -> Protected | None   # ends as protect_unread does
def line_refused(team_dir, setting, paths) -> None
def push_error(text) -> str
def render_wanted(team, base, head) -> bool  
def render_needed(team, branch) -> bool
def render_waits(team, team_dir) -> bool    # RENDER_AGAIN is 10
```

- [ ] **Step 1: Write the failing test.** Existing tests and the comparison (`hand-in behind-main rejections protect protect-refused`) cover the rest.

```python
    def test_an_id_is_the_whole_id(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        self.granted(e, "coder1", "c1-001")
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m x", cwd=f"{e.repo}-coder1")
        self.run_as(e, "coder1", "submit", "c1-001", "done")
        r = self.run_as(e, "lead", "accept", "001")
        self.assertEqual((r.returncode, r.stderr), (1, "auto-team: 001 is not in the review queue\n"))
        self.assertEqual(self.owner(e, "c1-001"), "coder1")
```

- [ ] **Step 2: Run it.** Expected: FAIL, bash accepts `c1-001`.
- [ ] **Step 3: Write the code.** Traps:
  - Every refusal of `submit` and `reviewed` comes before the entry is touched, in the order bash has them.
  - The new entry of `submit` is written to a name of its own and then renamed into `ready/`: `next`, `queue` and the view read there at any moment. bash wrote it in place; this is safer and looks the same.
  - Paths of `@protect` are git pathspecs from the top of the repository: run those gits with `cwd=here.top`. The value is split at white space only: quotes and `#` are part of a path, as in bash.
  - `git diff ... "$1...$2"` has three dots in `protected_in`.
  - Commands in messages are quoted with `texts.q`, the reason in `reviewed`'s refusal with `texts.quoted`.
  - `review` drops locks older than 120 minutes, takes up the caller's own unfinished review first, and refuses the integrator and a session that is ending (3306-3344).
  - `reviewed` changes `branch:` and `commit:` in the first four lines only: a note may hold such lines.
  - `reject` counts towards escalation unless the reason starts with `conflicts with main`. An empty reason is allowed.
  - Texts name `$SELF`: that is the path of `auto-team.sh`, not of the package.
- [ ] **Step 4: Add the five to the `case` and to `COMMANDS`** (`submit`: 2, `submit <item> "<note>"`; `reviewed`: 2, `reviewed <item> "<notes>"`; `accept`: 1, `accept <item> ["<reason>"]`; `reject`: see below), and delete the bash. `reject` with an item alone first says that the item is not queued, if so, and only then its usage, `reject <item> "<reason>"` (3286-3293).
- [ ] **Step 5: Run**

`python3 -B -m unittest tests.test_agents tests.test_claims tests.test_steer tests.test_render_gate` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-old` — Expected: `0 differ`; `T accept 001` is `meant`.

- [ ] **Step 6: Commit** `feat(team): handing in and reviewing run from Python`

---

### Task 4: Waiting, and what is left over

Moves `wait`. Ends step 1.

**Files:**
- Modify: `autoteam/agents.py`, `cli.py`, `auto-team.sh` (delete 3385-3419, `reviewable`, `unfinished_reviews`, and any other function without a caller), `README.md` or `docs/` where they list the scripts
- Test: `tests/test_agents.py`

**Interfaces — Consumes:** everything above.

- [ ] **Step 1: Write the failing test.**

```python
    def test_a_wait_that_is_interrupted_says_nothing(self):
        e = self.team("coder1 | builder | * | Coder\n", ["c1-001 (core, S, P0) [tester]: One — works"])
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "wait"], cwd=f"{e.repo}-coder1", env=e.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.kill)
        with self.assertRaises(subprocess.TimeoutExpired):  # nothing to do for a builder: it waits
            p.wait(2)
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.communicate(timeout=5), (b"", b""))
```

- [ ] **Step 2: Run it.** Expected: it fails, because bash finishes its `sleep 15` first.
- [ ] **Step 3: Write the code** (3385-3419). Traps:
  - The roster is read once, the board and main's backlog in every round. A round every 15 seconds, the first at once; `AUTO_TEAM_WAIT=0` makes exactly one.
  - The order of the checks decides what the agent is told: messages, queue, review, audit, backlog.
  - One round costs at most: one `git rev-parse main`, and `ls-tree` and `show` only when main has moved since the last round.
  - stdout is flushed before the program ends, and nothing is printed while it waits.
- [ ] **Step 4: Add `wait` to the `case`,** delete the bash, and look for functions without a caller: `grep -oE '^[a-z_]+\(\)' auto-team.sh`, then count each name's uses.
- [ ] **Step 5: Prove the whole step.**

`python3 -B -m unittest discover -s tests -t .` — Expected: OK, but for tests that fail at `90472ed` as well. Run them there and name them.
`python3 -B tests/compare.py /tmp/ao-old` — Expected: `0 differ`.
`python3 -B tests/bench.py team --trials 3`, here and with `--scripts /tmp/ao-old` — Expected: wall time no worse than before by more than a tenth.
Time 20 runs each of `T todo`, `T claims` and `T queue` in both. Expected: `todo` faster than before (69 ms); none above 60 ms.

- [ ] **Step 6: Commit** `feat(team): waiting runs from Python`

---

## Putting it on the live copy

With the operator's word, while the team neither lands nor plans:

1. Before anything: `PATH=~/.local/bin:/usr/local/bin:/usr/bin:/bin python3 --version`, which is the agents' own `PATH`, says 3.10 or later. Seen on dev-box on 28 December: 3.12.3.
2. Take the files from `git archive` of the merged commit, not from a working tree, and unpack them beside their places. `team-route.py` in the live copy must be the one of that commit, because the package calls its functions.
3. Rename them into place, never write in place: `autoteam/` as one directory, then `team-backlog.py` and `.gitignore`, `auto-team.sh` last. From step 2 of the spec's table on, `autoteam/` exists already and is swapped as a whole. Between the renames of `team-backlog.py` and `auto-team.sh`, a `todo` or `claim` of the old program fails once and leaves no claim behind; the agent repeats it. An old `T wait` that is running does not fail: until it ends, 5 minutes at most, it says nothing about claimable items or the backlog's end.
4. `T todo`, `T claims`, `T mine` and `T queue` in the live repo with the old and the new script: the answers are the same. These four change nothing. The old script runs from a complete old checkout in another directory: an old `auto-team.sh` beside the new files would use the new `team-backlog.py`.
5. Look again after some minutes: agents running, items landing, no `failed` or `blocked`.

Going back, with the files of the commit before and by renames too: `team-backlog.py` first, then `auto-team.sh`, and `autoteam/` is removed last.
