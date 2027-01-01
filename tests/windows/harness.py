"""Isolated environment for the Windows tests: its own home, psmux data, fake omp and fake Task Scheduler. Nothing here
reaches a real run, the real Task Scheduler, omp's own files or the network."""
import atexit
import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from autoteam.system import windows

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


class Process(int):
    """A process's number that knows when it began: Windows soon gives the number of one that has ended to another, which may be this test's too."""
    def __new__(cls, pid, born):
        self = super().__new__(cls, pid)
        self.born = born
        return self

    def __eq__(self, other):
        return int(self) == other and self.born == getattr(other, "born", self.born)

    def __ne__(self, other):
        return not self == other

    __hash__ = int.__hash__

    def runs(self):
        return windows.process(self) is not None and windows.created(self) == self.born


def variables(h):
    """An opened process's environment, as "NAME=value" lines. Windows has no call for it: it is in the process's own memory."""
    def at(address, size):
        data = ctypes.create_string_buffer(size)
        return data.raw if windows.kernel.ReadProcessMemory(h, address, data, size, None) else b""
    basic = (ctypes.c_void_p * 6)()
    if windows.ntdll.NtQueryInformationProcess(windows.w.HANDLE(h), 0, basic, ctypes.sizeof(basic), None) or not basic[1]:
        return []
    parameters = int.from_bytes(at(basic[1] + 0x20, 8), "little")
    text, size = (int.from_bytes(at(parameters + offset, 8), "little") for offset in (0x80, 0x3F0))
    return at(text, size).decode("utf-16-le", "replace").split("\0")


def started_in(top):
    """Handles of all processes that an environment has started, whoever their parent is or was: they have its FAKE_DIR. Not a job
    object: Windows puts a PowerShell from the Store in one of its own, and it is not in that of the process that started it."""
    ours = lambda v: v.startswith("FAKE_DIR=") and os.path.normcase(v[9:]) == os.path.normcase(top)
    found, bare = [], {}
    for pid in windows.processes():
        h = pid != os.getpid() and windows.kernel.OpenProcess(0x100411, False, pid)  # SYNCHRONIZE, QUERY_INFORMATION, VM_READ and PROCESS_TERMINATE
        has = variables(h) if h else []
        if any(map(ours, has)):
            found.append(h)
        elif len(has) > 1 and not any(v.startswith("USERPROFILE=") for v in has):
            bare[pid] = h
        elif h:
            windows.kernel.CloseHandle(h)
    if bare:  # programs that Git's bash has started: Windows sees next to nothing of their variables, but Git's /proc has them all
        with tempfile.TemporaryFile() as f:  # not a pipe: that is waited for until all have let go of it, whatever the limit
            with windows.Apart(windows.shell("grep -aHz -e ^FAKE_DIR= -e ^[0-9] /proc/[0-9]*/environ /proc/[0-9]*/winpid 2>/dev/null"), stdin=subprocess.DEVNULL, stdout=f) as grep:
                if grep.wait(20) is None:
                    raise AssertionError(f"Git's /proc does not answer, so what is left of {top} is not known, and its fakes stay")
            f.seek(0)
            said = f.read()
        known = {}
        for number, file, value in re.findall(r"/proc/(\d+)/(\w+):([^\0]*)", said.decode("utf-8", "replace")):
            known.setdefault(number, {})[file] = value.strip()
        for own in known.values():
            if ours(own.get("environ", "")) and int(own.get("winpid", 0)) in bare:
                found.append(bare.pop(int(own["winpid"])))
    for h in bare.values():
        windows.kernel.CloseHandle(h)
    return found


def end(top, fakes):
    """End all that an environment has started, and only then remove its directory, the fakes last: what outlived them would find the
    real Task Scheduler, and that would start a real agent."""
    until, none = time.monotonic() + 30, 0
    while none < 2:  # one that is just changing its environment can't be read
        found = started_in(top)
        for h in found:
            windows.kernel.TerminateProcess(h, 1)
        for h in found:  # what one has started meanwhile is found the next time
            windows.kernel.WaitForSingleObject(h, max(0, int((until - time.monotonic()) * 1000)))
            windows.kernel.CloseHandle(h)
        none = 0 if found else none + 1
        if found and time.monotonic() > until:
            raise AssertionError(f"processes of {top} do not end, so its fakes stay")
    delete(top, fakes)


