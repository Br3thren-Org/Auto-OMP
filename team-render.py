#!/usr/bin/env python3
"""Checks a built site's pages as a browser draws them (a team's @render command runs it at each landing).

  team-render.py check --site DIR[=NAME] [--site ...] [--widths 1440,390] [--schemes light,dark] [--out DIR]
      loads every .html file under each DIR at each width and colour scheme, and prints one line for each finding:
        <site> <page> <width> <scheme>: <check>: <what>: <where> "<first words>"
      exit status 0: no finding; 1: findings; 2: it could not run (stderr says why and what to do)

The checks:
  wider than the window    the page can be scrolled sideways; <where> is what reaches furthest past the right edge
  squeezed text            an element's own text of four words or more drawn on four lines or more with 1.25
                           words a line or fewer: a column about one word wide. Lines the author broke (<br>,
                           newlines that are kept) do not count towards the four, and tables are left out.

A site is named after its directory, or after the one above it when that is "dist" (sites/shop/dist is shop);
=NAME gives it another name. <where> is the element and up to two of its parents.
--out DIR keeps a picture of each page that has a finding: DIR/<site>--<page>--<width>--<scheme>.png
The browser is $AUTO_TEAM_CHROME, else chromium, chromium-browser, google-chrome, google-chrome-stable or chrome
on PATH, else the newest that Playwright keeps (npx playwright install chromium). The pages are served from
127.0.0.1, one is loaded at a time, and each has 15 seconds to load. Where a page sends the browser on to another,
that is not followed: the page is measured as it stood, or not at all if it left before it had loaded.
"""
import argparse
import base64
import functools
import glob
import http.server
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse

LOAD_S = 15             # seconds a page has to load and be measured
START_S = 30            # seconds the browser has to start and answer
SWEEP_S = 3             # seconds to see the last of an ended browser and its files
HEIGHT = 900            # px of window; the width is what is asked for
NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome")
SCHEMES = ("light", "dark")
FINDING = "{site} {page} {width} {scheme}: {check}: {what}: {where} \"{text}\""
GET_ONE = "Get one with `npx playwright install chromium`, or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>."
# No first-run page, update check or other request of the browser's own: nothing is asked for but the pages.
FLAGS = ("--headless", "--no-sandbox", "--hide-scrollbars", "--force-color-profile=srgb", "--remote-debugging-pipe",
         "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--disable-component-update")

