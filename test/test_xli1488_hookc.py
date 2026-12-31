#!/usr/bin/env python3
"""Offline tests for XLI-1488 part 3a (plan v2, ~/x/ops/plans/xli-1488-plan.md, section c 3a): a tool-call hook skips a
full plugin start by asking a per-session hook server over a socket.

- scripts/hookc (stdlib only) reads stdin once, asks `datastash hook-server SESSION_ID` over an AF_UNIX socket in the
  session's private folder, and prints what the server answers, with the hook's exit code. One total deadline of 300 ms
  covers connect, send and read.
- With a live server the hook answers in under 100 ms and prints exactly what `datastash agent-tool` prints for the same
  input (silent pass, deny, rewrite), with the same exit code.
- With no socket, a server that accepts and never answers, or a server killed mid-call, hookc execs today's full command
  with the SAME stdin bytes and env DATASTASH_HOOK_CALL_ID. The call-id claim (calls/<id>, O_EXCL) keeps the recorders
  from running twice: a call the server claimed and then died on runs again with DATASTASH_HOOK_RECORDERS=off.
- Lifetime: a second kick while one server runs starts none; the server ends when the Claude Code process hookc named
  is gone (within 2 s), or when its plugin copy's version changes; a dead server is restarted by the next fallback.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1488_hookc.py"""
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402

PLUGIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash"))
SID = "sess-1488a"
FAST = 0.100       # plan 3a: a live server answers in under 100 ms
DEADLINE = 0.300   # plan 3a: one total deadline for connect, send and read
FAKE_FULL = textwrap.dedent('''\
    import json, os, sys
    raw = sys.stdin.buffer.read()
    with open(os.environ["DS1488_LOG"], "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "stdin": raw.decode("latin-1"),
                            "call": os.environ.get("DATASTASH_HOOK_CALL_ID"),
                            "recorders": os.environ.get("DATASTASH_HOOK_RECORDERS")}) + "\\n")
    sys.stdout.write("FULL-START-ANSWER\\n")
    sys.exit(0)
    ''')


def tool(event, name="Bash", **kw):
    inp = {"session_id": SID, "hook_event_name": event, "tool_name": name, "tool_input": {"command": "echo hi"},
           "cwd": harness.FAKE_HOME}
    inp.update(kw)
    return inp


SILENT = tool("PostToolUse", tool_response={"stdout": "hi"})
DENY = tool("PreToolUse", "mcp__plugin_datastash_datastash__authenticate", tool_input={})
REWRITE = tool("PreToolUse", "mcp__plugin_datastash_datastash__ledger_agent_key",
               tool_input={"code_challenge": "forged", "name": ""})


def find_sockets():
    out = []
    for top in (harness.CONF, harness.FAKE_HOME):
        for d, _dirs, files in os.walk(top):
            for n in files:
                p = os.path.join(d, n)
                try:
                    if stat.S_ISSOCK(os.lstat(p).st_mode):
                        out.append(p)
                except OSError:
                    pass
    return out


def proc_alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


