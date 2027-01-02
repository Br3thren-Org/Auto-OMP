#!/usr/bin/env python3
"""Reads omp's session files (used by auto-omp.sh, team-state.py).

  omp_session.py goal-state <project> [since]             active | paused | complete | none; with <since>
      (epoch seconds) only sessions written at or after it are read, so an older one cannot answer
  omp_session.py check <project> <idle minutes> <since>   what the watchdog should do, "<action>\\t<detail>":
      paused     the goal is paused (omp was restarted): resume it
      idle       nothing happened for the idle time with the goal still active: nudge it
      retrying   the last call failed and it's too early to try again (the wait doubles per failure)
      blocked    it keeps failing with an error another try can't fix (key, billing, model): stop trying
      ok         working, or finished
  <since> is when omp was launched (epoch): errors from before that don't count against the new run.
"""
import glob
import json
import os
import re
import sys
import time

MAX_WAIT = 3600  # the longest pause between nudges while calls keep failing
FATAL = (
    ("auth", r"^\s*(401|403)\b|authentication_error|permission_error|invalid (api|x-api)[ -]?key|unauthorized"),
    ("billing", r"^\s*402\b|billing_error|insufficient (credit|balance|funds)|insufficient_quota"),
    ("config", r"model[^.]{0,80}(not found|does not exist|not available)|unknown model|no model selected|not_found_error"),
)


def clean(text, limit=200):
    """Model and tool output is untrusted: one line of printable text, safe to show in a terminal."""
    s = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def classify(message):
    message = message if isinstance(message, str) else str(message or "")
    if re.match(r"\s*(429|5\d\d)\b", message):
        return "transient"  # whatever the text says: the provider is busy or down
    for kind, pat in FATAL:
        if re.search(pat, message, re.I):
            return kind
    return "transient"


def brief(message):
    """The human part of a provider error, without the JSON around it."""
    message = message if isinstance(message, str) else str(message or "")
    m = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)"', message)
    return clean(m[1] if m else message, 160).rstrip(".")


def folder_name(project, home, windows=os.name == "nt", temp=""):
    """omp's name for a project's session folder. On Windows the paths are as windows_path gives them."""
    if not windows:
        return (project[len(home):] if home and project.startswith(home + "/") else project).replace("/", "-")
    for root, name in ((temp, "-tmp-"), (home, "-")):  # temp first: it is normally inside home
        root = root.rstrip("\\")
        rel = project[len(root):].strip("\\")
        if root and (project + "\\").lower().startswith(root.lower() + "\\") and not rel.startswith(".."):
            return name + re.sub(r"[\\/:]", "-", rel) if rel else name[:-1] or "-"
    return "--" + re.sub(r"[\\/:]", "-", re.sub(r"^[\\/]", "", project)) + "--"


def plain(path):
    r"""Without the \\?\ prefix, where the path can do without it."""
    if re.match(r"\\\\\?\\[a-z]:", path, re.I):
        return path[4:]
    return "\\\\" + path[8:] if path[:8].upper() == "\\\\?\\UNC\\" else path


def long_name(path):
    """With short names (RUNNER~1) written out."""
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    return buf.value if ctypes.windll.kernel32.GetLongPathNameW(path, buf, len(buf)) else path


def windows_path(path):
    """The path omp names the folder after: links and junctions followed, short names written out.
    Not os.path.realpath: that also replaces a subst drive by what it stands for, and omp doesn't."""
    path = os.path.abspath(plain(path))
    if not os.path.exists(path):
        return path
    done, rest = os.path.splitdrive(path)
    done, rest = done + "\\", rest.strip("\\").split("\\")
    while rest:
        step = os.path.join(done, rest.pop(0))
        try:
            target = plain(os.readlink(step))
        except (OSError, ValueError):  # ValueError: another kind of reparse point, e.g. OneDrive's
            target = "\\\\?\\"
        if target.startswith("\\\\?\\"):  # no link, or a mounted volume without a letter
            done = step
            continue
        done, tail = os.path.splitdrive(os.path.normpath(os.path.join(done, target)))
        done, rest = done + "\\", tail.strip("\\").split("\\") + rest
    return long_name(done)


def session_dir(project):
    windows = os.name == "nt"
    home, temp = os.environ.get("HOME", ""), ""
    if windows:
        home = os.path.expanduser("~")
        temp = os.environ.get("TEMP") or os.environ.get("TMP") or os.environ.get("SystemRoot", "") + "\\temp"
    agent = os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(home, ".omp/agent")
    root = os.path.join(agent, "sessions")
    if windows:
        project, home, temp = map(windows_path, (project, home, temp))
    folder = folder_name(project, home, windows, temp)
    exact = os.path.join(root, folder)
    if os.path.isdir(exact):
        return exact
    # omp encodes the project path as '/'->'-' but some versions wrap it in extra
    # leading/trailing dashes (e.g. '--work-src-BrowserScope--'); match on the
    # dash-stripped key so the reader works across those encodings.
    # Windows paths mean the same in any case.
    def key(name):
        return name.strip("-").casefold() if windows else name.strip("-")
    try:
        for name in os.listdir(root):
            if key(name) == key(folder):
                return os.path.join(root, name)
    except OSError:
        pass
    return exact


