#!/usr/bin/env python3
"""XLI-1527, plugin half (plan ops/plans/xli-1527-plan-v3.md): `datastash step CARD land-alone-urgent|land-alone-slot-free
--pr N --sha S` sends pr and head to the server in the clear call, as land-start does. Without the flags the body is unchanged;
merge and other steps still refuse --pr/--sha while dds answers. Only HTTP is faked (StepBase, test_xli1183d1_step.py).
Run: python3 -m pytest -q test/test_xli1527_land_alone_args.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, WB, SHA  # noqa: E402

CARD = "XLS-14084"


class LandAloneArgs(StepBase):
    def check_sent(self, step):
        rc, text, saw = self.say(CARD, step, "--pr", "4503", "--sha", SHA)
        self.assertEqual(rc, 0, text)
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        body = calls[0]["body"]
        self.assertEqual(body.get("pr"), 4503, body)
        self.assertIsInstance(body.get("pr"), int)
        self.assertEqual(body.get("head"), SHA, body)
        self.assertEqual((body["workbook_id"], body["job"], body["step"]), (WB, CARD, step))

    def test_land_alone_urgent_sends_pr_and_head(self):
        self.check_sent("land-alone-urgent")

    def test_land_alone_slot_free_sends_pr_and_head(self):
        self.check_sent("land-alone-slot-free")

    def test_land_alone_without_flags_body_is_unchanged(self):
        rc, text, saw = self.say(CARD, "land-alone-urgent")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": CARD, "step": "land-alone-urgent"})

    def test_merge_with_pr_while_dds_answers_is_still_refused(self):
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7")
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")

    def test_other_step_with_sha_is_still_refused(self):
        rc, text, saw = self.say("XLI-77", "ready", "--sha", SHA)
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")


if __name__ == "__main__":
    unittest.main()
