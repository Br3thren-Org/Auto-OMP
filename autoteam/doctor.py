"""What has to hold before a team starts: one line per check, "ok", "warn" or "FAIL", with what was checked and, when it
isn't ok, how to fix it."""
import contextlib
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile

from .board import clear, drop, read, write
from .gates import leaving_nothing, render_check, split
from .gitrepo import Stop, backlog_ref, git, here, push_error, without_login
from .roster import SPACE, TEAM_HOME, Roster, Team, check_roster, has_make_test, is_generated, load_team, repo_root, team_file
from .system import (FILE_MODES, INSTALL_PYTHON, NO_WINDOW, OTHER_GATE, PAGE_CHECK, PYTHON, PYTHON3, ROOT, UTF8, agents_path, as_agents, cleaning_up, environment, gently,
                     held_back, limited, opens_store, output_of, run_apart, shell, timed_out, which, within)
from .texts import SELF, q

USAGE = "doctor <repo> [@roster-file] [--gate | --handoff]"


class Report:
    """What the checks say."""

    def __init__(self, show):
        self.show = show  # print each line at once
        self.fails, self.lines = 0, []
        self.made = []  # what the checks made in the temporary directory, the gate's worktree first: whoever runs them takes it away

    def _add(self, line):
        self.lines.append(line)
        if self.show:
            print(line)

    def say(self, level, text):
        self._add(f"{level:<4}  {text}")
        self.fails += level == "FAIL"

    def show_last(self, text):
        for line in text.split("\n")[-5:]:
            self._add("      " + line)


def doctor(repo, *args):
    top, roster, mode = repo_root(repo), "", "none"
    for a in args:
        if a == "--gate":
            mode = "gate" if mode == "none" else mode  # --handoff runs the gate too
        elif a == "--handoff":
            mode = "handoff"
        elif a.startswith("@"):
            roster = a[1:]
            check_roster(roster)
        else:
            raise Stop(f"usage: {SELF} {USAGE}")
    if not roster and os.path.isfile(team_file(top)):
        go(top)
        roster = load_team(top).roster.path
    report = Report(show=True)

    def tidy():
        os.chdir(top)
        if report.made:
            git("worktree", "remove", "--force", report.made[0])
        for line in [line for d in report.made for line in clear(d)]:
            print(line, file=sys.stderr)
    with cleaning_up(tidy):
        checks(top, roster, mode, report)
    return int(report.fails > 0)


def go(directory):
    os.chdir(directory)
    os.environ["PWD"] = directory  # as a shell's cd does: the project's commands may look there


def checks(repo, roster, mode, report):
    """All checks, for the roster file or without one (""). mode: "none", "gate" (the fast gate and the page check run
    too) or "handoff" (and the handoff's checks). It goes to the top of the repository and stays there."""
    roster = roster and os.path.realpath(roster)  # it may be relative to where the command was run
    go(repo)
    if mode == "handoff":
        check_tree(report)
    r = Roster(roster or os.devnull)
    if not roster:
        report.say("warn", "roster: none given and no team is recorded for this repo, so lanes and @needs were not checked (pass @roster-file)")
    ref = backlog_ref()
    if mode == "handoff":
        check_cycle(repo, ref, report)
    stack = check_backlog(ref, r, mode == "handoff", report)
    check_python(report)
    check_push(report)
    if stack:
        check_docker(stack, report)
    if not roster:  # the team that comes may well be one from a number of coders
        check_gate(r, report)
    else:
        for tool in split(r.value("needs").split("#")[0]):
            if which(tool):
                report.say("ok", f"tools: {tool} is on PATH")
            else:
                report.say("FAIL", f"tools: '{tool}' (@needs in the roster) is not on PATH; install it before the start, or every agent that misses it installs its own")
        check_gate(r, report)
        if r.value("render") and not PAGE_CHECK:
            report.say("FAIL", "page check: there is none on this system, so nothing would ever land; take the @render lines out of the roster")
        elif r.value("render"):
            check_render(r, report)
        if r.value("protect"):
            check_protect(r, report)
        check_habits(repo, r, report)
    if mode != "none":
        run_gates(repo, r, mode, report)


def printed(argv, **options):
    """Run a short command (output_of): (its status, what it printed)."""
    status, out = output_of(argv, **options)
    return status, out.decode("utf-8", "surrogateescape").replace(os.linesep, "\n").rstrip("\n")


