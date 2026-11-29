#!/usr/bin/env python3
"""Offline tests for XLI-472 (plugin 1.0.59): the connector's agent tools work as this folder's own agent after a fresh
install, with no reset and no new name.
- The session-start note names this session's own agent_id (an id, never a secret), so the AI sends it on connector calls
  and the plugin adds that agent's proof (XLI-351).
- A ledger_agent_register that names exactly this session's own agent (ignoring case and spaces) and sends no agent_id
  carries this session's agent's proof, so datastash answers the agent already bound to it (not agent_bound).
- Still no proof on: a register naming any other name (a new agent, a helper, another folder's agent), a register with
  an agent_id (as before), ledger_agent_key, a register from another folder's session naming this agent, and any server
  that is not datastash's.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli472.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_proof import ProofBase, PROOF, OTHER_PROOF, CONN, updated  # noqa: E402
from test_private import OWN_ID, OTHER_ID  # noqa: E402
from test_status import ds  # noqa: E402

REG = CONN + "ledger_agent_register"


class OwnRegister(ProofBase):
    def test_register_of_own_name_carries_own_proof(self):
        for name in ("web-app", " Web-App ", "WEB-APP"):
            args = {"name": name}
            got, _ = self.call(REG, args)
            self.assertEqual(updated(got), dict(args, agent_proof=PROOF), name)

    def test_the_ais_proof_is_replaced_by_own(self):
        got, _ = self.call(REG, {"name": "web-app", "agent_proof": OTHER_PROOF})
        self.assertEqual(updated(got), {"name": "web-app", "agent_proof": PROOF})

    def test_other_folders_session_registers_its_own_name_with_its_own_proof(self):
        got, raw = self.call(REG, {"name": "docs"}, folder=self.other)
        self.assertEqual(updated(got)["agent_proof"], OTHER_PROOF)
        self.assertNotIn(PROOF, raw)


class NoProofOnOtherRegisters(ProofBase):
    def no_proof(self, tool, args, folder=None):
        got, raw = self.call(tool, args, folder=folder)
        self.assertNotIn(PROOF, raw, args)
        self.assertNotIn(OTHER_PROOF, raw, args)
        u = updated(got)
        self.assertTrue(u is None or "agent_proof" not in u, (args, u))

    def test_another_name_gets_no_proof(self):
        for args in ({"name": "docs"}, {"name": "web-app-2"}, {"name": "helper-1"}, {"name": ""}, {"name": 7}, {},
                     {"name": "docs", "agent_proof": PROOF}):
            self.no_proof(REG, args)

    def test_another_folders_session_naming_this_agent_gets_no_proof(self):
        self.no_proof(REG, {"name": "web-app"}, folder=self.other)

    def test_register_with_an_agent_id_still_gets_none(self):
        for aid in (OWN_ID, OTHER_ID, ""):
            self.no_proof(REG, {"name": "web-app", "agent_id": aid})

    def test_key_still_gets_none(self):
        self.no_proof(CONN + "ledger_agent_key", {"name": "web-app"})

    def test_a_server_that_is_not_datastash_gets_none(self):
        self.no_proof("mcp__other__ledger_agent_register", {"name": "web-app"})

    def test_no_agent_here_gets_none(self):
        self.no_proof(REG, {"name": "web-app"}, folder=self.other_folder("nothing-here"))


class SessionStartNamesOwnId(ProofBase):
    def test_counts_line_names_own_agent_id(self):
        saved = {k: getattr(ds, k) for k in ("catch_up", "unannounced", "key_works")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds.catch_up, ds.unannounced, ds.key_works = (lambda *a: True), (lambda a: ([], 0)), (lambda a: None)
        agent = dict(ds.read_json(ds.conf_path("web-app"), {}), slug="web-app")
        out = {"sid": "s1"}
        ds._check_counts(agent, "ldgr_ag_" + "k" * 40, "web-app", out)
        self.assertIn(f'agent "web-app" (agent_id {OWN_ID}, workbook ', out["ctx"])
        self.assertNotIn(PROOF, out["ctx"])

    def test_no_id_no_part(self):
        self.assertEqual(ds.own_id_part({"name": "x"}), "")
        self.assertEqual(ds.own_id_part({"agent_id": "bad id with spaces"}), "")
        self.assertEqual(ds.own_id_part({"agent_id": OWN_ID.upper()}), f"agent_id {OWN_ID}, ")


if __name__ == "__main__":
    unittest.main()
