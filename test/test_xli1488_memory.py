#!/usr/bin/env python3
"""Offline tests for XLI-1488 part M (plan v4, ~/x/ops/plans/xli-1488-plan.md, section c M and section i): hot dds reads
are answered from memory in the per-session hook server (`datastash hook-server SESSION_ID`, XLI-1488 3a), kept current
from the change feed, never from the connector.

The host runs here as a forked child of this test with a FAKE CONNECTOR in place of datastash.http (the way
test_plugin.py fakes the inbox): every call it makes is logged (reads and writes apart from long-poll waits), and a
control file feeds it status, inbox messages and tab rows; a change in the control file wakes the fake's wait. The
connector's shapes are pinned only as far as the plugin's own readers need them (inbox: INBOX_PATH answers
{"messages", "cursor"}; rows: GET /api/v1/agent/rows?tab=NAME answers {"rows"}; any GET with wait=N or "since" in its
path is a wait on the change feed that answers the current rows and a cursor).

Contract these tests pin (the builder fills in the rest):
- A lookup is a hook-server request with args ["mem", WHAT, ...]: status | inbox | steps CARD | build-list | card CARD
  [--from-memory], and also `hookc mem ...` (the session id comes from CLAUDE_CODE_SESSION_ID, as for other commands).
  The answer is the usual {"code", "out", "err"}; `out` is ONE JSON line (the x-live probe dds-memory-hit reads the
  same line, PM 12-31) with the fields ms (the host's lookup time), calls (dds calls the lookup made; 0 on a memory
  hit) and age_s (seconds since the copy was last updated from the change feed), plus the data itself (any other keys).
  The plan names no field names; these are the PM's.
- Inbox answers are headers only (sender, kind, id); a message body never reaches memory.
- `mem start` is the "dds now" block SessionStart adds; its cap is the agent's own `start_cap` (the resolved agent record,
  read at run time); 0 means no block; past the cap, counts only.
- `mem card CARD` reads live unless --from-memory is given. `datastash step ...` is never served from memory.
Run: python3 -I test/test_xli1488_memory.py"""
import base64
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_plugin as tp  # noqa: E402  (its harness and plugin copy only; its own tests are not run again here)

ds = tp.ds
PLUGIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash"))
STATUS_MARK = "STATUS-MARK-1488"
PT_STEP = "plan-pass-1488"
BUILD_MARK = "BUILD-ROW-MARK-1488"
CARD_MARK = "CARDFACT-MARK-1488"
SECRET_BODY = "SECRET-BODY-TEXT-1488"
CARD = "XLI-9001"


def inbox_msgs(n, first=5001):
    return [{"message_id": first + i, "id": first + i, "status": "new", "from_kind": "agent", "from": "EPM",
             "sender": "EPM", "kind": "ask", "body": SECRET_BODY, "text": SECRET_BODY} for i in range(n)]


def base_state(**kw):
    st = {"seq": 1, "status": STATUS_MARK, "messages": inbox_msgs(2),
          "tabs": {"process": [{"card": CARD, "step": PT_STEP, "state": "done"}],
                   "build": [{"card": "XLI-9002", "line": BUILD_MARK}],
                   "facts": [{"card": CARD, "fact": CARD_MARK}]}}
    st.update(kw)
    return st


def row(n, d):
    return {"row_id": n, "id": n, "key": f"{d.get('card', 'k')}-{n}", "values": dict(d), "cells": dict(d), **d}


