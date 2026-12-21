"""Tests for team-ui.py (render, sanitizing, --once, and a real pty run)."""
import fcntl
import importlib.util
import json
import os
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI_PATH = os.path.join(ROOT, "team-ui.py")
spec = importlib.util.spec_from_file_location("team_ui", UI_PATH)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)

NOW = 1_000_000.0
EVIL = "\x1b[2J\u202e\n\t漢字漢字漢字😀😀 zero\u200bwidth " * 6


def agent(i, **kw):
    a = {"index": i, "id": "a%d" % i, "name": "agent%d" % i, "kind": "coder", "state": "build",
         "item": "c1-%03d" % i, "doing": "working on thing %d" % i, "since": NOW - 90,
         "model": "anthropic/claude-sonnet", "tier": "balanced", "route_reason": "default",
         "fallback": False, "requests": 3, "errors": 0, "tokens_in": 10, "tokens_out": 5,
         "cost": 0.01, "restarts": 0, "problem": None, "can": ["cancel"]}
    a.update(kw)
    return a


def snap(n=24, **kw):
    ags = [agent(i) for i in range(n)]
    if n > 2:
        ags[1].update(state="blocked", problem="needs a human", can=["cancel"])
        ags[2].update(state="failed", problem="boom", can=["retry"])
    s = {"v": 1, "repo": "/r/app", "name": "app", "written": NOW, "team_started": NOW - 3700,
         "cycle": 2, "autopilot": True, "stage": "building",
         "batch": {"items": 3, "age_min": 12, "cap_min": 60},
         "tasks": {"total": 40, "done": 10, "open": 30, "claimed": 5, "queued": 3, "reviewed": 1, "blocked": 2},
         "counts": {"running": 9, "waiting": 3, "blocked": 1, "failed": 1, "stopped": 1, "total": 14},
         "tokens": {"input": 1500, "cacheRead": 2000000, "output": 300, "cost": 0.12, "requests": 4,
                    "errors": 0, "partial": False},
         "alert": None, "agents": ags}
    s.update(kw)
    return s


def text(rows):
    return "\n".join("".join(t for t, _ in r) for r in rows)


def width_of(s):
    import unicodedata
    n = 0
    for c in s:
        if unicodedata.combining(c):
            continue
        n += 2 if unicodedata.east_asian_width(c) in "WF" else 1
    return n


