"""The live view on Windows, with a real psmux: a terminal in which somebody types and clicks, which is another psmux, and the view in it. What is on the
screen is read from that terminal, and the rest from what the view's own server says."""
import contextlib
import ctypes
import importlib
import itertools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import unittest.mock
with contextlib.suppress(ImportError):
    import _winapi

from tests.harness import LEAD, Env, item
from tests.windows.harness import Process, launcher, started_in

if os.name == "nt":
    from autoteam.system import HINT, label, windows
    from autoteam.roster import run_name

state = importlib.import_module("team-state")
FOUR = "coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n"
TWELVE = "".join(f"coder{n} | builder | * | Coder\n" for n in range(1, 11)) + "keeper | gatekeeper | * | Lands\n"
V = "auto-team-view-app"
HAS_CURSES = os.name == "nt" and not windows.lacks_curses()


class Terminal:
    """A terminal with a program in it. Each has a name of its own: a psmux server whose program has ended keeps its name for some 60 ms after has-session
    has said that it is gone, and a new one of that name ends in them, without a word."""
    numbers, open = itertools.count(1), []

    def __init__(self, e, cols, rows, *argv):
        self.e, self.name = e, f"terminal{next(self.numbers)}"
        self.open.append(self)
        self.mux("-f", os.devnull, "new-session", "-d", "-s", self.name, "-x", str(cols), "-y", str(rows), "--", *argv)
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
        self.e.until(lambda: text in self.screen(), 5, f"{text!r} on the screen")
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
    ROSTER, REPO, V = FOUR, "app", V

    @classmethod
    def setUpClass(cls):
        cls.e = e = Env()
        cls.addClassCleanup(e.__exit__)
        e.repo = f"{e.home}/{cls.REPO}"
        os.makedirs(e.repo, exist_ok=True)
        e.git_repo([item(n, "core") for n in range(1, 5)])
        e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + cls.ROSTER))
        cls.names = ["lead", *re.findall(r"(?m)^\w+", cls.ROSTER)]
        up = lambda run: "fake omp at work" in e.tmux("auto-" + run, "capture-pane", "-p", "-t", run.lower(), check=False).stdout
        cls.runs = {n: run_name(e.repo + ("" if n == "lead" else "-" + n)) for n in cls.names}
        e.until(lambda: all(map(up, cls.runs.values())), 30, "every agent's screen")

    def tearDown(self):
        self.v("kill-server")
        while Terminal.open:
            Terminal.open.pop().mux("kill-server")
        self.gone()

    # what the view is
    def v(self, *argv):
        return self.e.tmux(self.V, *argv, check=False).stdout.rstrip("\n")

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

    def tile_width(self, name):
        return self.v("display", "-p", "-t", f"view:grid.{self.names.index(name)}", "#{pane_width}")

    def processes(self, *words):
        """Those of this view's processes that have these words in their command lines."""
        every = {pid: windows.arguments(pid) for pid in windows.processes()}
        return [Process(pid, windows.created(pid)) for pid, argv in every.items() if argv and any(self.e.tmp in a.replace("\\", "/") or a in (self.V, label(self.V)) for a in argv) and all(w in argv for w in words)]

    def updaters(self):
        return self.processes("__names")

    def started(self):
        """What the view has started, by number. A mirror names neither the view nor this test in its command line."""
        found = {}
        for h in started_in(self.e.tmp):
            pid, runs = windows.kernel.GetProcessId(h), windows.kernel.WaitForSingleObject(h, 0)
            windows.kernel.CloseHandle(h)
            argv = windows.arguments(pid) if runs else []
            if any("mirror.py" in a or a in ("attach", "__names", "__ui") or "team-ui.py" in a for a in argv):
                found[pid] = argv
        return found

    def gone(self):
        """Nothing of a view is left."""
        self.e.until(lambda: not self.started(), 15, "the end of all that the view has started")

    def mirror_of(self, name):
        return [pid for pid, argv in self.started().items() if any("mirror.py" in a for a in argv) and name in argv]

    def agent(self, name, *argv):
        """Ask an agent's own psmux. Without argv: what is on its screen."""
        run = self.runs[name]
        return self.e.tmux("auto-" + run, *(argv or ("capture-pane", "-p")), "-t", run.lower(), check=False).stdout

    def who_got(self, text):
        return [n for n in self.names if text in self.agent(n)]

    def blocked(self, name):
        """Let an agent's state change, and so its tile's title."""
        flag = f"{self.e.runs}/{self.runs[name]}.blocked"
        with open(flag, "w") as f:
            f.write("config: a trial")
        self.addCleanup(lambda: os.path.exists(flag) and os.remove(flag))
        return flag

    def grid(self, *how):
        t = self.open("--grid", *how)
        self.until(lambda: self.at() == "grid 0 4" and t.screen().count("fake omp at work") == 4, "four live tiles")
        return t

    def until(self, cond, what, most=15):
        try:
            return self.e.until(cond, most, what, every=0.1)
        except AssertionError as error:
            raise AssertionError(f"{error}\nat {self.at()!r}, windows {self.windows()}\n{self.t.screen()}") from None

    def open(self, *how, size=(150, 40)):
        self.t = Terminal(self.e, *size, self.e.T, "view", self.e.repo, *how)
        return self.t

    def with_a_python_whose_path_has_a_blank(self):
        """As C:/Program Files/Python312, where it is for all users. Everything that the view starts in a window."""
        folder = f"{self.e.tmp}/my py"
        _winapi.CreateJunction(os.path.dirname(sys._base_executable), folder)
        self.addCleanup(os.rmdir, folder)
        self.t = t = Terminal(self.e, 150, 40, f"{folder}/python.exe", f"{self.e.scripts}/autoteam", "view", self.e.repo)
        overview = lambda: self.at() == "overview 0 0" and "> lead" in t.screen()
        self.until(overview, "the overview", 30)
        t.type("j", "Enter")
        self.until(lambda: self.at() == "coder1 0 0" and "fake omp at work" in t.screen(), "coder1's window")
        t.type("C-a", "o")
        self.until(lambda: self.at() == "overview 0 0", "the overview again")
        t.type("l")
        self.until(lambda: self.at() == "logs-coder1 0 0" and "--- session ---" in t.screen(), "coder1's log")
        n = len(self.names)
        t.click("Overview")
        t.click("Grid")
        self.until(lambda: self.at() == f"grid 0 {n}" and t.screen().count("fake omp at work") == n and HINT in t.screen(), "the grid and the line below it")
        t.click("−")
        self.until(lambda: "1/2" in t.screen() and self.tiles() == self.names[:n - 1], "one tile less")
        t.click("▶")
        self.until(lambda: self.tiles() == self.names[n - 1:] and t.screen().count("fake omp at work") == 1, "the last one")
        t.click("Overview")
        # Its program is started again in the first window, and in the one that was built for that.
        for how in "program", "window", "program":
            pid = self.v("list-panes", "-t", "view:overview", "-F", "#{pane_pid}")
            self.v("kill-window", "-t", "view:overview") if how == "window" else self.e.sh("taskkill", "/F", "/PID", pid)
            self.until(lambda: self.v("list-panes", "-t", "view:overview", "-F", "#{pane_dead} #{pane_pid}") not in ("", f"1 {pid}", f"0 {pid}"), f"another overview after the end of its {how}")
            t.type("C-a", "o")
            self.until(lambda: self.at() == "overview 0 0" and "lead" in t.screen() and "select" in t.screen(), "the overview")
        ours = [argv[0].replace("\\", "/") for argv in self.started().values() if argv[0].endswith("python.exe")]
        self.assertEqual([python for python in ours if "/my py/" not in python], [])
        self.assertGreaterEqual(len(ours), 4)  # the overview, the updater, and the mirrors of a page and of a window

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
            self.assertRegex(t.screen(), r"^ app +\S* ?Grid .*Help")  # and no button for the window that is in front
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


    def test_a_python_whose_path_has_a_blank(self):
        self.with_a_python_whose_path_has_a_blank()

    def test_an_agents_own_window(self):
        t, _ = self.overview()
        t.type("j", "Enter")
        self.until(lambda: self.at() == "coder1 0 0" and "fake omp at work" in t.screen(), "coder1's window")
        self.until(lambda: self.agent_size("coder1").startswith("150x"), "its size")
        t.type("C-a", "o")
        self.until(lambda: self.at() == "overview 0 0", "the overview again")
        t.type("g")
        self.until(lambda: self.at() == "grid 0 4" and self.tiles() == self.names, "the grid")
        self.until(lambda: self.agent_size("coder1").startswith(self.tile_width("coder1") + "x"), "the tile's size")
        t.type("C-a", "o")
        # Once it is seen whole: PDCurses can lose a key in the moment in which the overview gets the row that the grid had for the agents' buttons.
        self.until(lambda: self.at() == "overview 0 0" and t.screen().split("\n")[1].startswith("app "), "the overview again")
        t.type("Enter")  # it is open, and its mirror has been there all the time
        self.until(lambda: self.at() == "coder1 0 0" and self.agent_size("coder1").startswith("150x"), "the whole window again")
        t.type("C-a", "g")
        self.until(lambda: self.at() == "grid 0 4" and self.agent_size("coder1").startswith(self.tile_width("coder1") + "x"), "the tile's size again")
        self.assertCountEqual(self.windows(), ["overview", "coder1", "grid"])
        # Neither these keys nor the end of a window lead to a button. Somebody has opened one more, with a blank in its name.
        own = self.v("new-window", "-dP", "-F", "#{window_id}", "-t", "view:", "-n", "my own")
        self.until(lambda: "my own" in self.windows(), "the window with a blank in its name")
        t.type("C-a", "o")
        self.until(lambda: self.at() == "overview 0 0", "the overview")
        for key, to in ("p", "my own"), ("n", "overview"), ("n", "coder1"), ("n", "grid"), ("p", "grid"):  # on the grid they turn its pages, and here is one
            t.type("C-a", key)
            self.until(lambda: self.at().startswith(to), f"{to} after {key}")
        self.v("kill-window", "-t", own)
        self.until(lambda: "my own" not in self.windows(), "its end")
        self.v("kill-window", "-t", "view:grid")
        self.until(lambda: self.at().split(" ")[0] in ("coder1", "overview"), "another window")

    def test_logs(self):
        t, _ = self.overview()
        t.type("l")
        self.until(lambda: self.at() == "logs-lead 0 0" and "--- session ---" in t.screen(), "the integrator's log")
        t.type("C-c")
        self.until(lambda: self.at() == "overview 0 0" and self.windows() == ["overview"], "the overview after the log")
        # Somebody has split that window, and closes his half with psmux' own key, which for a tile of the grid is something else (finish_view).
        t.type("l")
        self.until(lambda: self.at() == "logs-lead 0 0", "the log again")
        self.v("split-window", "-t", "view:logs-lead")
        self.until(lambda: self.at() == "logs-lead 0 1", "the other half")
        t.type("C-a", "x")
        self.until(lambda: "kill-pane" in t.screen(), "psmux' question")
        t.type("y")
        self.until(lambda: self.at() == "logs-lead 0 0", "the log alone")
        time.sleep(0.5)
        t.type("C-c")
        self.until(lambda: self.at() == "overview 0 0" and self.windows() == ["overview"], "the overview, as the log still took what was typed")

    def test_the_grid(self):
        with Windows() as seen:
            self.use_the_grid()
        self.assertEqual(seen.new, {})

    def use_the_grid(self):
        t = self.open("--grid")
        self.until(lambda: self.at() == "grid 0 4" and t.screen().count("fake omp at work") == 4, "four live tiles")
        t.click("? Help")
        self.until(lambda: self.at() == "overview 0 0" and "press any key" in t.screen(), "the help")
        t.type("x", "C-a", "g")
        self.until(lambda: self.at() == "grid 0 4", "the grid again")
        self.assertEqual(self.tiles(), self.names)
        self.assertRegex(t.screen().split("\n")[1], r"^ +lead +coder1 +coder2 +keeper *$")
        self.until(lambda: HINT in t.screen(), "the line below the tiles")
        sizes = [tuple(map(int, l.split())) for l in self.v("list-panes", "-t", "view:grid", "-F", "#{pane_width} #{pane_height}").split("\n")]
        for n in 0, 1:
            self.assertLessEqual(max(s[n] for s in sizes[:4]) - min(s[n] for s in sizes[:4]), 2, sizes)
        # A click enlarges a tile, also the one that was enlarged last, and what is typed then goes to its agent.
        for _ in range(2):
            t.press(20, 10)
            self.until(lambda: self.at() == "grid 1 0" and t.screen().count("fake omp at work") == 1, "the lead's tile, enlarged")
            t.click("All agents")
            self.until(lambda: self.at() == "grid 0 4" and t.screen().count("fake omp at work") == 4, "every tile")
        t.press(120, 30)
        self.until(lambda: self.at() == "grid 1 3", "the keeper's tile, enlarged")
        t.type("hello keeper", "Enter")
        self.until(lambda: "hello keeper" in self.e.read(self.e.tmp, "typed"), "the keeper's input")
        t.click(" coder1 ")  # the button in the second row
        self.until(lambda: self.at() == "grid 1 1", "coder1's tile instead")
        t.click(" coder1 ")
        time.sleep(0.7)
        self.assertEqual(self.at(), "grid 1 1")
        # The other buttons.
        t.click("? Help")
        self.until(lambda: self.at() == "overview 0 0" and "press any key" in t.screen(), "the help")
        t.type("x")
        t.click("Grid")
        self.until(lambda: self.at().startswith("grid"), "the grid")
        t.click("Overview")
        self.until(lambda: self.at() == "overview 0 0" and "fake omp" not in t.screen() and " keeper " not in t.screen().split("\n")[1], "the overview")
        server = self.v("display", "-p", "#{pid}")
        t.click("Close view")
        self.until(t.ended, "the end of the terminal's program")
        # Opened again it is the same view.
        t = self.open()
        self.until(lambda: "select" in t.screen(), "the overview")
        self.assertEqual((self.v("display", "-p", "#{pid}"), len(self.updaters()), self.windows()), (server, 1, ["overview", "grid"]))

    def test_what_is_typed_goes_to_the_tile_that_is_enlarged(self):
        """Also after a look at another window, in which the titles of the other tiles have changed."""
        t = self.grid()
        t.press(20, 10)
        self.until(lambda: self.at() == "grid 1 0", "the lead's tile, enlarged")
        flags = []
        for n, (what, leave, back) in enumerate((
                ("by its key", lambda: t.type("C-a", "o"), lambda: t.type("C-a", "g")),
                ("by its button", lambda: t.click("Overview"), lambda: t.click("Grid")))):
            with self.subTest(what):
                leave()
                self.until(lambda: self.at() == "overview 0 0", "the overview")
                flags.append(self.blocked(("coder2", "keeper")[n]))
                self.until(lambda: f"{n + 1} BLOCKED" in t.screen(), "the new state in the overview")
                time.sleep(4)  # more than a round of the updater
                back()
                self.until(lambda: self.at().startswith("grid 1"), "the grid")
                t.type(f"for the lead {n}", "Enter")
                self.until(lambda: self.who_got(f"for the lead {n}"), "somebody who got it")
                self.assertEqual((self.who_got(f"for the lead {n}"), self.at()), (["lead"], "grid 1 0"))
        # What was not said to the tiles behind the overview is said now.
        self.until(lambda: self.v("list-panes", "-t", "view:grid", "-F", "#{pane_title}").count("BLOCKED") == 2, "the new titles")
        # A command that the updater sent just before the grid was left.
        for n, (leave, back) in enumerate((("o", "g"), ("o", None))):
            t.type("C-a", leave)
            self.until(lambda: self.at() == "overview 0 0", "the overview")
            self.v("select-pane", "-t", "view:grid.2", "-T", "coder2  late")
            self.assertEqual(self.v("display", "-p", "-t", "view:grid", "#{pane_index}"), "2")
            t.type("C-a", back) if back else t.click("Grid")
            self.until(lambda: self.at() == "grid 1 0", "the lead's tile again")
            t.type(f"too late {n}", "Enter")
            self.until(lambda: self.who_got(f"too late {n}"), "somebody who got it")
            self.assertEqual(self.who_got(f"too late {n}"), ["lead"])
        for flag in flags:
            os.remove(flag)

    def test_a_command_for_a_tile_does_nothing_behind_another_window(self):
        """psmux looks itself: the updater's own look can be too old."""
        self.grid()
        for pid in self.updaters():  # it says things too
            windows.tell_to_end(pid)
        self.until(lambda: not self.updaters(), "the updater's end")
        data = unittest.mock.patch.dict(os.environ, PSMUX_DATA_DIR=f"{self.e.tmp}/t")
        data.start()
        self.addCleanup(data.stop)
        view = state.Control(self.V)
        self.addCleanup(view.close)
        for window, title in ("grid", 'coder2  a "b" \\ c; d'), ("overview", "coder2  behind"):
            self.v("select-window", "-t", f"view:{window}")
            self.until(lambda: self.at().startswith(window), window)
            for command in windows.tile_says("view:grid.2", "coder2", title[8:], ""):
                self.assertIsNotNone(view.cmd(*command))
            time.sleep(1)
            self.assertEqual(self.v("display", "-p", "-t", "view:grid", "#{pane_index}"), "4")
            self.assertEqual("behind" in self.v("list-panes", "-t", "view:grid", "-F", "#{pane_title}"), False)
            if window == "grid":
                self.assertIn(title, self.v("list-panes", "-t", "view:grid", "-F", "#{pane_title}"))

    def test_the_end_of_a_window_leads_to_the_overview(self):
        """And what is typed at once to no agent, whichever windows there are. tmux goes back to the window before, which mostly is the overview."""
        t = self.grid()
        t.press(20, 10)
        self.until(lambda: self.at() == "grid 1 0", "the lead's tile, enlarged")
        overview = lambda: self.at() == "overview 0 0" and t.screen().split("\n")[1].startswith("app ")

        def go(window, *keys):
            t.type("C-a", "o")
            self.until(overview, "the overview")
            t.type("k", "k", "k", *"j" * self.names.index(window.removeprefix("logs-")), *keys)
            self.until(lambda: self.at().startswith(window + " ") and ("--- session ---" if window.startswith("logs-") else "fake omp at work") in t.screen(), window)

        def end(key):
            t.mux("send-keys", "-t", t.name, key, "7", "7", "7", "7")
            self.until(overview, "the overview")
            time.sleep(1)
            self.assertEqual((self.at(), self.who_got("7777")), ("overview 0 0", []))
        go("keeper", "Enter")
        go("logs-coder1", "l")
        end("C-c")
        # The older one of two logs, and an agent's own window, with others behind them.
        go("logs-coder1", "l")
        go("logs-coder2", "l")
        go("logs-coder1", "l")
        end("C-c")
        go("coder1", "Enter")
        for pid in self.mirror_of("coder1"):
            if self.v("list-panes", "-t", "view:coder1", "-F", "#{pane_pid}") == str(pid):
                self.e.sh("taskkill", "/F", "/PID", str(pid))
        self.until(overview, "the overview")
        # Left as an agent's session is left elsewhere, it is there again.
        go("keeper", "Enter")
        t.type("C-b", "d")
        time.sleep(1)
        self.until(lambda: self.at() == "keeper 0 0" and "fake omp at work" in t.screen(), "the keeper's session again")
        for window in "keeper", "grid":
            if window == "grid":
                t.type("C-a", "g")
                self.until(lambda: self.at() == "grid 1 0" and self.v("show", "-gv", "status") == "2", "the grid")
                t.click("All agents")
            self.until(lambda: self.at().startswith(window + " 0"), window)
            t.type("C-a", "&")
            self.until(lambda: "kill-window" in t.screen(), "psmux' question")
            t.type("y")
            self.until(overview, "the overview")
            time.sleep(1)  # as in test_the_wheel
            t.click(" coder2 ")
            self.until(lambda: "> coder2" in t.screen(), "the agent that was clicked")
        self.assertCountEqual(self.windows(), ["overview", "logs-coder2"])

    def test_the_wheel(self):
        t = self.grid()
        turn = lambda up: t.mux("send-keys", "-t", t.name, "-l", f"\x1b[<{64 if up else 65};120;10M")
        for n, up in enumerate((True, False)):
            turn(up)
            time.sleep(0.5)
            t.type(f"after the wheel {n}", "Enter")
            time.sleep(1)
            self.assertEqual((self.at(), self.who_got(f"after the wheel {n}")), ("grid 0 4", []))
        turn(True)
        t.press(120, 10)
        self.until(lambda: self.at() == "grid 1 1", "coder1's tile, enlarged")
        for _ in range(3):
            turn(True)
        time.sleep(1)
        self.assertEqual(self.agent("coder1", "display", "-p", "#{pane_in_mode}").strip(), "0")
        # As auto-omp.ps1's Send-Line does it.
        self.agent("coder1", "send-keys", "-l", "the watchdog's line")
        self.agent("coder1", "send-keys", "Enter")
        self.until(lambda: "the watchdog's line" in self.e.read(self.e.tmp, "typed"), "the watchdog's line")
        # The overview still takes clicks.
        t.type("C-a", "o")
        self.until(lambda: "> lead" in t.screen(), "the overview")
        time.sleep(1)  # PDCurses can lose a click in the moment in which the overview gets its new size
        t.click(" keeper ")
        self.until(lambda: "> keeper" in t.screen(), "the agent that was clicked")

    def test_a_tile_that_is_gone_comes_back(self):
        t = self.grid()
        t.press(120, 10)
        self.until(lambda: self.at() == "grid 1 1", "coder1's tile, enlarged")
        t.type("C-a", "x")
        self.until(lambda: "kill-pane" in t.screen(), "psmux' question")
        t.type("y", *["typed blindly "] * 12, "Enter")  # for as long as the page is built
        self.until(lambda: self.at() == "grid 0 4" and self.tiles() == self.names and t.screen().count("fake omp at work") == 4, "the whole page")
        self.assertEqual(self.who_got("typed blindly"), [])
        for pid in self.mirror_of("coder1"):  # its Python
            self.e.sh("taskkill", "/F", "/PID", str(pid))
        self.until(lambda: len(self.tiles()) == 3, "the tile's end", 5)
        self.until(lambda: self.at() == "grid 0 4" and self.tiles() == self.names and t.screen().count("fake omp at work") == 4, "the whole page again")
        t.click(" coder1 ")
        self.until(lambda: self.at() == "grid 1 1", "coder1's tile")
        t.type("for coder1", "Enter")
        self.until(lambda: self.who_got("for coder1"), "somebody who got it")
        self.assertEqual(self.who_got("for coder1"), ["coder1"])
        # The line below the tiles can be closed as well.
        t.click("All agents")
        self.until(lambda: self.at() == "grid 0 4", "every tile")
        t.type("C-a", "x")
        self.until(lambda: "kill-pane" in t.screen(), "psmux' question")
        t.type("y", *["typed blindly "] * 12, "Enter")
        self.until(lambda: self.at() == "grid 0 4" and HINT in t.screen() and self.tiles() == self.names, "the whole page with its line")
        self.assertEqual(self.who_got("typed blindly"), [])

    def test_a_view_that_was_cut_off_while_it_was_built_is_built_anew(self):
        t = self.open()
        self.e.until(lambda: self.v("show", "-gqv", "@agents"), 20, "a part of the view", every=0.01)
        t.mux("kill-server")
        self.assertEqual(self.v("show", "-gqv", "@finished"), "")
        t, _ = self.overview()
        t.click("? Help")
        self.until(lambda: "press any key" in t.screen(), "the help")
        t.type("x")
        t.click("Close view")
        self.until(t.ended, "the end of the terminal's program")

    def test_two_at_once_with_none_there_before(self):
        both = [Terminal(self.e, 150, 40, self.e.T, "view", self.e.repo) for _ in range(2)]
        self.t = both[0]
        self.until(lambda: all("select" in t.screen() and "keeper" in t.screen() for t in both), "both terminals", 30)
        time.sleep(2)
        self.assertEqual(len(self.updaters()), 1)

    def test_the_updater_ends_when_another_program_has_the_port_of_a_view_that_was_killed(self):
        self.overview()
        port, server = int(self.e.read(f"{self.e.tmp}/t/{label(V)}__view.port")), self.v("display", "-p", "#{pid}")
        with socket.socket() as other:
            self.e.sh("taskkill", "/F", "/PID", server)

            def bound():
                with contextlib.suppress(OSError):
                    other.bind(("127.0.0.1", port))
                    return True
            self.e.until(bound, 10, "the port", every=0.01)
            other.listen(50)

            def answer():
                with contextlib.suppress(OSError):
                    while True:
                        with other.accept()[0] as c:
                            c.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            threading.Thread(target=answer, daemon=True).start()
            self.e.until(lambda: not self.updaters(), 30, "the updater's end")

    def test_pages(self):
        t = self.open("--grid", "2")
        self.until(lambda: self.at() == "grid 0 2" and self.tiles() == ["lead", "coder1"] and "1/2" in t.screen(), "the first page")
        t.click("▶")
        self.until(lambda: self.tiles() == ["coder2", "keeper"] and "2/2" in t.screen(), "the second page")
        t.click(" lead ")
        self.until(lambda: self.at() == "grid 1 0" and self.tiles() == ["lead", "coder1"], "the lead, from the other page")
        t.type("C-a", "g")
        t.click("All agents")
        self.until(lambda: self.at() == "grid 0 2", "the page")
        t.type("C-a", "n")
        self.until(lambda: self.tiles() == ["coder2", "keeper"], "the second page by its key")
        t.type("C-a", "+")
        self.until(lambda: self.tiles() == ["lead", "coder1", "coder2"], "three tiles, with the one that was first")
        t.type("C-a", "t")
        self.until(lambda: "Tiles per page (1-32)" in t.screen(), "the question")
        t.type("1", "Enter")
        self.until(lambda: len(self.tiles()) == 1, "one tile")
        t.click("+")
        self.until(lambda: len(self.tiles()) == 2, "two tiles")

    def test_the_overview_comes_back(self):
        t, _ = self.overview()
        first = self.v("list-panes", "-t", "view:overview", "-F", "#{pane_pid}")
        self.e.sh("taskkill", "/F", "/PID", first)
        self.until(lambda: self.v("list-panes", "-t", "view:overview", "-F", "#{pane_dead} #{pane_pid}") not in ("", f"1 {first}", f"0 {first}") and "select" in t.screen(),
                   "the overview's program again")
        self.v("kill-window", "-t", "view:overview")
        self.until(lambda: self.at() == "overview 0 0" and "select" in t.screen(), "the overview's window again")
        for pid in self.updaters():
            windows.tell_to_end(pid)
        self.until(lambda: not self.updaters(), "the updater's end", 5)
        t.type("q")
        self.until(t.ended, "the detach")
        again = [Terminal(self.e, 150, 40, self.e.T, "view", self.e.repo) for _ in range(2)]  # both find that there is none
        self.t = again[0]
        self.until(lambda: all("select" in t.screen() for t in again), "both terminals")
        time.sleep(12)
        self.assertEqual(len(self.updaters()), 1)

    def test_without_a_terminal_it_says_so_and_starts_nothing(self):
        e = self.e
        with open(os.devnull) as nothing:
            for stdin in subprocess.PIPE, nothing:
                for command in ["view", e.repo], ["attach", e.repo, "coder1"]:
                    with self.subTest(command=command, stdin=stdin):
                        r = subprocess.run([sys.executable, f"{e.scripts}/autoteam", *command], env=e.env, stdin=stdin, capture_output=True, text=True, timeout=30)
                        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: this shows a terminal, so it needs one: type it in a window, and send its output nowhere else\n"))
        self.assertNotEqual(e.tmux(self.V, "has-session", "-t", "view", check=False).returncode, 0)

    def test_the_updater_is_not_taken_for_a_terminal(self):
        """Else q sometimes ends the updater's connection, if both did something in the same second, and the view stays."""
        self.overview()
        clients = lambda: [line.split(" ") for line in self.v("list-clients", "-F", "#{client_control_mode} " + windows.TERMINAL).split("\n")]
        self.until(lambda: len(clients()) == 2, "the terminal and the updater")
        self.assertEqual(sorted((control, bool(terminal)) for control, terminal in clients()), [("0", True), ("1", False)])

    def test_it_says_if_it_was_not_tried_with_this_psmux_and_goes_on(self):
        e = self.e
        real, path = shutil.which("psmux"), e.env["PATH"]
        os.makedirs(f"{e.tmp}/other", exist_ok=True)
        shutil.copy(launcher(), f"{e.tmp}/other/psmux.exe")
        e.write("other/psmux.py", "import subprocess, sys\nif sys.argv[-1] == '-V': sys.exit(print('tmux 3.9.1\\npsmux 3.9.1 (0123456 2027-01-01)'))\n"
                                  f"sys.exit(subprocess.run([{real!r}, *sys.argv[1:]]).returncode)\n")
        line = "(the view was tried with psmux 3.4.0, and this is 3.9.1: if something is wrong with it, install that version)"
        for path, says in (f"{e.tmp}/other{os.pathsep}{path}", 1), (path, 0):
            with self.subTest(path):
                with unittest.mock.patch.dict(e.env, PATH=path):
                    self.t = t = Terminal(e, 180, 40, shutil.which("pwsh"), "-NoProfile", "-NoExit", "-Command", f"& '{sys.executable}' '{e.scripts}/autoteam' view '{e.repo}'")
                    self.until(lambda: "select" in t.screen() and "keeper" in t.screen(), "the overview", 40)
                t.type("q")
                self.until(lambda: re.search(r"PS [^\n]*>\s*\Z", t.screen()), "the prompt")
                self.assertEqual(t.screen().count(line), says, t.screen())
                self.v("kill-server")
                t.mux("kill-server")

    def test_nothing_is_left(self):
        # Its terminal is closed: the view stays, as on Linux, and what showed it there does not.
        t = self.open("--grid")
        self.until(lambda: t.screen().count("fake omp at work") == 4, "the grid")
        shown = self.processes("attach", "view")
        self.assertEqual(len(shown), 1)
        t.mux("kill-server")
        self.until(lambda: not any(p.runs() for p in shown), "the end of psmux' client")
        self.assertEqual(len(self.updaters()), 1)
        # Only the program is ended, and not its terminal.
        t = self.open()
        self.until(lambda: self.at().startswith("grid") and self.processes("attach", "view"), "the grid again")
        for p in self.processes("view", self.e.repo):
            windows.kernel.TerminateProcess(windows.kernel.OpenProcess(1, False, p), 1)
        self.until(lambda: not self.processes("attach", "view"), "the end of psmux' client")
        # The view's server is killed, and can say nothing to anybody.
        server = self.v("display", "-p", "#{pid}")
        self.e.sh("taskkill", "/F", "/PID", server)
        self.gone()
        # The team is stopped, which ends its view.
        self.overview()
        self.e.team("stop", self.e.repo)
        self.gone()
        self.assertNotEqual(self.e.tmux(V, "has-session", "-t", "view", check=False).returncode, 0)
        self.e.team("resume", self.e.repo)

    def test_an_agent_that_is_stopped_and_started(self):
        t = self.open("--grid")
        self.until(lambda: t.screen().count("fake omp at work") == 4, "the grid")
        self.e.team("cancel", self.e.repo, "coder2")
        self.until(lambda: "coder2 is not running" in t.screen() and "coder2  stopped" in t.screen(), "its tile without it", 20)
        self.e.team("retry", self.e.repo, "coder2")
        self.until(lambda: t.screen().count("fake omp at work") == 4, "its screen again", 30)

    def test_what_the_open_grid_costs(self):
        t = self.open("--grid")
        self.until(lambda: t.screen().count("fake omp at work") == 4, "the grid")
        time.sleep(5)

        def used():
            total = {}
            for pid, (_, name) in windows.processes().items():
                argv = windows.arguments(pid)
                what = "psmux, the view's" if label(V) in argv and "server" in argv else "the updater" if "__names" in argv else "the overview" if any("team-ui" in a for a in argv) else \
                    "mirrors" if any("mirror.py" in a for a in argv) or "attach" in argv and any(a.startswith("auto-omp-app") for a in argv) else None
                with windows.opened(pid, 0x1000) as h:
                    times = [windows.w.FILETIME() for _ in range(4)]
                    if what and h and windows.kernel.GetProcessTimes(h, *map(ctypes.byref, times)):
                        total[what] = total.get(what, 0) + sum(f.dwHighDateTime << 32 | f.dwLowDateTime for f in times[2:]) / 1e7
            return total
        before, at = used(), time.time()
        time.sleep(30)
        after, took = used(), time.time() - at
        print("\n[percent of one core, the open grid of 4: " + ", ".join(f"{k} {(after[k] - before[k]) / took * 100:.1f}" for k in sorted(before)) + "]")
        self.assertLess(sum(after.values()) - sum(before.values()), 0.6 * took)


