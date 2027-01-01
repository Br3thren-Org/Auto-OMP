"""What the agents' commands do that no other test covers: output cut short, places and files with odd names."""
import ast
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ROOT, WINDOWS, Env, TeamCase, fake_program, held, item, linux, real, users_of  # noqa: E402


class Agents(TeamCase, unittest.TestCase):
    def test_a_reader_that_stops_early_is_no_error(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        ready = os.path.join(e.repo, ".git/auto-team/ready")
        for n in range(3000):  # more than a pipe holds
            with open(f"{ready}/{10**18 + n}-x-{n}", "w") as f:
                f.write(f"item: x-{n}\ncoder: coder1\nbranch: team/x-{n}\ncommit: abc\n\nnote\n")
        r = e.sh("bash", "-c", '"$0" queue | head -1', e.T, cwd=e.repo)
        self.assertTrue(r.stdout.startswith("[fast] item: x-0 "), r.stdout)
        self.assertEqual(r.stderr, "")

    def test_a_team_recorded_in_a_c_locale_is_found(self):
        e = self.team("coder1 | builder | core | Coder\n", [item(1, "ui"), item(2, "core")])
        f = os.path.join(e.home, ".omp/auto-team/app.team")
        os.rename(os.path.join(e.home, ".omp/auto-team/app/roster"), os.path.join(e.home, "röster"))
        text = re.sub(r"(?m)^ROSTER=.*$", lambda _: f"ROSTER=$'{e.home}/r\\303\\266ster'", e.read(f))
        with open(f, "w") as out:
            out.write(text)
        self.assertIn("your lanes, in order: core", self.run_as(e, "coder1", "todo").stdout)

    def test_a_note_may_hold_lines_like_the_entrys_own(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core", " [stack]")])
        board = os.path.join(e.repo, ".git/auto-team")
        os.makedirs(f"{board}/reviewing/c1-001")
        for path, text in (("ready/1000000000000000000-c1-001", "item: c1-001\ncoder: coder1\nbranch: team/c1-001\ncommit: abc\n\nitem: another\n"),
                           ("reviewing/c1-001/owner", "coder2\n")):
            with open(f"{board}/{path}", "w") as f:
                f.write(text)
        self.assertEqual(self.run_as(e, "lead", "queue").stdout,
                         "[live] item: c1-001 coder: coder1 branch: team/c1-001 commit: abc [being reviewed]\n")
        self.assertIn("c1-001       UNFINISHED REVIEW", self.run_as(e, "coder2", "mine").stdout)

    def test_the_last_number_of_a_setting_counts(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n@area-cap 1\n@area-cap none\n",
                      [item(1, "core"), item(2, "core")])
        self.run_as(e, "coder1", "claim", "c1-001")
        self.assertIn("areas at the cap of 1: core", self.run_as(e, "coder2", "todo").stdout)

    def test_an_error_does_not_swallow_what_was_said_before_it(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c x && git commit -q --allow-empty -m x && git switch -q team/batch && git merge -q --no-ff -m 'Merge x' x")
        os.mkdir(os.path.join(e.repo, ".git/auto-team/ready/1-x"))  # not an entry: reading it fails
        r = self.run_as(e, "lead", "queue")
        self.assertEqual((r.returncode, r.stdout), (1, "team/batch: 1 items, open 0m\n"))
        self.assertRegex(r.stderr, r"\Aauto-team: .*(Is a directory|Permission denied).*\n\Z")
        cannot, why = ("1</dev/null", "Bad file descriptor") if WINDOWS else (">/dev/full", "No space left")  # there only Git's own programs know /dev/full
        r = e.sh("bash", "-c", f'"$0" claims {cannot}', e.T, check=False)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stderr, rf"\Aauto-team: .*{why}.*\n\Z")

    def test_a_repository_with_an_odd_name_in_a_latin1_locale(self):
        e = Env()
        self.addCleanup(e.__exit__)
        locales = os.path.join(e.tmp, "locales")
        os.mkdir(locales)
        if not shutil.which("localedef") or subprocess.run(["localedef", "-i", "en_US", "-f", "ISO-8859-1", f"{locales}/latin1"],
                                                           capture_output=True).returncode:
            self.skipTest("localedef cannot make an ISO-8859-1 locale here")
        e.repo = os.path.join(e.home, "äpp")
        os.mkdir(e.repo)
        e.git_repo([item(1, "core")])
        board = os.path.join(e.repo, ".git/auto-team")
        os.makedirs(f"{board}/claims/c1-001")
        os.mkdir(f"{board}/ready")
        for path, text in (("claims/c1-001/owner", "coder1\n"), ("ready/1-c1-001", "item: c1-001\ncoder: coder1\nbranch: b\ncommit: abc\n")):
            with open(f"{board}/{path}", "w") as f:
                f.write(text)
        latin1 = {"LOCPATH": locales, "LC_ALL": "latin1"}
        self.assertIn("c1-001       coder1", self.run_as(e, "lead", "claims", **latin1).stdout)
        self.assertIn("[fast] item: c1-001 ", self.run_as(e, "lead", "queue", **latin1).stdout)

    def test_next_before_anything_was_ever_queued(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        os.rmdir(os.path.join(e.repo, ".git/auto-team/ready"))
        r = self.run_as(e, "lead", "next")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "review queue is empty: T todo lists what you can claim\n", ""))

    def test_an_audit_lists_the_newest_60_commits(self):
        e = self.team("eyes | auditor | * | Looks back\n", [item(1, "core")])
        with open(os.path.join(e.repo, ".git/auto-team/audit-eyes.sha"), "w") as f:
            f.write(e.sh("git", "rev-parse", "main").stdout)
        e.sh("bash", "-c", "for n in {1..65}; do git commit -q --allow-empty -m \"n $n\"; done; git update-ref refs/heads/main HEAD")
        r = self.run_as(e, "eyes", "audit")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(re.findall(r"(?m)^\w+ n (\d+)$", r.stdout), [str(n) for n in range(65, 5, -1)])

    def test_one_item_goes_to_one_agent_whichever_program_asks(self):
        e = self.team("".join(f"c{n} | builder | * | Coder\n" for n in range(6)), [item(1, "core")])
        old = os.environ.get("OLD_TEAM")  # an older checkout's auto-team.sh, for the time both are in use
        for _ in range(8):
            ps = [subprocess.Popen([old if old and n % 2 else e.T, "claim", "c1-001"], cwd=f"{e.repo}-c{n}",
                                   env=e.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in range(6)]
            won = [n for n, p in enumerate(ps) if "claimed c1-001\n" in p.communicate()[0]]
            self.assertEqual(len(won), 1)
            self.assertEqual(self.owner(e, "c1-001"), f"c{won[0]}")
            self.run_as(e, "c0", "release", "c1-001")

    @linux("arguments that are no text; Windows' are always text")
    def test_a_message_arrives_as_it_was_sent(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        said = b"50% \\n 'it' \xc3\xbc \xff\n  end"
        for locale in ("C", "C.UTF-8"):
            subprocess.run([f"{e.scripts}/auto-team.sh", "tell", "coder1", said], cwd=e.repo, env={**e.env, "LC_ALL": locale}, check=True, capture_output=True)
            got = subprocess.run([f"{e.scripts}/auto-team.sh", "inbox"], cwd=f"{e.repo}-coder1", env={**e.env, "LC_ALL": locale}, capture_output=True).stdout
            self.assertEqual(got.split(b"\n", 1)[1], said + b"\n\n")

    def test_every_message_arrives_once_whichever_programs_send_and_read(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core")])
        new = e.T
        programs = (new, os.environ.get("OLD_TEAM") or new)
        send = 'for i in {1..8}; do "$0" tell coder1 "message $1-$i" >/dev/null || exit; done'
        # The second of two readers may find the inbox gone: bash's then shows cat's error, with status 0.
        read = 'for i in {1..12}; do "$0" inbox || exit; done'
        ps = [subprocess.Popen(["bash", "-c", what, t, str(n)], cwd=cwd, env=e.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
              for n, (what, t, cwd) in enumerate([(send, t, d) for t in programs for d in (e.repo, f"{e.repo}-coder2")] +
                                                 [(read, t, f"{e.repo}-coder1") for t in programs])]
        got = "".join(p.communicate()[0] for p in ps)
        self.assertEqual([p.returncode for p in ps], [0] * 6)
        got += self.run_as(e, "coder1", "inbox").stdout
        self.assertEqual(sorted(re.findall(r"(?m)^message (\S+)$", got)), sorted(f"{n}-{i}" for n in range(4) for i in range(1, 9)))

    def test_an_id_is_the_whole_id(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        self.granted(e, "coder1", "c1-001")
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m x", cwd=f"{e.repo}-coder1")
        self.run_as(e, "coder1", "submit", "c1-001", "done")
        r = self.run_as(e, "lead", "accept", "001")
        self.assertEqual((r.returncode, r.stderr), (1, "auto-team: 001 is not in the review queue\n"))
        self.assertEqual(self.owner(e, "c1-001"), "coder1")
        # Nor does handing in an item called 001 take c1-001 off the queue.
        e.sh("bash", "-c", "git switch -q -c team/001 main && git commit -q --allow-empty -m x", cwd=f"{e.repo}-coder1")
        self.assertEqual(self.run_as(e, "coder1", "submit", "001", "done").returncode, 0)
        self.assertEqual(re.findall(r"item: (\S+)", self.run_as(e, "lead", "queue").stdout), ["c1-001", "001"])

    def test_a_rejection_without_a_reason_says_first_that_the_item_is_not_queued(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        r = self.run_as(e, "lead", "reject", "c1-001")
        self.assertEqual((r.returncode, r.stderr), (1, "auto-team: c1-001 is not in the review queue\n"))

    def test_whoever_looks_at_the_queue_sees_whole_entries(self):
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core")])
        ready, seen, done = os.path.join(e.repo, ".git/auto-team/ready"), set(), threading.Event()
        note = "branch: a line of the note\ncommit: another\n" + "more\n" * 5000
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m x", cwd=f"{e.repo}-coder1")

        def look():
            while not done.is_set():
                found = os.listdir(ready)
                if not found:
                    seen.add("nothing")
                for name in found:
                    try:
                        with open(os.path.join(ready, name)) as f:
                            seen.add(f.read())
                    except FileNotFoundError:  # replaced since
                        pass
        self.assertEqual(self.run_as(e, "coder1", "submit", "c1-001", note).returncode, 0)
        looker = threading.Thread(target=look)
        looker.start()
        try:
            for _ in range(5):
                self.assertEqual(self.run_as(e, "coder1", "submit", "c1-001", note).returncode, 0)
            self.run_as(e, "coder2", "review")
            e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=f"{e.repo}-coder2")
            self.assertEqual(self.run_as(e, "coder2", "reviewed", "c1-001", "fine").returncode, 0)
        finally:
            done.set()
            looker.join()
        commit = e.sh("git", "rev-parse", "--short", "team/c1-001").stdout
        whole = f"item: c1-001\ncoder: coder1\nbranch: team/c1-001\ncommit: {commit}\n{note}\n"
        reviewed = whole.replace("team/", "review/") + "\nreviewed-by: coder2\nfine\n"
        self.assertEqual({s[:200] for s in seen - {whole, reviewed}}, set())
        self.assertEqual([e.read(ready, n) for n in os.listdir(ready)], [reviewed])

    def under_review(self):
        """A team where coder2 is about to hand in its review of coder1's c1-001, and the board's directory."""
        e = self.team("coder1 | builder | * | Coder\ncoder2 | builder | * | Coder\n", [item(1, "core")])
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m x", cwd=f"{e.repo}-coder1")
        self.assertEqual(self.run_as(e, "coder1", "submit", "c1-001", "one").returncode, 0)
        self.assertIn("reviewing c1-001", self.run_as(e, "coder2", "review").stdout)
        e.sh("git", "switch", "-q", "-c", "review/c1-001", "team/c1-001", cwd=f"{e.repo}-coder2")
        return e, os.path.join(e.repo, ".git/auto-team")

    def test_a_review_does_not_count_for_what_was_submitted_meanwhile(self):
        e, board = self.under_review()
        # coder1 submits again while reviewed looks whether everything is committed.
        os.mkdir(f"{e.tmp}/bin")
        fake_program(f"{e.tmp}/bin/git", f'#!/bin/bash\nif [[ $1 == status && ! -e {e.tmp}/once ]]; then\n  touch {e.tmp}/once\n'
                     f'  (cd {e.repo}-coder1 && {e.T} submit c1-001 two) >/dev/null || exit 9\nfi\n'
                     f'exec {real("git")} "$@"\n')
        r = self.run_as(e, "coder2", "reviewed", "c1-001", "fine", PATH=f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "auto-team: c1-001 is not in the review queue\n"))
        commit = e.sh("git", "rev-parse", "--short", "team/c1-001").stdout
        self.assertEqual([e.read(board, "ready", n) for n in os.listdir(f"{board}/ready")],
                         [f"item: c1-001\ncoder: coder1\nbranch: team/c1-001\ncommit: {commit}\ntwo\n"])
        self.assertEqual(e.read(board, "reviewing/c1-001/owner"), "coder2\n")
        self.assertNotIn("reviewed c1-001", e.read(board, "log"))

    def test_a_removed_entry_does_not_come_back(self):
        # Whoever marks an entry or takes one away holds the board's lock, so neither happens within the other.
        for who, *command in (("coder2", "reviewed", "c1-001", "fine"), ("coder1", "submit", "c1-001", "two"), ("lead", "accept", "c1-001")):
            with self.subTest(command[0]):
                e, board = self.under_review()
                with held(f"{board}/.lock"):
                    p = subprocess.Popen([e.T, *command], cwd=e.repo if who == "lead" else f"{e.repo}-{who}", env=e.env,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    self.addCleanup(p.communicate)
                    if WINDOWS:  # who has the file open that this test has locked waits for the lock
                        e.until(lambda: users_of(f"{board}/.lock") - {os.getpid()} or p.poll() is not None, 60, "the command to reach the lock")
                    else:
                        e.until(lambda: re.search(rf"-> FLOCK .* {p.pid} ", e.read("/proc/locks")) or p.poll() is not None, 60, "the command to reach the lock")
                    self.assertIsNone(p.poll(), "it did not wait for the lock")
                    entries = os.listdir(f"{board}/ready")
                    self.assertEqual(len(entries), 1)
                    if command[0] == "reviewed":
                        os.remove(f"{board}/ready/{entries[0]}")
                out, err = p.communicate(timeout=60)
                if command[0] == "reviewed":
                    self.assertEqual((p.returncode, out, err), (1, "", "auto-team: c1-001 is not in the review queue\n"))
                    self.assertEqual(os.listdir(f"{board}/ready"), [])
                else:
                    self.assertEqual((p.returncode, err), (0, ""))

    def test_a_claim_without_a_recorded_team_shows_the_item(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        os.remove(os.path.join(e.home, ".omp/auto-team/app.team"))
        r = self.run_as(e, "coder1", "claim", "c1-001")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("Item 1 — works", r.stdout)

    @linux("it names its process through /proc; tests/windows has its own")
    def test_work_for_another_model_ends_the_session(self):
        e = self.team("coder1 | builder | * | Coder\n@model fast fake/fast\n@model strong fake/strong\n"
                      "@route builder fast\n@route size:S strong\n", [item(1, "core")])
        self.run_as(e, "lead", "tell", "coder1", "hello")
        run, out = f"{e.runs}/omp-app-coder1", f"{e.tmp}/out"
        for end, text in (("route", "fake/old\tfast\t@route builder\tfake/old\n"), ("started", "")):
            with open(f"{run}.{end}", "w") as f:
                f.write(text)
        # Two processes called omp, one above the other, as omp and its helpers are. The upper one reads the commands'
        # output to its end and stays: whatever ends the session later must not hold that output open. A TERM that
        # comes before the output is written counts only then, however long the commands take.
        named = "import subprocess, sys, time\nopen('/proc/self/comm', 'w').write('omp')\n"
        lower = e.write("lower.py", named + "subprocess.run(['bash', '-c', '\"$0\" inbox; echo \"= $?\"; \"$0\" claim c1-001; echo \"= $?\"', sys.argv[1]])\n")
        upper = e.write("upper.py", named + "import os, signal\ncame = []\nsignal.signal(signal.SIGTERM, lambda *_: came.append(1))\n"
                                            "said = subprocess.run([sys.executable, *sys.argv[1:3]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout\n"
                                            "open(sys.argv[3], 'wb').write(said)\nsignal.signal(signal.SIGTERM, signal.SIG_DFL)\n"
                                            "if came:\n    os.kill(os.getpid(), signal.SIGTERM)\ntime.sleep(60)\n")
        start = time.monotonic()
        p = subprocess.Popen([sys.executable, upper, lower, f"{e.scripts}/auto-team.sh", out], cwd=f"{e.repo}-coder1", env=e.env)
        self.addCleanup(p.kill)
        self.assertEqual(p.wait(timeout=40), -signal.SIGTERM)
        self.assertGreater(time.monotonic() - start, 5)
        ends = "This session ends in 5 s; a fresh one starts from your role goal (your claims, branches and inbox carry over). Start nothing new now.\n= 0\n"
        self.assertRegex(e.read(out), r"\AThis work is routed to fake/fast \(@route builder\); this session runs on fake/old\.\n" + re.escape(ends) +
                         r"claimed c1-001\nNext: git switch -c team/c1-001 main .*\n"
                         r"This work is routed to fake/strong \(@route size:S \(c1-001\)\); this session runs on fake/old\.\n" + re.escape(ends) + r"\Z")
        self.assertEqual((e.read(f"{run}.ending"), e.read(f"{run}.rerouted")), (f"{p.pid}\n", "fake/strong\n"))
        self.assertFalse(os.path.exists(f"{run}.started"))
        # The next session finds the message, and is not ended for the same model again.
        self.assertRegex(self.run_as(e, "coder1", "inbox").stdout, r"\A## from tester \(.*\)\nhello\n\n\Z")

    def rejected(self, e):
        """coder1's c1-001, handed in, and a command that rejects it."""
        d = f"{e.repo}-coder1"
        self.run_as(e, "coder1", "claim", "c1-001")
        e.sh("bash", "-c", "git switch -q -c team/c1-001 main && git commit -q --allow-empty -m 1", cwd=d)
        self.assertIn("submitted c1-001", self.run_as(e, "coder1", "submit", "c1-001", "done").stdout)
        return [e.T, "reject", "c1-001", "it does not work"]

    @linux("it names its process through /proc")
    def test_a_rejection_between_inbox_and_mine_ends_the_session_too(self):
        e = self.team("coder1 | builder | * | Coder\n@model fast fake/fast\n@model strong fake/strong\n@route builder fast\n", [item(1, "core")])
        reject, run, out = self.rejected(e), f"{e.runs}/omp-app-coder1", f"{e.tmp}/out"
        for end, text in (("route", "fake/fast\tfast\t@route builder\tfake/fast\n"), ("started", "")):
            with open(f"{run}.{end}", "w") as f:
                f.write(text)
        session = e.write("session.py", "import signal, subprocess, sys, time\nopen('/proc/self/comm', 'w').write('omp')\ncame = []\n"
                                        "signal.signal(signal.SIGTERM, lambda *_: came.append(1))\nT, repo, out = sys.argv[1:4]\n"
                                        "say = lambda *a, **k: subprocess.run(a, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **k).stdout\n"
                                        "said = say(T, 'inbox'), say(*sys.argv[4:], cwd=repo), say(T, 'mine')\nopen(out, 'w').write('= '.join(said))\n"
                                        "while not came:\n    time.sleep(0.1)\n")
        p = subprocess.Popen([sys.executable, session, e.T, e.repo, out, *reject], cwd=f"{e.repo}-coder1", env=e.env)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        e.until(lambda: e.read(out), 40, "the session's commands")
        self.assertRegex(e.read(out), r"\A\(no messages\)\n= c1-001 rejected\n= This work is routed to fake/strong \(escalated: c1-001 was rejected 1x\); "
                                      r"this session runs on fake/fast\.\nThis session ends in 5 s; .*\n\Z")
        self.assertEqual(p.wait(timeout=40), 0)
        # The next session finds the reason.
        self.assertEqual(self.run_as(e, "coder1", "inbox").stdout, "## c1-001 rejected\nit does not work\n\n")

    def test_mine_looks_at_the_inbox_after_the_claims(self):
        """The other way round, a rejection that comes between the two would show its item as in progress and not its message."""
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        reject = self.rejected(e)
        code = ("import subprocess, sys\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import agents\nclaims = agents.Board.claims\n"
                "def first(board):\n    subprocess.run(sys.argv[3:], cwd=sys.argv[2], check=True, stdout=subprocess.DEVNULL)\n    return claims(board)\n"
                "agents.Board.claims = first\nagents.mine()\n")
        said = e.sh(sys.executable, "-B", "-X", "utf8", "-c", code, e.scripts, e.repo, *reject, cwd=f"{e.repo}-coder1").stdout
        self.assertEqual(said, "c1-001       IN PROGRESS: finish it on branch team/c1-001\nyou have unread messages: T inbox first\n")

    def test_mine_names_unread_messages_and_leaves_them(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        reject, mine = self.rejected(e), "c1-001       IN PROGRESS: finish it on branch team/c1-001\n"
        e.sh(*reject)
        for _ in range(2):
            self.assertEqual(self.run_as(e, "coder1", "mine").stdout, mine + "you have unread messages: T inbox first\n")
        self.assertEqual(self.run_as(e, "coder1", "inbox").stdout, "## c1-001 rejected\nit does not work\n\n")
        self.assertEqual(self.run_as(e, "coder1", "mine").stdout, mine)
        self.assertEqual(self.run_as(e, "lead", "mine").stdout, "(no claims: T todo)\n")

    @linux("it names its process through /proc; tests/windows has its own")
    def test_the_number_of_a_session_that_has_ended_means_nothing_to_the_next(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Lands\n", [item(1, "core")])
        e.sh("bash", "-c", 'git switch -q -c team/c1-001 main && git commit -q --allow-empty -m 1 && "$0" submit c1-001 x', e.T, cwd=f"{e.repo}-coder1")
        session = e.write("session.py", "import os, subprocess, sys\nopen('/proc/self/comm', 'w').write('omp')\nopen(sys.argv[1], 'w').write(f'{os.getpid()}\\n')\n"
                                        "subprocess.run(sys.argv[2:], check=True)\n")
        run = f"{e.runs}/omp-app-keeper"
        for running, said in ((False, "This session is ending"), (True, "you are reviewing c1-001")):  # its runner writes .started before each session
            with self.subTest(running=running):
                if running:
                    open(f"{run}.started", "w").close()
                elif os.path.exists(f"{run}.started"):
                    os.remove(f"{run}.started")
                self.assertIn(said, e.sh(sys.executable, session, f"{run}.ending", e.T, "review", cwd=f"{e.repo}-keeper").stdout)

    @linux("a signal only Linux has")
    def test_a_wait_that_is_interrupted_says_nothing(self):
        e = self.team("coder1 | builder | * | Coder\n", ["c1-001 (core, S, P0) [tester]: One — works"])
        p = subprocess.Popen([f"{e.scripts}/auto-team.sh", "wait"], cwd=f"{e.repo}-coder1", env=e.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(p.kill)
        with self.assertRaises(subprocess.TimeoutExpired):  # nothing to do for a builder: it waits
            p.wait(2)
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.communicate(timeout=5), (b"", b""))

    def test_a_wait_finds_what_comes_to_main_meanwhile(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        first = e.sh("git", "rev-parse", "main").stdout.strip()
        e.sh("bash", "-c", "git rm -rq docs && git commit -qm none && git update-ref refs/heads/main HEAD")
        for limit in ("", "60"):  # an empty one is none: the wait is as long as without it
            with self.subTest(limit=limit):
                p = subprocess.Popen([e.T, "wait"], cwd=f"{e.repo}-coder1", env={**e.env, "AUTO_TEAM_WAIT": limit},
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.addCleanup(p.communicate)
                self.addCleanup(p.kill)
                with self.assertRaises(subprocess.TimeoutExpired):  # without a backlog there is nothing to say, and no error
                    p.wait(2)
        e.sh("git", "update-ref", "refs/heads/main", first)
        self.assertEqual((*p.communicate(timeout=40), p.returncode), ("1 item(s) can be claimed: T todo\n", "", 0))

    def test_a_wait_in_a_subdirectory_sees_the_backlog(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Fast lane\n", [item(1, "core", " [stack]"), item(2, "core")])
        self.granted(e, "coder1", "c1-001")
        with open(os.path.join(e.repo, ".git/auto-team/ready/1000000000000000000-c1-001"), "w") as f:
            f.write("item: c1-001\ncoder: coder1\nbranch: review/c1-001\ncommit: abc\n\nnote\n\nreviewed-by: coder1\nfine\n")
        open_item = "1 item(s) can be claimed: T todo\n"
        for who, says in (("coder1", open_item), ("lead", "items are waiting in the queue: T queue\n"),
                          ("keeper", open_item)):  # nothing to land: the queued item is a live one
            with self.subTest(who=who):
                below = os.path.join(e.repo if who == "lead" else f"{e.repo}-{who}", "below")
                os.mkdir(below)
                r = e.sh(e.T, "wait", cwd=below, check=False, AUTO_TEAM_WAIT="0")
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, says, ""))

    def test_a_wait_reads_a_backlog_again_that_could_not_be_read(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        os.mkdir(f"{e.tmp}/bin")
        fake_program(os.path.join(e.tmp, "bin/git"), f'#!/bin/bash\nif [[ $1 == show && ! -e {e.tmp}/once ]]; then touch {e.tmp}/once; exit 128; fi\n'
                                    f'exec {real("git")} "$@"\n')
        # The program itself, with pauses that take no time and end the test after the second.
        code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom autoteam import agents\n"
                "pauses = iter((15, 15))\ntime.sleep = lambda s: next(pauses)\nagents.wait()\n")
        r = e.sh(sys.executable, "-B", "-X", "utf8", "-c", code, e.scripts, cwd=f"{e.repo}-coder1", check=False, PATH=f"{e.tmp}/bin{os.pathsep}{e.env['PATH']}")
        self.assertTrue(os.path.exists(f"{e.tmp}/once"))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "1 item(s) can be claimed: T todo\n", ""))

    def test_a_wait_for_no_number_of_seconds_is_refused(self):
        e = self.team("coder1 | builder | * | Coder\n", [item(1, "core")])
        for limit in ("abc", "5m", "1.5"):
            with self.subTest(limit=limit):
                r = self.run_as(e, "coder1", "wait", AUTO_TEAM_WAIT=limit)
                self.assertEqual((r.returncode, r.stdout, r.stderr),
                                 (1, "", f"auto-team: AUTO_TEAM_WAIT is '{limit}', but it takes a whole number of seconds\n"))

    @linux("Windows has no page check")
    def test_who_is_woken_for_an_item_whose_page_check_could_not_run(self):
        e = self.team("coder1 | builder | * | Coder\nkeeper | gatekeeper | * | Fast lane\n@render true\n@render-paths site\n", [item(1, "core")])
        self.granted(e, "coder1", "c1-001")
        e.sh("bash", "-c", "git switch -q -c review/c1-001 main && mkdir site && echo x >site/a && git add site && git commit -qm x", cwd=f"{e.repo}-coder1")
        board, roster = os.path.join(e.repo, ".git/auto-team"), os.path.join(e.home, ".omp/auto-team/app/roster")
        with open(f"{board}/ready/1000000000000000000-c1-001", "w") as f:
            f.write("item: c1-001\ncoder: coder1\nbranch: review/c1-001\ncommit: abc\n\nnote\n\nreviewed-by: coder1\nfine\n")
        below = f"{e.repo}-keeper/below"  # the roster's paths are the repository's, wherever this is run
        os.mkdir(below)

        def told(paths="site"):
            text = re.sub(r"(?m)^@render-paths .*$", f"@render-paths {paths}", e.read(roster))
            with open(roster, "w") as f:
                f.write(text)
            r = e.sh(f"{e.scripts}/auto-team.sh", "wait", cwd=below, AUTO_TEAM_WAIT="0")
            self.assertEqual(r.stderr, "")
            return r.stdout
        lands, nothing = "reviewed fast-lane items are waiting: T queue, then T land\n", "nothing new after 0s; run T wait again\n"
        self.assertEqual(told(), lands)
        for minutes, says in ((0, nothing), (9, nothing), (11, lands)):  # since the check could not run
            with self.subTest(minutes=minutes):
                with open(f"{board}/render-failed", "w"):
                    pass
                os.utime(f"{board}/render-failed", (time.time() - minutes * 60,) * 2)
                self.assertEqual(told(), says)
        os.utime(f"{board}/render-failed")
        self.assertEqual(told("docs"), lands)  # it needs no check
        self.assertFalse(os.path.exists(f"{board}/refused-render-paths"))
        self.assertEqual(told("../outside"), nothing)  # git cannot tell: then it needs one
        self.assertRegex(e.read(board, "refused-render-paths"), r"\A\d+\n\.\./outside\nfatal: .*outside repository.*\n\Z")

    @linux("it names its process through /proc; tests/windows has its own")
    def test_a_finished_audit_ends_the_session(self):
        e = self.team("eyes | auditor | * | Looks back\n", [item(1, "core")])
        out = f"{e.tmp}/out"
        omp = e.write("omp.py", "import subprocess, sys\nopen('/proc/self/comm', 'w').write('omp')\n"
                                "subprocess.run([sys.argv[1], 'audited'], stdout=open(sys.argv[2], 'w'))\n")
        for fresh, says in (("0", ""), ("1", "This session ends in 20 s; ")):
            subprocess.run([sys.executable, omp, f"{e.scripts}/auto-team.sh", out], cwd=f"{e.repo}-eyes", env={**e.env, "AUTO_TEAM_FRESH": fresh}, check=True)
            self.assertRegex(e.read(out), rf"\Aaudited up to \w+\n{says}" + (r".*\n\Z" if says else r"\Z"))
        self.assertEqual(e.read(e.repo, ".git/auto-team/audit-eyes.sha"), e.sh("git", "rev-parse", "main").stdout)

    def test_a_python_too_old_is_named_in_one_line(self):
        program = os.path.join(ROOT, "autoteam/__main__.py")
        old = "import runpy, sys; sys.version_info = (3, 9, 21, 'final', 0); sys.modules['autoteam'] = None; runpy.run_path(sys.argv[1], run_name='__main__')"
        r = subprocess.run([sys.executable, "-c", old, program], capture_output=True, text=True)  # with None, importing the package fails
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr, f"auto-team: {sys.executable} is Python 3.9.21, and the team's commands need 3.10 or later\n")
        with open(program) as f:
            ast.parse(f.read(), feature_version=(3, 4))  # what an old Python cannot read, it cannot say either


if __name__ == "__main__":
    unittest.main()
