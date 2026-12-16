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
#   auto-omp.sh goal-state <project-dir>   # active | paused | complete | none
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
# Agent budget: a run counts as AUTO_OMP_AGENTS agents (default 4: main agent +
# 3 subagents) and won't start if live runs would exceed AUTO_AGENT_BUDGET (4).
# AUTO_OMP_CONFIG=<file> passes an extra omp config overlay (--config) to the run.
set -euo pipefail

STATE_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-omp@.service"
SELF="$(realpath "$0")"
# shellcheck source=agent-budget.sh
source "$(dirname "$SELF")/agent-budget.sh"

die() { echo "auto-omp: $*" >&2; exit 1; }

session_name() {
  local dir; dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
  echo "omp-$(basename "$dir" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"
}
# One tmux server per project, so stopping one unit can't take others down.
tm() { local name="$1"; shift; tmux -L "auto-$name" "$@"; }
unit() { echo "auto-omp@$1.service"; }

NUDGE='Continue the active goal: pick the next open item and keep working. Do not stop to report unless the goal is complete.'

# Print "idle" if the newest omp session for <dir> has an active goal, its last
# message is a finished assistant turn, and nothing was written for <minutes>.
session_idle() {
  python3 - "$1" "$2" "$HOME" <<'EOF'
import glob, json, os, sys, time
proj, minutes, home = sys.argv[1], float(sys.argv[2]), sys.argv[3]
rel = proj[len(home):] if proj.startswith(home + "/") else proj
files = glob.glob(os.path.join(home, ".omp/agent/sessions", rel.replace("/", "-"), "*.jsonl"))
if not files:
    sys.exit()
f = max(files, key=os.path.getmtime)
if time.time() - os.path.getmtime(f) < minutes * 60:
    sys.exit()
goal = last = None
for line in open(f, errors="replace"):
    try:
        d = json.loads(line)
    except Exception:
        continue
    if d.get("type") == "mode_change":
        goal = ((d.get("data") or {}).get("goal") or {}).get("status") if d.get("mode") == "goal" else None
    elif d.get("type") == "message":
        last = d.get("message") or {}
if goal == "active" and last and last.get("role") == "assistant" and last.get("stopReason") != "toolUse":
    print("idle")
EOF
}

