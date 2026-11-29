#!/usr/bin/env python3
"""Offline tests for XLI-501 review cycle 1, M1 (plugin 1.0.67): the A/B off day in the listener itself.
- While DDS is off for the agent, nothing wakes it, and nothing is marked told and no wake is recorded: the wake pacing
  afterwards is as if the day never happened (no sender counts as "not handled" for wakes that never happened).
- The messages that arrived during the off day wake the agent once, when the window ends.
- A notice wait opens for each new arrival only, not again on every poll for the held messages.
No network, no key; the same harness and fake inbox as test_plugin.py.
Run: python3 -I test/test_xli501_listen.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_plugin as tp  # noqa: E402  (only its harness: its own tests are not run again here)

AGENT, ds = tp.AGENT, tp.ds
S = AGENT["slug"]


class OffDay(tp.Base):
    run_burst = tp.Pacing.run_burst  # the watch loop over a fake inbox, as the pacing tests run it

    def setUp(self):
        super().setUp()
        keep = {k: getattr(ds, k) for k in ("AB_RECHECK_SECONDS", "WAITS_SEND_EVERY")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in keep.items()])
        ds.AB_RECHECK_SECONDS = 1.2  # over a second: the loop still reads the inbox between looks
        ds.WAITS_SEND_EVERY = 0  # no sender thread here (its own tests are in test_xli501.py)
        if os.path.exists(ds.AB_PATH):
            os.replace(ds.AB_PATH, ds.AB_PATH + f".old-{time.time()}")
        self.addCleanup(lambda: os.path.exists(ds.AB_PATH) and os.replace(ds.AB_PATH, ds.AB_PATH + f".old-{time.time()}"))

    def off_for(self, seconds):
        now = time.time()
        ds.write_private(ds.AB_PATH, json.dumps({"agents": {S: [{"from": now - 1, "until": now + seconds, "by": "typed"}]}}))
        return now + seconds

    def test_held_wakes_leave_no_trace_and_wake_once_at_the_end(self):
        until = self.off_for(3.0)
        start = time.time()
        arrivals = [(0.2 + 0.4 * i, 700 + i, "agent:epm") for i in range(5)]  # all inside the off window
        arrivals.append((5.1, 799, "datastash:end"))  # ends the fake inbox's last long poll (after the checks' window)
        wakes = self.run_burst(arrivals, end_after=5.0, gather=0.2, min_gap=0.5, handles=lambda who: False)
        wakes = [w for w in wakes if "799" not in w[2]]  # the end marker's own wake is not part of the check
        self.assertEqual(len(wakes), 1, wakes)  # one wake, for everything that came in during the off day
        t, line, ids = wakes[0]
        self.assertGreaterEqual(start + t, until - 0.05)  # not before the window ended
        self.assertLess(start + t, until + 1.5)  # and soon after it
        self.assertEqual(sorted(ids), [str(700 + i) for i in range(5)])
        st = ds.load_state(AGENT)
        # only the one real wake counts as "not handled" (the end marker's wake judged it); the held wakes during the
        # off day counted none (before the fix each held wake added one: 5 here)
        self.assertEqual(st["quiet"].get("agent:epm", {}).get("idle", 0), 1)
        with open(ds.log_path(S)) as f:
            log = f.read()
        self.assertIn("no wake (DDS off for the A/B day)", log)

    def test_after_the_off_day_a_new_message_wakes_at_the_normal_pace(self):
        self.off_for(1.5)
        arrivals = [(0.2 + 0.2 * i, 800 + i, "agent:epm") for i in range(6)] + [(3.0, 900, "agent:epm"),
                                                                               (5.1, 899, "datastash:end")]
        wakes = self.run_burst(arrivals, end_after=5.0, gather=0.2, min_gap=0.5, handles=lambda who: True)
        later = [t for t, _l, ids in wakes if "900" in ids]
        self.assertEqual(len(later), 1, wakes)
        self.assertLess(later[0] - 3.0, 1.2, wakes)  # no pause left over from the off day

    def test_held_messages_open_a_notice_only_when_they_arrive(self):
        self.off_for(4)
        opened = []
        keep = ds.waits_notice
        self.addCleanup(setattr, ds, "waits_notice", keep)
        ds.waits_notice = lambda s, now=None, sid=None: opened.append(time.time())
        self.run_burst([(0.2, 950, "agent:epm"), (2.6, 951, "datastash:end")], end_after=2.5, gather=0.1,
                       min_gap=0.2)
        self.assertEqual(len(opened), 1, opened)  # later polls with the message still held open no new notice


if __name__ == "__main__":
    unittest.main(verbosity=2)
