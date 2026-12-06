#!/usr/bin/env python3
"""XLI-659: the Cursor hooks pack (cursor/). A beforeSubmitPrompt hook that hands Cursor's model the server's one-call
instruction (XLI-535), so no pasted User Rule is needed. No network call, no credential, no turn number; a failure
never blocks the person's prompt.
Run: python3 -m pytest -q test/test_cursor_hooks.py"""
import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
HOOK = os.path.join(ROOT, "cursor", "datastash-hook")
HOOKS_JSON = os.path.join(ROOT, "cursor", "hooks.json")
README = os.path.join(ROOT, "cursor", "README.md")

# Copied word for word from the server: senoff/x-live src/mcp/tool-text.ts:104, APP_ONE_CALL_INSTRUCTION (XLI-535).
# A server wording change is copied here and into cursor/datastash-hook in the same pass.
APP_ONE_CALL_INSTRUCTION = (
    "Before every reply, make one datastash call to check in, with your agent name and the chat key datastash last "
    "gave you. In that same call, send what you did in your previous turn: two or three plain sentences, and the "
    "person's message with your reply. Make no datastash call at the end of a turn. Say something was saved only when "
    "datastash's answer says so.")

SAMPLE = {"conversation_id": "c1", "generation_id": "g1", "model": "m", "prompt": "hi",
          "hook_event_name": "beforeSubmitPrompt", "workspace_roots": ["/tmp/some-project"]}


def run_hook(stdin_text, home):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home}
    t0 = time.monotonic()
    p = subprocess.run([HOOK], input=stdin_text.encode(), capture_output=True, env=env, timeout=10)
    return p, time.monotonic() - t0


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cursor-hook-")

    def tearDown(self):
        for root, dirs, _ in os.walk(self.home):
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o700)
                except OSError:
                    pass
        os.chmod(self.home, 0o700)
        shutil.rmtree(self.home, ignore_errors=True)


class OneStartCallInstruction(Base):
    """the Cursor before-prompt hook hands the model one start-call instruction"""

    def test_the_cursor_before_prompt_hook_hands_the_model_one_start_call_instruction(self):
        p, took = run_hook(json.dumps(SAMPLE), self.home)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout.decode())
        ctx = out["additional_context"]
        self.assertEqual(ctx.count(APP_ONE_CALL_INSTRUCTION), 1)
        self.assertTrue(ctx.startswith(APP_ONE_CALL_INSTRUCTION))
        self.assertLess(len(ctx), 10000)
        self.assertNotIn("continue", out)
        self.assertNotIn("user_message", out)
        self.assertLess(took, 5)

    def test_no_turn_number_and_no_chat_key_when_none_is_known(self):
        p, _ = run_hook(json.dumps(SAMPLE), self.home)
        ctx = json.loads(p.stdout.decode())["additional_context"]
        self.assertNotIn("turn ", ctx.replace("previous turn", "").replace("end of a turn", ""))
        self.assertNotIn("Your chat key is", ctx)

    def test_a_known_chat_key_is_handed_on_once(self):
        state = os.path.join(self.home, ".cursor", "datastash-state")
        os.makedirs(state, mode=0o700)
        with open(os.path.join(state, "c1.json"), "w") as f:
            json.dump({"chat_key": "ck_abc123"}, f)
        p, _ = run_hook(json.dumps(SAMPLE), self.home)
        ctx = json.loads(p.stdout.decode())["additional_context"]
        self.assertEqual(ctx, APP_ONE_CALL_INSTRUCTION + "\n\nYour chat key is ck_abc123.")
        other = dict(SAMPLE, conversation_id="c2")
        ctx2 = json.loads(run_hook(json.dumps(other), self.home)[0].stdout.decode())["additional_context"]
        self.assertEqual(ctx2, APP_ONE_CALL_INSTRUCTION)


