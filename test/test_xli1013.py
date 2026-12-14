#!/usr/bin/env python3
"""XLI-1013: a resumed folder-agent session (same session id, new Claude Code process) gets its listener; the old
process's session end never stops the resumed session's listener; the computer listener logs why it ends.
Red at base by assertion (tests 1, 3, 4, 5, 5b, 6, 7, 12); green-at-base locks 8, 9, 10, 11 (and 12b).
Test safety (as test_one_listener.py): the listener's parent is this test process, never a claude process; os.kill is
faked wherever a stop could fire (only signal 0 goes through); every patch and the SIGTERM handler are put back in
tearDown; no thread is started. No network; a throwaway HOME (test/harness.py).
Run: python3 -I test/test_xli1013.py"""
import fcntl
import importlib.machinery
import importlib.util
import inspect
import json
import os
import signal
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME and state folder; no network; enforced)

BIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"))
for _k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)
_loader = importlib.machinery.SourceFileLoader("datastash_xli1013", BIN)
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli1013", _loader))
_loader.exec_module(ds)

SID = "5d0c1e2f-3a4b-4c5d-8e6f-0a1b2c3d4e51"
OTHER_SID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5e"
WB = "22222222-3333-4444-8555-666666666661"
SLUG = "folder-t1013"
FOLDER = os.path.join(harness.ROOT, "t1013-folder")
os.makedirs(FOLDER, exist_ok=True)
DEAD = 4194000  # a pid that does not run


class Stop(Exception):
    pass


class Waiting(Exception):
    pass


class Base(unittest.TestCase):
    PATCHED = ("_session_pid", "computer_agent", "main_root", "is_main_session", "main_marked", "computer_cred",
               "start_outbox_sender", "fetch_page", "apply_page", "load_state", "_project_name", "_parent_alive",
               "_sleep", "log", "announce_ids", "wake_text", "_is_listener", "hook_input", "this_session",
               "hook_heartbeat", "_listen_start", "_claude_chain")
    PROC = [60001, "start-1026"]  # XLI-1026: a fake Claude Code process above the listener (never signalled)

    def setUp(self):
        self.saved = {k: getattr(ds, k) for k in self.PATCHED}
        self.saved_parent = list(ds._LISTEN_PARENT)
        self.saved_term = signal.getsignal(signal.SIGTERM)
        self.saved_removed = set(ds._REMOVED_HERE)
        self.real_kill = os.kill
        ds.ensure_dirs()
        for n in os.listdir(ds.STATE):  # a lock leaked by a broken run must never hold up the next test
            if n.endswith(".listener.lock"):
                os.unlink(os.path.join(ds.STATE, n))
        self.logs, self.fetches, self.announced, self.fds, self.killed = [], [], [], [], []
        ds._session_pid = os.getpid
        ds._LISTEN_PARENT[:] = [os.getpid(), ds._proc_start(os.getpid())]
        ds.main_root = lambda p: None
        ds.is_main_session = lambda me: False
        ds.main_marked = lambda sid: False
        ds.computer_cred = lambda: True
        ds.computer_agent = lambda p: {"slug": SLUG, "name": "t1013", "workbook_id": WB, "computer": {}}
        ds.start_outbox_sender = lambda *a, **k: None
        ds._project_name = lambda c: "t1013"
        ds.apply_page = lambda *a, **k: None
        ds.load_state = lambda agent: {"new": [], "announced": [], "cursor": None}
        ds._parent_alive = lambda p: True
        ds.log = lambda s, line: self.logs.append(line)
        ds.announce_ids = lambda agent, ids, now=None: self.announced.append(list(ids))
        ds.wake_text = lambda agent, n, ids: f"{n} new"
        ds.hook_input = lambda: {"session_id": SID, "cwd": FOLDER}
        ds.this_session = lambda inp=None: {"sid": SID}
        ds.hook_heartbeat = lambda *a, **k: None
        ds._is_listener = lambda pid: True
        # XLI-1026: a real listener is a hook Claude Code starts, so a Claude Code process is always above it and its
        # SessionStart pinned the folder. Fake both (as computer_fixture.session_in does), so a detached run
        # (run-sets.sh, setsid -f) sees the same chain as a real hook-started listener.
        ds._claude_chain = lambda: [list(self.PROC)]
        for p in (ds.session_start_path(SID), ds._process_start_path(self.PROC)):
            if os.path.exists(p):
                os.replace(p, p + ".before")
        ds.pin_start(SID, list(self.PROC), FOLDER)

        def fetch(*a, **k):
            self.fetches.append(1)
            raise Stop()
        ds.fetch_page = fetch

        def fake_kill(pid, sig):
            if sig == 0:
                return self.real_kill(pid, sig)
            self.killed.append(pid)  # never a real signal
        os.kill = fake_kill

    def tearDown(self):
        os.kill = self.real_kill
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass
        for k, v in self.saved.items():
            setattr(ds, k, v)
        ds._LISTEN_PARENT[:] = self.saved_parent
        ds._REMOVED_HERE.clear()
        ds._REMOVED_HERE.update(self.saved_removed)
        signal.signal(signal.SIGTERM, self.saved_term)

    def hold(self, rec, slug=SLUG):
        """Another process's listener lock, held (flock) by this test with rec as its record."""
        ds.ensure_dirs()
        fd = os.open(ds.lock_path(slug), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps(rec).encode())
        self.fds.append(fd)
        return fd

    def release_on_sleep(self, fd):
        def sl(seconds, parent):
            try:
                os.close(fd)  # the dying old listener ends: its flock goes
            except OSError:
                pass
        ds._sleep = sl

    def listen(self):
        try:
            return ds.computer_listen({"session_id": SID, "cwd": FOLDER}, FOLDER, {"sid": SID})
        except Stop:
            return "polled"

    def new_claude(self):
        """A live process that is not this listener's parent (the new claude, or another session's)."""
        p = os.getppid()
        self.assertNotEqual(p, os.getpid())
        return p, ds._proc_start(p)


