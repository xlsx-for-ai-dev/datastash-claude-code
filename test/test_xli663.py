#!/usr/bin/env python3
"""Offline tests for XLI-663 (the zero-touch fleet switch, plugin part A; removed by XLI-676 with the switch).
- A login still on an old sign-in (login_present() and not computer_cred()) whose old agents' own linked folders are on
  this login sends the adopt list (one {folder, agent_key} per such agent) on the fleet join and on the emailed code, so
  datastash keeps those same agents. Never on a fresh sign-in, never on the computer sign-in, never with an empty list
  (then today's request, byte for byte).
- The fleet join over an old sign-in answered 403 adopt_not_allowed: nothing saved, no fleet-refused mark, the old
  sign-in and every key file untouched, one log line without a key.
- An answer naming adopted agents: state/adopted.json {slug: agent_id} (mode 600) and one sign-in line per agent.
- The session's own folder holding .datastash-claim (exactly an agent name) adds DDS-Claim to every folder call's
  headers (the plugin's own and the connector helper's), until an answer names that agent; then the file is deleted.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli663.py"""
import io
import json
import os
import stat
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as tes  # noqa: E402  (the modules, so their own tests are not collected here)
import test_fleet_key as tfk  # noqa: E402
from computer_fixture import computer_sign_in  # noqa: E402
from test_install import WB, ds  # noqa: E402

KEY_A, KEY_B, KEY_C = ("ldgr_ag_" + c * 40 for c in "pqs")  # made-up old agent keys
AID_A, AID_B = "0a0a0a0a-1b1b-4c2c-8d3d-4e4e4e4e4e4e", "0b0b0b0b-2c2c-4d3d-9e4e-5f5f5f5f5f5f"
AID_C, AID_SPM = "0c0c0c0c-3d3d-4e4e-af5f-606060606060", "0d0d0d0d-4e4e-4f5f-b060-717171717171"
SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"


def own_tests_only(cls):
    """Only the class's own tests run here (the base classes' tests are their files')."""
    for base in cls.__mro__[1:]:
        for n in vars(base):
            if n.startswith("test_") and n not in vars(cls):
                setattr(cls, n, None)
    return cls


def adopt_of(body):
    return sorted((e["folder"], e["agent_key"]) for e in body.get("adopt", []))


class OldAgents:
    """A login still on an old sign-in (made before 1.0.97: no computer credential) with old keyed agents A (folder app)
    and B (folder docs), each key in its mode-600 file in the config folder."""

    def old_signin(self):
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT)  # computer=False: the old sign-in
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))

    def old_agents(self):
        root = os.path.dirname(self.folder)
        self.app, self.docs = os.path.join(root, "app"), os.path.join(root, "docs")
        for f in (self.app, self.docs):
            os.makedirs(f, exist_ok=True)
        ds.save_agent("old-a", AID_A, KEY_A, WB, self.app)
        ds.save_agent("old-b", AID_B, KEY_B, WB, self.docs)
        self.want = sorted([(ds.folder_key(self.app), KEY_A), (ds.folder_key(self.docs), KEY_B)])

    def key_files(self):
        out = {}
        for s in ("old-a", "old-b", "old-c"):
            for p in (ds.key_path(s), ds.conf_path(s)):
                if os.path.exists(p):
                    with open(p) as f:
                        out[p] = f.read()
        return out

    def adopted_answer(self, base):
        return dict(base, adopted=[{"agent_id": AID_A, "name": "old-a", "folder": ds.folder_key(self.app)},
                                   {"agent_id": AID_B, "name": "old-b", "folder": ds.folder_key(self.docs)}])

    def no_key_text_anywhere(self, *texts):
        for k in (KEY_A, KEY_B, KEY_C):
            for t in texts:
                self.assertNotIn(k, str(t))
            keyfiles = {os.path.realpath(ds.key_path(s)) for s in ("old-a", "old-b", "old-c")}
            for d, _dirs, files in os.walk(ds.CONF):
                for n in files:
                    p = os.path.join(d, n)
                    if os.path.realpath(p) in keyfiles:
                        continue
                    with open(p, "rb") as f:
                        self.assertNotIn(k.encode(), f.read(), p)


