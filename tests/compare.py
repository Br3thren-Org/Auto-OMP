#!/usr/bin/env python3
"""Does a checkout's auto-team.sh behave as another's? For the move of the team commands from bash to
Python: both run the same steps in environments of their own, and every status, output and file is compared.

  tests/compare.py <old checkout> [<new checkout>] [--only <scenario>] [--list]

The new checkout is this one unless another is named. Status 1 if anything differs.
"""
import argparse
import difflib
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, TESTS, Env  # noqa: E402

# The gates have a `make test` that never runs: the older checkouts tell the agents to run that, whatever the gate is.
TEAM = """lead | integrator | * | Owns main
coder1 | builder | core,ui | Coder
coder2 | builder | * | Coder: ünï
scout | reviewer | * | Reads
eyes | auditor | * | Looks back
keeper | gatekeeper | * | Fast lane
@fast-gate true || make test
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
GATE = "@fast-gate sleep 1.1; echo gate in $(ls | tr '\\n' ' '); [ ! -e bad.txt ] || { exit 1; make test; }\n@gate-retries 0\n"
RENDER = GATE + "@render bash ~/render.sh\n@render-paths site/\n"
SAYS = "printf '%s\\n' '{0}' >~/render.sh"  # what the page check does from now on
# For the planner, the architect and the autopilot. P is the planner; the fake omp -p runs what plans() gives it. done_with writes a
# session whose goal is complete, or whatever it is given. pilot runs the autopilot until its log has a text, or it ends by itself.
AUTO = r"""P() { "${TEAM%/*}/auto-plan.sh" "$@"; }; home=~/.omp/auto-team/app
items() { for i in $(seq "$2" "$3"); do printf -- '%s- [ ] c%s-%03d (core, S, P0): Item %s — it does what item %s says\n' "$4" "$1" "$i" "$i" "$i"; done; }
plans() { printf 'mkdir -p docs/goals/cycle-%s; cd docs/goals/cycle-%s; echo The goal. >GOAL.md; cp ~/plan BACKLOG.md; %s' "$1" "$1" "$2"; }
commits='cd ../../..; git add docs; git commit -qm plan; git update-ref refs/heads/main HEAD'
done_with() { d=~/.omp/agent/sessions/-$1; mkdir -p "$d"; printf '{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"%s"}}}\n' "${2:-complete}" >"$d/s.jsonl"; }
finished() { sed -i 's/^AUTOPLAN=.*/AUTOPLAN=1/' $home.team; echo 0 >$home/started; done_with app; for a in coder1 coder2 scout eyes keeper; do done_with app-$a; done; }
pilot() { export AUTO_TEAM_PILOT_POLL=0.3 AUTO_TEAM_PILOT_SETTLE=${SETTLE:--1}; setsid "$TEAM" __pilot app & p=$!
  for i in $(seq 600); do grep -qs -- "${1:-no such text}" $home/pilot.log && break; kill -0 $p 2>/dev/null || break; sleep 0.1; done
  sleep "${2:-0}"; if kill -0 $p 2>/dev/null; then echo still up; kill -KILL -- -$p; else wait $p; echo "ended with $?"; fi; wait 2>/dev/null; }
"""
# For what the operator looks at. said <agent dir> <seconds ago> <text> writes a session with one answer; V asks the view's tmux; look
# shows all there is to know of the view: its options, keys, hooks, windows and tiles.
AUTO += r"""
said() { d=~/.omp/agent/sessions/-$1; mkdir -p "$d"; at=$(( ($(date +%s) - $2) * 1000 )); printf '{"type":"message","timestamp":"2026-01-01T00:00:00Z","message":{"role":"assistant","provider":"fake","model":"fast","stopReason":"%s","errorMessage":"%s","timestamp":%s,"completedAt":%s,"duration":2000,"usage":{"input":1200,"output":600,"cacheRead":2400,"cost":{"total":0.5}},"content":[{"type":"text","text":"%s"},{"type":"toolCall","name":"bash","arguments":{"i":"%s","command":"make it"}}]}}\n' "${4:-toolUse}" "${5:-}" $at $at "$3" "$3" >>"$d/s.jsonl"; }
ago() { sed -E 's/"(written|since|team_started|at|age_min)": [0-9.]+/"\1": <n>/; s/^[0-9]{2}:[0-9]{2}:[0-9]{2} /<at> /'; }
V() { tmux -L auto-team-view-app "$@"; }
look() { V show -g; V show -s | grep -v '^command-alias\|^terminal'; V show -gw | grep -v '^mode-keys'; V list-keys; V show-hooks -g | grep '"\|run'; V list-windows -F '#{window_name} #{window_panes} #{window_active} #{window_width}x#{window_height} #{window_zoomed_flag} #{@tiles} #{@first}'
  V list-panes -s -F '#{window_name} #{pane_index} #{pane_title} #{pane_width}x#{pane_height} #{pane_start_command}'; }
