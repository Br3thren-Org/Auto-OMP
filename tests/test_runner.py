"""auto-omp.sh end to end with the fake omp: model choice, failures, backoff, fresh sessions."""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, TESTS, Env  # noqa: E402

sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
import omp_session  # noqa: E402


class Runner(unittest.TestCase):
    def events(self, e, kind=None):
        ev = [json.loads(l) for l in e.read(e.runs, "omp-app.events.jsonl").splitlines()]
        return [x for x in ev if kind in (None, x["event"])]

    def start(self, e, goal="Build it", **env):
        e.git_repo()
        e.omp("start", e.repo, goal, **env)

    def crash_bin(self, e, body):
        p = e.write("omp", f'#!/bin/bash\n[[ $1 == models ]] && exec "{TESTS}/fakes/omp" "$@"\necho "$*" >>"{e.tmp}/argv"\n{body}\n')
        os.chmod(p, 0o755)
        return p

    def test_default_run_passes_no_model_and_finishes(self):
        with Env() as e:
            self.start(e, AUTO_OMP_BIN=self.crash_bin(e, "exit 0"))
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app.done"), 10, "done")
            self.assertNotIn("--model", e.read(e.tmp, "argv"))
            self.assertEqual(self.events(e, "start")[0]["model"], "default")

    def test_explicit_model(self):
        with Env() as e:
            self.start(e, AUTO_OMP_MODEL="fake/strong")
            e.until(e.calls, 10, "a call")
            self.assertEqual(e.calls()[0][2], "fake/strong")
            self.assertIn("fake/strong", e.omp("status", e.repo).stdout)
            self.assertEqual(e.omp("start", e.repo, "x", AUTO_OMP_MODEL="strong", check=False).returncode, 1)

    def test_unavailable_model_fails_without_launching(self):
        with Env() as e:
            self.start(e, AUTO_OMP_MODEL="fake/nosuch")
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app.failed"), 10, "failed")
            self.assertIn("fake/nosuch isn't available", e.omp("status", e.repo).stdout)
            self.assertEqual(e.calls(), [])
            self.assertIn("failed", e.omp("list").stdout)

    def test_a_failed_model_listing_does_not_stop_the_run(self):
        with Env() as e:
            p = self.crash_bin(e, "sleep 60")
            with open(p) as f:
                text = f.read()
            with open(p, "w") as f:
                f.write(text.replace("&& exec", "&& { echo 'network down' >&2; exit 1; } #", 1))
            self.start(e, AUTO_OMP_BIN=p, AUTO_OMP_MODEL="fake/strong")
            e.until(lambda: "--model fake/strong" in e.read(e.tmp, "argv"), 10, "omp's start")
            self.assertFalse(os.path.exists(f"{e.runs}/omp-app.failed"))

    def test_reboot_and_a_withdrawn_model(self):
        with Env(AUTO_OMP_WATCH_SECONDS="0.5") as e:
            self.start(e, AUTO_OMP_ROUTER="printf 'fake/strong\\tstrong\\tx\\t\\n'")
            e.until(e.calls, 10, "a call")
            e.env["FAKE_OMP_MODELS"] = "fake/default"
            e.omp("resume", e.repo)
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app.failed"), 10, "failed, not an empty prompt")
            time.sleep(2)  # the watchdog must have ended with the run, leaving the message on screen
            self.assertIn("FAILED", e.tmux("auto-omp-app", "capture-pane", "-p", "-t", "omp-app").stdout)
            n = len(e.calls())
            e.env["FAKE_OMP_MODELS"] = "fake/default fake/strong"
            e.tmux("auto-omp-app", "kill-server")
            e.omp("__launch", "omp-app")
            e.until(lambda: len(e.calls()) > n or self.events(e, "start")[-1]["how"] == "continue", 10, "the run after a reboot")
            self.assertNotIn("failed", e.omp("list").stdout)

    def test_refused_key_stops_the_nudges_and_resume_tries_again(self):
        with Env(AUTO_OMP_WATCH_SECONDS="0.5", AUTO_OMP_IDLE_MINUTES="0.05") as e:
            self.start(e, AUTO_OMP_MODEL="fake/auth")
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app.blocked"), 30, "blocked")
            n = len(e.calls())
            self.assertLessEqual(n, 4)
            time.sleep(8)
            self.assertEqual(len(e.calls()), n, "it kept calling after it was blocked")
            self.assertIn("BLOCKED: auth: Invalid API key.", e.omp("status", e.repo).stdout)
            self.assertEqual(len(self.events(e, "blocked")), 1)
            e.omp("resume", e.repo)
            self.assertFalse(os.path.exists(f"{e.runs}/omp-app.blocked"))
            e.until(lambda: len(e.calls()) > n, 15, "a new try after resume")

    def test_temporary_errors_recover(self):
        with Env(AUTO_OMP_WATCH_SECONDS="0.5", AUTO_OMP_IDLE_MINUTES="0.03") as e:
            self.start(e, AUTO_OMP_MODEL="fake/flaky")
            e.until(lambda: any(c[3] != "error" for c in e.calls()), 30, "recovery")
            self.assertEqual([c[3] for c in e.calls()][:2], ["error", "error"])
            self.assertFalse(os.path.exists(f"{e.runs}/omp-app.blocked"))

    def test_crash_loop_is_bounded(self):
        with Env(AUTO_OMP_RESTART_DELAY="1", AUTO_OMP_MAX_RESTARTS="3") as e:
            self.start(e, AUTO_OMP_BIN=self.crash_bin(e, "exit 7"))
            e.until(lambda: os.path.exists(f"{e.runs}/omp-app.failed"), 20, "failed")
            self.assertEqual(len(self.events(e, "start")), 3)
            self.assertEqual([x["delay"] for x in self.events(e, "restart")], ["1", "2"])
            self.assertEqual(e.team("budget").stdout.splitlines()[-1], "in use: 0")

    def test_a_stop_of_nothing_does_not_say_that_it_stopped(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            r = e.omp("stop", "", check=False)  # where it is run for bash up to 5.2, and no directory for a later one
            up = not e.tmux("auto-omp-app", "has-session", check=False).returncode
            self.assertEqual(("stopped" in r.stdout, r.returncode == 0), (not up, not up), r.stderr)

    def test_planned_fresh_session_skips_the_crash_delay(self):
        with Env(AUTO_OMP_RESTART_DELAY="30") as e:
            self.start(e, AUTO_OMP_BIN=self.crash_bin(e, f'[[ $* == *--goal* ]] && [[ ! -e {e.tmp}/again ]] && {{ touch {e.tmp}/again; rm -f "$HOME/.omp/auto-omp/omp-app.started"; exit 143; }}\nsleep 99'))
            e.until(lambda: len(self.events(e, "start")) == 2, 10, "the fresh session")
            self.assertEqual([x["how"] for x in self.events(e, "start")], ["new", "new"])


class SessionFolders(unittest.TestCase):
    def test_windows_session_folders(self):
        home = r"C:\Users\pure"
        for project, want in ((r"C:\Users\pure\code\home-app", "-code-home-app"),
                              (r"c:\users\Pure\code\home-app", "-code-home-app"),
                              (r"C:\trial\my proj", "--C--trial-my proj--"),
                              (r"X:\Code\my.app_1", "--X--Code-my.app_1--"),
                              (r"C:\Users\pure2\app", "--C--Users-pure2-app--")):
            self.assertEqual(omp_session.folder_name(project, home, True), want, project)

    def test_windows_folders_in_temp_and_home_itself(self):
        # omp looks at the temp directory first; it is normally inside home.
        home, temp = r"C:\Users\pure", r"C:\Users\pure\AppData\Local\Temp"
        for project, want in ((temp + r"\app", "-tmp-app"),
                              (temp.upper() + r"\my app\x", "-tmp-my app-x"),
                              (temp, "-tmp"),
                              (temp + r"orary\app", "-AppData-Local-Temporary-app"),
                              (home, "-"),
                              (home + r"\..odd", "--C--Users-pure-..odd--"),
                              ("\\\\nas\\code\\app", "---nas-code-app--")):
            self.assertEqual(omp_session.folder_name(project, home, True, temp), want, project)

    def test_windows_paths_are_followed_as_omp_does(self):
        import ntpath
        from unittest import mock
        links = {r"C:\link": "\\\\?\\D:\\real\\", r"D:\real\sub": r"..\other", r"C:\disk": "\\\\?\\Volume{1}\\"}

        def readlink(path):
            if path in links:
                return links[path]
            raise OSError
        with mock.patch.object(os, "path", ntpath), mock.patch.object(ntpath, "exists", lambda p: "gone" not in p), \
                mock.patch.object(os, "readlink", readlink), mock.patch.object(omp_session, "long_name", lambda p: p.replace("RUNNER~1", "runneradmin")):
            got = {p: omp_session.windows_path(p) for p in (
                r"C:\link\app", r"C:\link\sub\app", r"C:\disk\app", r"X:\Code\app", r"C:\Users\RUNNER~1\app", "C:/a/b\\", "\\\\?\\C:\\a", "C:\\", r"C:\gone\app")}
        self.assertEqual(list(got.values()), [
            r"D:\real\app", r"D:\other\app", r"C:\disk\app", r"X:\Code\app", r"C:\Users\runneradmin\app", r"C:\a\b", r"C:\a", "C:\\", r"C:\gone\app"])

    def test_windows_home_and_temp_come_from_where_omp_takes_them(self):
        from unittest import mock
        home = r"C:\Users\pure"
        env = {"HOME": r"C:\msys\home", "TEMP": r"C:\USERS~1\t1", "TMP": r"D:\t2", "SystemRoot": r"C:\Windows"}
        long = {r"C:\USERS~1\t1": r"C:\Users\t1"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(os, "name", "nt"), \
                mock.patch.object(os.path, "expanduser", lambda p: home), \
                mock.patch.object(omp_session, "windows_path", lambda p: long.get(p, p)):
            def name(project):
                root, name = os.path.split(omp_session.session_dir(project))
                self.assertEqual(root, os.path.join(home, ".omp/agent", "sessions"))
                return name
            self.assertEqual(name(home + r"\app"), "-app")
            self.assertEqual(name(r"C:\Users\t1\app"), "-tmp-app")
            del os.environ["TEMP"]
            self.assertEqual(name(r"D:\t2\app"), "-tmp-app")
            del os.environ["TMP"]
            self.assertEqual(name(r"C:\Windows\temp\app"), "-tmp-app")

    def test_linux_session_folders_are_as_they_were(self):
        self.assertEqual(omp_session.folder_name("/home/u/code/a:b", "/home/u", False), "-code-a:b")
        self.assertEqual(omp_session.folder_name("/work/src/app", "/home/u", False), "-work-src-app")
        self.assertEqual(omp_session.folder_name("/home/u", "/home/u", False), "-home-u")

    def test_only_windows_ignores_case_when_looking_for_the_folder(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, PI_CODING_AGENT_DIR=d):
            for system, project, folder, found in (("nt", r"c:\TRIAL\my proj", "--C--trial-my proj--", True),
                                                   ("posix", "/srv/App", "--srv-App--", True),
                                                   ("posix", "/srv/app", "--srv-App--", False)):
                want = os.path.join(d, "sessions", folder)
                os.makedirs(want, exist_ok=True)
                with mock.patch.object(os, "name", system), mock.patch.object(omp_session, "windows_path", lambda p: p):
                    self.assertEqual(omp_session.session_dir(project) == want, found, project)


class Check(unittest.TestCase):
    """The watchdog's decision, from records alone."""
    def verdict(self, msgs, quiet, goal="active", minutes=10, since=0):
        import tempfile
        with tempfile.TemporaryDirectory() as h:
            os.environ["HOME"], old = h, os.environ["HOME"]
            try:
                d = omp_session.session_dir(h + "/p")
                os.makedirs(d)
                now = time.time()
                with open(d + "/s.jsonl", "w") as f:
                    f.write(json.dumps({"type": "mode_change", "mode": "goal", "data": {"goal": {"status": goal}}}) + "\n")
                    for ago, stop, err in msgs:
                        f.write(json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": stop, "errorMessage": err, "completedAt": (now - ago) * 1000}}) + "\n")
                    f.write('{"type":"message","mess')  # a record still being written
                os.utime(d + "/s.jsonl", (now - quiet, now - quiet))
                return omp_session.check(h + "/p", minutes, now - since if since else 0)
            finally:
                os.environ["HOME"] = old

    def test_decisions(self):
        A, T = "401 Invalid API key", "529 overloaded"
        self.assertEqual(self.verdict([(700, "stop", None)], 700)[0], "idle")
        self.assertEqual(self.verdict([(700, "toolUse", None)], 700)[0], "ok")
        self.assertEqual(self.verdict([], 0, goal="paused")[0], "paused")
        self.assertEqual(self.verdict([], 0, goal="complete")[0], "ok")
        self.assertEqual(self.verdict([(60, "error", A)], 60), ("retrying", "auth: 401 Invalid API key"))
        self.assertEqual(self.verdict([(700, "error", A), (10, "error", A)], 10)[0], "blocked")
        self.assertEqual(self.verdict([(700, "error", A), (10, "stop", None)], 10)[0], "ok")
        # Errors from before this launch don't count against it.
        self.assertEqual(self.verdict([(700, "error", A), (650, "error", A)], 601, since=100)[0], "idle")
        # Temporary errors: 10 minutes, then 20, 40, at most 60; never blocked.
        self.assertEqual(self.verdict([(700, "error", T)], 700)[0], "idle")
        self.assertEqual(self.verdict([(1400, "error", T), (700, "error", T)], 700)[0], "retrying")
        self.assertEqual(self.verdict([(1900, "error", T), (1300, "error", T)], 1300)[0], "idle")
        self.assertEqual(self.verdict([(9000 + i, "error", T) for i in range(40)], 3700)[0], "idle")

    def test_classify(self):
        for text, kind in (('401 {"error":{"type":"authentication_error"}}', "auth"), ("402 insufficient credits", "billing"), ("Model x/y not found", "config"),
                           ("429 rate limit", "transient"), ("529 Overloaded", "transient"), ("Couldn't reach api (getaddrinfo ENOTFOUND)", "transient"), ("500 at line 401", "transient"), ("503 The model is not available", "transient")):
            self.assertEqual(omp_session.classify(text), kind, text)

    def test_goal_records_survive_odd_shapes(self):
        self.assertEqual(omp_session.goal_of([{"type": "mode_change", "mode": "goal", "data": 5}]), "none")
        self.assertEqual(omp_session.goal_of([{"type": "mode_change", "mode": "goal", "data": {"goal": "x"}}]), "none")
        self.assertEqual(omp_session.goal_of([{"type": "mode_change", "mode": "goal", "data": {"goal": {"status": "active"}}}]), "active")

    def test_clean_removes_control_text(self):
        self.assertEqual(omp_session.clean("a\x1b[2J\nb\u202ec"), "a [2J b c")

    def test_odd_error_values_are_classified(self):
        self.assertEqual(omp_session.classify({"type": "authentication_error"}), "auth")
        self.assertEqual(omp_session.classify(None), "transient")
        self.assertEqual(omp_session.brief({"message": "x"}), str({"message": "x"}))

    def test_rate_cache_matches_a_full_scan(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old = rate.CACHE
        with tempfile.TemporaryDirectory() as d:
            rate.CACHE = os.path.join(d, "cache")
            try:
                p = os.path.join(d, "s.jsonl")
                now = time.time()

                def line(t, out):
                    return json.dumps({"type": "message", "message": {
                        "role": "assistant", "provider": "fake", "completedAt": int(t * 1000),
                        "usage": {"output": out, "input": 1, "cacheRead": 2}}}, separators=(",", ":")) + "\n"

                def same(since, at):
                    self.assertEqual(rate.usage_cached(p, since, at, 60), list(rate.usage(p, since)))

                with open(p, "w") as f:
                    f.write(line(now - 10, 1))
                    f.write(line(now - 5, 2))
                same(now - 60, now)
                with open(p, "a") as f:
                    f.write(line(now + 1, 3)[:25])  # a record still being written
                same(now - 60, now + 2)
                with open(p, "a") as f:
                    f.write(line(now + 1, 3)[25:])
                    f.write(json.dumps([1, 2]) + "\n")  # not a session record
                same(now - 60, now + 3)
                self.assertEqual(rate.usage_cached(p, now - 60, now + 3, 60), list(rate.usage(p, now - 60)))
                with open(p, "w") as f:
                    f.write(line(now + 4, 4))  # truncated and rewritten
                same(now - 60, now + 5)
            finally:
                rate.CACHE = old

    def test_records_keep_the_first_line_at_a_size_boundary(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            lines = [json.dumps({"type": "mode_change", "n": i}).encode() + b"\n" for i in range(20)]
            with open(p, "wb") as f:
                f.write(b"".join(lines))
            total = sum(map(len, lines))
            for size in (total - len(lines[0]), total - len(lines[0]) - 10):
                got = [r["n"] for r in omp_session.records(p, (b'"mode_change"',), size)]
                self.assertEqual(got[0] >= 1 and got[-1] == 19, True)
                if size == total - len(lines[0]):
                    self.assertEqual(got[0], 1)
                else:
                    self.assertEqual(got[0], 2)


    def test_rate_keeps_the_first_line_at_the_scan_boundary(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old_tail, old_cache = rate.TAIL, rate.CACHE
        with tempfile.TemporaryDirectory() as d:
            rate.CACHE = os.path.join(d, "cache")
            try:
                now = time.time()

                def line(t, out):
                    return json.dumps({"type": "message", "message": {
                        "role": "assistant", "provider": "fake", "completedAt": int(t * 1000),
                        "usage": {"output": out, "input": 1, "cacheRead": 2}}},
                        separators=(",", ":")) + "\n"

                l0, l1, l2 = line(now - 30, 1), line(now - 20, 2), line(now - 10, 3)
                p = os.path.join(d, "s.jsonl")
                with open(p, "w") as f:
                    f.write(l0 + l1 + l2)
                rate.TAIL = len(l1) + len(l2)
                self.assertEqual([r[1] for r in rate.usage(p, now - 60)], [2, 3])
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now, 60)], [2, 3])
                rate.TAIL = len(l1) + len(l2) - 5
                self.assertEqual([r[1] for r in rate.usage(p, now - 60)], [3])
            finally:
                rate.TAIL, rate.CACHE = old_tail, old_cache

    def test_rate_cache_handles_rewrite_truncation_rotation_and_append(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old_cache = rate.CACHE
        with tempfile.TemporaryDirectory() as d:
            rate.CACHE = os.path.join(d, "cache")
            try:
                now = time.time()

                def line(t, out, prov="p"):
                    return json.dumps({"type": "message", "message": {
                        "role": "assistant", "provider": prov, "completedAt": int(t * 1000),
                        "usage": {"output": out, "input": 1, "cacheRead": 2}}},
                        separators=(",", ":")) + "\n"

                def vals(path):
                    return [r[1] for r in rate.usage_cached(path, now - 60, now, 60)]

                p = os.path.join(d, "s.jsonl")
                old = line(now - 30, 1) + line(now - 20, 2) + line(now - 10, 3)
                with open(p, "w") as f:
                    f.write(old)
                self.assertEqual(vals(p), [1, 2, 3])
                self.assertEqual(vals(p), [1, 2, 3])  # unchanged file: cache hit
                new = line(now - 30, 4) + line(now - 20, 5) + line(now - 10, 6)
                self.assertEqual(len(new), len(old))
                with open(p, "w") as f:  # same path and size, rewritten in place
                    f.write(new)
                self.assertEqual(vals(p), [4, 5, 6])
                with open(p, "a") as f:
                    f.write(line(now - 5, 7))
                self.assertEqual(vals(p), [4, 5, 6, 7])
                with open(p, "w") as f:  # truncated and rewritten shorter
                    f.write(line(now, 8))
                self.assertEqual(vals(p), [8])
                q = os.path.join(d, "new.jsonl")
                with open(q, "w") as f:
                    f.write(line(now, 9) + line(now, 10))
                os.replace(q, p)  # rotated: a new inode
                self.assertEqual(vals(p), [9, 10])
            finally:
                rate.CACHE = old_cache

    def test_rate_memory_tracker_matches_and_handles_partial_lines(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        with tempfile.TemporaryDirectory() as d:
            now = time.time()

            def line(t, out):
                return json.dumps({"type": "message", "message": {
                    "role": "assistant", "provider": "p", "completedAt": int(t * 1000),
                    "usage": {"output": out}}}, separators=(",", ":")) + "\n"

            p = os.path.join(d, "s.jsonl")
            text = line(now - 10, 1) + line(now - 5, 2)
            with open(p, "w") as f:
                f.write(text[:10])
            cache = {}
            self.assertEqual(rate.usage_mem(cache, p, now - 60, now), [])
            with open(p, "w") as f:
                f.write(text)
            self.assertEqual([r[1] for r in rate.usage_mem(cache, p, now - 60, now)], [1, 2])
            with open(p, "a") as f:
                f.write(line(now - 1, 3)[:15])
            self.assertEqual([r[1] for r in rate.usage_mem(cache, p, now - 60, now)], [1, 2])
            with open(p, "a") as f:
                f.write(line(now - 1, 3)[15:])
            self.assertEqual([r[1] for r in rate.usage_mem(cache, p, now - 60, now)], [1, 2, 3])

    def test_rate_sanitizes_provider_and_odd_usage_values(self):
        import importlib
        rate = importlib.import_module("team-rate")
        raw = json.dumps({"type": "message", "message": {
            "role": "assistant", "provider": "evil\x1b[2J\n#(touch x)",
            "completedAt": 1000000, "usage": {"output": "5", "input": True, "cacheRead": 7}}}).encode()
        r = rate.row(raw)
        self.assertEqual(r[1:5], (0, 0, 7, 0))
        self.assertNotIn("\x1b", r[5])
        self.assertNotIn("\n", r[5])
        self.assertEqual(rate.num(float("nan")), 0)
        self.assertEqual(rate.num(True), 0)
        self.assertIsNone(rate.row(b'{"x": 1}'))
        self.assertIsNone(rate.row(b"[1, 2]"))

    def test_rate_watch_prints_from_one_process(self):
        import subprocess
        import tempfile
        rate = "import importlib, sys; sys.path.insert(0, sys.argv[1]); importlib.import_module('team-rate').main(sys.argv[2:])"
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            with open(os.path.join(d, "s.jsonl"), "w") as f:
                f.write(json.dumps({"type": "message", "message": {
                    "role": "assistant", "provider": "fake", "completedAt": int(now * 1000),
                    "usage": {"output": 50, "input": 1}}}, separators=(",", ":")) + "\n")
            p = subprocess.Popen([sys.executable, "-B", "-c", rate, ROOT, "--watch", "--short", "--window", "60", f"a={d}"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                line = p.stdout.readline()
                self.assertIn("⚡ fake out", line)
                self.assertIsNone(p.poll())
            finally:
                p.terminate()
                p.wait(timeout=5)
                p.stdout.close()
                p.stderr.close()

    def test_rate_same_size_middle_rewrite_is_detected(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old_cache = rate.CACHE
        with tempfile.TemporaryDirectory() as d:
            rate.CACHE = os.path.join(d, "cache")
            try:
                now = time.time()

                def line(t, out):
                    return json.dumps({"type": "message", "message": {
                        "role": "assistant", "provider": "p", "completedAt": int(t * 1000),
                        "usage": {"output": out}}}, separators=(",", ":")) + "\n"

                old = "".join(line(now - 50 + 10 * i, i) for i in range(1, 6))
                new = "".join(line(now - 50 + 10 * i, 9 if i == 2 else i + 1) for i in range(5))
                self.assertEqual(len(old), len(new))
                p = os.path.join(d, "s.jsonl")
                with open(p, "w") as f:
                    f.write(old)
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now, 60)], [1, 2, 3, 4, 5])
                with open(p, "w") as f:  # only the middle record changes, same size
                    f.write(new)
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now, 60)], [1, 2, 9, 4, 5])
                cache = {}
                self.assertEqual([r[1] for r in rate.usage_mem(cache, p, now - 60, now)], [1, 2, 9, 4, 5])
            finally:
                rate.CACHE = old_cache

    def test_rate_memory_tracker_bounds_retention_and_rows(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old_mem = rate.MEM_KEEP
        with tempfile.TemporaryDirectory() as d:
            now = time.time()

            def line(t, out):
                return json.dumps({"type": "message", "message": {
                    "role": "assistant", "provider": "p", "completedAt": int(t * 1000),
                    "usage": {"output": out}}}, separators=(",", ":")) + "\n"

            try:
                rate.MEM_KEEP = 3600
                self.assertEqual(rate.mem_keep(60), 3600)
                self.assertEqual(rate.mem_keep(5000), min(rate.KEEP, 10000))
                p = os.path.join(d, "s.jsonl")
                with open(p, "w") as f:
                    f.write(line(now - 5000, 1) + line(now - 500, 2) + line(now - 100, 3) + line(now - 10, 4))
                cache = {}
                got = [r[1] for r in rate.usage_mem(cache, p, now - 200, now, 1000, 0)]
                self.assertEqual(got, [3, 4])
                self.assertEqual([r[1] for r in cache[p]["rows"]], [2, 3, 4])
                # The current window is always kept, even when it alone is over the row cap;
                # older records are capped.
                with open(p, "w") as f:
                    f.write("".join(line(now - 1000 + i, i) for i in range(20)))
                    f.write(line(now - 20, 50) + line(now - 10, 51))
                cache = {}
                got = rate.usage_mem(cache, p, now - 25, now, 100000, 3)
                self.assertEqual([r[1] for r in got], [50, 51])
                self.assertEqual(len(cache[p]["rows"]), 3)
            finally:
                rate.MEM_KEEP = old_mem

    def test_rate_cache_writes_are_throttled(self):
        import importlib
        import tempfile
        rate = importlib.import_module("team-rate")
        old_cache, old_every = rate.CACHE, rate.SAVE_EVERY
        with tempfile.TemporaryDirectory() as d:
            rate.CACHE, rate.SAVE_EVERY = os.path.join(d, "cache"), 5
            try:
                now = time.time()

                def line(t, out):
                    return json.dumps({"type": "message", "message": {
                        "role": "assistant", "provider": "p", "completedAt": int(t * 1000),
                        "usage": {"output": out}}}, separators=(",", ":")) + "\n"

                p = os.path.join(d, "s.jsonl")
                with open(p, "w") as f:
                    f.write(line(now - 10, 1) + line(now - 5, 2))
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now, 60)], [1, 2])
                cpath = rate._cache_path(p)
                with open(cpath) as f:
                    saved = json.load(f)
                self.assertEqual((saved["saved"], len(saved["rows"])), (now, 2))
                with open(p, "a") as f:
                    f.write(line(now - 1, 3))
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now + 1, 60)], [1, 2, 3])
                with open(cpath) as f:
                    still = json.load(f)
                self.assertEqual((still["saved"], len(still["rows"])), (now, 2))  # throttled
                self.assertEqual([r[1] for r in rate.usage_cached(p, now - 60, now + 6, 60)], [1, 2, 3])
                with open(cpath) as f:
                    later = json.load(f)
                self.assertEqual((later["saved"], len(later["rows"])), (now + 6, 3))
            finally:
                rate.CACHE, rate.SAVE_EVERY = old_cache, old_every

    def test_bench_metric_counts_only_successful_execve(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location("bench_metric", os.path.join(TESTS, "bench.py"))
        bench = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bench)
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "trace")
            with open(log, "w") as f:
                f.write('1 execve("/usr/bin/tmux", ["tmux"], 0x7f) = 0\n')
                f.write('2 execve("/nope", ["nope"], 0x7f) = -1 ENOENT (No such file)\n')
                f.write('3 execve("/usr/bin/git", ["git"], 0x7f) = 0\n')
            self.assertEqual(bench.execs(log, 2), 1.0)
            self.assertIsNone(bench.execs(os.path.join(d, "missing"), 2))


    def test_rate_reports_each_llm_in_out_cached_per_second(self):
        import importlib
        rate = importlib.import_module("team-rate")
        w = rate.blank()
        rate.add(w, 600, 1200, 2400, 300, "openscale")
        rate.add(w, 300, 300, 300, 0, "openai")
        self.assertEqual(w["providers"]["openscale"],
                         {"out": 600, "in": 1200, "cread": 2400, "cwrite": 300})
        self.assertEqual(w["providers"]["openai"],
                         {"out": 300, "in": 300, "cread": 300, "cwrite": 0})
        line = rate.short_workers(w, [("a", 600), ("b", 300)], 300)
        self.assertTrue(line.startswith("⚡ openai out 1/s · in 1/s · cached 1/s · hit 50% | "))
        self.assertIn("openscale out 2/s · in 4/s · cached 8/s · hit 62% · cache write 1/s", line)
        self.assertIn("2/2 busy", line)
        adv = rate.blank()
        rate.add(adv, 60, 30, 90, 0, "other")
        self.assertEqual(rate.short_advisors(adv, 30),
                         "👁 other out 2/s · in 1/s · cached 3/s · hit 75%")
        detailed = "\n".join(rate.lines(w, adv, [("a", 600), ("b", 300)], 300))
        self.assertIn("openscale: in 4/s · out 2/s · cached 8/s · cache write 1/s · hit 62%", detailed)
        self.assertIn("openai: in 1/s · out 1/s · cached 1/s · cache write 0/s · hit 50%", detailed)
        self.assertIn("other: in 0/s · out 0/s · cached 0/s · cache write 0/s · hit 75%", detailed)
        self.assertIn("  each llm:\n    openai: in 1/s · out 1/s · cached 1/s", detailed)
        self.assertIn("  each llm:", detailed)
        self.assertEqual(detailed.count("openscale: in 4/s · out 2/s · cached 8/s"), 2)

    def test_rate_gather_keeps_each_llm_provider_apart(self):
        import importlib
        rate = importlib.import_module("team-rate")
        now = time.time()
        recs = {
            "a": [(now - 10, 60, 120, 240, 30, "openscale")],
            "b": [(now - 10, 30, 30, 30, 0, "openai")],
            "c": [(now - 10, 15, 15, 45, 0, "openscale")],
        }
        old = rate.newest
        rate.newest = lambda d: d
        try:
            w, adv, agents, active = rate.gather(
                [("a", "a"), ("b", "b"), ("c", "c")], lambda p, s: recs[p], now, 60)
        finally:
            rate.newest = old
        # openscale is the workers' provider; the openai call is kept apart as an advisor call.
        self.assertEqual(w["providers"]["openscale"],
                         {"out": 75, "in": 135, "cread": 285, "cwrite": 30})
        self.assertNotIn("openai", w["providers"])
        self.assertEqual(adv["providers"]["openai"],
                         {"out": 30, "in": 30, "cread": 30, "cwrite": 0})
        self.assertEqual(agents, [("a", 60), ("b", 0), ("c", 15)])
        self.assertEqual(active, ["a", "b", "c"])



if __name__ == "__main__":
    unittest.main()
