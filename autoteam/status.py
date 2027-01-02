"""What the operator asks about teams: status, list, logs, report, rate, and attach."""
import contextlib
import importlib
import io
import json
import os
import re
import sys
import time

from . import agents
from .board import read
from .budget import live_runs, setting
from .gitrepo import Stop, git, here, newest_cycle
from .life import directory_of, find_agent, is_up
from .roster import RUNS_DIR, TEAM_HOME, agent_dir, recorded, repo_root, run_name
from .system import pilot_state, show_run
from .texts import SELF, duration, in_order, typed

state = importlib.import_module("team-state")  # no name an import statement takes
throughput = importlib.import_module("team-rate")
UP = {"off": "stopped", "done": "finished", "blocked": "BLOCKED", "failed": "FAILED"}  # what status calls these; the rest is running


def known(repo):
    """What is recorded of a repository's team: (where it works, its settings, its Roster). Nothing here goes to that place: the
    repository may have moved since, and its agents' logs, sessions and terminals are elsewhere."""
    settings, roster = recorded(repo_root(repo))
    return settings["REPO"], settings, roster


def followed(repo, settings, roster):
    """The team as team-state.py follows it."""
    return state.Team(repo, roster.path, RUNS_DIR, TEAM_HOME, roster.whole("batch-cap", 60), planned(settings))


def planned(settings):
    """Whether the autopilot plans the team's next cycles."""
    return (settings.get("AUTOPLAN") or "1") == "1"


def last_lines(path, count):
    return io.StringIO(read(path)).readlines()[-count:]  # not splitlines: a progress bar's \r ends no line


def goal_state(directory):
    """How far an agent is with its goal. One whose worktree is gone has none, whatever its sessions say."""
    return state.omp.goal_state(directory) if os.path.isdir(directory) else "none"


class Cleaned:
    """Standard output for what agents may have written. What would act on the terminal (escape sequences begin with such a
    character, a carriage return hides what is before it) becomes a space, as in omp_session.py's clean(); all else stays as it is."""

    def __init__(self, out):
        self.out, self.flush = out, out.flush

    def write(self, text):
        return self.out.write(re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", text))


def status(repo, how=""):
    top, s, roster = known(repo)
    snap = followed(top, s, roster).snapshot()
    if how == "--json":
        print(json.dumps(snap, indent=1))
        return
    with contextlib.redirect_stdout(Cleaned(sys.stdout)):
        describe(top, s, roster, snap)


def describe(top, s, roster, snap):
    home = f"{TEAM_HOME}/{os.path.basename(top)}"
    # The budget as it is written: one that is no number is no reason to show nothing.
    print(f"agents in use: {sum(n for n, _ in live_runs())} of {setting()[0]}   team size: {len(roster.agents)}")
    most, architect = s.get("MAX_CYCLES", ""), s.get("PHASE") == "architect"
    print(f"autopilot: {pilot_state(os.path.basename(top)) if planned(s) else 'off'}   cycle: {newest_cycle('main', top) or 'none'}"
          + (f"   (the autopilot has planned {s.get('CYCLE') or 0} of at most {most})" if re.fullmatch("[0-9]*[1-9][0-9]*", most) else ""))
    if architect:
        # One agent is preparing the repo (it shows below as the integrator, whose checkout it works in); the others start
        # with the team. The state is the pilot's: working, checking, repair N of M, held, failed.
        was, since = read(f"{home}/architect").rstrip("\n") or "not started", int(read(f"{home}/started") or time.time())
        print(f"phase: architect ({was.partition(':')[0]}, {duration(int((time.time() - since) / 60))})")
    if snap["alert"]:  # the team's problem line, which the view shows too
        print("  problem: " + state.omp.clean("{name}: {text} — {action}".format(**snap["alert"]), 1000))
    for a, member in zip(snap["agents"], roster.agents):
        print(f"  {a['name']:<12} {a['kind']:<10} {UP.get(a['state'], 'running'):<8} {goal_state(agent_dir(top, member.id)):<7} "
              f"{state.omp.clean(a['model']) or '-':<28} {state.label(a)}")
    print(f"  (details: {SELF} logs {typed(top)} <agent>; runner logs: {RUNS_DIR}/)")
    if planned(s) or architect:  # else nobody writes that log any more
        print("".join(f"  pilot: {line}" for line in last_lines(f"{home}/pilot.log", 3)), end="")
    if git("-C", top, "rev-parse", "--git-dir").returncode:
        raise Stop(f"the team is recorded for {top}, and there is no repository there any more: its claims and queue can't be shown")
    os.chdir(top)
    board = here().team_dir
    print("--- claims ---")
    agents.claims()
    print("--- waiting for the integrator ---")
    agents.queue()
    for f in in_order(f for f in os.listdir(board) if re.fullmatch(r"inbox-.*\.md", f)) if os.path.isdir(board) else []:
        print(f"--- unread: {f.removesuffix('.md')} ---")
        print(read(f"{board}/{f}").encode("utf-8", "surrogateescape")[:2000].decode("utf-8", "surrogateescape"), end="")
    print("--- recent ---")
    print("".join(last_lines(f"{board}/log", 8)), end="")


def list_teams():
    """Every team recorded on this machine, one per line, in the order of their files."""
    files = in_order(f for f in os.listdir(TEAM_HOME) if f.endswith(".team") and f[0] != ".") if os.path.isdir(TEAM_HOME) else []
    for name in (f.removesuffix(".team") for f in files):
        try:
            print(line_of(name))
        except (Stop, OSError, ValueError) as e:  # one bad record doesn't hide the others
            sys.stdout.flush()
            print(f"auto-team: {e}", file=sys.stderr)
            print(f"{name}: can't be read ({TEAM_HOME}/{name}.team)")
    if not files:
        print("no teams recorded")


def line_of(name):
    s, roster = recorded(name)
    repo = s["REPO"]
    up = sum(is_up(run_name(agent_dir(repo, a.id))) for a in roster.agents)
    doing = "architect" if s.get("PHASE") == "architect" else "running" if up else "stopped"
    return (f"{name:<20} {f'{up}/{len(roster.agents)}':<6} {doing:<8} cycle:{newest_cycle('main', repo) or '-':<5} "
            f"autopilot:{(pilot_state(name, quiet=True) or 'unknown') if planned(s) else 'off':<9} {repo}")


def logs(repo, who, follow=""):
    state.logs(followed(*known(repo)), who, bool(follow))


def report(repo, hours="24"):
    team = known(repo)
    if not re.fullmatch("[0-9]+", hours or "24"):
        raise Stop("hours must be a number")
    state.report(followed(*team), float(hours or 24))


def attach(repo, who="tester"):
    top, _, roster = known(repo)
    agent = find_agent(roster, who or "tester")
    directory = agent_dir(top, agent.id)
    run = run_name(directory)
    show_run(directory, run, directory_of(f"{RUNS_DIR}/{run}"), f"{SELF} retry {typed(top)} {agent.name}")


def rate(repo, *args):
    (top, _, roster), seconds, how = known(repo), "", ""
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
    return throughput.main([*more, "--window", seconds, *(f"{a.name}={state.omp.session_dir(agent_dir(top, a.id))}" for a in roster.agents)])
