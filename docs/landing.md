# How work lands

`T` is the team tool, `auto-team.sh`, as the agents call it. A reviewed item reaches `main` by one of two
lanes, and its tags decide which:

| | Fast lane | Live lane |
| --- | --- | --- |
| Items | those without `[stack]` or `[tester]`: most of them | those tagged `[stack]` or `[tester]` |
| Gate | `@fast-gate`, default `make test` | the project's full live gates, on a running stack |
| Landed by | the `gatekeeper`, with `T land` | the integrator, with `T land-batch` |
| How many at once | up to `@land-max` (default 6) | a batch of about 12 |

With most items in the fast lane, batches stay small, and dependants of fast items unlock within minutes
instead of waiting hours for a live gate.

Because the fast lane moves main at any time, **nobody checks out main**: the integrator works on
`team/batch` and the others on their own branches. Landings take a lock, so they never race each other or
the integrator.

## The fast lane

`T land` (no arguments):

1. takes every reviewed fast item, oldest first, up to `@land-max`, and merges them onto main
2. runs the fast gate once for the whole group, in a CPU slot
3. moves main forward, marks the items DONE, pushes and accepts them

A failed gate is rerun once, so a timing flake under load doesn't reject a good batch (`@gate-retries N`,
default 1; a real fault fails every run). `T land --only <item>...` lands exactly the named items.

A gate that runs something git ignores (`.venv/bin/pytest`, `node_modules/.bin/jest`) passes here, in a checkout
that keeps what was once installed in it, and fails in `land-commit` and `doctor --gate`, which use a fresh one.

A roster `gatekeeper` does this full time; without one, the integrator does it before each batch.

### When a group fails the gate

`T land` narrows the group down itself:

- It halves the group until the culprit fails alone, and lands the items that pass on the way.
- It gives the rest one more try without the culprit. If they fail too, main or a flake is the likelier
  cause, so it stops and leaves them queued.
- Items that conflict are left out.
- Edits made to tracked files in that checkout while the landing ran, by the gate or by you, are taken out
  before the next try. They are saved as `.git/auto-team/land-<time>.patch`, and `T land` prints the command
  that brings them back. It is only for whoever made them: the gate's own changes, brought back, would stop
  the next `T land`. The command changes nothing if they don't fit what is checked out by then; they always
  fit the commit that the line names. After a page check this happens also when the check passed. Changes
  that are there before the landing's turn comes stop it instead.

It prints LANDED, CONFLICT and FAILED lines, and the gatekeeper rejects the culprit with the evidence.

## The live lane

`[stack]` and `[tester]` items are gated in batches because live gates are slow. One integrator gates them
for the whole team:

1. `git switch -C team/batch main`, then merge up to about 12 queued items, oldest first. When more than
   20 are queued it takes up to about 25, reviewed ones first, so one gate run covers more work.
   Reviewed items get a skim and the rest a full review. It runs the team's tests (`make test`, or
   the whole fast gate if that has none) along the way and rejects any item that breaks them.
2. Run the full live gates once on `team/batch`.
3. If they pass: record the evidence in the progress file on `team/batch`, then
   `T land-batch <item>...`. It merges any newer main (fast-lane landings) into the batch, moves main
   to it, marks the items DONE, pushes and accepts them. The integrator then deletes the merged
   branches and starts a fresh session (`T fresh`).
4. If they fail: find the culprit (rebuild without it, or bisect), reject it with the evidence and gate
   the rest again.

A failure in a test whose file and covered code no batch item changed (`git diff --stat
main...team/batch -- ...`) is main's, typically a fast-lane landing the live gates never ran on: the
integrator files it as a P0 item and lands the batch anyway instead of bisecting.

## The batch cap

A live batch may stay open for `@batch-cap` minutes (default 60; `T queue` and the `lead` tile show its
age). Past the cap the integrator stops debugging, rejects the items a failing check points at, turns a
failure no item owns into a P0 backlog item, and lands the rest.

The cap is enforced, not just asked for:

- **Git hooks in the repo** (`pre-merge-commit`, `pre-commit`, written only where the project has none of
  its own) refuse new item merges into an over-cap `team/batch`, while merging main in stays allowed. They
  refuse any other commit on it except reverts and `docs/goals/` edits: a failing item goes back to its
  builder instead of being debugged on the batch.
- **The autopilot** reminds the integrator through its inbox once the batch passes the cap. 30 minutes past
  it, it ends the integrator's session (at most once every 30 minutes) with a note to land, reject or file
  what's there.
- **Nothing running is wasted.** It never ends the session in the middle of a test, gate, build or stack
  command. A running command holds the restart off for at most 45 minutes.
- **The note carries what is known:** the FAILED lines and test summaries from the ended session's output.
  From the second ended session on the same batch it says not to rebuild the stack or rerun the full
  suites, only the failing tests.
