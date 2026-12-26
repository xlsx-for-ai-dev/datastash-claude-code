#!/usr/bin/env python3
"""Offline tests for XLI-1406: `datastash fleet-key self`, run by an agent on a signed-in typed computer, makes this
box's own key with no typed proof: one POST {"self": true}, the key saved to the mode-600 fleet.key file only (no
outgoing copy, no made-here marker, so the XLI-1400 heal is not held), one fixed line with the key's NAME, never the key
or a path. Nothing is sent with no login, on a fleet login, or when a key is already here (file or env). A 409 and any
other refusal print one fixed line and save nothing. No network; a throwaway HOME (test/harness.py).
Run: python3 -I test/test_fleet_self_key.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_fleet_key as tfk  # noqa: E402  (the module, so its own tests are not collected twice)
from test_fleet_key import ACCESS, FLEET_KEY, GRANT, LOGIN_ANSWER, REFRESH, ds  # noqa: E402

NAME = "box-99999999"  # box-<first 8 of the grant id>
SAVED = f"Box key {NAME} saved on this computer (never shown). It signs this computer back in if datastash ends its sign-in by itself."
ALREADY = "This computer already has a box key."


class FleetSelfKey(tfk.FleetKey):
    # the inherited typed-create tests run once, in test_fleet_key.py
    for _n in [n for n in dir(tfk.FleetKey) if n.startswith('test_')]:
        locals()[_n] = None
    del _n

    def run_self(self, answer=(200, {"name": NAME, "fleet_key": FLEET_KEY, "expires_at": None})):
        self.answers[ds.FLEET_CREATE_PATH] = answer  # the inherited tests keep the typed create's answer
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ds.cmd_fleet_key(["self"])
        return rc, out.getvalue(), err.getvalue()

    def typed_login(self):
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))

    def write_key_file(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (FLEET_KEY + "\n").encode())
        os.close(fd)

    # success: exactly {"self": true}, mode 600, nothing else written, nothing shown
    def test_self_sends_only_self_true_saves_600_and_shows_only_the_name(self):
        self.typed_login()
        rc, out, err = self.run_self()
        self.assertEqual(rc, 0, (out, err))
        creates = self.creates()
        self.assertEqual(len(creates), 1)
        self.assertEqual(creates[0][2], ACCESS)
        self.assertEqual(creates[0][3], {"self": True})
        self.assertEqual(self.paths(), [ds.FLEET_CREATE_PATH])
        self.assertEqual(out.strip(), SAVED)
        with open(ds.FLEET_KEY_FILE) as f:
            self.assertEqual(f.read(), FLEET_KEY + "\n")
        self.assertEqual(self.mode(ds.FLEET_KEY_FILE), 0o600)
        self.assertFalse(os.path.lexists(ds.FLEET_OUT_FILE), "no outgoing copy")
        self.assertFalse(os.path.lexists(ds.FLEET_MADE_FILE), "no made-here marker: the heal must not be held")
        for text in (out, err):
            self.assertNotIn("dsfk_", text)
            self.assertNotIn(FLEET_KEY, text)
            self.assertNotIn(ds.FLEET_KEY_FILE, text)
        self.no_key_in_files(ds.CONF, skip=(ds.FLEET_KEY_FILE,))

    # nothing is sent: no login, a fleet login, a key file here, a key in the env
    def test_self_sends_nothing_with_no_login(self):
        rc, out, _err = self.run_self()
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.assertNotIn("dsfk_", out)

    def test_self_sends_nothing_on_a_fleet_login(self):
        self.typed_login()
        ds.write_private(ds.FLEET_LOGIN_FILE, json.dumps({"fleet": "other", "at": 1}))
        rc, _out, _err = self.run_self()
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))

    def test_self_sends_nothing_when_a_key_file_is_here(self):
        self.typed_login()
        self.write_key_file()
        rc, out, _err = self.run_self()
        self.assertNotEqual(rc, 0)
        self.assertIn(ds.FLEET_FILE_THERE_LINE, out)
        self.assertEqual(self.calls, [])
        with open(ds.FLEET_KEY_FILE) as f:
            self.assertEqual(f.read(), FLEET_KEY + "\n")  # never overwritten

    def test_self_sends_nothing_when_the_env_key_is_set(self):
        self.typed_login()
        os.environ["DATASTASH_FLEET_KEY"] = FLEET_KEY
        rc, _out, _err = self.run_self()
        self.assertNotEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))

    # refusals: one fixed line, nothing saved
    def test_a_409_says_the_box_already_has_a_key(self):
        self.typed_login()
        rc, out, err = self.run_self((409, {"error": "fleet_key_name_taken"}))
        self.assertNotEqual(rc, 0)
        self.assertIn(ALREADY, out + err)
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.assertFalse(os.path.lexists(ds.FLEET_OUT_FILE))

    def test_any_other_refusal_saves_nothing_and_shows_no_key(self):
        self.typed_login()
        rc, out, err = self.run_self((403, {"error": "datastash_sync_needed"}))
        self.assertNotEqual(rc, 0)
        self.assertNotIn(SAVED, out)
        self.assertNotIn("dsfk_", out + err)
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))

    def test_a_malformed_answer_saves_nothing(self):
        self.typed_login()
        for bad in ({"name": NAME, "fleet_key": "not-a-key", "expires_at": None},
                    {"name": "bad name!", "fleet_key": FLEET_KEY, "expires_at": None}):
            rc, out, _err = self.run_self((200, bad))
            self.assertNotEqual(rc, 0)
            self.assertNotIn(SAVED, out)
            self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))

    # not held: with the saved key and a cut sign-in, session start joins at once (no made-here hold)
    def test_the_saved_key_is_not_held_and_joins_after_a_cut(self):
        self.typed_login()
        rc, _out, _err = self.run_self()
        self.assertEqual(rc, 0)
        for p in (ds.LOGIN_FILE, ds.LOGIN_REFRESH_FILE, ds.LOGIN_ACCESS_FILE, ds.EMAIL_LOGIN_FILE):
            try:
                os.remove(p)
            except OSError:
                pass
        self.assertFalse(ds.login_present())
        self.calls.clear()
        line = ds.fleet_join()
        self.assertEqual(line, ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        joins = [c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]
        self.assertEqual(len(joins), 1)
        self.assertEqual(joins[0][3]["fleet_key"], FLEET_KEY)

    # the guard lets an agent run it
    def test_guard_allows_fleet_key_self(self):
        got = ds.key_path_deny({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                "tool_input": {"command": "datastash fleet-key self"}, "cwd": self.folder})
        self.assertIsNone(got)

    # the other forms still do nothing in a terminal
    def test_other_forms_stay_typed_only(self):
        for args in (["create", "x"], ["list"], ["self", "x"], []):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ds.cmd_fleet_key(args), 2, args)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
