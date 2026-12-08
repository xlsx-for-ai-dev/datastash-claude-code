#!/usr/bin/env python3
"""Offline tests for XLI-735: a read datastash turned down is told apart from no answer.
- The DDS update (typed "DDS update" and `datastash dds-update --auto`) and show asks used to show ANY failed read as
  "datastash didn't answer just now". Found under XLI-734 (12-06): a 403 fleet_login refusal printed that way.
- Now: a 4xx answer (other than the update's 404, "not on this server yet") or a tool answer marked as an error is shown
  as datastash's refusal, with its code and its own message: "datastash refused it (<code>: <message>)"; with no readable
  code, "datastash refused it (HTTP <status>)" (a tool error with no code: "datastash refused it"). No answer at all
  (a network error, a timeout, a 5xx, an unreadable answer) still says "datastash didn't answer just now".
- Wording (READ_REFUSED_LINE) needs the owner's y/n before release (card XLI-735).
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli735.py"""
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli438 import DdsBase, update  # noqa: E402  (the DDS update harness: plugin copy, fake server)
from test_status import Base, ds  # noqa: E402

NO_ANSWER = "datastash didn't answer just now"
FLEET = {"error": "fleet_login", "code": "fleet_login",
         "message": "A machine that joined with a fleet key can't read this list. Do it on the person's own computer."}
FLEET_LINE = ("datastash refused it (fleet_login: A machine that joined with a fleet key can't read this list. Do it on "
              "the person's own computer)")
UNAUTH = {"error": "unauthorized", "message": "Send an agent key of the account."}
UNAUTH_LINE = "datastash refused it (unauthorized: Send an agent key of the account)"


class UpdateRefusal(DdsBase):
    """The DDS update's one read (GET /api/v1/agent/dds-update)."""
    def setUp(self):
        super().setUp()
        self.raise_ = None
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40):
            if self.raise_ is not None and method == "GET" and path.split("?")[0] == ds.DDS_UPDATE_PATH:
                self.calls.append((method, path, key, body))
                raise self.raise_
            return inner(method, path, key, body, form, timeout)
        ds.http = http

    def test_a_refusal_shows_its_code_and_message_not_no_answer(self):
        self.raise_ = ds.ApiError(403, FLEET)
        ctx = self.prompt("DDS update")
        self.assertIn(f"  - **Open list:** {FLEET_LINE}", ctx)
        self.assertNotIn(NO_ANSWER, ctx)

    def test_a_401_and_a_429_are_refusals_too(self):
        self.raise_ = ds.ApiError(401, UNAUTH)
        self.assertIn(f"**Open list:** {UNAUTH_LINE}", self.prompt("DDS update"))
        self.raise_ = ds.ApiError(429, {"error": "rate_limit_exceeded", "message": "Please wait and try again."})
        self.assertIn("**Open list:** datastash refused it (rate_limit_exceeded: Please wait and try again)",
                      self.prompt("DDS update"))

    def test_a_refusal_with_no_readable_code_says_its_http_status(self):
        self.raise_ = ds.ApiError(403, {})
        ctx = self.prompt("DDS update")
        self.assertIn("**Open list:** datastash refused it (HTTP 403)", ctx)
        self.assertNotIn(NO_ANSWER, ctx)

    def test_no_answer_still_says_no_answer(self):  # pins the other side (green at base)
        for e in (ds.ApiError(503, {"error": "unavailable", "message": "The service is busy."}), ds.ApiError(502, {}),
                  urllib.error.URLError("down"), TimeoutError("slow")):
            self.raise_ = e
            self.assertIn(f"**Open list:** {NO_ANSWER}", self.prompt("DDS update"), repr(e))

    def test_a_404_still_says_not_on_this_server_yet(self):  # pins the old server answer (green at base)
        self.raise_ = ds.ApiError(404, {"error": "not_found"})
        self.assertIn("**Open list:** not on this server yet", self.prompt("DDS update"))

    def test_the_6am_post_shows_the_refusal_and_still_ends_with_the_one_line(self):
        self.raise_ = ds.ApiError(403, FLEET)
        rc, out, err = self.run_cmd(ds.cmd_dds_update, ["--auto"])
        self.assertEqual(rc, 0, err)
        lines = out.strip().split("\n")
        self.assertEqual(lines, [ds.DDS_UPDATE_HEAD, f"  - **Open list:** {FLEET_LINE}", ds.DDS_UPDATE_ENDING])

    def test_a_typed_dds_update_command_shows_the_refusal(self):
        self.raise_ = ds.ApiError(403, FLEET)
        rc, out, err = self.run_cmd(ds.cmd_dds_update, [])
        self.assertEqual(rc, 0, err)
        self.assertIn(f"  - **Open list:** {FLEET_LINE}", out)