def printed_apart(argv, **options):
    """Run a command that has to go when this program is told to end (run_apart): (its status, what it printed). Its output
    goes to a file and not through a pipe, which a process it leaves behind would hold open."""
    with tempfile.TemporaryFile() as f:
        status = run_apart(argv, stdout=f, stderr=f, **options)
        f.seek(0)
        return status, f.read().decode("utf-8", "surrogateescape").replace(os.linesep, "\n").rstrip("\n")


def check_tree(report):
    """The team starts from main as it is committed: what is only in the checkout would be left behind."""
    branch = git("symbolic-ref", "--short", "-q", "HEAD", errors=None).stdout.rstrip("\n")
    dirty = git("status", "--porcelain", errors=None).stdout.rstrip("\n")
    if not branch:
        report.say("FAIL", "tree: the main checkout is on no branch (a detached HEAD); the team starts from main, so commit there and switch back (git switch main)")
    elif branch != "main":
        report.say("FAIL", f"tree: the main checkout is on branch {branch}; the team starts from main, so commit there and switch back (git switch main)")
    elif dirty:
        lines = dirty.split("\n")
        more = " and more" if len(lines) > 5 else ""
        report.say("FAIL", "tree: uncommitted or untracked files in the main checkout; commit them, remove them or name them in .gitignore: "
                           f"{' '.join(l[3:] for l in lines[:5])}{more}")
    else:
        report.say("ok", "tree: the main checkout is on main with nothing uncommitted")


def check_cycle(repo, ref, report):
    """A handoff is for one cycle ('architect' records which it told the agent to write): an older cycle still open on
    main must not pass for work that was never written."""
    want = read(f"{TEAM_HOME}/{os.path.basename(repo)}/handoff-cycle").rstrip("\n")
    if not want:
        return
    have = ref.removeprefix("main:docs/goals/cycle-").partition("/")[0]
    if have == want:
        report.say("ok", f"cycle: the newest backlog on main is that of cycle {want}, the one that was to be written")
    else:
        newest = f" (the newest backlog there is that of cycle {have})" if have else ""
        report.say("FAIL", f"cycle: cycle {want} was to be written, and the newest docs/goals/cycle-N on main is not docs/goals/cycle-{want} with a "
                           f"BACKLOG.md{newest}; commit GOAL.md and BACKLOG.md in docs/goals/cycle-{want} on main, with ids from c{want}-001, and "
                           "leave no later cycle-N directory there")


def goal_size(ref):
    """The size of the GOAL.md beside a backlog, or -1 if there is none."""
    return int(git("cat-file", "-s", ref.removesuffix("BACKLOG.md") + "GOAL.md").stdout or -1)


def backlog_tool(verb, file, name, size, strict, roster):
    """Have team-backlog.py look at an open backlog: (whether it passes, its lines). In a process of its own: if that stops
    on the file, it is a finding and not the end of this program."""
    r = subprocess.run([PYTHON, "-B", posixpath.join(ROOT, "team-backlog.py"), verb, name, str(size), str(int(strict)),
                        *(f"{a.name}:{a.kind}:{a.lanes}" for a in roster.agents)], stdin=file, stdout=subprocess.PIPE, env=environment(**UTF8))
    return not r.returncode, r.stdout.decode("utf-8", "surrogateescape").replace(os.linesep, "\n").split("\n")[:-1]


@contextlib.contextmanager
def committed(ref):
    """A file from git, open. Not through a pipe: a program that ends before it has read it all would end this one."""
    with tempfile.TemporaryFile() as f:
        f.write(git("show", ref, errors=None).stdout.encode("utf-8", "surrogateescape"))
        f.seek(0)
        yield f


def lint_main(roster):
    """What a plain doctor fails in main's newest backlog, no more and no less: (whether it passes, the lines)."""
    ref = backlog_ref()
    if not ref:
        return False, ["FAIL backlog: no docs/goals/cycle-N/BACKLOG.md on main; commit the cycle's BACKLOG.md there"]
    size = goal_size(ref)
    with committed(ref) as f:
        return backlog_tool("lint", f, ref.removeprefix("main:"), size if size >= 0 else -2, False, roster)


