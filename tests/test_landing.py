"""What landing does that no other test covers."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import TeamCase, item  # noqa: E402


class Landing(TeamCase, unittest.TestCase):
    def test_the_autopilot_sees_a_heavy_command(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        T = f"{e.scripts}/auto-team.sh"
        p = subprocess.Popen([T, "heavy", "sh", "-c", "echo up; exec sleep 30"], cwd=e.repo, env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.terminate)  # which ends the sleep too
        self.assertEqual(p.stdout.readline(), "up\n")
        ask = 'source <(sed -n "/^integrator_running() {/,/^}/p" "$0"); integrator_running "$1"'
        self.assertRegex(e.sh("bash", "-c", ask, T, str(os.getpid())).stdout, r"auto-?team\S* heavy")

    def test_the_backlog_is_found_below_the_top_of_a_checkout(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core") + " needs: c1-001"])
        below = f"{e.repo}-coder1/src"
        os.mkdir(below)
        T = f"{e.scripts}/auto-team.sh"
        self.assertIn("c1-001", e.sh(T, "todo", cwd=below).stdout)
        r = e.sh(T, "claim", "c1-002", cwd=below, check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("c1-002 needs c1-001, not DONE on main yet", r.stderr)


if __name__ == "__main__":
    unittest.main()
