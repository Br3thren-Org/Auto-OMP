"""The team commands: what is called what, what it takes, and how it ends."""
import contextlib
import os
import signal
import sys

from . import agents
from .gitrepo import Stop
from .heavy import heavy
from .texts import SELF

COMMANDS = {  # name: (function, how many arguments it needs, its usage, and how many more it may be given, if any)
    "todo": (agents.todo, 0, ""),
    "claim": (agents.claim, 1, "claim <item>"),
    "release": (agents.release, 1, "release <item>"),
    "claims": (agents.claims, 0, ""),
    "mine": (agents.mine, 0, ""),
    "next": (agents.next_entry, 0, ""),
    "queue": (agents.queue, 0, ""),
    "inbox": (agents.inbox, 0, ""),
    "tell": (agents.tell, 2, 'tell <agent> "<message>"'),
    "audit": (agents.audit, 0, ""),
    "audited": (agents.audited, 0, ""),
    "submit": (agents.submit, 2, 'submit <item> "<note>"'),
    "accept": (agents.accept, 1, 'accept <item> ["<reason>"]'),
    "reject": (agents.reject, 1, 'reject <item> ["<reason>"]', 1),
    "review": (agents.review, 0, ""),
    "reviewed": (agents.reviewed, 2, 'reviewed <item> "<notes>"'),
    "wait": (agents.wait, 0, ""),
    "heavy": (heavy, 1, "heavy <command...>", sys.maxsize),
}


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="surrogateescape")
    # As in a shell: a reader that stops early (| head), or Ctrl-C, ends the program without a word.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    name, args = sys.argv[1], [os.fsencode(a).decode("utf-8", "surrogateescape") for a in sys.argv[2:]]
    run, needs, usage, *more = COMMANDS[name]
    try:
        if len(args) < needs:
            raise Stop(f"usage: {SELF} {usage}")
        status = run(*args[:needs + sum(more)]) or 0
        sys.stdout.flush()
    except (Stop, OSError) as e:  # OSError: a full disk, a directory that may not be written to
        with contextlib.suppress(OSError):  # stdout itself may be what failed
            sys.stdout.flush()
        print(f"auto-team: {e}", file=sys.stderr)
        status = 1
    sys.stderr.flush()
    os._exit(status)  # everything is written: nothing is left for Python to say
