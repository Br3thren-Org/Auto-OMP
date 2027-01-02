"""The live view: a tmux server of its own with the overview (team-ui.py), the grid and each agent's screen, what its keys
and buttons do (__ui), and the updater that keeps it current (__names). It speaks to tmux in tmux's own language."""
import importlib
import os
import posixpath
import re
import shutil
import time
from subprocess import DEVNULL as QUIET

from .board import drop
from .gitrepo import Stop
from .life import find_agent
from .roster import TEAM_HOME, agent_dir, recorded, run_name, safe
from .status import followed, known, state
from .system import (AT, FINISHED, HEARD, HINTS, OTHER_WINDOWS, OVERVIEW, PROGRAM, PYTHON, ROOT, SHOW_HELP, TERMINAL, TILE_TITLE, alone, area, arguments, asks, at_least, building,
                     cleaning_up, end_terminal, enter, finish_view, has, in_window, is_button, laid, lacks_curses, lock, mirror, needs_terminal, other_version, outlive_readers, processes, ready_for_grid, remembered, spot, start_behind,
                     tell_to_end, tiles_done, tiles_there, tmux)
from .texts import SELF, typed

grid = importlib.import_module("team-grid")
MOST = 32  # tiles on one page of the grid; the usage of view in cli.py says it too
UI = posixpath.join(ROOT, "team-ui.py")
BASE = "#[bg=colour236 fg=colour250]"
CLICKS = {"overview": "overview", "help": "help", "grid": "grid", "more": "size", "less": "size", "prev": "page", "next": "page", "close": "detach"}  # a button's action


def esc(text):
    """tmux expands # in the commands it runs, so a # in a path has to be doubled."""
    return text.replace("#", "##")


def view(repo, how="", per=""):
    if how == "--grid" and per and not (re.fullmatch("[0-9]{1,2}", per) and 1 <= int(per) <= MOST):
        raise Stop(f"--grid takes 1 to {MOST} tiles per page")
    repo, _, roster = known(repo)
    ids = " ".join(a.id for a in roster.agents)
    v = "auto-team-view-" + safe(os.path.basename(repo))
    there = lambda: tmux(v, "show", "-gqv", FINISHED, stderr=QUIET).stdout.rstrip("\n") == ids
    new = not there()
    if new and (missing := lacks_curses()):
        raise Stop(missing)
    needs_terminal()
    if other := other_version():
        print(other, flush=True)
    if new:
        with building(f"{TEAM_HOME}/{os.path.basename(repo)}/view.lock") as by_another:
            new = not (by_another and there())
            if new:
                end_terminal(v)
                # An updater from before (it may be an older version) would take the new view for its own.
                for pid in updaters(repo, v):
                    tell_to_end(pid)
                build(repo, v, ids)
                start_updater(repo, v)
    if not new and not updaters(repo, v):
        start_updater(repo, v)  # it keeps the overview alive as well as current, so a view without one is half a view
    if how == "--grid":
        ui(repo, v, *(["size", per] if per else ["grid"]))
    enter(v, "view")


def updaters(repo, v):
    """The processes that keep this view current. One of the version in bash is two: auto-team.sh, called the same, and
    team-state.py below it, which does the work, also once the first has gone."""
    def keeps(argv):
        return argv[-3:] == ["__names", repo, v] or argv[3:6] == ["watch", "--repo", repo] and argv[-4:-2] == ["--view", v]
    return [pid for pid in processes() if keeps(arguments(pid))]


def start_updater(repo, v):
    start_behind(v, [*PROGRAM, "__names", repo, v], lambda *args: tell(v, *args))


def tell(v, *args):
    """What the view can't be without: if tmux refuses it, which it says itself, that is the end. Returns what else it says."""
    r = tmux(v, *args)
    if r.returncode:
        raise SystemExit(1)
    return r.stdout.rstrip("\n")


def button(name, colour, text):
    return f"#[{area(name)}]#[bg={colour} fg=colour231] {text} #[norange]{BASE} "


