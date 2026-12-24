# Architect Handoff Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `auto-team.sh architect <repo> <brief> @roster` takes a repository from a brief to a running team, unattended, and every backlog a planner writes is checked in the team's own format before a team starts on it.

**Architecture:** The architect is a solo `auto-omp.sh` run in the main checkout, recorded in the team file as `PHASE=architect`. The team's existing pilot service owns the handoff: when the architect's goal completes it runs `doctor --handoff`, restarts the architect with the failures (twice at most), then starts the team. The backlog check is one new mode of `team-backlog.py`, used by `doctor`, by `auto-plan.sh` and by the pilot.

**Tech Stack:** bash 5, Python 3 standard library, tmux, systemd user units, `unittest` with the repository's `tests/harness.py` (isolated HOME, fake `omp`, fake `systemctl`).

**Spec:** `docs/superpowers/specs/2026-12-24-architect-handoff-design.md`

## Global Constraints

- No new dependencies. Python: standard library only. Shell: bash, coreutils, git, tmux.
- Every `ok` / `warn` / `FAIL` line names the check first (`backlog format: ...`) and says how to fix what is not ok. `doctor` exits 1 if any line is FAIL.
- A roster or a backlog that passes today's `doctor` must still pass, except for a line the team's parser would drop or misread.
- `AUTO_TEAM_PREFLIGHT=0` still skips the start checks. The pilot's own `start` calls always pass it.
- Tests run in `tests/harness.py`'s `Env`: nothing may reach the real user manager, the real `~/.omp`, or the network.
- Run tests with `PY=/home/pure/.local/share/mise/installs/python/3.12/bin/python3; PATH="$(dirname $PY):$PATH" $PY -B -m unittest <module>`.
- Messages and comments are written for the operator: plain words, the command to run next, no internal names.
- The scripts are edited while teams run from another checkout. Never edit `/work/src/Auto-OMP` in place.
- State files live in `~/.omp/auto-team/<name>/` (`$TEAM_HOME/$name/`): `architect`, `brief.md`, `architect.md`, `repair.md`, `handoff-since`, `handoff-repairs`, `handoff-seal`, `handoff-gate.log`, `handoff-check.log`, `plan-failed`.
- The agents' `PATH` is `$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin`, defined once (Task 4).

## Review Focus

1. **An architect that finishes within one pilot pass.** The handoff must still happen. (Task 6: `test_an_architect_that_finishes_at_once_is_still_handed_over`.)
2. **A backlog an integrator has edited by hand mid-cycle** (closed lines in odd forms, `BLOCKED(...)` on open lines, items added with `add`). `doctor` must not FAIL on it. (Task 1: the run over the three existing repositories, and `test_lines_closed_or_blocked_by_hand_are_left_alone`.)
3. **`architect` run on a repository that already has a team recorded and stopped** (multi-site today). It must reuse the name, keep `CYCLE`, and not start a second pilot. (Task 5: `test_architect_on_a_recorded_stopped_team`.)
4. **The remote is down when the checks run.** That uses up repairs the architect cannot fix; the final state must say which check failed and `architect --resume` must work once the remote is back. (Task 6: `test_resume_after_giving_up`.)
5. **The operator runs `stop` during the architect phase, then `resume`.** The solo run and the pilot both stop and both come back; the handoff still completes. (Task 6: `test_stop_and_resume_in_the_architect_phase`.)

---

## File Structure

| File | Responsibility after this plan |
|---|---|
| `team-backlog.py` | adds `lint()` and the `lint` mode; `doctor` mode prints its lines |
| `auto-plan.sh` | lints the plan, reruns the planner once with the errors, exits 3 if it still fails |
| `omp_session.py`, `auto-omp.sh` | `goal-state <dir> [since]`: read only sessions written at or after `since` |
| `agent-budget.sh` | `AGENT_PATH`, the agents' `PATH`, used by the unit and by `doctor --handoff` |
| `team-route.py` | `architect` as a `@route` target, falling back to `planner` |
| `auto-team.sh` | `architect` command, `PHASE`/`HOLD` in the team file, `doctor --handoff`, the pilot's architect step and plan-failed wait, `status`/`list` lines |
| `team-state.py` | stage `architect`, and the alerts for `held`, `failed` and `plan-failed` |
| `tests/fakes/omp` | `-p` runs `$FAKE_OMP_PLAN`; a goal without a role runs `$FAKE_OMP_ARCHITECT` |
| `tests/test_lint.py` (new) | the lint rules |
| `tests/test_handoff.py` (new) | the architect command, the checks, the pilot's step |
| `tests/test_plan.py`, `tests/test_doctor.py` | additions for the lint in the planner and in `doctor` |
| `README.md` | "Starting from a brief: `architect`" and the check table |

---

### Task 1: The strict backlog check

