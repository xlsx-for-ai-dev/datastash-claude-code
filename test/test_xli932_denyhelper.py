#!/usr/bin/env python3
"""Offline tests for XLI-932b1 T2 (XPM ruling 1+2): ONE helper, ds._secret_tool_deny(inp), in the main file holds
cmd_agent_tool's three deny calls with today's failure handling; cmd_agent_tool and filemap_denied both call it.
G1-G3 pin today's behaviour THROUGH cmd_agent_tool on a PreToolUse Read (green at base and after the change); G4 pins that
filemap_denied goes through the helper and that comp_a_25.py names none of the three deny functions (red at base).
Run: python3 -I test/test_xli932_denyhelper.py"""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds  # noqa: E402

DENY_FUNCS = ("token_tool_deny", "proof_file_deny", "key_path_deny")
PART = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "parts", "comp_a_25.py")


class Pre(Base):
    def setUp(self):
        super().setUp()
        self.world = os.path.realpath(harness.tmpdir(self, prefix="dh-"))
        os.makedirs(os.path.join(self.world, ".git"))
        self.target = os.path.join(self.world, "src", "app.py")
        os.makedirs(os.path.dirname(self.target))
        with open(self.target, "w") as f:
            f.write("x = 1\n")

    def read_input(self):
        return {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Read",
                "tool_input": {"file_path": self.target}, "cwd": self.world}

    def run_read(self):
        inp = self.read_input()
        ds.hook_input = lambda: inp
        return self.run_cmd(ds.cmd_agent_tool, [])

    def deny_reason(self, out):
        self.assertTrue(out.strip(), "the hook printed no deny")
        d = json.loads(out.strip().splitlines()[0])["hookSpecificOutput"]
        self.assertEqual((d["hookEventName"], d["permissionDecision"]), ("PreToolUse", "deny"))
        return d["permissionDecisionReason"]

    def test_control_a_plain_read_is_not_denied(self):
        rc, out, err = self.run_read()
        self.assertEqual(rc, 0)
        self.assertNotIn("deny", out)


class GuardPaths(Pre):
    def test_g1_token_tool_deny_raising_fails_closed_with_token_deny(self):
        def boom(inp):
            raise RuntimeError("cannot tell")
        with mock.patch.object(ds, "token_tool_deny", boom):
            rc, out, err = self.run_read()
        self.assertEqual(self.deny_reason(out), ds.TOKEN_DENY)

    def test_g2_proof_file_deny_raising_is_swallowed_and_key_path_deny_is_still_consulted(self):
        seen = []

        def boom(inp):
            raise RuntimeError("cannot tell")

        def spy(inp):
            seen.append(inp)
            return None
        with mock.patch.object(ds, "proof_file_deny", boom), mock.patch.object(ds, "key_path_deny", spy):
            rc, out, err = self.run_read()
        self.assertEqual(rc, 0)
        self.assertNotIn("deny", out, "a raising proof_file_deny denied the call")
        self.assertEqual(len(seen), 1, "key_path_deny was not consulted after proof_file_deny raised")
        # and a key_path_deny that does deny still wins after the swallowed error
        want = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": "from-key-path"}}
        with mock.patch.object(ds, "proof_file_deny", boom), mock.patch.object(ds, "key_path_deny", lambda i: want):
            rc, out, err = self.run_read()
        self.assertEqual(self.deny_reason(out), "from-key-path")

    def test_g3_key_path_deny_raising_fails_closed_with_key_deny(self):
        def boom(inp):
            raise RuntimeError("cannot tell")
        with mock.patch.object(ds, "key_path_deny", boom):
            rc, out, err = self.run_read()
        self.assertEqual(self.deny_reason(out), ds.KEY_DENY)


class FilemapThroughHelper(Pre):
    def test_g4_filemap_denied_calls_the_helper_once_per_check(self):
        self.assertTrue(callable(getattr(ds, "_secret_tool_deny", None)), "the plugin has no _secret_tool_deny yet")
        self.assertTrue(callable(getattr(ds, "filemap_denied", None)), "the plugin has no filemap_denied yet")
        real = ds._secret_tool_deny
        calls = []

        def spy(inp):
            calls.append(inp)
            return real(inp)
        with mock.patch.object(ds, "_secret_tool_deny", spy):
            self.assertFalse(ds.filemap_denied(self.target, self.world))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0]["tool_input"], {"file_path": self.target})
            self.assertFalse(ds.filemap_denied(self.target, self.world))
            self.assertEqual(len(calls), 2)

    def test_g4_filemap_denied_is_true_when_a_deny_function_denies_or_the_helper_fails_closed(self):
        self.assertTrue(callable(getattr(ds, "_secret_tool_deny", None)), "the plugin has no _secret_tool_deny yet")
        self.assertFalse(ds.filemap_denied(self.target, self.world))
        deny = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": "x"}}
        for name in DENY_FUNCS:
            with self.subTest("denies " + name):
                with mock.patch.object(ds, name, lambda i: deny):
                    self.assertTrue(ds.filemap_denied(self.target, self.world))

        def boom(inp):
            raise RuntimeError("cannot tell")
        for name in ("token_tool_deny", "key_path_deny"):  # the two the helper fails closed on (proof is swallowed)
            with self.subTest("raises " + name):
                with mock.patch.object(ds, name, boom):
                    self.assertTrue(ds.filemap_denied(self.target, self.world))
        with mock.patch.object(ds, "_secret_tool_deny", boom):  # a helper that cannot answer refuses the path
            self.assertTrue(ds.filemap_denied(self.target, self.world))

    def test_g5_strict_helper_fails_closed_on_a_proof_file_deny_error_default_swallows_it(self):
        self.assertTrue(callable(getattr(ds, "_secret_tool_deny", None)), "the plugin has no _secret_tool_deny yet")

        def boom(inp):
            raise RuntimeError("cannot tell")
        inp = self.read_input()
        with mock.patch.object(ds, "proof_file_deny", boom):
            self.assertIsNotNone(ds._secret_tool_deny(inp, strict=True), "strict did not refuse on a proof_file_deny error")
            self.assertIsNone(ds._secret_tool_deny(inp), "the default helper did not swallow a proof_file_deny error")
            self.assertTrue(ds.filemap_denied(self.target, self.world))
            rc, out, err = self.run_read()  # cmd_agent_tool keeps swallowing it (G2)
        self.assertNotIn("deny", out)

    def test_g4_comp_a_25_names_none_of_the_three_deny_functions(self):
        self.assertTrue(os.path.exists(PART), "comp_a_25.py does not exist yet")
        with open(PART, encoding="utf-8") as f:
            text = f.read()
        named = [n for n in DENY_FUNCS if n in text]
        self.assertEqual(named, [], "comp_a_25.py names these: it must go through _secret_tool_deny")
        self.assertTrue("_secret_tool_deny" in text, "comp_a_25.py does not call _secret_tool_deny")


_GUARD_WAS = []


def setUpModule():  # XLI-1154: the token and key guards are off by default; this file tests them switched on
    _GUARD_WAS.append(os.environ.get("DATASTASH_TOKEN_GUARD"))
    os.environ["DATASTASH_TOKEN_GUARD"] = "1"


def tearDownModule():  # puts back what was there (a file that runs another file's tests keeps its own setting)
    was = _GUARD_WAS.pop()
    if was is None:
        os.environ.pop("DATASTASH_TOKEN_GUARD", None)
    else:
        os.environ["DATASTASH_TOKEN_GUARD"] = was


if __name__ == "__main__":
    unittest.main(verbosity=1)
