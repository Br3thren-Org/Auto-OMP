#!/usr/bin/env bash
# Plan the next cycle of work for a repo whose current goal is finished.
#
#   auto-plan.sh <repo> <omp|claude> [previous-goal-file]
#
# Runs a one-shot planning agent that studies the repo and the previous goal,
# then writes and commits docs/goals/cycle-N/GOAL.md and BACKLOG.md. Prints the
# GOAL.md path on success.
#
# The backlog is then held to the team's format (team-backlog.py lint). If the team's tools would
# drop or misread a line, the planner gets the list of problems and one more run to fix them. If the
# backlog is still wrong after that, the plan stays committed and the GOAL.md path is still printed,
# but the exit status is 3: fix the lines it lists before a team starts on that cycle.
#
#   omp:    omp -p with omp's default model (or AUTO_PLAN_OMP_MODEL), then
#           AUTO_PLAN_OMP_FALLBACK if that is set and the first model fails
#   claude: claude -p in the auto-claude profile with AUTO_PLAN_CLAUDE_MODEL (default "sonnet")
#
# If the repo has an auto-team roster (~/.omp/auto-team/<repo>/roster), the planner uses its lanes
# as the backlog's area names, so lanes and the area cap keep working in the new cycle, and sizes
# the backlog to the team (about three items per agent, 30 to 100).
# Areas also come from the repo's area briefs (docs/goals/roles/<area>.md).
# If the repo has docs/goals/ROADMAP.md, every cycle is planned as the next step along it, so an
# unattended team keeps heading for the same long-term target instead of choosing afresh each cycle.
set -euo pipefail

die() { echo "auto-plan: $*" >&2; exit 1; }