class Twelve(ViewCase):
    ROSTER = TWELVE

    def test_a_grid_of_twelve(self):
        t = self.open("--grid", size=(200, 60))
        self.until(lambda: self.tiles() == self.names and t.screen().count("fake omp at work") == 12, "twelve live tiles", 40)
        sizes = [tuple(map(int, l.split())) for l in self.v("list-panes", "-t", "view:grid", "-F", "#{pane_width} #{pane_height}").split("\n")][:12]
        for n in 0, 1:
            self.assertLessEqual(max(s[n] for s in sizes) - min(s[n] for s in sizes), 3, sizes)
        t.size(100, 30)
        self.until(lambda: self.v("show", "-gv", "status") == "3", "two rows of buttons on a narrow terminal")
        t.click(" coder9 ")
        self.until(lambda: self.at() == "grid 1 9", "coder9's tile")
        t.click("All agents")
        self.until(lambda: self.at() == "grid 0 12", "every tile")
        t.type("C-a", "t")
        self.until(lambda: "Tiles per page" in t.screen(), "the question")
        t.type("5", "Enter")
        self.until(lambda: self.tiles() == self.names[5:10] and "2/3" in t.screen(), "five a page, with coder9's in front")
        t.click("▶")
        self.until(lambda: "3/3" in t.screen() and self.tiles() == self.names[10:], "the last page")
        t.click("▶")
        self.until(lambda: "1/3" in t.screen() and self.tiles() == self.names[:5], "the first page after the last")
        self.assertEqual(len(self.updaters()), 1)


