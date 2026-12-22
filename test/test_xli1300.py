#!/usr/bin/env python3
"""Offline tests for XLI-1300: a status line keeps its claims (kind and ref) through status-set, a bad claim is dropped
and never costs the status, and PR claims are filled from the agent's own PR fields and the folder's git origin.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1300.py"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

WB = "11111111-2222-3333-4444-555555555555"
REPO = "senoff/x-live"


def make_folder(origin):
    d = tempfile.mkdtemp(prefix="xli1300-")
    subprocess.run(["git", "-C", d, "init", "-q"], check=True)
    if origin:
        subprocess.run(["git", "-C", d, "remote", "add", "origin", origin], check=True)
    return d


def sent(data, folder, claims_key="claims"):
    row = ds.build_status(data, folder, "web-app", "proj")
    return ds.status_body(row, WB)


class Claims(unittest.TestCase):
    def setUp(self):
        self.origin = make_folder("git@github-xlive:senoff/x-live.git")
        self.bare = make_folder(None)

    def test_status_body_sends_given_claims(self):
        body = sent({"doing": "x", "claims": [{"kind": "ci_green", "ref": "senoff/x-live#7"}]}, self.bare)
        self.assertEqual(body.get("claims"), [{"kind": "ci_green", "ref": "senoff/x-live#7"}])

    def test_bad_claim_kind_dropped_status_kept(self):
        body = sent({"doing": "keep me", "claims": [{"kind": "shipped", "ref": "a/b#1"}, "text",
                                                   {"kind": "done", "ref": "a/b#2"}]}, self.bare)
        self.assertEqual(body["doing"], "keep me")
        self.assertEqual(body.get("claims"), [{"kind": "done", "ref": "a/b#2"}])

    def test_extra_claim_fields_dropped(self):
        body = sent({"doing": "x", "claims": [{"kind": "done", "ref": "a/b#2", "check": "checked", "source": "me",
                                               "as_of": 5}]}, self.bare)
        self.assertEqual(body.get("claims"), [{"kind": "done", "ref": "a/b#2"}])

    def test_context_pr_number_becomes_pr_open_claim(self):
        body = sent({"doing": "x", "pr": "41"}, self.origin)
        self.assertEqual(body.get("claims"), [{"kind": "pr_open", "ref": "senoff/x-live#41"}])

    def test_card_step_merged_makes_merged_claim(self):
        body = sent({"doing": "x", "pr": "41", "cards": [{"id": "#41", "step": "merged"}]}, self.origin)
        self.assertEqual(body.get("claims"), [{"kind": "merged", "ref": "senoff/x-live#41"}])

    def test_done_asked_proof_makes_done_claim(self):
        body = sent({"doing": "x", "pr": "41",
                     "done_asked": [{"request": "land it", "done": True, "proof": "PR #41 merged"}]}, self.origin)
        self.assertIn({"kind": "done", "ref": "senoff/x-live#41"}, body.get("claims") or [])

    def test_done_asked_bare_number_not_this_pr_derives_nothing(self):
        body = sent({"doing": "x", "pr": "41",
                     "done_asked": [{"request": "land it", "done": True, "proof": "PR #99 merged"}]}, self.origin)
        self.assertNotIn({"kind": "done", "ref": "senoff/x-live#99"}, body.get("claims") or [])

    def test_done_asked_full_ref_is_kept(self):
        body = sent({"doing": "x",
                     "done_asked": [{"request": "land it", "done": True, "proof": "other/repo#99 merged"}]}, self.origin)
        self.assertIn({"kind": "done", "ref": "other/repo#99"}, body.get("claims") or [])

    def test_no_origin_no_derived_claim(self):
        body = sent({"doing": "x", "pr": "41", "claims": [{"kind": "tests_pass", "ref": "a/b#3"}]}, self.bare)
        self.assertEqual(body.get("claims"), [{"kind": "tests_pass", "ref": "a/b#3"}])

    def test_agent_claim_wins_no_duplicates(self):
        body = sent({"doing": "x", "pr": "41", "claims": [{"kind": "pr_open", "ref": "senoff/x-live#41"}]}, self.origin)
        self.assertEqual(body.get("claims"), [{"kind": "pr_open", "ref": "senoff/x-live#41"}])

    def test_object_ref_kept_long_ref_dropped_empty_omitted(self):
        obj = {"kind": "ci_green", "ref": {"repo": REPO, "run_id": 123}}
        body = sent({"doing": "x", "claims": [obj, {"kind": "done", "ref": "x" * 300}, {"kind": "done", "ref": ""}]},
                    self.bare)
        self.assertEqual(body.get("claims"), [obj])

    def test_a_row_with_no_claims_sends_no_claims_key(self):
        row = ds.build_status({"doing": "x"}, self.bare, "web-app", "proj")
        row.pop("claims", None)
        self.assertNotIn("claims", ds.status_body(row, WB))
        self.assertNotIn("claims", sent({"doing": "x"}, self.bare))


if __name__ == "__main__":
    unittest.main()
