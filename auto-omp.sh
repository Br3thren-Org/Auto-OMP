#!/usr/bin/env bash
# Run omp in goal mode, unattended, 24/7 — supervised by a systemd user
# service so it survives logouts, crashes and reboots.
#
#   auto-omp.sh start   <project-dir> <goal-text | @goal-file>   # new goal
#   auto-omp.sh attach  <project-dir>    # watch / steer it (detach: Ctrl-b d)
#   auto-omp.sh status  <project-dir>    # service status + recent log
#   auto-omp.sh stop    <project-dir>    # stop and don't restart at boot
#   auto-omp.sh resume  <project-dir>    # restart a stopped run (--continue)
#   auto-omp.sh list
#   auto-omp.sh goal-state <project-dir> [since-epoch]   # active | paused | complete | none
#                                        # (with a time: only sessions written since then count)
#
# The first launch sends the goal; every later launch (crash, reboot, resume)
# runs `omp --continue` in the project so the same session carries on.
# omp exiting 0 with its goal complete (or with no goal) marks the run done: it
# will not be restarted at boot until you `start` or `resume` it again. A clean
# exit with the goal still active or paused restarts like a crash, so end a run
# on purpose with `stop`, not by quitting omp.
#
# Idle watchdog: omp's goal mode can stall with the goal still active (its
# continuation tick is dropped while an agent-end advisor is still running,
# and nothing reschedules it). If the session has sat idle with an active goal
# for AUTO_OMP_IDLE_MINUTES (default 10), the runner types a nudge into it.
#
# Failing calls: after a temporary error the pause before each nudge doubles (up to an hour). An error
# another try can't fix (refused key, billing, unknown model) that outlasts a nudge marks the run blocked:
# no more nudges until you `resume` it. omp exiting within a minute of its start is restarted with a
# growing delay, and after AUTO_OMP_MAX_RESTARTS times in a row (default 10; 0: no limit) the run fails.
#
# Model: omp's default, or AUTO_OMP_MODEL=<provider/model>. It must be available when a session starts;
# if it isn't, the run fails instead of sitting at omp's empty prompt.
#
# Agent budget: a run counts as AUTO_OMP_AGENTS agents (default 4: main agent +
# 3 subagents) and won't start if live runs would exceed AUTO_AGENT_BUDGET (4).
# AUTO_OMP_CONFIG=<file> passes an extra omp config overlay (--config) to the run.
#
# Tool habits (both off by default): AUTO_OMP_REMIND=general or =<file> ends the goal with a short card and
# repeats it every AUTO_OMP_REMIND_EVERY tool results (default 15) while the agent works (remind.ts);
# AUTO_OMP_LOOKUPS=strict refuses cat, grep, find and the like in bash in favour of omp's own tools.
set -euo pipefail

STATE_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-omp@.service"
SELF="$(realpath "$0")"
# shellcheck source=agent-budget.sh
source "$(dirname "$SELF")/agent-budget.sh"
SESSION_PY="$(dirname "$SELF")/omp_session.py"
REMIND_EXT="$(dirname "$SELF")/remind.ts"; GENERAL_CARD="$(dirname "$SELF")/remind-card.md"
STRICT_LOOKUPS="$(dirname "$SELF")/strict-lookups.yml"

die() { echo "auto-omp: $*" >&2; exit 1; }

run_name() { echo "omp-$(basename -- "$1" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"; }
session_name() {
  local dir; dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
  run_name "$dir"
}
# One tmux server per project, so stopping one unit can't take others down.
tm() { local name="$1"; shift; tmux -L "auto-$name" "$@"; }
unit() { echo "auto-omp@$1.service"; }

NUDGE='Continue the active goal: pick the next open item and keep working. Do not stop to report unless the goal is complete.'

