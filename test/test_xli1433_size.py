#!/usr/bin/env python3
"""Offline tests for XLI-1433 Part C (EPM's XLS-13334, plan v4 D7 and EPM's Q2 ruling): a card's size in the estimate.
- est_sizes(client, agent_name): {card: {"lines": N, "actual": bool}} from this agent's own pass facts in Job facts:
  the plan step's fact carries planned_lines (from the plan's "j. Estimated lines"); the merge step's fact carries
  `lines`, one {"card", "pr", "added", "deleted"} per member PR (a batch PR lists each member). A card's size is its
  planned lines until it has a merge fact, then its actual lines (added + deleted of its own member PRs). A card with
  neither fact is not in the result (never 0). Another agent's facts and fail facts are never read. No client
  (--local) or any read problem: {} (soft, never fails the command).
- est_size_bands(sizes): the quartile cuts (q1, q2, q3) of the actual sizes only (a card with no merge fact is left
  out of the fit); None when no card has an actual size.
- est_size_band(lines, bands): "S" up to q1, "M" up to q2, "L" up to q3, "XL" above (a size at a cut is in the lower
  band).
- est_figure(..., sizes=sizes): the pool is the finished cards of the card's own band (actual sizes only) when
  EST_MIN_CARDS of them share it, else today's pool, unchanged. The card's line then reads "size M (about 150 lines)".
- No size data: every estimate line, the list total (Part A) and the report (Part B) are unchanged, byte for byte.
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every name and value is made up.
Run: python3 -I test/test_xli1433_size.py"""
import inspect
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds, WB  # noqa: E402

NOW = 1_800_000_000.0
DAY = 86400.0
AID = "11111111-aaaa-bbbb-cccc-000000001435"
PT_TABS = ("Job facts", "Process Tracking")
REPO = "made-up/repo"


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def plan_fact(card, planned, agent="XPM", result="pass", at=NOW - 3 * DAY):
    return {"key": f"{card} / plan / {at}", "step": "plan", "result": result, "cards": card, "at": iso(at),
            "agent": agent, "repo": REPO, "planned_lines": planned}


def merge_fact(cards, members, agent="XPM", result="pass", at=NOW - 2 * DAY):
    """members: [(card, pr, added, deleted)], one per member PR of the merged PR."""
    return {"key": f"{cards} / merge / {at}", "step": "merge", "result": result, "cards": cards, "at": iso(at),
            "agent": agent, "repo": REPO, "head": "b" * 40,
            "lines": [{"card": c, "pr": pr, "added": a, "deleted": d} for c, pr, a, d in members]}


class FactsClient:
    """Answers a Job facts read with all its rows (another agent's and fail rows too: est_sizes must skip them);
    every other tab is empty. fail: raised on a Job facts read."""
    wb, key, cards_tab = WB, "ldgr_ag_test", "Time per card"

    def __init__(self, rows=(), fail=None, *a, **k):
        self.rows, self.fail, self.calls = list(rows), fail, []

    def tool(self, name, args, what, missing_ok=False, soft=False):
        self.calls.append((name, args))
        tab = str((args or {}).get("tab") or "")
        if tab in PT_TABS:
            if self.fail is not None:
                raise self.fail
            if name in ("ledger_rows_filter", "ledger_export", "ledger_rows_get"):
                return {"rows": [dict(r) for r in self.rows]}
        return {"rows": []} if name.startswith("ledger_rows") else {}

    filter = ds.CiClient.filter


# Four bands of five finished cards each: sizes that every usual quartile method puts in the same band.
BAND_SIZES = {"S": (10, 11, 12, 13, 14), "M": (100, 101, 102, 103, 104), "L": (300, 301, 302, 303, 304),
              "XL": (900, 901, 902, 903, 904)}
BAND_MINUTES = {"S": 30.0, "M": 90.0, "L": 240.0, "XL": 600.0}


def band_cards():
    """[(card, band, size, minutes)]: XLI-200.. in four bands."""
    out, n = [], 200
    for b, sizes in BAND_SIZES.items():
        for s in sizes:
            out.append((f"XLI-{n}", b, s, BAND_MINUTES[b]))
            n += 1
    return out


