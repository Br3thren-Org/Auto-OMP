# Teams in Python, Step 3: Starting and Stopping

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The commands that start, stop and check a team, `start stop resume cancel retry fresh route advisors budget doctor`, and everything its agents are told, run from the Python package `autoteam/`, on Linux, with the same behaviour as today.

**Architecture:** As in steps 1 and 2: `auto-team.sh` hands the names on, and bash and Python work on one team side by side with the same files. The agents' instructions go to `goals.py`, starting and stopping to `life.py`, the checks before a start to `doctor.py`, the agent budget to `budget.py`. `tests/compare.py` has 22 new scenarios for this step and now also compares what a start writes: goals, advisor files, run settings, units, hooks and every call of `systemctl`.

**Tech Stack:** Python 3.10+ standard library, git, coreutils' `timeout` and `nice`, procps, tmux, systemd; `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md` (step 3 of its table)

## Global Constraints

- Python standard library only, 3.10 or later.
- The files stay as they are: `.git/auto-team`, `~/.omp/auto-team`, `~/.omp/auto-omp`, their names and formats.
- Nothing changes for whoever uses it: the same commands, files and messages. The bash code is the specification. The only differences allowed are those in `MEANT` and `OUTSIDE` in `tests/compare.py` and in the table below. Another one needs a ruling, never a changed scenario.
- **What agents are told stays the same to the byte.** The wording holds what was learnt from real runs, and an agent is not a test that would notice.
- Only `autoteam/system/` knows which system it is on: no `/proc`, `fcntl`, `os.getuid`, tmux, `signal`, `nice`, `timeout`, `pkill` or systemd elsewhere. (`cli.py` keeps its two `signal.signal` lines.)
- Everything is imported when the program starts, nothing later.
- Text is UTF-8 whatever the locale, and bytes that are not UTF-8 pass through (`surrogateescape`).
- A command's old bash code goes in the task that moves it. No shims, no second copy, except functions that bash commands not yet moved still call.
- A function of the package has the name of the bash function it replaces, unless said otherwise: read that one first. Line numbers below are those of `auto-team.sh` at `da4526f`. `git show da4526f:auto-team.sh` has them after lines have moved.
- Comments say why, in plain words, in the style of the files around them. The long comments of `start`, `resume` and the doctor's functions hold what was learnt from real failures: they move with the code.

**Tests run on dev-box only, over ssh, never inside an omp session** (`docs/development.md` says why), with `/home/pure/.local/share/mise/installs/python/3.12/bin` first on `PATH`. The old checkout for the comparison: `git worktree add --detach /tmp/ao-step2 da4526f`. Never use `/work/src/Auto-OMP`: a live team may run from it. The whole suite is `python3 -B -m unittest discover tests` (20 minutes); the whole comparison takes 8.

## Differences that are meant

| What | bash | Python |
| --- | --- | --- |
| `stop`, `resume`, `route`, `cancel`, `retry` with a directory that is no repository | two errors, the second one meaningless | the first one |
| `start <repo> @<file>` with a file that cannot be read | `cp`'s own error, then ours | ours |
| `fresh` outside a repository | git's error, then `not running under auto-omp`, status 0 | the line every command has for this, status 1 |
| `start` told to end halfway (TERM, HUP, Ctrl-C sent to it alone) | ends after the current agent; `start-failed` holds the autopilot, but doesn't say why. Ctrl-C sent to it alone is ignored | ends the same way with 128 and the signal's number, and `start-failed` says why |
| `doctor --gate` told to end while the fast gate runs (TERM sent to it alone) | ends at once and leaves the gate running, for up to its time limit, with nobody watching | ends the gate, takes its worktree away, and ends with 128 and the signal's number |
| A budget that is no number (`AUTO_AGENT_BUDGET=many`) | `unbound variable` | says what it takes |
| An empty budget file, or a number with spaces around it | counts as 0; accepted | says what it takes |
| `start` on a running team (task 6) | restarts the integrator only | stops all of the team's agents first; refused while something lands, while another `start` is under way, or if a run it would replace belongs to another directory |
| `start` whose integrator is refused (omp not on `PATH`, `AUTO_OMP_MODEL=x`) | `Team of N running`, status 0 | ends with the reason and status 1; the autopilot waits |
| `start` with another agent refused | not a word | says which and why, and how many run |

The first three are in `MEANT` or `OUTSIDE`, and so is one step of `start` on a running team; the others have a test.

**Left for step 6, on purpose:** the spec wants the agents' texts to name the team's own gate instead of `make test`. That changes what every agent is told, so it doesn't belong in a step whose proof is that no byte changes.

## The operator's decision

**`start` on a running team restarts only the integrator.** The other agents keep running on the goal and settings they had. An agent that the new roster no longer names runs on, and `stop` doesn't find it any more. `start` reports `Team of 3 running` all the same. Seen on dev-box with `da4526f`: two of three agents still had the first goal, and the one taken out of the roster was still up after `stop`.

The operator decided on 29 December: `start` stops the running agents first. Tasks 1 to 5 keep the old behaviour, because their proof is that nothing changes. Task 6 changes it, as a commit of its own. The autopilot already stops the team before each of its own starts, so nothing changes for it.

## Review Focus

1. **A `start` that ends halfway:** the autopilot must not take the last cycle's finished goal for this team's and plan over it, and the same `start` again gets everybody up. Task 5.
2. **A version manager's `python3`,** which changes `PATH`: the agents get the `omp` that the caller's shell finds, and the gate the caller's `PATH`. Task 5.
3. **The architect and the autopilot are still bash** and call the new `start` and `doctor`, and a team started by one program is stopped, resumed and rerouted by the other. Tasks 4 and 5.
4. **`doctor --gate` interrupted while the gate runs:** no worktree, no temporary file and no process stays. Task 3.
5. **A repository called `my app's #ü`:** units, hooks and the command that asks for an agent's model are read by a shell. In the scenarios. Tasks 1, 4 and 5.

## Files

| File | Job |
| --- | --- |
| `autoteam/goals.py` | new: an agent's goal and its advisors' instructions. Not in `texts.py`, as the spec has it: the goals need the roster, which needs `texts.py` |
| `autoteam/budget.py` | new: the agent budget. Not in the spec's table: it belongs to neither `start` nor `doctor`, and both the runners' scripts and this share its file |
| `autoteam/doctor.py` | new: the checks before a start |
| `autoteam/life.py` | also: `start stop resume cancel retry route advisors` |
| `autoteam/roster.py` | also: checking and choosing a roster, tool habits, advisors' models, writing the team file, the team of a repository |
| `autoteam/gitrepo.py` | also: the batch guard's hooks |
| `autoteam/gates.py` | `leaving_nothing` without a log, for the doctor |
| `autoteam/system/linux.py` | also: units, ending a terminal, the agents' `PATH`, time limits in seconds |
| `auto-team.sh` | hands the names on; loses their code, about 1,100 of its 2,494 lines |
| `tests/compare.py` | has the scenarios already, tried with `da4526f` against itself: 453 steps, 0 differ |
| `tests/test_life.py` | new: the Review Focus, and what else no test covers |

`agent-budget.sh` stays: `auto-omp.sh`, `auto-claude.sh` and the commands still in bash source it. So do these functions, which `architect`, the autopilot, `status`, `list` and `view` call: `roster_agents roster_settings roster_check gen_roster load_roster load_team save_team habit_settings habits_or_without install_pilot_unit restart_pilot install_batch_guard lanes_text team_table lanes_of_team backlog_ref goal_size backlog_lint batch_age human_min cycle_no find_agent`. They go with their last caller, in steps 4 and 5. The small functions `safe run_name agent_dir team_file repo_root pilot_unit` also exist twice, in the package and in `auto-team.sh`, until step 5.

Left for step 4, with the autopilot and `architect`: `architect` takes `start`'s lock; the autopilot's handover also stops agents that no roster names; a `stop` during a `start` ends that start, which today goes on launching; and `start-failed` is no longer left beside a running team, when the autopilot's own start is refused in the last moment of the operator's; and the autopilot also looks for a start by hand between checking a repaired backlog and starting the team.

