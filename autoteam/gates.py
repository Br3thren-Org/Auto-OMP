"""What keeps a change from being handed in or landed: the roster's @protect paths, its fast gate and its page check
(@render).

The roster's paths are git's, from the top of the repository, so every function here is called at the top of the
checkout it is about."""
import collections
import contextlib
import os
import re
import subprocess
import sys
import time
from typing import NamedTuple

from .board import clear, drop, read, write
from .gitrepo import Stop, git, land_from, push_error, short
from .system import PROGRAM, environment, limited, patiently, shell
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
    r = git("diff", "--name-only", "--no-renames", "-z", *options, f"{base}...{head}", "--", *split(team.protect), errors=None)
    r.check_returncode()
    return [name for name in re.split("[\0\n]", r.stdout) if name]


def protect_list(team, changes, option=""):
    """The command that prints every one of them."""
    return " ".join(["git diff --name-only --no-renames", *([option] if option else []), changes, "--", *map(q, split(team.protect))])


def protect_unread(team, otherwise):
    """After git's error. otherwise: what does not happen now."""
    ask = "put this line at the top of the blockers file" if team.kind == "integrator" else f"T tell {team.agents[0].name} this line"
    line_refused(team, "protect", team.protect)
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


def line_refused(team, setting, paths):
    """Record a @protect or @render-paths line that git does not take, for status and the view (since when, the
    line's paths, git's reason): its error reaches only the agent who ran into it. The record counts for as long as
    the roster has that very line (team-state.py compares the two)."""
    r = git("diff", "--quiet", "HEAD", "HEAD", "--", *split(paths), errors=subprocess.STDOUT)
    if not r.returncode:  # it takes the line: it was a commit it could not read
        return
    f = f"{team.dir}/refused-{setting}"
    since, old = (read(f).split("\n") + [""])[:2]
    if not re.fullmatch("[0-9]+", since) or old != paths:
        since = int(time.time())
    os.makedirs(team.dir, exist_ok=True)
    write(f, f"{since}\n{paths}\n{push_error(r.stdout)}\n")


def render_wanted(team, base, head, errors=None):
    """Whether the page check (@render) is to run for the change from base to head: for every change when the roster
    names no @render-paths, else for one that touches them (or that git cannot compare)."""
    if not team.render or not team.render_paths:
        return bool(team.render)
    status = git("diff", "--quiet", base, head, "--", *split(team.render_paths), errors=errors).returncode
    if status > 1:
        line_refused(team, "render-paths", team.render_paths)
    return status != 0


def render_needed(team, branch):
    """Whether an item's own change is one the page check is for. Git's errors are not shown."""
    return render_wanted(team, git("merge-base", "main", branch).stdout.rstrip("\n"), branch, subprocess.DEVNULL)


def render_waits(team):
    """Whether the page check could not run within the last RENDER_AGAIN minutes. The items that need it then wait:
    T land takes the others first, and T wait does not wake anyone for them alone."""
    try:
        return bool(team.render) and time.time() - os.stat(f"{team.dir}/render-failed").st_mtime < RENDER_AGAIN * 60
    except FileNotFoundError:  # no record
        return False


def forget_records(team):
    """A record of a check that could not run ends with the roster's @render line: nothing waits for the check then.
    One of a line git refused ends when the roster has another. The three commands that land call this once they hold
    the landing lock."""
    if not team.render:
        drop(f"{team.dir}/render-failed")
    for setting, paths in (("protect", team.protect), ("render-paths", team.render_paths)):
        f = f"{team.dir}/refused-{setting}"
        if (read(f).split("\n") + [""])[1] != paths:
            drop(f)


def tail(path, lines, file=None):
    """Print a log's last lines, to stdout or to the file given."""
    with open(path, "rb") as f:
        print(b"".join(collections.deque(f, lines)).decode("utf-8", "surrogateescape"), end="", file=file)


# The shell around the command says nothing itself (bash's "Killed" for a command that died of a signal would be taken
# for the command's last line); the command's own output goes on as it was. It outlives the limit's TERM and waits for
# the command: timeout waits for this shell, so a command that ignores TERM is still there for its KILL 30 s later. And
# it writes no status for a run the limit ended, however the command took the TERM (one that then exits 0 has not passed).
KEEP_STATUS = 't=; trap "t=1" TERM; exec 3>&2 2>/dev/null; bash -c "$1" 2>&3 3>&-; s=$?; [ -n "$t" ] || echo "$s" >"$2"; exit "$s"'


