"""mirror.py <psmux> <server> <session> <name>: what a pane of the live view runs on Windows. It shows an agent's own terminal, and attaches again when that
ends. Started with -S, and with nothing of the package's: each tile has one."""
import os
import subprocess
import sys
import time

psmux, server, session, name = sys.argv[1:]
for variable in "TMUX", "TMUX_PANE", "PSMUX_SESSION", "PSMUX_TARGET_SESSION", "PSMUX_ACTIVE":  # the view's: psmux attaches nowhere from inside itself
    os.environ.pop(variable, None)
while True:
    if subprocess.call([psmux, "-L", server, "attach", "-t", session], stderr=subprocess.DEVNULL):
        print(f"\x1b[2J\x1b[H{name} is not running. Ctrl-a o: overview", flush=True)
        time.sleep(5)
