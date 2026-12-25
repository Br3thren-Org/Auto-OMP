#!/usr/bin/env python3
"""Checks a built site's pages as a browser draws them (a team's @render command runs it at each landing).

  team-render.py check --site DIR[=NAME] [--site ...] [--widths 1440,390] [--schemes light,dark]
                       [--approved DIR] [--tolerance 0.5] [--out DIR]
      loads every .html file under each DIR at each width and colour scheme, and prints one line for each finding:
        <site> <page> <width> <scheme>: <check>: <what>: <where> "<first words>"
      exit status 0: no finding; 1: findings; 2: it could not run (stderr says why and what to do)

  team-render.py approve --site DIR[=NAME] --page /capabilities/ --approved DIR [--widths 1440,390] [--schemes light,dark]
  team-render.py approve --site DIR[=NAME] [--site ...] --all --approved DIR
      writes into DIR the picture of one page as it is drawn now, at each width and colour scheme, or with --all
      every picture DIR has of these sites again, and prints each file it wrote. Look at the pictures before they
      land: from then on `check --approved DIR` finds whatever differs from them.
      exit status 0: written; 2: it could not run (stderr says why and what to do). Nothing is written unless
      every picture asked for could be taken, and the files are printed once all of them are written.

  team-render.py browser
      starts the browser the other two would use, ends it, and prints its path and version
      exit status 0: it starts; 2: there is none, or it does not start (stderr says how to get one)

The checks:
  wider than the window    the page can be scrolled sideways; <where> is what reaches furthest past the right edge
  squeezed text            an element's own text of four words or more drawn on four lines or more with 1.25
                           words a line or fewer: a column about one word wide. Lines the author broke (<br>,
                           newlines that are kept) do not count towards the four, and tables are left out.
  differs from its approved picture
                           only for a page, width and scheme that has a picture in --approved: more than --tolerance
                           percent of the pixels differ from it, or the page is of another height or width, or it
                           now leaves for another page before it has loaded. <where> is the picture, under
                           --approved, and there are no first words.

A site is named after its directory, or after the one above it when that is "dist" (sites/shop/dist is shop);
=NAME gives it another name. <where> is the element and up to two of its parents.
--out DIR keeps a picture of each page that has a finding: DIR/<site>--<page>--<width>--<scheme>.png, and beside
it the approved picture it differs from: ...--approved.png
The approved pictures are DIR/<site>/<page>--<width>--<scheme>.png, and DIR/BROWSER names the browser that made
them. A picture is compared only with a page drawn by that same browser: after the browser has changed, check
cannot run until `approve --all` has made every picture again, and approve leaves no pictures of two browsers
together. Two pages of a site that would have one picture between them (/a/ and /a.html) can have none.
A page is measured, and its picture taken, with every image there: also those it puts off until they are scrolled
to. A picture is of the whole page as it comes to rest: animations and transitions are taken to their end (what
the page does when they end is waited for), those without an end are taken off, and the text cursor is not drawn.
The page is measured before that, as it loaded, so a picture kept by --out can lack what a finding on a page that
moves tells of. A page drawn more than 16384 px wide, 200000 px tall or 268435456 pixels in all can have no
approved picture.
The browser is $AUTO_TEAM_CHROME, else chromium, chromium-browser, google-chrome, google-chrome-stable or chrome
on PATH, else the newest that Playwright keeps (npx playwright install chromium). The pages are served from
127.0.0.1, one is loaded at a time, and each has 15 seconds to load. Where a page sends the browser on to another,
that is not followed: the page is measured as it stood, or not at all if it left before it had loaded.
"""
import argparse
import base64
import contextlib
import functools
import glob
import http.server
import itertools
import json
import os
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import xml.sax.saxutils
import zlib
from array import array