FAKE_SOURCE = r'''
import json, os, sys, time, urllib.parse

def install(ds, ctrl, agent):
    def load():
        with open(os.path.join(ctrl, "state.json")) as f:
            return json.load(f)

    def log(kind, method, path, body=None, wait=False):
        line = json.dumps({"kind": kind, "m": method, "p": path, "b": body, "wait": wait}) + "\n"
        fd = os.open(os.path.join(ctrl, "calls.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.write(fd, line.encode())
        os.close(fd)

    def rows_for(st, tab):
        t = (tab or "").lower()
        key = "process" if "process" in t else "build" if "build" in t else "facts" if ("fact" in t or "card" in t) else None
        data = st["tabs"].get(key, []) if key else []
        return [dict({"row_id": 100 + i, "id": 100 + i, "key": f"{d.get('card', 'k')}-{i}", "values": d, "cells": d}, **d)
                for i, d in enumerate(data)]

    def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        u = urllib.parse.urlparse(path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        st = load()
        wait = float(q.get("wait") or 0)
        is_wait = wait > 0 or "since" in p
        if is_wait and st.get("fail"):
            log("wait", method, path, body, True)
            raise ds.urllib.error.URLError("fake wait error")
        if is_wait:
            log("wait", method, path, body, True)
            after = q.get("after") or q.get("cursor") or q.get("since")
            after = int(after) if str(after or "").isdigit() else 0
            end = time.time() + min(wait or 1.0, 6.0 if (st.get("strict_feed") and p.startswith("/api/v1/agent/status")) else 1.5)
            if p.startswith("/api/v1/agent/status") and st.get("strict_feed"):
                while st.get("status_seq", 0) <= after and time.time() < end:
                    time.sleep(0.02); st = load()
            elif p.startswith("/api/v1/agent/inbox"):
                while len(st["messages"]) <= after and time.time() < end:
                    time.sleep(0.02); st = load()
            else:
                while st["seq"] <= after and time.time() < end:
                    time.sleep(0.02); st = load()
        else:
            log("call", method, path, body)
        if p.startswith("/api/v1/agent/inbox/mark"):
            return 200, "application/json", json.dumps({"ok": True})
        if p.startswith("/api/v1/agent/inbox"):
            after = int(q.get("after") or 0)
            out = {"messages": st["messages"][after:], "cursor": str(len(st["messages"])), "more": False}
        elif p.startswith("/api/v1/agent/status"):
            if st.get("status_fail"):
                raise ds.urllib.error.URLError("fake status error")
            s = st["status"]
            out = {"status": s, "text": s, "line": s, "state": s, "card": st.get("card", "XLI-9001"), "cards": ["XLI-9001"]}
            if st.get("strict_feed"):
                out["seq"] = st.get("status_seq", 0)
        elif p.startswith("/api/v1/agent/tabs"):
            out = {"tabs": [{"name": "Process Tracking", "id": 1}, {"name": "Build list", "id": 2}, {"name": "Card facts", "id": 3}]}
        elif p.startswith("/api/v1/agent/rows") or "since" in p:
            rows = rows_for(st, q.get("tab") or q.get("tab_name") or "")
            if not (q.get("tab") or q.get("tab_name")):
                rows = [r for t in ("process", "build", "facts") for r in rows_for(st, t)]
            if st.get("strict_feed") and is_wait and st["seq"] <= after:
                rows = []  # prod rows_since: no rows when nothing is after the cursor
            out = {"rows": rows, "items": rows, "changes": rows, "cursor": str(st["seq"]), "seq": st["seq"], "more": False}
        else:
            out = {}
        return 200, "application/json", json.dumps(out)

    ds.http = fake_http
    ds.read_key = lambda s: "ldgr_ag_test"
    ds.resolve = lambda p, me=None: (dict(agent), [])
    ds._login_recorded = lambda: True
    ds.signed_in = lambda: True
    ds.login_present = lambda: True
    ds.imported_connector_hint = lambda: None
    ds._claude_chain = lambda: [[4242, "start-A"]]
    ds.process_chain = lambda: [dict(c) for c in __import__("test_plugin").PERSON_CHAIN]
    ds._start_env = lambda pid: {}
'''


def load_fake():
    ns = {}
    exec(compile(FAKE_SOURCE, "fake-connector", "exec"), ns)
    return ns["install"]


def line(out):
    """The one JSON line a `mem` lookup prints, as a dict (fails the test when it is not exactly one JSON object)."""
    lines = [x for x in (out or "").splitlines() if x.strip()]
    if len(lines) != 1:
        raise AssertionError(f"a mem lookup prints ONE JSON line, got {len(lines)}: {out!r}")
    try:
        got = json.loads(lines[0])
    except ValueError:
        raise AssertionError(f"a mem lookup prints a JSON line, got {out!r}")
    if not isinstance(got, dict):
        raise AssertionError(f"a mem lookup prints a JSON object, got {out!r}")
    return got


def percentile(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))]


