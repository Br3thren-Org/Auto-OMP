# Rendered-page review

Status: draft for review. Nothing here is built. One trial must pass before building starts; see
"The trial that comes first".

## Problem

Every gate was green while a broken page shipped. On recreationlabs.uk the capabilities page had
its text squeezed into a column one word wide, because a block was closed in the wrong place. The
tests passed, the pre-review passed, the item landed. Nobody in the team looks at what a page looks
like: reviewers read diffs and run `make test`. I found the page by opening it.

## Goal

An item that changes what users see cannot land until an agent has looked at screenshots of the
pages it changed.

It is done when, with the feature on, the commit that broke the capabilities page would have been
rejected before landing, with the screenshot kept as evidence.

## Decisions already taken

- **Before landing.** The item waits; it is not an audit after the fact.
- **A dedicated agent kind, `visual`,** does this as a second review after the code review. It
  counts against the agent budget like any other agent.

## Not in scope

- Building or serving the project. Auto-OMP does not know how a project turns a branch into pages.
  The project supplies one command that does.
- Mechanical checks: overflow, accessibility rules, contrast, pixel comparison. They belong in the
  project's gate, where they fail without a model's judgement.
- multi-site's render command and roster change. They are a separate change in that repository;
  see "Rollout".
- A "look" stage in `report`.

## How it works

```mermaid
flowchart LR
  S[submit] --> R[code review: T review, T reviewed]
  R --> Q{diff touches @render-paths?}
  Q -->|no| L[land]
  Q -->|yes| K[T look: render, screenshots]
  K --> V{visual agent reads every screenshot}
  V -->|fine| O[T looked] --> L
  V -->|broken| X[T reject: back to the author]
  X --> S
```

### The roster

```text
eye | visual | * | Looks at the rendered pages before they land

@render ops/render.sh
@render-paths sites/ packages/shared/src/
@render-max 30
@route visual strong
```

- **`visual`** is a new kind. Its lanes are the areas whose items it looks at; `*` is any.
- **`@render <command>`** is the project's command. `roster_check` refuses a `visual` agent without
  `@render`, and `@render` without a `visual` agent.
- **`@render-paths <pathspec>...`** says which items need a look: those whose diff against `main`
  touches one of these paths. Without the line, every item needs one.
- **`@render-max N`** is the most screenshots one look may produce (default 30).
- `@route visual` already works, since routes can name a kind.

### The render command's contract

`T look` runs it in the visual agent's worktree, checked out at the item's reviewed commit, in a
heavy slot, under the gate's time limit (`@gate-timeout`, else 15 minutes). It gets:

| Variable | Meaning |
|---|---|
| `AUTO_TEAM_SHOTS` | an empty directory to write PNG files into |
| `AUTO_TEAM_BASE` | the commit where the item's branch left `main`, so the command can find what changed |
| `AUTO_TEAM_ITEM` | the item's id |

- It builds what it must, renders the pages the item changed, and writes one PNG per page, width
  and colour scheme, named so that the name says which: `capabilities--1440--light.png`.
- If the project has an approved picture of a page, the command copies it to
  `$AUTO_TEAM_SHOTS/ref/` under the same file name. The agent is then shown the pair.
- Exit 0 with no PNG means there is nothing to look at.
- A non-zero exit means the pages could not be rendered.
- It must be safe to run several at once in different worktrees, like the gate.

The README will say to keep each screenshot to about one or two screens of height and to split
long pages, because a model reads a tall image poorly.

### What needs a look

Decided when an item is marked reviewed: `T reviewed` runs
`git diff --name-only main...HEAD -- <render-paths>`. If anything is listed, the item's queue entry
gets `look: needed`. The check is repeated on the commit being landed, so a later fix that touches
a page for the first time is not missed.

### `T look`

For visual agents. It takes the oldest reviewed item that needs a look, has none for its current
commit, is in the agent's lanes and is not being looked at by someone else (a lock like the review
lock, stale after two hours). Then it:

