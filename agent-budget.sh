# Shared agent budget for auto-omp.sh and auto-claude.sh (sourced). The team commands have the same rules in autoteam/budget.py.
#
# Many providers cap concurrent requests. The budget is AUTO_AGENT_BUDGET if set, else the number in
# ~/.config/auto-omp/budget ('auto-team.sh budget N' writes it), else 4. Every run records how
# many agents it can use at once (AGENTS= in its .env: main agent + its subagent limit). A run only
# starts if the live runs plus the new one fit in the budget. A run is live while its tmux session
# is up and it isn't marked done or failed.

AGENT_BUDGET="${AUTO_AGENT_BUDGET:-$(cat "${XDG_CONFIG_HOME:-$HOME/.config}/auto-omp/budget" 2>/dev/null || echo 4)}"
# The PATH the agents' units run with (%h is the home directory, as systemd writes it).
AGENT_PATH='%h/.local/bin:/usr/local/bin:/usr/bin:/bin'
BUDGET_OMP_DIR="${AUTO_OMP_LOG_DIR:-$HOME/.omp/auto-omp}"
BUDGET_CLAUDE_DIR="${AUTO_CLAUDE_STATE_DIR:-${AUTO_CLAUDE_PROFILE:-$HOME/.claude-auto}/auto-claude}"

# Print "<agents> <runner>:<name>" for every live run.
live_runs() {
  local f n a
  for f in "$BUDGET_OMP_DIR"/*.env; do
    [[ -e $f ]] || continue
    n="$(basename "$f" .env)"
    [[ -e ${f%.env}.done || -e ${f%.env}.failed ]] && continue
    tmux -L "auto-$n" has-session -t "$n" 2>/dev/null || continue
    a="$(sed -n 's/^AGENTS=//p' "$f")"
    echo "${a:-4} omp:$n"
  done
  for f in "$BUDGET_CLAUDE_DIR"/*.env; do
    [[ -e $f ]] || continue
    n="$(basename "$f" .env)"
    [[ -e ${f%.env}.done ]] && continue
    tmux -L "auto-claude-$n" has-session -t "$n" 2>/dev/null || continue
    a="$(sed -n 's/^AGENTS=//p' "$f")"
    echo "${a:-4} claude:$n"
  done
}

# check_budget <agents wanted> <runner:name to ignore, e.g. the run being restarted>
check_budget() {
  local want="$1" skip="${2:-}" used=0 a r
  while read -r a r; do
    [[ -n $r && $r != "$skip" ]] && used=$((used + a))
  done < <(live_runs)
  if (( used + want > AGENT_BUDGET )); then
    echo "agent budget: $used of $AGENT_BUDGET agents already in use, and this run needs $want. Live runs:" >&2
    live_runs | sed 's/^/  /' >&2
    return 1
  fi
}
