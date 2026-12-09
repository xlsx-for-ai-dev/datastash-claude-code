#!/usr/bin/env python3
"""Offline tests for XLI-876 (owner Mac, 1.0.135/1.0.136 self-checks, 12-09): doctor's line for a saved key repair that
datastash refused only because this computer's login was still locked (datastash_sync_needed).
Before: with no unlock noted and no ask after an unlock, doctor made one call to the login's own agent list and scored
ANY failure there (datastash not reached, no sign-in token just now, any other answer) as a PROBLEM telling the person to
type dds sync: a person step for something the plugin heals by itself at the next session start (owner rule 11-28).
Now: the list answers -> note "unlocked now" (unchanged); the list refuses with datastash_sync_needed (x-live's lock
answer) -> the problem with dds sync (unchanged); anything else -> a NOTE that datastash could not be asked just now,
with no person step. The key ask itself is unchanged: the next session start asks again and heals (A).
Doctor is run the way the person runs it (cmd_doctor's printed lines). No network; a throwaway HOME and config folder,
enforced by test/harness.py.
Run: python3 -I test/test_xli876.py"""
import io
import os
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_refused_key_heals as trk  # noqa: E402  (modules, so their own test classes are not run again here)
import test_xli850 as t850  # noqa: E402
from test_xli850 import ds, run_heals  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

PERSON_STEP = "dds sync"
KEY_LINE = f'key: "{trk.NAME}":'
NOT_ASKED = ("datastash refused its key while this computer was still locked for datastash; datastash could not be "
             "asked just now whether it still is, so the plugin asks for a new key again at the next session start.")


class Base(t850.Unlock):
    def setUp(self):
        super().setUp()
        for k in ("login_token",):
            self.saved.setdefault(k, getattr(ds, k))
        self.list_fault = None  # an exception the login's agent list call raises instead of answering
        real = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.AGENTS_LIST_PATH and self.list_fault is not None:
                self.calls.append((method, path, key, body))
                raise self.list_fault
            return real(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http

    def saved_locked_refusal(self):
        self.refused_while_locked()  # session s1: the ask got datastash_sync_needed; the refusal is saved
        m = ds.read_json(ds._heal_mark_path(trk.NAME), {})
        self.assertEqual((m.get("result"), m.get("code")), ("refused", "datastash_sync_needed"))
        self.key_answers = [trk.PICKUP_OK]  # datastash would now issue a key

    def run_doctor(self):
        """cmd_doctor's printed output, as the person's `datastash doctor` shows it: (the key line(s), the summary)."""
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        try:
            with redirect_stdout(io.StringIO()) as out:
                ds.cmd_doctor([])
        finally:
            os.environ.pop("CLAUDE_PROJECT_DIR")
        lines = out.getvalue().splitlines()
        keys = [ln for ln in lines if KEY_LINE in ln]
        summary = [ln for ln in lines if ln.startswith("summary:")]
        self.assertEqual(len(summary), 1, out.getvalue())
        return keys, summary[0]

    def list_calls(self):
        return [c for c in self.calls if c[1] == ds.AGENTS_LIST_PATH]

    def assert_note_no_person_step(self):
        n = len(self.key_calls())
        keys, _summary = self.run_doctor()
        self.assertEqual(len(keys), 1, keys)
        kind, _sep, text = keys[0].partition(": ")
        self.assertEqual(kind, "note", keys[0])
        self.assertNotIn(PERSON_STEP, text)
        self.assertTrue(text.endswith(NOT_ASKED), text)
        self.assertNotIn("ldgr_ag_", text)
        self.assertEqual(len(self.key_calls()), n)  # doctor never asks for a key


class A(Base):
    """The key ask at the next session start is unchanged (green at base and after)."""
    def test_A_next_session_start_asks_and_gets_a_new_key(self):
        self.saved_locked_refusal()
        n = len(self.key_calls())
        self.assertTrue(ds.key_heal_kick(self.start_inp("s2")))  # the next session start's hook path
        self.assertEqual(run_heals(self), [0])
        self.assertEqual(len(self.key_calls()), n + 1)
        self.assertEqual(ds.read_key(trk.NAME), trk.NEWKEY)
        self.assertIsNone(ds.load_state(ds.agent_for(self.folder)).get("key_refused"))
        keys, _summary = self.run_doctor()
        self.assertEqual(len(keys), 1, keys)
        self.assertTrue(keys[0].startswith("ok: "), keys[0])
        self.assertIn("got it a new key by itself, and it works", keys[0])
        self.assertNotIn("ldgr_ag_", keys[0])

    def test_A_same_session_without_an_unlock_does_not_ask_again(self):
        self.saved_locked_refusal()
        self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))

    def test_A_next_session_start_heals_after_doctor_said_it_could_not_ask(self):
        self.saved_locked_refusal()
        self.list_fault = urllib.error.URLError("no route")
        self.run_doctor()
        self.list_fault = None  # datastash is reached again
        self.assertTrue(ds.key_heal_kick(self.start_inp("s2")))
        self.assertEqual(run_heals(self), [0])
        self.assertEqual(ds.read_key(trk.NAME), trk.NEWKEY)


class B(Base):
    """Doctor's scoring of the saved refusal (no unlock noted, no ask after an unlock)."""
    def test_B_list_answers_note_unlocked_now(self):
        self.saved_locked_refusal()
        n = len(self.list_calls())
        keys, _summary = self.run_doctor()
        self.assertEqual(len(keys), 1, keys)
        self.assertTrue(keys[0].startswith("note: "), keys[0])
        self.assertTrue(keys[0].endswith(t850.UNLOCKED_NOW), keys[0])
        self.assertGreater(len(self.list_calls()), n)

    def test_B_real_lock_stays_a_problem_naming_dds_sync(self):
        self.saved_locked_refusal()
        self.answers[ds.AGENTS_LIST_PATH] = (403, dict(t850.LOCKED[1], agents=[{}]))  # trk's fake sets agents[0]
        keys, _summary = self.run_doctor()
        self.assertEqual(len(keys), 1, keys)
        self.assertTrue(keys[0].startswith("problem: "), keys[0])
        self.assertTrue(keys[0].endswith(t850.STILL_LOCKED), keys[0])
        self.assertIn(PERSON_STEP, keys[0])

    def test_B_datastash_not_reached_is_a_note_not_a_person_step(self):
        self.saved_locked_refusal()
        self.list_fault = urllib.error.URLError("no route")
        self.assert_note_no_person_step()

    def test_B_no_token_just_now_is_a_note_not_a_person_step(self):
        self.saved_locked_refusal()
        ds.login_token = lambda *a, **k: None  # refresh lock busy, keychain read failing
        self.assert_note_no_person_step()

    def test_B_server_error_is_a_note_not_a_person_step(self):
        self.saved_locked_refusal()
        self.answers[ds.AGENTS_LIST_PATH] = (503, {"error": "unavailable", "agents": [{}]})
        self.assert_note_no_person_step()

    def test_B_other_refusal_code_is_a_note_not_a_person_step(self):
        self.saved_locked_refusal()
        self.answers[ds.AGENTS_LIST_PATH] = (403, {"error": "not_allowed", "agents": [{}]})
        self.assert_note_no_person_step()


for _n in [n for n in dir(t850.Unlock) if n.startswith("test_")]:
    for _c in (Base, A, B):
        setattr(_c, _n, None)  # their own file runs those
del _n, _c

if __name__ == "__main__":
    unittest.main()
