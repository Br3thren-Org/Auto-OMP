#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7. One integrator works in the main checkout (owns the
# container stack, merges batches, runs every gate, pushes). Every other agent works in its own git
# worktree (<repo>-<name>) on team/<item> branches and runs only container-free checks.
# Each agent is an auto-omp.sh run with subagents disabled, so a team of N agents uses N slots of
# the agent budget (agent-budget.sh).
#
#   auto-team.sh start  <repo> <goal-text | @goal-file> [coders | @roster-file]   # default 3 coders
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
AUTO_OMP="$HERE/auto-omp.sh"
BACKLOG_PY="$HERE/team-backlog.py"
RATE_PY="$HERE/team-rate.py"
ROUTE_PY="$HERE/team-route.py"
STATE_PY="$HERE/team-state.py"
UI_PY="$HERE/team-ui.py"
GRID_PY="$HERE/team-grid.py"
GRID_MAX=32  # tiles on one page of the view's grid
GOAL_MAX=3500  # characters of a GOAL.md that team-backlog.py lets pass without a warning: every request carries it
RENDER_AGAIN=10  # minutes after a page check that could not run before the items waiting for it are tried again ahead of others
RENDER_DIR=""  # where render_check keeps its files instead of the team's directory (doctor sets it)
RUNS_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
# shellcheck source=agent-budget.sh
source "$HERE/agent-budget.sh"
TEAM_HOME="${AUTO_TEAM_HOME:-$HOME/.omp/auto-team}"