The code below was tried before it was written down: with the doctor still in bash, 66 steps of the comparison, 0 differ, and 182 existing tests pass.

---

### Task 1: The budget, and one agent at a time

**Files:**
- Create: `autoteam/budget.py`, `tests/test_life.py`
- Modify: `autoteam/life.py`, `roster.py`, `steering.py`, `cli.py`, `auto-team.sh` (the `case` at 172; delete 2263-2265, 2386-2409, 2421-2440, 2475-2489, and `run_state session_pid fresh_session routed team_log`; `find_agent` stays for the view)

**Interfaces — Produces:**

```python
# budget.py
def live_runs() -> list                     # (agents, "omp:<name>" or "claude:<name>") of every live run
def fits(want, but="") -> bool              # says why not, on stderr
def budget(new=None)
# roster.py
def repo_root(repo) -> str                  # Stop("not a git repository: <repo>")
def team_of(repo) -> Team                   # the operator's commands: goes to the team's repository first
# life.py
def runner(verb, directory, *args, **options)   # auto-omp.sh, not cut short by a signal
def find_agent(team, who) -> Agent
def routed(team, who) -> tuple              # (model, tier, why, fallback), as team-route.py's resolve
```

- [ ] **Step 1: Write the tests** in `tests/test_life.py`. This one passes with bash: it pins what it does.

```python
"""What starting and stopping a team does that no other test covers."""
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import LEAD, ROOT, Env, TeamCase, item  # noqa: E402

TEAM = "coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n"


class Life(TeamCase, unittest.TestCase):
    def up(self, e):
        """The agents whose terminal session is there."""
        return [n for n in ("", "-coder1", "-coder2") if not e.tmux(f"auto-omp-app{n}", "has-session", check=False).returncode]

    def test_a_cancelled_gatekeeper_leaves_no_lock(self):
        e = self.team(TEAM + "keeper | gatekeeper | * | Lands\n", [item(1, "core")], running=True)
        e.team("cancel", e.repo, "keeper")
        self.assertEqual(e.sh("flock", "-n", f"{e.repo}/.git/auto-team/.land.lock", "echo", "free").stdout, "free\n")
        e.team("stop", e.repo)
```

- [ ] **Step 2: Run it** with bash. Expected: OK.
- [ ] **Step 3: `team_of`.** `steer` begins with the same lines: it uses this from now on.

```python
def repo_root(repo):
    r = git("-C", repo, "rev-parse", "--show-toplevel")
    if r.returncode:
        raise Stop(f"not a git repository: {repo}")
    return r.stdout.rstrip("\n")


def team_of(repo):
    """The team recorded for a repository, for a command of the operator's, who may stand anywhere: the program goes to
    the team's repository. Another repository of the same name has this team file too, and the team is where it says."""
    top = repo_root(repo)
    recorded = read_team(team_file(top))
    if recorded:
        os.chdir(recorded["REPO"])
    return load_team(top)
```

- [ ] **Step 4: Write `budget.py`.**

```python
"""The agent budget: how many agents may use the model provider at once, all runs on this machine together. The solo
runners share it (agent-budget.sh)."""
import glob
import os
import re
import sys

from .board import read, write
from .gitrepo import Stop
from .roster import RUNS_DIR
from .system import terminal_alive
from .texts import SELF

FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "auto-omp/budget")
CLAUDE_DIR = os.environ.get("AUTO_CLAUDE_STATE_DIR") or os.path.join(
    os.environ.get("AUTO_CLAUDE_PROFILE") or os.path.expanduser("~/.claude-auto"), "auto-claude")


def limit():
    """The budget and where it is set."""
    for value, source in ((os.environ.get("AUTO_AGENT_BUDGET"), "from AUTO_AGENT_BUDGET"), (read(FILE).strip(), f"from {FILE}")):
        if value:
            if not re.fullmatch("[0-9]+", value):
                raise Stop(f"the agent budget is '{value}' ({source}), but it takes a whole number of agents")
            return int(value), source
    return 4, "default"


def live_runs():
    """Every live run as (how many agents it can use at once, "omp:<name>" or "claude:<name>"). A run is live while its
    terminal session is up and it isn't marked done or failed."""
    runs = []
    for runner, directory, server, ended in (("omp", RUNS_DIR, "auto-", ("done", "failed")), ("claude", CLAUDE_DIR, "auto-claude-", ("done",))):
        for f in sorted(glob.glob(f"{glob.escape(directory)}/*.env")):
            run = f.removesuffix(".env")
            name = os.path.basename(run)
            if not any(os.path.exists(f"{run}.{end}") for end in ended) and terminal_alive(server + name):
                m = re.search(r"^AGENTS=([0-9]+)", read(f), re.M)
                runs.append((int(m[1]) if m else 4, f"{runner}:{name}"))
    return runs


def fits(want, but=""):
    """Whether so many more agents fit, not counting one run (the one being restarted). If not, it says why."""
    runs, (most, _) = live_runs(), limit()
    used = sum(n for n, run in runs if run != but)
    if used + want <= most:
        return True
    print(f"agent budget: {used} of {most} agents already in use, and this run needs {want}. Live runs:", file=sys.stderr)
    for n, run in runs:
        print(f"  {n} {run}", file=sys.stderr)
    return False


def budget(new=None):
    if new is None:
        most, source = limit()
        print(f"agent budget: {most} ({source})\nin use: {sum(n for n, _ in live_runs())}")
        return
    if not re.fullmatch("[1-9][0-9]*", new):
        raise Stop(f"usage: {SELF} budget [N]")
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    write(FILE, new + "\n")
    print(f"agent budget set to {new} ({FILE})")
```

- [ ] **Step 5: Write the commands** in `life.py`.

```python
OMP = os.path.join(os.path.dirname(SELF), "auto-omp.sh")


def runner(verb, directory, *args, **options):
    """Have auto-omp.sh do something with one agent's run. What tells this program to end waits until it has: a run that
    is half started or half stopped is nobody's."""
    with held_back():
        return subprocess.run([OMP, verb, directory, *args], **options)


def find_agent(team, who):
    for a in team.agents:
        if who in (a.id, a.name):
            return a
    raise Stop(f"no agent '{who}' in this team (agents: {' '.join(a.name for a in team.agents)})")


def cancel(repo, who):
    team = team_of(repo)
    a = find_agent(team, who)
    d = agent_dir(team.repo, a.id)
    run = f"{RUNS_DIR}/{run_name(d)}"
    if not terminal_alive("auto-" + run_name(d)):
        raise Stop(f"{a.name} isn't running")
    if os.path.exists(f"{run}.done") or os.path.exists(f"{run}.failed"):
        raise Stop(f"{a.name} has already ended")
    with contextlib.ExitStack() as held:
        if a.kind in ("gatekeeper", "integrator"):
            # Hold the landing lock while stopping it, so it is never cut off between moving main and its records.
            lock = try_lock(f"{team.dir}/.land.lock")
            if not lock:
                raise Stop("a landing is in progress; try again when it's finished")
            held.enter_context(lock)
        if runner("stop", d, stdout=subprocess.DEVNULL).returncode:
            raise Stop(f"could not stop {a.name}")
    Board(team.dir).log(f"operator cancelled {a.name}")
    print(f"stopped {a.name}; its claims, branch and worktree are kept ('{SELF} retry {team.repo} {a.name}' starts it again)")


def retry(repo, who):
    team = team_of(repo)
    a = find_agent(team, who)
    d = agent_dir(team.repo, a.id)
    run = f"{RUNS_DIR}/{run_name(d)}"
    if terminal_alive("auto-" + run_name(d)) and not (os.path.exists(f"{run}.failed") or os.path.exists(f"{run}.blocked")):
        raise Stop(f"{a.name} is running; cancel it first")
    if os.path.exists(f"{run}.done"):
        raise Stop(f"{a.name} has finished its goal")
    if not os.path.exists(f"{run}.dir"):
        raise Stop(f"{a.name} was never started: {SELF} start")
    if runner("resume", d, stdout=subprocess.DEVNULL).returncode:
        raise Stop(f"could not start {a.name}")
    Board(team.dir).log(f"operator retried {a.name}")
    print(f"started {a.name} again")


def routed(team, who):
    """The model of an agent's next session, as team-route.py's resolve gives it."""
    return route.resolve(route.load(team.roster.path)[0], f"{TEAM_HOME}/{os.path.basename(team.repo)}/overrides", team.dir, who)


def next_route(repo, who):
    print("\t".join(routed(team_of(repo), who)))


def show_route(repo, who=None, to=None):
    if who and not to:
        raise Stop(f"usage: {SELF} route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]")
    team = team_of(repo)
    if who:
        a, f = find_agent(team, who), f"{TEAM_HOME}/{os.path.basename(team.repo)}/overrides"
        if to in route.TIERS:
            if not re.search(rf"^\s*@model\s+{to}\s", read(team.roster.path), re.M | re.A):
                raise Stop(f"the roster has no '@model {to} <provider/model>' line")
        elif to != "auto" and not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+-]+", to):
            raise Stop(f"'{to}' is neither a tier nor a <provider/model>")
        kept = [l for l in read(f).splitlines(keepends=True) if not l.startswith(a.id + "\t")]
        write(f"{f}.tmp", "".join(kept) + (f"{a.id}\t{to}\n" if to != "auto" else ""))
        os.replace(f"{f}.tmp", f)
        print(f"{a.name}: {to}, from its next session")
    row = "{:<12} {:<10} {:<9} {:<40} {}".format
    print(row("agent", "kind", "tier", "next session's model", "why"))
    for a in team.agents:
        model, tier, why, fallback = routed(team, a.id)
        print(row(a.name, a.kind, tier, model or "(omp default)", why + (f" (fallback: {fallback})" if fallback else "")))


def fresh(delay="5"):
    fresh_session(delay)
```

