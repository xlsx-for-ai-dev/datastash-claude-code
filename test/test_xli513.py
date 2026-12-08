#!/usr/bin/env python3
"""Offline tests for XLI-513: during the emailed-code sign-in the model called the datastash connector's own
authenticate tool (Claude Code's pseudo-tool for a server that needs OAuth); the plugin's hook refused it, the refusal
showed, and the model talked about it. e2e-real.sh check E did not see it (it reads only hook notes and model text).
1. The e2e check (test/e2e_signin_calls.py): a transcript or a pane that shows a call to a datastash connector's
   authenticate or complete_authentication tool fails; a clean one passes. Fixtures are trimmed from the real 1.0.130,
   1.0.131 and 1.0.133 e2e-real runs (test/fixtures/xli513/; no email, no code).
2. The model-facing text of the email sign-in turn names both tools and says never to call them: the install command's
   own text and the plugin's sign-in step note (LOGIN_STEP_AI, so LOGIN_SHOWN_AI too).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli513.py"""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ds  # noqa: E402
import e2e_signin_calls as calls  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "xli513")
PLUGIN = os.path.join(os.path.dirname(HERE), "plugins", "datastash")
TOOL = os.path.join(HERE, "e2e_signin_calls.py")
WANT = ("Never call the datastash connector's authenticate or complete_authentication tool: that is Claude Code's "
        "browser sign-in, which datastash does not use.")


def run(*args, stdin=""):
    r = subprocess.run([sys.executable, "-I", TOOL, *args], input=stdin, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout


class E2ECheck(unittest.TestCase):
    def test_the_1_0_131_transcript_fails_naming_both_tools(self):
        rc, out = run("transcripts", os.path.join(FIX))
        self.assertEqual(rc, 1, out)
        self.assertIn("authenticate called (session signin-c)", out)
        self.assertIn("complete_authentication called (session signin-c)", out)

    def test_a_transcript_with_only_other_calls_passes(self):
        d = os.path.join(ds.CONF, "clean-projects")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(FIX, "clean.jsonl")) as src, open(os.path.join(d, "s.jsonl"), "w") as dst:
            dst.write(src.read())
        self.assertEqual(run("transcripts", d), (0, "none\n"))

    def test_the_1_0_130_pane_fails_and_the_1_0_133_pane_passes(self):
        with open(os.path.join(FIX, "pane-1.0.130-C.txt")) as f:
            rc, out = run("pane", stdin=f.read())
        self.assertEqual(rc, 1)
        self.assertIn("plugin:datastash:datastash - authenticate (MCP)", out)
        with open(os.path.join(FIX, "pane-1.0.133-C.txt")) as f:
            self.assertEqual(run("pane", stdin=f.read()), (0, ""))

    def test_the_check_names_the_same_tools_as_the_plugins_own_guard(self):
        for name in ("mcp__plugin_datastash_datastash__authenticate", "mcp__datastash__complete_authentication",
                     "mcp__claude_ai_datastash__authenticate", "mcp__plugin_datastash_datastash__ledger_rows_get",
                     "mcp__other__authenticate", "Bash", ""):
            self.assertEqual(calls.signin_tool(name), ds._connector_signin_tool(name), name)


class SigninToolsText(unittest.TestCase):
    def test_the_sign_in_step_note_names_both_tools(self):
        self.assertEqual(ds.SIGNIN_TOOLS_AI, WANT)
        self.assertIn(WANT, ds.LOGIN_STEP_AI)
        self.assertIn(WANT, ds.LOGIN_SHOWN_AI.format(line=ds.ASKING_CODE_LINE))  # the install EMAIL turn's note

    def test_the_install_commands_own_text_names_both_tools(self):
        with open(os.path.join(PLUGIN, "commands", "install.md")) as f:
            self.assertIn(WANT, f.read())


if __name__ == "__main__":
    unittest.main()
