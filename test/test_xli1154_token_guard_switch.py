#!/usr/bin/env python3
"""Offline tests for XLI-1154 (plan ops/plans/xli-1154-plan.md; owner 12-17: the token guard is OFF by default for
everyone; PM ruling Q1: only the exact value "1" of DATASTASH_TOKEN_GUARD turns it on).
Every hook case is decided by the plugin's real hook entry (cmd_agent_tool), as Claude Code calls it before a tool runs
(test_token_guard_exact.GuardCase.reason).
- R1 unset: the ref-86 search of the plugin source (a grep naming the checker's word, piped to head, with a cwd) is
  allowed. Red at the base (refused with TOKEN_DENY).
- R2 unset: running the token helper gets no TOKEN_DENY. Red at the base.
- R3 DATASTASH_TOKEN_GUARD=1: R2's call, a Read of a login access file and R1's command are each refused with
  TOKEN_DENY (bites if the env check is inverted).
- R4 "0", "", "true", " 1", "on": the same as unset (bites if any value but "1" turns it on).
- R5 unset: the file map still never records a login file (bites if the switch moves into token_tool_deny).
- R6 unset (plan v2 G1/G2): the key guard is off too: a Read of a datastash key file and an Edit whose old text names
  a login file (ref-87's shape) pass. Red at the base. With "1" (R3) both are refused as today, failing closed.
- R7 unset (plan v2 G4): the file map still never records a key file (bites if the switch moves into key_path_deny).
Trigger words come only from test/token_guard_words.py (decoded in this process, never on a shell line).
Run: python3 -I test/test_xli1154_token_guard_switch.py"""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import token_guard_words as W  # noqa: E402
from test_token_guard_exact import GuardCase, kp  # noqa: E402
from test_keys import ds  # noqa: E402

ENV = "DATASTASH_TOKEN_GUARD"
CMD = "datastash"
# ref-86's command shape: a plain grep of the plugin's own main script, one alternative being the checker's word, piped.
REF86 = ("cd /home/xpm/x/wt-1131-plugin/plugins/" + CMD + "/scripts && grep -n '_part(\"comp_g\\|files_prompt_context\\|"
         + W.CHECKER + "\\|onboard_tool\\|def cmd_pre_tool\\|PreToolUse' " + CMD + " | head -50")
HELPER_RUN = W.HELPER + " --header"
KEY_FILE = "agent-a.key"  # a datastash key file's name (test_key_guards.py's @KF@)


def env_with(value):
    """os.environ with the setting at value (None: unset)."""
    env = {k: v for k, v in os.environ.items() if k != ENV}
    if value is not None:
        env[ENV] = value
    return mock.patch.dict(os.environ, env, clear=True)


class SwitchCase(GuardCase):
    value = None

    def setUp(self):
        super().setUp()
        p = env_with(self.value)
        p.start()
        self.addCleanup(p.stop)
        self.scripts = os.path.join(self.work, "plugins", CMD, "scripts")
        os.makedirs(self.scripts, exist_ok=True)

    def read_access(self):
        return self.reason("Read", {"file_path": os.path.join(self.work, W.ACCESS_FILE)})

    def edit_naming_login_file(self):
        """ref-87's shape: an Edit of a source file whose old text names a login file (no key folder read)."""
        path = os.path.join(self.scripts, CMD)
        return self.reason("Edit", {"file_path": path, "old_string": f'NAMES = ("{W.ACCESS_FILE}",',
                                    "new_string": f'NAMES = ("{W.ACCESS_FILE}", "x",'})


class OffByDefault(SwitchCase):
    def test_r1_ref86_search_is_allowed(self):
        self.assertIsNone(self.bash(REF86, cwd=self.scripts), "R1: the ref-86 search was refused")

    def test_r2_helper_run_is_not_token_refused(self):
        why = self.bash(HELPER_RUN)
        self.assertFalse((why or "").startswith(ds.TOKEN_DENY), "R2: the helper run got the token refusal")

    def test_r5_file_map_still_skips_login_files(self):
        for name in (W.ACCESS_FILE, W.REFRESH_FILE, W.ANSWER_FILE):
            with self.subTest(file=name[-6:]):
                self.assertTrue(ds.filemap_denied(os.path.join(self.work, name), self.work), "R5: recorded")

    def test_r6_key_guard_is_off_too(self):
        """Plan v2 G1/G2: the key guard is behind the same setting. Red at the base (KEY_DENY)."""
        self.assertIsNone(self.reason("Read", {"file_path": kp(KEY_FILE)}), "R6 key read")
        self.assertIsNone(self.edit_naming_login_file(), "R6 edit naming a login file")

    def test_r7_file_map_still_skips_key_files(self):
        """Plan v2 G4: the file map's strict call keeps the key test whatever the setting."""
        # a plain name in the datastash folder: only the key guard refuses it (the file map's own name tests would
        # refuse a name ending .key whatever the switch does)
        self.assertTrue(ds.filemap_denied(kp("notes.md"), self.work), "R7: key folder file recorded")


class OnWithOne(SwitchCase):
    value = "1"

    def test_r3_helper_run_refused(self):
        self.assertEqual(self.bash(HELPER_RUN), ds.TOKEN_DENY, "R3 helper")

    def test_r3_read_of_login_access_file_refused(self):
        self.assertEqual(self.read_access(), ds.TOKEN_DENY, "R3 read")

    def test_r3_ref86_search_refused(self):
        self.assertEqual(self.bash(REF86, cwd=self.scripts), ds.TOKEN_DENY, "R3 ref-86")

    def test_r3_key_guard_on(self):
        self.assertEqual(self.reason("Read", {"file_path": kp(KEY_FILE)}), ds.KEY_DENY, "R3 key read")
        self.assertIsNotNone(self.edit_naming_login_file(), "R3 edit naming a login file")

    def test_r3_guard_exception_still_fails_closed(self):
        self.assertEqual(self.bash("git status", boom=True), ds.TOKEN_DENY, "R3 fail closed")
        self.assertEqual(self.bash("git status", boom_key=True), ds.KEY_DENY, "R3 key fail closed")


class OtherValuesAreOff(GuardCase):
    def test_r4_values_other_than_one(self):
        scripts = os.path.join(self.work, "plugins", CMD, "scripts")
        os.makedirs(scripts, exist_ok=True)
        for value in ("0", "", "true", " 1", "on", "yes"):
            with self.subTest(value=repr(value)), env_with(value):
                self.assertIsNone(self.bash(REF86, cwd=scripts), "R4 ref-86")
                why = self.bash(HELPER_RUN)
                self.assertFalse((why or "").startswith(ds.TOKEN_DENY), "R4 helper")
                self.assertIsNone(self.reason("Read", {"file_path": kp(KEY_FILE)}), "R4 key read")


if __name__ == "__main__":
    unittest.main()