install_unit() {
  mkdir -p "$UNIT_DIR"
  local tmp; tmp="$(mktemp)"
  cat >"$tmp" <<EOF
[Unit]
Description=Auto-OMP goal runner (%i)

[Service]
Type=oneshot
RemainAfterExit=yes
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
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

# Print the newest omp session's goal state for <dir>: active, paused, complete or none.
# A goal the agent completed, dropped or left goal mode for counts as complete.
goal_state() {
  python3 - "$1" "$HOME" <<'EOF'
import glob, json, os, sys
proj, home = sys.argv[1], sys.argv[2]
rel = proj[len(home):] if proj.startswith(home + "/") else proj
files = glob.glob(os.path.join(home, ".omp/agent/sessions", rel.replace("/", "-"), "*.jsonl"))
# Use the newest session that ever had a goal; one-shot runs (e.g. the planner) have none.
state = "none"
for f in sorted(files, key=os.path.getmtime, reverse=True):
    for line in open(f, errors="replace"):
        if '"mode_change"' not in line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get("type") != "mode_change":
            continue
        goal = (d.get("data") or {}).get("goal") or {}
        if d.get("mode") == "goal" and goal.get("status") == "active":
            state = "active"
        elif d.get("mode") == "goal_paused" or goal.get("status") == "paused":
            state = "paused"
        elif state != "none" or goal:
            state = "complete"
    if state != "none":
        break
print(state)
EOF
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
  # stalled goal (see header).
  ( while sleep 60; do
      if [[ $(goal_state "$dir") == paused ]]; then
        echo "[$(date -Is)] goal paused (omp was restarted); resuming it" >>"$log"
        tm "$name" send-keys -t "$name" -l "/goal resume"
        sleep 0.3
        tm "$name" send-keys -t "$name" Enter
      elif [[ $(session_idle "$dir" "$IDLE_MINUTES") == idle ]]; then
        echo "[$(date -Is)] session idle with an active goal; nudging" >>"$log"
        tm "$name" send-keys -t "$name" -l "$NUDGE"
        sleep 0.3
        tm "$name" send-keys -t "$name" Enter
      fi
    done ) >/dev/null 2>&1 &
  local watcher=$!
  trap 'kill $watcher 2>/dev/null' EXIT

  local extra=()
  [[ -n ${OMP_CONFIG:-} ]] && extra+=(--config "$OMP_CONFIG")
  while true; do
    set +e
    if [[ -e $s.started ]]; then
      echo "[$(date -Is)] resuming omp (--continue)" >>"$log"
      "$OMP_BIN" --continue --approval-mode "$APPROVAL_MODE" "${extra[@]}"
    else
      echo "[$(date -Is)] starting omp with goal" >>"$log"
      touch "$s.started"
      "$OMP_BIN" --goal "$(cat "$s.goal.md")" --approval-mode "$APPROVAL_MODE" "${extra[@]}"
    fi
    local code=$?
    set -e
    echo "[$(date -Is)] omp exited with code $code" >>"$log"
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
    echo "omp exited with code $code; restarting in ${RESTART_DELAY}s (Ctrl-C to abort)..."
    sleep "$RESTART_DELAY"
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
    check_budget "$agents" "omp:$name" || die "not starting '$name' (stop a run, or lower AUTO_OMP_AGENTS)"
    if [[ -n ${AUTO_OMP_CONFIG:-} ]]; then
      omp_config="$(realpath "$AUTO_OMP_CONFIG")" || die "no such config overlay: $AUTO_OMP_CONFIG"
    fi
    mkdir -p "$STATE_DIR"
    s="$STATE_DIR/$name"
    if [[ $goal == @* ]]; then
      cp "${goal#@}" "$s.goal.md" || die "cannot read goal file ${goal#@}"
    else
      printf '%s\n' "$goal" >"$s.goal.md"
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
    } >"$s.env"
    rm -f "$s.started" "$s.done"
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
    rm -f "$STATE_DIR/$name.done"
    install_unit
    systemctl --user restart "$(unit "$name")"
    systemctl --user enable -q "$(unit "$name")"
    echo "Resumed '$name'"
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <project-dir>"
    name="$(session_name "$1")"
    exec tmux -L "auto-$name" attach -t "$name"
    ;;
  stop)
    [[ $# -ge 1 ]] || die "usage: $0 stop <project-dir>"
    name="$(session_name "$1")"
    systemctl --user disable --now "$(unit "$name")" && echo "stopped (won't restart at boot; '$0 resume' to continue)"
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <project-dir>"
    name="$(session_name "$1")"
    systemctl --user status --no-pager "$(unit "$name")" || true
    [[ -e $STATE_DIR/$name.done ]] && echo "(run marked done)"
    echo "--- log ---"; tail -n 15 "$STATE_DIR/$name.log" 2>/dev/null || echo "(no log yet)"
    ;;
  list)
    found=0
    for f in "$STATE_DIR"/*.dir; do
      [[ -e $f ]] || continue
      found=1
      n="$(basename "$f" .dir)"
      if [[ -e $STATE_DIR/$n.done ]]; then st=done
      elif tm "$n" has-session -t "$n" 2>/dev/null; then st=running
      else st=stopped; fi
      printf '%-28s %-8s boot:%-9s %s\n' "$n" "$st" "$(systemctl --user is-enabled "$(unit "$n")" 2>/dev/null || true)" "$(cat "$f")"
    done
    [[ $found == 1 ]] || echo "no runs recorded"
    ;;
  goal-state)
    [[ $# -ge 1 ]] || die "usage: $0 goal-state <project-dir>"
    goal_state "$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
    ;;
  __launch)  # called by systemd
    name="$1"; s="$STATE_DIR/$name"
    [[ -e $s.dir ]] || die "no state for $name"
    if [[ -e $s.done ]]; then echo "$name is marked done; not launching"; exit 0; fi
    tm "$name" has-session -t "$name" 2>/dev/null && exit 0
    tm "$name" new-session -d -s "$name" -c "$(cat "$s.dir")" \
      "$(printf '%q' "$SELF") __loop $(printf '%q' "$name"); echo; echo 'auto-omp finished. Press Enter to close.'; read"
    ;;
  __kill)  # called by systemd
    tm "$1" kill-server 2>/dev/null || true
    ;;
  __loop)
    run_loop "$@"
    ;;
  *)
    sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
