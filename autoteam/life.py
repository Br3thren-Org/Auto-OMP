"""The end of an agent's session: its runner (auto-omp.sh) then starts a fresh one, on the model its work calls for.
And what the operator does: start, stop and resume the team, or one agent, choose its model; and the advisors of them all."""
import contextlib
import glob
import os
import re
import subprocess
import sys
import time

from . import doctor
from .board import Board, drop, read, write
from .budget import fits
from .gitrepo import Stop, git, here, install_batch_guard
from .goals import goal, watchdog
from .roster import RUNS_DIR, TEAM_HOME, Roster, agent_dir, check_roster, gen_roster, read_team, repo_root, route, run_name, safe, save_team, team_file, team_of, text_of, unquote
from .system import (KILL, PAGE_CHECK, RUNNER, ancestors, arguments, as_shell, building, cap_heavy_commands, cleaning_up, emptied, end_later, end_terminal, environment, held_back,
                     lock_directory, mode_for_a_copy, patiently, runner_at_work, say_anyway, start_pilot, stop_pilot, tell_to_end, terminal_alive, try_lock, working_directory)
from .texts import CALL, SELF, q, start_again, start_command, typed

OMP = RUNNER[-1]
UNDER_WAY = "another start of this team is under way; try again when it has finished"
LEFT = ("architect", "handoff-since", "handoff-repairs", "handoff-seal", "handoff-cycle")  # what an architect's part leaves in the team's directory


def run_state():
    """The caller's run: its files' path without the ending."""
    return f"{RUNS_DIR}/{run_name(here().top)}"


def session_pid():
    """The calling session's process: the topmost omp above this one (omp's helpers are called omp too)."""
    return next((pid for pid, name in reversed([*ancestors(os.getpid())]) if name == "omp"), None)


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
    drop(f"{run}.started")
    write(f"{run}.ending", f"{pid}\n")
    end_later(pid, delay)
    print(f"This session ends in {delay} s; a fresh one starts from your role goal (your claims, branches and inbox carry over). Start nothing new now.")
    return True


def session_ending():
    """Whether fresh_session has already set the end of the calling session. .ending stays, and its number may be a later session's
    by now: but the runner writes .started before each new one."""
    run = run_state()
    return not os.path.exists(f"{run}.started") and read(f"{run}.ending").rstrip("\n") == str(session_pid())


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


# ---- for the operator ----
def runner(verb, directory, *args, **options):
    """Have auto-omp.sh do something with one agent's run. What tells this program to end waits until it has: a run that
    is half started or half stopped is nobody's."""
    with held_back():
        return subprocess.run([*RUNNER, verb, directory, *args], **options)


def is_up(run):
    """Whether a run's terminal is up."""
    return terminal_alive("auto-" + run, run)


def asked(run):
    """Whom a run asks for the model of each session, "" if nobody. Of all its settings only this one is a bash word on Windows too:
    auto-omp.ps1 writes the others, such as omp's path, as they are."""
    router = re.search("^ROUTER=(.*)", read(f"{run}.env"), re.M)
    return unquote(router[1]) if router else ""


def gone_program(directories):
    """Of the programs by which the agents there were told to call this one (Python, autoteam), one that is not there any more, "" if all are."""
    for d in directories:
        call = asked(f"{RUNS_DIR}/{run_name(d)}").partition(" __route ")[0]
        for word in re.findall(r"(?:\$'(?:\\.|[^'\\])*'|\\.|[^\s\\])+", call):  # as q has written them
            program = unquote(word)
            if os.path.isabs(program) and not os.path.exists(program):
                return program
    return ""


