"""Runs the tests side by side, each part of them in a service of its own: `make test`.

Team commands (fresh, claim, submit ...) end the topmost omp above whoever calls them, and the tests call them. A service has only
systemd above it, so an agent that runs the tests like this doesn't end its own session. Linux only."""
import contextlib
import ctypes
import glob
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from autoteam.life import session_pid  # noqa: E402
from autoteam.system import heeded, ignore_ends, processes  # noqa: E402

# What takes long, in the order in which it is started: each test of it is a part of its own, and the longest (200 s) is among the first.
LONG = [f"tests.test_{m}" for m in ("team.Team", "handoff.PlannedCycle", "render", "handoff", "render_gate", "pilot", "life", "team", "landing", "agents", "doctor")]
WHOLE = "tests.test_render"  # its tests share a home directory, and some count on what those before them have left there
AT_ONCE = min(12, 2 * os.cpu_count())  # they mostly wait. With 16 the whole took no less, and two runs at once had tests fail that count on a quick machine
LIMIT = 600  # seconds for a part
# What a part gets of the caller's environment: a service has none of it, and the tests are to run alike with and without one.
KEPT = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "OLD_TEAM", "AUTO_TEAM_CHROME")


def tests_in(suite):
    for test in suite:
        yield from tests_in(test) if isinstance(test, unittest.TestSuite) else [test.id()]


def place(name):
    """Where a module, class or test stands in LONG, after its end if it isn't there."""
    return next((n for n, long in enumerate(LONG) if f"{name}.".startswith(f"{long}.")), len(LONG))


def parts(name):
    """What is run on its own of a module, class or test."""
    if name == WHOLE or place(name) == len(LONG):
        return [name]
    loader = unittest.TestLoader()
    with contextlib.suppress(Exception):  # a module that can't be imported: as one part it says why
        found = [*tests_in(loader.loadTestsFromName(name))]
        if found and not loader.errors:
            return found
    return [name]


class Run:
    def __init__(self, services):
        self.services, self.running = services, {}  # {its process: (its number, its name, when it began)}
        self.tmp = tempfile.mkdtemp(prefix="ao")  # also what tells this run's services from another's
        self.units = f"ao-tests-{os.path.basename(self.tmp)}-"
        self.tests = self.skipped = self.failed = 0

    def start(self, n, name):
        os.mkdir(f"{self.tmp}/{n}")
        env = {**{k: os.environ[k] for k in KEPT if k in os.environ}, "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": f"{self.tmp}/{n}"}
        argv = [sys.executable, "-B", "-m", "unittest", name]
        if self.services:
            # KILL: what a test leaves behind may heed nothing else, and is waited for.
            argv = ["systemd-run", "--user", "--quiet", "--collect", "--pipe", "--wait", "--same-dir", f"--unit={self.units}{n}", "--property=KillSignal=SIGKILL",
                    f"--property=RuntimeMaxSec={LIMIT}", *(f"--setenv={k}={v}" for k, v in env.items()), *argv]
        with open(f"{self.tmp}/{n}.log", "wb") as log:  # a session of its own: a Ctrl-C is for this program only, which then ends them all
            p = subprocess.Popen(argv, cwd=ROOT, env=None if self.services else env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.running[p] = n, name, time.monotonic()

    def look(self):
        """Take note of the parts that have ended."""
        if not self.services:
            self.reap()
        for p, (n, name, began) in [*self.running.items()]:
            took = time.monotonic() - began
            if p.poll() is not None:
                del self.running[p]
                self.ended(n, name, p.returncode, took)
            elif took > LIMIT and not self.services:
                p.kill()

    def ended(self, n, name, status, took):
        with open(f"{self.tmp}/{n}.log", encoding="utf-8", errors="replace") as log:
            said = log.read()
        ran = re.findall(r"^Ran (\d+) tests? in .*\n\n.*?(?:skipped=(\d+).*)?$", said, re.M)
        tests, skipped = (int(number or 0) for number in ran[-1]) if ran else (0, 0)
        self.tests += tests
        self.skipped += skipped
        why = (f"ran out of time ({LIMIT} s)" if took >= LIMIT else "died" if not ran else
               "ran no test" if not tests + skipped else "failed" if status else "")
        if why:
            self.failed += 1
            print(f"{name} {why} after {took:.0f} s:\n{said}", flush=True)

    def reap(self):
        """Without services this process is the parent of all that the tests leave behind, as init would be: what has ended must
        go, as tests look whether a process is there."""
        with contextlib.suppress(ChildProcessError):
            while gone := os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                part = next((p for p in self.running if p.pid == gone.si_pid), None)
                part.poll() if part else os.waitpid(gone.si_pid, 0)

    def end(self):
        """End what still runs, and leave nothing behind."""
        if self.services:
            while any(p.poll() is None for p in self.running):  # again, as one may only now be starting
                subprocess.run(["systemctl", "--user", "stop", self.units + "*"], stderr=subprocess.DEVNULL)
        else:
            while left := self.left():
                for pid in left:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
                self.reap()
        shutil.rmtree(self.tmp, ignore_errors=True)
        if os.path.exists(self.tmp):  # a test that was ended had taken a right away
            subprocess.run(["chmod", "-R", "u+rwX", self.tmp])
            shutil.rmtree(self.tmp)

    @staticmethod
    def left():
        """All processes below this one."""
        every, found = processes(), [os.getpid()]
        for parent in found:
            found += [pid for pid, (of, _) in every.items() if of == parent]
        return found[1:]


def main(names):
    began, told = time.monotonic(), []
    for sig in heeded():
        signal.signal(sig, lambda sig, _: told.append(sig))
    services = bool(shutil.which("systemd-run")) and not subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--wait", "true"],
                                                                        stdin=subprocess.DEVNULL, capture_output=True).returncode
    if not services:
        if session_pid():
            sys.exit("The tests were not run: there is no systemd user manager to run them in services of their own, and below omp they would end its session.")
        print("No systemd user manager: the tests run without services of their own.", flush=True)
        ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER: what the tests leave behind stays below this process
    os.chdir(ROOT)
    names = names or sorted(f"tests.{os.path.basename(f)[:-3]}" for f in glob.glob("tests/test_*.py"))
    waiting = [*enumerate(sorted(dict.fromkeys(part for name in names for part in parts(name)), key=place))]
    run, count = Run(services), len(waiting)
    try:
        while (waiting or run.running) and not told:
            while waiting and len(run.running) < AT_ONCE and not told:
                run.start(*waiting.pop(0))
            run.look()
            time.sleep(0.05)
    finally:
        ignore_ends()
        run.end()
    if told:
        sys.exit(128 + told[0])
    print(f"{run.tests} tests, {run.skipped} skipped, {time.monotonic() - began:.0f} s: {f'{run.failed} of {count} parts failed' if run.failed else 'OK'}")
    sys.exit(bool(run.failed))


if __name__ == "__main__":
    main(sys.argv[1:])
