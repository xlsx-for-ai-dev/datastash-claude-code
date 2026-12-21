#!/usr/bin/env python3
"""Offline tests for XLI-556 part 1 (plugin 1.0.97): the computer's one sign-in (server XLI-547 and XLI-548).
- Sign-in by the emailed code (dds sync EMAIL, then dds sync CODE) or by a fleet key makes the computer credential.
- One credential per computer: every new sign-in names the computer's earlier sign-in (previous_refresh_token), the
  current one or the one kept when datastash signed this computer out; new tokens given in place are kept.
- Headers on every call: the dds command, the connector's helper and the listener send the sign-in plus DDS-Folder (the
  folder, a git repo's main checkout root for its subfolders and worktrees) and DDS-Session; the person's "datastash main"
  folder sends no folder header.
- A restart between the email and the code finishes the sign-in with the same code, as the computer credential.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli556.py"""
import io
import json
import os
import subprocess
import sys
import unittest
import urllib.parse
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as tes  # noqa: E402  (the modules, so their own tests are not collected here)
import test_fleet_key as tfk  # noqa: E402
import test_xli511 as t511  # noqa: E402
from test_email_signin import ACCESS, EMAIL, GRANT, LOGIN_ANSWER, REFRESH, ds  # noqa: E402

WB_OLD = "5a5a5a5a-6b6b-4c7c-8d8d-9e9e9e9e9e9e"

REAL_HTTP = ds.http  # before any Base.setUp replaces it
SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"


def no_facts(head):
    """XLI-1057: a folder call's headers without DDS-Host / DDS-OS-User (pinned in test/test_xli963_6b_facts.py)."""
    return {k: v for k, v in head.items() if k not in ("DDS-Host", "DDS-OS-User")}
NEW_REFRESH, NEW_ACCESS = "dsrt_" + "n" * 40, "dsat_" + "m" * 40


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid"))