def check_moved(team, directories):
    """Stop before agents go on whose goals, and what asks for their models, name a program that has gone: Auto-OMP or Python has moved."""
    gone = gone_program(directories)
    if not gone:
        return
    install_batch_guard()  # git's hooks name it too, and refuse every commit in the repository
    home, why = f"{TEAM_HOME}/{os.path.basename(team.repo)}", f"{gone} is no longer there, and"
    if team.settings.get("PHASE") != "architect":
        raise Stop(f"{why} this team was started with it, so its agents could run none of their commands. Nothing was started: "
                   f"'{start_command(team.repo, f'{home}/goal.md')}' sets the team up anew (the agents' claims, branches and worktrees stay)")
    # Once its goal is complete ("checking"), the autopilot does the rest with this program, and writes a repair's goal anew.
    if read(f"{home}/architect").rstrip("\n") != "checking":
        hold = " --hold" * (team.settings.get("HOLD") == "1")
        raise Stop(f"{why} the architect was started with it, so it could run none of its commands. Nothing was started: "
                   f"'{SELF} architect {typed(team.repo)} {typed(f'@{home}/brief.md')}{hold}' begins anew on the same brief. What the first one has committed stays; "
                   "if a docs/goals/cycle-N is among it, the new one writes the cycle after that")


def directory_of(run):
    """Where a run works, as its runner has recorded it; "" if there is no such run."""
    return read(f"{run}.dir").rstrip("\n").replace(os.sep, "/")


def running(repo):
    """The agents of a repository's team whose terminal is up, as {run: its directory}: for the caller, who stands in the
    repository. Not by the roster: a start that was cut short, or one by an older version, may have left agents that no
    roster names any more. An agent's run is in a checkout of this repository and asks the roster for its model; a solo
    run in a worktree of somebody's own does not. If the directory is gone, git may not know it any more: what the run
    asks names the repository. One that is marked done or failed counts too: while its terminal is up, auto-omp.sh
    starts nothing in its place."""
    trees = {os.path.realpath(line.removeprefix("worktree ")) for line in git("worktree", "list", "--porcelain", check=True).stdout.split("\n")
             if line.startswith("worktree ")}
    found = {}
    for run in sorted(f.removesuffix(".dir") for f in glob.glob(f"{glob.escape(RUNS_DIR)}/*.dir")):
        directory = directory_of(run)
        asks = asked(run)
        ours = " __route " in asks if os.path.realpath(directory) in trees else f" __route {q(repo)} " in asks and (not os.path.exists(directory) or emptied(directory))
        if ours and is_up(os.path.basename(run)):
            found[os.path.basename(run)] = directory
    return found


def check_names(top, roster, agents):
    """Stop if a run that this team would replace is somebody else's: runs are named after the directory's name alone, so
    another repository of the same name has the same ones. agents: this team's own, which make way. The main checkout may
    have moved: then its run's directory is gone."""
    for a in roster.agents:
        directory = agent_dir(top, a.id)
        run = run_name(directory)
        there = directory_of(f"{RUNS_DIR}/{run}")
        if not there or os.path.realpath(there) == os.path.realpath(directory) or not is_up(run):
            continue
        if os.path.exists(there) if a.id == "tester" else run not in agents:
            raise Stop(f"{run} is running in {there}, and this team's {a.name} would have the same name: "
                       "stop what runs there first, or give one of the two directories another name")


def no_landing(team_dir):
    """The landing lock, held for as long as the file is open: whoever stops an agent that lands has it meanwhile, so that
    a landing is never cut off between moving main and its records."""
    lock = try_lock(f"{team_dir}/.land.lock")
    if not lock:
        raise Stop("a landing is in progress; try again when it's finished")
    return lock


def stop_agents(top, agents):
    """Stop what running() found, before the same start brings up the new ones."""
    names = {d: "tester" if run == run_name(top) else os.path.basename(d).removeprefix(os.path.basename(top) + "-") for run, d in agents.items()}
    say_anyway(f"Stopping the running team first: {', '.join(names.values())} (their claims, branches and worktrees stay).")
    for d, name in names.items():
        if runner("stop", d, stdout=subprocess.DEVNULL).returncode:
            raise Stop(f"could not stop {name}")


