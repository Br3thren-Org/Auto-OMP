#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7: one tester/integrator in the main
# checkout (owns the container stack, merges, runs every gate, pushes) and up to
# three coders in git worktrees (implement items on branches, unit tests only).
# Each agent is an auto-omp.sh run with subagents disabled, so the team uses at
# most 1 + coders agents (default 4) and never exceeds AUTO_AGENT_BUDGET.
#
#   auto-team.sh start  <repo> <goal-text | @goal-file> [coders]   # default 3 coders
#   auto-team.sh status <repo>                  # agents, claims, review queue
#   auto-team.sh attach <repo> [tester|coderN]  # detach: Ctrl-b d
#   auto-team.sh view   <repo>    # all agents in one window: coders left, tester right
#   auto-team.sh stop   <repo>
#   auto-team.sh resume <repo>
#
# Commands the agents use (run inside the repo or a worktree):
#   claim <item> | release <item> | claims
#   submit <item> "<note>"        coder: hand the current branch to the tester
#   next | accept <item> | reject <item> "<reason>"     tester: review queue
#   inbox                         read and clear your messages
set -euo pipefail

SELF="$(realpath "$0")"
HERE="$(dirname "$SELF")"
AUTO_OMP="$HERE/auto-omp.sh"
# shellcheck source=agent-budget.sh
source "$HERE/agent-budget.sh"
TEAM_HOME="${AUTO_TEAM_HOME:-$HOME/.omp/auto-team}"

die() { echo "auto-team: $*" >&2; exit 1; }

repo_root() { git -C "$1" rev-parse --show-toplevel 2>/dev/null || die "not a git repository: $1"; }
run_name() { echo "omp-$(basename "$1" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"; }
coder_dir() { echo "$1-coder$2"; }
team_file() { echo "$TEAM_HOME/$(basename "$1").team"; }

# Shared coordination state lives in the repo's common git dir, visible from every worktree.
team_dir() {
  local d; d="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || die "run this inside the repo or one of its worktrees"
  echo "$d/auto-team"
}
# Who is calling: "tester" in the main checkout, "coderN" in a worktree.
me() {
  local top main
  top="$(git rev-parse --show-toplevel)"
  main="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
  if [[ $top == "$main" ]]; then echo tester; else echo "${top##*-}"; fi
}
locked() { local t; t="$(team_dir)"; mkdir -p "$t"; flock "$t/.lock" "$@"; }
valid_item() { [[ $1 =~ ^[A-Za-z0-9._-]+$ ]] || die "bad item id: $1"; }