**Files:**
- Modify: `team-backlog.py` (new `lint()`, `lint` mode, `doctor` mode's arguments)
- Modify: `auto-team.sh` (`doctor_checks`: pass the goal's size; print the new lines)
- Create: `tests/test_lint.py`
- Modify: `tests/test_doctor.py` (one test)

**Interfaces:**
- Produces: `lint(text: str, name: str, goal_size: int, agents: list[str]) -> tuple[list[str], list[str]]` (fails, warnings). `name` is the backlog's path (`docs/goals/cycle-3/BACKLOG.md`), `goal_size` is the size of the `GOAL.md` beside it or `-1`, `agents` are `"<name>:<kind>:<lanes>"` strings.
- Produces: `team-backlog.py lint <name> <goal size> [<agent>...]` (backlog on stdin). Prints `FAIL backlog format: ...`, `warn backlog format: ...`, or one `ok backlog format: ...` line. Exit 1 if any FAIL.
- Changes: `team-backlog.py doctor <name> <goal size> [<agent>...]` (one new argument). It prints the lint lines after its `backlog:` line, at most 8 FAIL lines and then `FAIL backlog format: and N more`.
- Produces (shell): `goal_size <ref>` where `<ref>` is `main:docs/goals/cycle-N/BACKLOG.md`; prints the size in bytes of `GOAL.md` beside it, or `-1`.

- [ ] **Step 1: Write the failing tests** in `tests/test_lint.py`

```python
"""team-backlog.py lint: what the team's tools would drop or misread in a backlog."""
import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT  # noqa: E402

sys.path.insert(0, ROOT)
backlog = importlib.import_module("team-backlog")
NAME = "docs/goals/cycle-3/BACKLOG.md"
GOOD = "- [ ] c3-001 (core, S, P0): First — it does what the first item says\n"
AGENTS = ["lead:integrator:*", "a:builder:core", "b:builder:*", "r:reviewer:*"]


def lint(text, goal=100, agents=()):
    return backlog.lint(text, NAME, goal, list(agents))


class Lint(unittest.TestCase):
    def fails(self, text, *words, goal=100):
        fails, _ = lint(text, goal)
        self.assertTrue(any(all(w in f for w in words) for f in fails), fails)

    def test_a_backlog_in_the_teams_format_passes(self):
        text = GOOD + "- [ ] c3-002 (web, M, P1) [stack]: Second — needs: c3-001. It serves the page over the stack\n" \
                      "- [ ] c3-003 (core, L, P2) [tester]: Third — the progress file names every item\n"
        self.assertEqual(lint(text, agents=AGENTS[:2]), ([], []))

    def test_a_line_the_parser_would_not_read(self):
        for bad in ("  - [ ] c3-002 (core, S, P0): Indented — it does what it says here\n",
                    "* [ ] c3-002 (core, S, P0): Star — it does what it says here\n",
                    "- [] c3-002 (core, S, P0): No space — it does what it says here\n",
                    "- [ ]  c3-002 (core, S, P0): Two spaces — it does what it says here\n"):
            self.fails(GOOD + bad, "line 2", "would not see")

    def test_an_open_item_out_of_format(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): No criterion at all\n", "c3-002", "— <acceptance>")
        self.fails(GOOD + "- [ ] c3-002 (core, XL, P0): Size — it does what it says here\n", "c3-002", "S|M|L")
        self.fails(GOOD + "- [ ] c3-002 core, S, P0: No brackets — it does what it says here\n", "c3-002")

    def test_ids_belong_to_the_cycle_and_are_used_once(self):
        self.fails(GOOD + "- [ ] c2-002 (core, S, P0): Old id — it does what it says here\n", "c2-002", "c3-")
        self.fails(GOOD + "- [x] c3-001 DONE(abc1234) (core, S, P0): First — landed\n", "c3-001", "twice")

    def test_unknown_tags(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0) [live]: Tag — it does what it says here\n", "[live]")

    def test_needs_must_follow_the_dash_and_end_with_a_full_stop(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): Late — it works. needs: c3-001\n", "c3-002", "needs:")
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): No stop — needs: c3-001 it works as described\n", "c3-002", "needs:")

    def test_needs_that_cannot_hold(self):
        self.fails(GOOD + "- [ ] c3-002 (core, S, P0): Typo — needs: c3-009. It works as described\n", "c3-009", "not in this backlog")
        self.fails("- [ ] c3-001 (core, S, P0): Self — needs: c3-001. It works as described\n", "needs itself")
        loop = "- [ ] c3-001 (core, S, P0): A — needs: c3-002. It works as described\n" \
               "- [ ] c3-002 (core, S, P0): B — needs: c3-001. It works as described\n"
        self.fails(loop, "circle")
        earlier = GOOD + "- [ ] c3-002 (core, S, P0): Earlier — needs: c2-014. It works as described\n"
        self.assertEqual(lint(earlier)[0], [])  # another cycle's item: left alone

    def test_no_goal_beside_the_backlog(self):
        self.fails(GOOD, "GOAL.md", goal=-1)

    def test_warnings_do_not_fail(self):
        fails, warns = lint("- [ ] c3-001 (core, S, P0): Short — works\n", goal=4000, agents=AGENTS)
        self.assertEqual(fails, [])
        self.assertTrue(any("under 15 characters" in w and "c3-001" in w for w in warns), warns)
        self.assertTrue(any("GOAL.md" in w and "3500" in w for w in warns), warns)
        self.assertTrue(any("1 item" in w and "3 builders and reviewers" in w for w in warns), warns)

    def test_lines_closed_or_blocked_by_hand_are_left_alone(self):
        text = GOOD + "- [x] c3-002 DONE(abc1234) whatever the integrator wrote\n" \
                      "- [x] c3-003 WONTFIX(no longer wanted) (core, S, P0): Gone\n" \
                      "- [ ] c3-004 (core, S, P0): BLOCKED(needs the owner) Held\n"
        self.assertEqual(lint(text)[0], [])

    def test_what_passes_is_what_the_team_reads(self):
        text = GOOD + "- [ ] c3-002 (web, M, P1) [stack]: Second — needs: c3-001. It serves the page over the stack\n"
        self.assertEqual(lint(text)[0], [])
        got = {i["id"]: (i["area"], i["needs"], i["stack"]) for i in backlog.parse(text)}
        self.assertEqual(got, {"c3-001": ("core", [], False), "c3-002": ("web", ["c3-001"], True)})


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_lint`
Expected: every test errors with `AttributeError: module 'team-backlog' has no attribute 'lint'`.

- [ ] **Step 3: Implement `lint` in `team-backlog.py`** (after `not_for`)

```python
STRICT = re.compile(r"^- \[ \] (\S+) \(([^,()]+), (S|M|L), (P0|P1|P2)\)((?: \[[a-z]+\])*): (.+?) — (.+)$")
LOOKS_LIKE_ITEM = re.compile(r"^\s+[-*+] \[|^[*+] \[|^- ?\[")
NEEDS = re.compile(r"^needs: ([A-Za-z][A-Za-z0-9]*-\d+[a-z]?(?:, [A-Za-z][A-Za-z0-9]*-\d+[a-z]?)*)\. (\S.*)$")
FORMAT = "- [ ] <id> (<area>, S|M|L, P0|P1|P2)[ [stack]][ [tester]]: <title> — <acceptance>"
GOAL_MAX = 3500


def lint(text, name, goal_size, agents):
    """What the team's tools would drop or misread in the backlog: (fails, warnings)."""
    fails, warns, short = [], [], []
    m = re.search(r"cycle-(\d+)", name)
    prefix = f"c{m.group(1)}-" if m else None
    seen, needs, startable = {}, {}, 0
    for no, line in enumerate(text.splitlines(), 1):
        item = ITEM.match(line)
        if not item:
            if LOOKS_LIKE_ITEM.match(line):
                fails.append(f"line {no}: the team would not see this item; an item starts at the first column with '- [ ] <id> ': {line.strip()[:70]}")
            continue
        iid = item.group(2)
        if iid in seen:
            fails.append(f"line {no}: {iid} is in the backlog twice (also on line {seen[iid]}); the team goes by the last line")
        seen.setdefault(iid, no)
        if item.group(1) != " " or item.group(3) or "BLOCKED(" in line:
            continue  # closed, or held by hand: the integrator's wording
        if prefix and not re.fullmatch(re.escape(prefix) + r"\d+[a-z]?", iid):
            fails.append(f"line {no}: {iid} is not an id of this cycle; ids here start with {prefix}")
        s = STRICT.match(line)
        if not s:
            fails.append(f"line {no}: {iid} is not in the form '{FORMAT}'")
            continue
        tags, rest = re.findall(r"\[([a-z]+)\]", s.group(5)), s.group(7)
        for t in tags:
            if t not in ("stack", "tester"):
                fails.append(f"line {no}: {iid} has the tag [{t}]; the team knows only [stack] and [tester]")
        needs[iid] = []
        if rest.startswith("needs:"):
            n = NEEDS.match(rest)
            if not n:
                fails.append(f"line {no}: {iid}: write 'needs: <id>, <id>. <acceptance>' directly after the long dash")
            else:
                needs[iid], rest = n.group(1).split(", "), n.group(2)
        if "needs:" in s.group(6) or "needs:" in rest:
            fails.append(f"line {no}: {iid}: 'needs:' belongs directly after the long dash, once")
        if len(rest.strip()) < 15:
            short.append(iid)
        if not needs[iid] and "tester" not in tags:
            startable += 1
    for iid, wants in needs.items():
        for n in wants:
            if n == iid:
                fails.append(f"{iid} needs itself")
            elif n not in seen and prefix and n.startswith(prefix):
                fails.append(f"{iid} needs {n}, which is not in this backlog; the team would ignore that and let {iid} be claimed at once")
    hit = in_a_circle(needs)
    if hit:
        fails.append(f"{hit} is in a circle of needs: none of those items could ever be claimed")
    if goal_size < 0:
        fails.append(f"there is no GOAL.md beside {name}; every agent's request carries it")
    elif goal_size > GOAL_MAX:
        warns.append(f"GOAL.md is {goal_size} characters, over {GOAL_MAX}; it is sent with every agent's request")
    if short:
        warns.append(f"the acceptance criterion is under 15 characters for {len(short)} item{'s' * (len(short) != 1)}: "
                     f"{', '.join(short[:6])}{' ...' if len(short) > 6 else ''}")
    workers = sum(1 for a in agents if a.split(":", 2)[1] in ("builder", "reviewer"))
    if needs and startable < workers:
        warns.append(f"only {startable} item{'s' * (startable != 1)} can be claimed at the start, for {workers} builders and reviewers")
    return fails, warns


def in_a_circle(needs):
    """One id on a circle of needs, or None."""
    state = {}

    def visit(i):
        if state.get(i) == 1:
            return i
        if state.get(i) == 2:
            return None
        state[i] = 1
        for n in needs.get(i, ()):
            if n in needs and n != i:
                hit = visit(n)
                if hit:
                    return hit
        state[i] = 2
        return None
    for i in needs:
        hit = visit(i)
        if hit:
            return hit
    return None


def lint_lines(text, name, goal_size, agents, most=8):
    """The lint as doctor lines; True if nothing failed."""
    fails, warns = lint(text, name, goal_size, agents)
    for f in fails[:most]:
        print(f"FAIL backlog format: {f}")
    if len(fails) > most:
        print(f"FAIL backlog format: and {len(fails) - most} more")
    for w in warns:
        print(f"warn backlog format: {w}")
    if not fails and not warns:
        print(f"ok backlog format: every open item in {name} is in the team's format")
    return not fails
```

In `doctor(name, agents)`: change the signature to `doctor(name, goal_size, agents)`, read the text once (`text = sys.stdin.read(); items = parse(text)`), and call `lint_lines(text, name, goal_size, agents)` directly after the `backlog:` line. In `main()`:

```python
    if sys.argv[1:2] == ["doctor"]:
        return doctor(sys.argv[2], int(sys.argv[3]), sys.argv[4:])
    if sys.argv[1:2] == ["lint"]:
        return 0 if lint_lines(sys.stdin.read(), sys.argv[2], int(sys.argv[3]), sys.argv[4:], most=40) else 1
```

Add both to the module docstring's usage block.

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_lint`
Expected: `OK` (11 tests).

- [ ] **Step 5: Wire it into `doctor_checks`** in `auto-team.sh`

Beside `backlog_ref`:

```bash
# The size of the GOAL.md beside a backlog (<commit>:<path>/BACKLOG.md), or -1 if there is none.
goal_size() { git cat-file -s "${1%BACKLOG.md}GOAL.md" 2>/dev/null || echo -1; }
```

In `doctor_checks`, the helper call becomes
`python3 -B "$BACKLOG_PY" doctor "${ref#main:}" "$(goal_size "$ref")" "${agents[@]}"`.
The loop that prints its lines already handles any `ok`/`warn`/`FAIL` line; lines after a FAIL that start with spaces are not produced by the lint, so nothing else changes.

Add to `tests/test_doctor.py`, class `Checks`:

```python
    def test_a_line_the_team_would_not_read_fails(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            self.put(e, "docs/goals/cycle-1/GOAL.md", "The goal.\n")
            self.has(self.doctor(e)[1], "(ok|warn)", "backlog format: ")
            self.put(e, "docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (core, S, P0): One — it does what item one says\n  - [ ] c1-002 (core, S, P0): Two — it does what item two says\n")
            rc, out = self.doctor(e)
            self.has(out, "FAIL", "backlog format: line 2: the team would not see this item")
            self.assertEqual(rc, 1)
```

- [ ] **Step 6: Make the existing suite agree with the new FAIL**

`tests/harness.py`'s `git_repo` writes a backlog with no `GOAL.md`, so every `start` in the suite would now be refused. Make `git_repo` also write `docs/goals/cycle-1/GOAL.md` (`"The goal.\n"`) before its commit. Then run the whole suite:

Run: `$PY -B -m unittest discover tests 2>&1 | tail -15`
Expected: only failures caused by a fixture the lint rejects. For each: if the fixture is a line the team's parser really misreads, fix the fixture; if the team reads it correctly, the rule is wrong, so relax the rule and add the line to `test_lines_closed_or_blocked_by_hand_are_left_alone` or `test_a_backlog_in_the_teams_format_passes`.

- [ ] **Step 7: Run the lint over the three real repositories** (read-only)

```bash
for r in /work/src/multi-site /work/src/KQL-Gen /work/src/BrowserScope; do
  for f in $(git -C $r ls-tree -r --name-only main docs/goals/ | grep 'cycle-[0-9]*/BACKLOG.md$'); do
    git -C $r show main:$f | python3 -B team-backlog.py lint "$f" "$(git -C $r cat-file -s main:${f%BACKLOG.md}GOAL.md 2>/dev/null || echo -1)" \
      | grep '^FAIL' | sed "s|^|$(basename $r) $f: |"
  done
done
```

Expected: no FAIL on an **open** item's format or tags. A FAIL there means the rule is wrong: relax it and add the line as a test. Duplicate ids and missing `GOAL.md` in old cycles are real findings: list them in the PR body, change nothing in those repositories.

- [ ] **Step 8: Commit**

```bash
git add team-backlog.py auto-team.sh tests/test_lint.py tests/test_doctor.py tests/harness.py
git commit -m "feat(doctor): check the backlog in the team's own format"
```

---

### Task 2: The planner's backlog is linted and repaired once

**Files:**
- Modify: `auto-plan.sh`
- Modify: `tests/fakes/omp` (the `-p` mode)
- Modify: `tests/test_plan.py`

**Interfaces:**
- Consumes: `team-backlog.py lint <name> <goal size> [<agent>...]` (Task 1).
- Produces: `auto-plan.sh` exit status 3: the plan is written and committed but still fails the lint after one repair. It prints the `GOAL.md` path on stdout in that case too.
- Produces (fake): `omp -p ... <prompt>` runs `bash -c "$FAKE_OMP_PLAN"` in the current directory with `FAKE_OMP_PROMPT` set to the prompt, and exits with its status.

- [ ] **Step 1: Write the failing tests** in `tests/test_plan.py`

The existing helper writes items with no acceptance text; give it lines in the team's format first, so the two existing tests keep passing under the lint:

```python
        'for i in 1 2 3 4 5 6 7 8 9; do echo "- [ ] c2-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md\n'
        'echo "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says" >>$d/BACKLOG.md\n')
```

New tests:

```python
    def planner(self, e, script):
        """auto-plan.sh with a planner that runs <script> on each call; returns (status, stdout, prompts)."""
        e.git_repo(["c1-001 (core, S, P0): x — it does what it says here"])
        d = e.home + "/.omp/auto-team/app"
        os.makedirs(d)
        with open(d + "/roster", "w") as f:
            f.write(ROSTER)
        os.makedirs(e.tmp + "/bin")
        e.write("bin/omp", f'#!/bin/bash\nn=$(cat "{e.tmp}/n" 2>/dev/null || echo 0); n=$((n + 1)); echo $n >"{e.tmp}/n"\n'
                           f'printf "%s" "${{@: -1}}" >"{e.tmp}/prompt-$n"\nd=docs/goals/cycle-2; mkdir -p $d; echo g >$d/GOAL.md\n{script}\n')
        os.chmod(e.tmp + "/bin/omp", 0o755)
        r = e.sh(e.scripts + "/auto-plan.sh", e.repo, "omp", PATH=f"{e.tmp}/bin:{e.env['PATH']}", check=False)
        n = int(e.read(e.tmp, "n") or 0)
        return r.returncode, r.stdout, [e.read(e.tmp, f"prompt-{i}") for i in range(1, n + 1)]

    GOOD = 'for i in 1 2 3 4 5 6 7 8 9; do echo "- [ ] c2-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md; ' \
           'echo "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says" >>$d/BACKLOG.md'
    BAD = GOOD + '; echo "  - [ ] c2-011 (core, S, P0): Indented — it does what item 11 says" >>$d/BACKLOG.md'

    def test_a_backlog_the_team_cannot_read_goes_back_to_the_planner_once(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, f'if [[ $n == 1 ]]; then {self.BAD}; else {self.GOOD}; fi')
            self.assertEqual((rc, len(prompts)), (0, 2), out)
            self.assertIn("line 11: the team would not see this item", prompts[1])
            self.assertIn("docs/goals/cycle-2/BACKLOG.md", prompts[1])
            self.assertNotIn("Indented", e.sh("git", "show", "HEAD:docs/goals/cycle-2/BACKLOG.md").stdout)  # the repair is committed
            self.assertEqual(e.sh("git", "status", "--porcelain", "docs").stdout, "")

    def test_a_backlog_still_wrong_after_the_repair_is_reported_and_not_planned_a_third_time(self):
        with Env() as e:
            rc, out, prompts = self.planner(e, self.BAD)
            self.assertEqual((rc, len(prompts)), (3, 2))
            self.assertTrue(out.strip().endswith("docs/goals/cycle-2/GOAL.md"), out)

    def test_the_prompt_says_lanes_are_an_order(self):
        with Env() as e:
            p = self.plan(e, ROSTER.replace("coder1 | builder | *", "coder1 | builder | core,*"))
            self.assertIn("agents take items in their own lanes first", p)
            self.assertNotIn("agents prefer items", p)
```

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_plan`
Expected: the three new tests fail (`(0, 1) != (0, 2)`, `(0, 1) != (3, 2)`, and the wording assertion); the two old ones pass.

- [ ] **Step 3: Implement in `auto-plan.sh`**

Move the harness `case` into a function so it can run twice:

```bash
run_planner() {  # <prompt>: one planning run; status 0 if a model answered
  case "$harness" in
    omp)
      local m
      for m in "${models[@]}"; do
        echo "auto-plan: planning with ${m:-the omp default model}" >&2
        if timeout 3600 omp -p --approval-mode yolo ${m:+--model "$m"} "$1" </dev/null >&2; then return 0; fi
        echo "auto-plan: ${m:-the omp default model} failed" >&2
      done
      return 1 ;;
    claude)
      CLAUDE_CONFIG_DIR="${AUTO_CLAUDE_PROFILE:-$HOME/.claude-auto}" timeout 3600 claude -p \
        --permission-mode bypassPermissions --model "${AUTO_PLAN_CLAUDE_MODEL:-sonnet}" "$1" >&2 ;;
  esac
}
```

The `models` array is built before the first call, as today. The first call keeps today's success test (`run_planner "$prompt" && [[ -f $dir/GOAL.md ]]`, else `die`). Validate `harness` before it (`[[ $harness == omp || $harness == claude ]] || die "harness must be omp or claude"`).

After the existing "wrote both files" and "at least 10 open items" checks, and after the existing commit-if-untracked block:

```bash
# The roster's agents as team-backlog.py wants them, for the count of items that can start at once.
agents=()
if [[ -f $roster ]]; then
  mapfile -t agents < <(sed -e 's/#.*//' -e '/^[[:space:]]*@/d' "$roster" | awk -F'|' 'NF >= 3 { for (i = 1; i <= 3; i++) gsub(/[[:space:]]/, "", $i); print $1 ":" $2 ":" $3 }')
fi
lint() { python3 -B "$HERE/team-backlog.py" lint "$rel/BACKLOG.md" "$(wc -c <"$dir/GOAL.md")" "${agents[@]}" <"$dir/BACKLOG.md"; }
commit_plan() {  # <message>: commit the two files if they differ from HEAD
  [[ -z $(git status --porcelain -- "$rel/GOAL.md" "$rel/BACKLOG.md") ]] && return 0
  git add "$rel/GOAL.md" "$rel/BACKLOG.md" && git commit -q -m "$1" -- "$rel/GOAL.md" "$rel/BACKLOG.md"
}
if ! problems="$(lint)"; then
  echo "auto-plan: the backlog is not in the team's format; sending it back to the planner once" >&2
  grep '^FAIL' <<<"$problems" >&2
  run_planner "You are the planner for an autonomous coding team. You wrote $rel/BACKLOG.md and $rel/GOAL.md for its next cycle, and the team's tools cannot read the backlog as it is. You are running unattended: never ask questions.

Fix every problem below in those two files and change nothing else. An item is one line:
  - [ ] c$n-NNN (<area>, S|M|L, P0|P1|P2): <title> — needs: <item ids>. <acceptance criterion>
with 'needs: ...' left out when there are none, and [stack] or [tester] after the parentheses when it applies.
Then: git add $rel/GOAL.md $rel/BACKLOG.md && git commit -m \"plan: repair cycle $n backlog\". Push if the repository has a remote.

The problems:
$(grep '^FAIL' <<<"$problems")" || true
  commit_plan "plan: repair cycle $n backlog"
  if ! problems="$(lint)"; then
    echo "auto-plan: $rel/BACKLOG.md is still not in the team's format:" >&2
    grep '^FAIL' <<<"$problems" >&2
    echo "$dir/GOAL.md"
    exit 3
  fi
fi
grep '^warn' <<<"$problems" >&2 || true
```

`HERE` is `$(dirname "$(realpath "$0")")`, set once near the top (the `team-route.py` call uses the same expression today; point it at `$HERE` too). The header comment gains the lint, the single repair and exit status 3.

In the prompt, replace `(agents prefer items in their own lanes)` with `(agents take items in their own lanes first, in the order the roster lists them)`.

In `tests/fakes/omp`, directly after the `models` branch:

```python
if "-p" in A:  # one shot, as auto-plan.sh runs the planner: a scripted plan
    sys.exit(subprocess.run(["bash", "-c", os.environ.get("FAKE_OMP_PLAN", "true")], env={**os.environ, "FAKE_OMP_PROMPT": A[-1]}).returncode)
```

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_plan`
Expected: `OK` (5 tests).

- [ ] **Step 5: Commit**

```bash
git add auto-plan.sh tests/test_plan.py tests/fakes/omp
git commit -m "feat(plan): lint the planned backlog and send it back once"
```

---

### Task 3: The pilot does not start a team on a backlog it cannot read

**Files:**
- Modify: `auto-team.sh` (`__pilot`)
- Modify: `team-state.py` (the alert)
- Create: `tests/test_handoff.py` (its first class)

**Interfaces:**
- Consumes: `auto-plan.sh` exit 3 (Task 2); `team-backlog.py lint` (Task 1).
- Produces: `AUTO_TEAM_PILOT_POLL` (seconds between the pilot's passes, default 120) and `AUTO_TEAM_PILOT_SETTLE` (seconds a fresh team is left alone, default 600).
- Produces: `$TEAM_HOME/<name>/plan-failed`: line 1 is the `GOAL.md` path, the other lines are the FAIL lines of the last check.
- Produces (shell): `backlog_lint` (needs `load_team` and the repo as the current directory): prints the lint's lines for the newest backlog on `main`; status 1 on a FAIL or if there is no backlog.

- [ ] **Step 1: Write the failing tests** in `tests/test_handoff.py`

```python
"""The pilot's handovers: from a planner to the team, and from an architect to the team."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

GOOD = "".join(f"- [ ] c2-00{i} (core, S, P0): Item {i} — it does what item {i} says\n" for i in range(1, 10)) \
    + "- [ ] c2-010 (core, S, P0): Item 10 — it does what item 10 says\n"
PLAN = 'd=docs/goals/cycle-2; mkdir -p $d; echo "The goal." >$d/GOAL.md; cat "$HOME/next-backlog" >$d/BACKLOG.md; ' \
       'git add $d; git commit -qm "plan: cycle 2 goal and backlog"; git branch -f main HEAD 2>/dev/null; true'


class Case(unittest.TestCase):
    def pilot(self, e):
        p = subprocess.Popen([e.scripts + "/auto-team.sh", "__pilot", "app"], env=e.env, cwd=e.repo,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def log(self, e):
        return e.read(e.home, ".omp/auto-team/app/pilot.log")

    def status(self, e):
        return e.team("status", e.repo, check=False).stdout


class PlannedCycle(Case):
    def finished_team(self, e, backlog):
        """A team whose one item is done, so the pilot plans cycle 2 with a planner that writes <backlog>."""
        e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
        with open(e.home + "/next-backlog", "w") as f:
            f.write(backlog)
        e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
        e.until(lambda: "DONE(" in e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout, 90, "the item to land")
        with open(e.home + "/.omp/auto-team/app/started", "w") as f:
            f.write("0")  # not a fresh team any more

    def test_a_plan_the_team_cannot_read_waits_for_a_fix_and_then_starts(self):
        with Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN=PLAN) as e:
            self.finished_team(e, GOOD + "  - [ ] c2-011 (core, S, P0): Indented — it does what item 11 says\n")
            self.pilot(e)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/plan-failed"), 120, "the plan to be refused")
            e.until(lambda: "problem: autopilot: the plan for cycle 2" in self.status(e), 15, "the alert")
            self.assertIn("line 11", self.status(e))
            self.assertNotIn("Team of 4 running", self.log(e).split("planning cycle")[-1])
            self.assertFalse(os.path.isdir(e.repo + "/docs/goals/cycle-3"))  # it does not plan again by itself
            # The operator fixes the file on main; the team starts on it.
            p = e.repo + "/docs/goals/cycle-2/BACKLOG.md"
            with open(p, "w") as f:
                f.write(GOOD)
            e.sh("git", "commit", "-qam", "fix the backlog"); e.sh("git", "branch", "-f", "main", "HEAD", check=False)
            e.until(lambda: "Team of 4 running" in self.log(e).split("planning cycle")[-1], 60, "the team to start")
            self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app/plan-failed"))
            self.assertNotIn("problem: autopilot", self.status(e))
            e.team("stop", e.repo)
```

The fake `systemctl` only records the pilot unit, so the test runs `__pilot` itself. The fake agents finish cycle 1 through the real `T` commands (`coder` builds, `keeper` reviews and lands).

- [ ] **Step 2: Run it, expect failure**

Run: `$PY -B -m unittest tests.test_handoff.PlannedCycle`
Expected: FAIL with "timed out after 120s waiting for the plan to be refused" (today the pilot sleeps 120 s between passes and starts the team on any plan).

- [ ] **Step 3: Implement**

In `__pilot`:

- `while sleep 120; do` becomes `while sleep "${AUTO_TEAM_PILOT_POLL:-120}"; do`.
- The fresh-team guard's `600` becomes `"${AUTO_TEAM_PILOT_SETTLE:-600}"`. `idle >= 5` stays (it counts passes).
- Directly after `install_batch_guard "$REPO"`:

```bash
      # A plan the team cannot read: wait for the backlog on main to pass, then start on it. Planning
      # again would take the next cycle number and leave the unreadable one behind.
      pf="$TEAM_HOME/$name/plan-failed"
      if [[ -e $pf ]]; then
        goal="$(head -n 1 "$pf")"
        if out="$(cd "$REPO" && backlog_lint)"; then
          rm -f "$pf"
          sed -i "s/^CYCLE=.*/CYCLE=$((CYCLE + 1))/" "$TEAM_HOME/$name.team"
          note "the backlog beside $goal passes now; starting the team"
          AUTO_TEAM_PREFLIGHT=0 "$SELF" start "$REPO" "@$goal" "@$ROSTER" >>"$log" 2>&1 || note "team restart failed"
        else
          { echo "$goal"; grep '^FAIL' <<<"$out" || true; } >"$pf.new"; mv "$pf.new" "$pf"
        fi
        continue
      fi
```

- The planning call keeps the status:

```bash
      rc=0; goal="$("$HERE/auto-plan.sh" "$REPO" omp "$TEAM_HOME/$name/goal.md" 2>>"$log")" || rc=$?
      if (( rc == 3 )); then
        { echo "$goal"; cd "$REPO" && backlog_lint | grep '^FAIL' || true; } >"$TEAM_HOME/$name/plan-failed"
        note "the plan beside $goal is not in the team's format after one repair; the team starts when the backlog on main passes ('$SELF doctor $REPO' shows what is wrong)"
        continue
      elif (( rc )); then
        note "planning failed (see above); retrying in about 20 minutes"
        date +%s >"$TEAM_HOME/$name/started"; sleep 1200
        continue
      fi
```

Beside `goal_size`:

```bash
# The lint's lines for the newest backlog on main (in the repo, after load_team). Status 1 on a FAIL.
backlog_lint() {
  local ref i agents=(); ref="$(backlog_ref)"
  [[ -n $ref ]] || { echo "FAIL backlog: no docs/goals/cycle-N/BACKLOG.md on main"; return 1; }
  for i in "${!IDS[@]}"; do agents+=("${NAMES[i]}:${KINDS[i]}:${LANES[i]}"); done
  git show "$ref" | python3 -B "$BACKLOG_PY" lint "${ref#main:}" "$(goal_size "$ref")" "${agents[@]}"
}
```

In `team-state.py`'s `snapshot`, before the `if push:` block, so a refused push still comes first:

```python
        plan = route.read(self.home, self.name, "plan-failed").splitlines()
        if plan:
            n = re.search(r"cycle-(\d+)", plan[0])
            why = plan[1].split(": ", 1)[-1] if len(plan) > 1 else "see the backlog"
            alert = {"agent": "autopilot", "name": "autopilot", "at": None,
                     "text": omp.clean(f"the plan for cycle {n.group(1) if n else '?'} is not in the team's format: {why}"),
                     "action": f"fix {os.path.dirname(plan[0])}/BACKLOG.md on main; the team starts when it passes (auto-team.sh doctor shows every problem)"}
```

- [ ] **Step 4: Run it, expect a pass**

Run: `$PY -B -m unittest tests.test_handoff.PlannedCycle`
Expected: `OK`.

- [ ] **Step 5: Commit**

```bash
git add auto-team.sh team-state.py tests/test_handoff.py
git commit -m "feat(pilot): hold the team back from a plan it cannot read"
```

---

### Task 4: `doctor --handoff`

**Files:**
- Modify: `agent-budget.sh` (`AGENT_PATH`), `auto-omp.sh` (`install_unit` uses it)
- Modify: `auto-team.sh` (`doctor`, `doctor_checks`, roster settings)
- Modify: `tests/test_doctor.py`

**Interfaces:**
- Produces: `AGENT_PATH='%h/.local/bin:/usr/local/bin:/usr/bin:/bin'` in `agent-budget.sh`; `${AGENT_PATH//%h/$HOME}` is the agents' `PATH`.
- Produces: `auto-team.sh doctor <repo> [@roster] [--gate | --handoff]`. `--handoff` adds the `tree:` check, runs the gate with the agents' `PATH`, and runs the roster's `@handoff-check` command. `doctor_checks`'s third argument becomes `none | gate | handoff`.
- Produces: roster lines `@handoff-check <command>` and `@handoff-repairs N`.
- Produces: with `--handoff`, the gate's and the check's full output in `$TEAM_HOME/<name>/handoff-gate.log` and `handoff-check.log`.
- Consumes (written by Task 5): `$TEAM_HOME/<name>/handoff-seal`, one line `<commit> <path>`.

- [ ] **Step 1: Write the failing tests** in `tests/test_doctor.py`, new class

```python
class Handoff(Case):
    def repo(self, e, **files):
        e.git_repo(ITEMS)
        e.sh("git", "switch", "-q", "main")
        for path, text in files.items():
            self.put_on_main(e, path, text)

    def put_on_main(self, e, path, text):
        p = os.path.join(e.repo, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        e.sh("git", "add", path)
        e.sh("git", "commit", "-qm", "edit " + path)

    def test_the_checkout_must_be_on_main_and_clean(self):
        with self.env() as e:
            self.repo(e)
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "ok", "tree: ")
            self.assertEqual(rc, 0, out)
            with open(e.repo + "/notes.txt", "w") as f:
                f.write("x\n")
            rc, out = self.doctor(e, "--handoff")
            self.has(out, "FAIL", "tree: .*notes.txt")
            os.remove(e.repo + "/notes.txt")
            e.sh("git", "switch", "-q", "-c", "work")
            self.has(self.doctor(e, "--handoff")[1], "FAIL", "tree: the main checkout is on branch work")
            self.hasnt(self.doctor(e, "--gate")[1], "tree:")  # only with --handoff

    def test_the_gate_runs_with_the_agents_path(self):
        with self.env() as e:
            self.repo(e)
            self.fake(e, "only-in-my-shell", "exit 0")
            roster = ROSTER.replace("@fast-gate true", "@fast-gate only-in-my-shell")
            self.has(self.doctor(e, "--gate", roster=roster)[1], "ok", "gate: ")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "gate: ")
            self.assertIn("only-in-my-shell", e.read(e.home, ".omp/auto-team/app/handoff-gate.log"))

    def test_the_projects_own_check(self):
        with self.env() as e:
            self.repo(e, **{"check.sh": "#!/bin/bash\ntest -f spec.md || { echo 'spec.md is missing'; exit 1; }\n"})
            roster = ROSTER + "@handoff-check bash check.sh\n"
            self.hasnt(self.doctor(e, "--gate", roster=roster)[1], "handoff check:")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "handoff check: ")
            self.assertIn("spec.md is missing", out)
            self.put_on_main(e, "spec.md", "x\n")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "ok", "handoff check: ")
            self.assertEqual(rc, 0, out)

    def test_the_check_must_be_the_one_the_operator_wrote(self):
        with self.env() as e:
            self.repo(e, **{"check.sh": "#!/bin/bash\nexit 1\n"})
            roster = ROSTER + "@handoff-check ./check.sh\n"
            os.makedirs(e.home + "/.omp/auto-team/app")
            with open(e.home + "/.omp/auto-team/app/handoff-seal", "w") as f:
                f.write(e.sh("git", "rev-parse", "main").stdout.strip() + " check.sh\n")
            self.put_on_main(e, "check.sh", "#!/bin/bash\nexit 0\n")  # the architect made it pass
            e.sh("chmod", "+x", "check.sh")
            rc, out = self.doctor(e, "--handoff", roster=roster)
            self.has(out, "FAIL", "handoff check: check.sh was changed")
            self.assertEqual(rc, 1)
```

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_doctor.Handoff`
Expected: four failures; the first reads `usage: ... doctor <repo> [@roster-file] [--gate]`.

- [ ] **Step 3: Implement**

`agent-budget.sh`, after `AGENT_BUDGET`:

```bash
# The PATH the agents' units run with (%h is the home directory, as systemd writes it).
AGENT_PATH='%h/.local/bin:/usr/local/bin:/usr/bin:/bin'
```

`auto-omp.sh` `install_unit`: `Environment=PATH=$AGENT_PATH`.

`auto-team.sh`:

- `doctor)`: accept `--handoff` (`mode=handoff`), keep `--gate` (`mode=gate`), default `mode=none`; usage text `[--gate | --handoff]`; pass `"$mode"`. `start`'s call passes `none`.
- `doctor_checks`: `mode="$3"`. First check, only when `mode == handoff`:

```bash
  if [[ $mode == handoff ]]; then
    branch="$(git symbolic-ref --short HEAD 2>/dev/null || echo "no branch")"
    dirty="$(git status --porcelain | head -5)"
    if [[ $branch != main ]]; then
      doc FAIL "tree: the main checkout is on branch $branch; the team starts from main, so commit there and switch back (git switch main)"
    elif [[ -n $dirty ]]; then
      doc FAIL "tree: uncommitted or untracked files in the main checkout; commit them or remove them: $(tr '\n' ' ' <<<"$dirty")"
    else
      doc ok "tree: the main checkout is on main with nothing uncommitted"
    fi
  fi
```

- The gate block runs when `mode != none`. Its limit becomes `limit="${RNUM[gate-timeout]:-0}"; (( limit > 0 )) || limit=15`, used as `"${limit}m"` and in the message. With `mode == handoff` the command runs as `env PATH="${AGENT_PATH//%h/$HOME}" bash -c "$gate"`, and its output is also written to `$TEAM_HOME/$(basename "$repo")/handoff-gate.log` (`mkdir -p` first).
- After the gate, in the same worktree, when `mode == handoff` and `RVAL[handoff-check]` is set:

```bash
      check="${RVAL[handoff-check]}"; seal="$TEAM_HOME/$(basename "$repo")/handoff-seal"
      if [[ -f $seal ]] && read -r sealed path <"$seal" && ! git diff --quiet "$sealed" main -- "$path"; then
        doc FAIL "handoff check: $path was changed since the operator's commit ${sealed:0:12}; restore it (git checkout $sealed -- $path) and commit"
      elif out="$(cd "$wt" && timeout --kill-after=30 "${limit}m" nice -n 10 env PATH="${AGENT_PATH//%h/$HOME}" bash -c "$check" 2>&1)"; then
        doc ok "handoff check: '$check' passes on main"
      else
        rc=$?; why="failed"; (( rc == 124 || rc == 137 )) && why="ran longer than $limit minutes"
        doc FAIL "handoff check: '$check' $why on main. Its last lines:"
        tail -5 <<<"$out" | sed 's/^/      /'
      fi
      printf '%s\n' "$out" >"$TEAM_HOME/$(basename "$repo")/handoff-check.log"
```

- `roster_settings` reads values with `RVAL`/`RNUM` by name already, so `@handoff-check` and `@handoff-repairs` need no parser change. Add both to the header comment's roster section and `--handoff` to the Doctor paragraph.

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_doctor`
Expected: `OK` (all of the file, 33 tests).

- [ ] **Step 5: Commit**

```bash
git add agent-budget.sh auto-omp.sh auto-team.sh tests/test_doctor.py
git commit -m "feat(doctor): --handoff checks the tree, the agents' PATH and the project's own check"
```

---

### Task 5: The `architect` command

**Files:**
- Modify: `auto-team.sh` (`architect`, `save_team`, `load_team`, `start`)
- Modify: `team-route.py` (`architect` target)
- Modify: `omp_session.py`, `auto-omp.sh` (`goal-state <dir> [since]`)
- Modify: `tests/fakes/omp` (`FAKE_OMP_ARCHITECT`)
- Modify: `tests/test_handoff.py` (class `Architect`)

**Interfaces:**
- Produces: `auto-team.sh architect <repo> <brief | @brief-file> [N | @roster-file] [--hold]`.
- Produces: team file fields `PHASE` (`architect` | `team`; unset reads as `team`) and `HOLD` (`0` | `1`). `save_team` writes them, `load_team` resets them before sourcing, `start` sets `PHASE=team HOLD=0` and removes `architect`, `handoff-since`, `handoff-repairs`, `handoff-seal`.
- Produces: `architect_goal <brief file> <out file>` (needs `load_team`): the brief plus the contract.
- Produces: `start_architect <goal file>` (needs `load_team`): stops any solo run on the repo, waits a second, writes `date +%s` to `handoff-since`, starts the solo run with the routed model.
- Produces: `auto-omp.sh goal-state <dir> [since]` and `omp_session.py goal-state <dir> [since]`: only session files modified at or after `since` (epoch seconds) are read; `none` if there are none.
- Produces: `team-route.py resolve ... architect`: the `@route architect` rule, else `@route planner`, else no model.
- Produces (fake): a goal with no `# ROLE:` line runs `bash -c "$FAKE_OMP_ARCHITECT"` in the session's directory when that is set, then completes.

- [ ] **Step 1: Write the failing tests** in `tests/test_handoff.py`

```python
BRIEF = "Build a small command line tool that prints the time."
WRITE = 'd=docs/goals/cycle-1; mkdir -p $d; echo "The goal." >$d/GOAL.md; ' \
        'for i in 1 2 3 4; do echo "- [ ] c1-00$i (core, S, P0): Item $i — it does what item $i says"; done >$d/BACKLOG.md; ' \
        'git add -A; git commit -qm "architect: goal and backlog"'


class Architect(Case):
    def bare_repo(self, e):
        e.sh("git", "init", "-q", "-b", "main")
        with open(e.repo + "/README.md", "w") as f:
            f.write("x\n")
        e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "init")

    def architect(self, e, *args, roster=ROSTER, check=True):
        return e.team("architect", e.repo, BRIEF, "@" + e.write("roster", roster), *args, check=check)

    def state(self, e):
        return e.read(e.home, ".omp/auto-team/app/architect").strip()

    def test_it_starts_one_agent_on_the_brief_and_the_contract(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            out = self.architect(e).stdout
            self.assertIn("Architect running", out)
            self.assertEqual(self.state(e), "working")
            team = e.read(e.home, ".omp/auto-team/app.team")
            self.assertIn("PHASE=architect", team); self.assertIn("HOLD=0", team)
            goal = e.read(e.home, ".omp/auto-team/app/architect.md")
            self.assertTrue(goal.startswith(BRIEF))
            for must in ("docs/goals/cycle-1/BACKLOG.md", "- [ ] c1-001 (", "doctor " + e.repo + " --handoff", "coder1, coder2 (builder", "at least 2 items"):
                self.assertIn(must, goal)
            self.assertEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            self.assertNotEqual(e.tmux("auto-omp-app-coder1", "has-session", "-t", "omp-app-coder1", check=False).returncode, 0)
            self.assertIn("enable --now auto-team-pilot@app.service", e.read(e.home, ".fake-systemd/calls").replace(" -q", ""))
            e.team("stop", e.repo)

    def test_hold_is_recorded(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e, "--hold")
            self.assertIn("HOLD=1", e.read(e.home, ".omp/auto-team/app.team"))
            e.team("stop", e.repo)

    def test_it_refuses_while_a_team_or_a_run_is_live_and_when_the_team_would_not_fit(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            r = self.architect(e, check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("stop it first", r.stderr)
            e.team("stop", e.repo)
            r = e.team("architect", e.repo, BRIEF, "@" + e.write("roster", ROSTER), check=False, AUTO_AGENT_BUDGET="3")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("agent budget", r.stderr)

    def test_architect_on_a_recorded_stopped_team(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(["c1-001 (core, S, P0): Only — it does what the only item says"])
            e.sh("git", "switch", "-q", "main")
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            e.team("stop", e.repo)
            with open(e.home + "/.omp/auto-team/app.team", "a") as f:
                f.write("CYCLE=7\n")
            self.architect(e)
            team = e.read(e.home, ".omp/auto-team/app.team")
            self.assertIn("CYCLE=7", team); self.assertIn("PHASE=architect", team)
            self.assertIn("docs/goals/cycle-2/BACKLOG.md", e.read(e.home, ".omp/auto-team/app/architect.md"))  # the next free cycle
            e.team("stop", e.repo)

    def test_the_check_command_is_sealed(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            with open(e.repo + "/check.sh", "w") as f:
                f.write("#!/bin/bash\nexit 0\n")
            e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "the check")
            self.architect(e, roster=ROSTER + "@handoff-check ./check.sh --all\n")
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/handoff-seal").strip(), e.sh("git", "rev-parse", "main").stdout.strip() + " check.sh")
            e.team("stop", e.repo)

    def test_start_ends_the_architect_phase(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.bare_repo(e)
            self.architect(e)
            e.sh("bash", "-c", WRITE)
            e.team("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")
            self.assertIn("PHASE=team", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertEqual(self.state(e), "")
            e.team("stop", e.repo)

    def test_goal_state_reads_only_sessions_since(self):
        with Env(FAKE_OMP_ARCHITECT="true") as e:
            self.bare_repo(e)
            self.architect(e)
            e.until(lambda: e.omp("goal-state", e.repo).stdout.strip() == "complete", 30, "the goal to complete")
            self.assertEqual(e.omp("goal-state", e.repo, "0").stdout.strip(), "complete")
            self.assertEqual(e.omp("goal-state", e.repo, str(int(time.time()) + 60)).stdout.strip(), "none")
            e.team("stop", e.repo)
```

(`import time` joins the file's imports. `Env.sh` takes extra environment as keyword arguments.)

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_handoff.Architect`
Expected: every test fails; the first with the help text, because `architect` is not a command.

- [ ] **Step 3: Implement**

`omp_session.py`: `goal_state(project, since=0.0)` skips a session whose `os.path.getmtime` is below `since`; `main()` accepts `goal-state <dir> [since]`. `auto-omp.sh`: `goal_state() { python3 -B "$SESSION_PY" goal-state "$1" ${2:+"$2"}; }` and the `goal-state)` command passes `"${2:-}"`; usage text `goal-state <project-dir> [since-epoch]`.

`team-route.py`: `"architect"` joins `("*", "planner")` in the name check, and in `resolve`:

```python
    if agent_id in ("planner", "architect"):
        for who in ((agent_id, "planner") if agent_id == "architect" else ("planner",)):
            if who in rules:
                return out(rules[who], f"@route {who}")
        return "", "default", "no @route line applies", ""
```

`tests/fakes/omp`, in `play()`'s first branch:

```python
    if not role or not tool:
        script = os.environ.get("FAKE_OMP_ARCHITECT")
        return None if call("Writing the first cycle" if script else "working on the goal", script) is None else True
```

`auto-team.sh`:

- `save_team` adds `PHASE=%q` and `HOLD=%q` (`"${PHASE:-team}"`, `"${HOLD:-0}"`); `load_team` resets `PHASE=""; HOLD=""` before sourcing.
- `start`: after the team file is sourced, set `PHASE=team; HOLD=0`; after `save_team`, `rm -f "$TEAM_HOME/$name"/{architect,handoff-since,handoff-repairs,handoff-seal,plan-failed}`.
- New functions (before the `case`):

```bash
# The architect's goal: the operator's brief, then what the handoff will check.
architect_goal() {  # <brief file> <out file>
  local k workers=0 i; k="$(cycle_no)"; k=$(( ${k:-0} + 1 ))
  for i in "${KINDS[@]}"; do [[ $i == builder || $i == reviewer ]] && workers=$((workers + 1)); done
  { cat "$1"; cat <<EOF

# What follows you

You are the architect: one agent preparing this repository for a team of ${#IDS[@]} coding agents that
starts when you finish. You are running unattended: never ask questions, decide.

The team:
$(team_table)

When your goal is complete these checks run, and the team starts only if all pass. If one fails you
are sent back with its output. Run them yourself before you finish:

    $SELF doctor $REPO --handoff

1. \`docs/goals/cycle-$k/GOAL.md\` and \`docs/goals/cycle-$k/BACKLOG.md\` are on \`main\`. The goal is
   under $GOAL_MAX characters: every agent's request carries it.
2. Every backlog item is one line, starting at the first column, in exactly this form:
       - [ ] c$k-001 (<area>, S|M|L, P0|P1|P2): <title> — needs: c$k-NNN, c$k-NNN. <acceptance criterion>
   Leave "needs: ..." out when an item needs none. Add [stack] after the parentheses only if the
   criterion cannot be checked without live services, and [tester] only for work on the backlog,
   progress or blockers files, tagging or releasing. One long dash per line.
3. The area of an item is one of the team's lanes: $(lanes_of_team). Agents take items in their own
   lanes first.
4. At least $workers items have no "needs:" and no [tester], so every builder and reviewer can start
   at once.
5. \`$FAST_GATE\` passes in a fresh checkout of \`main\` with this PATH:
   ${AGENT_PATH//%h/$HOME}
6. The main checkout is on \`main\` with nothing uncommitted or untracked. Push if there is a remote.
$( [[ -z ${RVAL[handoff-check]:-} ]] || printf '7. \`%s\` exits 0 in that fresh checkout. Never edit that command or its file.\n' "${RVAL[handoff-check]}" )
EOF
  } >"$2"
}
lanes_of_team() { local l; l="$(printf '%s\n' "${LANES[@]}" | tr ',' '\n' | grep -vx '\*' | sort -u | paste -sd, -)"; echo "${l:-any name you choose, one per module}"; }
start_architect() {  # <goal file>
  local st m; st="$TEAM_HOME/$(basename "$REPO")"
  "$AUTO_OMP" stop "$REPO" >/dev/null 2>&1 || true
  sleep 1; date +%s >"$st/handoff-since"  # a session written from now on is this run's
  IFS=$'\x1f' read -r m _ < <(python3 -B "$ROUTE_PY" resolve "$ROSTER" /dev/null /dev/null architect | tr '\t' '\037') || true
  AUTO_OMP_MODEL="${m:-${AUTO_OMP_MODEL:-}}" "$AUTO_OMP" start "$REPO" "@$1" >/dev/null
}
```

  `GOAL_MAX=3500` is a constant beside `GRID_MAX`.

- The command:

```bash
  architect)
    usage="usage: $0 architect <repo> <brief | @brief-file> [coders | @roster-file] [--hold]   |   $0 architect <repo> --resume"
    [[ $# -ge 2 ]] || die "$usage"
    repo="$(repo_root "$1")"; name="$(basename "$repo")"; st="$TEAM_HOME/$name"; shift
    if [[ $1 == --resume ]]; then  # Task 6
      die "$usage"
    fi
    brief="$1"; spec=""; HOLD=0; shift
    for a in "$@"; do case "$a" in --hold) HOLD=1 ;; *) [[ -z $spec ]] || die "$usage"; spec="$a" ;; esac; done
    mkdir -p "$st"
    AUTOPLAN=1; MAX_CYCLES=0; CYCLE=0; ROSTER=""
    # shellcheck disable=SC1090
    [[ ! -f $(team_file "$repo") ]] || source "$(team_file "$repo")"
    AUTOPLAN="${AUTO_TEAM_AUTOPLAN:-${AUTOPLAN:-1}}"; MAX_CYCLES="${AUTO_TEAM_MAX_CYCLES:-${MAX_CYCLES:-0}}"
    new="$st/roster.new"; trap 'rm -f "$new"' EXIT
    if [[ $spec == @* ]]; then cp "${spec#@}" "$new" || die "cannot read ${spec#@}"
    elif [[ -n $spec ]]; then [[ $spec =~ ^[1-9][0-9]?$ ]] || die "$usage"; gen_roster "$spec" "$new"
    elif [[ -n $ROSTER && -f $ROSTER ]]; then cp "$ROSTER" "$new"
    else gen_roster "${CODERS:-3}" "$new"; fi
    roster_check "$new"; load_roster "$new"
    # Nothing may be running on this repository: the architect works in the main checkout.
    for id in "${IDS[@]}"; do
      r="$(run_name "$(agent_dir "$repo" "$id")")"
      ! live_runs | grep -q " omp:$r\$" || die "'$r' is running on this repository: stop it first ('$0 stop $repo', or '$AUTO_OMP stop $repo' for a solo run)"
    done
    check_budget "${#IDS[@]}" || die "not enough agent budget for the team of ${#IDS[@]} that follows the architect (see '$0 budget')"
    mv "$new" "$st/roster"; ROSTER="$st/roster"; REPO="$repo"; PHASE=architect
    if [[ $brief == @* ]]; then cp "${brief#@}" "$st/brief.md" || die "cannot read ${brief#@}"; else printf '%s\n' "$brief" >"$st/brief.md"; fi
    save_team; load_team "$repo"
    rm -f "$st"/{handoff-repairs,handoff-seal,plan-failed}
    read -r first _ <<<"${RVAL[handoff-check]:-}"; first="${first#./}"
    if [[ -n $first ]] && git -C "$repo" cat-file -e "main:$first" 2>/dev/null; then echo "$(git -C "$repo" rev-parse main) $first" >"$st/handoff-seal"; fi
    architect_goal "$st/brief.md" "$st/architect.md"
    echo working >"$st/architect"; date +%s >"$st/started"
    start_architect "$st/architect.md"
    install_pilot_unit
    systemctl --user enable -q --now "$(pilot_unit "$name")"
    echo "Architect running on $repo ('$0 attach $repo' to watch it, '$0 status $repo' to check on it)."
    if (( HOLD )); then echo "When its work passes the checks ('$0 doctor $repo --handoff'), it waits for you: '$0 start $repo @docs/goals/cycle-N/GOAL.md'."
    else echo "When its work passes the checks ('$0 doctor $repo --handoff'), the team of ${#IDS[@]} starts by itself."; fi
    ;;
```

  The header comment gains the `architect` usage lines and a paragraph "Architect:" after "Autopilot:".

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_handoff.Architect tests.test_team.Routing`
Expected: `OK`.

- [ ] **Step 5: Commit**

```bash
git add auto-team.sh auto-omp.sh omp_session.py team-route.py tests/fakes/omp tests/test_handoff.py
git commit -m "feat(team): architect starts one agent on a brief and the handoff contract"
```

---

### Task 6: The pilot hands the architect's work to the team

**Files:**
- Modify: `auto-team.sh` (`__pilot`, `architect --resume`)
- Modify: `tests/test_handoff.py` (class `Handover`)

**Interfaces:**
- Consumes: `doctor --handoff` (Task 4); `architect_goal`, `start_architect`, `PHASE`, `HOLD`, `handoff-since` (Task 5); `AUTO_TEAM_PILOT_POLL` (Task 3).
- Produces: `architect_step <name>` (inside `__pilot`, after `load_team`), and the state words in `$TEAM_HOME/<name>/architect`: `working`, `checking`, `repair N of M`, `held`, `failed: <reason>`.
- Produces: `auto-team.sh architect <repo> --resume`.

- [ ] **Step 1: Write the failing tests** in `tests/test_handoff.py`

```python
# The architect's script: a wrong backlog until $HOME/fixed exists (a repair writes it right).
WRONG = WRITE.replace('- [ ] c1-00$i (core', '  - [ ] c1-00$i (core')
REPAIRABLE = f'if [[ -e $HOME/tries ]]; then git rm -rqf docs; {WRITE}; else touch $HOME/tries; {WRONG}; fi'


class Handover(Architect):
    def run_architect(self, e, *args, roster=ROSTER):
        self.bare_repo(e)
        self.architect(e, *args, roster=roster)
        return self.pilot(e)

    def test_work_that_passes_starts_the_team(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.run_architect(e)
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start")
            self.assertIn("PHASE=team", e.read(e.home, ".omp/auto-team/app.team"))
            self.assertEqual(self.state(e), "")
            self.assertIn("docs/goals/cycle-1/GOAL.md", self.log(e))
            e.until(lambda: "DONE(" in e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout, 90, "the team to land an item")
            e.team("stop", e.repo)

    def test_an_architect_that_finishes_at_once_is_still_handed_over(self):
        with Env(AUTO_TEAM_PILOT_POLL="3", FAKE_OMP_ARCHITECT=WRITE, FAKE_OMP_THINK="0") as e:
            self.run_architect(e)  # done long before the pilot's first pass
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start")
            e.team("stop", e.repo)

    def test_hold_waits_for_the_operator(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.run_architect(e, "--hold")
            e.until(lambda: self.state(e) == "held", 60, "the handoff to be held")
            s = self.status(e)
            self.assertIn("phase: architect (held", s)
            self.assertIn("start " + e.repo + " @" + e.repo + "/docs/goals/cycle-1/GOAL.md", s)
            self.assertNotIn("Team of 4 running", self.log(e))
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)  # the architect was stopped
            e.team("start", e.repo, "@" + e.repo + "/docs/goals/cycle-1/GOAL.md")
            self.assertNotIn("phase: architect", self.status(e))
            e.team("stop", e.repo)

    def test_failed_checks_go_back_to_the_architect(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=REPAIRABLE) as e:
            self.run_architect(e)
            e.until(lambda: os.path.exists(e.home + "/.omp/auto-team/app/repair.md"), 60, "the repair")
            repair = e.read(e.home, ".omp/auto-team/app/repair.md")
            self.assertIn("repair 1 of 2", repair)
            self.assertIn("the team would not see this item", repair)
            self.assertIn(e.home + "/.omp/auto-team/app/architect.md", repair)
            self.assertIn("never weaken a test or a gate", repair)
            e.until(lambda: "Team of 4 running" in self.log(e), 60, "the team to start after the repair")
            e.team("stop", e.repo)

    def test_it_gives_up_after_the_last_repair_and_starts_nothing(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRONG) as e:
            self.run_architect(e, roster=ROSTER + "@handoff-repairs 1\n")
            e.until(lambda: self.state(e).startswith("failed: "), 90, "the handoff to give up")
            self.assertIn("backlog format", self.state(e))
            s = self.status(e)
            self.assertIn("problem: architect: ", s)
            self.assertIn("architect " + e.repo + " --resume", s)
            self.assertNotIn("Team of 4 running", self.log(e))
            self.assertEqual(e.read(e.home, ".omp/auto-team/app/handoff-repairs").strip(), "1")

    def test_resume_after_giving_up(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=f'if [[ -e $HOME/fixed ]]; then git rm -rqf docs; {WRITE}; else {WRONG}; fi') as e:
            self.run_architect(e, roster=ROSTER + "@handoff-repairs 0\n")
            e.until(lambda: self.state(e).startswith("failed: "), 60, "the handoff to give up")
            open(e.home + "/fixed", "w").close()  # whatever was wrong outside the repository is put right
            e.team("architect", e.repo, "--resume")
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the team to start")
            e.team("stop", e.repo)

    def test_stop_and_resume_in_the_architect_phase(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=f"sleep 4; {WRITE}") as e:
            p = self.run_architect(e)
            e.team("stop", e.repo); p.kill(); p.wait()
            self.assertNotEqual(e.tmux("auto-omp-app", "has-session", "-t", "omp-app", check=False).returncode, 0)
            e.team("resume", e.repo)
            self.pilot(e)
            e.until(lambda: "Team of 4 running" in self.log(e), 90, "the team to start")
            e.team("stop", e.repo)

    def test_a_team_that_would_not_start_is_reported(self):
        with Env(AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_ARCHITECT=WRITE) as e:
            self.bare_repo(e)
            self.architect(e)
            e.env["AUTO_AGENT_BUDGET"] = "2"  # taken by something else in the meantime
            self.pilot(e)
            e.until(lambda: self.state(e).startswith("failed: could not start the team"), 60, "the failed start")
            self.assertIn("agent budget", self.state(e))
```

With `@handoff-repairs 0` the resume path sends the architect back once: `--resume` always grants one more run.

- [ ] **Step 2: Run them, expect failure**

Run: `$PY -B -m unittest tests.test_handoff.Handover`
Expected: the eight new tests time out waiting (the pilot has no architect step), plus the inherited `Architect` tests pass.

- [ ] **Step 3: Implement** in `auto-team.sh`

Inside `__pilot`, before the loop:

```bash
    architect_step() {
      local st="$TEAM_HOME/$name" was state out n max goal why
      was="$(cat "$st/architect" 2>/dev/null || true)"
      case "$was" in held|failed:*) return 0 ;; esac  # the operator's move
      state="$("$AUTO_OMP" goal-state "$REPO" "$(cat "$st/handoff-since" 2>/dev/null || echo 0)")"
      [[ $state == complete ]] || return 0
      echo checking >"$st/architect"
      note "the architect's goal is complete; running the checks"
      if out="$("$SELF" doctor "$REPO" "@$ROSTER" --handoff 2>&1)"; then
        "$AUTO_OMP" stop "$REPO" >>"$log" 2>&1 || true
        goal="$REPO/docs/goals/cycle-$(cycle_no)/GOAL.md"
        if [[ ${HOLD:-0} == 1 ]]; then
          echo held >"$st/architect"
          note "the checks pass; held for the operator: $SELF start $REPO @$goal"
        elif out="$(AUTO_TEAM_PREFLIGHT=0 "$SELF" start "$REPO" "@$goal" "@$ROSTER" 2>&1)"; then
          printf '%s\n' "$out" >>"$log"
          note "the checks pass; started the team on $goal"
        else
          printf '%s\n' "$out" >>"$log"
          echo "failed: could not start the team: $(tail -n 1 <<<"$out")" >"$st/architect"
          note "the checks pass but the team would not start (above)"
        fi
        return 0
      fi
      printf '%s\n' "$out" >>"$log"
      n="$(cat "$st/handoff-repairs" 2>/dev/null || echo 0)"; max="${RNUM[handoff-repairs]:-2}"
      if (( n >= max )); then
        why="$(grep -m1 '^FAIL' <<<"$out" | sed 's/^FAIL *//')"
        echo "failed: ${why:-the checks did not pass}" >"$st/architect"
        note "the checks still fail after $n repair(s); nothing started. '$SELF architect $REPO --resume' sends the architect back once more"
        return 0
      fi
      repair_goal "$((n + 1))" "$max" "$out" >"$st/repair.md"
      echo "$((n + 1))" >"$st/handoff-repairs"; echo "repair $((n + 1)) of $max" >"$st/architect"
      note "the checks failed; sending the architect back with them (repair $((n + 1)) of $max)"
      start_architect "$st/repair.md" || { echo "failed: could not restart the architect" >"$st/architect"; note "could not restart the architect"; }
    }
```

Before the `case`, beside `architect_goal`:

```bash
repair_goal() {  # <attempt> <of> <doctor output>
  local st="$TEAM_HOME/$(basename "$REPO")" f
  cat <<EOF
# Goal: finish the architect's work so that the handoff checks pass

You are the architect of this repository. Your full instructions are in \`$st/architect.md\`: read
that file in full first. You declared the work complete, but the checks it lists failed. This is
repair $1 of $2. You are running unattended: never ask questions.

Fix the cause of every FAIL below, not the check: never weaken a test or a gate to make it pass, and
never edit the handoff check's own file. If a failure is outside this repository (a remote that
does not answer, Docker not running, a missing program), write it in \`docs/goals/BLOCKERS.md\`,
commit, and stop: you cannot fix it. Run \`$SELF doctor $REPO --handoff\` yourself until it passes,
commit with explicit paths, push if there is a remote, and stop.

## What failed

\`\`\`text
$(grep -E '^(FAIL|warn|      )' <<<"$3" | head -n 60)
\`\`\`
EOF
  for f in gate check; do
    [[ -s $st/handoff-$f.log ]] || continue
    printf '\n## The last lines of the %s\n\n```text\n%s\n```\n' "$f" "$(tail -n 60 "$st/handoff-$f.log")"
  done
}
```

In the loop, directly after `load_team "$REPO"` (before `install_batch_guard` and the plan-failed block):

```bash
      if [[ ${PHASE:-team} == architect ]]; then
        architect_step
        # With the autopilot off, the pilot was only here for the handoff.
        if [[ ${AUTOPLAN:-1} != 1 ]] && { [[ $(cat "$TEAM_HOME/$name/architect" 2>/dev/null) == held ]] || grep -q '^PHASE=team' "$TEAM_HOME/$name.team"; }; then
          systemctl --user disable -q --now "$(pilot_unit "$name")" 2>/dev/null || true; exit 0
        fi
        continue
      fi
```

`stop|resume`: in the architect phase the roster's agents were never started, so stop and resume only the solo run: wrap the agent loop as `if [[ ${PHASE:-team} == architect ]]; then "$AUTO_OMP" "$cmd" "$REPO" || true; else <the existing loop>; fi`. `resume` enables the pilot in the architect phase whatever `AUTOPLAN` is.

`architect <repo> --resume` (replacing Task 5's `die`):

```bash
    if [[ $1 == --resume ]]; then
      load_team "$repo"
      [[ ${PHASE:-team} == architect ]] || die "no architect is recorded for $repo"
      [[ $(cat "$st/architect" 2>/dev/null) == failed:* ]] || die "the architect has not given up ('$0 status $repo' says where it is)"
      n="$(cat "$st/handoff-repairs" 2>/dev/null || echo 0)"; max="${RNUM[handoff-repairs]:-2}"
      # One more run than the roster allows, however many it has had.
      echo "$(( max > 0 ? max - 1 : -1 ))" >"$st/handoff-repairs"
      echo working >"$st/architect"
      install_pilot_unit; systemctl --user enable -q --now "$(pilot_unit "$name")"
      echo "The checks run again within two minutes; if they fail, the architect is sent back once more."
      exit 0
    fi
```

`architect_step` reads `n >= max` with `n = -1, max = 0` as "one repair left", which is what `--resume` grants; `repair_goal` then prints "repair 0 of 0" for that case, so print `$(( $1 > 0 ? $1 : 1 ))` and `$(( $2 > 0 ? $2 : 1 ))` there.

- [ ] **Step 4: Run them, expect a pass**

Run: `$PY -B -m unittest tests.test_handoff`
Expected: `OK`. `status`'s `phase:` and `problem: architect:` lines come from Task 7; until then `test_hold_waits_for_the_operator` and `test_it_gives_up...` fail on those assertions only. Do Task 7 before committing if they do.

- [ ] **Step 5: Commit** (with Task 7 if its lines were needed)

```bash
git add auto-team.sh tests/test_handoff.py
git commit -m "feat(pilot): check the architect's work, send it back, then start the team"
```

---

### Task 7: What the operator sees

**Files:**
- Modify: `team-state.py` (stage and alerts)
- Modify: `auto-team.sh` (`status`, `list`)
- Modify: `tests/test_handoff.py` (two assertions more; the rest were written in Task 6)

`team-ui.py` needs no change: the header prints any stage in capitals, in the highlight style.

**Interfaces:**
- Consumes: `$TEAM_HOME/<name>/architect` and `started` (Tasks 5 and 6).
- Produces: snapshot field `"stage": "architect"` while the `architect` file exists; alerts with `"name": "architect"` for `held` and `failed: ...`.
- Produces: `status` line `phase: architect (<state>, <time since architect was run>)`; `list` shows `architect` in the state column.

- [ ] **Step 1: Write the failing assertions** in `tests/test_handoff.py`

In `Handover.test_hold_waits_for_the_operator`, after the `phase:` assertion (`import json` joins the file's imports):

```python
            self.assertEqual(json.loads(e.team("status", e.repo, "--json").stdout)["stage"], "architect")
            self.assertRegex(e.team("list").stdout, r"(?m)^app +\S+ +architect ")
```

- [ ] **Step 2: Run, expect failure**

Run: `$PY -B -m unittest tests.test_handoff.Handover.test_hold_waits_for_the_operator tests.test_handoff.Handover.test_it_gives_up_after_the_last_repair_and_starts_nothing`
Expected: both fail on what `status` prints: `'phase: architect (held' not found` and `'problem: architect: ' not found`.

- [ ] **Step 3: Implement**

`team-state.py` `snapshot`, after `stage` is chosen:

```python
        arch = route.read(self.home, self.name, "architect").strip()
        if arch:
            stage = "architect"
```

and after the plan-failed alert, before `if push:`:

```python
        if arch == "held":
            n = cycle or "N"
            alert = {"agent": "architect", "name": "architect", "at": None, "text": "the architect's work passes the checks and waits for you",
                     "action": f"read it, then: auto-team.sh start {self.repo} @{self.repo}/docs/goals/cycle-{n}/GOAL.md"}
        elif arch.startswith("failed: "):
            alert = {"agent": "architect", "name": "architect", "at": None, "text": omp.clean("the handoff gave up: " + arch[8:]),
                     "action": f"fix it, then: auto-team.sh architect {self.repo} --resume (auto-team.sh doctor {self.repo} --handoff runs the checks)"}
```

`auto-team.sh` `status`, after the autopilot line:

```bash
    if [[ ${PHASE:-team} == architect ]]; then
      was="$(cat "$TEAM_HOME/$(basename "$REPO")/architect" 2>/dev/null || echo working)"
      since="$(cat "$TEAM_HOME/$(basename "$REPO")/started" 2>/dev/null || date +%s)"
      echo "phase: architect (${was%%:*}, $(human_min $(( ($(date +%s) - since) / 60 ))))"
    fi
```

`list`: the state column is `architect` when `PHASE` is `architect`, else as today.

- [ ] **Step 4: Run, expect a pass**

Run: `$PY -B -m unittest tests.test_handoff tests.test_ui`
Expected: `OK`.

- [ ] **Step 5: Commit**

```bash
git add team-state.py auto-team.sh tests/test_handoff.py
git commit -m "feat(view): show the architect phase and what the handoff waits for"
```

---

### Task 8: README, and the whole suite

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Write the section** "Starting from a brief: `architect`", placed before "Before you start: doctor". It covers, in this order: the one command and what happens next (the diagram's five outcomes as a short list); `--hold`; what the architect is told (the six or seven numbered points, in the operator's words); `@handoff-check`, `@handoff-repairs` and `@route architect` with one example roster fragment; `status` output in each state; `architect --resume`; and that `stop` and `resume` work as for a team. Add `--handoff` and the two new check rows (`tree`, `handoff check`) plus `backlog format` to the doctor section's list. In "Autopilot", add two sentences on the planned backlog being checked and what the alert says.

- [ ] **Step 2: Run the whole suite once, quietly**

Run: `$PY -B -m unittest discover tests 2>&1 | tail -8`
Expected: `OK`. Nothing else may be running tests on the machine at the time.

- [ ] **Step 3: Static checks**

Run: `bash -n auto-team.sh auto-plan.sh auto-omp.sh agent-budget.sh && shellcheck auto-team.sh | grep -c '^In '`
Expected: no syntax error, and no more findings than on `main` (14).

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "docs: starting a team from a brief"
```

---

## Self-review notes

- **Spec coverage:** command and flags (Task 5); contract (Task 5); `doctor --handoff` with tree, agents' `PATH`, `@handoff-check`, sealed file (Task 4); pilot states, repairs, hold, failed, restart-safe (Task 6); `stop`/`resume`/`--resume` (Task 6); `status`, `list`, header, alerts (Task 7); lint rules (Task 1); planned cycles (Tasks 2 and 3); `@route architect` (Task 5); fake omp (Tasks 2 and 5); README (Task 8); the run over existing repositories (Task 1, Step 7).
- **Changed against the first spec draft, already written into the spec:** a short acceptance text is a warning; a `needs:` id is only checked within its own cycle; completion is read from sessions written since the architect's start, not from "seen running".
- **Not tested here:** the real `omp`'s behaviour when its goal completes, and a real remote. The first real use is the test of those.