[[ $# -ge 2 ]] || die "usage: $0 <repo> <omp|claude> [previous-goal-file]"
repo="$(git -C "$1" rev-parse --show-toplevel 2>/dev/null)" || die "not a git repository: $1"
harness="$2"; prev="${3:-}"
[[ $harness == omp || $harness == claude ]] || die "harness must be omp or claude"
HERE="$(dirname "$(realpath "$0")")"

n=1
for d in "$repo"/docs/goals/cycle-*/; do
  [[ -d $d ]] || continue
  k="${d%/}"; k="${k##*cycle-}"
  [[ $k =~ ^[0-9]+$ ]] && (( k >= n )) && n=$((k + 1))
done
rel="docs/goals/cycle-$n"; dir="$repo/$rel"

# The team's lanes, if it has a roster: the backlog's areas should use these names.
roster="${AUTO_TEAM_HOME:-$HOME/.omp/auto-team}/$(basename "$repo")/roster"
lanes=""; min_items=30; max_items=60
if [[ -f $roster ]]; then
  agents="$(sed -e 's/#.*//' -e '/^[[:space:]]*@/d' "$roster" | grep -c '|' || true)"
  if (( agents > 8 )); then
    max_items=$(( agents * 3 )); (( max_items > 100 )) && max_items=100
    min_items=$(( max_items * 2 / 3 ))
  fi
  lanes="$(sed -e 's/#.*//' -e '/^[[:space:]]*@/d' "$roster" | awk -F'|' 'NF >= 3 { gsub(/[[:space:]]/, "", $3); n = split($3, a, ","); for (i = 1; i <= n; i++) if (a[i] != "" && a[i] != "*") print a[i] }' | sort -u | paste -sd, -)"
fi
# Area briefs (docs/goals/roles/<area>.md, printed to agents when they claim an item) name areas too.
roles="$(git -C "$repo" ls-tree --name-only main docs/goals/roles/ 2>/dev/null | sed -n 's|^docs/goals/roles/\(.*\)\.md$|\1|p' | grep -v '^README$' | paste -sd, -)" || true
[[ -n $roles ]] && lanes="$(printf '%s,%s' "$lanes" "$roles" | tr ',' '\n' | grep -v '^$' | sort -u | paste -sd, -)"
area_rule=""
[[ -n $lanes ]] && area_rule="
     Use these area names, which are the team's lanes (agents take items in their own lanes first, in the order the roster lists them): $lanes. Add a new area only for work none of them fits."

# What the fast lane already proves, so the planner doesn't send that work to the live lane.
gate_rule=""
fast_gate="$(sed -n 's/^[[:space:]]*@fast-gate[[:space:]]\{1,\}//p' "$roster" 2>/dev/null | tail -1)" || true
[[ -n $fast_gate ]] && gate_rule=" Every item without [stack] lands after this gate passes, so whatever it covers needs no [stack]: $fast_gate"

roadmap_rule=""
roadmap="$(git -C "$repo" show main:docs/goals/ROADMAP.md 2>/dev/null || cat "$repo/docs/goals/ROADMAP.md" 2>/dev/null || true)"
if [[ -n $roadmap ]]; then
  roadmap_rule="
   The project has a roadmap, docs/goals/ROADMAP.md, printed below. Plan this cycle as the next step along it: pick the unfinished roadmap work that matters most now, and keep the roadmap's standards and limits. If every phase of the roadmap is met, choose freely as above.

Roadmap (docs/goals/ROADMAP.md):
---
$roadmap
---
"
fi

prev_text="(none recorded)"
[[ -n $prev && -f $prev ]] && prev_text="$(cat "$prev")"

prompt="You are the planner for an autonomous coding team that works on this repository 24/7. Its previous goal is finished. Plan the next cycle. You are running unattended: never ask questions, decide.

1. Study the repository: README, docs (ADRs, architecture, capabilities), progress, backlog and blockers files, the git log, the code layout, and the previous goal below. Check what was actually finished and what is still open, blocked or WONTFIX.
2. Choose the most valuable next goal for this project's users: open blockers, real gaps, hardening, reliability, performance, test depth, UX, docs, and WONTFIX items that have become feasible. Don't repeat finished work.$roadmap_rule
3. Write two files:
   - $rel/BACKLOG.md: $min_items to $max_items concrete items, each small enough for one agent to implement and test in about two hours, ordered by priority and grouped by area, one per line in this format:
     - [ ] c$n-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
     P0 items are required for the cycle's Definition of Done, P1 are expected, P2 are nice to have. Write \"needs: c$n-NNN, ...\" only for items that must be DONE on main first (agents can't claim an item until its needs are DONE); leave it out when there are none, and avoid long chains so many agents can work in parallel.$area_rule
     Add [stack] only to items whose acceptance can't be checked without real running services: the container stack, a sandbox, host networking, or a measurement on them. It puts an item in a slow batch, so never add it just because the item concerns that area. Unit and contract tests, builds, and browser or accessibility tests that stub the backend's replies are not [stack] when the repository can run them without the stack. If one small part of an item needs live services, split that part into its own [stack] item.$gate_rule
     Add [tester] to items that only the integrator may do: work that is mainly editing the backlog, progress or blockers files, tagging, releasing or pushing. The other agents skip them; the integrator does them itself.
   - $rel/GOAL.md, under 3500 characters: the mission (2 to 4 sentences); the loop (pick the highest-priority OPEN item in $rel/BACKLOG.md, implement it, test it, mark it [x] with DONE(<sha>) or WONTFIX(<reason>), commit); the quality bar and gates, reusing the project's existing gates and conventions; a milestone tag cycle-$n.N every 10 finished items; and the Definition of Done: every item DONE or WONTFIX with a reason, the full gates green, and a summary of the cycle added to the progress file.
4. Change no code. Commit only those two files, with explicit paths, even if other files are modified: git add $rel/GOAL.md $rel/BACKLOG.md && git commit -m \"plan: cycle $n goal and backlog\". Push if the repository has a remote.
5. Reply with the path $rel/GOAL.md and nothing else.

Previous goal:
---
$prev_text"

cd "$repo"
if [[ $harness == omp ]]; then
  # An empty entry means omp's own default model (no --model flag).
  # AUTO_PLAN_OMP_MODEL wins; else the roster's "@route planner" line, if the team has one.
  routed="" fb=""
  if [[ -z ${AUTO_PLAN_OMP_MODEL:-} && -f $roster ]]; then
    IFS=$'\x1f' read -r routed _ _ fb < <(python3 -B "$HERE/team-route.py" resolve "$roster" /dev/null /dev/null planner | tr '\t' '\037') || true
  fi
  models=("${AUTO_PLAN_OMP_MODEL:-$routed}")
  [[ -n $fb && -z ${AUTO_PLAN_OMP_FALLBACK:-} ]] && models+=("$fb")
  [[ -n ${AUTO_PLAN_OMP_FALLBACK:-} ]] && models+=("$AUTO_PLAN_OMP_FALLBACK")
fi
run_planner() {  # <prompt>: one planning run; status 0 if a model answered and the goal file is there
  case "$harness" in
    omp)
      local m
      for m in "${models[@]}"; do
        echo "auto-plan: planning with ${m:-the omp default model}" >&2
        if timeout 3600 omp -p --approval-mode yolo ${m:+--model "$m"} "$1" </dev/null >&2 && [[ -f $dir/GOAL.md ]]; then return 0; fi
        echo "auto-plan: ${m:-the omp default model} failed" >&2
      done
      return 1 ;;
    claude)
      CLAUDE_CONFIG_DIR="${AUTO_CLAUDE_PROFILE:-$HOME/.claude-auto}" timeout 3600 claude -p \
        --permission-mode bypassPermissions --model "${AUTO_PLAN_CLAUDE_MODEL:-sonnet}" "$1" >&2 ;;
  esac
}
run_planner "$prompt" || die "planner ($harness) failed$([[ $harness == omp ]] && echo " with every model")"