class Resume(Base):
    def test_resume_with_a_dying_old_listener_still_gets_a_listener(self):
        # the held record: the same session id, another (old, dead) Claude Code process
        fd = self.hold({"pid": os.getpid(), "session_id": SID, "parent": DEAD, "parent_start": "old"})
        self.release_on_sleep(fd)
        r = self.listen()
        self.assertFalse(any("already listens" in x for x in self.logs), self.logs)
        self.assertEqual(r, "polled", self.logs)

    def test_session_end_does_not_stop_the_resumed_sessions_listener(self):
        # the listener is the NEW claude's; the ending (old) claude's end hook names DEAD as its parent
        new_p, new_start = self.new_claude()
        self.hold({"pid": os.getpid(), "start": ds._proc_start(os.getpid()), "session_id": SID,
                   "parent": new_p, "parent_start": new_start})
        ds._session_pid = lambda: DEAD
        self.assertIn("parent", inspect.signature(ds.stop_session_listeners).parameters,
                      "stop_session_listeners takes no parent")
        self.assertEqual(ds.cmd_end([]), 0)
        self.assertEqual(self.killed, [], "the old session's end stopped the resumed session's listener")

    def test_crash_retry_of_a_resumed_session_is_not_ended_by_the_old_lock(self):
        self.hold({"pid": os.getpid(), "session_id": SID, "parent": DEAD, "parent_start": "old"})
        starts, sleeps = [], []

        def start(inp, printer, forced):
            starts.append(1)
            if len(starts) == 1:
                raise RuntimeError("boom")
            return 0
        ds._listen_start = start
        ds._sleep = lambda seconds, parent: sleeps.append(seconds)
        r = ds.cmd_listen([])
        self.assertFalse(any("already listens" in x for x in self.logs), self.logs)
        self.assertEqual((len(starts), len(sleeps), r), (2, 1, 0), self.logs)


class SaysWhy(Base):
    def test_computer_listener_logs_why_it_stops_when_its_claude_is_gone(self):
        ds._parent_alive = lambda p: False
        r = self.listen()
        self.assertEqual(r, 0)
        self.assertTrue(any("Claude Code process ended" in x for x in self.logs), self.logs)

    def _run_and_catch_handler(self):
        before = signal.getsignal(signal.SIGTERM)
        seen = {}

        def fetch(*a, **k):
            seen["h"] = signal.getsignal(signal.SIGTERM)
            raise Stop()
        ds.fetch_page = fetch
        self.listen()
        h = seen.get("h")
        self.assertTrue(callable(h) and h is not before, "no SIGTERM handler while the computer listener runs")
        self.assertEqual(signal.getsignal(signal.SIGTERM), before, "the handler is put back when the listener ends")
        return h

    def test_computer_listener_logs_a_sigterm(self):
        h = self._run_and_catch_handler()
        p = ds.log_path(SLUG)
        ds.ensure_dirs()
        with open(p, "a"):
            pass  # the agent's log exists (a running listener has written to it)
        with self.assertRaises(SystemExit):
            h(signal.SIGTERM, None)
        with open(p) as f:
            self.assertIn("stopped by a signal", f.read())

    def test_sigterm_line_makes_no_file_when_the_log_was_moved_away(self):
        h = self._run_and_catch_handler()
        p = ds.log_path(SLUG)
        ds.ensure_dirs()
        with open(p, "a"):
            pass
        os.replace(p, p + ".moved")  # an uninstall moved it away, then stops the listener
        self.assertFalse(os.path.exists(p))
        with self.assertRaises(SystemExit):
            h(signal.SIGTERM, None)
        self.assertFalse(os.path.exists(p), "the SIGTERM line made a new log file")
        self.assertIn(SLUG, ds._REMOVED_HERE)

    def test_computer_listener_logs_its_wake(self):
        ds.load_state = lambda agent: {"new": ["i1"], "announced": [], "cursor": None, "last_wake": 0}
        ds.fetch_page = lambda *a, **k: ([], None, False)
        r = self.listen()
        self.assertEqual(r, 2)
        self.assertTrue(any("woke the session (1 new)" in x for x in self.logs), self.logs)

    def test_dying_listener_does_not_announce_to_a_gone_session(self):
        state = {"polled": False}
        ds.load_state = lambda agent: {"new": ["i1"], "announced": [], "cursor": None, "last_wake": 0}

        def fetch(*a, **k):
            state["polled"] = True
            return [], None, False
        ds.fetch_page = fetch
        ds._parent_alive = lambda p: not state["polled"]
        r = self.listen()
        self.assertEqual(self.announced, [], "a listener whose claude is gone announced mail to nobody")
        self.assertEqual(r, 0)


