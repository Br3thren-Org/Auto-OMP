#!/usr/bin/env python3
"""Repeatable before/after benchmark against a FAKE provider (no network, no charges).

  tests/bench.py [--scripts DIR] [--trials N] [--auth-minutes M] [team auth ui]

--scripts points at the checkout to measure, e.g. `git worktree add /tmp/base <rev>`.
  team  a 4-agent team lands 4 items, one rejected once: wall time, launches, calls, restart gaps
  auth  one run whose key is refused: calls made in M minutes (default 6), and whether it's reported
  ui    CPU used to keep the view's state current for 15 agents with 2 MB sessions, and the
        updater's steady-state process starts (traced separately with strace when available)
"""
import argparse
import datetime
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, ROSTER, Env  # noqa: E402

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 5)]


def team(scripts, _):
    with Env(scripts, FAKE_OMP_REJECT="c1-002") as e:
        e.git_repo(ITEMS)
        t0 = time.time()
        e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
        runs = ["omp-app", "omp-app-coder1", "omp-app-coder2", "omp-app-keeper"]
        log = os.path.join(e.repo, ".git/auto-team/log")
        e.until(lambda: len(re.findall(r" landed ", e.read(log))) == 4, 900, "4 landings")
        landed = time.time() - t0
        e.until(lambda: all(os.path.exists(f"{e.runs}/{r}.done") for r in runs), 900, "the team to finish")
        wall, gaps, launches = time.time() - t0, [], 0
        for r in runs:
            ended = None
            for l in e.read(e.runs, r + ".log").splitlines():
                m = re.match(r"\[(.*?)\] (starting|resuming|omp exited)", l)
                if not m:
                    continue
                t = datetime.datetime.fromisoformat(m[1]).timestamp()
                if m[2] == "omp exited":
                    ended = t
                else:
                    launches += 1
                    if ended:
                        gaps.append(t - ended)
                    ended = None
        c = e.calls()
        done = e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout.count("- [x]")
        return {"items landed s": round(landed, 1), "team finished s": round(wall, 1), "items DONE": done, "launches": launches,
                "restart gap s (median)": statistics.median(gaps) if gaps else None, "fake calls": len(c),
                "first call s": round(float(c[0][0]) - t0, 1)}


def auth(scripts, minutes):
    with Env(scripts, AUTO_OMP_IDLE_MINUTES="1") as e:
        e.git_repo()
        e.write("models", "")
        # The default model is the one that fails, so old and new scripts take the same path.
        wrapper = e.write("omp", '#!/bin/bash\n[[ $1 == models ]] || set -- "$@" --model fake/auth\nexec "%s/fakes/omp" "$@"\n' % os.path.dirname(os.path.abspath(__file__)))
        os.chmod(wrapper, 0o755)
        t0 = time.time()
        e.omp("start", e.repo, "Build it", AUTO_OMP_BIN=wrapper)
        seen = None
        while time.time() - t0 < minutes * 60:
            if seen is None and "Invalid API key" in e.omp("status", e.repo, check=False).stdout:
                seen = round(time.time() - t0)
            time.sleep(5)
        return {"minutes": minutes, "refused calls": len(e.calls()), "status shows the cause after s": seen}


def execs(path, secs):
    """Successful execve calls traced from the updater, per second (None without a trace)."""
    try:
        with open(path, errors="replace") as f:
            n = sum(1 for l in f if "execve(" in l and l.rstrip().endswith("= 0"))
    except OSError:
        return None
    return round(n / secs, 1)


def trace_count(path):
    """Successful execve calls traced from the updater so far."""
    try:
        with open(path, errors="replace") as f:
            return sum(1 for l in f if "execve(" in l and l.rstrip().endswith("= 0"))
    except OSError:
        return 0


def execs(path, secs):
    """Successful execve calls traced from the updater, per second (None without a trace)."""
    try:
        with open(path, errors="replace") as f:
            n = sum(1 for l in f if "execve(" in l and l.rstrip().endswith("= 0"))
    except OSError:
        return None
    return round(n / secs, 1)


