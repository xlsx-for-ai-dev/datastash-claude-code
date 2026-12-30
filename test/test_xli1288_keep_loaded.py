#!/usr/bin/env python3
"""Offline tests for XLI-1288: the self-update's tidy (tidy_old_versions) keeps an old version folder that a live
session's own start record (record_session_plugin: state/session-plugin-<pid>-<start>.json) names, even when Claude
Code left no .in_use/<pid> marker in it. Live = the pid is alive and has the same start time (pid reuse never counts).
1. The repro: a live session (a real child process) whose start record names 1.0.72, no marker: 1.0.72 is kept,
   1.0.73 (named by nothing) is moved.
2. Control: the same record after that process ended: 1.0.72 is moved.
3. Control: a record with the live pid but another start time (pid reuse): 1.0.72 is moved.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1288_keep_loaded.py"""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds  # noqa: E402
from test_xli506 import Base, set_version  # noqa: E402


class KeepLoaded(Base):
    def setUp(self):
        super().setUp()
        for n in os.listdir(ds.STATE) if os.path.isdir(ds.STATE) else []:
            if n.startswith("session-plugin-"):  # no other test's start record in the shared throwaway HOME
                os.replace(os.path.join(ds.STATE, n), os.path.join(self.top, n))
        self.older = os.path.join(self.base, "1.0.72")
        shutil.copytree(self.old, self.older)
        set_version(self.older, "1.0.72")
        for root in (self.older, self.old):
            self.assertFalse(os.path.exists(os.path.join(root, ".in_use")))  # no Claude Code marker
        self.child = subprocess.Popen(["sleep", "30"])
        self.addCleanup(self.stop_child)
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.new, "1.0.74"
        trash = ds.VERSIONS_TRASH  # a trash per test: two moves of one name in the same second never collide
        ds.VERSIONS_TRASH = os.path.join(self.top, "trash")
        self.addCleanup(setattr, ds, "VERSIONS_TRASH", trash)

    def stop_child(self):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()

    def start_record(self, start):
        ds.ensure_dirs()
        p = ds._session_plugin_path([self.child.pid, start])
        ds.write_private(p, json.dumps({"version": "1.0.72", "at": 1}))
        self.addCleanup(lambda: os.path.exists(p) and os.replace(p, p + ".done"))
        return p

    def tidy(self):
        env = {k: os.environ.pop(k) for k in ("CLAUDE_PLUGIN_ROOT", "DATASTASH_LOADED_ROOT") if k in os.environ}
        try:
            return ds.tidy_old_versions()
        finally:
            os.environ.update(env)

    def test_1_live_session_start_record_keeps_its_folder(self):
        self.start_record(ds._proc_start(self.child.pid))
        moved = self.tidy()
        self.assertNotIn("1.0.72", moved)
        self.assertTrue(os.path.isdir(self.older), "tidy moved 1.0.72 while a live session's start record names it")
        self.assertIn("1.0.73", moved)  # named by nothing: moved as before

    def test_2_ended_session_record_keeps_nothing(self):
        self.start_record(ds._proc_start(self.child.pid))
        self.stop_child()
        moved = self.tidy()
        self.assertIn("1.0.72", moved)
        self.assertFalse(os.path.isdir(self.older))

    def test_3_reused_pid_other_start_keeps_nothing(self):
        self.start_record("not-the-same-start-time")
        moved = self.tidy()
        self.assertIn("1.0.72", moved)
        self.assertFalse(os.path.isdir(self.older))


if __name__ == "__main__":
    unittest.main()
