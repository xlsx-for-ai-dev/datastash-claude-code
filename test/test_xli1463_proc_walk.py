#!/usr/bin/env python3
"""Offline tests for XLI-1463: dds calls read the process tree from /proc (no ps on Linux), walked once per process.
- On Linux _claude_chain and _session_pid read <PROC>/<pid>/stat (ppid and comm) with no subprocess: ps runs 0 times.
- The command name is the text between the first "(" and the last ")" of the stat line, so one holding spaces or ") ("
  reads whole and the ppid after it is still right.
- Where /proc is absent (macOS) ps stays the reader, once per level, and the chain is walked once per process (cached
  by os.getppid()), so three this_session() calls run ps for 3 levels, not 9.
- On the real tree of this box the /proc walk finds the same chain (same pids, same order, same starts) as today's ps walk.
No network, no key; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli1463_proc_walk.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds, TMP, BIN  # noqa: E402,F401  (the same harness and plugin copy)

REAL_CLAUDE_CHAIN = ds._claude_chain  # Base.setUp swaps in a fake; these tests need the plugin's own walk
REAL_RUN = subprocess.run
WALK_ARGS = "ppid=,comm="


def stat_line(pid, comm, ppid, start):
    """A /proc/<pid>/stat line: fields after the comm are state, ppid, 17 more, then starttime (field 22), then more."""
    rest = ["S", str(ppid)] + ["0"] * 17 + [str(start)] + ["0"] * 10
    return f"{pid} ({comm}) " + " ".join(rest) + "\n"


# 500 (zsh) -> 400 (claude) -> 350 ("x) (claude") -> 300 ("tmux: a) (b") -> 1
TREE = {500: ("zsh", 400, 5000), 400: ("claude", 350, 4000), 350: ("x) (claude", 300, 3500),
        300: ("tmux: a) (b", 1, 3000)}


def fake_proc(tree):
    """A temp folder laid out like /proc: <pid>/stat for each process, plus self/ (as the real /proc has)."""
    root = tempfile.mkdtemp(prefix="xli1463-proc-", dir=TMP)
    os.mkdir(os.path.join(root, "self"))
    for pid, (comm, ppid, start) in tree.items():
        os.mkdir(os.path.join(root, str(pid)))
        with open(os.path.join(root, str(pid), "stat"), "w") as f:
            f.write(stat_line(pid, comm, ppid, start))
    return root


def today_ps_walk():
    """Today's _claude_chain loop (comp_a_2.py at f34658b, as test/e2e_fresh.py copies it): one ps per level."""
    chain = []
    pid = os.getppid()
    for _ in range(32):
        if pid <= 1:
            break
        try:
            out = REAL_RUN(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=3).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        if not out:
            break
        parts = out.split(None, 1)
        if len(parts) > 1 and "claude" in os.path.basename(parts[1]).lower():
            start = ds._proc_start(pid)
            if start is not None:
                chain.append([pid, start])
        try:
            pid = int(parts[0])
        except ValueError:
            break
    return chain


