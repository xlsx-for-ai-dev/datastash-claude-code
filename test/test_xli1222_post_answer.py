#!/usr/bin/env python3
"""XLI-1222: the step-fact post reader (_stepcmd_post_ex, parts/comp_t_29.py) must read the Job facts post answer
{inserted, updated, unchanged, refused, refusals} (plan ops/plans/xli-pt-facts-refused-research.md, "Smallest fix"), not only
row_results[0].outcome. Expected answers are worked out from the card and the research, never from the code.
Only HTTP is faked (ds.http), as in test_xli1183d1_step.py. Run: python3 -m pytest -q test/test_xli1222_post_answer.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds  # noqa: E402
import test_xli1183d1_step as d1  # noqa: E402  (base class only)
import test_xli1183d1b_replay as rp  # noqa: E402  (base class only)

NOT_ACCEPTED = "did not accept"


def upsert(inserted=0, updated=0, unchanged=0, refusals=()):
    """The plain upsert answer the Job facts post path gives (no row_results)."""
    return {"inserted": inserted, "updated": updated, "unchanged": unchanged, "refused": len(refusals), "refusals": list(refusals)}


def refuse(reason):
    return upsert(refusals=[{"index": 0, "reason": reason}])


class Step(d1.StepBase):
    def go(self, answer):
        self.post_fn = lambda body: answer
        return self.say("XLI-77", "merge")

    # ---- the upsert answer: recorded
    def test_inserted_is_recorded_exit_0_record_dropped(self):
        rc, text, _ = self.go(upsert(inserted=1))
        self.assertEqual(rc, 0, text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertNotIn("kept", text)
        self.assertEqual(self.record_files(), [])

    def test_updated_is_recorded(self):
        rc, text, _ = self.go(upsert(updated=1))
        self.assertEqual(rc, 0, text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(self.record_files(), [])

    def test_unchanged_is_recorded(self):
        rc, text, _ = self.go(upsert(unchanged=1))
        self.assertEqual(rc, 0, text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(self.record_files(), [])

    def test_a_failed_command_with_an_inserted_answer_is_exit_2_not_5(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(3, "STOP"))
        rc, text, _ = self.go(upsert(inserted=1))
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.record_files(), [])

    # ---- the upsert answer: refused
    def test_code_spent_is_already_recorded_record_dropped_exit_0(self):
        rc, text, _ = self.go(refuse("code_spent"))
        self.assertEqual(rc, 0, text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(self.record_files(), [], "code_spent drops the kept record")

    def test_code_mismatch_is_refused_names_the_reason_once_record_kept(self):
        rc, text, _ = self.go(refuse("code_mismatch"))
        self.assertEqual(rc, 5, text)
        self.assertEqual(text.count("code_mismatch"), 1, "the reason is printed once")
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(len(self.record_files()), 1, "a refused fact keeps the record")

    def test_code_expired_is_refused_names_the_reason_record_kept(self):
        rc, text, _ = self.go(refuse("code_expired"))
        self.assertEqual(rc, 5, text)
        self.assertIn("code_expired", text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(len(self.record_files()), 1)

    def test_refusal_wins_over_nothing_written_counts(self):
        # inserted 0 and a refusal: not recorded even though refused is the only count
        rc, text, _ = self.go(refuse("not_allowed"))
        self.assertEqual(rc, 5, text)
        self.assertIn("not_allowed", text)
        self.assertEqual(len(self.record_files()), 1)

    # ---- guards: today's behaviour, pinned
    def test_row_results_inserted_still_ok(self):
        rc, text, _ = self.go({"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]})
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.record_files(), [])

    def test_row_results_code_mismatch_still_refused_record_kept(self):
        rc, text, _ = self.go({"row_results": [{"index": 0, "outcome": "refused", "reason": "code_mismatch"}]})
        self.assertEqual(rc, 5, text)
        self.assertEqual(text.count("code_mismatch"), 1)
        self.assertEqual(len(self.record_files()), 1)

    def test_row_results_code_spent_still_dropped(self):
        rc, text, _ = self.go({"row_results": [{"index": 0, "outcome": "refused", "reason": "code_spent"}]})
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.record_files(), [])

    def test_row_results_unchanged_still_ok(self):
        rc, text, _ = self.go({"row_results": [{"index": 0, "outcome": "unchanged", "key": "k"}]})
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.record_files(), [])

    def test_an_answer_with_nothing_written_and_nothing_refused_is_not_accepted(self):
        rc, text, _ = self.go(upsert())
        self.assertEqual(rc, 5, text)
        self.assertIn(NOT_ACCEPTED, text)
        self.assertEqual(len(self.record_files()), 1)

    def test_an_empty_answer_is_not_accepted(self):
        rc, text, _ = self.go({})
        self.assertEqual(rc, 5, text)
        self.assertIn(NOT_ACCEPTED, text)
        self.assertEqual(len(self.record_files()), 1)


class Replay(rp.ReplayBase):
    def test_replay_inserted_answer_deletes_the_record(self):
        rec = self.put("XLI-81", code=rp.CODE_ENDED["coded"])
        self.post_fn = lambda body: upsert(inserted=1)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertEqual(self.record_files(), [])

    def test_replay_code_spent_answer_drops_the_record_exit_0(self):
        rec = self.put("XLI-81", code=rp.CODE_ENDED["coded"])
        self.post_fn = lambda body: refuse("code_spent")
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertFalse(self.kept(rec), "code_spent drops the local record")
        self.assertEqual(self.record_files(), [])

    def test_replay_code_mismatch_answer_keeps_the_record_and_names_it(self):
        rec = self.put("XLI-81", code=rp.CODE_ENDED["coded"])
        self.post_fn = lambda body: refuse("code_mismatch")
        rc, text = self.replay()
        self.assertNotEqual(rc, 0, text)
        self.assertIn("code_mismatch", text)
        self.assertNotIn(NOT_ACCEPTED, text)
        self.assertTrue(self.kept(rec))


if __name__ == "__main__":
    unittest.main()
