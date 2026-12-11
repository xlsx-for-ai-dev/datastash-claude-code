#!/usr/bin/env python3
"""Offline tests for XLI-929: every plugin reader of the asks list keeps the full list, through the plugin header.
XLI-923 makes the server answer checkin in full only to the plugin's own calls (the X-Datastash-Plugin-Version header, or
the datastash-claude-code-plugin/ User-Agent). So every plugin read of checkin must go through mcp_tool -> http(), which
sends both, and the list the person sees must keep every item with the server's own numbers. These tests pin today's
behavior; they change no shipped file. The fake transport is the urllib opener (ds._opener), below http(): the real http()
runs, so a dropped header or a reader that goes round it shows. No network, no key (test/harness.py).
Run: python3 -I test/test_xli929.py"""
import json
import os
import re
import sys
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds, KEY, GRANT  # noqa: E402

WB2 = "bbbbbbbb-0000-4000-8000-00000000000b"
UA_PREFIX = "datastash-claude-code-plugin/"
OLD = (3, 7, 20, 40)


def u(n):
    return "eeeeeeee-0000-4000-8000-%012d" % n


def plugin_json_version():
    path = os.path.join(HERE, "..", "plugins", "datastash", ".claude-plugin", "plugin.json")
    with open(path) as f:
        return json.load(f)["version"]


def full_list():
    """A 42-item server answer: every item answerable and clearable, some old (low numbers among them), some blocking."""
    items = [{"n": n, "agent": "web-app", "of": "you", "ask": f"ask {n}", "blocking": n % 4 == 0, "kind": "person",
              "age": "2 hours", "old": n in OLD, "workbook_id": WB2, "item": u(n), "instance": u(100 + n)}
             for n in range(1, 43)]
    return {"open": 42, "note": "n", "items": items}


class Resp:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, text):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.text.encode()


class Opener:
    """The lowest layer the plugin's http() reaches: records every request, answers checkin with the test's list."""

    def __init__(self, case):
        self.case = case
        self.reqs = []

    def open(self, req, timeout=None):
        body = json.loads(req.data) if req.data else None
        self.reqs.append({"path": urllib.parse.urlparse(req.full_url).path, "body": body,
                          "headers": {k.lower(): v for k, v in req.header_items()}})
        if self.reqs[-1]["path"] == ds.MCP_PATH and isinstance(body, dict):
            name = (body.get("params") or {}).get("name")
            out = {"asks": self.case.asks} if name == "checkin" else {}
            res = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": False}
            return Resp(json.dumps({"jsonrpc": "2.0", "id": 1, "result": res}))
        return Resp(json.dumps({"ok": True}))


class Wire(Base):
    def setUp(self):
        super().setUp()
        self.asks = full_list()
        self.opener = Opener(self)
        real_http = self.saved["http"]  # Base put a fake in place of http(); this file runs the real one
        saved = (ds._opener, ds.read_answer_key, ds.answer_key_kept, os.environ.get("DATASTASH_NO_NETWORK"),
                 os.environ.get("CLAUDE_CODE_ENTRYPOINT"))  # (Base puts its own http back itself)

        def http(*a, **kw):  # the real http(), with the offline switch off only for it: the opener below is fake
            os.environ.pop("DATASTASH_NO_NETWORK", None)
            try:
                return real_http(*a, **kw)
            finally:
                os.environ["DATASTASH_NO_NETWORK"] = "1"
        ds.http, ds._opener = http, self.opener
        ds.read_answer_key = lambda: (KEY, GRANT)
        ds.answer_key_kept = lambda: True
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        self.addCleanup(self.restore, saved)

    def restore(self, saved):
        ds._opener, ds.read_answer_key, ds.answer_key_kept = saved[:3]
        for k, v in zip(("DATASTASH_NO_NETWORK", "CLAUDE_CODE_ENTRYPOINT"), saved[3:]):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def checkins(self):
        return [r for r in self.opener.reqs if r["path"] == ds.MCP_PATH and r["body"]["params"]["name"] == "checkin"]

    def posts(self, path):
        return [r["body"] for r in self.opener.reqs if r["path"] == path]

    def assert_all_carry_the_header(self):
        want = plugin_json_version()
        self.assertTrue(self.opener.reqs)
        for r in self.opener.reqs:
            self.assertEqual(r["headers"].get("x-datastash-plugin-version"), want, r["path"])
            self.assertEqual(r["headers"].get("user-agent"), UA_PREFIX + want, r["path"])