- [ ] **Step 6: Hand them on.** `route __route budget fresh` go into the first branch of the `case`, `cancel retry` into the second one, which hands on the caller's environment: `auto-omp.sh` finds `omp` on it. `COMMANDS` gets

```python
    "cancel": (life.cancel, 2, "cancel <repo> <agent>"),
    "retry": (life.retry, 2, "retry <repo> <agent>"),
    "route": (life.show_route, 1, "route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]", 2),
    "__route": (life.next_route, 2, "__route <repo> <agent>"),  # auto-omp.sh asks for an agent's next session
    "budget": (budget, 0, "budget [N]", 1),
    "fresh": (life.fresh, 0, "fresh", 1),
```

- [ ] **Step 7: Run**

`python3 -B -m unittest tests.test_life tests.test_team tests.test_steer tests.test_agents` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step2 --only cancel-and-retry --only routes --only budget --only fresh --only add --only wontfix` — Expected: `0 differ`; new among `meant`: `cd / && T fresh`.

- [ ] **Step 8: Commit** `feat(team): budget, routes, cancel and retry run from Python`

---

### Task 2: What agents are told

**Files:**
- Create: `autoteam/goals.py`
- Modify: `autoteam/roster.py`, `life.py`, `cli.py`, `auto-team.sh` (delete 2467-2474; the text functions stay until task 5, because bash's `start` calls them)
- Test: `tests/test_life.py`

**Interfaces — Produces:**

```python
# goals.py
def goal(team, agent, project) -> str           # the whole file: integrator_goal or worker_goal, and write_goal (673-956)
def watchdog(team, kind, goal_file) -> str      # .omp/WATCHDOG.yml: write_advisors and advisor_focus (962-1064)
# roster.py
class Roster: advisors: dict; def advisor(self, kind) -> str     # roster_advisor (962)
# life.py
def write_advisors(team, home); def advisors(repo)
```

- [ ] **Step 1: Make `goals.py` from the bash, by a script and not by hand.** The controller has it ready (`goals.py`, the script that makes it and the comparison of step 2). How it is made: each here-document of 598-951 and 968-1017 becomes an f-string, `\`` becomes `` ` ``, braces are doubled, and a variable becomes the team's field (`$BATCH_CAP` is `team.batch_cap`, `${NAMES[0]}` is `team.agents[0].name`). `$(...)` drops the line ends at the end of what it runs, so every text ends without one. Read the result against the bash once, function by function: the structure (which text is for whom) is written by hand.
- [ ] **Step 2: Compare both for made-up rosters.** Bash's functions and `goals.py` get the same 200 rosters: every kind of agent, lanes in each form, roles with quotes, backslashes and braces, every `@` line, odd repository names, a project goal with and without a last line end. Expected: `200 rosters, 912 agents, 0 files differ`, for the goals and for the advisor files. Tried: that is what it says. It is a tool for this task and is not committed; the scenarios `goals-*` stay as the test.
- [ ] **Step 3: `Roster`** remembers the `@advisor` lines, of which the last one for a kind counts:

```python
            if key == "advisor" and (a := re.match(r"(\S+)\s+([^\s#]+)", val, re.A)):
                self.advisors[a[1]] = a[2]

    def advisor(self, kind):
        """The model of the advisor for that kind of agent, else of the one for every kind, else ""."""
        return self.advisors.get(kind) or self.advisors.get("*", "")
```

- [ ] **Step 4: Write the files and the command.**

```python
def write_advisors(team, home):
    """Each agent gets .omp/WATCHDOG.yml, kept out of git via info/exclude."""
    for a in team.agents:
        d = agent_dir(team.repo, a.id)
        f = f"{d}/.omp/WATCHDOG.yml"
        if not git("-C", d, "ls-files", "--error-unmatch", ".omp/WATCHDOG.yml").returncode:
            print(f"auto-team: {f} is tracked by git; leaving it alone", file=sys.stderr)
            continue
        exclude = f"{os.path.dirname(team.dir)}/info/exclude"
        os.makedirs(os.path.dirname(exclude), exist_ok=True)
        os.makedirs(f"{d}/.omp", exist_ok=True)
        if "/.omp/" not in read(exclude).split("\n"):
            write(exclude, "/.omp/\n", "a")
        write(f"{f}.tmp", watchdog(team, a.kind, f"{home}/{a.id}.md"))
        os.replace(f"{f}.tmp", f)


def advisors(repo):
    team = team_of(repo)
    write_advisors(team, f"{TEAM_HOME}/{os.path.basename(team.repo)}")
    default = "the omp 'advisor' role"
    print(f"Advisor configs written for {len(team.agents)} agents (builder advisor model: {team.roster.advisor('builder') or default}).\n"
          f"Running agents pick them up when they restart ('{SELF} stop {team.repo}' then '{SELF} resume {team.repo}').")
```

- [ ] **Step 5: Hand `advisors` on** (first branch, needs 1), delete its bash, and run

`python3 -B tests/compare.py /tmp/ao-step2 --only advisors` — Expected: `0 differ`.

- [ ] **Step 6: Commit** `feat(team): what agents are told comes from Python`

---

### Task 3: `doctor`

**Files:**
- Create: `autoteam/doctor.py`
- Modify: `autoteam/roster.py`, `gates.py`, `system/linux.py`, `cli.py`, `auto-team.sh` (delete 2038-2051; 1243-1577 stays until task 5: bash's `start` calls it)
- Test: `tests/test_doctor.py`

**Interfaces — Consumes:** `render_check`, `leaving_nothing`, `run_apart`, `cleaning_up`. **Produces:**

```python
# doctor.py
class Report:                                   # doc (1246)
    fails: int; lines: list                     # each line as printed: "ok    ", "warn  ", "FAIL  "
    def __init__(self, show)                    # show: print each line at once (doctor), or only keep it (start)
    def say(self, level, text); def show_last(self, text)   # the last 5 lines, six spaces in
