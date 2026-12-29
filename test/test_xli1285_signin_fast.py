#!/usr/bin/env python3
"""Offline tests for XLI-1285: the sign-in block never waits on the whole DDS tab.
After the emailed code is accepted, the signed-in block shows in the same turn whatever the size of the account's DDS
implementation tab: the typed sync starts DDS for this folder's agent in the background (`datastash dds auto`, the
same job a folder's first session already starts, dds_auto_kick), never inline in the Stop hook's wait.
Harness of test/test_xli635.py (its fake DDS server, here with a slow rows read). No network; a throwaway HOME.
Run: python3 -I test/test_xli1285_signin_fast.py"""
import io
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
import test_xli556 as t556  # noqa: E402
import test_xli635 as t635  # noqa: E402
from test_email_signin import ds  # noqa: E402

SID = t635.SID
PAGE_SECS = 3.0  # each page of the DDS tab's rows read: a big tab is many such pages (prod e2e: 103 at ~0.6 s)
WAIT_SECS = 2.0  # the Stop hook's wait for the step, here shorter than one page


class SlowDdsServer(t635.DdsServer):
    """test_xli635's DDS server, whose rows read (the whole-tab page read) takes PAGE_SECS a page while slow."""

    def __init__(self, case):
        super().__init__(case)
        self.slow, self.row_gets = False, 0

    def __call__(self, method, path, key=None, body=None, form=None, timeout=40, accept=None):
        if method == "GET" and path.startswith(ds.ROWS_PATH + "?"):
            self.row_gets += 1
            if self.slow:
                time.sleep(PAGE_SECS)
        return super().__call__(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)


class SignInFast(t635.SyncImplements):
    def setUp(self):
        super().setUp()
        self.server = SlowDdsServer(self)
        ds.http = self.server
        real = ds.login_step_wait
        ds.login_step_wait = lambda sid, limit=WAIT_SECS: real(sid, min(limit, WAIT_SECS))
        self.addCleanup(setattr, ds, "login_step_wait", real)

    def code_while_stop_waits(self):
        """The email, then the code: its checker runs beside the Stop hook (detached in real use), the tab slow."""
        _v, pid = self.prompt(f"datastash sync {t556.EMAIL}")
        self.check(pid)
        self.stop()
        _v, pid = self.prompt("datastash sync 482913")
        self.assertTrue(any(a[0][-1] == pid for a in self.spawned), "the prompt hook started no checker")
        self.server.slow, gets, ups = True, self.server.row_gets, len(self.server.upserts)
        out = {}
        job = threading.Thread(target=lambda: out.setdefault("rc", ds.cmd_status_verify([pid])), daemon=True)
        job.start()
        try:
            time.sleep(0.3)  # the checker has begun its step before the Stop hook's wait begins
            msg = self.stop()["systemMessage"]
        finally:
            job.join(60)
            self.server.slow = False
        self.assertEqual(out.get("rc"), 0)
        return msg, self.server.row_gets - gets, self.server.upserts[ups:]

    def kicks(self):
        return [a for a, _cwd in self.spawned if a[-4:-2] == ["dds", "auto"]]

    # 1. the block shows in the same turn
    def test_the_signed_in_block_shows_in_the_same_turn_when_the_dds_tab_is_slow(self):
        msg, _gets, _ups = self.code_while_stop_waits()
        self.assertTrue(msg.startswith("datastash: " + ds.SIGNED_IN_HEAD), msg)
        self.assertNotIn(ds.STILL_CHECKING_LINE, msg)
        self.assertNotIn(ds.DDS_AUTO_LINE, msg)

    # 2. no whole-tab read or decision in that turn; one background dds auto for this folder
    def test_the_sign_in_reads_no_dds_tab_and_starts_one_background_dds_auto(self):
        _msg, gets, ups = self.code_while_stop_waits()
        self.assertEqual(gets, 0)
        self.assertEqual([r for batch in ups for r in batch if r.get("decision")], [])
        self.assertEqual(self.kicks(), [[ds.sys.executable, os.path.realpath(ds.__file__), "dds", "auto", "--folder",
                                         self.folder]])

    # 3. the background job implements DDS once; after it, the sync's line shows and nothing is started again
    def test_the_background_job_implements_every_item_once_and_then_the_line_shows(self):
        self.signed_in_by_code()
        self.stop()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ds.cmd_dds(["auto", "--folder", self.folder]), 0)
        self.assert_implemented(self.folder)
        self.assertEqual(len(self.server.decision_upserts()), len(self.optional_items()))  # each item once
        self.spawned.clear()
        self.assertEqual(ds.dds_auto_at_sync(SID, self.folder), ds.DDS_AUTO_LINE)
        self.assertEqual(self.kicks(), [])


for _n in dir(t635.SyncImplements):  # only this file's own tests here (test_xli635.py runs its own)
    if _n.startswith("test_") and _n not in vars(SignInFast):
        setattr(SignInFast, _n, None)


if __name__ == "__main__":
    unittest.main()
