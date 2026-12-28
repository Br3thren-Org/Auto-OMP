#!/usr/bin/env python3
"""Does a checkout's auto-team.sh behave as another's? For the move of the team commands from bash to
Python: both run the same steps in environments of their own, and every status, output and file is compared.

  tests/compare.py <old checkout> [<new checkout>] [--only <scenario>] [--list]

The new checkout is this one unless another is named. Status 1 if anything differs.
"""
import argparse
import difflib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, Env  # noqa: E402

TEAM = """lead | integrator | * | Owns main
coder1 | builder | core,ui | Coder
coder2 | builder | * | Coder: ünï
scout | reviewer | * | Reads
eyes | auditor | * | Looks back
keeper | gatekeeper | * | Fast lane
@fast-gate true
"""
ITEMS = ["c1-001 (core, S, P0): First — works", "c1-002 (core, M, P1): Second — needs: c1-001. Works",
         "c1-003 (api, L, P0) [stack]: Third — works", "c1-004 (ui, S, P2) [tester]: Fourth — works",
         "c1-005 (docs, S, P0): Fünfter 'item' \"x\" — works", "c1-006 (api, S, P1): Sixth BLOCKED(key) — works",
         "c1-007 (api, S, P0): Seventh — works"]
NEW = "git switch -q -c team/{0} main && echo {0} >{1} && git add -A && git commit -qm '{0}'"


def new(item, path=None):
    return NEW.format(item, path or f"{item}.txt")


