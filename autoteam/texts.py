"""Small pieces of what agents and the operator are told."""
import re


def q(s):
    """A word as bash's printf %q writes it: commands in messages are for a shell, and team files are read by one."""
    if not s:
        return "''"
    if re.search(r"[\x00-\x1f\x7f\udc80-\udcff]", s):
        named = {"\a": "\\a", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\v": "\\v", "\f": "\\f", "\r": "\\r", "\x1b": "\\E", "\\": "\\\\", "'": "\\'"}
        return "$'" + "".join(named.get(c) or ("\\%03o" % (ord(c) & 0xFF) if c < " " or c == "\x7f" or "\udc80" <= c <= "\udcff" else c) for c in s) + "'"
    s = re.sub(r"""([ '"\\|&;()<>!{}*\[\]?^$`,])""", r"\\\1", s)
    return re.sub(r"^([~#])|(?<=[:=])~", lambda m: "\\" + m.group(), s)


def quoted(s):
    """A word as bash's ${s@Q} writes it (for text without control characters)."""
    return "'" + s.replace("'", "'\\''") + "'"


def duration(minutes):
    return f"{minutes // 60}h{minutes % 60}m" if minutes >= 60 else f"{minutes}m"