class Host:
    """One forked hook server over the fake connector (plus a throwaway control folder)."""

    def __init__(self, case, sid, agent=None, state=None):
        self.case, self.sid = case, sid
        self.ctrl = os.path.realpath(harness.tmpdir(case, prefix="mem-ctrl-", dir=harness.CONF))
        self.agent = dict(tp.AGENT, **(agent or {}))
        self.write(state if state is not None else base_state())
        open(os.path.join(self.ctrl, "calls.log"), "w").close()
        self.pid = None
        case.addCleanup(self.stop)
        self.folder = os.path.join(self.ctrl, "proj")
        os.makedirs(self.folder, exist_ok=True)

    def write(self, st):
        tmp = os.path.join(self.ctrl, "state.json.tmp")
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, os.path.join(self.ctrl, "state.json"))

    def update(self, **kw):
        with open(os.path.join(self.ctrl, "state.json")) as f:
            st = json.load(f)
        st.update(kw)
        st["seq"] = st["seq"] + 1
        self.write(st)

    def start(self):
        pid = os.fork()
        if pid == 0:  # the host: this process becomes the hook server over the fake connector
            code = 1
            try:
                os.setsid()
                devnull = os.open(os.devnull, os.O_RDWR)
                for fd in (0, 1, 2):
                    os.dup2(devnull, fd)
                load_fake()(ds, self.ctrl, self.agent)
                code = ds.cmd_hook_server([self.sid, str(os.getppid()), str(ds._proc_start(os.getppid()))]) or 0
            except BaseException:  # noqa: BLE001
                pass
            finally:
                os._exit(code)
        self.pid = pid
        end = time.time() + 10
        sock = ds.hook_paths(self.sid)[0]
        while time.time() < end:
            try:
                c = socket.socket(socket.AF_UNIX)
                c.settimeout(0.5)
                c.connect(sock)
                c.close()
                self.sock = sock
                return self
            except OSError:
                time.sleep(0.05)
        self.case.fail("the hook server did not open its socket")

    def stop(self):
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGKILL)
                os.waitpid(self.pid, 0)
            except OSError:
                pass
            self.pid = None

    def calls(self):
        with open(os.path.join(self.ctrl, "calls.log")) as f:
            return [json.loads(x) for x in f if x.strip()]

    def reads(self):
        """Connector calls that are not long-poll waits (live reads and writes)."""
        return [c for c in self.calls() if not c["wait"]]

    def req(self, args, stdin=b"", env=None):
        return {"call": str(uuid.uuid4()), "v": ds.PLUGIN_VERSION, "args": args, "stdin": base64.b64encode(stdin).decode(),
                "env": dict(env or {}, CLAUDE_CODE_SESSION_ID=self.sid), "cwd": self.folder, "ppid": os.getpid(),
                "pstart": ds._proc_start(os.getpid())}

    def ask(self, args, stdin=b"", env=None, timeout=5):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        try:
            s.connect(self.sock)
            s.sendall(json.dumps(self.req(args, stdin, env)).encode())
            s.shutdown(socket.SHUT_WR)
            buf = []
            while True:
                d = s.recv(1 << 20)
                if not d:
                    break
                buf.append(d)
            return json.loads(b"".join(buf) or b"{}")
        finally:
            s.close()

    def mem(self, *args):
        ans = self.case.ask_ok(self, ["mem", *args])
        return ans["out"]

    def tool(self, event, name="Bash"):
        inp = {"session_id": self.sid, "hook_event_name": event, "tool_name": name,
               "tool_input": {"command": "echo hi"}, "cwd": self.folder}
        if event != "PreToolUse":
            inp["tool_response"] = {"stdout": "hi"}
        return self.ask(["agent-tool"], json.dumps(inp).encode())

    def until(self, args, needle, seconds=4):
        end = time.time() + seconds
        last = ""
        while time.time() < end:
            ans = self.ask(["mem", *args])
            last = ans.get("out") or ""
            if needle in last:
                return last
            time.sleep(0.05)
        return last


class MemBase(unittest.TestCase):
    def ask_ok(self, host, args):
        ans = host.ask(args)
        self.assertIn("out", ans, f"the host did not answer {args!r} (answer: {ans!r}); there is no memory lookup")
        self.assertEqual(ans.get("code"), 0, ans)
        return ans

    def ready(self, host):
        """The host's start reads are done: the map answers with the canned status."""
        out = host.until(["status"], STATUS_MARK, 6)
        self.assertIn(STATUS_MARK, out, "after its start reads the host's `mem status` does not hold the agent's status")
        return out


