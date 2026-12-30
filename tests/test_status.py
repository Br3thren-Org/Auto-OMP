"""What status, list and rate say of a team when something is odd."""
import json
import os
import shutil
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

ITEM = "c1-001 (core, S, P0): Only — works"


class Status(unittest.TestCase):
    def env(self, repo=None, **env):
        e = Env(FAKE_OMP_IDLE="1", **env)
        self.addCleanup(e.__exit__)
        if repo:
            e.repo = os.path.join(e.tmp, repo)
            os.makedirs(e.repo)
        e.git_repo([ITEM])
        return e

    def a_team(self, e):
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def shown(self, e):
        return {l.split()[0]: l.split()[2] for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  ") and len(l.split()) > 4}

    def test_rate_counts_the_agents_of_a_project_outside_the_home_directory(self):
        e = self.env("work/app")
        self.a_team(e)
        d = os.path.join(e.home, ".omp/agent/sessions", "-" + e.repo.replace("/", "-") + "--")  # as omp names it
        os.makedirs(d, exist_ok=True)
        now = int(time.time() * 1000)
        with open(d + "/s.jsonl", "w") as f:
            f.write('{"type":"message","message":{"role":"assistant","provider":"fake","model":"m","stopReason":"stop","timestamp":%d,"completedAt":%d,'
                    '"usage":{"input":10,"output":600}}}\n' % (now, now))
        self.assertRegex(e.team("rate", e.repo, "60").stdout, r"(?m)^  lead +10\.0 ")

    def test_a_record_that_cannot_be_read_does_not_hide_the_other_teams(self):
        e = self.env()
        self.a_team(e)
        with open(os.path.join(e.home, ".omp/auto-team/aaa.team"), "w") as f:
            f.write("PHASE=team\n")
        out = e.team("list").stdout
        self.assertIn("aaa: can't be read (", out)
        self.assertRegex(out, r"(?m)^app +4/4 +running ")

    def test_teams_are_listed_in_the_order_of_their_files(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team")
        for name in ("app-2", "app2"):
            shutil.copy(home + "/app.team", f"{home}/{name}.team")
        self.assertEqual([l.split()[0] for l in e.team("list").stdout.splitlines()], ["app-2", "app", "app2"])  # "-" is before ".", and "." before "2"

    def test_status_with_a_worktree_gone_a_budget_that_is_none_and_a_progress_bar_in_the_log(self):
        e = self.env()
        self.a_team(e)
        e.team("stop", e.repo)
        d = os.path.join(e.home, ".omp/agent/sessions/-app-coder1")
        os.makedirs(d, exist_ok=True)
        with open(d + "/s.jsonl", "w") as f:
            f.write(json.dumps({"type": "mode_change", "mode": "goal", "data": {"goal": {"id": "g", "objective": "x", "status": "complete"}}}) + "\n")
        with open(os.path.join(e.home, ".omp/auto-team/app/pilot.log"), "w", newline="") as f:
            f.write("one\ntwo\n10%\r50%\r100%\nfour\n")
        goal = lambda: [l.split()[3] for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  coder1 ")]
        self.assertEqual(goal(), ["complete"])
        shutil.rmtree(e.repo + "-coder1")
        self.assertEqual(goal(), ["none"])
        out = e.sh("bash", "-c", '"$0" status "$1" | od -An -c | tr -d " \\n"', e.scripts + "/auto-team.sh", e.repo, AUTO_AGENT_BUDGET="many").stdout
        self.assertIn("0ofmanyteamsize:4", out)
        self.assertIn("pilot:two\\npilot:10%\\r50%\\r100%\\npilot:four\\n", out)


if __name__ == "__main__":
    unittest.main()
