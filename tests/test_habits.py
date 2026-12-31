"""The reminder card and strict lookups: what a run hands to omp, what a team's roster turns on, and
what omp then does with the two files (the card's extension under node, the redirect's patterns)."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, ROSTER, TESTS, WINDOWS, Env, later  # noqa: E402

ITEMS = [f"c1-00{i} (core, S, P0): Item {i} — works" for i in range(1, 4)]
EXT, STRICT = (os.path.join(ROOT, f).replace(os.sep, "/") for f in ("remind.ts", "strict-lookups.yml"))
OWN = "Use the deploy skill before you touch deploy/.\n"
with open(os.path.join(ROOT, "remind-card.md")) as f:
    GENERAL = f.read().strip()


def node():
    """The node program itself (a version manager's shim needs the real HOME), if it can load TypeScript."""
    p = shutil.which("node")
    r = p and subprocess.run([p, "-p", "process.features.typescript ? process.execPath : ''"], capture_output=True, text=True)
    return r.stdout.strip() if r and r.returncode == 0 else ""


NODE = node()


class Case(unittest.TestCase):
    def env(self, **extra):
        """An Env whose omp writes down how it was started, then is the fake one, idle."""
        e = Env(FAKE_OMP_IDLE="1", **extra)
        e.started = os.path.join(e.tmp, "started")
        if WINDOWS:  # the fake omp there writes it itself
            return e
        os.makedirs(os.path.join(e.tmp, "bin"))
        p = e.write("bin/omp", f"""#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:2] != ["models"]:
    card = os.environ.get("OMP_REMIND_CARD")
    with open({e.started!r}, "a") as f:
        f.write(json.dumps({{"dir": os.path.basename(os.getcwd()), "argv": sys.argv[1:], "every": os.environ.get("OMP_REMIND_EVERY"),
                            "card": open(card).read() if card else None}}) + "\\n")
os.execv({TESTS + "/fakes/omp"!r}, ["omp"] + sys.argv[1:])
""")
        os.chmod(p, 0o755)
        e.env["PATH"] = f"{e.tmp}/bin:{e.env['PATH']}"
        return e

    def starts(self, e, n):
        """How omp was started, once it was n times."""
        read = lambda: [json.loads(l) for l in e.read(e.started).splitlines()]
        e.until(lambda: len(read()) >= n, 30, f"{n} starts of omp")
        return read()

    def values(self, start, flag):
        a = start["argv"]
        got = [a[i + 1] for i, x in enumerate(a[:-1]) if x == flag]
        return got if flag == "--goal" else [f.replace(os.sep, "/") for f in got]  # the others are files


class Solo(Case):
    def test_a_run_without_them_is_as_it_was(self):
        with self.env() as e:
            e.git_repo()
            e.omp("start", e.repo, "Build it")
            s = self.starts(e, 1)[0]
            self.assertEqual((s["card"], s["every"], self.values(s, "-e"), self.values(s, "--config")), (None, None, [], []))
            self.assertEqual(self.values(s, "--goal"), ["Build it"])

    def test_the_general_card_is_in_the_goal_and_repeats(self):
        with self.env() as e:
            e.git_repo()
            e.omp("start", e.repo, "Build it", AUTO_OMP_REMIND="general")
            s = self.starts(e, 1)[0]
            self.assertEqual(self.values(s, "--goal"), ["Build it\n\n" + GENERAL])
            self.assertEqual((s["card"].strip(), s["every"], self.values(s, "-e")), (GENERAL, "15", [EXT]))
            # The same session carried on: the goal is not sent again, the card still repeats.
            e.omp("resume", e.repo)
            s = self.starts(e, 2)[1]
            self.assertIn("--continue", s["argv"])
            self.assertEqual((s["card"].strip(), self.values(s, "-e")), (GENERAL, [EXT]))

    def test_a_card_of_your_own_is_kept_with_the_run(self):
        with self.env() as e:
            e.git_repo()
            e.write("card.md", OWN)
            e.omp("start", e.repo, "Build it", cwd=e.tmp, AUTO_OMP_REMIND="card.md", AUTO_OMP_REMIND_EVERY="7")
            s = self.starts(e, 1)[0]
            self.assertEqual((s["card"], s["every"]), (OWN, "7"))
            self.assertTrue(self.values(s, "--goal")[0].endswith("\n\n" + OWN.strip()))
            os.remove(e.tmp + "/card.md")
            e.omp("resume", e.repo)
            self.assertEqual(self.starts(e, 2)[1]["card"], OWN)

    def test_a_new_start_without_them_drops_them(self):
        with self.env() as e:
            e.git_repo()
            e.omp("start", e.repo, "Build it", AUTO_OMP_REMIND="general", AUTO_OMP_LOOKUPS="strict")
            self.starts(e, 1)
            e.omp("stop", e.repo)
            e.omp("start", e.repo, "Build it")
            s = self.starts(e, 2)[1]
            self.assertEqual((s["card"], self.values(s, "-e"), self.values(s, "--config")), (None, [], []))
            self.assertEqual(self.values(s, "--goal"), ["Build it"])

    def test_strict_lookups_leave_your_overlay_the_last_word(self):
        with self.env() as e:
            e.git_repo()
            mine = e.write("mine.yml", "completion:\n  notify: off\n")
            e.omp("start", e.repo, "Build it", AUTO_OMP_LOOKUPS="strict", AUTO_OMP_CONFIG=mine)
            s = self.starts(e, 1)[0]
            self.assertEqual((self.values(s, "--config"), self.values(s, "-e")), ([STRICT, mine], []))

    def test_what_makes_no_sense_is_refused_and_changes_nothing(self):
        with self.env() as e:
            e.git_repo()
            e.omp("start", e.repo, "Build it")
            self.starts(e, 1)
            e.omp("stop", e.repo)
            blank = e.write("blank.md", " \n\n")
            for bad, said in (({"AUTO_OMP_REMIND": "no-such.md"}, "no-such.md"), ({"AUTO_OMP_REMIND": blank}, "blank.md"),
                              ({"AUTO_OMP_REMIND": e.repo}, "app"), ({"AUTO_OMP_REMIND": "general", "AUTO_OMP_REMIND_EVERY": "0"}, "AUTO_OMP_REMIND_EVERY"),
                              ({"AUTO_OMP_REMIND": "general", "AUTO_OMP_REMIND_EVERY": "often"}, "AUTO_OMP_REMIND_EVERY"),
                              ({"AUTO_OMP_LOOKUPS": "on"}, "AUTO_OMP_LOOKUPS")):
                with self.subTest(bad):
                    r = e.omp("start", e.repo, "Another goal", check=False, **bad)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(said, r.stderr)
                    self.assertEqual(e.read(e.runs, "omp-app.goal.md"), "Build it\n")
            self.assertEqual(len(self.starts(e, 1)), 1)


class Team(Case):
    def roster(self, e, lines, name="roster"):
        return "@" + e.write(name, ROSTER + lines)

    def doctor(self, e, lines):
        r = e.team("doctor", e.repo, self.roster(e, lines), check=False)
        return r.returncode, r.stdout

    def test_the_roster_turns_them_on_for_every_agent(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            os.makedirs(e.repo + "/ops")
            with open(e.repo + "/ops/card.md", "w") as f:
                f.write(OWN)
            e.team("start", e.repo, "The goal", self.roster(e, "@remind ops/card.md  # ours\n@remind-every 5\n@lookups strict\n"),
                   AUTO_OMP_REMIND="general")  # the roster decides, not the shell the team is started from
            got = self.starts(e, 4)
            self.assertEqual(sorted(s["dir"] for s in got), ["app", "app-coder1", "app-coder2", "app-keeper"])
            for s in got:
                self.assertEqual((s["card"], s["every"], self.values(s, "-e")), (OWN, "5", [EXT]))
                self.assertEqual(self.values(s, "--config"), [STRICT, e.home + "/.omp/auto-team/app/omp.yml"])
                goal = self.values(s, "--goal")[0]
                self.assertTrue(goal.startswith("# ROLE: ") and goal.endswith("The goal\n\n" + OWN.strip()), goal[-200:])
            e.team("stop", e.repo)

    def test_a_team_without_the_lines_gets_neither(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "The goal", self.roster(e, "@remind off\n@lookups off\n"), AUTO_OMP_REMIND="general", AUTO_OMP_LOOKUPS="strict")
            for s in self.starts(e, 4):
                self.assertEqual((s["card"], self.values(s, "-e")), (None, []))
                self.assertEqual(self.values(s, "--config"), [e.home + "/.omp/auto-team/app/omp.yml"])
            e.team("stop", e.repo)

    def test_the_architect_gets_them_too(self):
        later("architect: part 2")
        with self.env() as e:
            e.git_repo(ITEMS)
            e.sh("git", "switch", "-q", "main")
            e.team("architect", e.repo, "Prepare it", self.roster(e, "@remind general\n@lookups strict\n"), AUTO_OMP_AGENTS="1")
            s = self.starts(e, 1)[0]
            self.assertEqual((s["card"].strip(), self.values(s, "--config")), (GENERAL, [STRICT]))
            e.team("stop", e.repo)

    def test_doctor_says_what_is_on_and_what_is_wrong(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            rc, out = self.doctor(e, "")
            self.assertNotRegex(out, "remind|lookups")
            rc, out = self.doctor(e, "@remind general\n@lookups strict\n")
            self.assertEqual(rc, 0, out)
            self.assertRegex(out, r"(?m)^ok +reminder: .*general card.* 15 ")
            self.assertRegex(out, r"(?m)^ok +lookups: ")
            with open(e.home + "/card.md", "w") as f:
                f.write(OWN)
            rc, out = self.doctor(e, "@remind ~/card.md\n@remind-every 20\n")
            self.assertEqual(rc, 0, out)
            self.assertRegex(out, rf"(?m)^ok +reminder: {re.escape(e.home)}/card.md .* 20 ")
            for lines, said in (("@remind ops/none.md\n", "ops/none.md"), ("@remind general\n@remind-every 0\n", "@remind-every"),
                                ("@remind general\n@remind-every x\n", "@remind-every"), ("@lookups yes\n", "@lookups")):
                with self.subTest(lines):
                    rc, out = self.doctor(e, lines)
                    self.assertEqual(rc, 1, out)
                    self.assertRegex(out, rf"(?m)^FAIL +.*{re.escape(said)}")
            rc, out = self.doctor(e, "@remind-every 5\n")
            self.assertEqual(rc, 0, out)
            self.assertRegex(out, r"(?m)^warn +reminder: .*@remind")

    def test_a_missing_card_refuses_a_start_by_hand(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            for argv in (("start", e.repo, "The goal"), ("architect", e.repo, "Prepare it")):
                r = e.team(*argv, self.roster(e, "@remind ops/none.md\n"), check=False, AUTO_OMP_AGENTS="1")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("ops/none.md", r.stderr)
                self.assertFalse(os.path.exists(e.home + "/.omp/auto-team/app.team"))
            time.sleep(1)
            self.assertEqual(e.read(e.started), "")

    def test_a_start_without_the_checks_leaves_out_every_setting_that_makes_no_sense(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            r = e.team("start", e.repo, "The goal", self.roster(e, "@remind ops/none.md\n@lookups yes\n"), AUTO_TEAM_PREFLIGHT="0")
            self.assertRegex(r.stdout, r"(?m)^warn +habits: .*ops/none\.md.*@lookups")
            for s in self.starts(e, 4):
                self.assertEqual((s["card"], self.values(s, "--config")), (None, [e.home + "/.omp/auto-team/app/omp.yml"]))
            e.team("stop", e.repo)
            with self.subTest("status"):
                later("status: part 3")
                self.assertNotIn("habits: ", e.team("status", e.repo).stdout)  # nothing runs without it now

    def test_a_wrong_interval_keeps_the_card_at_the_usual_one(self):
        with self.env() as e:
            e.git_repo(ITEMS)
            e.team("start", e.repo, "The goal", self.roster(e, "@remind general\n@remind-every often\n"), AUTO_TEAM_PREFLIGHT="0")
            for s in self.starts(e, 4):
                self.assertEqual((s["card"].strip(), s["every"]), (GENERAL, "15"))
            with self.subTest("status"):
                later("status: part 3")
                self.assertRegex(e.team("status", e.repo).stdout, r"problem: .*habits: .*@remind-every")
            e.team("stop", e.repo)


@unittest.skipUnless(NODE, "needs a node that loads TypeScript to run the card's extension")
class Extension(unittest.TestCase):
    def play(self, events, every="3"):
        """What each event returned, from the extension loaded as omp loads it."""
        js = """const { default: load } = await import(process.argv[1]);
const on = {}; load({ on: (k, f) => { on[k] = f; } });
console.log(JSON.stringify(process.argv[2].split(" ").map(k => on[k]({})?.additionalContext ?? null)));"""
        with Env() as e:
            card = e.write("card.md", OWN)
            r = e.sh(NODE, "--no-warnings", "--input-type=module", "-e", js, EXT, " ".join(events), OMP_REMIND_CARD=card, OMP_REMIND_EVERY=every)
        return json.loads(r.stdout)

    def test_the_card_comes_with_every_nth_result(self):
        got = self.play(["agent_start"] + ["tool_result"] * 7)
        self.assertEqual([i for i, x in enumerate(got) if x], [3, 6])
        self.assertIn(OWN.strip(), got[3])

    def test_the_count_starts_again_when_the_goal_was_just_sent(self):
        got = self.play(["agent_start", "tool_result", "tool_result", "agent_start", "tool_result", "tool_result", "tool_result"])
        self.assertEqual([i for i, x in enumerate(got) if x], [6])


class Redirect(unittest.TestCase):
    def test_what_is_redirected_and_what_is_not(self):
        with open(STRICT) as f:
            rules = re.findall(r"- pattern: '([^']+)'\n\s+tool: (\w+)", f.read())
        to = lambda c: next((tool for p, tool in rules if re.search(p, c)), None)
        for command, tool in (("cat a.py", "read"), ("cd src && sed -n '1,80p' a.py", "read"), ("tail -20 a.log", "read"), ("nl -ba a.py", "read"),
                              ("rg -n foo src | head -50", "grep"), ("cd /x; grep -rn foo .", "grep"), ("ls docs", "glob"), ("find . -name '*.py'", "glob"),
                              ("ls", "glob"),
                              ("cat >a.txt <<'EOF'\nx\nEOF", None), ("cat a b > c", None), ("sed -i s/a/b/ a.py", None), ("git grep foo", None),
                              ("make test 2>&1 | tail -5", None), ("npm run lsp", None), ("git status --short", None), ("lsof -i", None)):
            with self.subTest(command):
                self.assertEqual(to(command), tool)


if __name__ == "__main__":
    unittest.main()
