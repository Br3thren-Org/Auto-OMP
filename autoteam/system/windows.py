"""Windows: locks, terminal sessions and processes. What Linux does with signals, sessions and scopes is done here with events
and job objects: everything a command starts belongs to its job, and ends when the job does. Only a PowerShell from the Store does not:
Windows puts it in a job of its own, and it is found by its parent (Apart)."""
import _thread
import contextlib
import ctypes
import errno
import functools
import glob
import hashlib
import html
import msvcrt
import os
import posixpath
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from ctypes import wintypes as w

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE)).replace("\\", "/")
# Not a virtual environment's: Git hooks and runs keep this path, and a project removes its .venv when it likes. Outside of one it is sys.executable.
# Nor the pythonw that keep.py runs in: that has no console, and each program it starts would open a window.
PYTHON = re.sub(r"pythonw(?=[^/]*$)", "python", sys._base_executable.replace("\\", "/"))
PROGRAM = [PYTHON, "-X", "utf8", posixpath.join(ROOT, "autoteam")]  # how this program is started
TYPED = ["python", PROGRAM[-1]]  # what agents and the operator are told to run


def on_path(name, path=None):
    """Where a program of that name is on PATH, None if it isn't. Not in the directory where this program stands, which may be a repository with a
    git.exe or python.bat of its own: shutil.which looks there first, before Python 3.12 also if NOWHERE_ELSE is set."""
    found = shutil.which(name, path=path)
    if not found or os.path.isabs(found) or os.path.dirname(name):
        return found
    endings = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").upper().split(";") if e]
    endings = [""] if name.upper().endswith(tuple(endings)) else endings
    places = (os.environ.get("PATH", "") if path is None else path).split(os.pathsep)
    return next((f for d in places if os.path.isabs(d) for ending in endings if os.path.isfile(f := os.path.join(d, name + ending))), None)


