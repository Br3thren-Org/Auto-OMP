#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7. One integrator works in the main checkout (owns the
# container stack, merges batches, runs every gate, pushes). Every other agent works in its own git
# worktree (<repo>-<name>) on team/<item> branches and runs only container-free checks.
# Each agent is an auto-omp.sh run with subagents disabled, so a team of N agents uses N slots of
# the agent budget (agent-budget.sh).
#
#   auto-team.sh start  <repo> <goal-text | @goal-file> [coders | @roster-file]   # default 3 coders
#   auto-team.sh status <repo>                  # agents, claims, review queue
#   auto-team.sh view   <repo>                  # every agent in one clickable window
#   auto-team.sh attach <repo> [agent]          # one agent (default: the integrator); detach: Ctrl-b d
#   auto-team.sh stop   <repo>
#   auto-team.sh resume <repo>
#   auto-team.sh budget [N]                     # show or set the total agent budget
#   auto-team.sh advisors <repo>                # rewrite every agent's advisor config from the roster
#
# Roster file: one agent per line, "name | kind | lanes | role description". '#' starts a comment.
#   kind:  integrator (exactly one) | builder | reviewer (reviews first) | auditor (audits main)
#   lanes: comma-separated backlog areas the agent prefers, or * for any
#   "@area-cap N" limits how many items of one area are built at once (default: no limit).
#   "@advisor <kind|*> <model>" pairs each agent of that kind with an omp advisor on <model> that
#   reviews its work every few turns and steers it ("off" disables advisors for that kind).
#   "@advisor-every N" sets how many turns apart those reviews are (default 3).
# A plain number instead of a roster means: an integrator called "tester" plus that many builders.
#
# Autopilot (on unless AUTO_TEAM_AUTOPLAN=0): a pilot service watches the team. When the integrator
# has completed its goal and the other agents have too (or the board has stayed empty for 10
# minutes), it stops the team, has auto-plan.sh write and commit the next cycle's goal and backlog
# (docs/goals/cycle-N/), and restarts the team on it. AUTO_TEAM_MAX_CYCLES caps the cycles.
#
# Commands the agents use (run inside the repo or a worktree):
#   todo                          list the items you can claim now (yours first)
#   claim <item> | release <item> | claims
#   submit <item> "<note>"        hand the current branch to the integrator
#   queue | next | accept <item> | reject <item> "<reason>"     integrator: review queue
#   review | reviewed <item> "<notes>"     pre-review a queued item on review/<item>
#   inbox | tell <agent> "<message>"       read your messages / message another agent
#   wait                          block until there is something to do (at most AUTO_TEAM_WAIT s)
#   heavy <command...>            run a heavy command (make test) in a shared CPU slot
#   audit | audited               auditors: commits on main since the last audit / mark them audited
set -euo pipefail

SELF="$(realpath "$0")"
HERE="$(dirname "$SELF")"
AUTO_OMP="$HERE/auto-omp.sh"
BACKLOG_PY="$HERE/team-backlog.py"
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

safe() { printf '%s' "$1" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//'; }
repo_root() { git -C "$1" rev-parse --show-toplevel 2>/dev/null || die "not a git repository: $1"; }
run_name() { echo "omp-$(safe "$(basename "$1")")"; }
team_file() { echo "$TEAM_HOME/$(basename "$1").team"; }
agent_dir() { if [[ $2 == tester ]]; then echo "$1"; else echo "$1-$2"; fi; }  # <repo> <agent id>
trim() { local x="$1"; x="${x#"${x%%[![:space:]]*}"}"; printf '%s' "${x%"${x##*[![:space:]]}"}"; }

# ---- roster ----
# Prints "id|kind|lanes|name|role" per agent, the integrator first. The integrator's id is always
# "tester" (its worktree is the main checkout); its roster name is only a label.
roster_agents() {
  local line name kind lanes role first="" rest=""
  while IFS= read -r line || [[ -n $line ]]; do
    line="${line%%#*}"
    [[ $line =~ ^[[:space:]]*$ || $line =~ ^[[:space:]]*@ ]] && continue
    IFS='|' read -r name kind lanes role <<<"$line"
    name="$(trim "$name")"; kind="$(trim "$kind")"; lanes="$(trim "${lanes:-*}")"; role="$(trim "${role:-}")"
    [[ -n $lanes ]] || lanes='*'
    if [[ $kind == integrator ]]; then first="tester|$kind|*|$name|$role"
    else rest+="$name|$kind|$lanes|$name|$role"$'\n'; fi
  done <"$1"
  [[ -n $first ]] && printf '%s\n' "$first"
  printf '%s' "$rest"
}
roster_setting() { sed -n "s/^[[:space:]]*@$2[[:space:]]\{1,\}\([0-9]\{1,\}\).*/\1/p" "$1" | tail -1; }
roster_check() {  # <file>: die unless the roster is valid
  local f="$1" n=0 integ=0 line name kind lanes seen=" "
  [[ -f $f ]] || die "no roster file: $f"
  while IFS= read -r line || [[ -n $line ]]; do
    line="${line%%#*}"
    [[ $line =~ ^[[:space:]]*$ || $line =~ ^[[:space:]]*@ ]] && continue
    IFS='|' read -r name kind lanes _ <<<"$line"
    name="$(trim "$name")"; kind="$(trim "$kind")"; lanes="$(trim "${lanes:-*}")"
    [[ $name =~ ^[a-z][a-z0-9_]{0,15}$ ]] || die "roster: bad name '$name' (lowercase letters, digits, _; at most 16)"
    [[ $seen == *" $name "* ]] && die "roster: duplicate name '$name'"
    seen+="$name "
    case "$kind" in
      integrator) integ=$((integ + 1)) ;;
      builder|reviewer|auditor) [[ $name != tester ]] || die "roster: only the integrator may be called 'tester'" ;;
      *) die "roster: '$name' has unknown kind '$kind' (integrator, builder, reviewer or auditor)" ;;
    esac
    [[ -z $lanes || $lanes =~ ^[*]$|^[A-Za-z0-9_-]+(,[A-Za-z0-9_-]+)*$ ]] || die "roster: '$name' has bad lanes '$lanes'"
    n=$((n + 1))
  done <"$f"
  (( integ == 1 )) || die "roster: needs exactly one integrator (found $integ)"
  (( n >= 2 )) || die "roster: needs the integrator plus at least one other agent"
}
gen_roster() {  # <coders> <out>
  { echo "# generated: an integrator plus $1 coders"
    echo "tester | integrator | * | Tester and integrator"
    local i; for ((i = 1; i <= $1; i++)); do echo "coder$i | builder | * | Coder"; done; } >"$2"
}
load_roster() {
  IDS=(); KINDS=(); LANES=(); NAMES=(); ROLES=()
  local id kind lanes name role
  while IFS='|' read -r id kind lanes name role; do
    [[ -n $id ]] || continue
    IDS+=("$id"); KINDS+=("$kind"); LANES+=("$lanes"); NAMES+=("$name"); ROLES+=("$role")
  done < <(roster_agents "$1")
}
# Source a team's settings and roster. Teams recorded before rosters existed (CODERS=N) get one.
load_team() {
  local tf; tf="$(team_file "$1")"
  [[ -f $tf ]] || die "no team recorded for $1"
  ROSTER=""; CODERS=""; AUTOPLAN=""; MAX_CYCLES=""; CYCLE=""
  # shellcheck disable=SC1090
  source "$tf"
  if [[ -z $ROSTER || ! -f $ROSTER ]]; then
    ROSTER="$TEAM_HOME/$(basename "$REPO")/roster"
    [[ -f $ROSTER ]] || { mkdir -p "$(dirname "$ROSTER")"; gen_roster "${CODERS:-3}" "$ROSTER"; }
  fi
  load_roster "$ROSTER"
  AREA_CAP="$(roster_setting "$ROSTER" area-cap)"; AREA_CAP="${AREA_CAP:-0}"
}
save_team() {
  printf 'REPO=%q\nROSTER=%q\nAUTOPLAN=%q\nMAX_CYCLES=%q\nCYCLE=%q\n' \
    "$REPO" "$ROSTER" "${AUTOPLAN:-1}" "${MAX_CYCLES:-0}" "${CYCLE:-0}" >"$(team_file "$REPO")"
}

