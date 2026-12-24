#!/usr/bin/env python3
"""XLI-1330: `dds step` retries its fact post and its clear on a short dds blip, never the step itself.
 (a) fact post: a refusal that says the workbook is busy, no answer, or a 5xx is retried up to 3 more times, after 1, 2, 4 s;
     the step ran once, the fact is recorded once, exit 0 (or 2 for a failed step); still failing keeps the record (exit 5);
     any other refusal is not retried.
 (b) clear: no answer, a 5xx, or a refusal with code "busy" is retried up to 3 more times, after 2, 4, 8 s, before the
     offline fallback or the refusal; any other refusal is not retried.
 (c) the offline refusal for several cached repos says dds did not answer and to run the same command again.
 (d) `dds step --replay` is routed to the replay (alone, or with other flags) and the usage line names it.
Fake HTTP and a real child process, as test_xli1183d1_step.py; the waits are recorded, not slept.
Run: python3 -m pytest -q test/test_xli1330_post_retry.py"""
import os
import sys
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
from test_xli1183d1_step import StepBase, REPO, REPO2, CLEAR, ROWS, SHA  # noqa: E402,F401
from plugin_source import plugin_source  # noqa: E402  (XLI-736: the one way to read the script's text)

BUSY = "Another write to the workbook was still running. Nothing was saved."
OK = {"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]}
BUSY_ROW = {"row_results": [{"index": 0, "outcome": "refused", "reason": BUSY}]}


class Base(StepBase):
    def setUp(self):
        super().setUp()
        self.sleeps = []
        p = mock.patch.object(ds.time, "sleep", lambda s: self.sleeps.append(s))
        p.start()
        self.addCleanup(p.stop)

    def waits(self):
        return [s for s in self.sleeps if s >= 1]

    def seq(self, answers):
        """post_fn answering each post from the list in turn (the last one repeats); an exception instance is raised."""
        it = {"n": 0}

        def fn(body):
            a = answers[min(it["n"], len(answers) - 1)]
            it["n"] += 1
            if isinstance(a, Exception):
                raise a
            return a
        self.post_fn = fn

    def clear_seq(self, answers):
        it = {"n": 0}

        def fn(body):
            a = answers[min(it["n"], len(answers) - 1)]
            it["n"] += 1
            if isinstance(a, Exception):
                raise a
            return a() if callable(a) else a
        self.clear_fn = fn

    def child_runs(self):
        return len([a for a, k in self.popens if self.child in repr(a)])


class PostRetry(Base):
    def test_busy_twice_then_ok_records_once(self):
        self.seq([BUSY_ROW, BUSY_ROW, OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.of(ROWS)), 3)
        self.assertEqual(self.waits(), [1, 2])
        self.assertEqual(self.child_runs(), 1)
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.assertEqual(self.records(), [])

    def test_failed_step_still_exits_2_after_a_retried_post(self):
        self.clear_fn = lambda body: self.cleared("merge", self.cmd_argv(3, "MERGED 123"))
        self.seq([BUSY_ROW, OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.waits(), [1])
        self.assertEqual(len(self.of(ROWS)), 2)

    def test_persistent_busy_keeps_the_record_exit_5(self):
        self.seq([BUSY_ROW])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.of(ROWS)), 4)
        self.assertEqual(self.waits(), [1, 2, 4])
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.child_runs(), 1)

    def test_busy_by_word_is_retried(self):
        self.seq([{"row_results": [{"index": 0, "outcome": "refused", "reason": "workbook busy, try again"}]}, OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [1])

    def test_5xx_then_ok(self):
        self.seq([ds.ApiError(503, {"error": "bad_gateway"}), ds.ApiError(502, {}), OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [1, 2])
        self.assertEqual(len(self.of(ROWS)), 3)

    def test_no_answer_then_ok(self):
        self.seq([urllib.error.URLError("down"), OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [1])
        self.assertEqual(len(self.of(ROWS)), 2)

    def test_other_refusal_is_not_retried_but_a_busy_one_is(self):
        self.seq([BUSY_ROW, OK])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [1])
        self.reset()
        self.sleeps.clear()
        self.seq([{"row_results": [{"index": 0, "outcome": "refused", "reason": "code_mismatch"}]}])
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.of(ROWS)), 1)
        self.assertEqual(self.waits(), [])

    def test_total_wait_is_short(self):
        self.seq([BUSY_ROW])
        self.say("XLI-77", "merge")
        self.assertTrue(0 < sum(self.waits()) < 20, self.waits())


