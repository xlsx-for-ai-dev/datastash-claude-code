#!/usr/bin/env python3
"""XLI-1310: `dds step --inside` exits 0 only from inside a running `dds step` child, 1 otherwise.
Inside = DATASTASH_STEP_CODE is set AND the step's own record (stepcmd-run-*.json, found by the code) shows that run
still going, with its pid an ancestor of the caller. An env var alone is not enough. No output on 0; one plain stderr line on 1.
Run: python3 -m pytest -q test/test_xli1310_step_inside.py"""
import hashlib
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1183d1_step as base  # noqa: E402
from test_xli1183d1_step import ds  # noqa: E402

CODE = base.CODE


class InsideTests(base.StepBase):
    def record(self, **over):
        pid = os.getppid()
        rec = {"code": CODE, "step": "merge", "started": ds._stepcmd_now(), "ended": None,
               "pid": pid, "pid_started": ds._proc_start(pid)}
        rec.update(over)
        path = os.path.join(ds.STATE, f"{ds.STEPCMD_RECORD}{hashlib.sha256(rec['code'].encode()).hexdigest()[:16]}.json")
        ds._stepcmd_write(path, rec)
        return path

    def with_env(self, code):
        old = os.environ.pop("DATASTASH_STEP_CODE", None)
        self.addCleanup(lambda: os.environ.pop("DATASTASH_STEP_CODE", None) or (old and os.environ.__setitem__("DATASTASH_STEP_CODE", old)))
        if code is not None:
            os.environ["DATASTASH_STEP_CODE"] = code

    def check(self):
        rc, out, err = self.run_cmd(self.step(), ["--inside"])
        return rc, out, err

    def test_inside_exits_0_silently(self):
        self.record()
        self.with_env(CODE)
        rc, out, err = self.check()
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertEqual(self.reqs, [])

    def test_outside_exits_1_with_one_stderr_line(self):
        self.with_env(None)
        rc, out, err = self.check()
        self.assertEqual(rc, 1)
        self.assertEqual(out, "")
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_env_set_without_a_record_is_outside(self):
        self.with_env(CODE)
        rc, out, err = self.check()
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertNotIn(CODE, err)

    def test_ended_record_is_stale(self):
        self.record(ended=ds._stepcmd_now())
        self.with_env(CODE)
        self.assertEqual(self.check()[0], 1)

    def test_dead_pid_record_is_stale(self):
        p = subprocess.Popen([base.PY, "-c", "pass"])
        p.wait()
        self.record(pid=p.pid, pid_started="1")
        self.with_env(CODE)
        self.assertEqual(self.check()[0], 1)

    def test_pid_reused_is_stale(self):
        self.record(pid_started="not-the-start-time")
        self.with_env(CODE)
        self.assertEqual(self.check()[0], 1)

    def test_live_pid_that_is_not_an_ancestor_is_outside(self):
        p = subprocess.Popen([base.PY, "-c", "import time; time.sleep(30)"])
        self.addCleanup(p.kill)
        self.record(pid=p.pid, pid_started=ds._proc_start(p.pid))
        self.with_env(CODE)
        self.assertEqual(self.check()[0], 1)


if __name__ == "__main__":
    unittest.main()
