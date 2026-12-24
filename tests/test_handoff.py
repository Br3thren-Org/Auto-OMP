"""The pilot's handovers: from a planner to the team, and from an architect to the team."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

GOOD = "".join(f"- [ ] c2-00{i} (core, S, P0): Item {i} — it does what item {i} says\n" for i in range(1, 10)) \
    + "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says\n"
PLAN = 'd=docs/goals/cycle-2; mkdir -p $d; echo "The goal." >$d/GOAL.md; cat "$HOME/next-backlog" >$d/BACKLOG.md; ' \
       'git add $d; git commit -qm "plan: cycle 2 goal and backlog"; git branch -f main HEAD 2>/dev/null; true'


class Case(unittest.TestCase):
    def pilot(self, e):
        p = subprocess.Popen([e.scripts + "/auto-team.sh", "__pilot", "app"], env=e.env, cwd=e.repo,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def log(self, e):
        return e.read(e.home, ".omp/auto-team/app/pilot.log")

    def status(self, e):
        return e.team("status", e.repo, check=False).stdout


class PlannedCycle(Case):
    def finished_team(self, e, backlog):
        """A team whose one item is done, so the pilot plans cycle 2 with a planner that writes <backlog>."""
        e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
        with open(e.home + "/next-backlog", "w") as f:
            f.write(backlog)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
        e.until(lambda: "DONE(" in e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout, 90, "the item to land")
        with open(e.home + "/.omp/auto-team/app/started", "w") as f:
            f.write("0")  # not a fresh team any more

    def test_a_plan_the_team_cannot_read_waits_for_a_fix_and_then_starts(self):
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
            self.finished_team(e, GOOD + "  - [ ] c2-011 (core, S, P0): Indented — it does what item 11 says\n")
            self.pilot(e)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/plan-failed"), 120, "the plan to be refused")
            e.until(lambda: "problem: autopilot: the plan for cycle 2" in self.status(e), 15, "the alert")
            self.assertIn("line 11", self.status(e))
            self.assertNotIn("Team of 4 running", self.log(e).split("planning cycle")[-1])
            self.assertFalse(os.path.isdir(e.repo + "/docs/goals/cycle-3"))  # it does not plan again by itself
            # The operator fixes the file on main; the team starts on it.
            p = e.repo + "/docs/goals/cycle-2/BACKLOG.md"
            with open(p, "w") as f:
                f.write(GOOD)
            e.sh("git", "commit", "-qam", "fix the backlog"); e.sh("git", "branch", "-f", "main", "HEAD", check=False)
            e.until(lambda: "Team of 4 running" in self.log(e).split("planning cycle")[-1], 60, "the team to start")
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/plan-failed"))
            self.assertNotIn("problem: autopilot", self.status(e))
            e.team("stop", e.repo)

    def test_a_plan_only_out_of_the_planners_format_starts_the_team(self):
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
            self.finished_team(e, GOOD.replace("(core, S, P0): Item 10", "(core, S, P0) [live]: Item 10"))
            self.pilot(e)
            e.until(lambda: "Team of 4 running" in self.log(e).split("planning cycle")[-1], 120, "the team to start")
            log = self.log(e)
            self.assertIn("FAIL backlog format: line 10: c2-010 has the tag [live]", log)  # the planner was sent it once
            self.assertRegex(log, r"(?m)^\[[^]]+\] after one repair 1 open item is not in the planner's format \(c2-010\).*the team reads what it can")
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/plan-failed"))
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/goal.md"), "The goal.\n")  # the team is on cycle 2
            self.assertIn("CYCLE=1\n", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertNotIn("problem: autopilot", self.status(e))
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
