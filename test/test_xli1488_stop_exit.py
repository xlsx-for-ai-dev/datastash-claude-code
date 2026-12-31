#!/usr/bin/env python3
"""XLI-1488: a one-shot headless `claude -p` run ends its own inbox listener at its Stop, so the run exits at once (not
after Claude Code's 30 s wait for a live async hook). Interactive and long-lived (stream) hosts keep their listener.
Includes the plan review's must-fix: the stream-option check reads over every option (process_chain caps its list at
16) and counts --sdk-url too. No network; a throwaway HOME (test/harness.py); every listener's parent is this process.
Run: python3 -I test/test_xli1488_stop_exit.py"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402

BIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"))
for _k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)
_loader = importlib.machinery.SourceFileLoader("datastash_xli1488", BIN)
ds = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli1488", _loader))
_loader.exec_module(ds)

SID_A, SID_B = "7d0c1e2f-3a4b-4c5d-8e6f-0a1b2c3d4e5f", "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
WB = "22222222-3333-4444-8555-666666666666"
SLUG_A, SLUG_B = "folder-t1488a", "folder-t1488b"
FOLDER = os.path.join(harness.ROOT, "t1488-folder")
os.makedirs(FOLDER, exist_ok=True)

# A runner child (as test_one_listener's): the script with everything around the listener faked, its parent this test
# process. cfg: sid, slug, event (a Stop call when set), chain (the faked process chain; None = unreadable).
RUNNER = r"""
import importlib.machinery, importlib.util, json, os, subprocess, sys, time
cfg = json.loads(os.environ["T1488_RUN"])
loader = importlib.machinery.SourceFileLoader("d", sys.argv[1])
d = importlib.util.module_from_spec(importlib.util.spec_from_loader("d", loader))
loader.exec_module(d)
if "claude" in os.path.basename(subprocess.run(["ps", "-o", "comm=", "-p", str(os.getppid())], capture_output=True,
                                               text=True).stdout.strip()).lower():
    sys.exit(9)  # never under a real Claude Code process
d._session_pid = os.getppid
inp = {"session_id": cfg["sid"], "cwd": cfg["folder"]}
if cfg.get("event"):
    inp["hook_event_name"] = cfg["event"]
d.hook_input = lambda: inp
d.process_chain = lambda: cfg.get("chain")
d.hook_heartbeat = lambda *a, **k: None
d.this_session = lambda i=None: {"sid": cfg["sid"]}
d.project_of = lambda i: cfg["folder"]
d.off_here = lambda i: False
d.is_off = lambda p: False
d.computer_cred = lambda: True
d.main_root = lambda p: None
d.is_main_session = lambda me: False
d.main_marked = lambda sid: False
d.computer_agent = lambda p: {"slug": cfg["slug"], "name": "t1488", "workbook_id": cfg["wb"], "computer": {}}
d.start_outbox_sender = lambda *a, **k: None
d._project_name = lambda c: "t1488"
d.fetch_page = lambda *a, **k: time.sleep(3600)
sys.exit(d.cmd_listen([]))
"""


def cc(flags, name="claude"):
    return {"name": name, "bundle": "", "flags": flags[:16], "headless": any(f in ("-p", "--print") for f in flags),
            "pid": 4242, "stream": False, "cc_script": False, "host": ""}


class OneShotDetect(unittest.TestCase):
    def stop(self, argv, event="Stop", **extra):
        """one_shot_stop over the REAL process_chain, with a faked process table: this process's parent is a `claude` with argv."""
        rows = {100: (1, "/usr/local/bin/claude", ["claude"] + argv)}
        with mock.patch.object(os, "getppid", return_value=100), mock.patch.object(ds, "_proc_row", lambda p: rows.get(p)), \
                mock.patch.object(ds, "_host_tag", lambda p, e: ""):
            return ds.one_shot_stop(dict({"hook_event_name": event, "session_id": SID_A}, **extra))

    def test_headless_print_runs_are_one_shot(self):
        self.assertTrue(self.stop(["-p", "Say OK only."]))
        self.assertTrue(self.stop(["--print", "--output-format", "json", "hi"]))
        self.assertTrue(self.stop(["-p", "--output-format", "text", "hi"]))

    def test_interactive_and_long_lived_sessions_keep_the_listener(self):
        # the fleet's real argv: tmux-held, resumed, remote-controlled, no -p
        self.assertFalse(self.stop(["--model", "m", "-n", "xpm", "--remote-control-session-name-prefix", "xpm",
                                    "--remote-control", "XPM", "--resume", "abc", "go on"]))
        self.assertFalse(self.stop([]))
        self.assertFalse(self.stop(["-p", "--input-format", "stream-json"]))  # an SDK or desktop stream host
        self.assertFalse(self.stop(["-p", "--sdk-url", "wss://x"]))  # must-fix: a remote stream host is not one-shot

    def test_a_stream_option_past_position_16_is_still_read(self):
        many = ["--opt%d" % i for i in range(17)]  # process_chain keeps only the first 16 options
        self.assertFalse(self.stop(["-p"] + many + ["--input-format", "stream-json"]))
        self.assertFalse(self.stop(["-p"] + many + ["--sdk-url", "wss://x"]))
        self.assertTrue(self.stop(["-p"] + many + ["hi"]))  # a one-shot run with a long flag list is still one-shot

    def test_a_one_shot_flag_past_position_16_is_detected(self):
        many = ["--opt%d" % i for i in range(17)]
        self.assertTrue(self.stop(many + ["-p", "hi"]))
        self.assertTrue(self.stop(many + ["--print", "hi"]))

    def test_not_a_stop_or_a_hook_loop_or_unreadable_is_false(self):
        self.assertFalse(self.stop(["-p", "hi"], event="SessionStart"))
        self.assertFalse(self.stop(["-p", "hi"], event="Notification"))
        self.assertFalse(self.stop(["-p", "hi"], stop_hook_active=True))
        with mock.patch.object(ds, "process_chain", lambda: None):
            self.assertFalse(ds.one_shot_stop({"hook_event_name": "Stop", "session_id": SID_A}))
        with mock.patch.object(ds, "process_chain", side_effect=RuntimeError("boom")):
            self.assertFalse(ds.one_shot_stop({"hook_event_name": "Stop", "session_id": SID_A}))


