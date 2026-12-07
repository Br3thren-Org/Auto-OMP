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
# Autopilot (on unless AUTO_TEAM_AUTOPLAN=0): a pilot service watches the team.
# When the tester and every coder have completed their goals, it stops the
# team, has auto-plan.sh write and commit the next cycle's goal and backlog
# (docs/goals/cycle-N/), and restarts the team on it. AUTO_TEAM_MAX_CYCLES
# (default 0 = unlimited) caps the number of planned cycles.
#
# Commands the agents use (run inside the repo or a worktree):
#   claim <item> | release <item> | claims
#   submit <item> "<note>"        coder: hand the current branch to the tester
#   next | accept <item> | reject <item> "<reason>"     tester: review queue
#   review | reviewed <item> "<notes>"   coder with nothing left to claim: pre-review
#                                 a queued item (rebase, resolve conflicts, make test)
#   inbox                         read and clear your messages
set -euo pipefail

SELF="$(realpath "$0")"
HERE="$(dirname "$SELF")"
AUTO_OMP="$HERE/auto-omp.sh"
# shellcheck source=agent-budget.sh
source "$HERE/agent-budget.sh"
TEAM_HOME="${AUTO_TEAM_HOME:-$HOME/.omp/auto-team}"

die() { echo "auto-team: $*" >&2; exit 1; }

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
pilot_unit() { echo "auto-team-pilot@$1.service"; }
install_pilot_unit() {
  mkdir -p "$UNIT_DIR"
  local tmp; tmp="$(mktemp)"
  cat >"$tmp" <<EOF
[Unit]
Description=Auto-Team autopilot (%i)

[Service]
Type=simple
Restart=always
RestartSec=60
Environment=PATH=%h/.local/bin:%h/.bun/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$(printf '%q' "$SELF") __pilot %i

[Install]
WantedBy=default.target
EOF
  if ! cmp -s "$tmp" "$UNIT_DIR/auto-team-pilot@.service"; then
    mv "$tmp" "$UNIT_DIR/auto-team-pilot@.service"
    systemctl --user daemon-reload
  else
    rm -f "$tmp"
  fi
}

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
# Is <item> tagged [tester] in the newest cycle backlog on main? Coders may not claim those.
tester_only() {
  local b
  b="$(git ls-tree -d --name-only main docs/goals/ 2>/dev/null | grep '/cycle-[0-9]*$' | sort -V | tail -1)" || return 1
  [[ -n $b ]] || return 1
  git show "main:$b/BACKLOG.md" 2>/dev/null | grep -E "^- \[.\] $1[ :(].*\[tester\]" -q
}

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
   slow, so run them once per batch, not once per item. Batch size: up to about 12 items; when more than
   20 are queued, up to about 25, taking \`reviewed-by:\` entries first, so one gate run covers more work.
   a. \`git switch -C team/batch main\`. For each queued item, oldest first: review it
      (\`git log/diff main...<branch>\` and its note), \`git merge --no-ff <branch>\`, where <branch> is the
      entry's \`branch:\` line (resolve conflicts yourself), and run \`make test\`. If the item is wrong or
      \`make test\` fails, undo that merge (\`git reset --hard ORIG_HEAD\`) and \`T reject <item> "<reason>"\`.
      Entries marked \`reviewed-by:\` were already rebased onto main, conflict-resolved, tested with
      \`make test\` and reviewed by an idle coder on a \`review/<item>\` branch: prefer them, just skim
      them, and run \`make test\` once after merging them rather than after each one.
   b. Run the full live gates ONCE on team/batch: build, stack, integration, isolation, and every browser
      or live check the batch's notes ask for.
   c. If they pass: \`git switch main && git merge --ff-only team/batch\`, record each item's evidence
      in the progress/backlog files, commit, push, \`T accept <item>\` for each, and delete the merged
      \`team/<item>\` and \`review/<item>\` branches. main only ever moves forward to gated commits, because coders branch
      from it.
   d. If they fail: find the item at fault (rebuild the batch without it, or bisect), reject it with
      the evidence, keep the rest, and run the gates once more.
3. If nothing is queued, \`T claim <item>\` and do an item yourself. Items tagged [tester] (and any item
   that is mainly editing the backlog, progress or blockers files) are yours alone: coders can't do them,
   so do them before the cycle ends. Coders implement [stack] items too and leave the live check to you,
   so after [tester] items, take only stack work that needs hands-on debugging against the running stack.
   Check \`T queue\` between steps of long work, and start a batch as soon as a few items are waiting, so
   coders aren't blocked. A coder's [stack] item arrives with the live checks it needs in its note: run
   them in the batch gate, and reject it with the output if they fail.
4. CI (GitHub Actions) belongs to the coders: don't debug CI yourself. If a run on main fails, note the
   run id and failing job in the progress file so a coder can claim the CI item, and keep gating.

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
- CI (GitHub Actions) items are yours: read failed runs with \`gh run list\` / \`gh run view <id> --log-failed\`,
  fix the workflow or code, reproduce what you can without containers, then prove it on GitHub: push
  only your own branch (\`git push -u origin team/<item>\`, never main), \`gh workflow run <workflow> --ref team/<item>\`,
  and \`gh run watch\`. Once it passes, \`git push origin --delete team/<item>\` and submit with the run URL.
- Don't edit the backlog, progress or blockers files, don't tag, don't commit to main, and push nothing but
  your own branch for a CI item (above).
  Put evidence and anything the tester must verify live in your submit note.
- Subagents are disabled. Never stop to ask questions.

Loop:
1. \`T inbox\`: if an item was rejected, fix it on its branch first and resubmit it.
2. Pick the highest-priority OPEN item (by the project goal's rules) that isn't in \`T claims\`.
   Skip items tagged [tester] and items that are mainly editing the backlog, progress or blockers files:
   only the tester may do those, so never claim them. \`T claim <item>\`; if it's taken, pick another.
   Items tagged [stack] are yours too: write the code, unit tests and any live/integration/e2e tests
   without running containers, and in the submit note give the tester the exact live commands to run
   and what they must show. The tester runs them in its batch gate.
3. \`git switch -c team/<item> main\`, implement it with unit tests, get \`make test\` green, commit
   (\`feat(<item>): ...\`), then \`git rebase main\`.
4. \`T submit <item> "<what changed, how it was tested, what the tester must check live>"\`, then go
   straight back to 1. Don't wait for the review.
5. When no item is left to claim, help the tester instead: \`T review\` hands you the oldest queued item
   that isn't yours and isn't being reviewed. Follow its instructions: rebase it onto main on a
   \`review/<item>\` branch, resolve conflicts, get \`make test\` green, check it against the item's
   acceptance criterion and fix small problems. Then \`T reviewed <item> "<notes>"\`, or, if it needs real
   rework, \`T reject <item> "<specific reason>"\` (it goes back to its author). Then go back to 1.
Stop only when there is nothing to claim, \`T review\` finds nothing, and your inbox is empty.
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
    # Keep the autopilot settings and cycle count across restarts.
    AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-1}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-0}"; CYCLE=0
    if [[ -f $(team_file "$repo") ]]; then
      # shellcheck disable=SC1090
      source "$(team_file "$repo")"
      AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-${AUTOPLAN:-1}}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-${MAX_CYCLES:-0}}"
    fi
    printf 'REPO=%q\nCODERS=%q\nAUTOPLAN=%q\nMAX_CYCLES=%q\nCYCLE=%q\n' \
      "$repo" "$coders" "$AUTOPLAN" "$MAX_CYCLES" "${CYCLE:-0}" >"$(team_file "$repo")"

    write_goal "$(tester_goal "$repo" "$coders")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/tester.md"
    start_worker "$repo" "$TEAM_HOME/$name/tester.md"
    for ((i = 1; i <= coders; i++)); do
      write_goal "$(coder_goal "$repo" "$i")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/coder$i.md"
      start_worker "$(coder_dir "$repo" "$i")" "$TEAM_HOME/$name/coder$i.md"
    done
    date +%s >"$TEAM_HOME/$name/started"
    if [[ $AUTOPLAN == 1 ]]; then
      install_pilot_unit
      systemctl --user enable -q --now "$(pilot_unit "$name")"
    fi
    echo "Team running on $repo: tester + $coders coder(s). '$0 status $repo' to check on it."
    if [[ $AUTOPLAN == 1 ]]; then echo "Autopilot on: when the team finishes, it plans the next cycle and restarts the team."; fi
    ;;
  __pilot)  # called by systemd: watch the team, plan the next cycle when it's finished
    name="$1"; log="$TEAM_HOME/$name/pilot.log"
    note() { echo "[$(date -Is)] $*" >>"$log"; }
    # Is anything left on the board: claims, queued items, fresh review locks or unread inbox messages?
    board_busy() {
      local t="$1" f
      [[ -n $(find "$t/claims" "$t/ready" -mindepth 1 -maxdepth 1 2>/dev/null | head -1) ]] && return 0
      [[ -n $(find "$t/reviewing" -mindepth 1 -maxdepth 1 -type d -mmin -120 2>/dev/null | head -1) ]] && return 0
      for f in "$t"/inbox-*.md; do [[ -s $f ]] && return 0; done
      return 1
    }
    idle=0
    while sleep 120; do
      # shellcheck disable=SC1090
      source "$TEAM_HOME/$name.team" || exit 1
      [[ ${AUTOPLAN:-1} == 1 ]] || exit 0
      # Give a fresh team time to open its new sessions before reading their state.
      (( $(date +%s) - $(cat "$TEAM_HOME/$name/started" 2>/dev/null || echo 0) > 600 )) || continue
      [[ $("$AUTO_OMP" goal-state "$REPO") == complete ]] || { idle=0; continue; }
      busy=""
      for ((i = 1; i <= CODERS; i++)); do
        [[ $("$AUTO_OMP" goal-state "$(coder_dir "$REPO" "$i")") == active ]] && busy+=" coder$i"
      done
      if [[ -n $busy ]]; then
        # A coder can keep its goal open with nothing left to do (e.g. waiting on a tester-only
        # item). Once the tester is done and the board has stayed empty for 10 minutes, hand over.
        t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
        if board_busy "$t"; then idle=0; continue; fi
        idle=$((idle + 1))
        (( idle >= 5 )) || continue
        note "tester finished and the board has been empty for 10 minutes; still-active coders:$busy"
      fi
      idle=0
      if (( MAX_CYCLES > 0 && CYCLE >= MAX_CYCLES )); then
        note "team finished; reached AUTO_TEAM_MAX_CYCLES=$MAX_CYCLES, not planning more"
        exit 0
      fi
      note "team finished its goal; stopping it and planning cycle $((CYCLE + 1))"
      "$AUTO_OMP" stop "$REPO" >>"$log" 2>&1 || true
      for ((i = 1; i <= CODERS; i++)); do "$AUTO_OMP" stop "$(coder_dir "$REPO" "$i")" >>"$log" 2>&1 || true; done
      # Archive the old cycle's coordination state and put every checkout back on main.
      t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
      a="$t/archive/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$a" "$t/claims" "$t/ready"
      mv "$t/claims" "$t/ready" "$t/reviewing" "$a"/ 2>/dev/null || true
      mv "$t"/inbox-*.md "$a"/ 2>/dev/null || true
      mkdir -p "$t/claims" "$t/ready"
      if [[ -z $(git -C "$REPO" status --porcelain --untracked-files=no) ]]; then
        git -C "$REPO" switch -q main 2>>"$log" || true
      else
        note "main checkout has uncommitted changes; the next tester will pick them up"
      fi
      for ((i = 1; i <= CODERS; i++)); do
        d="$(coder_dir "$REPO" "$i")"
        if [[ -z $(git -C "$d" status --porcelain --untracked-files=no) ]]; then
          git -C "$d" switch -q --detach main 2>>"$log" || true
        else
          note "$d has uncommitted changes; left as is"
        fi
      done
      if ! goal="$("$HERE/auto-plan.sh" "$REPO" omp "$TEAM_HOME/$name/goal.md" 2>>"$log")"; then
        note "planning failed (see above); retrying in about 20 minutes"
        date +%s >"$TEAM_HOME/$name/started"; sleep 1200
        continue
      fi
      sed -i "s/^CYCLE=.*/CYCLE=$((CYCLE + 1))/" "$TEAM_HOME/$name.team"
      note "planned cycle $((CYCLE + 1)): $goal; restarting the team"
      "$SELF" start "$REPO" "@$goal" "$CODERS" >>"$log" 2>&1 || note "team restart failed"
    done
    ;;
  stop|resume)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <repo>"
    repo="$(repo_root "$1")"
    # shellcheck disable=SC1090
    source "$(team_file "$repo")" 2>/dev/null || die "no team recorded for $repo"
    if [[ $cmd == stop ]]; then
      systemctl --user disable -q --now "$(pilot_unit "$(basename "$REPO")")" 2>/dev/null || true
    elif [[ ${AUTOPLAN:-1} == 1 ]]; then
      install_pilot_unit
      date +%s >"$TEAM_HOME/$(basename "$REPO")/started"
      systemctl --user enable -q --now "$(pilot_unit "$(basename "$REPO")")"
    fi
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
    echo "autopilot: $( [[ ${AUTOPLAN:-1} == 1 ]] && systemctl --user is-active "$(pilot_unit "$(basename "$REPO")")" || echo off)   cycle: ${CYCLE:-0}$( (( ${MAX_CYCLES:-0} > 0 )) && echo " of $MAX_CYCLES")"
    for w in "$REPO" $(for ((i = 1; i <= CODERS; i++)); do coder_dir "$REPO" "$i"; done); do
      printf '  %-28s goal: %s\n' "$(basename "$w")" "$("$AUTO_OMP" goal-state "$w")"
    done
    tail -n 3 "$TEAM_HOME/$(basename "$REPO")/pilot.log" 2>/dev/null | sed 's/^/  pilot: /' || true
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
    if [[ $(me) != tester ]] && tester_only "$1"; then
      die "$1 is tagged [tester]: only the tester may do it; pick another item"
    fi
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
    for f in "$t"/ready/*; do
      [[ -e $f ]] || continue; found=1
      sed -n '1,4p' "$f" | tr '\n' ' '
      r="$(sed -n 's/^reviewed-by: //p' "$f")"; [[ -n $r ]] && printf '[reviewed by %s]' "$r"
      [[ -z $r && -d $t/reviewing/$(sed -n 's/^item: //p' "$f") ]] && printf '[being reviewed]'
      echo
    done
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
      echo "[$(date -Is)] $(me) accepted $1 from $coder" >>"$t/log"
    else
      [[ $# -ge 2 ]] || die "usage: $0 reject <item> \"<reason>\""
      locked sh -c 'printf "## %s rejected\n%s\n\n" "$1" "$2" >>"$3"' _ "$1" "$2" "$t/inbox-$coder.md"
      echo "[$(date -Is)] $(me) rejected $1 from $coder" >>"$t/log"
    fi
    rm -f "$f"; rm -rf "${t:?}/reviewing/$1"
    echo "$1 ${cmd}ed"
    ;;
  review)
    t="$(team_dir)"; who="$(me)"
    [[ $who != tester ]] || die "review is for coders; the tester uses next"
    mkdir -p "$t/reviewing"
    find "$t/reviewing" -mindepth 1 -maxdepth 1 -type d -mmin +120 -exec rm -rf {} +  # stale locks
    for f in $(find "$t/ready" -type f 2>/dev/null | sort); do
      grep -q '^reviewed-by:' "$f" && continue
      item="$(sed -n 's/^item: //p' "$f")"
      [[ $(sed -n 's/^coder: //p' "$f") == "$who" ]] && continue
      mkdir "$t/reviewing/$item" 2>/dev/null || continue
      echo "$who" >"$t/reviewing/$item/owner"
      echo "[$(date -Is)] $who reviewing $item" >>"$t/log"
      cat "$f"
      branch="$(sed -n 's/^branch: //p' "$f")"
      cat <<EOF

--- you are reviewing $item ---
1. Commit or stash anything in your worktree, then: git switch -c review/$item $branch && git rebase main
   (resolve any conflicts so the item still does what its note says).
2. make test must be green. Check the change against $item's acceptance criterion in the backlog,
   and fix small problems with extra commits on review/$item.
3. Then: $SELF reviewed $item "<what you checked or fixed, what the tester must still verify live>"
   Or, if it needs real rework: $SELF reject $item "<specific reason>"
EOF
      exit 0
    done
    echo "nothing to review"
    ;;
  reviewed)
    [[ $# -ge 2 ]] || die "usage: $0 reviewed <item> \"<notes>\""
    valid_item "$1"; t="$(team_dir)"; who="$(me)"
    f="$(find "$t/ready" -type f -name "*-$1" 2>/dev/null | sort | head -1)"
    [[ -n $f ]] || die "$1 is not in the review queue"
    branch="$(git symbolic-ref --short HEAD 2>/dev/null)" || die "not on a branch"
    [[ $branch == "review/$1" ]] || die "run this on branch review/$1 (you are on $branch)"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit your changes first"
    git merge-base --is-ancestor main HEAD || die "rebase on main first: git rebase main"
    sed -i -e "1,4s|^branch: .*|branch: review/$1|" -e "1,4s|^commit: .*|commit: $(git rev-parse --short HEAD)|" "$f"
    printf '\nreviewed-by: %s\n%s\n' "$who" "$2" >>"$f"
    rm -rf "${t:?}/reviewing/$1"
    echo "[$(date -Is)] $who reviewed $1" >>"$t/log"
    echo "$1 marked reviewed on review/$1; go back to step 1 of your loop"
    ;;
  inbox)
    t="$(team_dir)"; f="$t/inbox-$(me).md"
    if [[ -s $f ]]; then locked sh -c 'cat "$1"; rm -f "$1"' _ "$f"; else echo "(no messages)"; fi
    ;;
  help|*)
    sed -n '2,29p' "$SELF" | sed 's/^# \{0,1\}//'
    [[ $cmd == help ]] || exit 1
    ;;
esac
