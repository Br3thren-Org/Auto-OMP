# Watching the team: `view`

`view` opens the overview, which fits an 80x24 (or narrower) SSH terminal:

```text
app  BUILDING  up 2h05m  cycle 4  autopilot on
! coder1: auth: Invalid API key — fix the key, then retry
workers 2 running 1 waiting 1 BLOCKED 0 FAILED 0 stopped
tasks 10/40 done · 2 in progress · 3 queued (1 reviewed) · 2 blocked
  agent  state    item    for  model           doing
  lead   gate     batch…  12m  fake/strong     Running the live gates
> coder1 BLOCKED  c4-015  31m  fake/balanced   auth: Invalid API key
```

`cycle` is the cycle the team is working on: the N of the newest `docs/goals/cycle-N`, as in its item ids.

The second line is the team's most pressing problem. A push that origin rejects comes first: when a
landing can't push, the line (and `status`) says how many commits `main` is ahead of origin and quotes
git's reason, followed by whatever else is wrong. It stays until a push succeeds, a later landing's or
one you make by hand. The work is landed locally in the meantime.
A [page check](page-check.md) that could not run shows there too, and so does a line of the
roster that git refuses, each followed by whatever else is wrong.

Token counts are measured, for each agent's current session. Cost is omp's own estimate from its price table.

| Key | Does |
| --- | --- |
| ↑ ↓ (or j k, or a click) | select an agent |
| Enter | open that agent's live session in a window |
| l | follow its logs (Ctrl-c closes them) |
| c / r | cancel / retry it, after y. Offered only when the runner can do it |
| g | the grid: every agent's live screen at once |
| s | the system panel on / off |
| m | order its processes by memory, and back to CPU |
| ? | all keys and what the states mean |
| q | detach; the agents keep running, and `view` comes back to the same place |
| Ctrl-a o, Ctrl-a g, Ctrl-a ? | the overview, the grid, the help, from any window |
| Ctrl-a + / Ctrl-a - | one more / one fewer tile per page of the grid |
| Ctrl-a t | type the number of tiles per page, 1 to 32 |
| Ctrl-a n / Ctrl-a p | the grid's next / previous page |

An agent's screen has one size. While you have an agent's own window open in front, its screen is the size
of that window; otherwise it is the size of its tile in the grid, so the grid shows each screen whole. The
change takes a moment when you move between the two.

The overview is always there to come back to: if its program ends it starts again within a few seconds,
and if its window is closed it is built again.

The top bar has the same as buttons. **BLOCKED** means the agent's calls keep failing with an error that
retrying can't fix (a refused key, billing, an unknown model): fix the cause, then press r. **FAILED** means
the runner gave up starting it. `retrying` is a temporary provider error; the runner tries again by itself.

- `cancel` stops the agent and the tests it started through `T heavy`. Its claim, branch and worktree are
  kept, and `retry` continues the same session. It is refused while a landing is in progress.
- **The grid** (`view --grid` opens it directly): click a tile to enlarge it, then clicks and typing go to
  that agent; "◀ All agents" shrinks it back. Ctrl-a g only goes to the grid, and leaves an enlarged tile as it is. The agent buttons are coloured by state. The grid shows up to 32
  agents at once in even tiles, laid out for the terminal's size; `view --grid 4` (or any number from 1 to
  32) shows that many per page, with ◀ ▶ to page through the rest. Mirroring every agent's live screen
  costs CPU (fewer tiles cost less), so close the window (Ctrl-a &) when you aren't using it.