LOAD_S = 15             # seconds a page has to load and be measured
START_S = 30            # seconds the browser has to start and answer
SWEEP_S = 3             # seconds to see the last of an ended browser and its files
HEIGHT = 900            # px of window; the width is what is asked for
NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome")
SCHEMES = ("light", "dark")
WIDTHS = "1440,390"
PNG = b"\x89PNG\r\n\x1a\n"
WIDEST, TALLEST, MOST = 16384, 200000, 1 << 28  # px wide, px tall and pixels in all: no picture beyond these is read
PICTURE = re.compile(r"(.+)--([1-9]\d*)--(light|dark)\.png")  # an approved picture's file: the page, the width, the scheme
DIFFERS = "differs from its approved picture"
FINDING = "{site} {page} {width} {scheme}: {check}: {what}: {where} \"{text}\""
# No message has a backtick: agents pass these lines on in a shell command.
GET_ONE = "Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>."
# The browser's own font settings: the user's settings, and the user's fonts, each by the name it really has. What
# is learnt of a directory of fonts is kept in ~/.cache under the directory's name, so a name that changed with
# every run would have the fonts read again each time and leave one more file there.
FONTS = """<?xml version="1.0"?>
<fontconfig>
  <include ignore_missing="yes">{settings}/conf.d</include>
  <include ignore_missing="yes">{settings}/fonts.conf</include>
  <dir>{fonts}</dir>
</fontconfig>
"""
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


# Runs in a page that has loaded, before it is measured or its picture taken, and is waited for. Images that the
# page puts off until they are scrolled to (loading=lazy) are not held up by the page's load, and those far down
# are never asked for; yet the page is as wide and as tall as they make it, and its picture is of all of it. All are
# asked for now, and waited for until they have come and can be drawn, or are known not to be there.
IMAGES = r"""
(async () => {
  const images = [...document.images];
  for (const img of images) if (img.loading === 'lazy') img.loading = 'eager';
  await Promise.all(images.map((img) => img.complete || new Promise((done) => { img.addEventListener('load', done, {once: true}); img.addEventListener('error', done, {once: true}); })));
  await Promise.all(images.map((img) => img.decode().catch(() => 0)));
})()
"""


