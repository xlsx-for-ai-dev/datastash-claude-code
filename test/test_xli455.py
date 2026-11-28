#!/usr/bin/env python3
"""Offline tests for XLI-455 (plugin 1.0.51).
Estimates:
- A done card (its actual, or marked done) never counts toward a list's remaining total or its done-around time.
- A finished card with no estimate reads "done in 13.5 h", never "not enough data yet; done in ...".
- A card's actual is the larger of the account's Time per card minutes and this computer's look-back, and a session
  that worked on one card only gives it its time before the card was claimed (within EST_STAGE_GAP_HOURS).
- A card unlike any kind in the history: the same id prefix when enough and narrower, else the line says "rough".
The connector duplicate removal (1.0.50 review M1, M2):
- Only what Claude Code treats as a duplicate: never an entry with user:pass@, a ?query, a trailing-dot host, or a
  command plus a url and no type (stdio in Claude Code), nor one with no type.
- An entry that may have its own working sign-in is removed only once the plugin's own connector is confirmed working
  (probe: real header and one request accepted); else it is kept, with why, and no remove command is offered.
- Each removal leaves a lasting record doctor shows: what, when, the backup (a byte copy) and the re-add command.
No network, no Claude Code run; a throwaway HOME, enforced by test/harness.py.
Run: python3 -I test/test_xli455.py"""
import json
import os
import stat
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli454 as t454  # noqa: E402
from test_xli454 import ds, SERVER, OK_PROBE  # noqa: E402

NOW = 1_800_000_000.0
DAY = 86400.0
H = 3600.0


def stage(minutes, days_ago):
    end = NOW - days_ago * DAY
    return {"minutes": float(minutes), "start": end - minutes * 60, "end": end}


def card(*stages):
    return {"stages": list(stages)}


class Total(unittest.TestCase):
    def test_a_done_card_is_not_in_the_total_or_the_done_around_time(self):
        figs = {"B-2": {"minutes": 66, "so_far": 0.0}, "B-3": {"minutes": 66, "so_far": 0.0}}
        rows = [("B-1", None, 0, 810.0), ("B-2", 66, 242, None), ("B-3", 66, 242, None)]
        line = ds.est_total_line(rows, figs, NOW)
        self.assertIn("about 2.2 h left (1 done)", line)  # 66 + 66 min, never 13.5 h + 2.2 h = 15.7 h
        self.assertIn(ds.est_when(NOW + 132 * 60), line)
        marked = ds.est_total_line([("B-1", 60, 5, None), ("B-2", 66, 242, None)],
                                   {"B-1": {"minutes": 60, "so_far": 0.0}, "B-2": {"minutes": 66, "so_far": 0.0}},
                                   NOW, done={"B-1": NOW})
        self.assertIn("about 1.1 h left (1 done)", marked)  # marked done, no actual yet: not left either

    def test_all_done_and_done_plus_thin(self):
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, 30.0)], {}, NOW), "All 2 cards: done")
        self.assertEqual(ds.est_total_line([("B-1", None, 0, 810.0), ("B-2", None, 0, None)], {"B-2": {}}, NOW),
                         "All 2 cards: not enough data yet (1 done)")


class DoneLine(unittest.TestCase):
    def test_a_finished_card_says_only_its_time(self):
        self.assertEqual(ds.est_line("XLS-11616", None, 0, 810.0), "XLS-11616: done in 13.5 h")
        self.assertEqual(ds.est_comment_body(None, 0, 810.0), ds.EST_COMMENT_TITLE + "\n\nDone in 13.5 h")
        self.assertEqual(ds.est_line("X-1", 60, 5, 90.0), "X-1: about 1.0 h (from 5 of your cards); done in 1.5 h (+30 min)")


