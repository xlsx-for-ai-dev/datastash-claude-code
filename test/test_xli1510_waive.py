#!/usr/bin/env python3
"""XLI-1510 (plan ops/plans/XLI-1510-plan.md v4, section 4B and tests P1-P2): `dds step CARD ready-waive --after-the-fact E40 --reason "..." --dds N`.
The one clear call carries after, reason and dds (the lost-ready waiver door). --reason and --dds belong to ready-waive only; --after-the-fact is
for merge and ready-waive. A dds that is not a number is refused by the flag parser. merge --after-the-fact is unchanged (test_xli1499_merge_after.py).
Fake values only. Run: python3 -m pytest -q test/test_xli1510_waive.py test/test_xli1499_merge_after.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, WB  # noqa: E402

EVIDENCE = "cd" * 20
MERGE_SHA = "ef" * 20
CARD = "XLI-77"
REASON = "the ready was lost in the batch land"


class ReadyWaive(StepBase):
    def test_p1_ready_waive_sends_after_reason_and_dds_in_one_clear_call(self):
        rc, text = self.run_step(CARD, "ready-waive", "--after-the-fact", EVIDENCE, "--reason", REASON, "--dds", "93391")
        self.assertEqual(rc, 0, text)
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        self.assertEqual(calls[0]["body"], {"workbook_id": WB, "job": CARD, "step": "ready-waive", "after": EVIDENCE, "reason": REASON, "dds": "93391"})

    def test_p2a_a_dds_that_is_not_a_number_is_refused_by_the_flag_parser(self):
        rc, text = self.run_step(CARD, "ready-waive", "--after-the-fact", EVIDENCE, "--reason", REASON, "--dds", "12a")
        self.assertEqual(rc, 4, text)
        self.assertIn("--dds is the message number", text)
        self.assertEqual(self.of(CLEAR), [], "nothing is asked of dds")

    def test_p2b_reason_and_dds_on_merge_are_refused(self):
        for extra in (("--reason", REASON), ("--dds", "5")):
            rc, text = self.run_step(CARD, "merge", "--after-the-fact", MERGE_SHA, *extra)
            self.assertEqual(rc, 4, text)
            self.assertEqual(self.of(CLEAR), [], "nothing is asked of dds")

    def test_p2c_reason_and_dds_on_another_step_are_refused(self):
        rc, text = self.run_step(CARD, "deploy", "--reason", REASON)
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(CLEAR), [])

    def test_p2d_guard_merge_after_the_fact_keeps_its_body(self):
        rc, text = self.run_step(CARD, "merge", "--after-the-fact", MERGE_SHA, "--pr", "4391")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": CARD, "step": "merge", "after": MERGE_SHA, "pr": 4391})

    def test_p2e_guard_the_flag_on_deploy_still_says_it_is_for_the_merge_step_or_waive(self):
        rc, text = self.run_step(CARD, "deploy", "--after-the-fact", MERGE_SHA)
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(CLEAR), [])


if __name__ == "__main__":
    unittest.main()
