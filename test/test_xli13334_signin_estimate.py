#!/usr/bin/env python3
"""Offline tests for XLS-13334 (plan v1 a, d, e, h): `datastash estimate` on a computer sign-in (a folder agent, no key
of its own) opens the account, as a keyed agent does.
- The account's Time per card is read and the card's Estimates row is written, on the computer's sign-in.
- Lanes: 3 live helpers give the longest lane ("left in 3 lanes"), not 1.
- `estimate report` has a week line from the Estimates tab.
- Time per card: the hook starts the run for the folder agent; the run sends on the sign-in (FolderCall).
- From a repo subfolder: the session's folder is used, so lanes and the label do not change.
- The "datastash main" folder: nothing read or sent.
- CARD=box and CARD=site are accepted; a saved kind's pool is the same-kind cards once 5 exist.
- Past error: "usually within N.Nx either way" from 5 done Estimates rows, not from 4.
On computer_fixture.on_computer. No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py. Every
name and value is made up. Run: python3 -m pytest test/test_xli13334_signin_estimate.py"""
import json
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, WB  # noqa: E402

DAY = 86400.0
AID = "11111111-aaaa-bbbb-cccc-000000013334"
LABEL = "box-13334"
EST = "Estimates"
ME = "box-dev-13334"
MYPID, OTHERPID = 43001, 43002


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))


class Client:
    """The fake datastash door: each tab answers all its rows to every read; every call and its key are kept."""

    def __init__(self, case, key, workbook):
        self.case, self.key, self.wb, self.cards_tab, self.calls = case, key, workbook, "Time per card", case.calls_on

    def tool(self, name, args, what, missing_ok=False, soft=False):
        self.calls.append((name, dict(args or {})))
        if name in ("ledger_rows_filter", "ledger_export", "ledger_rows_get", "ledger_rows_since"):
            return {"rows": [dict(r) for r in self.case.tabs.get(str((args or {}).get("tab") or ""), [])]}
        return {}

    filter = ds.CiClient.filter
    get = ds.CiClient.get


class SignIn(Base):
    def setUp(self):
        super().setUp()
        from computer_fixture import on_computer  # here: computer_fixture imports test_status
        self.agent = on_computer(self, name="web-app", wb=WB, drop_keyed="web-app")
        names = ("computer_workbook", "CiClient", "est_lookback", "_alive", "_proc_start", "_jobs_proc", "_device_name",
                 "tpc_run")
        saved = {k: getattr(ds, k) for k in names}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds.computer_workbook = lambda call, timeout=30: WB
        ds.est_lookback = lambda save=True: {}
        self.keys, self.calls_on, self.now = [], [], time.time()
        ds.CiClient = lambda key, wb, deadline: self.keys.append((key, wb)) or Client(self, key, wb)
        live = {MYPID: f"s{MYPID}", OTHERPID: f"s{OTHERPID}"}
        ds._alive, ds._proc_start = (lambda pid: pid in live), (lambda pid: live.get(pid))
        ds._jobs_proc, ds._device_name = (lambda: (MYPID, live[MYPID])), (lambda: ME)
        ds.ensure_dirs()  # the folder identity datastash gave this session, and the estimates tab burn setup named
        ds.write_private(ds._folder_identity_path(self.agent["slug"]),
                         json.dumps({"sid": "sess1", "agent_id": AID, "label": LABEL}))
        ds.write_private(ds.EST_TABS_PATH, json.dumps({WB.lower(): {"tab": EST, "at": int(self.now)}}))
        tz = os.environ.get("DATASTASH_TZ")
        os.environ["DATASTASH_TZ"] = "UTC"
        self.addCleanup(lambda: os.environ.pop("DATASTASH_TZ") if tz is None else os.environ.update(DATASTASH_TZ=tz))
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.folder)
        cards = {f"XLS-{100 + i}": 120 for i in range(6)}
        self.tabs = {EST: [], "Job facts": [], "Process Tracking": [], ds._tpc_card_tab(WB): self.tpc(cards)}

    def tpc(self, cards):
        return [{"card": c, "minutes": m, "first_seen": iso(self.now - 4 * DAY), "last_seen": iso(self.now - 3 * DAY)}
                for c, m in cards.items()]

    def est(self, *args):
        rc, out, err = self.run_cmd(ds.cmd_estimate, list(args))
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(rc, 0, f"XLS-13334: `datastash estimate {' '.join(args)}` exits 0 (out {out!r}, err {err!r})")
        return out

    def opened(self):
        self.assertTrue(self.keys, "XLS-13334: a sign-in agent's estimate opens the account")
        key, wb = self.keys[-1]
        self.assertIsInstance(key, ds.ComputerCall, "XLS-13334: on the computer's sign-in, never an agent key")
        self.assertEqual(str(wb).lower(), WB.lower())
        return key

    def three_helpers(self):
        st = {"jobs": {}}
        for i, (card, pid) in enumerate((("XLS-1", MYPID), ("XLS-2", OTHERPID), ("XLS-3", MYPID))):
            st["jobs"][f"j{i}"] = {"id": f"j{i}", "kind": "subagent", "what": f"build {card}", "card": card,
                                   "computer": ME, "session": "s", "started": self.now - 600, "last_seen": self.now - 60,
                                   "last_step": "", "outcome": "running", "pid": pid, "pstart": f"s{pid}"}
        ds.write_private(ds._jobs_path(self.agent["slug"]), json.dumps(st))
        ds.write_private(ds._jobs_paths_path(self.agent["slug"]), json.dumps({}))

    def done_rows(self, n):
        return [{"card": f"XLS-{200 + i}", "estimate_minutes": 60, "actual_minutes": 120, "rests_on": 9,
                 "estimated_at": iso(self.now - 6 * DAY), "done_at": iso(self.now - 5 * DAY + i * 61)} for i in range(n)]


