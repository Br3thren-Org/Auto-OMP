"""The architect: one agent that prepares the repository before the team starts, as a solo run in the main checkout. What
comes after its goal is complete is the autopilot's."""
import os
import re
import subprocess
import sys
import time

from .board import drop, read, write
from .budget import fits, live_runs
from .doctor import lacks_make
from .gitrepo import Stop, git, newest_cycle
from .goals import architect_goal
from .life import LEFT, OMP, choose_roster, contents, create, habits_or_without, kept_settings, only_one, run_settings, runner, start_command
from .roster import TEAM_HOME, Roster, agent_dir, check_roster, read_team, repo_root, run_name, save_team, team_file, team_of
from .system import cleaning_up, patiently, restart_pilot, stop_pilot
from .texts import CALL, SELF, typed

USAGE = f"architect <repo> <brief | @brief-file> [coders | @roster-file] [--hold]   |   {SELF} architect <repo> --resume"


def architect(repo, brief, *options):
    top = repo_root(repo)
    home = f"{TEAM_HOME}/{os.path.basename(top)}"
    if brief == "--resume" and not options:
        return send_back(top, home)
    spec = ""
    for given in (o for o in options if o != "--hold"):
        if spec:
            raise Stop(f"usage: {SELF} {USAGE}")
        spec = given
    if not brief or brief.startswith("--"):
        raise Stop(f"usage: {SELF} {USAGE}")
    os.makedirs(home, exist_ok=True)
    with only_one(home):
        return begin(top, home, brief, spec, hold="--hold" in options)


def send_back(top, home):
    """After the handoff gave up."""
    team = team_of(top)
    if team.settings.get("PHASE") != "architect":
        raise Stop(f"no architect is recorded for {top} ('{SELF} status {typed(top)}' shows its team)")
    if not read(f"{home}/architect").startswith("failed:"):
        raise Stop(f"the architect has not given up ('{SELF} status {typed(top)}' says where it is)")
    # One more repair than the roster allows, however many it has had. The pilot takes it from here: the goal it reads is
    # still complete, so it runs the checks first.
    most = team.roster.number("handoff-repairs", 2)
    write(f"{home}/handoff-repairs", f"{most - 1 if most else -1}\n")
    write(f"{home}/architect", "working\n")
    status = restart_pilot(os.path.basename(top), CALL)
    if not status:
        print(f"The checks run again within two minutes ('{SELF} status {typed(top)}' shows how they went). If they fail, the architect is sent back once more.")
    return status


def begin(top, home, brief, spec, hold):
    # As in start: the roster and the brief replace the recorded ones only once nothing can refuse.
    new, new_brief, name = f"{home}/roster.new", f"{home}/brief.md.new", os.path.basename(top)
    unwatched = False  # an agent may be up, and no autopilot yet that checks its work

    def tidy():
        drop(new)
        drop(new_brief)
        if unwatched:  # it would work on with nobody to hand its work over, and keep 'architect' from being run again
            stop_pilot(name)
            runner("stop", top, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            drop(f"{home}/architect")
    tidy()  # one that was killed may have left them
    with cleaning_up(tidy):
        if brief.startswith("@"):
            copy(brief[1:], new_brief)
        else:
            write(new_brief, brief + "\n")
        recorded = read_team(team_file(top)) or {}
        settings = kept_settings(recorded)
        if spec.startswith("@"):
            copy(spec[1:], new)
        elif spec and not re.fullmatch("[1-9][0-9]?", spec):
            raise Stop(f"usage: {SELF} {USAGE}")
        else:
            choose_roster(spec, recorded, new)
        check_roster(new)
        overlay = os.environ.get("AUTO_OMP_CONFIG")
        if overlay:  # auto-omp.sh would look for a relative one where this program goes now
            os.environ["AUTO_OMP_CONFIG"] = os.path.realpath(overlay)
        os.chdir(top)
        roster = Roster(new)
        wrong, size = roster.habits(top).why or lacks_make(roster), len(roster.agents)
        if wrong:
            raise Stop(f"roster: {wrong}")
        # Nothing may be running on this repository: the architect works in the main checkout.
        live = {run for _, run in live_runs()}
        for a in roster.agents:
            run = run_name(agent_dir(top, a.id))
            if f"omp:{run}" in live:
                raise Stop(f"'{run}' is running on this repository: stop it first ('{SELF} stop {typed(top)}', or '{OMP} stop {typed(top)}' for a solo run)")
        # The budget has to hold the team that follows, and the architect's own run now.
        if not fits(size):
            raise Stop(f"not enough agent budget for the team of {size} that follows the architect (see '{SELF} budget')")
        own = os.environ.get("AUTO_OMP_AGENTS") or "4"
        if not re.fullmatch("[0-9]+", own):
            raise Stop(f"AUTO_OMP_AGENTS takes a whole number of agents, not '{own}'")
        if not fits(int(own)):
            raise Stop(f"not enough agent budget for the architect, a solo run that counts as {own} agents (see '{SELF} budget', or set AUTO_OMP_AGENTS lower)")
        patiently(os.replace, new, f"{home}/roster")
        patiently(os.replace, new_brief, f"{home}/brief.md")
        save_team(top, f"{home}/roster", {**settings, "PHASE": "architect", "HOLD": str(int(hold))})
        for f in (*LEFT, "repair.md", "plan-failed", "plan-failed.new", "start-failed"):
            drop(f"{home}/{f}")
        # The project's own check stays the operator's: doctor --handoff fails a change to its file since this commit.
        check = re.split("[ \t]", roster.value("handoff-check"))[0].removeprefix("./")
        if check and git("cat-file", "-t", f"main:{check}").stdout == "blob\n":
            write(f"{home}/handoff-seal", f"{git('rev-parse', 'main').stdout.rstrip()} {check}\n")
        # The cycle the architect is told to write is the one its work is checked for: main moves on, so the number is taken
        # once, here.
        cycle, team = int(newest_cycle("main") or 0) + 1, team_of(top)
        write(f"{home}/handoff-cycle", f"{cycle}\n")
        write(f"{home}/architect.md", architect_goal(team, read(f"{home}/brief.md"), cycle))
        unwatched = True
        started, said = start_architect(team, home, f"{home}/architect.md")
        if said:
            print(said, file=sys.stderr)
        if not started:
            unwatched = False
            raise Stop(f"the architect did not start (the reason is above); nothing is running. Fix that and run '{SELF} architect' again")
        write(f"{home}/architect", "working\n")
        write(f"{home}/started", f"{int(time.time())}\n")
        status = restart_pilot(name, CALL)
        if status:
            print(f"auto-team: the autopilot did not start (the reason is above), and nobody else checks the architect's work: stopped it. "
                  f"Fix that and run '{SELF} architect' again", file=sys.stderr)
            return status
        unwatched = False
        print(f"Architect running on {top} ('{SELF} attach {typed(top)}' to watch it, '{SELF} status {typed(top)}' to check on it).")
        when = f"When its work passes the checks ('{SELF} doctor {typed(top)} --handoff'), the team"
        print(f"{when} waits for you: '{start_command(top, f'{top}/docs/goals/cycle-{cycle}/GOAL.md')}'." if hold else f"{when} of {size} starts by itself.")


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
