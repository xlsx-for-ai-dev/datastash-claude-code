#!/usr/bin/env python3
"""XLI-1209 (XLI-1183d2; plan ops/plans/xli-1183-plan.md v8, section 1183d2 and PC, rulings R2, B7, N2): `dds step CARD STEP --said "COMMAND"`.
Written blind from the card. The command text is shlex-split and run with shell off in the git top level; no clear call is made; the run
never counts as a step ("said: this run never counts as a step" is printed); a said row (PC) is posted: said true, cards, step, repo
(the cached list's repo, else null), pr null, sha null, command_sha256 (64 hex of the command text, never the text), exit_code,
output_sha256, started, ended. No argv, no command text and no output text is posted. Exits: 0 the command exited 0 and the post was
accepted, 2 the command exited non-zero (post accepted), 5 it ran but the post failed (record kept), 5 also when the command failed AND
the post failed (N2). Unreachable: the command still runs, the record is kept and `dds step --replay` posts it like d1's records.
Only HTTP is faked (ds.http, via d1's StepBase); the command is a real child process (d1's child script).
Assumption the plan does not fix: the kept said record is a stepcmd-run-*.json file (d1's name) and its replay posts a said row.
Run: python3 -m pytest -q test/test_xli1183d2_said.py"""
import json
import os
import shlex
import sys
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1183d1_step as d1  # noqa: E402  (its StepBase fakes the api seam; its own tests are not re-collected)
from test_status import ds  # noqa: E402

ROWS, CLEAR, FACTS, WB, REPO, PY, ISO, sha = d1.ROWS, d1.CLEAR, d1.FACTS, d1.WB, d1.REPO, d1.PY, d1.ISO, d1.sha
SAID_KEYS = {"said", "cards", "step", "repo", "pr", "sha", "command_sha256", "exit_code", "output_sha256", "started", "ended"}
SAID_NOTE = "said: this run never counts as a step"
SECRET = "zq-said-out-secret-9921"


def refuse(body):
    return {"row_results": [{"index": 0, "outcome": "refused", "reason": "not_allowed"}]}


def boom(body):
    raise ds.ApiError(500, {"error": "server_error"})


class SaidBase(d1.StepBase):
    def command(self, code=0, say=SECRET, *extra):
        """The command text the person types after --said (real quoting)."""
        return shlex.join([PY, self.child, self.out, str(code), say, ds.STATE, *extra])

    def said(self, command, card="XLI-77", step="close"):
        rc, text = self.run_step(card, step, "--said", command)
        return rc, text, self.ran()

    def only_post(self):
        posts = self.posts()
        self.assertEqual(len(posts), 1, "exactly one fact is posted")
        return posts[0]


class Row(SaidBase):
    def test_the_post_is_a_said_row_per_the_contract(self):
        self.prime()
        cmd = self.command(0, SECRET)
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "the command never ran")
        calls = self.of(ROWS)
        self.assertEqual(len(calls), 1)
        b = calls[0]["body"]
        self.assertEqual((b["workbook_id"], b["tab"], b["key"]), (WB, FACTS, "key"))
        self.assertEqual(calls[0]["key"], "ldgr_ag_test")
        r = self.only_post()
        self.assertEqual(set(r), SAID_KEYS, "exactly the said row of the post contract")
        self.assertIs(r["said"], True)
        self.assertEqual((r["cards"], r["step"], r["repo"]), (["XLI-77"], "close", REPO))
        self.assertIsNone(r["pr"])
        self.assertIsNone(r["sha"])
        self.assertEqual(r["command_sha256"], sha(cmd))
        self.assertIs(type(r["exit_code"]), int)
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["output_sha256"], sha(SECRET + "\n"))
        self.assertRegex(r["started"], ISO)
        self.assertRegex(r["ended"], ISO)

    def test_repo_is_null_when_no_list_is_cached(self):
        rc, text, saw = self.said(self.command())
        self.assertEqual(rc, 0, text)
        r = self.only_post()
        self.assertIn("repo", r)
        self.assertIsNone(r["repo"])
        self.assertIs(r["said"], True)

    def test_a_failing_command_posts_its_exit_code(self):
        rc, text, saw = self.said(self.command(3))
        self.assertEqual(rc, 2, text)
        r = self.only_post()
        self.assertIs(r["said"], True)
        self.assertEqual(r["exit_code"], 3)

    def test_no_command_text_argv_or_output_leaves_the_computer(self):
        cmd = self.command(0, SECRET, "extra-arg-7731")
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 0, text)
        r = self.only_post()
        self.assertNotIn("argv", r)
        body = json.dumps([q["body"] for q in self.of(ROWS)])
        for leak in (cmd, self.child, "extra-arg-7731", SECRET, PY, "child.py"):
            self.assertNotIn(leak, body, f"{leak!r} was posted")
        for q in self.reqs:
            self.assertNotIn(SECRET, json.dumps(q["body"]), "output text went out in some request")
            self.assertNotIn("extra-arg-7731", json.dumps(q["body"]))

    def test_the_hash_is_of_the_exact_command_text(self):
        cmd = "  " + self.command(0, "a b") + "  "  # spaces around: the text as typed, not the split argv
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.only_post()["command_sha256"], sha(cmd))


