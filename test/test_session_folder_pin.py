#!/usr/bin/env python3
"""Offline tests for XLI-668 (part B of XLI-664): a Claude Code session is the agent of the folder it started in.
- SessionStart records the start folder once per session id (session-start-<sid>.json, first wins) and once per Claude
  Code process (first wins), from the hook env's CLAUDE_PROJECT_DIR, never inp.cwd.
- Every call of the session (dds/datastash command, hooks, the connector's helper) sends that folder and the session id
  from the process's own record: never the cwd, CLAUDE_PROJECT_DIR, inp.cwd or a made-up CLAUDE_CODE_SESSION_ID.
- A Claude Code process above the call with no record (XPM 12-04): pinned once to the call's working folder, never refused.
- datastash's session_folder_mismatch answer is printed verbatim, once, no retry.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_session_folder_pin.py"""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_trees  # noqa: E402
import test_email_signin as tes  # noqa: E402  (the module, so its own tests are not collected here)
from test_email_signin import ACCESS, ds  # noqa: E402

SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"
SID2 = "7a7a7a7a-2b2b-4c4c-8d8d-9e9e9e9e9e9e"
MADE_UP = "made-up-session-0000-1111"
PROC = [4343, "start-P"]  # this file's Claude Code process (the shared fixture's session start is another one's)
INBOX = "/api/v1/agent/inbox"
MISMATCH = {"error": "session_folder_mismatch", "code": "session_folder_mismatch",
            "message": "Not done: this session is already another folder's agent. A session keeps the folder it started "
                       "in. To work as this folder's agent, start a new Claude Code session in it. Nothing changed."}


def no_host_facts(test):
    """XLI-1057: this computer's host and OS user cannot be read here (the lookups raise), so a folder call carries no
    DDS-Host / DDS-OS-User and these tests keep comparing the folder and session headers exactly, before and after
    1057. The facts themselves are pinned in test/test_xli963_6b_facts.py."""
    import getpass
    import pwd
    import socket
    from unittest import mock

    def fail(*_a, **_k):
        raise OSError("XLI-1057 test: no host or user here")
    for target, name in ((socket, "gethostname"), (pwd, "getpwuid"), (getpass, "getuser")):
        p = mock.patch.object(target, name, fail)
        p.start()
        test.addCleanup(p.stop)

    def forget():  # a per-process cached answer (only when the helper exists and is cached that way)
        clear = getattr(getattr(ds, "host_facts", None), "cache_clear", None)
        if callable(clear):
            clear()
    forget()
    test.addCleanup(forget)


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, timeout=30,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))


