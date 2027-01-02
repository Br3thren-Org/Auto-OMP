"""The autopilot, the architect and 'stop' when several of them act at once, and when they are told to end; and the batch cap's hook."""
import contextlib
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402  (not its classes by name: their tests would run here too)
from harness import ROOT, WINDOWS, Pipe, alive, asks, free, full, held, in_bash, linux, suspend, tell  # noqa: E402
sys.path.insert(0, ROOT)
from autoteam import pilot as program  # noqa: E402
from autoteam.system import KILL  # noqa: E402
from autoteam.texts import typed  # noqa: E402
from test_handoff import GOOD, PLAN, ROSTER, WRITE, Env, end  # noqa: E402

AGENTS = "", "-coder1", "-coder2", "-keeper"


@contextlib.contextmanager
def stuck(*paths):
    """Files of one directory that git can neither replace nor remove: on Windows a program has them open, on Linux the directory is not ours to
    change. Yields what lets them go."""
    there = os.path.dirname(paths[0])
    held = [open(p) for p in paths] if WINDOWS else os.chmod(there, 0o555)

    def let_go():
        if WINDOWS:
            for f in held:
                f.close()
        else:
            os.chmod(there, 0o755)
    try:
        yield let_go
    finally:
        let_go()


class BackToMain(unittest.TestCase):
    """What becomes of a checkout when its team's cycle is over: the next agent there begins with main's files."""

    def checkouts(self, e, old, new):
        """An agent's checkout at main as <old> has made it, and main as <new> has: (the autopilot, the checkout)."""
        d = f"{e.repo}-coder1"
        e.git_repo()
        e.sh("bash", "-ec", f'git switch -q main; {old}; git commit -qm old; git worktree add -q -b team/x "{d}" main; {new}; git commit -qm new; git switch -q -f team/batch')
        pilot = program.Pilot("app")
        pilot.home = e.tmp
        return pilot, d

    def back(self, pilot, e, d, slept=lambda n: None, looked=lambda: None, switched=lambda: None, at="main"):
        """(how often it waited, what it has asked of git). looked: what happens between the look at the checkout and its switch, which ends at <at>;
        switched: what happens right after."""
        waits, asked, git = [], [], program.git

        def ask(*args, **options):
            asked.append(args)
            if args[1:3] != (d, "switch"):
                return git(*args, **options)
            looked()
            r = git(*args, **options)
            switched()
            return r

        def sleep(_):
            waits.append(1)
            slept(len(waits))
        # Only the program's own sleep: subprocess waits with the same one for a child that is slow to end.
        with mock.patch.object(program, "time", mock.Mock(wraps=time, sleep=sleep)), mock.patch.object(program, "git", ask):
            pilot.back_to_main([e.repo, d])
        self.assertEqual(e.sh("git", "rev-parse", "HEAD", cwd=d).stdout, e.sh("git", "rev-parse", at).stdout)
        return len(waits), asked

    def test_a_checkout_that_only_looks_changed_is_left_alone(self):
        sub = "git -C {} -c user.name=t -c user.email=t@e commit -q --allow-empty -m x; git update-index --add --cacheinfo 160000,$(git -C {} rev-parse HEAD),sub"
        for what, old, new in (("a file with CRLF that is to have LF", "git config core.autocrlf false; echo 1 >a; git add a", r"printf 'x\r\n' >f; git add f; git commit -qm f; echo '* text' >.gitattributes; git add .gitattributes"),
                               ("a submodule", f"git init -q sub; {sub.format('sub', 'sub')}", sub.format("sub", "sub"))):
            with self.subTest(what), Env() as e:
                pilot, d = self.checkouts(e, old, new)
                if what == "a submodule":
                    e.sh("bash", "-ec", f'rmdir "{d}/sub"; git clone -q sub "{d}/sub"; git -C "{d}/sub" reset -q --hard HEAD~')
                self.assertEqual(e.sh("git", "status", "--porcelain", cwd=d).stdout, "")
                waits, asked = self.back(pilot, e, d)
                self.assertRegex(e.sh("git", "status", "--porcelain", cwd=d).stdout, r"^ M (f|sub)\n$")
                self.assertEqual((waits, [a for a in asked if "checkout" in a], e.read(e.tmp, "pilot.log")), (0, [], ""))

    def test_files_that_git_could_not_replace_or_remove(self):
        """It tries again with these alone: what somebody writes elsewhere meanwhile stays, and so does a file that main never had."""
        for free in 3, 5, None:  # the last try, and none
            with self.subTest(free), Env() as e:
                pilot, d = self.checkouts(e, 'mkdir s; for f in f "[ab]" gone a; do echo 1 >"s/$f"; done; echo 1 >other; git add .',
                                          'echo 2 >s/f; echo 2 >"s/[ab]"; echo 2 >other; git rm -q s/gone; git add .')
                e.sh("bash", "-ec", "echo mine >s/own", cwd=d)
                with stuck(*(f"{d}/s/{f}" for f in ("f", "[ab]", "gone"))) as let_go:
                    def slept(n):
                        if n == 1:
                            for f in "s/a", "other":
                                with open(f"{d}/{f}", "w") as out:
                                    out.write("mine\n")
                        if n == free:
                            let_go()
                    waits, _ = self.back(pilot, e, d, slept)
                self.assertEqual(waits, free or 5)
                self.assertEqual([e.read(d, f) for f in ("s/a", "other", "s/own")], ["mine\n"] * 3)
                self.assertEqual([e.read(d, f) for f in ("s/f", "s/[ab]", "s/gone")], ["2\n", "2\n", ""] if free else ["1\n"] * 3)
                said = e.read(e.tmp, "pilot.log")
                self.assertIn("unable to unlink", said)  # git's own words
                if free:
                    self.assertNotIn("could not", said)
                else:
                    self.assertRegex(said.splitlines()[-1], rf"git could not replace or remove files in {re.escape(d)} \(.* above\).* -- {re.escape(typed('s/[ab]'))} s/f' and remove s/gone, ")

    def save(self, file):
        with open(file, "w") as f:
            f.write("mine\n")

    def test_an_edit_saved_just_before_a_switch_that_git_then_refuses(self):
        with Env() as e:
            pilot, d = self.checkouts(e, "echo 1 >f; echo 1 >gone; git add .", "echo 2 >f; git rm -q gone; git add .")
            waits, asked = self.back(pilot, e, d, looked=lambda: self.save(f"{d}/f"), at="team/x")
            self.assertEqual((e.read(d, "f"), e.read(d, "gone")), ("mine\n", "1\n"))
            self.assertEqual((waits, [a for a in asked if "checkout" in a]), (0, []))
            said = e.read(e.tmp, "pilot.log")
            self.assertIn("would be overwritten by checkout", said)  # git's own words
            self.assertNotIn("could not", said)

    def test_an_edit_saved_just_before_a_switch_that_leaves_another_file(self):
        for hook in "", "exit 1":  # of the project's: its status becomes the switch's, which has gone through all the same
            with self.subTest(hook), Env() as e:
                pilot, d = self.checkouts(e, "mkdir s; echo 1 >s/f; echo 1 >other; git add .", "echo 2 >s/f; git add .")
                if hook:
                    file = f"{e.repo}/.git/hooks/post-checkout"
                    os.makedirs(os.path.dirname(file), exist_ok=True)
                    with open(file, "w", newline="\n") as f:
                        f.write(f"#!/bin/sh\n{hook}\n")
                    os.chmod(file, 0o755)
                with stuck(f"{d}/s/f") as let_go:
                    waits, _ = self.back(pilot, e, d, lambda n: let_go(), lambda: self.save(f"{d}/other"))
                self.assertEqual((waits, e.read(d, "s/f"), e.read(d, "other")), (1, "2\n", "mine\n"))

    def test_a_switch_that_went_through_is_no_refusal_whatever_main_is_called_or_does(self):
        """A tag of that name, which git takes for main wherever it can; and a main that moves just before the switch, or just after."""
        for what in "a tag", "before", "after":
            with self.subTest(what), Env() as e:
                pilot, d = self.checkouts(e, "mkdir s; echo 1 >s/f; echo 1 >s/g; git add .", "echo 2 >s/f; git add .")
                e.sh("bash", "-ec", "git switch -q -c next main; echo 3 >s/g; git commit -qam next; git switch -q team/batch; " + "git tag main team/x" * (what == "a tag"))

                def moves():
                    e.sh("git", "update-ref", "refs/heads/main", "next")
                with stuck(f"{d}/s/f", f"{d}/s/g") as let_go:
                    waits, _ = self.back(pilot, e, d, lambda n: let_go(), at="main~" if what == "after" else "refs/heads/main",
                                         **{"before": {"looked": moves}, "after": {"switched": moves}}.get(what, {}))
                self.assertEqual((waits, e.read(d, "s/f"), e.read(d, "s/g")), (1, "2\n", "3\n" if what == "before" else "1\n"))

    def test_the_command_for_more_files_than_it_names_can_be_run(self):
        with Env() as e:
            pilot, d = self.checkouts(e, "mkdir s; for n in {1..8}; do echo 1 >s/$n; done; git add .", "for n in {1..8}; do echo 2 >s/$n; done; git add .")
            with stuck(*(f"{d}/s/{n}" for n in range(1, 9))):
                self.back(pilot, e, d)
            command = re.search(r"then '(git .*)' \(and 3 more\)$", e.read(e.tmp, "pilot.log").rstrip("\n"))
            self.assertTrue(command, e.read(e.tmp, "pilot.log"))
            e.sh("bash", "-c", command[1])
            self.assertEqual([e.read(d, f"s/{n}") for n in range(1, 9)], ["2\n"] * 5 + ["1\n"] * 3)


