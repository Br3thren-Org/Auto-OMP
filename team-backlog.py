#!/usr/bin/env python3
"""Backlog helper for auto-team.sh (reads the backlog on stdin).

  team-backlog.py todo  <team-dir> <me> <lanes> <caller> <area-cap> [--count]
  team-backlog.py check <team-dir> <me> <lanes> <caller> <area-cap> <item>
  team-backlog.py doctor <backlog name> <goal size> <strict: 0|1> [<agent>:<kind>:<lanes> ...]
      what auto-team.sh doctor reports about the backlog, one "<ok|warn|FAIL> <text>" line each, then
      "stack <number of open [stack] items>". Without agents (no roster) the lanes aren't checked.
  team-backlog.py lint <backlog name> <goal size> <strict: 0|1> [<agent>:<kind>:<lanes> ...]
      the "backlog format" lines alone; status 1 if one is FAIL.
      <backlog name> is the backlog's path (docs/goals/cycle-3/BACKLOG.md). <goal size> is the size of
      the GOAL.md beside it, -1 if there is none and -2 if there is none and none is needed. With
      <strict> 0, doctor and lint fail only what the team would drop or misread: a line in another form
      than the planner's is a warning. With 1 they hold every open item to the planner's format.
  team-backlog.py add <id-prefix> <new item>...     prints the lines to append, with the next free ids
  team-backlog.py wontfix <item> <reason>           prints the backlog with that open item closed

Backlog lines look like
  - [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance ...
The first field in the parentheses is the item's area (its module lane). `needs:` lists items that
must be DONE ([x]) first. A new item is a line without its checkbox and id ("connectors, M, P0
[stack]: Title — Acceptance ..."). An item that will not be done reads
"- [x] c1-015 WONTFIX(reason) (...": it counts as DONE.

<caller> says what the caller's role lets it take: a `worker` anything but [tester] items, the
`integrator` only [tester] and [stack] items (builders take the rest), and `solo`, an integrator
with no builder or reviewer running beside it, anything.
<lanes> are the caller's areas in the order it takes them. `*` in the list stands for every area not
named in it; an area the list doesn't cover comes last. An item can be claimed only while no earlier
lane has an item the caller could claim.
"""
import os
import re
import sys
from typing import NamedTuple

# A landed or closed line has its mark between the id and the area: "- [x] c1-015 DONE(sha) (area, ...".
ITEM = re.compile(r"^- \[( |x|X)\] ([A-Za-z0-9._-]+)\s*((?:DONE|WONTFIX)\([^)]*\)\s*)?(\(([^)]*)\))?\s*(.*)$")
ID = re.compile(r"\b[A-Za-z][A-Za-z0-9]*-\d+[a-z]?\b")
CLAIMABLE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")  # valid_item in auto-team.sh
NEW = re.compile(r"([A-Za-z0-9_-]+),\s*([SML]),\s*(P[012])( \[(?:stack|tester)\])?:\s*(\S.*?)\s+—\s+(\S.*)")
STATE = re.compile(r"(?:DONE|WONTFIX|BLOCKED)\(|\[(?:stack|tester)\]")  # what parse() and the lanes look for in a line
CLOSED = re.compile(r"\b(DONE|WONTFIX)\(")  # in the text after the area: the line counts as done whatever its checkbox
# What a planner writes for an open item, and what else is taken for an attempt at an item.
STRICT = re.compile(r"^- \[ \] (\S+) \(([^,()]+), (S|M|L), (P0|P1|P2)\)((?: \[[a-z]+\])*): (.+?) — (.+)$")
LOOKS_LIKE_ITEM = re.compile(r"^\s*[-*+]\s*\[[ xX]{0,2}\]")
NEEDS = re.compile(r"^needs: ([A-Za-z][A-Za-z0-9]*-\d+[a-z]?(?:, [A-Za-z][A-Za-z0-9]*-\d+[a-z]?)*)\. (\S.*)$")
FORMAT = "- [ ] <id> (<area>, S|M|L, P0|P1|P2)[ [stack]][ [tester]]: <title> — <acceptance>"
GOAL_MAX = 3500


def needs_of(line):
    """The ids a backlog line lists after `needs:`, up to the full stop."""
    n = re.search(r"needs:\s*(.+?)(?:\.(?:\s|$)|$)", line)
    return ID.findall(n.group(1)) if n else []


