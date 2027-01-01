"""auto-team.sh doctor: what is checked before a team starts, that `start` runs the same checks,
and that a push the remote rejects shows up in the team's status."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, TESTS, WINDOWS, Env, alive, fake_program, held, linux, real, tell  # noqa: E402

PYTHON3 = "python" if WINDOWS else "python3"  # as the agents' commands name it
PID, PWD = ("cat /proc/$$/winpid", "pwd -W") if WINDOWS else ("echo $$", "pwd")  # a script's number and place, as the test knows them
SIGNALS = (signal.SIGTERM,) if WINDOWS else (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
STAYS = "sleep 300; true" if WINDOWS else "exec sleep 300"  # with exec it would get another number there

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 4)]
LANES = """lead | integrator | * | Owns main
coder1 | builder | core | Coder
coder2 | reviewer | ui,bakend | Reviewer
critic | auditor | old | Auditor
@fast-gate true
"""
GH_HELPER = "credential.https://github.com.helper"


class Case(unittest.TestCase):
    def env(self, path=None, **extra):
        """An Env with a directory for fake programs (docker, gh) at the front of PATH."""
        fakes = tempfile.mkdtemp(prefix="aobin")
        self.addCleanup(shutil.rmtree, fakes, ignore_errors=True)
        e = Env(PATH=f"{fakes}:{TESTS}/fakes:{path or os.environ['PATH']}", **extra)
        e.bin = fakes
        if WINDOWS:
            e.bin = fakes.replace("\\", "/")
            e.env["PATH"] = os.pathsep.join((e.bin, f"{e.tmp}/fakes", path or os.environ["PATH"]))
            e.with_agents_path()
        return e

    def fake(self, e, name, script):
        fake_program(f"{e.bin}/{name}", "#!/bin/bash\n" + script + "\n")

    def agents_have(self, e, name, script):
        """A program in the first directory of the agents' PATH, which is not on the caller's."""
        fake_program(f"{e.home}/.local/bin/{name}", "#!/bin/bash\n" + script + "\n")
        return f"{e.home}/.local/bin/{name}"

    def path_without(self, prog):
        """PATH where every directory that has <prog> is replaced by links to all its other programs."""
        if WINDOWS:  # there a program has a directory of its own, and links need a right
            return os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if not shutil.which(prog, path=d))
        out = []
        for d in os.environ["PATH"].split(":"):
            if not os.path.exists(os.path.join(d, prog)):
                out.append(d)
                continue
            mirror = tempfile.mkdtemp(prefix="aopath")
            self.addCleanup(shutil.rmtree, mirror, ignore_errors=True)
            for f in os.listdir(d):
                if f != prog:
                    os.symlink(os.path.join(d, f), os.path.join(mirror, f))
            out.append(mirror)
        return ":".join(out)

    def put(self, e, path, text):
        """Commit a file on main (the checkout is on team/batch, as in a running team)."""
        p = os.path.join(e.repo, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        e.sh("git", "add", path)
        e.sh("git", "commit", "-qm", "edit " + path)
        e.sh("git", "branch", "-f", "main", "HEAD")

    def repo_without_backlog(self, e):
        e.sh("git", "init", "-q", "-b", "main")
        with open(e.repo + "/README.md", "w") as f:
            f.write("x\n")
        e.sh("git", "add", "-A")
        e.sh("git", "commit", "-qm", "init")
        e.sh("git", "switch", "-q", "-c", "team/batch")

    def origin(self, e, fetch=None):
        """A bare repository as origin, with main pushed to it."""
        bare = os.path.join(e.tmp, "origin.git")
        e.sh("git", "init", "-q", "--bare", bare)
        e.sh("git", "remote", "add", "origin", bare)
        if fetch:
            e.sh("git", "config", "remote.origin.fetch", fetch)
        e.sh("git", "push", "-q", "origin", "main")
        return bare

    def no_answer(self, e, push):
        """`timeout ... git push <push> ...` ends as it does when origin doesn't answer in time."""
        if WINDOWS:  # there is no timeout to stand in for: it really takes that long
            return self.fake(e, "git", f'[[ " $* " == *" push {push} "* ]] && sleep 200\nexec {real("git")} "$@"')
        self.fake(e, "timeout", f'[[ " $* " == *" push {push} "* ]] && exit 124\nexec {shutil.which("timeout")} "$@"')

    def doctor(self, e, *args, roster=ROSTER, **env):
        spec = ("@" + e.write("roster", roster),) if roster is not None else ()
        r = e.team("doctor", e.repo, *spec, *args, check=False, **env)
        return r.returncode, r.stdout

    def has(self, out, severity, text):
        self.assertRegex(out, rf"(?m)^{severity} +{text}")

    def hasnt(self, out, text):
        self.assertNotRegex(out, rf"(?m)^(ok|warn|FAIL) +{text}")


