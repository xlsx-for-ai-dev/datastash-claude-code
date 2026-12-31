#!/usr/bin/env python3
"""Offline tests for XLI-1488 cut B: the prompt-time "sheet" nudge fires only when there is something to save.
A plain read of a named file (no save word) gets no nudge; a save or an unsure prompt still does; the tool-time nudges,
the "read" nudge and the waiting-message line are untouched.
Run: python3 -I test/test_xli1488_nudge.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds  # noqa: E402
from computer_fixture import MovedOnComputer  # noqa: E402

SID = "aaaaaaaa-1111-2222-3333-444444444444"
TOOL = "mcp__plugin_datastash_datastash__"


class Nudge(MovedOnComputer, Base):
    def inp(self, ev, sid=SID, **kw):
        return dict({"hook_event_name": ev, "session_id": sid, "cwd": self.folder}, **kw)

    def prompt(self, p, sid=SID):
        return self.inp("UserPromptSubmit", sid, prompt=p)

    def setUp(self):
        super().setUp()
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def check(self, prompts, want):
        for p in prompts:
            self.assertEqual(ds.first_topic(self.prompt(p)), want, p)

    def test_read_only_means_no_nudge(self):
        self.check(["Total the Q3 column in sales.csv", "what's in sales.xlsx?", "How many rows does leads.csv have?",
                    "sum column B of report.xlsx", "what's the status column in tracker.csv?",  # no new "read"
                    "what's the output of sales.csv?"],  # "output" does not hit "put"
                   None)

    def test_save_means_nudge(self):
        self.check(["make me an xlsx of the weekly stats", "put these leads in a spreadsheet", "save sales.xlsx as a csv",
                    "import leads.csv into a tab", "add a column to sales.xlsx", "keep these in a csv",
                    "Total the Q3 column in sales.csv and keep the totals",
                    "Summarize leads.csv into a tab", "copy leads.csv into datastash", "load leads.csv into dds",
                    "send me sales.csv as a tab"],  # the save-word gap (plan review should-fix 1)
                   "sheet")

    def test_unsure_means_nudge(self):
        self.check(["what's in my spreadsheet?", "I want the totals from sales.csv", "I need a csv of the weekly stats",
                    "can you help with the spreadsheet?"], "sheet")

    def test_kept_paths(self):
        self.assertEqual(ds.first_topic(self.prompt("what is the plan for tomorrow")), "read")
        self.assertEqual(ds.first_topic(self.inp("PreToolUse", tool_name="Write",
                                                 tool_input={"file_path": "/tmp/stats.xlsx", "content": "x"})), "sheet")
        self.assertEqual(ds.first_topic(self.inp("PreToolUse", tool_name="Bash",
                                                 tool_input={"command": "python3 x.py > b.csv"})), "sheet")
        self.assertEqual(ds.first_topic(self.inp("PostToolUse", tool_name=TOOL + "ledger_tab_add", tool_input={},
                                                 tool_response={"ok": True})), "tab")

    def test_a_skipped_read_does_not_use_up_the_topic(self):
        agent = ds.agent_for(self.folder)
        self.assertIsNone(ds.first_hook(self.prompt("Total the Q3 column in sales.csv")))
        self.assertEqual(ds.first_counts_line(agent), "nudged 0, followed 0")
        line = ds.first_hook(self.prompt("put these leads in a spreadsheet"))
        self.assertTrue(line and line.startswith(ds.FIRST_NOTE), line)

    def test_a_waiting_message_still_nudges(self):
        agent = ds.agent_for(self.folder)
        self.assertIsNone(ds.first_hook(self.prompt("Total the Q3 column in sales.csv")))
        t = ds.wake_text(agent, 1, ["1"])
        self.assertTrue(t.startswith("datastash: 1 new message"), t)


if __name__ == "__main__":
    unittest.main()
