"""T heavy: tests and builds, a few at a time."""
import os
import random
import re
import sys

from .gitrepo import Stop, here
from .roster import run_name
from .system import cpus, heavy_command, lock, run_through, try_lock


def heavy(*command):
    """Run a command in one of the machine's shared slots and end as it ends. This program keeps the slot for as long
    as the command runs, and the command does not have it: a process that it leaves behind (a preview server, a
    browser) would keep the slot for as long as that lives."""
    h = here()
    top = os.path.join(h.team_dir, "slots")
    os.makedirs(top, exist_ok=True)
    # Tests and builds use several cores each (pytest, mypy, vitest, tsc, next build), so a quarter
    # of the cores as slots already fills the machine; the slice caps them together.
    slots = os.environ.get("AUTO_TEAM_HEAVY_SLOTS") or str(cpus() // 4)
    if not re.fullmatch("[0-9]+", slots):
        raise Stop(f"AUTO_TEAM_HEAVY_SLOTS is '{slots}', but it takes a whole number of commands")
    slots = max(2, int(slots))
    argv = heavy_command(run_name(h.top), command)
    for n in range(slots):
        slot = try_lock(os.path.join(top, str(n)))
        if slot:
            with slot:
                return run_through(argv)
    print(f"auto-team: all {slots} heavy-command slots are busy; waiting for one", file=sys.stderr, flush=True)
    with lock(os.path.join(top, str(random.randrange(slots)))):
        return run_through(argv)
