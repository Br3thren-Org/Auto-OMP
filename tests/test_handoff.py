"""The pilot's handovers: from a planner to the team, and from an architect to the team."""
import os
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

GOOD = "".join(f"- [ ] c2-00{i} (core, S, P0): Item {i} — it does what item {i} says\n" for i in range(1, 10)) \
    + "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says\n"
PLAN = 'd=docs/goals/cycle-2; mkdir -p $d; echo "The goal." >$d/GOAL.md; cat "$HOME/next-backlog" >$d/BACKLOG.md; ' \
       'git add $d; git commit -qm "plan: cycle 2 goal and backlog"; git branch -f main HEAD 2>/dev/null; true'
BRIEF = "Build a small command line tool that prints the time."
WRITE = 'd=docs/goals/cycle-1; mkdir -p $d; echo "The goal." >$d/GOAL.md; ' \
        'for i in 1 2 3 4; do echo "- [ ] c1-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md; ' \
        'git add -A; git commit -qm "architect: goal and backlog"'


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


class Architect(Case):
    def bare_repo(self, e):
        e.sh("git", "init", "-q", "-b", "main")
        with open(e.repo + "/README.md", "w") as f:
            f.write("x\n")
        e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "init")

    def architect(self, e, *args, roster=ROSTER, check=True):
        return e.team("architect", e.repo, BRIEF, "@" + e.write("roster", roster), *args, check=check)

    def state(self, e):
        return e.read(e.home, ".omp/auto-team/app/architect").strip()

    def test_it_starts_one_agent_on_the_brief_and_the_contract(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            out = self.architect(e).stdout
            self.assertIn("Architect running", out)
            self.assertEqual(self.state(e), "working")
            team = e.read(e.home, ".omp/auto-team/app.team")
            self.assertIn("PHASE=architect", team); self.assertIn("HOLD=0", team)
            goal = e.read(e.home, ".omp/auto-team/app/architect.md")
            self.assertTrue(goal.startswith(BRIEF))
            for must in ("docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (", "doctor " + e.repo + " --handoff", "coder1, coder2 (builder", "At least 2 items"):
                self.assertIn(must, goal)
            self.assertEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            self.assertNotEqual(e.tmux("auto-omp-app-coder1", "has-session", "-t", "omp-app-coder1", check=False).returncode, 0)
            self.assertIn("enable --now auto-team-pilot@app.service", e.read(e.home, ".fake-systemd/calls").replace(" -q", ""))
            e.team("stop", e.repo)

    def test_hold_is_recorded(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e, "--hold")
            self.assertIn("HOLD=1", e.read(e.home, ".omp/auto-team/app.team"))
            e.team("stop", e.repo)

    def test_it_refuses_while_a_team_or_a_run_is_live_and_when_the_team_would_not_fit(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            r = self.architect(e, check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("stop it first", r.stderr)
            e.team("stop", e.repo)
            r = e.team("architect", e.repo, BRIEF, "@" + e.write("roster", ROSTER), check=False, AUTO_AGENT_BUDGET="3")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("agent budget", r.stderr)

    def test_architect_on_a_recorded_stopped_team(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            e.sh("git", "switch", "-q", "main")
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            e.team("stop", e.repo)
            with open(e.home + "/.omp/auto-team/app.team", "a") as f:
                f.write("CYCLE=7\n")
            self.architect(e)
            team = e.read(e.home, ".omp/auto-team/app.team")
            self.assertIn("CYCLE=7", team); self.assertIn("PHASE=architect", team)
            self.assertIn("docs/goals/cycle-2/BACKLOG.md", e.read(e.home, ".omp/auto-team/app/architect.md"))  # the next free cycle
            e.team("stop", e.repo)

    def test_the_check_command_is_sealed(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            with open(e.repo + "/check.sh", "w") as f:
                f.write("#!/bin/bash\nexit 0\n")
            e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "the check")
            self.architect(e, roster=ROSTER + "@handoff-check ./check.sh --all\n")
            seal = e.home + "/.omp/auto-team/app/handoff-seal"
            self.assertEqual(e.read(seal).strip(), e.sh("git", "rev-parse", "main").stdout.strip() + " check.sh")
            # The next run takes the roster as it is then: a check that is no file of the repo leaves no seal behind.
            e.team("stop", e.repo)
            self.architect(e, roster=ROSTER + "@handoff-check make check\n")
            self.assertFalse(os.path.exists(seal))
            e.team("stop", e.repo)

    def test_start_ends_the_architect_phase(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e, roster=ROSTER + "@handoff-check ./README.md\n")
            st = e.home + "/.omp/auto-team/app/"
            for f in ("plan-failed", "plan-failed.new"):  # left by an earlier cycle's pilot
                open(st + f, "w").close()
            e.sh("bash", "-c", WRITE)
            e.team("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")
            self.assertIn("PHASE=team", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertEqual(self.state(e), "")
            self.assertEqual([f for f in ("handoff-since", "handoff-seal", "plan-failed", "plan-failed.new") if os.path.exists(st + f)], [])
            e.team("stop", e.repo)

    def test_goal_state_reads_only_sessions_since(self):
        with Env(FAKE_OMP_ARCHITECT="true") as e:
            self.bare_repo(e)
            self.architect(e)
            e.until(lambda: e.omp("goal-state", e.repo).stdout.strip() == "complete", 30, "the goal to complete")
            self.assertEqual(e.omp("goal-state", e.repo, "0").stdout.strip(), "complete")
            self.assertEqual(e.omp("goal-state", e.repo, str(int(time.time()) + 60)).stdout.strip(), "none")
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
