#!/usr/bin/env python3
"""Offline tests for XLI-636: the typed phrases work with one leading "dds " or "datastash " (any case), the form we
teach first. Status, full context / details N, more of N, show asks, standing yes on/off, timers on/off, save my
sessions, do not save my sessions: the prefixed prompt gets exactly the bare phrase's kind, gate and checker re-check.
A double prefix, a prefix alone or a prefix on an uncovered phrase is not matched; the phrases that already carry dds
(dds sync, dds main, dds functions, dds stats, dds update) are unchanged. "dds share TAB with AGENT[, AGENT]" gives
one AI note: run `datastash share` as this folder's agent, or, in the person's main session, say it is not done.
No network; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli636.py"""
import os
import sys
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds  # noqa: E402  (the same harness and plugin copy)

LEADS = ("dds ", "DATASTASH ", "Dds ", "datastash ")


class Prefixed(unittest.TestCase):
    def same(self, fn, bare, want):
        self.assertEqual(fn(bare), want, bare)
        for lead in LEADS:
            self.assertEqual(fn(lead + bare), want, lead + bare)
            self.assertEqual(ds.typed_step_phrase(lead + bare), ds.typed_step_phrase(bare), lead + bare)

    def test_status_bare_and_prefixed(self):
        for bare in ("status", "Status.", "status of all my agents", "what are my agents doing", "statuses"):
            self.same(ds.status_phrase, bare, ("all", None))

    def test_full_context_bare_and_prefixed(self):
        self.same(ds.status_phrase, "full context of 4", ("details", 4))
        self.same(ds.status_phrase, "details 3", ("details", 3))

    def test_more_of_bare_and_prefixed(self):
        self.same(ds.status_phrase, "more of 2", ("more_of", 2))
        self.same(ds.status_phrase, "show more of #7", ("more_of", 7))

    def test_show_asks_bare_and_prefixed(self):
        self.same(ds.onboard_phrase, "show asks", "asks")
        self.same(ds.onboard_phrase, "show my asks", "asks")

    def test_standing_yes_bare_and_prefixed(self):
        self.same(ds.standing_phrase, "turn off the standing yes", "off")
        self.same(ds.standing_phrase, "turn on the standing yes", "on")
        self.same(ds.standing_phrase, "standing yes off", "off")

    def test_timers_bare_and_prefixed(self):
        self.same(ds.timers_phrase, "turn off timers", "off")
        self.same(ds.timers_phrase, "turn on timers", "on")

    def test_save_my_sessions_bare_and_prefixed(self):
        self.same(ds.onboard_phrase, "save my sessions", "chats")

    def test_do_not_save_my_sessions_bare_and_prefixed(self):
        self.same(ds.onboard_phrase, "do not save my sessions", "chats_off")
        self.same(ds.onboard_phrase, "don't save my sessions", "chats_off")

    def test_prefixed_steps_are_steps(self):
        for t in ("dds turn on timers", "datastash turn off the standing yes", "DDS save my sessions",
                  "dds do not save my sessions"):
            self.assertTrue(ds.typed_step_phrase(t), t)

    def test_double_prefix_and_uncovered_not_matched(self):
        for t in ("dds dds status", "datastash dds show asks", "dds datastash turn off timers", "dds", "datastash",
                  "dds ", "dds add foo", "dds leave x off", "dds do 2", "dds 2: yes", "dds undo 1", "dds status of api",
                  "dds more on api", "dds keep docs private", "dds clear 2", "dds no to 3"):
            self.assertIsNone(ds.status_phrase(t), t)
            self.assertIsNone(ds.standing_phrase(t), t)
            self.assertIsNone(ds.timers_phrase(t), t)
            self.assertNotIn(ds.onboard_phrase(t), ("asks", "chats", "chats_off"), t)
            self.assertIsNone(ds.share_phrase(t), t)
        for t in ("dds add foo", "dds leave x off", "dds do 2", "dds undo 1"):
            self.assertFalse(ds.typed_step_phrase(t), t)
        self.assertIsNone(ds.answer_phrase("dds do 2"))

    def test_dds_sync_main_functions_unchanged(self):
        for t, want in (("dds sync", "sync"), ("datastash sync", "sync"), ("sync dds", "sync"),
                        ("dds functions", "functions"), ("datastash functions", "functions"),
                        ("dds stats", "dds_stats"), ("datastash dds stats", "dds_stats"), ("dds update", "dds_update")):
            self.assertEqual(ds.onboard_phrase(t), want, t)
            self.assertIsNone(ds.status_phrase(t), t)
        self.assertTrue(ds.is_main_phrase("dds main"))
        self.assertTrue(ds.is_main_phrase("datastash main"))
        self.assertTrue(ds.typed_step_phrase("dds sync"))
        self.assertTrue(ds.typed_step_phrase("dds main"))

    def test_share_phrase(self):
        P = ds.share_phrase
        self.assertEqual(P("dds share notes with bob"), ("notes", ["bob"]))
        self.assertEqual(P("DATASTASH share Notes with Bob, carol-2"), ("Notes", ["Bob", "carol-2"]))
        self.assertEqual(P('dds share "My notes" with bob,carol.'), ("My notes", ["bob", "carol"]))
        for t in ("dds share", "dds share notes", "share notes with bob", "dds share with bob", "dds share notes with",
                  "dds dds share notes with bob", "dds share notes with bob; rm -rf x", "dds share no`tes with bob",
                  "dds share notes with $(x)", "dds share notes\nwith bob"):
            self.assertIsNone(P(t), t)


