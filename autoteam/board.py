"""The team's board: the files under .git/auto-team, which bash and the other scripts read and write too."""
import os
import re
from datetime import datetime
from typing import NamedTuple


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

    def reviewer(self, item):
        """Who holds the review of an item: "" if nobody is named, None if nobody has taken it."""
        d = os.path.join(self.dir, "reviewing", item)
        return read(os.path.join(d, "owner")).rstrip("\n") if os.path.isdir(d) else None

    def unfinished_reviews(self, who):
        """The queued items an agent took with T review and hasn't handed in, oldest first."""
        return [e.item for e in self.entries() if not e.reviewed_by and (self.reviewer(e.item) or "") == who]

    def log(self, text):
        with open(os.path.join(self.dir, "log"), "a", encoding="utf-8", errors="surrogateescape") as f:
            f.write(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {text}\n")
