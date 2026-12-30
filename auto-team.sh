#!/usr/bin/env bash
# Run a team of omp agents on one repo, 24/7: 'auto-team.sh help' lists the commands (autoteam/help.txt). The program is the
# Python package autoteam/ beside this file; this only starts it. It takes this shell's place, so that the caller's processes
# look the same as without it: the program looks for the agent that calls it above itself. It gets the caller's environment in
# an open file, as starting python3 can change it (autoteam/cli.py). File names are UTF-8 to it in every locale (-X utf8), as
# they are to git.
exec {env}< <(env -0)
AUTO_TEAM_ENV=$env exec python3 -X utf8 "$(dirname "$(realpath "$0")")/autoteam" "$@"