class Hooked(Base):
    def forge(self, text):
        self.forged({"session_id": "sess1", "prompt": text, "hook_event_name": "UserPromptSubmit", "cwd": self.folder,
                     "prompt_id": str(uuid.uuid4()), "transcript_path": self.transcript("sess1")})

    def test_prefixed_standing_yes_not_typed_is_refused_like_bare(self):
        reasons = []
        for text in ("turn on the standing yes", "dds turn on the standing yes", "DATASTASH turn on the standing yes"):
            ds.set_standing_yes(False)
            with mock.patch.object(ds, "person_gate", lambda prompt=None, chain=None, env=None: "headless"):
                self.prompt(text, say=False)
            v = self.last_hook
            self.assertEqual(v.get("decision"), "block", text)
            reasons.append(v["reason"])
            self.assertIs(ds.standing_yes(), False, text)
            self.prompt(text, writer=self.headless)  # a `claude -p` entry: no person origin; the checker refuses it
            self.assertIs(ds.standing_yes(), False, text)
            self.outcomes()
        self.assertEqual(reasons[0], reasons[1])
        self.assertEqual(reasons[0], reasons[2])
        self.assertEqual(reasons[0], ds.gate_line("turn on the standing yes", "headless"))

    def test_checker_recheck_accepts_prefixed_prompt(self):
        for text in ("dds turn off timers", "Datastash turn off timers"):
            ds.set_timers(True, "sync")
            self.forge(text)  # an AI's piped prompt: undone by the checker
            self.assertIs(ds.timers_choice()["on"], True, text)
            self.outcomes()
            self.prompt(text)  # the person's typed line: kept
            self.assertIs(ds.timers_choice()["on"], False, text)
            self.outcomes()
            self.assertIs(ds.timers_choice()["on"], False, text)

    def test_share_phrase_note_names_command(self):
        ctx = self.prompt("dds share notes with bob, carol")
        self.assertIn('`datastash share "notes" --with bob,carol`', ctx)
        self.assertIn("as this folder's agent", ctx)
        self.assertNotIn("Not done", ctx)
        ctx = self.prompt("datastash share notes with bob")
        self.assertIn('`datastash share "notes" --with bob`', ctx)

    def test_share_note_in_main_session_says_not_done(self):
        with mock.patch.object(ds, "is_main_session", lambda me: True):
            ctx = self.prompt("dds share notes with bob")
        self.assertIn("Not done: sharing is done in the agent's own session.", ctx)
        self.assertNotIn("--with", ctx)

    def test_bare_share_and_other_prompts_get_no_share_note(self):
        for text in ("share notes with bob", "dds share notes", "please fix the share button"):
            ctx = self.prompt(text) or ""
            self.assertNotIn("datastash share", ctx, text)


if __name__ == "__main__":
    unittest.main()