def fast_gate(team, log, run):
    """Run the fast gate in the current checkout, its output added to log. A timing flake under load fails a different
    test each run: a failed gate is rerun (@gate-retries times) before it counts. Returns 0, or how often it failed.
    run(argv, **options) runs a command and returns its status (run_holding or run_apart)."""
    tries = 0
    while True:
        with open(log, "ab") as out:
            if not run([*PROGRAM, "heavy", *limited(team.gate_timeout, shell(team.fast_gate))], stdout=out, stderr=out):
                return 0
        tries += 1
        if tries > team.gate_retries:
            return tries
        again = f"the fast gate failed; rerunning it to rule out a flake ({tries} of {team.gate_retries})"
        print(again)
        write(log, again + "\n", "a")


class Checked(NamedTuple):
    """How the page check went."""
    status: int  # 0: no finding, 1: findings, 2: it could not run
    why: str     # why it could not run
    shots: str   # the directory of its pictures, kept only for a finding


def render_check(team, directory, log, name, run):
    """Run the page check in the current checkout the way the fast gate is run, its output added to log.
    AUTO_TEAM_SHOTS tells it where its pictures go. Only the command's own status blames anyone: it is written to a
    file beside the command, where what runs it (heavy, systemd-run, timeout) cannot stand in for it. When it could
    not run (any other status of its own than 0 and 1, its death by a signal, the time limit, or a wrapper that ended
    before the command did), render-failed keeps why for status and the view (when that began, the command, why,
    name) until a check runs again."""
    began = time.time()
    failed, status = f"{directory}/render-failed", f"{directory}/render-status.{os.getpid()}"
    shots = f"{directory}/shots/{int(began)}-{name[:120]}"
    if os.path.exists(shots):
        shots += f".{os.getpid()}"
    os.makedirs(shots)
    drop(status)
    before = os.path.getsize(log) if os.path.exists(log) else 0
    with open(log, "ab") as out:
        rc = run([*PROGRAM, "heavy", *limited(team.gate_timeout, ["bash", "-c", KEEP_STATUS, "_", team.render, status])],
                 stdout=out, stderr=out, env=environment(AUTO_TEAM_SHOTS=shots))
    own = read(status).strip()  # nothing: the command did not end by itself
    drop(status)
    if own != "1":  # what is in the way of that (another user's files, from a container) is no reason not to land
        for line in clear(shots):
            print(line, file=sys.stderr)
    for d in (shots, f"{directory}/shots"):
        with contextlib.suppress(OSError):  # there is something in it, or the command took it away
            os.rmdir(d)
    if own != "1" or not os.path.exists(shots):  # no finding, or one without a picture
        shots = ""
    if own in ("0", "1"):
        drop(failed)
        return Checked(int(own), "", shots)
    # A run the limit ended has no status of its own: timeout reports 124, or dies of its own KILL (137) with a command
    # that outlived TERM by 30 s. A 137 before the limit was reached is not the limit's: something else ended them all
    # (the kernel or systemd, out of memory, most likely), and the operator is told that, with the command's last line.
    minutes = team.gate_timeout
    if not own and minutes and (rc == 124 or rc == 137 and time.time() - began >= minutes * 60):
        why = f"it ran longer than {minutes} minute{'s' * (minutes != 1)}"
    else:
        rc = int(own or rc)
        why = f"{last_words(log, before) or 'it printed nothing'} ({f'status {rc}' if rc <= 128 else f'ended by signal {rc - 128}'})"
    since = read(failed).partition("\n")[0]  # the time stays that of the first failure: how long nothing has landed for it
    write(failed, f"{since if re.fullmatch('[0-9]+', since) else int(time.time())}\n{team.render}\n{why}\n{name}\n")
    return Checked(2, why, "")


PASSED = Checked(0, "", "")


def pictures(shots):
    """What follows the name of a log."""
    return f"; its pictures: {shots}" if shots else ""


def landing_log(team):
    return f"{team.dir}/land-{int(time.time())}.log"


