"""What the agents' commands do that no other test covers: output cut short, places and files with odd names."""
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Env, TeamCase, item  # noqa: E402


class Agents(TeamCase, unittest.TestCase):
    def test_a_reader_that_stops_early_is_no_error(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        ready = os.path.join(e.repo, ".git/auto-team/ready")
        for n in range(3000):  # more than a pipe holds
            with open(f"{ready}/{10**18 + n}-x-{n}", "w") as f:
                f.write(f"item: x-{n}\ncoder: coder1\nbranch: team/x-{n}\ncommit: abc\n\nnote\n")
        r = e.sh("bash", "-c", '"$0" queue | head -1', f"{e.scripts}/auto-team.sh", cwd=e.repo)
        self.assertTrue(r.stdout.startswith("[fast] item: x-0 "), r.stdout)
        self.assertEqual(r.stderr, "")

    def test_a_team_recorded_in_a_c_locale_is_found(self):
        e = self.team("coder1 | builder | core | Coder\n", [item(1, "ui"), item(2, "core")])
        f = os.path.join(e.home, ".omp/auto-team/app.team")
        os.rename(os.path.join(e.home, ".omp/auto-team/app/roster"), os.path.join(e.home, "röster"))
        text = re.sub(r"(?m)^ROSTER=.*$", lambda _: f"ROSTER=$'{e.home}/r\\303\\266ster'", e.read(f))
        with open(f, "w") as out:
            out.write(text)
        self.assertIn("your lanes, in order: core", self.run_as(e, "coder1", "todo").stdout)

    def test_a_note_may_hold_lines_like_the_entrys_own(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core", " [stack]")])
        board = os.path.join(e.repo, ".git/auto-team")
        os.makedirs(f"{board}/reviewing/c1-001")
        for path, text in (("ready/1000000000000000000-c1-001", "item: c1-001\ncoder: coder1\nbranch: team/c1-001\ncommit: abc\n\nitem: another\n"),
                           ("reviewing/c1-001/owner", "coder2\n")):
            with open(f"{board}/{path}", "w") as f:
                f.write(text)
        self.assertEqual(self.run_as(e, "lead", "queue").stdout,
                         "[live] item: c1-001 coder: coder1 branch: team/c1-001 commit: abc [being reviewed]\n")
        self.assertIn("c1-001       UNFINISHED REVIEW", self.run_as(e, "coder2", "mine").stdout)

    def test_the_last_number_of_a_setting_counts(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n@area-cap 1\n@area-cap none\n",
                      [item(1, "core"), item(2, "core")])
        self.run_as(e, "coder1", "claim", "c1-001")
        self.assertIn("areas at the cap of 1: core", self.run_as(e, "coder2", "todo").stdout)

    def test_an_error_does_not_swallow_what_was_said_before_it(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c x && git commit -q --allow-empty -m x && git switch -q team/batch && git merge -q --no-ff -m 'Merge x' x")
        os.mkdir(os.path.join(e.repo, ".git/auto-team/ready/1-x"))  # not an entry: reading it fails
        r = self.run_as(e, "lead", "queue")
        self.assertEqual((r.returncode, r.stdout), (1, "team/batch: 1 items, open 0m\n"))
        self.assertRegex(r.stderr, r"\Aauto-team: .*Is a directory.*\n\Z")
        r = e.sh("bash", "-c", '"$0" claims >/dev/full', f"{e.scripts}/auto-team.sh", check=False)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, r"\Aauto-team: .*No space left.*\n\Z")

    def test_a_repository_with_an_odd_name_in_a_latin1_locale(self):
        e = Env()
        self.addCleanup(e.__exit__)
        locales = os.path.join(e.tmp, "locales")
        os.mkdir(locales)
        if not shutil.which("localedef") or subprocess.run(["localedef", "-i", "en_US", "-f", "ISO-8859-1", f"{locales}/latin1"],
                                                           capture_output=True).returncode:
            self.skipTest("localedef cannot make an ISO-8859-1 locale here")
        e.repo = os.path.join(e.home, "äpp")
        os.mkdir(e.repo)
        e.git_repo([item(1, "core")])
        board = os.path.join(e.repo, ".git/auto-team")
        os.makedirs(f"{board}/claims/c1-001")
        os.mkdir(f"{board}/ready")
        for path, text in (("claims/c1-001/owner", "coder1\n"), ("ready/1-c1-001", "item: c1-001\ncoder: coder1\nbranch: b\ncommit: abc\n")):
            with open(f"{board}/{path}", "w") as f:
                f.write(text)
        latin1 = {"LOCPATH": locales, "LC_ALL": "latin1"}
        self.assertIn("c1-001       coder1", self.run_as(e, "lead", "claims", **latin1).stdout)
        self.assertIn("[fast] item: c1-001 ", self.run_as(e, "lead", "queue", **latin1).stdout)

    def test_next_before_anything_was_ever_queued(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        os.rmdir(os.path.join(e.repo, ".git/auto-team/ready"))
        r = self.run_as(e, "lead", "next")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "review queue is empty: T todo lists what you can claim\n", ""))

    def test_an_audit_lists_the_newest_60_commits(self):
        e = self.team("eyes | auditor | * | Looks back\n", [item(1, "core")])
        with open(os.path.join(e.repo, ".git/auto-team/audit-eyes.sha"), "w") as f:
            f.write(e.sh("git", "rev-parse", "main").stdout)
        e.sh("bash", "-c", "for n in {1..65}; do git commit -q --allow-empty -m \"n $n\"; done; git update-ref refs/heads/main HEAD")
        r = self.run_as(e, "eyes", "audit")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(re.findall(r"(?m)^\w+ n (\d+)$", r.stdout), [str(n) for n in range(65, 5, -1)])


if __name__ == "__main__":
    unittest.main()
