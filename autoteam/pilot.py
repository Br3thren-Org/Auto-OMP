"""The autopilot: systemd runs it for as long as a team is up. It waits until the team has finished, has the next cycle
planned and starts the team on it. For an architect it checks the finished work and starts the first team."""
import contextlib
import glob
import os
import re
import subprocess
import time

from .architect import start_architect
from .batch import enforce_cap
from .board import clear, drop, names, now, read, write
from .doctor import lint_main
from .gitrepo import Failed, Stop, git, here, install_batch_guard
from .goals import repair_goal
from .life import UNDER_WAY, runner, running
from .planner import FORMAT
from .roster import TEAM_HOME, agent_dir, load_team, read_team, settings_of, team_file
from .system import PILOT_ERRORS, PLANNER, PROGRAM, environment, lock_directory, output_of, patiently, stop_pilot
from .texts import SELF, duration, start_command, typed

RETRY = 1200  # seconds after a planning that failed
HELD_UP = "holds the autopilot up"
FAILED = "the autopilot failed: "


def pilot(name):
    p = Pilot(name)
    while not p.over:
        failing, p.failing = p.failing, False
        try:
            time.sleep(float(os.environ.get("AUTO_TEAM_PILOT_POLL") or 120))
            p.look()
        except (Exception, SystemExit) as e:
            # Else only the service's own log has it: systemd starts the autopilot again every few minutes, and 'status' shows nothing.
            with contextlib.suppress(OSError):  # a full disk: the first error is the one to end with
                p.fail(reason(e))
            raise
        if failing and not p.failing and FAILED in p.last_line():
            p.note("the autopilot works again")


def reason(error):
    if isinstance(error, (Stop, OSError)):
        return str(error)
    if isinstance(error, Failed):
        return f"{error} (git's own error is in {PILOT_ERRORS})"
    return f"{type(error).__name__}: {error}"