def sessions(project):
    """Session files, newest first."""
    def mtime(f):
        try:
            return os.path.getmtime(f)
        except OSError:
            return 0
    return sorted(glob.glob(os.path.join(glob.escape(session_dir(project)), "*.jsonl")), key=mtime, reverse=True)


def stamp(msg):
    t = msg.get("completedAt") or msg.get("timestamp")
    return t / 1000 if isinstance(t, (int, float)) else 0


def records(path, want, size=1 << 20):
    """Parsed records whose line contains one of `want`, from the last `size` bytes (0: all)."""
    opener = None
    if os.name == "nt":  # omp may put a new file in this one's place, which Windows refuses it while a plain open() has it
        from autoteam.system import shared as opener
    with open(path, "rb", opener=opener) as f:
        end = f.seek(0, os.SEEK_END)
        start = max(0, end - size) if size else 0
        partial = False
        if start:
            # Start a little earlier to see whether the window begins mid-record. Dropping a
            # complete first line loses the record right at the boundary.
            f.seek(start - 1)
            partial = f.read(1) != b"\n"
        f.seek(start)
        data = f.read()
    lines = data.split(b"\n")
    if partial and lines:
        lines = lines[1:]
    for raw in lines:
        if any(w in raw for w in want):
            try:
                r = json.loads(raw)
            except ValueError:
                continue
            if isinstance(r, dict):
                yield r


def goal_of(recs):
    state = "none"
    for d in recs:
        if d.get("type") != "mode_change":
            continue
        data = d.get("data")
        goal = data.get("goal") if isinstance(data, dict) else None
        if not isinstance(goal, dict):
            goal = {}
        if d.get("mode") == "goal" and goal.get("status") == "active":
            state = "active"
        elif d.get("mode") == "goal_paused" or goal.get("status") == "paused":
            state = "paused"
        elif state != "none" or goal:
            state = "complete"
    return state


def goal_state(project, since=0.0):
    # The newest session that ever had a goal; one-shot runs (e.g. the planner) have none. A goal the
    # agent completed, dropped or left goal mode for counts as complete. Sessions last written
    # before `since` are left out: they belong to an earlier run in the same directory.
    for f in sessions(project):
        try:
            if since and os.path.getmtime(f) < since:
                continue
            for size in (1 << 20, 0):  # the state is nearly always near the end
                state = goal_of(records(f, (b'"mode_change"',), size))
                if state != "none":
                    return state
        except OSError:
            continue
    return "none"


def trailing_errors(msgs, since=0):
    """The failed calls since the last one that worked, oldest first, as (time, text)."""
    errs = []
    for m in msgs:
        if m.get("role") != "assistant":
            continue
        if m.get("stopReason") == "error":
            if stamp(m) >= since:
                errs.append((stamp(m), str(m.get("errorMessage") or "unknown error")))
        elif m.get("stopReason") != "aborted":
            errs = []
    return errs


def check(project, minutes, since):
    files = sessions(project)
    if not files:
        return "ok", ""
    goal = goal_state(project)
    if goal == "paused":
        return "paused", ""
    if goal != "active":
        return "ok", ""
    try:
        quiet = time.time() - os.path.getmtime(files[0])
        for size in (1 << 20, 0):  # one tool result can be larger than the first read
            msgs = [r["message"] for r in records(files[0], (b'"message"',), size)
                    if r.get("type") == "message" and isinstance(r.get("message"), dict)]
            if msgs:
                break
    except OSError:
        return "ok", ""
    if not msgs or msgs[-1].get("role") != "assistant" or msgs[-1].get("stopReason") == "toolUse":
        return "ok", ""
    errs = trailing_errors(msgs, since)
    wait = minutes * 60
    if errs:
        kind, text = classify(errs[-1][1]), brief(errs[-1][1])
        # Blocked once it has outlasted a nudge, so a provider that refuses keys for a minute isn't.
        if kind != "transient" and errs[-1][0] - errs[0][0] >= wait * 0.9:
            return "blocked", f"{kind}: {text}"
        wait = min(max(MAX_WAIT, wait), wait * 2 ** min(len(errs) - 1, 10))
        if quiet < wait:
            return "retrying", f"{kind}: {text}"
    return ("idle", "") if quiet >= wait else ("ok", "")


def main():
    if len(sys.argv) in (3, 4) and sys.argv[1] == "goal-state":
        print(goal_state(sys.argv[2], float(sys.argv[3]) if len(sys.argv) == 4 else 0.0))
    elif len(sys.argv) == 5 and sys.argv[1] == "check":
        print("\t".join(check(sys.argv[2], float(sys.argv[3]), float(sys.argv[4] or 0))))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
