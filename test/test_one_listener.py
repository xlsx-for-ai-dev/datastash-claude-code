#!/usr/bin/env python3
"""XLI-704: one listener per agent per session. A second `datastash listen` start in the same session exits at once, a
session's older lock-less listen children end on its next start, and another session still takes over when the holder
lets go.
Test safety: every listen this file runs picks its parent itself, never the Claude Code process above the test run. Tests
in this process set ds._session_pid = os.getpid; the runner children it starts set it to os.getppid (this test process).
Each test checks that parent is not a claude process before its first listen call, and tearDown checks that the real
Claude process above the run (if any) still has every listen child it had.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_one_listener.py"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network; enforced)

BIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"))
for _k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)
_loader = importlib.machinery.SourceFileLoader("datastash_one_listener", BIN)
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_one_listener", _loader))
_loader.exec_module(ds)

SID = "7d0c1e2f-3a4b-4c5d-8e6f-0a1b2c3d4e5f"
OTHER_SID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
WB = "22222222-3333-4444-8555-666666666666"
SLUG = "folder-t704"
FOLDER = os.path.join(harness.ROOT, "t704-folder")
os.makedirs(FOLDER, exist_ok=True)

# A runner child: the plugin script loaded as the tests load it, everything around the listener faked (no network, no
# sign-in), its parent pinned to this test process. argv ends with the script path and "listen", as a real hook's does.
RUNNER = r"""
import importlib.machinery, importlib.util, json, os, subprocess, sys, time
script = sys.argv[1]
cfg = json.loads(os.environ["T704_RUN"])
loader = importlib.machinery.SourceFileLoader("d", script)
d = importlib.util.module_from_spec(importlib.util.spec_from_loader("d", loader))
loader.exec_module(d)
comm = subprocess.run(["ps", "-o", "comm=", "-p", str(os.getppid())], capture_output=True, text=True).stdout
if "claude" in os.path.basename(comm.strip()).lower():
    sys.exit(9)  # never under a real Claude Code process
d._session_pid = os.getppid
d.hook_input = lambda: {"session_id": cfg["sid"], "cwd": cfg["folder"]}
d.hook_heartbeat = lambda *a, **k: None
d.this_session = lambda inp=None: {"sid": cfg["sid"]}
d.project_of = lambda inp: cfg["folder"]
d.off_here = lambda inp: False
d.is_off = lambda p: False
d.computer_cred = lambda: True
d.main_root = lambda p: None
d.is_main_session = lambda me: False
d.main_marked = lambda sid: False
d.computer_agent = lambda p: {"slug": cfg["slug"], "name": "t704", "workbook_id": cfg["wb"], "computer": {}}
d.start_outbox_sender = lambda *a, **k: None
d._project_name = lambda c: "t704"
d.fetch_page = lambda *a, **k: time.sleep(3600)
if cfg.get("standby") is not None:
    d.COMPUTER_STANDBY_SECONDS = cfg["standby"]
if cfg.get("age") is not None and hasattr(d, "EXTRAS_MIN_AGE_SECONDS"):
    d.EXTRAS_MIN_AGE_SECONDS = cfg["age"]
sys.exit(d.cmd_listen([]))
"""

HOLD = r"""
import fcntl, json, os, sys, time
cfg = json.loads(os.environ["T704_RUN"])
fd = os.open(cfg["lock"], os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
os.ftruncate(fd, 0)
os.write(fd, json.dumps({"pid": os.getpid(), "session_id": cfg["sid"], "since": int(time.time())}).encode())
time.sleep(120)
"""

SLEEPER = "import time; time.sleep(120)"


def _comm(pid):
    try:
        return subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_claude(pid):
    return "claude" in os.path.basename(_comm(pid)).lower()


def _real_claude():
    """The nearest claude process above this test run (the builder's Claude Code), or None."""
    pid = os.getppid()
    for _ in range(16):
        if pid <= 1:
            return None
        if _is_claude(pid):
            return pid
        try:
            pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True,
                                     timeout=5).stdout.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    return None


def _listen_children(parent):
    """The pids of parent's direct children whose command line ends with listen."""
    if parent is None:
        return set()
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,args="], capture_output=True, text=True, timeout=10).stdout
    got = set()
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1] == str(parent) and parts[2].rstrip().endswith(" listen"):
            got.add(int(parts[0]))
    return got


