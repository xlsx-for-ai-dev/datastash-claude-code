#!/usr/bin/env python3
"""Offline tests for XLI-498: an agent whose folder is the home folder, linked as ~ itself or through a symlink to ~ (as
EPM's is), gets its own proof on its own connector calls from a session in ~, and only there.
- In ~: a call with its own agent_id, and a register naming it with no agent_id, carry its proof (main session and a
  subagent's hook input alike).
- A session in a folder under ~ is never that agent (a home link covers only ~ itself): no proof, for either call.
- Another agent's agent_id from ~ gets no proof.
- The home-folder rule of the background setup (XLI-493) does not stop the proof.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli498.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_proof import ProofBase, PROOF, OTHER_PROOF, CONN, updated  # noqa: E402
from test_private import OWN_ID, OTHER_ID  # noqa: E402
from test_status import ds  # noqa: E402

HOME_ID = "6ce1bc33-0000-4000-8000-000000000498"
HOME_PROOF = "H" * 43


class HomeLinkedAgent(ProofBase):
    def setUp(self):
        super().setUp()
        self.home = os.path.realpath(harness.FAKE_HOME)
        self.sub = os.path.join(self.home, "work", "sub498")
        os.makedirs(self.sub, exist_ok=True)
        self.conf = ds.conf_path("pm498")
        self.addCleanup(lambda: os.path.exists(self.conf) and os.replace(self.conf, self.conf + ".old"))
        self.link = os.path.join(os.path.dirname(self.home), "pm498-home")
        if not os.path.lexists(self.link):
            os.symlink(self.home, self.link)

    def agent(self, project):
        ds.write_private(self.conf, json.dumps({"name": "PM498", "agent_id": HOME_ID, "workbook_id": "wb498",
                                                "projects": [project]}))
        ds.write_private(ds.key_path("pm498"), "ldgr_ag_" + "h" * 40)
        ds.write_private(ds.proof_path("pm498"), HOME_PROOF + "\n")

    def call_in(self, folder, tool, args, subagent=False):
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        inp = {"session_id": "sess498", "hook_event_name": "PreToolUse", "tool_name": CONN + tool, "tool_input": args,
               "cwd": folder}
        if subagent:
            inp["agent_id"] = "a1b2c3"
        ds.hook_input = lambda: inp
        rc, out, err = self.run_cmd(ds.cmd_agent_tool, [])
        self.assertEqual(rc, 0, err)
        for p in (HOME_PROOF, PROOF, OTHER_PROOF):
            self.assertNotIn(p, err)
        return (json.loads(out) if out.strip() else None), out

    def proof_of(self, got):
        u = updated(got)
        return None if u is None else u.get("agent_proof")

    def test_in_home_its_own_calls_carry_its_proof(self):
        for project in (self.home, self.link):
            self.agent(project)
            self.assertTrue(ds.doctor_agent_line(self.home, None).startswith('ok: agent: this folder is "PM498"'))
            for sub in (False, True):
                got, _ = self.call_in(self.home, "ledger_agent_status", {"agent_id": HOME_ID, "status": "x"}, sub)
                self.assertEqual(self.proof_of(got), HOME_PROOF, (project, sub))
                got, _ = self.call_in(self.home, "ledger_agent_register", {"name": "pm498"}, sub)
                self.assertEqual(self.proof_of(got), HOME_PROOF, (project, sub))

    def test_a_folder_under_home_never_proves_the_home_agent(self):
        for project in (self.home, self.link):
            self.agent(project)
            self.assertIsNone(ds.agent_for(self.sub))
            for tool, args in (("ledger_agent_status", {"agent_id": HOME_ID, "status": "x"}),
                               ("ledger_agent_register", {"name": "PM498"})):
                got, raw = self.call_in(self.sub, tool, args)
                self.assertNotIn(HOME_PROOF, raw, (project, tool))
                self.assertIsNone(self.proof_of(got), (project, tool))

    def test_another_agents_id_from_home_gets_no_proof(self):
        self.agent(self.home)
        for aid in (OWN_ID, OTHER_ID):
            got, raw = self.call_in(self.home, "ledger_agent_status", {"agent_id": aid, "status": "x"})
            for p in (HOME_PROOF, PROOF, OTHER_PROOF):
                self.assertNotIn(p, raw)
        got, raw = self.call_in(self.home, "ledger_agent_register", {"name": "web-app"})
        self.assertNotIn(PROOF, raw)
        self.assertNotIn(HOME_PROOF, raw)


if __name__ == "__main__":
    unittest.main()
