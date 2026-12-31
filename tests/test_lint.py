"""team-backlog.py lint: what the team's tools would drop or misread in a backlog."""
import importlib
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, WINDOWS  # noqa: E402

sys.path.insert(0, ROOT)
backlog = importlib.import_module("team-backlog")
NAME = "docs/goals/cycle-3/BACKLOG.md"
GOOD = "- [ ] c3-001 (core, S, P0): First — it does what the first item says\n"
AGENTS = ["lead:integrator:*", "a:builder:core", "b:builder:*", "r:reviewer:*"]


def lint(text, goal=100, agents=()):
    return backlog.lint(text, NAME, goal, list(agents))


class Lint(unittest.TestCase):
    def fails(self, text, *words, goal=100):
        fails, _ = lint(text, goal)
        self.assertTrue(any(all(w in f for w in words) for f in fails), fails)

    def test_a_backlog_in_the_teams_format_passes(self):
        text = GOOD + "- [ ] c3-002 (web, M, P1) [stack]: Second — needs: c3-001. It serves the page over the stack\n" \
                      "- [ ] c3-003 (core, L, P2) [tester]: Third — the progress file names every item\n"
        self.assertEqual(lint(text, agents=AGENTS[:2]), ([], []))

    def test_a_line_the_parser_would_not_read(self):
        for bad in ("  - [ ] c3-002 (core, S, P0): Indented — it does what it says here\n",
                    "* [ ] c3-002 (core, S, P0): Star — it does what it says here\n",
                    "- [] c3-002 (core, S, P0): No space — it does what it says here\n",
                    "- [ ]  c3-002 (core, S, P0): Two spaces — it does what it says here\n"):
            self.fails(GOOD + bad, "line 2", "would not see")

    def test_a_list_that_is_no_checklist_is_left_alone(self):
        text = "# Backlog\n\n- [the goal](GOAL.md) says why\n  - [x86 only](notes.md)\n* a note\n  - another\n" + GOOD
        self.assertEqual(lint(text), ([], []))

    def test_an_open_item_out_of_format(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): No criterion at all\n", "c3-002", "— <acceptance>")
        self.fails(GOOD + "- [ ] c3-002 (core, XL, P0): Size — it does what it says here\n", "c3-002", "S|M|L")
        self.fails(GOOD + "- [ ] c3-002 core, S, P0: No brackets — it does what it says here\n", "c3-002")

    def test_ids_belong_to_the_cycle_and_are_used_once(self):
        self.fails(GOOD + "- [ ] c2-002 (core, S, P0): Old id — it does what it says here\n", "c2-002", "c3-")
        self.fails(GOOD + "- [x] c3-001 DONE(abc1234) (core, S, P0): First — landed\n", "c3-001", "twice")

    def test_unknown_tags(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0) [live]: Tag — it does what it says here\n", "[live]")

    def test_needs_must_follow_the_dash_and_end_with_a_full_stop(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): Late — it works. needs: c3-001\n", "c3-002", "needs:")
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): No stop — needs: c3-001 it works as described\n", "c3-002", "needs:")

    def test_needs_that_cannot_hold(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): Typo — needs: c3-009. It works as described\n", "c3-009", "not in this backlog")
        self.fails("- [ ] c3-001 (core, S, P0): Self — needs: c3-001. It works as described\n", "needs itself")
        loop = "- [ ] c3-001 (core, S, P0): A — needs: c3-002. It works as described\n" \
               "- [ ] c3-002 (core, S, P0): B — needs: c3-001. It works as described\n"
        self.fails(loop, "circle")
        earlier = GOOD + "- [ ] c3-002 (core, S, P0): Earlier — needs: c2-014. It works as described\n"
        self.assertEqual(lint(earlier)[0], [])  # another cycle's item: left alone

    def test_no_goal_beside_the_backlog(self):
        self.fails(GOOD, "GOAL.md", goal=-1)
        self.assertEqual(lint(GOOD, goal=-2), ([], []))  # none, and none asked for: the goal came as text

    def test_warnings_do_not_fail(self):
        fails, warns = lint("- [ ] c3-001 (core, S, P0): Short — works\n", goal=4000, agents=AGENTS)
        self.assertEqual(fails, [])
        self.assertTrue(any("under 15 characters" in w and "c3-001" in w for w in warns), warns)
        self.assertTrue(any("GOAL.md" in w and "3500" in w for w in warns), warns)
        self.assertTrue(any("1 item" in w and "3 builders and reviewers" in w for w in warns), warns)

    def test_an_item_whose_needs_have_landed_can_be_claimed_at_the_start(self):
        text = "- [x] c3-001 DONE(abc1234) (core, S, P0): First — landed\n" \
               "- [ ] c3-002 (core, S, P0): Second — needs: c3-001. It works as described\n" \
               "- [ ] c3-003 (core, S, P0): Third — needs: c2-014. It works as described\n" \
               "- [ ] c3-004 (core, S, P0): Fourth — needs: c3-002. It works as described\n"
        self.assertEqual(lint(text, agents=AGENTS[:3]), ([], []))  # two builders, two items to start on
        warns = lint(text, agents=AGENTS)[1]
        self.assertTrue(any("only 2 items" in w and "3 builders and reviewers" in w for w in warns), warns)

    def test_what_is_not_ok_says_how_to_fix_it(self):
        self.fails(GOOD, "GOAL.md", "write one there and commit it on main", goal=-1)
        self.fails(GOOD + "- [x] c3-001 DONE(abc1234) (core, S, P0): First — landed\n", "twice", "give one of the two lines a new id")
        self.fails("- [ ] c3-001 (core, S, P0): Self — needs: c3-001. It works as described\n", "needs itself", "take c3-001 out of its own 'needs:'")
        # The circle is named whole, without the item that only leads into it.
        text = "- [ ] c3-003 (core, S, P0): C — needs: c3-001. It works as described\n" \
               "- [ ] c3-001 (core, S, P0): A — needs: c3-002. It works as described\n" \
               "- [ ] c3-002 (core, S, P0): B — needs: c3-001. It works as described\n"
        ring = [f for f in lint(text)[0] if "circle" in f]
        self.assertEqual(len(ring), 1, ring)
        self.assertIn("c3-001, c3-002 ", ring[0])
        self.assertNotIn("c3-003", ring[0])
        self.assertIn("take one of them out of a 'needs:'", ring[0])
        warns = lint(text, goal=4000, agents=AGENTS)[1]
        self.assertTrue(any("GOAL.md" in w and "shorten it" in w for w in warns), warns)
        self.assertTrue(any("only 0 items" in w and "leave 'needs:' out of more items" in w for w in warns), warns)

    def test_lines_closed_or_blocked_by_hand_are_left_alone(self):
        text = GOOD + "- [x] c3-002 DONE(abc1234) whatever the integrator wrote\n" \
                      "- [x] c3-003 WONTFIX(no longer wanted) (core, S, P0): Gone\n" \
                      "- [ ] c3-004 (core, S, P0): BLOCKED(needs the owner) Held\n" \
                      "- [ ] c3-005 (core, S, P0): Dropped, WONTFIX(the team reads this as closed)\n"
        self.assertEqual(lint(text)[0], [])

    def test_what_passes_is_what_the_team_reads(self):
        text = GOOD + "- [ ] c3-002 (web, M, P1) [stack]: Second — needs: c3-001. It serves the page over the stack\n"
        self.assertEqual(lint(text)[0], [])
        got = {i["id"]: (i["area"], i["needs"], i["stack"]) for i in backlog.parse(text)}
        self.assertEqual(got, {"c3-001": ("core", [], False), "c3-002": ("web", ["c3-001"], True)})

    def test_a_backlog_written_by_hand_is_held_only_to_what_the_team_reads(self):
        """What a plain doctor, and so every start, goes by: the planner's format is a warning there."""
        hand = GOOD + "- [ ] fix-12 (core): Foreign id, no size, no criterion\n" \
                      "- [ ] c3-004 (core, XL, P0) [live]: Out of format. needs: c3-001\n"
        fails, warns = backlog.lint(hand, NAME, 100, [], strict=False)
        self.assertEqual(fails, [])
        self.assertEqual(len(warns), 1, warns)
        for word in ("2 open items", "fix-12", "c3-004", "the team reads them", backlog.FORMAT):
            self.assertIn(word, warns[0])
        self.assertNotIn("c3-001", warns[0])
        # What the team would drop or misread fails all the same, an out-of-format item's needs included.
        bad = hand + "  - [ ] c3-005 (core, S, P0): Indented — it does what it says here\n" \
                     "- [x] c3-001 DONE(abc1234) (core, S, P0): First — landed\n" \
                     "- [ ] c3-006 (core): Out of format. needs: c3-009\n"
        fails, warns = backlog.lint(bad, NAME, 100, [], strict=False)
        self.assertEqual(len(fails), 3, fails)
        self.assertTrue(any("line 4" in f and "would not see" in f for f in fails), fails)
        self.assertTrue(any("c3-001" in f and "twice" in f for f in fails), fails)
        self.assertTrue(any("c3-006 needs c3-009" in f and "not in this backlog" in f for f in fails), fails)
        self.assertEqual(len(warns), 1, warns)
        self.assertIn("3 open items", warns[0])