install_unit() {
  mkdir -p "$UNIT_DIR"
  local tmp; tmp="$(mktemp)"
  cat >"$tmp" <<EOF
[Unit]
Description=Auto-OMP goal runner (%i)

[Service]
Type=oneshot
RemainAfterExit=yes
Environment=PATH=$AGENT_PATH
# Agents yield to the desktop: their tests and builds are capped separately (auto-team's heavy slice).
Nice=5
CPUWeight=60
ExecStart=$(printf '%q' "$SELF") __launch %i
ExecStop=$(printf '%q' "$SELF") __kill %i

[Install]
WantedBy=default.target
EOF
  if ! cmp -s "$tmp" "$UNIT_DIR/$UNIT_NAME"; then
    mv "$tmp" "$UNIT_DIR/$UNIT_NAME"
    systemctl --user daemon-reload
  else
    rm -f "$tmp"
  fi
}

# The newest omp session's goal state for <dir>: active, paused, complete or none. With <since>
# (epoch seconds) sessions last written before it are not read.
goal_state() { python3 -B "$SESSION_PY" goal-state "$1" ${2:+"$2"}; }  # <dir> [since]

# One line in the run's event file (JSON, no prompts or output): <name> <event> [<key> <value>]...
event() {
  local f="$STATE_DIR/$1.events.jsonl" out v; out="{\"t\":$(date +%s),\"event\":\"$2\""; shift 2
  while (( $# > 1 )); do v="$(tr -c '[:print:]' ' ' <<<"$2" | tr '"\\' "' " | sed 's/ *$//')"; out+=",\"$1\":\"$v\""; shift 2; done
  printf '%s}\n' "$out" >>"$f"
}

# Is <model> one omp can use? Fails only when omp lists its models and this isn't among them.
model_available() {  # <model> [omp args...]
  local m="$1"; shift
  # An omp that fails here must not fail the pipe: that is no answer, not a missing model.
  { timeout 60 "$OMP_BIN" models find "$(sed -E 's/:(off|minimal|low|medium|high|xhigh|max|persistent|auto)$//' <<<"$m")" --json "$@" 2>/dev/null </dev/null || true; } | python3 -c '
import json, re, sys
want = sys.argv[1].lower()
try: have = {str(m.get("selector")).lower() for m in json.load(sys.stdin)["models"]}
except Exception: sys.exit(0)
sys.exit(0 if {want, re.sub(r":[a-z]+$", "", want)} & have else 1)' "$m"
}

# Choose the model for the session about to start: sets MODEL (empty: omp's default), TIER, REASON and
# WANTED (what was asked for before any fallback), and records them in <run>.route. A continued session keeps
# its model unless one was set by hand. Returns 1 if the model isn't available and nothing may replace it.
choose_model() {  # <name> <new|continue> [omp args...]
  local s="$STATE_DIR/$1" how="$2" fb="" line old; shift 2
  MODEL="${FIXED_MODEL:-}"; TIER=default; REASON="omp's default"
  [[ -z $MODEL ]] || { TIER=override; REASON="AUTO_OMP_MODEL"; }
  if [[ -n ${ROUTER:-} ]]; then
    if line="$(eval "$ROUTER")"; then
      # Tabs would merge around an empty field, so split on another character.
      IFS=$'\x1f' read -r MODEL TIER REASON fb <<<"${line//$'\t'/$'\x1f'}"
    else
      REASON="the router failed, so omp's default"
      echo "[$(date -Is)] the model router failed; using omp's default model" >>"$s.log"
    fi
  fi
  WANTED="$MODEL"
  [[ "$(cat "$s.rerouted" 2>/dev/null)" != "$WANTED" ]] || rm -f "$s.rerouted"  # the reroute arrived
  if [[ $how == continue && $TIER != override && -f $s.route ]]; then
    old="$(cut -f1 "$s.route")"
    if [[ -z $old ]] || model_available "$old" "$@"; then
      old="$(cat "$s.route")"
      IFS=$'\x1f' read -r MODEL TIER REASON WANTED <<<"${old//$'\t'/$'\x1f'}"
      return 0
    fi
    echo "[$(date -Is)] the session's model $old isn't available any more; choosing again" >>"$s.log"
  fi
  if [[ -n $MODEL ]] && ! model_available "$MODEL" "$@"; then
    if [[ -n $fb ]] && model_available "$fb" "$@"; then
      echo "[$(date -Is)] model $MODEL isn't available; using the configured fallback $fb" >>"$s.log"
      REASON+="; fallback: $MODEL isn't available"; MODEL="$fb"
    else
      REASON="config: model $MODEL isn't available${fb:+, nor is its fallback $fb} (see 'omp models')"
      return 1
    fi
  fi
  printf '%s\t%s\t%s\t%s\n' "$MODEL" "$TIER" "$REASON" "$WANTED" >"$s.route.tmp" && mv "$s.route.tmp" "$s.route"
}

# Internal: the supervised loop that runs inside tmux.
run_loop() {
  local name="$1" s="$STATE_DIR/$1"
  # shellcheck disable=SC1090
  source "$s.env"
  IDLE_MINUTES="${IDLE_MINUTES:-10}"
  # Agents never act as root: guard/ shadows sudo, su, pkexec, doas, run0 and setenforce with a
  # command that refuses and says why. A guard, not a sandbox: /usr/bin/sudo still works, so the
  # prompts forbid it too. AUTO_OMP_ALLOW_SUDO=1 at start opts out.
  [[ ${ALLOW_SUDO:-0} == 1 ]] || export PATH="$(dirname "$SELF")/guard:$PATH"
  cd "$(cat "$s.dir")"
  local log="$s.log" dir
  dir="$(pwd)"

  # Watchdog: omp records the goal as paused whenever it is stopped (restart,
  # reboot, crash) and --continue keeps it paused, so resume it; and nudge a
  # stalled goal, unless its calls keep failing (see header).
  ( type_line() { tm "$name" send-keys -t "$name" -l "$1"; sleep 0.3; tm "$name" send-keys -t "$name" Enter; }
    while sleep "${WATCH_SECONDS:-60}"; do
      verdict="$(python3 -B "$SESSION_PY" check "$dir" "$IDLE_MINUTES" "$(stat -c %.3Y "$s.launched" 2>/dev/null || echo 0)")" || continue
      act="${verdict%%$'\t'*}"; detail="${verdict#*$'\t'}"
      [[ $act == blocked ]] || rm -f "$s.blocked"
      case "$act" in
        paused) echo "[$(date -Is)] goal paused (omp was restarted); resuming it" >>"$log"; type_line "/goal resume" ;;
        idle) echo "[$(date -Is)] session idle with an active goal; nudging" >>"$log"; event "$name" nudge; type_line "$NUDGE" ;;
        blocked)
          [[ -e $s.blocked ]] && continue
          printf '%s\n' "$detail" >"$s.blocked"; event "$name" blocked reason "$detail"
          echo "[$(date -Is)] BLOCKED, no more nudges: $detail. Fix it, then resume this run." >>"$log" ;;
      esac
    done ) >/dev/null 2>&1 &
  local watcher=$!
  # shellcheck disable=SC2064  # expand now: the variable is gone when the trap runs
  trap "kill $watcher 2>/dev/null" EXIT

  fail() {
    printf '%s\n' "$1" >"$s.failed"; event "$name" failed reason "$1"
    echo "[$(date -Is)] FAILED: $1. Fix it, then resume this run." | tee -a "$log"
  }
  local extra=() habits=() how code started ran quick=0 wait_s max="${MAX_RESTARTS:-10}" MODEL TIER REASON WANTED
  [[ -n ${OMP_CONFIG:-} ]] && extra+=(--config "$OMP_CONFIG")
  # Before the operator's overlay, which has the last word.
  [[ ${LOOKUPS:-} != strict ]] || habits+=(--config "$STRICT_LOOKUPS")
  if [[ -n ${REMIND_EVERY:-} ]]; then
    export OMP_REMIND_CARD="$s.card.md" OMP_REMIND_EVERY="$REMIND_EVERY"
    habits+=(-e "$REMIND_EXT")
  fi
  while true; do
    how=new; [[ -e $s.started ]] && how=continue
    choose_model "$name" "$how" "${extra[@]}" || { fail "$REASON"; break; }
    event "$name" start how "$how" model "${MODEL:-default}" tier "$TIER" reason "$REASON"
    touch "$s.launched"; started=$SECONDS
    set +e
    if [[ $how == continue ]]; then
      echo "[$(date -Is)] resuming omp (--continue) on ${MODEL:-its default model}" >>"$log"
      "$OMP_BIN" --continue --approval-mode "$APPROVAL_MODE" ${MODEL:+--model "$MODEL"} "${habits[@]}" "${extra[@]}"
    else
      echo "[$(date -Is)] starting omp with goal on ${MODEL:-its default model} ($REASON)" >>"$log"
      touch "$s.started"
      "$OMP_BIN" --goal "$(cat "$s.goal.md")" --approval-mode "$APPROVAL_MODE" ${MODEL:+--model "$MODEL"} "${habits[@]}" "${extra[@]}"
    fi
    code=$?
    set -e
    ran=$((SECONDS - started))
    echo "[$(date -Is)] omp exited with code $code" >>"$log"
    event "$name" exit code "$code" seconds "$ran"
    if [[ $code == 0 ]]; then
      # A clean exit with the goal still unfinished isn't the end of the run (omp has been seen
      # disposing its session mid-goal): restart it like a crash. Use `stop` to end a run on purpose.
      gs="$(goal_state "$dir")"
      if [[ $gs != active && $gs != paused ]]; then
        touch "$s.done"
        echo "omp exited cleanly; run marked done (won't restart at boot)."
        break
      fi
      echo "[$(date -Is)] goal is still $gs after a clean exit; restarting" >>"$log"
    fi
    if [[ ! -e $s.started ]]; then
      # The session was ended on purpose for a fresh one (auto-team.sh fresh): nothing to wait for.
      quick=0; event "$name" fresh
      echo "Starting a fresh session..."; sleep 1
      continue
    fi
    if (( ran < 60 )); then quick=$((quick + 1)); else quick=0; fi
    if (( max > 0 && quick >= max )); then
      fail "restarts: omp exited $quick times in a row within a minute of starting (last code $code)"; break
    fi
    wait_s="$RESTART_DELAY"
    for ((k = 1; k < quick && wait_s < 600; k++)); do wait_s=$((wait_s * 2)); done
    (( wait_s <= 600 || RESTART_DELAY > 600 )) || wait_s=600
    event "$name" restart code "$code" delay "$wait_s"
    echo "omp exited with code $code; restarting in ${wait_s}s (Ctrl-C to abort)..."
    sleep "$wait_s"
  done
}

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    [[ $# -ge 2 ]] || die "usage: $0 start <project-dir> <goal-text | @goal-file>"
    dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
    goal="$2"
    command -v tmux >/dev/null || die "tmux is required"
    omp_bin="$(command -v "${AUTO_OMP_BIN:-omp}")" || die "omp not found on PATH"
    name="$(session_name "$dir")"
    systemctl --user is-active -q "$(unit "$name")" && tm "$name" has-session -t "$name" 2>/dev/null \
      && die "already running — attach with: $0 attach $dir (or stop it first)"
    agents="${AUTO_OMP_AGENTS:-4}"
    [[ -z ${AUTO_OMP_MODEL:-} || $AUTO_OMP_MODEL == ?*/?* ]] || die "AUTO_OMP_MODEL must be <provider>/<model> (see 'omp models')"
    [[ ${AUTO_OMP_MAX_RESTARTS:-10} =~ ^[0-9]+$ ]] || die "AUTO_OMP_MAX_RESTARTS must be a number"
    check_budget "$agents" "omp:$name" || die "not starting '$name' (stop a run, or lower AUTO_OMP_AGENTS)"
    if [[ -n ${AUTO_OMP_CONFIG:-} ]]; then
      omp_config="$(realpath "$AUTO_OMP_CONFIG")" || die "no such config overlay: $AUTO_OMP_CONFIG"
    fi
    card="${AUTO_OMP_REMIND:-}"; every=""
    if [[ -n $card ]]; then
      [[ $card != general ]] || card="$GENERAL_CARD"
      grep -q '[^[:space:]]' "$card" 2>/dev/null || die "AUTO_OMP_REMIND: no such card, or nothing in it: $card (it takes a file, or 'general')"
      every="${AUTO_OMP_REMIND_EVERY:-15}"
      [[ $every =~ ^[1-9][0-9]*$ ]] || die "AUTO_OMP_REMIND_EVERY must be a number of tool results, 1 or more"
    fi
    [[ -z ${AUTO_OMP_LOOKUPS:-} || $AUTO_OMP_LOOKUPS == strict ]] || die "AUTO_OMP_LOOKUPS must be 'strict', or unset"
    mkdir -p "$STATE_DIR"
    s="$STATE_DIR/$name"
    if [[ $goal == @* ]]; then
      cp "${goal#@}" "$s.goal.md" || die "cannot read goal file ${goal#@}"
    else
      printf '%s\n' "$goal" >"$s.goal.md"
    fi
    # The run keeps its own copy: sessions it starts later must not depend on the file still being there.
    rm -f "$s.card.md"
    if [[ -n $card ]]; then
      cp "$card" "$s.card.md"
      { echo; cat "$s.card.md"; } >>"$s.goal.md"
    fi
    printf '%s\n' "$dir" >"$s.dir"
    {
      printf 'OMP_BIN=%q\n' "$omp_bin"
      printf 'APPROVAL_MODE=%q\n' "${AUTO_OMP_APPROVAL_MODE:-yolo}"
      printf 'RESTART_DELAY=%q\n' "${AUTO_OMP_RESTART_DELAY:-30}"
      printf 'IDLE_MINUTES=%q\n' "${AUTO_OMP_IDLE_MINUTES:-10}"
      printf 'AGENTS=%q\n' "$agents"
      printf 'OMP_CONFIG=%q\n' "${omp_config:-}"
      printf 'ALLOW_SUDO=%q\n' "${AUTO_OMP_ALLOW_SUDO:-0}"
      printf 'MAX_RESTARTS=%q\n' "${AUTO_OMP_MAX_RESTARTS:-10}"
      printf 'WATCH_SECONDS=%q\n' "${AUTO_OMP_WATCH_SECONDS:-60}"
      printf 'FIXED_MODEL=%q\n' "${AUTO_OMP_MODEL:-}"
      printf 'ROUTER=%q\n' "${AUTO_OMP_ROUTER:-}"
      printf 'REMIND_EVERY=%q\n' "$every"
      printf 'LOOKUPS=%q\n' "${AUTO_OMP_LOOKUPS:-}"
    } >"$s.env"
    rm -f "$s.started" "$s.done" "$s.failed" "$s.blocked" "$s.route" "$s.rerouted"
    install_unit
    systemctl --user stop "$(unit "$name")" 2>/dev/null || true
    systemctl --user enable --now "$(unit "$name")"
    echo "Started '$name' in $dir (restarts on reboot)"
    echo "  watch:  $0 attach $dir   (detach with Ctrl-b d)"
    echo "  stop:   $0 stop $dir"
    echo "  log:    $s.log"
    ;;
  resume)
    [[ $# -ge 1 ]] || die "usage: $0 resume <project-dir>"
    name="$(session_name "$1")"
    [[ -e $STATE_DIR/$name.dir ]] || die "no run recorded for $1 — use start"
    a="$(sed -n 's/^AGENTS=//p' "$STATE_DIR/$name.env")"
    check_budget "${a:-4}" "omp:$name" || die "not resuming '$name'"
    rm -f "$STATE_DIR/$name.done" "$STATE_DIR/$name.failed" "$STATE_DIR/$name.blocked"
    install_unit
    systemctl --user restart "$(unit "$name")"
    systemctl --user enable -q "$(unit "$name")"
    echo "Resumed '$name'"
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <project-dir>"
    name="$(session_name "$1")"
    exec env -u TMUX tmux -L "auto-$name" attach -t "$name"
    ;;
  stop)
    [[ $# -ge 1 ]] || die "usage: $0 stop <project-dir>"
    # A run goes on when its directory is deleted: then the one on record for that path is meant.
    name="$(run_name "$1")"
    [[ -n $1 && ! -d $1 && "$(cat "$STATE_DIR/$name.dir" 2>/dev/null)" == "${1%/}" ]] || name="$(session_name "$1")"
    systemctl --user disable --now "$(unit "$name")" && echo "stopped (won't restart at boot; '$0 resume' to continue)"
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <project-dir>"
    name="$(session_name "$1")"
    systemctl --user status --no-pager "$(unit "$name")" || true
    [[ -e $STATE_DIR/$name.done ]] && echo "(run marked done)"
    for x in blocked failed; do [[ -e $STATE_DIR/$name.$x ]] && echo "${x^^}: $(cat "$STATE_DIR/$name.$x"). Fix it, then: $0 resume $1"; done
    [[ -e $STATE_DIR/$name.route ]] && IFS=$'\x1f' read -r m t r _ < <(tr '\t' '\037' <"$STATE_DIR/$name.route") && echo "model: ${m:-omp default} ($t: $r)"
    echo "--- log ---"; tail -n 15 "$STATE_DIR/$name.log" 2>/dev/null || echo "(no log yet)"
    ;;
  list)
    found=0
    for f in "$STATE_DIR"/*.dir; do
      [[ -e $f ]] || continue
      found=1
      n="$(basename "$f" .dir)"
      if [[ -e $STATE_DIR/$n.done ]]; then st=done
      elif [[ -e $STATE_DIR/$n.failed ]]; then st=failed
      elif tm "$n" has-session -t "$n" 2>/dev/null; then st=running; [[ ! -e $STATE_DIR/$n.blocked ]] || st=blocked
      else st=stopped; fi
      printf '%-28s %-8s boot:%-9s %s\n' "$n" "$st" "$(systemctl --user is-enabled "$(unit "$n")" 2>/dev/null || true)" "$(cat "$f")"
    done
    [[ $found == 1 ]] || echo "no runs recorded"
    ;;
  goal-state)
    [[ $# -ge 1 && ${2:-0} =~ ^[0-9]+([.][0-9]+)?$ ]] || die "usage: $0 goal-state <project-dir> [since-epoch]"
    goal_state "$(cd "$1" 2>/dev/null && pwd)" "${2:-}" || die "no such directory: $1"
    ;;
  __launch)  # called by systemd
    name="$1"; s="$STATE_DIR/$name"
    [[ -e $s.dir ]] || die "no state for $name"
    if [[ -e $s.done ]]; then echo "$name is marked done; not launching"; exit 0; fi
    rm -f "$s.failed" "$s.blocked"  # a reboot is a new try
    tm "$name" has-session -t "$name" 2>/dev/null && exit 0
    tm "$name" new-session -d -s "$name" -c "$(cat "$s.dir")" \
      "$(printf '%q' "$SELF") __loop $(printf '%q' "$name"); echo; echo 'auto-omp finished. Press Enter to close.'; read"
    ;;
  __kill)  # called by systemd
    tm "$1" kill-server 2>/dev/null || true
    # Tests and builds started through `T heavy` run in their own scopes, which outlive the session.
    systemctl --user stop "auto-heavy:$1:*.scope" 2>/dev/null || true
    ;;
  __loop)
    run_loop "$@"
    ;;
  *)
    sed -n '2,/^set -euo/{/^#/p}' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
