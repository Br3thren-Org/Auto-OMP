"""What keeps a change from being handed in or landed: the roster's @protect paths, and its page check (@render).

The roster's paths are git's, from the top of the repository, so git compares there, wherever a command is run."""
import os
import re
import subprocess
import time
from typing import NamedTuple

from .board import read, write
from .gitrepo import Stop, git, here
from .texts import q, some_of

RENDER_AGAIN = 10  # minutes after a page check that could not run before the items waiting for it are tried again ahead of others


class Protected(NamedTuple):
    """The files a branch changed though only the operator may."""
    files: str  # for the one at this checkout
    short: str  # for a message to another agent
    undo: str   # how they are taken out: a file main has is put back as it is there, one the branch added goes


def split(paths):
    """The paths of a roster line, split at white space only: quotes and # are part of a path."""
    return re.findall(r"[^ \t\n]+", paths)


def protected_in(team, base, head, *options):
    """The files under a path of the roster's @protect line that head changed since it left base (added, changed,
    removed or moved away, or only its mode). Without the line there are none, and git isn't called. If git does not
    take the line (a path outside the repository), nothing says the files are as the operator left them: it shows its
    error, this raises CalledProcessError, and the caller ends with protect_unread."""
    if not team.protect:
        return []
    r = git("diff", "--name-only", "--no-renames", "-z", *options, f"{base}...{head}", "--", *split(team.protect), cwd=here().top, errors=None)
    r.check_returncode()
    return [name for name in re.split("[\0\n]", r.stdout) if name]


def protect_list(team, changes, option=""):
    """The command that prints every one of them."""
    return " ".join(["git diff --name-only --no-renames", *([option] if option else []), changes, "--", *map(q, split(team.protect))])


def protect_unread(team, otherwise):
    """After git's error. otherwise: what does not happen now."""
    ask = "put this line at the top of the blockers file" if team.kind == "integrator" else f"T tell {team.agents[0].name} this line"
    line_refused(here().team_dir, "protect", team.protect)
    raise Stop(f"git does not take the roster's @protect line ({team.protect}): its error is above. Nothing says which files of it "
               f"are changed, so {otherwise} until the operator has corrected that line: {ask}.")


def protected_found(team, base, head, otherwise):
    """What HEAD (head), which has all of main (base), changed of such files, or None. otherwise: what does not
    happen if git cannot tell."""
    try:
        touched = protected_in(team, base, head)
        added = touched and protected_in(team, base, head, "--diff-filter=A")
    except subprocess.CalledProcessError:
        protect_unread(team, otherwise)
    if not touched:
        return None
    if not added:
        undo = "git checkout main -- <file>, then commit"
    elif len(added) == len(touched):
        undo = "git rm <file>, then commit"
    else:
        undo = ("git checkout main -- <file>; git rm <file> for those main does not have: "
                f"{some_of(added, protect_list(team, 'main...HEAD', '--diff-filter=A'))}; then commit")
    return Protected(some_of(touched, protect_list(team, "main...HEAD")), some_of(touched), undo)


def line_refused(team_dir, setting, paths):
    """Record a @protect or @render-paths line that git does not take, for status and the view (since when, the
    line's paths, git's reason): its error reaches only the agent who ran into it. The record counts for as long as
    the roster has that very line (team-state.py compares the two)."""
    r = git("diff", "--quiet", "HEAD", "HEAD", "--", *split(paths), cwd=here().top, errors=subprocess.STDOUT)
    if not r.returncode:  # it takes the line: it was a commit it could not read
        return
    f = f"{team_dir}/refused-{setting}"
    since, old = (read(f).split("\n") + [""])[:2]
    if not re.fullmatch("[0-9]+", since) or old != paths:
        since = int(time.time())
    os.makedirs(team_dir, exist_ok=True)
    write(f, f"{since}\n{paths}\n{push_error(r.stdout)}\n")


def push_error(text):
    """The line of git's output that says why it failed: a push's "! [rejected]" line when there is one (what
    follows it only says that the push failed), else the first fatal or error line, else the last line."""
    lines = [l for l in text.split("\n") if l.strip() and not l.startswith("hint:")]
    refs = [l for l in lines if l.startswith(" ! ")]
    errors = [l for l in lines if l.startswith(("fatal:", "error:"))]
    why = refs[-1][3:] if refs else errors[0] if errors else lines[-1] if lines else ""
    return " ".join(why.split())


def render_wanted(team, base, head, errors=None):
    """Whether the page check (@render) is to run for the change from base to head: for every change when the roster
    names no @render-paths, else for one that touches them (or that git cannot compare)."""
    if not team.render or not team.render_paths:
        return bool(team.render)
    status = git("diff", "--quiet", base, head, "--", *split(team.render_paths), cwd=here().top, errors=errors).returncode
    if status > 1:
        line_refused(here().team_dir, "render-paths", team.render_paths)
    return status != 0


def render_needed(team, branch):
    """Whether an item's own change is one the page check is for. Git's errors are not shown."""
    return render_wanted(team, git("merge-base", "main", branch).stdout.rstrip("\n"), branch, subprocess.DEVNULL)


def render_waits(team, team_dir):
    """Whether the page check could not run within the last RENDER_AGAIN minutes. The items that need it then wait:
    T land takes the others first, and T wait does not wake anyone for them alone."""
    try:
        return bool(team.render) and time.time() - os.stat(f"{team_dir}/render-failed").st_mtime < RENDER_AGAIN * 60
    except FileNotFoundError:  # no record
        return False
