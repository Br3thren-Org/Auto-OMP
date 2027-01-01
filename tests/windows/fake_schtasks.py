"""Fake schtasks: keeps each task's XML in FAKE_DIR/tasks and logs its calls to FAKE_DIR/schtasks. /run starts the task's
program and waits for it, unless one that it started before still runs: then it says so, starts nothing and answers 0, as the real
one does. With FAKE_NO_LOGON it answers 0 and starts nothing, as the real one does when nobody is logged in.
An autopilot's task it does not wait for, as the real one waits for none. A task that has been deleted and made anew is another one, and runs beside
what is left of the first. What runs is a stand-in for keep.py, which is only there, as the shared tests run the autopilot themselves; with
FAKE_KEEP it is keep.py. Nothing starts it again after a minute.
What it starts is its caller's child, and ends with the caller's job, which that of the real one doesn't. Where `schtasks __service` runs, that starts it.
With FAKE_STOP_AFTER_QUERY the task is disabled right after a /query, as by a `stop` at that moment. What FAKE_REFUSE names
(/change /query) fails. A call that FAKE_HOLD (a pattern) matches writes FAKE_DIR/reached and waits until there is a FAKE_DIR/go, two
minutes at most."""
import json
import msvcrt
import os
import re
import subprocess
import sys
import time
from html import unescape

A, D = sys.argv[1:], os.environ["FAKE_DIR"]


def locked(path):
    """The file, locked while an instance runs, or None if one does."""
    f = open(path, "w")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def action(xml):
    return [unescape(re.search(f"<{tag}>(.*?)</{tag}>", xml, re.S)[1]) for tag in ("Command", "Arguments")]


# As the real one starts a program: without any input or output, not with an empty one, for which `conhost --headless` starts nothing.
NOTHING = {"startupinfo": subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESTDHANDLES)}
REQUESTS = os.path.join(D, "requests")


def put(path, value):
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(value, f)
    while True:
        try:
            return os.rename(path + ".new", path)
        except PermissionError:  # a virus scanner looks at each new file for a moment
            time.sleep(0.02)


def launch(line, wait):
    """Start a command line without a window (-WindowStyle Hidden would otherwise hide the console the tests are started from), and wait for its end."""
    if os.path.isdir(REQUESTS):
        request = os.path.join(REQUESTS, f"{time.time_ns()}-{os.getpid()}")
        put(request + ".request", {"line": line, "env": dict(os.environ), "cwd": os.getcwd()})
        while wait and not os.path.exists(request + ".done"):
            time.sleep(0.02)
        return
    p = subprocess.Popen(line, creationflags=subprocess.CREATE_NO_WINDOW, **NOTHING)
    if wait:
        p.wait()


if A[0] == "__service":
    os.mkdir(REQUESTS)
    at_work = {}
    while True:
        for name in os.listdir(REQUESTS):
            if name.endswith(".request"):
                path = os.path.join(REQUESTS, name)
                try:
                    asked = json.loads(read(path))
                    os.remove(path)
                except PermissionError:  # as in put(): the next round has it. Without this service nothing would start any more
                    continue
                at_work[path] = subprocess.Popen(asked["line"], env=asked["env"], cwd=asked["cwd"], creationflags=subprocess.CREATE_NO_WINDOW, **NOTHING)
        for path in [path for path, p in at_work.items() if p.poll() is not None]:
            put(path.replace(".request", ".done"), at_work.pop(path).returncode)
        time.sleep(0.02)
if A[0] == "__instance":  # of an autopilot's task, in the background: the file to lock, the program and its arguments
    running = locked(A[1])
    if not running:
        sys.exit()
    if os.environ.get("FAKE_KEEP"):
        sys.exit(subprocess.call(f'"{A[2]}" {A[3]}', **NOTHING))
    top, name = re.fullmatch(r'-X utf8 "?(.*?)/autoteam/system/keep\.py"? "?(.*?)"?', A[3]).groups()
    sys.path.insert(0, top)
    from autoteam.system import windows
    windows.kernel.WaitForSingleObject(windows.kernel.CreateEventW(None, True, False, windows.pilot_event(name)), 0xFFFFFFFF)
    sys.exit()
with open(os.path.join(D, "schtasks"), "a", encoding="utf-8") as f:
    f.write(json.dumps(A) + "\n")
if A[0] in os.environ.get("FAKE_REFUSE", "").split():
    sys.exit("ERROR: Access is denied.")
if os.environ.get("FAKE_HOLD") and re.search(os.environ["FAKE_HOLD"], " ".join(A)):
    open(os.path.join(D, "reached"), "w").close()
    until = time.time() + 120
    while not os.path.exists(os.path.join(D, "go")) and time.time() < until:
        time.sleep(0.1)
os.makedirs(os.path.join(D, "tasks"), exist_ok=True)
task = os.path.join(D, "tasks", A[A.index("/tn") + 1].strip("\\").replace("\\", "_") + ".xml")
if A[0] == "/create":
    with open(A[A.index("/xml") + 1], encoding="utf-16") as f:
        xml = f.read()
    if not os.path.exists(task):
        with open(task + ".since", "w") as f:
            f.write(str(time.time_ns()))
    with open(task, "w", encoding="utf-8") as f:
        f.write(xml)
    sys.exit()
if not os.path.exists(task):
    sys.exit("ERROR: The system cannot find the file specified.")
xml = read(task)
if A[0] == "/delete":
    os.remove(task)
if A[0] == "/query":
    print(xml)
if A[0] == "/change" or A[0] == "/query" and os.environ.get("FAKE_STOP_AFTER_QUERY"):
    with open(task, "w", encoding="utf-8") as f:
        f.write(re.sub(r"(<Settings>.*?<Enabled>)\w+", r"\1" + str("/enable" in A).lower(), xml, flags=re.S))
elif A[0] == "/run" and not os.environ.get("FAKE_NO_LOGON"):
    file = f"{task}.{read(task + '.since')}.running"
    running = locked(file)
    if not running:
        sys.exit(print("INFO: it is currently running.\nSUCCESS: Attempted to run it."))
    program, arguments = action(xml)
    if "auto-team-pilot" in task:
        running.close()
        launch(subprocess.list2cmdline([sys.executable, __file__, "__instance", file, program, arguments]), wait=False)
    else:
        launch(f'"{program}" {arguments}', wait=True)
