"""autoteam/system/windows.py on its own: locks, commands that end with all they started, being told to end, processes."""
import ctypes
import errno
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
if os.name == "nt":
    from autoteam import system
    from autoteam.system import windows


def python(code, *args, **options):
    """A program of its own that has the module as `system`."""
    head = f"import os, sys, time\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\n"
    return subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", head + code, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **options)


@unittest.skipUnless(os.name == "nt", "Windows only")
class System(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.addCleanup(self.end_what_is_left)  # a test that fails must leave none either
        self.dir = d.name.replace("\\", "/")

    def until(self, condition, what, most=15):
        end = time.time() + most
        while not condition():
            self.assertLess(time.time(), end, f"waited for {what}")
            time.sleep(0.05)

    def read(self, path):
        try:
            with open(path) as f:
                return f.read()
        except OSError:  # not there yet, or just being written
            return ""

    def left(self):
        """The programs whose last argument is this test's directory."""
        return [pid for pid, (_, name) in system.processes().items() if name == "python" and system.arguments(pid)[-1:] == [self.dir]]

    def end_what_is_left(self):
        for pid in self.left():
            os.kill(pid, 9)

    def gone(self, pid):
        return pid not in system.processes()

    def pid_in(self, name):
        path = f"{self.dir}/{name}"
        self.until(lambda: self.read(path).strip(), f"{name} to be written")
        return int(self.read(path))

    # ---- locks ----
    def test_a_lock_keeps_others_out_and_ends_with_its_holder(self):
        path = f"{self.dir}/lock"
        p = python("with system.lock(sys.argv[1]):\n    print('has it', flush=True)\n    time.sleep(60)", path)
        self.assertEqual(p.stdout.readline(), "has it\n")
        self.assertIsNone(system.try_lock(path))
        with open(path) as f:  # it can be read all the same
            self.assertEqual(f.read(), "")
        p.kill()
        p.communicate()
        with system.lock(path):
            pass

    def test_who_waits_for_a_lock_says_so_and_gets_it(self):
        path = f"{self.dir}/lock"
        with system.lock(path):
            p = python("with system.lock(sys.argv[1], 'waiting'):\n    print('has it')", path)
            self.assertEqual(p.stdout.readline(), "waiting\n")
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(1)
        self.assertEqual(p.communicate(timeout=10)[0], "has it\n")

    def test_a_directory_is_one_s_own(self):
        with system.lock_directory(self.dir) as ours:
            self.assertTrue(ours)
            p = python("with system.lock_directory(sys.argv[1]) as ours:\n    print(ours)", self.dir)
            self.assertEqual(p.communicate(timeout=10)[0], "False\n")
        with system.lock_directory(self.dir) as ours:
            self.assertTrue(ours)

    def test_a_file_that_somebody_reads_is_replaced_when_he_is_done(self):
        for name in "old", "new":
            with open(f"{self.dir}/{name}", "w") as f:
                f.write(name)
        p = python("with open(sys.argv[1]):\n    print('reads', flush=True)\n    time.sleep(0.5)", f"{self.dir}/old")
        self.addCleanup(p.communicate)
        p.stdout.readline()
        with self.assertRaises(PermissionError):
            os.replace(f"{self.dir}/new", f"{self.dir}/old")
        system.patiently(os.replace, f"{self.dir}/new", f"{self.dir}/old")
        self.assertEqual(self.read(f"{self.dir}/old"), "new")

    def test_who_waits_for_a_lock_can_be_told_to_end(self):
        path = f"{self.dir}/lock"
        with system.lock(path):
            p = python(self.CLEAN + "    with system.lock(sys.argv[1], 'waiting'):\n        pass", path)
            self.assertEqual([p.stdout.readline(), p.stdout.readline()], ["up\n", "waiting\n"])
            system.tell_to_end(p.pid)
            self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("cleaned\n", 143))

    def test_what_cannot_be_locked_is_an_error_and_not_somebody_s_lock(self):
        # A disk that has no locks says EINVAL. Taken for a lock, it was waited for for ever.
        with mock.patch.object(windows.msvcrt, "locking", side_effect=OSError(errno.EINVAL, "no locks here")):
            for how in system.try_lock, lambda path: system.lock(path).__enter__():
                with self.assertRaisesRegex(OSError, "no locks here"):
                    how(f"{self.dir}/lock")

    def test_what_is_forbidden_is_said_after_a_second_and_what_is_missing_at_once(self):
        with open(f"{self.dir}/kept", "w"):
            os.chmod(f"{self.dir}/kept", 0o444)
        self.addCleanup(os.chmod, f"{self.dir}/kept", 0o666)
        for do, name, error, least, most in ((os.remove, "kept", PermissionError, 1, 3), (os.remove, "none", FileNotFoundError, 0, 0.5)):
            began = time.monotonic()
            with self.assertRaises(error):
                system.patiently(do, f"{self.dir}/{name}")
            self.assertTrue(least <= time.monotonic() - began < most, name)

    # ---- commands ----
    def test_a_command_that_cannot_be_started_leaves_nothing(self):
        def handles():
            n = ctypes.c_ulong()
            ctypes.windll.kernel32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(n))
            return n.value

        def not_there():
            with self.assertRaises(FileNotFoundError):
                system.output_of([f"{self.dir}/none.exe"])

        def not_ours():  # Windows does not let it into the job
            with mock.patch.object(windows.kernel, "AssignProcessToJobObject", lambda *_: 0), self.assertRaises(OSError):
                system.run_apart([sys.executable, "-c", "import time; time.sleep(600)", self.dir])
            self.until(lambda: not self.left(), "the command to end")
        for fails in not_there, not_ours:
            with self.subTest(fails.__name__):
                fails()
                before = handles()
                for _ in range(20):
                    fails()
                self.assertLess(handles() - before, 10)

    def test_told_to_end_while_a_command_starts_it_leaves_nothing(self):
        # At the worst moment: the command is there, held, and not in the job yet.
        code = """import signal
from autoteam.system import windows
assign = windows.kernel.AssignProcessToJobObject
def told(*args):
    signal.raise_signal(signal.SIGTERM)
    print('told', flush=True)
    return assign(*args)
with system.cleaning_up(lambda: print('cleaned', flush=True)):
    windows.kernel.AssignProcessToJobObject = told
    system.run_apart([sys.executable, '-c', 'import time; time.sleep(600)', sys.argv[1]])
"""
        p = python(code, self.dir)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("told\ncleaned\n", 143))
        self.until(lambda: not self.left(), "the command to end")

    def test_told_to_end_at_any_moment_a_command_goes_too(self):
        for n in range(20):
            with self.subTest(after_ms=n * 5):
                p = python(self.CLEAN + "    system.output_of([sys.executable, '-c', 'import time; time.sleep(600)', sys.argv[1]])", self.dir)
                self.assertEqual(p.stdout.readline(), "up\n")
                time.sleep(n / 200)
                system.tell_to_end(p.pid)
                self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("cleaned\n", 143))
            self.until(lambda: not self.left(), "the command to end")

    def test_what_a_command_said_is_whole_and_it_can_be_told_to_end_meanwhile(self):
        status, out = system.output_of([sys.executable, "-c", "import sys, time\nfor _ in range(3):\n    sys.stdout.write('x' * 300_000); sys.stdout.flush(); time.sleep(0.3)"])
        self.assertEqual((status, len(out)), (0, 900_000))
        p = subprocess.Popen([sys.executable, "-B", "-W", "always", "-c", f"import sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\n" + self.CLEAN +
                              "    system.output_of([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(600)'])"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(p.stdout.readline(), "up\n")
        time.sleep(1)
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("cleaned\n", 143))

    def heavy(self, *argv, cwd=None):
        """What a program says that T heavy runs, with self.dir first on PATH."""
        with open(f"{self.dir}/out", "wb") as f:
            r = subprocess.run([sys.executable, "-B", "-c", f"import sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\nsys.exit(system.run_through(sys.argv[1:]))", *argv],
                               stdout=f, stderr=f, cwd=cwd, env={**os.environ, "PATH": self.dir.replace("/", "\\") + os.pathsep + os.environ["PATH"]})
        return r.returncode, self.read(f"{self.dir}/out")

    def write(self, name, text):
        os.makedirs(os.path.dirname(f"{self.dir}/{name}"), exist_ok=True)
        with open(f"{self.dir}/{name}", "w", newline="") as f:
            f.write(text)

    def test_cmd_does_not_read_what_is_meant_for_npm(self):
        self.write("said.cmd", "@echo off\r\necho cmd %*\r\n")
        self.assertEqual(self.heavy("said", "a"), (0, "cmd a\n"))
        self.write("said", '#!/bin/sh\nprintf "[%s]" "$@"\n')
        self.assertEqual(self.heavy("said", "a"), (0, "cmd a\n"))
        self.assertEqual(self.heavy("said", "a|b", "%PATH%", "c&d", "^e", "f g"), (0, "[a|b][%PATH%][c&d][^e][f g]"))

    def test_a_program_is_not_looked_for_where_one_stands(self):
        self.write("here/make.bat", "@echo the wrong one\r\n")
        self.write("make", "#!/bin/sh\necho the right one\n")
        self.assertEqual(self.heavy("make", cwd=f"{self.dir}/here"), (0, "the right one\n"))
        self.assertEqual(self.heavy("./make.bat", cwd=f"{self.dir}/here"), (0, "the wrong one\n"))

    def test_bash_is_git_s(self):
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "where.exe"), f"{self.dir}/bash.exe")  # as WSL's is on PATH
        self.assertEqual(self.heavy("bash", "-c", 'echo "$0"', 'a "b"'), (0, 'a "b"\n'))
        top = os.path.dirname(os.path.dirname(shutil.which("git")))
        for place in "cmd", "bin", r"ucrt64\bin", r"mingw64\libexec\git-core":  # the last is first on PATH in a git hook
            with self.subTest(place), mock.patch.object(shutil, "which", lambda _: rf"{top}\{place}\git.exe"):
                self.assertEqual(windows.bash.__wrapped__(), rf"{top}\bin\bash.exe")

    def test_a_command_arrives_in_bash_as_it_was_written(self):
        for command, said in (('printf "[%s]" "a b" \'c"d\' "e\\\\f"', '[a b][c"d][e\\f]'), ('"echo"', "\n"), ("x='1 2'\necho $x | sed s/1/9/", "9 2\n"), ("exit 7", "")):
            with self.subTest(command):
                status, out = system.output_of(system.shell(command))
                self.assertEqual((status, out.decode()), (7 if command == "exit 7" else 0, said))

    def test_what_windows_cannot_start_goes_through_bash_with_its_arguments(self):
        with open(f"{self.dir}/said.sh", "w", newline="\n") as f:
            f.write('#!/bin/sh\nprintf "[%s]" "$@"\n')
        status, out = system.output_of(system.program([f"{self.dir}/said.sh", "a b", 'c"d', "e\\", "$HOME", "*"]))
        self.assertEqual((status, out.decode()), (0, '[a b][c"d][e\\][$HOME][*]'))

    def test_nothing_that_a_command_started_stays_behind(self):
        leave = f"trap '' TERM; sleep 60 & cat /proc/$!/winpid >{self.dir}/left; exit 3"
        self.assertEqual(system.run_through(system.shell(leave)), 3)
        left = self.pid_in("left")
        self.until(lambda: self.gone(left), "the sleep to end")

    def test_a_command_ends_with_the_program_that_runs_it(self):
        gate = f"cat /proc/$$/winpid >{self.dir}/gate; exec sleep 60"
        p = python("with open(sys.argv[1] + '/lock', 'a') as f:\n    system.run_holding(f, system.shell(sys.argv[2]))", self.dir, gate)
        gate = self.pid_in("gate")
        p.kill()
        p.communicate()
        self.until(lambda: self.gone(gate), "the gate to end")

    def test_a_time_limit_and_the_status_it_leaves(self):
        began = time.monotonic()
        status = system.run_apart(system.within(1, system.shell(f"cat /proc/$$/winpid >{self.dir}/slow; exec sleep 60")))
        self.assertTrue(system.timed_out(status), status)
        self.assertLess(time.monotonic() - began, 15)
        slow = self.pid_in("slow")
        self.until(lambda: self.gone(slow), "the command to end")
        self.assertEqual(system.run_apart(system.within(30, system.shell("exit 5"))), 5)
        self.assertEqual(system.limited(0, ["x"]), ["x"])
        self.assertEqual(system.run_apart(system.gently(system.shell("exit 6"))), 6)

    # ---- being told to end ----
    CLEAN = "system.begin()\nwith system.cleaning_up(lambda: print('cleaned', flush=True)):\n    print('up', flush=True)\n"

    def test_a_program_that_is_told_to_end_cleans_up_and_takes_its_command_along(self):
        p = python(self.CLEAN + "    system.run_apart(system.shell(sys.argv[1]))", f"cat /proc/$$/winpid >{self.dir}/gate; exec sleep 60")
        self.assertEqual(p.stdout.readline(), "up\n")
        gate = self.pid_in("gate")
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("cleaned\n", 143))
        self.until(lambda: self.gone(gate), "the gate to end")

    def test_it_is_told_only_when_it_can_hear(self):
        p = python(self.CLEAN + "    with system.held_back():\n        system.output_of([sys.executable, '-c', 'import time; time.sleep(2)'])\n        print('through', flush=True)\n    print('never')")
        self.assertEqual(p.stdout.readline(), "up\n")
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("through\ncleaned\n", 143))

    def test_one_that_cleans_nothing_up_ends_at_once(self):
        for code in "system.begin()\nprint('up', flush=True)\ntime.sleep(60)", "print('up', flush=True)\ntime.sleep(60)":  # the second does not listen
            p = python(code)
            self.assertEqual(p.stdout.readline(), "up\n")
            system.tell_to_end(p.pid)
            self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("", 143))

    def test_a_second_word_and_one_to_who_has_gone_change_nothing(self):
        p = python("system.begin()\nwith system.cleaning_up(lambda: (time.sleep(1), print('cleaned', flush=True))):\n    print('up', flush=True)\n    time.sleep(1)\n    time.sleep(60)")
        self.assertEqual(p.stdout.readline(), "up\n")
        for _ in range(3):
            system.tell_to_end(p.pid)
            time.sleep(0.5)
        self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("cleaned\n", 143))
        system.tell_to_end(p.pid)
        system.tell_to_end(4_000_000_000)

    def test_it_is_told_also_when_its_handler_changes_just_then(self):
        # The thread that hears it has read held_back's handler, and is slow to use it.
        code = """import signal, threading
read = signal.getsignal
def slowly(sig):
    handler = read(sig)
    if threading.current_thread() is not threading.main_thread():
        time.sleep(1)
    return handler
system.begin()
with system.held_back():
    signal.getsignal = slowly
    print('up', flush=True)
    time.sleep(0.5)
time.sleep(30)
"""
        p = python(code)
        self.assertEqual(p.stdout.readline(), "up\n")
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("", 143))

    def test_who_cannot_have_the_event_is_not_told_by_that(self):
        p = python("sys.stdin.readline()\nsystem.begin()\nprint('up', flush=True)\ntime.sleep(60)", stdin=subprocess.PIPE)
        other = ctypes.windll.kernel32.CreateMutexW(None, False, windows.ending(p.pid))  # somebody else has the name for something of his own
        self.addCleanup(ctypes.windll.kernel32.CloseHandle, other)
        p.stdin.write("\n")
        p.stdin.flush()
        self.assertEqual(p.stdout.readline(), "up\n")
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("", 143))

    def test_an_event_is_one_process_s_and_not_its_number_s(self):
        self.pretend({}, {10: 300})
        before = windows.ending(10)
        self.pretend({}, {10: 400})
        self.assertNotEqual(windows.ending(10), before)

    def test_a_command_goes_on_without_streams(self):
        code = f"import sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import cli\nsys.argv = ['x', 'help']\ncli.main()".replace("\\", "/")
        call = f"'{windows.PYTHON}' -B -c \"$0\""
        for closed, said in (">&-", 0), ("2>&-", 1):
            status, out = system.output_of([windows.bash(), "-c", f" {call} {closed}", code])
            self.assertEqual((status, bool(out)), (0, bool(said)), out)

    def test_who_waits_to_end_a_process_keeps_its_number(self):
        """Else another process could have it by then, and would be ended."""
        p = python("time.sleep(60)")
        pid = p.pid
        python(f"system.end_later({pid}, 2)").communicate(timeout=10)
        p.kill()
        p.communicate()
        p._handle.Close()
        self.until(lambda: self.gone(pid), "the process to end")
        with windows.opened(pid, 0x1000) as h:
            self.assertTrue(h)

    def test_a_process_is_ended_later_and_nobody_waits_for_that(self):
        p = python("time.sleep(60)")
        teller = python(f"system.end_later({p.pid}, 1)")
        began = time.monotonic()
        teller.communicate(timeout=10)
        self.assertLess(time.monotonic() - began, 5)
        p.communicate(timeout=15)
        self.assertEqual(p.returncode, 143)

    # ---- processes ----
    def test_what_is_known_of_a_process(self):
        os.makedirs(f"{self.dir}/a b/\u00fc")
        p = python("print('up', flush=True)\ntime.sleep(60)", "one two", 'th"ree', cwd=f"{self.dir}/a b/\u00fc")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        p.stdout.readline()
        self.assertEqual(system.process(p.pid), (os.getpid(), "python"))
        self.assertEqual(system.arguments(p.pid)[-2:], ["one two", 'th"ree'])
        self.assertEqual(os.path.realpath(system.working_directory(p.pid)), os.path.realpath(f"{self.dir}/a b/\u00fc"))
        self.assertEqual((system.process(4_000_000_000), system.arguments(4_000_000_000), system.working_directory(4_000_000_000)), (None, [], ""))
        self.assertIn(("python", system.arguments(p.pid)), list(system.below(os.getpid())))

    def test_a_number_that_another_process_has_now_is_no_parent(self):
        """Windows gives a number again as soon as it is free, and who has a parent keeps its number: this went round for ever."""
        self.pretend({10: (20, "python"), 20: (30, "bash"), 30: (10, "omp")}, {10: 300, 20: 200, 30: 400})
        self.assertEqual(list(windows.ancestors(10)), [(20, "bash")])
        self.assertEqual([name for name, _ in windows.below(30)], [])

    def test_the_sessions_in_a_directory_however_it_is_spelled(self):
        os.makedirs(f"{self.dir}/a b")
        subprocess.run(["cmd", "/c", "mklink", "/J", f"{self.dir}/link".replace("/", "\\"), f"{self.dir}/a b".replace("/", "\\")], check=True, stdout=subprocess.DEVNULL)
        p = python("print('up', flush=True)\ntime.sleep(60)", cwd=f"{self.dir}/a b")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        p.stdout.readline()
        # 7 is an omp that got the number of what had started p; 8 is p's helper.
        self.pretend({7: (0, "omp"), p.pid: (7, "omp"), 8: (p.pid, "omp")}, {7: 300, p.pid: 200, 8: 400})
        for directory in f"{self.dir}/a b", f"{self.dir}/A B".upper(), f"{self.dir}/link":
            self.assertEqual(list(windows.sessions_in(directory)), [p.pid], directory)
        self.assertEqual(list(windows.sessions_in(self.dir)), [])

    def pretend(self, processes, created):
        """Other processes, and when they began (0 for one of another user)."""
        for name, value in ("processes", lambda: processes), ("created", lambda pid: created.get(pid, 0)):
            patch = mock.patch.object(windows, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_another_user_s_process_ends_the_way_up_and_down(self):
        self.pretend({10: (20, "python"), 20: (30, "omp"), 30: (40, "services"), 11: (10, "elevated")}, {10: 300, 20: 200})
        self.assertEqual(list(windows.ancestors(10)), [(20, "omp")])
        self.assertEqual(list(windows.below(30)), [])
        self.assertEqual(list(windows.below(10)), [])
        self.assertEqual(list(windows.ancestors(99)), [])

    def test_a_drive_s_top_directory(self):
        p = python("print('up', flush=True)\ntime.sleep(60)", cwd="C:\\")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        p.stdout.readline()
        self.assertEqual(system.working_directory(p.pid), "C:/")

    # ---- terminals ----
    def test_a_terminal_is_up_until_it_is_ended(self):
        server, code = f"auto-omp-Sys__{os.getpid()}", f"import sys, time; sys.path.insert(0, {ROOT!r}); from autoteam import system; open(sys.argv[1], 'w').write(str(system.in_a_run())); time.sleep(60)"
        psmux = mock.patch.dict(os.environ, PSMUX_DATA_DIR=f"{self.dir}/mux")  # not among the user's own
        psmux.start()
        self.addCleanup(psmux.stop)
        self.assertFalse(system.terminal_alive(server, "Omp-x"))
        self.addCleanup(system.end_terminal, server)
        self.assertEqual(system.tmux(server, "new-session", "-d", "-s", "omp-x", "--", sys.executable, "-B", "-c", code, f"{self.dir}/inside").returncode, 0)
        self.until(lambda: self.read(f"{self.dir}/inside"), "the session to say something")
        self.assertEqual(self.read(f"{self.dir}/inside"), "True")
        self.assertTrue(system.terminal_alive(server, "Omp-x"))
        self.assertFalse(system.terminal_alive(server, "other"))
        self.assertFalse(system.terminal_alive(server + "2", "omp-x"))
        system.end_terminal(server)
        self.assertFalse(system.terminal_alive(server, "omp-x"))

    # ---- names that people have ----
    def test_a_name_with_a_blank_an_umlaut_and_what_a_shell_reads(self):
        ask = "import sys; sys.path.insert(0, sys.argv[1]); from autoteam import system, texts\n"
        for name in "Jo D\u00f6", "O'Brien (x) & Co":
            with self.subTest(name):
                top = f"{self.dir}/{name}/Auto-OMP"
                shutil.copytree(ROOT, top, ignore=lambda _, names: [n for n in names if n in (".git", "tests", "docs", ".superpowers", "__pycache__")])
                env = {**{k: v for k, v in os.environ.items() if not k.startswith(("AUTO_", "TMUX"))}, "USERPROFILE": f"{self.dir}/{name}", "PYTHONDONTWRITEBYTECODE": "1"}

                def said(code):
                    r = subprocess.run([sys.executable, "-X", "utf8", "-c", ask + code, top], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.dir)
                    return r.returncode, r.stdout.decode().replace("\r\n", "\n")
                self.assertEqual(said("print(system.ROOT)"), (0, f"{top}\n".replace(self.dir, os.path.abspath(self.dir).replace("\\", "/"))))
                first = said("sys.exit(system.run_apart(system.shell(texts.CALL + ' budget')))")
                self.assertRegex(first[1], r"\Aagent budget: \d+ .*\nin use: 0\n\Z")
                self.assertEqual(first[0], 0)
                for how in ("system.shell(texts.SELF + ' budget')", "system.limited(1, [*system.PROGRAM, 'budget'])", "system.limited(1, system.shell(texts.CALL + ' budget'))",
                            "system.gently(system.shell(texts.CALL + ' budget'))", "['pwsh', '-NoProfile', '-Command', texts.SELF + ' budget']"):
                    self.assertEqual(said(f"sys.exit(system.run_apart({how}))"), first, how)


if __name__ == "__main__":
    unittest.main()
