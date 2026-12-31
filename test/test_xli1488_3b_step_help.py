#!/usr/bin/env python3
"""XLI-1488 part 3b (plan ops/plans/xli-1488-plan.md v4; EPM 88248): `datastash step --help` is served from the release's
own text with 0 network calls (dds down, no agent needed). `step CARD STEP` is a live write and never answers from memory:
`step XLI-77 runs` makes exactly one clear call and runs the cleared command ("runs" and "rows" are step names).
Run: python3 -m pytest -q test/test_xli1488_3b_step_help.py"""
import os
import sys
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_xli1183d1_step import StepBase, CLEAR  # noqa: E402


class StepHelp(StepBase):
    def test_help_is_offline_and_prints_usage(self):
        self.down = urllib.error.URLError("dds down")
        self.reset()  # setUp's own git init is not the run's
        rc, text = self.run_step("--help")
        self.assertEqual(rc, 0, text)
        self.assertIn("dds step CARD STEP", text)
        self.assertIn("--ping", text)
        self.assertEqual(self.reqs, [], "step --help made a network call")
        self.assertEqual(self.popens, [])
        self.assertNothingRan(text)

    def test_help_needs_no_agent_or_git_folder(self):
        os.remove(ds_conf())
        rc, text = self.run_step("--help")
        self.assertEqual(rc, 0, text)
        self.assertIn("dds step CARD STEP", text)
        self.assertNotIn("no agent here", text)
        self.assertEqual(self.reqs, [])

    def test_step_card_step_stays_live_after_help(self):
        rc, text = self.run_step("--help")
        self.assertEqual(rc, 0, text)  # help is served offline first; it must leave nothing the next step could reuse
        self.assertEqual(self.reqs, [])
        self.clear_fn = lambda body: self.cleared("runs", self.cmd_argv(0, "RAN"), ("XLI-77",), lst=[
            {"step": "runs", "kind": "run", "argv": self.cmd_argv(0, "RAN"), "pass_word": None, "minutes": 5}])
        rc, text, saw = self.say("XLI-77", "runs")
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.of(CLEAR)), 1, "step XLI-77 runs is a live write: one clear call")
        self.assertEqual(self.of(CLEAR)[0]["body"]["step"], "runs")
        self.assertIsNotNone(saw, "the cleared command did not run: the step was not served live")
        rc, text = self.run_step("XLI-77", "runs")
        self.assertEqual(len(self.of(CLEAR)), 2, "a repeat is live again, never answered from a kept copy")


def ds_conf():
    return ts.ds.conf_path("web-app")


if __name__ == "__main__":
    import unittest
    unittest.main()