HAND_IN = [("coder1", "T claim c1-001"), ("coder1", new("c1-001")), ("coder1", "T submit c1-001 'first note'")]
# name: (what the roster has besides TEAM, the steps). A step is who acts and what they type; T is the
# team tool. A roster given as a string that starts with "=" replaces TEAM.
SCENARIOS = {
    "claims": ("", [
        ("coder1", "T todo"), ("coder2", "T todo"), ("lead", "T todo"), ("scout", "T todo"), ("coder1", "T claims; T mine"),
        ("coder1", "T claim; T claim --help; T claim ../x; T claim .x; T claim ''; T release; T release -x"),
        ("coder1", "T claim c1-007"), ("coder1", "T claim c1-002"), ("coder1", "T claim c1-004"), ("lead", "T claim c1-001"),
        ("coder1", "T claim c1-001"), ("coder2", "T claim c1-001"), ("coder1", "T claim c1-001"), ("lead", "T claim c1-004"),
        ("coder2", "T claim adhoc-fix"), ("coder2", "mkdir -p a/b && cd a/b && T claim c1-005 && T mine && T todo"),
        ("coder1", "T todo; T claims; T mine"), ("coder2", "T release c1-005; T release c1-005; T release nothing; T claims"),
        ("coder2", "T claim c1-006"), ("coder1", "git switch -q -c team/c1-001 main && T claim c1-005"),
        ("coder2", "rm ../app/.git/auto-team/claims/c1-001/owner; T claims 2>/dev/null; T claim c1-001"),
    ]),
    "part-of-an-id": ("", [*HAND_IN, ("lead", "T accept 001"), ("coder1", "T mine")]),
    "briefs": ("", [
        ("lead", "git switch -q --detach main && mkdir -p docs/goals/roles && printf 'How to\\n\\nwork core' >docs/goals/roles/core.md && git add -A"
                 " && git commit -qm brief && git update-ref refs/heads/main HEAD && git switch -q -C team/batch"),
        ("coder1", "T claim c1-001"), ("coder2", "T claim c1-007"),
    ]),
    "hand-in": ("", [
        ("coder1", "T submit; T submit c1-001; T submit c1-001 x"), ("coder1", "T claim c1-001 >/dev/null; git switch -q -c wip main; T submit c1-001 x"),
        ("coder1", "git switch -q -c team/c1-001 main; T submit c1-001 x"), ("coder1", "echo a >a && git add a && T submit c1-001 x"),
        ("coder1", "git commit -qm a && echo b >>a && T submit c1-001 x"), ("coder1", "git checkout -q a && echo stray >stray && T submit c1-001 $'two\\nlines % \\\\n \"q\" ü'"),
        ("coder1", "T queue; T mine; T next; T review; T claims"), ("coder1", "T submit c1-001 'once more'; ls ../app/.git/auto-team/ready | wc -l"),
        ("coder2", "T reviewed c1-001 x; T review"), ("coder2", "T queue; T mine; T review"), ("scout", "T review"),
        ("coder2", "T reviewed; T reviewed c1-001; T reviewed c1-009 x; git switch -q -c review/c1-001 team/c1-001 && echo c >c && T reviewed c1-001 'fine'"),
        ("coder2", "git add c && T reviewed c1-001 x; git commit -qm c && T reviewed c1-001 $'fine\\nso far'; T queue; T mine; T next"),
        ("lead", "T review; T next; T accept; T accept c1-009; T accept c1-001; T accept c1-001; T queue; T next; T claims"),
    ]),
    "behind-main": ("", [*HAND_IN,
        ("lead", "git switch -q --detach main && echo n >n && git add n && git commit -qm n && git update-ref refs/heads/main HEAD && git switch -q team/batch"),
        ("coder1", "T submit c1-001 again"), ("coder2", "T review >/dev/null; git switch -q -c review/c1-001 team/c1-001; T reviewed c1-001 x"),
        ("coder2", "git rebase -q main; T reviewed c1-001 x; T queue"),
    ]),
    "rejections": ("", [*HAND_IN,
        ("scout", "T reject; T reject c1-001; T reject c1-001 \"it's $wrong %s \\\\t\"; T reject c1-001 again"), ("coder1", "T mine; T inbox; T inbox"),
        ("coder1", "T submit c1-001 two"), ("lead", "T reject c1-001 'conflicts with main: a'"), ("coder1", "T submit c1-001 three"),
        ("lead", "T reject c1-001 ''"), ("coder1", "T inbox; T submit c1-001 four"), ("lead", "T accept c1-001"),
    ]),
    "messages": ("", [
        ("coder1", "T tell; T tell coder2; T tell nobody hi; T tell coder2 $'a\\nb'; T tell integrator 'x %d'; T tell tester y; T tell lead z; T tell coder1 self"),
        ("coder2", "T wait; T inbox; T inbox"), ("lead", "T wait; T inbox"), ("coder1", "T inbox; T tell coder2 $'bad \\xff byte'"),
        ("coder2", "T inbox | tail -n +2 | od -c"),
    ]),
    "audit": ("", [("eyes", "T wait"), ("eyes", "T audit"), ("eyes", "T audited; T audit; T wait"),
        ("lead", "git switch -q --detach main && echo n >n && git add n && git commit -qm 'n 1' && git update-ref refs/heads/main HEAD && git switch -q team/batch"),
        ("eyes", "T wait; T audit; T audited")]),
    "waiting": ("", [(w, "T wait") for w in ("coder1", "coder2", "scout", "eyes", "keeper", "lead")] + HAND_IN +
        [(w, "T wait") for w in ("coder1", "coder2", "scout", "keeper", "lead")] +
        [("scout", "T review >/dev/null; git switch -q -c review/c1-001 team/c1-001 && T reviewed c1-001 ok"), ("keeper", "T wait; T queue"), ("lead", "T wait"),
         ("coder2", "T claim c1-003"), ("coder2", new("c1-003")), ("coder2", "T submit c1-003 live"), ("lead", "T wait; T queue"), ("keeper", "T wait"),
         ("coder1", "mkdir -p sub && cd sub && T wait")]),
    "batch": ("@batch-cap 0\n", [*HAND_IN, ("lead", "git merge -q --no-ff -m 'Merge c1-001' team/c1-001; T queue"), ("lead", "git merge -q --no-ff -m 'Merge main' main; T queue")]),
    "protect": ("@protect Makefile ops/  # not these\n@protect 'odd name'\n@protect conf\n", [
        ("lead", "git switch -q --detach main && mkdir ops && echo 1 >Makefile && echo 1 >ops/a && git add -A && git commit -qm ops && git update-ref refs/heads/main HEAD && git switch -q -C team/batch"),
        ("coder1", "T claim c1-001 >/dev/null; git switch -q -c team/c1-001 main && echo 2 >>Makefile && git commit -qam m && T submit c1-001 x"),
        ("coder1", "git checkout -q main -- Makefile && git commit -qm back && mkdir -p src && echo x >src/x && git add src && git commit -qm src && cd src && T submit c1-001 fine"),
        ("coder2", "T review >/dev/null; git switch -q -c review/c1-001 team/c1-001 && mkdir -p conf && for i in 1 2 3 4 5 6 7; do echo $i >conf/$i; done && git add -A && git commit -qm conf && T reviewed c1-001 x"),
        ("coder2", "git rm -q ops/a && git commit -qm gone && T reviewed c1-001 x; T queue"),
        ("lead", "git switch -q -c team/c1-004 main && chmod +x ops/a && git commit -qam mode && T submit c1-004 x"),
    ]),
    "protect-refused": ("@protect ../outside\n@render-paths ../also\n@render true\n", [*HAND_IN, ("coder2", "T review >/dev/null; git switch -q -c review/c1-001 team/c1-001; T reviewed c1-001 x"),
        ("lead", "git switch -q -c team/c1-004 main && echo 4 >4 && git add 4 && git commit -qm 4 && T submit c1-004 x")]),
    "page-check-waits": ("@render true\n@render-paths src\n", [*HAND_IN, ("scout", "T review >/dev/null; git switch -q -c review/c1-001 team/c1-001 && mkdir src && echo a >src/a && git add src && git commit -qm src && T reviewed c1-001 ok"),
        ("keeper", "T wait"), ("keeper", "echo x >../app/.git/auto-team/render-failed; T wait"), ("keeper", "touch -d '1 hour ago' ../app/.git/auto-team/render-failed; T wait")]),
    "roster-forms": ("=\n# a comment\n  Boss|integrator\n\tone | builder | ui , core|  Role | with bars  # and a comment\ntwo|builder|*,docs\n@area-cap 1 of them\n  @fast-gate   make   x  \n@fresh off".replace("Boss", "boss").replace("ui , core", "ui,core"), [
        ("one", "T todo; T claim c1-001"), ("two", "T todo; T claim c1-005; T claim c1-007"), ("lead", "T tell boss hi; T tell lead hi; T tell one hi; T inbox"), ("one", "T wait; T inbox")]),
    "no-team": ("", [("lead", "rm ~/.omp/auto-team/*.team; T todo; T claim c1-001; T tell coder1 x; T tell tester x; T wait"), ("coder1", "T todo; T queue; T inbox; T wait"), ("coder1", "T claim  c1-005")]),
    "old-team-file": ("", [("lead", "sed -i '/^ROSTER/d; $a CODERS=2' ~/.omp/auto-team/*.team; rm -r ~/.omp/auto-team/app; T tell coder2 x; cat ~/.omp/auto-team/app/roster"), ("coder1", "T todo")]),
    "no-backlog": ("", [("lead", "git switch -q --detach main && git rm -rq docs && git commit -qm none && git update-ref refs/heads/main HEAD && git switch -q -C team/batch; T todo; T claim c1-001"),
        ("coder1", "T todo; T claim any-thing; T wait"), ("coder1", new("any-thing")), ("coder1", "T submit any-thing x; T queue")]),
    "elsewhere": ("", [("lead", "cd / && T todo"), ("lead", "cd / && for c in 'claim c1-001' mine claims queue inbox 'tell a b' wait next review audit audited 'submit a b' 'release a'; do T $c; echo \"= $?\"; done"),
        ("lead", "cd .git && T claims; T todo"), ("lead", "T; echo $?; T nonsense | head -3; T help | tail -2")]),
    "pipes": ("", [("coder1", "T todo | head -1; echo ${PIPESTATUS[0]}; T claims 2>/dev/null >/dev/full; echo $?"), ("coder1", "LC_ALL=C T claim c1-001; env -u LC_ALL LANG=C \"$TEAM\" todo; LC_ALL=C T tell coder2 ü"), ("coder2", "LC_ALL=C T inbox; LC_ALL=C T claim c1-005")]),
}
OUTSIDE = "outside a repository every command now says so in the same single line"
# Two spaces below: the same command elsewhere is not meant to differ.
MEANT = {  # what was typed: why Python answers differently. Such a step is shown, and does not count.
    "cd / && T todo": OUTSIDE,
    "T accept 001": "an id is the whole id: bash took c1-001 for it",
    "T mine": "it follows from T accept 001: c1-001 is still queued",
    "T claim  c1-005": "without a recorded team bash stopped after the claim (FRESH: unbound variable) and did not show the item",
}
REPO_NAMES = {"roster-forms": "my app's ü"}  # the others are called app