# Runs in the page before its picture is taken, and is waited for, so that the same page gives the same picture
# every time.
# An animation or transition that ends is taken to its end; an animation that does not is taken off, and what it
# moved is drawn as its style has it. One that follows the scrolling is left: the page is not scrolled. What the
# page does when an animation or transition ends, it is told of at the next frame: where there was one, two frames
# are waited for. Where they do not come, the wait ends with the time the page has, and there is no picture: one
# taken without what the page does then would be another picture, and a difference that no change to the page made.
# Only then are transitions turned off, which before that would have the page told that its transitions were
# given up, not that they ended; and the text cursor, which blinks, is not drawn. That is by a style sheet made
# here and not a <style> in the page, which a page's content security policy may refuse. What the page started
# when it was told is brought to rest in the same way, and two more frames waited for.
STILL = r"""
(async () => {
  const rest = () => {
    let n = 0;
    for (const a of document.getAnimations()) {
      if (a.timeline !== document.timeline) continue;
      n++;
      try { if (a.effect && a.effect.getComputedTiming().endTime === Infinity) a.cancel(); else a.finish(); } catch (e) { a.cancel(); }
    }
    return n;
  };
  const frames = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  if (rest()) await frames();
  const sheet = new CSSStyleSheet();
  sheet.replaceSync('*, *::before, *::after { transition: none !important; caret-color: transparent !important; }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  if (rest()) await frames();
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
            # drawn: the browser's own settings name them.
            own = {home: os.path.join(self.dir, home) for home in ("XDG_CONFIG_HOME", "XDG_DATA_HOME")}
            settings, fonts = (xml.sax.saxutils.escape(os.path.join(os.environ.get(home) or os.path.expanduser(usual), what))
                               for home, usual, what in (("XDG_CONFIG_HOME", "~/.config", "fontconfig"), ("XDG_DATA_HOME", "~/.local/share", "fonts")))
            os.makedirs(os.path.join(own["XDG_CONFIG_HOME"], "fontconfig"))
            os.mkdir(own["XDG_DATA_HOME"])
            # The paths go in as the bytes they are on the disk, whatever this locale makes of them or cannot write.
            with open(os.path.join(own["XDG_CONFIG_HOME"], "fontconfig", "fonts.conf"), "wb") as f:
                f.write(os.fsencode(FONTS.format(settings=settings, fonts=fonts)))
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
                # What has ended and nothing has collected is still of the group, and where nothing ever collects
                # (a container without an init) it stays so: only what is still running is waited for.
                states = [stat.rpartition(b")")[2].split()[:3:2] for _, stat in processes("stat")]  # state, group
                left = not states or any(int(of) == group and state != b"Z" for state, of in states)
        except OSError:
            pass
        for pid, cmdline in processes("cmdline"):
            if self.mark in cmdline:
                left = True
                try:
                    os.kill(pid, signal.SIGKILL)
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
        """A PNG of the whole page at url, drawn width px wide in the light or dark scheme, with all of it there
        and what moves on it brought to rest (see STILL): the same page is the same picture every time. None for
        a page that went elsewhere before it had loaded: how much of it there is to draw is chance."""
        return self._page(url, width, scheme, self._shot)

    def _shot(self, session, drawn):
        if not drawn:
            return None
        self._eval(STILL, session)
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
            # A page that leaves as it loads (onload) tells of its load and asks for the other page at once, and
            # which is heard of first is not certain: the page itself is asked whether it had loaded.
            drawn = went.get("loaderId") in self.loaded or bool(self._eval("performance.getEntriesByType('navigation')[0].loadEventStart > 0", s))
            if drawn:
                step = "waiting for its fonts"
                self._eval("document.fonts.ready.then(() => 1)", s)
                step = "waiting for the images it puts off"
                self._eval(IMAGES, s)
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
            return CannotRun(f"the browser {self.path} ended as it started.{said} Run {self.path} --version to see whether it runs here, or use another. {GET_ONE}")
        return CannotRun(f"the browser ended before it answered ({self.path}).{said} Nothing after this was checked. "
                         "Run the check again; if it ends on the same page again, look at what that page does.")


def processes(name):
    """What /proc/<pid>/<name> holds for every process there is: [(pid, bytes)]. Nothing where /proc is not this
    process's own: where there is none, or in a container that was given another's, whose numbers are not ours."""
    try:
        if os.readlink("/proc/self") != str(os.getpid()):
            return []
    except OSError:
        return []
    found = []
    for path in glob.glob(f"/proc/[0-9]*/{name}"):
        try:
            with open(path, "rb") as f:
                found.append((int(path.split("/")[2]), f.read()))
        except OSError:
            pass  # it ended meanwhile
    return found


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


@contextlib.contextmanager
def served(site_dir):
    """The address site_dir is served at for as long as the with block lasts."""
    base, server = serve(site_dir)
    try:
        yield base
    finally:
        server.shutdown()
        server.server_close()


class TooLarge(ValueError):
    """A picture of more pixels than are read: its text says so of the picture, or of the page that was drawn so."""


def most(width, height):
    """What no picture is read beyond, if one of this size is beyond it; else ""."""
    return f"more than {WIDEST} px wide, {TALLEST} px tall or {MOST} pixels in all" if width > WIDEST or height > TALLEST or width * height > MOST else ""


def png_size(data, any_size=False):
    """(width, height, channels) of a PNG, from its first bytes. ValueError, saying what it is, for anything but
    the two kinds a browser writes: 8 bits a channel, RGB (3 channels) or RGBA (4), not interlaced; and TooLarge,
    unless any_size, for one that says it is larger than is read, which a few bytes can say."""
    if len(data) < 29 or data[:8] != PNG or data[12:16] != b"IHDR":
        raise ValueError(f"it is not a PNG (it starts with {bytes(data[:8])!r})")
    width, height, depth, colour, _, _, interlaced = struct.unpack(">IIBBBBB", data[16:29])
    if depth != 8 or colour not in (2, 6) or interlaced or not width or not height:
        kind = {0: "grey", 2: "RGB", 3: "palette", 4: "grey with alpha", 6: "RGBA"}.get(colour, f"colour type {colour}")
        raise ValueError(f"it is a PNG of a kind that is not read ({depth}-bit {kind}{', interlaced' if interlaced else ''}, {width} x {height}): "
                         "only 8-bit RGB or RGBA that is not interlaced is, as a browser writes it")
    if not any_size and most(width, height):
        raise TooLarge(f"it is a PNG of {width} x {height} px, and none is read that is {most(width, height)}")
    return width, height, 3 if colour == 2 else 4


def read_png(data):
    """A PNG's pixels: (width, height, channels, rows), each row the bytes of its pixels from left to right,
    channels of them a pixel. ValueError, saying what was found, for what png_size() does not take and for a file
    that is cut short, damaged or holds more than it says: no more is unpacked than its size has room for.
    The encoder took from each byte what one of five filters guessed for it from the bytes before it, and that is
    added back here. Rows of 1440 pixels come in thousands, so wherever it can be a row is done whole and not
    byte by byte: as one long number, or by Python's own running sums."""
    width, height, channels = png_size(data)
    n = width * channels
    at, packed, whole = 8, [], False
    try:
        while at < len(data):
            size, kind = struct.unpack(">I4s", data[at:at + 8])
            if kind == b"IEND":
                break
            if kind == b"IDAT":
                packed.append(data[at + 8:at + 8 + size])
            at += size + 12
        unpack = zlib.decompressobj()
        raw = unpack.decompress(b"".join(packed), height * (n + 1) + 1)
        whole = unpack.eof
    except (struct.error, zlib.error):
        raw = b""
    if len(raw) > height * (n + 1):
        raise ValueError(f"it is a PNG that holds more than the {width} x {height} px it says it is")
    if not whole or len(raw) != height * (n + 1):
        raise ValueError("it is a PNG that is cut short or damaged")
    low, top = int.from_bytes(b"\x7f" * n, "big"), int.from_bytes(b"\x80" * n, "big")
    sums = array("I")
    last = slice(0 if sys.byteorder == "little" else sums.itemsize - 1, None, sums.itemsize)  # the low byte of each sum
    rows, above = [], bytes(n)
    for at in range(0, len(raw), n + 1):
        how, row = raw[at], raw[at + 1:at + 1 + n]
        if how == 2:
            # Up: the byte above is added to each. All the row's bytes are added at once, as two long numbers, with
            # the top bit of each byte kept out of the sum so that none carries into the next.
            x, y = int.from_bytes(row, "big"), int.from_bytes(above, "big")
            row = (((x & low) + (y & low)) ^ ((x ^ y) & top)).to_bytes(n, "big")
        elif how == 1:
            # Sub: the byte one pixel to the left is added to each, so a channel is the running sum of its bytes.
            out = bytearray(n)
            for c in range(channels):
                out[c::channels] = array("I", itertools.accumulate(row[c::channels])).tobytes()[last]
            row = bytes(out)
        elif how in (3, 4):
            # Average and Paeth: each byte hangs on the one just made to its left (a), the one above (b) and for
            # Paeth the one above left (c), whichever of the three is nearest to a + b - c. Byte by byte, then.
            out = bytearray(n)
            for ch in range(channels):
                a = c = 0
                line = []
                if how == 3:
                    for x, b in zip(row[ch::channels], above[ch::channels]):
                        a = (x + ((a + b) >> 1)) & 255
                        line.append(a)
                else:
                    for x, b in zip(row[ch::channels], above[ch::channels]):
                        pa, pb = b - c, a - c
                        pc = pa + pb
                        if pa < 0:
                            pa = -pa
                        if pb < 0:
                            pb = -pb
                        if pc < 0:
                            pc = -pc
                        a = (x + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
                        c = b
                        line.append(a)
                out[ch::channels] = bytes(line)
            row = bytes(out)
        elif how:
            raise ValueError(f"it is a PNG with a row filtered in a way there is none of ({how})")
        rows.append(row)
        above = row
    return width, height, channels, rows


def write_png(width, height, channels, rows):
    """A PNG of these rows, none of them filtered. For the tests: every picture that is kept is the browser's own."""
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2 if channels == 3 else 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows))) + chunk(b"IEND", b""))


