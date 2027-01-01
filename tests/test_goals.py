"""What agents are told to run on an item, from the roster's @fast-gate: that they can type it as it stands, and what of the
rules on the host is this system's own."""
import os
import shlex
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, WINDOWS, TeamCase, item  # noqa: E402

sys.path.insert(0, ROOT)
from autoteam.goals import HOST_RULE  # noqa: E402
from autoteam.roster import Team  # noqa: E402

ODD = """X='a  b' && [ "$X" = "a  b" ] && printf '%s|' "$X" 'it'\\''s' "100%" "$((1 + 1))" 'c:\\d' ü | tr '|' '\\n'; exit 3"""


class Tests(TeamCase, unittest.TestCase):
    def test_make_test_if_the_gate_has_it_else_the_gate(self):
        for gate, told in (("make test", "make test"), ("scripts/scan.sh && make test && npm --prefix web run e2e", "make test"), ("make test; echo", "make test"),
                           ("make test-isolation", "make test-isolation"), ("make tests && true", "bash -c 'make tests && true'"), ("cmake test", "cmake test"),
                           ("make -C web test", "make -C web test"), ("python -m unittest", "python -m unittest"), ("npm  test", "npm  test"),
                           ("CI=1 npm test", "bash -c 'CI=1 npm test'"), ("npm test | tail", "bash -c 'npm test | tail'"), ("pytest -k 'a b'", "bash -c 'pytest -k '\\''a b'\\'''"),
                           ("ls *.py", "bash -c 'ls *.py'"), ("echo $HOME", "bash -c 'echo $HOME'"), ("make  test && true", "make test"),
                           ("source ci.sh", "bash -c 'source ci.sh'"), (". ci.sh", "bash -c '. ci.sh'"), ("time npm test", "bash -c 'time npm test'"),
                           ("./ci.sh", "./ci.sh"), ("timeout 60 npm test", "timeout 60 npm test")):
            with self.subTest(gate):
                self.assertEqual(Team("", "", "", "", fast_gate=gate).tests, told)

    def test_every_text_names_the_teams_own_gate(self):
        crew = "".join(f"{kind[:5]} | {kind} | * | x\n" for kind in ("builder", "reviewer", "auditor", "gatekeeper"))
        e = self.team(crew + "@fast-gate python -m unittest -q\n", [item(1, "core")])
        for who in "tester", "build", "revie", "audit", "gatek":
            goal = e.read(e.home, f".omp/auto-team/app/{who}.md")
            self.assertIn("python -m unittest -q", goal)
            self.assertNotIn("make test", goal)
        self.run_as(e, "build", "claim", "c1-001")
        e.sh("bash", "-c", 'git switch -q -c team/c1-001 main && echo 1 >1 && git add 1 && git commit -qm 1 && "$0" submit c1-001 x', e.T, cwd=e.repo + "-build")
        self.assertIn(" heavy python -m unittest -q must be green", self.run_as(e, "revie", "review").stdout)

    def test_what_they_are_told_runs_the_gate_whole(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        for gate in ODD, "git rev-parse --abbrev-ref HEAD", "echo out; echo err >&2; false":
            with self.subTest(gate):
                plain = e.sh("bash", "-c", gate, cwd=e.repo, check=False)
                told = Team("", "", "", "", fast_gate=gate).tests
                heavy = e.sh("bash", "-c", f"{shlex.quote(e.T)} heavy {told}", cwd=e.repo, check=False)
                self.assertEqual((heavy.returncode, heavy.stdout, heavy.stderr), (plain.returncode, plain.stdout, plain.stderr))

    def test_the_rule_on_the_host_is_this_systems(self):
        theirs, others = ("sudo, su, pkexec", "/etc or /usr"), ("RunAs", "registry", "winget")
        for word in others if WINDOWS else theirs:
            self.assertIn(word, HOST_RULE)
        for word in theirs[1:] + ("SELinux", "podman") if WINDOWS else others:
            self.assertNotIn(word, HOST_RULE)


if __name__ == "__main__":
    unittest.main()