class Lookups(MemBase):
    def test_lookups_after_start_make_no_connector_calls_and_answer_fast(self):
        h = Host(self, "sess-1488m1").start()
        self.ready(h)
        time.sleep(0.5)  # let the start reads and the first wait settle
        before = len(h.reads())
        times = []
        for i in range(1000):
            what = (["status"], ["inbox"], ["steps", CARD], ["build-list"])[i % 4]
            t = time.perf_counter()
            ans = h.ask(["mem", *what])
            times.append(time.perf_counter() - t)
            if i < 4:
                self.assertIn("out", ans, f"no memory lookup {what!r}: {ans!r}")
        self.assertEqual(len(h.reads()) - before, 0, f"1,000 lookups made connector calls: {h.reads()[before:][:3]}")
        self.assertLess(percentile(times, 0.5), 0.001, f"median lookup {percentile(times, 0.5) * 1000:.2f} ms, over 1 ms")
        self.assertLess(percentile(times, 0.95), 0.005, f"p95 lookup {percentile(times, 0.95) * 1000:.2f} ms, over 5 ms")

    def test_each_lookup_shows_its_data_with_an_age_and_no_message_body(self):
        h = Host(self, "sess-1488m2").start()
        self.ready(h)
        status, inbox = h.mem("status"), h.mem("inbox")
        steps, build = h.mem("steps", CARD), h.mem("build-list")
        self.assertIn(STATUS_MARK, status)
        for mid in ("5001", "5002"):
            self.assertIn(mid, inbox)
        self.assertIn("EPM", inbox)
        self.assertIn("ask", inbox)
        self.assertIn(PT_STEP, steps)
        self.assertIn(BUILD_MARK, build)
        for out in (status, inbox, steps, build):
            got = line(out)
            for k in ("ms", "calls", "age_s"):
                self.assertIn(k, got, f"the lookup line has no {k}: {out!r}")
            self.assertEqual(got["calls"], 0, "a memory hit makes 0 dds calls")
            self.assertIsInstance(got["ms"], (int, float))
            self.assertLess(got["ms"], 5)
            self.assertGreaterEqual(got["age_s"], 0)
            self.assertNotIn(SECRET_BODY, out)  # headers only: sender, kind, id

    def test_a_change_on_the_feed_shows_in_the_next_lookup(self):
        h = Host(self, "sess-1488m3").start()
        self.ready(h)
        h.update(status="STATUS-CHANGED-1488", messages=inbox_msgs(3))
        self.assertIn("STATUS-CHANGED-1488", h.until(["status"], "STATUS-CHANGED-1488", 3), "the change did not reach memory in 3 s")
        self.assertIn("5003", h.until(["inbox"], "5003", 3))

    def test_the_card_lookup_is_live_unless_from_memory(self):
        h = Host(self, "sess-1488m4").start()
        self.ready(h)
        time.sleep(0.5)
        n0 = len(h.reads())
        out = self.ask_ok(h, ["mem", "card", CARD])["out"]
        n1 = len(h.reads())
        self.assertGreaterEqual(n1 - n0, 1, "`mem card X` without --from-memory must read live")
        self.assertIn(CARD_MARK, out)
        self.assertGreaterEqual(line(out).get("calls", 0), 1, "a live card lookup reports its dds call")
        out = self.ask_ok(h, ["mem", "card", CARD, "--from-memory"])["out"]
        self.assertEqual(len(h.reads()), n1, "`mem card X --from-memory` made a connector call")
        got = line(out)
        self.assertEqual(got.get("calls"), 0)
        self.assertIn("age_s", got)

    def test_a_stale_map_is_never_served_as_current(self):
        h = Host(self, "sess-1488m5").start()
        self.ready(h)
        # a feed change while the wait is failing: the host marks the map not current and reads live, never stale
        h.update(status="STATUS-AFTER-ERROR-1488", fail=True)
        self.assertIn("STATUS-AFTER-ERROR-1488", h.until(["status"], "STATUS-AFTER-ERROR-1488", 4),
                      "after a feed change (and a failing wait) a lookup showed an older status as now")


