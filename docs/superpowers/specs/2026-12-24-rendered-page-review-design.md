# Rendered-page check

Status: built on `feat/page-check`, and not yet used by a real team; the rollout to multi-site is
still to come. The text describes what was built. The first draft had an agent look at screenshots;
the trial that draft required failed.

## Problem

Every gate was green while a broken page shipped. On recreationlabs.uk the capabilities page had
its text squeezed into a column one word wide, because a block was closed in the wrong place. The
tests passed, the pre-review passed, the item landed. Nothing in the team looks at what a page
looks like when a browser draws it.

## What the trial showed

The first draft had a `visual` agent read screenshots. Its trial, run on 24 December:

- DeepSeek V4.1 Flash, the only model configured as taking images, passed the broken page both
  times it was shown ("matches the approved reference").
- Asked to copy out the text beside "Binaries" from the broken screenshot, it answered "Prebuilt
  for Linux, macOS, and Windows, with no runtime dependencies", which is nowhere on the page. omp
  did send the image.
- The two local models are text-only, and there is no vision projector on the machine.

So no model on dev-box can look. The drawn page is checked by measurement instead.

A throwaway script then tried that, with Python's standard library driving Playwright's headless
Chromium over its debugging pipe:

| Pages | Loads | Findings |
|---|---|---|
| capabilities page before the fix, 1440 wide | 1 | 4: "5 words on 5 lines, in a column 22px wide" |
| capabilities page after the fix, 1440 and 390 wide | 2 | 0 |
| all 26 pages of the five sites, 1440, 390 and 320 wide, light and dark | 156 | 0 |

The 160 loads took 8 seconds. Two things it taught:

- A third check, "text cut off by its box", fired 16 times on Haptic Labs' cropped honeycomb and
  page titles, which are the approved design. It is left out.
- "Squeezed" at 1.6 words a line or fewer fired on a narrow definition list at 320 wide, which is
  fine. At 1.25 or fewer it fires only on the broken page.

## Goal

An item that changes what users see cannot land while a page it could affect is drawn wider than
the window, has text squeezed into a column about one word wide, or differs from the picture the
operator approved for that page.

It is done when, with the check on, the commit that broke the capabilities page would have been
refused at the landing with the four paragraphs named, and no page of multi-site as it stands is
refused.

## Decisions

- **Before landing** (your choice, kept): the check runs where the fast gate runs, so nothing with
  a finding reaches `main`.
- **Mechanical** (your choice after the trial).
- **No `visual` agent kind.** You chose a dedicated kind when an agent was to do the looking.
  Nothing looks now, so there is nothing for that agent to do. The landing runs the check itself,
  and no agent is taken from the budget.

## What it does not do

- It does not judge. Wrong colours, awkward spacing, a missing section, two blocks overlapping, text
  cut off: none of these is found unless the page has an approved picture to differ from.
- It does not build or serve the project. The project's own command does that.
- It checks static pages a browser can load from a directory. Pages that need a running backend are
  out of scope for the checker that ships here; the project's command can still check them its own
  way.

## How it works

```mermaid
flowchart LR
  M[T land: merge the group onto main] --> G[fast gate]
  G -->|fails| N[narrow down, as today]
  G -->|passes| Q{diff touches @render-paths?}
  Q -->|no| L[move main, mark DONE, push]
  Q -->|yes| R[@render command, same checkout]
  R -->|exit 0| L
  R -->|findings| N
```

There are three parts: a checker that ships with Auto-OMP, a hook at each landing, and a rule that
keeps agents from editing what the check relies on.

### 1. The checker: `team-render.py`

Python's standard library and a Chromium or Chrome binary; nothing else. It starts the browser
headless, talks to it over its debugging pipe, serves each built site from its directory on a
local port, and loads every page.