def check_backlog(ref, roster, strict, report):
    """Returns how many open items need the live stack."""
    if not ref:
        report.say("FAIL", "backlog: no docs/goals/cycle-N/BACKLOG.md on main, so the agents would have nothing to claim; write one with lines like "
                           "'- [ ] c1-001 (area, M, P0): Title — acceptance' and commit it on main")
        return 0
    # A start may get its goal as text, so a backlog without a GOAL.md is not held against it here (-2), and neither is a
    # line in another form than the planner's that the team reads all the same (strict 0). A handoff is held to both: the
    # team it starts gets the GOAL.md, and nobody reads the backlog first.
    size, name = goal_size(ref), ref.removeprefix("main:")
    if size < 0 and not strict:
        size = -2
    with committed(ref) as f:
        lines = backlog_tool("doctor", f, name, size, strict, roster)[1]
    stack, seen = 0, set()
    for line in lines:
        level, _, text = line.partition(" ")
        if level == "stack":
            stack = int(text)
        else:
            report.say(level, text)
            seen.add(text.partition(":")[0])
    # No verdict means the helper stopped on the file, and silence must not read as a pass. The same for the lines'
    # format, which it always gives a line about: it is what a handoff rests on.
    if "backlog" not in seen:
        report.say("FAIL", f"backlog: could not be read: {name} on main must be UTF-8 text with '- [ ] <id> (<area>, <size>, <priority>): <title>' lines "
                           "(the error is above)")
    elif "backlog format" not in seen:
        report.say("FAIL", f"backlog format: the check of {name} did not finish, so nothing says the team can read every line of it; the error is above "
                           f"(in a terminal, or in the log of whoever ran this), and it is one of team-backlog.py or of {PYTHON3} on this machine rather "
                           "than a line to fix: put that right and run this again")
    return stack


def check_python(report):
    """The Python that the agents' team commands run with (autoteam/): the one on their PATH, not the caller's."""
    path = agents_path()
    fix = f"the team's commands need 3.10 or later; {INSTALL_PYTHON}"
    own = which(PYTHON3, path)
    if not own:
        report.say("FAIL", f"python: there is no {PYTHON3} on the agents' PATH ({path}), and {fix}")
        return
    own = own.replace(os.sep, "/")
    # Through a shell, which has a status for a python3 that cannot be started at all.
    status, version = printed([*as_agents(), *shell('exec "$0" -c "$1"'), own,
                               'import sys; print("%d.%d.%d" % tuple(sys.version_info[:3])); sys.exit(sys.version_info < (3, 10))'], stderr=subprocess.DEVNULL)
    if not status:
        report.say("ok", f"python: the agents' {PYTHON3} is {version} ({own})")
    elif version:
        report.say("FAIL", f"python: the agents' {PYTHON3} ({own}) is {version}, and {fix}")
    else:
        report.say("FAIL", f"python: the agents' {PYTHON3} ({own}) does not run (status {status}), and {fix}")


def check_push(report):
    """A dry run asks origin whether it would take main, without sending anything. The repo's pre-push hook is left out:
    it is the project's own check and may take longer than the limit."""
    r = git("remote", "get-url", "--push", "origin")
    if r.returncode:
        report.say("warn", "push: no remote 'origin', so what the team lands stays on this machine (git remote add origin <url>)")
        return
    url = r.stdout.rstrip("\n")
    status, out = printed(within(30, ["git", "push", "--dry-run", "--no-verify", "origin", "main"]),
                          stderr=subprocess.STDOUT, env=environment(GIT_TERMINAL_PROMPT="0", **NO_WINDOW))
    if not status:
        report.say("ok", f"push: 'git push --dry-run origin main' works ({without_login(url)})")
    else:
        why = "no answer from origin within 30 s" if status == 124 else push_error(out) or f"git ended with status {status}"
        report.say("FAIL", f"push: 'git push --dry-run origin main' failed: {why}; fix the remote or its credentials, or nothing the team lands leaves this machine")
    # GitHub refuses a push that adds or changes a workflow file unless the token has the workflow scope, which a dry
    # run doesn't show: from that commit on, every push of main is rejected.
    if (re.match(r"https://([^/@]*@)?github\.com/", url) and git("ls-tree", "--name-only", "main", ".github/workflows/").stdout
            and re.search(r"gh(\.exe)?'? auth git-credential", git("config", "--get-urlmatch", "credential.helper", url).stdout)):
        check_scope(report)


