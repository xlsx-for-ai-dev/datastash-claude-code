#!/usr/bin/env python3
"""Offline tests for XLI-723 part B: key heal never asks for a per-agent key for an agent the computer sign-in serves.
The Mac case (12-06): after the adopt, an adopted agent's old record and its revoked key file were still on disk, its
old key was refused, and the first refused call asked datastash for a fresh key (a new live key 3 s after the adopt).
Now, on the computer sign-in, before any ask:
- the background key heal (session start / prompt hook) and the listener's refused-key paths (own_rekey, then
  _listen_heal) first ask datastash whom the agent's folder answers as (signin_serves). This agent: no ask, quiet, one
  log line. No answer from datastash: no ask either.
- an agent the sign-in does not serve (another id, or not found) still heals, as before.
- end to end (3 adopted agents with old records and revoked key files): nothing is minted on any path and the old key
  files go in the background helper, even with slow lookups.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_no_key_for_adopted.py"""
import io
import json
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, REFRESH  # noqa: E402
from test_install import ANSWER, KEY, OWN, WB  # noqa: E402
import test_xli493  # noqa: E402  (the module, so its own tests are not collected here)
from test_xli493 import ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

NAME = "agent-g"
OTHER = "0e0e0e0e-5f5f-4a6a-8b7b-8c8c8c8c8c8c"
NEWKEY = "ldgr_ag_" + "n" * 40
PROOF = "p" * 43
LIST_ID = "12345678-1234-1234-1234-123456789abc"
NOT_ASKED = "key heal: not asked"


def own_tests_only(cls):
    """Only the class's own tests run here (the base classes' tests are their files')."""
    for base in cls.__mro__[1:]:
        for n in vars(base):
            if n.startswith("test_") and n not in vars(cls):
                setattr(cls, n, None)
    return cls


@own_tests_only
class Base(test_xli493.NewFolderKey):
    """The computer sign-in (the emailed code, computer credential) with an old keyed agent in this folder: its config,
    id and proof here, its key refused (the adopt revoked it)."""

    def setUp(self):
        super().setUp()
        for k in ("NOTICES_FILE", "listener_running", "_sleep", "_folder_agent_lookup", "OLD_KEYS_TRASH"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.NOTICES_FILE = os.path.join(ds.STATE, "notices.json")
        ds.listener_running = lambda s: (False, {})
        ds._sleep = lambda sec, parent: None
        getattr(ds, "_SIGNIN_SERVES", {}).clear()
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))
        self.assertTrue(ds.computer_cred())
        self.answers.update({
            ds.AGENTS_LIST_PATH: (200, {"list_id": LIST_ID, "agents": [{"agent_id": OWN, "name": NAME,
                                                                        "visibility": "public"}]}),
            ds.AGENT_REGISTER_PATH: (200, {"agent_id": OWN, "name": NAME, "already_registered": True,
                                           "notes_tabs": [{"workbook_id": WB}]}),
            ds.AGENT_KEY_PATH: (200, {"pickup_code": "pickup-code-123456"}),
            ds.PICKUP_PATH: (200, {"agent_id": OWN, "name": NAME, "key": NEWKEY, "answer_key": ANSWER}),
        })
        self.agent = ds.save_agent(NAME, OWN, KEY, WB, self.folder, proof=PROOF)
        ds.set_flag(self.agent, "key_refused", 1)
        self.lookup = {ds.folder_key(self.folder): (OWN, True)}
        self.looked = []

        def lookup(here, me=None):
            self.looked.append(here)
            return self.lookup.get(ds.folder_key(here), (None, ds.FOLDER_NOT_FOUND))
        ds._folder_agent_lookup = lookup

    def key_calls(self):
        return [c for c in self.calls if c[1] == ds.AGENT_KEY_PATH]

    def registers(self):
        return [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]

    def logged(self, s=NAME):
        try:
            with open(ds.log_path(s)) as f:
                return f.read()
        except OSError:
            return ""

    def rec(self, s=NAME):
        """The agent's old local record, as a listener or helper that started before the adopt holds it (on the computer
        sign-in agent_for no longer names it: XLI-556)."""
        return next(a for a in ds.all_agents() if a["slug"] == s)

    def background(self):
        """The background key heal's own step (cmd_key_heal runs key_heal; so does the listener's _listen_heal)."""
        return ds.key_heal(self.rec(), self.folder)

    def listener(self, s=NAME, folder=None):
        """The listener's refused call: its own rekey first, then the heal (as the listen loop does)."""
        agent = self.rec(s)
        if ds.own_rekey(agent, ds._key_digest(ds.read_key(s) or "")):
            return "rekeyed"
        return ds._listen_heal(agent, folder or self.folder, "s1", None)

    def nothing_minted(self):
        self.assertEqual((len(self.key_calls()), len(self.registers())), (0, 0), "a key was asked for")
        self.assertEqual(ds.read_key(NAME), KEY)  # the key file is unchanged
        self.assertEqual(ds._read_notices(), {})  # nothing told to the person


