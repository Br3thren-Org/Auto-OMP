"""A team as recorded: its team file, and the roster with its agents and settings."""
import importlib
import os
import re
import shlex
import sys
from typing import NamedTuple

from .board import read, write
from .gitrepo import Stop, git, here
from .system import units
from .texts import q, quoted

route = importlib.import_module("team-route")  # no name an import statement takes
TEAM_HOME = os.environ.get("AUTO_TEAM_HOME") or os.path.expanduser("~/.omp/auto-team").replace(os.sep, "/")
RUNS_DIR = os.environ.get("AUTO_OMP_LOG_DIR") or os.path.expanduser("~/.omp/auto-omp").replace(os.sep, "/")
SPACE = " \t\n\v\f\r\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2008\u2009\u200a\u2028\u2029\u205f\u3000"  # bash's [[:space:]]: no-break ones stay
PATHS = ("protect", "render-paths")  # settings whose lines add up; of every other one the last line counts


class Agent(NamedTuple):
    id: str  # the integrator's is always "tester": its worktree is the main checkout
    kind: str
    lanes: str
    name: str
    role: str


def unquote(word):
    """What bash reads from a word that printf %q wrote."""
    if word.startswith("$'") and word.endswith("'"):
        named = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r", b"E": b"\x1b"}
        return os.fsdecode(re.sub(rb"\\([0-7]{3}|.)", lambda m: bytes([int(m[1], 8)]) if len(m[1]) == 3 else named.get(m[1], m[1]),
                                  os.fsencode(word[2:-1]), flags=re.S))
    return "".join(shlex.split(word))


def read_team(path):
    """The settings in a team file (REPO, ROSTER, CYCLE ...), or None if there is none."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            pairs = (l.rstrip("\n").partition("=") for l in f)
            return {k: unquote(v) for k, _, v in pairs if k}
    except FileNotFoundError:
        return None


def last_field(text):
    """What bash's read puts in its last variable: a | that ends the text counts as its end if it is the only one."""
    return text[:-1] if text.find("|") == len(text) - 1 else text


class Roster:
    def __init__(self, path):
        self.path, self.agents, self.values, self.numbers, self.advisors = path, [], {}, {}, {}
        with open(path, encoding="utf-8-sig", errors="surrogateescape", newline="\n") as f:
            for line in f.read().split("\n"):
                self._setting(line)
                self._agent(line.split("#")[0])

    def _setting(self, line):
        m = re.match(r"\s*@(\S+)\s+(.*\S)\s*$", line, re.A)
        if m:
            key, val = m.groups()
            self.values[key] = f"{self.values[key]} {val}" if key in PATHS and key in self.values else val
            number = re.match(r"\d+", val, re.A)
            if number:
                self.numbers[key] = number[0]
            if key == "advisor" and (a := re.match(r"(\S+)\s+([^\s#]+)", val, re.A)):
                self.advisors[a[1]] = a[2]

    def _agent(self, line):
        if not line.strip() or line.lstrip().startswith("@"):
            return
        name, kind, lanes, role = ([last_field(p).strip(SPACE) for p in line.split("|", 3)] + [""] * 3)[:4]
        role = last_field(role)  # bash read it twice
        if kind == "integrator":
            self.agents.insert(0, Agent("tester", kind, "*", name, role))
        elif name:
            self.agents.append(Agent(name, kind, lanes or "*", name, role))

    def value(self, key, default=""):
        return self.values.get(key, default)

    def number(self, key, default, least=0):
        """The number a setting starts with, or the default. A later line without a number doesn't count."""
        n = int(self.numbers.get(key, default))
        return n if n >= least else default

    def whole(self, key, default, form="[0-9]+"):
        """The number a setting is, or the default if it is anything else."""
        val = self.value(key)
        return int(val) if re.fullmatch(form, val) else default

    def advisor(self, kind):
        """The model of the advisor for that kind of agent, else of the one for every kind, else ""."""
        return self.advisors.get(kind) or self.advisors.get("*", "")

    def habits(self, repo):
        """The tool habits, as auto-omp.sh takes them. A line that makes no sense counts as not there, and why says what
        is wrong with it. repo: where a card's relative path starts."""
        def word(key, default=""):
            return re.split(f"[{SPACE}]#", self.value(key, default))[0].strip(SPACE)
        card, every, lookups, wrong = word("remind"), word("remind-every", "15"), word("lookups"), []
        if card == "off":
            card = ""
        elif card and card != "general":
            card = os.path.join(repo, os.path.expanduser(card) if card.startswith("~/") else card).replace(os.sep, "/")
            if not (os.path.isfile(card) and os.access(card, os.R_OK) and read(card).strip(SPACE)):
                wrong.append(f"@remind: no such card, or nothing in it: {card} (it takes 'general', or a file in the repo)")
                card = ""
        if not re.fullmatch("[1-9][0-9]*", every):
            wrong.append(f"@remind-every takes a number of tool results, 1 or more, not '{every}'")
            every = "15"
        if lookups == "off":
            lookups = ""
        if lookups not in ("", "strict"):
            wrong.append(f"@lookups takes 'strict' or 'off', not '{lookups}'")
            lookups = ""
        return Habits(card, every, lookups, "; ".join(wrong))


