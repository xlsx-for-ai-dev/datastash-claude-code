#!/usr/bin/env python3
"""Offline tests for XLI-1455 (plan ops/plans/XLI-1455-plan-v2.md, "Tests"): `datastash engine-token` / `dds engine-token`
prints the folder agent's engine identity token (the XLI-1448 route) on stdout and nothing else.
The part under test is plugins/datastash/scripts/parts/comp_engine_token.py (the build writes it):
  ds.ENGINE_TOKEN_PATH = "/api/v1/agent/engine-token"
  ds.cmd_engine_token([])   POST ENGINE_TOKEN_PATH on the computer's sign-in (a ComputerCall), body {}
  "engine-token" in ds.command_table()
The server's reply: {"token", "token_type": "Bearer", "expires_in": 300, "aud"}; refusals 401 unauthorized,
409 no_email, 503 engine_token_off, each with a message.
Every value is made up. No network, no key: the server reply is a fixture through ds.http; under test/harness.py.
Run: python3 -m pytest -q test/test_xli1455_engine_token.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402

ENGINE_TOKEN_PATH = "/api/v1/agent/engine-token"
TOKEN = "aaa.bbb.ccc"
ODD_TOKEN = "eyJtYWRlIjoidXAifQ.eyJjYXJkIjoiMTQ1NSJ9.bWFkZS11cC1zaWduYXR1cmU"  # made up, for the leak guard


def answer(token):
    return {"token": token, "token_type": "Bearer", "expires_in": 300, "aud": "made-up-engine"}


class EngineToken(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.reply = answer(TOKEN)  # a dict (200), or an exception to raise

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.sent.append((method, path, key, body))
            if path == ENGINE_TOKEN_PATH:
                if isinstance(self.reply, BaseException):
                    raise self.reply
                return 200, "application/json", json.dumps(self.reply)
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def cmd(self):
        fn = getattr(ds, "cmd_engine_token", None)
        self.assertTrue(callable(fn), "ds.cmd_engine_token (parts/comp_engine_token.py) is not built")
        return fn

    def token_calls(self):
        return [c for c in self.sent if c[1] == ENGINE_TOKEN_PATH]

    def assert_not_on_disk(self, secret):
        """The leak guard (test 8): the token is in no file under the throwaway folder (HOME, the datastash state and
        log folders, temp files)."""
        needle = secret.encode("utf-8")
        for root in {harness.ROOT, harness.FAKE_HOME, ds.CONF}:
            for d, _dirs, names in os.walk(root):
                for n in names:
                    p = os.path.join(d, n)
                    try:
                        with open(p, "rb") as f:
                            data = f.read()
                    except OSError:
                        continue
                    self.assertNotIn(needle, data, f"the token was written to {p}")

    def assert_refused(self, rc, out, err, *words):
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(out, "", "nothing on stdout on a refusal")
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("datastash engine-token: "), err)
        for w in words:
            self.assertIn(w, err)


class Command(EngineToken):
    def test_engine_token_is_a_command(self):  # 1
        self.cmd()
        self.assertIn("engine-token", ds.command_table())
        self.assertEqual(getattr(ds, "ENGINE_TOKEN_PATH", None), ENGINE_TOKEN_PATH)


class Success(EngineToken):
    def test_the_token_alone_on_stdout_one_post_on_the_computers_sign_in(self):  # 2, 8
        fn = self.cmd()
        rc, out, err = self.run_cmd(fn, [])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(out, TOKEN + "\n")
        self.assertEqual(err, "")
        calls = self.token_calls()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertEqual(len(self.sent), 1, self.sent)
        self.assertEqual(calls[0][0], "POST")
        self.assertIsInstance(calls[0][2], ds.ComputerCall)
        self.assert_not_on_disk(TOKEN)

    def test_a_long_token_is_printed_and_never_kept(self):  # 2, 8
        fn = self.cmd()
        self.reply = answer(ODD_TOKEN)
        rc, out, err = self.run_cmd(fn, [])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(out, ODD_TOKEN + "\n")
        self.assertEqual(err, "")
        self.assert_not_on_disk(ODD_TOKEN)


class Refusals(EngineToken):
    def test_401_409_503_each_one_line_naming_the_reason(self):  # 3
        fn = self.cmd()
        for status, code, word in ((401, "unauthorized", "not signed in"), (409, "no_email", "no_email"),
                                   (503, "engine_token_off", "engine_token_off")):
            with self.subTest(status=status):
                self.sent.clear()
                self.reply = ds.ApiError(status, {"error": code, "message": f"made-up message {status}"})
                rc, out, err = self.run_cmd(fn, [])
                self.assert_refused(rc, out, err, word)
                self.assertEqual(len(self.token_calls()), 1, self.sent)

    def test_no_login_on_this_computer_is_not_signed_in(self):  # 4, 8
        fn = self.cmd()
        self.reply = ds.ApiError(401, {"error": "signed_out"})
        rc, out, err = self.run_cmd(fn, [])
        self.assert_refused(rc, out, err, "not signed in")
        self.assert_not_on_disk(TOKEN)

    def test_no_answer_is_one_line(self):  # 5, 8
        fn = self.cmd()
        self.reply = OSError("made-up network failure")
        rc, out, err = self.run_cmd(fn, [])
        self.assert_refused(rc, out, err)
        self.assert_not_on_disk(TOKEN)

    def test_a_reply_with_no_token_or_a_bad_token_prints_nothing_of_it(self):  # 5, 8
        fn = self.cmd()
        bad_values = ["aaa.bbb\nccc.ddd", "aaa.bbb.ccc ddd", "not-a-token", "<html>made up</html>"]
        replies = [{"token_type": "Bearer", "expires_in": 300}, answer(None), answer(12345), ["made", "up"]]
        replies += [answer(v) for v in bad_values]
        for r in replies:
            with self.subTest(reply=r):
                self.reply = r
                rc, out, err = self.run_cmd(fn, [])
                self.assert_refused(rc, out, err)
                tok = r.get("token") if isinstance(r, dict) else None
                if isinstance(tok, str):
                    self.assertNotIn(tok, err)
                    self.assertNotIn(tok, out)
        for v in bad_values:
            self.assert_not_on_disk(v)

    def test_no_start_folder_propagates_for_run_refusing(self):  # 6
        fn = self.cmd()
        saved = ds.computer_headers

        def no_start(project, sid):
            raise ds.NoStartFolder()
        ds.computer_headers = no_start
        self.addCleanup(setattr, ds, "computer_headers", saved)
        with self.assertRaises(ds.NoStartFolder):
            fn([])
        self.assertEqual(self.token_calls(), [])


class Usage(EngineToken):
    def test_any_argument_is_usage_and_no_call(self):  # 7
        fn = self.cmd()
        for args in (["x"], ["--now"], ["update", "more"]):
            with self.subTest(args=args):
                rc, out, err = self.run_cmd(fn, args)
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(out, "")
                self.assertTrue(err.strip(), "the usage line goes to stderr")
        self.assertEqual(self.sent, [])

    def test_help_names_the_command(self):  # 7
        self.cmd()
        text = ds.command_usage("engine-token")
        self.assertTrue(text.startswith("usage:"), text)
        self.assertIn("engine-token", text)


if __name__ == "__main__":
    unittest.main()