tester_goal() {
  local repo="$1" coders="$2" list="" i
  for ((i = 1; i <= coders; i++)); do list+=" $(coder_dir "$repo" "$i")"; done
  cat <<EOF
# ROLE: tester / integrator (1 of $((coders + 1)) agents on this repo)

You work in the main checkout \`$repo\` on branch main. $coders coder agent(s) work in parallel in git
worktrees ($list ) on branches \`team/<item>\`. They cannot run containers: you own the container stack
and every gate that needs it. Team tool: \`$SELF\` (below: \`T\`). Always call it by that full path.

Every time you finish a step, work in this order:
1. If the main checkout has uncommitted work left by an earlier run, finish it, gate it and commit it.
2. Review queue, in batches (\`T queue\` lists it; \`T next\` shows the oldest note). The live gates are
   slow, so run them once per batch, not once per item:
   a. \`git switch -C team/batch main\`. For each queued item, oldest first (up to about 6): review it
      (\`git log/diff main...team/<item>\` and its note), \`git merge --no-ff team/<item>\` (resolve
      conflicts yourself) and run \`make test\`. If the item is wrong or \`make test\` fails, undo that
      merge (\`git reset --hard ORIG_HEAD\`) and \`T reject <item> "<specific reason>"\`.
   b. Run the full live gates ONCE on team/batch: build, stack, integration, isolation, and every browser
      or live check the batch's notes ask for.
   c. If they pass: \`git switch main && git merge --ff-only team/batch\`, record each item's evidence
      in the progress/backlog files, commit, push, \`T accept <item>\` for each, and delete the merged
      \`team/<item>\` branches. main only ever moves forward to gated commits, because coders branch
      from it.
   d. If they fail: find the item at fault (rebuild the batch without it, or bisect), reject it with
      the evidence, keep the rest, and run the gates once more.
3. If nothing is queued, \`T claim <item>\` and do an item yourself, preferring ones that need the live
   stack, a browser or containers. Check \`T queue\` between steps of long work, and start a batch as soon
   as a few items are waiting, so coders aren't blocked.

Only you edit the backlog, progress and blockers files, tag milestones and push. Subagents are disabled:
the plan allows $((coders + 1)) agents in total and the team uses all of them. Never stop to ask questions.
EOF
}

coder_goal() {
  local repo="$1" n="$2" dir; dir="$(coder_dir "$1" "$2")"
  cat <<EOF
# ROLE: coder$n (one of several parallel coder agents on this repo)

You work in the git worktree \`$dir\`. The tester/integrator agent works in \`$repo\` (branch main),
owns the container stack, merges your branches and runs the live gates. Team tool: \`$SELF\`
(below: \`T\`). Always call it by that full path.

Rules:
- NEVER run containers or anything that starts them: no docker/podman/compose, and no \`make\` targets
  that build images or start/stop the stack (dev, up, build, down, reset, clean, wait, restart,
  test-integration, test-isolation, test-sandbox, test-falco, *-image, check-engine, rules-*, falco-*).
  They would clash with the tester's stack. Allowed: editing, \`make test\` (lint, typecheck, unit),
  frontend install/typecheck/build, and other checks that need no containers.
- Don't edit the backlog, progress or blockers files, don't tag, don't push, don't commit to main.
  Put evidence and anything the tester must verify live in your submit note.
- Subagents are disabled. Never stop to ask questions.

Loop:
1. \`T inbox\`: if an item was rejected, fix it on its branch first and resubmit it.
2. Pick the highest-priority OPEN item (by the project goal's rules) that isn't in \`T claims\` and can be
   built without the live stack. \`T claim <item>\`; if it's taken, pick another.
3. \`git switch -c team/<item> main\`, implement it with unit tests, get \`make test\` green, commit
   (\`feat(<item>): ...\`), then \`git rebase main\`.
4. \`T submit <item> "<what changed, how it was tested, what the tester must check live>"\`, then go
   straight back to 1. Don't wait for the review.
Stop only when no item you can claim remains.
EOF
}

write_goal() {  # <role text> <user goal file> <out>
  { printf '%s\n\n---\n\n# PROJECT GOAL (shared by the team; follow its standards, but your ROLE above decides who does what)\n\n' "$1"
    cat "$2"; } >"$3"
}

start_worker() {  # <dir> <goal file>
  AUTO_OMP_AGENTS=1 AUTO_OMP_CONFIG="$TEAM_HOME/no-subagents.yml" "$AUTO_OMP" start "$1" "@$2" 2>&1 | grep "^Started"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    [[ $# -ge 2 ]] || die "usage: $0 start <repo> <goal-text | @goal-file> [coders]"
    repo="$(repo_root "$1")"; goal="$2"; coders="${3:-3}"
    [[ $coders =~ ^[1-9]$ ]] || die "coders must be 1-9"
    name="$(basename "$repo")"
    mkdir -p "$TEAM_HOME/$name"
    if [[ $goal == @* ]]; then cp "${goal#@}" "$TEAM_HOME/$name/goal.md" || die "cannot read ${goal#@}"
    else printf '%s\n' "$goal" >"$TEAM_HOME/$name/goal.md"; fi

    # A solo run on the same checkout would fight the tester: stop it (its work stays in the tree).
    solo="$(run_name "$repo")"
    if live_runs | grep -q " omp:$solo\$"; then
      echo "Stopping the solo run '$solo' (the tester takes over its checkout and any uncommitted work)."
      "$AUTO_OMP" stop "$repo" >/dev/null
    fi
    check_budget $((coders + 1)) || die "not enough agent budget for 1 tester + $coders coders"

    printf 'task:\n  maxRecursionDepth: 0\n' >"$TEAM_HOME/no-subagents.yml"
    mkdir -p "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/auto-team/claims" \
             "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/auto-team/ready"
    for ((i = 1; i <= coders; i++)); do
      d="$(coder_dir "$repo" "$i")"
      if [[ ! -d $d ]]; then
        git -C "$repo" worktree add -q --detach "$d" main
        echo "Created worktree $d"
      fi
      [[ -f $repo/.env && ! -e $d/.env ]] && cp "$repo/.env" "$d/.env"
    done
    printf 'REPO=%q\nCODERS=%q\n' "$repo" "$coders" >"$(team_file "$repo")"

    write_goal "$(tester_goal "$repo" "$coders")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/tester.md"
    start_worker "$repo" "$TEAM_HOME/$name/tester.md"
    for ((i = 1; i <= coders; i++)); do
      write_goal "$(coder_goal "$repo" "$i")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/coder$i.md"
      start_worker "$(coder_dir "$repo" "$i")" "$TEAM_HOME/$name/coder$i.md"
    done
    echo "Team running on $repo: tester + $coders coder(s). '$0 status $repo' to check on it."
    ;;
  stop|resume)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <repo>"
    repo="$(repo_root "$1")"
    # shellcheck disable=SC1090
    source "$(team_file "$repo")" 2>/dev/null || die "no team recorded for $repo"
    "$AUTO_OMP" "$cmd" "$REPO"
    for ((i = 1; i <= CODERS; i++)); do "$AUTO_OMP" "$cmd" "$(coder_dir "$REPO" "$i")"; done
    [[ $cmd == stop ]] && tmux -L "auto-team-view-$(basename "$REPO" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')" kill-server 2>/dev/null || true
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <repo>"
    repo="$(repo_root "$1")"
    # shellcheck disable=SC1090
    source "$(team_file "$repo")" 2>/dev/null || die "no team recorded for $repo"
    "$AUTO_OMP" list | grep -F "$(run_name "$REPO")" || true
    echo "agents in use: $(live_runs | awk '{s+=$1} END {print s+0}') of $AGENT_BUDGET"
    cd "$REPO"
    echo "--- claims ---"; "$SELF" claims
    echo "--- waiting for the tester ---"; "$SELF" queue
    for f in "$(team_dir)"/inbox-*.md; do [[ -e $f ]] && echo "--- unread: $(basename "$f" .md) ---" && cat "$f"; done
    echo "--- recent ---"; tail -n 8 "$(team_dir)/log" 2>/dev/null || true
    ;;
  view)
    [[ $# -ge 1 ]] || die "usage: $0 view <repo>"
    repo="$(repo_root "$1")"
    # shellcheck disable=SC1090
    source "$(team_file "$repo")" 2>/dev/null || die "no team recorded for $repo"
    v="auto-team-view-$(basename "$REPO" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"
    # Each pane attaches to one agent's own tmux server and re-attaches if that drops.
    pane() {  # <run dir>
      local n; n="$(run_name "$1")"
      printf 'while :; do env -u TMUX tmux -L %q attach -t %q 2>/dev/null || { echo "%s is not running; retrying..."; sleep 5; }; done' \
        "auto-$n" "$n" "$n"
    }
    if ! tmux -L "$v" has-session -t view 2>/dev/null; then
      cols="$(tput cols 2>/dev/null || echo 240)"; lines="$(tput lines 2>/dev/null || echo 60)"
      tmux -L "$v" new-session -d -s view -x "$cols" -y "$lines" "$(pane "$REPO")"
      tmux -L "$v" select-pane -t view:0.0 -T tester
      # Coders: a left column (half the width), split into equal rows.
      tmux -L "$v" split-window -h -b -l 50% -t view:0.0 "$(pane "$(coder_dir "$REPO" 1)")"
      tmux -L "$v" select-pane -T coder1
      for ((i = 2; i <= CODERS; i++)); do
        tmux -L "$v" split-window -v -l "$(( 100 * (CODERS - i + 1) / (CODERS - i + 2) ))%" \
          "$(pane "$(coder_dir "$REPO" "$i")")"
        tmux -L "$v" select-pane -T "coder$i"
      done
      # The viewer uses Ctrl-a, so Ctrl-b still reaches the agent's own tmux; click a pane to type into it.
      tmux -L "$v" set -g prefix C-a \; set -g mouse on \; set -g status off \
        \; set -g pane-border-status top \; set -g pane-border-format ' #{pane_title} ' \
        \; set -g pane-active-border-style fg=green
      tmux -L "$v" select-pane -t view:0.0
    fi
    exec tmux -L "$v" attach -t view
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <repo> [tester|coderN]"
    repo="$(repo_root "$1")"; who="${2:-tester}"
    case "$who" in
      tester) exec "$AUTO_OMP" attach "$repo" ;;
      coder[0-9]) exec "$AUTO_OMP" attach "$(coder_dir "$repo" "${who#coder}")" ;;
      *) die "attach to tester or coderN" ;;
    esac
    ;;

  # ---- agent-facing commands ----
  claim)
    [[ $# -ge 1 ]] || die "usage: $0 claim <item>"
    valid_item "$1"; t="$(team_dir)"; mkdir -p "$t/claims"
    if mkdir "$t/claims/$1" 2>/dev/null; then
      me >"$t/claims/$1/owner"
      echo "[$(date -Is)] $(me) claimed $1" >>"$t/log"
      echo "claimed $1"
      if [[ $(me) != tester ]]; then
        cur="$(git symbolic-ref --short HEAD 2>/dev/null || echo detached)"
        [[ $cur == "team/$1" ]] || echo "Next: git switch -c team/$1 main   (you are on $cur; never reuse another item's branch)"
      fi
    else
      die "$1 is already claimed by $(cat "$t/claims/$1/owner" 2>/dev/null || echo someone); pick another item"
    fi
    ;;
  release)
    [[ $# -ge 1 ]] || die "usage: $0 release <item>"
    valid_item "$1"; t="$(team_dir)"
    rm -rf "${t:?}/claims/$1"; echo "[$(date -Is)] $(me) released $1" >>"$t/log"; echo "released $1"
    ;;
  claims)
    t="$(team_dir)"; found=0
    for d in "$t"/claims/*/; do [[ -d $d ]] || continue; found=1; printf '%-12s %s\n' "$(basename "$d")" "$(cat "$d/owner")"; done
    [[ $found == 1 ]] || echo "(none)"
    ;;
  submit)
    [[ $# -ge 2 ]] || die "usage: $0 submit <item> \"<note>\""
    valid_item "$1"; t="$(team_dir)"; who="$(me)"
    branch="$(git symbolic-ref --short HEAD 2>/dev/null)" || die "not on a branch"
    [[ $branch == "team/$1" ]] || die "submit $1 from branch team/$1 (you are on $branch): git switch -c team/$1 main, or git branch -m team/$1 if this branch holds only $1"
    (( $(git rev-list --count main..HEAD) > 0 )) || die "team/$1 has no commits beyond main; commit your work first"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit your changes first"
    git merge-base --is-ancestor main HEAD || die "rebase on main first: git rebase main"
    f="$t/ready/$(date +%s%N)-$1"
    mkdir -p "$t/ready"
    find "$t/ready" -type f -name "*-$1" -delete  # a resubmission replaces the earlier entry
    printf 'item: %s\ncoder: %s\nbranch: %s\ncommit: %s\n\n%s\n' "$1" "$who" "$branch" "$(git rev-parse --short HEAD)" "$2" >"$f"
    echo "[$(date -Is)] $who submitted $1 ($branch)" >>"$t/log"
    echo "submitted $1 on $branch; carry on with your next item"
    ;;
  queue)
    t="$(team_dir)"; found=0
    for f in "$t"/ready/*; do [[ -e $f ]] || continue; found=1; sed -n '1,4p' "$f" | tr '\n' ' '; echo; done
    [[ $found == 1 ]] || echo "(empty)"
    ;;
  next)
    t="$(team_dir)"
    f="$(find "$t/ready" -type f 2>/dev/null | sort | head -1)"
    if [[ -z $f ]]; then echo "review queue is empty: claim an item yourself"; else cat "$f"; fi
    ;;
  accept|reject)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <item> [\"<reason>\"]"
    valid_item "$1"; t="$(team_dir)"
    f="$(find "$t/ready" -type f -name "*-$1" 2>/dev/null | sort | head -1)"
    [[ -n $f ]] || die "$1 is not in the review queue"
    coder="$(sed -n 's/^coder: //p' "$f")"
    if [[ $cmd == accept ]]; then
      rm -rf "${t:?}/claims/$1"
      echo "[$(date -Is)] tester accepted $1 from $coder" >>"$t/log"
    else
      [[ $# -ge 2 ]] || die "usage: $0 reject <item> \"<reason>\""
      locked sh -c 'printf "## %s rejected\n%s\n\n" "$1" "$2" >>"$3"' _ "$1" "$2" "$t/inbox-$coder.md"
      echo "[$(date -Is)] tester rejected $1 from $coder" >>"$t/log"
    fi
    rm -f "$f"
    echo "$1 ${cmd}ed"
    ;;
  inbox)
    t="$(team_dir)"; f="$t/inbox-$(me).md"
    if [[ -s $f ]]; then locked sh -c 'cat "$1"; rm -f "$1"' _ "$f"; else echo "(no messages)"; fi
    ;;
  help|*)
    sed -n '2,20p' "$SELF" | sed 's/^# \{0,1\}//'
    [[ $cmd == help ]] || exit 1
    ;;
esac
