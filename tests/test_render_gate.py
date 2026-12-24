"""The page check at a landing: the roster's @render command where the fast gate runs (T land,
T land-batch, land-commit), with a small script in the command's place and the fake omp."""
import fcntl
import json
import os
import re
import signal
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROSTER, Env  # noqa: E402

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 5)]
BACKLOG = "docs/goals/cycle-1/BACKLOG.md"
# The gate leaves a line too, so a test can tell which of the two ran first.
GATED = ROSTER.replace("@fast-gate true", '@fast-gate echo "$PWD $(date +%s%N)" >>"$HOME/gate-calls"')
RENDER = GATED + '@render bash "$HOME/render.sh"\n@render-paths site/\n'
FINDING = 'app /bad.html 390 light: squeezed text: 4 words on 4 lines: main > p "Four words drawn here"'
# The command in @render's place. What it does is set by files in $HOME: render-says (lines to
# print), render-exit (its status, default 0), render-bad (files: status 1 when the checkout has
# every one of them), render-shot (leave a picture), render-leaves (leave files in the checkout:
# one untracked, one ignored, and a change to every tracked page), render-sleep (seconds it takes),
# render-commits (commit a file in the checkout), render-sleeper (leave a process behind),
# render-missing (run a program that is not there), render-kill (die of a KILL).
SCRIPT = r"""
echo "$PWD $(git rev-parse HEAD) $AUTO_TEAM_SHOTS $(date +%s%N)" >>"$HOME/render-calls"
[[ ! -e $HOME/render-shot ]] || echo picture >"$AUTO_TEAM_SHOTS/page.png"
if [[ -e $HOME/render-leaves ]]; then
  mkdir -p site/out dist
  echo built >site/built.txt; echo built >site/out/index.html; echo cache >dist/cache.txt
  for f in site/*.html; do echo "<!-- drawn -->" >>"$f"; done
fi
if [[ -e $HOME/render-commits ]]; then
  mkdir -p site; echo extra >site/extra.txt; git add site/extra.txt; git commit -qm "the check's own commit"
fi
[[ ! -e $HOME/render-says ]] || cat "$HOME/render-says"
[[ ! -e $HOME/render-sleep ]] || sleep "$(cat "$HOME/render-sleep")"
if [[ -e $HOME/render-sleeper ]]; then sleep 300 & echo $! >>"$HOME/sleepers"; fi
if [[ -e $HOME/render-missing ]]; then no-such-page-checker --site site; exit $?; fi
[[ ! -e $HOME/render-kill ]] || kill -KILL $$
if [[ -e $HOME/render-bad ]]; then
  all=1
  for f in $(cat "$HOME/render-bad"); do [[ -e $f ]] || all=0; done
  (( all )) && exit 1
fi
exit "$(cat "$HOME/render-exit" 2>/dev/null || echo 0)"
"""


class RenderGate(unittest.TestCase):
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

    def queue(self, e, item, files, who="coder1"):
        """Build <item> (the files given, path: text) as <who>, submit it and review it as the gatekeeper."""
        T, w, k = e.scripts + "/auto-team.sh", f"{e.repo}-{who}", e.repo + "-keeper"
        e.sh(T, "claim", item, cwd=w)
        e.sh("git", "switch", "-q", "-c", f"team/{item}", "main", cwd=w)
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(w, path)), exist_ok=True)
            with open(os.path.join(w, path), "w") as f:
                f.write(text)
        e.sh("git", "add", "--", *files, cwd=w)
        e.sh("git", "commit", "-qm", item, cwd=w)
        e.sh(T, "submit", item, "n", cwd=w)
        e.sh(T, "review", cwd=k)
        e.sh("git", "switch", "-q", "-c", f"review/{item}", f"team/{item}", cwd=k)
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
                for pid in e.read(e.home, "sleepers").split():  # only if it is still our sleep
                    if e.read(f"/proc/{pid}/cmdline") == "sleep\0" + "300\0":
                        os.kill(int(pid), signal.SIGKILL)

    def test_a_check_that_runs_past_the_limit_cannot_run(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, RENDER + "@gate-timeout 2\n")
            self.queue(e, "c1-001", {"site/a.html": "a\n"})
            self.set(e, "render-says", "page 1 of 40\n")
            before = self.tip(e)
            # The limit itself, with its minutes turned into seconds, and what it reports: status 124.
            shim = os.path.join(e.tmp, "bin")
            os.makedirs(shim)
            e.write("bin/timeout", '#!/bin/bash\na=(); for x; do [[ $x =~ ^[0-9]+m$ ]] && x="${x%m}s"; a+=("$x"); done; exec /usr/bin/timeout "${a[@]}"\n')
            os.chmod(shim + "/timeout", 0o755)
            # A command that ends by itself with the status the limit reports was not ended by the limit.
            for how, env, why in (("render-sleep", {"PATH": f"{shim}:{e.env['PATH']}"}, "it ran longer than 2 minutes"),
                                  ("render-exit", {}, "page 1 of 40 (status 124)")):
                with self.subTest(how=how):
                    self.set(e, how, "124\n")
                    t0 = time.time()
                    r = e.sh(e.scripts + "/auto-team.sh", "land", cwd=e.repo + "-keeper", check=False, **env)
                    self.assertLess(time.time() - t0, 30)
                    self.assertEqual(r.returncode, 1)
                    self.assertIn(f"PAGE CHECK COULD NOT RUN: {why}. Held back: c1-001.", r.stdout)
                    self.assertNotIn("FAILED:", r.stdout)
                    self.assertEqual(self.tip(e), before)
                    self.assertEqual(self.record(e)[2], why)
                    self.assertEqual(list(self.queued(e)), ["c1-001"])
                    self.set(e, how, None)
                    os.remove(e.repo + "/.git/auto-team/render-failed")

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
            self.assertEqual(len(self.calls(e)), 2 + 1)
            self.assertEqual(self.record(e), [])
            self.assertEqual(len(self.shots(e)), 1)  # the finding's; none for the run that passed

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


if __name__ == "__main__":
    unittest.main()
