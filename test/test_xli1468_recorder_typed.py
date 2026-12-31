#!/usr/bin/env python3
"""Offline tests for XLI-1468 part 5 (plan ops/plans/xli-1468-part5-plan-v2.md, plugin half): the person's own typed
sentence in Claude Code approves one saved-process change, as dds share approves a share (XLI-1269b2). Each sentence gives
a step recorder_<action> (save, edit, copy, delete, run, resume, hand_off), W = sha256(nameKey(process name)) and X (copy:
the new name's sha256; hand_off: the reviewer's), and the one matching ledger_recorder call gets the typed proof over
person_step:recorder_<action>:<W>[:<X>] (x-live src/agents/person-step.ts).
- T1 grammar: every sentence gives its step, W and X; near misses give None (a question arms nothing).
- T2 golden vectors equal the server's sha (x-live nameKey); the tools table; the script is read through plugin_source.
- T3 end to end: prompt hook -> checker grant -> PreToolUse adds agent_id and a typed_proof whose mac verifies.
- T4 a recorder step adds the proof only to ledger_recorder with the same action, never to share or reach.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I -m pytest -q test/test_xli1468_recorder_typed.py"""
import hashlib
import os
import sys
import unicodedata
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
from test_onboarding import OnboardBase, LOGIN_KEY, GRANT  # noqa: E402
from test_install import ds  # noqa: E402
import test_xli1269b2_person_step as b2  # noqa: E402

KIND = "person_step"
H_STRASSE = "16d96952087774fee069b7585d3991b24d90c181c09b2129b4908c35baa7f0c0"  # "Straße" -> "strasse" (as x-live's h())


def name_key(s):
    """x-live's nameKey, restated (JS trim also strips U+FEFF)."""
    s = s.strip(" \t\n\r\x0b\x0c\u00a0\ufeff").strip()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).upper().lower())


def h(name):
    return hashlib.sha256(name_key(name).encode("utf-8")).hexdigest()


def want(step, name, x=None):
    return {"step": step, "W": h(name), "X": h(x) if x else None}


class Grammar(unittest.TestCase):
    def phrase(self, text):
        self.assertTrue(callable(getattr(ds, "person_step_phrase", None)), "no person_step_phrase in the plugin")
        return ds.person_step_phrase(text)

    def test_t1_every_sentence_gives_its_step_w_and_x(self):
        rows = [
            ("dds save my weekly steps as Blog Sprint", want("recorder_save", "Blog Sprint")),
            ("datastash: save this as Blog Sprint", want("recorder_save", "Blog Sprint")),
            ("dds copy Blog Sprint as Blog Sprint Two", want("recorder_copy", "Blog Sprint", "Blog Sprint Two")),
            ("dds in Blog Sprint, change step 2 to a shorter title", want("recorder_edit", "Blog Sprint")),
            ("dds in Blog Sprint, replace step 3", want("recorder_edit", "Blog Sprint")),
            ("dds in Blog Sprint, add a step before the draft", want("recorder_edit", "Blog Sprint")),
            ("dds in Blog Sprint, remove step 2", want("recorder_edit", "Blog Sprint")),
            ("dds in Blog Sprint, drop the last step", want("recorder_edit", "Blog Sprint")),
            ("dds in Blog Sprint, move step 3 up", want("recorder_edit", "Blog Sprint")),
            ("dds delete Blog Sprint", want("recorder_delete", "Blog Sprint")),
            ("dds run Blog Sprint", want("recorder_run", "Blog Sprint")),
            ("dds run Blog Sprint for Acme Bakery", want("recorder_run", "Blog Sprint")),
            ("DDS RUN Blog Sprint for Acme Bakery", want("recorder_run", "Blog Sprint")),
            ("dds resume Blog Sprint", want("recorder_resume", "Blog Sprint")),
            ("dds resume Blog Sprint, use the short title", want("recorder_resume", "Blog Sprint")),
            ("dds go on with Blog Sprint", want("recorder_resume", "Blog Sprint")),
            ("dds go on with Blog Sprint, use the short title", want("recorder_resume", "Blog Sprint")),
            ("dds give Blog Sprint to Grok", want("recorder_hand_off", "Blog Sprint", "Grok")),
            ("dds give Blog Sprint to my reviewer Grok", want("recorder_hand_off", "Blog Sprint", "Grok")),
        ]
        for text, w in rows:
            with self.subTest(text=text[:60]):
                got = self.phrase(text)
                self.assertIsInstance(got, dict)
                self.assertEqual({k: got.get(k) for k in ("step", "W", "X")}, w)

    def test_t1_near_misses_give_none(self):
        for text in ("run", "dds run", "please run Blog Sprint now and then email", "in Blog Sprint, what is step 2?",
                     "dds in Blog Sprint, what is step 2?", "dds run Blog Sprint\nand then email it",
                     "dds run " + "B" * 193, "run Blog Sprint", "dds give Blog Sprint", "dds delete",
                     "dds go on with", "dds copy Blog Sprint"):
            with self.subTest(text=text[:60]):
                self.assertIsNone(self.phrase(text))

    def test_t2_golden_vectors_match_the_server(self):
        self.assertEqual(h("Straße"), H_STRASSE)
        for text, w, x in (("dds run Straße", H_STRASSE, None), ("dds run   STRASSE ", H_STRASSE, None),
                           ("dds give Straße to Straße", H_STRASSE, H_STRASSE)):
            with self.subTest(text=text):
                got = self.phrase(text)
                self.assertIsInstance(got, dict)
                self.assertEqual((got.get("W"), got.get("X")), (w, x))

    def test_t2_tools_table_gains_the_recorder_rows(self):
        table = {"share_create": "ledger_share_create", "share_revoke": "ledger_share_revoke",
                 "reach_allow": "ledger_agent_reach", "reach_stop": "ledger_agent_reach"}
        for a in ("save", "edit", "copy", "delete", "run", "resume", "hand_off"):
            table["recorder_" + a] = "ledger_recorder"
        self.assertEqual(getattr(ds, "PERSON_STEP_TOOLS", None), table)

    def test_t2_the_script_text_carries_the_recorder_steps(self):
        src = plugin_source()  # the whole program: the main script with every part pasted in (XLI-736)
        self.assertIn("recorder_hand_off", src)
        self.assertIn('"recorder_run"', src)


