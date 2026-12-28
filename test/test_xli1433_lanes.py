#!/usr/bin/env python3
"""Offline tests for XLI-1433 Part A (EPM's XLS-13334): a list's estimate counts the lanes running and lands once.
- est_total_line's old call shape (no lanes) gives today's line, byte for byte (the parity call shape).
- With lanes: the total is the longest lane (longest-processing-time first), not the sum; "in N lanes" and "of card
  work" are always there; "left" means each card's figure less its time so far.
- Lanes: distinct cards of this agent's live subagent jobs (any live session of it on this computer) and the `on` cards
  of its saved status `running`; at least 1; capped at the cards not done that have a figure.
- Batch: the shared landing tail T is the recency-weighted median of the session minutes finished cards spent inside
  their own build-green to live-after window (this agent's own pass facts); each lane loses T, the list adds it once.
  Fewer than EST_MIN_CARDS windows, --local, or any read problem: T = 0 and no "landing as one batch".
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every name and value is made up.
Run: python3 -I test/test_xli1433_lanes.py"""
import inspect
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

NOW = 1_800_000_000.0
DAY = 86400.0
H = 3600.0
AID = "11111111-aaaa-bbbb-cccc-000000001433"
ME = "box-1433"
MYPID, OTHERPID, GONEPID = 41001, 41002, 41003


def fig(minutes, so_far=0.0):
    """A card's figure as est_figure gives it."""
    return {"minutes": minutes, "low": minutes, "high": minutes, "rests_on": 9, "so_far": so_far, "finished": 9,
            "like": 9, "rough": False}


THIN = {"minutes": None, "low": None, "high": None, "rests_on": 2, "so_far": 0.0, "finished": 2, "like": 2, "rough": False}


def rows_of(figs, done=()):
    return [(c, f["minutes"], f["rests_on"], None) for c, f in figs.items()] + [(c, None, 0, 90.0) for c in done]


class Need(unittest.TestCase):
    def need(self, *names):
        for n in names:
            self.assertTrue(callable(getattr(ds, n, None)), f"XLI-1433: datastash has no {n} yet")

    def need_lanes_shape(self):
        params = inspect.signature(ds.est_total_line).parameters
        self.assertIn("lanes", params, "XLI-1433: est_total_line takes lanes")
        self.assertIn("tail", params, "XLI-1433: est_total_line takes tail")


class OldShape(Need):
    """1. The old call shape (no lanes) gives exactly today's line (test_xli455's cases)."""

    def test_no_lanes_is_todays_line(self):
        self.need_lanes_shape()
        figs = {"B-2": {"minutes": 66, "so_far": 0.0}, "B-3": {"minutes": 66, "so_far": 0.0}}
        rows = [("B-1", None, 0, 810.0), ("B-2", 66, 242, None), ("B-3", 66, 242, None)]
        self.assertEqual(ds.est_total_line(rows, figs, NOW),
                         f"All 3 cards: about 2.2 h left (1 done); done around {ds.est_when(NOW + 132 * 60)}")
        self.assertEqual(ds.est_total_line(rows, figs, NOW, None, lanes=None, tail=None), ds.est_total_line(rows, figs, NOW))
        marked = ds.est_total_line([("B-1", 60, 5, None), ("B-2", 66, 242, None)],
                                   {"B-1": {"minutes": 60, "so_far": 0.0}, "B-2": {"minutes": 66, "so_far": 0.0}},
                                   NOW, done={"B-1": NOW})
        self.assertEqual(marked, f"All 2 cards: about 1.1 h left (1 done); done around {ds.est_when(NOW + 66 * 60)}")
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, 30.0)], {}, NOW), "All 2 cards: done")
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, None)], {"B-2": {}}, NOW),
                         "All 2 cards: not enough data yet (1 done)")


