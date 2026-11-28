#!/usr/bin/env python3
"""Offline tests for XLI-454 (plugin 1.0.50): what really keeps the datastash connector out of a signed-in session.
- A hand-configured MCP server at the connector's URL (user or local scope in ~/.claude.json, or a project .mcp.json)
  makes Claude Code 2.1.332 drop the plugin's connector. On a signed-in computer the plugin removes one it may remove
  (user or local scope, no headers of its own, ~/.claude.json this user's) with `claude mcp remove`; any other is named
  plainly with who can remove it. The agent's line never asks the person to sign in.
- A needs-auth mark older than 15 minutes is ignored by Claude Code: the session start no longer says the connector
  was skipped for one, and doctor shows it as a note with its age, not a problem.
- doctor runs the connector's helper the way Claude Code does and makes one real request: loads / refused / placeholder
  / timeout / no header, plus the mark's age and an unwritable cache. The header is never printed or returned.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli454.py"""
import io
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_install as ti  # noqa: E402
from test_install import ds  # noqa: E402
import harness  # noqa: E402

CACHE = os.path.join(ds.CLAUDE_DIR, ds.NEEDS_AUTH_CACHE)
PERSON_STEP = ("sign in again", "datastash sync", "/datastash:install", "ask the person to type", "/mcp to")
FAKE_TOKEN = "dsat_" + "Q" * 40


class Base(unittest.TestCase):
    def setUp(self):
        self.project = os.path.realpath(harness.tmpdir(self))
        self.addCleanup(self._drop, ds.CLAUDE_USER_CONFIG)
        self.addCleanup(self._drop, CACHE)
        self.addCleanup(self._drop, ds.DUP_REMOVED_PATH)  # XLI-455: the lasting removal records

    @staticmethod
    def _drop(p):
        if os.path.lexists(p):
            os.chmod(p, 0o600)
            os.unlink(p)

    def patch(self, name, value):
        old = getattr(ds, name)
        setattr(ds, name, value)
        self.addCleanup(setattr, ds, name, old)

    def user_config(self, user=None, local=None):
        cfg = {"projects": {self.project: {"mcpServers": local or {}}}}
        if user is not None:
            cfg["mcpServers"] = user
        with open(ds.CLAUDE_USER_CONFIG, "w") as f:
            json.dump(cfg, f)

    def fake_claude(self):
        """A stand-in for `claude mcp remove NAME -s SCOPE` (the harness refuses a real Claude Code run)."""
        d = harness.tmpdir(self)
        p = os.path.join(d, "fake-claude")
        with open(p, "w") as f:
            f.write("#!%s\nimport json, os, sys\n" % sys.executable +
                    "a = sys.argv[1:]\nassert a[:2] == ['mcp', 'remove'] and a[3] == '-s', a\n"
                    "p = os.path.join(os.environ['HOME'], '.claude.json')\nc = json.load(open(p))\n"
                    "if a[4] == 'user': c.get('mcpServers', {}).pop(a[2], None)\n"
                    "else: c['projects'][os.path.realpath(os.getcwd())]['mcpServers'].pop(a[2], None)\n"
                    "json.dump(c, open(p, 'w'))\n")
        os.chmod(p, 0o700)
        self.patch("shutil", type("S", (), {"which": staticmethod(lambda n: p if n == "claude" else None)}))
        return p

    def write_cache(self, age_s):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w") as f:
            json.dump({ds.CONNECTOR_SERVER_KEY: {"timestamp": int((time.time() - age_s) * 1000)}}, f)


SERVER = {"type": "http", "url": "https://getdatastash.com/mcp"}
OK_PROBE = {"helper": "real", "status": 200, "secs": 0.4, "why": ""}


