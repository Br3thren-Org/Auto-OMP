"""The planner: one agent, run once, that writes the next cycle's goal and backlog. auto-plan.sh is its command: it says what
the planner is given, and auto-claude.sh calls it too."""
import contextlib
import locale
import os
import re
import subprocess
import sys

from .board import read
from .doctor import backlog_tool, go
from .gitrepo import Stop, git
from .roster import TEAM_HOME, Roster, repo_root, route
from .system import cleaning_up, run_apart, within
from .texts import SELF

PLAN = os.path.join(os.path.dirname(SELF), "auto-plan.sh")
FORMAT = 3  # the status for a plan that is still not in the team's format after its one repair


def planner(*args):
    """The command: plan the next cycle and print the path of its GOAL.md."""
    # Told to end, it ends the agent first (run_apart).
    with cleaning_up(lambda: None):
        try:
            if len(args) < 2:
                raise Stop(f"usage: {PLAN} <repo> <omp|claude> [previous-goal-file]")
            return plan(*args[:3])
        except (Stop, OSError) as e:
            sys.exit(f"auto-plan: {e}")


def say(text):
    print(f"auto-plan: {text}", file=sys.stderr)


def plan(repo, harness, previous=""):
    top = repo_root(repo)
    if harness not in ("omp", "claude"):
        raise Stop("harness must be omp or claude")
    done = read(previous).rstrip("\n") if os.path.isfile(previous) else "(none recorded)"
    go(top)
    n = 1 + max((int(m[1]) for d in os.listdir("docs/goals") if os.path.isdir(f"docs/goals/{d}") and (m := re.fullmatch("cycle-([0-9]+)", d))),
                default=0) if os.path.isdir("docs/goals") else 1
    rel, recorded = f"docs/goals/cycle-{n}", f"{TEAM_HOME}/{os.path.basename(top)}/roster"
    goal, backlog = f"{rel}/GOAL.md", f"{rel}/BACKLOG.md"
    roster = Roster(recorded if os.path.isfile(recorded) else os.devnull)
    models = models_for(recorded) if harness == "omp" else []

    def run(prompt):
        prompt = prompt.replace("\0", "")  # as in a shell: no argument can hold one
        return any(run_omp(m, prompt, goal) for m in models) if harness == "omp" else run_claude(prompt)

    def written():
        return os.path.isfile(goal) and os.path.isfile(backlog)

    def commit(message):
        git("add", goal, backlog, check=True)
        git("commit", "-q", "-m", message, "--", goal, backlog, check=True)

    def lint():
        """Whether the team's tools read the backlog as it is meant, and team-backlog.py's lines about it."""
        with open(backlog, "rb") as f:
            return backlog_tool("lint", f, backlog, os.path.getsize(goal), True, roster)

    if not run(prompt(n, rel, roster, done)):
        raise Stop(f"planner ({harness}) failed" + (" with every model" if harness == "omp" else ""))
    if not written():
        raise Stop(f"planner did not write {rel}/GOAL.md and BACKLOG.md")
    # Commit the plan ourselves if the planner forgot (only these two paths).
    if git("ls-files", "--error-unmatch", goal, backlog).returncode:
        commit(f"plan: cycle {n} goal and backlog")
    passes, lines = lint()
    if not passes:
        fails = "\n".join(starting("FAIL", lines))
        # No FAIL line means that the check itself stopped on the file, which the planner can't be asked to fix.
        if not fails:
            raise Stop(f"could not check {backlog} (the error is above); it must be UTF-8 text: fix it and commit it before a team starts on this cycle")
        say("the backlog is not in the team's format; sending it back to the planner once")
        print(fails, file=sys.stderr)
        run(repair(n, rel, fails))
        if not written():
            raise Stop(f"the planner removed {rel}/GOAL.md or BACKLOG.md while repairing the backlog; get them back from the last commit "
                       f"that has them (git -C {top} log --oneline -- {rel})")
        if git("status", "--porcelain", "--", goal, backlog).stdout:
            commit(f"plan: repair cycle {n} backlog")
        passes, lines = lint()
        if not passes:
            say(f"{backlog} is still not in the team's format after one repair. Fix the lines below in it and commit it before a team starts on this cycle:")
    for line in starting("warn" if passes else "FAIL", lines):
        print(line, file=sys.stderr)
    # Counted after the repair: an item the team could not see at first counts once it is fixed, and a backlog with too few
    # items the team can see is no plan, whatever else is wrong with it.
    items = len(re.findall(r"^- \[ \]", read(backlog), re.M))
    if items < 10:
        raise Stop(f"{backlog} has only {items} open items")
    print(f"{top}/{goal}")
    return 0 if passes else FORMAT


def starting(word, lines):
    return [l for l in lines if l.startswith(word)]


def models_for(roster):
    """What to try, one after the other; "" is omp's own default. AUTO_PLAN_OMP_MODEL wins, else the roster's
    "@route planner" line with that tier's "@fallback"."""
    asked, routed, fallback = os.environ.get("AUTO_PLAN_OMP_MODEL", ""), "", ""
    if not asked and os.path.isfile(roster):
        routed, _, _, fallback = route.resolve(route.load(roster)[0], os.devnull, os.devnull, "planner")
    other = os.environ.get("AUTO_PLAN_OMP_FALLBACK") or fallback
    return [asked or routed] + ([other] if other else [])


def run_omp(model, prompt, goal):
    """Whether that model answered and the goal's file is there."""
    name = model or "the omp default model"
    say(f"planning with {name}")
    if not run_apart(within(3600, ["omp", "-p", "--approval-mode", "yolo", *(["--model", model] if model else []), prompt]), stdout=sys.stderr) and os.path.isfile(goal):
        return True
    say(f"{name} failed")
    return False


