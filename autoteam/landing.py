"""Landing: the fast lane's reviewed items, from their branches onto main."""
import functools
import subprocess
from dataclasses import dataclass, field
from typing import NamedTuple

from .agents import lane
from .board import Board
from .gates import (forget_records, gate_and_check, landing_log, leaving_nothing, pictures, protect_list, protect_unread, protected_in, render_needed,
                    render_waits, tail)
from .gitrepo import Stop, at_top, check_no_main_checkout, git, land_from, main_backlog, main_now, mark_done, move_main, push_main, short, valid_item
from .life import maybe_fresh
from .roster import Team, load_team, team
from .system import lock, run_holding
from .texts import SELF, quoted, some_of


def land(*args):
    """Lands reviewed fast-lane items under ONE fast gate: the named items plus (unless --only) every other reviewed
    fast item, oldest first, up to land_max (@land-max). A failing group is halved until the culprit fails alone; the
    items that pass land on the way. An item that conflicts is left out. It stops at the first item that fails alone
    (that could be main or a flake, and every later single would fail too), leaving the rest queued. With @render, a
    group the page check is for must pass it after the gate: its findings count as the gate failing, and when it cannot
    run the items it is for stay queued, nobody is blamed and the rest land without it. They keep their place in the
    queue, so for RENDER_AGAIN minutes after that the group is made of the items that need no check: else the oldest
    land_max of those that do would be every group from then on. They are tried when nothing else is left, or once the
    minutes are over. With @protect, an item whose merge changes a file under one of its paths is left out (PROTECTED)
    and stays queued for the rejection. What counts is that merge, onto main as it is now and of the branch as it is
    now: the diff of the branch does not show an edit that git carries over to a file main has since moved under such a
    path, and a check made before the merge does not see a commit made on review/<item> while an earlier group's gate
    ran."""
    h = at_top()
    t = team(h)
    if t.kind not in ("gatekeeper", "integrator"):
        raise Stop("only the gatekeeper or the integrator lands items")
    if not t.roster:
        load_team(h.main)  # ends the command: without a recorded team nobody knows the gate
    only = args[:1] == ("--only",)
    named = args[only:]
    if only and not named:
        raise Stop(f"usage: {SELF} land [--only] [<item>...]")
    if git("status", "--porcelain", "--untracked-files=no", errors=None).stdout:
        raise Stop("commit or stash the changes in this checkout first")
    branches = choose(t, list(named), only)
    if not branches:
        return 0
    check_no_main_checkout()
    with lock(f"{t.dir}/.land.lock", "waiting for the landing lock (another landing is in progress)...") as held:
        forget_records(t)
        landing = Landing(t, held, dict(branches), [item for item, _ in branches])
        landing.run()
        land_from("main")
        at = main_now()
    if not landing.tell(at):
        return 1
    maybe_fresh(t)
    return 0


def choose(team, want, only):
    """The items to land, each with the branch its entry names now. want: those that were named."""
    queue, text = {}, main_backlog() or ""
    for e in Board(team.dir).entries():
        queue.setdefault(e.item, e)
    if not only:
        later, waits = [], render_waits(team)
        for e in queue.values():
            if len(want) >= team.land_max:
                break
            if e.reviewed_by and e.item not in want and lane(e.item, text) == "fast":
                (later if waits and render_needed(team, e.branch) else want).append(e.item)
        if not want:
            want = later[:team.land_max]
        elif later:
            print(f"leaving {' '.join(later)} for a later T land: they need the page check, which could not run a few minutes ago")
    if not want:
        print("no reviewed fast-lane items to land (T queue)")
        return []
    batch = git("merge-base", "--is-ancestor", "team/batch", "main").returncode  # it is open, or there is none
    keep = []
    for item in want:
        valid_item(item)
        if item not in queue:
            raise Stop(f"{item} is not in the queue (T queue)")
        if not queue[item].reviewed_by:
            raise Stop(f"{item} hasn't been reviewed yet: review it first (T review) or pick reviewed items")
        if lane(item, text) != "fast":
            raise Stop(f"{item} is tagged [stack] or [tester]: it goes through the integrator's live batch")
        branch = queue[item].branch
        if batch and not git("merge-base", "--is-ancestor", branch, "team/batch").returncode:
            print(f"skipping {item}: it is already merged into the integrator's team/batch, which lands it")
        else:
            keep.append((item, branch))
    return keep