# What starts and stops one agent.
RUNNER = [on_path("pwsh") or "pwsh", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", posixpath.join(ROOT, "auto-omp.ps1")]
PYTHON3 = "python"  # as the agents' commands name it
UTF8 = {"PYTHONIOENCODING": "utf-8"}  # what a Python script needs in its environment to read and print UTF-8: else it takes the account's code page
PAGE_CHECK = False  # whether team-render.py works here
KILL = "Stop-Process -Force -Id"  # what ends a process that heeds nothing: PowerShell's, as Git's kill knows only its own numbers
INSTALL_PYTHON = "install it, then open a new window: winget install Python.Python.3.12"
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
for name, result, *takes in (
        ("CreateEventW", w.HANDLE, w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR), ("OpenEventW", w.HANDLE, w.DWORD, w.BOOL, w.LPCWSTR), ("SetEvent", w.BOOL, w.HANDLE),
        ("WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD), ("WaitForMultipleObjects", w.DWORD, w.DWORD, ctypes.POINTER(w.HANDLE), w.BOOL, w.DWORD), ("CloseHandle", w.BOOL, w.HANDLE), ("OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD),
        ("TerminateProcess", w.BOOL, w.HANDLE, w.UINT), ("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD),
        ("ReadProcessMemory", w.BOOL, w.HANDLE, w.LPCVOID, w.LPVOID, ctypes.c_size_t, w.LPVOID),
        ("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR), ("SetInformationJobObject", w.BOOL, w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD),
        ("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE), ("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT), ("LocalFree", w.HLOCAL, w.HLOCAL),
        ("QueryInformationJobObject", w.BOOL, w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID),
        ("IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, ctypes.POINTER(w.BOOL)),
        ("GetEnvironmentStringsW", w.LPVOID), ("FreeEnvironmentStringsW", w.BOOL, w.LPVOID),
        ("CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE),
        ("GetProcessId", w.DWORD, w.HANDLE), ("GetProcessTimes", w.BOOL, w.HANDLE, *[ctypes.POINTER(w.FILETIME)] * 4)):
    getattr(kernel, name).restype, getattr(kernel, name).argtypes = result, takes


def must(done, call, error=None):
    """What a call of Windows' answered, or its error, with the call's name, if it did not do it."""
    if not done:
        error = error or ctypes.get_last_error()
        raise OSError(0, ctypes.FormatError(error).strip(), call, error)
    return done


def patiently(do, *args):
    """What another program that has the file open keeps Windows from doing, tried again for up to a second: replacing or
    removing a file, and reading one that is just being removed. One that is forbidden for good has the same error, and costs that second."""
    until = time.monotonic() + 1
    while True:
        try:
            return do(*args)
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.01)


def mode_for_a_copy(f):
    """Not the file's own: a read-only one can be neither replaced nor removed here, and the next start does both with its copy."""
    return 0o666


def emptied(directory):
    """Whether a directory that is still there has been removed: while a process stands in it, only what is in it goes, and it stays."""
    return os.path.isdir(directory) and not os.listdir(directory)


# ---- locks ----
FAR = 1 << 40  # where in a file its lock is: a byte that is locked can't be read, and nobody reads that far


def take(f):
    """Take the lock on an open file: False if somebody else has it."""
    try:
        f.seek(FAR)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except PermissionError:  # any other error is not somebody's lock, and would be waited for for ever
        return False
    except OSError as e:
        raise OSError(e.errno, e.strerror, f.name) from None  # Python leaves out which file it was
    finally:
        f.seek(0, os.SEEK_END)


@contextlib.contextmanager
def lock(path, waiting=""):
    """Hold the lock on a file: it ends with the process, however that ends. waiting is said if somebody else has it."""
    with open(path, "a") as f:
        if not take(f):
            if waiting:
                print(waiting, flush=True)
            while not take(f):
                time.sleep(0.05)
        yield f


def try_lock(path):
    """The open file that holds the lock for as long as it is open, or None if somebody else has the lock."""
    f, ours = open(path, "a"), False
    try:
        ours = take(f)
    finally:
        if not ours:
            f.close()
    return f if ours else None


@contextlib.contextmanager
def lock_directory(path):
    """Hold the lock on a directory, here with a file in it: yields whether it is ours, False if somebody else has it."""
    f = try_lock(os.path.join(path, ".lock"))
    try:
        yield bool(f)
    finally:
        if f:
            f.close()


def lock_held(path):
    """Whether somebody holds the lock on a file or directory. A byte that is locked can't be read, and reading takes no lock itself, so
    looking can't get in the way."""
    try:
        with open(os.path.join(path, ".lock") if os.path.isdir(path) else path, "rb", buffering=0) as f:
            f.seek(FAR)
            f.read(1)
    except PermissionError:
        return True
    except OSError:
        return False
    return False


# ---- terminal sessions ----
ANSWER = 3  # seconds a psmux server has to answer


@functools.cache
def psmux():
    """Over ssh the folder that winget puts it in is not on PATH."""
    return on_path("psmux") or os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\psmux.exe")


def label(server):
    """As auto-omp.ps1 names a run's server: psmux ends every server that begins with <label>__, so there is no __ in one."""
    return re.sub("_(?=_)", "+", server.lower())


def tmux(server, *args, **options):
    """Have a psmux server do something, or say something: subprocess.run's answer, as text."""
    return subprocess.run([psmux(), "-L", label(server), *args], encoding="utf-8", errors="surrogateescape",
                          env=environment(PSMUX_NO_WARM="1"), **{"stdout": subprocess.PIPE, **options})


def server_alive(server):
    """Whether a psmux server of that name has been started and has not ended: no process. One that was killed has left its file, which only the
    next question to it takes away (terminal_alive)."""
    at = os.environ.get("PSMUX_DATA_DIR") or os.path.expanduser(r"~\.psmux")
    return bool(glob.glob(f"{glob.escape(os.path.join(at, label(server)))}__*.port"))


def terminal_alive(server, session):
    """Whether a psmux server of that name has that session. One that hangs counts as running: it has not said no."""
    try:  # without a pipe: what a server that hangs has started may hold it open, and that has no time limit
        return not tmux(server, "has-session", "-t", session.lower(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=ANSWER).returncode
    except subprocess.TimeoutExpired:
        return True
    except FileNotFoundError:  # no psmux: who can't ask must not take a team at work for stopped. Windows' own error doesn't say what is missing
        if server_alive(server):
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), "psmux") from None
        return False


def end_terminal(server):
    """End a psmux server and all that runs in it."""
    with contextlib.suppress(FileNotFoundError):
        tmux(server, "kill-server", stderr=subprocess.DEVNULL)


def units(name):
    """A name in the units that auto-omp.ps1 counts when it makes a run's name of it: Windows' own, of which an emoji is two."""
    return re.sub("[^\0-\uffff]", "__", name)


def runner_at_work(directory, runs, most=60):
    """Waits until no auto-omp.ps1 starts or stops one of these runs any more: one goes on if the start that called it is killed, and
    its agent comes up only then. After so many seconds it says which one still does and how to end it, else ""."""
    until = time.monotonic() + most
    for run in runs:
        file = f"{directory}/{run}.lock"
        while True:
            try:
                open(file, "r+b").close()  # held, it can't be written to
                break
            except FileNotFoundError:
                break
            except PermissionError:
                if time.monotonic() > until:
                    return (f"auto-omp.ps1 has been starting or stopping {run} for {most} seconds. Try again when it has finished, or, if it hangs, "
                            f"end it: Stop-Process -Id {read_beside(file)}")
                time.sleep(0.1)
    return ""


def read_beside(path):
    """What is in a file that its holder will delete: Python's own open does not allow him that, and is refused."""
    with contextlib.suppress(OSError), open(path, encoding="utf-8", opener=shared) as f:
        return f.read()
    return ""


def in_a_run():
    """Whether an agent is calling: each one runs in a psmux server of its own, which auto-omp.ps1 names after its run."""
    return "/auto-omp-" in os.environ.get("TMUX", "")


# ---- processes ----
class Entry(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD), ("name", w.WCHAR * 260)]


def processes():
    """Every process, as {its number: (its parent, its name without .exe)}. One that has ended may be among them for some 20 ms."""
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    shot, e, found = kernel.CreateToolhelp32Snapshot(2, 0), Entry(), {}
    must(shot != ctypes.c_void_p(-1).value, "CreateToolhelp32Snapshot")
    e.size = ctypes.sizeof(e)
    more = kernel.Process32FirstW(shot, ctypes.byref(e))
    while more:
        found[e.pid] = e.parent, re.sub(r"\.exe$", "", e.name, flags=re.I)
        more = kernel.Process32NextW(shot, ctypes.byref(e))
    kernel.CloseHandle(shot)
    return found


def process(pid):
    """A process as (its parent, its name), or None once it has gone."""
    return processes().get(pid)


@contextlib.contextmanager
def opened(pid, rights):
    h = kernel.OpenProcess(rights, False, pid)
    try:
        yield h
    finally:
        if h:
            kernel.CloseHandle(h)


def arguments(pid):
    """A process's command line, [] once it has gone or if it is another user's."""
    with opened(pid, 0x1000) as h:  # QUERY_LIMITED_INFORMATION
        size = w.ULONG()
        if not h or ntdll.NtQueryInformationProcess(w.HANDLE(h), 60, None, 0, ctypes.byref(size)) == 0 or not size.value:
            return []
        said = ctypes.create_string_buffer(size.value)
        if ntdll.NtQueryInformationProcess(w.HANDLE(h), 60, said, size, ctypes.byref(size)):
            return []
        length = int.from_bytes(said[:2], "little")  # a UNICODE_STRING, with its text behind it
        line = said[ctypes.sizeof(ctypes.c_void_p) * 2:][:length].decode("utf-16-le", "surrogatepass")
    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.restype, split.argtypes = ctypes.POINTER(w.LPWSTR), [w.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    count = ctypes.c_int()
    parts = split(line, ctypes.byref(count)) if line.strip() else None
    if not parts:
        return []
    try:
        return parts[:count.value]
    finally:
        kernel.LocalFree(ctypes.cast(parts, w.HLOCAL))


def working_directory(pid):
    """Where a process stands, "" if it has gone or is another user's. Windows has no call for it: it is in the process's own memory."""
    with opened(pid, 0x410) as h:  # QUERY_INFORMATION and VM_READ
        def at(address, size):
            data = ctypes.create_string_buffer(size)
            return data.raw if kernel.ReadProcessMemory(h, address, data, size, None) else bytes(size)
        basic = (ctypes.c_void_p * 6)()
        if not h or ntdll.NtQueryInformationProcess(w.HANDLE(h), 0, basic, ctypes.sizeof(basic), None) or not basic[1]:
            return ""
        parameters = int.from_bytes(at(basic[1] + 0x20, 8), "little")
        length, text = int.from_bytes(at(parameters + 0x38, 2), "little"), int.from_bytes(at(parameters + 0x40, 8), "little")
        path = at(text, length).decode("utf-16-le", "replace").replace("\\", "/") if text else ""
        return path if path.endswith(":/") else path.rstrip("/")  # C: alone is another place than C:/


def began(h):
    """When an opened process began, 0 if it can't be asked."""
    times = [w.FILETIME() for _ in range(4)]
    return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime if kernel.GetProcessTimes(h, *map(ctypes.byref, times)) else 0


def created(pid):
    """When a process began, 0 if it has gone or can't be asked. Windows gives a number to another process as soon as its own has
    ended, so only the two together say which one is meant."""
    with opened(pid, 0x1000) as h:  # QUERY_LIMITED_INFORMATION
        return began(h) if h else 0


def git_parents(lost):
    """The parents that Git's own programs have among themselves, as {a process: its parent}, if one of those that have lost theirs
    is Git's. {} if there is no Git, or if it does not answer. A program of Git's that its bash starts from a script gets a new
    process, and the one that Windows calls its parent has ended: only Git's ps knows the real one. Nobody does for the first of them,
    which a program that is not Git's has started, once it has become another (exec) more than once."""
    try:
        here = os.path.normcase(git_s(""))
        if not any(os.path.normcase("".join(arguments(pid)[:1])).startswith(here) for pid in lost):
            return {}
        said = subprocess.run([git_s("ps"), "-e"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=ANSWER,
                              creationflags=subprocess.CREATE_NO_WINDOW).stdout.decode("utf-8", "replace")  # end_later's waiter has no console: ps would open one
    except (OSError, subprocess.TimeoutExpired):
        return {}
    rows = re.findall(r"^\W*[A-Z]?\s+(\d+)\s+(\d+)\s+\d+\s+(\d+)\s", said, re.M)  # its number, its parent's and its group's among Git's, and its Windows number
    known = {own: int(pid) for own, _, pid in rows}
    return {int(pid): known.get(parent) for _, parent, pid in rows}


DAEMON = "__omp_worker_daemon"


def omp_helper(pid):
    """The word that tells one of omp's helpers from a session, "" if there is none: both are called omp."""
    return next((word for word in arguments(pid)[1:2] if word.startswith("__omp_worker_")), "")


def family():
    """Every process as processes() has it, but with None for a parent that is none. A process keeps the number of a parent that has
    long gone, and whoever has that number now is the parent only if it is the older of the two. Else a way up could lead to
    another agent's omp, or go round for ever. None as well if one of them is another user's, or if the clock was set back between
    the two: the child then counts as the older one. And None for omp's daemon: the first session that needs it starts it, but it
    serves all of the user's, and outlives them by minutes."""
    every = processes()
    since = {pid: created(pid) for pid in every}
    lost = {pid for pid, (parent, _) in every.items() if not 0 < since.get(parent, 0) <= since[pid]}
    of_git = git_parents([pid for pid in lost if since[pid]])
    for pid, (parent, _) in every.items():  # one of Git's that has become a program of Windows' (exec) still runs, and waits for it: ps has only that one
        if parent in lost and pid not in lost and pid in of_git:
            of_git.setdefault(parent, of_git[pid])
    lost |= {pid for pid, (_, name) in every.items() if name == "omp" and omp_helper(pid) == DAEMON}
    return {pid: (of_git.get(pid) if pid in lost else parent, name) for pid, (parent, name) in every.items()}


def ancestors(pid):
    """What started a process, and what started that: (its number, its name) of each, from the nearest on. Without omp's helpers:
    above what the daemon runs there is no session, and it would be taken for one."""
    every, seen = family(), {pid}
    while pid in every and every[pid][0] in every and every[pid][0] not in seen:
        pid = every[pid][0]
        seen.add(pid)
        if every[pid][1] != "omp" or not omp_helper(pid):
            yield pid, every[pid][1]


def below(pid):
    """What a process has started, and what that has: (its name, its command line) of each."""
    every, todo = family(), [pid]
    for parent in todo:
        for child, (of, name) in every.items():
            if of == parent and child not in todo:
                todo.append(child)
                yield name, arguments(child)


def sessions_in(directory):
    """The omp sessions that work in a directory: not omp's helpers, which are called omp too."""
    every = family()
    for pid, (parent, name) in every.items():
        if name == "omp" and every.get(parent, (0, ""))[1] != "omp" and not omp_helper(pid):
            with contextlib.suppress(OSError):  # it has gone, or is another user's
                if os.path.samefile(working_directory(pid), directory):  # a path can be written in many ways: C:/A, c:/a, a short name, a link
                    yield pid


def hook_of():
    """The command line of the git whose hook this program is, [] if none is. Git's sh is between the two here, also after its exec."""
    return next((arguments(pid) for pid, name in ancestors(os.getpid()) if name == "git"), [])


# ---- being told to end ----
def ending(pid, began):
    """The name of the event that tells a process to end: of this very one, not of the next that has its number."""
    return f"Global\\auto-team-end-{pid}-{began}"


def tell_to_end(pid):
    """A program of ours is told by an event (begin), which it heeds as Linux programs do a TERM; any other is ended."""
    with opened(pid, 0x1001) as h:  # QUERY_LIMITED_INFORMATION and PROCESS_TERMINATE; while it is open no other process gets the number
        if h:
            told_to_end(h)


def told_to_end(h):
    """tell_to_end for an opened process. Whether it could be told: then it ends the commands that it runs (Apart) itself, and then
    itself, also if it has nothing to clean up (end_open)."""
    ours = told(h)
    if not ours:
        kernel.TerminateProcess(h, 143)
    return ours


def told(h):
    """Tell an opened process to end, if it is a program of ours. Whether it is."""
    event = kernel.OpenEventW(2, False, ending(kernel.GetProcessId(h), began(h)))  # EVENT_MODIFY_STATE
    if event:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
    return bool(event)


CALLERS = "AUTO_TEAM_GIT_CONFIG_COUNT"  # the caller's own GIT_CONFIG_COUNT, once begin() has added to it


def environment(**more):
    """This program's environment and more, for a command. Not a copy of os.environ: that has every name in capitals, and a shell or
    a build tool tells http_proxy from HTTP_PROXY."""
    block, at, own = kernel.GetEnvironmentStringsW(), 0, {}
    while line := ctypes.wstring_at(block + at):
        at += (len(line.encode("utf-16-le", "surrogatepass")) // 2 + 1) * 2
        name, _, value = line[1:].partition("=")  # that of a drive's directory begins with a =
        own[line[0] + name] = value
    kernel.FreeEnvironmentStringsW(block)
    changed = {name.upper() for name in more}
    return {name: value for name, value in own.items() if name.upper() not in changed} | more


NOWHERE_ELSE = "NoDefaultCurrentDirectoryInExePath"  # while it is set, Windows looks for a program without a path on PATH, and not first where its caller stands


def only_on_path():
    """From here on this program starts nothing that lies in the directory where it stands. Its value says that the caller has not set it."""
    os.environ.setdefault(NOWHERE_ELSE, "auto-team")


def as_the_caller_s():
    """Take out of this program's environment what begin() has added for its own programs: a test or a build gets what the caller has. In
    place, or its names would all be in capitals (environment)."""
    if os.environ.get(NOWHERE_ELSE) == "auto-team":
        del os.environ[NOWHERE_ELSE]
    count = os.environ.pop(CALLERS, None)
    if count:
        n = 0 if count == "none" else int(count)
        for name in f"KEY_{n}", f"VALUE_{n}":
            os.environ.pop(f"GIT_CONFIG_{name}", None)
        if count == "none":
            os.environ.pop("GIT_CONFIG_COUNT", None)
        else:
            os.environ["GIT_CONFIG_COUNT"] = count


def begin():
    """What a command needs first of all: it starts no program of the repository it stands in, its lines end as on Linux, because agents
    read them in a bash, and it can be told to end."""
    only_on_path()
    for name in "stdout", "stderr":
        if getattr(sys, name) is None:  # it was started without (>&-)
            setattr(sys, name, open(os.devnull, "w"))
        getattr(sys, name).reconfigure(newline="\n")
    # Git for Windows turns line ends into CRLF in a checkout and warns of each file that has others: not an error, and no news.
    if CALLERS not in os.environ:  # else a program of ours that started this one has done it
        count = os.environ.get("GIT_CONFIG_COUNT") or "none"  # not "": Windows hands on no variable without a value
        n = 0 if count == "none" else int(count)
        os.environ.update({"GIT_CONFIG_COUNT": str(n + 1), f"GIT_CONFIG_KEY_{n}": "core.safecrlf", f"GIT_CONFIG_VALUE_{n}": "false", CALLERS: count})
    event = kernel.CreateEventW(None, True, False, ending(os.getpid(), created(os.getpid())))

    def wait():
        if kernel.WaitForSingleObject(event, 0xFFFFFFFF):  # there is none: somebody else has its name
            return
        while True:
            handler = signal.getsignal(signal.SIGTERM)
            if handler is signal.SIG_DFL:
                os._exit(143)
            _thread.interrupt_main(signal.SIGTERM)
            if signal.getsignal(signal.SIGTERM) is handler:  # else held_back may just have ended, and nobody has heard it
                return
    threading.Thread(target=wait, daemon=True).start()


def as_sleep(time):
    """A time as Linux' sleep reads it, in seconds: 5, 0.5, 5m, 1h. What sleep refuses is no wait."""
    number, unit = re.fullmatch("(.*?)([smhd]?)", str(time), re.S).groups()
    with contextlib.suppress(ValueError):
        seconds = float(number) * {"m": 60, "h": 3600, "d": 86400}.get(unit, 1)
        return seconds if seconds >= 0 else 0
    return 0


def parent_number(h):
    """The number that an opened process has for its parent."""
    basic = (ctypes.c_void_p * 6)()
    ntdll.NtQueryInformationProcess(w.HANDLE(h), 0, basic, ctypes.sizeof(basic), None)
    return basic[5]


def now():
    """The time as began has it."""
    return time.time_ns() // 100 + 116_444_736_000_000_000


def started_by(h, every, seen, asked=0, of_git=()):
    """Opens what an opened process has started, of the processes in every, and adds their numbers to seen. While its handle is open nobody
    else gets its number: who names it is its child, unless he is older. of_git is family()'s answer to a question asked at that time,
    for the parents that only Git knows. Not omp's daemon (family)."""
    pid, since = kernel.GetProcessId(h), began(h)
    for child, (parent, _) in every.items():
        by_git = since <= asked and child in of_git and of_git[child][0] == pid  # one that began later may have the number of somebody else in that list
        if child in seen or parent != pid and not by_git:
            continue
        c = kernel.OpenProcess(0x101801, False, child)  # as in end_later, and SUSPEND_RESUME
        if c and (parent_number(c) == pid and began(c) >= since or by_git and began(c) <= asked) and omp_helper(child) != DAEMON:
            seen.add(child)
            yield c
        elif c:
            kernel.CloseHandle(c)


def end_with_all(h):
    """End a process, by its handle, and then what it has started. An omp that is told to end does that itself on Linux; here it can't be
    told, and its builds, servers and shells would go on beside the agent's next session. Not its daemon (family)."""
    kernel.TerminateProcess(h, 143)
    git = now(), family()  # for the parents that only Git knows, and only while they run
    todo, seen = [h], {kernel.GetProcessId(h), os.getpid()}  # what an agent's own T has started is below omp too: this program
    for h in todo:
        if told_to_end(h):
            continue
        kernel.WaitForSingleObject(h, 10_000)  # only one that has ended starts nothing more
        todo.extend(started_by(h, processes(), seen, *git))


def end_later(pid, seconds):
    """End a process and what it has started after that time (as_sleep). What waits for it must outlive this program and the agent's
    shell, and whoever reads their output must not wait for it. It is given the process itself and not its number, which another could
    have by then."""
    with opened(pid, 0x101001) as h:  # SYNCHRONIZE, QUERY_LIMITED_INFORMATION and PROCESS_TERMINATE
        if h:
            os.set_handle_inheritable(h, True)
            # -I: else Python looks for its own modules in the agent's directory first, and a signal.py there would be run here.
            subprocess.Popen([sys.executable, "-I", "-S", "-c", f"import sys, time; sys.path.insert(0, {ROOT!r}); from autoteam.system import end_with_all; "
                              f"time.sleep({as_sleep(seconds)}); end_with_all({h})"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": [h]}),
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


ENDS = (signal.SIGINT, signal.SIGTERM, signal.SIGBREAK)  # what tells a program to end


def heeded():
    """Those that end this program: one that its caller has it ignore stays ignored."""
    return [sig for sig in ENDS if signal.getsignal(sig) is not signal.SIG_IGN]


def ignore_ends():
    """From here on nothing tells this program to end."""
    for sig in ENDS:
        signal.signal(sig, signal.SIG_IGN)


@contextlib.contextmanager
def held_back():
    """What tells this program to end meanwhile is only noted, and does it at the end of this."""
    got, before = [], {sig: signal.getsignal(sig) for sig in heeded()}
    for sig in before:
        signal.signal(sig, lambda s, _: got.append(s))
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)
        if got:
            if before[got[0]] is signal.SIG_DFL:
                os._exit(128 + got[0])
            signal.raise_signal(got[0])


@contextlib.contextmanager
def cleaning_up(clean):
    """Run what follows, then clean(), however that ends. Also when the program is told to end: it then ends with 128 and
    the signal's number, as on Linux, and nothing cuts clean() short."""
    told = []

    def end(sig, _):
        told.append(sig)
        if len(told) == 1:  # a second one has nothing to add
            raise SystemExit(128 + sig)
    for sig in heeded():
        signal.signal(sig, end)
    try:
        try:
            yield
        finally:
            ignore_ends()
    finally:
        clean()


def unread(error):
    """Whether it says that nobody reads the program's output any more. Windows has no signal for it."""
    # Every error of Windows' that Python has no number for is an EINVAL too, but has Windows' own number with it.
    return isinstance(error, OSError) and error.filename is None and error.winerror is None and error.errno in (errno.EPIPE, errno.EINVAL)


def outlive_readers():
    """Here a pipe that nobody reads any more is always an error to deal with."""


def say_anyway(text):
    """Print a line that may be lost: if nobody reads what the program says any more (| head), that does not end it here."""
    with contextlib.suppress(OSError):
        sys.stdout.flush()
        os.write(sys.stdout.fileno(), f"{text}\n".encode("utf-8", "surrogateescape"))


# ---- commands and all they start ----
class Limits(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sets", ctypes.c_size_t * 2), ("active", w.DWORD), ("affinity", ctypes.c_size_t),
                ("priority", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


class Members(ctypes.Structure):
    _fields_ = [("all", w.DWORD), ("listed", w.DWORD), ("pids", ctypes.c_size_t * 4096)]


CUT = 0xC000013A  # the status of a program that Ctrl-C ended


def as_shell(status):
    """A status as a shell has it. One of Windows' own for a program that crashed counts as 1, as bash has at most 255."""
    return 130 if status == CUT else status if 0 <= status <= 255 else 1


def program(argv):
    """What Windows can start itself (an .exe, npm.cmd) it does; the rest (a script, a word of bash's) goes through bash. So does
    what Windows would take for something else than a shell does: bash for WSL's, timeout, find and sort for its own programs of that
    name, and an argument with a | or a % for one of cmd's own words, if npm.cmd has a script for bash beside it."""
    found = on_path(argv[0]) or ""
    stem, ending = os.path.splitext(found)
    ending, bare = ending.lower(), not os.path.dirname(argv[0])
    windows = os.path.normcase(found).startswith(os.path.normcase(os.environ["SystemRoot"]) + "\\")
    if (ending not in (".exe", ".com", ".cmd", ".bat") or argv[0] in ("bash", "sh")
            or bare and windows and os.path.isfile(git_s(os.path.basename(stem)))
            or ending in (".cmd", ".bat") and os.path.isfile(stem) and re.search(r"[|&<>^%\n]", " ".join(argv[1:]))):
        return shell(" ".join(map(shlex.quote, argv)))
    return [found, *argv[1:]]


ENOUGH = 75  # seconds that a program of ours has to end by itself, once told: less than keep.py gives the autopilot
OPEN = []  # the commands that run just now, each started while those before it ran


def end_open(*_):
    """What being told to end does while a command runs, if it would else end this program on the spot: the commands end first, and then
    the program on the spot all the same, with nothing else of it run. Not as cleaning_up does it: a landing would go on from its gate.
    A program of ours is told as well: the autopilot's start of a team finishes with the agent it is at, and records that it was cut short."""
    ignore_ends()  # a second word has nothing to add
    try:
        for command in OPEN[::-1]:
            with contextlib.suppress(OSError):  # the others end all the same
                if command.child and told(int(command.child._handle)):
                    command.wait(ENOUGH)
                command.__exit__()
    finally:
        os._exit(143)


class Apart:
    """A command with everything it starts, in a job: what is left of it ends with this object, or with this program. Only if this
    program is killed (not told to end) something stays: a PowerShell from the Store with all below it, which is not in the job, and
    between the command's start and its place in the job a process that never runs."""

    def __init__(self, argv, **options):
        self.argv, self.options, self.child = argv, options, None

    def __enter__(self):
        self.job = must(kernel.CreateJobObjectW(None, None), "CreateJobObject")
        flags = self.options.pop("creationflags", 0) | 4  # CREATE_SUSPENDED: until it belongs to the job, or what it starts first would not
        try:
            must(self.limit(0x2000), "SetInformationJobObject")  # KILL_ON_JOB_CLOSE
            OPEN.append(self)
            if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
                signal.signal(signal.SIGTERM, end_open)
            with held_back():  # told to end before the last of these lines, this program would leave a held process that nobody knows
                self.child = subprocess.Popen(self.argv, creationflags=flags, **self.options)
                must(kernel.AssignProcessToJobObject(self.job, int(self.child._handle)), "AssignProcessToJobObject")
                refused = ntdll.NtResumeProcess(w.HANDLE(int(self.child._handle)))
                must(not refused, "NtResumeProcess", ntdll.RtlNtStatusToDosError(refused))
        except BaseException:
            self.__exit__()
            raise
        return self

    def wait(self, most=None):
        """Its status, None after so many seconds. In small steps: a wait of Windows' own lets nothing tell this program to end."""
        until = most and time.monotonic() + most
        while True:
            with contextlib.suppress(subprocess.TimeoutExpired):
                return as_shell(self.child.wait(0.2))
            if until and time.monotonic() >= until:
                return None

    def limit(self, flags):
        limits = Limits(flags=flags, active=1)
        return kernel.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))

    def left(self):
        """Handles of the processes that are in the job. Not their count: the job lets go of a process before that lets go of its files."""
        members, found = Members(), []
        kernel.QueryInformationJobObject(self.job, 3, ctypes.byref(members), ctypes.sizeof(members), None)
        for pid in members.pids[:members.listed]:
            h, ours = kernel.OpenProcess(0x101800, False, pid), w.BOOL()  # SYNCHRONIZE, QUERY_LIMITED_INFORMATION and SUSPEND_RESUME
            if h and kernel.IsProcessInJob(h, self.job, ctypes.byref(ours)) and ours:  # not one that has got the number since
                found.append(h)
            elif h:
                kernel.CloseHandle(h)
        return found

    def __exit__(self, *_):
        """What is left of it is ended and waited for, 10 s at most: until then it holds its files and the directory it stands in. So is what
        is not in the job, and what that has started. Its parents lead to it, from the command itself, ended or not, and from all that is
        still in the job. It is not found if one between has ended before: then nothing says whose it is."""
        with held_back():
            own = [int(self.child._handle)] if self.child else []
            todo, until, git = own[:], time.monotonic() + 10, ()
            try:
                self.limit(0x2008)  # ACTIVE_PROCESS as well: from here on nothing in it starts another
                todo += self.left()
                seen = {kernel.GetProcessId(h) for h in todo}

                def escaped():
                    every, before = processes(), len(todo)
                    for h in todo:
                        todo.extend(started_by(h, every, seen, *git))
                    return len(todo) > before
                over, held = all(kernel.WaitForSingleObject(h, 0) == 0 for h in todo), 0
                while escaped() and time.monotonic() < until:  # all of them while they still run and are each other's parents
                    over = False
                    # Held still: what a script of Git's bash starts after the question to its ps has no parent that is known. The job's too, or
                    # they would complain meanwhile that they can start nothing.
                    for h in todo[held:]:
                        ntdll.NtSuspendProcess(w.HANDLE(h))
                    held, git = len(todo), (now(), family())
                while not over:
                    kernel.TerminateJobObject(self.job, 1)
                    for h in todo:
                        kernel.TerminateProcess(h, 1)  # what is not in the job; the command too, if it did not get into it
                    for h in todo:
                        kernel.WaitForSingleObject(h, max(0, int((until - time.monotonic()) * 1000)))
                    over = time.monotonic() > until or not escaped()  # what one had started meanwhile
            finally:  # also if the processes could not be listed: what has been found ends
                kernel.CloseHandle(self.job)
                for h in todo:
                    kernel.TerminateProcess(h, 1)
                for h in todo[len(own):]:
                    kernel.CloseHandle(h)
                if self.child:
                    self.child.wait()
                if self in OPEN:
                    OPEN.remove(self)
        if not OPEN and signal.getsignal(signal.SIGTERM) is end_open:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)


def run_through(argv):
    """Run a command and end as it ends. Nothing that it started stays behind."""
    as_the_caller_s()
    with Apart(program(argv), creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS) as command:
        return command.wait()


def run_holding(held, argv, env=None, **options):
    """Run a command under the lock on the open file held. If this program is killed, the command ends with it: so whoever gets the
    lock then finds nothing of it at work, but for a PowerShell from the Store (Apart)."""
    with Apart(argv, env=env, **options) as command:
        return command.wait()


def run_apart(argv, **options):
    """Run a command that ends, with all it started, when this program is told to end."""
    with Apart(argv, stdin=subprocess.DEVNULL, **options) as command:
        return command.wait()


def output_of(argv, **options):
    """Run a command: (its status, what it printed). It ends when this program is told to end."""
    with Apart(argv, stdout=subprocess.PIPE, **options) as command:
        out = output_until_told(command.child)
        return as_shell(command.child.returncode), out


def output_until_told(child):
    """What a program that has been started prints, once it has ended. In small steps: as in Apart.wait, nothing else lets this program
    be told to end meanwhile, and the other goes on then."""
    while True:
        with contextlib.suppress(subprocess.TimeoutExpired):
            return child.communicate(timeout=0.2)[0]


LIMIT = os.path.join(HERE, "limit.py")


def limited(minutes, argv):
    """A command that is ended after so many minutes; 0 for no limit."""
    return within(minutes * 60, argv) if minutes else argv


def within(seconds, argv):
    """A command that is ended after so many seconds; its status is then 124."""
    return [sys.executable, "-S", LIMIT, str(seconds), *argv]


def run_limited(seconds, *argv):
    """What limit.py does."""
    argv = program(argv)  # first: then the program itself gets the caller's environment, as the planner's agent has commands of its own to run
    as_the_caller_s()
    with Apart(argv) as command:
        status = command.wait(float(seconds))
    return 124 if status is None else status


def timed_out(status):
    return status == 124


def gently(argv):
    """A test or build command that gives way to the agents: T heavy's own (run_through) do."""
    return [sys.executable, "-S", LIMIT, "gently", *argv]


def heavy_command(run, argv):
    """Here a job of its own is enough (run_through): it ends with the agent's terminal."""
    return list(argv)


def cap_heavy_commands():
    """Windows has no common limit for them: they run at a lower priority."""


def cpus():
    return os.cpu_count()


@functools.cache
def bash():
    """Git's own, by its full path: a bare bash can be WSL's."""
    def above(top):
        while top != (top := os.path.dirname(top)):  # git may be in cmd, bin or mingw64\bin, and in a hook in mingw64\libexec\git-core
            if os.path.isfile(rf"{top}\bin\bash.exe"):
                return rf"{top}\bin\bash.exe"
    git = on_path("git")
    found = above(git or r"C:\Program Files\Git\cmd\git.exe")
    if git and not found:  # it only calls the real one, as Scoop's does
        found = above(os.path.normpath(os.fsdecode(subprocess.run([git, "--exec-path"], stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip())))
    if not found:
        raise FileNotFoundError(f"Git's bash is not beside {git}: install Git for Windows (winget install Git.Git)")
    return found


def git_s(name):
    """Where Git has a program that Linux has, if it has it; "" for the directory they are in."""
    return os.path.join(os.path.dirname(os.path.dirname(bash())), r"usr\bin", name and name + ".exe")


def shell(command):
    """What runs a roster's command line. With a blank in it: Python quotes only such an argument, and Git's bash takes the quotes in
    any other for its own."""
    return [bash(), "-c", " " + command]


def become(argv):
    """End as another program ends, which has the terminal until then. It ends with this one, also if only this one is killed. Not as Apart: that
    looks five times a second, and this may last for days."""
    sys.stdout.flush()
    sys.stderr.flush()
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    job, limits = must(kernel.CreateJobObjectW(None, None), "CreateJobObject"), Limits(flags=0x2000)  # KILL_ON_JOB_CLOSE
    must(kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)), "SetInformationJobObject")
    child = subprocess.Popen(argv)
    kernel.AssignProcessToJobObject(job, int(child._handle))  # refused if it has ended already
    os._exit(as_shell(child.wait()))


def agents_path():
    """The PATH that the agents' tasks run with: the account's, and before it the folder of the Python that runs this, if the account's
    has no `python`, or only the one that opens the Store (auto-omp.ps1 does the same)."""
    parts = []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"), (winreg.HKEY_CURRENT_USER, "Environment")):
        with contextlib.suppress(OSError), winreg.OpenKey(root, key) as k:
            parts.append(os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).strip(";"))
    path = ";".join(p for p in parts if p)
    python = on_path(PYTHON3, path)
    if not python or opens_store(python):
        path = f"{os.path.dirname(PYTHON)};{path}".replace("/", "\\")
    return path


# ---- the checks, the planner, and what agents are told ----
PLANNER = [*PROGRAM, "__plan"]  # how the planner is started
PLAN_TYPED, PLAN_NAME = [*TYPED, "__plan"], "autoteam __plan"  # what the operator types for it, and what it is called
FILE_MODES = False  # whether a script must be marked as one that may be run: Git's bash runs each that is there
OTHER_GATE = "@fast-gate python -m unittest"  # the line for a roster whose gate can't be started here: Windows has no make, the usual one
NO_WINDOW = {"GCM_INTERACTIVE": "never"}  # what keeps git from asking for a password in a window: its credential manager heeds no GIT_TERMINAL_PROMPT


def login_hint(said):
    """What to do about a push that git says needs a login, if these are the words of Windows' credential manager when it may not ask (NO_WINDOW)."""
    return " (no login is saved: run 'git push --dry-run origin main' once by hand in this repository, and sign in)" if "user interactivity has been disabled" in said else ""


# The words of the agents' rule on the host (goals.py) that are this system's own.
AS_ADMIN = "runas, sudo, gsudo, Start-Process -Verb RunAs or any other way to act as administrator"
NO_CHANGES = """\
registry, firewall, Defender or execution policy changes, no icacls/takeown outside the repo, no
  installing of programs (winget, choco, scoop, an .msi), no services or scheduled tasks, no files under
  C:/Windows or C:/Program Files"""
IN_THE_WAY = "permissions, Defender, Docker Desktop, virtualisation"
BE_ADMIN = "act as administrator"


def opens_store(program):
    """Whether it is the python.exe or python3.exe that Windows has where none is installed, which only names the Store. program: its path
    as Windows has it, or as Git's bash does (/c/..., without the .exe)."""
    program = re.sub("^/([A-Za-z])/", r"\1:/", program).replace("/", "\\")
    return bool(re.search(r"\\WindowsApps\\python3?(\.exe)?$", program, re.I)) and subprocess.run(
        [program, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW).returncode != 0


def which(name, path=None):
    """Where a program of that name is on this program's PATH, or on another, None if it isn't."""
    found = on_path(name, path)
    return None if found and opens_store(found) else found


def removable(path):
    """Take away what alone keeps a file from being removed, here that it is read-only. Whether to try again."""
    os.chmod(path, 0o600)
    return True


def as_agents(*without):
    """What runs a command as an agent's session would, whoever runs this: with the agents' PATH and the PYTHONUTF8 that auto-omp.ps1
    gives them, and without the variables named. Not `PATH=... command` in Git's bash: that takes the ; and : of a Windows PATH for its own."""
    return [sys.executable, "-S", LIMIT, "agents", agents_path(), ",".join(without)]


def run_as_agents(path, without, *argv):
    """What limit.py does for it."""
    for name in without.split(","):
        os.environ.pop(name, None)
    os.environ.update(PATH=path, PYTHONUTF8="1")
    return run_through(argv)


def run_given(argv, text, **options):
    """run_apart for a command that takes a long text, here as its input: a command line has at most 32,767 characters, and what a
    planner is told grows with the project's roadmap. From a file: a pipe would have to be written while the command is waited for."""
    with tempfile.TemporaryFile() as f:
        f.write(text.encode("utf-8", "surrogateescape"))
        f.seek(0)
        with Apart(argv, stdin=f, **options) as command:
            return command.wait()


# ---- the autopilot ----
PILOT_ERRORS = "pilot-errors.log, beside this log"  # where keep.py puts what the autopilot's programs say of their own
WITHIN = "AUTO_TEAM_PILOT"  # in the environment of an autopilot and all it starts: whose it is


def pilot_task(name):
    return f"\\Auto-OMP\\auto-team-pilot {name}"


def pilot_event(name):
    """What is there while a team's autopilot runs, and set to end it. Each user has autopilots of his own, and Windows takes no
    backslash in such a name, and no more than 260 letters."""
    whose = f"{os.path.expanduser('~')}/{name}".replace("\\", "/").lower()
    return "Global\\auto-team-pilot-" + hashlib.sha256(whose.encode("utf-8", "surrogatepass")).hexdigest()


def schtasks(*args, quiet=False):
    """Ask Task Scheduler. Returns its status. By its path: Windows looks in System32 before PATH, and a test would get the real one."""
    r = subprocess.run([on_path("schtasks") or "schtasks", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       encoding="oem", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)  # keep.py has no console: it would open one
    if r.returncode and not quiet:
        print(r.stderr.strip(), file=sys.stderr)
    return r.returncode


def write_pilot_task(name):
    """A task that Windows starts each minute, and that has no second instance: so an autopilot that has ended, however it did, or has been
    ended with its keep.py, runs again within a minute, as systemd has it, and after a logon too. It runs while the user is logged in."""
    x = html.escape
    # pythonw has no window, and every Python for Windows has it beside python.exe: python.org's, the Store's, uv's, NuGet's.
    command, *arguments = posixpath.join(posixpath.dirname(PYTHON), "pythonw.exe"), "-X", "utf8", posixpath.join(ROOT, "autoteam/system/keep.py"), name
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Auto-Team autopilot ({x(name)})</Description></RegistrationInfo>
  <Triggers><TimeTrigger><Repetition><Interval>PT1M</Interval></Repetition><StartBoundary>2020-01-01T00:00:00</StartBoundary></TimeTrigger></Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions><Exec><Command>{x(command)}</Command><Arguments>{x(subprocess.list2cmdline(arguments))}</Arguments></Exec></Actions>
</Task>
"""
    fd, path = tempfile.mkstemp(suffix=".xml")
    try:
        with open(fd, "w", encoding="utf-16") as f:
            f.write(xml)
        return schtasks("/create", "/tn", pilot_task(name), "/xml", path, "/f")
    finally:
        os.remove(path)


def kept(name):
    """What a team's keep.py is at: "active", "deactivating" once it has been told to end, "" if there is none."""
    event = kernel.OpenEventW(0x100000, False, pilot_event(name))  # SYNCHRONIZE
    if not event:
        return ""
    told = kernel.WaitForSingleObject(event, 0) == 0
    kernel.CloseHandle(event)
    return "deactivating" if told else "active"


def until_kept(name, states, most):
    """Whether kept() says one of these within so many seconds."""
    until = time.monotonic() + most
    while kept(name) not in states:
        if time.monotonic() > until:
            return False
        time.sleep(0.05)
    return True


def start_pilot(name, program):
    """Have a team's autopilot run from now on, also after the next logon. One that is running already stays as it is. Returns a
    status, 0 once it runs."""
    status = write_pilot_task(name)
    if status or kept(name) == "deactivating" and os.environ.get(WITHIN) == name:  # that one waits for this very start, which ends with it
        return status
    until_kept(name, ("active", ""), 90)
    # Not one /run: beside an instance that is just ending it starts nothing, and its status is 0 all the same.
    for _ in range(10):
        if kept(name) == "active":
            return 0
        status = schtasks("/run", "/tn", pilot_task(name))
        if status:
            return status
        until_kept(name, ("active",), 2)
    print(f"auto-team: the autopilot is set up but did not start: Windows starts it only while {os.environ.get('USERNAME')} is logged in at this machine (a Remote "
          f"Desktop session counts, SSH does not). It starts within a minute of the next logon. If you are logged in there, see the task {pilot_task(name)} in Task "
          "Scheduler", file=sys.stderr)
    return 1


def restart_pilot(name, program):
    """The same, but one that is running starts anew: an older one may not know what this program records for it."""
    stop_pilot(name)
    return start_pilot(name, program)


def stop_pilot(name):
    """End a team's autopilot, for good. It is waited for, as systemd does: a start of its own finishes with the agent it is at. An
    autopilot that calls this for itself ends in here."""
    if schtasks("/delete", "/tn", pilot_task(name), "/f", quiet=True) and not schtasks("/query", "/tn", pilot_task(name), quiet=True):
        print(f"auto-team: Windows did not delete the task {pilot_task(name)}, which starts the autopilot again within a minute: delete it in Task Scheduler", file=sys.stderr)
    event = kernel.OpenEventW(2, False, pilot_event(name))  # EVENT_MODIFY_STATE
    if event:
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
        until_kept(name, ("",), 90)


def pilot_state(name, quiet=False):
    """The state of a team's autopilot in systemd's words: active, deactivating, inactive, or activating if Windows starts it within a minute."""
    return kept(name) or ("inactive" if schtasks("/query", "/tn", pilot_task(name), quiet=True) else "activating")


# ---- the live view ----
# psmux knows the mouse only as far as it goes to the window whose name in the status rows is clicked. So each button is a window: an empty one called
# do-<button>, with no process. Going there is the click: the hook on a window change goes back and does what the button says (finish_view).
AT = "view:"  # before a window's name. psmux has no := for an exact name, and takes none but the exact one
TERMINAL = "#{?client_control_mode,,#{client_tty}}"  # a format: the terminal of a client, "" if it is the updater's, which has one in name
TILE_TITLE = " #{pane_title} "  # psmux puts in nothing else, and no colours
OTHER_WINDOWS = {}  # next-window and previous-window would go to a button
ASKS_RATES = "@rate"  # how the option begins that is there if the status bar shows the rates: psmux does not tell of its status-format
SHOW_HELP = f"send-keys -t {AT}overview ? ; select-window -t {AT}overview"  # in this order: the overview gets another size, and PDCurses then forgets keys
AFTER_ERROR = "set", "-g", "@redrawn", "1"  # a command that follows one that was refused: psmux writes why over the buttons, until it draws them again
HINTS = 1  # the line below the grid's tiles. It is the selected pane while no tile is enlarged: a click on the one that is selected already would say nothing
HEARD = False  # what a button's program prints is lost, and what a key's does comes in a box over the window
OVERVIEW = "@overview_program"  # the option that keeps what starts the overview. Not @overview: psmux reads the word overview in a comparison as the option of that name
# The overview's place among the windows. When one ends psmux shows the next one, and not as tmux the one before it: so the buttons come first, then the
# agents' own windows, then their logs (spot), then the overview, and only then the grid. So the end of a log never leads to an agent's session.
FIRST = 1000
CURSES_RESIZES = False  # PDCurses has to be told that the terminal has another size
SLICE = 0.2  # seconds after which a wait for psmux has to look whether this program is told to end
SILENT = "pause-after=0"  # what a client that only asks tells psmux: nothing of what the panes show
WINDOWS_BY_CONTROL = False  # a control client's new-window takes no program with its arguments
BUTTONS = {name: 10 + n for n, name in enumerate(("overview", "help", "grid", "more", "less", "prev", "next", "close"))}  # the places of their windows
TRIED = "3.4.0"  # the psmux that the view was tried with. Control relies on more than psmux documents: its files, its port and what it says there
FINISHED = "@finished"  # the option that says for which agents a view is there, whole: building it takes seconds, and may be cut off in them
BUILDS = 60  # seconds that a view has to be built
HINT = "Click a tile to enlarge it"
MIRROR = posixpath.join(ROOT, "autoteam/system/mirror.py")


def lacks_curses():
    """What to install before the overview can run. Asked of the Python that will run it."""
    if not subprocess.run([PYTHON, "-c", "import curses"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        return ""
    python = on_path(PYTHON3)
    python = PYTHON3 if python and os.path.normcase(python) == os.path.normcase(PYTHON.replace("/", "\\")) else f"& '{PYTHON}'"
    return f"the view needs the Python package windows-curses: run  {python} -m pip install windows-curses  and then this again"


def other_version():
    """What to say if the view was not tried with the psmux that is here."""
    here = re.search(r"(?m)^psmux (\S+)", tmux("view", "-V").stdout)
    if here and here[1] == TRIED:
        return ""
    return f"(the view was tried with psmux {TRIED}, and this is {here[1] if here else 'another one'}: if something is wrong with it, install that version)"


def has(window):
    """A format that is true if the view has that window. Twice the same: with one format psmux puts blanks between the windows, which are true as well."""
    return "#{W:%s,%s}" % (("#{?#{==:#{window_name},%s},1,}" % window,) * 2)


def at_least(a, b):
    """A format that is true if the one number is not below the other. psmux compares as texts only, so both get the same width."""
    return "#{>=:#{p-6:%s},#{p-6:%s}}" % (a, b)


def place(button):
    return BUTTONS.get(button) or 20 + int(button[1:])  # p<n>, an agent's


def area(name):
    """The style that makes a button of what follows."""
    return f"range=window|{place(name)}"


def in_window(argv):
    """The words with which psmux starts a program in a window. It starts one itself, unless there is a sign in them that a shell could mean: then all
    of it goes to PowerShell, and has to be a line of its language. Given as single words, a program whose path has a blank would then not be started at all
    by new-window, without a word."""
    if re.search("[&|<>;`$()%]", " ".join(argv)):
        return ["& " + " ".join("'" + a.replace("'", "''") + "'" for a in argv)]
    return ["--", *argv]


def mirror(server, session, name, own):
    """The same for a program that attaches to an agent's terminal again and again."""
    return in_window([PYTHON, "-I", "-S", MIRROR, psmux(), label(server), session_name(session), name, "0" if own else "0.7"])


def started(argv):
    """A command line for psmux' run-shell. psmux gives it to a PowerShell, which takes 0.4 s, unless it begins with the path of a program that has
    a blank in it: that one it starts itself, with no window. So the path makes a detour through a folder with one, which need not exist."""
    path, *rest = argv
    path = path.replace("\\", "/")
    if " " not in path:
        path = re.sub("^([A-Za-z]:|//[^/]+/[^/]+)/", r"\1/a detour/../", path)
    return " ".join([path, *(nested(a) if not a or re.search(r"""[\s"';]""", a) else a for a in rest)])


def nested(text):
    """A text in double quotes, as psmux reads them, at whatever depth."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def start_behind(server, argv, tell):
    """Start a program that has no window and ends by itself as a child of the view's server: whoever ends what belongs to this terminal does not end it, as
    psmux does for its panes. Not with run-shell -b: that fails for good once psmux has passed a click on to a program."""
    class Startup(ctypes.Structure):  # STARTUPINFOEX
        _fields_ = [("size", w.DWORD), ("unused", ctypes.c_byte * 100), ("attributes", ctypes.c_void_p)]
    size, started, line = ctypes.c_size_t(), (ctypes.c_void_p * 3)(), ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
    attributes = ctypes.create_string_buffer(size.value)
    must(kernel.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size)), "InitializeProcThreadAttributeList")
    with opened(int(tell("display", "-p", "#{pid}")), 0x80) as h:  # PROCESS_CREATE_PROCESS
        parent = w.HANDLE(must(h, "OpenProcess"))
        must(kernel.UpdateProcThreadAttribute(attributes, 0, ctypes.c_size_t(0x20000), ctypes.byref(parent), ctypes.c_size_t(ctypes.sizeof(parent)), None, None),
             "UpdateProcThreadAttribute")  # PARENT_PROCESS
        startup = Startup(size=ctypes.sizeof(Startup), attributes=ctypes.addressof(attributes))
        must(kernel.CreateProcessW(None, line, None, None, False, 0x08080000, None, os.path.expanduser("~"), ctypes.byref(startup), ctypes.byref(started)),
             "CreateProcess")  # CREATE_NO_WINDOW and EXTENDED_STARTUPINFO_PRESENT
    for handle in started[:2]:
        kernel.CloseHandle(w.HANDLE(handle))


def asks(us, action):
    """The words with which a key starts us (__ui) for an action."""
    return ["run-shell", "#{@us} " + action]


def remembered(server, us):
    """The words that keep in the view what its keys, buttons and hooks start: us, and psmux for what has a number in it to be worked out."""
    return ["set", "-g", "@us", started(us), ";", "set", "-g", "@mux", started(mux(server))]


def finish_view(server, us, tell):
    """What the view does on a click, and when it shows another window or gets another size."""
    def case(condition, then, else_=""):
        return f"if -F {nested(condition)} {nested(then)}" + (f" {nested(else_)}" if else_ else "")

    def button(name):
        return "#{==:#{@act},%s}" % name

    def both(a, b):
        return "#{&&:%s,%s}" % (a, b)

    def select(pane):
        return f'run-shell "#{{@mux}} select-pane -t view:grid.{pane}"'
    grid, small, tile = "#{==:#{window_name},grid}", "#{!=:#{window_zoomed_flag},1}", "#{m:p*,#{@act}}"
    ours, overview = 'run-shell "#{@us} click #{@act} #{client_tty}"', f"select-window -t {AT}overview"
    # As on Linux, what needs nothing built is done without starting us: see click() in linux.py. An agent on the grid's page has its tile there.
    here = both(grid, "#{m:*|#{@act}|*,#{@page}}")
    click = " ; ".join((
        'set -gF @act "#{s/^do-//:window_name}"', "last-window",
        case(button("overview"), overview), case(button("help"), SHOW_HELP),
        case(button("close"), 'run-shell "#{@mux} detach-client -t #{client_tty}"'),
        case(button("grid"), case(both(grid, "#{window_zoomed_flag}"), f"resize-pane -Z -t {AT}grid", case(has("grid"), f"select-window -t {AT}grid", ours))),
        case(tile, case(here, 'set -gF @grid_anchor "#{s/^p//:@act}" ; run-shell "#{@mux} select-pane -t view:grid.#{e|-:#{@grid_anchor},#{@first}}"', ours)),
        case("#{m/r:^(more|less|prev|next)$,#{@act}}", ours)))
    # The grid has its agent buttons, and titles over its tiles: both are the whole view's in psmux. Worked out when it is set, as the window may have
    # changed again by then. Its tiles are evened if the terminal has another size than when they last were.
    loose, hint = both(grid, both(small, "#{!=:#{pane_index},#{@hint}}")), select("#{@hint}")
    built = "#{m/r:^grid(-next)?$,#{window_name}}"
    # While no tile is enlarged the wheel would select the one under it, which no hook hears of: that one would take what is typed, and a click on it
    # do nothing. With the mouse off psmux drops the wheel, and a click still selects a tile.
    mouse = 'set -gF mouse "#{?%s,off,on}"' % both(built, small)
    # A tile is gone: its mirror has ended, or somebody has closed it (Ctrl-a x). The others have moved up, so the page is built anew.
    again = 'run-shell "#{@us} size #{@grid_per}"'
    lost = both(grid, "#{!=:#{window_panes},#{@whole}}")
    # A window is gone, if the one that was in front last is: then the overview comes, as on Linux, where most are opened from it.
    gone = "#{?%s,,1}" % ("#{W:%s,%s}" % (("#{?#{==:#{window_id},#{@front}},1,}",) * 2))
    front = 'set -gF @front "#{window_id}"'
    dress = " ; ".join((
        front,
        'set -gF status "#{?%s,#{?@grid_rows,#{@grid_rows},on},on}"' % built, 'set -gF pane-border-status "#{?%s,top,off}"' % built,
        mouse, case(lost, again, case(loose, hint)),
        # A command for a tile selects it if the grid is not in front (to_tile): one that came too late.
        case(both(grid, both("#{window_zoomed_flag}", "#{!=:#{pane_index},#{@enlarged}}")), select("#{@enlarged}")),
        case(both(grid, both(small, "#{!=:#{window_width}x#{window_height},#{@laid}}")), 'run-shell "#{@us} layout"')))
    tell("set", "-g", "base-index", str(FIRST), ";", "set", "-g", "display-time", "1")  # else what the updater asks of a tile that is just gone covers the buttons
    tell(*buttons(BUTTONS))
    for key in "l", "w", "'", ".":  # psmux' own, that lead to any window or move one
        tell("unbind", key)
    tell("set-hook", "-g", "after-select-window", case("#{m:do-*,#{window_name}}", click, dress))
    for hook in "client-resized", "client-attached":
        tell("set-hook", "-g", hook, case("1", dress))
    tell("set-hook", "-g", "after-new-window", case("1", front))
    # A tile that is clicked, or gone to with a key, is enlarged; once none is, the hint is selected.
    tell("set-hook", "-g", "after-select-pane", case(loose, "resize-pane -Z"))
    tell("set-hook", "-g", "after-resize-pane", " ; ".join((mouse, case(both(grid, "#{window_zoomed_flag}"), 'set -gF @enlarged "#{pane_index}"', case(loose, hint)))))
    # psmux selects another tile for one that is gone. What is typed until the page is there again must not go to that agent, so it takes nothing: after
    # a key at once, and not only when psmux has found out whether it was a tile.
    leave = case(gone, case(has("overview"), overview, dress))
    tell("set-hook", "-g", "after-kill-pane", "select-pane -d ; " + case(lost, again, "select-pane -e ; " + leave))
    tell("set-hook", "-g", "pane-exited", case(lost, "select-pane -d ; " + again, leave))
    tell("set-hook", "-g", "window-closed", leave)
    tell("set", "-gF", FINISHED, "#{@agents}")  # the last thing


def buttons(names):
    """The words that make windows of buttons."""
    return [word for name in names for word in (";", "new-window", "-d", "-E", "-t", f"view:{place(name)}", "-n", f"do-{name}")][1:]


def spot(window, agent):
    """Where a new window for an agent goes: see FIRST."""
    return f"view:{(600 if window.startswith('logs-') else 300) + agent}"


def ready_for_grid(ask, tell, agents):
    """What the grid needs besides its window: a button for each agent."""
    if "do-p0" not in ask("list-windows", "-t", "view", "-F", "#{window_name}").split("\n"):
        tell(*buttons(f"p{i}" for i in range(agents)))


def tiles_there():
    """The words that ask which tiles the grid has now, if it is there and none is gone."""
    return "display", "-p", "-t", AT + "grid", "#{?#{==:#{window_panes},#{@whole}},#{@tiles},}"


def one_more_tile(window, tile, name, program):
    """The words that put a tile behind the others of a grid that is being built. With -d: else psmux shows that window at once, and what is typed until the
    hint is there goes to the agent of the newest tile."""
    return ["split-window", "-d", "-t", f"{window}.{tile - 1}", "-T", name, *program]


def tiles_done(window, tiles):
    """The words that follow the last tile of a grid: the hint, which is an empty pane first, as its program is done before psmux hears that it is to stay,
    and the client's size, which psmux takes only if told."""
    return ["split-window", "-E", "-t", f"{window}.{tiles - 1}", ";", "select-pane", "-T", HINT, ";", "set", "-p", "remain-on-exit", "on", ";", "respawn-pane", "-k",
            *in_window([PYTHON, "-I", "-S", MIRROR, HINT]), ";", "set", "-g", "@hint", str(tiles), ";", "set", "-w", "-t", window, "@whole", str(tiles + 1), ";", "set", "-g", "@front", window, ";",
            "set", "-gF", "@page", "|" + "".join("p#{e|+:#{@first},%d}|" % i for i in range(tiles)), ";", "resize-window", "-A", "-t", window]


def laid(width, height):
    """What follows the command that lays the grid out for that size."""
    return f" ; set -g @laid {width}x{height}"


@contextlib.contextmanager
def building(path):
    """Whether somebody else may have built the view just now: always here, as two that open it at once wait for each other."""
    with held_within(BUILDS, path) as ours:
        if not ours:
            from ..gitrepo import Stop
            raise Stop("another window has been opening this view for a minute: close that one, and then try again")
        yield True


def alone(path):
    """Whether this is the view's only updater. One that has just been told to end gets the time to."""
    return held_within(10, path)


@contextlib.contextmanager
def held_within(seconds, path):
    """Whether the lock on a file could be had in that time. It is held meanwhile."""
    until, f = time.monotonic() + seconds, try_lock(path)
    while not f and time.monotonic() < until:
        time.sleep(0.1)
        f = try_lock(path)
    try:
        yield bool(f)
    finally:
        if f:
            f.close()


def is_terminal(stream):
    """Whether that is a console, or the pipe of Git's own window (mintty), which psmux can use too. Not isatty(), which says yes to NUL."""
    h, name = w.HANDLE(msvcrt.get_osfhandle(stream.fileno())), ctypes.create_string_buffer(1024)
    if kernel.GetConsoleMode(h, ctypes.byref(w.DWORD())):
        return True
    if kernel.GetFileType(h) != 3 or not kernel.GetFileInformationByHandleEx(h, 2, name, len(name)):  # a pipe; FILE_NAME_INFO: the length, then the name
        return False
    return bool(re.search(r"(msys|cygwin)-.*-pty", name.raw[4:4 + int.from_bytes(name.raw[:4], "little")].decode("utf-16-le", "replace")))


def needs_terminal():
    """Refuse to show a terminal where there is none: psmux would say its version and that all is well, or wait for ever."""
    from ..gitrepo import Stop
    if not (is_terminal(sys.stdin) and is_terminal(sys.stdout)):
        raise Stop("this shows a terminal, so it needs one: type it in a window, and send its output nowhere else")


def enter(server, session):
    """End as psmux, showing that session in this terminal. From inside another psmux too: these say which one this window belongs to. Not
    PSMUX_SESSION, by which psmux knows that its terminal is a psmux: else it asks that for its colours, and types what comes too late into the session."""
    for name in "TMUX", "TMUX_PANE", "PSMUX_TARGET_SESSION":
        os.environ.pop(name, None)
    os.environ["PSMUX_ALLOW_NESTING"] = os.environ["PSMUX_NO_WARM"] = "1"
    become([*mux(server), "attach", "-t", session])


def show_run(directory, run, recorded, again):
    """End as what shows a run's terminal. Not as auto-omp.ps1 if it is up: a PowerShell from the Store is kept out of become()'s job, and would stay
    with its psmux if only this program is ended. recorded is the folder that the run is for: of another one's auto-omp.ps1 says so. again is the command
    that starts it, which works in every shell; auto-omp.ps1 would name one for PowerShell 7."""
    if os.path.normcase(recorded) == os.path.normcase(directory):
        if not terminal_alive("auto-" + run, run):
            from ..gitrepo import Stop
            raise Stop(f"'{run}' is not running. Start it again with  {again}")
        needs_terminal()
        enter("auto-" + run, session_name(run))
    become([*RUNNER, "attach", directory])


def mux(server):
    """How a psmux server is asked."""
    return [psmux(), "-L", label(server)]


def session_name(run):
    """The session of a run's terminal, as auto-omp.ps1 calls it."""
    return run.lower()


def connection(server):
    """A connection to the psmux server of a view, which listens on a port of this machine for whoever knows its key."""
    at = os.path.join(os.environ.get("PSMUX_DATA_DIR") or os.path.expanduser(r"~\.psmux"), f"{label(server)}__view")
    try:
        with open(at + ".port", encoding="ascii") as port, open(at + ".key", encoding="ascii") as key:
            s = socket.create_connection(("127.0.0.1", int(port.read())), timeout=ANSWER)
            s.sendall(f"AUTH {key.read().strip()}\n".encode())
            return s
    except (OSError, ValueError) as e:
        terminal_alive(server, "view")  # a server that was killed has left its files, and this question takes them away
        raise OSError(f"no psmux server {label(server)}: {e}") from None


class Control:
    """Stands for the process of a control client, which is not needed: what is no process can't be left behind. Nor could a wait for its output have an
    end, as Windows has no select for pipes."""
    def __init__(self, server):
        with connection(server) as s:
            s.sendall(b"CONTROL\n")
            said = b""
            while not said.endswith(b"OK\n\n"):
                more = s.recv(1)
                if not more:
                    raise OSError(f"psmux refused the view's updater: {said.decode('utf-8', 'replace')}")
                said += more
            s.settimeout(None)
            self.stdin = self.stdout = s.makefile("rwb", buffering=0)  # it is open until this is closed

    def wait(self, timeout=None):
        """It ends with its streams."""


def control_client(server):
    """What takes commands for a psmux server and says what happens in it."""
    return Control(server)


def escaped(text):
    """A text for the double quotes of a psmux command line."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


IGNORES_SIZE = False  # whether a client can be one that has no say in its session's size
TILES_BEHIND = False  # whether a tile can be told something while another window is in front: see to_tile
LOST = 5  # connections to the view that may fail in a row before its updater ends: another program may have the port of one that was killed


def to_tile(*command):
    """The command that does this to a tile of the grid if the grid is in front. psmux carries out a command for a pane by selecting it, and puts back
    only what was selected in the window in front: in the grid behind another window the tile would stay selected, and take what is typed for the enlarged
    one. psmux itself looks, just before it does it."""
    return "run-command", f"if -F {nested('#{==:#{window_name},grid}')} {nested(' '.join(map(nested, command)))}"


def is_button(window):
    return window.startswith("do-")


def tile_says(tile, name, text, colour):
    """The command that puts an agent's state into its tile's title."""
    return to_tile("select-pane", "-t", tile, "-T", f"{name}  {text}"),


# ---- what is printed once ----
NAMED = TYPED if which("python") else [PYTHON, PROGRAM[-1]]  # there is no short name that works in PowerShell and in Git's bash


def shared(path, flags):
    """open()'s opener for reading a file that others remove meanwhile, as auto-omp.ps1 does a run's at each start: while Python's own
    has it open, Windows refuses them that. Replacing it is refused all the same (patiently)."""
    h = kernel.CreateFileW(path, 0x80000000, 7, None, 3, 0, None)  # GENERIC_READ, shared for all, OPEN_EXISTING
    return msvcrt.open_osfhandle(must(h != ctypes.c_void_p(-1).value and h, path), flags)


def appending(path, flags):
    """open()'s opener for adding to a file that others add to as well. Python's own looks where the end is and then writes there, and of two that do so
    at once one line is lost. This one may only append, and then Windows finds the end as it writes."""
    h = kernel.CreateFileW(path, 0x100084, 7, None, 4, 0x80, None)  # FILE_APPEND_DATA, FILE_READ_ATTRIBUTES and SYNCHRONIZE; shared for all; OPEN_ALWAYS
    return msvcrt.open_osfhandle(must(h != ctypes.c_void_p(-1).value and h, path), flags)


def clear_screen():
    """A window that cmd has opened shows such a sequence as text until a program says that it means one."""
    window, mode = w.HANDLE(msvcrt.get_osfhandle(sys.stdout.fileno())), w.DWORD()
    if kernel.GetConsoleMode(window, ctypes.byref(mode)):
        kernel.SetConsoleMode(window, mode.value | 4)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    print("\033[H\033[2J", end="", flush=True)


def help_text(text):
    """help.txt as it holds here, for a person in PowerShell: what the scripts are called, a file in quotes, and what Windows lacks."""
    for name in "auto-team", "auto-omp", "agent-budget":
        text = text.replace(name + ".sh", name + ".ps1")
    text = re.sub(r"@((goal|roster|brief)-file|file)\b", r"'@\1'", text.replace("has auto-plan.sh write", "has a planner write"))
    text = re.sub("(?m)^( {46})#", r"\1 #", text)  # below the others: the name is a letter longer
    return text.replace("\nRoster file:", f"""
On Windows:
  Quote a file, as in '@goal.md': PowerShell takes @goal for something of its own.
  In Git's bash, and for the agents, this program is: {" ".join(TYPED)}
  Windows has no make, the usual gate. So a roster needs a line like "{OTHER_GATE}", and a
  plain number instead of a roster is refused.
  There is no page check: a roster with an "@render" line is refused.
  docs/windows.md leads from a clean Windows to a running team.

Roster file:""", 1)