class Header(Wire):
    def test_1_a_checkin_through_mcp_tool_sends_the_plugin_version_and_user_agent(self):
        want = plugin_json_version()
        self.assertRegex(want, r"^\d+\.\d+\.\d+$")
        err, out = ds.mcp_tool("ldgr_ag_test", "checkin", {})
        self.assertFalse(err)
        self.assertEqual(len(out["asks"]["items"]), 42)
        [req] = self.checkins()
        self.assertEqual(req["headers"]["x-datastash-plugin-version"], want)
        self.assertEqual(ds.PLUGIN_VERSION, want)
        self.assertTrue(req["headers"]["user-agent"].startswith(UA_PREFIX))
        self.assertEqual(req["headers"]["user-agent"], UA_PREFIX + want)


class Readers(Wire):
    def test_2_every_asks_reader_reads_checkin_through_the_plugin_header(self):
        self.prompt("show asks")  # show asks: one read
        self.assertEqual(len(self.checkins()), 1)
        self.prompt("do 42")  # the typed answers read nothing again: they use the numbers show asks saved
        self.prompt("41: Gamma")
        self.prompt("clear 41")
        self.assertEqual(len(self.checkins()), 1)
        self.assertEqual(len(self.posts(ds.PERSON_ANSWER_PATH)), 2)
        self.assertEqual(len(self.posts(ds.PERSON_DISMISS_PATH)), 1)
        n = len(self.checkins())
        out = self.hook(ds.cmd_check, {"session_id": "sess1", "hook_event_name": "SessionStart", "cwd": self.folder})
        self.assertIn(ds.WELCOME_HEAD, (out or {}).get("systemMessage") or "")  # welcome-back: one more read
        self.assertEqual(len(self.checkins()), n + 1)
        n = len(self.checkins())
        ds.habit_check({"slug": "web-app", "name": "web-app"}, "ldgr_ag_test")  # comp_i_16: usage.this_agent
        self.assertEqual(len(self.checkins()), n + 1)
        self.assert_all_carry_the_header()  # every request the plugin made, checkin or not, carries both

    def test_3_the_full_list_shows_every_item_with_the_servers_numbers(self):
        text = ds.asks_text()
        self.assertEqual(len(self.checkins()), 1)
        shown = [int(m.group(1)) for m in re.finditer(r"\*\*(\d+)\. web-app\*\*", text)]
        current = [n for n in range(1, 43) if n not in OLD]
        self.assertEqual(shown, current + list(OLD))  # the current ones, then the old ones apart, server numbers unchanged
        for n in range(1, 43):
            self.assertIn(f"**{n}. web-app** (of you", text)
            self.assertIn(f": ask {n}", text)
        self.assertIn(ds.ASKS_OLD_HEAD, text)
        for cut in ("top ", "for the rest", "and 3 more", " more", "more:", "older items"):
            self.assertNotIn(cut, text.replace(ds.ASKS_OLD_HEAD, ""), cut)
        self.assertNotRegex(text, r"(?i)\band \d+ more\b")

    def test_4_do_and_answer_and_clear_reach_the_same_numbers(self):
        self.prompt("show asks")
        self.prompt("do 42")
        self.prompt("41: Gamma")
        self.prompt("clear 41")
        sent = [(b["workbook_id"], b["instance"], b["answer"]) for b in self.posts(ds.PERSON_ANSWER_PATH)]
        self.assertEqual(sent, [(WB2, u(142), "yes"), (WB2, u(141), "Gamma")])
        [cleared] = self.posts(ds.PERSON_DISMISS_PATH)
        self.assertEqual(cleared["item"], u(41))
        self.assertEqual(sorted((ds.read_view("sess1") or {}).get("numbers") or {}, key=int), [str(n) for n in range(1, 43)])

    def test_5_welcome_back_reads_the_same_checkin_answer_once_and_keeps_its_cap(self):
        line, note = ds.welcome_asks("sess1", None)
        self.assertEqual(len(self.checkins()), 1)
        self.assertEqual(ds.WELCOME_SHOWN, 5)  # its existing cap, as it is: not changed here
        self.assertEqual(len(re.findall(r"\*\*\d+\. web-app\*\*", note)), 5)  # blocking first, then the server's order
        self.assertIn("  - 33 more: type **show asks**.", note)  # 38 current, 5 shown
        self.assertIn("  - 4 older items: type **show asks**.", note)
        self.assertEqual(sorted((ds.read_view("sess1") or {}).get("numbers") or {}, key=int), sorted(
            [str(i["n"]) for i in ds.welcome_items(self.asks)[0]], key=int))
        self.assert_all_carry_the_header()


if __name__ == "__main__":
    unittest.main()
