# Page Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An item that changes what users see cannot land while a page it could affect is drawn wider than the window, has text squeezed to about one word a line, or differs from the picture the operator approved for it.

**Architecture:** `team-render.py` is a self-contained checker: it serves each built site from its directory, drives a headless Chromium over its debugging pipe with Python's standard library, measures every page and prints findings. `auto-team.sh` runs the project's `@render` command where the fast gate runs (`T land`, `T land-batch`, `land-commit`) when the merged diff touches `@render-paths`, and treats findings as a gate failure. `@protect` keeps agents from changing the approved pictures or the check.

**Tech Stack:** Python 3 standard library (`subprocess`, `json`, `http.server`, `zlib`, `struct`), a Chromium or Chrome binary, bash 5, `unittest` with `tests/harness.py`.

**Spec:** `docs/superpowers/specs/2026-12-24-rendered-page-review-design.md`

## Global Constraints

- No new dependencies. Python: standard library only. The browser is found, never installed.
- `team-render.py check` exit status: 0 no finding, 1 findings, 2 it could not run. Findings go to stdout, one per line; why it could not run goes to stderr and says what to do.
- A finding line is written for the agent who must fix it: `<site> <page> <width> <scheme>: <check>: <what>: <where> "<first words>"`.
- Check names, verbatim: `wider than the window`, `squeezed text`, `differs from its approved picture`.
- Squeezed text: an element's own text of four words or more drawn on four lines or more that the browser wrapped (line breaks the author wrote, `<br>` or kept newlines, are not counted towards the four) with 1.25 words a line or fewer. Tables are left out. Text that is clipped, off the page or transparent is not measured.
- Wider than the window: only when a user could scroll the page sideways; a page whose root cuts off what sticks out (`overflow-x: hidden` or `clip` on `html` or `body`) is not a finding.
- At a landing: exit 1 from `@render` is a gate failure (narrowed down, the item at fault named); any other non-zero exit or the time limit is "could not run" (nothing lands from `@render-paths`, no item blamed, recorded in `<git-common-dir>/auto-team/render-failed`).
- A roster without `@render` and `@protect` behaves exactly as before.
- Every message to the operator or an agent says what happened and what to do next, in plain words. `ok` / `warn` / `FAIL` lines name the check first.
- Tests run in `tests/harness.py`'s `Env`; browser tests are skipped with a clear message where no browser is found. Nothing reaches the network.
- Never edit `/work/src/Auto-OMP` in place; a live team runs from it.

## Review Focus

1. **A page whose scripts never settle or that never fires `load`:** `check` must end with status 2 naming the page within the limit, never hang a landing. (Task 1: `test_a_page_that_never_loads_is_reported`.)
2. **The browser dies or is missing mid-run:** status 2 with what to do, no traceback, no orphaned browser process. (Task 1: `test_no_browser_says_how_to_get_one`, `test_the_browser_is_gone_when_check_ends`.)
3. **A site directory with hundreds of pages or none:** none is status 2; many must not open a tab per page at once. (Task 1: `test_a_site_with_no_page_cannot_be_checked`.)
4. **`@render` exits 1 for the whole group but 0 for each half** (a finding that needs two items together): the landing must end, not loop. (Task 3: `test_a_finding_only_the_whole_group_has_stops_the_landing`.)
5. **The render command leaves files in the landing checkout** (pictures, build output): the landing must still move `main` to exactly the merge commit and leave the gatekeeper's worktree usable. (Task 3: `test_what_the_command_leaves_behind_does_not_land`.)

---

## File Structure

| File | Responsibility |
|---|---|
| `team-render.py` (new) | the checker: find the browser, serve sites, drive pages, the three checks, PNG reading and comparing, `check` and `approve` |
| `auto-team.sh` | `@render`, `@render-paths`, `@protect`; `render_check` at `land`, `land-batch`, `land-commit`; the refusals in `submit`, `land`, `land-batch`; goal text; `doctor` lines; the pilot's archive step; header comment |
| `team-state.py` | the alert for `render-failed` |
| `tests/test_render.py` (new) | the checker on small HTML fixtures |
| `tests/test_render_gate.py` (new) | the landing step and `@protect`, with a render command that is a small script |
| `README.md` | "Checking the drawn pages" |

