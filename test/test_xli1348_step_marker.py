#!/usr/bin/env python3
"""XLI-1348: while `dds step` runs a merge or deploy, a small marker (pid + step) sits in the state folder
(step-marker-*.json). A self-update (the restart/update path) refuses with one plain line naming the step while a live
marker exists; a marker whose pid is gone is ignored. Run: python3 -m pytest -q test/test_xli1348_step_marker.py"""
import glob
import json
import os
import subprocess
import sys
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
from test_xli1183d1_step import StepBase  # noqa: E402

SNAP = ("import glob,json,os,sys\n"
        "json.dump([json.load(open(p)) for p in sorted(glob.glob(os.path.join(sys.argv[2],'step-marker-*.json')))],"
        "open(sys.argv[1],'w'))\n")


def markers():
    return sorted(glob.glob(os.path.join(ds.STATE, "step-marker-*.json")))


class StepMarker(StepBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: [os.remove(p) for p in markers()])

    def fn(self, name):
        f = getattr(ds, name, None)
        self.assertIsNotNone(f, "no %s() in the plugin" % name)
        return f

    def put(self, pid, step="deploy"):
        ds.write_private(os.path.join(ds.STATE, "step-marker-%d.json" % pid), json.dumps({"pid": pid, "step": step}))

    def dead_pid(self):
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def test_marker_exists_while_a_deploy_runs_and_is_gone_after(self):
        seen = os.path.join(self.scratch, "seen.json")
        self.clear_fn = lambda body: self.cleared("deploy", [sys.executable, "-c", SNAP, seen, ds.STATE])
        rc, text = self.run_step("XLI-77", "deploy")
        self.assertEqual(rc, 0, text)
        with open(seen) as f:
            got = json.load(f)
        self.assertEqual([(m.get("step"), m.get("pid") == os.getpid()) for m in got], [("deploy", True)])
        self.assertEqual(markers(), [])

    def test_update_refuses_while_a_live_marker_names_the_step(self):
        self.put(os.getpid(), "merge")
        with mock.patch.object(ds, "self_update_on", lambda: True), \
                mock.patch.object(ds, "installed_from_marketplace", lambda root=None: True), \
                mock.patch.object(ds, "_ls_remote", lambda repo=ds.RELEASE_REPO: None):
            self.assertEqual(ds.self_update(now=1000, force=True), "step-running")
        line = self.fn("step_running_line")()
        self.assertIn("merge", line)
        self.assertEqual(len(line.splitlines()), 1)

    def test_a_marker_whose_pid_is_gone_is_ignored(self):
        self.put(self.dead_pid(), "deploy")
        self.assertIsNone(self.fn("step_running")())
        self.assertEqual(self.fn("step_running_line")(), "")