def parse(text):
    items = []
    for line in text.splitlines():
        m = ITEM.match(line)
        if not m:
            continue
        mark, iid, closed, _, meta, rest = m.groups()
        parts = [p.strip() for p in (meta or "").split(",")]
        area = re.sub(r"\s*\[.*", "", parts[0]) if parts and parts[0] else "-"
        info = " ".join(re.sub(r"\[.*?\]", "", p).strip() for p in parts[1:]).strip()
        prio = re.search(r"\bP\d\b", info)
        title = re.sub(r"^(\[[a-z]+\]\s*)*:?\s*", "", rest)
        title = re.split(r"\s+—\s+", title, maxsplit=1)[0]
        done = mark in "xX" or bool(closed) or bool(CLOSED.search(rest))
        items.append({
            "id": iid, "area": area, "info": info, "title": title, "needs": needs_of(line), "done": done,
            "prio": prio.group() if prio else "P9",  # none given: last
            "blocked": "BLOCKED(" in rest, "tester": "[tester]" in line, "stack": "[stack]" in line,
        })
    return items


def board(team_dir):
    claims, queued = {}, set()
    cdir, rdir = os.path.join(team_dir, "claims"), os.path.join(team_dir, "ready")
    for name in os.listdir(cdir) if os.path.isdir(cdir) else []:
        d = os.path.join(cdir, name)

        def read(f):
            try:
                with open(os.path.join(d, f), encoding="utf-8", errors="surrogateescape") as fh:
                    return fh.read().strip()
            except OSError:
                return ""
        claims[name] = {"owner": read("owner"), "area": read("area")}
    for name in os.listdir(rdir) if os.path.isdir(rdir) else []:
        if "-" in name:
            queued.add(name.split("-", 1)[1])
    return claims, queued


def busy_areas(items, claims, queued, me, cap):
    """Areas where `cap` or more items are being built (claimed, not yet submitted) by others."""
    if cap <= 0:
        return set()
    by_id = {i["id"]: i for i in items}
    count = {}
    for iid, c in claims.items():
        if iid in queued or c["owner"] == me:
            continue
        area = c["area"] or by_id.get(iid, {}).get("area", "-")
        count[area] = count.get(area, 0) + 1
    return {a for a, n in count.items() if n >= cap}


def unmet(item, by_id):
    return [n for n in item["needs"] if n in by_id and not by_id[n]["done"] and n != item["id"]]


def not_for(item, caller):
    """Why the caller's role keeps it from this item ("" if it doesn't)."""
    if caller == "worker":
        return "is tagged [tester]: only the integrator may do it" if item["tester"] else ""
    if caller == "integrator" and not (item["tester"] or item["stack"]):
        return "is not tagged [tester] or [stack]: builders take it"
    return ""