```bash
team-render.py check --site <dir> [--site <dir> ...] [--widths 1440,390] [--schemes light,dark]
                     [--approved <dir>] [--tolerance 0.5] [--out <dir>]
team-render.py approve --site <dir> --page /capabilities/ --approved <dir> [--widths ...] [--schemes ...]
team-render.py approve --site <dir> [--site <dir> ...] --all --approved <dir>
team-render.py browser
```

- **Pages:** every `.html` file under `--site`, addressed as a browser would (`/capabilities/` for
  `capabilities/index.html`).
- **Sites:** a site is named after its directory, or after the one above it if that is `dist`;
  `--site <dir>=<name>` gives it another name. Two sites of one name are refused.
- **The browser:** `AUTO_TEAM_CHROME` if set, else `chromium`, `chromium-browser`, `google-chrome`,
  `google-chrome-stable` or `chrome` on `PATH`, else the newest one in Playwright's cache
  (`~/.cache/ms-playwright`). `browser` starts it and prints its path and version. All it writes goes
  into a temporary directory that is removed, and nothing of it is left running, also when the check
  is interrupted.
- **Each page is loaded** at each width and colour scheme, with scripts as the page has them, and
  measured once its fonts and images have loaded, also the images it puts off until they are
  scrolled to.
- **A page that sends the browser elsewhere** is not followed. It is measured as it stood, or not at
  all if it left before it had loaded.

The checks:

1. **Wider than the window.** The page can be scrolled sideways: the document is more than 1 px wider
   than the window, and its root doesn't cut that off (`overflow-x: hidden` or `clip` on `html` or
   `body`). The finding names the element that reaches furthest right, leaving out what is fixed to
   the window or sits in something that scrolls or cuts it off.
2. **Squeezed text.** An element's own text of four words or more is drawn on four lines or more
   with 1.25 words a line or fewer. Lines the author broke (`<br>`, newlines that are kept) don't
   count towards the four. Two pieces of text are on one line when they overlap by more than half
   the height of the smaller. Text that is cut off, off the page or transparent isn't measured, and
   tables are left out: a narrow cell is a choice. The finding gives the words, the lines, the
   column's width and the first words of the text.
3. **Differs from its approved picture.** Only for a page, width and scheme that has a file in
   `--approved`: `<approved>/<site>/<page>--<width>--<scheme>.png`, as in
   `recreation/capabilities--1440--light.png`. Pictures are kept per site because every site has an
   `index`. More than `--tolerance` percent of the pixels differ, or the height or width differs, or
   the page now leaves for another before it has loaded. The finding gives the share and the
   rectangle that holds the differences, or the two sizes, and names the picture.

Output is one line per finding, written for the agent who must fix it:

```text
recreation /capabilities/ 1440 light: squeezed text: 13 words on 13 lines in a column 0 px wide: li.net > div.net__body.prose > p "Static and dynamic analysis of binaries, incl..."
```

- Exit status 0: no finding. 1: findings. 2: it could not run (no browser, a site directory that
  is missing or has no page, a page that did not load in 15 seconds, approved pictures made by another
  browser, a fault in the checker itself).
- With `--out`, a screenshot of every page that has a finding goes there, and for a picture
  difference the approved picture beside it. These are for you; no agent is asked to read them.

`approve` writes the approved pictures for one page as the browser draws it now, and the browser's
version into `<approved>/BROWSER`. You run it, look at the result, and land it with `land-commit`.
`--all` makes every picture there is of the sites given again, which is what a browser update needs;
`approve` never leaves pictures of two browsers together. Nothing is written unless every picture
asked for could be taken.

A picture is of the whole page at rest: animations and transitions are taken to their end, endless
ones are taken off, and the text cursor isn't drawn. Motion a script drives, video and animated
images are not brought to rest, so a page with one of these should have no approved picture. Neither
can a page that leaves before it has loaded, one drawn more than 16384 px wide, 200000 px tall or
268435456 pixels in all, or two pages that would share a file name (`/a/` and `/a.html`).

### 2. At the landing

Two roster lines:

