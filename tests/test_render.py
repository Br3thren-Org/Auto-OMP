"""team-render.py check and approve: small sites written by each test, measured and pictured as a browser draws them."""
import glob
import http.server
import importlib
import os
import random
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, Env  # noqa: E402

sys.path.insert(0, ROOT)
render = importlib.import_module("team-render")
SCRIPT = os.path.join(ROOT, "team-render.py")
BROWSER = render.find_browser()
browser = unittest.skipUnless(BROWSER, "no Chromium or Chrome found: npx playwright install chromium, or set AUTO_TEAM_CHROME")
# Every kind of browser on this machine: the one found, and a full Chrome and a headless shell that Playwright keeps.
KEPT = os.path.expanduser("~/.cache/ms-playwright/chromium*/*/")
BUILDS = sorted({b for b in (BROWSER, *(max(glob.glob(KEPT + kind), default=None) for kind in ("chrome", "chrome-headless-shell"))) if b})
# The same command with the module changed first, as a test may: it is loaded as r, the change made, then it is run.
CHANGED = (f"import importlib, sys; sys.path.insert(0, {ROOT!r}); r = importlib.import_module('team-render'); "
           "exec(sys.argv.pop(1)); sys.exit(r.main(sys.argv[1:]))")
SHORT = "r.LOAD_S = 2"  # seconds for a page, where a test waits for the limit
HOW = ("npx playwright install chromium", "AUTO_TEAM_CHROME=")
USAGE = "team-render.py check --site DIR[=NAME]"
PNG = b"\x89PNG\r\n\x1a\n"

WORDS = "Static and dynamic analysis of binaries, including file formats and tooling."
FIRST = '"Static and dynamic analysis of binaries, incl..."'
# The collapsed column this check exists for: the paragraph's box is 0 px wide and its words spill out, one a line.
BROKEN = """<!doctype html><meta charset=utf-8><style>
.net{display:grid;grid-template-columns:200px min-content} .net p{margin:0;min-width:0;width:0}
</style><ul><li class=net><h2>Binaries</h2><div class=body><p>Static and dynamic analysis of binaries, including file formats and tooling.</p></div></li></ul>"""
FIXED = BROKEN.replace("min-content", "1fr").replace(";width:0", "")
NARROW = f"<div class=col>{WORDS}</div>"    # squeezed where .col is 40 px wide
WIDE = "<div id=wide></div>"
SQUEEZED = "11 words on 11 lines in a column"
DIFFERS = "differs from its approved picture"
OTHER = "HeadlessChrome/1.0.0.0"  # a browser that made no picture here
WHITE, RED, GREEN, BLUE = (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255)


def page(body, css=""):
    return f"<!doctype html><meta charset=utf-8><style>body{{margin:0}} .col{{width:40px}} #wide{{width:2000px;height:10px}} {css}</style>{body}"


def block(left, top, size=100, colour="#f00"):
    """A page with one square on it."""
    return page(f"<div id=block style='position:absolute;left:{left}px;top:{top}px;width:{size}px;height:{size}px;background:{colour}'></div>")


# What would make two pictures of one page differ. A square on its way across for 30 seconds that stays where it
# ends, one that goes round for ever, one sent across by a transition once the page has loaded, and a text cursor.
MOVING = page(f"<p>{WORDS}</p><input autofocus value=cursor><div id=slide></div><div id=spin></div><div id=move></div>"
              "<script>onload = () => { document.getElementById('move').style.left = '300px' }</script>",
              "div{position:absolute;left:0;width:20px;height:20px} "
              "@keyframes slide{to{left:300px}} @keyframes spin{to{transform:translateX(300px)}} "
              "#slide{top:100px;background:#f00;animation:slide 30s linear forwards} "
              "#spin{top:150px;background:#0f0;animation:spin 0.7s linear infinite} "
              "#move{top:200px;background:#00f;transition:left 30s linear}")


def wrapped(width, height, channels, lines, pieces=1):
    """A PNG that says it is of this size, around these bytes: what an encoder has made of its rows, whatever that is."""
    chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    packed = zlib.compress(lines)
    cut = range(0, len(packed), len(packed) // pieces + 1)  # the data may come in any number of pieces
    return (PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, {3: 2, 4: 6}[channels], 0, 0, 0))
            + b"".join(chunk(b"IDAT", packed[at:at + cut.step]) for at in cut) + chunk(b"IEND", b""))