def checks(repo, roster, mode, report)          # doctor_checks (1403-1576). mode: "none", "gate", "handoff"
def doctor(repo, *args)
# roster.py
def check_roster(path)                          # roster_check (327): Stop unless a team can start on it
class Habits(NamedTuple): card: str; every: str; lookups: str; why: str
class Roster: def habits(self, repo) -> Habits  # habit_settings (294)
# gates.py
def leaving_nothing(log, check)                 # log None: what is changed is not put aside, the worktree is the doctor's own
# system
def agents_path() -> str                        # AGENT_PATH of agent-budget.sh, with %h as the home directory
def within(seconds, argv) -> list               # ["timeout", "30", ...]
def timed_out(status) -> bool                   # 124 or 137
def gently(argv) -> list                        # nice -n 10, which heavy_command uses too
```

- [ ] **Step 1: Write the failing test,** in `PageCheck` of `tests/test_doctor.py`.

```python
    def test_a_gate_that_is_interrupted_leaves_nothing(self):
        with self.env() as e:
            self.repo(e)
            roster = self.GATED.replace("@fast-gate ", '@fast-gate echo $$ >"$HOME/gate-pid"; exec sleep 300; ')
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                with self.subTest(sig=sig):
                    p = subprocess.Popen([e.scripts + "/auto-team.sh", "doctor", e.repo, "@" + e.write("roster", roster), "--gate"], cwd=e.repo, env=e.env,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self.addCleanup(p.kill)
                    e.until(lambda: e.read(e.home, "gate-pid").strip(), 60, "the gate to run")
                    gate = e.read(e.home, "gate-pid").strip()
                    p.send_signal(sig)  # to the program alone: a service manager, a kill
                    self.assertEqual(p.wait(30), 128 + sig)
                    self.assertFalse(os.path.exists(f"/proc/{gate}"))
                    self.assertEqual(os.listdir(e.env["TMPDIR"]), [])
                    self.nothing_left(e)
                    os.remove(f"{e.home}/gate-pid")
```

- [ ] **Step 2: Run it.** Expected: FAIL, `-15 != 143`. bash also leaves the gate running: end that `sleep 300` by its process id.
- [ ] **Step 3: The roster's checks and habits.**

```python
    def habits(self, repo):
        """The tool habits, as auto-omp.sh takes them. A line that makes no sense counts as not there, and why says what
        is wrong with it. repo: where a card's relative path starts."""
        word = lambda key, default="": re.split(r"\s#", self.value(key, default))[0].strip()
        card, every, lookups, wrong = word("remind"), word("remind-every", "15"), word("lookups"), []
        if card == "off":
            card = ""
        elif card and card != "general":
            card = os.path.join(repo, os.path.expanduser(card) if card.startswith("~/") else card)
            if not (os.path.isfile(card) and os.access(card, os.R_OK) and read(card).strip()):
                wrong.append(f"@remind: no such card, or nothing in it: {card} (it takes 'general', or a file in the repo)")
                card = ""
        if not re.fullmatch("[1-9][0-9]*", every):
            wrong.append(f"@remind-every takes a number of tool results, 1 or more, not '{every}'")
            every = "15"
        if lookups == "off":
            lookups = ""
        if lookups not in ("", "strict"):
            wrong.append(f"@lookups takes 'strict' or 'off', not '{lookups}'")
            lookups = ""
        return Habits(card, every, lookups, "; ".join(wrong))


class Habits(NamedTuple):
    card: str  # "", "general" or the card's path
    every: str
    lookups: str  # "" or "strict"
    why: str = ""  # what is wrong with the lines, if anything


KINDS = ("integrator", "builder", "reviewer", "auditor", "gatekeeper")


def check_roster(path):
    """Stop unless a team can start on the roster."""
    if not os.path.isfile(path):
        raise Stop(f"no roster file: {path}")
    seen, leads = set(), 0
    for line in read(path).split("\n"):
        line = line.split("#")[0]
        if not line.strip() or line.lstrip().startswith("@"):
            continue
        name, kind, lanes = ([p.strip() for p in line.split("|", 3)] + [""] * 2)[:3]
        if not re.fullmatch("[a-z][a-z0-9_]{0,15}", name):
            raise Stop(f"roster: bad name '{name}' (lowercase letters, digits, _; at most 16)")
        if name in seen:
            raise Stop(f"roster: duplicate name '{name}'")
        seen.add(name)
        if kind not in KINDS:
            raise Stop(f"roster: '{name}' has unknown kind '{kind}' (integrator, builder, reviewer, auditor or gatekeeper)")
        if kind == "integrator":
            leads += 1
        elif name == "tester":
            raise Stop("roster: only the integrator may be called 'tester'")
        if lanes and not re.fullmatch(r"([A-Za-z0-9_-]+|\*)(,([A-Za-z0-9_-]+|\*))*", lanes):
            raise Stop(f"roster: '{name}' has bad lanes '{lanes}'")
    if leads != 1:
        raise Stop(f"roster: needs exactly one integrator (found {leads})")
    if len(seen) < 2:
        raise Stop("roster: needs the integrator plus at least one other agent")
    errors = route.load(path)[1]
    if errors:
        sys.exit("roster: " + "\n  ".join(errors))
```

- [ ] **Step 4: Write `doctor.py`** (1243-1577; 2038-2051). The texts are bash's, to the byte. Traps:
  - **Order and place.** `repo_root` first, then the arguments in their order: `@file` is checked when it is read, `--gate` after `--handoff` changes nothing, anything else is the usage. The roster's path is made absolute before the program goes to the repository's top, and only then is `here()` called, which is remembered. Without a roster the recorded team's is taken.
  - **`checks` prints nothing itself and sets no signal handlers:** `start` calls it too, inside its own `cleaning_up`, which can't be nested (it ignores further signals when it ends). `doctor` runs `checks` in a `cleaning_up` that takes the worktree and the temporary directory away, from the repository's top, with `git worktree remove --force` and `clear`. `cli.py` sets line buffering for `doctor`: a gate takes minutes, and each line is seen at once.
  - **The backlog's check stays a process of its own,** `python3 -B team-backlog.py doctor ...`, with what `git show` gives as bytes on its stdin and its stderr passed through. If it dies halfway, that has to be a `FAIL` and not a crash of the doctor, and two tests replace that very command. Its lines are `<level> <text>` and one `stack <n>`. No `backlog:` line: could not be read. No `backlog format:` line: did not finish (1448-1463).
  - **`goal_size`:** -1 without a `GOAL.md`; -2 unless `--handoff`, because a start may get its goal as text (1449-1450).
  - **The agents' `PATH`** is read from `agent-budget.sh`, the one place that has it, and shown in the texts with the home directory in it. Python, the page check and, with `--handoff`, the gates run with it. `@needs`, `docker`, `gh` and `git` are looked for on the caller's.
  - **`push`:** `timeout 30 git push --dry-run --no-verify origin main` with `GIT_TERMINAL_PROMPT=0`; tests stand in for `timeout`, so that program is what runs. Status 124 is `no answer from origin within 30 s`, else `gitrepo.push_error`. `gh auth status` gets 15 s, `docker info` 10 s.
  - **`doctor_paths` (1253-1277):** the paths are split as `gates.split` does. A `#` ends the look at the line. An absolute path is refused without asking git, which would take one inside this checkout; the agents have checkouts of their own. It returns whether it said nothing: only then is there an `ok` line.
  - **`doctor_render` (1295-1339):** what stands before the command is its environment, so the word is looked for by a shell that has those settings (`bash -c '<settings>type -P -- "$0"'`), with the agents' `PATH` and without `AUTO_TEAM_CHROME`; then once more with the caller's, for the `warn` line. A word that isn't plain characters is left alone. What is wrong comes before the command in the line: a handoff that gives up shows only its start.
  - **`ask_browser` (1281-1293):** through `run_apart`, its output in a file: it starts a browser, which has to go when the doctor is interrupted.
  - **The gate** runs through `run_apart` in a worktree made with `tempfile.mkdtemp()`, with `.env` copied in, `PWD` set, `gently` and the time limit (`@gate-timeout`, else 15 minutes), its output in a file. bash read it through a pipe and waited for every process that held it.
  - **The page check** is `gates.render_check` with the temporary directory in the team's place, `run_apart` with the agents' `PATH` and without `AUTO_TEAM_CHROME`, and `team._replace(render=..., gate_timeout=limit)`; `roster.team(here())` gives a `Team` also when none is recorded. It is wrapped in `leaving_nothing(None, ...)`. A run that ends with 0 or 1 takes the team's `render-failed` away, but only if the recorded roster has the same command (1385-1388).
  - **The handoff's check** is not run if its file was changed since the seal, a line of `<commit> <path>`; the path may have spaces. The three logs `handoff-{gate,render,check}.log` are removed at the start and written whether the check passes or not.
- [ ] **Step 5: Hand `doctor` on** in the second branch, `"doctor": (doctor.doctor, 1, "doctor <repo> [@roster-file] [--gate | --handoff]", sys.maxsize)`.
- [ ] **Step 6: Run**

`python3 -B -m unittest tests.test_doctor tests.test_habits tests.test_lint tests.test_handoff tests.test_render_gate` — Expected: OK. (The architect's handoff runs `doctor --handoff`.)
`python3 -B tests/compare.py /tmp/ao-step2 --only doctor --only doctor-page-check-lines --only doctor-gate --only doctor-handoff --only page-check --only page-check-leaves` — Expected: `0 differ`.

- [ ] **Step 7: Commit** `feat(team): doctor runs from Python`

---

### Task 4: `stop` and `resume`

**Files:**
- Modify: `autoteam/system/linux.py`, `gitrepo.py`, `life.py`, `cli.py`, `auto-team.sh` (delete 2052-2094)
- Test: `tests/test_life.py`

**Interfaces — Produces:**

```python
# system
def write_unit(name, text, quiet=False); def cap_heavy_commands()       # install_heavy_slice (203)
def start_pilot(name, program) -> int; def stop_pilot(name)             # install_pilot_unit (211) and enable --now, disable --now
def end_terminal(server)
# gitrepo.py
def install_batch_guard()                                               # 403
# life.py
def stop(repo); def resume(repo)
```

- [ ] **Step 1: Write the test.** It passes with bash, and shows more with `OLD_TEAM` set.

```python
    def test_the_old_and_the_new_program_run_one_team(self):
        old = os.environ.get("OLD_TEAM") or f"{ROOT}/auto-team.sh"
        for first, then in ((old, f"{ROOT}/auto-team.sh"), (f"{ROOT}/auto-team.sh", old)):
            with self.subTest(started_by=first), Env(FAKE_OMP_IDLE="1") as e:
                e.git_repo([item(1, "core")])
                e.sh(first, "start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM))
                self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])
                e.sh(then, "cancel", e.repo, "coder1")
                self.assertEqual(self.up(e), ["", "-coder2"])
                e.sh(first, "retry", e.repo, "coder1")
                e.sh(then, "route", e.repo, "coder1", "fake/strong")
                self.assertIn("fake/strong", e.sh(first, "route", e.repo).stdout)
                e.sh(then, "stop", e.repo)
                self.assertEqual(self.up(e), [])
                e.sh(first, "resume", e.repo)
                self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])
                self.assertIn("in use: 3", e.sh(then, "budget").stdout)
                e.sh(then, "stop", e.repo)
```

- [ ] **Step 2: Run it** with `OLD_TEAM=/tmp/ao-step2/auto-team.sh`. Expected: OK.
- [ ] **Step 3: Units and terminals.** `heavy_command` uses `UNITS` too. bash still writes the autopilot's unit for `architect`, so both have to write the same bytes, or each would have systemd read it again: the scenarios `start` and `stop-and-resume` compare the files.

```python
UNITS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd/user")


def systemctl(*args, quiet=False):
    """Ask the user's systemd. Returns its status."""
    return subprocess.run(["systemctl", "--user", *args], stderr=subprocess.DEVNULL if quiet else None).returncode


def write_unit(name, text, quiet=False):
    """Write a unit unless it says that already, and have systemd read it."""
    path = f"{UNITS}/{name}"
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            if f.read() == text:
                return
    except FileNotFoundError:
        os.makedirs(UNITS, exist_ok=True)
    with open(f"{path}.new", "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)
    os.replace(f"{path}.new", path)
    systemctl("daemon-reload", quiet=quiet)


def cap_heavy_commands():
    """The slice every T heavy command runs in: together they get at most AUTO_TEAM_HEAVY_CPU percent of one core
    (default 70% of the machine) and a low CPU weight, so tests and builds can't starve the agents or the desktop
    however many threads each one starts."""
    most = os.environ.get("AUTO_TEAM_HEAVY_CPU") or cpus() * 70
    write_unit(HEAVY_SLICE, f"[Unit]\nDescription=Auto-OMP team: tests and builds (T heavy)\n\n[Slice]\nCPUQuota={most}%\nCPUWeight=40\nIOWeight=40\n", quiet=True)


def pilot_unit(name):
    return f"auto-team-pilot@{name}.service"


def start_pilot(name, program):
    """Have a team's autopilot run from now on, also after a restart of the machine. One that is running already stays
    as it is. program: how a shell calls auto-team.sh. Returns systemd's status."""
    write_unit(pilot_unit(""), f"""\
[Unit]
Description=Auto-Team autopilot (%i)

[Service]
Type=simple
Restart=always
RestartSec=60
Environment=PATH=%h/.local/bin:%h/.bun/bin:/usr/local/bin:/usr/bin:/bin
ExecStart={program} __pilot %i

[Install]
WantedBy=default.target
""")
    return systemctl("enable", "-q", "--now", pilot_unit(name))


def stop_pilot(name):
    systemctl("disable", "-q", "--now", pilot_unit(name), quiet=True)


def end_terminal(server):
    """End a tmux server and all that runs in it."""
    subprocess.run(["tmux", "-L", server, "kill-server"], stderr=subprocess.DEVNULL)
```

- [ ] **Step 4: The hooks.**

```python
def install_batch_guard():
    """Enforce the batch cap in git: hooks in the shared hooks directory (every worktree uses it) refuse a new item
    merge into an over-cap team/batch. Only our own hooks are written; a project's are left alone."""
    if git("config", "core.hooksPath").stdout:
        return
    hooks = f"{here().common}/hooks"
    os.makedirs(hooks, exist_ok=True)
    for name in ("pre-merge-commit", "pre-commit"):
        f = f"{hooks}/{name}"
        if not os.path.lexists(f) or "auto-team batch guard" in read(f):
            write(f, f"#!/bin/sh\n# auto-team batch guard: no new items into an over-cap team/batch\nexec {q(SELF)} __batch-guard\n")
            os.chmod(f, os.stat(f).st_mode | 0o111)
```

- [ ] **Step 5: Write `stop` and `resume`.**

```python
def stop(repo):
    team = team_of(repo)
    name = os.path.basename(team.repo)
    stop_pilot(name)
    # In the architect's part the roster's agents were never started: there is the architect's run in the main checkout.
    for a in team.agents[:1] if team.settings.get("PHASE") == "architect" else team.agents:
        runner("stop", agent_dir(team.repo, a.id))
    end_terminal("auto-team-view-" + safe(name))


def resume(repo):
    team = team_of(repo)
    name, home = os.path.basename(team.repo), f"{TEAM_HOME}/{os.path.basename(team.repo)}"
    architect = team.settings.get("PHASE") == "architect"
    if architect:
        # Not started, held or given up: there is no run to continue, and the next step is another command.
        at = read(f"{home}/architect").strip()
        why = (f"the architect did not start. Run '{SELF} architect {team.repo} <brief | @brief-file>' again." if not at else
               f"the architect's work passed the checks and the team waits for you. '{SELF} start {team.repo} @{team.repo}/docs/goals/cycle-{read(f'{home}/handoff-cycle').strip()}/GOAL.md' starts it." if at == "held" else
               f"the handoff gave up ('{SELF} status {team.repo}' shows why). Fix that, then '{SELF} architect {team.repo} --resume' has the checks run again." if at.startswith("failed:") else "")
    else:
        # A team whose start is under way or ended early has no run of its cycle to continue: what its checkouts have on
        # record is the run before (an architect's, the last cycle's), and resuming that would give the pilot a finished
        # team to plan over. The way on is the start, so the wait stays.
        why = ("a start of this team is under way or ended before every agent was running, so there is no run of this cycle to continue. "
               f"'{read(f'{home}/start-failed').partition(chr(10))[0]}' starts the team ('{SELF} status {team.repo}' shows what stopped the last start)."
               if os.path.exists(f"{home}/start-failed") else "")
    if why:
        print(f"Nothing to resume: {why}")
        return
    agents = team.agents[:1] if architect else team.agents
    if not architect:
        cap_heavy_commands()
        install_batch_guard()
        if (team.settings.get("AUTOPLAN") or "1") == "1":
            write(f"{home}/started", f"{int(time.time())}\n")
    # The architect's work is handed over by the pilot whether the autopilot is on or off.
    if architect or (team.settings.get("AUTOPLAN") or "1") == "1":
        if (rc := start_pilot(name, q(SELF))):
            sys.exit(rc)
    for a in agents:
        if len(agents) > 6 and a.id != "tester":
            time.sleep(2)
        runner("resume", agent_dir(team.repo, a.id))
```

An agent that can't be resumed (the budget) doesn't keep the others from it, and the status stays 0, as in bash.

- [ ] **Step 6: Hand both on** in the second branch, needs 1; line buffering, because a large team takes a minute. Run

`OLD_TEAM=/tmp/ao-step2/auto-team.sh python3 -B -m unittest tests.test_life tests.test_handoff` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step2 --only stop-and-resume --only architect-phase --only start-a-large-team --only heavy --only batch-guard` — Expected: `0 differ`; `meant`: `T stop /tmp` and `T route /tmp`.

- [ ] **Step 7: Commit** `feat(team): stop and resume run from Python`

---

### Task 5: `start`, and what is left over

**Files:**
- Modify: `autoteam/life.py`, `roster.py`, `cli.py`, `auto-team.sh` (delete 1580-1684, 1243-1577, and every function without a caller), `docs/development.md`, the spec's status
- Test: `tests/test_life.py`

**Interfaces — Consumes:** everything above. **Produces:** `def start(repo, project, spec="")`, `roster.save_team(repo, roster, settings)`.

- [ ] **Step 1: Write the failing tests.**

```python
    def test_a_start_told_to_end_holds_the_autopilot_and_can_be_made_again(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            many = "".join(f"c{n} | builder | * | C\n" for n in range(7))  # more than six start two seconds apart
            argv = ["start", e.repo, "Build it", "@" + e.write("roster", LEAD + many)]
            p = subprocess.Popen([f"{e.scripts}/auto-team.sh", *argv], cwd=e.repo, env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(p.kill)
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app-c1.dir"), 40, "the third agent")
            p.terminate()
            self.assertEqual(p.wait(20), 143)
            home = f"{e.home}/.omp/auto-team/app"
            command, *why = e.read(home, "start-failed").splitlines()
            self.assertEqual(command, f"{e.scripts}/auto-team.sh start {e.repo} @{home}/goal.md")
            self.assertRegex("\n".join(why), r"^this start ended with an error \(status 143\) before every agent was running")
            self.assertEqual([f for f in os.listdir(home) if f.endswith(".new")], [])
            e.team(*argv)
            self.assertFalse(os.path.exists(f"{home}/start-failed"))
            self.assertEqual(len([f for f in os.listdir(e.runs) if f.endswith(".dir")]), 8)
            e.team("stop", e.repo)

    def test_agents_get_the_omp_that_the_caller_s_shell_finds(self):
        # python3 may be a script of a version manager, which puts directories of its own first in PATH.
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            for d, script in (("manager", f'#!/bin/bash\nPATH="{e.tmp}/other:$PATH" exec {shutil.which("python3")} "$@"\n'), ("other", None)):
                os.mkdir(f"{e.tmp}/{d}")
                f = f"{e.tmp}/{d}/{'python3' if script else 'omp'}"
                if script:
                    with open(f, "w") as out:
                        out.write(script)
                    os.chmod(f, 0o755)
                else:
                    shutil.copy(shutil.which("omp", path=e.env["PATH"]), f)
            e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM), PATH=f"{e.tmp}/manager:{e.env['PATH']}")
            self.assertIn(f"OMP_BIN={shutil.which('omp', path=e.env['PATH'])}\n", e.read(e.runs, "omp-app-coder1.env"))
            e.team("stop", e.repo)
```

- [ ] **Step 2: Run them.** Expected: the first FAILs, `-15 != 143`; the second passes, because bash asks no `python3` first. Prove it against the new code by putting `start` into the first branch of the `case` once.
- [ ] **Step 3: Write the code.** The order is the design:
  - **Nothing recorded changes until nothing can refuse the start.** Roster and goal are written as `.new` beside the old ones; then the roster's check, the doctor's, the budget. A refused start leaves a running team alone.
  - **Then `start-failed` is written, before the team file,** and goes only when every agent is started. While it is there the autopilot reads nothing. If it came later, the autopilot could see a new team file with the last cycle's finished goal, and plan over the team.
  - Relative paths are the caller's: the goal and the roster are read, and the goal's full path is worked out, before `checks` goes to the repository.
  - `git worktree add` that fails ends the start with git's own error and status, which `start-failed` then has.
  - An agent that is running already is left as it is, without a word (`auto-omp.sh` refuses, and only its `Started` line is shown). Task 6 changes that.

```python
def save_team(repo, roster, settings):
    """PHASE is architect while one agent prepares the repo for the team (a file without it is a team's), and HOLD is 1
    if the team then waits for the operator's start."""
    s = {"AUTOPLAN": "1", "MAX_CYCLES": "0", "CYCLE": "0", "PHASE": "team", "HOLD": "0", **settings}
    write(team_file(repo), "".join(f"{k}={q(v)}\n" for k, v in (("REPO", repo), ("ROSTER", roster), *((k, s[k]) for k in ("AUTOPLAN", "MAX_CYCLES", "CYCLE", "PHASE", "HOLD")))))


def start(repo, project, spec=""):
    top = repo_root(repo)
    name = os.path.basename(top)
    home = f"{TEAM_HOME}/{name}"
    os.makedirs(home, exist_ok=True)
    # The goal and the roster are written beside the recorded ones and replace them only once nothing can refuse the
    # start any more: a refused start leaves a running team as it was.
    new, new_goal, failed = f"{home}/roster.new", f"{home}/goal.md.new", f"{home}/start-failed"
    begun, status = False, 1

    def ended():
        drop(new)
        drop(new_goal)
        if begun and status:
            write(failed, f"this start ended with an error (status {status}) before every agent was running; what it printed is where it was run\n", "a")
    with cleaning_up(ended):
        try:
            recorded = read_team(team_file(top)) or {}  # it keeps its autopilot settings and its count of cycles
            settings = {"AUTOPLAN": os.environ.get("AUTO_TEAM_AUTOPLAN") or recorded.get("AUTOPLAN") or "1",
                        "MAX_CYCLES": os.environ.get("AUTO_TEAM_MAX_CYCLES") or recorded.get("MAX_CYCLES") or "0", "CYCLE": recorded.get("CYCLE") or "0"}
            again = os.path.abspath(project[1:]) if project.startswith("@") else f"{home}/goal.md"
            if project.startswith("@"):
                try:
                    shutil.copyfile(project[1:], new_goal)
                except OSError:
                    raise Stop(f"cannot read {project[1:]}") from None
            else:
                write(new_goal, project + "\n")
            choose_roster(spec, recorded, new)
            check_roster(new)
            if (os.environ.get("AUTO_TEAM_PREFLIGHT") or "1") != "0":
                said = doctor.Report(show=False)
                doctor.checks(top, new, "none", said)
                if said.fails:
                    print("\n".join(said.lines), file=sys.stderr)
                    raise Stop(f"not starting the team: fix each FAIL above ('{SELF} doctor {top}' runs the checks again), or set AUTO_TEAM_PREFLIGHT=0 to start anyway")
                for line in said.lines:
                    if line.startswith("warn"):
                        print(line)
            size, solo = len(Roster(new).agents), f"omp:{run_name(top)}"
            # The run on this checkout is stopped just below, so it doesn't count against the budget.
            if not fits(size, solo):
                raise Stop(f"not enough agent budget for a team of {size} (see '{SELF} budget')")
            # A solo run on the same checkout would fight the integrator: stop it (its work stays in the tree).
            if any(run == solo for _, run in live_runs()):
                print(f"Stopping the solo run '{run_name(top)}' (the integrator takes over its checkout and any uncommitted work).")
                if (rc := runner("stop", top, stdout=subprocess.DEVNULL).returncode):
                    sys.exit(rc)
            os.replace(new, f"{home}/roster")
            os.replace(new_goal, f"{home}/goal.md")
            # From here until every agent is started the pilot must leave this team alone: the newest goal in the main
            # checkout is still the one the run before completed (an architect's, the last cycle's integrator's), and the
            # pilot would read it as this team's and plan the next cycle over this one. start-failed holds it: line 1 is
            # the command that starts this team, and whatever ends a start early adds why. It goes when a start gets
            # through, so one that fails keeps the pilot waiting.
            write(failed, f"{SELF} start {top} @{again}\n")
            begun = True
            save_team(top, f"{home}/roster", settings)
            # This start ends an architect's part, and a wait for a plan to be fixed: what they recorded goes (the pilot
            # writes plan-failed through plan-failed.new, which would bring it back).
            for f in ("architect", "handoff-since", "handoff-repairs", "handoff-seal", "handoff-cycle", "plan-failed", "plan-failed.new"):
                drop(f"{home}/{f}")
            launch(team_of(top), home)
            write(f"{home}/started", f"{int(time.time())}\n")
            drop(failed)  # every agent is started: the pilot may read this team from now on
            begun = False
            auto = settings["AUTOPLAN"] == "1"
            if auto and (rc := start_pilot(name, q(SELF))):
                sys.exit(rc)
            print(f"Team of {size} running on {top}. '{SELF} status {top}' to check on it, '{SELF} view {top}' to watch it.")
            if auto:
                print("Autopilot on: when the team finishes, it plans the next cycle and restarts the team.")
            status = 0
        except SystemExit as e:
            status = e.code if isinstance(e.code, int) else 1
            raise


def choose_roster(spec, recorded, out):
    """Write the roster a start is to use: the file given, so many coders, else the recorded one."""
    if spec.startswith("@"):
        check_roster(spec[1:])
        shutil.copyfile(spec[1:], out)
    elif spec:
        if not re.fullmatch("[1-9][0-9]?", spec):
            raise Stop("the third argument is a number of coders (1-99) or @roster-file")
        gen_roster(int(spec), out)
    elif os.path.isfile(recorded.get("ROSTER", "")):
        shutil.copyfile(recorded["ROSTER"], out)
    else:
        gen_roster(int(recorded.get("CODERS") or 3), out)


def launch(team, home):
    """Everything an agent finds when it starts, and then the agents."""
    habits = habits_or_without(team, home)
    cap_heavy_commands()
    install_batch_guard()
    # omp settings for every agent: no subagents, no desktop notifications (nobody is at these sessions, and a team
    # would send one per turn), and compact the context above the cap.
    cap = team.roster.number("context-cap", 150000)
    write(f"{home}/omp.yml", "task:\n  maxRecursionDepth: 0\n" + "".join(f'{k}:\n  notify: "off"\n' for k in ("completion", "ask", "pty", "error"))
          + (f"compaction:\n  thresholdTokens: {cap}\n" if cap else ""))
    for d in ("claims", "ready"):
        os.makedirs(f"{team.dir}/{d}", exist_ok=True)
    for a in team.agents[1:]:
        d = agent_dir(team.repo, a.id)
        if not os.path.isdir(d):
            if (rc := git("worktree", "add", "-q", "--detach", d, "main", errors=None).returncode):
                sys.exit(rc)
            print(f"Created worktree {d}")
        if os.path.isfile(f"{team.repo}/.env") and not os.path.exists(f"{d}/.env"):
            shutil.copy(f"{team.repo}/.env", f"{d}/.env")
    write_advisors(team, home)
    project = read(f"{home}/goal.md")
    for a in team.agents:
        write(f"{home}/{a.id}.md", goal(team, a, project))
        # Stagger the launches so a big team doesn't hit the provider all in the same second.
        if len(team.agents) > 6 and a.id != "tester":
            time.sleep(2)
        start_agent(team, a, home, habits)


def habits_or_without(team, home):
    """For a start that nothing but a real obstacle may stop (the autopilot's): a habit that makes no sense is left out,
    said here and kept in habits-off, from which status shows it until a start has nothing to leave out."""
    habits = team.roster.habits(team.repo)
    if habits.why:
        write(f"{home}/habits-off", habits.why + "\n")
        print(f"warn  habits: {habits.why}; starting without it")
    else:
        drop(f"{home}/habits-off")
    return habits


def start_agent(team, agent, home, habits):
    env = {**os.environ, "AUTO_OMP_REMIND": habits.card, "AUTO_OMP_REMIND_EVERY": habits.every, "AUTO_OMP_LOOKUPS": habits.lookups,
           "AUTO_OMP_ROUTER": " ".join(map(q, (SELF, "__route", team.repo, agent.id))) + " ", "AUTO_OMP_AGENTS": "1", "AUTO_OMP_CONFIG": f"{home}/omp.yml"}
    r = runner("start", agent_dir(team.repo, agent.id), f"@{home}/{agent.id}.md", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for line in r.stdout.decode("utf-8", "surrogateescape").split("\n"):
        if line.startswith("Started"):
            print(line)
```

- [ ] **Step 4: Hand `start` on** in the second branch, needs 2 and takes 1 more, with line buffering. Delete the bash, and look for functions and variables without a user, as at the end of steps 1 and 2. Expected to go: everything of 594-956 except `lanes_text` and `team_table`, 958-1081, 1106-1126, 1243-1577, `install_heavy_slice render_check leaving_nothing push_error has_builders roster_setting roster_value` and `CONTEXT_CAP GATEKEEPER LAND_MAX RENDER_DIR RENDER_PATHS PROTECT`. The report says of each that stays who calls it.
- [ ] **Step 5: Documentation.** `docs/development.md`: what `autoteam/` runs now, and that a change to the agents' texts is made in `goals.py`. The spec's status: steps 1 to 3 are built; its table of modules gets `goals.py`, `budget.py`, `gates.py` and `steering.py`. The comment at the top of `auto-team.sh` stays: `T help` prints it.
- [ ] **Step 6: Prove the whole step.**

`OLD_TEAM=/tmp/ao-step2/auto-team.sh python3 -B -m unittest discover tests` — Expected: OK, 1 skipped.
`python3 -B tests/compare.py /tmp/ao-step2` — Expected: `453 steps, 0 differ`, and `meant` are `T start "$PWD" @nothing`, `T stop /tmp`, `T route /tmp` and `cd / && T fresh`.
`python3 -B tests/bench.py team --trials 3`, here and with `--scripts /tmp/ao-step2` — Expected: no worse than before by more than a tenth (199 s).
`tests.test_life tests.test_doctor tests.test_landing tests.test_agents` on Python 3.10 and 3.14 — Expected: OK.

- [ ] **Step 7: Commit** `feat(team): starting a team runs from Python`

---

### Task 6: `start` on a running team

Not in the spec: the operator asked for it. The one task that changes what a command does.

**Files:**
- Modify: `autoteam/life.py`, `budget.py`, `tests/compare.py` (`MEANT`), `docs/teams.md`
- Test: `tests/test_life.py`

**What it does.** Once nothing can refuse the start any more, `start` stops every running agent of this repository's team, says which, and only then starts the new ones: all of them get the new goal and settings. Claims, branches, worktrees and inboxes stay, as with `stop`.

- **Whose agents.** Not by the recorded roster: a start that was cut short, or one by the old program, may have left agents that no roster names any more. A run belongs to the team if its directory (`<run>.dir`) is a checkout of this repository (`git worktree list --porcelain`) and its settings (`<run>.env`) have a `ROUTER` with ` __route `. A solo run that somebody started in a worktree of their own has none and is left alone. A run counts while its terminal is up, also when it is marked failed or done: `auto-omp.sh start` refuses those too.
- **A running landing is not cut off.** If there are such agents, the landing lock is taken (`try_lock`) before anything is changed and held until they have stopped; if a landing has it, the start is refused with cancel's text: `a landing is in progress; try again when it's finished`. A refused start still leaves the running team as it was.
- **The budget** doesn't count the runs about to be stopped: `fits(want, but)` takes all of them.
- **The order.** The agents are stopped after `start-failed`, the roster and the team file are written, and before the first launch: a start that ends in between leaves the autopilot waiting, and the next `start` finds whoever is still up. An agent that cannot be stopped ends the start with `could not stop <name>`.
- **What it says:** `Stopping the running team first: tester, coder1, coder2 (their claims, branches and worktrees stay).` With only a run in the main checkout (a solo run, an architect's) everything is as before, with its old message.
- **`stop`** ends the same leftovers, after the roster's agents: today nothing does.

- [ ] **Step 1: Write the failing tests.**

```python
    def goal_of(self, e, agent):
        return "second" if "Second goal" in e.read(e.runs, f"omp-app{agent}.goal.md") else "first"

    def test_a_start_on_a_running_team_restarts_all_of_it(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_AGENT_BUDGET="3") as e:  # the budget has room for one team, not for two
            e.git_repo([item(1, "core")])
            e.team("start", e.repo, "First goal", "@" + e.write("roster", LEAD + TEAM))
            e.sh("bash", "-c", '"$0" claim c1-001', f"{e.scripts}/auto-team.sh", cwd=f"{e.repo}-coder2")
            said = e.team("start", e.repo, "Second goal", "@" + e.write("roster", LEAD + TEAM.splitlines()[0] + "\n")).stdout
            self.assertIn("Stopping the running team first: tester, coder1, coder2 (their claims, branches and worktrees stay).", said)
            self.assertEqual(self.up(e), ["", "-coder1"])
            self.assertEqual([self.goal_of(e, a) for a in ("", "-coder1")], ["second", "second"])
            self.assertIn("coder2", e.team("claims", cwd=e.repo).stdout)
            self.assertTrue(os.path.isdir(f"{e.repo}-coder2"))
            e.team("stop", e.repo)

    def test_a_refused_start_leaves_the_running_team_alone(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        goal = e.read(e.runs, "omp-app-coder1.goal.md")
        for why, start in (("not enough agent budget", lambda: e.team("start", e.repo, "Second goal", "9", check=False, AUTO_AGENT_BUDGET="5")),
                           ("a landing is in progress", lambda: e.sh("flock", f"{e.repo}/.git/auto-team/.land.lock", f"{e.scripts}/auto-team.sh", "start", e.repo, "Second goal", check=False))):
            with self.subTest(why):
                r = start()
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(why, r.stderr)
                self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])
                self.assertEqual(e.read(e.runs, "omp-app-coder1.goal.md"), goal)
                self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed"))
        e.team("stop", e.repo)

    def test_agents_no_roster_names_any_more_are_found_and_a_solo_run_is_not(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        e.sh("git", "worktree", "add", "-q", "--detach", f"{e.repo}-mine")
        e.sh(f"{e.scripts}/auto-omp.sh", "start", f"{e.repo}-mine", "My own", AUTO_OMP_AGENTS="1")
        roster = f"{e.home}/.omp/auto-team/app/roster"
        kept = [l for l in e.read(roster).splitlines(keepends=True) if not l.startswith("coder2")]
        for command in (("start", e.repo, "Second goal"), ("stop", e.repo)):
            with self.subTest(command[0]):
                with open(roster, "w") as f:  # as after a start with the old program: coder2 runs, and no roster names it
                    f.writelines(kept)
                self.assertIn("-coder2", self.up(e))
                e.team(*command)
                self.assertNotIn("-coder2", self.up(e))
                self.assertEqual(e.tmux("auto-omp-app-mine", "has-session", check=False).returncode, 0)
                if command[0] == "start":  # and once more for stop
                    e.team("start", e.repo, "Third goal", "@" + e.write("roster", LEAD + TEAM))
        e.sh(f"{e.scripts}/auto-omp.sh", "stop", f"{e.repo}-mine")
```

The harness decides details (`e.sh` with an environment, whether `self.team` has a roster file there); what each test proves is fixed.

- [ ] **Step 2: Run them.** Expected: FAIL. In the first one `coder2` is still up and `coder1` has the first goal; in the second one only the landing part fails; in the third one `coder2` stays up.
- [ ] **Step 3: Write it.** The step `T start "$PWD" again 2` of the scenario `start`, and any other step that starts a running team again, gets its line in `MEANT`: `a start on a running team stops all of its agents first: bash restarted the integrator only`. A step that shows something else than this is a mistake in the code.
- [ ] **Step 4: Documentation:** `docs/teams.md` says next to `start` what it does with a running team.
- [ ] **Step 5: Run**

`OLD_TEAM=/tmp/ao-step2/auto-team.sh python3 -B -m unittest tests.test_life tests.test_handoff tests.test_team` — Expected: OK.
`python3 -B tests/compare.py /tmp/ao-step2 --only start --only start-usage --only start-over-a-solo-run --only start-refused-by-the-checks --only start-cut-short --only start-an-old-team --only start-a-large-team --only stop-and-resume --only architect-phase` — Expected: `0 differ`.

- [ ] **Step 6: Commit** `fix(team): start on a running team restarts all of it`

---

## Putting it on the live copy

Only after a real cycle has run on step 2, or both steps at once: the operator's decision. Then, with the operator's word, and while the team neither lands nor plans and no `start` is under way:

1. In the live repository, note what `doctor`, `route` and `budget` say. They change nothing.
2. Take the files from `git archive` of the merged commit, not from a working tree, and unpack them beside their places, the package as `autoteam.new`. Remove an older `autoteam.new` first.
3. `team-backlog.py`, if step 2 isn't live yet (its plan says what fails until 6), and `team-state.py`, each renamed into place.
4. `auto-omp.sh`, renamed into place and never written in place: the loops of the running agents read that file.
5. `autoteam/` swapped in one step, with the command in step 2's plan. After the swap `autoteam.new` is the old directory: keep it, for going back.
6. `auto-team.sh` last, renamed into place.
7. Restart the autopilot of each running team, never while it plans: `systemctl --user restart auto-team-pilot@<repo>`. Its loop has changed: an old one would call the new `start` after its planning without looking whether somebody has started the team meanwhile, and that `start` stops all of it.
8. `doctor`, `route` and `budget` again, and compare them with 1.

What changes for a running team, and when:

- Its agents are not touched: they call `auto-team.sh` afresh each time, also for the model of their next session (`__route`).
- Goals and advisors' files are written anew at the next `start`, the advisors' files also by `advisors`. A `resume` writes neither.
- The first `start` on a running team now stops all of it, not only the integrator.

Going back is the reverse order, also with no `start` under way: `auto-team.sh` first, then `autoteam/` swapped back. The new `auto-omp.sh` and a running autopilot may stay. `start` on a running team then restarts only the integrator again. If step 2 goes too, back to `15d41a3`, as step 2's plan says.
