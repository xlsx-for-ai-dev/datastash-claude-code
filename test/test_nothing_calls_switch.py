#!/usr/bin/env python3
"""Offline tests for XLI-676 (switch-off, plugin): the fleet switch's plugin side is gone, and nothing still calls it.
- The switch's names are absent from the script (its names and its string literals): the adopt list, the claim header,
  the incoming-key import, the old-key-file cleanup and its helper, the fleet-join helper and their commands.
- A login already signed in (an old sign-in with keyed agents whose folders are on this login, and a fleet key held)
  never joins: fleet_join returns None, nothing is sent, and the enroll log gets the one line "signed in already".
- The emailed code over an old sign-in posts exactly {device_code, previous_refresh_token}: no adopt list.
- A claim file in the folder adds nothing: folder calls carry only DDS-Folder (and DDS-Session).
- Session start on the computer sign-in with a leftover adopted.json and a keyed agent: no helper, nothing moved.
- Session start on an old sign-in with a fleet key: no helper; the key-heal kick still runs (XLI-585: no setup kick).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_nothing_calls_switch.py"""
import ast
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_trees  # noqa: E402
import test_fleet_key as tfk  # noqa: E402  (the module, so its own tests are not collected here)
from test_install import WB, ds  # noqa: E402

GONE = ("adopt_entries", "_adopt_over_old_signin", "_record_adopted", "remove_adopted_keys", "_move_old_agent_files",
        "_claim_head", "fleet_key_import", "old_keys_kick", "cmd_old_keys", "fleet_join_kick", "cmd_fleet_join",
        "fleet_join_gate", "_ADOPT_WHY", "_key_refused_here", "adopted.json", "DDS-Claim", ".datastash-claim",
        "old-keys", "fleet-join")
SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"
KEY_A, KEY_B = ("ldgr_ag_" + c * 40 for c in "pq")  # made-up old agent keys
AID_A, AID_B = "0a0a0a0a-1b1b-4c2c-8d3d-4e4e4e4e4e4e", "0b0b0b0b-2c2c-4d3d-9e4e-5f5f5f5f5f5f"
HELPERS = ("fleet-join", "old-keys")


def own_tests_only(cls):
    """Only the class's own tests run here (the base classes' tests are their files')."""
    for base in cls.__mro__[1:]:
        for n in vars(base):
            if n.startswith("test_") and n not in vars(cls):
                setattr(cls, n, None)
    return cls


class SwitchNamesGone(unittest.TestCase):
    def test_no_switch_name_or_literal_left_in_the_script(self):
        names, texts = set(), []
        for n in (n for _path, tree in plugin_trees() for n in ast.walk(tree)):
            if isinstance(n, ast.Name):
                names.add(n.id)
            elif isinstance(n, ast.Attribute):
                names.add(n.attr)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(n.name)
            elif isinstance(n, ast.arg):
                names.add(n.arg)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                texts.append(n.value)
        left = sorted(g for g in GONE if g in names or any(g in t for t in texts))
        self.assertEqual(left, [])


@own_tests_only
class SwitchOff(tfk.FleetKey):
    def setUp(self):
        super().setUp()
        for k in ("LOGIN_PREVIOUS_FILE", "recent_folders", "key_heal_kick"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved["computer_cred"]  # the real one: the sign-in's own record says which it is
        ds.recent_folders = lambda now=None, days=None: []
        ds._FOLDER_KEYS.clear()
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": tfk.ACCESS, "refresh_token": tfk.REFRESH,
                                                    "expires_in": 900, "answer_key": tfk.LOGIN_ANSWER,
                                                    "grant_id": tfk.GRANT})

    # --- fixtures
    def old_signin(self):
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT)  # computer=False: the old sign-in
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))
        self.assertTrue(ds.login_present())
        self.assertFalse(ds.computer_cred())

    def old_agents(self):
        root = os.path.dirname(self.folder)
        self.app, self.docs = os.path.join(root, "app"), os.path.join(root, "docs")
        for f in (self.app, self.docs):
            os.makedirs(f, exist_ok=True)
        ds.save_agent("old-a", AID_A, KEY_A, WB, self.app)
        ds.save_agent("old-b", AID_B, KEY_B, WB, self.docs)

    def hold_key(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (tfk.FLEET_KEY + "\n").encode())
        os.close(fd)

    def fleet_lines(self):
        p = ds.log_path("enroll")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [x.split(" ", 1)[1] for x in f.read().splitlines() if " fleet" in x]

    def helpers(self):
        return [a for a, _cwd in self.spawned if any(h in a for h in HELPERS)]

    def key_files(self):
        return sorted(p for s in ("old-a", "old-b", "web-app") for p in (ds.key_path(s), ds.conf_path(s))
                      if os.path.exists(p))

    def start(self, cwd):
        return self.hook(ds.cmd_check, {"session_id": SID, "hook_event_name": "SessionStart", "source": "startup",
                                        "cwd": cwd})

    # --- the tests
    def test_signed_in_old_login_never_joins_and_says_so_once(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        before = len(self.fleet_lines())
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.fleet_lines()[before:], ["fleet: not joined (signed in already)"])
        self.assertFalse(ds.computer_cred())  # the old sign-in is left as it was

    def test_emailed_code_over_an_old_signin_posts_no_adopt(self):
        self.old_signin()
        self.old_agents()
        ds._pick_up_login("waiting-code-123456")
        bodies = [c[3] for c in self.calls if c[1] == ds.DEVICE_TOKEN_PATH]
        self.assertEqual(bodies, [{"device_code": "waiting-code-123456", "previous_refresh_token": tfk.REFRESH}])

    def test_claim_file_adds_no_header(self):
        with open(os.path.join(self.folder, ".datastash-claim"), "w") as f:
            f.write("SPM\n")
        facts = ("DDS-Host", "DDS-OS-User")  # XLI-1057: this computer's facts (test_xli963_6b_facts.py), no claim header
        self.assertEqual(sorted(h for h in ds._folder_headers(self.folder, SID) if h not in facts),
                         sorted([ds.FOLDER_HEADER, ds.SESSION_HEADER]))
        self.assertEqual(sorted(h for h in ds._detached_headers(self.folder) if h not in facts), [ds.FOLDER_HEADER])

    def test_computer_signin_start_with_leftover_adopted_starts_no_helper_and_moves_nothing(self):
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT, computer=True)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))
        self.assertTrue(ds.computer_cred())
        self.old_agents()
        ds.ensure_dirs()
        ds.write_private(os.path.join(ds.STATE, "adopted.json"), json.dumps({"old-a": AID_A, "old-b": AID_B}))
        files = self.key_files()
        self.start(self.app)
        self.assertEqual(self.helpers(), [])
        self.assertEqual(self.key_files(), files)

    def test_old_signin_start_with_a_fleet_key_starts_no_helper_and_kicks_heal(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        kicks = []
        ds.key_heal_kick = lambda inp: kicks.append("heal")
        self.start(self.app)
        self.assertEqual(self.helpers(), [])
        self.assertEqual(kicks, ["heal"])  # XLI-585: the setup kick is gone
        self.assertEqual([c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH], [])


if __name__ == "__main__":
    unittest.main()