class ProcWalk(Base):
    def setUp(self):
        super().setUp()
        ds._claude_chain = REAL_CLAUDE_CHAIN  # Base.tearDown puts its saved value back
        self.ps = []  # argv of every ps run
        self.ps_table = {}  # pid -> (ppid, comm, lstart): what the fake ps answers; empty: ps knows no such pid

    def spy(self, real=False):
        def run(cmd, *a, **kw):
            if cmd[:1] == ["ps"]:
                self.ps.append(list(cmd))
                if real:
                    return REAL_RUN(cmd, *a, **kw)
                row = self.ps_table.get(int(cmd[-1]))
                if row is None:
                    out = ""
                elif any("lstart=" in c for c in cmd):
                    out = row[2]
                else:
                    out = f"{row[0]:>6} {row[1]}"
                return subprocess.CompletedProcess(cmd, 0 if out else 1, stdout=out + "\n" if out else "", stderr="")
            return REAL_RUN(cmd, *a, **kw)
        return run

    def patched(self, proc, ppid, real=False):
        """PROC and _CHAINS made with create=True, so today's plugin (which has neither) fails by assertion."""
        ctx = [mock.patch.object(ds, "PROC", proc, create=True), mock.patch.object(ds, "_CHAINS", {}, create=True),
               mock.patch.object(ds.subprocess, "run", self.spy(real))]
        if ppid is not None:
            ctx.append(mock.patch.object(ds.os, "getppid", lambda: ppid))
        return ctx

    def run_in(self, ctx, fn):
        for p in ctx:
            p.start()
        try:
            return fn()
        finally:
            for p in reversed(ctx):
                p.stop()

    def walk_ps(self):
        return [c for c in self.ps if WALK_ARGS in c]

    def test_fake_proc_tree_gives_the_chain_with_no_ps(self):
        proc = fake_proc(TREE)
        chain = self.run_in(self.patched(proc, 500), ds._claude_chain)
        self.assertEqual(self.ps, [], "on Linux the walk reads /proc and runs no ps")
        self.assertEqual(chain, [[400, "4000"], [350, "3500"]])

    def test_comm_with_spaces_and_close_open_paren(self):
        proc = fake_proc(TREE)
        reader = getattr(ds, "_ppid_comm", None)
        self.assertIsNotNone(reader, "the plugin has a /proc stat reader, _ppid_comm")

        def reads():
            return reader(350), reader(300), reader(400)
        got = self.run_in(self.patched(proc, 350), reads)
        self.assertEqual(got, ((300, "x) (claude"), (1, "tmux: a) (b"), (350, "claude")))
        self.assertEqual(self.ps, [])
        chain = self.run_in(self.patched(proc, 350), ds._claude_chain)
        self.assertEqual(chain, [[350, "3500"]], "a comm holding ') (' still names claude and gives ppid 300")
        self.assertEqual(self.run_in(self.patched(proc, 350), ds._session_pid), 350)
        self.assertEqual(self.ps, [])

    def test_session_pid_reads_proc(self):
        proc = fake_proc(TREE)
        self.assertEqual(self.run_in(self.patched(proc, 500), ds._session_pid), 400)
        self.assertEqual(self.ps, [], "the session-end hook's walk runs no ps on Linux")

    def test_no_proc_falls_back_to_ps_once_per_process(self):
        empty = tempfile.mkdtemp(prefix="xli1463-noproc-", dir=TMP)  # no self/, no <pid>/stat: macOS
        lstart = "Sun Dec 20 10:00:00 2026"
        self.ps_table = {500: (400, "zsh", "Sun Dec 20 10:05:00 2026"),
                         400: (300, "/Applications/Claude.app/Contents/MacOS/claude", lstart),
                         300: (1, "login", "Sun Dec 20 09:00:00 2026")}

        def three():
            return [ds.this_session() for _ in range(3)]
        got = self.run_in(self.patched(empty, 500), three)
        for s in got:
            self.assertEqual(s["chain"], [[400, lstart]])
            self.assertEqual(s["proc"], [400, lstart])
        self.assertEqual(len(self.walk_ps()), 3, "ps walks once per level, once per process (3 levels), not per call")
        self.ps = []
        self.assertEqual(self.run_in(self.patched(empty, 500), ds._session_pid), 400, "ps stays the fallback")

    def test_walk_is_cached_and_copies_returned(self):
        proc = fake_proc(TREE)
        ctx = self.patched(proc, None)
        ppid = [500]
        ctx.append(mock.patch.object(ds.os, "getppid", lambda: ppid[0]))

        def calls():
            first = ds._claude_chain()
            first.append([1, "junk"])
            if first[0:1]:
                first[0].append("junk")
            again = ds._claude_chain()
            ppid[0] = 350
            moved = ds._claude_chain()
            return again, moved
        again, moved = self.run_in(ctx, calls)
        self.assertEqual(again, [[400, "4000"], [350, "3500"]], "a caller changing its copy never changes the cache")
        self.assertEqual(moved, [[350, "3500"]], "a new parent pid walks again")
        self.assertEqual(self.ps, [])

    @unittest.skipUnless(os.path.isdir("/proc/self") and shutil.which("ps"), "needs Linux /proc and ps")
    def test_real_tree_same_chain_as_ps_walk(self):
        want = today_ps_walk()
        got = self.run_in(self.patched("/proc", None, real=True), ds._claude_chain)
        self.assertEqual(self.ps, [], "the real walk on Linux runs no ps")
        self.assertEqual(got, want, "same pids, same order, same starts as today's ps walk")


if __name__ == "__main__":
    unittest.main()
