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

FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "auto-omp/budget").replace(os.sep, "/")
CLAUDE_DIR = os.environ.get("AUTO_CLAUDE_STATE_DIR") or os.path.join(
    os.environ.get("AUTO_CLAUDE_PROFILE") or os.path.expanduser("~/.claude-auto"), "auto-claude")


def setting():
    """The budget as it is written, and where it is set."""
    value, source = os.environ.get("AUTO_AGENT_BUDGET"), "from AUTO_AGENT_BUDGET"
    if not value:
        try:
            with open(FILE, encoding="utf-8", errors="surrogateescape") as f:
                value, source = f.read().strip(), f"from {FILE}"
        except OSError:  # only then: to the solo runners an empty file is no default either, they refuse every run
            return "4", "default"
    return value, source


def limit():
    """The budget and where it is set."""
    value, source = setting()
    if not re.fullmatch("[0-9]+", value):
        raise Stop(f"the agent budget is '{value}' ({source}), but it takes a whole number of agents")
    return int(value), source


def live_runs():
    """Every live run as (how many agents it can use at once, "omp:<name>" or "claude:<name>"). A run is live while its
    terminal session is up and it isn't marked done or failed."""
    runs = []
    for runner, directory, server, ended in (("omp", RUNS_DIR, "auto-", ("done", "failed")), ("claude", CLAUDE_DIR, "auto-claude-", ("done",))):
        for f in sorted(glob.glob(f"{glob.escape(directory)}/*.env")):
            run = f.removesuffix(".env")
            name = os.path.basename(run)
            if not any(os.path.exists(f"{run}.{end}") for end in ended) and terminal_alive(server + name, name):
                m = re.search(r"^AGENTS=([0-9]+)", read(f), re.M)
                runs.append((int(m[1]) if m else 4, f"{runner}:{name}"))
    return runs


def fits(want, but=()):
    """Whether so many more agents fit, not counting some runs (those about to be stopped). If not, it says why."""
    runs, (most, _) = live_runs(), limit()
    used = sum(n for n, run in runs if run not in but)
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