---

### Task 1: `team-render.py check` with the two measured checks

**Files:**
- Create: `team-render.py` (executable), `tests/test_render.py`

**Interfaces:**
- Produces: `find_browser() -> str | None`: `$AUTO_TEAM_CHROME` if set (returned as is, even if missing, so the error names it); else the first of `chromium`, `chromium-browser`, `google-chrome`, `google-chrome-stable`, `chrome` on `PATH`; else the newest `chrome-headless-shell` or `chrome` under `~/.cache/ms-playwright/chromium*`.
- Produces: `class Browser(path)` with `version() -> str`, `measure(url, width, scheme) -> list[dict]` (keys `check`, `what`, `where`, `text`), `shot(url, width, scheme) -> bytes` (PNG of the whole page), `close()`. It is a context manager. One tab at a time.
- Produces: `class CannotRun(Exception)`: its text is the stderr message; `main` turns it into exit status 2.
- Produces: `pages(site_dir) -> list[str]`: every `.html` file as a browser addresses it, sorted: `index.html` gives its directory with a trailing slash (`/`, `/capabilities/`), any other gives `/name.html`.
- Produces: `serve(site_dir) -> (base_url, server)`: a quiet `ThreadingHTTPServer` on `127.0.0.1` port 0; unknown paths answer 404 with `404.html` if the site has one.
- Produces: `label(site_dir) -> str`: the directory's name, or its parent's name when the name is `dist` (`sites/recreation/dist` is `recreation`). `--site DIR=NAME` overrides it.
- Produces CLI: `team-render.py check --site DIR[=NAME] [--site ...] [--widths 1440,390] [--schemes light,dark] [--out DIR]` (Task 2 adds `--approved` and `--tolerance`).
- Produces: `FINDING = "{site} {page} {width} {scheme}: {check}: {what}: {where} \"{text}\""`.

The browser is driven as the throwaway script in `dev-box:/tmp/ms-trial/spike.py` does (read it: it works, and its JavaScript is the starting point). The parts that matter:

```python
# The debugging pipe: the browser reads commands on its fd 3 and writes answers on fd 4, each a JSON
# object ended by a NUL byte. No port, no websocket.
r1, w1 = os.pipe(); r2, w2 = os.pipe()
proc = subprocess.Popen(["bash", "-c", 'exec "$0" "$@" 3<&%d 4>&%d' % (r1, w2), path, "--headless", "--no-sandbox",
                         "--hide-scrollbars", "--force-color-profile=srgb", "--remote-debugging-pipe", "about:blank"],
                        pass_fds=(r1, w2), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
```

Per page: `Target.createTarget`, `Target.attachToTarget` (`flatten: true`), `Emulation.setDeviceMetricsOverride` (`width`, height 900, scale 1), `Emulation.setEmulatedMedia` (`prefers-color-scheme`), `Page.enable`, `Page.navigate`, wait for `Page.loadEventFired`, `Runtime.evaluate` of `document.fonts.ready` with `awaitPromise`, `Runtime.evaluate` of the checks with `returnByValue`, `Target.closeTarget`. Every wait has a deadline (15 s per page in all, by `select` on the pipe); past it, `CannotRun("<page> did not finish loading in 15 seconds ...")`. `Page.navigate` answering with `errorText` is also `CannotRun`. A read of 0 bytes from the pipe is `CannotRun("the browser ended ...")`.

The checks, in the page:

