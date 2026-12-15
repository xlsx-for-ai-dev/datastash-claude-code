#!/usr/bin/env python3
"""Offline tests for XLI-1057 (XLI-963 part 6b, slice A): the plugin sends DDS-Host and DDS-OS-User on the folder call.
- Every call that carries DDS-Folder (an in-session call, a detached call, a kept write's replay as a FolderCall, the
  connector's headers helper) also carries DDS-Host (the short host name: socket.gethostname() cut at the first ".", or
  on macOS the LocalHostName lookup; a dotted-IP host name is left out) and DDS-OS-User (the OS user of the effective
  uid), each percent-encoded as DDS-Folder is (urllib.parse.quote, safe "-_.!~*'()": a comma goes as %2C).
- A host of more than 255 or a user of more than 64 UTF-16 units is left out; the call still goes. Any error in the
  lookups (one that raises, a name that is not UTF-8) leaves both out; the call still goes.
- Guards (green before and after): a SessionCall, the in-session main-folder call ({} headers) and a key-mode call
  carry neither; after a run no file under the test's throwaway folders (STATE, CONF, the agent logs) holds either value.
Headers are read where http() puts them on the wire (urllib's Request, through a fake opener), and in the helper's
printed JSON. The lookups are mocked with made-up, distinctive values (socket.gethostname, pwd.getpwuid,
getpass.getuser, and the LocalHostName lookup through subprocess.run / check_output on a mocked darwin platform).
The helper may be cached per process: the tests clear it with host_facts.cache_clear() when host_facts has one
(functools.lru_cache / functools.cache); nothing here depends on which file host_facts lives in.
A missing feature fails by assertion (a header absent), never an import error.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli963_6b_facts.py"""
import getpass
import io
import json
import os
import pwd
import socket
import subprocess
import sys
import types
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_session_folder_pin as tsp  # noqa: E402  (the module, so its own tests are not collected here)
from test_email_signin import ACCESS, ds  # noqa: E402
from test_install import KEY  # noqa: E402

REAL_HTTP = ds.http  # before any test's setUp swaps in the fake

SID, INBOX = tsp.SID, tsp.INBOX
ROWS = "/api/v1/agent/rows"
HOST, OS_USER, FOLDER = "dds-host", "dds-os-user", "dds-folder"
# made-up, distinctive values (never this computer's own): the host name has a domain the plugin cuts off
FULL_HOST, SHORT_HOST, USER = "qx7-quokka-box.corp.example.invalid", "qx7-quokka-box", "u_wombat.93"
MAC_HOST, MAC_NET_HOST = "Quokka-Mac-Local", "dhcp-77-zz.isp.example.invalid"


def enc(v):
    """DDS-Folder's encoding (encodeURIComponent): what the server's decodeURIComponent gives back exactly."""
    return urllib.parse.quote(v, safe="-_.!~*'()")


def lower(head):
    return {k.lower(): v for k, v in head.items()}


class Reply:
    def __init__(self, status, body):
        self.status, self.headers, self._body = status, {"Content-Type": "application/json"}, body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class Wire:
    """A stand-in for the plugin's urllib opener: records every request http() builds (path, lowercased headers)."""

    def __init__(self, answers):
        self.sent, self.answers = [], answers

    def open(self, req, timeout=None):
        path = urllib.parse.urlsplit(req.full_url).path
        self.sent.append((req.get_method(), path, lower(dict(req.header_items()))))
        status, body = self.answers.get(path, (200, {"ok": True}))
        return Reply(status, json.dumps(body).encode())


