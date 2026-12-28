"""Landing: the fast lane's reviewed items, from their branches onto main, and the integrator's batch."""
import functools
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import NamedTuple

from .agents import lane
from .board import Board
from .gates import (forget_records, gate_and_check, go_back, landing_log, leaving_nothing, pictures, protect_list, protect_unread, protected_found,
                    protected_in, render_check, render_needed, render_wanted, render_waits, tail, untracked)
from .gitrepo import Stop, at_top, batch_age, check_no_main_checkout, git, land_from, main_backlog, main_now, mark_done, move_main, push_main, short, valid_item
from .life import maybe_fresh
from .roster import Team, load_team, team
from .system import lock, run_holding
from .texts import SELF, q, quoted, some_of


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
    check_no_changes()
    branches = choose(t, list(named), only)
    if not branches:
        return 0
    check_no_main_checkout()
    with lock(f"{t.dir}/.land.lock", "waiting for the landing lock (another landing is in progress)...") as held:
        check_no_changes()  # again: the wait can take a whole other landing
        forget_records(t)
        landing = Landing(t, held, dict(branches), [item for item, _ in branches])
        landing.run()
        land_from("main")
        at = main_now()
    if not landing.tell(at):
        return 1
    maybe_fresh(t)
    return 0


def check_no_changes():
    if git("status", "--porcelain", "--untracked-files=no", errors=None).stdout:
        raise Stop("commit or stash the changes in this checkout first")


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
                                      functools.partial(run_holding, self.lock), functools.partial(leaving_nothing, log))
        # The gate may have staged what it found (git add -A), the agent's own untracked notes too: the next merge would
        # be refused for them, or the switch below take them away. No commit is named, so a branch it went to stays.
        git("reset", "-q")
        # Back to the base without the changes to tracked files, the gate's or somebody's, which are put aside. If one is
        # to a file of the group, git would refuse, and the culprit would never be found.
        if tries:
            print(f"the fast gate failed {tries} times with {names} (log: {log})")
            go_back(base, log)
            return Attempt("failed", what="the fast gate", log=log)
        if check.status == 1:
            print(f"the page check found problems with {names} (log: {log}{pictures(check.shots)})")
            go_back(base, log)
            return Attempt("failed", what="the page check", log=log, shots=check.shots)
        if check.status:
            print(f"the page check could not run with {names} ({check.why}; log: {log})")
            go_back(base, log)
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


def land_batch(*items):
    """Moves main to the integrator's batch, once its live gates have passed, and marks the items done. They need not be
    queued, and a batch without any (notes) lands too. If main has moved meanwhile (fast-lane landings, already gated),
    it is merged into the batch first. The fast gate does not run here, so no recorded team is needed; the page
    check does, if the batch changes something it is for."""
    t = team(at_top())
    if t.kind != "integrator":
        raise Stop("land-batch is for the integrator; the gatekeeper uses T land")
    r = git("symbolic-ref", "-q", "--short", "HEAD", errors=None)
    branch = r.stdout.rstrip("\n")
    if r.returncode:
        raise Stop("not on a branch: land from team/batch")
    if branch == "main":
        raise Stop("you are on main: git switch -C team/batch, then T land-batch (never check out main)")
    if git("status", "--porcelain", "--untracked-files=no", errors=None).stdout:
        raise Stop("commit your changes first")
    for item in items:
        valid_item(item)
    with lock(f"{t.dir}/.land.lock", "waiting for the fast lane to finish its current landing...") as held:
        check_no_main_checkout()
        if git("merge-base", "--is-ancestor", "main", "HEAD", errors=None).returncode:
            n = git("rev-list", "--count", "HEAD..main", check=True).stdout.rstrip("\n")
            if git("merge", "-q", "--no-edit", "-m", f"merge main into {branch}", "main").returncode:
                git("merge", "--abort")
                raise Stop(f"main gained {n} commit(s) that conflict with {branch}: git merge main, resolve, make test, then T land-batch again")
            print(f"merged {n} new commit(s) from main into {branch} (fast-lane landings, already gated)")
        # main moves to this commit, whatever the page check does to the checkout after it.
        base, head = (git("rev-parse", at, check=True).stdout.rstrip("\n") for at in ("main", "HEAD"))
        forget_records(t)
        found = protected_found(t, base, head, "main is not moved")
        if found:
            how, revert = ways_out(t, branch, f"Take them out of the batch ({found.undo}), or reject")
            raise Stop(f"{branch} changes files the team may not change: {found.files}, so main is not moved. {how} the item that brought one in "
                       f"(git log --oneline main..{branch} -- <file> shows its commit; T reject <item> \"it changes <file>, which only the operator "
                       f'may change; take it out") and take that item out of the batch ({revert}), then T land-batch again.')
        undo = check_batch(t, held, branch, base, head, "+".join(items) or "batch") if render_wanted(t, base, head) else ""
        move_main(base, head, "T land-batch")
        mark_done(short(head), items)
        push_main(t.dir)
        for item in items:
            Board(t.dir).accept(item, t.me, "accepted")
    done = f" with {' '.join(items)} DONE" if items else ""
    print(f"main is now {main_now()}{done}. Delete the merged branches, then T fresh.{undo}")


