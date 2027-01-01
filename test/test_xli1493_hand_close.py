#!/usr/bin/env python3
"""XLI-1493 (plan ops/plans/xli-1493-hand-close-plan.md v1, section 3A and tests H1-H5): `dds step CARD hand-close`.
When dds refuses hand-close with "step not in your list", the plugin writes the agent's own Step list row once
(id REPO/hand-close), clears a second time, and runs. Only hand-close, only that reason, never a PT start.
Fake values only. Run: SELECT_BASE=80779cf bash test/run-sets.sh function test/test_xli1493_hand_close.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, ROWS, WB, REPO, SHA, ds  # noqa: E402

CARD = "XLI-77"
MISSING = "that step isn't in your list (step not in your list)"


class HandClose(StepBase):
    def hc_list(self):
        return self.lst() + [{"step": "hand-close", "kind": "run", "argv": [], "pass_word": None, "minutes": 5}]

    def missing(self, step="hand-close", reason=MISSING):
        return {"cleared": False, "repo": REPO, "reason": reason, "step": step, "cards": [CARD], "list": self.lst()}

    def hc_cleared(self):
        return self.cleared("hand-close", self.cmd_argv(0, "hand close " + CARD), (CARD,), REPO, None, None, lst=self.hc_list())

    def row_posts(self):
        return [r for r in self.of(ROWS) if r["body"].get("tab") == "Step list"]

    def refuse_then(self, second):
        self.answers = []

        def fn(body):
            self.answers.append(body)
            return self.missing() if len(self.answers) == 1 else second()
        self.clear_fn = fn

    def test_h1_missing_row_is_written_once_then_cleared_and_run(self):
        self.refuse_then(self.hc_cleared)
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 0, text)
        posts = self.row_posts()
        self.assertEqual(len(posts), 1, "exactly one Step list row write")
        self.assertEqual(posts[0]["body"], {"workbook_id": WB, "tab": "Step list", "key": "id", "rows": [
            {"id": REPO + "/hand-close", "repo": REPO, "step": "hand-close", "command": "echo hand close " + CARD, "minutes": 5}]})
        self.assertEqual(len(self.of(CLEAR)), 2, "cleared a second time")
        self.assertEqual(self.of(CLEAR)[0]["body"], self.of(CLEAR)[1]["body"], "the clear body is unchanged")
        self.assertEqual(posts[0]["key"], self.of(CLEAR)[0]["key"], "the agent's own key")
        self.assertIsNotNone(self.ran(), "the cleared command ran")
        self.assertEqual(len([r for r in self.of(ROWS) if r["body"].get("tab") != "Step list"]), 1, "the fact was posted")

    def test_h2_second_clear_also_refused_no_loop(self):
        self.refuse_then(self.missing)
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertIn("step not in your list", text)
        self.assertEqual(len(self.row_posts()), 1)
        self.assertEqual(len(self.of(CLEAR)), 2)
        self.assertIsNone(self.ran())
        self.assertEqual(self.record_files(), [])

    def test_h3_row_write_fails_no_second_clear_nothing_runs(self):
        for name, exc in (("403", ds.ApiError(403, {"code": "forbidden", "message": "no"})), ("raises", OSError("boom"))):
            with self.subTest(write=name):
                self.reset()
                self.clear_fn = lambda body: self.missing()

                def post(body, exc=exc):
                    raise exc
                self.post_fn = post
                rc, text = self.run_step(CARD, "hand-close")
                self.assertEqual(rc, 1, text)
                self.assertIn("step refused", text)
                self.assertIn("step not in your list", text)
                self.assertEqual(len(self.row_posts()), 1, "the row write was tried once")
                self.assertEqual(len(self.of(CLEAR)), 1, "no second clear")
                self.assertIsNone(self.ran())
                self.assertEqual(self.record_files(), [])

    def test_h4_guard_other_step_or_other_reason_writes_no_row(self):
        self.clear_fn = lambda body: self.missing("close")
        rc, text = self.run_step(CARD, "close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [], "another step never gets a row")
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.reset()
        self.clear_fn = lambda body: self.missing("hand-close", "feature_off")
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [], "another reason never writes a row")
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.reset()
        self.clear_fn = lambda body: self.missing("hand-close", "no live-after pass for XLI-77 in senoff/x-live")
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [])

    def test_h5_pt_start_writes_no_row(self):
        self.clear_fn = lambda body: self.missing()
        agent, here = ds._agent_here([])
        rc, out, err = self.run_cmd(lambda a: ds.cmd_step(a, pt={"agent": agent, "here": here, "sha": SHA}), [CARD, "hand-close"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.row_posts(), [], "a PT start never writes a Step list row")
        self.assertEqual(len(self.of(CLEAR)), 1)


if __name__ == "__main__":
    unittest.main()
