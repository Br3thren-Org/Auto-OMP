"""The state of a team, from its files (for status, view, logs and report: autoteam/status.py and view.py, which import this).

  Team(...).snapshot()     where the team, its agents and its items stand, as a dictionary
  logs(team, agent, follow), report(team, hours)
  watch(team, view, out)   write the snapshot to a file, and keep the view (its tmux server) current, while the view exists

What it trusts: the claims, queue and review locks in .git/auto-team, the runner's files (.route,
.blocked, .failed, .done) and omp's session records. It never reads a tmux pane. Everything it prints
from a session is cleaned to printable text, and # is replaced where tmux would expand it.
"""
import collections
import datetime
import glob
import json
import os
import hashlib
import re
import select
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import omp_session as omp  # noqa: E402
import importlib  # noqa: E402

from autoteam.roster import safe  # noqa: E402
from autoteam.system import (AFTER_ERROR, ANSWER, ASKS_RATES, AT, FIRST, HINTS, IGNORES_SIZE, LOST, OVERVIEW, SILENT, SLICE, TILES_BEHIND, WINDOWS_BY_CONTROL, control_client,  # noqa: E402
                             escaped, is_button, lock_held, mux, patiently, server_alive as alive, session_name, shared, terminal_alive, tile_says, to_tile)
from autoteam.texts import NAME, start_again, typed  # noqa: E402

route = importlib.import_module("team-route")
backlog = route.backlog
rate = importlib.import_module("team-rate")
COLOUR = {"advise": "colour163", "build": "colour25", "review": "colour91", "gate": "colour130", "wait": "colour240",
          "off": "colour88", "blocked": "colour160", "failed": "colour160", "retrying": "colour136", "done": "colour22"}
TROUBLE = re.compile("the autopilot failed: |holds the autopilot up")  # what autoteam/pilot.py logs when it cannot do its work
FIX = {"auth": "fix the key, then retry", "billing": "top up or switch provider, then retry",
       "config": "fix the model in the roster or omp's config, then retry"}


