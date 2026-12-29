#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7. One integrator works in the main checkout (owns the
# container stack, merges batches, runs every gate, pushes). Every other agent works in its own git
# worktree (<repo>-<name>) on team/<item> branches and runs only container-free checks.
# Each agent is an auto-omp.sh run with subagents disabled, so a team of N agents uses N slots of
# the agent budget (agent-budget.sh).
#
#   auto-team.sh start  <repo> <goal-text | @goal-file> [coders | @roster-file]   # default 3 coders
#                                               # on a running team: stops all of it and starts it again
#   auto-team.sh doctor <repo> [@roster-file] [--gate | --handoff]   # check the repo and this machine before a start
#   auto-team.sh architect <repo> <brief | @brief-file> [coders | @roster-file] [--hold]
#                                               # one agent prepares the repo, then the team starts
#   auto-team.sh architect <repo> --resume      # after the handoff gave up: check again, send it back once more
#   auto-team.sh list                           # every team on this machine: agents up, cycle, autopilot
#   auto-team.sh status <repo> [--json]         # agents, models, problems, claims, review queue
#   auto-team.sh view   <repo> [--grid [N]]     # overview: state, model, problems; opens agents and logs
#   auto-team.sh attach <repo> [agent]          # one agent (default: the integrator); detach: Ctrl-b d
#   auto-team.sh logs   <repo> <agent> [--follow]   # its runner log and what its session is doing
#   auto-team.sh cancel <repo> <agent>          # stop one agent; its claim and branch are kept
#   auto-team.sh retry  <repo> <agent>          # start a stopped, blocked or failed agent again
#   auto-team.sh add    <repo> "<area>, S|M|L, P0|P1|P2[ [stack]| [tester]]: <title> — <criterion>"...
#                                               # new backlog items (or @file, one per line); prints their ids
#   auto-team.sh wontfix <repo> <item> "<reason>"   # close an open item nobody holds without doing it
#   auto-team.sh land-commit <repo> <branch-or-commit> [--no-gate]   # the operator's own work, onto main (refused to agents)
#   auto-team.sh route  <repo> [<agent> <tier | provider/model | auto>]   # show or override the models
#   auto-team.sh report <repo> [hours]          # time per stage, calls, retries and tokens per model
#   auto-team.sh stop   <repo>                  # the agents and the autopilot; ends a start that is under way first
#   auto-team.sh resume <repo>
#   auto-team.sh budget [N]                     # show or set the total agent budget
#   auto-team.sh advisors <repo>                # rewrite every agent's advisor config from the roster
#   auto-team.sh rate   <repo> [seconds] [--watch]  # tokens/s across all agents (default: last 60 s)
#
# Roster file: one agent per line, "name | kind | lanes | role description". '#' starts a comment.
#   kind:  integrator (exactly one) | builder | reviewer (reviews first) | auditor (audits main)
#          | gatekeeper (lands reviewed fast-lane items on main; see "Fast lane" below)
#   lanes: comma-separated backlog areas in the order the agent takes them, or * for any. In a list,
#          * stands for every area not named in it. An agent can claim an item only while no earlier
#          lane has one it could claim; areas outside its lanes come last.
#   "@area-cap N" limits how many items of one area are built at once (default: no limit).
#   "@advisor <kind|*> <model>" pairs each agent of that kind with an omp advisor on <model> that
#   reviews its work every few turns and steers it ("off" disables advisors for that kind).
#   "@advisor-every N" sets how many turns apart those reviews are (default 3).
#   "@fast-gate <command>" is the fast lane's gate (default "make test").
#   "@gate-timeout N" ends a fast gate that runs longer than N minutes (default 0: no limit).
#   "@render <command>" is the project's page check. It runs at every landing (T land, T land-batch,
#   land-commit) after the fast gate, in the same checkout, with a CPU slot and "@gate-timeout"
#   minutes of its own, and with AUTO_TEAM_SHOTS naming a directory for its pictures (kept in
#   .git/auto-team/shots/ only for a finding). Exit 0: the landing goes on. Exit 1: it found
#   something and printed it, which counts as a failed gate. Any other status, or the time limit: it
#   could not run, so nothing that needs the check lands, no item is blamed, and status shows why
#   until a landing's check or 'doctor <repo> --gate' runs it again (or the line is taken out of the
#   roster). T land takes the items that need no check first for 10 minutes after each such run.
#   team-render.py is a checker for built static sites that can be the command.
#   "@render-paths <pathspec>..." runs it only for landings that change one of these paths.
#   "@protect <pathspec>..." names what only you change (approved pictures, deploy scripts): T submit
#   and T reviewed refuse a branch that adds, changes or removes a file there, T land leaves out an
#   item whose merge onto main does (PROTECTED) and T land-batch refuses such a batch, each naming
#   the files, and every agent's goal says so. land-commit is yours and lands them. The paths are
#   git's pathspecs from the top of the repository, with spaces between them: a directory, a file
#   or a pattern (docs/*.png). A space ends a path, so a name that has one is written as a pattern:
#   docs/my?dir/*
#   Several "@render-paths" lines, and several "@protect" lines, add up; of every other setting the
#   last line counts. A path git refuses stops every T submit, T reviewed and landing (@protect), or
#   has the page check run at every landing (@render-paths); status shows it until it is corrected.
#   "@model", "@route", "@fallback" and "@escalate-after" choose models per role or item: see team-route.py.
#   "@context-cap N" makes omp compact an agent's context above N tokens (default 150000; 0: omp's own).
#   "@fresh off" keeps one long session per agent instead of a fresh session per item.
#   "@remind general" (or "@remind <file>", from the top of the repo) ends every agent's goal with a short
#   card and repeats it every "@remind-every N" tool results (default 15) while the agent works; the
#   general card is about using omp's own tools. "@lookups strict" refuses cat, grep, find and the like
#   in bash in favour of omp's read, grep and glob. Both are off by default.
#   "@needs <program>..." names the programs the agents need on PATH (doctor checks them).
#   "@handoff-check <command>" is the project's own check of a repo prepared for a team: it must
#   exit 0 on main (doctor --handoff runs it). "@handoff-repairs N" is how many times the agent
#   that prepared the repo is sent back to fix what doctor --handoff fails (default 2).
#
# Doctor: prints one line per check, each starting with ok, warn or FAIL and saying how to fix what
# isn't ok; its exit status is 1 if any line is FAIL. It checks that the newest backlog on main has
# open items, that the roster's lanes and the backlog's areas match, that main can be pushed to
# origin (and, on GitHub through gh, that the token may push workflow files), that Docker answers
# when an open item is tagged [stack], and that every "@needs" program is installed. With "@render"
# it checks that the command's program is there (on the agents' PATH, or a file on main) and, if the
# command is team-render.py, that a browser starts; and with "@render-paths" and "@protect" that git
# takes each path (FAIL) and that it names a file on main (warn). --gate also runs the fast gate on
# main, in a temporary worktree, for at most "@gate-timeout" minutes (15 if the roster sets none), and
# then the "@render" command there, for as long again; its pictures are not kept. A page check that
# runs ends the problem line of one that could not. What concerns "@render" is always done as the
# agents would do it: with their PATH, and without the AUTO_TEAM_CHROME of your shell; what only your
# shell has is said in a warn line. Without a roster file doctor uses the recorded team's
# roster. start runs the same checks (without the gate and the page check) before anything else and
# refuses to start on a FAIL; AUTO_TEAM_PREFLIGHT=0 skips them.
# --handoff checks a repo that was prepared for a team to start on by itself. It is --gate, and:
# the main checkout must be on main with nothing uncommitted or untracked; the backlog must have a
# GOAL.md beside it and every open item in the planner's format; the gate runs with the PATH the
# agents get too, not yours; and the roster's "@handoff-check" command must pass on main with it, in
# the same worktree and time limit. A change to that command's own file since the repo
# was handed over for preparing is a FAIL too. All that the three print is kept in
# ~/.omp/auto-team/<name>/handoff-gate.log, handoff-render.log and handoff-check.log.
#
# Fast lane: items not tagged [stack] or [tester] need no live stack, so once reviewed they land on
# main straight away (T land: merge, fast gate, move main, mark DONE, push, accept), done by the
# gatekeeper if the roster has one, else by the integrator. Only [stack]/[tester] items wait for the
# integrator's slow live batches, which land with T land-batch. Nobody checks out main: the fast
# lane moves it.
#
# Steering: add, wontfix and land-commit change main for you while the team runs (or is stopped), the
# way a landing does: they wait for a landing in progress, commit without a checkout and push. add
# tells every agent still running, so waiting agents pick the new items up, and warns when the
# cycle is already ending. land-commit merges your branch or commit onto main in a temporary
# checkout and runs the fast gate, then the page check ("@render"), there first (--no-gate skips
# both); a conflict, a failing gate or check, or an interruption leaves main as it was. It goes round
# the team's review and @protect, so it is refused in an agent's session: agents land with T submit
# and T land-batch.
#
# Fresh sessions: submit, reviewed, reject, audited and land end the agent's omp session ~20 s later,
# and its runner starts a new one from the role goal, so every item starts with a small context.
# T claim prints the item and, if the repo has docs/goals/roles/<area>.md, the brief for its area.
# A plain number instead of a roster means: an integrator called "tester" plus that many builders.
#
# Autopilot (on unless AUTO_TEAM_AUTOPLAN=0): a pilot service watches the team. When the integrator
# has completed its goal and the other agents have too (or the board has stayed empty for 10
# minutes), it stops the team, has auto-plan.sh write and commit the next cycle's goal and backlog
# (docs/goals/cycle-N/), and restarts the team on it. AUTO_TEAM_MAX_CYCLES caps the cycles: after the
# last one the pilot says so once in its log and plans no more, and the agents stay up until you stop
# the team. The handover stops every agent of the team, also one that the roster no longer names. The old
# cycle's claims, queue and inboxes go into .git/auto-team/archive/<time>/, and the page check's
# pictures with them; only the three newest archives keep their pictures.
# A backlog the team's tools would misread (still, after the planner's one repair: a line they
# would not see, an id used twice, needs that cannot hold) does not start the team: 'status' shows
# the first problem, 'doctor <repo>' the lines to fix, and the team starts once the backlog on main
# passes. Lines that are only out of the planner's format do not hold the team back.
# While a start of the team is under way, and after one that ended before every agent was running
# (the pilot's or yours), the pilot plans and starts nothing: 'status' shows why and the 'start'
# command to run once that is fixed. 'resume' does not start such a team: it prints that command.
#
# Architect: for a repo with no backlog yet. 'architect' starts one agent in the main checkout on
# your brief, followed by what its work is checked for: the next free cycle's GOAL.md and BACKLOG.md
# on main, in the planner's format and the roster's lanes, with enough items to start on, the fast
# gate and the page check passing and a clean tree. No other agent runs meanwhile. It refuses while
# a team or a solo run is live on the repo, and when the roster's team would not fit the agent
# budget. When the architect's goal is complete the pilot (it runs for this with the autopilot off
# too) runs 'doctor <repo> --handoff', which for this also fails a newest backlog on main that is
# not the cycle the architect was told to write. If nothing fails it stops the architect and starts
# the team on the new cycle; with --hold it waits for your 'start'. On a FAIL it starts the architect
# again on the output, "@handoff-repairs" times at most. After that nothing starts, 'status' shows the
# check that failed, and 'architect <repo> --resume' has the checks run again and, if they still
# fail, the architect sent back once more. 'status' and the view show all of this as it happens,
# and the pilot's log (~/.omp/auto-team/<name>/pilot.log) keeps what the checks printed. The roster
# and the brief are copied when you run the command, and the file of "@handoff-check" is taken as it
# is on main then. The architect runs on the model of "@route architect", else of "@route planner"
# (with that tier's "@fallback"), else on omp's default. 'stop' and 'resume' stop and continue the
# architect's run and the pilot, 'attach <repo>' shows the architect at work, and 'start' ends the
# architect's part by hand.
#
# Commands the agents use (run inside the repo or a worktree):
#   todo                          list the items you can claim now, in the order of your lanes, urgent ones first
#   claim <item> | release <item> | claims | mine
#                                 (only the integrator claims [tester] items; while a builder or
#                                 reviewer is running, it claims only [tester] and [stack] ones)
#   submit <item> "<note>"        hand the current branch to the integrator
#   queue | next | accept <item> | reject <item> "<reason>"     integrator: review queue
#   review | reviewed <item> "<notes>"     pre-review a queued item on review/<item>
#   inbox | tell <agent> "<message>"       read your messages / message another agent
#   wait                          block until there is something to do (at most AUTO_TEAM_WAIT s)
#   heavy <command...>            run a heavy command (make test) in a shared CPU slot
#   audit | audited               auditors: commits on main since the last audit / mark them audited
#   land [--only] [<item>...]     gatekeeper/integrator: land reviewed fast-lane items on main
#   land-batch [<item>...]        integrator: move main to the gated team/batch, mark the items DONE
#   fresh                         end this session; the runner starts a fresh one from the role goal
set -euo pipefail

