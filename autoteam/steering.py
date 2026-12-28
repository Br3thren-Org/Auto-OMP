"""The operator's commands that change main while the team runs, or is stopped."""
import contextlib
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .board import Board, clear, read
from .gates import fast_gate, forget_records, render_check, render_wanted, tail
from .gitrepo import Stop, backlog_ref, check_no_main_checkout, commit_backlog, git, push_main, valid_item
from .roster import RUNS_DIR, agent_dir, load_team, read_team, run_name, safe, team_file
from .system import cleaning_up, held_back, in_a_run, lock, run_apart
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


def short(commit):
    return git("rev-parse", "--short", commit, check=True).stdout.rstrip("\n")


def main_now():
    return short("main")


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


def land_commit(repo, *args):
    gate, names = "--no-gate" not in args, [a for a in args if a != "--no-gate"]
    if len(names) != 1:
        raise Stop(f"usage: {SELF} land-commit <repo> <branch-or-commit> [--no-gate]")
    if in_a_run():
        raise Stop("land-commit is the operator's and is refused to agents: it goes round the team's review. Nothing was landed. "
                   "Integrator: commit on team/batch, then T land-batch (it takes a batch of notes without an item, too). Everyone else: "
                   "commit on the item's branch, then T submit. If it can't land that way, T tell the integrator why, or note it in the blockers file.")
    name = names[0]
    with steer(repo) as team:
        forget_records(team)
        r = git("rev-parse", "-q", "--verify", f"{name}^{{commit}}", errors=None)
        if r.returncode:
            raise Stop(f"no branch or commit '{name}' in {team.repo} (fetch it into this repo first)")
        rev, base = r.stdout.rstrip("\n"), git("rev-parse", "main", check=True).stdout.rstrip("\n")
        if not git("merge-base", "--is-ancestor", rev, base, errors=None).returncode:
            print(f"{name} is already on main ({short(base)}); nothing to land")
            return 0
        log, checkout = f"{team.dir}/land-{int(time.time())}.log", ""

        def drop_checkout():
            os.chdir(team.repo)
            if checkout:
                git("worktree", "remove", "--force", checkout)
                stay = clear(checkout)
                git("worktree", "prune", errors=None)
                for line in stay:  # last: if nobody reads it, everything is done
                    print(line, file=sys.stderr)
        with cleaning_up(drop_checkout):
            with held_back():
                # Beside the repo like the agents' worktrees; the dot keeps it apart from any agent's name.
                checkout = tempfile.mkdtemp(prefix=os.path.basename(team.repo) + "-land.", dir=os.path.dirname(team.repo))
            return land_in(checkout, team, name, rev, base, log, gate)


def land_in(checkout, team, name, rev, base, log, gate):
    """land-commit's work in its temporary checkout, which the caller takes away. Returns the command's status."""
    git("worktree", "add", "-q", "--detach", checkout, base, check=True)
    os.chdir(checkout)
    os.environ["PWD"] = checkout  # as a shell's cd does: the project's hooks may look there
    # Not git(): what a hook leaves running would keep its pipe open, and this would wait for it.
    with open(log, "wb") as out, held_back():
        merged = subprocess.run(["git", "merge", "-q", "--no-ff", "--no-edit", "-m", f"merge {name} (operator)", rev],
                                stdout=out, stderr=out)
    if merged.returncode:
        tail(log, 40)
        print(f"CONFLICT: {name} conflicts with main ({short(base)}), which is left as it was. Merge main into it, resolve, then land it again.")
        return 1
    if os.path.isfile(f"{team.repo}/.env") and not os.path.lexists(".env"):
        shutil.copy(f"{team.repo}/.env", ".env")  # what every agent's worktree gets
    merge = git("rev-parse", "HEAD", check=True).stdout.rstrip("\n")  # what lands, whatever the gate or the check does to the checkout
    if gate:
        print(f"merged {name} onto main ({short(base)}); running the fast gate: {team.fast_gate}")
        # Apart: this checkout goes with the command, so a gate that hangs need not hold the landing lock.
        tries = fast_gate(team, log, run_apart)
        if tries:
            tail(log, 40)
            print(f"FAILED: the fast gate failed {tries} times with {name}, so main is left as it was (full log: {log})")
            return 1
        if render_wanted(team, base, merge):
            print(f"the fast gate passed; running the page check: {team.render}")
            check = render_check(team, team.dir, log, safe(name), run_apart)
            if check.status:
                tail(log, 40)
            if check.status == 1:
                pictures = f"; its pictures: {check.shots}" if check.shots else ""
                print(f"FAILED: the page check found problems with {name}, so main is left as it was (full log: {log}{pictures})")
                return 1
            if check.status:
                print(f"FAILED: the page check could not run ({check.why}) with {name}, so main is left as it was (full log: {log}). "
                      "Fix the @render command, then land it again; --no-gate lands it without the gate and the check.")
                return 1
    if git("rev-parse", "main", check=True).stdout.rstrip("\n") != base:
        raise Stop("main moved during the landing although the lock was held; run it again")
    if git("update-ref", "refs/heads/main", merge, base, errors=None).returncode:
        raise Stop("could not move main")
    ungated = "" if gate else " without the gate"
    Board(team.dir).log(f"operator landed {name} ({short(rev)}) on main{ungated}")
    with held_back():  # the push, and the project's hook for it, work in this checkout: it stays until they have ended
        push_main(team.dir)
    print(f"landed {name} on main ({main_now()}){ungated or f'; gate log: {log}'}")
    return 0
