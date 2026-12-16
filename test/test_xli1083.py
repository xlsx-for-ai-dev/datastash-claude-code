#!/usr/bin/env python3
"""XLI-1083 (XLI-909 S3): the hourly wiring burn_hourly(agent, key, folder, now) -> R22 result dict
{"status": off|read_failed|done, "read_failures", "rows", "write", "notices", "sent"}; never raises or prints.
Plan v1 (sha256 3a318997), rulings R5, R9, R16, R22, R25, R35-R41 in ops/plans/xli-909-rulings.md.

Card lines: (1) the local sent list keeps each notice's JUDGED hour, never the send hour (R9); (2) R25/R37 a file the
reader cannot read is one counted read failure: status read_failed, no tab write and no inbox POST that run, never a
zero-spend done; (3) R16 the gate is dogfood_on("burn-notices"): off means no read and no call.
Rulings: R40 once per whole hour per agent (a "ran" marker after a done run: a second run that hour reads and sends
nothing, the next hour runs); R5 an inbox alert to the agent's own name, kind "alert", and an idle notice also to
"person" (each its own message: the server keeps one message per workbook and idempotency_key). A refused send leaves
no sent entry (it is tried again); a bad sent file reads as empty; entries older than 48 h are dropped.
Expected answers are worked by hand from burn_notices' rules (comp_burn_1.py: ceiling 25 USD with under 6 history
hours; idle = 3 hours each >= 0.50 USD and woken False) and opus-5-5 prices (4 / 20 USD per million in / out).
Planted files in the harness HOME only (a throwaway HOME); every network call is faked.
Run: python3 -I -m pytest -q test/test_xli1083.py"""
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import signal
import stat
import sys
import threading
import time
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME and datastash folder; no network)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
MISSING = "the plugin has no burn_hourly(agent, key, folder, now) (XLI-1083)"
AGENT = {"name": "pm one", "slug": "pm-one", "workbook_id": "11111111-2222-3333-4444-555555555555"}
KEY = "ldgr_ag_" + "k" * 40
FOLDER = "-home-pm-one"
TEXT = "PLANTED-TRANSCRIPT-WORDS"  # transcript text: never in a log, a POST or the sent list
U = {"input_tokens": 1000, "output_tokens": 1000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
MID = {"input_tokens": 100_000, "output_tokens": 20_000, "cache_read_input_tokens": 0,
       "cache_creation_input_tokens": 0}  # 0.40 + 0.40 = 0.80 USD: an idle-rule hour (>= 0.50), under the ceiling
BIG = {"input_tokens": 2_000_000, "output_tokens": 1_000_000, "cache_read_input_tokens": 0,
       "cache_creation_input_tokens": 0}  # 8 + 20 = 28 USD in one hour: the ceiling rule (no 6 h history)


def at(h, m=0, d=15):
    return datetime(2026, 12, d, h, m, tzinfo=timezone.utc)


def load():
    loader = importlib.machinery.SourceFileLoader("datastash_xli1083", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli1083", loader))
    loader.exec_module(mod)
    return mod


def msg(mid, ts, usage=U):
    return {"type": "assistant", "timestamp": ts, "requestId": "r-" + mid,
            "message": {"id": mid, "model": "claude-opus-5-5", "usage": dict(usage),
                        "content": [{"type": "text", "text": TEXT}]}}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def setUp(self):
        ds = self.ds
        os.makedirs(ds.STATE, exist_ok=True)
        self.dir = os.path.join(ds.CLAUDE_DIR, "projects", FOLDER)
        os.makedirs(self.dir, exist_ok=True)
        self.calls, self.refuse, self.reads, self.asked = [], set(), [], []
        self.tab_error, self.refuse_tab_create = False, False  # R48: the tab write refused (a tool error / a 403)
        self.saved = {n: getattr(ds, n) for n in ("api_json", "mcp_tool", "dogfood_on", "burn_files", "open")
                      if n in vars(ds)}
        self.addCleanup(self.restore)

        def api_json(method, path, key, body=None, timeout=40):
            self.calls.append((method, path, body))
            if path == ds.INBOX_PATH and isinstance(body, dict) and body.get("to") in self.refuse:
                raise ds.ApiError(403, {"error": "refused"})
            if self.refuse_tab_create and path == "/api/v1/agent/tabs":
                raise ds.ApiError(403, {"error": "refused"})
            return {"message_id": "1"}

        def mcp_tool(key, tool, args, timeout=60):
            self.calls.append(("MCP", tool, args))
            return self.tab_error, {}

        real_files = self.saved.get("burn_files")

        def burn_files(folder, now):
            self.reads.append(now)
            return real_files(folder, now) if real_files else []
        ds.api_json, ds.mcp_tool = api_json, mcp_tool
        if real_files:
            ds.burn_files = burn_files
        ds.dogfood_on = lambda name: self.asked.append(name) or name == "burn-notices"

    def restore(self):
        for n, v in self.saved.items():
            setattr(self.ds, n, v)
        if "open" not in self.saved and "open" in vars(self.ds):
            del self.ds.open
        for n in os.listdir(self.dir):
            p = os.path.join(self.dir, n)
            os.chmod(p, 0o600)
            os.unlink(p)
        for n in os.listdir(self.ds.STATE):
            if n.startswith(("burn-", "waits-pm-one", "jobs-pm-one")):
                os.unlink(os.path.join(self.ds.STATE, n))

    def plant(self, name, lines):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            for e in lines:
                f.write((e if isinstance(e, str) else json.dumps(e)) + "\n")
        os.utime(p, (at(18).timestamp(),) * 2)
        return p

    def plant_idle(self):
        """Hours 15, 16 and 17 each 0.80 USD, inside one finished idle wait 14:30-18:02 (burn_woken: woken False)."""
        with open(os.path.join(self.ds.STATE, "waits-pm-one.rows"), "w") as f:
            f.write(json.dumps({"key": "idle-0", "label": "idle", "start": at(14, 30).timestamp(),
                                "end": at(18, 2).timestamp(), "seconds": 12720, "dds": "on"}) + "\n")
        return [msg("i15", "2026-12-15T15:10:00Z", MID), msg("i16", "2026-12-15T16:10:00Z", MID)]

    def sent_path(self):
        return os.path.join(self.ds.STATE, "burn-sent-pm-one.json")

    def sent_text(self):
        try:
            with open(self.sent_path()) as f:
                return f.read()
        except OSError:
            return ""

    def hourly(self, now, agent=AGENT, **kw):
        fn = getattr(self.ds, "burn_hourly", None)
        self.assertTrue(callable(fn), MISSING)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            r = fn(agent, KEY, FOLDER, now, **kw)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""), "burn_hourly printed (R22)")
        self.assertIsInstance(r, dict, "R22: a result dict")
        # R47 adds "skipped"; R52 adds "no_identity" and "no_workbook"
        self.assertIn(r.get("status"), ("off", "read_failed", "done", "skipped", "no_identity", "no_workbook"), r)
        return r

    def inbox_posts(self):
        return [c[2] for c in self.calls if c[0] == "POST" and c[1] == self.ds.INBOX_PATH]

    def tab_calls(self):
        return [c for c in self.calls if not (c[0] == "POST" and c[1] == self.ds.INBOX_PATH)]