class RecorderStep(OnboardBase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(ds, "read_answer_key", lambda: (LOGIN_KEY, GRANT))
        p.start()
        self.addCleanup(p.stop)
        ds._GATE.clear()
        self.addCleanup(ds._GATE.clear)

    own = b2.PersonStep.own
    ptool = b2.PersonStep.ptool
    updated = b2.PersonStep.updated
    proof = b2.PersonStep.proof
    grant = b2.PersonStep.grant
    check_step_proof = b2.PersonStep.check_step_proof
    typed_entry = b2.PersonStep.typed_entry

    def test_t3_a_typed_run_carries_the_proof_end_to_end(self):
        self.install()
        self.typed_phrase("dds run Blog Sprint for Acme Bakery")
        g = self.grant()
        self.assertIsInstance(g, dict, "the checker writes the person_step grant")
        self.assertEqual({k: g["typed"].get(k) for k in ("step", "W", "X")}, want("recorder_run", "Blog Sprint"))
        args = {"action": "run", "name": "Blog Sprint", "for": "Acme Bakery"}
        res = self.ptool("ledger_recorder", dict(args))
        self.check_step_proof(res, "dds run Blog Sprint for Acme Bakery", f"person_step:recorder_run:{h('Blog Sprint')}", args)

    def test_t3_copy_and_hand_off_sign_their_second_name(self):
        self.install()
        for text, args, action in (
                ("dds copy Blog Sprint as Blog Sprint Two", {"action": "copy", "name": "Blog Sprint", "as": "Blog Sprint Two"},
                 f"person_step:recorder_copy:{h('Blog Sprint')}:{h('Blog Sprint Two')}"),
                ("dds give Blog Sprint to my reviewer Grok", {"action": "hand_off", "name": "Blog Sprint", "to": "Grok"},
                 f"person_step:recorder_hand_off:{h('Blog Sprint')}:{h('Grok')}"),
                ("dds resume Blog Sprint, use the short title", {"action": "resume", "run": 2, "name": "Blog Sprint"},
                 f"person_step:recorder_resume:{h('Blog Sprint')}")):
            with self.subTest(text=text):
                self.typed_phrase(text)
                self.check_step_proof(self.ptool("ledger_recorder", dict(args)), text, action, args)

    def test_t4_the_proof_goes_only_to_the_same_action_on_ledger_recorder(self):
        self.install()
        self.typed_phrase("dds run Blog Sprint")
        self.assertIsInstance(self.grant(), dict, "the checker writes the person_step grant")
        self.assertIsNone(self.proof(self.ptool("ledger_recorder", {"action": "save", "name": "Blog Sprint"})))
        self.assertIsNone(self.proof(self.ptool("ledger_recorder", {"action": "delete", "name": "Blog Sprint"})))
        self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))
        self.assertIsNone(self.proof(self.ptool("ledger_agent_reach", {"workbook_id": "w", "action": "allow"})))
        # the right call still gets it, once
        self.assertIsNotNone(self.proof(self.ptool("ledger_recorder", {"action": "run", "name": "Blog Sprint"})))
        self.assertIsNone(self.proof(self.ptool("ledger_recorder", {"action": "run", "name": "Blog Sprint"})))

    def test_t4_a_share_phrase_never_gives_a_recorder_call_its_proof(self):
        self.install()
        self.typed_phrase("dds share Build")
        self.assertIsInstance(self.grant(), dict, "the checker writes the person_step grant")
        self.assertIsNone(self.proof(self.ptool("ledger_recorder", {"action": "run", "name": "Build"})))


if __name__ == "__main__":
    unittest.main()