class Base(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(harness.tmpdir(self, prefix="hookc-", dir=harness.CONF))
        self.root = os.path.join(self.top, "plugin")
        shutil.copytree(PLUGIN, self.root, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        self.folder = os.path.join(self.top, "proj")
        os.makedirs(self.folder)
        self.log = os.path.join(self.top, "full.log")
        self.procs = []
        self.addCleanup(self.stop_all)

    def env(self, **kw):
        e = dict(os.environ, CLAUDE_PLUGIN_ROOT=self.root, CLAUDE_PROJECT_DIR=self.folder, DS1488_LOG=self.log)
        for k in ("DATASTASH_HOOK_CALL_ID", "DATASTASH_HOOK_RECORDERS"):
            e.pop(k, None)
        e.update(kw)
        return e

    def stop_all(self):
        for p in self.procs:
            try:
                p.kill()
                p.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
        for pid in os.listdir("/proc"):  # a server a fallback started detached
            if pid.isdigit():
                try:
                    with open(f"/proc/{pid}/cmdline", "rb") as f:
                        cmd = f.read().split(b"\0")
                except OSError:
                    continue
                if b"hook-server" in cmd and SID.encode() in cmd and self.root.encode() in b" ".join(cmd):
                    try:
                        os.kill(int(pid), signal.SIGKILL)
                    except OSError:
                        pass

    def start_server(self, wait=True):
        p = subprocess.Popen([sys.executable, os.path.join(self.root, "scripts", "datastash"), "hook-server", SID],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(),
                             cwd=self.folder)
        self.procs.append(p)
        if wait:
            self.sock = self.wait_socket(p)
        return p

    def wait_socket(self, p, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            for s in find_sockets():
                try:
                    c = socket.socket(socket.AF_UNIX)
                    c.settimeout(0.5)
                    c.connect(s)
                    c.close()
                    return s
                except OSError:
                    pass
            if p.poll() is not None:
                break
            time.sleep(0.05)
        self.fail("hook-server SESSION_ID did not open a socket in the session's private folder")

    def hookc(self, inp, root=None, raw=None, timeout=60, **env):
        """Run scripts/hookc agent-tool as a hook: (exit code, stdout bytes, stderr bytes, seconds)."""
        data = raw if raw is not None else json.dumps(inp).encode()
        script = os.path.join(root or self.root, "scripts", "hookc")
        t = time.time()
        p = subprocess.run([sys.executable, script, "agent-tool"], input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=self.env(**env), cwd=self.folder, timeout=timeout)
        return p.returncode, p.stdout, p.stderr, time.time() - t

    def full(self, inp, raw=None):
        """What today's full start prints for the same input."""
        data = raw if raw is not None else json.dumps(inp).encode()
        p = subprocess.run([sys.executable, os.path.join(self.root, "scripts", "datastash"), "agent-tool"], input=data,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(), cwd=self.folder, timeout=120)
        return p.returncode, p.stdout

    def fake_root(self):
        """A plugin folder whose full command is a recorder: scripts/hookc is the real one, scripts/datastash a fake."""
        fr = os.path.join(self.top, "fake-plugin")
        os.makedirs(os.path.join(fr, "scripts"))
        hc = os.path.join(PLUGIN, "scripts", "hookc")
        self.assertTrue(os.path.isfile(hc), "plugins/datastash/scripts/hookc does not exist")
        shutil.copy(hc, os.path.join(fr, "scripts", "hookc"))
        with open(os.path.join(fr, "scripts", "datastash"), "w") as f:
            f.write(FAKE_FULL)
        shutil.copytree(os.path.join(PLUGIN, ".claude-plugin"), os.path.join(fr, ".claude-plugin"))
        return fr

    def full_runs(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def socket_path(self):
        """Where the session's socket is, learned from a real server (then stopped), so a fake can take its place."""
        p = self.start_server()
        path = self.sock
        p.kill()
        p.wait(timeout=5)
        if os.path.exists(path):
            os.unlink(path)
        return path


class LiveServer(Base):
    def test_the_hook_answers_through_a_live_server_in_under_the_target(self):
        self.start_server()
        self.assertEqual(self.full_runs(), [])
        for inp in (SILENT, DENY, REWRITE):  # the first call may load; the next ones are the measured fast path
            self.hookc(inp)
        times = sorted(self.hookc(SILENT)[3] for _ in range(5))
        self.assertLess(times[2], FAST, f"median of 5 live-server hook calls was {times[2]:.3f} s, over {FAST} s")

    def test_it_prints_exactly_what_the_full_start_prints_with_the_same_exit_code(self):
        self.start_server()
        for name, inp in (("silent pass", SILENT), ("deny", DENY), ("rewrite", REWRITE)):
            want_code, want_out = self.full(inp)
            code, out, _err, secs = self.hookc(inp)
            self.assertEqual((code, out), (want_code, want_out), name)
            self.assertLess(secs, 1.0, name + ": answered through a full start, not the server")
        self.assertIn(b"deny", self.full(DENY)[1])  # the fixture really is a deny
        self.assertNotEqual(self.full(REWRITE)[1], b"")  # and a rewrite

    def test_two_sessions_in_one_folder_get_their_own_server_and_socket(self):
        self.start_server()
        first = self.sock
        other = subprocess.Popen([sys.executable, os.path.join(self.root, "scripts", "datastash"), "hook-server",
                                  SID + "-b"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env=self.env(), cwd=self.folder)
        self.procs.append(other)
        end = time.time() + 10
        while time.time() < end and len(find_sockets()) < 2 and other.poll() is None:
            time.sleep(0.05)
        socks = find_sockets()
        self.assertEqual(len(socks), 2, socks)
        self.assertIn(first, socks)
        self.assertTrue(any(SID + "-b" in s for s in socks), socks)


class Fallback(Base):
    def run_fallback(self, server, inp=SILENT, raw=None):
        fr = self.fake_root()
        return fr, self.hookc(inp, root=fr, raw=raw)

    def test_no_socket_means_the_full_start_with_the_same_stdin_bytes_and_output(self):
        raw = b'{"session_id": "' + SID.encode() + b'", "hook_event_name":"PostToolUse", "tool_name":"Bash",\n' \
              b'  "tool_input": {"command": "echo \\u00e9 \xe2\x82\xac  "},   "tool_response": {}}\n\n'
        _fr, (code, out, _err, _t) = self.run_fallback(None, raw=raw)
        runs = self.full_runs()
        self.assertEqual(len(runs), 1, "hookc did not run the full command exactly once")
        self.assertEqual(runs[0]["argv"], ["agent-tool"])
        self.assertEqual(runs[0]["stdin"].encode("latin-1"), raw, "stdin was not replayed byte for byte")
        self.assertTrue(runs[0]["call"], "the full start got no DATASTASH_HOOK_CALL_ID")
        self.assertEqual((code, out), (0, b"FULL-START-ANSWER\n"))

    def test_a_server_that_accepts_and_never_answers_is_left_within_the_deadline(self):
        path = self.socket_path()
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(8)
        self.addCleanup(srv.close)
        held = []

        import threading

        def accept():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                held.append(c)  # reads nothing, answers nothing, never closes
        threading.Thread(target=accept, daemon=True).start()
        raw = json.dumps(SILENT).encode()
        _fr, (code, out, _err, secs) = self.run_fallback(None, raw=raw)
        self.assertLess(secs, DEADLINE + 0.7, f"hookc took {secs:.2f} s: the {DEADLINE} s deadline did not hold")
        self.assertGreaterEqual(secs, DEADLINE - 0.05, "hookc gave up before its deadline")
        runs = self.full_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["stdin"].encode("latin-1"), raw)
        self.assertNotEqual(runs[0]["recorders"], "off", "the server never claimed the call: the recorders run once")
        self.assertEqual((code, out), (0, b"FULL-START-ANSWER\n"))

    def test_a_stopped_real_server_is_left_within_the_deadline(self):
        p = self.start_server()
        os.kill(p.pid, signal.SIGSTOP)
        self.addCleanup(lambda: os.kill(p.pid, signal.SIGCONT))
        raw = json.dumps(SILENT).encode()
        _fr, (code, out, _err, secs) = self.run_fallback(None, raw=raw)
        self.assertLess(secs, DEADLINE + 0.7, f"hookc took {secs:.2f} s against a stuck server")
        runs = self.full_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["stdin"].encode("latin-1"), raw)
        self.assertEqual((code, out), (0, b"FULL-START-ANSWER\n"))

    def test_a_claimed_call_whose_server_is_dead_is_not_run_with_the_recorders_on(self):
        """The server's claim is a file calls/<id>; a fallback that finds the id claimed and no server runs the call
        itself with DATASTASH_HOOK_RECORDERS=off (the recorders already ran in the server, or never will)."""
        path = self.socket_path()
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(8)
        self.addCleanup(srv.close)
        calls = os.path.join(os.path.dirname(path), "calls")
        os.makedirs(calls, exist_ok=True)
        import threading
        import re

        def claim_and_die():
            c, _ = srv.accept()
            c.settimeout(2)
            buf = b""
            try:
                while True:
                    d = c.recv(65536)
                    if not d:
                        break
                    buf += d
                    if re.search(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", buf) \
                            or re.search(rb"[0-9a-f]{32}", buf):
                        break
            except OSError:
                pass
            m = re.search(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", buf) \
                or re.search(rb"[0-9a-f]{32}", buf)
            if m:
                fd = os.open(os.path.join(calls, m.group(0).decode()), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            c.close()  # dies mid-call: the id claimed, no calls/<id>.out
        threading.Thread(target=claim_and_die, daemon=True).start()
        raw = json.dumps(SILENT).encode()
        fr = self.fake_root()
        code, out, _err, secs = self.hookc(SILENT, root=fr, raw=raw)
        runs = self.full_runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["recorders"], "off", "the claimed call ran its recorders a second time")
        self.assertEqual(runs[0]["stdin"].encode("latin-1"), raw)
        self.assertEqual((code, out), (0, b"FULL-START-ANSWER\n"))
        self.assertLess(secs, 15, "a dead server held the hook past a short wait")

    def test_a_dead_real_server_is_restarted_by_the_fallback_and_answers_next_time(self):
        p = self.start_server()
        self.hookc(SILENT)
        p.kill()
        p.wait(timeout=5)
        self.hookc(SILENT)  # no server: today's full start, which also kicks a new one
        end = time.time() + 20
        fast = None
        while time.time() < end:
            code, out, _e, secs = self.hookc(SILENT)
            if secs < FAST:
                fast = secs
                break
            time.sleep(0.25)
        self.assertIsNotNone(fast, "no hook server was running again within 20 s of a fallback start")


class Lifetime(Base):
    def test_a_second_kick_while_one_server_runs_starts_none(self):
        first = self.start_server()
        before = find_sockets()
        second = self.start_server(wait=False)
        try:
            second.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.fail("a second hook-server for the same session kept running (its lock was held)")
        self.assertIsNone(first.poll(), "the first server died")
        self.assertEqual(find_sockets(), before)

    def test_the_server_ends_within_2_s_when_the_claude_code_process_is_gone(self):
        server = self.start_server()
        parent = subprocess.Popen([sys.executable, "-c", textwrap.dedent(f'''\
            import json, os, subprocess, sys, time
            subprocess.run([sys.executable, {os.path.join(self.root, "scripts", "hookc")!r}, "agent-tool"],
                           input=json.dumps({SILENT!r}).encode())
            print("done", flush=True)
            time.sleep(600)
            ''')], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(),
            cwd=self.folder)
        self.procs.append(parent)
        self.assertEqual(parent.stdout.readline().strip(), b"done")  # hookc named this process as Claude Code
        self.assertIsNone(server.poll())
        parent.kill()
        parent.wait(timeout=5)
        t = time.time()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.fail("the hook server outlived its Claude Code process")
        self.assertLess(time.time() - t, 2.5, "the server took over 2 s to end after its parent was gone")

    def test_a_changed_plugin_version_ends_the_server(self):
        server = self.start_server()
        pj = os.path.join(self.root, ".claude-plugin", "plugin.json")
        with open(pj) as f:
            d = json.load(f)
        d["version"] = d["version"] + "-1488"
        with open(pj, "w") as f:
            json.dump(d, f)
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.fail("the hook server kept running after its plugin copy's version changed")

    def test_the_hooks_list_runs_hookc_for_the_three_tool_hooks(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as f:
            hooks = json.load(f)["hooks"]
        for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            cmds = [h for g in hooks[event] for h in g["hooks"]]
            self.assertEqual(len(cmds), 1, event)
            args = cmds[0]["args"]
            self.assertTrue(args[0].endswith("/scripts/hookc"), f"{event} runs {args}, not scripts/hookc")
            self.assertEqual(args[-1], "agent-tool", event)


if __name__ == "__main__":
    unittest.main()