def ui(scripts, _, n=15, secs=45):
    with Env(scripts) as e:
        e.git_repo(ITEMS)
        roster = "lead | integrator | * | x\n" + "".join(f"a{i} | builder | * | x\n" for i in range(1, n))
        e.team("start", e.repo, "Build it", "@" + e.write("roster", roster), FAKE_OMP_IDLE="1")
        now = time.time()
        for i in range(n):
            d = os.path.join(e.home, ".omp/agent/sessions/-app" + (f"-a{i}" if i else ""))
            os.makedirs(d, exist_ok=True)
            with open(f"{d}/{int(now)}_x.jsonl", "w") as f:
                for k in range(1000):
                    f.write(json.dumps({"type": "message", "message": {"role": "assistant", "provider": "fake", "model": "m", "stopReason": "toolUse",
                            "content": [{"type": "toolCall", "name": "bash", "arguments": {"i": "Running tests", "command": "x" * 1500}}],
                            "usage": {"input": 10, "output": 10, "cacheRead": 10}, "completedAt": int((now - 1000 + k) * 1000)}}, separators=(",", ":")) + "\n")
        v = "auto-team-view-app"
        cmd = [os.path.join(scripts, "auto-team.sh"), "__names", e.repo, v]

        def view_server():
            e.tmux(v, "new-session", "-d", "-s", "view", "sleep", "999")
            for i in range(1, n):  # the tiles the updater labels
                e.tmux(v, "split-window", "-d", "-t", "view:0", "sleep", "999")
                e.tmux(v, "select-layout", "-t", "view:0", "tiled")

        view_server()
        p = subprocess.Popen(cmd, env=e.env, cwd=e.repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        forks = lambda: int(re.search(r"^processes (\d+)", open("/proc/stat").read(), re.M)[1])
        f0 = forks()
        time.sleep(secs)
        assert p.poll() is None, "the updater died"
        f1 = forks()
        e.tmux(v, "kill-server")  # the updater ends with its view, so its children are reaped and counted
        _, _, ru = os.wait4(p.pid, 0)
        cpu = ru.ru_utime + ru.ru_stime
        # Trace the updater apart from the CPU run, after it has settled, so neither distorts the other.
        spawn = None
        trace = os.path.join(e.tmp, "execve.trace") if shutil.which("strace") else None
        if trace:
            view_server()
            run = [shutil.which("strace"), "-f", "--seccomp-bpf", "-e", "trace=execve", "-o", trace] + cmd
            p = subprocess.Popen(run, env=e.env, cwd=e.repo, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.2)
            if p.poll() is not None:  # this host doesn't allow ptrace: no trace
                trace = None
            else:
                time.sleep(4)  # first snapshot and one-time renames
                n0 = trace_count(trace)
                spawn_secs = 15
                time.sleep(spawn_secs)
                n1 = trace_count(trace)
                if p.poll() is None:
                    e.tmux(v, "kill-server", check=False)
                    os.wait4(p.pid, 0)
                    spawn = round((n1 - n0) / spawn_secs, 1)
        return {"agents": n, "updater CPU % of one core": round(100 * cpu / secs, 1),
                "processes started per s (updater)": spawn,
                "processes started per s (whole machine)": round((f1 - f0) / secs, 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scripts", default=ROOT)
    ap.add_argument("--trials", type=int, default=1)
    ap.add_argument("--auth-minutes", type=float, default=6)
    ap.add_argument("which", nargs="*", default=["team", "auth", "ui"])
    a = ap.parse_args()
    print(f"fake provider; scripts: {a.scripts}")
    for w in a.which:
        for t in range(a.trials):
            print(f"{w} #{t + 1}: {json.dumps(globals()[w](os.path.abspath(a.scripts), a.auth_minutes))}", flush=True)


if __name__ == "__main__":
    main()
