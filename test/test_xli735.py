#!/usr/bin/env python3
"""Offline tests for XLI-735 (Plan v2): a read datastash turned down is told apart from no answer, in plain English.
- The DDS update (typed "DDS update", `datastash dds-update [--auto]`) and show asks used to show ANY failed read as
  "datastash didn't answer just now". Found under XLI-734 (12-06): a 403 fleet_login refusal printed that way.
- Now (wording ruling EPM 68802, coordinator rulings (a)-(c), 12-08): a refusal (an HTTP 4xx other than the update's 404,
  or a tool answer marked as an error) says "datastash refused it" in plain English:
    fleet_login            -> its own fixed line (this computer joined with a fleet key ...)
    rate_limit_exceeded    -> its own fixed line (too many requests just now ...)
    a code on the person-facing list (session_folder_mismatch) with a message -> "datastash refused it: <its message>."
      (a leading "Not done: " of the message is stripped, R-735-11, so the phrase is never doubled)
    HTTP 403 with no readable code -> "datastash refused it: this computer isn't allowed to read this list."
    anything else (401 always, a code with no message, a code not on the list, another 4xx with no code, a tool
    error with no code) -> "datastash refused it."
  No code or field name ever reaches the person; the code goes to the plugin's status log (log("status", ...)).
  No answer at all (5xx, network error, timeout, unreadable 200) still says "datastash didn't answer just now"; the
  update's 404 still says "not on this server yet".
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli735.py"""
import os
import re
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli438 import DdsBase  # noqa: E402  (the DDS update harness: plugin copy, fake server)
from test_status import Base, ds  # noqa: E402

NO_ANSWER = "datastash didn't answer just now"
BARE = "datastash refused it."
FLEET_LINE = ("datastash refused it: this computer joined with a fleet key, so it can't read this list. "
              "Do it on your own computer.")
BUSY_LINE = "datastash refused it: too many requests just now. Try again in a minute."
NO_CODE_403_LINE = "datastash refused it: this computer isn't allowed to read this list."

# The server's own answers (x-live origin/main): fleet_login (folder-agent.ts 395 shape), rest.ts budgetBlocked 429,
# folder-agent.ts SESSION_FOLDER_MISMATCH (the GET dds-update 403 on a moved session), auth/caller.ts agent_switched_off,
# rest.ts ddsCaller 401 (live text, P8).
FLEET = {"error": "fleet_login", "code": "fleet_login",
         "message": "A machine that joined with a fleet key can't read this list. Do it on the person's own computer."}
BUSY = {"error": "rate_limit_exceeded",
        "message": "Too many refused requests came from this network address. Please wait and try again."}
MOVED = {"error": "session_folder_mismatch", "code": "session_folder_mismatch",
         "message": "Not done: this session is already another folder's agent. A session keeps the folder it started "
                    "in. To work as this folder's agent, start a new Claude Code session in it. Nothing changed."}
# R-735-11 (coordinator 12-08): the server's leading "Not done: " is stripped, so the phrase is never doubled.
MOVED_LINE = ("datastash refused it: this session is already another folder's agent. A session keeps the folder it "
              "started in. To work as this folder's agent, start a new Claude Code session in it.")
OFF = {"error": "agent_switched_off", "code": "agent_switched_off",
       "message": "Nothing was done: this folder's agent (web-app) is switched off. The person switches it back on "
                  "from their dds main session."}
UNAUTH = {"error": "unauthorized", "message": "Send an agent key of the account: Authorization: Bearer ldgr_ag_..."}
SIGNED_OUT = {"error": "signed_out", "message": "this computer is not signed in to datastash"}

# Every refusal shape, with the one line the person sees (status None: a tool answer marked as an error).
CASES = [
    (403, FLEET, FLEET_LINE),
    (None, FLEET, FLEET_LINE),
    (429, BUSY, BUSY_LINE),
    (None, {"code": "rate_limit_exceeded"}, BUSY_LINE),
    (403, MOVED, MOVED_LINE),
    (403, {}, NO_CODE_403_LINE),
    (403, {"code": "Bad Code!", "message": "shown?"}, NO_CODE_403_LINE),  # not a readable code: a 403 with no code
    (401, UNAUTH, BARE),
    (401, SIGNED_OUT, BARE),
    (401, {}, BARE),
    (401, FLEET, BARE),  # 401 never shows anything of the server's
    (403, OFF, BARE),  # a code not on the person-facing list
    (409, {"code": "session_folder_mismatch"}, BARE),  # a listed code with no message
    (400, {}, BARE),
    (404, {"error": "not_found", "message": "Route GET:/mcp not found"}, BARE),
    (408, {"error": "request_timeout", "message": "The request body did not arrive in time. Send it again."}, BARE),
    (None, {}, BARE),
    (None, {"message": "plain tool text, not JSON"}, BARE),
]
FIELD_NAMES = ("error", "code", "message", "approval", "status", "HTTP", "Bearer", "ldgr_", "_")