@own_tests_only
class ServedAgent(Base):
    def test_background_key_heal_asks_no_key_for_an_agent_the_signin_serves(self):
        self.assertEqual(self.background(), "served")
        self.nothing_minted()
        self.assertIn(NOT_ASKED, self.logged())

    def test_session_start_on_the_computer_signin_starts_no_key_heal(self):
        self.session_in(self.folder)
        self.assertFalse(ds.key_heal_kick({"session_id": "s1", "cwd": self.folder, "hook_event_name": "SessionStart"}))
        self.assertEqual([a for a, _cwd in self.spawned if "key-heal" in a], [])

    def test_listener_rekey_asks_no_key_for_an_agent_the_signin_serves(self):
        self.assertFalse(ds.own_rekey(self.rec(), ds._key_digest(KEY)))
        self.nothing_minted()

    def test_listener_heal_asks_no_key_for_an_agent_the_signin_serves(self):
        self.assertIsNone(ds._listen_heal(self.rec(), self.folder, "s1", None))
        self.nothing_minted()
        self.assertIn(NOT_ASKED, self.logged())

    def test_no_answer_from_datastash_still_no_key(self):
        for answer in ((None, False), (None, True)):
            getattr(ds, "_SIGNIN_SERVES", {}).clear()
            self.lookup[ds.folder_key(self.folder)] = answer
            self.background()
            self.assertIsNone(self.listener())
            self.nothing_minted()

    def test_the_log_line_names_no_agent_and_no_id(self):
        self.background()
        lines = [x for x in self.logged().splitlines() if NOT_ASKED in x]
        self.assertEqual(len(lines), 1, "no 'not asked' line")
        line = lines[0]
        self.assertNotIn(OWN, line)
        self.assertNotIn(NAME, line)
        self.assertNotIn("ldgr_ag_", self.logged())


@own_tests_only
class NotServed(Base):
    """The fixture is live: an agent the computer sign-in does not serve asks the key route, on every path."""

    def test_another_id_background_heal_asks_once(self):
        self.lookup[ds.folder_key(self.folder)] = (OTHER, True)
        self.assertEqual(self.background(), "fixed")
        self.assertEqual(len(self.key_calls()), 1)
        self.assertEqual(ds.read_key(NAME), NEWKEY)

    def test_not_found_listener_rekey_asks(self):
        self.lookup[ds.folder_key(self.folder)] = (None, ds.FOLDER_NOT_FOUND)
        self.assertEqual(self.listener(), "rekeyed")
        self.assertEqual((len(self.registers()), len(self.key_calls())), (1, 1))

    def test_another_id_listener_heal_asks(self):
        self.lookup[ds.folder_key(self.folder)] = (OTHER, True)
        self.assertEqual(ds._listen_heal(self.rec(), self.folder, "s1", None), "fixed")
        self.assertEqual(len(self.key_calls()), 1)

    def test_old_signin_never_looks_up(self):
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)  # an old sign-in: no computer credential
        self.assertEqual(ds._listen_heal(self.rec(), self.folder, "s1", None), "fixed")
        self.assertEqual(self.looked, [])


@own_tests_only
class CachedNo(Base):
    """XLI-727: a cached "no" (the sign-in did not serve this agent) is kept only SIGNIN_SERVES_UNKNOWN_SECONDS; after
    that datastash is asked again, so an agent adopted later gets no per-agent key. A "yes" stays for the process."""

    def age(self, answer):
        """The cache entry for this agent, set older than the window (the clock is not patched: ds.time is global)."""
        ds._SIGNIN_SERVES[OWN.lower()] = (answer, time.time() - ds.SIGNIN_SERVES_UNKNOWN_SECONDS - 1)

    def test_a_cached_no_is_asked_again_after_the_window_and_own_rekey_mints_nothing(self):
        self.lookup[ds.folder_key(self.folder)] = (OTHER, True)
        self.assertIs(ds.signin_serves(self.rec(), self.folder), False)  # primed with no heal and no rekey
        self.assertEqual(len(self.looked), 1)
        self.age(False)
        self.lookup[ds.folder_key(self.folder)] = (OWN, True)  # adopted now: the folder answers the agent's own id
        self.assertFalse(ds.own_rekey(self.rec(), ds._key_digest(KEY)))
        self.nothing_minted()
        self.assertEqual(len(self.looked), 2)

    def test_a_cached_no_is_asked_again_after_the_window_and_listen_heal_mints_nothing(self):
        self.age(False)
        self.assertIsNone(ds._listen_heal(self.rec(), self.folder, "s1", None))
        self.nothing_minted()
        self.assertEqual(len(self.looked), 1)
        self.assertIn(NOT_ASKED, self.logged())

    def test_a_no_is_reused_inside_the_window_and_a_yes_is_kept_past_it(self):
        self.lookup[ds.folder_key(self.folder)] = (OTHER, True)
        self.assertIs(ds.signin_serves(self.rec(), self.folder), False)
        self.lookup[ds.folder_key(self.folder)] = (OWN, True)
        self.assertIs(ds.signin_serves(self.rec(), self.folder), False)  # inside the window: reused, not asked
        self.assertEqual(len(self.looked), 1)
        self.age(True)
        self.lookup[ds.folder_key(self.folder)] = (OTHER, True)
        self.assertIs(ds.signin_serves(self.rec(), self.folder), True)  # a yes is kept for the process
        self.assertEqual(len(self.looked), 1)