1. refuses if the worktree has uncommitted changes;
2. checks out the item's reviewed commit, detached;
3. runs the render command.

What it prints depends on the result:

- **Screenshots written:** the item's line with its acceptance criterion, the author's note, the
  path of every screenshot with its reference beside it if there is one, and the instructions:
  open every screenshot with the read tool. Look for text or blocks that are collapsed,
  overlapping, cut off or running off the page; text that cannot be read; content the acceptance
  criterion asks for that is missing; and differences from the reference. Then `T looked` or
  `T reject`.
- **No screenshots:** it records the look itself ("nothing to look at") and the item can land.
- **More than `@render-max`:** it fails and says the command must render only what changed.
  The agent tells the integrator; this is the command's fault, not the item's.
- **The command failed:** it prints the last lines. If the item broke the build, the agent rejects
  it with them. If not, it tells the integrator.

### `T looked <item> "<what you saw>"`

It refuses unless:

- the caller holds the look lock;
- the screenshots are of the item's current commit;
- **the caller's session has opened every screenshot.** omp records each tool call with its
  arguments in the session file. `looked` reads the caller's sessions since the screenshots were
  written and names any screenshot that has no read call. A claim to have looked, with no look, is
  the failure this feature exists to stop.

It then adds `looked-by: <agent> <commit>` and the note to the queue entry, drops the lock, logs
it, and ends the session as `reviewed` does.

### `T reject`

Unchanged, and open to the visual agent. The reason should name the screenshot. The message the
author gets includes the screenshot directory, so that the author can open the same picture. A
resubmitted item is reviewed and looked at again: a look is tied to a commit.

### Landing

- `T land` (fast lane) takes a reviewed item only if it needs no look, or has `looked-by` for the
  commit being landed.
- The integrator's `T next` and batch merges follow the same rule for `[stack]` items.
- `T queue` marks entries `[needs look]` or `[looked]`.
- `T wait` wakes a visual agent when an item needs a look, and no longer wakes the gatekeeper for
  an item that still needs one.

### A visual agent's loop

1. Inbox, as every agent.
2. `T look`, and act on what it prints.
3. With nothing to look at: pre-review a queued item (`T review`), as a reviewer does.
4. Otherwise `T wait`.

It never claims backlog items. It stops when the backlog is finished and nothing waits for a look
or a review.

### When no visual agent is running

Items that need a look would wait for ever, and the cycle could not end. So `T look` is also open
to the integrator, but only while no visual agent is running. This is the rule the integrator
already follows for build items. Its goal text gains the step.

### `doctor`

With `@render` in the roster:

- FAIL if the command's first word is not an executable file on `main`.
- FAIL if a visual agent's model does not list `image` among its inputs in
  `omp models find <id> --json`. warn if that cannot be read, and warn if the integrator's model
  lacks it.
- warn if a `@render-paths` entry matches no file on `main`.

### Where the screenshots go

`<git-common-dir>/auto-team/shots/<item>/<commit>/`, outside every worktree.

- A new look of the same item replaces the old screenshots.
- At the cycle handover the pilot moves them into the cycle's archive with the rest of the board,
  and deletes the screenshots of archives more than three handovers old.
- `auto-team.sh shots <repo> [<item>]` lists what there is: item, commit, who looked, how many
  screenshots, and the directory.

### What the operator sees

- A visual agent's row shows `look <item>` as its state.
- The tasks line gains "N to look at".
- Nothing new raises an alert. A visual agent that is failed or blocked already does.

## The trial that comes first

The whole feature rests on one assumption: that the model can see a broken layout in a screenshot.
`omp models` says DeepSeek V4.1 Flash takes images. That is a configuration line, not evidence.

Before any of this is built:

1. Render the capabilities page from the commit before the fix (`ef9ffd4^`) and from the fix, at
   1440 wide, light scheme, with the approved reference beside each.
2. Give each pair to `omp -p` on `deepseek-v4.1-flash:high` with the instructions `T look` would
   print, five times each.
