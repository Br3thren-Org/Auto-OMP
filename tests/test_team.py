"""Routing, the state snapshot, operator controls and the tmux view, with the fake omp."""
import fcntl
import importlib
import json
import os
import pty
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, ROSTER, Env  # noqa: E402

sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
route = importlib.import_module("team-route")
grid = importlib.import_module("team-grid")
TIERS = "@model fast p/f\n@model balanced p/b\n@model strong p/s\n"
FAKE = "@model fast fake/fast\n@model balanced fake/balanced\n@model strong fake/strong\n"
ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 5)]
VIEW = "auto-team-view-app"


class Routing(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.dir = self.t.name
        self.addCleanup(self.t.cleanup)

    def put(self, path, text):
        p = os.path.join(self.dir, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def resolve(self, lines, agent="coder1", overrides=""):
        r, errors = route.load(self.put("roster", ROSTER + lines))
        self.assertEqual(errors, [])
        return route.resolve(r, self.put("overrides", overrides), self.dir, agent)

    def claim(self, item, line="", owner="coder1", rejects=0):
        self.put(f"claims/{item}/owner", owner)
        self.put(f"claims/{item}/line", line)
        if rejects:
            self.put(f"rejects/{item}", str(rejects))

    def test_no_lines_keep_the_default(self):
        self.claim("c1-1", rejects=5)
        self.assertEqual(self.resolve("")[:2], ("", "default"))

    def test_precedence(self):
        base = TIERS + "@route * fast\n@route builder balanced\n"
        self.assertEqual(self.resolve(base, "keeper")[0], "p/f")
        self.assertEqual(self.resolve(base, "tester")[0], "p/f")
        self.assertEqual(self.resolve(base)[0], "p/b")
        self.assertEqual(self.resolve(base + "@route coder1 x/explicit\n")[:2], ("x/explicit", "override"))
        items = base + "@route size:S fast\n@route tag:stack strong\n"
        self.claim("c1-1", "- [ ] c1-1 (core, S, P0) [stack]: A — b")
        self.assertEqual(self.resolve(items)[:3], ("p/s", "strong", "@route tag:stack (c1-1)"))
        self.assertEqual(self.resolve(items, "coder2")[0], "p/b")
        self.assertEqual(self.resolve(items, overrides="coder1\tfast\n")[0], "p/f")

    def test_escalation_needs_a_failed_gate_and_ends_with_the_item(self):
        lines = TIERS + "@route builder balanced\n@escalate-after 2\n"
        self.claim("c1-1", rejects=1)
        self.assertEqual(self.resolve(lines)[0], "p/b")
        self.claim("c1-1", rejects=2)
        self.assertEqual(self.resolve(lines)[:3], ("p/s", "strong", "escalated: c1-1 was rejected 2x"))
        self.assertEqual(self.resolve(lines.replace("after 2", "after 0"))[0], "p/b")
        self.put("ready/1-c1-1", "item: c1-1")  # handed in again: back to the usual tier
        self.assertEqual(self.resolve(lines)[0], "p/b")

    def test_fallback_is_only_what_is_configured(self):
        self.assertEqual(self.resolve(TIERS + "@route builder strong\n")[3], "")
        self.assertEqual(self.resolve(TIERS + "@route builder strong\n@fallback strong q/z\n")[3], "q/z")

    def test_the_architect_uses_its_own_line_then_the_planners(self):
        self.assertEqual(self.resolve(TIERS + "@route * fast\n", "architect")[:2], ("", "default"))
        self.assertEqual(self.resolve(TIERS + "@route planner balanced\n", "architect")[:3], ("p/b", "balanced", "@route planner"))
        both = TIERS + "@route planner balanced\n@route architect strong\n@fallback strong q/z\n"
        self.assertEqual(self.resolve(both, "architect"), ("p/s", "strong", "@route architect", "q/z"))
        self.assertEqual(self.resolve(both, "planner")[0], "p/b")
        # A team's own agent of that name is routed like any other agent.
        named = ROSTER.replace("coder2", "architect") + TIERS + "@route planner balanced\n@route builder fast\n"
        r, errors = route.load(self.put("roster", named))
        self.assertEqual(errors, [])
        self.assertEqual(route.resolve(r, self.put("overrides", ""), self.dir, "architect")[:3], ("p/f", "fast", "@route builder"))

    def test_mistakes_are_reported(self):
        for bad in ("@model strong opus", "@route builder strong", "@route nobody p/x", "@escalate-after x", "@model huge p/x", "@fallback fast p/x", "@route builder"):
            self.assertTrue(route.load(self.put("roster", ROSTER + bad + "\n"))[1], bad)


class Team(unittest.TestCase):
    def start(self, e, roster=ROSTER, items=ITEMS, **env):
        e.git_repo(items)
        e.team("start", e.repo, "Build it", "@" + e.write("roster", roster), **env)

    def snap(self, e):
        return json.loads(e.team("status", e.repo, "--json").stdout)

    def agent(self, e, name):
        return next(a for a in self.snap(e)["agents"] if a["name"] == name)

    def test_every_agent_gets_the_leaked_key_steps(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER.replace("@fast-gate true", "@fast-gate make scan") + FAKE)
            goals = {a: e.read(e.home, ".omp/auto-team/app", f"{a}.md") for a in ("tester", "coder1", "coder2", "keeper")}
            e.team("stop", e.repo)
            lead = goals.pop("tester")
            self.assertIn("`git switch -C team/batch main`, merge the other items again", lead)
            self.assertIn("add it at the top of the blockers", lead)
            for g in goals.values():
                self.assertIn("`git reset --soft main`", g)
                self.assertIn("gate, `make scan`)", g)
                self.assertIn('leaked key: <kind>', g)

    def test_full_run_with_a_rejection_headless(self):
        """Four items land, the rejected one is redone on the strong tier, and no view is involved."""
        with Env(FAKE_OMP_REJECT="c1-002") as e:
            self.start(e, ROSTER + FAKE + "@route builder balanced\n@route gatekeeper fast\n")
            runs = ["omp-app", "omp-app-coder1", "omp-app-coder2", "omp-app-keeper"]
            e.until(lambda: all(os.path.exists(f"{e.runs}/{r}.done") for r in runs), 280, "the team to finish")
            self.assertEqual(e.sh("git", "show", "main:docs/goals/cycle-1/BACKLOG.md").stdout.count("- [x]"), 4)
            for i in range(1, 5):  # nobody's work landed twice
                self.assertEqual(len(e.sh("git", "show", f"main:c1-00{i}.txt").stdout.split()), 2 if i == 2 else 1)
            calls = e.calls()
            strong = [c for c in calls if c[2] == "fake/strong"]
            self.assertTrue(any("c1-002" in c[3] for c in strong))
            self.assertFalse(any("Building" in c[3] and "c1-002" not in c[3] for c in strong))
            self.assertEqual({c[2] for c in calls if c[1] == "app-keeper"}, {"fake/fast"})
            self.assertEqual(self.snap(e)["stage"], "finished")
            self.assertFalse(os.path.exists(f"{e.tmp}/t/tmux-{os.getuid()}/{VIEW}"))
            self.assertIn("rejections: 1", e.team("report", e.repo).stdout)

    def test_a_refused_hand_in_is_made_again_without_doing_the_work_twice(self):
        """Main moves between an agent's rebase and its `T submit` or `T reviewed`: the fake rebases and hands in again."""
        with Env(FAKE_OMP_MAIN_MOVES="c1-001") as e:
            self.start(e, items=ITEMS[:1])
            show = lambda ref: e.sh("git", "show", f"{ref}:c1-001.txt", check=False).stdout.split()
            e.until(lambda: "submitted c1-001" in e.read(e.repo, ".git/auto-team/log"), 60, "the submission")
            self.assertEqual(len(show("team/c1-001")), 1)  # the builder did not build it again
            e.until(lambda: show("main"), 120, "the landing")  # the gatekeeper's review was handed in again
            self.assertEqual(len(show("main")), 1)
            self.assertEqual(e.sh("git", "log", "--format=%s", "main").stdout.count("main moves under"), 2)  # both were refused once

    def test_failure_is_visible_and_contained(self):
        """One agent on a refused key: it is reported by name and cause, and the others keep working."""
        with Env(AUTO_OMP_WATCH_SECONDS="0.5", AUTO_OMP_IDLE_MINUTES="0.05") as e:
            self.start(e, ROSTER + "@route coder1 fake/auth\n@route coder2 fake/nosuch\n")
            e.until(lambda: self.agent(e, "coder1")["state"] == "blocked", 30, "blocked")
            s = self.snap(e)
            a = {x["name"]: x for x in s["agents"]}
            self.assertEqual(a["coder1"]["problem"], "auth: Invalid API key")
            self.assertEqual((a["coder1"]["model"], a["coder1"]["can"]), ("fake/auth", ["retry", "cancel"]))
            self.assertEqual((a["coder2"]["state"], a["coder2"]["can"]), ("failed", ["retry"]))
            self.assertIn(a["lead"]["state"], ("busy", "wait"))
            self.assertEqual(s["alert"]["action"][:3], "fix")
            out = e.team("status", e.repo).stdout
            self.assertRegex(out, r"coder1 +builder +BLOCKED .*Invalid API key")
            self.assertRegex(out, r"keeper +gatekeeper +running")  # later agents aren't lost
            self.assertIn("ERROR", e.team("logs", e.repo, "coder1").stdout)
            # Set another model by hand and retry: it works again, in the same session.
            e.team("route", e.repo, "coder1", "fake/balanced")
            e.team("retry", e.repo, "coder1")
            e.until(lambda: any(c[1:3] == ["app-coder1", "fake/balanced"] and c[3] != "error" for c in e.calls()), 20, "recovery")

    def test_configured_fallback_is_used_and_shown(self):
        with Env() as e:
            self.start(e, ROSTER + "@model strong fake/nosuch\n@fallback strong fake/balanced\n@route builder strong\n")
            e.until(lambda: self.agent(e, "coder1")["requests"], 20, "a call")
            a = self.agent(e, "coder1")
            self.assertEqual((a["model"], a["fallback"]), ("fake/balanced", True))
            self.assertIn("fallback: fake/nosuch isn't available", a["route_reason"])

    def test_item_rule_moves_the_claim_to_its_model(self):
        with Env() as e:
            self.start(e, ROSTER + FAKE + "@route builder fast\n@route size:L strong\n", ["c1-001 (core, L, P0): Big — works"])
            log = e.repo + "/.git/auto-team/log"
            e.until(lambda: "submitted c1-001" in e.read(log), 60, "the submission")
            who = e.read(log).split("claimed c1-001")[0].split()[-1]
            self.assertEqual(e.read(log).count("claimed c1-001"), 1)
            self.assertEqual({c[2] for c in e.calls() if "Building" in c[3] and who in c[1]}, {"fake/strong"})

    def test_runs_without_a_router_never_reroute(self):
        """A team started by an older version has no ROUTER in its .env: no endless fresh sessions."""
        with Env(AUTO_OMP_WATCH_SECONDS="0.5") as e:
            self.start(e, items=["c1-001 (core, L, P0): Big — works"], FAKE_OMP_IDLE="1")
            for r in ("omp-app-coder1", "omp-app-coder2"):
                e.until(lambda: os.path.exists(f"{e.runs}/{r}.started"), 60, "its first session")
                p = f"{e.runs}/{r}.env"
                env = "".join(l for l in e.read(p).splitlines(True) if not l.startswith("ROUTER="))
                e.omp("stop", e.repo + r[7:])
                with open(p, "w") as f:
                    f.write(env)
                os.remove(f"{e.runs}/{r}.started")
            with open(e.home + "/.omp/auto-team/app/roster", "a") as f:
                f.write(FAKE + "@route size:L strong\n@route builder fast\n")
            for c in ("coder1", "coder2"):
                e.omp("resume", e.repo + "-" + c)
            e.until(lambda: "submitted c1-001" in e.read(e.repo, ".git/auto-team/log"), 60, "the submission")
            events = e.read(e.runs, "omp-app-coder1.events.jsonl") + e.read(e.runs, "omp-app-coder2.events.jsonl")
            self.assertNotIn('"event":"fresh"', events)

    def test_both_scripts_give_an_oddly_named_repo_the_same_run_names(self):
        # auto-omp.sh names each agent's tmux server; auto-team.sh must look for it under that name.
        with Env(FAKE_OMP_IDLE="1") as e:
            e.repo = os.path.join(e.home, "éap.p.")
            os.makedirs(e.repo)
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            self.assertIn(" 4/4 ", e.team("list").stdout)
            self.assertEqual(e.tmux("auto-omp-__ap_p_-coder1", "has-session", "-t", "omp-__ap_p_-coder1", check=False).returncode, 0)
            e.team("stop", e.repo)

    def test_state_survives_odd_records_and_names(self):
        state = importlib.import_module("team-state")
        self.assertEqual(state.safe("éapp."), "__app")
        s = state.Session("/nowhere")
        s.add({"type": "message", "message": {"role": "assistant", "stopReason": "error", "errorMessage": {"a": 1}}})
        self.assertEqual(state.omp.classify(s.errors[0][1]), "transient")
        s.add({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse", "content": [
            {"type": "toolCall", "name": "bash", "arguments": {"i": "ok"}},
            {"type": "toolCall", "name": "edit", "arguments": "not a dict"}]}})
        self.assertEqual(s.intent, "not a dict")
        s.add({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse", "content": "odd"}})
        self.assertEqual(s.intent, "not a dict")

    def test_cancel_and_retry(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e)
            e.sh(e.scripts + "/auto-team.sh", "claim", "c1-001", cwd=e.repo + "-coder1")
            self.assertIn("is running", e.team("retry", e.repo, "coder1", check=False).stderr)
            e.team("cancel", e.repo, "coder1")
            a = self.agent(e, "coder1")
            self.assertEqual((a["state"], a["can"]), ("off", ["retry"]))
            self.assertIn("c1-001       coder1", e.team("claims").stdout)
            self.assertEqual(self.agent(e, "coder2")["can"], ["cancel"])
            self.assertIn("isn't running", e.team("cancel", e.repo, "coder1", check=False).stderr)
            e.team("retry", e.repo, "coder1")
            self.assertEqual(self.agent(e, "coder1")["item"], "c1-001")
            with open(e.repo + "/.git/auto-team/.land.lock", "w") as f:  # never in the middle of a landing
                fcntl.flock(f, fcntl.LOCK_EX)
                self.assertIn("landing is in progress", e.team("cancel", e.repo, "keeper", check=False).stderr)
                self.assertEqual(self.agent(e, "keeper")["can"], [])
            e.team("cancel", e.repo, "keeper")

    def test_an_option_is_not_an_item(self):
        with Env() as e:
            e.git_repo(ITEMS)
            e.team("claim", "c1-001")
            for cmd, note in (("claim", ()), ("release", ()), ("submit", ("note",))):
                for bad in ("--help", "-h", ".x"):
                    r = e.team(cmd, bad, *note, check=False)
                    self.assertEqual(r.returncode, 1, (cmd, bad))
                    self.assertIn(f"bad item id: {bad}", r.stderr)
            self.assertEqual(os.listdir(e.repo + "/.git/auto-team/claims"), ["c1-001"])
            self.assertNotIn("--help", e.read(e.repo, ".git/auto-team/log"))

    def test_rejections_count_towards_escalation_but_conflicts_dont(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER + FAKE + "@route builder fast\n")
            w = e.repo + "-coder1"
            T = e.scripts + "/auto-team.sh"
            e.sh(T, "claim", "c1-001", cwd=w)
            e.sh("bash", "-c", "git switch -q -c team/c1-001 main && echo x >x && git add x && git commit -qm x", cwd=w)
            for why, model in (("conflicts with main at abc", "fake/fast"), ("the test fails", "fake/strong")):
                e.sh(T, "submit", "c1-001", "n", cwd=w)
                e.sh(T, "reject", "c1-001", why, cwd=e.repo)
                self.assertRegex(e.team("route", e.repo).stdout, rf"coder1 .* {model} ")

    def queued(self, e):
        """Two items of coder1's in the review queue. Returns T and the gatekeeper's worktree."""
        self.start(e, ROSTER)
        T = e.scripts + "/auto-team.sh"
        for i in ("c1-001", "c1-002"):
            e.sh(T, "claim", i, cwd=e.repo + "-coder1")
            e.sh("bash", "-c", f"git switch -q -c team/{i} main && echo x >{i} && git add {i} && git commit -qm {i}", cwd=e.repo + "-coder1")
            e.sh(T, "submit", i, "n", cwd=e.repo + "-coder1")
        return T, e.repo + "-keeper"

    def test_a_review_taken_by_an_earlier_session_is_carried_on(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            T, k = self.queued(e)
            self.assertIn("reviewing c1-001 ---", e.sh(T, "review", cwd=k).stdout)
            # The next session knows nothing of it: T mine tells, and T review hands out that one, not another.
            self.assertRegex(e.sh(T, "mine", cwd=k).stdout, r"(?m)^c1-001 +UNFINISHED REVIEW: .*T review")
            again = e.sh(T, "review", cwd=k).stdout
            self.assertIn("reviewing c1-001 ---", again)
            self.assertIn("You took this review before", again)
            self.assertEqual(os.listdir(e.repo + "/.git/auto-team/reviewing"), ["c1-001"])
            self.assertIn("reviewing c1-002 ---", e.sh(T, "review", cwd=e.repo + "-coder2").stdout)  # others get the next one
            e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=k)
            e.sh(T, "reviewed", "c1-001", "ok", cwd=k)
            self.assertNotIn("c1-001", e.sh(T, "mine", cwd=k).stdout)
            self.assertIn("nothing to review", e.sh(T, "review", cwd=k).stdout)

    def test_several_reviews_left_behind_come_back_one_by_one(self):
        # What an agent can hold from the time when each T review took another one.
        with Env(FAKE_OMP_IDLE="1") as e:
            T, k = self.queued(e)
            for i in ("c1-001", "c1-002"):
                os.makedirs(e.repo + f"/.git/auto-team/reviewing/{i}")
                with open(e.repo + f"/.git/auto-team/reviewing/{i}/owner", "w") as f:
                    f.write("keeper\n")
            self.assertEqual(e.sh(T, "mine", cwd=k).stdout.count("UNFINISHED REVIEW"), 2)
            self.assertIn("reviewing c1-001 ---", e.sh(T, "review", cwd=k).stdout)
            e.sh(T, "reject", "c1-001", "it does not work", cwd=k)
            self.assertIn("reviewing c1-002 ---", e.sh(T, "review", cwd=k).stdout)
            self.assertIn("nothing to review", e.sh(T, "review", cwd=e.repo + "-coder2").stdout)

    def test_a_session_that_is_ending_takes_no_review(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            T, k = self.queued(e)
            def session(name, script):  # commands of one omp session of the gatekeeper's, in its tmux server
                e.write(name + ".sh", script + "\necho finished\n")
                e.write(name + ".py", "import subprocess\nopen('/proc/self/comm', 'w').write('omp')\n"
                        f"subprocess.run(['bash', '{e.tmp}/{name}.sh'], stdout=open('{e.tmp}/{name}.out', 'w'), stderr=subprocess.STDOUT)\n")
                e.tmux("auto-omp-app-keeper", "new-window", "-d", "-t", "omp-app-keeper", "-c", k, f"{sys.executable} {e.tmp}/{name}.py")
                e.until(lambda: "finished" in e.read(e.tmp, name + ".out"), 30, "the session's commands")
                return e.read(e.tmp, name + ".out")
            first = session("one", f"{T} review; git switch -q -c review/c1-001 team/c1-001; {T} reviewed c1-001 ok; echo ==; {T} review")
            before, after = first.split("==\n")
            self.assertIn("This session ends in 20 s", before)
            self.assertIn("This session is ending", after)
            self.assertNotIn("c1-002", after)
            self.assertEqual(os.listdir(e.repo + "/.git/auto-team/reviewing"), [])
            self.assertIn("reviewing c1-002 ---", session("two", f"{T} review"))

    def test_hung_gate_hits_its_deadline(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.start(e, ROSTER.replace("@fast-gate true", "@fast-gate sleep 60") + "@gate-timeout 1\n@gate-retries 0\n")
            w, T = e.repo + "-coder1", e.scripts + "/auto-team.sh"
            shim = os.path.join(e.tmp, "bin")  # minutes become seconds
            os.makedirs(shim)
            e.write("bin/timeout", '#!/bin/bash\na=(); for x; do [[ $x =~ ^[0-9]+m$ ]] && x="${x%m}s"; a+=("$x"); done; exec /usr/bin/timeout "${a[@]}"\n')
            os.chmod(shim + "/timeout", 0o755)
            path = {"PATH": f"{shim}:{e.env['PATH']}"}
            e.sh(T, "claim", "c1-001", cwd=w)
            e.sh("bash", "-c", "git switch -q -c team/c1-001 main && echo x >x && git add x && git commit -qm x", cwd=w)
            e.sh(T, "submit", "c1-001", "n", cwd=w)
            k = e.repo + "-keeper"
            e.sh(T, "review", cwd=k)
            e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=k)
            e.sh(T, "reviewed", "c1-001", "ok", cwd=k)
            before, t0 = e.sh("git", "rev-parse", "main").stdout, time.time()
            r = e.sh(T, "land", cwd=k, check=False, **path)
            self.assertIn("FAILED: c1-001", r.stdout)
            self.assertLess(time.time() - t0, 20)
            self.assertEqual(e.sh("git", "rev-parse", "main").stdout, before)

    def test_bad_routing_is_refused_at_start(self):
        with Env() as e:
            e.git_repo(ITEMS)
            r = e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER + "@route builder strong\n"), check=False)
            self.assertIn("needs an '@model strong", r.stderr)
            self.assertEqual(r.returncode, 1)


class Grid(unittest.TestCase):
    def test_every_size_is_even(self):
        for w, h in ((80, 22), (130, 30), (180, 42), (400, 120)):
            for n in range(1, 33):
                counts = grid.shape(w, h, n)
                self.assertEqual(sum(counts), n)
                self.assertLessEqual(max(counts) - min(counts), 1, (w, h, n))
                widths, heights = grid.sizes(w, h, counts)
                self.assertTrue(all(sum(r) + len(r) - 1 == w and max(r) - min(r) <= 1 for r in widths))
                self.assertEqual(sum(heights) + len(heights) - 1, h)
                self.assertLessEqual(max(heights) - min(heights), 2)
        self.assertEqual(grid.shape(130, 30, 15), [5, 5, 5])
        self.assertIsNone(grid.layout(10, 4, 32))

    def test_tmux_takes_every_size(self):
        with Env() as e:
            t = lambda *a: e.tmux("g", *a).stdout
            e.tmux("g", "-f", "/dev/null", "new-session", "-d", "-x", "180", "-y", "42", "cat")
            t("set", "-g", "status", "off")
            for n in range(1, 33):
                if n > 1:
                    t("resize-window", "-x", "400", "-y", "120", ";", "split-window", "cat", ";", "select-layout", "tiled", ";", "resize-window", "-x", "180", "-y", "42")
                t("select-layout", grid.layout(180, 42, n))
                tops = [l.split() for l in t("list-panes", "-F", "#{pane_top} #{pane_width}").splitlines()]
                rows = [[int(w) for top, w in tops if top == y] for y in dict.fromkeys(y for y, _ in tops)]
                self.assertEqual([len(r) for r in rows], grid.shape(180, 42, n))
                self.assertTrue(all(sum(r) + len(r) - 1 == 180 for r in rows))


class Client:
    """A real tmux client on a pty, like an operator's terminal."""
    def __init__(self, e, cols, rows, *argv, env=None):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(e.repo)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            os.execvpe(argv[0], argv, {**e.env, **(env or {})})
        threading.Thread(target=self.drain, daemon=True).start()

    def drain(self):
        try:
            while os.read(self.fd, 65536):
                pass
        except OSError:
            pass

    def size(self, cols, rows):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        os.kill(self.pid, signal.SIGWINCH)

    def type(self, keys):
        os.write(self.fd, keys)

    def ended(self):
        return os.waitpid(self.pid, os.WNOHANG)[0] == self.pid


class View(unittest.TestCase):
    def window(self, e):
        return e.tmux(VIEW, "display", "-p", "-t", "view:", "#{window_name}", check=False).stdout.strip()

    def screen(self, e, win="overview"):
        return e.tmux(VIEW, "capture-pane", "-p", "-t", f"view:={win}", check=False).stdout

    def test_lifecycle(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            T = e.scripts + "/auto-team.sh"
            other = subprocess.run(["tmux", "-L", "other", "new-session", "-d", "-s", "mine", "sleep 999"], env=e.env)
            self.assertEqual(other.returncode, 0)
            mine = e.tmux("other", "show", "-g").stdout + e.tmux("other", "list-keys").stdout
            stale = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(99)", "__names", e.repo, VIEW])  # an older updater
            # Opened from inside another tmux, on a narrow terminal.
            c = Client(e, 50, 20, T, "view", e.repo, env={"TMUX": f"{e.tmp}/t/x,1,0"})
            e.until(lambda: "coder2" in self.screen(e) and "select" in self.screen(e), 15, "the overview")
            for cols, rows in ((200, 50), (80, 24), (30, 8)):
                c.size(cols, rows)
                e.until(lambda: e.tmux(VIEW, "display", "-p", "-t", "view:", "#{window_width}").stdout.strip() == str(cols), 5, "the resize")
                e.until(lambda: "lead" in self.screen(e) or "app" in self.screen(e), 5, "a redraw")
            c.size(80, 24)
            time.sleep(1)
            # Keys: down, Enter opens coder1; Ctrl-a o comes back; ? shows the help.
            c.type(b"j"); time.sleep(0.5); c.type(b"\r")
            e.until(lambda: self.window(e) == "coder1", 8, "coder1's window")
            e.until(lambda: "Running tests" in self.screen(e, "coder1"), 8, "the agent's screen")
            c.type(b"\x01o")
            e.until(lambda: self.window(e) == "overview", 8, "the overview again")
            self.assertIsNotNone(stale.poll())
            c.type(b"?")
            e.until(lambda: "Ctrl-a o" in self.screen(e), 5, "help")
            c.type(b"x"); time.sleep(0.7); c.type(b"g")
            e.until(lambda: self.window(e) == "grid", 8, "the grid")
            e.until(lambda: e.tmux(VIEW, "show", "-gv", "status").stdout.strip() == "2", 5, "the button row")
            self.assertEqual(len(e.tmux(VIEW, "list-panes", "-t", "view:=grid").stdout.splitlines()), 4)
            titles = e.tmux(VIEW, "list-panes", "-t", "view:=grid", "-F", "#{pane_title}").stdout.split()
            self.assertEqual(titles, ["lead", "coder1", "coder2", "keeper"])
            c.type(b"\x01o")
            e.until(lambda: e.tmux(VIEW, "show", "-gv", "status").stdout.strip() == "on", 5, "one status row")
            # Detach, see that the agents and the view go on, and come back to the same view.
            c.type(b"q")
            e.until(c.ended, 8, "the detach")
            pid = e.tmux(VIEW, "display", "-p", "#{pid}").stdout
            self.assertEqual(e.team("budget").stdout.splitlines()[-1], "in use: 4")
            c = Client(e, 80, 24, T, "view", e.repo)
            e.until(lambda: e.tmux(VIEW, "list-clients").stdout, 10, "the reattach")
            self.assertEqual(e.tmux(VIEW, "display", "-p", "#{pid}").stdout, pid)
            # Cancel from the keyboard shows up as real state.
            c.type(b"\x1b[H"); time.sleep(0.5); c.type(b"j"); time.sleep(0.6); c.type(b"c"); time.sleep(0.6); c.type(b"y")
            e.until(lambda: json.loads(e.team("status", e.repo, "--json").stdout)["agents"][1]["state"] == "off", 15, "the cancel")
            e.until(lambda: "r retry" in self.screen(e), 10, "the retry hint")
            # Stopping the team closes its view and nothing else.
            e.team("stop", e.repo)
            self.assertNotEqual(e.tmux(VIEW, "has-session", check=False).returncode, 0)
            self.assertEqual(e.tmux("other", "show", "-g").stdout + e.tmux("other", "list-keys").stdout, mine)
            self.assertTrue(e.tmux("other", "has-session", "-t", "mine", check=False).returncode == 0)

    def test_going_to_an_open_window_starts_no_script(self):
        # Every start of auto-team.sh reads the roster, which the operator feels as a pause on each key.
        with tempfile.TemporaryDirectory() as d:
            scripts = shutil.copytree(ROOT, d + "/s", ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
            with Env(scripts=scripts, FAKE_OMP_IDLE="1") as e:
                e.git_repo(ITEMS)
                e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
                T, calls = scripts + "/auto-team.sh", e.tmp + "/starts"
                rows = lambda: e.tmux(VIEW, "show", "-gv", "status").stdout.strip()
                c = Client(e, 150, 40, T, "view", e.repo)
                e.until(lambda: "coder2" in self.screen(e), 15, "the overview")
                # Open everything once: building a window is the script's work.
                c.type(b"j"); time.sleep(0.5); c.type(b"\r")
                e.until(lambda: self.window(e) == "coder1", 8, "coder1's window")
                c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview", 8, "the overview again")
                c.type(b"g"); e.until(lambda: self.window(e) == "grid" and rows() == "2", 8, "the grid")
                c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview" and rows() == "on", 8, "the overview again")
                # From here on, record each start of the script (the view's keys call it by this path).
                os.link(T, scripts + "/auto-team-real.sh")
                with open(T + ".new", "w") as f:
                    f.write(f'#!/bin/bash\nprintf "%s\\n" "$*" >>{calls}\nexec {scripts}/auto-team-real.sh "$@"\n')
                os.chmod(T + ".new", 0o755)
                os.replace(T + ".new", T)
                ui = lambda: [l.split()[-1] for l in e.read(calls).splitlines() if l.startswith("__ui ")]
                for _ in range(2):
                    c.type(b"\r"); e.until(lambda: self.window(e) == "coder1", 8, "coder1's window")
                    c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview", 8, "the overview")
                c.type(b"\x01?"); e.until(lambda: "Ctrl-a o" in self.screen(e), 5, "the help")
                c.type(b"x"); time.sleep(0.7)
                self.assertEqual(ui(), [])
                # The grid's button rows are there with the window; only evening its tiles starts the script.
                c.type(b"g"); e.until(lambda: self.window(e) == "grid", 8, "the grid")
                self.assertEqual(rows(), "2")
                c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview" and rows() == "on", 8, "the overview")
                c.type(b"\x01g"); e.until(lambda: self.window(e) == "grid" and rows() == "2", 8, "the grid")
                # A click on the status bar's Overview button (" app  ◀ Overview" starts in column 7).
                c.type(b"\x1b[<0;10;1M\x1b[<0;10;1m"); e.until(lambda: self.window(e) == "overview", 8, "the overview")
                time.sleep(1)
                self.assertEqual(set(ui()), {"layout"})
                e.team("stop", e.repo)

    def test_a_button_that_builds_nothing_starts_no_script(self):
        # As with the keys: a click that only changes what is shown must not wait for the roster to be read.
        with tempfile.TemporaryDirectory() as d:
            scripts = shutil.copytree(ROOT, d + "/s", ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
            with Env(scripts=scripts, FAKE_OMP_IDLE="1") as e:
                e.git_repo(ITEMS)
                e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
                T, calls = scripts + "/auto-team.sh", e.tmp + "/starts"
                tm = lambda *a: e.tmux(VIEW, *a, check=False).stdout.rstrip("\n")
                at = lambda: tm("display", "-p", "-t", "view:", "#{window_name} #{window_zoomed_flag} #{pane_title}")
                c = Client(e, 150, 40, T, "view", e.repo, "--grid")
                e.until(lambda: at().startswith("grid 0") and tm("show", "-gv", "status") == "2", 15, "the grid")
                ttys = lambda: [l for l in tm("list-clients", "-F", "#{client_tty}").splitlines() if l.startswith("/dev")]
                e.until(ttys, 15, "the view's client to attach")
                tty = ttys()[0]

                def click(label, row=0):
                    text = re.sub(r"#\[[^\]]*\]", "", tm("display", "-p", "-c", tty, "-t", "view:", tm("show", "-gv", f"status-format[{row}]")))
                    x = 150 - len(label) - 1 if label.startswith("✕") else text.index(label) + 2
                    c.type(b"\x1b[<0;%d;%dM\x1b[<0;%d;%dm" % (x, row + 1, x, row + 1))

                os.link(T, scripts + "/auto-team-real.sh")
                with open(T + ".new", "w") as f:
                    f.write(f'#!/bin/bash\nprintf "%s\\n" "$*" >>{calls}\nexec {scripts}/auto-team-real.sh "$@"\n')
                os.chmod(T + ".new", 0o755)
                os.replace(T + ".new", T)
                click(" coder2 ", 1); e.until(lambda: at() == "grid 1 coder2", 5, "coder2 enlarged")
                self.assertEqual(tm("show", "-gv", "@grid_anchor"), "2")
                click(" coder1 ", 1); e.until(lambda: at() == "grid 1 coder1", 5, "coder1 enlarged instead")
                click(" coder1 ", 1); time.sleep(0.5)
                self.assertEqual(at(), "grid 1 coder1")  # its own button leaves it enlarged
                click("◀ All agents"); e.until(lambda: at().startswith("grid 0"), 5, "every tile again")
                click("? Help"); e.until(lambda: "press any key" in self.screen(e), 5, "the help")
                c.type(b"x"); time.sleep(0.5)
                click("▦ Grid"); e.until(lambda: at().startswith("grid 0"), 5, "the grid")
                click("◀ Overview"); e.until(lambda: at().startswith("overview"), 5, "the overview")
                click("✕ Close view"); e.until(c.ended, 5, "the view to close")
                time.sleep(0.5)
                acts = {l.split()[3] for l in e.read(calls).splitlines() if l.startswith("__ui ")}
                self.assertEqual(acts, {"layout"})  # evening the grid's tiles after the window changes
                # What does build something still goes to the script.
                c = Client(e, 150, 40, T, "view", e.repo)
                e.until(lambda: len(tm("list-clients").splitlines()) >= 2 and at().startswith("overview"), 8, "the view again")
                click("▦ Grid"); e.until(lambda: at().startswith("grid 0"), 5, "the grid")
                # Two quick clicks are two clicks, though tmux has another name for the second press.
                click("−"); click("−"); e.until(lambda: tm("show", "-wqv", "-t", "view:=grid", "@tiles") == "2:0", 8, "two tiles a page")
                click(" keeper ", 1); e.until(lambda: at() == "grid 1 keeper", 8, "the keeper, from the second page")
                e.team("stop", e.repo)

    def test_keys_that_arrive_in_one_burst_still_work(self):
        # A slow connection delivers what was typed in bursts; tmux would take those for a paste.
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            c = Client(e, 120, 30, e.scripts + "/auto-team.sh", "view", e.repo, "--grid")
            table = lambda: [l.split()[-1] for l in e.tmux(VIEW, "list-clients", "-F", "#{client_tty} #{client_key_table}").stdout.splitlines() if l.startswith("/dev")]
            e.until(lambda: self.window(e) == "grid" and "coder2" in self.screen(e), 15, "the grid and the overview behind it")
            time.sleep(1)
            c.type(b"x\x01o")  # a key, then Ctrl-a o, with nothing between them
            e.until(lambda: self.window(e) == "overview", 5, "the overview")
            self.assertEqual(table(), ["root"])
            e.team("stop", e.repo)

    def test_an_agents_screen_is_the_size_of_the_window_being_looked_at(self):
        # An agent's screen has one size. Its grid tile and its own window each ask for theirs.
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            c = Client(e, 150, 40, e.scripts + "/auto-team.sh", "view", e.repo, "--grid")
            wide = lambda a: e.tmux(f"auto-omp-app-{a}", "display", "-p", "-t", f"omp-app-{a}", "#{window_width}", check=False).stdout.strip()
            tile = lambda i: e.tmux(VIEW, "display", "-p", "-t", f"view:=grid.{i}", "#{pane_width}", check=False).stdout.strip()
            e.until(lambda: self.window(e) == "grid" and tile(2) and wide("coder1") == tile(1), 15, "the tile's size")
            self.assertLess(int(tile(1)), 100)
            c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview" and "coder2" in self.screen(e), 15, "the overview")
            c.type(b"j"); time.sleep(0.5); c.type(b"\r")
            e.until(lambda: self.window(e) == "coder1" and wide("coder1") == "150", 8, "the whole window")
            self.assertEqual(wide("coder2"), tile(2))
            c.type(b"\x01o"); e.until(lambda: self.window(e) == "overview" and wide("coder1") == tile(1), 8, "the tile's size again")
            c.type(b"\r"); e.until(lambda: self.window(e) == "coder1" and wide("coder1") == "150", 8, "the whole window again")
            c.type(b"\x01g"); e.until(lambda: self.window(e) == "grid" and wide("coder1") == tile(1), 8, "the tile's size from the grid")
            e.team("stop", e.repo)

    def test_the_overview_comes_back(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            T = e.scripts + "/auto-team.sh"
            c = Client(e, 120, 30, T, "view", e.repo, "--grid")
            pane = lambda f: e.tmux(VIEW, "list-panes", "-t", "view:=overview", "-F", f, check=False).stdout.strip()
            shown = lambda: pane("#{pane_current_command} #{pane_dead}") == "python3 0" and "coder2" in self.screen(e)
            e.until(shown, 15, "the overview")
            # Its program ends (a terminal error, a kill): the window stays and the program starts again.
            pid = pane("#{pane_pid}")
            os.kill(int(pid), signal.SIGKILL)
            e.until(lambda: shown() and pane("#{pane_pid}") != pid, 10, "the overview's program again")
            # The window itself is closed: it is built again, and the overview key waits for it.
            e.tmux(VIEW, "kill-window", "-t", "view:=overview")
            c.type(b"\x01o")
            e.until(lambda: self.window(e) == "overview" and shown(), 10, "the overview's window again")
            # The updater does that. Opening a view that has lost its updater starts one.
            updater = lambda: subprocess.run(["pgrep", "-f", f"__names {e.repo} "], capture_output=True, text=True).stdout.split()
            for p in updater():
                os.kill(int(p), signal.SIGTERM)
            e.until(lambda: not updater(), 5, "the updater's end")
            self.assertNotIn("control-mode", e.tmux(VIEW, "list-clients", "-F", "#{client_flags}").stdout)  # nor is its client left
            e.tmux(VIEW, "kill-window", "-t", "view:=overview")
            c.type(b"\x01d"); e.until(c.ended, 8, "the detach")
            Client(e, 120, 30, T, "view", e.repo)
            e.until(shown, 10, "the overview after opening the view")
            e.team("stop", e.repo)

    def test_the_cycle_is_the_one_the_items_are_named_after(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.sh("git", "switch", "-q", "main")
            os.makedirs(e.repo + "/docs/goals/cycle-3")
            with open(e.repo + "/docs/goals/cycle-3/BACKLOG.md", "w") as f:
                f.write("- [ ] c3-001 (core, S, P0): Item — works\n")
            e.sh("git", "add", "-A"); e.sh("git", "commit", "-qm", "cycle 3"); e.sh("git", "switch", "-q", "team/batch")
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            self.assertEqual(json.loads(e.team("status", e.repo, "--json").stdout)["cycle"], 3)
            self.assertIn("cycle: 3", e.team("status", e.repo).stdout)
            e.team("stop", e.repo)

    def test_list_shows_every_team(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            self.assertIn("no teams recorded", e.team("list").stdout)
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            line = next(l for l in e.team("list").stdout.splitlines() if l.startswith("app "))
            self.assertEqual(line.split()[1:3], ["4/4", "running"])
            self.assertIn(e.repo, line)
            e.team("stop", e.repo)
            line = next(l for l in e.team("list").stdout.splitlines() if l.startswith("app "))
            self.assertEqual(line.split()[1:3], ["0/4", "stopped"])

    def test_grid_sizes_and_pages(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            names = [f"c{i}" for i in range(1, 7)]
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", "lead | integrator | * | L\n" + "".join(f"{n} | builder | * | B\n" for n in names) + "@fast-gate true\n"))
            agents = ["lead", *names]
            T = e.scripts + "/auto-team.sh"
            self.assertNotEqual(e.team("view", e.repo, "--grid", "33", check=False).returncode, 0)
            c = Client(e, 150, 40, T, "view", e.repo, "--grid", "3")
            fmt = lambda f: e.tmux(VIEW, "list-panes", "-t", "view:=grid", "-F", f, check=False).stdout.split()
            shows = lambda want: e.until(lambda: fmt("#{pane_title}") == want and len(e.tmux(VIEW, "list-windows").stdout.splitlines()) == 2, 15, f"tiles {want}")
            zoomed = lambda: e.tmux(VIEW, "display", "-p", "-t", "view:=grid", "#{window_zoomed_flag} #{pane_title}", check=False).stdout.split()
            def even():
                def ok():
                    w, h, n = map(int, e.tmux(VIEW, "display", "-p", "-t", "view:=grid", "#{window_width} #{window_height} #{window_panes}").stdout.split())
                    tops = fmt("#{pane_top}")
                    return w < 200 and [tops.count(t) for t in dict.fromkeys(tops)] == grid.shape(w, h, n) and \
                        fmt("#{pane_width}") == [str(x) for r in grid.sizes(w, h, grid.shape(w, h, n))[0] for x in r]
                e.until(ok, 8, "even tiles")
            click = lambda r: e.team("__ui", e.repo, VIEW, "click", r)
            shows(agents[:3]); even()
            e.until(lambda: e.tmux(VIEW, "show", "-pqv", "-t", "view:=grid.2", "@col").stdout, 15, "tile colours")
            c.type(b"\x01n"); shows(agents[3:6]); even()
            e.until(lambda: e.tmux(VIEW, "show", "-pqv", "-t", "view:=grid.2", "@col").stdout, 15, "colours on page 2")
            c.type(b"\x01n"); shows(agents[6:])
            c.type(b"\x01n"); shows(agents[:3])  # round again
            c.type(b"\x01p"); shows(agents[6:])
            # Pressed quickly: 4, 5, then 6 tiles, and c6 is still on screen.
            c.type(b"\x01+\x01+\x01+"); e.until(lambda: e.tmux(VIEW, "show", "-gv", "@grid_size").stdout.strip() == "6", 10, "6 tiles"); shows(agents[6:]); even()
            c.type(b"\x01t"); time.sleep(0.5); c.type(b"32\r"); shows(agents)
            c.type(b"\x01-"); shows(agents[6:])
            c.type(b"\x01p"); shows(agents[:6]); even()
            c.size(90, 30); time.sleep(1.5); even()
            # An agent's button opens its page with that agent enlarged, and back.
            click("p6"); shows(agents[6:])
            click("less"); click("less"); click("less"); shows(agents[6:])
            click("p1"); e.until(lambda: zoomed() == ["1", "c1"], 8, "c1 enlarged")
            c.size(150, 40); time.sleep(1.5)
            self.assertEqual(zoomed(), ["1", "c1"])
            click("grid"); e.until(lambda: zoomed()[0] == "0", 8, "shrinking"); even()
            e.team("stop", e.repo)

    def test_model_text_never_reaches_tmux_as_a_command(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            d = e.home + "/.omp/agent/sessions/-app-coder1"
            os.makedirs(d)
            evil = f"#(touch {e.tmp}/owned) #[bg=red] $(touch {e.tmp}/owned); \x1b]0;x\x07 'a' \"b\""
            with open(d + "/s.jsonl", "w") as f:
                f.write(json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse", "provider": "p", "model": evil, "completedAt": time.time() * 1000 + 5000,
                        "content": [{"type": "toolCall", "name": "bash", "arguments": {"i": evil}}]}}, separators=(",", ":")) + "\n")
            c = Client(e, 120, 30, e.scripts + "/auto-team.sh", "view", e.repo, "--grid")
            get = lambda: e.tmux(VIEW, "show", "-pqv", "-t", "view:=grid.1", "@doing", check=False).stdout
            e.until(lambda: "touch" in get(), 20, "the label")
            time.sleep(4)
            self.assertNotIn("#", get())
            self.assertNotIn("\x1b", get())
            self.assertFalse(os.path.exists(e.tmp + "/owned"))
            self.assertFalse(c.ended())



class FakeWatchControl:
    def __init__(self, server, show=(), display=(), loops=3):
        self.server, self.loops_left = server, loops
        self.show, self.display = list(show), list(display)
        self.set_calls, self.closed = [], False
        self.dead, self.loop_calls = False, 0
        self.show_calls = self.display_calls = 0

    def cmd(self, *args):
        op = args[0]
        if op == "list-windows":
            self.loop_calls += 1
            if self.loop_calls > self.loops_left:
                raise KeyboardInterrupt
            return ["grid @1.0"]
        if op == "show-options":
            self.show_calls += 1
            return self.show.pop(0) if self.show else []
        if op == "display-message":
            self.display_calls += 1
            return self.display.pop(0) if self.display else ["4"]
        if op == "set":
            self.set_calls.append(args)
            return ["ok"]
        return []

    def wait(self, timeout):
        pass

    def close(self):
        self.closed = True


class FakeWatchTeam:
    agents = [{"name": "a0", "dir": "/no/app", "run": "omp-x"}]

    def __init__(self):
        self.n = 0

    def snapshot(self):
        self.n += 1
        return {"agents": [{"index": 0, "id": "a0", "name": "a0", "kind": "builder", "state": "build",
                            "item": "i", "doing": f"work {self.n}", "since": 0, "problem": None, "can": []}],
                "team_started": 0}



class StateFiles(unittest.TestCase):
    def session(self, d):
        import importlib
        state = importlib.import_module("team-state")
        s = state.Session.__new__(state.Session)
        s.dir, s.path, s.seen = d, None, None
        s.reset()
        return s

    @staticmethod
    def record(t, out, content=None):
        m = {"role": "assistant", "provider": "p", "model": "m", "stopReason": "toolUse",
             "completedAt": int(t * 1000), "usage": {"input": 1, "output": out, "cacheRead": 2}}
        if content is not None:
            m["content"] = content
        return json.dumps({"type": "message", "message": m}, separators=(",", ":")) + "\n"

    def test_session_handles_torn_truncated_rewritten_and_rotated_files(self):
        import tempfile
        now = time.time()
        with tempfile.TemporaryDirectory() as d:
            s = self.session(d)
            p = os.path.join(d, "a.jsonl")
            last = self.record(now - 1, 3)
            with open(p, "w") as f:
                f.write(self.record(now - 10, 1) + self.record(now - 5, 2) + last[:20])
            s.update()  # a record still being written
            self.assertEqual((s.n["output"], s.n["requests"]), (3, 2))
            with open(p, "a") as f:
                f.write(last[20:])
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (6, 3))
            with open(p, "w") as f:  # truncated shorter
                f.write(self.record(now, 7))
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (7, 1))
            old = self.record(now, 10) + self.record(now, 11) + self.record(now, 12)
            with open(p, "w") as f:
                f.write(old)
            s.update()
            new = self.record(now, 20) + self.record(now, 21) + self.record(now, 22)
            self.assertEqual(len(new), len(old))
            with open(p, "w") as f:  # rewritten in place, same size
                f.write(new)
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (63, 3))
            q = os.path.join(d, "new.jsonl")
            with open(q, "w") as f:  # rotated to a new file in the same directory
                f.write(self.record(now + 1, 99))
            os.utime(q, (now + 2, now + 2))
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (99, 1))

    def test_session_first_read_skips_a_huge_head_and_a_torn_boundary(self):
        import tempfile
        now = time.time()
        with tempfile.TemporaryDirectory() as d:
            s = self.session(d)
            p = os.path.join(d, "a.jsonl")
            one = len(self.record(now, 1))
            with open(p, "w") as f:
                f.write("".join(self.record(now, i) for i in range(1, 7)))
            s.FIRST = one * 2
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"], s.partial), (11, 2, True))
            s.reset()
            s.FIRST = one * 2 - 5  # the window starts in the middle of a record
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"], s.partial), (6, 1, True))

    def test_session_add_survives_odd_values_and_content(self):
        s = self.session("/nowhere")
        s.add({"type": "message", "message": {
            "role": "assistant", "stopReason": "toolUse", "usage": {"input": "x", "output": True},
            "providerRetries": "bad", "cost": [], "content": 5}})
        self.assertEqual(s.n["output"], 0)
        self.assertEqual(s.n["retries"], 0)
        self.assertEqual(s.intent, "")
        s.add({"type": "message", "message": {
            "role": "assistant", "stopReason": "toolUse",
            "content": [{"type": "toolCall", "name": "edit", "arguments": "odd"}]}})
        self.assertEqual(s.intent, "odd")

    def test_a_window_whose_name_begins_as_a_button_s_on_windows_can_be_stayed_in(self):
        import importlib
        state, asked = importlib.import_module("team-state"), []

        class Control(FakeWatchControl):
            def cmd(self, *args):
                asked.append(args)
                return ["do-it"]
        state.keep_overview(Control("view"), ["overview @0.0 0 0", "do-it @1.0 1 0"])
        self.assertEqual(asked, [])

    def test_control_handles_a_missing_or_dying_tmux_server(self):
        import importlib
        state = importlib.import_module("team-state")
        with Env() as e:
            old = os.environ.get("TMUX_TMPDIR")
            os.environ["TMUX_TMPDIR"] = os.path.join(e.tmp, "t")
            try:
                c = state.Control("no-such-view-server")
                self.assertIsNone(c.cmd("list-windows"))
                self.assertTrue(c.dead)
                e.tmux("ctl", "new-session", "-d", "-s", "view", "sleep", "999")
                e.tmux("ctl", "new-window", "-d", "-t", "view", "sleep", "999")
                c = state.Control("ctl")
                try:
                    self.assertIsNotNone(c.cmd("list-windows", "-t", "view"))
                    e.tmux("ctl", "kill-server")
                    self.assertIsNone(c.cmd("list-windows", "-t", "view"))
                    self.assertTrue(c.dead)
                finally:
                    c.close()
            finally:
                if old is None:
                    os.environ.pop("TMUX_TMPDIR", None)
                else:
                    os.environ["TMUX_TMPDIR"] = old

    def test_control_reads_its_own_answer_and_survives_a_failed_command(self):
        # A hook's commands report to the control client as well, and a failed command's block ends in %error.
        import importlib
        state = importlib.import_module("team-state")
        with Env() as e:
            old = os.environ.get("TMUX_TMPDIR")
            os.environ["TMUX_TMPDIR"] = os.path.join(e.tmp, "t")
            try:
                e.tmux("ctl", "-f", "/dev/null", "new-session", "-d", "-s", "view", "-n", "a", "sleep", "999")
                e.tmux("ctl", "new-window", "-d", "-t", "view", "-n", "b", "sleep", "999")
                e.tmux("ctl", "set-hook", "-g", "session-window-changed", 'if -F 1 "set -g @x 1 ; set -g @y 2"')
                c = state.Control("ctl")
                try:
                    self.assertIsNotNone(c.cmd("list-windows", "-t", "view"))
                    e.tmux("ctl", "select-window", "-t", "view:=b")
                    self.assertEqual(c.cmd("display-message", "-p", "-t", "view:=b", "#{window_panes}"), ["1"])
                    t0 = time.time()
                    self.assertIsNone(c.cmd("set", "-p", "-t", "view:=nowhere.3", "@col", "red"))
                    self.assertLess(time.time() - t0, 2)
                    self.assertFalse(c.dead)
                    self.assertEqual(c.cmd("display-message", "-p", "ok"), ["ok"])
                finally:
                    c.close()
            finally:
                if old is None:
                    os.environ.pop("TMUX_TMPDIR", None)
                else:
                    os.environ["TMUX_TMPDIR"] = old

    def test_control_gets_through_when_tmux_loses_its_first_line(self):
        # tmux now and then drops what a control client writes in the first moments after it attaches.
        import importlib
        state = importlib.import_module("team-state")
        with Env() as e:
            old = {k: os.environ.get(k) for k in ("TMUX_TMPDIR", "PATH")}
            os.makedirs(e.tmp + "/bin")
            with open(e.tmp + "/bin/tmux", "w") as f:   # a control client whose first line goes nowhere
                f.write(f'#!/bin/bash\nreal={shutil.which("tmux")}\n[[ " $* " == *" -C "* ]] || exec "$real" "$@"\n'
                        '{ read -r _; exec cat; } | "$real" "$@"\n')
            os.chmod(e.tmp + "/bin/tmux", 0o755)
            os.environ["TMUX_TMPDIR"] = os.path.join(e.tmp, "t")
            try:
                e.tmux("ctl", "-f", "/dev/null", "new-session", "-d", "-s", "view", "sleep", "999")
                os.environ["PATH"] = e.tmp + "/bin:" + old["PATH"]
                c = state.Control("ctl")
                try:
                    t0 = time.time()
                    self.assertEqual(c.cmd("display-message", "-p", "hello"), ["hello"])
                    self.assertLess(time.time() - t0, 3)
                    self.assertFalse(c.dead)
                finally:
                    c.close()
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_write_json_preserves_the_old_file_and_cleans_up_on_failure(self):
        import importlib
        import tempfile
        state = importlib.import_module("team-state")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            state.write_json(p, {"a": 1})
            with self.assertRaises(TypeError):
                state.write_json(p, {"bad": object()})
            with open(p) as f:
                self.assertEqual(json.load(f), {"a": 1})
            self.assertEqual([x for x in os.listdir(d) if x.endswith(".tmp")], [])

    def test_tmux_helper_reports_a_missing_binary_instead_of_crashing(self):
        import importlib
        state = importlib.import_module("team-state")
        old = os.environ.get("PATH")
        os.environ["PATH"] = "/nonexistent"
        try:
            r = state.tmux("x", "list-windows")
            self.assertEqual(r.returncode, 127)
        finally:
            if old is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = old


    def test_view_overview_pane_runs_the_ui_directly(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            Client(e, 100, 30, e.scripts + "/auto-team.sh", "view", e.repo)
            pane = lambda f: e.tmux(VIEW, "list-panes", "-t", "view:=overview", "-F", f, check=False).stdout.strip()
            e.until(lambda: pane("#{pane_current_command}") == "python3", 15, "the UI process")
            pid = pane("#{pane_pid}")
            time.sleep(1.2)
            self.assertEqual(pane("#{pane_pid}"), pid)
            e.team("stop", e.repo)

    def test_status_bar_rates_update_without_per_redraw_shells(self):
        with Env(FAKE_OMP_IDLE="1") as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "x", "@" + e.write("roster", ROSTER))
            d = os.path.join(e.home, ".omp/agent/sessions/-app")
            os.makedirs(d, exist_ok=True)
            now = time.time()
            p = os.path.join(d, f"{int(now * 1000)}_rate.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps({"type": "message", "message": {
                    "role": "assistant", "provider": "fake", "model": "m", "stopReason": "stop",
                    "completedAt": int(now * 1000),
                    "usage": {"output": 50, "input": 1, "cacheRead": 2}}}, separators=(",", ":")) + "\n")
            os.utime(p, (now + 10, now + 10))
            Client(e, 180, 40, e.scripts + "/auto-team.sh", "view", e.repo)
            e.until(lambda: "⚡" in e.tmux(VIEW, "show", "-gv", "@rate", check=False).stdout, 15, "rates in the status bar")
            fmt = e.tmux(VIEW, "show", "-g", "status-format[0]").stdout
            self.assertIn("#{@rate}", fmt)
            self.assertIn("#{@adv}", fmt)
            self.assertNotIn("#(", fmt)
            self.assertNotIn("\x1b", e.tmux(VIEW, "show", "-gv", "@rate").stdout)
            e.team("stop", e.repo)

    def test_session_detects_a_same_size_middle_rewrite(self):
        import tempfile
        now = time.time()
        with tempfile.TemporaryDirectory() as d:
            s = self.session(d)
            p = os.path.join(d, "a.jsonl")
            old = "".join(self.record(now - 50 + 10 * i, i) for i in range(1, 6))
            new = "".join(self.record(now - 50 + 10 * i, 9 if i == 2 else i + 1) for i in range(5))
            self.assertEqual(len(old), len(new))
            with open(p, "w") as f:
                f.write(old)
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (15, 5))
            with open(p, "w") as f:  # only the middle record changes, same size
                f.write(new)
            s.update()
            self.assertEqual((s.n["output"], s.n["requests"]), (21, 5))

    def run_watch(self, ctrl, team):
        import importlib
        import tempfile
        import types
        state = importlib.import_module("team-state")
        calls = []
        old = state.Control, state.alive, state.tmux, state.time.sleep

        def make(server):
            ctrl.server = server
            return ctrl

        def tmux(server, *args):
            calls.append((server,) + args)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "state.json")
            state.Control, state.alive, state.tmux, state.time.sleep = make, lambda v: True, tmux, lambda s: None
            try:
                with self.assertRaises(KeyboardInterrupt):
                    state.watch(team, "view", out)
            finally:
                state.Control, state.alive, state.tmux, state.time.sleep = old
            return calls, os.path.exists(out)

    def test_watch_retries_transient_commands_and_coalesces_names(self):
        ctrl = FakeWatchControl("view", show=[None, ['status-format[0] "#[fg=colour220]#{@rate}"']],
                                display=[None, ["4"]], loops=3)
        calls, wrote = self.run_watch(ctrl, FakeWatchTeam())
        self.assertEqual((ctrl.show_calls, ctrl.display_calls), (2, 2))
        self.assertTrue(any(c[:3] == ("set", "-g", "@rate") for c in ctrl.set_calls))
        self.assertTrue(any(c[:3] == ("set", "-g", "@adv") for c in ctrl.set_calls))
        self.assertTrue(any(c[:2] == ("set", "-p") and "@doing" in c for c in ctrl.set_calls))
        self.assertEqual(len(calls), 1)  # three title changes inside the cooldown: one rename
        self.assertTrue(ctrl.closed)
        self.assertTrue(wrote)

    def test_watch_only_computes_rates_when_the_status_bar_uses_them(self):
        ctrl = FakeWatchControl("view", show=[['status-format[0] "no rates here"']], loops=2)
        calls, wrote = self.run_watch(ctrl, FakeWatchTeam())
        self.assertEqual(ctrl.show_calls, 1)
        self.assertFalse(any(c[:3] == ("set", "-g", "@rate") for c in ctrl.set_calls))
        self.assertTrue(any(c[:2] == ("set", "-p") and "@doing" in c for c in ctrl.set_calls))
        self.assertTrue(wrote)



