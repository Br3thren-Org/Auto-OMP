"""What landing does that no other test covers."""
import os
import re
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, Env, TeamCase, item  # noqa: E402


class Landing(TeamCase, unittest.TestCase):
    def test_the_autopilot_sees_a_heavy_command(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        T = f"{e.scripts}/auto-team.sh"
        p = subprocess.Popen([T, "heavy", "sh", "-c", "echo up; exec sleep 30"], cwd=e.repo, env=e.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.terminate)  # which ends the sleep too
        self.assertEqual(p.stdout.readline(), "up\n")
        ask = 'source <(sed -n "/^integrator_running() {/,/^}/p" "$0"); integrator_running "$1"'
        self.assertRegex(e.sh("bash", "-c", ask, T, str(os.getpid())).stdout, r"auto-?team\S* heavy")

    def test_the_backlog_is_found_below_the_top_of_a_checkout(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core") + " needs: c1-001"])
        below = f"{e.repo}-coder1/src"
        os.mkdir(below)
        T = f"{e.scripts}/auto-team.sh"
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
            f.write(f"#!/bin/sh\n: >{up}\nwhile [ ! -e {go} ]; do sleep 0.1; done\n")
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


class Heavy(unittest.TestCase):
    """What a command gets from T heavy, and what the program does with it on a signal."""

    def setUp(self):
        self.e = Env()
        self.addCleanup(self.e.__exit__)
        self.e.git_repo([item(1, "core")])
        self.T = f"{self.e.scripts}/auto-team.sh"

    def driver(self, code, *args, **options):
        """Start a program that uses the package itself."""
        return subprocess.Popen([sys.executable, "-c", "import os, sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import system\n" + code, ROOT, *args],
                                cwd=self.e.repo, env=self.e.env, stdout=subprocess.PIPE, **{"text": True, **options})

    def test_a_signal_the_caller_ignores_does_not_end_the_command(self):
        # As under nohup, and as a job in a script's background has INT.
        for sig in (signal.SIGHUP, signal.SIGINT):
            with self.subTest(sig=sig):
                p = subprocess.Popen([self.T, "heavy", "sh", "-c", "echo up; sleep 1; echo done"], cwd=self.e.repo, env=self.e.env, text=True,
                                     start_new_session=True, stdout=subprocess.PIPE, preexec_fn=lambda: signal.signal(sig, signal.SIG_IGN))
                self.assertEqual(p.stdout.readline(), "up\n")
                os.killpg(p.pid, sig)
                self.assertEqual((p.communicate(timeout=20)[0], p.returncode), ("done\n", 0))

    def test_the_caller_s_open_files_reach_the_command_and_no_others(self):
        def say(line):
            return self.e.sh("bash", "-c", line, self.T).stdout
        self.assertEqual(say('"$0" heavy cat <(echo x) <(echo y)'), "x\ny\n")
        self.assertEqual(say('"$0" heavy sh -c "echo z >&3" 3>f; cat f'), "z\n")
        self.assertEqual(say('"$0" heavy ls /proc/self/fd'), say("ls /proc/self/fd"))

    def test_a_command_does_not_get_the_lock_its_landing_holds(self):
        p = self.driver("with system.lock(sys.argv[2]) as f:\n    sys.exit(system.run_holding(f, [sys.argv[3], 'heavy', 'sh', '-c', 'ls -l /proc/self/fd; env']))",
                        f"{self.e.tmp}/the-lock", self.T)
        said = p.communicate(timeout=20)[0]
        self.assertEqual(p.returncode, 0)
        self.assertIn("HOME=", said)
        self.assertNotIn("the-lock", said)
        self.assertNotIn("AUTO_TEAM_HELD", said)

    def test_a_command_that_may_not_be_signalled_is_waited_for(self):
        # One under sudo: the system refuses the kill.
        p = self.driver("def refuse(*_):\n    raise PermissionError\nos.kill = refuse\n"
                        "sys.exit(system.run_through(['sh', '-c', 'echo up; read x; exit 5']))", stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(p.stdout.readline(), "up\n")
        p.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        self.assertEqual((p.communicate("go\n", timeout=20)[1], p.returncode), ("", 5))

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
        return f"{d}:{self.e.env['PATH']}"

    def test_heavy_does_not_wait_for_a_job_of_the_shell_whose_place_it_takes(self):
        env = {**self.e.env, "PATH": self.shim("sleep 0.2")}  # this shell waits for its command, and for what else has ended
        p = subprocess.Popen(["bash", "-c", 'sleep 30 >/dev/null & echo $!; exec "$0" heavy true', self.T], cwd=self.e.repo, env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        self.addCleanup(os.kill, int(p.stdout.readline()), signal.SIGTERM)
        self.assertEqual(p.wait(10), 0)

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