def compare(a, b):
    """How two PNGs differ: (the share in percent of the pixels that differ, over the rows both have; the smallest
    rectangle (x, y, width, height) that holds those pixels, or None; their two heights). Of two widths every pixel
    differs. Two pictures of the same page are nearly always the same file, which costs nothing to see; of two that
    are not, only the rows that differ are looked into. ValueError as read_png has it."""
    if a == b:
        return 0.0, None, (png_size(a)[1],) * 2
    (wide, ha, ca, ra), (wb, hb, cb, rb) = read_png(a), read_png(b)
    tall = min(ha, hb)
    if wide != wb:
        return 100.0, (0, 0, min(wide, wb), tall), (ha, hb)
    count, left, right, top, bottom = 0, wide, 0, tall, 0
    for y, (p, q) in enumerate(zip(ra, rb)):
        if p == q and ca == cb:
            continue
        # One byte a pixel, 0 where it is the same in both: each channel of the row as one long number.
        # Where only one picture says how see-through a pixel is, in the other it is not at all.
        differ = 0
        for c in range(max(ca, cb)):
            differ |= int.from_bytes(p[c::ca] if c < ca else b"\xff" * wide, "big") ^ int.from_bytes(q[c::cb] if c < cb else b"\xff" * wide, "big")
        if differ:
            differ = differ.to_bytes(wide, "big")
            count += wide - differ.count(0)
            left, right = min(left, wide - len(differ.lstrip(b"\0"))), max(right, len(differ.rstrip(b"\0")))
            top, bottom = min(top, y), y + 1
    return 100 * count / (wide * tall), (left, top, right - left, bottom - top) if count else None, (ha, hb)


