"""The autopilot, the architect and 'stop' when several of them act at once, and when they are told to end."""
import os
import shlex
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402  (not its classes by name: their tests would run here too)
from test_handoff import ROSTER, Env  # noqa: E402


class Pilot(test_handoff.Case):
    def wrap(self, e, name, text):
        """Put a program of that name before the real one, which it then becomes. Returns the PATH that has it."""
        os.makedirs(e.tmp + "/bin", exist_ok=True)
        os.chmod(e.write("bin/" + name, f'#!/bin/bash\nPATH={shlex.quote(e.env["PATH"])}\n{text}\nexec {name} "$@"\n'), 0o755)
        return f"{e.tmp}/bin:{e.env['PATH']}"

    def hold(self, e, name, when):
        """The same: when it is called with arguments like <when> it makes the file "at" and waits for the file "go"."""
        return self.wrap(e, name, f'case "$*" in {when}) : >{e.tmp}/at; until [[ -e {e.tmp}/go || ! -d {e.tmp} ]]; do sleep 0.05; done ;; esac')

    def held(self, e):
        e.until(lambda: os.path.exists(e.tmp + "/at"), 90, "the program to get there")

    def go(self, e):
        open(e.tmp + "/go", "w").close()

    def begin(self, e, *args, **env):
        p = subprocess.Popen([e.scripts + "/auto-team.sh", *args], env={**e.env, **env}, cwd=e.repo, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def a_team(self, e, items=("c1-001 (core, S, P0): Only — it does what the only item says",)):
        e.git_repo(items)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def test_a_planner_told_to_end_leaves_no_agent(self):
        with Env(FAKE_OMP_PLAN='echo $$ >"$HOME/planner"; exec sleep 300') as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            p = subprocess.Popen([e.scripts + "/auto-plan.sh", e.repo, "omp"], env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
            p.terminate()
            self.assertIn(p.wait(30), (143, -signal.SIGTERM))
            e.until(lambda: not os.path.exists("/proc/" + e.read(e.home, "planner").strip()), 15, "the planner to end")

    def test_an_architect_and_a_start_wait_for_each_other(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            path = self.hold(e, "systemctl", "*enable*omp-app.service*")
            for first, second in ((("start", e.repo, "y"), ("architect", e.repo, "Prepare it")), (("architect", e.repo, "Prepare it"), ("start", e.repo, "y"))):
                with self.subTest(first=first[0]):
                    p = self.begin(e, *first, PATH=path)
                    self.held(e)
                    r = e.team(*second, check=False)
                    self.assertEqual((r.returncode, r.stderr), (1, "auto-team: another start of this team is under way; try again when it has finished\n"))
                    self.go(e)
                    self.assertEqual(p.wait(60), 0)
                    e.team("stop", e.repo)
                    os.remove(e.tmp + "/go"); os.remove(e.tmp + "/at")

    def test_an_architect_ends_when_systemd_refuses_the_autopilot(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            path = self.wrap(e, "systemctl", 'case "$*" in *enable*auto-team-pilot*) echo "no $*" >&2; exit 5 ;; esac')
            for args in (("Prepare it",), ("--resume",)):
                with self.subTest(args[0]):
                    r = e.team("architect", e.repo, *args, check=False, PATH=path)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (5, "", "no --user enable -q auto-team-pilot@app.service\n"))
                    with open(f"{e.home}/.omp/auto-team/app/architect", "w") as f:
                        f.write("failed: x\n")
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
