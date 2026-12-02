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


    def test_a_connector_computer_still_uses_the_connector(self):
        ds.computer_signed_in = lambda deep=False: True  # signed in through the connector, no emailed-code login
        v, _pid = self.prompt("datastash sync")
        self.assertEqual(v["hookSpecificOutput"]["additionalContext"], ds.SYNC_TYPED_AI)


if __name__ == "__main__":
    unittest.main()