1. **wider than the window:** `document.documentElement.scrollWidth > clientWidth + 1`. `where` is the visible element whose right edge reaches furthest past the window and that has no ancestor with `overflow-x` `auto` or `scroll`; `what` is `the page is N px wider than the window`.
2. **squeezed text:** for every element not inside `table`, `svg`, `script`, `style`, `noscript`, whose own text nodes hold four words or more: take a `Range` over the element's contents, count the distinct `top` values of its client rects that have a width (the lines), and the words of `innerText`. A finding when lines >= 4 and words / lines <= 1.25. Whether the element is shown is decided from computed style (`display`, `visibility`, `opacity`) and from the range's rects, **not** from the element's own box: the paragraphs that broke recreationlabs.uk had boxes 0 px wide with their text spilling out, and the spike missed them for that reason. `what` is `N words on M lines in a column W px wide`.

`where` is up to three ancestors joined by ` > `, each `tag#id` or `tag.class.class`. `text` is the first 45 characters of the element's text, then `...` if cut.

`--out DIR`: for each page, width and scheme with a finding, write `DIR/<site>--<slug>--<width>--<scheme>.png`, where slug is the page path with slashes as dashes (`/` is `index`, `/capabilities/` is `capabilities`, `/a/b.html` is `a-b`).

`main` checks every site, page, width and scheme, prints every finding, and ends with 1 if there was one. A `--site` that is not a directory or holds no `.html` file, a `--widths` or `--schemes` it cannot read, or no browser: status 2 before any page is loaded. The no-browser message names the two ways to get one: `npx playwright install chromium`, or `AUTO_TEAM_CHROME=<path to a Chromium or Chrome>`.

- [ ] **Step 1: Write the failing tests** in `tests/test_render.py`

The module loads `team-render.py` with `importlib` (as `tests/test_lint.py` loads `team-backlog.py`), finds the browser once, and decorates the browser tests with `unittest.skipUnless(BROWSER, "no Chromium or Chrome found: npx playwright install chromium, or set AUTO_TEAM_CHROME")`. A helper `site(self, **files)` writes files into a temporary directory and returns it; `check(self, *args)` runs the script as a subprocess and returns `(status, stdout lines, stderr)`.

Fixtures are a few lines each. The collapsed column, which is the bug this exists for:

```python
BROKEN = """<!doctype html><meta charset=utf-8><style>
.net{display:grid;grid-template-columns:200px min-content} .net p{margin:0;min-width:0;width:0}
</style><ul><li class=net><h2>Binaries</h2><div class=body><p>Static and dynamic analysis of binaries, including file formats and tooling.</p></div></li></ul>"""
FIXED = BROKEN.replace("min-content", "1fr").replace(";width:0", "")
```

Tests (each named for what it proves):