class RenderTests(unittest.TestCase):
    def test_bounds(self):
        evil = snap(24)
        for a in evil["agents"]:
            a.update(name=EVIL, doing=EVIL, problem=EVIL, model=EVIL, item=EVIL, route_reason=EVIL)
        evil["alert"] = {"name": EVIL, "text": EVIL, "action": EVIL}
        evil["name"] = EVIL
        for st in (snap(24), evil):
            for w in (200, 80, 50, 20):
                for h in (50, 24, 8, 5):
                    for mode in ("list", "help", "confirm"):
                        rows = ui.render(st, w, h, "a3", NOW, "msg " + EVIL, mode)
                        self.assertLessEqual(len(rows), h)
                        for r in rows:
                            self.assertLessEqual(width_of("".join(t for t, _ in r)), w, (w, h, mode))
                        for r in rows:
                            for bad in ("\x1b", "\u202e", "\n", "\t", "\u200b", "\x7f"):
                                self.assertNotIn(bad, "".join(t for t, _ in r))

    def test_tiny(self):
        self.assertEqual(ui.render(snap(), 0, 5, None, NOW), [])
        rows = ui.render(snap(), 20, 5, None, NOW)
        self.assertEqual(len(rows), 5)

    def test_state_labels_visible(self):
        for w in (80, 50):
            out = text(ui.render(snap(), w, 40, "a0", NOW))
            self.assertIn("BLOCKED", out)
            self.assertIn("FAILED", out)

    def test_model_at_50(self):
        out = text(ui.render(snap(5), 50, 24, "a0", NOW))
        self.assertIn("claude-sonnet", out)

    def test_header(self):
        out = text(ui.render(snap(), 120, 40, "a0", NOW))
        for s in ("app", "BUILDING", "up 1h01m", "cycle 2", "9 running", "1 BLOCKED",
                  "1 FAILED", "10/40 done", "5 in progress", "3 queued (1 reviewed)", "2 blocked",
                  "no errors", "current sessions", "est. $0.12"):
            self.assertIn(s, out)
        over = snap(batch={"items": 2, "age_min": 90, "cap_min": 60})
        self.assertIn("OVER CAP", text(ui.render(over, 120, 40, "a0", NOW)))
        part = snap()
        part["tokens"]["partial"] = True
        self.assertIn(">=", text(ui.render(part, 120, 40, "a0", NOW)))

    def test_alert_and_stale(self):
        st = snap(alert={"agent": "coder1", "name": "coder1", "text": "auth: Invalid API key",
                         "action": "fix the key, then retry"})
        self.assertIn("! coder1: auth: Invalid API key — fix the key, then retry",
                      text(ui.render(st, 120, 40, "a0", NOW)))
        out = text(ui.render(snap(written=NOW - 42), 120, 40, "a0", NOW))
        self.assertIn("STALE: no update for 42s", out)
        self.assertNotIn("STALE", text(ui.render(snap(written=NOW - 5), 120, 40, "a0", NOW)))

    def test_footer_follows_can(self):
        def foot(sel):
            rows = ui.render(snap(), 100, 30, sel, NOW)
            return "".join(t for t, _ in rows[-1])
        self.assertIn("c cancel", foot("a1"))
        self.assertNotIn("r retry", foot("a1"))
        self.assertIn("r retry", foot("a2"))
        self.assertNotIn("c cancel", foot("a2"))
        f = foot("a0")
        for s in ("↑↓ select", "Enter open", "l logs", "g grid", "? help", "q detach"):
            self.assertIn(s, f)
        self.assertIn("q detach", "".join(t for t, _ in ui.render(snap(), 30, 10, "a0", NOW)[-1]))

    def test_message_above_footer(self):
        rows = ui.render(snap(), 80, 24, "a0", NOW, "cancel: ok")
        self.assertIn("cancel: ok", "".join(t for t, _ in rows[-2]))

    def test_confirm(self):
        rows = ui.render(snap(), 100, 24, "a1", NOW, "", "confirm")
        self.assertIn("cancel agent1? its claim and branch are kept. y/n", "".join(t for t, _ in rows[-1]))

    def test_help(self):
        rows = ui.render(snap(), 80, 24, "a0", NOW, "", "help")
        out = text(rows)
        for s in ("Ctrl-a o  back to this overview", "Ctrl-a ?  this help",
                  "Ctrl-a d  detach (agents keep running)", "Ctrl-b d there only drops the mirror",
                  "BLOCKED", "FAILED", "retrying"):
            self.assertIn(s, out)
        self.assertLessEqual(len(rows), 24)

    def test_scroll_keeps_selection(self):
        for h in (8, 10, 24):
            for i in range(24):
                rows = ui.render(snap(24), 80, h, "a%d" % i, NOW)
                self.assertTrue(any(r and r[0][1] == "sel@a%d" % i for r in rows), (h, i))
        out = text(ui.render(snap(24), 80, 10, "a12", NOW))
        self.assertRegex(out, r"↑\d+ more")
        self.assertRegex(out, r"↓\d+ more")

    def test_degrade(self):
        for st in ({}, None, {"agents": None}, {"agents": [None, 3, {"id": 5}, {"id": "x"}]},
                   {"counts": "x", "tasks": [], "tokens": 5, "batch": "b", "alert": 7, "agents": [{"id": "x", "can": 3, "since": "z"}]},
                   {"written": "yesterday", "agents": [{"id": "x", "state": None, "model": 5}]}):
            rows = ui.render(st, 80, 24, "x", NOW)
            self.assertEqual(len(rows), 24)
        self.assertIn("waiting for the first update", text(ui.render(None, 80, 24, None, NOW)))

    def test_sanitize(self):
        self.assertEqual(ui.clean("a\x1b[2Jb"), "a[2Jb")
        self.assertNotIn("\u202e", ui.clean("x\u202ey"))
        self.assertEqual(ui.clean("a\nb\tc"), "a b c")
        self.assertEqual(ui.clean("a\x00\x7f\x85b"), "a b")
        self.assertEqual(ui.dw("漢a"), 3)
        self.assertEqual(ui.dw("e\u0301"), 1)


