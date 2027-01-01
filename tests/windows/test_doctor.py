"""The checks and the planner on Windows: what the shared tests leave open, because Linux has nothing like it or another way."""
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.harness import LEAD, ROSTER, Env, alive, fake_program, full, real, tell

if os.name == "nt":
    from autoteam import board, system
    from autoteam.system import windows

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 4)]
STUB = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\python3.exe")
LEFT = 'sleep 300 & cat /proc/$!/winpid >"$HOME/left"; '  # a process that a command leaves behind, by its Windows number


class Case(unittest.TestCase):
    def env(self, **extra):
        """An Env with a repository, whose doctor gives the agents a PATH with no more than Python, Git and Windows on it."""
        e = Env(**extra)
        self.addCleanup(e.__exit__)
        e.git_repo(ITEMS)
        e.with_agents_path()
        git = os.path.dirname(os.path.dirname(system.bash()))
        e.env["FAKE_AGENTS_PATH"] = os.pathsep.join((os.path.dirname(system.PYTHON), rf"{git}\cmd", rf"{os.environ['SystemRoot']}\System32"))
        return e

    def put(self, e, path, text):
        os.makedirs(os.path.dirname(f"{e.repo}/{path}"), exist_ok=True)
        with open(f"{e.repo}/{path}", "w") as f:
            f.write(text)
        e.sh("git", "add", path)
        e.sh("git", "commit", "-qm", path)
        e.sh("git", "branch", "-f", "main", "HEAD")

    def doctor(self, e, *args, roster=ROSTER, **env):
        r = e.team("doctor", e.repo, "@" + e.write("roster", roster), *args, check=False, **env)
        return r.returncode, r.stdout

    def lines(self, out, check):
        return [line for line in out.splitlines() if line[6:].startswith(check + ": ")]


