# The team that builds several sessions, the view of everything and the web server

A team of 16 omp agents works on Auto-OMP, by `docs/superpowers/specs/2027-01-01-sessions-and-global-view-design.md` (steps A and B, and the server of step C). The pages of
step C are not in it: they get a design of their own first, with pictures to choose from.

| File | Becomes |
| --- | --- |
| `GOAL.md`, `BACKLOG.md` (44 items), `CONTRACTS.md` | `docs/goals/cycle-1/` in the team's own clone |
| `team.roster` | the team's roster |

**Where.** A clone `/work/src/Auto-OMP-dev` on dev-box. Its `origin` is a bare repository beside it, not GitHub. The team's work comes to GitHub as pull requests that
the operator merges, without the team's `docs/goals`. `/work/src/Auto-OMP`, which runs the team, is not touched.

**When.** After #42 (the tests would else end the agents that run them) and after part 3 for Windows, which changes the files that the view of everything builds on.

**Windows.** `auto-omp.ps1` gets the same as `auto-omp.sh`, beside the team and not by it: there is one Windows test machine.

**How many.** 11 items can be claimed at the start, then 12 and 11. So 16 agents: 11 builders, 2 reviewers, a gatekeeper, an auditor and the integrator. Up to 20 are of use when the pages come.

| Decision | Cost if it is wrong |
| --- | --- |
| The team starts after part 3 | days of waiting, if part 3 takes long |
| The same models as BrowserScope's team | weaker code in the hard parts; reviews and the audit are there for it, and a model is one line |
| The autopilot is off: one cycle, then a look at it | the team waits for the operator at the end |