class Pilot:
    def __init__(self, name):
        self.name, self.home = name, f"{TEAM_HOME}/{name}"
        self.over = False
        self.idle = 0  # passes since the integrator finished and the board was empty
        self.capped = None  # of which start of the team it has said that MAX_CYCLES is reached
        # Whether it has said that a start by hand holds it up (or the pilot before this one has, and nothing since), and since
        # when one does.
        last = self.last_line()
        self.said = HELD_UP in last
        self.held_since = time.monotonic() if self.said else None
        self.failing = FAILED in last  # whether the pass before failed, also one of the pilot's before this one

    # ---- what every pass begins with ----
    def look(self):
        """One pass. Nothing is kept from the one before but what __init__ names: the operator may have started, stopped or
        moved the team since."""
        if not os.path.isfile(team_file(self.name)):
            raise Stop(f"no team recorded for {self.name}")
        if self.held_since is not None:
            with self.if_alone():  # only to see whether it is over: this pass may not ask again
                pass
        # Before anything is read of the team: a start by hand that gets through later makes it another one.
        self.started = self.state("started")
        repo = settings_of(self.name)["REPO"]
        os.chdir(repo)
        here.cache_clear()
        self.team = load_team(repo)
        if self.architects_part():
            self.architect()
        elif not self.not_needed():
            install_batch_guard()
            # A start of the team that is under way, or one that ended before every agent was running (the pilot's own or the
            # operator's): nothing here is a team to read yet. Wait for a start that gets through.
            if os.path.exists(f"{self.home}/start-failed"):
                self.cut_off()
            elif os.path.exists(f"{self.home}/plan-failed"):
                self.wait_for_plan()
            else:
                enforce_cap(self.team, self.note)
                busy = self.finished()
                if busy is not None:
                    self.next_cycle(busy)
        if self.not_needed():
            with self.if_alone() as ours:
                if ours and self.not_needed():
                    # For good: a unit that only exits is started again by systemd every few minutes.
                    stop_pilot(self.name)
                    self.over = True

    def not_needed(self):
        """With the autopilot off, the pilot is only here for the handoff. As it is recorded now: a start by hand may have
        switched the autopilot on since this pass began, and counts on this pilot."""
        return (self.recorded().get("AUTOPLAN") or "1") != "1" and (self.state("architect") == "held" or not self.architect_recorded())

    def cut_off(self):
        """A start that is under way has written its command and holds the lock. One that was killed (the machine went down) has
        left nobody to say why it ended. 'status' sees that by itself from the command, but when the power is cut not even that
        may be left."""
        failed = f"{self.home}/start-failed"
        if "\n" not in read(failed).rstrip("\n"):
            with self.if_alone() as ours:
                command = read(failed).rstrip("\n")
                if ours and "\n" not in command:
                    self.replace(failed, f"{command or start_command(self.team.repo, f'{self.home}/goal.md')}\nthis start was killed before every agent was running\n")

    def recorded(self):
        return read_team(team_file(self.name)) or {}

    def state(self, name):
        return read(f"{self.home}/{name}").rstrip("\n")

    def log(self, text):
        write(f"{self.home}/pilot.log", text + "\n", "a")

    def for_a_program(self):
        """The log, opened for a program that adds to it. For each one anew: on Windows a program writes from the end that the file had
        when it was opened, over all that has been noted since."""
        return open(f"{self.home}/pilot.log", "ab")

    def note(self, text):
        self.log(f"[{now()}] {text}")

    def last_line(self):
        return read(f"{self.home}/pilot.log").rstrip("\n").rpartition("\n")[2]

    def fail(self, why):
        """Say why the autopilot can't do its work, unless the log ends on that already. 'status' shows it as a problem ("failed")
        for as long as it is the last line."""
        self.failing, line = True, FAILED + " ".join(why.split())
        if not self.last_line().endswith(f"] {line}"):
            self.note(line)

    def replace(self, path, text):
        write(f"{path}.new", text)
        patiently(os.replace, f"{path}.new", path)

    def architects_part(self):
        """Whether this pass is about an architect's work, and not about a team."""
        return self.team.settings.get("PHASE") == "architect"

    def architect_recorded(self):
        return self.recorded().get("PHASE") == "architect"

    # ---- what is done by hand meanwhile ----
    @contextlib.contextmanager
    def if_alone(self):
        """For what must not happen beside a start, resume or architect by hand: yields False if one is under way, and the pass is to
        end then; else none begins meanwhile. What the pilot has read before may be another team's now: ask by_hand() first.
        Not for long, as such a command is refused as long as the pilot has this lock, and never around the pilot's own start."""
        with lock_directory(self.home) as ours:
            self.held_up(not ours)
            yield ours

    @contextlib.contextmanager
    def alone(self):
        """The same where ending the pass would lose something (a plan, the checks): one that is under way is waited for."""
        while True:
            with self.if_alone() as ours:
                if ours:
                    yield
                    return
            time.sleep(1)

    def held_up(self, held):
        """A command by hand can hang (Ctrl-Z, a hook, systemd), and nothing is planned or started until it ends. After some
        minutes that is said, once, and when it is over too. 'status' takes a log that ends on a line with "failed" for a problem."""
        if held:
            if self.held_since is None:
                self.held_since = time.monotonic()
            seconds = time.monotonic() - self.held_since
            if not self.said and seconds >= float(os.environ.get("AUTO_TEAM_PILOT_HELD") or 300):
                self.said = True
                self.note(f"a start, resume or architect by hand, under way for {duration(int(seconds / 60))}, {HELD_UP}: if it hangs, end it and run it again "
                          "(nothing is planned or started until it has got through or failed)")
            return
        if self.said:
            self.note("the start, resume or architect by hand that held the autopilot up has ended")
        self.said, self.held_since = False, None

    def by_hand(self):
        """Whether somebody has started the team, or an architect, since this pass began: a start got through ('started' is
        another), or it ended early ('start-failed'); an architect's part has begun, or the one that the pilot was at is over.
        It has the last word: a start of the pilot's would stop all of that team."""
        taken = self.state("architect") != "checking" if self.architects_part() else self.architect_recorded()
        return taken or os.path.exists(f"{self.home}/start-failed") or self.state("started") != self.started

    # ---- the team ----
    def start_team(self, goal):
        """The pilot's own start of the team. Returns whether it has started. If not, start-failed makes the pilot wait for the
        operator: 'start' writes it for the time it runs and leaves it when it ends early, and here it gets the command and
        start's last lines as the reason, also when 'start' refused before it wrote anything."""
        repo = self.team.repo
        command = start_command(repo, goal)
        while True:
            status, out = output_of([*PROGRAM, "start", repo, f"@{goal}", f"@{self.team.roster.path}"], stderr=subprocess.STDOUT,
                                    env=environment(AUTO_TEAM_PREFLIGHT="0"))
            said = out.decode("utf-8", "surrogateescape").rstrip("\n")
            self.log(said)
            if not status:
                return True
            lines = said.split("\n")
            with self.alone():
                if lines[-1] == f"auto-team: {UNDER_WAY}":
                    # Refused because of a start or an architect by hand, which has ended by now. How?
                    if self.by_hand():
                        self.note("the team was started by hand at the same moment; leaving it as it is now")
                        return False
                    # It was refused itself, and has left everything as it was.
                    self.note("the other start has ended without starting anything; starting the team again")
                    continue
                failed = self.state("start-failed").partition("\n")[0]
                theirs, architect = failed not in ("", command), self.architect_recorded()
                if theirs or architect and not failed and self.by_hand():
                    self.note("the team, or an architect, was started by hand meanwhile; leaving it as it is now")
                elif self.state("started") != self.started:
                    # Its own start may end with an error after that: systemd refused the autopilot's unit.
                    self.note("every agent has been started, by this start (its error is above) or by one by hand; leaving the team as it is now")
                elif failed or not architect:
                    self.replace(f"{self.home}/start-failed", "\n".join([command, *lines[-5:], f"(all that this start printed is in {self.home}/pilot.log)"]) + "\n")
                    # 'status' and the view show this from start-failed. The line does not say "failed": they take a log that ends on
                    # that word for a problem, and it would still end on it after the operator's start.
                    self.note(f"the team did not start (above); nothing more is planned or started until that is fixed and you run '{command}'")
                else:
                    # Refused before it recorded anything: this is still the architect's part, and 'status' shows it from there.
                    write(f"{self.home}/architect", f"failed: could not start the team: {lines[-1]}\n")
                    self.note(f"the checks pass but the team did not start (above); nothing is running. Fix that, then {self.again()} has it started again "
                              f"(or start it yourself: '{command}')")
            return False

    def count_cycle(self):
        f = team_file(self.name)
        self.replace(f, re.sub("^CYCLE=.*", f"CYCLE={self.cycle() + 1}", read(f), flags=re.M))

    def cycle(self):
        return int(self.team.settings.get("CYCLE") or 0)

    def lint(self):
        """What a plain doctor fails in the backlog on main, no more and no less: (whether it passes, the lines)."""
        return lint_main(self.team.roster)

    def refused_plan(self, goal, lines):
        """What plan-failed says of it."""
        return "\n".join([goal, *(l for l in lines if l.startswith("FAIL"))]) + "\n"

    def wait_for_plan(self):
        """A plan the team's tools would misread: wait until a plain doctor passes the backlog on main, then start on it.
        Planning again would take the next cycle number and leave this one behind."""
        goal = self.state("plan-failed").partition("\n")[0]
        passes, lines = self.lint()
        refused = self.refused_plan(goal, lines)
        if not passes and read(f"{self.home}/plan-failed") == refused:
            return
        with self.if_alone() as ours:
            if not ours or self.by_hand():
                return
            if not passes:
                self.replace(f"{self.home}/plan-failed", refused)
                return
            drop(f"{self.home}/plan-failed")
            self.count_cycle()
            self.note(f"the backlog beside {goal} passes now; starting the team")
        self.start_team(goal)

    # ---- has it finished? ----
    def finished(self):
        """The agents that are still active although there is nothing left to do, mostly none; None if the team has not finished."""
        # Give a fresh team time to open its new sessions before reading their state.
        if time.time() - int(self.state("started") or 0) <= int(os.environ.get("AUTO_TEAM_PILOT_SETTLE") or 600):
            self.idle = 0
            return None
        if goal_state(self.team.repo) != "complete":
            self.idle = 0
            return None
        busy = [a.id for a in self.team.agents[1:] if goal_state(agent_dir(self.team.repo, a.id)) == "active"]
        if busy:
            # An agent can keep its goal open with nothing left to do (e.g. waiting on a tester-only item). Once the integrator
            # is done and the board has stayed empty for 10 minutes, hand over.
            self.idle = 0 if board_busy(self.team.dir) else self.idle + 1
            if self.idle < 5:
                return None
        most = self.team.settings.get("MAX_CYCLES") or "0"
        if not re.fullmatch("[0-9]+", most):  # recorded by an older version, which took anything. It stays, as at the last cycle
            self.fail(f"the team has finished, and its recorded AUTO_TEAM_MAX_CYCLES is no whole number: '{most}'. No cycle is planned until "
                      "you start the team with a number")
            return None
        most = int(most)
        if not most or self.cycle() < most:
            return busy
        # At the last cycle it stays: systemd would start it again, to say all of this again, every few minutes.
        if self.capped != self.started:
            self.name_active(busy)
            self.note(f"team finished; reached AUTO_TEAM_MAX_CYCLES={most}, not planning more")
            self.capped = self.started
        return None

    def name_active(self, busy):
        if busy:
            self.note(f"integrator finished and the board has been empty for 10 minutes; still-active agents: {' '.join(busy)}")

    # ---- the handover ----
    def next_cycle(self, busy):
        repo, n = self.team.repo, self.cycle() + 1
        dirs = [agent_dir(repo, a.id) for a in self.team.agents]
        with self.if_alone() as ours:
            if not ours or self.by_hand():  # the finished team was the one before
                return
            self.idle = 0
            self.name_active(busy)
            self.note(f"team finished its goal; stopping it and planning cycle {n}")
            for d in [*dirs, *(d for d in running(repo).values() if d not in dirs)]:
                with self.for_a_program() as log:
                    runner("stop", d, stdout=log, stderr=log)
            self.archive_board()
            self.back_to_main(dirs)
        with self.for_a_program() as log:
            status, out = output_of([*PLANNER, repo, "omp", f"{self.home}/goal.md"], stderr=log)
        goal = out.decode("utf-8", "surrogateescape").rstrip("\n")
        if status not in (0, FORMAT):
            self.no_plan(n)
            return
        # Still out of the planner's format after its one repair? Only what a plain doctor fails holds the team back: an idle
        # team costs more than a cycle worked from loosely written lines.
        passes, lines = self.lint() if status == FORMAT else (True, [])
        with self.alone():
            # Planning takes many minutes, and a start by hand meanwhile has the last word.
            if self.by_hand():
                self.note(f"the team was started by hand while cycle {n} was planned; leaving it as it is now. It keeps its goal, and {goal} is not used; "
                          f"but the planned backlog is on main, and the team takes its items from there: {os.path.dirname(goal)}/BACKLOG.md")
                return
            if not passes:
                self.replace(f"{self.home}/plan-failed", self.refused_plan(goal, lines))
                self.note(f"after one repair the team's tools would still misread the backlog beside {goal}; the team starts when the backlog on main passes "
                          f"('{SELF} doctor {typed(repo)}' shows the lines to fix)")
                return
            if status == FORMAT:
                loose = next((re.sub(r"\): the team reads.*", ")", l.removeprefix("warn backlog format: ")) for l in lines if "not in the planner's format" in l),
                             "some lines are not in the planner's format")
                self.note(f"after one repair {loose} in the backlog beside {goal}; the team reads what it can, so it starts on this plan "
                          "(to tidy the lines, see their FAIL lines above in this log)")
            self.count_cycle()
            self.note(f"planned cycle {n}: {goal}; restarting the team")
        # Without the checks: a remote that is down for a minute must not end an unattended run.
        self.start_team(goal)

    def no_plan(self, n):
        # None of these lines but the first says "failed": 'status' takes a log that ends on that word for a problem.
        with self.alone():
            if self.by_hand():
                self.note(f"no plan for cycle {n} has come of it (above), and the team was started by hand meanwhile; leaving it as it is now")
                return
            self.note("planning failed (see above); retrying in about 20 minutes")
            self.started = str(int(time.time()))
            write(f"{self.home}/started", self.started + "\n")
        time.sleep(RETRY)
        with self.alone():
            if self.by_hand():
                self.note("the team was started by hand meanwhile; leaving it as it is now")

    def archive_board(self):
        """The old cycle's claims, queue, reviews, rejections, pictures and inboxes make way."""
        t = self.team.dir
        old = f"{t}/archive/{time.strftime('%Y%m%d-%H%M%S')}"
        for d in (old, f"{t}/claims", f"{t}/ready"):
            os.makedirs(d, exist_ok=True)
        for path in [*(f"{t}/{n}" for n in ("claims", "ready", "reviewing", "rejects", "shots")), *glob.glob(f"{glob.escape(t)}/inbox-*.md")]:
            # What cannot go there is no reason to plan nothing.
            if os.path.exists(path):
                try:
                    patiently(os.rename, path, f"{old}/{os.path.basename(path)}")
                except OSError as e:
                    self.log(f"auto-team: {e}")
        # The page check's pictures are large: of the archives that have some, the three newest keep them. (A handover made
        # again after a failed planning archives none, and must not push out the last.)
        for shots in sorted(filter(os.path.isdir, glob.glob(f"{glob.escape(t)}/archive/*/shots")))[:-3]:
            shots = shots.replace(os.sep, "/")
            # What cannot be deleted (a command that ran as root made it) is no reason to plan nothing.
            left = clear(shots)
            if left:
                self.log("\n".join(left))
                self.note(f"could not delete all of the page check's old pictures in {shots} (the reason is above); delete that directory by hand. The handover goes on")
        for d in ("claims", "ready"):
            os.makedirs(f"{t}/{d}", exist_ok=True)

    def back_to_main(self, dirs):
        for d in dirs:
            if not git("-C", d, "status", "--porcelain", "--untracked-files=no", errors=None).stdout:
                def head():
                    return git("-C", d, "rev-parse", "HEAD").stdout.strip()
                before = head()
                # Refused, as somebody has just saved a file that main changes too? Then all stays as it is. Its status doesn't tell: a hook's takes its
                # place. Nor does `main`, which may be a tag as well, or have moved since.
                if self.git_complains(d, "switch", "-q", *([] if d == dirs[0] else ["--detach"]), "main") and head() != before:
                    named = paths(d, "diff", "--name-status", "--no-renames", before, "HEAD", "--")
                    self.replace_the_rest(d, dict(zip(named[1::2], named[::2])))
            elif d == dirs[0]:
                self.note("main checkout has uncommitted changes; the next integrator will pick them up")
            else:
                self.note(f"{d} has uncommitted changes; left as is")

    def git_complains(self, d, *args, **options):
        """Run git. Whether it has said something, which is in the log then. Its status is 0 also if it could not replace a file."""
        with self.for_a_program() as log:
            before = os.fstat(log.fileno()).st_size
            git("-C", d, *args, errors=log, **options)
            return os.fstat(log.fileno()).st_size > before

    def replace_the_rest(self, d, switched):
        """After git has complained at the switch to main: what it could not replace or remove, as Windows lets it do neither with a file that somebody
        has open. An old file would look like a change of the next agent's, who may commit it. Only these files are touched, and each only until it
        is done: somebody may be writing others. switched: the files that the switch has changed, or should have, each with git's letter for how: D if main no longer has it."""
        def changed():
            return paths(d, "diff", "--name-only", "--no-renames", "--ignore-submodules", "HEAD", "--")
        old = [f for f in changed() if f in switched]
        gone = {f for f, how in switched.items() if how == "D"}
        # Not each that is there: main may have it in other capitals, or a directory of its name.
        left = [f for f in paths(d, "ls-files", "--others") if f in gone] if any(os.path.lexists(f"{d}/{f}") for f in gone) else []
        for _ in range(5):
            if not old and not left:
                return
            time.sleep(1)
            left = [f for f in left if not removed(f"{d}/{f}")]
            # Without the project's hooks: what they say is no complaint of git's. If it has none, all are main's, however they look (line ends).
            if old and self.git_complains(d, "-c", "core.hooksPath=/dev/null", "--literal-pathspecs", "checkout", "-q", "HEAD", "--pathspec-from-file=-",
                                          "--pathspec-file-nul", input="\0".join(old).encode("utf-8", "surrogateescape")):
                still = changed()
                old = [f for f in old if f in still]
            else:
                old = []
        if old or left:
            todo = ([f"'git -C {typed(d)} --literal-pathspecs checkout HEAD -- {some(old)}'{more(old)}"] * bool(old)
                    + [f"remove {some(left)}{more(left)}, which main no longer has"] * bool(left))
            self.note(f"git could not replace or remove files in {d} (its own words are above), so the next agent there finds old ones: end the program that has "
                      f"them open, or see whose their directory is, then {' and '.join(todo)}")

    # ---- the architect's part ----
    def again(self):
        return f"'{SELF} architect {typed(self.team.repo)} --resume'"

    def architect(self):
        """Once the architect's goal is complete, run the handoff's checks and act on what they say. Each outcome is logged with
        what the operator runs next, and 'status' shows it."""
        repo, at = self.team.repo, f"{self.home}/architect"
        # A start that is under way, or ended before it recorded the team: as with a team, wait for one that gets through.
        if os.path.exists(f"{self.home}/start-failed"):
            self.cut_off()
            return
        was, since = self.state("architect"), self.state("handoff-since")
        # Nothing yet: 'architect' is still starting it. held, failed: the operator's move.
        if was in ("", "held") or was.startswith("failed:"):
            return
        with self.for_a_program() as log:
            if goal_state(repo, since or "0", stderr=log) != "complete":
                return
        with self.if_alone() as ours:
            if not ours or (self.state("architect"), self.state("handoff-since")) != (was, since):
                return  # a start or a new architect by hand: that goal is not its own
            write(at, "checking\n")
            self.note(f"the architect's goal is complete; running the checks ('{SELF} doctor {typed(repo)} --handoff')")
        status, out = output_of([*PROGRAM, "doctor", repo, f"@{self.team.roster.path}", "--handoff"], stderr=subprocess.STDOUT)
        said = out.decode("utf-8", "surrogateescape").rstrip("\n")
        with self.alone():
            # The checks can take minutes: a start, a stop or a new architect by hand meanwhile has the last word.
            if self.by_hand():
                self.note("the handoff was taken over by hand while the checks ran; leaving it as it is now")
                return
            self.log(said)
            if status:
                self.send_back(at, said)
                return
            # Its session stays open after the goal, in the checkout the integrator starts in.
            with self.for_a_program() as log:
                runner("stop", repo, stdout=subprocess.DEVNULL, stderr=log)
            goal = f"{repo}/docs/goals/cycle-{self.state('handoff-cycle')}/GOAL.md"
            if self.team.settings.get("HOLD") == "1":
                write(at, "held\n")
                self.note(f"the checks pass (above); the team waits for you, as --hold asked: '{start_command(repo, goal)}' starts it")
                return
        if self.start_team(goal):
            self.note(f"the checks pass; started the team on {goal}")

    def send_back(self, at, said):
        """The checks do not pass: the architect gets what they printed, as often as the roster allows."""
        fails = [re.sub("^FAIL *", "", l) for l in said.split("\n") if l.startswith("FAIL")]
        if not fails:
            write(at, f"failed: the checks could not be run: {said.rpartition(chr(10))[2]}\n")
            self.note(f"the checks could not be run (above); nothing started. Fix that, then {self.again()} runs them again")
            return
        had, most = int(self.state("handoff-repairs") or 0), self.team.roster.number("handoff-repairs", 2)
        if had >= most:
            # One line for 'status': the first FAIL, and before it which checks fail when there are more.
            why = fails[0]
            if len(fails) > 1:
                why = f"{len(fails)} FAIL lines ({', '.join(dict.fromkeys(f.partition(':')[0] for f in fails))}); the first: {why}"
            write(at, f"failed: {why}\n")
            self.note(f"the checks do not pass (above) and no repair is left; nothing started. Fix what the architect could not, then {self.again()} runs the checks "
                      "again and sends the architect back once more")
            return
        # The repair that --resume grants beyond the roster's number is shown as the last one.
        nth, of = max(had + 1, 1), max(most, 1)
        self.replace(f"{self.home}/repair.md", repair_goal(self.team, self.home, nth, of, said))
        started, why = start_architect(self.team, self.home, f"{self.home}/repair.md")
        if started:
            write(f"{self.home}/handoff-repairs", f"{had + 1}\n")
            write(at, f"repair {nth} of {of}\n")
            self.note(f"the checks did not pass (above); sent the architect back with them (repair {nth} of {of})")
        else:
            self.log(why)
            write(at, f"failed: could not start the architect again: {why.rpartition(chr(10))[2]}\n")
            self.note(f"the checks did not pass and the architect did not start again (above); nothing is running. Fix that, then {self.again()} sends it back")