def check_scope(report):
    if not which("gh"):
        report.say("warn", "workflow scope: main has workflow files and git pushes with gh's token, but gh is not on PATH, so the token's scopes were not checked")
        return
    out = printed(within(15, ["gh", "auth", "status", "--hostname", "github.com"]), stderr=subprocess.STDOUT)[1]
    scopes = next((l for l in out.split("\n") if "Token scopes:" in l), "")
    if not scopes:
        report.say("warn", "workflow scope: 'gh auth status' shows no token scopes (not logged in, or a token without scopes), so they were not checked")
    elif "workflow" in scopes:
        report.say("ok", "workflow scope: gh's token may push main's workflow files")
    else:
        report.say("FAIL", "workflow scope: main has files under .github/workflows/ and gh's token lacks the 'workflow' scope, so GitHub rejects every "
                           "push that carries a change to them; run: gh auth refresh -s workflow")


def check_docker(stack, report):
    status, out = printed(within(10, ["docker", "info"]), stderr=subprocess.STDOUT)
    if not status:
        report.say("ok", f"docker: 'docker info' works (open [stack] items: {stack})")
    else:
        last = next((l for l in reversed(out.split("\n")) if l.strip(SPACE)), "no answer within 10 s")
        report.say("FAIL", f"docker: open items tagged [stack]: {stack}, and 'docker info' failed: {last}; start Docker, or give this user access to it")


def check_paths(check, setting, otherwise, roster, report):
    """The paths of a roster line, each as git takes it at a landing: FAIL for one it refuses, warn for one that names no
    file on main. otherwise: what a path that git refuses does. Returns whether it said nothing. (git diff and not git
    ls-tree, which reads no patterns; from the empty tree, so that every file on main is a change.)"""
    none, paths, quiet = empty_tree(), split(roster.value(setting)), True
    for i, path in enumerate(paths):
        if path.startswith("#"):
            report.say("warn", f"{check}: '{' '.join(paths[i:])}' on the roster's @{setting} line is read as paths: a # starts no comment there; take it out")
            return False
        if path.startswith("/") or os.path.isabs(path):
            # git takes the full path of a file in the checkout it runs in, but the agents have checkouts of their own.
            status, why = 128, "it starts at the root of this machine"
        else:
            r = git("diff", "--quiet", none, "main", "--", path, errors=subprocess.STDOUT)
            status, why = r.returncode, push_error(r.stdout)
        if status > 1:
            report.say("FAIL", f"{check}: git does not take '{path}' on the roster's @{setting} line ({why}), so {otherwise}; write each path from the top "
                               "of the repository, like docs/design/")
        elif not status:
            report.say("warn", f"{check}: '{path}' on the roster's @{setting} line matches no file on main; correct it, unless its files are still to come "
                               "(a first approved picture)")
        quiet = quiet and status == 1
    return quiet


def empty_tree():
    return git("hash-object", "-t", "tree", os.devnull).stdout.rstrip("\n")


def as_landings():
    """What runs a command as the team's landings run the page check, whoever runs this: with the agents' PATH, and
    without an AUTO_TEAM_CHROME that only the caller's shell has."""
    return as_agents("AUTO_TEAM_CHROME")


