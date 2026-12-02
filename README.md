# Auto-OMP

Run [omp](https://github.com/can1357/oh-my-pi) unattended in goal mode, 24/7, inside tmux.

```bash
./auto-omp.sh start  ~/code/my-app "Build out the app described in SPEC.md: ..."
./auto-omp.sh start  ~/code/my-app @goal.md      # goal from a file
./auto-omp.sh attach ~/code/my-app               # watch / steer (detach: Ctrl-b d)
./auto-omp.sh status ~/code/my-app               # systemd status + recent log
./auto-omp.sh stop   ~/code/my-app               # stop, and don't restart at boot
./auto-omp.sh resume ~/code/my-app               # pick a stopped run back up
./auto-omp.sh list
```

- Each run is a systemd user service (`auto-omp@omp-<project>.service`, installed automatically to
  `~/.config/systemd/user/`), enabled at boot. Requires lingering (`loginctl enable-linger $USER`) so it starts
  without you logging in.
- omp's goal mode keeps working between turns until it judges the goal complete.
- First launch sends the goal; after a crash, reboot or `resume`, it runs `omp --continue` in the project so the
  same session carries on. Don't start other omp sessions in that project while it runs, or `--continue` may
  pick yours up instead.
- omp exiting cleanly (goal done, or you quit it) marks the run done — it won't restart at boot.
- Each run has its own tmux server (`tmux -L auto-omp-<project>`), separate from your own tmux.
- State, goal and logs live in `~/.omp/auto-omp/`.

Environment overrides: `AUTO_OMP_APPROVAL_MODE` (default `yolo`), `AUTO_OMP_RESTART_DELAY` (default `30` s),
`AUTO_OMP_LOG_DIR`, `AUTO_OMP_BIN`.

> `yolo` approves every tool call, shell commands included. Only point it at a project that lives in git and
> that you're happy for an agent to modify freely.
