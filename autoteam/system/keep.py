"""keep.py <team>: what the task of a team's autopilot runs on Windows (start_pilot). It runs the autopilot in a console without a window, ends it
when a stop says so, and keeps what its programs say of their own, as git's errors: Windows has no journal for that. If this is
killed, the autopilot ends too. Once one has ended, Task Scheduler starts the next within a minute."""
import ctypes
import os
import subprocess
import sys
import time
import traceback

MOST = 100_000  # bytes: a longer log begins anew at the autopilot's next start. One that fails each minute writes that much in some hours


def errors_log(name):
    """The log, opened to add to it. One that can't be opened or cut, as somebody has locked it, keeps no autopilot from running. With nothing of
    the package's, not even where its files are (roster.py's TEAM_HOME): that the package can't be imported has to be written here too."""
    path = f"{os.environ.get('AUTO_TEAM_HOME') or os.path.expanduser('~/.omp/auto-team')}/{name}/pilot-errors.log"
    try:
        if os.path.exists(path) and os.path.getsize(path) > MOST:
            os.truncate(path, 0)
        return open(path, "ab")
    except OSError:
        return open(os.devnull, "ab")


def keep(name):
    only_on_path()
    event = kernel.CreateEventW(None, True, False, pilot_event(name))
    error = ctypes.get_last_error()
    if error == 183:  # ALREADY_EXISTS: another one keeps it
        return
    if not event:  # no stop could end this autopilot
        with errors_log(name) as log:
            log.write(f"[{now()}] the autopilot cannot start: {ctypes.FormatError(error).strip()} (CreateEvent, error {error})\n".encode())
        return
    if schtasks("/query", "/tn", pilot_task(name), quiet=True):  # a stop has deleted the task before there was an event for it to set
        return
    with errors_log(name) as log:
        with Apart([*PROGRAM, "__pilot", name], stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW,
                   env=environment(**{WITHIN: name})) as pilot:
            kernel.WaitForMultipleObjects(2, (w.HANDLE * 2)(event, int(pilot.child._handle)), False, 0xFFFFFFFF)
            status = pilot.child.poll()
            if status is None:
                tell_to_end(pilot.child.pid)
                pilot.wait(80)  # systemd's 90 s are what a stop waits
            else:
                log.write(f"[{now()}] the autopilot has ended (status {status})\n".encode())


try:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from autoteam.board import now
    from autoteam.system.windows import PROGRAM, WITHIN, Apart, environment, kernel, only_on_path, pilot_event, pilot_task, schtasks, tell_to_end, w
    keep(sys.argv[1])
except Exception:  # pythonw shows nothing, and Task Scheduler keeps nothing of it: an update cut short, a Python that is too old
    with errors_log(sys.argv[1]) as log:
        log.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S%z')}] keep.py has failed, and no autopilot runs:\n{traceback.format_exc()}".encode("utf-8", "backslashreplace"))
    sys.exit(1)
