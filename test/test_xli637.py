#!/usr/bin/env python3
"""Offline tests for XLI-637 (install delete E0): test/e2e-install.sh step 5 no longer runs the plugin's agent-name
picker (D1 deletes it). In its place step 5 checks that the not-signed-in /datastash:install registered no agent, in
the plugin's own public words: "datastash status" says "no linked agents on this machine". The step reads no file.
Here the step's own shell function runs on a throwaway HOME against this repo's plugin: a fresh HOME passes, a HOME
where an agent was saved (through the plugin's own code) does not.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli637.py"""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402

E2E = os.path.join(HERE, "e2e-install.sh")
PLUGIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
NO_AGENT = "no linked agents on this machine"


def e2e_text():
    with open(E2E, encoding="utf-8") as f:
        return f.read()


def shell_part(text, name):
    """One top-level function or variable line of the e2e script, as written there ("" when it is not there)."""
    m = re.search(rf"^{re.escape(name)}\(\) \{{.*?^\}}\n", text, re.S | re.M) or \
        re.search(rf"^{re.escape(name)}=.*\n", text, re.M)
    return m.group(0) if m else ""


class StepFiveText(unittest.TestCase):
    def test_no_agent_name_picker_run(self):
        text = e2e_text()
        self.assertNotIn("auto-name", text)
        self.assertNotIn("the agent name picked here", text)
        self.assertNotRegex(text, r'"\$want"|\bwant=')

    def test_step_five_checks_no_agent_registered(self):
        text = e2e_text()
        self.assertIn("the not-signed-in install registered no agent", text)
        self.assertIn(f'NO_AGENT_LINE="{NO_AGENT}"', text)
        # the sign-in line check stays as it was
        self.assertIn('pane | grep -qF -- "dds sync you@email.com"', text)


class StepFiveRuns(unittest.TestCase):
    """The step's agent_state function, run as the e2e runs it, on a fresh throwaway HOME."""

    def setUp(self):
        root = harness.tmpdir(self, prefix="xli637-")
        self.home = os.path.join(root, "sam")
        self.dir = os.path.join(self.home, "code", "web-app")
        os.makedirs(self.dir)
        self.env = dict(os.environ, HOME=self.home, DATASTASH_CONFIG_DIR=os.path.join(root, "ds"),
                        DATASTASH_NO_NETWORK="1")

    def state(self):
        text = e2e_text()
        parts = [shell_part(text, n) for n in ("cfg_dir", "cfg_env", "NO_AGENT_LINE", "agent_state")]
        self.assertTrue(all(parts), "e2e-install.sh lacks cfg_dir, cfg_env, NO_AGENT_LINE or agent_state")
        script = "CONFIG_SUB=\n" + "".join(parts) + 'agent_state "$1" "$2" "$3"\n'
        out = subprocess.run(["bash", "-c", script, "bash", self.home, self.dir, os.path.realpath(PLUGIN)],
                             env=self.env, capture_output=True, text=True, timeout=120)
        return out.stdout.splitlines()

    def test_fresh_not_signed_in_home_has_no_agent(self):
        self.assertIn(NO_AGENT, self.state())

    def test_a_saved_agent_is_seen(self):
        save = ("import importlib.machinery, importlib.util, sys\n"
                "l = importlib.machinery.SourceFileLoader('dsm', sys.argv[1])\n"
                "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('dsm', l))\n"
                "l.exec_module(m)\n"
                "m.save_agent('web-app', '11111111-1111-4111-8111-111111111111', 'ldgr_ag_test637',\n"
                "             '22222222-2222-4222-8222-222222222222', sys.argv[2])\n")
        subprocess.run([sys.executable, "-I", "-c", save, os.path.realpath(PLUGIN), self.dir], env=self.env,
                       check=True, capture_output=True, timeout=120)
        lines = self.state()
        self.assertNotIn(NO_AGENT, lines)
        self.assertTrue(any(line.startswith('"web-app": workbook ') for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
