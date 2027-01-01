"""The team commands: what is called what, what it takes, and how it ends."""
import contextlib
import importlib
import os
import signal
import sys


def take_back_environment():
    """Starting python3 can change the environment: a version manager's python3 rewrites PATH and adds variables,
    and Python sets LC_CTYPE when there is no locale. The roster's and the caller's commands are to get the
    caller's own, which auto-team.sh hands on in an open file."""
    with open(int(os.environ["AUTO_TEAM_ENV"]), "rb") as f:
        variables = f.read().split(b"\0")[:-1]
    if not variables:  # going on without PATH, HOME and TMUX would be another home, and an agent taken for the operator
        sys.exit("auto-team: the environment could not be read ('env' did not run); nothing was done")
    os.environ.clear()
    for v in variables:
        name, _, value = v.partition(b"=")
        os.environb[name] = value


if "AUTO_TEAM_ENV" in os.environ:  # first of all: the modules below read the environment when they are imported
    take_back_environment()

from . import agents, batch, doctor, landing, life, steering  # noqa: E402
from .architect import USAGE, architect  # noqa: E402
from .budget import budget  # noqa: E402
from .gitrepo import Stop  # noqa: E402
from .heavy import heavy  # noqa: E402
from .pilot import pilot  # noqa: E402
from .planner import planner  # noqa: E402
from .system import begin, help_text, unread  # noqa: E402
from .texts import SELF  # noqa: E402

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
    "land": (landing.land, 0, "", sys.maxsize),
    "land-batch": (landing.land_batch, 0, "", sys.maxsize),
    "add": (steering.add, 2, 'add <repo> "<area>, S|M|L, P0|P1|P2[ [stack]| [tester]]: <title> — <criterion>"... (or @file, one item per line)', sys.maxsize),
    "wontfix": (steering.wontfix, 3, 'wontfix <repo> <item> "<reason>"', 1),
    "land-commit": (steering.land_commit, 2, "land-commit <repo> <branch-or-commit> [--no-gate]", sys.maxsize),
    "doctor": (doctor.doctor, 1, doctor.USAGE, sys.maxsize),
    "start": (life.start, 2, "start <repo> <goal-text | @goal-file> [coders | @roster-file]", 1),
    "architect": (architect, 2, USAGE, sys.maxsize),
    "stop": (life.stop, 1, "stop <repo>"),
    "resume": (life.resume, 1, "resume <repo>"),
    "cancel": (life.cancel, 2, "cancel <repo> <agent>"),
    "retry": (life.retry, 2, "retry <repo> <agent>"),
    "route": (life.show_route, 1, "route <repo> [<agent> <fast|balanced|strong | provider/model | auto>]", sys.maxsize),
    "__route": (life.next_route, 2, "__route <repo> <agent>"),  # auto-omp.sh asks for an agent's next session
    "advisors": (life.advisors, 1, "advisors <repo>"),
    "budget": (budget, 0, "budget [N]", 1),
    "fresh": (life.fresh, 0, "fresh", 1),
    "__batch-guard": (batch.guard, 0, ""),  # git runs it (install_batch_guard)
    "__pilot": (pilot, 1, "__pilot <name>"),  # systemd runs it
    "__plan": (planner, 0, "", sys.maxsize),  # auto-plan.sh
}
# Their modules read omp's sessions, with much that no agent's command needs: they are imported for these alone.
WATCHING = {  # name: (where it is, how many arguments it needs, its usage, how many more it may be given)
    "status": ("status.status", 1, "status <repo> [--json]", 1),
    "list": ("status.list_teams", 0, "", 0),
    "logs": ("status.logs", 2, "logs <repo> <agent> [--follow]", 1),
    "report": ("status.report", 1, "report <repo> [hours]", 1),
    "attach": ("status.attach", 1, "attach <repo> [agent]", 1),
    "rate": ("status.rate", 1, "rate <repo> [seconds] [--watch | --short | --short-advisors]", sys.maxsize),
    "view": ("view.view", 1, "view <repo> [--grid [tiles per page, 1-32]]", 2),
    "__names": ("view.names", 2, "", 0),  # what keeps the view current
    "__ui": ("view.ui", 2, "", 3),  # what its keys and buttons do
}


def command(name):
    """A command as COMMANDS has it, or None."""
    if name not in WATCHING:
        return COMMANDS.get(name)
    where, *rest = WATCHING[name]
    module, _, function = where.partition(".")
    return getattr(importlib.import_module(f"autoteam.{module}"), function), *rest


def usage():
    with open(os.path.join(os.path.dirname(__file__), "help.txt"), encoding="utf-8") as f:
        print(help_text(f.read()), end="", flush=True)


def main():
    begin()
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="surrogateescape")
    # As in a shell: a reader that stops early (| head), or Ctrl-C, ends the program without a word.
    if signal.getsignal(signal.SIGINT) is not signal.SIG_IGN:  # a job in a script's background ignores it
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    name, *args = [os.fsencode(a).decode("utf-8", "surrogateescape") for a in sys.argv[1:]] or [""]
    known = command(name)
    if not known:
        try:
            usage()
        except OSError as e:
            if unread(e):
                os._exit(141)
            raise
        sys.exit(name != "help")
    run, needs, how, *more = known
    if name in ("land", "land-batch", "land-commit", "add", "wontfix", "doctor", "start", "architect", "stop", "resume", "__pilot"):  # these take their time: what they say is seen at once, also in a pipe
        sys.stdout.reconfigure(line_buffering=True)
    try:
        if len(args) < needs:
            raise Stop(f"usage: {SELF} {how}")
        status = run(*args[:needs + sum(more)]) or 0
        sys.stdout.flush()
    except (Stop, OSError) as e:  # OSError: a full disk, a directory that may not be written to
        if unread(e):
            os._exit(141)
        with contextlib.suppress(OSError):  # stdout itself may be what failed
            sys.stdout.flush()
        print(f"auto-team: {e}", file=sys.stderr)
        status = 1
    sys.stderr.flush()
    os._exit(status)  # everything is written: nothing is left for Python to say
