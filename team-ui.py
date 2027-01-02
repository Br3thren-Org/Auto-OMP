#!/usr/bin/env python3
"""Operator overview of a team of coding agents (a curses view of a JSON snapshot).

  team-ui.py <state.json> <auto-team.sh> <repo> <view-server-name>
  team-ui.py --once [--width N] [--height N] <state.json>

The snapshot is written atomically by another process; this program only displays it and runs
operator actions as argv lists through auto-team.sh. It never computes workflow state, parses
panes or calls tmux. Every string in the snapshot is untrusted and is sanitized before display.

The system panel under the agents is the one thing it measures itself: the host's CPU, memory,
GPUs, disk, network and busiest processes, read through team-sys.py while the panel is on.
"""
import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata

try:
    import curses
except ImportError:  # Python for Windows has none of its own. --once works without
    curses = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from autoteam.system import AT, CURSES_RESIZES, PROGRAM, tmux  # noqa: E402

PANEL = os.path.exists("/proc/stat")  # whether there are statistics of the host to show
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
STALE_S = 15
SYS_S = 2.0     # seconds between readings of the host's statistics
SYS_FIRST = 0.4  # seconds from the reading that starts the clock to the first one shown
PROC_W, SIDE_GAP, SIDE_MIN = 52, 3, 76      # the process list's columns, the gap, and the least the meters need beside it
GRID_ROWS, GRID_GAP = 8, 3                  # rows the thread cells aim to fill, and the gap between their columns
SPARK = "▁▂▃▄▅▆▇█"
LABEL = {"wait": "waiting", "blocked": "BLOCKED", "failed": "FAILED"}
STATE_STYLE = {"build": "ok", "review": "ok", "gate": "ok", "busy": "ok", "advise": "ok",
               "retrying": "warn", "blocked": "bad", "failed": "bad"}
STAGE_STYLE = {"blocked": "bad", "stopped": "bad", "finished": "ok", "waiting": "dim"}
HEAD = {"name": "agent", "state": "state", "item": "item", "since": "for", "model": "model",
        "mshort": "model", "route": "route", "doing": "doing"}


# ---- text safety and width -------------------------------------------------------------------

@functools.lru_cache(maxsize=4096)
def _clean(s):
    out = []
    for ch in s:
        if ch in "\t\n\r\v\f\x85\u2028\u2029":
            out.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn") or "\ufe00" <= ch <= "\ufe0f":
            continue
        else:
            out.append(ch)
    return "".join(out)


def clean(v):
    """Printable, single-line text from any untrusted value."""
    if v is None:
        return ""
    return _clean(v if isinstance(v, str) else str(v))


def cw(ch):
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


@functools.lru_cache(maxsize=4096)
def _dw(s):
    return sum(cw(c) for c in s)


def dw(s):
    return _dw(s)


@functools.lru_cache(maxsize=4096)
def cut(s, w):
    n = 0
    for i, ch in enumerate(s):
        n += cw(ch)
        if n > w:
            return s[:i]
    return s


def fit(s, w):
    if w <= 0:
        return ""
    return s if dw(s) <= w else cut(s, w - 1) + "…"


@functools.lru_cache(maxsize=4096)
def pad(s, w):
    return s + " " * max(0, w - dw(s))


def wrap(s, w):
    lines, cur = [], ""
    for word in s.split(" "):
        while dw(word) > w:
            if cur:
                lines.append(cur)
                cur = ""
            head = cut(word, w) or word[:1]
            lines.append(head)
            word = word[len(head):]
        if cur and dw(cur) + 1 + dw(word) > w:
            lines.append(cur)
            cur = word
        else:
            cur = word if not cur else cur + " " + word
    lines.append(cur)
    return [x for x in lines if x] or [""]


def rowfit(row, w):
    out, used = [], 0
    for text, style in row:
        room = w - used
        if room <= 0:
            break
        if dw(text) > room:
            text = fit(text, room) if room > 1 else cut(text, room)
        out.append((text, style))
        used += dw(text)
    return out


def human(n):
    if not isinstance(n, (int, float)) or isinstance(n, bool):
        return "?"
    for div, suf in ((1e9, "G"), (1e6, "M"), (1e3, "k")):
        if n >= div:
            return "%.1f%s" % (n / div, suf)
    return str(int(n))


