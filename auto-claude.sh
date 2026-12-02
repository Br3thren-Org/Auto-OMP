#!/usr/bin/env bash
# Run Claude Code (OpenScale profile) in /goal mode, unattended, 24/7 —
# supervised by a systemd user service so it survives logouts, crashes, reboots.
#
#   auto-claude.sh start  <project-dir> <goal-text | @goal-file>   # new goal
#   auto-claude.sh watch  <project-dir>    # follow the live log (Ctrl-C to leave)
#   auto-claude.sh steer  <project-dir> "<message>"   # interrupt and redirect it
#   auto-claude.sh status <project-dir>
#   auto-claude.sh stop   <project-dir>    # stop and don't restart at boot
#   auto-claude.sh resume <project-dir>    # restart a stopped run
#   auto-claude.sh list
#
# First launch runs `claude -p "/goal …"`; every later launch (crash, reboot,
# steer, resume) runs `claude -p --continue "/goal …"` so the same conversation
# carries on. Claude exiting 0 means the goal evaluator judged it met: the run
# is marked done and won't restart until you `start` or `resume` it again.
set -euo pipefail

STATE_DIR="${AUTO_CLAUDE_STATE_DIR:-$HOME/.claude-openscale/auto-claude}"
PROFILE="${AUTO_CLAUDE_PROFILE:-$HOME/.claude-openscale}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-claude@.service"
SELF="$(realpath "$0")"

die() { echo "auto-claude: $*" >&2; exit 1; }

run_name() {
  local dir; dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
  echo "$(basename "$dir" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"
}
unit() { echo "auto-claude@$1.service"; }