class TimeSigTests(unittest.TestCase):
    def test_clock_ticks_only_change_the_signature_at_display_resolution(self):
        st = snap()
        # team_started is 3700s old, agents are 90s old: both render the same a second later.
        self.assertEqual(ui.time_sig(st, NOW), ui.time_sig(st, NOW + 1))
        # written is only a liveness stamp while the snapshot is fresh.
        self.assertEqual(ui.time_sig(snap(written=NOW - 5), NOW), ui.time_sig(snap(written=NOW - 4), NOW + 1))
        # Once stale, the header shows the seconds and must be redrawn as they tick.
        self.assertIn(42, ui.time_sig(snap(written=NOW - 42), NOW))
        self.assertIn(43, ui.time_sig(snap(written=NOW - 42), NOW + 1))

    def test_refresh_keeps_the_generation_when_only_the_stamp_changed(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            with open(p, "w") as f:
                json.dump(snap(written=NOW), f)
            u = ui.UI(p, "/no/auto-team", "/no/repo", "srv")
            u.refresh()
            gen = u.gen
            self.assertEqual(gen, 1)
            with open(p, "w") as f:
                json.dump(snap(written=NOW + 5), f)
            u.refresh()
            self.assertEqual(u.gen, gen)
            self.assertEqual(u.state["written"], NOW + 5)
            changed = snap(written=NOW + 9)
            changed["agents"][0]["state"] = "review"
            with open(p, "w") as f:
                json.dump(changed, f)
            u.refresh()
            self.assertEqual(u.gen, gen + 1)

    def test_terminal_loss_stops_the_view_but_a_resize_does_not(self):
        u = ui.UI("/nowhere", "/no/auto-team", "/no/repo", "srv")

        class Lost:
            def getch(self):
                raise OSError("terminal gone")

        class Resize:
            def getch(self):
                raise ui.curses.error("resize")

        class Key:
            def getch(self):
                return 65

        self.assertIsNone(u.read_key(Lost()))
        self.assertEqual(u.read_key(Resize()), -1)
        self.assertEqual(u.read_key(Key()), 65)



class OnceTests(unittest.TestCase):
    def test_once(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            with open(p, "w") as f:
                json.dump(snap(5, written=time.time()), f)
            r = subprocess.run([sys.executable, UI_PATH, "--once", "--width", "60", "--height", "20", p],
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.splitlines()
            self.assertLessEqual(len(lines), 20)
            self.assertTrue(all(width_of(x) <= 60 for x in lines))
            self.assertIn("BLOCKED", r.stdout)
            r = subprocess.run([sys.executable, UI_PATH, "--once", os.path.join(d, "none.json")],
                               capture_output=True, text=True, timeout=20)
            self.assertIn("waiting for the first update", r.stdout)
            with open(p, "w") as f:
                f.write("{corrupt")
            r = subprocess.run([sys.executable, UI_PATH, "--once", p], capture_output=True, text=True, timeout=20)
            self.assertIn("waiting for the first update", r.stdout)


class PtyTests(unittest.TestCase):
    def pump(self, fd, secs):
        end = time.time() + secs
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                try:
                    if not os.read(fd, 65536):
                        return
                except OSError:
                    return

    def wait_log(self, fd, log, n, secs=10):
        end = time.time() + secs
        while time.time() < end:
            self.pump(fd, 0.2)
            if os.path.exists(log):
                with open(log) as f:
                    data = f.read().split("--\n")
                data = [x for x in data if x]
                if len(data) >= n:
                    return [x.splitlines() for x in data]
        self.fail("fake auto-team was not called %d times" % n)

    def test_pty(self):
        import pty
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "log")
            fake = os.path.join(d, "auto-team.sh")
            with open(fake, "w") as f:
                f.write('#!/bin/sh\nprintf \'%%s\\n\' "$@" >> %s\necho -- >> %s\necho did it\n' % (log, log))
            os.chmod(fake, 0o755)
            state = os.path.join(d, "state.json")
            with open(state, "w") as f:
                json.dump(snap(4, written=time.time() + 3600), f)
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            env = dict(os.environ, TERM="xterm-256color")
            p = subprocess.Popen([sys.executable, UI_PATH, state, fake, "/r/app", "viewsrv"],
                                 stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
            os.close(slave)
            try:
                self.pump(master, 1.5)
                self.assertIsNone(p.poll())
                os.write(master, b"j")   # agent1 (blocked, can cancel)
                self.pump(master, 0.8)
                os.write(master, b"c")
                self.pump(master, 0.5)
                os.write(master, b"y")
                calls = self.wait_log(master, log, 1)
                self.assertEqual(calls[0], ["cancel", "/r/app", "a1"])
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 10, 40, 0, 0))
                p.send_signal(signal.SIGWINCH)
                self.pump(master, 1.0)
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 5, 20, 0, 0))
                p.send_signal(signal.SIGWINCH)
                self.pump(master, 1.0)
                self.assertIsNone(p.poll())
                os.write(master, b"q")
                calls = self.wait_log(master, log, 2)
                self.assertEqual(calls[1][:5], ["__ui", "/r/app", "viewsrv", "detach", "a1"])
                self.assertIsNone(p.poll())
            finally:
                p.kill()
                p.wait()
                os.close(master)


if __name__ == "__main__":
    unittest.main()
