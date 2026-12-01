#!/usr/bin/env python3
"""Offline tests for XLI-456 (plugin 1.0.55): every place a person reads the sign-in step says it is needed on every
machine they are using: the /datastash:install line, the no-connector line, the not-signed-in setup line, the skill's
fallback line, doctor's fix, the full-DDS A4 step and the README's setup steps. The code step is unchanged.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli456.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ds  # noqa: E402
import harness  # noqa: E402,F401

ROOT = os.path.join(HERE, "..")
PLUGIN = os.path.join(ROOT, "plugins", "datastash")
LINE = "Type **dds sync you@email.com** on every machine you are using."  # XLI-530 item 7: the dds form
WORDS = "dds sync you@email.com** on every machine you are using"


def read(*p):
    with open(os.path.join(*p)) as f:
        return f.read()


class EveryMachine(unittest.TestCase):
    def test_the_install_and_connector_lines(self):
        self.assertEqual(ds.SIGN_IN_FIRST_LINE, LINE)
        self.assertEqual(ds.NO_CONNECTOR_LINE, LINE)
        self.assertIn(LINE, ds.INSTALL_AI)

    def test_the_not_signed_in_setup_line(self):
        # XLI-530 item 3 (review 2, XPM ruling 1): the first session's one fixed ask; the code line comes after the email
        self.assertEqual(ds.NOT_SIGNED_IN_LINE,
                         "datastash is installed but this computer is not signed in. Type your email to sign in.")
        self.assertIn("type just the code", ds.CHECK_EMAIL_LINE)
        self.assertIn(ds.NOT_SIGNED_IN_LINE, ds.NOT_SIGNED_IN_AI)

    def test_the_skill_fallback_line(self):
        self.assertIn(f'tell the person exactly: "{LINE}"', read(PLUGIN, "skills", "datastash-agent", "SKILL.md"))

    def test_doctor_fix_and_the_a4_step(self):
        proj = os.path.join(os.environ["HOME"], "proj-456")
        os.makedirs(proj, exist_ok=True)
        found = {f["id"]: f for f in ds.setup_findings(proj)}
        self.assertIn("on every machine they are using", found["not_signed_in"]["steps"])
        self.assertIn("dds sync you@email.com", found["not_signed_in"]["steps"])
        a4 = [i for i in ds.dds_items() if i[0] == "A4"][0]
        self.assertIn(WORDS, a4[3])

    def test_the_readme_setup_steps(self):
        readme = read(ROOT, "README.md")
        install = readme.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("type just your email, then just the 6-digit", install)  # XLI-530 item 3
        self.assertIn("**dds sync you@email.com** and **dds sync CODE** do the same", install)

    def test_the_code_step_is_unchanged(self):
        self.assertEqual(ds.CHECK_EMAIL_LINE, "Check your email for a 6-digit code. Then type just the code here.")  # XLI-530


if __name__ == "__main__":
    unittest.main()
