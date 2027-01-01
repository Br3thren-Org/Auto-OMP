"""Git: running it, where the caller stands, and the backlog on main."""
import functools
import os
import re
import subprocess
import sys
import tempfile
import time

from .board import drop, read, write
from .system import NO_WINDOW, as_shell, environment, held_back, limited, login_hint, output_until_told
from .texts import CALL


class Stop(Exception):
    """Ends the command with this text as its error."""


class Failed(SystemExit):
    """Ends the command with status 1: the program that this names has failed, and has said why itself."""

    def __init__(self, command):
        super().__init__(command)
        self.code = 1


def git(*args, cwd=None, check=False, errors=subprocess.DEVNULL, **options):
    """Run git. With check, its failure ends the command, with git's own error. Else errors says where that goes:
    nowhere, to the caller's stderr (None), or with the output (STDOUT).
    A signal that tells this program to end does so once git has ended: until then git may be at work on what the
    program would clean up."""
    if check:
        errors = None
    if errors is None:
        sys.stdout.flush()  # what was said before git's error comes before it
    with held_back():
        r = subprocess.run(["git", *args], cwd=cwd, stdout=subprocess.PIPE, stderr=errors, **options)
    if check and r.returncode:
        raise Failed(" ".join(["git", *args]))
    r.stdout = r.stdout.decode("utf-8", "surrogateescape")  # not by subprocess, which would change line ends
    return r


class Here:
    """Where the caller stands. Inside .git there is no work tree: top and me are ""."""

    def __init__(self, top, common, error):
        self.top, self.common, self._error = top, common, error
        self.main, self.team_dir = os.path.dirname(common), common + "/auto-team"

    @property
    def me(self):
        """Who is calling: "tester" (the integrator) in the main checkout, else the worktree's agent name."""
        if not self.top:  # only a command that asks for the name shows git's error
            sys.stdout.flush()
            sys.stderr.write(self._error)
        return "tester" if self.top == self.main else os.path.basename(self.top).removeprefix(os.path.basename(self.main) + "-")


@functools.cache  # a command stands in one place
def here():
    # The common directory comes first: git prints it before it fails for want of a work tree.
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel"], capture_output=True)
    common, _, top = r.stdout.decode("utf-8", "surrogateescape").partition("\n")
    if not common:
        raise Stop("run this inside the repo or one of its worktrees")
    return Here(top.rstrip("\n"), common, r.stderr.decode("utf-8", "surrogateescape"))


def at_top():
    """Go to the top of the caller's checkout, where the roster's paths start, and return here(). Inside .git there
    is none: the caller stays where it is."""
    h = here()
    if h.top:
        os.chdir(h.top)
        os.environ["PWD"] = h.top  # as a shell's cd does: the project's hooks may look there
    return h


def short(commit):
    return git("rev-parse", "--short", commit, check=True).stdout.rstrip("\n")


def main_now():
    return short("main")


