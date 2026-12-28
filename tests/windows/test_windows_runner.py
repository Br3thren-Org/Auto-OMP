"""auto-omp.ps1 on Windows, with a fake omp and a fake Task Scheduler. Each name says the rule."""
import json
import os
import re
import string
import subprocess
import sys
import tempfile
import time
import unittest

from .harness import ROOT, WinEnv

sys.path.insert(0, ROOT)
import omp_session  # noqa: E402

RUN = "omp-my_app"
GOAL = 'Say "hi" and \'bye\' in C:\\dir\\ or \\"there\\"\n\n$HOME %PATH% `x` a&b|c<d>e ^ über Ελλάδα 日本語 ✓\nlast line'


def goal_sent(call):
    return call[call.index("--goal") + 1]


class Runner(unittest.TestCase):
    def started(self, e, *args, **env):
        e.omp("start", *(args or (e.project, "Build it")), **env)
        e.until(e.calls, 20, "omp's start")

    def refused(self, e, *args, **env):
        """start refuses and changes nothing. Returns what it said."""
        runs, tasks = os.path.isdir(e.runs) and sorted(os.listdir(e.runs)), e.schtasks()
        r = e.omp("start", *args, check=False, **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(os.path.isdir(e.runs) and sorted(os.listdir(e.runs)), runs)
        self.assertEqual([c for c in e.schtasks()[len(tasks):] if c[0] != "/query"], [])
        return r.stderr

    def test_a_goal_arrives_word_for_word(self):
        with WinEnv() as e:
            e.omp("start", e.project, GOAL)
            e.until(e.calls, 20, "omp's start")
            argv = e.calls()[0]
            self.assertEqual(argv[argv.index("--goal") + 1].rstrip("\n"), GOAL)
            self.assertEqual(argv[argv.index("--approval-mode") + 1], "yolo")
            self.assertNotIn("--model", argv)

    def test_a_goal_may_begin_with_a_dash(self):
        with WinEnv() as e:
            self.started(e, e.project, "- fix: the parser\n- test: it")
            self.assertEqual(goal_sent(e.calls()[0]), "- fix: the parser\n- test: it")

    def test_from_a_goal_file(self):
        with WinEnv() as e:
            e.write("h/goal [1].md", GOAL + "\n\n")
            self.started(e, e.project, "@goal [1].md")  # from the folder start is called in
            self.assertEqual(goal_sent(e.calls()[0]), GOAL)
            e.omp("stop", e.project)
            self.assertIn("cannot read goal file", self.refused(e, e.project, "@none.md"))
            self.assertIn(GOAL, e.read(e.runs, RUN + ".goal.md"))

    def test_a_goal_too_long_for_windows_is_refused(self):
        with WinEnv() as e:
            # Quoting: two quotes around it because of the space, and a backslash for each quote inside.
            for goal in ("x" * 30001, " " + "x" * 29998, '"' * 14999 + "x"):
                self.assertIn("30000", self.refused(e, e.project, "@" + e.write("goal.md", goal)), goal[:3])
            self.assertFalse(os.path.exists(e.runs))
            goal = "x" * 29900 + ' "\\"\\'
            self.started(e, e.project, "@" + e.write("goal.md", goal))
            self.assertEqual(goal_sent(e.calls()[0]), goal)

    def test_a_project_path_with_spaces(self):
        with WinEnv() as e:
            project, state = os.path.join(e.home, "it's [1] & 100% ü"), os.path.join(e.home, "my state")
            os.mkdir(project)
            self.started(e, project + "\\", "Build it", AUTO_OMP_LOG_DIR=state + "\\")
            name = "omp-it_s__1____100"
            self.assertEqual(e.read(state, name + ".dir").strip(), project)
            session = omp_session_file(e, project)
            self.assertEqual(session["cwd"], project)
            self.assertTrue(session["terminal"], "omp needs a real terminal")
            e.omp("stop", project, AUTO_OMP_LOG_DIR=state)

    def test_it_carries_on_after_a_crash(self):
        with WinEnv(AUTO_OMP_RESTART_DELAY="1") as e:
            e.omp("start", e.project, "Build it")
            e.until(e.calls, 20, "omp's start")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertIn("--continue", e.calls()[1])
            self.assertNotIn("--goal", e.calls()[1])
            self.assertEqual([x["event"] for x in e.events(RUN)], ["start", "exit", "restart", "start"])

    def test_a_crash_loop_ends_as_failed(self):
        with WinEnv(FAKE_OMP_DO="crash", AUTO_OMP_RESTART_DELAY="0", AUTO_OMP_MAX_RESTARTS="3") as e:
            e.omp("start", e.project, "Build it", check=False)
            e.until(lambda: e.read(e.runs, "omp-my_app.failed"), 30, "failed")
            self.assertEqual(len(e.calls()), 3)
            self.assertIn("omp exited 3 times in a row", e.omp("status", e.project).stdout)
            self.assertIn("last code 3", e.events(RUN, "failed")[0]["reason"])

    def test_the_wait_before_a_restart_doubles(self):
        with WinEnv(FAKE_OMP_DO="crash", AUTO_OMP_RESTART_DELAY="1", AUTO_OMP_MAX_RESTARTS="4") as e:
            e.omp("start", e.project, "Build it")
            e.until(lambda: e.read(e.runs, RUN + ".failed"), 40, "failed")
            self.assertEqual([x["delay"] for x in e.events(RUN, "restart")], ["1", "2", "4"])

    def test_a_completed_goal_marks_the_run_done(self):
        with WinEnv(FAKE_OMP_DO="complete") as e:
            e.omp("start", e.project, "Build it")
            e.until(lambda: os.path.exists(os.path.join(e.runs, RUN + ".done")), 20, "done")
            e.until(lambda: "Press Enter to close." in e.mux(RUN, "capture-pane", "-p", "-t", RUN).stdout, 10, "the last message")
            self.assertIn("(run marked done)", e.omp("status", e.project).stdout)
            e.mux(RUN, "kill-server")
            e.omp("__launch", RUN, e.runs)
            self.assertFalse(e.live(RUN))
            self.assertEqual(len(e.calls()), 1)

    def test_a_clean_exit_with_an_unfinished_goal_starts_again(self):
        with WinEnv(FAKE_OMP_DO="quit", AUTO_OMP_RESTART_DELAY="0") as e:
            e.omp("start", e.project, "Build it")
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertIn("--continue", e.calls()[1])
            self.assertFalse(os.path.exists(os.path.join(e.runs, RUN + ".done")))
            self.assertIn("goal is still active after a clean exit", e.read(e.runs, RUN + ".log"))

    def test_stop_ends_everything_and_stays_off(self):
        with WinEnv() as e:
            self.started(e)
            pids = e.pids()[0]
            self.assertTrue(all(map(e.alive, pids)))
            status = e.omp("status", e.project).stdout
            self.assertRegex(status, r"starts at logon: +yes\s+running now: +yes")
            e.omp("stop", e.project)
            self.assertFalse(any(map(e.alive, pids)))
            self.assertFalse(e.live(RUN))
            self.assertRegex(e.task(RUN), r"(?s)<Settings>.*<Enabled>false</Enabled>")
            status = e.omp("status", e.project).stdout
            self.assertRegex(status, r"starts at logon: +no\s+running now: +no")

    def test_resume_continues(self):
        with WinEnv() as e:
            self.started(e)
            e.omp("stop", e.project)
            e.write(f"h/.omp/auto-omp/{RUN}.done", "")
            e.omp("resume", e.project)
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertIn("--continue", e.calls()[1])
            self.assertFalse(os.path.exists(os.path.join(e.runs, RUN + ".done")))
            self.assertRegex(e.task(RUN), r"(?s)<Settings>.*<Enabled>true</Enabled>")
            e.omp("resume", e.project)  # while it runs: a restart
            e.until(lambda: len(e.calls()) > 2, 20, "a third start")
            self.assertFalse(e.alive(e.pids()[1][0]))
            r = e.omp("resume", e.home, check=False)
            self.assertEqual((r.returncode, "no run recorded" in r.stderr), (1, True))

    def test_a_second_start_is_refused_while_it_runs(self):
        with WinEnv() as e:
            self.started(e)
            for project in (e.project, e.project.upper()):  # Windows paths mean the same in any case
                self.assertIn("already running", self.refused(e, project, "Another goal"))
            self.assertEqual(e.read(e.runs, RUN + ".goal.md").strip(), "Build it")
            self.assertEqual(len(e.calls()), 1)

    def test_the_agent_budget_counts_live_runs(self):
        with WinEnv(AUTO_AGENT_BUDGET="", AUTO_OMP_AGENTS="3") as e:
            e.write("h/.config/auto-omp/budget", "5\n")
            other = os.path.join(e.home, "other")
            os.mkdir(other)
            self.started(e)
            said = self.refused(e, other, "Build it")
            self.assertIn("3 of 5 agents already in use, and this run needs 3", said)
            self.assertIn(RUN, said)
            e.omp("stop", e.project)
            e.omp("start", other, "Build it")
            r = e.omp("resume", e.project, check=False)
            self.assertEqual((r.returncode, e.live(RUN)), (1, False))

    def test_a_setting_that_makes_no_sense_is_refused(self):
        with WinEnv() as e:
            for name, value in (("AUTO_OMP_MAX_RESTARTS", "many"), ("AUTO_OMP_AGENTS", "-1"), ("AUTO_OMP_RESTART_DELAY", "1.5"),
                                ("AUTO_OMP_MODEL", "opus"), ("AUTO_OMP_CONFIG", "none.yml"), ("AUTO_AGENT_BUDGET", "lots")):
                with self.subTest(name):
                    self.assertIn(name, self.refused(e, e.project, "Build it", **{name: value}))

    def test_an_omp_that_is_a_script_is_refused(self):
        with WinEnv() as e:
            script = e.write("npm/omp.cmd", "@echo off\r\n")
            for env in ({"AUTO_OMP_BIN": script}, {"PATH": os.path.dirname(script) + os.pathsep + e.env["PATH"]}):
                self.assertIn("omp.cmd is a script", self.refused(e, e.project, "Build it", **env))

    def test_a_missing_program_is_named_with_its_install_command(self):
        with WinEnv() as e:
            system = os.path.join(os.environ["SystemRoot"], "System32")
            store = os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps")  # pwsh, and the python.exe that opens the Store
            only = os.pathsep.join((system, os.path.dirname(e.pwsh), store))
            said = self.refused(e, e.project, "Build it", PATH=only)
            for command in ("winget install marlocarlo.psmux", "winget install Git.Git", "winget install Python.Python.3.12",
                            "irm https://omp.sh/install.ps1 | iex"):
                self.assertIn(command, said)

    def test_a_task_that_does_not_run_is_reported(self):
        with WinEnv(FAKE_NO_LOGON="1") as e:
            r = e.omp("start", e.project, "Build it", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("the run is set up but did not start: Windows starts it only while", r.stderr)
            self.assertIn("It starts at the next logon.", r.stderr)
            self.assertIn("<Enabled>true</Enabled>", e.task(RUN))

    def test_a_run_that_cannot_start_says_why(self):
        with WinEnv() as e:
            self.started(e)
            e.omp("stop", e.project)
            e.write(f"h/.omp/auto-omp/{RUN}.dir", os.path.join(e.home, "gone") + "\n")
            e.omp("__launch", RUN, e.runs)
            e.until(lambda: "gone" in e.read(e.runs, RUN + ".failed"), 20, "failed")

    def test_the_task_asks_for_no_rights_and_has_no_time_limit(self):
        with WinEnv() as e:
            self.started(e)
            xml = e.task(RUN)
            for part in ("<RunLevel>LeastPrivilege</RunLevel>", "<LogonType>InteractiveToken</LogonType>",
                         "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>",
                         "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", "<LogonTrigger>"):
                self.assertIn(part, xml)
            self.assertNotIn("Password", xml)

    def test_list_and_goal_state(self):
        with WinEnv() as e:
            self.assertIn("no runs recorded", e.omp("list").stdout)
            self.assertEqual(e.omp("goal-state", e.project).stdout.strip(), "none")
            self.started(e)
            e.until(lambda: e.omp("goal-state", e.project).stdout.strip() == "active", 10, "an active goal")
            self.assertEqual(e.omp("goal-state", e.project, str(int(time.time()) + 100)).stdout.strip(), "none")
            self.assertRegex(e.omp("list").stdout, rf"{RUN} +running +boot:enabled +{re.escape(e.project)}")
            e.omp("stop", e.project)
            self.assertRegex(e.omp("list").stdout, rf"{RUN} +stopped +boot:disabled")
            self.assertEqual(e.omp("goal-state", e.project, "soon", check=False).returncode, 1)

    def test_help_quotes_the_goal_file(self):
        with WinEnv() as e:
            r = e.omp(check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("'@goal.md'", r.stdout)
            self.assertNotRegex(r.stdout, r"[^']@goal")


def omp_session_file(e, project):
    """The first record of the session fake omp wrote for the project."""
    found = []

    def look():
        for folder, _, files in os.walk(os.path.join(e.home, ".omp", "agent", "sessions")):
            found.extend(json.loads(e.read(folder, f).splitlines()[0]) for f in files)
        return found
    e.until(look, 10, f"a session of {project}")
    return found[0]


class Sessions(unittest.TestCase):
    def test_a_junction_is_resolved_and_a_subst_drive_kept(self):
        with tempfile.TemporaryDirectory(prefix="ao") as tmp:
            real, link = os.path.join(tmp, "real"), os.path.join(tmp, "link")
            os.makedirs(os.path.join(real, "app"))
            subprocess.run(["cmd", "/c", "mklink", "/J", link, real], check=True, capture_output=True)
            drive = next(d + ":" for d in reversed(string.ascii_uppercase) if not os.path.exists(d + ":\\"))
            subprocess.run(["subst", drive, real], check=True)
            try:
                name = os.path.basename(omp_session.session_dir(os.path.join(link, "app")))
                self.assertTrue(name.endswith("-real-app"), name)
                self.assertEqual(os.path.basename(omp_session.session_dir(drive + "\\app")), f"--{drive[0]}--app--")
            finally:
                subprocess.run(["subst", drive, "/D"], check=True)
                os.rmdir(link)


if __name__ == "__main__":
    unittest.main()