def lint(text, name, goal_size, agents, strict=True):
    """What the team's tools would drop or misread in the backlog: (fails, warnings). `strict` holds
    the open items to the planner's format too; without it, a line the team reads is a warning at most."""
    fails, warns, short, loose = [], [], [], []
    m = re.search(r"cycle-(\d+)", name)
    prefix = f"c{m.group(1)}-" if m else None
    seen, needs = {}, {}

    def planner(no, iid, what):  # a rule of the planner's format: the team reads the line all the same
        if strict:
            fails.append(f"line {no}: {what}")
        elif iid not in loose:
            loose.append(iid)
    if goal_size == -1:
        fails.append(f"there is no GOAL.md beside {name}; every agent's request carries it: write one there and commit it on main")
    elif goal_size > GOAL_MAX:
        warns.append(f"GOAL.md is {goal_size} characters, over {GOAL_MAX}; it is sent with every agent's request: shorten it")
    for no, line in enumerate(text.splitlines(), 1):
        item = ITEM.match(line)
        if not item:
            if LOOKS_LIKE_ITEM.match(line):
                fails.append(f"line {no}: the team would not see this item; an item starts at the first column with '- [ ] <id> ': {line.strip()[:70]}")
            continue
        iid = item.group(2)
        if iid in seen:
            fails.append(f"line {no}: {iid} is in the backlog twice (also on line {seen[iid]}), and the team's tools do not agree on which line counts; "
                         "give one of the two lines a new id")
        seen.setdefault(iid, no)
        if item.group(1) != " " or item.group(3) or CLOSED.search(item.group(6)) or "BLOCKED(" in line:
            continue  # closed, or held by hand: the integrator's wording
        needs[iid] = needs_of(line)  # as the team reads them, wherever they are in the line
        if prefix and not re.fullmatch(re.escape(prefix) + r"\d+[a-z]?", iid):
            planner(no, iid, f"{iid} is not an id of this cycle; ids here start with {prefix}")
        s = STRICT.match(line)
        if not s:
            planner(no, iid, f"{iid} is not in the form '{FORMAT}'")
            continue
        for t in re.findall(r"\[([a-z]+)\]", s.group(5)):
            if t not in ("stack", "tester"):
                planner(no, iid, f"{iid} has the tag [{t}]; the team knows only [stack] and [tester]")
        rest, n = s.group(7), NEEDS.match(s.group(7))
        if n:
            rest = n.group(2)
        if rest.startswith("needs:"):
            planner(no, iid, f"{iid}: write 'needs: <id>, <id>. <acceptance>' directly after the long dash")
        elif "needs:" in s.group(6) or "needs:" in rest:
            planner(no, iid, f"{iid}: 'needs:' belongs directly after the long dash, once")
        if len(rest.strip()) < 15:
            short.append(iid)
    for iid, wants in needs.items():
        for n in wants:
            if n == iid:
                fails.append(f"{iid} needs itself, which the team ignores; take {iid} out of its own 'needs:'")
            elif n not in seen and prefix and n.startswith(prefix):
                fails.append(f"{iid} needs {n}, which is not in this backlog; the team would ignore that and let {iid} be claimed at once")
    ring = in_a_circle(needs)
    if ring:
        fails.append(f"{', '.join(ring)} are in a circle of needs: none of those items could ever be claimed; take one of them out of a 'needs:' on the circle")
    if loose:
        one = len(loose) == 1
        warns.append(f"{len(loose)} open item{' is' if one else 's are'} not in the planner's format ({', '.join(loose[:6])}{', ...' if len(loose) > 6 else ''}): "
                     f"the team reads {'it' if one else 'them'}, but a planner must write '{FORMAT}'")
    if short:
        warns.append(f"the acceptance criterion is under 15 characters for {len(short)} item{'s' * (len(short) != 1)}: "
                     f"{', '.join(short[:6])}{' ...' if len(short) > 6 else ''}")
    workers = sum(1 for a in agents if a.split(":", 2)[1] in ("builder", "reviewer"))
    if needs and workers:
        # An item whose needs have all landed can be claimed like one without needs.
        by_id = {i["id"]: i for i in parse(text)}
        startable = sum(1 for iid in needs if not by_id[iid]["tester"] and not unmet(by_id[iid], by_id))
        if startable < workers:
            warns.append(f"only {startable} item{'s' * (startable != 1)} can be claimed at the start, for {workers} builders and reviewers; "
                         "the others would wait: leave 'needs:' out of more items, or start fewer agents")
    return fails, warns


def in_a_circle(needs):
    """The ids on one circle of needs, in the order they need each other, or None."""
    state, path = {}, []

    def visit(i):
        if state.get(i) == 1:
            return path[path.index(i):]
        if state.get(i) == 2:
            return None
        state[i] = 1
        path.append(i)
        for n in needs.get(i, ()):
            if n in needs and n != i:
                hit = visit(n)
                if hit:
                    return hit
        path.pop()
        state[i] = 2
        return None
    for i in needs:
        hit = visit(i)
        if hit:
            return hit
    return None


def lint_lines(text, name, goal_size, agents, strict=True, most=8):
    """The lint as doctor lines; True if nothing failed."""
    fails, warns = lint(text, name, goal_size, agents, strict)
    for f in fails[:most]:
        print(f"FAIL backlog format: {f}")
    if len(fails) > most:
        print(f"FAIL backlog format: and {len(fails) - most} more")
    for w in warns:
        print(f"warn backlog format: {w}")
    if not fails and not warns:
        print(f"ok backlog format: every open item in {name} is in the team's format")
    return not fails


