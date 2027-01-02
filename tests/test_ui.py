"""Tests for team-ui.py (render, sanitizing, --once, and a real pty run)."""
import contextlib
import importlib
import importlib.util
import io
import json
import os
import re
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests.harness import WINDOWS, linux

if not WINDOWS:
    import fcntl
    import termios

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI_PATH = os.path.join(ROOT, "team-ui.py")
spec = importlib.util.spec_from_file_location("team_ui", UI_PATH)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
write_json = importlib.import_module("team-state").write_json  # as the updater writes the snapshot
curses = unittest.skipUnless(ui.curses, "the keys need the package windows-curses")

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


G = 1 << 30


def sysinfo(**kw):
    node = {"pid": 40309, "cpu": 182.0, "rss": int(1.2 * G), "name": "node", "cwd": "/r/app-a1/sites"}
    dockerd = {"pid": 1203, "cpu": 9.0, "rss": int(2.1 * G), "name": "dockerd", "cwd": None}
    s = {"cpu": {"pct": 37.4, "cores": [10.0, 95.0, 0.0, 50.0], "load": [1.5, 2.3, 3.0],
                 "temp": 45.875, "parts": [37.5, 34.0], "part": "ccd", "thread_temps": []},
         "mem": {"total": 125 * G, "used": 13 * G, "avail": 112 * G, "swap_total": 8 * G, "swap_used": 0},
         "disk": {"path": "/work", "total": 1800 * G, "used": 31 * G},
         "net": {"rx": 1.5 * (1 << 20), "tx": 300.0 * 1024},
         "gpus": [{"kind": "amd", "name": "", "util": 3, "mem_used": 17 * G, "mem_total": 32 * G, "temp": 25}],
         "procs": {"cpu": [node, dockerd], "mem": [dockerd, node]}}
    s.update(kw)
    return s


def agent_rows(rows):
    return [r for r in rows if r and "@" in r[0][1]]


def line_of(rows, s):
    """The index of the first row that shows `s`."""
    return next(i for i, r in enumerate(rows) if s in "".join(t for t, _ in r))


METERS = ("cpu  ", "thr  ", "mem  ", "gpu  ", "disk ")


