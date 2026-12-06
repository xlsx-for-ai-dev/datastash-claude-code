#!/usr/bin/env python3
"""Offline tests for XLI-585 (the install delete line, D1): the plugin's own folder auto-setup is gone, nothing still
calls it, and nothing promises a setup that no longer happens.
- The 13 D1 names are absent from the script (its names and its string literals): cmd_auto_name, auto_setup_wake,
  auto_setup_due, AUTO_SETUP_AI, AUTO_SETUP_RETRY, AUTO_SETUP_WAIT, login_setup_kick, fleet_setup_kick,
  cmd_fleet_setup, SETUP_REFUSED_LINE, unlink_made_stray, likely_stray, _parent_without.
- The commands "auto-name" and "fleet-setup" are absent from the command table, the help text and every command's
  usage, the skill's SKILL.md, README.md and test/*.sh.
- No test reads, patches or saves a D1 name (test/*.py, except the files that name the words on purpose).
- Counted trims: on an old emailed-code login, and on a keyed sign-in, a folder with no agent gets the "type
  /datastash:install" line once and no "sets it up itself" / "setting it up" text anywhere (session start, the
  listener, doctor, the unlinked notice): nothing sets a folder up by itself there any more.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_nothing_calls_d1.py"""
import ast
import glob
import io
import json
import os
import re
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import KEY, OWN  # noqa: E402
from test_xli504 import KEY2, PROOF, PROOF2, SPARE, Base504, ds  # noqa: E402

ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "plugins", "datastash", "scripts", "datastash")
SKILL = os.path.join(ROOT, "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")
README = os.path.join(ROOT, "README.md")
GONE = ("cmd_auto_name", "auto_setup_wake", "auto_setup_due", "AUTO_SETUP_AI", "AUTO_SETUP_RETRY", "AUTO_SETUP_WAIT",
        "login_setup_kick", "fleet_setup_kick", "cmd_fleet_setup", "SETUP_REFUSED_LINE", "unlink_made_stray",
        "likely_stray", "_parent_without")
COMMANDS = ("auto-name", "fleet-setup")
# These name the D1 words on purpose (the ratchet's list and baseline, absence asserts, the key-guard fixture).
NAMES_ON_PURPOSE = ("test_old_key_ratchet.py", "old_key_ratchet_baseline.json", "test_skill.py", "test_xli637.py",
                    "key_guard_refusals.json", os.path.basename(__file__))
SETUP_WORDS = ("sets it up itself", "setting it up", "sets it up by itself", "sets this folder's agent up",
               "sets the agent up itself")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class NamesGone(unittest.TestCase):
    def test_no_d1_name_or_literal_left_in_the_script(self):
        tree = ast.parse(_read(SCRIPT))
        names, texts = set(), []
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                names.add(n.id)
            elif isinstance(n, ast.Attribute):
                names.add(n.attr)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(n.name)
            elif isinstance(n, ast.arg):
                names.add(n.arg)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str):
                texts.append(n.value)
        self.assertEqual(sorted(g for g in GONE if g in names or any(g in t for t in texts)), [])
        self.assertEqual(sorted(c for c in COMMANDS if any(re.search(rf"(?<![\w-]){c}(?![\w-])", t) for t in texts)),
                         [])

    def test_the_commands_are_gone_from_the_table_help_and_usage(self):
        table = ds.command_table()
        self.assertEqual([c for c in COMMANDS if c in table], [])
        self.assertEqual([c for c in COMMANDS if c in (ds.__doc__ or "")], [])
        for cmd in table:
            text = ds.command_usage(cmd) or ""
            self.assertEqual([c for c in COMMANDS if c in text], [], cmd)
        for c in COMMANDS:
            self.assertNotIn("usage:", ds.command_usage(c))  # no help entry of its own any more
        self.assertEqual([c for c in COMMANDS if c in ds.CLEAN_DS_MAIN_OK], [])

    def test_skill_readme_and_shell_tests_name_neither_command(self):
        left = []
        for path in [SKILL, README] + sorted(glob.glob(os.path.join(HERE, "*.sh"))):
            text = _read(path)
            left += [(os.path.basename(path), c) for c in COMMANDS if c in text]
            left += [(os.path.basename(path), g) for g in GONE if g in text]
        self.assertEqual(left, [])

    def test_no_test_reads_patches_or_saves_a_d1_name(self):
        uses = re.compile(r"(?:\bds\.|getattr\(\s*ds\s*,\s*[\"']|[\"'])(" + "|".join(map(re.escape, GONE)) + r")\b")
        left = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            if os.path.basename(path) in NAMES_ON_PURPOSE:
                continue
            for i, line in enumerate(_read(path).splitlines(), 1):
                left += [f"{os.path.basename(path)}:{i}: {m}" for m in uses.findall(line)]
        self.assertEqual(left, [])


class NoSetupPromise(Base504):
    """Counted trims: no setup promise where nothing sets a folder up by itself any more."""

    def no_setup_words(self, text, where):
        for w in SETUP_WORDS:
            self.assertNotIn(w, text, where)

    def session_start(self, sid="s1"):
        inp = self.start_inp(sid)
        out = self.hook(ds.cmd_check, inp)
        return inp, json.dumps(out or {})

    def listen(self, sid="s1"):
        inp = {"session_id": sid, "cwd": self.folder, "hook_event_name": "Stop"}
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = ds._listen_start(inp, None, None)
        return rc, err.getvalue()

    def test_an_old_emailed_code_login_is_told_to_type_install_once_and_promised_nothing(self):
        self.signed_in()  # the emailed code before 1.0.97: no computer credential
        self.assertFalse(ds.computer_cred())
        inp, start = self.session_start()
        self.no_setup_words(start, "session start")
        self.assertEqual(start.count("/datastash:install"), 1, start)
        self.assertIsNone(ds.no_agent_setup_note(inp, self.folder, ds.this_session(inp)))
        self.no_setup_words(ds.doctor_agent_line(self.folder, None), "doctor")
        rc, err = self.listen()
        self.assertEqual(rc, 2)  # the one wake
        self.no_setup_words(err, "listener")
        self.assertIn(ds.notice_text("oldlogin"), err)
        self.assertEqual(self.listen(), (0, ""))  # told once
        self.assertEqual([c for c in self.calls if c[1] in (ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH, ds.PICKUP_PATH)],
                         [])

    def test_a_keyed_sign_in_is_promised_nothing(self):
        ds.user_name = lambda: "dev"  # a person's login: the two agents with no folder are never the home folder's
        self.add("alpha", OWN, KEY, PROOF)
        self.add("beta", SPARE, KEY2, PROOF2)
        ds.write_private(ds._signin_check_path(), json.dumps({"state": "in", "at": int(time.time()), "how": "test"}))
        self.assertEqual(ds.signin_known(), "in")
        inp, start = self.session_start()
        self.no_setup_words(start, "session start")
        self.assertIsNone(ds.no_agent_setup_note(inp, self.folder, ds.this_session(inp)))
        self.no_setup_words(ds.doctor_agent_line(self.folder, None), "doctor")
        me = ds.this_session({"session_id": "s-keyed"})
        self.no_setup_words(" ".join(ds._no_agent_notices(self.folder, me)), "unlinked notice")
        self.no_setup_words(ds.notice_text("unlinked", names=["alpha", "beta"], setup=False), "notice text")
        self.assertFalse(ds._sets_up_here(self.folder, me))


if __name__ == "__main__":
    unittest.main()
