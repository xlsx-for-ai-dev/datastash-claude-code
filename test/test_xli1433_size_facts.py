#!/usr/bin/env python3
"""XLI-1433 Part C fact wiring (plan v5 D7: "The fact fields are written by each agent's own PT step commands"): the
plugin's `datastash step` (parts/comp_t_29.py) keeps the size lines the PT step commands print, as it keeps
`datastash-cards:` on a merge (XLI-1354), and puts them on the step's own fact row:
- plan step: a whole output line `datastash-planned-lines: N` (pt-kit plan-check) -> planned_lines = N (an int).
- merge step: whole output lines `datastash-lines: CARD PR +ADDED -DELETED` (pt-kit pr-lines, one per member PR of a
  batch) -> lines = [{"card", "pr", "added", "deleted"}, ...], one per member PR (est_sizes sums them per card).
- No such line, or a malformed one: no new key; the row is today's row, and the step is not failed by it.
- est_sizes (Part C) reads back exactly what the step stored (end to end, through the posted rows).
Line formats: ~/bin/pt-kit/tests/xli-1433-size-facts.test.sh. Fake dds over the plugin's http seam; the step command
is a real child process (StepBase). A throwaway HOME, enforced by test/harness.py; no network. Every value is made up.
Run: python3 -I test/test_xli1433_size_facts.py"""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_xli1183d1_step import StepBase, PY, CODE, REPO, SHA  # noqa: E402
from test_xli1354_run_cards import prog  # noqa: E402
from test_xli1433_size import FactsClient  # noqa: E402
from test_status import ds  # noqa: E402

PASSL = "XLI-77 plan: PASS, XLI-77-plan.md has sections a-j and the repro, repro-shows and card-tests lines"
TODAY_KEYS = {"code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word", "output_sha256", "started",
              "ended", "run_cards", "head"}
SAME = ("code", "cards", "step", "repo", "pr", "sha", "exit_code", "pass_word")
AGENT = "web-app"


def member(x):
    """A stored member as a comparable tuple: (card, pr as text, added, deleted)."""
    return (x.get("card"), str(x.get("pr")), x.get("added"), x.get("deleted"))


class SizeFacts(StepBase):
    def lst(self):
        return super().lst() + [{"step": "plan", "kind": "run", "argv": [PY, "-c", "pass"], "pass_word": "PASS",
                                 "minutes": 5}]

    def go(self, step, argv, card="XLI-77"):
        self.clear_fn = lambda body: self.cleared(step, argv, (card,))
        n = len(self.posts())
        rc, text = self.run_step(card, step)
        rows = self.posts()[n:]
        self.assertTrue(rows, f"the {step} fact was posted: {text}")
        return rc, text, rows[-1]

    def plan(self, *lines):
        return self.go("plan", prog(*lines, end=PASSL))

    def merge(self, *lines):
        return self.go("merge", prog(*lines, end="MERGED 42"))


class PlanStep(SizeFacts):
    def test_p1_planned_lines_line_is_stored_on_the_plan_fact(self):
        rc, text, row = self.plan("datastash-planned-lines: 120")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("planned_lines"), 120, "planned_lines, a whole number, on the plan step's own fact")
        self.assertEqual((row.get("code"), row.get("step")), (CODE, "plan"), "still the coded plan row")

    def test_p2_line_written_in_two_pieces_is_found(self):
        rc, text, row = self.plan(("datastash-planned-lines: 1", 0.3), ("35\n", 0.1))
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("planned_lines"), 135)

    def test_p3_plan_line_with_cr_ending_is_found(self):
        rc, text, row = self.plan("datastash-planned-lines: 88\r")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("planned_lines"), 88)

    def test_p4_a_merge_step_printing_planned_lines_stores_no_planned_lines(self):
        rc, text, row = self.merge("datastash-planned-lines: 120")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("planned_lines", row, "planned_lines goes only on the plan step's fact")


class MergeStep(SizeFacts):
    def test_m1_one_pr_stores_its_added_and_deleted(self):
        rc, text, row = self.merge("datastash-lines: XLI-77 42 +120 -45")
        self.assertEqual(rc, 0, text)
        self.assertIsInstance(row.get("lines"), list, "lines on the merge step's own fact")
        self.assertEqual([member(x) for x in row["lines"]], [("XLI-77", "42", 120, 45)])
        self.assertEqual((row.get("code"), row.get("step")), (CODE, "merge"), "still the coded merge row")

    def test_m2_a_batch_stores_one_entry_per_member_pr_never_the_sum(self):
        rc, text, row = self.merge("datastash-lines: XLI-76 21 +100 -20", "datastash-lines: XLI-77 22 +10 -2",
                                   "datastash-lines: XLI-78 23 +300 -0")
        self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(member(x) for x in row.get("lines") or []),
                         [("XLI-76", "21", 100, 20), ("XLI-77", "22", 10, 2), ("XLI-78", "23", 300, 0)])

    def test_m3_two_prs_of_one_card_are_both_kept_and_sum_for_the_card(self):
        rc, text, row = self.merge("datastash-lines: XLI-77 22 +10 -2", "datastash-lines: XLI-77 24 +30 -8")
        self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(member(x) for x in row.get("lines") or []), [("XLI-77", "22", 10, 2), ("XLI-77", "24", 30, 8)])
        got = ds.est_sizes(FactsClient([stored(row, 2)]), AGENT)
        self.assertEqual(got.get("XLI-77"), {"lines": 50, "actual": True}, "summed for the card: 10+2+30+8")

    def test_m4_a_prove_step_printing_lines_stores_no_lines(self):
        rc, text, row = self.go("prove", prog("datastash-lines: XLI-77 42 +120 -45", end="PROVED"))
        self.assertEqual(rc, 0, text)
        self.assertNotIn("lines", row, "lines goes only on the merge step's fact")

    def test_m5_a_failed_merge_still_keeps_its_lines(self):
        rc, text, row = self.go("merge", prog("datastash-lines: XLI-77 42 +7 -1", code=1, end="MERGED 42"))
        self.assertEqual(row.get("exit_code"), 1)
        self.assertEqual([member(x) for x in row.get("lines") or []], [("XLI-77", "42", 7, 1)])