class SystemPanelTests(unittest.TestCase):
    def test_a_wide_terminal_has_the_processes_bottom_left_and_the_meters_to_their_right(self):
        rows = ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=sysinfo())
        plain = ui.render(snap(4), 200, 40, "a0", NOW)
        out = text(rows)
        for s in ("37%", "load 1.5 2.3 3.0", "4 cores", "46°C", "ccd 38° 34°",
                  "13.0/125G", "avail 112G", "swap 0/8.0G", "3%", "amd", "vram 17.0/32.0G", "25°C",
                  "31.0G/1.8T", "/work", "net ↓1.5M/s ↑300K/s",
                  "pid", "40309", "182", "1.2G", "node", "1203", "2.1G", "dockerd"):
            self.assertIn(s, out)
        last = max(i for i, r in enumerate(rows) if r and "@" in r[0][1])
        self.assertEqual(rows[:last + 1], plain[:last + 1])                    # nothing above the panel moves
        top = line_of(rows, "pid")
        self.assertGreater(top, last)
        self.assertEqual(line_of(rows, "40309"), top + 1)
        at = [line_of(rows, s) for s in ("load 1.5", "avail 112G", "vram 17.0", "/work")]
        self.assertEqual(at, list(range(top, top + 4)))                        # beside the list, from its first row
        cols = {text([rows[i]]).index(m) for i, m in zip(at, ("cpu  ", "mem  ", "gpu  ", "disk "))}
        self.assertEqual(len(cols), 1)                                         # in one column
        self.assertGreater(cols.pop(), text([rows[top]]).index("name") + 4)    # to the right of the process columns

    def test_each_thread_has_a_cell_with_its_load_under_the_meters(self):
        rows = ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=sysinfo())
        disk = line_of(rows, "/work")
        cells = [text([r]) for r in rows[disk + 1:disk + 5]]
        for i, pct in enumerate(("10%", "95%", "0%", "50%")):
            self.assertRegex(cells[i], r"\b%d [█░]+ +%s" % (i, pct))
        self.assertNotIn("thr  ", text(rows))
        many = sysinfo()
        many["cpu"]["cores"] = [float(i % 100) for i in range(32)]
        rows = ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=many)
        grid = [text([r]) for r in rows if re.search(r"\b0 [█░]+ +0%", text([r]))]
        self.assertEqual(len(grid), 1)
        self.assertRegex(grid[0], r"\b0 [█░]+ +0% .*\b8 [█░]+ +8% .*\b16 [█░]+ +16% .*\b24 [█░]+ +24%")   # threads run down each column

    def test_a_thread_cell_shows_its_core_temperature_where_the_host_reports_one(self):
        si = sysinfo()
        si["cpu"]["thread_temps"] = [48.0, 61.4, None, 48.0]
        out = [text([r]) for r in ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=si)]
        self.assertTrue(any(re.search(r"\b0 [█░]+ +10% 48°", x) for x in out))
        self.assertTrue(any(re.search(r"\b1 [█░]+ +95% 61°", x) for x in out))
        self.assertFalse(next(x for x in out if re.search(r"\b2 [█░]+ +0%", x)).rstrip().endswith("°"))

    def test_more_threads_than_fit_as_cells_become_one_strip(self):
        many = sysinfo()
        many["cpu"]["cores"] = [50.0] * 512
        out = text(ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=many))
        self.assertIn("thr  ▅▅▅▅", out)
        self.assertIn("512 cores", out)

    def test_a_narrow_terminal_has_the_meters_under_the_agents(self):
        rows = ui.render(snap(4), 120, 40, "a0", NOW, sysinfo=sysinfo())
        plain = ui.render(snap(4), 120, 40, "a0", NOW)
        last = max(i for i, r in enumerate(rows) if r and "@" in r[0][1])
        at = [line_of(rows, m) for m in METERS]
        self.assertEqual(at, list(range(at[0], at[0] + len(METERS))))
        self.assertGreater(at[0], last)
        self.assertGreater(line_of(rows, "40309"), at[-1])
        self.assertEqual(rows[:last + 1], plain[:last + 1])

    def test_a_wide_terminal_with_no_spare_rows_has_no_panel(self):
        self.assertEqual(ui.render(snap(24), 200, 24, "a3", NOW, sysinfo=sysinfo()),
                         ui.render(snap(24), 200, 24, "a3", NOW))

    def test_a_process_shows_its_name_and_the_agent_whose_worktree_it_runs_in(self):
        out = text(ui.render(snap(4), 200, 40, "a0", NOW, sysinfo=sysinfo())).splitlines()
        self.assertRegex(next(x for x in out if "40309" in x), r"\bagent1 +node\b")
        self.assertRegex(next(x for x in out if "1203" in x), r" - +dockerd\b")
        ags = [{"id": "tester", "name": "lead"}, {"id": "plat_a", "name": "plat_a"}, {"id": "plat", "name": "plat"}]
        for cwd, who in (("/r/app", "lead"), ("/r/app/sites/x", "lead"), ("/r/app-plat_a", "plat_a"),
                         ("/r/app-plat_a/sites", "plat_a"), ("/r/app-plat", "plat"), ("/r/app-plat_b", "-"),
                         ("/r/application", "-"), ("/", "-"), (None, "-"), (7, "-")):
            self.assertEqual(ui.agent_of(cwd, "/r/app", ags), who, cwd)

    def test_memory_order(self):
        for w in (200, 120):
            rows = ui.render(snap(4), w, 40, "a0", NOW, sysinfo=sysinfo(), sort="mem")
            self.assertLess(line_of(rows, "1203"), line_of(rows, "40309"))
            rows = ui.render(snap(4), w, 40, "a0", NOW, sysinfo=sysinfo())
            self.assertLess(line_of(rows, "40309"), line_of(rows, "1203"))

    def test_agents_never_lose_rows_to_the_panel(self):
        for n in (4, 24):
            for w in (200, 120, 80, 50):
                for h in (50, 40, 34, 30, 24, 12, 5):
                    plain = ui.render(snap(n), w, h, "a3", NOW)
                    rows = ui.render(snap(n), w, h, "a3", NOW, sysinfo=sysinfo())
                    self.assertEqual(len(rows), len(plain))
                    self.assertEqual(agent_rows(rows), agent_rows(plain), (n, w, h))
                    self.assertEqual(rows[-1], plain[-1])
        self.assertEqual(ui.render(snap(24), 80, 24, "a3", NOW, sysinfo=sysinfo()), ui.render(snap(24), 80, 24, "a3", NOW))

    def test_a_short_terminal_keeps_the_bars_and_drops_the_processes(self):
        tall = text(ui.render(snap(4), 120, 40, "a0", NOW, sysinfo=sysinfo()))
        short = text(ui.render(snap(4), 120, 21, "a0", NOW, sysinfo=sysinfo()))
        self.assertIn("40309", tall)
        self.assertIn("load 1.5", short)
        self.assertIn("avail 112G", short)
        self.assertNotIn("40309", short)
        self.assertNotIn("pid", short)

    def test_no_panel_before_the_first_rates(self):
        first = sysinfo(cpu={"pct": None, "cores": [], "load": [1.5, 2.3, 3.0]})
        for w in (200, 120):
            plain = ui.render(snap(4), w, 40, "a0", NOW)
            for si in (None, first):
                self.assertEqual(ui.render(snap(4), w, 40, "a0", NOW, sysinfo=si), plain)

    def test_untrusted_and_broken_samples_stay_in_bounds(self):
        evil = sysinfo()
        for p in evil["procs"]["cpu"]:
            p.update(name=EVIL, cwd=EVIL)
        evil["gpus"][0].update(name=EVIL, kind=EVIL)
        evil["disk"]["path"] = EVIL
        evil["cpu"]["part"] = EVIL
        odd = [evil, {}, {"cpu": "x"}, {"cpu": {"pct": 50}},
               {"cpu": {"pct": 1e9, "cores": ["x", None, -5, 1e9], "load": "no", "temp": "hot", "parts": [None, "x", 1e9], "part": 5,
                        "thread_temps": ["x", 1e9, None]}},
               sysinfo(cpu={"pct": 5, "cores": [1.0] * 700, "load": [], "thread_temps": "no"}),
               sysinfo(mem=None, disk=None, net=None, gpus=None, procs=None),
               sysinfo(mem={"total": "x"}, disk={"total": 0, "used": 5}, net={"rx": None}, gpus=[None, 3, {}],
                       procs={"cpu": [None, {}, {"pid": "x", "cpu": "y", "rss": None, "name": None}], "mem": 5})]
        for si in odd:
            for w in (200, 80, 50, 20):
                for h in (50, 24, 8):
                    for sort in ("cpu", "mem"):
                        rows = ui.render(snap(4), w, h, "a3", NOW, sysinfo=si, sort=sort)
                        self.assertEqual(len(rows), h)
                        for r in rows:
                            line = "".join(t for t, _ in r)
                            self.assertLessEqual(width_of(line), w, (w, h))
                            for bad in ("\x1b", "\u202e", "\n", "\t", "\u200b", "\x7f"):
                                self.assertNotIn(bad, line)

    @linux("Windows has no system panel; tests/windows/test_view.py sees that nothing offers it")
    def test_help_and_footer_name_the_keys(self):
        out = text(ui.render(snap(), 80, 30, "a0", NOW, "", "help"))
        self.assertIn("system panel on/off", out)
        self.assertIn("m  its processes by memory or CPU", out)
        self.assertIn("s system", "".join(t for t, _ in ui.render(snap(), 120, 30, "a0", NOW)[-1]))


