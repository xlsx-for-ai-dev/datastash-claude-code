#!/usr/bin/env python3
"""XLI-1172d (XLI-1172 cut 2b card A): owner asks and decision rows. Plan: ops/plans/xli-1172-cut2b-plan.md card A and its rulings.
A turn that ends on an ask (a last text ending in "?", 2+ option lines, or AskUserQuestion, ExitPlanMode, a status set with asks)
writes one "Owner asks" row; the person's typed reply writes one "Owner decisions" row (H-<ask_id>). No text field leaves, except
owner_words for the owner's own account (flag "owner-words"); any other account sends a hash plus the kind only. Behind the
existing "process-steps" flag. The writes go through the background run (one spawn per hook); a missing tab or column writes nothing.
Through the real doors (cmd_status_check, cmd_prompt, cmd_agent_tool, cmd_step_facts), fake http, no network.
Run: python3 -m pytest -q test/test_xli1172d_owner.py"""
import hashlib
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

ROWS, ASKS, DECS = "/api/v1/agent/rows", "Owner asks", "Owner decisions"
SID = "sess1172d"
ASK = "Ship 1 or 2?\n1. a\n2. b"
AUQ = "AskUserQuestion"


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


class Owner(ts.Base):
    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.posts, self.jobs, self.n, self.flags, self.refuse = [], [], 0, {"process-steps", "owner-words"}, False
        ds.dogfood_on = lambda name: name in self.flags
        old_spawn = getattr(ds, "_step_spawn", None)
        self.addCleanup(lambda: setattr(ds, "_step_spawn", old_spawn))
        ds._step_spawn = lambda inp, job: self.jobs.append((dict(inp), job))
        os.environ.pop("DATASTASH_CARD", None)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if method == "POST" and path == ROWS:
                if self.refuse:
                    raise ds.ApiError(404, {"error": "no_tab"})
                self.posts.append(json.loads(json.dumps(body)))
                return 200, "application/json", json.dumps({"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def tearDown(self):
        os.environ.pop("DATASTASH_CARD", None)
        super().tearDown()

    def stop(self, text, **extra):
        self.hook(ds.cmd_status_check, {"hook_event_name": "Stop", "session_id": SID, "cwd": self.folder,
                                        "last_assistant_message": text, **extra})

    def prompt(self, text):
        self.hook(ds.cmd_prompt, {"hook_event_name": "UserPromptSubmit", "session_id": SID, "cwd": self.folder, "prompt": text})

    def tool(self, event, name, ti, **extra):
        self.n += 1
        self.hook(ds.cmd_agent_tool, {"hook_event_name": event, "session_id": SID, "cwd": self.folder, "tool_name": name,
                                      "tool_use_id": f"toolu_d{self.n}", "tool_input": ti, **extra})

    def run_jobs(self):
        """Run every background job the hooks started (the way the detached run would), then forget them."""
        todo, self.jobs = self.jobs, []
        for inp, job in todo:
            self.hook(ds.cmd_step_facts, {**inp, "step_job": job})

    def rows(self, tab):
        return [r for b in self.posts if b.get("tab") == tab for r in b.get("rows") or []]

    def test_d1_an_ask_with_options_on_a_card_writes_one_ask_row_with_no_text(self):
        self.stop(ASK.replace("Ship", "XLI-9 ship"))
        self.assertEqual(len(self.jobs), 1, "one background post on Stop")
        self.run_jobs()
        (row,) = self.rows(ASKS)
        self.assertEqual((row["options"], row["scope"], row["scope_kind"], row["via"]), (2, "XLI-9", "card", "chat"))
        self.assertEqual(row["text_sha256"], sha(ASK.replace("Ship", "XLI-9 ship")))
        self.assertRegex(row["week"], r"^\d{4}-W\d\d$")
        self.assertTrue(row["ask_id"])
        self.assertNotIn("text", row)
        self.assertNotIn("ship 1 or 2", json.dumps(self.posts).lower())

    def test_d2_a_typed_pick_writes_a_decision_row_with_the_owners_words(self):
        self.stop("XLI-9 ship 1 or 2?\n1. a\n2. b")
        self.run_jobs()
        ask_id = self.rows(ASKS)[0]["ask_id"]
        self.prompt("2")
        self.run_jobs()
        (dec,) = self.rows(DECS)
        self.assertEqual((dec["decision_id"], dec["covers"], dec["recorded_by"], dec["scope"]), ("H-" + ask_id, "picked 2", "hook", "XLI-9"))
        self.assertEqual((dec["ask_id"], dec["owner_words"]), (ask_id, "2"))
        self.assertRegex(dec["week"], r"^\d{4}-W\d\d$")
        self.assertRegex(dec["date"], r"^\d{4}-\d\d-\d\d")

    def test_d3_a_notification_prompt_and_a_prompt_with_no_open_ask_write_nothing(self):
        self.prompt("2")
        self.stop("XLI-9 ship 1 or 2?\n1. a\n2. b")
        self.run_jobs()
        n = len(self.posts)
        self.prompt("<task-notification>done</task-notification>")
        self.run_jobs()
        self.assertEqual(len(self.posts), n)
        self.assertEqual(self.rows(DECS), [])

    def test_d4_flag_off_writes_nothing(self):
        self.flags = set()
        self.stop("XLI-9 ship 1 or 2?\n1. a\n2. b")
        self.prompt("2")
        self.run_jobs()
        self.assertEqual(self.posts, [])

    def test_d5_another_account_sends_a_hash_and_the_kind_never_the_words(self):
        self.flags = {"process-steps"}
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        words = "yes please ship zq-private-words now"
        self.prompt(words)
        self.run_jobs()
        (dec,) = self.rows(DECS)
        self.assertEqual(dec["owner_words"], "sha256:" + sha(words))
        self.assertEqual(dec["covers"], "free text")
        self.assertNotIn("zq-private", json.dumps(self.posts))

    def test_d6_the_owner_account_sends_the_words_as_typed_capped(self):
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        self.prompt("yes, but keep it small. " + "x" * 3000)
        self.run_jobs()
        (dec,) = self.rows(DECS)
        self.assertTrue(dec["owner_words"].startswith("yes, but keep it small."))
        self.assertEqual(len(dec["owner_words"]), 2000)

    def test_d7_yes_no_and_free_text_kinds(self):
        for typed, kind in (("yes", "yes"), ("No", "no"), ("let us do b instead and see", "free text")):
            self.posts.clear()
            self.stop("XLI-9 go ahead?")
            self.run_jobs()
            self.prompt(typed)
            self.run_jobs()
            self.assertEqual([r["covers"] for r in self.rows(DECS)], [kind], typed)

    def test_d8_two_cards_is_a_sorted_batch_no_card_uses_the_session_card_then_topic(self):
        self.stop("XLI-9 and xli-3 first?")
        self.run_jobs()
        self.assertEqual((self.rows(ASKS)[-1]["scope"], self.rows(ASKS)[-1]["scope_kind"]), ("XLI-3,XLI-9", "batch"))
        os.environ["DATASTASH_CARD"] = "XLI-5"
        self.stop("which one is it?")
        self.run_jobs()
        self.assertEqual((self.rows(ASKS)[-1]["scope"], self.rows(ASKS)[-1]["scope_kind"]), ("XLI-5", "session"))
        os.environ.pop("DATASTASH_CARD")
        self.stop("what next, then?")
        self.run_jobs()
        self.assertEqual((self.rows(ASKS)[-1]["scope"], self.rows(ASKS)[-1]["scope_kind"]), ("topic", "topic"))

    def test_d9_a_report_with_no_ask_and_a_lone_numbered_line_write_nothing(self):
        self.stop("Done. Tests pass.")
        self.stop("Steps:\n1. only one line\nAll set.")
        self.assertEqual(self.jobs, [])
        self.stop("Pick:\nA) first\nB) second\nTell me.")
        self.assertEqual(len(self.jobs), 1)

    def test_d10_ask_tools_write_the_ask_before_and_the_exact_pick_after(self):
        ti = {"questions": [{"question": "Which?", "options": [{"label": "Alpha (Recommended)"}, {"label": "Beta"}]}]}
        self.tool("PreToolUse", AUQ, ti)
        self.run_jobs()
        (ask,) = self.rows(ASKS)
        self.assertEqual((ask["via"], ask["options"], ask["rec"]), (AUQ, 2, "yes"))
        self.tool("PostToolUse", AUQ, ti, tool_response={"answers": {"Which?": "Beta"}})
        self.run_jobs()
        (dec,) = self.rows(DECS)
        self.assertEqual((dec["covers"], dec["decision_id"]), ("picked 2", "H-" + ask["ask_id"]))
        self.assertNotIn("owner_words", dec)
        self.assertNotIn("Beta", json.dumps(self.rows(ASKS)))

    def test_d11_exit_plan_mode_approve_and_deny(self):
        self.tool("PreToolUse", "ExitPlanMode", {"plan": "zq plan text"})
        self.tool("PostToolUse", "ExitPlanMode", {"plan": "zq plan text"}, tool_response={"ok": True})
        self.run_jobs()
        self.assertEqual([r["covers"] for r in self.rows(DECS)], ["yes"])
        self.assertNotIn("zq plan", json.dumps(self.posts))

    def test_d12_a_status_set_with_asks_is_an_ask(self):
        self.tool("PreToolUse", "mcp__plugin_datastash_datastash__ledger_agent_status",
                  {"action": "set", "asks": [{"text": "Delete it?", "options": ["yes", "no"], "default": "no"}]})
        self.run_jobs()
        (ask,) = self.rows(ASKS)
        self.assertEqual((ask["via"], ask["options"]), ("status", 2))
        self.assertNotIn("Delete", json.dumps(self.posts))

    def test_d13_an_ask_older_than_a_day_is_not_answered(self):
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        p = next(os.path.join(ds.STATE, n) for n in os.listdir(ds.STATE) if n.startswith("owner-ask-"))
        old = json.load(open(p))
        old["at"] = old["at"] - 90000
        ds.write_private(p, json.dumps(old))
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.rows(DECS), [])

    def test_d14_a_missing_tab_or_column_writes_nothing_and_fails_open(self):
        self.refuse = True
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.posts, [])

    def test_d15_one_reply_answers_the_ask_once(self):
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        self.prompt("yes")
        self.prompt("thanks")
        self.run_jobs()
        self.assertEqual(len(self.rows(DECS)), 1)

    def test_d17_a_prompt_the_person_did_not_type_is_never_a_decision(self):
        real = ds.gate_refused
        self.addCleanup(setattr, ds, "gate_refused", real)
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        ds.gate_refused = lambda prompt: "headless"
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.rows(DECS), [])

    def test_d18_a_later_stop_that_is_not_an_ask_clears_the_open_ask(self):
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        self.stop("Done. The wake is handled.")
        self.run_jobs()
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.rows(DECS), [])

    def test_d19_a_status_ask_opened_this_turn_survives_the_non_ask_stop(self):
        self.prompt("go on")
        self.tool("PreToolUse", "mcp__plugin_datastash_datastash__ledger_agent_status",
                  {"action": "set", "asks": [{"question": "Ship it?", "options": ["a", "b"]}]})
        self.run_jobs()
        self.stop("I put the ask on your status.")
        self.run_jobs()
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(len(self.rows(DECS)), 1)

    def test_d16_the_new_part_is_listed_and_in_the_manifest(self):
        root = os.path.join(HERE, "..", "plugins", "datastash", "scripts")
        with open(os.path.join(root, "parts", "MANIFEST")) as f:
            self.assertIn("comp_t_27", f.read().split())
        self.assertTrue(os.path.exists(os.path.join(root, "parts", "comp_t_27.py")))


if __name__ == "__main__":
    unittest.main()
