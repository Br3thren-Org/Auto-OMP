#!/usr/bin/env bash
# Run Claude Code (OpenScale profile) on a /goal, unattended and 24/7, in an
# attachable tmux session supervised by a systemd user service (survives
# crashes, logouts and reboots).
#
#   auto-claude.sh start  <project-dir> <goal-text | @goal-file>   # new goal
#   auto-claude.sh attach <project-dir>    # watch / type to it (detach: Ctrl-b d)
#   auto-claude.sh steer  <project-dir> "<message>"   # type a message into it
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
set -euo pipefail

STATE_DIR="${AUTO_CLAUDE_STATE_DIR:-$HOME/.claude-openscale/auto-claude}"
PROFILE="${AUTO_CLAUDE_PROFILE:-$HOME/.claude-openscale}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-claude@.service"
SELF="$(realpath "$0")"

SYSTEM_APPEND='You are running unattended in a 24/7 loop; the user may attach and type at any time, but usually nobody is watching. Never stop to ask questions: make a reasonable assumption, note it, and continue. Before starting any non-trivial feature, ask the architect subagent for a plan; after finishing a chunk of work, ask it to review, and fix what it finds. Commit to git after each working milestone with a clear message.'
GOAL_SUFFIX='Only treat this goal as met when everything is implemented, tested and working, and the architect subagent'"'"'s most recent review found no important issues.'

die() { echo "auto-claude: $*" >&2; exit 1; }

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
goal_state() {
  local sid="$1" f
  f="$(find "$PROFILE/projects" -maxdepth 2 -name "$sid.jsonl" 2>/dev/null | head -1)"
  [[ -n $f ]] || { echo none; return; }
  python3 - "$f" <<'EOF'
import json, sys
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
print(state)
EOF
}

# Internal: supervised loop that runs inside tmux.
run_loop() {
  local name="$1" s="$STATE_DIR/$1"
  # shellcheck disable=SC1090
  source "$s.env"
  cd "$(cat "$s.dir")"
  local log="$s.log" sid goal
  sid="$(cat "$s.session")"
  goal="$(cat "$s.goal.md")"$'\n\n'"$GOAL_SUFFIX"

  # Watcher: mark the run done/undone from the transcript's goal status.
  ( while sleep 15; do
      case "$(goal_state "$sid")" in
        met)   [[ -e $s.done ]] || { touch "$s.done"; echo "[$(date -Is)] goal met; run marked done" >>"$log"; } ;;
        unmet) rm -f "$s.done" ;;
      esac
    done ) &
  local watcher=$!
  trap 'kill $watcher 2>/dev/null' EXIT

  while true; do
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
    mkdir -p "$STATE_DIR"
    s="$STATE_DIR/$name"
    if [[ $goal == @* ]]; then
      cp "${goal#@}" "$s.goal.md" || die "cannot read goal file ${goal#@}"
    else
      printf '%s\n' "$goal" >"$s.goal.md"
    fi
    printf '%s\n' "$dir" >"$s.dir"
    python3 -c 'import uuid; print(uuid.uuid4())' >"$s.session"
    {
      printf 'CLAUDE_BIN=%q\n' "$claude_bin"
      printf 'PERMISSION_MODE=%q\n' "${AUTO_CLAUDE_PERMISSION_MODE:-bypassPermissions}"
      printf 'RESTART_DELAY=%q\n' "${AUTO_CLAUDE_RESTART_DELAY:-30}"
    } >"$s.env"
    rm -f "$s.started" "$s.done"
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
    [[ -e $s.session ]] && echo "session: $(cat "$s.session")   goal: $(goal_state "$(cat "$s.session")")"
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
    sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