@own_tests_only
class MacCase(Base):
    """12-06 Mac, end to end: the computer sign-in after the adopt, 3 adopted agents (old records, revoked key files,
    key refused). A session start in one of their folders, the key heal on every path, then the old-keys helper with
    slow lookups (2 s each): 0 key-route calls, 0 register calls, and every old key file gone from the config folder."""

    SLOW = 2.0
    maxDiff = None

    def setUp(self):
        super().setUp()
        root = os.path.dirname(self.folder)
        self.trash = os.path.join(root, "home-trash")
        os.makedirs(self.trash)
        ds.OLD_KEYS_TRASH = self.trash
        ds._FOLDER_KEYS.clear()
        ids = {NAME: OWN, "spm-2": "0d0d0d0d-4e4e-4f5f-b060-717171717171",
               "test3": "0c0c0c0c-3d3d-4e4e-af5f-606060606060"}
        self.folders = {NAME: self.folder}
        for s in ("spm-2", "test3"):
            self.folders[s] = os.path.join(root, s + "-work")
            os.makedirs(self.folders[s])
            a = ds.save_agent(s, ids[s], "ldgr_ag_" + s[0] * 40, WB, self.folders[s], proof=PROOF)
            ds.set_flag(a, "key_refused", 1)
        self.answers[ds.AGENTS_LIST_PATH][1]["agents"] = [{"agent_id": i, "name": s, "visibility": "public"}
                                                          for s, i in ids.items()]
        ds.write_private(os.path.join(ds.STATE, "adopted.json"), json.dumps(ids))
        self.ids = ids
        self.gate, self.closed = threading.Event(), False
        self.addCleanup(self.release)
        main = threading.main_thread()

        def lookup(here, me=None):
            self.looked.append(here)
            if threading.current_thread() is not main:  # the hook's own thread (the base): held, then no answer
                self.gate.wait(30)
                return None, False
            time.sleep(self.SLOW)  # a Mac-speed lookup
            fk = ds.folder_key(here)
            return next(((i, True) for s, i in ids.items() if ds.folder_key(self.folders[s]) == fk),
                        (None, ds.FOLDER_NOT_FOUND))
        ds._folder_agent_lookup = lookup

    def release(self):
        self.closed = True
        self.gate.set()

    def files_left(self):
        return sorted(s for s in self.ids if os.path.exists(ds.key_path(s)) or os.path.exists(ds.conf_path(s)))

    def test_mac_after_adopt_no_key_minted_and_old_files_go_in_the_background(self):
        self.session_in(self.folder)
        inp = {"session_id": "s1", "cwd": self.folder, "hook_event_name": "SessionStart"}
        ds.hook_input = lambda: inp
        t0 = time.time()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_check([]), 0)
        hook_secs = time.time() - t0
        left_after_hook = self.files_left()
        old_keys = [a for a, _cwd in self.spawned if "old-keys" in a]
        # the key heal on every path: a key-heal helper the hook started (none on the computer sign-in), and for each
        # adopted agent the listener that started before the adopt (its own rekey, then the heal) and the heal itself
        with redirect_stderr(io.StringIO()):
            for argv in [a for a, _cwd in self.spawned if "key-heal" in a]:
                ds.cmd_key_heal(argv[argv.index("key-heal") + 1:])
        for s in self.ids:
            self.listener(s, self.folders[s])
            ds.key_heal(self.rec(s), self.folders[s])
        minted = (len(self.key_calls()), len(self.registers()))
        if old_keys:
            argv = old_keys[-1]
            with redirect_stderr(io.StringIO()):
                ds.cmd_old_keys(argv[argv.index("old-keys") + 1:])
        got = {"key route calls": minted[0], "register calls": minted[1], "old-keys helper started": bool(old_keys),
               "files left after the hook": len(left_after_hook), "files left after the helper": len(self.files_left())}
        want = {"key route calls": 0, "register calls": 0, "old-keys helper started": True,
                "files left after the hook": 3, "files left after the helper": 0}
        self.assertEqual(got, want)
        self.assertLess(hook_secs, ds.HOOK_START_SECONDS + 2)
        with open(ds.log_path("enroll")) as f:
            self.assertIn("old key files removed (3)", f.read())


if __name__ == "__main__":
    unittest.main()