def build(repo, v, ids):
    """The view's server, with everything but its updater."""
    snapshot = f"{TEAM_HOME}/{os.path.basename(repo)}/state.json"
    drop(snapshot)  # the updater writes the first snapshot: don't show an old one or take two
    overview = in_window([PYTHON, "-B", UI, snapshot, PROGRAM[-1], repo, v])
    size = shutil.get_terminal_size()
    # Its own server without the user's tmux.conf: the settings below can't touch other sessions, and theirs (base-index,
    # key bindings) can't break the view.
    tell(v, "-f", os.devnull, "new-session", "-d", "-s", "view", "-n", "overview", "-x", str(size.columns), "-y", str(size.lines), *overview)
    # The overview is the way back from every other window, so it must outlive its program. The window stays when the program
    # ends, and the updater starts the program again, or builds the window again from @overview if it was closed. (Not
    # tmux's pane-died hook: tmux 3.4 can miss that its child has ended until another one does.)
    tell(v, "set", "-g", OVERVIEW, "\t".join(overview), ";", "set", "-w", "-t", AT + "overview", "remain-on-exit", "on")
    us = [*PROGRAM, "__ui", repo, v]

    def ours(action):
        *run, what = asks(us, action)
        return f'{" ".join(run)} "{what}"'
    top = f"#[align=left]{BASE} {esc(os.path.basename(repo))}  " + "#{?#{==:#{window_name},overview},," + button("overview", "colour28", "◀ Overview") + "}"
    top += "#{?#{==:#{window_name},grid},#{?window_zoomed_flag," + button("grid", "colour28", "◀ All agents") + ",}," + button("grid", "colour25", "▦ Grid") + "}"
    tiles = (button("less", "colour25", "−") + "#{@grid_per} per page " + button("more", "colour25", "+")
             + "#{?#{==:#{@grid_pages},1}," + button("prev", "colour25", "◀") + "#{@grid_at} " + button("next", "colour25", "▶") + ",}")
    top += "#{?#{&&:#{==:#{window_name},grid},#{!=:#{window_zoomed_flag},1}}," + tiles + ",}" + button("help", "colour240", "? Help")
    top += "#{?" + at_least("#{client_width}", "#{?#{==:#{window_name},grid},220,170}") + ",#[fg=colour220]#{@rate}" + BASE + "  #[fg=colour213]#{@adv}" + BASE + ",}"
    top += "#[align=right]" + button("close", "colour88", "✕ Close view")
    # assume-paste-time 0: tmux takes keys that arrive within a millisecond of each other for a paste and skips their
    # bindings, and a slow connection delivers typed keys in such bursts. Ctrl-a then did nothing but leave the next key to
    # be read as a command.
    tell(v, "set", "-g", "prefix", "C-a", ";", "unbind", "C-b", ";", "bind", "C-a", "send-prefix", ";", "set", "-g", "mouse", "on",
         ";", "set", "-s", "escape-time", "10", ";", "set", "-g", "assume-paste-time", "0",
         ";", "set", "-g", "status", "on", ";", "set", "-g", "status-position", "top", ";", "set", "-g", "status-style", "bg=colour236 fg=colour250",
         ";", "set", "-g", "pane-border-format", TILE_TITLE,
         ";", "set", "-g", "pane-active-border-style", "fg=green", ";", "set", "-g", "allow-rename", "off",
         ";", "set", "-g", "automatic-rename", "off", ";", "set", "-g", "status-interval", "15", ";", "set", "-g", "status-format[0]", top,
         ";", "set", "-g", "@agents", ids, ";", "set", "-g", "@rate", "", ";", "set", "-g", "@adv", "", ";", *remembered(v, us))
    # Older tmux has no allow-set-title; a failed option would abort the chain above, so set it apart at whichever scope
    # (session, window or pane) this tmux knows the option at.
    for scope in "-g", "-gw", "-gp":
        if not tmux(v, "show-options", scope, "allow-set-title", stderr=QUIET).returncode:
            tell(v, "set", scope, "allow-set-title", "off")
            break
    # Ctrl-a then: o overview, g grid, ? help, + - t tiles per page, n p pages. d detaches (tmux's own). Going to a window
    # that is open is tmux's own work: starting us for it would hold the key up. Only a grid that isn't built yet needs us.
    tell(v, "bind", "o", "if", "-F", has("overview"), f"select-window -t {AT}overview", ours("overview"))
    tell(v, "bind", "?", "if", "-F", has("overview"), SHOW_HELP, ours("help"))
    tell(v, "bind", "g", "if", "-F", has("grid"), f"select-window -t {AT}grid", ours("grid"))
    for key, more in ("+", "more"), ("=", "more"), ("-", "less"):
        tell(v, "bind", key, *asks(us, f"size {more}"))
    tell(v, "bind", "t", "command-prompt", "-N", "-p", f"Tiles per page (1-{MOST}):", ours("size '%%'"))
    for key, to in ("n", "next"), ("p", "prev"):
        tell(v, "bind", key, "if", "-F", "#{==:#{window_name},grid}", ours(f"page {to}"), OTHER_WINDOWS.get(to) or ours(f"window {to}"))
    finish_view(v, us, lambda *args: tell(v, *args))


