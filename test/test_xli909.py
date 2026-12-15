#!/usr/bin/env python3
"""XLI-1081 (XLI-909 slice S1): the plain-code burn detector, burn_notices(rows, now, sent=()), in the main script.

Source: plan ~/x/ops/plans/xli-909-plan.md v1, Q2 (ruled R2) and "Slice S1"; card XLI-1081.
rows: {"agent", "hour" (ISO, on the hour, UTC), "est_usd", "woken" (True / False / None = unknown)}; the rows for one
agent and hour (one per model) are summed. Only the last whole hour before `now` is judged. The answer is a list of
{"agent", "hour", "rule", "usd", "baseline"}:
- spike:   the agent has >= 6 non-zero hours in the 48 h before the judged hour (baseline = their median) and
           usd >= max(4 x baseline, 10 USD).
- ceiling: fewer than 6 non-zero history hours and usd >= 25 USD.
- idle:    the judged hour and the 2 before it each >= 0.50 USD and each woken False (None never counts as idle).
- quiet:   an (agent, rule, hour) in `sent` within the 6 h before suppresses the same agent and rule.
Bad rows (not a dict, no agent, bad hour, non-number or negative est_usd) are skipped. It never raises, never prints
and does no I/O. Numbers are constants named BURN_*. Expected answers are worked from these rules, not from code.
Run: python3 -I -m pytest -q test/test_xli909.py"""
import builtins
import importlib.machinery
import importlib.util
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME and folders; no network)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
NOW = datetime(2026, 12, 15, 18, 5, tzinfo=timezone.utc)
CHECKED = "2026-12-15T17:00:00Z"
MISSING = "the plugin has no burn_notices(rows, now, sent) (XLI-909)"