def found(sets, word, runner=()):
    """Where a shell with those settings finds a program, or ""."""
    r = subprocess.run([*runner, *shell(sets + 'type -P -- "$0"'), word], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    program = r.stdout.decode("utf-8", "surrogateescape").rstrip("\n")
    return "" if r.returncode or opens_store(program) else program


def ask_browser(sets, runner=()):
    """Ask team-render.py which browser it draws with, as the @render command would run: its status, and the browser's
    path and version, or why there is none. sets: the settings before the command."""
    status, said = printed_apart([*runner, *shell(sets + 'python3 -B "$0" browser'), posixpath.join(ROOT, "team-render.py")])
    if status > 128:
        said = f"team-render.py was ended by signal {status - 128} before it could say (out of memory, most likely)"
    return status, said


SETTING = re.compile(rf"""[A-Za-z_][A-Za-z0-9_]*=([^{SPACE}"']|"[^"]*"|'[^']*')*[{SPACE}]+""")


def begins(command):
    """What stands before a roster's command, its environment (AUTO_TEAM_CHROME=/opt/chromium python3 ...), and its first word."""
    rest = command
    while m := SETTING.match(rest):
        rest = rest[m.end():]
    return command[:len(command) - len(rest)], split(rest)[0]


def check_gate(roster, report):
    """Where there is no `make`, a gate that cannot start is the usual one, and nothing would ever land. So its first program is looked
    for before the start, and the `make` that agents are told to use if the gate has a `make test` anywhere."""
    if not OTHER_GATE:
        return
    gate = roster.value("fast-gate", "make test")
    sets, word = begins(gate)
    why, mine = cannot_start(sets, word, "fast-gate")
    if not why and has_make_test(gate):
        why, mine = cannot_start(sets, "make", "fast-gate")
    if why:
        report.say("FAIL", f"gate: {no_gate(roster, why)}")
    if mine:
        report.say("warn", f"gate: {mine}")


def no_gate(roster, why):
    """What to do about a gate that cannot start."""
    if is_generated(roster.path) and not roster.value("fast-gate"):
        lines = "".join(f"\n      {line}" for line in [*read(roster.path).split("\n")[1:-1], OTHER_GATE])
        return ("a team from a number of coders has the gate 'make test', and there is no make on the agents' PATH, so nothing would ever land. Save these "
                f"lines as a file, with the command that runs this project's tests in the last one, and give \"@<file>\" instead of the number:{lines}")
    without = "" if roster.value("fast-gate") else " (what a roster without a @fast-gate line has)"
    return (f"cannot start: {why}. The roster's gate is '{roster.value('fast-gate', 'make test')}'{without}, and nothing would ever land. Write the line that runs this "
            f"project's tests into the roster, for example: {OTHER_GATE}")


def lacks_make(roster):
    """What is wrong with a gate that needs `make` where there is none, "" if nothing is. An architect can write the script that a gate
    names, but not this."""
    gate = roster.value("fast-gate", "make test")
    sets, word = begins(gate)
    if not OTHER_GATE or word != "make" and not has_make_test(gate):
        return ""
    why = cannot_start(sets, "make", "fast-gate")[0]
    return why and no_gate(roster, why)


def check_render(roster, report):
    """The roster's @render command as far as it can be told without running it, and its @render-paths. It is looked at as
    the team's landings run it (as_landings). What only the caller's shell has gets a line of its own."""
    command = roster.value("render")
    draws = ""
    sets, word = begins(command)
    # What is wrong comes before the command: a handoff that gives up on this line shows only its start.
    why, mine = cannot_start(sets, word, "render")
    if why:
        why = f"cannot start: {why}"
    elif "team-render.py" in command:
        chrome = os.environ.get("AUTO_TEAM_CHROME", "")
        status, said = ask_browser(sets, as_landings())
        if status:
            why = f"no browser to draw with: {said.removeprefix('team-render: ')}"
        else:
            draws = f", and draws with {said}"
        if "AUTO_TEAM_CHROME=" in sets:
            pass
        elif not status:
            if chrome:
                mine = (f"your shell's AUTO_TEAM_CHROME ({chrome}) is not used by the team's check, which draws with {said}; to have it used, begin the "
                        f"@render line with AUTO_TEAM_CHROME={q(chrome)}")
        elif chrome or os.environ.get("PATH") != agents_path():
            status, said = ask_browser(sets)
            if not status:
                mine = (f"only your shell finds a browser that starts ({said}): the agents have neither its PATH nor its AUTO_TEAM_CHROME; begin the "
                        f"@render line with AUTO_TEAM_CHROME={q(said.rpartition(' ')[0])}")
    if why:
        report.say("FAIL", f"render: {why.removesuffix('.')}. The roster's @render command is '{command}'")
    if mine:
        report.say("warn", f"render: {mine}")
    if check_paths("render", "render-paths", "the page check runs at every landing, whatever it changes", roster, report) and not why:
        report.say("ok", f"render: '{command}' runs at every landing{that_changes(roster)}{draws}")


def that_changes(roster):
    paths = roster.value("render-paths")
    return f" that changes {paths}" if paths else ""


def cannot_start(sets, word, setting):
    """Why the agents cannot start the program word of the roster's command for that setting, and what only the caller's
    shell has of it. sets: the settings before it."""
    if not re.fullmatch("[A-Za-z0-9_@%+.,:/-]+", word):
        return "", ""  # quotes, a variable, a group: what the shell makes of it shows only when it runs (--gate)
    absolute = word.startswith("/") or os.path.isabs(word)
    if "/" in word and not absolute:
        on_main = git("ls-tree", "main", "--", word.removeprefix("./")).stdout
        if on_main.startswith(("100755 ", "120000 ") if FILE_MODES else "100"):
            return "", ""
        if on_main.startswith("120000 "):
            return f"{word} is a link on main, which a checkout here has as a file with the other's name in it; name the file it leads to", ""
        if on_main.startswith("100644 "):
            return (f"{word} is on main but may not be run; name what runs it first (bash {word}), or make it executable "
                    f"(git update-index --chmod=+x {word}) and commit that"), ""
        if setting == "fast-gate" and not git("check-ignore", "-q", "--", word).returncode:
            return "", ""  # .venv/Scripts/python: what git ignores stays in the checkouts that landings use, and only they know it
        return f"main has no file {word}; commit it there, or correct the line", ""
    kind = subprocess.run([*shell('type -t -- "$0"'), word], stdout=subprocess.PIPE).stdout.strip()
    if kind in (b"builtin", b"keyword") or found(sets, word, as_landings()):
        return "", ""
    fix = "; install it, or correct the line"
    if absolute:
        return f"there is no program {word}{fix}", ""
    path, own, mine = agents_path(), found(sets, word), ""
    if own:
        mine = (f"your shell finds {word} at {own}, on a PATH the agents do not have; install it where they look, or give its directory in the line "
                f"(@{setting} PATH={own.rpartition('/')[0]}:$PATH {word} ...)")
    return f"there is no program {word} on the agents' PATH ({path}){' with the settings before it' if sets else ''}{fix}", mine


def check_protect(roster, report):
    """The roster's @protect paths."""
    paths = roster.value("protect")
    if check_paths("protect", "protect", "no T submit, no T reviewed and no landing of the team goes through", roster, report):
        n = git("diff", "--name-only", "--no-renames", empty_tree(), "main", "--", *split(paths), errors=None).stdout.count("\n")
        report.say("ok", f"protect: only you change {paths} ({n} file{'s' * (n != 1)} on main)")


def check_habits(repo, roster, report):
    """The roster's @remind and @lookups."""
    habits = roster.habits(repo)
    if habits.why:
        report.say("FAIL", f"habits: {habits.why}")
        return
    if habits.card:
        what = "the general card" if habits.card == "general" else habits.card
        report.say("ok", f"reminder: {what} ends every agent's goal and comes back every {habits.every} tool results")
    elif roster.value("remind-every"):
        report.say("warn", "reminder: @remind-every does nothing without an @remind line")
    if habits.lookups:
        report.say("ok", "lookups: cat, grep, find and the like are refused in bash in favour of omp's read, grep and glob")


def run_gates(repo, roster, mode, report):
    """Run the fast gate on main, then the page check, and for a handoff the project's own check. They run in a worktree
    of their own: the main checkout may be mid-edit, and the gate must see what main has."""
    limit, kept_in = roster.number("gate-timeout", 15, 1), f"{TEAM_HOME}/{os.path.basename(repo)}"
    # A handoff starts a team nobody watches, so its commands get the PATH the agents' units run with, whoever runs this:
    # a gate that passes only from a login shell fails for the team. (The page check has that PATH in either mode: it is
    # what ends the team's alert.) All they print is kept, for whoever has to fix what they fail.
    handoff, runner, on_main, kept = mode == "handoff", [], "on main", ""
    if handoff:
        runner, on_main = as_agents(), f"on main with the agents' PATH ({agents_path()})"
        kept = f" All it printed is in {kept_in}/handoff-gate.log."
        os.makedirs(kept_in, exist_ok=True)
        for name in ("gate", "render", "check"):
            drop(f"{kept_in}/handoff-{name}.log")
    with held_back():
        report.made.append(tempfile.mkdtemp())
    tree = report.made[0]

    def run(check, command, advice):
        """Run a command there and report on it: (whether it passed, what it printed)."""
        go(tree)
        status, out = printed_apart(limited(limit, gently([*runner, *shell(command)])))
        go(repo)
        if not status:
            report.say("ok", f"{check}: '{command}' passes on main")
        else:
            why = f"ran longer than {limit} minutes" if timed_out(status) else "failed"
            report.say("FAIL", f"{check}: '{command}' {why} {on_main}; {advice} Its last lines:")
            report.show_last(out)
        return not status, out
    made = git("worktree", "add", "-q", "--detach", tree, "main", errors=subprocess.STDOUT)
    if made.returncode:
        last = made.stdout.rstrip("\n").split("\n")[-1]
        report.say("FAIL", f"gate: could not check out main in a temporary worktree: {last}")
        return
    if os.path.isfile(f"{repo}/.env") and not os.path.islink(f"{tree}/.env"):  # a link that main has leads out of the worktree
        try:
            shutil.copy(f"{repo}/.env", f"{tree}/.env")
        except OSError as e:  # the gate shows whether it can do without
            print(f"auto-team: {e}", file=sys.stderr)
    passed, out = run("gate", roster.value("fast-gate", "make test"), f"fix main first, because every landing runs this gate.{kept}")
    if handoff:
        write(f"{kept_in}/handoff-gate.log", out + "\n")
    if roster.value("render") and PAGE_CHECK:
        check_pages(repo, roster, limit, passed, f"{kept_in}/handoff-render.log" if handoff else "", report)
    command = roster.value("handoff-check")
    if handoff and command:
        # The project's own check, where the gate ran. Its file is the operator's: a check changed by the one whose work
        # it checks proves nothing.
        line = read(f"{kept_in}/handoff-seal").partition("\n")[0].strip(" \t")
        sealed, path = (re.split("[ \t]+", line, maxsplit=1) + [""])[:2]
        if path and git("diff", "--quiet", sealed, "main", "--", path, errors=None).returncode:
            changed = f"{path} was changed since the operator's commit {sealed[:12]}"
            report.say("FAIL", f"handoff check: {changed}; restore it (git checkout {sealed} -- {path}) and commit")
            out = f"not run: {changed}"
        else:
            out = run("handoff check", command, "fix on main what it reports, and leave the check as it is. "
                                                f"All it printed is in {kept_in}/handoff-check.log.")[1]
        write(f"{kept_in}/handoff-check.log", out + "\n")


def check_pages(repo, roster, limit, gate_passed, keep, report):
    """Run the roster's page check on main, in the worktree where the gate has just run, as a landing does but for the
    landing: nothing is blamed or landed, and its pictures go with its temporary directory. It has the agents' PATH, and no
    AUTO_TEAM_CHROME of the caller's shell, as at the team's landings. A run that works ends the record of one that could
    not (render-failed), if it was the command the team's landings run; one that could not run leaves the record as the
    landing made it. keep: the file to keep its output in, or ""."""
    command, record, live = roster.value("render"), f"{here().team_dir}/render-failed", f"{TEAM_HOME}/{os.path.basename(repo)}/roster"
    with held_back():
        report.made.append(tempfile.mkdtemp())
    tree, directory = report.made
    log = f"{directory}/log"
    write(log, "")
    team = Team(repo, "", directory, "", render=command, gate_timeout=limit)
    go(tree)
    check = leaving_nothing(None, lambda: render_check(team, directory, log, "main",
                                                       lambda argv, **options: run_apart([*as_landings(), *argv], **options)))
    go(repo)
    said, kept, cleared = read(log), "", ""
    if keep:
        shutil.copyfile(log, keep)
        kept = f" All it printed is in {keep}."
    if check.status < 2 and os.path.exists(record) and (not os.path.isfile(live) or Roster(live).value("render") == command):
        drop(record)
        cleared = "; status no longer shows that it could not run"
    if not check.status:
        report.say("ok", f"page check: '{command}' finds nothing on main{cleared}")
        return
    if not gate_passed:
        kept = f" The gate failed before it: if the check uses what the gate builds, look there first.{kept}"
    if said:
        kept += " Its last lines:"
    # The outcome and the reason come before the command, as in check_render.
    ran = f"It ran '{command}' with the agents' PATH ({agents_path()})"
    ran += " and without your shell's AUTO_TEAM_CHROME." if os.environ.get("AUTO_TEAM_CHROME") else "."
    if check.status == 1:
        report.say("FAIL", f"page check: found problems on main{cleared}; fix main first, because every landing{that_changes(roster)} is refused while they "
                           f"are there. {ran}{kept}")
    else:
        report.say("FAIL", f"page check: could not run on main: {check.why}; until it runs, no landing{that_changes(roster)} goes through. {ran}{kept}")
    if said:
        report.show_last(said.removesuffix("\n"))