class WriteThrough(MemBase):
    """XLI-1488 write-through (plan xli-1488-writethrough-plan-v2.md): a status set changes no tab row and no inbox
    message, so it must reach `mem status` through a status feed of its own (strict_feed: the fake answers as prod does)."""

    def strict_host(self, sid):
        h = Host(self, sid, state=base_state(strict_feed=True, status_seq=1)).start()
        self.ready(h)
        return h

    def change(self, h, **kw):
        """Change the fake's state with no seq bump (the tab feed sees nothing); messages are added by the caller."""
        with open(os.path.join(h.ctrl, "state.json")) as f:
            st = json.load(f)
        st.update(kw)
        h.write(st)
        return st

    def test_a_status_only_change_shows_within_2000_ms(self):
        h = self.strict_host("sess-1488w1")
        t0 = time.time()
        self.change(h, status="STATUS-ONLY-1488", status_seq=2)
        out = h.until(["status"], "STATUS-ONLY-1488", 2)
        self.assertIn("STATUS-ONLY-1488", out, f"a status-only change did not show in `mem status` within 2000 ms (it waits "
                      f"for the MEM_STATUS_EVERY poll); {round((time.time() - t0) * 1000)} ms")

    def test_an_inbox_item_still_kicks_a_status_read(self):
        h = self.strict_host("sess-1488w2")
        with open(os.path.join(h.ctrl, "state.json")) as f:
            msgs = json.load(f)["messages"]
        # a status body change that moves no status seq (an answer to the agent's own ask), with one new inbox message
        self.change(h, status="STATUS-KICKED-1488", messages=msgs + inbox_msgs(1, 5003))
        out = h.until(["status"], "STATUS-KICKED-1488", 2)
        self.assertIn("STATUS-KICKED-1488", out, "an inbox item no longer kicks a status read (it sits in the status wait)")

    def test_the_status_read_after_start_is_a_feed_wait(self):
        h = self.strict_host("sess-1488w3")
        time.sleep(0.5)
        gets = [c["p"] for c in h.calls() if c["p"].startswith("/api/v1/agent/status")]
        self.assertTrue(any("after=" in p and "wait=25" in p for p in gets),
                        f"no status GET with after= and wait=25 (the host polls the status); status GETs: {gets[:4]}")

    def test_a_failing_status_read_does_not_eat_the_kick(self):
        h = self.strict_host("sess-1488w4")
        with open(os.path.join(h.ctrl, "state.json")) as f:
            msgs = json.load(f)["messages"]
        self.change(h, status_fail=True, messages=msgs + inbox_msgs(1, 5003))  # a kick while every status read errors
        time.sleep(1.2)
        self.change(h, status_fail=False, status="STATUS-AFTER-FAIL-1488", messages=msgs + inbox_msgs(2, 5003))
        out = h.until(["status"], "STATUS-AFTER-FAIL-1488", 3)
        self.assertIn("STATUS-AFTER-FAIL-1488", out, "after a failing status read the next kick did not read the status")


