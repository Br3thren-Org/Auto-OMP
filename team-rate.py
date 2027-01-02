"""Token throughput of a team, read from omp's session files (for rate and the live view: autoteam/status.py and
team-state.py, which import this).

  main([--window S] [--watch] [--short [--part workers|advisors]] <label>=<session dir> ...)   prints it

Every assistant message omp records carries its token usage and completion time, so the rate is
real tokens produced over the window, not a snapshot of the live counters. Each agent's newest
session is read, plus the advisor sessions inside it (__advisor.<name>.jsonl). Tokens per second
(input, output and cached) are kept and shown for each LLM provider (e.g. openscale, openai).
"""
import base64
import glob
import hashlib
import json
import os
import sys
import time
from datetime import datetime

from autoteam.system import clear_screen, shared

TAIL = 4 << 20  # read at most the last 4 MiB of a session file
KEEP = 24 * 3600  # most usage records an on-disk cache entry keeps (for one-shot calls)
MEM_KEEP = 3600  # minimum seconds an in-memory updater retains (never less than its window * 2)
MEM_ROWS = 20000  # most old records an in-memory session keeps beyond the current window
SAVE_EVERY = 5  # seconds between disk cache writes for one session
SIGB = 4096  # bytes hashed at the head, middle and tail to spot a rewritten file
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
    """When a call was, in seconds: omp writes some times as numbers and some as text. None if it does not say."""
    for v in (msg.get("completedAt"), msg.get("timestamp"), line.get("timestamp")):
        if isinstance(v, str):
            try:
                v = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError, OSError):
                continue
        v = num(v) / 1000 if num(v) > 1e11 else num(v)
        if 0 < v < 1e11:
            return v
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
        with open(path, "rb", opener=shared) as f:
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
    mid = max(0, offset // 2 - SIGB // 2)
    h = hashlib.sha1()
    for pos, n in ((0, min(offset, SIGB)), (mid, min(offset - mid, SIGB)),
                   (max(0, offset - SIGB), min(offset, SIGB))):
        f.seek(pos)
        h.update(f.read(n))
        h.update(b"|")
    return h.hexdigest()


def mem_keep(window):
    """How long the long-lived updater keeps parsed records: enough for the window, bounded."""
    return min(KEEP, max(int(window) * 2, MEM_KEEP))


def _cap(rows, since, max_rows):
    """Keep the current window and at most `max_rows` older records for memory."""
    if not max_rows or len(rows) <= max_rows:
        return rows
    newer = [r for r in rows if r[0] >= since]
    older = [r for r in rows if r[0] < since]
    room = max(0, max_rows - len(newer))
    return (older[-room:] if room else []) + newer


def _rows(values):
    out = []
    for r in values if isinstance(values, list) else []:
        if isinstance(r, (list, tuple)) and len(r) == 6:
            t, o, i, cr, cw, prov = r
            if all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (t, o, i, cr, cw)) \
                    and isinstance(prov, str):
                out.append((t, o, i, cr, cw, prov))
    return out


def _state(c, now, keep=KEEP):
    """Normalize a cache entry (in memory or loaded from disk) and drop old records."""
    ino, offset = c.get("ino"), num(c.get("offset"))
    if not isinstance(ino, int) or isinstance(ino, bool) or not isinstance(offset, int) or offset < 0:
        return None
    return {
        "ino": ino,
        "size": num(c.get("size")),
        "mtime_ns": c.get("mtime_ns"),
        "ctime_ns": c.get("ctime_ns"),
        "offset": offset,
        "sig": c.get("sig") if isinstance(c.get("sig"), str) else "",
        "rest": c.get("rest") if isinstance(c.get("rest"), bytes) else b"",
        "rows": [r for r in _rows(c.get("rows")) if r[0] >= now - keep],
        "saved": num(c.get("saved")),
    }


def _advance(c, path, fst, now, keep=KEEP, max_rows=0, since=None):
    """Read what is new in `path`, returning (rows kept, new state, changed)."""
    st = _state(c, now, keep) if isinstance(c, dict) else None
    saved = num(c.get("saved")) if isinstance(c, dict) else 0
    changed = st is not None and len(st["rows"]) != len(_rows(c.get("rows")))
    if st is not None and st["ino"] != fst.st_ino:
        st = None
    if st is not None and (st["size"] == fst.st_size and st["mtime_ns"] == fst.st_mtime_ns
                           and st["ctime_ns"] == fst.st_ctime_ns and st["offset"] == fst.st_size
                           and st["offset"] >= 0):
        rows = _cap(st["rows"], since if since is not None else now - keep, max_rows)
        if len(rows) != len(st["rows"]):
            st = {**st, "rows": rows}
            changed = True
        return rows, st, changed
    if st is not None and st["offset"] > fst.st_size:
        st = None
    if st is not None and st["size"] == fst.st_size and st["offset"] == fst.st_size:
        st = None  # same size but different times: rewritten or touched in place
    fresh = st is None
    rows, offset, rest, sig = ([], 0, b"", "") if fresh else (st["rows"], st["offset"], st["rest"], st["sig"])
    read = b""
    try:
        with open(path, "rb", opener=shared) as f:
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
        rows = [r for r in rows if r[0] >= now - keep]
        return rows, (st or {"rows": rows, "rest": rest, "saved": saved}), changed
    if len(rest) > MAXREST:
        rest = b""
    for raw in lines:
        r = row(raw)
        if r is not None and r[0] >= now - keep:
            rows.append(r)
    kept = [r for r in rows if r[0] >= now - keep]
    changed = changed or bool(read) or len(kept) != len(rows)
    rows = _cap(kept, since if since is not None else now - keep, max_rows)
    state = {"ino": fst.st_ino, "size": fst.st_size, "mtime_ns": fst.st_mtime_ns,
             "ctime_ns": fst.st_ctime_ns, "offset": offset, "sig": sig, "rest": rest,
             "rows": rows, "saved": saved}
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
    stale = c is None or changed or state.get("offset") != c.get("offset") \
        or state.get("mtime_ns") != c.get("mtime_ns") or state.get("ctime_ns") != c.get("ctime_ns")
    if stale and (c is None or now - num(state.get("saved")) >= SAVE_EVERY):
        state["saved"] = now
        _save_cache(path, state)
    return [r for r in rows if r[0] >= since]


