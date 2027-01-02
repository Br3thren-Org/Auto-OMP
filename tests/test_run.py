"""tests/run.py itself, with tests made up here: what counts as failed, and that nothing goes on when a run ends."""
import os
import shutil
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, TESTS, WINDOWS, Env, alive, linux  # noqa: E402

MANAGER = not WINDOWS and bool(shutil.which("systemd-run")) and not subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True).returncode
services = unittest.skipUnless(MANAGER, "needs a systemd user manager")
# It says where it runs, and that is all of it that ends by itself.
LONG = """
        child = subprocess.Popen(["sleep", "1000"], start_new_session=True)
        with open({at!r} + ".new", "w") as f:
            f.write(f"{{os.getpid()}} {{child.pid}} {{os.nice(0)}} " + open("/proc/self/cgroup").read())
        os.rename({at!r} + ".new", {at!r})
        child.wait()"""


@linux("make test")
class Run(unittest.TestCase):
    def setUp(self):
        self.e = e = Env()
        self.addCleanup(e.__exit__)
        self.top, self.at = f"{e.tmp}/top", f"{e.tmp}/at"
        os.makedirs(f"{self.top}/tests")
        for name in os.listdir(ROOT):
            if name != "tests" and name[0] != ".":
                os.symlink(f"{ROOT}/{name}", f"{self.top}/{name}")
        shutil.copy(f"{TESTS}/run.py", f"{self.top}/tests")
        # The real user manager, with slots of its own: with those of the run that this test is a part of, each could wait for the other.
        os.makedirs(f"{e.tmp}/run")
        os.makedirs(f"{e.tmp}/runs")
        real = os.environ.get("XDG_RUNTIME_DIR", "/nonexistent")
        for name in "systemd", "bus":
            os.symlink(f"{real}/{name}", f"{e.tmp}/run/{name}")
        self.env = {**os.environ, "XDG_RUNTIME_DIR": f"{e.tmp}/run", "TMPDIR": f"{e.tmp}/runs", "AO_TESTS_SLOTS": "4"}

    def put(self, name, does):
        with open(f"{self.top}/tests/test_{name}.py", "w") as f:
            f.write(f"import os, signal, subprocess, unittest\n\n\nclass Made(unittest.TestCase):\n    def {'test_it' if does else 'nothing'}(self):\n        {does or 'pass'}\n")

    def run_it(self, *before):
        return subprocess.Popen([*before, sys.executable, "-B", f"{self.top}/tests/run.py"], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def units(self):
        """This run's services that there still are."""
        return [u for d in self.dirs for u in subprocess.run(["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", f"ao-tests-{d}-*"],
                                                             capture_output=True, text=True, check=True).stdout.splitlines()]

    def under_way(self, *before):
        """A run that is at a part which doesn't end: (its process, what the part says of itself)."""
        self.put("long", LONG.format(at=self.at).lstrip())
        p = self.run_it(*before)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        self.e.until(lambda: os.path.exists(self.at) or p.poll() is not None, 120, "the part")
        self.assertIsNone(p.returncode, p.returncode is not None and p.stdout.read())
        self.dirs = os.listdir(f"{self.e.tmp}/runs")
        self.assertEqual(len(self.units()), 1)
        return p, self.e.read(self.at).split(maxsplit=3)

    def nothing_is_left(self, *pids):
        self.assertEqual((self.units(), os.listdir(f"{self.e.tmp}/runs")), ([], []))
        for pid in pids:
            self.e.until(lambda: not alive(pid), 60, f"the end of {pid}")

    def test_what_counts_as_failed(self):
        self.put("good", "pass")
        self.put("skipped", "self.skipTest('why')")
        p = self.run_it()
        said = p.communicate()[0]
        self.assertRegex(said, r"(?m)^2 tests, 1 skipped, \d+ s: OK$")
        self.assertEqual(p.returncode, 0)
        self.put("bad", "self.fail('on purpose')")
        self.put("none", "")
        self.put("dies", "print('Ran 1 test in 0.1s', flush=True); os.kill(os.getpid(), signal.SIGKILL)")
        p = self.run_it()
        said = p.communicate()[0]
        for line in r"tests\.test_bad failed after \d+ s:", "AssertionError: on purpose", r"tests\.test_none ran no test after \d+ s:", r"tests\.test_dies died after \d+ s:":
            self.assertRegex(said, f"(?m)^{line}$")
        self.assertRegex(said, r"(?m)^3 tests, 1 skipped, \d+ s: 3 of 5 parts failed$")
        self.assertEqual((p.returncode, os.listdir(f"{self.e.tmp}/runs")), (1, []))

    @services
    def test_a_run_that_is_told_to_end_leaves_nothing(self):
        p, (pid, child, *_) = self.under_way()
        p.terminate()
        self.assertEqual(p.wait(120), 128 + signal.SIGTERM)
        self.nothing_is_left(pid, child)

    @services
    def test_an_agent_that_is_stopped_takes_its_run_with_it(self):
        """As auto-omp.sh ends what runs in T heavy: TERM to the run, and at the same moment to those that wait for its services. And the parts are no less
        in the slice of T heavy, and no more urgent, than the run."""
        name = f"aotest{os.path.basename(self.e.tmp)}"  # without a -, which would make it a slice within others
        self.addCleanup(subprocess.run, ["systemctl", "--user", "stop", f"{name}.slice"], stderr=subprocess.DEVNULL)
        nice = os.nice(0) + 3
        p, (pid, child, its, group) = self.under_way("systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={name}.slice", f"--unit={name}", "nice", "-n", "3")
        self.assertEqual(int(its), min(nice, 19))
        self.assertIn(f"/{name}.slice/ao-tests-", group)
        subprocess.run(["systemctl", "--user", "stop", f"{name}.scope"], check=True)
        self.assertEqual(p.wait(120), 128 + signal.SIGTERM)
        self.nothing_is_left(pid, child)

    @services
    def test_the_parts_of_a_run_that_is_killed_end(self):
        p, (pid, child, *_) = self.under_way()
        p.kill()
        p.wait()
        self.e.until(lambda: not self.units() and not alive(pid) and not alive(child), 60, "the end of its part")


if __name__ == "__main__":
    unittest.main()