class Premises(Base):
    def test_p1_send_hour_stamp_does_not_quiet(self):
        """Why line 1: burn_notices quiets from the sent hour (R9); a sent entry stamped with the SEND hour (18:00) for a
        notice judged at 17:00 does not quiet the same judged hour; the judged hour does."""
        rows = [{"agent": "pm one", "hour": "2026-12-15T17:00:00Z", "est_usd": 30.0, "woken": True}]
        self.assertEqual(len(self.ds.burn_notices(rows, at(18, 40), [("pm one", "ceiling", "2026-12-15T18:00:00Z")])), 1)
        self.assertEqual(self.ds.burn_notices(rows, at(18, 40), [("pm one", "ceiling", "2026-12-15T17:00:00Z")]), [])


class JudgedHour(Base):
    def test_t1_two_runs_in_one_hour_send_one_alert(self):
        """Line 1 + R5: a planted 28 USD hour at 17:00; runs at 18:05 and 18:40 send exactly one inbox alert, to the
        agent's own name, kind alert, in its workbook; the sent list (STATE, mode 600) holds the judged hour 17:00, not
        18:00, and no transcript text is posted, logged or kept."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5))
        self.assertEqual(r.get("status"), "done", r)
        self.hourly(at(18, 40))
        posts = self.inbox_posts()
        self.assertEqual(len(posts), 1, f"one alert for one judged hour, got {len(posts)}")
        p = posts[0]
        self.assertEqual(p.get("kind"), "alert")
        self.assertEqual(p.get("to"), "pm one", "R5: the agent's own inbox")
        self.assertEqual(p.get("workbook_id"), AGENT["workbook_id"])
        self.assertEqual(p.get("idempotency_key"), "burn|pm-one|ceiling|2026-12-15T17:00:00Z")
        self.assertTrue(p.get("subject") and p.get("message"), "an alert has a subject and a message")
        self.assertNotIn(TEXT, json.dumps(posts))
        self.assertEqual(stat.S_IMODE(os.stat(self.sent_path()).st_mode), 0o600)
        text = self.sent_text()
        self.assertIn("2026-12-15T17:00:00Z", text)
        self.assertNotIn("2026-12-15T18:", text)
        self.assertNotIn(TEXT, text)
        try:
            with open(self.ds.log_path("pm-one")) as f:
                self.assertNotIn(TEXT, f.read(), "numbers only in the log")
        except OSError:
            pass

    def test_t1b_a_rerun_that_hour_keeps_a_sent_notice_quiet(self):
        """Line 1 where the ran marker does not stop the rerun: hour 17 is both a ceiling (28.80 USD) and the third
        idle hour; at 18:05 the person's idle copy is refused, so the run is tried again at 18:40. The ceiling alert,
        sent at 18:05 and kept under its judged hour 17:00, stays quiet then (stamped 18:00 it would go twice)."""
        self.plant("s1.jsonl", self.plant_idle() + [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.refuse = {"person"}
        self.hourly(at(18, 5))
        self.refuse = set()
        self.hourly(at(18, 40))
        rules = [p.get("idempotency_key", "").split("|")[2:3] for p in self.inbox_posts()]
        self.assertEqual(rules.count(["ceiling"]), 1, f"the ceiling alert went once, got {rules}")
        person = [p for p in self.inbox_posts() if p.get("to") == "person"]
        self.assertEqual(len(person), 2, "the refused idle copy to the person is tried again")
        self.assertNotIn("2026-12-15T18:", self.sent_text())


class Once(Base):
    def test_t7_once_per_whole_hour(self):
        """R40: after a done run at 18:05, a run at 18:40 reads no transcripts and makes no call; 19:05 runs again."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z")])
        self.assertEqual(self.hourly(at(18, 5)).get("status"), "done")
        n_reads, n_calls = len(self.reads), len(self.calls)
        self.assertEqual(n_reads, 1)
        self.assertTrue(self.tab_calls(), "a done run writes the tab")
        self.hourly(at(18, 40))
        self.assertEqual((len(self.reads), len(self.calls)), (n_reads, n_calls), "a second run in the same hour")
        self.assertEqual(self.hourly(at(19, 5)).get("status"), "done")
        self.assertEqual(len(self.reads), n_reads + 1, "the next whole hour runs")
        self.assertGreater(len(self.calls), n_calls)

    def test_t14_a_skipped_run_says_skipped_never_done(self):
        """R47 (R25: never a false zero): a run skipped under R40 (this whole hour already ran) returns status
        "skipped", not "done" with zero counts; no read, no call; the next whole hour is a real "done" again."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.assertEqual(self.hourly(at(18, 5)).get("status"), "done")
        n_reads, n_calls = len(self.reads), len(self.calls)
        r = self.hourly(at(18, 40))
        self.assertNotEqual(r.get("status"), "done", f"R47: a skipped run is never 'done' with zero counts: {r}")
        self.assertEqual(r.get("status"), "skipped", f"R47: status 'skipped', got {r}")
        self.assertEqual((len(self.reads), len(self.calls)), (n_reads, n_calls), "R47: a skipped run reads and sends nothing")
        self.assertEqual(self.hourly(at(19, 5)).get("status"), "done", "R47: the next whole hour runs")


class Recipients(Base):
    def test_t8_idle_also_to_the_person(self):
        """R5: an idle notice goes to the agent's own name and to "person", kind alert, each its own message (two
        idempotency keys: the server keeps one message per workbook and key)."""
        self.plant("s1.jsonl", self.plant_idle() + [msg("i17", "2026-12-15T17:10:00Z", MID)])
        self.hourly(at(18, 5))
        posts = self.inbox_posts()
        self.assertEqual(sorted(p.get("to") for p in posts), ["person", "pm one"], posts)
        self.assertEqual({p.get("kind") for p in posts}, {"alert"})
        self.assertEqual(len({p.get("idempotency_key") for p in posts}), 2, "one key per message")
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text())
        self.assertIn("idle", self.sent_text())

    def test_t13_the_persons_idle_copy_has_its_own_key(self):
        """R45: the person's idle copy has the agent copy's idempotency key + "|person"; both copies land (two POSTs,
        two distinct keys, one to the agent's name and one to "person"), so the server (one message per workbook and
        key) keeps both. A refused person copy is tried again under the same key."""
        self.plant("s1.jsonl", self.plant_idle() + [msg("i17", "2026-12-15T17:10:00Z", MID)])
        self.hourly(at(18, 5))
        posts = self.inbox_posts()
        mine = [p for p in posts if p.get("to") == "pm one"]
        person = [p for p in posts if p.get("to") == "person"]
        self.assertEqual((len(mine), len(person), len(posts)), (1, 1, 2), f"R45: both copies land: {posts}")
        key = "burn|pm-one|idle|2026-12-15T17:00:00Z"
        self.assertEqual(mine[0].get("idempotency_key"), key, "R45: the agent copy keeps the plain key")
        self.assertEqual(person[0].get("idempotency_key"), key + "|person", "R45: the person copy is key + '|person'")
        kept = {(p.get("workbook_id"), p.get("idempotency_key")) for p in posts}
        self.assertEqual(len(kept), 2, "R45: the server keeps one message per workbook and key: two keys, two messages")

    def test_t13b_a_refused_person_copy_retries_under_the_same_key(self):
        """R45: the retry of a refused person copy reuses key + "|person" (so a copy that did land is not doubled)."""
        self.plant("s1.jsonl", self.plant_idle() + [msg("i17", "2026-12-15T17:10:00Z", MID)])
        self.refuse = {"person"}
        self.hourly(at(18, 5))
        self.refuse = set()
        self.hourly(at(18, 40))
        keys = [p.get("idempotency_key") for p in self.inbox_posts() if p.get("to") == "person"]
        self.assertEqual(keys, ["burn|pm-one|idle|2026-12-15T17:00:00Z|person"] * 2, f"R45: same person key twice: {keys}")

    def test_t9_refused_send_leaves_no_sent_entry(self):
        """A refused inbox send keeps no sent entry and is tried again by the next run that hour."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.refuse = {"pm one"}
        self.hourly(at(18, 5))
        self.assertEqual(len(self.inbox_posts()), 1)
        self.assertNotIn("ceiling", self.sent_text())
        self.refuse = set()
        self.hourly(at(18, 40))
        self.assertEqual(len(self.inbox_posts()), 2, "tried again in the same hour")
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text())

    def test_t10_bad_sent_file_reads_as_empty(self):
        """A sent file that is not JSON, or not the shape, reads as empty: the alert goes and the file is rewritten."""
        for bad in ("not json{", json.dumps({"ran": 7, "sent": 5}), json.dumps([1, 2])):
            with self.subTest(bad=bad):
                self.calls.clear()
                self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
                with open(self.sent_path(), "w") as f:
                    f.write(bad)
                self.assertEqual(self.hourly(at(18, 5)).get("status"), "done")
                self.assertEqual(len(self.inbox_posts()), 1)
                with open(self.sent_path()) as f:
                    self.assertIsInstance(json.load(f), dict)
                os.unlink(self.sent_path())

    def test_t11_old_sent_entries_dropped(self):
        """Sent entries older than 48 h are dropped when the list is written."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        with open(self.sent_path(), "w") as f:
            json.dump({"ran": None, "sent": [["pm one", "spike", "2026-12-12T09:00:00Z"]]}, f)
        self.hourly(at(18, 5))
        self.assertNotIn("2026-12-12T09:00:00Z", self.sent_text())
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text())

    def test_t12_bad_agent_never_raises(self):
        """R22: a bad agent gives a result dict, no call and no print. Changed for the XLI-1083 delta (R51/R52, by
        XPM's ruling): a missing workbook no longer marks the hour ran: status "no_workbook" with alerts_skipped 1, and
        the next run that hour (workbook found) sends the held notice."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        for bad in (None, {}, {"name": "pm one"}, {"slug": "../x", "name": "x", "workbook_id": "w"}):
            with self.subTest(agent=bad):
                self.hourly(at(18, 5), agent=bad)
        self.assertEqual(self.inbox_posts(), [])
        r = self.hourly(at(18, 5), agent=dict(AGENT, workbook_id=None))
        self.assertEqual(r.get("status"), "no_workbook", f"R52: a missing workbook is 'no_workbook', never done {r}")
        self.assertEqual(r.get("alerts_skipped"), 1, f"R52/R53: one notice held {r}")
        self.assertEqual(self.inbox_posts(), [], "R51: no call without a workbook")
        r2 = self.hourly(at(18, 40))
        self.assertNotEqual(r2.get("status"), "skipped", f"R51: the missing workbook did not mark the hour ran {r2}")
        self.assertEqual(len(self.inbox_posts()), 1, "R51: the kept notice goes at the next try")
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text(), "R51: the kept notice is sent under its judged hour")


