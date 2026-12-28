"""Linux: locks, terminal sessions and processes."""
import contextlib
import fcntl
import os
import socket


@contextlib.contextmanager
def lock(path):
    """Hold the lock on a file, the one flock(1) takes: it ends with the process, however that ends."""
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def terminal_alive(server):
    """Whether a tmux server of that name (tmux -L) answers."""
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server))
            return True
        except OSError:
            return False


def process(pid):
    """A process as (its parent, its name), or None once it has gone."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="surrogateescape") as f:
            head, _, rest = f.read().rpartition(")")  # the name may hold a ")" itself
    except (FileNotFoundError, ProcessLookupError):
        return None
    return int(rest.split()[1]), head.partition("(")[2]
