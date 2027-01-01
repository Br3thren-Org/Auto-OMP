"""The commands agents use, run inside the repo or one of its worktrees."""
import importlib
import os
import re
import sys
import time

from .board import Board, read, write
from .gates import protected_found, render_needed, render_waits
from .gitrepo import Stop, at_top, batch_age, batch_size, git, here, main_backlog, valid_item
from .life import maybe_fresh, reroute, session_ending
from .roster import RUNS_DIR, agent_dir, run_name, team
from .system import terminal_alive
from .texts import SELF, duration, quoted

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
            if not any(os.path.exists(f"{RUNS_DIR}/{run}.{end}") for end in ("done", "failed")) and terminal_alive(f"auto-{run}", run):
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
    # Asked only now: when a rejection has put an item in progress again, its reason is in the inbox already.
    unread = read(board.inbox(who))
    if unread and reroute(team(h)):  # as inbox does it: the messages stay for the session on the other model
        return
    for item, state in rows:
        print(f"{item:<12} {state}")
    if not rows:
        print("(no claims: T todo)")
    if unread:
        print("you have unread messages: T inbox first")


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


def news(board, team, main, text):
    """What there is for the caller to do, "" if nothing: of several things the first, so their order counts.
    main: its commit, and text: the backlog there."""
    entries = board.entries()
    for e in entries if team.kind in ("integrator", "gatekeeper") else ():
        fast = lane(e.item, text or "") == "fast"
        if team.kind == "integrator":
            if fast and team.gatekeeper:
                continue
        elif not fast or not e.reviewed_by:
            continue
        # One that waits for a page check that could not run a few minutes ago is no news: T land
        # would run the whole gate again for it, and the check most likely ends as it did.
        if fast and e.reviewed_by and render_waits(team) and render_needed(team, e.branch):
            continue
        return "items are waiting in the queue: T queue" if team.kind == "integrator" else "reviewed fast-lane items are waiting: T queue, then T land"
    if team.kind != "integrator" and any(not e.reviewed_by and e.coder != team.me and board.reviewer(e.item) is None for e in entries):
        return "an item is waiting for review: T review"
    since = team.kind == "auditor" and read(board.path(f"audit-{team.me}.sha")).strip()
    if since and since != main and int(git("rev-list", "--count", f"{since}..main").stdout or 0):
        return "new commits on main: T audit"
    if text is None:
        return ""
    count = backlog.todo(text, board.dir, caller(team), count=True)
    if count.startswith("backlog finished"):
        return "the backlog is finished"
    return f"{count} item(s) can be claimed: T todo" if count != "0" else ""


def wait():
    h = at_top()
    board, t, limit = Board(h.team_dir), team(h), os.environ.get("AUTO_TEAM_WAIT") or "300"
    try:
        end = time.monotonic() + int(limit)
    except ValueError:
        raise Stop(f"AUTO_TEAM_WAIT is '{limit}', but it takes a whole number of seconds")
    seen = text = None
    while True:
        if read(board.inbox(t.me)):
            print("you have messages: T inbox")
            return
        main = git("rev-parse", "--verify", "--quiet", "main").stdout.strip()
        if main != seen or text is None:  # read again only when main has moved, or when there was none or git failed
            seen, text = main, main_backlog(main)
        found = news(board, t, main, text)
        if found or time.monotonic() >= end:
            print(found or f"nothing new after {limit}s; run T wait again")
            return
        time.sleep(15)


def current_branch():
    r = git("symbolic-ref", "--short", "HEAD")
    if r.returncode:
        raise Stop("not on a branch")
    return r.stdout.rstrip("\n")


def committed_on_main():
    """Only what is committed and has all of main can be handed in."""
    if git("status", "--porcelain", "--untracked-files=no", errors=None).stdout:
        raise Stop("commit your changes first")
    if git("merge-base", "--is-ancestor", "main", "HEAD", errors=None).returncode:
        raise Stop("rebase on main first: git rebase main")


def short_head():
    return git("rev-parse", "--short", "HEAD", check=True).stdout.rstrip("\n")