- `test_a_column_collapsed_to_one_word_is_found`: `BROKEN` at 1440 gives status 1 and one line that starts `<site> / 1440 light: squeezed text: ` and names `p` and `"Static and dynamic analysis`; the words and lines in it are numbers with lines >= 4.
- `test_the_same_page_with_room_is_clean`: `FIXED` gives status 0 and no output.
- `test_a_box_of_no_width_with_its_text_spilling_is_still_found`: the paragraph in `BROKEN` has `width:0`; assert the finding's column width is `0 px` (this is the spike's miss).
- `test_a_narrow_table_cell_is_a_choice`: the same words in a `td` 40 px wide: status 0.
- `test_text_that_is_not_shown_is_not_measured`: the collapsed paragraph under `display:none`, and under `visibility:hidden`: status 0.
- `test_a_block_wider_than_the_window_is_found`: a `div` of `width:2000px` at 390: status 1, `wider than the window`, the `div` named, the excess in px.
- `test_a_wide_block_inside_something_that_scrolls_is_fine`: the same `div` inside `overflow-x:auto`: status 0.
- `test_only_the_scheme_that_overflows_is_named`: a block that is 2000 px wide only under `@media (prefers-color-scheme: dark)`: with `--schemes light,dark` the only finding line is the `dark` one.
- `test_every_page_and_width_is_checked`: a site with `index.html` (clean), `a/index.html` (broken), `b.html` (clean), widths `1440,390`: findings name `/a/` only, at the widths where it is squeezed; `pages()` returns `["/", "/a/", "/b.html"]`.
- `test_sites_are_named_after_their_directory`: `label("x/sites/recreation/dist") == "recreation"`, `label("x/out") == "out"`, and `--site DIR=shop` prints `shop`.
- `test_pictures_of_pages_with_a_finding`: with `--out`, exactly one PNG, named `<site>--index--1440--light.png`, starting with the PNG signature; a clean run leaves the directory empty.
- `test_a_site_with_no_page_cannot_be_checked`: an empty directory and a missing one: status 2, stderr names the directory, stdout empty.
- `test_no_browser_says_how_to_get_one`: `AUTO_TEAM_CHROME=/nonexistent`: status 2, stderr has `npx playwright install chromium` and `AUTO_TEAM_CHROME`, no `Traceback`. (Not a browser test: it must run everywhere.)
- `test_a_page_that_never_loads_is_reported`: a page with `<img src="/hang">` served by a test server that never answers `/hang` (use the module's `serve` with a handler subclass, or a raw socket that accepts and holds), with the per-page limit lowered through a module constant the test sets (`LOAD_S`): status 2 within a few seconds, stderr names the page.
- `test_the_browser_is_gone_when_check_ends`: after a run that found something and after one that could not run, no process whose command line holds this test's temporary profile or the browser path started by it is left (compare `pgrep -f` on the browser path before and after, allowing for other tests).
- `test_bad_arguments`: `--widths wide`, no `--site`: status 2 and a usage line.

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_render`
Expected: every test errors: `team-render.py` does not exist.

- [ ] **Step 3: Implement `team-render.py`** as specified above. Keep it one file with a module docstring that is its usage text (the other `team-*.py` files do this). Close the browser in a `finally` (kill its process group; it was started with `start_new_session=True`), and close each server.

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_render`
Expected: `OK`, with none skipped on dev-box.

- [ ] **Step 5: Commit**

```bash
git add team-render.py tests/test_render.py
git commit -m "feat(render): check drawn pages for overflow and squeezed text"
```

---

### Task 2: Approved pictures

**Files:**
- Modify: `team-render.py`, `tests/test_render.py`

**Interfaces:**
- Consumes: `Browser.shot`, `pages`, `label`, the slug rule (Task 1).
- Produces: `read_png(data: bytes) -> (width, height, channels, rows)` for 8-bit RGB or RGBA, not interlaced (what Chromium writes), using `zlib` and the five PNG filters; anything else raises `ValueError` naming what it found. `write_png(width, height, channels, rows) -> bytes` (filter 0), for tests and nothing else.
- Produces: `compare(a: bytes, b: bytes) -> (share: float, box: tuple | None, heights: tuple)`: the share in percent of pixels that differ over the area both cover, the smallest rectangle `(x, y, w, h)` holding them, and the two heights. A different width counts every pixel as differing.
- Produces: approved pictures live at `<approved>/<site>/<slug>--<width>--<scheme>.png`, and `<approved>/BROWSER` holds the browser's version line.
- Produces CLI: `check ... [--approved DIR] [--tolerance 0.5]`, and `team-render.py approve --site DIR[=NAME] --page /capabilities/ --approved DIR [--widths ...] [--schemes ...]`.

Rules:

- `check` compares a page only where its file exists. A finding (`differs from its approved picture`) when the share is above the tolerance, or the heights differ: `what` is `N.N% of the picture differs, within X,Y WxH` or `the page is H1 px tall and its approved picture H2 px`; `where` is the file's path relative to `--approved`; `text` is empty (the closing `""` is left off).
- If `--approved` holds any picture and `BROWSER` is missing or names another version than the running browser: `CannotRun`, saying the pictures were made with `<that>` and this is `<this>`, and to run `approve` again on this machine. A browser update must never blame an item.
- `approve` loads the one page at each width and scheme, writes the pictures and `BROWSER`, and prints each file it wrote. If `BROWSER` already names another version it refuses unless every existing picture is being rewritten in this run, and says so (pictures from two browsers must not mix); `--all` re-approves every existing picture of the given sites.
- With `--out`, a difference writes the page as drawn and the approved picture beside it (`...--approved.png`).

- [ ] **Step 1: Write the failing tests** (added to `tests/test_render.py`)

- `test_png_round_trip`: `read_png(write_png(...))` returns the rows it was given, for RGB and RGBA; a 16-bit or interlaced header raises `ValueError`.
- `test_the_browsers_own_png_is_read`: a `Browser.shot` of a page with a red 10x10 block at a known place: the decoded pixel there is red and the page's background elsewhere.
- `test_a_page_is_its_own_approved_picture`: `approve` then `check --approved`: status 0.
- `test_a_moved_block_differs`: approve, change the page so one block moves, check: status 1, `differs from its approved picture`, a share above the tolerance and a rectangle that contains both positions.
- `test_a_taller_page_differs_by_its_height`: both heights in the line.
- `test_a_small_difference_is_within_tolerance`: one changed pixel passes at the default tolerance and fails at `--tolerance 0`.
- `test_a_page_without_a_picture_is_not_compared`: two pages, one approved; changing the other gives status 0.
- `test_pictures_from_another_browser_cannot_be_checked`: rewrite `BROWSER` to another version: status 2, stderr names both versions and `approve`; no finding line.
- `test_approve_will_not_mix_browsers`: with `BROWSER` naming another version and two approved pages, approving one page is refused; `approve --all` rewrites both and `BROWSER`.
- `test_both_pictures_are_kept_for_a_difference`: with `--out`, the drawn page and `...--approved.png`.

- [ ] **Step 2: Run them, expect failure** (`AttributeError: ... has no attribute 'read_png'`, and usage errors for `approve`).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `$PY -B -m unittest tests.test_render`; expect `OK`.
- [ ] **Step 5: Commit** `git commit -m "feat(render): compare a page with the picture the operator approved"`

---

### Trial (the controller runs this, not a task for an implementer)

The spec's four steps, with `team-render.py check` as built, on dev-box: the capabilities page built from `ef9ffd4^` (status 1, a `squeezed text` finding for each of the four capability paragraphs), from `ef9ffd4` (status 0), every page of the five sites built from multi-site's `main` at 1440, 390 and 320 wide, light and dark (status 0), and the fixed and broken page against a picture approved from `docs/design/reference/recreation/inner.html`. If it does not pass, the build stops and the result goes to the operator.

---

### Task 3: The render step at every landing

**Files:**
- Modify: `auto-team.sh` (`load_team`, `land`, `land-batch`, `land-commit`, the gatekeeper's and the integrator's goal text, header comment), `team-state.py` (alert)
- Create: `tests/test_render_gate.py`

**Interfaces:**
- Produces: roster lines `@render <command>` and `@render-paths <pathspec>...`; in `load_team`: `RENDER="${RVAL[render]:-}"`, `RENDER_PATHS="${RVAL[render-paths]:-}"`.
- Produces: `render_wanted <base> <head>`: status 0 when `RENDER` is set and (`RENDER_PATHS` is empty or `git diff --name-only <base> <head> -- <paths>` prints something).
- Produces: `render_check <log> <name> [<runner>]`: runs the command in the current checkout as the fast gate is run (`"$SELF" heavy`, under `@gate-timeout`, through the optional runner), with `AUTO_TEAM_SHOTS` set to `<team dir>/shots/<epoch>-<name>` (created first; removed afterwards if empty). Output is appended to `<log>`. Returns 0 (clean), 1 (the command exited 1: findings), 2 (anything else: could not run). On 2 it writes `<team dir>/render-failed` (line 1 the time in epoch seconds, kept from an earlier record; line 2 the command; line 3 the last non-empty line of its output, or `it ran longer than N minutes`); on 0 or 1 it removes that file.
- Produces: `render-failed` alert in the snapshot, named `page check`.

Behaviour:

- **`T land`, in `attempt`:** after `fast_gate` passes and before `main` is moved: `if render_wanted "$base" HEAD`, run `render_check "$log" "<items joined by +>"`. Before moving `main`, the checkout must hold nothing the command left: `main` is moved to the merge commit itself (as now), and untracked or changed files are cleaned from the detached checkout (`git reset -q --hard && git clean -qfd`, which is safe there: the landing started from a clean tree and refuses otherwise).
  - 1: print `the page check found problems with <items> (log: <log>)`, set `FAILLOG`, return 1. The existing narrowing then treats it exactly as a failed gate, and the final `FAILED:` line already tells the gatekeeper to reject with the log's evidence; add the words `or the page check's findings` there.
  - 2: return 3. The caller (new branch beside the conflict and failure branches): no item is blamed. Every pending item whose own diff (`git diff --name-only main...<its branch> -- <paths>`, or any item when there are no paths) touches the render paths is taken out of this landing and listed; the rest are tried again as a group. At the end print one line: `PAGE CHECK COULD NOT RUN: <reason>. Held back: <items>. Nothing is wrong with them: tell <integrator> (T tell ...), and run T land again once it is fixed.`
  - A group that fails the check as a whole while each half passes is handled by the existing rule (stop after the second failure); the test pins that it ends.
- **`T land-batch`:** after `main` has been merged into the batch and before `main` is moved: `if render_wanted main HEAD`, run `render_check` with a log `<team dir>/land-batch-<epoch>.log`. 1: `die` with the log's last 15 lines and `reject the item at fault (T reject <item> "<the finding>") or fix it on the batch, then T land-batch again`. 2: `die` with the reason and `the page check could not run; main is not moved. Fix the @render command or tell the operator`. The integrator's working tree is left as the command left it (it is the integrator's own).
- **`land-commit`:** after the fast gate in its temporary checkout, unless `--no-gate`: the same step with the `gate_apart` runner; 1 or 2 refuses the landing with the output's last lines, and `main` stays.
- **Goal text:** the gatekeeper's `FAILED` bullet and the integrator's batch step each gain one sentence on the page check, only when `RENDER` is set.
- **Alert (`team-state.py`):** when `render-failed` exists: name `page check`, text `could not run: <line 3>`, `at` line 1, action `fix the @render command (auto-team.sh doctor <repo> --gate runs it); until it runs, nothing that touches <paths or "the repository"> lands`. It joins the alert chain where `plan-failed` does (a refused push still comes first). The file is also watched for changes where `push-failed` is.

- [ ] **Step 1: Write the failing tests** in `tests/test_render_gate.py`

A `Case` with `Env` and the harness roster plus `@render bash "$HOME/render.sh"` and `@render-paths site/`. `render.sh` is written by the test: it appends `$PWD $(git rev-parse HEAD) $AUTO_TEAM_SHOTS` to `$HOME/render-calls`, optionally writes a file into `$AUTO_TEAM_SHOTS` and into the checkout, prints the lines of `$HOME/render-says`, and exits with the number in `$HOME/render-exit` (default 0), or per item: if `$HOME/render-bad` names a file that exists in the checkout, exit 1. Items are built by hand in agent worktrees with the real `T claim` / `T submit` / `T review`-less shortcut the existing landing tests use (read `tests/test_team.py` and `tests/test_steer.py` for how they queue reviewed items and run `T land` as the gatekeeper; reuse that helper style).

- `test_a_group_outside_the_paths_lands_without_the_check`: an item touching `docs/x.md`: landed, `render-calls` empty.
- `test_a_group_inside_the_paths_is_checked_in_the_landing_checkout_after_the_gate`: the item lands; `render-calls` has one line whose directory is the gatekeeper's checkout and whose commit is the merge that became `main`; the fast gate's marker (the roster's gate writes a file) is older than the render call.
- `test_findings_are_a_gate_failure`: two items, one adds the file named in `render-bad`: the clean one lands, the other is named `FAILED`, the log holds the command's lines, `render-failed` does not exist.
- `test_a_finding_only_the_whole_group_has_stops_the_landing`: `render.sh` exits 1 only when both items' files are present: `T land` ends (within the test's timeout) without landing both and without blaming a single item wrongly; at most one lands.
- `test_a_check_that_cannot_run_blames_nobody`: exit 3, one item in the paths and one outside: the outside one lands, the other stays queued and reviewed, the output has `PAGE CHECK COULD NOT RUN` and no `FAILED:`; `render-failed` exists; `status` shows `problem: page check: could not run`; after the exit is set back to 0 the next `T land` lands it and the file and the alert are gone.
- `test_a_check_that_runs_past_the_limit_cannot_run`: `@gate-timeout 1` is too slow to test; instead make the command exit 124 and assert it is "could not run" with `ran longer than`.
- `test_pictures_are_kept_only_for_a_finding`: the script writes a file into `AUTO_TEAM_SHOTS`: after a clean landing no directory is left under `shots/`; after a finding one is, named with the item.
- `test_what_the_command_leaves_behind_does_not_land`: the script writes `site/built.txt` into the checkout: `main` has no such file, `main`'s tree is the merge's tree, and the gatekeeper's next `T land` is not refused for a dirty checkout.
- `test_land_batch_is_checked`: a batch touching `site/`: exit 1 leaves `main` where it was and prints the finding and the reject hint; exit 0 moves it.
- `test_land_commit_is_checked_unless_told_not_to`: exit 1 refuses; `--no-gate` lands without a call.
- `test_no_render_line_is_as_before`: the plain harness roster: no call, no `shots` directory, the goal texts have no page-check sentence.

- [ ] **Step 2: Run them, expect failure** (the items land without any call).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `$PY -B -m unittest tests.test_render_gate tests.test_steer tests.test_team.Team`; expect `OK`.
- [ ] **Step 5: Commit** `git commit -m "feat(land): run the project's page check where the gate runs"`

---

### Task 4: `@protect`

**Files:**
- Modify: `auto-team.sh` (`load_team`, `submit`, `land`, `land-batch`, `worker_rules`, the integrator's goal, header comment)
- Modify: `tests/test_render_gate.py` (class `Protect`)

**Interfaces:**
- Produces: roster line `@protect <pathspec>...`; `PROTECT="${RVAL[protect]:-}"`.
- Produces: `protected_in <base> <head>`: prints the files under a protected path that differ between the two (nothing when `PROTECT` is empty).

Behaviour:

- **`T submit`:** if `protected_in main HEAD` prints anything, refuse: `<branch> changes files the team may not change: <up to 5 files>[ and N more]. Take them out (git checkout main -- <file>, then commit) and submit again. If the item cannot be done without them, T tell <integrator> what is needed: the operator changes those files.`
- **`T land`:** an item whose branch (`main...<branch>`) touches a protected path is left out like a conflict, with `PROTECTED: <item> changes <files>: T reject <item> "it changes <files>, which only the operator may change; take them out"`.
- **`T land-batch`:** if `protected_in main HEAD` prints anything, `die` naming the files and how to take them out of the batch.
- **`land-commit`:** not bound.
- **Goal text:** one rule line for every agent when `PROTECT` is set: `Never change <paths>: T submit refuses a branch that does. The operator changes them.`

- [ ] **Step 1: Write the failing tests**

- `test_submit_refuses_a_protected_file_and_names_it`: also that taking it out as the message says makes `submit` pass.
- `test_a_reviewers_commit_cannot_bring_one_in`: the item is submitted clean, the review branch adds a protected file: `T land` prints `PROTECTED:` for it and lands the other item.
- `test_a_batch_with_a_protected_file_is_refused`.
- `test_the_operator_lands_a_change_to_one`: `land-commit` with a change under the protected path lands.
- `test_every_agent_is_told`: each agent's goal file names the paths; with no `@protect` line none mentions it.
- `test_paths_are_pathspecs`: `@protect docs/design/approved/ ops/` protects `ops/x.sh` and not `docs/design/notes.md`.

- [ ] **Step 2: Run, expect failure.** **Step 3: Implement.** **Step 4: Run** `tests.test_render_gate tests.test_steer`; expect `OK`.
- [ ] **Step 5: Commit** `git commit -m "feat(team): paths the agents may not change"`

---

### Task 5: `doctor`, the archive, the README

**Files:**
- Modify: `auto-team.sh` (`doctor_checks`, the pilot's handover, header comment), `README.md`, the spec where the build differs
- Modify: `tests/test_doctor.py`, `tests/test_render_gate.py`

Behaviour:

- **`doctor`** with `@render` in the roster:
  - `FAIL render: ...` if the command's first word is neither a program on `PATH` nor a file on `main` (a path with a slash is looked up on `main`; an interpreter such as `python3` or `bash` passes by being on `PATH`).
  - `FAIL render: ...` if the command line names `team-render.py` and `python3 "$HERE/team-render.py" browser` (a new one-line subcommand that prints the browser's path and version, or exits 2 with the usual message) fails; the line carries the two ways to get a browser.
  - `warn render: ...` / `warn protect: ...` for an entry of `@render-paths` or `@protect` that matches no file on `main` (`git ls-tree -r --name-only main -- <entry>` prints nothing).
  - `ok render: ...` otherwise, naming the command.
  - With `--gate` or `--handoff`: after the gate (and before `@handoff-check`), in the same temporary worktree and under the same `PATH` rule and limit, the command is run with `AUTO_TEAM_SHOTS` set to a temporary directory that is removed: `ok page check: ...`, `FAIL page check: ... Its last lines:` for exit 1, and `FAIL page check: ... could not run ...` for anything else.
- **Handover:** where the pilot archives `claims`, `ready`, `reviewing` and `rejects`, it also moves `shots` into the archive, then removes the `shots` directory of every archive but the three newest.
- **README:** a section "Checking the drawn pages" after "Fast lane and batch gating": what the three checks find and what they cannot see; the two roster lines and `@protect` with an example for a static site; the checker's commands with real output from a run; approving a picture (`approve`, look, `land-commit`) and what it costs (every later change to that page is refused until re-approved); what the gatekeeper and the integrator see for a finding and for "could not run"; where the pictures are kept; that `@render` runs after the gate at `T land` and can use what the gate built, but at `T land-batch` nothing was built just before, so a command that needs a build should run it; the browser as a requirement only for a team that uses `@render`.

- [ ] **Step 1: Write the failing tests**: in `tests/test_doctor.py` one test per `doctor` line above (a fake `team-render.py browser` is not needed: point `AUTO_TEAM_CHROME` at `/nonexistent` for the FAIL and at a small script that prints a version for the ok); in `tests/test_render_gate.py`, `test_the_handover_archives_the_pictures_and_keeps_three` (run the pilot as `tests/test_handoff.py` does, or call the archive step through a team that finishes; four handovers with a picture each leave three).
- [ ] **Step 2: Run, expect failure.** **Step 3: Implement.**
- [ ] **Step 4: Run the whole suite once** (`$PY -B -m unittest discover tests`), `bash -n` on the shell files, and `shellcheck auto-team.sh | grep -c '^In '` (main has 12; no more).
- [ ] **Step 5: Commit** `git commit -m "feat(doctor): check the page check; docs: checking the drawn pages"`

---

## Self-review notes

- **Spec coverage:** the checker and its three checks (Tasks 1, 2); the trial (controller, between Tasks 2 and 3); the landing step at all three places, the "could not run" record and alert, the pictures (Task 3); `@protect` (Task 4); `doctor`, the archive, README (Task 5).
- **Differs from the spec, to be written into it in Task 5:** approved pictures are kept per site (`<approved>/<site>/<slug>--<width>--<scheme>.png`) because five sites each have an `index`; `approve --all`; the `browser` subcommand; when a check cannot run, items outside the render paths in the same landing still land.
- **Not tested here:** a real team landing with a real browser under load; the first real use on multi-site is that test.
