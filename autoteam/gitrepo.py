"""Git: running it, where the caller stands, and the backlog on main."""
import functools
import os
import re
import subprocess
import sys
import time


class Stop(Exception):
    """Ends the command with this text as its error."""


def git(*args, cwd=None, check=False, errors=subprocess.DEVNULL):
    """Run git. With check, its failure ends the command, with git's own error. Else errors says where that goes:
    nowhere, to the caller's stderr (None), or with the output (STDOUT)."""
    if check:
        errors = None
    if errors is None:
        sys.stdout.flush()  # what was said before git's error comes before it
    r = subprocess.run(["git", *args], cwd=cwd, stdout=subprocess.PIPE, stderr=errors)
    if check and r.returncode:
        sys.exit(1)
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
    return h


def newest_backlog(at):
    """The object name of the newest cycle's BACKLOG.md, whether there is one or not; "" without a cycle."""
    cycles = re.findall(r"^docs/goals/cycle-([0-9]+)$", git("ls-tree", "-d", "--name-only", "--full-tree", at, "docs/goals/").stdout, re.M)
    return f"{at}:docs/goals/cycle-{max(cycles, key=int)}/BACKLOG.md" if cycles else ""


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


def push_error(text):
    """The line of git's output that says why it failed: a push's "! [rejected]" line when there is one (what
    follows it only says that the push failed), else the first fatal or error line, else the last line."""
    lines = [l for l in text.split("\n") if l.strip() and not l.startswith("hint:")]
    refs = [l for l in lines if l.startswith(" ! ")]
    errors = [l for l in lines if l.startswith(("fatal:", "error:"))]
    why = refs[-1][3:] if refs else errors[0] if errors else lines[-1] if lines else ""
    return " ".join(why.split())
