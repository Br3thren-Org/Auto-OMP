#!/usr/bin/env python3
"""Token throughput of a team, read from omp's session files (used by auto-team.sh rate/view).

  team-rate.py [--window S] [--short [--part workers|advisors]] <label>=<session dir> ...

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


def blank():
    return {"out": 0, "in": 0, "cread": 0, "cwrite": 0, "providers": {}}


def add(acc, o, i, cr, cw, prov):
    acc["out"] += o
    acc["in"] += i
    acc["cread"] += cr
    acc["cwrite"] += cw
    acc["providers"][prov] = acc["providers"].get(prov, 0) + o


def hit_rate(acc):
    prompt = acc["in"] + acc["cread"] + acc["cwrite"]
    return f"{100 * acc['cread'] / prompt:.0f}%" if prompt else "-"


def main():
    args = sys.argv[1:]
    window, short, part = 60, False, "all"
    while args and args[0].startswith("--"):
        a = args.pop(0)
        if a == "--short":
            short = True
        elif a == "--part":
            part = args.pop(0)
        elif a == "--window":
            window = max(5, int(args.pop(0)))
    now = time.time()
    since = now - window
    agents = []
    # Workers and advisors are counted apart, so one doesn't skew the other's cache hit rate (an
    # advisor sends the agent's whole context, often to a different provider). An advisor call is
    # one in an __advisor.*.jsonl session, or one in an agent's own session that went to another
    # provider than the team's workers use (the inline steerer). The workers' provider is the one
    # most of the team's own-session calls went to.
    kinds = {"workers": blank(), "advisors": blank()}
    own, side, counts = {}, [], {}
    for spec in args:
        label, _, d = spec.partition("=")
        main_file = newest(d)
        own[label] = list(usage(main_file, since)) if main_file else []
        for rec in own[label]:
            counts[rec[5]] = counts.get(rec[5], 0) + 1
        if main_file:
            for p in glob.glob(os.path.join(main_file[:-6], "__advisor.*.jsonl")):
                side += list(usage(p, since))
    mine = max(counts, key=counts.get) if counts else None
    for label, recs in own.items():
        out = 0
        for _, o, i, cr, cw, prov in recs:
            kind = "workers" if prov == mine else "advisors"
            add(kinds[kind], o, i, cr, cw, prov)
            if kind == "workers":
                out += o
        agents.append((label, out))
    for _, o, i, cr, cw, prov in side:
        add(kinds["advisors"], o, i, cr, cw, prov)
    w, adv = kinds["workers"], kinds["advisors"]
    if short:
        if part == "advisors":
            names = "/".join(sorted(adv["providers"])) or "advisors"
            print(f"👁 {names} out {adv['out'] / window:.0f}/s · in {human(adv['in'] / window)}/s"
                  f" · cache {human(adv['cread'] / window)}/s · hit {hit_rate(adv)}")
        else:
            busy = sum(1 for _, o in agents if o)
            names = "/".join(sorted(w["providers"])) or "workers"
            print(f"⚡ {names} out {w['out'] / window:.0f}/s · in {human(w['in'] / window)}/s"
                  f" · cache {human(w['cread'] / window)}/s · hit {hit_rate(w)} · {busy}/{len(agents)} busy")
        return
    total = w["out"] + adv["out"]
    print(f"Output tokens/s over the last {window} s, all agents: {total / window:.1f}")
    for name, acc in (("workers", w), ("advisors", adv)):
        provs = ", ".join(f"{p} {o / window:.1f}" for p, o in sorted(acc["providers"].items())) or "-"
        print(f"  {name:<8} out {acc['out'] / window:6.1f}/s   in {acc['in'] / window:6.0f} (uncached)"
              f"   cache read {acc['cread'] / window:7.0f}   cache write {acc['cwrite'] / window:5.0f}"
              f"   hit {hit_rate(acc):>4}   ({provs})")
    width = max((len(a) for a, _ in agents), default=8)
    for label, o in sorted(agents, key=lambda x: -x[1]):
        bar = "█" * min(40, int(o / window))
        print(f"  {label:<{width}} {o / window:6.1f}  {bar}")


if __name__ == "__main__":
    main()
