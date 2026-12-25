#!/usr/bin/env python3
"""XLI-1358 (plan ops/plans/XLI-1358-plan.md v1, section j, T1-T7): a `datastash step` result is never lost.
Time limit from the code's own expires (less STEPCMD_POST_HEADROOM) or 2 x the row's minutes; a step past it is killed
(process group) and recorded as exit 124 with a reason; a failed save is tried again in place (STEPCMD_POST_RETRY_WAITS)
and, if still down, kept with new wording; a kept record unsaved 15 minutes after its end sends one ALERT to the agent's
inbox; the listener thread replays kept records quietly; the may-be-running window is 2 x minutes + margin; Ctrl-C kills
the child's group. Same harness as the XLI-1183d1 tests (fake dds http, real child process).
Run: python3 -m pytest -q test/test_xli1358_step_keep.py"""
import codecs
import io
import json
import os
import signal
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds  # noqa: E402
import test_xli1183d1_step as d1  # noqa: E402
import test_xli1183d1b_replay as rb  # noqa: E402

ROWS, WB, PY, REPO = d1.ROWS, d1.WB, d1.PY, d1.REPO
INBOX = "/api/v1/agent/inbox"
CODE = rb.CODE_ENDED["coded"]


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def sleeper(seconds, say="STEP-OUT ok"):
    return [PY, "-c", f"import time; print({say!r}, flush=True); time.sleep({seconds})"]


class Knobs:
    def patch(self, name, value):
        had, old = hasattr(ds, name), getattr(ds, name, None)
        setattr(ds, name, value)
        self.addCleanup(lambda: setattr(ds, name, old) if had else delattr(ds, name))

    def quick(self, headroom=1):
        self.patch("STEPCMD_POST_HEADROOM", headroom)
        self.patch("STEPCMD_POST_RETRY_WAITS", (0, 0))

    def list_with(self, minutes, argv):
        return [{"step": "prove", "kind": "run", "argv": argv, "pass_word": None, "minutes": minutes}]

    def clear_prove(self, argv, expires="keep", minutes=5):
        def fn(body):
            got = self.cleared("prove", argv, lst=self.list_with(minutes, argv))
            if expires is None:
                got.pop("expires")
            elif expires != "keep":
                got["expires"] = expires
            return got
        self.clear_fn = fn


class TimeLimit(Knobs, d1.StepBase):
    def test_t1_a_step_past_its_codes_life_is_stopped_and_recorded_as_a_fail(self):
        self.quick(headroom=1)
        argv = sleeper(20)
        self.clear_prove(argv, expires=iso(time.time() + 6))
        t0 = time.time()
        rc, text = self.run_step("XLI-77", "prove")
        took = time.time() - t0
        self.assertLess(took, 12, f"the step ran {took:.0f} s: no time limit")
        self.assertEqual(rc, 2, text)
        rows = self.posts()
        self.assertEqual(len(rows), 1, "one fact is posted, with the code still live")
        self.assertEqual(rows[0]["exit_code"], 124, "a step stopped for time is exit_code 124")
        self.assertIn("ran out of time", text)
        self.assertIn("recorded as a fail", text)
        self.assertEqual(self.record_files(), [], "the fact was accepted, so the record is dropped")

    def test_t1b_124_only_when_the_kill_ended_the_child(self):
        """The timer fires, but the child ends on its own (the kill does nothing): its own exit code stands."""
        self.quick(headroom=1)
        argv = sleeper(6.5)
        self.clear_prove(argv, expires=iso(time.time() + 6))
        calls = []
        with mock.patch.object(os, "killpg", lambda *a: calls.append(a)):
            rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(calls), 1, "the timer kills the child's process group once the limit passes")
        self.assertEqual(calls[0][1], signal.SIGKILL)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.posts()[0]["exit_code"], 0, "not 124: the kill did not end the child")
        self.assertNotIn("ran out of time", text)

    def test_t2_limit_from_the_rows_minutes_and_no_limit_without_them(self):
        made = []
        real = threading.Timer

        class Spy(real):
            def __init__(s, interval, *a, **k):
                made.append(interval)
                super().__init__(interval, *a, **k)
        self.addCleanup(setattr, threading, "Timer", real)
        threading.Timer = Spy
        quiet = [PY, "-c", "print('STEP-OUT ok')"]
        # a clear with no expires and a 5 minute row: 2 x 5 min
        self.clear_prove(quiet, expires=None, minutes=5)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(made), 1, "a step with a known limit starts one timer")
        self.assertAlmostEqual(made[0], 600, delta=5)
        # a clear with expires: expires - now - 120 s
        del made[:]
        self.reset()
        self.clear_prove(quiet, expires=iso(time.time() + 3600), minutes=5)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(made), 1)
        self.assertAlmostEqual(made[0], 3600 - 120, delta=5)
        # no expires and no minutes: no limit, no timer
        del made[:]
        self.reset()
        self.clear_prove(quiet, expires=None, minutes=None)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        self.assertEqual(made, [], "no known limit: no timer")

    def test_t2b_minutes_limit_stops_a_clear_with_no_expires(self):
        self.quick()
        argv = sleeper(20)
        self.clear_prove(argv, expires=None, minutes=0.05)  # 2 x 0.05 min = 6 s
        t0 = time.time()
        rc, text = self.run_step("XLI-77", "prove")
        self.assertLess(time.time() - t0, 12, "the row's minutes did not limit the step")
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.posts()[0]["exit_code"], 124)

    def test_t2c_the_unreachable_path_uses_the_cached_minutes(self):
        self.quick()
        argv = sleeper(20)
        self.clear_prove(argv, minutes=0.05)
        self.prime(lst=self.list_with(0.05, argv))
        self.down = d1.urllib.error.URLError("refused")
        t0 = time.time()
        rc, text = self.run_step("XLI-77", "prove")
        self.assertLess(time.time() - t0, 12, "the unreachable run has no time limit")
        self.assertEqual(rc, 5, text)
        (rec,) = self.records()
        self.assertEqual(rec["exit_code"], 124)
        self.assertIn("ran out of time", text)


