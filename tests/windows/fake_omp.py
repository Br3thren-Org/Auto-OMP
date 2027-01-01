"""Fake omp: no network, no model. `models find <text> --json` lists those of FAKE_OMP_MODELS that contain the text, or fails
if that is "offline". Otherwise it logs its arguments to FAKE_DIR/calls, its processes to FAKE_DIR/pids (each as its number and when it began), what psmux set for
its pane to FAKE_DIR/pane, the reminder card it got to FAKE_DIR/cards, all of that for the shared tests to FAKE_DIR/started, and
what the commands in FAKE_OMP_RUN (a JSON list) gave to FAKE_DIR/ran. The line !<name> typed to it is an agent's command: it runs
FAKE_DIR/<name> in bash and puts what that said, and its status, into <name>.said. It writes a session file as omp does, logs each line typed to it to FAKE_DIR/typed, and does what
FAKE_OMP_DO says: stay (the default), refused (stay, but each call fails with a refused key), complete, quit (the goal still
active) or crash. As `omp __omp_worker_daemon` it is omp's daemon: it writes FAKE_DIR/daemon, and ends when that is deleted."""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time

import omp_session  # copied beside this file

REFUSED = '401 {"type":"error","error":{"type":"authentication_error","message":"Invalid API key."}}'
A, D = sys.argv[1:], os.environ["FAKE_DIR"]
if A[:1] == ["models"]:
    known = os.environ.get("FAKE_OMP_MODELS", "fake/default").split()
    if known == ["offline"]:
        sys.exit("no network")
    print(json.dumps({"models": [{"selector": m} for m in known if A[2].lower() in m.lower()]}))
    sys.exit()


if A[:1] == ["__omp_worker_daemon"]:
    with open(os.path.join(D, "daemon"), "w", encoding="utf-8") as f:
        f.write(str(os.getppid()))
    while os.path.exists(os.path.join(D, "daemon")):
        time.sleep(0.2)
    sys.exit()


def log(name, value):
    with open(os.path.join(D, name), "a", encoding="utf-8") as f:
        f.write(json.dumps(value) + "\n")


def process(pid):
    """A process's number and when it began, as autoteam/system/windows.py's created() has it."""
    kernel, times = ctypes.WinDLL("kernel32"), (ctypes.c_uint64 * 4)()
    kernel.OpenProcess.restype = ctypes.c_void_p
    h = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))  # QUERY_LIMITED_INFORMATION
    kernel.GetProcessTimes(h, *(ctypes.byref(times, 8 * n) for n in range(4)))
    kernel.CloseHandle(h)
    return pid, times[0]


log("pids", [process(os.getpid()), process(os.getppid())])
log("pane", {k: v for k, v in os.environ.items() if k in ("TMUX", "TMUX_PANE", "PSMUX_SESSION", "PSMUX_TARGET_SESSION")})
card, every, text = os.environ.get("OMP_REMIND_CARD"), os.environ.get("OMP_REMIND_EVERY"), None
if card:
    with open(card, encoding="utf-8", newline="") as f:
        text = f.read()
    log("cards", {"every": every, "card": text})
log("started", {"dir": os.path.basename(os.getcwd()), "pid": process(os.getppid()), "argv": A, "every": every, "card": text})
for command in json.loads(os.environ.get("FAKE_OMP_RUN", "[]")):
    r = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    log("ran", {"command": command, "code": r.returncode, "out": r.stdout, "err": r.stderr})
log("calls", A)
do = os.environ.get("FAKE_OMP_DO", "stay")
if do == "crash":
    sys.exit(3)
folder = omp_session.session_dir(os.getcwd())
os.makedirs(folder, exist_ok=True)
old = omp_session.sessions(os.getcwd()) if "--continue" in A else []
session = old[0] if old else os.path.join(folder, f"{time.time_ns()}.jsonl")


def rec(**record):
    with open(session, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, separators=(",", ":")) + "\n")


def goal(status):
    rec(type="mode_change", mode="goal", data={"goal": {"id": "g", "status": status}})


def answer(text):
    rec(type="message", message={"role": "user", "content": text})
    end = {"stopReason": "error", "errorMessage": REFUSED} if do == "refused" else {"stopReason": "stop"}
    rec(type="message", message={"role": "assistant", "content": [], "completedAt": int(time.time() * 1000), **end})


if old:
    goal("paused")  # as omp does when it was stopped and continues
else:
    rec(type="session", cwd=os.getcwd(), terminal=sys.stdin.isatty() and sys.stdout.isatty())
    goal("active")
    answer(A[A.index("--goal") + 1] if "--goal" in A else "")
if do == "complete":
    goal("complete")
if do not in ("stay", "refused"):
    sys.exit()
print("fake omp at work", flush=True)
for line in sys.stdin:
    if line.startswith("!"):
        script = os.path.join(D, line[1:].strip())
        r = subprocess.run([shutil.which("bash"), script], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        with open(script + ".new", "wb") as f:
            f.write(r.stdout + f"= {r.returncode}\n".encode())
        os.replace(script + ".new", script + ".said")
        continue
    if line.strip() == "/goal resume":
        goal("active")
    answer(line.strip())
    log("typed", line.rstrip("\r\n"))
