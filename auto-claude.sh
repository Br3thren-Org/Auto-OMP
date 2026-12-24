#!/usr/bin/env bash
# Run Claude Code (OpenScale profile) on a /goal, unattended and 24/7, in an
# attachable tmux session supervised by a systemd user service (survives
# crashes, logouts and reboots).
#
#   auto-claude.sh start  <project-dir> <goal-text | @goal-file>   # new goal
#   auto-claude.sh attach <project-dir>    # watch / type to it (detach: Ctrl-b d)
#   auto-claude.sh steer  <project-dir> "<message>"   # type a message into it
#   auto-claude.sh queue  <project-dir> <goal-text | @goal-file>   # run after the current goal
#   auto-claude.sh status <project-dir>
#   auto-claude.sh stop   <project-dir>    # stop and don't restart at boot
#   auto-claude.sh resume <project-dir>    # restart a stopped run
#   auto-claude.sh list
#
# Each run has a fixed session id: the first launch sends "/goal …"; after a
# crash, reboot or resume it reopens that same conversation (--resume <id>)
# and re-arms the goal. A watcher reads the transcript and marks the run done
# once the goal evaluator reports it met; done runs stay open in tmux but are
# not relaunched at boot. Quitting Claude yourself (/exit) also ends the loop.
#
# Queued goals: when a goal is met and goals are queued, the next one is sent
# as a new /goal in the same session, so the run keeps going.
# Autoplan (AUTO_CLAUDE_AUTOPLAN=1 at start): when a goal is met and nothing
# is queued, auto-plan.sh writes the next cycle's goal and backlog into the
# repo and queues it, so the run never runs out of work. AUTO_CLAUDE_MAX_CYCLES
# (default 0 = unlimited) caps it.
# Idle watchdog: if the goal is unmet but the session has sat idle for
# AUTO_CLAUDE_IDLE_MINUTES (default 15), the runner types a nudge into it.
set -euo pipefail

PROFILE="${AUTO_CLAUDE_PROFILE:-$HOME/.claude-auto}"
STATE_DIR="${AUTO_CLAUDE_STATE_DIR:-$PROFILE/auto-claude}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-claude@.service"
SELF="$(realpath "$0")"
# shellcheck source=agent-budget.sh
source "$(dirname "$SELF")/agent-budget.sh"

SYSTEM_APPEND='You are running unattended in a 24/7 loop; the user may attach and type at any time, but usually nobody is watching. Never stop to ask questions: make a reasonable assumption, note it, and continue. Before starting any non-trivial feature, ask the architect subagent for a plan; after finishing a chunk of work, ask it to review, and fix what it finds. Commit to git after each working milestone with a clear message.'
GOAL_SUFFIX='Only treat this goal as met when everything is implemented, tested and working, and the architect subagent'"'"'s most recent review found no important issues.'

NUDGE='Continue working toward the active goal. Do not stop to report unless the goal is met.'
GOAL_LIMIT=4000  # Claude Code rejects longer /goal conditions

die() { echo "auto-claude: $*" >&2; exit 1; }

