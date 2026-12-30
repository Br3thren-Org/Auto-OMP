"""The cap on the integrator's live batch (team/batch): the git hook that takes no new item into one that is too old, and
what the autopilot does about it."""
import os
import re
import sys
import time

import omp_session

from .board import Board, drop, read, write
from .gitrepo import BATCH, batch_age, git, here
from .roster import RUNS_DIR, run_name, team
from .system import arguments, below, end_later, sessions_in
from .texts import duration

WASTED = r"(auto-team\.sh|autoteam) (heavy|land)|pytest|make |npm |npx |playwright|docker|podman|uv run"  # what a restart would throw away
FAILURE = re.compile(r"(FAILED \S+.*|ERROR \S+::.*|=+ .*\b\d+ (failed|error).*=+|\s*\d+ (failed|flaky)\b.*|\s*✘ .*|\s*\d+\) \[.*\] › .*)")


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


# ---- for the autopilot ----
def enforce_cap(team, note):
    """At the cap: one inbox reminder per batch. 30 minutes past it: end the integrator's session (at most once every 30
    minutes) so that a fresh one starts with step 3e, but never while it is running a test, gate or build (that would throw
    the run away); a run holds that off for at most 45 minutes."""
    age, cap, wait = batch_age(), team.batch_cap, f"{team.dir}/.cap-wait"
    run = f"{RUNS_DIR}/{run_name(team.repo)}"
    if age is None or age <= cap:
        drop(wait)
        return
    merges = git("log", "--format=%H", *BATCH).stdout.split()
    if not merges:  # it has landed since
        return
    batch = merges[-1]  # known by its first merge
    if read(f"{team.dir}/.cap-nudged").rstrip("\n") != batch:
        write(f"{team.dir}/.cap-nudged", batch + "\n")
        Board(team.dir).deliver("the autopilot", "tester", f"team/batch has been open {duration(age)}, past the {cap}-minute cap. Finish the command you are running, then do step 3e: T land-batch what passes, T reject each item a failing check points at (its builder fixes it; don't fix it on the batch), file a failure no item owns as a P0 backlog item, then T fresh. Your session is ended 30 minutes past the cap.")
        note(f"team/batch passed the {cap}-minute cap: reminded the integrator")
    if age <= cap + 30 or since(f"{run}.started") <= 1800:
        drop(wait)
        return
    pid = next(iter(sessions_in(team.repo)), None)
    if pid is None:
        return
    running = busy_with(pid)
    if running and since(wait) < 2700:
        if not os.path.exists(wait):
            write(wait, "")
            note(f"batch over cap; waiting for the integrator's running command to finish: {running}")
        return
    drop(wait)
    # How many sessions has this batch cost? Past the first, the next one must not start over.
    of, _, count = read(f"{team.dir}/.cap-kills").rstrip("\n").partition(" ")
    count = int(count) + 1 if of == batch else 1
    failures = session_failures(team.repo)
    write(f"{team.dir}/.cap-kills", f"{batch} {count}\n")
    note(f"team/batch open {duration(age)}, over the {cap}-minute cap: ending the integrator's session ({count} on this batch)")
    said = f"Your previous session was ended because team/batch has been open {duration(age)}, past the {cap}-minute cap. No new items can be merged into it and it takes no fixes. Do step 3e now: T reject each item a failing check points at, file any failure no item owns as a P0 backlog item, T land-batch the rest, then T fresh."
    if count > 1:
        said += f" This is session {count} ended on this batch without landing it. Don't rebuild the stack or rerun the full suites: the earlier runs already show what fails, so rerun only those tests."
    if failures:
        said += " Your last session's test output showed:\n" + "\n".join(f"    {f}" for f in failures) + "\nFor each failing test, `git diff --stat main...team/batch -- <test file> <the code it covers>`: if no batch item changed them, it fails on main too, so it is not the batch's. File it as a P0 backlog item with the output and land the batch anyway (step 3e)."
    board = Board(team.dir)
    board.deliver("the autopilot", "tester", said)
    board.log("autopilot ended the integrator's session (batch over cap)")
    drop(f"{run}.started")  # its runner starts a fresh one
    end_later(pid, 0)


def since(path):
    """Seconds since a file was written; 0 if it isn't there."""
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return 0


def busy_with(pid):
    """What the integrator is running that a restart would waste: a test, gate, build or stack command below its session
    (omp's own helper processes don't count). "" when idle."""
    for name, argv in below(pid):
        line = " ".join([*argv, ""])
        if name != "omp" and re.search(WASTED, line):
            return line[:80]
    return ""


def session_failures(repo):
    """The test failures the integrator's latest omp session saw: FAILED and ERROR lines and summaries from its tool output,
    each once, newest last. Handed to the next session so that it reruns only those."""
    seen = {}
    for path in omp_session.sessions(repo)[:1]:
        for record in omp_session.records(path, (b'"toolResult"',), 0):
            said = record.get("message")
            if isinstance(said, dict) and said.get("role") == "toolResult":
                for block in said.get("content") or []:
                    for line in (block.get("text") or "").splitlines():
                        if FAILURE.fullmatch(line):
                            # An emoji that was cut in two is half a character, which no file can hold.
                            line = line.strip()[:200].encode("utf-8", "replace").decode()
                            seen.pop(line, None)
                            seen[line] = True
    return list(seen)[-12:]