def number(v):
    """A finite number, or 0 for anything a session file might contain instead."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e18:
        return 0
    return v


def mtime(*parts):
    try:
        return os.path.getmtime(os.path.join(*parts))
    except OSError:
        return None


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, encoding="utf-8", errors="replace")
    return r.stdout if r.returncode == 0 else ""


ASK_AGAIN = 30  # seconds for which a server that had its session is taken to have it still


class Session:
    """An agent's newest session, read incrementally: each update parses only what was appended."""
    FIRST = 32 << 20  # read at most this much of a session that's new to us
    SIGB = 4096  # bytes hashed at the head, middle and tail of the consumed prefix
    MAXREST = 8 << 20  # a single torn line bigger than this is dropped rather than held forever

    def __init__(self, project):
        self.dir, self.path, self.seen = omp.session_dir(project), None, None
        self.reset()

    def reset(self):
        self.offset, self.partial, self.rest, self.sig = 0, False, b"", ""
        self.file_id = None
        self.n = collections.Counter()
        self.cost, self.model, self.intent, self.errors, self.last, self.fallback = None, None, "", [], 0, False

    def midline(self, f, offset):
        """Does a read starting at `offset` begin in the middle of the previous line?"""
        if offset <= 0:
            return False
        f.seek(offset - 1)
        return f.read(1) != b"\n"

    def fingerprint(self, f, offset):
        """Hash the consumed prefix, so a truncate-and-rewrite between polls is noticed."""
        if offset <= 0:
            return ""
        mid = max(0, offset // 2 - self.SIGB // 2)
        h = hashlib.sha1()
        for pos, n in ((0, min(offset, self.SIGB)), (mid, min(offset - mid, self.SIGB)),
                       (max(0, offset - self.SIGB), min(offset, self.SIGB))):
            f.seek(pos)
            h.update(f.read(n))
            h.update(b"|")
        return h.hexdigest()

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
            fst = os.stat(self.path)
        except OSError:
            return
        fid = (fst.st_ino, fst.st_mtime_ns, fst.st_ctime_ns, fst.st_size)
        if self.file_id == fid and self.offset == fst.st_size:
            return
        try:
            with open(self.path, "rb", opener=shared) as f:
                size = f.seek(0, os.SEEK_END)
                if size < self.offset:
                    self.reset()
                elif self.file_id is not None and size == self.offset and self.file_id != fid:
                    self.reset()  # same size but a new inode/time: rewritten or touched
                elif self.offset > 0 and self.fingerprint(f, self.offset) != self.sig:
                    self.reset()
                skipped = False
                if self.offset == 0 and size > self.FIRST:
                    self.offset, self.partial = size - self.FIRST, True
                    skipped = self.midline(f, self.offset)
                f.seek(self.offset)
                data = self.rest + f.read()
                self.offset = f.tell()
                self.sig = self.fingerprint(f, self.offset)
                st = os.fstat(f.fileno())
                self.file_id = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        except OSError:
            return
        lines = data.split(b"\n")
        self.rest = lines.pop()
        if skipped and lines:
            lines = lines[1:]
        if len(self.rest) > self.MAXREST:
            self.rest = b""
        for raw in lines:
            if b'"stopReason"' in raw or b'"model_change"' in raw:
                try:
                    r = json.loads(raw)
                    if isinstance(r, dict):
                        self.add(r)
                except (ValueError, AttributeError, TypeError, UnicodeDecodeError):
                    continue

    def add(self, r):
        if not isinstance(r, dict):
            return
        if r.get("type") == "model_change":
            self.model, self.fallback = r.get("model"), bool(r.get("resolvedModelIsFallback"))
            return
        m = r.get("message") if r.get("type") == "message" else r if r.get("type") == "model_usage" else None
        if not isinstance(m, dict):
            return
        u = m.get("usage")
        if not isinstance(u, dict):
            u = {}
        self.n["requests"] += 1
        retries = m.get("providerRetries")
        if isinstance(retries, list):
            self.n["retries"] += len(retries)
        for k in ("input", "cacheRead", "output"):
            self.n[k] += number(u.get(k))
        cost = (u.get("cost") or {}).get("total") if isinstance(u.get("cost"), dict) else None
        if cost is not None:
            self.cost = (self.cost or 0) + number(cost)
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
        content = m.get("content")
        if isinstance(content, list):
            for b in reversed(content):
                if isinstance(b, dict) and b.get("type") == "toolCall":
                    args = b.get("arguments")
                    v = args.get("i") if isinstance(args, dict) else args
                    v = v or b.get("name")
                    self.intent = v if isinstance(v, str) else str(v or "")
                    break


class Team:
    def __init__(self, repo, roster, runs, home, batch_cap=60, autopilot=True):
        self.repo, self.runs, self.name = repo, runs, os.path.basename(repo)
        self.home, self.cap, self.autopilot = home, batch_cap, autopilot
        self.roster = route.load(roster)[0]
        self.roster_path, self.roster_sig, self.render, self.paths = roster, None, False, {}
        self.dir = os.path.join(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "auto-team")
        self.agents = []
        for ag in self.roster["agents"]:
            d = repo if ag["id"] == "tester" else f"{repo}-{ag['id']}"
            self.agents.append({**ag, "dir": d, "run": "omp-" + safe(os.path.basename(d)), "session": Session(d)})
        self.slow_at, self.slow, self.slow_sig = 0, (None, None, None, None), None
        self.seen_up = {}  # run: when it was last found to have its session

    def roster_lines(self):
        """Whether the roster has a page check (@render), and the paths it is for (@render-paths) and
        those only the operator changes (@protect): every such line, as autoteam/roster.py reads them. The
        operator changes the roster while a view runs, so it is read again when the file has changed."""
        try:
            st = os.stat(self.roster_path)
            sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            sig = ()
        if sig != self.roster_sig:
            self.roster_sig, lines = sig, route.read(self.roster_path)
            self.render = bool(re.search(r"(?m)^[ \t]*@render[ \t]+\S", lines))
            self.paths = {k: " ".join(re.findall(rf"(?m)^[ \t]*@{k}[ \t]+(.*\S)", lines)) for k in ("render-paths", "protect")}
        return self.render, self.paths

    def refs_sig(self):
        """Cheap change test for what git_state reads; None means it can't be trusted."""
        gitdir = os.path.dirname(self.dir)
        sig = []
        for rel in ("refs/heads/main", "refs/heads/team/batch", "packed-refs", "refs/remotes/origin/main", "auto-team/push-failed"):
            try:
                st = os.stat(os.path.join(gitdir, rel))
                sig.append((st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append(None)
        return tuple(sig) if any(sig) else None

    def git_state(self):
        """Backlog counts, the live batch, the cycle (the newest docs/goals/cycle-N on main, the N in
        its item ids) and the push origin refused. These start processes, so at most every 15 s, and
        only when a branch they read may have moved."""
        if time.time() - self.slow_at < 15:
            return self.slow
        self.slow_at = time.time()
        sig = self.refs_sig()
        if self.slow_sig is not None and sig == self.slow_sig:
            return self.slow
        self.slow_sig = sig
        cycles = [l for l in git(self.repo, "ls-tree", "-d", "--name-only", "main", "docs/goals/").split() if re.search(r"/cycle-\d+$", l)]
        newest = max(cycles, key=lambda c: int(c.rsplit("-", 1)[1])) if cycles else None
        items = backlog.parse(git(self.repo, "show", f"main:{newest}/BACKLOG.md")) if newest else []
        merges = git(self.repo, "log", "--merges", "--format=%ct", "--invert-grep", "--grep=^Merge main", "main..team/batch").split()
        tasks = {"total": len(items), "done": sum(i["done"] for i in items), "open": sum(not i["done"] for i in items),
                 "blocked": sum(i["blocked"] and not i["done"] for i in items)} if items else None
        self.slow = (tasks, {"items": len(merges), "first": int(merges[-1])} if merges else None,
                     int(newest.rsplit("-", 1)[1]) if newest else None, self.push_failed())
        self.slow_sig = self.refs_sig() if sig is not None and tasks is not None else None
        return self.slow

    def push_failed(self):
        """The push origin refused (autoteam/gitrepo.py push_main records it), as (when the failures began,
        commits main is ahead or None if unknown, git's reason). The record is over, and removed,
        once origin is gone or has the commit, for instance after a push made by hand."""
        path = os.path.join(self.dir, "push-failed")
        rec = route.read(path)
        if not rec:
            return None
        since, sha, why = (rec.split("\n", 2) + ["", ""])[:3]
        ahead = git(self.repo, "rev-list", "--count", "origin/main..main").strip()
        if not git(self.repo, "remote", "get-url", "origin") or ahead == "0" or git(self.repo, "rev-list", "--count", f"origin/main..{sha}").strip() == "0":
            try:
                if route.read(path) == rec:  # not a newer failure
                    os.remove(path)
            except OSError:
                pass
            return None
        return int(since) if since.isdigit() else None, int(ahead) if ahead.isdigit() else None, why

    def landing(self):
        """Does someone hold the landing lock?"""
        return lock_held(os.path.join(self.dir, ".land.lock"))

    def start_failed(self):
        """What a start that ended early left: its command, then why. One that was killed could not say why: the command
        stands there alone, as while a start is under way, but nobody has the lock."""
        record = self.home, self.name, "start-failed"
        lines = route.read(*record).splitlines()
        if len(lines) == 1 and not lock_held(os.path.join(self.home, self.name)) and route.read(*record).splitlines() == lines:  # it hasn't got through meanwhile
            lines.append("it was killed before every agent was running")
        return lines

    def up(self, run):
        """Is an agent's terminal up? The view asks for every agent every 3 seconds, and only a new answer costs a process."""
        if not alive("auto-" + run):
            self.seen_up.pop(run, None)
            return False
        if time.time() - self.seen_up.get(run, 0) > ASK_AGAIN:
            try:
                up = terminal_alive("auto-" + run, run)
            except OSError:  # no tmux (or psmux) on PATH, as cron may have it: that is no reason to say nothing of the team
                up = False
            if not up:
                self.seen_up.pop(run, None)
                return False
            self.seen_up[run] = time.time()
        return True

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
        up = self.up(ag["run"])
        used, tier, why, wanted = (route.read(run + ".route").split("\t") + [""] * 4)[:4]
        launched = mtime(run + ".launched") or 0
        errs = [e for e in s.errors if e[0] >= launched]
        item, since, problem, doing = None, s.last or None, None, omp.clean(s.intent, 80) if s.last >= launched else ""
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
        if not s.path:
            return False
        for f in glob.glob(os.path.join(glob.escape(s.path[:-6]), "__advisor.*.jsonl")):
            if time.time() - (mtime(f) or 0) > 120:
                continue
            try:
                with open(f, "rb", opener=shared) as h:
                    h.seek(max(0, h.seek(0, os.SEEK_END) - (1 << 20)))
                    last = h.read().rstrip().rsplit(b"\n", 1)[-1]
            except OSError:
                continue
            if b'"role":"assistant"' not in last or b'"stopReason":"toolUse"' in last:
                return True
        return False

    @staticmethod
    def joined(first, alert):
        """The alert <first>, followed by the one there was, if any: each says what nothing else shows."""
        if alert:
            first["text"] = f"{first['text']}; also {alert['name']}: {alert['text']}"
            first["action"] = f"{first['action']}; {alert['name']}: {alert['action']}"
        return first

    def snapshot(self):
        tasks, batch, cycle, push = self.git_state()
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
        # One agent preparing the repo for the team (auto-team.sh architect): the pilot keeps where that stands.
        arch = route.read(self.home, self.name, "architect").strip()
        if arch:
            stage = "architect"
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
            # In an architect's part a handoff's outcome is in its state, below: there only the autopilot's own failure counts.
            # With the autopilot off nobody will write a better line after an old one.
            if pilot and (TROUBLE.search(pilot[0]) if arch else self.autopilot and ("failed" in pilot[0] or TROUBLE.search(pilot[0]))):
                alert = {"agent": "autopilot", "name": "autopilot", "text": omp.clean(pilot[0]), "at": None, "action": f"see {self.home}/{self.name}/pilot.log"}
        # The page check could not run (autoteam/gates.py render_check: when that began, the command, why,
        # what was being landed). It is read every time, so the alert ends with the check that runs.
        # Without an @render line nothing waits for the check: a record left from before says nothing.
        wanted, paths = self.roster_lines()
        render = route.read(self.dir, "render-failed").splitlines() if wanted else []
        if render:
            what = f" for {render[3]}" if len(render) > 3 else ""
            alert = self.joined({"agent": "page check", "name": "page check", "at": int(render[0]) if render[0].isdigit() else None,
                                 "text": omp.clean(f"could not run{what}: " + (render[2] if len(render) > 2 else "see the landing's log"), 400),
                                 "action": f"fix the @render command ({NAME} doctor {typed(self.repo)} --gate runs it); until it runs, "
                                           f"nothing that touches {paths['render-paths'] or 'the repository'} lands"}, alert)
        # A line of the roster that git does not take (autoteam/gates.py line_refused: since when, the paths,
        # git's reason). It is over once the roster has another line there.
        for setting, until in (("render-paths", "the page check runs at every landing, whatever it changes"),
                               ("protect", "no T submit, T reviewed or landing goes through")):
            refused = route.read(self.dir, "refused-" + setting).splitlines()
            if len(refused) > 1 and refused[1] == paths[setting] and (wanted or setting == "protect"):
                alert = self.joined({"agent": "roster", "name": "roster", "at": int(refused[0]) if refused[0].isdigit() else None,
                                     "text": omp.clean(f"git does not take the @{setting} line ({refused[1]}): {' '.join(refused[2:])}", 400),
                                     "action": f"correct that line in {self.roster_path} ({NAME} doctor {typed(self.repo)} says which path it is); until then {until}"}, alert)
        plan = route.read(self.home, self.name, "plan-failed").splitlines()
        if plan:
            n = re.search(r"cycle-(\d+)", plan[0])
            why = plan[1].split(": ", 1)[-1] if len(plan) > 1 else "see the backlog"
            alert = {"agent": "autopilot", "name": "autopilot", "at": None,
                     "text": omp.clean(f"the plan for cycle {n.group(1) if n else '?'} is not in the team's format: {why}"),
                     "action": f"fix {os.path.dirname(plan[0])}/BACKLOG.md on main; the team starts when it passes ({NAME} doctor shows every problem)"}
        # A start of the team that ended before every agent was running: the pilot waits for one that
        # gets through. autoteam/life.py writes the command when a start begins and why when it ends early,
        # so the command alone is a start under way, which is no problem, or one that was killed
        # (start_failed tells them apart). The reason shown is from the last line that names an error on.
        failed = self.start_failed()
        if len(failed) > 1:
            said = failed[1:]
            at = max((i for i, l in enumerate(said) if re.match(r"\s*(auto-\w+|fatal|error):", l)), default=len(said) - 1)
            alert = {"agent": "autopilot", "name": "autopilot", "at": None, "text": omp.clean("the team did not start: " + " ".join(said[at:]), 400),
                     "action": f"fix that, then: {omp.clean(start_again(failed[0], self.repo), 500)}"}
        if arch == "held":
            n = route.read(self.home, self.name, "handoff-cycle").strip() or cycle or "N"
            alert = {"agent": "architect", "name": "architect", "at": None, "text": "the architect's work passes the checks and waits for you",
                     "action": f"read it, then: {NAME} start {typed(self.repo)} {typed(f'@{self.repo}/docs/goals/cycle-{n}/GOAL.md')}"}
        elif arch.startswith("failed: "):
            alert = {"agent": "architect", "name": "architect", "at": None, "text": omp.clean("the handoff gave up: " + arch[8:]),
                     "action": f"fix it ({self.home}/{self.name}/pilot.log has what the checks printed), then: {NAME} architect {typed(self.repo)} --resume"
                               f" ({NAME} doctor {typed(self.repo)} --handoff runs the checks)"}
        # A roster line about the agents' tool habits that the team's start had to leave out (autoteam/life.py
        # habits_or_without). The team works without it, so it comes after whatever else is wrong.
        off = route.read(self.home, self.name, "habits-off").strip()
        if off and stage not in ("stopped", "finished"):
            left_out = {"agent": "habits", "name": "habits", "at": None, "text": omp.clean("the team runs without it: " + off, 400),
                        "action": f"put that right (the card, or the line in {self.roster_path}); it counts from the next start"}
            alert = self.joined(alert, left_out) if alert else left_out
        if push:
            # A refused push shows nowhere else, so it comes first; what else is wrong follows in the same alert.
            since, ahead, why = push
            n = f"is {ahead} commit{'s' * (ahead != 1)} ahead of origin" if ahead else "could not be pushed to origin"
            alert = self.joined({"agent": "push", "name": "push", "text": omp.clean(f"main {n}: {why}"), "at": since,
                                 "action": f"fix the remote or its credentials ({NAME} doctor checks them); the next landing pushes again"}, alert)
        sess = [a["session"] for a in self.agents]
        costs = [s.cost for s in sess if s.cost is not None]
        started = route.read(self.home, self.name, "started")
        return {"v": 1, "repo": self.repo, "name": self.name, "written": time.time(), "team_started": int(started) if started.isdigit() else None,
                "cycle": cycle, "autopilot": bool(self.autopilot), "stage": stage,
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


NO_ANSWER = 124  # the status of a tmux server that has not answered in time, as timeout has it


def tmux(server, *args):
    argv = [*mux(server), *args]
    try:
        return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", timeout=ANSWER)
    except OSError as ex:
        return subprocess.CompletedProcess(argv, 127, "", str(ex))
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, NO_ANSWER, "", f"no answer in {ANSWER} s")


def quote(s):
    if s and all(c.isalnum() or c in "_-./:@%+=," for c in s):
        return s
    return '"' + escaped(s) + '"'


class Control:
    """One control-mode client attached to the view, so polling tmux doesn't start a process
    every few seconds. Commands are sent over stdin and their %begin/%end blocks read back."""

    TIMEOUT = 5  # a server that stops answering is treated as gone, not blocked on forever

    def __init__(self, server):
        self.server, self.proc, self.dead, self.buf = server, None, False, b""
        self.moved = False  # the operator went to another window since wait() last returned
        self.seen, self.tries = None, 0  # settle's

    def readline(self, timeout):
        """The next line, "" on EOF, or None when the server doesn't answer in time."""
        fd = self.proc.stdout.fileno()
        end = time.time() + timeout
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                line, self.buf = self.buf[:i], self.buf[i + 1:]
                return line.decode("utf-8", "replace").rstrip("\r")
            left = end - time.time()
            if left <= 0:
                return None
            try:
                ready, _, _ = select.select([fd], [], [], min(left, SLICE))
            except (OSError, ValueError):
                return ""
            if not ready:
                continue
            try:
                data = self.proc.stdout.read(65536)
            except OSError:
                return ""
            if not data:
                return ""
            self.buf += data

    def start(self):
        try:
            self.proc = control_client(self.server)
        except OSError:
            self.dead = True
            return False
        self.buf = b""
        # The attach itself reports a throw-away %begin/%end pair and %session-changed first.
        end = time.time() + self.TIMEOUT
        while True:
            line = self.readline(max(0.1, end - time.time()))
            if not line or line.startswith("%exit"):
                self.close()
                self.dead = True
                return False
            if line.startswith("%session-changed"):
                break
        # tmux now and then loses what a control client writes in the first moments after it attaches,
        # and the command would wait TIMEOUT for an answer that never comes. Ask for an echo until one
        # comes back: answers come in order, so after it nothing earlier is still on its way.
        for n in range(8):
            got = self.echo(f"ready{n}")
            if got is None:
                self.close()
                self.dead = True
                return False
            if got:
                return self.cmd("refresh-client", "-f", SILENT) is not None
        self.close()
        self.dead = True
        return False

    def echo(self, word, timeout=0.5):
        """Did tmux answer this word within the time? None if the client has gone."""
        try:
            self.proc.stdin.write(f"display-message -p {word}\n".encode())
            self.proc.stdin.flush()
        except OSError:
            return None
        end, mine = time.time() + timeout, False
        while True:
            left = end - time.time()
            if left <= 0:
                return False
            line = self.readline(left)
            if line is None:
                return False
            if not line or line.startswith("%exit"):
                return None
            if line.startswith("%begin "):
                mine = line.split()[-1] == "1"
            elif mine and line == word:
                return True

    def cmd(self, *args):
        if self.dead:
            return None
        if self.proc is None and not self.start():
            self.dead = True
            return None
        try:
            self.proc.stdin.write((" ".join(quote(str(a)) for a in args) + "\n").encode())
            self.proc.stdin.flush()
        except OSError:
            self.close()
            self.dead = True
            return None
        started, content = False, []
        end = time.time() + self.TIMEOUT
        while True:
            line = self.readline(max(0.1, end - time.time()))
            if line is None:
                self.close()
                self.dead = True
                return None
            if not line or line.startswith("%exit"):
                self.close()
                self.dead = True
                return None
            if line.startswith("%begin "):
                # Hooks and key bindings run commands whose blocks arrive here too; tmux flags ours 1.
                started, content = line.split()[-1] == "1", []
            elif line.startswith(("%end ", "%error ")):     # a failed command's block ends in %error
                if started and line.startswith("%error ") and AFTER_ERROR and args != AFTER_ERROR:
                    time.sleep(0.01)  # the message is to be over by then (display-time)
                    self.cmd(*AFTER_ERROR)
                if started:
                    return None if line.startswith("%error ") else content
            elif line.startswith("%"):
                self.moved = self.moved or line.startswith("%session-window-changed")
            elif started:
                content.append(line)

    def wait(self, timeout):
        """Sleep, but no longer than until the operator goes to another window: tmux says so at once. Returns whether that has happened."""
        if self.dead or self.proc is None:
            time.sleep(timeout)
            return
        end = time.time() + timeout
        while not self.moved:
            left = end - time.time()
            if left <= 0:
                return
            line = self.readline(left)
            if line is None:
                return
            if not line or line.startswith("%exit"):
                self.close()
                self.dead = True
                return
            self.moved = line.startswith("%session-window-changed")
        self.moved = False
        return True

    def close(self):
        p, self.proc = self.proc, None
        self.buf = b""
        if p is None:
            return
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            p.stdout.close()
        except OSError:
            pass


def write_json(path, data):
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f)
        patiently(os.replace, tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


RATE_WINDOW = 300  # the same window as the view's one-line monitors
RATE_EVERY = 5  # seconds between rate refreshes in the long-lived updater
RENAME_EVERY = 10  # seconds between window-name renames for one agent (changes are coalesced)


def _note(last, ex, now):
    """Print an error once (and again at most every minute) instead of on every poll."""
    msg = f"{type(ex).__name__}: {ex}"
    if last[0] != msg or now - last[1] > 60:
        print(f"team-state: {msg}", file=sys.stderr, flush=True)
        last[0], last[1] = msg, now


def keep_overview(control, lines):
    """The overview is the way back from every other window. Start its program again if it has
    ended (its window stays: remain-on-exit), and build the window again if it has been closed."""
    panes = {l.split(" ")[0]: l.split(" ")[-1] for l in lines}
    if panes.get("overview") == "1":
        control.cmd("respawn-pane", "-t", AT + "overview")
    elif "overview" not in panes:
        ui = control.cmd("show", "-gqv", OVERVIEW)
        if ui and ui[0].strip():
            new = "new-window", "-d", "-t", f"view:{FIRST}", "-n", "overview", *ui[0].split("\t")
            if not WINDOWS_BY_CONTROL:
                tmux(control.server, *new)
            elif control.cmd(*new) is None and not control.dead:
                control.cmd("new-window", "-d", "-t", "view:", "-n", "overview", ui[0])  # window 0 is taken
            control.cmd("set", "-w", "-t", AT + "overview", "remain-on-exit", "on")
    if any(is_button(l) and l.split(" ")[-2] == "1" for l in lines):  # it was clicked just now, or the last window was closed
        time.sleep(0.5)
        if is_button((control.cmd("display-message", "-p", "#{window_name}") or [""])[0]):
            control.cmd("select-window", "-t", AT + "overview")


def look(control, team, lines, looked, front):
    """An agent's screen has one size, and its grid tile and its own window in the view each ask for
    theirs. Give it to the one in front: the mirror in an agent's own window attaches with no say in
    the size (autoteam/view.py, mirror), and has the say, the tile losing it, while that window is current.
    `looked` is the agent this was last done for (False: not known, so every agent is put right).
    Returns the agent whose window is in front now (or None), and whether its mirror took the
    setting: a window that has just been opened has no mirror attached yet for a moment."""
    viewed, first = None, 0
    for line in lines:
        name, wid, active = (line.split(" ") + ["", ""])[:3]
        if active == "1" and any(ag["name"] == name for ag in team.agents):
            viewed = name
        if name == "grid":
            try:
                first = int(wid.partition(".")[2] or 0)
            except ValueError:
                first = 0
    if not IGNORES_SIZE:
        return viewed, settle(control, team, viewed, first, front)
    if viewed is None and looked is None:
        return None, True
    panes = control.cmd("list-panes", "-s", "-t", "view", "-F", "#{window_name} #{pane_index} #{pane_tty}")
    if panes is None:
        return looked, True  # the next pass tries again
    tty = {tuple(p.split(" ")[:2]): p.split(" ")[2] for p in panes if p.count(" ") == 2}
    taken = True
    for i, ag in enumerate(team.agents):
        if looked is not False and ag["name"] not in (viewed, looked):
            continue
        own = ag["name"] == viewed
        # A mirror that attached again has its first setting back, so the one in front is set on every pass.
        for client, says in ((tty.get((ag["name"], "0")), own), (tty.get(("grid", str(i - first))), not own)):
            if client and alive("auto-" + ag["run"]):
                r = tmux("auto-" + ag["run"], "refresh-client", "-t", client, "-f", "!ignore-size" if says else "ignore-size")
                taken = taken and not (own and says and r.returncode)
    return viewed, taken


def settle(control, team, viewed, first, front):
    """The same where every client has a say (psmux): the one that was used last has it, also if it has only been given another size, as a window in
    the background is too. So whenever a window or a size has changed, each agent's size is compared with the mirror in front, and that one is told that
    it has the focus, which counts as used. Not again and again after that: it would take the say from a terminal that somebody attached elsewhere.
    The grid's tiles only while it is in front (to_tile in system/windows.py).
    Returns whether all are right, or have been told often enough."""
    panes = control.cmd("list-panes", "-s", "-t", "view", "-F", "#{window_name} #{pane_index} #{pane_id} #{pane_width}")
    if panes is None:
        return True
    if (viewed, front, panes) != control.seen:
        control.seen, control.tries = (viewed, front, panes), 20
    if not control.tries:
        return True
    control.tries -= 1
    at, right = {tuple(p.split(" ")[:2]): p.split(" ")[2:] for p in panes}, True
    for i, ag in enumerate(team.agents):
        own = ag["name"] == viewed
        pane, width = at.get((ag["name"], "0") if own else ("grid", str(i - first)), ("", ""))
        if pane and (own or front) and alive("auto-" + ag["run"]):
            has = tmux("auto-" + ag["run"], "display-message", "-p", "-t", session_name(ag["run"]), "#{window_width}")
            if not has.returncode and has.stdout.strip() != width:
                focus = "send-keys", "-t", pane, "-l", "\x1b[I"
                control.cmd(*(focus if own else to_tile(*focus)))
                right = False
    if right:
        control.tries = 0
    return right


def watch(team, view, out):
    """Refresh the snapshot, the grid's tile titles and colours, the agents' window names, whose
    window sets each agent's screen size and (when the view's status bar asks for them) the one-line
    token rates."""
    shown, told, titles, renamed, grid, before, wrote, on_page, looked, soon, lost = {}, {}, {}, {}, None, None, 0, (), False, 0, 0
    rate_cache, rate_at, rate_text, rates_on = {}, 0.0, None, None
    grid_ok, win, first = True, ".", 0
    last_error = [None, 0.0]
    control = Control(view)
    try:
        while True:
            if not alive(view):
                return
            lines = control.cmd("list-windows", "-t", "view", "-F", "#{window_name} #{window_id}.#{@first} #{window_active} #{pane_dead}")
            if lines is None:
                if not control.dead:
                    return  # the view session is gone
                control.close()
                if not alive(view):
                    return
                lost += 1
                if lost == LOST:
                    return
                time.sleep(1)
                control = Control(view)
                grid, grid_ok, shown, titles, renamed, rate_text = None, True, {}, {}, {}, None
                continue
            was, lost = looked, 0
            front = any(l.split(" ")[0] == "grid" and l.split(" ")[-2] == "1" for l in lines)
            looked, taken = look(control, team, lines, looked, front)  # first: the operator is waiting for this one
            # Until the mirror in a window just opened has attached, look again soon (for 6 s at most).
            soon = 0 if taken else 20 if looked != was else soon - 1
            keep_overview(control, lines)
            if control.dead:
                continue
            if rates_on is None:
                opts = control.cmd("show-options", "-g")
                if control.dead:
                    continue
                if opts is not None:
                    rates_on = any(l.startswith(ASKS_RATES) and "@rate" in l for l in opts)
            now = time.time()
            if rates_on and now - rate_at >= RATE_EVERY:
                rate_at = now
                try:
                    specs = [(ag["name"], omp.session_dir(ag["dir"])) for ag in team.agents]
                    w, adv, agents, active = rate.gather(
                        specs, lambda p, s: rate.usage_mem(
                            rate_cache, p, s, now, rate.mem_keep(RATE_WINDOW), rate.MEM_ROWS),
                        now, RATE_WINDOW)
                    for p in list(rate_cache):
                        if p not in active:
                            del rate_cache[p]
                    text = (rate.short_workers(w, agents, RATE_WINDOW), rate.short_advisors(adv, RATE_WINDOW))
                except Exception as ex:
                    text = None
                    _note(last_error, ex, now)
                if text is not None and text != rate_text:
                    sent = True
                    for key, value in (("@rate", text[0]), ("@adv", text[1])):
                        value = omp.clean(value, 300).replace("#", "♯")
                        if control.cmd("set", "-g", key, value) is None:
                            sent = False
                            break
                    if control.dead:
                        continue
                    if sent:
                        rate_text = text
            wins = {}
            for line in lines:
                name, wid = (line.split(" ") + [""])[:2]
                if name and "." in wid:
                    wins[name] = wid
            if wins.get("grid") != grid:
                grid, shown, told, on_page = wins.get("grid"), {}, {}, ()
                grid_ok = grid is None
            if not grid_ok:
                # The grid may show one page of the agents: its tile 0 is agent `first`.
                win, _, first = (grid or ".").partition(".")
                if not win:
                    win, first = ".", ""
                try:
                    first = int(first or 0)
                except ValueError:
                    first = 0
                got = control.cmd("display-message", "-p", "-t", win, "#{window_panes}")
                if got is None:
                    if control.dead:
                        continue
                else:
                    tiles = got[0].strip() if got else ""
                    try:
                        count = int(tiles or 0)
                    except ValueError:
                        count = 0
                    on_page = range(first, first + count - HINTS)
                    grid_ok = True
            try:
                snap = team.snapshot()
            except Exception as ex:  # e.g. the board archived mid-read: the next pass sees it whole
                _note(last_error, ex, time.time())
                time.sleep(3)
                continue
            content = {**snap, "written": 0}
            if content != before or time.time() - wrote > 5:
                try:
                    write_json(out, snap)
                    wrote = time.time()
                except OSError as ex:
                    _note(last_error, ex, time.time())
                before = content
            for a, ag in zip(snap["agents"], team.agents):
                text, i = label(a), a["index"]
                c = COLOUR.get(a["state"], "colour31")
                if shown.get(i) != (a["state"], text):
                    shown[i] = (a["state"], text)
                    if control.cmd("set", "-g", f"@st{i}", c) is None and control.dead:
                        break
                if i in on_page and (front or TILES_BEHIND) and told.get(i) != (a["state"], text):
                    told[i] = (a["state"], text)
                    if any(control.cmd(*says) is None and control.dead for says in tile_says(f"{win}.{i - first}", a["name"], text, c)):
                        break
                if a["state"] not in ("off",):
                    title = f"{a['name']}: {text[:40]}" if text else a["name"]
                    if titles.get(ag["run"]) != title and now - renamed.get(ag["run"], 0) >= RENAME_EVERY:
                        renamed[ag["run"]] = now
                        if alive("auto-" + ag["run"]):
                            if tmux("auto-" + ag["run"], "rename-window", "-t", session_name(ag["run"]), title).returncode == 0:
                                titles[ag["run"]] = title
            if control.dead:
                continue
            if control.wait(0.3 if soon > 0 else 3) and not TILES_BEHIND:
                told = {}  # what was said just as the grid was left has done nothing
    finally:
        control.close()


def entries(raw):
    """Readable lines for one session record."""
    try:
        r = json.loads(raw)
    except ValueError:
        return
    m = r.get("message") if isinstance(r, dict) else None
    if not isinstance(m, dict) or r.get("type") != "message":
        return
    at = rate.when(m, r)
    t = time.strftime("%H:%M:%S", time.localtime(at)) if at else "--:--:--"
    blocks = m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content")}]
    if m.get("stopReason") == "error":
        yield f"{t} ERROR   {omp.clean(m.get('errorMessage'), 300)}"
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "toolCall":
            g = b.get("arguments") if isinstance(b.get("arguments"), dict) else {}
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
    place = lambda path: path.replace(os.sep, "/")  # as every other place that is shown
    s = omp.sessions(ag["dir"])
    print(f"{ag['name']}: runner log {place(run)}.log\nsession: {place(s[0]) if s else '(none yet)'}")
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
                print(f"--- new session: {place(s[0])} ---")
            first, path = path is None, s[0]
            offset = max(0, os.path.getsize(path) - (1 << 20)) if first else 0
            with open(path, "rb", opener=shared) as f:
                f.seek(offset)
                data = f.read()
            shown = [e for raw in data.split(b"\n") for e in entries(raw)]
            print("\n".join(shown[-60:]), flush=True)
            offset += data.rfind(b"\n") + 1
        elif path:
            with open(path, "rb", opener=shared) as f:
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
        try:
            t, ev, item = datetime.datetime.fromisoformat(m[1]).timestamp(), m[2], m[3]
        except ValueError:
            continue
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
        for f in (f for own in omp.sessions(ag["dir"]) for f in (own, *rate.advisors(own))):
            if (mtime(f) or 0) < since:
                continue
            with open(f, "rb", opener=shared) as h:
                for raw in h:
                    if b'"stopReason"' not in raw:
                        continue
                    try:
                        r = json.loads(raw)
                    except ValueError:
                        continue
                    if not isinstance(r, dict):
                        continue
                    m = r.get("message") if r.get("type") == "message" else r
                    if not isinstance(m, dict) or (rate.when(m, r) or 0) < since:
                        continue
                    c = by[f"{m.get('provider')}/{m.get('model')}"]
                    u, retries = (v if isinstance(v, kind) else kind() for v, kind in ((m.get("usage"), dict), (m.get("providerRetries"), list)))
                    c["calls"] += 1
                    c["errors"] += m.get("stopReason") == "error"
                    c["retries"] += len(retries)
                    c["s"] += number(m.get("duration")) / 1000
                    for k in ("input", "cacheRead", "output"):
                        c[k] += number(u.get(k))
        for l in route.read(team.runs, ag["run"] + ".events.jsonl").splitlines():
            try:
                e = json.loads(l)
            except ValueError:
                continue
            if isinstance(e, dict) and number(e.get("t")) >= since:
                events[str(e.get("event"))] += 1
                if e.get("event") == "start" and str(e.get("reason")).startswith("escalated"):
                    events["escalated"] += 1
    print(f"{'model':44} {'calls':>7} {'errors':>7} {'retries':>7} {'provider h':>10} {'input M':>8} {'cached M':>9} {'output M':>9}")
    for name, c in sorted(by.items(), key=lambda x: -x[1]["calls"]):
        print(f"{omp.clean(name, 44):44} {c['calls']:7} {c['errors']:7} {c['retries']:7} {c['s'] / 3600:10.1f} {c['input'] / 1e6:8.1f} {c['cacheRead'] / 1e6:9.1f} {c['output'] / 1e6:9.2f}")
    print("\nsessions: " + (", ".join(f"{n} {k}" for k, n in events.most_common()) or "no runner events recorded yet"))
