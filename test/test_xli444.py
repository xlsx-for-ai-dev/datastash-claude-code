#!/usr/bin/env python3
"""Offline tests for XLI-444 (plugin 1.0.53): use datastash first.
- The rule is in the skill's Part 1 and the checklist (C24, a DDS implementation row).
- The nudge is model-only (additionalContext, never a systemMessage or a block), fires on a spreadsheet or plan/status
  prompt, a Write of a spreadsheet file or tracker, a script that writes one, and after a tab is made (the export
  pointer); never on unrelated writes; at most once per topic per session; never in the person's main or an off folder.
- The counts: each nudge is kept per agent and marked followed by a datastash read, write or export in the same session;
  C24's row reports "nudged N, followed M".
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli444.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds  # noqa: E402
from computer_fixture import MovedOnComputer, session_in  # noqa: E402  (XLI-584: the computer sign-in fixture)

SID = "aaaaaaaa-1111-2222-3333-444444444444"
SID2 = "bbbbbbbb-1111-2222-3333-444444444444"
TOOL = "mcp__plugin_datastash_datastash__"


class First(MovedOnComputer, Base):
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_a_made_tab_gets_the_export_pointer_and_is_not_counted_as_a_nudge",
        "test_hooks_print_model_only_context_and_never_block",
        "test_once_per_topic_per_session_and_counts_followed",
    )

    def inp(self, ev, sid=SID, **kw):
        return dict({"hook_event_name": ev, "session_id": sid, "cwd": self.folder}, **kw)

    def pre(self, tool, ti, sid=SID):
        return self.inp("PreToolUse", sid, tool_name=tool, tool_input=ti)

    def agent(self):
        return ds.agent_for(self.folder)

    def setUp(self):
        super().setUp()
        os.environ.pop("CLAUDE_PROJECT_DIR", None)  # the hook input's cwd says where (Base puts it back)

    def test_rule_in_the_skill_part_1_and_the_checklist(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:
            part1 = f.read().split("# Part 1: everywhere")[1].split("# Part 2:")[0]
        self.assertIn("Use datastash first.", part1)
        self.assertIn("answer about a plan, list or status from memory", part1)
        self.assertIn("Never hand-build one with a script.", part1)
        self.assertIn("no Google Sheets export yet", part1)
        c24 = [i for _h, its in ds.FULL_DDS for i in its if i[0] == "C24"]
        self.assertEqual(len(c24), 1)
        self.assertIn("1.0.53", ds.WHATS_NEW)

    def test_fires_on_the_patterns(self):
        cases = [
            (self.inp("UserPromptSubmit", prompt="make me an xlsx of the weekly stats"), "sheet"),
            (self.inp("UserPromptSubmit", prompt="what's in V3?"), "read"),
            (self.inp("UserPromptSubmit", prompt="what is the plan for tomorrow"), "read"),
            (self.pre("Write", {"file_path": "/tmp/stats.xlsx", "content": "x"}), "sheet"),
            (self.pre("Write", {"file_path": "/tmp/out/leads.csv", "content": "a,b"}), "sheet"),
            (self.pre("Write", {"file_path": "/tmp/card-tracker.md", "content": "x"}), "list"),
            (self.pre("Bash", {"command": "python3 -c 'import openpyxl; wb=openpyxl.Workbook()'"}), "sheet"),
            (self.pre("Bash", {"command": "python3 x.py > stats.csv"}), "sheet"),
            (self.pre("Bash", {"command": "python3 -c 'df.to_excel(\"a.xlsx\")'"}), "sheet"),
            (self.inp("PostToolUse", tool_name=TOOL + "ledger_tab_add", tool_input={}, tool_response={"ok": True}), "tab"),
        ]
        for inp, want in cases:
            self.assertEqual(ds.first_topic(inp), want, inp)

    def test_never_on_unrelated_writes_or_prompts(self):
        for inp in [
            self.inp("UserPromptSubmit", prompt="fix the failing test in auth.ts"),
            self.inp("UserPromptSubmit", prompt="please refactor the plan parser"),  # no question about a plan
            self.pre("Write", {"file_path": "/tmp/src/app.ts", "content": "x"}),
            self.pre("Write", {"file_path": "/tmp/notes/status-check.py", "content": "x"}),
            self.pre("Edit", {"file_path": "/tmp/README.md"}),
            self.pre("Bash", {"command": "cat leads.csv | head"}),
            self.pre("Bash", {"command": "curl -T leads.csv https://example.test/up"}),
            self.pre("Bash", {"command": "git status"}),
            self.pre("Read", {"file_path": "/tmp/stats.xlsx"}),
            self.inp("PostToolUse", tool_name=TOOL + "ledger_tab_add", tool_input={}, tool_response={"isError": True}),
        ]:
            self.assertIsNone(ds.first_topic(inp), inp)

    def test_once_per_topic_per_session_and_counts_followed(self):
        w = self.pre("Write", {"file_path": "/tmp/stats.xlsx", "content": "x"})
        line = ds.first_hook(w)
        self.assertTrue(line.startswith(ds.FIRST_NOTE))
        self.assertIn("ledger_export", line)
        self.assertIsNone(ds.first_hook(w))  # once per topic per session
        self.assertIsNone(ds.first_hook(self.pre("Bash", {"command": "python3 x.py > b.csv"})))  # same topic
        self.assertIn("datastash tab", ds.first_hook(self.inp("UserPromptSubmit", prompt="what's in V3?")))
        self.assertTrue(ds.first_hook(self.pre("Write", {"file_path": "/tmp/stats.xlsx"}, sid=SID2)))  # a new session
        self.assertEqual(ds.first_counts_line(self.agent()), "nudged 3, followed 0")
        self.assertIsNone(ds.first_hook(self.pre(TOOL + "ledger_export", {"workbook_id": "w"})))
        self.assertEqual(ds.first_counts_line(self.agent()), "nudged 3, followed 2")  # both of SID's nudges
        rows = ds.dds_rows(self.agent(), self.folder, only={"C24"})
        self.assertEqual(rows[0]["reported"], "nudged 3, followed 2")

    def test_a_made_tab_gets_the_export_pointer_and_is_not_counted_as_a_nudge(self):
        t = self.inp("PostToolUse", tool_name=TOOL + "ledger_tab_add", tool_input={}, tool_response={"ok": True})
        self.assertIn("ledger_export", ds.first_hook(t))
        self.assertEqual(ds.first_counts_line(self.agent()), "nudged 0, followed 0")

    def test_never_in_the_main_session_an_off_folder_or_without_an_agent(self):
        w = self.pre("Write", {"file_path": "/tmp/stats.xlsx"})
        ds.write_private(ds._main_path(SID), "{}")
        self.assertIsNone(ds.first_hook(w))
        os.replace(ds._main_path(SID), ds._main_path(SID) + ".gone")
        orig = ds.off_here
        ds.off_here = lambda inp: True
        try:
            self.assertIsNone(ds.first_hook(w))
        finally:
            ds.off_here = orig
        session_in(ds, "/", case=self)  # XLI-669: a session started in that folder
        self.assertIsNone(ds.first_hook(dict(w, cwd="/")))  # no agent there

    def test_hooks_print_model_only_context_and_never_block(self):
        for inp in (dict(self.pre("Write", {"file_path": "/tmp/stats.xlsx", "content": "x"}), agent_id="sub1"),
                    self.inp("UserPromptSubmit", sid=SID2, prompt="can you build a spreadsheet of these?")):
            ds.hook_input = lambda inp=inp: inp
            buf = io.StringIO()
            with redirect_stdout(buf):
                (ds.cmd_prompt if inp["hook_event_name"] == "UserPromptSubmit" else ds.cmd_agent_tool)([])
            outs = [json.loads(x) for x in buf.getvalue().splitlines() if x.strip()]
            got = [o for o in outs if ds.FIRST_NOTE in json.dumps(o)]
            self.assertEqual(len(got), 1, (inp, outs))
            o = got[0]
            self.assertIn(ds.FIRST_NOTE, o["hookSpecificOutput"]["additionalContext"])
            self.assertNotIn(ds.FIRST_NOTE, o.get("systemMessage", ""))
            self.assertNotIn("decision", o)
            self.assertNotIn("permissionDecision", o["hookSpecificOutput"])


if __name__ == "__main__":
    unittest.main()