class LeakedKey(unittest.TestCase):
    """The steps in the agents' instructions get a key out of history (no agents are run)."""
    KEY = "not-a-real-key-0123456789"

    def leaks(self, e, rev):
        return self.KEY in e.sh("git", "log", "-p", "-m", rev).stdout

    def commit(self, e, name, text, msg):
        with open(os.path.join(e.repo, name), "w") as f:
            f.write(text)
        e.sh("git", "add", name)
        e.sh("git", "commit", "-qm", msg)

    def test_builder_steps_and_batch_rebuild(self):
        with Env() as e:
            e.git_repo(ITEMS)
            e.sh("git", "switch", "-qc", "team/c1-001", "main")
            self.commit(e, "a.txt", f"work\n{self.KEY}\n", "add")
            self.commit(e, "a.txt", "work\n", "a later commit removes it")
            e.sh("git", "switch", "-qc", "team/c1-002", "main")
            self.commit(e, "b.txt", "other\n", "b")
            e.sh("git", "switch", "-q", "team/batch")
            for i in ("c1-001", "c1-002"):
                e.sh("git", "merge", "-q", "--no-ff", "--no-edit", f"team/{i}")
            self.assertTrue(self.leaks(e, "team/batch"))
            # the integrator: rebuild the batch without the item
            e.sh("git", "switch", "-q", "-C", "team/batch", "main")
            e.sh("git", "merge", "-q", "--no-ff", "--no-edit", "team/c1-002")
            self.assertFalse(self.leaks(e, "team/batch"))
            # the author: squash it out
            e.sh("git", "switch", "-q", "team/c1-001")
            e.sh("git", "rebase", "-q", "main")
            self.assertTrue(self.leaks(e, "team/c1-001"))
            e.sh("git", "reset", "-q", "--soft", "main")
            e.sh("git", "commit", "-qm", "feat(c1-001): work")
            self.assertFalse(self.leaks(e, "team/c1-001"))
            self.assertEqual(e.read(e.repo, "a.txt"), "work\n")


if __name__ == "__main__":
    unittest.main()