SELF="$(realpath "$0")"
HERE="$(dirname "$SELF")"
# The commands that have moved to Python (autoteam/). The program takes this shell's place, so that the
# caller's processes look the same as before: session_pid walks up from here. File names are UTF-8 to it
# in every locale (-X utf8), as they are to git.
case "${1:-}" in
  todo|claim|release|claims|mine|next|queue|inbox|tell|audit|audited|submit|accept|reject|review|reviewed|wait|route|__route|advisors|budget|fresh|__batch-guard) exec python3 -X utf8 "$HERE/autoteam" "$@" ;;
  # These run the user's own commands or git hooks, or auto-omp.sh (start, architect, stop, resume, cancel, retry, __pilot), which finds omp on
  # the caller's PATH: they get this shell's environment and not what starting python3 makes of it (autoteam/cli.py).
  heavy|land|land-batch|land-commit|add|wontfix|start|architect|stop|resume|cancel|retry|doctor|__pilot) exec {env}< <(env -0); AUTO_TEAM_ENV=$env exec python3 -X utf8 "$HERE/autoteam" "$@" ;;
esac
AUTO_OMP="$HERE/auto-omp.sh"
RATE_PY="$HERE/team-rate.py"
STATE_PY="$HERE/team-state.py"
UI_PY="$HERE/team-ui.py"
GRID_PY="$HERE/team-grid.py"
GRID_MAX=32  # tiles on one page of the view's grid
RUNS_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
# shellcheck source=agent-budget.sh
source "$HERE/agent-budget.sh"
TEAM_HOME="${AUTO_TEAM_HOME:-$HOME/.omp/auto-team}"

