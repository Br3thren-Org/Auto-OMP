"""The page check at a landing: the roster's @render command where the fast gate runs (T land,
T land-batch, land-commit), with a small script in the command's place and the fake omp. And the
roster's @protect paths, which no agent's work may change on its way to main."""
import difflib
import fcntl
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_handoff  # noqa: E402
from harness import ROSTER, Env  # noqa: E402

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 5)]
BACKLOG = "docs/goals/cycle-1/BACKLOG.md"
# The gate leaves a line too, so a test can tell which of the two ran first.
GATED = ROSTER.replace("@fast-gate true", '@fast-gate echo "$PWD $(date +%s%N)" >>"$HOME/gate-calls"')
RENDER = GATED + '@render bash "$HOME/render.sh"\n@render-paths site/\n'
APPROVED = "docs/design/approved/"
PROTECT = GATED + f"@protect {APPROVED}\n"
FINDING = 'app /bad.html 390 light: squeezed text: 4 words on 4 lines: main > p "Four words drawn here"'
# The command in @render's place. What it does is set by files in $HOME: render-says (lines to
# print), render-exit (its status, default 0), render-bad (files: status 1 when the checkout has
# every one of them), render-shot (leave a picture), render-leaves (leave files in the checkout:
# one untracked, one ignored, and a change to every tracked page), render-sleep (seconds it takes),
# render-commits (commit a file in the checkout; "all": everything it finds there), render-switches
# (leave the checkout on another branch), render-moves (go to another branch and commit everything
# there; "detached": on no branch), render-sleeper (leave a process behind),
# render-missing (run a program that is not there), render-kill (die of a KILL), render-graceful
# (exit 0 when told to end), render-stubborn (ignore being told to end), render-clock (seconds the
# clock has moved on by the time it ends, for a test whose `date` reads $HOME/clock-ahead),
# render-oom (die of a KILL together with the shell that keeps its status, as when the kernel or
# systemd ends them all).
SCRIPT = r"""
echo "$PWD $(git rev-parse HEAD) $AUTO_TEAM_SHOTS $(date +%s%N)" >>"$HOME/render-calls"
[[ ! -e $HOME/render-shot ]] || echo picture >"$AUTO_TEAM_SHOTS/page.png"
if [[ -e $HOME/render-leaves ]]; then
  mkdir -p site/out dist
  echo built >site/built.txt; echo built >site/out/index.html; echo cache >dist/cache.txt
  for f in site/*.html; do echo "<!-- drawn -->" >>"$f"; done
fi
if [[ -e $HOME/render-commits ]]; then
  mkdir -p site; echo extra >site/extra.txt; git add site/extra.txt
  [[ ! -s $HOME/render-commits ]] || git add -A
  git commit -qm "the check's own commit"
fi
[[ ! -e $HOME/render-switches ]] || git switch -q -C check-branch
if [[ -e $HOME/render-moves ]]; then
  if [[ -s $HOME/render-moves ]]; then git switch -q --detach; else git switch -q -C check-branch; fi
  git add -A; git commit -qm "the check's own commit, elsewhere"
fi
[[ ! -e $HOME/render-clock ]] || cp "$HOME/render-clock" "$HOME/clock-ahead"
[[ ! -e $HOME/render-says ]] || cat "$HOME/render-says"
[[ ! -e $HOME/render-sleep ]] || sleep "$(cat "$HOME/render-sleep")"
if [[ -e $HOME/render-graceful ]]; then trap "exit 0" TERM; sleep 61 & echo $! >>"$HOME/sleepers"; wait; fi
if [[ -e $HOME/render-stubborn ]]; then trap "" TERM; echo $$ >>"$HOME/sleepers"; exec sleep 62; fi
if [[ -e $HOME/render-sleeper ]]; then sleep 300 & echo $! >>"$HOME/sleepers"; fi
if [[ -e $HOME/render-missing ]]; then no-such-page-checker --site site; exit $?; fi
[[ ! -e $HOME/render-kill ]] || kill -KILL $$
if [[ -e $HOME/render-oom ]]; then
  p=$$
  while q="$(ps -o ppid= -p "$p" | tr -d " ")"; [[ $q -gt 1 && $(ps -o comm= -p "$q") != timeout ]]; do p="$q"; done
  kill -KILL "$p" $$
fi
if [[ -e $HOME/render-bad ]]; then
  all=1
  for f in $(cat "$HOME/render-bad"); do [[ -e $f ]] || all=0; done
  (( all )) && exit 1
fi
exit "$(cat "$HOME/render-exit" 2>/dev/null || echo 0)"
"""


class Case(unittest.TestCase):
    """What both classes below do to a team: queue reviewed items and land them, as the agents would."""

    def start(self, e, roster=RENDER):
        e.git_repo(ITEMS)
        e.write("h/render.sh", SCRIPT)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", roster))

    def git(self, e, *argv, **kw):
        return e.sh("git", *argv, **kw).stdout.strip()

    def tip(self, e):
        return self.git(e, "rev-parse", "main")

    def set(self, e, name, text=""):
        """What the command does from now on (see SCRIPT); None takes the setting away."""
        path = os.path.join(e.home, name)
        if text is None:
            os.remove(path)
        else:
            with open(path, "w") as f:
                f.write(text)

    def calls(self, e):
        """One entry per run of the command: where, the commit there, its pictures' directory, when."""
        return [l.split() for l in e.read(e.home, "render-calls").splitlines()]

    def commit(self, e, where, files, message):
        """One commit in the checkout <where>: the files given, path: text (None: the file goes)."""
        for path, text in files.items():
            full = os.path.join(where, path)
            if text is None:
                os.remove(full)
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        e.sh("git", "add", "-A", "--", *files, cwd=where)
        e.sh("git", "commit", "-qm", message, cwd=where)

    def build(self, e, item, files, who="coder1"):
        """Claim <item> as <who> and commit the files on team/<item>; returns <who>'s checkout."""
        w = f"{e.repo}-{who}"
        e.sh(e.scripts + "/auto-team.sh", "claim", item, cwd=w)
        e.sh("git", "switch", "-q", "-c", f"team/{item}", "main", cwd=w)
        self.commit(e, w, files, item)
        return w

    def queue(self, e, item, files, who="coder1", fix=None):
        """Build <item> (the files given, path: text) as <who>, submit it and review it as the
        gatekeeper, who first commits the files of <fix> on the review branch."""
        T, k = e.scripts + "/auto-team.sh", e.repo + "-keeper"
        w = self.build(e, item, files, who)
        e.sh(T, "submit", item, "n", cwd=w)
        e.sh(T, "review", cwd=k)
        e.sh("git", "switch", "-q", "-c", f"review/{item}", f"team/{item}", cwd=k)
        if fix:
            self.commit(e, k, fix, f"review: {item}")
        e.sh(T, "reviewed", item, "ok", cwd=k)

    def land(self, e, *argv):
        """`T land` as the gatekeeper."""
        return e.sh(e.scripts + "/auto-team.sh", "land", *argv, cwd=e.repo + "-keeper", check=False)

    def queued(self, e):
        """The queue's entries, item: text."""
        d = os.path.join(e.repo, ".git/auto-team/ready")
        return {f.split("-", 1)[1]: e.read(d, f) for f in sorted(os.listdir(d))} if os.path.isdir(d) else {}

    def on_main(self, e, path):
        return e.sh("git", "cat-file", "-e", f"main:{path}", check=False).returncode == 0

    def shots(self, e):
        d = os.path.join(e.repo, ".git/auto-team/shots")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def record(self, e):
        return e.read(e.repo, ".git/auto-team/render-failed").splitlines()

    def alert(self, e):
        return json.loads(e.team("status", e.repo, "--json").stdout)["alert"]

    def work(self, e, branch, name, text):
        """The operator's own work: one commit on <branch>, made on main in a clone and fetched."""
        clone = os.path.join(e.tmp, "operator-" + branch.replace("/", "-"))
        e.sh("git", "clone", "-q", e.repo, clone)
        e.sh("git", "switch", "-q", "-c", branch, "origin/main", cwd=clone)
        os.makedirs(os.path.dirname(os.path.join(clone, name)), exist_ok=True)
        with open(os.path.join(clone, name), "w") as f:
            f.write(text)
        e.sh("git", "add", name, cwd=clone)
        e.sh("git", "commit", "-qm", f"operator: {name}", cwd=clone)
        e.sh("git", "fetch", "-q", clone, f"{branch}:{branch}")

    def run_printed(self, e, command, cwd):
        """Run a command a message printed as the agent would: in a shell, T being the team tool."""
        self.assertTrue(command.startswith("T "), command)
        return e.sh("bash", "-c", shlex.quote(e.scripts + "/auto-team.sh") + command[1:], cwd=cwd)

    def end_sleepers(self, e):
        """End what a gate or a command left behind, each only if it is still our sleep."""
        for pid in e.read(e.home, "sleepers").split():
            if e.read(f"/proc/{pid}/cmdline") == "sleep\0" + "300\0":
                os.kill(int(pid), signal.SIGKILL)


