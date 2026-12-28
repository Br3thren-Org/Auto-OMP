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
    path = path or f"{item}.txt"
    return NEW.format(item, path).replace("&& echo", f"&& mkdir -p {os.path.dirname(path)} && echo") if "/" in path else NEW.format(item, path)


def ready(item, coder="coder1", path=None, reviewer="scout"):
    """The steps that bring an item into the queue with its review."""
    return [(coder, f"T claim {item} >/dev/null 2>&1; {new(item, path)} && T submit {item} 'made {item}'"),
            (reviewer, f"T review >/dev/null; git switch -q -c review/{item} team/{item} && T reviewed {item} ok")]


def on_main(change):
    """What the integrator types to commit a change on main without having main checked out."""
    return f"git switch -q --detach main && {change} && git add -A && git commit -qm main && git update-ref refs/heads/main HEAD && git switch -q -C team/batch"


# Longer than a second: a landing's log is named after the second it began in.
GATE = "@fast-gate sleep 1.1; echo gate in $(ls | tr '\\n' ' '); [ ! -e bad.txt ]\n@gate-retries 0\n"
RENDER = GATE + "@render bash ~/render.sh\n@render-paths site/\n"
SAYS = "printf '%s\\n' '{0}' >~/render.sh"  # what the page check does from now on
HAND_IN = [("coder1", "T claim c1-001"), ("coder1", new("c1-001")), ("coder1", "T submit c1-001 'first note'")]
# name: (what the roster has besides TEAM, the steps). A step is who acts and what they type; T is the
# team tool. A roster given as a string that starts with "=" replaces TEAM.
SCENARIOS = {
    "claims": ("", [
        ("coder1", "T todo"), ("coder2", "T todo"), ("lead", "T todo"), ("scout", "T todo"), ("coder1", "T claims; T mine"),
        ("coder1", "T claim; T claim --help; T claim ../x; T claim .x; T claim ''; T release; T release -x"),
        ("coder1", "T claim c1-007"), ("coder1", "T claim c1-002"), ("coder1", "T claim c1-004"), ("lead", "T claim c1-001"),
        ("coder1", "T claim c1-001"), ("coder2", "T claim c1-001"), ("coder1", "T claim c1-001"), ("lead", "T claim c1-004"),
        ("coder2", "T claim adhoc-fix"), ("coder2", "T claim c1-005 && T mine && T todo"),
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
    "below-the-top": ("", [("coder2", "mkdir -p a/b && cd a/b && T claim c1-002; T todo; T claims")]),
    "heavy": ("", [
        ("lead", "T heavy; T heavy true; echo $?; T heavy sh -c 'echo out; echo err >&2; exit 7'; echo $?; echo in | T heavy cat; T heavy no-such-program; echo $?"),
        ("lead", "T heavy sh -c 'kill -9 $$'; echo $?; T heavy sh -c 'kill -15 $$'; echo $?; T heavy printf '%s|' 'a b' '' $'c\\nd' $'\\xff' | od -c"),
        ("coder1", "mkdir -p sub && cd sub && T heavy pwd; T heavy nice; ls ../../app/.git/auto-team/slots"), ("coder1", "AUTO_TEAM_HEAVY_SLOTS=1 T heavy true; echo $?"),
        ("lead", "cd / && T heavy true")]),
    "land": (GATE, [
        ("coder1", "T land; T land-batch; T land c1-001"), ("keeper", "T land; T land --only; T land c1-001; T land ../x; T land-batch"),
        *ready("c1-001"), *ready("c1-005", "coder2"), *ready("c1-003", "coder2"), ("coder1", new("c1-007") + " && T submit c1-007 x"),
        ("keeper", "T land c1-007"), ("keeper", "T land c1-001 c1-003"), ("keeper", "T land c1-001 c1-009"), ("keeper", "echo x >>docs/goals/cycle-1/BACKLOG.md; T land; git checkout -q ."),
        ("keeper", "mkdir -p sub && cd sub && echo mine >note && T land"), ("keeper", "git status -sb; T queue; T land; T claims"), ("coder1", "T todo; T mine; T inbox"),
        ("lead", "T land c1-007; T land c1-003; T claims")]),
    "land-some": (GATE + "@land-max 2\n", [*ready("c1-001"), *ready("c1-005", "coder2"), *ready("c1-007", "coder2"), ("keeper", "T land"), ("keeper", "T land --only c1-007 c1-007")]),
    "land-a-failure": (GATE.replace("retries 0", "retries 1"), [*ready("c1-001"), *ready("c1-005", "coder2", "bad.txt"), *ready("c1-007", "coder2"), *ready("adhoc", "coder1"),
        ("keeper", "T land"), ("keeper", "T queue; T reject c1-005 'bad.txt breaks the gate'"), ("keeper", "T land")]),
    "land-main-fails": (GATE, [("lead", on_main("echo x >bad.txt")), *ready("c1-001"), *ready("c1-005", "coder2"), *ready("c1-007", "coder2"), ("keeper", "T land"), ("keeper", "T land --only c1-001")]),
    "land-conflicts": (GATE, [*ready("c1-001", path="same.txt"), *ready("c1-005", "coder2", "same.txt"), *ready("c1-007", "coder2"), ("keeper", "T land"), ("keeper", "T land"), ("lead", "T land")]),
    "land-in-the-batch": (GATE, [*ready("c1-001"), *ready("c1-005", "coder2"), ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001"), ("keeper", "T land"), ("keeper", "T land c1-001"),
        ("lead", "git switch -q --detach && git switch -q main; T land-batch"), ("keeper", "T land"), ("lead", "git switch -q team/batch")]),
    "land-protected": (GATE + "@protect Makefile ops/ 'odd\n", [("lead", on_main("mkdir ops && echo 1 >Makefile && echo 1 >ops/a && echo 1 >\"'odd\"")),
        *ready("c1-001"), ("scout", "echo 2 >>Makefile; echo 2 >\"ops/it's\"; git add -A; git commit -qm late"), *ready("c1-005", "coder2"), ("keeper", "T land"), ("keeper", "T land"),
        ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001; T land-batch c1-001"), ("lead", "git rm -q ops/a && git commit -qm gone; cd ops && T land-batch"),
        ("lead", "T land-commit \"$PWD\" review/c1-001")]),
    "land-refused-paths": (GATE + "@protect ../outside\n@render-paths ../also\n@render true\n", [("coder1", new("c1-001") + "; T submit c1-001 x"),
        ("lead", "echo b >b && git add b && git commit -qm b; T land-batch"), ("lead", "sed -i '/@protect/d' ../roster ~/.omp/auto-team/app/roster 2>/dev/null; T land-batch")]),
    "page-check": (RENDER, [("lead", SAYS.format("echo seen; ls site; exit 0") + "; " + on_main("mkdir site && echo m >site/m")), *ready("c1-001", path="site/a"), *ready("c1-005", "coder2"),
        ("keeper", "T land"), ("lead", SAYS.format("[ ! -e site/bad ] || { echo squeezed; echo p >$AUTO_TEAM_SHOTS/p.png; exit 1; }")),
        *ready("c1-007", "coder2", "site/bad"), *ready("adhoc", "coder1", "site/c"), ("keeper", "T land"), ("keeper", "T land c1-007"), ("lead", "rm -r .git/auto-team/shots")]),
    "page-check-cannot-run": (RENDER, [("lead", SAYS.format("echo page 1; no-such-checker")), *ready("c1-001", path="site/a"), *ready("c1-005", "coder2"), ("keeper", "T land"), ("keeper", "T wait; T land"),
        ("lead", "T land"), *ready("c1-007", "coder2"), ("keeper", "T land"), ("lead", SAYS.format("kill -9 $$")), ("keeper", "T land"), ("lead", SAYS.format("exit 0")), ("keeper", "T land")]),
    "page-check-leaves": (RENDER, [("lead", SAYS.format("echo b >site/built; echo x >>site/a; git add -A; git commit -qm mine; git switch -q -C elsewhere")), *ready("c1-001", path="site/a"),
        ("keeper", "echo keep >note"), ("keeper", "T land"), ("keeper", "ls; git status -sb"), ("lead", "echo keep >note; " + "mkdir -p site; echo l >site/l && git add site && git commit -qm l; T land-batch"), ("lead", "git status -sb; git log --oneline -3")]),
    "land-batch": (GATE, [("lead", "T land-batch; echo b >b && T land-batch && git add b; T land-batch; git commit -qm b; T land-batch ../x; T land-batch"), *ready("c1-001"), *ready("c1-003", "coder2"), *ready("c1-005", "coder2"),
        ("lead", "git merge -q --no-ff -m 'Merge c1-003' review/c1-003; T queue"), ("keeper", "T land"), ("lead", "T land-batch c1-003"),
        ("lead", "git switch -q --detach; T land-batch; git switch -q team/batch; echo 9 >c1-001.txt; git commit -qam mine; T land-batch"),
        ("coder1", "T claim c1-002 >/dev/null; git switch -q -c team/c1-002 main && echo 8 >c1-001.txt && git commit -qam other && git update-ref refs/heads/main HEAD"), ("lead", "echo 7 >c1-001.txt; git commit -qam again; T land-batch")]),
    "land-batch-of-an-unqueued-item": (GATE, [*ready("c1-003", "coder2"), ("lead", "git merge -q --no-ff -m 'Merge c1-003' review/c1-003; T land-batch c1-009 c1-003")]),
    "land-part-of-an-id": (GATE, [*ready("c1-001"), ("keeper", "T land 001")]),
    "land-commit": (RENDER, [("lead", "T land-commit; T land-commit \"$PWD\"; T land-commit \"$PWD\" a b; T land-commit \"$PWD\" nothing; T land-commit \"$PWD\" main"), ("lead", "T land-commit /tmp main"),
        ("lead", "TMUX=/x/auto-omp-app,1,2 T land-commit \"$PWD\" main"), ("coder1", new("op")), ("lead", "echo SECRET >.env; mkdir -p sub; cd sub; T land-commit .. team/op"),
        ("coder1", new("op2", "bad.txt")), ("lead", "T land-commit \"$PWD\" team/op2"), ("lead", "T land-commit \"$PWD\" team/op2 --no-gate"), ("lead", "T land-commit \"$PWD\" $(git rev-parse --short team/op2)"),
        ("coder1", "git switch -q -c x main && git rm -q bad.txt && mkdir site && echo 1 >site/1 && git add -A && git commit -qm x"), ("lead", "sleep 1.1; " + SAYS.format("echo f; exit 1") + "; T land-commit \"$PWD\" x"),
        ("lead", SAYS.format("exit 3") + "; T land-commit \"$PWD\" x"), ("lead", SAYS.format("exit 0") + "; T land-commit \"$PWD\" x"),
        ("coder1", "git switch -q -c y main~1 && echo 2 >site/1 2>/dev/null; echo 3 >op.txt; git add -A; git commit -qm y; git switch -q -c z main; echo 4 >op.txt; git commit -qam z; git update-ref refs/heads/main z"), ("lead", "T land-commit \"$PWD\" y")]),
    "add": ("", [("lead", "T add; T add \"$PWD\"; T add \"$PWD\" nonsense; T add \"$PWD\" 'core, S, P1: DONE(x) — y'; T add \"$PWD\" @nothing; : >empty; T add \"$PWD\" @empty"), ("lead", "T add /tmp 'core, S, P1: T — c'"),
        ("lead", "T add \"$PWD\" 'core, S, P1: Neu ü — it works' 'api, M, P0 [stack]: Two — it works'"), ("coder1", "T inbox; T todo"),
        ("lead", "printf '  ui, L, P2: From a file — yes  \\n\\ncore, S, P0 [tester]: Last — no newline' >items; mkdir -p sub; cd sub; T add .. @../items"), ("lead", "echo '- [ ] c1-040 (core, S, P0): On the batch — x' >>docs/goals/cycle-1/BACKLOG.md; git commit -qam b; T add \"$PWD\" 'core, S, P1: After it — y'"),
        ("lead", "git switch -q --detach; git switch -q main; T add \"$PWD\" 'core, S, P1: No — y'; git switch -q team/batch"),
        ("lead", "git switch -q --detach main; printf '%s' \"$(cat docs/goals/cycle-1/BACKLOG.md)\" >x; mkdir docs/goals/cycle-10; mv x docs/goals/cycle-10/BACKLOG.md; git add -A docs; git commit -qm c10; git update-ref refs/heads/main HEAD; git switch -q -C team/batch; T add \"$PWD\" 'core, S, P1: Ten — y'")]),
    "wontfix": ("", [("lead", "T wontfix; T wontfix \"$PWD\" c1-001; T wontfix \"$PWD\" ../x y; T wontfix \"$PWD\" c1-099 y; T wontfix \"$PWD\" c1-001 $'two\\nlines'"), ("lead", "T wontfix \"$PWD\" c1-002 'not (now) & \\1 ü'; T wontfix \"$PWD\" c1-002 again"),
        *HAND_IN, ("lead", "T wontfix \"$PWD\" c1-001 no; T release c1-001; T wontfix \"$PWD\" c1-001 no; T claims"), ("coder2", "T claim c1-002; T todo")]),
    "push": (GATE, [("lead", "git init -q --bare ../origin.git && git remote add origin \"$PWD/../origin.git\" && git push -q origin main && T add \"$PWD\" 'core, S, P1: Pushed — y'; git ls-remote -q origin"),
        ("lead", "printf '#!/bin/sh\\necho not today >&2\\nexit 1\\n' >../origin.git/hooks/pre-receive; chmod +x ../origin.git/hooks/pre-receive; T wontfix \"$PWD\" c1-006 no"), *ready("c1-001"), ("keeper", "T land"),
        ("lead", "echo b >b; git add b; git commit -qm b; T land-batch"), ("lead", "rm ../origin.git/hooks/pre-receive; T land-commit \"$PWD\" team/c1-001; git commit -q --allow-empty -m e; T land-batch; git ls-remote -q origin"),
        ("lead", "git remote remove origin; echo x >.git/auto-team/push-failed; git commit -q --allow-empty -m e; T land-batch")]),
    "land-without-a-team": ("", [*ready("c1-001"), ("lead", "rm ~/.omp/auto-team/*.team; T add \"$PWD\" 'core, S, P1: No — y'; T wontfix \"$PWD\" c1-005 x; T land-commit \"$PWD\" team/c1-001"), ("keeper", "T land c1-001"),
        ("lead", "T land  c1-001"), ("lead", "T land-batch  c1-001")]),
}
OUTSIDE = "outside a repository every command now says so in the same single line"
# Two spaces below: the same command elsewhere is not meant to differ.
NO_TEAM = "without a recorded team nobody knows the gate: it says so, where bash stopped with an unbound variable"
TWICE = "bash went on after its first error and printed a second one"
MEANT = {  # what was typed: why Python answers differently. Such a step is shown, and does not count.
    "cd / && T todo": OUTSIDE,
    "T accept 001": "an id is the whole id: bash took c1-001 for it",
    "T mine": "it follows from T accept 001: c1-001 is still queued",
    "T claim  c1-005": "without a recorded team bash stopped after the claim (FRESH: unbound variable) and did not show the item",
    "mkdir -p a/b && cd a/b && T claim c1-002; T todo; T claims": "below the top of a checkout bash found no backlog: todo knew no items and claim checked nothing",
    "T land 001": "an id is the whole id: bash landed c1-001 for it",
    "T land-commit /tmp main": TWICE,
    "T add /tmp 'core, S, P1: T — c'": TWICE,
    "git merge -q --no-ff -m 'Merge c1-003' review/c1-003; T land-batch c1-009 c1-003":
        "bash stopped without a word after main had moved, because c1-009 is not in the queue, and c1-003 kept its claim and its entry",
    "T land  c1-001": NO_TEAM,
    "T land-batch  c1-001": NO_TEAM,
}
REPO_NAMES = {"roster-forms": "my app's ü"}  # the others are called app


SPOKEN = r"(land-batch-|land-|shots/)1\d{9}"  # a log's or a picture directory's name


def clean(text, e, who_scripts):
    """The text without what differs between any two runs: places, times, and queue entries' numbers."""
    text = text.replace(who_scripts, "<scripts>").replace(e.tmp, "<tmp>")
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", "<time>", text)
    text = re.sub(r"\b1\d{18}-", "<n>-", text)
    text = re.sub(SPOKEN, r"\1<time>", text)
    text = re.sub(r"\bopen (\d+h)?\d+m\b", "open <age>", text)
    text = re.sub(r"-land\.\w{6,8}\b", "-land.<x>", text)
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
    for show in (("for-each-ref", "--format=%(refname) %(objectname)"), ("worktree", "list"), ("status", "--porcelain")):
        out.append(e.sh("git", *show).stdout)
    return "\n".join(out)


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
