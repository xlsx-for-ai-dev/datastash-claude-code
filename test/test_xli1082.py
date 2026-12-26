#!/usr/bin/env python3
"""XLI-1082 (XLI-909 slice S2a): hourly per-agent burn rows from this box's Claude Code transcripts (plan v1, sha a529e2b9,
rulings R14-R17 in ops/plans/xli-909-rulings.md).

burn_hour_rows(paths, agent, now) -> rows {key "hour|agent|family", hour, agent, model, input_tokens, cache_read_tokens,
cache_write_tokens, output_tokens, est_usd, tool_calls, woken}, one per (whole UTC hour, model family) of the 48 h before
now's hour (R17: the running hour left out). paths: the agent's main transcripts, then their subagents' (R3: all summed
under the one agent name). Each API message once (message.id), streaming repeats keep the largest value per usage field,
priced as ops/tools/agent-burn.py PRICES (USD per million: opus-5-5 4/20/0.20, sonnet-5-5 2/10/0.10; cache write 1.25 x
input for 5 min, 2 x for 1 h; fast 2 x). woken None (S2b decides it). Never raises, never prints.
burn_files(folder, now): the transcripts of <CLAUDE_DIR>/projects/<folder> (folder = the name _cc_project_folder gives)
touched in the 48 h, each session's main file then its subagents' (tpc_files).
burn_send(agent, key, rows, now): upsert the rows by "key" into "Agent burn: <agent name>" in the agent's own workbook
(R15), then one where-delete of hour < now's hour - 48 h.
XLI-1088 (S2a-2): agent {name, workbook_id} (R20); the tab is made first if missing, idempotent (R21); never raises, never
prints, answers "written" when all went, else another short word the caller can count, like write_setup_row (R22).
Expected answers are worked by hand from those prices. Planted throwaway transcripts in the harness HOME only.
Premise probes (P*) document tpc_read at the base (R14: S2a has its own reader) and pass there.
Run: python3 -I -m pytest -q test/test_xli1082.py"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME and folders; no network)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
NOW = datetime(2026, 12, 15, 18, 5, tzinfo=timezone.utc)
MISSING = "the plugin has no burn_hour_rows(paths, agent, now) (XLI-1082)"
U = {"input_tokens": 1000, "output_tokens": 2000, "cache_read_input_tokens": 100000,
     "cache_creation_input_tokens": 10000}
USD = 0.114  # (1000*4 + 2000*20 + 100000*0.20 + 10000*4*1.25) / 1e6
FIELDS = {"key", "hour", "agent", "model", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens",
          "est_usd", "tool_calls", "woken"}


def load():
    loader = importlib.machinery.SourceFileLoader("datastash_xli1082", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli1082", loader))
    loader.exec_module(mod)
    return mod


def msg(mid, ts, usage=None, model="claude-opus-5-5", tools=0):
    content = [{"type": "tool_use", "id": f"{mid}-t{i}", "name": "Read", "input": {"file_path": f"/x/{i}"}}
               for i in range(tools)]
    return {"type": "assistant", "timestamp": ts, "requestId": "r-" + mid,
            "message": {"id": mid, "model": model, "usage": dict(usage or U), "content": content}}


def plant(name, entries, folder=None):
    d = folder or os.path.join(harness.ROOT, "xli1082")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, "w") as f:
        for e in entries:
            f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")
    return p


class Premises(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def test_p1_tpc_read_has_no_hour(self):
        p = plant("p1.jsonl", [msg("m1", "2026-12-15T15:10:00Z"), msg("m2", "2026-12-15T16:10:00Z")])
        rd, off = self.ds.tpc_read(p, {})
        self.assertEqual(off, os.path.getsize(p))
        self.assertEqual({k[2] for k in rd.rows}, {"claude-opus-5-5"})
        self.assertTrue(all(len(k) == 3 for k in rd.rows), "rows keyed (card, activity, model): no hour")
        self.assertEqual(sum(r["tokens_out"] for r in rd.rows.values()), 4000, "two hours folded into one row set")

    def test_p2_tpc_read_keeps_first_streamed_usage(self):
        first = dict(U, output_tokens=5)
        p = plant("p2.jsonl", [msg("m1", "2026-12-15T15:10:00Z", first), msg("m1", "2026-12-15T15:10:02Z")])
        rd, _ = self.ds.tpc_read(p, {})
        self.assertEqual(sum(r["tokens_out"] for r in rd.rows.values()), 5, "a later, larger repeat is not taken")


class HourRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def call(self, paths, agent="A", now=NOW):
        self.assertTrue(hasattr(self.ds, "burn_hour_rows"), MISSING)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            got = self.ds.burn_hour_rows(paths, agent, now)
        self.assertEqual(out.getvalue() + err.getvalue(), "", "burn_hour_rows printed")
        self.assertIsInstance(got, list)
        return {r["key"]: r for r in got}

    def test_h1_priced_like_agent_burn(self):
        got = self.call([plant("h1.jsonl", [msg("m1", "2026-12-15T16:20:00Z", tools=2)])])
        self.assertEqual(list(got), ["2026-12-15T16:00:00Z|A|opus"])
        r = got["2026-12-15T16:00:00Z|A|opus"]
        self.assertEqual(set(r), FIELDS)
        self.assertEqual((r["hour"], r["agent"], r["model"]), ("2026-12-15T16:00:00Z", "A", "opus"))
        self.assertAlmostEqual(r["est_usd"], USD, places=4)
        self.assertEqual((r["input_tokens"], r["output_tokens"], r["cache_read_tokens"], r["cache_write_tokens"],
                          r["tool_calls"]), (1000, 2000, 100000, 10000, 2))

    def test_h2_one_row_per_hour(self):
        got = self.call([plant("h2.jsonl", [msg("m1", "2026-12-15T15:59:59Z"), msg("m2", "2026-12-15T16:00:00Z")])])
        self.assertEqual(sorted(got), ["2026-12-15T15:00:00Z|A|opus", "2026-12-15T16:00:00Z|A|opus"])
        self.assertAlmostEqual(got["2026-12-15T15:00:00Z|A|opus"]["est_usd"], USD, places=4)
        self.assertAlmostEqual(got["2026-12-15T16:00:00Z|A|opus"]["est_usd"], USD, places=4)

    def test_h3_main_and_subagents_summed_under_the_agent(self):
        main = plant("h3.jsonl", [msg("m1", "2026-12-15T16:10:00Z", tools=1)])
        sub = plant("agent-h3.jsonl", [msg("s1", "2026-12-15T16:20:00Z", tools=1)])
        got = self.call([main, sub], agent="XPM")
        self.assertEqual(list(got), ["2026-12-15T16:00:00Z|XPM|opus"])
        r = got["2026-12-15T16:00:00Z|XPM|opus"]
        self.assertAlmostEqual(r["est_usd"], 2 * USD, places=4)
        self.assertEqual((r["input_tokens"], r["output_tokens"], r["tool_calls"]), (2000, 4000, 2))

    def test_h4_a_message_seen_twice_counts_once(self):
        main = plant("h4.jsonl", [msg("m1", "2026-12-15T16:10:00Z", tools=1)])
        sub = plant("agent-h4.jsonl", [msg("m1", "2026-12-15T16:10:00Z", tools=1)])
        r = self.call([main, sub])["2026-12-15T16:00:00Z|A|opus"]
        self.assertAlmostEqual(r["est_usd"], USD, places=4)
        self.assertEqual((r["output_tokens"], r["tool_calls"]), (2000, 1))

    def test_h5_streaming_repeat_keeps_largest(self):
        got = self.call([plant("h5.jsonl", [msg("m1", "2026-12-15T16:10:00Z", dict(U, output_tokens=5), tools=1),
                                            msg("m1", "2026-12-15T16:10:02Z", tools=1)])])
        r = got["2026-12-15T16:00:00Z|A|opus"]
        self.assertEqual((r["output_tokens"], r["input_tokens"], r["tool_calls"]), (2000, 1000, 1))
        self.assertAlmostEqual(r["est_usd"], USD, places=4)

    def test_h6_one_hour_cache_write_and_fast(self):
        u = dict(U, cache_creation={"ephemeral_1h_input_tokens": 10000, "ephemeral_5m_input_tokens": 0}, speed="fast")
        got = self.call([plant("h6.jsonl", [msg("m1", "2026-12-15T16:10:00Z", u)])])
        # (4000 + 40000 + 20000 + 10000*4*2) / 1e6 = 0.144, fast x 2 = 0.288
        self.assertAlmostEqual(got["2026-12-15T16:00:00Z|A|opus"]["est_usd"], 0.288, places=4)

    def test_h6b_one_hour_write_not_fast(self):
        u = dict(U, cache_creation={"ephemeral_1h_input_tokens": 10000, "ephemeral_5m_input_tokens": 0})
        got = self.call([plant("h6b.jsonl", [msg("m1", "2026-12-15T16:10:00Z", u)])])
        self.assertAlmostEqual(got["2026-12-15T16:00:00Z|A|opus"]["est_usd"], 0.144, places=4)

    def test_h7_window_is_48_whole_hours_before_now(self):
        got = self.call([plant("h7.jsonl", [msg("old", "2026-12-13T17:59:59Z"), msg("in", "2026-12-13T18:00:00Z"),
                                            msg("last", "2026-12-15T17:59:59Z"), msg("run", "2026-12-15T18:00:00Z")])])
        self.assertEqual(sorted(got), ["2026-12-13T18:00:00Z|A|opus", "2026-12-15T17:00:00Z|A|opus"],
                         "older than 48 h and the running hour left out")

    def test_h8_model_family_and_woken_none(self):
        got = self.call([plant("h8.jsonl", [msg("m1", "2026-12-15T16:10:00Z", model="claude-sonnet-5-5"),
                                            msg("m2", "2026-12-15T16:20:00Z")])])
        self.assertEqual(sorted(got), ["2026-12-15T16:00:00Z|A|opus", "2026-12-15T16:00:00Z|A|sonnet"])
        # sonnet-5-5: (1000*2 + 2000*10 + 100000*0.10 + 10000*2*1.25) / 1e6 = 0.057
        self.assertAlmostEqual(got["2026-12-15T16:00:00Z|A|sonnet"]["est_usd"], 0.057, places=4)
        self.assertEqual(got["2026-12-15T16:00:00Z|A|sonnet"]["model"], "sonnet")
        self.assertTrue(all(r["woken"] is None for r in got.values()), "S2a: woken unknown (None)")

    def test_h9_bad_lines_and_files_skipped(self):
        p = plant("h9.jsonl", ["not json", json.dumps({"type": "assistant", "timestamp": "nope"}),
                               json.dumps({"type": "assistant", "message": None}),
                               json.dumps({"type": "assistant", "timestamp": "2026-12-15T16:11:00Z",
                                           "message": {"id": "u1", "model": "claude-opus-5-5", "usage": "bad"}}),
                               json.dumps(dict(msg("b1", "garbage"))), "[1, 2]",
                               json.dumps(msg("m1", "2026-12-15T16:10:00Z"))])
        got = self.call([p, os.path.join(harness.ROOT, "xli1082", "missing.jsonl"), None, 7])
        self.assertEqual(list(got), ["2026-12-15T16:00:00Z|A|opus"])
        self.assertAlmostEqual(got["2026-12-15T16:00:00Z|A|opus"]["est_usd"], USD, places=4)
        self.assertEqual(self.call(None), {})
        self.assertEqual(self.call([]), {})

    def test_h10_unknown_model_zero_usd_row_kept(self):
        got = self.call([plant("h10.jsonl", [msg("m1", "2026-12-15T16:10:00Z", model="claude-mystery-9")])])
        self.assertEqual(len(got), 1, "an unknown model's row is kept")
        r = next(iter(got.values()))
        self.assertEqual(r["est_usd"], 0)
        self.assertEqual((r["input_tokens"], r["output_tokens"]), (1000, 2000))

    def test_h11_first_file_wins_for_an_id_seen_twice(self):
        # R23: a resumed session copies the old history; its copy of m1 (here later and larger) is not counted again.
        old = plant("h11-old.jsonl", [msg("m1", "2026-12-15T15:10:00Z", tools=1)])
        new = plant("h11-new.jsonl", [msg("m1", "2026-12-15T16:10:00Z", dict(U, output_tokens=9000), tools=2),
                                      msg("m2", "2026-12-15T16:20:00Z")])
        got = self.call([old, new])
        self.assertEqual(sorted(got), ["2026-12-15T15:00:00Z|A|opus", "2026-12-15T16:00:00Z|A|opus"])
        r = got["2026-12-15T15:00:00Z|A|opus"]
        self.assertEqual((r["output_tokens"], r["tool_calls"]), (2000, 1), "m1 from the first file only")
        self.assertAlmostEqual(r["est_usd"], USD, places=4)
        r = got["2026-12-15T16:00:00Z|A|opus"]
        self.assertEqual((r["output_tokens"], r["tool_calls"]), (2000, 0), "the copy of m1 not added to m2's hour")
        self.assertAlmostEqual(r["est_usd"], USD, places=4)

    def test_h12_non_list_content_line_skipped_not_the_whole_read(self):
        # R24: a line whose message.content is a number or true is skipped; the other rows still come out.
        num, true = msg("n7", "2026-12-15T16:05:00Z"), msg("t1", "2026-12-15T16:30:00Z")
        num["message"]["content"], true["message"]["content"] = 7, True
        got = self.call([plant("h12.jsonl", [num, msg("m1", "2026-12-15T16:10:00Z", tools=1), true])])
        self.assertEqual(list(got), ["2026-12-15T16:00:00Z|A|opus"],
                         "R24: a content 7 / true line must not wipe the good message's row")
        r = got["2026-12-15T16:00:00Z|A|opus"]
        # m1 only: (1000*4 + 2000*20 + 100000*0.20 + 10000*4*1.25) / 1e6 = (4000 + 40000 + 20000 + 50000) / 1e6 = 0.114
        self.assertEqual((r["input_tokens"], r["output_tokens"], r["cache_read_tokens"], r["cache_write_tokens"],
                          r["tool_calls"]), (1000, 2000, 100000, 10000, 1), "R24: the bad lines add nothing")
        self.assertAlmostEqual(r["est_usd"], 0.114, places=4, msg="R24: m1's price only")


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def files(self, folder, now):
        self.assertTrue(hasattr(self.ds, "burn_files"), "the plugin has no burn_files(folder, now) (XLI-1082)")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            got = self.ds.burn_files(folder, now)
        self.assertEqual(out.getvalue() + err.getvalue(), "", "burn_files printed")
        return got

    def test_f1_touched_sessions_and_their_subagents(self):
        now = datetime.now(timezone.utc)
        name = "-home-u-proj-f1"
        d = os.path.join(self.ds.CLAUDE_DIR, "projects", name)
        sid, old = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
        main = plant(sid + ".jsonl", [msg("m1", "2026-12-15T16:10:00Z")], d)
        sub = plant("agent-a1.jsonl", [msg("s1", "2026-12-15T16:10:00Z")], os.path.join(d, sid, "subagents"))
        stale = plant(old + ".jsonl", [msg("m2", "2026-12-15T16:10:00Z")], d)
        plant("notes.txt", ["x"], d)
        t = (now - timedelta(hours=1)).timestamp()
        os.utime(main, (t, t))
        os.utime(sub, (t, t))
        t = (now - timedelta(hours=49)).timestamp()
        os.utime(stale, (t, t))
        got = self.files(name, now)
        self.assertEqual(sorted(got), sorted([os.path.realpath(main), os.path.realpath(sub)]))
        self.assertLess(got.index(os.path.realpath(main)), got.index(os.path.realpath(sub)), "main file first")

    def test_f2_empty_or_missing_folder(self):
        name = "-home-u-proj-f2"
        os.makedirs(os.path.join(self.ds.CLAUDE_DIR, "projects", name), exist_ok=True)
        self.assertEqual(self.files(name, NOW), [])
        self.assertEqual(self.files("-home-u-no-such-folder", NOW), [])
        self.assertEqual(self.files(None, NOW), [])


SEND_MISSING = "the plugin has no burn_send(agent, key, rows, now) (XLI-1088)"
TABS_PATH = "/api/v1/agent/tabs"
AGENT = {"name": "XPM", "workbook_id": "wb-1"}
SEND_ROWS = [{"key": "2026-12-15T16:00:00Z|XPM|opus", "hour": "2026-12-15T16:00:00Z", "agent": "XPM", "model": "opus",
              "input_tokens": 1, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 2,
              "est_usd": 0.1, "tool_calls": 0, "woken": None},
             {"key": "2026-12-15T17:00:00Z|XPM|opus", "hour": "2026-12-15T17:00:00Z", "agent": "XPM", "model": "opus",
              "input_tokens": 3, "cache_read_tokens": 0, "cache_write_tokens": 0, "output_tokens": 4,
              "est_usd": 0.2, "tool_calls": 1, "woken": None}]


class Send(unittest.TestCase):
    """Only mcp_tool and api_json are faked. A tab is made as the other parts make one (POST /api/v1/agent/tabs, 409 =
    already there); the fake keeps the tabs it made, so a second make of the same tab answers 409."""

    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def setUp(self):
        self.calls, self.tabs, self.made, self.refuse = [], set(), [], {}

        def fake_tool(key, name, args, timeout=60, **kw):
            self.calls.append((name, json.loads(json.dumps(args))))
            how = self.refuse.get(name)
            if how == "raise":
                raise self.ds.ApiError(403, {"error": "forbidden"})
            if how == "is_err":
                return True, {"error": "refused", "message": "no"}
            return False, {}

        def fake_api(method, path, key, body=None, timeout=40):
            self.calls.append(("api " + method + " " + path, body))
            if path.split("?")[0] == TABS_PATH and method == "GET":
                return {"tabs": [{"workbook_id": w, "name": n} for w, n in sorted(self.tabs)]}
            if path == TABS_PATH and method == "POST":
                if self.refuse.get("tab"):
                    raise self.ds.ApiError(403, {"error": "forbidden"})
                t = ((body or {}).get("workbook_id"), (body or {}).get("name"))
                if t in self.tabs:
                    raise self.ds.ApiError(409, {"error": "exists"})
                self.tabs.add(t)
                self.made.append(t)
            return {}
        for n, f in (("mcp_tool", fake_tool), ("api_json", fake_api)):
            self.addCleanup(setattr, self.ds, n, getattr(self.ds, n))
            setattr(self.ds, n, f)

    def send(self, agent, rows=SEND_ROWS):
        self.assertTrue(hasattr(self.ds, "burn_send"), SEND_MISSING)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                got = self.ds.burn_send(agent, "k", rows, NOW)
            except Exception as e:  # noqa: BLE001
                self.fail(f"R22: burn_send raised {type(e).__name__} ({e})")
        self.assertEqual(out.getvalue() + err.getvalue(), "", "R22: burn_send printed")
        return got

    def assertRefusalCounted(self, got, what):
        self.assertIsInstance(got, str, f"R22: {what}: the result is a short word the caller can count, got {got!r}")
        self.assertTrue(got, f"R22: {what}: an empty result")
        self.assertNotEqual(got, "written", f"R22: {what}: answered \"written\", so the refusal cannot be counted")

    def test_s1_upsert_by_key_then_one_prune(self):
        got = self.send(dict(AGENT))
        self.assertEqual(got, "written", "R22: all calls went, so the result is \"written\"")
        names = [c[0] for c in self.calls]
        ups = [a for n, a in self.calls if n == "ledger_rows_upsert"]
        dels = [a for n, a in self.calls if n == "ledger_rows_delete"]
        self.assertEqual(self.made, [("wb-1", "Agent burn: XPM")], "R21: the missing tab is made in the agent's own")
        self.assertTrue(ups, "R20: no upsert")
        for a in ups:
            self.assertEqual((a.get("workbook_id"), a.get("tab"), a.get("key")), ("wb-1", "Agent burn: XPM", "key"),
                             "R20: upsert by key into the agent's own tab")
        self.assertEqual([r for a in ups for r in a.get("rows") or []], SEND_ROWS, "R20: the rows as given")
        self.assertEqual(dels, [{"workbook_id": "wb-1", "tab": "Agent burn: XPM",
                                 "where": {"lt": ["hour", "2026-12-13T18:00:00Z"]}}],
                         "R20: one where-delete of hour < now-48 h")
        make = names.index("api POST " + TABS_PATH)
        first_up = names.index("ledger_rows_upsert")
        self.assertLess(make, first_up, "R21: the tab is made before the first write")
        last_up = max(i for i, n in enumerate(names) if n == "ledger_rows_upsert")
        self.assertGreater(names.index("ledger_rows_delete"), last_up, "R20: prune after upsert")

    def test_s2_tab_made_when_missing_and_once(self):
        first = self.send(dict(AGENT))
        n_first = len([n for n, _a in self.calls if n == "ledger_rows_upsert"])
        second = self.send(dict(AGENT))
        self.assertEqual(self.made, [("wb-1", "Agent burn: XPM")],
                         "R21: made when missing, and a second run makes no second tab")
        self.assertEqual((first, second), ("written", "written"), "R21: a tab already there is no refusal (409)")
        self.assertGreater(len([n for n, _a in self.calls if n == "ledger_rows_upsert"]), n_first,
                           "R21: the second run still writes its rows")

    def test_s3_refused_upsert_counted(self):
        for how in ("is_err", "raise"):
            self.calls, self.refuse = [], {"ledger_rows_upsert": how}
            self.assertRefusalCounted(self.send(dict(AGENT)), f"refused upsert ({how})")
            self.assertIn("ledger_rows_upsert", [c[0] for c in self.calls], "R22: the upsert was not tried")

    def test_s4_refused_tab_create_counted(self):
        self.refuse = {"tab": True}
        self.assertRefusalCounted(self.send(dict(AGENT)), "refused tab create")
        self.assertIn("api POST " + TABS_PATH, [c[0] for c in self.calls], "R21: the tab make was not tried")

    def test_s5_refused_prune_counted(self):
        for how in ("is_err", "raise"):
            self.calls, self.refuse = [], {"ledger_rows_delete": how}
            self.assertRefusalCounted(self.send(dict(AGENT)), f"refused prune ({how})")
            self.assertIn("ledger_rows_delete", [c[0] for c in self.calls], "R22: the prune was not tried")

    def test_s6_bad_agent_no_call(self):
        for agent in ({"name": "XPM"}, {"name": "XPM", "workbook_id": None}, None, "XPM", ["XPM", "wb-1"]):
            self.calls = []
            self.assertRefusalCounted(self.send(agent), f"bad agent {agent!r}")
            self.assertEqual(self.calls, [], f"R20: a bad agent {agent!r} makes no call")

    def test_s7_xli1391_no_rows_no_tab(self):
        """XLI-1391: with no rows burn_send makes no tab, no upsert and no delete, and answers "no_rows"."""
        for rows in ([], ()):
            self.calls, self.made = [], []
            self.assertEqual(self.send(dict(AGENT), rows), "no_rows", "XLI-1391: no rows, no work")
            self.assertEqual(self.calls, [], "XLI-1391: no rows makes no call (no tab POST)")
            self.assertEqual(self.made, [], "XLI-1391: no rows makes no tab")

    def test_s8_xli1391_one_row_makes_tab_and_writes_it(self):
        """XLI-1391: with one row burn_send makes the tab and writes that row."""
        got = self.send(dict(AGENT), SEND_ROWS[:1])
        self.assertEqual(got, "written")
        self.assertEqual(self.made, [("wb-1", "Agent burn: XPM")], "XLI-1391: the tab is made for the first row")
        ups = [a for n, a in self.calls if n == "ledger_rows_upsert"]
        self.assertEqual([r for a in ups for r in a.get("rows") or []], SEND_ROWS[:1], "XLI-1391: the row is written")


if __name__ == "__main__":
    unittest.main()