def status_log():
    try:
        with open(ds.log_path("status")) as f:
            return f.read()
    except FileNotFoundError:
        return ""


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

    def open_list(self, status, body):
        self.raise_ = ds.ApiError(status, dict(body))
        ctx = self.prompt("DDS update")
        got = [x for x in ctx.split("\n") if x.startswith("  - **Open list:** ")]
        self.assertEqual(len(got), 1, ctx)
        return got[0][len("  - **Open list:** "):]

    def test_a_fleet_login_refusal_says_so_in_plain_english(self):
        self.assertEqual(self.open_list(403, FLEET), FLEET_LINE)

    def test_too_many_requests_says_try_again_in_a_minute(self):
        self.assertEqual(self.open_list(429, BUSY), BUSY_LINE)

    def test_a_person_facing_code_shows_the_servers_own_message(self):
        self.assertEqual(self.open_list(403, MOVED), MOVED_LINE)

    def test_a_403_with_no_code_says_this_computer_isnt_allowed(self):
        self.assertEqual(self.open_list(403, {}), NO_CODE_403_LINE)

    def test_a_401_never_shows_the_servers_text(self):
        self.assertEqual(self.open_list(401, UNAUTH), BARE)
        self.assertEqual(self.open_list(401, SIGNED_OUT), BARE)

    def test_any_other_refusal_is_just_refused(self):
        for status, body in ((403, OFF), (409, {"code": "session_folder_mismatch"}), (400, {})):
            self.assertEqual(self.open_list(status, body), BARE, (status, body))

    def test_no_code_or_field_name_reaches_the_person(self):
        for status, body, _line in CASES:
            if status is None or status == 404:
                continue  # a tool answer is show asks only; the update's 404 is "not on this server yet"
            line = self.open_list(status, body)
            self.assertTrue(line.startswith("datastash refused it"), (status, body, line))
            for name in FIELD_NAMES + tuple(v for v in (body.get("code"), body.get("error")) if v):
                self.assertNotIn(name, line, (status, body))

    def test_the_code_goes_to_the_status_log_not_the_person(self):
        self.assertEqual(self.open_list(403, FLEET), FLEET_LINE)
        self.assertIn("dds update: refused (HTTP 403, fleet_login)", status_log())
        self.assertEqual(self.open_list(403, {}), NO_CODE_403_LINE)
        self.assertIn("dds update: refused (HTTP 403, no code)", status_log())
        self.assertNotIn("Do it on the person's own computer", status_log())  # the code only, never the server's text

    def test_no_answer_still_says_no_answer(self):  # pins the other side (green at U)
        for e in (ds.ApiError(503, {"error": "unavailable", "message": "The service is busy."}), ds.ApiError(502, {}),
                  urllib.error.URLError("down"), TimeoutError("slow")):
            self.raise_ = e
            self.assertIn(f"  - **Open list:** {NO_ANSWER}", self.prompt("DDS update"), repr(e))

    def test_a_404_still_says_not_on_this_server_yet(self):  # pins the old server answer (green at U)
        self.raise_ = ds.ApiError(404, {"error": "not_found"})
        self.assertIn("  - **Open list:** not on this server yet", self.prompt("DDS update"))

    def test_the_6am_post_shows_the_refusal_and_still_ends_with_the_one_line(self):
        self.raise_ = ds.ApiError(403, dict(FLEET))
        rc, out, err = self.run_cmd(ds.cmd_dds_update, ["--auto"])
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip().split("\n"), [ds.DDS_UPDATE_HEAD, f"  - **Open list:** {FLEET_LINE}",
                                                   ds.DDS_UPDATE_ENDING])

    def test_a_typed_dds_update_command_shows_the_refusal(self):
        self.raise_ = ds.ApiError(429, dict(BUSY))
        rc, out, err = self.run_cmd(ds.cmd_dds_update, [])
        self.assertEqual(rc, 0, err)
        self.assertIn(f"  - **Open list:** {BUSY_LINE}", out)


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

    def test_an_http_401_is_just_refused(self):
        def refuse(*_a, **_k):
            raise ds.ApiError(401, dict(UNAUTH))
        out = self.answer(refuse)
        self.assertIn(f"  - **Asks:** {BARE}", out)
        self.assertNotIn("Bearer", out)

    def test_a_tool_refusal_says_so_in_plain_english(self):
        self.assertIn(f"  - **Asks:** {FLEET_LINE}", self.answer(lambda *a, **k: (True, dict(FLEET))))
        self.assertIn(f"  - **Asks:** {BUSY_LINE}",
                      self.answer(lambda *a, **k: (True, {"code": "rate_limit_exceeded", "message": "Slow down."})))

    def test_a_tool_refusal_with_no_code_is_still_a_refusal(self):
        out = self.answer(lambda *a, **k: (True, {}))
        self.assertIn(f"  - **Asks:** {BARE}", out)
        self.assertNotIn(NO_ANSWER, out)

    def test_the_code_goes_to_the_status_log_not_the_person(self):
        out = self.answer(lambda *a, **k: (True, dict(FLEET)))
        self.assertNotIn("fleet_login", out)
        self.assertIn("show asks: refused (tool answer, fleet_login)", status_log())

    def test_no_answer_still_says_no_answer(self):  # pins the other side (green at U)
        for e in (OSError("down"), urllib.error.URLError("down"), ValueError("no result"), ds.ApiError(503, {})):
            def boom(*_a, _e=e, **_k):
                raise _e
            self.assertIn(f"  - **Asks:** {NO_ANSWER}", self.answer(boom), repr(e))

    def test_an_answer_without_asks_still_says_not_on_this_server_yet(self):  # green at U
        self.assertIn("  - **Asks:** not on this server yet", self.answer(lambda *a, **k: (False, {"ok": True})))

    def test_the_welcome_back_list_stays_quiet_on_a_refusal(self):  # green at U: nothing is said on a failed read
        def refuse(*_a, **_k):
            raise ds.ApiError(403, dict(FLEET))
        ds.mcp_tool = refuse
        self.assertEqual(ds.welcome_asks(None), (None, None))


