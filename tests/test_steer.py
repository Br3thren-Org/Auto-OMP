"""The operator steering a team: add, wontfix and land-commit, with the fake omp."""
import os
import shlex
import shutil
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, WINDOWS, Env, fake_program, free, held, linux, real  # noqa: E402

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 5)]
BACKLOG = "docs/goals/cycle-1/BACKLOG.md"


class Steer(unittest.TestCase):
    def start(self, e, roster=ROSTER, items=ITEMS):
        e.git_repo(items)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", roster))

    def git(self, e, *argv, **kw):
        return e.sh("git", *argv, **kw).stdout.strip()

    def tip(self, e):
        return self.git(e, "rev-parse", "main")

    def checkouts(self, e):
        """Every worktree with what it has checked out, and the integrator's uncommitted changes."""
        return self.git(e, "worktree", "list", "--porcelain"), self.git(e, "status", "--porcelain")

    def agent(self, e, name, *argv, **kw):
        return e.sh(e.T, *argv, cwd=f"{e.repo}-{name}", **kw)

    def work(self, e, branch, name, text):
        """The operator's own work: one commit on <branch>, made on main in a clone and fetched."""
        clone = os.path.join(e.tmp, "operator-" + branch.replace("/", "-"))
        e.sh("git", "clone", "-q", e.repo, clone)
        e.sh("git", "switch", "-q", "-c", branch, "origin/main", cwd=clone)
        with open(os.path.join(clone, name), "w") as f:
            f.write(text)
        e.sh("git", "add", name, cwd=clone)
        e.sh("git", "commit", "-qm", f"operator: {name}", cwd=clone)
        e.sh("git", "fetch", "-q", clone, f"{branch}:{branch}")

    def shim(self, e, script, program="python3"):
        """A PATH whose python3 (or git) runs <script> (bash; {real} is the real one) around its calls."""
        os.makedirs(os.path.join(e.tmp, "bin"), exist_ok=True)
        there = shlex.quote(sys.executable.replace("\\", "/")) if program == "python3" else real(program)
        fake_program(os.path.join(e.tmp, f"bin/{program}"), "#!/bin/bash\n" + script.replace("{real}", there))
        return {"PATH": f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}"}

    def test_add_gives_the_next_ids_and_a_builder_sees_them(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            origin = os.path.join(e.tmp, "origin.git")
            e.sh("git", "init", "-q", "--bare", origin)
            e.sh("git", "remote", "add", "origin", origin)
            e.sh("git", "push", "-q", "origin", "main")
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
            before, held = self.tip(e), self.checkouts(e)
            r = e.team("add", e.repo, "core, S, P1: Import feeds — a feed imports twice without duplicates",
                       "ui, M, P0 [stack]: Feed page — needs: c1-005. The page lists the imported feeds")
            self.assertIn("c1-005", r.stdout)
            self.assertIn("c1-006", r.stdout)
            self.assertEqual(self.git(e, "show", "main:" + BACKLOG).splitlines()[4:], [
                "- [ ] c1-005 (core, S, P1): Import feeds — a feed imports twice without duplicates",
                "- [ ] c1-006 (ui, M, P0) [stack]: Feed page — needs: c1-005. The page lists the imported feeds"])
            self.assertEqual(self.git(e, "rev-parse", "main^"), before)
            self.assertEqual(self.git(e, "diff", "--name-only", before, "main"), BACKLOG)
            self.assertEqual(self.checkouts(e), held)
            self.assertEqual(self.git(e, "rev-parse", "main", cwd=origin), self.tip(e))
            todo = self.agent(e, "coder1", "todo").stdout
            self.assertRegex(todo, r"c1-005 +core +S P1 +Import feeds")
            self.assertNotIn("c1-006", todo)  # its needs: is still open
            for who in ("tester", "coder1", "coder2", "keeper"):  # a waiting agent wakes on its inbox
                self.assertIn("c1-005", e.read(e.repo, f".git/auto-team/inbox-{who}.md"), who)
            self.assertIn("you have messages", self.agent(e, "coder2", "wait", AUTO_TEAM_WAIT="1").stdout)
            self.assertIn("operator added c1-005 c1-006", e.read(e.repo, ".git/auto-team/log"))
            self.assertEqual(r.stderr, "")

    def test_add_numbers_past_items_the_integrator_filed_on_its_batch(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            with open(os.path.join(e.repo, BACKLOG), "a") as f:  # on team/batch, not on main yet
                f.write("- [ ] c1-007 (core, S, P0): A failure no item owns — the suite passes\n")
            e.sh("git", "commit", "-qam", "file a failure")
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
            r = e.team("add", e.repo, "core, S, P1: Mine — it works")
            self.assertEqual(r.stdout.split()[-1], "c1-008")
            self.assertEqual(self.git(e, "show", "main:" + BACKLOG).splitlines()[4:], ["- [ ] c1-008 (core, S, P1): Mine — it works"])

    def test_add_at_the_end_of_a_cycle_warns_and_leaves_finished_agents_alone(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            # The integrator has completed its goal and coder1 has failed: nobody reads their inboxes,
            # and an unread inbox would keep the autopilot from handing over to the next cycle.
            sessions = os.path.join(e.home, ".omp/agent/sessions/-app")
            if WINDOWS:  # its name there has more to it, and the fake omp has made it already
                sessions = e.sh(sys.executable, "-c", "import omp_session, os; print(omp_session.session_dir(os.getcwd()))", PYTHONPATH=e.scripts).stdout.strip()
            os.makedirs(sessions, exist_ok=WINDOWS)
            with open(os.path.join(sessions, "1.jsonl"), "w") as f:
                f.write('{"type":"mode_change","mode":"goal","data":{"goal":{"id":"g","objective":"x","status":"complete"}}}\n')
            self.assertEqual(e.omp("goal-state", e.repo).stdout.strip(), "complete")
            for run, mark in (("omp-app", "done"), ("omp-app-coder1", "failed")):
                open(f"{e.runs}/{run}.{mark}", "w").close()
            r = e.team("add", e.repo, "core, S, P1: Late — it works")
            self.assertIn("- [ ] c1-005 (core, S, P1): Late — it works", self.git(e, "show", "main:" + BACKLOG))
            self.assertRegex(r.stderr, r"warning: .*completed.*c1-005")
            self.assertIn("no next cycle is planned", r.stderr)  # the fixture's autopilot is off
            self.assertEqual(sorted(f for f in os.listdir(e.repo + "/.git/auto-team") if f.startswith("inbox-")),
                             ["inbox-coder2.md", "inbox-keeper.md"])

    def test_add_refuses_a_malformed_item_before_changing_anything(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            before = self.tip(e)
            good = "core, S, P1: Fine — it works"
            for bad in ("core, S, P1: No criterion", "core, S, P1: A short dash - it works", "core, XL, P1: Size — c",
                        "core, S, P3: Priority — c", "two words, S, P1: Area — c", "core, S, P1:  — no title",
                        "core, S, P1: No criterion — ", "core, S, P1 [live]: Tag — c", "core, S, P1: Two — lines\nhere"):
                r = e.team("add", e.repo, good, bad, check=False)
                self.assertEqual(r.returncode, 1, bad)
                self.assertIn(bad.split("\n")[0].strip(), r.stderr)
                self.assertEqual(self.tip(e), before, bad)
            # Text the backlog reader would take for the item's state or lane is not a title or criterion.
            for bad, marker in (("core, S, P1: Mark it DONE(abc) — c", "DONE("), ("core, S, P1: T — say WONTFIX(why)", "WONTFIX("),
                                ("core, S, P1: T — when BLOCKED(x) shows", "BLOCKED("), ("core, S, P1: The [tester] tag — c", "[tester]"),
                                ("core, S, P1: T — drop the [stack] tag", "[stack]")):
                r = e.team("add", e.repo, good, bad, check=False)
                self.assertEqual(r.returncode, 1, bad)
                self.assertIn(f'"{marker}" in the title or criterion', r.stderr)
                self.assertEqual(self.tip(e), before, bad)
            self.assertEqual(e.team("add", e.repo, check=False).returncode, 1)
            self.assertEqual(e.read(e.repo, ".git/auto-team/inbox-coder1.md"), "")
            # Nobody may have main checked out while it moves, as for a landing.
            e.sh("git", "switch", "-q", "main", cwd=e.repo + "-coder1")
            r = e.team("add", e.repo, good, check=False)
            self.assertIn("main is checked out in", r.stderr)
            self.assertEqual(self.tip(e), before)

    def test_add_reads_a_file_and_uses_the_newest_cycle(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            os.makedirs(e.repo + "/docs/goals/cycle-2")
            with open(e.repo + "/docs/goals/cycle-2/BACKLOG.md", "w") as f:
                f.write("# Cycle 2\n\n- [x] c2-007 DONE(abc1234) (core, S, P0): Seven — works\n- [ ] c2-003a (core, S, P0): Three — works")
            e.sh("git", "add", "docs")
            e.sh("git", "commit", "-qm", "cycle 2")
            e.sh("git", "branch", "-f", "main", "team/batch")
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
            e.team("stop", e.repo)  # steering works on a stopped team too
            items = e.write("items", "core, L, P2 [tester]: Check the stack — it answers\n\n  docs, S, P1: Write it up — the README says how  \n")
            r = e.team("add", e.repo, "@" + items, cwd=e.tmp)
            self.assertEqual(r.stdout.split()[-2:], ["c2-008", "c2-009"])
            self.assertEqual(self.git(e, "show", "main:docs/goals/cycle-2/BACKLOG.md").splitlines()[3:], [
                "- [ ] c2-003a (core, S, P0): Three — works",
                "- [ ] c2-008 (core, L, P2) [tester]: Check the stack — it answers",
                "- [ ] c2-009 (docs, S, P1): Write it up — the README says how"])
            self.assertNotIn("c2-", self.git(e, "show", "main:" + BACKLOG))
            self.assertIn("cannot read", e.team("add", e.repo, "@" + items + ".missing", check=False).stderr)

    def test_add_needs_a_backlog(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo()
            e.sh("git", "rm", "-q", BACKLOG)
            e.sh("git", "commit", "-qm", "no backlog")
            e.sh("git", "branch", "-f", "main", "team/batch")
            # start refuses a repo with no backlog unless told to go ahead
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER), AUTO_TEAM_PREFLIGHT="0")
            before = self.tip(e)
            r = e.team("add", e.repo, "core, S, P1: Fine — it works", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("BACKLOG.md", r.stderr)
            self.assertEqual(self.tip(e), before)

    def test_add_waits_for_a_landing_in_progress(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            before = self.tip(e)
            os.makedirs(e.repo + "/.git/auto-team", exist_ok=True)
            with held(e.repo + "/.git/auto-team/.land.lock"):
                p = subprocess.Popen([e.T, "add", e.repo, "core, S, P1: Later — it waits"], cwd=e.repo,
                                     env=e.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(timeout=2)
                self.assertEqual(self.tip(e), before)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
            self.assertIn("c1-005", out)
            self.assertEqual(self.git(e, "rev-parse", "main^"), before)

    def test_a_backlog_change_fails_when_main_moved_after_the_backlog_was_read(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            # Something moves main without the landing lock, right after the command has read the backlog.
            path = self.shim(e, '{real} "$@"; rc=$?\n'
                                f'[[ $1 != show || $2 != *BACKLOG.md ]] || {{real}} -C {e.repo} update-ref refs/heads/main refs/heads/op/next\nexit $rc\n', "git")
            tmp = os.path.join(e.tmp, "scratch")
            os.makedirs(tmp)
            theirs = "".join(f"- [ ] {i}\n" for i in ITEMS)
            for n, argv in enumerate((("add", e.repo, "core, S, P1: Mine — it works"), ("wontfix", e.repo, "c1-002", "mine"))):
                theirs += f"- [ ] c1-01{n} (core, S, P0): Theirs {n} — works\n"
                self.work(e, f"op/edit{n}", BACKLOG, theirs)
                e.sh("git", "branch", "-f", "op/next", f"op/edit{n}")
                r = e.team(*argv, check=False, TMPDIR=tmp, **path)
                self.assertEqual(r.returncode, 1, argv)
                self.assertIn("main moved", r.stderr)
                self.assertEqual(self.tip(e), self.git(e, "rev-parse", "op/next"))
                self.assertEqual(self.git(e, "show", "main:" + BACKLOG) + "\n", theirs)
                self.assertEqual(os.listdir(tmp), [])
                self.assertEqual(os.listdir(e.repo + "/.git/auto-team/claims"), [])

    def test_claim_is_given_back_when_the_item_was_closed_meanwhile(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            # wontfix lands between claim's look at the backlog and its taking of the claim.
            once = os.path.join(e.tmp, "once")
            path = self.shim(e, f'if [[ $* == "show main:{BACKLOG}" && ! -e {once} ]]; then\n  touch {once}; {{real}} "$@"; rc=$?\n'
                                f'  {e.T} wontfix {e.repo} c1-001 dropped >/dev/null || exit 9\n  exit $rc\nfi\nexec {{real}} "$@"\n', "git")
            r = self.agent(e, "coder1", "claim", "c1-001", check=False, **path)
            self.assertEqual(r.returncode, 1)
            self.assertIn("c1-001 is already DONE", r.stderr)
            self.assertNotIn("claimed c1-001", r.stdout)
            self.assertEqual(os.listdir(e.repo + "/.git/auto-team/claims"), [])
            self.assertIn("WONTFIX(dropped)", self.git(e, "show", "main:" + BACKLOG))
            self.assertIn("claimed c1-002", self.agent(e, "coder1", "claim", "c1-002", **path).stdout)

    def test_wontfix_hides_the_item_and_refuses_held_and_done_items(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, items=ITEMS + ["c1-005 DONE(abc1234) (core, S, P0): Item 5 — works"])
            held = self.checkouts(e)
            reason = r"replaced by c1-004 / see #12 & the \1 note"
            e.team("wontfix", e.repo, "c1-002", reason)
            self.assertEqual(self.git(e, "show", "main:" + BACKLOG).splitlines()[1],
                             f"- [x] c1-002 WONTFIX({reason}) (core, S, P0): Item 2 — works")
            self.assertEqual(self.git(e, "diff", "--name-only", "main^", "main"), BACKLOG)
            self.assertEqual(self.checkouts(e), held)
            self.assertEqual(os.listdir(e.repo + "/.git/auto-team/claims"), [])
            todo = self.agent(e, "coder1", "todo").stdout
            self.assertNotIn("c1-002", todo)
            self.assertIn("c1-001", todo)
            self.assertIn("already DONE", self.agent(e, "coder1", "claim", "c1-002", check=False).stderr)
            self.assertIn("operator marked c1-002 WONTFIX", e.read(e.repo, ".git/auto-team/log"))
            before = self.tip(e)
            self.agent(e, "coder1", "claim", "c1-001")
            w = e.repo + "-coder2"  # handed in, then released: only the queue holds it
            self.agent(e, "coder2", "claim", "c1-003")
            e.sh("bash", "-c", "git switch -q -c team/c1-003 main && echo x >x && git add x && git commit -qm x", cwd=w)
            self.agent(e, "coder2", "submit", "c1-003", "n")
            self.agent(e, "coder2", "release", "c1-003")
            for item, why in (("c1-001", "claimed by coder1"), ("c1-003", "handed in by coder2"),
                              ("c1-002", "already done"), ("c1-005", "already done"), ("c1-999", "not in the backlog")):
                r = e.team("wontfix", e.repo, item, "no longer wanted", check=False)
                self.assertEqual(r.returncode, 1, item)
                self.assertIn(why, r.stderr)
            self.assertEqual(e.team("wontfix", e.repo, "c1-004", " ", check=False).returncode, 1)
            self.assertEqual(self.tip(e), before)

    def test_land_commit_gates_the_merge_and_moves_main(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            # This gate passes only in a checkout that has the merge and, like the agents', the repo's .env.
            self.start(e, ROSTER.replace("@fast-gate true", "@fast-gate test -f fix.txt && test -f .env"))
            self.work(e, "op/fix", "fix.txt", "fixed\n")
            with open(e.repo + "/.env", "w") as f:
                f.write("KEY=1\n")
            before, held = self.tip(e), self.checkouts(e)
            r = e.team("land-commit", e.repo, "op/fix")
            self.assertEqual(self.git(e, "rev-parse", "main^1", "main^2"), before + "\n" + self.git(e, "rev-parse", "op/fix"))
            self.assertEqual(self.git(e, "show", "main:fix.txt"), "fixed")
            self.assertEqual(self.checkouts(e), held)
            self.assertIn(self.git(e, "rev-parse", "--short", "main"), r.stdout)
            self.assertIn("operator landed op/fix", e.read(e.repo, ".git/auto-team/log"))
            self.assertIn("already on main", e.team("land-commit", e.repo, "op/fix").stdout)
            self.assertEqual(self.git(e, "rev-parse", "main^1"), before)

    @linux("a line of sh in a new tmux window; tests/windows has its own")
    def test_land_commit_is_refused_to_an_agent(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER)
            self.work(e, "op/fix", "fix.txt", "fixed\n")
            before, held = self.tip(e), self.checkouts(e)
            out = os.path.join(e.tmp, "out")
            for run in ("omp-app", "omp-app-coder1"):  # the integrator and a builder, each from its own session
                for flag in ("", " --no-gate"):
                    with self.subTest(run=run, flag=flag):
                        e.tmux(f"auto-{run}", "new-window", "-d", "-t", run,
                               f"{e.scripts}/auto-team.sh land-commit {e.repo} op/fix{flag} >{out} 2>&1; echo status $? >>{out}")
                        e.until(lambda: os.path.exists(out) and "status " in e.read(out), 30, "the command to end")
                        said = e.read(out)
                        os.remove(out)
                        self.assertIn("status 1", said)
                        self.assertIn("land-commit is the operator's", said)
                        self.assertIn("T land-batch", said)
                        self.assertIn("T submit", said)
                        self.assertEqual(self.tip(e), before)
                        self.assertEqual(self.checkouts(e), held)
            # The operator's own tmux, and the team's view, are not an agent's session.
            e.team("land-commit", e.repo, "op/fix", TMUX="/tmp/tmux-1000/default,1,0")
            self.assertEqual(self.git(e, "show", "main:fix.txt"), "fixed")
            self.work(e, "op/more", "more.txt", "more\n")
            e.team("land-commit", e.repo, "op/more", TMUX="/tmp/tmux-1000/auto-team-view-app,1,0")
            self.assertEqual(self.git(e, "show", "main:more.txt"), "more")

    def test_the_integrator_lands_its_notes_without_an_item(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER)
            e.sh("git", "switch", "-q", "-C", "team/batch", "main")
            with open(e.repo + "/NOTES.md", "w") as f:
                f.write("progress\n")
            e.sh("git", "add", "NOTES.md")
            e.sh("git", "commit", "-q", "-m", "docs: progress")
            e.team("land-batch", TMUX="/tmp/tmux-1000/auto-omp-app,1,0")
            self.assertEqual(self.git(e, "show", "main:NOTES.md"), "progress")

    def test_land_commit_leaves_main_when_the_gate_fails(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER.replace("@fast-gate true", "@fast-gate echo the gate says no; false"))
            self.work(e, "op/fix", "fix.txt", "fixed\n")
            before, held = self.tip(e), self.checkouts(e)
            r = e.team("land-commit", e.repo, "op/fix", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("the gate says no", r.stdout)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(self.checkouts(e), held)
            e.team("stop", e.repo)  # a stopped team's main can be moved too
            e.team("land-commit", e.repo, "--no-gate", self.git(e, "rev-parse", "op/fix"))
            self.assertEqual(self.git(e, "show", "main:fix.txt"), "fixed")
            self.assertEqual(self.checkouts(e), held)

    @linux("a signal only Linux has")
    def test_land_commit_stopped_by_a_signal_stops_its_gate_and_leaves_nothing_behind(self):
        # The signal reaches the script alone (kill <pid>, an SSH hang-up), not the gate.
        for sig, limit in ((signal.SIGTERM, ""), (signal.SIGTERM, "@gate-timeout 5\n"), (signal.SIGINT, ""), (signal.SIGHUP, "")):
            with self.subTest(sig=sig.name, limit=limit), Env(FAKE_OMP_IDLE="1") as e:
                pidfile = os.path.join(e.tmp, "gate.pid")
                gate = e.write("gate.sh", f"sleep 300 &\necho $! >{pidfile}\nwait\n")  # a gate with a child of its own
                self.start(e, ROSTER.replace("@fast-gate true", f"@fast-gate bash {gate}") + limit)
                self.work(e, "op/fix", "fix.txt", "fixed\n")
                before, held = self.tip(e), self.checkouts(e)
                p = subprocess.Popen([e.scripts + "/auto-team.sh", "land-commit", e.repo, "op/fix"], cwd=e.repo, env=e.env,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     start_new_session=True)
                try:
                    e.until(lambda: e.read(pidfile).strip(), 20, "the gate to start")
                    child = int(e.read(pidfile))
                    self.assertNotEqual(self.checkouts(e), held)  # the gate runs in a checkout of its own
                    fds = [os.readlink(f"/proc/{child}/fd/{n}") for n in os.listdir(f"/proc/{child}/fd")]
                    self.assertEqual([f for f in fds if f.endswith(".land.lock")], [])  # a hung gate holds no lock
                    p.send_signal(sig)
                    p.communicate(timeout=30)
                    self.assertFalse(os.path.exists(f"/proc/{child}"), "the gate is still running")
                finally:
                    if p.poll() is None:
                        p.kill()
                    for pid in e.read(pidfile).split():  # only if it is still our sleep
                        if e.read(f"/proc/{pid}/cmdline") == "sleep\0" + "300\0":
                            os.kill(int(pid), signal.SIGKILL)
                self.assertNotEqual(p.returncode, 0)
                self.assertTrue(free(e.repo + "/.git/auto-team/.land.lock"))
                self.assertEqual(self.tip(e), before)
                self.assertEqual(self.checkouts(e), held)

    @linux("a signal only Linux has")
    def test_land_commit_ends_a_gate_that_ignores_being_told_to_stop(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            pidfile = os.path.join(e.tmp, "gate.pid")
            gate = e.write("gate.sh", f"trap '' TERM\necho $$ >{pidfile}\nexec sleep 300\n")
            self.start(e, ROSTER.replace("@fast-gate true", f"@fast-gate bash {gate}") + "@gate-timeout 5\n")
            self.work(e, "op/fix", "fix.txt", "fixed\n")
            p = subprocess.Popen([e.scripts + "/auto-team.sh", "land-commit", e.repo, "op/fix"], cwd=e.repo, env=e.env, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                e.until(lambda: e.read(pidfile).strip(), 20, "the gate to start")
                p.send_signal(signal.SIGTERM)
                self.assertNotEqual(p.wait(30), 0)
                self.assertFalse(os.path.exists(f"/proc/{e.read(pidfile).strip()}"), "the gate is still running")
            finally:
                if p.poll() is None:
                    p.kill()
                for pid in e.read(pidfile).split():  # only if it is still our sleep
                    if e.read(f"/proc/{pid}/cmdline") == "sleep\0" + "300\0":
                        os.kill(int(pid), signal.SIGKILL)

    def test_land_commit_leaves_main_on_a_merge_conflict(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.work(e, "op/one", "notes.txt", "one\n")
            self.work(e, "op/two", "notes.txt", "two\n")
            held = self.checkouts(e)
            e.team("land-commit", e.repo, "op/one")
            before = self.tip(e)
            r = e.team("land-commit", e.repo, "op/two", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("conflict", r.stdout.lower())
            self.assertIn("notes.txt", r.stdout)
            r = e.team("land-commit", e.repo, "op/nowhere", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("op/nowhere", r.stderr)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(self.checkouts(e), held)


if __name__ == "__main__":
    unittest.main()