class ClearRetry(Base):
    def test_no_answer_twice_then_cleared_runs_the_step(self):
        self.clear_seq([urllib.error.URLError("down"), ds.ApiError(503, {}), self.cleared()])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.of(CLEAR)), 3)
        self.assertEqual(self.waits(), [2, 4])
        self.assertEqual(self.child_runs(), 1)

    def test_busy_code_then_cleared(self):
        self.clear_seq([ds.ApiError(429, {"code": "busy", "message": "slow down"}), self.cleared()])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.of(CLEAR)), 2)
        self.assertEqual(self.waits(), [2])

    def test_busy_answer_body_then_cleared(self):
        self.clear_seq([{"cleared": False, "code": "busy", "message": "busy"}, self.cleared()])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [2])

    def test_persistent_busy_is_a_refusal_after_three_retries(self):
        self.clear_seq([ds.ApiError(429, {"code": "busy", "message": "slow down"})])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertEqual(len(self.of(CLEAR)), 4)
        self.assertEqual(self.waits(), [2, 4, 8])
        self.assertEqual(self.child_runs(), 0)

    def test_persistent_no_answer_falls_back_offline_after_three_retries(self):
        self.prime()
        self.down = urllib.error.URLError("down")
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(self.of(CLEAR)), 4)
        self.assertEqual(self.waits(), [2, 4, 8])

    def test_other_refusal_is_not_retried_but_a_busy_one_is(self):
        self.clear_seq([ds.ApiError(429, {"code": "busy", "message": "slow down"}), self.cleared()])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.waits(), [2])
        self.reset()
        self.sleeps.clear()
        self.clear_seq([ds.ApiError(409, {"code": "not_cleared", "message": "no"})])
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.assertEqual(self.waits(), [])

    def test_several_repos_offline_message_asks_to_run_again(self):
        self.prime(REPO)
        self.prime(REPO2)
        self.down = urllib.error.URLError("down")
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 3, text)
        self.assertIn("dds did not answer; wait a moment and run the same command again", text)
        self.assertIn("use --repo only if dds stays unreachable", text)
        self.assertNotIn("dds is unreachable and the cached lists name several repos", text)
        self.assertEqual(len(self.of(CLEAR)), 4)


class Replay(Base):
    def test_replay_with_a_flag_is_the_replay_not_unknown_option(self):
        rc, text = self.run_step("--replay", "--repo", REPO)
        self.assertNotIn("unknown option", text)
        self.assertEqual(rc, 0, text)
        self.assertIn("no kept step records", text)
        self.assertEqual(self.child_runs(), 0)
        self.assertEqual(self.of(CLEAR), [])

    def test_usage_names_the_replay(self):
        rc, text = self.run_step("XLI-77")
        self.assertEqual(rc, 4, text)
        self.assertIn("--replay", text)

    def test_the_cli_entry_routes_step_replay(self):
        old = sys.argv
        sys.argv = ["datastash", "step", "--replay", "--repo", REPO]
        try:
            rc, out, err = self.run_cmd(lambda a: ds.main(), [])
        finally:
            sys.argv = old
        self.assertNotIn("unknown option", out + err)
        self.assertIn("no kept step records", out + err)
        self.assertEqual(rc, 0, out + err)

    def test_the_script_carries_the_new_offline_words(self):
        self.assertIn("dds did not answer; wait a moment and run the same command again", plugin_source())