class OneHelper(Base):
    """The read wording comes from one helper, read_refused(what, body, status), on refusal_parts (no second copy)."""
    def test_read_refused_gives_the_one_line_for_every_shape(self):
        for status, body, line in CASES:
            self.assertEqual(ds.read_refused("show asks", dict(body), status), line, (status, body))

    def test_no_code_or_field_name_in_any_line(self):
        for status, body, _line in CASES:
            line = ds.read_refused("show asks", dict(body), status)
            for name in FIELD_NAMES:
                self.assertNotIn(name, line, (status, body))
            for v in (body.get("code"), body.get("error")):
                if isinstance(v, str) and v:
                    self.assertIsNone(re.search(r"\b" + re.escape(v) + r"\b", line), (status, body))

    def test_the_moved_session_line_is_pinned_and_never_doubled(self):  # R-735-11: the exact full line
        self.assertEqual(ds.read_refused("dds update", dict(MOVED), 403),
                         "datastash refused it: this session is already another folder's agent. A session keeps the "
                         "folder it started in. To work as this folder's agent, start a new Claude Code session in it.")
        for status, body, _line in CASES:
            self.assertNotIn("Not done", ds.read_refused("show asks", dict(body), status), (status, body))
        # only a LEADING "Not done: " goes; a message without it is shown as written
        self.assertEqual(ds.read_refused("dds update", {"code": "session_folder_mismatch", "message":
                                                        "Start a new Claude Code session in it. Nothing changed."}, 403),
                         "datastash refused it: Start a new Claude Code session in it.")

    def test_server_refused_is_unchanged(self):  # the write wording keeps its words (U is a pure split; green at U)
        self.assertEqual(ds.server_refused(FLEET), "Not done: datastash refused it (fleet_login: A machine that joined "
                         "with a fleet key can't read this list. Do it on the person's own computer). Nothing changed.")
        self.assertEqual(ds.server_refused({}), ds.REFUSED_LINE)


if __name__ == "__main__":
    unittest.main()
