"""Four agents that commit, submit, tell and read their inbox at once: stress.py [rounds]. A program that hangs is shown with
all that runs beside it."""
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from harness import LEAD, Env, bash, item  # noqa: E402

ROUNDS, AGENTS = int((sys.argv[1:] or ["200"])[0]), 4
ROUND = ('git switch -q -c team/$1 main && echo $1 >$1 && git add $1 && git commit -qm $1 && "$0" submit $1 x && "$0" tell $2 hi && "$0" inbox')
SHOW = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'git|bash|python|T.exe|sh.exe' } | "
        "ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.CommandLine)\" }")
wrong = []


def agent(e, n):
    for i in range(ROUNDS):
        p = subprocess.Popen([bash(), "-c", ROUND, e.T, f"c1-{n}{i:03}", f"c{(n + 1) % AGENTS}"], cwd=f"{e.repo}-c{n}", env=e.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        try:
            out = p.communicate(timeout=60)[0]
        except subprocess.TimeoutExpired:
            wrong.append(f"agent {n}, round {i} hangs:\n" + subprocess.run(["powershell", "-NoProfile", "-Command", SHOW], capture_output=True, text=True).stdout)
            return
        if p.returncode:
            wrong.append(f"agent {n}, round {i}: status {p.returncode}\n{out}")


with Env(FAKE_OMP_IDLE="1") as env:
    env.git_repo([item(1, "core")])
    roster = LEAD + "".join(f"c{n} | builder | * | Coder\n" for n in range(AGENTS))
    env.team("start", env.repo, "Build it", "@" + env.write("roster", roster), AUTO_TEAM_PREFLIGHT="0")
    env.team("stop", env.repo)
    began = time.time()
    agents = [threading.Thread(target=agent, args=(env, n)) for n in range(AGENTS)]
    for a in agents:
        a.start()
    for a in agents:
        a.join()
    queued = len(os.listdir(f"{env.repo}/.git/auto-team/ready"))
    print("\n".join(wrong) or f"{ROUNDS * AGENTS} rounds in {time.time() - began:.0f} s, {queued} items queued, nothing wrong", flush=True)
sys.exit(bool(wrong) or queued != ROUNDS * AGENTS)
