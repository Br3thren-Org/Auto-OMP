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
    from tests.windows.harness import Stays, launcher, store_powershell


def python(code, *args, **options):
    """A program of its own that has the module as `system`."""
    head = f"import os, sys, time\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\n"
    return subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", head + code, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", **options)


@unittest.skipUnless(os.name == "nt", "Windows only")
class System(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp().replace("\\", "/")
        # Windows deletes nothing that a process still uses, so this also shows that none is left.
        self.addCleanup(self.until, lambda: shutil.rmtree(self.dir, ignore_errors=True) or not os.path.exists(self.dir), f"the processes that use {self.dir} to end")
        self.addCleanup(self.end_what_is_left)  # a test that fails must leave none either

    def until(self, condition, what, most=15):
        end = time.time() + most
        while not condition():
            self.assertLess(time.time(), end, f"waited for {what}")
            time.sleep(0.05)

    def read(self, path):
        try:
            with open(path, encoding="utf-8") as f:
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
        with open(path, encoding="utf-8") as f:  # it can be read all the same
            self.assertEqual(f.read(), "")
        p.kill()
        p.communicate()
        with system.lock(path):
            pass

    def test_whether_a_lock_is_held_can_be_asked_and_is_in_nobody_s_way(self):
        file, directory = f"{self.dir}/lock", f"{self.dir}/team"
        os.mkdir(directory)
        for path, name, how in (file, file, system.lock), (directory, f"{directory}/.lock", system.lock_directory):
            with self.subTest(how.__name__):
                self.assertFalse(system.lock_held(path))  # there is no such file yet
                with how(path):
                    self.assertTrue(system.lock_held(path))
                self.assertFalse(system.lock_held(path))
                with open(name, "rb") as f:  # as lock_held has it open at that moment
                    p = python(f"with system.{how.__name__}(sys.argv[1]) as ours:\n    print(bool(ours))", path)
                    self.addCleanup(p.kill)
                    self.assertEqual(p.communicate(timeout=10)[0], "True\n")
                    self.assertEqual(f.read(), b"")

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
            with open(f"{self.dir}/{name}", "w", encoding="utf-8") as f:
                f.write(name)
        p = python("with open(sys.argv[1]):\n    print('reads', flush=True)\n    time.sleep(0.5)", f"{self.dir}/old")
        self.addCleanup(p.communicate)
        p.stdout.readline()
        with self.assertRaises(PermissionError):
            os.replace(f"{self.dir}/new", f"{self.dir}/old")
        system.patiently(os.replace, f"{self.dir}/new", f"{self.dir}/old")
        self.assertEqual(self.read(f"{self.dir}/old"), "new")

    def test_what_several_add_to_a_file_at_once_all_arrives(self):
        path = f"{self.dir}/log"
        adds = [python("from autoteam import board\nfor n in range(300):\n    board.write(sys.argv[1], f'{sys.argv[2]} {n}\\n', 'a')", path, str(k)) for k in range(4)]
        self.assertEqual([p.communicate(timeout=60)[0] for p in adds], [""] * 4)
        self.assertEqual(sorted(self.read(path).split("\n")[:-1]), sorted(f"{k} {n}" for k in range(4) for n in range(300)))

    def test_who_reads_a_file_keeps_nobody_from_removing_it(self):
        """As auto-omp.ps1 removes a run's and omp renames a session's. Read until somebody is in the way, which a plain open() soon is."""
        for code in "board.read(sys.argv[1])", "list(omp_session.records(sys.argv[1], (b'x',)))":
            with self.subTest(code):
                path = f"{self.dir}/file"
                reads = python(f"import omp_session\nfrom autoteam import board\nprint('up', flush=True)\nwhile os.path.exists(sys.argv[1] + '-reads'):\n    try:\n        {code}\n"
                               "    except OSError:\n        pass", path)
                for name in path, path + "-reads":
                    with open(name, "w"):
                        pass
                self.addCleanup(reads.communicate)
                self.assertEqual(reads.stdout.readline(), "up\n")
                try:
                    for _ in range(2000):
                        system.patiently(open, path, "w").close()
                        os.remove(path)
                finally:
                    os.remove(path + "-reads")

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

    def test_an_error_of_windows_own_is_said(self):
        # Only "nobody reads the output any more" ends a command without a word, and Windows has the same number for much else.
        fails = {"the lock": "windows.msvcrt.locking = fail(OSError(22, 'no locks here'))\n    system.try_lock(PATH)",
                 "the job": "windows.kernel.CreateJobObjectW = lambda *_: ctypes.set_last_error(1450)\n    system.run_apart(['x'])",
                 "the start": "subprocess.Popen = fail(ctypes.WinError(740))\n    system.run_apart(['x'])"}  # it asks for an administrator's rights
        for what, code in fails.items():
            with self.subTest(what):
                p = python("import ctypes, subprocess\nPATH = sys.argv[1]\nfrom autoteam import cli\nfrom autoteam.system import windows\ndef fail(e):\n    def raises(*_, **__):\n        raise e\n    return raises\n"
                           f"def budget():\n    {code}\ncli.COMMANDS['budget'] = budget, 0, ''\nsys.argv = ['x', 'budget']\ncli.main()", f"{self.dir}/lock")
                said = p.communicate(timeout=10)[0]
                self.assertEqual(p.returncode, 1, said)
                self.assertRegex(said, {"the lock": r"\Aauto-team: .*no locks here: '.*/lock'\n\Z", "the job": r"\Aauto-team: .*1450.*CreateJobObject",
                                        "the start": r"\Aauto-team: .*740"}[what])

    def test_a_reader_that_has_gone_ends_a_command_without_a_word(self):
        code = "from autoteam import cli\ncli.COMMANDS['budget'] = lambda: sys.stdin.read() + print('x' * 100_000), 0, ''\nsys.argv = ['x', 'budget']\ncli.main()"
        p = subprocess.Popen([sys.executable, "-B", "-c", f"import sys\nsys.path.insert(0, {ROOT!r})\n{code}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdout.close()
        p.stdin.close()
        with p.stderr:
            self.assertEqual((p.stderr.read(), p.wait(10)), (b"", 141))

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

        def not_let_go():
            with mock.patch.object(windows.ntdll, "NtResumeProcess", lambda *_: -0x3FFFFFDE), self.assertRaises(PermissionError):  # ACCESS_DENIED
                system.run_apart([sys.executable, "-c", "import time; time.sleep(600)", self.dir])
            self.until(lambda: not self.left(), "the command to end")
        for fails in not_there, not_ours, not_let_go:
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
        for cleans, said in (True, "told\ncleaned\n"), (False, "told\n"):
            with self.subTest(cleans=cleans):
                p = python(code if cleans else code.replace("with system.cleaning_up(lambda: print('cleaned', flush=True)):", "if True:"), self.dir)
                self.assertEqual((p.communicate(timeout=15)[0], p.returncode), (said, 143))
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

    def test_told_to_end_while_one_command_follows_another(self):
        for n in range(30):
            with self.subTest(after_ms=n * 3):
                p = python("system.begin()\nprint('up', flush=True)\ntry:\n    for _ in range(300):\n        system.run_apart(['cmd', '/c', 'exit'])\nfinally:\n    print('never')")
                self.assertEqual(p.stdout.readline(), "up\n")
                time.sleep(0.05 + n * 0.003)
                system.tell_to_end(p.pid)
                self.assertEqual((p.communicate(timeout=15)[0], p.returncode), ("", 143))

    def test_what_a_command_said_is_whole_and_it_can_be_told_to_end_meanwhile(self):
        status, out = system.output_of([sys.executable, "-c", "import sys, time\nfor _ in range(3):\n    sys.stdout.write('x' * 300_000); sys.stdout.flush(); time.sleep(0.3)"])
        self.assertEqual((status, len(out)), (0, 900_000))
        p = subprocess.Popen([sys.executable, "-B", "-W", "always", "-c", f"import sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import system\n" + self.CLEAN +
                              "    system.output_of([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(600)'])"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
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
        with open(f"{self.dir}/{name}", "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def test_cmd_does_not_read_what_is_meant_for_npm(self):
        self.write("said.cmd", "@echo off\r\necho cmd %*\r\n")
        self.assertEqual(self.heavy("said", "a"), (0, "cmd a\n"))
        self.write("said", '#!/bin/sh\nprintf "[%s]" "$@"\n')
        self.assertEqual(self.heavy("said", "a"), (0, "cmd a\n"))
        self.assertEqual(self.heavy("said", "a|b", "%PATH%", "c&d", "^e", "f g"), (0, "[a|b][%PATH%][c&d][^e][f g]"))

    def test_a_program_is_not_looked_for_where_one_stands(self):
        # A name that no machine has: a make.exe further on PATH would be taken before this script, which has no ending.
        self.write("here/ao-build.bat", "@echo the wrong one\r\n")
        self.write("ao-build", "#!/bin/sh\necho the right one\n")
        self.assertEqual(self.heavy("ao-build", cwd=f"{self.dir}/here"), (0, "the right one\n"))
        self.assertEqual(self.heavy("./ao-build.bat", cwd=f"{self.dir}/here"), (0, "the wrong one\n"))

    def test_where_a_program_is_looked_for(self):
        """Never where the caller stands, which may be a repository with a git.exe of its own. Python looks there first, before 3.12 in any case."""
        os.mkdir(f"{self.dir}/repo")
        for name in "git.exe", "pwsh.exe":
            shutil.copy(launcher(), f"{self.dir}/repo/{name}")
        for name in "python", "psmux", "ao-tool":
            self.write(f"repo/{name}.bat", "")
        self.write("theirs/ao-tool.cmd", "")
        theirs = f"{self.dir}/theirs".replace("/", "\\")
        code = ("from autoteam.system import windows\nprint(system.RUNNER[0])\nfor name, *path in ('git',), ('git.exe',), ('python',), ('ao-tool',), ('ao-tool', sys.argv[1]), ('ao-tool.cmd', sys.argv[1]), ('.\\\\ao-tool.bat',):\n"
                "    print(windows.on_path(name, *path))\nprint(system.which('ao-tool'), windows.psmux(), system.bash())")
        for more in {}, {"NoDefaultCurrentDirectoryInExePath": "1"}:
            with self.subTest(more):
                env = {k: v for k, v in os.environ.items() if k.upper() != "NODEFAULTCURRENTDIRECTORYINEXEPATH"}
                said = python(code, theirs, cwd=f"{self.dir}/repo", env={**env, **more}).communicate(timeout=20)[0].splitlines()
                git, real = shutil.which("git"), [shutil.which("pwsh"), shutil.which("psmux")]
                self.assertEqual([line.lower() for line in said],
                                 [str(line).lower() for line in (real[0], git, git, shutil.which("python"), None, f"{theirs}\\ao-tool.cmd", f"{theirs}\\ao-tool.cmd", ".\\ao-tool.bat", f"None {real[1]} {windows.bash()}")])

    def test_a_command_of_the_caller_s_finds_what_is_where_it_stands(self):
        """Only the program itself looks nowhere but on PATH: a gate may be `cmd /c build`, and the planner's agent types what it likes."""
        self.write("ao-mine.bat", "@echo mine\r\n")
        for run in "system.run_through({})", "print(system.output_of(system.within(20, {}))[1].decode(), end='')", "print(system.output_of(system.gently({}))[1].decode(), end='')":
            for own in {}, {"NoDefaultCurrentDirectoryInExePath": "1"}:  # unless the caller's own says so
                with self.subTest(run, own=own):
                    p = python(f"system.begin()\n{run.format(['cmd', '/d', '/c', 'ao-mine'])}", cwd=self.dir, env={**os.environ, **own})
                    self.assertEqual(p.communicate(timeout=20)[0].endswith("mine\n"), not own)

    def test_a_name_that_git_and_windows_have_is_git_s(self):
        """As in a shell: Windows' timeout only waits, its find looks into files and its sort knows no -r."""
        self.write("a/x", "1\n2\n")
        first = os.path.join(os.environ["SystemRoot"], "System32") + os.pathsep + os.environ["PATH"]
        with mock.patch.dict(os.environ, PATH=first):
            self.assertEqual(self.heavy("timeout", "5", "sh", "-c", "exit 7"), (7, ""))
            self.assertEqual(self.heavy("timeout", "1", "sleep", "20"), (124, ""))
            self.assertEqual(self.heavy("find", "a", "-type", "f", cwd=self.dir), (0, "a/x\n"))
            self.assertEqual(self.heavy("sort", "-r", "a/x", cwd=self.dir), (0, "2\n1\n"))
            self.assertEqual(self.heavy("where", "/Q", "cmd"), (0, ""))  # only Windows has it

    def fake(self, name, code):
        """A program <name>.exe that runs some Python, as the launcher starts it."""
        self.write(f"fakes/{name}.py", code)
        shutil.copy(launcher(), f"{self.dir}/fakes/{name}.exe")
        env = mock.patch.dict(os.environ, FAKE_PYTHON=sys.executable)
        env.start()
        self.addCleanup(env.stop)
        return f"{self.dir}/fakes/{name}.exe".replace("/", "\\")

    def test_bash_is_found_when_git_on_path_only_calls_git(self):
        """As Scoop has it: the git on PATH lies in a folder of its own."""
        git = self.fake("git", f"import subprocess, sys\nsys.exit(subprocess.run([{shutil.which('git')!r}, *sys.argv[1:]]).returncode)")
        with mock.patch.object(shutil, "which", lambda *_, **__: git):
            found = windows.bash.__wrapped__()
        self.assertTrue(os.path.samefile(found, windows.bash()))

    def test_ctrl_c_ends_a_time_limit_without_a_word(self):
        # In a console of its own, which gets the Ctrl-C with all that runs in it.
        code = """import signal, subprocess
from autoteam.system import windows
signal.signal(signal.SIGINT, signal.SIG_IGN)
windows.kernel.SetConsoleCtrlHandler(None, False)
inner = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_DFL); print('up', flush=True); time.sleep(60)"
with open(sys.argv[2], 'wb') as f:
    p = subprocess.Popen([sys.executable, '-S', windows.LIMIT, sys.argv[1], sys.executable, '-c', inner], stdout=f, stderr=f)
    while not os.path.getsize(sys.argv[2]):
        time.sleep(0.05)
    time.sleep(0.5)
    os.kill(0, signal.CTRL_C_EVENT)
    print(system.as_shell(p.wait()))
"""
        for how in "30", "gently":
            with self.subTest(how):
                p = python(code, how, f"{self.dir}/{how}", creationflags=subprocess.CREATE_NO_WINDOW)
                self.addCleanup(p.kill)
                self.assertEqual((p.communicate(timeout=20)[0], self.read(f"{self.dir}/{how}")), ("130\n", "up\n"))

    def test_bash_is_git_s(self):
        shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "where.exe"), f"{self.dir}/bash.exe")  # as WSL's is on PATH
        self.assertEqual(self.heavy("bash", "-c", 'echo "$0"', 'a "b"'), (0, 'a "b"\n'))
        top = os.path.dirname(os.path.dirname(shutil.which("git")))
        for place in "cmd", "bin", r"ucrt64\bin", r"mingw64\libexec\git-core":  # the last is first on PATH in a git hook
            with self.subTest(place), mock.patch.object(shutil, "which", lambda *_, **__: rf"{top}\{place}\git.exe"):
                self.assertEqual(windows.bash.__wrapped__(), rf"{top}\bin\bash.exe")

    def test_a_command_arrives_in_bash_as_it_was_written(self):
        for command, said in (('printf "[%s]" "a b" \'c"d\' "e\\\\f"', '[a b][c"d][e\\f]'), ('"echo"', "\n"), ("x='1 2'\necho $x | sed s/1/9/", "9 2\n"), ("exit 7", "")):
            with self.subTest(command):
                status, out = system.output_of(system.shell(command))
                self.assertEqual((status, out.decode()), (7 if command == "exit 7" else 0, said))

    def test_what_windows_cannot_start_goes_through_bash_with_its_arguments(self):
        with open(f"{self.dir}/said.sh", "w", encoding="utf-8", newline="\n") as f:
            f.write('#!/bin/sh\nprintf "[%s]" "$@"\n')
        status, out = system.output_of(system.program([f"{self.dir}/said.sh", "a b", 'c"d', "e\\", "$HOME", "*"]))
        self.assertEqual((status, out.decode()), (0, '[a b][c"d][e\\][$HOME][*]'))

    def test_nothing_that_a_command_started_stays_behind(self):
        leave = f"trap '' TERM; sleep 60 & cat /proc/$!/winpid >{self.dir}/left; exit 3"
        self.assertEqual(system.run_through(system.shell(leave)), 3)
        left = self.pid_in("left")
        self.until(lambda: self.gone(left), "the sleep to end")

    def test_a_command_is_over_when_all_that_it_started_has_let_go(self):
        """The checkout it stood in is removed right after it."""
        stays = "import subprocess, sys\nfor _ in range(3):\n    p = subprocess.Popen([sys.executable, '-S', '-c', 'print(1, flush=True); import time; time.sleep(600)', sys.argv[1]], " \
                "stdout=-1, cwd=sys.argv[1])\n    p.stdout.readline()"
        for n in range(50):
            os.mkdir(f"{self.dir}/{n}")
            self.assertEqual(system.run_apart([sys.executable, "-S", "-c", stays, f"{self.dir}/{n}"]), 0)
            os.rmdir(f"{self.dir}/{n}")

    def test_a_command_ends_with_the_program_that_runs_it(self):
        gate = f"cat /proc/$$/winpid >{self.dir}/gate; exec sleep 60"
        p = python("with open(sys.argv[1] + '/lock', 'a') as f:\n    system.run_holding(f, system.shell(sys.argv[2]))", self.dir, gate)
        gate = self.pid_in("gate")
        p.kill()
        p.communicate()
        self.until(lambda: self.gone(gate), "the gate to end")

    @store_powershell
    def test_a_powershell_from_the_store_ends_with_its_command_too(self):
        stays = Stays(self.dir)
        other = subprocess.Popen(["pwsh", "-NoProfile", "-Command", "Start-Sleep 300"])  # the test's, as the command is
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)

        def told(line):
            p = python(self.CLEAN + "    system.run_apart(system.shell(sys.argv[1]))", line)
            self.until(stays.up, "the command to be at work")
            system.tell_to_end(p.pid)
            self.assertEqual(p.communicate(timeout=20)[0].split(), ["up", "cleaned"])
            return p.returncode
        for what, status, run in (("a time limit", 124, lambda: system.run_apart(system.within(10, system.shell(f"echo; {stays.line}; true")), stdout=subprocess.DEVNULL)),
                                  ("a time limit, left behind", 124, lambda: system.run_apart(system.within(10, system.shell(stays.left + "; sleep 60")))),
                                  ("told", 143, lambda: told(f"{stays.line}; true")),
                                  ("told, left behind", 143, lambda: told(stays.left + "; sleep 60")),
                                  ("left behind", 0, lambda: system.run_apart(system.shell(stays.left)))):
            with self.subTest(what):
                stays.again()
                self.assertEqual((run(), stays.still()), (status, []))
                self.assertIsNone(other.poll())

    @store_powershell
    def test_what_a_script_starts_while_it_is_ended_ends_too(self):
        """Below a pwsh from the Store: only Git's ps knows whose these are, and only while the script runs."""
        for n in range(6):
            mark = f"20.{os.getpid()}{n}"
            sleeps = lambda: [pid for pid, (_, name) in system.processes().items() if name == "sleep" and system.arguments(pid)[1:] == [mark]]
            self.write("busy.sh", f"#!/bin/bash\nfor i in {{1..300}}; do sleep {mark} & : >{self.dir}/up{n}; sleep 0.02; done\n")  # it ends by itself, should this test lose it
            self.assertEqual(system.run_apart(system.shell(f"pwsh -NoProfile -Command \"& '{system.bash()}' -c '{self.dir}/busy.sh; true'\" >/dev/null & "
                                                           f"i=0; until [ -e {self.dir}/up{n} ] || [ $((i += 1)) -gt 400 ]; do sleep 0.05; done")), 0)
            left = sleeps()
            for pid in left:
                os.kill(pid, 9)
            self.assertEqual(left, [])

    @store_powershell
    def test_what_has_been_found_ends_also_if_the_rest_cannot_be_looked_for(self):
        stays = Stays(self.dir)
        with mock.patch.object(windows, "family", side_effect=OSError("no list")), self.assertRaisesRegex(OSError, "no list"):
            system.run_apart(system.shell(stays.left))
        time.sleep(1)  # they are ended, but not waited for
        self.assertEqual(stays.still(), ["the script"])  # only Git knows its parent

    @store_powershell
    def test_a_program_that_cleans_nothing_up_ends_its_commands_all_the_same(self):
        """All of them, if one runs while another does; and nothing else of the program runs then, however often it is told."""
        stays = Stays(self.dir)
        p = python("system.begin()\ntry:\n    with system.Apart([sys.executable, '-c', 'import time; time.sleep(600)', sys.argv[1]]):\n"
                   "        system.run_apart(system.shell(sys.argv[2] + '; true'))\nfinally:\n    print('never')", self.dir, stays.line)
        self.until(stays.up, "the command to be at work")
        for _ in range(3):
            system.tell_to_end(p.pid)
        self.assertEqual((p.wait(20), stays.still()), (143, []))
        self.assertEqual((p.communicate(timeout=20)[0], self.left()), ("", []))

    def test_what_stays_in_the_job_costs_no_question_to_git(self):
        stays = "import subprocess, sys; subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(600)', sys.argv[1]])"
        with mock.patch.object(windows, "family", side_effect=AssertionError("asked")):
            for options in {}, {"creationflags": subprocess.CREATE_NO_WINDOW}:
                self.assertEqual(system.run_apart(["cmd", "/c", "exit 3"], **options), 3)
                self.assertEqual(system.run_apart([sys.executable, "-S", "-c", stays, self.dir], **options), 0)
        self.assertEqual(self.left(), [])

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
        other = ctypes.windll.kernel32.CreateMutexW(None, False, windows.ending(p.pid, windows.created(p.pid)))  # somebody else has the name for something of his own
        self.addCleanup(ctypes.windll.kernel32.CloseHandle, other)
        p.stdin.write("\n")
        p.stdin.flush()
        self.assertEqual(p.stdout.readline(), "up\n")
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("", 143))

    def test_the_event_of_an_earlier_process_is_not_that_of_the_next_with_its_number(self):
        p = python("print('up', flush=True)\ntime.sleep(60)")
        self.assertEqual(p.stdout.readline(), "up\n")
        event = windows.kernel.CreateEventW(None, True, False, windows.ending(p.pid, windows.created(p.pid) - 1))
        self.addCleanup(windows.kernel.CloseHandle, event)
        system.tell_to_end(p.pid)
        self.assertEqual((p.communicate(timeout=10)[0], p.returncode), ("", 143))

    def test_who_gets_the_number_just_then_is_not_ended(self):
        meant, next_one = (python("time.sleep(60)") for _ in range(2))
        for p in meant, next_one:
            self.addCleanup(p.communicate)
            self.addCleanup(p.kill)
        real, asked = windows.kernel.OpenProcess, []

        def look(rights, inherit, pid):
            asked.append(pid)
            return real(rights, inherit, meant.pid if len(asked) == 1 else next_one.pid)
        with mock.patch.object(windows.kernel, "OpenProcess", look):
            system.tell_to_end(meant.pid)
        self.assertEqual(meant.wait(10), 143)
        with self.assertRaises(subprocess.TimeoutExpired):
            next_one.wait(0.5)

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

    def test_what_a_process_started_ends_with_it(self):
        """omp's builds and servers. A program of ours is told, and cleans up. omp's daemon stays: it serves other sessions too."""
        omp = self.fake("omp", "import time; time.sleep(600)")
        self.write("tree.py", f"""import subprocess, sys, time
sys.path.insert(0, {ROOT!r})
from autoteam import system
what, *more = sys.argv[1:-1]
if what == "ours":
    system.begin()
    with system.cleaning_up(lambda: open(sys.argv[-1] + "/cleaned", "w").close()):
        system.run_apart([sys.executable, "-B", __file__, "command", sys.argv[-1]])
if what == "session":
    subprocess.Popen([{omp!r}, "__omp_worker_daemon"])
    for of in (["shell", "build"], ["ours"]):
        subprocess.Popen([sys.executable, "-B", __file__, *of, sys.argv[-1]])
if more:
    subprocess.Popen([sys.executable, "-B", __file__, *more, sys.argv[-1]])
time.sleep(600)
""")

        def up():
            called = {pid: system.arguments(pid) for pid, (_, name) in system.processes().items() if name in ("python", "omp")}
            return {argv[1 if argv[0] == omp else 3]: pid for pid, argv in called.items() if argv[:1] == [omp] or argv[-1:] == [self.dir]}

        def end_all():
            left = {*up().values()}
            for pid in left | {child for child, (parent, _) in system.processes().items() if parent in left}:
                system.tell_to_end(pid)
        self.addCleanup(end_all)
        for what in "other", "session":
            p = subprocess.Popen([sys.executable, "-B", f"{self.dir}/tree.py", what, self.dir], stderr=subprocess.DEVNULL)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        self.until(lambda: len(up()) == 7, "all of them to be up")
        python(f"system.end_later({p.pid}, 0)").communicate(timeout=10)
        self.assertEqual(p.wait(10), 143)
        self.until(lambda: up().keys() == {"other", "__omp_worker_daemon"}, "the rest to end")
        self.assertTrue(os.path.exists(f"{self.dir}/cleaned"))

    def test_what_a_build_starts_while_it_is_ended_ends_too(self):
        self.of_git_without_a_parent()  # Git's ps is asked, which takes its time
        self.write("build.py", """import subprocess, sys, time
if sys.argv[1] == "session":
    subprocess.Popen([sys.executable, __file__, "build", sys.argv[2]])
for _ in range(400 if sys.argv[1] == "build" else 0):  # it ends by itself, should the test lose it
    subprocess.Popen([sys.executable, "-S", "-c", "import time; time.sleep(60)", sys.argv[2]])
    time.sleep(0.05)
time.sleep(600)
""")
        p = subprocess.Popen([sys.executable, f"{self.dir}/build.py", "session", self.dir], stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.until(lambda: len(self.left()) > 4, "the build to be at work")
        python(f"system.end_later({p.pid}, 0)").communicate(timeout=10)
        self.assertEqual(p.wait(10), 143)
        self.until(lambda: not self.left(), "all that the build started to end")

    def test_who_had_the_number_of_a_build_s_new_process_loses_no_child(self):
        """The list of all processes is older than what a build starts meanwhile: that may have the number of somebody else in it, whose child lives on."""
        self.write("build.py", """import os, subprocess, sys, time
what, there = sys.argv[1:]
if what == "session":
    subprocess.Popen([sys.executable, __file__, "build", there])
if what == "build":
    open(there + "/up", "w").close()
    while not os.path.exists(there + "/go"):
        time.sleep(0.01)
    p = subprocess.Popen([sys.executable, __file__, "new", there])
    with open(there + "/new", "w") as f:
        f.write(str(p.pid))
time.sleep(600)
""")
        stranger, session = (subprocess.Popen([sys.executable, f"{self.dir}/build.py", what, self.dir], stderr=subprocess.DEVNULL) for what in ("stranger", "session"))
        for p in stranger, session:
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        self.until(lambda: os.path.exists(f"{self.dir}/up"), "the build to be at work")

        def family():
            time.sleep(0.1)  # the new one begins later than the list
            self.write("go", "")
            return {stranger.pid: (self.pid_in("new"), "python")}
        with mock.patch.object(windows, "family", family), windows.opened(session.pid, 0x101001) as h:
            windows.end_with_all(h)
        self.until(lambda: self.left() == [stranger.pid], "the session and all below it to end, and nothing else")
        self.assertIsNone(stranger.poll())

    def test_who_waits_to_end_a_process_takes_nothing_from_the_agent_s_directory(self):
        for name in "signal", "types", "enum", "time":
            self.write(f"project/{name}.py", f"open({self.dir + '/ran'!r}, 'w').close()\nraise ImportError('the project has its own')\n")
        p = python("time.sleep(60)")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        python(f"os.chdir(sys.argv[1])\nsystem.end_later({p.pid}, 0)", f"{self.dir}/project").communicate(timeout=10)
        self.assertEqual(p.wait(10), 143)
        self.assertFalse(os.path.exists(f"{self.dir}/ran"))

    def test_asking_git_opens_no_window(self):
        """A console program that is started without a console, as end_later's waiter is, gets a new one, on the user's desktop."""
        said = "import ctypes, subprocess, sys\nopen({!r}, 'w').write(str(ctypes.windll.kernel32.GetConsoleWindow()) + ' ')\n"
        ps = self.fake("ps", said.format(f"{self.dir}/ps"))
        git = self.fake("git", said.format(f"{self.dir}/git") + f"sys.exit(subprocess.run([{shutil.which('git')!r}, *sys.argv[1:]]).returncode)")
        code = f"""import shutil
from autoteam.system import windows as w
real = w.git_s
w.git_s = lambda name: {ps!r} if name == "ps" else real(name)
w.git_parents([int(sys.argv[1])])
shutil.which = lambda *_, **__: {git!r}
w.bash.__wrapped__()
"""
        p = python(code, str(self.of_git_without_a_parent()), creationflags=subprocess.DETACHED_PROCESS)
        self.assertEqual((p.communicate(timeout=20)[0], p.returncode), ("", 0))
        self.assertEqual((self.read(f"{self.dir}/ps"), self.read(f"{self.dir}/git")), ("0 ", "0 "))

    def test_a_time_is_written_as_for_sleep(self):
        for delay, least in ("1.2", 1.1), ("0.02m", 1.1), ("1s", 0.9), ("soon", 0):  # what sleep refuses is no wait, as on Linux
            with self.subTest(delay):
                p = python("time.sleep(60)")
                began = time.monotonic()
                python(f"system.end_later({p.pid}, {delay!r})").communicate(timeout=10)
                p.communicate(timeout=10)
                self.assertEqual(p.returncode, 143)
                self.assertGreater(time.monotonic() - began, least)
        for delay, seconds in ("5m", 300), ("1h", 3600), ("0.5d", 43200):
            p = python("time.sleep(60)")
            self.addCleanup(p.communicate)
            self.addCleanup(p.kill)
            with mock.patch.object(subprocess, "Popen") as start:
                system.end_later(p.pid, delay)
            self.assertIn(f"sleep({seconds}.0)", start.call_args[0][0][-1])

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

    def test_an_omp_is_found_through_scripts_in_git_s_bash(self):
        """An agent's command may be a script that calls a script. Git's bash starts them so that Windows knows no parent of the second."""
        for how, first in ("", "./one.sh"), ("exec ", "./one.sh; true"):
            with self.subTest(how):
                self.write("one.sh", f"#!/bin/sh\n{how}./two.sh\n")
                self.write("two.sh", f"#!/bin/bash\n{how}'{windows.PYTHON}' -B ask.py\n")
                self.write("ask.py", f"import os, sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import batch, life\nomp = life.session_pid()\n"
                                     "print(omp, 'ask.py' in str([argv for _, argv in batch.below(omp or 0)]), file=open('said', 'w'))\n")
                omp = self.fake("omp", f"import subprocess\nsubprocess.run([{windows.bash()!r}, '-c', ' {first}'], check=True)")
                p = subprocess.Popen([omp], cwd=self.dir)
                self.assertEqual(p.wait(30), 0)
                self.assertEqual(self.read(f"{self.dir}/said"), f"{p.pid} True\n")

    def of_git_without_a_parent(self):
        """A program of Git's whose parent has gone: only for such a one is Git's ps asked."""
        name = f"{self.dir}/orphan"
        subprocess.run([sys.executable, "-c", "import subprocess, sys; p = subprocess.Popen([sys.argv[1], '60'], stdout=-3, stderr=-3); open(sys.argv[2], 'w').write(str(p.pid))",
                        windows.git_s("sleep"), name], check=True)
        pid = self.pid_in("orphan")
        self.addCleanup(system.tell_to_end, pid)
        return pid

    def test_without_git_the_processes_are_known_all_the_same(self):
        orphan, asked = self.of_git_without_a_parent(), []
        none = f"{self.dir}/none.exe"
        real = windows.git_s
        with mock.patch.object(windows, "git_s", lambda name: asked.append(name) or (none if name else real(""))):  # no ps.exe
            self.assertIsNone(windows.family()[orphan][0])
        self.assertIn("ps", asked)
        with mock.patch.object(windows, "bash", side_effect=FileNotFoundError("no Git")):
            self.assertIn(os.getppid(), [pid for pid, _ in windows.ancestors(os.getpid())])

    def test_a_ps_of_git_s_that_hangs_holds_nobody_up(self):
        # cat -e in its place: it waits for the end of an input that does not come.
        code = "from autoteam.system import windows as w\nreal, w.ANSWER = w.git_s, 2\nw.git_s = lambda name: real(name and 'cat')\nprint(w.family()[int(sys.argv[1])][0])"
        p = python(code, str(self.of_git_without_a_parent()), stdin=subprocess.PIPE)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        began = time.monotonic()
        self.assertEqual(p.stdout.readline(), "None\n")
        self.assertGreater(time.monotonic() - began, 2)

    def test_omp_s_daemon_is_no_session(self):
        """The first session starts it, and it outlives that by minutes. It serves the others too, and runs commands for them."""
        self.write("ask.py", f"import os, sys\nsys.path.insert(0, {ROOT!r})\nfrom autoteam import life, system\n"
                             "print(life.session_pid(), [name for pid, name in system.ancestors(os.getpid())].count('omp'), file=open('said', 'w'))\n")
        omp = self.fake("omp", """import os, subprocess, sys, time
kind = sys.argv[1]
if kind != "session":
    open(kind, "w").write(str(os.getppid()))
if kind == "session":
    subprocess.Popen([sys.executable, "-c", "import subprocess, sys; subprocess.Popen(sys.argv[1:])", OMP, "__omp_worker_daemon"])
elif kind == "__omp_worker_daemon":
    subprocess.Popen([OMP, "__omp_worker_shell_process"])
else:
    subprocess.run([sys.executable, "-B", "ask.py"])
for _ in range(1200):
    if os.path.exists("end"):
        break
    time.sleep(0.1)
""".replace("OMP", repr(f"{self.dir}/fakes/omp.exe".replace("/", "\\"))))
        session = subprocess.Popen([omp, "session"], cwd=self.dir)
        self.addCleanup(session.wait)
        # Also what the session's own omp.exe ran, which goes on alone: it must see the file before that is deleted.
        self.addCleanup(self.until, lambda: not any(omp[:-4] in " ".join(system.arguments(pid)[:2]) for pid in system.processes()), "omp and its helpers to end")
        self.addCleanup(self.write, "end", "")
        self.until(lambda: self.read(f"{self.dir}/said"), "the daemon's command to answer")
        self.assertEqual(self.read(f"{self.dir}/said"), "None 0\n")
        self.assertEqual(list(system.sessions_in(self.dir)), [session.pid])
        session.kill()
        session.wait()
        self.assertEqual(list(system.sessions_in(self.dir)), [])
        self.assertTrue(self.pid_in("__omp_worker_daemon") in system.processes())

    def test_processes_that_cannot_be_listed_are_an_error_and_not_none(self):
        with mock.patch.object(windows.kernel, "CreateToolhelp32Snapshot", lambda *_: (ctypes.set_last_error(5), ctypes.c_void_p(-1).value)[1]):
            with self.assertRaises(PermissionError):
                system.processes()

    def test_a_drive_s_top_directory(self):
        p = python("print('up', flush=True)\ntime.sleep(60)", cwd="C:\\")
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        p.stdout.readline()
        self.assertEqual(system.working_directory(p.pid), "C:/")

    # ---- terminals ----
    def test_a_view_that_another_window_opens_for_ever_is_not_waited_for_for_ever(self):
        from autoteam.gitrepo import Stop
        with system.try_lock(f"{self.dir}/lock"), mock.patch.object(windows, "BUILDS", 0.3):
            with self.assertRaisesRegex(Stop, "another window has been opening this view for a minute: close that one"), system.building(f"{self.dir}/lock"):
                pass
        with system.building(f"{self.dir}/lock") as by_another:
            self.assertTrue(by_another)

    def test_a_terminal_is_up_until_it_is_ended(self):
        server, code = f"auto-omp-Sys__{os.getpid()}", f"import sys, time; sys.path.insert(0, {ROOT!r}); from autoteam import system; open(sys.argv[1], 'w').write(str(system.in_a_run())); time.sleep(60)"
        psmux = mock.patch.dict(os.environ, PSMUX_DATA_DIR=f"{self.dir}/mux")  # not among the user's own
        psmux.start()
        self.addCleanup(psmux.stop)
        self.assertFalse(system.server_alive(server) or system.terminal_alive(server, "Omp-x"))
        self.addCleanup(system.end_terminal, server)
        self.assertEqual(system.tmux(server, "new-session", "-d", "-s", "omp-x", "--", sys.executable, "-B", "-c", code, f"{self.dir}/inside").returncode, 0)
        self.until(lambda: self.read(f"{self.dir}/inside"), "the session to say something")
        self.assertEqual(self.read(f"{self.dir}/inside"), "True")
        self.assertTrue(system.server_alive(server) and system.terminal_alive(server, "Omp-x"))
        self.assertFalse(system.terminal_alive(server, "other"))
        self.assertFalse(system.server_alive(server + "2") or system.terminal_alive(server + "2", "omp-x"))
        system.end_terminal(server)
        self.assertFalse(system.server_alive(server) or system.terminal_alive(server, "omp-x"))

    def test_without_psmux_only_what_was_never_started_is_not_running(self):
        os.mkdir(f"{self.dir}/mux")
        with mock.patch.object(windows, "psmux", lambda: f"{self.dir}/none.exe"), mock.patch.dict(os.environ, PSMUX_DATA_DIR=f"{self.dir}/mux"):
            self.assertFalse(system.terminal_alive("auto-x", "x"))
            self.write("mux/auto-x__x.port", "1")
            with self.assertRaisesRegex(FileNotFoundError, "psmux"):
                system.terminal_alive("auto-x", "x")

    def test_a_terminal_that_hangs_holds_nobody_up(self):
        # What it has started has its output too, and goes on.
        mux = self.fake("psmux", f"import os, time\nopen({self.dir + '/hangs'!r}, 'w').write(str(os.getpid()))\ntime.sleep(25)")
        with mock.patch.object(windows, "psmux", lambda: mux), mock.patch.object(windows, "ANSWER", 2):
            began = time.monotonic()
            self.assertTrue(system.terminal_alive("auto-x", "x"))
            took = time.monotonic() - began
        os.kill(self.pid_in("hangs"), 9)
        self.assertLess(took, 8)

    def test_what_is_recorded_from_a_virtual_environment_outlives_it(self):
        """The Git hooks and each run's router keep the command, and a project removes its .venv when it likes."""
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", f"{self.dir}/.venv"], check=True)
        call = subprocess.run([f"{self.dir}/.venv/Scripts/python.exe", "-B", "-X", "utf8", "-c", f"import sys; sys.path.insert(0, {ROOT!r}); from autoteam import texts; print(texts.CALL)"],
                              check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout.strip()
        shutil.rmtree(f"{self.dir}/.venv")
        r = subprocess.run(system.shell(call + " help"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertRegex(r.stdout, r"\ARun a team ")

    # ---- names that people have ----
    def test_an_environment_with_more_in_it_keeps_every_name_as_it_is(self):
        code = "e = system.environment(added_here='1', MIXED_here='2')\nprint(sorted((k, v) for k, v in e.items() if 'here' in k.lower()))"
        p = python(code, env={**os.environ, "Some_here": "a", "Mixed_here": "b"})
        self.assertEqual(p.communicate(timeout=20)[0], "[('MIXED_here', '2'), ('Some_here', 'a'), ('added_here', '1')]\n")

    def test_a_python_that_is_not_on_path_is_named_by_its_own(self):
        name = lambda **env: subprocess.run([sys.executable, "-X", "utf8", "-c", f"import sys; sys.path.insert(0, {ROOT!r}); from autoteam import texts; print(texts.NAME)"],
                                            env={**os.environ, **env}, stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout.strip()
        from autoteam.texts import typed
        self.assertEqual(name(), " ".join(map(typed, system.TYPED)))
        self.assertEqual(name(PATH=os.environ["SystemRoot"] + "\\System32"), " ".join(map(typed, (system.PYTHON, system.PROGRAM[-1]))))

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