class Duplicates(Base):
    def test_found_in_user_local_and_project_scope(self):
        self.user_config(user={"datastash": SERVER, "other": {"type": "http", "url": "https://example.com/mcp"}},
                         local={"ds2": {"type": "http", "url": "HTTPS://GetDatastash.com:443/mcp/"}})
        with open(os.path.join(self.project, ".mcp.json"), "w") as f:
            json.dump({"mcpServers": {"ds3": dict(SERVER, headers={"X": "y"})}}, f)
        got = {(d["name"], d["scope"], d["own_auth"]) for d in ds.duplicate_connectors(self.project)}
        self.assertEqual(got, {("datastash", "user", False), ("ds2", "local", False), ("ds3", "project", True)})

    def test_none_when_only_other_servers(self):
        self.user_config(user={"x": {"type": "http", "url": "https://getdatastash.com/api"}, "y": {"command": "datastash"}})
        self.assertEqual(ds.duplicate_connectors(self.project), [])

    def test_signed_in_removes_user_and_local_with_claude_mcp_remove(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER}, local={"ds2": SERVER})
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True, probe=lambda: OK_PROBE)
        self.assertEqual(sorted(d["name"] for d in removed), ["datastash", "ds2"])
        self.assertEqual(left, [])
        self.assertEqual(ds.duplicate_connectors(self.project), [])
        line = ds.duplicate_ai_line(removed, left)
        self.assertIn("this computer IS signed in", line)
        self.assertIn("fresh session", line)
        for p in PERSON_STEP:
            self.assertNotIn(p, line)

    def test_not_signed_in_leaves_it(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        self.assertEqual(ds.remove_duplicate_connectors(self.project, signed=False), ([], []))
        self.assertEqual(len(ds.duplicate_connectors(self.project)), 1)

    def test_own_headers_project_and_unwritable_are_named_with_their_fix(self):
        self.fake_claude()
        self.user_config(user={"datastash": dict(SERVER, headersHelper="x")})
        with open(os.path.join(self.project, ".mcp.json"), "w") as f:
            json.dump({"mcpServers": {"ds3": SERVER}}, f)
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True)
        self.assertEqual(removed, [])
        whys = {d["name"]: d["why"] for d in left}
        self.assertIn("headers of its own", whys["datastash"])
        self.assertIn(".mcp.json", whys["ds3"])
        line = ds.duplicate_ai_line(removed, left)
        self.assertIn("claude mcp remove datastash -s user", line)
        self.assertIn("claude mcp remove ds3 -s project", line)
        self.assertIn("never ask the person to sign in", line)

    def test_a_read_only_user_config_is_said_plainly(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        os.chmod(ds.CLAUDE_USER_CONFIG, 0o400)
        removed, left = ds.remove_duplicate_connectors(self.project, signed=True)
        self.assertEqual(removed, [])
        self.assertIn("read-only", left[0]["why"])
        self.assertEqual(len(ds.duplicate_connectors(self.project)), 1)


class Doctor(Base):
    def lines(self, probe, signed=True):
        return ds.doctor_probe_lines(signed=signed, project=self.project, probe=lambda: probe)

    def test_loads(self):
        got = self.lines({"helper": "real", "status": 200, "secs": 0.4, "why": ""})
        self.assertEqual(got[-1][0], "ok")
        self.assertIn("loads", got[-1][1])

    def test_refused(self):
        got = self.lines({"helper": "real", "status": 401, "secs": 0.4, "why": ""})
        self.assertEqual(got[-1][0], "problem")
        self.assertIn("refused (401)", got[-1][1])

    def test_placeholder_says_why(self):
        self.patch("read_json", lambda p, d: {"store": "keychain"} if p == ds.LOGIN_FILE else d)
        self.patch("sys", type("S", (), {"platform": "linux", "executable": sys.executable}))
        got = self.lines({"helper": "placeholder", "status": None, "secs": 3.0, "why": ""})
        self.assertEqual(got[-1][0], "problem")
        self.assertIn("placeholder", got[-1][1])
        self.assertIn("DBUS_SESSION_BUS_ADDRESS", got[-1][1])

    def test_timeout(self):
        got = self.lines({"helper": "timeout", "status": None, "secs": 10.0, "why": ""})
        self.assertIn("longer than Claude Code's 10 s", got[-1][1])

    def test_not_signed_in_runs_no_helper(self):
        def boom():
            raise AssertionError("helper run while not signed in")
        self.assertEqual(ds.doctor_probe_lines(signed=False, project=self.project, probe=boom), [])

    def test_mark_age_and_unwritable_cache(self):
        self.write_cache(21 * 3600)
        os.chmod(CACHE, 0o400)
        got = self.lines({"helper": "real", "status": 200, "secs": 0.4, "why": ""})
        text = " ".join(t for _k, t in got)
        self.assertIn("21 h 0 min old (older than 15 minutes, so Claude Code ignores it)", text)
        self.assertIn("not writable by this user", text)
        self.assertFalse([k for k, t in got if k == "problem"])

    def test_a_fresh_mark_is_a_problem(self):
        self.write_cache(60)
        got = self.lines({"helper": "real", "status": 200, "secs": 0.4, "why": ""})
        self.assertIn("problem", [k for k, t in got if "needs-auth mark" in t])

    def test_old_mark_in_doctor_connector_lines_is_a_note(self):
        self.write_cache(21 * 3600)
        got = ds.doctor_connector_lines(signed=True)
        self.assertEqual(got[0][0], "note")
        self.assertIn("Claude Code ignores it after 15 minutes", got[0][1])

    def test_duplicate_is_removed_in_doctor(self):
        self.fake_claude()
        self.user_config(user={"datastash": SERVER})
        got = self.lines({"helper": "real", "status": 200, "secs": 0.4, "why": ""})
        self.assertEqual(got[0][0], "problem")
        self.assertEqual(got[1][0], "fixed")
        self.assertEqual(ds.duplicate_connectors(self.project), [])


class Probe(Base):
    def test_the_header_is_never_returned_or_printed(self):
        seen = {}

        def fake_run(argv, **k):
            seen["argv"], seen["env"] = argv, k["env"]
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(
                {"Authorization": "Bearer " + FAKE_TOKEN}).encode(), stderr=b"")

        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return b"{}"

        def fake_open(req, timeout):
            seen["auth"] = req.get_header("Authorization")
            seen["url"] = req.full_url
            return Resp()
        self.patch("subprocess", type("P", (), {"run": staticmethod(fake_run), "TimeoutExpired": subprocess.TimeoutExpired,
                                                "SubprocessError": subprocess.SubprocessError,
                                                "DEVNULL": subprocess.DEVNULL, "PIPE": subprocess.PIPE}))
        self.patch("_opener", type("O", (), {"open": staticmethod(fake_open)}))
        os.environ["DATASTASH_NO_NETWORK"] = "0"
        try:
            res = ds.probe_connector()
        finally:
            os.environ["DATASTASH_NO_NETWORK"] = "1"
        self.assertEqual(res["helper"], "real")
        self.assertEqual(res["status"], 200)
        self.assertNotIn(FAKE_TOKEN, json.dumps(res))
        self.assertEqual(seen["argv"][-2:], ["token", "--header"])
        self.assertEqual(seen["env"]["CLAUDE_CODE_MCP_SERVER_URL"], ds.CONNECTOR_URL)
        self.assertEqual(seen["env"]["CLAUDE_CODE_MCP_SERVER_NAME"], ds.CONNECTOR_SERVER_KEY)
        self.assertEqual(seen["url"], ds.CONNECTOR_URL)
        self.assertEqual(seen["auth"], "Bearer " + FAKE_TOKEN)
        with redirect_stdout(io.StringIO()) as out:
            for k, t in ds.doctor_probe_lines(signed=True, project=self.project, probe=lambda: res):
                print(k, t)
        self.assertNotIn(FAKE_TOKEN, out.getvalue())

    def test_real_helper_signed_out_gives_no_header(self):
        res = ds.probe_connector()  # the plugin's own helper, run as Claude Code runs it; nothing signed in here
        self.assertIn(res["helper"], ("none", "placeholder"))
        self.assertIsNone(res["status"])