@own_tests_only
class FleetOverOldSignIn(OldAgents, tfk.FleetKey):
    def setUp(self):
        super().setUp()
        self.saved.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved["computer_cred"]  # this file covers the computer credential itself
        self.saved.setdefault("recent_folders", ds.recent_folders)
        ds.recent_folders = lambda now=None, days=None: []
        ds._FOLDER_KEYS.clear()

    def hold_key(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (tfk.FLEET_KEY + "\n").encode())
        os.close(fd)

    def joins(self):
        return [c[3] for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]

    # 1
    def test_fleet_join_over_an_old_signin_sends_adopt_for_both_folders(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        self.assertFalse(ds.computer_cred())
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        joins = self.joins()
        self.assertEqual(len(joins), 1)
        self.assertEqual(adopt_of(joins[0]), self.want)
        self.assertEqual(joins[0]["fleet_key"], tfk.FLEET_KEY)
        self.assertEqual(joins[0]["previous_refresh_token"], tfk.REFRESH)  # the old sign-in is named, so one per computer
        self.assertTrue(ds.computer_cred())  # the fleet sign-in replaced the old one

    def test_adopted_answer_on_the_fleet_join_writes_the_adopted_list(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        self.answers[ds.FLEET_JOIN_PATH] = (200, self.adopted_answer(self.answers[ds.FLEET_JOIN_PATH][1]))
        ds.fleet_join()
        path = os.path.join(ds.STATE, "adopted.json")
        self.assertEqual(ds.read_json(path, {}), {"old-a": AID_A, "old-b": AID_B})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    # 9 (empty_list_no_join_over_signin, adopt_only_with_old_signin: fleet half)
    def test_empty_list_no_join_over_signin(self):
        self.old_signin()
        self.hold_key()
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.joins(), [])
        self.assertFalse(ds.computer_cred())

    def test_adopt_only_with_old_signin_fresh_fleet_join_sends_no_adopt(self):
        self.old_signin()
        self.old_agents()
        ds._forget_login()  # no login at all: stale key files only
        self.assertFalse(ds.login_present())
        self.hold_key()
        ds.fleet_join()
        joins = self.joins()
        self.assertEqual(len(joins), 1)
        self.assertNotIn("adopt", joins[0])

    def test_no_join_over_the_computer_signin(self):
        self.old_agents()
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT, computer=True)
        self.hold_key()
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.joins(), [])

    # 10
    def test_join_403_keeps_old_login(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        self.answers[ds.FLEET_JOIN_PATH] = (403, {"error": "adopt_not_allowed"})
        before = {p: open(p).read() for p in (ds.LOGIN_FILE, ds.LOGIN_REFRESH_FILE)}
        keys = self.key_files()
        line = ds.fleet_join()
        self.assertIsNone(line)
        self.assertNotEqual(line, ds.FLEET_REFUSED_LINE)
        self.assertEqual(len(self.joins()), 1)
        self.assertFalse(os.path.exists(os.path.join(ds.STATE, "fleet-refused.json")))  # the key stays usable later
        self.assertFalse(ds.computer_cred())
        self.assertEqual({p: open(p).read() for p in before}, before)  # the old sign-in untouched
        self.assertEqual(self.key_files(), keys)  # every key file untouched
        self.assertFalse(os.path.exists(ds.FLEET_LOGIN_FILE))
        self.assertFalse(os.path.exists(os.path.join(ds.STATE, "adopted.json")))
        with open(ds.log_path("enroll")) as f:
            lines = [ln for ln in f if "adopt_not_allowed" in ln]
        self.assertEqual(len(lines), 1)
        self.no_key_text_anywhere(line, tfk.FLEET_KEY)
        self.assertIsNone(ds.fleet_join())  # tried again at the next start (no mark), still nothing changed
        self.assertEqual(len(self.joins()), 2)

    # 7
    def test_home_only_linked_agent_not_sent(self):
        self.old_signin()
        self.old_agents()
        ds.save_agent("old-c", AID_C, KEY_C, WB, ds.HOME)  # the home folder: its record, never a link
        c = ds.read_json(ds.conf_path("old-c"), {})
        c["projects"] = [os.path.realpath(ds.HOME), "/"]  # an old link to home or "/" never counts either
        ds.write_private(ds.conf_path("old-c"), json.dumps(c))
        self.assertEqual(sorted((e["folder"], e["agent_key"]) for e in ds.adopt_entries()), self.want)

    # 11
    def test_folder_not_on_this_login_not_sent(self):
        self.old_signin()
        self.old_agents()
        ds.save_agent("old-c", AID_C, KEY_C, WB, self.folder)
        c = ds.read_json(ds.conf_path("old-c"), {})
        c["projects"] = [os.path.join(os.path.dirname(self.folder), "not-here", "gone")]
        ds.write_private(ds.conf_path("old-c"), json.dumps(c))
        self.assertEqual(sorted((e["folder"], e["agent_key"]) for e in ds.adopt_entries()), self.want)

    def test_agent_with_no_key_file_not_sent(self):
        self.old_signin()
        self.old_agents()
        os.replace(ds.key_path("old-b"), os.path.join(os.path.dirname(self.folder), "moved-old-b.key"))
        self.assertEqual([(e["folder"], e["agent_key"]) for e in ds.adopt_entries()], [self.want[0]])

    def test_multi_folder_agent_sends_the_most_recent_folder(self):
        self.old_signin()
        self.old_agents()
        third = os.path.join(os.path.dirname(self.folder), "app-2")
        os.makedirs(third)
        ds.save_agent("old-a", AID_A, KEY_A, WB, third)  # old-a now linked to app and app-2
        self.assertEqual([e["folder"] for e in ds.adopt_entries() if e["agent_key"] == KEY_A], [ds.folder_key(self.app)])
        ds.recent_folders = lambda now=None, days=None: [os.path.realpath(third)]
        self.assertEqual([e["folder"] for e in ds.adopt_entries() if e["agent_key"] == KEY_A], [ds.folder_key(third)])

    # 8
    def test_no_key_text_in_any_log_or_output(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        self.answers[ds.FLEET_JOIN_PATH] = (200, self.adopted_answer(self.answers[ds.FLEET_JOIN_PATH][1]))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            line = ds.fleet_join()
        self.no_key_text_anywhere(line, out.getvalue(), err.getvalue())


@own_tests_only
class EmailCodeOverOldSignIn(OldAgents, tes.EmailSignIn):
    def setUp(self):
        super().setUp()
        self.saved_files.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved_files["computer_cred"]
        self.saved_files.setdefault("recent_folders", ds.recent_folders)
        ds.recent_folders = lambda now=None, days=None: []
        ds._FOLDER_KEYS.clear()
        self.session_started(sid=SID)

    def token_bodies(self):
        return [c[3] for c in self.calls if c[1] == ds.DEVICE_TOKEN_PATH]

    # 2
    def test_emailed_code_body_carries_adopt(self):
        self.old_signin()
        self.old_agents()
        self.assertEqual(ds._pick_up_login(tes.WAITING), "same")  # the same grant: kept in place, now the computer's
        body = self.token_bodies()[0]
        self.assertEqual(adopt_of(body), self.want)
        self.assertEqual(body["device_code"], tes.WAITING)
        self.assertTrue(ds.computer_cred())

    # 3
    def test_adopted_answer_writes_the_list_and_the_signin_block_names_both(self):
        self.old_signin()
        self.old_agents()
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, self.adopted_answer(self.answers[ds.DEVICE_TOKEN_PATH][1]))
        out = io.StringIO()
        with redirect_stdout(out):
            ds._pick_up_login(tes.WAITING)
            block = ds.signed_in_block(SID, "web-app", self.folder)
        path = os.path.join(ds.STATE, "adopted.json")
        self.assertEqual(ds.read_json(path, {}), {"old-a": AID_A, "old-b": AID_B})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        for n in ("old-a", "old-b"):
            self.assertEqual(block.count(f"{n} keeps its tabs, inbox and timers here."), 1, block)
        self.no_key_text_anywhere(block, out.getvalue())

    # 6
    def test_adopted_empty_or_missing_writes_nothing(self):
        self.old_signin()
        self.old_agents()
        keys = self.key_files()
        base = dict(self.answers[ds.DEVICE_TOKEN_PATH][1])
        for answer in (dict(base, adopted=[]), base):
            self.answers[ds.DEVICE_TOKEN_PATH] = (200, answer)
            ds._pick_up_login(tes.WAITING)
            self.assertFalse(os.path.exists(os.path.join(ds.STATE, "adopted.json")))
            self.assertEqual(self.key_files(), keys)
            block = ds.signed_in_block(SID, "web-app", self.folder)
            self.assertNotIn("keeps its tabs", block)

    # 9 (adopt_only_with_old_signin: emailed-code half; byte-equal body otherwise)
    def test_adopt_only_with_old_signin_emailed_code_fresh_sends_no_adopt(self):
        self.old_signin()
        self.old_agents()
        ds._forget_login()
        self.assertFalse(ds.login_present())
        ds._pick_up_login(tes.WAITING)
        self.assertEqual(self.token_bodies(), [{"device_code": tes.WAITING, "previous_refresh_token": tfk.REFRESH}])

    def test_emailed_code_with_no_entries_is_byte_equal(self):
        self.old_signin()
        ds._pick_up_login(tes.WAITING)
        self.assertEqual(self.token_bodies(), [{"device_code": tes.WAITING, "previous_refresh_token": tfk.REFRESH}])

    def test_emailed_code_on_the_computer_signin_sends_no_adopt(self):
        self.old_agents()
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT, computer=True)
        ds._pick_up_login(tes.WAITING)
        self.assertEqual(self.token_bodies(), [{"device_code": tes.WAITING, "previous_refresh_token": tfk.REFRESH}])