def ways_out(team, branch, how):
    """How a refusal says to go on (how, if there is a choice), and how an item is taken out of the batch. Past its time
    cap the batch takes no commit but a revert (the batch guard), so one way out is left of those a refusal names."""
    revert, age = "git revert -m 1 <its merge>", batch_age() if branch == "team/batch" else None
    if age is None or age <= team.batch_cap:
        return how, revert
    return (f"The batch is past its {team.batch_cap}-minute cap and takes no commit but a revert: reject",
            f"{revert}; a commit of your own: git revert <commit>")


def check_batch(team, held, branch, base, head, name):
    """Run the page check on the batch. Returns what the integrator has to undo of what it did to the checkout, for the
    end of a message, and ends the command if it did not pass."""
    log = f"{team.dir}/land-batch-{int(time.time())}.log"
    print(f"running the page check on {branch}: {team.render}")
    notes = untracked()
    check = render_check(team, team.dir, log, name, functools.partial(run_holding, held))
    undo = to_undo(branch, head, notes)
    if check.status == 1:
        tail(log, 15, sys.stderr)
        how, revert = ways_out(team, branch, "reject")
        fix = ", or fix it on the batch" if how == "reject" else ""
        raise Stop(f"the page check found problems with {branch}, so main is not moved (full log: {log}{pictures(check.shots)}): {how} the item at "
                   f'fault (T reject <item> "<the finding>") and take it out of the batch ({revert}){fix}, then T land-batch again.{undo}')
    if check.status:
        raise Stop(f"the page check could not run ({check.why}); main is not moved (full log: {log}). Fix the @render command or tell the operator, "
                   f"then T land-batch again.{undo}")
    return undo


def to_undo(branch, head, notes):
    """What the page check did to this checkout that is in the way, and how that is undone; "" if nothing is.
    The checkout is the integrator's own, so what the check leaves in it stays. It was on the batch, at the commit that
    was checked (head), with no change to a tracked file, when the check began: another branch, a commit or a change
    that is there now is the command's, and in the way. The ways out are safe to run as printed (file names are quoted
    for the shell), and none of them loses a file that was not tracked (notes). The integrator's own notes may be among
    those, and in a commit the command made of everything it found: a commit on the batch is taken back with its files
    left where they are; one on another branch keeps them, and the message says so."""
    dirty = changed("HEAD")
    clean = f"git checkout HEAD -- {words(dirty if len(dirty) <= 8 else ['.'])}"
    now = git("symbolic-ref", "-q", "--short", "HEAD").stdout.rstrip("\n") or "no branch"
    n = int(git("rev-list", "--count", f"{head}..refs/heads/{branch}", check=True).stdout)
    out = f"git reset -q {head[:12]} && git checkout HEAD -- ."
    if now == branch:
        if n:
            return (f" The page check made {n} commit(s) on {branch}: take that out first ({out}, at the top of this checkout: it also undoes its "
                    "changes to tracked files, and keeps every file that is not tracked), or it lands with the batch.")
        if dirty:
            return (f" The page check changed tracked files in this checkout: undo that first ({clean}), or T land-batch is refused for it and a "
                    "commit would put its output on the batch.")
        return ""
    undo = f" The page check left this checkout on {now}"
    undo += f" and changed tracked files in it: undo that first ({clean}), then go back" if dirty else ": go back first"
    undo += f" (git switch {q(branch)})"
    if n:
        undo += f", then take out the {n} commit(s) it made on {branch} ({out}, at the top of this checkout)"
    undo += ", or the next T land-batch is refused." if now in ("no branch", "main") else f", or T land-batch lands from {now} next time."
    here_only = set(changed("--no-renames", "--diff-filter=A", f"refs/heads/{branch}", "HEAD"))
    lost = [f for f in notes if f in here_only]
    if lost:
        at = git("rev-parse", "--short=12", "HEAD", check=True).stdout.rstrip("\n")
        back = (f"git restore --source={at} -- {words(lost)}" if len(lost) <= 8 else
                f"git diff -z --name-only --no-renames --diff-filter=A {head[:12]} {at} | xargs -0 git restore --source={at} --")
        undo += (f" Files that were not tracked before are in its commit {at} now, and going back takes them out of this checkout: {some_of(lost)}. "
                 f"Get them back after that ({back}).")
    return undo


def changed(*what):
    """The files git diff names, in its order."""
    return git("diff", "--name-only", "-z", *what, "--").stdout.split("\0")[:-1]


def words(names):
    return " ".join(map(q, names))
