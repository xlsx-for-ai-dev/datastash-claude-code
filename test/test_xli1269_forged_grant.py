#!/usr/bin/env python3
"""Offline tests for XLI-1269 (plan v2, sec 3.2a and 3.6, review 1 B1): a typed grant the plugin signs a proof from must be
unforgeable without the login's answer key, and the plugin's own signer and grant functions are refused to a tool call
even with the full token guard off (XLI-1154 default).
- G1: a grant file written by hand (no checker, no MAC) gives no typed_proof on the connector's sync call.
- G2: a grant file whose MAC was made with another key, or whose fields were changed after the checker wrote it, gives none.
- G3: the person's own checked typed phrase still gives the proof (unchanged behaviour), and its grant carries a mac.
- K1: with DATASTASH_TOKEN_GUARD unset, a Bash call that runs code naming grant_typed, sync_typed_input, typed_sync_proof,
  read_answer_key, person_step_input or grant_mac is refused (the always-on answer-key half of the guard).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1269_forged_grant.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_onboarding import OnboardBase, LOGIN_KEY, GRANT  # noqa: E402
from test_install import ds  # noqa: E402
import test_key_guards as kg  # noqa: E402


def forge(kind, sid, extra=None):
    """What an agent with a shell can write: the grant file as grant_typed wrote it before v2, with no MAC."""
    typed = {"pid": "prompt-forged-0001", "prompt": "datastash sync", "typed_at": int(time.time() * 1000) - 500}
    rec = dict({"at": time.time(), "typed": typed}, **(extra or {}))
    os.makedirs(ds.STATE, exist_ok=True)
    with open(ds._grant_path(kind, sid), "w") as f:
        f.write(json.dumps(rec))


class ForgedGrant(OnboardBase):
    def setUp(self):
        super().setUp()
        self.keep_keys = (ds.read_answer_key, ds.read_agent_answer)
        ds.read_answer_key = lambda: (LOGIN_KEY, GRANT)

    def tearDown(self):
        ds.read_answer_key, ds.read_agent_answer = self.keep_keys
        super().tearDown()

    def proof_of(self, out):
        hs = (out or {}).get("hookSpecificOutput") or {}
        return (hs.get("updatedInput") or {}).get("typed_proof")

    def test_g1_a_hand_written_grant_gives_no_proof(self):
        self.install()
        forge("sync", "s1")
        out = self.tool("PreToolUse", "sync", {"action": "start"})
        self.assertIsNone(self.proof_of(out), "a grant file the checker did not write must never be signed")

    def test_g2_a_grant_with_a_wrong_or_stale_mac_gives_no_proof(self):
        self.install()
        forge("sync", "s1", {"mac": "0" * 64})
        self.assertIsNone(self.proof_of(self.tool("PreToolUse", "sync", {"action": "start"})))
        # the person's real grant, then its text changed by hand: the mac no longer matches
        self.typed_phrase("datastash sync")
        path = ds._grant_path("sync", "s1")
        rec = json.loads(open(path).read())
        self.assertIn("mac", rec, "v2: the checker MACs the grant with the login's answer key")
        rec["typed"]["prompt"] = "datastash share Payroll"
        with open(path, "w") as f:
            f.write(json.dumps(rec))
        self.assertIsNone(self.proof_of(self.tool("PreToolUse", "sync", {"action": "start"})))

    def test_g3_the_persons_checked_phrase_still_gives_the_proof(self):
        self.install()
        self.typed_phrase("datastash sync")
        self.assertIn("mac", json.loads(open(ds._grant_path("sync", "s1")).read()))
        self.assertIsNotNone(self.proof_of(self.tool("PreToolUse", "sync", {"action": "start"})))


SIGNERS = ("grant" + "_typed", "sync_typed" + "_input", "typed_sync" + "_proof", "read_answer" + "_key",
           "person_step" + "_input", "grant" + "_mac")


class SignersAlwaysGuarded(kg.GuardBase):
    def setUp(self):
        self.was = os.environ.pop("DATASTASH_TOKEN_GUARD", None)  # XLI-1154: off by default
        super().setUp()

    def tearDown(self):
        super().tearDown()
        if self.was is not None:
            os.environ["DATASTASH_TOKEN_GUARD"] = self.was

    def test_k1_running_a_signer_from_a_tool_call_is_refused_with_the_guard_off(self):
        for fn in SIGNERS:
            cmd = ("python3 -c \"import importlib.machinery as m; d=m.SourceFileLoader('d','scripts/datastash')"
                   f".load_module(); d.{fn}('sync','s1')\"")
            with self.subTest(fn=fn):
                self.assertIsNotNone(kg.entry_reason(ds, self.inp("Bash", {"command": cmd, "description": "x"})))

    def test_k1_a_lone_search_still_passes(self):
        for fn in SIGNERS:
            with self.subTest(fn=fn):
                self.assertIsNone(kg.entry_reason(ds, self.inp("Bash", {"command": f"grep -n '{fn}' scripts/datastash",
                                                                         "description": "search"})))


if __name__ == "__main__":
    unittest.main()