def gate_and_check(team, log, what, name, base, merge, run, tidy=lambda check: check()):
    """Run the fast gate on what has been merged onto main in the current checkout (from base to merge), and after it
    the page check, if that is for the change. Returns how often the gate failed, and how the check went. name: the
    check's, for its pictures and its record. tidy(check) runs the check (leaving_nothing, for a checkout that is used
    again)."""
    print(f"merged {what} onto main ({short(base)}); running the fast gate: {team.fast_gate}")
    tries = fast_gate(team, log, run)
    if tries or not render_wanted(team, base, merge):
        return tries, PASSED
    print(f"the fast gate passed; running the page check: {team.render}")
    return 0, tidy(lambda: render_check(team, team.dir, log, name, run))


def last_words(log, start):
    """The last line that says something of what was added to a log since it was start bytes long, as one line of plain
    text. heavy's own line about waiting for a slot doesn't count."""
    with open(log, "rb") as f:
        f.seek(start)
        text = f.read().decode("utf-8", "surrogateescape")
    last = ""
    for line in text.split("\n"):
        line = re.sub(r"[\x00-\x20\x7f]+", " ", re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line)).strip(" ")
        if line and not re.fullmatch(r"auto-team: all [0-9]+ heavy-command slots are busy; waiting for one", line):
            last = line
    return last[:300]


def untracked():
    """The files git neither tracks nor ignores, in its order."""
    return git("ls-files", "-z", "--others", "--exclude-standard").stdout.split("\0")[:-1]


def put_aside(log):
    """Save the changes to tracked files in this checkout beside the landing's log, before they are discarded, and say
    how to get them back. There were none when the landing began, but its gate may run for minutes, and the checkout may
    be the one somebody works in; whether they or the gate made them, git does not know. If they cannot be saved, this
    ends the landing, and they stay where they are. They are saved as git apply reads them, whatever the user's
    settings make of a diff. A submodule's own changes are not among them: they are not discarded either."""
    diff = ("diff", "--no-ext-diff", "--ignore-submodules=all")
    patch = git(*diff, "--binary", "--no-textconv", "--no-color", "-U3", "--src-prefix=a/", "--dst-prefix=b/", "HEAD", "--", check=True).stdout
    if not patch:
        return
    names = git(*diff, "--name-only", "-z", "HEAD", "--").stdout.split("\0")[:-1]
    stem = log.removesuffix(".log")
    f, n = f"{stem}.patch", 1
    while os.path.exists(f):  # two gates that began in the same second have one log
        n += 1
        f = f"{stem}-{n}.patch"
    try:
        write(f, patch)
    except OSError:
        drop(f)
        raise
    print(f"put aside what was changed in tracked files here during the landing (its gate or page check may have done that itself): "
          f"{some_of([q(name) for name in names])}. It is in {f}, as a change to {short('HEAD')}. If you changed nothing there yourself, "
          f"leave it. To get it back once the landing has ended: git -C {q(os.getcwd().replace(os.sep, '/'))} apply --whitespace=nowarn {q(f)}")


def go_back(commit, log):
    """Take the landing's checkout to a commit without the changes to tracked files in it, which are put aside. What the
    gate or the check has staged must be unstaged before."""
    put_aside(log)
    land_from(commit, "--discard-changes")


def leaving_nothing(log, check):
    """Run check() in this checkout, which is on a commit and no branch, and take away what it left there: the checkout
    is put back on that commit (the command may have committed or checked out), the changes to tracked files are put
    aside, and the files it made that git neither tracks nor ignores go. What git ignores stays (a build, the
    node_modules), and so does what was there before: T land refuses a checkout with changes to tracked files, but not
    one with files of the agent's own (notes, a .env the project forgot to ignore), and the integrator lands from the
    main checkout. If the gate before it or the command has only staged such a file, it is still one of those: hence the
    resets. log: the landing's. None for a worktree that nobody works in (the doctor's): nothing is put aside there, and
    what the gate has staged goes too."""
    if log:
        git("reset", "-q")
    at, had = git("rev-parse", "HEAD").stdout.strip(), set(untracked())
    try:
        return check()
    finally:  # also if it could not be recorded (a full disk)
        if log:
            git("reset", "-q")
            go_back(at, log)
        else:
            git("switch", "-q", "--discard-changes", "--detach", at, errors=None)
        for f in set(untracked()) - had:
            try:
                patiently(os.remove, f)  # not drop: a link to a directory is one of these files, and a repository (sub/) stays
            except OSError as e:
                print(f"auto-team: {e}", file=sys.stderr)
            if os.path.dirname(f):
                with contextlib.suppress(OSError):  # the first directory that is not empty
                    os.removedirs(os.path.dirname(f))
