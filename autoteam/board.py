"""The team's board: the files under .git/auto-team, which team-state.py, team-route.py and team-backlog.py read too."""
import contextlib
import errno
import os
import re
import shutil
import sys
import time
from datetime import datetime
from typing import NamedTuple

from .system import appending, lock, patiently, removable, shared


class Entry(NamedTuple):
    """An item in the review queue."""
    path: str
    item: str
    coder: str
    branch: str
    reviewed_by: str


def read(path):
    """A file's text, or "" if there is none: another agent may just have removed it."""
    def text():
        with open(path, encoding="utf-8", errors="surrogateescape", newline="", opener=shared) as f:
            return f.read()
    try:
        return patiently(text)
    except FileNotFoundError:
        return ""


def write(path, text, mode="w"):
    with open(path, mode, encoding="utf-8", errors="surrogateescape", newline="\n", opener=appending if mode == "a" else None) as f:
        f.write(text)


def now():
    """The time as date -Is writes it."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def names(directory):
    try:
        return sorted(n for n in os.listdir(directory) if not n.startswith("."))
    except FileNotFoundError:
        return []


def drop(path):
    """Remove a file or a directory, if it is there."""
    remove = shutil.rmtree if os.path.isdir(path) else os.remove
    with contextlib.suppress(FileNotFoundError):
        patiently(remove, path)


def clear(directory):
    """Remove a directory as far as that is possible, as rm -rf does: what cannot go does not keep the rest. Returns
    a line for each thing that stays for a reason of its own, not for those it lies in."""
    stay = {}

    def failed(do, path, e):
        e = e[1] if isinstance(e, tuple) else e  # onerror's
        if isinstance(e, PermissionError):
            with contextlib.suppress(OSError):
                if removable(path):
                    return do(path)
        inside = e.errno == errno.ENOTEMPTY and any(p.startswith(path + os.sep) for p in stay)
        if not inside and not isinstance(e, FileNotFoundError):  # something still running may remove its files itself
            stay[path] = f"auto-team: cannot remove {path}: {e.strerror or e}"
    shutil.rmtree(directory, **{"onexc" if sys.version_info >= (3, 12) else "onerror": failed})
    return list(stay.values())


class Board:
    def __init__(self, team_dir):
        self.dir = team_dir

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def _entry(self, name):
        path = self.path("ready", name)
        text = read(path)

        def field(key):
            return re.findall(rf"^{key}: (.*)$", text, re.M) or [""]
        # The first line of a name is the header's: the note below it may hold such lines too.
        return Entry(path, *(field(k)[0] for k in ("item", "coder", "branch")), "\n".join(field("reviewed-by"))) if text else None

    def entries(self):
        """The queue, oldest first."""
        return [e for e in map(self._entry, names(self.path("ready"))) if e]

    def _entry_names(self, item):
        return [n for n in names(self.path("ready")) if n.partition("-")[2] == item]

    def entry(self, item):
        """The oldest entry for exactly this id, or None."""
        return next((e for e in map(self._entry, self._entry_names(item)) if e), None)

    def _put(self, path, text):
        """Write an entry, whole from the first moment. It gets its name in ready/ only then: until it has it, it
        lies outside, where nobody takes it for one. The caller holds the lock, as does whoever removes an entry:
        else this could bring back one that has just been removed."""
        new = self.path(f".entry-{os.getpid()}")
        write(new, text)
        patiently(os.replace, new, path)

    def submit(self, item, coder, branch, commit, note):
        """Queue an item. The new entry is placed before an earlier one goes, so ready/ holds one at every moment.
        (Who listed ready/ before that and opens the earlier one after it finds that one gone.)"""
        os.makedirs(self.path("ready"), exist_ok=True)
        with lock(self.path(".lock")):
            earlier = self._entry_names(item)
            self._put(self.path("ready", f"{time.time_ns()}-{item}"), f"item: {item}\ncoder: {coder}\nbranch: {branch}\ncommit: {commit}\n\n{note}\n")
            for n in earlier:
                drop(self.path("ready", n))

    def mark_reviewed(self, item, path, who, commit, notes):
        """Note a review in the item's entry at path, which then names the review's branch. False if that entry is
        gone: one submitted since is another, which nobody has reviewed."""
        with lock(self.path(".lock")):
            text = read(path)
            if not text:
                return False
            head, blank, note = text.partition("\n\n")  # only the header's lines are the entry's own: a note may hold such lines too
            head = re.sub("^branch: .*", f"branch: review/{item}", head, flags=re.M)
            head = re.sub("^commit: .*", f"commit: {commit}", head, flags=re.M)
            self._put(path, f"{head}{blank}{note}\nreviewed-by: {who}\n{notes}\n")
            drop(self.path("reviewing", item))
        return True

    def dequeue(self, item, path):
        """Take an item's entry off the queue, and with it the lock of its review."""
        with lock(self.path(".lock")):
            drop(path)
            drop(self.path("reviewing", item))

    def accept(self, item, who, verb):
        """Drop the item's claim, its rejections, its queue entry if it has one, and the lock of its review."""
        self.release(item)
        drop(self.path("rejects", item))
        with lock(self.path(".lock")):
            entry = self.entry(item)
            if entry:
                drop(entry.path)
            drop(self.path("reviewing", item))
        self.log(f"{who} {verb} {item}" + (f" from {entry.coder}" if entry and entry.coder else ""))

    def claims(self):
        """(item, owner, area) of every claim, in name order."""
        top = self.path("claims")
        return [(n, *(read(os.path.join(top, n, f)).rstrip("\n") for f in ("owner", "area")))
                for n in names(top) if os.path.isdir(os.path.join(top, n))]

    def owner(self, item):
        """Who has claimed an item, "" if nobody is named."""
        return read(self.path("claims", item, "owner")).rstrip("\n")

    def claim(self, item, owner, area):
        """Take an item for an agent; False if it is taken."""
        os.makedirs(self.path("claims"), exist_ok=True)
        return self._take(self.path("claims", item), owner=owner, area=area)

    def _take(self, d, **notes):
        """Make a directory that stands for something taken, with a file for each note; False if it is there."""
        try:
            os.mkdir(d)  # of several that try at once, one makes it
        except FileExistsError:
            return False
        try:
            for name, text in notes.items():
                write(os.path.join(d, name), text + "\n")
        except OSError:  # a full disk: nobody would know whose it is, or give it back
            drop(d)
            raise
        return True

    def release(self, item):
        drop(self.path("claims", item))

    def count_rejection(self, item):
        """Rejections count towards escalation to the strong model (team-route.py)."""
        f = self.path("rejects", item)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        write(f, f"{int(read(f) or 0) + 1}\n")

    def reviewer(self, item):
        """Who holds the review of an item: "" if nobody is named, None if nobody has taken it."""
        d = self.path("reviewing", item)
        return read(os.path.join(d, "owner")).rstrip("\n") if os.path.isdir(d) else None

    def take_review(self, item, who):
        """Take the review of an item for an agent; False if it is taken."""
        return self._take(self.path("reviewing", item), owner=who)

    def drop_stale_reviews(self):
        """Give back the reviews that were taken more than two hours ago."""
        os.makedirs(self.path("reviewing"), exist_ok=True)
        for n in names(self.path("reviewing")):
            d = self.path("reviewing", n)
            with contextlib.suppress(FileNotFoundError):
                if time.time() - os.stat(d).st_mtime > 120 * 60:
                    drop(d)

    def unfinished_reviews(self, who):
        """The queued items an agent took with T review and hasn't handed in, oldest first."""
        return [e.item for e in self.entries() if not e.reviewed_by and (self.reviewer(e.item) or "") == who]

    def inbox(self, who):
        return self.path(f"inbox-{who}.md")

    def post(self, to, heading, text):
        """Append a text to an agent's inbox; its T wait returns on it."""
        os.makedirs(self.dir, exist_ok=True)
        with lock(self.path(".lock")):
            write(self.inbox(to), f"## {heading}\n{text}\n\n", "a")

    def deliver(self, sender, to, text):
        self.post(to, f"from {sender} ({now()})", text)

    def take_inbox(self, who):
        """An agent's messages, which are then gone from its inbox."""
        with lock(self.path(".lock")):
            text = read(self.inbox(who))
            drop(self.inbox(who))
        return text

    def log(self, text):
        write(self.path("log"), f"[{now()}] {text}\n", "a")