class NothingNew(SizeFacts):
    def test_n1_plan_with_no_line_is_todays_row(self):
        rc, text, row = self.plan("nothing to see")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("planned_lines", row)
        self.assertNotIn("lines", row)
        self.assertLessEqual(set(row), TODAY_KEYS, "no new key on a row with no size line")

    def test_n2_merge_with_no_line_is_todays_row(self):
        rc, text, row = self.merge("datastash-cards: XLI-77")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("lines", row)
        self.assertNotIn("planned_lines", row)
        self.assertLessEqual(set(row), TODAY_KEYS, "no new key on a row with no size line")

    def test_n3_the_size_line_adds_its_key_and_nothing_else_changes(self):
        _rc, _t, bare = self.plan("x")
        _rc, _t, sized = self.plan("datastash-planned-lines: 120")
        self.assertEqual(set(sized) - set(bare), {"planned_lines"}, "only planned_lines is new")
        self.assertEqual({k: sized.get(k) for k in SAME}, {k: bare.get(k) for k in SAME})
        _rc, _t, bare = self.merge("x")
        _rc, _t, sized = self.merge("datastash-lines: XLI-77 42 +1 -1")
        self.assertEqual(set(sized) - set(bare), {"lines"}, "only lines is new")
        self.assertEqual({k: sized.get(k) for k in SAME}, {k: bare.get(k) for k in SAME})


class Malformed(SizeFacts):
    BAD_PLAN = ("datastash-planned-lines: abc", "datastash-planned-lines: -5", "datastash-planned-lines:",
                "datastash-planned-lines: 12.5", "say datastash-planned-lines: 120", "datastash-planned-lines: 120 lines")
    BAD_MERGE = ("datastash-lines: XLI-77 42 +x -3", "datastash-lines: XLI-77 +3 -4", "datastash-lines: XLI-77 42 120 45",
                 "datastash-lines: xli-77 42 +1 -1", "datastash-lines:", "see datastash-lines: XLI-77 42 +1 -1",
                 "datastash-lines: XLI-77 42 +1 -1 extra")

    def test_b1_malformed_plan_lines_are_ignored_and_not_fatal(self):
        for bad in self.BAD_PLAN:
            with self.subTest(line=bad):
                rc, text, row = self.plan(bad)
                self.assertEqual(rc, 0, text)
                self.assertNotIn("planned_lines", row)
                self.assertNotIn("Traceback", text)

    def test_b2_malformed_merge_lines_are_ignored_and_not_fatal(self):
        for bad in self.BAD_MERGE:
            with self.subTest(line=bad):
                rc, text, row = self.merge(bad)
                self.assertEqual(rc, 0, text)
                self.assertNotIn("lines", row)
                self.assertNotIn("Traceback", text)

    def test_b3_a_good_line_beside_a_malformed_one_is_still_kept(self):
        rc, text, row = self.plan("datastash-planned-lines: abc", "datastash-planned-lines: 140")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("planned_lines"), 140)
        rc, text, row = self.merge("datastash-lines: XLI-77 42 +x -3", "datastash-lines: XLI-78 43 +9 -4")
        self.assertEqual(rc, 0, text)
        self.assertEqual([member(x) for x in row.get("lines") or []], [("XLI-78", "43", 9, 4)])


def stored(row, days_ago):
    """The posted row as Job facts holds it: dds adds agent, result and at; cards is the card list joined."""
    out = dict(row)
    cards = out.get("cards")
    out.update(agent=AGENT, result="pass", at=time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - days_ago * 86400)),
               cards=", ".join(cards) if isinstance(cards, list) else cards)
    return out


class EndToEnd(SizeFacts):
    def test_e1_planned_size_until_merge_read_back_by_est_sizes(self):
        _rc, text, plan_row = self.plan("datastash-planned-lines: 120")
        got = ds.est_sizes(FactsClient([stored(plan_row, 3)]), AGENT)
        self.assertEqual(got.get("XLI-77"), {"lines": 120, "actual": False}, text)

    def test_e2_actual_size_after_merge_read_back_by_est_sizes(self):
        _rc, _t, plan_row = self.plan("datastash-planned-lines: 120")
        _rc, text, merge_row = self.merge("datastash-lines: XLI-77 42 +100 -30", "datastash-lines: XLI-78 43 +10 -2")
        got = ds.est_sizes(FactsClient([stored(plan_row, 3), stored(merge_row, 2)]), AGENT)
        self.assertEqual(got, {"XLI-77": {"lines": 130, "actual": True}, "XLI-78": {"lines": 12, "actual": True}}, text)

    def test_e3_no_size_lines_mean_no_sizes(self):
        _rc, _t, plan_row = self.plan("nothing")
        _rc, _t, merge_row = self.merge("nothing")
        self.assertEqual(ds.est_sizes(FactsClient([stored(plan_row, 3), stored(merge_row, 2)]), AGENT), {})


if __name__ == "__main__":
    unittest.main()