class Lanes(Need):
    """2, 3, 8, 9, 10: the total is the longest lane plus one landing."""

    def test_three_cards_three_helpers_is_the_longest_card(self):  # 2. EPM's shop case: never 6.7 h
        self.need_lanes_shape()
        figs = {"SHOP-1": fig(126), "SHOP-2": fig(132), "SHOP-3": fig(144)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=3, tail=0)
        self.assertIn("All 3 cards: about 2.4 h left in 3 lanes", line)
        self.assertIn("6.7 h of card work", line)
        self.assertIn(f"done around {ds.est_when(NOW + 144 * 60)}", line)
        self.assertNotIn("landing as one batch", line)

    def test_lpt_two_lanes(self):  # 3. 5, 4, 3, 3, 3 h in 2 lanes: 10 h by the plan's rule, never 18 h
        self.need("est_lanes_schedule")
        # Plan v2 c/D1 (PM ruling 12-28: the rule wins over test 3's 9 h): sort high to low, each to the least-loaded
        # lane: 5 -> A, 4 -> B, 3 -> B (7), 3 -> A (8), 3 -> B (10). The largest load is 10 h.
        got = ds.est_lanes_schedule([300, 240, 180, 180, 180], 2)
        self.assertEqual(got, 600)
        self.assertNotIn(got, (1080, 540))
        self.assertEqual(ds.est_lanes_schedule([300, 240, 180, 180, 180], 1), 1080)
        self.assertEqual(ds.est_lanes_schedule([], 3), 0)

    def test_one_lane_says_so(self):  # 6 (words) and E1
        self.need_lanes_shape()
        figs = {"X-1": fig(60), "X-2": fig(90)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=1, tail=0)
        self.assertIn("about 2.5 h left in 1 lane", line)
        self.assertNotIn("1 lanes", line)
        self.assertIn("2.5 h of card work", line)

    def test_batch_arithmetic(self):  # 8. left 3 h and 15 min, T 30 min, 2 lanes: 2.5 h and 0 h lanes, 3.0 h left
        self.need_lanes_shape()
        figs = {"X-1": fig(180), "X-2": fig(15)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=2, tail=30)
        self.assertIn("All 2 cards: about 3.0 h left in 2 lanes, landing as one batch", line)
        self.assertIn("of card work", line)
        self.assertIn(f"done around {ds.est_when(NOW + 180 * 60)}", line)

    def test_left_means_left(self):  # 9. 5.2 h figure, 3.3 h so far: adds 1.9 h, never 5.2 h
        self.need_lanes_shape()
        figs = {"XLI-959": fig(312, so_far=198.0), "XLI-960": fig(60)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=1, tail=0)
        self.assertIn("about 2.9 h left in 1 lane", line)  # 114 + 60 min; today: 6.2 h (312 + 60)
        self.assertIn("2.9 h of card work", line)
        self.assertIn(f"done around {ds.est_when(NOW + 174 * 60)}", line)

    def test_done_and_thin_cards_are_in_no_lane(self):  # 10, E5, E6
        self.need_lanes_shape()
        figs = {"X-1": fig(60), "X-2": fig(90), "X-3": dict(THIN)}
        rows = rows_of(figs, done=("X-4",))
        line = ds.est_total_line(rows, figs, NOW, None, lanes=2, tail=0)
        self.assertIn("All 4 cards: about 1.5 h left in 2 lanes", line)
        self.assertIn("2.5 h of card work", line)
        self.assertIn("1 done", line)
        self.assertIn("1 not enough data yet", line)
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, 30.0)], {}, NOW, None, lanes=2,
                                           tail=30), "All 2 cards: done")
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, None)], {"B-2": dict(THIN)}, NOW,
                                           None, lanes=2, tail=30), "All 2 cards: not enough data yet (1 done)")