- **The system panel** (the overview only, never the grid) shows the host under the agents, in the
  rows they leave free: the busiest processes on the left and, to their right, the meters over a cell
  for each CPU thread.

  ```text
      pid  cpu%    mem  agent   name       cpu  17%        ███░░░░░░░░░░░░░░░░░  load 2.8 4.0 6.7 · 32 cores · 64°C · ccd 64° 40°
  2818263    53   260M  pure_b  node       mem  16.1/125G  ███░░░░░░░░░░░░░░░░░  avail 109G · swap 46.5M/8.0G
  2692371     8   432M  hap_b   omp        gpu  3%         █░░░░░░░░░░░░░░░░░░░  amd · vram 17.3/31.9G · 24°C
  2725691     8   491M  flex_b  omp        disk 31.2G/1.8T ░░░░░░░░░░░░░░░░░░░░  /work · net ↓28.9K/s ↑143K/s
   100834     6   4.7M  -       btop        0 ███████████░░░░░░░░░  53%    8 ██░░░░░░░░░░░░░░░░░░   8%   16 ███░░░░░░░░░░░░░░░░░  17%
  2818486     5  70.2M  pure_b  npm         1 █████████████░░░░░░░  65%    9 ██░░░░░░░░░░░░░░░░░░   9%   17 ███░░░░░░░░░░░░░░░░░  15%
  ```

  `cpu` is the whole machine, with the load averages and its temperature. The temperature is the
  package's, followed by what the sensor reports beneath it: each chiplet (`ccd`) on AMD, the range
  over the cores on Intel. The thread cells are numbered down each column, and on an Intel host with
  one CPU each cell ends with its core's temperature; AMD has no sensor per core. A process's `cpu%`
  is of one core, so it can pass 100, and `agent` names the agent whose worktree it runs in (the
  integrator for the main checkout). `disk` is the filesystem holding the repo, and `net` counts the
  physical network cards. A GPU line appears for each AMD, Intel and Nvidia card: AMD and Intel are
  read from `/sys` (Intel's figure is the time it was not idle), Nvidia through `nvidia-smi`.
  The two halves need a terminal 131 columns wide; a narrower one has the meters above the processes,
  with the threads as a one-row strip (`thr`), which is also what a host with more threads than fit as
  cells gets. Agents come first: a shorter terminal shows fewer processes and thread rows, then only
  the meters, and a full team at 80x24 leaves the panel no room. It is read every 2 seconds on Linux
  only and costs under 1% of one core while it is on, also when another window is showing, so `s`
  turns it off.
- **⚡ and 👁 monitors** (top bar, on terminals at least 170 columns wide, or 220 in the grid): the workers' and the advisors'
  input, output and cached tokens/s and cache hit rate over 5 minutes, for each LLM provider
  (for example `openscale` and `openai`), kept apart because an advisor sends the agent's whole
  context, often to another provider.

The view only shows state; closing or killing it changes nothing. It reads the claims and queue in
`.git/auto-team`, the runner's files and omp's session records, never the agents' screens. It runs on its
own tmux server with its own settings (your `tmux.conf` isn't loaded there).

**Without tmux windows:** `status` prints the same per agent, `status <repo> --json` gives the whole snapshot
for scripts, and `logs` and `report` are plain text. (The agents themselves still each live in a tmux server.)

`auto-team.sh rate <repo> [seconds] [--watch | --short | --short-advisors]` prints the same figures in
detail (default: the last minute): workers and advisors on separate lines, each with uncached input,
cache reads and writes, output, hit rate and providers, then one line per LLM provider with its
in/out/cached tokens/s (and an `each llm` summary across workers and advisors), and a bar per agent. `--short` and
`--short-advisors` are the two one-line monitors (default: the last 5 minutes), with one segment per
LLM provider (input, output, cached, hit rate). It reads token usage from omp's
session files, so it is the real rate, not a sum of the live counters (which only show while an agent
is streaming).

## On Windows

The view runs in psmux and is used as above. It needs one package, as Python for Windows cannot draw the overview without it;
`view` says so if it is missing, and everything else works without:

```powershell
python -m pip install windows-curses
```

It was tried on Windows 11 only, with psmux 3.4.0, and says so in one line if another version is installed.

What is different:

- There is no system panel, and so no keys `s` and `m`.
- The line below the grid's tiles takes what you type while no tile is enlarged. On Linux that goes to the selected tile's agent.
  The mouse wheel does nothing until a tile is enlarged.
- When a window ends, the overview comes. On Linux it is the window that you were in before.
- A tile's title is in one colour. The agent buttons have the colours of the states.
- While the grid is open, an agent's screen has the size of the terminal that was used last, also if you have attached to the agent
  elsewhere.
- Mirroring 4 idle agents costs about a tenth of one core.

The view's keyboard prefix is Ctrl-a, so Ctrl-b still reaches the agent's own tmux. Ctrl-b d detaches
only that mirror, and it reattaches.
