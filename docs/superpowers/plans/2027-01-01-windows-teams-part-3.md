# Windows Teams, Part 3: The Live View, What Is Printed, and the Guide

> **For agentic workers:** the code of this plan exists and has run. Work it as reviews: superpowers:requesting-code-review for each section, one round of fixes each, then the whole proof.

**Goal:** the last part of step 6: on Windows a person can watch a team (`view`, `logs`, `report`, `rate`, `list`, `attach`), and somebody who follows only
`docs/windows.md` gets from an installed Auto-OMP to a running team of four. Then four real agents finish a cycle on the test machine.

**Spec:** `docs/superpowers/specs/2026-12-28-python-teams-design.md`, step 6 and "What is different on Windows".

**Before:** parts 1 and 2 (#38, #41) are merged. The prototype is the branch `proto/part-3`, made from `3ffb072`.

## Why the code is not written a second time

Parts 1 and 2 were prototyped, cut into tasks, and written again by another agent from the plan. That is a second pair of hands, and it costs most of a build. Here the
prototype was written as code to be merged, with its tests. So it is reviewed in four sections by agents who did not write it, each finding is fixed, and the whole is
proven. What is given up: a second writer sometimes notices what a reader does not. If a section turns out badly, that section is written again.

## Global constraints

- On Linux nothing changes: `tests/compare.py` against `a093a36` (main after #42) shows no step that differs, and the view sends the same tmux commands.
- Only `autoteam/system/` knows which system it runs on; both modules offer the same names.
- Python's standard library only. One exception: `view` needs `windows-curses`, which the user installs. Everything else works without it.
- psmux 3.4.0 is what the view was tried with. It says so if another version is installed.
- No window opens on the desktop by itself. Nothing is left running when a view has ended.

## Sections

| # | Section | Files | The reviewer asks above all |
| --- | --- | --- | --- |
| 1 | The view on psmux | `autoteam/system/windows.py` (the live view), `autoteam/system/mirror.py`, `tests/windows/test_view.py` | Can keys or a terminal's answers reach an agent's session? Is anything left: updater, mirrors, locks? What if two open it at once? |
| 2 | What the view shares | `autoteam/view.py`, `autoteam/system/linux.py`, `team-state.py`, `team-ui.py`, `team-grid.py`, `tests/test_ui.py` | Is Linux the same, command for command? Was anything moved that now runs in another order? |
| 3 | What is printed | `autoteam/status.py`, `team-state.py`, `team-rate.py`, `team-route.py`, `texts.py`, `cli.py`, `auto-team.ps1`, `auto-omp.ps1` (`attach`), their tests | Does a reader ever keep the runner from writing or removing a file? Does each message name a command that works where it is read? |
| 4 | Guide and workflow | `docs/`, `README.md`, `.github/workflows/windows.yml` | Follow the guide literally on the test machine, with the fakes, by somebody who has not seen it. Every sentence that fails is a finding. |

Sections 1 to 3 are reviewed side by side, section 4 after their fixes.

## The proof

- [ ] Linux: the whole suite, Python 3.10 and 3.14, `tests/compare.py`, `tests/bench.py team`
- [ ] Windows test machine, as GitHub's machines are set up: every module that applies, one or two at a time
- [ ] GitHub's Windows machines: all parts of the workflow, `test_view` among them
- [ ] The guide from its first line, in a new account made for this on the test machine. Programs that are installed for everybody are there already, so it is not quite a
      clean Windows
- [ ] **Four real agents:** the guide's example project, the autopilot for one more round, a restart of Windows in between. What is looked at: no item lands twice
      or is lost, every agent comes back, `report`'s tokens and cost, windows that open, memory and CPU with the grid open. The operator names the model and agrees to the cost first.
- [ ] The view in Windows Terminal, which a person uses, and not only inside psmux

Then the pull request. Merging it needs the operator's word.

## What the prototype has shown

Commit `2c68a6b` of `proto/part-3`, with stand-ins for omp and psmux 3.4.0:

| Where | What | Result |
| --- | --- | --- |
| Linux | the whole suite | 624 tests; 3 failed, as they do with `3ffb072`: the tests' services may not use Docker there. They pass where they may, and #42 gives the tests a stand-in |
| Linux | `tests/compare.py` against `3ffb072` | 565 steps, no difference |
| Linux | the tmux commands of `view`, old and new | 28 while it is built, the same in the same order; 135 different ones in all, the same |
| Windows | `test_view`, `test_ui` | 53 tests, no failures, 2 skipped |
| Windows | the other modules named in the workflow, and `test_agents`, `test_steer`, `test_landing`, `test_life` | 461 tests, no failures, 58 skipped. They ran on the one or two commits before; what came after is used by the view only |
| Windows | from `view` to a filled overview | 3.4 to 4.4 s |
| Windows | the open grid of 4 idle agents | 7 to 9% of one core, without the agents' own servers |

Faults in merged code that it found, all fixed in the branch:

- `auto-omp.ps1 attach` from inside another psmux could type a terminal's answers into the agent's session (12 attached at once: 3 of 3 tries; one at a time: never).
- `auto-team.ps1 ... | Select-String` garbled letters such as `ü`.
- `attach` left processes behind if only its own program was ended.
- Problem lines and `help` named `auto-team.sh`.

## Decisions to check

| Decision | The other way | Cost if it is wrong |
| --- | --- | --- |
| The prototype is reviewed in sections and not written again | write it again from this plan | a fault that only a second writer would have noticed |
| The view's buttons are small empty windows of psmux, as it has no clickable ranges of its own | keys only | about 1.4 MB for each, 20 of them for a team of 12; a later psmux may need another way |
| The updater speaks to psmux' own port and reads its files | a psmux client for it | another psmux version can break the view. It says which one it was tried with and goes on |
| `view` and `attach` refuse without a terminal; `ssh -T` counts as none | hang, as psmux does | one has to use `ssh -t`, which nobody has tried yet |
| Problem lines name `python <Auto-OMP>/autoteam` | `auto-team.ps1` | longer lines; they work in PowerShell, cmd and Git's bash |
| The guide's example starts with the autopilot off | on | one more step for whoever wants it |
| `view` needs `windows-curses` | a screen of our own | one more installation; the package follows new Python versions late |

## Not tried

Real agents, more than 12 agents, Windows Terminal, Windows 10, another psmux, GitHub's machines, and the guide on a clean Windows. All but Windows 10, another psmux and more
than 12 agents are part of the proof above.
