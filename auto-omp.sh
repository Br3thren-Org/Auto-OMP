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
#
# The first launch sends the goal; every later launch (crash, reboot, resume)
# runs `omp --continue` in the project so the same session carries on.
# omp exiting 0 (goal complete, or you quit) marks the run done: it will not
# be restarted at boot until you `start` or `resume` it again.
set -euo pipefail

STATE_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_NAME="auto-omp@.service"
SELF="$(realpath "$0")"

die() { echo "auto-omp: $*" >&2; exit 1; }

session_name() {
  local dir; dir="$(cd "$1" 2>/dev/null && pwd)" || die "no such directory: $1"
  echo "omp-$(basename "$dir" | tr -c 'A-Za-z0-9_-' '_' | sed 's/_*$//')"
}
# One tmux server per project, so stopping one unit can't take others down.
tm() { local name="$1"; shift; tmux -L "auto-$name" "$@"; }
unit() { echo "auto-omp@$1.service"; }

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

# Internal: the supervised loop that runs inside tmux.
run_loop() {
  local name="$1" s="$STATE_DIR/$1"
  # shellcheck disable=SC1090
  source "$s.env"
  cd "$(cat "$s.dir")"
  local log="$s.log"
  while true; do
    set +e
    if [[ -e $s.started ]]; then
      echo "[$(date -Is)] resuming omp (--continue)" >>"$log"
      "$OMP_BIN" --continue --approval-mode "$APPROVAL_MODE"
    else
      echo "[$(date -Is)] starting omp with goal" >>"$log"
      touch "$s.started"
      "$OMP_BIN" --goal "$(cat "$s.goal.md")" --approval-mode "$APPROVAL_MODE"
    fi
    local code=$?
    set -e
    echo "[$(date -Is)] omp exited with code $code" >>"$log"
    if [[ $code == 0 ]]; then
      touch "$s.done"
      echo "omp exited cleanly; run marked done (won't restart at boot)."
      break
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
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
