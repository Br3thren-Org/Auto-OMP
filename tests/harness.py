"""Isolated environment for tests and the benchmark: its own HOME, tmux socket directory, fake omp
and fake systemctl. Nothing here reaches the real user manager, tmux server, omp config or network."""
import os
import shutil
import subprocess
import tempfile
import time

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
ROSTER = """lead | integrator | * | Owns main
coder1 | builder | * | Coder
coder2 | builder | * | Coder
keeper | gatekeeper | * | Fast lane
@fast-gate true
"""
LEAD = "lead | integrator | * | Owns main\n"


class Env:
    def __init__(self, scripts=ROOT, **extra):
        self.tmp = tempfile.mkdtemp(prefix="ao")
        self.home, self.scripts = os.path.join(self.tmp, "h"), os.path.abspath(scripts)
        self.repo, self.calls_file = os.path.join(self.home, "app"), os.path.join(self.tmp, "calls")
        self.runs = os.path.join(self.home, ".omp/auto-omp")
        os.makedirs(self.repo)
        os.makedirs(os.path.join(self.tmp, "t"))
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("AUTO_", "PI_", "TMUX", "XDG_", "GIT_", "OMP_"))}
        self.env = {**keep, "HOME": self.home, "TMUX_TMPDIR": os.path.join(self.tmp, "t"), "TERM": "xterm-256color",
                    "PATH": f"{TESTS}/fakes:{os.environ['PATH']}", "FAKE_OMP_CALLS": self.calls_file,
                    # A test that loses the fakes from its PATH gets the real systemctl: here that finds no user manager.
                    "XDG_RUNTIME_DIR": os.path.join(self.tmp, "none"), "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent",
                    "AUTO_AGENT_BUDGET": "50", "AUTO_TEAM_AUTOPLAN": "0", "LC_ALL": "C.UTF-8",
                    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
                    "GIT_COMMITTER_EMAIL": "t@example.invalid", **extra}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        socks = os.path.join(self.tmp, "t", f"tmux-{os.getuid()}")
        for s in os.listdir(socks) if os.path.isdir(socks) else []:
            subprocess.run(["tmux", "-S", os.path.join(socks, s), "kill-server"], capture_output=True)
        time.sleep(0.3)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, *argv, cwd=None, check=True, **env):
        r = subprocess.run(argv, cwd=cwd or self.repo, env={**self.env, **env}, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=300)
        if check and r.returncode:
            raise AssertionError(f"{argv} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
        return r

    def team(self, *argv, **kw):
        return self.sh(os.path.join(self.scripts, "auto-team.sh"), *argv, **kw)

    def omp(self, *argv, **kw):
        return self.sh(os.path.join(self.scripts, "auto-omp.sh"), *argv, **kw)

    def tmux(self, server, *argv, **kw):
        return self.sh("tmux", "-L", server, *argv, **kw)

    def git_repo(self, items=()):
        self.sh("git", "init", "-q", "-b", "main")
        d = os.path.join(self.repo, "docs/goals/cycle-1")
        os.makedirs(d)
        with open(os.path.join(d, "BACKLOG.md"), "w") as f:
            f.write("".join(f"- [ ] {i}\n" for i in items))
        self.sh("git", "add", "-A")
        self.sh("git", "commit", "-qm", "init")
        self.sh("git", "switch", "-q", "-c", "team/batch")

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def read(self, *parts):
        try:
            with open(os.path.join(*parts)) as f:
                return f.read()
        except OSError:
            return ""

    def calls(self):
        return [l.split(" ", 3) for l in self.read(self.calls_file).splitlines()]

    def until(self, cond, timeout, what="condition", every=0.2):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if cond():
                return time.time() - t0
            time.sleep(every)
        raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def item(n, area, tags="", rest="works"):
    return f"c1-00{n} ({area}, S, P0){tags}: Item {n} — {rest}"


class TeamCase:
    """For a TestCase that acts as a team's agents from their worktrees."""

    def team(self, roster, items, running=False):
        e = Env(FAKE_OMP_IDLE="1")
        self.addCleanup(e.__exit__)
        e.git_repo(items)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + roster))
        if not running:  # most rules need the roster and the worktrees, not running agents
            e.team("stop", e.repo)
        return e

    def run_as(self, e, who, *argv, **env):
        cwd = e.repo if who == "lead" else f"{e.repo}-{who}"
        return e.sh(os.path.join(e.scripts, "auto-team.sh"), *argv, cwd=cwd, check=False, **env)

    def owner(self, e, iid):
        return e.read(e.repo, ".git/auto-team/claims", iid, "owner").strip()

    def granted(self, e, who, iid):
        r = self.run_as(e, who, "claim", iid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"claimed {iid}", r.stdout)
        self.assertEqual(self.owner(e, iid), "tester" if who == "lead" else who)
