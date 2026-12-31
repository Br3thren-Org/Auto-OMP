"""Isolated environment for tests and the benchmark: its own HOME, tmux socket directory, fake omp
and fake systemctl. Nothing here reaches the real user manager, tmux server, omp config or network."""
import builtins
import contextlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
ROSTER = """lead | integrator | * | Owns main
coder1 | builder | * | Coder
coder2 | builder | * | Coder
keeper | gatekeeper | * | Fast lane
@fast-gate true
"""
LEAD = "lead | integrator | * | Owns main\n"
WINDOWS = os.name == "nt"
if WINDOWS:
    sys.path.insert(0, ROOT)
    from autoteam.system import bash  # noqa: E402
    from tests.windows.harness import delete, end, launcher, only_fakes  # noqa: E402
    _open = builtins.open

    def unix_open(file, mode="r", *args, newline=None, **options):
        """The tests write files as they are to be read: no line end is changed, and they are UTF-8, as on Linux."""
        if "b" not in mode and len(args) < 2:
            options.setdefault("encoding", "utf-8")
        return _open(file, mode, *args, newline="\n" if newline is None and "b" not in mode and mode != "r" else newline, **options)
    builtins.open = unix_open

    class GuardedPopen(subprocess.Popen):
        """Starts nothing for a test that has lost its fakes. Text through a pipe is UTF-8, as on Linux."""
        def __init__(self, argv, *args, env=None, **options):
            if options.get("text"):
                options["encoding"] = options.get("encoding") or "utf-8"
            if env and "FAKE_DIR" in env:
                only_fakes(env["PATH"], env["FAKE_DIR"])
            super().__init__(argv, *args, env=env, **options)
    subprocess.Popen = GuardedPopen
    os.environ["PATH"] += os.pathsep + os.path.dirname(bash())  # many tests write their commands in it
else:
    import fcntl


