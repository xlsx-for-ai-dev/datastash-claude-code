#!/usr/bin/env python3
"""XLI-1354 (plan ops/plans/XLI-1354-plan.md v1): a cleared merge or deploy step whose output has a whole line
`datastash-cards: XLI-a XLI-b` posts those cards as run_cards on the coded row, and keeps them on the record on disk
(so a replay sends them too). Any other step, or no such line: exactly today's row (no run_cards key).
Fake dds over the plugin's http seam; the step command is a real child process (StepBase).
Run: python3 -m pytest -q test/test_xli1354_run_cards.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, PY, CODE, REPO, SHA, sha  # noqa: E402
from test_status import ds  # noqa: E402

LINE = "datastash-cards: XLI-77 XLI-78"
REFUSE = {"row_results": [{"index": 0, "outcome": "refused", "reason": "nope"}]}


def prog(*parts, code=0, err=True, end='MERGED 42'):
    """argv of a child that prints each part (a str is a line; a tuple (text, pause) is written without a newline, flushed)."""
    src = ("import sys, time\ns = sys.stderr if %r else sys.stdout\n" % err
           + "for p in %r:\n    s.write(p[0] if isinstance(p, (list, tuple)) else p + '\\n'); s.flush()\n" % (list(parts),)
           + "    time.sleep(p[1] if isinstance(p, (list, tuple)) else 0)\nprint(%r)\nsys.exit(%d)\n" % (end, code))
    return [PY, "-c", src]


class RunCards(StepBase):
    def go(self, step, argv, card="XLI-77", code=0):
        self.clear_fn = lambda body: self.cleared(step, argv, (card,))
        rc, text = self.run_step(card, step)
        return rc, text, self.posts()

    def test_t1_merge_posts_run_cards_and_keeps_them_on_the_record(self):
        rc, text, rows = self.go("merge", prog(LINE))
        self.assertEqual(rc, 0, text)
        self.assertEqual(rows[-1].get("run_cards"), ["XLI-77", "XLI-78"])
        self.assertEqual(rows[-1].get("code"), CODE, "still the coded row")
        self.reset()
        self.post_fn = lambda body: REFUSE  # not recorded: the record is kept, with the cards on it
        rc, text, _ = self.go("merge", prog(LINE), code=0)
        (rec,) = self.records()
        self.assertEqual(rec.get("run_cards"), ["XLI-77", "XLI-78"], "run_cards is on the record on disk")

    def test_t2_no_line_means_todays_row_exactly(self):
        rc, text, rows = self.go("merge", prog("nothing to see"))
        self.assertEqual(rc, 0, text)
        self.assertNotIn("run_cards", rows[-1])
        self.post_fn = lambda body: REFUSE
        self.go("merge", prog("nothing to see"))
        (rec,) = self.records()
        self.assertNotIn("run_cards", rec)

    def test_t3_a_prove_step_printing_the_line_sends_no_run_cards(self):
        rc, text, rows = self.go("prove", prog(LINE, end="PROVED"))
        self.assertEqual(rc, 0, text)
        self.assertTrue(rows, "the prove fact was posted")
        self.assertNotIn("run_cards", rows[-1])

    def test_t4_a_line_written_in_two_pieces_is_found(self):
        rc, text, rows = self.go("merge", prog(("datastash-cards: XLI-77 ", 0.3), ("XLI-78\n", 0.1)))
        self.assertEqual(rc, 0, text)
        self.assertEqual(rows[-1].get("run_cards"), ["XLI-77", "XLI-78"])

    def test_t5_two_different_lists_send_nothing_and_say_why(self):
        rc, text, rows = self.go("merge", prog(LINE, "datastash-cards: XLI-77 XLI-99"))
        self.assertEqual(rc, 0, text)
        self.assertNotIn("run_cards", rows[-1])
        self.assertIn("the run named two different card lists", text)
        self.assertIn("cleared card only", text)

    def test_t6_a_kept_coded_merge_record_replays_with_run_cards_an_unreachable_one_without(self):
        def put(code, name):
            rec = {"cards": ["XLI-77"], "step": "merge", "repo": REPO, "pr": 42, "sha": SHA, "argv": [PY, "-c", "pass"],
                   "started": "2026-12-20T10:00:00Z", "ended": "2026-12-20T10:00:30Z", "exit_code": 0, "pass_word": "none",
                   "output_sha256": sha("x"), "run_cards": ["XLI-77", "XLI-78"]}
            if code:
                rec.update(code=code, expires="2999-01-01T00:00:00Z")
            ds.write_private(os.path.join(ds.STATE, "stepcmd-run-%s.json" % name), json.dumps(rec))
        put(CODE, "coded")
        rc, text = self.run_step("--replay")
        self.assertEqual(rc, 0, text)
        rows = self.posts()
        self.assertEqual([r.get("run_cards") for r in rows], [["XLI-77", "XLI-78"]], "the coded replay row carries them")
        self.reset()
        put(None, "uncoded")
        rc, text = self.run_step("--replay")
        rows = self.posts()
        self.assertEqual(len(rows), 1, text)
        self.assertTrue(rows[0].get("unreachable"))
        self.assertNotIn("run_cards", rows[0], "an unreachable row never carries run_cards")

    def test_t7_a_deploy_printing_the_same_list_twice_sends_it_once(self):
        rc, text, rows = self.go("deploy", prog(LINE + " XLI-77", LINE + " XLI-77"))
        self.assertEqual(rc, 0, text)
        self.assertEqual(rows[-1].get("run_cards"), ["XLI-77", "XLI-78"])
        self.assertNotIn("two different", text)

    def test_t8_a_failed_merge_still_names_its_cards(self):
        rc, text, rows = self.go("merge", prog(LINE, code=1))
        self.assertEqual(rows[-1].get("exit_code"), 1)
        self.assertEqual(rows[-1].get("run_cards"), ["XLI-77", "XLI-78"])


if __name__ == "__main__":
    unittest.main()