class Gate(Case):
    def test_a_gate_that_cannot_start_is_refused_with_the_line_to_add(self):
        e = self.env()
        self.put(e, "tools/run.sh", "echo no line says what runs it\n")
        self.put(e, ".gitignore", ".venv/\nnode_modules/\n")
        blob = e.sh("git", "hash-object", "-w", e.write("to", "run.sh")).stdout.strip()
        e.sh("git", "update-index", "--add", "--cacheinfo", f"120000,{blob},tools/link.sh")
        e.sh("git", "commit", "-qm", "a link, which is a file with a name in it here")
        e.sh("git", "branch", "-f", "main", "HEAD")
        for gate, wrong in ((None, "make"), ("make test", "make"), ("tools/run.sh && make test", "make"), ("cd tools && make test", "make"), ("CI=1 make test", "make"),
                            ("no-such-tool --all", "no-such-tool"), ("C:/none/such.exe x", "C:/none/such.exe"), ("tools/none.sh", "tools/none.sh"), ("tools/link.sh", "tools/link.sh is a link"),
                            (".venv/Scripts/python -m pytest", None), ("./node_modules/.bin/jest", None), ("venv/Scripts/python -m pytest", "venv/Scripts/python"),
                            ("make-test", "make-test"), ("tools/run.sh", None), ("./tools/run.sh", None), ("python -m unittest", None), ("cd tools && ./run.sh", None),
                            ("A='x y' python -m unittest", None), ('"$HOME/x" y', None), ("(exit 0)", None), ("bash -c 'exit 0'", None), ("true", None)):
            with self.subTest(gate):
                rc, out = self.doctor(e, roster=LEAD.partition("\n")[0] + "\ncoder1 | builder | * | C\n" + (f"@fast-gate {gate}\n" if gate else ""))
                said = [line for line in self.lines(out, "gate") if line.startswith("FAIL")]
                self.assertEqual((len(said), rc), (1, 1) if wrong else (0, 0), out)
                if wrong:
                    self.assertRegex(said[0], rf"^FAIL  gate: cannot start: .*{wrong}.*for example: @fast-gate python -m unittest$")

    def test_a_start_is_refused_too_also_one_with_a_number_of_coders(self):
        e = self.env()
        for spec in "2", "@" + e.write("roster", "lead | integrator | * | L\nc | builder | * | C\n"):
            r = e.team("start", e.repo, "Build it", spec, check=False)
            self.assertEqual(r.returncode, 1)
            if spec == "2":
                lines = re.search(r'(?m)^FAIL  gate: a team from a number of coders .* give "@<file>" instead of the number:\n((?:      .*\n)+)', r.stderr)[1]
            else:
                self.assertRegex(r.stderr, r"(?m)^FAIL  gate: cannot start: there is no program make .*a roster without a @fast-gate line.*@fast-gate python -m unittest$")
            self.assertFalse(os.path.exists(e.runs))
        # As bytes: the harness takes a \r for the end of a line.
        raw = subprocess.run([e.T, "start", e.repo, "Build it", "2"], cwd=e.repo, env=e.env, stdin=subprocess.DEVNULL, capture_output=True).stderr
        self.assertIn(b"\n      coder2 | builder | * | Coder\n", raw)
        # They will do as they are, once the last one is right.
        self.assertEqual([line.split()[0] for line in lines.splitlines()], ["tester", "coder1", "coder2", "@fast-gate"])
        r = e.team("start", e.repo, "Build it", "@" + e.write("mine", lines.replace("python -m unittest", "true")), AUTO_OMP_MODEL="x", check=False)
        self.assertIn("AUTO_OMP_MODEL must be", r.stderr)  # as far as the first agent

    def test_where_there_is_a_make_nothing_is_refused(self):
        e = self.env()
        fake_program(f"{e.tmp}/theirs/make", "#!/bin/bash\n")
        e.env["FAKE_AGENTS_PATH"] += os.pathsep + f"{e.tmp}/theirs"
        for roster in LEAD.partition("\n")[0] + "\ncoder1 | builder | * | C\n", ROSTER.replace("true", "make test"):
            rc, out = self.doctor(e, roster=roster)
            self.assertEqual((self.lines(out, "gate"), rc), ([], 0), out)
        r = e.team("start", e.repo, "Build it", "2", AUTO_OMP_MODEL="x", check=False)
        self.assertIn("AUTO_OMP_MODEL must be", r.stderr)  # as far as the first agent

    def test_without_a_roster_the_usual_gate_is_looked_for(self):
        """No team is recorded yet, and the start that comes next may be one with a number of coders."""
        e = self.env()
        for make in False, True:
            if make:
                fake_program(f"{e.tmp}/theirs/make", "#!/bin/bash\n")
                e.env["FAKE_AGENTS_PATH"] += os.pathsep + f"{e.tmp}/theirs"
            with self.subTest(make=make):
                r = e.team("doctor", e.repo, check=False)
                said = [line for line in self.lines(r.stdout, "gate") if line.startswith("FAIL")]  # a warn may follow: the caller can have a make
                self.assertEqual((len(said), r.returncode), (0, 0) if make else (1, 1), r.stdout)
                if not make:
                    self.assertRegex(said[0], "^FAIL  gate: cannot start: there is no program make ")

    def test_a_roster_that_notepad_has_saved(self):
        """With a mark before the first line and Windows' line ends."""
        e = self.env()
        for gate, fails in (("python -m unittest", 0), ("make test", 1), ("no-such-tool", 1)):
            with open(f"{e.tmp}/theirs.txt", "wb") as f:
                f.write(ROSTER.replace("true", gate).replace("\n", "\r\n").encode("utf-8-sig"))
            r = e.team("doctor", e.repo, f"@{e.tmp}/theirs.txt", check=False)
            said = [line for line in self.lines(r.stdout, "gate") if line.startswith("FAIL")]
            self.assertEqual((len(said), r.returncode), (fails, fails), r.stdout + r.stderr)
            self.assertNotIn("\r", "".join(said))

    def test_an_architect_is_refused_only_what_it_cannot_put_right(self):
        e = self.env()
        for spec, said in (("2", "a team from a number of coders has the gate 'make test'"),
                           ("@" + e.write("none", "lead | integrator | * | L\nc | builder | * | C\n"), "cannot start: there is no program make "),
                           ("@" + e.write("late", ROSTER.replace("true", "tools/lint.sh && make test")), "cannot start: there is no program make ")):
            with self.subTest(spec):
                r = e.team("architect", e.repo, "Build it", spec, check=False)
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"roster: {said}", r.stderr)
                self.assertFalse(os.path.exists(f"{e.home}/.omp/auto-team/app/architect.md"))
        # A script that is not there yet is the architect's to write: this one gets as far as its budget.
        r = e.team("architect", e.repo, "Build it", "@" + e.write("new", ROSTER.replace("true", "tools/gate.sh")), check=False, AUTO_OMP_AGENTS="x")
        self.assertIn("AUTO_OMP_AGENTS takes a whole number", r.stderr)

    def test_a_gate_that_hangs_and_leaves_things_behind(self):
        """In a temporary directory with a blank, an umlaut and a short name."""
        e = self.env()
        temp = os.path.join(e.tmp, "Tëmp dir")
        os.mkdir(temp)
        short = subprocess.run(["cmd", "/d", "/c", f'for %i in ("{temp}") do @echo %~si'], capture_output=True).stdout.decode("oem").strip()
        e.env.update(TEMP=short, TMP=short)
        with open(e.repo + "/.env", "w") as f:
            f.write("KEY=1\n")
        leaves = LEFT + "cat .env; pwd -W >$HOME/where; mkdir -p new/deep; echo x >new/deep/file; attrib +r 'new\\deep\\file'; [ ! -w new/deep/file ] || exit 9; "
        for gate, flag, said in ((leaves + "echo done", "--gate", "ok    gate: "), (leaves + "sleep 200", "--gate", " ran longer than 1 minutes on main; "),
                                 (leaves + "false", "--handoff", " failed on main with the agents' PATH ")):
            with self.subTest(gate[-10:]):
                out = self.doctor(e, flag, roster=ROSTER + f"@fast-gate {gate}\n@gate-timeout 1\n")[1]
                line, = self.lines(out, "gate")
                self.assertIn(said, line)
                if line.startswith("FAIL"):
                    self.assertIn("\n      KEY=1\n", out + "\n")
                self.assertFalse(alive(e.read(e.home, "left")))
                self.assertFalse(os.path.exists(e.read(e.home, "where").strip()))
                self.assertEqual(os.listdir(temp), [])
                self.assertEqual(len(e.sh("git", "worktree", "list").stdout.splitlines()), 1)

    def test_a_handoffs_gate_runs_as_the_agents_do(self):
        e = self.env()
        fake_program(f"{e.tmp}/mine/only-mine", "#!/bin/bash\n")
        show = 'echo "utf8=$PYTHONUTF8 path=$PATH"; type -P python git; only-mine'
        out = self.doctor(e, "--handoff", roster=ROSTER + f"@fast-gate {show}\n", PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")[1]
        self.assertIn(" failed on main with the agents' PATH ", self.lines(out, "gate")[0])
        said = e.read(e.home, ".omp/auto-team/app/handoff-gate.log")
        self.assertRegex(said, r"utf8=1 path=/")
        self.assertNotIn(":C:", said)
        self.assertRegex(said, r"(?m)^/.*/python$")
        self.assertRegex(said, r"(?m)^/.*/git$")
        self.assertIn("only-mine: command not found", said)


class Machine(Case):
    def test_git_is_not_let_ask_for_a_password(self):
        e = self.env()
        fake_program(f"{e.tmp}/mine/git", f"""#!/bin/bash
[[ $1 != push ]] || {{ echo "fatal: $GCM_INTERACTIVE $GIT_TERMINAL_PROMPT"; exit 128; }}
exec {real("git")} "$@"
""")
        e.sh("git", "remote", "add", "origin", "https://example.invalid/app.git")
        line, = self.lines(self.doctor(e, PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")[1], "push")
        self.assertIn("failed: fatal: never 0;", line)

    def test_a_push_that_needs_a_login_says_how_to_get_one(self):
        e = self.env()
        said = "fatal: Cannot prompt because user interactivity has been disabled."
        fake_program(f"{e.tmp}/mine/git", f"""#!/bin/bash
[[ $1 != push ]] || {{ echo "{said}"; echo "fatal: could not read Username for 'https://example.invalid': terminal prompts disabled"; exit 128; }}
exec {real("git")} "$@"
""")
        e.sh("git", "remote", "add", "origin", "https://example.invalid/app.git")
        line, = self.lines(self.doctor(e, PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")[1], "push")
        self.assertIn(f"failed: {said} (no login is saved: run 'git push --dry-run origin main' once by hand in this repository, and sign in); fix the remote", line)

    def test_the_scope_of_gh_s_token_is_looked_at_with_the_helper_that_gh_writes_there(self):
        e = self.env(GIT_ALLOW_PROTOCOL="file")
        self.put(e, ".github/workflows/ci.yml", "on: push\n")
        e.sh("git", "remote", "add", "origin", "https://github.com/example/app.git")
        e.sh("git", "config", "--global", "credential.https://github.com.helper", r"!'C:\Program Files\GitHub CLI\gh.exe' auth git-credential")
        fake_program(f"{e.tmp}/mine/gh", "#!/bin/bash\necho \"  - Token scopes: 'gist', 'repo'\"\n")
        out = self.doctor(e, PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")[1]
        self.assertIn("lacks the 'workflow' scope", self.lines(out, "workflow scope")[0])

    def test_a_docker_that_does_not_answer(self):
        """Docker Desktop while it starts: its pipe is there, and nobody answers."""
        e = self.env()
        self.put(e, "docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (core, S, P0) [stack]: Live — works\n")
        fake_program(f"{e.tmp}/mine/docker", f"#!/bin/bash\n{LEFT}sleep 300\n")
        began = time.monotonic()
        line, = self.lines(self.doctor(e, PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")[1], "docker")
        self.assertIn("'docker info' failed: no answer within 10 s;", line)
        self.assertLess(time.monotonic() - began, 40)
        self.assertFalse(alive(e.read(e.home, "left")))

    def test_needs_finds_a_cmd_and_not_the_python3_that_opens_the_store(self):
        e = self.env()
        for name in "npm", "onlyps":
            e.write(f"{name}.{'cmd' if name == 'npm' else 'ps1'}", "")
        out = self.doctor(e, roster=ROSTER + "@needs npm onlyps python\n", PATH=f"{e.tmp}{os.pathsep}{e.env['PATH']}")[1]
        self.assertEqual([line[:4] for line in self.lines(out, "tools")], ["ok  ", "FAIL", "ok  "])

    @unittest.skipUnless(os.path.lexists(STUB), "no python3.exe that opens the Store")
    def test_the_python3_that_opens_the_store_is_none(self):
        if not subprocess.run([STUB, "--version"], stdin=subprocess.DEVNULL, capture_output=True).returncode:
            self.skipTest("a Python from the Store is installed")
        with mock.patch.dict(os.environ, PATH=os.path.dirname(STUB)):
            self.assertIsNone(system.which("python3"))
        # Nor is it a program that a gate could start, as Git's bash finds it. No other python3 is on either PATH: some machines have one beside python.exe.
        e = self.env()
        fake_program(f"{e.tmp}/agents/python", f'#!/bin/bash\nexec "{system.PYTHON}" "$@"\n')
        e.env["FAKE_AGENTS_PATH"] = os.pathsep.join((f"{e.tmp}/agents", *e.env["FAKE_AGENTS_PATH"].split(os.pathsep)[1:], os.path.dirname(STUB)))
        mine = [d for d in e.env["PATH"].split(os.pathsep) if not shutil.which("python3", path=d)]
        rc, out = self.doctor(e, roster=ROSTER.replace("true", "python3 -m unittest"), PATH=os.pathsep.join((*mine, os.path.dirname(STUB))))
        self.assertEqual((rc, out.count("FAIL  ")), (1, 1), out)
        line, = self.lines(out, "gate")  # and not a second one, that the caller's shell has it
        self.assertRegex(line, "^FAIL  gate: cannot start: there is no program python3 on the agents' PATH ")
        # What the agents get then has the Python that runs this, as auto-omp.ps1 sees to it.
        for theirs, first in ((os.path.dirname(STUB), os.path.dirname(system.PYTHON)), (os.path.dirname(system.PYTHON), os.path.dirname(system.PYTHON))):
            theirs = theirs.replace("/", "\\")
            with mock.patch.object(windows.winreg, "QueryValueEx", lambda *_, theirs=theirs: (theirs, 1)):
                path = system.agents_path().split(";")
            self.assertEqual(os.path.normcase(path[0]), os.path.normcase(first))
            self.assertEqual(path[-1], theirs)

    def test_a_directory_with_read_only_files_goes(self):
        top = tempfile.mkdtemp(prefix="wit")
        os.makedirs(f"{top}/a/b")
        for f in f"{top}/one", f"{top}/a/b/two":
            open(f, "w").close()
            os.chmod(f, 0o400)
        self.assertEqual((board.clear(top), os.path.exists(top)), ([], False))
        with contextlib.ExitStack() as held:  # what somebody has open stays, and says so
            top = tempfile.mkdtemp(prefix="wit")
            held.enter_context(open(f"{top}/open", "w"))
            self.assertRegex("\n".join(board.clear(top)), r"^auto-team: cannot remove .*open: ")
        self.assertEqual(board.clear(top), [])


class Planner(Case):
    PLAN = ('d=docs/goals/cycle-2; mkdir -p $d; echo g >$d/GOAL.md; for i in $(seq 10 20); do echo "- [ ] c2-0$i (core, S, P0): Item $i — it does what item $i says"; '
            'done >$d/BACKLOG.md')

    def plan(self, e, script):
        fake_program(f"{e.tmp}/bin/omp", f'#!/bin/bash\necho "$*" >{e.tmp}/argv; cat >{e.tmp}/prompt\n{script}\n')
        return {**e.env, "PATH": f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}"}

    def test_a_prompt_that_no_command_line_holds(self):
        e = self.env()
        road = 'A "quoted" % line of the röad\\map $HOME\n' * 1500
        self.put(e, "docs/goals/ROADMAP.md", road)
        r = e.sh(*e.planner, e.repo, "omp", e.write("goal", "The goal before: ü\n"), **self.plan(e, LEFT + self.PLAN))
        self.assertEqual(r.stdout, f"{full(e.repo)}/docs/goals/cycle-2/GOAL.md\n")
        said = e.read(e.tmp, "prompt")
        self.assertGreater(len(said), 50_000)
        self.assertIn(road, said)
        self.assertTrue(said.startswith("You are the planner ") and said.endswith("The goal before: ü"), said[-100:])
        self.assertEqual(e.read(e.tmp, "argv"), "-p --approval-mode yolo\n")
        self.assertFalse(alive(e.read(e.home, "left")))

    def test_told_to_end_it_ends_omp_and_all_it_started(self):
        e = self.env()
        env = self.plan(e, LEFT + 'cat /proc/$$/winpid >"$HOME/omp"; sleep 300; true')
        p = subprocess.Popen([*e.planner, e.repo, "omp"], cwd=e.repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.kill)
        e.until(lambda: e.read(e.home, "omp").strip(), 60, "omp to run")
        tell(p)
        self.assertEqual(p.wait(30), 143)
        self.assertEqual([alive(e.read(e.home, f)) for f in ("omp", "left")], [False, False])

    def test_the_hours_limit_ends_them_too(self):
        e = self.env()
        env = self.plan(e, LEFT + "sleep 300")
        with mock.patch.dict(os.environ, {k: env[k] for k in ("PATH", "HOME", "FAKE_DIR", "FAKE_PYTHON", "USERPROFILE")}):
            self.assertEqual(system.run_given(system.within(5, ["omp", "-p"]), "Plän", stdout=subprocess.DEVNULL), 124)
        self.assertEqual(e.read(e.tmp, "prompt"), "Plän")
        self.assertFalse(alive(e.read(e.home, "left")))


if __name__ == "__main__":
    sys.exit(unittest.main())