def doctor(name, goal_size, strict, agents):
    text = sys.stdin.read()
    items = parse(text)
    todo = [i for i in items if not i["done"]]
    if todo:
        print(f"ok backlog: {name} on main has {len(todo)} open item{'s' * (len(todo) != 1)}")
    else:
        print(f"FAIL backlog: {name} on main has no open item, so the agents would have nothing to claim; "
              "add items ('- [ ] c1-001 (area, M, P0): Title — acceptance') and commit them on main")
    lint_lines(text, name, goal_size, agents, strict)
    if agents:
        cover, named, warned = set(), {}, False
        for a in agents:
            who, kind, lanes = a.split(":", 2)
            lanes = {l for l in lanes.split(",") if l} or {"*"}
            if kind in ("builder", "reviewer"):
                cover |= lanes
            for l in lanes - {"*"}:
                named.setdefault(l, []).append(who)
        # [tester] items are the integrator's whatever their area, and "-" is an item without an area.
        wanted = {}
        for i in todo:
            if not i["tester"] and i["area"] != "-":
                wanted[i["area"]] = wanted.get(i["area"], 0) + 1
        for area, n in sorted(wanted.items()):
            if "*" not in cover and area not in cover:
                warned = True
                print(f"warn coverage: area '{area}' has {n} open item{'s' * (n != 1)} but no builder or reviewer has that lane "
                      "(or *): they are taken only when an agent's own lanes are empty; add the lane to an agent in the roster")
        areas = sorted({i["area"] for i in items} - {"-"})
        for lane, who in sorted(named.items()):
            if lane not in areas:
                warned = True
                print(f"warn coverage: lane '{lane}' ({', '.join(who)}) has no item in the backlog, likely a typo; "
                      f"the backlog's areas are: {', '.join(areas) or 'none'}")
        if not warned:
            print("ok coverage: a builder or reviewer covers every area with open items, and every lane has items")
    print(f"stack {sum(i['stack'] for i in todo)}")
    return 0


def add(text, prefix, new):
    """Print a backlog line for each new item, numbered on from the highest id with this prefix."""
    numbered = re.compile(re.escape(prefix) + r"-(\d+)")
    n = max((int(m.group(1)) for m in (numbered.match(i["id"]) for i in parse(text)) if m), default=0)
    lines = []
    for entry in new:
        entry = entry.strip()
        m = NEW.fullmatch(entry)
        if not m or len(entry.splitlines()) != 1:  # a second line would not belong to the item
            sys.exit(f"bad item: {entry}\n  an item looks like: core, S, P1: Title — acceptance criterion\n"
                     "  (an area without spaces, the size S, M or L, the priority P0, P1 or P2, then [stack] or\n"
                     "  [tester] if it needs one, the title, a long dash between spaces and the criterion)")
        area, size, prio, tag, title, criterion = m.groups()
        marker = STATE.search(f"{title} {criterion}")
        if marker:
            sys.exit(f'bad item: {entry}\n  "{marker.group()}" in the title or criterion would be read as the item\'s state or lane\n'
                     "  (done, blocked, live stack, integrator only): word it differently")
        n += 1
        lines.append(f"- [ ] {prefix}-{n:03d} ({area}, {size}, {prio}){tag or ''}: {title} — {criterion}")
    print("\n".join(lines))
    return 0


def wontfix(text, iid, reason):
    """Print the backlog with the open item marked WONTFIX(<reason>), which parse() reads as done."""
    reason = reason.strip()
    if len(reason.splitlines()) != 1:
        sys.exit("give the reason as one line of text")
    lines = text.splitlines(keepends=True)
    for at, line in enumerate(lines):
        m = ITEM.match(line)
        if m and m.group(2) == iid:
            break
    else:
        sys.exit(f"{iid} is not in the backlog")
    if parse(line)[0]["done"]:
        sys.exit(f"{iid} is already done: {line.strip()[:120]}")
    lines[at] = line.replace(f"- [ ] {iid}", f"- [x] {iid} WONTFIX({reason})", 1)
    sys.stdout.write("".join(lines))
    return 0


class Caller(NamedTuple):
    """Who asks. `role` is <caller> above: worker, integrator or solo."""
    me: str
    lanes: str
    role: str
    cap: int


class Look:
    """The backlog and the board as the caller finds them."""

    def __init__(self, text, team_dir, caller):
        self.lanes = [l for l in caller.lanes.split(",") if l] or ["*"]
        self.lanes_text = ", ".join("any other area" if l == "*" else l for l in self.lanes)
        items = parse(text)
        self.by_id = {i["id"]: i for i in items}
        self.claims, queued = board(team_dir)
        self.full = set() if caller.role != "worker" else busy_areas(items, self.claims, queued, caller.me, caller.cap)
        # What the caller could claim right now, its first lane first, and within a lane
        # the highest priority first, then backlog order (`add` puts new items at the end of the file).
        self.open_items = [i for i in items if not i["done"]]
        self.rows, self.waiting, self.blocked, self.held = [], 0, 0, 0
        for it in self.open_items:
            # A line `check` never accepts must not hold back a later lane: an id listed again further
            # down (check goes by the last line) or one that `claim` rejects as no item id.
            if self.by_id[it["id"]] is not it or not CLAIMABLE_ID.match(it["id"]):
                pass
            elif it["id"] in self.claims:
                self.held += 1
            elif it["blocked"]:
                self.blocked += 1
            elif not_for(it, caller.role):
                pass
            elif unmet(it, self.by_id) or it["area"] in self.full:
                self.waiting += 1
            else:
                self.rows.append(it)
        self.rows.sort(key=lambda it: (self.rank(it), it["prio"]))

    def rank(self, item):
        if item["area"] in self.lanes:
            return self.lanes.index(item["area"])
        return self.lanes.index("*") if "*" in self.lanes else len(self.lanes)