def differs(drawn, approved, tolerance):
    """What of a page as drawn differs from its approved picture, as a finding says it; None if nothing does, or
    no more than tolerance percent of the pixels. A page of another width or height is another page, whatever the
    share and however large: that is seen from the first bytes of the two files, and neither is unpacked for it.
    TooLarge, saying so of the page, where the two are of one size that is more than is read."""
    wide, tall, _ = png_size(drawn, True)
    for now, was, how in zip((wide, tall), png_size(approved, True), ("wide", "tall")):
        if now != was:
            return f"the page is {now} px {how} and its approved picture {was} px"
    if most(wide, tall):
        raise TooLarge(f"the page is drawn {wide} x {tall} px, as its picture is, and none is read that is {most(wide, tall)}")
    share, box, _ = compare(drawn, approved)
    if share > tolerance:
        share = f"{share:.1f}%"
        return f"{'less than 0.1%' if share == '0.0%' else share} of the picture differs, within {box[0]},{box[1]} {box[2]}x{box[3]}"
    return None


def picture(name, page, width, scheme):
    """A page's approved picture, from the directory given by --approved: <site>/<page>--<width>--<scheme>.png."""
    return f"{name}/{slug(page)}--{width}--{scheme}.png"


def pictures(approved, name=None):
    """Every approved picture there is, or those of one site, sorted."""
    def listed(d):
        try:
            return os.listdir(d)
        except OSError:
            return []  # not there, or BROWSER, which is no site
    return sorted(os.path.join(approved, s, f) for s in ([name] if name else listed(approved)) for f in listed(os.path.join(approved, s)) if f.endswith(".png"))


def maker(approved):
    """The browser that made the approved pictures, as approve wrote it into BROWSER; "" where it is not written."""
    try:
        with open(os.path.join(approved, "BROWSER"), encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def others(approved, this):
    """That the approved pictures are another browser's than this one, as a message begins."""
    return f"the approved pictures in {approved} were made with {maker(approved) or 'a browser that is not named (there is no BROWSER file there)'} and this is {this}"


def again(approved):
    """What to do about approved pictures that this browser did not make, or not all of them."""
    return (f"Make them again on this machine, all in one run: team-render.py approve --all --approved {shlex.quote(approved)} with a --site for each site that has "
            "pictures there. Look at them, and land them.")


def apart(name, found, slugs, so):
    """CannotRun, ending with so, if one of these pictures' names is that of two pages of the site: it would be
    the picture of both."""
    for s in sorted(slugs):
        same = [p for p in found if slug(p) == s]
        if len(same) > 1:
            raise CannotRun(f"{name}: the pages {' and '.join(same)} have one picture name between them ({s}--<width>--<scheme>.png), so {so}")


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


def say(text, lost="the findings could not be printed ({why}), so the check stopped there. Run it again with its output going somewhere that takes all of it."):
    """Prints a line at once, whatever a page put in it: what the output cannot hold is written as \\u....
    CannotRun, saying lost, where the line cannot be written."""
    coding = sys.stdout.encoding or "utf-8"
    try:
        print(text.encode(coding, "backslashreplace").decode(coding), flush=True)
    except OSError as e:
        # Whoever read the output has gone (| head). What could not be written is written again as this ends, and
        # would be complained of again: it goes nowhere instead.
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, sys.stdout.fileno())
        os.close(nowhere)
        raise CannotRun(lost.replace("{why}", str(e.strerror or e))) from None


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
    if not re.fullmatch(r"[^\s/]+", name) or name in (".", ".."):  # it is a directory's name among the approved pictures
        raise CannotRun(f"--site {arg}: the name {name!r} would not fit a finding's line or a picture's file name. Give one without spaces or slashes "
                        "that is not . or ..: --site DIR=NAME.")
    found = pages(d)
    if not found:
        raise CannotRun(f"--site {d}: there is no .html file in it, so no page to check. {built}")
    return name, d, found