# Runs in the page and returns its findings: [{check, what, where, text}].
CHECKS = r"""
(() => {
  const out = [], root = document.scrollingElement || document.documentElement, body = document.body, wide = root.clientWidth;
  const range = document.createRange();
  const words = (s) => s.split(/\s+/).filter(Boolean).length;
  const name = (el) => { let s = el.tagName.toLowerCase(); if (el.id) s += '#' + el.id; else if (el.classList.length) s += '.' + [...el.classList].slice(0, 2).join('.'); return s; };
  const where = (el) => { const p = []; for (let e = el; e && e !== body && p.length < 3; e = e.parentElement) p.unshift(name(e)); return p.join(' > ') || name(el); };
  // The first 45 characters, whole: a character that is two units of the string is not cut in half.
  const first = (el) => { const t = [...(el.innerText || '').replace(/[\s\u0000-\u001f\u007f]+/g, ' ').trim()]; return t.length > 45 ? t.slice(0, 45).join('') + '...' : t.join(''); };
  const texts = (el) => [...el.childNodes].filter((n) => n.nodeType === 3);

  // Wider than the window: the page can be scrolled sideways. A page whose window cuts off what sticks out
  // cannot be (the window takes overflow from html, or from body when html says nothing). What a parent cuts
  // off or scrolls, and what is fixed to the window, does not widen the page however far right it is. Text can
  // reach past the box it is in, so each element's own text counts.
  const over = root.scrollWidth - wide;
  let view = getComputedStyle(document.documentElement);
  if (view.overflowX === 'visible' && view.overflowY === 'visible') view = getComputedStyle(body);
  if (over > 1 && !/hidden|clip/.test(view.overflowX)) {
    const widens = (el) => {
      for (let e = el; e && e !== body; e = e.parentElement) {
        const cs = getComputedStyle(e);
        if (cs.position === 'fixed' || (e !== el && cs.overflowX !== 'visible')) return false;
      }
      return true;
    };
    let worst = body, reach = wide + 1;
    for (const el of body.querySelectorAll('*')) {
      let right = el.getBoundingClientRect().right;
      for (const n of texts(el)) { range.selectNodeContents(n); right = Math.max(right, range.getBoundingClientRect().right); }
      if (right >= reach && widens(el)) { worst = el; reach = right; }   // of two that reach as far, the inner one
    }
    out.push({check: 'wider than the window', what: 'the page is ' + over + ' px wider than the window', where: where(worst), text: worst === body ? '' : first(worst)});
  }

  // Squeezed text. The lines are those of the text itself, not of the element's box: a box 0 px wide with its
  // words spilling out one a line is the case this exists for. Two pieces of text are on one line when they
  // share more than half the height of the smaller, so a word in another typeface or a large figure with a
  // small label beside it is not a line of its own.
  const lines = (rects) => {
    let n = 0, top = 0, bottom = -Infinity;
    for (const r of rects.sort((a, b) => a.top - b.top)) {
      if (Math.min(r.bottom, bottom) - r.top > Math.min(r.height, bottom - top) / 2) bottom = Math.max(bottom, r.bottom);
      else { n++; top = r.top; bottom = r.bottom; }
    }
    return n;
  };
  for (const el of body.querySelectorAll('*')) {
    let own = 0;
    for (const n of texts(el)) own += words(n.textContent);
    if (own < 4 || el.closest('table, svg, script, style, noscript')) continue;
    const style = getComputedStyle(el);
    if (style.visibility !== 'visible') continue;
    let rects = [];
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) { range.selectNodeContents(n); for (const r of range.getClientRects()) if (r.width > 0 && r.height > 0) rects.push(r); }
    // Lines the author broke are no sign of a narrow column: only those the browser wrapped count towards the four.
    const kept = /^(pre|pre-wrap|pre-line|break-spaces|preserve|preserve-breaks)( |$)/.test(style.whiteSpace);
    const forced = el.querySelectorAll('br').length + (kept ? (el.textContent.trim().match(/\n/g) || []).length : 0);
    const count = words(el.innerText || '');
    const squeezed = (n) => n - forced >= 4 && count / n <= 1.25;
    if (!squeezed(lines(rects))) continue;
    // It is only now worth finding what of it can be seen: not what is cut off by the element or a parent,
    // lies off the page to the left or above, or is under something fully transparent.
    let left = -scrollX, top = -scrollY, right = Infinity, bottom = Infinity, seen = true;
    for (let e = el; e && e !== body && seen; e = e.parentElement) {
      const cs = getComputedStyle(e), box = e.getBoundingClientRect();
      if (+cs.opacity === 0) seen = false;
      if (cs.overflowX !== 'visible') { left = Math.max(left, box.left); right = Math.min(right, box.right); }
      if (cs.overflowY !== 'visible') { top = Math.max(top, box.top); bottom = Math.min(bottom, box.bottom); }
    }
    rects = rects.filter((r) => Math.min(r.right, right) > Math.max(r.left, left) && Math.min(r.bottom, bottom) > Math.max(r.top, top));
    const n = lines(rects);
    if (seen && squeezed(n)) out.push({check: 'squeezed text', what: count + ' words on ' + n + ' lines in a column ' + Math.round(el.getBoundingClientRect().width) + ' px wide', where: where(el), text: first(el)});
  }
  return out;
})()
"""


class CannotRun(Exception):
    """The check could not run. Its text says why and what to do; main() prints it and ends with status 2."""


class Late(Exception):
    """The browser did not answer before the deadline."""


def find_browser():
    """The Chromium or Chrome to use, or None: $AUTO_TEAM_CHROME as it is (there or not, so that the error can
    name it), else the first of NAMES on PATH, else the newest that Playwright keeps."""
    path = os.environ.get("AUTO_TEAM_CHROME")
    if path:
        return path
    for name in NAMES:
        path = shutil.which(name)
        if path:
            return path
    kept = os.path.expanduser("~/.cache/ms-playwright/chromium*/*/")
    found = [p for p in glob.glob(kept + "chrome-headless-shell") + glob.glob(kept + "chrome") if os.access(p, os.X_OK)]
    # .../chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell: the number is the build.
    build = lambda p: int((re.search(r"-(\d+)$", p.split(os.sep)[-3]) or [0, 0])[1])
    return max(found, key=lambda p: (build(p), p.endswith("shell")), default=None)