class Facts(tsp.Lookups):
    """The session pin fixture (one Claude Code process, a computer sign-in, folders A and B), with the host and user
    lookups mocked and http() run for real down to a fake opener."""

    def setUp(self):
        super().setUp()
        self.hostname, self.username, self.mac_name = FULL_HOST, USER, MAC_HOST
        for target, fake in ((socket, "gethostname"), (pwd, "getpwuid"), (getpass, "getuser")):
            p = mock.patch.object(target, fake, getattr(self, "_fake_" + fake))
            p.start()
            self.addCleanup(p.stop)
        real_run, real_out = subprocess.run, subprocess.check_output
        for name, real in (("run", real_run), ("check_output", real_out)):
            p = mock.patch.object(subprocess, name, self._scutil(name, real))
            p.start()
            self.addCleanup(p.stop)
        self.reset_facts()
        self.addCleanup(self.reset_facts)
        for k in ("_opener", "login_token"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.login_token = lambda *a, **k: ACCESS

    # --- the mocked lookups (a value that is an exception is raised)
    def _give(self, v):
        if isinstance(v, BaseException):
            raise v
        return v

    def _fake_gethostname(self):
        return self._give(self.hostname)

    def _fake_getpwuid(self, _uid):
        return types.SimpleNamespace(pw_name=self._give(self.username))

    def _fake_getuser(self):
        return self._give(self.username)

    def _scutil(self, name, real):
        """subprocess.run / check_output: `scutil --get LocalHostName` answers the mocked Mac name; all else is real."""
        def fake(args, *a, **k):
            argv = args.split() if isinstance(args, str) else [str(x) for x in args]
            if argv and os.path.basename(argv[0]) == "scutil":
                out = self.mac_name + "\n"
                out = out if k.get("text") or k.get("universal_newlines") or k.get("encoding") else out.encode()
                if name == "check_output":
                    return out
                return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="" if isinstance(out, str) else b"")
            return real(args, *a, **k)
        return fake

    def reset_facts(self):
        """Forget a per-process cached answer (only when the helper exists and is cached that way)."""
        clear = getattr(getattr(ds, "host_facts", None), "cache_clear", None)
        if callable(clear):
            clear()

    def facts(self, host=FULL_HOST, user=USER):
        self.hostname, self.username = host, user
        self.reset_facts()

    # --- what goes on the wire
    def wire(self):
        """http() runs for real (its own headers, the sign-in's token, the call's headers) down to a fake opener."""
        w = Wire(self.answers)
        ds._opener = w
        ds.http = REAL_HTTP
        os.environ.pop("DATASTASH_NO_NETWORK", None)
        self.addCleanup(os.environ.__setitem__, "DATASTASH_NO_NETWORK", "1")
        return w

    def api_wire(self, cwd, sid=SID, project=None, path=INBOX):
        """`datastash api GET path` from cwd, run to the wire: the headers of its one call to path."""
        w = self.wire()
        self.set_env(project=project, sid=sid)
        os.chdir(cwd)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = ds.run_refusing(ds.cmd_api, ["GET", path])
        self.set_env()
        self.assertEqual(rc, 0, err.getvalue())
        got = [h for _m, p, h in w.sent if p == path]
        self.assertEqual(len(got), 1, w.sent)
        return got[0]

    def assert_facts(self, head, host=SHORT_HOST, user=USER, where=""):
        head = lower(head)
        self.assertIn(FOLDER, head, where)
        self.assertEqual((head.get(HOST), head.get(OS_USER)), (enc(host), enc(user)),
                         f"{where}: the folder call does not carry DDS-Host / DDS-OS-User")

    def assert_none(self, head, where=""):
        head = lower(head)
        self.assertEqual([k for k in (HOST, OS_USER) if k in head], [], where)

    def helper_head(self):
        """The connector's headers helper (`datastash token --header`), its printed JSON."""
        os.environ["CLAUDE_CODE_MCP_SERVER_URL"] = ds.CONNECTOR_URL
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_MCP_SERVER_URL", None)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_token(["--header"]), 0)
        return json.loads(out.getvalue())

    def replay_head(self):
        """A kept write of A's folder agent, replayed (a FolderCall) from a session in B: its one call's headers."""
        s = self.slug(self.A)
        ds.outbox_put(s, "POST", ROWS, {"tab": "Notes", "rows": [{"a": 1}], "idempotency_key": "k-1057"}, "offline",
                      folder=self.A)
        w = self.wire()
        with redirect_stderr(io.StringIO()):
            got = ds.outbox_send(s)
        self.assertEqual(got["sent"], 1)
        sent = [h for _m, p, h in w.sent if p == ROWS]
        self.assertEqual(len(sent), 1, w.sent)
        return sent[0]

    # --- F1: the folder call carries both facts
    def test_F1_in_session_call_carries_short_host_and_os_user(self):
        self.start()
        head = self.api_wire(cwd=self.B)
        self.assertEqual(urllib.parse.unquote(lower(head)[FOLDER]), self.A)
        self.assertEqual(lower(head).get("dds-session"), SID)
        self.assert_facts(head, where="in-session call")

    def test_F1_detached_call_carries_them(self):
        self.detached()
        self.known(self.A)
        self.assert_facts(self.api_wire(cwd=self.A, sid=None), where="detached call")

    def test_F1_detached_main_folder_call_carries_them(self):
        """Ruling 8: every call with DDS-Folder, the detached main-folder call included (the same account's agent)."""
        self.detached()
        main = os.path.realpath(ds.MAIN_DIR)
        os.makedirs(main, exist_ok=True)
        self.assert_facts(ds.ComputerCall(main, SID).headers, where="detached main-folder call")

    def test_F1_outbox_replay_carries_them(self):
        self.start()
        self.assert_facts(self.replay_head(), where="FolderCall replay")
        self.assert_facts(ds.FolderCall(self.A).headers, where="FolderCall")

    def test_F1_connector_helper_output_carries_them(self):
        self.start()
        head = self.helper_head()
        self.assertEqual(lower(head).get("authorization"), "Bearer " + ACCESS)
        self.assert_facts(head, where="token --header")

    def test_F1_darwin_host_is_the_local_host_name(self):
        """Ruling 9: on macOS the host is `scutil --get LocalHostName`, never the network-given gethostname()."""
        self.detached()
        self.known(self.A)
        self.facts(host=MAC_NET_HOST)
        with mock.patch.object(sys, "platform", "darwin"):
            head = ds.ComputerCall(self.A, None).headers
        self.assert_facts(head, host=MAC_HOST, where="darwin")

    def test_F1_dotted_ip_host_is_left_out(self):
        self.detached()
        self.known(self.A)
        self.facts(host="10.20.30.40")
        head = lower(self.api_wire(cwd=self.A, sid=None))
        self.assertNotIn(HOST, head, "a dotted-IP host name is left out, never cut to its first number")
        self.assertEqual(head.get(OS_USER), enc(USER), "the user is still sent")

    # --- F2 (guard): calls without DDS-Folder carry neither
    def test_F2_session_call_main_folder_and_key_mode_carry_neither(self):
        w = self.wire()
        ds.http("POST", ds.MAIN_SESSION_PATH, key=ds.SessionCall(SID), body={})
        ds.http("GET", INBOX, key=KEY)  # a key-mode call: the agent's own key
        main = os.path.realpath(ds.MAIN_DIR)
        os.makedirs(main, exist_ok=True)
        self.detached()
        self.addCleanup(ds.carry_session, None)
        ds.carry_session({"sid": SID, "folder": main})  # the in-session main-folder call: the person's ({} headers)
        call = ds.ComputerCall(main, None)
        self.assertEqual(call.headers, {})
        ds.http("GET", INBOX, key=call)
        self.assertEqual(len(w.sent), 3, w.sent)
        for _m, path, head in w.sent:
            self.assertNotIn(FOLDER, head, path)
            self.assert_none(head, path)

    # --- F3: a comma and non-ASCII are percent-encoded and decode back exactly
    def test_F3_comma_and_non_ascii_round_trip(self):
        host, user = "box,ünï-7", "ana,lyst-é"
        self.facts(host=host + ".lan", user=user)
        self.detached()
        self.known(self.A)
        head = lower(self.api_wire(cwd=self.A, sid=None))
        for k, want in ((HOST, host), (OS_USER, user)):
            self.assertIn(k, head, f"{k} not sent")
            self.assertNotIn(",", head[k], "a raw comma: the server reads a joined header and drops the fact")
            self.assertTrue(head[k].isascii(), head[k])
            self.assertEqual(urllib.parse.unquote(head[k]), want)

    # --- F4: the server's limits (UTF-16 units), the call goes either way
    def test_F4_boundary_255_host_64_user_sent_256_65_left_out(self):
        self.detached()
        self.known(self.A)
        astral = "\U0001d525"  # one code point, two UTF-16 units (the server's .length)
        for host, user, sent in (("h" * 255, "u" * 64, True), (astral * 127 + "h", "u" * 63 + "é", True),
                                 ("h" * 256, "u" * 65, False), (astral * 128, astral * 32 + "u", False)):
            self.facts(host=host, user=user)
            head = lower(self.api_wire(cwd=self.A, sid=None))
            self.assertIn(FOLDER, head)
            if sent:
                self.assertEqual((head.get(HOST), head.get(OS_USER)), (enc(host), enc(user)), len(host))
            else:
                self.assert_none(head, f"host {len(host)} / user {len(user)} code points")

    # --- F4b: the helper never raises
    def test_F4b_a_failing_lookup_leaves_both_out_and_the_call_goes(self):
        self.detached()
        self.known(self.A)
        for host, user in ((OSError("no host name"), USER), (FULL_HOST, KeyError("no passwd entry")),
                           ("box\udcff.lan", USER), (FULL_HOST, "ana\udce9")):
            self.facts(host=host, user=user)
            head = self.api_wire(cwd=self.A, sid=None)
            self.assertEqual(urllib.parse.unquote(lower(head)[FOLDER]), self.A)
            self.assert_none(head, repr((host, user)))

    # --- F5 (guard): never written down
    def test_F5_no_file_holds_either_value(self):
        self.start()
        self.api_wire(cwd=self.B)
        self.helper_head()
        self.replay_head()
        self.set_env(sid=SID)
        self.wire()
        self.listen({"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.A})
        self.set_env()
        self.detached()
        self.known(self.A)
        self.api_wire(cwd=self.A, sid=None)
        needles = {v.encode() for v in (SHORT_HOST, USER, enc(SHORT_HOST), enc(USER))}
        roots = sorted({os.path.realpath(p) for p in (ds.CONF, ds.STATE, harness.ROOT)})
        seen, found = 0, []
        for root in roots:
            for d, _dirs, files in os.walk(root):
                for f in files:
                    p = os.path.join(d, f)
                    try:
                        with open(p, "rb") as fh:
                            data = fh.read()
                    except OSError:
                        continue
                    seen += 1
                    found += [(p, n) for n in needles if n in data]
        self.assertTrue(seen)
        self.assertEqual(found, [])


for _name in dir(Facts):  # only this file's tests run here (the fixture files run theirs)
    if _name.startswith("test_") and _name not in vars(Facts):
        setattr(Facts, _name, None)


if __name__ == "__main__":
    unittest.main()
