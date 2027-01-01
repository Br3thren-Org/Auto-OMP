"""The pilot's handovers: from a planner to the team, and from an architect to the team."""
import json
import os
import re
import shlex
import shutil
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, WINDOWS, held, linux  # noqa: E402
from harness import PilotEnv as Env, kill as end  # noqa: E402

GOOD = "".join(f"- [ ] c2-00{i} (core, S, P0): Item {i} — it does what item {i} says\n" for i in range(1, 10)) \
    + "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says\n"
PLAN = 'd=docs/goals/cycle-2; mkdir -p $d; echo "The goal." >$d/GOAL.md; cat "$HOME/next-backlog" >$d/BACKLOG.md; ' \
       'git add $d; git commit -qm "plan: cycle 2 goal and backlog"; git branch -f main HEAD 2>/dev/null; true'
BRIEF = "Build a small command line tool that prints the time."
WRITE = 'd=docs/goals/cycle-1; mkdir -p $d; echo "The goal." >$d/GOAL.md; ' \
        'for i in 1 2 3 4; do echo "- [ ] c1-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md; ' \
        'git add -A; git commit -qm "architect: goal and backlog"'
# The architect's scripts: a backlog the team would not see a line of, and that one until it is sent back.
WRONG = WRITE.replace('- [ ] c1-00$i (core', '  - [ ] c1-00$i (core')
REPAIRABLE = f'if [[ -e $HOME/tries ]]; then git rm -rqf docs; {WRITE}; else touch $HOME/tries; {WRONG}; fi'


# What was asked about the autopilot when it was to start anew: enabled, and an older one ended.
ANEW = ["/delete", "/create", "/run"] if WINDOWS else ["--user enable auto-team-pilot@app.service", "--user restart auto-team-pilot@app.service"]


class Case(unittest.TestCase):
    def pilot(self, e, **env):
        return e.pilot(**env)

    def log(self, e):
        return e.read(e.home, ".omp/auto-team/app/pilot.log")

    def status(self, e):
        return e.team("status", e.repo, check=False).stdout

    def bare_repo(self, e):
        e.sh("git", "init", "-q", "-b", "main")
        with open(e.repo + "/README.md", "w") as f:
            f.write("x\n")
        e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "init")

    def architect(self, e, *args, roster=ROSTER, check=True):
        return e.team("architect", e.repo, BRIEF, "@" + e.write("roster", roster), *args, check=check)

    def state(self, e):
        return e.read(e.home, ".omp/auto-team/app/architect").strip()