class Browser:
    """A headless browser driven over its debugging pipe: it reads commands on its fd 3 and writes answers and
    events on its fd 4, each a JSON object ended by a NUL byte. One tab is open at a time. Every wait has a
    deadline, and whatever goes wrong is a CannotRun, after which only close() is of use. It must be closed
    (it is a context manager): the browser is a process group of its own and does not end with this one.
    All it writes goes into a temporary directory that close() removes: its profile, and what a full Chrome
    would keep in the home directory (crash reports under ~/.config, certificates under ~/.local/share)."""

    def __init__(self, path):
        self.path, self.dir, self.proc, self.fds = path, None, None, ()
        self.n, self.buf, self.scanned, self.loaded, self.product = 0, bytearray(), 0, set(), ""
        self.tab, self.asked, self.away = None, False, False
        try:
            self.dir = tempfile.mkdtemp(prefix="team-render-")
            self.mark = f"={self.dir}/".encode()  # in the command line of everything the browser starts
            self.said = os.path.join(self.dir, "said")
            # The user's fonts and font settings are looked for in the same two places, and decide how text is
            # drawn: those are linked into the browser's own.
            own = {}
            for home, usual, fonts in (("XDG_CONFIG_HOME", "~/.config", "fontconfig"), ("XDG_DATA_HOME", "~/.local/share", "fonts")):
                own[home] = os.path.join(self.dir, home)
                os.mkdir(own[home])
                users = os.path.join(os.environ.get(home) or os.path.expanduser(usual), fonts)
                if os.path.isdir(users):
                    os.symlink(users, os.path.join(own[home], fonts))
            r1, self.w = os.pipe()
            self.fds = (r1, self.w)
            self.r, w2 = os.pipe()
            self.fds = (r1, self.w, self.r, w2)
            with open(self.said, "wb") as said:
                self.proc = subprocess.Popen(
                    ["bash", "-c", 'exec "$0" "$@" 3<&%d 4>&%d' % (r1, w2), path, *FLAGS, "--user-data-dir=" + os.path.join(self.dir, "profile"), "about:blank"],
                    pass_fds=(r1, w2), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said, start_new_session=True,
                    env={**os.environ, **own})
            os.close(r1)
            os.close(w2)
            self.fds = (self.w, self.r)
            self.until = time.monotonic() + START_S
            self.product = self._call("Browser.getVersion")["product"]
        except Late:
            self.close()
            raise CannotRun(f"the browser {path} did not answer in {START_S:g} seconds of starting. Run the check again; "
                            f"if it does the same, use another browser. {GET_ONE}") from None
        except OSError as e:
            self.close()
            raise CannotRun(f"the browser {path} could not be started ({e.strerror or e}{': ' + str(e.filename) if e.filename else ''}). It needs bash on PATH and a "
                            "temporary directory with room in it that can be written to (TMPDIR). See to that and run the check again.") from None
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        """Ends the browser and all it started, and removes all it wrote. Calling it again does nothing."""
        group = self.proc and self.proc.pid
        if group:
            os.killpg(group, signal.SIGKILL)  # not reaped before this, so the group is still its own
            self.proc.wait()
        for fd in self.fds:
            os.close(fd)
        end = time.monotonic() + SWEEP_S
        while self.dir and not self._sweep(group) and time.monotonic() < end:
            time.sleep(0.01)
        self.proc, self.fds, self.dir = None, (), None

    def _sweep(self, group):
        """True once nothing of the browser is there: none of its process group, which takes a moment to end
        after it is killed; nothing it left outside the group, which is ended here (a full Chrome's crash reporter
        puts itself in a session of its own); and not its temporary directory, into which what is ending may
        still write, so that one pass may not do."""
        left = False
        try:
            if group:
                os.killpg(group, 0)  # only asks: the number may be another's once the group is empty
                left = True
        except OSError:
            pass
        for cmdline in glob.glob("/proc/[0-9]*/cmdline"):
            try:
                with open(cmdline, "rb") as f:
                    if self.mark in f.read():
                        left = True
                        os.kill(int(cmdline.split("/")[2]), signal.SIGKILL)
            except OSError:
                pass  # it ended meanwhile
        shutil.rmtree(self.dir, ignore_errors=True)
        return not left and not os.path.exists(self.dir)

    def version(self):
        """What the browser calls itself, as in "HeadlessChrome/131.0.6778.33"."""
        return self.product

    def measure(self, url, width, scheme):
        """What the checks find on the page at url, drawn width px wide in the light or dark scheme:
        [{"check", "what", "where", "text"}]. Nothing for a page that went elsewhere before it had loaded."""
        return self._page(url, width, scheme, lambda session, drawn: self._eval(CHECKS, session) if drawn else [])

    def shot(self, url, width, scheme):
        """A PNG of the whole page at url, drawn width px wide in the light or dark scheme."""
        return self._page(url, width, scheme, self._shot)

    def _shot(self, session, drawn=True):
        size = self._call("Page.getLayoutMetrics", {}, session)["cssContentSize"]
        clip = {"x": 0, "y": 0, "width": size["width"], "height": size["height"], "scale": 1}
        return base64.b64decode(self._call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True, "clip": clip}, session)["data"])

    def _page(self, url, width, scheme, look):
        """Loads url in a tab of its own and returns look(session, True) once the page and its fonts are there,
        or look(session, False) if the page went elsewhere before it had loaded: there is then no saying how
        much of it there is."""
        self.until, step = time.monotonic() + LOAD_S, "opening a tab"
        self.loaded.clear()
        try:
            self.tab, self.asked, self.away = self._call("Target.createTarget", {"url": "about:blank"})["targetId"], False, False
            s = self._call("Target.attachToTarget", {"targetId": self.tab, "flatten": True})["sessionId"]
            self._call("Emulation.setDeviceMetricsOverride", {"width": width, "height": HEIGHT, "deviceScaleFactor": 1, "mobile": False}, s)
            self._call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": scheme}]}, s)
            self._call("Page.enable", {}, s)
            self._call("Page.setLifecycleEventsEnabled", {"enabled": True}, s)
            self._call("Fetch.enable", {"patterns": [{"urlPattern": "*", "resourceType": "Document"}]}, s)  # see _read
            step = "waiting for the page and all it asks for"
            went = self._call("Page.navigate", {"url": url}, s)
            if went.get("errorText"):
                raise CannotRun(f"the page could not be loaded ({went['errorText']}). Nothing after it was checked. Run the check again.")
            # The tab's first, empty page has a load of its own: the one waited for is this page's.
            while went.get("loaderId") not in self.loaded and not self.away:
                self._read()
            drawn = went.get("loaderId") in self.loaded
            if drawn:
                step = "waiting for its fonts"
                self._eval("document.fonts.ready.then(() => 1)", s)
            step = "looking at it"
            seen = look(s, drawn)
            step = "closing its tab"
            self._call("Target.closeTarget", {"targetId": self.tab})
            return seen
        except Late:
            raise CannotRun(f"the page did not finish loading in {LOAD_S:g} seconds (time ran out {step}). Nothing after it was checked. "
                            "Look on that page for a request that is never answered or a script that never ends, then run the check again.") from None

    def _eval(self, js, session):
        """What js comes to in the page, waited for if it is a promise."""
        r = self._call("Runtime.evaluate", {"expression": js, "awaitPromise": True, "returnByValue": True}, session)
        if "exceptionDetails" in r:
            why = r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"].get("text", "")
            raise CannotRun(f"the page could not be measured: the measuring script stopped with {why.splitlines()[0] if why else 'an error'!r}. "
                            "Look at what the page's own scripts change of the browser's objects (Range, getComputedStyle, document.fonts), then run the check again.")
        return r["result"].get("value")

    def _send(self, method, params, session=None):
        """Sends one command and returns its number. _call reads its answer; without it the answer is passed over."""
        self.n += 1
        message = {"id": self.n, "method": method, "params": params}
        if session:
            message["sessionId"] = session
        try:
            os.write(self.w, json.dumps(message).encode() + b"\0")
        except OSError:
            raise self._ended() from None
        return self.n

    def _call(self, method, params=None, session=None):
        """Sends one command and returns its result."""
        n = self._send(method, params or {}, session)
        while True:
            answer = self._read()
            if answer.get("id") == n:
                if "error" in answer:
                    raise CannotRun(f"the browser {self.product} would not do {method} ({answer['error'].get('message')}). "
                                    f"It may be too old for this check: use another. {GET_ONE}")
                return answer["result"]

    def _read(self):
        """The browser's next message. Late past the deadline. What a page does that would hold it up or take it
        elsewhere is dealt with here, whatever is being waited for."""
        while True:
            end = self.buf.find(b"\0", self.scanned)
            if end >= 0:
                break
            self.scanned = len(self.buf)
            left = self.until - time.monotonic()
            if left <= 0 or not select.select([self.r], [], [], left)[0]:
                raise Late()
            data = os.read(self.r, 1 << 20)
            if not data:
                raise self._ended()
            self.buf += data
        message = json.loads(self.buf[:end])
        del self.buf[:end + 1]
        self.scanned = 0
        event, params, session = message.get("method"), message.get("params"), message.get("sessionId")
        if event == "Page.lifecycleEvent" and params["name"] == "load":
            self.loaded.add(params["loaderId"])
        elif event == "Page.javascriptDialogOpening":
            # alert(), confirm() and prompt() stop the page until they are answered.
            self._send("Page.handleJavaScriptDialog", {"accept": True}, session)
        elif event == "Fetch.requestPaused":
            # Every document asked for stops here. The page asked for, what a server redirects it to and what its
            # frames hold go on. Where the page would go next does not (a redirect page, a script that sets
            # location): it is the page asked for that is looked at, and it must not leave while it is.
            go = params["frameId"] != self.tab or not self.asked or "redirectedRequestId" in params
            self.asked, self.away = self.asked or params["frameId"] == self.tab, self.away or not go
            self._send(*(("Fetch.continueRequest", {"requestId": params["requestId"]}) if go else
                         ("Fetch.failRequest", {"requestId": params["requestId"], "errorReason": "Aborted"})), session)
        return message

    def _ended(self):
        """The CannotRun for a browser that has closed its pipe, with the last thing it wrote."""
        with open(self.said, errors="replace") as f:
            said = [l.strip() for l in f if l.strip()][-1:]
        said = f" Its last words: {said[0][:300]}" if said else ""
        if not self.product:
            return CannotRun(f"the browser {self.path} ended as it started.{said} Run `{self.path} --version` to see whether it runs here, or use another. {GET_ONE}")
        return CannotRun(f"the browser ended before it answered ({self.path}).{said} Nothing after this was checked. "
                         "Run the check again; if it ends on the same page again, look at what that page does.")