class _Resp:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, text):
        self.text = text

    def read(self):
        return self.text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Computer(tes.EmailSignIn):
    def setUp(self):
        super().setUp()
        self.saved_files.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds._FOLDER_KEYS.clear()
        ds.computer_cred = self.saved_files["computer_cred"]  # this file covers the computer credential itself
        self.session_started(sid=SID)  # XLI-668: these tests' Claude Code session SID started in the folder

    def token_bodies(self):
        return [c[3] for c in self.calls if c[1] == ds.DEVICE_TOKEN_PATH]

    # --- sign-in by the emailed code
    def test_the_emailed_code_signs_the_computer_in_once_as_the_computer_credential(self):
        self.assertFalse(ds.computer_cred())
        self.signed_in_by_code()
        self.assertTrue(ds.computer_cred())
        self.assertEqual(self.token_bodies(), [{"device_code": tes.WAITING}])  # a new computer: no earlier sign-in
        self.assertEqual(ds.refresh_token(), REFRESH)
        self.assertEqual(ds.read_answer_key(), (LOGIN_ANSWER, GRANT))

    def test_a_computer_datastash_signed_out_names_its_earlier_sign_in_and_keeps_one(self):
        self.signed_in_by_code()
        ds._forget_login()  # datastash refused the refresh: this computer is signed out
        self.assertFalse(ds.login_present() or ds.computer_cred())
        self.assertEqual(ds.previous_refresh(), REFRESH)
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": NEW_ACCESS, "refresh_token": NEW_REFRESH,
                                                    "expires_in": 900, "answer_key": LOGIN_ANSWER, "grant_id": GRANT})
        n = len(self.calls)
        _v, pid = self.prompt(f"dds sync {EMAIL}", sid="s2")
        self.check(pid)
        _v, pid = self.prompt("dds sync 482913", sid="s2")
        self.check(pid)
        token = [c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_TOKEN_PATH]
        self.assertEqual(token, [{"device_code": tes.WAITING, "previous_refresh_token": REFRESH}])
        self.assertTrue(ds.computer_cred())
        self.assertEqual(ds.refresh_token(), NEW_REFRESH)
        self.assertFalse(os.path.exists(ds.LOGIN_PREVIOUS_FILE))  # named once; the new sign-in is the one kept

    def test_new_tokens_for_this_computers_own_sign_in_are_kept_in_place(self):
        self.signed_in_by_code()
        lid = ds.read_json(ds.LOGIN_FILE, {}).get("login_id")
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": NEW_ACCESS, "refresh_token": NEW_REFRESH,
                                                    "expires_in": 900, "answer_key": LOGIN_ANSWER, "grant_id": GRANT})
        n = len(self.calls)
        self.assertEqual(ds._pick_up_login(tes.WAITING), "same")
        self.assertEqual([c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_TOKEN_PATH],
                         [{"device_code": tes.WAITING, "previous_refresh_token": REFRESH}])
        self.assertEqual(ds.refresh_token(), NEW_REFRESH)  # the earlier tokens stopped at datastash: the new ones kept
        self.assertNotIn(ds.DEVICE_LOGOUT_PATH, [c[1] for c in self.calls[n:]])  # never signs its own sign-in out
        self.assertTrue(ds.computer_cred())
        self.assertNotEqual(ds.read_json(ds.LOGIN_FILE, {}).get("login_id"), lid)

    def test_a_rotated_refresh_keeps_the_computer_credential(self):
        self.signed_in_by_code()
        self.assertTrue(ds._store_refresh(NEW_REFRESH))
        self.assertTrue(ds.computer_cred())
        self.assertEqual(ds.refresh_token(), NEW_REFRESH)

    # --- restart in the middle of the sign-in
    def test_a_restart_between_the_email_and_the_code_finishes_with_the_same_code(self):
        _v, pid = self.prompt(f"dds sync {EMAIL}", sid="s1")
        self.check(pid)
        self.stop("s1")
        _v, pid = self.prompt("dds sync 482913", sid="s9")  # a new session after the restart
        self.check(pid)
        self.assertEqual(self.paths().count(ds.EMAIL_START_PATH), 1)  # one code only
        self.assertEqual(self.paths().count(ds.DEVICE_TOKEN_PATH), 1)
        self.assertTrue(ds.computer_cred())
        self.assertIsNone(ds._open_code_req("s9"))

    # --- the folder and session headers
    def call_api(self, here, sid=SID, path="/api/v1/agent/inbox"):
        os.environ["CLAUDE_PROJECT_DIR"], os.environ["CLAUDE_CODE_SESSION_ID"] = here, sid
        self.addCleanup(os.environ.pop, "CLAUDE_PROJECT_DIR", None)
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_SESSION_ID", None)
        self.answers[path] = (200, {"messages": [], "cursor": "0"})
        n = len(self.calls)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ds.cmd_api(["GET", path]), 0)
        return [c for c in self.calls[n:] if c[1] == path][-1]

    def test_the_dds_command_sends_the_sign_in_with_the_folder_and_session(self):
        self.signed_in_by_code()
        _m, _p, cred, _b = self.call_api(self.folder)
        self.assertIsInstance(cred, ds.ComputerCall)
        self.assertEqual(no_facts(cred.headers), {"DDS-Folder": urllib.parse.quote(os.path.realpath(self.folder),
                                                                                   safe="-_.!~*'()"), "DDS-Session": SID})

    def test_a_git_subfolder_and_a_worktree_are_the_repos_agent_and_a_plain_subfolder_is_its_own(self):
        repo = os.path.realpath(self.folder)
        git("init", "-q", repo)
        git("commit", "-q", "--allow-empty", "-m", "x", cwd=repo)
        sub = os.path.join(repo, "src", "deep")
        os.makedirs(sub)
        wt = os.path.join(os.path.dirname(repo), "web-app-wt")
        git("worktree", "add", "-q", wt, cwd=repo)
        plain = os.path.join(os.path.dirname(repo), "notes", "drafts")
        os.makedirs(plain)
        self.assertEqual(ds.folder_key(sub), repo)
        self.assertEqual(ds.folder_key(wt), repo)
        self.assertEqual(ds.folder_key(repo), repo)
        self.assertEqual(ds.folder_key(plain), os.path.realpath(plain))

    def test_the_persons_main_folder_sends_no_folder_header(self):
        os.makedirs(ds.MAIN_DIR, exist_ok=True)
        self.session_started(ds.MAIN_DIR, SID)  # XLI-668: a session that started in the main folder
        self.assertEqual(ds.computer_headers(ds.MAIN_DIR, SID), {})
        self.session_started(self.folder, "short")  # XLI-668: a session whose id datastash would refuse
        self.assertEqual(no_facts(ds.computer_headers(self.folder, "short")), {"DDS-Folder": ds.folder_header_value(
            os.path.realpath(self.folder))})  # a session id datastash would refuse is not sent

    def test_http_sends_the_live_token_and_the_headers_never_an_agent_key(self):
        sent = []

        class Opener:
            def open(self, req, timeout=None):
                sent.append({k.lower(): v for k, v in req.header_items()})
                return _Resp('{"ok": true}')
        self.addCleanup(setattr, ds, "_opener", ds._opener)
        self.addCleanup(setattr, ds, "login_token", ds.login_token)
        ds._opener, ds.login_token = Opener(), lambda *a, **k: ACCESS
        call = ds.ComputerCall(self.folder, SID)  # its folder is worked out here (git), before the network switch
        env = os.environ.pop("DATASTASH_NO_NETWORK", None)
        self.addCleanup(lambda: env is not None and os.environ.__setitem__("DATASTASH_NO_NETWORK", env))
        status, _ct, _text = REAL_HTTP("GET", "/api/v1/agent/inbox", key=call)
        self.assertEqual(status, 200)
        self.assertEqual(sent[0]["authorization"], "Bearer " + ACCESS)
        self.assertEqual(sent[0]["dds-folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        self.assertEqual(sent[0]["dds-session"], SID)
        ds.login_token = lambda *a, **k: None  # signed out: nothing is sent
        with self.assertRaises(ds.ApiError) as e:
            REAL_HTTP("GET", "/api/v1/agent/inbox", key=call)
        self.assertEqual(e.exception.status, 401)
        self.assertEqual(len(sent), 1)
        self.assertEqual(repr(ds.ComputerCall(self.folder, SID)), "ComputerCall()")  # never a token in a log

    def test_the_connectors_helper_sends_its_sessions_folder_and_session(self):
        self.signed_in_by_code()
        ds.note_session_folder({"session_id": SID, "cwd": self.folder}, self.folder)  # the session start's record
        self.addCleanup(setattr, ds, "login_token", ds.login_token)
        ds.login_token = lambda *a, **k: ACCESS
        os.environ["CLAUDE_CODE_MCP_SERVER_URL"] = ds.CONNECTOR_URL
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_MCP_SERVER_URL", None)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_token(["--header"]), 0)
        head = json.loads(out.getvalue())
        self.assertEqual(no_facts(head), {"Authorization": "Bearer " + ACCESS, "DDS-Session": SID,
                                "DDS-Folder": ds.folder_header_value(os.path.realpath(self.folder))})

    def test_the_listener_polls_the_folders_inbox_with_the_headers_and_wakes_once(self):
        self.signed_in_by_code()
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        seen = []

        def server(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            seen.append((path, key))
            if path == "/mcp":  # the folder agent's workbooks: its inbox lives in the account's agent workbook
                self.assertEqual(body["params"]["name"], "ledger_workbook_list")
                text = json.dumps({"items": [{"workbookId": "11111111-2222-4333-8444-555555555555", "name": "My data", "state": "active", "rowCount": 0, "priceTier": "free",
                                               "kind": "data", "default": True, "workbook_id": "11111111-2222-4333-8444-555555555555", "row_count": 0, "price_tier": "free"},
                                              {"workbookId": wb, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data", "default": False, "workbook_id": wb, "price_tier": "free", "agent_workbook": True}], "cursor": None})
                return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
            return 200, "application/json", json.dumps({"messages": [{"message_id": 7, "status": "new"}], "cursor": "7"})
        ds.http = server
        self.addCleanup(setattr, ds, "_session_pid", ds._session_pid)
        ds._session_pid = lambda: None
        self.addCleanup(setattr, ds, "WAKE_MIN_SECONDS", ds.WAKE_MIN_SECONDS)
        ds.WAKE_MIN_SECONDS = 0
        err = io.StringIO()
        sys_err, sys.stderr = sys.stderr, err
        try:
            r = ds.computer_listen({"session_id": SID, "cwd": self.folder}, self.folder, ds.this_session({"session_id": SID}))
        finally:
            sys.stderr = sys_err
        self.assertEqual(r, 2)
        self.assertIn("1 new message", err.getvalue())
        # XLI-613: beside the inbox, the listener's status refresher reads the account's status list (same credential)
        self.assertEqual([p for p, _k in seen if not p.startswith(ds.STATUS_PATH + "?")],
                         ["/mcp", ds.INBOX_PATH + "?" + urllib.parse.urlencode(  # XLI-681: the first poll beats
                             {"workbook_id": wb, "beat": "1", "project": os.path.basename(os.path.realpath(self.folder))})])
        for _p, cred in seen:  # every call: the sign-in with the folder and session, never an agent key
            self.assertIsInstance(cred, ds.ComputerCall)
            self.assertEqual(cred.headers["DDS-Session"], SID)
            self.assertEqual(cred.headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        # the same message never wakes the session twice
        self.assertEqual(ds.load_state(dict(ds.computer_agent(self.folder), workbook_id=wb))["announced"], ["7"])

    def test_the_listeners_poll_carries_the_beat_paced_by_poll_beat_min_seconds(self):
        """XLI-681: the computer listener's inbox poll asks for beat=1 with the folder name (the agent's presence, so a
        job claim keeps its lease), at most every POLL_BEAT_MIN_SECONDS, never on a page-through read."""
        self.signed_in_by_code()
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        polls = []

        def server(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == "/mcp":
                text = json.dumps({"items": [{"workbookId": wb, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data", "default": False, "workbook_id": wb, "price_tier": "free", "agent_workbook": True}], "cursor": None})
                return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
            if not path.startswith(ds.INBOX_PATH + "?"):
                return 200, "application/json", json.dumps({"items": [], "cursor": None})
            polls.append(dict(urllib.parse.parse_qsl(path.split("?", 1)[1])))
            n = len(polls)
            # XLI-1231: datastash confirms a beat it recorded with last_seen; the listener asks again on the next poll
            # after an unconfirmed beat, so the fake answers its beat polls the way prod does
            seen = {"last_seen": "2026-12-21T12:00:00Z"} if polls[-1].get("beat") else {}
            if n == 2:  # the first page of a page-through: the next read pages on with no beat
                return 200, "application/json", json.dumps({"messages": [], "cursor": "2", "more": True, **seen})
            if n == 4:  # within POLL_BEAT_MIN_SECONDS of the last beat: no beat; the fifth is past it
                ds.POLL_BEAT_MIN_SECONDS = 0
            if n == 5:
                return 200, "application/json", json.dumps({"messages": [{"message_id": 9, "status": "new"}], "cursor": "9", **seen})
            return 200, "application/json", json.dumps({"messages": [], "cursor": str(n), **seen})
        ds.http = server
        self.addCleanup(setattr, ds, "_session_pid", ds._session_pid)
        ds._session_pid = lambda: None
        self.addCleanup(setattr, ds, "WAKE_MIN_SECONDS", ds.WAKE_MIN_SECONDS)
        ds.WAKE_MIN_SECONDS = 0
        self.addCleanup(setattr, ds, "POLL_BEAT_MIN_SECONDS", ds.POLL_BEAT_MIN_SECONDS)
        ds.POLL_BEAT_MIN_SECONDS = 3600
        sys_err, sys.stderr = sys.stderr, io.StringIO()
        try:
            r = ds.computer_listen({"session_id": SID, "cwd": self.folder}, self.folder, ds.this_session({"session_id": SID}))
        finally:
            sys.stderr = sys_err
        self.assertEqual(r, 2)
        name = ds._project_name(ds.computer_agent(self.folder)["computer"])
        self.assertEqual([(q.get("beat"), q.get("project")) for q in polls],
                         [("1", name), (None, None), (None, None), (None, None), ("1", name)])

    # --- XLI-556 ruling (review 1, MEDIUM 1 and 2): on the computer's sign-in, agent identity uses only the new path
    def keyed_calls(self, since=0):
        return [c[1] for c in self.calls[since:] if c[1] in (ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH, ds.PICKUP_PATH)]

    def session_start(self, sid="s1", cwd=None):
        """A real SessionStart hook: Claude Code gives it the session's folder as CLAUDE_PROJECT_DIR (XLI-668)."""
        saved = os.environ.get("CLAUDE_PROJECT_DIR")
        os.environ["CLAUDE_PROJECT_DIR"] = cwd or self.folder
        try:
            return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart",
                                            "cwd": cwd or self.folder})
        finally:
            if saved is None:
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
            else:
                os.environ["CLAUDE_PROJECT_DIR"] = saved

    def background_setups(self):
        return [a for a, _cwd in self.spawned if "fleet-setup" in a or "key-heal" in a]

    def test_after_the_computer_sign_in_no_agent_is_set_up_registered_or_keyed(self):
        self.signed_in_by_code()
        self.stop()
        self.assertEqual(self.keyed_calls(), [])  # the code's own success block sets nothing up
        self.assertEqual([a for a in ds.all_agents() if not ds.is_person(a)], [])
        self.spawned.clear()
        n = len(self.calls)
        self.session_start()
        self.session_start(sid="s2")
        self.assertEqual(self.background_setups(), [])  # no background setup of a keyed agent
        self.assertEqual(self.keyed_calls(n), [])
        self.assertIsNone(ds.auto_setup_name(self.folder, None))
        self.assertEqual(ds.login_install("web-app", self.folder, auto=True), ds.DONE_LINE)
        self.assertEqual(self.keyed_calls(n), [])
        self.assertIsNone(ds.read_key("web-app"))

    def a_keyed_agent_from_before(self):
        """An agent keyed here before the computer's sign-in, linked to this folder (its key and config kept)."""
        ds.save_agent("old-web", "12121212-3434-4565-8787-909090909090", "ldgr_ag_" + "o" * 40, WB_OLD, self.folder)
        self.assertEqual(ds.agent_for(self.folder)["slug"], "old-web")  # before the computer's sign-in: the keyed agent

    def test_one_agent_per_folder_across_session_start_listener_dds_api_and_status(self):
        self.a_keyed_agent_from_before()
        self.signed_in_by_code()
        self.stop()
        me = ds.this_session({"session_id": SID, "cwd": self.folder})
        # the keyed agent is no folder's agent any more: nothing listens on it or writes as it
        self.assertIsNone(ds.agent_for(self.folder, me=me))
        self.assertIsNone(ds.listen_target(self.folder, me=me))
        self.assertTrue(ds._acts_as_agent(me, self.folder))  # the folder agent, never the person
        n = len(self.calls)
        self.session_start(sid=SID)
        self.assertEqual(self.background_setups(), [])
        self.assertEqual(self.keyed_calls(n), [])
        # the listener: the folder agent's
        took = []
        self.addCleanup(setattr, ds, "computer_listen", ds.computer_listen)
        ds.computer_listen = lambda inp, project, me, printer=None: took.append(project) or 0
        self.assertEqual(ds._listen_start({"session_id": SID, "cwd": self.folder}, None, None), 0)
        self.assertEqual(took, [self.folder])
        # dds api: the folder agent's
        _m, _p, cred, _b = self.call_api(self.folder)
        self.assertIsInstance(cred, ds.ComputerCall)
        # status: the folder agent's, sent on the sign-in with the folder header
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        text = json.dumps({"items": [{"workbookId": wb, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data", "default": False, "workbook_id": wb, "price_tier": "free", "agent_workbook": True}], "cursor": None})
        self.answers[ds.MCP_PATH] = (200, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}})
        self.answers[ds.STATUS_PATH] = (200, {"ok": True})
        for k in ("consent_for", "door_missing", "STATUS_SEND_RETRIES"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.consent_for, ds.door_missing, ds.STATUS_SEND_RETRIES = (lambda f: True), (lambda: False), ()
        sys_in, sys.stdin = sys.stdin, io.StringIO(json.dumps({"doing": "building", "details": "the fix", "asks": []}))
        try:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ds.cmd_status_set(["-"]), 0)
        finally:
            sys.stdin = sys_in
        agent = ds.computer_agent(self.folder)
        out = ds.read_json(ds._outbox_path(agent["slug"]), {})
        self.assertEqual(out["computer"], os.path.realpath(self.folder))
        self.assertEqual(out["body"]["workbook_id"], wb)
        self.assertEqual(ds.cmd_status_send([agent["slug"], out["seq"]]), 0)
        sent = [c for c in self.calls if c[1] == ds.STATUS_PATH]
        self.assertEqual(len(sent), 1)
        self.assertIsInstance(sent[0][2], ds.ComputerCall)
        self.assertEqual(sent[0][2].headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        # never the keyed agent's key, on any call
        self.assertNotIn("ldgr_ag_" + "o" * 40, [c[2] for c in self.calls if len(c) > 2])

    def test_two_folders_are_two_agents_and_each_folder_is_one(self):
        self.signed_in_by_code()
        other = os.path.join(os.path.dirname(self.folder), "second-folder")
        os.makedirs(other, exist_ok=True)
        a, b = ds.computer_agent(self.folder), ds.computer_agent(other)
        self.assertNotEqual(a["slug"], b["slug"])
        first = ds.ComputerCall(self.folder, SID).headers["DDS-Folder"]
        ds._claude_chain = lambda: [[5353, "start-N"]]  # XLI-668: the other folder is another Claude Code session
        self.session_started(other, "1e1e1e1e-2f2f-4a4a-8b8b-9c9c9c9c9c9c")
        self.assertNotEqual(first, ds.ComputerCall(other, SID).headers["DDS-Folder"])
        self.assertEqual(ds.computer_agent(self.folder), a)  # the same folder is the same agent every time

    # --- XLI-556 piece 6b: the plugin's folder-agent fixes from the 1.0.97 real e2e
    def helper_headers(self):
        self.addCleanup(setattr, ds, "login_token", ds.login_token)
        ds.login_token = lambda *a, **k: ACCESS
        os.environ["CLAUDE_CODE_MCP_SERVER_URL"] = ds.CONNECTOR_URL
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_MCP_SERVER_URL", None)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_token(["--header"]), 0)
        return json.loads(out.getvalue())

    def test_the_first_connector_call_of_a_session_carries_its_folder(self):
        """Claude Code runs the helper ~0.3 s after the session starts, before the record is written, and keeps its
        headers for the whole connection: the very first call still carries DDS-Folder (and DDS-Session once known)."""
        self.signed_in_by_code()
        for k in ("_helper_sleep", "_proc_cwd", "HELPER_RECORD_WAIT"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        self.assertIsNone(os.environ.get("CLAUDE_PROJECT_DIR"))  # Claude Code gives the helper no folder
        for n in os.listdir(ds.STATE):  # XLI-668: the session has not started yet (its start records come below)
            if n.startswith((ds.SESSION_STARTS, ds.PROCESS_STARTS)):
                os.replace(os.path.join(ds.STATE, n), os.path.join(ds.STATE, n + ".before"))
        folder = ds.folder_header_value(os.path.realpath(self.folder))
        # 1. the record is written while the helper waits (the session start finishes a moment later)
        late = []

        def sleep(_s):
            if not late:
                late.append(1)
                ds.note_session_folder({"session_id": SID, "cwd": self.folder}, self.folder)
        ds._helper_sleep = sleep
        ds._proc_cwd = lambda pid: self.fail("the record came: no folder of its own is worked out")
        self.assertEqual(no_facts(self.helper_headers()), {"Authorization": "Bearer " + ACCESS, "DDS-Folder": folder,
                                                           "DDS-Session": SID})
        # 2. no record at all (a session started before the sign-in): the folder of the Claude Code process itself
        os.rename(ds._proc_map_path([4242, "start-A"]), os.path.join(os.path.dirname(self.folder), "moved-record"))
        for n in os.listdir(ds.STATE):  # XLI-668: nor the start records step 1 wrote
            if n.startswith((ds.SESSION_STARTS, ds.PROCESS_STARTS)) and not n.endswith(".before"):
                os.replace(os.path.join(ds.STATE, n), os.path.join(ds.STATE, n + ".step1"))
        ds.HELPER_RECORD_WAIT, ds._helper_sleep = 0, lambda _s: None
        ds._proc_cwd = lambda pid: self.folder if pid == 4242 else None
        self.assertEqual(no_facts(self.helper_headers()), {"Authorization": "Bearer " + ACCESS, "DDS-Folder": folder})
        # never a folder header for the person's "datastash main" folder or a folder left off
        os.makedirs(ds.MAIN_DIR, exist_ok=True)
        ds._proc_cwd = lambda pid: ds.MAIN_DIR
        self.assertEqual(self.helper_headers(), {"Authorization": "Bearer " + ACCESS})

    def test_the_session_start_writes_the_folder_record_before_its_slow_steps(self):
        self.signed_in_by_code()
        seen = []
        self.addCleanup(setattr, ds, "fleet_join", ds.fleet_join)
        ds.fleet_join = lambda: seen.append(os.path.exists(ds._proc_map_path([4242, "start-A"])))
        self.session_start(sid=SID)
        self.assertEqual(seen, [True])

    def test_the_onboarding_seed_saves_the_folder_agents_first_status(self):
        self.signed_in_by_code()
        self.stop()
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        text = json.dumps({"items": [{"workbookId": wb, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data", "default": False, "workbook_id": wb, "price_tier": "free", "agent_workbook": True}], "cursor": None})
        self.answers[ds.MCP_PATH] = (200, {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}})
        for k in ("consent_for", "keep_state"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.consent_for, ds.keep_state = (lambda f: True), (lambda: "yes")
        me = ds.this_session({"session_id": SID, "cwd": self.folder})
        agent, missing = ds.own_status_missing(self.folder, me)
        self.assertEqual((agent, missing), (ds.computer_agent(self.folder), True))
        self.assertTrue(ds.onboard_seed_status(agent, self.folder))
        out = ds.read_json(ds._outbox_path(agent["slug"]), {})
        self.assertEqual((out["computer"], out["body"]["workbook_id"]), (os.path.realpath(self.folder), wb))
        self.assertEqual(ds.own_status_missing(self.folder, me), (agent, False))
        for old in ("register first", "self-registration"):  # never the old model on the computer's sign-in
            self.assertNotIn(old, ds.seed_note().lower())
        self.assertNotIn(ds.AGENT_REGISTER_PATH, [c[1] for c in self.calls])

    def test_doctor_and_auto_update_count_the_folder_agent(self):
        self.signed_in_by_code()
        self.stop()
        self.assertEqual([a for a in ds.all_agents() if not ds.is_person(a)], [])  # no keyed agent on this computer
        for k in ("autoupdate_state", "set_marketplace_autoupdate"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        turned = []
        ds.autoupdate_state = lambda: ("off", None)
        ds.set_marketplace_autoupdate = lambda on, local=True: turned.append(on) or "on"
        self.assertEqual(ds.autoupdate_session_note(), ds.AUTOUPDATE_SELF_ON_AI)
        self.assertEqual(turned, [True])
        me = ds.this_session({"session_id": SID, "cwd": self.folder})
        self.assertTrue(ds.doctor_agent_line(self.folder, me).startswith('ok: agent: this folder is "web-app"'))
        self.assertNotIn("no agent yet", ds._listener_line(self.folder, me))
        self.assertTrue(ds._check_item("registered", ds.computer_agent(self.folder), self.folder))

    def test_dds_list_works_for_the_folder_agent_on_the_computers_sign_in(self):
        self.signed_in_by_code()
        self.stop()
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        mine = f"web-app{ds.LABEL_JOIN}{ds._device_name()}"
        seen = []

        def server(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            seen.append((method, path, key))
            if path == ds.MCP_PATH:
                if body["params"]["name"] == "ledger_workbook_list":
                    text = json.dumps({"items": [{"workbookId": wb, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data", "default": False, "workbook_id": wb, "price_tier": "free", "agent_workbook": True}], "cursor": None})
                else:
                    self.assertEqual(body["params"]["arguments"]["workbook_id"], wb)
                    text = json.dumps({"ok": True})
                return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
            if method == "GET" and path.startswith(ds.ROWS_PATH):
                rows = [{"cells": {"agent": mine, "item": "A1", "status": "in use"}},
                        {"cells": {"agent": "someone-else", "item": "A2", "status": "in use"}}]
                return 200, "application/json", json.dumps({"rows": rows, "more": False})
            return 200, "application/json", json.dumps({})
        ds.http = server
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_SESSION_ID", None)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_dds(["list", "--folder", self.folder]), 0)
        self.assertIn("A1", out.getvalue())
        self.assertNotIn("A2", out.getvalue())  # only its own rows
        self.assertTrue(seen)
        for _m, _p, cred in seen:  # every call: the computer's sign-in with this folder, never a key
            self.assertIsInstance(cred, ds.ComputerCall)
            self.assertEqual(cred.headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))

    def test_signing_in_again_keeps_the_same_folder_agent(self):
        self.signed_in_by_code()
        head, slug = ds.ComputerCall(self.folder, SID).headers, ds.computer_agent(self.folder)["slug"]
        n = len(self.calls)
        # the same account again on this computer: datastash gives its own sign-in new tokens in place
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": NEW_ACCESS, "refresh_token": NEW_REFRESH,
                                                    "expires_in": 900, "answer_key": LOGIN_ANSWER, "grant_id": GRANT})
        self.assertEqual(ds._pick_up_login(tes.WAITING), "same")
        # and after datastash signed this computer out
        ds._forget_login()
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": ACCESS, "refresh_token": REFRESH,
                                                    "expires_in": 900, "answer_key": LOGIN_ANSWER, "grant_id": GRANT})
        _v, pid = self.prompt(f"dds sync {EMAIL}", sid="s3")
        self.check(pid)
        _v, pid = self.prompt("dds sync 482913", sid="s3")
        self.check(pid)
        tokens = [c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_TOKEN_PATH]
        self.assertEqual([t.get("previous_refresh_token") for t in tokens], [REFRESH, NEW_REFRESH])  # the same computer
        self.assertTrue(ds.computer_cred())
        self.assertEqual(ds.ComputerCall(self.folder, SID).headers, head)
        self.assertEqual(ds.computer_agent(self.folder)["slug"], slug)
        self.assertEqual(self.keyed_calls(n), [])
        self.assertIsNone(ds.agent_for(self.folder))

    # --- XLI-556 piece 6d (the 1.0.97 e2e-implement red): the session that did the computer sign-in sees its folder agent
    def test_a_listener_started_before_the_sign_in_finished_listens_as_the_folder_agent(self):
        """The Stop hook's listener starts while the typed code's sign-in is still being saved: it must never tell the
        session this folder has no agent (type /datastash:install); it listens as the folder agent."""
        self.signed_in_by_code()
        self.stop()
        real, seen = ds.computer_cred, []

        def cred():
            seen.append(1)
            return len(seen) > 1 and real()  # the first look: the sign-in was not saved yet
        took = []
        for k in ("computer_cred", "computer_listen"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.computer_cred = cred
        ds.computer_listen = lambda inp, project, me, printer=None: took.append(project) or 0
        err = io.StringIO()
        sys_err, sys.stderr = sys.stderr, err
        try:
            r = ds._listen_start({"session_id": SID, "cwd": self.folder}, None, None)
        finally:
            sys.stderr = sys_err
        self.assertEqual((r, took), (0, [self.folder]))
        self.assertNotIn("/datastash:install", err.getvalue())
        self.assertNotIn("oldlogin", ds._read_notices())

    def test_the_session_start_on_the_computer_sign_in_never_says_this_folder_has_no_agent(self):
        self.signed_in_by_code()
        self.stop()
        ctx = self.session_start(sid=SID)["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("not a datastash agent yet", ctx)
        self.assertNotIn("/datastash:install", ctx)
        self.assertNotIn("no datastash agent", ctx)


class FleetComputer(tfk.FleetKey):
    def setUp(self):
        super().setUp()
        self.saved.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved["computer_cred"]  # this file covers the computer credential itself

    def hold_key(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (tfk.FLEET_KEY + "\n").encode())
        os.close(fd)

    def test_the_fleet_key_signs_the_computer_in_with_no_typed_line(self):
        self.hold_key()
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        self.assertTrue(ds.computer_cred())
        join = [c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]
        self.assertEqual(len(join), 1)
        self.assertNotIn("previous_refresh_token", join[0][3])  # a new machine: no earlier sign-in

    def test_the_fleet_key_over_a_stale_sign_in_names_it_so_the_computer_stays_one(self):
        self.hold_key()
        ds.fleet_join()
        ds._forget_login()  # datastash ended this machine's sign-in
        self.assertIsNone(ds.fleet_login())
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        join = [c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]
        self.assertEqual(len(join), 2)
        self.assertEqual(join[1][3]["previous_refresh_token"], tfk.REFRESH)
        self.assertTrue(ds.computer_cred())

    def test_the_fleet_re_join_keeps_the_same_folder_agent_and_sets_nothing_up(self):
        self.hold_key()
        start = {"session_id": "s1", "hook_event_name": "SessionStart", "cwd": self.folder}
        self.hook(ds.cmd_check, start)  # the session start joins with the fleet key
        self.assertTrue(ds.computer_cred())
        head, slug = ds.ComputerCall(self.folder, SID).headers, ds.computer_agent(self.folder)["slug"]
        ds._forget_login()  # datastash ended this machine's sign-in
        self.hook(ds.cmd_check, dict(start, session_id="s2"))  # the next session start re-joins by itself
        join = [c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]
        self.assertEqual(len(join), 2)
        self.assertEqual(join[1][3]["previous_refresh_token"], tfk.REFRESH)
        self.assertTrue(ds.computer_cred())
        self.assertEqual(ds.ComputerCall(self.folder, SID).headers, head)
        self.assertEqual(ds.computer_agent(self.folder)["slug"], slug)
        self.assertEqual([c[1] for c in self.calls if c[1] in (ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH, ds.PICKUP_PATH)], [])
        self.assertEqual([a for a, _cwd in self.spawned if "fleet-setup" in a], [])
        self.assertIsNone(ds.agent_for(self.folder))


class TypedAfterComputer(t511.Base511):
    """The person's typed actions keep their own proofs on the computer's sign-in (the uninstall's one question, the yes)."""

    def setUp(self):
        super().setUp()
        self.saved_files.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved_files["computer_cred"]

    def test_uninstalls_question_and_the_typed_yes_work_after_the_computer_sign_in(self):
        self.signed_in_by_code()
        self.stop()
        self.assertTrue(ds.computer_cred())
        self.calls.clear()
        v, _pid = self.slash("/datastash:uninstall")
        self.assertEqual(v["decision"], "block")
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_QUESTION))
        self.assertEqual(self.calls, [])
        self.answer("yes")  # XLI-956: the narrow uninstall: no datastash call, the sign-in kept, the plugin uninstalled
        self.assertEqual([c for c in self.calls if len(c) == 4], [])
        self.assertTrue(ds.computer_cred())
        self.assertIn(("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "user"), self.claude)
        self.assertTrue(self.stop()["systemMessage"].startswith("datastash: " + ds._plain_typed(ds.UNINSTALL_DONE_LINE)))

    def test_dds_remove_sends_the_folder_name_to_the_server_and_the_folder_starts_fresh(self):
        """Server #607: POST {name, typed_proof} on this computer's own sign-in (no folder header: the person acts) takes
        this computer's folder agent of that folder name; the plugin then moves that folder agent's local records to the
        trash so the folder's next call (a new agent) starts fresh. Another folder's records stay."""
        self.signed_in_by_code()
        self.stop()
        other = os.path.join(os.path.dirname(self.folder), "notes")
        os.makedirs(other, exist_ok=True)
        ds.note_session_folder({"session_id": "s1", "cwd": self.folder}, self.folder)
        self.addCleanup(setattr, ds, "_claude_chain", ds._claude_chain)
        ds._claude_chain = lambda: [[5353, "start-N"]]
        ds.note_session_folder({"session_id": "s9", "cwd": other}, other)
        mine, theirs = ds.computer_agent(self.folder)["slug"], ds.computer_agent(other)["slug"]
        for s in (mine, theirs):
            ds.write_private(ds._written_path(s), "{}")
            ds.write_private(ds.state_path(s), json.dumps({"cursor": "9"}))
        ds._claude_chain = lambda: [[4242, "start-A"]]
        self.answers[ds.AGENT_REMOVE_PATH] = (200, {"removed": True, "name": "web-app", "agent_id": t511.OLD, "run_id": "r"})
        self.calls.clear()
        v, pid = self.answer("dds remove web-app")
        sent = self.sent(ds.AGENT_REMOVE_PATH)
        self.assertEqual(len(sent), 1)
        _m, _p, key, body = sent[0]
        self.assertEqual(key, ACCESS)  # the computer's own sign-in as the person, never a folder agent's call
        self.assertEqual(sorted(body), ["name", "typed_proof"])
        self.assertEqual(body["name"], "web-app")
        self.assertTrue(t511.mac_ok(body["typed_proof"], "agent_remove:web-app", "dds remove web-app", pid))
        self.assertEqual(self.stop()["systemMessage"], 'datastash: "web-app" is removed from datastash.')
        self.assertFalse(os.path.exists(ds._written_path(mine)))  # moved to the trash: the new agent is seeded again
        self.assertFalse(os.path.exists(ds.state_path(mine)))
        self.assertTrue(os.path.exists(ds._written_path(theirs)))  # the other folder's agent is untouched
        self.assertTrue(os.path.exists(ds.state_path(theirs)))
        self.assertTrue(ds.computer_cred())  # this computer's sign-in stays


# Only this file's own tests run here: the inherited ones run in their own files.
for _cls, _base in ((Computer, tes.EmailSignIn), (FleetComputer, tfk.FleetKey), (TypedAfterComputer, t511.Base511)):
    for _name in dir(_base):
        if _name.startswith("test_") and _name not in _cls.__dict__:
            setattr(_cls, _name, None)
del _cls, _base, _name  # not test classes of this file


if __name__ == "__main__":
    unittest.main()
