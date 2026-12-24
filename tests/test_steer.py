"""The operator steering a team: add, wontfix and land-commit, with the fake omp."""
import fcntl
import os
import signal
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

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
        return e.sh(e.scripts + "/auto-team.sh", *argv, cwd=f"{e.repo}-{name}", **kw)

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
            e.team("start", e.repo, "Build it", "@" + e.write("roster", ROSTER))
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
            with open(e.repo + "/.git/auto-team/.land.lock", "w") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                p = subprocess.Popen([e.scripts + "/auto-team.sh", "add", e.repo, "core, S, P1: Later — it waits"], cwd=e.repo,
                                     env=e.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(timeout=2)
                self.assertEqual(self.tip(e), before)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
            self.assertIn("c1-005", out)
            self.assertEqual(self.git(e, "rev-parse", "main^"), before)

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

    def test_land_commit_interrupted_in_the_gate_leaves_nothing_behind(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            gate = os.path.join(e.tmp, "gate-started")
            self.start(e, ROSTER.replace("@fast-gate true", f"@fast-gate touch {gate}; sleep 30"))
            self.work(e, "op/fix", "fix.txt", "fixed\n")
            before, held = self.tip(e), self.checkouts(e)
            p = subprocess.Popen([e.scripts + "/auto-team.sh", "land-commit", e.repo, "op/fix"], cwd=e.repo, env=e.env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 start_new_session=True)
            try:
                e.until(lambda: os.path.exists(gate), 20, "the gate to start")
                self.assertNotEqual(self.checkouts(e), held)  # the gate runs in a checkout of its own
                os.killpg(p.pid, signal.SIGINT)  # Ctrl-c at the terminal
                p.communicate(timeout=20)
            finally:
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(self.checkouts(e), held)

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
