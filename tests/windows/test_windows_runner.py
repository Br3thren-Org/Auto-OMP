"""auto-omp.ps1 on Windows, with a fake omp and a fake Task Scheduler. Each name says the rule."""
import contextlib
import json
import os
import msvcrt
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
import unittest
from xml.sax.saxutils import escape

from .harness import ROOT, WinEnv

sys.path.insert(0, ROOT)
import omp_session  # noqa: E402
from autoteam import life  # noqa: E402
from autoteam.system import windows  # noqa: E402

RUN = "omp-my_app"
NUDGE = "Continue the active goal: pick the next open item and keep working. Do not stop to report unless the goal is complete."
STRICT, REMIND = os.path.join(ROOT, "strict-lookups.yml"), os.path.join(ROOT, "remind.ts")
GOAL = 'Say "hi" and \'bye\' in C:\\dir\\ or \\"there\\"\n\n$HOME %PATH% `x` a&b|c<d>e ^ über Ελλάδα 日本語 ✓\nlast line'


def goal_sent(call):
    return call[call.index("--goal") + 1]


def values(call, flag):
    return [call[i + 1] for i, word in enumerate(call[:-1]) if word == flag]


through_conhost = unittest.skipIf(sys.getwindowsversion().build < 22000, "before Windows 11 a task keeps cmd")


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

    def window(self, e):
        """A PowerShell window, for what needs a terminal."""
        e.mux("window", "new-session", "-d", "-s", "window", "-x", "200", "-y", "50", "-c", ROOT, "--",
              e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass")
        self.shows(e, "PS ")

    def enter(self, e, line):
        e.mux("window", "send-keys", "-t", "window", "-l", line)
        e.mux("window", "send-keys", "-t", "window", "Enter")

    def shows(self, e, text, window="window"):
        e.until(lambda: text in e.mux(window, "capture-pane", "-p", "-t", window).stdout, 20, f"'{text}' on the screen")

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
            self.assertEqual(session["cwd"], os.path.realpath(project))  # TEMP can be a short name, RUNNER~1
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
            self.assertRegex(e.omp("status", e.project).stdout, r"omp exited 3 times in a row .*\. Fix it, then: .* resume ")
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
            e.until(lambda: not e.processes("__watch"), 5, "the watcher's end")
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
                said = self.refused(e, e.project, "Build it", **env)
                self.assertIn("omp.cmd is a script", said)
                self.assertIn("npm uninstall -g @oh-my-pi/pi-coding-agent", said)  # it stays first on PATH otherwise

    def test_a_missing_program_is_named_with_its_install_command(self):
        with WinEnv() as e:
            system = os.path.join(os.environ["SystemRoot"], "System32")
            store = os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps")  # pwsh, and the python.exe that opens the Store
            e.fake(os.path.join(e.tmp, "tasks only"), "schtasks", "sys.exit(1)")
            only = os.pathsep.join((os.path.join(e.tmp, "tasks only"), system, os.path.dirname(e.pwsh), store))
            said = self.refused(e, e.project, "Build it", PATH=only, LOCALAPPDATA=e.tmp)
            for command in ("winget install marlocarlo.psmux", "winget install Git.Git", "winget install Python.Python.3.12",
                            "irm https://omp.sh/install.ps1 | iex"):
                self.assertIn(command, said)

    def test_a_task_that_does_not_run_is_reported(self):
        with WinEnv(FAKE_NO_LOGON="1") as e:
            r = e.omp("start", e.project, "Build it", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("the run is set up but did not start: Windows starts it only while", r.stderr)
            self.assertIn("It starts at the next logon.", r.stderr)
            self.assertRegex(r.stderr, r"pwsh\.exe is not on your account's PATH.*conhost")
            self.assertIn("<Enabled>true</Enabled>", e.task(RUN))

    def test_a_run_that_cannot_start_says_why(self):
        with WinEnv() as e:
            self.started(e)
            e.mux(RUN, "kill-server")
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

    def test_without_psmux_nothing_is_changed(self):
        with WinEnv() as e:
            self.started(e)
            other = os.path.join(e.home, "other")
            os.mkdir(other)
            env = {"PATH": e.path(), "LOCALAPPDATA": e.tmp}
            for args in (("stop", e.project), ("resume", e.project), ("attach", e.project), ("status", e.project), ("list",),
                         ("start", other, "Build it")):
                with self.subTest(args[0]):
                    r = e.omp(*args, check=False, **env)
                    self.assertEqual(r.returncode, 1)
                    self.assertTrue(r.stderr.startswith("auto-omp: "), r.stderr)
                    self.assertIn("winget install marlocarlo.psmux", r.stderr)
            self.assertTrue(e.live(RUN))
            self.assertIn("<Enabled>true</Enabled>\n  </Settings>", e.task(RUN).replace("\r", ""))
            # Over ssh it is not on PATH, but where winget puts it.
            links = os.path.join(e.tmp, "Microsoft", "WinGet", "Links")
            os.makedirs(links)
            shutil.copy(os.path.realpath(shutil.which("psmux")), os.path.join(links, "psmux.exe"))
            e.omp("stop", e.project, **env)
            self.assertFalse(e.live(RUN))
            self.assertFalse(any(map(e.alive, e.pids()[0])))

    def test_an_omp_that_is_away_for_a_moment_is_tried_again(self):
        with WinEnv(AUTO_OMP_RESTART_DELAY="1") as e:
            self.started(e)
            omp, away = os.path.join(e.bin, "omp.exe"), os.path.join(e.bin, "away.exe")
            e.kill_omp()
            e.until(lambda: e.events(RUN, "exit"), 10, "the first exit")
            os.rename(omp, away)
            e.until(lambda: len(e.events(RUN, "restart")) > 1, 20, "a restart without omp")
            os.rename(away, omp)
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertEqual(e.events(RUN, "exit")[1]["code"], "127")
            self.assertIn("omp could not be started", e.read(e.runs, RUN + ".log"))
            self.assertIn("--continue", e.calls()[1])
            self.assertEqual(e.events(RUN, "failed"), [])

    def test_status_reads_while_the_loop_writes(self):
        with WinEnv() as e:
            self.started(e)
            # Both sides must allow the other: a reader that doesn't would make the loop's write fail.
            with open(os.path.join(e.runs, RUN + ".route"), "r+"):
                self.assertIn("model: omp default", e.omp("status", e.project).stdout)

    def test_resume_uses_the_omp_the_run_was_started_with(self):
        with WinEnv() as e:
            own, another = e.copy_omp("own"), e.copy_omp("another")
            self.started(e, AUTO_OMP_BIN=own)
            e.omp("stop", e.project)
            os.remove(os.path.join(e.bin, "omp.exe"))
            e.env["PATH"] = e.path() + os.pathsep + os.path.dirname(shutil.which("psmux"))  # from here on: else the real one is next
            e.omp("resume", e.project)
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            e.omp("stop", e.project)
            os.rename(own, own + ".old")
            tasks = len(e.schtasks())
            r = e.omp("resume", e.project, check=False, AUTO_OMP_BIN=another)
            self.assertEqual(r.returncode, 1)
            self.assertIn(own, r.stderr)
            self.assertEqual(len(e.schtasks()), tasks)

    def test_a_command_without_a_project_says_how_to_use_it(self):
        with WinEnv() as e:
            for command in ("start", "resume", "attach", "stop", "status", "goal-state"):
                with self.subTest(command):
                    r = e.omp(command, check=False)
                    self.assertEqual(r.returncode, 1)
                    self.assertIn(f"usage: auto-omp.ps1 {command} <project-dir>", r.stderr)

    def test_a_goal_file_with_pwsh_command(self):
        with WinEnv() as e:
            e.write("h/goal.md", "- fix: the parser")
            script = os.path.join(ROOT, "auto-omp.ps1")
            e.sh(e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script, "start", f"'{e.project}'", "'@goal.md'")
            e.until(e.calls, 20, "omp's start")
            self.assertEqual(goal_sent(e.calls()[0]), "- fix: the parser")

    def test_a_start_from_a_powershell_window(self):
        with WinEnv() as e:
            self.window(e)
            self.enter(e, f"& .\\auto-omp.ps1 start '{e.project}' '- fix: \"it\"'")
            e.until(e.calls, 30, "omp's start")
            self.assertEqual(goal_sent(e.calls()[0]), '- fix: "it"')

    def test_a_goal_in_several_words_is_refused(self):
        with WinEnv() as e:
            self.assertIn("quotes", self.refused(e, e.project, "Build", "it"))

    def test_commands_inside_another_runs_session_act_on_their_own_run(self):
        with WinEnv() as e:
            self.started(e)
            other = os.path.join(e.home, "other")
            os.mkdir(other)
            pane = e.panes()[0]
            self.assertEqual(pane["PSMUX_TARGET_SESSION"], f"auto-{RUN}__{RUN}")
            self.assertIn("running now:     yes", e.omp("status", e.project, **pane).stdout)
            e.omp("start", other, "Build it", **pane)
            e.until(lambda: len(e.calls()) > 1, 20, "the other run's start")
            self.assertEqual(e.panes()[1]["PSMUX_SESSION"], "omp-other")
            self.assertIn("running now:     yes", e.omp("status", other, **pane).stdout)
            e.omp("stop", other, **pane)
            self.assertIn("running now:     no", e.omp("status", other, **pane).stdout)
            self.assertFalse(e.live("omp-other"))
            self.assertTrue(e.live(RUN))
            self.assertTrue(e.alive(e.pids()[0][0]))

    def test_a_stop_during_the_launch_wins(self):
        with WinEnv() as e:
            self.started(e)
            e.mux(RUN, "kill-server")
            e.omp("__launch", RUN, e.runs, FAKE_STOP_AFTER_QUERY="1")  # stopped after it looked
            self.assertIn("<Enabled>false</Enabled>", e.task(RUN))
            self.assertFalse(e.live(RUN))
            e.omp("__launch", RUN, e.runs)  # stopped before
            self.assertFalse(e.live(RUN))

    def test_a_run_without_a_recorded_number_of_agents_counts_as_four(self):
        with WinEnv(AUTO_AGENT_BUDGET="5") as e:
            self.started(e)
            settings = e.read(e.runs, RUN + ".env")
            e.write(f"h/.omp/auto-omp/{RUN}.env", re.sub(r"AGENTS=4\n", "", settings))
            other = os.path.join(e.home, "other")
            os.mkdir(other)
            self.assertIn("4 of 5 agents already in use", self.refused(e, other, "Build it", AUTO_OMP_AGENTS="2"))
            e.omp("stop", e.project)
            r = e.omp("resume", e.project, check=False, AUTO_AGENT_BUDGET="3")
            self.assertIn("this run needs 4", r.stderr)

    def test_goal_state_says_what_went_wrong(self):
        with WinEnv() as e:
            e.fake_python(e.bin, "sys.exit('it broke')")
            r = e.omp("goal-state", e.project, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("it broke", r.stderr)
            self.assertIn("omp_session.py", r.stderr)
            self.assertNotIn("winget", r.stderr)

    def test_files_that_cannot_be_used_are_named(self):
        with WinEnv() as e:
            goal = e.write("goal.md", "Build it")
            with open(goal, "r+b") as f:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 8)
                self.assertRegex(self.refused(e, e.project, "@" + goal), r"^auto-omp: cannot read goal file .*goal\.md: ")
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 8)
            for state in (os.path.join(goal, "state"), "?:\\state"):
                self.assertRegex(self.refused(e, e.project, "Build it", AUTO_OMP_LOG_DIR=state), r"^auto-omp: cannot (write to|use) ")

    def test_an_ended_run_is_started_anew(self):
        for do, mark in (("complete", ".done"), ("crash", ".failed")):
            with self.subTest(do), WinEnv(FAKE_OMP_DO=do, AUTO_OMP_MAX_RESTARTS="1") as e:
                e.omp("start", e.project, "Build it")
                e.until(lambda: os.path.exists(os.path.join(e.runs, RUN + mark)), 20, mark)
                self.assertTrue(e.live(RUN))
                e.omp("start", e.project, "Another goal", FAKE_OMP_DO="stay")
                e.until(lambda: len(e.calls()) > 1, 20, "a second start")
                self.assertEqual(goal_sent(e.calls()[1]), "Another goal")
                self.assertFalse(os.path.exists(os.path.join(e.runs, RUN + mark)))

    def test_a_paused_goal_is_resumed(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", AUTO_OMP_RESTART_DELAY="0") as e:
            self.started(e)
            e.kill_omp()  # omp --continue leaves the goal paused
            e.until(e.typed, 30, "the resumed goal")
            self.assertEqual(e.typed()[0], "/goal resume")
            e.until(lambda: e.omp("goal-state", e.project).stdout.strip() == "active", 10, "an active goal")
            self.assertIn("goal paused (omp was restarted); resuming it", e.read(e.runs, RUN + ".log"))

    def test_an_idle_goal_gets_the_nudge_as_one_line(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", AUTO_OMP_IDLE_MINUTES="0.02") as e:
            e.omp("start", e.project, "Build it")
            e.until(e.typed, 30, "the nudge")
            self.assertEqual(e.typed()[0], NUDGE)
            self.assertTrue(e.events(RUN, "nudge"))

    def test_a_refused_key_blocks_and_resume_tries_again(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", AUTO_OMP_IDLE_MINUTES="0.02", FAKE_OMP_DO="refused") as e:
            e.omp("start", e.project, "Build it")
            e.until(lambda: e.read(e.runs, RUN + ".blocked"), 30, "blocked")
            typed = len(e.typed())
            time.sleep(5)  # several checks
            self.assertEqual(len(e.typed()), typed, "it nudged after it was blocked")
            self.assertIn("BLOCKED: auth: Invalid API key. Fix it, then: ", e.omp("status", e.project).stdout)
            self.assertRegex(e.omp("list").stdout, rf"{RUN} +blocked")
            self.assertEqual([x["reason"] for x in e.events(RUN, "blocked")], ["auth: Invalid API key"])
            # Errors from before the resume don't count: it gets its nudge before it is blocked again.
            e.omp("resume", e.project)
            e.until(lambda: len(e.events(RUN, "blocked")) > 1, 30, "blocked again")
            self.assertEqual(e.typed()[typed:typed + 2], ["/goal resume", NUDGE])

    def test_the_watcher_ends_with_its_loop(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="60") as e:
            self.started(e)
            e.until(lambda: e.processes("__watch"), 10, "the watcher")
            # By itself too, and not only because psmux ends what ran in its session.
            loop = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
            watch = subprocess.Popen([e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ROOT, "auto-omp.ps1"),
                                      "__watch", RUN, e.runs, str(loop.pid)], env=e.env, stdin=subprocess.DEVNULL)
            with self.assertRaises(subprocess.TimeoutExpired):
                watch.wait(4)
            loop.communicate(b"\n")
            self.assertEqual(watch.wait(5), 0)
            for pid in e.processes("__loop"):
                e.sh("taskkill", "/F", "/PID", str(pid))
            e.until(lambda: not e.processes("__watch"), 5, "the watcher's end")

    def watch(self, e):
        """A watcher of its own, and the loop it is for, which lives until its stdin is closed."""
        loop = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
        self.addCleanup(loop.communicate)
        return subprocess.Popen([e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ROOT, "auto-omp.ps1"),
                                 "__watch", RUN, e.runs, str(loop.pid)], env=e.env, stdin=subprocess.DEVNULL), loop

    def test_a_watcher_that_cannot_be_set_up_says_so(self):
        with WinEnv() as e:
            e.write(f"h/.omp/auto-omp/{RUN}.env", "WATCH_SECONDS=1\n")  # and no .dir
            watch, _ = self.watch(e)
            watch.wait(20)
            self.assertRegex(e.read(e.runs, RUN + ".log"), rf"the watchdog could not start: .*{RUN}\.dir")

    def test_a_watcher_without_its_settings_uses_the_defaults(self):
        for settings, checks in (("IDLE_MINUTES=5\n", 0), ("WATCH_SECONDS=1\n", 1)):
            with self.subTest(settings), WinEnv() as e:
                asked = os.path.join(e.tmp, "asked")
                e.fake_python(e.bin, f"open({asked!r}, 'a').write(' '.join(sys.argv[-2:]) + '\\n')\nprint('ok')")
                e.write(f"h/.omp/auto-omp/{RUN}.env", settings)
                e.write(f"h/.omp/auto-omp/{RUN}.dir", e.project + "\n")
                watch, loop = self.watch(e)
                if checks:
                    e.until(lambda: e.read(asked), 20, "a check")
                    self.assertEqual(e.read(asked).splitlines()[0], "10 0")
                else:
                    time.sleep(6)  # the first check comes after a minute, not at once
                    self.assertEqual((e.read(asked), watch.poll()), ("", None))
                loop.stdin.close()
                watch.wait(10)

    def test_the_watcher_ends_with_the_run(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", FAKE_OMP_DO="complete") as e:
            e.omp("start", e.project, "Build it")
            self.shows(e, "Press Enter to close.", RUN)
            self.assertEqual(e.processes("__watch"), [])  # it would type into this window
            self.assertTrue(e.live(RUN))

    def test_a_check_that_cannot_run_is_said_once(self):
        with WinEnv(AUTO_OMP_WATCH_SECONDS="1", AUTO_OMP_IDLE_MINUTES="0.02") as e:
            checks, mended = os.path.join(e.tmp, "checks"), os.path.join(e.tmp, "mended")
            e.fake_python(e.bin, f"if os.path.exists({mended!r}): sys.exit(subprocess.run([sys.executable, *sys.argv[1:]]).returncode)\n"
                                 f"open({checks!r}, 'a').write('x')\nsys.exit('it broke')")
            self.started(e)
            e.until(lambda: len(e.read(checks)) > 3, 30, "several checks")
            log = e.read(e.runs, RUN + ".log")
            self.assertEqual(log.count("the watchdog cannot check the goal"), 1)
            self.assertRegex(log, r"the watchdog cannot check the goal: .*it broke\. It keeps trying")
            self.assertEqual(e.typed(), [])
            e.write("mended", "")
            e.until(e.typed, 30, "the nudge")
            self.assertEqual(len(e.calls()), 1)

    def test_a_model_that_is_not_there_fails_without_a_start(self):
        with WinEnv(AUTO_OMP_MODEL="fake/nosuch") as e:
            e.omp("start", e.project, "Build it", check=False)
            e.until(lambda: e.read(e.runs, RUN + ".failed"), 30, "failed")
            # Not resume: that keeps the model.
            said = ("FAILED: config: model fake/nosuch isn't available (see 'omp models'). "
                    "Set AUTO_OMP_MODEL to one that it lists, then start the run again (resume keeps the old model)")
            status = e.omp("status", e.project).stdout
            self.assertEqual(status.count(said), 2, status)  # its own line, and the log
            self.assertNotIn("Fix it", status)
            self.assertRegex(e.omp("list").stdout, rf"{RUN} +failed")
            self.assertEqual((e.calls(), e.events(RUN, "start")), ([], []))
            # It is there now: the goal was never sent, so this is still the first start.
            e.omp("resume", e.project, FAKE_OMP_MODELS="fake/nosuch")
            e.until(e.calls, 20, "omp's start")
            self.assertEqual(goal_sent(e.calls()[0]), "Build it")

    def test_explicit_model(self):
        with WinEnv(FAKE_OMP_MODELS="fake/default Fake/Strong") as e:
            self.started(e, AUTO_OMP_MODEL="fake/strong:high")
            self.assertEqual(values(e.calls()[0], "--model"), ["fake/strong:high"])
            self.assertIn("model: fake/strong:high (override: AUTO_OMP_MODEL)", e.omp("status", e.project).stdout)
            # A continued session keeps its model.
            e.omp("resume", e.project, AUTO_OMP_MODEL="fake/default")
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertEqual((e.calls()[1][0], values(e.calls()[1], "--model")), ("--continue", ["fake/strong:high"]))

    def test_a_model_list_that_cannot_be_read_stops_nothing(self):
        with WinEnv(FAKE_OMP_MODELS="offline") as e:
            self.started(e, AUTO_OMP_MODEL="fake/strong")
            self.assertEqual(values(e.calls()[0], "--model"), ["fake/strong"])

    def test_sudo_and_runas_are_refused(self):
        sh = os.path.join(os.path.dirname(os.path.dirname(shutil.which("git"))), "bin", "sh.exe")
        commands = [[*shell, f"{name} whoami"] for name in ("sudo", "gsudo", "runas")
                    for shell in (["cmd", "/c"], ["pwsh", "-NoProfile", "-Command"], [sh, "-c"])]
        with WinEnv(FAKE_OMP_RUN=json.dumps(commands)) as e:
            e.omp("start", e.project, "Build it")
            e.until(e.calls, 60, "omp's start")
            self.assertEqual(len(e.ran()), 9)
            said = set()
            for r in e.ran():
                with self.subTest(r["command"]):
                    name = r["command"][-1].split()[0]
                    self.assertEqual((r["code"], r["out"]), (1, ""))
                    self.assertTrue(r["err"].startswith(name + ": refused by Auto-OMP. "), r["err"])
                    said.add(r["err"].strip()[len(name):])
            self.assertEqual(len(said), 1, said)

    def test_allow_sudo(self):
        look = json.dumps([["cmd", "/c", "where", "runas"]])
        for allowed, first in (("0", os.path.join(ROOT, "guard", "windows")), ("1", os.path.join(os.environ["SystemRoot"], "System32"))):
            with self.subTest(allowed), WinEnv(FAKE_OMP_RUN=look, AUTO_OMP_ALLOW_SUDO=allowed) as e:
                self.started(e)
                self.assertEqual(os.path.dirname(e.ran()[0]["out"].splitlines()[0]).lower(), first.lower())

    def test_the_card_ends_the_goal_and_goes_to_omp(self):
        with open(os.path.join(ROOT, "remind-card.md"), encoding="utf-8") as f:
            general = f.read().strip()
        with WinEnv() as e:
            self.started(e, AUTO_OMP_REMIND="general")
            self.assertEqual(goal_sent(e.calls()[0]).replace("\r", ""), "Build it\n\n" + general)
            self.assertEqual(values(e.calls()[0], "-e"), [REMIND])
            self.assertEqual((e.cards()[0]["card"].replace("\r", "").strip(), e.cards()[0]["every"]), (general, "15"))
            e.omp("stop", e.project)
            own = "Use the deploy skill für deploy/.\n"
            card = e.write("h/card.md", own)
            e.omp("start", e.project, "Build it", AUTO_OMP_REMIND="card.md", AUTO_OMP_REMIND_EVERY="7")
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertEqual(goal_sent(e.calls()[1]), "Build it\n\n" + own.strip())
            self.assertEqual(e.cards()[1], {"card": own, "every": "7"})
            # The run has its own copy, and a continued session still repeats it.
            os.remove(card)
            e.omp("resume", e.project)
            e.until(lambda: len(e.calls()) > 2, 20, "a third start")
            self.assertEqual((e.cards()[2], values(e.calls()[2], "-e")), (e.cards()[1], [REMIND]))
            e.omp("stop", e.project)
            self.assertIn("and the reminder card", self.refused(e, e.project, "@" + e.write("goal.md", "x" * 29900), AUTO_OMP_REMIND="general"))
            e.omp("start", e.project, "Build it")  # without a card: the old one is gone
            e.until(lambda: len(e.calls()) > 3, 20, "a fourth start")
            self.assertEqual((goal_sent(e.calls()[3]), values(e.calls()[3], "-e"), len(e.cards())), ("Build it", [], 3))
            self.assertFalse(os.path.exists(os.path.join(e.runs, RUN + ".card.md")))

    def test_strict_lookups_come_before_your_overlay(self):
        with WinEnv() as e:
            mine = e.write("mine.yml", "completion:\n  notify: off\n")
            self.started(e, AUTO_OMP_LOOKUPS="strict", AUTO_OMP_CONFIG=mine)
            self.assertEqual(values(e.calls()[0], "--config"), [STRICT, mine])
            self.assertEqual((values(e.calls()[0], "-e"), e.cards()), ([], []))
            e.omp("stop", e.project)
            e.omp("start", e.project, "Build it", AUTO_OMP_LOOKUPS="strict", AUTO_OMP_CONFIG=mine, AUTO_OMP_REMIND="general")
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertEqual(e.calls()[1][-6:], ["--config", STRICT, "-e", REMIND, "--config", mine])

    def test_settings_that_make_no_sense_change_nothing(self):
        with WinEnv() as e:
            self.started(e)
            e.omp("stop", e.project)
            blank = e.write("blank.md", " \n\n")
            for bad, said in (({"AUTO_OMP_REMIND": "no-such.md"}, "AUTO_OMP_REMIND: no such card, or nothing in it: no-such.md (it takes a file, or 'general')"),
                              ({"AUTO_OMP_REMIND": blank}, "blank.md"), ({"AUTO_OMP_REMIND": e.project}, "my app"),
                              ({"AUTO_OMP_REMIND": "general", "AUTO_OMP_REMIND_EVERY": "0"}, "AUTO_OMP_REMIND_EVERY must be a number of tool results, 1 or more"),
                              ({"AUTO_OMP_REMIND": "general", "AUTO_OMP_REMIND_EVERY": "often"}, "AUTO_OMP_REMIND_EVERY"),
                              ({"AUTO_OMP_LOOKUPS": "on"}, "AUTO_OMP_LOOKUPS must be 'strict', or unset"),
                              ({"AUTO_OMP_IDLE_MINUTES": "soon"}, "AUTO_OMP_IDLE_MINUTES"), ({"AUTO_OMP_WATCH_SECONDS": "0"}, "AUTO_OMP_WATCH_SECONDS")):
                with self.subTest(bad):
                    self.assertIn(said, self.refused(e, e.project, "Another goal", **bad))
                    self.assertEqual(e.read(e.runs, RUN + ".goal.md"), "Build it\n")

    def test_a_goal_that_was_never_sent_is_sent_by_the_next_try(self):
        with WinEnv(AUTO_OMP_RESTART_DELAY="3") as e:
            omp = e.copy_omp("own")
            e.write("own/omp.exe", "no program")
            e.omp("start", e.project, "Build it", AUTO_OMP_BIN=omp)
            e.until(lambda: e.events(RUN, "restart"), 20, "a first try that failed")
            shutil.copy(os.path.join(e.bin, "omp.exe"), omp)
            e.until(e.calls, 20, "omp's start")
            self.assertEqual(goal_sent(e.calls()[0]), "Build it")
            self.assertEqual([x["how"] for x in e.events(RUN, "start")], ["new", "new"])

    def test_python_is_found_where_its_installer_puts_it(self):
        with WinEnv() as e:  # over ssh it is not on PATH
            e.fake_python(os.path.join(e.tmp, "Programs", "Python", "Python312"), "sys.exit(subprocess.run([sys.executable, *sys.argv[1:]]).returncode)")
            own = os.path.normcase(os.path.dirname(sys.executable))
            path = os.pathsep.join(p for p in (e.path() + os.pathsep + os.path.dirname(shutil.which("psmux"))).split(os.pathsep) if os.path.normcase(p) != own)
            env = {"PATH": path, "LOCALAPPDATA": e.tmp}
            self.assertEqual(e.omp("goal-state", e.project, **env).stdout.strip(), "none")
            self.started(e, **env)
            e.omp("resume", e.project, **env)

    def test_resume_without_readable_settings_says_so(self):
        with WinEnv() as e:
            self.started(e)
            e.omp("stop", e.project)
            settings, tasks = os.path.join(e.runs, RUN + ".env"), e.schtasks()

            def refused():
                r = e.omp("resume", e.project, check=False)
                self.assertEqual(r.returncode, 1)
                self.assertRegex(r.stderr, r"^auto-omp: cannot read this run's settings, .*omp-my_app\.env: .*start")
                self.assertEqual(e.schtasks(), tasks)
            with open(settings, "r+b") as f:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 8)
                refused()
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 8)
            e.write(f"h/.omp/auto-omp/{RUN}.env", "")
            refused()
            os.remove(settings)
            refused()

    def test_attach_shows_the_run_and_leaves_it_running(self):
        with WinEnv() as e:
            self.started(e)
            self.window(e)
            self.enter(e, f"cmd /c exit 7; & .\\auto-omp.ps1 attach '{e.project}'")
            self.shows(e, "fake omp at work")
            self.enter(e, "steer it")
            e.until(e.typed, 20, "what was typed")
            self.assertEqual(e.typed(), ["steer it"])
            e.mux("window", "send-keys", "-t", "window", "C-b")
            e.mux("window", "send-keys", "-t", "window", "d")
            self.shows(e, "PS ")
            self.enter(e, '"left with $LASTEXITCODE"')
            self.shows(e, "left with 0")
            self.assertTrue(e.live(RUN))
            self.assertTrue(e.alive(e.pids()[0][0]))
            self.assertEqual((len(e.calls()), e.typed()), (1, ["steer it"]))

    def test_attach_from_inside_psmux_types_nothing_into_the_run(self):
        """psmux asks its terminal for the colours, and what another psmux answers too late arrives as if it were typed: with so many at once some do."""
        with WinEnv() as e:
            self.started(e)
            # Not with -Command: psmux' new-window starts nothing, and says so to nobody, if the program's path has a blank and an argument an &.
            argv = ["--", e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", e.script, "attach", e.project]
            e.mux("window", "new-session", "-d", "-s", "window", "-x", "150", "-y", "40", *argv)
            for _ in range(11):
                r = e.mux("window", "new-window", "-d", "-t", "window", *argv)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            opened = e.mux("window", "list-windows", "-t", "window", "-F", "#{window_index} #{pane_dead} #{pane_start_command}").stdout
            self.assertEqual(opened.count("\n"), 12, opened)
            came, last = 0, time.time()
            while came < 12 and time.time() - last < 60:  # for the next one each: a slow machine takes minutes for twelve. Fewer than eight never showed the fault
                now = e.mux(RUN, "list-clients").stdout.count("\n")
                came, last = (now, time.time()) if now > came else (came, last)
                time.sleep(0.2)
            self.assertEqual(came, 12, "so many windows show the run, and no other came in a minute")
            time.sleep(3)
            e.mux(RUN, "send-keys", "-t", RUN.lower(), "Enter")
            e.until(e.typed, 20, "the line")
            self.assertEqual(e.typed(), [""])

    def test_stopping_a_run_leaves_the_one_with_a_similar_name(self):
        with WinEnv() as e:
            app, second = e.folder("app"), e.folder("app (2)")  # psmux ends every session whose stored name begins alike
            self.started(e, app, "Build it")
            e.omp("start", second, "Build it")
            e.until(lambda: len(e.calls()) > 1, 20, "the second run's start")
            pid = e.pids()[1][0]
            for command in ("stop", "resume"):
                e.omp(command, app)
                self.assertTrue(e.alive(pid), command)
            self.assertIn("running now:     yes", e.omp("status", second).stdout)
            e.omp("stop", second)
            self.assertFalse(e.alive(pid))
            self.assertIn("running now:     yes", e.omp("status", app).stdout)
            self.assertNotIn("__", e.panes()[1]["PSMUX_TARGET_SESSION"].removesuffix("__omp-app__2"))

    def other_project(self, e, project, owner, *commands):
        """start and <commands> for <project> are refused, because its run is <owner>'s, and change nothing. Returns what start says."""
        said = self.refused(e, project, "Another goal")
        self.assertIn("belongs to another project: " + owner, said)
        self.assertIn("or use that path, if it is the same folder", said)
        tasks = [c for c in e.schtasks() if c[0] != "/query"]
        for command in commands:
            with self.subTest(command):
                r = e.omp(command, project, check=False)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", said))
        self.assertEqual([c for c in e.schtasks() if c[0] != "/query"], tasks)
        return said

    def test_a_run_belongs_to_one_folder(self):
        with WinEnv() as e:
            first, second = e.folder("a", "app"), e.folder("b", "app")
            self.started(e, first, "Build it")
            self.other_project(e, second, first, "stop", "status", "resume", "attach")
            self.assertTrue(e.alive(e.pids()[0][0]))
            e.omp("stop", first)
            said = self.other_project(e, second, first)
            self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "Build it\n")
            # The commands it gives remove the other run, and nothing else.
            e.write("h/.omp/auto-omp/omp-app__2.log", "")
            commands = [line for line in said.splitlines() if line.startswith("  ")]
            e.sh(e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "\n".join(commands))
            self.assertEqual((os.listdir(e.runs), e.task("omp-app")), (["omp-app__2.log"], ""))
            e.omp("start", second, "Another goal")
            e.until(lambda: len(e.calls()) > 1, 20, "the second project's start")
            self.assertEqual(e.read(e.runs, "omp-app.dir").strip(), second)

    def background(self, e, *argv, **env):
        """A command of auto-omp.ps1 that is not waited for."""
        return e.background(e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", e.script, *argv, **env)

    def held(self, e, *argv, **env):
        """One that has got as far as /run, which waits: (it, what lets it go on)."""
        p = self.background(e, *argv, FAKE_HOLD="/run", **env)
        e.until(lambda: os.path.exists(os.path.join(e.tmp, "reached")), 30, "the call of schtasks")
        return p, lambda: e.write("go", "")

    def one_session(self, e):
        e.until(lambda: sum(pid.runs() for pid, _ in e.pids()) == 1, 30, "one omp, and no more")

    def test_two_commands_for_one_run_go_one_after_the_other(self):
        for second, says in ((("start", "Another goal"), "already running"), (("resume",), "Resumed"), (("stop",), "stopped")):
            with self.subTest(second[0]), WinEnv() as e:
                first, go = self.held(e, "start", e.project, "Build it")
                p = self.background(e, second[0], e.project, *second[1:])
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(5)
                self.assertEqual((e.calls(), e.read(e.runs, RUN + ".goal.md")), ([], "Build it\n"))
                go()
                self.assertEqual((first.wait(60), first.returncode), (0, 0))
                self.assertIn(says, p.communicate(timeout=60)[0])
                self.assertEqual(e.live(RUN), second[0] != "stop")
                if second[0] != "stop":
                    self.one_session(e)
                self.assertFalse(os.path.exists(os.path.join(e.runs, RUN + ".lock")))  # neither the loop nor psmux has it

    def test_a_start_has_the_lock_before_it_looks_for_its_programs(self):
        with WinEnv() as e:
            e.fake(os.path.join(e.tmp, "slow"), "python", "import time\nopen(os.path.join(os.environ['FAKE_DIR'], 'asked'), 'w').close()\ntime.sleep(4)\nprint('Python 3.12.0')")
            p = self.background(e, "start", e.project, "Build it", PATH=os.path.join(e.tmp, "slow") + os.pathsep + e.env["PATH"])
            e.until(lambda: os.path.exists(os.path.join(e.tmp, "asked")), 20, "the look for Python")
            self.assertTrue(os.path.exists(os.path.join(e.runs, RUN + ".lock")))
            p.kill()
            p.wait()
            e.until(lambda: not os.path.exists(os.path.join(e.runs, RUN + ".lock")), 5, "the lock to go with it")

    def test_a_window_does_not_keep_the_lock_of_what_was_typed_in_it(self):
        with WinEnv() as e:
            call = lambda *argv: f"& '{e.script}' " + " ".join(f"'{a}'" for a in argv) + f"; Test-Path '{e.runs}\\{RUN}.lock'"
            lines = call("start", e.project, "Build it"), call("start", e.project, "Another goal"), call("stop", e.project)  # the second is refused
            r = e.sh(e.pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "; ".join(lines))
            self.assertEqual(re.findall("(?m)^(True|False)", r.stdout), ["False"] * 3)
            self.assertIn("already running", r.stderr)

    def test_a_command_that_hangs_is_waited_for_a_minute_and_named(self):
        with WinEnv() as e:
            e.write(f"h/.omp/auto-omp/{RUN}.lock", "123456789")  # as a power cut may leave it
            first, go = self.held(e, "start", e.project, "Build it")
            r = e.omp("stop", e.project, check=False)
            go()
            self.assertEqual(first.wait(60), 0)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertRegex(r.stderr, rf"has been at work on '{RUN}' for 60 seconds.*Stop-Process -Id {first.pid}\b")

    def as_before(self, e):
        """Give the run's task what it had before conhost started it, as tasks that people have still do."""
        path = os.path.join(e.tmp, "tasks", f"Auto-OMP_{RUN}.xml")
        line = f'/d /s /c "pwsh -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{os.path.realpath(e.script)}" __launch {RUN} "{e.runs}""'
        action = f"<Command>{os.environ['SystemRoot']}\\System32\\cmd.exe</Command><Arguments>{escape(line)}</Arguments>"
        with open(path, encoding="utf-8") as f:
            xml = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(re.sub("<Command>.*</Arguments>", lambda _: action, xml))

    @through_conhost
    def test_a_task_from_before_goes_on_and_gets_the_new_form_at_the_next_start(self):
        new = "System32\\conhost.exe</Command><Arguments>--headless pwsh "
        for command, *goal in ("start", "Another goal"), ("resume",):
            with self.subTest(command), WinEnv() as e:
                self.started(e)
                self.assertIn(new.lower(), e.task(RUN).lower())
                self.as_before(e)
                self.assertNotIn(new.lower(), e.task(RUN).lower())
                e.mux(RUN, "kill-server")
                e.sh("schtasks", "/run", "/tn", f"\\Auto-OMP\\{RUN}")  # a logon
                e.until(lambda: len(e.calls()) == 2, 20, "a second session")
                self.assertRegex(e.omp("status", e.project).stdout, r"starts at logon: +yes\s+running now: +yes")
                self.assertRegex(e.omp("list").stdout, rf"{RUN} +running +boot:enabled ")
                e.omp("stop", e.project)
                self.assertFalse(e.live(RUN))
                self.assertRegex(e.omp("list").stdout, rf"{RUN} +stopped +boot:disabled ")
                e.omp(command, e.project, *goal)
                self.assertIn(new.lower(), e.task(RUN).lower())
                e.until(lambda: len(e.calls()) == 3, 20, "a third session")
                self.one_session(e)

    def test_a_launch_that_hangs_is_named_and_can_be_ended(self):
        for before in False, True:
            with self.subTest(before=before), WinEnv() as e:
                self.started(e)
                e.omp("stop", e.project)
                e.sh("schtasks", "/change", "/tn", f"\\Auto-OMP\\{RUN}", "/enable")
                if before:
                    self.as_before(e)
                e.background(os.path.join(e.bin, "schtasks.exe"), "/run", "/tn", f"\\Auto-OMP\\{RUN}", FAKE_HOLD="/query")
                e.until(lambda: os.path.exists(os.path.join(e.tmp, "reached")), 30, "the launch to look at its task")
                r = e.omp("resume", e.project, check=False)
                said = re.search(r"has been launching '\S+' for 30 seconds\. If that hangs, end it: taskkill (/t /f /pid \d+)", r.stderr)
                self.assertTrue(said, r.stderr)
                e.sh("taskkill", *said[1].split())
                e.until(lambda: not e.processes("__launch"), 10, "all of it to end")
                self.assertIn("Resumed", e.omp("resume", e.project).stdout)
                self.one_session(e)

    def test_a_path_that_conhost_would_change_keeps_cmd(self):
        with WinEnv() as e:
            state = os.path.join(e.home, "%OS% (1)")
            e.env["AUTO_OMP_LOG_DIR"], e.runs = state, state
            self.started(e)
            self.assertIn("system32\\cmd.exe</command>", e.task(RUN).lower())

    def test_a_windows_before_11_keeps_cmd(self):
        """Nobody has tried `conhost --headless` there. Here a Windows that is too old is one that the script takes for it."""
        with WinEnv() as e:
            e.clone("as on 10")
            with open(e.script, encoding="utf-8") as f:
                text = f.read()
            self.assertEqual(text.count("-lt 22000"), 1)
            with open(e.script, "w", encoding="utf-8", newline="") as f:
                f.write(text.replace("-lt 22000", "-lt 99999"))
            self.started(e)
            self.assertIn("system32\\cmd.exe</command>", e.task(RUN).lower())
            self.assertRegex(e.omp("status", e.project).stdout, r"starts at logon: +yes\s+running now: +yes")

    @through_conhost
    def test_a_folder_with_an_odd_name_goes_through_conhost(self):
        with WinEnv() as e:
            e.clone("it's a & b ^ (x) 100% ü")
            self.started(e)
            self.assertIn("system32\\conhost.exe</command>", e.task(RUN).lower())
            self.assertRegex(e.omp("status", e.project).stdout, r"starts at logon: +yes\s+running now: +yes")
            e.mux(RUN, "kill-server")
            e.sh("schtasks", "/run", "/tn", f"\\Auto-OMP\\{RUN}")  # a logon
            e.until(lambda: len(e.calls()) == 2, 20, "a second session")
            self.one_session(e)

    def test_a_pwsh_that_is_a_script_is_none(self):
        """conhost starts no .cmd: the run would be set up and never come up."""
        with WinEnv() as e:
            e.write("npm/pwsh.cmd", "@echo off\r\n")
            own = os.path.normcase(os.path.dirname(e.pwsh))
            path = os.pathsep.join([os.path.join(e.tmp, "npm"), *(p for p in e.env["PATH"].split(os.pathsep) if os.path.normcase(p).rstrip("\\") != own and not shutil.which("pwsh", path=p))])
            if e.sh(e.pwsh, "-NoProfile", "-Command", "(Get-Command pwsh.exe -CommandType Application -ErrorAction Ignore).Source", PATH=path).stdout.strip():
                self.skipTest("this PowerShell finds itself whatever PATH it is given, as it puts its own folder first; the Store's doesn't")
            self.assertIn("winget install Microsoft.PowerShell", self.refused(e, e.project, "Build it", PATH=path))

    def test_a_launch_that_is_under_way_comes_first(self):
        """As at a logon. Task Scheduler starts no second instance of a task beside the first, and says that it did."""
        for command, *goal, before in ("start", "Another goal", False), ("resume", False), ("start", "Another goal", True), ("resume", True):
            with self.subTest(command, before=before), WinEnv() as e:
                self.started(e)
                e.omp("stop", e.project)
                e.sh("schtasks", "/change", "/tn", f"\\Auto-OMP\\{RUN}", "/enable")
                if before:
                    self.as_before(e)
                e.background(os.path.join(e.bin, "schtasks.exe"), "/run", "/tn", f"\\Auto-OMP\\{RUN}", FAKE_HOLD="/query")
                e.until(lambda: os.path.exists(os.path.join(e.tmp, "reached")), 30, "the launch to look at its task")
                p = self.background(e, command, e.project, *goal)
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(6)
                self.assertEqual(e.read(e.runs, RUN + ".goal.md"), "Build it\n")
                e.write("go", "")
                said = p.communicate(timeout=60)[0]
                self.assertIn("already running" if goal else "Resumed", said)  # the session of the launch is this run's own
                self.one_session(e)

    def test_an_agent_of_another_team_is_replaced_only_once_it_has_stopped(self):
        router = {"AUTO_OMP_ROUTER": "true __route x y", "AUTO_OMP_AGENTS": "1"}
        with WinEnv() as e:
            first, second = e.folder("a", "app"), e.folder("b", "app")
            other = "belongs to another project: " + first
            p, go = self.held(e, "start", first, "Build it", **router)  # it is just being launched
            q = self.background(e, "start", second, "Another goal", **router)
            with self.assertRaises(subprocess.TimeoutExpired):
                q.wait(5)
            go()
            self.assertEqual(p.wait(60), 0)
            self.assertIn(other, q.communicate(timeout=60)[0])
            self.assertIn(other, e.omp("start", second, "Another goal", check=False, **router).stderr)  # it is live
            e.mux("omp-app", "kill-server")  # as after a logout: its task starts it again
            self.assertIn(other, e.omp("start", second, "Another goal", check=False, **router).stderr)
            self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "Build it\n")
            e.omp("stop", first)
            self.assertIn(other, e.omp("start", second, "Another goal", check=False).stderr)  # who is no team's takes no team's
            e.omp("start", second, "Another goal", **router)
            self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "Another goal\n")
            # An agent that is up in the same place makes way for the team's start, a run of somebody's own does not.
            e.omp("start", second, "Third goal", **router)
            self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "Third goal\n")
            self.assertIn("already running", e.omp("start", second, "Fourth goal", check=False).stderr)

    def test_run_names_that_differ_only_in_case_are_one_name(self):
        with WinEnv() as e:
            first, second = e.folder("a", "App"), e.folder("b", "app")
            self.started(e, first, "Build it")
            self.other_project(e, second, first, "stop")
            self.assertEqual(e.read(e.runs, "omp-App.goal.md"), "Build it\n")
            e.omp("stop", first)
            os.rename(first, os.path.join(e.home, "a", "app"))  # still the same project
            e.omp("resume", first)
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertIn("already running", self.refused(e, first, "Another goal"))
            self.assertIn("4 of 5 agents already in use", self.refused(e, e.project, "Build it", AUTO_AGENT_BUDGET="5"))
            e.omp("stop", first)
            self.assertFalse(e.alive(e.pids()[1][0]))

    def test_names_without_latin_letters_are_one_name(self):
        with WinEnv() as e:
            greek, japanese = e.folder("\u0395\u03bb\u03bb\u03ac\u03b4\u03b1"), e.folder("\u65e5\u672c\u8a9e")
            self.started(e, greek, "Build it")
            self.other_project(e, japanese, greek)
            e.omp("stop", greek)
            self.assertFalse(e.alive(e.pids()[0][0]))

    def test_the_task_finds_powershell_where_it_is_then(self):
        with WinEnv() as e:
            old, new = os.path.join(e.tmp, "old"), os.path.join(e.tmp, "new")
            for folder in (old, new):
                e.fake(folder, "pwsh", f"sys.exit(subprocess.run([{e.pwsh!r}, *sys.argv[1:]]).returncode)")
            self.started(e, PATH=old + os.pathsep + e.env["PATH"])
            e.mux(RUN, "kill-server")
            e.until(lambda: not shutil.rmtree(old, ignore_errors=True) and not os.path.exists(old), 10, "the old folder's end")
            e.sh("schtasks", "/run", "/tn", "\\Auto-OMP\\" + RUN, PATH=new + os.pathsep + e.env["PATH"])
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")

    def test_resume_repairs_a_run_after_auto_omp_was_moved(self):
        with WinEnv() as e:
            state = os.path.join(e.home, "%my state (1) & 50%OS%")
            e.env["AUTO_OMP_LOG_DIR"], e.runs = state, state
            old = e.clone("%OS%\\it's a & b (x) 100%PATH% \u0395\u03bb")
            self.started(e)
            self.assertNotIn("no longer at", e.omp("status", e.project).stdout + e.omp("list").stdout)
            e.mux(RUN, "kill-server")
            new = os.path.join(e.tmp, "new & (place)")
            e.until(lambda: not e.processes("__watch"), 5, "the watcher's end")
            os.rename(old, new)
            e.script = os.path.join(new, "auto-omp.ps1")
            # PowerShell writes a short name in the script's path (RUNNER~1) out.
            tmp = os.path.realpath(e.tmp)
            gone, script = (os.path.join(tmp, os.path.relpath(folder, e.tmp), "auto-omp.ps1") for folder in (old, new))
            said = f"Auto-OMP is no longer at {gone}, so this run does not start at logon. To repair it: & '{script}' resume '{e.project}'"
            status = e.omp("status", e.project).stdout
            self.assertRegex(status, "starts at logon: +no\n")
            self.assertIn(said, status)
            listed = e.omp("list").stdout
            self.assertRegex(listed, rf"{RUN} +stopped +boot:broken ")
            self.assertIn(said, listed)
            e.omp("resume", e.project)
            e.until(lambda: len(e.calls()) > 1, 20, "a second start")
            self.assertRegex(e.omp("status", e.project).stdout, r"starts at logon: +yes\s+running now: +yes")

    def test_a_task_that_is_gone_is_said(self):
        with WinEnv() as e:
            self.started(e)
            e.sh("schtasks", "/delete", "/tn", "\\Auto-OMP\\" + RUN, "/f")
            self.assertRegex(e.omp("status", e.project).stdout, r"(?s)starts at logon: +no\n.*Windows shows no task for this run\. To repair it: .* resume ")

    def test_a_model_the_provider_refuses_is_no_reason_to_start_again(self):
        with WinEnv() as e:
            self.started(e)
            e.write(f"h/.omp/auto-omp/{RUN}.blocked", "config: model 'x' not found\n")
            status = e.omp("status", e.project).stdout
            self.assertRegex(status, r"BLOCKED: config: model 'x' not found\. Fix it, then: .* resume ")
            self.assertNotIn("AUTO_OMP_MODEL", status)

    def test_a_goal_without_text_is_refused(self):
        with WinEnv() as e:
            for text in ("", " \r\n\t\n", "\ufeff\u200b\n"):
                said = self.refused(e, e.project, "@" + e.write("goal.md", text), AUTO_OMP_REMIND="general")
                self.assertRegex(said, r"^auto-omp: there is no goal in .*goal\.md")
            for goal in ("", "  "):
                self.assertIn("the goal is empty", self.refused(e, e.project, goal))

    def test_a_start_that_cannot_end_the_old_session_changes_nothing(self):
        with WinEnv(FAKE_OMP_DO="complete") as e:
            e.omp("start", e.project, "Build it")
            e.until(lambda: os.path.exists(os.path.join(e.runs, RUN + ".done")), 20, "done")
            stuck = os.path.join(e.tmp, "stuck")
            e.fake(stuck, "psmux", f"sys.exit('kill-server' in sys.argv or subprocess.run([{shutil.which('psmux')!r}, *sys.argv[1:]]).returncode)")
            self.assertIn("psmux could not end", self.refused(e, e.project, "Another goal", PATH=stuck + os.pathsep + e.env["PATH"]))
            self.assertEqual(e.read(e.runs, RUN + ".goal.md"), "Build it\n")

    def test_a_run_whose_project_is_gone_can_be_stopped(self):
        with WinEnv() as e:
            project = e.folder("a", "app")
            self.started(e, project, "Build it")
            e.mux("omp-app", "kill-server")
            e.until(lambda: not shutil.rmtree(os.path.dirname(project), ignore_errors=True) and not os.path.exists(project), 10, "the project's end")
            r = e.omp("resume", project, check=False)
            self.assertEqual((r.returncode, "no such directory" in r.stderr), (1, True))
            self.assertIn("starts at logon: yes", e.omp("status", project).stdout)
            self.assertIn("won't start at logon", e.omp("stop", project).stdout)
            self.assertRegex(e.task("omp-app"), r"(?s)<Settings>.*<Enabled>false</Enabled>")
            letter = next(d for d in reversed(string.ascii_uppercase) if not os.path.exists(d + ":\\"))
            for path in (os.path.join(e.home, "none"), os.path.join(e.home, "b", "app"), letter + ":\\app", ""):
                r = e.omp("stop", path, check=False)
                self.assertEqual((r.returncode, r.stderr.strip()), (1, ("auto-omp: no such directory: " + path).strip()))
            e.write("h/.omp/auto-omp/omp-app.dir", letter + ":\\app\n")  # a drive that is not there now
            e.omp("stop", letter + ":\\app")

    def test_stop_claims_only_what_windows_confirms(self):
        with WinEnv() as e:
            self.started(e)
            for refuse, said in (("/change", "it starts again at the next logon"), ("/change /query", "could neither disable nor show its task")):
                r = e.omp("stop", e.project, check=False, FAKE_REFUSE=refuse)
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertIn(said, r.stderr)
            self.assertFalse(e.live(RUN))
            e.omp("stop", e.project)
            self.assertIn("won't start at logon", e.omp("stop", e.project, FAKE_REFUSE="/change").stdout)  # it is off already

    def test_a_command_that_worked_leaves_exit_code_0(self):
        with WinEnv() as e:
            self.window(e)
            codes = {}
            for command in ("start", "list", "status", "goal-state", "resume", "stop"):
                words = {"start": f"'{e.project}' 'Build it'", "list": ""}.get(command, f"'{e.project}'")
                self.enter(e, f"cmd /c exit 7; & .\\auto-omp.ps1 {command} {words}; \"{command} left $LASTEXITCODE\"")
                left = e.until(lambda: re.search(rf"{command} left (\d+)", e.mux("window", "capture-pane", "-p", "-t", "window").stdout), 40, command)
                codes[command] = left[1]
            self.assertEqual(set(codes.values()), {"0"}, codes)

    def test_help_quotes_the_goal_file(self):
        with WinEnv() as e:
            r = e.omp(check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("'@goal.md'", r.stdout)
            self.assertNotRegex(r.stdout, r"[^']@goal")

    # ---- for a team ----
    def routes(self, e, *fields):
        """What a team answers when the runner asks it for a session's model, as AUTO_OMP_ROUTER."""
        return "cat '" + e.write("it's/route", "\t".join(fields) + "\n").replace("\\", "/").replace("'", "'\\''") + "'"

    def route(self, e):
        return e.read(e.runs, f"{RUN}.route").rstrip("\n").split("\t")

    def test_a_router_chooses_the_model_of_a_session(self):
        for models, fields, model, route in (
                ("fake/default fake/strong", ("fake/strong", "strong", "size:L", "fake/fast"), "fake/strong", ["fake/strong", "strong", "size:L", "fake/strong"]),
                ("fake/default fake/fast", ("fake/strong", "strong", "size:L", "fake/fast"), "fake/fast",
                 ["fake/fast", "strong", "size:L; fallback: fake/strong isn't available", "fake/strong"]),
                ("fake/default", ("", "default", "no rule", ""), "", ["", "default", "no rule", ""])):
            with self.subTest(route), WinEnv(FAKE_OMP_MODELS=models) as e:
                self.started(e, AUTO_OMP_ROUTER=self.routes(e, *fields))
                self.assertEqual(values(e.calls()[0], "--model"), [model] * bool(model))
                self.assertEqual(self.route(e), route)

    def test_what_a_router_says_is_read_as_on_linux(self):
        for router, model, route in (
                ("printf 'fake/default\\ttop\\twhy\\t\\nfake/no\\tx\\tx\\tx\\n'", ["fake/default"], ["fake/default", "top", "why", "fake/default"]),  # its first line
                ("printf 'fake/default\\r\\n'", ["fake/default"], ["fake/default", "", "", "fake/default"]),
                ("true", [], ["", "", "", ""]),  # nothing is an answer too
                ("echo", [], ["", "", "", ""]),
                ('printf "[%s]" "$(basename "$PWD")" *', ["[my app][*]"], ["[my app][*]", "", "", "[my app][*]"])):  # as written, in the project
            with self.subTest(router), WinEnv(FAKE_OMP_MODELS="offline") as e:
                self.started(e, AUTO_OMP_ROUTER=router)
                self.assertEqual((values(e.calls()[0], "--model"), self.route(e)), (model, route))
                self.assertNotIn("the model router failed", e.read(e.runs, f"{RUN}.log"))
                self.assertEqual(life.asked(os.path.join(e.runs, RUN)), router)

    def test_a_router_without_an_answer_leaves_omps_default(self):
        with WinEnv() as e:
            self.started(e, AUTO_OMP_ROUTER="echo no >&2; exit 3")
            self.assertEqual((values(e.calls()[0], "--model"), self.route(e)), ([], ["", "default", "the router failed, so omp's default", ""]))
            self.assertIn("the model router failed; using omp's default model (no)", e.read(e.runs, f"{RUN}.log"))

    def test_a_router_that_hangs_is_ended(self):
        with WinEnv() as e:
            hang = e.write("hang.py", "import os, sys, time\nopen(sys.argv[1], 'w').write(str(os.getpid()))\ntime.sleep(300)\n")
            e.omp("start", e.project, "Build it", AUTO_OMP_ROUTER=f"'{sys.executable}' '{hang}' '{e.tmp}/hangs' ")
            e.until(e.calls, 90, "omp's start")
            self.assertEqual(self.route(e), ["", "default", "the router failed, so omp's default", ""])
            self.assertIn("(no answer within 60 seconds)", e.read(e.runs, f"{RUN}.log"))
            self.assertFalse(e.alive(int(e.read(e.tmp, "hangs"))))

    def test_a_model_without_a_fallback_that_is_there_fails_the_run(self):
        with WinEnv() as e:
            router = self.routes(e, "fake/strong", "strong", "why", "fake/fast")
            e.omp("start", e.project, "Build it", check=False, AUTO_OMP_ROUTER=router)
            e.until(lambda: e.read(e.runs, f"{RUN}.failed"), 20, "the run to fail")
            self.assertEqual(e.read(e.runs, f"{RUN}.failed"), "config: model fake/strong isn't available, nor is its fallback fake/fast (see 'omp models')\n")
            self.assertEqual(e.calls(), [])
            # The team is asked again by a resume, so that is what helps, and not AUTO_OMP_MODEL.
            self.routes(e, "fake/strong", "strong", "why", "")
            e.omp("resume", e.project, check=False)
            e.until(lambda: len(e.events(RUN, "failed")) > 1, 20, "the run to fail again")
            status = e.omp("status", e.project).stdout
            self.assertRegex(status, r"FAILED: config: model fake/strong isn't available \(see 'omp models'\)\. Fix it, then: .* resume ")
            self.assertNotIn("AUTO_OMP_MODEL", status)
            self.routes(e, "fake/default", "default", "why", "")
            e.omp("resume", e.project)
            e.until(e.calls, 20, "omp's start")
            self.assertEqual((goal_sent(e.calls()[0]), values(e.calls()[0], "--model")), ("Build it", ["fake/default"]))

    def test_a_continued_session_keeps_its_model(self):
        with WinEnv(FAKE_OMP_MODELS="fake/default fake/fast fake/strong") as e:
            router = self.routes(e, "fake/fast", "fast", "size:S", "")
            self.started(e, AUTO_OMP_ROUTER=router, AUTO_OMP_RESTART_DELAY="0")
            self.routes(e, "fake/strong", "strong", "size:L", "")
            e.write(f"h/.omp/auto-omp/{RUN}.rerouted", "fake/fast\n")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 1, 20, "omp's next start")
            self.assertIn("--continue", e.calls()[1])
            self.assertEqual(values(e.calls()[1], "--model"), ["fake/fast"])
            self.assertEqual(e.read(e.runs, f"{RUN}.rerouted"), "fake/fast\n")  # it asked for another one
            e.write(f"h/.omp/auto-omp/{RUN}.rerouted", "fake/strong\n")
            self.routes(e, "fake/strong", "override", "set by hand", "")
            e.kill_omp()
            e.until(lambda: len(e.calls()) > 2, 20, "omp's third start")
            self.assertEqual(values(e.calls()[2], "--model"), ["fake/strong"])
            self.assertFalse(os.path.exists(os.path.join(e.runs, f"{RUN}.rerouted")))

    def test_a_continued_session_whose_model_is_withdrawn_gets_another(self):
        with WinEnv(FAKE_OMP_MODELS="fake/default fake/fast") as e:
            self.started(e, AUTO_OMP_ROUTER=self.routes(e, "fake/fast", "fast", "size:S", ""))
            self.routes(e, "fake/default", "strong", "size:L", "")
            e.omp("resume", e.project, FAKE_OMP_MODELS="fake/default")
            e.until(lambda: len(e.calls()) > 1, 20, "omp's next start")
            self.assertEqual((e.calls()[1][0], values(e.calls()[1], "--model"), self.route(e)),
                             ("--continue", ["fake/default"], ["fake/default", "strong", "size:L", "fake/default"]))
            self.assertIn("the session's model fake/fast isn't available any more; choosing again", e.read(e.runs, f"{RUN}.log"))

    def once(self, e, *lines):
        """A program for FAKE_OMP_RUN that does this in the first session only."""
        return [sys.executable, e.write("once.py", f"import os, subprocess, sys, time\nTMP, ROOT = {e.tmp!r}, {ROOT!r}\nif os.path.exists(TMP + '/asked'):\n    sys.exit()\n"
                                        "open(TMP + '/asked', 'w').close()\n" + "\n".join(lines) + "\n")]

    FRESH = "r = subprocess.run([sys.executable, '-X', 'utf8', ROOT + '/autoteam', 'fresh', '1']).returncode"

    def test_an_agent_that_asks_for_a_fresh_session_gets_one(self):
        with WinEnv() as e:
            e.sh("git", "init", "-q", "-b", "main", e.project)
            self.started(e, FAKE_OMP_RUN=json.dumps([self.once(e, self.FRESH, "sys.exit(r)")]), AUTO_OMP_RESTART_DELAY="600", AUTO_OMP_REMIND="general", AUTO_OMP_LOOKUPS="strict")
            e.until(lambda: len(e.calls()) > 1, 30, "a new session")
            self.assertIn("This session ends in 1 s; a fresh one starts from your role goal", e.ran()[0]["out"])
            self.assertEqual(e.calls()[1], e.calls()[0])  # the goal, and all that the first one got
            self.assertTrue(goal_sent(e.calls()[0]).startswith("Build it\n"))
            self.assertEqual([x["event"] for x in e.events(RUN)], ["start", "exit", "fresh", "start"])
            self.assertEqual(e.events(RUN, "exit")[0]["code"], "143")
            self.assertEqual(e.read(e.runs, f"{RUN}.ending").strip(), str(e.pids()[0][1]))

    def test_nothing_of_an_ended_session_goes_on_beside_the_next_but_omps_daemon(self):
        with WinEnv() as e:
            e.sh("git", "init", "-q", "-b", "main", e.project)
            stays = "import os, subprocess, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); len(sys.argv) > 2 and subprocess.Popen([sys.executable, *sys.argv[2:]]); time.sleep(600)"
            e.omp("start", e.project, "Build it", AUTO_OMP_RESTART_DELAY="600", FAKE_OMP_RUN=json.dumps([self.once(
                e, "quiet = dict(stdin=-3, stdout=-3, stderr=-3)",
                f"build = ['-c', {stays!r}, TMP + '/build']", f"subprocess.Popen([sys.executable, '-c', {stays!r}, TMP + '/server', *build], **quiet)",
                f"subprocess.Popen([{os.path.join(e.bin, 'omp.exe')!r}, '__omp_worker_daemon'], cwd=TMP, **quiet)",
                "while not all(os.path.exists(TMP + '/' + n) and os.path.getsize(TMP + '/' + n) for n in ('server', 'build', 'daemon')): time.sleep(0.1)",
                self.FRESH, "time.sleep(600)")]))
            server, build, daemon = (int(e.until(lambda: e.read(e.tmp, name), 20, name)) for name in ("server", "build", "daemon"))
            e.until(e.calls, 40, "a new session, whose command ends at once")
            e.until(lambda: not any(map(e.alive, (server, build, *e.pids()[0]))), 20, "what the first session had started to end")
            self.assertTrue(e.alive(daemon))
            self.assertEqual(e.read(e.runs, f"{RUN}.ending").strip(), str(e.pids()[0][1]))  # the session, and not the daemon
            # It holds up nothing either.
            e.omp("stop", e.project)
            self.assertIn("running now:     no", e.omp("status", e.project).stdout)
            self.assertFalse(any(map(e.alive, e.pids()[1])))

    def test_a_team_s_agents_find_python(self):
        look = json.dumps([["cmd", "/c", "where", "python"], ["cmd", "/c", "where", "runas"]])
        with WinEnv(FAKE_OMP_RUN=look) as e:  # over ssh it is not on PATH
            e.fake_python(os.path.join(e.tmp, "Programs", "Python", "Python312"), "sys.exit(subprocess.run([sys.executable, *sys.argv[1:]]).returncode)")
            own = os.path.normcase(os.path.dirname(sys.executable))
            path = os.pathsep.join(p for p in (e.path() + os.pathsep + os.path.dirname(shutil.which("psmux"))).split(os.pathsep) if os.path.normcase(p) != own)
            env = {"PATH": path, "LOCALAPPDATA": e.tmp}
            self.started(e, **env)
            self.assertNotIn(own, map(os.path.normcase, map(os.path.dirname, e.ran()[0]["out"].splitlines())))  # a run on its own is as it was
            e.omp("stop", e.project)
            e.omp("start", e.project, "Build it", AUTO_OMP_ROUTER="true", **env)
            e.until(lambda: len(e.calls()) > 1, 20, "the team's start")
            python, runas = (r["out"].splitlines()[0] for r in e.ran()[2:])
            self.assertTrue(os.path.samefile(python, sys.executable), python)
            self.assertEqual(os.path.normcase(os.path.dirname(runas)), os.path.normcase(os.path.join(ROOT, "guard", "windows")))

    def test_the_python_that_a_team_s_agents_are_given_is_no_virtual_environment_s(self):
        with WinEnv(FAKE_OMP_RUN=json.dumps([["cmd", "/c", "where", "python"]])) as e:
            store, venv = os.path.join(e.tmp, "store"), os.path.join(e.tmp, "venv")
            e.fake(store, "python", "sys.exit(1)")  # as the one that opens the Store: PATH has it first
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
            self.started(e, e.project, "Build it", AUTO_OMP_ROUTER="true", PATH=os.pathsep.join((store, os.path.join(venv, "Scripts"), e.env["PATH"])))
            python = e.ran()[0]["out"].splitlines()[0]
            self.assertTrue(os.path.samefile(python, sys._base_executable), python)

    def test_what_it_says_through_a_pipe_is_utf_8(self):
        """The team reads it, and so does Git's bash. The code page of a console is an old one, until psmux has been in it."""
        console = windows.ctypes.WinDLL("kernel32")
        self.addCleanup(console.SetConsoleOutputCP, console.GetConsoleOutputCP())
        self.assertTrue(console.SetConsoleOutputCP(850))
        with WinEnv() as e:
            project = e.folder("Dö ✔ Ελ")
            r = subprocess.run([e.pwsh, "-NoProfile", "-File", e.script, "start", project, "Build it"], cwd=e.home, env=e.env, stdin=subprocess.DEVNULL, capture_output=True)
            self.assertIn(f"Started 'omp-D' in {project} (".encode(), r.stdout, r.stderr)
            r = subprocess.run([e.pwsh, "-NoProfile", "-File", e.script, "start", project + "no", "Build it"], cwd=e.home, env=e.env, stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual(r.stderr, f"auto-omp: no such directory: {project}no\r\n".encode())

    def test_a_run_ends_with_its_environment(self):
        """What the fake Task Scheduler and psmux have started, too."""
        with contextlib.ExitStack() as handles:
            with WinEnv() as e:
                self.started(e)
                every = windows.processes()
                pids = [pid for pid in every if e.tmp in " ".join(windows.arguments(pid))]
                self.assertLessEqual({"psmux", "pwsh", "omp", "python"}, {every[pid][1] for pid in pids})
                open_ones = [handles.enter_context(windows.opened(pid, 0x100000)) for pid in pids]  # SYNCHRONIZE
            self.assertEqual({windows.kernel.WaitForSingleObject(h, 0) for h in open_ones if h}, {0})

    def test_a_test_that_lost_its_fakes_starts_nothing(self):
        with WinEnv() as e:
            for path in (os.environ["PATH"], e.bin + ":" + os.environ["PATH"], os.environ["PATH"] + os.pathsep + e.bin):
                with self.subTest(path[:20]), self.assertRaisesRegex(AssertionError, "not the fake one"):
                    e.sh("cmd", "/c", "exit", PATH=path)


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
