#!/usr/bin/env python3
"""Offline tests for XLI-470 (plugin 1.0.56): the install command followed by an email (`/datastash:install
you@email.com`, or `datastash install you@email.com`) installs and signs in with that email, never as an agent name.
- Not signed in: the email sign-in's first step, exactly as `datastash sync you@email.com` starts it (the same typed
  check), and the emailed-code line.
- Signed in: the install alone (no name), and one line: this computer is already signed in.
- An argument that is neither a plain name nor an email keeps today's refusal; a plain name is still a name.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli470.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as signin  # noqa: E402
from test_install import ds  # noqa: E402



EMAIL = signin.EMAIL
LINE = "/datastash:install " + EMAIL


class InstallWithEmail(signin.EmailSignIn):
    def no_email_name(self):
        """No agent, key or config anywhere here is named after the email."""
        for _root, dirs, files in os.walk(ds.CONF):
            for n in dirs + files:
                self.assertNotIn("@", n)
                self.assertNotIn("tester", n)

    def test_not_signed_in_starts_the_email_sign_in_and_shows_the_code_line(self):
        v, pid = self.slash(LINE)
        self.assertNotIn("decision", v)  # never the name refusal
        self.assertEqual(v["systemMessage"], ds._plain_typed(ds.CHECK_EMAIL_LINE))
        self.assertIn(ds.CHECK_EMAIL_LINE, v["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn(EMAIL, v["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.calls, [])  # nothing goes out before the transcript shows the person typed it
        self.assertEqual(len(self.spawned), 1)  # one step, handed to the checker once
        self.assertIsNone(ds.load_cmd("s1"))  # no install record: the combined line is never handled a second way
        self.check(pid)
        self.assertEqual(self.paths(), [ds.EMAIL_WAIT_PATH, ds.EMAIL_START_PATH])
        self.assertEqual(self.calls[1][3]["email"], EMAIL)
        self.assertIsNone(self.stop())  # all went well: no extra line
        self.check(pid)  # the same typed line again: the step is spent, nothing more goes out
        self.assertEqual(len(self.calls), 2)
        self.no_email_name()

    def test_the_plain_form_too_and_the_code_installs_this_folders_agent_by_its_own_name(self):
        v, pid = self.prompt("datastash install " + EMAIL.upper())
        self.assertEqual(v["systemMessage"], ds._plain_typed(ds.CHECK_EMAIL_LINE))
        self.check(pid)
        self.assertEqual(self.calls[1][3]["email"], EMAIL)  # lower case, as the typed sync sends it
        _v, pid = self.prompt("datastash sync 482913")
        self.check(pid)
        reg = [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH][0]
        self.assertEqual(reg[3]["name"], "web-app")  # the folder's own name, never the email
        self.assertEqual(self.stop()["systemMessage"], "datastash: Done. " + ds.NEXT_SESSION_LINE)
        self.no_email_name()

    def test_a_line_not_typed_by_the_person_sends_nothing(self):
        _v, pid = self.prompt("datastash install " + EMAIL, source="sdk")
        self.check(pid)
        self.assertEqual(self.calls, [])
        _v, pid = self.slash(LINE, sid="s2", origin=None)
        self.check(pid)
        self.assertEqual(self.calls, [])

    def test_signed_in_it_installs_and_says_so_in_one_line(self):
        self.signed_in_by_code()
        self.stop()
        n = len(self.calls)
        v, _pid = self.slash(LINE)
        self.assertEqual(v["decision"], "block")
        self.assertEqual(v["reason"], "Done. " + ds.ALREADY_SIGNED_IN_LINE)
        self.assertEqual(ds.ALREADY_SIGNED_IN_LINE, "This computer is already signed in.")
        self.assertEqual(len(self.calls), n)  # no second sign-in
        self.no_email_name()

    def test_signed_in_on_the_connector_it_installs_with_no_name_argument(self):
        ds.computer_signed_in = lambda deep=False: True
        v, _pid = self.slash(LINE)
        self.assertEqual(v["systemMessage"], ds.ALREADY_SIGNED_IN_LINE)
        ai = v["hookSpecificOutput"]["additionalContext"]
        self.assertIn('ledger_agent_register with name "web-app"', ai)
        self.assertNotIn(EMAIL, ai)
        self.assertEqual(ds.load_cmd("s1")["name"], "web-app")
        self.assertEqual(self.spawned, [])  # no sign-in step

    def test_a_bad_non_email_argument_still_refuses(self):
        for bad in ("bad!name", "a@b", "x@y.z"):
            v, _pid = self.slash("/datastash:install " + bad)
            self.assertEqual(v["decision"], "block")
            self.assertIn("is not a plain agent name", v["reason"])
        self.assertEqual((self.calls, self.spawned), ([], []))

    def test_a_plain_name_is_still_a_name(self):
        ds.computer_signed_in = lambda deep=False: True
        v, _pid = self.slash("/datastash:install my-agent")
        self.assertIn('ledger_agent_register with name "my-agent"', v["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("systemMessage", v)
        self.assertIsNone(ds.install_email_of("/datastash:install my-agent"))
        self.assertEqual(ds.install_email_of("  /DATASTASH:install " + EMAIL + " "), EMAIL)


for _n in [n for n in vars(signin.EmailSignIn) if n.startswith("test_")]:  # run only this card's tests here
    setattr(InstallWithEmail, _n, None)

if __name__ == "__main__":
    unittest.main()