def clean(text, e, who_scripts):
    """The text without what differs between any two runs: places, times, and queue entries' numbers."""
    text = text.replace(who_scripts, "<scripts>").replace(e.tmp, "<tmp>")
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", "<time>", text)
    text = re.sub(r"\b1\d{18}-", "<n>-", text)
    text = re.sub(r"^(\S*/auto-team\.sh|\S+: line \d+): line \d+:", "<bash>:", text, flags=re.M)
    return re.sub(r"(refused-\S+|render-failed|push-failed)( *\n)1\d{9}\n", r"\1\2<time>\n", text)


def files(e):
    """The board, as text: every file of the team's directory with what it says, and every branch."""
    top, out = os.path.join(e.repo, ".git/auto-team"), []
    for d, dirs, names in os.walk(top):
        dirs.sort()
        rel = os.path.relpath(d, top)
        if rel != "." and not names and not dirs:
            out.append(rel + "/")
        for n in sorted(names):
            if n != ".lock":
                with open(os.path.join(d, n), encoding="utf-8", errors="backslashreplace") as f:
                    out.append(f"{os.path.normpath(os.path.join(rel, n))}\n{f.read()}")
    return "\n".join(out) + "\n" + e.sh("git", "for-each-ref", "--format=%(refname) %(objectname)").stdout


