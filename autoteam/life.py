"""The end of an agent's session. Its runner (auto-omp.sh) then starts a fresh one, on the model its work calls for."""
import contextlib
import importlib
import os
import re

from .board import read, write
from .gitrepo import here
from .roster import RUNS_DIR, TEAM_HOME, run_name
from .system import end_later, process

route = importlib.import_module("team-route")  # no name an import statement takes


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
    h = here()
    run = f"{RUNS_DIR}/{run_name(h.top)}"
    # Only if the runner asks the roster (runs started before routing existed don't), and once per target:
    # a session that still isn't on it is worked as it is, not ended again.
    if not os.path.isfile(f"{run}.route") or not re.search(r"^ROUTER=.*__route", read(f"{run}.env"), re.M):
        return False
    overrides = os.path.join(TEAM_HOME, os.path.basename(h.main), "overrides")
    want, _, why, _ = route.resolve(route.load(team.roster.path)[0], overrides, h.team_dir, team.me)
    asked = (read(f"{run}.route").rstrip("\n").split("\t") + [""] * 4)[3]
    if want == asked or os.path.exists(f"{run}.rerouted") and read(f"{run}.rerouted").rstrip("\n") == want:
        return False
    own = "omp's default model"
    print(f"This work is routed to {want or own} ({why}); this session runs on {asked or own}.")
    if not fresh_session(5):
        return False
    write(f"{run}.rerouted", want + "\n")
    return True
