"""Who may claim which backlog item: lanes in roster order, the integrator's own items, `needs:`, the
area cap and existing claims. The agents are idle or stopped: each test acts as them from their
worktrees."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import Env  # noqa: E402

LEAD = "lead | integrator | * | Owns main\n"
BACKLOG = "docs/goals/cycle-1/BACKLOG.md"


def item(n, area, tags="", rest="works"):
    return f"c1-00{n} ({area}, S, P0){tags}: Item {n} — {rest}"


class Claims(unittest.TestCase):
    def team(self, roster, items, running=False):
        e = Env(FAKE_OMP_IDLE="1")
        self.addCleanup(e.__exit__)
        e.git_repo(items)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + roster))
        if not running:  # most rules need the roster and the worktrees, not running agents
            e.team("stop", e.repo)
        return e

    def run_as(self, e, who, *argv, **env):
        cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
        return e.sh(os.path.join(e.scripts, "auto-team.sh"), *argv, cwd=cwd, check=False, **env)

    def count(self, e, who):
        """How many items `wait` tells the agent it can claim now (0: it finds nothing new)."""
        out = self.run_as(e, who, "wait", AUTO_TEAM_WAIT="0").stdout
        m = re.match(r"(\d+) item\(s\) can be claimed: T todo\n", out)
        self.assertTrue(m or out == "nothing new after 0s; run T wait again\n", out)
        return int(m[1]) if m else 0

    def owner(self, e, iid):
        return e.read(e.repo, ".git/auto-team/claims", iid, "owner").strip()

    def granted(self, e, who, iid):
        r = self.run_as(e, who, "claim", iid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"claimed {iid}", r.stdout)
        self.assertEqual(self.owner(e, iid), "tester" if who == "lead" else who)

    def refused(self, e, who, iid, *why):
        before = self.owner(e, iid)
        r = self.run_as(e, who, "claim", iid)
        self.assertEqual(r.returncode, 1, r.stdout)
        for w in why:
            self.assertIn(w, r.stderr)
        self.assertEqual(self.owner(e, iid), before)
        return r.stderr

    def todo(self, e, who):
        """What `todo` prints for an agent, and the item ids it lists, in order."""
        out = self.run_as(e, who, "todo").stdout
        return out, re.findall(r"^  (c1-\d+)", out, re.M)

    def backlog(self, e, change):
        """Rewrite the backlog on main: `change` maps its text to the new text."""
        p = os.path.join(e.repo, BACKLOG)
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(change(text))
        e.sh("git", "commit", "-qam", "backlog")
        e.sh("git", "update-ref", "refs/heads/main", "HEAD")

    def land(self, e, iid):
        """Mark an item DONE on main, as a landing does."""
        self.backlog(e, lambda text: text.replace(f"- [ ] {iid} ", f"- [x] {iid} "))

    def test_an_earlier_lane_goes_first(self):
        e = self.team("coder1 | builder | shared,platform | Coder\n",
                      [item(1, "platform"), item(2, "shared"), item(3, "shared")])
        out, rows = self.todo(e, "coder1")
        self.assertEqual(rows, ["c1-002", "c1-003", "c1-001"])
        self.assertEqual(self.count(e, "coder1"), 2)  # what it may claim now: the platform row is not
        later = out[out.index("\n", out.index("c1-003")):out.index("  c1-001")]
        self.assertIn("T claim refuses", later)  # the platform row is marked as not claimable yet
        why = self.refused(e, "coder1", "c1-001", "take c1-002 first")
        self.assertNotIn("c1-003", why)
        self.granted(e, "coder1", "c1-002")
        self.refused(e, "coder1", "c1-001", "take c1-003 first")
        self.granted(e, "coder1", "c1-003")
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-001"])
        self.assertEqual(self.count(e, "coder1"), 1)
        self.granted(e, "coder1", "c1-001")

    def test_another_area_once_the_lanes_have_nothing(self):
        e = self.team("coder1 | builder | shared | Coder\ncoder2 | builder | * | Coder\n",
                      [item(1, "docs"), item(2, "shared")])
        self.refused(e, "coder1", "c1-001", "take c1-002 first")
        self.granted(e, "coder2", "c1-002")
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-001"])
        self.granted(e, "coder1", "c1-001")

    def test_any_area_takes_items_in_any_order(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "platform"), item(2, "shared"), item(3, "docs")])
        out, rows = self.todo(e, "coder1")
        self.assertEqual(rows, ["c1-001", "c1-002", "c1-003"])
        self.assertNotIn("refuses", out)
        for iid in ("c1-003", "c1-001", "c1-002"):
            self.granted(e, "coder1", iid)

    def test_urgent_items_come_first_within_a_lane(self):
        e = self.team("coder1 | builder | shared,platform | Coder\ncoder2 | builder | * | Coder\n",
                      ["c1-001 (shared, S, P2): Later — works", "c1-002 (platform, S, P0): Other lane — works",
                       "c1-003 (shared, S, P1): Soon — works", "c1-004 (shared, S, P1): Soon too — works"])
        self.backlog(e, lambda text: text + "- [ ] c1-005 (shared, S): No priority — works\n")
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-003", "c1-004", "c1-001", "c1-005", "c1-002"])
        self.assertEqual(self.todo(e, "coder2")[1], ["c1-002", "c1-003", "c1-004", "c1-001", "c1-005"])
        # what the operator adds goes to the end of the file, and to the front of its lane if it is urgent
        e.team("add", e.repo, "shared, S, P0: Urgent — works as asked")
        self.assertEqual(self.todo(e, "coder1")[1][:2], ["c1-006", "c1-003"])
        self.assertEqual(self.todo(e, "coder2")[1][:3], ["c1-002", "c1-006", "c1-003"])
        self.refused(e, "coder1", "c1-002", "take c1-006 first")
        self.granted(e, "coder1", "c1-001")  # within its lane an agent may still pick

    def test_a_star_in_the_lanes_is_every_other_area(self):
        e = self.team("coder1 | builder | shared,* | Coder\ncoder2 | builder | *,docs | Coder\n",
                      [item(1, "docs"), item(2, "platform"), item(3, "shared")])
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-003", "c1-001", "c1-002"])
        self.assertEqual(self.todo(e, "coder2")[1], ["c1-002", "c1-003", "c1-001"])
        self.refused(e, "coder2", "c1-001", "take c1-002 first")  # docs is named, so it is not part of *
        self.refused(e, "coder1", "c1-002", "take c1-003 first")
        self.granted(e, "coder1", "c1-003")
        self.granted(e, "coder1", "c1-002")  # docs and platform are both "every other area"
        self.granted(e, "coder1", "c1-001")

    def test_items_nobody_can_claim_do_not_hold_back_the_next_lane(self):
        e = self.team("coder1 | builder | shared,platform | Coder\ncoder2 | builder | * | Coder\n",
                      [item(1, "shared", rest="needs: c1-005. works"), item(2, "shared", " [tester]"),
                       item(3, "shared", rest="BLOCKED(no key) works"), item(4, "shared"), item(5, "platform")])
        self.granted(e, "coder2", "c1-004")
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-005"])
        self.granted(e, "coder1", "c1-005")

    def test_lines_a_claim_would_refuse_do_not_hold_back_a_lane(self):
        e = self.team("coder1 | builder | shared,platform | Coder\n", [item(2, "platform")])
        # a stale open line for an item that is DONE further down, and a line whose id is no item id
        self.backlog(e, lambda text: f"- [ ] {item(1, 'shared')}\n- [ ] .env (shared, S, P0): x — y\n"
                     f"{text}- [x] {item(1, 'shared')}\n")
        out, rows = self.todo(e, "coder1")
        self.assertEqual(rows, ["c1-002"])
        self.assertNotIn(".env", out)
        self.assertEqual(self.count(e, "coder1"), 1)
        self.granted(e, "coder1", "c1-002")

    def test_a_builder_cannot_take_a_tester_item(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "shared", " [tester]"), item(2, "shared")])
        self.refused(e, "coder1", "c1-001", "[tester]", "only the integrator")
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-002"])

    def test_the_integrator_takes_only_tester_and_stack_items(self):
        e = self.team("coder1 | builder | * | Coder\n",
                      [item(1, "shared"), item(2, "shared", " [tester]"), item(3, "platform", " [stack]")], running=True)
        goal = e.read(e.home, ".omp/auto-team/app/tester.md")
        self.assertIn("only items tagged [tester] or [stack]", goal)
        self.assertIn("tag it [tester] in the backlog first", goal)
        self.assertEqual(self.todo(e, "lead")[1], ["c1-002", "c1-003"])
        self.refused(e, "lead", "c1-001", "builders take it")
        self.granted(e, "lead", "c1-002")
        self.granted(e, "lead", "c1-003")
        self.granted(e, "coder1", "c1-001")

    def test_the_integrator_takes_anything_once_no_builder_or_reviewer_is_running(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\nrev | reviewer | * | Reviews\n"
                      "critic | auditor | * | Audits main\n", [item(1, "shared")], running=True)
        self.refused(e, "lead", "c1-001", "builders take it")
        e.team("cancel", e.repo, "coder1")
        open(os.path.join(e.runs, "omp-app-coder2.done"), "w").close()  # its goal is complete
        self.refused(e, "lead", "c1-001", "builders take it")  # the reviewer builds too
        e.team("cancel", e.repo, "rev")
        self.assertEqual(self.todo(e, "lead")[1], ["c1-001"])
        self.assertEqual(self.count(e, "lead"), 1)
        self.granted(e, "lead", "c1-001")

    def test_the_integrator_waits_only_for_its_own_items(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "shared")], running=True)
        out, rows = self.todo(e, "lead")
        self.assertEqual(rows, [])
        self.assertIn("T queue", out)
        self.assertNotIn("T review", out)  # the integrator has no T review
        self.assertEqual(self.count(e, "lead"), 0)
        self.backlog(e, lambda text: text + f"- [ ] {item(2, 'shared', ' [tester]')}\n")
        self.assertEqual(self.count(e, "lead"), 1)

    def test_an_integrator_without_builders_takes_anything(self):
        e = self.team("critic | auditor | * | Audits main\n", [item(1, "shared"), item(2, "shared", " [tester]")])
        self.assertNotIn("only items tagged [tester] or [stack]", e.read(e.home, ".omp/auto-team/app/tester.md"))
        self.assertEqual(self.todo(e, "lead")[1], ["c1-001", "c1-002"])
        self.granted(e, "lead", "c1-001")
        self.granted(e, "lead", "c1-002")

    def test_needs_must_be_done_on_main_first(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "shared"), item(2, "shared", rest="needs: c1-001. works")])
        self.assertEqual(self.todo(e, "coder1")[1], ["c1-001"])
        self.refused(e, "coder1", "c1-002", "needs c1-001")
        self.land(e, "c1-001")
        self.granted(e, "coder1", "c1-002")

    def test_the_area_cap_holds_back_a_second_item(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n"
                      "coder3 | builder | shared,docs | Coder\n@area-cap 1\n",
                      [item(1, "shared"), item(2, "shared"), item(3, "docs")])
        self.granted(e, "coder1", "c1-001")
        self.refused(e, "coder2", "c1-002", "area 'shared'", "the cap")
        self.granted(e, "coder3", "c1-003")  # shared is at the cap, so coder3's first lane has nothing for it

    def test_a_claimed_item_is_refused(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n"
                      "coder3 | builder | platform,shared | Coder\n", [item(1, "shared"), item(2, "platform")])
        self.granted(e, "coder1", "c1-001")
        self.refused(e, "coder2", "c1-001", "already claimed by coder1")
        self.refused(e, "coder3", "c1-001", "already claimed by coder1")
        self.assertEqual(self.todo(e, "coder2")[1], ["c1-002"])

    def test_work_outside_the_backlog_is_always_allowed(self):
        e = self.team("coder1 | builder | shared | Coder\n", [item(1, "shared")])
        self.granted(e, "coder1", "fix-ci")
        self.granted(e, "lead", "hotfix-1")


if __name__ == "__main__":
    unittest.main()