class Pilot(test_handoff.Case):
    def home(self, e, *name):
        return "/".join((e.home, ".omp/auto-team/app", *name))

    def up(self, e):
        return [a for a in (*AGENTS, "-new") if not e.tmux("auto-omp-app" + a, "has-session", check=False).returncode]

    def wrap(self, e, name, text):
        return e.wrap(name, text)

    def hold(self, e, name, when):
        """The same: when it is called with arguments like <when> it makes the file "at" and waits for the file "go"."""
        return e.wrap(name, f'case "$*" in {when}) : >{e.tmp}/at; until [[ -e {e.tmp}/go || ! -d {e.tmp} ]]; do sleep 0.05; done ;; esac')

    def held(self, e):
        try:
            e.until(lambda: os.path.exists(e.tmp + "/at"), 90, "the program to get there")
        except AssertionError as x:
            raise AssertionError(f"{x}; the log of the autopilot: {self.log(e)}; {e.read(self.home(e), 'pilot-errors.log')}; {e.read(e.tmp, 'schtasks')}") from None

    def go(self, e):
        open(e.tmp + "/go", "w").close()

    def begin(self, e, *args, cwd=None, apart=False, **env):
        p = e.begin(*args, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=apart)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def a_team(self, e, items=("c1-001 (core, S, P0): Only — it does what the only item says",)):
        e.git_repo(items)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def finish(self, e):
        """What the pilot reads of a team that has completed its goal, of agents that do nothing (FAKE_OMP_IDLE)."""
        for a in AGENTS:
            d = e.sessions(e.repo + a)
            os.makedirs(d, exist_ok=True)
            with open(d + "/s.jsonl", "w") as f:
                f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"complete"}}}\n')
        with open(self.home(e, "started"), "w") as f:
            f.write("0")
        with open(e.home + "/next-backlog", "w") as f:
            f.write(GOOD)

    ON = dict(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.3", FAKE_OMP_IDLE="1", FAKE_OMP_PLAN=PLAN)

    def test_a_planner_told_to_end_leaves_no_agent(self):
        with Env(FAKE_OMP_PLAN='{ cat /proc/$$/winpid 2>/dev/null || echo $$; } >"$HOME/planner"; sleep 300; true') as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p = subprocess.Popen([*e.planner, e.repo, "omp"], env=e.env, **quiet)
            e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
            tell(p)
            self.assertIn(p.wait(30), (143, -signal.SIGTERM))
            e.until(lambda: not alive(e.read(e.home, "planner").strip()), 15, "the planner to end")

    def test_the_pilot_knows_its_own_start_in_a_path_with_blanks(self):
        """What start records and what the pilot has run are compared. The command can be run as it stands there."""
        with Env(**self.ON) as e:
            e.repo = f"{e.home}/my app"
            os.mkdir(e.repo)
            e.repo = full(e.repo)
            home = f"{e.home}/.omp/auto-team/my app"
            with mock.patch.object(self, "home", lambda e, *name: "/".join((home, *name))):
                self.a_team(e)
                self.finish(e)
                p = e.begin("__pilot", "my app", env={"AUTO_TEAM_PILOT_SETTLE": "600", "AUTO_OMP_MODEL": "x"}, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                e.pilots.append(p)
                e.until(lambda: "nothing more is planned or started" in e.read(home, "pilot.log"), 120, "its start to fail")
                end(p)
            self.assertNotIn("by hand", e.read(home, "pilot.log"))
            command, *why = e.read(home, "start-failed").splitlines()
            self.assertEqual(command, f'{e.SELF} start "{e.repo}" "@{e.repo}/docs/goals/cycle-2/GOAL.md"')
            self.assertRegex("\n".join(why), r"(?s)AUTO_OMP_MODEL must be.*\(all that this start printed is in ")
            self.assertIn(f"'{command}' starts the team", e.team("resume", e.repo).stdout)
            self.assertIn("Team of 4 running", e.sh("bash", "-c", command, cwd=e.home, AUTO_TEAM_PREFLIGHT="0").stdout)
            self.assertFalse(os.path.exists(f"{home}/start-failed"))
            e.team("stop", e.repo)

    def test_an_architect_and_a_start_wait_for_each_other(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            path = self.hold(e, "systemctl", asks("start", "omp-app"))
            for first, second in ((("start", e.repo, "y"), ("architect", e.repo, "Prepare it")), (("architect", e.repo, "Prepare it"), ("start", e.repo, "y"))):
                with self.subTest(first=first[0]):
                    p = self.begin(e, *first, PATH=path)
                    self.held(e)
                    r = e.team(*second, check=False)
                    self.assertEqual((r.returncode, r.stderr), (1, "auto-team: another start of this team is under way; try again when it has finished\n"))
                    self.go(e)
                    self.assertEqual(p.wait(60), 0)
                    e.team("stop", e.repo)
                    os.remove(e.tmp + "/go"); os.remove(e.tmp + "/at")

    ENDING = "A start of this team is under way: ending it first."

    def free(self, e):
        """Whether nothing is left of a start: neither the file that names it nor its lock."""
        return not os.path.exists(self.home(e, "starting")) and free(self.home(e))

    def told(self, stop):
        """Wait until a stop has told the start to end: it says so afterwards."""
        for line in stop.stdout:
            if line == self.ENDING + "\n":
                return
        self.fail("stop has ended no start")

    def test_a_stop_ends_a_start_that_is_under_way(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            start = self.begin(e, "start", e.repo, "y", PATH=self.hold(e, "systemctl", asks("start", "omp-app-coder1")))
            self.held(e)
            stop = self.begin(e, "stop", e.repo)
            self.told(stop)
            self.go(e)
            self.assertEqual((start.wait(60), stop.wait(60)), (143, 0))
            time.sleep(1)
            self.assertEqual(self.up(e), [])
            self.assertIn("(status 143)", e.read(self.home(e, "start-failed")))  # the pilot has no team to read
            self.assertTrue(self.free(e))
            e.team("start", e.repo, "y")
            self.assertEqual(self.up(e), list(AGENTS))
            e.team("stop", e.repo)

    def test_a_stop_ends_an_architect_that_is_starting(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            # Its path is one from where it was typed, and by now it stands in the repository.
            p = self.begin(e, "architect", "app", "Prepare it", cwd=e.home, PATH=self.hold(e, "systemctl", asks("start", "omp-app")))
            self.held(e)
            stop = self.begin(e, "stop", e.repo)
            self.told(stop)
            self.go(e)
            self.assertEqual((p.wait(60), stop.wait(60)), (143, 0))
            time.sleep(1)
            self.assertEqual((self.up(e), self.free(e)), ([], True))

    def test_an_architect_told_to_end_while_it_starts_leaves_nothing(self):
        unit = asks("start", "omp-app")
        # As Ctrl-C does it: auto-omp.sh and systemctl are told too, but systemd goes on and brings the agent up.
        everyone = f'case "$*" in {unit}) systemctl "$@"; : >"$HOME/../at"; sleep 60 ;; esac'
        for where, at in (("launch", unit), ("autopilot", asks("start", "pilot")), *([] if WINDOWS else [("terminal", None)])):  # it tells a whole group
            with self.subTest(where), Env(FAKE_OMP_IDLE="1") as e:
                self.bare_repo(e)
                p = self.begin(e, "architect", e.repo, "Prepare it", apart=True, PATH=self.hold(e, "systemctl", at) if at else self.wrap(e, "systemctl", everyone))
                self.held(e)
                if at:
                    tell(p)
                    time.sleep(0.5)
                    self.go(e)
                else:
                    self.assertEqual(self.up(e), [""])
                    os.killpg(p.pid, signal.SIGTERM)
                self.assertEqual(p.wait(60), 143)
                time.sleep(1)
                self.assertEqual((self.up(e), self.state(e), self.free(e)), ([], "", True))
                self.assertFalse(e.pilot_on())
                self.assertIn("phase: architect (not started", self.status(e))
                self.assertIn("Architect running on", e.team("architect", e.repo, "Prepare it").stdout)
                self.assertEqual((self.up(e), self.state(e)), ([""], "working"))
                e.team("stop", e.repo)

    @linux("a program that waits for a pipe hears there that it is to end only when something comes; tests/windows has its own")
    def test_a_stop_ends_the_first_start_before_it_has_recorded_a_team(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            start, pipe = self.slow(e, "start", AUTO_TEAM_PREFLIGHT="0")
            r = e.team("stop", e.repo, check=False)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, self.ENDING + "\n", f"auto-team: no team recorded for {e.repo}\n"))
            pipe.close()
            self.assertEqual((start.wait(10), self.up(e), self.free(e)), (143, [], True))

    def test_a_stop_while_a_start_switches_the_autopilot_on(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_AUTOPLAN="1") as e:
            self.a_team(e)
            self.assertTrue(e.pilot_on())
            e.team("stop", e.repo)
            start = self.begin(e, "start", e.repo, "y", PATH=self.hold(e, "systemctl", asks("start", "pilot")))
            self.held(e)
            stop = self.begin(e, "stop", e.repo)
            self.told(stop)
            self.go(e)
            self.assertEqual((start.wait(60), stop.wait(60)), (143, 0))
            self.assertEqual((e.pilot_on(), self.up(e), self.free(e)), (False, [], True))

    def test_a_start_that_gets_through_while_stop_stops_the_autopilot(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_AUTOPLAN="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            # stop's first look at the autopilot comes just before the start switches it on, and ends when that start has ended.
            path = self.wrap(e, "systemctl", f'case "$*" in {asks("set up", "pilot")}) : >{e.tmp}/at; until [[ -e {e.tmp}/go || ! -d {e.tmp} ]]; do sleep 0.05; done ;;\n'
                             f'  {asks("stop", "pilot")}) [[ -e {e.tmp}/go ]] || {{ systemctl "$@"; : >{e.tmp}/go; while [[ -e {self.home(e)}/starting ]]; do sleep 0.05; done; exit 0; }} ;; esac')
            start = self.begin(e, "start", e.repo, "y", PATH=path)
            self.held(e)
            e.team("stop", e.repo, PATH=path)
            self.assertEqual(start.wait(60), 0)
            self.assertEqual((e.pilot_on(), self.up(e), self.free(e)), (False, [], True))

    def test_a_stop_does_not_wait_for_ever_for_a_start_that_is_suspended(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            start, _ = self.slow(e, "start", AUTO_TEAM_PREFLIGHT="0")
            suspend(start)
            said = e.team("stop", e.repo, AUTO_TEAM_STOP_WAIT="1").stdout
            self.assertIn(f"{self.ENDING}\nprocess {start.pid} is still there after 1 s", said)
            self.assertIn(f"'{KILL} {start.pid}'", said)
            self.assertEqual(self.up(e), [])
            start.kill()
            start.wait()
            self.assertTrue(os.path.exists(self.home(e, "starting")))  # nobody was left to take it away
            self.assertNotIn(self.ENDING, e.team("stop", e.repo).stdout)
            self.assertTrue(self.free(e))

    def test_a_start_and_a_resume_are_refused_while_a_stop_is_at_work(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            stop = self.begin(e, "stop", e.repo, PATH=self.hold(e, "systemctl", asks("stop", "omp-app-coder1")))
            self.held(e)
            for argv in ("start", e.repo, "y"), ("resume", e.repo):
                with self.subTest(argv[0]):
                    r = e.team(*argv, check=False)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: another start of this team is under way; try again when it has finished\n"))
            self.go(e)
            self.assertEqual((stop.wait(60), self.up(e), self.free(e)), (0, [], True))

    def test_a_stop_ends_no_process_that_only_has_the_number_of_a_start(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            os.mkdir(e.home + "/other")
            e.sh("git", "init", "-q", cwd=e.home + "/other")
            sleep = sys.executable, "-c", "import time; time.sleep(300)"
            for argv, at in ((sleep, e.home), ((*sleep, "/x/autoteam", "start", e.home + "/other", "x"), e.home), ((*sleep, "/x/autoteam", "start", "../other", "x"), e.repo),
                             ((*sleep, "/x/autoteam", "stop", e.repo), e.home)):
                with self.subTest(argv[3:]):
                    if not os.path.isdir(self.home(e)):
                        self.a_team(e)
                    else:
                        e.team("start", e.repo, "x")
                    p = subprocess.Popen(argv, cwd=at)
                    self.addCleanup(p.wait)
                    self.addCleanup(p.kill)
                    with open(self.home(e, "starting"), "w") as f:
                        f.write(f"{p.pid}\n")
                    with held(self.home(e)):
                        r = e.team("stop", e.repo, AUTO_TEAM_STOP_WAIT="1")
                    self.assertNotIn(self.ENDING, r.stdout)
                    self.assertNotIn(str(p.pid), r.stdout)
                    self.assertIn("has been working on this team for 1 s", r.stdout)
                    self.assertEqual((p.poll(), self.up(e)), (None, []))
                    p.kill()  # it stands in the environment
                    p.wait()

    @linux("as systemd ends all of a unit; tests/windows has its own")
    def test_a_stop_while_the_autopilot_starts_the_next_cycle(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            pilot = self.pilot(e, PATH=self.hold(e, "systemctl", asks("start", "omp-app-coder1")))
            self.held(e)
            self.assertTrue(os.path.exists(self.home(e, "starting")))
            # As systemd ends the unit: all that is in it, and it waits until that has gone. The agents have units of their own.
            path = self.wrap(e, "systemctl", f'case "$*" in *disable*auto-team-pilot*) pkill -TERM -s {pilot.pid}; while pgrep -s {pilot.pid} -r S,R,D >/dev/null; do sleep 0.05; done ;; esac')
            said = e.team("stop", e.repo, PATH=path).stdout
            self.assertNotIn(self.ENDING, said)
            time.sleep(1)
            self.assertEqual((self.up(e), self.free(e)), ([], True))
            self.assertIn("(status 143)", e.read(self.home(e, "start-failed")))
            e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0")
            self.assertEqual(self.up(e), list(AGENTS))
            e.team("stop", e.repo)

    def test_an_architect_ends_when_systemd_refuses_the_autopilot(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            path = self.wrap(e, "systemctl", f'case "$*" in {asks("set up", "pilot")}) echo "no $1" >&2; exit 5 ;; esac')
            said = f"no {'/create' if WINDOWS else '--user'}\n"
            # Nobody would check that agent's work: it doesn't stay.
            stopped = f"auto-team: the autopilot did not start (the reason is above), and nobody else checks the architect's work: stopped it. Fix that and run '{e.SELF} architect' again\n"
            for args, more in (("Prepare it",), stopped), (("--resume",), ""):
                with self.subTest(args[0]):
                    r = e.team("architect", e.repo, *args, check=False, PATH=path)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (5, "", said + more))
                    if more:
                        self.assertEqual((self.up(e), self.state(e)), ([], ""))
                    with open(f"{e.home}/.omp/auto-team/app/architect", "w") as f:
                        f.write("failed: x\n")
            e.team("stop", e.repo)

    def test_an_architect_gets_the_overlay_that_the_caller_means(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            overlay = e.write("mine.yml", "task: {}\n")
            e.team("architect", e.repo, "Prepare it", cwd=e.tmp, AUTO_OMP_CONFIG="mine.yml")
            self.assertIn(f"\nOMP_CONFIG={full(overlay)}\n", e.read(e.runs, "omp-app.env").replace(os.sep, "/"))
            e.team("stop", e.repo)

    def test_an_empty_argument_of_architect_is_no_roster(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.assertIn("the team of 3 starts by itself", e.team("architect", e.repo, "Prepare it", "", "2").stdout)
            e.team("stop", e.repo)
            self.assertIn("usage: ", e.team("architect", e.repo, "Prepare it", "2", "", check=False).stderr)

    def test_a_batch_over_the_cap_takes_no_items_and_no_fixes(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            e.sh("git", "config", "core.autocrlf", "false")  # Git for Windows' own is true, and it warns of the line ends that this writes
            e.sh("git", "switch", "-q", "--detach", "main")  # team/batch is checked out in a worktree, whose .git is a file

            def git(*argv, **env):
                r = e.sh("git", *argv, cwd=e.repo + "-coder1", check=False, **env)
                return r.returncode, r.stderr
            e.sh("bash", "-ec", "for b in one two; do git switch -qc $b main; echo $b >$b; git add $b; git commit -qm $b; done; git switch -q team/batch; "
                 'git update-ref refs/heads/main "$(git commit-tree -p main -m later main^{tree})"', cwd=e.repo + "-coder1")
            self.assertEqual(git("merge", "-q", "--no-ff", "-m", "Item one", "one", GIT_COMMITTER_DATE=f"@{int(time.time()) - 7200} +0000"), (0, ""))
            for argv in (("merge", "-q", "--no-ff", "-m", "Item two", "two"), ("commit", "-qm", "Item two")):  # and as a merge that was resolved
                status, said = git(*argv)
                self.assertEqual(status, 1)
                self.assertIn("team/batch has been open 2h0m, past the 60-minute cap, so no new items go into it.\n", said)
            git("merge", "--abort")
            self.assertEqual(git("merge", "-q", "--no-ff", "-m", "Merge main", "main"), (0, ""))
            with open(e.repo + "-coder1/one", "w") as f:
                f.write("fixed")
            status, said = git("commit", "-qam", "a fix")
            self.assertEqual(status, 1)
            self.assertIn("team/batch has been open 2h0m, past the 60-minute cap, so it takes no fixes:\n", said)
            git("checkout", "HEAD", "--", ".")
            with open(e.repo + "-coder1/docs/goals/cycle-1/BACKLOG.md", "a") as f:
                f.write("- [ ] c1-002 (core, S, P0): A failure — it is gone\n")
            self.assertEqual(git("commit", "-qam", "a failure no item owns"), (0, ""))
            self.assertEqual(git("revert", "--no-edit", "-m", "1", "HEAD~2")[0], 0)
            self.assertEqual(e.sh("git", "log", "--first-parent", "--format=%s", "main..team/batch").stdout.splitlines(),
                             ['Revert "Item one"', "a failure no item owns", "Merge main", "Item one"])

    def test_the_handover_stops_agents_that_no_roster_names(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            roster = self.home(e, "roster")
            text = e.read(roster)
            with open(roster, "w") as f:
                f.write(text.replace("coder2 | builder | * | Coder\n", ""))
            self.finish(e)
            path = self.hold(e, "git", "*'status --porcelain'*")  # its first look at a checkout, when all are stopped
            self.pilot(e, PATH=path)
            self.held(e)
            self.assertEqual(self.up(e), [])
            self.go(e)
            e.until(lambda: "Team of 3 running" in self.log(e), 60, "the team")
            e.team("stop", e.repo)

    def test_a_start_by_hand_at_the_moment_of_the_pilots_own_leaves_no_problem(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            # The pilot has seen that nobody started the team, and now finds the operator's start under way. That one is through
            # just before the pilot learns that its own was refused.
            by_hand = f"{e.tmp}/by-hand"
            path = self.wrap(e, "python3", f'case "$*" in *"/autoteam start "*) [[ -e {by_hand} ]] || {{ : >{by_hand}\n'
                             f'  AUTO_TEAM_PREFLIGHT=0 PATH={in_bash(self.hold(e, "systemctl", asks("start", "omp-app-coder1")))} {shlex.join([e.T, "start", e.repo, "By hand"])} >{by_hand} 2>&1 &\n'
                             f'  until [[ -e {e.tmp}/at ]]; do sleep 0.05; done; python3 "$@"; s=$?; : >{e.tmp}/go\n'
                             f'  until grep -q "Team of" {by_hand}; do sleep 0.05; done; exit $s; }} ;; esac')
            self.pilot(e, PATH=path, AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: "Team of" in e.read(by_hand), 90, "both starts to end")
            time.sleep(2)
            self.assertIn("another start of this team is under way", self.log(e))
            self.assertFalse(os.path.exists(self.home(e, "start-failed")))
            self.assertEqual((self.up(e), e.read(self.home(e, "goal.md"))), (list(AGENTS), "By hand\n"))
            self.assertNotIn("problem: autopilot", self.status(e))
            e.team("stop", e.repo)

    def test_a_start_by_hand_while_the_pilot_reads_a_repaired_backlog(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            with open(self.home(e, "plan-failed"), "w") as f:
                f.write(f"{e.repo}/docs/goals/cycle-1/GOAL.md\nFAIL x\n")
            once = f"{e.tmp}/once"
            path = self.wrap(e, "python3", f'case "$*" in *"team-backlog.py lint"*) [[ -e {once} ]] || {{ : >{once}; AUTO_TEAM_PREFLIGHT=0 '
                             f'{shlex.join([e.T, "start", e.repo, "By hand"])} >/dev/null 2>&1 </dev/null; echo done >{once}; }} ;; esac')
            self.pilot(e, PATH=path, AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: e.read(once) == "done\n", 90, "the start by hand")
            time.sleep(3)
            self.assertEqual((e.read(self.home(e, "goal.md")), self.log(e)), ("By hand\n", ""))
            self.assertIn("CYCLE=0\n", e.read(e.home, ".omp/auto-team/app.team"))
            e.team("stop", e.repo)

    def test_at_the_last_cycle_it_says_so_once_and_stays(self):
        with Env(**self.ON, AUTO_TEAM_MAX_CYCLES="1") as e:
            self.a_team(e)
            self.finish(e)
            f = e.home + "/.omp/auto-team/app.team"
            text = e.read(f)
            with open(f, "w") as out:
                out.write(text.replace("CYCLE=0", "CYCLE=1"))
            p = self.pilot(e)
            e.until(lambda: "reached AUTO_TEAM_MAX_CYCLES=1" in self.log(e), 60, "the last cycle")
            time.sleep(2)
            self.assertIsNone(p.poll())  # systemd would start it again, to say so again
            self.assertEqual(self.log(e).count("reached"), 1)
            self.assertEqual(self.up(e), list(AGENTS))
            with open(f, "w") as out:  # what a start with a higher number records
                out.write(text)
            e.until(lambda: "planned cycle 1" in self.log(e), 60, "the next cycle")
            e.team("stop", e.repo)

    def test_an_autopilot_that_fails_says_why_once(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            with open(self.home(e, "started"), "w") as f:
                f.write("x")
            line = r"\[[^]]+\] the autopilot failed: ValueError: invalid literal for int\(\) with base 10: 'x'\n"
            for _ in range(2):  # systemd starts it again every few minutes
                self.assertEqual(self.pilot(e).wait(30), 1)
                self.assertRegex(self.log(e), f"^{line}$")
            self.assertRegex(self.status(e), "problem: autopilot: .*the autopilot failed: ValueError")
            with open(self.home(e, "started"), "w") as f:
                f.write(str(int(time.time())))
            p = self.pilot(e)
            e.until(lambda: self.log(e).count("\n") > 1, 30, "a pass that gets through")
            time.sleep(1)
            self.assertRegex(self.log(e), rf"^{line}\[[^]]+\] the autopilot works again\n$")
            self.assertNotIn("problem: ", self.status(e))
            said = self.log(e)
            tell(p)  # as 'stop' ends it
            p.wait(30)
            self.assertEqual(self.log(e), said)
            e.team("stop", e.repo)

    def test_an_autopilot_that_git_fails_says_so(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            path = self.wrap(e, "git", 'case "$*" in "worktree list"*) echo "fatal: no" >&2; exit 128 ;; esac')
            self.assertEqual(self.pilot(e, PATH=path).wait(60), 1)
            self.assertRegex(self.log(e).splitlines()[-1], r"the autopilot failed: git worktree list --porcelain \(git's own error is in " + ("pilot-errors.log, beside this log" if WINDOWS else "the log of the autopilot's service") + r"\)$")
            self.assertIn("problem: autopilot: ", self.status(e))
            e.team("stop", e.repo)

    def test_a_number_of_cycles_that_is_none(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            team = e.home + "/.omp/auto-team/app.team"
            kept = {f: e.read(f) for f in (team, self.home(e, "goal.md"), self.home(e, "roster"), self.home(e, "started"))}
            for command in ("start", "architect"):
                for number in ("many", "-1", "2.5"):
                    if command == "architect":
                        e.team("stop", e.repo)
                    r = e.team(command, e.repo, "Another", "1", check=False, AUTO_TEAM_MAX_CYCLES=number, AUTO_TEAM_PREFLIGHT="0")
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: AUTO_TEAM_MAX_CYCLES takes a whole number of cycles, not '{number}'\n"))
                    self.assertEqual({f: e.read(f) for f in kept}, kept)
                    self.assertEqual(self.up(e), list(AGENTS) if command == "start" else [])
                    self.assertFalse(os.path.exists(self.home(e, "start-failed")))
            # One that is recorded already: the autopilot says so once and stays, and plans nothing.
            with open(team, "w") as f:
                f.write(kept[team].replace("MAX_CYCLES=0", "MAX_CYCLES=many"))
            self.finish(e)
            p = self.pilot(e)
            e.until(lambda: self.log(e), 30, "the line")
            time.sleep(2)
            self.assertIsNone(p.poll())
            self.assertRegex(self.log(e), r"^\[[^]]+\] the autopilot failed: the team has finished, .* AUTO_TEAM_MAX_CYCLES .* 'many'.*\n$")
            self.assertIn("problem: autopilot: ", self.status(e))
            with open(team, "w") as f:
                f.write(kept[team])
            e.until(lambda: "planned cycle 1" in self.log(e), 60, "the next cycle")
            e.team("stop", e.repo)

    @linux("Windows moves no directory that a program stands in")
    def test_a_repository_that_moves_under_its_autopilot(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            e.team("stop", e.repo)
            with open(self.home(e, "started"), "w") as f:
                f.write(str(int(time.time())))
            # It stands still from the end of a pass at the old place until the team is up at the new one: a pass in between finds no
            # repository and ends the pilot, and here is no systemd to start it again.
            p = self.pilot(e, PATH=self.wrap(e, "git", f'case "$*" in *main..team/batch*) : >{e.tmp}/passed ;; esac'), AUTO_TEAM_PILOT_POLL="3")
            e.until(lambda: os.path.exists(e.tmp + "/passed"), 30, "a pass at the old place")
            os.kill(p.pid, signal.SIGSTOP)
            os.mkdir(e.home + "/new")
            for a in AGENTS:
                os.rename(e.repo + a, f"{e.home}/new/app{a}")
            e.repo = e.home + "/new/app"
            e.sh("git", "worktree", "repair", *(e.repo + a for a in AGENTS[1:]))
            e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0")
            os.kill(p.pid, signal.SIGCONT)
            for a in AGENTS:
                os.makedirs(f"{e.home}/.omp/agent/sessions/-new-app{a}", exist_ok=True)
                with open(f"{e.home}/.omp/agent/sessions/-new-app{a}/s.jsonl", "w") as f:
                    f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"complete"}}}\n')
            with open(e.home + "/next-backlog", "w") as f:
                f.write(GOOD)
            with open(self.home(e, "started"), "w") as f:
                f.write("0")
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the next cycle at the new place")
            self.assertTrue(os.path.isdir(e.repo + "/.git/auto-team/archive"))
            e.team("stop", e.repo)

    def slow(self, e, command, **env):
        """A start or an architect by hand that has the lock on the team and waits for its text, which comes through a pipe:
        (it, the pipe's open end)."""
        pipe = Pipe(e)
        p = self.begin(e, command, e.repo, "@" + pipe.path, **env)
        e.until(pipe.read, 30, "the command by hand to read its text")
        return p, pipe

    def refused_once(self, e, command, **env):
        """A pilot whose own start of the team is refused, because at that moment a command by hand has the lock."""
        started, tried = e.tmp + "/started", e.tmp + "/tried"
        path = self.wrap(e, "python3", f'case "$*" in *"/autoteam start "*) [[ -e {tried} ]] || {{ : >{started}; until [[ -e {e.tmp}/go ]]; do sleep 0.05; done\n'
                         f'  python3 "$@"; s=$?; : >{tried}; exit $s; }} ;; esac')
        pilot = self.pilot(e, PATH=path, AUTO_TEAM_PILOT_SETTLE="600")
        e.until(lambda: os.path.exists(started), 90, "the pilot's own start")
        by_hand, pipe = self.slow(e, command, **env)
        self.go(e)
        e.until(lambda: os.path.exists(tried), 60, "the pilot's start to be refused")
        time.sleep(1)
        return pilot, by_hand, pipe

    def test_the_pilots_start_refused_because_of_a_command_that_is_refused_itself(self):
        for command in ("architect", "start"):
            with self.subTest(command), Env(**self.ON) as e:
                self.a_team(e)
                self.finish(e)
                _, by_hand, pipe = self.refused_once(e, command, AUTO_AGENT_BUDGET="2", AUTO_TEAM_PREFLIGHT="0")
                self.assertFalse(os.path.exists(self.home(e, "start-failed")))
                pipe.close(b"By hand\n")
                self.assertEqual(by_hand.wait(30), 1)
                self.assertIn("agent budget", by_hand.stdout.read())
                e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team")
                self.assertFalse(os.path.exists(self.home(e, "start-failed")))
                self.assertEqual((self.up(e), e.read(self.home(e, "goal.md"))), (list(AGENTS), "The goal.\n"))
                self.assertIn("CYCLE=1\n", e.read(e.home, ".omp/auto-team/app.team"))
                self.assertNotIn("problem: ", self.status(e))
                e.team("stop", e.repo)

    def checked_work(self, e):
        """An architect's work that passes the checks, with nothing running that would write to its session."""
        self.bare_repo(e)
        self.architect(e)
        e.sh("bash", "-c", WRITE)
        time.sleep(1)
        self.finish(e)

    def test_an_architect_by_hand_at_the_moment_of_the_handover(self):
        for fits in (False, True):
            with self.subTest(fits=fits), Env(**self.ON) as e:
                self.checked_work(e)
                _, by_hand, pipe = self.refused_once(e, "architect", AUTO_AGENT_BUDGET="50" if fits else "2")
                pipe.close(b"By hand\n")
                self.assertEqual(by_hand.wait(30), 0 if fits else 1)
                if fits:  # it has the last word: what the pilot was at is over
                    time.sleep(2)
                    self.assertEqual((self.state(e), self.up(e), e.read(self.home(e, "brief.md"))), ("working", [""], "By hand\n"))
                    self.assertNotIn("Team of", self.log(e))
                    self.assertNotIn("problem: ", self.status(e))
                else:
                    e.until(lambda: "the checks pass; started the team" in self.log(e), 60, "the team")
                    self.assertEqual((self.state(e), self.up(e)), ("", list(AGENTS)))
                self.assertFalse(os.path.exists(self.home(e, "start-failed")))
                e.team("stop", e.repo)

    def test_a_start_by_hand_that_is_still_checking_when_the_team_has_finished(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            by_hand, pipe = self.slow(e, "start", AUTO_TEAM_PREFLIGHT="0")
            self.finish(e)
            self.pilot(e, AUTO_TEAM_PILOT_SETTLE="600")
            time.sleep(4)  # several passes: it has seen that the team has finished
            self.assertEqual(self.up(e), list(AGENTS))
            pipe.close(b"By hand\n")
            self.assertEqual(by_hand.wait(60), 0)
            time.sleep(2)
            self.assertEqual((self.log(e), self.up(e), e.read(self.home(e, "goal.md"))), ("", list(AGENTS), "By hand\n"))
            e.team("stop", e.repo)

    def test_an_autopilot_switched_on_while_the_architects_work_is_checked(self):
        with Env(**{**self.ON, "AUTO_TEAM_AUTOPLAN": "0"}) as e:
            self.checked_work(e)
            pilot = self.pilot(e, PATH=self.hold(e, "python3", '*"/autoteam doctor "*'))
            self.held(e)
            e.team("start", e.repo, "By hand", AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PREFLIGHT="0")
            asked = len(e.asked_of_pilot())
            self.go(e)
            e.until(lambda: "taken over by hand" in self.log(e), 60, "the pilot to see it")
            time.sleep(2)
            self.assertIsNone(pilot.poll())
            self.assertEqual(e.asked_of_pilot()[asked:], [])
            e.team("stop", e.repo)

    def test_a_start_by_hand_while_a_plan_that_comes_to_nothing_is_made(self):
        slow = 'touch "$HOME/planning"; until [[ -e $HOME/go || ! -d $HOME ]]; do sleep 0.1; done; false'
        with Env(**{**self.ON, "FAKE_OMP_PLAN": slow}) as e:
            self.a_team(e)
            self.finish(e)
            self.pilot(e, AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: os.path.exists(e.home + "/planning"), 60, "the planner")
            e.team("start", e.repo, "By hand", AUTO_TEAM_PREFLIGHT="0")
            open(e.home + "/go", "w").close()
            e.until(lambda: "started by hand" in self.log(e), 30, "the pilot to see it")
            self.assertNotIn("retrying", self.log(e))
            self.assertNotIn("problem: ", self.status(e))
            self.assertEqual(self.up(e), list(AGENTS))
            e.team("stop", e.repo)

    def test_at_the_last_cycle_an_agent_that_is_still_active_is_named_once(self):
        with Env(**self.ON, AUTO_TEAM_MAX_CYCLES="1") as e:
            self.a_team(e)
            self.finish(e)
            with open(e.sessions(e.repo + "-coder1") + "/s.jsonl", "a") as f:
                f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"active"}}}\n')
            f = e.home + "/.omp/auto-team/app.team"
            text = e.read(f)
            with open(f, "w") as out:
                out.write(text.replace("CYCLE=0", "CYCLE=1"))
            passes = e.tmp + "/passes"
            self.pilot(e, PATH=self.wrap(e, "git", f'case "$*" in *"config core.hooksPath") echo >>{passes} ;; esac'))
            e.until(lambda: "reached" in self.log(e), 60, "the last cycle")
            said, at = self.log(e), len(e.read(passes))
            self.assertIn("still-active agents: coder1\n", said)
            e.until(lambda: len(e.read(passes)) > at + 6, 60, "six passes more")
            self.assertEqual(self.log(e), said)
            e.team("stop", e.repo)

    def test_what_cannot_be_archived_does_not_stop_the_handover(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            shots = e.repo + "/.git/auto-team/shots"
            os.mkdir(shots, 0o555)  # as if a command that ran as root had made it: it cannot move to another directory. (On Windows it can,
            # but not while somebody has a file in it open.)
            with open(shots + "/x.png", "w") if WINDOWS else contextlib.nullcontext():
                self.pilot(e)
                e.until(lambda: "planned cycle 1" in self.log(e), 60, "the next cycle")
            self.assertRegex(self.log(e), "(?m)^auto-team: .*denied: '.*/shots' -> ")
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team")
            e.team("stop", e.repo)

    def test_a_start_by_hand_that_hangs_is_said_once_and_shows(self):
        held, ended = "holds the autopilot up", "that held the autopilot up has ended"
        for where in ("checks", "launch"):
            with self.subTest(where), Env(**self.ON) as e:
                self.a_team(e)
                self.finish(e)
                if where == "checks":
                    by_hand, pipe = self.slow(e, "start", AUTO_TEAM_PREFLIGHT="0")
                else:
                    by_hand = self.begin(e, "start", e.repo, "By hand", AUTO_TEAM_PREFLIGHT="0", PATH=self.hold(e, "systemctl", asks("start", "omp-app-coder1")))
                    self.held(e)
                env = dict(AUTO_TEAM_PILOT_HELD="1", AUTO_TEAM_PILOT_SETTLE="600" if where == "launch" else "60")
                p = self.pilot(e, **env)
                e.until(lambda: held in self.log(e), 30, "the line")
                time.sleep(2)
                self.assertEqual(self.log(e).count("\n"), 1)
                self.assertRegex(self.status(e), "problem: autopilot: .*" + held)
                if where == "launch":  # what an autopilot has said, the next one takes back
                    end(p)
                    self.pilot(e, **env)
                    self.go(e)
                else:
                    pipe.close(b"By hand\n")
                self.assertEqual(by_hand.wait(60), 0)
                e.until(lambda: ended in self.log(e), 30, "the end of it")
                self.assertNotIn("problem: ", self.status(e))
                self.assertEqual((self.log(e).count("\n"), self.up(e), e.read(self.home(e, "goal.md"))), (2, list(AGENTS), "By hand\n"))
                e.team("stop", e.repo)

    def test_a_start_by_hand_that_hangs_after_the_planning(self):
        slow = 'touch "$HOME/planning"; until [[ -e $HOME/go || ! -d $HOME ]]; do sleep 0.1; done; ' + PLAN
        with Env(**{**self.ON, "FAKE_OMP_PLAN": slow}) as e:
            self.a_team(e)
            self.finish(e)
            self.pilot(e, AUTO_TEAM_PILOT_HELD="1", AUTO_TEAM_PILOT_SETTLE="600")
            e.until(lambda: os.path.exists(e.home + "/planning"), 60, "the planner")
            by_hand, pipe = self.slow(e, "start", AUTO_TEAM_PREFLIGHT="0")
            open(e.home + "/go", "w").close()
            e.until(lambda: "holds the autopilot up" in self.log(e), 30, "the line")
            time.sleep(2)
            self.assertEqual(self.log(e).count("holds the autopilot up"), 1)
            self.assertIn("problem: autopilot: ", self.status(e))
            pipe.close(b"By hand\n")
            self.assertEqual(by_hand.wait(60), 0)
            e.until(lambda: "started by hand while cycle 1 was planned" in self.log(e), 30, "the pilot to see it")
            self.assertNotIn("problem: ", self.status(e))
            self.assertEqual((self.up(e), e.read(self.home(e, "goal.md"))), (list(AGENTS), "By hand\n"))
            e.team("stop", e.repo)

    def test_a_start_cut_short_in_the_architects_part_is_not_checked_over(self):
        with Env(**self.ON) as e:
            self.checked_work(e)
            command = f"{e.SELF} start {e.repo} @x"
            with open(self.home(e, "start-failed"), "w") as f:
                f.write(command + "\n")  # killed before it recorded the team
            self.pilot(e)
            e.until(lambda: "problem: autopilot: the team did not start: " in self.status(e), 30, "the problem")
            time.sleep(1)
            self.assertEqual((self.log(e), self.state(e)), ("", "working"))
            e.team("stop", e.repo)

    def test_the_pilots_own_start_cut_short_in_the_architects_part(self):
        with Env(**self.ON) as e:
            self.checked_work(e)
            failed = self.home(e, "start-failed")
            self.pilot(e, PATH=self.wrap(e, "python3", f'case "$*" in *"/autoteam start "*) echo "{e.SELF} start $5 $6" >{failed}; echo "auto-team: no space"; exit 1 ;; esac'))
            e.until(lambda: "the team did not start (above)" in self.log(e), 60, "the pilot to say so")
            time.sleep(1)
            self.assertEqual(self.log(e).count("running the checks"), 1)
            self.assertIn("problem: autopilot: the team did not start: auto-team: no space", self.status(e))
            self.assertIn(f"{e.SELF} start {e.repo} @{e.repo}/docs/goals/cycle-1/GOAL.md\n", e.read(failed))
            e.team("stop", e.repo)

    def test_the_pilots_own_start_fails_and_an_architect_has_begun(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            by_hand = shlex.join([e.T, "architect", e.repo, "By hand"])
            self.pilot(e, PATH=self.wrap(e, "python3", f'case "$*" in *"/autoteam start "*) {by_hand} >/dev/null 2>&1 </dev/null; echo "auto-team: no space"; exit 1 ;; esac'))
            e.until(lambda: "auto-team: no space\n" in self.log(e), 90, "the start to fail")
            e.until(lambda: "by hand meanwhile; leaving it as it is now" in self.log(e), 10, "the pilot to say so")
            self.assertEqual((self.state(e), self.up(e), os.path.exists(self.home(e, "start-failed"))), ("working", [""], False))
            e.team("stop", e.repo)

    def test_systemd_refuses_the_autopilot_at_its_own_start(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            self.pilot(e, AUTO_TEAM_PILOT_SETTLE="600", PATH=self.wrap(e, "systemctl", f'case "$*" in {asks("set up", "pilot")}) echo "no" >&2; exit 5 ;; esac'))
            e.until(lambda: "every agent has been started, by this start (its error is above) or by one by hand" in self.log(e), 90, "the pilot to say so")
            self.assertEqual((self.up(e), os.path.exists(self.home(e, "start-failed"))), (list(AGENTS), False))
            self.assertNotIn("problem: ", self.status(e))
            e.team("stop", e.repo)

    def test_a_record_without_its_repository_is_named(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            record = self.home(e) + ".team"
            text = e.read(record)
            with open(record, "w") as f:
                f.write(re.sub("(?m)^REPO=.*\n", "", text))
            self.assertEqual(self.pilot(e).wait(30), 1)
            self.assertRegex(self.log(e).replace(os.sep, "/"), rf"^\[[^]]+\] the autopilot failed: {record} has no REPO, which says where the team's repository is\n$")
            with open(record, "a") as f:
                f.write(f"REPO={e.repo}\n")
            e.team("stop", e.repo)

    def test_failures_that_no_file_can_hold(self):
        with Env() as e:
            d = e.sessions(e.repo)
            os.makedirs(d)
            with open(d + "/s.jsonl", "w") as f:
                f.write('{"message":{"role":"toolResult","content":[{"type":"text","text":"FAILED a::b \\ud83d cut\\nFAILED c::d \\u00fc"}]}}\n')
            ask = "import sys; sys.path.insert(0, sys.argv[1]); from autoteam import batch, board; board.write(sys.argv[2], repr(batch.session_failures(sys.argv[3])))"
            e.sh(sys.executable, "-c", ask, ROOT, e.tmp + "/said", e.repo)
            self.assertEqual(e.read(e.tmp, "said"), "['FAILED a::b ? cut', 'FAILED c::d ü']")

    def test_a_start_that_was_killed_is_a_problem_that_shows(self):
        with Env(**self.ON) as e:
            self.a_team(e)
            self.finish(e)
            command = f"{e.SELF} start {e.repo} @{self.home(e, 'goal.md')}"
            # All that a start under way has written: nobody is left to say why it ended. When the power is cut, not even that.
            for left in (command + "\n", ""):
                with self.subTest(left):
                    with open(self.home(e, "start-failed"), "w") as f:
                        f.write(left)
                    self.assertEqual("problem: autopilot: the team did not start: " in self.status(e), bool(left))
                    p = self.pilot(e)
                    said = []  # the same answer has both: while the autopilot looks at it, it has the lock of a start under way, which is no problem
                    e.until(lambda: said.append(self.status(e)) or "problem: autopilot: the team did not start: " in said[-1], 30, "the problem")
                    self.assertIn("then: " + command, said[-1])
                    time.sleep(1)
                    self.assertEqual((p.poll(), self.log(e), self.up(e)), (None, "", list(AGENTS)))
                    end(p)
            e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0")
            self.assertNotIn("problem: ", self.status(e))
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
