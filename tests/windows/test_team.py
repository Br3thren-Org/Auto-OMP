"""A team on Windows: what the shared tests that only Linux can run leave open, names and places that people really have, and
commands that are killed. An agent's own commands are typed into its session, where the fake omp runs them (!<name>)."""
import contextlib
import ctypes
import json
import os
import re
import shlex
import shutil
import signal
import string
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.harness import LEAD, ROOT, Env, TeamCase, delete, fake_program, free, full, item, real, until_there
from tests.windows.harness import Process, Stays, WinEnv, store_powershell

if os.name == "nt":
    from autoteam import system
    from autoteam.roster import run_name

TEAM = "coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n"
KEEPER = "keeper | gatekeeper | * | Lands\n"
# A gate that leaves its Windows number and a child's in ~/up, and hangs until it is ended, but passes once there is a ~/pass.
HANGS = '[ -e "$HOME/pass" ] || { sleep 300 & echo $(cat /proc/$$/winpid /proc/$!/winpid) >"$HOME/up.new"; mv "$HOME/up.new" "$HOME/up"; wait; }'


class Case(TeamCase, unittest.TestCase):
    def env(self, roster=TEAM, items=1, **extra):
        """An Env with a repository, and the arguments that start its team."""
        e = Env(**extra)
        self.addCleanup(e.__exit__)
        e.git_repo([item(n + 1, "core") for n in range(items)])
        return e, ("start", e.repo, "Build it", "@" + e.write("roster", LEAD + roster))

    def checkout(self, e, who):
        return e.repo if who == "lead" else f"{e.repo}-{who}"

    def up(self, e, agents=("lead", "coder1", "coder2")):
        """The agents whose terminal session is there."""
        runs = {a: run_name(self.checkout(e, a)) for a in agents}
        return [a for a, run in runs.items() if not e.tmux("auto-" + run, "has-session", "-t", run.lower(), check=False).returncode]

    def every_session(self, e):
        """All sessions, as the fake omp recorded them."""
        return [{**s, "pid": Process(*s["pid"])} for s in map(json.loads, e.read(e.tmp, "started").splitlines())]

    def sessions(self, e):
        """Every agent's newest session."""
        names = {os.path.basename(self.checkout(e, a)): a for a in ("lead", "coder1", "coder2", "keeper", "eyes")}
        return {names[s["dir"]]: s for s in self.every_session(e) if s["dir"] in names}

    def all_started(self, e, n=3):
        e.until(lambda: len(self.sessions(e)) == n, 30, f"{n} sessions")
        return {a: s["pid"] for a, s in self.sessions(e).items()}

    def types(self, e, who, line):
        """Have an agent run a line of bash in its session: (its status, what it said)."""
        name, run = f"typed-{time.monotonic_ns()}", run_name(self.checkout(e, who))
        e.write(name, line + "\n")
        for keys in (("-l", "!" + name), ("Enter",)):
            e.tmux("auto-" + run, "send-keys", "-t", run.lower(), *keys)
        e.until(lambda: os.path.exists(f"{e.tmp}/{name}.said"), 60, f"the answer to {line}")
        said, _, status = e.read(e.tmp, f"{name}.said").rpartition("= ")
        return int(status), said

    def program(self, e, *argv, cwd=None, **env):
        """The program itself, without T.exe before it: it can be told to end, or killed, by its number."""
        p = subprocess.Popen([*system.PROGRAM, *argv], cwd=cwd or e.home, env={**e.env, **env}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(lambda: p.stdout.closed or p.communicate())
        self.addCleanup(p.kill)
        return p

    def hold(self, e, call, *argv):
        """A command of the operator's that has got as far as a call of schtasks (a pattern), which waits: (it, what lets it go on)."""
        for f in "reached", "go":
            if os.path.exists(f"{e.tmp}/{f}"):
                os.remove(f"{e.tmp}/{f}")
        p = self.program(e, *argv, FAKE_HOLD=call)
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(f"{e.tmp}/reached") or p.poll() is not None, 60, "schtasks to be called")
        self.assertIsNone(p.poll())
        return p, lambda: e.write("go", "")

    def waits(self, p):
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(1)

    def who_runs(self, e):
        """For a test that fails: what has each session's number now, and every process of this environment."""
        every = system.processes()

        def shown(pid):
            args = " ".join(system.arguments(pid))
            return f"{pid} {every[pid][1]} below {every[pid][0]}, {(system.now() - system.created(pid)) / 1e7:.1f} s old: {args[:300]}"
        return "\n".join([f"the session in {s['dir']} was {s['pid']}, begun {(system.now() - s['pid'].born) / 1e7:.1f} s ago, and {'runs' if s['pid'].runs() else 'has ended'}; now "
                          + (shown(s["pid"]) if s["pid"] in every else "nobody has that number") for s in self.every_session(e)]
                         + [shown(n) for n in every if e.tmp in " ".join(system.arguments(n)).replace("\\", "/")])

    def ended(self, e, pid):
        e.until(lambda: not pid.runs(), 15, f"the session of process {pid} to end")

    def gone(self, e, pid, most=15):
        e.until(lambda: pid not in system.processes(), most, f"process {pid} to end")

    def hand_in(self, e, n=1):
        """An item built by coder1 and reviewed by the keeper."""
        i = f"c1-00{n}"
        for who, line in (("coder1", f'git switch -q -c team/{i} main && echo {n} >{n} && git add {n} && git commit -qm {n} && "$0" submit {i} x'),
                          ("keeper", f'"$0" review && git switch -q -c review/{i} team/{i} && "$0" reviewed {i} ok')):
            e.sh("bash", "-c", line, e.T, cwd=self.checkout(e, who))

    def main(self, e, *what):
        return e.sh("git", *(what or ("rev-parse", "main"))).stdout.strip()


class Surroundings(Case):
    def test_nothing_outlives_the_fakes_of_an_environment(self):
        """What a killed command leaves behind would find the real Task Scheduler, and that a real omp."""
        for kind in Env, WinEnv:
            with self.subTest(kind.__name__):
                there = tempfile.mkdtemp(prefix="wit").replace("\\", "/")  # not in the environment: that must not wait for a directory in use
                self.addCleanup(delete, there)
                with open(f"{there}/late.py", "w", encoding="utf-8") as f:
                    f.write("import os, shutil, subprocess, time\nopen('up.new', 'w').write(str(os.getpid()))\nos.rename('up.new', 'up')\ntime.sleep(4)\n"
                            "open('called', 'w').write(str(shutil.which('schtasks')))\nsubprocess.run(['schtasks', '/query', '/tn', 'Auto-OMP-none'])\n")
                # And a program of Git's bash, which gives such a one no variables but Windows' own.
                starts = ("import subprocess, sys, time\nsubprocess.Popen([sys.executable, 'late.py'], stdin=-3, stdout=-3, stderr=-3)\n"
                          "subprocess.Popen([sys.argv[1], '-c', ' sleep 60 & cat /proc/$!/winpid >git.new; mv git.new git'], stdin=-3, stdout=-3, stderr=-3)\ntime.sleep(60)")
                with contextlib.ExitStack() as handles:
                    with self.assertRaisesRegex(AssertionError, "as a test fails"), kind() as e:
                        p = subprocess.Popen([sys.executable, "-c", starts, system.bash()], cwd=there, env=e.env)
                        e.until(lambda: os.path.exists(f"{there}/up") and os.path.exists(f"{there}/git"), 20, "the command's own processes")
                        both = [handles.enter_context(system.opened(int(e.read(there, f)), 0x100000)) for f in ("up", "git")]  # SYNCHRONIZE
                        p.kill()
                        p.wait()
                        self.assertEqual([system.kernel.WaitForSingleObject(h, 500) for h in both], [0x102] * 2)  # WAIT_TIMEOUT: within the test they go on
                        raise AssertionError("as a test fails")
                    self.assertEqual(([system.kernel.WaitForSingleObject(h, 0) for h in both], os.path.exists(e.tmp)), ([0, 0], False))
                time.sleep(5)
                self.assertEqual(e.read(there, "called"), "")
                with self.assertRaises(AssertionError):
                    subprocess.Popen([sys.executable, "-c", ""], env=e.env)


