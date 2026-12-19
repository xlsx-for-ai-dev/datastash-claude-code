#!/usr/bin/env python3
"""XLI-1167 (XLI-1172 cut 2, card A): the helper start gate blocks on a HARDENED rule's flag.
Plan: ops/plans/xli-1172-cut2-plan.md (shared piece, card A, EPM change C3). The hardened list ships empty in
scripts/parts/process-rules.json; these tests point ds.PROCESS_RULES_PATH at a fixture list. Block only on the flags of the
step row's OWN save (the answer's top-level `flagged`); the block fires at the helper start; a trip row (rule_id, step_id,
card, time, verdict only) is written for every linked flag. Fails open. Through the real door (cmd_agent_tool), fake http.
Run: python3 -m pytest -q test/test_xli1167_hardened.py"""
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

ROWS, STEPS, HELPERS, TRIPS = "/api/v1/agent/rows", "Card steps", "Helper runs", "Rule trips"
SID, TID = "sess1167", "toolu_01xli1167"
BRIEF = "Review the thing.\ndds-step: XLI-77 review\nSecret brief words zq-brief-77.\n"
FLAG = {"index": 0, "rule": "EPM-4: no third round", "rule_id": "r1",
        "reason": "rule EPM-4: no third round (soft): 2 rows have FAIL, max 1. Saved anyway."}


class Hardened(ts.Base):
    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.asked, self.posts, self.flagged, self.down = [], [], [], False
        ds.dogfood_on = lambda name: self.asked.append(name) or name == "process-steps"
        had = hasattr(ds, "PROCESS_RULES_PATH")
        old = getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        self.rules = os.path.join(self.folder, "rules-fixture.json")
        ds.PROCESS_RULES_PATH = self.rules
        self.hard(["EPM-4"])

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if self.down:
                raise urllib.error.URLError("down")
            if method == "POST" and path == ROWS:
                self.posts.append(json.loads(json.dumps(body)))
                out = {"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]}
                if body.get("tab") == STEPS and self.flagged:
                    out["flagged"] = self.flagged
                return 200, "application/json", json.dumps(out)
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def hard(self, ids):
        with open(self.rules, "w") as f:
            f.write(json.dumps({"hardened": ids, "text_checks": []}))

    def spawn(self, tid=TID, **extra):
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": "Agent", "tool_use_id": tid,
               "tool_input": {"description": "x", "prompt": BRIEF, "subagent_type": "general-purpose", "model": "sonnet"}, **extra}
        out = self.hook(ds.cmd_agent_tool, inp)
        hs = (out or {}).get("hookSpecificOutput") or {}
        return hs.get("permissionDecision"), hs.get("permissionDecisionReason") or "", hs.get("additionalContext") or ""

    def rows(self, tab):
        return [r for b in self.posts if b.get("tab") == tab for r in b.get("rows") or []]

    def test_a1_a_hardened_flag_blocks_the_start_and_ends_the_row(self):
        self.flagged = [FLAG]
        deny, why, _ = self.spawn()
        self.assertEqual(deny, "deny")
        self.assertIn("EPM-4: no third round", why)
        self.assertIn("2 rows have FAIL", why)
        self.assertIn("Not started", why)
        self.assertIn("EPM", why)
        ended = [r for r in self.rows(STEPS) if r.get("result")]
        self.assertEqual([(r["step_id"], r["result"]) for r in ended], [(f"XLI-77/review/{TID}", "blocked EPM-4")])
        self.assertTrue(ended[0].get("ended"))
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["refused"])
        self.assertEqual([n for n in os.listdir(ds.STATE) if n.startswith(ds.HELPER_PEND)], [], "no open row is left")
        trips = self.rows(TRIPS)
        self.assertEqual([(r["rule_id"], r["outcome"]) for r in trips], [("EPM-4", "block")])

    def test_a2_an_empty_hardened_list_starts_and_writes_a_flag_trip(self):
        self.flagged = [FLAG]
        self.hard([])
        self.assertEqual(self.spawn()[0], None)
        self.assertEqual([(r["rule_id"], r["outcome"]) for r in self.rows(TRIPS)], [("EPM-4", "flag")])
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["started"])

    def test_a3_a_longer_id_does_not_match_a_shorter_hardened_id(self):
        self.flagged = [dict(FLAG, rule="EPM-40: other")]
        self.assertEqual(self.spawn()[0], None)
        self.assertEqual([(r["rule_id"], r["outcome"]) for r in self.rows(TRIPS)], [("EPM-40", "flag")])

    def test_a4_a_missing_or_bad_file_starts_and_says_so_once(self):
        self.flagged = [FLAG]
        for i, text in enumerate((None, "{", "[]", '{"hardened": 3}', '{"hardened": [4]}')):
            if text is None:
                os.remove(self.rules)
            else:
                with open(self.rules, "w") as f:
                    f.write(text)
            sid = f"s-{i}"
            first, second = self.spawn(tid=f"t{i}a", session_id=sid), self.spawn(tid=f"t{i}b", session_id=sid)
            self.assertIsNone(first[0], text)
            self.assertIn("process rules", first[2], text)
            self.assertEqual(second[2], "", text)

    def test_a5_the_flag_off_makes_no_call(self):
        ds.dogfood_on = lambda name: self.asked.append(name) or False
        self.flagged = [FLAG]
        self.assertEqual(self.spawn(), (None, "", ""))
        self.assertEqual(self.posts, [])

    def test_a6_a_trip_row_holds_only_ids_and_no_brief_text(self):
        self.flagged = [FLAG]
        self.spawn()
        trips = self.rows(TRIPS)
        self.assertEqual(len(trips), 1)
        self.assertEqual(set(trips[0]), {"trip", "rule_id", "step_id", "card", "at", "outcome"})
        self.assertEqual((trips[0]["card"], trips[0]["step_id"]), ("XLI-77", f"XLI-77/review/{TID}"))
        self.assertNotIn("zq", json.dumps(self.posts))
        self.assertNotIn("third round", json.dumps(self.rows(TRIPS)), "the rule's words stay out of the trip")

    def test_a7_no_flag_or_an_unlinked_flag_adds_no_call(self):
        self.assertIsNone(self.spawn()[0])
        base = len(self.posts)
        self.flagged = [dict(FLAG, rule="off: something")]
        self.assertIsNone(self.spawn(tid="t2")[0])
        self.assertEqual(self.rows(TRIPS), [])
        self.assertEqual(len(self.posts) - base, 2, "the step row and the Helper runs row only")

    def test_a8_the_trip_write_failing_never_changes_the_answer(self):
        self.flagged = [FLAG]
        real = ds.http

        def failing(method, path, key=None, body=None, **kw):
            if body and body.get("tab") == TRIPS:
                raise urllib.error.URLError("down")
            return real(method, path, key, body, **kw)
        ds.http = failing
        self.assertEqual(self.spawn()[0], "deny")


if __name__ == "__main__":
    unittest.main()