@own_tests_only
class Claim(tes.EmailSignIn):
    """The SPM claim (ruling B4): DDS-Claim from the session's own folder's claim file, on every folder call."""

    def signed_in(self, name):
        self.agent = computer_sign_in(self, name=name)
        self.claim = os.path.join(self.folder, ".datastash-claim")

    def write_claim(self, text):
        with open(self.claim, "w") as f:
            f.write(text)

    def fake_lookup(self, inbox, aid):
        saved = ds.mcp_tool
        self.addCleanup(setattr, ds, "mcp_tool", saved)

        def mcp_tool(call, name, args, timeout=60, path=None):
            self.seen.append(dict(call.headers))
            if name == "ledger_agent_list":
                return False, {"agents": [{"name": inbox, "agent_id": aid}]}
            return False, {"inbox": inbox}
        self.seen = []
        ds.mcp_tool = mcp_tool

    # 12
    def test_claim_header_from_own_folder(self):
        self.signed_in("spm-home")
        self.write_claim("SPM\n")
        head = ds.ComputerCall(self.folder, SID).headers
        self.assertEqual(head.get("DDS-Claim"), "SPM")
        self.assertIn(ds.FOLDER_HEADER, head)
        # an answer naming another agent: the file stays and the header goes on
        self.fake_lookup("web-app", AID_C)
        ds._folder_identity_lookup(self.folder, {"sid": SID, "proc": None})
        self.assertTrue(os.path.exists(self.claim))
        self.assertEqual(self.seen[0].get("DDS-Claim"), "SPM")
        # an answer naming SPM: the file is deleted, later calls carry no claim
        self.fake_lookup("SPM", AID_SPM)
        aid, _label, _reached = ds._folder_identity_lookup(self.folder, {"sid": SID, "proc": None})
        self.assertEqual(aid, AID_SPM)
        self.assertFalse(os.path.exists(self.claim))
        self.assertNotIn("DDS-Claim", ds.ComputerCall(self.folder, SID).headers)

    def test_helper_headers_carry_claim(self):
        self.signed_in("spm-home")
        self.write_claim("SPM")
        self.assertEqual(ds.helper_computer_headers(wait=0).get("DDS-Claim"), "SPM")

    # 13
    def test_claim_file_folder_name_only_never_matches(self):
        self.signed_in("spm")
        self.assertFalse(os.path.exists(self.claim))
        self.assertNotIn("DDS-Claim", ds.ComputerCall(self.folder, SID).headers)
        self.assertNotIn("DDS-Claim", ds.helper_computer_headers(wait=0))

    def test_claim_file_that_is_not_one_name_sends_nothing(self):
        self.signed_in("spm-home")
        for bad in ("", "SPM\nEPM", "SPM: x", "a" * 80, "\x00SPM"):
            self.write_claim(bad)
            self.assertNotIn("DDS-Claim", ds.ComputerCall(self.folder, SID).headers, repr(bad))


