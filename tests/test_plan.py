"""auto-plan.sh: what the planner is told, and that its result is checked (with a fake omp)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402


class Plan(unittest.TestCase):
    def plan(self, e, roster):
        e.git_repo(["c1-001 (core, S, P0): x"])
        d = e.home + "/.omp/auto-team/app"
        os.makedirs(d)
        with open(d + "/roster", "w") as f:
            f.write(roster)
        os.makedirs(e.tmp + "/bin")
        e.write("bin/omp", f'#!/bin/bash\nprintf "%s" "${{@: -1}}" >"{e.tmp}/prompt"\nd=docs/goals/cycle-2; mkdir -p $d; echo g >$d/GOAL.md\n'
                           'for i in {1..10}; do echo "- [ ] c2-$i (core, S, P0): x"; done >$d/BACKLOG.md\n')
        os.chmod(e.tmp + "/bin/omp", 0o755)
        e.sh(e.scripts + "/auto-plan.sh", e.repo, "omp", PATH=f"{e.tmp}/bin:{e.env['PATH']}")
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


if __name__ == "__main__":
    unittest.main()
