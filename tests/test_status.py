"""What status, list and rate say of a team when something is odd."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, ROSTER, Env  # noqa: E402
sys.path.insert(0, ROOT)
from autoteam.system import pilot_state  # noqa: E402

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

    def test_a_team_whose_repository_has_moved(self):
        e = self.env()
        self.a_team(e)
        home, new = f"{e.home}/.omp/auto-team/app", f"{e.home}/new/app"
        with open(home + "/pilot.log", "w") as f:
            f.write("the last of it\n")
        os.mkdir(f"{e.home}/new")
        os.rename(e.repo, new)
        old = os.environ.get("OLD_TEAM")
        for again in (False, True):  # whether something has made the old path again
            if again:
                os.mkdir(e.repo)
            said = []
            for team in (e.scripts + "/auto-team.sh", *([old] if old else [])):
                with self.subTest(again=again, team=team):
                    ask = lambda command, *more: e.sh(team, command, new, *more, cwd=e.home, check=False)
                    r = ask("status")
                    self.assertEqual(r.returncode, 1)
                    self.assertRegex(r.stdout, r"(?s)^agents in use: 4 of 50 .*\n  coder1 +builder +running .*\n  pilot: the last of it\n")
                    if team != old:
                        self.assertTrue(r.stdout.endswith("  pilot: the last of it\n"), r.stdout)
                        self.assertEqual(r.stderr, f"auto-team: the team is recorded for {e.repo}, and there is no repository there any more: its claims and queue can't be shown\n")
                    r = ask("status", "--json")
                    self.assertEqual((r.returncode, r.stderr, json.loads(r.stdout)["repo"]), (0, "", e.repo))
                    r = ask("rate")
                    self.assertEqual((r.returncode, r.stderr), (0, ""))
                    self.assertRegex(r.stdout, "(?m)^  coder1 ")
                    r = ask("attach", "coder1")
                    self.assertEqual((r.returncode, r.stderr), (1, "open terminal failed: not a terminal\n"))  # it came as far as tmux
                    said.append([])
                    for command in (("logs", "coder1"), ("report",)):
                        r = ask(*command)
                        self.assertEqual((r.returncode, r.stderr), (0, ""))
                        said[-1].append(r.stdout)
            self.assertEqual(said, said[:1] * len(said))

    def test_a_record_without_its_repository_says_what_is_missing(self):
        e = self.env()
        record = os.path.join(e.home, ".omp/auto-team/app.team")
        os.makedirs(os.path.dirname(record))
        with open(record, "w") as f:
            f.write("PHASE=team\n")
        why = f"auto-team: {record} has no REPO, which says where the team's repository is\n"
        for command in (["status"], ["logs", "coder1"], ["report"], ["rate"], ["attach"], ["resume"]):
            with self.subTest(command):
                r = e.team(command[0], e.repo, *command[1:], check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", why))
        r = e.team("list")
        self.assertEqual((r.stdout, r.stderr), (f"app: can't be read ({record})\n", why))

    def test_what_systemctl_says_is_shown_by_status_and_not_by_list(self):
        e = self.env()
        self.a_team(e)
        e.sh("sed", "-i", "s/^AUTOPLAN=.*/AUTOPLAN=1/", os.path.join(e.home, ".omp/auto-team/app.team"))
        os.mkdir(e.tmp + "/bin")
        with open(e.tmp + "/bin/systemctl", "w") as f:
            f.write("#!/bin/sh\necho Failed to connect >&2\nexit 1\n")
        os.chmod(e.tmp + "/bin/systemctl", 0o755)
        path = f"{e.tmp}/bin:{e.env['PATH']}"
        r = e.team("status", e.repo, PATH=path)
        self.assertEqual(r.stderr, "Failed to connect\n")
        self.assertIn("\nautopilot:    cycle: 1\n", r.stdout)
        r = e.team("list", PATH=path)
        self.assertEqual(r.stderr, "")
        self.assertRegex(r.stdout, "autopilot:unknown ")

    def test_without_systemctl_an_autopilots_state_is_not_known(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):  # not by the PATH: no test may lose the fakes from it
            self.assertEqual((pilot_state("app"), pilot_state("app", quiet=True)), ("", ""))

    def test_unread_inboxes_are_in_the_callers_order(self):
        have = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
        english = next((l for l in have if l.lower() in ("en_gb.utf8", "en_us.utf8", "en_gb.utf-8", "en_us.utf-8")), None)
        if not english:
            self.skipTest("needs an English locale")
        e = self.env()
        self.a_team(e)
        for who in ("B", "a"):
            with open(f"{e.repo}/.git/auto-team/inbox-{who}.md", "w") as f:
                f.write("hello\n")
        shown = lambda **env: [l.split()[2] for l in e.team("status", e.repo, **env).stdout.splitlines() if l.startswith("--- unread: ")]
        self.assertEqual(shown(), ["inbox-B", "inbox-a"])
        self.assertEqual(shown(LC_ALL=english), ["inbox-a", "inbox-B"])


if __name__ == "__main__":
    unittest.main()
