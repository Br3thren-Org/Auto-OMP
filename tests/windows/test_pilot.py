"""The autopilot on Windows: the task that starts it, keep.py, which runs it, and what is left when one of them is killed. What the autopilot does with a team
is in tests/test_pilot.py and tests/test_handoff.py."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import test_handoff  # noqa: E402  (the shared ones, beside which this has their name)
import test_pilot  # noqa: E402
from harness import ROOT, PilotEnv, asks  # noqa: E402

if os.name == "nt":
    from autoteam import system
    from autoteam.pilot import Pilot
    from autoteam.system import windows

NAMES = "app", "Grün (2) ü", "100% & x"


def ours(what, name="app"):
    """The processes of this checkout's program that run <what> for a team, also one that is just ending."""
    found = []
    for pid in system.processes():
        line = system.arguments(pid)
        if line[-1:] == [name] and what in " ".join(line) and any(a.startswith(ROOT.replace("\\", "/")) for a in line):
            found.append(pid)
    return found


class Case(unittest.TestCase):
    def home(self, e, name="app"):
        return f"{e.home}/.omp/auto-team/{name}"

    def asking(self, e, call, *args, **env):
        code = f"import json, sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam.system import windows as s\nprint(json.dumps(s.{call}(*sys.argv[1:])))"
        return subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, *args], env={**e.env, **env}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, encoding="utf-8")

    def ask(self, e, call, *args, **env):
        out, err = self.asking(e, call, *args, **env).communicate(timeout=120)
        return json.loads(out), err

    def pilot(self, e, name="app"):
        """The one autopilot that runs, once it does."""
        e.until(lambda: len(ours("__pilot", name)) == 1, 20, "the autopilot")
        return ours("__pilot", name)[0]

    def gone(self, name="app"):
        return not ours("__pilot", name) and not ours("keep.py", name)

    def minute(self, e, name="app"):
        """What Task Scheduler does each minute."""
        e.sh("schtasks", "/run", "/tn", f"\\Auto-OMP\\auto-team-pilot {name}")


