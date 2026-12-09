#!/usr/bin/env python3
"""Offline tests for XLI-850 (owner Mac 12-08): a key repair refused only because this computer's login was still locked
(datastash_sync_needed) is asked once more after the person's own typed step unlocks the login.
Before: every prompt (and every session start) first kicks the background key repair (key_heal_kick). On the person's
typed "dds sync" it asked before the typed sync had unlocked the login, got datastash_sync_needed, saved that refusal in
its once-per-session mark and never asked again in that session; doctor showed the stale refusal.
Now:
- the typed sync (login_sync) and the typed emailed code (email_sign_in_code) note the unlock and kick one fresh ask for
  this folder's agent, in the background, through heal_claim's lock (a hook and the listener never both ask);
- an ask still out when the login was unlocked, refused, is asked again at the session's next prompt;
- at most one ask after an unlock per agent per session (HEAL_REOPENS); any other refusal is unchanged;
- doctor re-checks such a refusal (the unlock note, else one call to the login's own agent list) and never shows it as
  datastash's standing no once the login is unlocked;
- never for a private agent or in a private folder, never in a session with a main record, never a key in a line.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli850.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_refused_key_heals as trk  # noqa: E402  (modules, so their own test classes are not run again here)
import test_xli494 as t494  # noqa: E402
from test_install import ANSWER, OWN, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

WEB = "web-app"
NEWKEY = "ldgr_ag_" + "n" * 40
LIST_ID = "12345678-1234-1234-1234-123456789abc"
LOCKED = (403, {"error": "datastash_sync_needed", "message": "Nothing was done. This datastash login is not unlocked on "
                "this computer and network yet. Ask the person to type **datastash sync**."})
UNLOCKED_SINCE = "it was unlocked since, so the plugin asks for a new key again at the next prompt there."
UNLOCKED_NOW = "it is unlocked now, so the plugin asks for a new key again at the next session start."
STILL_LOCKED = "type **dds sync** in its folder to unlock it, and the plugin asks for a new key again."
STALE = "won't give this sign-in a new one: datastash refused it (datastash_sync_needed)"


def run_heals(case):
    """The detached key-heal runs started since the last call, run here (as the real background process would)."""
    runs = [a for a, _c in case.spawned if "key-heal" in a]
    out = [ds.cmd_key_heal(argv[argv.index("key-heal") + 1:]) for argv in runs[getattr(case, "ran", 0):]]
    case.ran = len(runs)
    return out


class Locked(t494.SyncAfterEmailSignIn):
    """XLI-494's emailed-code computer (sync off), then re-locked by datastash (a new network): the agent's key is
    refused and the login's agent list and key route answer datastash_sync_needed until the person's typed sync (the
    plugin's own MCP sync start) unlocks it (x-live openLoginHere)."""
    def setUp(self):
        super().setUp()
        self.unlocked = True
        real = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path in (ds.AGENTS_LIST_PATH, ds.AGENT_KEY_PATH) and not self.unlocked:
                self.calls.append((method, path, key, body))
                raise ds.ApiError(*LOCKED)
            out = real(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
            if path == ds.MCP_PATH and isinstance(body, dict) and body.get("params", {}).get("name") == "sync":
                self.unlocked = True
            return out
        ds.http = http

    def locked_and_refused(self):
        self.kept_off_then_signed_in()
        self.answers.update({
            ds.AGENTS_LIST_PATH: (200, {"list_id": LIST_ID, "agents": [{"agent_id": OWN, "name": WEB,
                                                                        "visibility": "public"}]}),
            ds.AGENT_KEY_PATH: (200, {"pickup_code": "pickup-code-123456"}),
            ds.PICKUP_PATH: (200, {"agent_id": OWN, "name": WEB, "key": NEWKEY, "answer_key": ANSWER}),
        })
        ds.set_flag(ds.agent_for(self.folder), "key_refused", 1)
        self.unlocked = False
        self.ran = len([a for a, _c in self.spawned if "key-heal" in a])

    def asks(self):
        return [c for c in self.calls if c[1] in (ds.AGENTS_LIST_PATH, ds.AGENT_KEY_PATH)]

    def mark(self):
        return ds.read_json(ds._heal_mark_path(WEB), {})


class SyncRace(Locked):
    def test_sync_prompt_with_a_refused_repair_then_the_key_is_issued_in_the_same_session(self):
        self.locked_and_refused()
        _v, pid = self.prompt("dds sync")
        self.assertEqual(run_heals(self), [1])  # the prompt's repair asked first, while still locked: refused
        self.assertEqual((self.mark().get("result"), self.mark().get("code")), ("refused", "datastash_sync_needed"))
        self.check(pid)  # the person's typed sync: the login is unlocked
        self.assertTrue(self.unlocked)
        run_heals(self)
        self.prompt("thanks")  # the next prompt of the same session
        run_heals(self)
        self.assertEqual(ds.read_key(WEB), NEWKEY)
        self.assertIsNone(ds.load_state(ds.agent_for(self.folder)).get("key_refused"))

    def test_the_typed_sync_itself_asks_once_more_and_the_synced_line_stays(self):
        self.locked_and_refused()
        _v, pid = self.prompt("dds sync")
        run_heals(self)
        n = len(self.asks())
        self.check(pid)
        self.assertEqual(run_heals(self), [0])  # the checker's own background ask, right after the unlock
        self.assertEqual(ds.read_key(WEB), NEWKEY)
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + t494.SYNCED_PLAIN)
        self.assertEqual(len([c for c in self.asks()[n:] if c[1] == ds.AGENT_KEY_PATH]), 1)
        self.assertEqual(self.mark().get("reopens"), 1)

    def test_an_ask_still_out_when_the_sync_unlocks_is_asked_again_at_the_next_prompt(self):
        self.locked_and_refused()
        _v, pid = self.prompt("dds sync")  # its repair is started, and still out
        self.check(pid)  # the unlock: the repair still holds the claim, so the checker starts no second one
        self.assertEqual(len([a for a, _c in self.spawned if "key-heal" in a]), self.ran + 1)
        self.unlocked = False  # the repair's call reached datastash before the unlock
        self.assertEqual(run_heals(self), [1])
        self.unlocked = True
        self.assertEqual(self.mark().get("result"), "refused")
        (kind, text), = ds.rekey_doctor_lines()
        self.assertEqual(kind, "note")
        self.assertTrue(text.endswith(UNLOCKED_SINCE), text)
        self.prompt("thanks")
        run_heals(self)
        self.assertEqual(ds.read_key(WEB), NEWKEY)

    def test_doctor_after_the_sync_shows_no_stale_refusal(self):
        self.locked_and_refused()
        _v, pid = self.prompt("dds sync")
        run_heals(self)
        self.check(pid)
        (kind, text), = ds.rekey_doctor_lines()  # the ask after the unlock is out, not yet answered
        self.assertEqual(kind, "note")
        self.assertNotIn(STALE, text)
        run_heals(self)
        (kind, text), = ds.rekey_doctor_lines()
        self.assertEqual(kind, "ok")
        self.assertIn("got it a new key by itself, and it works", text)
        self.assertNotIn("ldgr_ag_", text)


class Unlock(trk.Heal):
    """XLI-516's case on an emailed-code computer, its first ask refused with datastash_sync_needed in session s1."""
    def setUp(self):
        super().setUp()
        for k in ("_open_code_req", "_post_json", "_pick_up_login", "signed_in_block", "agent_private", "is_private"):
            self.saved.setdefault(k, getattr(ds, k))
        ds._open_code_req = lambda sid: {"device_code": "d" * 20, "waiting": "w" * 20}
        ds._post_json = lambda path, body, timeout=None: {}
        ds._pick_up_login = lambda waiting, email=None, switch=None: True
        ds.signed_in_block = lambda sid, name, here: "Done."
        self.ran = 0

    def refused_while_locked(self, *then):
        self.signed_in()
        self.refused_key(LOCKED, *then)
        self.assertTrue(ds.key_heal_kick(self.start_inp("s1")))
        self.assertEqual(run_heals(self), [1])
        self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))  # the clear no holds while locked

    def code(self, sid="s1"):
        return ds.email_sign_in_code(sid, "482913", None, self.folder)

    def test_the_typed_code_unlocks_and_the_key_is_issued_in_the_same_session(self):
        self.refused_while_locked(trk.PICKUP_OK)
        self.assertEqual(self.code(), ["Done."])
        self.assertEqual(run_heals(self), [0])
        self.assertEqual(ds.read_key(trk.NAME), trk.NEWKEY)
        self.assertEqual(len(self.key_calls()), 2)

    def test_one_ask_after_an_unlock_then_no_more_in_this_session(self):
        self.refused_while_locked()  # datastash keeps refusing, even after the unlock
        self.code()
        self.assertEqual(run_heals(self), [1])
        self.code()  # a second typed code: no third ask
        self.assertEqual(run_heals(self), [])
        for _ in range(5):
            self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))
        self.assertEqual(len(self.key_calls()), 2)
        (kind, text), = self.doctor()
        self.assertEqual(kind, "problem")
        self.assertIn("refused its key again after this computer was unlocked", text)
        self.assertTrue(ds.key_heal_kick(self.start_inp("s2")))  # the next session start asks again

    def test_doctor_rechecks_a_saved_locked_refusal_with_one_list_call(self):
        self.refused_while_locked()
        n = len([c for c in self.calls if c[1] == ds.AGENTS_LIST_PATH])
        (kind, text), = self.doctor()  # the login's own list answers: unlocked now
        self.assertEqual(kind, "note")
        self.assertTrue(text.endswith(UNLOCKED_NOW), text)
        self.assertEqual(len([c for c in self.calls if c[1] == ds.AGENTS_LIST_PATH]), n + 1)
        self.assertEqual(len(self.key_calls()), 1)  # doctor never asks for a key
        self.answers[ds.AGENTS_LIST_PATH] = (403, dict(LOCKED[1], agents=[{}]))  # trk's fake sets agents[0]
        (kind, text), = self.doctor()
        self.assertEqual(kind, "problem")
        self.assertTrue(text.endswith(STILL_LOCKED), text)
        self.assertNotIn(STALE, text)
        self.assertNotIn("ldgr_ag_", text)

    def test_never_for_a_private_agent_or_in_a_private_folder(self):
        for flag in ("agent_private", "is_private"):
            with self.subTest(flag=flag):
                self.tearDown()
                self.setUp()
                self.refused_while_locked(trk.PICKUP_OK)
                setattr(ds, flag, lambda x: True)
                self.code()
                self.assertEqual(run_heals(self), [])
                self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))
                self.assertEqual(len(self.key_calls()), 1)

    def test_never_in_a_session_with_a_main_record(self):
        self.refused_while_locked(trk.PICKUP_OK)
        ds.write_private(ds._main_path("s1"), json.dumps({"proc": [1, "x"]}))
        self.code()
        self.assertEqual(run_heals(self), [])
        self.assertEqual(len(self.key_calls()), 1)

    def test_any_other_refusal_is_not_asked_again_after_an_unlock(self):
        self.signed_in()
        self.refused_key((403, {"code": "agent_switched_off"}), trk.PICKUP_OK)
        self.assertTrue(ds.key_heal_kick(self.start_inp("s1")))
        run_heals(self)
        self.code()
        self.assertEqual(run_heals(self), [])
        self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))
        self.assertEqual(len(self.key_calls()), 1)
        (kind, text), = self.doctor()
        self.assertIn("the agent is switched off", text)


for _base, _classes in ((t494.SyncAfterEmailSignIn, (Locked, SyncRace)), (trk.Heal, (Unlock,))):
    for _n in [n for n in dir(_base) if n.startswith("test_")]:
        for _c in _classes:
            setattr(_c, _n, None)  # their own files run those
del _base, _classes, _n, _c

if __name__ == "__main__":
    unittest.main()