class LocalBase(Base, Need):
    """This agent's own jobs and status files on this computer, with made-up processes."""

    def setUp(self):
        super().setUp()
        self.agent = dict(ds.read_json(ds.conf_path("web-app"), {}), slug="web-app", agent_id=AID)
        live = {MYPID: f"s{MYPID}", OTHERPID: f"s{OTHERPID}"}
        for name, fn in (("_alive", lambda pid: pid in live), ("_proc_start", lambda pid: live.get(pid)),
                         ("_jobs_proc", lambda: (MYPID, live[MYPID])), ("_device_name", lambda: ME)):
            old = getattr(ds, name)
            setattr(ds, name, fn)
            self.addCleanup(setattr, ds, name, old)

    def job(self, jid, card, pid, kind="subagent", ended=None, finished=None):
        r = {"id": jid, "kind": kind, "what": f"build {card or 'nothing'}", "card": card, "computer": ME, "session": "s",
             "started": time.time() - 600, "last_seen": time.time() - 60, "last_step": "", "outcome": "running",
             "pid": pid, "pstart": f"s{pid}"}
        if ended:
            r.update(ended=ended, outcome="finished")
        return r, finished

    def write_jobs(self, *jobs):
        st, paths = {"jobs": {}}, {}
        for r, finished in jobs:
            st["jobs"][r["id"]] = r
            if finished is not None:
                tp = os.path.join(self.folder, f"{r['id']}.jsonl")
                with open(tp, "w") as f:
                    f.write("{}\n")
                with open(tp[: -len(".jsonl")] + ".meta.json", "w") as f:
                    json.dump({"finished": finished}, f)
                paths[r["id"]] = tp
        ds.ensure_dirs()
        ds.write_private(ds._jobs_path("web-app"), json.dumps(st))
        ds.write_private(ds._jobs_paths_path("web-app"), json.dumps(paths))

    def save_running(self, *cards):
        ds.save_own_status(self.agent, self.folder, {"doing": "Building the list's cards.", "details": "",
                                                     "running": [{"what": f"helper on {c}", "on": c} for c in cards]})

    def lanes(self):
        self.need("est_lanes")
        return ds.est_lanes(self.agent, self.folder, time.time())


class LanesFromJobs(LocalBase):
    def test_live_subagents_in_any_session_count_once_per_card(self):  # 4, E3, E4
        self.write_jobs(self.job("j1", "XLI-1", MYPID),
                        self.job("j2", "XLI-2", OTHERPID),  # another live session of this agent: still a lane
                        self.job("j3", "XLI-3", GONEPID),  # its process is gone: not a lane
                        self.job("j4", "XLI-4", MYPID, finished=True),  # its meta says finished: not a lane
                        self.job("j5", "", MYPID),  # no card: not a lane
                        self.job("j6", "XLI-6", MYPID, ended=time.time() - 300),  # ended: not a lane
                        self.job("j7", "XLI-1", OTHERPID))  # the same card again: one lane
        self.assertEqual(self.lanes(), 2)
        running, _died, _fin = ds.jobs_board(self.agent, False)
        self.assertEqual([r["id"] for r in running], ["j1", "j5"])  # jobs_board itself is unchanged


class LanesFromStatus(LocalBase):
    def test_status_running_on_cards(self):  # 5
        self.write_jobs()
        self.save_running("XLI-7", "XLI-8")
        self.assertEqual(self.lanes(), 2)

    def test_a_card_in_both_counts_once(self):  # 5
        self.write_jobs(self.job("j1", "XLI-7", MYPID))
        self.save_running("XLI-7", "XLI-8")
        self.assertEqual(self.lanes(), 2)

    def test_no_helpers_is_one_lane(self):  # 6, E1
        self.write_jobs()
        self.assertEqual(self.lanes(), 1)


def facts(agent, card, bg, la, result="pass"):
    """One card's build-green and live-after facts in the Job facts tab."""
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))  # noqa: E731
    return [{"key": f"{card} / build-green / {bg}", "step": "build-green", "result": result, "cards": card, "at": iso(bg),
             "agent": agent, "repo": "made-up/repo", "head": "a" * 40},
            {"key": f"{card} / live-after / {la}", "step": "live-after", "result": result, "cards": card, "at": iso(la),
             "agent": agent, "repo": "made-up/repo", "head": "a" * 40}]


class FactsClient:
    """Answers every Job facts read with all its rows (another agent's and fail rows too: est_tail must skip them)."""
    wb, key, cards_tab = WB, "ldgr_ag_test", "Time per card"

    def __init__(self, rows, fail=None):
        self.rows, self.fail, self.calls = rows, fail, []

    def tool(self, name, args, what, missing_ok=False, soft=False):
        self.calls.append((name, args))
        if self.fail is not None:
            raise self.fail
        if name in ("ledger_rows_filter", "ledger_export", "ledger_rows_get"):
            return {"rows": [dict(r) for r in self.rows]}
        return {}

    filter = ds.CiClient.filter


