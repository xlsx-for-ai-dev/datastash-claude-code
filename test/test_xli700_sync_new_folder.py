#!/usr/bin/env python3
"""Offline tests for XLI-700: the person's typed "dds sync" on this computer's emailed-code login never says "Synced."
when nothing reached datastash.
- No agent of this folder (no own key, no folder agent on the computer's sign-in), none anywhere on this computer: no
  call, the plain "Not synced here" line, never the Synced line; keeping and timers on as before, sync and session
  saving NOT recorded on, the onboarding stays at its sync step (T3).
- The same with keyed agents of other folders on this computer: still no call and the same line (T3b).
- Unchanged (green guards): this folder's own keyed agent (one start call, its proof, Synced; T4), this folder's agent
  on the computer's sign-in (one start call on the folder door for it, Synced; T5), datastash unreachable (the one
  plain Not done line; T6).
No network; a throwaway HOME and config folder, enforced by test/harness.py. The script is loaded only by the existing
harness (test_email_signin's ds).
Run: python3 -I test/test_xli700_sync_new_folder.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS  # noqa: E402
from test_install import OWN  # noqa: E402
from test_xli492 import SYNCED_PLAIN, ds  # noqa: E402
import test_xli494  # noqa: E402  (a module name, so its test class is not collected here again)

# The card's answer (plan Amendment 2, A2-2), as the plugin's own surface shows it (no markdown: the phrase in quotes)
NOT_SYNCED_PLAIN = ('Not synced here: this folder has no datastash agent of its own, so nothing was sent. Type "dds sync" '
                    'in a folder whose agent is already set up.')
FOLDER_AGENT = "0f0f0f0f-1111-4222-8333-944445555fff"  # made-up id of this folder's agent on the computer's sign-in


class SyncWithNoAgentHere(test_xli494.SyncAfterEmailSignIn):
    def signed_in_without_an_agent_here(self):
        """Signed in by email (keeping said no before, so sync is off), this folder's agent refused: no key here."""
        ds.record_keep_all(False, "typed")
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_name_taken"})
        self.install_by_email()
        self.assertIsNone(ds._keyed_here(self.folder))
        self.assertFalse(ds.sync_on())
        self.sessions_before, self.onboard_before = ds.sessions_on(), ds.onboard_state("s1")

    def assert_not_synced(self, stop):
        self.assertEqual(self.sync_calls(), [])  # nothing sent to datastash
        self.assertEqual(stop["systemMessage"], "datastash: " + NOT_SYNCED_PLAIN)
        self.assertNotIn("Synced.", stop["systemMessage"])
        self.assertNotIn(SYNCED_PLAIN, stop["systemMessage"])
        self.assertFalse(ds.sync_on())  # sync is not recorded on here
        self.assertEqual(ds.sessions_on(), self.sessions_before)  # session saving not turned on
        self.assertIsNot(ds.sessions_on(), True)
        self.assertEqual(ds.onboard_state("s1"), self.onboard_before)  # the onboarding does not move on
        self.assertEqual(ds.keep_state(), "yes")  # keeping and timers on here, as before
        self.assertIs((ds.timers_choice() or {}).get("on"), True)

    def test_t3_no_agent_anywhere_on_this_computer_sends_nothing_and_says_not_synced(self):
        self.signed_in_without_an_agent_here()
        self.assertEqual(ds._keyed_agents(), [])  # no keyed agent anywhere on this computer
        _v, _pid, stop = self.typed_sync("dds sync")
        self.assert_not_synced(stop)

    def test_t3b_keyed_agents_of_other_folders_are_not_used(self):
        self.kept_off_then_signed_in()  # this folder's own agent, keyed; sync off here
        other = os.path.join(os.path.dirname(self.folder), "new-folder")
        os.makedirs(other)
        self.folder = other  # the person's next session is in a new folder with no agent of its own
        self.session_in(other)
        self.assertIsNone(ds._keyed_here(other))
        self.assertTrue(ds._keyed_agents())  # another folder's keyed agent is on this computer
        self.sessions_before = ds.sessions_on()
        self.calls.clear()
        _v, _pid, stop = self.typed_sync("dds sync")
        self.assertEqual(self.sync_calls(), [])  # never a proof signed for another folder's agent
        self.assertEqual(stop["systemMessage"], "datastash: " + NOT_SYNCED_PLAIN)
        self.assertNotIn("Synced.", stop["systemMessage"])
        self.assertFalse(ds.sync_on())

    def test_t4_own_keyed_agent_still_syncs_with_one_call(self):
        self.kept_off_then_signed_in()
        _v, pid, stop = self.typed_sync("dds sync")
        self.assertEqual(stop["systemMessage"], "datastash: " + SYNCED_PLAIN)
        calls = self.sync_calls()
        self.assertEqual(len(calls), 1)
        _m, _p, key, body = calls[0]
        self.assertEqual(key, ACCESS)
        args = body["params"]["arguments"]
        self.assertEqual((args["action"], args["typed_proof"]["agent_id"], args["typed_proof"]["prompt_id"]),
                         ("start", OWN.lower(), pid))
        self.assertTrue(ds.sync_on())
        self.assertEqual(ds.onboard_state("s1")["stage"], "status")

    def test_t5_folder_agent_on_the_computer_sign_in_still_syncs_with_one_call(self):
        self.signed_in_without_an_agent_here()
        ds.computer_cred = lambda: True  # the computer's sign-in: this folder already is its agent (datastash's)
        looked = []
        ds.folder_agent_id = lambda here, me=None: looked.append(here) or FOLDER_AGENT
        _v, pid, stop = self.typed_sync("dds sync")
        self.assertEqual(looked, [self.folder])
        self.assertEqual(stop["systemMessage"], "datastash: " + SYNCED_PLAIN)
        calls = self.sync_calls()
        self.assertEqual(len(calls), 1)
        args = calls[0][3]["params"]["arguments"]
        self.assertEqual((args["action"], args["typed_proof"]["agent_id"], args["typed_proof"]["prompt_id"]),
                         ("start", FOLDER_AGENT, pid))
        self.assertTrue(ds.sync_on())

    def test_t6_datastash_unreachable_is_the_one_not_done_line(self):
        self.kept_off_then_signed_in()
        self.answers[ds.MCP_PATH] = (503, {})
        _v, _pid, stop = self.typed_sync("dds sync")
        self.assertEqual(len(self.sync_calls()), 1)
        self.assertEqual(stop["systemMessage"], "datastash: " + ds._plain_typed(ds.LOGIN_SYNC_FAILED_LINE))
        self.assertNotIn("Synced.", stop["systemMessage"])
        self.assertFalse(ds.sync_on())


for _name in dir(test_xli494.SyncAfterEmailSignIn):  # the base classes' own tests run in their files, not again here
    if _name.startswith("test_") and _name not in vars(SyncWithNoAgentHere):
        setattr(SyncWithNoAgentHere, _name, None)

if __name__ == "__main__":
    unittest.main()
