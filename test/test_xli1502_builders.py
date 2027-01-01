#!/usr/bin/env python3
"""Offline tests for XLI-1502: `datastash estimate CARD ... --builders N` uses the builder count the agent gives it.
- T1: N builders pack the cards' time left (longest-processing-time first, a card never split): "left with N builders".
- T2: N is used as given: 1 is the plain sum, more than the cards is the longest card, and it is not cut to the live
  helpers (est_lanes) or to anything else.
- T3: no --builders: today's line, byte for byte ("in N lanes" from the live helpers).
- T4: a bad N (0, x, 51, none) is the usage line, the exit of today's bad args.
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every name and value is made up.
Run: python3 -I test/test_xli1502_builders.py"""
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
import test_xli1433_lanes as lanes  # noqa: E402
from test_status import ds  # noqa: E402

DAY = 86400.0


class Builders(lanes.LocalBase):
    """cmd_estimate end to end on three cards of 3 h, 2 h and 1 h (figures stubbed), --local."""

    def setUp(self):
        super().setUp()
        saved = {k: getattr(ds, k) for k in ("est_lookback", "est_spans", "_own_agent", "est_figure")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds.est_lookback = lambda save=True: {}
        now = time.time()
        self.spans = {f"S-{i}": [[40.0, now - 2 * DAY - 2400, now - 2 * DAY, ["server"]]] for i in range(6)}
        ds.est_spans = lambda files: self.spans
        ds._own_agent = lambda inp: dict(self.agent)
        self.figs = {"XLI-1": lanes.fig(180), "XLI-2": lanes.fig(120), "XLI-3": lanes.fig(60)}
        ds.est_figure = lambda history, card, now=None, parts=None, since=None, done=None: dict(self.figs.get(card, lanes.THIN))

    def run_est(self, *args):
        return self.run_cmd(ds.cmd_estimate, list(args))

    def total(self, *args):
        rc, out, err = self.run_est(*args)
        self.assertEqual(rc, 0, err or out)
        [t] = [x for x in out.splitlines() if x.startswith("All ")]
        return t

    def test_t1_builders_3_is_the_longest_card(self):
        self.write_jobs()
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--local", "--builders", "3"),
                         r"^All 3 cards: about 3\.0 h left with 3 builders\b")

    def test_t1_builders_2_packs_the_longest_first(self):
        self.write_jobs()
        # 3 h | 2 h + 1 h: the longest builder has 3 h
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--builders", "2", "--local"),
                         r"^All 3 cards: about 3\.0 h left with 2 builders\b")
        self.figs["XLI-3"] = lanes.fig(150)  # 3 h | 2 h + 2.5 h
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--local", "--builders", "2"),
                         r"^All 3 cards: about 4\.5 h left with 2 builders\b")

    def test_t2_builders_1_is_the_plain_sum(self):
        self.write_jobs()
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--local", "--builders", "1"),
                         r"^All 3 cards: about 6\.0 h left with 1 builders?\b")

    def test_t2_more_builders_than_cards_is_the_longest_card_and_is_not_cut(self):
        self.write_jobs()
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--local", "--builders", "5"),
                         r"^All 3 cards: about 3\.0 h left with 5 builders\b")

    def test_t2_n_is_not_cut_to_the_live_helpers(self):
        self.write_jobs(self.job("j1", "XLI-1", lanes.MYPID), self.job("j2", "XLI-2", lanes.OTHERPID))
        old = ds.est_lanes
        self.addCleanup(setattr, ds, "est_lanes", old)
        ds.est_lanes = lambda *a, **k: 2  # two helpers alive, as when it said "2 lanes"
        t = self.total("XLI-1", "XLI-2", "XLI-3", "--local", "--builders", "5")
        self.assertRegex(t, r"left with 5 builders\b")
        self.assertNotIn("lanes", t)

    def test_t3_no_flag_is_todays_line_byte_for_byte(self):  # green at the base too
        self.write_jobs()
        self.assertRegex(self.total("XLI-1", "XLI-2", "XLI-3", "--local"),
                         r"^All 3 cards: about 6\.0 h left in 1 lane \(")  # no helpers: one lane, the plain sum
        self.write_jobs(self.job("j1", "XLI-1", lanes.MYPID), self.job("j2", "XLI-2", lanes.OTHERPID))
        t = self.total("XLI-1", "XLI-2", "XLI-3", "--local")
        self.assertRegex(t, r"^All 3 cards: about 3\.0 h left in 2 lanes \(6\.0 h of card work\)?")
        self.assertNotIn("builders", t)

    def test_t4_a_bad_builder_count_is_the_usage_line(self):
        self.write_jobs()
        for ok in ("1", "50"):  # the edges are good: the flag is known (so a bad one below is a bad count, not an unknown flag)
            rc, out, err = self.run_est("XLI-1", "XLI-2", "--local", "--builders", ok)
            self.assertEqual(rc, 0, f"--builders {ok}: {out}{err}")
        bad_rc, bad_out, bad_err = self.run_est("XLI-1", "--bogus")  # today's bad args
        self.assertNotEqual(bad_rc, 0)
        for args in (("--builders", "0"), ("--builders", "x"), ("--builders", "51"), ("--builders", "-2"), ("--builders",)):
            rc, out, err = self.run_est("XLI-1", "XLI-2", "--local", *args)
            self.assertEqual(rc, bad_rc, f"{args}: {out}{err}")
            self.assertIn("usage: datastash estimate", out + err, str(args))
            self.assertNotRegex(out, r"(?m)^All \d+ cards")


if __name__ == "__main__":
    unittest.main()
