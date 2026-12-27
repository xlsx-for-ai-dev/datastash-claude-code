#!/usr/bin/env python3
"""Offline tests for XLI-492 (plugin 1.0.61): the email-code install shows the install onboarding (owner 11-25: after
EVERY install's Done line, one step at a time).
- "/datastash:install EMAIL", then the emailed code: the Done line, then the onboarding line on its own line: the
  Synced line and its one ask (the code sign-in is the person's typed datastash sync), or the sync line while sync is
  off on this computer. Never the second post with it.
- The person's "status of all my agents" after it: the status, then the feature list (Who's online among it).
- The code alone ("datastash sync EMAIL", then the code) that installs this folder's agent: the same.
- /datastash:install on an emailed-code login (a new key, or this folder's key already here): the same, every install.
- No install (a sign-in only, or a failed install): no onboarding line.
- The plugin's own surface shows no markdown: the phrase to type is in quotes there.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli492.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import EMAIL, EmailSignIn, ds  # noqa: E402
from test_install import OWN, WB, signed_in_msg  # noqa: E402

SYNCED_PLAIN = 'Synced. Want to see what all your agents are doing right now? Say "status of all my agents".'
SYNC_PLAIN = ('Type "dds sync" to keep your agents\' status, what you tell them to remember, and your data as '
              'you go.')
Q2 = "Who's online"


class EmailInstallOnboarding(EmailSignIn):
    def setUp(self):
        super().setUp()
        self.keep = {k: getattr(ds, k) for k in ("HOURS_PATH", "HOURS_RUN_PATH", "ONBOARD_PAD")}
        ds.HOURS_PATH = os.path.join(ds.CONF, "hours-estimate.json")
        ds.HOURS_RUN_PATH = os.path.join(ds.STATE, "hours-run.json")
        ds.ONBOARD_PAD = 0.3
        os.makedirs(ds.STATE, exist_ok=True)
        try:
            os.remove(ds.CONSENT_PATH)  # a fresh computer: nothing chosen here yet
        except OSError:
            pass

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(ds, k, v)
        super().tearDown()

    def install_by_email(self):
        v, pid = self.slash(f"/datastash:install {EMAIL}")
        self.assertEqual(v.get("systemMessage"), ds.ASKING_CODE_LINE)  # XLI-488: the plugin's own first line
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))
        v, pid = self.prompt("datastash sync 482913")
        self.check(pid)
        return self.stop()["systemMessage"]

    def test_the_approved_lines_are_unchanged(self):
        self.assertEqual(ds._plain_typed(ds.SYNCED_LINE), SYNCED_PLAIN)
        self.assertEqual(ds._plain_typed(ds.SYNC_TYPE_LINE), SYNC_PLAIN)

    def test_install_with_email_then_code_shows_done_then_question_one_alone(self):
        msg = self.install_by_email()
        self.assertEqual(msg, signed_in_msg(SYNCED_PLAIN))
        self.assertNotIn(Q2, msg)  # one ask at a time
        self.assertNotIn("**", msg)  # no markdown on the plugin's own surface
        self.assertEqual(ds.onboard_state("s1")["stage"], "status")

    def test_question_two_comes_only_after_the_answer(self):
        self.install_by_email()
        out, _ = self.prompt("status of all my agents")
        shown = json.dumps(out)
        self.assertIn(ds.features_post(), out["hookSpecificOutput"]["additionalContext"])
        self.assertIn(Q2, shown)
        self.assertEqual(ds.onboard_state("s1")["stage"], "done")

    def test_sync_off_here_shows_the_sync_line_instead(self):
        ds.record_keep_all(False, "typed")  # the person said no to keeping on this computer before: never turned on
        msg = self.install_by_email()
        self.assertEqual(msg, signed_in_msg(SYNC_PLAIN))
        self.assertNotIn("Synced.", msg)
        self.assertEqual(ds.onboard_state("s1")["stage"], "sync")

    def test_the_code_alone_that_installs_shows_it_too(self):
        msg = self.signed_in_by_code() and self.stop()["systemMessage"]
        self.assertEqual(msg, signed_in_msg(SYNCED_PLAIN))

    def test_a_sign_in_with_no_folder_agent_has_no_onboarding(self):
        lines = ds.email_sign_in_code("s9", "482913", None, None)  # no code asked in s9: refused, nothing installed
        self.assertEqual(lines, [ds.NO_CODE_ASKED_LINE])
        self.assertEqual(ds.onboard_state("s9"), {})

    def test_a_failed_install_has_no_onboarding(self):
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_name_taken"})
        msg = self.install_by_email()
        taken = ds.server_refused({"code": "agent_name_taken"}, ds.INSTALL_FAILED_LINE) + " " + ds.NAME_STEP
        self.assertEqual(msg, signed_in_msg(failed=taken))  # XLI-530: the sign-in stands; XLI-1376: the server's line + the step
        self.assertEqual(ds.onboard_state("s1"), {})

    def test_every_install_on_the_login_shows_it_again(self):
        self.install_by_email()
        self.prompt("status of all my agents")
        self.assertEqual(ds.onboard_state("s1")["stage"], "done")
        v, _pid = self.slash("/datastash:install")  # this folder's key is here: done at once, by the plugin
        self.assertNotIn("decision", v)  # XLI-530 item 2: the plugin's own notice, never a blocked prompt
        self.assertEqual(v["systemMessage"], "Done.\n" + SYNCED_PLAIN)
        self.assertEqual(ds.onboard_state("s1")["stage"], "status")
        v, _pid = self.slash(f"/datastash:install {EMAIL}")  # signed in already: the same, and says so
        self.assertEqual(v["systemMessage"], "Done. " + ds.ALREADY_SIGNED_IN_LINE + "\n" + SYNCED_PLAIN)  # XLI-530

    def test_a_new_key_on_the_login_shows_it_after_done(self):
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_name_taken"})
        self.install_by_email()  # signed in, no agent yet
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN,
                                                      "name": "web-app", "notes_tabs": [{"workbook_id": WB}]})
        v, pid = self.slash("/datastash:install")
        self.assertIn("Setting up.", v["hookSpecificOutput"]["additionalContext"])
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], "datastash: Done.\n" + SYNCED_PLAIN)
        self.assertEqual(ds.onboard_state("s1")["stage"], "status")

    def test_the_counter_starts_with_the_email_install(self):
        kicked = []
        keep = ds.hours_kick
        ds.hours_kick = lambda: kicked.append(1)
        try:
            self.slash(f"/datastash:install {EMAIL}")
        finally:
            ds.hours_kick = keep
        self.assertEqual(kicked, [1])


if __name__ == "__main__":
    unittest.main()