class SessionStart(ti.Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: os.path.exists(CACHE) and os.unlink(CACHE))
        self.addCleanup(lambda: os.path.exists(ds.CLAUDE_USER_CONFIG) and os.unlink(ds.CLAUDE_USER_CONFIG))
        real = ds.login_present
        ds.login_present = lambda: True
        self.addCleanup(setattr, ds, "login_present", real)

    def start(self):
        v = self.hook(ds.cmd_check, {"session_id": "s1", "hook_event_name": "SessionStart", "cwd": self.folder}) or {}
        return json.dumps(v)

    def test_an_old_mark_is_removed_without_a_skipped_note(self):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w") as f:
            json.dump({ds.CONNECTOR_SERVER_KEY: {"timestamp": int((time.time() - 21 * 3600) * 1000)}}, f)
        out = self.start()
        self.assertNotIn("Claude Code skipped the connector", out)
        with open(CACHE) as f:
            self.assertEqual(json.load(f), {})

    def test_a_duplicate_gives_the_agent_one_plain_line(self):
        with open(ds.CLAUDE_USER_CONFIG, "w") as f:
            json.dump({"mcpServers": {"datastash": dict(SERVER, headers={"Authorization": "x"})}}, f)
        out = self.start()
        self.assertIn("configured by hand", out)
        self.assertIn("claude mcp remove datastash -s user", out)
        self.assertNotIn("sign in again", out)


if __name__ == "__main__":
    unittest.main()
