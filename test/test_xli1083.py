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
import io
import json
import os
import stat
import sys
import unittest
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
        self.saved = {n: getattr(ds, n) for n in ("api_json", "mcp_tool", "dogfood_on", "burn_files", "open")
                      if n in vars(ds)}
        self.addCleanup(self.restore)

        def api_json(method, path, key, body=None, timeout=40):
            self.calls.append((method, path, body))
            if path == ds.INBOX_PATH and isinstance(body, dict) and body.get("to") in self.refuse:
                raise ds.ApiError(403, {"error": "refused"})
            return {"message_id": "1"}

        def mcp_tool(key, tool, args, timeout=60):
            self.calls.append(("MCP", tool, args))
            return False, {}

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

    def hourly(self, now, agent=AGENT):
        fn = getattr(self.ds, "burn_hourly", None)
        self.assertTrue(callable(fn), MISSING)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            r = fn(agent, KEY, FOLDER, now)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""), "burn_hourly printed (R22)")
        self.assertIsInstance(r, dict, "R22: a result dict")
        self.assertIn(r.get("status"), ("off", "read_failed", "done"), r)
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
        """R22: a bad agent gives a result dict, no call and no print."""
        self.plant("s1.jsonl", [msg("m1", "2026-12-15T17:10:00Z", BIG)])
        for bad in (None, {}, {"name": "pm one"}, {"slug": "../x", "name": "x", "workbook_id": "w"}):
            with self.subTest(agent=bad):
                self.hourly(at(18, 5), agent=bad)
        self.assertEqual(self.inbox_posts(), [])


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


if __name__ == "__main__":
    unittest.main()
