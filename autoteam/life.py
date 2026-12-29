"""The end of an agent's session: its runner (auto-omp.sh) then starts a fresh one, on the model its work calls for.
And what the operator does with one agent: stop it, start it again, choose its model; and the advisors of them all."""
import contextlib
import importlib
import os
import re
import subprocess
import sys

from .board import Board, read, write
from .gitrepo import Stop, git, here
from .goals import watchdog
from .roster import RUNS_DIR, TEAM_HOME, agent_dir, run_name, team_of
from .system import end_later, held_back, process, terminal_alive, try_lock
from .texts import SELF

route = importlib.import_module("team-route")  # no name an import statement takes
OMP = os.path.join(os.path.dirname(SELF), "auto-omp.sh")


def run_state():
    """The caller's run: its files' path without the ending."""
    return f"{RUNS_DIR}/{run_name(here().top)}"


def session_pid():
    """The calling session's process: the topmost omp above this one (omp's helpers are called omp too)."""
    top, pid = None, os.getppid()
    while pid > 1 and (p := process(pid)):
        parent, name = p
        if name == "omp":
            top = pid
        pid = parent
    return top


def fresh_session(delay):
    """End this agent's omp session shortly; its runner starts a fresh session from the role goal because the
    run's .started marker is gone. .ending names the session that is going."""
    run = run_state()
    if not os.path.exists(f"{run}.dir"):
        print("(not running under auto-omp: no fresh session)")
        return False
    pid = session_pid()
    if pid is None:
        print("(no omp process above this shell: no fresh session)")
        return False
    with contextlib.suppress(FileNotFoundError):
        os.remove(f"{run}.started")
    write(f"{run}.ending", f"{pid}\n")
    end_later(pid, delay)
    print(f"This session ends in {delay} s; a fresh one starts from your role goal (your claims, branches and inbox carry over). Start nothing new now.")
    return True


def session_ending():
    """Whether fresh_session has already set the end of the calling session."""
    return read(f"{run_state()}.ending").rstrip("\n") == str(session_pid())


def may_end(team):
    return team.fresh and (os.environ.get("AUTO_TEAM_FRESH") or "1") != "0"


def maybe_fresh(team):
    """An automatic fresh session after finishing an item (never for the integrator)."""
    if team.kind != "integrator" and may_end(team):
        fresh_session(20)


def reroute(team):
    """The work just taken on may call for another model than this session runs on (a rejected item goes to the
    strong tier; @route size:/prio:/area:/tag: lines). Then end the session: the next one starts on it, with the
    claim and inbox intact. True if it did. It compares with what this session asked for, not with the fallback
    it may have got, so it can't go round in circles."""
    if not may_end(team) or not team.roster or not {"model", "route"} & team.roster.values.keys():
        return False
    run = run_state()
    # Only if the runner asks the roster (runs started before routing existed don't), and once per target:
    # a session that still isn't on it is worked as it is, not ended again.
    if not os.path.isfile(f"{run}.route") or not re.search(r"^ROUTER=.*__route", read(f"{run}.env"), re.M):
        return False
    want, _, why, _ = routed(team, team.me)
    asked = (read(f"{run}.route").rstrip("\n").split("\t") + [""] * 4)[3]
    if want == asked or os.path.exists(f"{run}.rerouted") and read(f"{run}.rerouted").rstrip("\n") == want:
        return False
    own = "omp's default model"
    print(f"This work is routed to {want or own} ({why}); this session runs on {asked or own}.")
    if not fresh_session(5):
        return False
    write(f"{run}.rerouted", want + "\n")
    return True


def fresh(delay=""):
    here().me  # inside .git, where there is no checkout, this shows git's error
    fresh_session(delay or "5")


# ---- one agent at a time, for the operator ----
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


def overrides(team):
    """The file with the models that the operator has set by hand."""
    return f"{TEAM_HOME}/{os.path.basename(team.repo)}/overrides"


def routed(team, who):
    """The model of an agent's next session, as team-route.py's resolve gives it."""
    return route.resolve(route.load(team.roster.path)[0], overrides(team), team.dir, who)


def next_route(repo, who):
    print("\t".join(routed(team_of(repo), who)))


def show_route(repo, *change):
    if len(change) not in (0, 2):
        raise Stop(f"usage: {SELF} route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]")
    team = team_of(repo)
    if change:
        who, to = change
        a, f = find_agent(team, who), overrides(team)
        if to in route.TIERS:
            if not any(re.match(rf"\s*@model\s+{to}\s", line, re.A) for line in read(team.roster.path).split("\n")):
                raise Stop(f"the roster has no '@model {to} <provider/model>' line")
        elif to != "auto" and not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+-]+", to):
            raise Stop(f"'{to}' is neither a tier nor a <provider/model>")
        lines = [line for line in read(f).splitlines() if not line.startswith(a.id + "\t")]
        if to != "auto":
            lines.append(f"{a.id}\t{to}")
        write(f"{f}.tmp", "".join(line + "\n" for line in lines))
        os.replace(f"{f}.tmp", f)
        print(f"{a.name}: {to}, from its next session")
    row = "{:<12} {:<10} {:<9} {:<40} {}".format
    print(row("agent", "kind", "tier", "next session's model", "why"))
    for a in team.agents:
        model, tier, why, fallback = routed(team, a.id)
        print(row(a.name, a.kind, tier, model or "(omp default)", why + (f" (fallback: {fallback})" if fallback else "")))


# ---- advisors ----
def write_advisors(team, home):
    """Each agent gets .omp/WATCHDOG.yml, kept out of git via info/exclude."""
    for a in team.agents:
        d = agent_dir(team.repo, a.id)
        f = f"{d}/.omp/WATCHDOG.yml"
        if not git("-C", d, "ls-files", "--error-unmatch", ".omp/WATCHDOG.yml").returncode:
            print(f"auto-team: {f} is tracked by git; leaving it alone", file=sys.stderr)
            continue
        # This also ends the command for an agent whose worktree start has yet to make: a directory made here would be in its way.
        exclude = git("-C", d, "rev-parse", "--path-format=absolute", "--git-common-dir", check=True).stdout.rstrip("\n") + "/info/exclude"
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
