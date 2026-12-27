# Steering a running team

Three commands let you change course without stopping the team, editing the backlog by hand or
checking out main. Each one waits for a landing in progress, commits straight onto main, pushes it
and leaves a line in the team log (`status` shows the latest). They work on a stopped team too, and
like a landing they refuse while some checkout has main checked out.

**Add work.** An item is a backlog line without its checkbox and id: the area, the size (`S`, `M` or
`L`), the priority (`P0`, `P1` or `P2`), `[stack]` or `[tester]` if it needs the live stack or the
integrator, then the title, a long dash and the acceptance criterion (which may start with
`needs: <ids>.`). Give several items, or `@file` with one item per line.

```bash
./auto-team.sh add ~/code/my-app \
  "api, M, P1: Rate-limit the login endpoint — a sixth attempt within a minute gets a 429" \
  "web, S, P2 [stack]: Say when to retry — needs: c8-012. The login form shows the wait"
# added to docs/goals/cycle-8/BACKLOG.md on main (3f2a9c1): c8-050 c8-051
```

The items go at the end of the newest cycle's backlog with the next free ids, which the command
prints; items the integrator has filed on `team/batch` that haven't landed yet count as taken. If
one item is malformed, none is added. Agents are shown a `P0` item before the `P1` and `P2` items of
its area, wherever it is in the file, so give urgent work `P0`. A title or criterion can't contain `DONE(`, `WONTFIX(`,
`BLOCKED(`, `[stack]` or `[tester]`, because the team would read those as the item's state or lane.
Every agent still running gets a message, so agents sitting in `T wait` wake up and find the items
in `T todo`.

Late in a cycle, mind the warning: once the integrator has completed the cycle's goal, the items
are still added but will most likely not be built in that cycle. The planner of the next cycle reads
the old backlog and may take open items up, but it chooses freely and nothing carries them over, so
check the next backlog and add them again if they are missing.

**Drop work.** `wontfix` closes an open item with your reason. It counts as DONE from then on:
nobody can claim it, and items that `needs:` it are no longer held back.

```bash
./auto-team.sh wontfix ~/code/my-app c8-031 "replaced by c8-050"
```

It refuses an item somebody has claimed or handed in for review, and names who: that work has to be
released or rejected first, or left to land. An agent claiming the item at the same moment either
gets there first, and `wontfix` refuses, or is refused itself.

**Land your own work.** `land-commit` takes a branch or commit that is in the repo (fetch it there
if you work in a clone of your own), merges it onto main, runs the team's fast gate on the result (and
its page check, if the roster has one) and, if it passes, moves main there. `--no-gate` skips both.
It goes round the team's review and `@protect`, so it is refused in an agent's session: agents land
with `T submit`, and the integrator with `T land-batch`.

```bash
./auto-team.sh land-commit ~/code/my-app hotfix/login
./auto-team.sh land-commit ~/code/my-app 4be7d20 --no-gate   # you have already tested it
```

On a merge conflict or a failing gate it prints the end of the output, exits 1 and leaves main as it
was. The merge and the gate happen in a temporary checkout beside the repo (`<repo>-land.*`, with
the repo's `.env`). It is a fresh checkout: a gate that relies on installed dependencies or build
output has to produce them itself, or you test the merge yourself and pass `--no-gate`.

The checkout is removed when the command ends, also when it fails or is interrupted (Ctrl-c, `kill`,
a dropped SSH connection): the gate is stopped first, and main stays as it was. Only a `kill -9` or
a power loss leaves it behind, possibly with the gate still running in it. That blocks nothing;
stop the gate if it runs, then remove the checkout with
`git -C <repo> worktree remove --force <repo>-land.XXXXXX`.
