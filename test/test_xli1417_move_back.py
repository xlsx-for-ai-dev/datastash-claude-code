#!/usr/bin/env python3
"""Offline tests for XLI-1417 (plugin half), plan v3 (~/x/ops/plans/XLI-1417-plan.md): an agent whose sign-in ended and whose folder
a replacement took shows ONE line at session start, "NAME used to work in this folder. Move it back here? Type yes.", and the very
next typed `yes` sends the existing move (agent_move:<name>:<sha256 of the folder>, typed text "yes").
The server half is a stub: ledger_agent_list answers one row with was_here: true (x-live XLI-1417 S5); the move route is test_xli1303_move's stub.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1417_move_back.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1303_move as t1303  # noqa: E402  (the module, so its test classes are not collected here)
from test_install import OWN  # noqa: E402

ds, own_tests = t1303.ds, t1303.own_tests

AID = t1303.AID
LINE = "Scout used to work in this folder. Move it back here? Type yes."
OTHER = "bbbbbbbb-1111-4222-8333-444444444444"
SESSION_SEQ = [0]


@own_tests
class MoveBack(t1303.Move):
    def setUp(self):
        super().setUp()
        self.rows = [{"name": "web-app", "agent_id": OWN}, {"name": "Scout", "agent_id": AID, "was_here": True}]
        self.mcp_seen = []
        self.addCleanup(setattr, ds, "mcp_tool", ds.mcp_tool)

        def mcp_tool(key, name, args, timeout=60):
            self.mcp_seen.append(name)
            if name == "ledger_agent_list":
                return False, {"agents": [dict(r) for r in self.rows]}
            if name == "ledger_inbox_read":
                return False, {"inbox": "web-app", "messages": []}
            return False, {}
        ds.mcp_tool = mcp_tool

    def start(self, sid=None):
        """A session start in this folder (its own session id), as Claude Code runs the SessionStart hook; the hook's whole output."""
        SESSION_SEQ[0] += 1
        sid = sid or f"mb-{SESSION_SEQ[0]}"
        self.session_started(sid=sid)
        v = self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder}) or {}
        return sid, json.dumps(v)

    def prompt_in(self, sid, text):
        return self.answer(text, sid=sid)

    # T7
    def test_t7_one_was_here_row_shows_the_one_line_once_and_saves_the_question(self):
        sid, shown = self.start()
        self.assertEqual(shown.count(LINE), 1, "the move-back line is not shown once at session start")
        rec = ds.load_cmd(sid)
        self.assertEqual((rec or {}).get("kind"), "agent_move_back")
        self.assertEqual(rec["data"]["name"] if "data" in rec else rec.get("name"), "Scout")
        self.assertEqual(self.move_calls(), [], "nothing is sent by the line")
        # the same session start again (a compaction or a resume): the line is not shown a second time
        _sid, again = self.start(sid)
        self.assertNotIn(LINE, again)

    # T8
    def test_t8_the_next_typed_yes_starts_the_move_with_that_name(self):
        sid, shown = self.start()
        self.assertIn(LINE, shown)
        v, pid = self.prompt_in(sid, "yes")
        sent = self.move_calls()
        self.assertEqual(len(sent), 1, "one move, sent for the typed yes")
        self.assertEqual(sent[0][0], "POST")
        self.assertEqual(sent[0][3]["name"], "Scout")
        self.assertTrue(t1303.mac_ok(sent[0][3]["typed_proof"], f"agent_move:scout:{self.fk_hash()}", "yes", pid))
        self.assertIsNone(ds.load_cmd(sid), "the question is spent")
        # a second yes does nothing more
        self.prompt_in(sid, "yes")
        self.assertEqual(len(self.move_calls()), 1)

    # T9
    def test_t9_any_other_prompt_closes_the_question_and_sends_nothing(self):
        for text in ("what's on my list?", "no", "yes please", "datastash computers"):
            with self.subTest(text=text):
                self.calls.clear()
                sid, shown = self.start()
                self.assertIn(LINE, shown)
                self.prompt_in(sid, text)
                self.assertNotEqual((ds.load_cmd(sid) or {}).get("kind"), "agent_move_back")
                self.prompt_in(sid, "yes")
                self.assertEqual(self.move_calls(), [])

    # T10
    def test_t10_no_line_for_zero_or_two_rows_a_main_folder_or_a_folder_left_off(self):
        two = [{"name": "web-app", "agent_id": OWN}, {"name": "Scout", "agent_id": AID, "was_here": True},
               {"name": "Rover", "agent_id": OTHER, "was_here": True}]
        zero = [{"name": "web-app", "agent_id": OWN}, {"name": "Scout", "agent_id": AID, "was_here": False}]
        for label, rows in (("zero", zero), ("two", two)):
            with self.subTest(case=label):
                self.rows = rows
                sid, shown = self.start()
                self.assertNotIn("used to work in this folder", shown)
                self.assertNotEqual((ds.load_cmd(sid) or {}).get("kind"), "agent_move_back")
        self.rows = [{"name": "web-app", "agent_id": OWN}, {"name": "Scout", "agent_id": AID, "was_here": True}]
        self.addCleanup(setattr, ds, "main_root", ds.main_root)
        ds.main_root = lambda p: "/somewhere/main"
        sid, shown = self.start()
        self.assertNotIn("used to work in this folder", shown, "a main folder")
        self.assertNotEqual((ds.load_cmd(sid) or {}).get("kind"), "agent_move_back")
        ds.main_root = lambda p: None
        for name in ("is_off", "off_here"):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
        ds.is_off = lambda p: True
        ds.off_here = lambda inp: True
        sid, shown = self.start()
        self.assertNotIn("used to work in this folder", shown, "a folder left off")
        self.assertNotEqual((ds.load_cmd(sid) or {}).get("kind"), "agent_move_back")
        self.assertEqual(self.move_calls(), [])


if __name__ == "__main__":
    unittest.main()