class RenderGate(Case):
    def test_a_group_outside_the_paths_lands_without_the_check(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"docs/x.md": "x\n", "website/site/a.html": "a\n"})
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertTrue(self.on_main(e, "docs/x.md"))
            self.assertEqual(self.calls(e), [])
            self.assertEqual(self.shots(e), [])

    def test_a_command_that_commits_does_not_change_what_lands(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.set(e, "render-commits")
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            before, item = self.tip(e), self.git(e, "rev-parse", "review/c1-001")
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            (_, merge, _, _), = self.calls(e)
            # main is the merge that was gated and checked (and the commit that marks the item DONE),
            # not what the command put on top of it.
            self.assertEqual(self.git(e, "rev-parse", "main^"), merge)
            self.assertEqual(self.git(e, "rev-parse", merge + "^1", merge + "^2"), before + "\n" + item)
            self.assertEqual(self.git(e, "diff", "--name-only", merge, "main"), BACKLOG)
            self.assertFalse(self.on_main(e, "site/extra.txt"))
            self.assertNotIn("the check's own commit", self.git(e, "log", "--format=%s", "main"))
            k = e.repo + "-keeper"
            self.assertEqual(self.git(e, "rev-parse", "HEAD", cwd=k), self.tip(e))
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "")

    def test_a_group_inside_the_paths_is_checked_in_the_landing_checkout_after_the_gate(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, RENDER.replace("@render-paths site/", "@render-paths site/ packages/shared/"))  # each path counts
            goals = {a: e.read(e.home, ".omp/auto-team/app", f"{a}.md") for a in ("tester", "keeper")}
            self.queue(e, "c1-001", {"packages/shared/a.css": "a\n", "packages/other/b.css": "b\n"})
            before = self.tip(e)
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertEqual(r.returncode, 0)
            (where, commit, shots, at), = self.calls(e)
            self.assertEqual(where, e.repo + "-keeper")
            # main is the merge that was checked, and the commit that marks the item DONE on it.
            self.assertEqual(self.git(e, "rev-parse", "main^"), commit)
            self.assertEqual(self.git(e, "rev-parse", commit + "^1"), before)
            self.assertEqual(self.git(e, "diff", "--name-only", commit, "main"), BACKLOG)
            self.assertEqual(os.path.dirname(shots), e.repo + "/.git/auto-team/shots")
            self.assertTrue(shots.endswith("-c1-001"), shots)
            (gate_where, gate_at), = [l.split() for l in e.read(e.home, "gate-calls").splitlines()]
            self.assertEqual(gate_where, where)
            self.assertLess(int(gate_at), int(at))
            self.assertEqual(self.record(e), [])
            # Both who land are told about it, since this roster has the command.
            self.assertIn("PAGE CHECK COULD NOT RUN", goals["keeper"])
            self.assertIn("page check (when the change touches site/ packages/shared/)", goals["keeper"])
            self.assertIn("page check on the batch (when the change touches site/ packages/shared/)", goals["tester"])

    def test_findings_are_a_gate_failure(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/good.html": "good\n"})
            self.queue(e, "c1-002", {"site/bad.html": "bad\n"}, "coder2")
            self.set(e, "render-bad", "site/bad.html\n")
            self.set(e, "render-says", FINDING + "\n")
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertRegex(r.stdout, r"(?m)^FAILED: c1-002 fails the page check alone")
            self.assertIn("or the page check's findings", r.stdout)
            self.assertIn(FINDING, r.stdout)  # the evidence to reject with
            self.assertNotIn("PAGE CHECK COULD NOT RUN", r.stdout)
            self.assertTrue(self.on_main(e, "site/good.html"))
            self.assertFalse(self.on_main(e, "site/bad.html"))
            self.assertEqual(list(self.queued(e)), ["c1-002"])
            log = r.stdout.split("FAILED: c1-002", 1)[1].split("full log: ", 1)[1].split(")", 1)[0].split(";", 1)[0]
            self.assertIn(FINDING, e.read(log))
            self.assertEqual(self.record(e), [])

    def test_a_finding_only_the_whole_group_has_stops_the_landing(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.queue(e, "c1-002", {"site/b.html": "b\n"}, "coder2")
            self.set(e, "render-bad", "site/a.html site/b.html\n")  # only the two together
            self.set(e, "render-says", FINDING + "\n")
            t0 = time.time()
            r = self.land(e)
            self.assertLess(time.time() - t0, 60)
            self.assertEqual(r.returncode, 1)
            self.assertLessEqual(len(self.calls(e)), 4)
            landed = [p for p in ("site/a.html", "site/b.html") if self.on_main(e, p)]
            self.assertEqual(landed, ["site/a.html"])  # one half passed alone and is on main
            # The item named is the one that has the finding on main as it is now, and it is still queued.
            self.assertRegex(r.stdout, r"(?m)^FAILED: c1-002 ")
            self.assertNotRegex(r.stdout, r"(?m)^FAILED: c1-001")
            self.assertEqual(list(self.queued(e)), ["c1-002"])
            self.assertEqual(self.record(e), [])

    def test_a_check_that_cannot_run_blames_nobody(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.queue(e, "c1-002", {"docs/x.md": "x\n"}, "coder2")
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", "a line before\nno browser was found: install one\n\n")
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout.count("PAGE CHECK COULD NOT RUN: no browser was found: install one (status 3). Held back: c1-001. "), 1)
            self.assertIn("T tell lead", r.stdout)
            self.assertNotIn("FAILED:", r.stdout)
            self.assertIn("LANDED: c1-002", r.stdout)
            self.assertTrue(self.on_main(e, "docs/x.md"))
            self.assertFalse(self.on_main(e, "site/a.html"))
            self.assertEqual(len(self.calls(e)), 1)  # the rest was tried without a second run of it
            self.assertEqual(list(self.queued(e)), ["c1-001"])
            self.assertIn("reviewed-by: keeper", self.queued(e)["c1-001"])
            self.assertFalse(os.path.exists(e.repo + "/.git/auto-team/rejects/c1-001"))
            since, command, why, what = self.record(e)
            self.assertAlmostEqual(int(since), time.time(), delta=60)
            self.assertEqual((command, why, what), ('bash "$HOME/render.sh"', "no browser was found: install one (status 3)", "c1-001+c1-002"))
            self.assertEqual(self.shots(e), [])
            status = e.team("status", e.repo).stdout
            self.assertRegex(status, r"(?m)^ +problem: page check: could not run for c1-001\+c1-002: no browser was found: install one \(status 3\) — fix the @render command")
            self.assertIn("nothing that touches site/ lands", status)
            a = self.alert(e)
            self.assertEqual((a["name"], a["at"]), ("page check", int(since)))
            # A landing the check is not for goes on, makes no call and leaves the record: it is
            # still true that the check cannot run.
            self.queue(e, "c1-003", {"docs/y.md": "y\n"}, "coder2")
            r = self.land(e, "--only", "c1-003")
            self.assertIn("LANDED: c1-003", r.stdout)
            self.assertEqual(len(self.calls(e)), 1)
            self.assertEqual(self.record(e), [since, command, why, what])
            # It still cannot run: every item left needs it, so the landing ends at once, and the
            # record keeps the time the failures began.
            with open(e.repo + "/.git/auto-team/render-failed", "w") as f:
                f.write("\n".join(["1000", command, why, what]) + "\n")
            r = self.land(e)
            self.assertEqual(r.stdout.count("PAGE CHECK COULD NOT RUN"), 1)
            self.assertNotIn("FAILED:", r.stdout)
            self.assertEqual(len(self.calls(e)), 2)
            self.assertEqual(self.record(e), ["1000", command, why, "c1-001"])
            self.assertEqual(self.alert(e)["at"], 1000)
            self.set(e, "render-exit", "0\n")
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertEqual(r.returncode, 0)
            self.assertTrue(self.on_main(e, "site/a.html"))
            self.assertEqual(self.record(e), [])
            self.assertNotIn("page check", e.team("status", e.repo).stdout)
            self.assertIsNone(self.alert(e))

    def test_what_waits_for_the_check_does_not_hold_up_the_rest(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_WAIT="0") as e:
            self.start(e, RENDER + "@land-max 2\n")
            record = e.repo + "/.git/auto-team/render-failed"

            def woken():
                """Whether T wait sends the gatekeeper to land something."""
                return "reviewed fast-lane items are waiting" in e.sh(e.scripts + "/auto-team.sh", "wait", cwd=e.repo + "-keeper").stdout

            def gates():
                return len(e.read(e.home, "gate-calls").splitlines())

            def back(minutes):
                """The record as if it had last been written so long ago."""
                os.utime(record, (time.time() - minutes * 60,) * 2)
            # More items than a group takes need the check, and it cannot run.
            for n, who in ((1, "coder1"), (2, "coder2"), (3, "coder1")):
                self.queue(e, f"c1-00{n}", {f"site/{n}.html": "x\n"}, who)
            self.set(e, "render-exit", "3\n")
            self.assertTrue(woken())
            self.assertIn("Held back: c1-001 c1-002.", self.land(e).stdout)
            self.assertEqual((len(self.calls(e)), gates()), (1, 1))
            self.assertFalse(woken())  # they are no reason to run the gate again at once
            # One that needs no check, newer than all of them: the gatekeeper is woken for it and it lands.
            self.queue(e, "c1-004", {"docs/x.md": "x\n"}, "coder2")
            self.assertTrue(woken())
            # The check is tried again some minutes after it last could not run, with the oldest
            # items; and the time counts from that try, so the next landing is the other item's.
            back(11)
            self.assertIn("Held back: c1-001 c1-002.", self.land(e).stdout)
            self.assertEqual((len(self.calls(e)), gates()), (2, 2))
            r = self.land(e)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("LANDED: c1-004", r.stdout)
            self.assertRegex(r.stdout, r"(?m)^leaving c1-001 c1-002 c1-003 for a later T land")
            self.assertEqual((len(self.calls(e)), gates()), (2, 3))
            self.assertEqual(list(self.queued(e)), ["c1-001", "c1-002", "c1-003"])
            self.assertFalse(woken())
            back(9)
            self.assertFalse(woken())
            back(11)
            self.assertTrue(woken())
            # With nothing else left they are tried whenever T land is run.
            back(1)
            self.assertIn("Held back: c1-001 c1-002.", self.land(e).stdout)
            self.assertEqual(len(self.calls(e)), 3)
            # Once the check runs they land, in the order they came in.
            self.set(e, "render-exit", "0\n")
            self.assertIn("LANDED: c1-001 c1-002", self.land(e).stdout)
            self.assertEqual(self.record(e), [])
            self.assertTrue(woken())
            self.assertIn("LANDED: c1-003", self.land(e).stdout)

    def test_the_line_to_pass_on_is_safe_to_run(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            why = """Get one with `touch pwned` or "$(touch pwned)"; it's not there"""
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", why + "\n")
            line, = [l for l in self.land(e).stdout.splitlines() if l.startswith("PAGE CHECK COULD NOT RUN: ")]
            self.run_printed(e, line[line.index("T tell lead"):], e.repo + "-keeper")
            self.assertIn(f"{why} (status 3). Held back: c1-001.", e.read(e.repo, ".git/auto-team/inbox-tester.md"))
            for d in (e.repo, e.repo + "-keeper", e.home):
                self.assertFalse(os.path.exists(d + "/pwned"), d)

    def test_the_alert_keeps_an_agent_that_is_blocked(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", "no browser was found\n")
            self.land(e)
            with open(f"{e.runs}/omp-app-coder1.failed", "w") as f:
                f.write("auth: Invalid API key\n")
            a = self.alert(e)
            self.assertEqual(a["name"], "page check")
            self.assertRegex(a["text"], r"^could not run for c1-001: no browser was found \(status 3\); also coder1: auth: Invalid API key$")
            self.assertRegex(a["action"], r"^fix the @render command .*; coder1: fix the key, then retry$")

    def test_a_render_paths_line_git_refuses_is_shown(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            roster = e.home + "/.omp/auto-team/app/roster"
            self.queue(e, "c1-001", {"docs/x.md": "x\n"})
            with open(roster, "w") as f:
                f.write(RENDER.replace("@render-paths site/", "@render-paths ../site/"))
            self.assertIn("LANDED: c1-001", self.land(e).stdout)
            self.assertEqual(len(self.calls(e)), 1)  # nothing says that the check is not for it
            a = self.alert(e)
            self.assertEqual(a["name"], "roster")
            self.assertRegex(a["text"], r"^git does not take the @render-paths line \(\.\./site/\): fatal: \.\./site/: .* outside repository")
            self.assertIn("the page check runs at every landing", a["action"])
            with open(roster, "w") as f:
                f.write(RENDER)
            self.assertIsNone(self.alert(e))

    def test_only_the_commands_own_exit_1_blames_an_item(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            before = self.tip(e)
            # What runs the command fails before the command does: T heavy's systemd-run, for the
            # check alone (the gate's call has no AUTO_TEAM_SHOTS).
            fakes, shim = e.env["PATH"].split(":")[0], os.path.join(e.tmp, "bin")
            os.makedirs(shim)
            os.makedirs(e.home + "/.config/systemd/user", exist_ok=True)
            open(e.home + "/.config/systemd/user/auto-team-heavy.slice", "a").close()
            e.write("bin/systemctl", f'#!/bin/bash\n[[ "$*" == "--user show-environment" && -n $AUTO_TEAM_SHOTS ]] && exit 0\nexec {fakes}/systemctl "$@"\n')
            e.write("bin/systemd-run", '#!/bin/bash\necho "Failed to start transient scope unit: Connection refused" >&2\nexit 1\n')
            for f in ("systemctl", "systemd-run"):
                os.chmod(f"{shim}/{f}", 0o755)
            wrapper = {"PATH": f"{shim}:{e.env['PATH']}"}
            for how, text, env, why, ran in (
                    ("render-exit", "2\n", {}, r"the site has no page: build it first \(status 2\)", 1),
                    ("render-missing", "", {}, r"no-such-page-checker: command not found \(status 127\)", 1),
                    ("render-kill", "", {}, r"the site has no page: build it first \(ended by signal 9\)", 1),
                    ("render-exit", "1\n", wrapper, r"Failed to start transient scope unit: Connection refused \(status 1\)", 0)):
                with self.subTest(how=how, wrapper=bool(env)):
                    self.set(e, "render-says", "the site has no page: build it first\n")
                    self.set(e, how, text)
                    calls = len(self.calls(e))
                    r = e.sh(e.scripts + "/auto-team.sh", "land", cwd=e.repo + "-keeper", check=False, **env)
                    self.assertEqual(r.returncode, 1)
                    self.assertRegex(r.stdout, rf"(?m)^PAGE CHECK COULD NOT RUN: .*{why}\. Held back: c1-001\. ")
                    self.assertNotIn("FAILED:", r.stdout)
                    self.assertNotIn("found problems", r.stdout)
                    self.assertEqual(len(self.calls(e)) - calls, ran)
                    self.assertEqual(self.tip(e), before)
                    self.assertIn("reviewed-by: keeper", self.queued(e)["c1-001"])
                    self.assertFalse(os.path.exists(e.repo + "/.git/auto-team/rejects/c1-001"))
                    self.assertRegex(self.record(e)[2], why + "$")
                    self.assertEqual(self.shots(e), [])
                    self.set(e, how, None)
                    os.remove(e.repo + "/.git/auto-team/render-failed")

    def test_a_running_view_follows_the_roster(self):
        # One state object, as the view's watcher keeps for as long as it runs, asked three times
        # while the operator changes the team's roster under it.
        drive = ("import argparse, importlib, json, sys\n"
                 "sys.path.insert(0, sys.argv[1]); state = importlib.import_module('team-state')\n"
                 "repo, roster, runs, home = sys.argv[2:6]\n"
                 "team = state.Team(argparse.Namespace(repo=repo, roster=roster, runs=runs, home=home, batch_cap=60, autopilot=0))\n"
                 "alerts = [team.snapshot()['alert']]\n"
                 "for text in sys.argv[6:]:\n"
                 "    open(roster, 'w').write(text)\n"
                 "    alerts.append(team.snapshot()['alert'])\n"
                 "print(json.dumps(alerts))\n")
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-exit", "3\n")
            self.assertIn("PAGE CHECK COULD NOT RUN", self.land(e).stdout)
            home = e.home + "/.omp/auto-team"
            r = e.sh(sys.executable, "-B", "-c", drive, e.scripts, e.repo, home + "/app/roster", e.runs, home,
                     RENDER.replace("@render-paths site/", "@render-paths site/shop/ packages/"), GATED)
            first, narrowed, gone = json.loads(r.stdout)
            self.assertTrue(first["action"].endswith("nothing that touches site/ lands"), first)
            self.assertEqual(narrowed["name"], "page check")
            self.assertTrue(narrowed["action"].endswith("nothing that touches site/shop/ packages/ lands"), narrowed)
            self.assertIsNone(gone)

    def test_the_record_ends_with_the_render_line(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-exit", "3\n")
            self.assertIn("PAGE CHECK COULD NOT RUN", self.land(e).stdout)
            self.assertEqual(self.alert(e)["name"], "page check")
            # The operator takes the check out of the team's roster: nothing waits for it any more.
            with open(e.home + "/.omp/auto-team/app/roster", "w") as f:
                f.write(GATED)
            self.assertIsNone(self.alert(e))
            self.assertNotIn("page check", e.team("status", e.repo).stdout)
            self.assertEqual(len(self.record(e)), 4)  # until the next landing
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertEqual(len(self.calls(e)), 1)
            self.assertEqual(self.record(e), [])

    def test_doctor_runs_it_and_ends_the_alert(self):
        """What the alert tells the operator to run: `doctor <repo> --gate`, on the recorded team's roster."""
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.commit(e, e.repo, {"site/index.html": "x\n"}, "a page")
            e.sh("git", "branch", "-f", "main", "team/batch")
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", "no browser was found\n")
            self.set(e, "render-shot")
            self.assertIn("PAGE CHECK COULD NOT RUN", self.land(e).stdout)
            alert, record, before = self.alert(e), self.record(e), self.tip(e)
            command = re.search(r"auto-team\.sh (doctor \S+ --gate) runs it", alert["action"])[1].split()
            # Not fixed yet: the alert stays as the landing made it, and nobody is blamed.
            r = e.team(*command, check=False)
            self.assertRegex(r.stdout, r"(?m)^FAIL +page check: could not run on main: no browser was found \(status 3\); ")
            self.assertEqual((r.returncode, self.alert(e), self.record(e)), (1, alert, record))
            self.set(e, "render-exit", "0\n")
            r = e.team(*command, check=False)
            self.assertRegex(r.stdout, r"(?m)^ok +page check: ")
            self.assertEqual((r.returncode, self.alert(e), self.record(e)), (0, None, []))
            # It landed nothing and left no pictures; the item is still reviewed and lands next.
            self.assertEqual((self.tip(e), list(self.queued(e)), self.shots(e)), (before, ["c1-001"], []))
            self.assertIn("LANDED: c1-001", self.land(e).stdout)

    def test_a_process_the_command_leaves_behind_does_not_hold_the_landing_lock(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_HEAVY_SLOTS="8") as e:  # each sleeper keeps a slot of T heavy
            try:
                # The gate leaves one too.
                self.start(e, ROSTER.replace("@fast-gate true", '@fast-gate sleep 300 & echo $! >>"$HOME/sleepers"')
                           + '@render bash "$HOME/render.sh"\n@render-paths site/\n')
                self.set(e, "render-sleeper")
                self.queue(e, "c1-001", {"site/a.html": "a\n"})
                self.assertIn("LANDED: c1-001", self.land(e).stdout)
                alive = [p for p in e.read(e.home, "sleepers").split() if os.path.exists(f"/proc/{p}")]
                self.assertEqual(len(alive), 2)
                with open(e.repo + "/.git/auto-team/.land.lock", "w") as f:  # nothing holds the landing lock
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.queue(e, "c1-002", {"site/b.html": "b\n"})
                r = self.land(e)
                self.assertNotIn("waiting for the landing lock", r.stdout)
                self.assertIn("LANDED: c1-002", r.stdout)
                # T land-batch's check the same.
                with open(e.repo + "/site.txt", "w") as f:
                    f.write("batch\n")
                e.sh("git", "add", "site.txt")
                e.sh("git", "commit", "-qm", "the batch")
                e.sh("git", "merge", "-q", "--no-edit", "main")
                os.makedirs(e.repo + "/site/x")
                with open(e.repo + "/site/x/c.html", "w") as f:
                    f.write("c\n")
                e.sh("git", "add", "site/x/c.html")
                e.sh("git", "commit", "-qm", "a page on the batch")
                e.sh(e.scripts + "/auto-team.sh", "land-batch", cwd=e.repo)
                self.assertEqual(len(self.calls(e)), 3)
                with open(e.repo + "/.git/auto-team/.land.lock", "w") as f:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                self.end_sleepers(e)

    def test_a_process_left_behind_keeps_no_heavy_slot(self):
        with Env(FAKE_OMP_IDLE="1", AUTO_TEAM_HEAVY_SLOTS="2") as e:
            T = e.scripts + "/auto-team.sh"
            try:
                self.start(e, ROSTER.replace("@fast-gate true", '@fast-gate sleep 300 & echo $! >>"$HOME/sleepers"')
                           + '@render bash "$HOME/render.sh"\n@render-paths site/\n')
                self.set(e, "render-sleeper")
                self.queue(e, "c1-001", {"site/a.html": "a\n"})
                self.queue(e, "c1-002", {"site/b.html": "b\n"}, "coder2")
                os.makedirs(e.repo + "/.git/auto-team/slots")
                with open(e.repo + "/.git/auto-team/slots/1", "w") as taken:  # there are two: this leaves one
                    fcntl.flock(taken, fcntl.LOCK_EX)
                    for item in ("c1-001", "c1-002"):
                        r = e.sh("timeout", "40", T, "land", "--only", item, cwd=e.repo + "-keeper", check=False)
                        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                        self.assertIn(f"LANDED: {item}", r.stdout)
                        r = e.sh("timeout", "20", T, "heavy", "true", check=False)
                        self.assertEqual((r.returncode, r.stderr), (0, ""))
                alive = [p for p in e.read(e.home, "sleepers").split() if os.path.exists(f"/proc/{p}")]
                self.assertEqual(len(alive), 4)  # two of the gate's and two of the check's
                for p in alive:
                    fds = [os.readlink(f"/proc/{p}/fd/{n}") for n in os.listdir(f"/proc/{p}/fd")]
                    self.assertEqual([f for f in fds if "/slots/" in f or f.endswith(".land.lock")], [])
            finally:
                self.end_sleepers(e)

    def test_heavy_runs_a_command_as_if_it_were_run_itself(self):
        with Env() as e:
            e.git_repo(ITEMS)
            T = e.scripts + "/auto-team.sh"
            r = subprocess.run([T, "heavy", "bash", "-c", "cat; echo no >&2; exit 7"], cwd=e.repo, env=e.env, input="in\n", capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (7, "in\n", "no\n"))
            r = e.sh(T, "heavy", "bash", "-c", "kill -KILL $$", check=False)
            self.assertEqual((abs(r.returncode) % 128, r.stderr), (9, ""))
            # A TERM for T heavy alone ends the command, which has its say; an INT is a terminal's, for all of them.
            # (`timeout` moves to a process group of its own, which a terminal's INT does not reach.)
            for sig, whole, trap, status, limit in ((signal.SIGTERM, False, 'trap "echo bye; exit 5" TERM; ', 5, []), (signal.SIGTERM, False, "", -signal.SIGTERM, []),
                                                    (signal.SIGINT, True, "", -signal.SIGINT, []), (signal.SIGINT, True, "", -signal.SIGINT, ["timeout", "60"])):
                with self.subTest(sig=sig, trap=trap, limit=limit):
                    p = subprocess.Popen([T, "heavy", *limit, "bash", "-c", trap + "echo up; while :; do sleep 0.1; done"], cwd=e.repo, env=e.env,
                                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
                    try:
                        self.assertEqual(p.stdout.readline(), "up\n")
                        (os.killpg if whole else os.kill)(p.pid, sig)
                        self.assertEqual(p.communicate(timeout=10)[0], "bye\n" if trap else "")
                        self.assertEqual(p.returncode, status)
                    finally:
                        subprocess.run(["pkill", "-KILL", "-s", str(p.pid)])

    def test_a_gate_that_outlives_its_landing_keeps_the_next_one_out(self):
        gate = '@fast-gate echo x >>"$HOME/gates"; while [[ -e $HOME/hold ]]; do sleep 0.1; done'
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER.replace("@fast-gate true", gate))
            T, k, running = e.scripts + "/auto-team.sh", e.repo + "-keeper", []
            gates = lambda: len(e.read(e.home, "gates").splitlines())

            def landing():
                with open(os.path.join(e.tmp, "landing"), "w") as out:
                    running.append(subprocess.Popen([T, "land"], cwd=k, env=e.env, start_new_session=True, stdin=subprocess.DEVNULL,
                                                    stdout=out, stderr=subprocess.STDOUT))
                return running[-1]
            try:
                for n, sig in ((1, signal.SIGTERM), (2, signal.SIGKILL)):
                    with self.subTest(sig=sig):
                        self.queue(e, f"c1-00{n}", {f"src/{n}.txt": "x\n"})
                        self.set(e, "hold")
                        before = gates()
                        first = landing()
                        e.until(lambda: gates() == before + 1, 20, "the gate to run")
                        first.send_signal(sig)  # T land alone, not its gate
                        first.wait(10)
                        second = landing()
                        e.until(lambda: "waiting for the landing lock" in e.read(e.tmp, "landing"), 20, "the next landing to wait")
                        time.sleep(1)
                        self.assertEqual((second.poll(), gates()), (None, before + 1))  # the checkout is still the first gate's
                        self.set(e, "hold", None)
                        self.assertEqual(second.wait(60), 0, e.read(e.tmp, "landing"))
                        self.assertIn(f"LANDED: c1-00{n}", e.read(e.tmp, "landing"))
                        self.assertEqual(gates(), before + 2)
            finally:
                for p in running:
                    subprocess.run(["pkill", "-KILL", "-s", str(p.pid)])

    def test_a_check_that_runs_past_the_limit_cannot_run(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, RENDER + "@gate-timeout 2\n")
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-says", "page 1 of 40\n")
            before = self.tip(e)
            # The limit itself, with its minutes turned into seconds and 2 s, not 30, between its
            # TERM and its KILL.
            shim = os.path.join(e.tmp, "bin")
            os.makedirs(shim)
            e.write("bin/timeout", '#!/bin/bash\na=(); for x; do [[ $x =~ ^[0-9]+m$ ]] && x="${x%m}s"; [[ $x == --kill-after=* ]] && x=--kill-after=2; a+=("$x"); done\n'
                                   'exec /usr/bin/timeout "${a[@]}"\n')
            # And the clock, which a command can move on (render-clock): the two minutes are over.
            e.write("bin/date", '#!/bin/bash\nexec /usr/bin/date -d "@$(( $(/usr/bin/date +%s) + $(cat "$HOME/clock-ahead" 2>/dev/null || echo 0) ))" "$@"\n')
            for f in ("timeout", "date"):
                os.chmod(f"{shim}/{f}", 0o755)
            e.write("bin/sitecustomize.py", "import os, time\nreal = time.time\n\n\ndef moved_on():\n    try:\n        with open(os.path.expanduser('~/clock-ahead')) as f:\n"
                                            "            return real() + int(f.read())\n    except OSError:\n        return real()\n\n\ntime.time = moved_on\n")
            limit, longer = {"PATH": f"{shim}:{e.env['PATH']}", "PYTHONPATH": shim}, "it ran longer than 2 minutes"
            killed = "page 1 of 40 (ended by signal 9)"

            def left():
                """What is still running of the commands' own sleeps."""
                return [p for p in e.read(e.home, "sleepers").split() if e.read(f"/proc/{p}/cmdline").startswith("sleep\0")]
            try:
                # Ended by the limit: a command that just takes too long, one that takes the TERM and
                # exits 0 (it has not passed), and one that ignores the TERM (the KILL must reach it).
                # And a command that ends by itself with the status the limit reports: not the limit.
                # Nor is a KILL that takes the command and its shell before the limit is reached
                # (out of memory, most likely): the same death as the limit's KILL, at another time.
                for how, env, clock, why in (("render-sleep", limit, None, longer), ("render-graceful", limit, None, longer),
                                             ("render-stubborn", limit, "200\n", longer), ("render-stubborn", limit, None, killed),
                                             ("render-oom", limit, None, killed), ("render-exit", {}, None, "page 1 of 40 (status 124)")):
                    with self.subTest(how=how, clock=clock):
                        self.set(e, how, "124\n")
                        if clock:
                            self.set(e, "render-clock", clock)
                        t0 = time.time()
                        try:
                            r = e.sh(e.scripts + "/auto-team.sh", "land", cwd=e.repo + "-keeper", check=False, **env)
                            self.assertLess(time.time() - t0, 30)
                            self.assertEqual(r.returncode, 1)
                            self.assertIn(f"PAGE CHECK COULD NOT RUN: {why}. Held back: c1-001.", r.stdout)
                            self.assertNotIn("FAILED:", r.stdout)
                            self.assertEqual(self.tip(e), before)
                            self.assertEqual(self.record(e)[2], why)
                            self.assertEqual(list(self.queued(e)), ["c1-001"])
                            e.until(lambda: not left(), 5, "the command to be gone when the landing has ended")
                            self.assertEqual([f for f in os.listdir(e.repo + "/.git/auto-team") if f.startswith("render-status")], [])
                        finally:  # the next case is of its own setting, whatever this one did
                            for f in (how, "render-clock", "clock-ahead", "app/.git/auto-team/render-failed"):
                                if os.path.exists(os.path.join(e.home, f)):
                                    self.set(e, f, None)
            finally:
                for pid in left():
                    os.kill(int(pid), signal.SIGKILL)

    def test_pictures_are_kept_only_for_a_finding(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.set(e, "render-shot")
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.assertIn("LANDED: c1-001", self.land(e).stdout)
            self.assertEqual(self.shots(e), [])
            self.queue(e, "c1-002", {"site/b.html": "b\n"})
            self.set(e, "render-exit", "1\n")
            r = self.land(e)
            self.assertRegex(r.stdout, r"(?m)^FAILED: c1-002 ")
            kept, = self.shots(e)
            self.assertRegex(kept, r"^\d+-c1-002$")
            d = os.path.join(e.repo, ".git/auto-team/shots", kept)
            self.assertEqual(os.listdir(d), ["page.png"])
            self.assertRegex(r.stdout, rf"(?m)^FAILED: c1-002 .*its pictures: {re.escape(d)}\)")  # the failure says where they are

    def test_what_the_command_leaves_behind_does_not_land(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            k = e.repo + "-keeper"
            with open(k + "/notes.txt", "w") as f:  # the gatekeeper's own, there before the landing
                f.write("mine\n")
            self.set(e, "render-leaves")
            self.queue(e, "c1-001", {"site/a.html": "a\n", ".gitignore": "dist/\n"})
            tree = self.git(e, "rev-parse", "review/c1-001^{tree}")
            r = self.land(e)
            self.assertIn("LANDED: c1-001", r.stdout)
            (_, commit, _, _), = self.calls(e)
            self.assertEqual(self.git(e, "rev-parse", "main^"), commit)
            self.assertEqual(self.git(e, "rev-parse", commit + "^{tree}"), tree)  # the merge, and nothing else
            self.assertEqual(self.git(e, "diff", "--name-only", commit, "main"), BACKLOG)
            self.assertFalse(self.on_main(e, "site/built.txt"))
            self.assertEqual(self.git(e, "show", "main:site/a.html"), "a")
            # The checkout: nothing changed or new of the command's, what git ignores (a build) kept,
            # and what was there before kept.
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "?? notes.txt")
            self.assertFalse(os.path.exists(k + "/site/out"))
            self.assertEqual(e.read(k, "dist/cache.txt"), "cache\n")
            self.assertEqual(e.read(k, "notes.txt"), "mine\n")
            # After a finding too, and the next landing is not refused.
            self.queue(e, "c1-002", {"site/b.html": "b\n"})
            self.set(e, "render-exit", "1\n")
            r = self.land(e)
            self.assertRegex(r.stdout, r"(?m)^FAILED: c1-002 ")
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "?? notes.txt")
            self.assertEqual(self.git(e, "rev-parse", "HEAD", cwd=k), self.tip(e))
            self.set(e, "render-exit", "0\n")
            r = self.land(e)
            self.assertNotIn("commit or stash", r.stderr)
            self.assertIn("LANDED: c1-002", r.stdout)
            self.assertFalse(self.on_main(e, "site/built.txt"))
            self.assertEqual(self.git(e, "show", "main:site/b.html"), "b")
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "?? notes.txt")

    def test_land_batch_is_checked(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            T = e.scripts + "/auto-team.sh"
            with open(e.repo + "/notes.md", "w") as f:
                f.write("n\n")
            e.sh("git", "add", "notes.md")
            e.sh("git", "commit", "-qm", "a batch the check is not for")  # the integrator's checkout is on team/batch
            e.sh(T, "land-batch", cwd=e.repo)
            self.assertEqual(self.tip(e), self.git(e, "rev-parse", "team/batch"))
            self.assertEqual(self.calls(e), [])
            os.makedirs(e.repo + "/site")
            with open(e.repo + "/site/a.html", "w") as f:
                f.write("a\n")
            e.sh("git", "add", "site/a.html")
            e.sh("git", "commit", "-qm", "the batch")
            before, batch = self.tip(e), self.git(e, "rev-parse", "team/batch")
            self.set(e, "render-exit", "1\n")
            self.set(e, "render-says", FINDING + "\n")
            self.set(e, "render-shot")
            self.set(e, "render-leaves")
            r = e.sh(T, "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.tip(e), before)
            self.assertIn(FINDING, r.stdout + r.stderr)
            self.assertIn('T reject <item> "<the finding>"', r.stderr)
            (where, commit, _, _), = self.calls(e)
            self.assertEqual((where, commit), (e.repo, batch))
            self.assertEqual(len(self.shots(e)), 1)
            self.assertEqual(self.record(e), [])
            # The checkout is the integrator's own: what the command changed in it is named, with the
            # way to undo it, which the next T land-batch needs.
            self.assertIn("changed tracked files in this checkout: undo that first (git checkout HEAD -- site/a.html)", r.stderr)
            self.assertIn("commit your changes first", e.sh(T, "land-batch", cwd=e.repo, check=False).stderr)
            self.set(e, "render-leaves", None)
            e.sh("git", "checkout", "HEAD", "--", "site/a.html")
            # A commit the command makes there is on the batch: it is named too, with the way out.
            self.set(e, "render-commits")
            r = e.sh(T, "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.tip(e), before)
            self.assertNotEqual(self.git(e, "rev-parse", "team/batch"), batch)
            way = f"git reset -q {batch[:12]} && git checkout HEAD -- ."
            self.assertIn(f"The page check made 1 commit(s) on team/batch: take that out first ({way}, at the top of this checkout", r.stderr)
            self.set(e, "render-commits", None)
            e.sh("bash", "-c", way)
            self.assertEqual(self.git(e, "rev-parse", "team/batch"), batch)
            self.assertEqual(self.git(e, "status", "--porcelain", "--untracked-files=no"), "")
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", "no browser was found: install one\n")
            r = e.sh(T, "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.tip(e), before)
            self.assertIn("the page check could not run (no browser was found: install one (status 3)); main is not moved", r.stderr)
            self.assertNotIn("changed tracked files", r.stderr)
            self.assertEqual(self.record(e)[2:], ["no browser was found: install one (status 3)", "batch"])
            self.set(e, "render-exit", "0\n")
            r = e.sh(T, "land-batch", cwd=e.repo)
            self.assertEqual(self.tip(e), batch)
            self.assertEqual(len(self.calls(e)), 3 + 1)
            self.assertNotIn("The page check", r.stdout + r.stderr)
            self.assertEqual(self.record(e), [])
            self.assertEqual(len(self.shots(e)), 2)  # the two findings'; none for the runs that passed or could not run

    def test_what_land_batch_says_to_undo_is_safe_to_run_and_keeps_what_is_not_tracked(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            T, odd = e.scripts + "/auto-team.sh", 'site/$(touch pwned) `touch pwned` "b".html'
            with open(e.repo + "/notes.txt", "w") as f:  # the integrator's own, never committed
                f.write("mine\n")

            def batch(name):
                """A new commit on the batch that the check is for, landed; what T land-batch said after 'main is now'."""
                e.sh("git", "switch", "-q", "team/batch")
                self.commit(e, e.repo, {name: "a page\n"}, name)
                head = self.git(e, "rev-parse", "HEAD")
                r = e.sh(T, "land-batch", cwd=e.repo)
                self.assertEqual(self.tip(e), head)
                return head, r.stdout.split("T fresh.", 1)[1].strip()

            def way(said, before, after):
                return said.split(before, 1)[1].split(after, 1)[0]

            def clean(head):
                self.assertEqual(self.git(e, "symbolic-ref", "--short", "HEAD"), "team/batch")
                self.assertEqual(self.git(e, "rev-parse", "HEAD"), head)
                self.assertEqual(self.git(e, "status", "--porcelain", "--untracked-files=no"), "")
                self.assertEqual(e.read(e.repo, "notes.txt"), "mine\n")
                self.assertFalse(os.path.exists(e.repo + "/pwned"))
            # A file it changed, named so that an unquoted name would run a command.
            self.set(e, "render-leaves")
            head, said = batch(odd)
            command = way(said, "undo that first (", "), or T land-batch is refused")
            self.assertTrue(command.startswith("git checkout HEAD -- site/"), said)
            e.sh("bash", "-c", command)
            self.assertEqual(e.read(e.repo, odd), "a page\n")
            clean(head)
            self.set(e, "render-leaves", None)
            # A commit of everything it found, the integrator's notes among it: they are not deleted.
            self.set(e, "render-commits", "all\n")
            head, said = batch("site/c.html")
            self.assertIn("notes.txt", self.git(e, "show", "--name-only", "--format=", "team/batch"))
            self.assertTrue(said.startswith("The page check made 1 commit(s) on team/batch: take that out first (git reset -q "), said)
            e.sh("bash", "-c", way(said, "take that out first (", ", at the top of this checkout"))
            clean(head)
            # The checkout left on another branch, with that commit on the batch or without one.
            self.set(e, "render-switches")
            head, said = batch("site/d.html")
            self.assertEqual(said, "The page check left this checkout on check-branch: go back first (git switch team/batch), then take out "
                                   f"the 1 commit(s) it made on team/batch (git reset -q {head[:12]} && git checkout HEAD -- ., at the top of "
                                   "this checkout), or T land-batch lands from check-branch next time.")
            e.sh("bash", "-c", "git switch -q team/batch && " + way(said, "made on team/batch (", ", at the top of this checkout"))
            clean(head)
            self.set(e, "render-commits", None)
            head, said = batch("site/e.html")
            self.assertEqual(said, "The page check left this checkout on check-branch: go back first (git switch team/batch), "
                                   "or T land-batch lands from check-branch next time.")
            e.sh("git", "switch", "-q", "team/batch")
            clean(head)
            # On another branch and with changed tracked files: both are said, in the order they are undone.
            self.set(e, "render-leaves")
            head, said = batch("site/f.html")
            self.assertTrue(said.startswith("The page check left this checkout on check-branch and changed tracked files in it: undo that first (git checkout HEAD -- "), said)
            self.assertTrue(said.endswith("), then go back (git switch team/batch), or T land-batch lands from check-branch next time."), said)
            e.sh("bash", "-c", way(said, "undo that first (", "), then go back"))
            e.sh("git", "switch", "-q", "team/batch")
            clean(head)
            for f in ("render-leaves", "render-switches"):
                self.set(e, f, None)
            e.sh("git", "clean", "-fdq", "site", "dist")
            # The integrator's notes in a commit on another branch, or on none: going back takes them
            # out of the checkout, and the message says where they are.
            for how, where, last in (("", "check-branch", "T land-batch lands from check-branch next time."), ("detached\n", "no branch", "the next T land-batch is refused.")):
                self.set(e, "render-moves", how)
                head, said = batch(f"site/{where}.html")
                self.assertTrue(said.startswith(f"The page check left this checkout on {where}: go back first (git switch team/batch), or {last} "), said)
                if how:
                    self.assertIn("not on a branch", e.sh(T, "land-batch", cwd=e.repo, check=False).stderr)
                e.sh("git", "switch", "-q", "team/batch")
                self.assertFalse(os.path.exists(e.repo + "/notes.txt"))
                self.assertIn("and going back takes them out of this checkout: notes.txt.", said)
                e.sh("bash", "-c", way(said, "Get them back after that (", ")."))
                clean(head)
                self.assertEqual(self.git(e, "status", "--porcelain"), "?? notes.txt")
            # More of them than the message names: one command still gets every one back.
            os.makedirs(e.repo + "/my notes")
            for i in range(9):
                with open(f"{e.repo}/my notes/{i}.txt", "w") as f:
                    f.write(f"{i}\n")
            head, said = batch("site/g.html")
            self.assertIn("takes them out of this checkout: my notes/0.txt, my notes/1.txt, my notes/2.txt, my notes/3.txt, my notes/4.txt and 5 more. ", said)
            e.sh("git", "switch", "-q", "team/batch")
            self.assertFalse(os.path.exists(e.repo + "/my notes"))
            e.sh("bash", "-c", way(said, "Get them back after that (", ")."))
            clean(head)
            self.assertEqual([e.read(e.repo, f"my notes/{i}.txt") for i in range(9)], [f"{i}\n" for i in range(9)])

    def test_a_finding_past_the_batch_cap_offers_only_the_revert(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.build(e, "c1-001", {"site/a.html": "a\n"})
            e.sh("git", "merge", "-q", "--no-ff", "--no-edit", "team/c1-001", GIT_COMMITTER_DATE="2020-01-01T00:00:00+00:00")
            self.set(e, "render-exit", "1\n")
            r = e.sh(e.scripts + "/auto-team.sh", "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("fix it on the batch", r.stderr)
            self.assertIn('The batch is past its 60-minute cap and takes no commit but a revert: reject the item at fault (T reject <item> "<the finding>") '
                          "and take it out of the batch (git revert -m 1 <its merge>; a commit of your own: git revert <commit>), then T land-batch again.", r.stderr)

    def test_render_paths_lines_add_up(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, GATED + '@render bash "$HOME/render.sh"\n@render-paths packages/shared/\n@render-paths site/ docs/pages/\n')
            self.assertIn("page check (when the change touches packages/shared/ site/ docs/pages/)", e.read(e.home, ".omp/auto-team/app/keeper.md"))
            self.set(e, "render-exit", "3\n")
            self.queue(e, "c1-001", {"packages/shared/a.css": "a\n"})  # a path of the first line
            self.queue(e, "c1-002", {"docs/x.md": "x\n"}, "coder2")
            r = self.land(e)
            self.assertIn("Held back: c1-001.", r.stdout)
            self.assertIn("LANDED: c1-002", r.stdout)
            self.assertEqual(len(self.calls(e)), 1)
            # The status says the same of the paths as the landing does.
            self.assertIn("nothing that touches packages/shared/ site/ docs/pages/ lands", e.team("status", e.repo).stdout)
            self.set(e, "render-exit", "0\n")
            self.queue(e, "c1-003", {"site/a.html": "a\n"}, "coder2")  # and one of the second
            r = self.land(e)
            self.assertIn("LANDED: c1-001 c1-003", r.stdout)
            self.assertEqual(len(self.calls(e)), 2)

    def test_the_handover_archives_the_pictures_and_keeps_three(self):
        # The planner fails, so each pilot archives the cycle, plans, and then waits: one handover each.
        with test_handoff.Env(AUTO_TEAM_AUTOPLAN="1", AUTO_TEAM_PILOT_POLL="0.5", FAKE_OMP_PLAN="false") as e:
            pilots = test_handoff.PlannedCycle()
            pilots.finished_team(e, "")
            there, log = e.repo + "/.git/auto-team", e.home + "/.omp/auto-team/app/pilot.log"

            def handover(n):
                """The pilot's <n>th handover: the archives there are, the newest last."""
                with open(e.home + "/.omp/auto-team/app/started", "w") as f:
                    f.write("0")
                p = pilots.pilot(e)
                e.until(lambda: e.read(log).count("planning failed") == n, 120, f"handover {n}")
                test_handoff.end(p)
                return sorted(os.listdir(there + "/archive"))
            # A team that never had a page check: no pictures, nothing made for them and nothing said.
            first, = handover(1)
            self.assertNotIn("shots", os.listdir(f"{there}/archive/{first}"))
            self.assertIn("claims", os.listdir(f"{there}/archive/{first}"))
            self.assertNotIn("shots", e.read(log))
            for n in range(2, 6):
                os.makedirs(f"{there}/shots/{n}-c1-001")
                with open(f"{there}/shots/{n}-c1-001/page.png", "w") as f:
                    f.write(f"picture {n}\n")
                archives = handover(n)
                self.assertEqual(len(archives), n)
                self.assertFalse(os.path.exists(there + "/shots"))
                self.assertEqual(e.read(there, "archive", archives[-1], f"shots/{n}-c1-001/page.png"), f"picture {n}\n")
            # The three newest have theirs; of the others only the pictures are gone.
            with_pictures = lambda: [a for a in archives if os.path.exists(f"{there}/archive/{a}/shots")]
            self.assertEqual(with_pictures(), archives[-3:])
            for a in archives:
                self.assertIn("claims", os.listdir(f"{there}/archive/{a}"))
            # A handover that is made again, because planning failed, has no pictures: it pushes none out.
            kept = with_pictures()
            for n in (6, 7):
                archives = handover(n)
            self.assertEqual(with_pictures(), kept)
            # Pictures that cannot be deleted (a command that ran as root made them) end nothing.
            stuck = f"{there}/archive/{kept[0]}/shots"
            os.chmod(f"{stuck}/3-c1-001", 0o555)
            try:
                os.makedirs(f"{there}/shots/8-c1-001")
                archives = handover(8)
                self.assertRegex(e.read(log), rf"(?m)^\[[^]]+\] could not delete .*{re.escape(stuck)}")
                self.assertEqual(with_pictures(), kept + archives[-1:])
            finally:
                os.chmod(f"{stuck}/3-c1-001", 0o755)
            e.team("stop", e.repo)

    def test_land_commit_is_checked_unless_told_not_to(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.work(e, "op/notes", "notes.md", "n\n")
            e.team("land-commit", e.repo, "op/notes")  # the check is not for it
            self.assertEqual(self.git(e, "show", "main:notes.md"), "n")
            self.assertEqual(self.calls(e), [])
            self.work(e, "op/fix", "site/fix.html", "fixed\n")
            before, held = self.tip(e), self.git(e, "worktree", "list", "--porcelain")
            self.set(e, "render-exit", "1\n")
            self.set(e, "render-says", FINDING + "\n")
            r = e.team("land-commit", e.repo, "op/fix", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn(FINDING, r.stdout)
            self.assertRegex(r.stdout, r"(?m)^FAILED: the page check found problems with op/fix")
            self.assertEqual(self.tip(e), before)
            (where, commit, shots, at), = self.calls(e)
            self.assertTrue(where.startswith(e.repo + "-land."), where)  # the temporary checkout, after the gate
            self.assertFalse(os.path.exists(where))
            self.assertEqual(self.git(e, "rev-parse", commit + "^2"), self.git(e, "rev-parse", "op/fix"))
            self.assertTrue(shots.startswith(e.repo + "/.git/auto-team/shots/"), shots)
            self.assertLess(int(e.read(e.home, "gate-calls").split()[-1]), int(at))
            self.set(e, "render-exit", "3\n")
            self.set(e, "render-says", "no browser was found: install one\n")
            r = e.team("land-commit", e.repo, "op/fix", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stdout, r"(?m)^FAILED: the page check could not run \(no browser was found: install one \(status 3\)\)")
            self.assertEqual(self.tip(e), before)
            self.assertEqual(self.git(e, "worktree", "list", "--porcelain"), held)
            e.team("land-commit", e.repo, "--no-gate", "op/fix")
            self.assertEqual(self.git(e, "show", "main:site/fix.html"), "fixed")
            self.assertEqual(len(self.calls(e)), 2)

    def test_no_render_line_is_as_before(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, GATED)
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.queue(e, "c1-002", {"site/b.html": "b\n"}, "coder2")
            r = self.land(e)
            self.assertEqual(r.returncode, 0)
            self.assertIn("LANDED: c1-001 c1-002", r.stdout)
            self.assertNotIn("page check", r.stdout + r.stderr)
            self.assertEqual(len(e.read(e.home, "gate-calls").splitlines()), 1)
            self.assertEqual(self.calls(e), [])
            self.assertFalse(os.path.exists(e.repo + "/.git/auto-team/shots"))
            self.assertEqual(self.record(e), [])
            for a in ("tester", "coder1", "keeper"):
                goal = e.read(e.home, ".omp/auto-team/app", f"{a}.md")
                self.assertIn("# ROLE:", goal)
                self.assertNotIn("page check", goal.lower())
                self.assertNotIn("@render", goal)
            self.work(e, "op/fix", "site/fix.html", "fixed\n")
            e.team("land-commit", e.repo, "op/fix")
            with open(e.repo + "/site.txt", "w") as f:
                f.write("batch\n")
            e.sh("git", "add", "site.txt")
            e.sh("git", "commit", "-qm", "the batch")
            e.sh(e.scripts + "/auto-team.sh", "land-batch", cwd=e.repo)
            self.assertEqual(self.tip(e), self.git(e, "rev-parse", "team/batch"))
            self.assertEqual(self.calls(e), [])
            self.assertFalse(os.path.exists(e.repo + "/.git/auto-team/shots"))
            self.assertNotIn("page check", e.team("status", e.repo).stdout)

    def test_what_failed_is_named(self):
        # Three items that each fail: the first is found and named, the other two fail again without it.
        gate = ROSTER.replace("@fast-gate true", "@fast-gate false") + "@gate-retries 0\n"
        for roster, what in ((gate, "gate"), (RENDER, "page check")):
            with self.subTest(what=what), Env(FAKE_OMP_IDLE="1") as e:
                self.start(e, roster)
                self.set(e, "render-exit", "1\n")
                for n, who in ((1, "coder1"), (2, "coder2"), (3, "coder1")):
                    self.queue(e, f"c1-00{n}", {f"site/{n}.html": "x\n"}, who)
                r = self.land(e)
                self.assertEqual(r.returncode, 1)
                failed, rest = [l for l in r.stdout.splitlines() if l.startswith(("FAILED:", "not landed"))]
                if what == "gate":  # without @render the two lines read as they always did
                    log = re.search(r"\(full log: (\S+)\)", failed).group(1)
                    self.assertEqual(failed, f"FAILED: c1-001 fails the fast gate alone (full log: {log}). If c1-001 is at fault: "
                                             'T reject c1-001 "<the failing test and output>"; if main or a flake is (the failure has '
                                             "nothing to do with c1-001): rerun T land, and if it persists T tell lead the evidence.")
                    self.assertEqual(rest, "not landed (still queued): c1-002 c1-003. They failed the gate again without c1-001, "
                                           "which points at main or a flake: compare the two logs before you reject anything.")
                else:
                    self.assertTrue(failed.startswith("FAILED: c1-001 fails the page check alone (full log: "), failed)
                    self.assertTrue(rest.startswith("not landed (still queued): c1-002 c1-003. They failed the page check again without c1-001: "), rest)
                    self.assertNotIn("gate", rest)


class Protect(Case):
    """@protect: paths that only the operator changes. main has two pictures under one."""

    def start(self, e, roster=PROTECT, more=None):
        e.git_repo(ITEMS)
        e.write("h/render.sh", SCRIPT)
        self.commit(e, e.repo, {APPROVED + "home.png": "home\n", APPROVED + "about.png": "about\n", **(more or {})}, "the approved pictures")
        e.sh("git", "branch", "-f", "main", "team/batch")
        e.team("start", e.repo, "Build it", "@" + e.write("roster", roster))

    def submit(self, e, item, who="coder1", **kw):
        return e.sh(e.scripts + "/auto-team.sh", "submit", item, "n", cwd=f"{e.repo}-{who}", check=False, **kw)

    def refusal(self, item, files, undo):
        """What T submit says of a branch it refuses."""
        return (f"auto-team: team/{item} changes files the team may not change: {files}. Take them out ({undo}, then commit) "
                "and submit again. If the item cannot be done without them, T tell lead what is needed: the operator changes those files.\n")

    def reject_line(self, item, files, more=""):
        """What T land prints for an item it leaves out; <more> is what follows the names it gives."""
        return (f"PROTECTED: {item} changes {files}{more}: T reject {item} "
                f"'it changes {files}, which only the operator may change; take them out'")

    def test_submit_refuses_a_protected_file_and_names_it(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            w = self.build(e, "c1-001", {"src/a.txt": "a\n", APPROVED + "home.png": "redrawn\n"})
            refusal = self.refusal("c1-001", APPROVED + "home.png", "git checkout main -- <file>")
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, refusal))
            # From a directory of the checkout too: the roster's paths are the repository's.
            r = e.sh(e.scripts + "/auto-team.sh", "submit", "c1-001", "n", cwd=w + "/src", check=False)
            self.assertEqual((r.returncode, r.stderr), (1, refusal))
            self.assertEqual(self.queued(e), {})
            # The way out it names.
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png", cwd=w)
            e.sh("git", "commit", "-qm", "the picture as it was", cwd=w)
            r = self.submit(e, "c1-001")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("submitted c1-001 on team/c1-001", r.stdout)
            self.assertEqual(list(self.queued(e)), ["c1-001"])

    def test_a_deleted_or_renamed_one_is_a_change_to_it(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            w = self.build(e, "c1-001", {"src/a.txt": "a\n", APPROVED + "home.png": None})
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", APPROVED + "home.png", "git checkout main -- <file>")))
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png", cwd=w)
            e.sh("git", "mv", APPROVED + "about.png", "docs/design/about.png", cwd=w)
            e.sh("git", "commit", "-qm", "one back, one moved away", cwd=w)
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", APPROVED + "about.png", "git checkout main -- <file>")))
            self.assertEqual(self.queued(e), {})
            e.sh("git", "checkout", "main", "--", APPROVED + "about.png", cwd=w)
            e.sh("git", "commit", "-qm", "the other back", cwd=w)
            self.assertEqual(self.submit(e, "c1-001").returncode, 0)
            # Its mode alone is a change too, and the same command puts it back.
            os.chmod(os.path.join(w, APPROVED + "home.png"), 0o755)
            e.sh("git", "commit", "-qam", "a picture to run", cwd=w)
            self.assertEqual(self.git(e, "diff", "--numstat", "main", "HEAD", "--", APPROVED, cwd=w), f"0\t0\t{APPROVED}home.png")
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", APPROVED + "home.png", "git checkout main -- <file>")))
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png", cwd=w)
            e.sh("git", "commit", "-qm", "as it was", cwd=w)
            self.assertEqual(self.submit(e, "c1-001").returncode, 0)

    def test_one_the_branch_adds_is_taken_out_with_git_rm(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            w = self.build(e, "c1-001", {"src/a.txt": "a\n", APPROVED + "new.png": "new\n"})
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", APPROVED + "new.png", "git rm <file>")))
            e.sh("git", "rm", "-q", APPROVED + "new.png", cwd=w)
            e.sh("git", "commit", "-qm", "without the new picture", cwd=w)
            self.assertEqual(self.submit(e, "c1-001").returncode, 0)
            # Both kinds at once, and more of them than a message names: which command is for which.
            new = [f"{APPROVED}n{i}.png" for i in range(1, 7)]
            self.commit(e, w, {APPROVED + "home.png": "redrawn\n", APPROVED + "about.png": None, **{n: "new\n" for n in new}}, "eight of them")
            r = self.submit(e, "c1-001")
            # With more than five, the command that lists them all: every one, and the added ones.
            listed = "git diff --name-only --no-renames{} main...HEAD -- " + APPROVED
            named = ", ".join([APPROVED + "about.png", APPROVED + "home.png"] + new[:3]) + f" and 3 more ({listed.format('')}, at the top of the checkout, lists them all)"
            undo = ("git checkout main -- <file>; git rm <file> for those main does not have: "
                    f"{', '.join(new[:5])} and 1 more ({listed.format(' --diff-filter=A')}, at the top of the checkout, lists them all)")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", named, undo).replace(", then commit", "; then commit")))
            every = [APPROVED + "about.png", APPROVED + "home.png"] + new
            self.assertEqual(e.sh("bash", "-c", listed.format(""), cwd=w).stdout.split(), every)
            self.assertEqual(e.sh("bash", "-c", listed.format(" --diff-filter=A"), cwd=w).stdout.split(), new)
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png", APPROVED + "about.png", cwd=w)
            e.sh("git", "rm", "-q", "--", *new, cwd=w)
            e.sh("git", "commit", "-qm", "all eight out", cwd=w)
            self.assertEqual(self.submit(e, "c1-001").returncode, 0)

    def test_a_reviewers_commit_cannot_bring_one_in(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            T, k = e.scripts + "/auto-team.sh", e.repo + "-keeper"
            # T reviewed refuses the reviewer's own commit, and leaves the entry and the review as they were.
            w = self.build(e, "c1-001", {"src/a.txt": "a\n"})
            e.sh(T, "submit", "c1-001", "n", cwd=w)
            e.sh(T, "review", cwd=k)
            e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=k)
            self.commit(e, k, {APPROVED + "home.png": "redrawn in the review\n"}, "review: the picture")
            entry = self.queued(e)["c1-001"]
            r = e.sh(T, "reviewed", "c1-001", "ok", cwd=k + "/src", check=False)
            self.assertEqual((r.returncode, r.stderr), (1, (
                f"auto-team: review/c1-001 changes files the team may not change: {APPROVED}home.png. If a commit of yours brought "
                "them in, take them out (git checkout main -- <file>, then commit) and run T reviewed again. If the item's own work "
                f"did, or it cannot be done without them: T reject c1-001 'it changes {APPROVED}home.png, which only the operator "
                "may change; take them out'\n")))
            self.assertEqual(self.queued(e)["c1-001"], entry)
            self.assertNotIn("reviewed-by:", entry)
            self.assertEqual(e.read(e.repo, ".git/auto-team/reviewing/c1-001/owner"), "keeper\n")
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png", cwd=k)
            e.sh("git", "commit", "-qm", "the picture as it was", cwd=k)
            e.sh(T, "reviewed", "c1-001", "ok", cwd=k)
            self.assertIn("reviewed-by: keeper", self.queued(e)["c1-001"])
            # A commit made on the review branch after that is found where the branch is merged.
            self.commit(e, k, {APPROVED + "home.png": "redrawn after the review\n"}, "review: the picture again")
            self.queue(e, "c1-002", {"src/b.txt": "b\n"}, "coder2")
            self.assertEqual(self.git(e, "diff", "--name-only", "main", "team/c1-001"), "src/a.txt")  # as it was submitted
            self.assertIn("branch: review/c1-001", self.queued(e)["c1-001"])  # what T land merges
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            line = self.reject_line("c1-001", APPROVED + "home.png")
            self.assertIn(line, r.stdout.splitlines())
            self.assertIn("LANDED: c1-002", r.stdout)
            self.assertNotIn("FAILED:", r.stdout)
            self.assertNotIn("CONFLICT:", r.stdout)
            self.assertTrue(self.on_main(e, "src/b.txt"))
            self.assertFalse(self.on_main(e, "src/a.txt"))
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "home")
            self.assertEqual(len(e.read(e.home, "gate-calls").splitlines()), 1)  # it was in no group the gate ran on
            self.assertEqual(list(self.queued(e)), ["c1-001"])
            self.assertIn("reviewed-by: keeper", self.queued(e)["c1-001"])
            self.assertFalse(os.path.exists(e.repo + "/.git/auto-team/rejects/c1-001"))
            # Alone it is left out too, and nothing is merged or gated for it.
            before = self.tip(e)
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            self.assertIn(line, r.stdout.splitlines())
            self.assertNotIn("LANDED:", r.stdout)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(len(e.read(e.home, "gate-calls").splitlines()), 1)
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "")
            # The command it prints sends the item back to its author with the reason.
            self.run_printed(e, line.split(": ", 2)[2], k)
            self.assertEqual(self.queued(e), {})
            self.assertIn(f"it changes {APPROVED}home.png, which only the operator may change", e.read(e.repo, ".git/auto-team/inbox-coder1.md"))

    def test_a_merge_that_follows_a_rename_cannot_bring_one_in(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            # A draft large enough for git to know it again under another name.
            draft, lines = "docs/design/drafts/shop.png", [f"row {i} of the shop's picture\n" for i in range(40)]
            self.start(e, more={draft: "".join(lines)})
            # The item edits the draft, which it may; it is reviewed; then the operator approves the
            # draft as it is on main, by moving it.
            self.queue(e, "c1-001", {draft: "".join(lines[:20] + ["a row of the item's own\n"] + lines[20:]), "src/a.txt": "a\n"})
            self.queue(e, "c1-002", {"src/b.txt": "b\n"}, "coder2")
            clone = os.path.join(e.tmp, "operator")
            e.sh("git", "clone", "-q", e.repo, clone)
            e.sh("git", "switch", "-q", "-c", "op/approve", "origin/main", cwd=clone)
            e.sh("git", "mv", draft, APPROVED + "shop.png", cwd=clone)
            e.sh("git", "commit", "-qm", "operator: the shop's picture is approved", cwd=clone)
            e.sh("git", "fetch", "-q", clone, "op/approve:op/approve")
            e.team("land-commit", e.repo, "op/approve")
            approved = self.git(e, "rev-parse", f"main:{APPROVED}shop.png")
            self.assertEqual(self.git(e, "diff", "--name-only", "main...review/c1-001", "--", APPROVED), "")  # the branch names no such file
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            self.assertIn(self.reject_line("c1-001", APPROVED + "shop.png"), r.stdout.splitlines())
            self.assertIn("LANDED: c1-002", r.stdout)
            self.assertNotIn("FAILED:", r.stdout)
            self.assertNotIn("CONFLICT:", r.stdout)
            self.assertEqual(self.git(e, "rev-parse", f"main:{APPROVED}shop.png"), approved)
            self.assertFalse(self.on_main(e, "src/a.txt"))
            self.assertTrue(self.on_main(e, "src/b.txt"))
            self.assertEqual(list(self.queued(e)), ["c1-001"])
            k = e.repo + "-keeper"
            self.assertEqual(self.git(e, "rev-parse", "HEAD", cwd=k), self.tip(e))
            self.assertEqual(self.git(e, "status", "--porcelain", cwd=k), "")

    def test_an_item_protected_only_by_another_ones_change_is_tried_alone(self):
        draft, lines = "docs/design/drafts/shop.png", [f"row {i} of the shop's picture\n" for i in range(40)]
        # The operator copied the draft to an approved picture. c1-001 deletes the draft and c1-002,
        # made before the copy, edits it: merged after c1-001, git carries that edit into the copy.
        for gate, landed, protected in ((f"test -e {draft}", "c1-002", []), ("true", "c1-001", ["c1-002"])):
            with self.subTest(gate=gate), Env(FAKE_OMP_IDLE="1") as e:
                self.start(e, ROSTER.replace("@fast-gate true", f"@fast-gate {gate}") + f"@gate-retries 0\n@protect {APPROVED}\n", more={draft: "".join(lines)})
                self.queue(e, "c1-001", {draft: None, "src/a.txt": "a\n"})
                self.queue(e, "c1-002", {draft: "".join(lines[:20] + ["a row of the item's own\n"] + lines[20:]), "src/b.txt": "b\n"}, "coder2")
                self.work(e, "op/approve", APPROVED + "shop.png", "".join(lines))
                e.team("land-commit", e.repo, "op/approve")
                r = self.land(e)
                self.assertEqual(r.returncode, 1)
                self.assertIn("c1-002 changes a file the team may not change", r.stdout)
                self.assertIn(f"LANDED: {landed}", r.stdout)
                self.assertEqual([l.split()[1] for l in r.stdout.splitlines() if l.startswith("PROTECTED: ")], protected)
                # Where c1-001 fails the gate it is named, and c1-002 lands: alone, its edit stays in the draft.
                self.assertEqual("FAILED: c1-001 " in r.stdout, landed == "c1-002")
                self.assertEqual(self.on_main(e, "src/a.txt"), landed == "c1-001")
                self.assertEqual(self.on_main(e, "src/b.txt"), landed == "c1-002")
                self.assertEqual(self.git(e, "show", f"main:{APPROVED}shop.png"), "".join(lines).strip())

    def test_a_commit_made_while_the_gate_runs_is_checked_too(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            # The gate's first run fails, and while it runs review/c1-002 gains a commit: the group
            # is narrowed down, and the branch is merged again as it is by then.
            gate = 'if [[ -e $HOME/late ]]; then git branch -f review/c1-002 "$(cat "$HOME/late")"; rm "$HOME/late"; exit 1; fi'
            self.start(e, ROSTER.replace("@fast-gate true", "@fast-gate " + gate) + f"@gate-retries 0\n@protect {APPROVED}\n")
            k = e.repo + "-keeper"
            self.queue(e, "c1-001", {"src/a.txt": "a\n"})
            self.queue(e, "c1-002", {"src/b.txt": "b\n"}, "coder2")
            e.sh("git", "switch", "-q", "-c", "late", "review/c1-002", cwd=k)
            self.commit(e, k, {APPROVED + "home.png": "redrawn while the gate ran\n"}, "review: one more thing")
            e.sh("git", "switch", "-q", "--detach", cwd=k)
            with open(e.home + "/late", "w") as f:
                f.write(self.git(e, "rev-parse", "late"))
            r = self.land(e)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.git(e, "rev-parse", "review/c1-002"), self.git(e, "rev-parse", "late"))
            self.assertIn(self.reject_line("c1-002", APPROVED + "home.png"), r.stdout.splitlines())
            self.assertIn("LANDED: c1-001", r.stdout)
            self.assertNotIn("FAILED:", r.stdout)
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "home")
            self.assertFalse(self.on_main(e, "src/b.txt"))
            self.assertEqual(list(self.queued(e)), ["c1-002"])

    def test_names_are_printed_as_they_are_and_what_is_printed_is_safe_to_run(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, GATED + "@protect ops/\n")
            k = e.repo + "-keeper"
            names = ["ops/$(touch pwned) x.txt", "ops/`touch pwned`.sh", 'ops/a "b" \'c\'.txt', "ops/größe.sh"]
            w = self.build(e, "c1-001", {"src/a.txt": "a\n", **{n: "x\n" for n in names}})
            r = self.submit(e, "c1-001")
            self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", ", ".join(sorted(names, key=str.encode)), "git rm <file>")))
            e.sh("git", "rm", "-q", "--", *names, cwd=w)
            e.sh("git", "commit", "-qm", "without them", cwd=w)
            # Through the review branch, after the review, so that T land has them to name.
            e.sh(e.scripts + "/auto-team.sh", "submit", "c1-001", "n", cwd=w)
            e.sh(e.scripts + "/auto-team.sh", "review", cwd=k)
            e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=k)
            e.sh(e.scripts + "/auto-team.sh", "reviewed", "c1-001", "ok", cwd=k)
            self.commit(e, k, {n: "x\n" for n in names}, "review: four files")
            r = self.land(e)
            line, = [l for l in r.stdout.splitlines() if l.startswith("PROTECTED: ")]
            files = ", ".join(sorted(names, key=str.encode))
            self.assertTrue(line.startswith(f"PROTECTED: c1-001 changes {files}: T reject c1-001 '"), line)
            self.run_printed(e, line.split(": ", 2)[2], k)
            self.assertEqual(self.queued(e), {})
            self.assertIn(f"## c1-001 rejected\nit changes {files}, which only the operator may change; take them out\n",
                          e.read(e.repo, ".git/auto-team/inbox-coder1.md"))
            for d in (k, w, e.repo, e.home):
                self.assertFalse(os.path.exists(d + "/pwned"), d)
            # T reviewed prints the same command.
            e.sh(e.scripts + "/auto-team.sh", "submit", "c1-001", "n", cwd=w)
            e.sh(e.scripts + "/auto-team.sh", "review", cwd=k)
            e.sh("git", "switch", "-q", "review/c1-001", cwd=k)
            r = e.sh(e.scripts + "/auto-team.sh", "reviewed", "c1-001", "ok", cwd=k, check=False)
            self.assertEqual(r.returncode, 1)
            self.run_printed(e, r.stderr.strip().split(": ")[-1], k)
            self.assertEqual(self.queued(e), {})
            self.assertEqual(e.read(e.repo, ".git/auto-team/inbox-coder1.md").count(f"it changes {files}, which only"), 2)
            for d in (k, w, e.repo, e.home):
                self.assertFalse(os.path.exists(d + "/pwned"), d)

    def test_lines_add_up(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, GATED + f"@protect {APPROVED}\n@protect ops/ Makefile\n")
            self.assertIn(f"- Never change {APPROVED} ops/ Makefile: ", e.read(e.home, ".omp/auto-team/app/coder1.md"))
            w = self.build(e, "c1-001", {"src/a.txt": "a\n"})
            for path in (APPROVED + "new.png", "ops/x.sh", "Makefile"):
                with self.subTest(path=path):
                    e.sh("git", "switch", "-q", "-C", "team/c1-001", "main", cwd=w)
                    self.commit(e, w, {path: "x\n"}, path)
                    r = self.submit(e, "c1-001")
                    self.assertEqual((r.returncode, r.stderr), (1, self.refusal("c1-001", path, "git rm <file>")))

    def test_a_batch_with_a_protected_file_is_refused(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, PROTECT + '@render bash "$HOME/render.sh"\n')
            T = e.scripts + "/auto-team.sh"
            self.commit(e, e.repo, {"src/a.txt": "a\n", APPROVED + "home.png": "redrawn\n", APPROVED + "new.png": "new\n"}, "the batch")
            before = self.tip(e)
            r = e.sh(T, "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(r.stderr, (
                f"auto-team: team/batch changes files the team may not change: {APPROVED}home.png, {APPROVED}new.png, so main is not moved. "
                f"Take them out of the batch (git checkout main -- <file>; git rm <file> for those main does not have: {APPROVED}new.png; then commit), "
                "or reject the item that brought one in (git log --oneline main..team/batch -- <file> shows its commit; T reject <item> "
                '"it changes <file>, which only the operator may change; take it out") and take that item out of the batch '
                "(git revert -m 1 <its merge>), then T land-batch again.\n"))
            self.assertEqual(self.calls(e), [])  # refused before the page check, which this roster has for every change
            # The way out it names.
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png")
            e.sh("git", "rm", "-q", APPROVED + "new.png")
            e.sh("git", "commit", "-qm", "the batch without them")
            e.sh(T, "land-batch", cwd=e.repo)
            self.assertEqual(len(self.calls(e)), 1)
            self.assertEqual(self.tip(e), self.git(e, "rev-parse", "team/batch"))
            self.assertTrue(self.on_main(e, "src/a.txt"))
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "home")
            self.assertFalse(self.on_main(e, APPROVED + "new.png"))

    def test_a_batch_past_its_cap_is_told_the_way_out_it_still_has(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            T = e.scripts + "/auto-team.sh"
            # An item with a picture, merged into the batch long ago (the line was added to the roster since).
            w = self.build(e, "c1-001", {"src/a.txt": "a\n", APPROVED + "home.png": "redrawn\n"})
            e.sh("git", "merge", "-q", "--no-ff", "--no-edit", "team/c1-001", GIT_COMMITTER_DATE="2020-01-01T00:00:00+00:00")
            merge, before = self.git(e, "rev-parse", "HEAD"), self.tip(e)
            self.assertIn("OVER the 60-minute cap", e.sh(T, "queue", cwd=e.repo).stdout)
            r = e.sh(T, "land-batch", cwd=e.repo, check=False)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(r.stderr, (
                f"auto-team: team/batch changes files the team may not change: {APPROVED}home.png, so main is not moved. "
                "The batch is past its 60-minute cap and takes no commit but a revert: "
                "reject the item that brought one in (git log --oneline main..team/batch -- <file> shows its commit; T reject <item> "
                '"it changes <file>, which only the operator may change; take it out") and take that item out of the batch '
                "(git revert -m 1 <its merge>; a commit of your own: git revert <commit>), then T land-batch again.\n"))
            # The other way out is indeed closed there, and this one open.
            e.sh("git", "checkout", "main", "--", APPROVED + "home.png")
            r = e.sh("git", "commit", "-qm", "the picture as it was", check=False)
            self.assertEqual(r.returncode, 1)
            self.assertIn("past the 60-minute cap", r.stderr)
            e.sh("git", "reset", "-q", "--hard")
            e.sh("git", "revert", "--no-edit", "-m", "1", merge)
            e.sh(T, "land-batch", cwd=e.repo)
            self.assertEqual(self.tip(e), self.git(e, "rev-parse", "team/batch"))
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "home")

    def test_the_operator_lands_a_change_to_one(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            self.queue(e, "c1-001", {"src/a.txt": "a\n"})  # reviewed on main as it was before the operator's change
            self.work(e, "op/picture", APPROVED + "home.png", "approved again\n")
            r = e.team("land-commit", e.repo, "op/picture")
            self.assertIn("landed op/picture on main", r.stdout)
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "approved again")
            # What the team built before it changes no protected file, though its branches have the
            # old picture: an item and the batch land, and the picture stays the operator's.
            r = self.land(e)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("LANDED: c1-001", r.stdout)
            self.commit(e, e.repo, {"src/b.txt": "b\n"}, "the batch")
            e.sh(e.scripts + "/auto-team.sh", "land-batch", cwd=e.repo)
            self.assertEqual(self.tip(e), self.git(e, "rev-parse", "team/batch"))
            self.assertEqual(self.git(e, "show", f"main:{APPROVED}home.png"), "approved again")
            self.assertTrue(self.on_main(e, "src/a.txt") and self.on_main(e, "src/b.txt"))

    def test_every_agent_is_told(self):
        agents, goals = ("tester", "coder1", "coder2", "keeper"), {}
        for roster in (PROTECT, GATED):
            with Env(FAKE_OMP_IDLE="1") as e:
                self.start(e, roster)
                goals[roster] = {a: e.read(e.home, ".omp/auto-team/app", f"{a}.md").replace(e.tmp, "TMP") for a in agents}
                if roster == GATED:  # nothing is refused or left out: the picture is a file like any other
                    self.queue(e, "c1-001", {APPROVED + "home.png": "redrawn\n"}, fix={APPROVED + "new.png": "new\n"})
                    r = self.land(e)
                    self.assertEqual((r.returncode, r.stderr), (0, ""))
                    self.assertIn("LANDED: c1-001", r.stdout)
                    self.commit(e, e.repo, {APPROVED + "about.png": None}, "the batch")
                    e.sh(e.scripts + "/auto-team.sh", "land-batch", cwd=e.repo)
                    self.assertEqual(self.git(e, "ls-tree", "-r", "--name-only", "main", APPROVED), f"{APPROVED}home.png\n{APPROVED}new.png")
        rule = f"- Never change {APPROVED}: `T submit` and `T reviewed` refuse a branch that does. The operator changes them."
        for a in agents:
            told, plain = goals[PROTECT][a].splitlines(), goals[GATED][a].splitlines()
            self.assertIn("# ROLE:", goals[GATED][a])
            for word in ("Never change", "PROTECTED", "protect", APPROVED):
                self.assertNotIn(word, goals[GATED][a])
            if a == "tester":
                self.assertIn(f"Never change {APPROVED}", goals[PROTECT][a])
                self.assertIn("`T land-batch` refuses a batch that does. The operator changes them:", " ".join(told))
            else:
                self.assertIn(rule, told)
            self.assertEqual("- PROTECTED:" in goals[PROTECT][a], a == "keeper")
            # That is all the line adds: every other line of a goal is as it is without it.
            changed = [l for l in difflib.ndiff(plain, told) if l[:1] in "+-?"]
            self.assertTrue(changed and all(l.startswith("+ ") for l in changed), changed)
            self.assertLessEqual(len(changed), 5)

    def test_paths_are_pathspecs(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            w = self.build(e, "c1-001", {"src/a.txt": "a\n"})
            for paths, path, refused in (
                    ("docs/design/approved/ ops/", "ops/x.sh", True),  # each path of the line counts
                    ("docs/design/approved/ ops/", "docs/design/approved/2027/home.png", True),
                    ("docs/design/approved/ ops/", "docs/design/notes.md", False),
                    ("docs/design/approved/ ops/", "src/ops/x.sh", False),
                    ("Makefile", "Makefile", True),  # one file
                    ("Makefile", "Makefile.bak", False),
                    ("Makefile", "src/Makefile", False),
                    ("docs/**/*.png", "docs/design/draft/a.png", True),  # a pattern, as git reads one
                    ("docs/**/*.png", "docs/design/draft/a.txt", False),
                    ("docs/**/*.png", "docs/top.png", False),
                    (":(glob)docs/**/*.png", "docs/top.png", True),
                    # A space ends a path, so one in a name is written as a pattern.
                    ("docs/my dir/", "docs/my dir/a.png", False),
                    ("docs/my dir/", "dir/a.png", True),
                    ("docs/my?dir/*", "docs/my dir/a.png", True)):
                with self.subTest(protect=paths, path=path):
                    with open(e.home + "/.omp/auto-team/app/roster", "w") as f:
                        f.write(GATED + f"@protect {paths}\n")
                    e.sh("git", "switch", "-q", "-C", "team/c1-001", "main", cwd=w)
                    self.commit(e, w, {path: "x\n"}, path)
                    r = self.submit(e, "c1-001")
                    self.assertEqual(r.returncode, 1 if refused else 0, r.stderr)
                    if refused:
                        self.assertIn(f" changes files the team may not change: {path}. Take them out (git rm <file>, then commit)", r.stderr)

    def test_a_line_git_does_not_take_lets_nothing_through(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            T, k, roster = e.scripts + "/auto-team.sh", e.repo + "-keeper", e.home + "/.omp/auto-team/app/roster"
            self.queue(e, "c1-001", {"src/a.txt": "a\n"})
            self.build(e, "c1-002", {"src/b.txt": "b\n"}, "coder2")
            self.commit(e, e.repo, {"src/c.txt": "c\n"}, "the batch")
            before = self.tip(e)
            # A path from the root of the machine is none of the repository's: git refuses the line.
            with open(roster, "w") as f:
                f.write(GATED + f"@protect /{APPROVED}\n")
            said = (f"auto-team: git does not take the roster's @protect line (/{APPROVED}): its error is above. "
                    "Nothing says which files of it are changed, so ")
            until = " until the operator has corrected that line: "
            for what, r, then in (
                    ("submit", self.submit(e, "c1-002", "coder2"), "team/c1-002 is not submitted" + until + "T tell lead this line."),
                    ("land", self.land(e), "nothing lands" + until + "T tell lead this line."),
                    ("land-batch", e.sh(T, "land-batch", cwd=e.repo, check=False), "main is not moved" + until + "put this line at the top of the blockers file.")):
                with self.subTest(what=what):
                    self.assertEqual(r.returncode, 1)
                    git, ours = r.stderr.splitlines()  # git's own words, above ours
                    self.assertRegex(git, r"^fatal: .*/docs")
                    self.assertEqual(ours, said + then)
            self.assertEqual(self.tip(e), before)
            self.assertEqual(list(self.queued(e)), ["c1-001"])
            self.assertEqual(e.read(e.home, "gate-calls"), "")
            # Only agents saw that so far: the operator's status has it too, until the line is right.
            a = self.alert(e)
            self.assertEqual(a["name"], "roster")
            self.assertAlmostEqual(a["at"], time.time(), delta=120)
            self.assertRegex(a["text"], rf"^git does not take the @protect line \(/{APPROVED}\): fatal: .*/docs")
            self.assertRegex(a["action"], rf"^correct that line in {re.escape(roster)} .*until then no T submit, T reviewed or landing goes through$")
            self.assertRegex(e.team("status", e.repo).stdout, r"(?m)^ +problem: roster: git does not take the @protect line")
            with open(roster, "w") as f:
                f.write(PROTECT)
            self.assertIsNone(self.alert(e))
            # With the line as it was, a branch git cannot read is what it was without the line: a conflict.
            e.sh("git", "switch", "-q", "--detach", cwd=k)
            e.sh("git", "branch", "-q", "-D", "review/c1-001", cwd=k)
            r = self.land(e)
            self.assertRegex(r.stdout, r"(?m)^CONFLICT: c1-001 ")
            self.assertNotIn("@protect", r.stderr)
            self.assertIsNone(self.alert(e))


if __name__ == "__main__":
    unittest.main()