def newest_cycle(at, repo="."):
    """The number of the newest docs/goals/cycle-N, as it is written there; "" without one."""
    return max(re.findall(r"^docs/goals/cycle-([0-9]+)$", git("-C", repo, "ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M), key=int, default="")


def newest_backlog(at):
    """The object name of the newest cycle's BACKLOG.md, whether there is one or not; "" without a cycle."""
    cycle = newest_cycle(at)
    return f"{at}:docs/goals/cycle-{cycle}/BACKLOG.md" if cycle else ""


def backlog_ref(at="main"):
    ref = newest_backlog(at)
    return ref if ref and not git("cat-file", "-e", ref).returncode else ""


def main_backlog(at="main"):
    """The text of main's newest backlog, or None. at: the commit main is at, if the caller has asked git for it."""
    ref = newest_backlog(at)
    r = git("show", ref) if ref else None
    return r.stdout if r and not r.returncode else None


def valid_item(item):
    """An id names a claim directory and the branch team/<id>, so it never starts with "-" or "."."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", item):
        raise Stop(f"bad item id: {item} (an id looks like c1-012: 'todo' lists them, 'help' lists the commands)")


BATCH = ("--merges", "--invert-grep", "--grep=^Merge main", "main..team/batch")  # merges of main into the batch don't count


def batch_age():
    """How long the integrator's live batch has been open, in minutes: since its oldest item merge. None without one."""
    times = git("log", "--format=%ct", *BATCH).stdout.split()
    return int((time.time() - int(times[-1])) / 60) if times else None


def batch_size():
    return int(git("rev-list", "--count", *BATCH, check=True).stdout)


def install_batch_guard():
    """Enforce the batch cap in git: hooks in the shared hooks directory (every worktree uses it) refuse a new item
    merge into an over-cap team/batch. Only our own hooks are written; a project's are left alone."""
    if git("config", "core.hooksPath").stdout.rstrip("\n"):
        return
    hooks = f"{here().common}/hooks"
    os.makedirs(hooks, exist_ok=True)
    for name in ("pre-merge-commit", "pre-commit"):
        f = f"{hooks}/{name}"
        if not os.path.exists(f) or "auto-team batch guard" in read(f):
            write(f, f"#!/bin/sh\n# auto-team batch guard: no new items into an over-cap team/batch\nexec {CALL} __batch-guard\n")
            os.chmod(f, os.stat(f).st_mode | 0o111)


def without_login(text):
    """A text without the name and password or token that a URL in it may have: what we say ends up in logs, and agents read it. Not
    that of ssh, whose git@ is no secret."""
    return re.sub(r"\b((?:https?|ftps?)://)[^/\s]*@", r"\1", text, flags=re.I)


def push_error(text):
    """The line of git's output that says why it failed: a push's "! [rejected]" line when there is one (what
    follows it only says that the push failed), else the first fatal or error line, else the last line."""
    lines = [l for l in text.split("\n") if l.strip() and not l.startswith("hint:")]
    refs = [l for l in lines if l.startswith(" ! ")]
    errors = [l for l in lines if l.startswith(("fatal:", "error:"))]
    why = refs[-1][3:] if refs else errors[0] if errors else lines[-1] if lines else ""
    return without_login(" ".join(why.split())) + login_hint(why)


def check_no_main_checkout():
    """The fast lane and the operator move main, so nobody may have it checked out."""
    for tree in git("worktree", "list", "--porcelain", check=True).stdout.split("\n\n"):
        lines = tree.split("\n")
        if "branch refs/heads/main" in lines:
            raise Stop(f"main is checked out in {lines[0].removeprefix('worktree ')}; switch that checkout to another branch first "
                       "(the integrator: git switch -C team/batch)")


def commit_backlog(ref, text, message):
    """Commit a new text of the backlog onto main without any checkout. ref, <commit>:<path>, is where the old text
    was read: the new commit is built on that commit, and main moves only if it is still there. Otherwise this is
    False and nothing changes, so a newer main is never overwritten with stale text. Callers hold the landing lock."""
    old, _, path = ref.partition(":")
    with tempfile.TemporaryDirectory() as d:
        def made(*args, **options):
            r = git(*args, errors=None, env=environment(GIT_INDEX_FILE=f"{d}/index"), **options)
            r.check_returncode()
            return r.stdout.rstrip("\n")
        try:
            write(f"{d}/text", text)
            with open(f"{d}/text", "rb") as f:  # not through a pipe: a git that ends before it has read it all would end this program
                blob = made("hash-object", "-w", "--stdin", stdin=f)
            made("read-tree", old)
            made("update-index", "--cacheinfo", f"100644,{blob},{path}")
            commit = made("commit-tree", made("write-tree"), "-p", old, "-m", message)
            made("update-ref", "refs/heads/main", commit, old)
        except subprocess.CalledProcessError:
            return False
    return True


def mark_done(label, items):
    """Commit "[x] <item> DONE(<label>)" marks for the items onto main. Callers hold the landing lock."""
    ref = backlog_ref(git("rev-parse", "main", errors=None).stdout.rstrip("\n"))
    if not ref or not items:
        return
    text = marked = git("show", ref, check=True).stdout
    for i in items:
        marked = re.sub(rf"^- \[ \] {re.escape(i)}(?= |$)", f"- [x] {i} DONE({label})", marked, flags=re.M)
    if marked != text and not commit_backlog(ref, marked, f"chore: mark {' '.join(items)} DONE"):
        raise Stop(f"could not mark {' '.join(items)} DONE: main moved although the landing lock was held")


def land_from(commit, *options):
    """Take the landing's checkout to a commit, on no branch. If git refuses (a file is in the way), the landing ends:
    what is merged next would be merged onto something else than main, and main would lose what it has gained."""
    if git("switch", "-q", *options, "--detach", commit, errors=None).returncode:
        raise Stop(f"this checkout cannot go to {short(commit)}: git's error above says what is in the way. Nothing lands from here "
                   "until that is out of the way: then run T land again.")


def move_main(base, commit, command):
    """Move main from base to a commit that has all of it: whatever went wrong before, main loses nothing. Callers hold
    the landing lock. command: what to run again if somebody has moved main all the same."""
    if git("merge-base", "--is-ancestor", base, commit, errors=None).returncode:
        raise Stop(f"{short(commit)}, which was to land, does not have all of main ({short(base)}): nothing landed; run {command} again")
    if git("rev-parse", "main", check=True).stdout.rstrip("\n") != base:
        raise Stop(f"main moved during the landing although the lock was held; run {command} again")
    if git("update-ref", "refs/heads/main", commit, base, errors=None).returncode:
        raise Stop("could not move main")


def push_main(team_dir):
    """Push main to origin. A push that fails is recorded in push-failed for status and the view (when the
    failures began, the commit that could not be pushed, git's reason): a remote that rejects every
    push must not go unnoticed for days. The record ends with a push that works or with origin itself."""
    f = f"{team_dir}/push-failed"
    if git("remote", "get-url", "origin").returncode:
        drop(f)
        return
    # Not subprocess.run: if this program is told to end, the push goes on, and with its time limit.
    p = subprocess.Popen(limited(2, ["git", "push", "-q", "origin", "main"]), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=environment(**NO_WINDOW))
    out, status = without_login(output_until_told(p).decode("utf-8", "surrogateescape").rstrip("\n")), as_shell(p.returncode)
    if out:
        print("\n".join(out.split("\n")[-3:]))
    # git's exit status decides: origin/main need not be a branch this repository tracks.
    if not status:
        drop(f)
        return
    why = "no answer from origin within 120 s" if status == 124 else push_error(out) or f"git push ended with status {status}"
    # The time stays that of the first failure until origin has the commit that failed then (a push
    # made by hand): a failure after that is a new one.
    since, old = (read(f).split("\n") + [""])[:2]
    if not re.fullmatch("[0-9]+", since) or not git("merge-base", "--is-ancestor", old, "origin/main").returncode:
        since = int(time.time())
    write(f, f"{since}\n{git('rev-parse', 'main').stdout.rstrip()}\n{why}\n")
    print("auto-team: pushing main failed; it is landed locally and the next landing pushes it")