3. It passes if the broken page is called broken at least four times in five, with the capability
   list named, and the fixed page is passed at least four times in five.

If it does not pass, I come back with the result before building: the choices then are another
model for `@route visual`, or a design that compares against references mechanically.

The trial is ten short one-shot calls. They run outside the team's budget, as the planner does, so
with the team running there would briefly be 21 sessions. I will run it at a cycle handover unless
you say it can run alongside.

## Changes by file

| File | Change |
|---|---|
| `auto-team.sh` | kind `visual` (roster check, goal text, advisor focus); `@render`, `@render-paths`, `@render-max`; `look`, `looked`, `shots`; the look rule in `reviewed`, `land`, `next`, `queue`, `wait`; the integrator's fallback; `doctor` lines; the pilot's archive step; the header comment |
| `omp_session.py` | list the files an agent's sessions have read since a given time |
| `team-state.py`, `team-ui.py` | the `look` state and the "to look at" count |
| `README.md` | a section "Looking at pages: the `visual` kind", with the render command's contract and an example |
| `tests/fakes/omp` | a visual behaviour that reads the screenshots (or, for one test, does not) and calls `looked` or `reject`; `omp models` output with `input` |

## Errors

- **The render command hangs:** the time limit ends it, and it counts as failed.
- **The render command is broken for every item:** each look fails, the visual agent tells the
  integrator each time, and items pile up needing a look. The tasks line shows the count. Nothing
  lands from those paths until the command is fixed, which is the chosen behaviour. The operator
  can remove `@render` from the recorded roster to let them through.
- **The visual agent dies mid-look:** its lock goes stale after two hours, and the item is offered
  again.
- **`main` moves between the look and the landing:** the look stays valid. It is tied to the
  item's commit, not to `main`. A change that only breaks a page in combination with another item
  is not caught; that is the same limit the code review has.

## Testing

New `tests/test_look.py`, with a render command that is a small script writing fixed PNG files:

- An item outside `@render-paths` lands without a look.
- An item inside them does not land after `reviewed`; it lands after `look` and `looked`.
- `looked` refuses while a screenshot has not been read, and names it.
- `looked` refuses for screenshots of an older commit, and without the lock.
- A rejected and resubmitted item needs a new look.
- No PNG written: the look is recorded and the item lands.
- More than `@render-max`, and a failing command: no look is recorded, and the output says whose
  fault it is.
- The integrator is refused `look` while a visual agent runs, and allowed once it has stopped.
- `wait` wakes the visual agent for an item needing a look, and does not wake the gatekeeper.
- `roster_check`: `visual` without `@render`, and `@render` without `visual`.
- `doctor`: a text-only model for the visual agent is a FAIL.
- The handover archives the screenshots and prunes old ones.

## Rollout

- A roster without a `visual` agent behaves exactly as before.
- For multi-site, after this is merged, two changes in that repository:
  - `ops/auto-omp/render.sh`: build the sites the item touched, serve them, and screenshot the
    changed pages with Playwright's Chromium (already on dev-box) at 1440 and 390 wide, light and
    dark, copying the matching file from `docs/design/reference/` where one exists.
  - One of the 20 agents becomes `visual`. Which one is your call; I would convert `flex_a`, the
    floating builder, since the site lanes are the ones that slow down when looks queue up.
- The new roster takes effect at the next cycle's start.

## Risks

- **The model misses real breaks or rejects good pages.** The trial measures one page. In use, a
  wrong rejection costs an author a round trip, and a miss is what happens today. The log records
  every look and rejection, so the rate can be read after a cycle.
- **Looks become the bottleneck.** Each one is a build plus up to 30 images read. With one visual
  agent and five site lanes, items may queue. The count is on the tasks line; the remedy is a
  second visual agent or narrower `@render-paths`.
- **Reading images costs context.** A visual agent gets a fresh session after every item, like the
  others, which bounds it.
- **The read check proves the file was opened, not that it was understood.** It stops the cheapest
  failure, not every one.