class Start(Case):
    def test_a_start_on_a_running_team_gives_every_agent_a_new_session(self):
        e, start = self.env()
        e.team(*start)
        before = self.all_started(e)
        self.assertIn("Stopping the running team first: tester, coder1, coder2 (their claims, branches and worktrees stay).\n", e.team(*start).stdout)
        e.until(lambda: not set(before.values()) & {s["pid"] for s in self.sessions(e).values()}, 30, "three new sessions")
        for pid in before.values():
            self.ended(e, pid)
        self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])

    def test_without_psmux_no_start_takes_the_place_of_a_team_that_runs(self):
        """Who can't ask whether an agent runs must not take it for stopped."""
        e, start = self.env()
        e.team(*start)
        kept = lambda: [e.read(f"{e.home}/.omp/auto-team/app", f) for f in ("roster", "goal.md")]
        before = kept()
        none = dict(LOCALAPPDATA=f"{e.tmp}/none", PATH=os.pathsep.join(d for d in e.env["PATH"].split(os.pathsep) if not shutil.which("psmux", path=d)))
        r = e.team("start", e.repo, "Another goal", "@" + e.write("other", LEAD + TEAM.replace("coder2", "coder3")), check=False, **none)
        self.assertEqual((r.returncode, kept()), (1, before), r.stderr)
        self.assertRegex(r.stderr, r"(?m)^auto-team: .*No such file or directory: 'psmux'$")
        r = e.team("status", e.repo, "--json", check=False, **none)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual([a["state"] for a in json.loads(r.stdout)["agents"]], ["off"] * 3)
        self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])

    def test_a_stop_ends_a_start_that_is_under_way(self):
        e, start = self.env()
        home = f"{e.home}/.omp/auto-team/app"
        p, go = self.hold(e, "/run .*omp-app-coder1$", *start)
        # Meanwhile no other gets in.
        files = {f: e.read(home, f) for f in os.listdir(home)}
        r = e.team("start", e.repo, "Another goal", check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: another start of this team is under way; try again when it has finished\n"))
        self.assertIn("Nothing to resume: a start of this team is under way", e.team("resume", e.repo).stdout)
        self.assertEqual({f: e.read(home, f) for f in os.listdir(home)}, files)
        stop = self.program(e, "stop", e.repo)
        self.assertEqual(stop.stdout.readline(), "A start of this team is under way: ending it first.\n")
        self.waits(p)  # it finishes with the agent it is at
        go()
        said = p.communicate(timeout=60)[0]
        self.assertEqual(p.returncode, 143, said)
        self.assertIn("Started 'omp-app-coder1'", said)
        self.assertNotIn("omp-app-coder2", said)
        command, why = e.read(home, "start-failed").splitlines()
        self.assertEqual(command, f"{e.SELF} start {full(e.repo)} @{home}/goal.md")
        self.assertRegex(why, r"\(status 143\)")
        self.assertEqual((stop.wait(60), self.up(e)), (0, []))
        e.team(*start)
        self.assertEqual((self.up(e), os.path.exists(f"{home}/start-failed")), (["lead", "coder1", "coder2"], False))

    def test_a_start_told_to_end_while_it_stops_the_team_can_be_made_again(self):
        e, start = self.env()
        e.team(*start)
        land = f"{e.repo}/.git/auto-team/.land.lock"
        p, go = self.hold(e, "/change .*omp-app-coder1 ", *start)
        self.assertFalse(free(land))
        system.tell_to_end(p.pid)
        self.waits(p)
        go()
        self.assertEqual((p.wait(60), self.up(e), free(land)), (143, ["coder2"], True))
        self.assertIn("Stopping the running team first: coder2 (", e.team(*start).stdout)
        self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])

    def test_a_resume_told_to_end_finishes_the_agent_it_is_at(self):
        e, start = self.env()
        e.team(*start)
        e.team("stop", e.repo)
        p, go = self.hold(e, "/run .*omp-app$", "resume", e.repo)
        self.assertIn("another start of this team is under way", e.team(*start, check=False).stderr)
        system.tell_to_end(p.pid)
        self.waits(p)
        go()
        self.assertEqual((p.communicate(timeout=60)[0], p.returncode, self.up(e)), ("Resumed 'omp-app'\n", 143, ["lead"]))

    def test_a_cancel_holds_the_landing_lock_until_the_agent_has_stopped(self):
        e, start = self.env(TEAM + KEEPER)
        e.team(*start)
        land = f"{e.repo}/.git/auto-team/.land.lock"
        p, go = self.hold(e, "/change .*omp-app-keeper ", "cancel", e.repo, "keeper")
        self.assertFalse(free(land))
        system.tell_to_end(p.pid)
        self.waits(p)
        self.assertFalse(free(land))
        go()
        self.assertEqual((p.wait(60), self.up(e, ("lead", "keeper")), free(land)), (143, ["lead"], True))

    def test_what_start_records_can_be_typed_again(self):
        e, _ = self.env()
        home, roster = f"{e.home}/.omp/auto-team/app", "@" + e.write("roster", LEAD + TEAM)
        e.write("my goal.md", "Build it\r\n")
        for given in "@my goal.md", "@" + f"{e.tmp}/my goal.md".replace("/", "\\"):
            with self.subTest(given):
                r = e.team("start", e.repo, given, roster, cwd=e.tmp, check=False, AUTO_OMP_MODEL="x")
                self.assertEqual((r.returncode, self.up(e)), (1, []), r.stderr)
                recorded = e.read(home, "start-failed").splitlines()[0]
                self.assertNotIn("\\", recorded)  # a bash would take them away
                command, _, goal = recorded.partition(' "@')
                self.assertEqual((command, full(goal.removesuffix('"'))), (f"{e.SELF} start {full(e.repo)}", full(f"{e.tmp}/my goal.md")))
                for shell in (system.bash(), "-c"), (shutil.which("pwsh"), "-NoProfile", "-Command"):  # as it is
                    r = e.sh(*shell, recorded, check=False, AUTO_OMP_MODEL="x")
                    self.assertIn("AUTO_OMP_MODEL must be", r.stderr)  # as far as the first agent
        r = e.team("start", e.repo, f"@{e.tmp}/nothing", check=False)
        self.assertEqual((r.returncode, r.stderr), (1, f"auto-team: cannot read {e.tmp}/nothing\n"))

    def test_a_roster_with_a_page_check_is_refused_also_without_the_checks(self):
        e, start = self.env(TEAM + "@render true\n")
        for checks in "1", "0":
            with self.subTest(checks):
                r = e.team(*start, check=False, AUTO_TEAM_PREFLIGHT=checks)
                self.assertEqual((r.returncode, self.up(e)), (1, []))
                self.assertIn("there is no page check on this system" if checks == "0" else "FAIL  page check: there is none on this system", r.stderr)
        self.assertEqual([f for f in os.listdir(f"{e.home}/.omp/auto-team/app") if f != ".lock"], [])

    def test_a_goal_and_a_roster_that_are_read_only(self):
        e, _ = self.env()
        start = "start", e.repo, "@" + e.write("h/goal", "Build it\n"), "@" + e.write("h/roster", LEAD + TEAM)
        for f in "h/goal", "h/roster":
            os.chmod(f"{e.tmp}/{f}", 0o444)
        for _ in range(2):  # the second replaces what the first has recorded
            r = e.team(*start, check=False, AUTO_OMP_MODEL="x")
            self.assertIn("AUTO_OMP_MODEL must be", r.stderr)  # as far as the first agent: all is recorded by then

    def test_the_checks_read_a_backlog_as_utf_8(self):
        """Python on Windows reads and prints in the account's code page. Whoever types the command has not told it otherwise."""
        e, start = self.env()
        backlog = f"{e.repo}/docs/goals/cycle-1/BACKLOG.md"
        self.assertNotIn("PYTHONUTF8", e.env)
        for line, status, said in (("- [ ] c1-001 (core, S, P0): Árbol 😀 — läuft, wie man es erwartet ✔\n- [ ] c1-002 (core, S, P0): Zwei — läuft, wie man es erwartet", 0, "ok    backlog format: every open item in docs/goals/cycle-1/BACKLOG.md is in the team's format"),
                                   ("* [ ] Ärger — Größe ✔", 1, "FAIL  backlog format: line 1: the team would not see this item; an item starts at the first column with "
                                                                 "'- [ ] <id> ': * [ ] Ärger — Größe ✔")):
            with self.subTest(line), open(backlog, "w", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                e.sh("git", "commit", "-qam", "items")
                e.sh("git", "branch", "-f", "main", "HEAD")
                r = subprocess.run([e.T, "doctor", *start[1:2], start[3]], cwd=e.home, env=e.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
                self.assertIn(said.encode() + b"\n", r.stdout)  # as bytes: no line ends in CRLF
                self.assertEqual(r.returncode, status, r.stdout.decode("utf-8", "replace"))
        with open(backlog, "wb") as f:
            f.write("- [ ] c1-001 (core, S, P0): Café - works\n".encode("latin-1"))
        e.sh("git", "commit", "-qam", "latin-1")
        e.sh("git", "branch", "-f", "main", "HEAD")
        self.assertIn("backlog: could not be read", e.team("doctor", e.repo, start[3], check=False).stdout)

    def test_a_repository_moves_once_its_team_has_stopped(self):
        e, start = self.env()
        e.team(*start)
        self.all_started(e)
        os.mkdir(f"{e.home}/new")
        with self.assertRaises(PermissionError):
            os.rename(e.repo, f"{e.home}/new/app")
        e.team("stop", e.repo)
        os.rename(e.repo, f"{e.home}/new/app")
        e.repo = f"{e.home}/new/app"
        r = e.team("stop", e.repo, cwd=e.home)
        self.assertEqual((r.stderr, self.up(e)), ("", []))

    def test_a_run_of_somebody_s_own_with_an_apostrophe_in_its_paths_holds_up_no_team(self):
        e, start = self.env()
        mine = f"{e.home}/O'Brien"
        os.mkdir(mine)
        e.omp("start", mine, "My own", AUTO_OMP_AGENTS="1", AUTO_OMP_CONFIG=e.write("h/O'Brien/omp.yml", "x: 1\n"))
        self.addCleanup(e.omp, "stop", mine)
        self.assertIn("Team of 3 running", e.team(*start).stdout)
        self.assertIn("Stopping the running team first: ", e.team(*start).stdout)
        self.assertEqual((e.team("stop", e.repo).stderr, self.up(e)), ("", []))
        self.assertIn("in use: 1\n", e.team("budget").stdout)

    def test_a_stopped_run_of_somebody_s_own_is_not_replaced(self):
        e, start = self.env()
        mine = f"{e.home}/mine/app"
        os.makedirs(mine)
        e.omp("start", mine, "My own", AUTO_OMP_AGENTS="1")
        e.omp("stop", mine)
        r = e.team(*start, check=False)
        self.assertEqual((r.returncode, self.up(e)), (1, []))
        self.assertIn("lead did not start: auto-omp: the run 'omp-app' belongs to another project: " + mine.replace("/", "\\"), r.stderr)
        self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "My own\n")


class Sessions(Case):
    def test_only_the_session_of_the_agent_that_asks_ends(self):
        e, start = self.env(TEAM + "eyes | auditor | * | Looks back\n")
        e.team(*start)
        before = self.all_started(e, 4)

        def renewed(who, others):
            e.until(lambda: self.sessions(e)[who]["pid"] != before[who], 60, f"a new session of {who}")
            self.ended(e, before[who])
            self.assertEqual({a: s["pid"] for a, s in self.sessions(e).items() if a in others}, {a: before[a] for a in others})
            self.assertTrue(all(before[a].runs() for a in others))
        run = f"{e.runs}/omp-app-coder1"
        status, said = self.types(e, "coder1", f"{e.SELF} fresh 3")
        self.assertEqual((status, said), (0, "This session ends in 3 s; a fresh one starts from your role goal (your claims, branches and inbox carry over). "
                                             "Start nothing new now.\n"))
        self.assertEqual((e.read(f"{run}.ending"), os.path.exists(f"{run}.started")), (f"{before['coder1']}\n", False))
        renewed("coder1", ("lead", "coder2", "eyes"))
        self.assertIn("--goal", self.sessions(e)["coder1"]["argv"])
        # An audit ends the session only where that is wanted, and a script between does not hide the session.
        status, said = self.types(e, "eyes", f"AUTO_TEAM_FRESH=0 {e.SELF} audited")
        self.assertRegex(said, r"\Aaudited up to \w+\n\Z")
        script = e.write("audited.sh", f"#!/bin/sh\n{e.SELF} audited\n")
        status, said = self.types(e, "eyes", f"sh '{script}'")
        self.assertRegex(said, r"\Aaudited up to \w+\nThis session ends in 20 s; .*\n\Z")
        renewed("eyes", ("lead", "coder2"))

    def test_a_rejected_item_ends_the_session_of_the_builder_who_takes_it_up(self):
        e, start = self.env("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n" + KEEPER + "@model fast fake/fast\n@model strong fake/strong\n@route builder fast\n",
                            FAKE_OMP_MODELS="fake/default fake/fast fake/strong")
        e.team(*start)
        before = self.all_started(e, 4)
        self.granted(e, "coder1", "c1-001")
        self.hand_in(e)
        self.assertEqual(self.run_as(e, "lead", "reject", "c1-001", "it does not work").returncode, 0)
        status, said = self.types(e, "coder1", f"{e.SELF} inbox")
        self.assertEqual(status, 0)
        self.assertRegex(said, r"\AThis work is routed to fake/strong \(escalated: c1-001 was rejected 1x\); this session runs on fake/fast\.\nThis session ends in 5 s; .*\n\Z")
        e.until(lambda: self.sessions(e)["coder1"]["pid"] != before["coder1"], 60, "a new session")
        self.ended(e, before["coder1"])
        now = self.sessions(e)
        self.assertEqual(now["coder1"]["argv"][now["coder1"]["argv"].index("--model") + 1], "fake/strong")
        self.assertEqual({a: s["pid"] for a, s in now.items() if a != "coder1"}, {a: pid for a, pid in before.items() if a != "coder1"})
        self.assertTrue(all(pid.runs() for a, pid in before.items() if a != "coder1"))
        # The next session finds the message and is not ended for the same model again.
        self.assertRegex(self.types(e, "coder1", f"{e.SELF} inbox")[1], r"\A## c1-001 rejected\nit does not work\n\n\Z")

    def test_the_number_of_a_session_that_has_ended_means_nothing_to_the_next(self):
        """Windows gives it to another process soon, and that may be the agent's next omp."""
        e, start = self.env(TEAM + KEEPER)
        e.team(*start)
        keeper = self.all_started(e, 4)["keeper"]
        e.sh("bash", "-c", 'git switch -q -c team/c1-001 main && echo 1 >1 && git add 1 && git commit -qm 1 && "$0" submit c1-001 x', e.T, cwd=f"{e.repo}-coder1")
        with open(f"{e.runs}/omp-app-keeper.ending", "w", encoding="utf-8") as f:
            f.write(f"{keeper}\n")
        self.assertIn("you are reviewing c1-001", self.types(e, "keeper", f"{e.SELF} review")[1])
        # One that is ending itself gets none.
        said = self.types(e, "keeper", f"{e.SELF} fresh 10; {e.SELF} review")[1]
        self.assertIn("This session is ending, so it gets no review", said)

    def test_land_commit_is_refused_to_an_agent(self):
        e, start = self.env()
        e.team(*start)
        self.all_started(e)
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch")
        before = self.main(e)
        for who in "lead", "coder1":
            for flag in "", " --no-gate":
                with self.subTest(who=who, flag=flag):
                    status, said = self.types(e, who, f"{e.SELF} land-commit {e.repo} op{flag}")
                    self.assertEqual((status, self.main(e)), (1, before))
                    self.assertIn("land-commit is the operator's", said)
        # The operator's own psmux is no agent's session.
        e.team("land-commit", e.repo, "op", "--no-gate", TMUX="/tmp/psmux-1/default,1,0")
        self.assertNotEqual(self.main(e), before)

    def test_a_message_arrives_as_it_was_sent(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        for said in "50% \\n 'it' \"q\" ü ✔ 😀 %PATH% $HOME `x` \\\n  end", "a\\", '\\"', "- fix: it":
            with self.subTest(said):
                self.assertEqual(self.run_as(e, "lead", "tell", "coder1", said).returncode, 0)
                self.assertEqual(self.run_as(e, "coder1", "inbox").stdout.split("\n", 1)[1], said + "\n\n")

    def test_a_wait_that_ctrl_c_ends_says_nothing(self):
        e = self.team("coder1 | builder | * | Coder\n", ["c1-001 (core, S, P0) [tester]: One — works"])
        # In a console of its own, which gets the Ctrl-C with all that runs in it.
        code = ("import os, signal, subprocess, sys, time\nsys.path.insert(0, sys.argv[1])\nfrom autoteam.system import windows\n"
                "signal.signal(signal.SIGINT, signal.SIG_IGN)\nwindows.kernel.SetConsoleCtrlHandler(None, False)\n"
                "p = subprocess.Popen([*windows.PROGRAM, 'wait'])\ntime.sleep(4)\nassert p.poll() is None\nos.kill(0, signal.CTRL_C_EVENT)\nsys.exit(windows.as_shell(p.wait()))")
        r = subprocess.run([sys.executable, "-c", code, ROOT], cwd=f"{e.repo}-coder1", env=e.env, capture_output=True, encoding="utf-8", timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (130, "", ""))

    def test_help_for_a_reader_that_stops_early(self):
        with Env() as e:
            for word in "help", "nonsense":
                with self.subTest(word):
                    r = e.sh("bash", "-c", f'"$0" {word} | true; echo ${{PIPESTATUS[0]}}', e.T)  # true has gone before there is a line
                    self.assertEqual((r.stdout, r.stderr), ("141\n", ""))

    def test_a_command_of_the_agent_s_gets_the_caller_s_environment(self):
        show = "env | grep -aiE 'GIT_CONFIG|_someName|^http_proxy|^NoDefault' | sort"
        e = self.team(f"coder1 | builder | * | Coder\n@fast-gate {show} >$HOME/gate\n", [item(1, "core")])
        cased = {"ORG_GRADLE_PROJECT_someName": "1", "http_proxy": "x"}  # Windows takes HTTP_PROXY for the same, a shell does not
        own = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.safecrlf", "GIT_CONFIG_VALUE_0": "false"}
        for given in {}, own, {"GIT_CONFIG_COUNT": "0"}, cased, {"NoDefaultCurrentDirectoryInExePath": "1"}:
            with self.subTest(given):
                self.assertEqual(self.run_as(e, "coder1", "heavy", "sh", "-c", show, **given).stdout, "".join(f"{k}={v}\n" for k, v in given.items()))
        e.sh("bash", "-c", "git switch -q -c op main && git commit -q --allow-empty -m op && git switch -q team/batch")
        e.team("land-commit", e.repo, "op", **cased)
        self.assertEqual(e.read(e.home, "gate"), "".join(f"{k}={v}\n" for k, v in cased.items()))


class Land(Case):
    def gates(self, e, p):
        """The Windows numbers of the gate that runs, and of its child."""
        e.until(lambda: os.path.exists(f"{e.home}/up") or p.poll() is not None, 30, "the gate to start")
        self.assertIsNone(p.poll())
        pids = [int(n) for n in e.read(e.home, "up").split()]
        os.remove(f"{e.home}/up")
        self.assertEqual(len(pids), 2)
        self.assertTrue(all(n in system.processes() for n in pids))
        return pids

    def op(self, e):
        e.sh("bash", "-c", "git switch -q -c op main && echo op >op && git add op && git commit -qm op && git switch -q team/batch")

    def test_land_commit_told_to_end_ends_its_gate_and_leaves_nothing_behind(self):
        for gate, limit in ((HANGS, ""), (HANGS, "@gate-timeout 5\n"), (f"trap '' TERM INT; {HANGS}", "")):
            with self.subTest(gate=gate[:4], limit=limit):
                e = self.team(f"coder1 | builder | * | Coder\n@fast-gate {gate}\n{limit}", [item(1, "core")])
                self.op(e)
                before = self.main(e), self.main(e, "worktree", "list")
                p = self.program(e, "land-commit", e.repo, "op")
                pids = self.gates(e, p)
                for _ in range(3):  # a second time changes nothing
                    system.tell_to_end(p.pid)
                self.assertEqual(p.wait(30), 143)
                self.assertEqual([n for n in pids if n in system.processes()], [])
                self.assertEqual((self.main(e), self.main(e, "worktree", "list")), before)
                self.assertEqual([d for d in os.listdir(e.home) if "-land." in d], [])
                self.assertTrue(free(f"{e.repo}/.git/auto-team/.land.lock"))

    @store_powershell
    def test_a_powershell_from_the_store_ends_before_the_landing_lock_is_free(self):
        """Told to end, as with an agent's session: T land and T heavy clean nothing up, but what they run ends first."""
        with contextlib.ExitStack() as left:
            there = tempfile.mkdtemp(prefix="wit").replace("\\", "/")
            left.callback(delete, there)
            stays = Stays(there)
            e = self.team(TEAM + KEEPER + f"@fast-gate echo; {stays.line}; true\n", [item(1, "core")])
            self.hand_in(e)
            board, land = f"{e.repo}/.git/auto-team", f"{e.repo}/.git/auto-team/.land.lock"

            def state():
                """main, and every file of the board but the landing's own log."""
                files = [os.path.join(d, f) for d, _, names in os.walk(board) for f in names if not f.startswith("land-") and d != f"{board}\\slots"]
                return self.main(e), {f: e.read(f) for f in files}
            before = state()
            for argv in ("land",), ("heavy", "bash", "-c", f"{stays.line}; true"):
                with self.subTest(argv[0]):
                    stays.again()
                    p = self.program(e, *argv, cwd=f"{e.repo}-keeper")
                    e.until(lambda: stays.up() or p.poll() is not None, 40, "the command to be at work")
                    self.assertEqual((p.poll(), free(land)), (None, argv[0] != "land"))
                    for _ in range(3):
                        system.tell_to_end(p.pid)
                    e.until(lambda: free(land) if argv[0] == "land" else p.poll() is not None, 20, "the end", every=0.01)
                    still = stays.still()
                    self.assertEqual(p.wait(20), 143)
                    after = state()
                    self.assertEqual(after[0], before[0])
                    self.assertEqual({f: text for f, text in after[1].items() if before[1].get(f) != text}, {} if argv[0] == "heavy" else {f"{board}\\.land.lock": ""})
                    self.assertLessEqual(before[1].keys(), after[1].keys())
                    before = after
                    self.assertEqual(still, [])

    def test_a_landing_that_is_killed_can_be_made_again(self):
        e = self.team(TEAM + KEEPER + f"@fast-gate {HANGS}\n", [item(1, "core")])
        self.hand_in(e)
        self.op(e)
        before = self.main(e)
        for argv, where in ((("land",), f"{e.repo}-keeper"), (("land-commit", e.repo, "op"), e.repo)):
            with self.subTest(argv[0]):
                p = self.program(e, *argv, cwd=where)
                pids = self.gates(e, p)
                p.kill()
                p.wait()
                for pid in pids:
                    self.gone(e, pid)
                self.assertEqual((self.main(e), free(f"{e.repo}/.git/auto-team/.land.lock")), (before, True))
        e.write("h/pass", "")
        self.assertIn("LANDED: c1-001", e.team("land", cwd=f"{e.repo}-keeper").stdout)
        self.assertIn("landed op on main", e.team("land-commit", e.repo, "op").stdout)
        self.assertEqual(self.main(e, "show", "main:1", "main:op"), "1\nop")
        self.assertIn("- [x] c1-001 DONE(", self.main(e, "show", "main:docs/goals/cycle-1/BACKLOG.md"))
        self.assertEqual(os.listdir(f"{e.repo}/.git/auto-team/ready"), [])

    def test_what_a_hook_leaves_behind_does_not_hold_up_land_commit(self):
        e = self.team("coder1 | builder | * | Coder\n@fast-gate true\n", [item(1, "core")])
        self.op(e)
        with open(f"{e.repo}/.git/hooks/post-merge", "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\nsleep 60 & cat /proc/$!/winpid >"$HOME/left"\n')
        begun = time.monotonic()
        with open(f"{e.tmp}/said", "w", encoding="utf-8") as out:  # not a pipe: it would wait for the hook's program itself
            r = subprocess.run([*system.PROGRAM, "land-commit", e.repo, "op"], cwd=e.home, env=e.env, stdin=subprocess.DEVNULL, stdout=out, stderr=out, timeout=50)
        self.addCleanup(system.tell_to_end, int(e.read(e.home, "left")))
        self.assertLess(time.monotonic() - begun, 40)
        self.assertEqual((r.returncode, self.main(e, "show", "main:op")), (0, "op"), e.read(e.tmp, "said"))
        self.assertEqual([d for d in os.listdir(e.home) if "-land." in d], [], e.read(e.tmp, "said"))

    def test_read_only_files_do_not_keep_a_checkout(self):
        gate = "mkdir -p made/x; echo 1 >made/x/f; attrib +R 'made\\x\\f'; git init -q own; echo KEY=1 >own/a; git -C own add a; git -C own commit -qm a"
        e = self.team(f"coder1 | builder | * | Coder\n@fast-gate {gate}\n", [item(1, "core")])
        self.op(e)
        r = e.team("land-commit", e.repo, "op")
        self.assertEqual((r.stderr, [d for d in os.listdir(e.home) if "-land." in d]), ("", []))

    def test_wontfix_gives_the_claim_back_when_it_is_cut_short(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core"), item(2, "core")])
        claims = lambda: os.listdir(f"{e.repo}/.git/auto-team/claims")
        reader, writer = os.pipe()  # whoever reads what it says has gone
        os.close(reader)
        r = subprocess.run([*system.PROGRAM, "wontfix", e.repo, "c1-001", "no"], cwd=e.repo, env=e.env, stdout=writer, stderr=subprocess.PIPE, encoding="utf-8", timeout=60)
        os.close(writer)
        self.assertEqual((r.returncode, r.stderr, claims()), (141, "", []))
        origin, up, go = (f"{e.tmp}/{n}" for n in ("origin.git", "up", "go"))
        e.sh("git", "init", "-q", "--bare", origin)
        e.sh("git", "remote", "add", "origin", origin)
        with open(f"{e.repo}/.git/hooks/pre-push", "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\n: >{up}\n{until_there(go)}\n")
        p = self.program(e, "wontfix", e.repo, "c1-002", "no")
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(up), 20, "the push to start")
        self.assertEqual(claims(), ["c1-002"])
        system.tell_to_end(p.pid)
        self.assertEqual((p.wait(20), claims()), (143, []))
        e.write("go", "")  # the push goes on without it
        e.until(lambda: e.sh("git", "rev-parse", "main", cwd=origin, check=False).stdout.strip() == self.main(e), 20, "main at origin")

    def test_a_landing_s_push_asks_for_no_login_in_a_window_and_says_how_to_get_one(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        e.sh("git", "remote", "add", "origin", "https://example.invalid/app.git")
        said = "fatal: Cannot prompt because user interactivity has been disabled."
        fake_program(f"{e.tmp}/mine/git", f"""#!/bin/bash
[[ $1 != push ]] || {{ echo "$GCM_INTERACTIVE" >{e.tmp}/asks; echo "{said}"; exit 128; }}
exec {real("git")} "$@"
""")
        r = e.team("wontfix", e.repo, "c1-001", "no", PATH=f"{e.tmp}/mine{os.pathsep}{e.env['PATH']}")
        self.assertIn("auto-team: pushing main failed;", r.stdout)
        self.assertEqual(e.read(e.tmp, "asks"), "never\n")
        self.assertEqual(e.read(e.repo, ".git/auto-team/push-failed").splitlines()[2],
                         f"{said} (no login is saved: run 'git push --dry-run origin main' once by hand in this repository, and sign in)")

    def test_the_batch_guard_knows_what_git_is_doing(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        git = lambda line, **env: e.sh("bash", "-c", line, check=False, **env)
        old = {"GIT_COMMITTER_DATE": f"{int(time.time()) - 7200} +0000"}
        for branch in "one", "two":
            self.assertEqual(git(f"git switch -q -c {branch} main && echo {branch} >{branch} && git add {branch} && git commit -qm {branch}").returncode, 0)
        r = git("git switch -q team/batch && git merge -q --no-ff -m 'Merge one' one", **old)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = git("git merge -q --no-ff -m 'Merge two' two")
        self.assertNotEqual(r.returncode, 0)
        self.assertRegex(r.stderr, r"team/batch has been open 2h0m, past the 60-minute cap, so no new items go into it\.")
        git("git merge --abort; git reset -q --hard")
        r = git("echo fix >one && git commit -qam fix")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("so it takes no fixes:", r.stderr)
        git("git reset -q --hard")
        for what in ("echo >>docs/goals/cycle-1/note && git add docs && git commit -qm note",
                     "git update-ref refs/heads/main $(git commit-tree -p main -m on 'main^{tree}') && git merge -q --no-edit main",
                     "git revert --no-edit -m 1 $(git log --format=%H --merges --grep='^Merge one')"):
            with self.subTest(what):
                r = git(what)
                self.assertEqual(r.returncode, 0, r.stderr)


class Killed(Case):
    """Not told to end: Task Manager, a crash, the power."""

    def test_the_next_command_after_a_start_that_was_killed(self):
        e, start = self.env()
        p, go = self.hold(e, "/run .*omp-app-coder1$", *start)
        p.kill()
        p.wait()
        go()
        e.until(lambda: "coder1" in self.up(e), 30, "the agent it was at")  # its runner goes on alone
        said = e.team("resume", e.repo).stdout
        self.assertIn("ended before every agent was running", said)
        command = re.search(r"'(python .*?)' starts the team", said)[1]
        r = e.sh("bash", "-c", command, cwd=e.tmp)
        self.assertIn("Stopping the running team first: tester, coder1 (", r.stdout)
        self.assertEqual((self.up(e), os.path.exists(f"{e.home}/.omp/auto-team/app/start-failed")), (["lead", "coder1", "coder2"], False))
        # And one that was stopping the team before it.
        p, go = self.hold(e, "/change .*omp-app-coder1 ", *start)
        p.kill()
        p.wait()
        go()
        e.until(lambda: "coder1" not in self.up(e), 30, "the agent it was at")
        self.assertEqual((self.up(e), free(f"{e.repo}/.git/auto-team/.land.lock")), (["coder2"], True))
        before = self.all_started(e)
        e.team(*start)
        e.until(lambda: not set(before.values()) & {s["pid"] for s in self.sessions(e).values()}, 30, "three new sessions")
        self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])

    def test_a_start_while_the_runner_of_a_killed_one_is_still_at_work(self):
        """Only the program is killed: what it had start an agent goes on, and must not bring that up with the old goal beside the new start."""
        # The second roster does not have the agent it was at. "app (2)" ends in a letter that a run's name has not, but its agents' have a _ for it.
        for repo, names in ("app", ("lead", "coder1", "coder2")), ("app", ("lead", "coder2")), ("app (2)", ("lead", "coder2")):
            with self.subTest(repo=repo, names=names):
                e = Env()
                self.addCleanup(e.__exit__)
                e.repo = f"{e.home}/{repo}"
                os.makedirs(e.repo, exist_ok=True)
                e.git_repo([item(1, "core")])
                p, go = self.hold(e, "/run .*-coder1$", "start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM))
                p.kill()
                p.wait()
                roster = e.write("second", "".join(line + "\n" for line in (LEAD + TEAM).splitlines() if line.split()[0] in names))
                second = self.program(e, "start", e.repo, "Second goal", "@" + roster, AUTO_TEAM_PREFLIGHT="0")
                lines = []
                reader = threading.Thread(target=lambda: lines.extend(iter(second.stdout.readline, "")))
                reader.start()
                # The worst moment to let it go on: the new start has looked who is up, and has come to the agents.
                with contextlib.suppress(AssertionError):
                    e.until(lambda: f"Started '{run_name(e.repo)}' " in "".join(lines), 12, every=0.05)
                go()
                reader.join(90)
                said = "".join(lines)
                p.communicate(timeout=60)  # its runner has ended too
                self.assertEqual((second.wait(10), self.up(e)), (0, [*names]), said)
                self.assertNotIn("did not start", said)
                self.assertIn(f"Team of {len(names)} running", said)
                goals = lambda: [os.path.basename(s["dir"]) for s in self.every_session(e) if s["pid"].runs()
                                 and "Second goal" in s["argv"][s["argv"].index("--goal") + 1]]
                e.until(lambda: len(goals()) >= len(names), 30, "every agent's session")
                everyone = [s["dir"] for s in self.every_session(e) if s["pid"].runs()]
                self.assertEqual((sorted(goals()), sorted(everyone)), ([os.path.basename(self.checkout(e, a)) for a in names],) * 2, self.who_runs(e))

    def test_a_stop_while_the_runner_of_a_killed_start_is_still_at_work(self):
        """The first start of a team: until the runner has recorded the run, there is nothing to stop."""
        e, start = self.env()
        reached, go = f"{e.tmp}/reached", f"{e.tmp}/go"
        # The runner has its lock and looks for Python; the run's files come later.
        fake_program(f"{e.tmp}/slow/python", f'if [ "$*" = --version ]; then : >{reached}; {until_there(go)}; fi\nexec {real("python")} "$@"\n')
        p = self.program(e, *start, AUTO_TEAM_PREFLIGHT="0", PATH=f"{e.tmp}/slow{os.pathsep}{e.env['PATH']}")
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(reached) or p.poll() is not None, 60, "the runner to look for Python")
        self.assertFalse(os.path.exists(f"{e.runs}/omp-app.dir"))
        p.kill()
        p.wait()
        stop = self.program(e, "stop", e.repo)
        with contextlib.suppress(AssertionError):
            e.until(lambda: stop.poll() is not None, 10)
        e.write("go", "")
        said = stop.communicate(timeout=90)[0]
        self.assertEqual((system.runner_at_work(e.runs, ["omp-app"]), stop.returncode, self.up(e)), ("", 0, []), said)

    def test_a_runner_at_work_is_named_and_one_of_another_project_holds_up_nobody(self):
        e, start = self.env()
        web = f"{e.home}/app-web"
        os.mkdir(web)
        p = subprocess.Popen([*e.RUNNER, "start", web, "My own"], cwd=e.home, env={**e.env, "FAKE_HOLD": "/run"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.addCleanup(p.wait, 60)
        self.addCleanup(e.write, "go", "")
        e.until(lambda: os.path.exists(f"{e.tmp}/reached"), 60, "schtasks to be called")
        self.assertIn("Team of 3 running", e.team(*start, timeout=50).stdout)
        self.assertEqual(system.runner_at_work(e.runs, ["omp-app", "omp-app-coder1"], 1), "")
        said = system.runner_at_work(e.runs, ["omp-app", "omp-app-web"], 1)
        self.assertRegex(said, rf"\Aauto-omp\.ps1 has been starting or stopping omp-app-web for 1 seconds.* Stop-Process -Id {p.pid}\Z")

    def test_the_next_command_after_a_stop_that_was_killed(self):
        e, start = self.env()
        e.team(*start)
        for then, up in (("stop", []), ("resume", ["lead", "coder1", "coder2"])):
            with self.subTest(then):
                e.team(*start)
                p, go = self.hold(e, "/change .*omp-app-coder1 ", "stop", e.repo)
                p.kill()
                p.wait()
                go()
                e.until(lambda: self.up(e) == ["coder2"], 30, "the agent it was at to end")
                r = e.team(then, e.repo)
                self.assertEqual((r.stderr, self.up(e)), ("", up))


class Places(Case):
    def whole(self, e, T, goal="Build it", crlf=False):
        """A team from its start to its stop, with the commands as people and agents type them."""
        end = "\r\n" if crlf else "\n"
        roster = f"{LEAD}{TEAM}{KEEPER}@fast-gate test -f 1 && cat 1{end}@remind docs/card.md{end}".replace("\r\n", "\n").replace("\n", end)
        for name, text in (("roster", roster), ("goal.md", goal + end), ("more", f"core, S, P1: More — it works as said{end}")):
            with open(f"{e.home}/{name}", "w", encoding="utf-8", newline="") as f:
                f.write(text)
        with open(f"{e.repo}/docs/card.md", "w", encoding="utf-8", newline="") as f:
            f.write(f"Mind the gap.{end}")

        def run(line, cwd=e.home):
            said = e.sh("bash", "-c", line, cwd=cwd).stdout
            said.encode()  # all of it is UTF-8, also what auto-omp.ps1 has said
            return said
        repo = shlex.quote(e.repo)
        started = run(f"{T} start {repo} @goal.md @roster")
        self.assertIn(f"Team of 4 running on {self.main(e, 'rev-parse', '--show-toplevel')}. ", started)  # of a drive that subst made git says what it stands for
        self.all_started(e, 4)
        told = re.search(r"Team tool:\s*`([^`]+)`", self.sessions(e)["coder1"]["argv"][self.sessions(e)["coder1"]["argv"].index("--goal") + 1])[1]
        self.assertEqual(told, T)
        self.assertEqual(self.sessions(e)["coder1"]["card"].strip(), "Mind the gap.")
        base = self.main(e)
        run(f"{T} add {repo} @more")
        self.assertIn("claimed c1-001", self.types(e, "coder1", f"{T} claim c1-001")[1])
        said = self.types(e, "coder1", f"git switch -q -c team/c1-001 main && echo 1 >1 && git add 1 && git commit -qm 1 && {T} submit c1-001 'it is done'")[1]
        self.assertIn("submitted c1-001", said)
        self.assertIn("This session ends in 20 s", said)
        said = self.types(e, "keeper", f"{T} review && git switch -q -c review/c1-001 team/c1-001 && AUTO_TEAM_FRESH=0 {T} reviewed c1-001 fine")[1]
        self.assertIn("c1-001 marked reviewed", said)
        self.assertIn("LANDED: c1-001", self.types(e, "keeper", f"AUTO_TEAM_FRESH=0 {T} land")[1])
        self.assertEqual(self.main(e, "show", "main:1"), "1")
        run(f"{T} wontfix . c1-002 'not now'", e.repo)
        # No commit changes more of the backlog than its own line.
        lines = self.main(e, "log", "--format=", "--numstat", "--no-merges", f"{base}..main", "--", "docs").splitlines()
        self.assertEqual(sorted(lines), [f"1\t{n}\tdocs/goals/cycle-1/BACKLOG.md" for n in (0, 1, 1)])
        self.assertEqual(self.main(e, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertIn("in use: 4\n", run(f"{T} budget"))
        run(f"{T} stop {repo}")
        self.assertEqual(self.up(e, ("lead", "coder1", "coder2", "keeper")), [])
        self.assertIn("in use: 0\n", run(f"{T} budget"))

    def settle(self, e, home, repo):
        e.home, e.repo, e.runs = home, repo, f"{home}/.omp/auto-omp"
        e.env.update(HOME=home, USERPROFILE=home.replace("/", "\\"))
        os.makedirs(repo)

    def test_a_home_and_a_project_with_a_blank_an_umlaut_and_an_apostrophe(self):
        e = Env()
        self.addCleanup(e.__exit__)
        self.settle(e, f"{e.tmp}/Jo D'ö", f"{e.tmp}/Jo D'ö/my app")
        # Auto-OMP lies there too.
        e.scripts = f"{e.home}/Auto-OMP"
        shutil.copytree(ROOT, e.scripts, ignore=lambda _, names: [n for n in names if n in (".git", "tests", "docs", ".superpowers", "__pycache__")])
        e.write("fakes/T.to", f"{e.scripts}/autoteam")
        e.git_repo([item(1, "core")])
        self.whole(e, f'python "{e.scripts}/autoteam"')
        # What the runs before have recorded is read by each of these.
        e.env["AUTO_TEAM_PREFLIGHT"] = "0"  # its backlog has no open item any more
        e.team("start", e.repo, "Second goal")
        self.assertIn("Stopping the running team first: ", e.team("start", e.repo, "Third goal").stdout)
        self.assertEqual((e.team("stop", e.repo).stderr, self.up(e, ("lead", "coder1", "coder2", "keeper"))), ("", []))

    def test_line_ends_of_windows_in_all_that_is_written_by_hand(self):
        for kept in False, True:  # whether git has them in the repository as well
            with self.subTest(kept=kept):
                e = Env()
                self.addCleanup(e.__exit__)
                setting = lambda on: e.write("h/.gitconfig", f"[core]\n\tautocrlf = {on}\n")
                setting("true")
                e.git_repo([item(1, "core")])
                backlog = f"{e.repo}/docs/goals/cycle-1/BACKLOG.md"
                text = f"# Backlog\r\n\r\n- [ ] {item(1, 'core')}\r\n\r\nNotes, which stay as they are\r\n"
                with open(backlog, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                if kept:
                    setting("false")
                e.sh("git", "commit", "-qam", "by hand")
                e.sh("git", "branch", "-f", "main", "HEAD")
                setting("true")
                blob = subprocess.run(["git", "show", "main:docs/goals/cycle-1/BACKLOG.md"], cwd=e.repo, env=e.env, capture_output=True).stdout
                self.assertEqual(b"\r\n" in blob, kept)
                self.whole(e, e.SELF, goal="Build it\r\n\r\nWell", crlf=True)

    def test_another_drive(self):
        letters = [f"{d}:" for d in reversed(string.ascii_uppercase)]
        there = [d for d in letters if os.path.exists(d + "\\")]
        with self.subTest("one that subst made"):
            e = Env()
            self.addCleanup(e.__exit__)
            drive = next(d for d in letters if d not in there)
            os.mkdir(f"{e.tmp}/drive")
            subprocess.run(["subst", drive, f"{e.tmp}/drive".replace("/", "\\")], check=True)
            self.addCleanup(subprocess.run, ["subst", drive, "/d"], check=True)
            self.on(e, drive)
        with self.subTest("one of its own"):
            for drive in there:
                if ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 3 and not os.environ["TEMP"].upper().startswith(drive):  # a fixed disk
                    with contextlib.suppress(OSError):
                        top = tempfile.mkdtemp(prefix="ao", dir=drive + "\\").replace("\\", "/")
                        break
            else:
                self.skipTest("this machine has no other disk to write to")
            self.addCleanup(delete, top)
            e = Env()
            self.addCleanup(e.__exit__)
            self.on(e, top)

    def test_a_place_behind_a_junction(self):
        e = Env()
        self.addCleanup(e.__exit__)
        os.mkdir(f"{e.home}/real")
        subprocess.run(["cmd", "/c", "mklink", "/J", f"{e.home}/link".replace("/", "\\"), f"{e.home}/real".replace("/", "\\")], check=True, stdout=subprocess.DEVNULL)
        self.on(e, f"{e.home}/link")

    def on(self, e, top):
        e.repo = f"{top}/app"
        os.mkdir(e.repo)
        self.addCleanup(lambda: e.team("stop", e.repo, check=False))
        e.git_repo([item(1, "core")])
        self.whole(e, e.SELF)

    def test_a_name_with_other_letters_is_the_same_to_the_program_and_the_runner(self):
        for name in "äpp", "a😀 b", "Größe ü":
            with self.subTest(name):
                e = Env()
                self.addCleanup(e.__exit__)
                e.repo = f"{e.home}/{name}"
                os.mkdir(e.repo)
                e.git_repo([item(1, "core")])
                start = "start", e.repo, "Build it", "@" + e.write("roster", LEAD + TEAM)
                e.team(*start)
                self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])
                self.assertIn("in use: 3\n", e.team("budget").stdout)
                self.assertIn("Stopping the running team first: ", e.team(*start).stdout)
                self.assertIn("This session ends in 3 s", self.types(e, "coder1", f"{e.SELF} fresh 3")[1])
                e.team("stop", e.repo)
                self.assertEqual(self.up(e), [])

    def test_a_path_in_other_letters_is_the_same_place(self):
        """Windows finds App for app, and people type what they like."""
        e, start = self.env()
        e.team(*start)
        other = e.repo.replace("/h/app", "/H/APP").replace("/", "\\")
        self.assertIn("Stopping the running team first: ", e.team("start", other, "Second goal").stdout)
        self.assertEqual(self.up(e), ["lead", "coder1", "coder2"])
        e.team("stop", other)
        self.assertEqual(self.up(e), [])


SAYS = "Grüße — 日本 ✓ 😀"
# In a console of its own: runs a command line there, and then notes what that window shows.
SCREEN = """import ctypes, subprocess, sys
k, n = ctypes.WinDLL('kernel32'), ctypes.c_ulong()
k.CreateFileW.restype = ctypes.c_void_p
screen = ctypes.c_void_p(k.CreateFileW('CONOUT$', 0xC0000000, 3, None, 3, 0, None))
k.SetConsoleScreenBufferSize(screen, ctypes.c_ulong(200 | 500 << 16))
status, rows = subprocess.call(sys.argv[2:], stdin=subprocess.DEVNULL), []
for y in range(200):
    row = ctypes.create_unicode_buffer(401)
    k.ReadConsoleOutputCharacterW(screen, row, 200, ctypes.c_ulong(y << 16), ctypes.byref(n))
    rows.append(row[:n.value].rstrip())
with open(sys.argv[1], 'w', encoding='utf-8', errors='replace') as f:
    f.write('\\n'.join(rows))
sys.exit(status)
"""


class Watch(Case):
    """What a person asks for and reads: logs, report, rate, list and attach."""

    def running(self, **env):
        e, start = self.env(TEAM + KEEPER, **env)
        e.team(*start)
        self.all_started(e, 4)
        return e

    def session(self, e, who):
        """The file of an agent's newest session."""
        import omp_session
        with mock.patch.dict(os.environ, USERPROFILE=e.env["USERPROFILE"]):
            return omp_session.sessions(self.checkout(e, who))[0]

    def says(self, e, who, text=SAYS):
        """Another answer in that session, as omp writes it."""
        now = int(time.time() * 1000)
        with open(self.session(e, who), "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "message", "message": {
                "role": "assistant", "provider": "fäke", "model": "m", "stopReason": "toolUse", "timestamp": now, "completedAt": now, "duration": 2000,
                "usage": {"input": 1200, "output": 600, "cacheRead": 2400}, "content": [{"type": "text", "text": text}]}}, ensure_ascii=False) + "\n")

    def ps1(self, e):
        return f"& '{e.scripts}\\auto-team.ps1'"

    def window(self, e):
        """A PowerShell window: (type a line or press a key, what it shows)."""
        mux = lambda *argv: e.tmux("window", *argv, check=False)
        mux("new-session", "-d", "-s", "window", "-x", "180", "-y", "50", "-c", e.home, "--", shutil.which("pwsh"), "-NoProfile", "-ExecutionPolicy", "Bypass")
        screen = lambda: mux("capture-pane", "-p", "-t", "window").stdout
        e.until(lambda: "PS " in screen(), 20, "the window")

        def types(line, key="Enter"):
            if line:
                mux("send-keys", "-t", "window", "-l", line)
            mux("send-keys", "-t", "window", key)
        return types, screen

    def test_logs_list_report_and_rate(self):
        e = self.running()
        self.says(e, "coder1")
        out = e.team("logs", e.repo, "coder1").stdout
        self.assertRegex(out, rf"(?s)\Acoder1: runner log {re.escape(e.runs)}/omp-app-coder1\.log\nsession: [^\n\\]+\.jsonl\n--- runner ---\n.* starting omp .*\n--- session ---\n")
        self.assertIn(f" says    {SAYS}\n", out)
        r = e.team("logs", e.repo, "nobody", check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "no agent 'nobody' (agents: lead coder1 coder2 keeper)\n"))
        self.assertRegex(e.team("list").stdout, rf"\Aapp +4/4 +running +cycle:1 +autopilot:off +{re.escape(full(e.repo))}\n\Z")
        self.assertRegex(e.team("rate", e.repo).stdout, r"(?m)^  coder1 +10\.0 +█{10}$")
        self.assertRegex(e.team("rate", e.repo, "--short").stdout, r"\A⚡ fäke out 2/s · in 4/s · cached 8/s · hit 67% · 1/4 busy\n\Z")
        self.assertRegex(e.team("rate", e.repo, "--short-advisors").stdout, r"\A👁 advisors out 0/s .*\n\Z")
        ago = lambda minutes: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - minutes * 60))
        with open(f"{e.repo}/.git/auto-team/log", "a", encoding="utf-8") as f:
            f.write(f"[{ago(90)}] coder1 claimed c1-001\n[{ago(60)}] coder1 submitted c1-001 (x)\n")
        out = e.team("report", e.repo, "2").stdout
        self.assertRegex(out, r"(?m)^build \(claim to submit\) +1 +30\.0 +30\.0$")
        self.assertRegex(out, r"(?m)^fäke/m +1 +0 +0 ")
        e.team("stop", e.repo)
        self.assertRegex(e.team("list").stdout, r"\Aapp +0/4 +stopped ")

    def test_ctrl_c_ends_what_goes_on_and_gives_the_window_back(self):
        e = self.running()
        types, screen = self.window(e)
        for line, shows in ((f"{self.ps1(e)} logs app coder1 --follow", "--- session ---"), (f"{self.ps1(e)} rate app --watch", "(every 10 s; Ctrl-C to quit)"),
                            (f"{e.SELF} logs app coder1 --follow", "--- session ---"), (f"{e.SELF} rate app --watch", "(every 10 s; Ctrl-C to quit)")):
            with self.subTest(line):
                types("cls; $before = [Console]::OutputEncoding.CodePage; " + line)
                e.until(lambda: shows in screen(), 30, shows)
                if "logs" in line:  # what comes in meanwhile is shown, whole
                    self.says(e, "coder1", f"{SAYS} {len(line)}")
                    e.until(lambda: f"{SAYS} {len(line)}" in screen(), 20, "the new line")
                types("", "C-c")
                e.until(lambda: re.search(r"PS [^\n]*>\s*\Z", screen()), 15, "the prompt")
                self.assertNotRegex(screen(), "Traceback|KeyboardInterrupt")
                types("'same: ' + ($before -eq [Console]::OutputEncoding.CodePage)")
                e.until(lambda: "same: True" in screen(), 10, "the window's code page as it was")
        self.assertEqual([system.arguments(pid) for pid, (_, name) in system.processes().items() if name == "python" and "--follow" in system.arguments(pid)], [])

    def test_attach_shows_an_agent_and_leaves_it_running(self):
        e = self.running()
        types, screen = self.window(e)
        for who in "", "coder1":
            with self.subTest(who):
                types(f"cls; {self.ps1(e)} attach app {who}")
                e.until(lambda: "fake omp at work" in screen(), 30, "the agent's screen")
                types("", "C-b")
                types("", "d")
                e.until(lambda: re.search(r"PS [^\n]*>\s*\Z", screen()), 15, "the prompt")
        self.assertEqual(self.up(e, ("lead", "coder1")), ["lead", "coder1"])

    def test_attach_leaves_nothing_if_only_the_program_is_ended(self):
        """Not its window, which ends all that is in it. A PowerShell from the Store would stay, and its psmux."""
        e = self.running()
        e.tmux("window", "new-session", "-d", "-s", "window", "-x", "150", "-y", "40", "--", *system.PROGRAM, "attach", e.repo, "coder1")
        e.until(lambda: "fake omp at work" in e.tmux("window", "capture-pane", "-p", "-t", "window", check=False).stdout, 30, "the agent's screen")
        shows = lambda: {pid: argv for pid in system.processes() for argv in [system.arguments(pid)] if "attach" in argv and "new-session" not in argv and "server" not in argv}
        ours = [pid for pid, argv in shows().items() if system.PROGRAM[-1] in argv]
        self.assertEqual(len(ours), 1, shows())
        os.kill(ours[0], signal.SIGTERM)  # ends it at once
        e.until(lambda: not shows(), 10, "the end of what it had started")
        self.assertEqual(self.up(e, ("lead", "coder1")), ["lead", "coder1"])

    def test_attach_says_why_it_shows_nothing(self):
        e = self.running()
        e.team("cancel", e.repo, "coder1")
        r = e.team("attach", e.repo, "coder1", check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertRegex(r.stderr, r"\Aauto-omp: 'omp-app-coder1' is not running\. Start it again with  & '[^']+auto-omp\.ps1' resume '[^']+app-coder1'\n\Z")
        # Another folder's run of that name is not the team's.
        with open(f"{e.runs}/omp-app-coder2.dir", encoding="utf-8") as f:
            was = f.read()
        with open(f"{e.runs}/omp-app-coder2.dir", "w", encoding="utf-8") as f:
            f.write(was.replace("app-coder2", "other\\app-coder2"))
        r = e.team("attach", e.repo, "coder2", check=False)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("auto-omp: the run 'omp-app-coder2' belongs to another project: ", r.stderr)
        with open(f"{e.runs}/omp-app-coder2.dir", "w", encoding="utf-8") as f:
            f.write(was)

    def test_other_letters_arrive_in_a_window_and_in_a_pipeline(self):
        """Nobody who types a command has PYTHONUTF8, and the window has the code page of old."""
        e = self.running()
        self.says(e, "coder1", "Grüße — ✓")
        self.assertNotIn("PYTHONUTF8", e.env)
        pwsh = [shutil.which("pwsh"), "-NoProfile", "-ExecutionPolicy", "Bypass"]
        for argv in ([*pwsh, "-File", f"{e.scripts}/auto-team.ps1", "logs", e.repo, "coder1"], [sys.executable, f"{e.scripts}/autoteam", "logs", e.repo, "coder1"]):
            with self.subTest(argv[0]):
                subprocess.run([sys.executable, "-c", SCREEN, f"{e.tmp}/screen", *argv], env=e.env, creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=60)
                self.assertRegex(e.read(e.tmp, "screen"), "(?m) says    Grüße — ✓$")
        line = (f"[Console]::OutputEncoding = [Text.Encoding]::GetEncoding(850); $x = {self.ps1(e)} logs '{e.repo}' coder1; "
                f"[IO.File]::WriteAllText('{e.tmp}/piped', ($x -match ' says ')); exit [Console]::OutputEncoding.CodePage - 850")
        subprocess.run([*pwsh, "-Command", line], env=e.env, creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=60)
        self.assertRegex(e.read(e.tmp, "piped"), "says    Grüße — ✓$")

    def test_rate_clears_the_window_that_cmd_has_opened(self):
        """Such a window shows the sequence for it as text, until a program says that it means one."""
        e = self.running()
        for_5_s = "import contextlib, subprocess, sys\nwith contextlib.suppress(subprocess.TimeoutExpired): subprocess.run(sys.argv[1:], timeout=5)"
        subprocess.run([sys.executable, "-c", SCREEN, f"{e.tmp}/screen", sys.executable, "-c", for_5_s, *system.PROGRAM, "rate", e.repo, "--watch"],
                       env=e.env, creationflags=subprocess.CREATE_NO_WINDOW, check=True, timeout=60)
        self.assertRegex(e.read(e.tmp, "screen"), r"\AOutput tokens/s [^\x1b\[]*\(every 10 s")

    def test_who_reads_a_file_keeps_nobody_from_writing_to_it_or_removing_it(self):
        """auto-omp.ps1 removes a run's files at each start, and the view reads them all the time."""
        e = Env()
        self.addCleanup(e.__exit__)
        path = e.write("run.route", "äone\n")
        with open(path, encoding="utf-8", opener=system.shared) as reader:
            with open(path, "a", encoding="utf-8") as f:
                f.write("two\n")
            os.remove(path)
            self.assertEqual((reader.read(), os.path.exists(path)), ("äone\ntwo\n", False))
        with self.assertRaises(FileNotFoundError) as gone:
            open(path, opener=system.shared)
        self.assertEqual(gone.exception.errno, 2)

    def test_what_is_to_be_typed_names_what_works_here(self):
        e = self.running()
        home, problem = f"{e.home}/.omp/auto-team/app", lambda: re.search("(?m)^  problem: .*", e.team("status", e.repo).stdout)[0]
        e.write("h/.omp/auto-team/app/plan-failed", "docs/goals/cycle-2/GOAL.md\nFAIL backlog: line 3: bad\n")
        self.assertIn(f"({e.SELF} doctor shows every problem)", problem())
        os.remove(f"{home}/plan-failed")
        for state, command in (("held", f"{e.SELF} start {full(e.repo)} @{full(e.repo)}/docs/goals/cycle-1/GOAL.md"),
                               ("failed: the gate", f"{e.SELF} architect {full(e.repo)} --resume ({e.SELF} doctor {full(e.repo)} --handoff runs the checks)")):
            with self.subTest(state):
                e.write("h/.omp/auto-team/app/architect", state + "\n")
                self.assertTrue(problem().endswith("then: " + command), problem())
        self.assertIn(f"set by hand ({e.SELF} route)", e.team("route", e.repo, "coder1", "fake/fast").stdout)
        said = e.team("status", e.repo).stdout + e.team("route", e.repo).stdout + e.team("help").stdout
        self.assertNotRegex(said, r"auto-(team|omp|plan)\.sh|agent-budget\.sh")
        # The command in a problem can be typed as it is.
        r = e.sh("pwsh", "-NoProfile", "-Command", f"{e.SELF} doctor {full(e.repo)}", check=False)
        self.assertIn("backlog", r.stdout)

    def test_help_is_for_windows(self):
        with Env() as e:
            said = e.team("help").stdout
            self.assertIn("  auto-team.ps1 start  <repo> <goal-text | '@goal-file'> [coders | '@roster-file']", said)
            self.assertIn(f"\n  In Git's bash, and for the agents, this program is: {e.SELF}\n", said)
            self.assertNotRegex(said, "systemd|tmux|(?<!')@(goal|roster|brief)-file")


class Command(Case):
    """auto-team.ps1, for people."""

    def ps1(self, e, *argv, **env):
        return e.sh("pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", *argv, check=False, **env)

    def test_it_hands_on_what_it_is_given(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        script = f"{e.scripts}/auto-team.ps1"
        self.assertRegex(self.ps1(e, "-File", script, "help").stdout, r"\ARun a team ")
        said = "it's \"so\" 50% \\ ü"
        r = self.ps1(e, "-Command", "& '{}' tell coder1 '{}'; exit $LASTEXITCODE".format(script, said.replace("'", "''")))
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        r = self.ps1(e, "-Command", f"& '{script}' tell coder1 '- fix: it' ; exit $LASTEXITCODE")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(re.findall(r"(?m)^(?!##)(.+)$", self.run_as(e, "coder1", "inbox").stdout), [said, "- fix: it"])
        r = self.ps1(e, "-File", script, "claim")
        self.assertEqual((r.returncode, r.stderr), (1, f"auto-team: usage: {e.SELF} claim <item>\n"))

    def test_without_python_it_says_how_to_get_one(self):
        with Env() as e:
            path = os.pathsep.join(d for d in e.env["PATH"].split(os.pathsep) if not any(os.path.exists(os.path.join(d, p)) for p in ("python.exe", "py.exe")))
            r = self.ps1(e, "-File", f"{e.scripts}/auto-team.ps1", "help", PATH=path, LOCALAPPDATA=e.tmp)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertIn("winget install Python.Python.3.12", r.stderr)


if __name__ == "__main__":
    unittest.main()