class Run(SaidBase):
    def test_shlex_split_and_no_shell_so_metacharacters_are_literal(self):
        cmd = self.command(0, "hello world") + " && echo bad $HOME ; *"
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "the command never ran")
        self.assertEqual(saw["argv"][:4], [self.out, "0", "hello world", ds.STATE])
        self.assertEqual(saw["argv"][4:], ["&&", "echo", "bad", "$HOME", ";", "*"])
        mine = [(a, k) for a, k in self.popens if self.child in json.dumps(a[0] if a else k.get("args"), default=str)]
        self.assertEqual(len(mine), 1, "the command is started once")
        for a, k in self.popens:
            self.assertFalse(k.get("shell"), f"a process was started with a shell: {a!r}")
        args = mine[0][0][0] if mine[0][0] else mine[0][1]["args"]
        self.assertIsInstance(args, list)

    def test_a_shell_and_chain_runs_one_command_only(self):
        marker = os.path.join(self.scratch, "second-ran")
        cmd = self.command(0, "one") + f" && {shlex.quote(PY)} -c {shlex.quote('open(' + repr(marker) + ',' + repr('w') + ')')}"
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw)
        self.assertFalse(os.path.exists(marker), "the text after && ran: a shell was used")

    def test_it_runs_in_the_git_top_level_from_a_subfolder(self):
        self.assertNotEqual(os.path.realpath(self.folder), self.top)
        rc, text, saw = self.said(self.command())
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "the command never ran")
        self.assertEqual(os.path.realpath(saw["cwd"]), self.top, "cwd is the git top level, not the agent's subfolder")

    def test_the_output_reaches_the_terminal_and_the_note_is_printed(self):
        rc, text, saw = self.said(self.command(0, "VISIBLE-OUT"))
        self.assertEqual(rc, 0, text)
        self.assertIn("VISIBLE-OUT", text)
        self.assertIn(SAID_NOTE, text)

    def test_the_note_is_printed_when_the_command_fails_too(self):
        rc, text, saw = self.said(self.command(4))
        self.assertEqual(rc, 2, text)
        self.assertIn(SAID_NOTE, text)

    def test_no_clear_call_is_made_and_no_step_list_is_needed(self):
        rc, text, saw = self.said(self.command())  # nothing cached, step "close" is in no list
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR), [], "a said run never calls clear")
        self.assertIsNotNone(saw)

    def test_no_clear_call_with_a_cached_list_either(self):
        self.prime()
        rc, text, saw = self.said(self.command(), step="merge")  # a step the list knows: still no clear
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR), [])
        self.assertEqual(len(self.of(ROWS)), 1)

    def test_the_child_gets_no_step_code(self):
        rc, text, saw = self.said(self.command())
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw)
        self.assertNotIn("DATASTASH_STEP_CODE", saw["env"])

    def test_said_needs_a_command(self):
        rc, text = self.run_step("XLI-77", "close", "--said")
        self.assertEqual(rc, 4, text)
        self.assertIn("--said", text)
        self.assertNotIn("unknown option", text, "--said is a known option that needs its command")
        self.assertNothingRan(text)