class Checks(Case):
    def test_a_backlog_with_open_items_passes(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            rc, out = self.doctor(e)
            self.has(out, "ok", r"backlog: .*cycle-1/BACKLOG\.md.* 3 open items")
            self.has(out, "ok", "coverage:")
            self.has(out, "warn", "push: no remote 'origin'")
            self.assertEqual(rc, 0, out)  # a warning alone doesn't fail
            for l in out.splitlines():
                self.assertRegex(l, r"^(ok|warn|FAIL) +\S")

    def test_no_backlog_or_nothing_open_fails(self):
        with self.env() as e:
            self.repo_without_backlog(e)
            rc, out = self.doctor(e)
            self.has(out, "FAIL", r"backlog: no docs/goals/cycle-N/BACKLOG\.md on main")
            self.assertEqual(rc, 1)
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", "# Backlog\n")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", r"backlog: .*cycle-1/BACKLOG\.md.* no open item")
            self.assertEqual(rc, 1)

    def test_a_line_the_team_would_not_read_fails(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.put(e, "docs/goals/cycle-1/GOAL.md", "The goal.\n")
            self.has(self.doctor(e)[1], "(ok|warn)", "backlog format: ")
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (core, S, P0): One — it does what item one says\n  - [ ] c1-002 (core, S, P0): Two — it does what item two says\n")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "backlog format: line 2: the team would not see this item")
            self.assertEqual(rc, 1)

    def test_the_newest_cycle_is_the_one_checked(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.put(e, "docs/goals/cycle-2/BACKLOG.md", "- [x] c2-001 (core, S, P0): A — DONE(abc)\n- [ ] c2-002 (core, S, P0): B — WONTFIX(no)\n")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", r"backlog: .*cycle-2/BACKLOG\.md.* no open item")
            self.assertEqual(rc, 1)

    def test_uncovered_areas_and_unknown_lanes_warn(self):
        with self.env() as e:
            e.git_repo(["c1-001 (core, S, P0): A — a", "c1-002 (ui, S, P0): B — b", "c1-003 (docs, S, P1): C — c",
                        "c1-004 (docs, S, P1): D — d", "c1-005 (ops, S, P0) [tester]: E — e"])
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", e.read(e.repo, "docs/goals/cycle-1/BACKLOG.md") + "- [x] c1-006 (old, S, P0): F — DONE(abc)\n")
            rc, out = self.doctor(e, roster=LANES)
            self.has(out, "warn", "coverage: area 'docs' has 2 open items")
            self.has(out, "warn", r"coverage: lane 'bakend' \(coder2\)")
            self.assertEqual(out.count("coverage:"), 2, out)  # not core or ui, not the integrator's ops, not old
            self.assertEqual(rc, 0, out)
            rc, out = self.doctor(e)  # every builder takes any area
            self.has(out, "ok", "coverage:")

    def test_a_lane_whose_items_have_all_landed_is_not_a_typo(self):
        # A landed line reads "- [x] c1-002 DONE(sha) (ui, S, P0): ...": the area comes after the mark.
        with self.env() as e:
            e.git_repo(["c1-001 (core, S, P0): A — a"])
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", e.read(e.repo, "docs/goals/cycle-1/BACKLOG.md")
                     + "- [x] c1-002 DONE(bfba55e) (ui, S, P0): B — b\n- [x] c1-003 WONTFIX(not needed) (docs, S, P1) [stack]: C — c\n")
            rc, out = self.doctor(e, roster="lead | integrator | * | L\ncoder1 | builder | core | B\ncoder2 | builder | ui,docs | B\n@fast-gate true\n")
            self.has(out, "ok", "coverage:")
            self.hasnt(out, "typo")

    def test_without_a_roster_the_roster_checks_are_skipped(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.agents_have(e, "make", "")  # on Windows it is looked for without a roster too, and is not there
            rc, out = self.doctor(e, roster=None)
            self.has(out, "warn", "roster: ")
            self.hasnt(out, "(coverage|tools):")
            self.has(out, "ok", "backlog:")
            self.assertEqual(rc, 0, out)

    def test_push_to_a_reachable_origin_passes(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.origin(e)
            rc, out = self.doctor(e)
            self.has(out, "ok", "push:")
            self.assertEqual(rc, 0, out)

    def test_push_that_would_fail_is_reported_with_gits_reason(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            bare = self.origin(e)
            # Origin has a commit this repo doesn't: git refuses the push.
            other = os.path.join(e.tmp, "other")
            e.sh("git", "clone", "-q", "-b", "main", bare, other)
            e.sh("bash", "-c", "echo y >y && git add y && git commit -qm y && git push -q origin main", cwd=other)
            rc, out = self.doctor(e)
            self.has(out, "FAIL", r"push: .*\[rejected\] +main -> main")
            self.assertEqual(rc, 1)
            e.sh("git", "remote", "set-url", "origin", os.path.join(e.tmp, "gone.git"))
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "push: .*does not appear to be a git repository")
            self.assertEqual(rc, 1)

    def test_a_url_is_shown_without_its_login(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            for login in "me:s3cret@", "s3cret@", "me:s3@cret@":
                e.sh("git", "config", "remote.origin.url", f"https://{login}example.invalid/app.git")
                for said, status, shown in (("", 0, r"works \(https://example\.invalid/app\.git\)$"),
                                            (f"fatal: could not read Password for 'https://{login}example.invalid': no", 128, "Password for 'https://example.invalid': no;")):
                    with self.subTest(login, status=status):
                        self.fake(e, "git", f'[[ $1 != push ]] || {{ echo "{said}"; exit {status}; }}\nexec {real("git")} "$@"')
                        out = self.doctor(e)[1]
                        self.has(out, "FAIL" if status else "ok", "push: .*" + shown)
                        self.assertNotIn("cret", out)
            e.sh("git", "config", "remote.origin.url", "ssh://git@example.invalid/app.git")  # that is no secret, and belongs to the address
            self.fake(e, "git", f'[[ $1 != push ]] || exit 0\nexec {real("git")} "$@"')
            self.has(self.doctor(e)[1], "ok", r"push: .*\(ssh://git@example\.invalid/app\.git\)$")

    def test_the_dry_run_skips_the_pre_push_hook_and_names_a_timeout(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.origin(e)
            hook = e.repo + "/.git/hooks/pre-push"
            with open(hook, "w") as f:
                f.write("#!/bin/sh\necho 'the slow test suite failed' >&2\nexit 1\n")
            os.chmod(hook, 0o755)
            rc, out = self.doctor(e)
            self.has(out, "ok", "push:")
            self.assertEqual(rc, 0, out)
            self.no_answer(e, "--dry-run")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "push: .*failed: no answer from origin within 30 s;")
            self.assertEqual(rc, 1)

    def test_a_check_that_is_interrupted_leaves_nothing_running(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.origin(e)
            hangs = f'{PID} >"$HOME/pid"; {STAYS}'
            roster = "@" + e.write("roster", ROSTER)
            push = lambda: self.fake(e, "git", f'[[ $1 != push ]] || {{ {hangs}; }}\nexec {real("git")} "$@"')
            for check, stand_in, *command in (("push", push, "doctor", e.repo, roster), ("push", push, "start", e.repo, "Build it", roster),
                                              ("python", lambda: self.agents_have(e, PYTHON3, hangs), "doctor", e.repo, roster)):  # it is asked before the push
                stand_in()
                for sig in SIGNALS:
                    with self.subTest(command[0], check=check, sig=sig):
                        p = subprocess.Popen([e.T, *command], cwd=e.repo, env=e.env,
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        self.addCleanup(p.kill)
                        e.until(lambda: e.read(e.home, "pid").strip(), 60, "the check to run")
                        pid = e.read(e.home, "pid").strip()
                        os.remove(e.home + "/pid")
                        tell(p, sig)  # the program alone
                        self.assertEqual(p.wait(30), 128 + sig)
                        self.assertFalse(alive(pid))
                if command[0] == "start":  # nothing was recorded, and nothing holds the autopilot
                    self.assertEqual(os.listdir(e.home + "/.omp/auto-team/app"), [".lock"] if WINDOWS else [])

    @linux("links need a right on Windows that few have")
    def test_a_roster_path_through_a_link(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            os.makedirs(e.tmp + "/there/sub")
            os.symlink(e.tmp + "/there/sub", e.tmp + "/link")
            e.write("there/roster", ROSTER + "@needs no-such-tool-a\n")
            e.write("roster", ROSTER)
            r = e.team("doctor", e.repo, "@link/../roster", check=False, cwd=e.tmp)
            self.has(r.stdout, "FAIL", "tools: .*no-such-tool-a")  # there/roster, as the system reads the path

    def test_a_roster_path_relative_to_another_directory(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            e.write("team.roster", LANES + "@needs no-such-tool-a\n")
            r = e.team("doctor", e.repo, "@team.roster", check=False, cwd=e.tmp)
            self.has(r.stdout, "warn", "coverage: lane 'bakend'")
            self.has(r.stdout, "FAIL", "tools: .*no-such-tool-a")
            self.hasnt(r.stdout, "roster:")
            self.assertEqual(r.returncode, 1)

    def test_a_backlog_that_cannot_be_read_fails(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            with open(e.repo + "/docs/goals/cycle-1/BACKLOG.md", "wb") as f:
                f.write("- [ ] c1-001 (core, S, P0): Café - works\n".encode("latin-1"))
            e.sh("git", "commit", "-qam", "latin-1")
            e.sh("git", "branch", "-f", "main", "HEAD")
            # Python decodes stdin strictly in an ordinary UTF-8 locale (the tests' C.UTF-8 does not).
            rc, out = self.doctor(e, PYTHONIOENCODING="utf-8:strict")
            self.has(out, "FAIL", "backlog: could not be read")
            self.hasnt(out, "(ok|warn) +backlog:")
            self.assertEqual(rc, 1)

    def test_workflow_scope(self):
        # Pushes to https://github.com are refused without touching the network; only the scope lines matter here.
        with self.env(GIT_ALLOW_PROTOCOL="file") as e:
            e.git_repo(ITEMS)
            e.sh("git", "remote", "add", "origin", "https://github.com/example/app.git")
            e.sh("git", "config", "--global", GH_HELPER, "!/usr/bin/gh auth git-credential")
            status = "github.com\n  ✓ Logged in to github.com account x (keyring)\n  - Token: gho_****\n  - Token scopes: %s\n"
            self.fake(e, "gh", 'cat "$HOME/gh-status"')
            with open(e.home + "/gh-status", "w") as f:
                f.write(status % "'gist', 'read:org', 'repo'")
            self.hasnt(self.doctor(e)[1], "workflow scope:")  # main has no workflow files
            self.put(e, ".github/workflows/ci.yml", "on: push\n")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "workflow scope: .*gh auth refresh -s workflow")
            self.assertEqual(rc, 1)
            with open(e.home + "/gh-status", "w") as f:
                f.write(status % "'gist', 'read:org', 'repo', 'workflow'")
            self.has(self.doctor(e)[1], "ok", "workflow scope:")
            e.sh("git", "config", "--global", "--unset-all", GH_HELPER)
            self.hasnt(self.doctor(e)[1], "workflow scope:")  # another helper holds the credentials

    def test_workflow_scope_that_gh_does_not_show_warns(self):
        with self.env(GIT_ALLOW_PROTOCOL="file") as e:
            e.git_repo(ITEMS)
            self.put(e, ".github/workflows/ci.yml", "on: push\n")
            e.sh("git", "remote", "add", "origin", "https://github.com/example/app.git")
            e.sh("git", "config", "--global", GH_HELPER, "!/usr/bin/gh auth git-credential")
            self.fake(e, "gh", "echo 'You are not logged into any GitHub hosts.' >&2; exit 1")
            self.has(self.doctor(e)[1], "warn", r"workflow scope: 'gh auth status' shows no token scopes \(not logged in, or a token without scopes\), so they were not checked$")

    def test_workflow_scope_without_gh_warns(self):
        with self.env(path=self.path_without("gh"), GIT_ALLOW_PROTOCOL="file") as e:
            e.git_repo(ITEMS)
            self.put(e, ".github/workflows/ci.yml", "on: push\n")
            e.sh("git", "remote", "add", "origin", "https://github.com/example/app.git")
            e.sh("git", "config", "--global", GH_HELPER, "!/usr/bin/gh auth git-credential")
            self.has(self.doctor(e)[1], "warn", "workflow scope: .*gh")

    def test_docker_is_needed_only_for_open_stack_items(self):
        with self.env() as e:
            e.git_repo(ITEMS + ["c1-008 (core, S, P0) [stack]: Live — works"])
            self.fake(e, "docker", "echo 'Server:'; echo 'Cannot connect to the Docker daemon' >&2; exit 1")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "docker: .*Cannot connect to the Docker daemon")
            self.assertEqual(rc, 1)
            self.fake(e, "docker", "echo 'Server:'")
            rc, out = self.doctor(e)
            self.has(out, "ok", "docker:")
            self.assertEqual(rc, 0, out)
            self.fake(e, "docker", "exit 1")
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (core, S, P0): A — a\n- [x] c1-008 (core, S, P0) [stack]: Live — DONE(abc)\n")
            rc, out = self.doctor(e)
            self.hasnt(out, "docker:")
            self.assertEqual(rc, 0, out)

    def test_needed_tools(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            rc, out = self.doctor(e, roster=ROSTER + "@needs git no-such-tool-a no-such-tool-b  # the SDKs\n")
            self.has(out, "ok", "tools: .*git")
            self.has(out, "FAIL", "tools: .*no-such-tool-a")
            self.has(out, "FAIL", "tools: .*no-such-tool-b")
            self.assertEqual(out.count("tools:"), 3, out)
            self.assertEqual(rc, 1)
            rc, out = self.doctor(e, roster=ROSTER + "@needs git bash\n")
            self.assertEqual((rc, out.count("FAIL")), (0, 0), out)

    def test_the_agents_python_must_be_new_enough(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            # The agents' python3 counts, not the caller's: only theirs is old here.
            python = 'exec %s -c \'import sys; sys.version_info = %s; exec(sys.argv[1])\' "$2"'
            for version, severity in (((3, 9, 21), "FAIL"), ((2, 7, 18), "FAIL"), ((3, 10, 0), "ok"), ((3, 12, 3), "ok")):
                with self.subTest(version):
                    theirs = self.agents_have(e, PYTHON3, python % (real(sys.executable), version))
                    rc, out = self.doctor(e)
                    self.has(out, severity, "python: .*" + ".".join(map(str, version)))
                    self.assertIn(theirs, out)
                    self.assertEqual(rc, int(severity == "FAIL"), out)
                    if severity == "FAIL":
                        self.has(out, "FAIL", r"python: .*3\.10 or later.*" + (r"winget install Python\." if WINDOWS else r"~/\.local/bin/python3"))
            self.agents_have(e, PYTHON3, "exit 3")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", r"python: .*does not run \(status 3\)")
            self.assertEqual(rc, 1)

    @linux("the Python that runs the program is always on the agents' PATH there; tests/windows has its own")
    def test_agents_without_a_python(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            # The agents' PATH is fixed and ends in /usr/bin: a copy of the scripts gives them one without a python3.
            scripts = os.path.join(e.tmp, "scripts")
            shutil.copytree(e.scripts, scripts, ignore=shutil.ignore_patterns(".git", "tests", "docs"))
            budget = e.read(scripts, "agent-budget.sh")
            with open(scripts + "/agent-budget.sh", "w") as f:
                f.write(budget.replace("%h/.local/bin:/usr/local/bin:/usr/bin:/bin", "%h/.local/bin"))
            e.scripts = scripts
            rc, out = self.doctor(e)
            self.has(out, "FAIL", rf"python: there is no python3 on the agents' PATH \({e.home}/\.local/bin\)")
            self.assertEqual(rc, 1, out)

    def test_the_gate_runs_on_main_outside_the_checkout(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            roster = ROSTER.replace("@fast-gate true", f'@fast-gate {PWD} >"$HOME/gate-dir"; seq 1 7; test -f ok.txt')
            with open(e.repo + "/ok.txt", "w") as f:  # in the checkout but not on main
                f.write("x\n")
            self.hasnt(self.doctor(e, roster=roster)[1], "gate:")  # only with --gate
            rc, out = self.doctor(e, "--gate", roster=roster)
            self.has(out, "FAIL", "gate: ")
            self.assertEqual(rc, 1)
            self.assertEqual([l.strip() for l in out.splitlines() if l.strip().isdigit()], ["3", "4", "5", "6", "7"])
            where = e.read(e.home, "gate-dir").strip()
            self.assertTrue(where and where != e.repo and not os.path.exists(where), where)
            self.assertEqual(len(e.sh("git", "worktree", "list").stdout.splitlines()), 1)
            self.put(e, "ok.txt", "x\n")
            rc, out = self.doctor(e, "--gate", roster=roster)
            self.has(out, "ok", "gate: ")
            self.assertEqual(rc, 0, out)
            self.assertEqual(len(e.sh("git", "worktree", "list").stdout.splitlines()), 1)

    def test_a_worktree_that_cannot_be_made_fails_the_gate(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            hook = e.repo + "/.git/hooks/post-checkout"
            with open(hook, "w") as f:
                f.write("#!/bin/sh\necho 'one line'\necho 'no room' >&2\nexit 3\n")
            os.chmod(hook, 0o755)
            rc, out = self.doctor(e, "--gate", roster=ROSTER.replace("@fast-gate true", '@fast-gate echo x >"$HOME/gate-ran"') + ("" if WINDOWS else "@render true\n"))
            self.has(out, "FAIL", "gate: could not check out main in a temporary worktree: no room$")
            self.assertEqual((rc, out.count("FAIL")), (1, 1), out)
            self.hasnt(out, "page check:")
            self.assertFalse(os.path.exists(e.home + "/gate-ran"))
            self.assertEqual(len(e.sh("git", "worktree", "list").stdout.splitlines()), 1)

    @linux("timeout, for which a program of the test's stands in; tests/windows has its own")
    def test_the_gates_time_limit_is_the_rosters(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.fake(e, "timeout", f'echo "$*" >>"$HOME/limits"\nexec {shutil.which("timeout")} "$@"')
            self.has(self.doctor(e, "--gate")[1], "ok", "gate: ")
            self.has(self.doctor(e, "--gate", roster=ROSTER + "@gate-timeout 7\n")[1], "ok", "gate: ")
            limits = [l.split()[1] for l in e.read(e.home, "limits").splitlines() if "bash -c" in l]
            self.assertEqual(limits, ["15m", "7m"])

    def test_a_roster_that_begins_with_a_mark(self):
        """As PowerShell 5 and other Windows programs write UTF-8."""
        with self.env() as e:
            e.git_repo(ITEMS)
            r = e.team("doctor", e.repo, "@" + e.write("roster", "\ufeff" + ROSTER), check=False)
            self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)

    def test_a_bad_roster_is_refused(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            r = e.team("doctor", e.repo, "@" + e.write("roster", "lead | integrator | * | L\n"), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("roster:", r.stderr)


class Handoff(Case):
    def repo(self, e, goal="The goal.\n", **files):
        """A repository as an architect leaves it: the checkout on main, a goal beside the backlog."""
        e.git_repo(ITEMS)
        e.sh("git", "switch", "-q", "main")
        if goal:
            files = {"docs/goals/cycle-1/GOAL.md": goal, **files}
        for path, text in files.items():
            self.put_on_main(e, path, text)

    def put_on_main(self, e, path, text):
        p = os.path.join(e.repo, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        e.sh("git", "add", path)
        e.sh("git", "commit", "-qm", "edit " + path)

    def test_the_checkout_must_be_on_main_and_clean(self):
        with self.env() as e:
            self.repo(e)
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "ok", "tree: ")
            self.assertEqual(rc, 0, out)
            with open(e.repo + "/notes.txt", "w") as f:
                f.write("x\n")
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "FAIL", "tree: .*notes.txt")
            os.remove(e.repo + "/notes.txt")
            e.sh("git", "switch", "-q", "-c", "work")
            self.has(self.doctor(e, "--handoff")[1], "FAIL", "tree: the main checkout is on branch work")
            self.hasnt(self.doctor(e, "--gate")[1], "tree:")  # only with --handoff

    def test_a_backlog_without_a_goal_beside_it_fails_only_here(self):
        with self.env() as e:
            self.repo(e, goal=None)
            for flag in ((), ("--gate",)):  # a start may get its goal as text
                rc, out = self.doctor(e, *flag)
                self.assertEqual((rc, out.count("FAIL")), (0, 0), out)
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "FAIL", r"backlog format: there is no GOAL\.md beside docs/goals/cycle-1/BACKLOG\.md")
            self.assertEqual(rc, 1)

    def test_an_item_out_of_the_planners_format_fails_only_here(self):
        with self.env() as e:
            self.repo(e)
            self.put_on_main(e, "docs/goals/cycle-1/BACKLOG.md",
                             "".join(f"- [ ] {i}\n" for i in ITEMS) + "- [ ] c1-004 (core): No size and no criterion\n")
            for flag in ((), ("--gate",)):  # the team reads the line all the same
                rc, out = self.doctor(e, *flag)
                self.has(out, "warn", "backlog format: 1 open item is not in the planner's format")
                self.assertEqual((rc, out.count("FAIL")), (0, 0), out)
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "FAIL", "backlog format: line 4: c1-004 is not in the form")
            self.assertEqual(rc, 1)

    def test_the_gate_runs_with_the_agents_path(self):
        with self.env() as e:
            self.repo(e)
            self.fake(e, "only-in-my-shell", "exit 0")
            roster = ROSTER.replace("@fast-gate true", "@fast-gate only-in-my-shell")
            self.has(self.doctor(e, "--gate", roster=roster)[1], "ok", "gate: ")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "gate: ")
            self.assertIn("only-in-my-shell", e.read(e.home, ".omp/auto-team/app/handoff-gate.log"))

    def test_the_projects_own_check(self):
        with self.env() as e:
            self.repo(e, **{"check.sh": "#!/bin/bash\ntest -f spec.md || { echo 'spec.md is missing'; exit 1; }\n"})
            roster = ROSTER + "@handoff-check bash check.sh\n"
            self.hasnt(self.doctor(e, "--gate", roster=roster)[1], "handoff check:")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "handoff check: ")
            self.assertIn("spec.md is missing", out)
            self.assertIn("spec.md is missing", e.read(e.home, ".omp/auto-team/app/handoff-check.log"))
            self.put_on_main(e, "spec.md", "x\n")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "ok", "handoff check: ")
            self.assertEqual(rc, 0, out)
            self.assertNotIn("spec.md is missing", e.read(e.home, ".omp/auto-team/app/handoff-check.log"))

    def test_the_check_must_be_the_one_the_operator_wrote(self):
        with self.env() as e:
            self.repo(e, **{"check.sh": "#!/bin/bash\necho 'the work is not done'; exit 1\n"})
            roster = ROSTER + "@handoff-check ./check.sh\n"
            os.chmod(e.repo + "/check.sh", 0o755)
            e.sh("git", "update-index", "--chmod=+x", "check.sh")
            e.sh("git", "commit", "-qm", "the check can be run")
            sealed = e.sh("git", "rev-parse", "main").stdout.strip()
            os.makedirs(e.home + "/.omp/auto-team/app")
            with open(e.home + "/.omp/auto-team/app/handoff-seal", "w") as f:
                f.write(sealed + " check.sh\n")
            self.put_on_main(e, "check.sh", "#!/bin/bash\nexit 0\n")  # the architect made it pass
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "handoff check: check.sh was changed")
            self.assertEqual((rc, out.count("FAIL")), (1, 1), out)
            # Restored as the line says, it is run again.
            e.sh("git", "checkout", sealed, "--", "check.sh")
            e.sh("git", "commit", "-qm", "restore check.sh")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "handoff check: './check.sh' failed on main")
            self.assertIn("the work is not done", out)
            self.assertEqual(rc, 1)

    @linux("a python3 found on PATH; there it is the one that runs the program, by its full path")
    def test_a_backlog_check_that_stops_half_way_is_not_a_pass(self):
        with self.env() as e:
            self.repo(e)
            self.assertEqual(self.doctor(e, "--handoff")[0], 0)
            # The helper gives its first verdict and then dies, as it would on an error inside the format check.
            self.fake(e, "python3", 'case " $* " in *"team-backlog.py doctor "*) echo "ok backlog: docs/goals/cycle-1/BACKLOG.md on main has 3 open items"; '
                      'echo "Traceback (most recent call last):" >&2; exit 1 ;; esac\nexec ' + sys.executable + ' "$@"')
            for flag in ("--handoff", "--gate"):
                rc, out = self.doctor(e, flag)
                self.has(out, "FAIL", "backlog format: the check of docs/goals/cycle-1/BACKLOG.md did not finish")
                self.assertEqual(rc, 1, out)

    @linux("a python3 found on PATH; there it is the one that runs the program, by its full path")
    def test_a_backlog_check_that_dies_before_it_has_read_a_long_backlog(self):
        with self.env() as e:
            self.repo(e)
            self.put_on_main(e, "docs/goals/cycle-1/BACKLOG.md", "".join(f"- [ ] {i}\n" for i in ITEMS) + "A line of notes.\n" * 20000)  # more than a pipe holds
            self.fake(e, "python3", 'case " $* " in *"team-backlog.py doctor "*) exit 1 ;; esac\nexec ' + sys.executable + ' "$@"')
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "backlog: could not be read")
            self.has(out, "ok", "python: ")  # the checks go on
            self.assertEqual(rc, 1, out)

    def test_the_backlog_must_be_the_cycle_that_was_to_be_written(self):
        with self.env() as e:
            self.repo(e)
            os.makedirs(e.home + "/.omp/auto-team/app")
            pin = e.home + "/.omp/auto-team/app/handoff-cycle"
            with open(pin, "w") as f:
                f.write("2\n")  # cycle 1 was there before: it passes every other check
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "FAIL", "cycle: cycle 2 was to be written, and .*the newest backlog there is that of cycle 1")
            self.assertEqual((rc, out.count("FAIL")), (1, 1), out)
            self.hasnt(self.doctor(e, "--gate")[1], "cycle:")  # only with --handoff
            with open(pin, "w") as f:
                f.write("1\n")
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "ok", "cycle: ")
            self.assertEqual(rc, 0, out)


class PageCheck(Case):
    """What doctor says about the roster's @render, @render-paths and @protect lines, and --gate and --handoff running the command."""
    # Its browser: it answers the one question `team-render.py browser` asks, what it calls itself, and stays until it is ended.
    BROWSER = r"""IFS= read -r -d '' asked <&3
[[ $asked =~ \"id\":\ *([0-9]+) ]] && printf '{"id":%s,"result":{"product":"FakeChrome/1.2.3"}}\0' "${BASH_REMATCH[1]}" >&4
read -r -d '' asked <&3"""
    # The command. It says where it ran and what it was given, uses what the gate built, and then does what files in $HOME say.
    CHECK = """echo "$PWD $AUTO_TEAM_SHOTS" >>"$HOME/check-ran"
echo picture >"$AUTO_TEAM_SHOTS/page.png"
cat built.txt
echo drawn >>built.txt; echo drawn >>check.sh; echo drawn >drawn.txt
git add drawn.txt; git commit -qm "the check's own commit"
[[ ! -e $HOME/check-says ]] || cat "$HOME/check-says"
[[ ! -e $HOME/check-waits ]] || { echo $$ >"$HOME/check-pid"; exec sleep 300; }
exit "$(cat "$HOME/check-exit" 2>/dev/null || echo 0)"
"""
    GATED = ROSTER.replace("@fast-gate true", f'@fast-gate {PWD} >"$HOME/gate-ran"; echo built >built.txt')
    RENDER = GATED + "@render bash check.sh --all\n@render-paths site/\n"
    FINDING = 'app /bad.html 390 light: squeezed text: 4 words on 4 lines in a column 9 px wide: main > p "Four words drawn here"'

    def said(self, out, check):
        """The lines about one check, as (severity, text)."""
        return [(l.split()[0], l.split(": ", 1)[1]) for l in out.splitlines() if l[6:].startswith(check + ": ")]

    def set(self, e, name, text):
        with open(os.path.join(e.home, name), "w") as f:
            f.write(text)

    def repo(self, e, **files):
        """A repository with a page and the command on main; the runs' temporary files go where the test can see them."""
        e.git_repo(ITEMS)
        for path, text in {"site/index.html": "x\n", "check.sh": self.CHECK, **files}.items():
            self.put(e, path, text)
        e.env["TMPDIR"] = e.env["TEMP"] = e.env["TMP"] = os.path.join(e.tmp, "tmp")
        os.mkdir(e.env["TMPDIR"])

    def nothing_left(self, e):
        """No worktree, no temporary file, no pictures and no record of a doctor's run."""
        self.assertEqual(len(e.sh("git", "worktree", "list").stdout.splitlines()), 1)
        self.assertEqual(os.listdir(e.env["TMPDIR"]), [])
        there = os.path.join(e.repo, ".git/auto-team")
        self.assertEqual(sorted(set(os.listdir(there) if os.path.isdir(there) else []) - {"slots", ".land.lock"}), [])

    def test_a_roster_without_the_lines_is_told_nothing_of_them(self):
        with self.env() as e:
            self.repo(e)
            for flag in ((), ("--gate",), ("--handoff",)):
                _, out = self.doctor(e, *flag)
                self.hasnt(out, "(render|protect|page check):")
            self.assertFalse(os.path.exists(e.repo + "/.git/auto-team"))

    @linux("Windows has no page check")
    def test_the_command_must_be_there_to_run(self):
        with self.env() as e:
            self.repo(e, **{"tools/plain.sh": "true\n", "tools/run.sh": "true\n"})
            os.chmod(e.repo + "/tools/run.sh", 0o755)
            e.sh("git", "commit", "-qam", "one can be run")
            e.sh("git", "branch", "-f", "main", "HEAD")
            os.makedirs(e.repo + "/new")
            shutil.copy(e.repo + "/tools/run.sh", e.repo + "/new/run.sh")  # in the checkout, not on main
            for command, wrong in (
                    ("no-such-checker --all", "there is no program no-such-checker on the agents' PATH"),
                    ("/no/such/checker", "there is no program /no/such/checker"),
                    ("new/run.sh", "main has no file new/run.sh"),
                    ("tools", "there is no program tools on the agents' PATH"),
                    ("tools/plain.sh", "tools/plain.sh is on main but may not be run"),
                    ("A=1 B='x y' no-such-checker", "there is no program no-such-checker on the agents' PATH"),
                    (f"PATH={e.repo}/new no-such-checker", "there is no program no-such-checker on the agents' PATH"),
                    (f"PATH={e.repo}/new:$PATH run.sh --all", None), (f"A=1 PATH={e.repo}/new run.sh", None),
                    ("tools/run.sh --all", None), ("./tools/run.sh", None), ("bash no-such-file.sh", None), (shutil.which("env") + " true", None),
                    ("cd site && bash ../check.sh", None), ("A=1 B='x y' python3 -c 1", None),
                    ('"$HOME/check" --all', None)):  # only running it can tell
                with self.subTest(command):
                    rc, out = self.doctor(e, roster=ROSTER + f"@render {command}\n")
                    (severity, text), = self.said(out, "render")
                    self.assertEqual((severity, rc), ("FAIL", 1) if wrong else ("ok", 0), out)
                    self.assertIn(command, text)
                    self.assertIn(wrong or "at every landing", text)
                    if wrong:  # what is wrong comes first: a long command would push it out of the status
                        self.assertLess(text.index(wrong), text.index(f"'{command}'"))

    @linux("Windows has no page check")
    def test_a_program_only_the_caller_has_is_said_apart(self):
        with self.env() as e:
            self.repo(e)
            self.fake(e, "only-mine", "exit 0")
            roster = ROSTER + "@render only-mine --all\n"
            for flag in ((), ("--gate",)):
                rc, out = self.doctor(e, *flag, roster=roster)
                (fail, why), (warn, mine) = self.said(out, "render")
                self.assertEqual((fail, warn, rc), ("FAIL", "warn", 1), out)
                self.assertIn("there is no program only-mine on the agents' PATH", why)
                self.assertIn(f"your shell finds only-mine at {e.bin}/only-mine", mine)
            # The other way round nothing is wrong: the team has it.
            self.agents_have(e, "only-theirs", "exit 0")
            rc, out = self.doctor(e, "--gate", roster=ROSTER + "@render only-theirs\n")
            self.assertEqual([s for s, _ in self.said(out, "render") + self.said(out, "page check")], ["ok", "ok"], out)

    @linux("Windows has no page check")
    def test_the_browser_must_start(self):
        with self.env() as e:
            self.repo(e)
            self.fake(e, "browser", self.BROWSER)
            command = "python3 /opt/auto-omp/team-render.py check --site site"
            plain, named = f"@render {command}\n@render-paths site/\n", f"@render AUTO_TEAM_CHROME={e.bin}/browser {command}\n"
            # The agents' browser is the one that is asked for, not the one the caller's shell names.
            theirs = self.agents_have(e, "chromium", self.BROWSER)
            rc, out = self.doctor(e, roster=ROSTER + plain)
            self.assertEqual((self.said(out, "render"), rc), ([("ok", f"'{command}' runs at every landing that changes site/, and draws with {theirs} FakeChrome/1.2.3")], 0), out)
            rc, out = self.doctor(e, roster=ROSTER + plain, AUTO_TEAM_CHROME=e.bin + "/browser")
            (warn, mine), (ok, text) = self.said(out, "render")
            self.assertEqual((warn, ok, rc), ("warn", "ok", 0), out)
            self.assertIn(theirs + " FakeChrome/1.2.3", text)
            self.assertNotIn("your shell", text)
            self.assertIn(f"your shell's AUTO_TEAM_CHROME ({e.bin}/browser) is not used by the team's check", mine)
            # The command's own setting counts, as it does at a landing.
            (severity, text), = self.said(self.doctor(e, roster=ROSTER + named, AUTO_TEAM_CHROME="/nonexistent")[1], "render")
            self.assertEqual(severity, "ok", text)
            self.assertIn(e.bin + "/browser FakeChrome/1.2.3", text)
            rc, out = self.doctor(e, roster=ROSTER + f"@render AUTO_TEAM_CHROME=/nonexistent {command}\n")
            (severity, text), = self.said(out, "render")
            self.assertEqual((severity, rc), ("FAIL", 1), out)
            for words in ("the browser /nonexistent is not there", "npx playwright install chromium", "AUTO_TEAM_CHROME=<path"):
                self.assertIn(words, text)
            self.assertLess(text.index("is not there"), text.index(command))
            # A browser that only the caller's shell has is none for the team, with --gate too.
            self.agents_have(e, "chromium", "exit 1")
            for flag in ((), ("--gate",)):
                rc, out = self.doctor(e, *flag, roster=ROSTER + plain, AUTO_TEAM_CHROME=e.bin + "/browser")
                (fail, why), (warn, mine) = self.said(out, "render")
                self.assertEqual((fail, warn, rc), ("FAIL", "warn", 1), out)
                self.assertIn(theirs, why)
                self.assertIn(f"only your shell finds a browser that starts ({e.bin}/browser FakeChrome/1.2.3)", mine)
                self.assertIn(f"begin the @render line with AUTO_TEAM_CHROME={e.bin}/browser", mine)
            self.assertEqual(os.listdir(e.env["TMPDIR"]), [])
            # Ended by a signal that nobody sent to doctor (out of memory), the question is a FAIL and not the end of the checks.
            self.agents_have(e, "python3", "kill -KILL $$")
            rc, out = self.doctor(e, roster=ROSTER + "@protect site/\n" + plain)
            (severity, text), = self.said(out, "render")
            self.assertEqual((severity, rc), ("FAIL", 1), out)
            self.assertIn("ended by signal 9", text)
            self.has(out, "ok", "protect: ")
            # No browser is asked for by a command of the project's own.
            (severity, _), = self.said(self.doctor(e, roster=self.RENDER, AUTO_TEAM_CHROME="/nonexistent")[1], "render")
            self.assertEqual(severity, "ok")

    def test_paths_that_name_nothing_warn_and_those_git_refuses_fail(self):
        with self.env() as e:
            self.repo(e, **{"docs/approved/a.png": "a\n", "docs/approved/b.png": "b\n", "docs/my dir/c.png": "c\n", "ops/x.sh": "x\n"})
            for setting, check in (("protect", "protect"), ("render-paths", "render"))[:1 if WINDOWS else 2]:
                for paths, bad in (
                        ("docs/approved/ ops/", []), ("docs/*.png ops/x.sh", []), ("docs/my?dir/*", []), (":(glob)docs/**/*.png", []),
                        ("docs/desing/ ops/ docs/top.png", [("warn", "docs/desing/"), ("warn", "docs/top.png")]),
                        ("docs/my dir/", [("warn", "docs/my"), ("warn", "dir/")]),
                        ("ops/ # the scripts", [("warn", "# the scripts")]),
                        ("ops/ /docs/approved/", [("FAIL", "/docs/approved/")]),
                        (e.repo + "/ops/", [("FAIL", e.repo + "/ops/")]),  # git takes it here, and in no other checkout
                        ("../ops ops/", [("FAIL", "../ops")]), (":(nonsense)ops/", [("FAIL", ":(nonsense)ops/")])):
                    with self.subTest(setting=setting, paths=paths):
                        rc, out = self.doctor(e, roster=ROSTER + ("@render bash check.sh\n" if check == "render" else "") + f"@{setting} {paths}\n")
                        said = self.said(out, check)
                        self.assertEqual([s for s, _ in said], [s for s, _ in bad] or ["ok"], out)
                        for (_, text), (_, path) in zip(said, bad):
                            self.assertIn(f"'{path}'", text)
                            self.assertIn("@" + setting, text)
                        self.assertEqual(rc, int(("FAIL" in dict(bad))), out)
            # Several lines add up, and the line says how much they cover.
            _, out = self.doctor(e, roster=ROSTER + "@protect docs/approved/\n@protect ops/\n")
            self.assertIn("3 files", self.said(out, "protect")[0][1])
            # start does not start a team that could land nothing.
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER + "@protect /ops/\n"), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, r"(?m)^FAIL +protect: .*'/ops/'.*T submit")

    @linux("Windows has no page check")
    def test_gate_runs_the_command_after_the_gate_where_it_ran(self):
        with self.env() as e:
            self.repo(e)
            self.assertEqual(self.said(self.doctor(e, roster=self.RENDER)[1], "page check"), [])  # only with --gate
            before = e.sh("git", "rev-parse", "main").stdout
            os.makedirs(e.repo + "/.git/auto-team")
            with held(e.repo + "/.git/auto-team/.land.lock"):  # a landing is in progress: doctor does not wait for it
                rc, out = self.doctor(e, "--gate", roster=self.RENDER)
            self.assertEqual(self.said(out, "page check"), [("ok", "'bash check.sh --all' finds nothing on main")], out)
            self.assertEqual(rc, 0, out)
            self.assertLess(out.index("  gate: "), out.index("  page check: "))
            (where, shots), = [l.split() for l in e.read(e.home, "check-ran").splitlines()]
            self.assertEqual(where, e.read(e.home, "gate-ran").strip())
            self.assertFalse(shots.startswith(e.repo), shots)
            self.assertEqual(e.sh("git", "rev-parse", "main").stdout, before)
            self.nothing_left(e)

    @linux("Windows has no page check")
    def test_gate_reports_findings_and_what_could_not_run(self):
        with self.env() as e:
            self.repo(e)
            self.set(e, "check-says", "".join(f"line {i}\n" for i in range(1, 5)) + self.FINDING + "\n")
            self.set(e, "check-exit", "1\n")
            rc, out = self.doctor(e, "--gate", roster=self.RENDER)
            (severity, text), = self.said(out, "page check")
            self.assertEqual((severity, rc), ("FAIL", 1), out)
            self.assertRegex(text, r"^found problems on main; .*site/.* It ran 'bash check\.sh --all' with the agents' PATH .* Its last lines:$")
            self.assertTrue(out.endswith("".join(f"      {l}\n" for l in ("line 1", "line 2", "line 3", "line 4", self.FINDING))), out)
            self.nothing_left(e)
            self.set(e, "check-exit", "2\n")
            self.set(e, "check-says", "no browser here: install one\n")
            rc, out = self.doctor(e, "--gate", roster=self.RENDER)
            (severity, text), = self.said(out, "page check")
            self.assertEqual((severity, rc), ("FAIL", 1), out)
            self.assertRegex(text, r"^could not run on main: no browser here: install one \(status 2\); .*site/.* It ran 'bash check\.sh --all' with ")
            self.nothing_left(e)
            # The limit is the gate's, 15 minutes where the roster sets none; here they are seconds.
            self.fake(e, "timeout", f'echo "$*" >>"$HOME/limits"\na=(); for x; do [[ $x =~ ^[0-9]+m$ ]] && x=1s; a+=("$x"); done\nexec {shutil.which("timeout")} "${{a[@]}}"')
            self.set(e, "check-waits", "")
            self.agents_have(e, "timeout", f'exec {e.bin}/timeout "$@"')
            self.has(self.doctor(e, "--gate", roster=self.RENDER)[1], "FAIL", "page check: could not run on main: it ran longer than 15 minutes; ")
            self.has(self.doctor(e, "--gate", roster=self.RENDER + "@gate-timeout 7\n")[1], "FAIL", "page check: could not run on main: it ran longer than 7 minutes; ")
            self.nothing_left(e)
            # What the gate did not build cannot be checked: the line says which to look at first.
            rc, out = self.doctor(e, "--gate", roster=self.RENDER.replace("echo built >built.txt", "false"))
            self.assertIn("The gate failed before it", self.said(out, "page check")[0][1])

    @linux("Windows has no page check")
    def test_a_run_that_works_ends_the_record_of_one_that_could_not(self):
        with self.env() as e:
            self.repo(e)
            record, home = e.repo + "/.git/auto-team/render-failed", e.home + "/.omp/auto-team/app"
            text = "1000\nbash old.sh\nno browser was found (status 2)\nc1-001\n"
            os.makedirs(os.path.dirname(record))
            os.makedirs(home)

            def run(status, live=self.RENDER):
                """doctor --gate with a command that ends so, for a team whose recorded roster is <live>: (the record then, the line)."""
                for path, what in ((record, text), (home + "/roster", live), (e.home + "/check-exit", f"{status}\n")):
                    with open(path, "w") as f:
                        f.write(what)
                (_, line), = self.said(self.doctor(e, "--gate", roster=self.RENDER)[1], "page check")
                return e.read(record), line
            after, line = run(0)
            self.assertEqual(after, "")
            self.assertIn("status no longer shows that it could not run", line)
            self.assertEqual(run(1)[0], "")  # it ran, and found something: that is no longer "could not run"
            self.assertEqual(run(2)[0], text)  # as the landing left it: when it began, and for what
            # A roster that is only being tried out says nothing about the command the landings run.
            self.assertEqual(run(0, ROSTER + "@render bash other.sh\n")[0], text)
            # Nor does a run that works only with what the caller's shell has.
            self.put(e, "check.sh", '[[ -n $AUTO_TEAM_CHROME ]] || { echo "no browser was found"; exit 2; }\n')
            e.env["AUTO_TEAM_CHROME"] = "/opt/chromium/chrome"
            after, line = run(0)
            self.assertEqual(after, text)
            self.assertRegex(line, r"^could not run on main: no browser was found \(status 2\); ")

    @linux("Windows has no page check")
    def test_an_interrupted_run_leaves_nothing(self):
        with self.env() as e:
            self.repo(e)
            self.set(e, "check-waits", "")
            self.fake(e, "browser", 'echo $$ >"$HOME/check-pid"; exec sleep 300')  # one that starts and never answers
            pid, gate = e.home + "/check-pid", e.home + "/gate-ran"
            browser = self.GATED + f"@render AUTO_TEAM_CHROME={e.bin}/browser python3 team-render.py check --site site\n"
            for sig, roster in ((signal.SIGINT, self.RENDER), (signal.SIGTERM, self.RENDER), (signal.SIGHUP, self.RENDER), (signal.SIGINT, browser), (signal.SIGTERM, browser)):
                with self.subTest(sig=sig, roster=roster):
                    p = subprocess.Popen([e.scripts + "/auto-team.sh", "doctor", e.repo, "@" + e.write("roster", roster), "--gate"], cwd=e.repo, start_new_session=True,
                                         env=e.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    e.until(lambda: e.read(pid).strip(), 60, "the page check, or its browser, to run")
                    check = e.read(pid).strip()
                    os.killpg(p.pid, sig)  # what Ctrl-c and a closed terminal do; the check is in a session of its own
                    self.assertNotEqual(p.wait(30), 0)
                    e.until(lambda: not os.path.exists(f"/proc/{check}"), 15, "the page check to be stopped")
                    e.until(lambda: not os.listdir(e.env["TMPDIR"]), 15, "the temporary files to go")
                    self.nothing_left(e)
                    self.assertEqual(os.path.exists(gate), roster == self.RENDER)  # nothing is run after an interruption
                    os.remove(pid)
                    if roster == self.RENDER:
                        os.remove(gate)

    def test_a_gate_that_is_interrupted_leaves_nothing(self):
        with self.env() as e:
            self.repo(e)
            roster = self.GATED.replace("@fast-gate ", f'@fast-gate {PID} >"$HOME/gate-pid"; {STAYS}; ')
            for sig in SIGNALS:
                with self.subTest(sig=sig):
                    p = subprocess.Popen([e.T, "doctor", e.repo, "@" + e.write("roster", roster), "--gate"], cwd=e.repo, env=e.env,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    self.addCleanup(p.kill)
                    e.until(lambda: e.read(e.home, "gate-pid").strip(), 60, "the gate to run")
                    gate = e.read(e.home, "gate-pid").strip()
                    tell(p, sig)  # the program alone: a service manager, a kill
                    self.assertEqual(p.wait(30), 128 + sig)
                    self.assertFalse(alive(gate))
                    self.assertEqual(os.listdir(e.env["TMPDIR"]), [])
                    self.nothing_left(e)
                    os.remove(f"{e.home}/gate-pid")

    @linux("Windows has no page check")
    def test_what_the_page_check_stages_is_not_there_for_the_handoffs_check(self):
        with self.env() as e:
            self.repo(e, **{".gitignore": "*.out\n", "docs/goals/cycle-1/GOAL.md": "The goal.\n"})
            e.sh("git", "switch", "-q", "main")
            roster = self.GATED + "@render echo x >page.out; git add -f page.out\n@handoff-check test ! -e page.out\n"  # ignored, but staged
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "ok", "page check: ")
            self.has(out, "ok", "handoff check: ")
            self.assertEqual(rc, 0, out)

    @linux("Windows has no page check")
    def test_handoff_runs_it_as_the_team_would(self):
        with self.env() as e:
            self.repo(e, **{"docs/goals/cycle-1/GOAL.md": "The goal.\n"})
            e.sh("git", "switch", "-q", "main")
            roster = self.RENDER + "@handoff-check test ! -e drawn.txt && git diff --quiet\n"  # what the page check left is not there
            log = ".omp/auto-team/app/handoff-render.log"
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.assertEqual(self.said(out, "page check"), [("ok", "'bash check.sh --all' finds nothing on main")], out)
            self.assertEqual(rc, 0, out)
            self.assertEqual([l[6:].split(":")[0] for l in out.splitlines()][-3:], ["gate", "page check", "handoff check"])
            self.assertEqual(e.read(e.home, log), "built\n")
            self.nothing_left(e)
            # With the PATH the agents get, whichever way it is run, and here all it printed is kept. The
            # fast gate has the caller's own with --gate.
            self.fake(e, "only-in-my-shell", "exit 0")
            mine = self.RENDER.replace("@render bash check.sh --all", "@render seq 1 9; only-in-my-shell").replace("@fast-gate ", "@fast-gate only-in-my-shell || exit 1; ")
            for flag, gate in (("--gate", "ok"), ("--handoff", "FAIL")):
                rc, out = self.doctor(e, flag, roster=mine)
                (severity, text), = self.said(out, "page check")
                self.assertEqual((severity, rc), ("FAIL", 1), out)
                self.assertRegex(text, r"^could not run on main: .*only-in-my-shell.*\(status 127\); .* with the agents' PATH \(")
                self.assertEqual(self.said(out, "gate")[0][0], gate, out)
            self.assertIn(e.home + "/" + log, text)
            kept = e.read(e.home, log)
            self.assertTrue(kept.startswith("1\n2\n3\n"), kept)
            self.assertIn("only-in-my-shell", kept)
            self.nothing_left(e)


class Start(Case):
    def test_start_refuses_without_a_backlog(self):
        with self.env() as e:
            self.repo_without_backlog(e)
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, r"(?m)^FAIL +backlog: ")
            self.assertIn("AUTO_TEAM_PREFLIGHT=0", r.stderr)
            # Nothing of a team exists: no record, no goal, no worktree, no agent.
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app.team"))
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/goal.md"))
            self.assertFalse(os.path.exists(e.repo + "-coder1"))
            self.assertFalse(os.path.exists(e.runs))

    def test_start_refuses_when_the_agents_python_is_too_old(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.agents_have(e, PYTHON3, "echo 3.9.21; exit 1")
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, r"(?m)^FAIL +python: .*3\.9\.21")
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app.team"))
            self.assertFalse(os.path.exists(e.runs))

    def test_a_refused_start_leaves_the_recorded_team_as_it_was(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "First goal", "@" + e.write("roster", ROSTER))
            e.team("stop", e.repo)
            r = e.team("start", e.repo, "Second goal", "@" + e.write("roster2", ROSTER + "@needs no-such-tool-a\n"), check=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stderr, r"(?m)^FAIL +tools: .*no-such-tool-a")
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/goal.md"), "First goal\n")
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/roster"), ROSTER)

    def test_a_start_over_budget_leaves_the_running_team_as_it_was(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "First goal", "@" + e.write("roster", ROSTER))
            r = e.team("start", e.repo, "Second goal", "@" + e.write("roster2", ROSTER + "# changed\n"), check=False, AUTO_AGENT_BUDGET="3")
            self.assertEqual(r.returncode, 1)
            self.assertIn("not enough agent budget", r.stderr)
            home = e.home + "/.omp/auto-team/app"
            self.assertEqual(e.read(home, "goal.md"), "First goal\n")
            self.assertEqual(e.read(home, "roster"), ROSTER)
            self.assertEqual(sorted(f for f in os.listdir(home) if f.endswith(".new")), [])
            agents = json.loads(e.team("status", e.repo, "--json").stdout)["agents"]
            self.assertNotIn("off", [a["state"] for a in agents])  # the integrator included
            e.team("stop", e.repo)

    def test_start_without_the_checks_and_doctor_on_the_recorded_team(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            e.git_repo()  # an empty backlog
            roster = "@" + e.write("roster", ROSTER + "@needs git no-such-tool-a\n")
            self.assertEqual(e.team("start", e.repo, "Build it", roster, check=False).returncode, 1)
            e.team("start", e.repo, "Build it", roster, AUTO_TEAM_PREFLIGHT="0")
            self.assertTrue(os.path.isdir(e.repo + "-coder1"))
            self.assertEqual(json.loads(e.team("status", e.repo, "--json").stdout)["counts"]["total"], 4)
            # No roster argument: the running team's roster is the one checked.
            rc, out = self.doctor(e, roster=None)
            self.has(out, "FAIL", "backlog: ")
            self.has(out, "FAIL", "tools: .*no-such-tool-a")
            self.hasnt(out, "roster:")
            self.assertEqual(rc, 1)
            e.team("stop", e.repo)

    def test_start_prints_the_warnings(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            r = e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
            self.assertRegex(r.stdout, r"(?m)^warn +push: no remote 'origin'")
            self.assertNotRegex(r.stdout, r"(?m)^ok ")
            e.team("stop", e.repo)


class RejectedPush(Case):
    def land(self, e, item):
        """Build, submit, review and land one item by hand; returns what `land` printed."""
        T, w, k = e.T, e.repo + "-coder1", e.repo + "-keeper"
        e.sh(T, "claim", item, cwd=w)
        e.sh("bash", "-c", f"git switch -q -c team/{item} main && echo x >{item} && git add {item} && git commit -qm {item}", cwd=w)
        e.sh(T, "submit", item, "n", cwd=w)
        e.sh(T, "review", cwd=k)
        e.sh("git", "switch", "-q", "-c", f"review/{item}", f"team/{item}", cwd=k)
        e.sh(T, "reviewed", item, "ok", cwd=k)
        return e.sh(T, "land", cwd=k).stdout

    def team(self, e, **origin):
        """An idle team on a repo whose origin is a bare repository; returns that repository."""
        e.git_repo(ITEMS)
        bare = self.origin(e, **origin)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
        return bare

    def reject(self, bare, on=True):
        hook = os.path.join(bare, "hooks/pre-receive")
        if not on:
            return os.remove(hook)
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho 'no pushes today' >&2\nexit 1\n")
        os.chmod(hook, 0o755)

    def alert(self, e):
        return json.loads(e.team("status", e.repo, "--json").stdout)["alert"]

    def record(self, e):
        return e.read(e.repo, ".git/auto-team/push-failed").splitlines()

    def test_a_rejected_push_shows_in_status_until_a_push_succeeds(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            bare = self.team(e)
            self.assertIsNone(self.alert(e))
            self.reject(bare)
            self.assertIn("pushing main failed", self.land(e, "c1-001"))
            a = self.alert(e)
            self.assertEqual(a["name"], "push")
            self.assertRegex(a["text"], r"^main is 3 commits ahead of origin: .*pre-receive hook declined\)$")
            self.assertAlmostEqual(a["at"], time.time(), delta=60)
            self.assertRegex(e.team("status", e.repo).stdout, r"(?m)^ +problem: push: main is 3 commits ahead of origin: .*pre-receive hook declined")
            self.reject(bare, on=False)
            self.assertNotIn("pushing main failed", self.land(e, "c1-002"))
            self.assertIsNone(self.alert(e))
            self.assertNotIn("problem:", e.team("status", e.repo).stdout)
            self.assertEqual(e.sh("git", "rev-parse", "main").stdout, e.sh("git", "rev-parse", "origin/main").stdout)
            e.team("stop", e.repo)

    def test_the_alert_keeps_what_else_is_wrong(self):
        """An agent's fix hint and the autopilot's failure exist only in the alert: a rejected push must not hide them."""
        with self.env(FAKE_OMP_IDLE="1") as e:
            bare = self.team(e)
            self.reject(bare)
            self.land(e, "c1-001")
            for who in ("coder1", "coder2"):
                with open(f"{e.runs}/omp-app-{who}.failed", "w") as f:
                    f.write("auth: Invalid API key\n")
            out = e.team("status", e.repo, "--json").stdout
            a = json.loads(out)["alert"]
            both = (r"main is 3 commits ahead of origin: .*pre-receive hook declined.*coder\d: auth: Invalid API key \(and 1 more agents\)",
                    r"fix the remote.*coder\d: fix the key, then retry")
            self.assertRegex(a["text"], "^" + both[0])
            self.assertRegex(a["action"], "^" + both[1])
            line = next(l for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  problem: "))
            # Not the view on Windows, whose Python has no curses.
            view = [] if WINDOWS else [e.sh(sys.executable, "-B", e.scripts + "/team-ui.py", "--once", "--width", "600", e.write("state.json", out)).stdout]
            for shown in (line, *view):
                self.assertRegex(shown, both[0] + ".*" + both[1])
            for who in ("coder1", "coder2"):
                os.remove(f"{e.runs}/omp-app-{who}.failed")
            with open(e.home + "/.omp/auto-team/app/pilot.log", "w") as f:
                f.write("[2026-01-01T03:00:00+00:00] planning failed (see above); retrying in about 20 minutes\n")
            e.sh("bash", "-c", 'sed -i "s/^AUTOPLAN=.*/AUTOPLAN=1/" "$0"', e.home + "/.omp/auto-team/app.team")  # with it off nobody plans any more
            a = self.alert(e)
            self.assertRegex(a["text"], r"^main is 3 commits ahead of origin: .*; also autopilot: .*planning failed")
            self.assertRegex(a["action"], r"^fix the remote.*; autopilot: see .*pilot\.log$")
            e.team("stop", e.repo)

    def test_a_landing_s_push_that_fails_keeps_the_login_to_itself(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            e.sh("git", "remote", "add", "origin", "https://me:s3cret@example.invalid/app.git")
            self.fake(e, "git", f'[[ $1 != push ]] || {{ echo "fatal: unable to access \'https://me:s3cret@example.invalid/app.git/\': no"; exit 128; }}\nexec {real("git")} "$@"')
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER), AUTO_TEAM_PREFLIGHT="0", FAKE_OMP_IDLE="1")
            e.team("stop", e.repo)
            r = e.team("wontfix", e.repo, "c1-001", "no")
            self.assertIn("fatal: unable to access 'https://example.invalid/app.git/': no\n", r.stdout)
            self.assertEqual(self.record(e)[2:], ["fatal: unable to access 'https://example.invalid/app.git/': no"])

    def test_a_push_counts_as_done_when_git_says_so(self):
        """origin/main is not a branch every repository tracks: a single-branch clone, a mirror."""
        with self.env(FAKE_OMP_IDLE="1") as e:
            bare = self.team(e, fetch="+refs/heads/other:refs/remotes/origin/other")
            self.assertNotEqual(e.sh("git", "rev-parse", "-q", "--verify", "origin/main", check=False).returncode, 0)
            self.assertNotIn("pushing main failed", self.land(e, "c1-001"))
            self.assertEqual(self.record(e), [])
            self.assertIsNone(self.alert(e))
            self.assertEqual(e.sh("git", "rev-parse", "main").stdout, e.sh("git", "rev-parse", "main", cwd=bare).stdout)
            e.team("stop", e.repo)

    def test_a_push_by_hand_ends_the_record_for_good(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            bare = self.team(e)
            self.reject(bare)
            self.land(e, "c1-001")
            self.assertEqual(self.record(e)[1], e.sh("git", "rev-parse", "main").stdout.strip())
            self.reject(bare, on=False)
            e.sh("git", "push", "-q", "origin", "main")
            # A commit on main that nobody tried to push yet must not bring the old reason back.
            new = e.sh("git", "commit-tree", "main^{tree}", "-p", "main", "-m", "later").stdout.strip()
            e.sh("git", "update-ref", "refs/heads/main", new)
            self.assertIsNone(self.alert(e))
            self.assertEqual(self.record(e), [])
            e.team("stop", e.repo)

    def test_each_run_of_failures_has_its_own_time(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            bare = self.team(e)
            path = e.repo + "/.git/auto-team/push-failed"

            def backdate():
                rec = self.record(e)
                with open(path, "w") as f:
                    f.write("\n".join(["1000"] + rec[1:]) + "\n")
            self.reject(bare)
            self.land(e, "c1-001")
            backdate()
            self.land(e, "c1-002")  # still rejected: the failures began with the first
            self.assertEqual(self.record(e)[:2], ["1000", e.sh("git", "rev-parse", "main").stdout.strip()])
            self.reject(bare, on=False)
            e.sh("git", "push", "-q", "origin", "main")
            self.reject(bare)
            self.land(e, "c1-003")  # rejected again after a push that worked: a new failure
            self.assertAlmostEqual(int(self.record(e)[0]), time.time(), delta=60)
            self.assertRegex(self.alert(e)["text"], r"^main is 3 commits ahead of origin: ")
            e.team("stop", e.repo)

    def test_no_answer_is_called_that_and_the_record_ends_with_origin(self):
        with self.env(FAKE_OMP_IDLE="1") as e:
            self.team(e)
            self.no_answer(e, "-q")
            self.assertIn("pushing main failed", self.land(e, "c1-001"))
            self.assertRegex(self.alert(e)["text"], r"^main is 3 commits ahead of origin: no answer from origin within 120 s$")
            rec = e.read(e.repo, ".git/auto-team/push-failed")
            e.sh("git", "remote", "remove", "origin")
            self.assertIsNone(self.alert(e))
            self.assertEqual(self.record(e), [])
            with open(e.repo + "/.git/auto-team/push-failed", "w") as f:  # as if nobody had looked since
                f.write(rec)
            self.assertNotIn("pushing main failed", self.land(e, "c1-002"))
            self.assertEqual(self.record(e), [])
            e.team("stop", e.repo)


if __name__ == "__main__":
    unittest.main()