class UnderCount(unittest.TestCase):
    def setUp(self):
        old = ds._est_folder_on
        ds._est_folder_on = lambda cwds: True
        self.addCleanup(setattr, ds, "_est_folder_on", old)

    def test_time_before_the_claim_in_a_one_card_session_is_the_cards(self):
        t = NOW - DAY
        files = {"/s1.jsonl": {"cwds": ["/w"], "parts": [], "cards": {"no card": [120.0, t - 2 * H, t - 0.5 * H],
                                                                      "X-1": [300.0, t, t + 5 * H]}},
                 "/s2.jsonl": {"cwds": ["/w"], "parts": [], "cards": {"no card": [90.0, t, t + H], "X-1": [10.0, t, t],
                                                                      "X-2": [10.0, t, t]}},  # two cards: not guessed
                 "/s3.jsonl": {"cwds": ["/w"], "parts": [], "cards": {"no card": [500.0, t - 9 * H, t - 8 * H],
                                                                      "X-3": [30.0, t, t]}}}  # long before: not its
        sp = ds.est_spans(files)
        self.assertEqual(sorted(x[0] for x in sp["X-1"]), [10.0, 120.0, 300.0])
        self.assertEqual([x[0] for x in sp["X-3"]], [30.0])
        self.assertNotIn("no card", sp)

    def test_the_actual_is_the_larger_of_the_account_and_the_look_back(self):
        c = t454_client()
        hist = {"X-1": card(stage(900, 0.5), stage(300, 0.2))}  # the look-back: 20 h
        [(_c, _m, _n, actual)] = ds.est_record(c, "Estimates", hist, ["X-1"], now=NOW, done={"X-1": NOW},
                                               actuals={"X-1": 810})
        self.assertEqual(actual, 1200.0)
        self.assertEqual(c.rows["X-1"]["actual_minutes"], 1200)

    def test_a_kept_actual_grows_once_more_time_is_found_never_shrinks(self):
        c = t454_client({"X-1": {"done_at": ds._tpc_iso(NOW - DAY), "actual_minutes": 810}})
        hist = {"X-1": card(stage(1200, 1))}
        [(_c, _m, _n, actual)] = ds.est_record(c, "Estimates", hist, ["X-1"], now=NOW, done={"X-1": NOW - DAY})
        self.assertEqual((actual, c.rows["X-1"]["actual_minutes"]), (1200.0, 1200))
        n = len(c.writes())
        [(_c, _m, _n, actual)] = ds.est_record(c, "Estimates", {"X-1": card(stage(100, 1))}, ["X-1"], now=NOW,
                                               done={"X-1": NOW - DAY})
        self.assertEqual(actual, 1200.0)
        self.assertEqual(len(c.writes()), n)  # nothing written when the look-back has less


class Kind(unittest.TestCase):
    def test_the_same_prefix_when_enough_else_rough(self):
        hist = {f"A-{i}": card(stage(60, 1)) for i in range(6)}
        hist.update({f"XLS-{i}": card(stage(600, 1)) for i in range(5)})
        f = ds.est_figure(hist, "XLS-99", now=NOW)
        self.assertEqual((f["minutes"], f["rests_on"], f["rough"]), (600, 5, False))
        self.assertNotIn("rough", ds.est_line("XLS-99", None, 0, None, f))
        g = ds.est_figure(hist, "B-1", now=NOW)  # no card of its kind: the generic figure, said to be rough
        self.assertTrue(g["rough"])
        self.assertRegex(ds.est_line("B-1", None, 0, None, g), r"^B-1: about \S+ h \(rough; .*from 11 of your cards\)$")
        only = {f"XLS-{i}": card(stage(60, 1)) for i in range(6)}  # every card one prefix: not narrower, rough
        self.assertTrue(ds.est_figure(only, "XLS-99", now=NOW)["rough"])


def t454_client(rows=None):
    class C:
        wb, key, cards_tab = "wb", "k", "Time per card"

        def __init__(self):
            self.rows, self.calls = rows or {}, []

        def tool(self, name, args, what, missing_ok=False, soft=False):
            self.calls.append((name, args))
            if name == "ledger_rows_get":
                return {"rows": [dict(self.rows[k], card=k) for k in args["keys"] if k in self.rows]}
            for r in args["rows"]:
                self.rows.setdefault(r["card"], {}).update({k: v for k, v in r.items() if k != "card"})
            return {}

        def writes(self):
            return [a for n, a in self.calls if n == "ledger_rows_upsert"]
    return C()


class Match(t454.Base):
    def test_only_what_claude_code_treats_as_a_duplicate(self):
        u = "https://getdatastash.com/mcp"
        user = {"exact": SERVER, "frag": {"type": "http", "url": u + "#x"}, "sse": {"type": "sse", "url": u + "/"},
                "port": {"type": "http", "url": "https://GETDATASTASH.com:443/mcp"},
                "userpass": {"type": "http", "url": "https://user:pw@getdatastash.com/mcp"},
                "user": {"type": "http", "url": "https://evil@getdatastash.com/mcp"},
                "query": {"type": "http", "url": u + "?x=1"}, "emptyq": {"type": "http", "url": u + "?"},
                "dot": {"type": "http", "url": "https://getdatastash.com./mcp"},
                "stdio": {"command": "datastash", "url": u}, "notype": {"url": u},
                "slashes": {"type": "http", "url": u + "//"}, "other": {"type": "http", "url": "https://getdatastash.com/mcp2"}}
        self.user_config(user=user)
        got = sorted(d["name"] for d in ds.duplicate_connectors(self.project))
        self.assertEqual(got, ["exact", "frag", "port", "sse"])


