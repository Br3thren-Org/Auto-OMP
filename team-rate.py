#!/usr/bin/env python3
"""Token throughput of a team, read from omp's session files (used by auto-team.sh rate/view).

  team-rate.py [--window S] [--short] <label>=<session dir> ...

Every assistant message omp records carries its token usage and completion time, so the rate is
real tokens produced over the window, not a snapshot of the live counters. Each agent's newest
session is read, plus the advisor sessions inside it (__advisor.<name>.jsonl).
"""
import glob
import json
import os
import sys
import time
from datetime import datetime

TAIL = 4 << 20  # read at most the last 4 MiB of a session file


def when(msg, line):
    for v in (msg.get("completedAt"), msg.get("timestamp"), line.get("timestamp")):
        if isinstance(v, (int, float)):
            return v / 1000 if v > 1e11 else v
        if isinstance(v, str):
            try:
                return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
    return None


def usage(path, since):
    """Yield (time, output, uncached input, cache read, cache write, provider) for messages after `since`."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if os.path.getmtime(path) < since:
                return
            f.seek(max(0, size - TAIL))
            data = f.read()
    except OSError:
        return
    for raw in data.splitlines():
        if b'"usage"' not in raw:
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        msg = line.get("message") if isinstance(line.get("message"), dict) else line
        u = msg.get("usage")
        if not isinstance(u, dict):
            continue
        t = when(msg, line)
        if t is None or t < since:
            continue
        yield (t, u.get("output") or 0, u.get("input") or 0, u.get("cacheRead") or 0,
               u.get("cacheWrite") or 0, msg.get("provider") or "?")


def human(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else f"{n:.0f}"


def newest(d):
    files = sorted(glob.glob(os.path.join(d, "*.jsonl")), key=os.path.getmtime)
    return files[-1] if files else None


def main():
    args = sys.argv[1:]
    window, short = 60, False
    while args and args[0].startswith("--"):
        a = args.pop(0)
        if a == "--short":
            short = True
        elif a == "--window":
            window = max(5, int(args.pop(0)))
    now = time.time()
    since = now - window
    agents = []
    total = {"out": 0, "in": 0, "cread": 0, "cwrite": 0}
    by_kind = {"workers": 0, "advisors": 0}
    providers = {}
    for spec in args:
        label, _, d = spec.partition("=")
        main_file = newest(d)
        out = 0
        if main_file:
            files = [(main_file, "workers")]
            files += [(p, "advisors") for p in glob.glob(os.path.join(main_file[:-6], "__advisor.*.jsonl"))]
            for path, kind in files:
                for _, o, i, cr, cw, prov in usage(path, since):
                    total["out"] += o
                    total["in"] += i
                    total["cread"] += cr
                    total["cwrite"] += cw
                    by_kind[kind] += o
                    providers[prov] = providers.get(prov, 0) + o
                    if kind == "workers":
                        out += o
        agents.append((label, out))
    rate = total["out"] / window
    prompt = total["in"] + total["cread"] + total["cwrite"]
    hit = f"{100 * total['cread'] / prompt:.0f}%" if prompt else "-"
    if short:
        busy = sum(1 for _, o in agents if o)
        print(f"⚡ out {rate:.0f}/s · in {human(total['in'] / window)}/s · cache {human(total['cread'] / window)}/s"
              f" · hit {hit} · {busy}/{len(agents)} busy")
        return
    print(f"Output tokens/s over the last {window} s, all agents: {rate:.1f}")
    print(f"  workers {by_kind['workers'] / window:.1f}   advisors {by_kind['advisors'] / window:.1f}")
    print(f"  tokens/s: in {total['in'] / window:.0f} (uncached)   cache read {total['cread'] / window:.0f}"
          f"   cache write {total['cwrite'] / window:.0f}   out {rate:.1f}   cache hit rate {hit}")
    if providers:
        print("  by provider: " + "   ".join(f"{p} {o / window:.1f}" for p, o in sorted(providers.items())))
    width = max((len(a) for a, _ in agents), default=8)
    for label, o in sorted(agents, key=lambda x: -x[1]):
        bar = "█" * min(40, int(o / window))
        print(f"  {label:<{width}} {o / window:6.1f}  {bar}")


if __name__ == "__main__":
    main()
