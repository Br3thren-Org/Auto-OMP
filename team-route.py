#!/usr/bin/env python3
"""Which model an agent's next session runs on, from the roster (used by auto-team.sh, auto-plan.sh).

  team-route.py check   <roster>                             exit 1 with the problem if it's invalid
  team-route.py resolve <roster> <overrides> <team-dir> <agent id>
      prints "<model>\\t<tier>\\t<reason>\\t<fallback model>"; an empty model means omp's own default

Roster lines:
  @model <fast|balanced|strong> <provider/model>       what each tier means
  @route <who> <tier | provider/model>                 who: an agent's name, a kind, *, planner or architect, or
                                                       what the claimed item is: size:L prio:P0 area:core tag:stack
  @fallback <tier> <provider/model>                    use this if the tier's model isn't available
  @escalate-after N                                    rejections of an item before its author works it on
                                                       the strong tier (default 1; 0: never)
The first that applies wins: an override (auto-team.sh route), escalation, the claimed item's rules (the
last matching line), the agent's name, its kind, *. Without @model and @route lines every agent uses
omp's default model. The planner and the architect (auto-team.sh architect) are no agents of the team:
only their own line applies to them, and an architect without one uses the planner's.
"""
import importlib.util
import os
import re
import sys

TIERS = ("fast", "balanced", "strong")
KINDS = ("integrator", "builder", "reviewer", "auditor", "gatekeeper")
MODEL = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+-]+$")
_spec = importlib.util.spec_from_file_location("team_backlog", os.path.join(os.path.dirname(os.path.abspath(__file__)), "team-backlog.py"))
backlog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backlog)


def load(path):
    """The roster's agents (the integrator first, with id "tester") and its routing lines."""
    r = {"agents": [], "model": {}, "fallback": {}, "route": [], "escalate": 1}
    errors = []
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [l.split("#")[0].strip() for l in f]
    for l in lines:
        if not l:
            continue
        if not l.startswith("@"):
            p = [x.strip() for x in l.split("|", 3)] + [""] * 3
            a = {"id": "tester" if p[1] == "integrator" else p[0], "name": p[0], "kind": p[1], "lanes": p[2] or "*"}
            r["agents"].insert(0, a) if p[1] == "integrator" else r["agents"].append(a)
            continue
        w = l[1:].split()
        key, args = w[0] if w else "", w[1:]
        if key in ("model", "fallback"):
            if len(args) != 2 or args[0] not in TIERS or not MODEL.match(args[1]):
                errors.append(f"'{l}': write @{key} fast|balanced|strong <provider/model>")
            else:
                r[key][args[0]] = args[1]
        elif key == "route":
            if len(args) != 2 or not (args[1] in TIERS or MODEL.match(args[1])):
                errors.append(f"'{l}': write @route <who> fast|balanced|strong, or a <provider/model>")
            else:
                r["route"].append(tuple(args))
        elif key == "escalate-after":
            if len(args) != 1 or not args[0].isdigit():
                errors.append(f"'{l}': write @escalate-after <number>")
            else:
                r["escalate"] = int(args[0])
    names = {a["name"] for a in r["agents"]} | {"tester"}
    for who, to in r["route"]:
        if to in TIERS and to not in r["model"]:
            errors.append(f"'@route {who} {to}' needs an '@model {to} <provider/model>' line")
        if who not in names and who not in KINDS and who not in ("*", "planner", "architect") and not re.match(r"^(size|prio|area|tag):\S+$", who):
            errors.append(f"'@route {who}': no agent, kind or item rule (size: prio: area: tag:) is called that")
    for t in r["fallback"]:
        if t not in r["model"]:
            errors.append(f"'@fallback {t}' needs an '@model {t} <provider/model>' line")
    return r, errors


def read(*parts):
    try:
        with open(os.path.join(*parts), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def in_progress(team_dir, agent):
    """The agent's claimed items that aren't queued, oldest first, as (item, rejections, backlog line)."""
    claims, queued = backlog.board(team_dir)
    mine = [i for i, c in claims.items() if c["owner"] == agent and i not in queued]
    def age(i):
        try:
            return os.path.getmtime(os.path.join(team_dir, "claims", i, "owner"))
        except OSError:
            return 0
    return [(i, int(read(team_dir, "rejects", i) or 0), read(team_dir, "claims", i, "line")) for i in sorted(mine, key=age)]


def matches(rule, line):
    key, _, val = rule.partition(":")
    items = backlog.parse(line)
    if not items:
        return False
    it, info = items[0], items[0]["info"].split()
    return {"size": val in info, "prio": val in info, "area": val == it["area"], "tag": f"[{val}]" in line}.get(key, False)


def resolve(r, overrides, team_dir, agent_id):
    def out(to, reason):
        if to in TIERS:
            return r["model"].get(to, ""), to, reason, r["fallback"].get(to, "")
        return to, "override", reason, ""
    for l in read(overrides).splitlines():
        who, _, to = l.partition("\t")
        if who == agent_id and (to in r["model"] or MODEL.match(to)):
            return out(to, "set by hand (auto-team.sh route)")
    rules = dict(r["route"])
    # A roster may call one of its own agents "architect": that one is routed like any other agent.
    if agent_id == "planner" or (agent_id == "architect" and all(a["id"] != "architect" for a in r["agents"])):
        for who in ((agent_id, "planner") if agent_id == "architect" else ("planner",)):
            if who in rules:
                return out(rules[who], f"@route {who}")
        return "", "default", "no @route line applies", ""
    work = in_progress(team_dir, agent_id)
    if r["escalate"] and "strong" in r["model"]:
        for item, n, _ in work:
            if n >= r["escalate"]:
                return out("strong", f"escalated: {item} was rejected {n}x")
    for item, _, line in work[:1]:
        hits = [(w, to) for w, to in r["route"] if ":" in w and matches(w, line)]
        if hits:
            return out(hits[-1][1], f"@route {hits[-1][0]} ({item})")
    a = next((a for a in r["agents"] if a["id"] == agent_id), {"name": agent_id, "kind": ""})
    for who in (a["name"], a["id"], a["kind"], "*"):
        if who in rules:
            return out(rules[who], f"@route {who}")
    return "", "default", "no @route line applies", ""


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "check":
        errors = load(a[1])[1]
        if errors:
            sys.exit("roster: " + "\n  ".join(errors))
    elif len(a) == 5 and a[0] == "resolve":
        print("\t".join(resolve(load(a[1])[0], a[2], a[3], a[4])))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