class Tail(Need):
    """7, 7b, 12: T is in session minutes, never the wall-clock gap."""
    WS = NOW - DAY  # every window opens here and lasts 2 h, so every card weighs the same

    def windows(self, cards):
        rows = []
        for c in cards:
            rows += facts("XPM", c, self.WS, self.WS + 2 * H)
        return rows

    def test_tail_is_the_weighted_median_of_in_window_session_minutes(self):  # 7
        self.need("est_tail")
        ws = self.WS
        inside = {"XLI-901": 5, "XLI-902": 10, "XLI-904": 25, "XLI-905": 30, "XLI-906": 35}
        spans = {c: [[float(m), ws + 10 * 60, ws + 10 * 60 + m * 60, ["plugin"]]] for c, m in inside.items()}
        # XLI-903: a 40-minute stretch half inside its window counts 20 (all of it: 25; none: 10)
        spans["XLI-903"] = [[40.0, ws - 20 * 60, ws + 20 * 60, ["plugin"]]]
        rows = self.windows(["XLI-901", "XLI-902", "XLI-903", "XLI-904", "XLI-905", "XLI-906"])
        rows += facts("EPM", "XLS-907", ws, ws + 2 * H)  # another agent's card: never read into T
        spans["XLS-907"] = [[500.0, ws + 5 * 60, ws + 115 * 60, ["server"]]]
        rows += facts("XPM", "XLI-902", ws - 3 * H, ws + 2 * H, result="fail")  # a fail row never opens a window
        spans["XLI-902"].append([90.0, ws - 2.5 * H, ws - 1 * H, ["plugin"]])
        t = ds.est_tail(FactsClient(rows), "XPM", spans, NOW, None)
        self.assertAlmostEqual(t, 20.0, places=6)
        self.assertNotEqual(t, 120.0)  # never the 2 h gap

    def test_under_min_cards_windows_is_no_tail(self):  # 7: 4 windows only
        self.need("est_tail")
        ws = self.WS
        cards = ["XLI-911", "XLI-912", "XLI-913", "XLI-914"]
        spans = {c: [[30.0, ws + 600, ws + 600 + 1800, ["plugin"]]] for c in cards}
        self.assertLess(len(cards), ds.EST_MIN_CARDS)
        self.assertEqual(ds.est_tail(FactsClient(self.windows(cards)), "XPM", spans, NOW, None), 0)
        figs = {"X-1": fig(120), "X-2": fig(60)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=2, tail=0)
        self.assertNotIn("landing as one batch", line)

    def test_no_in_window_minutes_cuts_nothing(self):  # 7b, E11
        self.need("est_tail")
        ws = self.WS
        cards = [f"XLI-92{i}" for i in range(6)]
        spans = {c: [[45.0, ws - 3 * H, ws - 3 * H + 45 * 60, ["plugin"]]] for c in cards}  # all end before build-green
        t = ds.est_tail(FactsClient(self.windows(cards)), "XPM", spans, NOW, None)
        self.assertEqual(t, 0)
        self.need_lanes_shape()
        figs = {"X-1": fig(300), "X-2": fig(240), "X-3": fig(180)}
        line = ds.est_total_line(rows_of(figs), figs, NOW, None, lanes=2, tail=t)
        self.assertIn("about 7.0 h left in 2 lanes", line)  # lanes 300 and 240 + 180: every lane time is the card's left
        self.assertIn("12.0 h of card work", line)
        self.assertNotIn("landing as one batch", line)
        self.assertIn(f"done around {ds.est_when(NOW + 420 * 60)}", line)

    def test_a_read_problem_is_no_tail(self):  # 12
        self.need("est_tail")
        ws = self.WS
        spans = {f"XLI-93{i}": [[30.0, ws + 600, ws + 2400, ["plugin"]]] for i in range(6)}
        self.assertEqual(ds.est_tail(FactsClient([], fail=ds.CiProblem("reading Job facts: made-up outage")), "XPM",
                                     spans, NOW, None), 0)
        self.assertEqual(ds.est_tail(None, "XPM", spans, NOW, None), 0)  # --local: no client