class Exits(SaidBase):
    def test_0_when_the_command_passed_and_the_post_was_accepted(self):
        rc, text, saw = self.said(self.command(0))
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.record_files(), [], "an accepted fact leaves no kept record")

    def test_2_when_the_command_exited_non_zero(self):
        rc, text, saw = self.said(self.command(7))
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.record_files(), [])

    def test_5_when_it_ran_but_the_post_was_refused_and_the_record_is_kept(self):
        self.post_fn = refuse
        rc, text, saw = self.said(self.command(0))
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw)
        self.assertEqual(len(self.record_files()), 1, "the record is kept")

    def test_5_when_it_ran_but_the_post_failed_on_a_server_error(self):
        self.post_fn = boom
        rc, text, saw = self.said(self.command(0))
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.record_files()), 1)

    def test_n2_a_failed_command_with_a_failed_post_is_5_not_2(self):
        for name, fn in (("refused", refuse), ("server error", boom)):
            with self.subTest(name):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                self.post_fn = fn
                rc, text, saw = self.said(self.command(9))
                self.assertEqual(rc, 5, text)
                self.assertIsNotNone(saw)
                self.assertEqual(len(self.record_files()), 1, "the record is kept")


class Unreachable(SaidBase):
    def test_dds_down_the_command_still_runs_the_record_is_kept_and_exit_is_5(self):
        self.down = urllib.error.URLError("refused")
        rc, text, saw = self.said(self.command(0))
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw, "a said run needs no dds to run")
        self.assertEqual(len(self.record_files()), 1, "the record is kept")
        self.assertEqual(self.of(CLEAR), [], "no clear call, even when dds is down")

    def test_network_off_with_the_real_http_keeps_the_record(self):
        ds.http = self.saved["http"]
        self.assertEqual(os.environ.get("DATASTASH_NO_NETWORK"), "1")
        rc, text, saw = self.said(self.command(0))
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw)
        self.assertEqual(len(self.record_files()), 1)

    def test_the_replay_posts_a_said_row_and_drops_the_record(self):
        self.prime()
        cmd = self.command(0, SECRET, "extra-arg-7731")
        self.down = urllib.error.URLError("refused")
        rc, text, saw = self.said(cmd)
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.record_files()), 1)
        self.down = None
        self.reset()
        rc, text = self.run_step("--replay")
        self.assertEqual(rc, 0, text)
        r = self.only_post()
        self.assertEqual(set(r), SAID_KEYS, "the replay posts the said row, not a coded or unreachable one")
        self.assertIs(r["said"], True)
        self.assertEqual((r["cards"], r["step"], r["repo"]), (["XLI-77"], "close", REPO))
        self.assertEqual(r["command_sha256"], sha(cmd))
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["output_sha256"], sha(SECRET + "\n"))
        self.assertRegex(r["ended"], ISO)
        body = json.dumps([q["body"] for q in self.of(ROWS)])
        for leak in (cmd, SECRET, "extra-arg-7731", self.child):
            self.assertNotIn(leak, body, f"{leak!r} was replayed")
        self.assertEqual(self.of(CLEAR), [], "a replay clears nothing")
        self.assertEqual(self.record_files(), [], "the accepted record is dropped")
        self.assertIsNone(self.ran(), "a replay runs nothing")

    def test_a_failed_command_replays_with_its_exit_code(self):
        self.down = urllib.error.URLError("refused")
        rc, text, saw = self.said(self.command(6))
        self.assertEqual(rc, 5, text)
        self.down = None
        self.reset()
        rc, text = self.run_step("--replay")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.only_post()["exit_code"], 6)


class Prod(SaidBase):
    def test_echo_pass_posts_a_said_row_and_the_word_only_as_a_hash(self):
        rc, text = self.run_step("XLI-77", "close", "--said", "echo PASS")
        self.assertEqual(rc, 0, text)
        self.assertIn("PASS", text)
        r = self.only_post()
        self.assertIs(r["said"], True)
        self.assertEqual(r["command_sha256"], sha("echo PASS"))
        self.assertEqual(r["output_sha256"], sha("PASS\n"))
        self.assertEqual(r["exit_code"], 0)
        self.assertNotIn("pass_word", r)
        body = json.dumps([q["body"] for q in self.reqs])
        self.assertNotIn("PASS", body)
        self.assertNotIn("echo", body)
        self.assertEqual(self.of(CLEAR), [])
