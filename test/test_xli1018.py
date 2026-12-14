#!/usr/bin/env python3
"""Offline tests for XLI-1018: the held-card check asks about the FULL card key as one whole token ("08-AR-9" is its own
card, never "AR-9"), in the agent's own workbook; a real second claim on the same key still blocks; time per card keeps
its own (bare) card id. No network, no key; under test/harness.py.
Every test is red by assertion at the base, never by an error: no test calls a name the base lacks.
Run: python3 -I test/test_xli1018.py"""
import json
import os
import sys
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli416 as t416  # noqa: E402  (its Base: the same harness, fake datastash and plugin copy)
from computer_fixture import MovedOnComputer  # noqa: E402  (the computer sign-in fixture, as test_xli416.HeldCards)

ds = t416.ds
OTHER_WB = "0b6a3f9e-1c2d-4e5f-8a9b-0c1d2e3f4a99"


class HeldKey(MovedOnComputer, t416.Base):
    # Every held-card check runs on the computer sign-in fixture (as test_xli416.HeldCards does), so the folder's agent
    # is found with no real Claude Code session above the test run (test/run-sets.sh runs each file detached). On the
    # old keyed fixture alone, held_card_deny finds no agent there and answers None for every call.
    ON_COMPUTER = (
        "test_prefixed_card_is_not_held_by_a_bare_id_claim",
        "test_full_key_matches_exactly",
        "test_lower_case_prefixed_key_matches_the_claim",
        "test_a_description_naming_two_cards_checks_the_first_full_key",
        "test_session_card_with_a_prefix_edits_not_refused_by_a_bare_claim",
        "test_branch_with_a_prefixed_key_is_held_by_that_key",
        "test_real_duplicate_claim_on_the_same_key_still_blocks",
        "test_same_bare_id_in_another_workbook_does_not_clash",
        "test_branch_like_xli_378e_still_names_xli_378",
    )
    COMPUTER = {"name": t416.SLUG, "wb": t416.WB, "drop_keyed": t416.SLUG}

    def setUp(self):
        super().setUp()
        if self.folder_agent:  # the held lookup's one workbook call, when no local copy names it (as HeldCards)
            ds.computer_workbook = lambda call, timeout=30: t416.WB
        # test_xli416.Base sets self.fail = False (its "server down" flag), which shadows TestCase.fail and would turn a
        # failed assert into a TypeError; this card's tests never take datastash down, so the flag goes.
        del self.fail

        def by_workbook(method, path, key=None, body=None, form=None, timeout=40, **kw):
            self.calls.append((method, path, key, None))
            if path.startswith(ds.JOB_PATH + "?"):  # the jobs board as x-live lists it: exact job, in the asked workbook
                q = urllib.parse.parse_qs(path.split("?", 1)[1])
                wb = q.get("workbook_id", [None])[0]  # no workbook asked = every workbook's claims (the filter dropped)
                return 200, "application/json", json.dumps({"jobs": [
                    j for j in self.jobs
                    if j["job"] == q["job"][0] and (wb is None or j.get("wb", t416.WB) == wb)]})
            if path.startswith(ds.ROWS_PATH + "?"):  # no Team tab facts
                return 200, "application/json", json.dumps({"rows": [], "cursor": "0", "more": False})
            raise AssertionError(f"unexpected call {method} {path}")
        ds.http = by_workbook  # Base.tearDown puts the original back

    def agent_call(self, description):
        return ds.held_card_deny(self.pre("Agent", {"description": description, "prompt": "go"}))

    def edit(self):
        return ds.held_card_deny(self.pre("Edit", {"file_path": os.path.join(self.folder, "a.py")}))

    def reason(self, out):
        self.assertIsNotNone(out)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def let_go(self, out, card):
        # let go after asking the jobs board about the card: never because no agent was found and nothing was asked
        self.assertIsNone(out)
        asked = [urllib.parse.parse_qs(c[1].split("?", 1)[1]).get("job", [None])[0]
                 for c in self.calls if c[1].startswith(ds.JOB_PATH + "?")]
        self.assertIn(card, asked)

    # RED at the base: each fails by assertion
    def test_prefixed_card_is_not_held_by_a_bare_id_claim(self):
        self.hold("AR-9", holder="MS")
        self.let_go(self.agent_call("Helper for 08-AR-9 in helploom-live"), "08-AR-9")

    def test_full_key_matches_exactly(self):
        self.hold("08-AR-9", holder="MS")
        self.assertIn('card 08-AR-9 is held by "MS"', self.reason(self.agent_call("Helper for 08-AR-9")))

    def test_lower_case_prefixed_key_matches_the_claim(self):
        self.hold("08-AR-9", holder="MS")
        self.assertIn('card 08-AR-9 is held by "MS"', self.reason(self.agent_call("helper for 08-ar-9")))

    def test_a_description_naming_two_cards_checks_the_first_full_key(self):
        self.hold("AR-9", holder="MS")
        self.let_go(self.agent_call("08-AR-9 after AR-9"), "08-AR-9")

    def test_session_card_with_a_prefix_edits_not_refused_by_a_bare_claim(self):
        self.hold("AR-9", holder="MS")
        os.environ["DATASTASH_CARD"] = "08-AR-9"  # Base.tearDown restores it
        self.let_go(self.edit(), "08-AR-9")

    def test_branch_with_a_prefixed_key_is_held_by_that_key(self):
        self.hold("08-AR-9", holder="MS")
        ds._git = lambda here, *a: "08-ar-9-fix"  # Base.tearDown puts _git back
        self.assertIn('card 08-AR-9 is held by "MS"', self.reason(self.edit()))

    def test_session_start_line_not_given_for_a_bare_claim_on_a_prefixed_card(self):
        self.hold("AR-9", holder="MS")
        os.environ["DATASTASH_CARD"] = "08-AR-9"
        out = {}
        ds.session_extras(self.agent(), t416.KEY, self.folder, out)
        self.assertEqual(out["lines"], [])

    # GREEN at the base: locks that must stay green
    def test_real_duplicate_claim_on_the_same_key_still_blocks(self):
        self.hold("AR-9", holder="MS")
        self.assertIn('card AR-9 is held by "MS"', self.reason(self.agent_call("Build AR-9")))

    def test_same_bare_id_in_another_workbook_does_not_clash(self):
        self.jobs.append({"project": "", "job": "AR-9", "state": "held", "holder": "MS", "fence": 1, "wb": OTHER_WB,
                          "written_by": "MS"})
        self.let_go(self.agent_call("Build AR-9"), "AR-9")

    def test_branch_like_xli_378e_still_names_xli_378(self):
        self.hold("XLI-378", holder="MS")
        ds._git = lambda here, *a: "xli-378e"
        self.assertIn('card XLI-378 is held by "MS"', self.reason(self.edit()))

    def test_time_per_card_keeps_its_own_card_id(self):
        # cost tracking and the jobs board (comp_e_6 calls card_of_session(folder)) keep the bare id (review L2)
        self.assertEqual(ds.tpc_card("08-AR-9"), "AR-9")
        os.environ["DATASTASH_CARD"] = "08-AR-9"  # Base.tearDown restores it
        self.assertEqual(ds.card_of_session(None), "AR-9")


if __name__ == "__main__":
    unittest.main()