class ReadFailure(Base):
    def check_failed(self, r):
        self.assertEqual(r.get("read_failures"), 1, r)
        self.assertEqual(r.get("status"), "read_failed", "R37: a run with a read failure is never a zero-spend done")
        self.assertEqual(self.calls, [], "R37: no tab write and no inbox POST in a read_failed run")

    def test_t2_deep_line_is_one_counted_failure(self):
        """Line 2 (R25): a 28 USD file beside one with a line nested past the recursion limit."""
        self.plant("a.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.plant("b.jsonl", ["[" * 200000 + "]" * 200000])
        self.check_failed(self.hourly(at(18, 5)))

    def test_t3_unopenable_file_is_one_counted_failure(self):
        self.plant("a.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        bad = self.plant("c.jsonl", [msg("m2", "2026-12-15T17:20:00Z")])
        os.chmod(bad, 0)
        if os.access(bad, os.R_OK):
            self.skipTest("running as a user who can read mode 000 files")
        self.check_failed(self.hourly(at(18, 5)))

    def test_t4_disk_error_mid_read_is_one_counted_failure(self):
        self.plant("a.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        bad = self.plant("d.jsonl", [msg("m2", "2026-12-15T17:20:00Z")])
        real_open = open

        class Broken:
            def __iter__(self):
                raise OSError(5, "Input/output error")

            def close(self):
                pass

        self.ds.open = lambda p, *a, **k: Broken() if p == bad else real_open(p, *a, **k)
        self.check_failed(self.hourly(at(18, 5)))

    def test_t4b_failed_run_is_tried_again_that_hour(self):
        """R37 + R40: a read_failed run sets no ran marker: a run later that hour reads again."""
        self.plant("a.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        bad = self.plant("b.jsonl", ["[" * 200000 + "]" * 200000])
        self.hourly(at(18, 5))
        os.unlink(bad)
        self.assertEqual(self.hourly(at(18, 40)).get("status"), "done")
        self.assertEqual(len(self.inbox_posts()), 1)


class RefusedTab(Base):
    def check(self, r):
        self.assertNotEqual(r.get("status"), "read_failed", f"R48: not R37, the read worked: {r}")
        self.assertNotEqual(r.get("status"), "off", r)
        self.assertEqual(r.get("read_failures"), 0, r)
        self.assertEqual(r.get("write"), "refused", f"R48: the refusal is counted and shown in the result: {r}")
        posts = self.inbox_posts()
        self.assertEqual(len(posts), 1, f"R48: a refused tab write still sends the notice: {posts}")
        self.assertEqual((posts[0].get("kind"), posts[0].get("to")), ("alert", "pm one"), posts)
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text(), "R48: the sent notice is kept under its judged hour")

    def test_t15_a_tool_error_on_the_tab_write_still_alerts(self):
        """R48: burn_send answers "refused" (the rows write is a tool error): the 28 USD notice is still sent."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.tab_error = True
        self.check(self.hourly(at(18, 5)))

    def test_t15b_a_refused_tab_create_still_alerts(self):
        """R48: the tab create is refused (403, not 409): burn_send answers "refused"; the notice is still sent."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.refuse_tab_create = True
        self.check(self.hourly(at(18, 5)))


class Gate(Base):
    def test_t5_flag_off_reads_and_sends_nothing(self):
        """Line 3 (R16): dogfood_on("burn-notices") False: status "off", no read and no call at all."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.ds.dogfood_on = lambda name: False
        r = self.hourly(at(18, 5))
        self.assertEqual(r.get("status"), "off")
        self.assertEqual((self.calls, self.reads), ([], []))

    def test_t6_flag_asked_by_its_name(self):
        self.hourly(at(18, 5))
        self.assertEqual(self.asked, ["burn-notices"])


OUR_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
WB = "11111111-2222-3333-4444-555555555555"
SID = "5e5510a1-0000-4000-8000-000000000055"


def comp(**kw):
    """computer_agent's record shape (datastash:1658): name = the folder basename, a local record only."""
    return dict({"slug": "pm-one", "name": "x", "workbook_id": WB, "computer": "/home/pm/x"}, **kw)


class Delta(Base):
    """XLI-1083 delta (R50-R56): the computer folder path alerts folder_identity's agent id and tab label, never the
    folder basename; a missing identity or workbook keeps the hour's notices for the next try. folder_identity is faked."""

    def setUp(self):
        super().setUp()
        self.ident, self.ident_calls = (OUR_ID, "XPM"), []
        real = getattr(self.ds, "folder_identity")
        self.addCleanup(setattr, self.ds, "folder_identity", real)

        def fi(agent):
            self.ident_calls.append(agent)
            if isinstance(self.ident, Exception):
                raise self.ident
            return self.ident
        self.ds.folder_identity = fi

    def tabs_named(self):
        return {c[2].get("name") for c in self.calls if c[0] == "POST" and c[1] == "/api/v1/agent/tabs"} \
            | {c[2].get("tab") for c in self.calls if c[0] == "MCP"}

    def log_text(self):
        try:
            with open(self.ds.log_path("pm-one")) as f:
                return f.read()
        except OSError:
            return ""

    def test_d1_computer_path_alerts_its_id_and_tab_by_label(self):
        """R50: computer folder agent (basename "x"), identity (OUR_ID, "XPM"): one alert to OUR_ID; tab "Agent burn: XPM"."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5), agent=comp())
        self.assertEqual([p.get("to") for p in self.inbox_posts()], [OUR_ID], f"R50: to = folder_identity's agent_id {r}")
        self.assertEqual(self.tabs_named(), {"Agent burn: XPM"}, "R50: the tab is named by the label")
        self.assertEqual(r.get("status"), "done", f"R50: {r}")

    def test_d1b_rows_agent_column_is_the_label(self):
        """R56: on the computer path the rows' agent column is the label (as the tab), never the basename "x"."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.hourly(at(18, 5), agent=comp())
        rows = json.dumps([c[2] for c in self.calls if c[0] == "MCP"])
        self.assertIn('"XPM"', rows, "R56: the rows' agent column holds the label")
        self.assertNotIn('"x"', rows, "R56: never the folder basename in the rows")

    def test_d2_same_name_agent_elsewhere_never_gets_it(self):
        """R50: another box holds the bare name "x"; ours is "x · box-a" on the server: the alert goes to OUR_ID, never "x"."""
        self.ident = (OUR_ID, "x · box-a")
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.hourly(at(18, 5), agent=comp())
        tos = [p.get("to") for p in self.inbox_posts()]
        self.assertNotIn("x", tos, "R50: never the folder basename")
        self.assertEqual(tos, [OUR_ID], "R50: to = the agent id")
        self.assertEqual(self.tabs_named(), {"Agent burn: x · box-a"}, "R50: the tab is named by the label")

    def test_d3_no_identity_sends_nothing_counts_skipped_retries(self):
        """R50/R52/R53: folder_identity None: no POST, no tab named "x", status "no_identity" with alerts_skipped 1,
        the hour not ran; identity found at 18:40: exactly one alert to OUR_ID, sent list holds the judged hour 17:00."""
        self.ident = None
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5), agent=comp())
        self.assertEqual(self.inbox_posts(), [], "R50: send nothing without an identity")
        self.assertNotIn("Agent burn: x", self.tabs_named(), "R50: never the basename tab")
        self.assertEqual(r.get("status"), "no_identity", f"R52: status 'no_identity', never done {r}")
        self.assertEqual(r.get("alerts_skipped"), 1, f"R52/R53: one notice skipped {r}")
        self.ident = (OUR_ID, "XPM")
        r2 = self.hourly(at(18, 40), agent=comp())
        self.assertNotEqual(r2.get("status"), "skipped", f"R50: the hour was not marked ran {r2}")
        self.assertEqual([p.get("to") for p in self.inbox_posts()], [OUR_ID], "R50: tried again that hour")
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text(), "R50: the sent list holds the judged hour")

    def test_d3b_identity_lookup_raising_is_no_identity(self):
        """R22 + R50 + R52: folder_identity raising: no POST, a result dict, status "no_identity", never done."""
        self.ident = OSError("lookup failed")
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5), agent=comp())
        self.assertEqual(self.inbox_posts(), [], "R50: send nothing when the lookup raises")
        self.assertEqual(r.get("status"), "no_identity", f"R52: a raising lookup is 'no_identity' {r}")
        self.assertEqual(r.get("alerts_skipped"), 1, f"R52/R53: one notice skipped {r}")

    def test_d4_idle_copies_under_r50(self):
        """R45 under R50: an idle notice goes to OUR_ID (key burn|pm-one|idle|17:00) and to "person" (same key + |person)."""
        self.plant("s1.jsonl", self.plant_idle() + [msg("i17", "2026-12-15T17:10:00Z", MID)])
        self.hourly(at(18, 5), agent=comp())
        got = sorted((p.get("to"), p.get("idempotency_key")) for p in self.inbox_posts())
        k = "burn|pm-one|idle|2026-12-15T17:00:00Z"
        self.assertEqual(got, sorted([(OUR_ID, k), ("person", k + "|person")]), f"R50/R45: {got}")

    def test_d4b_idle_without_identity_sends_neither_copy(self):
        """R50 'send nothing' + R53: no identity means the person's idle copy is not sent either; the idle notice with
        its person copy counts as ONE skipped alert."""
        self.ident = None
        self.plant("s1.jsonl", self.plant_idle() + [msg("i17", "2026-12-15T17:10:00Z", MID)])
        r = self.hourly(at(18, 5), agent=comp())
        self.assertEqual(self.inbox_posts(), [], "R50: neither the agent copy nor the person copy")
        self.assertEqual(r.get("status"), "no_identity", f"R52 {r}")
        self.assertEqual(r.get("alerts_skipped"), 1, f"R53: an idle notice and its person copy count 1 {r}")

    def test_d4c_two_notices_count_two(self):
        """R53: hour 17 is both a ceiling and the third idle hour: two notices (the idle one with its person copy = 1)
        count alerts_skipped 2, not 3."""
        self.ident = None
        self.plant("s1.jsonl", self.plant_idle() + [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5), agent=comp())
        self.assertEqual(self.inbox_posts(), [], "R50: nothing sent without an identity")
        self.assertEqual(r.get("alerts_skipped"), 2, f"R53: counted per notice, not per message {r}")

    def test_d5_workbook_found_on_second_try_keeps_the_notice(self):
        """R51/R52: workbook_id None at 18:05 (computer_workbook not filled yet): no alert, status "no_workbook" with
        alerts_skipped 1, the hour not ran; the poll loop fills it, the 18:40 run sends exactly one alert to OUR_ID."""
        a = comp(workbook_id=None)
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        r = self.hourly(at(18, 5), agent=a)
        self.assertEqual(self.inbox_posts(), [], "R51: no call without a workbook")
        self.assertEqual(r.get("status"), "no_workbook", f"R52: 'no_workbook', never a done {r}")
        self.assertEqual(r.get("alerts_skipped"), 1, f"R52/R53: one notice held {r}")
        a["workbook_id"] = WB
        r2 = self.hourly(at(18, 40), agent=a)
        self.assertNotEqual(r2.get("status"), "skipped", f"R51: the hour was not marked ran {r2}")
        self.assertEqual([p.get("to") for p in self.inbox_posts()], [OUR_ID], "R51: one alert to the id")
        self.assertIn("2026-12-15T17:00:00Z", self.sent_text(), "R51: the sent list holds the judged hour")

    def test_d6_key_listener_path_unchanged(self):
        """R50 scope: _listen_loop's agent (no "computer", server name) alerts its name; folder_identity is never asked."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.hourly(at(18, 5))
        self.assertEqual([p.get("to") for p in self.inbox_posts()], ["pm one"], "R50: the key path keeps its name")
        self.assertEqual(self.ident_calls, [], "R50: no identity lookup on the key path")

    def test_d7_held_notice_is_dropped_when_its_hour_ends(self):
        """R54: a notice still held (no identity) when its hour ends is dropped: the next hour's run sends nothing late
        and keeps no 17:00 entry; each held check logs (the log grows at every check); no backlog."""
        self.ident = None
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.hourly(at(18, 5), agent=comp())
        first = len(self.log_text())
        self.hourly(at(18, 40), agent=comp())
        self.assertGreater(len(self.log_text()), first, "R54: the held count is logged on every check")
        self.ident = (OUR_ID, "XPM")
        r = self.hourly(at(19, 5), agent=comp())
        self.assertEqual(self.inbox_posts(), [], "R54: a notice held through its hour's end is never sent late")
        self.assertNotIn("2026-12-15T17:00:00Z", self.sent_text(), "R54: no backlog is kept")
        self.assertEqual(r.get("status"), "done", f"R54: the next hour runs on its own {r}")

    def test_d8_sid_goes_in_and_the_shared_record_stays_clean(self):
        """R55: burn_hourly takes the session id (sid=) and asks folder_identity with it on every run; the shared agent
        record never gets a "sid" key."""
        fn = getattr(self.ds, "burn_hourly", None)
        self.assertTrue(callable(fn), MISSING)
        self.assertIn("sid", inspect.signature(fn).parameters, "R55: burn_hourly takes the session id as sid")
        self.ident = None
        a = comp()
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        self.hourly(at(18, 5), agent=a, sid=SID)
        self.hourly(at(18, 40), agent=a, sid=SID)
        self.assertEqual([c.get("sid") for c in self.ident_calls], [SID, SID], "R55: folder_identity asked per run with the sid")
        self.assertNotIn("sid", a, "R55: the shared agent record is untouched")
        self.assertTrue(all(c is not a for c in self.ident_calls), "R55: folder_identity gets a copy, not the shared record")


REAL_SLEEP = time.sleep
REAL_EVENT = threading.Event
E_SLUG, E_WB = "folder-t1083", "22222222-3333-4444-8555-666666666683"
E_FOLDER = os.path.join(harness.ROOT, "t1083-folder")


class Parked(BaseException):
    """The fake first poll ends the listener (a BaseException: the loop's `except Exception` never swallows it)."""


class FastEvent(REAL_EVENT):
    """Event whose timed waits last at most 10 ms, so a thread's first-run delay and its hourly pause are short here."""
    def wait(self, timeout=None):
        return super().wait(None if timeout is None else min(timeout, 0.01))


class Entry(unittest.TestCase):
    """R44: the hourly burn thread starts from BOTH listener entry points (computer_listen and _listen_loop), through
    ONE shared helper, and one process never starts it twice. Observed only through burn_hourly (replaced by a recorder
    that notes the calling thread and the agent): no new function is named. A fresh copy of the script per test, so
    a per-process "already started" state of an earlier test never leaks in. Waits are cut to 10 ms; no network."""
    NAMES = ("_session_pid", "computer_agent", "main_root", "is_main_session", "main_marked", "computer_cred",
             "start_outbox_sender", "apply_page", "load_state", "_project_name", "_parent_alive", "log", "announce_ids",
             "wake_text", "_is_listener", "hook_input", "this_session", "hook_heartbeat", "_claude_chain")

    def setUp(self):
        self.m = m = load()
        os.makedirs(E_FOLDER, exist_ok=True)
        self.burns, self.polled, self.nest, self.wait_secs = [], 0, None, 5.0
        self.sid = str(uuid.uuid4())
        self.proc = [60083, "start-" + self.sid[:8]]
        for k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
            if k in os.environ:
                self.addCleanup(os.environ.__setitem__, k, os.environ.pop(k))
        real_kill = os.kill
        self.addCleanup(setattr, os, "kill", real_kill)
        os.kill = lambda pid, sig: real_kill(pid, sig) if sig == 0 else None  # never a real signal
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        self.addCleanup(setattr, threading, "Event", REAL_EVENT)
        self.addCleanup(setattr, time, "sleep", REAL_SLEEP)
        m.ensure_dirs()
        for n in os.listdir(m.STATE):
            if n.endswith(".listener.lock"):
                os.unlink(os.path.join(m.STATE, n))
        agent = {"slug": E_SLUG, "name": "t1083", "workbook_id": E_WB, "computer": {}}
        m._session_pid = os.getpid
        m._LISTEN_PARENT[:] = [os.getpid(), m._proc_start(os.getpid())]
        m.main_root, m.is_main_session, m.main_marked = (lambda p: None), (lambda me: False), (lambda sid: False)
        m.computer_cred = lambda: True
        m.computer_agent = lambda p: dict(agent)
        m.start_outbox_sender = m.start_status_refresher = m.start_map_refresher = lambda *a, **k: None
        m.start_files_receiver = m.start_waits_sender = m.start_dds_week = m.drop_spares = lambda *a, **k: None
        m.start_hello = m.start_beat = lambda *a, **k: None
        m._project_name = lambda c: "t1083"
        m.apply_page = lambda *a, **k: None
        m.load_state = lambda a: {"new": [], "announced": [], "cursor": None}
        m._parent_alive = lambda p: True
        m.log = lambda s, line: None
        m.announce_ids, m.wake_text = (lambda *a, **k: None), (lambda *a, **k: "")
        m.hook_input = lambda: {"session_id": self.sid, "cwd": E_FOLDER}
        m.this_session = lambda inp=None: {"sid": self.sid}
        m.hook_heartbeat = lambda *a, **k: None
        m._is_listener = lambda pid: True
        m._claude_chain = lambda: [list(self.proc)]
        m.pin_start(self.sid, list(self.proc), E_FOLDER)
        m.listener_switch_due = lambda sid: False  # the key listener's own pieces
        m.listener_self_update_tick = lambda s: None
        m.read_key = lambda s: KEY
        m.shares_from = lambda a: False
        m.dogfood_on = lambda name: True
        m._sleep = lambda sec, parent: REAL_SLEEP(0.01)
        m.fetch_page = self.poll

        def burn(*a, **k):
            self.burns.append((threading.current_thread(), a[0] if a else k.get("agent")))
            return {"status": "done", "read_failures": 0, "rows": 0, "write": "written", "notices": 0, "sent": 0}
        m.burn_hourly = burn
        threading.Event = FastEvent
        time.sleep = lambda s: REAL_SLEEP(min(s, 0.01))

    def wait_burn(self):
        end = time.time() + self.wait_secs
        while time.time() < end and not self.burns:
            REAL_SLEEP(0.01)

    def poll(self, *a, **k):
        """The listener's first poll: it stays open until the burn thread has run (or 5 s pass), then ends the
        listener. `self.nest` is the other entry point, started once while this listener is still running."""
        self.wait_burn()
        self.polled += 1
        if self.nest and self.polled == 1:
            nest, self.nest = self.nest, None
            nest()
        REAL_SLEEP(0.3)
        raise Parked()

    def computer(self, printer=None):
        try:
            return self.m.computer_listen({"session_id": self.sid, "cwd": E_FOLDER}, E_FOLDER, {"sid": self.sid},
                                          printer=printer)
        except Parked:
            return "polled"

    def loop(self, printer=None):
        agent = {"slug": E_SLUG, "name": "t1083", "workbook_id": E_WB}
        try:
            return self.m._listen_loop(agent, E_SLUG, self.sid, printer, project=E_FOLDER)
        except Parked:
            return "polled"

    def threads(self):
        return {id(t): t for t, _a in self.burns}

    def test_t16_computer_listen_starts_the_hourly_burn(self):
        """R44: the hook listener on the computer sign-in (computer_listen, this box's listener) starts the hourly burn
        thread for its folder agent: burn_hourly is called, from a thread, for that agent."""
        self.assertEqual(self.computer(), "polled")
        self.assertTrue(self.burns, "R44: computer_listen started no hourly burn thread (burn_hourly never called)")
        self.assertNotEqual(self.burns[0][0], threading.main_thread(), "R44: the hourly burn runs in its own thread")
        self.assertEqual((self.burns[0][1] or {}).get("slug"), E_SLUG, "R44: the burn is for the listener's agent")

    def test_t17_listen_loop_starts_the_hourly_burn(self):
        """R44: _listen_loop (the key listener) starts the hourly burn thread for its agent too."""
        self.assertEqual(self.loop(), "polled")
        self.assertTrue(self.burns, "R44: _listen_loop started no hourly burn thread (burn_hourly never called)")
        self.assertNotEqual(self.burns[0][0], threading.main_thread(), "R44: the hourly burn runs in its own thread")
        self.assertEqual((self.burns[0][1] or {}).get("slug"), E_SLUG, "R44: the burn is for the listener's agent")

    def test_t18_one_process_never_starts_it_twice_computer_then_loop(self):
        """R44: while the computer listener's burn thread runs, the other entry point started in the same process
        makes no second thread."""
        self.nest = self.loop
        self.computer()
        self.assertTrue(self.burns, "R44: no hourly burn thread started at all")
        self.assertEqual(len(self.threads()), 1, f"R44: one process, one hourly burn thread; got {len(self.threads())}")

    def test_t19_one_process_never_starts_it_twice_loop_then_computer(self):
        """R44: the same, the other way round."""
        self.nest = self.computer
        self.loop()
        self.assertTrue(self.burns, "R44: no hourly burn thread started at all")
        self.assertEqual(len(self.threads()), 1, f"R44: one process, one hourly burn thread; got {len(self.threads())}")

    def test_t20_a_watch_listener_starts_no_hourly_burn(self):
        """R16 (plan v1 behaviour 3): only a hook listener (printer None) runs the hourly burn; a watch (a printer) does not."""
        self.wait_secs = 1.0
        self.computer(printer=lambda line: None)
        self.assertEqual(self.burns, [], "R16: a watch listener started the hourly burn")


if __name__ == "__main__":
    unittest.main()
