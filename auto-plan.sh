#!/usr/bin/env bash
# Plan the next cycle of work for a repo whose current goal is finished.
#
#   auto-plan.sh <repo> <omp|claude> [previous-goal-file]
#
# Runs a one-shot planning agent that studies the repo and the previous goal,
# then writes and commits docs/goals/cycle-N/GOAL.md and BACKLOG.md. Prints the
# GOAL.md path on success.
#
# The backlog is then held to the team's format (team-backlog.py lint). If the team's tools would
# drop or misread a line, the planner gets the list of problems and one more run to fix them. If the
# backlog is still wrong after that, the plan stays committed and the GOAL.md path is still printed,
# but the exit status is 3: fix the lines it lists before a team starts on that cycle.
#
#   omp:    omp -p with omp's default model (or AUTO_PLAN_OMP_MODEL), then
#           AUTO_PLAN_OMP_FALLBACK if that is set and the first model fails
#   claude: claude -p in the auto-claude profile with AUTO_PLAN_CLAUDE_MODEL (default "sonnet")
#
# If the repo has an auto-team roster (~/.omp/auto-team/<repo>/roster), the planner uses its lanes
# as the backlog's area names, so lanes and the area cap keep working in the new cycle, and sizes
# the backlog to the team (about three items per agent, 30 to 100).
# Areas also come from the repo's area briefs (docs/goals/roles/<area>.md).
# If the repo has docs/goals/ROADMAP.md, every cycle is planned as the next step along it, so an
# unattended team keeps heading for the same long-term target instead of choosing afresh each cycle.
set -euo pipefail

# The planner itself is autoteam/planner.py. It starts omp or claude, which get this shell's environment and not what
# starting python3 makes of it (autoteam/cli.py).
exec {env}< <(env -0); AUTO_TEAM_ENV=$env exec python3 -X utf8 "$(dirname "$(realpath "$0")")/autoteam" __plan "$@"