class StopEndsListener(unittest.TestCase):
    def setUp(self):
        self.procs = []
        ds._session_pid = os.getpid
        self.addCleanup(self.kill_all)
        for slug in (SLUG_A, SLUG_B):  # a clean start: no lock or kept write left by an earlier test
            for f in (ds.lock_path(slug),):
                if os.path.exists(f):
                    os.unlink(f)
            # XLI-963: a folder a datastash session has run in (its listener state is here), so a listen with no Claude Code
            # above it (detached, as in run-sets) is not refused with NoFolder; read by the runner children
            ds.ensure_dirs()
            ds.write_private(ds.state_path(slug), json.dumps({}))
            self.addCleanup(lambda f=ds.state_path(slug): os.path.exists(f) and os.unlink(f))
            if os.path.isdir(ds.outbox_dir(slug)):
                shutil.rmtree(ds.outbox_dir(slug))

    def kill_all(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)

    def run_child(self, sid, slug, **cfg):
        run = dict({"sid": sid, "slug": slug, "wb": WB, "folder": FOLDER}, **cfg)
        p = subprocess.Popen([sys.executable, "-I", "-c", RUNNER, BIN, "listen"], env=dict(os.environ, T1488_RUN=json.dumps(run)),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def wait_for(self, cond, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.05)
        return cond()

    def start_listener(self, sid, slug):
        p = self.run_child(sid, slug)
        lock = ds.lock_path(slug)
        self.assertTrue(self.wait_for(lambda: ds.read_json(lock, {}).get("pid") == p.pid, 10), "listener never took its lock")
        return p

    def stop_call(self, sid, slug, chain):
        """A Stop `listen` call; returns (exit code, seconds). At base it would block, so it is bounded and killed."""
        t0 = time.time()
        p = self.run_child(sid, slug, event="Stop", chain=chain)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(10)
        return p.returncode, time.time() - t0

    HEADLESS = [cc(["-p", "--output-format", "json"])]
    INTERACTIVE = [cc(["--model", "m", "--resume", "abc"])]

    def test_headless_stop_ends_the_listener_cleanly_and_fast(self):
        a = self.start_listener(SID_A, SLUG_A)
        rc, took = self.stop_call(SID_A, SLUG_A, self.HEADLESS)
        self.assertEqual(rc, 0)
        self.assertLess(took, 1.5, "the Stop call itself must return at once")
        self.assertTrue(self.wait_for(lambda: a.poll() is not None, 2), "the listener still runs after a one-shot Stop")
        self.assertEqual(a.returncode, 0, "SIGTERM exit 0: no wake, not killed (137)")

    def test_interactive_stop_keeps_the_listener(self):
        a = self.start_listener(SID_A, SLUG_A)
        self.stop_call(SID_A, SLUG_A, self.INTERACTIVE)
        time.sleep(1)
        self.assertIsNone(a.poll(), "messages must still wake an interactive session")

    def test_another_sessions_listener_is_left_running(self):
        a = self.start_listener(SID_A, SLUG_A)
        b = self.start_listener(SID_B, SLUG_B)
        self.stop_call(SID_A, SLUG_A, self.HEADLESS)
        self.assertTrue(self.wait_for(lambda: a.poll() is not None, 2))
        time.sleep(1)
        self.assertIsNone(b.poll(), "session B's listener must never be stopped")

    def test_a_detached_write_lands_after_the_stop(self):
        marker = os.path.join(harness.ROOT, "t1488-marker")
        if os.path.exists(marker):
            os.unlink(marker)
        a = self.start_listener(SID_A, SLUG_A)
        ds.spawn_detached([sys.executable, "-I", "-c", "import time; time.sleep(1); open(%r, 'w').write('ok')" % marker], FOLDER)
        rc, took = self.stop_call(SID_A, SLUG_A, self.HEADLESS)
        self.assertTrue(self.wait_for(lambda: a.poll() is not None, 2), "the listener must stop at once")
        self.assertTrue(self.wait_for(lambda: os.path.exists(marker), 3), "the detached write was lost with the listener")
        self.assertLess(took, 1.5)

    def test_kept_writes_stay_on_disk_byte_for_byte(self):
        ds.outbox_put(SLUG_A, "POST", "/api/v1/agent/rows", {"k": "v"}, "test")
        d = ds.outbox_dir(SLUG_A)
        before = {n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}
        a = self.start_listener(SID_A, SLUG_A)
        self.stop_call(SID_A, SLUG_A, self.HEADLESS)
        self.assertTrue(self.wait_for(lambda: a.poll() is not None, 2), "the listener must stop for this check to mean anything")
        self.assertEqual({n: open(os.path.join(d, n), "rb").read() for n in os.listdir(d)}, before)


if __name__ == "__main__":
    unittest.main()