def sites(args):
    """Every --site as site() has it. CannotRun if two have one name."""
    found = [site(a) for a in args]
    names = [name for name, _, _ in found]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise CannotRun(f"more than one site is named {twice[0]}, so their findings and pictures could not be told apart. Name each: --site DIR=NAME.")
    return found


def start():
    """The browser, started. CannotRun if there is none."""
    path = find_browser()
    if not path or not shutil.which(path):
        raise CannotRun((f"the browser {path} is not there or cannot be run" if path else "no Chromium or Chrome was found")
                        + f", so no page can be drawn. {GET_ONE}")
    return Browser(path)


def widths(text):
    if not re.fullmatch(r"[1-9]\d{0,4}(,[1-9]\d{0,4})*", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not widths in px with commas between them, like 1440,390")
    return list(dict.fromkeys(int(w) for w in text.split(",")))


def schemes(text):
    if not text or set(text.split(",")) - set(SCHEMES):
        raise argparse.ArgumentTypeError(f"{text!r} is not light, dark or light,dark")
    return list(dict.fromkeys(text.split(",")))


def percent(text):
    try:
        share = float(text)
    except ValueError:
        share = -1
    if not 0 <= share <= 100:
        raise argparse.ArgumentTypeError(f"{text!r} is not a share in percent, from 0 to 100, like 0.5")
    return share


class Arguments(argparse.ArgumentParser):
    """A command line that cannot be read ends the run with status 2, the usage and what is wrong with it. That
    comes last, on one line: a landing gives the last line printed as the reason why the check could not run."""

    def format_help(self):
        return __doc__

    def error(self, message):
        self.exit(2, f"{__doc__}\nteam-render: {' '.join(message.split())}\n")


def checked(browser, args, name, d, base, page, width, scheme):
    """Checks one page at one width and scheme, prints its findings and keeps the pictures asked for: how many findings."""
    findings = browser.measure(base + page, width, scheme)
    for f in findings:  # printed before the picture is taken: if that fails they are not lost
        say(line(name, page, width, scheme, f["check"], f["what"], f["where"], f["text"]))
    found, where, old = len(findings), picture(name, page, width, scheme), None
    if args.approved and os.path.isfile(os.path.join(args.approved, where)):
        try:
            with open(os.path.join(args.approved, where), "rb") as f:
                old = f.read()
        except OSError as e:
            raise CannotRun(f"its approved picture {os.path.join(args.approved, where)} could not be read ({e.strerror}). See that it can be, then run the check again.") from None
    if old is None and not (found and args.out):
        return found
    drawn, kept = browser.shot(base + page, width, scheme), f"{name}--{slug(page)}--{width}--{scheme}"
    if old is not None:
        try:
            what = "the page now leaves for another before it has loaded, so there is nothing of it to compare" if drawn is None else differs(drawn, old, args.tolerance)
        except TooLarge as e:
            # Making the picture again would not help: approve does not take a page of this size.
            raise CannotRun(f"the page is too large to compare with its approved picture {os.path.join(args.approved, where)}: {e}. Make the page smaller, "
                            "or remove its approved pictures: a page of this size can have none.") from None
        except ValueError as e:
            raise CannotRun(f"the page could not be compared with its approved picture {os.path.join(args.approved, where)}: {e}. Make the picture again: "
                            f"team-render.py approve --site {shlex.quote(f'{d}={name}')} --page {shlex.quote(page)} --approved {shlex.quote(args.approved)} "
                            f"--widths {width} --schemes {scheme}") from None
        if what:
            say(line(name, page, width, scheme, DIFFERS, what, where, ""))
            found += 1
            if args.out:
                keep(args.out, kept + "--approved.png", old)
    if found and args.out and drawn is not None:
        keep(args.out, kept + ".png", drawn)
    return found


def check(args):
    """Checks every page of every site at every width and scheme, prints the findings: 1 if there was one, else 0."""
    named, found = sites(args.site), 0
    for name, _, paths in named if args.approved else ():
        has = (PICTURE.fullmatch(os.path.basename(f)) for f in pictures(args.approved, name))
        apart(name, paths, {m[1] for m in has if m}, f"the approved pictures of that name in {os.path.join(args.approved, name)} could be of either, and nothing was "
              "checked. Give one of the two pages another name in the site, or remove those pictures, then run the check again.")
    with start() as browser:
        if args.approved and pictures(args.approved) and maker(args.approved) != browser.version():
            # Two browsers draw one page differently, and that is no fault of the page or of whoever changed it.
            raise CannotRun(f"{others(args.approved, browser.version())}: a page drawn by one browser is not compared with a picture from another, "
                            f"so nothing was checked. {again(args.approved)}")
        for name, d, paths in named:
            with served(d) as base:
                for page in paths:
                    for width in args.widths:
                        for scheme in args.schemes:
                            try:
                                found += checked(browser, args, name, d, base, page, width, scheme)
                            except CannotRun as e:
                                raise CannotRun(f"{name} {page} {width} {scheme}: {e}") from None
    return 1 if found else 0


def approve(args):
    """Writes the approved pictures of one page, or with --all every one there is of the sites given again, and the
    browser that made them; prints each file written. Nothing is written unless every picture could be taken: 0."""
    jobs, gone = [], []  # (site, its directory, [(page, width, scheme, the picture's file)]); what --all cannot make again
    for name, d, found in sites(args.site):
        has = f"{name} has these pages: {', '.join(found)}"
        if args.all:
            wanted, stale = [], []
            for f in pictures(args.approved, name):
                m = PICTURE.fullmatch(os.path.basename(f))
                of = [p for p in found if m and slug(p) == m[1]]
                if of:
                    wanted.append((of[0], int(m[2]), m[3], f))
                else:
                    stale.append(f)
            if stale:
                gone.append(f"{', '.join(stale)}: of no page that {name} has now, as given by --site {d} ({has})")
        else:
            page = args.page if args.page in found else urllib.parse.quote(args.page)
            if page not in found:
                raise CannotRun(f"--page {args.page}: {name} has no such page. {has}. Give one of those, as it is written here.")
            wanted = [(page, width, scheme, os.path.join(args.approved, picture(name, page, width, scheme))) for width in args.widths for scheme in args.schemes]
        apart(name, found, {slug(w[0]) for w in wanted}, "neither can have an approved picture. Give one of them another name in the site.")
        jobs.append((name, d, wanted))
    if gone:
        raise CannotRun(f"these approved pictures cannot be made again. {'. '.join(gone)}. Remove each file whose page is gone; where the pages are there, "
                        "the pictures are of another site than the directory given under that name: give that site's. Then run approve again. Nothing was written.")
    files = [w[3] for _, _, wanted in jobs for w in wanted]
    if not files:
        raise CannotRun(f"there is no approved picture of {', '.join(name for name, _, _ in jobs)} in {args.approved} to make again. "
                        "The first picture of a page is made with --page, as in: --page /capabilities/")
    with start() as browser:
        this, that = browser.version(), maker(args.approved)
        left = sorted(set(pictures(args.approved)) - set(files))
        if left and that != this:
            # With --all, what is left is of sites that were not given: one that is gone can no longer be.
            ungiven = sorted({os.path.basename(os.path.dirname(f)) for f in left} - {name for name, _, _ in jobs}) if args.all else []
            raise CannotRun(f"{others(args.approved, this)}, and pictures from two browsers are not kept together: {len(left)} of them would stay as they are "
                            f"({', '.join(left[:3])}{', ...' if len(left) > 3 else ''}). Nothing was written. {again(args.approved)}"
                            + (f" No --site was given for {', '.join(ungiven)}: give one for each, or where a site is gone, remove its pictures "
                               f"({', '.join(os.path.join(args.approved, s) for s in ungiven)})." if ungiven else ""))
        shots = []
        for name, d, wanted in jobs:
            with served(d) as base:
                for page, width, scheme, f in wanted:
                    try:
                        drawn = browser.shot(base + page, width, scheme)
                    except CannotRun as e:
                        raise CannotRun(f"{name} {page} {width} {scheme}: {e} Nothing was written.") from None
                    if drawn is None:
                        raise CannotRun(f"{name} {page} {width} {scheme}: the page leaves for another before it has loaded (a page that only sends the browser on), "
                                        "so there is no saying what of it would be in a picture, and it cannot have an approved one. Approve the page it leads to, "
                                        "and remove any picture there is of this one. Nothing was written.")
                    wide, tall, _ = png_size(drawn, True)
                    if most(wide, tall):  # check could not read it, and would say so at every run
                        raise CannotRun(f"{name} {page} {width} {scheme}: the page is drawn {wide} x {tall} px, and no picture is compared that is {most(wide, tall)}, "
                                        "so it cannot have an approved one. Nothing was written.")
                    shots.append((f, drawn))
    # From the first picture written to the last, what is there is not all this browser's. If that was another's and
    # BROWSER went on saying so, a run that ended half way would leave check comparing this one's pictures as the
    # other's: BROWSER is taken away first and written last, and until then check will not run on them.
    record, wrote = os.path.join(args.approved, "BROWSER"), 0
    try:
        if that and that != this:
            os.remove(record)
        for f, data in (*shots, (record, (this + "\n").encode())):
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "wb") as out:
                out.write(data)
            wrote += 1
    except OSError as e:
        raise CannotRun(f"{e.filename or args.approved} could not be written ({e.strerror}), so the approved pictures in {args.approved} are half made: {min(wrote, len(shots))} of "
                        f"{len(shots)} were written" + (". The others are as they were, and all are by the browser that BROWSER names. " if os.path.isfile(record) else
                                                        ", and there is no BROWSER file, so check will not run on them. ")
                        + f"See that the directory can be written to and has room, then make them again: team-render.py approve --all --approved {shlex.quote(args.approved)} "
                        "with a --site for each site that has pictures there.") from None
    for f in (*(f for f, _ in shots), record):  # only now: a reader that has gone must not stop the writing half way
        say(f, f"every picture and BROWSER were written into {args.approved}, but their names could not all be printed ({{why}}). "
               "Nothing is missing there: look at the pictures, and land them.")
    return 0


