# Working on Auto-OMP

## The files

| File | What it does |
| --- | --- |
| `auto-team.sh` | A team of omp agents on one repo; also the tool the agents call (`T`) |
| `auto-omp.sh` | A single omp agent in goal mode |
| `auto-claude.sh` | A single Claude Code agent driven by `/goal` |
| `auto-plan.sh` | A one-shot planner that writes the next cycle's goal and backlog |
| `agent-budget.sh` | Shared helper that keeps every run inside a concurrent-agent limit |
| `team-backlog.py` | Helper for `auto-team.sh`: lists claimable backlog items and checks claims |
| `team-route.py` | Helper: picks the model for an agent's next session from the roster |
| `team-state.py` | Helper: the team's state from its files, for `status`, `view`, `logs` and `report` |
| `team-render.py` | Checks a built site's pages as a browser draws them, for a team's `@render` line or by hand |
| `team-ui.py` | Helper: the overview screen `view` opens |
| `team-grid.py` | Helper: even layouts for the view's grid, 1 to 32 tiles |
| `team-sys.py` | Helper: the host's CPU, memory, GPUs, disk, network and busiest processes, for the overview's system panel |
| `team-rate.py` | Helper: tokens per second from omp's session files, for `rate` and the view's monitors |
| `remind.ts`, `remind-card.md` | The reminder card: the omp extension that repeats it, and the general card |
| `strict-lookups.yml` | The omp config overlay behind strict lookups |
| `omp_session.py` | Helper: reads omp's session files (goal state, failing calls) |
| `guard/` | Stand-ins for `sudo`, `su` and the like that refuse, first on every agent's `PATH` |

## Tests and benchmark

```bash
python3 -B -m unittest discover tests          # about 17 minutes; needs git and tmux
python3 -B tests/bench.py                      # this checkout
git worktree add /tmp/base 22a2a01             # the commit to compare with
python3 -B tests/bench.py --scripts /tmp/base --trials 3 team
```

Both use a fake omp (`tests/fakes/omp`) and a fake `systemctl` in a temporary HOME, with their own tmux
sockets: no network, no charges, and nothing outside that directory is touched. The benchmark's numbers
measure the orchestration only; they say nothing about how fast or good a real model is. The tests that
draw pages need Chromium or Chrome and are skipped without one. `ui` also reports
the view updater's steady-state process starts when `strace` is available (traced separately with
`--seccomp-bpf`, so it doesn't distort the CPU figure), alongside the whole-machine count.

## Editing the scripts while runs are live

The runners, the pilot and the planner execute these scripts continuously, and bash reads a script as
it runs. Never edit one in place while it may be running: write a copy, check it with `bash -n`, and
`mv` it over the original. A running team pilot keeps its old code until
`systemctl --user restart auto-team-pilot@<repo>`; don't restart it while it is planning, because that
kills the planner. `architect` and `architect --resume` restart it themselves.
