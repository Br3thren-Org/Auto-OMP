"""The team's board: the files under .git/auto-team, which bash and the other scripts read and write too."""
import contextlib
import os
import re
import shutil
from datetime import datetime
from typing import NamedTuple

from .system import lock


class Entry(NamedTuple):
    """An item in the review queue."""
    path: str
    item: str
    coder: str
    branch: str
    reviewed_by: str


def read(path):
    """A file's text, or "" if there is none: another agent may just have removed it."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def write(path, text, mode="w"):
    with open(path, mode, encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write(text)


def now():
    """The time as date -Is writes it."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def names(directory):
    try:
        return sorted(n for n in os.listdir(directory) if not n.startswith("."))
    except FileNotFoundError:
        return []


class Board:
    def __init__(self, team_dir):
        self.dir = team_dir

    def _entry(self, name):
        path = os.path.join(self.dir, "ready", name)
        text = read(path)

        def field(key):
            return re.findall(rf"^{key}: (.*)$", text, re.M) or [""]
        # The first line of a name is the header's: the note below it may hold such lines too.
        return Entry(path, *(field(k)[0] for k in ("item", "coder", "branch")), "\n".join(field("reviewed-by"))) if text else None

    def entries(self):
        """The queue, oldest first."""
        return [e for e in map(self._entry, names(os.path.join(self.dir, "ready"))) if e]

    def entry(self, item):
        """The oldest entry for exactly this id, or None."""
        found = (self._entry(n) for n in names(os.path.join(self.dir, "ready")) if n.partition("-")[2] == item)
        return next((e for e in found if e), None)

    def claims(self):
        """(item, owner, area) of every claim, in name order."""
        top = os.path.join(self.dir, "claims")
        return [(n, *(read(os.path.join(top, n, f)).rstrip("\n") for f in ("owner", "area")))
                for n in names(top) if os.path.isdir(os.path.join(top, n))]

    def owner(self, item):
        """Who has claimed an item, "" if nobody is named."""
        return read(os.path.join(self.dir, "claims", item, "owner")).rstrip("\n")

    def claim(self, item, owner, area):
        """Take an item for an agent; False if it is taken."""
        d = os.path.join(self.dir, "claims", item)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        try:
            os.mkdir(d)  # of several that try at once, one makes it
        except FileExistsError:
            return False
        write(os.path.join(d, "owner"), owner + "\n")
        write(os.path.join(d, "area"), area + "\n")
        return True

    def release(self, item):
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(os.path.join(self.dir, "claims", item))

    def reviewer(self, item):
        """Who holds the review of an item: "" if nobody is named, None if nobody has taken it."""
        d = os.path.join(self.dir, "reviewing", item)
        return read(os.path.join(d, "owner")).rstrip("\n") if os.path.isdir(d) else None

    def unfinished_reviews(self, who):
        """The queued items an agent took with T review and hasn't handed in, oldest first."""
        return [e.item for e in self.entries() if not e.reviewed_by and (self.reviewer(e.item) or "") == who]

    def inbox(self, who):
        return os.path.join(self.dir, f"inbox-{who}.md")

    def deliver(self, sender, to, text):
        """Append a message to an agent's inbox; its T wait returns on it."""
        os.makedirs(self.dir, exist_ok=True)
        with lock(os.path.join(self.dir, ".lock")):
            write(self.inbox(to), f"## from {sender} ({now()})\n{text}\n\n", "a")

    def take_inbox(self, who):
        """An agent's messages, which are then gone from its inbox."""
        with lock(os.path.join(self.dir, ".lock")):
            text = read(self.inbox(who))
            with contextlib.suppress(FileNotFoundError):
                os.remove(self.inbox(who))
        return text

    def log(self, text):
        write(os.path.join(self.dir, "log"), f"[{now()}] {text}\n", "a")
