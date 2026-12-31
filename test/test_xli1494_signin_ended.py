#!/usr/bin/env python3
"""Offline tests for XLI-1494: a refused agent key on a computer the plugin KNOWS was signed out says the sign-in ended.
Before: the dead notice always said "the agent was switched off, or a newer key was issued"; now, with signed-out.json
on file and no login, it says "this computer's sign-in ended on <day>". Every other case keeps the old why.
No network; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli1494_signin_ended.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli493 import ACCESS, GRANT, LOGIN_ANSWER, REFRESH, NewFolderKey, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

AGENT = {"name": "work-3", "slug": "work-3"}
OLD_WHY, FIX = "newer key was issued", "**dds sync you@email.com**"


class SignInEnded(NewFolderKey):
    def setUp(self):
        super().setUp()
        self.saved.setdefault("SIGNED_OUT_FILE", ds.SIGNED_OUT_FILE)
        ds.SIGNED_OUT_FILE = os.path.join(ds.CONF, "signed-out.json")
        for p in (ds.SIGNED_OUT_FILE,):
            if os.path.exists(p):
                os.remove(p)

    def signed_out(self, at="2026-12-22T11:08:49Z"):
        os.makedirs(ds.CONF, exist_ok=True)
        ds.write_private(ds.SIGNED_OUT_FILE, json.dumps({"at": at, "why": "copied"}))

    def text(self):
        return ds.notice_text("dead", agent=AGENT)

    def test_signed_out_with_a_day_says_the_sign_in_ended(self):
        self.signed_out()
        t = self.text()
        self.assertIn("this computer's sign-in ended on 2026-12-22", t)
        self.assertIn(FIX, t)
        self.assertNotIn(OLD_WHY, t)

    def test_signed_out_without_a_day_says_it_without_a_date(self):
        self.signed_out(at=None)
        t = self.text()
        self.assertIn("this computer's sign-in ended, so datastash refused its key", t)
        self.assertNotIn("date unknown", t)
        self.assertNotRegex(t, r"\d{4}-\d{2}-\d{2}")

    def test_no_login_and_no_signed_out_file_keeps_the_old_why(self):
        t = self.text()
        self.assertIn(OLD_WHY, t)
        self.assertNotIn("sign-in ended", t)
        self.assertIn(ds.KEY_FIX_SIGNIN, t)

    def test_a_login_keeps_the_old_text(self):
        self.signed_out()
        self.signed_in()
        t = self.text()
        self.assertIn(OLD_WHY, t)
        self.assertNotIn("sign-in ended", t)
        self.assertIn(ds.KEY_FIX_SIGNED, t)

    def test_private_agent_with_no_file_keeps_the_old_why(self):
        self.saved.setdefault("agent_private", ds.agent_private)
        ds.agent_private = lambda a: True
        t = self.text()
        self.assertIn(OLD_WHY, t)
        self.assertNotIn("sign-in ended", t)
        self.assertIn(ds.KEY_FIX_PRIVATE, t)


for _n in [n for n in vars(NewFolderKey) if n.startswith("test_")]:  # run only this card's tests here
    setattr(SignInEnded, _n, None)

if __name__ == "__main__":
    unittest.main()
