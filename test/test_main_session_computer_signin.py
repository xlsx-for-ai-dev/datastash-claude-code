#!/usr/bin/env python3
"""Offline guard for XLI-585 (the install delete line, D1; kept by D2 and D8a): the person's main session on the
computer's sign-in behaves the same before and after each deleting part.
Fixture: this computer signed in on its own sign-in (LOGIN_FILE computer: true), a "datastash main" folder found by its
marker file (MAIN_MARKER, token in MAIN_CONF), and the person's typed dds main marking this session as their main view.
Asserts, for the listener started in that folder and in an ordinary folder of the same marked session:
- the listen target is the person (the person's own watch, never a folder agent);
- computer_listen is not called;
- no setup text ("sets it up itself", "setting it up") on stderr or in the session start's hook output;
- no call to an agent register, pickup or agent-key path;
- the same return code (pinned as seen at ec77a8a, the D1 base).
The person's listen loop is stubbed (recorded, returns at once), so nothing here can hang.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_main_session_computer_signin.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli625 as t625  # noqa: E402  (the module, so its own tests are not collected here)
from test_email_signin import ds  # noqa: E402

SID = t625.SID
TOKEN = "m" * 32  # a made-up main-folder token
SETUP_WORDS = ("sets it up itself", "setting it up", "sets it up by itself", "sets this folder's agent up")
RC_AT_BASE = 0  # _listen_start's return code here at ec77a8a (the stubbed loop's own 0, passed straight through)


class MainSessionOnComputerSignIn(t625.Base):
    def setUp(self):
        super().setUp()
        self.loops, self.folder_listens = [], []
        saved = {k: getattr(ds, k) for k in ("_listen_loop", "computer_listen", "_session_pid")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds._listen_loop = lambda agent, s, sid, printer, me=None, mine=None, project=None: \
            self.loops.append((agent, s)) or 0
        ds.computer_listen = lambda *a, **k: self.folder_listens.append(a) or 0
        ds._session_pid = lambda: None
        self.main = os.path.join(os.path.dirname(self.folder), "my main")
        os.makedirs(self.main, exist_ok=True)
        ds.write_private(os.path.join(self.main, ds.MAIN_MARKER), TOKEN + "\n")
        ds.write_private(ds.MAIN_CONF, json.dumps({"token": TOKEN}))

    def signed_in_computer(self):
        self.assertTrue(ds.computer_cred())
        self.assertIs(ds.read_json(ds.LOGIN_FILE, {}).get("computer"), True)

    def keyed_calls(self):
        gone = (ds.AGENT_REGISTER_PATH, ds.PICKUP_PATH, ds.AGENT_KEY_PATH)
        return [c[1] for c in self.calls if c[1] in gone or "/agent/key" in c[1] or "/pickup" in c[1]]

    def listen(self, cwd):
        inp = {"session_id": SID, "hook_event_name": "Stop", "cwd": cwd}
        err = io.StringIO()
        with redirect_stderr(err):
            rc = ds._listen_start(inp, None, None)
        return rc, err.getvalue()

    def no_setup_words(self, text):
        for w in SETUP_WORDS:
            self.assertNotIn(w, text)

    def check_main(self, cwd):
        self.main_typed(t625.ONE)
        self.signed_in_computer()
        out = self.hook(ds.cmd_check, {"session_id": SID, "hook_event_name": "SessionStart", "source": "startup",
                                       "cwd": cwd})
        self.no_setup_words(json.dumps(out or {}))
        rc, err = self.listen(cwd)
        self.assertEqual(rc, RC_AT_BASE)
        self.assertEqual(self.folder_listens, [])
        self.assertEqual(len(self.loops), 1)
        self.assertTrue(ds.is_person(self.loops[0][0]))
        self.assertEqual(self.loops[0][1], f"{ds.PERSON_SLUG}-{SID}")
        self.no_setup_words(err)
        self.assertNotIn("/datastash:install", err)
        self.assertEqual(self.keyed_calls(), [])

    def test_the_main_session_in_the_main_folder_listens_as_the_person(self):
        self.assertEqual(ds.main_root(self.main), os.path.realpath(self.main))
        self.check_main(self.main)

    def test_the_main_session_in_an_ordinary_folder_listens_as_the_person(self):
        self.assertIsNone(ds.main_root(self.folder))
        self.check_main(self.folder)

    def test_this_file_names_no_deleted_d1_name(self):
        with open(__file__, encoding="utf-8") as f:
            src = f.read()
        gone = ("cmd_" + "auto_name", "auto_setup_" + "wake", "auto_setup_" + "due", "AUTO_SETUP_" + "AI",
                "AUTO_SETUP_" + "RETRY", "AUTO_SETUP_" + "WAIT", "login_setup_" + "kick", "fleet_setup_" + "kick",
                "cmd_fleet_" + "setup", "SETUP_REFUSED_" + "LINE", "unlink_made_" + "stray", "likely_" + "stray",
                "_parent_" + "without")
        self.assertEqual([g for g in gone if g in src], [])


if __name__ == "__main__":
    unittest.main()
