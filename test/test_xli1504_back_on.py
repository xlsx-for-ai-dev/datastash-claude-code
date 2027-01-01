#!/usr/bin/env python3
"""Offline tests for XLI-1504 (plugin half), plan ~/x/ops/plans/xli-1504-plan.md: the person types "put NAME back on dds" in a
session; when NAME is not a folder left off on this computer, the plugin sends the existing typed move for NAME and this folder
(agent_move:<name lower>:<sha256 of the folder>, typed text = the whole prompt) instead of saying nothing.
The server is a stub (test_xli1303_move's move route). No network; a throwaway HOME and config folder, enforced by test/harness.py.
Every name is made up.
Run: python3 -I test/test_xli1504_back_on.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1303_move as t1303  # noqa: E402  (the module, so its test classes are not collected here)

ds, own_tests, Move = t1303.ds, t1303.own_tests, t1303.Move


@own_tests
class BackOnMove(Move):
    # T6
    def test_t6_back_on_for_a_name_that_is_no_left_off_folder_sends_the_typed_move(self):
        for text in ("put Scout back on dds", "put Scout back on datastash"):
            with self.subTest(text=text):
                self.calls.clear()
                before = len(self.verifiers())
                v, pid = self.prompt(text)
                self.assertEqual(len(self.verifiers()), before + 1, "the checker is started for the typed back-on")
                rec = ds.read_json(ds._pending_path(pid), None)
                self.assertIsNotNone(rec, "a pending record is saved for the checker")
                self.assertEqual(rec["kind"], "agent_move")
                self.assertEqual(rec["data"]["name"].lower(), "scout")
                self.assertEqual(rec["cwd"], self.folder)
                self.assertEqual(self.move_calls(), [], "nothing is sent until the checker finds the typed turn")
                self.check(pid)
                sent = self.move_calls()
                self.assertEqual(len(sent), 1)
                self.assertEqual(sent[0][0], "POST")
                self.assertEqual(sent[0][3]["name"].lower(), "scout")
                self.assertTrue(t1303.mac_ok(sent[0][3]["typed_proof"], f"agent_move:scout:{self.fk_hash()}", text, pid))
                line = self.stop()["systemMessage"]
                self.assertIn("moved", line)
                self.assertIn("Scout", line)

    # T7
    def test_t7_back_on_for_a_left_off_folder_keeps_the_old_path(self):
        self.addCleanup(setattr, ds, "_off_matches", ds._off_matches)
        ds._off_matches = lambda arg: [self.folder]
        before = len(self.verifiers())
        v, pid = self.prompt("put web-app back on datastash")
        rec = ds.read_json(ds._pending_path(pid), None)
        self.assertEqual((rec or {}).get("kind"), "back_on")
        self.assertEqual(len(self.verifiers()), before + 1)
        self.assertEqual(self.move_calls(), [], "a left-off folder is not an agent move")

    # T8
    def test_t8_a_refused_move_shows_its_plain_line(self):
        for code, status, words in (("agent_switched_off", 409, "switched off"), ("no_agent", 404, "no agent")):
            with self.subTest(code=code):
                self.calls.clear()
                self.answers[ds.AGENT_MOVE_PATH] = (status, {"error": code})
                self.type_move("put Scout back on dds")
                self.assertEqual(len(self.move_calls()), 1)
                line = self.stop()["systemMessage"]
                self.assertIn(words, line.lower())
                self.assertNotIn(code, line)

    def test_t8_in_main_or_an_off_folder_shows_its_line_and_sends_nothing(self):
        for name in ("main_root", "is_off"):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
        ds.main_root = lambda p: "/somewhere/main"
        v, pid = self.prompt("put Scout back on dds")
        self.assertEqual((v or {}).get("decision"), "block")
        self.assertIn("main", v["reason"])
        ds.main_root = lambda p: None
        ds.is_off = lambda p: True
        v2, pid2 = self.prompt("put Scout back on dds")
        self.assertEqual((v2 or {}).get("decision"), "block")
        self.assertIn("off datastash", v2["reason"])
        self.assertNotEqual(v["reason"], v2["reason"])
        for p in (pid, pid2):
            self.assertIsNone(ds.read_json(ds._pending_path(p), None))
        self.assertEqual(self.move_calls(), [])
        self.assertEqual(self.verifiers(), [])

    # T9
    def test_t9_nothing_secret_printed_or_logged(self):
        self.answers[ds.AGENT_MOVE_PATH] = (200, {**t1303.SAID, "kind": "key", "bound": True, "pickup_code": t1303.PICKUP})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            v, pid = self.type_move("put Scout back on dds")
            self.assertEqual(len(self.move_calls()), 1, "the typed back-on reached the move")
            msg = self.stop()["systemMessage"]
        blob = json.dumps(v) + msg + out.getvalue() + err.getvalue()
        log = ""
        for d, _s, fs in os.walk(ds.CONF):
            for f in fs:
                if f.endswith(".log"):
                    log += open(os.path.join(d, f), errors="ignore").read()
        body = self.move_calls()[0][3]
        for t in (blob, log):
            self.no_secret_in(t)
            self.assertNotIn(body["typed_proof"]["typed_sha256"], t)
            self.assertNotIn("dsak_", t)
        self.assertNotIn("put Scout back on dds", log)


if __name__ == "__main__":
    unittest.main()