@contextlib.contextmanager
def only_one(home):
    """One start of a team at a time, an architect's and a resume too: two (the operator's and the autopilot's) would stop
    each other's agents. The lock is on the team's directory itself, and the file "starting" says whose it is, for no_start."""
    with lock_directory(home) as ours:
        if not ours:
            raise Stop(UNDER_WAY)
        try:
            write(f"{home}/starting", f"{os.getpid()}\n")
            yield
        finally:
            drop(f"{home}/starting")


def is_start(pid, name):
    """Whether a process is a start, a resume or an architect of the team of that name. One that was killed leaves the file
    with its number, which may be another process's by now."""
    args, at = arguments(pid), working_directory(pid)
    if not at:  # it has gone, or is another user's
        return False
    for program, command, repo in zip(args, args[1:], args[2:]):
        if os.path.basename(program) == "autoteam" and command in ("start", "resume", "architect"):
            # A relative path is one from where the command was typed. After its checks a start stands in the repository, and from
            # there the path mostly leads nowhere.
            for place in (os.path.join(at, repo), *([] if os.path.isabs(repo) else [at])):
                with contextlib.suppress(Stop):
                    return os.path.basename(repo_root(place)) == name
    return False


@contextlib.contextmanager
def no_start(top, home):
    """For stop: end a start that is under way, and let none begin meanwhile, as it would go on launching agents behind stop's
    back. It is not waited for longer than half a minute (AUTO_TEAM_STOP_WAIT): one that is suspended, or hangs in a git hook,
    must not keep the agents from being stopped."""
    if not os.path.isdir(home):  # a start makes it first of all
        yield
        return
    most, began, told, name = int(os.environ.get("AUTO_TEAM_STOP_WAIT") or 30), None, None, os.path.basename(home)
    while True:
        late = began is not None and time.monotonic() - began >= most
        with lock_directory(home) as ours:
            if ours:
                drop(f"{home}/starting")  # one that was killed may have left it
            if ours or late:
                if not ours:
                    if told and is_start(told, name):
                        print(f"process {told} is still there after {most} s and may go on launching agents when it wakes up: end it with '{KILL} {told}', "
                              f"then run '{SELF} stop {typed(top)}' again. Stopping the agents all the same.")
                    else:
                        print(f"Another command (start, resume, architect or stop) has been working on this team for {most} s. If it is a start, it may go on launching "
                              f"agents: '{SELF} status {typed(top)}' shows those that are up. Stopping the agents all the same.")
                yield
                return
        if began is None:
            stop_pilot(name)  # if the start is the autopilot's own, it goes with it
            began = time.monotonic()
        pid = int(read(f"{home}/starting") or 0)
        if pid != told and is_start(pid, name):
            tell_to_end(pid)  # it finishes with the agent it is at, and records that it was cut short
            print("A start of this team is under way: ending it first.")
            told = pid
        time.sleep(0.2)


def kept_settings(recorded):
    """A team recorded for the repository keeps its autopilot settings and its count of cycles."""
    most = os.environ.get("AUTO_TEAM_MAX_CYCLES")
    if most and not re.fullmatch("[0-9]+", most):
        raise Stop(f"AUTO_TEAM_MAX_CYCLES takes a whole number of cycles, not '{most}'")
    return {"AUTOPLAN": os.environ.get("AUTO_TEAM_AUTOPLAN") or recorded.get("AUTOPLAN") or "1",
            "MAX_CYCLES": most or recorded.get("MAX_CYCLES") or "0", "CYCLE": recorded.get("CYCLE") or "0"}


def run_settings(team, habits, who, **more):
    """The environment auto-omp.sh is to start a run with: its habits, and whom it asks for the model of each session."""
    return environment(AUTO_OMP_REMIND=habits.card, AUTO_OMP_REMIND_EVERY=habits.every, AUTO_OMP_LOOKUPS=habits.lookups,
                       AUTO_OMP_ROUTER=f"{CALL} __route {q(team.repo)} {who} ", **more)


def start(repo, project, spec=""):
    top = repo_root(repo)
    home = f"{TEAM_HOME}/{os.path.basename(top)}"
    os.makedirs(home, exist_ok=True)
    with only_one(home):
        start_locked(top, home, project, spec)


