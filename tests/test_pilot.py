"""The autopilot, the architect and 'stop' when several of them act at once, and when they are told to end."""
import os
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402  (not its classes by name: their tests would run here too)
from test_handoff import Env  # noqa: E402


class Pilot(test_handoff.Case):
    def test_a_planner_told_to_end_leaves_no_agent(self):
        with Env(FAKE_OMP_PLAN='echo $$ >"$HOME/planner"; exec sleep 300') as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            p = subprocess.Popen([e.scripts + "/auto-plan.sh", e.repo, "omp"], env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
            p.terminate()
            self.assertIn(p.wait(30), (143, -signal.SIGTERM))
            e.until(lambda: not os.path.exists("/proc/" + e.read(e.home, "planner").strip()), 15, "the planner to end")


if __name__ == "__main__":
    unittest.main()
