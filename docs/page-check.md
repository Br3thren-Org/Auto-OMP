# Checking the drawn pages

A test suite can pass while a page is unreadable: one block closed in the wrong place, and the text
beside it is squeezed into a column a word wide. If your project builds web pages, you can have every
landing draw them in a real browser first and refuse the item that breaks one. It is off until the
roster has an `@render` line, and only then does the machine that runs the team need a browser: a
Chromium or Chrome on `PATH`, or the one `npx playwright install chromium` downloads.

**What it finds.** `team-render.py`, the checker that comes with Auto-OMP, loads every `.html` file of
a built site at each width and in each colour scheme you name, and looks for three things:

- **`wider than the window`**: the page can be scrolled sideways.
- **`squeezed text`**: a text of four words or more is drawn about one word a line, on four lines or
  more.
- **`differs from its approved picture`**: only for the pages you have approved a picture of (below).

**What it can't see.** The first two find a page that is too wide and text squeezed to about a word a
line, and nothing else. An ugly page that isn't collapsed passes: wrong colours, blocks on top of each
other, a missing section, a gap where a picture should be. They leave some things alone on purpose:

- a page that cuts off what sticks out (`overflow-x: hidden` or `clip` on `html` or `body`) can't be
  scrolled sideways, so it isn't too wide, even if something is cut off at its edge
- narrow table cells, and lines the author broke (`<br>`, an address, a list of days)
- a page that sends the browser on to another is measured as it stood; the other page isn't followed

Images that load only when they are scrolled to are loaded before the page is measured. The checker is
for pages a browser can load from a directory. A site that needs a running backend needs a command of
its own in `@render`.

## Turning it on

For a static site that `npm run build` builds into `sites/recreation/dist`:

```text
@fast-gate npm test && npm run build
@gate-timeout 20
@render python3 /home/you/Auto-OMP/team-render.py check --site sites/recreation/dist --approved docs/design/approved --out "$AUTO_TEAM_SHOTS"
@render-paths sites/ docs/design/approved/
@protect docs/design/approved/
```

- **`@render <command>`** runs in the landing's checkout at `T land`, `T land-batch` and `land-commit`,
  after the fast gate. Any command will do; only its exit status counts. 0: nothing found. 1: it
  found something, and what it printed is the evidence. Anything else, or running past
  `@gate-timeout`: it could not run. A command that ends with 1 for another reason blames an item for
  it, so write `(npm run build || exit 2) && python3 ...` if it builds something first.
- **Several sites** need a `--site` each: `--site sites/recreation/dist --site sites/haptic/dist`. A
  pattern doesn't work: the shell turns `--site sites/*/dist` into one `--site` and stray words, and
  the check can't run.
- **`@gate-timeout <minutes>`** is off by default, and without it a command that hangs holds up every
  landing for good, with nothing in `status`. Set it well above what the gate takes when the machine is
  busy: it ends a run of the gate, or of the check, that takes longer.
- **`@render-paths <path>...`** runs it only for landings that change one of these paths. Without the
  line it runs at every landing.
- **`@protect <path>...`** names files that only you may change. A check against approved pictures is
  worth nothing if the agent whose page is refused can replace the picture. The line is useful
  without `@render` too, for deploy scripts for instance. `T submit` and `T reviewed` refuse a branch that
  changes such a file, `T land` leaves the item out (`PROTECTED: ...`) and `T land-batch` refuses the
  batch; each names the files. `land-commit` is yours and lands them. The architect and the
  autopilot's planner are not bound by it, because they commit to `main` directly.

  ```text
  auto-team: team/c1-004 changes files the team may not change: docs/design/approved/recreation/capabilities--390--light.png. Take them out (git checkout main -- <file>, then commit) and submit again. If the item cannot be done without them, T tell lead what is needed: the operator changes those files.
  ```

The agents learn all this from their goals, which are written when the team starts, so use a changed
roster with your next `start`. Run `doctor <repo> @team.roster --gate` before it: it says whether the
command, the browser and the paths are right, and runs the check once on `main`.

**How paths are read.** `@render-paths` and `@protect` take git's pathspecs, from the top of the
repository. `docs/design/` is everything below that directory, and several lines of one kind add up.
Four things surprise:

- A space ends a path. Write a name that has one as a pattern: `docs/my?dir/*` for `docs/my dir/`.
- `*` also matches `/`, so `docs/*.png` is every `.png` below `docs/`, however deep.
- `docs/**/*.png` does not cover `docs/top.png`. `:(glob)docs/**/*.png` does.
- A `#` starts no comment on these lines: `@protect ops/ # scripts` also protects `scripts`.