```text
@render python3 /work/src/Auto-OMP/team-render.py check --site sites/recreation/dist --approved docs/design/approved
@render-paths sites/ packages/shared/
```

- **`@render <command>`** is run by `T land` in the landing checkout, after the fast gate has
  passed on the merged group, so it can use what the gate built. Each run of it has a heavy slot and
  the whole `@gate-timeout` of its own (off by default), plus 30 seconds if it ignores being told to
  stop. So has each run of the gate, which is run again up to `@gate-retries` times, and a landing
  repeats both while it looks for the item at fault: there is no upper bound on its time. The shell
  around the command holds the slot and the landing lock, not the command: a process it leaves behind
  holds up nothing, and one that outlives a killed `T land` keeps the next landing out until it ends.
  `AUTO_TEAM_SHOTS` names a directory for its pictures; the
  example above would add `--out "$AUTO_TEAM_SHOTS"`. What it leaves in the landing checkout is taken
  away, except files git ignores, and `main` moves to the merge that was checked, whatever the command
  commits.
- **`@render-paths <pathspec>...`** limits it to groups whose merged diff against `main` touches
  one of these paths. Without the line it runs at every landing. Several lines add up.
- **Exit 0:** the landing goes on.
- **Exit 1:** treated as the gate failing. `T land` narrows the group down as it does today, lands
  what passes and names the item at fault, with the findings in the log it points to. The
  gatekeeper rejects that item with them, and the author gets lines it can act on.
- **Any other exit, or the time limit:** the check could not run. Nothing lands from those paths;
  items in the same landing that don't touch them still land. For 10 minutes after such a run
  `T land` fills its group with those first, so that waiting items can't fill every group, and
  `T wait` doesn't wake the gatekeeper for the waiting ones alone. No item is blamed, and the output says
  so and gives the gatekeeper the command that tells the integrator. Only the command's own exit 1 is a finding: a
  failure of what runs it (the slot, systemd) is "could not run" too. It is recorded in
  `<git-common-dir>/auto-team/render-failed` and shows as the team's alert, like a push that is
  refused and followed by whatever else is wrong, until the check runs again at a landing or in
  `doctor --gate`, or `@render` leaves the roster.

The same step runs in the two other places that move `main`:

- `T land-batch`, for `[stack]` items in the integrator's live batch. A finding refuses the batch
  with the findings; the integrator rejects the item at fault as it does for a failing live gate.
  Nothing is built just before it, so a command that needs a build has to run it.
- `land-commit`, for your own commits, unless `--no-gate`.

### 3. What agents may not change: `@protect`

A check against approved pictures is worth nothing if the item under check can replace the
pictures, or the command that compares them.

```text
@protect docs/design/approved/ ops/auto-omp/
```

- `T submit` refuses a branch whose diff against `main` touches a protected path, and says which
  files to take out and how. `T reviewed` refuses a review branch that does, since a reviewer can add
  commits.
- `T land` checks what each item's merge changes, not its branch: git can carry an edit into a file
  that has since moved under a protected path. Such an item is left out (`PROTECTED`, with the
  `T reject` line to run) and the others land. One that does so only together with another item of its
  group is tried alone. `T land-batch` refuses the batch.
- `land-commit` is not bound by it. That is how you change those paths. The architect and the
  autopilot's planner, which commit to `main` directly, are not bound either.
- The paths are git's pathspecs, read from the top of the repository and split at spaces. Several
  lines add up.
- A line git refuses stops `T submit`, `T reviewed` and every landing, since nothing then says which
  protected files are changed. It is recorded and shows as the team's alert until the roster has
  another line there. The same goes for `@render-paths`, where the check then runs at every landing.
- The agents' goal text names the protected paths.

This is useful beyond pictures. multi-site already tells agents never to edit `ops/auto-omp/`, and
nothing enforces it.

### Evidence