class Retry(Knobs, d1.StepBase):
    def rows_down(self, times):
        fake = ds.http
        left = [times]

        def http(method, path, *a, **k):
            if path == ROWS and method == "POST" and left[0] > 0:
                left[0] -= 1
                self.reqs.append({"method": method, "path": path, "key": None, "body": {}, "timeout": None})
                raise OSError("dds down")
            return fake(method, path, *a, **k)
        ds.http = http

    def setUp(self):
        super().setUp()
        self.quick()
        self.clear_fn = lambda body: self.cleared("prove", [PY, "-c", "print('PROVED')"])

    def test_t3_a_save_that_fails_is_tried_again_in_place(self):
        self.rows_down(2)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(self.of(ROWS)), 3, "two failed tries, then the save")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.record_files(), [], "saved: the record is dropped")

    def test_t3b_still_down_keeps_the_result_with_the_new_words(self):
        self.rows_down(99)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(self.of(ROWS)), 3, "the first try and both waits' tries")
        self.assertEqual(rc, 5, text)
        (rec,) = self.records()
        self.assertEqual(rec["exit_code"], 0)
        self.assertTrue(rec["ended"])
        self.assertIn("kept on disk", text)
        self.assertNotIn("not recorded", text)
        self.assertNotIn("not saved", text)

    def test_t3c_a_refusal_is_not_retried(self):
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "refused", "reason": "bad_row"}]}
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(len(self.of(ROWS)), 1, "a refusal gets no in-place retry")
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.records()), 1)
        self.assertNotIn("not recorded", text)

    def test_t3d_dds_unreachable_at_the_start_keeps_with_the_new_words(self):
        argv = [PY, "-c", "print('PROVED')"]
        self.prime(lst=self.list_with(5, argv))
        self.down = d1.urllib.error.URLError("refused")
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 5, text)
        self.assertIn("kept on disk", text)
        self.assertNotIn("not recorded", text)
        self.assertNotIn("not saved", text)


class Alert(Knobs, rb.ReplayBase):
    LINE = ("datastash: kept XLI-81 merge: dds has not taken it yet (dds could not be reached); it is sent again later.")

    def setUp(self):
        super().setUp()
        self.inbox_down = False
        inner = ds.http

        def http(method, path, *a, **k):
            if path == INBOX and self.inbox_down:
                self.reqs.append({"method": method, "path": path, "key": k.get("key"), "body": k.get("body"), "timeout": k.get("timeout")})
                raise OSError("inbox down")
            return inner(method, path, *a, **k)
        ds.http = http
        self.verdicts["XLI-81"] = ("raise", OSError("dds down"))

    def kept_ended(self, ago):
        rec = self.put("XLI-81", code=CODE)
        with open(rec["_path"]) as f:
            data = json.load(f)
        data["ended"] = iso(time.time() - ago)
        ds.write_private(rec["_path"], json.dumps(data))
        return rec

    def disk(self, rec):
        with open(rec["_path"]) as f:
            return json.load(f)

    def alerts(self):
        return [r for r in self.of(INBOX) if r["method"] == "POST"]

    def test_t4_a_result_unsaved_15_minutes_after_its_end_sends_one_alert(self):
        rec = self.kept_ended(20 * 60)
        rid = ds._stepcmd_record_id(self.disk(rec))
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertIn(self.LINE, text)
        (a,) = self.alerts()
        b = a["body"]
        self.assertEqual((b["workbook_id"], b["to"], b["kind"]), (WB, "web-app", "alert"))
        self.assertTrue(b["subject"].startswith("ALERT:") and "XLI-81 merge" in b["subject"], b["subject"])
        self.assertEqual(b["idempotency_key"], "stepcmd|" + rid)
        self.assertEqual(a["key"], "ldgr_ag_test")
        self.assertNotIn(CODE, json.dumps(a), "no code is sent")
        self.assertTrue(self.kept(rec))
        self.assertEqual(ds._stepcmd_record_id(self.disk(rec)), rid, "the record id does not change when alerted is added")
        self.assertTrue(self.disk(rec).get("alerted"))
        self.reqs.clear()
        self.replay()
        self.assertEqual(self.alerts(), [], "one ALERT per record")

    def test_t4b_not_yet_15_minutes_sends_none(self):
        self.kept_ended(5 * 60)
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertIn(self.LINE, text)
        self.assertEqual(self.alerts(), [])

    def test_t4c_a_failed_alert_send_is_tried_again_next_time(self):
        rec = self.kept_ended(20 * 60)
        self.inbox_down = True
        self.replay()
        self.assertEqual(len(self.alerts()), 1, "tried")
        self.assertFalse(self.disk(rec).get("alerted"), "not marked alerted when the send failed")
        self.inbox_down = False
        self.replay()
        self.assertEqual(len(self.alerts()), 1, "tried again")
        self.assertTrue(self.disk(rec).get("alerted"))


