"""limit.py <seconds | gently> <command...>: run a command on Windows with a time limit, or at a low priority, and end as it ends."""
import os
import signal
import sys

signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl-C ends it without a word: its output may be a gate's log
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from autoteam.system.windows import run_limited, run_through  # noqa: E402

how, *argv = sys.argv[1:]
os._exit(run_through(argv) if how == "gently" else run_limited(how, *argv))