class AnyName(ViewCase):
    """A repository whose name has signs in it that a shell, psmux' formats or its command lines read in their own way."""
    ROSTER, REPO, V = "coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n", "it's #{1} (x) & 100% $a;b", "auto-team-view-it_s___1___x____100___a_b"

    def test_the_view(self):
        t, _ = self.overview()
        self.assertIn(f" {self.REPO} ", t.screen().split("\n")[0])
        t.type("j", "l")
        self.until(lambda: self.at() == "logs-coder1 0 0" and "--- session ---" in t.screen(), "coder1's log")
        t.click("Overview")
        self.until(lambda: self.at() == "overview 0 0", "the overview")
        t.click("Grid")
        self.until(lambda: self.at() == "grid 0 3" and t.screen().count("fake omp at work") == 3, "the grid")
        t.click("−")
        self.until(lambda: "1/2" in t.screen() and len(self.tiles()) == 2, "two tiles a page")
        self.assertEqual(len(self.updaters()), 1)

    def test_with_a_python_whose_path_has_a_blank(self):
        self.with_a_python_whose_path_has_a_blank()


@unittest.skipUnless(os.name == "nt", "Windows only")
class WithoutCurses(unittest.TestCase):
    def test_view_says_what_to_install_and_starts_nothing(self):
        with Env() as e:
            e.git_repo([item(1, "core")])
            e.team("start", e.repo, "Build it", "@" + e.write("roster", LEAD + FOUR))
            e.write("curses.py", "raise ImportError\n")
            r = e.team("view", e.repo, check=False, PYTHONPATH=e.tmp)
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertRegex(r.stderr, r"^auto-team: the view needs the Python package windows-curses: run  .*python.* -m pip install windows-curses  and then this again\n$")
            self.assertNotEqual(e.tmux(V, "has-session", "-t", "view", check=False).returncode, 0)
            self.assertIn("lead", e.team("status", e.repo, PYTHONPATH=e.tmp).stdout)


if __name__ == "__main__":
    unittest.main()
