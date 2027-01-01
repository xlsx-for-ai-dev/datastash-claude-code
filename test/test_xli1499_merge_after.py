#!/usr/bin/env python3
"""XLI-1499 (plan ops/plans/xli-1499-plan.md v1, section 3B and the plugin tests P1-P3): `dds step CARD merge --after-the-fact SHA`.
A merge that already happened off PT is recorded: the flag sends `after` (and `pr`) in the one clear call while dds is up.
Only merge takes it. With dds down it runs nothing (rc 3). Without the flag the clear body is unchanged.
Fake values only. Run: python3 -m pytest -q test/test_xli1499_merge_after.py"""
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, WB  # noqa: E402

MERGE_SHA = "ef" * 20
CARD = "XLI-77"


class MergeAfterTheFact(StepBase):
    def test_p1_reachable_merge_sends_after_and_pr_in_one_clear_call(self):
        rc, text = self.run_step(CARD, "merge", "--after-the-fact", MERGE_SHA, "--pr", "4391")
        self.assertEqual(rc, 0, text)
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        self.assertEqual(calls[0]["body"], {"workbook_id": WB, "job": CARD, "step": "merge", "after": MERGE_SHA, "pr": 4391})

    def test_p1b_the_flag_alone_sends_after_without_pr(self):
        rc, text = self.run_step(CARD, "merge", "--after-the-fact", MERGE_SHA)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": CARD, "step": "merge", "after": MERGE_SHA})

    def test_p2_the_flag_on_another_step_is_usage_4_and_says_why(self):
        rc, text = self.run_step(CARD, "deploy", "--after-the-fact", MERGE_SHA)
        self.assertEqual(rc, 4, text)
        self.assertIn("--after-the-fact is for the merge step", text)
        self.assertEqual(self.of(CLEAR), [], "nothing is asked of dds")

    def test_p4_dds_down_runs_nothing_and_says_it_needs_dds(self):
        self.down = urllib.error.URLError("down")
        rc, text = self.run_step(CARD, "merge", "--after-the-fact", MERGE_SHA, "--pr", "4391")
        self.assertEqual(rc, 3, text)
        self.assertIn("needs dds; nothing run", text)
        self.assertIsNone(self.ran(), "no command ran")

    def test_p3_guard_merge_without_the_flag_keeps_the_exact_body(self):
        rc, text = self.run_step(CARD, "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": CARD, "step": "merge"})


if __name__ == "__main__":
    unittest.main()