def names(repo, v):
    """The updater: keep the snapshot, the tiles' titles and the windows' names current while the view is there."""
    settings, roster = recorded(repo)
    team = followed(settings["REPO"], settings, roster)
    outlive_readers()  # if its tmux client ends, it attaches again
    # Told to end, it takes its own tmux client with it (watch): one that is left without its program hangs, and the view's server
    # then cannot end either.
    with cleaning_up(lambda: None), alone(f"{TEAM_HOME}/{os.path.basename(team.repo)}/updater.lock") as ours:
        ours and state.watch(team, v, f"{TEAM_HOME}/{os.path.basename(team.repo)}/state.json")


def ui(repo, v, act="", arg="", client=""):
    """What the view's keys and buttons do: <action> [agent | what was clicked | number] [client]."""
    settings, roster = recorded(repo)
    try:
        View(settings["REPO"], roster, v).do(act, arg, client)
    except Stop as e:
        if HEARD:  # tmux shows what its keys' programs say
            raise
        tmux(v, "display-message", "-d", "5000", str(e))


class View:
    """The grid shows `per` tiles on each of `pages` pages; tile t of page p is agent p * per + t."""

    def __init__(self, repo, roster, server):
        self.repo, self.roster, self.agents, self.server = repo, roster, roster.agents, server
        self.home = f"{TEAM_HOME}/{os.path.basename(repo)}"
        self.n = len(self.agents)
        self.most = min(self.n, MOST)
        at = self.ask("display", "-p", "#{?@grid_size,#{@grid_size},0} #{?@grid_page,#{@grid_page},0}").split()
        self.per, self.page = map(int, at or (0, 0))
        if not 1 <= self.per <= self.most:
            self.per = self.most
        self.count()

    def count(self):
        self.pages = (self.n + self.per - 1) // self.per
        self.page = min(self.page, self.pages - 1)

    def tell(self, *args):
        return tell(self.server, *args)

    def ask(self, *args):
        """What tmux says to something that may not be there."""
        return tmux(self.server, *args, stderr=QUIET).stdout.rstrip("\n")

    def went(self, window):
        """Go to a window. False if it isn't there."""
        return not tmux(self.server, "select-window", "-t", AT + window, stderr=QUIET).returncode

    def mirror(self, i, own=False):
        """The words that start a mirror: a program that attaches to one agent's own tmux server, and attaches again if that drops.
        An agent's screen has one size, and its grid tile decides it, until the agent's own window (own) is the one in front: the
        updater sees to that."""
        run = run_name(agent_dir(self.repo, self.agents[i].id))
        return mirror("auto-" + run, run, self.agents[i].name, own)

    def overview(self):
        """Go to the overview; if its window was closed, the updater is building it again."""
        for _ in range(25):
            if self.went("overview"):
                return
            time.sleep(0.2)
        raise Stop(f"the overview is gone and nothing has built it again: close this view (✕) and run '{SELF} view {typed(self.repo)}'")

    def show_page(self, page):
        """Go to that page, building its tiles if they aren't the ones on screen."""
        self.tell("set", "-g", "@grid_page", str(page))
        with lock(f"{self.home}/grid.lock"):
            # Keys pressed meanwhile have moved on: build only what is wanted now.
            self.per, self.page = map(int, self.tell("display", "-p", f"#{{?@grid_size,#{{@grid_size}},{self.per}}} #{{@grid_page}}").split())
            self.count()
            if self.ask(*tiles_there()) != f"{self.per}:{self.page}":
                self.tiles()
            else:
                self.tell("select-window", "-t", AT + "grid")
            self.fit()

    def tiles(self):
        first = self.page * self.per
        last = min(first + self.per, self.n)
        ready_for_grid(self.ask, self.tell, self.n)
        # Built on a big virtual screen so that every split fits, then given back to the client's size. Every tile in one call
        # to tmux: one call each cost a page of 20 about 0.4 s.
        new = self.tell("new-window", "-dP", "-F", "#{window_id}", "-t", "view:", "-n", "grid-next", *self.mirror(first))
        build = ["set", "-w", "-t", new, "pane-border-status", "top", ";", "set", "-w", "-t", new, "@tiles", f"{self.per}:{self.page}",
                 ";", "set", "-w", "-t", new, "@first", str(first), ";", "resize-window", "-t", new, "-x", "400", "-y", "120",
                 ";", "select-pane", "-t", new + ".0", "-T", self.agents[first].name]
        for i in range(first + 1, last):
            build += [";", "split-window", "-t", new, *self.mirror(i), ";", "select-pane", "-T", self.agents[i].name, ";", "select-layout", "-t", new, "tiled"]
        self.tell(*build, ";", *tiles_done(new, last - first), ";", "set", "-wu", "-t", new, "window-size", ";", "select-window", "-t", new)
        if tmux(self.server, "kill-window", "-t", AT + "grid", ";", "rename-window", "-t", new, "grid", stderr=QUIET).returncode:  # there was none
            self.tell("rename-window", "-t", new, "grid")

    def fit(self):
        """Lay the grid out for the terminal as it is now: the rows of agent buttons, then even tiles."""
        name, first, width = self.tell("display", "-p", "-t", "view:", "#{window_name} #{?@first,#{@first},0} #{window_width}").rsplit(" ", 2)
        if name != "grid":
            if self.tell("show", "-gv", "status") != "on":
                self.tell("set", "-g", "status", "on")
            return
        rows, row, used = [], "", 0
        for i, a in enumerate(self.agents):
            label = f" {a.name} "
            if used and used + len(label) + 1 > int(width) - 2:
                rows.append(row)
                row, used = "", 0
            zoomed = "#{&&:#{window_zoomed_flag},#{==:#{pane_index},%d}}" % (i - int(first))
            row += (f"#[{area(f'p{i}')}]#{{?{zoomed},#[bg=colour28 fg=colour231 bold],#[bg=#{{?#{{@st{i}}},#{{@st{i}}},colour240}} fg=colour231]}}"
                    f"{label}#[norange]{BASE} ")
            used += len(label) + 1
        rows.append(row)
        if len(rows) > 4:
            rows[3:] = ["more agents than fit here: #[" + area("overview") + "]#[bg=colour28 fg=colour231] open the overview #[norange]"]
        bar = [w for j, row in enumerate(rows, 1) for w in ("set", "-g", f"status-format[{j}]", f"#[align=left]{BASE} {row}", ";")]
        high = str(1 + len(rows))
        self.tell(*bar, "set", "-g", "status", high, ";", "set", "-g", "@grid_rows", high, ";", "set", "-g", "@grid_per", str(self.per),
                  ";", "set", "-g", "@grid_pages", str(int(self.pages > 1)), ";", "set", "-g", "@grid_at", f"{self.page + 1}/{self.pages}")
        wide, high, panes, zoomed = self.tell("display", "-p", "-t", AT + "grid", "#{window_width} #{window_height} #{window_panes} #{window_zoomed_flag}").split()
        # A new layout would shrink an enlarged tile again; the button that does that calls us after. tmux looks once more as
        # it lays the tiles out: one may have been enlarged since we looked.
        shape = grid.layout(int(wide), int(high), int(panes) - HINTS, HINTS) if zoomed == "0" else None
        if shape:
            tmux(self.server, "if", "-F", "-t", AT + "grid", "#{!=:#{window_zoomed_flag},1}", f"select-layout -t {AT}grid '{shape}'" + laid(wide, high))

    def window(self, name, agent, command):
        """Go to that window of an agent's, opening it if it isn't there."""
        if not self.went(name):
            self.tell("new-window", "-t", spot(name, agent), "-n", name, *command)

    def do(self, act, arg, client):
        if act == "click":
            if re.fullmatch("p[0-9]{1,3}", arg) and int(arg[1:]) < self.n:
                return self.enlarge(int(arg[1:]))
            if arg not in CLICKS:
                return
            if arg == "grid" and self.tell("display", "-p", "-t", "view:", "#{window_name}#{window_zoomed_flag}") == "grid1":
                self.tell("resize-pane", "-Z", "-t", AT + "grid")
                return self.fit()
            act = CLICKS[arg]
        if act == "overview":
            self.overview()
        elif act == "help":
            self.overview()
            self.tell("send-keys", "-t", AT + "overview", "?")
        elif act == "open":
            a = find_agent(self.roster, arg)
            i = self.agents.index(a)
            self.window(a.name, i, self.mirror(i, own=True))
        elif act == "logs":
            a = find_agent(self.roster, arg)
            self.window(f"logs-{a.name}", self.agents.index(a), in_window([*PROGRAM, "logs", self.repo, a.id, "--follow"]))
        elif act == "detach":
            client = client or self.latest_client()
            if client:
                self.tell("detach-client", "-t", client)
        elif act == "grid":
            if not self.went("grid"):
                self.show_page(0)
        elif act == "size":  # tiles per page: more, less or a number
            if arg not in ("more", "less") and not re.fullmatch("[0-9]{1,4}", arg):
                return
            want = {"more": self.per + 1, "less": self.per - 1}[arg] if arg in ("more", "less") else int(arg)
            self.per = max(1, min(want, self.most))
            self.tell("set", "-g", "@grid_size", str(self.per))
            # Stay on the page of the agent last paged or clicked to, however often the size changes.
            self.show_page(int(self.tell("show", "-gqv", "@grid_anchor") or 0) // self.per)
        elif act == "page":
            want = (self.page + (-1 if arg == "prev" else 1)) % self.pages
            self.tell("set", "-g", "@grid_anchor", str(want * self.per))
            self.show_page(want)
        elif act == "window" and arg in ("next", "prev"):
            self.neighbour(1 if arg == "next" else -1)
        elif act == "layout":
            self.fit()
        else:
            raise Stop(f"unknown view action '{act}'")

    def enlarge(self, i):
        """Show an agent's tile over the whole grid."""
        self.tell("set", "-g", "@grid_anchor", str(i))
        if i // self.per != self.page:
            self.show_page(i // self.per)
        tile = f"{AT}grid.{i % self.per}"
        self.tell("select-pane", "-t", tile)
        if self.tell("display", "-p", "-t", AT + "grid", "#{window_zoomed_flag}") != "1":
            self.tell("resize-pane", "-Z", "-t", tile)

    def neighbour(self, step):
        """Go to the window beside this one, where the buttons are windows too (system/windows.py) and not to be gone to."""
        rows = [l.split(" ", 2) for l in self.tell("list-windows", "-t", "view", "-F", "#{window_active} #{window_id} #{window_name}").split("\n")]
        real = sorted((row for row in rows if not is_button(row[2])), key=lambda row: int(row[1][1:]))  # as they were opened
        at = next((i for i, (active, *_) in enumerate(real) if active == "1"), 0)
        tmux(self.server, "select-window", "-t", real[(at + step) % len(real)][1], stderr=QUIET)  # by its id, as psmux finds no name with a blank

    def latest_client(self):
        """The terminal that was used last. The updater attaches too, without a terminal."""
        rows = [l.split(" ", 2) for l in self.tell("list-clients", "-F", "#{client_activity} " + TERMINAL + " #{client_name}").split("\n")]
        return max(((int(at), name) for at, tty, name in (r for r in rows if len(r) == 3) if tty), default=(0, ""))[1]
