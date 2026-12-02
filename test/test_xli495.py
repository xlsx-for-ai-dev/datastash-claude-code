#!/usr/bin/env python3
"""Offline tests for XLI-495 (plugin 1.0.63): the person's sign-in and install turn on the emailed-code login never
ends with a status reminder, even when the model ran a tool in that turn.
Before (1.0.61 and 1.0.62): in the "datastash sync CODE" turn the plugin signs in and sets up the folder's agent with
its key; when the model also ran any tool, the Stop hook saw a tool use and an agent with a key and no status yet, and
asked "update your status (datastash status-set -)", which buried the Done and onboarding lines (v1.0.62 tag run C, O).
Only the connector's install (save_cmd) marked its turn as the person's datastash command; now start_check marks every
sign-in and install step on the login too.
- sync CODE with a tool call: Done + the onboarding line, no reminder.
- sync EMAIL with a tool call (a computer whose folder already has its key): its line, no reminder.
- /datastash:install on an emailed-code login, in a new folder, with a tool call: Done, no reminder.
- An ordinary turn with a tool call still gets the reminder.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli495.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli492 as t492  # noqa: E402  (the module, so its own tests are not collected here)
from test_xli492 import EMAIL, SYNCED_PLAIN, ds  # noqa: E402
import harness  # noqa: E402


from test_install import signed_in_msg  # noqa: E402  XLI-530

class SignInTurnNoReminder(t492.EmailInstallOnboarding):
    def setUp(self):
        super().setUp()
        keep = ds.REMIND_EVERY
        ds.REMIND_EVERY = 0  # every turn is judged on its own (no 10-minute quiet from an earlier reminder)
        self.addCleanup(setattr, ds, "REMIND_EVERY", keep)

    def tool_call(self, sid="s1"):
        """The model runs one harmless tool in the turn (the v1.0.62 tag run's Bash `true`)."""
        self.hook(ds.cmd_agent_tool, {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                      "tool_input": {"command": "true"}, "cwd": self.folder,
                                      "transcript_path": self.transcript(sid)})

    def no_reminder(self, out):
        self.assertNotEqual((out or {}).get("decision"), "block", out)
        self.assertNotIn(ds.STATUS_REMINDER, json.dumps(out))

    def sign_in(self):
        v, pid = self.slash(f"/datastash:install {EMAIL}")
        self.check(pid)
        self.stop()
        v, pid = self.prompt("datastash sync 482913")
        self.tool_call()
        self.check(pid)
        return self.stop()

    def test_sync_code_turn_with_a_tool_call_shows_done_and_onboarding_and_no_reminder(self):
        out = self.sign_in()
        self.no_reminder(out)
        self.assertEqual(out["systemMessage"], signed_in_msg(SYNCED_PLAIN))
        self.assertIsInstance(ds.read_key(ds.agent_for(self.folder)["slug"]), ds.ComputerCall)  # XLI-556

    def test_sync_email_turn_with_a_tool_call_gets_no_reminder(self):
        self.sign_in()
        v, pid = self.prompt(f"datastash sync {EMAIL}", sid="s2")
        self.tool_call("s2")
        self.check(pid)
        out = self.stop("s2")
        self.no_reminder(out)
        # XLI-530 item 1: on a computer already signed in with that email, nothing changes and it says so
        self.assertIn("Already signed in as web-app", json.dumps(out) + json.dumps(v))

    def test_install_on_the_email_login_in_a_new_folder_with_a_tool_call_gets_no_reminder(self):
        self.sign_in()
        first = ds.agent_for(self.folder)
        self.folder = os.path.realpath(harness.tmpdir(self, prefix="second-", dir=os.path.dirname(self.folder)))
        v, _pid = self.slash("/datastash:install", sid="s3")
        self.tool_call("s3")
        out = self.stop("s3")
        self.no_reminder(out)
        # XLI-556: nothing to set up on the computer's sign-in: Done at once; the new folder is its own agent
        self.assertIn("Done.", v["hookSpecificOutput"]["additionalContext"])
        self.assertNotEqual(ds.agent_for(self.folder)["slug"], first["slug"])

    def test_an_ordinary_turn_with_a_tool_call_still_gets_the_reminder(self):
        self.sign_in()
        v, pid = self.prompt("fix the failing test", sid="s4")
        self.tool_call("s4")
        out = self.stop("s4")
        self.no_reminder(out)  # XLI-518: never a Stop hook block; it comes with the next prompt or tool call
        self.assertEqual(ds.take_status_remind("s4"), ds.STATUS_REMINDER)


for _n in [n for c in t492.EmailInstallOnboarding.__mro__ for n in vars(c) if n.startswith("test_")]:
    setattr(SignInTurnNoReminder, _n, None)  # run only this card's tests here


if __name__ == "__main__":
    unittest.main()
