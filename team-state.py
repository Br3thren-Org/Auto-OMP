#!/usr/bin/env python3
"""The state of a team, from its files (used by auto-team.sh status, view, logs and report).

  team-state.py show   <ctx...>                        the snapshot as JSON
  team-state.py watch  <ctx...> --view <server> --out <state.json>   keep it current while the view exists
  team-state.py lines  <ctx...>                        "index\\x1fname\\x1fkind\\x1fstate\\x1fmodel\\x1flabel" per agent
  team-state.py logs   <ctx...> --agent <id> [--follow]
  team-state.py report <ctx...> [--hours N]            time per stage, calls, retries and tokens per model
  <ctx> is --repo R --roster F --runs D --home D [--batch-cap M] [--cycle N] [--autopilot 0|1]

What it trusts: the claims, queue and review locks in .git/auto-team, the runner's files (.route,
.blocked, .failed, .done) and omp's session records. It never reads a tmux pane. Everything it prints
from a session is cleaned to printable text, and # is replaced where tmux would expand it.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import re
import socket
import statistics
import subprocess
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import omp_session as omp  # noqa: E402
import importlib  # noqa: E402

route = importlib.import_module("team-route")
backlog = route.backlog
COLOUR = {"advise": "colour163", "build": "colour25", "review": "colour91", "gate": "colour130", "wait": "colour240",
          "off": "colour88", "blocked": "colour160", "failed": "colour160", "retrying": "colour136", "done": "colour22"}
FIX = {"auth": "fix the key, then retry", "billing": "top up or switch provider, then retry",
       "config": "fix the model in the roster or omp's config, then retry"}


def mtime(*parts):
    try:
        return os.path.getmtime(os.path.join(*parts))
    except OSError:
        return None


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def safe(name):  # auto-team.sh's safe()
    return re.sub(rb"[^A-Za-z0-9_-]", b"_", os.fsencode(name)).decode().rstrip("_")  # bytes, like tr


def alive(server):
    """Is a tmux server listening? One connect, no process. A run's server ends with its session."""
    path = os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server)
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(1)
        try:
            s.connect(path)
            return True
        except OSError:
            return False


class Session:
    """An agent's newest session, read incrementally: each update parses only what was appended."""
    FIRST = 32 << 20  # read at most this much of a session that's new to us

    def __init__(self, project):
        self.dir, self.path, self.seen = omp.session_dir(project), None, None
        self.reset()

    def reset(self):
        self.offset, self.partial, self.rest = 0, False, b""
        self.n = collections.Counter()
        self.cost, self.model, self.intent, self.errors, self.last, self.fallback = None, None, "", [], 0, False

    def update(self):
        stat = mtime(self.dir)
        if stat != self.seen or self.path is None:  # a new session file changes the directory
            self.seen = stat
            newest = max(glob.glob(os.path.join(glob.escape(self.dir), "*.jsonl")), key=lambda f: mtime(f) or 0, default=None)
            if newest != self.path:
                self.path = newest
                self.reset()
        if not self.path:
            return
        try:
            with open(self.path, "rb") as f:
                size = f.seek(0, os.SEEK_END)
                if size < self.offset:
                    self.reset()
                if self.offset == 0 and size > self.FIRST:
                    self.offset, self.partial = size - self.FIRST, True
                f.seek(self.offset)
                data = self.rest + f.read()
                self.offset = f.tell()
        except OSError:
            return
        lines = data.split(b"\n")
        self.rest = lines.pop()
        for raw in lines:
            if b'"stopReason"' in raw or b'"model_change"' in raw:
                try:
                    self.add(json.loads(raw))
                except (ValueError, AttributeError, TypeError):
                    continue

    def add(self, r):
        if r.get("type") == "model_change":
            self.model, self.fallback = r.get("model"), bool(r.get("resolvedModelIsFallback"))
            return
        m = r.get("message") if r.get("type") == "message" else r if r.get("type") == "model_usage" else None
        if not m:
            return
        u = m.get("usage") or {}
        self.n["requests"] += 1
        self.n["retries"] += len(m.get("providerRetries") or [])
        for k in ("input", "cacheRead", "output"):
            self.n[k] += u.get(k) or 0
        cost = (u.get("cost") or {}).get("total")
        if cost is not None:
            self.cost = (self.cost or 0) + cost
        if m.get("role") != "assistant":
            return
        self.last = omp.stamp(m)
        if m.get("stopReason") == "error":
            self.n["errors"] += 1
            self.errors.append((self.last, str(m.get("errorMessage") or "unknown error")))
            self.errors = self.errors[-50:]
        elif m.get("stopReason") != "aborted":
            self.errors = []
            self.model = f"{m.get('provider')}/{m.get('model')}"
        for b in m.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "toolCall":
                self.intent = omp.clean((b.get("arguments") or {}).get("i") or b.get("name"), 80)


