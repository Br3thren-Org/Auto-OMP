"""Small pieces of what agents and the operator are told."""
import contextlib
import locale
import re

from .system import PROGRAM, TYPED

ODD = r"[\x00-\x1f\x7f\udc80-\udcff]"  # what bash only writes as $'...'


def q(s):
    """A word as bash's printf %q writes it: commands in messages are for a shell, and a team file's values are written like this."""
    if not s:
        return "''"
    if re.search(ODD, s):
        named = {"\a": "\\a", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\v": "\\v", "\f": "\\f", "\r": "\\r", "\x1b": "\\E", "\\": "\\\\", "'": "\\'"}
        return "$'" + "".join(named.get(c) or ("\\%03o" % (ord(c) & 0xFF) if c < " " or c == "\x7f" or "\udc80" <= c <= "\udcff" else c) for c in s) + "'"
    s = re.sub(r"""([ '"\\|&;()<>!{}*\[\]?^$`,])""", r"\\\1", s)
    return re.sub(r"^([~#])|(?<=[:=])~", lambda m: "\\" + m.group(), s)


CALL = " ".join(map(q, PROGRAM))  # the program in a command line that a shell runs


def typed(word):
    """A whole word of a command that somebody is to type, mostly a path or its @: in double quotes if a shell would read it otherwise. Both bash and
    PowerShell take these; only a $ or ` in them has to be written for one of the two, and is for bash."""
    return '"' + re.sub(r'([$`"\\])', r"\\\1", word) + '"' if re.search(r"[^\w@%+=:./~-]", word) else word


SELF = " ".join(map(typed, TYPED))  # what they are told to run


def quoted(s):
    """A word as bash's ${s@Q} writes it."""
    return q(s) if re.search(ODD, s) else "'" + s.replace("'", "'\\''") + "'"


def some_of(names, all_command=""):
    """Up to five of the names: "a, b and 3 more", and with a command, that it lists them all."""
    more = f" and {len(names) - 5} more" + (f" ({all_command}, at the top of the checkout, lists them all)" if all_command else "")
    return ", ".join(names[:5]) + (more if len(names) > 5 else "")


def duration(minutes):
    return f"{minutes // 60}h{minutes % 60}m" if minutes >= 60 else f"{minutes}m"


def in_order(names):
    """Names in the order a shell's * and sort give them in the caller's language, or byte by byte if the system doesn't
    have that one."""
    with contextlib.suppress(locale.Error):
        locale.setlocale(locale.LC_COLLATE, "")
    return sorted(names, key=locale.strxfrm)
