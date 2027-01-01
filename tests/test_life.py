"""What starting and stopping a team does that no other test covers."""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import LEAD, ROOT, WINDOWS, Env, TeamCase, asks, free, full, held, item, linux, real, tell, until_there  # noqa: E402
sys.path.insert(0, ROOT)
from autoteam import texts  # noqa: E402
from autoteam.roster import route  # noqa: E402

TEAM = "coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n"


class Life(TeamCase, unittest.TestCase):
    def up(self, e, **where):
        """The agents whose terminal session is there."""
        return [n for n in ("", "-coder1", "-coder2") if not e.tmux(f"auto-omp-app{n}", "has-session", check=False, **where).returncode]

    def held(self, e, call, *argv):
        """A team command that has got as far as a call of systemctl (a shell pattern), which waits: (its process, what
        lets it go on)."""
        reached, go = f"{e.tmp}/reached", f"{e.tmp}/go"
        path = e.wrap("systemctl", f'case "$*" in {call}) : >{reached}; {until_there(go)} ;; esac')
        p = subprocess.Popen([e.T, *argv], env={**e.env, "PATH": path}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(reached) or p.poll() is not None, 60, "systemctl to be called")
        return p, lambda: e.write("go", "")

    def goal_of(self, e, agent):
        return "second" if "Second goal" in e.read(e.runs, f"omp-app{agent}.goal.md") else "first"

    def sed(self, e, change, path):
        e.sh("bash", "-c", 'sed -i "$0" "$1"', change, path)

    def test_a_start_on_a_running_team_restarts_all_of_it(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_AGENT_BUDGET="3") as e:  # the budget has room for one team, not for two
            e.git_repo([item(1, "core")])
            e.team("start", e.repo, "First goal", "@" + e.write("roster", LEAD + TEAM))
            self.run_as(e, "coder2", "claim", "c1-001")
            with open(f"{e.runs}/omp-app-coder1.done", "w"):  # its terminal is still there
                pass
            said = e.team("start", e.repo, "Second goal", "@" + e.write("roster", LEAD + TEAM.splitlines()[0] + "\n")).stdout
            self.assertIn("Stopping the running team first: tester, coder1, coder2 (their claims, branches and worktrees stay).\n", said)
            self.assertNotIn("solo run", said)
            self.assertEqual(self.up(e), ["", "-coder1"])
            self.assertEqual([self.goal_of(e, a) for a in ("", "-coder1")], ["second", "second"])
            self.assertFalse(os.path.exists(f"{e.runs}/omp-app-coder1.done"))
            self.assertIn("coder2", e.team("claims").stdout)
            self.assertTrue(os.path.isdir(f"{e.repo}-coder2"))
            # The locks of a start are free again: neither the agents nor systemd have them.
            self.assertEqual([free(f) for f in (f"{e.home}/.omp/auto-team/app", f"{e.repo}/.git/auto-team/.land.lock")], [True, True])
            e.team("stop", e.repo)

    def test_a_start_with_a_roster_of_its_own_does_not_need_the_recorded_one(self):
        e = self.team(TEAM, [item(1, "core")])
        roster = f"{e.home}/.omp/auto-team/app/roster"
        if WINDOWS:
            e.sh("icacls", roster.replace("/", "\\"), "/deny", f"{os.environ['USERNAME']}:(RD)")
        else:
            os.chmod(roster, 0)
        with self.assertRaises(PermissionError):
            open(roster).close()
        r = e.team("start", e.repo, "Second goal", "@" + e.write("other", LEAD + TEAM.splitlines()[0] + "\n"))
        self.assertIn("Team of 2 running", r.stdout)
        self.assertEqual((r.stderr, self.up(e), e.read(roster)), ("", ["", "-coder1"], e.read(e.tmp, "other")))
        e.team("stop", e.repo)

    def test_a_refused_start_leaves_the_running_team_alone(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        home, start = f"{e.home}/.omp/auto-team/app", (e.T, "start", e.repo, "Second goal")

        def recorded():
            return {f: e.read(home, f) for f in os.listdir(home)}, e.read(home + ".team"), e.read(e.runs, "omp-app-coder1.goal.md")
        before = recorded()
        for why, argv, lock in (("not enough agent budget for a team of 10", (*start, "@" + e.write("ten", LEAD + "".join(f"c{n} | builder | * | Coder\n" for n in range(9)))), None),
                                ("a landing is in progress; try again when it's finished\n", start, f"{e.repo}/.git/auto-team/.land.lock"),
                                ("another start of this team is under way; try again when it has finished\n", start, home),
                                ("another start of this team is under way; try again when it has finished\n", (e.T, "resume", e.repo), home)):
            with self.subTest(why), held(lock) if lock else contextlib.nullcontext():
                r = e.sh(*argv, check=False, AUTO_AGENT_BUDGET="50" if lock else "5")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(f"auto-team: {why}", r.stderr)
                self.assertNotIn("Stopping", r.stdout)
                self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])
                self.assertEqual(recorded(), before)
        e.team("stop", e.repo)

    def test_agents_no_roster_names_any_more_are_found_and_a_solo_run_is_not(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        e.sh("git", "worktree", "add", "-q", "--detach", f"{e.repo}-mine")
        e.omp("start", f"{e.repo}-mine", "My own", AUTO_OMP_AGENTS="1")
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
        e.omp("stop", f"{e.repo}-mine")

    @linux("it waits in systemctl, or reads what systemd was told")
    def test_a_second_start_is_refused_while_one_is_under_way(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        home = f"{e.home}/.omp/auto-team/app"
        p, go = self.held(e, "*enable*omp-app-coder1.service*", "start", e.repo, "Second goal")
        files = {f: e.read(home, f) for f in os.listdir(home)}
        self.assertIn("start-failed", files)
        r = e.team("start", e.repo, "Third goal", check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: another start of this team is under way; try again when it has finished\n"))
        self.assertEqual({f: e.read(home, f) for f in os.listdir(home)}, files)
        go()
        self.assertEqual(p.wait(60), 0)
        self.assertEqual((self.up(e), self.goal_of(e, "-coder2")), (["", "-coder1", "-coder2"], "second"))
        self.assertFalse(os.path.exists(f"{home}/start-failed"))
        e.team("stop", e.repo)

    @linux("it waits in systemctl, or reads what systemd was told")
    def test_a_start_that_ends_while_it_stops_the_team_can_be_made_again(self):
        four = "".join(f"coder{n} | builder | * | Coder\n" for n in range(1, 5))
        e = self.team(four, [item(1, "core")], running=True)
        failed, land = f"{e.home}/.omp/auto-team/app/start-failed", f"{e.repo}/.git/auto-team/.land.lock"

        def up():
            return [a for a in ("", *(f"-coder{n}" for n in range(1, 5))) if not e.tmux(f"auto-omp-app{a}", "has-session", check=False).returncode]
        # Told to end while the third of five is being stopped: that one has stopped, the others work on.
        p, go = self.held(e, "*disable*omp-app-coder2.service*", "start", e.repo, "Second goal")
        self.assertEqual(up(), ["-coder2", "-coder3", "-coder4"])
        self.assertFalse(free(land))
        p.send_signal(signal.SIGTERM)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)
        with open(failed, "w") as f:  # what an autopilot whose own start was refused meanwhile writes there
            f.write("start with a plan\nauto-team: another start of this team is under way\n")
        go()
        self.assertEqual(p.wait(60), 143)
        self.assertEqual((up(), free(land)), (["-coder3", "-coder4"], True))
        command, why = e.read(failed).splitlines()
        self.assertEqual(command, f"{e.scripts}/auto-team.sh start {e.repo} @{e.home}/.omp/auto-team/app/goal.md")
        self.assertRegex(why, r"^this start ended with an error \(status 143\)")
        # One that cannot be stopped.
        e.write("bin/systemctl", f'#!/bin/sh\ncase "$*" in *disable*omp-app-coder4*) exit 1 ;; esac\nexec {shutil.which("systemctl", path=e.env["PATH"])} "$@"\n')
        r = e.team("start", e.repo, "Second goal", check=False, PATH=f"{e.tmp}/bin:{e.env['PATH']}")
        self.assertEqual((r.returncode, r.stderr), (1, "auto-team: could not stop coder4\n"))
        self.assertIn("Stopping the running team first: coder3, coder4 (", r.stdout)
        self.assertEqual(up(), ["-coder4"])
        self.assertIn("(status 1)", e.read(failed))
        # What start-failed names gets through, and all of them have the goal of the starts that did not.
        e.team("start", e.repo, f"@{e.home}/.omp/auto-team/app/goal.md")
        self.assertEqual(up(), ["", "-coder1", "-coder2", "-coder3", "-coder4"])
        self.assertEqual({self.goal_of(e, a) for a in up()}, {"second"})
        self.assertFalse(os.path.exists(failed))
        # A worktree that cannot be made, when all have stopped.
        e.write("app-new", "in the way")
        os.rename(f"{e.tmp}/app-new", f"{e.repo}-new")
        argv = "start", e.repo, "Second goal", "@" + e.write("roster", LEAD + four + "new | builder | * | Coder\n")
        self.assertNotEqual(e.team(*argv, check=False).returncode, 0)
        self.assertEqual((up(), os.path.exists(failed)), ([], True))
        os.remove(f"{e.repo}-new")
        e.team(*argv)
        self.assertEqual(up(), ["", "-coder1", "-coder2", "-coder3", "-coder4"])
        e.team("stop", e.repo)

    def another(self, e, path):
        """Another repository, which e then stands in; returns the one before."""
        before, e.repo = e.repo, path
        os.makedirs(path)
        e.git_repo([item(1, "core")])
        return before

    def test_a_start_leaves_a_team_of_another_repository_of_the_same_name_alone(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        home = f"{e.home}/.omp/auto-team/app"

        def recorded():
            return ({f: e.read(home, f) for f in os.listdir(home)}, e.read(home + ".team"),
                    {f: e.read(e.runs, f) for f in os.listdir(e.runs) if f.endswith((".dir", ".env", ".goal.md"))}, e.read(e.home, ".fake-systemd/calls"))
        before, roster = recorded(), "@" + e.write("other", LEAD + TEAM)
        first = self.another(e, f"{e.home}/y/app")
        for gone, runs_in in (("", first), ("omp-app", f"{first}-coder1")):  # and with its integrator stopped
            with self.subTest(runs_in):
                if gone:
                    e.omp("stop", first)
                    before = recorded()
                r = e.team("start", e.repo, "Second goal", roster, check=False)
                self.assertEqual((r.returncode, "Stopping" in r.stdout), (1, False))
                self.assertIn(f"is running in {full(runs_in)}, ", r.stderr)
                self.assertEqual(self.up(e), ([] if gone else [""]) + ["-coder1", "-coder2"])
                self.assertEqual(recorded(), before)
                self.assertFalse(os.path.exists(f"{e.repo}-coder1"))
        e.team("stop", first)

    def test_a_repository_that_has_moved_can_be_started_at_its_new_place(self):
        e = self.team(TEAM, [item(1, "core")], running=not WINDOWS)  # the worktrees stay where they are. Windows moves no directory that an agent stands in
        os.mkdir(f"{e.home}/new")
        os.rename(e.repo, f"{e.home}/new/app")
        e.repo = f"{e.home}/new/app"
        e.team("start", e.repo, "Second goal")
        self.assertEqual([e.read(e.runs, f"omp-app{a}.dir").replace(os.sep, "/") for a in self.up(e)], [f"{full(e.repo)}{a}\n" for a in ("", "-coder1", "-coder2")])
        self.assertEqual({self.goal_of(e, a) for a in self.up(e)}, {"second"})
        e.team("stop", e.repo)

    def test_a_resume_after_auto_omp_has_moved_is_refused(self):
        """The agents' goals and what asks for their models have the old path. Only start writes them anew."""
        there = full(tempfile.mkdtemp(prefix="wit"))
        self.addCleanup(shutil.rmtree, there, ignore_errors=True)
        shutil.copytree(ROOT, f"{there}/one", ignore=lambda _, names: [n for n in names if n in (".git", "docs", "tests", ".superpowers", "__pycache__")])
        e = Env(scripts=f"{there}/one", FAKE_OMP_IDLE="1", AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PREFLIGHT="0")
        self.addCleanup(e.__exit__)
        e.git_repo([item(1, "core")])
        home, agents = f"{e.home}/.omp/auto-team/app", ["", "-coder1", "-coder2"]

        def files():
            return {f: e.read(d, f) for d in (home, e.runs) for f in os.listdir(d) if not f.endswith((".log", ".jsonl"))}

        def routers():
            return [re.search("(?m)^ROUTER=.*", e.read(e.runs, f"omp-app{a}.env"))[0] for a in agents]

        def version(scripts):
            e.scripts = scripts
            if WINDOWS:
                with open(f"{e.tmp}/fakes/T.to", "w") as f:
                    f.write(f"{scripts}/autoteam".replace("\\", "/"))
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM))
        e.team("stop", e.repo)
        version(ROOT)
        e.team("resume", e.repo)  # what another version has started, and it is still there
        self.assertEqual((self.up(e), ["/one/" in r for r in routers()]), (agents, [True] * 3))
        e.team("stop", e.repo)
        os.rename(f"{there}/one", f"{there}/two")
        hook = f"{e.repo}/.git/hooks/pre-commit"
        ours = e.read(hook)
        with open(hook, "w") as f:  # as a team has it that no other version has resumed
            f.write(f"#!/bin/sh\n# auto-team batch guard\nexec {there}/one/gone __batch-guard\n")
        before = files()
        r = e.team("resume", e.repo, check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        gone, command = f"{there}/one/{'autoteam' if WINDOWS else 'auto-team.sh'}", f"{e.SELF} start {full(e.repo)} @{home}/goal.md"
        self.assertRegex(r.stderr, rf"^auto-team: .*{re.escape(gone)} .*'{re.escape(command)}'")
        self.assertEqual((files(), self.up(e), e.pilot_on()), (before, [], False))
        self.assertEqual(e.read(hook), ours)  # commits in the repository work again
        r = e.team("retry", e.repo, "coder1", check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertRegex(r.stderr, rf"^auto-team: .*{re.escape(gone)} .*'{re.escape(command)}'")
        self.assertEqual((files(), self.up(e)), (before, []))
        # Only what that agent itself was started with counts.
        self.sed(e, "s#/one/#/two/#g", f"{e.runs}/omp-app-coder1.env")
        self.assertEqual(e.team("retry", e.repo, "coder1").stdout, "started coder1 again\n")
        # The command of a start that did not get through names the old program too. Its goal need not be the recorded one: a start may be refused before that.
        old = gone if not WINDOWS else f"python {gone}"
        for program, goal, shown in ((old, f"@{e.tmp}/goal.md", f"{e.SELF} start {full(e.repo)} @{e.tmp}/goal.md"),
                                     (old, f"@{e.tmp}/my goal.md", f'{e.SELF} start {full(e.repo)} "@{e.tmp}/my goal.md"'),  # as an older version wrote it
                                     (old, f'"@{e.tmp}/my goal.md"', f'{e.SELF} start {full(e.repo)} "@{e.tmp}/my goal.md"'),
                                     (old.replace("/one/", "/two/"), f"@{e.tmp}/goal.md", None)):
            with self.subTest(goal):
                recorded = f"{program} start {full(e.repo)} {goal}"
                with open(f"{home}/start-failed", "w") as f:
                    f.write(f"{recorded}\nauto-team: no room\n")
                self.assertIn(f"'{shown or recorded}' starts the team", e.team("resume", e.repo).stdout)
                self.assertIn(f"fix that, then: {shown or recorded}\n", e.team("status", e.repo).stdout)
        r = e.sh("bash", "-c", command)
        self.assertIn("Team of 3 running", r.stdout)
        self.assertEqual((self.up(e), [there in r for r in routers()]), (agents, [False] * 3))
        self.assertNotIn(there, e.read(home, "coder1.md"))
        e.team("stop", e.repo)
        self.assertEqual(e.team("resume", e.repo).stdout.count("Resumed "), 3)
        e.team("stop", e.repo)

    def test_a_path_in_a_command_is_one_word_of_a_shell(self):
        for plain in "/home/me/my-app_1.2~x", "@C:/code/app/docs/goals/cycle-1/GOAL.md", "/home/jürgen/app", "@/a+b=c%d:e":
            self.assertEqual(texts.typed(plain), plain)
        for odd in "/my app", "@C:/my code/GOAL.md", "/it's", "/a&b;c", "/a(1)", '/say "hi"', "/$HOME/`x`", "/back\\slash n", "/*", "/a,b", "#x":
            with self.subTest(odd):
                word = texts.typed(odd)
                self.assertEqual(word[0] + word[-1], '""')
                self.assertEqual(subprocess.run([shutil.which("bash"), "-c", f" printf %s {word}"], stdout=subprocess.PIPE).stdout.decode(), odd)

    @linux("links need a right on Windows that few have")
    def test_a_repository_with_an_odd_name_behind_a_link(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            os.mkdir(f"{e.home}/real")
            os.symlink(f"{e.home}/real", f"{e.home}/link")
            self.another(e, f"{e.home}/link/my app's ü")
            runs = ["omp-my_app_s", "omp-my_app_s___-coder1", "omp-my_app_s___-coder2"]

            def up():
                return [r for r in runs if not e.tmux(f"auto-{r}", "has-session", check=False).returncode]
            e.team("start", e.repo, "First goal", "@" + e.write("roster", LEAD + TEAM))
            self.assertEqual(up(), runs)
            shutil.rmtree(f"{e.repo}-coder2")
            e.sh("git", "worktree", "prune")
            said = e.team("start", e.repo, "Second goal", "@" + e.write("roster", LEAD + TEAM.splitlines()[0] + "\n")).stdout
            self.assertIn("Stopping the running team first: tester, coder1, coder2 (", said)
            self.assertEqual(up(), runs[:2])
            self.assertIn("Second goal", e.read(e.runs, runs[1] + ".goal.md"))
            e.team("stop", e.repo)
            self.assertEqual(up(), [])

    def test_a_team_in_a_repository_whose_name_begins_the_same_is_left_alone(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        app = self.another(e, e.repo + "-foo")
        e.team("start", e.repo, "Of foo", "@" + e.write("foo", LEAD + TEAM))

        def foo():
            return [a for a in ("", "-coder1", "-coder2") if not e.tmux(f"auto-omp-app-foo{a}", "has-session", check=False).returncode
                    and "Of foo" in e.read(e.runs, f"omp-app-foo{a}.goal.md")]
        said = e.team("start", app, "Second goal").stdout
        self.assertIn("Stopping the running team first: tester, coder1, coder2 (", said)
        self.assertEqual(foo(), ["", "-coder1", "-coder2"])
        e.team("stop", app)
        self.assertEqual((self.up(e), foo()), ([], ["", "-coder1", "-coder2"]))
        e.team("stop", e.repo)

    def test_an_agent_whose_worktree_is_gone_is_stopped(self):
        one = LEAD + TEAM.splitlines()[0] + "\n"
        for pruned in (False, True):
            for command in ("start", "start without it", "stop", "stop without it"):
                with self.subTest(command, pruned=pruned):
                    e = self.team(TEAM, [item(1, "core")], running=True)
                    shutil.rmtree(f"{e.repo}-coder2", ignore_errors=WINDOWS)  # there the directory itself stays, empty, while the agent stands in it
                    if pruned:
                        e.sh("git", "worktree", "prune")
                    if command.startswith("start"):
                        r = e.team("start", e.repo, "Second goal", "@" + e.write("roster", one if "without" in command else LEAD + TEAM))
                        self.assertIn("Stopping the running team first: tester, coder1, coder2 (", r.stdout)
                        self.assertEqual(self.up(e), ["", "-coder1"] + ["-coder2"] * ("without" not in command))
                        self.assertEqual({self.goal_of(e, a) for a in self.up(e)}, {"second"})
                        self.assertEqual(os.path.exists(f"{e.repo}-coder2/.git"), "without" not in command)
                        e.team("stop", e.repo)
                    else:
                        if "without" in command:
                            with open(f"{e.home}/.omp/auto-team/app/roster", "w") as f:
                                f.write(one)
                        self.assertEqual(e.team("stop", e.repo).stderr, "")
                    self.assertEqual(self.up(e), [])

    def test_an_agent_that_does_not_start_is_said_with_the_reason(self):
        e = self.team(TEAM, [item(1, "core")])
        e.omp("start", f"{e.repo}-coder1", "My own", AUTO_OMP_AGENTS="1")  # a solo run in that agent's worktree
        r = e.team("start", e.repo, "Second goal")
        attach = f"— attach with: {e.scripts}/auto-omp.sh attach {e.repo}-coder1 "
        if WINDOWS:
            attach = ": watch it with  & '{}' attach '{}'  ".format(*(p.replace("/", "\\") for p in (e.RUNNER[-1], full(f"{e.repo}-coder1"))))
        self.assertIn(f"coder1 did not start: auto-omp: already running{'' if WINDOWS else ' '}{attach}(or stop it first)\n", r.stdout)
        self.assertEqual([self.goal_of(e, a) for a in ("", "-coder1", "-coder2")], ["second", "first", "second"])
        self.assertIn(f"Team of 2 running on {full(e.repo)}. ", r.stdout)
        self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed"))
        e.team("stop", e.repo)

    def test_a_start_without_its_integrator_is_no_start(self):
        e = self.team(TEAM, [item(1, "core")], running=True)
        home, reason = f"{e.home}/.omp/auto-team/app", "auto-team: lead did not start: auto-omp: AUTO_OMP_MODEL must be <provider>/<model> (see 'omp models')"
        started = e.read(home, "started")
        r = e.team("start", e.repo, "Second goal", check=False, AUTO_OMP_MODEL="x")
        self.assertEqual((r.returncode, r.stderr), (1, reason + "\n"))
        self.assertIn("Stopping the running team first: tester, coder1, coder2 (", r.stdout)
        self.assertNotIn("Team of", r.stdout)
        self.assertNotIn("coder1 did not start", r.stdout)
        self.assertEqual((self.up(e), self.goal_of(e, "-coder1"), e.read(home, "started")), ([], "first", started))
        command, *why = e.read(home, "start-failed").splitlines()
        self.assertEqual((command, why[0]), (f"{e.SELF} start {full(e.repo)} @{home}/goal.md", reason))
        with self.subTest("status"):
            self.assertIn("problem: autopilot: the team did not start: " + reason, e.team("status", e.repo).stdout)
        self.assertIn("Team of 3 running", e.team("start", e.repo, f"@{home}/goal.md").stdout)
        self.assertEqual((self.up(e), os.path.exists(f"{home}/start-failed")), (["", "-coder1", "-coder2"], False))
        e.team("stop", e.repo)

    def test_a_solo_run_that_has_ended_makes_room_for_the_integrator(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            e.omp("start", e.repo, "My own")
            with open(f"{e.runs}/omp-app.done", "w"):  # its terminal waits for Enter
                pass
            said = e.team("start", e.repo, "Second goal", "@" + e.write("roster", LEAD + TEAM)).stdout
            self.assertIn("Stopping the solo run 'omp-app' (", said)
            self.assertNotIn("Stopping the running team", said)
            self.assertEqual((self.up(e), self.goal_of(e, "")), (["", "-coder1", "-coder2"], "second"))
            e.team("stop", e.repo)

    def test_a_cancelled_gatekeeper_leaves_no_lock(self):
        e = self.team(TEAM + "keeper | gatekeeper | * | Lands\n", [item(1, "core")], running=True)
        e.team("cancel", e.repo, "keeper")
        self.assertTrue(free(f"{e.repo}/.git/auto-team/.land.lock"))
        e.team("stop", e.repo)

    @linux("it waits in systemctl, or reads what systemd was told")
    def test_a_cancel_holds_the_landing_lock_until_the_agent_has_stopped(self):
        e = self.team(TEAM + "keeper | gatekeeper | * | Lands\n", [item(1, "core")], running=True)
        free = ("flock", "-n", f"{e.repo}/.git/auto-team/.land.lock", "true")
        p, go = self.held(e, "*disable*", "cancel", e.repo, "keeper")
        self.assertEqual(e.sh(*free, check=False).returncode, 1)
        p.send_signal(signal.SIGTERM)
        with self.assertRaises(subprocess.TimeoutExpired):  # it only notes the signal: the lock is still held
            p.wait(1)
        self.assertEqual(e.sh(*free, check=False).returncode, 1)
        go()
        self.assertEqual(p.wait(60), -signal.SIGTERM)
        self.assertNotEqual(e.tmux("auto-omp-app-keeper", "has-session", check=False).returncode, 0)
        e.sh(*free)
        e.team("stop", e.repo)

    def test_how_many_arguments_a_command_takes(self):
        e = self.team(TEAM, [item(1, "core")])
        route = "route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]"
        for usage, *argv in ((route, "route"), (route, "route", e.repo, "coder1"), (route, "route", e.repo, ""),
                             (route, "route", e.repo, "coder1", "auto", "more"), ("cancel <repo> <agent>", "cancel", e.repo),
                             ("retry <repo> <agent>", "retry", e.repo), ("budget [N]", "budget", "")):
            with self.subTest(argv):
                r = e.team(*argv, check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: usage: {e.SELF} {usage}\n"))
        for says, *argv in (("'' is neither a tier nor a <provider/model>", "route", e.repo, "coder1", ""),
                            ("no agent '' in this team (agents: lead coder1 coder2)", "route", e.repo, "", "auto"),
                            ("coder1 isn't running", "cancel", e.repo, "coder1", "more")):
            with self.subTest(argv):
                r = e.team(*argv, check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: {says}\n"))
        e.team("budget", "7", "more")
        self.assertEqual(e.read(e.home, ".config/auto-omp/budget"), "7\n")

    def test_the_old_and_the_new_program_run_one_team(self):
        """Only with OLD_TEAM set (the auto-team.sh of before) are these two programs; without it one does it all."""
        for order in (1, -1):
            with Env(FAKE_OMP_IDLE="1") as e, self.subTest(new_first=order < 0):
                first, then = (os.environ.get("OLD_TEAM") or e.T, e.T)[::order]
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

    def test_a_start_told_to_end_holds_the_autopilot_and_can_be_made_again(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            many = "".join(f"c{n} | builder | * | C\n" for n in range(7))  # more than six start two seconds apart
            argv = ["start", e.repo, "Build it", "@" + e.write("roster", LEAD + many)]
            p = subprocess.Popen([e.T, *argv], cwd=e.repo, env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(p.kill)
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app-c1.dir"), 40, "the third agent")
            tell(p)
            self.assertEqual(p.wait(20), 143)
            home = f"{e.home}/.omp/auto-team/app"
            command, *why = e.read(home, "start-failed").splitlines()
            self.assertEqual(command, f"{e.SELF} start {full(e.repo)} @{home}/goal.md")
            self.assertRegex("\n".join(why), r"^this start ended with an error \(status 143\) before every agent was running")
            self.assertEqual([f for f in os.listdir(home) if f.endswith(".new")], [])
            e.team(*argv)
            self.assertFalse(os.path.exists(f"{home}/start-failed"))
            self.assertEqual(len([f for f in os.listdir(e.runs) if f.endswith(".dir")]), 8)
            e.team("stop", e.repo)

    @linux("a python3 that a version manager puts first")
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

    def test_a_start_goes_on_when_nobody_reads_which_agents_have_started(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            roster = e.write("roster", LEAD + TEAM + "@remind-every 3\n")  # a second warning, after the one about origin
            e.team("start", e.repo, "Build it", "@" + roster)  # makes the worktrees: that is said by the start itself
            e.team("stop", e.repo)
            r = e.sh("bash", "-c", '"$@" | head -1; echo ${PIPESTATUS[0]}', "_", e.T, "start", e.repo, "Build it")
            self.assertRegex(r.stdout, r"\Awarn .*\n141\n\Z")  # it ends of the last line, when all is done
            self.assertEqual((r.stderr, self.up(e)), ("", ["", "-coder1", "-coder2"]))
            self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed"))
            e.team("stop", e.repo)

    @linux("open files that are handed on")
    def test_a_goal_may_come_through_a_pipe(self):
        e = self.team(TEAM, [item(1, "core")])
        for how in ('printf "Piped\\r\\n\\n" | "$0" start "$1" @/dev/stdin', '"$0" start "$1" @<(printf "Piped\\r\\n\\n")'):
            with self.subTest(how):
                e.sh("bash", "-c", how, f"{e.scripts}/auto-team.sh", e.repo)
                with open(f"{e.home}/.omp/auto-team/app/coder1.md", "rb") as f:
                    self.assertTrue(f.read().endswith(b"\n\nPiped\r\n\n"))
                e.team("stop", e.repo)

    @linux("links need a right on Windows that few have")
    def test_a_link_on_main_does_not_lead_the_env_file_out_of_a_worktree(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            e.sh("bash", "-c", f"git switch -q main && ln -s {e.tmp}/outside .env && git add -f .env && git commit -qm link && rm .env && echo KEY=1 >.env")
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"{e.repo}-coder1/.env", r.stderr)
            self.assertEqual((os.path.exists(f"{e.tmp}/outside"), self.up(e)), (False, []))
            self.assertIn("(status 1)", e.read(e.home, ".omp/auto-team/app/start-failed"))

    @linux("ulimit, umask and file modes")
    def test_an_env_file_that_cannot_be_copied_whole_is_not_there(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            keys = "KEY=1\n" * 400000
            with open(f"{e.repo}/.env", "w") as f:
                f.write(keys)
            argv = [f"{e.scripts}/auto-team.sh", "start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM)]
            r = e.sh("bash", "-c", 'ulimit -f 1000; "$@"', "_", *argv, check=False)  # as on a full disk: 1 MB and no more
            self.assertEqual((r.returncode, self.up(e)), (1, []), r.stderr)
            self.assertIn("(status 1)", e.read(e.home, ".omp/auto-team/app/start-failed"))
            self.assertFalse(os.path.exists(f"{e.repo}-coder1/.env"))  # the next start would leave it as it is
            e.sh(*argv)
            self.assertEqual(e.read(f"{e.repo}-coder1/.env"), keys)
            e.team("stop", e.repo)

    @linux("ulimit, umask and file modes")
    def test_a_goal_that_cannot_be_written_is_not_one_that_cannot_be_read(self):
        e = self.team(TEAM, [item(1, "core")])
        home = f"{e.home}/.omp/auto-team/app"
        goal = e.write("goal", "Build it\n")
        os.chmod(home, 0o555)
        self.addCleanup(os.chmod, home, 0o755)
        r = e.team("start", e.repo, "@" + goal, check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: [Errno 13] Permission denied: '{home}/starting'\n"))
        os.chmod(home, 0o755)
        r = e.team("start", e.repo, f"@{e.tmp}/nothing", check=False)
        self.assertEqual((r.returncode, r.stderr), (1, f"auto-team: cannot read {e.tmp}/nothing\n"))

    @linux("ulimit, umask and file modes")
    def test_copies_have_the_mode_that_the_caller_s_umask_allows(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo([item(1, "core")])
            roster, goal, env = e.write("roster", LEAD + TEAM), e.write("goal", "Build it"), f"{e.repo}/.env"
            with open(env, "w") as f:
                f.write("KEY=1\n")
            home = f"{e.home}/.omp/auto-team/app"
            copies = f"{home}/roster", f"{home}/goal.md", f"{e.repo}-coder1/.env"
            for mode, umask, copied in ((0o644, "077", 0o600), (0o440, "022", 0o440)):
                with self.subTest(umask=umask):
                    for f in (roster, goal, env):
                        os.chmod(f, mode)
                    e.sh("bash", "-c", f'umask {umask}; "$@"', "_", f"{e.scripts}/auto-team.sh", "start", e.repo, "@" + goal, "@" + roster)
                    self.assertEqual([oct(os.stat(f).st_mode & 0o777) for f in copies], [oct(copied)] * 3)
                    e.team("stop", e.repo)
                    os.remove(copies[2])

    def test_what_tells_a_start_or_a_resume_to_end_waits_until_the_autopilot_runs(self):
        for command in "start", "resume":
            with self.subTest(command):
                e = self.team(TEAM, [item(1, "core")])
                self.sed(e, "s/^AUTOPLAN=.*/AUTOPLAN=1/", f"{e.home}/.omp/auto-team/app.team")
                e.env["AUTO_TEAM_AUTOPLAN"] = ""
                p, go = self.held(e, asks("start", "pilot"), command, e.repo, *["Build it"] * (command == "start"))
                tell(p)
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(1)
                go()
                self.assertEqual(p.wait(60), 143)
                self.assertTrue(e.pilot_on())
                self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed"))
                e.team("stop", e.repo)

    def test_a_start_ends_when_systemd_refuses_the_autopilot(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_AUTOPLAN="1") as e:
            e.git_repo([item(1, "core")])
            path = e.wrap("systemctl", f'case "$*" in {asks("set up", "pilot")}) echo "no $1" >&2; exit 5 ;; esac')
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM), check=False, PATH=path)
            self.assertEqual((r.returncode, r.stderr), (5, f"no {'/create' if WINDOWS else '--user'}\n"))
            self.assertNotIn("Team of", r.stdout)
            self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])  # the team works, with nobody to plan the next cycle
            self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed"))
            e.team("stop", e.repo)

    def test_a_resume_ends_when_systemd_refuses_the_autopilot(self):
        e = self.team(TEAM, [item(1, "core")])
        self.sed(e, "s/^AUTOPLAN=.*/AUTOPLAN=1/", f"{e.home}/.omp/auto-team/app.team")
        cases = [(asks("set up", "pilot"), 5, "no /create\n" if WINDOWS else "no --user enable -q --now auto-team-pilot@app.service\n")]
        if not WINDOWS:
            os.remove(f"{e.home}/.config/systemd/user/auto-team-heavy.slice")
            cases.insert(0, ("*daemon-reload", 4, "no --user daemon-reload\n"))
        for refused, status, says in cases:
            with self.subTest(refused):  # for the slice alone it does not matter, and nothing is said
                path = e.wrap("systemctl", f'case "$*" in {refused}) echo "no {"$1" if WINDOWS else "$*"}" >&2; exit {status} ;; esac')
                r = e.team("resume", e.repo, check=False, PATH=path)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (status, "", says))
                self.assertEqual(self.up(e), [])

    def test_a_resume_leaves_the_projects_hooks_alone(self):
        e = self.team(TEAM, [item(1, "core")])
        hooks = f"{e.repo}/.git/hooks"
        ours = e.read(hooks, "pre-commit")
        self.assertIn("auto-team batch guard", ours)

        def resumed(commit, merge):
            for name, text in (("pre-commit", commit), ("pre-merge-commit", merge)):
                with open(f"{hooks}/{name}", "w") as f:
                    f.write(text)
            e.team("resume", e.repo)
            e.team("stop", e.repo)
            return e.read(hooks, "pre-commit"), e.read(hooks, "pre-merge-commit")
        self.assertEqual(resumed("#!/bin/sh\n", "# auto-team batch guard, an older one\n"), ("#!/bin/sh\n", ours))
        e.sh("git", "config", "core.hooksPath", "")  # as good as none
        self.assertEqual(resumed("# auto-team batch guard, an older one\n", ours), (ours, ours))
        e.sh("git", "config", "core.hooksPath", "own")
        self.assertEqual(resumed("# auto-team batch guard, an older one\n", ours), ("# auto-team batch guard, an older one\n", ours))

    @linux("Windows moves no directory that an agent stands in; tests/windows has its own")
    def test_a_stop_after_the_repository_has_moved(self):
        for again in (False, True):  # whether something has made the old path again
            with self.subTest(again=again):
                e = self.team(TEAM, [item(1, "core")], running=True)
                self.sed(e, "s/^AUTOPLAN=.*/AUTOPLAN=1/", f"{e.home}/.omp/auto-team/app.team")
                e.team("resume", e.repo)
                pilot = f"{e.home}/.fake-systemd/auto-team-pilot@app.service"
                self.assertTrue(os.path.exists(pilot))
                os.mkdir(f"{e.home}/new")
                os.rename(e.repo, f"{e.home}/new/app")
                if again:
                    os.mkdir(e.repo)
                r = e.team("stop", f"{e.home}/new/app", cwd=e.home, check=False)
                self.assertEqual((r.returncode, r.stderr), (0, ""))
                self.assertEqual((self.up(e, cwd=e.home), os.path.exists(pilot)), ([], False))

    @linux("it waits in systemctl, or reads what systemd was told")
    def test_a_resume_told_to_end_finishes_the_agent_it_is_at(self):
        e = self.team(TEAM, [item(1, "core")])
        p, go = self.held(e, "*restart*auto-omp@omp-app.service*", "resume", e.repo)
        p.send_signal(signal.SIGTERM)
        with self.assertRaises(subprocess.TimeoutExpired):  # it only notes the signal
            p.wait(1)
        go()
        self.assertEqual(p.wait(60), 143)
        self.assertEqual(p.stdout.read(), b"Resumed 'omp-app'\n")
        self.assertEqual(self.up(e), [""])
        e.team("stop", e.repo)

    def test_a_terminal_server_that_outlived_its_session_is_no_agent(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_AGENT_BUDGET="3") as e:
            e.git_repo([item(1, "core")])
            start = "start", e.repo, "x", "@" + e.write("roster", LEAD + TEAM)
            e.team(*start)
            self.assertIn("in use: 3\n", e.team("budget").stdout)
            e.team("stop", e.repo)
            for a in ("-coder1", "-coder2"):
                e.tmux(f"auto-omp-app{a}", "start-server", ";", "set-option", "-s", "exit-empty", "off")
                self.assertNotEqual(e.tmux(f"auto-omp-app{a}", "has-session", check=False).returncode, 0)
                self.assertEqual(e.tmux(f"auto-omp-app{a}", "show-options", "-sv", "exit-empty").stdout, "off\n")  # the server is there
            self.assertIn("in use: 0\n", e.team("budget").stdout)
            self.assertNotIn("Stopping the running team", e.team(*start).stdout)
            self.assertEqual(self.up(e), ["", "-coder1", "-coder2"])
            e.team("stop", e.repo)

    def test_a_session_of_the_agents_own_on_its_server(self):
        """It counts as the solo runners count it (agent-budget.sh): if its name begins with the run's, which is all tmux looks at."""
        with Env(FAKE_OMP_IDLE="1", AUTO_AGENT_BUDGET="3") as e:
            e.git_repo([item(1, "core")])
            start = "start", e.repo, "x", "@" + e.write("roster", LEAD + TEAM)
            e.team(*start)
            e.team("stop", e.repo)
            for own, used in (("omp-app-coder1-tests", 0 if WINDOWS else 1), ("0", 0)):  # (psmux takes only the name itself.) An agent's own "tmux new -d", still there when its run has gone
                e.tmux("auto-omp-app-coder1", "kill-server", check=False)
                time.sleep(0.5)
                e.tmux("auto-omp-app-coder1", "new-session", "-d", "-s", own, "sleep 300")
                with self.subTest(own):
                    self.assertIn(f"in use: {used}\n", e.team("budget").stdout)
            self.assertNotIn("Stopping the running team", e.team(*start).stdout)
            self.assertEqual(e.tmux("auto-omp-app-coder1", "has-session", "-t", "=omp-app-coder1", check=False).returncode, 0)
            e.team("stop", e.repo)

    def test_a_start_when_only_an_agents_own_session_is_left(self):
        # The unit is still active: to auto-omp.sh, which would refuse the agent, it is running.
        e = self.team(TEAM, [item(1, "core")], running=True)
        agents = "", "-coder1", "-coder2"
        for a in ("", "-coder1"):
            e.tmux(f"auto-omp-app{a}", "new-session", "-d", "-s", f"omp-app{a}-tests", "sleep 300")
            e.tmux(f"auto-omp-app{a}", "kill-session", "-t", f"=omp-app{a}")
        said = e.team("start", e.repo, "Second goal").stdout
        self.assertNotIn("did not start", said)
        self.assertEqual([a for a in agents if not e.tmux(f"auto-omp-app{a}", "has-session", "-t", f"=omp-app{a}", check=False).returncode], list(agents))
        self.assertEqual({self.goal_of(e, a) for a in agents}, {"second"})
        e.team("stop", e.repo)

    def test_a_budget_that_is_no_number_says_what_it_takes(self):
        with Env(AUTO_AGENT_BUDGET="many") as e:
            r = e.team("budget", check=False)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertEqual(r.stderr, "auto-team: the agent budget is 'many' (from AUTO_AGENT_BUDGET), but it takes a whole number of agents\n")

    def test_a_budget_file_counts_if_it_is_there(self):
        with Env(AUTO_AGENT_BUDGET="") as e:
            file = f"{e.home}/.config/auto-omp/budget"
            os.makedirs(file)  # one that cannot be read
            self.assertEqual(e.team("budget").stdout, "agent budget: 4 (default)\nin use: 0\n")
            os.rmdir(file)
            self.assertEqual(e.team("budget").stdout, "agent budget: 4 (default)\nin use: 0\n")
            for text in ("", " \n"):
                with self.subTest(text):
                    with open(file, "w") as f:
                        f.write(text)
                    r = e.team("budget", check=False)
                    self.assertEqual((r.returncode, r.stdout, r.stderr),
                                     (1, "", f"auto-team: the agent budget is '' (from {file}), but it takes a whole number of agents\n"))
            e.team("budget", "7")
            self.assertEqual(e.team("budget").stdout, f"agent budget: 7 (from {file})\nin use: 0\n")

    def test_what_fits_the_budget_is_what_the_solo_runners_say(self):
        with Env() as e:
            for d, server, name, settings in ((e.runs, "auto-", "omp-a", "AGENTS=3\n"), (e.runs, "auto-", "omp-b", "OMP_BIN=x\n"),
                                              (f"{e.home}/.claude-auto/auto-claude", "auto-claude-", "c", "AGENTS=2\n")):
                os.makedirs(d, exist_ok=True)
                with open(f"{d}/{name}.env", "w") as f:
                    f.write(settings)
                e.tmux(server + name, "new-session", "-d", "-s", name, "sleep 300")
            for want, but, most, fits in ((1, "", "10", True), (2, "", "10", False), (5, "omp:omp-b", "10", True), (6, "omp:omp-b", "10", False),
                                          (3, "claude:c", "10", True), (4, "claude:c", "10", False)):
                with self.subTest(want=want, but=but):
                    asked = [e.sh(*argv, str(want), but, check=False, AUTO_AGENT_BUDGET=most) for argv in (
                        ("bash", "-c", f'source "{ROOT}/agent-budget.sh"; check_budget "$@"', "_"),
                        (sys.executable, "-B", "-c", f"import sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam.budget import fits\n"
                                                     "sys.exit(not fits(int(sys.argv[1]), sys.argv[2:]))"))]
                    old, new = ((r.returncode, r.stdout, r.stderr) for r in asked)
                    self.assertEqual(new, old)
                    self.assertEqual(new[0], 0 if fits else 1)

    def test_an_override_keeps_the_others(self):
        e = self.team(TEAM, [item(1, "core")])
        with open(os.path.join(e.home, ".omp/auto-team/app/roster"), "a") as f:
            f.write("@model strong fake/strong\n@model fast\n")
        overrides = os.path.join(e.home, ".omp/auto-team/app/overrides")
        with open(overrides, "w") as f:
            f.write("tester\tfake/a\ncoder1\tfake/b")  # edited by hand: the last line has no end
        e.team("route", e.repo, "coder2", "strong")
        self.assertEqual(e.read(overrides), "tester\tfake/a\ncoder1\tfake/b\ncoder2\tstrong\n")
        r = e.team("route", e.repo, "coder2", "fast", check=False)
        self.assertEqual(r.stderr, "auto-team: the roster has no '@model fast <provider/model>' line\n")

    def test_a_model_on_the_first_line_after_a_mark_is_found(self):
        e = self.team(TEAM, [item(1, "core")])
        with open(f"{e.home}/.omp/auto-team/app/roster", "r+") as f:
            text = f.read()
            f.seek(0)
            f.write("\ufeff@model strong fake/strong\n" + text)
        self.assertRegex(e.team("route", e.repo, "coder2", "strong").stdout, r"(?m)^coder2 .* fake/strong ")
        self.assertTrue(route.read(f"{e.home}/.omp/auto-team/app/roster").startswith("@model "))  # as status and the view read it

    @linux("it names its process through /proc; tests/windows has its own")
    def test_fresh_ends_the_session_that_asks(self):
        e = self.team(TEAM, [item(1, "core")])
        run = f"{e.runs}/omp-app-coder1"
        for delay, seconds in (("1", 1), ("", 5)):  # an empty one is none
            with self.subTest(delay):
                with open(f"{run}.started", "w"):
                    pass
                session = e.write("session.py", "import subprocess, sys, time\nopen('/proc/self/comm', 'w').write('omp')\n"
                                                "subprocess.run([*sys.argv[1:]], check=True)\ntime.sleep(60)\n")
                p = subprocess.Popen([sys.executable, session, f"{e.scripts}/auto-team.sh", "fresh", delay], cwd=f"{e.repo}-coder1", env=e.env,
                                     stdout=subprocess.PIPE, text=True)
                self.addCleanup(p.kill)
                out = p.communicate(timeout=40)[0]
                self.assertEqual((p.returncode, out), (-15, f"This session ends in {seconds} s; a fresh one starts from your role goal "
                                                            "(your claims, branches and inbox carry over). Start nothing new now.\n"))
                self.assertEqual((e.read(f"{run}.ending"), os.path.exists(f"{run}.started")), (f"{p.pid}\n", False))

    def test_fresh_inside_git_says_what_git_says(self):
        e = self.team(TEAM, [item(1, "core")])
        r = e.team("fresh", "", cwd=os.path.join(e.repo, ".git"))
        self.assertEqual((r.stdout, r.stderr), ("(not running under auto-omp: no fresh session)\n", "fatal: this operation must be run in a work tree\n"))

    def test_a_new_agent_without_a_worktree_ends_advisors(self):
        e = self.team(TEAM, [item(1, "core")])
        with open(os.path.join(e.home, ".omp/auto-team/app/roster"), "a") as f:
            f.write("coder3 | builder | * | Coder\n")
        r = e.team("advisors", e.repo, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((r.stdout, r.stderr), ("", f"fatal: cannot change to '{full(e.repo)}-coder3': No such file or directory\n"))
        self.assertFalse(os.path.exists(f"{e.repo}-coder3"))  # start would take it for the worktree

    def test_advisors_of_a_roster_that_start_has_not_checked(self):
        e = self.team(TEAM, [item(1, "core")])
        with open(os.path.join(e.home, ".omp/auto-team/app/roster"), "a") as f:
            f.write("@advisor * fake/fast\n@advisor-every 05\n")
        e.team("advisors", e.repo)
        builder = e.read(f"{e.repo}-coder1/.omp/WATCHDOG.yml")
        self.assertIn("    reviewInterval: 05\n", builder)
        self.sed(e, "s/coder1 | builder/coder1 | coder/", os.path.join(e.home, ".omp/auto-team/app/roster"))
        os.remove(f"{e.repo}-coder1/.omp/WATCHDOG.yml")
        e.team("advisors", e.repo)
        self.assertEqual(e.read(f"{e.repo}-coder1/.omp/WATCHDOG.yml"), builder)
        self.assertEqual(e.read(e.repo, ".git/info/exclude").count("/.omp/\n"), 1)

    def test_a_role_is_read_as_bash_read_it(self):
        with Env() as e:
            sys.path.insert(0, ROOT)
            self.addCleanup(sys.path.remove, ROOT)
            from autoteam.roster import Roster
            for written, role in (("Role |", "Role"), ("Role | ", "Role "), ("a | b |", "a | b |"), ("|", ""), ("||", "||"),
                                  ("Role\u00a0", "Role\u00a0"), ("Role\u3000", "Role")):
                with self.subTest(written):
                    self.assertEqual(Roster(e.write("roster", f"one | builder | core | {written}\n")).agents[0].role, role)


if __name__ == "__main__":
    unittest.main()
