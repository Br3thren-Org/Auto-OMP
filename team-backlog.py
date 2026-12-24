#!/usr/bin/env python3
"""Backlog helper for auto-team.sh (reads the backlog on stdin).

  team-backlog.py todo  <team-dir> <me> <lanes> <is-integrator> <area-cap> [--count]
  team-backlog.py check <team-dir> <me> <lanes> <is-integrator> <area-cap> <item>
  team-backlog.py doctor <backlog name> [<agent>:<kind>:<lanes> ...]
      what auto-team.sh doctor reports about the backlog, one "<ok|warn|FAIL> <text>" line each, then
      "stack <number of open [stack] items>". Without agents (no roster) the lanes aren't checked.

Backlog lines look like
  - [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance ...
The first field in the parentheses is the item's area (its module lane). `needs:` lists items that
must be DONE ([x]) first. [tester] items belong to the integrator.
"""
import os
import re
import sys

ITEM = re.compile(r"^- \[( |x|X)\] ([A-Za-z0-9._-]+)\s*(\(([^)]*)\))?\s*(.*)$")
ID = re.compile(r"\b[A-Za-z][A-Za-z0-9]*-\d+[a-z]?\b")


def parse(text):
    items = []
    for line in text.splitlines():
        m = ITEM.match(line)
        if not m:
            continue
        mark, iid, _, meta, rest = m.groups()
        parts = [p.strip() for p in (meta or "").split(",")]
        area = re.sub(r"\s*\[.*", "", parts[0]) if parts and parts[0] else "-"
        info = " ".join(re.sub(r"\[.*?\]", "", p).strip() for p in parts[1:]).strip()
        title = re.sub(r"^(\[[a-z]+\]\s*)*:?\s*", "", rest)
        title = re.split(r"\s+—\s+", title, maxsplit=1)[0]
        needs = []
        n = re.search(r"needs:\s*(.+?)(?:\.(?:\s|$)|$)", line)
        if n:
            needs = ID.findall(n.group(1))
        done = mark in "xX" or bool(re.search(r"\b(DONE|WONTFIX)\(", rest))
        items.append({
            "id": iid, "area": area, "info": info, "title": title, "needs": needs, "done": done,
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
                with open(os.path.join(d, f)) as fh:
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


def doctor(name, agents):
    items = parse(sys.stdin.read())
    todo = [i for i in items if not i["done"]]
    if todo:
        print(f"ok backlog: {name} on main has {len(todo)} open item{'s' * (len(todo) != 1)}")
    else:
        print(f"FAIL backlog: {name} on main has no open item, so the agents would have nothing to claim; "
              "add items ('- [ ] c1-001 (area, M, P0): Title — acceptance') and commit them on main")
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


def main():
    if sys.argv[1:2] == ["doctor"]:
        return doctor(sys.argv[2], sys.argv[3:])
    mode, team_dir, me, lanes, integ, cap = sys.argv[1:7]
    integ, cap = integ == "1", int(cap or 0)
    lanes = {l for l in lanes.split(",") if l}
    every = not lanes or "*" in lanes
    items = parse(sys.stdin.read())
    by_id = {i["id"]: i for i in items}
    claims, queued = board(team_dir)
    full = set() if integ else busy_areas(items, claims, queued, me, cap)

    if mode == "check":
        iid = sys.argv[7]
        it = by_id.get(iid)
        if it is None:
            return 0  # not a backlog item (e.g. an ad-hoc fix): nothing to check
        if it["done"]:
            sys.exit(f"{iid} is already DONE on main; pick another item (T todo)")
        if it["tester"] and not integ:
            sys.exit(f"{iid} is tagged [tester]: only the integrator may do it; pick another item (T todo)")
        u = unmet(it, by_id)
        if u:
            sys.exit(f"{iid} needs {', '.join(u)}, not DONE on main yet; pick another item (T todo)")
        if it["area"] in full:
            sys.exit(f"area '{it['area']}' already has {cap} items being built (the cap); pick another item (T todo)")
        print(it["area"])
        return 0

    open_items = [i for i in items if not i["done"]]
    if not open_items:
        print("backlog finished: no open items")
        return 0
    mine, other, waiting, blocked, held = [], [], 0, 0, 0
    for it in open_items:
        if it["id"] in claims:
            held += 1
            continue
        if it["blocked"]:
            blocked += 1
            continue
        if it["tester"] and not integ:
            continue
        if unmet(it, by_id) or it["area"] in full:
            waiting += 1
            continue
        (mine if every or it["area"] in lanes else other).append(it)
    if "--count" in sys.argv:
        print(len(mine) + len(other))
        return 0

    def show(rows):
        for it in rows[:10]:
            print(f"  {it['id']:<10} {it['area']:<12} {it['info']:<8} {it['title'][:70]}")
        if len(rows) > 10:
            print(f"  ... and {len(rows) - 10} more")
    print(f"open: {len(open_items)}  claimed or queued: {held}  waiting on needs or a full area: {waiting}  blocked: {blocked}")
    if full:
        print(f"areas at the cap of {cap}: {', '.join(sorted(full))}")
    if every:
        print("claimable now (highest priority first):")
        show(mine)
    else:
        print(f"claimable in your lanes ({', '.join(sorted(lanes))}):")
        show(mine)
        print("claimable in other lanes (take these only when yours has none):")
        show(other)
    if not mine and not other:
        print("nothing claimable right now: review (T review) or wait (T wait)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