def dur(sec):
    sec = max(0, int(sec))
    if sec < 60:
        return "%ds" % sec
    if sec < 3600:
        return "%dm" % (sec // 60)
    if sec < 86400:
        return "%dh%02dm" % (sec // 3600, sec % 3600 // 60)
    return "%dd%02dh" % (sec // 86400, sec % 86400 // 3600)


def isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def get(d, k, default=None):
    v = d.get(k) if isinstance(d, dict) else None
    return default if v is None else v


def agents_of(st):
    a = get(st, "agents", [])
    return [x for x in a if isinstance(x, dict) and isinstance(x.get("id"), str)] if isinstance(a, list) else []


def time_sig(st, now):
    """The parts of the snapshot that change as the clock ticks, at display resolution."""
    if not isinstance(st, dict):
        return ()
    vals = [st.get("team_started")] + [a.get("since") for a in agents_of(st)]
    written = st.get("written")
    stale = int(now - written) if isnum(written) and now - written > STALE_S else None
    return tuple(dur(now - x) if isnum(x) else "" for x in vals) + (stale,)


def content_of(st):
    """The snapshot without the liveness stamp the updater rewrites every few seconds."""
    if not isinstance(st, dict):
        return st
    return {k: v for k, v in st.items() if k != "written"}


def can_of(a):
    c = get(a, "can", [])
    return {x for x in c if isinstance(x, str)} if isinstance(c, list) else set()


# ---- rendering -------------------------------------------------------------------------------

def header_rows(st, now):
    rows = []
    name = clean(get(st, "name") or os.path.basename(str(get(st, "repo", ""))) or "team")
    stage = clean(get(st, "stage", "")).upper()
    r = [(name, "title")]
    if stage:
        r += [("  ", ""), (stage, STAGE_STYLE.get(str(get(st, "stage")), "hi"))]
    if isnum(st.get("team_started")):
        r.append(("  up " + dur(now - st["team_started"]), ""))
    if isnum(st.get("cycle")):
        r.append(("  cycle %d" % st["cycle"], ""))
    if st.get("autopilot") is not None:
        r.append(("  autopilot " + ("on" if st["autopilot"] else "off"), "dim"))
    rows.append((0, r))

    if isnum(st.get("written")) and now - st["written"] > STALE_S:
        al = [("STALE: no update for %ds" % (now - st["written"]), "bad")]
    elif isinstance(st.get("alert"), dict):
        a = st["alert"]
        who = clean(a.get("name") or a.get("agent") or "?")
        t = "! %s: %s" % (who, clean(a.get("text")))
        if a.get("action"):
            t += " — " + clean(a["action"])
        al = [(t, "bad")]
    else:
        al = [("no errors", "dim")]
    rows.append((1, al))

    c = get(st, "counts", None)
    if isinstance(c, dict):
        w = []
        for k, lab in (("running", "running"), ("waiting", "waiting"), ("blocked", "BLOCKED"),
                       ("failed", "FAILED"), ("stopped", "stopped")):
            if isnum(c.get(k)):
                w.append(("%d %s" % (c[k], lab), "bad" if k in ("blocked", "failed") and c[k] else ""))
                w.append((" ", ""))
        if w:
            rows.append((2, [("workers ", "dim")] + w[:-1]))

    t = get(st, "tasks", None)
    if isinstance(t, dict):
        p = []
        if isnum(t.get("done")) and isnum(t.get("total")):
            p.append("%d/%d done" % (t["done"], t["total"]))
        if isnum(t.get("claimed")):
            p.append("%d in progress" % t["claimed"])
        if isnum(t.get("queued")):
            q = "%d queued" % t["queued"]
            if isnum(t.get("reviewed")):
                q += " (%d reviewed)" % t["reviewed"]
            p.append(q)
        if isnum(t.get("blocked")):
            p.append("%d blocked" % t["blocked"])
        if p:
            rows.append((3, [("tasks ", "dim"), (" · ".join(p), "")]))

    b = get(st, "batch", None)
    if isinstance(b, dict):
        r = [("batch ", "dim"), ("%s items" % clean(b.get("items", "?")), "")]
        if isnum(b.get("age_min")):
            r.append((" · %d/%s min" % (b["age_min"], clean(b.get("cap_min", "?"))), ""))
            if isnum(b.get("cap_min")) and b["age_min"] > b["cap_min"]:
                r.append(("  OVER CAP", "bad"))
        rows.append((4, r))

    k = get(st, "tokens", None)
    if isinstance(k, dict):
        ge = ">=" if k.get("partial") else ""
        t = "tokens (current sessions) in %s%s out %s%s cache %s%s" % (
            ge, human(k.get("input")), ge, human(k.get("output")), ge, human(k.get("cacheRead")))
        if isnum(k.get("cost")):
            t += " · est. $%.2f" % k["cost"]
        r = [(t, "")]
        if isnum(k.get("requests")):
            r.append((" · %d req" % k["requests"], "dim"))
        if isnum(k.get("errors")):
            r.append((" · %d err" % k["errors"], "bad" if k["errors"] else "dim"))
        rows.append((5, r))
    return rows


def cells_of(a, now):
    state = str(get(a, "state", "?"))
    label = LABEL.get(state, clean(state)[:8] or "?")
    model = clean(a.get("model")) or "-"
    since = a.get("since")
    prob = clean(a.get("problem"))
    doing = clean(a.get("doing"))
    return {
        "name": clean(a.get("name") or a.get("id")), "state": label, "_state": state,
        "item": clean(a.get("item")) or "-",
        "since": dur(now - since) if isnum(since) else "-",
        "model": model, "mshort": model.rsplit("/", 1)[-1] or model,
        "route": "/".join(x for x in (clean(a.get("kind")), clean(a.get("tier"))) if x) or "-",
        "doing": (prob or doing) if state in ("blocked", "failed", "retrying") else (doing or prob),
    }


CFGS = [(1, 1, 1, 1, 1), (0, 1, 1, 1, 1), (0, 0, 1, 1, 1), (0, 0, 0, 1, 1), (0, 0, 0, 0, 1), (0, 0, 0, 0, 0)]


def columns(width, cells):
    def mx(k):
        return max([dw(c[k]) for c in cells] + [dw(HEAD[k])])
    for route, since, prov, doing, item in CFGS:
        cols = [("name", min(mx("name"), 12 if width >= 60 else 8)), ("state", 8)]
        if item:
            cols.append(("item", min(mx("item"), 10)))
        if since:
            cols.append(("since", min(mx("since"), 6)))
        mk = "model" if prov else "mshort"
        cols.append((mk, min(mx(mk), 30)))
        if route:
            cols.append(("route", min(mx("route"), 18)))
        used = 2 + sum(w + 1 for _, w in cols) - 1
        if doing and used + 11 <= width:
            return cols + [("doing", width - used - 1)]
        if not doing and used <= width:
            return cols
    mw = min(mx("mshort"), max(0, width - 2 - 3 - 1 - 8 - 1))
    if mw >= 4:
        return [("name", min(mx("name"), width - 2 - 1 - 8 - 1 - mw)), ("state", 8), ("mshort", mw)]
    return [("name", max(1, width - 2 - 9)), ("state", 8)]


def table_row(cols, cells, sel, aid):
    base = "sel" if sel else ""
    r = [("> " if sel else "  ", "sel@" + aid if sel else "row@" + aid)]
    for i, (k, w) in enumerate(cols):
        text = fit(cells[k], w)
        if i < len(cols) - 1:
            text = pad(text, w) + " "
        style = base or (STATE_STYLE.get(cells["_state"], "dim") if k == "state" else "")
        if k == "state" and not sel and cells["_state"] in ("done", "off", "wait"):
            style = "dim"
        r.append((text, style))
    return r


def window(n, vis, idx):
    if n <= vis:
        return 0, n
    if vis <= 2:
        top = min(idx, n - vis)
        return top, top + vis
    win = vis - 2
    top = max(0, min(idx - win // 2, n - win))
    if top == 0:
        return 0, vis - 1
    if top + win >= n:
        return n - (vis - 1), n
    return top, top + win


def detail_rows(a, width):
    m = clean(a.get("model")) or "-"
    r = [("model " + m, "")]
    tier = clean(a.get("tier"))
    if tier:
        r.append((" · tier " + tier, ""))
    if a.get("route_reason"):
        r.append((" (%s)" % clean(a["route_reason"]), "dim"))
    if a.get("fallback"):
        r.append(("  FALLBACK", "warn"))
    rows = [[(clean(a.get("name") or a.get("id")) + ": ", "title")] + r]
    s = "requests %s · errors %s · tokens in %s out %s · restarts %s" % (
        human(a.get("requests")), human(a.get("errors")), human(a.get("tokens_in")),
        human(a.get("tokens_out")), human(a.get("restarts")))
    if isnum(a.get("cost")):
        s += " · est. $%.2f" % a["cost"]
    rows.append([(s, "")])
    prob = clean(a.get("problem"))
    txt, style = ("problem: " + prob, "bad") if prob else ("doing: " + clean(a.get("doing")), "")
    if prob or a.get("doing"):
        rows += [[(x, style)] for x in wrap(txt, width)[:3]]
    return rows


def hbytes(n):
    """A byte count in binary units and at most three digits: 0, 512B, 1.5M, 125G."""
    if not isnum(n) or n != n or n < 0:
        return "?"
    if n < 1:
        return "0"
    for unit in "BKMGT":
        if n < 1000 or unit == "T":
            return ("%d%s" if n >= 100 or unit == "B" else "%.1f%s") % (min(n, 1e9), unit)
        n /= 1024.0


def pair(used, total):
    a, b = hbytes(used), hbytes(total)
    return (a[:-1] if a[-1] == b[-1] and a[-1].isalpha() else a) + "/" + b


def pct_of(v, total=100.0):
    """`v` as a share of `total` in percent, 0 to 100, or None when either is not a usable number."""
    if not isnum(v) or not isnum(total) or v != v or total != total or total <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * v / total))


def whole(v):
    return "%d" % round(v) if isnum(v) and abs(v) < 1e7 else "?"


def level(p):
    """The style for a share of capacity: it warns from 75% and is bad from 90%."""
    return "dim" if p is None else "bad" if p >= 90 else "warn" if p >= 75 else "ok"


def meter(label, value, p, bw, tail):
    """One "name value bar notes" row of the system panel, with a bar `bw` columns wide."""
    style = level(p)
    row = [(pad(label, 5), "dim"), (pad(value, 10) + " ", style)]
    if bw:
        n = int(round((p or 0) * bw / 100.0))
        row += [("█" * n, style), ("░" * (bw - n) + "  ", "dim")]
    return row + [(" · ".join(t for t in tail if t), "")]


def agent_of(cwd, repo, ags):
    """The agent whose checkout a directory is in: the repo is the integrator's, <repo>-<id> a worker's."""
    if not isinstance(cwd, str) or not isinstance(repo, str) or not repo.rstrip("/"):
        return "-"
    repo = repo.rstrip("/")
    if cwd == repo or cwd.startswith(repo + "/"):
        aid = "tester"
    elif cwd.startswith(repo + "-"):
        aid = cwd[len(repo) + 1:].split("/", 1)[0]
    else:
        return "-"
    return next((clean(a.get("name") or aid) for a in ags if a["id"] == aid), "-")


def cpu_heat(cpu):
    """The CPU's temperature and that of its parts: "46°C", "ccd 38° 34°" (or "cores 48-61°" for many)."""
    t, parts, part = get(cpu, "temp", None), get(cpu, "parts", []), clean(get(cpu, "part", ""))
    parts = [x for x in parts if isnum(x)] if isinstance(parts, list) else []
    if not parts:
        sub = ""
    elif len(parts) <= 4:
        sub = "%s %s" % (part, " ".join(whole(x) + "°" for x in parts))
    else:
        sub = "%ss %s-%s°" % (part, whole(min(parts)), whole(max(parts)))
    return [whole(t) + "°C" if isnum(t) else "", sub.strip()]


def sys_meters(si, bw):
    """The system panel's meters, as (what, row) in display order: the CPU, the strip with a bar for each
    of its threads, memory, each GPU and the disk. Empty before the first rates."""
    cpu = get(si, "cpu", None)
    p = pct_of(get(cpu, "pct", None))
    if p is None:
        return []
    cores, load = get(cpu, "cores", []), get(cpu, "load", [])
    cores = [pct_of(c) or 0.0 for c in cores] if isinstance(cores, list) else []
    load = load if isinstance(load, list) and load and all(isnum(x) and abs(x) < 1e7 for x in load) else []
    out = [("cpu", meter("cpu", "%d%%" % round(p), p, bw, ["load " + " ".join("%.1f" % x for x in load[:3]) if load else "",
                                                           "%d cores" % len(cores) if cores else ""] + cpu_heat(cpu)))]
    if cores:
        out.append(("thr", [(pad("thr", 5), "dim"), ("".join(SPARK[min(7, int(c / 12.5))] for c in cores), "")]))

    m = get(si, "mem", None)
    p = pct_of(get(m, "used", None), get(m, "total", None))
    if p is not None:
        swap = pct_of(get(m, "swap_used", None), get(m, "swap_total", None))
        out.append(("mem", meter("mem", pair(m["used"], m["total"]), p, bw, [
            "avail " + hbytes(m["avail"]) if isnum(m.get("avail")) else "",
            "swap " + pair(m["swap_used"], m["swap_total"]) if swap is not None else ""])))

    gpus = get(si, "gpus", [])
    gpus = [g for g in gpus if isinstance(g, dict)] if isinstance(gpus, list) else []
    for i, g in enumerate(gpus):
        p = pct_of(g.get("util"))
        out.append(("gpu", meter("gpu%d" % i if len(gpus) > 1 else "gpu", "n/a" if p is None else "%d%%" % round(p), p, bw, [
            clean(g.get("name")) or clean(g.get("kind")) or "gpu",
            "vram " + pair(g["mem_used"], g["mem_total"]) if pct_of(g.get("mem_used"), g.get("mem_total")) is not None else "",
            whole(g["temp"]) + "°C" if isnum(g.get("temp")) else ""])))

    d, n = get(si, "disk", None), get(si, "net", None)
    net = "net ↓%s/s ↑%s/s" % (hbytes(n["rx"]), hbytes(n["tx"])) if isnum(get(n, "rx", None)) and isnum(get(n, "tx", None)) else ""
    p = pct_of(get(d, "used", None), get(d, "total", None))
    if p is not None:
        out.append(("disk", meter("disk", pair(d["used"], d["total"]), p, bw, [clean(d.get("path")), net])))
    elif net:
        out.append(("net", [(pad("net", 5), "dim"), (net[4:], "")]))
    return out


def shed(meters, room):
    """The meters that fit in `room` rows: the thread strip goes first, then the last ones."""
    if len(meters) > room:
        meters = [m for m in meters if m[0] != "thr"]
    return meters[:max(0, room)]


def thread_grid(cpu, width, rows):
    """A cell for each CPU thread (its number, a bar, its load and, where the host reports one, its
    core's temperature), numbered down each column, in at most `rows` rows of `width` columns.
    Empty when the cells would not fit: the one-row strip serves then."""
    cores, temps = get(cpu, "cores", []), get(cpu, "thread_temps", [])
    cores = [pct_of(c) or 0.0 for c in cores] if isinstance(cores, list) else []
    if not cores or rows < 1:
        return []
    temps = temps if isinstance(temps, list) and len(temps) == len(cores) and any(isnum(t) for t in temps) else []
    cols = -(-len(cores) // rows)
    rows = -(-len(cores) // cols)
    iw = len(str(len(cores) - 1))
    bar = min(20, (width + GRID_GAP) // cols - GRID_GAP - iw - 6 - (4 if temps else 0))
    if bar < 3:
        return []
    out = []
    for r in range(rows):
        row = []
        for i in range(r, len(cores), rows):
            n = int(round(cores[i] * bar / 100.0))
            row += [("%*d " % (iw, i), "dim"), ("█" * n, level(cores[i])), ("░" * (bar - n) + " ", "dim"),
                    ("%3d%%" % round(cores[i]), level(cores[i]))]
            if temps:
                row.append((" %2s°" % whole(temps[i]) if isnum(temps[i]) else "    ", "dim"))
            row.append((" " * GRID_GAP, ""))
        out.append(row[:-1])
    return out


def sys_panel(si, width, room, sort, repo, ags):
    """The system panel in at most `room` rows: the busiest processes on the left and, to their right,
    the meters over a cell for each thread. A terminal too narrow for both has the meters above the
    processes. Empty before the first rates."""
    cpu = get(si, "cpu", None)
    if pct_of(get(cpu, "pct", None)) is None:
        return []
    side = width - PROC_W - SIDE_GAP
    procs = sys_procs(si, room, sort, repo, ags, PROC_W)
    if side < SIDE_MIN or not procs:
        stack = [m for _, m in shed(sys_meters(si, 20 if width >= 100 else 10 if width >= 60 else 0), room)]
        return stack + sys_procs(si, room - len(stack), sort, repo, ags)
    meters = sys_meters(si, 20 if side >= 84 else 10)
    bars = [m for m in meters if m[0] != "thr"]
    # As tall as the process list, or tall enough for the thread cells to have GRID_ROWS rows.
    height = min(room, max(len(procs), len(bars) + GRID_ROWS))
    grid = thread_grid(cpu, side, height - len(bars))
    right = [m for _, m in shed(bars if grid else meters, height)] + grid
    out = []
    for i in range(max(len(procs), len(right))):
        row = list(procs[i]) if i < len(procs) else []
        if i < len(right):
            row += [(" " * (PROC_W + SIDE_GAP - sum(dw(t) for t, _ in row)), "")] + rowfit(right[i], side)
        out.append(row)
    return out


def sys_procs(si, room, sort, repo, ags, width=0):
    """The busiest processes in at most `room` rows, heading included. With a `width`, names are cut to
    keep every row inside it."""
    key = "mem" if sort == "mem" else "cpu"
    procs = get(get(si, "procs", None), key, [])
    procs = [x for x in procs if isinstance(x, dict)][:max(0, room - 1)] if isinstance(procs, list) else []
    if not procs:
        return []
    who = [agent_of(x.get("cwd"), repo, ags) for x in procs]
    aw = min(12, max([dw(w) for w in who] + [5]))
    rows = [[("%7s " % "pid", "dim"), ("%5s " % "cpu%", "hi" if key == "cpu" else "dim"),
             ("%6s  " % "mem", "hi" if key == "mem" else "dim"), (pad("agent", aw) + " name", "dim")]]
    for x, w in zip(procs, who):
        rows.append([("%7s %5s %6s  " % (clean(x.get("pid"))[:7], whole(x.get("cpu")), hbytes(x.get("rss"))), ""),
                     (pad(fit(w, aw), aw) + " ", "dim" if w == "-" else "hi"), (clean(x.get("name")), "")])
    return [rowfit(r, width) for r in rows] if width else rows


def footer_row(a, width, mode):
    name = clean(a.get("name") or a.get("id")) if a else "?"
    if mode.startswith("confirm"):
        verb = "retry" if mode.endswith("retry") else "cancel"
        full = "%s %s? its claim and branch are kept. y/n" % (verb, name) if verb == "cancel" else "retry %s? y/n" % name
        for t in (full, "%s %s? y/n" % (verb, name), "%s? y/n" % verb, "y/n"):
            if dw(t) <= width:
                return [(t, "warn")]
        return [(fit(full, width), "warn")]
    can = can_of(a) if a else set()
    items = [("↑↓ select", 3), ("Enter open", 2), ("l logs", 4)]
    if "cancel" in can:
        items.append(("c cancel", 1))
    if "retry" in can:
        items.append(("r retry", 1))
    items += [("g grid", 5), *[("s system", 6)] * PANEL, ("? help", 0), ("q detach", 0)]
    while len(items) > 1 and dw("  ".join(t for t, _ in items)) > width:
        worst = max(range(len(items)), key=lambda i: (items[i][1], -i))
        del items[worst]
    return [("  ".join(t for t, _ in items), "dim")]


HELP = [
    ("Keys", "title"),
    ("↑↓ j k  select    Home End  first/last    PgUp PgDn  page", ""),
    ("Enter   open the agent's window      l  its logs      g  grid", ""),
    ("c       cancel the agent (asks y/n)  r  retry it (asks y/n)", ""),
    *[("s       system panel on/off          m  its processes by memory or CPU", "")] * PANEL,
    ("Ctrl-L  redraw    ? or h  this help    q  detach", ""),
    ("tmux", "title"),
    ("Ctrl-a o  back to this overview", ""),
    ("Ctrl-a ?  this help", ""),
    ("Ctrl-a + -  more or fewer tiles in the grid    Ctrl-a t  type how many (1-32)", ""),
    ("Ctrl-a n p  the grid's next or previous page", ""),
    ("Ctrl-a d  detach (agents keep running)", ""),
    ("In an agent window keys go to the agent; Ctrl-b d there only drops the mirror", ""),
    ("States", "title"),
    ("build review gate  working on the batch      busy advise  working", ""),
    ("waiting  no work for it right now            done off  finished/stopped", ""),
    ("retrying  API error, trying again", "warn"),
    ("BLOCKED  needs you: read the problem text", "bad"),
    ("FAILED  gave up: retry or cancel it", "bad"),
]


def help_rows(width, height):
    rows = []
    for t, s in HELP:
        rows += [[(x, s)] for x in wrap(t, width)]
    rows = rows[:max(0, height - 1)]
    return rows + [[]] * (height - 1 - len(rows)) + [[("press any key to close", "dim")]]


def render(state, width, height, sel, now, message="", mode="list", sysinfo=None, sort="cpu"):
    if width < 1 or height < 1:
        return []
    if mode == "help":
        rows = help_rows(width, height)
        return [rowfit(r, width) for r in rows[:height]]
    st = state if isinstance(state, dict) else None
    ags = agents_of(st) if st is not None else []
    ids = [a["id"] for a in ags]
    idx = ids.index(sel) if sel in ids else 0
    cur = ags[idx] if ags else None
    foot = footer_row(cur, width, mode)
    msg = [[(clean(message), "warn")]] if message and height >= 3 else []
    avail = height - 1 - len(msg)
    if st is None:
        body = [[("waiting for the first update...", "dim")]][:avail]
    else:
        hdr = header_rows(st, now)
        want = len(ags) + 1 if ags else 1
        k = min(len(hdr), max(1, avail - min(want, 4)))
        keep = sorted(sorted(hdr, key=lambda x: x[0])[:k], key=lambda x: x[0])
        body = [r for _, r in keep]
        rem = avail - len(body)
        det = detail_rows(cur, width) if cur and height >= 20 else []
        d = min(len(det), max(0, rem - min(want, 6)))
        th = min(want, rem - d)
        trows = []
        if not ags:
            trows = [[("no agents yet", "dim")]][:th]
        elif th > 0:
            cells = [cells_of(a, now) for a in ags]
            cols = columns(width, cells)
            vis = th
            if th >= 3:
                vis = th - 1
                trows.append([("  " + " ".join(pad(fit(HEAD[k], w), w) for k, w in cols), "dim")])
            top, end = window(len(ags), vis, idx)
            if top > 0:
                trows.append([("  ↑%d more" % top, "dim")])
            for i in range(top, end):
                trows.append(table_row(cols, cells[i], i == idx, ags[i]["id"]))
            if end < len(ags):
                trows.append([("  ↓%d more" % (len(ags) - end), "dim")])
        body += trows + det[:d]
        if sysinfo is not None and avail - len(body) >= 3:      # only rows the agents leave free
            panel = sys_panel(sysinfo, width, avail - len(body) - 1, sort, get(st, "repo", ""), ags)
            body += [[]] + panel if panel else []
    out = [rowfit(r, width) for r in body[:avail]]
    out += [[]] * (avail - len(out))
    out += [rowfit(r, width) for r in msg] + [rowfit(foot, width)]
    return out[:height]


def plain(rows):
    return "\n".join("".join(t for t, _ in r).rstrip() for r in rows)


# ---- snapshot and actions ----------------------------------------------------------------------

def load(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def stamp(path):
    try:
        s = os.stat(path)
        return (s.st_mtime_ns, s.st_ino, s.st_size)
    except OSError:
        return None


def make_sampler(repo):
    """(the host statistics reader, None), or (None, why) where there are none to read."""
    if not PANEL:
        return None, "no system statistics on this host (it has no /proc)"
    try:
        spec = importlib.util.spec_from_file_location(
            "team_sys", os.path.join(os.path.dirname(os.path.abspath(__file__)), "team-sys.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.Sampler(repo), None
    except Exception as ex:
        return None, "no system statistics: %s" % clean("%s: %s" % (type(ex).__name__, ex))


class UI:
    def __init__(self, path, auto_team, repo, view):
        self.path, self.auto_team, self.repo, self.view = path, auto_team, repo, view
        self.state, self.stamp = None, "unset"
        self.sel, self.last_idx = None, 0
        self.mode, self.pending, self.message = "list", None, ""
        self.proc = self.out = self.verb = None
        self.started = 0.0
        self.gen = 0
        self.sampler, self.sys_why = make_sampler(repo)
        self.sys_on, self.sysinfo, self.sort = True, None, "cpu"
        self.sys_at, self.sys_gen, self.sys_shown = None, 0, False

    def sys_tick(self, mono):
        """Read the host's statistics every SYS_S seconds while the panel is on.

        Rates need two readings, so the first only starts the clock. The second follows SYS_FIRST
        later: the panel must be there soon after it is asked for, or s looks like it did nothing."""
        if not self.sys_on or self.sampler is None:
            return
        first = self.sys_at is None
        if not first and mono - self.sys_at < (SYS_S if self.sys_shown else SYS_FIRST):
            return
        self.sys_at = mono
        try:
            si = self.sampler.sample()
        except Exception as ex:
            si, self.message = None, "system statistics: %s" % clean("%s: %s" % (type(ex).__name__, ex))
        if not first:
            self.sysinfo, self.sys_shown = si, True
            self.sys_gen += 1

    def agents(self):
        return agents_of(self.state) if self.state else []

    def refresh(self):
        s = stamp(self.path)
        if s == self.stamp:
            return
        self.stamp = s
        new = load(self.path) if s else None
        if new is None and self.state is not None and s:
            return  # torn or corrupt write: keep showing the last good snapshot
        old = content_of(self.state)
        self.state = new
        if content_of(new) != old:
            self.gen += 1
        ids = [a["id"] for a in self.agents()]
        if ids and self.sel not in ids:
            self.sel = ids[min(self.last_idx, len(ids) - 1)]
        elif not ids:
            self.sel = None

    def current(self):
        for a in self.agents():
            if a["id"] == self.sel:
                return a
        return None

    def move(self, delta=None, to=None):
        ids = [a["id"] for a in self.agents()]
        if not ids:
            return
        i = ids.index(self.sel) if self.sel in ids else 0
        i = to if to is not None else i + delta
        i = max(0, min(len(ids) - 1, i))
        self.sel, self.last_idx = ids[i], i

    def start(self, argv, verb):
        self.poll()     # the last action may have ended since the loop last looked: don't refuse a key for it
        if self.proc is not None:
            self.message = "busy: %s is still running" % self.verb
            return
        try:
            self.out = tempfile.TemporaryFile()
            self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=self.out,
                                         stderr=subprocess.STDOUT)
        except OSError as e:
            self.proc = None
            self.message = "%s failed: %s" % (verb, clean(e.strerror or e))
            return
        self.verb, self.started = verb, time.time()
        self.message = "%s..." % verb

    def poll(self):
        if self.proc is None:
            return
        rc = self.proc.poll()
        if rc is None:
            if time.time() - self.started > 60:
                self.proc.kill()
            return
        self.out.seek(0)
        text = self.out.read(65536).decode("utf-8", "replace")
        self.out.close()
        last = next((clean(x).strip() for x in reversed(text.splitlines()) if clean(x).strip()), "")
        self.message = ("%s failed (exit %d)%s" % (self.verb, rc, ": " + last if last else "")) if rc \
            else (last or "%s: ok" % self.verb)
        self.proc = self.out = None

    def show(self, window):
        """Go to a window of the view that is already open, without starting auto-team.sh (which reads
        the whole roster first). False if there is no such window yet: building it is the script's work."""
        try:
            return tmux(self.view, "select-window", "-t", AT + window, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=2).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def ui_action(self, what):
        a = self.current()
        if not a and what != "detach":
            return
        argv = [*PROGRAM[:-1], self.auto_team, "__ui", self.repo, self.view, what]
        if a:
            if not ID_RE.match(a["id"]):
                self.message = "refusing action: bad agent id"
                return
            argv.append(a["id"])
        name = str(a.get("name") or "") if a else ""
        window = {"grid": "grid", "open": name, "logs": "logs-" + name}.get(what)
        if window and (what == "grid" or ID_RE.match(name)) and self.show(window):
            self.message = ""
            return
        self.start(argv, what)

    def ask(self, what):
        a = self.current()
        if a is None:
            return
        if what not in can_of(a):
            self.message = "%s cannot be %s now" % (clean(a.get("name") or a["id"]), "cancelled" if what == "cancel" else "retried")
            return
        if not ID_RE.match(a["id"]):
            self.message = "refusing action: bad agent id"
            return
        self.pending, self.mode, self.message = (what, a["id"]), "confirm" if what == "cancel" else "confirm:retry", ""

    def answer(self, ch):
        what, aid = self.pending
        self.pending, self.mode = None, "list"
        if ch != "y":
            self.message = "not sent"
            return
        a = self.current()
        if a is None or a["id"] != aid or what not in can_of(a):
            self.message = "state changed: %s no longer possible for %s, not run" % (what, aid)
            return
        self.start([*PROGRAM[:-1], self.auto_team, what, self.repo, aid], what)

    def key(self, k, h):
        if self.mode.startswith("confirm"):
            if k != curses.KEY_RESIZE:
                self.answer(chr(k).lower() if 0 <= k < 256 else "")
            return
        if self.mode == "help":
            if k != curses.KEY_RESIZE:
                self.mode = "list"
            return
        ch = chr(k).lower() if 0 <= k < 256 else ""   # Caps Lock must not turn every key off
        if k == curses.KEY_UP or ch == "k":
            self.move(-1)
        elif k == curses.KEY_DOWN or ch == "j":
            self.move(1)
        elif k == curses.KEY_HOME:
            self.move(to=0)
        elif k == curses.KEY_END:
            self.move(to=10 ** 9)
        elif k == curses.KEY_PPAGE:
            self.move(-max(1, h // 2))
        elif k == curses.KEY_NPAGE:
            self.move(max(1, h // 2))
        elif k in (10, 13, curses.KEY_ENTER):
            self.ui_action("open")
        elif ch == "l":
            self.ui_action("logs")
        elif ch == "g":
            self.ui_action("grid")
        elif ch == "c":
            self.ask("cancel")
        elif ch == "r":
            self.ask("retry")
        elif ch == "s":
            if self.sampler is None:
                self.message = self.sys_why or "no system statistics on this host"
            else:
                self.sys_on = not self.sys_on
                self.sysinfo, self.sys_at, self.sys_shown = None, None, False
                self.sys_gen += 1
                self.message = "" if self.sys_on else "system statistics hidden: s shows them again"
        elif ch == "m":
            self.sort = "mem" if self.sort == "cpu" else "cpu"
        elif ch in ("?", "h"):
            self.mode = "help"
        elif ch == "q":
            self.ui_action("detach")

    def click(self, rows, y):
        if 0 <= y < len(rows) and rows[y] and "@" in rows[y][0][1]:
            aid = rows[y][0][1].split("@", 1)[1]
            ids = [a["id"] for a in self.agents()]
            if aid in ids:
                self.sel, self.last_idx = aid, ids.index(aid)

    def read_key(self, scr):
        """The next key, -1 for a timeout, or None when the terminal has gone away."""
        try:
            return scr.getch()
        except OSError:
            return None
        except curses.error:
            return -1

    def run(self, scr):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        scr.keypad(True)
        attrs = styles()
        try:
            curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED)
        except curses.error:
            pass
        sig, rows, force, typed = None, [], False, []
        while True:
            # See an action end soon after it does, and take the panel's second reading on time.
            scr.timeout(50 if self.proc is not None else 100 if self.sys_on and self.sampler and not self.sys_shown else 500)
            try:
                self.refresh()
                self.poll()
                self.sys_tick(time.monotonic())
            except Exception as ex:  # never let one bad update end the long-lived view
                self.message = "error: %s" % clean("%s: %s" % (type(ex).__name__, ex))
            try:
                h, w = scr.getmaxyx()
            except OSError:
                break
            now = time.time()
            s = (self.gen, h, w, self.sel, self.message, self.mode, force, time_sig(self.state, now),
                 self.sys_gen, self.sort)
            if s != sig:
                sig, force = s, False
                try:
                    rows = render(self.state, w, h, self.sel, now, self.message, self.mode, self.sysinfo, self.sort)
                except Exception as ex:
                    rows = [[(clean("render error: %s: %s" % (type(ex).__name__, ex)), "bad")]]
                try:
                    scr.erase()
                    for y, row in enumerate(rows[:h]):
                        x = 0
                        for text, style in (rowfit(row, w - 1) if y == h - 1 else row):
                            try:
                                scr.addstr(y, x, text, attrs.get(style.split("@")[0], 0))
                            except curses.error:
                                pass
                            x += dw(text)
                    scr.noutrefresh()
                    curses.doupdate()
                except OSError:
                    break
                except curses.error:
                    pass
            k = typed.pop(0) if typed else self.read_key(scr)
            if k is None:
                break
            if k == -1:
                continue
            if k == curses.KEY_RESIZE and not CURSES_RESIZES:
                scr.timeout(20)     # PDCurses forgets what was typed meanwhile: a click on Help changes the size too
                while (more := self.read_key(scr)) not in (-1, None):
                    typed += [more] * (more != curses.KEY_RESIZE)
                curses.resize_term(0, 0)
            if k == 12:
                scr.clearok(True)
                force = True
            elif k == curses.KEY_MOUSE:
                try:
                    self.click(rows, curses.getmouse()[2])
                except curses.error:
                    pass
            else:
                try:
                    self.key(k, h)
                except Exception as ex:
                    self.message = "error: %s" % clean("%s: %s" % (type(ex).__name__, ex))


def styles():
    a = {"title": curses.A_BOLD, "dim": curses.A_DIM, "sel": curses.A_REVERSE, "bad": curses.A_BOLD,
         "warn": curses.A_BOLD, "ok": 0, "hi": curses.A_BOLD}
    try:
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            for i, (name, fg) in enumerate((("bad", curses.COLOR_RED), ("ok", curses.COLOR_GREEN),
                                            ("warn", curses.COLOR_YELLOW), ("hi", curses.COLOR_CYAN)), 1):
                curses.init_pair(i, fg, -1)
                a[name] = curses.color_pair(i) | (curses.A_BOLD if name in ("bad", "warn") else 0)
    except curses.error:
        pass
    return a


def main(argv):
    if argv and argv[0] == "--once":
        width, height, rest, i = 100, 50, [], 1
        while i < len(argv):
            if argv[i] in ("--width", "--height") and i + 1 < len(argv):
                try:
                    v = int(argv[i + 1])
                except ValueError:
                    return 2
                if argv[i] == "--width":
                    width = v
                else:
                    height = v
                i += 2
            else:
                rest.append(argv[i])
                i += 1
        if len(rest) != 1:
            print("usage: team-ui.py --once [--width N] [--height N] <state.json>", file=sys.stderr)
            return 2
        st = load(rest[0])
        ags = agents_of(st) if st else []
        print(plain(render(st, width, height, ags[0]["id"] if ags else None, time.time())))
        return 0
    if len(argv) != 4:
        print("usage: team-ui.py <state.json> <auto-team.sh> <repo> <view-server-name>", file=sys.stderr)
        return 2
    if curses is None:
        print("team-ui.py: this Python has no curses module, which the overview is drawn with", file=sys.stderr)
        return 1
    os.environ.setdefault("ESCDELAY", "25")
    ui = UI(*argv)
    try:
        curses.wrapper(ui.run)
    except KeyboardInterrupt:
        pass
    except curses.error as ex:
        print("team-ui.py: cannot start the curses view: %s" % clean(str(ex) or "terminal error"), file=sys.stderr)
        return 1
    finally:
        if ui.sampler is not None:
            ui.sampler.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