class NeverBlocks(Base):
    """a hook failure never blocks the person's prompt"""

    def assert_harmless(self, p, took):
        self.assertEqual(p.returncode, 0, p.stderr)
        text = p.stdout.decode().strip()
        if text:
            out = json.loads(text)
            self.assertIsInstance(out, dict)
            self.assertNotIn("continue", out)
            self.assertNotIn("user_message", out)
        self.assertLess(took, 5)

    def test_a_hook_failure_never_blocks_the_persons_prompt(self):
        cases = {"bad json": "{not json", "empty stdin": "", "a list": "[1, 2]", "junk ids": '{"conversation_id": 5}'}
        for name, stdin_text in cases.items():
            with self.subTest(name):
                p, took = run_hook(stdin_text, self.home)
                self.assert_harmless(p, took)

    def test_bad_json_prints_an_empty_object(self):
        p, _ = run_hook("{not json", self.home)
        self.assertEqual(p.stdout.decode().strip(), "{}")

    def test_unwritable_home(self):
        locked = os.path.join(self.home, "ro")
        os.makedirs(locked)
        os.chmod(locked, 0o500)
        p, took = run_hook(json.dumps(SAMPLE), locked)
        self.assert_harmless(p, took)

    def test_junk_state_file(self):
        state = os.path.join(self.home, ".cursor", "datastash-state")
        os.makedirs(state, mode=0o700)
        for junk in (b"\x00\xffnot json", b"[1,2]", b'{"chat_key": 7}', b'{"chat_key": "a\\nb Your chat key"}'):
            with self.subTest(junk=junk):
                with open(os.path.join(state, "c1.json"), "wb") as f:
                    f.write(junk)
                p, took = run_hook(json.dumps(SAMPLE), self.home)
                self.assert_harmless(p, took)
                ctx = json.loads(p.stdout.decode()).get("additional_context", "")
                self.assertNotIn("Your chat key is", ctx)

    def test_a_strange_conversation_id_never_leaves_the_state_folder(self):
        bad = dict(SAMPLE, conversation_id="../../escape")
        p, took = run_hook(json.dumps(bad), self.home)
        self.assert_harmless(p, took)
        self.assertFalse(os.path.exists(os.path.join(self.home, "escape.json")))


class NoSecret(unittest.TestCase):
    """the hook reads and stores no secret"""

    def test_the_hook_reads_and_stores_no_secret(self):
        with open(HOOK) as f:
            src = f.read()
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertFalse(imported & {"urllib", "http", "socket", "ssl", "requests", "subprocess", "asyncio"}, imported)
        self.assertNotIn("environ", src.replace('os.environ.get("HOME")', ""))
        self.assertNotIn("getenv", src)
        for word in ("mcp.json", "Bearer", "authorization", "api_key", "token", "DS_KEY"):
            self.assertNotIn(word.lower(), src.lower())

    def test_state_folder_and_files_are_private(self):
        home = tempfile.mkdtemp(prefix="cursor-hook-")
        try:
            state = os.path.join(home, ".cursor", "datastash-state")
            os.makedirs(state, mode=0o755)
            os.chmod(state, 0o755)
            with open(os.path.join(state, "c1.json"), "w") as f:
                json.dump({"chat_key": "ck_1"}, f)
            run_hook(json.dumps(SAMPLE), home)
            self.assertEqual(stat.S_IMODE(os.stat(state).st_mode), 0o700)
        finally:
            shutil.rmtree(home, ignore_errors=True)


class PackFiles(unittest.TestCase):
    def test_hooks_json_has_version_1_before_prompt_and_a_5_second_timeout(self):
        with open(HOOKS_JSON) as f:
            raw = f.read()
        cfg = json.loads(raw)
        self.assertEqual(cfg["version"], 1)
        entries = cfg["hooks"]["beforeSubmitPrompt"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["timeout"], 5)
        self.assertIn("datastash-hook", entries[0]["command"])
        self.assertEqual(set(cfg["hooks"]), {"beforeSubmitPrompt"})
        self.assertNotIn("failClosed", raw)

    def test_hook_file_is_executable_and_tracked_so(self):
        self.assertTrue(os.access(HOOK, os.X_OK))
        p = subprocess.run(["git", "-C", ROOT, "ls-files", "-s", "cursor/datastash-hook"], capture_output=True, text=True)
        self.assertTrue(p.stdout.startswith("100755"), p.stdout)

    @unittest.skipUnless(os.path.exists(README), "README held back until its wording is approved")
    def test_readme_install_refuses_an_existing_hooks_file(self):
        with open(README) as f:
            text = f.read()
        self.assertIn("~/.cursor/hooks.json", text)
        self.assertIn("already", text.lower())
        self.assertIn("does NOT", text)
        for word in ("secure", "locked", "$"):
            self.assertNotIn(word, text.lower() if word != "$" else text.replace("$HOME", ""))


if __name__ == "__main__":
    unittest.main()
