"""The autopilot, the architect and 'stop' when several of them act at once, and when they are told to end; and the batch cap's hook."""
import os
import shlex
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402  (not its classes by name: their tests would run here too)
from test_handoff import ROSTER, Env  # noqa: E402


class Pilot(test_handoff.Case):
    def wrap(self, e, name, text):
        """Put a program of that name before the real one, which it then becomes. Returns the PATH that has it."""
        os.makedirs(e.tmp + "/bin", exist_ok=True)
        os.chmod(e.write("bin/" + name, f'#!/bin/bash\nPATH={shlex.quote(e.env["PATH"])}\n{text}\nexec {name} "$@"\n'), 0o755)
        return f"{e.tmp}/bin:{e.env['PATH']}"

    def hold(self, e, name, when):
        """The same: when it is called with arguments like <when> it makes the file "at" and waits for the file "go"."""
        return self.wrap(e, name, f'case "$*" in {when}) : >{e.tmp}/at; until [[ -e {e.tmp}/go || ! -d {e.tmp} ]]; do sleep 0.05; done ;; esac')

    def held(self, e):
        e.until(lambda: os.path.exists(e.tmp + "/at"), 90, "the program to get there")

    def go(self, e):
        open(e.tmp + "/go", "w").close()

    def begin(self, e, *args, **env):
        p = subprocess.Popen([e.scripts + "/auto-team.sh", *args], env={**e.env, **env}, cwd=e.repo, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def a_team(self, e, items=("c1-001 (core, S, P0): Only — it does what the only item says",)):
        e.git_repo(items)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def test_a_planner_told_to_end_leaves_no_agent(self):
        with Env(FAKE_OMP_PLAN='echo $$ >"$HOME/planner"; exec sleep 300') as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            p = subprocess.Popen([e.scripts + "/auto-plan.sh", e.repo, "omp"], env=e.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            e.until(lambda: e.read(e.home, "planner").strip(), 60, "the planner")
            p.terminate()
            self.assertIn(p.wait(30), (143, -signal.SIGTERM))
            e.until(lambda: not os.path.exists("/proc/" + e.read(e.home, "planner").strip()), 15, "the planner to end")

    def test_an_architect_and_a_start_wait_for_each_other(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            path = self.hold(e, "systemctl", "*enable*omp-app.service*")
            for first, second in ((("start", e.repo, "y"), ("architect", e.repo, "Prepare it")), (("architect", e.repo, "Prepare it"), ("start", e.repo, "y"))):
                with self.subTest(first=first[0]):
                    p = self.begin(e, *first, PATH=path)
                    self.held(e)
                    r = e.team(*second, check=False)
                    self.assertEqual((r.returncode, r.stderr), (1, "auto-team: another start of this team is under way; try again when it has finished\n"))
                    self.go(e)
                    self.assertEqual(p.wait(60), 0)
                    e.team("stop", e.repo)
                    os.remove(e.tmp + "/go"); os.remove(e.tmp + "/at")

    def test_an_architect_ends_when_systemd_refuses_the_autopilot(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            path = self.wrap(e, "systemctl", 'case "$*" in *enable*auto-team-pilot*) echo "no $*" >&2; exit 5 ;; esac')
            for args in (("Prepare it",), ("--resume",)):
                with self.subTest(args[0]):
                    r = e.team("architect", e.repo, *args, check=False, PATH=path)
                    self.assertEqual((r.returncode, r.stdout, r.stderr), (5, "", "no --user enable -q auto-team-pilot@app.service\n"))
                    with open(f"{e.home}/.omp/auto-team/app/architect", "w") as f:
                        f.write("failed: x\n")
            e.team("stop", e.repo)

    def test_an_architect_gets_the_overlay_that_the_caller_means(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            overlay = e.write("mine.yml", "task: {}\n")
            e.team("architect", e.repo, "Prepare it", cwd=e.tmp, AUTO_OMP_CONFIG="mine.yml")
            self.assertIn(f"\nOMP_CONFIG={overlay}\n", e.read(e.runs, "omp-app.env"))
            e.team("stop", e.repo)

    def test_an_empty_argument_of_architect_is_no_roster(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.assertIn("the team of 3 starts by itself", e.team("architect", e.repo, "Prepare it", "", "2").stdout)
            e.team("stop", e.repo)
            self.assertIn("usage: ", e.team("architect", e.repo, "Prepare it", "2", "", check=False).stderr)

    def test_a_batch_over_the_cap_takes_no_items_and_no_fixes(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.a_team(e)
            e.team("stop", e.repo)
            e.sh("git", "switch", "-q", "--detach", "main")  # team/batch is checked out in a worktree, whose .git is a file

            def git(*argv, **env):
                r = e.sh("git", *argv, cwd=e.repo + "-coder1", check=False, **env)
                return r.returncode, r.stderr
            e.sh("bash", "-ec", "for b in one two; do git switch -qc $b main; echo $b >$b; git add $b; git commit -qm $b; done; git switch -q team/batch; "
                 'git update-ref refs/heads/main "$(git commit-tree -p main -m later main^{tree})"', cwd=e.repo + "-coder1")
            self.assertEqual(git("merge", "-q", "--no-ff", "-m", "Item one", "one", GIT_COMMITTER_DATE=f"@{int(time.time()) - 7200} +0000"), (0, ""))
            for argv in (("merge", "-q", "--no-ff", "-m", "Item two", "two"), ("commit", "-qm", "Item two")):  # and as a merge that was resolved
                status, said = git(*argv)
                self.assertEqual(status, 1)
                self.assertIn("team/batch has been open 2h0m, past the 60-minute cap, so no new items go into it.\n", said)
            git("merge", "--abort")
            self.assertEqual(git("merge", "-q", "--no-ff", "-m", "Merge main", "main"), (0, ""))
            with open(e.repo + "-coder1/one", "w") as f:
                f.write("fixed")
            status, said = git("commit", "-qam", "a fix")
            self.assertEqual(status, 1)
            self.assertIn("team/batch has been open 2h0m, past the 60-minute cap, so it takes no fixes:\n", said)
            git("checkout", "HEAD", "--", ".")
            with open(e.repo + "-coder1/docs/goals/cycle-1/BACKLOG.md", "a") as f:
                f.write("- [ ] c1-002 (core, S, P0): A failure — it is gone\n")
            self.assertEqual(git("commit", "-qam", "a failure no item owns"), (0, ""))
            self.assertEqual(git("revert", "--no-edit", "-m", "1", "HEAD~2")[0], 0)
            self.assertEqual(e.sh("git", "log", "--first-parent", "--format=%s", "main..team/batch").stdout.splitlines(),
                             ['Revert "Item one"', "a failure no item owns", "Merge main", "Item one"])


if __name__ == "__main__":
    unittest.main()
