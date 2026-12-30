#!/usr/bin/env python3
"""XLI-1301 (r4): a yes typed during a long tool call is written to the transcript only when that call ends, so the
held-yes checker keeps looking for as long as a bare yes counts (HELD_BARE_WINDOW), and parses the transcript only when
the file changed. Tests 1, 3 and 4 are red at the pin f34658b; test 2 is green on both (it pins the late path end to end).
Plan: ops/plans/XLI-1301-plan.md (sha 36583462).
Run: SELECT_BASE=f34658b1 bash test/run-sets.sh function test/test_xli1301_late_yes.py"""
import json
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import ds  # noqa: E402
import test_xli1131_held_yes as t  # noqa: E402
import test_xli1301_midturn_yes as mt  # noqa: E402  (its harness only; no test class is bound here)

SID, RUN, DEL = mt.SID, mt.RUN, mt.DEL


class AtRest(unittest.TestCase):
    """The shipped values, with no test override."""

    def test_1_held_wait_is_the_bare_window(self):
        self.assertEqual(ds.HELD_BARE_WINDOW, 600)
        self.assertEqual(ds.HELD_VERIFY_WAIT, ds.HELD_BARE_WINDOW,
                         "a held check gives up before a bare yes stops counting")


class Late(mt.MidTurn):
    """The Checker harness of test_xli1301_midturn_yes.py (copied, so its tests are not run twice)."""

    def setUp(self):
        self.assertIsNotNone(t.part(), "comp_g_7 missing")
        super().setUp()
        self.real = ds.send_held_yes
        self.f = t.Fakes()
        self.sent = []
        saved = {n: getattr(ds, n) for n in ("send_held_yes", "VERIFY_WAIT", "HELD_VERIFY_WAIT", "find_user_turn")}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        self.rest_wait = saved["HELD_VERIFY_WAIT"]
        ds.VERIFY_WAIT = 0.5

        def wrapper(rec, entry, **kw):
            self.sent.append((rec.get("kind"), rec.get("prompt")))
            return self.real(rec, entry, sign=self.f.sign, http_post=self.f.post, login=(t.KEY, t.GRANT),
                             state_dir=str(ds.STATE))

        ds.send_held_yes = wrapper
        inp = dict(t.post_inp(sid=SID), cwd=self.folder)
        self.assertIn(ds.HELD_LINE.format(summary=t.SUMMARY), (self.hook(ds.cmd_agent_tool, inp) or {}).get("systemMessage") or "")

    def check(self, kind="held_yes", pid=RUN, prompt="yes"):
        ds.write_private(ds._pending_path(pid), json.dumps({
            "kind": kind, "sid": SID, "tp": self.tp, "pid": pid, "prompt": prompt, "at": self.at, "data": {"codes": [t.CODE]},
            "desktop": False, "host": None, "midturn": False, "cwd": self.folder, "session": None}))
        return ds.cmd_status_verify([pid])

    def test_2_late_midturn_yes_approves(self):
        ds.HELD_VERIFY_WAIT = 4
        self.midturn()
        late = mt.queued(self.at + 1)  # its timestamp is the typing time; the line is written 1.5 s later
        timer = threading.Timer(1.5, lambda: open(self.tp, "a").write(json.dumps(late) + "\n"))
        timer.start()
        self.addCleanup(timer.cancel)
        self.check()
        timer.join()
        self.assertEqual(self.outcomes(), [ds.HELD_APPROVED_LINE.format(summary=t.SUMMARY)])
        self.assertEqual(self.sent, [("held_yes", "yes")])
        self.assertEqual([c[0] for c in self.f.calls], ["sign", "post"])

    def test_3_unchanged_transcript_is_parsed_once(self):
        ds.HELD_VERIFY_WAIT = 1.5
        self.midturn()  # no yes in it, and nothing is written while the check runs
        calls = []
        real = ds.find_user_turn

        def counted(*a, **kw):
            calls.append(1)
            return real(*a, **kw)

        ds.find_user_turn = counted
        self.check()
        self.assertEqual(self.outcomes(), [ds.HELD_UNCONFIRMED_LINE])
        self.assertGreaterEqual(len(calls), 1)
        self.assertLessEqual(len(calls), 2, f"an unchanged transcript was parsed {len(calls)} times")

    def test_4_pending_follows_the_check(self):
        ds.HELD_VERIFY_WAIT = self.rest_wait  # the shipped value
        for age, want in ((300, True), (ds.HELD_BARE_WINDOW + ds.HELD_POST_WAIT + 5, False)):
            with open(ds._pending_path("pid-age-0001"), "w") as fh:
                json.dump({"kind": ds.HELD_KIND, "sid": SID, "pid": "pid-age-0001", "at": time.time() - age}, fh)
            self.assertEqual(ds.held_pending(SID), want, f"a pending check aged {age} s")


def _red_by_assertion(cls):
    """Red-first: a call that crashes because the feature is not built yet fails as an assertion, with the cause named."""
    def _callTestMethod(self, method):
        try:
            method()
        except (AssertionError, unittest.SkipTest):
            raise
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"not built yet: {type(e).__name__}: {e}") from e
    cls._callTestMethod = _callTestMethod
    return cls


for _c in (AtRest, Late):
    _red_by_assertion(_c)


if __name__ == "__main__":
    unittest.main()