def band_facts(skip=()):
    """Each band card's plan fact (a made-up plan) and its own one-card merge fact (its actual size)."""
    rows = []
    for c, _b, s, _m in band_cards():
        rows.append(plan_fact(c, 50))
        if c not in skip:
            rows.append(merge_fact(c, [(c, int(c.split("-")[1]), s - s // 3, s // 3)]))
    return rows


def band_history():
    """est_history's shape: every band card finished 2 days ago, all plugin, all XLI (so only the band narrows)."""
    end = NOW - 2 * DAY
    return {c: {"stages": [{"minutes": m, "start": end - m * 60, "end": end, "parts": "plugin"}], "minutes": m,
                "last": end} for c, _b, _s, m in band_cards()}


class Need(unittest.TestCase):
    def need(self, *names):
        for n in names:
            self.assertTrue(callable(getattr(ds, n, None)), f"XLI-1433 Part C: datastash has no {n} yet")

    def need_sizes_param(self):
        self.assertIn("sizes", inspect.signature(ds.est_figure).parameters, "XLI-1433 Part C: est_figure takes sizes")

    def fig(self, card, sizes):
        self.need_sizes_param()
        return ds.est_figure(band_history(), card, NOW, "plugin", None, None, sizes=sizes)

    def sizes(self, rows, agent="XPM"):
        self.need("est_sizes")
        return ds.est_sizes(FactsClient(rows), agent)


class PlannedVsActual(Need):
    def test_planned_until_a_merge_fact(self):
        got = self.sizes([plan_fact("XLI-1", 140)])
        self.assertEqual(got["XLI-1"]["lines"], 140)
        self.assertFalse(got["XLI-1"]["actual"])

    def test_actual_once_merged(self):  # the re-estimate once the merge fact lands
        got = self.sizes([plan_fact("XLI-1", 140), merge_fact("XLI-1", [("XLI-1", 11, 120, 45)])])
        self.assertEqual(got["XLI-1"]["lines"], 165)  # added + deleted, never the planned 140
        self.assertTrue(got["XLI-1"]["actual"])

    def test_merged_with_no_plan_fact(self):
        got = self.sizes([merge_fact("XLI-2", [("XLI-2", 12, 30, 10)])])
        self.assertEqual(got["XLI-2"], {"lines": 40, "actual": True} | {k: v for k, v in got["XLI-2"].items()
                                                                          if k not in ("lines", "actual")})

    def test_two_member_prs_of_one_card_add_up(self):
        got = self.sizes([merge_fact("XLI-3", [("XLI-3", 13, 50, 5), ("XLI-3", 14, 20, 5)])])
        self.assertEqual(got["XLI-3"]["lines"], 80)

    def test_other_agents_and_fail_facts_are_never_read(self):
        got = self.sizes([plan_fact("XLI-4", 140), plan_fact("XLI-4", 999, result="fail", at=NOW - DAY),
                          merge_fact("XLI-4", [("XLI-4", 15, 500, 500)], result="fail"),
                          plan_fact("XLS-5", 77, agent="EPM"), merge_fact("XLS-5", [("XLS-5", 16, 9, 1)], agent="EPM")])
        self.assertEqual(got["XLI-4"], {"lines": 140, "actual": False} | {k: v for k, v in got["XLI-4"].items()
                                                                            if k not in ("lines", "actual")})
        self.assertNotIn("XLS-5", got)


class BatchSplit(Need):
    def test_a_batch_pr_is_split_per_member(self):
        got = self.sizes([merge_fact("XLI-6,XLI-7,XLI-8", [("XLI-6", 21, 100, 20), ("XLI-7", 22, 10, 2),
                                                             ("XLI-8", 23, 300, 0)])])
        self.assertEqual({c: got[c]["lines"] for c in ("XLI-6", "XLI-7", "XLI-8")},
                         {"XLI-6": 120, "XLI-7": 12, "XLI-8": 300})  # each its own member PR, never the batch's 432
        self.assertTrue(all(got[c]["actual"] for c in ("XLI-6", "XLI-7", "XLI-8")))

    def test_a_batch_member_with_no_lines_entry_is_not_given_the_batch(self):
        got = self.sizes([plan_fact("XLI-9", 60), merge_fact("XLI-9,XLI-10", [("XLI-10", 24, 40, 4)])])
        self.assertEqual(got["XLI-10"]["lines"], 44)
        self.assertNotEqual(got.get("XLI-9", {}).get("lines"), 44)
        self.assertNotEqual(got.get("XLI-9", {}).get("lines"), 0)


class NoMergeFact(Need):
    def test_no_facts_is_left_out_never_zero(self):
        got = self.sizes([plan_fact("XLI-1", 140)])
        self.assertNotIn("XLI-99", got)
        self.assertEqual(self.sizes([]), {})

    def test_no_merge_fact_is_left_out_of_the_fit(self):
        self.need("est_size_bands")
        full = ds.est_size_bands(self.sizes(band_facts()))
        # five plan-only cards of 1 line: in the fit (as 0 or as planned) they would pull every cut down
        extra = band_facts() + [plan_fact(f"XLI-3{i:02d}", 1) for i in range(5)]
        self.assertEqual(ds.est_size_bands(self.sizes(extra)), full)
        self.assertIsNone(ds.est_size_bands(self.sizes([plan_fact("XLI-1", 140)])))  # no actual size: no bands
        self.assertIsNone(ds.est_size_bands({}))


class Bands(Need):
    def test_quartile_bands_from_fixtures(self):
        self.need("est_size_bands", "est_size_band")
        sizes = self.sizes(band_facts())
        bands = ds.est_size_bands(sizes)
        self.assertEqual(len(bands), 3)
        self.assertEqual(list(bands), sorted(bands))
        for c, b, s, _m in band_cards():
            self.assertEqual(ds.est_size_band(sizes[c]["lines"], bands), b, f"{c} of {s} lines")
        for lines, b in ((1, "S"), (12, "S"), (100, "M"), (302, "L"), (902, "XL"), (5000, "XL")):
            self.assertEqual(ds.est_size_band(lines, bands), b, f"{lines} lines")

    def test_a_size_at_a_cut_is_in_the_lower_band(self):
        self.need("est_size_bands", "est_size_band")
        bands = ds.est_size_bands(self.sizes(band_facts()))
        self.assertEqual([ds.est_size_band(x, bands) for x in bands], ["S", "M", "L"])


class Pool(Need):
    def test_pool_is_the_band_with_enough_cards(self):
        self.need("est_sizes")
        sizes = self.sizes(band_facts() + [plan_fact("XLI-500", 12), plan_fact("XLI-501", 902)])
        small = self.fig("XLI-500", sizes)
        self.assertEqual(small["minutes"], 30)  # the five S cards, 30 min each
        self.assertEqual(small["rests_on"], ds.EST_MIN_CARDS)
        big = self.fig("XLI-501", sizes)
        self.assertEqual(big["minutes"], 600)
        self.assertEqual(big["rests_on"], 5)

    def test_too_few_in_the_band_keeps_todays_pool(self):
        self.need("est_sizes")
        skip = ("XLI-200",)  # one S card has no merge fact: 4 S cards, under EST_MIN_CARDS
        sizes = self.sizes(band_facts(skip) + [plan_fact("XLI-500", 12)])
        today = ds.est_figure(band_history(), "XLI-500", NOW, "plugin", None, None)
        got = self.fig("XLI-500", sizes)
        self.assertEqual({k: got[k] for k in today}, today)
        self.assertEqual(got["rests_on"], 20)

    def test_a_card_with_no_size_keeps_todays_pool(self):
        self.need("est_sizes")
        sizes = self.sizes(band_facts())
        today = ds.est_figure(band_history(), "XLI-777", NOW, "plugin", None, None)
        got = self.fig("XLI-777", sizes)
        self.assertEqual({k: got[k] for k in today}, today)
        self.assertNotIn("size", ds.est_line("XLI-777", None, None, fig=got))

    def test_no_size_data_is_todays_figure(self):
        for sizes in ({}, None):
            today = ds.est_figure(band_history(), "XLI-500", NOW, "plugin", None, None)
            got = self.fig("XLI-500", sizes)
            self.assertEqual({k: got[k] for k in today}, today)
            self.assertEqual(ds.est_line("XLI-500", None, None, fig=got), ds.est_line("XLI-500", None, None, fig=today))


class Words(Need):
    def test_the_line_names_the_size(self):
        self.need("est_sizes")
        sizes = self.sizes(band_facts() + [plan_fact("XLI-600", 100)])
        line = ds.est_line("XLI-600", None, None, fig=self.fig("XLI-600", sizes))
        self.assertIn("size M (about 100 lines)", line)
        self.assertRegex(line, r"^XLI-600: about 1\.5 h \(")  # the five M cards, 90 min each

    def test_the_words_follow_the_actual_size_once_merged(self):
        self.need("est_sizes")
        merged = merge_fact("XLI-601", [("XLI-601", 31, 250, 52)])
        sizes = self.sizes(band_facts() + [plan_fact("XLI-601", 100), merged])
        line = ds.est_line("XLI-601", None, None, fig=self.fig("XLI-601", sizes))
        self.assertIn("size L (about 302 lines)", line)
        self.assertNotIn("about 100 lines", line)


class ReadSoft(Need):
    def test_a_read_failure_is_no_size(self):
        self.need("est_sizes")
        self.assertEqual(ds.est_sizes(FactsClient(fail=ds.CiProblem("reading Job facts: made-up outage")), "XPM"), {})
        self.assertEqual(ds.est_sizes(None, "XPM"), {})  # --local: no client

    def test_odd_cells_are_skipped_not_fatal(self):
        self.need("est_sizes")
        rows = [plan_fact("XLI-1", "not a number"), plan_fact("XLI-2", None), plan_fact("XLI-3", 140),
                dict(merge_fact("XLI-4", []), lines="garbled"), merge_fact("XLI-5", [("XLI-5", 1, "x", 3)])]
        got = ds.est_sizes(FactsClient(rows), "XPM")
        self.assertEqual(got["XLI-3"]["lines"], 140)
        self.assertNotIn("XLI-1", got)
        self.assertNotIn("XLI-2", got)
        self.assertNotEqual(got.get("XLI-4", {}).get("lines"), 0)


class Command(Base, Need):
    """cmd_estimate end to end: sizes flow into the card lines; no size data or a read failure changes nothing."""

    def setUp(self):
        super().setUp()
        self.agent = dict(ds.read_json(ds.conf_path("web-app"), {}), slug="web-app", agent_id=AID)
        saved = {k: getattr(ds, k) for k in ("est_lookback", "est_spans", "_own_agent", "CiClient", "tpc_is_on",
                                             "est_lanes")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        now = time.time()
        end = now - 2 * DAY
        self.spans = {c: [[m, end - m * 60, end, ["plugin"]]] for c, _b, _s, m in band_cards()}
        # a 21st finished card with no size facts: no quartile of the 21 sits on a tie of equal weights
        self.spans["XLI-299"] = [[60.0, end - 3600, end, ["plugin"]]]
        ds.est_lookback = lambda save=True: {}
        ds.est_spans = lambda files: self.spans
        ds._own_agent = lambda inp: dict(self.agent)
        ds.tpc_is_on = lambda folder: False
        ds.est_lanes = lambda *a, **k: 1
        self.facts = []
        self.facts_fail = None
        test = self

        class Client(FactsClient):
            def __init__(self, *a, **k):
                super().__init__(test.facts, test.facts_fail)
        ds.CiClient = Client

    def est(self, *args):
        rc, out, err = self.run_cmd(ds.cmd_estimate, list(args))
        self.assertEqual(rc, 0, err)
        return out

    def card_lines(self, out):
        return [re.sub(r"; done around .*$", "", x) for x in out.splitlines()
                if re.match(r"^(XLI-\d+|All \d+ cards):", x)]

    def test_no_size_data_is_unchanged(self):  # Part A total and card lines
        base = self.card_lines(self.est("XLI-600", "XLI-601", "--local"))
        self.facts = [{"step": "build-green", "result": "pass", "cards": "XLI-600", "at": iso(time.time() - DAY),
                       "agent": self.agent.get("name") or "XPM", "repo": REPO}]
        got = self.card_lines(self.est("XLI-600", "XLI-601"))
        self.assertEqual(len(got), 3)
        self.assertEqual(got, base)
        self.assertFalse([x for x in got if "size " in x])

    def test_sizes_reach_the_card_line(self):
        self.need("est_sizes")
        name = self.agent.get("name") or "XPM"
        self.facts = [dict(r, agent=name) for r in band_facts() + [plan_fact("XLI-600", 100)]]
        got = self.card_lines(self.est("XLI-600", "XLI-601"))
        [l600] = [x for x in got if x.startswith("XLI-600:")]
        self.assertIn("size M (about 100 lines)", l600)
        [l601] = [x for x in got if x.startswith("XLI-601:")]
        self.assertNotIn("size ", l601)  # no plan or merge fact: no size words
        self.assertTrue([x for x in got if x.startswith("All 2 cards:")])

    def test_a_facts_read_failure_still_prints_every_line(self):
        base = self.card_lines(self.est("XLI-600", "XLI-601", "--local"))
        self.facts_fail = ds.CiProblem("reading Job facts: made-up outage")
        got = self.card_lines(self.est("XLI-600", "XLI-601"))
        self.assertEqual(got, base)

    def test_report_is_unchanged(self):  # Part B: the report reads no size
        self.facts = [dict(r, agent=self.agent.get("name") or "XPM") for r in band_facts()]
        out = self.est("report")
        self.assertTrue(out.startswith("Estimate report:"), out)
        self.assertNotIn("size", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
