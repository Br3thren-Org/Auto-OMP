"""What the agents' commands do that no other test covers: output cut short, places and files with odd names."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import TeamCase, item  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