class Window(rb.ReplayBase):
    def setUp(self):
        super().setUp()
        self.prime()  # caches the list: merge = 30 minutes
        self.me = os.getpid()
        self.mine = ds._proc_start(self.me)

    def test_t5_a_live_run_is_not_posted_inside_twice_its_minutes(self):
        rec = self.put("XLI-81", code=CODE, ended=False, started=rb.iso_ago(40 * 60), pid=self.me, pid_started=self.mine)
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertEqual(self.all_rows(), [], "a 30 minute step 40 minutes in is posted as didnt_finish: its code lives 60 minutes")
        self.assertTrue(self.kept(rec))
        self.assertIn("still running", text)

    def test_t5b_past_twice_its_minutes_and_the_margin_it_is_posted(self):
        rec = self.put("XLI-81", code=CODE, ended=False, started=rb.iso_ago(2 * 30 * 60 + ds.STEPCMD_REPLAY_MARGIN + 120),
                       pid=self.me, pid_started=self.mine)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertIsNone(row["exit_code"])
        self.assertFalse(self.kept(rec))


class Listener(rb.ReplayBase):
    def test_t6_the_listeners_thread_replays_kept_records_quietly(self):
        self.patch_attr("BURN_FIRST", 0)
        self.patch_attr("burn_hourly", lambda *a, **k: None)
        ok = self.put("XLI-81", code=CODE)
        refused = self.put("XLI-82", code=rb.CODE_ENDED["b"], t=1)
        self.verdicts["XLI-82"] = ("refused", "bad_row")

        class Once:
            n = 0

            def wait(self, t):
                self.n += 1
                return self.n > 1
        agent = {"name": "web-app", "workbook_id": WB}
        buf = io.StringIO()
        self.reset()
        with redirect_stdout(buf):
            ds.burn_thread(agent, self.folder, {"key": "ldgr_ag_test"}, Once())
        self.assertEqual(len(self.of(ROWS)), 2, "the thread posts the kept records")
        self.assertTrue(all(r["key"] == "ldgr_ag_test" for r in self.of(ROWS)), "with the listener's live key")
        self.assertFalse(self.kept(ok))
        self.assertTrue(self.kept(refused))
        self.assertEqual(buf.getvalue(), "", "the listener prints nothing")

    def patch_attr(self, name, value):
        old = getattr(ds, name)
        setattr(ds, name, value)
        self.addCleanup(setattr, ds, name, old)


class CtrlC(Knobs, d1.StepBase):
    def test_t7_ctrl_c_kills_the_still_running_child(self):
        pidfile = os.path.join(self.scratch, "child.pid")
        argv = [PY, "-c", f"import os, time; open({pidfile!r}, 'w').write(str(os.getpid())); print('READY', flush=True); time.sleep(60)"]
        self.clear_prove(argv)

        class Interrupting:
            def decode(self, chunk, final=False):
                if not final and chunk:
                    raise KeyboardInterrupt
                return ""
        pid = []

        def reap():
            if pid:
                try:
                    os.kill(pid[0], signal.SIGKILL)
                except OSError:
                    pass
        self.addCleanup(reap)
        with mock.patch.object(codecs, "getincrementaldecoder", lambda *a, **k: (lambda *x: Interrupting())):
            with self.assertRaises(KeyboardInterrupt):
                self.step()(["XLI-77", "prove"])
        with open(pidfile) as f:
            pid.append(int(f.read()))
        gone = False
        for _ in range(30):
            try:
                with open(f"/proc/{pid[0]}/stat") as f:
                    gone = f.read().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                gone = True
            if gone:
                break
            time.sleep(0.1)
        self.assertTrue(gone, "the child is still running after Ctrl-C")
        (rec,) = self.records()
        self.assertIsNone(rec["ended"], "the record stays on disk with no end, as a killed run today")


if __name__ == "__main__":
    unittest.main()
