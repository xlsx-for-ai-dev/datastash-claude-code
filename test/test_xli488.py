#!/usr/bin/env python3
"""Offline tests for XLI-488 (plugin 1.0.64): sign-in rough edges from the tester proof run 11-29.
1. /datastash:install EMAIL: the install command's own text no longer tells the model to say "datastash did not
   answer" when the plugin's note says it already showed its line (it ends the turn with no reply text); the line is
   kept for a turn with no datastash note at all.
2. The code limit: the email step's hook line is "Asking datastash for a code."; "Check your email" comes only once
   datastash took the request. When datastash refuses with its code limit (429 slow_down, Retry-After), the person
   gets ONE plain line instead, with whose limit and when to try again, and no code request is kept.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli488.py"""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as signin  # noqa: E402
from test_install import ds  # noqa: E402

REAL_HTTP = ds.http  # before any test's setUp swaps in the fake
EMAIL = signin.EMAIL
PLUGIN = os.path.join(os.path.dirname(HERE), "plugins", "datastash")
EMAIL_MSG = "Too many sign-in codes for this email. Wait a while and try again."


class InstallCommandText(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(PLUGIN, "commands", "install.md")) as f:
            self.text = f.read()

    def test_an_already_shown_line_ends_the_turn_with_no_reply(self):
        self.assertIn("When the note says the plugin has already shown its line, end your turn with no reply text at all.",
                      self.text)
        self.assertIn("in the middle of", ds.LOGIN_SHOWN_AI)
        self.assertIn("already shown the person this line", ds.LOGIN_SHOWN_AI)
        self.assertIn("end your turn with no reply text at all", ds.LOGIN_SHOWN_AI)

    def test_did_not_answer_only_when_there_is_no_note_at_all(self):
        self.assertIn('Only if this turn has no datastash note at all, say only: "datastash did not answer.', self.text)
        self.assertNotIn("If there is no such note", self.text)


class CodeLimit(signin.EmailSignIn):
    def limited(self, retry=2520, message=EMAIL_MSG, path=None):
        inner = ds.http
        path = path or ds.EMAIL_START_PATH

        def http(method, p, **kw):
            if p == path:
                self.calls.append((method, p, kw.get("key"), kw.get("body")))
                e = ds.ApiError(429, {"error": "slow_down", "message": message})
                e.retry_after = retry
                raise e
            return inner(method, p, **kw)
        ds.http = http


class RealAnswerHeaders(unittest.TestCase):
    """The plugin's own http() reads the server's 429 answer: its body and its Retry-After header (seconds)."""

    def test_retry_after_reaches_the_line(self):
        body = json.dumps({"error": "slow_down", "message": EMAIL_MSG}).encode()

        def refuse(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "1999"}, io.BytesIO(body))
        with mock.patch.dict(os.environ, {"DATASTASH_NO_NETWORK": "0"}), mock.patch.object(ds._opener, "open", refuse):
            with self.assertRaises(ds.ApiError) as cm:
                REAL_HTTP("POST", ds.EMAIL_START_PATH, body={"email": EMAIL})
        self.assertEqual(cm.exception.retry_after, 1999)
        self.assertEqual(ds.code_limit_line(cm.exception),
                         "Not done: too many sign-in codes for this email. No code was sent. Try again in 34 minutes.")


if __name__ == "__main__":
    unittest.main()