class Account(SignIn):
    def test_account_read_and_row_written(self):
        out = self.est("XLS-1")
        self.opened()
        self.assertTrue(any(n == "ledger_rows_filter" and a.get("tab") == ds._tpc_card_tab(WB) for n, a in self.calls_on),
                        "XLS-13334: the account's Time per card is read")
        self.assertRegex(out, r"(?m)^XLS-1: about 2\.0 h")
        ups = [a for n, a in self.calls_on if n == "ledger_rows_upsert" and a.get("tab") == EST]
        self.assertTrue(ups, "XLS-13334: the card's Estimates row is written")
        self.assertEqual([(r["card"], r.get("estimate_minutes")) for r in ups[0]["rows"]], [("XLS-1", 120)])

    def test_lanes_three_gives_the_longest_lane(self):
        self.three_helpers()
        out = self.est("XLS-1", "XLS-2", "XLS-3")
        self.opened()
        [total] = [x for x in out.splitlines() if x.startswith("All ")]
        self.assertIn("All 3 cards: about 2.0 h left in 3 lanes", total)
        self.assertIn("6.0 h of card work", total)

    def test_report_has_a_week_line(self):
        self.tabs[EST] = self.done_rows(1)
        out = self.est("report")
        self.opened()
        self.assertRegex(out, r"(?m)^  \d{4}-W\d{2}: 1 card, estimated 1\.0 h, actual 2\.0 h")
        self.assertNotIn("not enough data yet", out)

    def test_subfolder_keeps_the_lanes_and_the_label(self):
        self.three_helpers()
        sub = os.path.join(self.folder, "src", "deep")
        os.makedirs(sub)
        os.chdir(sub)
        out = self.est("XLS-1", "XLS-2", "XLS-3")
        key = self.opened()
        self.assertEqual(key.headers.get(ds.FOLDER_HEADER), ds.folder_header_value(self.folder),
                         "XLS-13334: the session's folder, not the cwd")
        self.assertIn("left in 3 lanes", out)
        facts = [a for n, a in self.calls_on if n == "ledger_rows_filter" and a.get("tab") == ds.STEPCMD_TAB]
        self.assertTrue(facts and all(LABEL in json.dumps(a["where"]) for a in facts),
                        "XLS-13334: Job facts are read for the folder agent's label")

    def test_main_folder_sends_nothing(self):
        self.est("XLS-1")
        self.opened()  # its own folder: the folder agent opens the account
        self.keys.clear()
        self.calls_on.clear()
        main = os.path.realpath(ds.MAIN_DIR)
        os.makedirs(main, exist_ok=True)
        self.session_in(main)
        os.chdir(main)
        out = self.est("XLS-1")
        self.assertRegex(out, r"(?m)^XLS-1: ")
        self.assertEqual(self.keys, [], "XLS-13334: the datastash main folder opens nothing")
        self.assertEqual(self.calls_on, [])

    def test_same_kind_pool(self):
        self.assertIn("box", ds.EST_PARTS)
        self.assertIn("site", ds.EST_PARTS)
        box = {f"XLS-{300 + i}": 30 for i in range(5)}
        self.tabs[ds._tpc_card_tab(WB)] += self.tpc(box)
        ds.write_private(ds.EST_PARTS_PATH, json.dumps({c: "box" for c in box}))
        out = self.est("XLS-9=box", "XLS-10=site")
        self.opened()
        self.assertRegex(out, r"(?m)^XLS-9: about 30 min \(.*from 5 of your cards\)")
        self.assertRegex(out, r"(?m)^XLS-10: about ")  # site is accepted; under 5 site cards: today's fallbacks

    def test_past_error_line_at_five_rows_not_four(self):
        self.tabs[EST] = self.done_rows(4)
        out = self.est("XLS-1")
        self.opened()
        self.assertRegex(out, r"(?m)^XLS-1: about ")
        self.assertNotIn("usually within", out)
        self.tabs[EST] = self.done_rows(5)
        out = self.est("XLS-1")
        line = [x for x in out.splitlines() if x.startswith("XLS-1: ")]
        self.assertTrue(line and re.search(r"usually within 2\.0x either way", line[0]),
                        f"XLS-13334: the past-error line from 5 done rows ({out!r})")


class TimePerCard(SignIn):
    def test_time_per_card_run_sends(self):
        tp = os.path.join(harness.tmpdir(self, prefix="tp-", dir=harness.ROOT), "t.jsonl")
        with open(tp, "w") as f:
            f.write("{}\n")
        ds._tpc_update(lambda s: s["projects"].__setitem__(self.folder, {"on": True, "at": int(self.now)}))
        ds.hook_input = lambda: {"session_id": "sess1", "transcript_path": tp, "cwd": self.folder,
                                 "hook_event_name": "SubagentStop"}
        self.assertEqual(ds._tpc_hook(), 0)
        runs = [a for a in self.spawned if "time-per-card" in a and "run" in a]
        self.assertTrue(runs, "XLS-13334: the hook starts the time per card run for the folder agent")
        argv = runs[-1][runs[-1].index("run") + 1:]
        self.assertEqual(argv[0], self.agent["slug"])
        sent = []
        ds.tpc_run = lambda sid, t, ended, key, wb, now=None: sent.append((key, wb)) or \
            {"burn": 1, "cards": 1, "folded": [], "fold_problem": None}
        self.assertEqual(ds._tpc_bg(argv), 0)
        self.assertTrue(sent, "XLS-13334: the detached run sends for the folder agent")
        self.assertIsInstance(sent[0][0], ds.ComputerCall)
        self.assertEqual(str(sent[0][1]).lower(), WB.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
