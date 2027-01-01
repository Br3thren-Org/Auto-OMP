"""auto-plan.sh: what the planner is told, and that its result is checked (with a fake omp)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, WINDOWS, Env, fake_program, full  # noqa: E402

PROMPT = "cat" if WINDOWS else 'printf "%s" "${@: -1}"'  # what the planner is told: too long for a command line of Windows'


class Plan(unittest.TestCase):
    def plan(self, e, roster):
        e.git_repo(["c1-001 (core, S, P0): x"])
        d = e.home + "/.omp/auto-team/app"
        os.makedirs(d)
        with open(d + "/roster", "w") as f:
            f.write(roster)
        fake_program(e.tmp + "/bin/omp", f'#!/bin/bash\n{PROMPT} >"{e.tmp}/prompt"\nd=docs/goals/cycle-2; mkdir -p $d; echo g >$d/GOAL.md\n'
                           'for i in 1 2 3 4 5 6 7 8 9; do echo "- [ ] c2-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md\n'
                           'echo "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says" >>$d/BACKLOG.md\n')
        e.sh(*e.planner, e.repo, "omp", PATH=f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}")
        return e.read(e.tmp, "prompt")

    def test_stack_rule_names_the_fast_gate(self):
        with Env() as e:
            p = self.plan(e, ROSTER.replace("@fast-gate true", '@fast-gate make test && npm run e2e:offline'))
            self.assertIn("needs no [stack]: make test && npm run e2e:offline\n", p)
            self.assertNotIn("or a browser to verify", p)

    def test_no_gate_line(self):
        with Env() as e:
            p = self.plan(e, ROSTER.replace("@fast-gate true\n", ""))
            self.assertIn("split that part into its own [stack] item.\n", p)

    def planner(self, e, script):
        """auto-plan.sh with a planner that runs <script> on each call; returns (status, stdout, prompts)."""
        e.git_repo(["c1-001 (core, S, P0): x — it does what it says here"])
        d = e.home + "/.omp/auto-team/app"
        os.makedirs(d)
        with open(d + "/roster", "w") as f:
            f.write(ROSTER)
        fake_program(e.tmp + "/bin/omp", f'#!/bin/bash\nn=$(cat "{e.tmp}/n" 2>/dev/null || echo 0); n=$((n + 1)); echo $n >"{e.tmp}/n"\n'
                           f'{PROMPT} >"{e.tmp}/prompt-$n"\nd=docs/goals/cycle-2; mkdir -p $d; echo g >$d/GOAL.md\n{script}\n')
        r = e.sh(*e.planner, e.repo, "omp", PATH=f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}", check=False)
        n = int(e.read(e.tmp, "n") or 0)
        return r.returncode, r.stdout, [e.read(e.tmp, f"prompt-{i}") for i in range(1, n + 1)]

    GOOD = 'for i in 1 2 3 4 5 6 7 8 9; do echo "- [ ] c2-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md; ' \
           'echo "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says" >>$d/BACKLOG.md'
    BAD = GOOD + '; echo "  - [ ] c2-011 (core, S, P0): Indented — it does what item 11 says" >>$d/BACKLOG.md'

    def test_a_backlog_the_team_cannot_read_goes_back_to_the_planner_once(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, f'if [[ $n == 1 ]]; then {self.BAD}; else {self.GOOD}; fi')
            self.assertEqual((rc, len(prompts)), (0, 2), out)
            self.assertIn("line 11: the team would not see this item", prompts[1])
            self.assertIn("docs/goals/cycle-2/BACKLOG.md", prompts[1])
            self.assertNotIn("Indented", e.sh("git", "show", "HEAD:docs/goals/cycle-2/BACKLOG.md").stdout)  # the repair is committed
            self.assertEqual(e.sh("git", "status", "--porcelain", "docs").stdout, "")

    def test_a_backlog_still_wrong_after_the_repair_is_reported_and_not_planned_a_third_time(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, self.BAD)
            self.assertEqual((rc, len(prompts)), (3, 2))
            self.assertTrue(out.strip().endswith("docs/goals/cycle-2/GOAL.md"), out)

    NINE = 'for i in 1 2 3 4 5 6 7 8 9; do echo "- [ ] c2-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md'
    THREE = 'for i in 10 11 12; do echo "- [ ] c2-0$i (core, S, P0): Item $i — it does what item $i says"; done >>$d/BACKLOG.md'

    def test_items_the_team_could_not_see_are_counted_after_the_repair(self):
        with Env() as e:
            hidden = self.THREE.replace('echo "- [ ]', 'echo "  - [ ]')
            rc, out, prompts = self.planner(e, f'if [[ $n == 1 ]]; then {self.NINE}; {hidden}; else {self.NINE}; {self.THREE}; fi')
            self.assertEqual((rc, len(prompts)), (0, 2), out)
            self.assertEqual(e.sh("git", "show", "HEAD:docs/goals/cycle-2/BACKLOG.md").stdout.count("\n- [ ] c2-0"), 11)  # 12 lines at the first column

    def test_a_repair_that_leaves_too_few_items_is_not_a_plan(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, f'if [[ $n == 1 ]]; then {self.BAD}; else {self.NINE}; fi')
            self.assertEqual((rc, len(prompts), out), (1, 2, ""))

    def test_a_thin_backlog_still_wrong_after_the_repair_is_not_a_plan(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, self.NINE + '; echo "  - [ ] c2-010 (core, S, P0): Indented — it does what item 10 says" >>$d/BACKLOG.md')
            self.assertEqual((rc, len(prompts), out), (1, 2, ""))

    def test_a_repair_that_leaves_a_file_the_check_stops_on_is_still_a_plan(self):
        with Env(PYTHONIOENCODING="utf-8:strict") as e:  # as in every locale but C
            rc, out, prompts = self.planner(e, f"{self.BAD}; [[ $n == 1 ]] || printf '\\377\\n' >>$d/BACKLOG.md")
            self.assertEqual((rc, len(prompts)), (3, 2))
            self.assertTrue(out.strip().endswith("docs/goals/cycle-2/GOAL.md"), out)

    def test_the_planner_starts_in_the_repo_with_a_text_it_can_be_given(self):
        with Env() as e:
            e.git_repo(["c1-001 (core, S, P0): x"])
            goal = e.write("goal", "before\0after\n")
            env = 'echo "PWD=$(pwd -W)"' if WINDOWS else 'tr "\\0" "\\n" </proc/$$/environ'  # there a bash works out its own PWD
            fake_program(e.tmp + "/bin/omp", f'#!/bin/bash\n{env} >"{e.tmp}/env"\n{PROMPT} >"{e.tmp}/prompt"\nexit 1\n')
            e.sh(*e.planner, e.repo, "omp", goal, cwd=e.home, check=False, PATH=f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}")
            self.assertIn(f"PWD={full(e.repo)}", e.read(e.tmp, "env").splitlines())
            self.assertTrue(e.read(e.tmp, "prompt").endswith("\nbeforeafter"))

    def test_the_prompt_says_lanes_are_an_order(self):
        with Env() as e:
            p = self.plan(e, ROSTER.replace("coder1 | builder | *", "coder1 | builder | core,*"))
            self.assertIn("agents take items in their own lanes first", p)
            self.assertNotIn("agents prefer items", p)


if __name__ == "__main__":
    unittest.main()