def run_claude(prompt):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": os.environ.get("AUTO_CLAUDE_PROFILE") or os.path.expanduser("~/.claude-auto")}
    return not run_apart(within(3600, ["claude", "-p", "--permission-mode", "bypassPermissions",
                                       "--model", os.environ.get("AUTO_PLAN_CLAUDE_MODEL") or "sonnet", prompt]), stdout=sys.stderr, env=env)


def prompt(n, rel, roster, prev_text):
    """What the planner is told: the team's lanes and gate, the roadmap and the goal before are part of it."""
    count = len(roster.agents)
    max_items = min(count * 3, 100) if count > 8 else 60
    min_items = max_items * 2 // 3 if count > 8 else 30
    # Area briefs (docs/goals/roles/<area>.md, printed to agents when they claim an item) name areas too.
    briefs = re.findall(r"^docs/goals/roles/(.*)\.md$", git("ls-tree", "--name-only", "main", "docs/goals/roles/").stdout, re.M)
    names = [a.lanes for a in roster.agents] + [b for b in briefs if b != "README"]
    areas = {area for name in names for area in name.split(",")} - {"", "*"}
    # In the order sort gives them in the caller's language, or byte by byte if the system doesn't have that one.
    with contextlib.suppress(locale.Error):
        locale.setlocale(locale.LC_COLLATE, "")
    area_rule = f"""
     Use these area names, which are the team's lanes (agents take items in their own lanes first, in the order the roster lists them): {",".join(sorted(areas, key=locale.strxfrm))}. Add a new area only for work none of them fits.""" if areas else ""
    # What the fast lane already proves, so the planner doesn't send that work to the live lane.
    gate = roster.value("fast-gate")
    gate_rule = f" Every item without [stack] lands after this gate passes, so whatever it covers needs no [stack]: {gate}" if gate else ""
    kept = git("show", "main:docs/goals/ROADMAP.md")
    roadmap = (read("docs/goals/ROADMAP.md") if kept.returncode else kept.stdout).rstrip("\n")
    roadmap_rule = f"""
   The project has a roadmap, docs/goals/ROADMAP.md, printed below. Plan this cycle as the next step along it: pick the unfinished roadmap work that matters most now, and keep the roadmap's standards and limits. If every phase of the roadmap is met, choose freely as above.

Roadmap (docs/goals/ROADMAP.md):
---
{roadmap}
---
""" if roadmap else ""
    return f"""You are the planner for an autonomous coding team that works on this repository 24/7. Its previous goal is finished. Plan the next cycle. You are running unattended: never ask questions, decide.

1. Study the repository: README, docs (ADRs, architecture, capabilities), progress, backlog and blockers files, the git log, the code layout, and the previous goal below. Check what was actually finished and what is still open, blocked or WONTFIX.
2. Choose the most valuable next goal for this project's users: open blockers, real gaps, hardening, reliability, performance, test depth, UX, docs, and WONTFIX items that have become feasible. Don't repeat finished work.{roadmap_rule}
3. Write two files:
   - {rel}/BACKLOG.md: {min_items} to {max_items} concrete items, each small enough for one agent to implement and test in about two hours, ordered by priority and grouped by area, one per line in this format:
     - [ ] c{n}-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
     P0 items are required for the cycle's Definition of Done, P1 are expected, P2 are nice to have. Write "needs: c{n}-NNN, ..." only for items that must be DONE on main first (agents can't claim an item until its needs are DONE); leave it out when there are none, and avoid long chains so many agents can work in parallel.{area_rule}
     Add [stack] only to items whose acceptance can't be checked without real running services: the container stack, a sandbox, host networking, or a measurement on them. It puts an item in a slow batch, so never add it just because the item concerns that area. Unit and contract tests, builds, and browser or accessibility tests that stub the backend's replies are not [stack] when the repository can run them without the stack. If one small part of an item needs live services, split that part into its own [stack] item.{gate_rule}
     Add [tester] to items that only the integrator may do: work that is mainly editing the backlog, progress or blockers files, tagging, releasing or pushing. The other agents skip them; the integrator does them itself.
   - {rel}/GOAL.md, under 3500 characters: the mission (2 to 4 sentences); the loop (pick the highest-priority OPEN item in {rel}/BACKLOG.md, implement it, test it, mark it [x] with DONE(<sha>) or WONTFIX(<reason>), commit); the quality bar and gates, reusing the project's existing gates and conventions; a milestone tag cycle-{n}.N every 10 finished items; and the Definition of Done: every item DONE or WONTFIX with a reason, the full gates green, and a summary of the cycle added to the progress file.
4. Change no code. Commit only those two files, with explicit paths, even if other files are modified: git add {rel}/GOAL.md {rel}/BACKLOG.md && git commit -m "plan: cycle {n} goal and backlog". Push if the repository has a remote.
5. Reply with the path {rel}/GOAL.md and nothing else.

Previous goal:
---
{prev_text}"""


def repair(n, rel, fails):
    return f"""You are the planner for an autonomous coding team. You wrote {rel}/BACKLOG.md and {rel}/GOAL.md for its next cycle, and the team's tools cannot read the backlog as it is. You are running unattended: never ask questions.

Fix every problem below in those two files and change nothing else. An item is one line:
  - [ ] c{n}-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
with 'needs: ...' left out when there are none, and [stack] or [tester] after the parentheses when it applies.
Then: git add {rel}/GOAL.md {rel}/BACKLOG.md && git commit -m "plan: repair cycle {n} backlog". Push if the repository has a remote.

The problems:
{fails}"""
