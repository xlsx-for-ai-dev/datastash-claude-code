#!/usr/bin/env python3
"""Offline tests for XLI-494 (plugin 1.0.76): on a computer where the person said no to keeping before, the email sign-in
("/datastash:install EMAIL", then the code) leaves sync off and shows the sync line. The person's typed "datastash sync"
after it now finishes in the SAME session: the connector's tools come only with the next session, so the plugin does the
connector's sync start itself, on this computer's emailed-code login, with the same typed proof (door grant:<grant id>,
signed with the login's answer key, for this folder's agent). Then the Synced line, and question 2 after the status.
- Never the note that asks the model for the connector's sync tool on that login.
- A line not typed by the person: nothing is sent, nothing turns on.
- datastash unreachable, or a refusal: one plain Not done line; sync stays off.
- No agent of this folder yet: the login's sign-in already counted as the typed sync at datastash; on here only.
- A computer signed in through the connector (no emailed-code login): unchanged (the connector's sync tool).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli494.py"""
import hashlib
import hmac
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER  # noqa: E402
from test_install import OWN, signed_in_msg  # noqa: E402
from test_xli492 import Q2, SYNC_PLAIN, SYNCED_PLAIN, EmailInstallOnboarding, ds  # noqa: E402


def mcp_answer(body):
    return (200, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(body)}]}})


class SyncAfterEmailSignIn(EmailInstallOnboarding):
    def setUp(self):
        super().setUp()
        self.answers[ds.MCP_PATH] = mcp_answer({"sync": "on", "timers": "on", "sessions": "on"})

    def kept_off_then_signed_in(self):
        ds.record_keep_all(False, "typed")  # the person said no to keeping on this computer before
        self.assertEqual(self.install_by_email(), signed_in_msg(SYNC_PLAIN))
        self.assertEqual(ds.onboard_state("s1")["stage"], "sync")
        self.assertFalse(ds.sync_on())

    def typed_sync(self, text="datastash sync", **kw):
        v, pid = self.prompt(text, **kw)
        if any(a[0][-1] == pid for a in self.spawned):
            self.check(pid)
        return v, pid, self.stop()

    def sync_calls(self):
        return [c for c in self.calls if c[1] == ds.MCP_PATH]

    def test_the_typed_sync_finishes_in_the_same_session(self):
        self.kept_off_then_signed_in()
        v, pid, stop = self.typed_sync()
        ai = v["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("Call the datastash connector's `sync` tool", ai)  # the call this session can't make
        self.assertIn("Make no datastash calls", ai)
        self.assertEqual(stop["systemMessage"], "datastash: " + SYNCED_PLAIN)
        self.assertTrue(ds.sync_on())
        self.assertEqual(ds.keep_state(), "yes")
        self.assertIs(ds.sessions_on(), True)
        self.assertEqual(ds.onboard_state("s1")["stage"], "status")
        calls = self.sync_calls()
        self.assertEqual(len(calls), 1)
        _m, _p, key, body = calls[0]
        self.assertEqual(key, ACCESS)  # on this computer's login, as its connector would call
        args = body["params"]["arguments"]
        self.assertEqual((body["method"], body["params"]["name"], args["action"]), ("tools/call", "sync", "start"))
        p = args["typed_proof"]
        self.assertEqual(sorted(p), ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"])
        self.assertEqual((p["agent_id"], p["prompt_id"]), (OWN.lower(), pid))
        self.assertEqual(p["typed_sha256"], hashlib.sha256(b"datastash sync").hexdigest())
        signed = "\n".join([ds.TYPED_SYNC_LABEL, f"grant:{GRANT}", OWN.lower(), "start", pid, p["typed_sha256"],
                            str(p["typed_at"]), str(p["iat"])])
        self.assertEqual(p["mac"], hmac.new(LOGIN_ANSWER.encode(), signed.encode(), hashlib.sha256).hexdigest())
        self.assertNotIn(LOGIN_ANSWER, json.dumps(self.calls))  # the answer key itself never goes out

    def test_question_two_comes_after_the_status_in_the_same_session(self):
        self.kept_off_then_signed_in()
        self.typed_sync()
        out, _ = self.prompt("status of all my agents")
        self.assertIn(ds.features_post(), out["hookSpecificOutput"]["additionalContext"])
        self.assertIn(Q2, json.dumps(out))
        self.assertEqual(ds.onboard_state("s1")["stage"], "done")

    def test_dds_sync_works_the_same(self):
        self.kept_off_then_signed_in()
        _v, _pid, stop = self.typed_sync("dds sync")
        self.assertEqual(stop["systemMessage"], "datastash: " + SYNCED_PLAIN)
        self.assertTrue(ds.sync_on())

    def test_a_line_not_typed_by_the_person_sends_nothing(self):
        self.kept_off_then_signed_in()
        self.typed_sync(source="sdk")
        self.assertEqual(self.sync_calls(), [])
        self.assertFalse(ds.sync_on())
        self.assertEqual(ds.keep_state(), "no")
        self.assertEqual(ds.onboard_state("s1")["stage"], "sync")

    def test_datastash_unreachable_is_one_plain_line(self):
        self.kept_off_then_signed_in()
        self.answers[ds.MCP_PATH] = (503, {})
        _v, _pid, stop = self.typed_sync()
        self.assertEqual(stop["systemMessage"], "datastash: " + ds._plain_typed(ds.LOGIN_SYNC_FAILED_LINE))
        self.assertFalse(ds.sync_on())
        self.assertEqual(ds.onboard_state("s1")["stage"], "sync")

    def test_a_refusal_is_one_plain_line(self):
        self.kept_off_then_signed_in()
        self.answers[ds.MCP_PATH] = mcp_answer({"error": "not_typed", "message": "Nothing was done. Ask them to type "
                                                "**datastash sync** again."})
        _v, _pid, stop = self.typed_sync()
        self.assertIn("Not done: datastash refused it (not_typed", stop["systemMessage"])
        self.assertNotIn("**", stop["systemMessage"])
        self.assertFalse(ds.sync_on())

    def test_sessions_follow_what_datastash_answered(self):
        self.kept_off_then_signed_in()
        ds.record_sessions(False)
        self.answers[ds.MCP_PATH] = mcp_answer({"sync": "on", "timers": "on", "sessions": "off"})
        self.typed_sync()
        self.assertTrue(ds.sync_on())
        self.assertIs(ds.sessions_on(), False)

    def test_no_agent_here_yet_says_not_synced(self):
        ds.record_keep_all(False, "typed")
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_name_taken"})
        self.install_by_email()  # signed in, no agent of this folder
        _v, _pid, stop = self.typed_sync()
        self.assertEqual(self.sync_calls(), [])
        self.assertNotIn(SYNCED_PLAIN, stop["systemMessage"])  # XLI-700
        self.assertEqual(stop["systemMessage"], "datastash: Not synced here: this folder has no datastash agent of its own, "
                         'so nothing was sent. Type "dds sync" in a folder whose agent is already set up.')  # plan A2-2
        self.assertFalse(ds.sync_on())

    def test_a_connector_computer_still_uses_the_connector(self):
        ds.computer_signed_in = lambda deep=False: True  # signed in through the connector, no emailed-code login
        v, _pid = self.prompt("datastash sync")
        self.assertEqual(v["hookSpecificOutput"]["additionalContext"], ds.SYNC_TYPED_AI)


if __name__ == "__main__":
    unittest.main()