`doctor` and `start` refuse a path that git doesn't take. If one gets into the roster of a running
team, `status` and the view say so (`problem: roster: git does not take the @protect line ...`) from the
first time an agent runs into it until you have corrected the line. Until then such an `@protect`
line stops every `T submit`, `T reviewed` and landing, and such an `@render-paths` line has the check run
at every landing.

**Which browser.** The checker uses `AUTO_TEAM_CHROME`, else a Chromium or Chrome on `PATH`, else the
newest one Playwright downloaded. The agents don't get your shell's variables, so if you need
`AUTO_TEAM_CHROME`, put it in the roster: `@render AUTO_TEAM_CHROME=/opt/chromium/chrome python3 ...`.
`team-render.py browser` starts the browser and says which it is:

```text
/home/you/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell HeadlessChrome/159.0.8154.6
```

Name the browser in the `@render` line once you have approved pictures, and approve with the same one:
`AUTO_TEAM_CHROME=<that path> python3 ~/Auto-OMP/team-render.py approve ...`. The newest browser in
Playwright's cache changes when anybody, an agent too, installs a newer one, and approved pictures are
only compared with pages drawn by the browser that made them.

## Running it by hand

```bash
python3 ~/Auto-OMP/team-render.py check --site sites/recreation/dist
```

This is what it prints for a page whose text column has collapsed (the first two of 16 lines), with
exit status 1. A clean site prints nothing and exits with 0; 2 means that it could not run, and why
is on stderr.

```text
recreation /capabilities/ 1440 light: squeezed text: 13 words on 13 lines in a column 0 px wide: li.net > div.net__body.prose > p "Static and dynamic analysis of binaries, incl..."
recreation /capabilities/ 1440 light: squeezed text: 5 words on 5 lines in a column 22 px wide: li.net > div.net__body.prose > p.todo "TODO(owner): add representative engagement de..."
```

A line gives the site, the page, the width and the colour scheme, then what was found, the element it
was found in and its first words. A site is called after its directory, or after the one above it if
that is `dist`; `--site <dir>=<name>` gives it another name. Repeat `--site` for several sites. The
widths are 1440 and 390 pixels and the schemes light and dark unless you say otherwise
(`--widths 1440,390,320`, `--schemes light`). `--out <dir>` keeps a picture of each page that has a
finding. `team-render.py --help` has the exact rules.

## Approving a picture

Approve a page once its design has settled and you want to sign off every change to it. In a clone or
worktree of your own, on a branch from `main`, build the site and take the pictures:

```bash
npm run build
python3 ~/Auto-OMP/team-render.py approve --site sites/recreation/dist --page /capabilities/ --approved docs/design/approved
# docs/design/approved/recreation/capabilities--1440--light.png
# docs/design/approved/recreation/capabilities--1440--dark.png
# docs/design/approved/recreation/capabilities--390--light.png
# docs/design/approved/recreation/capabilities--390--dark.png
# docs/design/approved/BROWSER
```

Look at them. The checker holds every later version of the page to these pictures, so a fault you miss
here is approved with the rest. Then commit all five files, fetch the branch into the team's repo and
land it:

```bash
./auto-team.sh land-commit ~/code/my-app approve/capabilities
```

From then on a landing is refused when more than 0.5% of the picture's pixels differ (`--tolerance`
sets another share) or the page has another height or width:

```text
recreation /capabilities/ 390 light: differs from its approved picture: 0.6% of the picture differs, within 76,940 289x42: recreation/capabilities--390--light.png
```

What that costs you:

- **Every later change to an approved page has to be approved again, the wanted ones too.** The team
  can't do that itself. The new picture can't land before the new page, nor the page before the
  picture, so land them together: branch from the item's branch (`team/<item>`, or `review/<item>` if
  its reviewer added commits), build, `approve`, commit and `land-commit` that branch. If the item is
  still in the queue, the next `T land` marks it DONE. If it was sent back, its author has nothing
  left to hand in, so close it: `auto-team.sh release <item>` in the author's worktree, then
  `auto-team.sh wontfix <repo> <item> "landed with its new picture"`.
- **Pages without a picture aren't compared**, and a change smaller than the tolerance isn't found: a
  few words on a long page can be under 0.5%.
- **The pictures belong to one machine and one browser.** Another browser or other fonts draw the same
  page differently, so approve on the machine that runs the team. `BROWSER` holds the browser's
  version. After a browser update the check can't run until you have made every picture again
  (`approve --all --approved docs/design/approved` with a `--site` for each site), looked at them and
  landed them.