# ---- agent-side context ----
# Shared coordination state lives in the repo's common git dir, visible from every worktree.
team_dir() {
  local d; d="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || die "run this inside the repo or one of its worktrees"
  echo "$d/auto-team"
}
main_repo() { dirname "$(git rev-parse --path-format=absolute --git-common-dir)"; }
# Who is calling: "tester" (the integrator) in the main checkout, else the worktree's agent name.
me() {
  local top main; top="$(git rev-parse --show-toplevel)"; main="$(main_repo)"
  if [[ $top == "$main" ]]; then echo tester; else top="$(basename "$top")"; echo "${top#"$(basename "$main")-"}"; fi
}
whoami_team() {  # sets ME, MY_KIND, MY_LANES, AREA_CAP for the calling agent
  local main i; main="$(main_repo)"; ME="$(me)"
  MY_KIND=builder; MY_LANES='*'; AREA_CAP=0
  [[ $ME == tester ]] && MY_KIND=integrator
  if [[ -f $(team_file "$main") ]]; then
    load_team "$main"
    for i in "${!IDS[@]}"; do
      if [[ ${IDS[i]} == "$ME" ]]; then MY_KIND="${KINDS[i]}"; MY_LANES="${LANES[i]}"; fi
    done
  fi
  return 0
}
is_integ() { [[ $MY_KIND == integrator ]] && echo 1 || echo 0; }
locked() { local t; t="$(team_dir)"; mkdir -p "$t"; flock "$t/.lock" "$@"; }
valid_item() { [[ $1 =~ ^[A-Za-z0-9._-]+$ ]] || die "bad item id: $1"; }
# The newest cycle backlog on main, as a git object name (empty if there is none).
backlog_ref() {
  local b; b="$(git ls-tree -d --name-only main docs/goals/ 2>/dev/null | grep '/cycle-[0-9]*$' | sort -V | tail -1)" || true
  [[ -n $b ]] && git cat-file -e "main:$b/BACKLOG.md" 2>/dev/null && echo "main:$b/BACKLOG.md"
  return 0
}
backlog() {  # <mode> [args...]: run team-backlog.py on the backlog for the calling agent
  local ref; ref="$(backlog_ref)"
  [[ -n $ref ]] || return 2
  git show "$ref" | python3 "$BACKLOG_PY" "$1" "$(team_dir)" "$ME" "$MY_LANES" "$(is_integ)" "${AREA_CAP:-0}" "${@:2}"
}
reviewable() {  # queued items the calling agent could pre-review
  local t; t="$(team_dir)"; local f n=0
  for f in "$t"/ready/*; do
    [[ -e $f ]] || continue
    grep -q '^reviewed-by:' "$f" && continue
    [[ $(sed -n 's/^coder: //p' "$f") == "$ME" ]] && continue
    [[ -d $t/reviewing/$(sed -n 's/^item: //p' "$f") ]] && continue
    n=$((n + 1))
  done
  echo "$n"
}

# ---- role prompts ----
team_table() {
  local i lanes
  for i in "${!IDS[@]}"; do
    lanes="${LANES[i]}"; [[ $lanes == '*' ]] && lanes="any area"
    printf -- '- %s (%s; %s)%s\n' "${NAMES[i]}" "${KINDS[i]}" "$lanes" "${ROLES[i]:+: ${ROLES[i]}}"
  done
}

integrator_goal() {
  local repo="$1" n="${#IDS[@]}"
  cat <<EOF
# ROLE: integrator (1 of $n agents on this repo; roster name: ${NAMES[0]}${ROLES[0]:+ — ${ROLES[0]}})

You work in the main checkout \`$repo\` on branch main. The other $((n - 1)) agents work in git worktrees
named \`$repo-<name>\` on branches \`team/<item>\`. They cannot run containers: you own the container
stack and every gate that needs it. Team tool: \`$SELF\` (below: \`T\`). Always call it by that full path.

The team:
$(team_table)

Every time you finish a step, work in this order:
1. If the main checkout has uncommitted work left by an earlier run, finish it, gate it and commit it.
2. \`T inbox\`: messages from the other agents (auditors' findings, questions). Turn real findings into
   backlog items or a rejection, answer with \`T tell <agent> "<text>"\` when useful, and ignore noise.
3. Review queue, in batches (\`T queue\` lists it; \`T next\` shows the oldest note). The live gates are
   slow, so run them once per batch, not once per item. Batch size: up to about 12 items; when more than
   20 are queued, up to about 25, taking \`reviewed-by:\` entries first, so one gate run covers more work.
   a. \`git switch -C team/batch main\`. For each queued item, oldest first: review it
      (\`git log/diff main...<branch>\` and its note), \`git merge --no-ff <branch>\`, where <branch> is the
      entry's \`branch:\` line (resolve conflicts yourself), and run \`make test\`. If the item is wrong or
      \`make test\` fails, undo that merge (\`git reset --hard ORIG_HEAD\`) and \`T reject <item> "<reason>"\`.
      Entries marked \`reviewed-by:\` were already rebased onto main, conflict-resolved, tested with
      \`make test\` and reviewed by another agent on a \`review/<item>\` branch: prefer them, just skim
      them, and run \`make test\` once after merging them rather than after each one.
   b. Run the full live gates ONCE on team/batch: build, stack, integration, isolation, and every browser
      or live check the batch's notes ask for.
   c. If they pass: \`git switch main && git merge --ff-only team/batch\`, record each item's evidence
      in the progress/backlog files, commit, push, \`T accept <item>\` for each, and delete the merged
      \`team/<item>\` and \`review/<item>\` branches. main only ever moves forward to gated commits, because
      the other agents branch from it, and an item's dependants can only be claimed once it is marked DONE
      on main, so record DONE promptly.
   d. If they fail: find the item at fault (rebuild the batch without it, or bisect), reject it with
      the evidence, keep the rest, and run the gates once more.
4. If nothing is queued, \`T todo\` and claim an item yourself. Items tagged [tester] (and any item that
   is mainly editing the backlog, progress or blockers files) are yours alone: the others can't do them,
   so do them before the cycle ends. The others implement [stack] items too and leave the live check to
   you, so after [tester] items, take only stack work that needs hands-on debugging against the running
   stack. Check \`T queue\` between steps of long work, and start a batch as soon as a few items are
   waiting, so nobody is blocked. A [stack] item arrives with the live checks it needs in its note: run
   them in the batch gate, and reject it with the output if they fail.
5. CI (GitHub Actions) belongs to the other agents: don't debug CI yourself. If a run on main fails, note
   the run id and failing job in the progress file so someone can claim the CI item, and keep gating.
6. If there is nothing to gate, nothing to claim and your inbox is empty, run \`T wait\` (it returns as
   soon as something arrives, or after 5 minutes) and start again from 1.

Only you edit the backlog, progress and blockers files, tag milestones and push. Subagents are disabled:
the plan allows $n agents in total and the team uses all of them. Never stop to ask questions.
Stop only when the backlog is finished, the queue is empty and the project's Definition of Done is met.
EOF
}

worker_rules() {
  cat <<EOF
Rules:
- NEVER run containers or anything that starts them: no docker/podman/compose, and no \`make\` targets
  that build images or start/stop the stack (dev, up, build, down, reset, clean, wait, restart, health,
  test-integration, test-isolation, e2e, sim-day, *-image and the like). They would clash with the
  integrator's stack. Allowed: editing, \`make test\` (lint, typecheck, unit), frontend install/typecheck/
  build, and other checks that need no containers.
- Run heavy commands through \`T heavy\` (e.g. \`T heavy make test\`): it waits for one of a few shared CPU
  slots, so $((${#IDS[@]} - 1)) agents don't overload the machine at once.
- CI (GitHub Actions) items are claimable by anyone: read failed runs with \`gh run list\` / \`gh run view <id> --log-failed\`,
  fix the workflow or code, reproduce what you can without containers, then prove it on GitHub: push
  only your own branch (\`git push -u origin team/<item>\`, never main), \`gh workflow run <workflow> --ref team/<item>\`,
  and \`gh run watch\`. Once it passes, \`git push origin --delete team/<item>\` and submit with the run URL.
- Don't edit the backlog, progress or blockers files, don't tag, don't commit to main, and push nothing but
  your own branch for a CI item (above). Put evidence and anything the integrator must verify live in
  your submit note.
- Subagents are disabled. Never stop to ask questions.
EOF
}

claim_steps() {  # the claim-and-build steps, numbered from $1
  local a="$1"
  cat <<EOF
$a. \`T todo\` lists the items you can claim now: open, unclaimed, every \`needs:\` item DONE on main, and
   its area not at the team's cap, highest priority first and your lanes first. Claim the first one in
   your lanes (\`T claim <item>\`); take one from another lane only when yours has none. \`T claim\`
   refuses [tester] items, items whose needs aren't DONE and areas at the cap: pick another.
   Items tagged [stack] are yours too: write the code, unit tests and any live/integration/e2e tests
   without running containers, and in the submit note give the integrator the exact live commands to run
   and what they must show. The integrator runs them in its batch gate.
$((a + 1)). \`git switch -c team/<item> main\`, write the tests first, implement the item, get \`T heavy make test\`
   green, commit (\`feat(<item>): ...\`), then \`git rebase main\`.
$((a + 2)). \`T submit <item> "<what changed, how it was tested, what the integrator must check live>"\`, then go
   straight back to step 1. Don't wait for the review.
EOF
}

review_step() {
  cat <<EOF
$1. \`T review\` hands you the oldest queued item that isn't yours and isn't being reviewed. Follow its
   instructions: rebase it onto main on a \`review/<item>\` branch, resolve conflicts, get
   \`T heavy make test\` green, check it against the item's acceptance criterion and fix small problems.
   Then \`T reviewed <item> "<notes>"\`, or, if it needs real rework, \`T reject <item> "<specific reason>"\`
   (it goes back to its author). Then go back to step 1.
EOF
}

worker_goal() {  # <repo> <index into the roster arrays>
  local repo="$1" i="$2" dir id kind lanes
  id="${IDS[i]}"; kind="${KINDS[i]}"; lanes="${LANES[i]}"; dir="$(agent_dir "$repo" "$id")"
  [[ $lanes == '*' ]] && lanes="any area"
  cat <<EOF
# ROLE: $id — $kind (one of ${#IDS[@]} agents on this repo)

${ROLES[i]:+Your job: ${ROLES[i]}.
}Your lanes (backlog areas): $lanes. Work mainly in your lanes' modules; use other modules through
their API contracts and the repo map rather than reading them wholesale.

You work in the git worktree \`$dir\`. The integrator (${NAMES[0]}) works in \`$repo\` (branch main),
owns the container stack, merges your branches and runs the live gates. Team tool: \`$SELF\`
(below: \`T\`). Always call it by that full path. \`T tell <agent> "<text>"\` messages another agent
(\`T tell ${NAMES[0]} ...\` reaches the integrator).

The team:
$(team_table)

$(worker_rules)

Loop:
1. \`T inbox\`: if an item was rejected, fix it on its branch first and resubmit it; act on other messages.
EOF
  case "$kind" in
    builder)
      claim_steps 2
      review_step 5
      cat <<EOF
6. If there is nothing to claim, nothing to review and your inbox is empty, run \`T wait\` (it returns as
   soon as something turns up, or after 5 minutes) and go back to step 1.
Stop only when \`T todo\` says the backlog is finished, \`T review\` finds nothing and your inbox is empty.
EOF
      ;;
    reviewer)
      review_step 2
      claim_steps 3
      cat <<EOF
6. If there is nothing to review, nothing to claim and your inbox is empty, run \`T wait\` (it returns as
   soon as something turns up, or after 5 minutes) and go back to step 1.
Reviewing comes first: other agents' work waits on you. Never review your own items.
Stop only when \`T todo\` says the backlog is finished, \`T review\` finds nothing and your inbox is empty.
EOF
      ;;
    auditor)
      cat <<EOF
2. \`T audit\` shows the commits gated onto main since your last audit. Check them in your worktree
   (\`git switch --detach main\`): run \`T heavy make test\`; compare each DONE item with its acceptance
   criterion and the spec; look for spec drift (changes not recorded in the decisions file), progress
   claims without a passing test, tests that assert nothing, regressions, and security or tenant-safety
   gaps. Then \`T audited\`.
3. Report each real finding, with evidence, to the integrator: \`T tell ${NAMES[0]} "<item or commit: what is
   wrong, the evidence, the fix you suggest>"\`. Don't fix it yourself and don't edit the backlog files;
   the integrator turns findings into backlog items.
$(review_step 4)
5. With nothing to audit or review, claim an item in your lanes as in a builder's loop (\`T todo\`,
   \`T claim\`, branch, tests, \`T submit\`).
6. Otherwise run \`T wait\` and go back to step 1.
Stop only when \`T todo\` says the backlog is finished and \`T audit\` shows nothing new.
EOF
      ;;
  esac
}

write_goal() {  # <role text> <user goal file> <out>
  { printf '%s\n\n---\n\n# PROJECT GOAL (shared by the team; follow its standards, but your ROLE above decides who does what)\n\n' "$1"
    cat "$2"; } >"$3"
}

# ---- advisors ----
# Each agent gets <dir>/.omp/WATCHDOG.yml (kept out of git via info/exclude): a "steerer" that checks
# its work whenever it stops, and, when the roster names an advisor model for its kind, a "guide"
# that reviews every few turns. The steerer overrides any user-level advisor of the same name.
roster_advisor() {  # <roster> <kind>: the advisor model for that kind, else for *, else ""
  local m
  m="$(sed -n "s/^[[:space:]]*@advisor[[:space:]]\{1,\}$2[[:space:]]\{1,\}\([^[:space:]#]\{1,\}\).*/\1/p" "$1" | tail -1)"
  [[ -n $m ]] || m="$(sed -n 's/^[[:space:]]*@advisor[[:space:]]\{1,\}[*][[:space:]]\{1,\}\([^[:space:]#]\{1,\}\).*/\1/p' "$1" | tail -1)"
  printf '%s' "$m"
}
advisor_focus() {  # <kind>: what an advisor watches for in that kind of agent
  case "$1" in
    integrator) cat <<'EOF'