# Read a goal argument (text or @file) and check it fits with the suffix.
read_goal() {
  local g
  if [[ $1 == @* ]]; then g="$(cat "${1#@}")" || die "cannot read goal file ${1#@}"; else g="$1"; fi
  local n=$(( ${#g} + ${#GOAL_SUFFIX} + 2 ))
  (( n <= GOAL_LIMIT )) || die "goal is too long for /goal: $n characters with the runner's suffix (limit $GOAL_LIMIT). Move details into a file in the project (e.g. SPEC.md) and point the goal at it."
  printf '%s\n' "$g"
}

# Type text into the run's Claude prompt and submit it (bracketed paste keeps newlines).
type_into() {
  local name="$1" buf="auto-claude-$$"
  printf '%s' "$2" | tm "$name" load-buffer -b "$buf" -
  tm "$name" paste-buffer -p -d -b "$buf" -t "$name"
  sleep 0.5
  tm "$name" send-keys -t "$name" Enter
}

run_name() {
  local dir; dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
  basename "$dir" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//'
}
unit() { echo "auto-claude@$1.service"; }
# One tmux server per run, so stopping one unit can't take others (or your own tmux) down.
tm() { local name="$1"; shift; tmux -L "auto-claude-$name" "$@"; }

install_unit() {
  mkdir -p "$UNIT_DIR"
  local tmp; tmp="$(mktemp)"
  cat >"$tmp" <<EOF
[Unit]
Description=Auto-Claude goal runner (%i)

[Service]
Type=oneshot
RemainAfterExit=yes
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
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

# Mark onboarding complete and pre-trust the project so an unattended
# interactive session never stops at a dialog.
prepare_profile() {
  python3 - "$PROFILE/.claude.json" "$1" <<'EOF'
import json, os, sys, tempfile
path, proj = sys.argv[1], sys.argv[2]
try:
    d = json.load(open(path))
except FileNotFoundError:
    d = {}
d["hasCompletedOnboarding"] = True
d.setdefault("projects", {}).setdefault(proj, {})["hasTrustDialogAccepted"] = True
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
with os.fdopen(fd, "w") as f:
    json.dump(d, f, indent=2)
os.chmod(tmp, 0o600)
os.replace(tmp, path)
EOF
}

# Print "met", "unmet" or "none" from the latest goal_status in the transcript.
# With a goal file, a status for a different goal (e.g. the previous one, before
# a queued goal is armed) counts as unmet.
goal_state() {
  local sid="$1" f
  f="$(find "$PROFILE/projects" -maxdepth 2 -name "$sid.jsonl" 2>/dev/null | head -1)"
  [[ -n $f ]] || { echo none; return; }
  python3 - "$f" "${2:-}" <<'EOF'
import json, sys
norm = lambda t: " ".join(t.split())
want = norm(open(sys.argv[2]).read())[:200] if sys.argv[2] else None
state = "none"
for line in open(sys.argv[1], errors="replace"):
    if '"goal_status"' not in line:
        continue
    try:
        a = json.loads(line).get("attachment") or {}
    except Exception:
        continue
    if a.get("type") == "goal_status":
        # A sentinel entry marks a goal being (re-)armed: unmet until evaluated.
        state = "met" if a.get("met") and not a.get("sentinel") else "unmet"
        if want and not norm(a.get("condition") or "").startswith(want):
            state = "unmet"
print(state)
EOF
}

# Print "idle" if the transcript's last message is a finished assistant turn
# (no tool call pending) and nothing was written for <minutes>.
session_idle() {
  local f
  f="$(find "$PROFILE/projects" -maxdepth 2 -name "$1.jsonl" 2>/dev/null | head -1)"
  [[ -n $f ]] || return 0
  python3 - "$f" "$2" <<'EOF'
import json, os, sys, time
f, minutes = sys.argv[1], float(sys.argv[2])
if time.time() - os.path.getmtime(f) < minutes * 60:
    sys.exit()
last = None
for line in open(f, errors="replace"):
    try:
        d = json.loads(line)
    except Exception:
        continue
    if d.get("type") in ("user", "assistant") and not d.get("isSidechain"):
        last = d
if last and last["type"] == "assistant":
    content = (last.get("message") or {}).get("content") or []
    if not any(isinstance(c, dict) and c.get("type") == "tool_use" for c in content):
        print("idle")
EOF
}

# Internal: supervised loop that runs inside tmux.
run_loop() {
  local name="$1" s="$STATE_DIR/$1"
  # shellcheck disable=SC1090
  source "$s.env"
  IDLE_MINUTES="${IDLE_MINUTES:-15}"
  cd "$(cat "$s.dir")"
  local log="$s.log" sid goal
  sid="$(cat "$s.session")"

  # Watcher: mark the run done/undone from the transcript's goal status, start
  # the next queued goal when one is met, and nudge a stalled session.
  ( idle_since=0
    while sleep 15; do
      case "$(goal_state "$sid" "$s.goal.md")" in
        met)
          next="$(find "$s.queue.d" -maxdepth 1 -name '*.md' 2>/dev/null | sort | head -1)"
          if [[ -n $next ]]; then
            mv "$next" "$s.goal.md"
            rm -f "$s.done"
            echo "[$(date -Is)] goal met; starting queued goal $(basename "$next")" >>"$log"
            type_into "$name" "/goal $(cat "$s.goal.md")"$'\n\n'"$GOAL_SUFFIX"
          elif [[ ${AUTOPLAN:-0} == 1 ]] && (( ${MAX_CYCLES:-0} == 0 || $(cat "$s.cycle" 2>/dev/null || echo 0) < ${MAX_CYCLES:-0} )); then
            echo "[$(date -Is)] goal met and queue empty; planning the next cycle" >>"$log"
            # Status 3 is a plan whose backlog a team's tools could not read. This run reads it as text, so it is a plan.
            plan_rc=0; plan="$("$(dirname "$SELF")/auto-plan.sh" "$(cat "$s.dir")" claude "$s.goal.md" 2>>"$log")" || plan_rc=$?
            if (( plan_rc == 0 || plan_rc == 3 )); then
              if (( plan_rc == 3 )); then
                echo "[$(date -Is)] the planned backlog is not in the team's format (the lines above); a solo run reads it as it is, so nothing to do here. Fix those lines before a team works on this cycle" >>"$log"
              fi
              echo $(( $(cat "$s.cycle" 2>/dev/null || echo 0) + 1 )) >"$s.cycle"
              rel="${plan#"$(cat "$s.dir")"/}"
              mkdir -p "$s.queue.d"
              printf 'Follow the plan in %s and finish every item in %s/BACKLOG.md, as its Definition of Done describes.\n' \
                "$rel" "$(dirname "$rel")" >"$s.queue.d/$(date +%Y%m%d-%H%M%S)-plan.md"
              echo "[$(date -Is)] planned $rel; queued it" >>"$log"
            else
              echo "[$(date -Is)] planning failed; retrying in 30 minutes" >>"$log"; sleep 1800
            fi
          elif [[ ! -e $s.done ]]; then
            touch "$s.done"; echo "[$(date -Is)] goal met; run marked done (queue empty)" >>"$log"
          fi ;;
        unmet)
          rm -f "$s.done"
          if (( ++idle_since >= 4 )); then  # check idleness once a minute
            idle_since=0
            if [[ $(session_idle "$sid" "$IDLE_MINUTES") == idle ]]; then
              echo "[$(date -Is)] session idle with an unmet goal; nudging" >>"$log"
              type_into "$name" "$NUDGE"
            fi
          fi ;;
      esac
    done ) >/dev/null 2>&1 &
  local watcher=$!
  trap 'kill $watcher 2>/dev/null' EXIT

  while true; do
    goal="$(cat "$s.goal.md")"$'\n\n'"$GOAL_SUFFIX"  # re-read: a queued goal may have replaced it
    local args=(--permission-mode "$PERMISSION_MODE" --append-system-prompt "$SYSTEM_APPEND")
    if [[ -e $s.started ]]; then
      echo "[$(date -Is)] resuming session $sid" >>"$log"
      args+=(--resume "$sid")
      # Re-arm the goal unless it was already met.
      [[ -e $s.done ]] || args+=("/goal $goal")
    else
      echo "[$(date -Is)] starting session $sid with goal" >>"$log"
      touch "$s.started"
      args+=(--session-id "$sid" "/goal $goal")
    fi
    set +e
    CLAUDE_CONFIG_DIR="$PROFILE" "$CLAUDE_BIN" "${args[@]}"
    local code=$?
    set -e
    echo "[$(date -Is)] claude exited with code $code" >>"$log"
    if [[ $code == 0 ]]; then
      echo "Claude exited normally; the supervisor is stopping. ('auto-claude.sh resume' to continue.)"
      break
    fi
    echo "Claude exited with code $code; restarting in ${RESTART_DELAY}s (Ctrl-C to abort)..."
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
    claude_bin="$(command -v "${AUTO_CLAUDE_BIN:-claude}")" || die "claude not found on PATH"
    [[ -f $PROFILE/settings.json ]] || die "profile $PROFILE has no settings.json"
    name="$(run_name "$dir")"
    tm "$name" has-session -t "$name" 2>/dev/null && die "already running — '$0 attach $dir', or '$0 stop $dir' first"
    # Main agent + CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS (3 in the profile).
    check_budget 4 "claude:$name" || die "not starting '$name'"
    mkdir -p "$STATE_DIR"
    s="$STATE_DIR/$name"
    goal_text="$(read_goal "$goal")" || exit 1
    printf '%s\n' "$goal_text" >"$s.goal.md"
    rm -rf "$s.queue.d"
    printf '%s\n' "$dir" >"$s.dir"
    python3 -c 'import uuid; print(uuid.uuid4())' >"$s.session"
    {
      printf 'CLAUDE_BIN=%q\n' "$claude_bin"
      printf 'PERMISSION_MODE=%q\n' "${AUTO_CLAUDE_PERMISSION_MODE:-bypassPermissions}"
      printf 'RESTART_DELAY=%q\n' "${AUTO_CLAUDE_RESTART_DELAY:-30}"
      printf 'IDLE_MINUTES=%q\n' "${AUTO_CLAUDE_IDLE_MINUTES:-15}"
      printf 'AUTOPLAN=%q\n' "${AUTO_CLAUDE_AUTOPLAN:-0}"
      printf 'MAX_CYCLES=%q\n' "${AUTO_CLAUDE_MAX_CYCLES:-0}"
    } >"$s.env"
    rm -f "$s.started" "$s.done" "$s.cycle"
    prepare_profile "$dir"
    install_unit
    systemctl --user stop "$(unit "$name")" 2>/dev/null || true
    systemctl --user enable --now "$(unit "$name")"
    echo "Started '$name' in $dir (restarts on crash and reboot)"
    echo "  attach: $0 attach $dir   (detach with Ctrl-b d)"
    echo "  stop:   $0 stop $dir"
    ;;
  resume)
    [[ $# -ge 1 ]] || die "usage: $0 resume <project-dir>"
    name="$(run_name "$1")"
    [[ -e $STATE_DIR/$name.session ]] || die "no run recorded for $1 — use start"
    check_budget 4 "claude:$name" || die "not resuming '$name'"
    rm -f "$STATE_DIR/$name.done"
    prepare_profile "$(cat "$STATE_DIR/$name.dir")"
    install_unit
    systemctl --user enable -q "$(unit "$name")"
    systemctl --user restart "$(unit "$name")"
    echo "Resumed '$name' — attach with: $0 attach $1"
    ;;
  attach)
    [[ $# -ge 1 ]] || die "usage: $0 attach <project-dir>"
    name="$(run_name "$1")"
    tm "$name" has-session -t "$name" 2>/dev/null || die "'$name' is not running (try: $0 resume $1)"
    exec tmux -L "auto-claude-$name" attach -t "$name"
    ;;
  queue)
    [[ $# -ge 2 ]] || die "usage: $0 queue <project-dir> <goal-text | @goal-file>"
    name="$(run_name "$1")"; s="$STATE_DIR/$name"
    [[ -e $s.session ]] || die "no run recorded for $1 — use start"
    goal_text="$(read_goal "$2")" || exit 1
    mkdir -p "$s.queue.d"
    f="$s.queue.d/$(date +%Y%m%d-%H%M%S)-$$.md"
    printf '%s\n' "$goal_text" >"$f"
    echo "Queued goal $(basename "$f") for '$name' ($(find "$s.queue.d" -name '*.md' | wc -l) waiting)."
    if [[ -e $s.done ]]; then
      mv "$f" "$s.goal.md"
      echo "The previous goal is already met; resuming with this one now."
      exec "$SELF" resume "$1"
    fi
    ;;
  steer)
    [[ $# -ge 2 ]] || die "usage: $0 steer <project-dir> \"<message>\""
    name="$(run_name "$1")"
    tm "$name" has-session -t "$name" 2>/dev/null || die "'$name' is not running"
    tm "$name" send-keys -t "$name" -l "$2"
    sleep 0.3
    tm "$name" send-keys -t "$name" Enter
    echo "Message typed into '$name' (Claude queues it if it's mid-turn)."
    ;;
  stop)
    [[ $# -ge 1 ]] || die "usage: $0 stop <project-dir>"
    name="$(run_name "$1")"
    systemctl --user disable --now "$(unit "$name")" && echo "stopped (won't restart at boot; '$0 resume' to continue)"
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <project-dir>"
    name="$(run_name "$1")"; s="$STATE_DIR/$name"
    systemctl --user status --no-pager "$(unit "$name")" || true
    [[ -e $s.session ]] && echo "session: $(cat "$s.session")   goal: $(goal_state "$(cat "$s.session")" "$s.goal.md")   queued: $(find "$s.queue.d" -name '*.md' 2>/dev/null | wc -l)"
    echo "--- supervisor log ---"; tail -n 10 "$s.log" 2>/dev/null || echo "(no log yet)"
    ;;
  list)
    found=0
    for f in "$STATE_DIR"/*.session; do
      [[ -e $f ]] || continue
      found=1
      n="$(basename "$f" .session)"
      if tm "$n" has-session -t "$n" 2>/dev/null; then
        [[ -e $STATE_DIR/$n.done ]] && st="done" || st="running"
      else
        [[ -e $STATE_DIR/$n.done ]] && st="done" || st="stopped"
      fi
      printf '%-24s %-8s boot:%-9s %s\n' "$n" "$st" "$(systemctl --user is-enabled "$(unit "$n")" 2>/dev/null || true)" "$(cat "$STATE_DIR/$n.dir")"
    done
    [[ $found == 1 ]] || echo "no runs recorded"
    ;;
  __launch)  # called by systemd
    name="$1"; s="$STATE_DIR/$name"
    [[ -e $s.session ]] || die "no state for $name"
    if [[ -e $s.done ]]; then echo "$name: goal already met; not relaunching"; exit 0; fi
    tm "$name" has-session -t "$name" 2>/dev/null && exit 0
    tm "$name" new-session -d -s "$name" -x 200 -y 50 -c "$(cat "$s.dir")" \
      "$(printf '%q' "$SELF") __loop $(printf '%q' "$name"); echo; echo 'auto-claude finished. Press Enter to close.'; read"
    ;;
  __kill)  # called by systemd
    tm "$1" kill-server 2>/dev/null || true
    ;;
  __loop)
    run_loop "$@"
    ;;
  *)
    sed -n '2,29p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
