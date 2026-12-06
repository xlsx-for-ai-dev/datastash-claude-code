#!/usr/bin/env python3
"""Offline tests for XLI-493 (plugin 1.0.62): a new folder on a signed-in computer saves its own agent's key by itself.
Before: on this computer's own login (the emailed code), the session start in a new folder woke the MODEL with two
connector calls; the connector rides on that login, so datastash answered the key call with a pickup code (not
"collect: ready"), and the key was saved only if the model piped that code into `datastash fetch`, which the setup note
itself forbade. The agent was registered on the server and its key never reached this computer.
Now:
- The session start on a computer with its own login starts the plugin's background setup for a folder with no agent:
  register (the folder's name), its first key bound to a verifier that never leaves this process (only_if_no_key), the
  pickup, saved here mode 600 and linked to this folder. No wake and no connector step for the model; the session-start
  note says there is nothing to call.
- Never in a folder whose agent the person uninstalled, the home folder, a folder left off, or with no login here.
- One setup per folder at a time: the person's typed /datastash:install in the same folder, after or during the
  background setup, finds the key and says Done (no second register, no second key).
- A computer with no login of its own (a connector sign-in only) keeps the 1.0.21 wake (collect: ready).
XLI-585 (D1): the background setup (fleet-setup) and the wake are gone; the cases left cover login_install's folder lock.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli493.py"""
import json
import os
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ANSWER, KEY, OWN, WB, Base, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

REFRESH, ACCESS = "dsrt_" + "r" * 40, "dsat_" + "a" * 40
LOGIN_ANSWER, GRANT = "dsak_" + "g" * 43, "99999999-8888-7777-6666-555555555555"
FILES = ("LOGIN_FILE", "LOGIN_REFRESH_FILE", "LOGIN_ACCESS_FILE", "LOGIN_LOCK_FILE", "EMAIL_LOGIN_FILE", "FLEET_LOGIN_FILE",
         "FLEET_KEY_FILE")


class NewFolderKey(Base):
    def setUp(self):
        super().setUp()
        for k in FILES + ("_keychain_set", "setup_row_kick", "computer_signed_in"):
            self.saved.setdefault(k, getattr(ds, k))
        for k in FILES:
            setattr(ds, k, os.path.join(ds.CONF, os.path.basename(getattr(ds, k))))
        ds._keychain_set = lambda token: False
        ds.setup_row_kick = lambda agent, here: None
        ds.computer_signed_in = lambda deep=False: True
        os.makedirs(ds.STATE, exist_ok=True)
        self.answers.update({
            ds.AGENT_REGISTER_PATH: (200, {"agent_id": OWN, "name": "web-app", "notes_tabs": [{"workbook_id": WB}]}),
            ds.AGENT_KEY_PATH: (200, {"pickup_code": "pickup-code-123456"}),
            ds.PICKUP_PATH: (200, {"agent_id": OWN, "name": "web-app", "key": KEY, "answer_key": ANSWER}),
        })

    def signed_in(self):
        """This computer signed in with the emailed code (no agent in this folder yet)."""
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))

    def start_inp(self, sid="s1", folder=None):
        self.session_in(folder or self.folder)  # XLI-669: a SessionStart there is a session started in that folder
        return {"session_id": sid, "cwd": folder or self.folder, "hook_event_name": "SessionStart",
                "transcript_path": self.transcript(sid)}

    def paths(self):
        return [c[1] for c in self.calls]

    def test_two_setups_of_one_folder_at_once_register_once(self):
        self.signed_in()
        gate, started = threading.Event(), threading.Event()
        real = ds.http

        def slow_http(method, path, *a, **k):
            if path == ds.AGENT_REGISTER_PATH and not started.is_set():
                started.set()
                gate.wait(5)
            return real(method, path, *a, **k)
        ds.http = slow_http
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("bg", ds.login_install("web-app", self.folder)))
        t.start()
        started.wait(5)
        t2 = threading.Thread(target=lambda: out.setdefault("typed", ds.login_install("web-app", self.folder)))
        t2.start()
        t2.join(0.5)
        self.assertTrue(t2.is_alive(), "the second setup did not wait for the first")
        gate.set()
        t.join(5)
        t2.join(5)
        self.assertEqual((out["bg"], out["typed"]), (ds.DONE_LINE, ds.DONE_LINE))
        self.assertEqual(self.paths().count(ds.AGENT_REGISTER_PATH), 1)
        self.assertEqual(self.paths().count(ds.AGENT_KEY_PATH), 1)

    def test_a_folder_lock_held_too_long_gives_the_try_again_line(self):
        self.signed_in()
        keep = ds.FOLDER_SETUP_WAIT
        ds.FOLDER_SETUP_WAIT = 0.5
        self.addCleanup(setattr, ds, "FOLDER_SETUP_WAIT", keep)
        with ds._FolderSetupLock(self.folder) as held:
            self.assertTrue(held)
            out = {}
            t = threading.Thread(target=lambda: out.setdefault("v", ds.login_install("web-app", self.folder)))
            t.start()
            t.join(5)
        self.assertEqual(out["v"], ds.INSTALL_FAILED_LINE)
        self.assertNotIn(ds.AGENT_REGISTER_PATH, self.paths())


if __name__ == "__main__":
    unittest.main()