class OneListener(unittest.TestCase):
    PATCHED = ("_session_pid", "computer_agent", "main_root", "is_main_session", "main_marked", "computer_cred",
               "start_outbox_sender", "fetch_page", "apply_page", "load_state", "_project_name", "_parent_alive",
               "COMPUTER_STANDBY_SECONDS", "hook_input", "hook_heartbeat", "_listen_start", "_sleep")

    def setUp(self):
        self.real = _real_claude()
        self.real_before = _listen_children(self.real)
        self.saved = {k: getattr(ds, k) for k in self.PATCHED}
        self.saved_age = getattr(ds, "EXTRAS_MIN_AGE_SECONDS", None)
        self.saved_parent = list(ds._LISTEN_PARENT)
        self.procs = []
        self.threads = []
        self.release = threading.Event()
        self.holder_done = threading.Event()
        self.fetches = []
        # test safety: the parent every listen of this test picks is this test process, never a claude process
        ds._session_pid = os.getpid
        self.assertFalse(_is_claude(ds._session_pid()), "the chosen parent must never be a claude process")
        self.assertEqual(_listen_children(os.getpid()), set())
        ds.main_root = lambda p: None
        ds.is_main_session = lambda me: False
        ds.main_marked = lambda sid: False
        ds.computer_cred = lambda: not self.holder_done.is_set()
        ds.computer_agent = lambda p: {"slug": SLUG, "name": "t704", "workbook_id": WB, "computer": {}}
        ds.start_outbox_sender = lambda *a, **k: None
        ds._project_name = lambda c: "t704"
        ds.load_state = lambda agent: {"new": [], "announced": [], "cursor": None}
        ds.apply_page = lambda *a, **k: None
        # XLI-963 6a (C2): the folder is one a datastash session has run in (its folder agent's listener state is here),
        # so a listen with no Claude Code above it (setsid, as in CI) is not refused; read by this process and the runners
        state = ds.state_path(SLUG)
        if not os.path.exists(state):
            ds.ensure_dirs()
            ds.write_private(state, json.dumps({}))
            self.addCleanup(lambda: os.path.exists(state) and os.unlink(state))

        def fetch(*a, **k):
            self.fetches.append(threading.get_ident())
            self.release.wait(30)
            self.holder_done.set()
            return [], None, False
        ds.fetch_page = fetch

    def tearDown(self):
        self.release.set()
        self.holder_done.set()
        ds._parent_alive = lambda p: False  # a waiter thread left by a failing run ends at its next sleep step
        for t in self.threads:
            t.join(8)
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)
        for k, v in self.saved.items():
            setattr(ds, k, v)
        if self.saved_age is not None:
            ds.EXTRAS_MIN_AGE_SECONDS = self.saved_age
        ds._LISTEN_PARENT[:] = self.saved_parent
        # test safety: the real Claude Code process above this run still has every listen child it had
        gone = self.real_before - _listen_children(self.real)
        self.assertEqual(gone, set(), "a listen child of the real Claude process ended during this test")

    # --- helpers
    def spawn(self, code, last="listen", **cfg):
        run = dict({"sid": SID, "folder": FOLDER, "slug": SLUG, "wb": WB, "lock": ds.lock_path(SLUG)}, **cfg)
        p = subprocess.Popen([sys.executable, "-I", "-c", code, BIN, last], env=dict(os.environ, T704_RUN=json.dumps(run)),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def listen_in_thread(self, sid=SID):
        out = {}

        def run():
            t0 = time.time()
            out["r"] = ds.computer_listen({"session_id": sid, "cwd": FOLDER}, FOLDER, {"sid": sid})
            out["took"] = time.time() - t0
        t = threading.Thread(target=run, daemon=True)
        t.start()
        self.threads.append(t)
        return t, out

    def wait_for(self, cond, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return cond()

    def lock_rec(self):
        return ds.read_json(ds.lock_path(SLUG), {})

    # --- the card's tests
    def test_five_starts_in_one_session_leave_one_listener(self):
        procs = [self.spawn(RUNNER) for _ in range(5)]
        self.wait_for(lambda: sum(p.poll() is None for p in procs) <= 1, 15)
        time.sleep(1)
        alive = [p for p in procs if p.poll() is None]
        self.assertEqual(len(alive), 1, f"{len(alive)} listeners of one session still run")
        self.assertTrue(all(p.returncode in (None, 0) for p in procs), [p.returncode for p in procs])
        self.assertEqual(self.lock_rec().get("pid"), alive[0].pid)
        self.assertEqual(self.lock_rec().get("session_id"), SID)

    def test_a_second_start_in_the_same_session_exits_at_once(self):
        holder, _out = self.listen_in_thread()
        self.assertTrue(self.wait_for(lambda: self.lock_rec().get("session_id") == SID and self.fetches, 10))
        second, out = self.listen_in_thread()
        second.join(3)
        self.assertFalse(second.is_alive(), "the second start of the same session still waits")
        self.assertEqual(out.get("r"), 0)
        self.assertLess(out.get("took", 99), 1.5)
        self.assertEqual(len(self.fetches), 1)  # only the holder polls
        self.assertTrue(holder.is_alive())

    def test_the_lock_record_names_the_sessions_claude_process(self):
        ds._LISTEN_PARENT[:] = []
        self.listen_in_thread()
        self.assertTrue(self.wait_for(lambda: self.lock_rec().get("session_id") == SID and self.fetches, 10))
        rec = self.lock_rec()
        self.assertEqual(rec.get("parent"), os.getpid())
        self.assertEqual(rec.get("parent_start"), ds._proc_start(os.getpid()))

    def test_another_session_still_takes_over_with_one_waiter_per_session(self):
        ds._LISTEN_PARENT[:] = []
        fd = ds._take_listener_lock(SLUG, OTHER_SID)  # another session's listener holds the lock
        self.assertIsNotNone(fd)
        try:
            first = self.spawn(RUNNER, standby=0.2, age=0.5)
            time.sleep(2.5)  # the first waiter is older than the age threshold
            self.assertIsNone(first.poll(), "the first waiter must wait while another session holds the lock")
            second = self.spawn(RUNNER, standby=0.2, age=0.5)
            self.wait_for(lambda: first.poll() is not None, 10)
            alive = [p for p in (first, second) if p.poll() is None]
            self.assertEqual(alive, [second], "exactly one waiter of this session, the newest")
        finally:
            os.close(fd)  # the other session's listener lets go
        self.assertTrue(self.wait_for(lambda: self.lock_rec().get("pid") == second.pid, 10))
        self.assertEqual(self.lock_rec().get("session_id"), SID)
        self.assertIsNone(second.poll())

    def test_old_extras_exit_on_the_next_start(self):
        holder = self.spawn(HOLD, sid=SID)
        self.assertTrue(self.wait_for(lambda: self.lock_rec().get("pid") == holder.pid, 10))
        extras = [self.spawn(SLEEPER) for _ in range(3)]  # an older copy's waiters: listen argv, no lock
        watch = self.spawn(SLEEPER, last="watch")
        other = subprocess.Popen(["sleep", "120"], env=dict(os.environ), stdin=subprocess.DEVNULL)
        self.procs.append(other)
        time.sleep(1.5)  # all of them older than the threshold
        start = self.spawn(RUNNER, age=0.5)  # the session's next start: a new process, as a hook's is
        self.assertTrue(self.wait_for(lambda: start.poll() is not None, 15), "the new start of the same session still waits")
        self.assertEqual(start.returncode, 0)
        self.assertTrue(self.wait_for(lambda: all(p.poll() is not None for p in extras), 10))
        self.assertEqual([p.returncode for p in extras], [-15, -15, -15])
        for p in (holder, watch, other):
            self.assertIsNone(p.poll(), "only lock-less listen children end")

    def test_a_crash_retry_ends_when_this_session_already_listens(self):
        fd = ds._take_listener_lock(SLUG, SID)
        self.assertIsNotNone(fd)
        self.addCleanup(os.close, fd)
        slept = []

        def boom(*a):
            raise RuntimeError("an unknown fault")

        def sleep(seconds, parent):
            slept.append(seconds)
            if len(slept) > 2:
                raise KeyboardInterrupt  # base: it would sleep and retry forever
        ds._listen_start = boom
        ds._sleep = sleep
        ds.hook_input = lambda: {"session_id": SID, "cwd": FOLDER}
        ds.hook_heartbeat = lambda *a, **k: None
        try:
            r = ds.cmd_listen([])
        except KeyboardInterrupt:
            r = "slept"
        self.assertEqual(r, 0)
        self.assertEqual(slept, [])


if __name__ == "__main__":
    unittest.main()
