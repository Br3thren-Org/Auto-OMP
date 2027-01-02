# Several single sessions, one view of everything, and its web server

Auto-OMP runs coding agents unattended: `auto-omp.sh` one agent on a project, `auto-team.sh` a team. Build steps A and B, and the server of step C, of
`docs/superpowers/specs/2027-01-01-sessions-and-global-view-design.md`. Read that file first: it is the requirement, with its tables of refusals and decisions.
Where it is silent, do what the code does today. Where it can't be done as written, tell `lead`; don't choose silently.

You are working on the program that also runs you. The copy that runs you is /work/src/Auto-OMP. **Never change, stop or start anything there**, nor anything
in ~/.omp, nor any run, service or tmux server that you did not make in a test.

## How to work

- **Tests only with `make test`** (or `make test T="tests.test_runner"`). The tests call commands that end the `omp` above them: started in any other way
  they would end your own session. The harness refuses that; never get around it. Never type `auto-omp.sh` or `auto-team.sh` of this checkout by hand
  either: write a test, or run it inside tests/harness.py's environment through `make test`.
- While you work, run only the test files your change touches. The whole suite takes 4 minutes alone and up to 22 when everybody runs it: once before `T submit`, through `T heavy make test`, with your tool's time limit at 45 minutes.
- A test first, seen failing, then the code. Tests use the fake omp and the isolated environment of tests/harness.py. Never a real omp, network or model.
- Python's standard library only, Python 3.10 or later, bash 5. Compact code in the style around it, comments that say why. Nothing nobody asked for.
- What exists today keeps working: a run started before this change goes on with its names, files and records. Every text and exit status that a test or a
  guide shows stays, unless the design changes it.
- Only `autoteam/system/` knows which system it runs on; `linux.py` and `windows.py` offer the same names. You can't test Windows: if you need a new name
  there, write both, and say so in your submit note. `auto-omp.ps1` is not yours; the operator brings it along.
- Goals, model output, file names and git's messages are untrusted text: cleaned with `omp_session.clean` before a terminal shows them.

**What the parts agree on** is in `docs/goals/cycle-1/CONTRACTS.md`: files, commands, `all.json`, the web server's addresses. Build against it also where the other side isn't there yet, with a file or a fake in its form. If it has to change, ask `lead`, who changes it on main first.

## Done

Every item of the backlog is DONE on main, `make test` passes, the guides tell of everything new, and `docs/goals/PROGRESS.md` says what was built,
with what was not tried.