def start_locked(top, home, project, spec):
    name = os.path.basename(top)
    # The goal and the roster are written beside the recorded ones and replace them only once nothing can refuse the
    # start any more: a refused start leaves a running team as it was.
    new, new_goal, failed = f"{home}/roster.new", f"{home}/goal.md.new", f"{home}/start-failed"
    drop(new)  # a start that was killed may have left them
    drop(new_goal)
    begun, status, why = False, 1, ""  # begun: start-failed is written, and not every agent is started

    def ended():
        drop(new)
        drop(new_goal)
        if begun:
            write(failed, f"{command}{why}this start ended with an error (status {status}) before every agent was running; what it printed is where it was run\n")
    with cleaning_up(ended):
        try:
            # Relative paths are the caller's: they are read before the checks go to the repository.
            command = start_command(top, os.path.abspath(project[1:]).replace(os.sep, "/") if project.startswith("@") else f"{home}/goal.md") + "\n"
            if project.startswith("@"):
                try:
                    given = contents(project[1:])
                except OSError:
                    raise Stop(f"cannot read {project[1:]}") from None
                create(new_goal, *given)
            else:
                write(new_goal, project + "\n")
            recorded = read_team(team_file(top)) or {}
            settings = kept_settings(recorded)
            choose_roster(spec, recorded, new)
            check_roster(new)
            if (os.environ.get("AUTO_TEAM_PREFLIGHT") or "1") != "0":
                preflight(top, new)
            os.chdir(top)
            roster, solo, before = Roster(new), run_name(top), recorded.get("ROSTER", "")
            # What a killed start or stop was at: its agent would come up beside this team.
            both = [*roster.agents]
            with contextlib.suppress(OSError):  # there is none, or it can't be read: this start does not need it
                both += Roster(before).agents
            busy = runner_at_work(RUNS_DIR, dict.fromkeys(run_name(agent_dir(top, a.id)) for a in both))
            if busy:
                raise Stop(busy)
            agents = running(top)
            if roster.value("render") and not PAGE_CHECK:  # doctor says so too, but may have been left out
                raise Stop("the roster has an @render line, and there is no page check on this system, so nothing would ever land; take the @render lines out of it")
            size = len(roster.agents)
            check_names(top, roster, agents)
            # What is stopped below doesn't count against the budget.
            if not fits(size, {f"omp:{run}" for run in (solo, *agents)}):
                raise Stop(f"not enough agent budget for a team of {size} (see '{SELF} budget')")
            if agents:
                os.makedirs(here().team_dir, exist_ok=True)  # an architect may work where no team has been yet
            with no_landing(here().team_dir) if agents else contextlib.nullcontext():
                if agents.keys() == {solo}:
                    agents = {}  # an architect's, or all that is left of a team: as a solo run
                # A solo run on the same checkout would fight the integrator: stop it (its work stays in the tree).
                if solo not in agents and is_up(solo):
                    print(f"Stopping the solo run '{solo}' (the integrator takes over its checkout and any uncommitted work).")
                    stopped = runner("stop", top, stdout=subprocess.DEVNULL).returncode
                    if stopped:
                        sys.exit(as_shell(stopped))
                # From here until every agent is started the pilot must leave this team alone: the newest goal in the main
                # checkout is still the one the run before completed (an architect's, the last cycle's integrator's), and the
                # pilot would read it as this team's and plan the next cycle over this one. start-failed holds it: line 1 is
                # the command that starts this team, and whatever ends a start early adds why. It goes when a start gets
                # through, so one that fails keeps the pilot waiting.
                with held_back():
                    patiently(os.replace, new, f"{home}/roster")
                    patiently(os.replace, new_goal, f"{home}/goal.md")
                    write(failed, command)
                    begun = True
                save_team(top, f"{home}/roster", settings)
                # This start ends an architect's part, and a wait for a plan to be fixed: what they recorded goes (the pilot
                # writes plan-failed through plan-failed.new, which would bring it back).
                for f in (*LEFT, "plan-failed", "plan-failed.new"):
                    drop(f"{home}/{f}")
                # Only now: if this start ends before all of them have stopped, the pilot waits, and the next start finds
                # those that are still up.
                if agents:
                    stop_agents(top, agents)
            up = launch(team_of(top), home)
            write(f"{home}/started", f"{int(time.time())}\n")
            with held_back():  # what ends the program in here would leave a team without its autopilot, and no reason
                drop(failed)  # every agent is started: the pilot may read this team from now on
                begun = False
                refused = settings["AUTOPLAN"] == "1" and start_pilot(name, CALL)
            if refused:
                sys.exit(refused)
            print(f"Team of {up} running on {top}. '{SELF} status {typed(top)}' to check on it, '{SELF} view {typed(top)}' to watch it.")
            if settings["AUTOPLAN"] == "1":
                print("Autopilot on: when the team finishes, it plans the next cycle and restarts the team.")
        except (Stop, OSError) as e:
            why = f"auto-team: {e}\n"
            raise
        except SystemExit as e:
            status = e.code if isinstance(e.code, int) else 1
            raise