class PlannedCycle(Case):
    def finished_team(self, e, backlog, roster=ROSTER):
        """A team whose one item is done, so the pilot plans cycle 2 with a planner that writes <backlog>."""
        e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
        with open(e.home + "/next-backlog", "w") as f:
            f.write(backlog)
        e.team("start", e.repo, "x", "@" + e.write("roster", roster))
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

    def test_a_card_gone_by_the_next_cycle_does_not_stop_the_team(self):
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
            card = e.home + "/card.md"
            with open(card, "w") as f:
                f.write("Use the deploy skill.\n")
            self.finished_team(e, GOOD, ROSTER + "@remind ~/card.md\n@lookups strict\n")
            self.assertNotIn("habits: ", self.status(e))
            os.remove(card)
            self.pilot(e)
            e.until(lambda: "Team of 4 running" in self.log(e).split("planning cycle")[-1], 120, "the team to start")
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/start-failed"))
            # The rest of the roster still holds; only the card is left out, and the status says so.
            env = e.read(e.runs, "omp-app-coder1.env")
            self.assertRegex(env, "(?m)^REMIND_EVERY=('')?$")
            self.assertIn("LOOKUPS=strict", env)
            self.assertNotIn("deploy skill", e.read(e.runs, "omp-app-coder1.goal.md"))
            self.assertRegex(self.status(e), r"problem: .*habits: the team runs without it: @remind: no such card.*card\.md")
            self.assertRegex(self.log(e), r"(?m)^warn +habits: .*card\.md")
            # With the card back, the next start takes it and ends the problem line.
            with open(card, "w") as f:
                f.write("Use the deploy skill.\n")
            e.team("stop", e.repo)
            e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0")
            self.assertIn("deploy skill", e.read(e.runs, "omp-app-coder1.goal.md"))
            self.assertNotIn("habits: ", self.status(e))
            e.team("stop", e.repo)

    def test_a_planned_cycle_the_team_did_not_start_on_is_not_planned_over(self):
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
            self.finished_team(e, GOOD)
            # A file where a worktree has to be: the pilot's start fails on it.
            e.omp("stop", e.repo + "-coder1")
            shutil.rmtree(e.repo + "-coder1")
            open(e.repo + "-coder1", "w").close()
            p = self.pilot(e)
            failed = e.home + "/.omp/auto-team/app/start-failed"
            e.until(lambda: os.path.exists(failed), 120, "the start to fail")
            start = ("start", e.repo, "@" + e.repo + "/docs/goals/cycle-2/GOAL.md")
            self.assertEqual(e.read(failed).splitlines()[0], f"{e.SELF} " + " ".join(start))
            s = self.status(e)
            self.assertIn("problem: autopilot: the team did not start: fatal: ", s)
            self.assertIn(f"{e.SELF} " + " ".join(start), s)
            time.sleep(3)  # six passes of the pilot: before, the first of them planned again
            self.assertEqual(self.log(e).count("planning cycle"), 1)
            self.assertIn("CYCLE=1\n", e.read(e.home, ".omp/auto-team/app.team"))
            # 'resume' has no run of cycle 2 to continue: it names the command and leaves the pilot waiting.
            out = e.team("resume", e.repo).stdout
            self.assertIn("Nothing to resume", out)
            self.assertIn(f"{e.SELF} " + " ".join(start) + "'", out)
            self.assertTrue(os.path.exists(failed))
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            time.sleep(3)
            self.assertEqual(self.log(e).count("planning cycle"), 1)
            # With the cause gone, the command the alert names starts the team on the cycle that was planned.
            end(p); os.remove(e.repo + "-coder1")
            e.team(*start)
            self.assertFalse(os.path.exists(failed))
            self.assertNotIn("problem: ", self.status(e))
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/goal.md"), "The goal.\n")
            e.team("stop", e.repo)

    def test_a_team_started_by_hand_while_the_pilot_planned_is_left_alone(self):
        slow = 'touch "$HOME/planning"; until [[ -e $HOME/go || ! -d $HOME ]]; do sleep 0.1; done; ' + PLAN
        unreadable = GOOD + "  - [ ] c2-011 (core, S, P0): Indented — it does what item 11 says\n"
        for fails, backlog in ((False, GOOD), (False, unreadable), (True, GOOD)):
            with self.subTest(fails=fails, readable=backlog == GOOD), \
                 Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", AUTO_TEAM_PILOT_SETTLE="3", FAKE_OMP_PLAN=slow) as e:
                self.finished_team(e, backlog)
                self.pilot(e)
                e.until(lambda: os.path.exists(e.home + "/planning"), 60, "the planner")
                start, home = ("start", e.repo, "By hand"), e.home + "/.omp/auto-team/app"
                if fails:  # a start that ends early: a worktree's place is taken
                    start += ("@" + e.write("roster", ROSTER + "new | builder | * | Coder\n"),)
                    open(e.repo + "-new", "w").close()
                self.assertEqual(e.team(*start, check=False, AUTO_TEAM_PREFLIGHT="0").returncode != 0, fails)  # nothing is open on main yet
                failed = e.read(home, "start-failed")
                open(e.home + "/go", "w").close()
                e.until(lambda: "started by hand" in self.log(e), 60, "the pilot to see it")
                self.assertRegex(self.log(e), r"(?m)^\[[^]]+\] the team was started by hand while cycle 1 was planned; .*/docs/goals/cycle-2/GOAL.md is not used; .* on main.*/docs/goals/cycle-2/BACKLOG.md$")
                time.sleep(5)  # past the settle time, and several passes of the pilot more
                log = self.log(e)
                self.assertEqual((log.count("planning cycle"), log.count("started by hand")), (1, 1))
                self.assertNotIn("Team of", log)
                self.assertTrue(os.path.exists(e.repo + "/docs/goals/cycle-2/GOAL.md"))
                self.assertEqual((e.read(home, "goal.md"), e.read(home, "start-failed"), os.path.exists(home + "/plan-failed")), ("By hand\n", failed, False))
                self.assertIn("CYCLE=0\n", e.read(e.home, ".omp/auto-team/app.team"))
                self.assertEqual(e.tmux("auto-omp-app", "has-session", check=False).returncode != 0, fails)
                e.team("stop", e.repo)

    def test_a_team_started_by_hand_while_the_pilot_looks_at_the_finished_one_is_left_alone(self):
        agents = "", "-coder1", "-coder2", "-keeper"
        for fails in (False, True):
            with self.subTest(fails=fails), Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
                self.finished_team(e, GOOD)
                for a in agents:
                    e.until(lambda: e.omp("goal-state", e.repo + a).stdout == "complete\n", 60, "the team to finish")
                start = [e.T, "start", e.repo, "By hand"]
                if fails:  # a start that ends early: a worktree's place is taken
                    start.append("@" + e.write("roster", ROSTER + "new | builder | * | Coder\n"))
                    open(e.repo + "-new", "w").close()
                # The start by hand is made while the pilot asks for the last agent's goal, so what the pilot knows is all
                # of the old team. The first thing it asks git in its next pass says that it is through with this one.
                by_hand, passed = e.tmp + "/by-hand", e.tmp + "/passed"
                e.wrap("git", f'case "$*" in *"config core.hooksPath") [ ! -e {by_hand} ] || : >{passed} ;; esac')
                path = e.wrap("python3", f'case "$*" in *" goal-state "*app-keeper) [ -e {by_hand} ] || {{\n'
                              f'  said=$(python3 "$@"); AUTO_TEAM_PREFLIGHT=0 {shlex.join(start)} >/dev/null 2>&1; echo $? >{by_hand}; echo "$said"; exit\n}} ;; esac')
                self.pilot(e, PATH=path)
                e.until(lambda: os.path.exists(passed), 120, "the pilot's next pass")
                self.assertEqual(e.read(by_hand) != "0\n", fails)
                self.assertNotIn("planning cycle", self.log(e))
                self.assertEqual([a for a in agents if not e.tmux("auto-omp-app" + a, "has-session", check=False).returncode], [] if fails else list(agents))
                self.assertEqual(e.read(e.home, ".omp/auto-team/app/goal.md"), "By hand\n")
                e.team("stop", e.repo)

    def test_resume_does_not_start_a_team_whose_start_did_not_complete(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            e.team("stop", e.repo)
            failed = e.home + "/.omp/auto-team/app/start-failed"
            command = f"{e.SELF} start {e.repo} @goal.md"
            with open(failed, "w") as f:
                f.write(command + "\nagent budget: 50 of 50 agents already in use\nauto-team: not enough agent budget for a team of 4\n")
            self.assertIn("problem: autopilot: the team did not start: auto-team: not enough agent budget for a team of 4 — ", self.status(e))
            out = e.team("resume", e.repo).stdout
            self.assertIn("Nothing to resume", out)
            self.assertIn("'" + command + "'", out)
            self.assertEqual(e.read(failed).splitlines()[0], command)
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            # With the command alone, a start is under way: nothing to resume either, and no problem to show.
            with open(failed, "w") as f:
                f.write(command + "\n")
            with held(os.path.dirname(failed)):  # as the start has it
                self.assertNotIn("problem: ", self.status(e))
            self.assertIn("Nothing to resume", e.team("resume", e.repo).stdout)
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)