class Habits(NamedTuple):
    card: str  # "", "general" or the card's path
    every: str
    lookups: str  # "" or "strict"
    why: str = ""  # what is wrong with the lines, if anything


KINDS = ("integrator", "builder", "reviewer", "auditor", "gatekeeper")


def text_of(path):
    """A roster's text, without the mark that some programs on Windows put before one."""
    return read(path).removeprefix("\ufeff")


def check_roster(path):
    """Stop unless a team can start on the roster."""
    if not os.path.isfile(path):
        raise Stop(f"no roster file: {path}")
    seen, leads = set(), 0
    for line in text_of(path).split("\n"):
        line = line.split("#")[0].strip(SPACE)
        if not line or line.startswith("@"):
            continue
        name, kind, lanes = ([p.strip(SPACE) for p in line.split("|", 3)] + [""] * 2)[:3]
        if not re.fullmatch("[a-z][a-z0-9_]{0,15}", name):
            raise Stop(f"roster: bad name '{name}' (lowercase letters, digits, _; at most 16)")
        if name in seen:
            raise Stop(f"roster: duplicate name '{name}'")
        seen.add(name)
        if kind not in KINDS:
            raise Stop(f"roster: '{name}' has unknown kind '{kind}' (integrator, builder, reviewer, auditor or gatekeeper)")
        if kind == "integrator":
            leads += 1
        elif name == "tester":
            raise Stop("roster: only the integrator may be called 'tester'")
        if lanes and not re.fullmatch(r"([A-Za-z0-9_-]+|\*)(,([A-Za-z0-9_-]+|\*))*", lanes):
            raise Stop(f"roster: '{name}' has bad lanes '{lanes}'")
    if leads != 1:
        raise Stop(f"roster: needs exactly one integrator (found {leads})")
    if len(seen) < 2:
        raise Stop("roster: needs the integrator plus at least one other agent")
    errors = route.load(path)[1]
    if errors:
        sys.exit("roster: " + "\n  ".join(errors))


class Team(NamedTuple):
    """What the team file and the roster say to the calling agent."""
    repo: str
    me: str
    dir: str  # .git/auto-team
    kind: str
    lanes: str = "*"
    agents: list = []
    roster: Roster | None = None
    area_cap: int = 0
    batch_cap: int = 60
    protect: str = ""
    render: str = ""
    render_paths: str = ""
    fresh: bool = True
    gatekeeper: str = ""  # the first one's name
    settings: dict = {}  # the team file's own: AUTOPLAN, MAX_CYCLES, CYCLE
    fast_gate: str = "make test"
    gate_retries: int = 1
    gate_timeout: int = 0  # minutes, 0 for no limit
    land_max: int = 6

    @property
    def tests(self):
        """What agents are told to run on an item, as they type it: `make test` if the fast gate has that in it, as the rest of such a
        gate (isolation tests, builds, a browser's) is too much for every item; else all of the gate. Whole, also behind `T heavy`,
        which takes a program and its arguments."""
        gate = self.fast_gate
        if has_make_test(gate):
            return "make test"
        own = r"(time|source|exec|eval|command|\.) "  # the shell's own words: there is no such program, or not everywhere
        return gate if re.fullmatch(rf"(?!\w+=|{own})[\w@%+.,:/=-]+( +[\w@%+.,:/=-]+)*", gate) else f"bash -c {quoted(gate)}"