def load():
    loader = importlib.machinery.SourceFileLoader("datastash_xli909", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli909", loader))
    loader.exec_module(mod)
    return mod


def hour(back):
    """The ISO hour `back` hours before the judged hour (0 = the judged hour 17:00, -1 = the running hour 18:00)."""
    return (datetime(2026, 12, 15, 17, tzinfo=timezone.utc) - timedelta(hours=back)).strftime("%Y-%m-%dT%H:00:00Z")


def row(agent, back, usd, woken=True):
    return {"agent": agent, "hour": hour(back), "est_usd": usd, "woken": woken}


def history(agent, usd, n=12, woken=True):
    return [row(agent, i, usd, woken) for i in range(1, n + 1)]


class Detector(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def call(self, rows, sent=(), now=NOW):
        self.assertTrue(hasattr(self.ds, "burn_notices"), MISSING)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            got = self.ds.burn_notices(rows, now, sent)
        self.assertEqual(out.getvalue() + err.getvalue(), "", "burn_notices printed")
        self.assertIsInstance(got, list)
        return got

    def run_it(self, rows, sent=(), now=NOW):
        return sorted((n["agent"], n["rule"], n["hour"]) for n in self.call(rows, sent, now))

    # --- the planner's prototype cases (b1-b12) ---

    def test_b1_spike_against_own_pattern(self):
        rows = history("A", 3.0) + [row("A", 0, 12.0)]
        self.assertEqual(self.run_it(rows), [("A", "spike", CHECKED)], "usd exactly 4 x median (12.0) fires")

    def test_b2_below_four_times_is_quiet(self):
        rows = history("A", 3.0) + [row("A", 0, 11.9)]
        self.assertEqual(self.run_it(rows), [])

    def test_b3_absolute_floor(self):
        rows = history("A", 1.0) + [row("A", 0, 9.9)]
        self.assertEqual(self.run_it(rows), [], "4 x 1.0 is passed, but the 10 USD floor is not")

    def test_b4_own_pattern_not_others(self):
        rows = history("A", 3.0) + history("B", 10.0) + [row("A", 0, 13.0), row("B", 0, 13.0)]
        self.assertEqual(self.run_it(rows), [("A", "spike", CHECKED)])

    def test_b5_models_summed(self):
        rows = history("A", 3.0) + [row("A", 0, 7.0), row("A", 0, 6.0)]
        self.assertEqual(self.run_it(rows), [("A", "spike", CHECKED)])

    def test_b6_history_window_48h(self):
        old = [row("A", 49 + i, 3.0) for i in range(12)]
        rows = old + [row("A", 0, 20.0)]
        self.assertEqual(self.run_it(rows), [], "history older than 48 h is ignored: ceiling rule, 20 < 25")

    def test_b7_ceiling_for_new_agent(self):
        rows = history("N", 3.0, n=5) + [row("N", 0, 25.0)]
        self.assertEqual(self.run_it(rows), [("N", "ceiling", CHECKED)], "usd exactly 25 fires")

    def test_b8_idle_burn(self):
        rows = history("A", 1.0, n=12)[3:] + [row("A", i, 0.6, False) for i in range(3)]
        self.assertEqual(self.run_it(rows), [("A", "idle", CHECKED)])

    def test_b9_idle_needs_three_hours_and_known_false(self):
        two = [row("A", i, 0.6, False) for i in range(2)]
        unknown = [row("B", i, 0.6, None) for i in range(3)]
        self.assertEqual(self.run_it(two + unknown), [])

    def test_b10_only_last_whole_hour(self):
        rows = history("A", 3.0) + [row("A", -1, 50.0)]
        self.assertEqual(self.run_it(rows), [], "the running hour (18:00 at 18:05) is not judged")

    def test_b11_quiet_after_sent(self):
        rows = history("A", 3.0) + [row("A", 0, 20.0)]
        self.assertEqual(self.run_it(rows, sent=[("A", "spike", hour(5))]), [], "sent 5 h ago: quiet")
        self.assertEqual(self.run_it(rows, sent=[("A", "spike", hour(7))]), [("A", "spike", CHECKED)],
                         "sent 7 h ago: past the 6 h quiet")

    def test_b12_bad_rows_skipped(self):
        bad = [None, {}, {"agent": "A", "hour": "x", "est_usd": 99}, {"agent": "A", "hour": hour(0), "est_usd": "9e9"},
               {"agent": "A", "hour": hour(0), "est_usd": -50.0}, {"agent": "", "hour": hour(0), "est_usd": 99.0}]
        rows = history("A", 3.0) + bad + [row("A", 0, 4.0)]
        self.assertEqual(self.run_it(rows), [])

    # --- exact boundaries (plan "Edge cases") ---

    def test_e1_exactly_six_history_hours(self):
        self.assertEqual(self.run_it(history("A", 3.0, n=6) + [row("A", 0, 13.0)]), [("A", "spike", CHECKED)],
                         "6 non-zero history hours: the spike rule applies (13 >= max(12, 10))")
        self.assertEqual(self.run_it(history("A", 3.0, n=5) + [row("A", 0, 13.0)]), [],
                         "5 history hours: the ceiling rule applies, 13 < 25 (the judged hour is not history)")

    def test_e2_four_times_median_even_count(self):
        hist = [row("A", i, float(i)) for i in range(1, 7)]  # 1..6: median 3.5, 4 x = 14.0
        self.assertEqual(self.run_it(hist + [row("A", 0, 14.0)]), [("A", "spike", CHECKED)], "exactly 4 x 3.5 fires")
        self.assertEqual(self.run_it(hist + [row("A", 0, 13.99)]), [], "just under 4 x 3.5 is quiet")

    def test_e3_ten_usd_floor_exact(self):
        self.assertEqual(self.run_it(history("A", 1.0) + [row("A", 0, 10.0)]), [("A", "spike", CHECKED)],
                         "exactly 10 USD fires when 4 x median is below it")
        self.assertEqual(self.run_it(history("A", 1.0) + [row("A", 0, 9.99)]), [])

    def test_e4_ceiling_just_under(self):
        self.assertEqual(self.run_it(history("N", 3.0, n=5) + [row("N", 0, 24.99)]), [])
        self.assertEqual(self.run_it([row("N", 0, 25.0)]), [("N", "ceiling", CHECKED)], "no history at all: ceiling")

    def test_e5_history_at_48h_counts_49h_does_not(self):
        five = history("A", 3.0, n=5)
        self.assertEqual(self.run_it(five + [row("A", 48, 3.0), row("A", 0, 13.0)]), [("A", "spike", CHECKED)],
                         "an hour 48 h before the judged hour is history: 6 hours, spike")
        self.assertEqual(self.run_it(five + [row("A", 49, 3.0), row("A", 0, 13.0)]), [],
                         "an hour 49 h before is not: 5 hours, ceiling, 13 < 25")

    def test_e6_running_hour_is_not_history(self):
        rows = history("A", 3.0, n=5) + [row("A", -1, 3.0), row("A", 0, 13.0)]
        self.assertEqual(self.run_it(rows), [], "the running hour is not one of the 6 history hours")

    def test_e7_earlier_hour_is_not_judged(self):
        rows = [row("A", i, 50.0 if i == 1 else 3.0) for i in range(1, 13)]
        self.assertEqual(self.run_it(rows), [], "a spike at 16:00 is not the last whole hour (17:00): nothing")

    def test_e8_now_on_the_hour(self):
        rows = history("A", 3.0) + [row("A", 0, 13.0), row("A", -1, 50.0)]
        self.assertEqual(self.run_it(rows, now=datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)),
                         [("A", "spike", CHECKED)], "at 18:00:00 the last whole hour is 17:00")

    def test_e9_two_models_in_a_history_hour_summed(self):
        hist = [row("A", i, 1.5) for i in range(1, 13)] + [row("A", i, 1.5) for i in range(1, 13)]
        self.assertEqual(self.run_it(hist + [row("A", 0, 11.9)]), [], "history hours are 3.0 each: 4 x = 12")
        got = self.call(hist + [row("A", 0, 12.0)])
        self.assertEqual([(n["rule"], n["baseline"]) for n in got], [("spike", 3.0)])

    def test_e10_zero_hours_are_not_history(self):
        zeros = [row("A", i, 0.0) for i in range(6, 20)]
        self.assertEqual(self.run_it(history("A", 3.0, n=5) + zeros + [row("A", 0, 13.0)]), [],
                         "5 non-zero hours plus zero hours: still the ceiling rule")
        self.assertEqual(self.run_it(history("A", 3.0, n=6) + [row("A", i, 0.0) for i in range(7, 20)]
                                     + [row("A", 0, 11.0)]), [],
                         "the median is of the non-zero hours (3.0, 4 x = 12), not 0 with the zero hours")

    def test_e11_ceiling_not_used_with_enough_history(self):
        self.assertEqual(self.run_it(history("A", 10.0, n=6) + [row("A", 0, 30.0)]), [],
                         "6 history hours at 10: spike needs 40; the 25 ceiling is only for short history")

    def test_e12_quiet_only_same_agent_and_rule(self):
        rows = history("A", 3.0) + [row("A", 0, 20.0)]
        self.assertEqual(self.run_it(rows, sent=[("A", "spike", hour(0))]), [], "already sent for this hour")
        self.assertEqual(self.run_it(rows, sent=[("A", "idle", hour(1)), ("B", "spike", hour(1))]),
                         [("A", "spike", CHECKED)], "another rule or another agent does not quiet it")

    def test_e13_bad_rows_never_count(self):
        bad = [{"agent": "A", "hour": hour(6), "est_usd": "9e9", "woken": True},
               {"agent": "A", "hour": hour(7), "est_usd": -50, "woken": True},
               {"agent": "", "hour": hour(8), "est_usd": 3.0, "woken": True}, "junk", 7]
        self.assertEqual(self.run_it(history("A", 3.0, n=5) + bad + [row("A", 0, 13.0)]), [],
                         "bad rows are not history hours: 5 hours, ceiling, 13 < 25")
        got = self.call(history("A", 3.0) + [row("A", 0, 13.0), {"agent": "A", "hour": hour(0), "est_usd": -50}])
        self.assertEqual([(n["rule"], n["usd"]) for n in got], [("spike", 13.0)], "a negative row is not summed")
        self.assertEqual(self.run_it([{"agent": "", "hour": hour(0), "est_usd": 99.0}]), [], "empty agent: skipped")
        self.assertEqual(self.run_it([{"hour": hour(0), "est_usd": 99.0}]), [], "no agent: skipped")
        self.assertEqual(self.run_it([{"agent": "A", "hour": hour(0), "est_usd": "9e9"}]), [], "a string is skipped")

    def test_e14_never_raises_on_bad_input(self):
        for rows in (None, "junk", 123, [None, [], "x", {"agent": None}], {"agent": "A"}):
            self.assertEqual(self.call(rows), [], f"rows={rows!r}")
        for sent in (None, "junk", [None, 5, ("A",), ("A", "spike", "x")]):
            self.call(history("A", 3.0) + [row("A", 0, 20.0)], sent=sent)

    def test_e15_idle_boundaries(self):
        self.assertEqual(self.run_it([row("A", i, 0.5, False) for i in range(3)]), [("A", "idle", CHECKED)],
                         "exactly 0.50 USD each hour fires")
        self.assertEqual(self.run_it([row("A", 0, 0.6, False), row("A", 1, 0.49, False), row("A", 2, 0.6, False)]),
                         [], "one hour under 0.50: quiet")
        self.assertEqual(self.run_it([row("A", 0, 0.6, False), row("A", 1, 0.6, None), row("A", 2, 0.6, False)]),
                         [], "woken None in the middle hour never counts as idle")
        self.assertEqual(self.run_it([row("A", 0, 0.6, False), row("A", 1, 0.6, True), row("A", 2, 0.6, False)]),
                         [], "a woken hour breaks the run")
        self.assertEqual(self.run_it([{"agent": "A", "hour": hour(i), "est_usd": 0.6} for i in range(3)]), [],
                         "no woken at all is unknown, never idle")
        self.assertEqual(self.run_it([row("A", i, 0.6, False) for i in range(1, 4)]), [],
                         "three idle hours ending before the judged hour: not judged now")

    def test_e16_notice_fields(self):
        got = self.call(history("A", 3.0) + [row("A", 0, 7.0), row("A", 0, 6.0)])
        self.assertEqual(len(got), 1)
        self.assertEqual(set(got[0]), {"agent", "hour", "rule", "usd", "baseline"})
        self.assertEqual((got[0]["agent"], got[0]["hour"], got[0]["rule"]), ("A", CHECKED, "spike"))
        self.assertAlmostEqual(got[0]["usd"], 13.0)
        self.assertAlmostEqual(got[0]["baseline"], 3.0)

    def test_e17_two_agents_and_two_rules(self):
        rows = (history("A", 3.0) + [row("A", 0, 13.0)] + history("B", 3.0) + [row("B", 0, 13.0)]
                + [row("C", i, 30.0, False) for i in range(3)])
        self.assertEqual(self.run_it(rows), [("A", "spike", CHECKED), ("B", "spike", CHECKED),
                                             ("C", "ceiling", CHECKED), ("C", "idle", CHECKED)])

    def test_e18_constants_named_burn(self):
        self.assertTrue(hasattr(self.ds, "burn_notices"), MISSING)
        vals = set()
        for name in dir(self.ds):
            v = getattr(self.ds, name)
            if name.startswith("BURN_"):
                if isinstance(v, timedelta):
                    v = v.total_seconds() / 3600
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    vals.add(float(v))
        for want in (6, 4, 10, 25, 3, 0.5, 48):
            self.assertIn(float(want), vals, f"no BURN_* constant holds the plan's number {want}")

    def test_e19_no_file_io(self):
        rows = history("A", 3.0) + [row("A", 0, 13.0)]

        def refuse(*a, **k):
            raise AssertionError("burn_notices opened a file")
        with mock.patch.object(builtins, "open", refuse), mock.patch.object(os, "open", refuse):
            self.assertEqual(self.run_it(rows), [("A", "spike", CHECKED)])


if __name__ == "__main__":
    unittest.main()