class AsksRefusal(Base):
    """show asks' one read (the checkin tool on datastash's MCP door)."""
    def setUp(self):
        super().setUp()
        self.keep = (ds.mcp_tool, ds._dds_key)
        ds._dds_key = lambda: "ldgr_ag_test"

    def tearDown(self):
        ds.mcp_tool, ds._dds_key = self.keep
        super().tearDown()

    def answer(self, fn):
        ds.mcp_tool = fn
        return ds.asks_text()

    def test_an_http_refusal_shows_its_code_and_message(self):
        def refuse(*_a, **_k):
            raise ds.ApiError(401, UNAUTH)
        out = self.answer(refuse)
        self.assertIn(f"  - **Asks:** {UNAUTH_LINE}", out)
        self.assertNotIn(NO_ANSWER, out)

    def test_a_tool_refusal_shows_its_code_and_message(self):
        out = self.answer(lambda *a, **k: (True, dict(FLEET)))
        self.assertIn(f"  - **Asks:** {FLEET_LINE}", out)
        self.assertNotIn(NO_ANSWER, out)

    def test_a_tool_refusal_with_no_code_is_still_a_refusal(self):
        out = self.answer(lambda *a, **k: (True, {}))
        self.assertIn("  - **Asks:** datastash refused it", out)
        self.assertNotIn(NO_ANSWER, out)

    def test_no_answer_still_says_no_answer(self):  # pins the other side (green at base)
        for e in (OSError("down"), urllib.error.URLError("down"), ValueError("no result"), ds.ApiError(503, {})):
            def boom(*_a, _e=e, **_k):
                raise _e
            self.assertIn(f"  - **Asks:** {NO_ANSWER}", self.answer(boom), repr(e))

    def test_an_answer_without_asks_still_says_not_on_this_server_yet(self):  # green at base
        self.assertIn("  - **Asks:** not on this server yet", self.answer(lambda *a, **k: (False, {"ok": True})))

    def test_the_welcome_back_list_stays_quiet_on_a_refusal(self):  # green at base: nothing is said on a failed read
        def refuse(*_a, **_k):
            raise ds.ApiError(403, FLEET)
        ds.mcp_tool = refuse
        self.assertEqual(ds.welcome_asks(None), (None, None))


class OneHelper(unittest.TestCase):
    """The read wording comes from one helper that shares server_refused's code and message rules (no second copy)."""
    def test_read_refused(self):
        self.assertEqual(ds.read_refused(FLEET, 403), FLEET_LINE)
        self.assertEqual(ds.read_refused({}, 403), "datastash refused it (HTTP 403)")
        self.assertEqual(ds.read_refused({"code": "Bad Code!"}, 400), "datastash refused it (HTTP 400)")
        self.assertEqual(ds.read_refused({}), "datastash refused it")
        self.assertEqual(ds.read_refused({"code": "x", "message": "a\x00b\n c Nothing changed."}, 403),
                         "datastash refused it (x: ab c)")

    def test_server_refused_is_unchanged(self):  # the write wording keeps its words (the untangle is a pure split)
        self.assertEqual(ds.server_refused(FLEET), "Not done: datastash refused it (fleet_login: A machine that joined "
                         "with a fleet key can't read this list. Do it on the person's own computer). Nothing changed.")
        self.assertEqual(ds.server_refused({}), ds.REFUSED_LINE)


if __name__ == "__main__":
    unittest.main()
