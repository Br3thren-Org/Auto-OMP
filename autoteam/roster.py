"""A team as recorded: its team file, and the roster with its agents and settings."""
import os
import re
import shlex
from typing import NamedTuple

from .gitrepo import Stop, git, here

TEAM_HOME = os.environ.get("AUTO_TEAM_HOME") or os.path.expanduser("~/.omp/auto-team")
RUNS_DIR = os.environ.get("AUTO_OMP_LOG_DIR") or os.path.expanduser("~/.omp/auto-omp")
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
        with open(path, encoding="utf-8", errors="surrogateescape", newline="\n") as f:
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
        else:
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


def team_file(repo):
    return os.path.join(TEAM_HOME, os.path.basename(repo) + ".team")


def own_kind(me):
    """What an agent is if no roster says it."""
    return "integrator" if me == "tester" else "builder"


def team(here):
    """The team as recorded, or what is known without a record."""
    if os.path.isfile(team_file(here.main)):
        return load_team(here.main)
    me = here.me
    return Team(here.main, me, here.team_dir, own_kind(me))


def load_team(repo):
    recorded = read_team(team_file(repo))
    if recorded is None:
        raise Stop(f"no team recorded for {repo}")
    h = here()
    me, path = h.me, recorded.get("ROSTER", "")
    if not os.path.isfile(path):  # recorded before rosters existed (CODERS=N): it gets one
        path = os.path.join(TEAM_HOME, os.path.basename(recorded["REPO"]), "roster")
        if not os.path.isfile(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            gen_roster(int(recorded.get("CODERS") or 3), path)
    r = Roster(path)
    kind, lanes = next(((a.kind, a.lanes) for a in reversed(r.agents) if a.id == me), (own_kind(me), "*"))
    return Team(recorded["REPO"], me, h.team_dir, kind, lanes, r.agents, r, r.number("area-cap", 0), r.whole("batch-cap", 60),
                r.value("protect"), r.value("render"), r.value("render-paths"), r.value("fresh") != "off",
                next((a.name for a in r.agents if a.kind == "gatekeeper"), ""), recorded, r.value("fast-gate", "make test"),
                r.whole("gate-retries", 1), r.number("gate-timeout", 0), r.whole("land-max", 6, "[1-9][0-9]*"))


def repo_root(repo):
    r = git("-C", repo, "rev-parse", "--show-toplevel")
    if r.returncode:
        raise Stop(f"not a git repository: {repo}")
    return r.stdout.rstrip("\n")


def team_of(repo):
    """The team recorded for a repository, for a command of the operator's, who may stand anywhere: the program goes to
    the team's repository. Another repository of the same name has this team file too, and the team is where it says."""
    top = repo_root(repo)
    recorded = read_team(team_file(top))
    if recorded:
        os.chdir(recorded["REPO"])
    return load_team(top)


def gen_roster(coders, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# generated: an integrator plus {coders} coders\ntester | integrator | * | Tester and integrator\n")
        f.writelines(f"coder{n} | builder | * | Coder\n" for n in range(1, coders + 1))


def safe(name):
    """Byte for byte what auto-omp.sh's session_name makes of it."""
    return re.sub(rb"[^A-Za-z0-9_-]", b"_", name.encode("utf-8", "surrogateescape")).rstrip(b"_").decode()


def run_name(directory):
    return "omp-" + safe(os.path.basename(directory))


def agent_dir(repo, agent_id):
    return repo if agent_id == "tester" else f"{repo}-{agent_id}"