def has_make_test(gate):
    """Whether a gate has `make test` as a command of its own: not as a part of `make test-isolation`."""
    return bool(re.search(r"(?<![\w./-])make[ \t]+test(?![\w./:-])", gate))


def team_file(repo):
    return os.path.join(TEAM_HOME, os.path.basename(repo) + ".team").replace(os.sep, "/")


def save_team(repo, roster, settings):
    """PHASE is architect while one agent prepares the repo for the team (a file without it is a team's), and HOLD is 1
    if the team then waits for the operator's start."""
    s = {"REPO": repo, "ROSTER": roster, "AUTOPLAN": "1", "MAX_CYCLES": "0", "CYCLE": "0", "PHASE": "team", "HOLD": "0", **settings}
    write(team_file(repo), "".join(f"{k}={q(v)}\n" for k, v in s.items()))


def own_kind(me):
    """What an agent is if no roster says it."""
    return "integrator" if me == "tester" else "builder"


def team(here):
    """The team as recorded, or what is known without a record."""
    if os.path.isfile(team_file(here.main)):
        return load_team(here.main)
    me = here.me
    return Team(here.main, me, here.team_dir, own_kind(me))


def settings_of(repo):
    """The settings in a team's file, which says at least where the team's repository is."""
    settings = read_team(team_file(repo))
    if settings is None:
        raise Stop(f"no team recorded for {repo}")
    if not settings.get("REPO"):
        raise Stop(f"{team_file(repo)} has no REPO, which says where the team's repository is")
    return settings


def recorded(repo):
    """A team as its file has it, wherever the caller stands: (its settings, its Roster)."""
    settings = settings_of(repo)
    path = settings.get("ROSTER", "")
    if not os.path.isfile(path):  # recorded before rosters existed (CODERS=N): it gets one
        path = os.path.join(TEAM_HOME, os.path.basename(settings["REPO"]), "roster")
        if not os.path.isfile(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            gen_roster(int(settings.get("CODERS") or 3), path)
    return settings, Roster(path)


def load_team(repo):
    settings, r = recorded(repo)
    h = here()
    me = h.me
    kind, lanes = next(((a.kind, a.lanes) for a in reversed(r.agents) if a.id == me), (own_kind(me), "*"))
    return Team(settings["REPO"], me, h.team_dir, kind, lanes, r.agents, r, r.number("area-cap", 0), r.whole("batch-cap", 60),
                r.value("protect"), r.value("render"), r.value("render-paths"), r.value("fresh") != "off",
                next((a.name for a in r.agents if a.kind == "gatekeeper"), ""), settings, r.value("fast-gate", "make test"),
                r.whole("gate-retries", 1), r.number("gate-timeout", 0), r.whole("land-max", 6, "[1-9][0-9]*"))


def repo_root(repo):
    r = git("-C", repo, "rev-parse", "--show-toplevel")
    if r.returncode:
        raise Stop(f"not a git repository: {repo}")
    return r.stdout.rstrip("\n")


def team_of(repo, moved=False):
    """The team recorded for a repository, for a command of the operator's, who may stand anywhere: the program goes to
    the team's repository. Another repository of the same name has this team file too, and the team is where it says.
    moved: also if no repository is there any more; the program then goes to repo."""
    top = repo_root(repo)
    place = settings_of(top)["REPO"]
    gone = moved and git("-C", place, "rev-parse", "--git-dir").returncode
    os.chdir(top if gone else place)
    return load_team(top)


GENERATED = "# generated:"


def is_generated(path):
    """Whether a roster is as gen_roster writes it, from a number of coders."""
    return read(path).startswith(GENERATED)


def gen_roster(coders, path):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{GENERATED} an integrator plus {coders} coders\ntester | integrator | * | Tester and integrator\n")
        f.writelines(f"coder{n} | builder | * | Coder\n" for n in range(1, coders + 1))


def safe(name):
    """What the runner makes of a directory's name: each unit of it that is no letter, digit, _ or - is a _."""
    return re.sub("[^A-Za-z0-9_-]", "_", units(name)).rstrip("_")


def run_name(directory):
    return "omp-" + safe(os.path.basename(directory))


def agent_dir(repo, agent_id):
    return repo if agent_id == "tester" else f"{repo}-{agent_id}"
