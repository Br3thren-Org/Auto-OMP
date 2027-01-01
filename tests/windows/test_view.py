"""The live view on Windows, with a real psmux: a terminal in which somebody types and clicks, which is another psmux, and the view in it. What is on the
screen is read from that terminal, and the rest from what the view's own server says."""
import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest

from tests.harness import LEAD, Env, item
from tests.windows.harness import Process, started_in

if os.name == "nt":
    from autoteam.system import HINT, label, windows
    from autoteam.roster import run_name

FOUR = "coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n"
TWELVE = "".join(f"coder{n} | builder | * | Coder\n" for n in range(1, 11)) + "keeper | gatekeeper | * | Lands\n"
V = "auto-team-view-app"
HAS_CURSES = os.name == "nt" and not windows.lacks_curses()


class Terminal:
    """A terminal with a program in it."""
    def __init__(self, e, cols, rows, *argv, name="terminal"):
        self.e, self.name = e, name
        self.mux("-f", os.devnull, "new-session", "-d", "-s", name, "-x", str(cols), "-y", str(rows), "--", *argv)
        self.mux("set", "-g", "status", "off")

    def mux(self, *argv, check=False):
        return self.e.tmux(self.name, *argv, check=check).stdout

    def type(self, *keys):
        """Ctrl-a is C-a, and what is no name of a key is typed as it is."""
        for key in keys:
            self.mux("send-keys", "-t", self.name, key)

    def screen(self):
        return self.mux("capture-pane", "-p", "-t", self.name)

    def click(self, text, nth=0):
        """Click where that text is on the screen."""
        lines = self.screen().split("\n")
        at = [(line.index(text) + 2, y) for y, line in enumerate(lines, 1) if text in line]
        if len(at) <= nth:
            raise AssertionError(f"{text!r} is not on the screen:\n" + "\n".join(lines))
        self.press(*at[nth])

    def press(self, x, y):
        self.mux("send-keys", "-t", self.name, "-l", f"\x1b[<0;{x};{y}M\x1b[<0;{x};{y}m")

    def size(self, cols, rows):
        self.mux("resize-window", "-t", self.name, "-x", str(cols), "-y", str(rows))

    def ended(self):
        return self.e.tmux(self.name, "has-session", "-t", self.name, check=False).returncode != 0


class Windows:
    """Notes each window that comes up on the desktop meanwhile."""
    def __enter__(self):
        self.before, self.new, self.over = self.shown(), {}, threading.Event()
        self.thread = threading.Thread(target=self.look)
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.thread.join()

    def look(self):
        while not self.over.wait(0.005):
            for h, what in self.shown().items():
                if h not in self.before:
                    self.new[h] = what

    @staticmethod
    def shown():
        user, found = ctypes.WinDLL("user32"), {}
        user.IsWindowVisible.argtypes = [ctypes.c_void_p]
        user.GetClassNameW.argtypes = user.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(h, _):
            if user.IsWindowVisible(h):
                name, title = ctypes.create_unicode_buffer(80), ctypes.create_unicode_buffer(80)
                user.GetClassNameW(h, name, 80)
                user.GetWindowTextW(h, title, 80)
                if "Console" in name.value or "CASCADIA" in name.value:
                    found[h] = f"{name.value} {title.value}"
            return True
        user.EnumWindows(each, None)
        return found


@unittest.skipUnless(HAS_CURSES, "the view needs the package windows-curses")
class ViewCase(unittest.TestCase):
    ROSTER = FOUR

    @classmethod
    def setUpClass(cls):
        cls.e = e = Env()
        cls.addClassCleanup(e.__exit__)
        e.git_repo([item(n, "core") for n in range(1, 5)])
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + cls.ROSTER))
        cls.names = ["lead", *re.findall(r"(?m)^\w+", cls.ROSTER)]
        cls.runs = {n: run_name(e.repo + ("" if n == "lead" else "-" + n)) for n in cls.names}

    def tearDown(self):
        for server in V, "terminal":
            self.e.tmux(server, "kill-server", check=False)
        self.gone()

    # what the view is
    def v(self, *argv):
        return self.e.tmux(V, *argv, check=False).stdout.rstrip("\n")

    def at(self):
        """The window in front, whether a tile is enlarged, and which pane is selected."""
        return self.v("display", "-p", "-t", "view:", "#{window_name} #{window_zoomed_flag} #{pane_index}")

    def windows(self):
        return [w for w in self.v("list-windows", "-t", "view", "-F", "#{window_name}").split("\n") if not w.startswith("do-")]

    def tiles(self):
        return [line.split("  ")[0] for line in self.v("list-panes", "-t", "view:grid", "-F", "#{pane_title}").split("\n")[:-1]]

    def agent_size(self, name):
        run = self.runs[name]
        return self.e.tmux("auto-" + run, "display", "-p", "-t", run.lower(), "#{window_width}x#{window_height}").stdout.strip()

    def processes(self, *words):
        """Those of this view's processes that have these words in their command lines."""
        every = {pid: windows.arguments(pid) for pid in windows.processes()}
        return [Process(pid, windows.created(pid)) for pid, argv in every.items() if argv and any(self.e.tmp in a.replace("\\", "/") or a == label(V) for a in argv) and all(w in argv for w in words)]

    def updaters(self):
        return self.processes("__names")

    def gone(self):
        """Nothing of a view is left."""
        mirrors = lambda: [p for p in self.processes() if any("mirror.py" in a or a in ("attach", "__names", "__ui") or "team-ui.py" in a for a in windows.arguments(p))]
        self.e.until(lambda: not mirrors(), 15, "the end of all that the view has started")

    def until(self, cond, what, most=15):
        try:
            return self.e.until(cond, most, what, every=0.1)
        except AssertionError as error:
            raise AssertionError(f"{error}\nat {self.at()!r}, windows {self.windows()}\n{self.t.screen()}") from None

    def open(self, *how, size=(150, 40)):
        self.t = Terminal(self.e, *size, self.e.T, "view", self.e.repo, *how)
        return self.t

    def overview(self, *how, **options):
        t = self.open(*how, **options)
        took = self.until(lambda: "select" in t.screen() and "keeper" in t.screen(), "the overview")
        return t, took


class Four(ViewCase):
    def test_the_overview(self):
        with Windows() as seen:
            started = time.time()
            t, _ = self.overview()
            print(f"\n[from view to a filled overview: {time.time() - started:.2f} s]")
            self.assertRegex(t.screen(), r"app +.*Help")
            self.assertEqual(len(self.updaters()), 1)
            self.assertNotIn("system", t.screen())
            t.type("?")
            self.until(lambda: "press any key" in t.screen(), "the help")
            self.assertNotIn("system panel", t.screen())
            t.type("x")
            for size in (80, 24), (200, 50), (40, 12):
                t.size(*size)
                self.until(lambda: self.v("display", "-p", "-t", "view:", "#{window_width}") == str(size[0]), "the resize")
                self.until(lambda: "lead" in t.screen() and ("quit" in t.screen() or "detach" in t.screen()), "the overview at that size")
            time.sleep(3)
        self.assertEqual(seen.new, {})


if __name__ == "__main__":
    unittest.main()