def usage_mem(cache, path, since, now, keep=None, max_rows=0):
    """`usage_cached` with the parsed state held in `cache` (a dict) in memory."""
    try:
        fst = os.stat(path)
    except OSError:
        cache.pop(path, None)
        return []
    if fst.st_mtime < since:
        return []
    keep = KEEP if keep is None else max(5, keep)
    c = cache.get(path)
    if isinstance(c, dict):
        c = {**c, "rest": c.get("rest") if isinstance(c.get("rest"), bytes) else b""}
    rows, state, _ = _advance(c, path, fst, now, keep, max_rows, since)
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


def advisors(main_file):
    """The sessions of an agent's advisors, which are in the folder of its own."""
    return sorted(glob.glob(os.path.join(glob.escape(main_file[:-6]), "__advisor.*.jsonl")))


def blank():
    return {"out": 0, "in": 0, "cread": 0, "cwrite": 0, "providers": {}}


def add(acc, o, i, cr, cw, prov):
    acc["out"] += o
    acc["in"] += i
    acc["cread"] += cr
    acc["cwrite"] += cw
    p = acc["providers"].setdefault(prov, {"out": 0, "in": 0, "cread": 0, "cwrite": 0})
    p["out"] += o
    p["in"] += i
    p["cread"] += cr
    p["cwrite"] += cw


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
            for p in advisors(main_file):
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


def llm_parts(acc, window):
    """One segment per LLM provider with that provider's in/out/cached tokens per second."""
    parts = []
    for prov, v in sorted(acc["providers"].items()):
        text = (f"{prov} out {v['out'] / window:.0f}/s · in {human(v['in'] / window)}/s"
                f" · cached {human(v['cread'] / window)}/s · hit {hit_rate(v)}")
        if v["cwrite"]:
            text += f" · cache write {human(v['cwrite'] / window)}/s"
        parts.append(text)
    return parts


def short_line(acc, window, icon, default, extra=""):
    parts = llm_parts(acc, window) or [
        f"{default} out 0/s · in 0/s · cached 0/s · hit -"]
    return f"{icon} " + " | ".join(parts) + extra


def short_workers(acc, agents, window):
    busy = sum(1 for _, o in agents if o)
    return short_line(acc, window, "⚡", "workers", f" · {busy}/{len(agents)} busy")


def short_advisors(acc, window):
    return short_line(acc, window, "👁", "advisors")


def llm_lines(acc, window):
    """The detailed per-LLM provider lines under one workers/advisors row."""
    return [f"    {prov}: in {human(v['in'] / window)}/s · out {v['out'] / window:.0f}/s"
            f" · cached {human(v['cread'] / window)}/s · cache write {human(v['cwrite'] / window)}/s"
            f" · hit {hit_rate(v)}"
            for prov, v in sorted(acc["providers"].items())]


def llm_summary(w, adv, window):
    """Every LLM provider's in/out/cached tokens per second, across workers and advisors."""
    merged = blank()
    for acc in (w, adv):
        for prov, v in acc["providers"].items():
            add(merged, v["out"], v["in"], v["cread"], v["cwrite"], prov)
    return llm_lines(merged, window)


def lines(w, adv, agents, window, short=False, part="all"):
    if short:
        return [short_advisors(adv, window)] if part == "advisors" else [short_workers(w, agents, window)]
    total = w["out"] + adv["out"]
    out = [f"Output tokens/s over the last {window} s, all agents: {total / window:.1f}"]
    for name, acc in (("workers", w), ("advisors", adv)):
        provs = ", ".join(sorted(acc["providers"])) or "-"
        out.append(f"  {name:<8} out {acc['out'] / window:6.1f}/s   in {acc['in'] / window:6.0f} (uncached)"
                   f"   cache read {acc['cread'] / window:7.0f}   cache write {acc['cwrite'] / window:5.0f}"
                   f"   hit {hit_rate(acc):>4}   ({provs})")
        out += llm_lines(acc, window)
    by_llm = llm_summary(w, adv, window)
    if by_llm:
        out.append("  each llm:")
        out += by_llm
    width = max((len(a) for a, _ in agents), default=8)
    for label, o in sorted(agents, key=lambda x: -x[1]):
        bar = "█" * min(40, int(o / window))
        out.append(f"  {label:<{width}} {o / window:6.1f}  {bar}")
    return out


def main(args):
    args = list(args)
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
        while True:
            if sys.stdout.isatty():
                clear_screen()
            now = time.time()
            keep = mem_keep(window)
            w, adv, agents, active = gather(
                pairs, lambda p, s: usage_mem(cache, p, s, now, keep, MEM_ROWS), now, window)
            for p in list(cache):
                if p not in active:
                    del cache[p]
            print("\n".join(lines(w, adv, agents, window, short, part)))
            print()
            print("(every 10 s; Ctrl-C to quit)", flush=True)
            time.sleep(10)
    use_cache = window <= KEEP
    get = (lambda p, s: usage_cached(p, s, now, window)) if use_cache else (lambda p, s: list(usage(p, s)))
    w, adv, agents, _ = gather(pairs, get, now, window)
    print("\n".join(lines(w, adv, agents, window, short, part)))
    return 0
