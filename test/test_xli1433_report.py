#!/usr/bin/env python3
"""Offline tests for XLI-1433 Part B (EPM's XLS-13334): `datastash estimate report [--weeks N]`, the accuracy report.
- Per ISO week (labelled YYYY-Www, in the person's time zone): the cards marked done that have an estimate and an
  actual (the Estimates tab: estimate_minutes, actual_minutes, done_at): their count, sum of estimates, sum of actuals
  (as est_hours shows time) and median error. Error = (actual - estimate) / estimate, as a percent.
- Before vs now: "before" is the weeks shown before the latest one, "now" the latest week.
- The cards Process Tracking closed that week (close pass facts of this agent) with no `estimate done` (no done_at in
  the Estimates tab), named.
- Bulk marks: several cards with the exact same done_at second (one `estimate done A B C` call or one tracker sweep),
  named and left out of the count, sums and error figures. Two cards one second apart are not a bulk mark.
- --weeks N: only the latest N weeks.
- No data: a plain "not enough data yet" line, exit 0. A read failure (CiProblem): still prints, exit 0.
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every name and value is made up.
Run: python3 -I test/test_xli1433_report.py"""
import datetime
import json
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds, WB  # noqa: E402

DAY = 86400.0
AID = "11111111-aaaa-bbbb-cccc-000000001434"
TAB = "Estimates"
PT_TABS = ("Job facts", "Process Tracking")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def week_label(t):
    y, w, _d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isocalendar()
    return f"{y}-W{w:02d}"


