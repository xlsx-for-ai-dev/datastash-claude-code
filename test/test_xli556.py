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
from test_email_signin import ACCESS, EMAIL, GRANT, LOGIN_ANSWER, REFRESH, ds  # noqa: E402

REAL_HTTP = ds.http  # before any Base.setUp replaces it
SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"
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
        self.assertEqual(cred.headers, {"DDS-Folder": urllib.parse.quote(os.path.realpath(self.folder), safe="-_.!~*'()"),
                                        "DDS-Session": SID})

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
        self.assertEqual(ds.computer_headers(ds.MAIN_DIR, SID), {})
        self.assertEqual(ds.computer_headers(self.folder, "short"), {"DDS-Folder": ds.folder_header_value(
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
        self.assertEqual(head, {"Authorization": "Bearer " + ACCESS, "DDS-Session": SID,
                                "DDS-Folder": ds.folder_header_value(os.path.realpath(self.folder))})

    def test_the_listener_polls_the_folders_inbox_with_the_headers_and_wakes_once(self):
        self.signed_in_by_code()
        wb = "47ed563c-fce4-4caf-a362-ceea97b28161"
        seen = []

        def server(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            seen.append((path, key))
            if path == "/mcp":  # the folder agent's workbooks: its inbox lives in the account's agent workbook
                self.assertEqual(body["params"]["name"], "ledger_workbook_list")
                text = json.dumps({"workbooks": [{"workbook_id": "11111111-2222-4333-8444-555555555555", "agent_workbook": False},
                                                 {"workbook_id": wb, "agent_workbook": True}]})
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
            r = ds._listen_start({"session_id": SID, "cwd": self.folder}, None, None)
        finally:
            sys.stderr = sys_err
        self.assertEqual(r, 2)
        self.assertIn("1 new message", err.getvalue())
        self.assertEqual(seen[0][0], "/mcp")  # part 2: the agent listener itself (beat, hello) runs on the sign-in
        self.assertTrue(seen[1][0].startswith(ds.INBOX_PATH + "?" + urllib.parse.urlencode({"workbook_id": wb})), seen[1][0])
        for _p, cred in seen:  # every call: the sign-in with the folder and session, never an agent key
            self.assertIsInstance(cred, ds.ComputerCall)
            self.assertEqual(cred.headers["DDS-Session"], SID)
            self.assertEqual(cred.headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        # the same message never wakes the session twice
        self.assertEqual(ds.load_state(dict(ds.computer_agent(self.folder), workbook_id=wb))["announced"], ["7"])

    # --- part 2: the old per-agent path is gone; one agent per folder everywhere
    def test_no_keyed_setup_anywhere(self):
        table = ds.command_table()
        for gone in ("fetch", "link", "auto-name", "fleet-setup", "key-heal"):
            self.assertNotIn(gone, table)
        for gone in ("enroll", "self_bind", "login_setup_kick", "computer_listen", "cmd_link", "cmd_fetch", "key_heal",
                     "_register", "pickup_binding"):
            self.assertFalse(hasattr(ds, gone), gone)
        self.signed_in_by_code()
        before = set(os.listdir(ds.CONF))
        self.call_api(self.folder)
        ds.agent_for(self.folder)
        self.assertEqual(set(os.listdir(ds.CONF)) - before, set())  # no agent file of any kind is written

    def test_one_agent_per_folder_across_session_start_listener_and_dds_api(self):
        self.signed_in_by_code()
        other = os.path.join(os.path.dirname(os.path.realpath(self.folder)), "second-folder")
        os.makedirs(other, exist_ok=True)
        me = ds.this_session({"session_id": SID})
        a1, a2 = ds.agent_for(self.folder, me=me), ds.agent_for(other, me=me)
        self.assertNotEqual(a1["slug"], a2["slug"])  # two folders: two agents
        self.assertEqual(ds.listen_target(self.folder, me=me)["slug"], a1["slug"])  # the listener's agent
        self.assertEqual(ds.session_for(self.folder, me=me)["slug"], a1["slug"])  # the session start's agent
        _m, _p, cred, _b = self.call_api(self.folder)
        self.assertEqual(cred.headers["DDS-Folder"], ds.folder_header_value(a1["computer"]))  # dds api: the same agent
        _m, _p, cred2, _b = self.call_api(other)
        self.assertEqual(cred2.headers["DDS-Folder"], ds.folder_header_value(a2["computer"]))
        self.assertIsInstance(ds.read_key(a1["slug"]), ds.ComputerCall)

    def test_a_re_sign_in_keeps_the_same_folder_agent(self):
        self.signed_in_by_code()
        before = ds.agent_for(self.folder)
        ds._forget_login()  # signed out (by datastash or dds logout)
        self.assertIsNone(ds.agent_for(self.folder))  # no sign-in: no agent and no other credential
        self.stop()  # the first sign-in's turn ends
        self.signed_in_by_code()
        after = ds.agent_for(self.folder)
        self.assertEqual((after["slug"], after["computer"]), (before["slug"], before["computer"]))
        self.assertIn("previous_refresh_token", self.token_bodies()[-1])  # same computer: datastash keeps its grant


class FleetComputer(tfk.FleetKey):
    def setUp(self):
        super().setUp()
        self.saved.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))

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

    def test_a_fleet_re_join_keeps_the_same_folder_agent(self):
        self.hold_key()
        ds.fleet_join()
        folder = os.path.realpath(ds.HOME)
        before = ds.agent_for(folder)
        ds._forget_login()
        self.assertIsNone(ds.agent_for(folder))
        ds.fleet_join()
        self.assertEqual(ds.agent_for(folder)["slug"], before["slug"])
        self.assertIsInstance(ds.read_key(before["slug"]), ds.ComputerCall)


# Only this file's own tests run here: the inherited ones run in their own files.
for _cls, _base in ((Computer, tes.EmailSignIn), (FleetComputer, tfk.FleetKey)):
    for _name in dir(_base):
        if _name.startswith("test_") and _name not in _cls.__dict__:
            setattr(_cls, _name, None)
del _cls, _base, _name  # not test classes of this file


if __name__ == "__main__":
    unittest.main()