def check(text, team_dir, caller, item):
    """Whether the caller may claim an item: (its area, ""), or ("", why not). Both are "" for one that is
    not in the backlog (e.g. an ad-hoc fix): there is nothing to check."""
    look = Look(text, team_dir, caller)
    it = look.by_id.get(item)
    if it is None:
        return "", ""
    if it["done"]:
        return "", f"{item} is already DONE on main; pick another item (T todo)"
    why = not_for(it, caller.role)
    if why:
        return "", f"{item} {why}; pick another item (T todo)"
    u = unmet(it, look.by_id)
    if u:
        return "", f"{item} needs {', '.join(u)}, not DONE on main yet; pick another item (T todo)"
    if it["area"] in look.full:
        return "", f"area '{it['area']}' already has {caller.cap} items being built (the cap); pick another item (T todo)"
    # An item someone holds is left to the claim itself, which says who holds it.
    if item not in look.claims and look.rows and look.rank(look.rows[0]) < look.rank(it):
        first = look.rows[0]
        return "", (f"{item} is in area '{it['area']}', and your lanes ({look.lanes_text}) put area '{first['area']}' first: "
                    f"take {first['id']} first (T todo)")
    return it["area"], ""


def todo(text, team_dir, caller, count=False):
    """What the caller can claim, as `T todo` shows it; with `count`, how many items of its first lane that has any."""
    look = Look(text, team_dir, caller)
    if not look.open_items:
        return "backlog finished: no open items"
    now = [it for it in look.rows if look.rank(it) == look.rank(look.rows[0])]
    later = look.rows[len(now):]
    if count:
        return str(len(now))
    out = [f"open: {len(look.open_items)}  claimed or queued: {look.held}  waiting on needs or a full area: {look.waiting}  blocked: {look.blocked}"]

    def show(rows):
        for it in rows[:10]:
            out.append(f"  {it['id']:<10} {it['area']:<12} {it['info']:<8} {it['title'][:70]}")
        if len(rows) > 10:
            out.append(f"  ... and {len(rows) - 10} more")
    if look.full:
        out.append(f"areas at the cap of {caller.cap}: {', '.join(sorted(look.full))}")
    if caller.role == "integrator":
        out.append("yours are the items tagged [tester] or [stack]: builders take the rest")
    if look.lanes == ["*"]:
        out.append("claimable now (highest priority first):")
    elif now and look.rank(now[0]) == len(look.lanes):
        out.append(f"claimable now (nothing in your lanes: {look.lanes_text}):")
    else:
        out.append(f"claimable now (your lanes, in order: {look.lanes_text}):")
    show(now)
    if later:
        out.append("claimable later, lane by lane (T claim refuses these while an earlier lane has an item for you):")
        show(later)
    if not look.rows and caller.role == "worker":
        out.append("nothing claimable right now: review (T review) or wait (T wait)")
    elif not look.rows:
        out.append("nothing claimable right now: check the queue (T queue, T next) or wait (T wait)")
    return "\n".join(out)


def main():
    if sys.argv[1:2] == ["doctor"]:
        return doctor(sys.argv[2], int(sys.argv[3]), sys.argv[4] == "1", sys.argv[5:])
    if sys.argv[1:2] == ["lint"]:
        return 0 if lint_lines(sys.stdin.read(), sys.argv[2], int(sys.argv[3]), sys.argv[5:], sys.argv[4] == "1", most=40) else 1
    if sys.argv[1] == "add":
        return add(sys.stdin.read(), sys.argv[2], sys.argv[3:])
    if sys.argv[1] == "wontfix":
        sys.stdin.reconfigure(newline="")  # the other lines go back out exactly as they came in
        return wontfix(sys.stdin.read(), *sys.argv[2:4])
    mode, team_dir, me, lanes, role, cap = sys.argv[1:7]
    text, caller = sys.stdin.read(), Caller(me, lanes, role, int(cap or 0))
    if mode == "check":
        area, why = check(text, team_dir, caller, sys.argv[7])
        if why:
            sys.exit(why)
        if area:
            print(area)
    else:
        print(todo(text, team_dir, caller, "--count" in sys.argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
