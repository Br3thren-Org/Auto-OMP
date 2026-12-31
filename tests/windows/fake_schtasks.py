"""Fake schtasks: keeps each task's XML in FAKE_DIR/tasks and logs its calls to FAKE_DIR/schtasks. /run starts the task's
program and waits for it, unless one that it started before still runs: then it says so, starts nothing and answers 0, as the real
one does. With FAKE_NO_LOGON it answers 0 and starts nothing, as the real one does when nobody is logged in.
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
    with open(task, "w", encoding="utf-8") as f:
        f.write(xml)
    sys.exit()
if not os.path.exists(task):
    sys.exit("ERROR: The system cannot find the file specified.")
with open(task, encoding="utf-8") as f:
    xml = f.read()
if A[0] == "/delete":
    os.remove(task)
if A[0] == "/query":
    print(xml)
if A[0] == "/change" or A[0] == "/query" and os.environ.get("FAKE_STOP_AFTER_QUERY"):
    with open(task, "w", encoding="utf-8") as f:
        f.write(re.sub(r"(<Settings>.*?<Enabled>)\w+", r"\1" + str("/enable" in A).lower(), xml, flags=re.S))
elif A[0] == "/run" and not os.environ.get("FAKE_NO_LOGON"):
    running = open(task + ".running", "w")  # locked while an instance runs
    try:
        msvcrt.locking(running.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit(print("INFO: it is currently running.\nSUCCESS: Attempted to run it."))
    program, arguments = (unescape(re.search(f"<{tag}>(.*?)</{tag}>", xml, re.S)[1]) for tag in ("Command", "Arguments"))
    # No window: -WindowStyle Hidden would otherwise hide the console the tests are started from.
    subprocess.run(f'"{program}" {arguments}', stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
