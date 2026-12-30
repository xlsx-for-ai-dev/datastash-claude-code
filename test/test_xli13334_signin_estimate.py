#!/usr/bin/env python3
"""Offline tests for XLI-1442 (EPM's XLS-13334): `datastash estimate` and time per card on a computer sign-in.
Plan: ~/x/ops/plans/XLI-1442-plan.md (sha256 0de3f14b...), sections a, d, e, h. On computer_fixture.on_computer: the
folder agent on the computer's one sign-in, no key of its own (the keyed agent's key reads None).
- The account is opened on the sign-in: Time per card is read and the card's Estimates row written (d1, d2).
- Lanes: three live helpers give the longest lane, not one lane (a).
- `estimate report` has a week line from the account's Estimates rows (d2).
- Time per card: the hook starts the run for the folder agent and the run sends on the sign-in (d3).
- From a repo subfolder the session's folder is used: same lanes, the label in the Job facts read (e).
- A folder left off: nothing read or sent (e).
- CARD=box / CARD=site are taken; a saved kind's pool is its own kind's cards when 5 exist (d6).
- "usually within N.Nx either way" from 5 done Estimates rows, not from 4 (d5).
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every name and value is made up.
Run: python3 -I test/test_xli13334_signin_estimate.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds, WB  # noqa: E402

AID = "22222222-aaaa-bbbb-cccc-000000013334"
LABEL = "Planner"
EST_TAB = "Estimates"
DAY = 86400.0
ME, MYPID = "box-13334", 51001


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


def answer(obj):
    text = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(obj)}]}})
    return 200, "application/json", text


def done_rows(n, est=60, act=120):
    now = time.time()
    return [{"card": f"XP-{i}", "estimate_minutes": est, "rests_on": 9, "estimated_at": iso(now - 3 * DAY),
             "actual_minutes": act, "done_at": iso(now - DAY - 61 * i)} for i in range(1, n + 1)]


class SignIn(Base):
    def setUp(self):
        super().setUp()
        from computer_fixture import on_computer  # here: computer_fixture imports test_status
        self.agent = on_computer(self, name="web-app", wb=WB, drop_keyed="web-app")
        ds.computer_workbook = lambda call, timeout=30: WB  # put back by the fixture
        ds.write_private(ds._folder_identity_path(self.agent["slug"]),
                         json.dumps({"sid": "sess1", "agent_id": AID, "label": LABEL}))
        now = time.time()
        self.spans = {f"XC-{i}": [[60.0, now - 2 * DAY - 3600, now - 2 * DAY, ["server"]]] for i in range(1, 7)}
        self.est_rows, self.reads, self.upserts = [], [], []
        ds.write_private(ds.EST_TABS_PATH, json.dumps({WB: {"tab": EST_TAB, "at": int(now)}}))
        live = {MYPID: f"s{MYPID}"}
        for name, fn in (("est_lookback", lambda save=True: {}), ("est_spans", lambda files: self.spans),
                         ("_alive", lambda pid: pid in live), ("_proc_start", lambda pid: live.get(pid)),
                         ("_jobs_proc", lambda: (MYPID, live[MYPID])), ("_device_name", lambda: ME),
                         ("est_figure", ds.est_figure), ("tpc_run", ds.tpc_run)):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
            setattr(ds, name, fn)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.folder)
        ds.http = self.fake

    def fake(self, method, path, key=None, body=None, form=None, timeout=40, **kw):
        self.calls.append((method, path, key, body))
        if method == "GET" and path.startswith(ds.EST_PATH):
            return 200, "application/json", json.dumps({"estimates_on_cards": False})
        if method == "POST" and path == ds.MCP_PATH:
            name, a = body["params"]["name"], body["params"]["arguments"]
            self.reads.append((name, a.get("tab"), json.dumps(a.get("where")), key))
            if name == "ledger_rows_filter":
                return answer({"rows": [dict(r) for r in self.est_rows] if a.get("tab") == EST_TAB else []})
            if name == "ledger_rows_get":
                return answer({"rows": [dict(r) for r in self.est_rows if r["card"] in (a.get("keys") or [])]})
            if name == "ledger_rows_upsert":
                self.upserts.append((a.get("tab"), a.get("rows"), key))
                return answer({"row_results": [{"index": i, "outcome": "inserted"} for i, _ in enumerate(a["rows"])]})
            return answer({})
        return 200, "application/json", json.dumps({"ok": True})

    def est(self, *args):
        rc, out, err = self.run_cmd(ds.cmd_estimate, list(args))
        self.assertEqual(rc, 0, err + out)
        return out

    def on_signin(self):
        return [r for r in self.reads if isinstance(r[3], ds.ComputerCall)]

    def helpers(self, *cards):
        st, now = {"jobs": {}}, time.time()
        for i, c in enumerate(cards):
            st["jobs"][f"j{i}"] = {"id": f"j{i}", "kind": "subagent", "what": f"build {c}", "card": c, "computer": ME,
                                   "session": "s", "started": now - 600, "last_seen": now - 60, "last_step": "",
                                   "outcome": "running", "pid": MYPID, "pstart": f"s{MYPID}"}
        ds.ensure_dirs()
        ds.write_private(ds._jobs_path(self.agent["slug"]), json.dumps(st))
        ds.write_private(ds._jobs_paths_path(self.agent["slug"]), json.dumps({}))

    def figures(self, **mins):
        ds.est_figure = lambda history, card, *a, **k: {"minutes": mins.get(card.replace("-", "_")), "low": None,
                                                        "high": None, "rests_on": 9, "so_far": 0.0, "finished": 9,
                                                        "like": 9, "rough": False}

    def test_account_read_and_row_written(self):
        out = self.est("XC-100")
        self.assertRegex(out, r"(?m)^XC-100: about 1\.0 h")
        reads = self.on_signin()
        self.assertTrue(any(r[0] == "ledger_rows_filter" and r[1] == ds.TPC_CARDS for r in reads), "Time per card read")
        self.assertTrue(all(ds.kept_folder(r[3]) == self.folder for r in reads))
        rows = [r for tab, rs, key in self.upserts if tab == EST_TAB and isinstance(key, ds.ComputerCall) for r in rs]
        self.assertEqual([(r["card"], r.get("estimate_minutes")) for r in rows], [("XC-100", 60)])

    def test_three_lanes_give_the_longest_lane(self):
        self.helpers("XC-201", "XC-202", "XC-203")
        self.figures(XC_201=126, XC_202=132, XC_203=144)
        out = self.est("XC-201", "XC-202", "XC-203")
        self.assertIn("All 3 cards: about 2.4 h left in 3 lanes", out)
        self.assertIn("6.7 h of card work", out)

    def test_report_has_a_week_line(self):
        self.est_rows = done_rows(5, est=60, act=90)
        out = self.est("report")
        self.assertRegex(out, r"(?m)^  \d{4}-W\d{2}: \d cards?, estimated ")
        self.assertNotIn("not enough data yet", out)

    def test_time_per_card_run_sends(self):
        ds._tpc_update(lambda s: s["projects"].__setitem__(self.folder, {"on": True, "at": int(time.time())}))
        tp = self.transcript("sess1")
        open(tp, "a").close()
        ds.hook_input = lambda: {"session_id": "sess1", "transcript_path": tp, "hook_event_name": "SessionEnd",
                                 "cwd": self.folder}
        rc, _out, err = self.run_cmd(ds.cmd_time_per_card, ["hook"])
        self.assertEqual(rc, 0, err)
        runs = [a for a in self.spawned if a[2:4] == ["time-per-card", "run"]]
        self.assertEqual(len(runs), 1, "the hook starts one run for the folder agent")
        self.assertEqual(runs[0][4:6], [self.agent["slug"], "sess1"])
        sent = []
        ds.tpc_run = lambda sid, tp, ended, key, wb, now=None: sent.append((key, wb)) or \
            {"burn": 2, "cards": 1, "folded": [], "fold_problem": None}
        self.assertEqual(ds._tpc_bg(runs[0][4:8]), 0)
        self.assertEqual(len(sent), 1, open(ds.log_path(self.agent["slug"])).read())
        self.assertIsInstance(sent[0][0], ds.ComputerCall)
        self.assertEqual((ds.kept_folder(sent[0][0]), sent[0][1]), (self.folder, WB))
        self.assertIn("time per card: sent 2 Burn", open(ds.log_path(self.agent["slug"])).read())

    def test_subfolder_uses_the_sessions_folder(self):
        sub = os.path.join(self.folder, "src", "deep")
        os.makedirs(sub)
        os.chdir(sub)
        self.helpers("XC-301", "XC-302")
        self.figures(XC_301=60, XC_302=90)
        out = self.est("XC-301", "XC-302")
        self.assertIn("left in 2 lanes", out)
        reads = self.on_signin()
        self.assertTrue(reads and all(ds.kept_folder(r[3]) == self.folder for r in reads))
        facts = [r for r in reads if r[1] == ds.STEPCMD_TAB]
        self.assertTrue(facts and all(json.dumps(["agent", LABEL]) in r[2] for r in facts), facts)

    def test_left_off_folder_sends_nothing(self):
        ds.record_left_off([self.folder])  # the person's "leave it off": the fixture's keep goes, the folder is off
        self.assertTrue(ds.is_off(self.folder))
        out = self.est("XC-100")
        self.assertRegex(out, r"(?m)^XC-100: about 1\.0 h")
        self.assertEqual([c for c in self.calls if isinstance(c[2], ds.ComputerCall)], [])
        self.assertEqual(self.upserts, [])

    def test_same_kind_pool(self):
        now = time.time()
        self.spans = {f"XC-{i}": [[36.0 if i <= 6 else 90.0, now - 2 * DAY - 3600, now - 2 * DAY, ["server"]]]
                      for i in range(1, 13)}
        ds.write_private(ds.EST_PARTS_PATH, json.dumps({f"XC-{i}": "box" if i <= 6 else "server" for i in range(1, 13)}))
        self.assertIn("box", ds.EST_PARTS)
        self.assertIn("site", ds.EST_PARTS)
        self.assertRegex(self.est("XC-100=box", "--local"), r"(?m)^XC-100: about 36 min")
        self.assertRegex(self.est("XC-101=server", "--local"), r"(?m)^XC-101: about 1\.5 h")
        self.assertRegex(self.est("XC-102=site", "--local"), r"(?m)^XC-102: ")

    def test_past_error_line_at_five_rows_not_four(self):
        self.est_rows = done_rows(5)
        self.assertRegex(self.est("XC-100"), r"(?m)^XC-100: about 1\.0 h.*usually within 2\.0x either way")
        self.est_rows = done_rows(4)
        out = self.est("XC-100")
        self.assertRegex(out, r"(?m)^XC-100: about 1\.0 h")
        self.assertNotIn("usually within", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