def contents(path):
    """What is in a file, or comes through a pipe, and the file's mode."""
    with open(path, "rb") as f:
        return f.read(), mode_for_a_copy(f)


def create(path, text, mode):
    """Make a file that is not there yet, not even as a link that leads nowhere: whole, or not at all. As with cp, the
    caller's umask has a say in its mode."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with open(fd, "wb") as f:
            f.write(text)
    except BaseException:
        drop(path)
        raise


def choose_roster(spec, recorded, out):
    """Write the roster a start is to use: the file given, or one for so many coders, else the recorded one."""
    if spec.startswith("@"):
        check_roster(spec[1:])
        create(out, *contents(spec[1:]))
    elif spec:
        if not re.fullmatch("[1-9][0-9]?", spec):
            raise Stop("the third argument is a number of coders (1-99) or @roster-file")
        gen_roster(int(spec), out)
    elif os.path.isfile(recorded.get("ROSTER", "")):
        create(out, *contents(recorded["ROSTER"]))
    else:
        gen_roster(int(recorded.get("CODERS") or 3), out)


def preflight(repo, roster):
    """Stop unless the doctor's checks pass."""
    report = doctor.Report(show=False)
    doctor.checks(repo, roster, "none", report)
    if report.fails:
        print("\n".join(report.lines), file=sys.stderr)
        raise Stop(f"not starting the team: fix each FAIL above ('{SELF} doctor {typed(repo)}' runs the checks again), or set AUTO_TEAM_PREFLIGHT=0 to start anyway")
    for line in report.lines:
        if line.startswith("warn"):
            say_anyway(line)


