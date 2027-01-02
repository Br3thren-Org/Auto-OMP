"""Linux: locks, terminal sessions and processes."""
import contextlib
import fcntl
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROGRAM = [os.path.join(ROOT, "auto-team.sh")]  # how this program is started
TYPED = PROGRAM  # what agents and the operator are told to run
RUNNER = [os.path.join(ROOT, "auto-omp.sh")]  # what starts and stops one agent

PYTHON = PYTHON3 = "python3"  # what runs the team's scripts, and as the agents' commands name it
UTF8 = {}  # what a Python script needs in its environment to read and print UTF-8: nothing here, the locale says it
PAGE_CHECK = True  # whether team-render.py works here
KILL = "kill -9"  # what ends a process that heeds nothing
INSTALL_PYTHON = "install one there, or link one as ~/.local/bin/python3, where the agents look first"


def begin():
    """What a command needs first of all: nothing here."""


def unread(error):
    """Whether it says that nobody reads the program's output any more: here that ends it by a signal."""
    return False


def patiently(do, *args):
    """Replace, remove or read a file, whoever has it open."""
    return do(*args)


def mode_for_a_copy(f):
    """The mode that a copy of an open file is to have."""
    return os.fstat(f.fileno()).st_mode & 0o777


def emptied(directory):
    """Whether a directory that is still there has been removed: never here, where that takes it away whoever stands in it."""
    return False


@contextlib.contextmanager
def lock(path, waiting=""):
    """Hold the lock on a file, the one flock(1) takes: it ends with the process, however that ends. waiting is
    said if somebody else has it."""
    with open(path, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (fcntl.LOCK_NB if waiting else 0))
        except BlockingIOError:
            print(waiting, flush=True)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield f


def try_lock(path):
    """The open file that holds the lock for as long as it is open, or None if somebody else has the lock."""
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except BlockingIOError:
        f.close()
        return None


@contextlib.contextmanager
def lock_directory(path):
    """Hold the lock on a directory itself, which needs no file for it: yields whether it is ours, False if somebody else
    has it. What this program starts does not have it."""
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ours = True
        except BlockingIOError:
            ours = False
        yield ours
    finally:
        os.close(fd)


def lock_held(path):
    """Whether somebody holds the lock on a file or directory. Read from /proc/locks, so looking can't get in the way."""
    try:
        ino = os.stat(path).st_ino
        with open("/proc/locks") as f:
            return any(re.search(rf"FLOCK .*:{ino} ", l) for l in f if "->" not in l)
    except OSError:
        return False


ANSWER = 3  # seconds a tmux server has to answer: one that hangs must not hold up status or the view for good