install_unit() {
  mkdir -p "$UNIT_DIR"
  local tmp; tmp="$(mktemp)"
  cat >"$tmp" <<EOF
[Unit]
Description=Auto-Claude goal runner (%i)
StartLimitIntervalSec=0

[Service]
Type=simple
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$(printf '%q' "$SELF") __run %i
Restart=on-failure
RestartSec=${AUTO_CLAUDE_RESTART_DELAY:-30}
KillSignal=SIGINT
TimeoutStopSec=30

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

# Turn Claude's stream-json into a readable log.
FMT='
import json, sys, datetime
def out(s):
    print(s, flush=True)
for line in sys.stdin:
    try:
        ev = json.loads(line)
    except Exception:
        out(line.rstrip()); continue
    t, ts = ev.get("type"), datetime.datetime.now().strftime("%H:%M:%S")
    if t == "assistant":
        for b in ev.get("message", {}).get("content", []):
            if b.get("type") == "text" and b.get("text", "").strip():
                who = "subagent" if ev.get("parent_tool_use_id") else "claude"
                txt = b.get("text", "").strip()
                out(f"[{ts}] {who}: {txt}")
            elif b.get("type") == "tool_use":
                inp = b.get("input", {})
                arg = inp.get("command") or inp.get("file_path") or inp.get("description") or inp.get("pattern") or ""
                tool = b.get("name")
                out(f"[{ts}]   -> {tool} {str(arg)[:160]}")
    elif t == "result":
        why = ev.get("terminal_reason") or ev.get("subtype")
        err = ev.get("is_error")
        out(f"[{ts}] == result: {why} error={err}")
'

claude_run() {  # claude_run <continue:0|1> <prompt>
  local cont="$1" prompt="$2" log="$3"
  local args=(-p --permission-mode "$APPROVAL_MODE" --permission-prompts none
              --output-format stream-json --verbose
              --append-system-prompt "$SYSTEM_APPEND")
  [[ $cont == 1 ]] && args+=(--continue)
  set +e
  CLAUDE_CONFIG_DIR="$PROFILE" "$CLAUDE_BIN" "${args[@]}" "$prompt" 2>>"$log.stderr" \
    | python3 -u -c "$FMT" >>"$log"
  local code=${PIPESTATUS[0]}
  set -e
  return "$code"
}

SYSTEM_APPEND='You are running unattended in a 24/7 loop with no human watching. Never stop to ask questions: make a reasonable assumption, note it, and continue. Before starting any non-trivial feature, ask the architect subagent for a plan; after finishing a chunk of work, ask it to review, and fix what it finds. Commit to git after each working milestone with a clear message.'

# Internal: one supervised run (called by systemd; non-zero exit => restart).
run_once() {
  local name="$1" s="$STATE_DIR/$1"
  # shellcheck disable=SC1090
  source "$s.env"
  cd "$(cat "$s.dir")"
  local log="$s.log" goal
  goal="$(cat "$s.goal.md")

Only treat this goal as met when everything is implemented, tested and working, and the architect subagent's most recent review found no important issues."
  [[ -e $s.done ]] && { echo "[$(date -Is)] marked done; nothing to do" >>"$log"; exit 0; }

  if [[ -e $s.steer ]]; then
    local msg; msg="$(cat "$s.steer")"; rm -f "$s.steer"
    echo "[$(date -Is)] == steering: $msg" >>"$log"
    local scode=0
    claude_run 1 "$msg" "$log" || scode=$?
    if [[ $scode != 0 ]]; then
      # Don't lose the message: re-queue it and let systemd retry.
      [[ -e $s.steer ]] || printf '%s\n' "$msg" >"$s.steer"
      echo "[$(date -Is)] == steering turn failed (code $scode); re-queued" >>"$log"
      exit "$scode"
    fi
  fi

  local code
  if [[ -e $s.started ]]; then
    echo "[$(date -Is)] == resuming goal (--continue)" >>"$log"
    claude_run 1 "/goal $goal" "$log" && code=0 || code=$?
  else
    echo "[$(date -Is)] == starting goal" >>"$log"
    touch "$s.started"
    claude_run 0 "/goal $goal" "$log" && code=0 || code=$?
  fi
  echo "[$(date -Is)] == claude exited with code $code" >>"$log"
  if [[ $code == 0 ]]; then
    touch "$s.done"
    echo "[$(date -Is)] == goal met; run marked done" >>"$log"
  fi
  exit "$code"
}

cmd="${1:-}"; shift || true
case "$cmd" in
  start)
    [[ $# -ge 2 ]] || die "usage: $0 start <project-dir> <goal-text | @goal-file>"
    dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
    goal="$2"
    claude_bin="$(command -v "${AUTO_CLAUDE_BIN:-claude}")" || die "claude not found on PATH"
    [[ -f $PROFILE/settings.json ]] || die "profile $PROFILE has no settings.json"
    name="$(run_name "$dir")"
    systemctl --user is-active -q "$(unit "$name")" && die "already running — '$0 stop $dir' first"
    mkdir -p "$STATE_DIR"
    s="$STATE_DIR/$name"
    if [[ $goal == @* ]]; then
      cp "${goal#@}" "$s.goal.md" || die "cannot read goal file ${goal#@}"
    else
      printf '%s\n' "$goal" >"$s.goal.md"
    fi
    printf '%s\n' "$dir" >"$s.dir"
    {
      printf 'CLAUDE_BIN=%q\n' "$claude_bin"
      printf 'APPROVAL_MODE=%q\n' "${AUTO_CLAUDE_PERMISSION_MODE:-bypassPermissions}"
    } >"$s.env"
    rm -f "$s.started" "$s.done" "$s.steer"
    install_unit
    systemctl --user enable --now "$(unit "$name")"
    echo "Started '$name' in $dir (restarts on crash and reboot)"
    echo "  watch:  $0 watch $dir"
    echo "  steer:  $0 steer $dir \"…\""
    echo "  stop:   $0 stop $dir"
    ;;
  resume)
    [[ $# -ge 1 ]] || die "usage: $0 resume <project-dir>"
    name="$(run_name "$1")"
    [[ -e $STATE_DIR/$name.dir ]] || die "no run recorded for $1 — use start"
    rm -f "$STATE_DIR/$name.done"
    install_unit
    systemctl --user enable -q "$(unit "$name")"
    systemctl --user restart "$(unit "$name")"
    echo "Resumed '$name'"
    ;;
  steer)
    [[ $# -ge 2 ]] || die "usage: $0 steer <project-dir> \"<message>\""
    name="$(run_name "$1")"
    [[ -e $STATE_DIR/$name.dir ]] || die "no run recorded for $1"
    printf '%s\n' "$2" >"$STATE_DIR/$name.steer"
    rm -f "$STATE_DIR/$name.done"
    systemctl --user enable -q "$(unit "$name")"
    systemctl --user restart "$(unit "$name")"
    echo "Steering message sent; '$name' restarted with it."
    ;;
  watch)
    [[ $# -ge 1 ]] || die "usage: $0 watch <project-dir>"
    exec tail -n 40 -F "$STATE_DIR/$(run_name "$1").log"
    ;;
  stop)
    [[ $# -ge 1 ]] || die "usage: $0 stop <project-dir>"
    name="$(run_name "$1")"
    systemctl --user disable --now "$(unit "$name")" && echo "stopped (won't restart at boot; '$0 resume' to continue)"
    ;;
  status)
    [[ $# -ge 1 ]] || die "usage: $0 status <project-dir>"
    name="$(run_name "$1")"
    systemctl --user status --no-pager "$(unit "$name")" || true
    [[ -e $STATE_DIR/$name.done ]] && echo "(goal met; run marked done)"
    echo "--- log ---"; tail -n 15 "$STATE_DIR/$name.log" 2>/dev/null || echo "(no log yet)"
    ;;
  list)
    found=0
    for f in "$STATE_DIR"/*.dir; do
      [[ -e $f ]] || continue
      found=1
      n="$(basename "$f" .dir)"
      if [[ -e $STATE_DIR/$n.done ]]; then st=done
      elif systemctl --user is-active -q "$(unit "$n")"; then st=running
      else st=stopped; fi
      printf '%-24s %-8s boot:%-9s %s\n' "$n" "$st" "$(systemctl --user is-enabled "$(unit "$n")" 2>/dev/null || true)" "$(cat "$f")"
    done
    [[ $found == 1 ]] || echo "no runs recorded"
    ;;
  __run)
    run_once "$@"
    ;;
  *)
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