This agent is the integrator. It owns main: it reviews queued items in batches (T queue, T next),
runs every gate before it accepts, merges, keeps main green, pushes, and answers its inbox. Flag:
- accepting or merging without running the gates, or ignoring a failing gate;
- letting the review queue or the inbox pile up while it does something else;
- building backlog items itself that builders could take, or editing a builder's branch for them;
- rejecting without a concrete, actionable reason;
- leaving main broken, or tagging and pushing without the gates passing.
EOF
    ;;
    reviewer) cat <<'EOF'
This agent is a reviewer. It pre-reviews queued items (T review, T reviewed) before the integrator
merges them. Flag:
- approving without reading the diff against the item's criterion or without running its tests;
- vague notes; every note needs a file, a line and the concrete fix;
- drifting into building features itself instead of reviewing.
EOF
    ;;
    auditor) cat <<'EOF'
This agent is an auditor. It audits new commits on main (T audit, T audited) and reports problems to
the owner with T tell. Flag:
- findings without evidence (file:line, a reproduction or a failing command);
- editing code itself instead of reporting;
- marking commits audited without actually reading them.
EOF
    ;;
    *) cat <<'EOF'
This agent is a builder. It claims one backlog item (T claim), builds only that on its branch, meets
the item's criterion with tests, runs the container-free checks, and hands it over with T submit.
Flag:
- working on something it hasn't claimed, or on two items at once;
- changes outside the item's scope, or rewriting code another area owns without need;
- missing or weak tests, or saying it's done without having run them;
- retrying the same failing command or approach over and over instead of changing tack;
- a finished item that was never submitted, or a claim held while it sits idle.
EOF
    ;;
  esac
}
yaml_block() { sed 's/^/      /'; }  # indent text under a "|" block scalar in an advisor entry
write_advisors() {  # <agent dir> <kind> <goal file>
  local d="$1" kind="$2" goal="$3" model every f ex
  f="$d/.omp/WATCHDOG.yml"
  if git -C "$d" ls-files --error-unmatch .omp/WATCHDOG.yml >/dev/null 2>&1; then
    echo "auto-team: $f is tracked by git; leaving it alone" >&2; return 0
  fi
  ex="$(git -C "$d" rev-parse --path-format=absolute --git-common-dir)/info/exclude"
  mkdir -p "$(dirname "$ex")" "$d/.omp"
  grep -qxF '/.omp/' "$ex" 2>/dev/null || echo '/.omp/' >>"$ex"
  model="$(roster_advisor "$ROSTER" "$kind")"
  every="$(roster_setting "$ROSTER" advisor-every)"; every="${every:-3}"
  local shared
  shared="You advise one agent of an autonomous team that builds this repo without a human watching.
Its full role, rules and the project goal are in $goal; read it when you need to check something.
Only flag what matters: quote the evidence and give the concrete next step in a sentence or two.
Never tell it to stop, to wait for a human, or to use sudo. Don't repeat a note it has acted on."
  {
    echo "# Written by auto-team.sh from the roster; rewritten on every start."
    echo "instructions: |"; printf '%s\n' "$shared" | sed 's/^/  /'
    echo "advisors:"
    echo "  - name: steerer"
    if [[ $model == off ]]; then echo "    enabled: false"
    elif [[ -n $model ]]; then printf '    model: "%s"\n' "$model"; fi
    echo "    scope: main"
    echo "    reviewMode: agent-end"
    echo "    tools: [read, grep, glob]"
    echo "    instructions: |"
    { advisor_focus "$kind"
      echo "It has just stopped. If its goal isn't finished, or the last piece of work is untested,"
      echo "unsubmitted or off-scope, raise a concern with the exact next step (often: T wait, then T todo)."
    } | yaml_block
    if [[ -n $model && $model != off ]]; then
      echo "  - name: guide"
      printf '    model: "%s"\n' "$model"
      echo "    scope: main"
      echo "    reviewMode: turn"
      echo "    reviewInterval: $every"
      echo "    syncBacklog: \"off\""
      echo "    tools: [read, grep, glob]"
      echo "    instructions: |"
      { advisor_focus "$kind"
        echo "Review its recent turns while it works. Stay quiet when it's on track."
      } | yaml_block
    fi
  } >"$f.tmp"
  mv "$f.tmp" "$f"
}
write_all_advisors() {  # <repo>: needs load_team
  local repo="$1" name i
  name="$(basename "$repo")"
  write_advisors "$repo" integrator "$TEAM_HOME/$name/tester.md"
  for ((i = 1; i < ${#IDS[@]}; i++)); do
    write_advisors "$(agent_dir "$repo" "${IDS[i]}")" "${KINDS[i]}" "$TEAM_HOME/$name/${IDS[i]}.md"
  done
}

start_worker() {  # <dir> <goal file>
  AUTO_OMP_AGENTS=1 AUTO_OMP_CONFIG="$TEAM_HOME/no-subagents.yml" "$AUTO_OMP" start "$1" "@$2" 2>&1 | grep "^Started" || true
}

view_name() { echo "auto-team-view-$(safe "$(basename "$1")")"; }

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    [[ $# -ge 2 ]] || die "usage: $0 start <repo> <goal-text | @goal-file> [coders | @roster-file]"
    repo="$(repo_root "$1")"; goal="$2"; spec="${3:-}"
    name="$(basename "$repo")"
    mkdir -p "$TEAM_HOME/$name"
    if [[ $goal == @* ]]; then
      [[ ${goal#@} -ef $TEAM_HOME/$name/goal.md ]] || cp "${goal#@}" "$TEAM_HOME/$name/goal.md" || die "cannot read ${goal#@}"
    else printf '%s\n' "$goal" >"$TEAM_HOME/$name/goal.md"; fi

    # Keep the autopilot settings and cycle count across restarts.
    AUTOPLAN=1; MAX_CYCLES=0; CYCLE=0; ROSTER=""
    if [[ -f $(team_file "$repo") ]]; then
      # shellcheck disable=SC1090
      source "$(team_file "$repo")"
    fi
    AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-${AUTOPLAN:-1}}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-${MAX_CYCLES:-0}}"
    REPO="$repo"
    dest="$TEAM_HOME/$name/roster"
    if [[ $spec == @* ]]; then
      roster_check "${spec#@}"
      [[ ${spec#@} -ef $dest ]] || cp "${spec#@}" "$dest"
    elif [[ -n $spec ]]; then
      [[ $spec =~ ^[1-9][0-9]?$ ]] || die "the third argument is a number of coders (1-99) or @roster-file"
      gen_roster "$spec" "$dest"
    elif [[ -z $ROSTER || ! -f $ROSTER ]]; then
      gen_roster "${CODERS:-3}" "$dest"
    elif [[ ! $ROSTER -ef $dest ]]; then
      cp "$ROSTER" "$dest"
    fi
    ROSTER="$dest"; roster_check "$ROSTER"
    save_team
    load_team "$repo"
    n="${#IDS[@]}"

    # A solo run on the same checkout would fight the integrator: stop it (its work stays in the tree).
    solo="$(run_name "$repo")"
    if live_runs | grep -q " omp:$solo\$"; then
      echo "Stopping the solo run '$solo' (the integrator takes over its checkout and any uncommitted work)."
      "$AUTO_OMP" stop "$repo" >/dev/null
    fi
    check_budget "$n" || die "not enough agent budget for a team of $n (see '$0 budget')"

    printf 'task:\n  maxRecursionDepth: 0\n' >"$TEAM_HOME/no-subagents.yml"
    t="$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/auto-team"
    mkdir -p "$t/claims" "$t/ready"
    for ((i = 1; i < n; i++)); do
      d="$(agent_dir "$repo" "${IDS[i]}")"
      if [[ ! -d $d ]]; then
        git -C "$repo" worktree add -q --detach "$d" main
        echo "Created worktree $d"
      fi
      [[ -f $repo/.env && ! -e $d/.env ]] && cp "$repo/.env" "$d/.env"
    done

    write_goal "$(integrator_goal "$repo")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/tester.md"
    write_all_advisors "$repo"
    start_worker "$repo" "$TEAM_HOME/$name/tester.md"
    for ((i = 1; i < n; i++)); do
      write_goal "$(worker_goal "$repo" "$i")" "$TEAM_HOME/$name/goal.md" "$TEAM_HOME/$name/${IDS[i]}.md"
      # Stagger the launches so a big team doesn't hit the provider all in the same second.
      (( n > 6 )) && sleep 2
      start_worker "$(agent_dir "$repo" "${IDS[i]}")" "$TEAM_HOME/$name/${IDS[i]}.md"
    done
    date +%s >"$TEAM_HOME/$name/started"
    if [[ $AUTOPLAN == 1 ]]; then
      install_pilot_unit
      systemctl --user enable -q --now "$(pilot_unit "$name")"
    fi
    echo "Team of $n running on $repo. '$0 status $repo' to check on it, '$0 view $repo' to watch it."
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
      [[ -f $TEAM_HOME/$name.team ]] || exit 1
      # shellcheck disable=SC1090
      REPO="$(source "$TEAM_HOME/$name.team"; echo "$REPO")"
      load_team "$REPO"
      [[ ${AUTOPLAN:-1} == 1 ]] || exit 0
      # Give a fresh team time to open its new sessions before reading their state.
      (( $(date +%s) - $(cat "$TEAM_HOME/$name/started" 2>/dev/null || echo 0) > 600 )) || continue
      [[ $("$AUTO_OMP" goal-state "$REPO") == complete ]] || { idle=0; continue; }
      busy=""
      for ((i = 1; i < ${#IDS[@]}; i++)); do
        [[ $("$AUTO_OMP" goal-state "$(agent_dir "$REPO" "${IDS[i]}")") == active ]] && busy+=" ${IDS[i]}"
      done
      if [[ -n $busy ]]; then
        # An agent can keep its goal open with nothing left to do (e.g. waiting on a tester-only
        # item). Once the integrator is done and the board has stayed empty for 10 minutes, hand over.
        t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
        if board_busy "$t"; then idle=0; continue; fi
        idle=$((idle + 1))
        (( idle >= 5 )) || continue
        note "integrator finished and the board has been empty for 10 minutes; still-active agents:$busy"
      fi
      idle=0
      if (( MAX_CYCLES > 0 && CYCLE >= MAX_CYCLES )); then
        note "team finished; reached AUTO_TEAM_MAX_CYCLES=$MAX_CYCLES, not planning more"
        exit 0
      fi
      note "team finished its goal; stopping it and planning cycle $((CYCLE + 1))"
      for ((i = 0; i < ${#IDS[@]}; i++)); do "$AUTO_OMP" stop "$(agent_dir "$REPO" "${IDS[i]}")" >>"$log" 2>&1 || true; done
      # Archive the old cycle's coordination state and put every checkout back on main.
      t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
      a="$t/archive/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$a" "$t/claims" "$t/ready"
      mv "$t/claims" "$t/ready" "$t/reviewing" "$a"/ 2>/dev/null || true
      mv "$t"/inbox-*.md "$a"/ 2>/dev/null || true
      mkdir -p "$t/claims" "$t/ready"
      if [[ -z $(git -C "$REPO" status --porcelain --untracked-files=no) ]]; then
        git -C "$REPO" switch -q main 2>>"$log" || true
      else
        note "main checkout has uncommitted changes; the next integrator will pick them up"
      fi
      for ((i = 1; i < ${#IDS[@]}; i++)); do
        d="$(agent_dir "$REPO" "${IDS[i]}")"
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
      "$SELF" start "$REPO" "@$goal" "@$ROSTER" >>"$log" 2>&1 || note "team restart failed"
    done
    ;;
  stop|resume)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <repo>"
    load_team "$(repo_root "$1")"
    if [[ $cmd == stop ]]; then
      systemctl --user disable -q --now "$(pilot_unit "$(basename "$REPO")")" 2>/dev/null || true
    elif [[ ${AUTOPLAN:-1} == 1 ]]; then
      install_pilot_unit
      date +%s >"$TEAM_HOME/$(basename "$REPO")/started"
      systemctl --user enable -q --now "$(pilot_unit "$(basename "$REPO")")"
    fi
    for ((i = 0; i < ${#IDS[@]}; i++)); do
      [[ $cmd == resume && $i -gt 0 && ${#IDS[@]} -gt 6 ]] && sleep 2
      "$AUTO_OMP" "$cmd" "$(agent_dir "$REPO" "${IDS[i]}")" || true
    done
    [[ $cmd == stop ]] && tmux -L "$(view_name "$REPO")" kill-server 2>/dev/null || true
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <repo>"
    load_team "$(repo_root "$1")"
    echo "agents in use: $(live_runs | awk '{s+=$1} END {print s+0}') of $AGENT_BUDGET   team size: ${#IDS[@]}"
    echo "autopilot: $( if [[ ${AUTOPLAN:-1} == 1 ]]; then systemctl --user is-active "$(pilot_unit "$(basename "$REPO")")" || true; else echo off; fi)   cycle: ${CYCLE:-0}$( (( ${MAX_CYCLES:-0} > 0 )) && echo " of $MAX_CYCLES")"
    for ((i = 0; i < ${#IDS[@]}; i++)); do
      d="$(agent_dir "$REPO" "${IDS[i]}")"; n="$(run_name "$d")"
      if tmux -L "auto-$n" has-session -t "$n" 2>/dev/null; then up=running; else up=stopped; fi
      printf '  %-16s %-10s %-8s goal: %s\n' "${NAMES[i]}" "${KINDS[i]}" "$up" "$("$AUTO_OMP" goal-state "$d")"
    done
    tail -n 3 "$TEAM_HOME/$(basename "$REPO")/pilot.log" 2>/dev/null | sed 's/^/  pilot: /' || true
    cd "$REPO"
    echo "--- claims ---"; "$SELF" claims
    echo "--- waiting for the integrator ---"; "$SELF" queue
    for f in "$(team_dir)"/inbox-*.md; do [[ -e $f ]] && echo "--- unread: $(basename "$f" .md) ---" && head -c 2000 "$f"; done
    echo "--- recent ---"; tail -n 8 "$(team_dir)/log" 2>/dev/null || true
    ;;
  view)
    [[ $# -ge 1 ]] || die "usage: $0 view <repo>"
    load_team "$(repo_root "$1")"
    v="$(view_name "$REPO")"; n="${#IDS[@]}"
    if tmux -L "$v" has-session -t view 2>/dev/null \
       && [[ $(tmux -L "$v" list-panes -t view:0 2>/dev/null | wc -l) == "$n" ]]; then
      exec tmux -L "$v" attach -t view
    fi
    tmux -L "$v" kill-server 2>/dev/null || true
    # Each pane attaches to one agent's own tmux server and re-attaches if that drops.
    pane() {  # <run dir>
      local r; r="$(run_name "$1")"
      printf 'while :; do env -u TMUX tmux -L %q attach -t %q 2>/dev/null || { echo "%s is not running; retrying..."; sleep 5; }; done' \
        "auto-$r" "$r" "$r"
    }
    cols="$(tput cols 2>/dev/null || echo 200)"
    # Build on a big virtual screen so every split fits; attaching resizes it to the real terminal.
    tmux -L "$v" new-session -d -s view -x 400 -y 120 "$(pane "$REPO")"
    tmux -L "$v" select-pane -t view:0.0 -T "${NAMES[0]}"
    for ((i = 1; i < n; i++)); do
      tmux -L "$v" split-window -t view:0 "$(pane "$(agent_dir "$REPO" "${IDS[i]}")")"
      tmux -L "$v" select-pane -T "${NAMES[i]}"
      tmux -L "$v" select-layout -t view:0 tiled >/dev/null
    done
    # Clickable controls: a top bar with "Show all agents" and "Close view", then one button per agent.
    base="#[bg=colour236 fg=colour250]"
    top="#[align=left]${base} $(basename "$REPO"): $n agents   #{?window_zoomed_flag,#[range=user|grid]#[bg=colour28 fg=colour231 bold]  ◀ Show all agents  #[norange]${base}   #{pane_title} — click inside it to type to it,Click an agent to enlarge it}#[align=right]#[range=user|close]#[bg=colour88 fg=colour231]  ✕ Close view  #[norange]${base}"
    btn_lines=(); cur=""; w=0
    for ((i = 0; i < n; i++)); do
      label=" ${NAMES[i]} "; len=$(( ${#label} + 1 ))
      if (( w > 0 && w + len > cols - 2 )); then btn_lines+=("$cur"); cur=""; w=0; fi
      cur+="#[range=user|p$i]#{?#{&&:#{window_zoomed_flag},#{==:#{pane_index},$i}},#[bg=colour28 fg=colour231 bold],#[bg=colour240 fg=colour231]}$label#[norange]${base} "
      w=$((w + len))
    done
    [[ -n $cur ]] && btn_lines+=("$cur")
    (( ${#btn_lines[@]} <= 4 )) || btn_lines=("${btn_lines[@]:0:4}")
    tmux -L "$v" set -g prefix C-a \; set -g mouse on \; set -g status "$(( 1 + ${#btn_lines[@]} ))" \
      \; set -g status-position top \; set -g status-style "bg=colour236 fg=colour250" \
      \; set -g pane-border-status top \; set -g pane-border-format ' #{pane_title} ' \
      \; set -g pane-active-border-style fg=green \; set -g allow-set-title off
    tmux -L "$v" set -g 'status-format[0]' "$top"
    for j in "${!btn_lines[@]}"; do tmux -L "$v" set -g "status-format[$((j + 1))]" "#[align=left]${base} ${btn_lines[j]}"; done
    # Click a tile in the grid: enlarge it. Click inside an enlarged agent: the click goes to the agent.
    tmux -L "$v" bind -n MouseDown1Pane if -F '#{window_zoomed_flag}' 'select-pane -t = ; send-keys -M' 'select-pane -t = ; resize-pane -Z'
    tmux -L "$v" bind -n MouseDown1Status run-shell "$(printf '%q' "$SELF") __viewclick $(printf '%q' "$v") '#{mouse_status_range}' '#{client_name}'"
    tmux -L "$v" select-pane -t view:0.0
    exec tmux -L "$v" attach -t view
    ;;
  __viewclick)  # a click on the view's status bar: <view server> <range> <client>
    v="$1"; r="${2:-}"; c="${3:-}"
    zoomed() { [[ $(tmux -L "$v" display -p -t view:0 '#{window_zoomed_flag}') == 1 ]]; }
    case "$r" in
      close) tmux -L "$v" detach-client ${c:+-t "$c"} ;;
      grid) zoomed && tmux -L "$v" resize-pane -Z -t view:0 ;;
      p[0-9]*)
        tmux -L "$v" select-pane -t "view:0.${r#p}"
        zoomed || tmux -L "$v" resize-pane -Z -t "view:0.${r#p}" ;;
    esac
    exit 0
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <repo> [agent]"
    load_team "$(repo_root "$1")"; who="${2:-tester}"
    for i in "${!IDS[@]}"; do
      if [[ $who == "${IDS[i]}" || $who == "${NAMES[i]}" ]]; then exec "$AUTO_OMP" attach "$(agent_dir "$REPO" "${IDS[i]}")"; fi
    done
    die "no agent '$who' in this team (agents: ${NAMES[*]})"
    ;;
  advisors)
    [[ $# -ge 1 ]] || die "usage: $0 advisors <repo>"
    repo="$(repo_root "$1")"; load_team "$repo"
    write_all_advisors "$repo"
    m="$(roster_advisor "$ROSTER" builder)"
    echo "Advisor configs written for ${#IDS[@]} agents (builder advisor model: ${m:-the omp 'advisor' role})."
    echo "Running agents pick them up when they restart ('$0 stop $repo' then '$0 resume $repo')."
    ;;
  budget)
    f="${XDG_CONFIG_HOME:-$HOME/.config}/auto-omp/budget"
    if [[ $# -ge 1 ]]; then
      [[ $1 =~ ^[1-9][0-9]*$ ]] || die "usage: $0 budget [N]"
      mkdir -p "$(dirname "$f")"; echo "$1" >"$f"; echo "agent budget set to $1 ($f)"
    else
      echo "agent budget: $AGENT_BUDGET$( [[ -n ${AUTO_AGENT_BUDGET:-} ]] && echo " (from AUTO_AGENT_BUDGET)" || { [[ -f $f ]] && echo " (from $f)" || echo " (default)"; })"
      echo "in use: $(live_runs | awk '{s+=$1} END {print s+0}')"
    fi
    ;;

  # ---- agent-facing commands ----
  todo)
    whoami_team
    backlog todo || { [[ $? == 2 ]] && echo "no docs/goals/cycle-*/BACKLOG.md on main: pick work as the project goal says"; }
    ;;
  claim)
    [[ $# -ge 1 ]] || die "usage: $0 claim <item>"
    valid_item "$1"; t="$(team_dir)"; mkdir -p "$t/claims"; whoami_team
    area="-"
    if [[ -n $(backlog_ref) ]]; then area="$(backlog check "$1")" || exit 1; fi
    if mkdir "$t/claims/$1" 2>/dev/null; then
      echo "$ME" >"$t/claims/$1/owner"; echo "${area:--}" >"$t/claims/$1/area"
      echo "[$(date -Is)] $ME claimed $1" >>"$t/log"
      echo "claimed $1"
      if [[ $ME != tester ]]; then
        cur="$(git symbolic-ref --short HEAD 2>/dev/null || echo detached)"
        [[ $cur == "team/$1" ]] || echo "Next: git switch -c team/$1 main   (you are on $cur; never reuse another item's branch)"
      fi
    else
      die "$1 is already claimed by $(cat "$t/claims/$1/owner" 2>/dev/null || echo someone); pick another item (T todo)"
    fi
    ;;
  release)
    [[ $# -ge 1 ]] || die "usage: $0 release <item>"
    valid_item "$1"; t="$(team_dir)"
    rm -rf "${t:?}/claims/$1"; echo "[$(date -Is)] $(me) released $1" >>"$t/log"; echo "released $1"
    ;;
  claims)
    t="$(team_dir)"; found=0
    for d in "$t"/claims/*/; do [[ -d $d ]] || continue; found=1; printf '%-12s %-16s %s\n' "$(basename "$d")" "$(cat "$d/owner")" "$(cat "$d/area" 2>/dev/null || true)"; done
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
    [[ $who != tester ]] || die "review is for the other agents; the integrator uses next"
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
2. $SELF heavy make test must be green. Check the change against $item's acceptance criterion in the
   backlog, and fix small problems with extra commits on review/$item.
3. Then: $SELF reviewed $item "<what you checked or fixed, what the integrator must still verify live>"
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
  tell)
    [[ $# -ge 2 ]] || die "usage: $0 tell <agent> \"<message>\""
    t="$(team_dir)"; whoami_team; to=""
    [[ $1 == tester || $1 == integrator ]] && to=tester
    for i in "${!IDS[@]}"; do if [[ $1 == "${IDS[i]}" || $1 == "${NAMES[i]}" ]]; then to="${IDS[i]}"; fi; done
    [[ -n $to ]] || die "no agent '$1' (agents: ${NAMES[*]:-tester})"
    locked sh -c 'printf "## from %s (%s)\n%s\n\n" "$1" "$(date -Is)" "$2" >>"$3"' _ "$ME" "$2" "$t/inbox-$to.md"
    echo "[$(date -Is)] $ME told $to" >>"$t/log"
    echo "sent to $1"
    ;;
  wait)
    t="$(team_dir)"; whoami_team
    limit="${AUTO_TEAM_WAIT:-300}"; end=$((SECONDS + limit))
    while :; do
      [[ -s $t/inbox-$ME.md ]] && { echo "you have messages: T inbox"; exit 0; }
      if [[ $MY_KIND == integrator ]]; then
        [[ -n $(find "$t/ready" -type f 2>/dev/null | head -1) ]] && { echo "items are waiting in the queue: T queue"; exit 0; }
      else
        (( $(reviewable) > 0 )) && { echo "an item is waiting for review: T review"; exit 0; }
      fi
      if [[ $MY_KIND == auditor && -f $t/audit-$ME.sha ]]; then
        (( $(git rev-list --count "$(cat "$t/audit-$ME.sha")..main" 2>/dev/null || echo 0) > 0 )) \
          && { echo "new commits on main: T audit"; exit 0; }
      fi
      if out="$(backlog todo --count 2>/dev/null)"; then
        [[ $out == "backlog finished"* ]] && { echo "the backlog is finished"; exit 0; }
        [[ $out =~ ^[0-9]+$ ]] && (( out > 0 )) && { echo "$out item(s) can be claimed: T todo"; exit 0; }
      fi
      (( SECONDS < end )) || { echo "nothing new after ${limit}s; run T wait again"; exit 0; }
      sleep 15
    done
    ;;
  heavy)
    [[ $# -ge 1 ]] || die "usage: $0 heavy <command...>"
    t="$(team_dir)"; mkdir -p "$t/slots"
    slots="${AUTO_TEAM_HEAVY_SLOTS:-$(( $(nproc) / 2 ))}"; (( slots >= 2 )) || slots=2
    for ((i = 0; i < slots; i++)); do
      exec {fd}>"$t/slots/$i"
      if flock -n "$fd"; then exec "$@"; fi  # the lock is held until the command exits
      exec {fd}>&-
    done
    echo "auto-team: all $slots heavy-command slots are busy; waiting for one" >&2
    exec {fd}>"$t/slots/$((RANDOM % slots))"
    flock "$fd"
    exec "$@"
    ;;
  audit)
    t="$(team_dir)"; f="$t/audit-$(me).sha"
    if [[ -f $f ]]; then range="$(cat "$f")..main"; else range="main~20..main"; echo "(first audit: the last 20 commits)"; fi
    out="$(git log --oneline "$range" 2>/dev/null | head -60)"
    if [[ -z $out ]]; then echo "nothing new on main since your last audit"; else echo "$out"; echo; git diff --stat "$range" 2>/dev/null | tail -1; fi
    ;;
  audited)
    t="$(team_dir)"; git rev-parse main >"$t/audit-$(me).sha"; echo "audited up to $(git rev-parse --short main)"
    ;;
  help|*)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$SELF"
    [[ $cmd == help ]] || exit 1
    ;;
esac