- A page that moves by script, or shows a video or an animated image, can differ from its own picture.
  Don't approve such a page.

## What happens at a landing

**A finding is a failed gate.** `T land` narrows the group down as it does for the fast gate, lands
the items that pass and names the one that doesn't. The gatekeeper sees this, and rejects the item with
the findings, which its author can act on (the lines in the middle are left out here):

```text
narrowing down: trying c1-001
...
LANDED: c1-001 (main 401c310)
recreation /capabilities/ 1440 light: squeezed text: 13 words on 13 lines in a column 0 px wide: li.net > div.net__body.prose > p "Static and dynamic analysis of binaries, incl..."
...
FAILED: c1-002 fails the page check alone (full log: /home/you/code/my-app/.git/auto-team/land-1798157759.log; its pictures: /home/you/code/my-app/.git/auto-team/shots/1798157759-c1-002). If c1-002 is at fault: T reject c1-002 "<the failing test and output, or the page check's findings>"; if main or a flake is (the failure has nothing to do with c1-002): rerun T land, and if it persists T tell lead the evidence.
```

At `T land-batch` the integrator gets the findings and `main` stays where it is:

```text
auto-team: the page check found problems with team/batch, so main is not moved (full log: /home/you/code/my-app/.git/auto-team/land-batch-1798157771.log; its pictures: /home/you/code/my-app/.git/auto-team/shots/1798157771-c1-002): reject the item at fault (T reject <item> "<the finding>") and take it out of the batch (git revert -m 1 <its merge>), or fix it on the batch, then T land-batch again.
```

A finding that is already on `main`, for instance after `land-commit --no-gate`, fails every landing that
changes `@render-paths` until it is fixed on `main`.

**A check that could not run blames nobody.** No browser, a site that wasn't built, a page that didn't
load within 15 seconds, the time limit: the items that change `@render-paths` stay in the queue, and
the others in the same landing still land. The gatekeeper runs the command at the end of the line,
which tells the integrator:

```text
PAGE CHECK COULD NOT RUN: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2). Held back: c1-003. Nothing is wrong with them: leave them queued, a T land takes them once the check runs. Pass this on once: T tell lead 'the page check could not run: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2). Held back: c1-003. Nothing is wrong with them.'
```

For 10 minutes after each check that could not run, `T land` fills its group with the items that need no
check, however many older ones are waiting for it, and `T wait` doesn't wake the gatekeeper for those
alone. After that, or when nothing else is left to land, they are tried again.

`status` and the view show it to you as the team's problem. Fix the cause and run
`doctor <repo> --gate`: once the check runs there, the problem line goes and the next `T land` takes
the items. A landing whose check runs ends it too. To let work through without the check, take the
`@render` line out of the team's roster (`~/.omp/auto-team/<repo>/roster`).

```text
  problem: page check: could not run for c1-002: team-render: the browser /opt/chromium/chrome is not there or cannot be run, so no page can be drawn. Get one with: npx playwright install chromium. Or name one with AUTO_TEAM_CHROME=<path to a Chromium or Chrome>. (status 2) — fix the @render command (auto-team.sh doctor /home/you/code/my-app --gate runs it); until it runs, nothing that touches sites/ docs/design/approved/ lands
```

**What was built before it.** At `T land` and `land-commit` the fast gate has just run in the same
checkout, so the check can use what the gate built. At `T land-batch` nothing was built just before:
the check sees what the integrator's checkout holds, which may be old. If items tagged `[stack]` can
change your pages, build in the command: `@render (npm run build || exit 2) && python3 ...`.

**Where the pictures are.** With `--out "$AUTO_TEAM_SHOTS"`, the pages with a finding are kept in
`.git/auto-team/shots/<time>-<items>/`, next to the approved picture they differ from
(`...--approved.png`). They are for you; no agent is asked to look at them. When the autopilot plans
the next cycle it moves them to `.git/auto-team/archive/<time>/shots/`. Of the archives that have
pictures, the three newest keep them. What can't be deleted (a command that runs as root made it) is
named in `pilot.log`, for you to delete.

**How long it takes.** On a 32-core machine, 31 pages at three widths in light and dark (186 page loads) took
8 to 11 seconds, and the same pages at two widths, each compared with an approved picture (124
pictures), 20 to 22. How long a landing takes has no fixed limit: each run of the gate and each run of
the check waits for a CPU slot and then has the whole `@gate-timeout` to itself (and 30 seconds more if
it ignores being told to stop), a gate that fails is run again up to `@gate-retries` times, and
`T land` repeats both for each smaller group while it looks for the item at fault.