class Command(unittest.TestCase):
    def run_it(self, text, *argv):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "team-backlog.py"), *argv], input=text,
                           capture_output=True, text=True, timeout=60, **({"env": {**os.environ, "PYTHONIOENCODING": "utf-8"}} if WINDOWS else {}))  # as doctor starts it
        self.assertEqual(r.stderr, "")
        return r.returncode, r.stdout.splitlines()

    def test_lint_holds_a_backlog_to_the_planners_format(self):
        self.assertEqual(self.run_it(GOOD, "lint", NAME, "100", "1", *AGENTS[:2]),
                         (0, [f"ok backlog format: every open item in {NAME} is in the team's format"]))
        hand = GOOD + "- [ ] fix-12 (core): Foreign id, no size, no criterion\n"
        rc, out = self.run_it(hand, "lint", NAME, "-1", "1")
        self.assertEqual(rc, 1)
        self.assertEqual(len(out), 3, out)
        for l in out:
            self.assertRegex(l, r"^FAIL backlog format: (line 2: fix-12 |there is no GOAL\.md )")
        # At the plain level the same backlog passes, as it does for a plain doctor: the team reads the line.
        rc, out = self.run_it(hand, "lint", NAME, "-2", "0", *AGENTS[:2])
        self.assertEqual((rc, len(out)), (0, 1), out)
        self.assertRegex(out[0], r"^warn backlog format: 1 open item is not in the planner's format \(fix-12\)")

    def test_doctor_shows_the_first_failures_and_counts_the_rest(self):
        text = GOOD + "".join(f"  - [ ] c3-{n:03d} (core, S, P0): Indented — it does what it says here\n" for n in range(2, 13))
        rc, out = self.run_it(text, "doctor", NAME, "-2", "0")
        self.assertEqual(rc, 0)  # auto-team.sh counts the FAIL lines
        self.assertRegex(out[0], "^ok backlog: .* 1 open item$")
        self.assertEqual([l[:30] for l in out[1:9]], [f"FAIL backlog format: line {n}: t" for n in range(2, 10)])
        self.assertEqual(out[9:], ["FAIL backlog format: and 3 more", "stack 0"])
        # The same backlog out of format but readable: a warning for a plain doctor, failures for a strict one.
        hand = GOOD + "- [ ] fix-12 (core): Foreign id, no size, no criterion\n"
        self.assertRegex(self.run_it(hand, "doctor", NAME, "-2", "0")[1][1], "^warn backlog format: 1 open item is not in the planner's format")
        self.assertRegex(self.run_it(hand, "doctor", NAME, "-2", "1")[1][1], "^FAIL backlog format: line 2: fix-12 ")


if __name__ == "__main__":
    unittest.main()
