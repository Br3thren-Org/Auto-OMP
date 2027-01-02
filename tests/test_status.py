"""What status, list and rate say of a team when something is odd, and a resume that is told to end."""
import contextlib
import importlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, ROSTER, TESTS, WINDOWS, Env, PilotEnv, held, linux  # noqa: E402
from test_doctor import Case  # noqa: E402
sys.path.insert(0, ROOT)
from autoteam.system import pilot_state, server_alive, terminal_alive  # noqa: E402

VIEW = "auto-team-view-app"
ITEM = "c1-001 (core, S, P0): Only — works"


class Status(unittest.TestCase):
    def env(self, repo=None, **env):
        e = Env(FAKE_OMP_IDLE="1", **env)
        self.addCleanup(e.__exit__)
        if repo:
            e.repo = os.path.join(e.tmp, repo)
            os.makedirs(e.repo)
        e.git_repo([ITEM])
        return e

    def a_team(self, e):
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))

    def record(self, e, name, value):
        """Change a setting in what is recorded of the team."""
        path = f"{e.home}/.omp/auto-team/app.team"
        before = e.read(path)
        with open(path, "w", encoding="utf-8") as f:
            f.write(re.sub(f"(?m)^{name}=.*", f"{name}={value}", before))

    def shown(self, e):
        return {l.split()[0]: l.split()[2] for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  ") and len(l.split()) > 4}

    @linux("a psmux server ends with its last session")
    def test_a_terminal_server_without_a_session_is_no_running_agent(self):
        e = self.env()
        self.a_team(e)
        self.assertEqual(self.shown(e)["coder1"], "running")
        e.team("stop", e.repo)
        e.tmux("auto-omp-app-coder1", "-f", "/dev/null", "new-session", "-d", "-s", "x", "sleep 300", ";", "set", "-g", "exit-empty", "off")
        e.tmux("auto-omp-app-coder1", "kill-session", "-t", "x")
        self.assertEqual(self.shown(e)["coder1"], "stopped")

    @linux("SIGSTOP, and timeout(1)")
    def test_an_agent_whose_terminal_server_hangs_holds_up_neither_status_nor_the_view(self):
        e = self.env()
        self.a_team(e)
        used = e.team("status", e.repo).stdout.partition("\n")[0]
        pid = int(e.tmux("auto-omp-app-coder1", "display", "-p", "#{pid}").stdout)
        self.addCleanup(os.kill, pid, signal.SIGCONT)  # else it can't be ended either
        os.kill(pid, signal.SIGSTOP)

        def states(said):
            return {a["id"]: a["state"] == "off" for a in json.loads(said)["agents"]}
        want = dict.fromkeys(("tester", "coder1", "coder2", "keeper"), False)  # it has not said that the session is gone
        self.assertEqual(states(e.sh("timeout", "60", e.scripts + "/auto-team.sh", "status", e.repo, "--json").stdout), want)
        r = e.sh("timeout", "60", e.scripts + "/auto-team.sh", "status", e.repo)
        self.assertRegex(r.stdout, r"(?m)^  coder1 +builder +running ")
        self.assertEqual(r.stdout.partition("\n")[0], used)
        self.assertRegex(e.sh("timeout", "60", e.scripts + "/auto-team.sh", "list").stdout, r"^app +4/4 +running ")
        e.team("view", e.repo, check=False)  # it cannot attach here, but the view is there
        snapshot = lambda: e.read(e.home, ".omp/auto-team/app/state.json")
        e.until(snapshot, 30, "the updater's first snapshot")
        first = snapshot()
        self.assertEqual(states(first), want)
        e.until(lambda: json.loads(snapshot())["written"] > json.loads(first)["written"], 30, "the next one")

    @linux("a Unix socket")
    def test_a_terminal_server_that_never_answers_still_counts(self):
        e = Env()
        self.addCleanup(e.__exit__)
        at = f"{e.tmp}/t/tmux-{os.getuid()}"
        os.mkdir(at, 0o700)
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)  # else ending the servers would wait for it
        server.bind(at + "/auto-x")
        server.listen(0)
        with mock.patch.dict(os.environ, TMUX_TMPDIR=e.tmp + "/t"):
            for n in range(4):  # those before fill its queue: at the end one can't even connect
                with self.subTest(n):
                    began = time.monotonic()
                    self.assertTrue(server_alive("auto-x") and terminal_alive("auto-x", "x"))
                    self.assertLess(time.monotonic() - began, 10)
            server.close()
            self.assertEqual((server_alive("auto-x"), terminal_alive("auto-x", "x")), (False, False))

    @linux("tests/windows/test_team.py does it without psmux")
    def test_without_a_tmux_status_still_answers(self):
        """As for cron, whose PATH may lack it, or have a folder in it that the user may not read: then the error is another one."""
        e = self.env()
        self.a_team(e)
        closed = e.tmp + "/closed"
        os.mkdir(closed, 0)
        self.addCleanup(os.rmdir, closed)  # else the environment can't be removed
        path = f"{TESTS}/fakes:{Case.path_without(self, 'tmux')}"
        for more in "", ":" + closed:
            with self.subTest(more):
                r = e.team("status", e.repo, "--json", PATH=path + more, check=False)
                self.assertEqual((r.returncode, r.stderr), (0, ""))
                self.assertEqual({a["id"]: a["state"] for a in json.loads(r.stdout)["agents"]}, dict.fromkeys(("tester", "coder1", "coder2", "keeper"), "off"))

    @linux("tests/windows/test_team.py does it without psmux")
    def test_without_a_tmux_no_start_takes_the_place_of_a_team_that_runs(self):
        """Who can't ask whether an agent runs must not take it for stopped."""
        e = self.env()
        self.a_team(e)
        home = f"{e.home}/.omp/auto-team/app"
        kept = lambda: [e.read(home, f) for f in ("roster", "goal.md")]
        before = kept()
        r = e.team("start", e.repo, "Another goal", "@" + e.write("other", ROSTER.replace("coder2", "coder3")),
                   PATH=f"{TESTS}/fakes:{Case.path_without(self, 'tmux')}", check=False)
        self.assertEqual((r.returncode, kept()), (1, before), r.stderr)
        self.assertRegex(r.stderr, r"(?m)^auto-team: .*No such file or directory: 'tmux'$")
        self.assertEqual(self.shown(e)["coder2"], "running")

    def test_rate_counts_the_agents_of_a_project_outside_the_home_directory(self):
        e = self.env("work/app")
        self.a_team(e)
        d = PilotEnv.sessions(e, e.repo) if WINDOWS else os.path.join(e.home, ".omp/agent/sessions", "-" + e.repo.replace("/", "-") + "--")  # as omp names it
        os.makedirs(d, exist_ok=True)
        now = int(time.time() * 1000)
        with open(d + "/s.jsonl", "w") as f:
            f.write('{"type":"message","message":{"role":"assistant","provider":"fake","model":"m","stopReason":"stop","timestamp":%d,"completedAt":%d,'
                    '"usage":{"input":10,"output":600}}}\n' % (now, now))
        self.assertRegex(e.team("rate", e.repo, "60").stdout, r"(?m)^  lead +10\.0 ")

    def test_a_record_that_cannot_be_read_does_not_hide_the_other_teams(self):
        e = self.env()
        self.a_team(e)
        with open(os.path.join(e.home, ".omp/auto-team/aaa.team"), "w") as f:
            f.write("PHASE=team\n")
        out = e.team("list").stdout
        self.assertIn("aaa: can't be read (", out)
        self.assertRegex(out, r"(?m)^app +4/4 +running ")

    @linux("auto-team.sh hands the environment on in a file")
    def test_a_command_that_got_no_environment_does_nothing(self):
        e = self.env()
        self.a_team(e)
        os.makedirs(e.tmp + "/bin")
        os.chmod(e.write("bin/env", "#!/bin/sh\nexit 1\n"), 0o755)  # as when no process is left to run it in
        main = e.sh("git", "rev-parse", "main").stdout
        e.sh("git", "commit", "-q", "--allow-empty", "-m", "an agent's")
        # Refused to an agent, whom only TMUX gives away.
        r = e.team("land-commit", e.repo, "team/batch", "--no-gate", check=False, PATH=f"{e.tmp}/bin:{e.env['PATH']}", TMUX="/tmp/tmux-0/auto-omp-app,1,0")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: the environment could not be read ('env' did not run); nothing was done\n"))
        self.assertEqual(e.sh("git", "rev-parse", "main").stdout, main)

    @linux("the order of LC_ALL; Windows has the account's, with app2 before app-2")
    def test_teams_are_listed_in_the_order_of_their_files(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team")
        for name in ("app-2", "app2"):
            shutil.copy(home + "/app.team", f"{home}/{name}.team")
        self.assertEqual([l.split()[0] for l in e.team("list").stdout.splitlines()], ["app-2", "app", "app2"])  # "-" is before ".", and "." before "2"

    def test_status_with_a_worktree_gone_a_budget_that_is_none_and_a_progress_bar_in_the_log(self):
        e = self.env()
        self.a_team(e)
        e.team("stop", e.repo)
        d = PilotEnv.sessions(e, e.repo + "-coder1")
        os.makedirs(d, exist_ok=True)
        with open(d + "/s.jsonl", "w") as f:
            f.write(json.dumps({"type": "mode_change", "mode": "goal", "data": {"goal": {"id": "g", "objective": "x", "status": "complete"}}}) + "\n")
        self.record(e, "AUTOPLAN", 1)  # only then its log is shown
        with open(os.path.join(e.home, ".omp/auto-team/app/pilot.log"), "w", newline="") as f:
            f.write("one\ntwo\n10%\r50%\r100%\nfour\n")
        goal = lambda: [l.split()[3] for l in e.team("status", e.repo).stdout.splitlines() if l.startswith("  coder1 ")]
        self.assertEqual(goal(), ["complete"])
        shutil.rmtree(e.repo + "-coder1")
        self.assertEqual(goal(), ["none"])
        out = e.sh("bash", "-c", '"$0" status "$1" | od -An -c | tr -d " \\n"', e.T, e.repo, AUTO_AGENT_BUDGET="many").stdout
        self.assertIn("0ofmanyteamsize:4", out)
        self.assertIn("pilot:two\\npilot:10%50%100%\\npilot:four\\n", out)

    @linux("Windows moves no repository that an agent stands in; tests/windows/test_team.py moves a stopped team's")
    def test_a_team_whose_repository_has_moved(self):
        e = self.env()
        self.a_team(e)
        home, new = f"{e.home}/.omp/auto-team/app", f"{e.home}/new/app"
        self.record(e, "AUTOPLAN", 1)  # only then its log is shown
        with open(home + "/pilot.log", "w") as f:
            f.write("the last of it\n")
        os.mkdir(f"{e.home}/new")
        os.rename(e.repo, new)
        old = os.environ.get("OLD_TEAM")
        for again in (False, True):  # whether something has made the old path again
            if again:
                os.mkdir(e.repo)
            said = []
            for team in (e.scripts + "/auto-team.sh", *([old] if old else [])):
                with self.subTest(again=again, team=team):
                    ask = lambda command, *more: e.sh(team, command, new, *more, cwd=e.home, check=False)
                    r = ask("status")
                    self.assertEqual(r.returncode, 1)
                    self.assertRegex(r.stdout, r"(?s)^agents in use: 4 of 50 .*\n  coder1 +builder +running .*\n  pilot: the last of it\n")
                    if team != old:
                        self.assertTrue(r.stdout.endswith("  pilot: the last of it\n"), r.stdout)
                        self.assertEqual(r.stderr, f"auto-team: the team is recorded for {e.repo}, and there is no repository there any more: its claims and queue can't be shown\n")
                    r = ask("status", "--json")
                    self.assertEqual((r.returncode, r.stderr, json.loads(r.stdout)["repo"]), (0, "", e.repo))
                    r = ask("rate")
                    self.assertEqual((r.returncode, r.stderr), (0, ""))
                    self.assertRegex(r.stdout, "(?m)^  coder1 ")
                    r = ask("attach", "coder1")
                    self.assertEqual((r.returncode, r.stderr), (1, "open terminal failed: not a terminal\n"))  # it came as far as tmux
                    said.append([])
                    for command in (("logs", "coder1"), ("report",)):
                        r = ask(*command)
                        self.assertEqual((r.returncode, r.stderr), (0, ""))
                        said[-1].append(r.stdout)
            self.assertEqual(said, said[:1] * len(said))

    def test_report_counts_the_calls_of_the_time_asked_and_an_odd_line_costs_only_itself(self):
        state, now = importlib.import_module("team-state"), time.time()
        text = lambda ago: datetime.fromtimestamp(now - ago, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        call = lambda model, at, **more: {"type": "message", "message": {"role": "assistant", "provider": "p", "model": model, "stopReason": "stop", "completedAt": at,
                                                                         "usage": {"input": 1000000, "output": 0, "cacheRead": 0}, **more}}
        used = lambda model, ago: {"type": "model_usage", "provider": "p", "model": model, "stopReason": "stop", "timestamp": text(ago), "usage": {"input": 2000000}}
        odd = [[], ["stopReason"], call("odd", now * 1000, usage=["stopReason"]), call("odd", now * 1000, providerRetries=3, duration="long", usage={"input": "many", "output": None}),
               call("odd", "soon"), {"type": "message", "message": "stopReason"}]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, PI_CODING_AGENT_DIR=f"{d}/agent"):
            team = mock.Mock(dir=f"{d}/board", runs=f"{d}/runs", agents=[{"id": "coder1", "name": "coder1", "dir": f"{d}/app", "run": "omp-app"}])
            team.name = "app"
            sessions = state.omp.session_dir(f"{d}/app")
            for path, lines in {f"{sessions}/s.jsonl": [*odd, call("m", (now - 60) * 1000), used("small", 60), used("small", 7200)],
                                f"{sessions}/s/__advisor.eyes.jsonl": [call("advisor", (now - 60) * 1000), call("advisor", (now - 7200) * 1000)],
                                f"{d}/runs/omp-app.events.jsonl": [None, [1], {"t": "x", "event": "start"}, {"t": now, "event": "start", "reason": None},
                                                                    {"t": now, "event": "start", "reason": "escalated: x"}]}.items():
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.writelines(json.dumps(l) + "\n" for l in lines)
            os.mkdir(f"{d}/board")
            with open(f"{d}/board/log", "w") as f:
                f.write(f"[xx] coder1 claimed c1-001\n[{text(1200)[:-1]}+00:00] coder1 claimed c1-002\n[{text(600)[:-1]}+00:00] coder1 submitted c1-002 (x)\n")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                state.report(team, 1)
                state.logs(team, "coder1", False)
        said = said.getvalue()
        self.assertRegex(said, r"(?m)^build \(claim to submit\) +1 +10\.0 +10\.0$")
        self.assertRegex(said, r"(?m)^p/m +1 +0 +0 +0\.0 +1\.0 ")
        self.assertRegex(said, r"(?m)^p/small +1 +0 +0 +0\.0 +2\.0 ")
        self.assertRegex(said, r"(?m)^p/advisor +1 +0 +0 +0\.0 +1\.0 ")
        self.assertRegex(said, r"(?m)^p/odd +2 +0 +0 +0\.0 +0\.0 ")
        self.assertIn("\nsessions: 2 start, 1 escalated\n", said)

    def test_a_record_without_its_repository_says_what_is_missing(self):
        e = self.env()
        record = f"{e.home}/.omp/auto-team/app.team"
        os.makedirs(os.path.dirname(record))
        with open(record, "w") as f:
            f.write("PHASE=team\n")
        why = f"auto-team: {record} has no REPO, which says where the team's repository is\n"
        for command in (["status"], ["logs", "coder1"], ["report"], ["rate"], ["attach"], ["resume"]):
            with self.subTest(command):
                r = e.team(command[0], e.repo, *command[1:], check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", why))
        r = e.team("list")
        self.assertEqual((r.stdout, r.stderr), (f"app: can't be read ({record})\n", why))

    @linux("systemctl's own words")
    def test_what_systemctl_says_is_shown_by_status_and_not_by_list(self):
        e = self.env()
        self.a_team(e)
        self.record(e, "AUTOPLAN", 1)
        os.mkdir(e.tmp + "/bin")
        with open(e.tmp + "/bin/systemctl", "w") as f:
            f.write("#!/bin/sh\necho Failed to connect >&2\nexit 1\n")
        os.chmod(e.tmp + "/bin/systemctl", 0o755)
        path = f"{e.tmp}/bin:{e.env['PATH']}"
        r = e.team("status", e.repo, PATH=path)
        self.assertEqual(r.stderr, "Failed to connect\n")
        self.assertIn("\nautopilot:    cycle: 1\n", r.stdout)
        r = e.team("list", PATH=path)
        self.assertEqual(r.stderr, "")
        self.assertRegex(r.stdout, "autopilot:unknown ")

    @linux("systemctl")
    def test_without_systemctl_an_autopilots_state_is_not_known(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):  # not by the PATH: no test may lose the fakes from it
            self.assertEqual((pilot_state("app"), pilot_state("app", quiet=True)), ("", ""))

    @linux("LC_ALL")
    def test_unread_inboxes_are_in_the_callers_order(self):
        have = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
        english = next((l for l in have if l.lower() in ("en_gb.utf8", "en_us.utf8", "en_gb.utf-8", "en_us.utf-8")), None)
        if not english:
            self.skipTest("needs an English locale")
        e = self.env()
        self.a_team(e)
        for who in ("B", "a"):
            with open(f"{e.repo}/.git/auto-team/inbox-{who}.md", "w") as f:
                f.write("hello\n")
        shown = lambda **env: [l.split()[2] for l in e.team("status", e.repo, **env).stdout.splitlines() if l.startswith("--- unread: ")]
        self.assertEqual(shown(), ["inbox-B", "inbox-a"])
        self.assertEqual(shown(LC_ALL=english), ["inbox-a", "inbox-B"])

    def test_what_agents_have_written_reaches_the_terminal_as_text(self):
        e = self.env()
        self.a_team(e)
        self.record(e, "AUTOPLAN", 1)
        board = f"{e.repo}/.git/auto-team"
        text = "\x1b]0;x\x07\x1b[2Jred\r50%\tünï\u00a0— \U0001f469\u200d\U0001f4bb \x9b31m" + "long " * 90 + "\x7f\n\n  next\n"
        shown = " ]0;x  [2Jred 50%\tünï\u00a0— \U0001f469\u200d\U0001f4bb  31m" + "long " * 90 + " \n\n  next\n"
        for path, before in ((f"{board}/inbox-coder1.md", "## from coder2 (now)\n"), (f"{board}/log", "[now] "), (f"{e.home}/.omp/auto-team/app/pilot.log", ""),
                             (f"{board}/ready/1-c1-001", "item: c1-001\ncoder: coder1\nbranch: team/c1-001\ncommit: 0\n\nmade\nreviewed-by: ")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", newline="") as f:
                f.write(before + text)
        r = subprocess.run([e.T, "status", e.repo], env=e.env, stdin=subprocess.DEVNULL, capture_output=True)  # as bytes: text would turn \r into a line end
        out = r.stdout.decode()
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        for part in ("--- unread: inbox-coder1 ---\n## from coder2 (now)\n" + shown, "--- recent ---\n[now] " + shown, "[reviewed by " + shown.partition("\n")[0] + "]\n",
                     "".join(f"  pilot: {line}" for line in shown.splitlines(True))):
            self.assertIn(part, out)
        self.assertNotRegex(out, r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

    def test_a_start_that_was_killed_is_a_problem_also_without_an_autopilot(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team/app")
        with open(home + "/start-failed", "w") as f:
            f.write("auto-team.sh start app x\n")
        problem = lambda: [l for l in e.team("status", e.repo).stdout.splitlines() if "problem:" in l]
        self.assertRegex("".join(problem()), "the team did not start: it was killed .* fix that, then: auto-team.sh start app x")
        with held(home):  # as a start has it
            self.assertEqual(problem(), [])

    def test_the_autopilots_own_failure_shows_in_an_architects_part_and_not_once_it_is_off(self):
        e = self.env()
        self.a_team(e)
        home = os.path.join(e.home, ".omp/auto-team/app")
        with open(home + "/pilot.log", "w") as f:
            f.write("[2026-01-01T00:00:00+00:00] the autopilot failed: no room\n")
        self.assertNotIn("no room", e.team("status", e.repo).stdout)
        with open(home + "/architect", "w") as f:
            f.write("working\n")
        self.record(e, "PHASE", "architect")
        self.assertRegex(e.team("status", e.repo).stdout, "problem: autopilot: .*the autopilot failed: no room")

    @linux("tests/windows/test_team.py has a stop that ends a start, and a resume that is told to end")
    def test_stop_ends_a_resume_that_is_under_way(self):
        e = self.env()
        self.a_team(e)
        e.team("stop", e.repo)
        # The second agent's resume waits in systemctl until stop has been typed.
        os.makedirs(e.tmp + "/bin")
        with open(e.tmp + "/bin/systemctl", "w") as f:
            f.write(f'#!/bin/bash\ncase "$*" in *enable*app-coder1*) : >{e.tmp}/at; until [[ -e {e.tmp}/go ]]; do sleep 0.05; done ;; esac\n'
                    f'exec {os.path.dirname(os.path.abspath(__file__))}/fakes/systemctl "$@"\n')
        os.chmod(e.tmp + "/bin/systemctl", 0o755)
        env = {**e.env, "PATH": f"{e.tmp}/bin:{e.env['PATH']}"}
        p = subprocess.Popen([e.scripts + "/auto-team.sh", "resume", e.repo], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.kill)
        e.until(lambda: os.path.exists(e.tmp + "/at"), 30, "the second agent's resume")
        stop = subprocess.Popen([e.scripts + "/auto-team.sh", "stop", e.repo], env=e.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(stop.communicate)
        self.addCleanup(stop.kill)
        self.assertIn("is under way: ending it first", stop.stdout.readline())  # it has told the resume to end
        open(e.tmp + "/go", "w").close()
        self.assertEqual(stop.wait(60), 0)
        self.assertEqual(p.wait(30), 143)
        time.sleep(1)
        self.assertEqual([a for a in ("", "-coder1", "-coder2", "-keeper") if not e.tmux("auto-omp-app" + a, "has-session", check=False).returncode], [])

    @unittest.skipUnless(os.environ.get("OLD_TEAM"), "needs OLD_TEAM, the auto-team.sh of an older checkout")
    def test_a_view_that_the_version_before_opened_goes_on_with_one_updater(self):
        e = self.env()
        self.a_team(e)
        roster = os.path.join(e.home, ".omp/auto-team/app/roster")
        updaters = lambda: e.sh("pgrep", "-f", f"__names {e.repo} {VIEW}$", check=False).stdout.split()
        workers = lambda: e.sh("pgrep", "-f", f"team-state.py watch --repo {e.repo} ", check=False).stdout.split()  # what the older one starts
        server = lambda: e.tmux(VIEW, "display", "-p", "#{pid}").stdout.strip()
        for left in (False, True):  # whether the older updater has lost its first half, and only the worker is left
            with self.subTest(left=left):
                e.sh(os.environ["OLD_TEAM"], "view", e.repo, check=False)  # it cannot attach here, but the view is there
                e.until(lambda: updaters() and workers(), 10, "the updater")
                if left:
                    e.sh("kill", *updaters())
                    e.until(lambda: not updaters(), 10, "the first half's end")
                first, worker, old = updaters(), workers(), server()
                e.team("view", e.repo, check=False)
                time.sleep(0.5)
                self.assertEqual((updaters(), workers()), (first, worker))
                e.team("__ui", e.repo, VIEW, "grid")
                self.assertRegex(e.tmux(VIEW, "display", "-p", "-t", "view:", "#{window_name} #{window_panes}").stdout, "^grid [34]\n$")
                e.sh("sed", "-i", "/^coder2/d" if not left else "$ a scout | reviewer | * | Reads", roster)
                e.team("view", e.repo, check=False)  # another team: the view is built again
                e.until(lambda: len(updaters()) == 1 and updaters() != first and not workers(), 10, "one new updater in the old one's place")
                e.until(lambda: not os.path.exists(f"/proc/{old}"), 10, "the old view's end")
                self.assertEqual(e.tmux(VIEW, "show", "-gv", "@agents").stdout, "tester coder1 keeper" + " scout" * left + "\n")
                self.assertEqual(e.tmux(VIEW, "list-clients", "-F", "#{client_flags}").stdout.count("control-mode"), 1)
                e.tmux(VIEW, "kill-server")
                e.until(lambda: not updaters(), 10, "the updater's end with its view")

    @linux("tmux's view")
    def test_a_view_of_a_team_whose_repository_has_moved(self):
        e = self.env()
        self.a_team(e)
        new = os.path.join(e.home, "new/app")
        os.mkdir(f"{e.home}/new")
        os.rename(e.repo, new)
        old = os.environ.get("OLD_TEAM")
        for team in (e.scripts + "/auto-team.sh", *([old] if old else [])):
            with self.subTest(team=team):
                r = e.sh(team, "view", new, "--grid", cwd=e.home, check=False)
                self.assertEqual((r.returncode, r.stderr), (1, "open terminal failed: not a terminal\n"))  # it came as far as tmux
                self.assertEqual(e.tmux(VIEW, "display", "-p", "-t", "view:", "#{window_name} #{window_panes}", cwd=e.home).stdout, "grid 4\n")
                e.until(lambda: e.tmux(VIEW, "show", "-gqv", "@st1", cwd=e.home).stdout.strip(), 10, "the updater's word on coder1")
                e.sh(team, "__ui", e.repo, VIEW, "open", "coder1", cwd=e.home)
                self.assertEqual(e.tmux(VIEW, "display", "-p", "-t", "view:", "#{window_name}", cwd=e.home).stdout, "coder1\n")
                e.tmux(VIEW, "kill-server", cwd=e.home)
                e.until(lambda: e.sh("pgrep", "-f", f"__names {e.repo} ", cwd=e.home, check=False).returncode, 10, "the updater's end")

    @linux("tmux's view")
    def test_an_updater_that_writes_to_a_client_that_has_gone_goes_on(self):
        e = self.env()
        self.a_team(e)
        code = """import os, sys
sys.path.insert(0, sys.argv.pop(1))
from autoteam import cli, view
def watch(*_):
    r, w = os.pipe()
    os.close(r)
    try:
        os.write(w, b"list-windows")
    except BrokenPipeError:
        print("goes on")
view.state.watch = watch
cli.main()
"""
        self.assertEqual(e.sh(sys.executable, "-B", "-c", code, e.scripts, "__names", e.repo, VIEW).stdout, "goes on\n")

    @linux("tmux's view")
    def test_a_key_in_a_view_that_is_gone_ends_with_tmuxs_own_word(self):
        e = self.env()
        self.a_team(e)
        for act in (["grid"], ["size", "2"], ["page", "next"], ["click", "p1"], ["click", "grid"], ["layout"], ["open", "coder1"]):
            with self.subTest(act):
                r = e.team("__ui", e.repo, VIEW, *act, check=False)
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertRegex(r.stderr, r"^(error connecting to|no server running on) [^\n]*\n$")


if __name__ == "__main__":
    unittest.main()
