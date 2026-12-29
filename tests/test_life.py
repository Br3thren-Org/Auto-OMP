"""What starting and stopping a team does that no other test covers."""
import os
import shutil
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


if __name__ == "__main__":
    unittest.main()