die() { echo "auto-team: $*" >&2; exit 1; }

pilot_unit() { echo "auto-team-pilot@$1.service"; }

# Byte for byte what auto-omp.sh's session_name does with tr and sed, without starting them: the
# view asks for a name per tile. The C locale makes a pattern match bytes, as tr does.
safe() {
  local LC_ALL=C
  local s="${1//[^A-Za-z0-9_-]/_}"
  printf '%s' "${s%"${s##*[!_]}"}"
}
repo_root() { git -C "$1" rev-parse --show-toplevel 2>/dev/null || die "not a git repository: $1"; }
run_name() { echo "omp-$(safe "${1##*/}")"; }
team_file() { echo "$TEAM_HOME/$(basename "$1").team"; }
agent_dir() { if [[ $2 == tester ]]; then echo "$1"; else echo "$1-$2"; fi; }  # <repo> <agent id>
# Sets TRIM to $1 without the white space around it. No subshell: every command reads the whole roster first.
trim() { TRIM="${1#"${1%%[![:space:]]*}"}"; TRIM="${TRIM%"${TRIM##*[![:space:]]}"}"; }

# ---- roster ----
# Prints "id|kind|lanes|name|role" per agent, the integrator first. The integrator's id is always
# "tester" (its worktree is the main checkout); its roster name is only a label.
roster_agents() {
  local line name kind lanes role first="" rest=""
  while IFS= read -r line || [[ -n $line ]]; do
    line="${line%%#*}"
    [[ $line =~ ^[[:space:]]*$ || $line =~ ^[[:space:]]*@ ]] && continue
    IFS='|' read -r name kind lanes role <<<"$line"
    trim "$name"; name="$TRIM"; trim "$kind"; kind="$TRIM"; trim "${lanes:-*}"; lanes="$TRIM"; trim "${role:-}"; role="$TRIM"
    [[ -n $lanes ]] || lanes='*'
    if [[ $kind == integrator ]]; then first="tester|$kind|*|$name|$role"
    else rest+="$name|$kind|$lanes|$name|$role"$'\n'; fi
  done <"$1"
  [[ -n $first ]] && printf '%s\n' "$first"
  printf '%s' "$rest"
}
# A roster's settings, read in one pass with no other process: RVAL[key] is the text of the last line for that key.
declare -A RVAL=()
roster_settings() {  # <file>
  local line
  RVAL=()
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^[[:space:]]*@([^[:space:]]+)[[:space:]]+(.*[^[:space:]])[[:space:]]*$ ]] || continue
    RVAL[${BASH_REMATCH[1]}]="${BASH_REMATCH[2]}"
  done <"$1"
}
gen_roster() {  # <coders> <out>
  { echo "# generated: an integrator plus $1 coders"
    echo "tester | integrator | * | Tester and integrator"
    local i; for ((i = 1; i <= $1; i++)); do echo "coder$i | builder | * | Coder"; done; } >"$2"
}
load_roster() {
  IDS=(); NAMES=()
  local id name
  while IFS='|' read -r id _ _ name _; do
    [[ -n $id ]] || continue
    IDS+=("$id"); NAMES+=("$name")
  done < <(roster_agents "$1")
}
# Source a team's settings and roster. Teams recorded before rosters existed (CODERS=N) get one.
load_team() {
  local tf; tf="$(team_file "$1")"
  [[ -f $tf ]] || die "no team recorded for $1"
  ROSTER=""; CODERS=""; AUTOPLAN=""; MAX_CYCLES=""; CYCLE=""; PHASE=""
  # shellcheck disable=SC1090
  source "$tf"
  if [[ -z $ROSTER || ! -f $ROSTER ]]; then
    ROSTER="$TEAM_HOME/$(basename "$REPO")/roster"
    [[ -f $ROSTER ]] || { mkdir -p "$(dirname "$ROSTER")"; gen_roster "${CODERS:-3}" "$ROSTER"; }
  fi
  load_roster "$ROSTER"; roster_settings "$ROSTER"
  BATCH_CAP="${RVAL[batch-cap]:-}"; [[ $BATCH_CAP =~ ^[0-9]+$ ]] || BATCH_CAP=60
}

human_min() { (( $1 >= 60 )) && echo "$(( $1 / 60 ))h$(( $1 % 60 ))m" || echo "$1m"; }

# Shared coordination state lives in the repo's common git dir, visible from every worktree.
team_dir() {
  local d; d="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || die "run this inside the repo or one of its worktrees"
  echo "$d/auto-team"
}

# omp keeps each project's sessions in ~/.omp/agent/sessions/-<path under $HOME with / as ->.
session_dir() { local p="${1#"$HOME"/}"; echo "${PI_CODING_AGENT_DIR:-$HOME/.omp/agent}/sessions/-${p//\//-}"; }
rate_args() {  # <repo>: needs load_team
  local i; printf '%s\n' "${NAMES[0]}=$(session_dir "$1")"
  for ((i = 1; i < ${#IDS[@]}; i++)); do printf '%s\n' "${NAMES[i]}=$(session_dir "$(agent_dir "$1" "${IDS[i]}")")"; done
}

# Run team-state.py on the team (needs load_team).
state_py() {  # <command> [args...]
  python3 -B "$STATE_PY" "$1" --repo "$REPO" --roster "$ROSTER" --runs "$RUNS_DIR" --home "$TEAM_HOME" \
    --batch-cap "$BATCH_CAP" --autopilot "${AUTOPLAN:-1}" "${@:2}"
}
# The cycle the team is working on: the newest docs/goals/cycle-N on main, the N in its item ids.
# CYCLE is something else: how many cycles the autopilot has planned, which is what MAX_CYCLES caps.
cycle_no() { git -C "$REPO" ls-tree -d --name-only main docs/goals/ 2>/dev/null | sed -n 's|.*/cycle-\([0-9]\{1,\}\)$|\1|p' | sort -n | tail -1 || true; }
find_agent() {  # <agent>: sets WHO (roster index), or dies
  local i
  for i in "${!IDS[@]}"; do
    [[ $1 == "${IDS[i]}" || $1 == "${NAMES[i]}" ]] || continue
    WHO="$i"; return 0
  done
  die "no agent '$1' in this team (agents: ${NAMES[*]})"
}

view_name() { echo "auto-team-view-$(safe "$(basename "$1")")"; }

cmd="${1:-}"; shift || true
case "$cmd" in
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <repo> [--json]"
    load_team "$(repo_root "$1")"
    if [[ ${2:-} == --json ]]; then state_py show; exit; fi
    echo "agents in use: $(live_runs | awk '{s+=$1} END {print s+0}') of $AGENT_BUDGET   team size: ${#IDS[@]}"
    n="$(cycle_no)"
    echo "autopilot: $( if [[ ${AUTOPLAN:-1} == 1 ]]; then systemctl --user is-active "$(pilot_unit "$(basename "$REPO")")" || true; else echo off; fi)   cycle: ${n:-none}$( (( ${MAX_CYCLES:-0} > 0 )) && echo "   (the autopilot has planned ${CYCLE:-0} of at most $MAX_CYCLES)")"
    if [[ ${PHASE:-team} == architect ]]; then
      # One agent is preparing the repo (it shows below as the integrator, whose checkout it works in);
      # the others start with the team. The state is the pilot's: working, checking, repair N of M, held, failed.
      was="$(cat "$TEAM_HOME/$(basename "$REPO")/architect" 2>/dev/null || echo "not started")"
      since="$(cat "$TEAM_HOME/$(basename "$REPO")/started" 2>/dev/null || date +%s)"
      echo "phase: architect (${was%%:*}, $(human_min $(( ($(date +%s) - since) / 60 ))))"
    fi
    while IFS=$'\x1f' read -r i name kind st model label; do
      # The team's problem line (the one the view shows) comes first, as agent "!".
      if [[ $i == '!' ]]; then echo "  problem: $name"; continue; fi
      case "$st" in off) up=stopped ;; done) up=finished ;; blocked|failed) up="${st^^}" ;; *) up=running ;; esac
      printf '  %-12s %-10s %-8s %-7s %-28s %s\n' "$name" "$kind" "$up" \
        "$("$AUTO_OMP" goal-state "$(agent_dir "$REPO" "${IDS[i]}")")" "$model" "$label"
    done < <(state_py lines)
    echo "  (details: $0 logs $REPO <agent>; runner logs: $RUNS_DIR/)"
    tail -n 3 "$TEAM_HOME/$(basename "$REPO")/pilot.log" 2>/dev/null | sed 's/^/  pilot: /' || true
    cd "$REPO"
    echo "--- claims ---"; "$SELF" claims
    echo "--- waiting for the integrator ---"; "$SELF" queue
    for f in "$(team_dir)"/inbox-*.md; do [[ -e $f ]] && echo "--- unread: $(basename "$f" .md) ---" && head -c 2000 "$f"; done
    echo "--- recent ---"; tail -n 8 "$(team_dir)/log" 2>/dev/null || true
    ;;
  list)  # every team recorded on this host, one per line
    found=0
    for f in "$TEAM_HOME"/*.team; do
      [[ -e $f ]] || continue
      found=1; name="$(basename "$f" .team)"
      (
        load_team "$name"; up=0
        for id in "${IDS[@]}"; do
          r="$(run_name "$(agent_dir "$REPO" "$id")")"
          if tmux -L "auto-$r" has-session -t "$r" 2>/dev/null; then up=$((up + 1)); fi
        done
        if [[ ${AUTOPLAN:-1} == 1 ]]; then pilot="$(systemctl --user is-active "$(pilot_unit "$name")" 2>/dev/null || true)"; else pilot=off; fi
        n="$(cycle_no)"
        if [[ ${PHASE:-team} == architect ]]; then state=architect; elif (( up )); then state=running; else state=stopped; fi
        printf '%-20s %-6s %-8s cycle:%-5s autopilot:%-9s %s\n' "$name" "$up/${#IDS[@]}" "$state" "${n:--}" "${pilot:-unknown}" "$REPO"
      ) || echo "$name: can't be read ($f)"
    done
    [[ $found == 1 ]] || echo "no teams recorded"
    ;;
  view)
    [[ $# -ge 1 ]] || die "usage: $0 view <repo> [--grid [tiles per page, 1-$GRID_MAX]]"
    if [[ ${2:-} == --grid && -n ${3:-} ]]; then
      [[ $3 =~ ^[0-9]{1,2}$ ]] && (( 10#$3 >= 1 && 10#$3 <= GRID_MAX )) || die "--grid takes 1 to $GRID_MAX tiles per page"
    fi
    load_team "$(repo_root "$1")"; v="$(view_name "$REPO")"; me="$(printf '%q' "$SELF")"
    # tmux expands # in the commands it runs, so a # in a path has to be doubled.
    esc() { printf '%s' "${1//#/##}"; }
    updater="__names $(sed 's/[][\.*^$+?(){}|]/\\&/g' <<<"$REPO") $v\$"  # its command line, for pkill and pgrep
    start_updater() { tmux -L "$v" run-shell -b "$(esc "$(printf '%q ' "$SELF" __names "$REPO" "$v")") >/dev/null 2>&1"; }
    if [[ $(tmux -L "$v" show -gqv @agents 2>/dev/null) != "${IDS[*]}" ]]; then
      tmux -L "$v" kill-server 2>/dev/null || true
      # An updater from before (it may be an older version) would take the new view for its own.
      pkill -f "$updater" 2>/dev/null || true
      state="$TEAM_HOME/$(basename "$REPO")/state.json"
      rm -f "$state"  # the long-lived updater writes the first snapshot; don't show an old one or take two
      # Its own server without the user's tmux.conf: the settings below can't touch other sessions,
      # and theirs (base-index, key bindings) can't break the view.
      ui="$(printf '%q ' python3 -B "$UI_PY" "$state" "$SELF" "$REPO" "$v")"
      tmux -L "$v" -f /dev/null new-session -d -s view -n overview -x "$(tput cols 2>/dev/null || echo 120)" -y "$(tput lines 2>/dev/null || echo 40)" \
        "$ui"
      # The overview is the way back from every other window, so it must outlive its program. The
      # window stays when the program ends, and the updater starts the program again, or builds the
      # window again from @overview if it was closed. (Not tmux's pane-died hook: tmux 3.4 can miss
      # that its child has ended until another one does.)
      tmux -L "$v" set -g @overview "$ui" \; set -w -t view:=overview remain-on-exit on
      ui_cmd() { esc "$me __ui $(printf '%q' "$REPO") $v $1"; }
      base="#[bg=colour236 fg=colour250]"
      button() { printf '#[range=user|%s]#[bg=%s fg=colour231] %s #[norange]%s ' "$1" "$2" "$3" "$base"; }
      top="#[align=left]${base} $(esc "$(basename "$REPO")")  #{?#{==:#{window_name},overview},,$(button overview colour28 '◀ Overview')}"
      top+="#{?#{==:#{window_name},grid},#{?window_zoomed_flag,$(button grid colour28 '◀ All agents'),},$(button grid colour25 '▦ Grid')}"
      tiles="$(button less colour25 '−')#{@grid_per} per page $(button more colour25 '+')#{?#{==:#{@grid_pages},1},$(button prev colour25 '◀')#{@grid_at} $(button next colour25 '▶'),}"
      top+="#{?#{&&:#{==:#{window_name},grid},#{!=:#{window_zoomed_flag},1}},${tiles},}$(button help colour240 '? Help')"
      top+="#{?#{e|>=:#{client_width},#{?#{==:#{window_name},grid},220,170}},#[fg=colour220]#{@rate}${base}  #[fg=colour213]#{@adv}${base},}"
      top+="#[align=right]$(button close colour88 '✕ Close view')"
      # assume-paste-time 0: tmux takes keys that arrive within a millisecond of each other for a paste
      # and skips their bindings, and a slow connection delivers typed keys in such bursts. Ctrl-a then
      # did nothing but leave the next key to be read as a command.
      tmux -L "$v" set -g prefix C-a \; unbind C-b \; bind C-a send-prefix \; set -g mouse on \; set -s escape-time 10 \; set -g assume-paste-time 0 \
        \; set -g status on \; set -g status-position top \; set -g status-style "bg=colour236 fg=colour250" \
        \; set -g pane-border-format ' #[bold]#{pane_title}#[nobold] #[fg=#{?#{@col},#{@col},colour250}]#{@doing}#[default] ' \
        \; set -g pane-active-border-style fg=green \; set -g allow-rename off \
        \; set -g automatic-rename off \; set -g status-interval 15 \; set -g 'status-format[0]' "$top" \; set -g @agents "${IDS[*]}" \
        \; set -g @rate '' \; set -g @adv '' \
        \; set -g @layout "$me __ui $(printf '%q' "$REPO") $v layout"
      # Older tmux has no allow-set-title; a failed option would abort the chain above, so set it apart
      # at whichever scope (session, window or pane) this tmux knows the option at.
      for scope in -g -gw -gp; do
        if tmux -L "$v" show-options "$scope" allow-set-title >/dev/null 2>&1; then
          tmux -L "$v" set "$scope" allow-set-title off
          break
        fi
      done
      # Ctrl-a then: o overview, g grid, ? help, + - t tiles per page, n p pages. d detaches (tmux's own).
      # Going to a window that is open is tmux's own work: starting us for it would hold the key up
      # while we read the roster. Only a grid that isn't built yet needs us.
      has() { printf '#{W:#{?#{==:#{window_name},%s},1,}}' "$1"; }  # a format that is true if the view has that window
      tmux -L "$v" bind o if -F "$(has overview)" 'select-window -t view:=overview' "run-shell \"$(ui_cmd overview)\""
      tmux -L "$v" bind '?' if -F "$(has overview)" 'select-window -t view:=overview ; send-keys -t view:=overview ?' "run-shell \"$(ui_cmd help)\""
      tmux -L "$v" bind g if -F "$(has grid)" 'select-window -t view:=grid' "run-shell \"$(ui_cmd grid)\""
      for k in "+ size more" "= size more" "- size less"; do tmux -L "$v" bind "${k%% *}" run-shell "$(ui_cmd "${k#* }")"; done
      tmux -L "$v" bind t command-prompt -N -p "Tiles per page (1-$GRID_MAX):" "run-shell \"$(ui_cmd "size '%%'")\""
      for k in "n next" "p prev"; do
        tmux -L "$v" bind "${k% *}" if -F '#{==:#{window_name},grid}' "run-shell \"$(ui_cmd "page ${k#* }")\"" "$([[ $k == n* ]] && echo next-window || echo previous-window)"
      done
      # Click a tile in the grid: enlarge it. Anywhere else the click goes to the program in the pane.
      tmux -L "$v" bind -n MouseDown1Pane if -F '#{||:#{==:#{window_panes},1},#{||:#{window_zoomed_flag},#{!=:#{window_name},grid}}}' 'select-pane -t = ; send-keys -M' 'select-pane -t = ; resize-pane -Z'
      # A click on a button. As with the keys, what needs nothing built is tmux's own work: the
      # overview, the help, closing, the grid when it is open, and an agent on the grid's page (its
      # tile is pane <agent> - @first). Starting us for those held every click up while we read the
      # roster. tmux reads the binding from a file, because only there can its commands nest, and
      # they must: the button under the pointer is looked up when a command runs, and by then an
      # earlier one may have redrawn the bar. So one button is settled on before anything is done.
      # A press within 0.3 s of the last one is not a MouseDown to tmux but a SecondClick, and the
      # one after that a TripleClick, wherever they land: unbound, every other quick click was lost.
      tq() { printf "'%s'" "${1//\'/\'\"\'\"\'}"; }  # one word for tmux, whatever is in it
      r='#{mouse_status_range}'; i='#{s/^p//:mouse_status_range}'; k="#{e|-:$i,#{@first}}"
      script="run-shell $(tq "$(ui_cmd click) \"$r\" \"#{client_name}\"")"
      conf="$(mktemp)"
      for press in MouseDown1Status SecondClick1Status TripleClick1Status; do
        cat >"$conf" <<EOF
bind -n $press {
  if -F '#{==:$r,overview}' { if -F '$(has overview)' { select-window -t view:=overview } { $script } } {
  if -F '#{==:$r,help}' { if -F '$(has overview)' { select-window -t view:=overview ; send-keys -t view:=overview ? } { $script } } {
  if -F '#{==:$r,close}' { detach-client } {
  if -F '#{==:$r,grid}' {
    if -F '#{==:#{window_name}#{window_zoomed_flag},grid1}' { resize-pane -Z -t view:=grid ; run-shell "#{@layout}" } {
      if -F '$(has grid)' { select-window -t view:=grid } { $script }
    }
  } {
  if -F '#{m/r:^p[0-9]+\$,$r}' {
    if -F '#{&&:#{==:#{window_name},grid},#{&&:#{e|>=:$k,0},#{e|<:$k,#{window_panes}}}}' {
      set -gF @grid_anchor '$i' ; run-shell -C 'select-pane -t view:=grid.$k' ; if -F '#{!=:#{window_zoomed_flag},1}' { resize-pane -Z }
    } { $script }
  } {
  if -F '#{m/r:^(more|less|prev|next)\$,$r}' { $script }
  } } } } }
}
EOF
        # A tmux that doesn't know the later presses by these names still gets the first.
        tmux -L "$v" source-file "$conf" 2>/dev/null || [[ $press != MouseDown1Status ]] || die "tmux did not take the view's buttons: $(tmux -L "$v" source-file "$conf" 2>&1 | head -1)"
      done
      rm -f "$conf"
      # The grid's agent buttons need more status rows. A window change sets the rows at once, as fit
      # last laid them out (@grid_rows), so nothing moves afterwards and no other window starts us. The
      # grid then has its tiles evened for the terminal as it is now, as a resize or an attach does.
      tmux -L "$v" set-hook -g session-window-changed \
        "if -F '#{==:#{window_name},grid}' 'set -gF status \"#{?@grid_rows,#{@grid_rows},on}\" ; run-shell \"#{@layout}\"' 'set -g status on'"
      for h in client-resized client-attached; do tmux -L "$v" set-hook -g "$h" 'run-shell "#{@layout}"'; done
      start_updater
    elif ! pgrep -f "$updater" >/dev/null; then
      start_updater  # it keeps the overview alive as well as current, so a view without one is half a view
    fi
    if [[ ${2:-} == --grid ]]; then "$SELF" __ui "$REPO" "$v" ${3:+size} "${3:-grid}"; fi
    exec env -u TMUX tmux -L "$v" attach -t view
    ;;
  __names)  # <repo> <view server>: keep the snapshot, tile titles and window names current
    load_team "$1"
    state_py watch --view "$2" --out "$TEAM_HOME/$(basename "$REPO")/state.json"
    ;;
  __ui)  # <repo> <view server> <action> [agent | click range] [client]: what the view's keys and buttons do
    load_team "$1"; v="$2"; act="${3:-}"; arg="${4:-}"; client="${5:-}"
    vt() { tmux -L "$v" "$@"; }
    # Each mirror attaches to one agent's own tmux server and re-attaches if that drops. An agent's
    # screen has one size, and its grid tile decides it. The mirror in the agent's own window ("own")
    # attaches without a say in it; the updater gives it the say while that window is the one in front.
    mirror() {  # <roster index> [own]
      local r; r="$(run_name "$(agent_dir "$REPO" "${IDS[$1]}")")"
      printf 'while :; do env -u TMUX tmux -L %q attach%s -t %q 2>/dev/null || { clear; echo "%s is not running. Ctrl-a o: overview"; sleep 5; }; done' \
        "auto-$r" "${2:+ -f ignore-size}" "$r" "${NAMES[$1]}"
    }
    overview() {  # go to the overview; if its window was closed, the updater is building it again
      local i
      for i in {1..25}; do
        if vt select-window -t view:=overview 2>/dev/null; then return 0; fi
        sleep 0.2
      done
      die "the overview is gone and nothing has built it again: close this view (✕) and run '$0 view $REPO'"
    }
    # The grid shows `per` tiles on each of `pages` pages; tile t of page p is agent p * per + t.
    n="${#IDS[@]}"; most=$(( n < GRID_MAX ? n : GRID_MAX ))
    read -r per page < <(vt display -p '#{?@grid_size,#{@grid_size},0} #{?@grid_page,#{@grid_page},0}' 2>/dev/null) || true
    per="${per:-0}"; (( per >= 1 && per <= most )) || per="$most"
    pages=$(( (n + per - 1) / per )); page="${page:-0}"; (( page < pages )) || page=$((pages - 1))
    show_page() {  # <page>: go to that page, building its tiles if they aren't the ones on screen
      vt set -g @grid_page "$1"
      local lock i first last new
      exec {lock}>"$TEAM_HOME/$(basename "$REPO")/grid.lock"; flock "$lock"
      # Keys pressed meanwhile have moved on: build only what is wanted now.
      read -r per page < <(vt display -p "#{?@grid_size,#{@grid_size},$per} #{@grid_page}")
      pages=$(( (n + per - 1) / per )); (( page < pages )) || page=$((pages - 1))
      if [[ $(vt show -wqv -t view:=grid @tiles 2>/dev/null) != "$per:$page" ]]; then
        first=$((page * per)); last=$(( first + per < n ? first + per : n ))
        # Build on a big virtual screen so every split fits, then give it back to the client's size.
        # Every tile in one call to tmux: one call each cost a page of 20 about 0.4 s.
        new="$(vt new-window -dP -F '#{window_id}' -t view: -n grid-next "$(mirror "$first")")"
        build=(set -w -t "$new" pane-border-status top \; set -w -t "$new" @tiles "$per:$page" \; set -w -t "$new" @first "$first"
          \; resize-window -t "$new" -x 400 -y 120 \; select-pane -t "$new.0" -T "${NAMES[first]}")
        for ((i = first + 1; i < last; i++)); do
          build+=(\; split-window -t "$new" "$(mirror "$i")" \; select-pane -T "${NAMES[i]}" \; select-layout -t "$new" tiled)
        done
        vt "${build[@]}" \; select-pane -t "$new.0" \; set -wu -t "$new" window-size \; select-window -t "$new"
        vt kill-window -t view:=grid \; rename-window -t "$new" grid 2>/dev/null || vt rename-window -t "$new" grid
      else vt select-window -t view:=grid; fi
      fit
      exec {lock}>&-
    }
    # Lay the grid out for the terminal as it is now: the rows of agent buttons, then even tiles.
    fit() {
      local cols rows cur w i j label len base first got shape name bar
      read -r name first cols < <(vt display -p -t view: '#{window_name} #{?@first,#{@first},0} #{window_width}')
      if [[ $name != grid ]]; then
        [[ $(vt show -gv status) == on ]] || vt set -g status on
        return 0
      fi
      base="#[bg=colour236 fg=colour250]"; rows=(); cur=""; w=0; bar=()
      for i in "${!IDS[@]}"; do
        label=" ${NAMES[i]} "; len=$(( ${#label} + 1 ))
        if (( w > 0 && w + len > cols - 2 )); then rows+=("$cur"); cur=""; w=0; fi
        cur+="#[range=user|p$i]#{?#{&&:#{window_zoomed_flag},#{==:#{pane_index},$((i - first))}},#[bg=colour28 fg=colour231 bold],#[bg=#{?#{@st$i},#{@st$i},colour240} fg=colour231]}$label#[norange]${base} "
        w=$((w + len))
      done
      rows+=("$cur")
      (( ${#rows[@]} <= 4 )) || { rows=("${rows[@]:0:4}"); rows[3]="more agents than fit here: $(printf '#[range=user|overview]#[bg=colour28 fg=colour231] open the overview #[norange]')"; }
      for j in "${!rows[@]}"; do bar+=(set -g "status-format[$((j + 1))]" "#[align=left]${base} ${rows[j]}" \;); done
      vt "${bar[@]}" set -g status "$(( 1 + ${#rows[@]} ))" \; set -g @grid_rows "$(( 1 + ${#rows[@]} ))" \
        \; set -g @grid_per "$per" \; set -g @grid_pages "$(( pages > 1 ))" \; set -g @grid_at "$((page + 1))/$pages"
      read -r cols w j got < <(vt display -p -t view:=grid '#{window_width} #{window_height} #{window_panes} #{window_zoomed_flag}')
      # A new layout would shrink an enlarged tile again; the button that does that calls us after.
      # tmux looks once more as it lays the tiles out: one may have been enlarged since we looked.
      if [[ $got == 0 ]] && shape="$(python3 -B "$GRID_PY" "$cols" "$w" "$j")"; then
        vt if -F -t view:=grid '#{!=:#{window_zoomed_flag},1}' "select-layout -t view:=grid '$shape'" || true
      fi
    }
    window() {  # <name> <command>: go to that window, opening it if it isn't there
      vt select-window -t "view:=$1" 2>/dev/null || vt new-window -t view: -n "$1" "$2"
    }
    if [[ $act == click ]]; then
      case "$arg" in
        p[0-9]*)
          i="${arg#p}"; [[ $i =~ ^[0-9]{1,3}$ ]] && (( i < n )) || exit 0
          vt set -g @grid_anchor "$i"
          (( i / per == page )) || show_page $((i / per))
          zoomed() { [[ $(vt display -p -t view:=grid '#{window_zoomed_flag}') == 1 ]]; }
          vt select-pane -t "view:=grid.$((i % per))"; zoomed || vt resize-pane -Z -t "view:=grid.$((i % per))"; exit 0 ;;
        grid)
          if [[ $(vt display -p -t view: '#{window_name}#{window_zoomed_flag}') == grid1 ]]; then vt resize-pane -Z -t view:=grid; fit; exit 0; fi ;;
        more|less) act=size ;;
        prev|next) act=page ;;
        close) arg=detach ;;
        overview|help) ;;
        *) exit 0 ;;
      esac
      [[ $act != click ]] || act="$arg"
    fi
    case "$act" in
      overview) overview ;;
      help) overview; vt send-keys -t view:=overview '?' ;;
      open) find_agent "$arg"; window "${NAMES[WHO]}" "$(mirror "$WHO" own)" ;;
      logs) find_agent "$arg"; window "logs-${NAMES[WHO]}" "$(printf '%q ' "$SELF" logs "$REPO" "${IDS[WHO]}" --follow)" ;;
      detach)
        [[ -n $client ]] || client="$(vt list-clients -F '#{client_activity} #{client_tty} #{client_name}' | awk '$2 != "" {print $1, $3}' | sort -n | tail -1 | cut -d' ' -f2-)"
        [[ -z $client ]] || vt detach-client -t "$client" ;;
      grid) vt select-window -t view:=grid 2>/dev/null || show_page 0 ;;
      size)  # + | - | a number: tiles per page
        case "$arg" in
          more) want=$((per + 1)) ;; less) want=$((per - 1)) ;;
          *) [[ $arg =~ ^[0-9]{1,4}$ ]] || exit 0; want=$((10#$arg)) ;;
        esac
        (( want >= 1 )) || want=1; (( want <= most )) || want="$most"
        # Stay on the page of the agent last paged or clicked to, however often the size changes.
        first="$(vt show -gqv @grid_anchor)"; per="$want"; vt set -g @grid_size "$per"
        show_page $((${first:-0} / per)) ;;
      page)
        if [[ $arg == prev ]]; then want=$(( (page + pages - 1) % pages )); else want=$(( (page + 1) % pages )); fi
        vt set -g @grid_anchor "$((want * per))"; show_page "$want" ;;
      layout) fit ;;
      *) die "unknown view action '$act'" ;;
    esac
    ;;
  logs)
    [[ $# -ge 2 ]] || die "usage: $0 logs <repo> <agent> [--follow]"
    load_team "$(repo_root "$1")"
    state_py logs --agent "$2" ${3:+--follow}
    ;;
  report)
    [[ $# -ge 1 ]] || die "usage: $0 report <repo> [hours]"
    load_team "$(repo_root "$1")"
    [[ ${2:-24} =~ ^[0-9]+$ ]] || die "hours must be a number"
    state_py report --hours "${2:-24}"
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <repo> [agent]"
    load_team "$(repo_root "$1")"; who="${2:-tester}"
    for i in "${!IDS[@]}"; do
      if [[ $who == "${IDS[i]}" || $who == "${NAMES[i]}" ]]; then exec "$AUTO_OMP" attach "$(agent_dir "$REPO" "${IDS[i]}")"; fi
    done
    die "no agent '$who' in this team (agents: ${NAMES[*]})"
    ;;
  rate)
    [[ $# -ge 1 ]] || die "usage: $0 rate <repo> [seconds] [--watch | --short | --short-advisors]"
    repo="$(repo_root "$1")"; shift; load_team "$repo"
    win=""; mode=""
    for a in "$@"; do
      case "$a" in
        --watch|--short|--short-advisors) mode="$a" ;;
        *) [[ $a =~ ^[0-9]+$ ]] || die "seconds must be a number"; win="$a" ;;
      esac
    done
    # The one-line monitors average over 5 minutes: over 1 a few big uncached calls swing them wildly.
    [[ -n $win ]] || { [[ $mode == --short* ]] && win=300 || win=60; }
    mapfile -t ra < <(rate_args "$repo")
    if [[ $mode == --short ]]; then exec python3 "$RATE_PY" --short --window "$win" "${ra[@]}"; fi
    if [[ $mode == --short-advisors ]]; then exec python3 "$RATE_PY" --short --part advisors --window "$win" "${ra[@]}"; fi
    if [[ $mode == --watch ]]; then exec python3 "$RATE_PY" --watch --window "$win" "${ra[@]}"; fi
    exec python3 "$RATE_PY" --window "$win" "${ra[@]}"
    ;;
  help|*)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$SELF"
    [[ $cmd == help ]] || exit 1
    ;;
esac