def kc_item(s):
    """The agent's keychain item name (its answer key), from the plugin's own table."""
    return ds._fill(ds.AGENT_KEYCHAIN[0], s)


def key_name(s):
    return os.path.basename(ds.key_path(s))


@own_tests_only
class RemoveAdoptedKeys(OldAgents, tes.EmailSignIn):
    """XLI-671 (switch, part B): on the computer sign-in, an adopted old agent's files (AGENT_FILES + its keychain answer
    key) go to the home trash folder (else deleted) once every folder of it answers the adopted agent_id and no other old
    agent with a key file still has one of its folders (663 review MEDIUM)."""

    def setUp(self):
        super().setUp()
        ds.computer_cred = lambda: True
        self.saved_files.setdefault("recent_folders", ds.recent_folders)
        ds.recent_folders = lambda now=None, days=None: []
        for k in ("_folder_agent_lookup", "_kc"):
            self.saved_files.setdefault(k, getattr(ds, k))
        self.saved_files.setdefault("OLD_KEYS_TRASH", getattr(ds, "OLD_KEYS_TRASH", None))
        ds._FOLDER_KEYS.clear()
        self.trash = os.path.join(os.path.dirname(self.folder), "home-trash")
        os.makedirs(self.trash, exist_ok=True)
        ds.OLD_KEYS_TRASH = self.trash
        self.answer, self.looked = {}, []

        def lookup(here, me=None):
            self.looked.append(here)
            return self.answer.get(ds.folder_key(here)), True
        ds._folder_agent_lookup = lookup
        self.kc = {kc_item("old-a"): "dsak_" + "a" * 43, kc_item("old-b"): "dsak_" + "b" * 43}

        def kc(op, account, value=None):
            if op == "get":
                return self.kc.get(account)
            if op == "drop":
                self.kc.pop(account, None)
            return None
        ds._kc = kc
        self.old_agents()

    def adopted(self, rec=None):
        path = os.path.join(ds.STATE, "adopted.json")
        if rec is not None:
            ds.write_private(path, json.dumps(rec))
        return ds.read_json(path, {})

    def link(self, s, *folders):
        c = ds.read_json(ds.conf_path(s), {})
        c["projects"] = list(folders)
        ds.write_private(ds.conf_path(s), json.dumps(c))

    def here(self, s):
        """Which of agent s's own files are still in the config folder."""
        return [p for p in (ds._fill(t, s) for t in ds.AGENT_FILES) if os.path.lexists(p)]

    def in_trash(self):
        out = []
        for d, _dirs, files in os.walk(self.trash):
            out += [os.path.join(d, n) for n in files]
        return out

    def moved(self, name):
        return sum(os.path.basename(p) == name for p in self.in_trash())

    def run_removal(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            ds.remove_adopted_keys()
        return out.getvalue() + err.getvalue()

    def set_aside(self, path):
        """Stand-in for an agent's removal: its file moved out of the config folder (never deleted)."""
        away = self.trash + "-test"
        os.makedirs(away, exist_ok=True)
        os.rename(path, os.path.join(away, os.path.basename(path)))

    def test_removal_after_agent_id_match_only(self):
        self.adopted({"old-a": AID_A})
        self.answer[ds.folder_key(self.app)] = AID_A
        b_files = self.here("old-b")
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertEqual(self.moved(key_name("old-a")), 1)
        self.assertEqual(self.moved(kc_item("old-a") + ".keychain"), 1)
        self.assertEqual({os.path.relpath(p, self.trash).split(os.sep)[0][:len("datastash-old-keys-")]
                          for p in self.in_trash()}, {"datastash-old-keys-"})
        self.assertNotIn(kc_item("old-a"), self.kc)
        self.assertIn(kc_item("old-b"), self.kc)
        self.assertEqual(self.here("old-b"), b_files)
        self.assertEqual(self.adopted(), {})
        with open(ds.log_path("enroll")) as f:
            self.assertIn("old key files removed for old-a", f.read())
        self.looked.clear()
        self.run_removal()  # nothing left to do: no lookup
        self.assertEqual(self.looked, [])

    def test_retry_when_mismatch(self):
        self.adopted({"old-a": AID_A})
        a_files = self.here("old-a")
        for got in (AID_C, None):
            self.answer[ds.folder_key(self.app)] = got
            self.run_removal()
            self.assertEqual(self.here("old-a"), a_files)
            self.assertEqual(self.adopted(), {"old-a": AID_A})
            self.assertEqual(self.in_trash(), [])
        self.answer[ds.folder_key(self.app)] = AID_A
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertEqual(self.adopted(), {})

    def test_no_computer_cred_nothing_done(self):
        ds.computer_cred = lambda: False
        self.adopted({"old-a": AID_A})
        self.answer[ds.folder_key(self.app)] = AID_A
        a_files = self.here("old-a")
        self.run_removal()
        self.assertEqual(self.here("old-a"), a_files)
        self.assertEqual(self.looked, [])

    def test_no_trash_deletes_none_left_in_config(self):
        os.rename(self.trash, self.trash + "-gone")
        self.adopted({"old-a": AID_A})
        self.answer[ds.folder_key(self.app)] = AID_A
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertNotIn(kc_item("old-a"), self.kc)
        self.assertFalse(os.path.exists(self.trash))
        self.assertFalse(os.path.exists(os.path.join(ds.CONF, "trash")))  # never the config folder's own trash
        for d, _dirs, files in os.walk(ds.CONF):
            for n in files:
                with open(os.path.join(d, n), "rb") as f:
                    self.assertNotIn(KEY_A.encode(), f.read(), os.path.join(d, n))
        self.assertEqual(self.adopted(), {})

    def test_unadopted_slug_files_untouched(self):
        self.adopted({"old-a": AID_A})
        self.answer.update({ds.folder_key(self.app): AID_A, ds.folder_key(self.docs): AID_B})
        b_files, keys = self.here("old-b"), self.key_files()
        self.run_removal()
        self.assertEqual(self.here("old-b"), b_files)
        self.assertEqual({p: v for p, v in self.key_files().items() if "old-b" in p},
                         {p: v for p, v in keys.items() if "old-b" in p})
        self.assertIn(kc_item("old-b"), self.kc)

    def test_no_key_in_output(self):
        self.adopted({"old-a": AID_A})
        self.answer[ds.folder_key(self.app)] = AID_A
        said = self.run_removal()
        with open(ds.log_path("enroll")) as f:
            logged = f.read()
        self.no_key_text_anywhere(said, logged)

    def test_revoked_key_files_moved(self):
        """Ruling B3: an adopt answer that skips a sent folder as 'retired' (a switched-off agent's key): that agent's
        files go the same way, with no agent_id to match."""
        ds._record_adopted({"adopted": [], "skipped": [{"folder": ds.folder_key(self.app), "why": "retired"},
                                                       {"folder": ds.folder_key(self.docs), "why": "key_refused"}]},
                           {ds.folder_key(self.app): "old-a", ds.folder_key(self.docs): "old-b"})
        self.assertEqual(self.adopted(), {"old-a": "retired"})
        b_files = self.here("old-b")
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertEqual(self.here("old-b"), b_files)
        self.assertEqual(self.adopted(), {})

    # 663 review MEDIUM: two old agents in one repo give one folder; 1.0.117 kept the last slug for it
    def test_shared_folder_live_agent_keeps_key(self):
        self.link("old-b", self.app)  # old-a and old-b both linked to app; old-a's key is the one datastash took
        self.adopted({"old-b": AID_A})  # 1.0.117's {folder: slug} kept the last slug for the folder
        self.answer[ds.folder_key(self.app)] = AID_A
        a_files, b_files = self.here("old-a"), self.here("old-b")
        self.run_removal()
        self.assertEqual(self.here("old-a"), a_files)
        self.assertEqual(self.here("old-b"), b_files)  # a live agent's folder still maps to it: kept
        self.assertEqual(self.adopted(), {"old-b": AID_A})
        self.assertEqual(self.in_trash(), [])
        # once no other keyed agent has that folder, the adopted slug's files go, once
        self.set_aside(ds.key_path("old-a"))
        self.run_removal()
        self.assertEqual(self.here("old-b"), [])
        self.assertEqual(self.moved(key_name("old-b")), 1)
        self.assertEqual(self.adopted(), {})

    def test_multi_folder_agent_waits_for_every_folder(self):
        self.link("old-a", self.app, self.docs)
        self.link("old-b")
        self.adopted({"old-a": AID_A})
        self.answer.update({ds.folder_key(self.app): AID_A, ds.folder_key(self.docs): AID_C})
        a_files = self.here("old-a")
        self.run_removal()
        self.assertEqual(self.here("old-a"), a_files)  # docs still answers another agent: its key stays
        self.answer[ds.folder_key(self.docs)] = AID_A
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertEqual(self.moved(key_name("old-a")), 1)

    def test_duplicate_slugs_for_one_agent_one_move(self):
        self.adopted({"old-a": AID_A, "old-b": AID_A})
        self.answer.update({ds.folder_key(self.app): AID_A, ds.folder_key(self.docs): AID_C})
        b_files = self.here("old-b")
        self.run_removal()
        self.assertEqual(self.here("old-a"), [])
        self.assertEqual(self.here("old-b"), b_files)
        self.assertEqual(self.adopted(), {})  # one agent: one move, its entries dropped together

    def test_duplicate_slugs_both_matching_none_moved(self):
        self.adopted({"old-a": AID_A, "old-b": AID_A})
        self.answer.update({ds.folder_key(self.app): AID_A, ds.folder_key(self.docs): AID_A})
        a_files, b_files = self.here("old-a"), self.here("old-b")
        self.run_removal()
        self.assertEqual((self.here("old-a"), self.here("old-b")), (a_files, b_files))  # which key it took is unknown
        self.assertEqual(self.in_trash(), [])
        self.assertEqual(self.adopted(), {})  # never tried again: both stay as they are

    def test_one_adopt_entry_per_folder(self):
        """The 663 review MEDIUM at its source: two old agents on one folder: only the first is sent for it."""
        self.link("old-b", self.app)
        entries = ds.adopt_entries()
        self.assertEqual([(e["slug"], e["folder"]) for e in entries], [("old-a", ds.folder_key(self.app))])


@own_tests_only
class IncomingFleetKey(FleetOverOldSignIn):
    """XLI-697 (plan e6, review R2-M1): a fleet key staged in the incoming spot is taken into the config folder by the
    plugin itself at session start (inside fleet_join), only over an old sign-in with agents to adopt, and only a regular
    file of this user's, mode 600, holding one fleet key; then the same join adopts. A machine with no login, or on the
    computer sign-in, never takes one in (a planted key can't join it to another account)."""

    def put_staged(self, text=tfk.FLEET_KEY + "\n", mode=0o600):
        d = os.path.dirname(ds.FLEET_IN_FILE)
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(ds.FLEET_IN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, text.encode())
        os.close(fd)
        os.chmod(ds.FLEET_IN_FILE, mode)

    def staged(self):
        with open(ds.FLEET_IN_FILE, "rb") as f:
            return f.read()

    def no_key_in_log(self):
        for n in os.listdir(ds.STATE):
            if n.endswith(".log"):
                with open(os.path.join(ds.STATE, n)) as f:
                    self.assertNotIn(tfk.FLEET_KEY, f.read(), n)

    def test_staged_key_is_taken_in_over_an_old_signin_and_the_join_adopts(self):
        self.old_signin()
        self.old_agents()
        self.put_staged()
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        self.assertFalse(os.path.lexists(ds.FLEET_IN_FILE))  # the staged copy is gone
        st = os.lstat(ds.FLEET_KEY_FILE)
        self.assertTrue(stat.S_ISREG(st.st_mode))
        self.assertEqual(st.st_mode & 0o777, 0o600)
        with open(ds.FLEET_KEY_FILE) as f:
            self.assertEqual(f.read(), tfk.FLEET_KEY + "\n")
        joins = self.joins()
        self.assertEqual(len(joins), 1)
        self.assertEqual(joins[0]["fleet_key"], tfk.FLEET_KEY)
        self.assertEqual(adopt_of(joins[0]), self.want)
        self.assertTrue(ds.computer_cred())
        self.no_key_in_log()

    def test_no_login_machine_never_takes_a_staged_key_and_never_joins(self):
        self.put_staged()
        self.assertFalse(ds.login_present())
        before = self.staged()
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.staged(), before)  # left where it is
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.assertEqual(self.joins(), [])
        self.assertFalse(ds.fleet_key_import(None))  # nor taken in by a direct call without agents to adopt
        self.assertFalse(ds.fleet_key_import([{"folder": "x", "agent_key": "y"}]))  # nor with no sign-in
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.no_key_in_log()

    def test_computer_signin_or_no_agents_never_takes_a_staged_key(self):
        self.old_signin()  # an old sign-in, but no agents to adopt
        self.put_staged()
        self.assertIsNone(ds.fleet_join())
        self.assertTrue(os.path.lexists(ds.FLEET_IN_FILE))
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.old_agents()
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT, computer=True)
        self.assertTrue(ds.computer_cred())
        self.assertIsNone(ds.fleet_join())
        self.assertFalse(ds.fleet_key_import([{"folder": "x", "agent_key": "y"}]))
        self.assertTrue(os.path.lexists(ds.FLEET_IN_FILE))
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
        self.assertEqual(self.joins(), [])

    def test_a_wrong_staged_file_is_not_taken_and_nothing_joins(self):
        import unittest.mock as um
        self.old_signin()
        self.old_agents()
        bad = {"open": lambda: self.put_staged(mode=0o644),
               "group": lambda: self.put_staged(mode=0o640),
               "text": lambda: self.put_staged(text="not-a-key\n"),
               "big": lambda: self.put_staged(text=tfk.FLEET_KEY + "\n" + "x" * 600),
               "owner": lambda: self.put_staged(),
               "link": lambda: (self.put_staged(), os.replace(ds.FLEET_IN_FILE, ds.FLEET_IN_FILE + ".real"),
                                os.symlink(ds.FLEET_IN_FILE + ".real", ds.FLEET_IN_FILE))}
        for case, make in bad.items():
            for p in (ds.FLEET_IN_FILE, ds.FLEET_IN_FILE + ".real"):
                if os.path.lexists(p):
                    os.unlink(p)
            make()
            if case == "owner":
                with um.patch.object(ds.os, "getuid", return_value=os.getuid() + 1):
                    self.assertIsNone(ds.fleet_join(), case)
            else:
                self.assertIsNone(ds.fleet_join(), case)
            self.assertTrue(os.path.lexists(ds.FLEET_IN_FILE), case)  # left in place
            self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE), case)
            self.assertEqual(self.joins(), [], case)
            self.assertFalse(ds.computer_cred(), case)
        self.no_key_in_log()

    def test_a_key_already_here_keeps_both(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()
        other = "dsfk_" + "z" * 43
        self.put_staged(text=other + "\n")
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        self.assertEqual(self.staged(), (other + "\n").encode())  # kept, never taken over the key here
        self.assertEqual(self.joins()[0]["fleet_key"], tfk.FLEET_KEY)

    def test_an_imported_key_refused_by_the_server_is_removed_and_never_joins_later(self):
        """Review MED-1: another account's key, imported over an old sign-in and refused (adopt_not_allowed), is
        removed, so a later signed-out start can't join that account with it."""
        self.old_signin()
        self.old_agents()
        self.put_staged()
        self.answers[ds.FLEET_JOIN_PATH] = (403, {"error": "adopt_not_allowed"})
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(len(self.joins()), 1)
        self.assertFalse(os.path.lexists(ds.FLEET_IN_FILE))
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))  # removed
        self.assertFalse(ds.computer_cred())  # the old sign-in kept
        ds._forget_login()  # later signed out
        self.answers[ds.FLEET_JOIN_PATH] = (200, {"access_token": tfk.ACCESS, "refresh_token": tfk.REFRESH,
                                                  "expires_in": 900, "answer_key": tfk.LOGIN_ANSWER,
                                                  "grant_id": tfk.GRANT, "fleet": "other"})  # would join if tried
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(len(self.joins()), 1)  # no second join
        self.no_key_in_log()

    def test_a_key_not_imported_stays_after_adopt_not_allowed(self):
        self.old_signin()
        self.old_agents()
        self.hold_key()  # put here by hand, not through the incoming spot: unchanged XLI-663 behaviour
        self.answers[ds.FLEET_JOIN_PATH] = (403, {"error": "adopt_not_allowed"})
        self.assertIsNone(ds.fleet_join())
        self.assertTrue(os.path.lexists(ds.FLEET_KEY_FILE))

    def test_session_start_takes_the_staged_key_in_and_joins(self):
        self.old_signin()
        self.old_agents()
        self.put_staged()
        self.hook(ds.cmd_check, {"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.folder})
        # XLI-715: over an old sign-in the start hands the join to its background helper (its run mark)
        run = [a for a, _cwd in self.spawned if "fleet-join" in a][0]
        self.assertEqual(ds.cmd_fleet_join(["--run", run[run.index("--run") + 1]]), 0)
        self.assertEqual(len(self.joins()), 1)
        self.assertEqual(self.joins()[0]["fleet_key"], tfk.FLEET_KEY)
        self.assertFalse(os.path.lexists(ds.FLEET_IN_FILE))


if __name__ == "__main__":
    unittest.main()
