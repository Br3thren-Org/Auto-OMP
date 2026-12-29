"""The cap on the integrator's live batch (team/batch): the git hook that takes no new item into one that is too old."""
import os
import sys

from .board import read
from .gitrepo import batch_age, git, here
from .roster import team
from .system import arguments
from .texts import duration


def guard():
    """Git's hook (install_batch_guard): refuse new item merges into an over-cap team/batch, and fixes on it."""
    if git("branch", "--show-current").stdout != "team/batch\n":
        return 0
    # What is being merged: MERGE_HEAD when committing a resolved merge (pre-commit). In pre-merge-commit git hasn't written
    # it yet, so the revisions are read off the git merge command line.
    merging = git("rev-parse", "--git-dir").stdout.rstrip("\n") + "/MERGE_HEAD"
    if os.path.isfile(merging):
        heads = read(merging).split()
    else:
        typed = arguments(os.getppid())
        if "merge" not in typed[1:]:
            return guard_commit(typed)
        asked = [a for a in typed[typed.index("merge", 1) + 1:] if not a.startswith("-")]
        heads = [r.stdout.rstrip() for a in asked if not (r := git("rev-parse", "-q", "--verify", f"{a}^{{commit}}")).returncode]
    if heads and not any(git("merge-base", "--is-ancestor", h, "main").returncode for h in heads):
        return 0  # merging main (or something already on it) in
    return over_cap("so no new items go into it.\n"
                    "  Abort this merge (git merge --abort). Land what passes (T land-batch <items>), T reject what fails, file an\n"
                    "  unowned failure as a P0 backlog item, then T fresh and start a new batch.")


def guard_commit(typed):
    """Over the cap only reverts and backlog and progress edits (docs/goals/) may go on the batch: fixing a failing item
    there is the debugging the cap exists to stop."""
    said = f" {' '.join(typed)} "
    if " revert " in said or " cherry-pick " in said:
        return 0
    if all(f.startswith("docs/goals/") for f in git("diff", "--cached", "--name-only").stdout.split("\n")[:-1]):
        return 0
    return over_cap("so it takes no fixes:\n"
                    "  only reverts and docs/goals/ edits. Don't debug items on the batch: T reject the item with the failing\n"
                    "  output (its builder fixes it) and take it out (git revert -m 1 <its merge>), T land-batch what passes,\n"
                    "  file a failure no item owns as a P0 backlog item, then T fresh and start a new batch.")


def over_cap(then):
    age, cap = batch_age(), team(here()).batch_cap
    if age is None or age <= cap:
        return 0
    print(f"auto-team: team/batch has been open {duration(age)}, past the {cap}-minute cap, {then}", file=sys.stderr)
    return 1