class Team:
    def __init__(self, a):
        self.repo, self.runs, self.name = a.repo, a.runs, os.path.basename(a.repo)
        self.home, self.cap, self.cycle, self.autopilot = a.home, a.batch_cap, a.cycle, a.autopilot
        self.roster = route.load(a.roster)[0]
        self.dir = os.path.join(git(a.repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "auto-team")
        self.agents = []
        for ag in self.roster["agents"]:
            d = a.repo if ag["id"] == "tester" else f"{a.repo}-{ag['id']}"
            self.agents.append({**ag, "dir": d, "run": "omp-" + safe(os.path.basename(d)), "session": Session(d)})
        self.slow_at, self.slow = 0, (None, None)

    def git_state(self):
        """Backlog counts and the live batch. These start processes, so at most every 15 s."""
        if time.time() - self.slow_at < 15:
            return self.slow
        self.slow_at = time.time()
        cycles = [l for l in git(self.repo, "ls-tree", "-d", "--name-only", "main", "docs/goals/").split() if re.search(r"/cycle-\d+$", l)]
        items = backlog.parse(git(self.repo, "show", f"main:{max(cycles, key=lambda c: int(c.rsplit('-', 1)[1]))}/BACKLOG.md")) if cycles else []
        merges = git(self.repo, "log", "--merges", "--format=%ct", "--invert-grep", "--grep=^Merge main", "main..team/batch").split()
        tasks = {"total": len(items), "done": sum(i["done"] for i in items), "open": sum(not i["done"] for i in items),
                 "blocked": sum(i["blocked"] and not i["done"] for i in items)} if items else None
        self.slow = (tasks, {"items": len(merges), "first": int(merges[-1])} if merges else None)
        return self.slow

    def landing(self):
        """Does someone hold the landing lock? Read from /proc/locks, so looking can't get in the way."""
        try:
            ino = os.stat(os.path.join(self.dir, ".land.lock")).st_ino
            with open("/proc/locks") as f:
                return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
        except OSError:
            return False

    def board(self):
        claims, queued = backlog.board(self.dir)
        building, reviewing = {}, {}
        for item, c in claims.items():
            if item not in queued:
                building[c["owner"]] = (item, mtime(self.dir, "claims", item, "owner"))
        for f in glob.glob(os.path.join(glob.escape(self.dir), "reviewing/*/owner")):
            reviewing[route.read(f)] = (os.path.basename(os.path.dirname(f)), mtime(f))
        reviewed = sum("\nreviewed-by:" in route.read(f) for f in glob.glob(os.path.join(glob.escape(self.dir), "ready/*")))
        return claims, queued, building, reviewing, reviewed

    def agent(self, i, ag, building, reviewing, batch, landing):
        run, s = os.path.join(self.runs, ag["run"]), ag["session"]
        s.update()
        up = alive("auto-" + ag["run"])
        used, tier, why, wanted = (route.read(run + ".route").split("\t") + [""] * 4)[:4]
        launched = mtime(run + ".launched") or 0
        errs = [e for e in s.errors if e[0] >= launched]
        item, since, problem, doing = None, s.last or None, None, s.intent if s.last >= launched else ""
        st = "wait" if "wait" in doing.lower() else "busy"
        if ag["id"] in reviewing:
            st, (item, since) = "review", reviewing[ag["id"]]
        elif ag["id"] in building:
            st, (item, since) = "build", building[ag["id"]]
        elif ag["id"] == "tester" and batch:
            st, item, since = "gate", f"batch of {batch['items']}", batch["first"]
        elif landing and ag["kind"] == "gatekeeper":
            st, doing = "gate", doing or "landing items"
        if os.path.exists(run + ".failed"):
            st, problem, since = "failed", route.read(run + ".failed"), mtime(run + ".failed")
        elif os.path.exists(run + ".done"):
            st, doing = "done", ""
        elif not up:
            st, doing = "off", ""
        elif os.path.exists(run + ".blocked"):
            st, problem, since = "blocked", route.read(run + ".blocked"), mtime(run + ".blocked")
        elif errs:
            st, since = "retrying", errs[0][0]
            problem = f"{omp.classify(errs[-1][1])}: {omp.brief(errs[-1][1])}"
        elif self.advising(s):
            st = "advise"
        can = []
        if st in ("failed", "blocked", "off") and os.path.exists(run + ".dir"):
            can.append("retry")
        if up and st not in ("failed", "done") and not (landing and ag["kind"] in ("gatekeeper", "integrator")):
            can.append("cancel")
        starts = 0
        for l in route.read(run + ".events.jsonl").splitlines()[-200:]:
            starts = starts + 1 if '"event":"restart"' in l else 0 if '"how":"new"' in l else starts
        # The session knows what answered; the route only what was asked for.
        model = s.model if s.last >= launched and s.model else used or s.model
        return {"index": i, "id": ag["id"], "name": ag["name"], "kind": ag["kind"], "state": st, "item": item, "doing": doing,
                "since": since, "model": model, "tier": tier or None, "route_reason": why or None,
                "fallback": s.fallback or bool(wanted and used != wanted), "requests": s.n["requests"], "errors": s.n["errors"],
                "retries": s.n["retries"], "tokens_in": s.n["input"] + s.n["cacheRead"], "tokens_out": s.n["output"], "cost": s.cost,
                "restarts": starts, "problem": omp.clean(problem) or None, "can": can}

    @staticmethod
    def advising(s):
        """Is an advisor waiting for its model? omp writes the review to its session before the call
        and the answer after, so a fresh file that doesn't end in an answer is a call in flight."""
        for f in glob.glob(os.path.join(glob.escape((s.path or "x")[:-6]), "__advisor.*.jsonl")):
            if time.time() - (mtime(f) or 0) > 120:
                continue
            try:
                with open(f, "rb") as h:
                    h.seek(max(0, h.seek(0, os.SEEK_END) - (1 << 20)))
                    last = h.read().rstrip().rsplit(b"\n", 1)[-1]
            except OSError:
                continue
            if b'"role":"assistant"' not in last or b'"stopReason":"toolUse"' in last:
                return True
        return False

    def snapshot(self):
        tasks, batch = self.git_state()
        claims, queued, building, reviewing, reviewed = self.board()
        landing = self.landing()
        agents = [self.agent(i, a, building, reviewing, batch, landing) for i, a in enumerate(self.agents)]
        by = collections.Counter(a["state"] for a in agents)
        counts = {"waiting": by["wait"], "blocked": by["blocked"], "failed": by["failed"], "stopped": by["off"] + by["done"], "total": len(agents)}
        counts["running"] = len(agents) - sum(counts[k] for k in ("waiting", "blocked", "failed", "stopped"))
        if by["done"] == len(agents): stage = "finished"
        elif counts["stopped"] == len(agents): stage = "stopped"
        elif (by["blocked"] or by["failed"]) and not counts["running"]: stage = "blocked"
        elif landing: stage = "landing"
        elif batch: stage = "gating"
        elif building: stage = "building"
        elif reviewing: stage = "reviewing"
        elif counts["running"]: stage = "working"
        else: stage = "waiting"
        bad = sorted((a for a in agents if a["problem"]), key=lambda a: (a["state"] != "retrying", a["since"] or 0))
        alert = None
        if bad:
            a = bad[-1]
            kind = a["problem"].split(":")[0]
            action = "it tries again by itself" if a["state"] == "retrying" else FIX.get(kind, "see its logs, then retry")
            same = sum(b["problem"] == a["problem"] for b in bad) - 1
            alert = {"agent": a["id"], "name": a["name"], "text": a["problem"] + (f" (and {same} more agents)" if same else ""), "at": a["since"], "action": action}
        else:
            pilot = route.read(self.home, self.name, "pilot.log").splitlines()[-1:]
            if pilot and "failed" in pilot[0]:
                alert = {"agent": "autopilot", "name": "autopilot", "text": omp.clean(pilot[0]), "at": None, "action": f"see {self.home}/{self.name}/pilot.log"}
        sess = [a["session"] for a in self.agents]
        costs = [s.cost for s in sess if s.cost is not None]
        started = route.read(self.home, self.name, "started")
        return {"v": 1, "repo": self.repo, "name": self.name, "written": time.time(), "team_started": int(started) if started.isdigit() else None,
                "cycle": self.cycle, "autopilot": bool(self.autopilot), "stage": stage,
                "batch": {"items": batch["items"], "age_min": int((time.time() - batch["first"]) / 60), "cap_min": self.cap} if batch else None,
                "tasks": {**tasks, "claimed": len([c for c in claims if c not in queued]), "queued": len(queued), "reviewed": reviewed} if tasks else None,
                "counts": counts, "alert": alert, "agents": agents,
                "tokens": {**{k: sum(s.n[k] for s in sess) for k in ("input", "cacheRead", "output", "requests", "errors", "retries")},
                           "cost": sum(costs) if costs else None, "partial": any(s.partial for s in sess)}}


def label(a):
    """One line for a tile or window title. tmux expands # in formats, so none may come from outside."""
    parts = [{"off": "stopped", "done": "finished", "wait": "waiting", "advise": "👁 advisor", "review": "reviewing",
              "blocked": "BLOCKED", "failed": "FAILED", "retrying": "retrying"}.get(a["state"], "")]
    parts = [" ".join(p for p in (parts[0], a["item"] or "") if p), a["problem"] or ("" if a["state"] == "wait" else a["doing"])]
    return omp.clean(" · ".join(p for p in parts if p), 70).replace("#", "♯")


def tmux(server, *args):
    return subprocess.run(["tmux", "-L", server, *args], capture_output=True, text=True, errors="replace")


def write_json(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def watch(team, view, out):
    """Refresh the snapshot, the grid's tile titles and colours, and the agents' window names."""
    shown, grid, before, wrote, on_page = {}, None, None, 0, ()
    while True:
        r = tmux(view, "list-windows", "-t", "view", "-F", "#{window_name} #{window_id}.#{@first}")
        if r.returncode:
            return
        wins = dict(l.rsplit(" ", 1) for l in r.stdout.splitlines())
        if wins.get("grid") != grid:
            grid, shown = wins.get("grid"), {}
            # The grid may show one page of the agents: its tile 0 is agent `first`.
            win, first = (grid or ".").split(".")
            first = int(first or 0)
            tiles = tmux(view, "display", "-p", "-t", win, "#{window_panes}").stdout.strip() if win else ""
            on_page = range(first, first + int(tiles or 0))
        try:
            snap = team.snapshot()
        except Exception as ex:  # e.g. the board archived mid-read: the next pass sees it whole
            print(f"team-state: {type(ex).__name__}: {ex}", file=sys.stderr)
            time.sleep(3)
            continue
        content = {**snap, "written": 0}
        if content != before or time.time() - wrote > 5:
            write_json(out, snap)
            before, wrote = content, time.time()
        for a, ag in zip(snap["agents"], team.agents):
            text, i = label(a), a["index"]
            if shown.get(i) == (a["state"], text):
                continue
            shown[i] = (a["state"], text)
            c = COLOUR.get(a["state"], "colour31")
            tmux(view, "set", "-g", f"@st{i}", c)
            if i in on_page:
                tile = f"{win}.{i - first}"
                tmux(view, "set", "-p", "-t", tile, "@doing", text, ";", "set", "-p", "-t", tile, "@col", c)
            if a["state"] not in ("off",):
                tmux("auto-" + ag["run"], "rename-window", "-t", ag["run"], f"{a['name']}: {text[:40]}" if text else a["name"])
        time.sleep(3)


def entries(raw):
    """Readable lines for one session record."""
    try:
        r = json.loads(raw)
    except ValueError:
        return
    m = r.get("message")
    if r.get("type") != "message" or not isinstance(m, dict):
        return
    at = omp.stamp(m)
    if not at:
        try:
            at = datetime.datetime.fromisoformat(str(r.get("timestamp")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    t = time.strftime("%H:%M:%S", time.localtime(at)) if at else "--:--:--"
    blocks = m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content")}]
    if m.get("stopReason") == "error":
        yield f"{t} ERROR   {omp.clean(m.get('errorMessage'), 300)}"
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "toolCall":
            g = b.get("arguments") or {}
            yield f"{t} {omp.clean(b.get('name'), 7):7} {omp.clean(g.get('i'), 80)}  {omp.clean(g.get('command') or g.get('path'), 160)}".rstrip()
        elif b.get("type") == "text" and b.get("text"):
            who = {"assistant": "says", "toolResult": "  ->", "user": "told"}.get(m.get("role"), "")
            lines = [omp.clean(l, 200) for l in str(b["text"]).splitlines() if l.strip()]
            for l in lines[:3] + ([f"... {len(lines) - 4} more lines ..."] if len(lines) > 4 else []) + lines[3:][-1:]:
                yield f"{t} {who:7} {l}"


def logs(team, agent, follow):
    ag = next((a for a in team.agents if agent in (a["id"], a["name"])), None)
    if not ag:
        sys.exit(f"no agent '{agent}' (agents: {' '.join(a['name'] for a in team.agents)})")
    run = os.path.join(team.runs, ag["run"])
    s = omp.sessions(ag["dir"])
    print(f"{ag['name']}: runner log {run}.log\nsession: {s[0] if s else '(none yet)'}")
    if follow:
        print("Ctrl-c closes this; Ctrl-a o goes back to the overview.")
    print("--- runner ---")
    for l in route.read(run + ".log").splitlines()[-12:]:
        print(omp.clean(l, 300))
    print("--- session ---", flush=True)
    path, offset = None, 0
    while True:
        s = omp.sessions(ag["dir"])
        if s and s[0] != path:
            if path:
                print(f"--- new session: {s[0]} ---")
            first, path = path is None, s[0]
            offset = max(0, os.path.getsize(path) - (1 << 20)) if first else 0
            with open(path, "rb") as f:
                f.seek(offset)
                data = f.read()
            shown = [e for raw in data.split(b"\n") for e in entries(raw)]
            print("\n".join(shown[-60:]), flush=True)
            offset += data.rfind(b"\n") + 1
        elif path:
            with open(path, "rb") as f:
                f.seek(offset)
                data = f.read()
            data = data[:data.rfind(b"\n") + 1]
            offset += len(data)
            for raw in data.split(b"\n"):
                for e in entries(raw):
                    print(e, flush=True)
        if not follow:
            return
        time.sleep(1)


def report(team, hours):
    since = time.time() - hours * 3600
    last, spans = {}, collections.defaultdict(list)
    stages = {"submitted": ("claimed", "build (claim to submit)"), "reviewing": ("submitted", "queue wait (submit to review)"),
              "reviewed": ("reviewing", "review"), "landed": ("reviewed", "queue wait + gate (fast lane)"), "accepted": ("reviewed", "queue wait + gate (live lane)")}
    total, rejected = [], 0
    for l in route.read(team.dir, "log").splitlines():
        m = re.match(r"\[(\S+)\] \S+ (claimed|submitted|reviewing|reviewed|landed|accepted|rejected) (\S+)", l)
        if not m:
            continue
        t, ev, item = datetime.datetime.fromisoformat(m[1]).timestamp(), m[2], m[3]
        seen = last.setdefault(item, {})
        if t >= since:
            rejected += ev == "rejected"
            if ev in stages and stages[ev][0] in seen:
                spans[stages[ev][1]].append(t - seen[stages[ev][0]])
            if ev in ("landed", "accepted") and "claimed" in seen:
                total.append(t - seen["claimed"])
        if ev != "claimed" or "claimed" not in seen:
            seen[ev] = t
        if ev in ("landed", "accepted"):
            last.pop(item)
    mins = lambda v: f"{statistics.median(v) / 60:8.1f} {sorted(v)[-(-9 * len(v) // 10) - 1] / 60:8.1f}"
    print(f"Last {hours:g} h of {team.name} (measured)\n\n{'stage':32} {'n':>5} {'median':>8} {'p90':>8}  minutes")
    for name in [s[1] for s in stages.values()]:
        if spans[name]:
            print(f"{name:32} {len(spans[name]):5} {mins(spans[name])}")
    if total:
        print(f"{'end to end (claim to main)':32} {len(total):5} {mins(total)}")
    print(f"rejections: {rejected}\n")
    by, events = collections.defaultdict(collections.Counter), collections.Counter()
    for ag in team.agents:
        for f in omp.sessions(ag["dir"]):
            if (mtime(f) or 0) < since:
                break
            with open(f, "rb") as h:
                for raw in h:
                    if b'"stopReason"' not in raw:
                        continue
                    try:
                        r = json.loads(raw)
                    except ValueError:
                        continue
                    m = r.get("message") if r.get("type") == "message" else r
                    if not isinstance(m, dict) or (omp.stamp(m) or since) < since:
                        continue
                    c, u = by[f"{m.get('provider')}/{m.get('model')}"], m.get("usage") or {}
                    c["calls"] += 1
                    c["errors"] += m.get("stopReason") == "error"
                    c["retries"] += len(m.get("providerRetries") or [])
                    c["s"] += (m.get("duration") or 0) / 1000
                    for k in ("input", "cacheRead", "output"):
                        c[k] += u.get(k) or 0
        for l in route.read(team.runs, ag["run"] + ".events.jsonl").splitlines():
            try:
                e = json.loads(l)
            except ValueError:
                continue
            if e.get("t", 0) >= since:
                events[e.get("event")] += 1
                if e.get("event") == "start" and e.get("reason", "").startswith("escalated"):
                    events["escalated"] += 1
    print(f"{'model':44} {'calls':>7} {'errors':>7} {'retries':>7} {'provider h':>10} {'input M':>8} {'cached M':>9} {'output M':>9}")
    for name, c in sorted(by.items(), key=lambda x: -x[1]["calls"]):
        print(f"{omp.clean(name, 44):44} {c['calls']:7} {c['errors']:7} {c['retries']:7} {c['s'] / 3600:10.1f} {c['input'] / 1e6:8.1f} {c['cacheRead'] / 1e6:9.1f} {c['output'] / 1e6:9.2f}")
    print("\nsessions: " + (", ".join(f"{n} {k}" for k, n in events.most_common()) or "no runner events recorded yet"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["show", "watch", "lines", "logs", "report"])
    for a in ("--repo", "--roster", "--runs", "--home"):
        p.add_argument(a, required=True)
    p.add_argument("--batch-cap", type=int, default=60)
    p.add_argument("--cycle", type=int, default=0)
    p.add_argument("--autopilot", type=int, default=1)
    p.add_argument("--view")
    p.add_argument("--out")
    p.add_argument("--agent")
    p.add_argument("--follow", action="store_true")
    p.add_argument("--hours", type=float, default=24)
    a = p.parse_args()
    team = Team(a)
    if a.cmd == "show":
        print(json.dumps(team.snapshot(), indent=1))
    elif a.cmd == "lines":
        for x in team.snapshot()["agents"]:
            print("\x1f".join([str(x["index"]), x["name"], x["kind"], x["state"], omp.clean(x["model"]) or "-", label(x)]))
    elif a.cmd == "watch":
        watch(team, a.view, a.out)
    elif a.cmd == "logs":
        logs(team, a.agent, a.follow)
    else:
        report(team, a.hours)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, BrokenPipeError):
        pass