def delete(top, last=None):
    """Remove a test's directory, and what is called last in it after all the rest. Windows deletes nothing that a process still uses,
    so this also shows that none is left."""
    until = time.monotonic() + 20
    while os.path.exists(top):
        for path in [os.path.join(top, name) for name in os.listdir(top) if name != last] or [top]:
            with contextlib.suppress(OSError):  # a directory
                os.unlink(path)
                continue
            for d, _, files in os.walk(path):  # git writes its objects read-only
                for f in files:
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(d, f), 0o600)
            shutil.rmtree(path, ignore_errors=True)
        if time.monotonic() > until:
            raise AssertionError(f"processes that use {top} are left")


store_powershell = unittest.skipUnless("\\WindowsApps\\" in (shutil.which("pwsh") or ""), "only a pwsh from the Store is put in a job of its own")


class Stays:
    """A pwsh at work in a command, with a program that it has started, and a script of bash's whose parent only Git knows."""
    def __init__(self, there):
        self.two, self.deep = f"{there}/two", f"{there}/deep"
        for name, text in (("deep.sh", f"#!/bin/bash\ncat /proc/$$/winpid >{self.deep}.new; mv {self.deep}.new {self.deep}; sleep 60; true\n"),
                           ("stays.ps1", f"$p = Start-Process -NoNewWindow -PassThru ping -ArgumentList '-n', '60', '127.0.0.1'\nSet-Content {self.two} \"$PID $($p.Id)\"\n"
                                         f"& '{windows.bash()}' -c '{there}/deep.sh; true'\n")):
            with open(f"{there}/{name}", "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        self.line = f"pwsh -NoProfile -ExecutionPolicy Bypass -File {there}/stays.ps1 >/dev/null"
        self.left = f"{self.line} & n=0; until [ -e {self.deep} ] || [ $((n += 1)) -gt 600 ]; do sleep 0.1; done"  # it goes on behind the command

    def up(self):
        return os.path.exists(self.deep)

    def again(self):
        for f in self.two, self.deep:
            if os.path.exists(f):
                os.remove(f)

    def still(self):
        """Which of the three still run. They are ended then."""
        pids = []
        for path in self.two, self.deep:
            with open(path, encoding="utf-8") as f:
                pids += [int(n) for n in f.read().split()]
        found = []
        for name, pid in zip(("pwsh", "ping", "the script"), pids, strict=True):
            with windows.opened(pid, 0x100001) as h:  # SYNCHRONIZE and PROCESS_TERMINATE
                if h and windows.kernel.WaitForSingleObject(h, 0):
                    windows.kernel.TerminateProcess(h, 1)
                    found.append(name)
        return found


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
        keep = {k: v for k, v in os.environ.items() if not k.upper().startswith(("AUTO_", "PI_", "TMUX", "PSMUX", "OMP_", "FAKE_", "PYTHONUTF8"))}
        self.env = {**keep, "USERPROFILE": self.home, "PSMUX_DATA_DIR": os.path.join(self.tmp, "mux"), "PSMUX_NO_WARM": "1",
                    "FAKE_PYTHON": sys.executable, "FAKE_DIR": self.tmp, "AUTO_AGENT_BUDGET": "50",
                    "PATH": self.bin + os.pathsep + os.environ["PATH"], **extra}
        self.pwsh, self.script = shutil.which("pwsh"), os.path.join(ROOT, "auto-omp.ps1")
        self.behind = []  # what background() has started

    def __enter__(self):
        return self

    def __exit__(self, *_):
        end(self.tmp, "bin")
        for p in self.behind:
            p.stdout.closed or p.communicate(timeout=60)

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
        return [[Process(*p) for p in both] for both in self._lines(self.tmp, "pids")]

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
        if isinstance(pid, Process):
            return pid.runs()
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