class FakeSampler:
    def __init__(self):
        self.calls = 0

    def sample(self):
        self.calls += 1
        return sysinfo(n=self.calls)


@curses
class SystemKeyTests(unittest.TestCase):
    def ui(self):
        u = ui.UI("/nowhere", "/no/auto-team", "/no/repo", "srv")
        u.sampler = FakeSampler()
        return u

    def test_samples_are_taken_every_few_seconds_not_every_tick(self):
        u = self.ui()
        u.sys_tick(10.0)                   # the baseline: rates need two readings
        self.assertIsNone(u.sysinfo)
        u.sys_tick(10.0 + ui.SYS_FIRST / 2)
        self.assertEqual(u.sampler.calls, 1)
        gen = u.sys_gen
        u.sys_tick(10.0 + ui.SYS_S)
        self.assertEqual((u.sampler.calls, u.sysinfo["n"]), (2, 2))
        self.assertNotEqual(u.sys_gen, gen)

    def test_s_hides_the_panel_and_stops_sampling(self):
        u = self.ui()
        u.sys_tick(10.0)
        u.sys_tick(13.0)
        u.key(ord("s"), 40)
        self.assertIsNone(u.sysinfo)
        u.sys_tick(20.0)
        self.assertEqual(u.sampler.calls, 2)
        u.key(ord("s"), 40)
        u.sys_tick(30.0)                   # a fresh baseline, so no stale average is shown
        self.assertIsNone(u.sysinfo)
        u.sys_tick(33.0)
        self.assertEqual(u.sysinfo["n"], 4)

    def test_the_panel_is_back_soon_after_s(self):
        # Two seconds of nothing after s reads as "it didn't work", and a second s hides it again.
        u = self.ui()
        u.sys_tick(10.0)
        u.sys_tick(13.0)
        u.key(ord("s"), 40)
        self.assertIn("s shows them again", u.message)
        u.key(ord("s"), 40)
        self.assertEqual(u.message, "")
        u.sys_tick(20.0)
        u.sys_tick(20.01 + ui.SYS_FIRST)
        self.assertEqual(u.sysinfo["n"], 4)
        u.sys_tick(21.0 + ui.SYS_FIRST)    # from then on at the usual pace
        self.assertEqual(u.sampler.calls, 4)
        u.sys_tick(20.02 + ui.SYS_FIRST + ui.SYS_S)
        self.assertEqual(u.sampler.calls, 5)

    def test_the_first_panel_comes_as_soon(self):
        u = self.ui()
        u.sys_tick(10.0)
        u.sys_tick(10.01 + ui.SYS_FIRST)
        self.assertEqual(u.sysinfo["n"], 2)

    def test_keys_work_with_caps_lock_on(self):
        u = self.ui()
        u.sys_tick(10.0)
        u.sys_tick(13.0)
        u.key(ord("S"), 40)
        self.assertFalse(u.sys_on)
        u.key(ord("S"), 40)
        self.assertTrue(u.sys_on)
        u.key(ord("M"), 40)
        self.assertEqual(u.sort, "mem")

    def test_m_switches_the_process_order(self):
        u = self.ui()
        self.assertEqual(u.sort, "cpu")
        u.key(ord("m"), 40)
        self.assertEqual(u.sort, "mem")
        u.key(ord("m"), 40)
        self.assertEqual(u.sort, "cpu")

    def test_a_failing_sampler_never_ends_the_view(self):
        u = self.ui()

        class Broken:
            def sample(self):
                raise OSError("no /proc")

        u.sampler = Broken()
        u.sys_tick(10.0)
        u.sys_tick(13.0)
        self.assertIsNone(u.sysinfo)
        u.sampler = None                   # a host without /proc
        u.key(ord("s"), 40)
        u.key(ord("s"), 40)
        self.assertIn("no system statistics", u.message)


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
            write_json(p, snap(written=NOW))
            u = ui.UI(p, "/no/auto-team", "/no/repo", "srv")
            u.refresh()
            gen = u.gen
            self.assertEqual(gen, 1)
            write_json(p, snap(written=NOW + 5))
            u.refresh()
            self.assertEqual(u.gen, gen)
            self.assertEqual(u.state["written"], NOW + 5)
            changed = snap(written=NOW + 9)
            changed["agents"][0]["state"] = "review"
            write_json(p, changed)
            u.refresh()
            self.assertEqual(u.gen, gen + 1)

    def test_a_snapshot_that_was_replaced_is_told_apart(self):
        """Also by one of the same length within the same tick of the clock."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            before = None
            for n in range(500):
                write_json(p, {"n": 1000 + n})
                self.assertNotEqual(ui.stamp(p), before, n)
                before = ui.stamp(p)

    def test_a_python_without_curses_says_so(self):
        with mock.patch.object(ui, "curses", None), contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(ui.main(["state.json", "auto-team.sh", "repo", "view"]), 1)
        self.assertEqual(said.getvalue(), "team-ui.py: this Python has no curses module, which the overview is drawn with\n")

    @curses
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
            r = subprocess.run([sys.executable, "-X", "utf8", UI_PATH, "--once", "--width", "60", "--height", "20", p],
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.splitlines()
            self.assertLessEqual(len(lines), 20)
            self.assertTrue(all(width_of(x) <= 60 for x in lines))
            self.assertIn("BLOCKED", r.stdout)
            r = subprocess.run([sys.executable, "-X", "utf8", UI_PATH, "--once", os.path.join(d, "none.json")],
                               capture_output=True, text=True, timeout=20)
            self.assertIn("waiting for the first update", r.stdout)
            with open(p, "w") as f:
                f.write("{corrupt")
            r = subprocess.run([sys.executable, "-X", "utf8", UI_PATH, "--once", p], capture_output=True, text=True, timeout=20)
            self.assertIn("waiting for the first update", r.stdout)


@linux("a terminal made with pty; tests/windows/test_view.py has the program in one of psmux'")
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

    def collect(self, fd, secs, until):
        """What the program drew in the next `secs` seconds, or up to the first `until`."""
        end, got = time.time() + secs, b""
        while time.time() < end and until not in got:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                try:
                    got += os.read(fd, 65536)
                except OSError:
                    break
        return got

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
                if os.path.exists("/proc/stat"):
                    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
                    p.send_signal(signal.SIGWINCH)
                    self.assertIn(b"cores", self.collect(master, 2 * ui.SYS_S + 2, b"cores"))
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