class Confirm(t454.Base):
    def test_kept_when_the_plugins_connector_is_not_confirmed_working(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        runs = []

        def probe():
            runs.append(1)
            return {"helper": "placeholder", "status": None, "secs": 1.0, "why": ""}
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=probe)
        self.assertEqual(removed, [])
        self.assertIn("not confirmed working", left[0]["why"])
        self.assertEqual(len(ds.duplicate_connectors(self.project)), 1)
        line = ds.duplicate_ai_line(removed, left)
        self.assertNotIn("claude mcp remove", line)
        self.assertIn("Don't remove it yourself", line)
        for p in t454.PERSON_STEP:
            self.assertNotIn(p, line)
        self.assertEqual(runs, [1])

    def test_refused_request_keeps_it_and_one_probe_serves_every_entry(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER}, local={"ds2": SERVER})
        runs = []

        def probe():
            runs.append(1)
            return {"helper": "real", "status": 401, "secs": 0.3, "why": ""}
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=probe)
        self.assertEqual((removed, len(left), len(runs)), ([], 2, 1))
        self.assertIn("did not accept its request (401)", left[0]["why"])

    def test_an_entry_with_its_own_needs_auth_mark_is_removed_without_a_probe(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        os.makedirs(os.path.dirname(t454.CACHE), exist_ok=True)
        with open(t454.CACHE, "w") as f:
            json.dump({"datastash": {"timestamp": 1}}, f)

        def boom():
            raise AssertionError("probe run for an entry whose own sign-in is not working")
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=boom)
        self.assertEqual([d["name"] for d in removed], ["datastash"])

    def test_doctor_runs_one_probe_for_the_check_and_its_lines(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        runs = []

        def probe():
            runs.append(1)
            return OK_PROBE
        got = ds.doctor_probe_lines(signed=True, project=self.project, probe=probe)
        self.assertEqual(len(runs), 1)
        self.assertEqual([k for k, _t in got][:2], ["problem", "fixed"])
        self.assertEqual(got[-1][0], "ok")


class Record(t454.Base):
    def test_a_removal_leaves_a_lasting_record_doctor_shows(self):
        self.fake_claude()
        self.user_config(user={"datastash": dict(SERVER, oauth={"clientId": "abc", "clientSecret": "s3"})},
                         local={"ds2": SERVER})
        with open(ds.CLAUDE_USER_CONFIG, "rb") as f:
            before = f.read()
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=lambda: OK_PROBE)
        self.assertEqual((len(removed), left), (2, []))
        with open(ds.DUP_REMOVED_PATH) as f:
            recs = json.load(f)["removed"]
        self.assertEqual([r["name"] for r in recs], ["datastash", "ds2"])
        r = recs[0]
        with open(r["backup"], "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(stat.S_IMODE(os.stat(r["backup"]).st_mode), 0o600)
        self.assertTrue(r["readd"].startswith("claude mcp add-json datastash "))
        self.assertTrue(r["readd"].endswith(" -s user"))
        self.assertIn('"clientId": "abc"', r["readd"])
        self.assertNotIn("s3", r["readd"])  # never a secret in the re-add command
        self.assertIn('"url": "https://getdatastash.com/mcp"', r["readd"])
        self.assertTrue(recs[1]["readd"].startswith("cd "))  # local scope: run in the project folder
        self.assertTrue(recs[1]["readd"].endswith(" -s local"))
        notes = ds.dup_removed_lines()
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0][0], "note")
        for x in ("removed the hand-added MCP server \"datastash\"", "UTC", "backup: " + ds._tilde(r["backup"]), "to add it back: claude mcp add-json"):
            self.assertIn(x, notes[0][1])
        with open(ds.log_path("status")) as f:
            self.assertIn("connector: removed hand-added MCP server \"datastash\"", f.read())
        lines = ds.doctor_probe_lines(signed=True, project=self.project, probe=lambda: OK_PROBE)
        self.assertTrue([t for k, t in lines if k == "note" and "to add it back" in t])

    def test_no_backup_no_removal(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        self.patch("_dup_backup", lambda: None)
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=lambda: OK_PROBE)
        self.assertEqual(removed, [])
        self.assertIn("could not make a backup", left[0]["why"])
        self.assertEqual(len(ds.duplicate_connectors(self.project)), 1)


if __name__ == "__main__":
    unittest.main()