class Quiet(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # a browser that hangs up in the middle of an answer is no news


class Files(http.server.SimpleHTTPRequestHandler):
    """A site's files, without a word in the log; what is not there gets the site's own 404.html if it has one."""

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        own = os.path.join(self.directory, "404.html")
        if code != 404 or not os.path.isfile(own):
            return super().send_error(code, message, explain)
        with open(own, "rb") as f:
            body = f.read()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def serve(site_dir):
    """Serves site_dir on a port of its own on this machine only: (its address, the server to shut down)."""
    try:
        server = Quiet(("127.0.0.1", 0), functools.partial(Files, directory=site_dir))
    except OSError as e:
        raise CannotRun(f"{site_dir} could not be served to the browser: no port could be opened on 127.0.0.1 ({e.strerror or e}). "
                        "See what on this machine keeps a program from listening there, then run the check again.") from None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", server


def pages(site_dir):
    """Every .html file under site_dir as a browser asks for it, sorted: an index.html is its directory (/,
    /capabilities/), any other its path (/404.html)."""
    found = []
    for at, _, files in os.walk(site_dir):
        rel = os.path.relpath(at, site_dir).replace(os.sep, "/")
        base = "/" if rel == "." else f"/{rel}/"
        found += [base if f == "index.html" else base + f for f in files if f.endswith(".html")]
    return sorted(urllib.parse.quote(p) for p in found)


def label(site_dir):
    """A site's name: its directory's, or the one above when that is "dist" (sites/recreation/dist is recreation)."""
    above, name = os.path.split(os.path.abspath(site_dir))
    return os.path.basename(above) if name == "dist" else name


def slug(page):
    """A page in a file name: / is index, /capabilities/ is capabilities, /a/b.html is a-b."""
    return re.sub(r"\.html$", "", page).strip("/").replace("/", "-") or "index"


def line(site, page, width, scheme, check, what, where, text):
    """One finding as it is printed; without text there are no quotes."""
    full = FINDING.format(site=site, page=page, width=width, scheme=scheme, check=check, what=what, where=where, text=text)
    return full if text else full[:-3]


def say(text):
    """Prints a line at once, whatever a page put in it: what the output cannot hold is written as \\u...."""
    coding = sys.stdout.encoding or "utf-8"
    try:
        print(text.encode(coding, "backslashreplace").decode(coding), flush=True)
    except OSError as e:
        raise CannotRun(f"the findings could not be printed ({e.strerror or e}). Run the check again with its output going somewhere that takes it.") from None


def keep(out, name, data):
    """Writes a picture into the directory given by --out, which is made if it is not there."""
    try:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name), "wb") as f:
            f.write(data)
    except OSError as e:
        raise CannotRun(f"the picture {name} could not be written into {out} ({e.strerror}). Give --out a directory that can be written to.") from None


