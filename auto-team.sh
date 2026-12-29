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
#   auto-team.sh stop   <repo>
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
# (docs/goals/cycle-N/), and restarts the team on it. AUTO_TEAM_MAX_CYCLES caps the cycles. The old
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
  todo|claim|release|claims|mine|next|queue|inbox|tell|audit|audited|submit|accept|reject|review|reviewed|wait|route|__route|advisors|budget|fresh) exec python3 -X utf8 "$HERE/autoteam" "$@" ;;
  # These run the user's own commands or git hooks, or auto-omp.sh (start, stop, resume, cancel, retry), which finds omp on
  # the caller's PATH: they get this shell's environment and not what starting python3 makes of it (autoteam/cli.py).
  heavy|land|land-batch|land-commit|add|wontfix|start|stop|resume|cancel|retry|doctor) exec {env}< <(env -0); AUTO_TEAM_ENV=$env exec python3 -X utf8 "$HERE/autoteam" "$@" ;;
esac
AUTO_OMP="$HERE/auto-omp.sh"
BACKLOG_PY="$HERE/team-backlog.py"
RATE_PY="$HERE/team-rate.py"
ROUTE_PY="$HERE/team-route.py"
STATE_PY="$HERE/team-state.py"
UI_PY="$HERE/team-ui.py"
GRID_PY="$HERE/team-grid.py"
GRID_MAX=32  # tiles on one page of the view's grid
GOAL_MAX=3500  # characters of a GOAL.md that team-backlog.py lets pass without a warning: every request carries it
RUNS_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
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
# Run the pilot from this script as it is now. 'enable --now' leaves a pilot that is already running
# as it is, and one started by an older script does not know what this one records for it.
restart_pilot() {  # <name>
  install_pilot_unit
  systemctl --user enable -q "$(pilot_unit "$1")"
  systemctl --user restart "$(pilot_unit "$1")"
}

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
# A roster's settings, read in one pass with no other process: RVAL[key] is the text of the last line for that key,
# and RNUM[key] the number at the start of the last one that has one.
declare -A RVAL=() RNUM=()
roster_settings() {  # <file>
  local line key val
  RVAL=(); RNUM=()
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^[[:space:]]*@([^[:space:]]+)[[:space:]]+(.*[^[:space:]])[[:space:]]*$ ]] || continue
    key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
    RVAL[$key]="$val"
    if [[ $val =~ ^[0-9]+ ]]; then RNUM[$key]="${BASH_REMATCH[0]}"; fi
  done <"$1"
}
# The tool habits the roster just read turns on, as auto-omp.sh takes them: sets CARD (empty, general or the
# card's path), CARD_EVERY and LOOKUPS. When a line makes no sense it returns 1 with the reason in HABITS_WHY,
# and that line counts as not there, for a start that has to go on (habits_or_without).
habit_settings() {  # <repo>, which a card's relative path starts from
  local v
  HABITS_WHY=""
  v="${RVAL[remind]:-}"; trim "${v%%[[:space:]]#*}"; CARD="$TRIM"
  v="${RVAL[remind-every]:-15}"; trim "${v%%[[:space:]]#*}"; CARD_EVERY="$TRIM"
  v="${RVAL[lookups]:-}"; trim "${v%%[[:space:]]#*}"; LOOKUPS="$TRIM"
  case "$CARD" in
    off) CARD="" ;;
    ''|general|/*) ;;
    \~/*) CARD="$HOME/${CARD#\~/}" ;;
    *) CARD="$1/$CARD" ;;
  esac
  [[ $LOOKUPS != off ]] || LOOKUPS=""
  if [[ -n $CARD && $CARD != general ]] && ! grep -q '[^[:space:]]' "$CARD" 2>/dev/null; then
    HABITS_WHY+="; @remind: no such card, or nothing in it: $CARD (it takes 'general', or a file in the repo)"; CARD=""
  fi
  if [[ ! $CARD_EVERY =~ ^[1-9][0-9]*$ ]]; then
    HABITS_WHY+="; @remind-every takes a number of tool results, 1 or more, not '$CARD_EVERY'"; CARD_EVERY=15
  fi
  if [[ -n $LOOKUPS && $LOOKUPS != strict ]]; then
    HABITS_WHY+="; @lookups takes 'strict' or 'off', not '$LOOKUPS'"; LOOKUPS=""
  fi
  HABITS_WHY="${HABITS_WHY#; }"
  [[ -z $HABITS_WHY ]]
}
# For a start that nothing but a real obstacle may stop (the autopilot's): what makes no sense is left out,
# said here and kept in habits-off, from which status shows it until a start has nothing to leave out.
habits_or_without() {  # <repo>
  local f; f="$TEAM_HOME/$(basename "$1")/habits-off"
  if habit_settings "$1"; then rm -f "$f"; return; fi
  printf '%s\n' "$HABITS_WHY" >"$f"
  echo "warn  habits: $HABITS_WHY; starting without it"
}
roster_check() {  # <file>: die unless the roster is valid
  local f="$1" n=0 integ=0 line name kind lanes seen=" "
  [[ -f $f ]] || die "no roster file: $f"
  while IFS= read -r line || [[ -n $line ]]; do
    line="${line%%#*}"
    [[ $line =~ ^[[:space:]]*$ || $line =~ ^[[:space:]]*@ ]] && continue
    IFS='|' read -r name kind lanes _ <<<"$line"
    trim "$name"; name="$TRIM"; trim "$kind"; kind="$TRIM"; trim "${lanes:-*}"; lanes="$TRIM"
    [[ $name =~ ^[a-z][a-z0-9_]{0,15}$ ]] || die "roster: bad name '$name' (lowercase letters, digits, _; at most 16)"
    [[ $seen == *" $name "* ]] && die "roster: duplicate name '$name'"
    seen+="$name "
    case "$kind" in
      integrator) integ=$((integ + 1)) ;;
      builder|reviewer|auditor|gatekeeper) [[ $name != tester ]] || die "roster: only the integrator may be called 'tester'" ;;
      *) die "roster: '$name' has unknown kind '$kind' (integrator, builder, reviewer, auditor or gatekeeper)" ;;
    esac
    [[ -z $lanes || $lanes =~ ^([A-Za-z0-9_-]+|[*])(,([A-Za-z0-9_-]+|[*]))*$ ]] || die "roster: '$name' has bad lanes '$lanes'"
    n=$((n + 1))
  done <"$f"
  (( integ == 1 )) || die "roster: needs exactly one integrator (found $integ)"
  (( n >= 2 )) || die "roster: needs the integrator plus at least one other agent"
  python3 -B "$ROUTE_PY" check "$f" || exit 1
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
  ROSTER=""; CODERS=""; AUTOPLAN=""; MAX_CYCLES=""; CYCLE=""; PHASE=""; HOLD=""
  # shellcheck disable=SC1090
  source "$tf"
  if [[ -z $ROSTER || ! -f $ROSTER ]]; then
    ROSTER="$TEAM_HOME/$(basename "$REPO")/roster"
    [[ -f $ROSTER ]] || { mkdir -p "$(dirname "$ROSTER")"; gen_roster "${CODERS:-3}" "$ROSTER"; }
  fi
  load_roster "$ROSTER"; roster_settings "$ROSTER"
  FAST_GATE="${RVAL[fast-gate]:-make test}"
  BATCH_CAP="${RVAL[batch-cap]:-}"; [[ $BATCH_CAP =~ ^[0-9]+$ ]] || BATCH_CAP=60
  GATE_TIMEOUT="${RNUM[gate-timeout]:-0}"
  RENDER="${RVAL[render]:-}"
}
# PHASE is architect while one agent prepares the repo for the team (a file without it is a team's),
# and HOLD is 1 if the team then waits for the operator's start.
save_team() {
  printf 'REPO=%q\nROSTER=%q\nAUTOPLAN=%q\nMAX_CYCLES=%q\nCYCLE=%q\nPHASE=%q\nHOLD=%q\n' \
    "$REPO" "$ROSTER" "${AUTOPLAN:-1}" "${MAX_CYCLES:-0}" "${CYCLE:-0}" "${PHASE:-team}" "${HOLD:-0}" >"$(team_file "$REPO")"
}

# ---- agent-side context ----
# Shared coordination state lives in the repo's common git dir, visible from every worktree.
# How long the integrator's live batch has been open, in minutes: since its oldest item merge (merges
# of main into the batch don't count). Empty when there is no batch.
batch_age() {  # [repo]
  local ts; ts="$(git -C "${1:-.}" log --merges --format=%ct --invert-grep --grep='^Merge main' main..team/batch 2>/dev/null | tail -1)"
  [[ -z $ts ]] || echo $(( ($(date +%s) - ts) / 60 ))
}
# Enforce the batch cap in git: hooks in the shared hooks dir (every worktree uses it) refuse a new
# item merge into an over-cap team/batch. Only our own hooks are written; a project's are left alone.
install_batch_guard() {  # <repo>
  local h f; h="$(git -C "$1" rev-parse --path-format=absolute --git-common-dir)/hooks"
  [[ -z $(git -C "$1" config core.hooksPath) ]] || return 0
  mkdir -p "$h"
  for f in pre-merge-commit pre-commit; do
    [[ ! -e $h/$f ]] || grep -q 'auto-team batch guard' "$h/$f" || continue
    printf '#!/bin/sh\n# auto-team batch guard: no new items into an over-cap team/batch\nexec %q __batch-guard\n' "$SELF" >"$h/$f"
    chmod +x "$h/$f"
  done
}
# The integrator's omp session in the main checkout: the omp process there whose parent isn't omp.
integrator_pid() {  # <repo>
  local p; for p in $(pgrep -x omp); do
    [[ $(readlink "/proc/$p/cwd") == "$1" && $(ps -o comm= -p "$(ps -o ppid= -p "$p" | tr -d ' ')") != omp ]] && { echo "$p"; return; }
  done
}

# What the integrator is running that a restart would waste: a test, gate, build or stack command
# among its session's descendants (omp's own helper processes don't count). Empty when idle.
integrator_running() {  # <omp pid>
  local q=("$1") p c out=""
  while (( ${#q[@]} )); do
    p="${q[0]}"; q=("${q[@]:1}")
    for c in $(pgrep -P "$p"); do
      q+=("$c")
      [[ $(ps -o comm= -p "$c") == omp ]] && continue
      tr '\0' ' ' <"/proc/$c/cmdline" 2>/dev/null | grep -qE '(auto-team\.sh|autoteam) (heavy|land)|pytest|make |npm |npx |playwright|docker|podman|uv run' \
        && { out="$(tr '\0' ' ' <"/proc/$c/cmdline" | cut -c1-80)"; break 2; }
    done
  done
  printf '%s' "$out"
}
# The test failures the integrator's latest omp session saw: FAILED/ERROR lines and summaries from
# its tool output, deduplicated, newest last. Handed to the next session so it reruns only those.
session_failures() {  # <repo>
  local d="${1#"$HOME"/}" f
  d="$HOME/.omp/agent/sessions/-${d//\//-}"
  f="$(command ls -t "$d"/*.jsonl 2>/dev/null | head -1)"; [[ -n $f ]] || return 0
  python3 - "$f" <<'PY2'
import json, re, sys
pat = re.compile(r'^(FAILED \S+.*|ERROR \S+::.*|=+ .*\b\d+ (failed|error).*=+|\s*\d+ (failed|flaky)\b.*|\s*✘ .*|\s*\d+\) \[.*\] › .*)$')
seen = {}
for line in open(sys.argv[1], errors='replace'):
    try: msg = json.loads(line).get('message') or {}
    except ValueError: continue
    if msg.get('role') != 'toolResult': continue
    for block in msg.get('content') or []:
        for l in (block.get('text') or '').splitlines():
            if pat.match(l):
                l = l.strip()[:200]; seen.pop(l, None); seen[l] = 1
for l in list(seen)[-12:]: print(l)
PY2
}
human_min() { (( $1 >= 60 )) && echo "$(( $1 / 60 ))h$(( $1 % 60 ))m" || echo "$1m"; }

team_dir() {
  local d; d="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || die "run this inside the repo or one of its worktrees"
  echo "$d/auto-team"
}
# Load the team of the repo the caller stands in, if one is recorded.
load_own_team() {
  local main; main="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
  [[ ! -f $(team_file "$main") ]] || load_team "$main"
}
# The newest cycle backlog on main, as a git object name (empty if there is none).
backlog_ref() {
  local b
  b="$(git ls-tree -d --name-only main docs/goals/ 2>/dev/null | grep '/cycle-[0-9]*$' | sort -V | tail -1)" || true
  [[ -n $b ]] && git cat-file -e "main:$b/BACKLOG.md" 2>/dev/null && echo "main:$b/BACKLOG.md"
  return 0
}
# The size of the GOAL.md beside a backlog (<commit>:<path>/BACKLOG.md), or -1 if there is none.
goal_size() { git cat-file -s "${1%BACKLOG.md}GOAL.md" 2>/dev/null || echo -1; }
# <strict 0|1>: the lint's lines for the newest backlog on main (in the repo, after load_team). Status 1
# on a FAIL. 0 fails what a plain doctor fails, no more and no less; 1 holds it to the planner's format.
backlog_lint() {
  local ref i gsize agents=(); ref="$(backlog_ref)"
  [[ -n $ref ]] || { echo "FAIL backlog: no docs/goals/cycle-N/BACKLOG.md on main; commit the cycle's BACKLOG.md there"; return 1; }
  for i in "${!IDS[@]}"; do agents+=("${NAMES[i]}:${KINDS[i]}:${LANES[i]}"); done
  gsize="$(goal_size "$ref")"; (( $1 || gsize >= 0 )) || gsize=-2  # as doctor passes it (autoteam/doctor.py)
  git show "$ref" | python3 -B "$BACKLOG_PY" lint "${ref#main:}" "$gsize" "$1" "${agents[@]}"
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

# ---- architect ----
# One agent prepares the repo before the team starts: a solo run in the main checkout (needs load_team).
next_cycle() { local k; k="$(cycle_no)"; echo $(( 10#${k:-0} + 1 )); }  # the first cycle main has no directory for
lanes_of_team() {  # the lanes the roster names, each once, in the roster's order
  local l seen=, out=""
  while IFS= read -r l; do
    [[ -z $l || $l == '*' || $seen == *",$l,"* ]] && continue
    seen+="$l,"; out+="${out:+, }$l"
  done < <(printf '%s\n' "${LANES[@]}" | tr ',' '\n')
  echo "$out"
}
lanes_text() { if [[ $1 == '*' ]]; then echo "any area"; else echo "${1//\*/any other area}"; fi; }
team_table() {  # agents with the same kind, lanes and role share a line: every request carries this text
  local i j names seen=" "
  for i in "${!IDS[@]}"; do
    [[ $seen == *" $i "* ]] && continue
    names="${NAMES[i]}"
    for ((j = i + 1; j < ${#IDS[@]}; j++)); do
      [[ "${KINDS[j]}|${LANES[j]}|${ROLES[j]}" == "${KINDS[i]}|${LANES[i]}|${ROLES[i]}" ]] && { names+=", ${NAMES[j]}"; seen+="$j "; }
    done
    printf -- '- %s (%s; %s)%s\n' "$names" "${KINDS[i]}" "$(lanes_text "${LANES[i]}")" "${ROLES[i]:+: ${ROLES[i]}}"
  done
}
# The architect's goal: the operator's brief, then what the handoff will check. Every request of the
# architect carries this text and it is told nothing else, so each point is one that doctor --handoff
# holds its work to, in the words team-backlog.py reads a backlog by.
architect_goal() {  # <brief file> <out file> <cycle to write>
  local k="$3" i workers=0 items=items lanes area limit check="" n=7
  lanes="$(lanes_of_team)"
  for i in "${KINDS[@]}"; do [[ $i == builder || $i == reviewer ]] && workers=$((workers + 1)); done
  (( workers > 1 )) || { workers=1; items=item; }
  limit="$((10#${GATE_TIMEOUT:-0}))"; (( limit > 0 )) || limit=15
  if [[ -n $lanes ]]; then area="The area of an item is one of the team's lanes: $lanes. Agents take items in their own lanes first."
  else area="The area of an item is a name you choose, one per module (letters, digits, - or _): every agent"$'\n'"   of this team takes any area."; fi
  if [[ -n $RENDER ]]; then
    check+=$'\n'"$n. The page check, \`$RENDER\`, runs in that fresh checkout after the gate, with as much time"$'\n'"   again, and exits 0: it draws the project's pages and prints what is wrong with them."; n=$((n + 1))
  fi
  [[ -z ${RVAL[handoff-check]:-} ]] || check+=$'\n'"$n. \`${RVAL[handoff-check]}\` exits 0 in that fresh checkout, within the same time. Never edit that command or its file."
  { printf '%s\n' "$(<"$1")"; cat <<EOF

# What follows you

You are the architect: one agent preparing this repository for a team of ${#IDS[@]} coding agents, which
takes over once your work passes the checks below. You work alone, in this checkout, on \`main\`.
You are running unattended: never ask questions, decide.

The team:
$(team_table)

When your goal is complete these checks run, and the team starts only if none of them fails. If one
fails you are sent back with its output. So run them yourself before you finish:

    $SELF doctor $REPO --handoff

It prints one line per check. Do what each FAIL line says, and each warn line where you can, commit,
and run it again until no line is FAIL. Then stop: your goal is complete. If a FAIL is about
something outside this repository (a remote that does not answer, Docker not running, a program
that is not installed), you cannot fix it: write it in \`docs/goals/BLOCKERS.md\`, commit, and stop.

What your work is held to:

1. \`docs/goals/cycle-$k/GOAL.md\` and \`docs/goals/cycle-$k/BACKLOG.md\` are on \`main\`. GOAL.md says what
   this cycle is to achieve, in under $GOAL_MAX characters: every agent's request carries it.
2. Every backlog item is one line, starting at the first column, in exactly one of these two forms:
       - [ ] c$k-001 (<area>, S|M|L, P0|P1|P2): <title> — <acceptance criterion>
       - [ ] c$k-002 (<area>, S|M|L, P0|P1|P2): <title> — needs: c$k-001, c$k-NNN. <acceptance criterion>
   The ids count up from c$k-001, each used once. "needs:" names the items of this backlog that must
   land before the item can be started; leave it out when there are none. A tag goes between the
   closing parenthesis and the colon, as in "P1) [stack]: <title>": [stack] only if the criterion
   cannot be checked without live services, and [tester] only for work on the backlog, progress or
   blockers files, tagging or releasing. There are no other tags. One long dash per line, with a
   space on each side. The criterion says how a reviewer checks the item, in 15 characters or more.
3. $area
4. At least $workers $items without "needs:" and without [tester], so that every builder and reviewer can
   start at once.
5. \`$FAST_GATE\` passes within $limit minutes in a fresh checkout of \`main\`, with this PATH:
   ${AGENT_PATH//%h/$HOME}
6. The main checkout is on \`main\` with nothing uncommitted or untracked. Push if there is a remote.$check
EOF
  } >"$2"
}
# What the architect is sent back with when doctor --handoff fails its work. Its first goal file
# stays the contract: main has moved since, so that text is not written again.
repair_goal() {  # <attempt> <of> <doctor output>
  local st f kept; st="$TEAM_HOME/$(basename "$REPO")"
  cat <<EOF
# Goal: finish the architect's work so that the handoff checks pass

You are the architect of this repository. Your full instructions are in \`$st/architect.md\`: read
that file in full first. You declared the work complete, but the checks it lists failed. This is
repair $1 of $2. You are running unattended: never ask questions.

Fix the cause of every FAIL below, not the check: never weaken a test or a gate to make it pass, and
never edit the handoff check's own file. If a failure is outside this repository (a remote that
does not answer, Docker not running, a missing program), write it in \`docs/goals/BLOCKERS.md\`,
commit, and stop: you cannot fix it. Run \`$SELF doctor $REPO --handoff\` yourself until it passes,
commit with explicit paths, push if there is a remote, and stop.

## What failed

\`\`\`text
$(grep -E '^(FAIL|warn|      )' <<<"$3" | head -n 60)
\`\`\`
EOF
  # More of what the gate and the two checks printed than their FAIL lines carry, for each that failed.
  for f in gate "page check" "handoff check"; do
    kept="$st/handoff-${f##* }.log"; [[ $f != "page check" ]] || kept="$st/handoff-render.log"
    if grep -q "^FAIL *$f:" <<<"$3" && [[ -s $kept ]]; then
      printf "\n## The last lines of the %s\n\n\`\`\`text\n%s\n\`\`\`\n" "$f" "$(tail -n 60 "$kept")"
    fi
  done
}
start_architect() {  # <goal file>: a new solo run on it, in place of any that is there
  local st since; st="$TEAM_HOME/$(basename "$REPO")"
  habits_or_without "$REPO"
  "$AUTO_OMP" stop "$REPO" >/dev/null 2>&1 || true
  sleep 1; since="$(date +%s)"  # a session written from now on is this run's
  # Each session asks the roster for its model, as a team agent's does, so "@fallback" holds here too.
  AUTO_OMP_REMIND="$CARD" AUTO_OMP_REMIND_EVERY="$CARD_EVERY" AUTO_OMP_LOOKUPS="$LOOKUPS" \
  AUTO_OMP_ROUTER="$(printf '%q ' "$SELF" __route "$REPO" architect)" "$AUTO_OMP" start "$REPO" "@$1" >/dev/null || return 1
  # Only now: after a start that was refused, the run before stays the one the pilot reads.
  echo "$since" >"$st/handoff-since"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  architect)
    usage="usage: $0 architect <repo> <brief | @brief-file> [coders | @roster-file] [--hold]   |   $0 architect <repo> --resume"
    [[ $# -ge 2 ]] || die "$usage"
    repo="$(repo_root "$1")"; name="$(basename "$repo")"; st="$TEAM_HOME/$name"; shift
    if [[ $1 == --resume ]]; then
      [[ $# == 1 ]] || die "$usage"
      load_team "$repo"
      [[ ${PHASE:-team} == architect ]] || die "no architect is recorded for $repo ('$0 status $repo' shows its team)"
      [[ $(cat "$st/architect" 2>/dev/null) == failed:* ]] || die "the architect has not given up ('$0 status $repo' says where it is)"
      # One more repair than the roster allows, however many it has had. The pilot takes it from here:
      # the goal it reads is still complete, so it runs the checks first.
      max="$((10#${RNUM[handoff-repairs]:-2}))"
      echo "$(( max > 0 ? max - 1 : -1 ))" >"$st/handoff-repairs"
      echo working >"$st/architect"
      restart_pilot "$name"
      echo "The checks run again within two minutes ('$0 status $repo' shows how they went). If they fail, the architect is sent back once more."
      exit 0
    fi
    brief="$1"; spec=""; hold=0; shift
    [[ -n $brief && $brief != --* ]] || die "$usage"
    for a in "$@"; do case "$a" in --hold) hold=1 ;; *) [[ -z $spec ]] || die "$usage"; spec="$a" ;; esac; done
    mkdir -p "$st"
    # As in start: the roster and the brief replace the recorded ones only once nothing can refuse.
    new="$st/roster.new"; newbrief="$st/brief.md.new"
    trap 'rm -f "$new" "$newbrief"' EXIT
    if [[ $brief == @* ]]; then cp "${brief#@}" "$newbrief" || die "cannot read ${brief#@}"
    else printf '%s\n' "$brief" >"$newbrief"; fi
    # A team recorded for this repo keeps its autopilot settings and its count of planned cycles.
    AUTOPLAN=1; MAX_CYCLES=0; CYCLE=0; ROSTER=""
    if [[ -f $(team_file "$repo") ]]; then
      # shellcheck disable=SC1090
      source "$(team_file "$repo")"
    fi
    AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-${AUTOPLAN:-1}}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-${MAX_CYCLES:-0}}"
    if [[ $spec == @* ]]; then cp "${spec#@}" "$new" || die "cannot read ${spec#@}"
    elif [[ -n $spec ]]; then
      [[ $spec =~ ^[1-9][0-9]?$ ]] || die "$usage"
      gen_roster "$spec" "$new"
    elif [[ -n $ROSTER && -f $ROSTER ]]; then cp "$ROSTER" "$new"
    else gen_roster "${CODERS:-3}" "$new"; fi
    roster_check "$new"; load_roster "$new"
    roster_settings "$new"; habit_settings "$repo" || die "roster: $HABITS_WHY"
    # Nothing may be running on this repository: the architect works in the main checkout.
    live="$(live_runs)"
    for id in "${IDS[@]}"; do
      r="$(run_name "$(agent_dir "$repo" "$id")")"
      ! grep -q " omp:$r\$" <<<"$live" || die "'$r' is running on this repository: stop it first ('$0 stop $repo', or '$AUTO_OMP stop $repo' for a solo run)"
    done
    # The budget has to hold the team that follows, and the architect's own run now.
    check_budget "${#IDS[@]}" || die "not enough agent budget for the team of ${#IDS[@]} that follows the architect (see '$0 budget')"
    check_budget "${AUTO_OMP_AGENTS:-4}" || die "not enough agent budget for the architect, a solo run that counts as ${AUTO_OMP_AGENTS:-4} agents (see '$0 budget', or set AUTO_OMP_AGENTS lower)"
    mv "$new" "$st/roster"; mv "$newbrief" "$st/brief.md"
    ROSTER="$st/roster"; REPO="$repo"; PHASE=architect; HOLD="$hold"
    save_team; load_team "$repo"
    rm -f "$st"/{architect,handoff-since,handoff-repairs,handoff-seal,handoff-cycle,repair.md,plan-failed,plan-failed.new,start-failed}
    # The project's own check stays the operator's: doctor --handoff fails a change to its file since this commit.
    read -r first _ <<<"${RVAL[handoff-check]:-}"; first="${first#./}"
    if [[ -n $first && $(git -C "$repo" cat-file -t "main:$first" 2>/dev/null) == blob ]]; then
      echo "$(git -C "$repo" rev-parse main) $first" >"$st/handoff-seal"
    fi
    # The cycle the architect is told to write is the one its work is checked for: main moves on,
    # so the number is taken once, here.
    k="$(next_cycle)"; echo "$k" >"$st/handoff-cycle"
    architect_goal "$st/brief.md" "$st/architect.md" "$k"
    start_architect "$st/architect.md" || die "the architect did not start (the reason is above); nothing is running. Fix that and run '$0 architect' again"
    echo working >"$st/architect"; date +%s >"$st/started"
    restart_pilot "$name"
    echo "Architect running on $repo ('$0 attach $repo' to watch it, '$0 status $repo' to check on it)."
    if (( HOLD )); then echo "When its work passes the checks ('$0 doctor $repo --handoff'), the team waits for you: '$0 start $repo @$repo/docs/goals/cycle-$k/GOAL.md'."
    else echo "When its work passes the checks ('$0 doctor $repo --handoff'), the team of ${#IDS[@]} starts by itself."; fi
    ;;
  __batch-guard)  # git hook: refuse new item merges into an over-cap team/batch
    [[ $(git branch --show-current 2>/dev/null) == team/batch ]] || exit 0
    # What is being merged: MERGE_HEAD when committing a resolved merge (pre-commit); in
    # pre-merge-commit git hasn't written it yet, so read the revisions off the git merge command line.
    gd="$(git rev-parse --git-dir)"; heads=()
    if [[ -f $gd/MERGE_HEAD ]]; then mapfile -t heads <"$gd/MERGE_HEAD"
    else
      mapfile -d '' -t args </proc/$PPID/cmdline 2>/dev/null || args=()
      for ((k = 1; k < ${#args[@]}; k++)); do [[ ${args[k]} == merge ]] && break; done
      if (( k >= ${#args[@]} )); then
        # A plain commit. Over the cap only reverts and backlog/progress edits (docs/goals/) may go on
        # the batch: fixing a failing item there is the debugging the cap exists to stop.
        [[ " ${args[*]} " == *" revert "* || " ${args[*]} " == *" cherry-pick "* ]] && exit 0
        load_own_team
        a="$(batch_age)"; [[ -n $a ]] && (( a > BATCH_CAP )) || exit 0
        [[ -z $(git diff --cached --name-only | grep -v '^docs/goals/') ]] && exit 0
        echo "auto-team: team/batch has been open $(human_min "$a"), past the ${BATCH_CAP}-minute cap, so it takes no fixes:" >&2
        echo "  only reverts and docs/goals/ edits. Don't debug items on the batch: T reject the item with the failing" >&2
        echo "  output (its builder fixes it) and take it out (git revert -m 1 <its merge>), T land-batch what passes," >&2
        echo "  file a failure no item owns as a P0 backlog item, then T fresh and start a new batch." >&2
        exit 1
      fi
      for x in "${args[@]:k+1}"; do
        [[ $x == -* ]] && continue
        r="$(git rev-parse -q --verify "$x^{commit}" 2>/dev/null)" && heads+=("$r")
      done
    fi
    ok=1; for r in "${heads[@]}"; do git merge-base --is-ancestor "$r" main 2>/dev/null || ok=0; done
    (( ${#heads[@]} > 0 && ok )) && exit 0  # merging main (or something already on it) in
    load_own_team
    a="$(batch_age)"; [[ -n $a ]] && (( a > BATCH_CAP )) || exit 0
    echo "auto-team: team/batch has been open $(human_min "$a"), past the ${BATCH_CAP}-minute cap, so no new items go into it." >&2
    echo "  Abort this merge (git merge --abort). Land what passes (T land-batch <items>), T reject what fails, file an" >&2
    echo "  unowned failure as a P0 backlog item, then T fresh and start a new batch." >&2
    exit 1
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
    # The pilot's own start of the team; what it prints goes to the log, and its last line to START_ERR
    # when it fails. start-failed then makes the pilot wait for the operator (see 'start', which writes
    # it for the time it runs and leaves it when it ends early): here it gets the command and start's
    # last lines as the reason, also when 'start' refused before it wrote anything.
    start_team() {  # <goal file>
      local out sf="$TEAM_HOME/$name/start-failed"
      if out="$(AUTO_TEAM_PREFLIGHT=0 "$SELF" start "$REPO" "@$1" "@$ROSTER" 2>&1)"; then printf '%s\n' "$out" >>"$log"; return 0; fi
      printf '%s\n' "$out" >>"$log"; START_ERR="$(tail -n 1 <<<"$out")"
      # Not while the architect's part is still recorded (the start was refused before it wrote anything): architect_step reports that.
      if ! grep -q '^PHASE=architect' "$TEAM_HOME/$name.team"; then
        { echo "$SELF start $REPO @$1"; tail -n 5 <<<"$out"; echo "(all that this start printed is in $log)"; } >"$sf.new" && mv "$sf.new" "$sf"
        # 'status' and the view show this from start-failed. The line does not say "failed": they take a log
        # that ends on that word for a problem, and it would still end on it after the operator's start.
        note "the team did not start (above); nothing more is planned or started until that is fixed and you run '$SELF start $REPO @$1'"
      fi
      return 1
    }
    # The architect's part: once its goal is complete, run the handoff's checks and act on what they
    # say. Each outcome is logged with what the operator runs next, and 'status' shows it.
    architect_step() {
      local st="$TEAM_HOME/$name" was state out pass=0 n max k of goal fails why
      was="$(cat "$st/architect" 2>/dev/null || true)"
      # Nothing yet: 'architect' is still starting it. held, failed: the operator's move.
      case "$was" in ""|held|failed:*) return 0 ;; esac
      state="$("$AUTO_OMP" goal-state "$REPO" "$(cat "$st/handoff-since" 2>/dev/null || echo 0)" 2>>"$log")" || state=""
      [[ $state == complete ]] || return 0
      echo checking >"$st/architect"
      note "the architect's goal is complete; running the checks ('$SELF doctor $REPO --handoff')"
      if out="$("$SELF" doctor "$REPO" "@$ROSTER" --handoff 2>&1)"; then pass=1; fi
      # The checks can take minutes: a start, a stop or a new architect by hand meanwhile has the last word.
      if [[ $(cat "$st/architect" 2>/dev/null) != checking ]]; then
        note "the handoff was taken over by hand while the checks ran; leaving it as it is now"
        return 0
      fi
      printf '%s\n' "$out" >>"$log"
      if (( pass )); then
        # Its session stays open after the goal, in the checkout the integrator starts in.
        "$AUTO_OMP" stop "$REPO" >/dev/null 2>>"$log" || true
        goal="$REPO/docs/goals/cycle-$(cat "$st/handoff-cycle" 2>/dev/null || true)/GOAL.md"
        if [[ ${HOLD:-0} == 1 ]]; then
          echo held >"$st/architect"
          note "the checks pass (above); the team waits for you, as --hold asked: '$SELF start $REPO @$goal' starts it"
        elif start_team "$goal"; then
          note "the checks pass; started the team on $goal"
        elif grep -q '^PHASE=architect' "$TEAM_HOME/$name.team"; then
          # Refused before it recorded anything. (Had 'start' recorded the team and ended the architect's
          # part before it failed, this is a team that did not start, which start_team has reported.)
          echo "failed: could not start the team: $START_ERR" >"$st/architect"
          note "the checks pass but the team did not start (above); nothing is running. Fix that, then '$SELF architect $REPO --resume' has it started again (or start it yourself: '$SELF start $REPO @$goal')"
        fi
        return 0
      fi
      fails="$(grep '^FAIL' <<<"$out" | sed 's/^FAIL *//')" || true
      if [[ -z $fails ]]; then
        echo "failed: the checks could not be run: $(tail -n 1 <<<"$out")" >"$st/architect"
        note "the checks could not be run (above); nothing started. Fix that, then '$SELF architect $REPO --resume' runs them again"
        return 0
      fi
      n="$(cat "$st/handoff-repairs" 2>/dev/null || echo 0)"; max="$((10#${RNUM[handoff-repairs]:-2}))"
      if (( n >= max )); then
        # One line for 'status': the first FAIL, and before it which checks fail when there are more.
        why="${fails%%$'\n'*}"; k="$(wc -l <<<"$fails")"
        (( k == 1 )) || why="$k FAIL lines ($(awk -F: '!seen[$1]++ { print $1 }' <<<"$fails" | paste -sd, - | sed 's/,/, /g')); the first: $why"
        echo "failed: $why" >"$st/architect"
        note "the checks do not pass (above) and no repair is left; nothing started. Fix what the architect could not, then '$SELF architect $REPO --resume' runs the checks again and sends the architect back once more"
        return 0
      fi
      # The repair that --resume grants beyond the roster's number is shown as the last one.
      k="$(( n + 1 > 0 ? n + 1 : 1 ))"; of="$(( max > 0 ? max : 1 ))"
      repair_goal "$k" "$of" "$out" >"$st/repair.md.new" && mv "$st/repair.md.new" "$st/repair.md"
      if out="$(start_architect "$st/repair.md" 2>&1)"; then
        echo "$((n + 1))" >"$st/handoff-repairs"; echo "repair $k of $of" >"$st/architect"
        note "the checks did not pass (above); sent the architect back with them (repair $k of $of)"
      else
        printf '%s\n' "$out" >>"$log"
        echo "failed: could not start the architect again: $(tail -n 1 <<<"$out")" >"$st/architect"
        note "the checks did not pass and the architect did not start again (above); nothing is running. Fix that, then '$SELF architect $REPO --resume' sends it back"
      fi
    }
    idle=0
    while sleep "${AUTO_TEAM_PILOT_POLL:-120}"; do
      [[ -f $TEAM_HOME/$name.team ]] || exit 1
      # Before anything is read of the team: a start by hand that gets through later makes it another one.
      was="$(cat "$TEAM_HOME/$name/started" 2>/dev/null || true)"
      # shellcheck disable=SC1090
      REPO="$(source "$TEAM_HOME/$name.team"; echo "$REPO")"
      load_team "$REPO"
      if [[ ${PHASE:-team} == architect ]]; then
        architect_step
        # With the autopilot off, the pilot was only here for the handoff.
        if [[ ${AUTOPLAN:-1} != 1 ]] && { [[ $(cat "$TEAM_HOME/$name/architect" 2>/dev/null) == held ]] || grep -q '^PHASE=team' "$TEAM_HOME/$name.team"; }; then
          systemctl --user disable -q --now "$(pilot_unit "$name")" 2>/dev/null || true; exit 0
        fi
        continue
      fi
      # With the autopilot off no pilot watches a team: one left from an architect's part ends here, for
      # good (a unit that only exits is started again by systemd every few minutes).
      [[ ${AUTOPLAN:-1} == 1 ]] || { systemctl --user disable -q --now "$(pilot_unit "$name")" 2>/dev/null || true; exit 0; }
      install_batch_guard "$REPO"
      # A start of the team that is under way, or one that ended before every agent was running (the
      # pilot's own or the operator's): nothing here is a team to read yet. Wait for a start that gets through.
      [[ ! -e $TEAM_HOME/$name/start-failed ]] || continue
      # A plan the team's tools would misread: wait until a plain doctor passes the backlog on main,
      # then start on it. Planning again would take the next cycle number and leave this one behind.
      pf="$TEAM_HOME/$name/plan-failed"
      if [[ -e $pf ]]; then
        goal="$(head -n 1 "$pf")"
        if out="$(cd "$REPO" && backlog_lint 0)"; then
          rm -f "$pf"
          sed -i "s/^CYCLE=.*/CYCLE=$((CYCLE + 1))/" "$TEAM_HOME/$name.team"
          note "the backlog beside $goal passes now; starting the team"
          start_team "$goal" || true
        else
          { echo "$goal"; grep '^FAIL' <<<"$out" || true; } >"$pf.new"; mv "$pf.new" "$pf"
        fi
        continue
      fi
      # Batch cap. At the cap: one inbox reminder per batch. 30 minutes past it: end the integrator's
      # session (at most once every 30 minutes) so a fresh one starts with step 3e, but never while it
      # is running a test, gate or build (that would throw the run away); a run holds that off for at
      # most 45 minutes.
      a="$(batch_age "$REPO")"; st="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}/$(run_name "$REPO")"
      t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
      if [[ -n $a ]] && (( a > BATCH_CAP )); then
        first="$(git -C "$REPO" log --merges --format=%H --invert-grep --grep='^Merge main' main..team/batch 2>/dev/null | tail -1)"
        if [[ -n $first && $(cat "$t/.cap-nudged" 2>/dev/null) != "$first" ]]; then
          echo "$first" >"$t/.cap-nudged"
          printf '## from the autopilot (%s)
%s

' "$(date -Is)" "team/batch has been open $(human_min "$a"), past the ${BATCH_CAP}-minute cap. Finish the command you are running, then do step 3e: T land-batch what passes, T reject each item a failing check points at (its builder fixes it; don't fix it on the batch), file a failure no item owns as a P0 backlog item, then T fresh. Your session is ended 30 minutes past the cap." >>"$t/inbox-tester.md"
          note "team/batch passed the ${BATCH_CAP}-minute cap: reminded the integrator"
        fi
      fi
      if [[ -n $a && -e $st.started ]] && (( a > BATCH_CAP + 30 && $(date +%s) - $(stat -c %Y "$st.started") > 1800 )); then
        pid="$(integrator_pid "$REPO")"
        if [[ -n $pid ]] && running="$(integrator_running "$pid")" && [[ -n $running ]] \
           && (( $(date +%s) - $(stat -c %Y "$t/.cap-wait" 2>/dev/null || date +%s) < 2700 )); then
          [[ -e $t/.cap-wait ]] || { touch "$t/.cap-wait"; note "batch over cap; waiting for the integrator's running command to finish: $running"; }
          pid=""
        fi
        if [[ -n $pid ]]; then
          rm -f "$t/.cap-wait"
          # How many sessions has this batch cost? Past the first, the next one must not start over.
          kb="" kn=""; [[ -f $t/.cap-kills ]] && read -r kb kn <"$t/.cap-kills"
          [[ ${kb:-} == "$first" ]] && kn=$(( ${kn:-0} + 1 )) || kn=1
          echo "$first $kn" >"$t/.cap-kills"
          fails="$(session_failures "$REPO")"
          note "team/batch open $(human_min "$a"), over the ${BATCH_CAP}-minute cap: ending the integrator's session ($kn on this batch)"
          msg="Your previous session was ended because team/batch has been open $(human_min "$a"), past the ${BATCH_CAP}-minute cap. No new items can be merged into it and it takes no fixes. Do step 3e now: T reject each item a failing check points at, file any failure no item owns as a P0 backlog item, T land-batch the rest, then T fresh."
          if (( kn >= 2 )); then
            msg+=" This is session $kn ended on this batch without landing it. Don't rebuild the stack or rerun the full suites: the earlier runs already show what fails, so rerun only those tests."
          fi
          if [[ -n $fails ]]; then
            msg+=" Your last session's test output showed:
$(sed 's/^/    /' <<<"$fails")
For each failing test, \`git diff --stat main...team/batch -- <test file> <the code it covers>\`: if no batch item changed them, it fails on main too, so it is not the batch's. File it as a P0 backlog item with the output and land the batch anyway (step 3e)."
          fi
          printf '## from the autopilot (%s)\n%s\n\n' "$(date -Is)" "$msg" >>"$t/inbox-tester.md"
          echo "[$(date -Is)] autopilot ended the integrator's session (batch over cap)" >>"$t/log"
          rm -f "$st.started"; kill -TERM "$pid" 2>/dev/null || true
        fi
      else rm -f "$t/.cap-wait"
      fi
      # Give a fresh team time to open its new sessions before reading their state.
      (( $(date +%s) - $(cat "$TEAM_HOME/$name/started" 2>/dev/null || echo 0) > ${AUTO_TEAM_PILOT_SETTLE:-600} )) || continue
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
      # A start by hand since the top of this pass (see below, after the planning): the finished team was the one
      # before, and what runs now is not to be stopped.
      [[ ! -e $TEAM_HOME/$name/start-failed && $(cat "$TEAM_HOME/$name/started" 2>/dev/null) == "$was" ]] || continue
      note "team finished its goal; stopping it and planning cycle $((CYCLE + 1))"
      for ((i = 0; i < ${#IDS[@]}; i++)); do "$AUTO_OMP" stop "$(agent_dir "$REPO" "${IDS[i]}")" >>"$log" 2>&1 || true; done
      # Archive the old cycle's coordination state and put every checkout back on main.
      t="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team"
      a="$t/archive/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$a" "$t/claims" "$t/ready"
      mv "$t/claims" "$t/ready" "$t/reviewing" "$t/rejects" "$t/shots" "$a"/ 2>/dev/null || true
      mv "$t"/inbox-*.md "$a"/ 2>/dev/null || true
      # The page check's pictures are large: of the archives that have some, the three newest keep them.
      # (A handover made again after a failed planning archives none, and must not push out the last.)
      archives=("$t"/archive/*/shots/)
      # What cannot be deleted (a command that ran as root made it) is no reason to plan nothing.
      for ((i = 0; i < ${#archives[@]} - 3; i++)); do
        rm -rf "${archives[i]%/}" 2>>"$log" || note "could not delete all of the page check's old pictures in ${archives[i]%/} (the reason is above); delete that directory by hand. The handover goes on"
      done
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
      rc=0; goal="$("$HERE/auto-plan.sh" "$REPO" omp "$TEAM_HOME/$name/goal.md" 2>>"$log")" || rc=$?
      # Planning takes many minutes, and a start by hand meanwhile has the last word: this one would stop all of that
      # team. It got through ('started' is another), or it is under way or ended early ('start-failed').
      if (( rc == 0 || rc == 3 )) && [[ -e $TEAM_HOME/$name/start-failed || $(cat "$TEAM_HOME/$name/started" 2>/dev/null) != "$was" ]]; then
        note "the team was started by hand while cycle $((CYCLE + 1)) was planned; leaving it as it is now. It keeps its goal, and $goal is not used; but the planned backlog is on main, and the team takes its items from there: ${goal%/*}/BACKLOG.md"
        continue
      fi
      if (( rc == 3 )); then
        # Still out of the planner's format after its one repair. Only what a plain doctor fails holds
        # the team back: an idle team costs more than a cycle worked from loosely written lines.
        if out="$(cd "$REPO" && backlog_lint 0)"; then
          loose="$(grep -m1 "not in the planner's format" <<<"$out" | sed -e 's/^warn backlog format: //' -e 's/): the team reads.*/)/')" || true
          [[ -n $loose ]] || loose="some lines are not in the planner's format"
          note "after one repair $loose in the backlog beside $goal; the team reads what it can, so it starts on this plan (to tidy the lines, see their FAIL lines above in this log)"
        else
          { echo "$goal"; grep '^FAIL' <<<"$out" || true; } >"$pf.new"; mv "$pf.new" "$pf"
          note "after one repair the team's tools would still misread the backlog beside $goal; the team starts when the backlog on main passes ('$SELF doctor $REPO' shows the lines to fix)"
          continue
        fi
      elif (( rc )); then
        note "planning failed (see above); retrying in about 20 minutes"
        date +%s >"$TEAM_HOME/$name/started"; sleep 1200
        continue
      fi
      sed -i "s/^CYCLE=.*/CYCLE=$((CYCLE + 1))/" "$TEAM_HOME/$name.team"
      note "planned cycle $((CYCLE + 1)): $goal; restarting the team"
      # Without the checks: a remote that is down for a minute must not end an unattended run.
      start_team "$goal" || true
    done
    ;;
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
