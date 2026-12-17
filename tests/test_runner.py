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

    def test_planned_fresh_session_skips_the_crash_delay(self):
        with Env(AUTO_OMP_RESTART_DELAY="30") as e:
            self.start(e, AUTO_OMP_BIN=self.crash_bin(e, f'[[ $* == *--goal* ]] && [[ ! -e {e.tmp}/again ]] && {{ touch {e.tmp}/again; rm -f "$HOME/.omp/auto-omp/omp-app.started"; exit 143; }}\nsleep 99'))
            e.until(lambda: len(self.events(e, "start")) == 2, 10, "the fresh session")
            self.assertEqual([x["how"] for x in self.events(e, "start")], ["new", "new"])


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

    def test_clean_removes_control_text(self):
        self.assertEqual(omp_session.clean("a\x1b[2J\nb\u202ec"), "a [2J b c")


if __name__ == "__main__":
    unittest.main()
