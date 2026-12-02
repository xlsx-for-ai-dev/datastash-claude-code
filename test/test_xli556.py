#!/usr/bin/env python3
"""Offline tests for XLI-556 (plugin 1.0.97): one sign-in per computer; every agent call names its folder and session.
- The folder: a git repo's main checkout (its subfolders and worktrees are the repo's), else the exact folder.
- The headers: DDS-Folder (percent-encoded path) and DDS-Session on an agent's call on this computer's sign-in; never on a
  person's or the sign-in's own routes, never with another credential, never when this process names no folder.
- A folder's agent record is made from one look at the account's agent workbook, as that folder's agent; nothing else.
- The fleet key signs in again over a stale sign-in (sending it, so the computer is kept) and never over a working one.
Run: python3 -I test/test_xli556.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_status import Base, ds  # noqa: E402

TOK = "dsat_" + "a" * 40
WB = "6bf65f49-9cd2-4aff-9794-99a099d38f90"


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())

    def git(self, *a):
        subprocess.run(["git", "-C", self.root + "/repo", *a], check=True, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                                GIT_COMMITTER_EMAIL="t@t"))

    def test_repo_subfolder_and_worktree_are_the_repo_and_a_plain_folder_is_itself(self):
        os.makedirs(self.root + "/repo/src/deep")
        os.makedirs(self.root + "/notes/sub")
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "init")
        self.git("worktree", "add", "-q", self.root + "/repo-wt")
        repo = self.root + "/repo"
        self.assertEqual(ds.folder_key(repo), repo)
        self.assertEqual(ds.folder_key(repo + "/src/deep"), repo)
        self.assertEqual(ds.folder_key(self.root + "/repo-wt"), repo)
        self.assertEqual(ds.folder_key(self.root + "/notes/sub"), self.root + "/notes/sub")
        self.assertNotEqual(ds.folder_slug(repo), ds.folder_slug(self.root + "/notes/sub"))


class Headers(unittest.TestCase):
    def tearDown(self):
        ds.set_call(None, None)

    def test_an_agent_call_names_its_folder_and_session(self):
        ds.set_call("/home/u/my work", "sess-12345678")
        self.assertEqual(ds.call_headers("/api/v1/agent/inbox", TOK),
                         {"DDS-Folder": "/home/u/my%20work", "DDS-Session": "sess-12345678"})
        self.assertEqual(ds.call_headers("/mcp", TOK)["DDS-Folder"], "/home/u/my%20work")

    def test_person_and_sign_in_routes_another_credential_or_no_folder_name_none(self):
        ds.set_call("/home/u/w", "sess-12345678")
        for path in ("/api/v1/person/status", "/api/v1/device/computers", "/api/v1/selftest/email-code"):
            self.assertEqual(ds.call_headers(path, TOK), {})
        self.assertEqual(ds.call_headers("/api/v1/agent/inbox", "ldgr_ag_x"), {})
        ds.set_call(None, "sess-12345678")
        self.assertEqual(ds.call_headers("/api/v1/agent/inbox", TOK), {})

    def test_a_bad_session_id_is_not_sent(self):
        ds.set_call("/w", "bad id!")
        self.assertEqual(ds.call_headers("/mcp", TOK), {"DDS-Folder": "/w"})


class FolderAgent(Base):
    def test_made_once_from_the_agent_workbook_as_that_folders_agent(self):
        calls = []
        saved = (ds.signed_in, ds.login_token, ds.mcp_tool)
        try:
            ds.signed_in, ds.login_token = (lambda: True), (lambda *a, **k: TOK)

            def mcp(key, name, args, timeout=60, path=ds.MCP_PATH):
                calls.append((name, dict(ds._CALL)))
                return False, {"workbooks": [{"workbook_id": WB, "name": "Dev", "agent_workbook": True}]}
            ds.mcp_tool = mcp
            folder = os.path.realpath(tempfile.mkdtemp())
            a = ds.folder_agent(folder)
            self.assertEqual((a["name"], a["workbook_id"], a["folder"]), (os.path.basename(folder), WB, folder))
            self.assertEqual(calls, [("ledger_workbook_list", {"folder": folder, "session": None})])
            self.assertEqual(ds.folder_agent(folder)["slug"], a["slug"])
            self.assertEqual(len(calls), 1)  # the record is kept: no second look
            self.assertFalse([n for n in os.listdir(ds.CONF) if n.startswith("agent-" + a["slug"]) and not n.endswith(".json")])
        finally:
            ds.signed_in, ds.login_token, ds.mcp_tool = saved


class FleetOverStale(Base):
    def test_a_stale_sign_in_is_traded_again_and_a_working_one_is_kept(self):
        sent = []
        saved = (ds.fleet_key_held, ds.login_present, ds.login_token, ds.refresh_token, ds._post_json, ds._save_login,
                 ds._change_signin, ds.login_typed_sync)
        try:
            ds.fleet_key_held = lambda: ("dsfk_" + "k" * 43, None)
            ds.login_present = lambda: True
            ds.refresh_token = lambda: "dsrt_" + "o" * 40
            ds.login_token = lambda *a, **k: TOK
            ds._post_json = lambda path, body, **k: sent.append(body) or {}
            self.assertIsNone(ds.fleet_join())
            self.assertEqual(sent, [])  # a working sign-in stays
            ds.login_token = lambda *a, **k: None
            ds._post_json = lambda path, body, **k: sent.append(body) or {
                "refresh_token": "dsrt_" + "n" * 40, "access_token": TOK, "fleet": "shop"}
            ds._save_login = lambda *a, **k: None
            ds._change_signin = ds.login_typed_sync = lambda *a, **k: None
            self.assertIn("shop", ds.fleet_join())
            self.assertEqual(sent[0]["previous_refresh_token"], "dsrt_" + "o" * 40)
        finally:
            (ds.fleet_key_held, ds.login_present, ds.login_token, ds.refresh_token, ds._post_json, ds._save_login,
             ds._change_signin, ds.login_typed_sync) = saved


if __name__ == "__main__":
    unittest.main()