- The command's output is in the landing log, as the gate's is.
- Pictures go to `<git-common-dir>/auto-team/shots/<time>-<items>/`, kept only when there was a
  finding. The failure message names the directory.
- At the cycle handover the pilot moves them into the cycle's archive. Of the archives that have
  pictures the three newest keep them: a handover made again after a failed planning has none and
  pushes none out. What can't be deleted is named in the pilot's log, and the handover goes on.

### `doctor`

With `@render` in the roster:

- All of this is done as the team's landings do it, in every mode: with the agents' `PATH`, and without
  an `AUTO_TEAM_CHROME` that only the caller's shell has. What only that shell has gets a warn line of
  its own. The fast gate keeps the caller's environment with `--gate`.
- FAIL if the command's first word is not a program on that `PATH` or an executable file on `main`.
  Settings before it (`NAME=value`) are applied, and a word with quotes or variables is left to
  `--gate`, which runs it.
- FAIL if the command names `team-render.py` and no browser starts, with the two ways to get
  one (`npx playwright install chromium`, or `AUTO_TEAM_CHROME`).
- The FAIL lines give the outcome and the reason before the command, because `status` shows only the
  start of one after a handoff has given up.
- With `--gate` or `--handoff`, the command is run after the gate, in the same temporary checkout,
  with the gate's time limit again. Its pictures are not kept. It blames and lands nothing. If it
  runs, with or without a finding, and is the command the team's roster has, it ends the
  `render-failed` record; if it can't run, the record stays as the landing made it.
- With `--handoff` its output is kept in `handoff-render.log`. The architect is told of the check in its
  goal, and is sent back with that output when it fails.

With `@render-paths` or `@protect` in the roster:

- warn if an entry matches no file on `main`: it may be a typo, or name files still to come.
- FAIL if git refuses an entry, such as one that starts at the root of the machine.

## The trial of the checker

The throwaway script is not the tool. `team-render.py check` itself had to pass this on dev-box before
the landing hook was built, and passed all four:

1. The capabilities page as built from `ef9ffd4^`, at 1440 wide: exit 1, with a "squeezed text"
   finding for each of the four capability paragraphs. The script above missed the four main
   paragraphs because their boxes are 0 px wide; it found only the four "TODO(owner)" lines.
2. The same page as built from `ef9ffd4`: exit 0.
3. Every page of the five sites as built from `main` (31 pages), at 1440, 390 and 320 wide, light and
   dark: exit 0, in about 8 seconds. With all of them approved at 1440 and 390 (124 pictures), three
   checks in a row gave exit 0, about 20 seconds each.
4. The fixed capabilities page against an approved picture made from the reference design
   (`docs/design/reference/recreation/inner.html`): exit 0. The broken one against the same
   picture: a "differs" finding.

## Changes by file

| File | Change |
|---|---|
| `team-render.py` (new) | the checker: browser pipe, page server, the three checks, PNG reading and comparing, `check`, `approve` and `browser` |
| `auto-team.sh` | `@render`, `@render-paths`, `@protect`; the step in `land`, `land-batch` and `land-commit`; the refusals in `submit`, `reviewed`, `land` and `land-batch`; the goal texts, the architect's included; `doctor` lines; the pilot's archive step; the header comment |
| `team-state.py` | the alerts when the check cannot run and when git refuses a path of the roster |
| `README.md` | a section "Checking the drawn pages", with the checker's commands and what it cannot see |
| `tests/test_render.py` (new) | the checker, on small HTML fixtures; skipped with a clear message where no browser is found |
| `tests/test_render_gate.py` (new) | the landing hook and `@protect`, with a render command that is a small script |
| `tests/test_doctor.py`, `tests/test_handoff.py` | the `doctor` lines and runs; the architect sent back by the page check |

## Errors

- **No browser:** exit 2 with how to get one. At a landing that is "could not run", not a finding.
- **A page never finishes loading:** 15 seconds, then exit 2 naming the page.
- **The command is broken for every landing:** nothing lands from `@render-paths` and the alert
  shows. Removing `@render` from the recorded roster lets items through again.