def which_browser(_):
    """Prints the path and version of the browser that check and approve use, once it has started: 0."""
    with start() as browser:
        say(f"{browser.path} {browser.version()}", "the browser starts, but its name could not be printed ({why}).")
    return 0


def main(argv=None):
    """Runs the command line and returns the exit status."""
    p = Arguments(prog="team-render.py", allow_abbrev=False)
    commands = p.add_subparsers(dest="command", required=True)
    checks, approves, _ = (commands.add_parser(name, allow_abbrev=False) for name in ("check", "approve", "browser"))
    for c in (checks, approves):
        c.add_argument("--site", action="append", required=True)
        c.add_argument("--widths", type=widths)
        c.add_argument("--schemes", type=schemes)
        c.add_argument("--approved", required=c is approves)
    checks.add_argument("--tolerance", type=percent, default=0.5)
    checks.add_argument("--out")
    which = approves.add_mutually_exclusive_group(required=True)
    which.add_argument("--page")
    which.add_argument("--all", action="store_true")
    args, stray = p.parse_known_args(argv)
    if stray:
        each = "" if args.command == "browser" or stray[0].startswith("-") else \
            "each site needs its own --site (the shell turns --site sites/*/dist into one --site and stray words): "
        p.error(f"{each}unrecognized arguments: {' '.join(stray)}")
    if args.command == "approve" and args.all and (args.widths or args.schemes):
        p.error("--all makes each picture again at the width and in the scheme of its name: leave out --widths and --schemes")
    if args.command != "browser":
        args.widths, args.schemes = args.widths or widths(WIDTHS), args.schemes or list(SCHEMES)
    try:
        return {"check": check, "approve": approve, "browser": which_browser}[args.command](args)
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