class Kept(Case):
    """With no team: the autopilot sleeps before it looks for one."""

    def env(self, *names, **extra):
        e = PilotEnv(FAKE_KEEP="1", **{"AUTO_TEAM_PILOT_POLL": "600", **extra})
        self.addCleanup(e.__exit__)
        for name in names or ("app",):
            os.makedirs(self.home(e, name))
        return e

    def test_start_restart_and_stop(self):
        e = self.env(*NAMES)
        for name in NAMES:
            with self.subTest(name):
                self.assertEqual(self.ask(e, "pilot_state", name), ("inactive", ""))
                self.assertEqual(self.ask(e, "start_pilot", name, ""), (0, ""))
                pilot = self.pilot(e, name)
                self.assertEqual(self.ask(e, "pilot_state", name.upper()), ("active", ""))  # Windows finds a directory whatever its capitals
                self.assertEqual(self.ask(e, "start_pilot", name, ""), (0, ""))
                self.assertEqual(self.pilot(e, name), pilot)  # it stays as it is
                self.assertEqual(self.ask(e, "restart_pilot", name, ""), (0, ""))
                self.assertNotEqual(self.pilot(e, name), pilot)
                self.assertNotIn(pilot, system.processes())
                self.assertEqual(self.ask(e, "stop_pilot", name), (None, ""))
                self.assertTrue(self.gone(name))
                self.assertEqual(self.ask(e, "pilot_state", name), ("inactive", ""))
                self.assertEqual(self.ask(e, "stop_pilot", name), (None, ""))
        self.assertEqual([f for f in os.listdir(f"{e.tmp}/tasks") if f.endswith(".xml")], [])

    def test_there_is_one_however_many_start_it(self):
        e = self.env()
        self.assertEqual([p.communicate(timeout=60) for p in [self.asking(e, "start_pilot", "app", "") for _ in range(4)]], [("0\n", "")] * 4)
        self.pilot(e)
        e.until(lambda: len(ours("keep.py")) == 1, 10, "the other ones to end")
        for _ in range(3):  # beside one that is just ending, too
            self.ask(e, "stop_pilot", "app")
            self.assertEqual(self.ask(e, "start_pilot", "app", ""), (0, ""))
        self.pilot(e)

    def test_a_second_instance_ends_and_leaves_the_first_alone(self):
        """A task that has been deleted and made anew is another one for Windows, which starts it beside what is left of the first."""
        e = self.env()
        self.ask(e, "start_pilot", "app", "")
        first = self.pilot(e), ours("keep.py")
        e.sh("schtasks", "/delete", "/tn", "\\Auto-OMP\\auto-team-pilot app", "/f")
        self.ask(e, "write_pilot_task", "app")
        self.minute(e)
        time.sleep(5)
        self.assertEqual((ours("__pilot"), ours("keep.py")), ([first[0]], first[1]))

    def test_a_log_that_cannot_be_opened_or_cut_keeps_no_autopilot_from_starting(self):
        for what in "locked", "read-only":
            with self.subTest(what):
                e = self.env()
                log = f"{self.home(e)}/pilot-errors.log"
                with open(log, "w") as f:
                    f.write("old\n" * 30_000)
                if what == "locked":
                    h = windows.kernel.CreateFileW(log, 0x80000000, 0, None, 3, 0, None)  # GENERIC_READ, shared with nobody, OPEN_EXISTING
                    self.addCleanup(windows.kernel.CloseHandle, h)
                else:
                    os.chmod(log, 0o444)
                    self.addCleanup(os.chmod, log, 0o666)
                self.assertEqual(self.ask(e, "start_pilot", "app", ""), (0, ""))
                self.pilot(e)
                self.ask(e, "stop_pilot", "app")

    def test_no_event_no_autopilot(self):
        """Nobody could end it. Here the event's name is taken by something else."""
        e = self.env()
        windows.kernel.CreateMutexW.restype = windows.w.HANDLE
        h = windows.kernel.CreateMutexW(None, False, self.ask(e, "pilot_event", "app")[0])
        self.assertTrue(h)
        self.addCleanup(windows.kernel.CloseHandle, windows.w.HANDLE(h))
        self.ask(e, "write_pilot_task", "app")
        self.minute(e)
        e.until(lambda: e.read(self.home(e), "pilot-errors.log").endswith("\n"), 20, "the reason")
        self.assertRegex(e.read(self.home(e), "pilot-errors.log"), r"\A\[[^]]+\] the autopilot cannot start: .*CreateEvent.*\n\Z")
        e.until(self.gone, 10, "keep.py to end")

    def test_a_stop_before_the_task_has_got_going(self):
        e = self.env()
        for n in range(6):
            self.ask(e, "write_pilot_task", "app")
            self.minute(e)
            time.sleep(n / 20)
            self.ask(e, "stop_pilot", "app")
            time.sleep(1.5)
            self.assertTrue(self.gone(), n)

    def test_one_that_is_killed(self):
        e = self.env()
        self.ask(e, "start_pilot", "app", "")
        for what in "__pilot", "keep.py":
            for again in (lambda: self.ask(e, "start_pilot", "app", "")), (lambda: self.minute(e)):
                with self.subTest(what):
                    pilot = self.pilot(e)
                    os.kill(ours(what)[0], 9)
                    e.until(self.gone, 15, "the other one to end")
                    self.assertEqual(self.ask(e, "pilot_state", "app")[0], "activating")
                    again()
                    self.assertNotEqual(self.pilot(e), pilot)
        # keep.py says that it has ended. When keep.py is killed itself, nobody does.
        self.assertRegex(e.read(self.home(e), "pilot-errors.log"), r"\A(\[[^]]+\] the autopilot has ended \(status 9\)\n){2}\Z")

    def test_what_its_programs_say_of_their_own_is_kept_and_stays_small(self):
        e = self.env(AUTO_TEAM_PILOT_POLL="x")  # not the autopilot's own error, which says it in its log, but one is as good as another
        log = f"{self.home(e)}/pilot-errors.log"
        with open(log, "w") as f:
            f.write("old\n" * 30_000)
        self.ask(e, "write_pilot_task", "app")
        for n in 1, 2:
            self.minute(e)
            e.until(lambda: e.read(log).count("(status 1)") == n, 20, "it to fail")
            e.until(self.gone, 10, "keep.py to end")
        self.assertRegex(e.read(log), r"\A(Traceback (?s:.*?)\nValueError: could not convert string to float: 'x'\n\[[^]]+\] the autopilot has ended \(status 1\)\n){2}\Z")

    def test_a_checkout_in_which_a_program_has_a_file_open(self):
        """Git leaves the old file there, and its status is 0."""
        e = self.env()
        e.git_repo()
        d = f"{e.repo}-coder1"
        e.sh("bash", "-ec", f'echo 1 >f; git add f; git commit -qm 1; git branch -f main; git worktree add -q -b team/x "{d}" main; cd "{d}"; echo 2 >f; echo 2 >new; git add .; git commit -qm 2')
        pilot = Pilot("app")
        pilot.home = self.home(e)
        for most, text in ((2, "1\n"), (60, "2\n")):
            with self.subTest(most):
                e.sh("git", "switch", "-q", "-f", "team/x", cwd=d)
                p = subprocess.Popen([sys.executable, "-c", "import sys, time; f = [open(a) for a in sys.argv[2:]]; print(1, flush=True); time.sleep(int(sys.argv[1]))", str(most), f"{d}/f", f"{d}/new"], stdout=subprocess.PIPE)
                self.addCleanup(p.communicate)
                self.addCleanup(p.kill)
                p.stdout.readline()
                pilot.back_to_main([e.repo, d])
                self.assertEqual((e.read(d, "f"), e.sh("git", "rev-parse", "HEAD", cwd=d).stdout), (text, e.sh("git", "rev-parse", "main").stdout))
                self.assertEqual(os.path.exists(f"{d}/new"), most == 60)  # main has none: an old one would look like the next agent's
                self.assertEqual(f"could not replace or remove files in {d} " in e.read(pilot.home, "pilot.log").replace("\\", "/"), most == 60)

    def test_a_task_from_before_auto_omp_or_python_moved(self):
        """Nothing runs, and the state says so. The next start or resume writes the task anew."""
        e = self.env()
        self.ask(e, "write_pilot_task", "app")
        task = f"{e.tmp}/tasks/Auto-OMP_auto-team-pilot app.xml"
        text = e.read(task)
        with open(task, "w") as f:
            f.write(text.replace("keep.py", "gone.py"))
        self.minute(e)
        time.sleep(2)
        self.assertTrue(self.gone())
        self.assertEqual(self.ask(e, "pilot_state", "app"), ("activating", ""))
        self.assertEqual(self.ask(e, "start_pilot", "app", ""), (0, ""))
        self.pilot(e)
        self.assertEqual(e.read(task), text)

    def test_nobody_is_logged_in(self):
        e = self.env()
        status, said = self.ask(e, "start_pilot", "app", "", FAKE_NO_LOGON="1")
        self.assertEqual(status, 1)
        self.assertIn("Windows starts it only while ", said)
        self.assertEqual(self.ask(e, "pilot_state", "app")[0], "activating")

    def test_a_task_that_windows_does_not_take_or_delete(self):
        e = self.env()
        self.assertEqual(self.ask(e, "start_pilot", "app", "", FAKE_REFUSE="/create"), (1, "ERROR: Access is denied.\n"))
        self.ask(e, "start_pilot", "app", "")
        self.assertIn("starts the autopilot again within a minute: delete it in Task Scheduler\n", self.ask(e, "stop_pilot", "app", FAKE_REFUSE="/delete")[1])
        self.assertTrue(self.gone())