def launch(team, home):
    """Everything an agent finds when it starts, and then the agents. Returns how many have started."""
    habits = habits_or_without(team, home)
    cap_heavy_commands()
    install_batch_guard()
    # omp settings for every agent: no subagents, no desktop notifications (nobody is at these sessions, and a team
    # would send one per turn), and compact the context above the cap.
    cap = team.roster.numbers.get("context-cap", "150000")
    write(f"{home}/omp.yml", "task:\n  maxRecursionDepth: 0\n" + "".join(f'{k}:\n  notify: "off"\n' for k in ("completion", "ask", "pty", "error"))
          + (f"compaction:\n  thresholdTokens: {cap}\n" if int(cap) else ""))
    for d in ("claims", "ready"):
        os.makedirs(f"{team.dir}/{d}", exist_ok=True)
    env_file = f"{team.repo}/.env"
    for a in team.agents[1:]:
        d = agent_dir(team.repo, a.id)
        if not os.path.isdir(d) or emptied(d):
            # -f: also one that was deleted and that git still has on record. What is in the way at that path is refused all the same.
            refused = git("worktree", "add", "-f", "-q", "--detach", d, "main", errors=None).returncode
            if refused:
                sys.exit(as_shell(refused))
            print(f"Created worktree {d}")
        if os.path.isfile(env_file) and not os.path.exists(f"{d}/.env"):
            with held_back():  # half a file would stay: the next start leaves one that is there as it is
                create(f"{d}/.env", *contents(env_file))
    write_advisors(team, home)
    project, up = read(f"{home}/goal.md"), 0
    for a in team.agents:
        write(f"{home}/{a.id}.md", goal(team, a, project))
        # Stagger the launches so a big team doesn't hit the provider all in the same second.
        if len(team.agents) > 6 and a.id != "tester":
            time.sleep(2)
        up += start_agent(team, a, home, habits)
    return up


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
    """Returns whether it has started. Without the integrator, which is the first, there is no team: nothing would land, and
    the autopilot would read the last cycle's finished goal as this team's. One of the others is only missing."""
    env = run_settings(team, habits, agent.id, AUTO_OMP_AGENTS="1", AUTO_OMP_CONFIG=f"{home}/omp.yml")
    with held_back():  # an agent that has started is said to have, and one that has not, why
        r = runner("start", agent_dir(team.repo, agent.id), f"@{home}/{agent.id}.md", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = r.stdout.decode("utf-8", "surrogateescape").rstrip("\n")
        # say_anyway: a reader that has gone must not leave the team half started.
        if r.returncode:
            refused = f"{agent.name} did not start: {said}"
            if agent.id == "tester":
                raise Stop(refused)
            say_anyway(refused)
        for line in said.split("\n"):
            if line.startswith("Started"):
                say_anyway(line)
    return not r.returncode


def stop(repo):
    top = repo_root(repo)
    name = os.path.basename(top)
    with no_start(top, f"{TEAM_HOME}/{name}"):
        team = team_of(repo, moved=True)  # the pilot and the agents in the worktrees still run
        stop_pilot(name)  # only now: until it ends, a start may switch it on
        dirs = checkouts(team)
        # As in start: what a killed one was at comes up only after this, and may not even be recorded yet.
        busy = runner_at_work(RUNS_DIR, [run_name(d) for d in dirs])
        if busy:
            print(f"{busy}. Stopping the agents all the same.")
        for d in dirs:
            runner("stop", d)
        for d in running(team.repo).values():
            if d not in dirs:
                runner("stop", d)
    home = f"{TEAM_HOME}/{name}"
    # A view that is opened meanwhile waits: its server would end with this one, whose name it has.
    with building(f"{home}/view.lock") if os.path.isdir(home) else contextlib.nullcontext():
        end_terminal("auto-team-view-" + safe(name))


def resume(repo):
    team = team_of(repo)
    name = os.path.basename(team.repo)
    home, architect = f"{TEAM_HOME}/{name}", team.settings.get("PHASE") == "architect"
    why = no_run_to_continue(team, home)
    if why:
        print(f"Nothing to resume: {why}")
        return
    check_moved(team, checkouts(team))
    with only_one(home), cleaning_up(lambda: None):  # told to end, it still finishes with the agent it is at (runner)
        resume_locked(team, name, home, architect)


def resume_locked(team, name, home, architect):
    autopilot = (team.settings.get("AUTOPLAN") or "1") == "1"
    if not architect:
        cap_heavy_commands()
        install_batch_guard()
        if autopilot:
            write(f"{home}/started", f"{int(time.time())}\n")
    # The pilot hands the architect's work over whether the autopilot is on or off.
    if architect or autopilot:
        with held_back():
            status = start_pilot(name, CALL)
        if status:
            sys.exit(status)
    dirs = checkouts(team)
    for n, d in enumerate(dirs):
        if n and len(dirs) > 6:  # as in start: not all at the provider in the same second
            time.sleep(2)
        runner("resume", d)  # one that can't be (the budget) doesn't keep the others from it


def checkouts(team):
    """Where the team's agents work. In the architect's part the roster's were never started: there is the architect's
    run in the main checkout."""
    return [team.repo] if team.settings.get("PHASE") == "architect" else [agent_dir(team.repo, a.id) for a in team.agents]


def no_run_to_continue(team, home):
    """Why there is nothing to resume, and what to do instead; "" if there is a run to continue."""
    repo = typed(team.repo)
    if team.settings.get("PHASE") == "architect":
        # Not started, held or given up: the next step is another command.
        at = read(f"{home}/architect").rstrip("\n")
        if not at:
            return f"the architect did not start. Run '{SELF} architect {repo} <brief | @brief-file>' again."
        if at == "held":
            cycle = read(f"{home}/handoff-cycle").rstrip("\n")
            return ("the architect's work passed the checks and the team waits for you. "
                    f"'{start_command(team.repo, f'{team.repo}/docs/goals/cycle-{cycle}/GOAL.md')}' starts it.")
        if at.startswith("failed:"):
            return (f"the handoff gave up ('{SELF} status {repo}' shows why). Fix that, then "
                    f"'{SELF} architect {repo} --resume' has the checks run again.")
    # A team whose start is under way or ended early has no run of its cycle to continue: what its checkouts have on
    # record is the run before (an architect's, the last cycle's), and resuming that would give the pilot a finished
    # team to plan over. The way on is the start, so the wait stays.
    elif os.path.exists(f"{home}/start-failed"):
        command = start_again(read(f"{home}/start-failed").partition("\n")[0], team.repo)
        return ("a start of this team is under way or ended before every agent was running, so there is no run of this cycle to continue. "
                f"'{command}' starts the team ('{SELF} status {repo}' shows what stopped the last start).")
    return ""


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
    if not is_up(run_name(d)):
        raise Stop(f"{a.name} isn't running")
    if os.path.exists(f"{run}.done") or os.path.exists(f"{run}.failed"):
        raise Stop(f"{a.name} has already ended")
    with contextlib.ExitStack() as held:
        if a.kind in ("gatekeeper", "integrator"):
            held.enter_context(no_landing(team.dir))
        if runner("stop", d, stdout=subprocess.DEVNULL).returncode:
            raise Stop(f"could not stop {a.name}")
    Board(team.dir).log(f"operator cancelled {a.name}")
    print(f"stopped {a.name}; its claims, branch and worktree are kept ('{SELF} retry {typed(team.repo)} {a.name}' starts it again)")


def retry(repo, who):
    team = team_of(repo)
    a = find_agent(team, who)
    d = agent_dir(team.repo, a.id)
    run = f"{RUNS_DIR}/{run_name(d)}"
    if is_up(run_name(d)) and not (os.path.exists(f"{run}.failed") or os.path.exists(f"{run}.blocked")):
        raise Stop(f"{a.name} is running; cancel it first")
    if os.path.exists(f"{run}.done"):
        raise Stop(f"{a.name} has finished its goal")
    if not os.path.exists(f"{run}.dir"):
        raise Stop(f"{a.name} was never started: {SELF} start")
    check_moved(team, [d])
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
            if not any(re.match(rf"\s*@model\s+{to}\s", line, re.A) for line in text_of(team.roster.path).split("\n")):
                raise Stop(f"the roster has no '@model {to} <provider/model>' line")
        elif to != "auto" and not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+-]+", to):
            raise Stop(f"'{to}' is neither a tier nor a <provider/model>")
        lines = [line for line in read(f).splitlines() if not line.startswith(a.id + "\t")]
        if to != "auto":
            lines.append(f"{a.id}\t{to}")
        write(f"{f}.tmp", "".join(line + "\n" for line in lines))
        patiently(os.replace, f"{f}.tmp", f)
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
        patiently(os.replace, f"{f}.tmp", f)


def advisors(repo):
    team = team_of(repo)
    write_advisors(team, f"{TEAM_HOME}/{os.path.basename(team.repo)}")
    default = "the omp 'advisor' role"
    repo = typed(team.repo)
    print(f"Advisor configs written for {len(team.agents)} agents (builder advisor model: {team.roster.advisor('builder') or default}).\n"
          f"Running agents pick them up when they restart ('{SELF} stop {repo}' then '{SELF} resume {repo}').")