def week_start(t):
    d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
    d = (d - datetime.timedelta(days=d.isoweekday() - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.timestamp()


def pct(n):
    """n percent as the report may print it: 10%, +10%, 10.0 %; never 110% or 1.10%."""
    return rf"(?<![\d.])\+?{n}(?:\.0+)?\s?%"


def est_row(card, est, act=None, done=None, made=None):
    r = {"card": card, "estimate_minutes": est, "rests_on": 9, "estimated_at": iso(made if made else (done or 0) - DAY)}
    if done is not None:
        r.update(actual_minutes=act, done_at=iso(done))
    return r


def fact(agent, card, step, t, result="pass"):
    return {"key": f"{card} / {step} / {int(t)}", "step": step, "result": result, "cards": card, "at": iso(t),
            "agent": agent, "repo": "made-up/repo", "head": "b" * 40}


class Client:
    """The fake datastash door: each tab answers all its rows to every read (as test_xli1433_lanes's FactsClient), so
    the report must pick the rows it wants itself. fail: every call raises it."""
    key, cards_tab = "ldgr_ag_test", "Time per card"

    def __init__(self, key, workbook, deadline, tabs=None, fail=None):
        self.wb, self.tabs, self.fail, self.calls = workbook, tabs or {}, fail, []

    def tool(self, name, args, what, missing_ok=False, soft=False):
        self.calls.append((name, args))
        if self.fail is not None:
            raise self.fail
        tab = str((args or {}).get("tab") or "")
        if name in ("ledger_rows_filter", "ledger_export", "ledger_rows_get", "ledger_rows_since"):
            return {"rows": [dict(r) for r in self.tabs.get(tab, [])]}
        return {}

    filter = ds.CiClient.filter
    get = ds.CiClient.get


class ReportBase(Base):
    def setUp(self):
        super().setUp()
        self.agent = dict(ds.read_json(ds.conf_path("web-app"), {}), slug="web-app", agent_id=AID)
        self.me = self.agent["name"]
        saved = {k: getattr(ds, k) for k in ("_own_agent", "CiClient", "tpc_is_on", "est_lookback")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds._own_agent = lambda inp: dict(self.agent)
        ds.tpc_is_on = lambda folder: True
        ds.est_lookback = lambda save=True: {}
        tz = os.environ.get("DATASTASH_TZ")
        os.environ["DATASTASH_TZ"] = "UTC"
        self.addCleanup(lambda: os.environ.pop("DATASTASH_TZ") if tz is None else os.environ.update(DATASTASH_TZ=tz))
        self.now = time.time()
        ds.ensure_dirs()  # the estimates tab burn setup named for this workbook, as est_tab keeps it
        ds.write_private(ds.EST_TABS_PATH, json.dumps({WB.lower(): {"tab": TAB, "at": int(self.now)}}))
        self.tabs, self.fail = {TAB: [], **{t: [] for t in PT_TABS}}, None
        ds.CiClient = lambda key, wb, deadline: Client(key, wb, deadline, self.tabs, self.fail)

    def put(self, est=(), pt=()):
        self.tabs[TAB] = list(est)
        for t in PT_TABS:
            self.tabs[t] = list(pt)
        marks = {r["card"]: int(ds.ci_instant(r["done_at"])) for r in est if r.get("done_at")}
        ds.write_private(ds.EST_DONE_PATH, json.dumps(marks))  # the same marks on this computer

    def report(self, *args):
        rc, out, err = self.run_cmd(ds.cmd_estimate, ["report", *args])
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(rc, 0, f"XLI-1433: `datastash estimate report` exits 0 (out {out!r}, err {err!r})")
        self.assertTrue(out.strip(), "XLI-1433: the report always prints")
        return out


class Weeks(ReportBase):
    """Three weeks of done marks: two before at +50%, the latest week (now) at a median of +10%."""

    def setUp(self):
        super().setUp()
        w0 = week_start(self.now)
        t0 = w0 + (self.now - w0) / 2  # in the current week, in the past
        t1, t2 = w0 - 4 * DAY, w0 - 11 * DAY  # Thursdays of the two weeks before
        self.labels = [week_label(t0), week_label(t1), week_label(t2)]
        self.assertEqual(len(set(self.labels)), 3)
        self.t = (t0, t1, t2)
        est = [
            # now: errors 0, 5, 10, 25, 100 % (median 10); 340 min estimated, 419 actual
            est_row("XLI-501", 60, 60, t0 - 900), est_row("XLI-502", 120, 126, t0 - 800),
            est_row("XLI-503", 30, 33, t0 - 700), est_row("XLI-504", 80, 100, t0 - 699),  # one second apart: no bulk
            est_row("XLI-505", 50, 100, t0 - 600),
            # a bulk mark: three cards on one done_at second, each +400 %: named, never in the figures
            est_row("XLI-511", 60, 300, t0 - 300), est_row("XLI-512", 60, 300, t0 - 300),
            est_row("XLI-513", 60, 300, t0 - 300),
            # done with no estimate: no error to count
            {"card": "XLI-521", "actual_minutes": 50, "done_at": iso(t0 - 200)},
            # estimated, not done
            est_row("XLI-522", 45, made=t0 - DAY),
            # week -1: three at +50 % (180 min estimated, 270 actual)
            est_row("XLI-401", 60, 90, t1), est_row("XLI-402", 60, 90, t1 + 60), est_row("XLI-403", 60, 90, t1 + 120),
            # week -2: two at +50 % (140 min estimated, 210 actual)
            est_row("XLI-301", 40, 60, t2), est_row("XLI-302", 100, 150, t2 + 60),
            # closed by PT in week -1, estimated but never marked done
            est_row("XLI-602", 70, made=t1 - DAY),
        ]
        pt = [
            fact(self.me, "XLI-601", "close", t0 - 100),  # closed now, no Estimates row at all
            fact(self.me, "XLI-602", "close", t1 + 300),  # closed in week -1, never marked done
            fact(self.me, "XLI-501", "close", t0 - 850),  # closed and marked done: not named
            fact(self.me, "XLI-603", "close", t0 - 90, result="fail"),  # a failed close: not closed
            fact(self.me, "XLI-604", "build-green", t0 - 80),  # another step: not a close
        ]
        self.put(est, pt)

    def line_of(self, out, label):
        got = [x for x in out.splitlines() if label in x]
        self.assertTrue(got, f"XLI-1433: the report has a line for ISO week {label}:\n{out}")
        return got[0]

    def test_each_week_counts_sums_and_median_error(self):
        out = self.report()
        now, w1, w2 = (self.line_of(out, x) for x in self.labels)
        self.assertRegex(now, r"\b5 cards?\b")  # bulk marks and the card with no estimate left out
        self.assertIn(ds.est_hours(340), now)
        self.assertIn(ds.est_hours(419), now)
        self.assertRegex(now, pct(10))
        self.assertRegex(w1, r"\b3 cards?\b")
        self.assertIn(ds.est_hours(180), w1)
        self.assertIn(ds.est_hours(270), w1)
        self.assertRegex(w1, pct(50))
        self.assertRegex(w2, r"\b2 cards?\b")
        self.assertIn(ds.est_hours(140), w2)
        self.assertIn(ds.est_hours(210), w2)
        self.assertRegex(w2, pct(50))
        self.assertLess(out.index(self.labels[1]), out.index(self.labels[0]))  # oldest first, the latest last
        self.assertLess(out.index(self.labels[2]), out.index(self.labels[1]))

    def test_before_vs_now(self):
        out = self.report()
        before = [x for x in out.splitlines() if re.search(r"\bbefore\b", x, re.I)]
        now = [x for x in out.splitlines() if re.search(r"\bnow\b", x, re.I)]
        self.assertTrue(before and now, f"XLI-1433: the report says before vs now:\n{out}")
        self.assertTrue(any(re.search(pct(50), x) for x in before), out)
        self.assertTrue(any(re.search(pct(10), x) for x in now), out)

    def test_closed_with_no_estimate_done_are_named(self):
        out = self.report()
        for c in ("XLI-601", "XLI-602"):
            self.assertRegex(out, rf"\b{c}\b")
        for c in ("XLI-603", "XLI-604"):  # a failed close, another step
            self.assertNotRegex(out, rf"\b{c}\b")
        for x in out.splitlines():  # a closed card marked done is never in the closed-with-no-done names
            if "XLI-601" in x:
                self.assertNotIn("XLI-501", x)

    def test_bulk_marks_are_named_and_left_out(self):
        out = self.report()
        for c in ("XLI-511", "XLI-512", "XLI-513"):
            self.assertRegex(out, rf"\b{c}\b")
        now = self.line_of(out, self.labels[0])
        self.assertNotRegex(now, r"\b8 cards?\b")
        self.assertNotIn(ds.est_hours(520), now)  # 340 + 3 x 60
        for x in out.splitlines():  # one second apart is not a bulk mark
            if "XLI-511" in x:
                self.assertNotIn("XLI-503", x)
                self.assertNotIn("XLI-504", x)

    def test_weeks_limits_the_weeks_shown(self):
        out = self.report("--weeks", "1")
        self.line_of(out, self.labels[0])
        self.assertNotIn(self.labels[1], out)
        self.assertNotIn(self.labels[2], out)
        self.assertNotRegex(out, r"\bXLI-602\b")  # week -1's closed card is not shown either
        out = self.report("--weeks", "2")
        self.line_of(out, self.labels[0])
        self.line_of(out, self.labels[1])
        self.assertNotIn(self.labels[2], out)


class NoData(ReportBase):
    def test_no_data_is_a_plain_line(self):
        self.put()
        out = self.report()
        self.assertRegex(out, r"(?i)not enough data yet")
        self.assertNotRegex(out, r"\d{4}-W\d{2}")

    def test_only_bulk_marks_is_not_enough_data(self):
        t = self.now - 3600
        self.put([est_row("XLI-711", 60, 90, t), est_row("XLI-712", 60, 90, t)])
        out = self.report()
        self.assertRegex(out, r"(?i)not enough data yet")


class ReadFailure(ReportBase):
    def test_a_read_failure_still_prints_and_exits_0(self):
        self.put([est_row("XLI-801", 60, 90, self.now - 3600)])
        self.fail = ds.CiProblem("reading Estimates: made-up outage")
        self.report()


if __name__ == "__main__":
    unittest.main(verbosity=2)