def without(items, *gone):
    return [i for i in items if i not in gone]


class Attempt(NamedTuple):
    """How one group fared."""
    status: str        # "landed", "failed", "conflict", "cannot check", "protected"
    item: str = ""     # the one in conflict, or the one with files the team may not change
    files: tuple = ()  # those files
    what: str = ""     # what failed: "the fast gate" or "the page check"
    log: str = ""
    shots: str = ""
    why: str = ""      # why the page check could not run


@dataclass
class Landing:
    """One T land: what is tried, and what came of it."""
    team: Team
    lock: object    # the landing lock's open file
    branches: dict  # of each item
    pending: list   # the items still to be tried, and at the end those that stay queued untried or without a culprit
    landed: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    protected: dict = field(default_factory=dict)  # item: the files
    held: list = field(default_factory=list)  # back, because the page check could not run
    held_why: str = ""
    culprit: str = ""  # the item that failed alone,
    failure: Attempt | None = None  # and how
    stopped: str = ""  # what the rest failed without it

    def run(self):
        group = self.pending
        while group and not self.stopped:
            a = self.attempt(group)
            if a.status == "landed":
                self.landed += group
                self.pending = without(self.pending, *group)
            elif a.status in ("conflict", "protected"):
                # Only alone is it the item's own doing: what was merged before it can turn a change of its own into
                # one of such a file (a file one item removes, git may take for moved there).
                rest = without(group, a.item)
                if rest:
                    print(f"{a.item} conflicts with main or an item merged before it: trying the group without it" if a.status == "conflict" else
                          f"{a.item} changes a file the team may not change, on main or with an item merged before it: trying the group without it")
                    group = rest
                    continue
                if a.status == "conflict":
                    self.conflicts.append(a.item)
                else:
                    self.protected[a.item] = a.files
                self.pending = without(self.pending, a.item)
            elif a.status == "cannot check":
                # Nobody is at fault. Every item whose own change needs the check waits for it; the rest need none and
                # are tried again without them.
                hold = [i for i in self.pending if render_needed(self.team, self.branches[i])]
                if not set(hold) & set(group):  # the group must not come back as it was, whatever git makes of its items
                    hold = self.pending
                self.pending = without(self.pending, *hold)
                self.held += hold
                self.held_why = a.why
                if self.pending:
                    print(f"holding back {' '.join(hold)}, which the page check is for: trying {' '.join(self.pending)}")
            elif self.culprit:
                # After the culprit is found the rest get one more try as a group; if that fails too, stop (main may be
                # at fault) and leave them queued for the next T land.
                self.stopped = a.what
            elif len(group) == 1:
                self.culprit, self.failure = group[0], a
                self.pending = without(self.pending, self.culprit)
            else:
                group = group[:(len(group) + 1) // 2]
                print(f"narrowing down: trying {' '.join(group)}")
                continue
            group = self.pending

    def attempt(self, group):
        """Merge a group onto main in this checkout, run the gate and the check, and move main."""
        team, names = self.team, " ".join(group)
        base = git("rev-parse", "main", check=True).stdout.rstrip("\n")
        land_from(base)
        at = base
        for item in group:
            if git("merge", "-q", "--no-ff", "--no-edit", "-m", f"merge {item} (fast lane)", self.branches[item]).returncode:
                git("merge", "--abort")
                land_from(base)
                return Attempt("conflict", item)
            if team.protect:
                try:
                    files = protected_in(team, at, "HEAD")
                except subprocess.CalledProcessError:
                    land_from(base)
                    protect_unread(team, "nothing lands")
                if files:
                    land_from(base)
                    return Attempt("protected", item, tuple(files))
                at = git("rev-parse", "HEAD", check=True).stdout.rstrip("\n")
        log = landing_log(team)
        # main moves to this commit, whatever the gate or the page check does to the checkout after it.
        merge = git("rev-parse", "HEAD", check=True).stdout.rstrip("\n")
        # What the check leaves in the checkout cannot land, and is taken away all the same: it would be in the way of
        # the next merge and the next T land.
        tries, check = gate_and_check(team, log, names, "+".join(group), base, merge,
                                      functools.partial(run_holding, self.lock), leaving_nothing)
        # Back to the base without the changes to tracked files: there were none when the landing began, so they are the
        # gate's. If one is to a file of the group, git would refuse, and the culprit would never be found.
        if tries:
            print(f"the fast gate failed {tries} times with {names} (log: {log})")
            land_from(base, "--discard-changes")
            return Attempt("failed", what="the fast gate", log=log)
        if check.status == 1:
            print(f"the page check found problems with {names} (log: {log}{pictures(check.shots)})")
            land_from(base, "--discard-changes")
            return Attempt("failed", what="the page check", log=log, shots=check.shots)
        if check.status:
            print(f"the page check could not run with {names} ({check.why}; log: {log})")
            land_from(base, "--discard-changes")
            return Attempt("cannot check", why=check.why)
        move_main(base, merge, "T land")
        mark_done(short(merge), group)
        push_main(team.dir)
        for item in group:
            Board(team.dir).accept(item, team.me, "landed")
            git("branch", "-D", f"team/{item}", f"review/{item}")
        print(f"landed {names} on main ({main_now()}); gate log: {log}")
        return Attempt("landed")

    def tell(self, at):
        """Print the summary: what became of each item, and what to do about it. at: where main is. Returns whether all
        of them landed. The lines are run as they are printed, so what they hold of others is quoted for the shell:
        file names, and whatever the page check printed."""
        team, lead = self.team, self.team.agents[0].name
        if self.landed:
            print(f"LANDED: {' '.join(self.landed)} (main {at})")
        for item in self.conflicts:
            print(f'CONFLICT: {item} conflicts with main: T reject {item} "conflicts with main at {at}; rebase onto main and resubmit"')
        for item, files in self.protected.items():
            reason = f"it changes {some_of(files)}, which only the operator may change; take them out"
            print(f"PROTECTED: {item} changes {some_of(files, protect_list(team, f'main...{self.branches[item]}'))}: T reject {item} {quoted(reason)}")
        if self.culprit:
            self.tell_failure(lead)
        if self.held:
            held = f"{self.held_why}. Held back: {' '.join(self.held)}. Nothing is wrong with them"
            if team.kind == "integrator":
                then = "fix the cause if it is in the repository, else leave it to the operator (the status shows it), and run T land again once it is fixed."
            else:
                then = ("leave them queued, a T land takes them once the check runs. "
                        f"Pass this on once: T tell {lead} {quoted(f'the page check could not run: {held}.')}")
            print(f"PAGE CHECK COULD NOT RUN: {held}: {then}")
        return not (self.culprit or self.conflicts or self.held or self.protected)

    def tell_failure(self, lead):
        item, a, rest = self.culprit, self.failure, " ".join(self.pending)
        tail(a.log, 40)
        also = ", or the page check's findings" if self.team.render else ""
        print(f"FAILED: {item} fails {a.what} alone (full log: {a.log}{pictures(a.shots)}). If {item} is at fault: "
              f'T reject {item} "<the failing test and output{also}>"; if main or a flake is (the failure has nothing to do with {item}): '
              f"rerun T land, and if it persists T tell {lead} the evidence.")
        if not rest:
            return
        if "the page check" not in (a.what, self.stopped):
            print(f"not landed (still queued): {rest}. They failed the gate again without {item}, which points at main or a flake: "
                  "compare the two logs before you reject anything.")
        else:
            again = " again" if self.stopped == a.what else ""
            print(f"not landed (still queued): {rest}. They failed {self.stopped}{again} without {item}: compare the two logs before you "
                  "reject anything (the same failure in both points at main or a flake, another one at one of them).")