def server_alive(server):
    """Whether a tmux server of that name listens: one connect, no process. It may have outlived its sessions (terminal_alive)."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(1)
        try:
            s.connect(os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server))
            return True
        except (TimeoutError, BlockingIOError):  # it hangs, and so many have asked it that it takes no more
            return True
        except OSError:
            return False


def terminal_alive(server, session):
    """Whether a tmux server of that name (tmux -L) has that session: an answer is not enough, as a server can outlive its last
    session, for days. Asked as auto-omp.sh and agent-budget.sh ask, for whom a longer name that begins so will do too: what
    is running for them, and refused as such, must be running here. A server that hangs holds nobody up for good, and counts as
    running: it has not said no, and its agent may still be at work."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(ANSWER)
        try:
            s.connect(os.path.join(os.environ.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", server))
        except (TimeoutError, BlockingIOError):  # it hangs, and so many have asked it that it takes no more
            return True
        except OSError:
            return False
    try:  # tmux hands its stdout to the server: one that hangs would keep ours open, and whoever reads it (| less) would never see its end
        return not subprocess.run(["tmux", "-L", server, "has-session", "-t", session], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=ANSWER).returncode
    except subprocess.TimeoutExpired:
        return True


def units(name):
    """A name in the units that auto-omp.sh counts when it makes a run's name of it: bytes, one letter each."""
    return name.encode("utf-8", "surrogateescape").decode("latin-1")


def runner_at_work(directory, runs, most=60):
    """Nothing to wait for before a team's agents are started: here systemd starts and stops a run, one after the other."""
    return ""


def environment(**more):
    """This program's environment and more, for a command."""
    return {**os.environ, **more}


def in_a_run():
    """Whether an agent is calling: each one runs in a tmux server of its own, which auto-omp.sh names after its run
    (run_name), and what it starts inherits that. The view's server has another name."""
    return "/auto-omp-" in os.environ.get("TMUX", "")


def process(pid):
    """A process as (its parent, its name), or None once it has gone."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="surrogateescape") as f:
            head, _, rest = f.read().rpartition(")")  # the name may hold a ")" itself
    except (FileNotFoundError, ProcessLookupError):
        return None
    return int(rest.split()[1]), head.partition("(")[2]


def arguments(pid):
    """A process's command line, [] once it has gone."""
    try:
        with open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read().split("\0")[:-1]
    except (FileNotFoundError, ProcessLookupError):
        return []


def hook_of():
    """The command line of the git whose hook this program is: the hook's shell has become it (exec)."""
    return arguments(os.getppid())


def working_directory(pid):
    """Where a process stands, "" if it has gone or is another user's."""
    with contextlib.suppress(OSError):
        return os.readlink(f"/proc/{pid}/cwd")
    return ""


def processes():
    """Every process, as {its number: (its parent, its name)}."""
    return {int(n): p for n in os.listdir("/proc") if n.isdigit() and (p := process(n))}


def ancestors(pid):
    """What started a process, and what started that: (its number, its name) of each, from the nearest on."""
    p = process(pid)
    while p and p[0] > 1:
        pid = p[0]
        if p := process(pid):
            yield pid, p[1]


def below(pid):
    """What a process has started, and what that has: (its name, its command line) of each."""
    every = processes()
    todo = [pid]
    for parent in todo:
        for child, (of, name) in every.items():
            if of == parent:
                todo.append(child)
                yield name, arguments(child)


def sessions_in(directory):
    """The omp sessions that work in a directory: not omp's helpers, which are called omp too."""
    every = processes()
    for pid, (parent, name) in every.items():
        if name == "omp" and every.get(parent, (0, ""))[1] != "omp" and working_directory(pid) == directory:
            yield pid


def tell_to_end(pid):
    """TERM, if the process is still there."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)


def end_later(pid, seconds):
    """Send TERM to a process after that time. What waits for it has a session of its own and no open streams:
    it must outlive this program and the agent's shell, and whoever reads their output must not wait for it."""
    subprocess.Popen(["sh", "-c", f"sleep {seconds}; kill -TERM {pid}"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


HEAVY_SLICE = "auto-team-heavy.slice"  # cap_heavy_commands writes it
ENDS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # what tells a program to end
HELD = "AUTO_TEAM_HELD"  # how run_holding tells T heavy which of its open files is the lock


def heeded():
    """Those that end this program. One that its caller has it ignore (nohup, a job in a script's background) stays
    ignored, here and in what it starts, as in a shell."""
    return [sig for sig in ENDS if signal.getsignal(sig) is not signal.SIG_IGN]


def ignore_ends():
    """From here on nothing tells this program to end, nor what it starts. A signal that has come already is dealt
    with first, by the handler there was."""
    for sig in ENDS:
        signal.signal(sig, signal.SIG_IGN)


def as_shell(status):
    """A status as a shell has it: 128 and the signal's number for a program that died of one."""
    return 128 - status if status < 0 else status


def run_through(argv):
    """Run a command and end as it ends: this program only stands between it and the caller. A TERM or HUP that
    reaches this program alone is passed on. An INT comes from a terminal, which sends it to the command as well,
    unless that has moved to a process group of its own (timeout does): then it is passed on too. The command gets
    the files the caller has open for it (<(...), 3>file, make's job slots), but not the lock of run_holding."""
    held = os.environ.pop(HELD, None)
    if held:
        os.set_inheritable(int(held), False)
    got, child = [], None

    def pass_on(sig, _):
        got.append(sig)
        with contextlib.suppress(OSError):  # it has gone, or is another user's (sudo)
            if child and (sig != signal.SIGINT or os.getpgid(child.pid) != os.getpgrp()):
                os.kill(child.pid, sig)
    for sig in heeded():
        signal.signal(sig, pass_on)
    child = subprocess.Popen(argv, close_fds=False)
    if got and got[-1] != signal.SIGINT:  # it came while the command was being started
        with contextlib.suppress(OSError):
            os.kill(child.pid, got[-1])
    status = as_shell(child.wait())
    # Ended by the signal this program had too: it ends the same way, so that a caller sees an interruption.
    if got and status == 128 + got[-1]:
        signal.signal(got[-1], signal.SIG_DFL)
        os.kill(os.getpid(), got[-1])
    return status


def run_holding(held, argv, env=None, **options):
    """Run a command that has the lock on the open file held as well, so that somebody who waits for the lock waits
    for the command too if this program is killed. It must be T heavy, which keeps that file to itself (HELD): a
    process that its own command leaves behind has no lock."""
    env = {**(env or os.environ), HELD: str(held.fileno())}
    # Not subprocess.run: that kills the command when this program is interrupted, and the lock would be free.
    return as_shell(subprocess.Popen(argv, pass_fds=(held.fileno(),), env=env, **options).wait())


@contextlib.contextmanager
def held_back():
    """What tells this program to end meanwhile is only noted, and does it at the end of this."""
    got, before = [], {sig: signal.getsignal(sig) for sig in heeded()}
    for sig in before:
        signal.signal(sig, lambda s, _: got.append(s))
    try:
        yield
    finally:
        for sig, handler in before.items():
            signal.signal(sig, handler)
        if got:
            signal.raise_signal(got[0])


def run_apart(argv, **options):
    """Run a command in a session of its own. If this program is told to end meanwhile (cleaning_up), all of that
    session is ended first. It has none of this program's locks: one that hangs, or leaves a process behind, holds
    up nobody."""
    child = None
    try:
        with held_back():  # a signal between the command's start and the end of the line would leave nobody who knows the command
            child = subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, **options)
        return as_shell(child.wait())
    except BaseException:
        ignore_ends()
        if child:
            end_session(child)
        raise


def output_of(argv, **options):
    """Run a command that has its own time limit, or needs none: (its status, what it printed). If this program is told
    to end meanwhile, the command is ended first: TERM, which timeout passes on to what it runs, and KILL if it is still
    there after 10 s. Not subprocess.run: that kills only timeout, and the command would go on without a limit."""
    child = None
    try:
        with held_back():  # as in run_apart
            child = subprocess.Popen(argv, stdout=subprocess.PIPE, **options)
        out = child.communicate()[0]
        return as_shell(child.returncode), out
    except BaseException:
        ignore_ends()
        if child:
            child.terminate()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                if os.getpgid(child.pid) == child.pid:  # timeout, which moves to a group of its own
                    os.killpg(child.pid, signal.SIGKILL)
                child.kill()
                child.wait()
        raise


def output_until_told(child):
    """What a program that has been started prints, once it has ended. What tells this program to end meanwhile does so at once, and
    the other goes on."""
    return child.communicate()[0]


def end_session(leader):
    """TERM to all of a session, then KILL to what is left of it after 10 s. By the session, not the process group:
    timeout, which T heavy runs, moves to a group of its own."""
    for sig in ("-TERM", "-KILL"):
        if subprocess.run(["pkill", sig, "-s", str(leader.pid)]).returncode:
            return  # nothing is left of it
        for _ in range(100):
            leader.poll()  # else it stays in the process list
            if subprocess.run(["pgrep", "-s", str(leader.pid)], stdout=subprocess.DEVNULL).returncode:
                return
            time.sleep(0.1)


def say_anyway(text):
    """Print a line that may be lost: if nobody reads what the program says any more (| head), that does not end it here,
    but at the next line it prints as usual."""
    sys.stdout.flush()
    before = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    with contextlib.suppress(OSError):
        os.write(sys.stdout.fileno(), f"{text}\n".encode("utf-8", "surrogateescape"))  # print would keep it and try again
    signal.signal(signal.SIGPIPE, before)


def outlive_readers():
    """From here on a pipe that nobody reads any more is an error to deal with, not the end of this program."""
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)


@contextlib.contextmanager
def cleaning_up(clean):
    """Run what follows, then clean(), however that ends. On INT, TERM and HUP too: the program then ends with 128 and
    the signal's number, as a shell does, and none of them cuts clean() short. And when nobody reads what the program
    says any more (| head), which else ends it on the spot."""
    told, pipe_ends = [], signal.getsignal(signal.SIGPIPE) is signal.SIG_DFL

    def end(sig, _):
        told.append(sig)
        if len(told) == 1:  # a second one has nothing to add
            raise SystemExit(128 + sig)
    for sig in heeded() + [signal.SIGPIPE] * pipe_ends:
        signal.signal(sig, end)
    try:
        try:
            yield
        finally:
            ignore_ends()
    finally:  # also if the first signal comes just now
        clean()
        if pipe_ends:
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)
            if signal.SIGPIPE in told:  # now it does: what is still to be written has no reader either
                signal.raise_signal(signal.SIGPIPE)


UNITS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd/user")


def systemctl(*args, quiet=False):
    """Ask the user's systemd. Returns its status."""
    return as_shell(subprocess.run(["systemctl", "--user", *args], stderr=subprocess.DEVNULL if quiet else None).returncode)


def write_unit(name, text, quiet=False):
    """Write a unit unless it says that already, and have systemd read it. Returns systemd's status, 0 if it wasn't asked."""
    path = f"{UNITS}/{name}"
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            if f.read() == text:
                return 0
    except FileNotFoundError:
        os.makedirs(UNITS, exist_ok=True)
    new = f"{path}.{os.getpid()}"  # another team may be starting at the same moment
    with open(new, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)
    os.replace(new, path)
    return systemctl("daemon-reload", quiet=quiet)


def cap_heavy_commands():
    """The slice every T heavy command runs in: together they get at most AUTO_TEAM_HEAVY_CPU percent of one core
    (default 70% of the machine) and a low CPU weight, so tests and builds can't starve the agents or the desktop
    however many threads each one starts."""
    most = os.environ.get("AUTO_TEAM_HEAVY_CPU") or cpus() * 70
    write_unit(HEAVY_SLICE, f"[Unit]\nDescription=Auto-OMP team: tests and builds (T heavy)\n\n[Slice]\nCPUQuota={most}%\nCPUWeight=40\nIOWeight=40\n", quiet=True)


PILOT_ERRORS = "the log of the autopilot's service"  # where systemd puts what the autopilot's programs say of their own


def pilot_unit(name):
    return f"auto-team-pilot@{name}.service"


def start_pilot(name, program):
    """Have a team's autopilot run from now on, also after a restart of the machine. One that is running already stays
    as it is. program: how a shell calls auto-team.sh. Returns systemd's status."""
    return write_pilot_unit(program) or systemctl("enable", "-q", "--now", pilot_unit(name))


def restart_pilot(name, program):
    """The same, but one that is running starts anew: an older one may not know what this program records for it."""
    return write_pilot_unit(program) or systemctl("enable", "-q", pilot_unit(name)) or systemctl("restart", pilot_unit(name))


def write_pilot_unit(program):
    return write_unit(pilot_unit(""), f"""\
[Unit]
Description=Auto-Team autopilot (%i)

[Service]
Type=simple
Restart=always
RestartSec=60
Environment=PATH=%h/.local/bin:%h/.bun/bin:/usr/local/bin:/usr/bin:/bin
ExecStart={program} __pilot %i

[Install]
WantedBy=default.target
""")


def stop_pilot(name):
    systemctl("disable", "-q", "--now", pilot_unit(name), quiet=True)


def pilot_state(name, quiet=False):
    """What systemd says of a team's autopilot, in a word: active, inactive, failed ... "" without an answer."""
    sys.stdout.flush()  # what was said before systemctl's error comes before it
    try:
        said = subprocess.run(["systemctl", "--user", "is-active", pilot_unit(name)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if quiet else None)
    except FileNotFoundError:  # a system without it still has teams to show
        return ""
    return said.stdout.decode().strip()


def tmux(server, *args, **options):
    """Have a tmux server do something, or say something: subprocess.run's answer, as text."""
    return subprocess.run(["tmux", "-L", server, *args], encoding="utf-8", errors="surrogateescape", **{"stdout": subprocess.PIPE, **options})


def become(argv):
    """End as another program, which takes this one's place: for one that has the terminal, perhaps for days."""
    sys.stdout.flush()
    sys.stderr.flush()
    os.execvp(argv[0], argv)


def end_terminal(server):
    """End a tmux server and all that runs in it."""
    subprocess.run(["tmux", "-L", server, "kill-server"], stderr=subprocess.DEVNULL)


def cpus():
    return len(os.sched_getaffinity(0))


def agents_path():
    """The PATH the agents' units run with. agent-budget.sh has it, for bash too."""
    with open(os.path.join(ROOT, "agent-budget.sh"), encoding="utf-8") as f:
        return re.search("^AGENT_PATH='(.*)'$", f.read(), re.M)[1].replace("%h", os.path.expanduser("~"))


def gently(argv):
    """A test or build command that gives way to the agents."""
    return ["nice", "-n", "10", *argv]


def heavy_command(run, argv):
    """A test or build command at nice 10, and in the slice that caps them all together when the user's systemd can
    be reached. Its scope is named after the agent's run, so that stopping the agent stops its tests too
    (auto-omp.sh __kill)."""
    argv = gently(argv)
    if os.path.isfile(f"{UNITS}/{HEAVY_SLICE}") and not subprocess.run(
            ["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        scope = f"auto-heavy:{run}:{os.getpid()}-{time.monotonic_ns() % 32768}"
        return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={HEAVY_SLICE}", f"--unit={scope}", "--", *argv]
    return argv


def limited(minutes, argv):
    """A command that is told to end after so many minutes, and made to 30 s later; 0 for no limit."""
    return ["timeout", "--kill-after=30", f"{minutes}m", *argv] if minutes else argv


def within(seconds, argv):
    """A command that is told to end after so many seconds; its status is then 124."""
    return ["timeout", str(seconds), *argv]


def timed_out(status):
    """Whether limited() ended a command: 124, or 137 for one that had to be made to end."""
    return status in (124, 137)


def shell(command):
    """What runs a roster's command line."""
    return ["bash", "-c", command]


# ---- the checks, the planner, and what agents are told ----
PLANNER = [os.path.join(ROOT, "auto-plan.sh")]  # how the planner is started
PLAN_TYPED, PLAN_NAME = PLANNER, "auto-plan.sh"  # what the operator types for it, and what it is called
FILE_MODES = True  # whether a script must be marked as one that may be run
OTHER_GATE = ""  # the line for a roster whose gate can't be started here: "", as only a landing or --gate finds that out
NO_WINDOW = {}  # what keeps git from asking for a password in a window: nothing here needs it


def login_hint(said):
    """What to do about a push that git says needs a login: nothing here that its own words don't say."""
    return ""


# The words of the agents' rule on the host (goals.py) that are this system's own.
AS_ADMIN = "sudo, su, pkexec or any other way to act as root"
NO_CHANGES = """\
setenforce or SELinux changes, no chmod/chown outside the repo, no packages, no system services or
  files under /etc or /usr"""
IN_THE_WAY = "podman, user namespaces, SELinux, permissions"
BE_ADMIN = "use sudo"


def which(name, path=None):
    """Where a program of that name is on this program's PATH, or on another, None if it isn't."""
    return shutil.which(name, path=path)


def opens_store(program):
    """Whether it is only the stand-in for a program that isn't installed: there is none here."""
    return False


def removable(path):
    """Take away what alone keeps a file from being removed. Whether to try again: never here, where that is its directory's matter."""
    return False


def as_agents(*without):
    """What runs a command as an agent's session would, whoever runs this: with the agents' PATH, and without the variables named."""
    return ["env", *(word for name in without for word in ("-u", name)), f"PATH={agents_path()}"]


def run_given(argv, text, **options):
    """run_apart for a command that takes a long text, here as its last argument."""
    return run_apart([*argv, text], **options)


# ---- the live view ----
AT = "view:="  # before a window's name: that window of the view and no other
TERMINAL = "#{client_tty}"  # a format: the terminal of a client, "" if it is the updater's
TILE_TITLE = " #[bold]#{pane_title}#[nobold] #[fg=#{?#{@col},#{@col},colour250}]#{@doing}#[default] "
OTHER_WINDOWS = {"next": "next-window", "prev": "previous-window"}  # the commands that go to them, where every window is one to go to
ASKS_RATES = "status-format["  # how an option begins that has @rate in it if the status bar shows the rates
SHOW_HELP = f"select-window -t {AT}overview ; send-keys -t {AT}overview ?"
AFTER_ERROR = ()  # a command that follows one that was refused
HINTS = 0  # panes of the grid that are no tile
HEARD = True  # whether tmux shows what its keys' programs print
OVERVIEW = "@overview"  # the option that keeps what starts the overview
FIRST = 0  # the overview's place among the windows
CURSES_RESIZES = True  # whether curses itself takes the terminal's new size
SLICE = float("inf")  # seconds after which a wait for tmux has to look whether this program is told to end: a signal needs no look
SILENT = "no-output,ignore-size"  # the flags of a client that only asks
WINDOWS_BY_CONTROL = True  # whether a control client can open a window with a program


def lacks_curses():
    """What to install before the overview can run."""
    return ""


def other_version():
    """What to say if the view was not tried with the tmux that is here: nothing, as it asks tmux for no more than tmux documents."""
    return ""


def has(window):
    """A format that is true if the view has that window."""
    return "#{W:#{?#{==:#{window_name},%s},1,}}" % window


def at_least(a, b):
    """A format that is true if the one number is not below the other."""
    return "#{e|>=:%s,%s}" % (a, b)


def area(name):
    """The style that makes a button of what follows."""
    return f"range=user|{name}"


def quoted(argv):
    """A command line for tmux, which gives it to a shell."""
    from ..texts import q  # that module needs this one
    return " ".join(map(q, argv))


def in_window(argv):
    """The words with which tmux starts a program in a window."""
    return [quoted(argv) + " "]


def mirror(server, session, name, own):
    """The same for a program that attaches to an agent's terminal again and again. The one in the agent's own window attaches without
    a say in its size."""
    return [f"while :; do env -u TMUX tmux -L {quoted([server])} attach{' -f ignore-size' if own else ''} -t {quoted([session])} 2>/dev/null || "
            f'{{ clear; echo "{name} is not running. Ctrl-a o: overview"; sleep 5; }}; done']


def start_behind(server, argv, tell):
    """Have the view's server start a program that has no window and ends by itself."""
    tell("run-shell", "-b", (quoted(argv) + " ").replace("#", "##") + " >/dev/null 2>&1")


def asks(us, action):
    """The words with which a key starts us (__ui) for an action."""
    return ["run-shell", f"{quoted(us)} {action}".replace("#", "##")]


def remembered(server, us):
    """The words that keep in the view what its hooks start."""
    return ["set", "-g", "@layout", f"{quoted(us)} layout"]


def finish_view(server, us, tell):
    """What the view does on a click, and when it shows another window or gets another size."""
    from ..gitrepo import Stop
    # Click a tile in the grid: enlarge it. Anywhere else the click goes to the program in the pane.
    tell("bind", "-n", "MouseDown1Pane", "if", "-F", "#{||:#{==:#{window_panes},1},#{||:#{window_zoomed_flag},#{!=:#{window_name},grid}}}",
         "select-pane -t = ; send-keys -M", "select-pane -t = ; resize-pane -Z")
    # A press within 0.3 s of the last one is not a MouseDown to tmux but a SecondClick, and the one after that a
    # TripleClick, wherever they land: unbound, every other quick click was lost.
    for press in "MouseDown1Status", "SecondClick1Status", "TripleClick1Status":
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(f"bind -n {press} {{\n{click(quoted(us))}}}\n")
            f.flush()
            r = tmux(server, "source-file", f.name, stderr=subprocess.STDOUT)
        # A tmux that doesn't know the later presses by these names still gets the first.
        if r.returncode and press == "MouseDown1Status":
            raise Stop(f"tmux did not take the view's buttons: {r.stdout.partition(chr(10))[0]}")
    # The grid's agent buttons need more status rows. A window change sets the rows at once, as fit last laid them out
    # (@grid_rows), so nothing moves afterwards and no other window starts us. The grid then has its tiles evened for the
    # terminal as it is now, as a resize or an attach does.
    tell("set-hook", "-g", "session-window-changed",
         "if -F '#{==:#{window_name},grid}' 'set -gF status \"#{?@grid_rows,#{@grid_rows},on}\" ; run-shell \"#{@layout}\"' 'set -g status on'")
    for hook in "client-resized", "client-attached":
        tell("set-hook", "-g", hook, 'run-shell "#{@layout}"')


def click(me):
    """What a click on a button does. As with the keys, what needs nothing built is tmux's own work: the overview, the help,
    closing, the grid when it is open, and an agent on the grid's page (its tile is pane <agent> - @first). Starting us for
    those held every click up. tmux reads the binding from a file, because only there can its commands nest, and they must:
    the button under the pointer is looked up when a command runs, and by then an earlier one may have redrawn the bar. So
    one button is settled on before anything is done."""
    at = "#{mouse_status_range}"
    agent = "#{s/^p//:mouse_status_range}"
    tile = "#{e|-:%s,#{@first}}" % agent
    command = f"{me} click".replace("#", "##") + f' "{at}" "#{{client_name}}"'
    us = "run-shell '" + command.replace("'", "'\"'\"'") + "'"
    return f"""\
  if -F '#{{==:{at},overview}}' {{ if -F '{has("overview")}' {{ select-window -t view:=overview }} {{ {us} }} }} {{
  if -F '#{{==:{at},help}}' {{ if -F '{has("overview")}' {{ select-window -t view:=overview ; send-keys -t view:=overview ? }} {{ {us} }} }} {{
  if -F '#{{==:{at},close}}' {{ detach-client }} {{
  if -F '#{{==:{at},grid}}' {{
    if -F '#{{==:#{{window_name}}#{{window_zoomed_flag}},grid1}}' {{ resize-pane -Z -t view:=grid ; run-shell "#{{@layout}}" }} {{
      if -F '{has("grid")}' {{ select-window -t view:=grid }} {{ {us} }}
    }}
  }} {{
  if -F '#{{m/r:^p[0-9]+$,{at}}}' {{
    if -F '#{{&&:#{{==:#{{window_name}},grid}},#{{&&:#{{e|>=:{tile},0}},#{{e|<:{tile},#{{window_panes}}}}}}}}' {{
      set -gF @grid_anchor '{agent}' ; run-shell -C 'select-pane -t view:=grid.{tile}' ; if -F '#{{!=:#{{window_zoomed_flag}},1}}' {{ resize-pane -Z }}
    }} {{ {us} }}
  }} {{
  if -F '#{{m/r:^(more|less|prev|next)$,{at}}}' {{ {us} }}
  }} }} }} }} }}
"""


def spot(window, agent):
    """Where a new window for an agent goes: behind the others. When one ends, tmux goes back to the one before it, whatever its place."""
    return "view:"


def ready_for_grid(ask, tell, agents):
    """What the grid needs besides its window: nothing here."""


def tiles_there():
    """The words that ask which tiles the grid has now, if it is there."""
    return "show", "-wqv", "-t", AT + "grid", "@tiles"


def one_more_tile(window, tile, name, program):
    """The words that put a tile behind the others of a grid that is being built."""
    return ["split-window", "-t", window, *program, ";", "select-pane", "-T", name]


def tiles_done(window, tiles):
    """The words that follow the last tile of a grid."""
    return ["select-pane", "-t", window + ".0"]


def laid(width, height):
    """What follows the command that lays the grid out for that size."""
    return ""


FINISHED = "@agents"  # the option that says for which agents a view is there


def building(path):
    """Whether somebody else may have built the view just now. They would need the same few milliseconds."""
    return contextlib.nullcontext(False)


def alone(path):
    """Whether this is the view's only updater: whoever starts one ends those before it."""
    return contextlib.nullcontext(True)


def needs_terminal():
    """Refuse to show a terminal where there is none: tmux does that itself."""


def enter(server, session):
    """End as tmux, showing that session in this terminal."""
    os.environ.pop("TMUX", None)
    become(["tmux", "-L", server, "attach", "-t", session])


def show_run(directory, run, recorded, again):
    """End as what shows a run's terminal, which says so if it is not up."""
    become([*RUNNER, "attach", directory])


def mux(server):
    """How a tmux server is asked."""
    return ["tmux", "-L", server]


def session_name(run):
    """The session of a run's terminal."""
    return run


def control_client(server):
    """A process through whose input and output a tmux server takes commands and says what happens in it."""
    return subprocess.Popen([*mux(server), "-C", "attach-session", "-t", "view"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)


def escaped(text):
    """A text for the double quotes of a tmux command line."""
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")


IGNORES_SIZE = True  # whether a client can be one that has no say in its session's size
TILES_BEHIND = True  # whether a tile can be told something while another window is in front
LOST = 0  # connections to the view that may fail in a row before its updater ends, here without limit: a socket is nobody else's


def to_tile(*command):
    """The same command, if it does nothing but what it says to a tile of the grid."""
    return command


def is_button(window):
    """Whether a window of that name is a button: here none is."""
    return False


def tile_says(tile, name, text, colour):
    """The commands that put an agent's state into its tile's title."""
    return ("set", "-p", "-t", tile, "@doing", text), ("set", "-p", "-t", tile, "@col", colour)


# ---- what is printed once ----
NAMED = ["auto-team.sh"]  # what the team's problem line calls this program: its own name is enough


def shared(path, flags):
    """open()'s opener for reading a file that others remove meanwhile: nothing here keeps them from it."""
    return os.open(path, flags)


def appending(path, flags):
    """open()'s opener for adding to a file that others add to as well: what its own does, as Linux finds the end as it writes."""
    return os.open(path, flags, 0o666)


def clear_screen():
    print("\033[H\033[2J", end="", flush=True)


def help_text(text):
    """help.txt as it holds here: it is written for this system."""
    return text
