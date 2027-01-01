"""What landing does that no other test covers."""
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, WINDOWS, Env, TeamCase, fake_program, full, held, item, linux, real, tell, until_there  # noqa: E402


class Landing(TeamCase, unittest.TestCase):
    def test_the_autopilot_sees_a_heavy_command(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        T = e.T
        p = subprocess.Popen([T, "heavy", "sh", "-c", "echo up; exec sleep 30"], cwd=e.repo, env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(tell, p)  # which ends the sleep too
        self.assertEqual(p.stdout.readline(), "up\n")
        ask = "import os, sys; sys.path.insert(0, sys.argv[1]); from autoteam import batch; print(batch.busy_with(int(sys.argv[2])))"
        said = e.sh(sys.executable, "-c", ask, ROOT, str(os.getpid())).stdout
        if WINDOWS:  # python's path comes first there, and the line is cut after 80 letters
            self.assertEqual(said, f"{sys.executable} {e.SELF.removeprefix('python ')} heavy sh -c echo up; exec sleep 30 "[:80] + "\n")
        else:
            self.assertRegex(said, r"auto-?team\S* heavy")

    def test_the_backlog_is_found_below_the_top_of_a_checkout(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core") + " needs: c1-001"])
        below = f"{e.repo}-coder1/src"
        os.mkdir(below)
        T = e.T
        self.assertIn("c1-001", e.sh(T, "todo", cwd=below).stdout)
        r = e.sh(T, "claim", "c1-002", cwd=below, check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("c1-002 needs c1-001, not DONE on main yet", r.stderr)

    def test_of_an_agent_named_twice_the_last_line_counts(self):
        e = self.team("coder1 | builder | core | Coder\n", [item(1, "core")])
        with open(f"{e.home}/.omp/auto-team/app/roster", "a") as f:
            f.write("coder1 | reviewer | docs | Reads\n")
        ask = "import sys; sys.path.insert(0, sys.argv[1]); from autoteam import gitrepo, roster; t = roster.team(gitrepo.here()); print(t.kind, t.lanes)"
        self.assertEqual(e.sh(sys.executable, "-c", ask, ROOT, cwd=f"{e.repo}-coder1").stdout, "reviewer docs\n")

    def test_a_change_to_the_backlog_leaves_every_other_line_as_it_was(self):
        for lines in (b"- [ ] c1-001 (core, S, P0): One \xe2\x80\x94 works\r\n- [ ] c1-002 (core, S, P0): Two \xff \xe2\x80\x94 works\r\nnotes\x0c more\r\n",
                      b"- [ ] c1-001 (core, S, P0): One \xe2\x80\x94 works\n- [ ] c1-002 (core, S, P0): Two \xe2\x80\x94 works"):
            with self.subTest(lines=lines):
                e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
                e.sh("git", "config", "core.autocrlf", "false")  # Git for Windows' own would change the line ends before the program sees them
                f = "docs/goals/cycle-1/BACKLOG.md"
                with open(f"{e.repo}/{f}", "wb") as out:
                    out.write(lines)
                e.sh("bash", "-c", "git add -A && git commit -qm odd && git update-ref refs/heads/main HEAD")
                main = lambda: subprocess.run(["git", "show", f"main:{f}"], cwd=e.repo, env=e.env, capture_output=True, check=True).stdout
                e.team("wontfix", e.repo, "c1-001", "no")
                closed = lines.replace(b"- [ ] c1-001 (", b"- [x] c1-001 WONTFIX(no) (")
                self.assertEqual(main(), closed)
                e.team("add", e.repo, "core, S, P1: New — it works")
                end = b"" if closed.endswith(b"\n") else b"\n"
                added = closed + end + "- [ ] c1-003 (core, S, P1): New — it works\n".encode()
                self.assertEqual(main(), added)
                self.run_as(e, "lead", "land-batch", "c1-003")
                self.assertEqual(re.sub(rb" DONE\(\w+\)", b"", main()), added.replace(b"[ ] c1-003", b"[x] c1-003"))

    def test_of_two_repositories_with_one_name_the_recorded_one_is_steered(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        other = f"{e.tmp}/other/app"
        e.sh("git", "clone", "-q", e.repo, other)
        e.team("add", other, "core, S, P1: New — it works", cwd=other)
        self.assertIn("c1-002", e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout)
        self.assertIn("c1-002", e.read(e.repo, ".git/auto-team/inbox-coder1.md"))
        self.assertFalse(os.path.exists(f"{other}/.git/auto-team"))

    def test_wontfix_takes_its_reason_as_one_argument(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        r = e.team("wontfix", e.repo, "c1-001", "not", "wanted", check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn('wontfix <repo> <item> "<reason>"', r.stderr)

    @linux("a signal only Linux has")
    def test_wontfix_gives_the_claim_back_when_it_is_cut_short(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core")])
        claims = lambda: os.listdir(f"{e.repo}/.git/auto-team/claims")
        # Whoever reads what it says has gone (| head).
        reader, writer = os.pipe()
        os.close(reader)
        r = subprocess.run([f"{e.scripts}/auto-team.sh", "wontfix", e.repo, "c1-001", "no"], cwd=e.repo, env=e.env, stdout=writer, stderr=subprocess.PIPE, text=True)
        os.close(writer)
        self.assertEqual((r.returncode, r.stderr, claims()), (-signal.SIGPIPE, "", []))
        # A signal while it pushes: the push goes on without it.
        origin, up, go = (f"{e.tmp}/{n}" for n in ("origin.git", "up", "go"))
        e.sh("git", "init", "-q", "--bare", origin)
        e.sh("git", "remote", "add", "origin", origin)
        hook = f"{e.repo}/.git/hooks/pre-push"
        with open(hook, "w") as f:
            f.write(f"#!/bin/sh\n: >{up}\n{until_there(go)}\n")
        os.chmod(hook, 0o755)
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "wontfix", e.repo, "c1-002", "no"], cwd=e.repo, env=e.env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: open(go, "w").close())  # it ends the hook
        e.until(lambda: os.path.exists(up), 20, "the push to start")
        self.assertEqual(claims(), ["c1-002"])
        p.terminate()
        self.assertIn(p.wait(20), (143, -signal.SIGTERM))
        self.assertEqual(claims(), [])
        open(go, "w").close()
        main = e.sh("git", "rev-parse", "main").stdout
        e.until(lambda: e.sh("git", "rev-parse", "main", cwd=origin, check=False).stdout == main, 20, "main at origin")

    def held(self, e):
        return os.listdir(f"{e.repo}/.git/auto-team/claims")

    def slow_git(self, e, command, script):
        """An environment whose git runs a script (bash) before that one of its commands."""
        d = f"{e.tmp}/git-first"
        os.mkdir(d)
        fake_program(f"{d}/git", f'#!/bin/bash\nif [[ $1 == {command} ]]; then\n{script}\nfi\nexec {real("git")} "$@"\n')
        return {**e.env, "PATH": f"{d}{os.pathsep}{e.env['PATH']}"}

    @linux("ulimit, umask and file modes")
    def test_a_claim_whose_owner_cannot_be_written_is_no_claim(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        for where, argv in ((e.repo, ("wontfix", e.repo, "c1-001", "no")), (f"{e.repo}-coder1", ("claim", "c1-001"))):
            with self.subTest(argv[0]):  # no file may get any content, as on a full disk
                r = e.sh("bash", "-c", 'ulimit -f 0; exec "$0" "$@"', f"{e.scripts}/auto-team.sh", *argv, cwd=where, check=False)
                self.assertEqual((r.returncode, r.stdout, self.held(e)), (1, "", []))
                self.assertIn("File too large", r.stderr)

    @linux("ulimit, umask and file modes")
    def test_a_review_whose_owner_cannot_be_written_is_not_taken(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core")])
        self.granted(e, "coder1", "c1-001")
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m one", cwd=f"{e.repo}-coder1")
        self.assertEqual(self.run_as(e, "coder1", "submit", "c1-001", "made it").returncode, 0)
        r = e.sh("bash", "-c", 'ulimit -f 0; exec "$0" review', f"{e.scripts}/auto-team.sh", cwd=f"{e.repo}-coder2", check=False)
        self.assertEqual((r.returncode, r.stdout, os.listdir(f"{e.repo}/.git/auto-team/reviewing")), (1, "", []))
        self.assertIn("File too large", r.stderr)

    def test_wontfix_told_to_end_while_it_takes_the_claim_leaves_none(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        # TERM before the nth line of the package that runs between the start of cleaning_up and the look at the queue.
        code = """import os, signal, sys
sys.path.insert(0, sys.argv[1])
from autoteam import board, steering
n, counting = int(sys.argv[3]), False
def trace(frame, event, _):
    global n, counting
    code = frame.f_code
    if not code.co_filename.startswith(os.path.join(sys.argv[1], "autoteam", "")):
        return None
    if event == "call" and code.co_name in ("cleaning_up", "entry"):
        counting = code.co_name == "cleaning_up"
        if not counting:
            print("taken", os.listdir(sys.argv[2] + "/.git/auto-team/claims"), flush=True)
            os._exit(0)
    if counting and event == "line":
        n -= 1
        if n == 0:
            signal.raise_signal(signal.SIGTERM)
    return trace
sys.settrace(trace)
steering.wontfix(sys.argv[2], "c1-001", "no")
"""
        left = []
        for n in range(1, 500):
            r = e.sh(sys.executable, "-c", code, ROOT, e.repo, str(n), check=False)
            if r.returncode == 0:
                break
            self.assertIn(r.returncode, (143, 3 if WINDOWS else -signal.SIGTERM), r.stderr)  # 3: nobody handles it there yet
            if self.held(e):
                left.append(n)
                shutil.rmtree(f"{e.repo}/.git/auto-team/claims/c1-001")
        self.assertEqual(left, [])
        self.assertEqual(r.stdout, "taken ['c1-001']\n")
        self.assertGreater(n, 20)

    def test_wontfix_told_to_end_waits_for_the_git_that_moves_main(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        up, go = f"{e.tmp}/up", f"{e.tmp}/go"
        env = self.slow_git(e, "update-ref", f": >{up}; {until_there(go)}")
        p = subprocess.Popen([e.T, "wontfix", e.repo, "c1-001", "no"], cwd=e.repo, env=env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: open(go, "w").close())  # before that wait: it ends git
        e.until(lambda: os.path.exists(up), 20, "git to start")
        tell(p)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)
        self.assertEqual(self.held(e), ["c1-001"])
        open(go, "w").close()
        self.assertEqual((p.wait(20), self.held(e)), (143, []))
        self.assertIn("c1-001 WONTFIX(no)", e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout)

    def test_a_git_that_ends_before_it_has_read_the_backlog_is_reported(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core", rest="works " * 50000)])  # more than a pipe holds
        r = subprocess.run([e.T, "add", e.repo, "core, S, P1: New — it works"], cwd=e.repo, capture_output=True, text=True,
                           env=self.slow_git(e, "hash-object", "exit 1"))
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("nothing was added; run it again", r.stderr)

    @linux("a signal only Linux has")
    def test_a_second_interruption_does_not_cut_the_clean_up_short(self):
        e = self.team("coder1 | builder | * | Coder\n@fast-gate trap '' TERM; echo $$ >$HOME/gate; exec sleep 60\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch")
        before = e.sh("git", "worktree", "list").stdout
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "land-commit", e.repo, "op"], cwd=e.repo, env=e.env, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        gate = os.path.join(e.home, "gate")
        e.until(lambda: e.read(gate).strip(), 20, "the gate to start")
        for _ in range(3):  # the gate ignores TERM, so its end takes 10 s: time for more of them
            p.send_signal(signal.SIGINT)
            time.sleep(0.5)
        err = p.communicate(timeout=40)[1]
        self.assertEqual((p.returncode, err), (130, ""))
        self.assertFalse(os.path.exists(f"/proc/{e.read(gate).strip()}"))
        self.assertEqual(e.sh("git", "worktree", "list").stdout, before)
        self.assertEqual([d for d in os.listdir(e.home) if "-land." in d], [])

    def hook(self, e, name, script):
        f = f"{e.repo}/.git/hooks/{name}"
        with open(f, "w") as out:
            out.write(f"#!/bin/sh\n{script}\n")
        os.chmod(f, 0o755)

    def test_land_commit_told_to_end_while_it_pushes_keeps_the_checkout_until_the_push_has_ended(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        origin, up, go = (f"{e.tmp}/{n}" for n in ("origin.git", "up", "go"))
        e.sh("bash", "-c", 'git init -q --bare "$0" && git remote add origin "$0" && git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch', origin)
        self.hook(e, "pre-push", f"pwd >{up}.new; mv {up}.new {up}\n{until_there(go)}\ngit rev-parse --show-toplevel >{up}")
        p = subprocess.Popen([e.T, "land-commit", e.repo, "op", "--no-gate"], cwd=e.repo, env=e.env, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: open(go, "w").close())  # it ends the hook
        e.until(lambda: os.path.exists(up), 20, "the push to start")
        checkout = e.read(up).strip().replace("\\", "/")
        self.assertTrue(checkout.startswith(f"{full(e.repo)}-land."), checkout)
        tell(p)
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)
        self.assertTrue(os.path.exists(f"{checkout}/.git"))
        open(go, "w").close()
        self.assertEqual((p.wait(20), e.read(up).strip(), os.path.exists(checkout)), (143, checkout, False))
        self.assertEqual(e.sh("git", "rev-parse", "main", cwd=origin).stdout, e.sh("git", "rev-parse", "main").stdout)

    @linux("it looks at what the hook leaves through /proc")
    def test_land_commit_does_not_wait_for_what_a_hook_of_its_merge_leaves_behind(self):
        e = self.team("coder1 | builder | * | Coder\n@fast-gate stat -c %a .env >$HOME/mode\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch && echo KEY=1 >.env && chmod 600 .env")
        self.hook(e, "post-merge", 'sleep 60 & echo $! >"$HOME/left"; echo "$PWD" >"$HOME/where"')
        e.team("land-commit", e.repo, "op")
        left = int(e.read(e.home, "left"))
        self.addCleanup(subprocess.run, ["kill", str(left)], stderr=subprocess.DEVNULL)
        self.assertEqual(e.read(f"/proc/{left}/cmdline"), "sleep\0" + "60\0")
        self.assertIn("-land.", e.read(e.home, "where"))
        self.assertEqual(e.read(e.home, "mode"), "600\n")  # the .env is a secret

    @linux("ulimit, umask and file modes")
    def test_the_checkout_of_land_commit_goes_as_far_as_it_can(self):
        gate = "mkdir -p shut/x; echo 1 >shut/x/f; chmod 555 shut/x; [ ! -e $HOME/stay ] || { : >$HOME/up; exec sleep 60; }"
        e = self.team(f"coder1 | builder | * | Coder\n@fast-gate {gate}\n", [item(1, "core")])
        self.addCleanup(lambda: e.sh("chmod", "-R", "u+w", e.home))  # else the test's own directory stays
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch && echo KEY=1 >.env")
        before = e.sh("git", "worktree", "list").stdout
        for told, status in ((True, 143), (False, 0)):
            with self.subTest(told_to_end=told):
                stay, up = f"{e.home}/stay", f"{e.home}/up"
                open(stay, "w").close() if told else os.remove(stay)
                p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "land-commit", e.repo, "op"], cwd=e.repo, env=e.env, start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.addCleanup(p.kill)
                if told:
                    e.until(lambda: os.path.exists(up), 20, "the gate to start")
                    p.terminate()
                err = p.communicate(timeout=40)[1]
                checkout, = (f"{e.home}/{d}" for d in os.listdir(e.home) if "-land." in d)
                left = sorted(os.path.relpath(os.path.join(d, n), checkout) for d, dirs, files in os.walk(checkout) for n in dirs + files)
                self.assertEqual((p.returncode, left), (status, ["shut", "shut/x", "shut/x/f"]))
                self.assertEqual(err, f"auto-team: cannot remove {checkout}/shut/x/f: Permission denied\n")
                self.assertEqual(e.sh("git", "worktree", "list").stdout, before)
                e.sh("bash", "-c", 'chmod -R u+w "$0" && rm -r "$0"', checkout)

    def hand_in(self, e, who, n):
        """An item built by who and reviewed by the gatekeeper."""
        T, i = e.T, f"c1-00{n}"
        e.sh("bash", "-c", f'git switch -q -c team/{i} main && echo {n} >{n} && git add {n} && git commit -qm {n} && "$0" submit {i} x', T, cwd=f"{e.repo}-{who}")
        e.sh("bash", "-c", f'"$0" review && git switch -q -c review/{i} team/{i} && "$0" reviewed {i} ok', T, cwd=f"{e.repo}-keeper")

    def on_main(self, e, name):
        """A commit on main that adds a file. Returns it."""
        e.sh("bash", "-c", 'git switch -q --detach main && echo theirs >"$0" && git add "$0" && git commit -qm "$0" && git update-ref refs/heads/main HEAD && git switch -q team/batch', name)
        return e.sh("git", "rev-parse", "main").stdout

    def test_a_landing_says_what_it_does_while_it_does_it(self):
        e = self.team(f"coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate {until_there('$HOME/go')}\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        p = subprocess.Popen([e.T, "land"], cwd=f"{e.repo}-keeper", env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        self.addCleanup(e.write, "h/go", "")  # else a gate that outlives a failed test runs for ever
        said = []
        reader = threading.Thread(target=lambda: said.append(p.stdout.readline()), daemon=True)
        reader.start()
        reader.join(15)
        self.assertTrue(said, "nothing said while the gate runs")
        self.assertIn("running the fast gate", said[0])
        e.write("h/go", "")
        self.assertIn("LANDED: c1-001", p.communicate(timeout=30)[0])

    def test_two_landings_at_once_go_one_after_the_other_whichever_program_runs(self):
        old = os.environ.get("OLD_TEAM") or None
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate echo in >>$HOME/gates; sleep 2; echo out >>$HOME/gates\n",
                      [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        self.hand_in(e, "coder1", 2)
        new = e.T
        ps = [subprocess.Popen([T, "land", "--only", i], cwd=where, env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
              for T, i, where in ((old or new, "c1-001", f"{e.repo}-keeper"), (new, "c1-002", e.repo))]
        out = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0], out)
        self.assertEqual(e.read(e.home, "gates").split(), ["in", "out"] * 2)
        self.assertEqual(sum("waiting for the landing lock" in o for o in out), 1, out)
        self.assertEqual(e.sh("git", "show", "main:1", "main:2").stdout, "1\n2\n")

    def test_a_landing_that_cannot_go_to_main_leaves_main_alone(self):
        # Merged onto whatever the checkout is at, the item would land without what main has gained since.
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate true\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        main = self.on_main(e, "notes")
        with open(f"{e.repo}-keeper/notes", "w") as f:
            f.write("mine\n")
        r = self.run_as(e, "keeper", "land")
        self.assertEqual(e.sh("git", "rev-parse", "main").stdout, main, r.stdout)
        self.assertEqual((r.returncode, r.stdout, e.read(f"{e.repo}-keeper/notes")), (1, "", "mine\n"))
        self.assertRegex(r.stderr, r"(?s)would be overwritten by checkout:\s+notes\n.*\nauto-team: this checkout cannot go to \w+: git's error above says .*run T land again\.\n\Z")
        self.assertEqual(os.listdir(f"{e.repo}/.git/auto-team/ready")[0].partition("-")[2], "c1-001")
        os.remove(f"{e.repo}-keeper/notes")
        self.assertIn("LANDED: c1-001", self.run_as(e, "keeper", "land").stdout)
        self.assertEqual(e.sh("git", "show", "main:1", "main:notes").stdout, "1\ntheirs\n")

    def test_a_landing_ends_when_the_gate_or_the_check_leaves_the_checkout_stuck(self):
        stick = ': >"$(git rev-parse --absolute-git-dir)/index.lock"'
        for gate, stuck in ((f"@fast-gate {stick}; false\n@gate-retries 0\n", "the fast gate failed 1 times with c1-001 c1-002"),
                            (f"@fast-gate true\n@render {stick}\n", "the fast gate passed; running the page check")):
            with self.subTest(gate):
                if "@render" in gate and WINDOWS:
                    self.skipTest("Linux only: Windows has no page check")
                e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n" + gate, [item(1, "core"), item(2, "core")])
                self.hand_in(e, "coder1", 1)
                self.hand_in(e, "coder1", 2)
                main = e.sh("git", "rev-parse", "main").stdout
                r = self.run_as(e, "keeper", "land")
                self.assertEqual((r.returncode, e.sh("git", "rev-parse", "main").stdout), (1, main), r.stdout)
                self.assertIn(stuck, r.stdout.splitlines()[-1])
                self.assertRegex(r.stderr, r"(?s)index\.lock.*\nauto-team: this checkout cannot go to ")
                self.assertEqual(len(os.listdir(f"{e.repo}/.git/auto-team/ready")), 2)

    def test_a_gate_that_rewrites_a_file_of_the_group_hides_no_culprit(self):
        # Git would not leave the merge that has the file while the gate's changes to it are there.
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@gate-retries 0\n@fast-gate echo built >1; [ ! -e 2 ]\n",
                      [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        self.hand_in(e, "coder1", 2)
        r = self.run_as(e, "keeper", "land")
        self.assertEqual((r.returncode, r.stderr), (1, ""), r.stdout)
        self.assertIn("LANDED: c1-001", r.stdout)
        self.assertIn("FAILED: c1-002 fails the fast gate alone", r.stdout)
        self.assertEqual(e.sh("git", "show", "main:1").stdout, "1\n")
        # One for each of the two gates that failed, also when both began in the same second.
        self.assertEqual((len(self.patches(e)), r.stdout.count("put aside")), (2, 2), r.stdout)

    KEEPER = "coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@gate-retries 0\n"
    WAITS = f": >$HOME/up; {until_there('$HOME/go')}; "

    def patches(self, e):
        return sorted(f for f in os.listdir(f"{e.repo}/.git/auto-team") if f.endswith(".patch"))

    def bytes_of(self, *parts):
        with open(os.path.join(*parts), "rb") as f:
            return f.read()

    def edit_while_it_waits(self, e, edits, before=""):
        """T land by the keeper, whose tracked files somebody edits while the gate waits. Returns its status and what it said."""
        p = subprocess.Popen(["bash", "-c", before + 'exec "$0" land', e.T], cwd=f"{e.repo}-keeper", env=e.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.kill)
        self.addCleanup(e.write, "h/go", "")  # else a gate that outlives a failed test runs for ever
        e.until(lambda: os.path.exists(f"{e.home}/up"), 20, "the gate to start")
        for name, text in edits.items():
            with open(f"{e.repo}-keeper/{name}", "wb") as f:
                f.write(text)
        e.write("h/go", "")
        out, err = p.communicate(timeout=60)
        return p.returncode, out, err

    def test_an_edit_made_while_a_gate_runs_that_fails_is_put_aside_and_comes_back(self):
        odd = "it's an odd $(näme)" if WINDOWS else "it's an\n\udcff \"odd\" $(name)"  # there a name has no quote, no line end, and is always text
        edits = {"notes": b"theirs\nmine \xff \r\n", odd: b"\0\xfe\n"}
        for leaves in ("false", "{ git switch -q --detach main; false; }"):  # the edits, or those and the checkout on another commit
            with self.subTest(leaves):
                e = self.team(self.KEEPER + f"@fast-gate {self.WAITS}[ ! -e 2 ] || {leaves}\n", [item(1, "core"), item(2, "core")])
                self.hand_in(e, "coder1", 1)
                self.hand_in(e, "coder1", 2)
                for name in edits:
                    self.on_main(e, name)
                for setting in ("diff.noprefix=true", "color.ui=always", "diff.external=false", "apply.whitespace=error"):  # the user's own
                    e.sh("git", "config", *setting.split("="))
                status, out, err = self.edit_while_it_waits(e, edits)
                self.assertEqual((status, err), (1, ""), out)
                self.assertIn("LANDED: c1-001", out)
                self.assertIn("FAILED: c1-002 fails the fast gate alone", out)
                self.assertEqual(e.sh("git", "status", "--porcelain", cwd=f"{e.repo}-keeper").stdout, "")
                said, = (l for l in out.splitlines() if "put aside" in l)
                patch, = self.patches(e)
                self.assertRegex(patch, r"\Aland-\d+\.patch\Z")
                self.assertIn(f"{full(e.repo)}/.git/auto-team/{patch}", said)
                self.assertIn("notes", said)
                self.assertIn("If you changed nothing there yourself, leave it.", said)
                e.sh("bash", "-c", said[said.index("git -C "):], cwd=e.tmp)
                back = {name: self.bytes_of(f"{e.repo}-keeper", name) for name in edits}
                if WINDOWS:  # git makes every line end CRLF there, as it is set
                    back, edits = ({name: text.replace(b"\r\n", b"\n") for name, text in files.items()} for files in (back, edits))
                self.assertEqual(back, edits)

    @linux("Windows has no page check")
    def test_an_edit_made_before_a_page_check_is_put_aside_however_the_check_ends(self):
        for ends in (0, 1, 3):
            with self.subTest(ends):
                e = self.team(self.KEEPER + f"@fast-gate {self.WAITS}\n@render exit {ends}\n", [item(1, "core")])
                self.hand_in(e, "coder1", 1)
                self.on_main(e, "notes")
                status, out, err = self.edit_while_it_waits(e, {"notes": b"mine\n"})
                self.assertEqual((status, err), (int(ends > 0), ""), out)
                said, = (l for l in out.splitlines() if "put aside" in l)
                self.assertEqual(len(self.patches(e)), 1)
                e.sh("bash", "-c", said[said.index("git -C "):], cwd=e.tmp)
                self.assertEqual(self.bytes_of(f"{e.repo}-keeper", "notes"), b"mine\n")

    @linux("ulimit, umask and file modes")
    def test_an_edit_that_cannot_be_put_aside_stays_and_ends_the_landing(self):
        e = self.team(self.KEEPER + f"@fast-gate {self.WAITS}false\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        self.on_main(e, "notes")
        mine = b"a line of mine\n" * 20000
        status, out, err = self.edit_while_it_waits(e, {"notes": mine}, before="ulimit -f 64; ")  # KiB: as on a full disk
        self.assertEqual((status, self.bytes_of(f"{e.repo}-keeper", "notes") == mine, self.patches(e)), (1, True, []), out)
        self.assertRegex(err, r"\Aauto-team: .*File too large.*\n\Z")
        self.assertNotIn("put aside", out)

    def test_an_edit_made_while_a_landing_waits_for_its_turn_ends_it(self):
        e = self.team(self.KEEPER + "@fast-gate false\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        self.on_main(e, "notes")
        e.sh("git", "switch", "-q", "--detach", "main", cwd=f"{e.repo}-keeper")
        with held(f"{e.repo}/.git/auto-team/.land.lock"):
            p = subprocess.Popen([e.T, "land"], cwd=f"{e.repo}-keeper", env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(p.kill)
            self.assertIn("waiting for the landing lock", p.stdout.readline())
            with open(f"{e.repo}-keeper/notes", "w") as f:
                f.write("mine\n")
        out = p.communicate(timeout=30)[0]
        self.assertEqual((p.returncode, out), (1, "auto-team: commit or stash the changes in this checkout first\n"))
        self.assertEqual((e.read(f"{e.repo}-keeper/notes"), self.patches(e)), ("mine\n", []))

    def test_a_gate_that_stages_everything_does_not_take_the_agent_s_notes(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@gate-retries 0\n@fast-gate git add -A; [ ! -e 2 ]\n",
                      [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        self.hand_in(e, "coder1", 2)
        note = f"{e.repo}-keeper/note"
        with open(note, "w") as f:
            f.write("mine\n")
        r = self.run_as(e, "keeper", "land")
        self.assertEqual((r.returncode, r.stderr, e.read(note)), (1, "", "mine\n"), r.stdout)
        self.assertIn("LANDED: c1-001", r.stdout)
        self.assertIn("FAILED: c1-002 fails the fast gate alone", r.stdout)
        self.assertEqual(e.sh("git", "status", "--porcelain", cwd=f"{e.repo}-keeper").stdout, "?? note\n")
        self.assertEqual((self.patches(e), r.stdout.count("put aside")), ([], 0))  # no tracked file was changed

    @linux("Windows has no page check")
    def test_a_page_check_does_not_take_what_it_or_the_gate_has_staged(self):
        for gate, check in (("true", "git add -A"), ("git add -A", "true"), ("git add -N .", "echo built >built; git add -A")):
            with self.subTest(gate=gate, check=check):
                e = self.team(f"coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate {gate}\n@render {check}\n", [item(1, "core")])
                self.hand_in(e, "coder1", 1)
                note = f"{e.repo}-keeper/note"
                with open(note, "w") as f:
                    f.write("mine\n")
                r = self.run_as(e, "keeper", "land")
                self.assertEqual((r.returncode, r.stderr, e.read(note)), (0, "", "mine\n"), r.stdout)
                self.assertEqual(e.sh("git", "status", "--porcelain", cwd=f"{e.repo}-keeper").stdout, "?? note\n")

    def test_main_moves_only_to_a_commit_that_has_all_of_it(self):
        with Env() as e:
            e.git_repo([item(1, "core")])
            old = e.sh("git", "rev-parse", "main").stdout.strip()
            main = self.on_main(e, "notes").strip()
            code = "import sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import gitrepo\ntry:\n    gitrepo.move_main(*sys.argv[2:], 'it')\nexcept gitrepo.Stop as e:\n    print(e)"
            self.assertIn("does not have all of main", e.sh(sys.executable, "-c", code, ROOT, main, old).stdout)
            self.assertEqual(e.sh("git", "rev-parse", "main").stdout.strip(), main)

    def test_an_item_named_twice_that_conflicts_is_named_once(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate true\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        self.on_main(e, "1")
        r = e.sh(e.T, "land", "c1-001", "c1-001", cwd=f"{e.repo}-keeper", check=False, timeout=60)
        self.assertEqual((r.returncode, r.stdout.count("CONFLICT: c1-001 conflicts with main")), (1, 1), r.stdout[:2000])

    def test_a_batch_finishes_although_an_item_is_not_queued(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate true\n", [item(1, "core"), item(2, "core")])
        self.hand_in(e, "coder1", 1)
        e.sh("git", "merge", "-q", "--no-ff", "-m", "Merge c1-001", "review/c1-001")
        r = self.run_as(e, "lead", "land-batch", "c1-002", "c1-001")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("with c1-002 c1-001 DONE", r.stdout)
        self.assertEqual(os.listdir(f"{e.repo}/.git/auto-team/ready"), [])
        self.assertEqual(e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout.count("[x]"), 2)

    def test_a_batch_that_conflicts_with_main_is_told_the_teams_own_gate(self):
        e = self.team("coder1 | builder | * | Coder\n@fast-gate python -m unittest -q\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -C team/batch main && echo batch >1 && git add 1 && git commit -qm batch")
        self.on_main(e, "1")
        r = self.run_as(e, "lead", "land-batch", "c1-001")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("conflict with team/batch: git merge main, resolve, python -m unittest -q, then T land-batch again", r.stderr)

    def test_a_landing_does_not_wait_for_what_a_hook_leaves_behind(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n@fast-gate true\n", [item(1, "core")])
        self.hand_in(e, "coder1", 1)
        for name in ("post-checkout", "post-merge"):
            self.hook(e, name, f'sleep 60 & echo $! >>"$HOME/{name}"')
        self.addCleanup(lambda: subprocess.run(["bash", "-c", 'kill "$@"', "_", *e.read(e.home, "post-checkout").split(), *e.read(e.home, "post-merge").split()], stderr=subprocess.DEVNULL))
        begun = time.monotonic()
        with open(f"{e.tmp}/said", "w") as out:  # not a pipe: it would wait for them itself
            status = subprocess.run([e.T, "land"], cwd=f"{e.repo}-keeper", env=e.env, stdout=out, stderr=out, timeout=50).returncode
        self.assertEqual(status, 0, e.read(e.tmp, "said"))
        self.assertLess(time.monotonic() - begun, 40)
        self.assertTrue(e.read(e.home, "post-checkout") and e.read(e.home, "post-merge"))


class Gates(unittest.TestCase):
    def test_a_file_that_vanishes_while_its_directory_is_removed_is_in_nobody_s_way(self):
        with Env() as e:
            e.sh("bash", "-c", "mkdir -p gone/a gone/b; touch gone/a/1 gone/b/2 gone/3")
            code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import board\nunlink = os.unlink\n"
                    "def late(*a, **k):\n    unlink(*a, **k)\n    unlink(*a, **k)\nos.unlink = late\nprint(board.clear('gone'), os.path.exists('gone'))")
            self.assertEqual(e.sh(sys.executable, "-W", "error", "-c", code, ROOT).stdout, "[] False\n")

    @linux("Windows has no page check")
    def test_what_a_page_check_leaves_goes_and_nothing_else(self):
        with Env() as e:
            e.git_repo([item(1, "core")])
            e.sh("git", "switch", "-q", "--detach")
            code = "import subprocess, sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import gates\nprint(gates.leaving_nothing(sys.argv[3], lambda: subprocess.run(['sh', '-c', sys.argv[2]]).returncode))"
            # A link to a directory goes, not what it points to. A repository stays, as does a file that may not be
            # removed: that is said, and the landing goes on.
            check = "ln -s docs link; git init -q own; echo 1 >own/a; mkdir -p shut/x; echo 1 >shut/x/f; chmod 555 shut/x; echo 1 >z; exit 1"
            r = e.sh(sys.executable, "-X", "utf8", "-c", code, ROOT, check, f"{e.tmp}/land-1.log")
            os.chmod(f"{e.repo}/shut/x", 0o755)
            self.assertEqual((r.stdout, sorted(os.listdir(e.repo))), ("1\n", [".git", "docs", "own", "shut"]))
            self.assertTrue(os.path.exists(f"{e.repo}/docs/goals/cycle-1/BACKLOG.md"))
            self.assertIn("shut/x/f", r.stderr)

    def test_a_page_check_that_cannot_be_recorded_leaves_nothing_either(self):
        with Env() as e:
            e.git_repo([item(1, "core")])
            e.sh("git", "switch", "-q", "--detach")
            code = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import gates\ndef check():\n"
                    "    for f in ('new', 'docs/goals/cycle-1/BACKLOG.md'):\n        open(f, 'w').close()\n    raise OSError('the disk is full')\n"
                    "try:\n    gates.leaving_nothing(sys.argv[2], check)\nexcept OSError as e:\n    print(e)")
            self.assertRegex(e.sh(sys.executable, "-c", code, ROOT, f"{e.tmp}/land-1.log").stdout, r"\Aput aside .*\nthe disk is full\n\Z")
            self.assertEqual(e.sh("git", "status", "--porcelain").stdout, "")

    @linux("Windows has no page check")
    def test_a_finding_is_one_whatever_the_check_does_to_the_directory_of_its_pictures(self):
        with Env() as e:
            e.git_repo([item(1, "core")])
            code = ("import sys\nfrom types import SimpleNamespace as Team\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import gates, system\n"
                    "c = gates.render_check(Team(render=sys.argv[3], gate_timeout=0), sys.argv[2], sys.argv[2] + '/log', 'x', system.run_apart)\nprint(c.status, repr(c.why), bool(c.shots))")
            for check, said in (('rm -r "$AUTO_TEAM_SHOTS"; exit 1', "1 '' False\n"), ('rm -r "$(dirname "$AUTO_TEAM_SHOTS")"', "0 '' False\n"),
                                ('cd "$AUTO_TEAM_SHOTS" && mkdir a && echo p >a/p && chmod 555 a', "0 '' False\n"),
                                ('echo p >"$AUTO_TEAM_SHOTS/p"; exit 1', "1 '' True\n")):
                with self.subTest(check):
                    r = e.sh(sys.executable, "-W", "error", "-X", "utf8", "-c", code, ROOT, e.tmp, check)
                    self.assertEqual(r.stdout, said)
                    self.assertRegex(r.stderr, r"\Aauto-team: cannot remove \S+/a/p: Permission denied\n\Z" if "chmod" in check else r"\A\Z")
            e.sh("chmod", "-R", "u+w", f"{e.tmp}/shots")


class Heavy(unittest.TestCase):
    """What a command gets from T heavy, and what the program does with it on a signal."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.__exit__)
        self.e.git_repo([item(1, "core")])
        self.T = self.e.T

    def driver(self, code, *args, **options):
        """Start a program that uses the package itself."""
        return subprocess.Popen([sys.executable, "-c", "import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import system\n" + code, ROOT, *args],
                                cwd=self.e.repo, env=self.e.env, stdout=subprocess.PIPE, **{"text": True, **options})

    @linux("a signal only Linux has")
    def test_a_signal_the_caller_ignores_does_not_end_the_command(self):
        # As under nohup, and as a job in a script's background has INT.
        for sig in (signal.SIGHUP, signal.SIGINT):
            with self.subTest(sig=sig):
                p = subprocess.Popen([self.T, "heavy", "sh", "-c", "echo up; sleep 1; echo done"], cwd=self.e.repo, env=self.e.env, text=True,
                                     start_new_session=True, stdout=subprocess.PIPE, preexec_fn=lambda: signal.signal(sig, signal.SIG_IGN))
                self.assertEqual(p.stdout.readline(), "up\n")
                os.killpg(p.pid, sig)
                self.assertEqual((p.communicate(timeout=20)[0], p.returncode), ("done\n", 0))

    @linux("open files that are handed on")
    def test_the_caller_s_open_files_reach_the_command_and_no_others(self):
        def say(line):
            return self.e.sh("bash", "-c", line, self.T).stdout
        self.assertEqual(say('"$0" heavy cat <(echo x) <(echo y)'), "x\ny\n")
        self.assertEqual(say('"$0" heavy sh -c "echo z >&3" 3>f; cat f'), "z\n")
        self.assertEqual(say('"$0" heavy ls /proc/self/fd'), say("ls /proc/self/fd"))

    @linux("open files that are handed on")
    def test_a_command_does_not_get_the_lock_its_landing_holds(self):
        p = self.driver("with system.lock(sys.argv[2]) as f:\n    sys.exit(system.run_holding(f, [sys.argv[3], 'heavy', 'sh', '-c', 'ls -l /proc/self/fd; env']))",
                        f"{self.e.tmp}/the-lock", self.T)
        said = p.communicate(timeout=20)[0]
        self.assertEqual(p.returncode, 0)
        self.assertIn("HOME=", said)
        self.assertNotIn("the-lock", said)
        self.assertNotIn("AUTO_TEAM_HELD", said)

    @linux("a signal only Linux has")
    def test_a_command_that_may_not_be_signalled_is_waited_for(self):
        # One under sudo: the system refuses the kill.
        p = self.driver("def refuse(*_):\n    raise PermissionError\nos.kill = refuse\n"
                        "sys.exit(system.run_through(['sh', '-c', 'echo up; read x; exit 5']))", stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.stdout.readline(), "up\n")
        p.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        self.assertEqual((p.communicate("go\n", timeout=20)[1], p.returncode), ("", 5))

    @linux("a signal only Linux has")
    def test_a_signal_while_a_gate_starts_ends_the_gate_too(self):
        code = ("with system.cleaning_up(lambda: open(sys.argv[2], 'w').close()):\n    print('up', flush=True)\n    system.run_apart(['sleep', sys.argv[3]])")
        for n in range(30):
            cleaned, length = f"{self.e.tmp}/cleaned-{n}", f"{300 + n}.{os.getpid()}"
            self.addCleanup(subprocess.run, ["pkill", "-KILL", "-fx", f"sleep {length}"])
            with self.subTest(after_ms=n / 10):
                p = self.driver(code, cleaned, length)
                self.assertEqual(p.stdout.readline(), "up\n")
                time.sleep(n / 10000)
                p.terminate()
                p.wait(20)
                p.stdout.close()
                left = subprocess.run(["pgrep", "-fx", f"sleep {length}"], capture_output=True, text=True).stdout
                self.assertEqual((p.returncode, os.path.exists(cleaned), left), (143, True, ""))

    def shim(self, before):
        """A PATH on which python3 is a script that does something before it becomes Python, as a version manager's may be."""
        d = f"{self.e.tmp}/shim"
        os.mkdir(d)
        with open(f"{d}/python3", "w") as f:
            f.write(f'#!/bin/bash\n{before}\nexec {sys.executable} "$@"\n')
        os.chmod(f"{d}/python3", 0o755)
        return f"{d}{os.pathsep}{self.e.env['PATH']}"

    @linux("a python3 that a version manager puts first")
    def test_heavy_does_not_wait_for_a_job_of_the_shell_whose_place_it_takes(self):
        env = {**self.e.env, "PATH": self.shim("sleep 0.2")}  # this shell waits for its command, and for what else has ended
        p = subprocess.Popen(["bash", "-c", 'sleep 30 >/dev/null & echo $!; exec "$0" heavy true', self.T], cwd=self.e.repo, env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        self.addCleanup(os.kill, int(p.stdout.readline()), signal.SIGTERM)
        self.assertEqual(p.wait(10), 0)

    @linux("a python3 that a version manager puts first")
    def test_a_command_gets_the_environment_of_the_caller(self):
        # python3 may be a script of a version manager, which changes PATH and adds variables; and Python itself
        # sets LC_CTYPE when there is no locale.
        env = {**self.e.env, "PATH": self.shim('export FROM_SHIM=1 PATH="/from/shim:$PATH"'), "ODD": "\udcff\nNO=variable"}
        bare = {k: v for k, v in env.items() if k != "LANG" and not k.startswith("LC_")}

        def seen(env, *argv):
            out = subprocess.run([*argv, "env", "-0"], cwd=self.e.repo, env=env, capture_output=True, check=True).stdout
            return sorted(v for v in out.split(b"\0") if not v.startswith((b"_=", b"SHLVL=")))
        for name, given in (("a locale", env), ("no locale", bare)):
            with self.subTest(name):
                self.assertEqual(seen(given, self.T, "heavy"), seen(given, "bash", "-c", '"$@"', "bash"))


if __name__ == "__main__":
    unittest.main()
