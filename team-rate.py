#!/usr/bin/env python3
"""Token throughput of a team, read from omp's session files (used by auto-team.sh rate/view).

  team-rate.py [--window S] [--watch] [--short [--part workers|advisors]] <label>=<session dir> ...

Every assistant message omp records carries its token usage and completion time, so the rate is
real tokens produced over the window, not a snapshot of the live counters. Each agent's newest
session is read, plus the advisor sessions inside it (__advisor.<name>.jsonl).
"""
import base64
import glob
import hashlib
import json
import os
import sys
import time
from datetime import datetime

TAIL = 4 << 20  # read at most the last 4 MiB of a session file
KEEP = 24 * 3600  # usage records cached per session (older ones aren't needed for normal windows)
SIGB = 4096  # bytes hashed at each end of the consumed prefix to spot a rewritten file
MAXREST = 8 << 20  # a single torn line bigger than this is dropped rather than held forever
CACHE = os.environ.get("AUTO_OMP_RATE_CACHE") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "auto-omp", "rate")


def num(v):
    """A finite number, or 0 for anything a session file might contain instead."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e18:
        return 0
    return v


def safe(text, limit=40):
    """Untrusted provider text as one printable line (never control characters)."""
    s = "".join(c if c.isprintable() and c not in "\r\n\t" else " " for c in str(text))
    return " ".join(s.split())[:limit] or "?"


def when(msg, line):
    for v in (msg.get("completedAt"), msg.get("timestamp"), line.get("timestamp")):
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) < 1e18:
            return v / 1000 if v > 1e11 else v
        if isinstance(v, str):
            try:
                return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
    return None


def row(raw):
    """One parsed usage record from a JSONL line, or None."""
    if b'"usage"' not in raw:
        return None
    try:
        line = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(line, dict):
        return None
    msg = line.get("message") if isinstance(line.get("message"), dict) else line
    u = msg.get("usage")
    if not isinstance(u, dict):
        return None
    t = when(msg, line)
    if t is None:
        return None
    prov = msg.get("provider")
    return (t, num(u.get("output")), num(u.get("input")), num(u.get("cacheRead")),
            num(u.get("cacheWrite")), safe(prov) if prov else "?")


def _midline(f, start):
    """Does a read starting at `start` begin in the middle of the previous line?"""
    if start <= 0:
        return False
    f.seek(start - 1)
    return f.read(1) != b"\n"


def usage(path, since):
    """Yield (time, output, uncached input, cache read, cache write, provider) for messages after `since`."""
    try:
        with open(path, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            if os.path.getmtime(path) < since:
                return
            start = max(0, size - TAIL)
            partial = _midline(f, start)
            f.seek(start)
            data = f.read()
    except OSError:
        return
    lines = data.split(b"\n")
    if partial and lines:
        lines = lines[1:]
    for raw in lines:
        r = row(raw)
        if r is not None and r[0] >= since:
            yield r


def _sig(f, offset):
    """Fingerprint the prefix already consumed: append-only growth keeps it, a rewrite changes it."""
    if offset <= 0:
        return ""
    h = hashlib.sha1()
    for pos, n in ((0, min(offset, SIGB)), (max(0, offset - SIGB), min(offset, SIGB))):
        f.seek(pos)
        h.update(f.read(n))
        h.update(b"|")
    return h.hexdigest()


def _rows(values):
    out = []
    for r in values if isinstance(values, list) else []:
        if isinstance(r, (list, tuple)) and len(r) == 6:
            t, o, i, cr, cw, prov = r
            if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (t, o, i, cr, cw)) \
                    and isinstance(prov, str):
                out.append((t, o, i, cr, cw, prov))
    return out


def _state(c, now):
    """Normalize a cache entry (in memory or loaded from disk) and drop old records."""
    st = {
        "ino": c.get("ino"),
        "size": num(c.get("size")),
        "mtime_ns": c.get("mtime_ns"),
        "offset": num(c.get("offset")),
        "sig": c.get("sig") if isinstance(c.get("sig"), str) else "",
        "rest": c.get("rest") if isinstance(c.get("rest"), bytes) else b"",
        "rows": _rows(c.get("rows")),
    }
    if not isinstance(st["ino"], int) or not isinstance(st["offset"], int) or st["offset"] < 0:
        return None
    kept = [r for r in st["rows"] if r[0] >= now - KEEP]
    st["rows"] = kept
    return st


def _advance(c, path, fst, now):
    """Read what is new in `path`, returning (rows in the cache window now, new state, changed)."""
    st = _state(c, now) if isinstance(c, dict) else None
    changed = st is not None and len(st["rows"]) != len(c.get("rows") or [])
    if st is not None and st["ino"] != fst.st_ino:
        st = None
    if st is not None and (st["size"] == fst.st_size and st["mtime_ns"] == fst.st_mtime_ns
                           and st["offset"] == fst.st_size and st["offset"] >= 0):
        return [r for r in st["rows"] if r[0] >= now - KEEP], st, changed
    if st is not None and st["offset"] > fst.st_size:
        st = None
    fresh = st is None
    rows, offset, rest, sig = ([], 0, b"", "") if fresh else (st["rows"], st["offset"], st["rest"], st["sig"])
    read = b""
    try:
        with open(path, "rb") as f:
            if not fresh and _sig(f, offset) != sig:
                fresh = True
                rows, offset, rest, sig = [], 0, b"", ""
            if fresh:
                start = max(0, fst.st_size - TAIL)
                partial = _midline(f, start)
                f.seek(start)
                read = f.read()
                offset = start + len(read)
                lines = read.split(b"\n")
                rest = lines.pop() if lines else b""
                if partial and lines:
                    lines = lines[1:]
            else:
                f.seek(offset)
                read = f.read()
                offset += len(read)
                data = rest + read
                lines = data.split(b"\n")
                rest = lines.pop() if lines else b""
            sig = _sig(f, offset)
    except OSError:
        return [r for r in rows if r[0] >= now - KEEP], (st or {"rows": rows, "rest": rest}), changed
    if len(rest) > MAXREST:
        rest = b""
    cutoff = now - KEEP
    for raw in lines:
        r = row(raw)
        if r is not None and r[0] >= cutoff:
            rows.append(r)
    kept = [r for r in rows if r[0] >= cutoff]
    changed = changed or bool(read) or len(kept) != len(rows)
    rows = kept
    state = {"ino": fst.st_ino, "size": fst.st_size, "mtime_ns": fst.st_mtime_ns,
             "offset": offset, "sig": sig, "rest": rest, "rows": rows}
    return rows, state, changed


def _cache_path(path):
    return os.path.join(CACHE, hashlib.sha1(os.path.realpath(path).encode()).hexdigest() + ".json")


def _load_cache(path):
    try:
        with open(_cache_path(path)) as f:
            c = json.load(f)
        if not isinstance(c, dict):
            return None
        rest = c.get("rest")
        c["rest"] = base64.b64decode(rest) if isinstance(rest, str) else b""
        return c
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _save_cache(path, state):
    tmp = None
    try:
        os.makedirs(CACHE, exist_ok=True)
        tmp = f"{_cache_path(path)}.{os.getpid()}.tmp"
        data = {**state, "rest": base64.b64encode(state["rest"]).decode()}
        with open(tmp, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, _cache_path(path))
        tmp = None
    except (OSError, TypeError, ValueError):
        pass
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def usage_cached(path, since, now, window, c=None):
    """`usage`, reusing what an earlier status refresh already parsed from this session."""
    try:
        fst = os.stat(path)
    except OSError:
        return []
    if fst.st_mtime < since:
        return []
    if c is None:
        c = _load_cache(path)
    rows, state, changed = _advance(c, path, fst, now)
    if c is None or changed or state.get("offset") != c.get("offset") or state.get("mtime_ns") != c.get("mtime_ns"):
        _save_cache(path, state)
    return [r for r in rows if r[0] >= since]


def usage_mem(cache, path, since, now):
    """`usage_cached` with the parsed state held in `cache` (a dict) in memory."""
    try:
        fst = os.stat(path)
    except OSError:
        cache.pop(path, None)
        return []
    if fst.st_mtime < since:
        return []
    c = cache.get(path)
    if isinstance(c, dict):
        c = {**c, "rest": c.get("rest") if isinstance(c.get("rest"), bytes) else b""}
    rows, state, _ = _advance(c, path, fst, now)
    cache[path] = state
    return [r for r in rows if r[0] >= since]


def human(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else f"{n:.0f}"


def _mtime(f):
    try:
        return os.path.getmtime(f)
    except OSError:
        return 0


def newest(d):
    files = [f for f in glob.glob(os.path.join(glob.escape(str(d)), "*.jsonl")) if os.path.isfile(f)]
    return max(files, key=_mtime) if files else None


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


def gather(pairs, get, now, window):
    """Aggregate workers and advisors from `pairs` (label, session dir) using `get(path, since)`.

    Returns (workers, advisors, [(label, output)], active files)."""
    since = now - window
    kinds = {"workers": blank(), "advisors": blank()}
    own, side, counts, active = {}, [], {}, []
    for label, d in pairs:
        main_file = newest(d)
        recs = get(main_file, since) if main_file else []
        own[label] = recs
        if main_file:
            active.append(main_file)
        for rec in recs:
            counts[rec[5]] = counts.get(rec[5], 0) + 1
        if main_file:
            for p in sorted(glob.glob(os.path.join(glob.escape(main_file[:-6]), "__advisor.*.jsonl"))):
                active.append(p)
                side += get(p, since)
    mine = max(counts, key=counts.get) if counts else None
    agents = []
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
    return kinds["workers"], kinds["advisors"], agents, active


def short_workers(acc, agents, window):
    busy = sum(1 for _, o in agents if o)
    names = "/".join(sorted(acc["providers"])) or "workers"
    return (f"⚡ {names} out {acc['out'] / window:.0f}/s · in {human(acc['in'] / window)}/s"
            f" · cache {human(acc['cread'] / window)}/s · hit {hit_rate(acc)} · {busy}/{len(agents)} busy")


def short_advisors(acc, window):
    names = "/".join(sorted(acc["providers"])) or "advisors"
    return (f"👁 {names} out {acc['out'] / window:.0f}/s · in {human(acc['in'] / window)}/s"
            f" · cache {human(acc['cread'] / window)}/s · hit {hit_rate(acc)}")


def lines(w, adv, agents, window, short=False, part="all"):
    if short:
        return [short_advisors(adv, window)] if part == "advisors" else [short_workers(w, agents, window)]
    total = w["out"] + adv["out"]
    out = [f"Output tokens/s over the last {window} s, all agents: {total / window:.1f}"]
    for name, acc in (("workers", w), ("advisors", adv)):
        provs = ", ".join(f"{p} {o / window:.1f}" for p, o in sorted(acc["providers"].items())) or "-"
        out.append(f"  {name:<8} out {acc['out'] / window:6.1f}/s   in {acc['in'] / window:6.0f} (uncached)"
                   f"   cache read {acc['cread'] / window:7.0f}   cache write {acc['cwrite'] / window:5.0f}"
                   f"   hit {hit_rate(acc):>4}   ({provs})")
    width = max((len(a) for a, _ in agents), default=8)
    for label, o in sorted(agents, key=lambda x: -x[1]):
        bar = "█" * min(40, int(o / window))
        out.append(f"  {label:<{width}} {o / window:6.1f}  {bar}")
    return out


def main():
    args = sys.argv[1:]
    window, short, part, watch = 60, False, "all", False
    while args and args[0].startswith("--"):
        a = args.pop(0)
        if a == "--short":
            short = True
        elif a == "--watch":
            watch = True
        elif a == "--part":
            if not args:
                sys.exit("team-rate.py: --part needs workers or advisors")
            part = args.pop(0)
        elif a == "--window":
            if not args:
                sys.exit("team-rate.py: --window needs seconds")
            try:
                window = max(5, int(args.pop(0)))
            except ValueError:
                sys.exit("team-rate.py: --window needs seconds")
        else:
            sys.exit(f"team-rate.py: unknown option {a}")
    pairs = []
    for spec in args:
        label, _, d = spec.partition("=")
        pairs.append((label, d))
    now = time.time()
    if watch:
        cache = {}
        try:
            while True:
                if sys.stdout.isatty():
                    print("\033[H\033[2J", end="", flush=True)
                now = time.time()
                w, adv, agents, active = gather(
                    pairs, lambda p, s: usage_mem(cache, p, s, now), now, window)
                for p in list(cache):
                    if p not in active:
                        del cache[p]
                print("\n".join(lines(w, adv, agents, window, short, part)))
                print()
                print("(every 10 s; Ctrl-C to quit)", flush=True)
                time.sleep(10)
        except KeyboardInterrupt:
            return 0
    use_cache = window <= KEEP
    get = (lambda p, s: usage_cached(p, s, now, window)) if use_cache else (lambda p, s: list(usage(p, s)))
    w, adv, agents, _ = gather(pairs, get, now, window)
    print("\n".join(lines(w, adv, agents, window, short, part)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, BrokenPipeError):
        pass
