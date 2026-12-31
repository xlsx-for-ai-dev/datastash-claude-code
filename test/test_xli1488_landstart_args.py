#!/usr/bin/env python3
"""XLI-1488 part 3, plugin half (plan ops/plans/xli-1488-landstart-plan-v2.md, section 3B): `datastash step CARD land-start
--pr N --sha S` and `land-end` send pr and head to the server in the clear call, as the server's land branch binds from
them. Merge keeps its body (workbook_id, job, step) and still refuses --pr/--sha while dds answers.
Only HTTP is faked, as in test_xli1183d1_step.py (StepBase).
Run: python3 -m pytest -q test/test_xli1488_landstart_args.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, WB, SHA  # noqa: E402  (names only: its own tests are not re-run here)

CARDS = "XLS-14012,XLS-13898"


class LandArgs(StepBase):
    def check_sent(self, step):
        rc, text, saw = self.say(CARDS, step, "--pr", "4451", "--sha", SHA)
        self.assertEqual(rc, 0, text)
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        body = calls[0]["body"]
        self.assertEqual(body.get("pr"), 4451, body)
        self.assertIsInstance(body.get("pr"), int)
        self.assertEqual(body.get("head"), SHA, body)
        self.assertEqual((body["workbook_id"], body["job"], body["step"]), (WB, CARDS, step))

    def test_land_start_sends_pr_and_head(self):
        self.check_sent("land-start")

    def test_land_end_sends_pr_and_head(self):
        self.check_sent("land-end")

    def test_merge_body_is_unchanged(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": "XLI-77", "step": "merge"})

    def test_merge_with_pr_while_dds_answers_is_still_refused(self):
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7")
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")
        self.assertIsNone(saw, "the command ran")


if __name__ == "__main__":
    unittest.main()
