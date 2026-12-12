#!/usr/bin/env python3
"""XLI-929 (test only; plan xli-923-plan-v2 section 4): the plugin's own check-in read is recognised by the server through
X-Datastash-Plugin-Version (and the plugin User-Agent) and gets the full asks list. Pins that every plugin path that reads
the check-in (show my asks, the "do N" / "clear N" / "N: answer" typed after it, the welcome-back list) sends both headers
on the checkin call, and that "show asks" lists every item of a 42-item answer. No network: the opener is stubbed.
Run: python3 -I test/test_xli929_checkin_header.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds  # noqa: E402

N = 42


def items():
    return [{"n": i, "agent": "Alpha", "of": "you", "ask": f"question {i}", "blocking": False, "kind": "wait"}
            for i in range(1, N + 1)]


class Resp:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, text):
        self.text = text

    def read(self):
        return self.text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class CheckinHeaders(Base):
    def setUp(self):
        super().setUp()
        ds.http = self.saved["http"]  # the real one: headers are built there
        self.reqs = []
        self.saved_x = (ds._opener, ds._dds_key, os.environ.get("DATASTASH_NO_NETWORK"))
        answer = {"asks": {"open": N, "items": items()}}
        body = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(answer)}]}}

        class Opener:
            def open(o, req, timeout=None):
                self.reqs.append(req)
                return Resp(json.dumps(body))
        ds._opener = Opener()
        ds._dds_key = lambda: "dsat_test"
        del os.environ["DATASTASH_NO_NETWORK"]
        self.addCleanup(self.restore_x)

    def restore_x(self):
        ds._opener, ds._dds_key, nn = self.saved_x
        os.environ["DATASTASH_NO_NETWORK"] = nn or "1"

    def checkins(self):
        out = [r for r in self.reqs if b'"checkin"' in (r.data or b"")]
        self.assertTrue(out, "no checkin call was made")
        return out

    def assert_plugin_headers(self):
        for r in self.checkins():
            h = {k.lower(): v for k, v in r.header_items()}
            self.assertEqual(h.get("x-datastash-plugin-version"), ds.PLUGIN_VERSION)
            self.assertTrue(h.get("user-agent", "").startswith("datastash-claude-code-plugin/"), h.get("user-agent"))

    def test_asks_read_sends_the_plugin_headers(self):
        self.assertEqual(len(ds._asks_read()["items"]), N)
        self.assert_plugin_headers()

    def test_show_asks_and_the_typed_followups_send_them_and_list_all(self):
        shown = self.prompt("show asks")
        self.assertIn(f"**{N}. Alpha**", shown)
        self.assertEqual(shown.count("question "), N)  # 40 of 40 and then some: every item, no "say X for the rest"
        for t in ("do 3", "clear 3", "3: yes"):
            self.prompt(t)
        self.assert_plugin_headers()

    def test_asks_text_lists_every_item(self):
        t = ds.asks_text({"open": N, "items": items()})
        self.assertEqual([f"**{i}. Alpha**" in t for i in range(1, N + 1)], [True] * N)


if __name__ == "__main__":
    unittest.main()
