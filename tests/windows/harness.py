"""Isolated environment for the Windows tests: its own home, psmux data, fake omp and fake Task Scheduler. Nothing here
reaches a real run, the real Task Scheduler, omp's own files or the network."""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
_launcher = None


def launcher():
    """The program that stands in for omp.exe and schtasks.exe, built once."""
    global _launcher
    if not _launcher:
        folder = tempfile.mkdtemp(prefix="ao")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        exe = os.path.join(folder, "launcher.exe")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                        f"Add-Type -Path '{HERE}\\launcher.cs' -OutputAssembly '{exe}' -OutputType ConsoleApplication"],
                       check=True, stdin=subprocess.DEVNULL)
        _launcher = exe
    return _launcher


def only_fakes(path, tmp):
    """Refuse a PATH on which a program would find the real omp or Task Scheduler: a test that put a folder on its PATH with a : has
    started both, for a model that costs money. No omp at all is no danger; Windows finds schtasks without a PATH."""
    for name in "omp", "schtasks":
        found = shutil.which(name, path=path)
        if not os.path.normcase(found or "").startswith(os.path.normcase(tmp) + os.sep) and (found or name == "schtasks"):
            raise AssertionError(f"this test's PATH has {found} for {name}, not the fake one")


class WinEnv:
    def __init__(self, **extra):
        exe = launcher()
        self.tmp = tempfile.mkdtemp(prefix="ao")
        self.home, self.bin = os.path.join(self.tmp, "h"), os.path.join(self.tmp, "bin")
        self.project, self.runs = os.path.join(self.home, "my app"), os.path.join(self.home, ".omp", "auto-omp")
        for folder in (self.project, self.bin, os.path.join(self.tmp, "mux")):
            os.makedirs(folder)
        for name in ("omp", "schtasks"):
            shutil.copy(exe, os.path.join(self.bin, name + ".exe"))
            shutil.copy(os.path.join(HERE, f"fake_{name}.py"), os.path.join(self.bin, name + ".py"))
        shutil.copy(os.path.join(ROOT, "omp_session.py"), self.bin)
        keep = {k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTO_", "PI_", "TMUX", "PSMUX", "OMP_", "FAKE_"))}
        self.env = {**keep, "USERPROFILE": self.home, "PSMUX_DATA_DIR": os.path.join(self.tmp, "mux"), "PSMUX_NO_WARM": "1",
                    "FAKE_PYTHON": sys.executable, "FAKE_DIR": self.tmp, "AUTO_AGENT_BUDGET": "50",
                    "PATH": self.bin + os.pathsep + os.environ["PATH"], **extra}
        self.pwsh, self.script = shutil.which("pwsh"), os.path.join(ROOT, "auto-omp.ps1")
        self.behind = []  # what background() has started

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for p in self.behind:  # first of all: one that outlives the fakes finds the real Task Scheduler
            if p.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            p.stdout.closed or p.communicate(timeout=60)
        self.sh("psmux", "kill-server", "-a", check=False)
        # Windows deletes nothing that a process still uses, so this also shows that none is left.
        self.until(self._deleted, 20, f"the processes that use {self.tmp} to end")

    def _deleted(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        return not os.path.exists(self.tmp)

    def sh(self, *argv, check=True, **env):
        env = {**self.env, **env}
        only_fakes(env["PATH"], self.tmp)
        r = subprocess.run([shutil.which(argv[0], path=env["PATH"]) or argv[0], *argv[1:]], cwd=self.home, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120)
        if check and r.returncode:
            raise AssertionError(f"{argv} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def omp(self, *argv, check=True, **env):
        return self.sh(self.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", self.script,
                       *argv, check=check, **env)

    def background(self, *argv, **env):
        """A command that is not waited for. It ends with this environment at the latest."""
        env = {**self.env, **env}
        only_fakes(env["PATH"], self.tmp)
        p = subprocess.Popen(argv, cwd=self.home, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.behind.append(p)
        return p

    def mux(self, name, *argv):
        return self.sh("psmux", "-L", "auto-" + re.sub("_(?=_)", "+", name.lower()), *argv, check=False)

    def live(self, name):
        return self.mux(name, "has-session", "-t", name.lower()).returncode == 0

    def folder(self, *parts):
        """A new project folder in the home."""
        path = os.path.join(self.home, *parts)
        os.makedirs(path)
        return path

    def clone(self, name):
        """Another copy of Auto-OMP, which omp() uses from here on. Returns its folder."""
        path = os.path.join(self.tmp, name)
        shutil.copytree(ROOT, path, ignore=lambda folder, names: [n for n in names if n in (".git", "tests", "docs", ".superpowers")])
        self.script = os.path.join(path, "auto-omp.ps1")
        return path

    def path(self):
        """PATH with the fakes and what they and the script need, but without psmux and the real omp."""
        return os.pathsep.join((self.bin, os.path.dirname(sys.executable), os.path.dirname(shutil.which("git")),
                                os.path.join(os.environ["SystemRoot"], "System32"), os.path.dirname(self.pwsh)))

    def copy_omp(self, folder):
        """A second fake omp.exe, in a folder of its own."""
        shutil.copytree(self.bin, os.path.join(self.tmp, folder))
        return os.path.join(self.tmp, folder, "omp.exe")

    def fake(self, folder, name, text):
        """A <name>.exe in <folder> that runs <text>, which is Python."""
        os.makedirs(folder, exist_ok=True)
        shutil.copy(os.path.join(self.bin, "omp.exe"), os.path.join(folder, name + ".exe"))
        with open(os.path.join(folder, name + ".py"), "w", encoding="utf-8") as f:
            f.write(f"import os, subprocess, sys\n{text}\n")

    def fake_python(self, folder, text):
        """A python.exe in <folder> that answers --version and otherwise runs <text>."""
        self.fake(folder, "python", f"if '--version' in sys.argv: sys.exit(print('Python 3.12.0'))\n{text}")

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        return path

    def read(self, *parts):
        try:
            with open(os.path.join(*parts), encoding="utf-8", newline="") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def _lines(self, *parts):
        return [json.loads(line) for line in self.read(*parts).splitlines()]

    def calls(self):
        """What fake omp was started with: a list of argument lists."""
        return self._lines(self.tmp, "calls")

    def typed(self):
        """The lines typed to fake omp."""
        return self._lines(self.tmp, "typed")

    def pids(self):
        """Every fake omp's process ids: the .py's own, then its omp.exe's."""
        return self._lines(self.tmp, "pids")

    def panes(self):
        """What psmux set in the environment of every fake omp's pane."""
        return self._lines(self.tmp, "pane")

    def cards(self):
        """The reminder card of every fake omp that got one, and how often it repeats."""
        return self._lines(self.tmp, "cards")

    def ran(self):
        """What the commands in FAKE_OMP_RUN gave."""
        return self._lines(self.tmp, "ran")

    def schtasks(self):
        return self._lines(self.tmp, "schtasks")

    def task(self, name):
        """The task's XML, empty if there is none."""
        return self.read(self.tmp, "tasks", f"Auto-OMP_{name}.xml")

    def events(self, name, event=None):
        return [e for e in self._lines(self.runs, f"{name}.events.jsonl") if event in (None, e["event"])]

    def kill_omp(self):
        self.sh("taskkill", "/F", "/PID", str(self.pids()[-1][0]))

    def alive(self, pid):
        return f'"{pid}"' in self.sh("tasklist", "/NH", "/FO", "CSV", "/FI", f"PID eq {pid}").stdout

    def processes(self, command):
        """The process ids of this environment's `auto-omp.ps1 <command>`."""
        look = (f"Get-CimInstance Win32_Process | Where-Object {{ $_.Name -eq 'pwsh.exe' -and $_.ProcessId -ne $PID -and "
                f"$_.CommandLine -like '*{command} *{self.runs}*' }} | ForEach-Object ProcessId")
        return [int(pid) for pid in self.sh(self.pwsh, "-NoProfile", "-Command", look).stdout.split()]

    def until(self, cond, timeout, what="condition", every=0.2):
        start = time.time()
        while not (value := cond()):
            if time.time() - start > timeout:
                raise AssertionError(f"timed out after {timeout}s waiting for {what}")
            time.sleep(every)
        return value