class Pin(tes.EmailSignIn):
    """XLI-664 / XLI-668: the session's start folder pin."""

    def setUp(self):
        super().setUp()
        ds.computer_cred = lambda: True  # this file covers the computer sign-in's headers
        no_host_facts(self)  # XLI-1057: the folder and session headers only (the facts: test_xli963_6b_facts.py)
        ds._FOLDER_KEYS.clear()
        self.addCleanup(ds._FOLDER_KEYS.clear)
        for k in ("_claude_chain", "_proc_cwd", "_helper_sleep", "HELPER_RECORD_WAIT", "login_token", "fleet_join"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.fleet_join = lambda: None
        ds._claude_chain = lambda: [list(PROC)]
        ds._proc_cwd = lambda pid: None  # the Claude Code process's own folder can't be read (each test sets it)
        self.A = os.path.realpath(self.folder)
        self.B = os.path.join(os.path.dirname(self.A), "other-app")
        os.makedirs(self.B, exist_ok=True)
        self.saved_env = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID")}
        self.addCleanup(self.put_env_back)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)

    def put_env_back(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def set_env(self, project=None, sid=None):
        for k, v in (("CLAUDE_PROJECT_DIR", project), ("CLAUDE_CODE_SESSION_ID", sid)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def start(self, sid=SID, project=None, cwd=None, source="startup"):
        """A real SessionStart hook: Claude Code sets CLAUDE_PROJECT_DIR in the hook env; inp.cwd is cwd."""
        self.set_env(project=project or self.A)
        self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "source": source,
                                 "cwd": cwd or project or self.A})
        self.set_env()

    def api(self, cwd=None, project=None, sid=SID, path=INBOX):
        """`datastash api GET` from a tool call of the session: (exit code, stderr, the calls it sent)."""
        self.set_env(project=project, sid=sid)
        os.chdir(cwd or self.A)
        self.answers.setdefault(path, (200, {"messages": [], "cursor": "0"}))
        n = len(self.calls)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ds.run_refusing(ds.cmd_api, ["GET", path])
        self.set_env()
        self.out = out.getvalue()
        return rc, err.getvalue(), [c for c in self.calls[n:] if c[1] == path]

    def sent(self, **kw):
        rc, err, calls = self.api(**kw)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(calls), 1)
        self.assertIsInstance(calls[0][2], ds.ComputerCall)
        return calls[0][2].headers

    def head(self, folder, sid=SID):
        return {"DDS-Folder": ds.folder_header_value(folder), "DDS-Session": sid}

    # --- every call of the session sends its start folder
    def test_cwd_B_sends_A(self):
        self.start()
        self.assertEqual(self.sent(cwd=self.B), self.head(self.A))

    def test_project_dir_B_sends_A(self):
        self.start()
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))

    def test_made_up_sid_ignored(self):
        self.start()
        self.assertEqual(self.sent(cwd=self.B, sid=MADE_UP), self.head(self.A))

    def test_unset_sid_uses_record(self):
        self.start()
        self.assertEqual(self.sent(cwd=self.B, sid=None), self.head(self.A))

    def test_hook_cwd_B_sends_A(self):
        self.start()
        inp = {"session_id": SID, "hook_event_name": "PreToolUse", "cwd": self.B}
        self.assertEqual(ds.ComputerCall(ds.project_of(inp), inp["session_id"]).headers, self.head(self.A))

    def test_helper_after_cd_sends_A(self):
        self.start()
        self.start(sid=SID2, project=self.B)  # a /clear after cd B: same process, new session id
        ds._proc_cwd = lambda pid: self.B
        ds.login_token = lambda *a, **k: ACCESS
        os.environ["CLAUDE_CODE_MCP_SERVER_URL"] = ds.CONNECTOR_URL
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_MCP_SERVER_URL", None)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_token(["--header"]), 0)
        self.assertEqual(json.loads(out.getvalue()), dict(self.head(self.A, SID2), Authorization="Bearer " + ACCESS))

    def test_second_sessionstart_keeps_A(self):
        self.start()
        self.start(project=self.B, source="compact")
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))

    def test_clear_after_cd_B_new_sid_still_A(self):
        self.start()
        self.start(sid=SID2, project=self.B, cwd=self.B, source="clear")
        self.assertEqual(self.sent(cwd=self.B, project=self.B, sid=SID2), self.head(self.A, SID2))

    def test_resume_in_B_keeps_A(self):
        self.start()
        ds._claude_chain = lambda: [[5555, "start-R"]]  # claude --resume SID typed in B: a new process
        self.start(project=self.B, cwd=self.B, source="resume")
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))

    def test_start_folder_from_project_dir_not_inp_cwd(self):
        self.start(project=self.A, cwd=self.B)
        rec = ds.read_json(ds.session_start_path(SID), {})
        self.assertEqual((rec["sid"], rec["folder"], rec["proc"]), (SID, self.A, PROC))
        self.assertEqual(oct(os.stat(ds.session_start_path(SID)).st_mode & 0o777), "0o600")
        self.assertEqual(self.sent(cwd=self.B), self.head(self.A))

    def test_subfolder_sends_A(self):
        self.start()
        sub = os.path.join(self.A, "src", "deep")
        os.makedirs(sub)
        self.assertEqual(self.sent(cwd=sub, project=sub), self.head(self.A))

    def test_worktree_session_unchanged(self):
        git("init", "-q", self.A)
        git("commit", "-q", "--allow-empty", "-m", "x", cwd=self.A)
        wt = os.path.join(os.path.dirname(self.A), "web-app-wt")
        git("worktree", "add", "-q", wt, cwd=self.A)
        self.start(project=wt)  # a session started in a worktree is its repo's agent, as today
        self.assertEqual(self.sent(cwd=wt, project=wt), self.head(self.A))
        self.assertEqual(self.sent(cwd=self.B), self.head(self.A))

    def test_upgrade_writes_once(self):
        """A session already running when this version came: only the per-process record its SessionStart wrote."""
        ds.note_session_folder({"session_id": SID, "cwd": self.A}, self.A)
        self.assertFalse(os.path.exists(ds.session_start_path(SID)))
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)
        ds.note_session_folder({"session_id": SID, "cwd": self.B}, self.B)  # the old record changes later
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)

    def test_no_record_is_never_refused_and_pins_the_cwd_once(self):
        """XPM 12-04 ruling: a session with no start record (started before the install; the Claude Code process's own
        folder unreadable) is pinned once to the folder the command works in (its cwd: Claude Code sets no
        CLAUDE_PROJECT_DIR for a tool call) and goes on; never the refusal line."""
        rc, err, calls = self.api(cwd=self.A)
        self.assertNotIn(ds.NO_START_FOLDER_LINE, err)
        self.assertEqual((rc, len(calls)), (0, 1), err)
        self.assertEqual(calls[0][2].headers, self.head(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))  # written once: a cd never moves it
        self.assertEqual(ds.NO_START_FOLDER_LINE, "Not done: datastash has no start folder for this session. Start a "
                                                  "new Claude Code session in the folder you want. Nothing changed.")

    def test_no_session_id_is_never_refused_and_pins_the_process_once(self):
        """The 1.0.115 e2e red: `env -i ... datastash dds list` under an outer Claude Code that has no record here (no
        session id passed on: a script, env -i, the Claude desktop app): the cwd folder, no session id, pinned once."""
        rc, err, calls = self.api(cwd=self.A, project=self.A, sid=None)
        self.assertEqual((rc, len(calls)), (0, 1), err)
        self.assertEqual(calls[0][2].headers, {"DDS-Folder": ds.folder_header_value(self.A)})
        self.assertEqual(self.sent(cwd=self.B, project=self.B, sid=None), {"DDS-Folder": ds.folder_header_value(self.A)})
        self.assertEqual(self.sent(cwd=self.B, sid=SID), self.head(self.A))  # its id, when it comes: the same folder
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)

    def test_another_processs_session_id_is_never_refused_and_never_taken(self):
        ds.ensure_dirs()
        ds.write_private(ds.session_start_path(MADE_UP), json.dumps({"sid": MADE_UP, "folder": self.B,
                                                                     "proc": [1, "other"]}))
        rc, err, calls = self.api(cwd=self.A, sid=MADE_UP)  # another process's record names nothing here
        self.assertEqual((rc, len(calls)), (0, 1), err)
        self.assertEqual(calls[0][2].headers, {"DDS-Folder": ds.folder_header_value(self.A)})
        self.assertEqual(ds.read_json(ds.session_start_path(MADE_UP), {})["folder"], self.B)

    def test_dds_list_with_no_record_runs_and_writes_the_record(self):
        seen = []

        def server(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            seen.append(key)
            if path == ds.MCP_PATH:
                wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
                text = json.dumps({"items": [{"workbookId": wb, "workbook_id": wb, "name": "Agents", "state": "active",
                                              "agent_workbook": True}], "cursor": None}) \
                    if body["params"]["name"] == "ledger_workbook_list" else json.dumps({"ok": True})
                return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
            return 200, "application/json", json.dumps({"rows": [], "more": False})
        self.addCleanup(setattr, ds, "http", ds.http)
        ds.http = server
        self.set_env(project=self.A)  # as the e2e's `env -i ... datastash dds list`: no session id
        os.chdir(self.A)
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = ds.run_refusing(ds.cmd_dds, ["list"])
        self.set_env()
        self.assertNotIn(ds.NO_START_FOLDER_LINE, err.getvalue())
        self.assertEqual(rc, 0, err.getvalue())
        self.assertTrue(seen)
        self.assertEqual({tuple(c.headers.items()) for c in seen}, {(("DDS-Folder", ds.folder_header_value(self.A)),)})
        self.assertEqual(ds.read_json(ds._process_start_path(PROC), {})["folder"], self.A)

    def test_no_record_in_a_folder_left_off_writes_nothing(self):
        ds.turn_off([self.A], "web-app")
        os.chdir(self.A)
        self.assertEqual(ds.session_pin({"sid": SID, "proc": list(PROC), "chain": [list(PROC)]}),
                         {"sid": None, "folder": self.A})
        self.assertFalse(os.path.exists(ds.session_start_path(SID)) or os.path.exists(ds._process_start_path(PROC)))

    def test_mid_session_upgrade_is_never_refused_and_pins_once(self):
        """An update landed in place in a running session (no restart, no new SessionStart, signed in later so no old
        record either): its first call pins the Claude Code process's own folder, once; never the refusal line."""
        ds._proc_cwd = lambda pid: self.A if pid == PROC[0] else None
        rc, err, calls = self.api(cwd=self.B, project=self.B)
        self.assertNotIn(ds.NO_START_FOLDER_LINE, err)
        self.assertEqual((rc, len(calls)), (0, 1), err)
        self.assertEqual(calls[0][2].headers, self.head(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)
        ds._proc_cwd = lambda pid: self.B  # written once: later calls never move it
        self.assertEqual(self.sent(cwd=self.B, project=self.B, sid=MADE_UP), self.head(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)

    def test_listener_with_no_start_folder_never_stops_or_waits_on_it(self):
        """668 ruling 3, with XPM's 12-04 ruling 1 (a missing record never refuses): a listener in a session with no
        start record is pinned once like any call and polls as that folder's agent at once (no wait before it)."""
        self.addCleanup(setattr, ds, "_session_pid", ds._session_pid)
        ds._session_pid = lambda: None
        slept = []

        class Stop(Exception):
            pass

        def sleep(secs, parent=None):
            slept.append((secs, len(self.calls)))
            raise Stop()
        self.addCleanup(setattr, ds, "_sleep", ds._sleep)
        ds._sleep = sleep
        os.chdir(self.A)
        n = len(self.calls)
        with redirect_stderr(io.StringIO()), self.assertRaises(Stop):
            ds.computer_listen({"session_id": SID, "cwd": self.A}, self.A, ds.this_session({"session_id": SID}))
        sent = [c[2].headers for c in self.calls[n:] if isinstance(c[2], ds.ComputerCall)]
        self.assertTrue(sent)
        self.assertGreater(slept[0][1], n)  # it polled before its first wait
        self.assertEqual({tuple(h.items()) for h in sent}, {(("DDS-Folder", ds.folder_header_value(self.A)),)})
        self.assertEqual(ds.read_json(ds._process_start_path(PROC), {})["folder"], self.A)

    def test_back_on_pins_the_running_session_at_once(self):
        ds.turn_off([self.A], "web-app")
        self.start()  # started in a folder left off: no start folder written
        self.assertFalse(os.path.exists(ds.session_start_path(SID)))
        self.set_env(project=self.A)
        _v, pid = self.prompt("put web-app back on datastash", sid=SID)
        self.check(pid)
        self.set_env()
        self.assertFalse(ds.is_off(self.A))
        self.assertEqual(ds.read_json(ds.session_start_path(SID), {})["folder"], self.A)
        self.assertEqual(self.sent(cwd=self.B, sid=SID), self.head(self.A))

    def test_every_in_session_call_has_session_header(self):
        self.start()
        for project, sid in ((self.A, SID), (self.B, None), (self.B, MADE_UP), (None, None), (self.A, "short")):
            self.assertEqual(ds.ComputerCall(project, sid).headers, self.head(self.A), (project, sid))

    def test_server_mismatch_printed_no_retry(self):
        self.start()
        self.answers[INBOX] = (403, MISMATCH)
        rc, _err, calls = self.api(cwd=self.B)
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2].headers, self.head(self.A))
        self.assertIn(json.dumps(MISMATCH["message"]), self.out)


class Lookups(Pin):
    """XLI-669 (part C of XLI-664): every local folder lookup follows the session's pinned start folder (session_here);
    with no Claude Code above the call (ruling 5) it is the real working folder's agent, never the person."""

    def setUp(self):
        super().setUp()
        for k in ("LOOKUPS_PATH", "_sleep", "_take_listener_lock", "_session_pid", "http"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.LOOKUPS_PATH = os.path.join(ds.CONF, "lookups.json")
        ds._session_pid = lambda: None
        self.locks = []

        def lock(s, sid):
            self.locks.append(s)
            return os.open(os.path.join(ds.CONF, f"lock-{len(self.locks)}"), os.O_CREAT | os.O_RDWR, 0o600)
        ds._take_listener_lock = lock

    def slug(self, folder):
        return ds.computer_agent(folder)["slug"]

    def detached(self):
        """No Claude Code process above the call: setsid, cron, a script or the person's own terminal."""
        ds._claude_chain = lambda: []

    def known(self, folder):
        """XLI-963 6a (C2): a folder a datastash session has run in: its folder agent's local listener state
        (agent-c-<hash>.json, written after the listener's first poll), so a detached call from it is not refused."""
        ds.ensure_dirs()
        ds.write_private(ds.state_path(self.slug(folder)), json.dumps({}))

    def listen(self, inp):
        """The listener's start, stopped at its first wait: (the local slug it listened as, the calls it sent)."""
        class Stop(Exception):
            pass

        def stop(secs, parent=None):
            raise Stop()
        ds._sleep = stop
        n = len(self.calls)
        with redirect_stderr(io.StringIO()):
            try:
                ds._listen_start(inp, None, None)
            except Stop:
                pass
        return self.locks, [c for c in self.calls[n:] if isinstance(c[2], ds.ComputerCall)]

    def test_outbox_slug_from_pinned_folder(self):
        self.start()
        inner = ds.http

        def down(method, path, key=None, **kw):
            if path == "/api/v1/agent/rows":
                self.calls.append((method, path, key, kw.get("body")))
                raise ds.urllib.error.URLError("offline")
            return inner(method, path, key=key, **kw)
        ds.http = down
        self.set_env(project=self.B, sid=SID)
        os.chdir(self.B)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            rc = ds.run_refusing(ds.cmd_api, ["POST", "/api/v1/agent/rows", '{"tab": "Notes", "rows": [{"a": 1}]}'])
        self.set_env()
        self.assertEqual(rc, 0)
        self.assertEqual(len(ds.outbox_entries(self.slug(self.A))), 1)
        self.assertEqual(ds.outbox_entries(self.slug(self.B)), [])

    def test_local_agent_record_from_pinned_folder(self):
        self.start()
        self.set_env(project=self.B, sid=SID)
        inp = {"session_id": SID, "hook_event_name": "PostToolUse", "tool_name": "Bash",
               "tool_input": {"command": "gh pr view 1"}, "cwd": self.B}
        self.assertEqual(os.path.realpath(ds.project_of(inp)), self.A)
        ds.lookup_hook(inp)
        self.set_env()
        self.assertEqual(ds.read_json(ds._lookup_folders_path(), {}), {self.slug(self.A): self.A})

    def test_listener_folder_pinned(self):
        self.start()
        self.set_env(project=self.B, sid=SID)
        os.chdir(self.B)
        locks, calls = self.listen({"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.B})
        self.set_env()
        self.assertEqual(locks, [self.slug(self.A)])
        self.assertTrue(calls)
        self.assertEqual({tuple(sorted(c[2].headers.items())) for c in calls}, {tuple(sorted(self.head(self.A).items()))})

    def test_listener_detached_never_person(self):
        self.start()
        self.detached()
        self.set_env(project=self.B, sid=SID)  # CLAUDE_PROJECT_DIR=B and the session's id: both ignored
        os.chdir(self.A)
        self.known(self.A)  # XLI-963 6a: a folder a session ran in (C2 refuses an unknown one)
        locks, calls = self.listen({"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.B})
        self.set_env()
        self.assertEqual(locks, [self.slug(self.A)])
        self.assertTrue(calls)
        self.assertEqual({tuple(c[2].headers.items()) for c in calls},
                         {(("DDS-Folder", ds.folder_header_value(self.A)),)})

    def test_detached_main_folder_sends_folder_not_person(self):
        self.detached()
        main = os.path.realpath(ds.MAIN_DIR)
        os.makedirs(main, exist_ok=True)
        self.assertIsNotNone(ds.main_root(main))
        self.assertEqual(ds.ComputerCall(main, SID).headers, {"DDS-Folder": ds.folder_header_value(main)})
        n = len(self.calls)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.api(cwd=main, sid=SID)  # the main folder never acts as an agent: refused here, nothing sent
        self.set_env()
        self.assertEqual(self.calls[n:], [])
        ds.ensure_dirs()  # the person's dds main mark on this session id: no live session above, so never the person
        ds.write_private(ds._main_mark_path(SID), "{}")
        self.known(self.A)  # XLI-963 6a: a folder a session ran in (C2 refuses an unknown one)
        self.assertEqual(self.sent(cwd=self.A, sid=SID), {"DDS-Folder": ds.folder_header_value(self.A)})

    def test_cron_like_call_sends_cwd_folder(self):
        self.start()
        self.detached()
        self.known(self.A)  # XLI-963 6a: both folders are ones a session ran in (C2 refuses an unknown one)
        self.known(self.B)
        self.assertEqual(self.sent(cwd=self.A, project=self.B, sid=SID), {"DDS-Folder": ds.folder_header_value(self.A)})
        self.assertEqual(self.sent(cwd=self.B, project=self.A, sid=None), {"DDS-Folder": ds.folder_header_value(self.B)})

    def test_named_folder_agent_lookup_keeps_its_folder(self):
        """668 review LOW: the "do K" checker's named folder agent is its recorded folder, no session, whatever runs it."""
        ds._note_lookup_folder(ds.computer_agent(self.B))
        ds.computer_workbook = lambda call: "wb-1"
        self.addCleanup(setattr, ds, "computer_workbook", ds.computer_workbook)
        for chain in ([list(PROC)], []):
            ds._claude_chain = lambda c=chain: c
            self.start() if chain else None
            got = ds.lookup_folder_agent(self.slug(self.B))
            self.assertEqual(got[1].headers, {"DDS-Folder": ds.folder_header_value(self.B)})

    def test_checker_carries_its_sessions_pin(self):
        """(b) the typed-proof checker runs detached (no Claude Code above it, started in the config folder): it works
        as the session that typed the line (its pinned folder and id; dds main stays the person's), never as its cwd."""
        self.start()
        self.set_env(project=self.B, sid=SID)
        os.chdir(self.B)
        self.addCleanup(setattr, ds, "spawn_detached", ds.spawn_detached)
        ds.spawn_detached = lambda argv, cwd: None
        shape = ds._Shape((SID, os.path.join(self.A, "t.jsonl"), "abcdef12-1111-0000-0000-000000000669"), self.B)
        self.assertTrue(ds.start_check(shape, "keep", "keep", {}))
        self.set_env()
        rec = ds.read_json(ds._pending_path(shape[2]), {})
        self.detached()
        os.chdir(ds.CONF)
        self.addCleanup(ds.carry_session, None)
        ds.carry_session(rec.get("session"))
        self.assertEqual(os.path.realpath(ds.session_here()), self.A)
        self.assertEqual(ds.ComputerCall(ds.session_here(), None).headers, self.head(self.A))
        main = os.path.realpath(ds.MAIN_DIR)
        os.makedirs(main, exist_ok=True)
        ds.carry_session({"sid": SID, "folder": main})
        self.assertEqual(ds.ComputerCall(main, None).headers, {})  # the main folder's session: the person, as in it
        ds.carry_session({"sid": "not a sid", "folder": "relative"})  # a bad record carries nothing (ruling 5)
        self.assertEqual(ds.ComputerCall(None, None).headers, {"DDS-Folder": ds.folder_header_value(ds.CONF)})

    def test_the_real_checker_carries_the_typed_lines_session(self):
        """669 review M1: the typed lines run through the real path: the prompt hook (in session SID, pinned to A, the
        hook env naming B) saves its record, then cmd_status_verify runs detached (no Claude Code above it, in the config
        folder). Every computer-sign-in call it sends is A's agent in session SID, never the config folder's."""
        ds.computer_cred = self.saved_files["computer_cred"]  # the real computer sign-in (as test_xli556)
        self.start()

        def typed(line):
            ds._claude_chain = lambda: [list(PROC)]
            self.set_env(project=self.B, sid=SID)
            os.chdir(self.B)
            _v, pid = self.prompt(line, sid=SID)
            self.set_env()
            self.assertEqual(ds.read_json(ds._pending_path(pid), {}).get("session"), {"sid": SID, "folder": self.A})
            self.detached()
            os.chdir(ds.CONF)
            n = len(self.calls)
            self.check(pid)
            self.assertEqual(ds._CARRIED, {})  # the checker clears what it carried
            return [c[2].headers for c in self.calls[n:] if isinstance(c[2], ds.ComputerCall)]
        typed(f"dds sync {tes.EMAIL}")
        sent = typed("dds sync 482913") + typed("dds sync")
        self.assertTrue(ds.computer_cred())
        self.assertTrue(sent)
        self.assertEqual([h for h in sent if h != self.head(self.A)], [])

    def test_no_site_left_outside_session_here(self):
        """Every CLAUDE_PROJECT_DIR read is in session_here, the SessionStart record, the connector helper, or a guard
        that refuses more (either folder off or private, a repo's own files); nothing else works a folder out from it."""
        import ast
        allowed = {"session_here", "_named_folder", "note_session_start", "on_session", "helper_computer_headers",
                   "off_here", "private_here", "private_helper_header", "_ds_inside"}
        reads = sorted({n.name for _path, tree in plugin_trees() for n in ast.walk(tree)
                        if isinstance(n, ast.FunctionDef)
                        for c in ast.walk(n) if isinstance(c, ast.Constant) and c.value == "CLAUDE_PROJECT_DIR"})
        self.assertEqual([r for r in reads if r not in allowed], [])
        self.assertIn("_named_folder", reads)


for _name in dir(tes.EmailSignIn):  # only this file's tests run here (the sign-in file runs its own)
    if _name.startswith("test_") and _name not in vars(Pin):
        setattr(Pin, _name, None)
for _name in dir(Pin):  # Lookups runs its own tests only (Pin's run once, above)
    if _name.startswith("test_") and _name not in vars(Lookups):
        setattr(Lookups, _name, None)


if __name__ == "__main__":
    unittest.main()
