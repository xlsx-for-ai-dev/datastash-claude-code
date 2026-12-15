#!/usr/bin/env python3
"""Offline tests for XLI-1070: a folder agent's agent workbook is the one datastash marks first_agent_workbook.
ledger_workbook_list is ordered by workbook id, so a newer agent workbook with a lower id comes first; computer_workbook
took the first agent item and folder agents moved to the newer workbook. The server now marks the oldest agent workbook
the caller reaches with first_agent_workbook: true.
- A page [newer agent workbook (lower id), older agent workbook + first_agent_workbook]: the older one.
- A page with no marker (a server before XLI-1070): the first agent item, as today.
The list answer is faked at the plugin's http call, as the other computer_workbook tests do; the plugin module is the
shared harness copy (test_status), never read by path. No network; under test/harness.py.
Run: python3 -I test/test_xli1070.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds  # noqa: E402  (the same harness and plugin copy)

NEWER = "0a10a0a0-0000-4000-8000-000000001070"  # made second, sorts first by id
OLDER = "fb10b0b0-0000-4000-8000-000000001070"  # made first, sorts last by id
PLAIN = "5c10c0c0-0000-4000-8000-000000001070"  # an ordinary workbook


class FirstAgentWorkbook(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.page = {}
        real_http = ds.http
        self.addCleanup(setattr, ds, "http", real_http)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.calls.append((method, path, (body or {}).get("params", {}).get("name")))
            text = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(self.page)}]}})
            return 200, "application/json", text

        ds.http = fake_http
        self.call = ds.ComputerCall(os.path.join(HERE, "xli1070-folder"), None)

    def pick(self, page):
        self.page = page
        got = ds.computer_workbook(self.call)
        self.assertEqual(self.calls, [("POST", "/mcp", "ledger_workbook_list")])
        return got

    def test_the_marked_older_workbook_is_taken_over_the_first_listed(self):
        page = {"items": [
            {"workbook_id": PLAIN, "name": "Leads"},
            {"workbook_id": NEWER, "agent_workbook": True},
            {"workbook_id": OLDER, "agent_workbook": True, "first_agent_workbook": True},
        ], "cursor": None}
        self.assertEqual(self.pick(page), OLDER)

    def test_no_marker_takes_the_first_agent_item_as_today(self):
        page = {"items": [
            {"workbook_id": PLAIN, "name": "Leads"},
            {"workbook_id": NEWER, "agent_workbook": True},
            {"workbook_id": OLDER, "agent_workbook": True},
        ], "cursor": None}
        self.assertEqual(self.pick(page), NEWER)


if __name__ == "__main__":
    unittest.main()
