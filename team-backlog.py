#!/usr/bin/env python3
"""Backlog helper for auto-team.sh (reads the backlog on stdin).

  team-backlog.py todo  <team-dir> <me> <lanes> <is-integrator> <area-cap> [--count]
  team-backlog.py check <team-dir> <me> <lanes> <is-integrator> <area-cap> <item>
  team-backlog.py add <id-prefix> <new item>...     prints the lines to append, with the next free ids
  team-backlog.py wontfix <item> <reason>           prints the backlog with that open item closed

Backlog lines look like
  - [ ] c1-015 (connectors, M, P0) [stack]: Title — needs: c1-012. Acceptance ...
The first field in the parentheses is the item's area (its module lane). `needs:` lists items that
must be DONE ([x]) first. [tester] items belong to the integrator. A new item is a line without its
checkbox and id ("connectors, M, P0 [stack]: Title — Acceptance ..."). An item that will not be done
reads "- [x] c1-015 WONTFIX(reason) (...": it counts as DONE.
"""
import os
import re
import sys

ITEM = re.compile(r"^- \[( |x|X)\] ([A-Za-z0-9._-]+)\s*(\(([^)]*)\))?\s*(.*)$")
ID = re.compile(r"\b[A-Za-z][A-Za-z0-9]*-\d+[a-z]?\b")
NEW = re.compile(r"([A-Za-z0-9_-]+),\s*([SML]),\s*(P[012])( \[(?:stack|tester)\])?:\s*(\S.*?)\s+—\s+(\S.*)")
STATE = re.compile(r"(?:DONE|WONTFIX|BLOCKED)\(|\[(?:stack|tester)\]")  # what parse() and the lanes look for in a line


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
            "blocked": "BLOCKED(" in rest, "tester": "[tester]" in line,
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


def main():
    if sys.argv[1] == "add":
        return add(sys.stdin.read(), sys.argv[2], sys.argv[3:])
    if sys.argv[1] == "wontfix":
        sys.stdin.reconfigure(newline="")  # the other lines go back out exactly as they came in
        return wontfix(sys.stdin.read(), *sys.argv[2:4])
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