[[ -f $dir/GOAL.md && -f $dir/BACKLOG.md ]] || die "planner did not write $rel/GOAL.md and BACKLOG.md"
# Commit the plan ourselves if the planner forgot (only these two paths).
if ! git ls-files --error-unmatch "$rel/GOAL.md" "$rel/BACKLOG.md" >/dev/null 2>&1; then
  git add "$rel/GOAL.md" "$rel/BACKLOG.md"
  git commit -q -m "plan: cycle $n goal and backlog" -- "$rel/GOAL.md" "$rel/BACKLOG.md"
fi

# The roster's agents as team-backlog.py wants them, for the count of items that can start at once.
team=()
if [[ -f $roster ]]; then
  mapfile -t team < <(sed -e 's/#.*//' -e '/^[[:space:]]*@/d' "$roster" | awk -F'|' 'NF >= 3 { for (i = 1; i <= 3; i++) gsub(/[[:space:]]/, "", $i); print $1 ":" $2 ":" $3 }')
fi
lint() { python3 -B "$HERE/team-backlog.py" lint "$rel/BACKLOG.md" "$(wc -c <"$dir/GOAL.md")" 1 "${team[@]}" <"$dir/BACKLOG.md"; }
commit_plan() {  # <message>: commit the two files if they differ from HEAD
  [[ -z $(git status --porcelain -- "$rel/GOAL.md" "$rel/BACKLOG.md") ]] && return 0
  git add "$rel/GOAL.md" "$rel/BACKLOG.md" && git commit -q -m "$1" -- "$rel/GOAL.md" "$rel/BACKLOG.md"
}
rc=0
if ! problems="$(lint)"; then
  # No FAIL line means the check itself stopped on the file, which the planner can't be asked to fix.
  fails="$(grep '^FAIL' <<<"$problems")" || die "could not check $rel/BACKLOG.md (the error is above); it must be UTF-8 text: fix it and commit it before a team starts on this cycle"
  echo "auto-plan: the backlog is not in the team's format; sending it back to the planner once" >&2
  echo "$fails" >&2
  run_planner "You are the planner for an autonomous coding team. You wrote $rel/BACKLOG.md and $rel/GOAL.md for its next cycle, and the team's tools cannot read the backlog as it is. You are running unattended: never ask questions.

Fix every problem below in those two files and change nothing else. An item is one line:
  - [ ] c$n-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
with 'needs: ...' left out when there are none, and [stack] or [tester] after the parentheses when it applies.
Then: git add $rel/GOAL.md $rel/BACKLOG.md && git commit -m \"plan: repair cycle $n backlog\". Push if the repository has a remote.

The problems:
$fails" || true
  [[ -f $dir/GOAL.md && -f $dir/BACKLOG.md ]] || die "the planner removed $rel/GOAL.md or BACKLOG.md while repairing the backlog; get them back from the last commit that has them (git -C $repo log --oneline -- $rel)"
  commit_plan "plan: repair cycle $n backlog"
  if ! problems="$(lint)"; then
    echo "auto-plan: $rel/BACKLOG.md is still not in the team's format after one repair. Fix the lines below in it and commit it before a team starts on this cycle:" >&2
    grep '^FAIL' <<<"$problems" >&2 || true
    rc=3
  fi
fi
(( rc )) || grep '^warn' <<<"$problems" >&2 || true
# Counted after the repair: an item the team could not see at first counts once it is fixed, and
# a backlog with too few items the team can see is no plan, whatever else is wrong with it.
items="$(grep -c '^- \[ \]' "$dir/BACKLOG.md" || true)"
(( items >= 10 )) || die "$rel/BACKLOG.md has only $items open items"
echo "$dir/GOAL.md"
exit "$rc"