def paths(d, *args):
    """The paths that git names in a checkout, when it is asked with -z as well."""
    at = args.index("--") if "--" in args else len(args)
    return git("-C", d, *args[:at], "-z", *args[at:]).stdout.split("\0")[:-1]


def some(files):
    """The first of them, for a shell."""
    return " ".join(map(typed, files[:5]))


def more(files):
    """How many some() leaves out. Not in it: a shell can't read that."""
    return f" (and {len(files) - 5} more)" * (len(files) > 5)


def removed(file):
    """Remove it, if that goes at once. Whether it is gone."""
    with contextlib.suppress(OSError):
        os.remove(file)
    return not os.path.lexists(file)


def goal_state(directory, *since, stderr=None):
    return runner("goal-state", directory, *since, stdout=subprocess.PIPE, stderr=stderr).stdout.decode().rstrip()


def board_busy(team_dir):
    """Is anything left on the board: claims, queued items, fresh review locks or unread inbox messages?"""
    if any(names(f"{team_dir}/{d}") for d in ("claims", "ready")):
        return True
    fresh, board = time.time() - 120 * 60, glob.escape(team_dir)
    for f in glob.glob(f"{board}/reviewing/*/") + glob.glob(f"{board}/inbox-*.md"):
        with contextlib.suppress(FileNotFoundError):  # an agent has just taken it away
            if os.path.getmtime(f) > fresh if os.path.isdir(f) else os.path.getsize(f):
                return True
    return False
