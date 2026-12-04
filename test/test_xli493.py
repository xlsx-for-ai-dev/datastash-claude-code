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
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli493.py"""
import json
import os
import stat
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ANSWER, KEY, OWN, WB, Base, ds  # noqa: E402
import harness  # noqa: E402
from contextlib import redirect_stderr  # noqa: E402
import io  # noqa: E402

REFRESH, ACCESS = "dsrt_" + "r" * 40, "dsat_" + "a" * 40
LOGIN_ANSWER, GRANT = "dsak_" + "g" * 43, "99999999-8888-7777-6666-555555555555"
FILES = ("LOGIN_FILE", "LOGIN_REFRESH_FILE", "LOGIN_ACCESS_FILE", "LOGIN_LOCK_FILE", "EMAIL_LOGIN_FILE", "FLEET_LOGIN_FILE",
         "FLEET_KEY_FILE")


class NewFolderKey(Base):
    def setUp(self):
        super().setUp()
        for k in FILES + ("_keychain_set", "setup_row_kick", "computer_signed_in", "AUTO_SETUP_WAIT"):
            self.saved.setdefault(k, getattr(ds, k))
        for k in FILES:
            setattr(ds, k, os.path.join(ds.CONF, os.path.basename(getattr(ds, k))))
        ds._keychain_set = lambda token: False
        ds.setup_row_kick = lambda agent, here: None
        ds.computer_signed_in = lambda deep=False: True
        ds.AUTO_SETUP_WAIT = 0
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

    def bg(self):
        return [a for a, _cwd in self.spawned if "fleet-setup" in a]

    def run_bg(self):
        argv = self.bg()[-1]
        i = argv.index("fleet-setup")
        return ds.cmd_fleet_setup(argv[i + 1:])

    def paths(self):
        return [c[1] for c in self.calls]

    def test_the_session_start_saves_the_new_folders_key_with_no_model_step(self):
        self.signed_in()
        inp = self.start_inp()
        ds.login_setup_kick(inp)
        self.assertEqual(len(self.bg()), 1, "the session start started no background setup")
        self.assertIsNone(ds.auto_setup_wake(inp, self.folder, ds.this_session(inp)))  # no wake for the model
        self.assertEqual(ds.no_agent_setup_note(inp, self.folder, ds.this_session(inp)), ds.LOGIN_SETTING_UP_AI)
        self.assertNotIn("ledger_agent", ds.LOGIN_SETTING_UP_AI)
        self.assertEqual(self.run_bg(), 0)
        self.assertEqual(self.paths()[:3], [ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH, ds.PICKUP_PATH])
        self.assertEqual(ds.read_key("web-app"), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(ds.key_path("web-app")).st_mode), 0o600)
        self.assertEqual(ds.agent_for(self.folder)["name"], "web-app")
        self.assertEqual(ds.agent_for(self.folder)["agent_id"], OWN)
        # set up: the next session start starts nothing
        self.spawned.clear()
        ds.login_setup_kick(self.start_inp("s2"))
        self.assertEqual(self.bg(), [])

    def test_the_key_is_bound_to_this_computer_and_only_ever_this_new_agents_first_key(self):
        self.signed_in()
        ds.login_setup_kick(self.start_inp())
        self.run_bg()
        reg = [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH][0]
        key = [c for c in self.calls if c[1] == ds.AGENT_KEY_PATH][0]
        self.assertEqual((reg[2], key[2]), (ACCESS, ACCESS))  # this computer's own login, nothing else
        self.assertEqual(reg[3]["name"], "web-app")
        body = key[3]
        self.assertEqual((body["name"], body["agent_id"], body["only_if_no_key"]), ("web-app", OWN, True))
        self.assertEqual(body["agent_proof"], reg[3]["agent_proof"])
        self.assertRegex(body["code_challenge"], r"^[A-Za-z0-9_\-]{43}$")
        self.assertFalse(os.listdir(ds.PENDING) if os.path.isdir(ds.PENDING) else [])  # the verifier never hit disk

    def test_a_refused_key_saves_nothing(self):
        self.signed_in()
        self.answers[ds.AGENT_KEY_PATH] = (409, {"error": "agent_has_key"})
        ds.login_setup_kick(self.start_inp())
        self.assertEqual(self.run_bg(), 1)
        self.assertIsNone(ds.read_key("web-app"))
        self.assertNotIn(ds.PICKUP_PATH, self.paths())

    def test_a_typed_install_after_the_background_setup_says_done_and_sends_nothing_more(self):
        self.signed_in()
        ds.login_setup_kick(self.start_inp())
        self.run_bg()
        n = len(self.calls)
        v, _pid = self.slash("/datastash:install")
        self.assertIn(ds.DONE_LINE, json.dumps(v))
        with redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_bg(), 2)  # the run mark again: used once already, nothing sent
        self.assertEqual(self.paths()[n:].count(ds.AGENT_REGISTER_PATH), 0)
        self.assertEqual(self.paths()[n:].count(ds.AGENT_KEY_PATH), 0)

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

    def test_never_where_the_plugin_must_not_set_up(self):
        self.signed_in()
        home = self.start_inp(folder=ds.HOME)
        ds.login_setup_kick(home)
        gone = os.path.realpath(harness.tmpdir(self, prefix="gone-", dir=os.path.dirname(self.folder)))
        ds.write_private(ds._auto_mark_path(gone), json.dumps({"at": 1}))  # an old try: due again
        real = ds._folder_uninstalled
        ds._folder_uninstalled = lambda here: os.path.realpath(here) == gone
        self.addCleanup(setattr, ds, "_folder_uninstalled", real)
        ds.login_setup_kick(self.start_inp(folder=gone))
        self.assertEqual(self.bg(), [])

    def test_no_login_here_no_background_setup_and_the_connector_wake_stays(self):
        ds.login_setup_kick(self.start_inp())
        self.assertEqual(self.bg(), [])
        self.assertEqual(ds.cmd_fleet_setup(["--name", "web-app", "--folder", self.folder]), 2)
        self.assertEqual(self.calls, [])
        inp = self.start_inp()
        self.assertEqual(ds.auto_setup_wake(inp, self.folder, ds.this_session(inp)), ds.AUTO_SETUP_AI.format(name="web-app"))


    # --- the review (cycle 1): M1, M2, L1, L2
    def test_the_command_by_hand_is_refused_and_sends_nothing(self):
        self.signed_in()
        err = io.StringIO()
        with redirect_stderr(err):
            for argv in (["--name", "someone-else", "--folder", self.folder], [], ["--run", "0" * 32],
                         ["--run", "../x"], ["--run", "a" * 32, "--name", "x"]):
                self.assertEqual(ds.cmd_fleet_setup(argv), 2, argv)
        self.assertIn("nothing was done", err.getvalue())
        self.assertEqual(self.calls, [])
        self.assertIsNone(ds.read_key("someone-else"))

    def test_a_run_mark_works_once_only_and_only_while_fresh(self):
        self.signed_in()
        ds.login_setup_kick(self.start_inp())
        argv = self.bg()[-1]
        run = argv[argv.index("--run") + 1]
        self.assertNotIn("web-app", argv)  # the name and folder never ride on the command line
        self.assertEqual(stat.S_IMODE(os.stat(ds._setup_run_path(run)).st_mode), 0o600)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_fleet_setup(["--run", run]), 0)
            self.assertEqual(ds.cmd_fleet_setup(["--run", run]), 2)  # used: gone
        self.assertFalse(os.path.exists(ds._setup_run_path(run)))
        old = "b" * 32
        ds.write_private(ds._setup_run_path(old), json.dumps({"name": "x", "folder": self.folder, "at": 1}))
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_fleet_setup(["--run", old]), 2)  # stale
        self.assertEqual(self.paths().count(ds.AGENT_REGISTER_PATH), 1)

    def test_a_name_the_person_uninstalled_elsewhere_gets_the_next_name_and_the_old_key_is_never_saved(self):
        self.signed_in()
        other = os.path.realpath(harness.tmpdir(self, prefix="old-", dir=os.path.dirname(self.folder)))
        ds.write_private(ds._last_names_path(), json.dumps({"names": [{"name": "web-app", "folders": [other], "sids": []}]}))
        self.addCleanup(lambda: os.path.exists(ds._last_names_path()) and os.replace(
            ds._last_names_path(), os.path.join(ds.STATE, "last-names-done.json")))
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN, "name": "web-app-2", "notes_tabs": [{"workbook_id": WB}]})
        ds.login_setup_kick(self.start_inp())
        self.assertEqual(self.run_bg(), 0)
        regs = [c[3]["name"] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual(regs, ["web-app-2"])  # never "web-app": datastash would bring the uninstalled agent back
        self.assertEqual([c[3]["name"] for c in self.calls if c[1] == ds.AGENT_KEY_PATH], ["web-app-2"])
        self.assertIsNone(ds.read_key("web-app"))
        self.assertEqual(ds.read_key("web-app-2"), KEY)
        # a taken name on the server never steps onto the uninstalled one either
        self.assertTrue(ds._name_gone_elsewhere("web-app", self.folder))
        self.assertFalse(ds._name_gone_elsewhere("web-app", other))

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

    def test_a_folder_turned_off_during_the_run_never_gets_the_key(self):
        self.signed_in()
        ds.login_setup_kick(self.start_inp())
        real = ds.http
        turned = []

        def off_after_pickup(method, path, *a, **k):
            got = real(method, path, *a, **k)
            if path == ds.PICKUP_PATH:
                turned.append(1)
                ds.is_private = lambda folder: True
            return got
        keep = ds.is_private
        self.addCleanup(setattr, ds, "is_private", keep)
        ds.http = off_after_pickup
        self.assertEqual(self.run_bg(), 1)
        self.assertEqual(turned, [1])
        self.assertIsNone(ds.read_key("web-app"))


if __name__ == "__main__":
    unittest.main()
