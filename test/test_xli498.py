#!/usr/bin/env python3
"""Offline tests for XLI-498 (plugin 1.0.72): an agent keyed before session proofs (EPM's, MS's) binds itself to its own
session with no person step ("EPM self-bind", option 2).
- At session start, THIS session's own agent (the folder's, as resolve says) that holds its key but no proof file mints a
  proof, keeps it pending (mode 600), and sends ONE register on this computer's login with its name, agent_id, the proof
  and its own key. On datastash's yes the proof becomes the agent's own, so the PreToolUse hook adds it to the agent's
  connector calls (XLI-351) and they work.
- An agent that has its proof already, the person's main session, a missing login: no call.
- A refusal drops the pending proof (nothing bound; no proof on any call); no answer keeps it, and the next try sends the
  very same proof (a lost answer is never a second binding).
- A sibling folder's session binds only its own agent, never this one; this agent's proof never reaches it.
- The key and proof are never logged; the offline outbox never keeps a body that carries an agent key.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli498.py"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_private import PrivateBase, OWN_ID, OTHER_ID  # noqa: E402
from test_proof import CONN, OTHER_PROOF, updated  # noqa: E402
from test_status import ds  # noqa: E402

KEY = "ldgr_ag_" + "e" * 43
OTHER_KEY = "ldgr_ag_" + "d" * 43
LOGIN = "dsat_" + "L" * 40


class SelfBindBase(PrivateBase):
    def setUp(self):
        super().setUp()
        ds.set_clean(commands=False)
        ds.note_private({"agent_id": OWN_ID, "private": False}, OWN_ID)
        for p in (ds.proof_path("web-app"), ds.pending_proof_path("web-app")):
            if os.path.exists(p):
                os.unlink(p)
        ds.write_private(ds.key_path("web-app"), KEY + "\n")  # keyed 11-19, before session proofs: no proof file
        self.other = self.other_folder("docs")
        ds.write_private(ds.conf_path("docs"), json.dumps({"name": "docs", "agent_id": OTHER_ID, "workbook_id": "wb2",
                                                           "projects": [self.other]}))
        ds.write_private(ds.key_path("docs"), OTHER_KEY + "\n")
        ds.write_private(ds.proof_path("docs"), OTHER_PROOF + "\n")
        self.sent = []
        self.answer = lambda body: {"agent_id": OWN_ID, "name": "web-app", "already_registered": True}
        self._api, self._tok = ds.api_json, ds.login_token
        ds.login_token = lambda *a, **k: LOGIN

        def api(method, path, key, body=None, timeout=40):
            self.sent.append((method, path, key, dict(body or {})))
            return self.answer(body)
        ds.api_json = api

    def tearDown(self):
        ds.api_json, ds.login_token = self._api, self._tok
        super().tearDown()

    def own(self):
        return ds.agent_for(self.folder)

    def hook(self, args, folder=None):
        if folder is not None:
            os.environ["CLAUDE_PROJECT_DIR"] = folder
            self.session_in(folder)  # XLI-669: that folder's own Claude Code session
        inp = {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": CONN + "ledger_agent_status",
               "tool_input": args, "cwd": folder or self.folder}
        ds.hook_input = lambda: inp
        rc, out, err = self.run_cmd(ds.cmd_agent_tool, [])
        self.assertEqual(rc, 0, err)
        return updated(json.loads(out) if out.strip() else None)

    def log_text(self):
        try:
            with open(ds.log_path("web-app")) as f:
                return f.read()
        except OSError:
            return ""


class BindsItself(SelfBindBase):
    def test_one_register_on_the_login_with_its_key_then_its_calls_carry_the_proof(self):
        before = self.hook({"agent_id": OWN_ID})
        self.assertTrue(before is None or "agent_proof" not in before)  # no proof yet: its calls carry none
        self.assertTrue(ds.self_bind(self.own(), KEY))
        self.assertEqual(len(self.sent), 1)
        method, path, tok, body = self.sent[0]
        self.assertEqual((method, path, tok), ("POST", ds.AGENT_REGISTER_PATH, LOGIN))
        self.assertEqual(set(body), {"name", "agent_id", "agent_proof", "agent_key"})
        self.assertEqual((body["name"], body["agent_id"], body["agent_key"]), ("web-app", OWN_ID, KEY))
        self.assertRegex(body["agent_proof"], r"^[A-Za-z0-9_\-]{43}$")
        self.assertEqual(ds.read_proof("web-app"), body["agent_proof"])
        self.assertFalse(os.path.exists(ds.pending_proof_path("web-app")))
        self.assertEqual(os.stat(ds.proof_path("web-app")).st_mode & 0o777, 0o600)
        self.assertEqual(self.hook({"agent_id": OWN_ID})["agent_proof"], body["agent_proof"])
        log = self.log_text()
        self.assertNotIn(KEY, log)
        self.assertNotIn(body["agent_proof"], log)
        # bound now: the next session start sends nothing
        self.assertIsNone(ds.self_bind(self.own(), KEY))
        self.assertEqual(len(self.sent), 1)

    def test_an_agent_with_its_proof_already_sends_nothing(self):
        ds.write_private(ds.proof_path("web-app"), "Pq" * 21 + "z\n")
        self.assertIsNone(ds.self_bind(self.own(), KEY))
        self.assertEqual(self.sent, [])

    def test_no_login_or_no_key_sends_nothing(self):
        ds.login_token = lambda *a, **k: None
        self.assertIsNone(ds.self_bind(self.own(), KEY))
        ds.login_token = lambda *a, **k: LOGIN
        self.assertIsNone(ds.self_bind(self.own(), None))
        self.assertIsNone(ds.self_bind(self.own(), LOGIN))
        self.assertEqual(self.sent, [])
        self.assertIsNone(ds.read_proof("web-app"))


class RefusedOrUnanswered(SelfBindBase):
    def test_a_refusal_drops_the_pending_proof_and_no_call_carries_one(self):
        for status, code in ((403, "agent_bound"), (403, "not_allowed"), (401, "unauthorized"), (404, "agent_not_found")):
            self.sent.clear()

            def refuse(body, status=status, code=code):
                raise ds.ApiError(status, {"code": code})
            self.answer = refuse
            self.assertFalse(ds.self_bind(self.own(), KEY), code)
            self.assertIsNone(ds.read_proof("web-app"))
            self.assertFalse(os.path.exists(ds.pending_proof_path("web-app")))
            got = self.hook({"agent_id": OWN_ID})
            self.assertTrue(got is None or "agent_proof" not in got)

    def test_no_answer_keeps_the_proof_pending_and_the_retry_sends_the_same_one(self):
        def down(body):
            raise OSError("unreachable")
        self.answer = down
        self.assertIsNone(ds.self_bind(self.own(), KEY))
        first = self.sent[0][3]["agent_proof"]
        self.assertTrue(os.path.exists(ds.pending_proof_path("web-app")))
        got = self.hook({"agent_id": OWN_ID})
        self.assertTrue(got is None or "agent_proof" not in got)  # pending is not the agent's proof yet

        def busy(body):
            raise ds.ApiError(503, {"code": "unavailable"})
        self.answer = busy
        self.assertIsNone(ds.self_bind(self.own(), KEY))
        self.assertEqual(self.sent[1][3]["agent_proof"], first)
        self.answer = lambda body: {"agent_id": OWN_ID.upper(), "already_registered": True}
        self.assertTrue(ds.self_bind(self.own(), KEY))
        self.assertEqual(self.sent[2][3]["agent_proof"], first)
        self.assertEqual(ds.read_proof("web-app"), first)

    def test_anything_but_a_clear_yes_keeps_nothing(self):
        for ans in ({"agent_id": OTHER_ID, "already_registered": True},
                    # today's datastash (no self-bind): a plain register that asks the person to tie it
                    {"agent_id": OWN_ID, "already_registered": True,
                     "binding": {"state": "waiting_for_person", "session_code": "ABCDEF"}},
                    {"agent_id": OWN_ID, "already_registered": True, "approval": "waiting_for_person"},
                    {"agent_id": OWN_ID}, {"agent_id": OWN_ID, "registered": True}, {}, [], None):
            self.answer = lambda body, ans=ans: ans
            self.assertFalse(ds.self_bind(self.own(), KEY), ans)
            self.assertIsNone(ds.read_proof("web-app"), ans)
            self.assertFalse(os.path.exists(ds.pending_proof_path("web-app")), ans)
            got = self.hook({"agent_id": OWN_ID})
            self.assertTrue(got is None or "agent_proof" not in got)


class SiblingSession(SelfBindBase):
    def test_a_sibling_folders_session_binds_only_its_own_agent_and_never_gets_this_proof(self):
        sib = ds.agent_for(self.other)
        self.assertEqual(sib["agent_id"], OTHER_ID)
        self.assertIsNone(ds.self_bind(sib, OTHER_KEY))  # it has its own proof: nothing to do, and never this agent
        self.assertEqual(self.sent, [])
        self.assertTrue(ds.self_bind(self.own(), KEY))
        mine = ds.read_proof("web-app")
        got = self.hook({"agent_id": OWN_ID}, folder=self.other)  # the sibling naming this agent's id
        self.assertTrue(got is None or got.get("agent_proof") != mine)
        self.assertTrue(got is None or "agent_proof" not in got)
        self.assertEqual(self.hook({"agent_id": OTHER_ID}, folder=self.other)["agent_proof"], OTHER_PROOF)

    def test_the_pending_proof_file_is_denied_to_tool_calls_and_the_outbox_never_keeps_a_key(self):
        name = os.path.basename(ds.pending_proof_path("web-app"))
        self.assertIsNotNone(ds.PROOF_FILE_RE.search(f"cat ~/.config/datastash/{name}"))
        self.assertFalse(ds.outbox_keeps("POST", "/api/v1/agent/rows", {"agent_key": KEY}))
        self.assertIn("{c}/agent-{s}.pending.proof", ds.AGENT_FILES)


if __name__ == "__main__":
    unittest.main()