- **A finding is already on `main`** (after `land-commit --no-gate`): it fails every landing on those
  paths until it is fixed on `main`.
- **A page changes on purpose and has an approved picture:** the item is refused until you approve
  the new look. Page and picture have to land together, since either alone differs from the other: you
  run `approve` on a branch made from the item's and land that with `land-commit`. This is the cost
  of the third check. Give a page an approved picture only if you want to sign off each change to it.
- **Fonts or the browser change between machines:** pixel comparison is then unreliable. The
  pictures must be made on the machine that checks them. `approve` records the browser's version
  beside the pictures, and `check` reports a different version as "could not run", not as a
  finding, so a browser update never blames an item. The newest browser in Playwright's cache changes
  when anybody installs one, so the `@render` line should name the browser once pictures are approved.

## Testing

`tests/test_render.py`, each on a fixture of a few lines of HTML and CSS:

- A grid column collapsed to its narrowest: "squeezed text", naming the paragraph. The same markup
  with the column given room: nothing.
- A paragraph whose box is 0 px wide with its text spilling out: still found.
- A long word list in a narrow table cell: nothing.
- A fixed-width block wider than the window: "wider than the window", naming it. The same block
  inside something that scrolls: nothing.
- A page against its own approved picture: nothing. With one block moved: "differs", with the
  share and the rectangle. With the page made taller: "differs", naming the heights.
- A page with no approved picture is not compared.
- Dark scheme: a page whose dark style overflows is found only in dark.
- Exit 2 for a missing site directory, and for `AUTO_TEAM_CHROME` pointing at nothing.
- PNG reading: a picture written by the browser and one written by the test agree pixel for pixel.

`tests/test_render_gate.py`, with a render command that is a script reading a file to decide:

- A group outside `@render-paths` lands without the command being run.
- A group inside them lands when the command exits 0, after the fast gate and in the same checkout.
- Exit 1: the group is narrowed down, the clean item lands, the other is named with the findings.
- Exit 3: nothing that touches the paths lands and the rest does, no item is named as at fault, and
  `status` shows the alert.
- `land-batch` and `land-commit` run it; `land-commit --no-gate` does not.
- `submit` and `reviewed` refuse a branch that touches a protected path and name the file; `land`
  leaves out an item whose merge does; `land-commit` lands a change to one.
- `doctor`: the FAIL and warn lines above; `--gate` with a clean run, findings, a check that could not
  run and an interruption; the alert that a run ends (`tests/test_doctor.py` has most of these).
- The handover archives the pictures and prunes old ones.

## Rollout

- A roster without `@render` and `@protect` behaves exactly as before.
- For multi-site, after this is merged, one change in that repository, landed by me with
  `land-commit` once you have agreed the list of pages:
  - the roster gains `@render` (all five `sites/*/dist`, widths 1440, 390 and 320, light and
    dark), `@render-paths sites/ packages/shared/` and `@protect docs/design/approved/ ops/auto-omp/`;
  - `docs/design/approved/` gains pictures for the pages you want to sign off. I would start with
    none, so that only the two measured checks run, and add pictures later for pages that have
    settled.
- The new roster takes effect at the next cycle's start.

## Risks

- **The two measured checks are narrow.** They would have caught the page that started this, and
  an overflow. They will miss most other ways a page can look wrong.
- **A rule fires on a design that is meant.** It did in the trial (the definition list at 320
  wide) until the threshold moved. A new design may trip it again; the team would then be refused
  at every landing for those paths until the rule or the page changes. The alert and the log say
  which rule and which element.
- **`@protect` blocks an agent that has a good reason.** An item that legitimately needs a
  protected file cannot be finished by the team. It tells the integrator, and you land that part.
- **The browser is a new thing the checker needs.** It is not needed by a team that does not use
  `@render`, and `doctor` says so before a start.
