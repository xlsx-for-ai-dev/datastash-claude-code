#!/usr/bin/env python3
"""XLI-1446: Jira-shaped card keys (MS-123, MAILSHAKE-12, DEV-12, TEST-4) work at every card-id place in the plugin.
Plan: ~/x/ops/plans/XLI-1446-plan-v4.md (section j). Red at the base: a bare key whose letters are a branch-word stop word
(DEV, TEST) gives no card in held_card / tpc_card, so a `dds-step: DEV-12 plan` brief is refused; and the Jira (Atlassian)
connector's create, edit and comment tools are not card text places. No network: fake http only.
Run: python3 -m pytest -q test/test_xli1446_jira_keys.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

SHIPPED = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "process-rules.json")
KEYS = ("MS-123", "MAILSHAKE-12", "DEV-12", "TEST-4")
ROWS = "/api/v1/agent/rows"


class Keys(unittest.TestCase):
    def test_held_card_takes_each_bare_key(self):
        for k in KEYS:
            with self.subTest(k=k):
                self.assertEqual(ds.held_card(k), k)

    def test_tpc_card_takes_each_bare_key(self):
        for k in KEYS:
            with self.subTest(k=k):
                self.assertEqual(ds.tpc_card(k), k)

    def test_keys_inside_text_still_skip_the_stop_list(self):
        for fn in (ds.held_card, ds.tpc_card):
            with self.subTest(fn=fn.__name__):
                self.assertIsNone(fn("release-2"))
                self.assertIsNone(fn("dev-12-login"))
                self.assertEqual(fn("Build XLI-378 E"), "XLI-378")

    def test_estimate_card_arg_takes_each_key(self):
        for k in KEYS:
            with self.subTest(k=k):
                self.assertEqual(ds._est_card_arg(k), k)

    def test_card_slot_takes_each_key(self):
        for k in KEYS:
            with self.subTest(k=k):
                self.assertIsNotNone(ds.CMD_SLOTS["{card}"].fullmatch(k))


class Places(unittest.TestCase):
    def setUp(self):
        had = hasattr(ds, "PROCESS_RULES_PATH")
        old = getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        ds.PROCESS_RULES_PATH = SHIPPED

    @staticmethod
    def src(tool, ti):
        inp = {"hook_event_name": "PreToolUse", "session_id": "sess1446", "tool_name": tool, "tool_use_id": "toolu_1446",
               "tool_input": ti}
        return ds._text_sources(inp, None)

    def test_jira_create_is_a_card_create_place_with_no_card(self):
        got = self.src("mcp__atlassian__createJiraIssue",
                       {"projectKey": "MS", "issueTypeName": "Task", "summary": "zq-sum-1446", "description": "zq-desc-1446"})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-create", None)])
        self.assertIn("zq-sum-1446", got[0][1])
        self.assertIn("zq-desc-1446", got[0][1])

    def test_jira_edit_is_a_card_create_place_for_its_card(self):
        got = self.src("mcp__atlassian__editJiraIssue", {"issueIdOrKey": "MS-123", "fields": {"summary": "zq-edit"}})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-create", "MS-123")])

    def test_jira_comment_is_a_card_comment_place_for_its_card(self):
        got = self.src("mcp__atlassian__addCommentToJiraIssue", {"issueIdOrKey": "MS-123", "commentBody": "zq-comment-1446"})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-comment", "MS-123")])
        self.assertIn("zq-comment-1446", got[0][1])

    def test_a_jira_comment_on_a_stop_word_project_keeps_its_card(self):
        got = self.src("mcp__atlassian__addCommentToJiraIssue", {"issueIdOrKey": "DEV-12", "commentBody": "zq"})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-comment", "DEV-12")])

    def test_linear_tools_still_are_places(self):
        got = self.src("mcp__linear__create_issue", {"title": "zq-title", "description": "zq-d"})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-create", None)])
        got = self.src("mcp__linear__create_comment", {"issueId": "XLI-5", "body": "zq-b"})
        self.assertEqual([(p, c) for p, _t, c, _x in got], [("card-comment", "XLI-5")])

    def test_jira_get_issue_counts_as_a_card_read(self):
        src = open(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "parts", "comp_t_23.py"), encoding="utf-8").read()
        self.assertIn("__getJiraIssue", src)


class JiraStepLine(ts.Base):
    """A `dds-step: DEV-12 plan` brief is not refused for its card (the helper gate's own door, cmd_agent_tool)."""

    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.saved["is_private"] = ds.is_private
        self.posts = []
        ds.dogfood_on = lambda name: name == "process-steps"
        had = hasattr(ds, "PROCESS_RULES_PATH")
        old = getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        self.no_checks = os.path.join(self.folder, "no-checks.json")
        with open(self.no_checks, "w") as f:
            f.write('{"hardened": [], "text_checks": []}')
        ds.PROCESS_RULES_PATH = self.no_checks

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            self.calls.append((method, path, key, body))
            if method == "POST" and path == ROWS:
                self.posts.append(json.loads(json.dumps(body)))
                res = [{"index": i, "outcome": "inserted", "key": "k"} for i, _ in enumerate(body.get("rows") or [])]
                return 200, "application/json", json.dumps({"row_results": res, "row_ids": [1]})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def spawn(self, card):
        inp = {"hook_event_name": "PreToolUse", "session_id": "sess1446", "cwd": self.folder, "tool_name": "Agent",
               "tool_use_id": f"toolu_1446{card}", "tool_input": {"description": "plan it", "subagent_type": "general-purpose",
                                                                 "prompt": f"Plan the card.\ndds-step: {card} plan\n"}}
        out = self.hook(ds.cmd_agent_tool, inp)
        return ((out or {}).get("hookSpecificOutput") or {}), out

    def test_each_jira_key_is_not_refused_for_its_card(self):
        for k in KEYS:
            with self.subTest(k=k):
                hs, out = self.spawn(k)
                self.assertNotEqual(hs.get("permissionDecision"), "deny", f"refused: {hs.get('permissionDecisionReason')}")
                cards = [r.get("card") for b in self.posts if b.get("tab") == "Helper runs"
                         for r in (b.get("rows") or [b.get("row")]) if isinstance(r, dict)]
                self.assertIn(k, cards)


if __name__ == "__main__":
    unittest.main()