class Env:
    def __init__(self, scripts=ROOT, **extra):
        self.tmp = tempfile.mkdtemp(prefix="ao")
        self.home, self.scripts = os.path.join(self.tmp, "h"), os.path.abspath(scripts)
        self.repo, self.calls_file = os.path.join(self.home, "app"), os.path.join(self.tmp, "calls")
        self.runs = os.path.join(self.home, ".omp/auto-omp")
        os.makedirs(self.repo)
        os.makedirs(os.path.join(self.tmp, "t"))
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("AUTO_", "PI_", "TMUX", "XDG_", "GIT_", "OMP_"))}
        self.env = {**keep, "HOME": self.home, "TMUX_TMPDIR": os.path.join(self.tmp, "t"), "TERM": "xterm-256color",
                    "PATH": f"{TESTS}/fakes:{os.environ['PATH']}", "FAKE_OMP_CALLS": self.calls_file,
                    # A test that loses the fakes from its PATH gets the real systemctl: here that finds no user manager.
                    "XDG_RUNTIME_DIR": os.path.join(self.tmp, "none"), "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent",
                    "AUTO_AGENT_BUDGET": "50", "AUTO_TEAM_AUTOPLAN": "0", "LC_ALL": "C.UTF-8",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@example.invalid", **extra}

        if WINDOWS:
            self._on_windows()

    @property
    def T(self):
        """The program, for a shell and for Popen."""
        return f"{self.tmp}/fakes/T.exe" if WINDOWS else f"{self.scripts}/auto-team.sh"

    @property
    def SELF(self):
        """What it calls itself."""
        return f"python {self.scripts}/autoteam".replace("\\", "/") if WINDOWS else self.T

    @property
    def RUNNER(self):
        """What starts and stops one agent."""
        if not WINDOWS:
            return [f"{self.scripts}/auto-omp.sh"]
        from autoteam.system import RUNNER
        return [*RUNNER[:-1], f"{self.scripts}/auto-omp.ps1"]

    def _on_windows(self):
        """The fakes are .exe files, which start the .py beside them; psmux keeps its servers' files where it is told to."""
        fakes = os.path.join(self.tmp, "fakes")
        os.makedirs(fakes)
        for name, program in (("omp", f"{TESTS}/windows/fake_omp.py"), ("schtasks", f"{TESTS}/windows/fake_schtasks.py")):
            shutil.copy(launcher(), os.path.join(fakes, name + ".exe"))
            shutil.copy(program, os.path.join(fakes, name + ".py"))
        shutil.copy(os.path.join(ROOT, "omp_session.py"), fakes)
        shutil.copy(launcher(), os.path.join(fakes, "T.exe"))
        with open(os.path.join(fakes, "T.to"), "w", encoding="utf-8") as f:
            f.write(self.scripts.replace("\\", "/") + "/autoteam")
        shutil.copy(launcher(), os.path.join(fakes, "docker.exe"))  # the tests' machine need not have it
        with open(os.path.join(fakes, "docker.py"), "w", encoding="utf-8") as f:
            f.write("print('fake docker')\n")
        self.tmp, self.home, self.repo, self.runs = (p.replace("\\", "/") for p in (self.tmp, self.home, self.repo, self.runs))
        self.env = {k: v for k, v in self.env.items() if not k.upper().startswith(("PSMUX", "FAKE_DIR", "PYTHONUTF8"))}  # whoever types a command has no PYTHONUTF8
        self.env.update(USERPROFILE=self.home.replace("/", "\\"), PATH=fakes + os.pathsep + os.environ["PATH"], FAKE_PYTHON=sys.executable, FAKE_DIR=self.tmp,
                        PSMUX_DATA_DIR=os.path.join(self.tmp, "t"), PSMUX_NO_WARM="1")
        self.env.setdefault("FAKE_OMP_MODELS", "fake/default fake/fast fake/balanced fake/strong fake/auth fake/flaky")  # as the other fake omp has it

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if WINDOWS:
            return end(self.tmp, "fakes")
        socks = os.path.join(self.tmp, "t", f"tmux-{os.getuid()}")
        for s in os.listdir(socks) if os.path.isdir(socks) else []:
            subprocess.run(["tmux", "-S", os.path.join(socks, s), "kill-server"], capture_output=True)
        time.sleep(0.3)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, *argv, cwd=None, check=True, timeout=300, **env):
        env = {**self.env, **env}
        if WINDOWS:  # as its shell finds a program
            argv = (shutil.which(argv[0], path=env["PATH"]) or argv[0], *argv[1:])
        r = subprocess.run(argv, cwd=cwd or self.repo, env=env, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
                           stdin=subprocess.DEVNULL, timeout=timeout)
        if check and r.returncode:
            raise AssertionError(f"{argv} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def team(self, *argv, **kw):
        return self.sh(self.T, *argv, **kw)

    def omp(self, *argv, **kw):
        return self.sh(*self.RUNNER, *argv, **kw)

    def tmux(self, server, *argv, **kw):
        if WINDOWS:
            from autoteam.system import label
            return self.sh("psmux", "-L", label(server), *argv, **kw)
        return self.sh("tmux", "-L", server, *argv, **kw)

    def git_repo(self, items=()):
        self.sh("git", "init", "-q", "-b", "main")
        d = os.path.join(self.repo, "docs/goals/cycle-1")
        os.makedirs(d)
        with open(os.path.join(d, "BACKLOG.md"), "w", encoding="utf-8") as f:
            f.write("".join(f"- [ ] {i}\n" for i in items))
        self.sh("git", "add", "-A")
        self.sh("git", "commit", "-qm", "init")
        self.sh("git", "switch", "-q", "-c", "team/batch")

    def write(self, name, text):
        p = f"{self.tmp}/{name}"
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def read(self, *parts):
        try:
            with open(os.path.join(*parts), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def calls(self):
        return [l.split(" ", 3) for l in self.read(self.calls_file).splitlines()]

    def until(self, cond, timeout, what="condition", every=0.2):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if cond():
                return time.time() - t0
            time.sleep(every)
        raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def full(path):
    """A place as git and the program name it: Windows can write a directory with a short name as well (RUNNER~1), as TEMP often is."""
    return os.path.realpath(path).replace("\\", "/") if WINDOWS else path


def until_there(path):
    """Shell that waits for a file, two minutes at most: a script that a test has lost must not start its sleeps for ever."""
    return f"n=0; until [ -e {path} ] || [ $((n += 1)) -gt 1200 ]; do sleep 0.1; done"


def item(n, area, tags="", rest="works"):
    return f"c1-00{n} ({area}, S, P0){tags}: Item {n} — {rest}"


@contextlib.contextmanager
def held(path):
    """Hold the lock that the program takes on a file or a directory. BlockingIOError if somebody else has it."""
    if WINDOWS:
        from autoteam.system import take
        with open(f"{path}/.lock" if os.path.isdir(path) else path, "a") as f:
            if not take(f):
                raise BlockingIOError(path)
            yield
        return
    fd = os.open(path, os.O_RDONLY if os.path.isdir(path) else os.O_WRONLY | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def free(path):
    """Whether nobody holds that lock."""
    try:
        with held(path):
            return True
    except BlockingIOError:
        return False


def users_of(path):
    """The numbers of the processes that have a file open, on Windows: its Restart Manager knows."""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("pid", w.DWORD), ("began", w.FILETIME), ("name", w.WCHAR * 256), ("service", w.WCHAR * 64), ("rest", w.DWORD * 4)]
    rm, session, needed, n, why, infos = ctypes.WinDLL("rstrtmgr"), w.DWORD(), w.UINT(), w.UINT(64), w.DWORD(), (Info * 64)()
    assert not rm.RmStartSession(ctypes.byref(session), 0, ctypes.create_unicode_buffer(33))
    try:
        assert not rm.RmRegisterResources(session, 1, (w.LPCWSTR * 1)(path.replace("/", "\\")), 0, None, 0, None)
        assert not rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(n), infos, ctypes.byref(why))
        return {i.pid for i in infos[:n.value]}
    finally:
        rm.RmEndSession(session)


def tell(p):
    """Tell a program of ours to end, as a stop does."""
    if WINDOWS:
        from autoteam.system import family, tell_to_end
        for pid in [n for n, (parent, _) in family().items() if parent == p.pid] or [p.pid]:  # T.exe only starts it
            tell_to_end(pid)
    else:
        p.terminate()


def real(name):
    """Where a program really is, for a script of bash's."""
    return shlex.quote(shutil.which(name).replace("\\", "/"))


def fake_program(path, script):
    """A program of that path that runs a script of bash's, so that the team's program finds it on a PATH."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)
    os.chmod(path, 0o755)
    if WINDOWS:
        shutil.copy(launcher(), path + ".exe")
        with open(path + ".py", "w", encoding="utf-8") as f:
            f.write(f"import subprocess, sys\nsys.exit(subprocess.run([{bash()!r}, {path!r}, *sys.argv[1:]]).returncode)\n")


def linux(why):
    """For a test of what only Linux has."""
    return unittest.skipIf(WINDOWS, f"Linux only: {why}")


def later(why):
    """For a test, or a subtest that calls it, of what does not work on Windows yet: the part of the plan that brings it takes this away."""
    if WINDOWS:
        raise unittest.SkipTest(f"not on Windows yet: {why}")


class TeamCase:
    """For a TestCase that acts as a team's agents from their worktrees."""

    def team(self, roster, items, running=False):
        e = Env(FAKE_OMP_IDLE="1")
        self.addCleanup(e.__exit__)
        e.git_repo(items)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + roster))
        if not running:  # most rules need the roster and the worktrees, not running agents
            e.team("stop", e.repo)
        return e

    def run_as(self, e, who, *argv, **env):
        cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
        return e.sh(e.T, *argv, cwd=cwd, check=False, **env)

    def owner(self, e, iid):
        return e.read(e.repo, ".git/auto-team/claims", iid, "owner").strip()

    def granted(self, e, who, iid):
        r = self.run_as(e, who, "claim", iid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"claimed {iid}", r.stdout)
        self.assertEqual(self.owner(e, iid), "tester" if who == "lead" else who)