class Command(LocalBase):
    """6, 11, 12, 13: cmd_estimate end to end."""

    def setUp(self):
        super().setUp()
        saved = {k: getattr(ds, k) for k in ("est_lookback", "est_spans", "_own_agent")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds.est_lookback = lambda save=True: {}
        now = time.time()
        self.spans = {f"S-{i}": [[40.0, now - 2 * DAY - 2400, now - 2 * DAY, ["server"]]] for i in range(6)}
        ds.est_spans = lambda files: self.spans
        ds._own_agent = lambda inp: dict(self.agent)

    def est(self, *args):
        rc, out, err = self.run_cmd(ds.cmd_estimate, list(args))
        self.assertEqual(rc, 0, err)
        return out

    def totals(self, out):
        return [x for x in out.splitlines() if x.startswith("All ")]

    def test_two_live_helpers_is_two_lanes(self):  # 13, 11
        self.need("est_lanes")
        self.write_jobs(self.job("j1", "XLI-1", MYPID), self.job("j2", "XLI-2", OTHERPID))
        calls = []
        if callable(getattr(ds, "est_tail", None)):
            old = ds.est_tail
            self.addCleanup(setattr, ds, "est_tail", old)
            ds.est_tail = lambda client, *a, **k: calls.append(client) or (old(client, *a, **k) if client else 0)
        out = self.est("XLI-1", "XLI-2", "XLI-3", "--local")
        [total] = self.totals(out)
        self.assertRegex(total, r"^All 3 cards: about \S+ (h|min) left in 2 lanes \(")
        self.assertIn("of card work", total)
        self.assertNotIn("landing as one batch", total)  # --local: no account read, so no tail
        self.assertEqual([c for c in calls if c is not None], [])
        for c in ("XLI-1", "XLI-2", "XLI-3"):
            self.assertRegex(out, rf"(?m)^{c}: about ")

    def test_lanes_are_capped_at_the_cards_with_a_figure(self):  # 6, E2
        self.need("est_lanes")
        figs = {"XLI-1": fig(60), "XLI-2": fig(90), "XLI-3": dict(THIN)}
        old = ds.est_figure
        self.addCleanup(setattr, ds, "est_figure", old)
        ds.est_figure = lambda history, card, now=None, parts=None, since=None, done=None: dict(figs.get(card, THIN))
        self.write_jobs(*[self.job(f"j{i}", f"XLI-1{i}", MYPID if i % 2 else OTHERPID) for i in range(5)])
        [total] = self.totals(self.est("XLI-1", "XLI-2", "XLI-3", "--local"))
        self.assertIn("about 1.5 h left in 2 lanes", total)  # 5 helpers, 2 cards with a figure: 2 lanes
        self.assertIn("1 not enough data yet", total)
        self.write_jobs()
        [total] = self.totals(self.est("XLI-1", "XLI-2", "XLI-3", "--local"))
        self.assertIn("about 2.5 h left in 1 lane", total)

    def test_a_facts_read_failure_still_prints_every_line(self):  # 12
        self.need("est_lanes", "est_tail")

        class Down(FactsClient):
            def __init__(self, *a, **k):
                super().__init__([])

            def tool(self, name, args, what, missing_ok=False, soft=False):
                tab = str((args or {}).get("tab") or "")
                if tab in ("Job facts", "Process Tracking"):
                    raise ds.CiProblem("reading Job facts: made-up outage")
                return {"rows": []} if name.startswith("ledger_rows") else {}
        saved = (ds.CiClient, ds.tpc_is_on)
        self.addCleanup(lambda: (setattr(ds, "CiClient", saved[0]), setattr(ds, "tpc_is_on", saved[1])))
        ds.CiClient = Down
        ds.tpc_is_on = lambda folder: False  # time per card off here: no burn tab setup call
        self.write_jobs(self.job("j1", "XLI-1", MYPID))
        out = self.est("XLI-1", "XLI-2")
        for c in ("XLI-1", "XLI-2"):
            self.assertRegex(out, rf"(?m)^{c}: ")
        [total] = self.totals(out)
        self.assertRegex(total, r"left in 1 lane \(")
        self.assertNotIn("landing as one batch", total)


if __name__ == "__main__":
    unittest.main(verbosity=2)