at() { sleep "${1:-0.3}"; V display -p -t view: '#{window_name} #{window_zoomed_flag} #{pane_index} #{@grid_size} #{@grid_page} #{@grid_at} #{@grid_anchor} #{status}'; }
ui() { "$TEAM" __ui "$PWD" auto-team-view-app "$@"; echo "= $?"; }
"""
HAND_IN = [("coder1", "T claim c1-001"), ("coder1", new("c1-001")), ("coder1", "T submit c1-001 'first note'")]
# name: (what the roster has besides TEAM, the steps). A step is who acts and what they type; T is the
# team tool. A roster given as a string that starts with "=" replaces TEAM.
SCENARIOS = {
    "status": ("@batch-cap 0\n", [("lead", "T status; T status nowhere; cd /tmp && T status /tmp"), ("lead", "T status \"$PWD\""), ("lead", "T status \"$PWD\" --json | ago"),
        *ready("c1-001"), ("coder2", "T claim c1-005; T tell lead $'hello\nü'; printf 'x%.0s' $(seq 3000) >../app/.git/auto-team/inbox-scout.md"),
        ("coder2", "cd .. && T status app; T status \"$PWD/app-coder2\""),
        ("lead", "T resume \"$PWD\" >/dev/null; sleep 1; said app 5 'waiting for work'; said app-coder1 5 'writing #[fg=red] code'; said app-coder2 5 x error '429 busy'; T status \"$PWD\"; T status \"$PWD\" --json | ago"),
        ("lead", "echo 'config: no such model' >~/.omp/auto-omp/omp-app-coder1.failed; echo 'auth: 401' >~/.omp/auto-omp/omp-app-coder2.blocked; touch ~/.omp/auto-omp/omp-app-scout.done; done_with app-scout; T status \"$PWD\" x; T stop \"$PWD\""),
        ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001; echo 0 >.git/auto-team/log2; T status \"$PWD\"")]),
    "status-of-the-autopilot": ("", [("lead", "sed -i 's/^AUTOPLAN=.*/AUTOPLAN=1/; s/^MAX_CYCLES=.*/MAX_CYCLES=5/; s/^CYCLE=.*/CYCLE=2/' $home.team; printf 'one\\ntwo\\nthree\\nplanning failed (status 1)\\n' >$home/pilot.log; T status \"$PWD\""),
        ("lead", "printf '%s\\n' \"$TEAM start\" 'x' 'auto-team: no room' >$home/start-failed; T status \"$PWD\"; T list; rm $home/start-failed; printf 'docs/goals/cycle-2/GOAL.md\\nFAIL backlog: line 3: bad\\n' >$home/plan-failed; T status \"$PWD\" | grep problem"),
        ("lead", "sed -i 's/^PHASE=.*/PHASE=architect/' $home.team; date +%s >$home/started; rm -f $home/plan-failed; for at in working 'repair 1 of 2' held 'failed: the gate'; do echo \"$at\" >$home/architect; T status \"$PWD\" | grep 'phase\\|problem'; done; T list; rm $home/architect $home/started; T status \"$PWD\" | grep phase")]),
    "list-of-teams": ("", [("lead", "T list"), ("lead", "T resume \"$PWD\" >/dev/null; T list; T stop \"$PWD\" >/dev/null"),
        ("lead", "for n in Beta alpha _x b-c; do git init -q -b main \"$HOME/$n\"; sed \"s|^REPO=.*|REPO=$(printf %q \"$HOME/$n\")|\" $home.team >~/.omp/auto-team/\"$n\".team; done; rm -rf ~/alpha; T list; LC_ALL=en_GB.UTF-8 T list | cut -c1-20"),
        ("lead", "sed 's/^ROSTER=.*/ROSTER=\\/nowhere/; s|^REPO=.*|REPO='$HOME'/old|' $home.team >~/.omp/auto-team/old.team; echo CODERS=2 >>~/.omp/auto-team/old.team; T list; cat ~/.omp/auto-team/old/roster"),
        ("lead", "rm ~/.omp/auto-team/*.team; T list; rm -rf ~/.omp/auto-team; T list")]),
    "logs": ("", [("lead", "T logs; T logs \"$PWD\"; T logs \"$PWD\" nobody"), ("lead", "T logs \"$PWD\" coder2 | grep -v 'T..:..:..'"),
        ("lead", "for i in 1 2 3; do said app-coder1 9 \"step $i\"; done; said app-coder1 8 'a\\nb\\nc\\nd\\ne' error '500 down'; T logs \"$PWD\" coder1 | ago | grep -v 'T..:..:..'; T logs \"$PWD\" lead | wc -l"),
        ("lead", "(timeout 3 \"$TEAM\" logs \"$PWD\" coder1 --follow | ago | tail -3) & sleep 1.5; said app-coder1 1 'more'; wait")]),
    "report": ("", [("lead", "T report; T report \"$PWD\" x; T report \"$PWD\""),
        ("lead", "t() { date -Is -d \"$1 minutes ago\"; }; { echo \"[$(t 90)] coder1 claimed c1-001\"; echo \"[$(t 60)] coder1 submitted c1-001 (x)\"; echo \"[$(t 50)] scout reviewing c1-001\"; echo \"[$(t 45)] scout reviewed c1-001\"; echo \"[$(t 40)] keeper rejected c1-002\"; echo \"[$(t 30)] keeper landed c1-001 from coder1\"; } >.git/auto-team/log; said app-coder1 60 x; said app-coder1 60 x error 500; T report \"$PWD\"; T report \"$PWD\" 0; T report \"$PWD\" 100 y")]),
    "rate": ("", [("lead", "T rate; T rate \"$PWD\" x; T rate \"$PWD\" 60 --nothing"), ("lead", "said app 9 x; said app-coder1 9 x; T rate \"$PWD\"; T rate \"$PWD\" 30; T rate \"$PWD\" --short; T rate \"$PWD\" 60 --short; T rate \"$PWD\" --short-advisors; timeout 2 \"$TEAM\" rate \"$PWD\" --watch | head -3")]),
    "attach": ("", [("lead", "T attach; T attach \"$PWD\" nobody; T attach \"$PWD\"; T attach \"$PWD\" coder1"), ("lead", "T resume \"$PWD\" >/dev/null; T attach \"$PWD\" lead; T attach \"$PWD\" coder1; T attach \"$PWD\" tester; T stop \"$PWD\" >/dev/null")]),
    "view-built": ("", [("lead", "T view; T view \"$PWD\" --grid 0; T view \"$PWD\" --grid 33; T view \"$PWD\" --grid x"), ("lead", "T view \"$PWD\"; sleep 1; look"), ("lead", "pgrep -fc '__names .*app auto-team-view-app$'; T view \"$PWD\" --grid; at; look | tail -20"),
        ("lead", "pkill -f \"__names $PWD auto-team-view-app$\"; sleep 0.5; T view \"$PWD\" --grid 2; sleep 0.5; pgrep -f \"__names $PWD auto-team-view-app$\" | wc -l; at; look | tail -14"),
        ("lead", "sed -i '/^eyes/d' $home/roster; T view \"$PWD\"; sleep 0.5; V show -gv @agents; V list-windows -F '#{window_name}'; T stop \"$PWD\"; sleep 0.5; V list-windows; pgrep -f \"__names $PWD\" | wc -l")]),
    "view-used": ("", [("lead", "T view \"$PWD\" 2>/dev/null; ui; ui nonsense; ui open nobody; ui grid; at; ui size 4; at; ui page next; at; ui page next; at; ui page prev; at"),
        ("lead", "ui click p1; at; ui click p1; at; ui click grid; at; ui click p5; at; ui click grid; at; ui click more; at; ui click less; ui click less; at; ui click next; at; ui click prev; at; ui click p99; ui click p; ui click x; ui click ''; at"),
        ("lead", "ui size 0; at; ui size 99; at; ui size -; ui size 12345; at; ui overview; at; ui help; at; ui open coder1; at; ui open tester; at; ui open lead; at; ui logs coder2; at; ui layout; at; look | tail -26; ui detach; ui click close; ui detach '' nobody"),
        ("lead", "for i in 1 2 3; do ui page next >/dev/null & done; wait; at 1; V resize-window -t view:=grid -x 300 -y 90; ui layout; look | tail -14; V kill-window -t view:=overview; ui overview; at; V kill-server; ui overview 2>&1 | tail -2")]),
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
    "roster-forms": ("=\n# a comment\n  Boss|integrator\n\tone | builder | ui , core|  Role | with bars  # and a comment\ntwo|builder|*,docs\n@area-cap 1 of them\n  @fast-gate   make test   x  \n@fresh off".replace("Boss", "boss").replace("ui , core", "ui,core"), [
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
    # ---- step 3: the operator's commands. "$PWD" is the repository.
    "start-usage": ("", [("lead", "T start; T start \"$PWD\"; T start /tmp x; T start \"$PWD\" x 0; T start \"$PWD\" x many; T start \"$PWD\" x @nothing"), ("lead", "T start \"$PWD\" @nothing"),
        ("lead", "for r in 'a | integrator' $'a | integrator\\nb | builder\\nc | integrator' 'b | builder' $'a | integrator\\nB | builder' $'a | integrator\\nb | builder\\nb | builder' $'a | integrator\\ntester | builder'"
                 " $'a | integrator\\nb | cook' $'a | integrator\\nb | builder | x y' $'a | integrator\\nb | builder\\n@route builder strong\\n@model fast x' ''; do printf '%s\\n' \"$r\" >../r; T start \"$PWD\" x @../r; echo \"= $?\"; done; ls -a ~/.omp/auto-team/app")]),
    "start": ("@fast-gate true || make test\n", [("lead", "T start \"$PWD\" 'Goal ü'"), ("lead", "T stop \"$PWD\""), ("lead", "AUTO_TEAM_AUTOPLAN=1 AUTO_TEAM_MAX_CYCLES=3 T start \"$PWD\" 'With the autopilot' 2"),
        ("lead", "T stop \"$PWD\"; echo KEY=1 >.env; printf 'From a file' >../goal; mkdir -p sub; cd sub; env -u AUTO_TEAM_AUTOPLAN \"$TEAM\" start .. @../../goal @../../../roster; ls -a ../../app-coder1"), ("lead", "T stop \"$PWD\"; T start \"$PWD\" @../goal"), ("lead", "cd /; T stop ~/app; T resume ~/app")]),
    "start-on-a-running-team": ("@fast-gate true || make test\n", [("lead", "T start \"$PWD\" 'Goal ü'"), ("lead", "T start \"$PWD\" again 2")]),  # by itself: every later step would differ too
    "start-over-a-solo-run": ("", [("lead", "AUTO_OMP_AGENTS=2 \"$(dirname \"$TEAM\")/auto-omp.sh\" start \"$PWD\" alone >/dev/null; AUTO_AGENT_BUDGET=5 T start \"$PWD\" x"), ("lead", "AUTO_AGENT_BUDGET=6 T start \"$PWD\" x 5"), ("lead", "T budget")]),
    "start-refused-by-the-checks": ("@needs no-such-tool\n", [("lead", "T start \"$PWD\" x"), ("lead", "AUTO_TEAM_PREFLIGHT=0 T start \"$PWD\" x"), ("lead", "T stop \"$PWD\""), ("lead", "sed -i 's/@needs.*/@remind nothing.md/' ../../roster; T start \"$PWD\" x @../../roster; AUTO_TEAM_PREFLIGHT=0 T start \"$PWD\" x @../../roster"),
        ("lead", "T stop \"$PWD\""), ("lead", "sed -i 's/@remind.*/@remind general/' ../../roster; T start \"$PWD\" x @../../roster")]),
    "start-cut-short": ("", [("lead", "git worktree remove --force ../app-scout; echo x >../app-scout; T start \"$PWD\" x"), ("lead", "T resume \"$PWD\""), ("lead", "rm ../app-scout; T start \"$PWD\" x")]),
    "start-an-old-team": ("", [("lead", "sed -i '/^ROSTER/d; $a CODERS=2' ~/.omp/auto-team/*.team; rm -r ~/.omp/auto-team/app; T start \"$PWD\" x"), ("lead", "T stop \"$PWD\"; rm ~/.omp/auto-team/*.team; T stop \"$PWD\"; T resume \"$PWD\"; T advisors \"$PWD\"; T route \"$PWD\"; T cancel \"$PWD\" lead")]),
    "start-a-large-team": ("a1 | builder\na2 | builder\n", [("lead", "T resume \"$PWD\"")]),
    "goals-of-a-small-team": ("=boss | integrator | * | Leads: `code` $HOME \\\\n %s\none | builder | ui,*,core | Role | with bars\n", []),
    "goals-of-another-gate": ("two | builder | core | Coder\n@fast-gate CI=1 npm run 'a b' && true\n", []),
    "goals-without-builders": ("=boss | integrator\nkeep | gatekeeper | core\nlook | auditor | docs,api\n@render make look\n@protect docs/ops 'x y'\n@land-max 3\n@batch-cap 90\n", []),
    "goals-with-every-line": ("two | builder | core,ui | Coder\nmore | reviewer | *,docs\n@fast-gate make 'a b' && echo \"`date`\" || make test\n@render python3 look.py $X\n@render-paths site/ docs/*.png\n@protect Makefile\n@protect ops/\n@remind general\n"
                              "@remind-every 7 # often\n@lookups strict\n@context-cap 0\n@advisor * fake/fast\n@advisor builder fake/strong # best\n@advisor auditor off\n@advisor-every 5\n@model strong fake/strong\n@route builder strong\n", []),
    "advisors": ("", [("lead", "T advisors; printf '@advisor reviewer fake/fast\\n' >>~/.omp/auto-team/app/roster; T advisors \"$PWD\""), ("lead", "sed -i 's/@advisor.*/@advisor * off/' ~/.omp/auto-team/app/roster; mkdir -p .omp; git add -f .omp; T advisors \"$PWD\"")]),
    "stop-and-resume": ("", [("lead", "T stop; T resume"), ("lead", "T stop /tmp"), ("lead", "T route /tmp"), ("lead", "T resume \"$PWD\""), ("lead", "T resume \"$PWD\""), ("lead", "sed -i 's/^AUTOPLAN.*/AUTOPLAN=1/' ~/.omp/auto-team/app.team; T resume \"$PWD\""), ("lead", "T stop \"$PWD\"; T stop \"$PWD\""),
        ("lead", "AUTO_AGENT_BUDGET=2 T resume \"$PWD\"")]),
    "cancel-and-retry": ("", [("lead", "T cancel; T retry \"$PWD\"; T cancel \"$PWD\" nobody; T cancel \"$PWD\" coder1; T retry \"$PWD\" coder1"), ("lead", "T retry \"$PWD\" coder1; T cancel \"$PWD\" coder1; T cancel \"$PWD\" coder1"),
        ("lead", "T resume \"$PWD\" >/dev/null; exec 9>.git/auto-team/.land.lock; flock 9; T cancel \"$PWD\" keeper 9>&-; T cancel \"$PWD\" lead 9>&-; T cancel \"$PWD\" scout 9>&-; exec 9>&-; T cancel \"$PWD\" keeper; T cancel \"$PWD\" tester"),
        ("lead", "echo why >~/.omp/auto-omp/omp-app-coder2.failed; T cancel \"$PWD\" coder2; T retry \"$PWD\" coder2"), ("lead", ": >~/.omp/auto-omp/omp-app-coder2.done; T cancel \"$PWD\" coder2; T cancel \"$PWD\" eyes; rm ~/.omp/auto-omp/omp-app-eyes.dir; T retry \"$PWD\" eyes; T cancel \"$PWD\" coder2; T stop \"$PWD\"; T retry \"$PWD\" coder2")]),
    "architect-phase": ("", [("lead", "sed -i 's/^PHASE.*/PHASE=architect/' ~/.omp/auto-team/app.team; T resume \"$PWD\"; for s in held 'failed: x' working; do echo \"$s\" >~/.omp/auto-team/app/architect; T resume \"$PWD\"; done; T stop \"$PWD\""), ("lead", "echo 3 >~/.omp/auto-team/app/handoff-cycle; T start \"$PWD\" x")]),
    "routes": ("@model fast fake/fast\n@model strong fake/strong\n@fallback strong fake/balanced\n@route builder fast\n@route prio:P0 strong\n", [
        ("lead", "T route; T route \"$PWD\" coder1; T route \"$PWD\""), ("coder1", "T claim c1-001"), ("lead", "T route \"$PWD\" coder2 strong; T route \"$PWD\" lead fake/x:high; T route \"$PWD\" tester balanced; T route \"$PWD\" scout 'a b'; T route \"$PWD\" no one"),
        ("lead", "T route \"$PWD\" coder2 auto; T __route \"$PWD\" coder1; T __route \"$PWD\" tester; T __route \"$PWD\" architect; cd /; T __route ~/app coder2")]),
    "budget": ("", [("lead", "T budget; T budget 0; T budget x; T budget 7; T budget; AUTO_AGENT_BUDGET= T budget"), ("lead", "T resume \"$PWD\" >/dev/null; T budget")]),
    "fresh": ("", [("coder1", "T fresh; T fresh 1"), ("coder1", "cd / && T fresh"), ("lead", "rm ~/.omp/auto-omp/omp-app.dir; T fresh")]),
    "doctor": ("", [("lead", "T doctor; T doctor /tmp; T doctor \"$PWD\" --nonsense; T doctor \"$PWD\" @nothing"), ("lead", "T doctor \"$PWD\""), ("lead", "mv ~/.omp/auto-team/app.team ..; T doctor \"$PWD\"; mkdir -p sub; cd sub; T doctor .. @../../../roster; mv ../../app.team ~/.omp/auto-team/"),
        ("lead", "git init -q --bare ../origin.git; git remote add origin \"$PWD/../origin.git\"; T doctor \"$PWD\" | grep push; mv ../origin.git ../gone; T doctor \"$PWD\" | grep push; mv ../gone ../origin.git"),
        ("lead", "printf '@needs git no-such-tool # and\\n@remind-every 3\\n@protect Makefile docs /etc ../out # note\\n@render-paths site docs\\n@render make look\\n' >>~/.omp/auto-team/app/roster; T doctor \"$PWD\""),
        ("lead", on_main("printf -- '- [ ] c1-001 (core): Odd\\n - [ ] c1-009 (core, S, P1): Indented — works\\n- [ ] c1-001 (core, S, P1) [stack]: Twice — needs: c1-404. Works\\n' >>docs/goals/cycle-1/BACKLOG.md") + "; PATH=$PWD/..:$PATH; printf '#!/bin/sh\\necho down >&2; exit 1\\n' >../docker; chmod +x ../docker; T doctor \"$PWD\""),
        ("lead", on_main("git rm -rq docs") + "; T doctor \"$PWD\"")]),
    "doctor-page-check-lines": ("", [("lead", "for r in 'nothing-here x' './look x' 'docs/goals/cycle-1/BACKLOG.md' '/no/such' 'A=1 B=\"x y\" true' '\"$X\" y' 'cd docs && true' 'if true; then true; fi' '../only-mine'; do sed -i '/^@render/d' ~/.omp/auto-team/app/roster; echo \"@render $r\" >>~/.omp/auto-team/app/roster; T doctor \"$PWD\" | grep render; done"),
        ("lead", "printf '#!/bin/sh\\n' >../mine; chmod +x ../mine; sed -i 's/^@render.*/@render mine now/' ~/.omp/auto-team/app/roster; PATH=$PWD/..:$PATH T doctor \"$PWD\" | grep render")]),
    "doctor-gate": ("@fast-gate pwd >~/where; echo in the gate; [ ! -e bad.txt ] || { exit 1; make test; }\n@render bash ~/render.sh\n@render-paths site/\n", [("lead", SAYS.format("echo looked; echo x >made; git add made; echo p >$AUTO_TEAM_SHOTS/p.png; exit 0") + "; T doctor \"$PWD\" --gate | tail -4"),
        ("lead", SAYS.format("echo bad page; exit 1") + "; AUTO_TEAM_CHROME=/x T doctor \"$PWD\" --gate | tail -4"), ("lead", "echo x >.git/auto-team/render-failed; " + SAYS.format("echo y; exit 4") + "; T doctor \"$PWD\" --gate | tail -4; " + SAYS.format("exit 0") + "; T doctor \"$PWD\" --gate | tail -2"),
        ("lead", on_main("echo x >bad.txt") + "; T doctor \"$PWD\" --gate | tail -4; git worktree list | wc -l")]),
    "doctor-handoff": ("@fast-gate echo $PATH; true || make test\n@render bash ~/render.sh\n@handoff-check ./check.sh now\n", [("lead", SAYS.format("echo seen; exit 0") + "; T doctor \"$PWD\" --handoff"), ("lead", "git switch -q --detach; T doctor \"$PWD\" --handoff --gate | grep tree"),
        ("lead", on_main("printf '#!/bin/sh\\necho checking $1; [ -e done ]\\n' >check.sh; chmod +x check.sh; echo Ship it >docs/goals/cycle-1/GOAL.md") + "; git switch -q main; echo \"$(git rev-parse main) check.sh\" >~/.omp/auto-team/app/handoff-seal; echo 1 >~/.omp/auto-team/app/handoff-cycle; T doctor \"$PWD\" --handoff"),
        ("lead", "echo x >done; T doctor \"$PWD\" --handoff | grep tree; git add done; git commit -qm done; T doctor \"$PWD\" --handoff"), ("lead", "echo '# softer' >>check.sh; git commit -qam softer; echo 2 >~/.omp/auto-team/app/handoff-cycle; T doctor \"$PWD\" --handoff --gate | grep -E 'cycle|handoff'")]),
    "batch-guard": ("@batch-cap 0\n", [*ready("c1-001"), ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001; echo b >b; git add b; git commit -qm 'not now'; git merge -q --no-ff -m x main")]),
    "batch-guard-by-kind": ("@batch-cap 0\n", [*ready("c1-001"), *ready("c1-005"), ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001; git merge -q --no-ff -m 'Merge c1-005' review/c1-005"), ("lead", "git merge -q --no-ff -m x nowhere"),
        ("lead", "echo x >>docs/goals/cycle-1/BACKLOG.md; git commit -qam 'the backlog'; echo b >b; git add b; git commit -qm 'a fix'; git commit -qm 'a revert of it'; git reset -q; rm b; git revert --no-edit -m 1 $(git log --merges --format=%H -1) | wc -l"),
        ("coder1", "echo z >z; git add z; git commit -qm 'elsewhere'"), ("lead", "echo clash >c1-005.txt; mkdir -p docs/goals; git add -A; git commit -qm 'now' ; git merge --no-ff -m 'Merge c1-005' review/c1-005 >/dev/null; git status --short; git commit -qm resolved"),
        ("lead", "rm ~/.omp/auto-team/app.team; echo b >b; git add b; git commit -qm 'nobody knows the cap'")]),
    "planner": ("@model strong fake/strong\n@fallback strong fake/fast\n@route planner strong\n", [("lead", "P; P \"$PWD\"; P /tmp omp; P \"$PWD\" other"),
        ("lead", "items 2 1 12 >~/plan; FAKE_OMP_PLAN='printf \"%s\\n\" \"$FAKE_OMP_PROMPT\"; '\"$(plans 2)\" P \"$PWD\" omp ~/.omp/auto-team/app/goal.md; git log --format=%s -3; git status --short"),
        ("lead", "items 3 1 9 >~/plan; FAKE_OMP_PLAN=$(plans 3 \"$commits\") P \"$PWD\" omp /nowhere"), ("lead", "FAKE_OMP_PLAN='pwd; exit 3' P \"$PWD\" omp; AUTO_PLAN_OMP_MODEL=fake/mine FAKE_OMP_PLAN=true P \"$PWD\" omp; AUTO_PLAN_OMP_FALLBACK=fake/other FAKE_OMP_PLAN=false P \"$PWD\" omp"),
        ("lead", "{ items 4 1 10; items 4 11 11 '  '; } >~/plan; mkdir -p docs/goals/roles; echo x >docs/goals/roles/shop.md; echo x >docs/goals/roles/README.md; echo Far away. >docs/goals/ROADMAP.md; git add docs; git commit -qm more; git update-ref refs/heads/main HEAD; FAKE_OMP_PLAN='printf \"%s\\n\" \"$FAKE_OMP_PROMPT\" | head -90; '\"$(plans 4)\" P \"$PWD\" omp; git log --format=%s -3"),
        ("lead", "items 5 1 10 >~/plan; printf '\\377\\n' >>~/plan; FAKE_OMP_PLAN=$(plans 5) P \"$PWD\" omp 2>&1 | grep -v '^  \\|^Traceback\\|^Unicode'"),
        ("lead", "items 6 1 9 >~/plan; FAKE_OMP_PLAN=$(plans 6 'test ! -e ~/again || rm GOAL.md; touch ~/again; echo \" - [ ] c6-010 odd\" >>BACKLOG.md') P \"$PWD\" omp"),
        ("lead", "printf '#!/bin/bash\\necho \"$CLAUDE_CONFIG_DIR ${@:1:5}\"; bash -c \"$FAKE_OMP_PLAN\"\\n' >../claude; chmod +x ../claude; items 7 1 10 >~/plan; PATH=~:$PATH FAKE_OMP_PLAN=$(plans 7) P \"$PWD\" claude")]),
    "planner-of-a-big-team": ("a1 | builder | x,*\na2 | builder | x,y\na3 | builder\na4 | builder\n@fast-gate make test  'a  b' # and\n", [("lead", "items 2 1 10 >~/plan; FAKE_OMP_PLAN='printf \"%s\\n\" \"$FAKE_OMP_PROMPT\"; '\"$(plans 2)\" P \"$PWD\" omp")]),
    "architect": ("@handoff-check ./check.sh now\n@render bash ~/render.sh\n@remind general\n@lookups strict\n", [("lead", "T architect; T architect \"$PWD\"; T architect /tmp x; T architect \"$PWD\" --hold; T architect \"$PWD\" x 2 3; T architect \"$PWD\" --resume; T architect \"$PWD\" --resume x; T architect \"$PWD\" x x"),
        ("lead", "T architect \"$PWD\" @nothing"), ("lead", "T architect \"$PWD\" x @nothing"), ("lead", "AUTO_AGENT_BUDGET=5 T architect \"$PWD\" x; AUTO_AGENT_BUDGET=6 AUTO_OMP_AGENTS=7 T architect \"$PWD\" x; T resume \"$PWD\" >/dev/null; T architect \"$PWD\" x; T stop \"$PWD\"; T architect \"$PWD\" x @<(echo '@remind nothing-here'; cat ../../roster)"),
        ("lead", on_main("printf '#!/bin/sh\\n' >check.sh; chmod +x check.sh") + "; printf 'Build it.\\n\\nAll of it.\\n\\n' >../brief; T architect \"$PWD\" @../brief; T architect \"$PWD\" x; T architect \"$PWD\" --resume; T resume \"$PWD\""),
        ("lead", "T stop \"$PWD\"; AUTO_TEAM_MAX_CYCLES=3 T architect \"$PWD\" 'Do it' 1 --hold; T stop \"$PWD\"; for n in 0 1 2; do echo \"@handoff-repairs $n\" >>~/.omp/auto-team/app/roster; echo 'failed: x' >~/.omp/auto-team/app/architect; T architect \"$PWD\" --resume; cat ~/.omp/auto-team/app/handoff-repairs; done"),
        ("lead", "AUTO_OMP_BIN=no-such-omp T architect \"$PWD\" again; cat ~/.omp/auto-team/app/architect")]),
    "architect-of-other-teams": ("=boss | integrator\nkeep | gatekeeper | docs,api\none | reviewer | *,docs\n@gate-timeout 7\n@handoff-check make check\n", [("lead", "T architect \"$PWD\" x; T stop \"$PWD\"; T architect \"$PWD\" x @<(printf 'a | integrator\\nb | builder\\nc | builder | | Writes\\nd | builder | | Writes\\n')")]),
    "pilot-hands-over": ("", [("coder1", "T claim c1-001; T tell coder2 hello"), ("lead", "finished; for n in 1 2 3 4; do mkdir -p .git/auto-team/archive/2025010$n-000000/shots/x; done; mkdir -p .git/auto-team/shots/y; echo dirty >>../app-coder1/docs/goals/cycle-1/BACKLOG.md; items 2 1 10 >~/plan; FAKE_OMP_PLAN=$(plans 2 \"$commits\") pilot 'Team of'  2; cat $home/pilot.log")]),
    "pilot-waits-for-a-plan": ("", [("lead", "finished; { items 2 1 10; items 2 11 11 '  '; } >~/plan; FAKE_OMP_PLAN=$(plans 2 \"$commits\") pilot 'would still misread' 1; T status \"$PWD\" | grep problem; cat $home/pilot.log"),
        ("lead", "SETTLE=9 pilot '' 0 & sleep 3; items 2 1 10 >docs/goals/cycle-2/BACKLOG.md; git commit -qam fix; git update-ref refs/heads/main HEAD; wait; cat $home/pilot.log")]),
    "pilot-takes-a-loose-plan": ("", [("lead", "finished; { items 2 1 10; echo '- [ ] c2-011 (core, S, P0) [live]: Odd — it does what it says'; } >~/plan; FAKE_OMP_PLAN=$(plans 2 \"$commits\") pilot 'Team of' 2; cat $home/pilot.log")]),
    "pilot-without-a-plan": ("", [("lead", "finished; FAKE_OMP_PLAN=false pilot 'planning failed'; cat $home/pilot.log"), ("lead", "sleep 1; finished; items 2 1 10 >~/plan; rm -r ../app-scout; echo x >../app-scout; FAKE_OMP_PLAN=$(plans 2 \"$commits\") pilot 'did not start' 2; tail -4 $home/pilot.log; T resume \"$PWD\"")]),
    "pilot-waits-for-the-board": ("", [("lead", "finished; done_with app active; pilot '' 3 & sleep 3; done_with app; done_with app-coder2 active; wait; cat $home/pilot.log"),
        ("lead", "finished; done_with app-coder2 active; items 2 1 10 >~/plan; mkdir -p .git/auto-team/ready/x; FAKE_OMP_PLAN=$(plans 2 \"$commits\") pilot 'Team of' 2 & sleep 4; cat $home/pilot.log; rmdir .git/auto-team/ready/x; wait; cat $home/pilot.log")]),
    "pilot-ends": ("", [("lead", "pilot; rm $home.team; pilot")]),
    "pilot-checks-the-architects-work": ("@handoff-repairs 1\n", [("lead", on_main("git rm -rq docs; echo x >x") + "; git switch -q main; T architect \"$PWD\" 'Do it'; pilot '' 1 & sleep 3; done_with app; wait $!; cat $home/pilot.log"),
        ("lead", "sleep 1; done_with app; pilot 'no repair is left' 1; tail -12 $home/pilot.log; T status \"$PWD\" | grep problem; T resume \"$PWD\""), ("lead", "T architect \"$PWD\" --resume; mkdir -p docs/goals/cycle-1; cd docs/goals/cycle-1; echo The goal. >GOAL.md; items 1 1 10 >BACKLOG.md; cd ../../..; git add -A; git commit -qm first; pilot 'started the team' 2; tail -22 $home/pilot.log")]),
    "pilot-holds-for-the-operator": ("", [("lead", on_main("echo The goal. >docs/goals/cycle-1/GOAL.md; mv docs/goals/cycle-1 docs/goals/cycle-2; sed -i 's/c1-/c2-/g' docs/goals/cycle-2/BACKLOG.md") + "; git switch -q main; git worktree list; T architect \"$PWD\" 'Do it' --hold; echo 2 >$home/handoff-cycle; sleep 1; done_with app; pilot 'as --hold asked' 2; cat $home/pilot.log; T resume \"$PWD\"")]),
    "pilot-watches-the-batch": ("@batch-cap 30\n", [*ready("c1-001"), ("lead", "git merge -q --no-ff -m 'Merge c1-001' review/c1-001; finished; done_with app active; T resume \"$PWD\" >/dev/null; sed -i 's/^AUTOPLAN=.*/AUTOPLAN=1/' $home.team; touch ~/.omp/auto-omp/omp-app.started; pilot reminded 1; cat $home/pilot.log"),
        ("lead", "until pgrep -x omp >/dev/null; do sleep 0.1; done; printf '%s\\n' '{\"type\":\"message\",\"message\":{\"role\":\"toolResult\",\"content\":[{\"type\":\"text\",\"text\":\"FAILED a::b\\nok\\n  ✘ look\\nFAILED a::b\\n=== 2 failed ===\"}]}}' >>~/.omp/agent/sessions/-app/s.jsonl; touch -d '1 hour ago' ~/.omp/auto-omp/omp-app.started; pilot 'on this batch' 1; cat $home/pilot.log; T inbox"),
        ("lead", "sleep 3; touch -d '1 hour ago' ~/.omp/auto-omp/omp-app.started; pilot '2 on this batch' 1; T inbox"), ("lead", "touch .git/auto-team/.cap-wait; git switch -q --detach main; git branch -D team/batch; pilot '' 2; ls -A .git/auto-team")]),
}
OUTSIDE = "outside a repository every command now says so in the same single line"
# Two spaces below: the same command elsewhere is not meant to differ.
TWICE = "bash went on after its first error and printed a second one"
RESTARTS = "a start on a running team stops all of its agents first: bash restarted the integrator only"
MEANT = {
    "T status; T status nowhere; cd /tmp && T status /tmp": "the second error only followed from the first",  # what was typed: why Python answers differently. Such a step is shown, and does not count.
    "cd / && T todo": OUTSIDE,
    "T accept 001": "an id is the whole id: bash took c1-001 for it",
    "T mine": "it follows from T accept 001: c1-001 is still queued",
    "T mine; T inbox; T inbox": "mine says that there are unread messages",
    "T claim  c1-005": "without a recorded team bash stopped after the claim (FRESH: unbound variable) and did not show the item",
    "mkdir -p a/b && cd a/b && T claim c1-002; T todo; T claims": "below the top of a checkout bash found no backlog: todo knew no items and claim checked nothing",
    "T land 001": "an id is the whole id: bash landed c1-001 for it",
    "T land-commit /tmp main": TWICE,
    "T add /tmp 'core, S, P1: T — c'": TWICE,
    "T stop /tmp": TWICE,
    "T route /tmp": TWICE,
    "T start \"$PWD\" @nothing": "one line says that the goal's file cannot be read; bash showed cp's own error before it",
    "T start \"$PWD\" again 2": RESTARTS,
    "T; echo $?; T nonsense | head -3; T help | tail -2": "the help says what start does with a running team, that stop ends a start, and that the autopilot stays at the last cycle",
    "git merge -q --no-ff -m 'Merge c1-003' review/c1-003; T land-batch c1-009 c1-003":
        "bash stopped without a word after main had moved, because c1-009 is not in the queue, and c1-003 kept its claim and its entry",
    "T architect \"$PWD\" @nothing": "one line says that the brief cannot be read; bash showed cp's own error before it",
    "T architect \"$PWD\" x @nothing": "one line says that the roster cannot be read; bash showed cp's own error before it",
    "rm ~/.omp/auto-team/app.team; echo b >b; git add b; git commit -qm 'nobody knows the cap'": "without a recorded team the cap is 60 minutes, as everywhere: bash stopped with an unbound variable",
    "pilot; rm $home.team; pilot": "an autopilot without a team says so before it ends, in its log too, as with whatever ends it",
    "T land  c1-001": "without a recorded team nobody knows the gate: it says so, where bash stopped with an unbound variable",
}
OWN_GATE = "the agents are told to run the team's own gate, not `make test`, which it does not have"
ONE_WORD = "a path with a blank is one word of the commands that the program prints"
REPO_NAMES = {"roster-forms": "my app's ü", "goals-of-a-small-team": "my app's #ü"}  # the others are called app


SPOKEN = r"(land-batch-|land-|shots/)1\d{9}"  # a log's or a picture directory's name


def clean(text, e, who_scripts):
    """The text without what differs between any two runs: places, times, and queue entries' numbers."""
    text = text.replace(TESTS, "<tests>").replace(who_scripts, "<scripts>").replace(e.tmp, "<tmp>")
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", "<time>", text)
    text = re.sub(r"\b1\d{18}-", "<n>-", text)
    text = re.sub(SPOKEN, r"\1<time>", text)
    text = re.sub(r"\bopen (\d+h)?\d+m\b", "open <age>", text)
    text = re.sub(r"\barchive/20(?!25)\d{6}-\d{6}", "archive/<time>", text)
    text = re.sub(r"-land\.\w{6,8}\b", "-land.<x>", text)
    text = re.sub(r"^(\S*/auto-team\.sh|\S+: line \d+): line \d+:", "<bash>:", text, flags=re.M)
    text = re.sub(r"/tmp/tmp\.\w{10}\b|/tmp/tmp\w{8}\b", "<temporary>", text)
    text = re.sub(r"(/started|/handoff-since)\n1\d{9}\n", r"\1\n<time>\n", text)
    return re.sub(r"(refused-\S+|render-failed|push-failed)( *\n)1\d{9}\n", r"\1\2<time>\n", text)