def submit(item, note):
    valid_item(item)
    h = at_top()
    board, t, branch = Board(h.team_dir), team(h), current_branch()
    if branch != f"team/{item}":
        raise Stop(f"submit {item} from branch team/{item} (you are on {branch}): git switch -c team/{item} main, "
                   f"or git branch -m team/{item} if this branch holds only {item}")
    if git("rev-list", "--count", "main..HEAD", errors=None).stdout.strip() in ("", "0"):
        raise Stop(f"team/{item} has no commits beyond main; commit your work first")
    committed_on_main()
    found = protected_found(t, "main", "HEAD", f"{branch} is not submitted")
    if found:
        ask = "write what is needed at the top of the blockers file" if t.kind == "integrator" else f"T tell {t.agents[0].name} what is needed"
        raise Stop(f"{branch} changes files the team may not change: {found.files}. Take them out ({found.undo}) and submit again. "
                   f"If the item cannot be done without them, {ask}: the operator changes those files.")
    board.submit(item, t.me, branch, short_head(), note)
    board.log(f"{t.me} submitted {item} ({branch})")
    print(f"submitted {item} on {branch}")
    maybe_fresh(t)


def queued(board, item):
    entry = board.entry(item)
    if not entry:
        raise Stop(f"{item} is not in the review queue")
    return entry


def accept(item):
    valid_item(item)
    h = here()
    board = Board(h.team_dir)
    queued(board, item)
    board.accept(item, h.me, "accepted")
    print(f"{item} accepted")


def reject(item, reason=None):
    valid_item(item)
    h = here()
    board = Board(h.team_dir)
    entry = queued(board, item)
    if reason is None:
        raise Stop(f'usage: {SELF} reject <item> "<reason>"')
    board.post(entry.coder, f"{item} rejected", reason)
    board.log(f"{h.me} rejected {item} from {entry.coder}")
    if not reason.startswith("conflicts with main"):  # failed gates and reviews count, a conflict doesn't
        board.count_rejection(item)
    board.dequeue(item, entry.path)
    print(f"{item} rejected")
    maybe_fresh(team(h))


def review():
    h = here()
    board, who = Board(h.team_dir), h.me
    if who == "tester":
        raise Stop("review is for the other agents; the integrator uses next")
    if session_ending():  # work taken now would lie there until the next session finds it
        print("This session is ending, so it gets no review: your next session takes one.")
        return
    board.drop_stale_reviews()
    mine, again = board.unfinished_reviews(who)[:1], ""
    for e in board.entries():
        if e.reviewed_by:
            continue
        if mine:  # one it took before, in a session that ended, comes before any other
            if e.item != mine[0]:
                continue
            os.utime(board.path("reviewing", e.item))  # taken up again: the two hours start over
            again = (f"\nYou took this review before and have not handed it in. If you already made review/{e.item} for it, "
                     "switch to that branch and go on from there.")
        elif e.coder == who or not board.take_review(e.item, who):
            continue
        else:
            board.log(f"{who} reviewing {e.item}")
        print(read(e.path), end="")
        print(f"""
--- you are reviewing {e.item} ---{again}
1. Commit or stash anything in your worktree, then: git switch -c review/{e.item} {e.branch} && git rebase main
   (resolve any conflicts so the item still does what its note says).
2. {SELF} heavy {team(h).tests} must be green. Check the change against {e.item}'s acceptance criterion in the
   backlog, and fix small problems with extra commits on review/{e.item} (never a leaked key: reject it,
   as your leaked key rule says).
3. Then: {SELF} reviewed {e.item} "<what you checked or fixed, what the integrator must still verify live>"
   Or, if it needs real rework: {SELF} reject {e.item} "<specific reason>\"""")
        return
    print("nothing to review")


def reviewed(item, notes):
    valid_item(item)
    h = at_top()
    board, t = Board(h.team_dir), team(h)
    entry = queued(board, item)
    branch = current_branch()
    if branch != f"review/{item}":
        raise Stop(f"run this on branch review/{item} (you are on {branch})")
    committed_on_main()
    # Before the entry is touched: a refusal leaves it, and the review, as they were.
    found = protected_found(t, "main", "HEAD", f"{item} is not marked reviewed")
    if found:
        reason = f"it changes {found.short}, which only the operator may change; take them out"
        raise Stop(f"{branch} changes files the team may not change: {found.files}. If a commit of yours brought them in, take them out "
                   f"({found.undo}) and run T reviewed again. If the item's own work did, or it cannot be done without them: "
                   f"T reject {item} {quoted(reason)}")
    if not board.mark_reviewed(item, entry.path, t.me, short_head(), notes):  # accepted, rejected or submitted again meanwhile
        raise Stop(f"{item} is not in the review queue")
    board.log(f"{t.me} reviewed {item}")
    print(f"{item} marked reviewed on {branch}")
    maybe_fresh(t)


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