class Locks(Base):
    """Green at base: the rules the fix must keep."""

    def test_a_second_hook_of_the_same_live_session_still_exits_at_once(self):
        self.hold({"pid": os.getpid(), "session_id": SID, "parent": os.getpid(),
                   "parent_start": ds._proc_start(os.getpid())})
        ds._sleep = lambda seconds, parent: self.fail_wait()
        r = self.listen()
        self.assertEqual(r, 0)
        self.assertIn("listen: this session already listens; exits", self.logs)
        self.assertEqual(self.fetches, [])

    def fail_wait(self):
        raise AssertionError("a second hook of the same live session waited instead of exiting")

    def test_a_crash_retry_of_the_same_live_session_still_exits(self):
        # 12b: the same claude process holds the lock: the retry ends (XLI-704), as today
        self.hold({"pid": os.getpid(), "session_id": SID, "parent": os.getpid(),
                   "parent_start": ds._proc_start(os.getpid())})
        starts = []

        def start(inp, printer, forced):
            starts.append(1)
            raise RuntimeError("boom")
        ds._listen_start = start
        ds._sleep = lambda seconds, parent: self.fail_wait()
        self.assertEqual(ds.cmd_listen([]), 0)
        self.assertEqual(len(starts), 1)
        self.assertIn("listen: this session already listens; the retry exits", self.logs)

    def test_lock_left_by_a_dead_listener_is_taken_over(self):
        ds.ensure_dirs()
        fd = os.open(ds.lock_path(SLUG), os.O_RDWR | os.O_CREAT, 0o600)
        os.write(fd, json.dumps({"pid": DEAD, "session_id": SID, "parent": DEAD, "parent_start": "old"}).encode())
        os.close(fd)  # the record stays, nobody holds the flock
        r = self.listen()
        self.assertEqual(r, "polled", self.logs)
        self.assertFalse(any("already listens" in x for x in self.logs), self.logs)

    def test_a_live_other_sessions_listener_is_not_taken_over(self):
        p, start = self.new_claude()
        self.hold({"pid": os.getppid(), "session_id": OTHER_SID, "parent": p, "parent_start": start})
        sleeps = []

        def sl(seconds, parent):
            sleeps.append(seconds)
            raise Waiting()
        ds._sleep = sl
        with self.assertRaises(Waiting):
            ds.computer_listen({"session_id": SID, "cwd": FOLDER}, FOLDER, {"sid": SID})
        self.assertEqual(len(sleeps), 1)
        self.assertEqual(self.fetches, [])
        self.assertEqual(self.killed, [])

    def test_a_computer_listener_off_the_main_thread_installs_no_handler(self):
        # signal.signal raises ValueError off the main thread: the handler is for the main thread only
        out = {}

        def run():
            try:
                out["r"] = self.listen()
            except BaseException as e:  # noqa: BLE001
                out["err"] = repr(e)
        before = signal.getsignal(signal.SIGTERM)
        t = threading.Thread(target=run)
        t.start()
        t.join(30)
        self.assertFalse(t.is_alive())
        self.assertEqual(out, {"r": "polled"})
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_session_end_still_stops_its_own_listener_and_a_parentless_record(self):
        p, start = self.new_claude()
        # its own listener: the record names the ending claude as its parent
        self.hold({"pid": os.getpid(), "start": ds._proc_start(os.getpid()), "session_id": SID,
                   "parent": p, "parent_start": start}, slug="folder-t1013-a")
        # an older copy's record: no parent, the same session id
        self.hold({"pid": os.getppid(), "session_id": SID}, slug="folder-t1013-b")
        ds._session_pid = lambda: p
        self.assertEqual(ds.cmd_end([]), 0)
        self.assertEqual(sorted(self.killed), sorted([os.getpid(), os.getppid()]))


if __name__ == "__main__":
    unittest.main()