class WithATeam(Case):
    """The whole of it: keep.py, the autopilot, its own start and the agents."""

    def env(self, **extra):
        e = PilotEnv(FAKE_KEEP="1", **{**test_pilot.Pilot.ON, **extra})
        self.addCleanup(e.__exit__)
        self.team = test_pilot.Pilot()
        self.addCleanup(self.team.doCleanups)
        e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
        return e

    def next_cycle(self, e, **env):
        """A finished team whose autopilot starts, with an environment of its own."""
        e.team("start", e.repo, "x", "@" + e.write("roster", test_handoff.ROSTER), AUTO_TEAM_AUTOPLAN="0")
        record = f"{self.home(e)}.team"
        text = e.read(record)
        with open(record, "w") as f:
            f.write(text.replace("AUTOPLAN=0", "AUTOPLAN=1"))
        self.team.finish(e)
        self.ask(e, "write_pilot_task", "app")
        # Not through a wrapped schtasks: that hands on the PATH without itself, and the autopilot is to have it.
        e.sh(f"{e.tmp}/fakes/schtasks.exe", "/run", "/tn", "\\Auto-OMP\\auto-team-pilot app", AUTO_TEAM_PILOT_SETTLE="600", **env)

    def test_its_start_of_the_next_cycle_outlives_it_and_opens_no_window(self):
        e, seen, over = self.env(), [], threading.Event()
        user, name = ctypes.windll.user32, ctypes.create_unicode_buffer(256)

        def look():
            def one(h, _):
                pid = windows.w.DWORD()
                if user.IsWindowVisible(h) and h not in known:
                    known.add(h)
                    user.GetWindowThreadProcessId(h, ctypes.byref(pid))
                    user.GetClassNameW(h, name, len(name))
                    # A console's, or Windows Terminal's, whoever has it: Terminal shows a program's, and is not its child. Of the others only ours:
                    # Windows opens some of its own.
                    if watching.is_set() and (name.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")
                                              or any("keep.py" in " ".join(system.arguments(p)) for p, _ in system.ancestors(pid.value))):
                        seen.append((name.value, system.arguments(pid.value)))
                return True
            each = ctypes.WINFUNCTYPE(windows.w.BOOL, windows.w.HWND, windows.w.LPARAM)(one)
            while not over.is_set():
                user.EnumWindows(each, 0)
                if not watching.is_set():  # from here on a window is a new one
                    watching.set()
                time.sleep(0.01)
        known, watching = set(), threading.Event()
        watcher = threading.Thread(target=look)
        watcher.start()
        self.addCleanup(watcher.join)
        self.addCleanup(over.set)
        watching.wait(20)
        self.next_cycle(e)
        e.until(lambda: "Team of 4 running" in self.team.log(e), 120, "the next cycle")
        self.assertEqual(seen, [])
        self.assertEqual([system.process(pid)[1] for pid in ours("__pilot")], ["python"])  # pythonw would have no console for its programs
        os.kill(ours("keep.py")[0], 9)
        e.until(self.gone, 15, "the autopilot to end")
        time.sleep(2)
        self.assertEqual(self.team.up(e), list(test_pilot.AGENTS))
        said = e.read(self.home(e), "pilot.log")
        self.assertRegex(said, r"(?m)^\[[^]]+\] team finished its goal; stopping it and planning cycle 1$")  # nothing has written over it
        self.assertEqual(e.team("stop", e.repo).stderr, "")
        self.assertEqual((self.team.up(e), e.pilot_on()), ([], False))

    def test_a_stop_while_it_starts_the_next_cycle(self):
        e = self.env()
        self.next_cycle(e, PATH=self.team.hold(e, "systemctl", asks("start", "omp-app-coder1")))
        self.team.held(e)
        stop = self.team.begin(e, "stop", e.repo)
        time.sleep(3)
        self.assertIsNone(stop.poll())  # its own start finishes with the agent it is at
        self.assertEqual(self.ask(e, "pilot_state", "app")[0], "deactivating")
        self.team.go(e)
        self.assertEqual(stop.wait(60), 0)
        self.assertNotIn(self.team.ENDING, stop.stdout.read())
        self.assertEqual((self.team.up(e), self.team.free(e), self.gone(), e.pilot_on()), ([], True, True, False))
        self.assertIn("(status 143)", e.read(self.home(e), "start-failed"))
        e.team("start", e.repo, "x", AUTO_TEAM_PREFLIGHT="0", AUTO_TEAM_PILOT_POLL="600")
        self.assertEqual(self.team.up(e), list(test_pilot.AGENTS))
        self.pilot(e)
        e.team("stop", e.repo)
        self.assertTrue(self.gone())

    def test_a_stop_ends_the_first_start_before_it_has_recorded_a_team(self):
        e = self.env()
        start = self.team.begin(e, "start", e.repo, "x", "@" + e.write("roster", test_handoff.ROSTER), AUTO_TEAM_PREFLIGHT="0", PATH=self.team.hold(e, "git", "*'worktree list'*"))
        self.team.held(e)
        stop = self.team.begin(e, "stop", e.repo)
        self.team.told(stop)
        self.team.go(e)
        self.assertEqual((stop.stdout.read(), stop.wait(30)), (f"auto-team: no team recorded for {e.repo}\n", 1))
        self.assertEqual((start.wait(30), self.team.up(e), self.team.free(e)), (143, [], True))

    def test_a_stop_ends_the_planner(self):
        e = self.env(FAKE_OMP_PLAN='cat /proc/$$/winpid >"$HOME/planner"; sleep 300; true')
        self.next_cycle(e)
        e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
        began = time.monotonic()
        e.team("stop", e.repo)
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual((self.gone(), system.process(int(e.read(e.home, "planner")))), (True, None))

    def test_an_architect_while_a_program_reads_the_old_roster_and_brief(self):
        """Windows replaces no open file. A virus scanner has one open for a moment, and then again."""
        e, over = self.env(FAKE_OMP_IDLE="1", AUTO_TEAM_PILOT_POLL="600"), threading.Event()
        os.makedirs(self.home(e))
        files = [f"{self.home(e)}/{f}" for f in ("roster", "brief.md")]
        for f in files:
            with open(f, "w") as out:
                out.write("old\n")

        def scan():
            while not over.is_set():
                held = [open(f) for f in files if os.path.exists(f)]
                time.sleep(0.5)
                for f in held:
                    f.close()
                time.sleep(0.1)
        scanner = threading.Thread(target=scan)
        scanner.start()
        self.addCleanup(scanner.join)
        self.addCleanup(over.set)
        e.team("architect", e.repo, "Prepare it", "@" + e.write("mine", test_handoff.ROSTER))
        self.assertEqual(e.read(files[1]), "Prepare it\n")
        over.set()
        e.team("stop", e.repo)

    def test_the_architect_s_autopilot_and_its_end(self):
        """'architect' starts it anew, and with the autopilot off it ends itself, for good, once a start by hand has taken over."""
        e = self.env(AUTO_TEAM_AUTOPLAN="0", FAKE_OMP_IDLE="1", AUTO_TEAM_PILOT_POLL="4")
        e.team("architect", e.repo, "Prepare it")
        first = self.pilot(e)
        self.assertIn("has not given up", e.team("architect", e.repo, "--resume", check=False).stderr)
        with open(f"{self.home(e)}/architect", "w") as f:
            f.write("failed: x\n")
        e.team("architect", e.repo, "--resume")
        self.assertNotEqual(self.pilot(e), first)
        e.team("start", e.repo, "By hand", AUTO_TEAM_PREFLIGHT="0")
        e.until(self.gone, 60, "the autopilot to end itself")
        self.assertEqual((e.pilot_on(), self.ask(e, "pilot_state", "app")[0]), (False, "inactive"))
        e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
