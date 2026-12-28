"""The operator's commands that change main while the team runs, or is stopped."""
import contextlib
import importlib
import os
import subprocess
import sys

from .board import Board, read
from .gitrepo import Stop, backlog_ref, check_no_main_checkout, commit_backlog, git, push_main, valid_item
from .roster import RUNS_DIR, agent_dir, load_team, read_team, run_name, team_file
from .system import cleaning_up, held_back, lock
from .texts import SELF

backlog = importlib.import_module("team-backlog")  # no name an import statement takes


@contextlib.contextmanager
def steer(repo):
    """The team of a repository, for a command that changes main from outside it. So it does what a landing does:
    nobody has main checked out, and the landing lock is held until the command ends."""
    r = git("-C", repo, "rev-parse", "--show-toplevel")
    if r.returncode:
        raise Stop(f"not a git repository: {repo}")
    top = r.stdout.rstrip("\n")
    recorded = read_team(team_file(top))
    if recorded:  # first of all: another repository of the same name has this team file too, and the team is where it says
        os.chdir(recorded["REPO"])
    team = load_team(top)
    os.makedirs(team.dir, exist_ok=True)
    check_no_main_checkout()
    with lock(f"{team.dir}/.land.lock", "waiting for the landing lock (a landing is in progress)..."):
        yield team


def main_now():
    return git("rev-parse", "--short", "main", check=True).stdout.rstrip("\n")


def add(repo, *new):
    items = []
    for a in new:
        if a.startswith("@"):
            path = a[1:]
            if not (os.path.isfile(path) and os.access(path, os.R_OK)):
                raise Stop(f"cannot read {path}")
            items += [line.strip() for line in read(path).split("\n") if line.strip()]
        else:
            items.append(a)
    if not items:
        raise Stop(f"no items to add in {' '.join(new)}")
    try:  # every item is checked before waiting for a landing, and before anything changes
        backlog.add("", "c0", items)
    except backlog.BadItem as e:
        sys.exit(str(e))
    with steer(repo) as team:
        ref = backlog_ref(git("rev-parse", "main", errors=None).stdout.rstrip("\n"))
        if not ref:
            raise Stop("no docs/goals/cycle-*/BACKLOG.md on main to add to: commit one first (auto-plan.sh writes a cycle's)")
        path = ref.partition(":")[2]
        cycle = path.removeprefix("docs/goals/cycle-").partition("/")[0]
        text = git("show", ref, check=True).stdout
        if text and not text.endswith("\n"):
            text += "\n"
        # The integrator files items on team/batch before they reach main: number past those too.
        lines = backlog.add(text + git("show", f"team/batch:{path}").stdout, f"c{cycle}", items)
        ids = " ".join(line.split(" ")[3] for line in lines)
        if not commit_backlog(ref, text + "".join(line + "\n" for line in lines), f"chore: add {ids} to the backlog"):
            raise Stop("main moved while the backlog was being changed, so nothing was added; run it again")
        board = Board(team.dir)
        board.log(f"operator added {ids}")
        push_main(team.dir)
        # Not to an agent whose run has ended: nobody reads its inbox, and an unread inbox keeps the
        # autopilot from handing over to the next cycle.
        for a in team.agents:
            run = f"{RUNS_DIR}/{run_name(agent_dir(team.repo, a.id))}"
            if not any(os.path.exists(f"{run}.{end}") for end in ("done", "failed")):
                board.deliver("operator", a.id, f"The operator added {ids} to the backlog ({path} on main). T todo lists what you can claim now.")
        print(f"added to {path} on main ({main_now()}): {ids}")
        warn_at_the_end(team, ids, path)


def warn_at_the_end(team, ids, path):
    """Say so if the cycle is ending: what was added will most likely not be built in it."""
    omp = os.path.join(os.path.dirname(SELF), "auto-omp.sh")
    if subprocess.run([omp, "goal-state", team.repo], stdout=subprocess.PIPE).stdout.strip() != b"complete":
        return
    print(f"auto-team: warning: the integrator has completed this cycle's goal, so the cycle is ending and {ids} will most likely not be built in it.",
          file=sys.stderr)
    cycle, last = (int(team.settings.get(k) or 0) for k in ("CYCLE", "MAX_CYCLES"))
    if (team.settings.get("AUTOPLAN") or "1") == "1" and (last == 0 or cycle < last):
        print("  The planner reads this backlog when it plans the next cycle and may take open items up, but it chooses freely\n"
              "  and nothing carries them over: check the next cycle's backlog and add them again if they are missing.", file=sys.stderr)
    else:
        print(f"  The autopilot is off or at its last cycle, so no next cycle is planned: they stay open in {path}.", file=sys.stderr)


def wontfix(repo, item, reason, *more):
    if more:
        raise Stop(f'usage: {SELF} wontfix <repo> <item> "<reason>"')
    valid_item(item)
    with steer(repo) as team:
        ref = backlog_ref(git("rev-parse", "main", errors=None).stdout.rstrip("\n"))
        if not ref:
            raise Stop("no docs/goals/cycle-*/BACKLOG.md on main")
        try:
            text = backlog.wontfix(git("show", ref, check=True).stdout, item, reason)
        except backlog.BadItem as e:
            sys.exit(str(e))
        board, held = Board(team.dir), False

        def give_back():
            if held:
                board.release(item)
        # Work in progress is not thrown away behind its holder's back. The item's claim is held while
        # main changes: an agent's claim either came first and is respected, or fails now and finds the
        # item closed when it tries again (T claim checks the backlog once more after taking a claim).
        with cleaning_up(give_back):
            with held_back():  # a signal between the two would leave a claim that nobody knows to give back
                held = board.claim(item, "operator", "")
            if not held:
                raise Stop(f"{item} is claimed by {board.owner(item) or 'someone'}: it has to be released first (or let it land)")
            entry = board.entry(item)
            if entry:
                raise Stop(f"{item} was handed in by {entry.coder} and is queued for review: it has to be rejected first (or let it land)")
            if not commit_backlog(ref, text, f"chore: mark {item} WONTFIX"):
                raise Stop(f"main moved while the backlog was being changed, so {item} is as it was; run it again")
            board.log(f"operator marked {item} WONTFIX: {reason}")
            push_main(team.dir)
            print(f"{item} is WONTFIX on main ({main_now()}); nobody can claim it now")