die() { echo "auto-team: $*" >&2; exit 1; }

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
pilot_unit() { echo "auto-team-pilot@$1.service"; }
# Every T heavy command runs in this slice: together they get at most AUTO_TEAM_HEAVY_CPU percent
# of one core (default 70% of the machine) and a low CPU weight, so tests and builds can't starve
# the agents or the desktop however many threads each one starts.
HEAVY_SLICE=auto-team-heavy.slice
install_heavy_slice() {
  local tmp; tmp="$(mktemp)"; mkdir -p "$UNIT_DIR"
  printf '[Unit]\nDescription=Auto-OMP team: tests and builds (T heavy)\n\n[Slice]\nCPUQuota=%s%%\nCPUWeight=40\nIOWeight=40\n' \
    "${AUTO_TEAM_HEAVY_CPU:-$(( $(nproc) * 70 ))}" >"$tmp"
  if cmp -s "$tmp" "$UNIT_DIR/$HEAVY_SLICE"; then rm -f "$tmp"
  else mv "$tmp" "$UNIT_DIR/$HEAVY_SLICE"; systemctl --user daemon-reload 2>/dev/null || true; fi
}
# exec a heavy command: in the capped slice when the user's systemd is reachable, always at nice 10.
exec_heavy() {  # <command...>
  if [[ -f $UNIT_DIR/$HEAVY_SLICE ]] && systemctl --user show-environment >/dev/null 2>&1; then
    # Named after the agent's run, so stopping the agent stops its tests too (auto-omp.sh __kill).
    exec systemd-run --user --scope --quiet --collect --slice="$HEAVY_SLICE" \
      --unit="auto-heavy:$(run_name "$(git rev-parse --show-toplevel)"):$$-$RANDOM" -- nice -n 10 "$@"
  fi
  exec nice -n 10 "$@"
}
# Run a heavy command and end as it ends. This shell keeps the slot (the lock on descriptor fd) for as
# long as the command runs, and the command does not have it: a process that it leaves behind (a
# preview server, a browser) would keep the slot for as long as that lives. A TERM or HUP that reaches
# this shell alone is passed on. An INT comes from a terminal, which sends it to the command as well,
# unless that has moved to a process group of its own (timeout does): then it is passed on too.
run_heavy() {  # <command...>
  local pid="" sig="" got="" rc
  trap 'sig=TERM; [[ -z $pid ]] || kill -s TERM "$pid" 2>/dev/null || true' TERM
  trap 'sig=HUP; [[ -z $pid ]] || kill -s HUP "$pid" 2>/dev/null || true' HUP
  trap 'sig=INT; [[ -z $pid || $(ps -o pgid= -p "$pid") == "$(ps -o pgid= -p "$$")" ]] || kill -s INT "$pid" 2>/dev/null || true' INT
  # As a job, because bash acts on a signal at once only while it waits for a job. A job without a
  # terminal of its own ignores INT and QUIT and reads nothing, unless it is told otherwise.
  ( trap - INT QUIT TERM HUP; exec {fd}>&-; exec_heavy "$@" ) <&0 &
  pid=$!
  if [[ $sig == TERM || $sig == HUP ]]; then kill -s "$sig" "$pid" 2>/dev/null || true; fi
  exec 2>/dev/null  # bash's own notice of a command that a signal ended is not the command's output
  while :; do
    sig=""; rc=0; wait "$pid" || rc=$?
    [[ -n $sig ]] || break
    got="$sig"  # the wait was cut short: wait again
  done
  # Ended by the signal this shell had too: it ends the same way, so that a caller sees an interruption.
  if [[ -n $got ]] && (( rc == 128 + $(kill -l "$got") )); then trap - "$got"; kill -s "$got" "$$"; fi
  exit "$rc"
}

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
roster_setting() { sed -n "s/^[[:space:]]*@$2[[:space:]]\{1,\}\([0-9]\{1,\}\).*/\1/p" "$1" | tail -1; }
roster_value() { sed -n "s/^[[:space:]]*@$2[[:space:]]\{1,\}\(.*[^[:space:]]\)[[:space:]]*$/\1/p" "$1" | tail -1; }
# Both for every key at once, read in one pass with no other process: RVAL[key] is what roster_value
# prints and RNUM[key] what roster_setting prints.
declare -A RVAL=() RNUM=()
roster_settings() {  # <file>
  local line key val
  RVAL=(); RNUM=()
  while IFS= read -r line || [[ -n $line ]]; do
    [[ $line =~ ^[[:space:]]*@([^[:space:]]+)[[:space:]]+(.*[^[:space:]])[[:space:]]*$ ]] || continue
    key="${BASH_REMATCH[1]}"; val="${BASH_REMATCH[2]}"
    # Paths add up over the lines that name them; of every other setting the last line counts.
    [[ $key != protect && $key != render-paths ]] || val="${RVAL[$key]:+${RVAL[$key]} }$val"
    RVAL[$key]="$val"
    if [[ ${RVAL[$key]} =~ ^[0-9]+ ]]; then RNUM[$key]="${BASH_REMATCH[0]}"; fi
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
  AREA_CAP="${RNUM[area-cap]:-0}"
  FAST_GATE="${RVAL[fast-gate]:-make test}"
  BATCH_CAP="${RVAL[batch-cap]:-}"; [[ $BATCH_CAP =~ ^[0-9]+$ ]] || BATCH_CAP=60
  GATE_RETRIES="${RVAL[gate-retries]:-}"; [[ $GATE_RETRIES =~ ^[0-9]+$ ]] || GATE_RETRIES=1
  LAND_MAX="${RVAL[land-max]:-}"; [[ $LAND_MAX =~ ^[1-9][0-9]*$ ]] || LAND_MAX=6
  GATE_TIMEOUT="${RNUM[gate-timeout]:-0}"
  RENDER="${RVAL[render]:-}"; RENDER_PATHS="${RVAL[render-paths]:-}"
  PROTECT="${RVAL[protect]:-}"
  CONTEXT_CAP="${RNUM[context-cap]:-150000}"
  FRESH="${RVAL[fresh]:-on}"
  GATEKEEPER=""
  local k; for k in "${!KINDS[@]}"; do [[ ${KINDS[k]} == gatekeeper && -z $GATEKEEPER ]] && GATEKEEPER="${NAMES[k]}"; done
  return 0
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
      tr '\0' ' ' <"/proc/$c/cmdline" 2>/dev/null | grep -qE 'auto-team\.sh (heavy|land)|pytest|make |npm |npx |playwright|docker|podman|uv run' \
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
# Whether the roster has agents whose job is the items the integrator leaves alone.
has_builders() { local k; for k in "${KINDS[@]}"; do [[ $k == builder || $k == reviewer ]] && return 0; done; return 1; }
# Whether one of them is still at work: its run has not ended (finished its goal or failed) and its
# tmux session is up. Once none is, nobody but the integrator can take an item that turns up, so the
# first live one settles it: usually one tmux call.
builders_running() {
  local i run
  for i in "${!KINDS[@]}"; do
    [[ ${KINDS[i]} == builder || ${KINDS[i]} == reviewer ]] || continue
    run="$(run_name "$(agent_dir "$REPO" "${IDS[i]}")")"
    [[ ! -e $RUNS_DIR/$run.done && ! -e $RUNS_DIR/$run.failed ]] || continue
    if tmux -L "auto-$run" has-session -t "$run" 2>/dev/null; then return 0; fi
  done
  return 1
}
# What the caller's role lets it claim, for team-backlog.py: a "worker" anything but [tester] items,
# the "integrator" only [tester] and [stack] items, and an integrator with nobody to leave the rest
# to ("solo") anything.
claimer() {
  if [[ $MY_KIND != integrator ]]; then echo worker; elif builders_running; then echo integrator; else echo solo; fi
}
locked() { local t; t="$(team_dir)"; mkdir -p "$t"; flock "$t/.lock" "$@"; }
# An id names a claim directory and the branch team/<id>, so it never starts with '-' or '.':
# "claim --help" is a mistyped command, not an item.
valid_item() {
  [[ $1 =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || die "bad item id: $1 (an id looks like c1-012: 'todo' lists them, 'help' lists the commands)"
}
# The newest cycle backlog on main (or in the commit given), as a git object name (empty if there is none).
backlog_ref() {  # [commit]
  local at="${1:-main}" b
  b="$(git ls-tree -d --name-only "$at" docs/goals/ 2>/dev/null | grep '/cycle-[0-9]*$' | sort -V | tail -1)" || true
  [[ -n $b ]] && git cat-file -e "$at:$b/BACKLOG.md" 2>/dev/null && echo "$at:$b/BACKLOG.md"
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
  gsize="$(goal_size "$ref")"; (( $1 || gsize >= 0 )) || gsize=-2  # as doctor_checks passes it
  git show "$ref" | python3 -B "$BACKLOG_PY" lint "${ref#main:}" "$gsize" "$1" "${agents[@]}"
}
backlog() {  # <mode> [args...]: run team-backlog.py on the backlog for the calling agent
  local ref; ref="$(backlog_ref)"
  [[ -n $ref ]] || return 2
  git show "$ref" | python3 "$BACKLOG_PY" "$1" "$(team_dir)" "$ME" "$MY_LANES" "$(claimer)" "${AREA_CAP:-0}" "${@:2}"
}
# An item's backlog line on main (empty if it isn't in the backlog).
item_line() { local ref; ref="$(backlog_ref)"; [[ -n $ref ]] && git show "$ref" | grep -m1 -E "^- \[.\] ${1//./\\.}( |$)"; return 0; }
# "live" for items that need the integrator's live stack ([stack] or [tester]), else "fast".
item_lane() { local l; l="$(item_line "$1")"; [[ $l == *"[stack]"* || $l == *"[tester]"* ]] && echo live || echo fast; }
# Worktrees that have main checked out (the fast lane moves main, so nobody may).
main_checkouts() { git worktree list --porcelain | awk '/^worktree /{w=substr($0, 10)} $0 == "branch refs/heads/main" {print w}'; }
check_no_main_checkout() {
  local w; w="$(main_checkouts | head -1)"
  [[ -z $w ]] || die "main is checked out in $w; switch that checkout to another branch first (the integrator: git switch -C team/batch)"
}
# Commit a file as the new text of the backlog onto main without any checkout, and remove the file.
# <commit>:<path> is where the old text was read (backlog_ref "$(git rev-parse main)"): the new
# commit is built on that commit, and main moves only if it is still there. Otherwise this fails and
# nothing changes, so a newer main is never overwritten with stale text. Callers hold the landing lock.
commit_backlog() {  # <commit>:<path> <file> <commit message>
  local old="${1%%:*}" blob idx tree commit rc=0
  idx="$(mktemp -u)"
  blob="$(git hash-object -w "$2")" && GIT_INDEX_FILE="$idx" git read-tree "$old" \
    && GIT_INDEX_FILE="$idx" git update-index --cacheinfo "100644,$blob,${1#*:}" \
    && tree="$(GIT_INDEX_FILE="$idx" git write-tree)" \
    && commit="$(git commit-tree "$tree" -p "$old" -m "$3")" \
    && git update-ref refs/heads/main "$commit" "$old" || rc=1
  rm -f "$idx" "$2"
  return "$rc"
}
# Commit "[x] <item> DONE(<label>)" marks for the items onto main. Callers hold the landing lock.
mark_done() {  # <label> <item>...
  local label="$1"; shift
  local ref tmp it
  ref="$(backlog_ref "$(git rev-parse main)")"; [[ -n $ref && $# -gt 0 ]] || return 0
  tmp="$(mktemp)"
  git show "$ref" >"$tmp"
  for it in "$@"; do sed -i -E "s/^- \[ \] ${it//./\\.}( |$)/- [x] $it DONE($label)\1/" "$tmp"; done
  if git show "$ref" | cmp -s - "$tmp"; then rm -f "$tmp"; return 0; fi
  commit_backlog "$ref" "$tmp" "chore: mark $* DONE" || die "could not mark $* DONE: main moved although the landing lock was held"
}
# The line of git push's output that says why it failed: the ref's "! [rejected]" line when there is
# one (what follows it only says that the push failed), else the first fatal or error line, else the
# last line.
push_error() {  # stdin: what git push printed
  awk '/^[[:space:]]*$/ || /^hint:/ { next }
       /^ ! / { ref = $0 }
       /^(fatal|error):/ && err == "" { err = $0 }
       { last = $0 }
       END { why = ref != "" ? ref : err != "" ? err : last
             gsub(/[[:space:]]+/, " ", why); sub(/^ (! )?/, "", why); sub(/ $/, "", why); print why }'
}
# Push main to origin. A push that fails is recorded in push-failed for status and the view (when the
# failures began, the commit that could not be pushed, git's reason): a remote that rejects every
# push must not go unnoticed for days. The record ends with a push that works or with origin itself.
push_main() {
  local f out rc=0 since="" old=""; f="$(team_dir)/push-failed"
  git remote get-url origin >/dev/null 2>&1 || { rm -f "$f"; return 0; }
  out="$(timeout 120 git push -q origin main 2>&1)" || rc=$?
  [[ -z $out ]] || tail -3 <<<"$out"
  # git's exit status decides: origin/main need not be a branch this repository tracks.
  if (( rc == 0 )); then rm -f "$f"; return 0; fi
  if (( rc == 124 )); then out="no answer from origin within 120 s"; else out="$(push_error <<<"$out")"; fi
  # The time stays that of the first failure until origin has the commit that failed then (a push
  # made by hand): a failure after that is a new one.
  [[ -f $f ]] && { read -r since; read -r old; } <"$f" || true
  if [[ ! $since =~ ^[0-9]+$ ]] || git merge-base --is-ancestor "$old" origin/main 2>/dev/null; then since="$(date +%s)"; fi
  printf '%s\n%s\n%s\n' "$since" "$(git rev-parse main)" "${out:-git push ended with status $rc}" >"$f"
  echo "auto-team: pushing main failed; it is landed locally and the next landing pushes it"
}
# Run the fast gate in the current checkout, its output going to <log>. A timing flake under load
# fails a different test each run: a failed gate is rerun (GATE_RETRIES times, @gate-retries) before
# it counts as a failure (status 1, after TRIES runs). A real fault fails every run. A function
# named after <log> is given the gate command to run (land-commit's gate_apart).
fast_gate() {  # <log> [<runner>]
  local limit=(); (( GATE_TIMEOUT > 0 )) && limit=(timeout --kill-after=30 "${GATE_TIMEOUT}m")
  TRIES=0
  until "${@:2}" "$SELF" heavy "${limit[@]}" bash -c "$FAST_GATE" >>"$1" 2>&1; do
    (( ++TRIES > GATE_RETRIES )) && return 1
    echo "the fast gate failed; rerunning it to rule out a flake ($TRIES of $GATE_RETRIES)" | tee -a "$1"
  done
  return 0
}
# Whether the page check (@render) is to run for the change from <base> to <head>: for every change
# when the roster names no @render-paths, else for one that touches them (or that git cannot
# compare). Called at the top of a checkout, where the roster's paths mean what they say.
render_wanted() {  # <base> <head>
  [[ -n ${RENDER:-} ]] || return 1
  [[ -n $RENDER_PATHS ]] || return 0
  local paths rc=0; read -ra paths <<<"$RENDER_PATHS"
  git diff --quiet "$1" "$2" -- "${paths[@]}" || rc=$?
  (( rc <= 1 )) || line_refused render-paths "$RENDER_PATHS"
  (( rc ))
}
# Whether an item's own change is one the page check is for. At the top of a checkout, as above.
render_needed() { render_wanted "$(git merge-base main "$1" 2>/dev/null)" "$1" 2>/dev/null; }  # <branch>
# Whether the page check could not run within the last RENDER_AGAIN minutes. The items that need it
# then wait: T land takes the others first, and T wait does not wake anyone for them alone.
render_waits() {  # <team dir>
  local at
  [[ -n ${RENDER:-} ]] || return 1
  at="$(stat -c %Y "$1/render-failed" 2>/dev/null)" || return 1  # no record
  (( $(date +%s) - at < RENDER_AGAIN * 60 ))
}
# Record a @protect or @render-paths line that git does not take, for status and the view (since when,
# the line's paths, git's reason): its error reaches only the agent who ran into it. The record counts
# for as long as the roster has that very line (team-state.py compares the two).
line_refused() {  # <setting> <its paths>
  local paths why f since="" old=""
  read -ra paths <<<"$2"; f="$(team_dir)/refused-$1"
  why="$(git diff --quiet HEAD HEAD -- "${paths[@]}" 2>&1)" && return 0  # it takes the line: it was a commit it could not read
  mkdir -p "${f%/*}"; { read -r since; read -r old; } 2>/dev/null <"$f" || true
  [[ $since =~ ^[0-9]+$ && $old == "$2" ]] || since="$(date +%s)"
  printf '%s\n%s\n%s\n' "$since" "$2" "$(push_error <<<"$why")" >"$f"
}
# The files under a path of the roster's @protect line that <head> changed since it left <base>
# (added, changed, removed or moved away, or only its mode), one per line as it is named, whatever
# is in the name; nothing, and no git call, for a roster without the line. Called at the top of a
# checkout, where the roster's paths mean what they say.
# git's status: it fails on a line it does not take (a path outside the repository), and then
# nothing says the files are as the operator left them, so the caller ends with protect_unread.
protected_in() {  # <base> <head> [<git diff option>...]
  [[ -n ${PROTECT:-} ]] || return 0
  local paths; read -ra paths <<<"$PROTECT"
  git diff --name-only --no-renames -z "${@:3}" "$1...$2" -- "${paths[@]}" | tr '\0' '\n'
}
protect_list() {  # <range> [<git diff option>]: the command that prints every one of them
  local paths; read -ra paths <<<"$PROTECT"
  printf 'git diff --name-only --no-renames%s %s --%s' "${2:+ $2}" "$1" "$(printf ' %q' "${paths[@]}")"
}
protect_unread() {  # <what does not happen now>: after git's error; needs whoami_team
  local ask="T tell ${NAMES[0]} this line"; [[ $MY_KIND != integrator ]] || ask="put this line at the top of the blockers file"
  line_refused protect "$PROTECT"
  die "git does not take the roster's @protect line ($PROTECT): its error is above. Nothing says which files of it are changed, so $1 until the operator has corrected that line: $ask."
}
# Up to five of the names: "a, b and 3 more", and with a command, that it lists them all.
some_of() {  # <the command that lists them all, or ""> <name>...
  local all="$1" s; shift
  printf -v s '%s, ' "${@:1:5}"; s="${s%, }"
  (( $# <= 5 )) || s+=" and $(( $# - 5 )) more${all:+ ($all, at the top of the checkout, lists them all)}"
  printf '%s' "$s"
}
# Whether HEAD (<head>), which has all of main (<base>), changed such a file. Then PFILES names them
# for the one at this checkout, PSHORT for a message to another agent, and PUNDO is how they are
# taken out: a file main has is put back as it is there, one the branch added goes.
protected_found() {  # <base> <head> <what does not happen if git cannot tell>
  [[ -n ${PROTECT:-} ]] || return 1
  local out touched added
  out="$(protected_in "$1" "$2")" || protect_unread "$3"
  [[ -n $out ]] || return 1
  mapfile -t touched <<<"$out"; mapfile -t added < <(protected_in "$1" "$2" --diff-filter=A)
  PFILES="$(some_of "$(protect_list main...HEAD)" "${touched[@]}")"; PSHORT="$(some_of "" "${touched[@]}")"
  if (( ${#added[@]} == 0 )); then PUNDO="git checkout main -- <file>, then commit"
  elif (( ${#added[@]} == ${#touched[@]} )); then PUNDO="git rm <file>, then commit"
  else PUNDO="git checkout main -- <file>; git rm <file> for those main does not have: $(some_of "$(protect_list main...HEAD --diff-filter=A)" "${added[@]}"); then commit"; fi
}
# A record of a check that could not run ends with the roster's @render line: nothing waits for the
# check then. One of a line git refused ends when the roster has another. The three commands that
# land call this once they hold the landing lock.
forget_records() {  # <team dir>
  local s
  [[ -n ${RENDER:-} || ! -e $1/render-failed ]] || rm -f "$1/render-failed"
  for s in protect render-paths; do
    [[ ! -e $1/refused-$s || $(sed -n 2p "$1/refused-$s") == "${RVAL[$s]:-}" ]] || rm -f "$1/refused-$s"
  done
}
# Run a command with the landing lock kept by the shell around it, and not by the command. A process
# the command leaves behind (a preview server, a browser) then holds no later landing up; but if the
# landing itself is killed while the command runs, the next one waits until that has ended, because
# the two would share the checkout. T land and T land-batch run the gate and the page check through
# this. land-commit has a checkout of its own that goes with it, so its gate_apart keeps no lock.
holding() { ( trap : TERM HUP; rc=0; "$@" {lk}>&- || rc=$?; exit "$rc" ); }  # <command...>
# Run the page check in the current checkout the way the fast gate is run: in a heavy slot, under
# @gate-timeout, through <runner...> if one is given, its output added to <log>. AUTO_TEAM_SHOTS
# tells it where its pictures go (<team dir>/shots/<time>-<name>); they are kept only for a finding,
# and RENDER_SHOTS then names the directory. Only the command's own status blames anyone: it is
# written to a file beside the command, where what runs it (heavy, systemd-run, timeout) cannot
# stand in for it. Status 0: the command exited 0, no finding. 1: it exited 1, findings. 2: it could
# not run: any other status of its own, its death by a signal, the time limit, or a wrapper that
# ended before the command did. RENDER_WHY then says why, and render-failed keeps it for status and
# the view (when that began, the command, why, <name>) until a check runs again and ends with 0 or 1.
# It needs RENDER, GATE_TIMEOUT and a checkout of the repository to stand in, no more. doctor calls
# it too, with RENDER_DIR a temporary directory that takes the team's place: its run is no landing,
# so its pictures and a record of its own are not for the team.
render_check() {  # <log> <name> [<runner...>]
  local limit=() t f st from rc=0 own="" last how since="" began
  t="${RENDER_DIR:-$(team_dir)}"; f="$t/render-failed"; st="$t/render-status.$$"; RENDER_WHY=""; began="$(date +%s)"
  RENDER_SHOTS="$t/shots/$began-${2:0:120}"; [[ ! -e $RENDER_SHOTS ]] || RENDER_SHOTS+=".$$"
  (( GATE_TIMEOUT > 0 )) && limit=(timeout --kill-after=30 "${GATE_TIMEOUT}m")
  mkdir -p "$RENDER_SHOTS"; rm -f "$st"; from="$(( $(stat -c %s "$1" 2>/dev/null || echo 0) + 1 ))"
  # The shell around the command says nothing itself (bash's "Killed" for a command that died of a
  # signal would be taken for the command's last line); the command's own output goes on as it was.
  # It outlives the limit's TERM and waits for the command: timeout waits for this shell, so a
  # command that ignores TERM is still there for its KILL 30 s later. And it writes no status for a
  # run the limit ended, however the command took the TERM (one that then exits 0 has not passed).
  # shellcheck disable=SC2016
  AUTO_TEAM_SHOTS="$RENDER_SHOTS" "${@:3}" "$SELF" heavy "${limit[@]}" \
    bash -c 't=; trap "t=1" TERM; exec 3>&2 2>/dev/null; bash -c "$1" 2>&3 3>&-; s=$?; [ -n "$t" ] || echo "$s" >"$2"; exit "$s"' _ "$RENDER" "$st" >>"$1" 2>&1 || rc=$?
  { read -r own <"$st"; } 2>/dev/null || true  # no file: the command did not end by itself
  rm -f "$st"
  if [[ $own != 1 ]]; then rm -rf "${RENDER_SHOTS:?}"; RENDER_SHOTS=""
  elif rmdir "$RENDER_SHOTS" 2>/dev/null; then RENDER_SHOTS=""; fi  # a finding without a picture
  rmdir "$t/shots" 2>/dev/null || true
  if [[ $own == [01] ]]; then rm -f "$f"; return "$own"; fi
  # A run the limit ended has no status of its own: timeout reports 124, or dies of its own KILL
  # (137) with a command that outlived TERM by 30 s. A 137 before the limit was reached is not the
  # limit's: something else ended them all (the kernel or systemd, out of memory, most likely), and
  # the operator is told that, with the command's last line.
  if [[ -z $own ]] && (( GATE_TIMEOUT > 0 )) && (( rc == 124 || (rc == 137 && $(date +%s) - began >= GATE_TIMEOUT * 60) )); then
    RENDER_WHY="it ran longer than $GATE_TIMEOUT minute$( (( GATE_TIMEOUT == 1 )) || echo s)"
  else
    # The last line printed that says something, as one line of plain text (not heavy's own line
    # about waiting for a slot, nor this shell's notice that what it ran through holding or
    # gate_apart was killed, which ends with their own text), and how it ended: the command's
    # status if it has one, else the wrapper's.
    [[ ! $own =~ ^[0-9]+$ ]] || rc="$own"
    last="$(tail -c "+$from" "$1" | awk '{ gsub(/\033\[[0-9;]*[A-Za-z]/, ""); gsub(/[[:cntrl:][:space:]]+/, " "); sub(/^ /, ""); sub(/ $/, "") }
                                         /^auto-team: all [0-9]+ heavy-command slots are busy; waiting for one$/ { next }
                                         /"\$@" \{lk\}>&-( &)?$/ { next }
                                         $0 != "" { last = $0 } END { print substr(last, 1, 300) }')"
    how="status $rc"; (( rc <= 128 )) || how="ended by signal $((rc - 128))"
    RENDER_WHY="${last:-it printed nothing} ($how)"
  fi
  # The time stays that of the first failure, as for a push: how long nothing has landed for it.
  { read -r since <"$f"; } 2>/dev/null || true  # no record yet
  [[ $since =~ ^[0-9]+$ ]] || since="$(date +%s)"
  printf '%s\n%s\n%s\n%s\n' "$since" "$RENDER" "$RENDER_WHY" "$2" >"$f"
  return 2
}
# Run a command in this checkout, which is on a commit and no branch, and take away what it left
# there: the checkout is put back on that commit (the command may have committed or checked out),
# its changes to tracked files go, and so do the files it made that git neither tracks nor ignores.
# What git ignores stays (a build, the node_modules), and so does what was there before: T land
# refuses a checkout with changes to tracked files, but not one with files of the agent's own
# (notes, a .env the project forgot to ignore), and the integrator lands from the main checkout.
leaving_nothing() {  # <command...>
  local -A had=(); local f at rc=0
  at="$(git rev-parse HEAD)"
  while IFS= read -r -d '' f; do had[$f]=1; done < <(git ls-files -z --others --exclude-standard)
  "$@" || rc=$?
  git switch -q --discard-changes --detach "$at"
  while IFS= read -r -d '' f; do
    [[ -n ${had[$f]:-} ]] && continue
    rm -f -- "$f"; rmdir -p --ignore-fail-on-non-empty -- "$(dirname -- "$f")" 2>/dev/null || true
  done < <(git ls-files -z --others --exclude-standard)
  return "$rc"
}
# Append a message to an agent's inbox; its T wait returns on it.
deliver() {  # <from> <agent id> <message>
  locked sh -c 'printf "## from %s (%s)\n%s\n\n" "$1" "$(date -Is)" "$2" >>"$3"' _ "$1" "$3" "$(team_dir)/inbox-$2.md"
}
accept_item() {  # <item> <verb>: drop the item's claim, queue entry and review lock
  local t f coder; t="$(team_dir)"
  f="$(find "$t/ready" -type f -name "*-$1" 2>/dev/null | sort | head -1)"
  coder="$([[ -n $f ]] && sed -n 's/^coder: //p' "$f")"
  rm -rf "${t:?}/claims/$1" "${t:?}/reviewing/$1" "${t:?}/rejects/$1"; [[ -n $f ]] && rm -f "$f"
  echo "[$(date -Is)] $(me) $2 $1${coder:+ from $coder}" >>"$t/log"
}
# The calling session's process: the topmost omp above this shell (omp's helpers are called omp too).
session_pid() {
  local p=$$ top=""
  while p="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"; [[ -n $p && $p -gt 1 ]]; do
    [[ $(ps -o comm= -p "$p" 2>/dev/null) != omp ]] || top="$p"
  done
  echo "$top"
}
run_state() { echo "$RUNS_DIR/$(run_name "$(git rev-parse --show-toplevel)")"; }  # the caller's run: its files' path without the ending
# End this agent's omp session shortly; its runner (auto-omp.sh) starts a fresh session from the
# role goal because the run's .started marker is gone. .ending names the session that is going.
fresh_session() {  # [delay]
  local st pid; st="$(run_state)"
  [[ -e $st.dir ]] || { echo "(not running under auto-omp: no fresh session)"; return 1; }
  pid="$(session_pid)"
  [[ -n $pid ]] || { echo "(no omp process above this shell: no fresh session)"; return 1; }
  rm -f "$st.started"; echo "$pid" >"$st.ending"
  setsid bash -c "sleep ${1:-20}; kill -TERM $pid" </dev/null >/dev/null 2>&1 &
  echo "This session ends in ${1:-20} s; a fresh one starts from your role goal (your claims, branches and inbox carry over). Start nothing new now."
}
session_ending() {  # whether fresh_session has already set the end of the calling session
  local st; st="$(run_state)"
  [[ -e $st.ending && $(<"$st.ending") == "$(session_pid)" ]]
}
maybe_fresh() {  # automatic fresh session after finishing an item (never for the integrator)
  whoami_team
  [[ $MY_KIND != integrator && $FRESH != off && ${AUTO_TEAM_FRESH:-1} != 0 ]] || return 0
  fresh_session 20 || true
}

# ---- model routing (team-route.py has the rules) ----
routed() { python3 -B "$ROUTE_PY" resolve "$ROSTER" "$TEAM_HOME/$(basename "$1")/overrides" \
  "$(git -C "$1" rev-parse --path-format=absolute --git-common-dir)/auto-team" "$2"; }  # <repo> <agent id>
# The work just taken on may call for another model than this session runs on (a rejected item goes to the
# strong tier; @route size:/prio:/area:/tag: lines). Then end the session: the next one starts on it, with the
# claim and inbox intact. Succeeds if it did. It compares with what this session asked for, not with the fallback it
# may have got, so it can't go round in circles.
reroute() {
  local want asked why st own="omp's default model"
  [[ $FRESH != off && ${AUTO_TEAM_FRESH:-1} != 0 && -f ${ROSTER:-} ]] && grep -qE '^[[:space:]]*@(model|route)[[:space:]]' "$ROSTER" || return 1
  st="$RUNS_DIR/$(run_name "$(git rev-parse --show-toplevel)").route"
  # Only if the runner asks the roster (runs started before routing existed don't), and once per target:
  # a session that still isn't on it is worked as it is, not ended again.
  [[ -f $st ]] && grep -q '^ROUTER=.*__route' "${st%.route}.env" 2>/dev/null || return 1
  IFS=$'\x1f' read -r want _ why _ < <(routed "$(main_repo)" "$ME" | tr '\t' '\037')
  asked="$(cut -f4 "$st")"
  [[ ${want:-} != "$asked" ]] || return 1
  [[ ! -e ${st%.route}.rerouted || $(cat "${st%.route}.rerouted") != "$want" ]] || return 1
  echo "This work is routed to ${want:-$own} ($why); this session runs on ${asked:-$own}."
  fresh_session 5 || return 1
  printf '%s\n' "$want" >"${st%.route}.rerouted"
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

unfinished_reviews() {  # <agent id>: the queued items it took with T review and hasn't handed in, oldest first
  local t f item; t="$(team_dir)"
  for f in "$t"/ready/*; do
    if [[ ! -e $f ]] || grep -q '^reviewed-by:' "$f"; then continue; fi
    item="$(sed -n 's/^item: //p' "$f")"
    [[ $(cat "$t/reviewing/$item/owner" 2>/dev/null) != "$1" ]] || echo "$item"
  done
}

# ---- role prompts ----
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

fast_lane_text() {
  if [[ -n $GATEKEEPER ]]; then cat <<EOF
   Items without [stack] or [tester] are the fast lane: the gatekeeper ($GATEKEEPER) lands them on main
   after the fast gate (\`$FAST_GATE\`), so leave them to it unless it asks you for help.
EOF
  else cat <<EOF
   Fast lane first: items without [stack] or [tester] need no live stack. For the reviewed ones,
   \`T land\` (no arguments) takes every reviewed fast item (up to $LAND_MAX), merges them onto main, runs
   the fast gate (\`$FAST_GATE\`) once, moves main, marks them DONE, pushes and accepts them, in one step.
   If the gate fails it narrows the group down itself, lands what passes and names the item at fault:
   reject it with the evidence (or fix main if main is at fault).
EOF
  fi
}
# What the goals of the two who land say about the page check; nothing for a roster without @render.
page_check_text() {  # gatekeeper | integrator
  [[ -n $RENDER ]] || return 0
  local where=""; [[ -z $RENDER_PATHS ]] || where=" (when the change touches $RENDER_PATHS)"
  if [[ $1 == gatekeeper ]]; then cat <<EOF

     After the gate, \`T land\` runs the project's page check$where: an item that
     fails it is FAILED too, and the findings it printed are the evidence to reject with.
   - PAGE CHECK COULD NOT RUN: no item is at fault, so reject nothing. Run the \`T tell\` line it gives
     once and leave the items it held back queued: a later \`T land\` takes them.
EOF
  else cat <<EOF

      Before it moves main, \`T land-batch\` runs the project's page check on the batch$where.
      If it prints findings, main stays: reject the item at fault with the finding, take it out of the
      batch and run \`T land-batch\` again. If it could not run, no item is at fault: reject nothing,
      fix the cause if it is in the repository, else leave it to the operator (the status shows it).
EOF
  fi
}

# What the goals say about the roster's @protect paths: the rule every agent but the integrator has,
# the gatekeeper's line on what T land prints, and the integrator's own; nothing without the line.
protect_text() {  # worker | gatekeeper | integrator
  [[ -n ${PROTECT:-} ]] || return 0
  case "$1" in
    worker) cat <<EOF

- Never change $PROTECT: \`T submit\` and \`T reviewed\` refuse a branch that does. The operator changes them.
EOF
    ;;
    gatekeeper) cat <<EOF

   - PROTECTED: the item changes a file that only the operator may change; run the \`T reject\` line it gives;
EOF
    ;;
    *) cat <<EOF


Never change $PROTECT, and let no work that does onto main: \`T submit\` and \`T reviewed\` refuse a
branch that does, \`T land\` leaves such an item out (PROTECTED: run the \`T reject\` line it gives) and
\`T land-batch\` refuses a batch that does. The operator changes them: put what an item needs of them at
the top of the blockers file.
EOF
    ;;
  esac
}

integrator_goal() {
  local repo="$1" n="${#IDS[@]}" own
  own="\`T todo\` and claim an item yourself. Items tagged [tester] (and any item that
   is mainly editing the backlog, progress or blockers files) are yours alone: the others can't do them,
   so do them before the cycle ends."
  has_builders && own="\`T todo\` lists what you may claim: only items tagged [tester] or [stack]
   while a builder or reviewer is still running (\`T claim\` refuses the rest: they take them). Items
   tagged [tester] are yours alone: the others can't do them, so do them before the cycle ends. For an
   untagged item that only you can do (one that is mainly editing the backlog, progress or blockers
   files), tag it [tester] in the backlog first, then claim it."
  cat <<EOF
# ROLE: integrator (1 of $n agents on this repo; roster name: ${NAMES[0]}${ROLES[0]:+ — ${ROLES[0]}})

You work in the main checkout \`$repo\`, on branch team/batch: never check out main, because the fast lane
(below) moves it while you work. The other $((n - 1)) agents work in git worktrees
named \`$repo-<name>\` on branches \`team/<item>\`. They cannot run containers: you own the container
stack and every gate that needs it. Team tool: \`$SELF\` (below: \`T\`). Always call it by that full path.

The team:
$(team_table)

Every time you finish a step, work in this order:
1. If the main checkout has uncommitted work left by an earlier run, finish it, gate it and commit it.
2. \`T inbox\`: messages from the other agents (auditors' findings, questions). Turn real findings into
   backlog items or a rejection, answer with \`T tell <agent> "<text>"\` when useful, and ignore noise.
3. Review queue (\`T queue\` lists it with each item's lane; \`T next\` shows the oldest note).
$(fast_lane_text)
   The live lane, items tagged [stack] or [tester], goes in batches: the live gates are slow, so run
   them once per batch, not once per item. Batch size: up to about 12 items; when more than
   20 are queued, up to about 25, taking \`reviewed-by:\` entries first, so one gate run covers more work.
   a. If team/batch already holds merged items from an earlier session (\`git log --oneline main..team/batch\`),
      continue that batch: never recreate it, or its work is lost. Its items are the queued ones whose
      branches \`git branch --merged team/batch\` lists. Otherwise \`git switch -C team/batch main\`.
      For each queued item, oldest first: review it
      (\`git log/diff main...<branch>\` and its note), \`git merge --no-ff <branch>\`, where <branch> is the
      entry's \`branch:\` line (resolve conflicts yourself), and run \`make test\`. If the item is wrong or
      \`make test\` fails, undo that merge (\`git reset --hard ORIG_HEAD\`) and \`T reject <item> "<reason>"\`.
      Entries marked \`reviewed-by:\` were already rebased onto main, conflict-resolved, tested with
      \`make test\` and reviewed by another agent on a \`review/<item>\` branch: prefer them, just skim
      them, and run \`make test\` once after merging them rather than after each one.
   b. Run the full live gates ONCE on team/batch: build, stack, integration, isolation, and every browser
      or live check the batch's notes ask for.
   c. If they pass: record each item's evidence in the progress file on team/batch and commit, then
      \`T land-batch <item> <item> ...\` (every item in the batch). It merges any newer main (fast-lane
      landings, already gated) into team/batch, moves main to it, marks those items DONE, pushes and
      accepts them. Then delete the merged \`team/<item>\` and \`review/<item>\` branches and run \`T fresh\`:
      it ends this session and starts a clean one from this goal, so every batch starts small. main only
      ever moves forward to gated commits, and an item's dependants can only be claimed once it is DONE
      on main, so land promptly.$(page_check_text integrator)
   d. If they fail: first check the failure is the batch's. \`git diff --stat main...team/batch -- <the
      failing test> <the code it covers>\`: if no batch item touched them, main already fails it (a
      fast-lane landing skips the live gates). Then don't bisect: file it as a P0 backlog item with the
      failing output and land the batch anyway. Otherwise find the item at fault (rebuild the batch
      without it, or bisect), reject it with the evidence, keep the rest, and run the gates once more.
   e. Time cap: a batch may stay open at most ${BATCH_CAP} minutes (\`T queue\` prints its age). Past that,
      git hooks refuse new item merges into it and any commit on it except a revert or a docs/goals/
      change (no fixing items on the batch), and the autopilot ends your session 30 minutes later (once
      the command you are running has finished), so stop debugging. Take every item that a failing check points at out of the batch and \`T reject\` it
      with the evidence; for a failure no item owns (a flaky or broken live test, the stack itself), add
      a P0 backlog item describing it with the failing output, tagged [stack] if it needs the stack.
      Then land the rest whose gates passed with \`T land-batch\`, and \`T fresh\`. Debugging a live
      failure for hours while a batch waits blocks every dependent item; a builder can fix it instead.
4. If nothing is queued, $own
   The others implement [stack] items too and leave the live check to you, so after [tester] items,
   take only stack work that needs hands-on debugging against the running stack. Check \`T queue\`
   between steps of long work, and start a batch as soon as a few items are waiting, so nobody is
   blocked. A [stack] item arrives with the live checks it needs in its note: run them in the batch
   gate, and reject it with the output if they fail.
5. CI (GitHub Actions) belongs to the other agents: don't debug CI yourself. If a run on main fails, note
   the run id and failing job in the progress file so someone can claim the CI item, and keep gating.
6. If there is nothing to gate, nothing to claim and your inbox is empty, run \`T wait\` (it returns as
   soon as something arrives, or after 5 minutes) and start again from 1.

$(host_rule)

$(leaked_key_integrator)$(protect_text integrator)

Only you edit the backlog, progress and blockers files and tag milestones (\`T land\` and \`T land-batch\`
mark items DONE for you). Commit your edits to them on team/batch and land them with \`T land-batch\`,
which needs no item for that; \`land-commit\` is the operator's and is refused. Subagents are disabled:
the plan allows $n agents in total and the team uses all of them. Never stop to ask questions.
Stop only when the backlog is finished, the queue is empty and the project's Definition of Done is met.
EOF
}

host_rule() {
  cat <<'EOF'
- NEVER use sudo, su, pkexec or any other way to act as root, and never change the host: no
  setenforce or SELinux changes, no chmod/chown outside the repo, no packages, no system services or
  files under /etc or /usr. If the host blocks you (podman, user namespaces, SELinux, permissions),
  stop debugging it: record the exact error as a blocker and work on something else. The machine's
  owner fixes the host.
EOF
}

# A leaked key: git keeps every commit and landing pushes them all, so a commit that deletes the key
# doesn't help. The commit has to go, and the owner has to replace the key.
leaked_key_worker() {
  cat <<EOF
- A key, password or token in any commit of a branch (the secret scan in the fast gate fails, or you see
  one) is a LEAK, even if a later commit deletes it: landing would push every commit. Never land it,
  never fix it with another commit, and never write the value in a note, message, commit or log: give
  the file, the commit and the kind of key.
  - Reviewing or landing it: don't fix it yourself. If you are on review/<item>, run
    \`git switch --detach main && git branch -D review/<item>\`; then \`T reject <item> "leaked key:
    <file>, <commit>, <kind>; squash it out, see the leaked key rule"\`.
  - It is your item: on team/<item>, \`git rebase main\`, \`git reset --soft main\` (your work stays staged,
    its old commits leave the branch), take the key out of the files (read it from the environment or
    use an obvious placeholder), \`git add\` them, commit once, rerun the scan (it is part of the fast
    gate, \`$FAST_GATE\`), then \`T submit\`. If you
    had pushed the branch, \`git push origin --delete team/<item>\` first.
  - If it could be a real key, before you submit or reject: \`T tell ${NAMES[0]} "leaked key: <kind>, <file>,
    <commit>, pushed or not: the owner must replace it"\`. Never use, test or replace a key yourself.
  - If it is certainly fake (a test fixture), prefer a value the scan accepts. Otherwise allow that exact
    string in the scanner's config and say so in your submit note; never allow a path, a rule or a wide
    pattern, and never skip the scan.
EOF
}

leaked_key_integrator() {
  cat <<'EOF'
Leaked keys: a key, password or token in any commit is a leak, even if a later commit deletes it, because
landing pushes every commit. Never write its value anywhere: give the file, the commit and the kind.
- `T land-batch` pushes without running the fast gate, so if the repo has a secret scan, run it on
  team/batch before landing.
- In a batch: don't `git revert` the item, that keeps the commit. `T reject` it ("leaked key: <file>,
  <commit>, <kind>; squash it out, see the leaked key rule"), then rebuild the batch without it:
  `git switch -C team/batch main`, merge the other items again and rerun the gates.
- Already on main: never rewrite main or force-push. Remove the key from the files in a new commit, and
  allow only that one finding in the scanner's ignore list, so the gate works again.
- Every leak that could be real, yours or reported by another agent: add it at the top of the blockers
  file, with whether it was pushed, as "the owner must replace this key". Replacing it is the owner's
  job: never use, test or replace a key yourself, and leave the entry open until the owner says it's done.
EOF
}

worker_rules() {
  cat <<EOF
Rules:
$(host_rule)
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
  your submit note.$(protect_text worker)
$(leaked_key_worker)
- One item per session: \`T submit\`, \`T reviewed\`, \`T reject\` and \`T audited\` end this session about
  20 s later and start a fresh one from this goal, so send any \`T tell\` before running them. Your
  claims, branches, worktree and inbox carry over.
- Never check out main (\`git switch main\`): branch from it (\`git switch -c team/<item> main\`) instead.
- Subagents are disabled. Never stop to ask questions.
EOF
}

claim_steps() {  # the claim-and-build steps, numbered from $1
  local a="$1"
  cat <<EOF
$a. \`T todo\` lists the items you can claim now: open, unclaimed, every \`needs:\` item DONE on main, and
   its area not at the team's cap, in the order of your lanes and highest priority first within a lane.
   Claim the first one (\`T claim <item>\`). \`T claim\` refuses an item while an earlier lane of yours
   has one you could claim (areas outside your lanes come last), [tester] items, items whose needs
   aren't DONE and areas at the cap: pick another. It prints the item and, when the repo has one, the
   brief for its area: work the item as that specialist.
   Items tagged [stack] are yours too: write the code, unit tests and any live/integration/e2e tests
   without running containers (run the ones that need no stack yourself), and in the submit note give the integrator the exact live commands to run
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
  id="${IDS[i]}"; kind="${KINDS[i]}"; lanes="$(lanes_text "${LANES[i]}")"; dir="$(agent_dir "$repo" "$id")"
  cat <<EOF
# ROLE: $id — $kind (one of ${#IDS[@]} agents on this repo)

${ROLES[i]:+Your job: ${ROLES[i]}.
}$(if [[ ${LANES[i]} == '*' ]]; then echo "You are a generalist: you take the highest-priority item in any area, and the brief \`T claim\` prints
for its area tells you how to work it. Use other modules through their API contracts and the repo map
rather than reading them wholesale."; else echo "Your lanes (backlog areas, in the order you take them): $lanes. Work mainly in your lanes' modules; use other modules through
their API contracts and the repo map rather than reading them wholesale."; fi)

You work in the git worktree \`$dir\`. The integrator (${NAMES[0]}) works in \`$repo\` (branch main),
owns the container stack, merges your branches and runs the live gates. Team tool: \`$SELF\`
(below: \`T\`). Always call it by that full path. \`T tell <agent> "<text>"\` messages another agent
(\`T tell ${NAMES[0]} ...\` reaches the integrator).

The team:
$(team_table)

$(worker_rules)

Loop:
1. \`T inbox\`: if an item was rejected, fix it on its branch first and resubmit it; act on other messages.
   Then \`T mine\`: a claim of yours that isn't queued is unfinished work from an earlier session; switch
   to its branch \`team/<item>\` and finish it before claiming anything new. An unfinished review it lists
   comes first too: \`T review\` hands you that one again.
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
    gatekeeper)
      cat <<EOF
2. If \`T queue\` shows any [fast] item marked reviewed, run \`T land\` with no arguments. It takes every
   reviewed [fast] item (oldest first, up to $LAND_MAX), merges them onto main in your worktree, runs the
   fast gate (\`$FAST_GATE\`) ONCE for the whole group in a CPU slot, moves main forward, marks them DONE,
   pushes and accepts them. Don't land items one at a time: every gate run costs 10+ minutes. If the
   gate fails, \`T land\` narrows the group down itself and lands what passes. Then act on what it prints:
   - CONFLICT: run the \`T reject\` line it gives;$(protect_text gatekeeper)
   - FAILED (an item fails the gate alone): read the failure; if the item is at fault,
     \`T reject <item> "<the exact failing test and output>"\` (a secret scan failure: the leaked key
     rule above); if main or a flake is, rerun \`T land\`
     once, and if it persists, \`T tell ${NAMES[0]}\` the evidence.$(page_check_text gatekeeper)
   Never land a [live] item: those need the integrator's live stack.
3. Only if no [fast] item is reviewed yet, review the oldest one yourself (\`T review\`, then \`T reviewed\`), so
   the lane keeps moving.
4. Otherwise run \`T wait\` and go back to step 1.
You keep main moving and green: never build backlog items, and change an item's code only for a small
review fix. Stop only when \`T todo\` says the backlog is finished and the queue has no [fast] items.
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
    gatekeeper) cat <<'EOF'
This agent is the gatekeeper. It lands reviewed fast-lane items on main with T land, which runs the
fast gate, and rejects items that conflict or fail it. Flag:
- landing an item tagged [stack] or [tester] (those need the integrator's live stack);
- rerunning a failing gate over and over instead of narrowing it down and rejecting with evidence;
- rewriting items' code beyond small review fixes, or building backlog items itself;
- reviewed fast items sitting in the queue while it does something else.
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
  local id="${1#"$REPO"}"; id="${id#-}"
  habit_settings "$REPO" || true  # the start has said what it leaves out
  AUTO_OMP_REMIND="$CARD" AUTO_OMP_REMIND_EVERY="$CARD_EVERY" AUTO_OMP_LOOKUPS="$LOOKUPS" \
  AUTO_OMP_ROUTER="$(printf '%q ' "$SELF" __route "$REPO" "${id:-tester}")" \
  AUTO_OMP_AGENTS=1 AUTO_OMP_CONFIG="$TEAM_HOME/$(basename "$REPO")/omp.yml" "$AUTO_OMP" start "$1" "@$2" 2>&1 | grep "^Started" || true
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
find_agent() {  # <agent>: sets WHO (roster index), AGENT_DIR and RUN, or dies
  local i
  for i in "${!IDS[@]}"; do
    [[ $1 == "${IDS[i]}" || $1 == "${NAMES[i]}" ]] || continue
    WHO="$i"; AGENT_DIR="$(agent_dir "$REPO" "${IDS[i]}")"; RUN="$(run_name "$AGENT_DIR")"; return 0
  done
  die "no agent '$1' in this team (agents: ${NAMES[*]})"
}
team_log() { echo "[$(date -Is)] $*" >>"$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team/log"; }
# Whether an agent is calling: each one runs in a tmux server of its own, which auto-omp.sh names
# after its run (run_name), and what it starts inherits that. The view's server has another name.
by_agent() { [[ ${TMUX:-} == */auto-omp-* ]]; }
# The operator's steering commands (add, wontfix, land-commit) change main from outside the team,
# so they do what a landing does: nobody has main checked out, and the landing lock is held until
# the command ends.
steer() {  # <repo>
  load_team "$(repo_root "$1")"; cd "$REPO"
  local t; t="$(team_dir)"; mkdir -p "$t"
  check_no_main_checkout
  exec {lk}>"$t/.land.lock"
  flock -n "$lk" || { echo "waiting for the landing lock (a landing is in progress)..."; flock "$lk"; }
}
# land-commit's gate and doctor's page check run apart from the script: in a session of their own, so
# that all of it can be stopped; without the landing lock, so that a gate which hangs or leaves a
# process behind can't block later landings; and as a job the script waits for, because bash acts on
# a signal at once while it waits for a job, but only after a foreground command has ended.
gate_apart() {  # <command...>
  local rc=0
  setsid "$@" {lk}>&- &
  GATE_PID=$!
  wait "$GATE_PID" || rc=$?
  GATE_PID=""
  return "$rc"
}
end_apart() {  # stop what gate_apart still runs, if anything: TERM, then KILL after 10 s
  local sig i
  [[ -n $GATE_PID ]] || return 0
  # By the session, not the process group: timeout, which T heavy runs, moves to a group of its own.
  for sig in TERM KILL; do
    pkill "-$sig" -s "$GATE_PID" || break  # nothing is left of it
    for ((i = 0; i < 100; i++)); do pgrep -s "$GATE_PID" >/dev/null || break 2; sleep 0.1; done
  done
}
# However land-commit ends (also on INT, TERM and HUP), a gate still running is stopped first and
# then the temporary checkout goes away.
drop_land_checkout() {
  trap '' INT TERM HUP  # a second signal must not cut this short
  end_apart
  cd "$REPO" || return 0
  git worktree remove --force "$LAND_WT" 2>/dev/null || true
  rm -rf "$LAND_WT"; git worktree prune || true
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

# ---- doctor ----
# What has to hold before a team starts. One line per check: "ok", "warn" or "FAIL", what was checked
# and, when it isn't ok, how to fix it.
DOCTOR_FAILS=0
doc() {  # <ok|warn|FAIL> <text>
  printf '%-4s  %s\n' "$1" "$2"
  [[ $1 != FAIL ]] || DOCTOR_FAILS=$((DOCTOR_FAILS + 1))
}
# The paths of a roster line, each as git takes it at a landing: FAIL for one it refuses, warn for
# one that names no file on main. Status 1 if it printed a line. (git diff and not git ls-tree, which
# reads no patterns; from the empty tree, so that every file on main is a change.)
doctor_paths() {  # <check> <setting> <what a path that git refuses does>
  local entry paths i none why rc said=0
  none="$(git hash-object -t tree /dev/null)"; read -ra paths <<<"${RVAL[$2]:-}"
  for i in "${!paths[@]}"; do
    entry="${paths[i]}"; rc=0
    if [[ $entry == \#* ]]; then
      doc warn "$1: '${paths[*]:i}' on the roster's @$2 line is read as paths: a # starts no comment there; take it out"
      return 1
    elif [[ $entry == /* ]]; then
      # git takes the full path of a file in the checkout it runs in, but the agents have checkouts of their own.
      rc=128; why="it starts at the root of this machine"
    else
      why="$(git diff --quiet "$none" main -- "$entry" 2>&1)" || rc=$?
      [[ -z $why ]] || why="$(push_error <<<"$why")"
    fi
    if (( rc > 1 )); then
      doc FAIL "$1: git does not take '$entry' on the roster's @$2 line ($why), so $3; write each path from the top of the repository, like docs/design/"
      said=1
    elif (( rc == 0 )); then
      doc warn "$1: '$entry' on the roster's @$2 line matches no file on main; correct it, unless its files are still to come (a first approved picture)"
      said=1
    fi
  done
  return "$said"
}
# Ask team-render.py which browser it draws with, as the @render command would run: ASKED is the
# status and SAID the browser's path and version, or why there is none.
# shellcheck disable=SC2016
ask_browser() {  # <the settings before the command> [<runner...>]
  local got=""
  # It ends its browser when it is interrupted, and then exits by itself, which bash takes for no
  # interruption: doctor's own traps tell that from a signal that only the question had.
  trap 'got=130' INT; trap 'got=143' TERM; trap 'got=129' HUP
  ASKED=0; SAID="$("${@:2}" bash -c "$1"'python3 -B "$0" browser' "$HERE/team-render.py" 2>&1)" || ASKED=$?
  trap - INT TERM HUP
  [[ -z $got ]] || exit "$got"
  (( ASKED <= 128 )) || SAID="team-render.py was ended by signal $((ASKED - 128)) before it could say (out of memory, most likely)"
}
# The roster's @render command as far as it can be told without running it, and its @render-paths. It
# is looked at as the team's landings run it, whoever runs doctor: with the agents' PATH, and without
# an AUTO_TEAM_CHROME that only the caller's shell has. What only that shell has gets a line of its own.
# shellcheck disable=SC2016
doctor_render() {
  local command="${RVAL[render]}" rest sets="" word why="" with="" mine="" own path="${AGENT_PATH//%h/$HOME}" as
  local set='^[A-Za-z_][A-Za-z0-9_]*=([^[:space:]"'\'']|"[^"]*"|'\''[^'\'']*'\'')*[[:space:]]+'
  # What stands before the command is its environment (AUTO_TEAM_CHROME=/opt/chromium python3 ...).
  rest="$command"; while [[ $rest =~ $set ]]; do sets+="${BASH_REMATCH[0]}"; rest="${rest:${#BASH_REMATCH[0]}}"; done
  read -r word _ <<<"$rest"
  as=(env -u AUTO_TEAM_CHROME "PATH=$path")
  if [[ ! $word =~ ^[A-Za-z0-9_@%+.,:/-]+$ ]]; then
    :  # quotes, a variable, a group: what the shell makes of it shows only when it runs (--gate)
  elif [[ $word == */* && $word != /* ]]; then
    case "$(git ls-tree main -- "${word#./}" 2>/dev/null)" in
      100755\ *|120000\ *) ;;
      100644\ *) why="$word is on main but may not be run; name what runs it first (bash $word), or make it executable (git update-index --chmod=+x $word) and commit that" ;;
      *) why="main has no file $word; commit it there, or correct the line" ;;
    esac
  elif [[ ! $(type -t "$word") =~ ^(builtin|keyword)$ ]] && ! "${as[@]}" bash -c "$sets"'type -P -- "$0"' "$word" >/dev/null 2>&1; then
    if [[ $word == /* ]]; then why="there is no program $word"
    else
      why="there is no program $word on the agents' PATH ($path)${sets:+ with the settings before it}"
      if own="$(bash -c "$sets"'type -P -- "$0"' "$word" 2>/dev/null)"; then
        mine="your shell finds $word at $own, on a PATH the agents do not have; install it where they look, or give its directory in the line (@render PATH=${own%/*}:\$PATH $word ...)"
      fi
    fi
    why+="; install it, or correct the line"
  fi
  # What is wrong comes before the command: a handoff that gives up on this line shows only its start.
  if [[ -n $why ]]; then
    why="cannot start: $why"
  elif [[ $command == *team-render.py* ]]; then
    ask_browser "$sets" "${as[@]}"
    if (( ASKED == 0 )); then with=", and draws with $SAID"; else why="no browser to draw with: ${SAID#team-render: }"; fi
    if [[ $sets == *AUTO_TEAM_CHROME=* ]]; then :
    elif (( ASKED == 0 )); then
      [[ -z ${AUTO_TEAM_CHROME:-} ]] || mine="your shell's AUTO_TEAM_CHROME ($AUTO_TEAM_CHROME) is not used by the team's check, which draws with $SAID; to have it used, begin the @render line with AUTO_TEAM_CHROME=$(printf '%q' "$AUTO_TEAM_CHROME")"
    elif [[ -n ${AUTO_TEAM_CHROME:-} || $PATH != "$path" ]]; then
      ask_browser "$sets"
      (( ASKED )) || mine="only your shell finds a browser that starts ($SAID): the agents have neither its PATH nor its AUTO_TEAM_CHROME; begin the @render line with AUTO_TEAM_CHROME=$(printf '%q' "${SAID% *}")"
    fi
  fi
  [[ -z $why ]] || doc FAIL "render: ${why%.}. The roster's @render command is '$command'"
  [[ -z $mine ]] || doc warn "render: $mine"
  if doctor_paths render render-paths "the page check runs at every landing, whatever it changes" && [[ -z $why ]]; then
    doc ok "render: '$command' runs at every landing${RVAL[render-paths]:+ that changes ${RVAL[render-paths]}}$with"
  fi
}
doctor_protect() {  # the roster's @protect paths
  local paths n
  doctor_paths protect protect "no T submit, no T reviewed and no landing of the team goes through" || return 0
  read -ra paths <<<"${RVAL[protect]}"
  n="$(git diff --name-only --no-renames "$(git hash-object -t tree /dev/null)" main -- "${paths[@]}" | wc -l)"
  doc ok "protect: only you change ${RVAL[protect]} ($n file$( (( n == 1 )) || echo s) on main)"
}
doctor_habits() {  # the roster's @remind and @lookups
  local what="the general card"
  if ! habit_settings "$1"; then doc FAIL "habits: $HABITS_WHY"; return; fi
  if [[ -n $CARD ]]; then
    [[ $CARD == general ]] || what="$CARD"
    doc ok "reminder: $what ends every agent's goal and comes back every $CARD_EVERY tool results"
  elif [[ -n ${RVAL[remind-every]:-} ]]; then
    doc warn "reminder: @remind-every does nothing without an @remind line"
  fi
  [[ -z $LOOKUPS ]] || doc ok "lookups: cat, grep, find and the like are refused in bash in favour of omp's read, grep and glob"
}
# Run the roster's page check on main, in the worktree where the gate has just run, as a landing does
# but for the landing: nothing is blamed or landed, and its pictures go with <temporary directory>.
# It has the agents' PATH, and no AUTO_TEAM_CHROME of the caller's shell, as at the team's landings.
# A run that works ends the record of one that could not (render-failed), if it was the command the
# team's landings run; one that could not run leaves the record as the landing made it.
doctor_page_check() {  # <worktree> <temporary directory> <the gate failed: 0 | 1> <file to keep its output in, or "">
  local log="$2/log" rc=0 record live what kept="" cleared="" path="${AGENT_PATH//%h/$HOME}" ran
  record="$(team_dir)/render-failed"; live="$TEAM_HOME/$(basename "$repo")/roster"
  RENDER="${RVAL[render]}"; GATE_TIMEOUT="$limit"; RENDER_DIR="$2"
  what="${RVAL[render-paths]:+ that changes ${RVAL[render-paths]}}"
  : >"$log"
  cd "$1" || return 0
  leaving_nothing render_check "$log" main gate_apart env -u AUTO_TEAM_CHROME "PATH=$path" || rc=$?
  cd "$repo" || return 0
  if [[ -n $4 ]]; then cp "$log" "$4"; kept=" All it printed is in $4."; fi
  if (( rc < 2 )) && [[ -e $record ]] && [[ ! -f $live || $(roster_value "$live" render) == "$RENDER" ]]; then
    rm -f "$record"; cleared="; status no longer shows that it could not run"
  fi
  if (( rc == 0 )); then doc ok "page check: '$RENDER' finds nothing on main$cleared"; return 0; fi
  (( ! $3 )) || kept=" The gate failed before it: if the check uses what the gate builds, look there first.$kept"
  [[ ! -s $log ]] || kept+=" Its last lines:"
  # The outcome and the reason come before the command, as in doctor_render.
  ran="It ran '$RENDER' with the agents' PATH ($path)"
  if [[ -n ${AUTO_TEAM_CHROME:-} ]]; then ran+=" and without your shell's AUTO_TEAM_CHROME."; else ran+="."; fi
  if (( rc == 1 )); then
    doc FAIL "page check: found problems on main$cleared; fix main first, because every landing$what is refused while they are there. $ran$kept"
  else
    doc FAIL "page check: could not run on main: $RENDER_WHY; until it runs, no landing$what goes through. $ran$kept"
  fi
  tail -5 "$log" | sed 's/^/      /'
}
# Status 1 if a check is FAIL. The body is a subshell: it changes directory and loads a roster that
# need not be the recorded team's.
doctor_checks() (  # <repo> <roster file or ""> <none | gate | handoff: also run the fast gate, or the gate and the handoff's checks>
  repo="$1"; roster="$2"; mode="$3"; agents=(); stack=0
  # The roster's path may be relative to where the command was run.
  [[ -z $roster ]] || roster="$(realpath "$roster")"
  cd "$repo" || exit 1
  # The team starts from main as it is committed: what is only in the checkout would be left behind.
  if [[ $mode == handoff ]]; then
    branch="$(git symbolic-ref --short -q HEAD)" || branch=""
    dirty="$(git status --porcelain)"
    if [[ -z $branch ]]; then
      doc FAIL "tree: the main checkout is on no branch (a detached HEAD); the team starts from main, so commit there and switch back (git switch main)"
    elif [[ $branch != main ]]; then
      doc FAIL "tree: the main checkout is on branch $branch; the team starts from main, so commit there and switch back (git switch main)"
    elif [[ -n $dirty ]]; then
      more=""; (( $(wc -l <<<"$dirty") <= 5 )) || more=" and more"
      doc FAIL "tree: uncommitted or untracked files in the main checkout; commit them, remove them or name them in .gitignore: $(head -5 <<<"$dirty" | cut -c4- | paste -sd' ' -)$more"
    else
      doc ok "tree: the main checkout is on main with nothing uncommitted"
    fi
  fi
  if [[ -n $roster ]]; then
    load_roster "$roster"; roster_settings "$roster"
    for i in "${!IDS[@]}"; do agents+=("${NAMES[i]}:${KINDS[i]}:${LANES[i]}"); done
  else
    roster_settings /dev/null  # no roster, so no settings, whatever the caller had loaded
    doc warn "roster: none given and no team is recorded for this repo, so lanes and @needs were not checked (pass @roster-file)"
  fi

  ref="$(backlog_ref)"
  # A handoff is for one cycle ('architect' records which it told the agent to write): an older
  # cycle still open on main must not pass for work that was never written.
  pin="$TEAM_HOME/$(basename "$repo")/handoff-cycle"
  if [[ $mode == handoff && -s $pin ]]; then
    want="$(<"$pin")"; have="${ref#main:docs/goals/cycle-}"; have="${have%%/*}"
    if [[ $have == "$want" ]]; then
      doc ok "cycle: the newest backlog on main is that of cycle $want, the one that was to be written"
    else
      doc FAIL "cycle: cycle $want was to be written, and the newest docs/goals/cycle-N on main is not docs/goals/cycle-$want with a BACKLOG.md${have:+ (the newest backlog there is that of cycle $have)}; commit GOAL.md and BACKLOG.md in docs/goals/cycle-$want on main, with ids from c$want-001, and leave no later cycle-N directory there"
    fi
  fi
  if [[ -z $ref ]]; then
    doc FAIL "backlog: no docs/goals/cycle-N/BACKLOG.md on main, so the agents would have nothing to claim; write one with lines like '- [ ] c1-001 (area, M, P0): Title — acceptance' and commit it on main"
  else
    # A start may get its goal as text, so a backlog without a GOAL.md is not held against it here (-2),
    # and neither is a line in another form than the planner's that the team reads all the same (0).
    # A handoff is held to both: the team it starts gets the GOAL.md, and nobody reads the backlog first.
    seen=0; format=0; gsize="$(goal_size "$ref")"; strict=0
    if [[ $mode == handoff ]]; then strict=1; elif (( gsize < 0 )); then gsize=-2; fi
    while IFS= read -r l; do
      if [[ $l == stack\ * ]]; then stack="${l#stack }"; else doc "${l%% *}" "${l#* }"; fi
      [[ ${l#* } != backlog:* ]] || seen=1
      [[ ${l#* } != "backlog format:"* ]] || format=1
    done < <(git show "$ref" | python3 -B "$BACKLOG_PY" doctor "${ref#main:}" "$gsize" "$strict" "${agents[@]}")
    # No verdict means the helper stopped on the file, and silence must not read as a pass. The same
    # for the lines' format, which it always gives a line about: it is what a handoff rests on.
    if (( ! seen )); then
      doc FAIL "backlog: could not be read: ${ref#main:} on main must be UTF-8 text with '- [ ] <id> (<area>, <size>, <priority>): <title>' lines (the error is above)"
    elif (( ! format )); then
      doc FAIL "backlog format: the check of ${ref#main:} did not finish, so nothing says the team can read every line of it; the error is above (in a terminal, or in the log of whoever ran this), and it is one of team-backlog.py or of python3 on this machine rather than a line to fix: put that right and run this again"
    fi
  fi

  # A dry run asks origin whether it would take main, without sending anything. The repo's pre-push
  # hook is left out: it is the project's own check and may take longer than the limit.
  if ! url="$(git remote get-url --push origin 2>/dev/null)"; then
    url=""
    doc warn "push: no remote 'origin', so what the team lands stays on this machine (git remote add origin <url>)"
  elif out="$(GIT_TERMINAL_PROMPT=0 timeout 30 git push --dry-run --no-verify origin main 2>&1)"; then
    doc ok "push: 'git push --dry-run origin main' works ($url)"
  else
    rc=$?
    if (( rc == 124 )); then out="no answer from origin within 30 s"; else out="$(push_error <<<"$out")"; fi
    doc FAIL "push: 'git push --dry-run origin main' failed: ${out:-git ended with status $rc}; fix the remote or its credentials, or nothing the team lands leaves this machine"
  fi
  # GitHub refuses a push that adds or changes a workflow file unless the token has the workflow
  # scope, which a dry run doesn't show: from that commit on, every push of main is rejected.
  if [[ $url =~ ^https://([^/@]*@)?github\.com/ && -n $(git ls-tree --name-only main .github/workflows/ 2>/dev/null) \
        && $(git config --get-urlmatch credential.helper "$url" 2>/dev/null) == *"gh auth git-credential"* ]]; then
    if ! type -P gh >/dev/null; then
      doc warn "workflow scope: main has workflow files and git pushes with gh's token, but gh is not on PATH, so the token's scopes were not checked"
    else
      out="$(timeout 15 gh auth status --hostname github.com 2>&1 | grep -m1 'Token scopes:' || true)"
      if [[ -z $out ]]; then
        doc warn "workflow scope: 'gh auth status' shows no token scopes (not logged in, or a token without scopes), so they were not checked"
      elif [[ $out == *workflow* ]]; then
        doc ok "workflow scope: gh's token may push main's workflow files"
      else
        doc FAIL "workflow scope: main has files under .github/workflows/ and gh's token lacks the 'workflow' scope, so GitHub rejects every push that carries a change to them; run: gh auth refresh -s workflow"
      fi
    fi
  fi

  if (( stack > 0 )); then
    if out="$(timeout 10 docker info 2>&1)"; then
      doc ok "docker: 'docker info' works (open [stack] items: $stack)"
    else
      out="$(grep -v '^[[:space:]]*$' <<<"$out" | tail -1 || true)"
      doc FAIL "docker: open items tagged [stack]: $stack, and 'docker info' failed: ${out:-no answer within 10 s}; start Docker, or give this user access to it"
    fi
  fi

  if [[ -n $roster ]]; then
    needs="${RVAL[needs]:-}"; read -ra tools <<<"${needs%%#*}" || true
    for tool in "${tools[@]}"; do
      if type -P "$tool" >/dev/null; then doc ok "tools: $tool is on PATH"
      else doc FAIL "tools: '$tool' (@needs in the roster) is not on PATH; install it before the start, or every agent that misses it installs its own"; fi
    done
    [[ -z ${RVAL[render]:-} ]] || doctor_render
    [[ -z ${RVAL[protect]:-} ]] || doctor_protect
    doctor_habits "$repo"
  fi

  if [[ $mode != none ]]; then
    gate="${RVAL[fast-gate]:-make test}"; st="$TEAM_HOME/$(basename "$repo")"
    limit="$((10#${RNUM[gate-timeout]:-0}))"; (( limit > 0 )) || limit=15
    # A handoff starts a team nobody watches, so its commands get the PATH the agents' units run
    # with, whoever runs doctor: a gate that passes only from a login shell fails for the team. (The
    # page check has that PATH in either mode: it is what ends the team's alert.)
    # All they print is kept, for whoever has to fix what they fail.
    as=(); with=""; kept=""
    if [[ $mode == handoff ]]; then
      as=(env "PATH=${AGENT_PATH//%h/$HOME}"); with=" with the agents' PATH (${AGENT_PATH//%h/$HOME})"
      mkdir -p "$st"; rm -f "$st"/handoff-{gate,render,check}.log
      kept=" All it printed is in $st/handoff-gate.log."
    fi
    run=("${as[@]}" bash -c); gate_failed=0
    # A worktree of its own: the main checkout may be mid-edit, and the gate must see what main has.
    wt="$(mktemp -d)"; tmp=""; GATE_PID=""
    trap 'trap "" INT TERM HUP; end_apart; cd "$repo"; git worktree remove --force "$wt" >/dev/null 2>&1; rm -rf "$wt" ${tmp:+"$tmp"}' EXIT
    if ! out="$(git worktree add -q --detach "$wt" main 2>&1)"; then
      doc FAIL "gate: could not check out main in a temporary worktree: $(tail -1 <<<"$out")"
    else
      if [[ -f $repo/.env ]]; then cp "$repo/.env" "$wt/.env"; fi
      if out="$(cd "$wt" && timeout --kill-after=30 "${limit}m" nice -n 10 "${run[@]}" "$gate" 2>&1)"; then
        doc ok "gate: '$gate' passes on main"
      else
        rc=$?; why="failed"; gate_failed=1
        if (( rc == 124 || rc == 137 )); then why="ran longer than $limit minutes"; fi
        doc FAIL "gate: '$gate' $why on main$with; fix main first, because every landing runs this gate.$kept Its last lines:"
        tail -5 <<<"$out" | sed 's/^/      /'
      fi
      [[ $mode != handoff ]] || printf '%s\n' "$out" >"$st/handoff-gate.log"
      if [[ -n ${RVAL[render]:-} ]]; then
        # Interrupted, it is stopped at once and leaves nothing: these end the subshell, and that runs the trap above.
        trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP
        tmp="$(mktemp -d)"; exec {lk}</dev/null  # no landing lock is held here for gate_apart to close
        page_log=""; [[ $mode != handoff ]] || page_log="$st/handoff-render.log"
        doctor_page_check "$wt" "$tmp" "$gate_failed" "$page_log"
        trap - INT TERM HUP
      fi
      # The project's own check, where the gate ran. Its file is the operator's: a check changed
      # by the one whose work it checks proves nothing.
      if [[ $mode == handoff && -n ${RVAL[handoff-check]:-} ]]; then
        hcheck="${RVAL[handoff-check]}"; seal="$st/handoff-seal"; sealed=""; path=""
        if [[ -f $seal ]]; then read -r sealed path <"$seal" || true; fi
        if [[ -n $path ]] && ! git diff --quiet "$sealed" main -- "$path"; then
          out="not run: $path was changed since the operator's commit ${sealed:0:12}"
          doc FAIL "handoff check: $path was changed since the operator's commit ${sealed:0:12}; restore it (git checkout $sealed -- $path) and commit"
        elif out="$(cd "$wt" && timeout --kill-after=30 "${limit}m" nice -n 10 "${run[@]}" "$hcheck" 2>&1)"; then
          doc ok "handoff check: '$hcheck' passes on main"
        else
          rc=$?; why="failed"
          if (( rc == 124 || rc == 137 )); then why="ran longer than $limit minutes"; fi
          doc FAIL "handoff check: '$hcheck' $why on main$with; fix on main what it reports, and leave the check as it is. All it printed is in $st/handoff-check.log. Its last lines:"
          tail -5 <<<"$out" | sed 's/^/      /'
        fi
        printf '%s\n' "$out" >"$st/handoff-check.log"
      fi
    fi
  fi
  (( DOCTOR_FAILS == 0 ))
)

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    [[ $# -ge 2 ]] || die "usage: $0 start <repo> <goal-text | @goal-file> [coders | @roster-file]"
    repo="$(repo_root "$1")"; goal="$2"; spec="${3:-}"
    name="$(basename "$repo")"
    mkdir -p "$TEAM_HOME/$name"
    # The goal and the roster are written beside the recorded ones and replace them only once
    # nothing can refuse the start any more: a refused start leaves a running team as it was.
    dest="$TEAM_HOME/$name/roster"; new="$dest.new"; newgoal="$TEAM_HOME/$name/goal.md.new"
    # sf is start-failed once this start has written it (below): a start that ends early says so in it.
    sf=""
    start_ended() {  # <exit status>
      rm -f "$new" "$newgoal"
      [[ $1 == 0 || -z $sf ]] || echo "this start ended with an error (status $1) before every agent was running; what it printed is where it was run" >>"$sf"
    }
    trap 'start_ended $?' EXIT
    if [[ $goal == @* ]]; then cp "${goal#@}" "$newgoal" || die "cannot read ${goal#@}"
    else printf '%s\n' "$goal" >"$newgoal"; fi

    # Keep the autopilot settings and cycle count across restarts.
    AUTOPLAN=1; MAX_CYCLES=0; CYCLE=0; ROSTER=""
    if [[ -f $(team_file "$repo") ]]; then
      # shellcheck disable=SC1090
      source "$(team_file "$repo")"
    fi
    AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-${AUTOPLAN:-1}}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-${MAX_CYCLES:-0}}"
    REPO="$repo"; PHASE=team; HOLD=0  # a start by hand ends an architect's part too
    if [[ $spec == @* ]]; then
      roster_check "${spec#@}"
      cp "${spec#@}" "$new"
    elif [[ -n $spec ]]; then
      [[ $spec =~ ^[1-9][0-9]?$ ]] || die "the third argument is a number of coders (1-99) or @roster-file"
      gen_roster "$spec" "$new"
    elif [[ -z $ROSTER || ! -f $ROSTER ]]; then
      gen_roster "${CODERS:-3}" "$new"
    else
      cp "$ROSTER" "$new"
    fi
    roster_check "$new"
    if [[ ${AUTO_TEAM_PREFLIGHT:-1} != 0 ]]; then
      if ! checks="$(doctor_checks "$repo" "$new" none)"; then
        printf '%s\n' "$checks" >&2
        die "not starting the team: fix each FAIL above ('$0 doctor $repo' runs the checks again), or set AUTO_TEAM_PREFLIGHT=0 to start anyway"
      fi
      grep '^warn' <<<"$checks" || true
    fi
    load_roster "$new"; n="${#IDS[@]}"
    # The run on this checkout is stopped just below, so it doesn't count against the budget.
    solo="$(run_name "$repo")"
    check_budget "$n" "omp:$solo" || die "not enough agent budget for a team of $n (see '$0 budget')"
    # A solo run on the same checkout would fight the integrator: stop it (its work stays in the tree).
    if live_runs | grep -q " omp:$solo\$"; then
      echo "Stopping the solo run '$solo' (the integrator takes over its checkout and any uncommitted work)."
      "$AUTO_OMP" stop "$repo" >/dev/null
    fi
    mv "$new" "$dest"; mv "$newgoal" "$TEAM_HOME/$name/goal.md"; ROSTER="$dest"
    # From here until every agent is started the pilot must leave this team alone: the newest goal in
    # the main checkout is still the one the run before completed (an architect's, the last cycle's
    # integrator's), and the pilot would read it as this team's and plan the next cycle over this one.
    # start-failed holds it: line 1 is the command that starts this team, and whatever ends a start
    # early adds why. It goes when a start gets through, so one that fails keeps the pilot waiting.
    if [[ $goal == @* ]]; then again="$(realpath -s "${goal#@}")"; else again="$TEAM_HOME/$name/goal.md"; fi
    sf="$TEAM_HOME/$name/start-failed"; echo "$SELF start $repo @$again" >"$sf"
    save_team
    # This start ends an architect's part, and a wait for a plan to be fixed: what they recorded goes
    # (the pilot writes plan-failed through plan-failed.new, which would bring it back).
    rm -f "$TEAM_HOME/$name"/{architect,handoff-since,handoff-repairs,handoff-seal,handoff-cycle,plan-failed,plan-failed.new}
    load_team "$repo"
    habits_or_without "$repo"
    install_heavy_slice; install_batch_guard "$repo"

    # omp settings for every agent: no subagents, no desktop notifications (nobody is at these
    # sessions, and a team would send one per turn), and compact the context above the cap.
    { printf 'task:\n  maxRecursionDepth: 0\n'
      printf '%s:\n  notify: "off"\n' completion ask pty error
      (( CONTEXT_CAP > 0 )) && printf 'compaction:\n  thresholdTokens: %s\n' "$CONTEXT_CAP"
    } >"$TEAM_HOME/$name/omp.yml"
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
    rm -f "$sf"; sf=""  # every agent is started: the pilot may read this team from now on
    if [[ $AUTOPLAN == 1 ]]; then
      install_pilot_unit
      systemctl --user enable -q --now "$(pilot_unit "$name")"
    fi
    echo "Team of $n running on $repo. '$0 status $repo' to check on it, '$0 view $repo' to watch it."
    if [[ $AUTOPLAN == 1 ]]; then echo "Autopilot on: when the team finishes, it plans the next cycle and restarts the team."; fi
    ;;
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
        whoami_team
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
    whoami_team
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
  doctor)
    [[ $# -ge 1 ]] || die "usage: $0 doctor <repo> [@roster-file] [--gate | --handoff]"
    repo="$(repo_root "$1")"; roster=""; mode=none
    for a in "${@:2}"; do
      case "$a" in
        --gate) [[ $mode == handoff ]] || mode=gate ;;  # --handoff runs the gate too
        --handoff) mode=handoff ;;
        @*) roster="${a#@}"; roster_check "$roster" ;;
        *) die "usage: $0 doctor <repo> [@roster-file] [--gate | --handoff]" ;;
      esac
    done
    if [[ -z $roster && -f $(team_file "$repo") ]]; then load_team "$repo"; roster="$ROSTER"; fi
    doctor_checks "$repo" "$roster" "$mode" || exit 1
    ;;
  stop|resume)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <repo>"
    load_team "$(repo_root "$1")"; name="$(basename "$REPO")"
    if [[ ${PHASE:-team} == architect ]]; then
      # The roster's agents were never started: there is the architect's run, and the pilot that
      # hands its work over whether the autopilot is on or off.
      if [[ $cmd == stop ]]; then
        systemctl --user disable -q --now "$(pilot_unit "$name")" 2>/dev/null || true
        "$AUTO_OMP" stop "$REPO" || true
      else
        # Not started, held or given up: there is no run to continue, and the next step is another command.
        case "$(cat "$TEAM_HOME/$name/architect" 2>/dev/null || true)" in
          "") echo "Nothing to resume: the architect did not start. Run '$0 architect $REPO <brief | @brief-file>' again."; exit 0 ;;
          held) echo "Nothing to resume: the architect's work passed the checks and the team waits for you. '$0 start $REPO @$REPO/docs/goals/cycle-$(cat "$TEAM_HOME/$name/handoff-cycle" 2>/dev/null || true)/GOAL.md' starts it."; exit 0 ;;
          failed:*) echo "Nothing to resume: the handoff gave up ('$0 status $REPO' shows why). Fix that, then '$0 architect $REPO --resume' has the checks run again."; exit 0 ;;
        esac
        install_pilot_unit
        systemctl --user enable -q --now "$(pilot_unit "$name")"
        "$AUTO_OMP" resume "$REPO" || true
      fi
    else
      # A team whose start is under way or ended early has no run of its cycle to continue: what its
      # checkouts have on record is the run before (an architect's, the last cycle's), and resuming
      # that would give the pilot a finished team to plan over. The way on is the start, so the wait stays.
      if [[ $cmd == resume && -e $TEAM_HOME/$name/start-failed ]]; then
        echo "Nothing to resume: a start of this team is under way or ended before every agent was running, so there is no run of this cycle to continue. '$(head -n 1 "$TEAM_HOME/$name/start-failed")' starts the team ('$0 status $REPO' shows what stopped the last start)."
        exit 0
      fi
      [[ $cmd == resume ]] && { install_heavy_slice; install_batch_guard "$REPO"; }
      if [[ $cmd == stop ]]; then
        systemctl --user disable -q --now "$(pilot_unit "$name")" 2>/dev/null || true
      elif [[ ${AUTOPLAN:-1} == 1 ]]; then
        install_pilot_unit
        date +%s >"$TEAM_HOME/$name/started"
        systemctl --user enable -q --now "$(pilot_unit "$name")"
      fi
      for ((i = 0; i < ${#IDS[@]}; i++)); do
        [[ $cmd == resume && $i -gt 0 && ${#IDS[@]} -gt 6 ]] && sleep 2
        "$AUTO_OMP" "$cmd" "$(agent_dir "$REPO" "${IDS[i]}")" || true
      done
    fi
    [[ $cmd == stop ]] && tmux -L "$(view_name "$REPO")" kill-server 2>/dev/null || true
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
  __route)  # <repo> <agent id>: the model for its next session (called by auto-omp.sh)
    load_team "$1"; routed "$REPO" "$2"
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
  cancel|retry)
    [[ $# -ge 2 ]] || die "usage: $0 $cmd <repo> <agent>"
    load_team "$(repo_root "$1")"; find_agent "$2"; name="${NAMES[WHO]}"; st="$RUNS_DIR/$RUN"
    up=0; tmux -L "auto-$RUN" has-session -t "$RUN" 2>/dev/null && up=1
    if [[ $cmd == cancel ]]; then
      (( up )) || die "$name isn't running"
      [[ ! -e $st.done && ! -e $st.failed ]] || die "$name has already ended"
      if [[ ${KINDS[WHO]} == gatekeeper || ${KINDS[WHO]} == integrator ]]; then
        # Hold the landing lock while stopping it, so it is never cut off between moving main and its records.
        lock="$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir)/auto-team/.land.lock"
        exec {lk}>"$lock"; flock -n "$lk" || die "a landing is in progress; try again when it's finished"
      fi
      "$AUTO_OMP" stop "$AGENT_DIR" >/dev/null || die "could not stop $name"
      team_log "operator cancelled $name"
      echo "stopped $name; its claims, branch and worktree are kept ('$0 retry $REPO $name' starts it again)"
    else
      (( ! up )) || [[ -e $st.failed || -e $st.blocked ]] || die "$name is running; cancel it first"
      [[ ! -e $st.done ]] || die "$name has finished its goal"
      [[ -e $st.dir ]] || die "$name was never started: $0 start"
      "$AUTO_OMP" resume "$AGENT_DIR" >/dev/null || die "could not start $name"
      team_log "operator retried $name"
      echo "started $name again"
    fi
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
  route)
    [[ $# -eq 1 || $# -eq 3 ]] || die "usage: $0 route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]"
    load_team "$(repo_root "$1")"; f="$TEAM_HOME/$(basename "$REPO")/overrides"
    if [[ $# -eq 3 ]]; then
      find_agent "$2"; id="${IDS[WHO]}"
      case "$3" in
        auto) ;;
        fast|balanced|strong) grep -qE "^[[:space:]]*@model[[:space:]]+$3[[:space:]]" "$ROSTER" || die "the roster has no '@model $3 <provider/model>' line" ;;
        *) [[ $3 =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+-]+$ ]] || die "'$3' is neither a tier nor a <provider/model>" ;;
      esac
      { grep -v "^$id"$'\t' "$f" 2>/dev/null || true; [[ $3 == auto ]] || printf '%s\t%s\n' "$id" "$3"; } >"$f.tmp"
      mv "$f.tmp" "$f"
      echo "${NAMES[WHO]}: $3, from its next session"
    fi
    printf '%-12s %-10s %-9s %-40s %s\n' agent kind tier "next session's model" why
    for i in "${!IDS[@]}"; do
      IFS=$'\x1f' read -r m tier why fb < <(routed "$REPO" "${IDS[i]}" | tr '\t' '\037')
      printf '%-12s %-10s %-9s %-40s %s\n' "${NAMES[i]}" "${KINDS[i]}" "$tier" "${m:-(omp default)}" "$why${fb:+ (fallback: $fb)}"
    done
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
  add)
    [[ $# -ge 2 ]] || die "usage: $0 add <repo> \"<area>, S|M|L, P0|P1|P2[ [stack]| [tester]]: <title> — <criterion>\"... (or @file, one item per line)"
    new=()
    for a in "${@:2}"; do
      if [[ $a == @* ]]; then
        [[ -f ${a#@} && -r ${a#@} ]] || die "cannot read ${a#@}"
        while IFS= read -r line || [[ -n $line ]]; do trim "$line"; [[ -z $TRIM ]] || new+=("$TRIM"); done <"${a#@}"
      else new+=("$a"); fi
    done
    (( ${#new[@]} > 0 )) || die "no items to add in ${*:2}"
    # Every item is checked before waiting for a landing, and before anything changes.
    python3 -B "$BACKLOG_PY" add c0 "${new[@]}" </dev/null >/dev/null || exit 1
    steer "$1"
    ref="$(backlog_ref "$(git rev-parse main)")"
    [[ -n $ref ]] || die "no docs/goals/cycle-*/BACKLOG.md on main to add to: commit one first (auto-plan.sh writes a cycle's)"
    path="${ref#*:}"; cycle="${path#docs/goals/cycle-}"; cycle="${cycle%%/*}"
    tmp="$(mktemp)"; git show "$ref" >"$tmp"
    [[ -z $(tail -c1 "$tmp") ]] || echo >>"$tmp"  # the last line had no newline
    # The integrator files items on team/batch before they reach main: number past those too.
    lines="$({ cat "$tmp"; git show "team/batch:$path" 2>/dev/null || true; } | python3 -B "$BACKLOG_PY" add "c$cycle" "${new[@]}")" \
      || { rm -f "$tmp"; exit 1; }
    printf '%s\n' "$lines" >>"$tmp"
    mapfile -t ids < <(cut -d' ' -f4 <<<"$lines")
    commit_backlog "$ref" "$tmp" "chore: add ${ids[*]} to the backlog" \
      || die "main moved while the backlog was being changed, so nothing was added; run it again"
    team_log "operator added ${ids[*]}"
    push_main
    # Not to an agent whose run has ended: nobody reads its inbox, and an unread inbox keeps the
    # autopilot from handing over to the next cycle.
    for id in "${IDS[@]}"; do
      st="$RUNS_DIR/$(run_name "$(agent_dir "$REPO" "$id")")"
      [[ -e $st.done || -e $st.failed ]] && continue
      deliver operator "$id" "The operator added ${ids[*]} to the backlog ($path on main). T todo lists what you can claim now."
    done
    echo "added to $path on main ($(git rev-parse --short main)): ${ids[*]}"
    if [[ $("$AUTO_OMP" goal-state "$REPO") == complete ]]; then
      { echo "auto-team: warning: the integrator has completed this cycle's goal, so the cycle is ending and ${ids[*]} will most likely not be built in it."
        if [[ ${AUTOPLAN:-1} == 1 ]] && (( ${MAX_CYCLES:-0} == 0 || ${CYCLE:-0} < ${MAX_CYCLES:-0} )); then
          echo "  The planner reads this backlog when it plans the next cycle and may take open items up, but it chooses freely"
          echo "  and nothing carries them over: check the next cycle's backlog and add them again if they are missing."
        else
          echo "  The autopilot is off or at its last cycle, so no next cycle is planned: they stay open in $path."
        fi; } >&2
    fi
    ;;
  wontfix)
    [[ $# -eq 3 ]] || die "usage: $0 wontfix <repo> <item> \"<reason>\""
    valid_item "$2"
    steer "$1"; t="$(team_dir)"
    ref="$(backlog_ref "$(git rev-parse main)")"
    [[ -n $ref ]] || die "no docs/goals/cycle-*/BACKLOG.md on main"
    tmp="$(mktemp)"
    git show "$ref" | python3 -B "$BACKLOG_PY" wontfix "$2" "$3" >"$tmp" || { rm -f "$tmp"; exit 1; }
    # Work in progress is not thrown away behind its holder's back. The item's claim is held while
    # main changes: an agent's claim either came first and is respected, or fails now and finds the
    # item closed when it tries again (T claim checks the backlog once more after taking a claim).
    mkdir -p "$t/claims"; HELD="$t/claims/$2"
    mkdir "$HELD" 2>/dev/null \
      || { rm -f "$tmp"; die "$2 is claimed by $(cat "$HELD/owner" 2>/dev/null || echo someone): it has to be released first (or let it land)"; }
    trap 'rm -rf "$HELD"' EXIT; echo operator >"$HELD/owner"
    f="$(find "$t/ready" -type f -name "*-$2" 2>/dev/null | sort | head -1 || true)"  # there may be no queue yet
    [[ -z $f ]] || { rm -f "$tmp"; die "$2 was handed in by $(sed -n 's/^coder: //p' "$f") and is queued for review: it has to be rejected first (or let it land)"; }
    commit_backlog "$ref" "$tmp" "chore: mark $2 WONTFIX" \
      || die "main moved while the backlog was being changed, so $2 is as it was; run it again"
    team_log "operator marked $2 WONTFIX: $3"
    push_main
    echo "$2 is WONTFIX on main ($(git rev-parse --short main)); nobody can claim it now"
    ;;
  land-commit)
    gate=1; revs=()
    for a in "${@:2}"; do if [[ $a == --no-gate ]]; then gate=0; else revs+=("$a"); fi; done
    [[ $# -ge 2 && ${#revs[@]} -eq 1 ]] || die "usage: $0 land-commit <repo> <branch-or-commit> [--no-gate]"
    ! by_agent || die "land-commit is the operator's and is refused to agents: it goes round the team's review. Nothing was landed. Integrator: commit on team/batch, then T land-batch (it takes a batch of notes without an item, too). Everyone else: commit on the item's branch, then T submit. If it can't land that way, T tell the integrator why, or note it in the blockers file."
    steer "$1"; name="${revs[0]}"; forget_records "$(team_dir)"
    rev="$(git rev-parse -q --verify "$name^{commit}")" || die "no branch or commit '$name' in $REPO (fetch it into this repo first)"
    base="$(git rev-parse main)"
    if git merge-base --is-ancestor "$rev" "$base"; then
      echo "$name is already on main ($(git rev-parse --short "$base")); nothing to land"; exit 0
    fi
    log="$(team_dir)/land-$(date +%s).log"
    # Beside the repo like the agents' worktrees; the dot keeps it apart from any agent's name.
    LAND_WT="$(mktemp -d "$REPO-land.XXXXXX")"; GATE_PID=""
    trap drop_land_checkout EXIT
    trap 'exit 130' INT; trap 'exit 143' TERM; trap 'exit 129' HUP
    git worktree add -q --detach "$LAND_WT" "$base"
    cd "$LAND_WT"
    if ! git merge -q --no-ff --no-edit -m "merge $name (operator)" "$rev" >"$log" 2>&1; then
      tail -n 40 "$log"
      echo "CONFLICT: $name conflicts with main ($(git rev-parse --short "$base")), which is left as it was. Merge main into it, resolve, then land it again."
      exit 1
    fi
    [[ -f $REPO/.env && ! -e .env ]] && cp "$REPO/.env" .env  # what every agent's worktree gets
    merge="$(git rev-parse HEAD)"  # what lands, whatever the gate or the check does to the checkout
    if (( gate )); then
      echo "merged $name onto main ($(git rev-parse --short "$base")); running the fast gate: $FAST_GATE"
      if ! fast_gate "$log" gate_apart; then
        tail -n 40 "$log"
        echo "FAILED: the fast gate failed $TRIES times with $name, so main is left as it was (full log: $log)"
        exit 1
      fi
      if render_wanted "$base" "$merge"; then
        echo "the fast gate passed; running the page check: $RENDER"
        rc=0; render_check "$log" "$(safe "$name")" gate_apart || rc=$?
        if (( rc == 1 )); then
          tail -n 40 "$log"
          echo "FAILED: the page check found problems with $name, so main is left as it was (full log: $log${RENDER_SHOTS:+; its pictures: $RENDER_SHOTS})"
          exit 1
        elif (( rc )); then
          tail -n 40 "$log"
          echo "FAILED: the page check could not run ($RENDER_WHY) with $name, so main is left as it was (full log: $log). Fix the @render command, then land it again; --no-gate lands it without the gate and the check."
          exit 1
        fi
      fi
    fi
    [[ $(git rev-parse main) == "$base" ]] || die "main moved during the landing although the lock was held; run it again"
    git update-ref refs/heads/main "$merge" "$base" || die "could not move main"
    team_log "operator landed $name ($(git rev-parse --short "$rev")) on main$( (( gate )) || echo " without the gate")"
    push_main
    echo "landed $name on main ($(git rev-parse --short main))$( (( gate )) && echo "; gate log: $log" || echo " without the gate")"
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
      # The backlog can change between the check above and the claim (the operator's wontfix): check
      # again now that the claim is held, and give it back if the item can no longer be claimed.
      if [[ -n $(backlog_ref) ]]; then backlog check "$1" >/dev/null || { rm -rf "${t:?}/claims/$1"; exit 1; }; fi
      echo "[$(date -Is)] $ME claimed $1" >>"$t/log"
      echo "claimed $1"
      if [[ $ME != tester ]]; then
        cur="$(git symbolic-ref --short HEAD 2>/dev/null || echo detached)"
        [[ $cur == "team/$1" ]] || echo "Next: git switch -c team/$1 main   (you are on $cur; never reuse another item's branch)"
      fi
      line="$(item_line "$1")"
      [[ -n $line ]] && printf '%s\n' "$line" >"$t/claims/$1/line"
      if [[ $ME != tester ]] && reroute; then exit 0; fi
      [[ -n $line ]] && printf '\nThe item (lane: %s):\n%s\n' "$(item_lane "$1")" "$line"
      brief="docs/goals/roles/${area:--}.md"
      if git cat-file -e "main:$brief" 2>/dev/null; then
        printf '\n--- How to work a %s item (%s) ---\n' "$area" "$brief"; git show "main:$brief"
      fi
    else
      die "$1 is already claimed by $(cat "$t/claims/$1/owner" 2>/dev/null || echo someone); pick another item (T todo)"
    fi
    ;;
  mine)
    t="$(team_dir)"; who="$(me)"; found=0
    for d in "$t"/claims/*/; do
      [[ -d $d && $(cat "$d/owner" 2>/dev/null) == "$who" ]] || continue
      found=1; item="$(basename "$d")"
      if [[ -n $(find "$t/ready" -type f -name "*-$item" 2>/dev/null | head -1) ]]; then st="queued (nothing to do unless it is rejected)"
      else st="IN PROGRESS: finish it on branch team/$item"; fi
      printf '%-12s %s\n' "$item" "$st"
    done
    for item in $(unfinished_reviews "$who"); do
      found=1; printf '%-12s %s\n' "$item" "UNFINISHED REVIEW: nobody else can review it while it is yours. Finish it before claiming anything new; T review shows it again"
    done
    [[ $found == 1 ]] || echo "(no claims: T todo)"
    ;;
  fresh)
    fresh_session "${1:-5}" || true
    ;;
  land)
    # Lands reviewed fast-lane items under ONE fast gate: the named items plus (unless --only) every
    # other reviewed fast item, oldest first, up to LAND_MAX (@land-max). A failing group is halved
    # until the culprit fails alone; the items that pass land on the way. An item that conflicts is
    # left out. It stops at the first item that fails alone (that could be main or a flake, and
    # every later single would fail too), leaving the rest queued. With @render, a group the page
    # check is for must pass it after the gate: its findings count as the gate failing, and when it
    # cannot run the items it is for stay queued, nobody is blamed and the rest land without it.
    # They keep their place in the queue, so for RENDER_AGAIN minutes after that the group is made
    # of the items that need no check: else the oldest LAND_MAX of those that do would be every
    # group from then on. They are tried when nothing else is left, or once the minutes are over.
    # With @protect, an item whose merge changes a file under one of its paths is left out
    # (PROTECTED) and stays queued for the rejection. What counts is that merge, onto main as it is
    # now and of the branch as it is now: the diff of the branch does not show an edit that git
    # carries over to a file main has since moved under such a path, and a check made before the
    # merge does not see a commit made on review/<item> while an earlier group's gate ran.
    t="$(team_dir)"; whoami_team
    [[ $MY_KIND == gatekeeper || $MY_KIND == integrator ]] || die "only the gatekeeper or the integrator lands items"
    only=0; [[ ${1:-} == --only ]] && { only=1; shift; }
    (( only == 0 || $# > 0 )) || die "usage: $0 land [--only] [<item>...]"
    cd "$(git rev-parse --show-toplevel)"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit or stash the changes in this checkout first"
    want=("$@")
    if (( ! only )); then
      later=(); waits=0; ! render_waits "$t" || waits=1
      while IFS= read -r f; do
        (( ${#want[@]} < LAND_MAX )) || break
        grep -q '^reviewed-by:' "$f" || continue
        it="$(sed -n 's/^item: //p' "$f")"
        [[ " ${want[*]} " == *" $it "* ]] && continue
        [[ $(item_lane "$it") == fast ]] || continue
        if (( waits )) && render_needed "$(sed -n 's/^branch: //p' "$f")"; then later+=("$it"); else want+=("$it"); fi
      done < <(find "$t/ready" -type f 2>/dev/null | sort)
      if (( ${#want[@]} == 0 )); then want=("${later[@]:0:LAND_MAX}")
      elif (( ${#later[@]} > 0 )); then echo "leaving ${later[*]} for a later T land: they need the page check, which could not run a few minutes ago"; fi
    fi
    (( ${#want[@]} > 0 )) || { echo "no reviewed fast-lane items to land (T queue)"; exit 0; }
    declare -A BR=()
    keep=()
    for item in "${want[@]}"; do
      valid_item "$item"
      f="$(find "$t/ready" -type f -name "*-$item" 2>/dev/null | sort | head -1)"
      [[ -n $f ]] || die "$item is not in the queue (T queue)"
      grep -q '^reviewed-by:' "$f" || die "$item hasn't been reviewed yet: review it first (T review) or pick reviewed items"
      [[ $(item_lane "$item") == fast ]] || die "$item is tagged [stack] or [tester]: it goes through the integrator's live batch"
      BR[$item]="$(sed -n 's/^branch: //p' "$f")"
      if git rev-parse -q --verify team/batch >/dev/null && ! git merge-base --is-ancestor team/batch main \
         && git merge-base --is-ancestor "${BR[$item]}" team/batch 2>/dev/null; then
        echo "skipping $item: it is already merged into the integrator's team/batch, which lands it"
      else keep+=("$item"); fi
    done
    (( ${#keep[@]} > 0 )) || exit 0
    check_no_main_checkout
    exec {lk}>"$t/.land.lock"
    flock -n "$lk" || { echo "waiting for the landing lock (another landing is in progress)..."; flock "$lk"; }
    forget_records "$t"
    protected=(); declare -A PROT=()
    back="$(git symbolic-ref -q --short HEAD || git rev-parse HEAD)"
    without() { local x="$1" i; shift; for i in "$@"; do [[ $i == "$x" ]] || printf '%s\n' "$i"; done; }
    # attempt <item>...: 0 landed, 1 the gate or the page check failed (FAILLOG, FAILWHAT, and FAILSHOTS
    # if the check kept pictures), 2 a merge conflict (CONFLICT), 3 the page check could not run
    # (RENDER_WHY), 4 an item's merge changes a file the team may not change (PROTECTED, its files in PROT)
    attempt() {
      local base item log merge check=0 at="" hit
      base="$(git rev-parse main)"
      git switch -q --detach "$base"
      for item in "$@"; do
        [[ -z ${PROTECT:-} ]] || at="$(git rev-parse HEAD)"
        if ! git merge -q --no-ff --no-edit -m "merge $item (fast lane)" "${BR[$item]}" >/dev/null 2>&1; then
          git merge --abort 2>/dev/null || true; git switch -q --detach "$base"
          CONFLICT="$item"; return 2
        fi
        if [[ -n ${PROTECT:-} ]]; then
          hit="$(protected_in "$at" HEAD)" || { git switch -q --detach "$base"; protect_unread "nothing lands"; }
          if [[ -n $hit ]]; then git switch -q --detach "$base"; PROTECTED="$item"; PROT[$item]="$hit"; return 4; fi
        fi
      done
      log="$t/land-$(date +%s).log"
      # main moves to this commit, whatever the gate or the page check does to the checkout after it.
      merge="$(git rev-parse HEAD)"
      echo "merged $* onto main ($(git rev-parse --short "$base")); running the fast gate: $FAST_GATE"
      if ! fast_gate "$log" holding; then
        echo "the fast gate failed $TRIES times with $* (log: $log)"
        git switch -q --detach "$base"; FAILLOG="$log"; FAILWHAT="the fast gate"; FAILSHOTS=""; return 1
      fi
      # What the check leaves in the checkout cannot land, and is taken away all the same: it would
      # be in the way of the next merge and the next T land.
      if render_wanted "$base" "$merge"; then
        echo "the fast gate passed; running the page check: $RENDER"
        leaving_nothing render_check "$log" "$(IFS=+; echo "$*")" holding || check=$?
        if (( check == 1 )); then
          echo "the page check found problems with $* (log: $log${RENDER_SHOTS:+; its pictures: $RENDER_SHOTS})"
          git switch -q --detach "$base"; FAILLOG="$log"; FAILWHAT="the page check"; FAILSHOTS="$RENDER_SHOTS"; return 1
        elif (( check )); then
          echo "the page check could not run with $* ($RENDER_WHY; log: $log)"
          git switch -q --detach "$base"; return 3
        fi
      fi
      [[ $(git rev-parse main) == "$base" ]] || die "main moved during the landing although the lock was held; run T land again"
      git update-ref refs/heads/main "$merge" "$base" || die "could not move main"
      mark_done "$(git rev-parse --short "$merge")" "$@"
      push_main
      for item in "$@"; do accept_item "$item" landed; git branch -D "team/$item" "review/$item" >/dev/null 2>&1 || true; done
      echo "landed $* on main ($(git rev-parse --short main)); gate log: $log"
      return 0
    }
    pending=("${keep[@]}"); landed=(); conflicted=(); failed=""; failed_log=""; failed_what=""; failed_shots=""; stop_what=""; held=(); held_why=""
    stop=0
    while (( ${#pending[@]} > 0 && ! stop )); do
      try=("${pending[@]}")
      while :; do
        rc=0; attempt "${try[@]}" || rc=$?
        if (( rc == 0 )); then
          landed+=("${try[@]}")
          for item in "${try[@]}"; do mapfile -t pending < <(without "$item" "${pending[@]}"); done
          break
        elif (( rc == 2 )); then
          if (( ${#try[@]} == 1 )); then
            conflicted+=("$CONFLICT"); mapfile -t pending < <(without "$CONFLICT" "${pending[@]}"); break
          fi
          echo "$CONFLICT conflicts with main or an item merged before it: trying the group without it"
          mapfile -t try < <(without "$CONFLICT" "${try[@]}")
        elif (( rc == 4 )); then
          # Only alone is it the item's own doing: what was merged before it can turn a change of
          # its own into one of such a file (a file one item removes, git may take for moved there).
          if (( ${#try[@]} == 1 )); then
            protected+=("$PROTECTED"); mapfile -t pending < <(without "$PROTECTED" "${pending[@]}"); break
          fi
          echo "$PROTECTED changes a file the team may not change, on main or with an item merged before it: trying the group without it"
          mapfile -t try < <(without "$PROTECTED" "${try[@]}")
        elif (( rc == 3 )); then
          # The page check could not run, so nobody is at fault. Every item whose own change needs
          # the check waits for it; the rest need none and are tried again without them.
          hold=(); n=0
          for item in "${pending[@]}"; do
            if render_needed "${BR[$item]}"; then hold+=("$item"); fi
          done
          # The group just tried must not come back as it was, whatever git makes of its items.
          for item in "${try[@]}"; do [[ " ${hold[*]} " != *" $item "* ]] || n=1; done
          (( n )) || hold=("${pending[@]}")
          for item in "${hold[@]}"; do mapfile -t pending < <(without "$item" "${pending[@]}"); done
          held+=("${hold[@]}"); held_why="$RENDER_WHY"
          (( ${#pending[@]} == 0 )) || echo "holding back ${hold[*]}, which the page check is for: trying ${pending[*]}"
          break
        else
          # After the culprit is found the rest get one more try as a group; if that fails too, stop
          # (main may be at fault) and leave them queued for the next T land.
          [[ -n $failed ]] && { stop=1; stop_what="$FAILWHAT"; break; }
          if (( ${#try[@]} == 1 )); then
            failed="${try[0]}"; failed_log="$FAILLOG"; failed_what="$FAILWHAT"; failed_shots="$FAILSHOTS"
            mapfile -t pending < <(without "$failed" "${pending[@]}"); break
          fi
          half=$(( (${#try[@]} + 1) / 2 ))
          try=("${try[@]:0:half}")
          echo "narrowing down: trying ${try[*]}"
        fi
      done
    done
    git switch -q --detach main
    exec {lk}>&-
    (( ${#landed[@]} > 0 )) && echo "LANDED: ${landed[*]} (main $(git rev-parse --short main))"
    for item in "${conflicted[@]}"; do
      echo "CONFLICT: $item conflicts with main: T reject $item \"conflicts with main at $(git rev-parse --short main); rebase onto main and resubmit\""
    done
    # The reason is quoted for the shell: it holds file names, and the line is run as it is printed.
    for item in "${protected[@]}"; do
      mapfile -t pnames <<<"${PROT[$item]}"
      reason="it changes $(some_of "" "${pnames[@]}"), which only the operator may change; take them out"
      echo "PROTECTED: $item changes $(some_of "$(protect_list "main...${BR[$item]}")" "${pnames[@]}"): T reject $item ${reason@Q}"
    done
    if [[ -n $failed ]]; then
      tail -n 40 "$failed_log"
      also=""; [[ -z ${RENDER:-} ]] || also=", or the page check's findings"
      echo "FAILED: $failed fails $failed_what alone (full log: $failed_log${failed_shots:+; its pictures: $failed_shots}). If $failed is at fault: T reject $failed \"<the failing test and output$also>\"; if main or a flake is (the failure has nothing to do with $failed): rerun T land, and if it persists T tell ${NAMES[0]} the evidence."
      if (( ${#pending[@]} == 0 )); then :
      elif [[ "$failed_what$stop_what" != *"the page check"* ]]; then
        echo "not landed (still queued): ${pending[*]}. They failed the gate again without $failed, which points at main or a flake: compare the two logs before you reject anything."
      else
        again=""; [[ $stop_what != "$failed_what" ]] || again=" again"
        echo "not landed (still queued): ${pending[*]}. They failed $stop_what$again without $failed: compare the two logs before you reject anything (the same failure in both points at main or a flake, another one at one of them)."
      fi
    fi
    if (( ${#held[@]} > 0 )); then
      # What is passed on is quoted for the shell too: the reason is whatever the command printed.
      tell="the page check could not run: $held_why. Held back: ${held[*]}. Nothing is wrong with them."
      if [[ $MY_KIND == integrator ]]; then next="fix the cause if it is in the repository, else leave it to the operator (the status shows it), and run T land again once it is fixed."
      else next="leave them queued, a T land takes them once the check runs. Pass this on once: T tell ${NAMES[0]} ${tell@Q}"; fi
      echo "PAGE CHECK COULD NOT RUN: $held_why. Held back: ${held[*]}. Nothing is wrong with them: $next"
    fi
    [[ -z $failed && ${#conflicted[@]} -eq 0 && ${#held[@]} -eq 0 && ${#protected[@]} -eq 0 ]] || exit 1
    maybe_fresh
    ;;
  land-batch)
    t="$(team_dir)"; whoami_team
    [[ $MY_KIND == integrator ]] || die "land-batch is for the integrator; the gatekeeper uses T land"
    cd "$(git rev-parse --show-toplevel)"
    branch="$(git symbolic-ref -q --short HEAD)" || die "not on a branch: land from team/batch"
    [[ $branch != main ]] || die "you are on main: git switch -C team/batch, then T land-batch (never check out main)"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit your changes first"
    for item in "$@"; do valid_item "$item"; done
    exec {lk}>"$t/.land.lock"
    flock -n "$lk" || { echo "waiting for the fast lane to finish its current landing..."; flock "$lk"; }
    check_no_main_checkout
    if ! git merge-base --is-ancestor main HEAD; then
      n="$(git rev-list --count HEAD..main)"
      if ! git merge -q --no-edit -m "merge main into $branch" main >/dev/null 2>&1; then
        git merge --abort 2>/dev/null || true
        die "main gained $n commit(s) that conflict with $branch: git merge main, resolve, make test, then T land-batch again"
      fi
      echo "merged $n new commit(s) from main into $branch (fast-lane landings, already gated)"
    fi
    # main moves to this commit, whatever the page check does to the checkout after it.
    old="$(git rev-parse main)"; head="$(git rev-parse HEAD)"; undo=""; revert="git revert -m 1 <its merge>"
    forget_records "$t"
    # Past its time cap the batch takes no commit but a revert (the batch guard), so one way out is
    # left of those a refusal names: then <how> and <revert> say so.
    past_cap() {
      local a=""; [[ $branch != team/batch ]] || a="$(batch_age)"
      if [[ -z $a ]] || (( a <= BATCH_CAP )); then return 1; fi
      how="The batch is past its ${BATCH_CAP}-minute cap and takes no commit but a revert: reject"; revert+="; a commit of your own: git revert <commit>"
    }
    if protected_found "$old" "$head" "main is not moved"; then
      past_cap || how="Take them out of the batch ($PUNDO), or reject"
      die "$branch changes files the team may not change: $PFILES, so main is not moved. $how the item that brought one in (git log --oneline main..$branch -- <file> shows its commit; T reject <item> \"it changes <file>, which only the operator may change; take it out\") and take that item out of the batch ($revert), then T land-batch again."
    fi
    if render_wanted "$old" "$head"; then
      log="$t/land-batch-$(date +%s).log"; name="$(IFS=+; echo "$*")"; rc=0
      echo "running the page check on $branch: $RENDER"
      mapfile -d '' -t notes < <(git ls-files -z --others --exclude-standard)
      render_check "$log" "${name:-batch}" holding || rc=$?
      # The checkout is the integrator's own, so what the check leaves in it stays. It was on the
      # batch, at the commit that was checked, with no change to a tracked file, when this began:
      # another branch, a commit or a change that is there now is the command's, and in the way.
      # The ways out are safe to run as printed (file names are quoted for the shell), and none of
      # them loses a file that was not tracked. The integrator's own notes may be among those, and in
      # a commit the command made of everything it found: a commit on the batch is taken back with
      # its files left where they are; one on another branch keeps them, and the message says so.
      mapfile -d '' -t dirty < <(git diff --name-only -z HEAD)
      (( ${#dirty[@]} <= 8 )) || dirty=(.)
      clean="git checkout HEAD --$(printf ' %q' "${dirty[@]}")"
      now="$(git symbolic-ref -q --short HEAD)" || now="no branch"
      n="$(git rev-list --count "$head..refs/heads/$branch")"
      out="git reset -q ${head:0:12} && git checkout HEAD -- ."
      if [[ $now != "$branch" ]]; then
        undo=" The page check left this checkout on $now"
        if (( ${#dirty[@]} > 0 )); then undo+=" and changed tracked files in it: undo that first ($clean), then go back"; else undo+=": go back first"; fi
        undo+=" (git switch $(printf '%q' "$branch"))"
        (( n == 0 )) || undo+=", then take out the $n commit(s) it made on $branch ($out, at the top of this checkout)"
        if [[ $now == "no branch" || $now == main ]]; then undo+=", or the next T land-batch is refused."; else undo+=", or T land-batch lands from $now next time."; fi
        at="$(git rev-parse --short=12 HEAD)"; lost=()
        for f in "${notes[@]}"; do
          if git cat-file -e "HEAD:$f" 2>/dev/null && ! git cat-file -e "refs/heads/$branch:$f" 2>/dev/null; then lost+=("$f"); fi
        done
        if (( ${#lost[@]} > 0 )); then
          back="git restore --source=$at --$(printf ' %q' "${lost[@]}")"
          (( ${#lost[@]} <= 8 )) || back="git diff -z --name-only --no-renames --diff-filter=A ${head:0:12} $at | xargs -0 git restore --source=$at --"
          undo+=" Files that were not tracked before are in its commit $at now, and going back takes them out of this checkout: $(some_of "" "${lost[@]}"). Get them back after that ($back)."
        fi
      elif (( n > 0 )); then
        undo=" The page check made $n commit(s) on $branch: take that out first ($out, at the top of this checkout: it also undoes its changes to tracked files, and keeps every file that is not tracked), or it lands with the batch."
      elif (( ${#dirty[@]} > 0 )); then
        undo=" The page check changed tracked files in this checkout: undo that first ($clean), or T land-batch is refused for it and a commit would put its output on the batch."
      fi
      if (( rc == 1 )); then
        tail -n 15 "$log" >&2
        how=reject; fix=", or fix it on the batch"; ! past_cap || fix=""
        die "the page check found problems with $branch, so main is not moved (full log: $log${RENDER_SHOTS:+; its pictures: $RENDER_SHOTS}): $how the item at fault (T reject <item> \"<the finding>\") and take it out of the batch ($revert)$fix, then T land-batch again.$undo"
      elif (( rc )); then
        die "the page check could not run ($RENDER_WHY); main is not moved (full log: $log). Fix the @render command or tell the operator, then T land-batch again.$undo"
      fi
    fi
    git update-ref refs/heads/main "$head" "$old"
    mark_done "$(git rev-parse --short "$head")" "$@"
    push_main
    for item in "$@"; do accept_item "$item" accepted; done
    exec {lk}>&-
    echo "main is now $(git rev-parse --short main)${*:+ with $* DONE}. Delete the merged branches, then T fresh.$undo"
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
    valid_item "$1"; t="$(team_dir)"; whoami_team; who="$ME"
    branch="$(git symbolic-ref --short HEAD 2>/dev/null)" || die "not on a branch"
    [[ $branch == "team/$1" ]] || die "submit $1 from branch team/$1 (you are on $branch): git switch -c team/$1 main, or git branch -m team/$1 if this branch holds only $1"
    (( $(git rev-list --count main..HEAD) > 0 )) || die "team/$1 has no commits beyond main; commit your work first"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit your changes first"
    git merge-base --is-ancestor main HEAD || die "rebase on main first: git rebase main"
    if [[ -n ${PROTECT:-} ]]; then
      cd "$(git rev-parse --show-toplevel)"  # the roster's paths are the repository's, wherever this is run
      ask="T tell ${NAMES[0]} what is needed"; [[ $MY_KIND != integrator ]] || ask="write what is needed at the top of the blockers file"
      ! protected_found main HEAD "$branch is not submitted" || die "$branch changes files the team may not change: $PFILES. Take them out ($PUNDO) and submit again. If the item cannot be done without them, $ask: the operator changes those files."
    fi
    f="$t/ready/$(date +%s%N)-$1"
    mkdir -p "$t/ready"
    find "$t/ready" -type f -name "*-$1" -delete  # a resubmission replaces the earlier entry
    printf 'item: %s\ncoder: %s\nbranch: %s\ncommit: %s\n\n%s\n' "$1" "$who" "$branch" "$(git rev-parse --short HEAD)" "$2" >"$f"
    echo "[$(date -Is)] $who submitted $1 ($branch)" >>"$t/log"
    echo "submitted $1 on $branch"
    maybe_fresh
    ;;
  queue)
    t="$(team_dir)"; found=0; whoami_team
    if a="$(batch_age)" && [[ -n $a ]]; then
      echo "team/batch: $(git log --merges --oneline --invert-grep --grep='^Merge main' main..team/batch | wc -l) items, open $(human_min "$a")$( (( a > BATCH_CAP )) && echo " — OVER the ${BATCH_CAP}-minute cap: land what passes now (step 3e)")"
    fi
    for f in "$t"/ready/*; do
      [[ -e $f ]] || continue; found=1
      printf '[%s] ' "$(item_lane "$(sed -n 's/^item: //p' "$f")")"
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
    if [[ -z $f ]]; then echo "review queue is empty: T todo lists what you can claim"; else cat "$f"; fi
    ;;
  accept|reject)
    [[ $# -ge 1 ]] || die "usage: $0 $cmd <item> [\"<reason>\"]"
    valid_item "$1"; t="$(team_dir)"
    f="$(find "$t/ready" -type f -name "*-$1" 2>/dev/null | sort | head -1)"
    [[ -n $f ]] || die "$1 is not in the review queue"
    coder="$(sed -n 's/^coder: //p' "$f")"
    if [[ $cmd == accept ]]; then
      rm -rf "${t:?}/claims/$1" "${t:?}/rejects/$1"
      echo "[$(date -Is)] $(me) accepted $1 from $coder" >>"$t/log"
    else
      [[ $# -ge 2 ]] || die "usage: $0 reject <item> \"<reason>\""
      locked sh -c 'printf "## %s rejected\n%s\n\n" "$1" "$2" >>"$3"' _ "$1" "$2" "$t/inbox-$coder.md"
      echo "[$(date -Is)] $(me) rejected $1 from $coder" >>"$t/log"
      # Failed gates and reviews count towards escalation to the strong model; a conflict with main doesn't.
      if [[ $2 != "conflicts with main"* ]]; then
        mkdir -p "$t/rejects"; echo $(( $(cat "$t/rejects/$1" 2>/dev/null || echo 0) + 1 )) >"$t/rejects/$1"
      fi
    fi
    rm -f "$f"; rm -rf "${t:?}/reviewing/$1"
    echo "$1 ${cmd}ed"
    [[ $cmd == reject ]] && maybe_fresh
    true
    ;;
  review)
    t="$(team_dir)"; who="$(me)"
    [[ $who != tester ]] || die "review is for the other agents; the integrator uses next"
    # Work taken now would lie there until the next session finds it.
    if session_ending; then echo "This session is ending, so it gets no review: your next session takes one."; exit 0; fi
    mkdir -p "$t/reviewing"
    find "$t/reviewing" -mindepth 1 -maxdepth 1 -type d -mmin +120 -exec rm -rf {} +  # stale locks
    # One it took before, in a session that ended, comes before any other.
    mine="$(unfinished_reviews "$who")"; mine="${mine%%$'\n'*}"; again=""
    for f in $(find "$t/ready" -type f 2>/dev/null | sort); do
      grep -q '^reviewed-by:' "$f" && continue
      item="$(sed -n 's/^item: //p' "$f")"
      if [[ -n $mine ]]; then
        [[ $item == "$mine" ]] || continue
        touch "$t/reviewing/$item"  # taken up again: the two hours start over
        again=$'\n'"You took this review before and have not handed it in. If you already made review/$item for it, switch to that branch and go on from there."
      else
        [[ $(sed -n 's/^coder: //p' "$f") == "$who" ]] && continue
        mkdir "$t/reviewing/$item" 2>/dev/null || continue
        echo "$who" >"$t/reviewing/$item/owner"
        echo "[$(date -Is)] $who reviewing $item" >>"$t/log"
      fi
      cat "$f"
      branch="$(sed -n 's/^branch: //p' "$f")"
      cat <<EOF

--- you are reviewing $item ---$again
1. Commit or stash anything in your worktree, then: git switch -c review/$item $branch && git rebase main
   (resolve any conflicts so the item still does what its note says).
2. $SELF heavy make test must be green. Check the change against $item's acceptance criterion in the
   backlog, and fix small problems with extra commits on review/$item (never a leaked key: reject it,
   as your leaked key rule says).
3. Then: $SELF reviewed $item "<what you checked or fixed, what the integrator must still verify live>"
   Or, if it needs real rework: $SELF reject $item "<specific reason>"
EOF
      exit 0
    done
    echo "nothing to review"
    ;;
  reviewed)
    [[ $# -ge 2 ]] || die "usage: $0 reviewed <item> \"<notes>\""
    valid_item "$1"; t="$(team_dir)"; whoami_team; who="$ME"
    f="$(find "$t/ready" -type f -name "*-$1" 2>/dev/null | sort | head -1)"
    [[ -n $f ]] || die "$1 is not in the review queue"
    branch="$(git symbolic-ref --short HEAD 2>/dev/null)" || die "not on a branch"
    [[ $branch == "review/$1" ]] || die "run this on branch review/$1 (you are on $branch)"
    [[ -z $(git status --porcelain --untracked-files=no) ]] || die "commit your changes first"
    git merge-base --is-ancestor main HEAD || die "rebase on main first: git rebase main"
    # Before the entry is touched: a refusal leaves it, and the review, as they were.
    if [[ -n ${PROTECT:-} ]]; then
      cd "$(git rev-parse --show-toplevel)"  # the roster's paths are the repository's, wherever this is run
      if protected_found main HEAD "$1 is not marked reviewed"; then
        reason="it changes $PSHORT, which only the operator may change; take them out"
        die "$branch changes files the team may not change: $PFILES. If a commit of yours brought them in, take them out ($PUNDO) and run T reviewed again. If the item's own work did, or it cannot be done without them: T reject $1 ${reason@Q}"
      fi
    fi
    sed -i -e "1,4s|^branch: .*|branch: review/$1|" -e "1,4s|^commit: .*|commit: $(git rev-parse --short HEAD)|" "$f"
    printf '\nreviewed-by: %s\n%s\n' "$who" "$2" >>"$f"
    rm -rf "${t:?}/reviewing/$1"
    echo "[$(date -Is)] $who reviewed $1" >>"$t/log"
    echo "$1 marked reviewed on review/$1"
    maybe_fresh
    ;;
  inbox)
    t="$(team_dir)"; f="$t/inbox-$(me).md"; whoami_team
    # Before reading: the messages must still be there for the session on the other model.
    if [[ -s $f ]] && reroute; then exit 0; fi
    if [[ -s $f ]]; then locked sh -c 'cat "$1"; rm -f "$1"' _ "$f"; else echo "(no messages)"; fi
    ;;
  tell)
    [[ $# -ge 2 ]] || die "usage: $0 tell <agent> \"<message>\""
    t="$(team_dir)"; whoami_team; to=""
    [[ $1 == tester || $1 == integrator ]] && to=tester
    for i in "${!IDS[@]}"; do if [[ $1 == "${IDS[i]}" || $1 == "${NAMES[i]}" ]]; then to="${IDS[i]}"; fi; done
    [[ -n $to ]] || die "no agent '$1' (agents: ${NAMES[*]:-tester})"
    deliver "$ME" "$to" "$2"
    echo "[$(date -Is)] $ME told $to" >>"$t/log"
    echo "sent to $1"
    ;;
  wait)
    t="$(team_dir)"; whoami_team
    cd "$(git rev-parse --show-toplevel)"  # the roster's paths are the repository's, wherever this is run
    limit="${AUTO_TEAM_WAIT:-300}"; end=$((SECONDS + limit))
    while :; do
      [[ -s $t/inbox-$ME.md ]] && { echo "you have messages: T inbox"; exit 0; }
      if [[ $MY_KIND == integrator || $MY_KIND == gatekeeper ]]; then
        for f in "$t"/ready/*; do
          [[ -e $f ]] || continue
          lane="$(item_lane "$(sed -n 's/^item: //p' "$f")")"; reviewed=0; ! grep -q '^reviewed-by:' "$f" || reviewed=1
          if [[ $MY_KIND == integrator ]]; then [[ $lane == live || -z $GATEKEEPER ]] || continue
          elif [[ $lane != fast ]] || (( ! reviewed )); then continue; fi
          # One that waits for a page check that could not run a few minutes ago is no news: T land
          # would run the whole gate again for it, and the check most likely ends as it did.
          if [[ $lane == fast ]] && (( reviewed )) && render_waits "$t" && render_needed "$(sed -n 's/^branch: //p' "$f")"; then continue; fi
          if [[ $MY_KIND == integrator ]]; then echo "items are waiting in the queue: T queue"
          else echo "reviewed fast-lane items are waiting: T queue, then T land"; fi
          exit 0
        done
        [[ $MY_KIND == gatekeeper ]] && (( $(reviewable) > 0 )) && { echo "an item is waiting for review: T review"; exit 0; }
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
    # Tests and builds use several cores each (pytest, mypy, vitest, tsc, next build), so a quarter
    # of the cores as slots already fills the machine; the slice caps them together.
    slots="${AUTO_TEAM_HEAVY_SLOTS:-$(( $(nproc) / 4 ))}"; (( slots >= 2 )) || slots=2
    for ((i = 0; i < slots; i++)); do
      exec {fd}>"$t/slots/$i"
      if flock -n "$fd"; then run_heavy "$@"; fi  # which exits when the command has
      exec {fd}>&-
    done
    echo "auto-team: all $slots heavy-command slots are busy; waiting for one" >&2
    exec {fd}>"$t/slots/$((RANDOM % slots))"
    flock "$fd"
    run_heavy "$@"
    ;;
  audit)
    t="$(team_dir)"; f="$t/audit-$(me).sha"
    if [[ -f $f ]]; then range="$(cat "$f")..main"; else range="main~20..main"; echo "(first audit: the last 20 commits)"; fi
    out="$(git log --oneline "$range" 2>/dev/null | head -60)"
    if [[ -z $out ]]; then echo "nothing new on main since your last audit"; else echo "$out"; echo; git diff --stat "$range" 2>/dev/null | tail -1; fi
    ;;
  audited)
    t="$(team_dir)"; git rev-parse main >"$t/audit-$(me).sha"; echo "audited up to $(git rev-parse --short main)"
    maybe_fresh
    ;;
  help|*)
    awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$SELF"
    [[ $cmd == help ]] || exit 1
    ;;
esac
