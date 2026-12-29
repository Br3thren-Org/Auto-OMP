"""What starting and stopping a team does that no other test covers."""
import os
import shutil
import signal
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

    def test_a_cancel_holds_the_landing_lock_until_the_agent_has_stopped(self):
        e = self.team(TEAM + "keeper | gatekeeper | * | Lands\n", [item(1, "core")], running=True)
        reached, go, free = f"{e.tmp}/reached", f"{e.tmp}/go", ("flock", "-n", f"{e.repo}/.git/auto-team/.land.lock", "true")
        os.mkdir(f"{e.tmp}/bin")
        os.chmod(e.write("bin/systemctl", f'#!/bin/sh\ncase "$*" in *disable*) : >{reached}; until [ -e {go} ]; do sleep 0.1; done ;; esac\n'
                                          f'exec {shutil.which("systemctl", path=e.env["PATH"])} "$@"\n'), 0o755)
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "cancel", e.repo, "keeper"], env={**e.env, "PATH": f"{e.tmp}/bin:{e.env['PATH']}"},
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(reached) or p.poll() is not None, 60, "the stop to begin")
        self.assertEqual(e.sh(*free, check=False).returncode, 1)
        p.send_signal(signal.SIGTERM)
        with self.assertRaises(subprocess.TimeoutExpired):  # it only notes the signal: the lock is still held
            p.wait(1)
        self.assertEqual(e.sh(*free, check=False).returncode, 1)
        e.write("go", "")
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
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: usage: {e.scripts}/auto-team.sh {usage}\n"))
        for says, *argv in (("'' is neither a tier nor a <provider/model>", "route", e.repo, "coder1", ""),
                            ("no agent '' in this team (agents: lead coder1 coder2)", "route", e.repo, "", "auto"),
                            ("coder1 isn't running", "cancel", e.repo, "coder1", "more")):
            with self.subTest(argv):
                r = e.team(*argv, check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", f"auto-team: {says}\n"))
        e.team("budget", "7", "more")
        self.assertEqual(e.read(e.home, ".config/auto-omp/budget"), "7\n")

    def test_a_budget_that_is_no_number_says_what_it_takes(self):
        with Env(AUTO_AGENT_BUDGET="many") as e:
            r = e.team("budget", check=False)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertEqual(r.stderr, "auto-team: the agent budget is 'many' (from AUTO_AGENT_BUDGET), but it takes a whole number of agents\n")

    def test_a_budget_file_counts_if_it_is_there(self):
        with Env(AUTO_AGENT_BUDGET="") as e:
            file = os.path.join(e.home, ".config/auto-omp/budget")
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
                                                     "sys.exit(not fits(int(sys.argv[1]), sys.argv[2]))"))]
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
        self.assertEqual((r.stdout, r.stderr), ("", f"fatal: cannot change to '{e.repo}-coder3': No such file or directory\n"))
        self.assertFalse(os.path.exists(f"{e.repo}-coder3"))  # start would take it for the worktree

    def test_advisors_of_a_roster_that_start_has_not_checked(self):
        e = self.team(TEAM, [item(1, "core")])
        with open(os.path.join(e.home, ".omp/auto-team/app/roster"), "a") as f:
            f.write("@advisor * fake/fast\n@advisor-every 05\n")
        e.team("advisors", e.repo)
        builder = e.read(f"{e.repo}-coder1/.omp/WATCHDOG.yml")
        self.assertIn("    reviewInterval: 05\n", builder)
        e.sh("sed", "-i", "s/coder1 | builder/coder1 | coder/", os.path.join(e.home, ".omp/auto-team/app/roster"))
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