def play(scripts, name):
    """Every step of a scenario as [what was typed, what came of it]."""
    extra, steps = SCENARIOS[name]
    dates = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    with Env(scripts, FAKE_OMP_IDLE="1", AUTO_TEAM_WAIT="0", **dates) as e:
        if name in REPO_NAMES:
            e.repo = os.path.join(e.home, REPO_NAMES[name])
            os.makedirs(e.repo)
        e.git_repo(ITEMS)
        roster = extra[1:] if extra.startswith("=") else TEAM + extra
        with open(os.path.join(e.tmp, "roster"), "w", encoding="utf-8") as f:
            f.write(roster)
        e.team("start", e.repo, "Build it", "@" + os.path.join(e.tmp, "roster"), AUTO_TEAM_PREFLIGHT="0")
        e.team("stop", e.repo)
        out = [["the team's start", clean(files(e), e, e.scripts)]]
        for who, line in steps:
            cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
            r = e.sh("bash", "-c", 'T() { "$TEAM" "$@"; }\n' + line, cwd=cwd, check=False, TEAM=os.path.join(e.scripts, "auto-team.sh"))
            said = f"status {r.returncode}\n--- stdout\n{r.stdout}--- stderr\n{r.stderr}--- files\n{files(e)}"
            out.append([f"{who}: {line}", clean(said, e, e.scripts)])
    return out


def why(step):
    """Why this step's difference is meant, or None."""
    typed = step.partition(": ")[2]
    return OUTSIDE if typed.startswith("cd / && ") else MEANT.get(typed)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("old")
    p.add_argument("new", nargs="?", default=ROOT)
    p.add_argument("--only", action="append", choices=SCENARIOS)
    p.add_argument("--list", action="store_true", help="show what the old one does, step by step")
    a = p.parse_args()
    bad = steps = 0
    for name in a.only or SCENARIOS:
        old = play(a.old, name)
        if a.list:
            print("\n".join(f"### {name}: {what}\n{said}" for what, said in old))
            continue
        differ = [(what, x, y) for (what, x), (_, y) in zip(old, play(a.new, name)) if x != y]
        meant = [d for d in differ if why(d[0])]
        differ = [d for d in differ if not why(d[0])]
        steps += len(old)
        bad += len(differ)
        print(f"{'ok  ' if not differ else 'DIFF'} {name}: {len(old)} steps" + (f", {len(differ)} differ" if differ else ""), flush=True)
        for what, x, y in meant + differ[:3]:  # the later ones usually follow from the first
            print(f"  meant, {why(what)}: {what}" if why(what) else f"  at: {what}")
            print("".join("    " + l + "\n" for l in difflib.unified_diff(x.splitlines(), y.splitlines(), "old", "new", lineterm="", n=1)), end="")
    if not a.list:
        print(f"{steps} steps, {bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
