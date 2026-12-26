# One omp agent: `auto-omp.sh`

```bash
./auto-omp.sh start  ~/code/my-app @goal.md   # or a goal string
./auto-omp.sh attach ~/code/my-app            # the live omp session (detach: Ctrl-b d)
./auto-omp.sh status ~/code/my-app            # service status and recent log
./auto-omp.sh goal-state ~/code/my-app        # active | paused | complete | none
./auto-omp.sh stop   ~/code/my-app            # stop, and don't restart at boot
./auto-omp.sh resume ~/code/my-app
./auto-omp.sh list
```

- Each run is a systemd user service, `auto-omp@<project>.service`, running omp in goal mode in its own
  tmux server (`tmux -L auto-omp-<project>`). The first launch sends the goal. Every later launch (crash,
  reboot, `resume`) runs `omp --continue`, so the same session carries on.
- omp exiting cleanly with its goal complete marks the run done: it won't restart at boot until you
  `start` or `resume` it. A clean exit while the goal is still active or paused restarts like a crash,
  because omp can close its session mid-goal. To end a run on purpose, use `stop`; quitting omp by hand
  just restarts it.
- **Watchdog**, checked every minute:
  - **Paused goals:** omp pauses a goal whenever it is stopped, and `--continue` keeps it paused. The
    watchdog types `/goal resume`, so a run always picks up where it left off. Pausing by hand while
    attached therefore doesn't stick; stop the run instead.
  - **Stalls:** omp's goal mode can sit idle with the goal still active (for example when its
    auto-continue tick is dropped while an agent-end advisor runs). After `AUTO_OMP_IDLE_MINUTES` of
    idleness with an active goal, the watchdog types a nudge.
  - **Failing calls:** after a temporary error (rate limit, overload, network) the pause before each nudge
    doubles, up to an hour. A refused key, a billing error or an unknown model that outlasts one nudge marks
    the run BLOCKED and stops the nudges; `status` shows why, and `resume` tries again.
- **Restarts:** a session that was ended for a fresh one restarts at once. omp exiting within a minute
  of its start is restarted after 30 s, 60 s, 2 min and so on up to 10 min, and after
  `AUTO_OMP_MAX_RESTARTS` times in a row the run is marked FAILED. A reboot tries a failed run again.
- **No root:** agents run in yolo mode, so on a machine with passwordless sudo they could change the
  host. Every run puts `guard/` first on omp's `PATH`: its `sudo`, `su`, `pkexec`, `doas`, `run0` and
  `setenforce` refuse and tell the agent to record a blocker instead, and every team prompt forbids
  acting as root or changing the host. It is a guard, not a sandbox (`/usr/bin/sudo` still works);
  the real fix is not giving the agents' user passwordless sudo. `AUTO_OMP_ALLOW_SUDO=1` at start opts out.
- State and logs live in `~/.omp/auto-omp/`.

The model, the watchdog's times, the restarts and the rest are set in front of `start`, for example
`AUTO_OMP_MODEL=openscale/deepseek/deepseek-v4.1-flash ./auto-omp.sh start ...`:
[every variable and its default](settings.md#in-the-environment). To keep a long run using omp's own tools, see
[Keeping tool habits](tool-habits.md).