class StepsStayLive(MemBase):
    def test_datastash_step_is_not_answered_from_memory(self):
        h = Host(self, "sess-1488m6").start()
        self.ready(h)
        top = os.path.realpath(harness.tmpdir(self, prefix="mem-step-", dir=harness.CONF))
        root = os.path.join(top, "plugin")
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy(os.path.join(PLUGIN, "scripts", "hookc"), os.path.join(root, "scripts", "hookc"))
        shutil.copytree(os.path.join(PLUGIN, ".claude-plugin"), os.path.join(root, ".claude-plugin"))
        log = os.path.join(top, "full.log")
        with open(os.path.join(root, "scripts", "datastash"), "w") as f:
            f.write("import os, sys\nopen(os.environ['DS1488_LOG'], 'a').write(repr(sys.argv[1:]) + '\\n')\nprint('LIVE-STEP')\n")
        before = len(h.reads())
        p = subprocess.run([sys.executable, os.path.join(root, "scripts", "hookc"), "step", CARD, "runs"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=h.folder, timeout=30,
                           env=dict(os.environ, CLAUDE_CODE_SESSION_ID=h.sid, DS1488_LOG=log))
        self.assertIn(b"LIVE-STEP", p.stdout)
        with open(log) as f:
            self.assertEqual(f.read().strip().splitlines(), [repr(["step", CARD, "runs"])])
        self.assertEqual(len(h.reads()), before)  # the host was never asked, so it read nothing
        # and the host itself refuses to answer a step from memory
        ans = h.ask(["step", CARD, "runs"])
        self.assertNotIn(PT_STEP, ans.get("out") or "")


class NoHost(MemBase):
    """PM rulings 12-31 (lane 1 review): with no hook server, a session start never waits and a lookup still answers."""

    def plugin_copy(self, full_script):
        top = os.path.realpath(harness.tmpdir(self, prefix="mem-nohost-", dir=harness.CONF))
        root = os.path.join(top, "plugin")
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy(os.path.join(PLUGIN, "scripts", "hookc"), os.path.join(root, "scripts", "hookc"))
        shutil.copytree(os.path.join(PLUGIN, ".claude-plugin"), os.path.join(root, ".claude-plugin"))
        with open(os.path.join(root, "scripts", "datastash"), "w") as f:
            f.write(full_script)
        return top, root

    def test_session_start_never_blocks_when_there_is_no_memory(self):
        top, root = self.plugin_copy("import sys\nsys.exit(0)\n")
        inp = json.dumps({"session_id": "sess-1488n1", "hook_event_name": "SessionStart"}).encode()
        t = time.time()
        p = subprocess.run([sys.executable, os.path.join(root, "scripts", "hookc"), "session-start"], input=inp,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=top, timeout=30,
                           env=dict(os.environ, CLAUDE_PLUGIN_ROOT=root))
        took = time.time() - t
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(took, 0.2, f"`hookc session-start` with no host took {took:.2f} s: it must start the warm-up in the "
                                   "background and return within 200 ms")

    def test_mem_with_no_host_falls_back_to_one_live_read(self):
        log = "mem-nohost.log"
        live = json.dumps({"what": "status", "status": "LIVE-VALUE-1488", "calls": 1, "ms": 12.5, "age_s": 0})
        top, root = self.plugin_copy("import os, sys\nopen(os.environ['DS1488_LOG'], 'a').write(repr(sys.argv[1:]) + '\\n')\n"
                                     f"print({live!r})\n")
        logp = os.path.join(top, log)
        p = subprocess.run([sys.executable, os.path.join(root, "scripts", "hookc"), "mem", "status"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=top, timeout=30,
                           env=dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-1488n2", DS1488_LOG=logp,
                                    CLAUDE_PLUGIN_ROOT=root))
        self.assertEqual(p.returncode, 0, f"a dead or absent host is never a non-zero exit: {p.stdout!r}")
        got = line(p.stdout.decode())
        self.assertEqual(got.get("status"), "LIVE-VALUE-1488", f"no live value: {got!r}")
        self.assertEqual(got.get("calls"), 1)
        self.assertIn("ms", got)
        self.assertTrue(os.path.exists(logp), "the live read (the full command, `datastash mem status`) was never run")
        with open(logp) as f:
            self.assertEqual(f.read().strip().splitlines(), [repr(["mem", "status"])])


class StartBlock(MemBase):
    def test_the_dds_now_block_obeys_the_agents_start_cap(self):
        big = base_state(messages=inbox_msgs(500))
        a = Host(self, "sess-1488m7", agent={"start_cap": 4000}, state=big).start()
        b = Host(self, "sess-1488m8", agent={"start_cap": 0}, state=big).start()
        self.ready(a)
        self.ready(b)
        block = self.ask_ok(a, ["mem", "start"])["out"]
        self.assertIn("dds now", block)
        self.assertLessEqual(len(block), 4000, f"the block is {len(block)} chars, over its 4,000 cap")
        self.assertIn("500", block, "past the cap the block gives counts (500 unhandled)")
        self.assertEqual(self.ask_ok(b, ["mem", "start"])["out"].strip(), "", "start_cap 0 means no block")
        # the cap is the memory block's alone: another hook's output is the same for both agents
        self.assertEqual(a.tool("PostToolUse").get("out"), b.tool("PostToolUse").get("out"))


if __name__ == "__main__":
    unittest.main()