class Architect(Case):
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
            # Enabled, and started anew: a pilot left running by an older script would not know the architect's part.
            self.assertEqual(e.asked_of_pilot()[-len(ANEW):], ANEW)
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

    def test_the_architect_runs_on_its_routed_model(self):
        with Env(FAKE_OMP_ARCHITECT="true") as e:
            self.bare_repo(e)
            self.architect(e, roster=ROSTER + "@model strong fake/strong\n@route architect strong\n")
            e.until(lambda: e.omp("goal-state", e.repo).stdout.strip() == "complete", 30, "the goal to complete")
            self.assertEqual({c[2] for c in e.calls()}, {"fake/strong"})
            e.team("stop", e.repo)

    def test_the_architect_falls_back_as_the_roster_says(self):
        with Env(FAKE_OMP_ARCHITECT="true") as e:
            self.bare_repo(e)
            self.architect(e, roster=ROSTER + "@model strong fake/gone\n@fallback strong fake/fast\n@route planner strong\n")
            e.until(lambda: e.omp("goal-state", e.repo).stdout.strip() == "complete", 30, "the goal to complete")
            self.assertEqual({c[2] for c in e.calls()}, {"fake/fast"})
            e.team("stop", e.repo)

    def test_resume_is_refused_and_stop_stops_only_the_architect_while_it_works(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e)
            r = e.team("architect", e.repo, "--resume", check=False)  # only after it gave up
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("has not given up", r.stderr)
            self.assertEqual(e.team("stop", e.repo).stderr, "")  # no "no such directory" per agent that was never started
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)


    def test_a_resume_of_an_architect_after_auto_omp_has_moved(self):
        """Its goal names the old place. Only once it is complete the autopilot does the rest, with the program that runs now."""
        for hold in (), ("--hold",):
            with self.subTest(hold), Env(FAKE_OMP_IDLE="1") as e:
                self.bare_repo(e)
                self.architect(e, *hold)
                e.team("stop", e.repo)
                home, run, place = f"{e.home}/.omp/auto-team/app", f"{e.runs}/omp-app.env", "C:/gone" if WINDOWS else "/gone"
                was = e.read(run)
                with open(run, "w") as f:
                    f.write(was.replace(e.scripts.replace("\\", "/") + "/auto", place + "/auto"))
                self.assertNotEqual(e.read(run), was)
                for state in "working", "repair 1 of 2", "checking":
                    with open(f"{home}/architect", "w") as f:
                        f.write(state + "\n")
                    r = e.team("resume", e.repo, check=False)
                    up = not e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode
                    if state == "checking":
                        self.assertEqual((r.returncode, r.stdout, up, e.pilot_on()), (0, "Resumed 'omp-app'\n", True, True))
                        e.team("stop", e.repo)
                        continue
                    command = " ".join((e.SELF, "architect", e.repo, f"@{home}/brief.md", *hold))
                    self.assertEqual((r.returncode, r.stdout, up, e.pilot_on(), self.state(e)), (1, "", False, False, state))
                    self.assertRegex(r.stderr, rf"^auto-team: {place}/auto.* is no longer there.*'{re.escape(command)}' begins anew")
                self.assertIn("Architect running on", e.sh("bash", "-c", command).stdout)
                self.assertEqual((e.read(home, "brief.md"), e.read(run)), (BRIEF + "\n", was))
                self.assertIn(f"HOLD={len(hold)}\n", e.read(home + ".team"))
                e.team("stop", e.repo)