# What a start writes outside .git/auto-team: the team's own files, the runs' settings and goals, the units and
# what systemctl was asked, the hooks. Not the runs' logs and sessions: they go on by themselves.
STARTED = (".omp/auto-team/**/*", ".omp/auto-omp/*.env", ".omp/auto-omp/*.goal.md", ".omp/auto-omp/*.dir", ".omp/auto-omp/*.card.md", ".config/systemd/user/*",
           ".config/auto-omp/*", ".fake-systemd/calls", "*/.omp/WATCHDOG.yml", "*/.env", "*/.git/info/exclude", "*/.git/hooks/pre-*[!e]")


def started(e):
    """The files of STARTED with what they say; a program is marked."""
    out = []
    for f in sorted({f for pattern in STARTED for f in glob.glob(pattern, root_dir=e.home, recursive=True)}):
        path = os.path.join(e.home, f)
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="backslashreplace") as text:
                said = "(the view's)" if f.endswith("/state.json") else text.read()  # it is written anew every few seconds
                out.append(f"~/{f}{' (runs)' * os.access(path, os.X_OK)}\n{said}")
    return "\n".join(out)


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
    return "\n".join([*out, started(e)])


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
        said = [e.team("start", e.repo, "Build it", "@" + os.path.join(e.tmp, "roster"), AUTO_TEAM_PREFLIGHT="0"), e.team("stop", e.repo)]
        out = [["the team's start", clean("".join(r.stdout + r.stderr for r in said) + files(e), e, e.scripts)]]
        for who, line in steps:
            cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
            r = e.sh("bash", "-c", 'T() { "$TEAM" "$@"; }\n' + AUTO + line, cwd=cwd, check=False, TEAM=os.path.join(e.scripts, "auto-team.sh"))
            said = f"status {r.returncode}\n--- stdout\n{r.stdout}--- stderr\n{r.stderr}--- files\n{files(e)}"
            out.append([f"{who}: {line}", clean(said, e, e.scripts)])
    return out


def without_quotes(text):
    """The text with each of those paths as it was printed before."""
    return re.sub(rf'"(@?<tmp>/h/(?:{"|".join(map(re.escape, REPO_NAMES.values()))})[^"\n]*)"', r"\1", text)


def why(name, step, old, new):
    """Why the difference in this step of a scenario is meant, or None."""
    if without_quotes(new) == old:
        return ONE_WORD
    if name == "goals-of-another-gate":
        return OWN_GATE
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
        meant = [d for d in differ if why(name, *d)]
        differ = [d for d in differ if not why(name, *d)]
        steps += len(old)
        bad += len(differ)
        print(f"{'ok  ' if not differ else 'DIFF'} {name}: {len(old)} steps" + (f", {len(differ)} differ" if differ else ""), flush=True)
        for what, x, y in meant + differ[:3]:  # the later ones usually follow from the first
            reason = why(name, what, x, y)
            print(f"  meant, {reason}: {what}" if reason else f"  at: {what}")
            print("".join("    " + l + "\n" for l in difflib.unified_diff(x.splitlines(), y.splitlines(), "old", "new", lineterm="", n=1)), end="")
    if not a.list:
        print(f"{steps} steps, {bad} differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