def filtered(width, height, channels, rows, how, pieces=2):
    """A PNG of these rows as an encoder that filters them writes it: row y with the filter how(y), 0 to 4, each
    byte less what the filter guesses for it from the bytes to its left (a), above (b) and above left (c)."""
    def paeth(a, b, c):
        pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
        return a if pa <= pb and pa <= pc else b if pb <= pc else c
    guess = (lambda a, b, c: 0, lambda a, b, c: a, lambda a, b, c: b, lambda a, b, c: (a + b) // 2, paeth)
    lines, above = [], bytes(width * channels)
    for y, row in enumerate(rows):
        left, corner = bytes(channels) + row[:-channels], bytes(channels) + above[:-channels]
        lines.append(bytes([how(y)]) + bytes((x - guess[how(y)](a, b, c)) & 255 for x, a, b, c in zip(row, left, above, corner)))
        above = row
    return wrapped(width, height, channels, b"".join(lines), pieces)


def square(fill):
    """A picture 100 px square of one colour, of a few thousand bytes."""
    return b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100" fill="%s"/><!-- %s --></svg>' % (fill, b"." * 3000)


# What a page does when its animation and its transition end: each adds a square to the page, which is then taller.
ENDING = page("<div id=grow></div><div id=slide></div>"
              "<script>const add = (colour) => { const p = document.createElement('p'); p.style.cssText = 'margin:0;width:20px;height:20px;background:' + colour; document.body.append(p); };"
              "grow.addEventListener('animationend', () => add('#0f0')); slide.addEventListener('transitionend', () => add('#ff0'));"
              "onload = () => { getComputedStyle(slide).width; slide.style.width = '300px'; };</script>",
              "@keyframes grow{to{width:300px}} #grow,#slide{width:20px;height:20px} "
              "#grow{background:#f00;animation:grow 30s linear forwards} #slide{background:#00f;transition:width 30s linear}")


def dots(width, height, *black, channels=3):
    """A white picture with these pixels black."""
    rows = [bytearray(b"\xff" * width * channels) for _ in range(height)]
    for x, y in black:
        rows[y][x * channels:x * channels + 3] = bytes(3)
    return render.write_png(width, height, channels, [bytes(r) for r in rows])


def colour(picture, x, y):
    """The colour of one pixel of what read_png gave."""
    _, _, channels, rows = picture
    return tuple(rows[y][x * channels:x * channels + 3])


def renamed(path):
    """A TrueType or OpenType font with the first letter of its names made a Q, so that it is a family no machine has:
    (the font, its family), or None if the file is not one this can read."""
    with open(path, "rb") as f:
        font = bytearray(f.read())
    if font[:4] not in (b"\0\1\0\0", b"OTTO"):
        return None
    tables = {bytes(font[at:at + 4]): struct.unpack(">L", font[at + 8:at + 12])[0] for at in range(12, 12 + 16 * struct.unpack(">H", font[4:6])[0], 16)}
    names, family = tables.get(b"name"), None
    if names is None:
        return None
    count, strings = struct.unpack(">HH", font[names + 2:names + 6])
    for at in range(names + 6, names + 6 + 12 * count, 12):
        platform, _, _, which, length, start = struct.unpack(">6H", font[at:at + 12])
        if which in (1, 4, 6, 16, 21) and length:  # its family, full name, PostScript name, and the two other families
            start += names + strings
            font[start + (platform != 1)] = ord("Q")  # two bytes a letter, but one on a Macintosh
            if (platform, which) == (3, 1):
                family = font[start:start + length].decode("utf-16-be")
    return family and (bytes(font), family)


class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env = Env(**({"AUTO_TEAM_CHROME": BROWSER} if BROWSER else {}))
        cls.addClassCleanup(cls.env.__exit__)
        cls.env.env["TMPDIR"] = cls.env.tmp  # a run keeps its browser's profile here

    def site(self, index=None, **files):
        """A directory with these pages in it: index is its index.html, the others are named by their path."""
        d = tempfile.mkdtemp(prefix="site", dir=self.env.tmp)
        self.change(d, index, **files)
        return d, os.path.basename(d)

    def change(self, d, index=None, **files):
        """Writes these pages into the site d, over those of the same name."""
        for name, text in {**({"index.html": index} if index else {}), **files}.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)

    def tool(self, command, *args, change=None, **env):
        """Runs `team-render.py <command>`: its status, the lines it printed, what it wrote to stderr."""
        argv = [SCRIPT] if change is None else ["-c", CHANGED, change]
        r = self.env.sh(sys.executable, "-B", *argv, command, *args, check=False, **env)
        self.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def check(self, *args, **kw):
        return self.tool("check", *args, **kw)

    def approve(self, *args, **kw):
        return self.tool("approve", *args, **kw)

    def approved(self, d, *pages):
        """Approves these pages of the site d at 390 px, light: the directory the pictures are in, and the arguments
        that have `check` or `approve` use it in the same way."""
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        how = ("--site", d, "--approved", top, "--widths", "390", "--schemes", "light")
        for p in pages:
            self.assertEqual(self.approve(*how, "--page", p)[::2], (0, ""))
        return top, how

    def draw(self, d):
        """A browser of the test's own, started as a run in the environment starts one, and the address the site d is
        served at for it."""
        base, server = render.serve(d)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.env.repo)
        surroundings = mock.patch.dict(os.environ, self.env.env, clear=True)
        surroundings.start()
        self.addCleanup(surroundings.stop)
        b = render.Browser(BROWSER)
        self.addCleanup(b.close)
        return b, base

    def read(self, *parts):
        with open(os.path.join(*parts), "rb") as f:
            return f.read()

    def write(self, data, *parts):
        with open(os.path.join(*parts), "wb") as f:
            f.write(data)

    def start(self, *args, command="check"):
        """`team-render.py check`, or another command, left running."""
        p = subprocess.Popen([sys.executable, "-B", SCRIPT, command, *args], cwd=self.env.repo, env=self.env.env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.communicate)
        self.addCleanup(p.kill)
        return p

    def hang(self):
        """An address on this machine that takes a request and never answers it, and a wait for that request."""
        s = socket.socket()
        self.addCleanup(s.close)
        s.bind(("127.0.0.1", 0))
        s.listen(8)
        s.settimeout(60)

        def asked():  # the request is held, not hung up on: that would be an answer
            self.addCleanup(s.accept()[0].close)
        return f"http://127.0.0.1:{s.getsockname()[1]}/hang", asked

    def late(self, after=0.7, picture=b'<svg xmlns="http://www.w3.org/2000/svg" width="2000" height="10"/>'):
        """An address on this machine that answers with a picture, 2000 px wide unless another is given, but not at once."""
        class Late(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(after)
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(picture)))
                self.end_headers()
                self.wfile.write(picture)

            def log_message(self, *args):
                pass

        server = render.Quiet(("127.0.0.1", 0), Late)  # a browser that hangs up before the picture has come is no news
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/late.svg"

    def left(self):
        """What this class's runs started and is still there: {pid: command line}. A run and all it starts work in
        the environment's repository (a browser writes over its own environment, so that cannot tell them)."""
        found = {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                if int(pid) == os.getpid() or os.readlink(f"/proc/{pid}/cwd") != self.env.repo:
                    continue
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    found[int(pid)] = f.read().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                pass
        return found

    def gone(self):
        """Nothing a run started is still there, at once, and nothing of what its browser wrote."""
        self.assertEqual(self.left(), {})
        self.assertEqual(glob.glob(os.path.join(self.env.tmp, "team-render-*")), [])

    def files(self, top):
        return {os.path.join(at, f) for at, dirs, files in os.walk(top) for f in dirs + files}

    # --- squeezed text

    @browser
    def test_a_column_collapsed_to_one_word_is_found(self):
        d, name = self.site(BROKEN)
        status, out, err = self.check("--site", d, "--widths", "1440", "--schemes", "light")
        self.assertEqual((status, err), (1, ""))
        self.assertEqual(out, [f"{name} / 1440 light: squeezed text: {SQUEEZED} 0 px wide: li.net > div.body > p {FIRST}"])

    @browser
    def test_the_same_page_with_room_is_clean(self):
        self.assertEqual(self.check("--site", self.site(FIXED)[0]), (0, [], ""))

    @browser
    def test_a_box_of_no_width_with_its_text_spilling_is_still_found(self):
        d, name = self.site(page(f"<p id=none>{WORDS}</p>", "p{width:0;margin:0}"))
        status, out, _ = self.check("--site", d, "--widths", "390", "--schemes", "dark")
        self.assertEqual((status, out), (1, [f"{name} / 390 dark: squeezed text: {SQUEEZED} 0 px wide: p#none {FIRST}"]))

    @browser
    def test_a_narrow_table_cell_is_a_choice(self):
        d, _ = self.site(page(f"<table><tr><td>{NARROW}</td></tr></table>"))
        self.assertEqual(self.check("--site", d, "--widths", "1440"), (0, [], ""))
        d, name = self.site(page(NARROW))  # the same words in the same 40 px outside a table are squeezed
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light")[:2],
                         (1, [f"{name} / 1440 light: squeezed text: {SQUEEZED} 40 px wide: div.col {FIRST}"]))

    @browser
    def test_text_that_is_not_shown_is_not_measured(self):
        hidden = {"none": f"<div style='display:none'>{NARROW}</div>",
                  "hidden": f"<div style='visibility:hidden'>{NARROW}</div>",
                  "clear": f"<div style='opacity:0'>{NARROW}</div>",
                  "cut": f"<div style='height:0;overflow:hidden'>{NARROW}</div>",
                  "away": f"<div style='position:absolute;left:-9999px'>{NARROW}</div>",
                  # for screen readers only, as many sites have it
                  "readers": f"<a style='position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)'>{WORDS}</a>"}
        d, _ = self.site(**{f"{k}.html": page(v) for k, v in hidden.items()})
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light"), (0, [], ""))

    @browser
    def test_words_in_two_typefaces_on_a_line_are_one_line(self):
        # Eight words on four lines. Each line's two typefaces start at heights of their own, which are not lines.
        text = "<p>Now <code>one</code><br>set <code>two</code><br>to <code>three</code><br>first <code>four</code></p>"
        d, _ = self.site(page(text, "p{font:16px/1.5 serif} code{font:11px monospace}"))
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light"), (0, [], ""))

    @browser
    def test_a_large_figure_and_its_small_label_are_one_line(self):
        # Four lines of two words. The label sits on the figure's baseline, well below the figure's middle.
        figures = "<br>".join(f"<b style='font-size:48px'>{n}</b> {of}" for n, of in ((12, "years"), (30, "people"), (4, "offices"), (9, "awards")))
        d, _ = self.site(page(f"<p>{figures}</p>"))
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light"), (0, [], ""))

    @browser
    def test_lines_the_author_broke_are_not_squeezed(self):
        d, name = self.site(**{"days.html": page("<p>Monday<br>Tuesday<br>Wednesday<br>Thursday</p>"),
                               "pre.html": page("<pre>alpha\nbeta\ngamma\ndelta</pre>"),
                               "kept.html": page("<p style='white-space:pre-line'>alpha\nbeta\ngamma\ndelta</p>"),
                               # Eight lines, three of them the author's: the other five are the column's doing.
                               "narrow.html": page("<div class=col>Monday morning<br>Tuesday noon<br>Wednesday night<br>Thursday dawn</div>")})
        status, out, _ = self.check("--site", d, "--widths", "1440", "--schemes", "light")
        self.assertEqual((status, out), (1, [f"{name} /narrow.html 1440 light: squeezed text: 8 words on 8 lines in a column 40 px wide: "
                                             'div.col "Monday morning Tuesday noon Wednesday night T..."']))

    @browser
    def test_five_words_on_four_lines_are_squeezed(self):
        # 1.25 words a line, which is the limit: at 320 px each long word has a line and the two short ones share one.
        d, name = self.site(page("<h1>On to engineering maintenance measurement</h1>", "h1{font:40px monospace;margin:0}"))
        status, out, _ = self.check("--site", d, "--widths", "320", "--schemes", "light")
        self.assertEqual((status, out), (1, [f"{name} / 320 light: squeezed text: 5 words on 4 lines in a column 320 px wide: "
                                             'h1 "On to engineering maintenance measurement"']))

    @browser
    def test_what_a_page_holds_cannot_stop_its_findings_being_printed(self):
        smile, cut = "\U0001F600", WORDS[:44]
        half = "<p id=half class=col></p><script>document.getElementById('half').textContent = 'one two three four \\ud83d five'</script>"
        d, name = self.site(**{"cut.html": page(f"<div class=col>{cut}{smile} is the forty-fifth character of these</div>"), "half.html": page(half)})
        status, out, _ = self.check("--site", d, "--widths", "1440", "--schemes", "light")
        self.assertEqual((status, len(out)), (1, 2), out)
        self.assertTrue(out[0].endswith(f': div.col "{cut}{smile}..."'), out[0])  # the character is whole, not half of it
        self.assertTrue(out[1].endswith(': p#half "one two three four \\ud83d five"'), out[1])  # half of one, as the page has it
        # And where the output cannot hold a character, it is written out rather than the run ending.
        status, out, _ = self.check("--site", d, "--widths", "1440", "--schemes", "light", PYTHONIOENCODING="ascii")
        self.assertEqual((status, len(out)), (1, 2), out)
        self.assertTrue(out[0].endswith(f': div.col "{cut}\\U0001f600..."'), out[0])

    # --- wider than the window

    @browser
    def test_a_page_that_cuts_off_what_sticks_out_cannot_be_scrolled(self):
        d, name = self.site(**{"html.html": page(WIDE, "html{overflow-x:hidden}"),
                               "body.html": page(WIDE, "body{overflow-x:hidden}"),
                               "clip.html": page(WIDE, "html{overflow-x:clip}"),
                               # An ordinary block that cuts off what is in it, but is itself too wide.
                               "block.html": page(f"<div id=wrap style='overflow-x:hidden;width:1000px'>{WIDE}</div>")})
        status, out, _ = self.check("--site", d, "--widths", "390", "--schemes", "light")
        self.assertEqual((status, out), (1, [f"{name} /block.html 390 light: wider than the window: the page is 610 px wider than the window: div#wrap"]))

    @browser
    def test_a_block_wider_than_the_window_is_found(self):
        d, name = self.site(page(WIDE))
        status, out, err = self.check("--site", d, "--widths", "390", "--schemes", "light")
        self.assertEqual((status, err), (1, ""))
        self.assertEqual(out, [f"{name} / 390 light: wider than the window: the page is 1610 px wider than the window: div#wide"])

    @browser
    def test_a_wide_block_inside_something_that_scrolls_is_fine(self):
        d, _ = self.site(page(f"<div style='overflow-x:auto'>{WIDE}</div>"))
        self.assertEqual(self.check("--site", d, "--widths", "390"), (0, [], ""))

    @browser
    def test_the_block_named_is_the_one_that_widens_the_page(self):
        # Further right still, but not what widens the page: what a parent cuts off, and what is fixed to the window.
        others = "<div style='overflow:hidden'><div style='width:5000px;height:10px'></div></div>" \
                 "<div style='position:fixed;left:6000px;width:100px;height:10px'></div>"
        d, name = self.site(**{"block.html": page(others + "<div class=card><div id=chart style='width:500px;height:10px'></div></div>"),
                               "word.html": page(others + "<p id=long style='width:100px'>Pneumonoultramicroscopicsilicovolcanoconiosis</p>",
                                                 "p{font:40px monospace;margin:0}")})
        status, out, _ = self.check("--site", d, "--widths", "390", "--schemes", "light")
        self.assertEqual(status, 1)
        self.assertEqual([l.split(": ", 3)[3] for l in out], ["div.card > div#chart", 'p#long "Pneumonoultramicroscopicsilicovolcanoconiosis"'], out)
        self.assertEqual(out[0], f"{name} /block.html 390 light: wider than the window: the page is 110 px wider than the window: div.card > div#chart")

    @browser
    def test_a_page_is_measured_once_all_it_asks_for_is_there(self):
        # A picture that takes its time and has no size until it comes: measured before that, the page looks fine.
        d, name = self.site(page(f"<img id=chart src='{self.late()}'>"))
        self.assertEqual(self.check("--site", d, "--widths", "390", "--schemes", "light")[:2],
                         (1, [f"{name} / 390 light: wider than the window: the page is 1610 px wider than the window: img#chart"]))

    @browser
    def test_only_the_scheme_that_overflows_is_named(self):
        d, name = self.site(page(WIDE, "#wide{width:auto} @media (prefers-color-scheme: dark){#wide{width:2000px}}"))
        status, out, _ = self.check("--site", d, "--widths", "390", "--schemes", "light,dark")
        self.assertEqual(status, 1)
        self.assertEqual([l.split(": ")[:2] for l in out], [[f"{name} / 390 dark", "wider than the window"]])

    # --- what is checked, and how it is named

    @browser
    def test_a_page_that_asks_something_is_checked_like_any_other(self):
        asks = "<script>alert('hello'); if (confirm('sure?')) prompt('your name?')</script>"
        d, name = self.site(page(asks + NARROW))
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light", change=SHORT)[:2],
                         (1, [f"{name} / 1440 light: squeezed text: {SQUEEZED} 40 px wide: div.col {FIRST}"]))

    @browser
    def test_a_page_that_sends_the_browser_on_is_measured_itself(self):
        # As a static site's redirect pages do. Each has a narrow column of its own and leads to a page that is fine.
        # One that had loaded is looked at as it stood. One that left before that is not looked at (the script: the
        # browser stops reading a page there, and how far it got is chance). Where they lead is not looked at in
        # their place: there would be a line for the fine page, and one for the script's.
        # The last keeps the page busy once it has asked for the other, so that the other is heard of before this
        # page's load is: it had loaded all the same.
        d, name = self.site(FIXED, **{"new/index.html": FIXED,
                                      "old/index.html": page("<meta http-equiv=refresh content='0; url=/new/'>" + NARROW),
                                      "script.html": page("<script>location.replace('/new/')</script>" + NARROW),
                                      "loaded.html": page("<body onload=\"location.href = '/new/'\">" + NARROW),
                                      "busy.html": page("<body onload=\"location.href = '/new/'; for (const t = Date.now(); Date.now() - t < 500;);\">" + NARROW)})
        status, out, err = self.check("--site", d, "--widths", "1440", "--schemes", "light")
        self.assertEqual((status, err), (1, ""))
        self.assertEqual(out, [f"{name} {p} 1440 light: squeezed text: {SQUEEZED} 40 px wide: div.col {FIRST}" for p in ("/busy.html", "/loaded.html", "/old/")])

    @browser
    def test_every_page_and_width_is_checked(self):
        narrow = page(NARROW, ".col{width:auto} @media (max-width:500px){.col{width:40px}}")  # squeezed on a phone only
        d, name = self.site(FIXED, **{"a/index.html": narrow, "b.html": FIXED})
        self.assertEqual(render.pages(d), ["/", "/a/", "/b.html"])
        status, out, _ = self.check("--site", d, "--widths", "1440,390")
        self.assertEqual(status, 1)
        self.assertEqual([l.split(": ")[:2] for l in out], [[f"{name} /a/ 390 {scheme}", "squeezed text"] for scheme in ("light", "dark")])

    def test_sites_are_named_after_their_directory(self):
        self.assertEqual(render.label("x/sites/recreation/dist"), "recreation")
        self.assertEqual(render.label("x/out"), "out")
        self.assertEqual(render.label("x/out/"), "out")
        # Two sites of one name could not be told apart in a finding, nor their pictures kept apart.
        root = tempfile.mkdtemp(dir=self.env.tmp)
        for site in ("shop", "blog"):
            os.makedirs(os.path.join(root, site, "dist"))
            shutil.copy(os.path.join(self.site(FIXED)[0], "index.html"), os.path.join(root, site, "dist"))
        shop, blog = os.path.join(root, "shop/dist"), os.path.join(root, "blog/dist")
        status, out, err = self.check("--site", shop, "--site", f"{blog}=shop")
        self.assertEqual((status, out), (2, []))
        self.assertIn("shop", err)
        self.assertIn("--site DIR=NAME", err)
        # A site's name is a directory among the approved pictures: not one that is somewhere else.
        for name in (".", "..", "a/b", "../shop"):
            status, out, err = self.check("--site", f"{shop}={name}", "--approved", root)
            self.assertEqual((status, out), (2, []), name)
            self.assertIn(f"the name {name!r} would not fit", err)

    @browser
    def test_a_site_can_be_given_its_name(self):
        d, _ = self.site(BROKEN)
        status, out, _ = self.check("--site", f"{d}=shop", "--widths", "1440", "--schemes", "light")
        self.assertEqual((status, [l.split(": ")[0] for l in out]), (1, ["shop / 1440 light"]))

    @browser
    def test_pictures_of_pages_with_a_finding(self):
        self.assertEqual([render.slug(p) for p in ("/", "/capabilities/", "/a/b.html")], ["index", "capabilities", "a-b"])
        d, name = self.site(BROKEN, **{"fine.html": FIXED})
        out = os.path.join(self.env.tmp, "pictures")
        self.assertEqual(self.check("--site", d, "--widths", "1440", "--schemes", "light", "--out", out)[0], 1)
        self.assertEqual(os.listdir(out), [f"{name}--index--1440--light.png"])
        with open(os.path.join(out, os.listdir(out)[0]), "rb") as f:
            self.assertEqual(f.read(8), PNG)
        clean = tempfile.mkdtemp(dir=self.env.tmp)
        self.assertEqual(self.check("--site", self.site(FIXED)[0], "--out", clean), (0, [], ""))
        self.assertEqual(os.listdir(clean), [])

    @browser
    def test_a_picture_is_of_the_whole_page(self):
        d, _ = self.site(page("<div style='height:3000px'></div>"))
        base, server = render.serve(d)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.env.repo)
        with mock.patch.dict(os.environ, self.env.env, clear=True), render.Browser(BROWSER) as b:
            self.assertTrue(self.left())
            self.assertRegex(b.version(), r"Chrom\w*/\d+\.")
            self.assertEqual(b.measure(base + "/", 390, "light"), [])
            png = b.shot(base + "/", 390, "light")
        self.assertEqual((png[:8], struct.unpack(">II", png[16:24])), (PNG, (390, 3000)))
        self.gone()

    def test_a_missing_file_is_answered_with_the_sites_own_404(self):
        for files, body in (({"404.html": "<p>not here"}, b"<p>not here"), ({}, None)):
            base, server = render.serve(self.site(FIXED, **files)[0])
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(base + "/nothing/here", timeout=30)
            self.assertEqual(e.exception.code, 404)
            if body:
                self.assertEqual(e.exception.read(), body)
            self.assertIn(b"<h2>Binaries</h2>", urllib.request.urlopen(base + "/", timeout=30).read())

    # --- approved pictures

    def test_png_round_trip(self):
        for channels in (3, 4):
            rows = [bytes((x * 7 + y * 31 + c * 101) % 256 for x in range(5) for c in range(channels)) for y in range(4)]
            self.assertEqual(render.read_png(render.write_png(5, 4, channels, rows)), (5, 4, channels, rows))
        # What a browser does not write is not read, and the error says what it is. The picture's size is at byte 16,
        # its kind at 24, and what is packed starts at 41.
        png = render.write_png(1, 1, 3, [b"abc"])
        put = lambda at, *values: png[:at] + bytes(values) + png[at + len(values):]
        for found, data in (("16-bit RGB", put(24, 16)), ("8-bit RGB, interlaced", put(28, 1)), ("8-bit palette", put(25, 3)), ("not a PNG", put(1, 0)),
                            ("cut short or damaged", png[:40]), ("cut short or damaged", put(41, 0xff)), ("cut short or damaged", put(len(png) - 17, png[-17] ^ 1)),
                            (r"filtered in a way there is none of \(5\)", wrapped(1, 1, 3, b"\5abc")),
                            # A few bytes can say they are a picture of any size, and unpack to as much.
                            ("70000 x 1 px", put(16, 0, 1, 0x11, 0x70)), ("1 x 300000 px", put(20, 0, 4, 0x93, 0xe0)),
                            ("16000 x 20000 px", put(16, 0, 0, 0x3e, 0x80, 0, 0, 0x4e, 0x20)),
                            ("holds more than the 1 x 1 px it says", wrapped(1, 1, 3, bytes(50 << 20)))):
            with self.subTest(found), self.assertRaisesRegex(ValueError, found):
                render.read_png(data)
        with mock.patch.object(render.zlib, "decompress", side_effect=AssertionError("all of it unpacked at once")):
            self.assertEqual(render.read_png(png), (1, 1, 3, [b"abc"]))

    def test_every_png_filter_is_read(self):
        # A browser's encoder takes for each row whichever of the five filters packs it smallest.
        some = random.Random(1)
        for channels in (3, 4):
            rows = [some.randbytes(9 * channels) for _ in range(12)]
            for name, how in (*((str(n), lambda y, n=n: n) for n in range(5)), ("each in turn", lambda y: y % 5), ("in one piece", lambda y: (y + 3) % 5)):
                with self.subTest(channels=channels, filter=name):
                    self.assertEqual(render.read_png(filtered(9, 12, channels, rows, how, pieces=1 if name == "in one piece" else 2)), (9, 12, channels, rows))

    def test_two_pictures_are_compared_pixel_by_pixel(self):
        plain = dots(20, 10)
        self.assertEqual(render.compare(plain, plain), (0.0, None, (10, 10)))
        self.assertEqual(render.compare(plain, dots(20, 10, channels=4)), (0.0, None, (10, 10)))  # the same colours, with a value for see-through or without
        self.assertEqual(render.compare(plain, dots(20, 10, (3, 2), (7, 5))), (1.0, (3, 2, 5, 4), (10, 10)))  # 2 pixels of 200
        self.assertEqual(render.compare(dots(20, 10, (0, 0)), dots(20, 10, (19, 9))), (1.0, (0, 0, 20, 10), (10, 10)))
        # Of two heights, the share is of what both cover.
        self.assertEqual(render.compare(plain, dots(20, 14, (3, 12))), (0.0, None, (10, 14)))
        self.assertEqual(render.compare(dots(20, 14, (3, 2)), plain), (0.5, (3, 2, 1, 1), (14, 10)))
        # Of two widths nothing is in the same place.
        self.assertEqual(render.compare(plain, dots(21, 12)), (100.0, (0, 0, 20, 10), (10, 12)))
        with self.assertRaisesRegex(ValueError, "not a PNG"):
            render.compare(plain, b"<svg/>")

    def test_what_differs_is_said_as_a_finding_says_it(self):
        plain = dots(20, 10)
        self.assertIsNone(render.differs(plain, plain, 0))
        # One pixel of 200 is 0.5%: at the tolerance, which is not above it. One of 199 is above it.
        self.assertIsNone(render.differs(plain, dots(20, 10, (3, 2)), 0.5))
        self.assertEqual(render.differs(dots(199, 1), dots(199, 1, (3, 0)), 0.5), "0.5% of the picture differs, within 3,0 1x1")
        self.assertEqual(render.differs(plain, dots(20, 10, (3, 2)), 0.49), "0.5% of the picture differs, within 3,2 1x1")
        self.assertEqual(render.differs(dots(200, 100), dots(200, 100, (3, 2)), 0), "less than 0.1% of the picture differs, within 3,2 1x1")
        # Another width or height is told from the first bytes of the two files: neither is unpacked.
        with mock.patch.object(render, "read_png", side_effect=AssertionError("unpacked")):
            self.assertEqual(render.differs(plain, dots(20, 12, (3, 2)), 100), "the page is 10 px tall and its approved picture 12 px")
            self.assertEqual(render.differs(dots(21, 12), plain, 100), "the page is 21 px wide and its approved picture 20 px")

    @browser
    def test_the_browsers_own_png_is_read(self):
        b, base = self.draw(self.site(block(30, 50, 10))[0])
        picture = render.read_png(b.shot(base + "/", 390, "light"))
        width, height, channels, rows = picture
        self.assertEqual((width, height, len(rows), {len(r) for r in rows}), (390, 900, 900, {390 * channels}))
        found = {}
        for y in range(height):
            for x in range(width):
                found.setdefault(colour(picture, x, y), set()).add((x, y))
        self.assertEqual(set(found), {RED, WHITE})
        self.assertEqual(found[RED], {(x, y) for x in range(30, 40) for y in range(50, 60)})

    @browser
    def test_a_page_is_drawn_the_same_every_time(self):
        d, _ = self.site(MOVING)
        shots = []
        for takes in (3, 2):  # by one browser and then by the next, as `approve` and each `check` after it have their own
            b, base = self.draw(d)
            shots += [b.shot(base + "/", 390, "light") for _ in range(takes)]
            b.close()
        self.gone()
        first = render.read_png(shots[0])
        self.assertEqual([render.compare(s, shots[0])[:2] for s in shots[1:]], [(0.0, None)] * 4)
        self.assertTrue(all(render.read_png(s) == first for s in shots[1:]))
        # And as it comes to rest: what moves for a time is where it ends, what moves for ever is where it would
        # be if it did not, and nothing is on its way.
        self.assertEqual([colour(first, x + 10, y + 10) for x, y in ((300, 100), (0, 100), (0, 150), (300, 200), (0, 200))], [RED, WHITE, GREEN, BLUE, WHITE])
        self.assertEqual({colour(first, x, y + 10) for x in (150, 250) for y in (100, 150, 200)}, {WHITE})

    @browser
    def test_pictures_the_page_puts_off_are_in_its_picture(self):
        # Pictures that a page asks for only once they are scrolled to do not hold up its load. One at the top of the
        # window, two just below the window, and one far down, which is never asked for unless the page is taken
        # there. None has a size until it comes, and each takes its time.
        img = lambda fill: f"<img loading=lazy src='{self.late(0.1, square(fill))}'>"
        d, _ = self.site(page(img(b"#f00") + "<div style='height:850px'></div>" + img(b"#0f0") + img(b"#00f") + "<div style='height:3000px'></div>" + img(b"#ff0"),
                              "img{display:block}"))
        shots = []
        for _ in range(4):
            b, base = self.draw(d)
            shots += [b.shot(base + "/", 390, "light") for _ in range(5)]
            b.close()
        first = render.read_png(shots[0])
        self.assertEqual(first[:2], (390, 4250))
        self.assertEqual([colour(first, 50, y) for y in (50, 500, 1000, 1100, 2500, 4200)], [RED, WHITE, GREEN, BLUE, WHITE, (255, 255, 0)])
        self.assertEqual([s == shots[0] for s in shots], [True] * 20)

    @browser
    def test_a_picture_the_page_puts_off_is_measured_too(self):
        # A page is as wide as what is far down it, though a browser does not ask for that until it is scrolled to.
        d, name = self.site(page("<div style='height:3000px'></div><img id=chart loading=lazy src=wide.svg>"),
                            **{"wide.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="2000" height="10"/>'})
        self.assertEqual(self.check("--site", d, "--widths", "390", "--schemes", "light")[:2],
                         (1, [f"{name} / 390 light: wider than the window: the page is 1610 px wider than the window: img#chart"]))

    @browser
    def test_a_picture_put_off_that_never_comes_is_reported(self):
        d, name = self.site(page(f"<div style='height:3000px'></div><img loading=lazy src='{self.hang()[0]}'>"))
        said = f"{name} / 390 light: the page did not finish loading in 2 seconds (time ran out waiting for the images it puts off)"
        status, out, err = self.check("--site", d, "--widths", "390", "--schemes", "light", change=SHORT)
        self.assertEqual((status, out), (2, []), err)
        self.assertIn(said, err)
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        status, out, err = self.approve("--site", d, "--approved", top, "--widths", "390", "--schemes", "light", "--page", "/", change=SHORT)
        self.assertEqual((status, out), (2, []), err)
        for words in (said, "Nothing was written"):
            self.assertIn(words, err)
        self.assertFalse(os.path.exists(top))
        self.gone()

    @browser
    def test_a_picture_that_is_not_there_is_drawn_the_same_every_time(self):
        # One the page asks for at once and one it puts off, and the site has neither: that is how the page is.
        d, _ = self.site(page("<img src=/none.png alt=none><div style='height:3000px'></div><img loading=lazy src=/nor-this.png alt=none>"))
        _, how = self.approved(d, "/")
        for _ in range(3):
            self.assertEqual(self.check(*how), (0, [], ""))

    @browser
    def test_a_page_whose_frames_do_not_come_has_no_picture(self):
        # What a page does when its animations end is waited for by its frames. Where none comes (a machine too busy
        # to draw one; here, a page that has taken them away) a picture without it would be another picture, and a
        # difference that nothing in the page made: there is no picture.
        d, name = self.site(ENDING.replace("<script>", "<script>requestAnimationFrame = () => 0; ", 1))
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        status, out, err = self.approve("--site", d, "--approved", top, "--widths", "390", "--schemes", "light", "--page", "/", change="r.LOAD_S = 4")
        self.assertEqual((status, out), (2, []), err)
        self.assertIn(f"{name} / 390 light: the page did not finish loading in 4 seconds (time ran out looking at it)", err)
        self.assertFalse(os.path.exists(top))
        self.gone()

    @browser
    def test_a_page_too_large_for_a_picture_cannot_have_one(self):
        small = "r.WIDEST = 300"  # as if no picture wider than 300 px were read: every page here is drawn 390 wide
        d, name = self.site(block(50, 20))
        top, how = self.approved(d, "/")
        there = {f: self.read(f) for f in self.files(top) if os.path.isfile(f)}
        status, out, err = self.approve(*how, "--page", "/", change=small)
        self.assertEqual((status, out), (2, []), err)
        for words in (f"{name} / 390 light: the page is drawn 390 x 900 px", "more than 300 px wide", "Nothing was written"):
            self.assertIn(words, err)
        self.assertEqual({f: self.read(f) for f in self.files(top) if os.path.isfile(f)}, there)
        # A page with a picture of that size from before cannot be compared with it, and it is the page that is
        # said to be too large: making the picture again would not help.
        status, out, err = self.check(*how, change=small)
        self.assertEqual((status, out), (2, []), err)
        for words in (f"{name} / 390 light: the page is too large to compare with its approved picture {os.path.join(top, name, 'index--390--light.png')}",
                      "390 x 900 px", "more than 300 px wide", "remove its approved pictures"):
            self.assertIn(words, err)
        self.assertNotIn("Make the picture again", err)
        # A page that has grown past what is read is, like any page of another size, not the page that was approved.
        self.change(d, page(WIDE))
        status, out, _ = self.check(*how, change="r.WIDEST = 1000")
        self.assertEqual((status, out), (1, [f"{name} / 390 light: wider than the window: the page is 1610 px wider than the window: div#wide",
                                             f"{name} / 390 light: {DIFFERS}: the page is 2000 px wide and its approved picture 390 px: {name}/index--390--light.png"]))

    @browser
    def test_what_a_page_does_when_its_animations_end_is_in_its_picture(self):
        # Bringing a page to rest ends its animations, and the page is told so as if they had run out.
        d, _ = self.site(ENDING)
        shots = []
        for _ in range(4):
            b, base = self.draw(d)
            shots += [b.shot(base + "/", 390, "light") for _ in range(5)]
            b.close()
        first = render.read_png(shots[0])
        self.assertEqual([colour(first, 250, y) for y in (10, 30)], [RED, BLUE])  # both at their end
        self.assertEqual(({colour(first, 10, y) for y in (50, 70)}, colour(first, 10, 90)), ({GREEN, (255, 255, 0)}, WHITE))  # and both squares added
        self.assertEqual([s == shots[0] for s in shots], [True] * 20)

    @browser
    def test_a_page_that_leaves_before_it_has_loaded_has_no_picture(self):
        # As a page that only sends the browser on: how much of it is drawn before it leaves is chance.
        stub = page("<script>location.replace('/new/')</script><p>This page has moved.")
        d, name = self.site(block(50, 20), **{"new/index.html": FIXED, "old.html": stub})
        top, how = self.approved(d, "/")
        there = self.files(top)
        status, out, err = self.approve(*how, "--page", "/old.html")
        self.assertEqual((status, out), (2, []), err)
        for words in (f"{name} /old.html 390 light: the page leaves for another before it has loaded", "Approve the page it leads to", "Nothing was written"):
            self.assertIn(words, err)
        self.assertEqual(self.files(top), there)
        # A page that has a picture and becomes one of these differs from it, and what is said of it is not chance.
        self.change(d, stub)
        for _ in range(3):
            self.assertEqual(self.check(*how)[:2], (1, [f"{name} / 390 light: {DIFFERS}: the page now leaves for another before it has loaded, "
                                                        f"so there is nothing of it to compare: {name}/index--390--light.png"]))
        status, out, err = self.approve("--site", d, "--approved", top, "--all")
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("remove any picture there is of this one", err)

    @browser
    def test_a_page_is_its_own_approved_picture(self):
        d, name = self.site(FIXED, **{"capabilities/index.html": page(f"<p>{WORDS}</p>")})
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        status, out, err = self.approve("--site", d, "--page", "/capabilities/", "--approved", top)
        self.assertEqual((status, err), (0, ""))
        wrote = [os.path.join(top, name, f"capabilities--{width}--{scheme}.png") for width in (1440, 390) for scheme in ("light", "dark")] + [os.path.join(top, "BROWSER")]
        self.assertEqual(out, wrote)
        self.assertEqual(self.files(top), {os.path.join(top, name), *wrote})  # it goes into a project's repository: nothing else is put there
        self.assertRegex(self.read(top, "BROWSER").decode(), r"^\S*Chrom\w*/\d+\.[\d.]+\n$")
        self.assertEqual({self.read(f)[:8] for f in wrote[:-1]}, {PNG})
        self.gone()
        self.assertEqual(self.check("--site", d, "--approved", top), (0, [], ""))
        self.assertEqual(self.files(top), {os.path.join(top, name), *wrote})

    @browser
    def test_a_moved_block_differs(self):
        d, name = self.site(block(50, 20))
        _, how = self.approved(d, "/")
        self.change(d, block(250, 60))
        status, out, err = self.check(*how)
        self.assertEqual((status, err), (1, ""))
        # Two squares of 100 px, where it was and where it is, in a picture of 390 by 900: 20000 pixels of 351000.
        self.assertEqual(out, [f"{name} / 390 light: {DIFFERS}: 5.7% of the picture differs, within 50,20 300x140: {name}/index--390--light.png"])
        self.assertEqual(self.check(*how, "--tolerance", "5.6")[0], 1)
        self.assertEqual(self.check(*how, "--tolerance", "5.8"), (0, [], ""))

    @browser
    def test_a_taller_page_differs_by_its_height(self):
        tall = lambda px: page(f"<div style='height:{px}px'></div>")
        d, name = self.site(tall(1000))
        _, how = self.approved(d, "/")
        self.change(d, tall(1001))
        status, out, _ = self.check(*how, "--tolerance", "100")  # one px taller is not a share of the picture
        self.assertEqual((status, out), (1, [f"{name} / 390 light: {DIFFERS}: the page is 1001 px tall and its approved picture 1000 px: {name}/index--390--light.png"]))

    @browser
    def test_a_wider_page_differs_by_its_width(self):
        d, name = self.site(page("<div style='width:300px;height:10px'></div>"))
        _, how = self.approved(d, "/")
        self.change(d, page(WIDE))
        status, out, _ = self.check(*how, "--tolerance", "100")
        self.assertEqual((status, out), (1, [f"{name} / 390 light: wider than the window: the page is 1610 px wider than the window: div#wide",
                                             f"{name} / 390 light: {DIFFERS}: the page is 2000 px wide and its approved picture 390 px: {name}/index--390--light.png"]))

    @browser
    def test_a_small_difference_is_within_tolerance(self):
        d, name = self.site(block(7, 5, 1))
        _, how = self.approved(d, "/")
        self.change(d, block(7, 5, 1, "#00f"))
        self.assertEqual(self.check(*how), (0, [], ""))
        status, out, _ = self.check(*how, "--tolerance", "0")
        self.assertEqual((status, out), (1, [f"{name} / 390 light: {DIFFERS}: less than 0.1% of the picture differs, within 7,5 1x1: {name}/index--390--light.png"]))

    @browser
    def test_a_page_without_a_picture_is_not_compared(self):
        d, _ = self.site(block(50, 20), **{"other.html": block(50, 20)})
        top, how = self.approved(d, "/")
        self.change(d, **{"other.html": block(250, 60)})
        self.assertEqual(self.check(*how), (0, [], ""))
        # Nor is a page at a width it has no picture for, nor any page before the first picture is approved.
        self.change(d, block(250, 60))
        self.assertEqual(self.check("--site", d, "--approved", top, "--widths", "1440", "--schemes", "light,dark"), (0, [], ""))
        self.assertEqual(self.check("--site", d, "--approved", os.path.join(self.env.tmp, "none-yet")), (0, [], ""))
        self.assertEqual(self.check(*how)[0], 1)

    @browser
    def test_pictures_from_another_browser_cannot_be_checked(self):
        d, _ = self.site(block(50, 20))
        top, how = self.approved(d, "/")
        this = self.read(top, "BROWSER").decode().strip()
        self.change(d, block(250, 60))  # a difference to find, were they compared
        self.write(OTHER.encode() + b"\n", top, "BROWSER")
        status, out, err = self.check(*how)
        self.assertEqual((status, out), (2, []), err)
        for words in (f"made with {OTHER}", f"this is {this}", "approve --all"):
            self.assertIn(words, err)
        os.remove(os.path.join(top, "BROWSER"))
        status, out, err = self.check(*how)
        self.assertEqual((status, out), (2, []), err)
        for words in ("no BROWSER file", f"this is {this}", "approve --all"):
            self.assertIn(words, err)
        self.gone()

    @browser
    def test_approve_will_not_mix_browsers(self):
        d, name = self.site(block(50, 20), **{"b.html": block(50, 20)})
        top, how = self.approved(d, "/", "/b.html")
        pictures, record = [os.path.join(top, name, f"{page}--390--light.png") for page in ("b", "index")], os.path.join(top, "BROWSER")
        this, before = self.read(record), [self.read(p) for p in pictures]
        self.write(OTHER.encode() + b"\n", record)
        self.change(d, block(250, 60), **{"b.html": block(250, 60)})
        status, out, err = self.approve(*how, "--page", "/")
        self.assertEqual((status, out), (2, []), err)
        for words in (f"made with {OTHER}", f"this is {this.decode().strip()}", "approve --all", pictures[0]):
            self.assertIn(words, err)
        self.assertEqual([self.read(p) for p in pictures] + [self.read(record)], before + [OTHER.encode() + b"\n"])  # refused before anything was written
        self.assertEqual(self.approve("--site", d, "--approved", top, "--all"), (0, pictures + [record], ""))
        self.assertEqual(self.read(record), this)
        for p, was in zip(pictures, before):
            self.assertNotEqual(self.read(p), was)
        self.assertEqual(self.check(*how), (0, [], ""))
        # Where one page's pictures are all there is, making them again leaves none of the other browser's.
        top, how = self.approved(d, "/")
        self.write(OTHER.encode() + b"\n", top, "BROWSER")
        self.assertEqual(self.approve(*how, "--page", "/")[0], 0)
        self.assertEqual(self.read(top, "BROWSER"), this)
        # Pictures of a site that is not given, as one that is gone cannot be: it is named, with what to do about it.
        self.write(before[0], top, name, "index--390--light.png")
        os.mkdir(os.path.join(top, "closed"))
        self.write(before[0], top, "closed", "index--390--light.png")
        self.write(OTHER.encode() + b"\n", top, "BROWSER")
        status, out, err = self.approve("--site", d, "--approved", top, "--all")
        self.assertEqual((status, out), (2, []), err)
        for words in ("No --site was given for closed", f"remove its pictures ({os.path.join(top, 'closed')})"):
            self.assertIn(words, err)
        self.assertEqual((self.read(top, name, "index--390--light.png"), self.read(top, "BROWSER")), (before[0], OTHER.encode() + b"\n"))

    @browser
    def test_an_approve_that_fails_half_way_leaves_no_browser_named(self):
        # Two sites' pictures by another browser, and the second site's cannot be written. What is left is one
        # picture by each browser: under the other's name, a page would be compared with a picture that is not its.
        if not os.geteuid():
            self.skipTest("as root, nothing is kept from being written")
        (first, _), (second, name) = self.site(block(50, 20)), self.site(block(50, 20))
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        both, how = ("--site", first, "--site", second, "--approved", top), ("--widths", "390", "--schemes", "light")
        for d in (first, second):
            self.assertEqual(self.approve("--site", d, "--approved", top, *how, "--page", "/")[::2], (0, ""))
        self.write(OTHER.encode() + b"\n", top, "BROWSER")
        for d in (first, second):
            self.change(d, block(250, 60))
        kept = os.path.join(top, name, "index--390--light.png")
        self.addCleanup(os.chmod, os.path.dirname(kept), 0o755)
        os.chmod(kept, 0o444)
        os.chmod(os.path.dirname(kept), 0o555)
        status, out, err = self.approve(*both, "--all")
        self.assertEqual((status, out), (2, []), err)
        for words in (f"{kept} could not be written (Permission denied)", "half made: 1 of 2 were written", "no BROWSER file", "approve --all"):
            self.assertIn(words, err)
        self.assertFalse(os.path.exists(os.path.join(top, "BROWSER")))
        status, out, err = self.check(*both, *how)
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("no BROWSER file", err)
        os.chmod(os.path.dirname(kept), 0o755)
        os.chmod(kept, 0o644)
        self.assertEqual(self.approve(*both, "--all")[::2], (0, ""))
        self.assertEqual(self.check(*both, *how), (0, [], ""))

    @browser
    def test_an_approve_whose_reader_has_gone_writes_all_of_it(self):
        # As with `| head -1`: it is the printing that fails, and the pictures must not be half written for that.
        d, name = self.site(block(50, 20))
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        p = self.start("--site", d, "--approved", top, "--page", "/", command="approve")
        p.stdout.close()
        err = p.stderr.read()
        self.assertEqual(p.wait(timeout=60), 2, err)
        self.assertRegex(err, r"^team-render: every picture and BROWSER were written into \S+, but their names could not all be printed \(Broken pipe\)\. [^\n]*\n$")
        self.assertEqual(self.files(top), {os.path.join(top, f) for f in ("BROWSER", name, *(f"{name}/index--{w}--{s}.png" for w in (1440, 390) for s in ("light", "dark")))})
        self.assertEqual(self.check("--site", d, "--approved", top), (0, [], ""))
        self.gone()

    @browser
    def test_two_pages_with_one_picture_name_are_not_checked_against_it(self):
        d, name = self.site(**{"a/index.html": block(50, 20), "a.html": block(50, 20), "b.html": block(50, 20)})
        top, how = self.approved(d, "/b.html")
        self.assertEqual(self.check(*how), (0, [], ""))  # no picture has their name: there is nothing to mistake
        self.write(self.read(top, name, "b--390--light.png"), top, name, "a--390--light.png")
        for env in ({}, {"AUTO_TEAM_CHROME": "/nonexistent"}):  # it is known before there is a browser to load a page
            status, out, err = self.check(*how, **env)
            self.assertEqual((status, out), (2, []), err)
            for words in (f"{name}: the pages /a.html and /a/ have one picture name between them (a--<width>--<scheme>.png)", os.path.join(top, name), "remove those pictures"):
                self.assertIn(words, err)

    @browser
    def test_both_pictures_are_kept_for_a_difference(self):
        d, name = self.site(block(50, 20))
        top, how = self.approved(d, "/")
        self.change(d, block(250, 60))
        out = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "pictures")
        self.assertEqual(self.check(*how, "--out", out)[0], 1)
        self.assertEqual(sorted(os.listdir(out)), [f"{name}--index--390--light--approved.png", f"{name}--index--390--light.png"])
        self.assertEqual(self.read(out, f"{name}--index--390--light--approved.png"), self.read(top, name, "index--390--light.png"))
        drawn = render.read_png(self.read(out, f"{name}--index--390--light.png"))
        self.assertEqual([colour(drawn, x, y) for x, y in ((60, 30), (260, 70))], [WHITE, RED])

    @browser
    def test_an_approved_picture_that_cannot_be_read_is_reported(self):
        d, name = self.site(block(50, 20))
        top, how = self.approved(d, "/")
        self.write(self.read(top, name, "index--390--light.png")[:200], top, name, "index--390--light.png")
        status, out, err = self.check(*how)
        self.assertEqual((status, out), (2, []), err)
        for words in (f"{name} / 390 light: ", f"{name}/index--390--light.png", "cut short or damaged",
                      f"team-render.py approve --site {d}={name} --page / --approved {top} --widths 390 --schemes light"):  # as it can be run
            self.assertIn(words, err)
        self.assertEqual(self.approve("--site", f"{d}={name}", "--page", "/", "--approved", top, "--widths", "390", "--schemes", "light")[0], 0)
        self.assertEqual(self.check(*how), (0, [], ""))

    def test_approve_names_the_pages_a_site_has(self):
        d, _ = self.site(FIXED, **{"capabilities/index.html": FIXED, "404.html": FIXED})
        top = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "approved")
        for asked in ("/capabilites/", "capabilities", "/capabilities/index.html"):
            status, out, err = self.approve("--site", d, "--approved", top, "--page", asked)
            self.assertEqual((status, out), (2, []), err)
            self.assertIn(f"--page {asked}", err)
            self.assertIn("/, /404.html, /capabilities/", err)
        self.assertFalse(os.path.exists(top))

    def test_approve_all_makes_only_pictures_of_pages_that_are_there(self):
        d, name = self.site(FIXED, **{"a/index.html": FIXED, "a.html": FIXED})
        top = tempfile.mkdtemp(dir=self.env.tmp)
        status, out, err = self.approve("--site", d, "--approved", top, "--all")
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("--page", err)  # there is none to make again: the first is made with --page
        os.mkdir(os.path.join(top, name))
        # A picture of a page that is gone and a file that is no page's picture: both are named at once, with what
        # to do about them.
        stale = [os.path.join(top, name, f) for f in ("gone--1440--dark.png", "gone--390--light.png", "notes.png")]
        for f in stale:
            self.write(b"", f)
        status, out, err = self.approve("--site", d, "--approved", top, "--all")
        self.assertEqual((status, out), (2, []), err)
        for words in (", ".join(stale), f"--site {d}", "/, /a.html, /a/", "Remove each file whose page is gone", "give that site's", "Nothing was written"):
            self.assertIn(words, err)
        for f in stale:
            os.remove(f)
        # And a picture that two pages would share.
        self.write(b"", top, name, "a--390--light.png")
        status, out, err = self.approve("--site", d, "--approved", top, "--all")
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("the pages /a.html and /a/ have one picture name between them (a--<width>--<scheme>.png)", err)
        os.remove(os.path.join(top, name, "a--390--light.png"))
        status, out, err = self.approve("--site", d, "--approved", top, "--page", "/a/")
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("/a.html and /a/", err)

    # --- when it cannot run

    def test_a_site_with_no_page_cannot_be_checked(self):
        empty, missing = tempfile.mkdtemp(dir=self.env.tmp), os.path.join(self.env.tmp, "not-built")
        os.makedirs(os.path.join(empty, "assets"))
        for d in (empty, missing, f"{missing}=shop"):
            status, out, err = self.check("--site", self.site(FIXED)[0], "--site", d)
            self.assertEqual((status, out), (2, []), err)
            self.assertIn(d.split("=")[0], err)

    def test_no_browser_says_how_to_get_one(self):
        d, nothing = self.site(BROKEN)[0], tempfile.mkdtemp(dir=self.env.tmp)
        for named, env in (("/nonexistent", {"AUTO_TEAM_CHROME": "/nonexistent"}), ("", {"AUTO_TEAM_CHROME": "", "PATH": nothing})):
            status, out, err = self.check("--site", d, **env)
            self.assertEqual((status, out), (2, []), err)
            for words in (named, *HOW):
                self.assertIn(words, err)
            self.assertNotIn("`", err)  # the line is passed on in a shell command

    def test_browser_says_which_one_is_used(self):
        """`team-render.py browser`, which doctor asks before a team starts: the path and the version, or how to get one."""
        nothing = tempfile.mkdtemp(dir=self.env.tmp)
        for named, env in (("/nonexistent", {"AUTO_TEAM_CHROME": "/nonexistent"}), ("", {"AUTO_TEAM_CHROME": "", "PATH": nothing})):
            status, out, err = self.tool("browser", **env)
            self.assertEqual((status, out), (2, []), err)
            for words in (named, *HOW):
                self.assertIn(words, err)
        # One that is there and does not start is none either.
        status, out, err = self.tool("browser", AUTO_TEAM_CHROME=shutil.which("true"))
        self.assertEqual((status, out), (2, []), err)
        self.assertEqual(self.tool("browser", "--site", nothing)[0], 2)
        if BROWSER:
            status, (line,), err = self.tool("browser")
            self.assertEqual((status, err), (0, ""))
            self.assertRegex(line, rf"^{re.escape(BROWSER)} \S+/[\d.]+$")
        self.gone()

    def test_what_the_machine_refuses_is_reported(self):
        full, busy = OSError(28, "No space left on device"), OSError(98, "Address already in use")
        kept = set(glob.glob(os.path.join(tempfile.gettempdir(), "team-render-*")))
        for where, what in ((render.tempfile, "mkdtemp"), (render.os, "pipe"), (render.subprocess, "Popen")):
            with self.subTest(what), mock.patch.object(where, what, side_effect=full), self.assertRaises(render.CannotRun) as e:
                render.Browser(shutil.which("true"))
            self.assertRegex(str(e.exception), r"could not be started \(No space left on device\)\. .*TMPDIR")
        self.assertEqual(set(glob.glob(os.path.join(tempfile.gettempdir(), "team-render-*"))) - kept, set())
        with mock.patch.object(render, "Quiet", side_effect=busy), self.assertRaises(render.CannotRun) as e:
            render.serve(self.site(FIXED)[0])
        self.assertRegex(str(e.exception), r"could not be served .*\(Address already in use\)\. .*run the check again")

    def test_a_fault_in_the_check_is_one_line_and_blames_no_page(self):
        status, out, err = self.check("--site", self.site(BROKEN)[0], change="r.pages = lambda d: {}['pages']")
        self.assertEqual((status, out), (2, []))
        self.assertRegex(err, r"^team-render: the check itself failed \(KeyError: 'pages', team-render\.py:\d+\); this is a fault in the check, "
                              r"not in the pages: run it again, and report it if it repeats\n$")

    @browser
    def test_a_page_the_browser_cannot_get_is_reported(self):
        # The site's server is gone before its first page is asked for.
        gone = "served = r.serve\ndef serve(d):\n    base, server = served(d)\n    server.shutdown()\n    server.server_close()\n    return base, server\nr.serve = serve"
        d, name = self.site(BROKEN)
        status, out, err = self.check("--site", d, "--widths", "390", "--schemes", "light", change=gone)
        self.assertEqual((status, out), (2, []), err)
        self.assertIn(f"{name} / 390 light: the page could not be loaded (net::ERR_CONNECTION_REFUSED)", err)
        self.gone()

    @browser
    def test_a_picture_that_cannot_be_kept_does_not_lose_the_findings(self):
        d, name = self.site(BROKEN)
        status, out, err = self.check("--site", d, "--widths", "1440", "--schemes", "light", "--out", os.path.join(d, "index.html"))
        self.assertEqual((status, out), (2, [f"{name} / 1440 light: squeezed text: {SQUEEZED} 0 px wide: li.net > div.body > p {FIRST}"]), err)
        self.assertIn(f"{name}--index--1440--light.png could not be written", err)

    def test_a_program_that_is_no_browser_is_reported(self):
        true = shutil.which("true")
        status, out, err = self.check("--site", self.site(BROKEN)[0], AUTO_TEAM_CHROME=true)
        self.assertEqual((status, out), (2, []), err)
        for words in (true, "ended as it started", *HOW):
            self.assertIn(words, err)
        self.gone()

    @browser
    def test_the_users_font_settings_still_decide_how_text_is_drawn(self):
        # The browser is given a place of its own for what it would keep in the home directory, which is also where
        # font settings are read from. With every typeface set to the monospaced one, a line of narrow letters grows.
        def over(family, **env):
            d, _ = self.site(page(f"<p style='font:40px {family};white-space:nowrap;margin:0'>{'i' * 60}</p>"))
            status, out, err = self.check("--site", d, "--widths", "320", "--schemes", "light", **env)
            self.assertEqual((status, len(out)), (1, 1), err)
            return int(out[0].split("the page is ")[1].split(" px")[0])

        if over("serif") == over("monospace"):
            self.skipTest("this machine draws serif and monospace alike")
        settings = os.path.join(self.env.home, ".config/fontconfig")
        self.addCleanup(shutil.rmtree, settings)
        os.makedirs(settings)
        with open(os.path.join(settings, "fonts.conf"), "w") as f:
            f.write('<?xml version="1.0"?><fontconfig><match target="pattern"><edit name="family" mode="assign" binding="strong">'
                    "<string>monospace</string></edit></match></fontconfig>")
        for build in BUILDS:
            with self.subTest(build):
                self.assertEqual(over("serif", AUTO_TEAM_CHROME=build), over("monospace", AUTO_TEAM_CHROME=build))

    @browser
    def test_the_users_own_fonts_are_drawn_and_not_read_again_each_run(self):
        # A font in the home directory, of a family that is nowhere else. What is learnt of a directory of fonts is
        # kept under the directory's name: shown to the browser under a name that changes, it would be read again
        # at every run and leave one more file in ~/.cache each time.
        font = next(filter(None, map(renamed, sorted(glob.glob("/usr/share/fonts/**/*.[ot]tf", recursive=True)))), None)
        if not font:
            self.skipTest("no TrueType font under /usr/share/fonts to stand for one of the user's own")
        fonts, text = os.path.join(self.env.home, ".local/share/fonts"), "Sphinx of black quartz, judge my vow 0123456789"
        self.addCleanup(shutil.rmtree, fonts, True)
        # Without the font the text is drawn in the family named after it: in one of the two, that is another font.
        d, _ = self.site(**{f"{g}.html": page(f"<p style=\"font:40px '{font[1]}', {g};white-space:nowrap;margin:0\">{text}</p>") for g in ("serif", "monospace")})

        def drawn(build):
            out = tempfile.mkdtemp(dir=self.env.tmp)
            self.assertEqual(self.check("--site", d, "--widths", "320", "--schemes", "light", "--out", out, AUTO_TEAM_CHROME=build)[0], 1)
            return [self.read(out, f) for f in sorted(os.listdir(out))]

        for build in BUILDS:
            with self.subTest(build):
                shutil.rmtree(fonts, True)
                without = drawn(build)
                os.makedirs(fonts)
                self.write(font[0], fonts, "own.ttf")
                with_it = drawn(build)
                self.assertEqual(len(with_it), 2)
                self.assertNotEqual(with_it, without)
                home = self.files(self.env.home)
                self.assertEqual(drawn(build), with_it)
                self.assertEqual(self.files(self.env.home) - home, set())

    @browser
    def test_the_users_fonts_are_found_where_the_locale_cannot_say_their_path(self):
        # The browser's font settings name the user's own fonts by their path. A home with a letter that this
        # locale has no way to write (plain ASCII here, as C is to a Python that is told not to make it UTF-8).
        font = next(filter(None, map(renamed, sorted(glob.glob("/usr/share/fonts/**/*.[ot]tf", recursive=True)))), None)
        if not font:
            self.skipTest("no TrueType font under /usr/share/fonts to stand for one of the user's own")
        home = os.path.join(tempfile.mkdtemp(dir=self.env.tmp), "Zo\u00eb")
        fonts, plain = os.path.join(home, ".local/share/fonts"), {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}
        d, _ = self.site(**{f"{g}.html": page(f"<p style=\"font:40px '{font[1]}', {g};white-space:nowrap;margin:0\">Sphinx of black quartz, judge my vow</p>")
                            for g in ("serif", "monospace")})

        def drawn():
            out = tempfile.mkdtemp(dir=self.env.tmp)
            status, _, err = self.check("--site", d, "--widths", "320", "--schemes", "light", "--out", out, HOME=home, **plain)
            self.assertEqual((status, err), (1, ""))
            return [self.read(out, f) for f in sorted(os.listdir(out))]

        os.makedirs(home)
        without = drawn()
        os.makedirs(fonts)
        self.write(font[0], fonts, "own.ttf")
        self.assertNotEqual(drawn(), without)

    @browser
    def test_a_page_that_never_loads_is_reported(self):
        never = {"picture": f"<img src='{self.hang()[0]}'>", "script": "<script>for (;;) {}</script>"}
        for what, body in never.items():
            with self.subTest(what):
                d, name = self.site(FIXED, **{"slow.html": page(body)})
                t0 = time.time()
                status, out, err = self.check("--site", d, "--widths", "390", "--schemes", "light", change=SHORT)
                self.assertEqual((status, out), (2, []), err)
                self.assertIn(f"{name} /slow.html 390 light: the page did not finish loading in 2 seconds", err)
                self.assertLess(time.time() - t0, 20)
                self.gone()

    @browser
    def test_the_browser_is_gone_when_check_ends(self):
        # With each kind of browser there is here: a full Chrome starts a crash reporter outside its own group of
        # processes and would keep its reports in the home directory.
        found, never = self.site(BROKEN, **{"fine.html": FIXED})[0], self.site(page(f"<img src='{self.hang()[0]}'>"))[0]
        for build in BUILDS:
            with self.subTest(build):
                home = self.files(self.env.home)
                self.assertEqual(self.check("--site", found, "--out", os.path.join(self.env.tmp, "kept"), AUTO_TEAM_CHROME=build)[0], 1)
                self.gone()
                self.assertEqual(self.check("--site", never, change=SHORT, AUTO_TEAM_CHROME=build)[0], 2)
                self.gone()
                self.assertEqual(self.files(self.env.home) - home, set())

    def test_what_has_ended_and_nothing_collects_is_not_waited_for(self):
        # A "browser" that ends at once and leaves in its group of processes one that will end with the group but
        # that its parent, which has left the group, never collects: as it is for every process the browser starts
        # where nothing collects the orphaned (a container without an init). It stays in the table for good.
        d = tempfile.mkdtemp(dir=self.env.tmp)
        ready, fake = os.path.join(d, "ready"), os.path.join(d, "browser")
        parent = (f"import os, time\nos.closerange(3, 64)\nif os.fork():\n    os.setsid()\n    open({ready!r}, 'w').close()\n"
                  "time.sleep(300)")
        with open(fake, "w") as f:
            f.write(f"#!/bin/bash\n{shlex.quote(sys.executable)} -c {shlex.quote(parent)} >/dev/null 2>&1 &\n"
                    f"until [ -e {shlex.quote(ready)} ]; do sleep 0.05; done\n")
        os.chmod(fake, 0o755)
        t0 = time.time()
        status, out, err = self.check("--site", self.site(FIXED)[0], change="r.SWEEP_S = 60", AUTO_TEAM_CHROME=fake)
        took, parents = time.time() - t0, self.left()
        ended = []
        for stat in glob.glob("/proc/[0-9]*/stat"):
            try:
                with open(stat) as f:
                    state, of = f.read().rpartition(")")[2].split()[:2]
                ended += [int(of)] if state == "Z" else []
            except OSError:
                pass
        for pid in parents:
            os.kill(pid, signal.SIGKILL)
        self.assertEqual((status, out), (2, []), err)
        self.assertIn("ended as it started", err)
        self.assertEqual([ended.count(pid) for pid in parents], [1], parents)  # it was as described
        self.assertLess(took, 30)

    def test_only_a_proc_that_is_this_ones_own_is_read(self):
        self.assertIn(os.getpid(), dict(render.processes("cmdline")))
        with mock.patch.object(render.os, "readlink", return_value="1"):  # as in a container that was given its host's
            self.assertEqual(render.processes("cmdline"), [])

    @browser
    def test_a_reader_that_has_gone_ends_the_check_quietly(self):
        # As with `| head -1`: the first finding is read, and then there is nobody for the second.
        d, name = self.site(**{"a.html": page(NARROW), "b.html": page(f"<img src='{self.late(1.5)}'>")})
        p = self.start("--site", d, "--widths", "390", "--schemes", "light")
        first = p.stdout.readline()
        p.stdout.close()
        err = p.stderr.read()
        self.assertEqual((p.wait(timeout=60), first), (2, f"{name} /a.html 390 light: squeezed text: {SQUEEZED} 40 px wide: div.col {FIRST}\n"), err)
        self.assertRegex(err, r"^team-render: \S+ /b\.html 390 light: the findings could not be printed \(Broken pipe\), so the check stopped there\. [^\n]*\n$")
        self.gone()

    @browser
    def test_a_browser_that_dies_is_reported(self):
        url, asked = self.hang()
        d, name = self.site(page(f"<img src='{url}'>"))
        p = self.start("--site", d, "--widths", "390", "--schemes", "light")
        asked()  # the page is being loaded
        main = [pid for pid, cmd in self.left().items() if "--remote-debugging-pipe" in cmd and "--type=" not in cmd]
        self.assertEqual(len(main), 1, self.left())
        os.kill(main[0], signal.SIGKILL)
        out, err = p.communicate(timeout=30)
        self.assertEqual((p.returncode, out), (2, ""), err)
        self.assertIn(f"{name} / 390 light: the browser ended", err)
        self.assertNotIn("Traceback", err)
        self.gone()

    @browser
    def test_a_check_that_is_ended_takes_its_browser_with_it(self):
        # As the time limit of a landing would end it, a terminal that closes, or Ctrl-C.
        for how in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            if signal.getsignal(how) == signal.SIG_IGN:
                continue  # ignored by whoever started the tests, and so by what they start
            with self.subTest(how.name):
                url, asked = self.hang()
                p = self.start("--site", self.site(page(f"<img src='{url}'>"))[0])
                asked()
                self.assertTrue(self.left())
                p.send_signal(how)
                out, err = p.communicate(timeout=30)
                self.assertEqual((p.returncode, out, err), (128 + how, "", ""))
                self.gone()

    def test_bad_arguments(self):
        d = self.site(FIXED)[0]
        for args in (["--site", d, "--widths", "wide"], ["--site", d, "--widths", "0"], ["--site", d, "--schemes", "pink"],
                     ["--site", d, "--colour", "red"], []):
            status, out, err = self.check(*args)
            self.assertEqual((status, out), (2, []), args)
            self.assertIn(USAGE, err)
            # A landing gives the last line as the reason, so that is where it says what is wrong.
            self.assertTrue(err.splitlines()[-1].startswith("team-render: "), err)
        # What a pattern becomes in the shell: one --site and stray words.
        status, out, err = self.check("--site", d, d + "-b", d + "-c")
        self.assertEqual((status, out), (2, []))
        last = err.splitlines()[-1]
        self.assertTrue(last.startswith("team-render: each site needs its own --site"), last)
        self.assertTrue(last.endswith(f"unrecognized arguments: {d}-b {d}-c"), last)
        self.assertTrue(self.check("--site", d, "--colour", "red")[2].endswith("\nteam-render: unrecognized arguments: --colour red\n"))
        self.assertTrue(self.tool("browser", d)[2].endswith(f"\nteam-render: unrecognized arguments: {d}\n"))
        r = self.env.sh(sys.executable, "-B", SCRIPT, "measure", "--site", d, check=False)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn(USAGE, r.stderr)
        for args in (["--site", d, "--tolerance", "-1"], ["--site", d, "--tolerance", "101"], ["--site", d, "--tolerance", "some"],
                     ["--site", d, "--page", "/"], ["--site", d, "--all"]):
            status, out, err = self.check(*args)
            self.assertEqual((status, out), (2, []), args)
            self.assertIn(USAGE, err)
        top = tempfile.mkdtemp(dir=self.env.tmp)
        for args in (["--site", d, "--page", "/"], ["--site", d, "--approved", top], ["--approved", top, "--page", "/"],
                     ["--site", d, "--approved", top, "--page", "/", "--all"], ["--site", d, "--approved", top, "--all", "--widths", "390"],
                     ["--site", d, "--approved", top, "--all", "--schemes", "dark"], ["--site", d, "--approved", top, "--page", "/", "--tolerance", "1"],
                     ["--site", d, "--approved", top, "--page", "/", "--out", top]):
            status, out, err = self.approve(*args)
            self.assertEqual((status, out), (2, []), args)
            self.assertIn(USAGE, err)
        self.assertEqual(os.listdir(top), [])

    def test_the_browser_is_looked_for_in_order(self):
        home, on_path = tempfile.mkdtemp(dir=self.env.tmp), tempfile.mkdtemp(dir=self.env.tmp)

        def program(*parts):
            path = os.path.join(*parts)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(path, 0o755)
            return path

        kept = os.path.join(home, ".cache/ms-playwright")
        program(kept, "chromium-999/chrome-linux/chrome")
        newest = program(kept, "chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell")
        with mock.patch.dict(os.environ, {"HOME": home, "PATH": on_path}):
            os.environ.pop("AUTO_TEAM_CHROME", None)
            self.assertEqual(render.find_browser(), newest)
            for name in ("google-chrome", "chromium"):  # the second comes before the first in the order
                found = program(on_path, name)
                self.assertEqual(render.find_browser(), found)
            os.environ["AUTO_TEAM_CHROME"] = "/not/there/chrome"
            self.assertEqual(render.find_browser(), "/not/there/chrome")
            os.environ.update(AUTO_TEAM_CHROME="", HOME=on_path, PATH=home)
            self.assertIsNone(render.find_browser())


if __name__ == "__main__":
    unittest.main()