def site(arg):
    """--site DIR[=NAME] as (name, directory, its pages). CannotRun if there is nothing there to check."""
    d, name = (arg, "") if os.path.isdir(arg) or "=" not in arg else arg.rsplit("=", 1)
    built = "Build the site first, or give the directory its pages are built into."
    if not os.path.isdir(d):
        raise CannotRun(f"--site {d}: there is no such directory. {built}")
    name = name or label(d)
    if not re.fullmatch(r"[^\s/]+", name):
        raise CannotRun(f"--site {arg}: the name {name!r} would not fit a finding's line or a picture's file name. Give one without spaces or slashes: --site DIR=NAME.")
    found = pages(d)
    if not found:
        raise CannotRun(f"--site {d}: there is no .html file in it, so no page to check. {built}")
    return name, d, found


def widths(text):
    if not re.fullmatch(r"[1-9]\d{0,4}(,[1-9]\d{0,4})*", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not widths in px with commas between them, like 1440,390")
    return list(dict.fromkeys(int(w) for w in text.split(",")))


def schemes(text):
    if not text or set(text.split(",")) - set(SCHEMES):
        raise argparse.ArgumentTypeError(f"{text!r} is not light, dark or light,dark")
    return list(dict.fromkeys(text.split(",")))


class Arguments(argparse.ArgumentParser):
    """A command line that cannot be read ends the run with status 2, what is wrong with it and the usage."""

    def format_help(self):
        return __doc__

    def error(self, message):
        self.exit(2, f"team-render: {message}\n\n{__doc__}")


def check(args):
    """Checks every page of every site at every width and scheme, prints the findings: 1 if there was one, else 0."""
    sites = [site(a) for a in args.site]
    twice = sorted({name for name, _, _ in sites if [s[0] for s in sites].count(name) > 1})
    if twice:
        raise CannotRun(f"more than one site is named {twice[0]}, so their findings and pictures could not be told apart. Name each: --site DIR=NAME.")
    path = find_browser()
    if not path or not shutil.which(path):
        raise CannotRun((f"the browser {path} is not there or cannot be run" if path else "no Chromium or Chrome was found")
                        + f", so no page can be drawn. {GET_ONE}")
    found = 0
    with Browser(path) as browser:
        for name, d, paths in sites:
            base, server = serve(d)
            try:
                for page in paths:
                    for width in args.widths:
                        for scheme in args.schemes:
                            try:
                                findings = browser.measure(base + page, width, scheme)
                                for f in findings:  # printed before the picture is taken: if that fails they are not lost
                                    say(line(name, page, width, scheme, f["check"], f["what"], f["where"], f["text"]))
                                if findings and args.out:
                                    keep(args.out, f"{name}--{slug(page)}--{width}--{scheme}.png", browser.shot(base + page, width, scheme))
                            except CannotRun as e:
                                raise CannotRun(f"{name} {page} {width} {scheme}: {e}") from None
                            found += len(findings)
            finally:
                server.shutdown()
                server.server_close()
    return 1 if found else 0


def main(argv=None):
    """Runs the command line and returns the exit status."""
    p = Arguments(prog="team-render.py", allow_abbrev=False)
    p.add_argument("command", choices=["check"])
    p.add_argument("--site", action="append", required=True)
    p.add_argument("--widths", type=widths, default="1440,390")
    p.add_argument("--schemes", type=schemes, default="light,dark")
    p.add_argument("--out")
    args = p.parse_args(argv)
    try:
        return check(args)
    except CannotRun as e:
        print(f"team-render: {e}", file=sys.stderr)
    except Exception as e:  # a fault here must not read as a finding: Python's own status for it is 1
        here = [f.lineno for f in traceback.extract_tb(e.__traceback__) if os.path.basename(f.filename) == os.path.basename(__file__)]
        print(f"team-render: the check itself failed ({type(e).__name__}: {' '.join(str(e).split())}{f', team-render.py:{here[-1]}' if here else ''}); "
              "this is a fault in the check, not in the pages: run it again, and report it if it repeats", file=sys.stderr)
    return 2


def ended(signum, _):
    sys.exit(128 + signum)  # through every finally on the way, so the browser ends too


if __name__ == "__main__":
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        if signal.getsignal(s) != signal.SIG_IGN:  # one that whoever started this had it ignore stays ignored
            signal.signal(s, ended)
    sys.exit(main())
