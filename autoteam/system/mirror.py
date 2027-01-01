"""mirror.py <psmux> <server> <session> <name> <wait>: what a pane of the live view runs on Windows. It shows an agent's own terminal, and attaches again when that
ends. Started with -S, and with nothing of the package's: each tile has one. mirror.py <text>: what the line below the tiles says."""
import os
import subprocess
import sys
import time

if len(sys.argv) == 2:
    sys.exit(print(end=" " + sys.argv[1]))  # with no end of line, or the line would scroll away
psmux, server, session, name, wait = sys.argv[1:]
for variable in "TMUX", "TMUX_PANE", "PSMUX_TARGET_SESSION", "PSMUX_ACTIVE":  # the view's
    os.environ.pop(variable, None)
os.environ["PSMUX_ALLOW_NESTING"] = "1"  # not without PSMUX_SESSION: see enter() in windows.py. Here it would be typed into an agent's session
size = None
while size != (size := os.get_terminal_size()):  # the grid is being built: else every agent would draw its screen anew for each tile that is added
    time.sleep(float(wait))
while True:
    if subprocess.call([psmux, "-L", server, "attach", "-t", session], stderr=subprocess.DEVNULL):
        print(f"\x1b[2J\x1b[H{name} is not running. Ctrl-a o: overview", flush=True)
        time.sleep(5)
