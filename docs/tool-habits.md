# Keeping tool habits

Rules written in the goal hold for a whole session, but habits fade: in a long turn an agent drifts from
omp's `read`, `grep` and `glob` to `cat`, `rg` and `ls` in the shell, one call at a time. omp sends the goal
again only when the agent ends its turn, which can take hundreds of calls. Two options work against
that. Both are off by default, for teams and for solo runs:

| | Team (a line in the roster) | Solo run (when you `start` it) |
| --- | --- | --- |
| Reminder card | `@remind general` | `AUTO_OMP_REMIND=general` |
| Your own card | `@remind ops/card.md` (from the top of the repo) | `AUTO_OMP_REMIND=card.md` |
| How often (default 15) | `@remind-every 15` | `AUTO_OMP_REMIND_EVERY=15` |
| Strict lookups | `@lookups strict` | `AUTO_OMP_LOOKUPS=strict` |

- **The reminder card** is a short text at the end of every agent's goal that comes back every 15 tool
  results while the agent works. It arrives beside a tool's output, so nothing is interrupted. The
  general card ([`remind-card.md`](../remind-card.md)) is about looking things up with the right tool and
  asking for several things at once. Write your own for what your agents forget, such as which skill to
  use before which work; copy the general lines into it if you want those too. Keep it to 5 to 10 lines:
  every repeat stays in the context.
- **Strict lookups** refuses a shell command that only looks something up (`cat`, `head`, `tail`, `nl`,
  `sed -n`, `grep`, `rg`, `find`, `ls`) and names the tool to use instead. A filter behind a pipe
  (`make test | tail -5`) still works. It switches on omp's bash interceptor, so omp's built-in rules
  apply too: `sed -i` goes to `edit`, `echo ... > file` to `write`, and a dev server or watcher has to be
  started as a named service. It only covers shell commands; skills and other habits need the card.

What they did in a trial of 16 runs (one agent, the same four backlog items each time, about 60 model
calls a run, DeepSeek V4.1 Flash, four runs per row):

| | Lookups with the proper tools | First half, second half | Tokens per run | Time per run |
| --- | --- | --- | --- | --- |
| Neither | 21% | 27%, 9% | 7.4M | 42 min |
| The card in the goal only | 66% | 76%, 54% | 8.6M | 46 min |
| The card, repeated | 84% | 86%, 78% | 9.7M | 48 min |
| Strict lookups, no card | 100% | 100%, 100% | 10.2M | 52 min |

So both cost tokens (most of them cached) and time, and whether the work itself gets better is not shown.
Both together, other models and cards about skills were not tried.

They take effect at the next start of the team or run. The architect gets them as well; the autopilot's
planner and Claude Code runs (`auto-claude.sh`) do not. `doctor` says which are on, and fails a card that
is missing or empty. A run keeps a copy of its card, so a changed card also counts from the next start. The
agents can edit a card in the repo: name it in [`@protect`](page-check.md#turning-it-on) if only you should.

A `start` by hand refuses a roster whose card is missing or whose setting makes no sense. The autopilot
starts its next cycle anyway, and so do you with `AUTO_TEAM_PREFLIGHT=0`: that line is left out, and
`status` and the view say so until a start has nothing to leave out:

```text
  problem: habits: the team runs without it: @remind: no such card, or nothing in it: /home/you/code/my-app/ops/card.md (it takes 'general', or a file in the repo) — put that right (the card, or the line in /home/you/.omp/auto-team/my-app/roster); it counts from the next start
```