class Handover(Case):
    def run_architect(self, e, *args, roster=ROSTER):
        self.bare_repo(e)
        self.architect(e, *args, roster=roster)
        return self.pilot(e)

    def test_work_that_passes_starts_the_team(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.run_architect(e)
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start")
            self.assertIn("PHASE=team", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertEqual(self.state(e), "")
            # The pilot says what it started the team on in its next line, once the start has returned.
            e.until(lambda: "docs/goals/cycle-1/GOAL.md" in self.log(e), 30, "the pilot to name the goal the team started on")
            # The fake integrator does not do what a real one does first: leave main, which the fast lane moves.
            e.sh("git", "switch", "-q", "-c", "team/batch")
            e.until(lambda: "DONE(" in e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout, 90, "the team to land an item")
            e.team("stop", e.repo)

    def test_an_architect_that_finishes_at_once_is_still_handed_over(self):
        with Env(AUTO_TEAM_PILOT_POLL="3", FAKE_OMP_ARCHITECT=WRITE, FAKE_OMP_THINK="0") as e:
            self.run_architect(e)  # done long before the pilot's first pass
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start")
            e.team("stop", e.repo)

    def test_hold_waits_for_the_operator(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.run_architect(e, "--hold")
            e.until(lambda: self.state(e) == "held", 60, "the handoff to be held")
            s = self.status(e)
            self.assertIn("phase: architect (held", s)
            self.assertEqual(json.loads(e.team("status", e.repo, "--json").stdout)["stage"], "architect")
            self.assertRegex(e.team("list").stdout, r"(?m)^app +\S+ +architect ")
            self.assertIn("problem: architect: ", s)
            self.assertIn("start " + e.repo + " @" + e.repo + "/docs/goals/cycle-1/GOAL.md", s)
            self.assertNotIn("Team of 4 running", self.log(e))
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)  # the architect was stopped
            # Nothing is left to resume: the operator is told what the handoff waits for.
            self.assertIn("start " + e.repo + " @", e.team("resume", e.repo).stdout)
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            e.team("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")
            self.assertNotIn("phase: architect", self.status(e))
            e.team("stop", e.repo)

    def test_failed_checks_go_back_to_the_architect(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=REPAIRABLE) as e:
            self.run_architect(e)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/repair.md"), 60, "the repair")
            repair = e.read(e.home, ".omp/auto-team/app/repair.md")
            self.assertIn("repair 1 of 2", repair)
            self.assertIn("the team would not see this item", repair)
            self.assertIn(e.home + "/.omp/auto-team/app/architect.md", repair)
            self.assertIn("never weaken a test or a gate", repair)
            self.assertNotIn("The last lines of the gate", repair)  # the gate passed
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start after the repair")
            self.assertRegex(self.log(e), r"(?m)^\[[^]]+\] the checks did not pass.*repair 1 of 2")
            e.team("stop", e.repo)

    @linux("Windows has no page check")
    def test_the_page_check_is_part_of_the_work(self):
        """The architect is told of the roster's @render command, and is sent back with what it found."""
        # The first page has a finding; the repair takes it away.
        script = f"if [[ -e $HOME/tries ]]; then git rm -qf bad.html; git commit -qm 'fix the page'; else touch $HOME/tries; echo x >bad.html; {WRITE}; fi"
        check = "@render seq 1 9; [[ ! -e bad.html ]] || { echo 'app /bad.html: squeezed text'; exit 1; }\n"
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=script) as e:
            self.run_architect(e, roster=ROSTER + check + "@handoff-check test -f README.md\n")
            goal = e.read(e.home, ".omp/auto-team/app/architect.md")
            self.assertIn("7. The page check, `seq 1 9; ", goal)
            self.assertIn("8. `test -f README.md` exits 0", goal)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/repair.md"), 60, "the repair")
            repair = e.read(e.home, ".omp/auto-team/app/repair.md")
            self.assertRegex(repair, r"(?m)^FAIL +page check: found problems on main")
            self.assertRegex(repair, r"## The last lines of the page check\n\n```text\n1\n2\n(?s:.*)9\napp /bad\.html: squeezed text\n```")
            self.assertNotIn("The last lines of the handoff check", repair)
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start after the repair")
            self.assertRegex(self.log(e), r"(?m)^ok +page check: ")
            e.team("stop", e.repo)

    def test_an_architect_that_wrote_nothing_is_sent_back(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT="true") as e:
            self.bare_repo(e)
            e.sh("bash", "-c", WRITE)  # an open cycle from before, in the planner's format: every other check passes on it
            self.architect(e)
            self.assertIn("docs/goals/cycle-2/BACKLOG.md", e.read(e.home, ".omp/auto-team/app/architect.md"))
            self.pilot(e)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/repair.md"), 60, "the repair")
            self.assertRegex(e.read(e.home, ".omp/auto-team/app/repair.md"), r"(?m)^FAIL +cycle: cycle 2 was to be written, and .*the newest backlog there is that of cycle 1")
            self.assertNotIn("Team of 4 running", self.log(e))
            e.team("stop", e.repo)

    def test_it_gives_up_after_the_last_repair_and_starts_nothing(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRONG) as e:
            self.run_architect(e, roster=ROSTER.replace("@fast-gate true", "@fast-gate echo the gate says no; false") + "@handoff-repairs 1\n")
            e.until(lambda: self.state(e).startswith("failed: "), 90, "the handoff to give up")
            self.assertRegex(self.state(e), r"^failed: 6 FAIL lines \(backlog, backlog format, gate\); the first: backlog: ")
            self.assertRegex(e.read(e.home, ".omp/auto-team/app/repair.md"), r"## The last lines of the gate\n\n```text\nthe gate says no\n")
            s = self.status(e)
            self.assertIn("phase: architect (failed, ", s)
            self.assertIn("problem: architect: ", s)
            self.assertIn("architect " + e.repo + " --resume", s)
            self.assertNotIn("Team of 4 running", self.log(e))
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/handoff-repairs").strip(), "1")
            self.assertIn("architect " + e.repo + " --resume", e.team("resume", e.repo).stdout)  # 'resume' is not the way on

    @linux("Windows has no page check")
    def test_the_status_says_why_the_page_check_failed_however_long_its_command_is(self):
        long = "@render : " + "x" * 250 + "; echo 'the site was never built'; exit 3\n"
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.run_architect(e, roster=ROSTER + long + "@handoff-repairs 0\n")
            e.until(lambda: self.state(e).startswith("failed: "), 60, "the handoff to give up")
            self.assertIn("problem: architect: the handoff gave up: page check: could not run on main: the site was never built (status 3); ", self.status(e))
            e.team("stop", e.repo)

    def test_resume_after_giving_up(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=f'if [[ -e $HOME/fixed ]]; then git rm -rqf docs; {WRITE}; else {WRONG}; fi') as e:
            self.run_architect(e, roster=ROSTER + "@handoff-repairs 0\n")
            e.until(lambda: self.state(e).startswith("failed: "), 60, "the handoff to give up")
            open(e.home + "/fixed", "w").close()  # whatever was wrong outside the repository is put right
            e.team("architect", e.repo, "--resume")
            self.assertEqual(e.asked_of_pilot()[-len(ANEW):], ANEW)
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the team to start")
            self.assertIn("repair 1 of 1", e.read(e.home, ".omp/auto-team/app/repair.md"))
            e.team("stop", e.repo)

    def test_stop_and_resume_in_the_architect_phase(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", AUTO_OMP_WATCH_SECONDS="1" if WINDOWS else "0.5", FAKE_OMP_ARCHITECT=f"sleep 4; {WRITE}") as e:
            p = self.run_architect(e)
            e.team("stop", e.repo); end(p)
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            e.team("resume", e.repo)
            self.pilot(e)
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the team to start")
            e.team("stop", e.repo)

    def test_a_team_that_would_not_start_is_reported(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.bare_repo(e)
            self.architect(e)
            e.env["AUTO_AGENT_BUDGET"] = "2"  # taken by something else in the meantime
            p = self.pilot(e)
            e.until(lambda: self.state(e).startswith("failed: could not start the team"), 60, "the failed start")
            self.assertIn("agent budget", self.state(e))
            self.assertIn("PHASE=architect", e.read(e.home, ".omp/auto-team/app.team"))  # the start recorded nothing
            s = self.status(e)
            self.assertIn("problem: architect: ", s)
            self.assertIn("architect " + e.repo + " --resume", s)
            # The budget is free again: what the alert names starts the team.
            end(p); e.env["AUTO_AGENT_BUDGET"] = "50"
            e.team("architect", e.repo, "--resume")
            self.pilot(e)
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start")
            self.assertEqual(self.state(e), "")
            e.team("stop", e.repo)

    def test_a_start_that_fails_after_recording_the_team_leaves_a_team_and_no_handoff(self):
        # The autopilot is on and reads a team at once: after the start that failed, the architect's completed goal is all it finds.
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", AUTO_TEAM_PILOT_SETTLE="0", FAKE_OMP_ARCHITECT=WRITE, FAKE_OMP_PLAN=PLAN) as e:
            self.bare_repo(e)
            with open(e.home + "/next-backlog", "w") as f:
                f.write(GOOD)
            # A file where a worktree has to be: 'start' fails on it, after the team file is written.
            open(e.repo + "-coder1", "w").close()
            self.architect(e)
            p = self.pilot(e)
            failed = e.home + "/.omp/auto-team/app/start-failed"
            e.until(lambda: os.path.exists(failed), 60, "the start to fail")
            self.assertIn("PHASE=team", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertEqual(self.state(e), "")
            start = ("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")
            self.assertEqual(e.read(failed).splitlines()[0], f"{e.SELF} " + " ".join(start))
            s = self.status(e)
            self.assertNotIn("phase: architect", s)
            self.assertNotIn("handoff gave up", s)
            self.assertIn("problem: autopilot: the team did not start: fatal: ", s)
            self.assertIn(f"{e.SELF} " + " ".join(start), s)
            self.assertIn(" ".join(start) + "'", self.log(e).splitlines()[-1])
            r = e.team("architect", e.repo, "--resume", check=False)  # nothing sends the operator here any more
            self.assertIn("no architect is recorded", r.stderr)
            time.sleep(3)  # six passes of the pilot: before, the first of them planned cycle 2 over the one nobody worked
            self.assertNotIn("planning cycle", self.log(e))
            self.assertFalse(os.path.isdir(e.repo + "/docs/goals/cycle-2"))
            # A start that fails the same way leaves the pilot waiting; with the cause gone, the command starts the team.
            end(p)
            self.assertNotEqual(e.team(*start, check=False).returncode, 0)
            self.assertTrue(os.path.exists(failed))
            os.remove(e.repo + "-coder1")
            e.team(*start)
            self.assertFalse(os.path.exists(failed))
            self.assertEqual(e.tmux("auto-omp-app-coder1", "has-session", "-t", "omp-app-coder1", check=False).returncode, 0)
            self.assertNotIn("problem: ", self.status(e))
            e.team("stop", e.repo)


    # The autopilot on, a pilot that reads a team after 3 s, and a planner that would write cycle 2.
    BY_HAND = dict(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", AUTO_TEAM_PILOT_SETTLE="3", FAKE_OMP_PLAN=PLAN)

    def waiting_for_a_start_by_hand(self, e, state, *args, roster=ROSTER):
        """A handoff that waits in <state> under a live pilot, long after the architect was run; a 'start' that takes its time."""
        with open(e.home + "/next-backlog", "w") as f:
            f.write(GOOD)
        hook = e.repo + "/.git/hooks/post-checkout"  # git runs it for each worktree 'start' makes
        self.run_architect(e, *args, roster=roster)
        with open(hook, "w") as f:
            f.write('#!/bin/sh\n[ ! -e "$HOME/slow-start" ] || sleep 2\n')
        os.chmod(hook, 0o755)
        e.until(lambda: self.state(e).startswith(state), 60, "the handoff to be " + state)
        with open(e.home + "/.omp/auto-team/app/started", "w") as f:
            f.write(str(int(time.time()) - 3600))
        return ("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")

    def left_to_work(self, e):
        """The team is running and working, and the pilot has not taken it for a finished one."""
        time.sleep(6)  # past the settle time, and several passes of the pilot more
        self.assertNotIn("planning cycle", self.log(e))
        self.assertFalse(os.path.isdir(e.repo + "/docs/goals/cycle-2"))
        for a in ("", "-coder1", "-coder2", "-keeper"):
            self.assertEqual(e.tmux("auto-omp-app" + a, "has-session", "-t", "omp-app" + a, check=False).returncode, 0, a)
        self.assertIn("app-coder1", {c[1] for c in e.calls()})
        self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/start-failed"))
        self.assertNotIn("problem: ", self.status(e))

    def test_a_start_by_hand_after_a_hold_is_not_planned_over(self):
        with Env(FAKE_OMP_ARCHITECT=WRITE, **self.BY_HAND) as e:
            start = self.waiting_for_a_start_by_hand(e, "held", "--hold")
            open(e.home + "/slow-start", "w").close()
            e.team(*start)  # six seconds in which the newest goal of the main checkout is the architect's, complete
            self.left_to_work(e)
            e.team("stop", e.repo)

    def test_a_start_by_hand_after_the_handoff_gave_up_is_not_planned_over(self):
        with Env(FAKE_OMP_ARCHITECT=WRONG, **self.BY_HAND) as e:
            start = self.waiting_for_a_start_by_hand(e, "failed: ", roster=ROSTER + "@handoff-repairs 0\n")
            e.sh("bash", "-c", "git rm -rqf docs; " + WRITE)  # the operator writes the backlog the architect could not
            open(e.home + "/slow-start", "w").close()
            e.team(*start)
            self.left_to_work(e)
            e.team("stop", e.repo)

    def test_a_start_by_hand_that_fails_late_holds_the_pilot(self):
        with Env(FAKE_OMP_ARCHITECT=WRITE, **self.BY_HAND) as e:
            start = self.waiting_for_a_start_by_hand(e, "held", "--hold")
            open(e.repo + "-coder1", "w").close()  # in the worktree's place: 'start' fails on it after recording the team
            self.assertNotEqual(e.team(*start, check=False).returncode, 0)
            failed = e.read(e.home, ".omp/auto-team/app/start-failed").splitlines()
            self.assertEqual(failed[0], f"{e.SELF} " + " ".join(start))
            self.assertGreater(len(failed), 1)  # and why: that is what tells it from a start under way
            s = self.status(e)
            self.assertIn("problem: autopilot: the team did not start: ", s)
            self.assertIn("then: " + failed[0], s)
            time.sleep(5)
            self.assertNotIn("planning cycle", self.log(e))
            self.assertFalse(os.path.isdir(e.repo + "/docs/goals/cycle-2"))
            os.remove(e.repo + "-coder1")
            e.team(*start)
            self.left_to_work(e)
            e.team("stop", e.repo)

    def test_a_pilot_left_from_the_handoff_ends_for_good_when_the_autopilot_is_off(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e)
            e.team("stop", e.repo)
            e.sh("bash", "-c", WRITE)
            e.team("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")  # by hand, while the architect was still working
            asked = len(e.asked_of_pilot())
            self.assertEqual(self.pilot(e).wait(30), 0)
            # Not only ended: systemd would start a unit that is still enabled again, every few minutes.
            self.assertIn("/delete" if WINDOWS else "--user disable --now auto-team-pilot@app.service", e.asked_of_pilot()[asked:])
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
