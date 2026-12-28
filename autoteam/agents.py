"""The commands agents use, run inside the repo or one of its worktrees."""
import importlib
import os
import re
import sys

from .board import Board, read, write
from .gitrepo import Stop, batch_age, batch_size, git, here, main_backlog, valid_item
from .life import maybe_fresh, reroute
from .roster import RUNS_DIR, agent_dir, run_name, team
from .system import terminal_alive
from .texts import duration

backlog = importlib.import_module("team-backlog")  # no name an import statement takes


def item_line(item, text=None):
    """An item's line in main's backlog, "" if it isn't there. text: that backlog, if it has been read already."""
    if text is None:
        text = main_backlog() or ""
    m = re.search(rf"^- \[.\] {re.escape(item)}(?: .*)?$", text, re.M)
    return m[0] if m else ""


def lane(item, text=None):
    """"live" for items that need the integrator's live stack ([stack] or [tester]), else "fast"."""
    line = item_line(item, text)
    return "live" if "[stack]" in line or "[tester]" in line else "fast"


def builders_running(team):
    """Whether a builder or reviewer is still at work: its run has not ended and its tmux session is up."""
    for a in team.agents:
        if a.kind in ("builder", "reviewer"):
            run = run_name(agent_dir(team.repo, a.id))
            if not any(os.path.exists(f"{RUNS_DIR}/{run}.{end}") for end in ("done", "failed")) and terminal_alive(f"auto-{run}"):
                return True
    return False


def caller(team):
    """Who asks team-backlog.py, and what its role lets it claim."""
    role = "worker" if team.kind != "integrator" else "integrator" if builders_running(team) else "solo"
    return backlog.Caller(team.me, team.lanes, role, team.area_cap)


def todo():
    h = here()
    t, text = team(h), main_backlog()
    if text is None:
        print("no docs/goals/cycle-*/BACKLOG.md on main: pick work as the project goal says")
    else:
        print(backlog.todo(text, h.team_dir, caller(t)))


def claim(item):
    valid_item(item)
    h = here()
    board, t = Board(h.team_dir), team(h)

    def look():
        """Main's backlog, the item's area in it, and why the caller can't claim the item."""
        text = main_backlog()
        return (text, "-", "") if text is None else (text, *backlog.check(text, h.team_dir, caller(t), item))
    _, area, why = look()
    if why:
        sys.exit(why)
    if not board.claim(item, t.me, area or "-"):
        raise Stop(f"{item} is already claimed by {board.owner(item) or 'someone'}; pick another item (T todo)")
    # The backlog can change between the check above and the claim (the operator's wontfix): check
    # again now that the claim is held, and give it back if the item can no longer be claimed.
    text, _, why = look()
    if why:
        board.release(item)
        sys.exit(why)
    board.log(f"{t.me} claimed {item}")
    print(f"claimed {item}")
    if t.me != "tester":
        cur = git("symbolic-ref", "--short", "HEAD").stdout.rstrip("\n") or "detached"
        if cur != f"team/{item}":
            print(f"Next: git switch -c team/{item} main   (you are on {cur}; never reuse another item's branch)")
    line = item_line(item, text or "")
    if line:  # before reroute: the next session's model depends on it
        write(f"{h.team_dir}/claims/{item}/line", line + "\n")
    if t.me != "tester" and reroute(t):
        return
    if line:
        print(f"\nThe item (lane: {lane(item, text)}):\n{line}")
    path = f"docs/goals/roles/{area or '-'}.md"
    brief = git("show", f"main:{path}")
    if not brief.returncode:
        print(f"\n--- How to work a {area} item ({path}) ---\n{brief.stdout}", end="")


def release(item):
    valid_item(item)
    h = here()
    board = Board(h.team_dir)
    board.release(item)
    board.log(f"{h.me} released {item}")
    print(f"released {item}")


def claims():
    rows = Board(here().team_dir).claims()
    for item, owner, area in rows:
        print(f"{item:<12} {owner:<16} {area}")
    if not rows:
        print("(none)")


def mine():
    h = here()
    board, who = Board(h.team_dir), h.me
    rows = [(item, "queued (nothing to do unless it is rejected)" if board.entry(item) else f"IN PROGRESS: finish it on branch team/{item}")
            for item, owner, _ in board.claims() if owner == who]
    rows += [(item, "UNFINISHED REVIEW: nobody else can review it while it is yours. Finish it before claiming anything new; T review shows it again")
             for item in board.unfinished_reviews(who)]
    for item, state in rows:
        print(f"{item:<12} {state}")
    if not rows:
        print("(no claims: T todo)")


def queue():
    h = here()
    board, t, age = Board(h.team_dir), team(h), batch_age()
    if age is not None:
        over = f" — OVER the {t.batch_cap}-minute cap: land what passes now (step 3e)" if age > t.batch_cap else ""
        print(f"team/batch: {batch_size()} items, open {duration(age)}{over}")
    entries = board.entries()
    text = entries and main_backlog() or ""
    for e in entries:
        head = "".join(line + " " for line in read(e.path).split("\n")[:4])
        state = f"[reviewed by {e.reviewed_by}]" if e.reviewed_by else "[being reviewed]" if board.reviewer(e.item) is not None else ""
        print(f"[{lane(e.item, text)}] {head}{state}")
    if not entries:
        print("(empty)")


def next_entry():
    entries = Board(here().team_dir).entries()
    print(read(entries[0].path) if entries else "review queue is empty: T todo lists what you can claim\n", end="")


def inbox():
    h = here()
    board, t, text = Board(h.team_dir), team(h), ""
    if read(board.inbox(t.me)):
        if reroute(t):  # before reading: the messages must still be there for the session on the other model
            return
        text = board.take_inbox(t.me)
    print(text or "(no messages)\n", end="")


def tell(agent, message):
    h = here()
    board, t = Board(h.team_dir), team(h)
    to = "tester" if agent in ("tester", "integrator") else ""
    for a in t.agents:
        if agent in (a.id, a.name):
            to = a.id
    if not to:
        raise Stop(f"no agent '{agent}' (agents: {' '.join(a.name for a in t.agents) or 'tester'})")
    board.deliver(t.me, to, message)
    board.log(f"{t.me} told {to}")
    print(f"sent to {agent}")


def audit():
    h = here()
    since = read(f"{h.team_dir}/audit-{h.me}.sha").strip()
    commits = f"{since or 'main~20'}..main"
    if not since:
        print("(first audit: the last 20 commits)")
    log = git("log", "--oneline", "-60", commits)
    if log.returncode:  # main has fewer commits than that, or the last one audited is gone
        return log.returncode
    if not log.stdout:
        print("nothing new on main since your last audit")
        return 0
    print(log.stdout)
    print("".join(git("diff", "--stat", commits).stdout.splitlines(keepends=True)[-1:]), end="")
    return 0


def audited():
    h = here()
    write(f"{h.team_dir}/audit-{h.me}.sha", git("rev-parse", "main", check=True).stdout)
    print("audited up to " + git("rev-parse", "--short", "main", check=True).stdout, end="")
    maybe_fresh(team(h))
