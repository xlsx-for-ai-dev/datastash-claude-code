#!/usr/bin/env python3
"""XLI-853 (trial tests): the datastash extension for Gemini CLI. The REPO ROOT is the extension: Gemini reads
gemini-extension.json there, the fixed hooks file hooks/hooks.json (one hook, SessionStart only, that runs the plugin
script's own front door `check --host gemini` through ${extensionPath}; no BeforeAgent hook, Plan v1.2) and the context
file plugins/datastash/gemini/GEMINI.md; the connector is Gemini's own (`/mcp auth datastash`). The door is the same one
Codex uses (HOST_HOOK_ARGS): it prints the folder's agent name ("gemini-<folder>") and the server's one-call check-in
rule, and never reaches the Claude session state, a key, a file or the network, even with a Claude Code env and a Gemini
API key in the environment it inherits. The hooks file is FROZEN: its sha256 is pinned here with the card that ruled it.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_gemini_extension.py"""
import ast
import hashlib
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
from test_codex_plugin import (FIRST_REPLY, INSTRUCTION, NO_POLL_WORDS, NOT_WOKEN, SHARED_BULLETS, WORDS, Home,  # noqa: E402
                               docs_under, line_after, load, need, parsed, read, tree)

ROOT = os.path.abspath(os.path.join(HERE, ".."))
PLUGIN = os.path.join(ROOT, "plugins", "datastash")
MANIFEST = os.path.join(ROOT, "gemini-extension.json")
HOOKS_FILE = os.path.join(ROOT, "hooks", "hooks.json")
CONTEXT = os.path.join(PLUGIN, "gemini", "GEMINI.md")
SCRIPT = os.path.join(PLUGIN, "scripts", "datastash")

# THE FROZEN PIN. Change it only under a card that rules the change (the card id goes in HOOKS_RULED_BY): any
# changed extension file (a handler line, a file the hooks use, any other file) makes `gemini extensions update`
# ask the person to consent again; a version bump alone is silent (plan G6: seen on a local-type install; a
# git-type update UNCHECKED).
HOOKS_RULED_BY = "XLI-853"
HOOKS_SHA256 = "4612ffc463557868cf4fac9ef38a345481bfe7cdffaf8797fce76d3254076267"

# Gemini CLI 0.73.0 event names (plan G3): UserPromptSubmit is not one of them. SessionStart ONLY: no BeforeAgent hook
# (XPM ruling 12-09, owner via 852, Plan v1.2: one start hook, not one reminder per prompt).
HOOK_VERBS = {"SessionStart": "check"}
# `python3 -B`: running the hooks writes no bytecode into the installed extension (XPM ruling L1, Plan v1.1).
COMMANDS = {
    "SessionStart": 'python3 -B "${extensionPath}/plugins/datastash/scripts/datastash" check --host gemini || true'}
# The manifest's exact key set (XPM ruling L3, Plan v1.1): no excludeTools, settings or any other key.
MANIFEST_KEYS = {"name", "version", "description", "contextFileName", "mcpServers"}
# What Gemini passes a hook on stdin (look-first facts, section 3).
GEMINI_ENV = {"CLAUDE_CODE_SESSION_ID": "11111111-2222-3333-4444-555555555555", "CLAUDE_PROJECT_DIR": "/home/a/other",
              "CLAUDECODE": "1", "GEMINI_API_KEY": "dummy853", "GEMINI_SESSION_ID": "47a244cf", "GEMINI_CWD": "/home/a/p",
              "GEMINI_PROJECT_DIR": "/home/a/p"}


def hook_input(cwd, event="SessionStart"):
    d = {"session_id": "47a244cf-43f7-4367-bf59-d47658839f26", "transcript_path": "/x/session.jsonl", "cwd": cwd,
         "hook_event_name": event, "timestamp": "2026-12-09T20:42:09.568Z"}
    d.update({"source": "startup"} if event == "SessionStart" else {"prompt": "<hook_context>x</hook_context>\n\nhi"})
    return json.dumps(d)


def expected(event, name):
    lines = ['datastash (plugin for Gemini CLI): your datastash agent name is "%s" (this folder\'s agent).' % name,
             INSTRUCTION]
    lines += [FIRST_REPLY, WORDS]
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": " ".join(lines)}}


def gemini_home(test, inherited=True):
    h = Home(test, inherited=False)
    if inherited:
        h.env.update(GEMINI_ENV)
    return h


# Runs main() of the script with spies on the Claude path's entry points and on every CLAUDE* / GEMINI* env read.
# argv: script, record file, "go" or "stop" (stop: the first Claude-path entry point ends the run), then the arguments.
SPY = r'''
import importlib.machinery, importlib.util, json, os, sys
script, record, mode = sys.argv[1], sys.argv[2], sys.argv[3]
loader = importlib.machinery.SourceFileLoader("ds_gemini_spy", script)
spec = importlib.util.spec_from_loader("ds_gemini_spy", loader)
ds = importlib.util.module_from_spec(spec)
loader.exec_module(ds)
seen = {"reached": [], "env": []}
def spy(name):
    real = getattr(ds, name)
    def f(*a, **k):
        seen["reached"].append(name)
        if mode == "stop":
            raise SystemExit(99)
        return real(*a, **k)
    return f
for n in ("take_agent_flag", "command_table", "switch_at_start", "follow_target", "signin_state", "cmd_check",
          "cmd_prompt"):
    setattr(ds, n, spy(n))
real_getitem = os._Environ.__getitem__
def getitem(self, key):
    if str(key).startswith(("CLAUDE", "GEMINI")):
        seen["env"].append(str(key))
    return real_getitem(self, key)
sys.argv = [script] + sys.argv[4:]
os._Environ.__getitem__ = getitem
rc = 0
try:
    rc = ds.main()
except SystemExit as e:
    rc = e.code
finally:
    os._Environ.__getitem__ = real_getitem
    with open(record, "w") as f:
        json.dump(seen, f)
sys.exit(rc)
'''


class Manifest(unittest.TestCase):
    """the manifest at the repo root, in the form Gemini loads (plan G1, G2, G7, G8)"""

    def test_keys_and_version(self):
        man = load(MANIFEST)
        self.assertEqual(set(man), MANIFEST_KEYS)
        self.assertEqual(man["name"], "datastash")
        from test_app_version import app_version  # XLI-895: never ahead of the Claude version, not equal
        av, claude = app_version(), load(os.path.join(PLUGIN, ".claude-plugin", "plugin.json"))["version"]
        self.assertTrue(av.plain(man["version"]), man["version"])
        self.assertTrue(av.never_ahead(man["version"], claude), (man["version"], claude))
        self.assertEqual(man["contextFileName"], "plugins/datastash/gemini/GEMINI.md")
        need(os.path.join(ROOT, man["contextFileName"]))
        self.assertNotIn("hooks", man)  # no key moves the hooks file (G1); a "hooks" key would be ignored
        self.assertNotIn("commands", man)

    def test_connector_is_the_same_url_with_type_http_and_no_helper_or_credential(self):
        raw = read(MANIFEST)
        claude = load(os.path.join(PLUGIN, ".mcp.json"))["mcpServers"]["datastash"]
        self.assertEqual(json.loads(raw)["mcpServers"], {"datastash": {"url": claude["url"], "type": "http"}})
        for word in ("helper", "header", "bearer", "token", "api_key", "httpurl"):
            self.assertNotIn(word, raw.lower())

    def test_no_second_copy_of_the_script_and_no_gemini_folder_of_hooks(self):
        for d, _dirs, names in os.walk(os.path.join(PLUGIN, "gemini")):
            for n in names:
                self.assertNotEqual(n, "datastash", os.path.join(d, n))
                self.assertNotEqual(n, "hooks.json", os.path.join(d, n))
        self.assertTrue(os.path.isfile(CONTEXT), "missing: plugins/datastash/gemini/GEMINI.md")


class HookFile(unittest.TestCase):
    """the frozen root hooks file: exactly one handler (SessionStart), the script's own command, a failure never
    blocks"""

    def test_the_frozen_pin(self):
        need(HOOKS_FILE)
        with open(HOOKS_FILE, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(got, HOOKS_SHA256, "hooks/hooks.json changed: `gemini extensions update` asks every person to "
                         "consent again. Only a card that rules it re-pins (ruled so far by %s)." % HOOKS_RULED_BY)

    def test_events_and_commands(self):
        cfg = load(HOOKS_FILE)
        self.assertEqual(set(cfg), {"hooks"})
        self.assertEqual(set(cfg["hooks"]), set(HOOK_VERBS))
        self.assertNotIn("UserPromptSubmit", cfg["hooks"])
        handlers = []
        for ev, groups in cfg["hooks"].items():
            self.assertEqual(len(groups), 1)
            self.assertEqual(set(groups[0]), {"hooks"})  # no matcher
            for h in groups[0]["hooks"]:
                handlers.append(h)
                self.assertEqual(h, {"type": "command", "timeout": 10000, "command": COMMANDS[ev]})
        self.assertEqual(len(handlers), 1)
        self.assertNotIn("BeforeAgent", read(HOOKS_FILE))  # no BeforeAgent anywhere (Plan v1.2)
        self.assertTrue(os.path.isfile(SCRIPT))  # what "${extensionPath}/plugins/datastash/scripts/datastash" names

    def test_the_hook_commands_run_through_bash_as_gemini_runs_them(self):
        cfg = load(HOOKS_FILE)
        for ev in HOOK_VERBS:
            with self.subTest(ev):
                h = gemini_home(self)
                cmd = cfg["hooks"][ev][0]["hooks"][0]["command"].replace("${extensionPath}", ROOT)
                p, _ = h.run(["bash", "-c", cmd], hook_input("/home/a/my-proj", ev))
                self.assertEqual((p.returncode, p.stderr), (0, b""))
                self.assertEqual(parsed(p), expected(ev, "gemini-my-proj"))
                gone = cmd.replace(ROOT, os.path.join(h.out, "no-such-copy"))  # the script missing: `|| true` hides rc
                q = subprocess.run(["bash", "-c", gone], input=hook_input("/home/a/p", ev).encode(),
                                   capture_output=True, env=h.env, timeout=30, cwd=h.out)
                self.assertEqual((q.returncode, q.stdout), (0, b""))


class Door(unittest.TestCase):
    """the script's front door for Gemini: Gemini-shaped stdin in, one hookSpecificOutput.additionalContext out"""

    def door(self, h, verb, stdin):
        return h.run(["python3", SCRIPT, verb, "--host", "gemini"], stdin)

    def test_session_start_names_the_folders_agent_and_hands_the_rule(self):
        h = gemini_home(self)
        p, took = self.door(h, "check", hook_input("/home/a/my-proj"))
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode().count("\n"), 1)
        self.assertEqual(parsed(p), expected("SessionStart", "gemini-my-proj"))
        self.assertLess(took, 5)

    def test_agent_names_follow_the_codex_rule_with_the_host_word(self):
        cases = {"/home/a/My Proj!": "gemini-My-Proj", "/": "gemini", "relative/x": "gemini", "/home/a/...": "gemini",
                 "/home/a/" + "x" * 80: "gemini-" + "x" * 33, "/home/a/café": "gemini-caf", "/home/a/p/": "gemini-p"}
        h = gemini_home(self)
        for cwd, name in cases.items():
            with self.subTest(cwd=cwd):
                p, _ = self.door(h, "check", hook_input(cwd))
                self.assertEqual(parsed(p), expected("SessionStart", name))

    def test_wrong_event_or_bad_input_prints_nothing(self):
        cases = {"bad json": ("check", "{not json"), "empty": ("check", ""), "list": ("check", "[1]"),
                 "no event name": ("check", json.dumps({"cwd": "/home/a/p"})),
                 "prompt input to the start door": ("check", hook_input("/home/a/p", "BeforeAgent")),
                 "a codex event name": ("check", hook_input("/home/a/p", "UserPromptSubmit"))}
        h = gemini_home(self)
        for name, (verb, stdin) in cases.items():
            with self.subTest(name):
                p, took = self.door(h, verb, stdin)
                self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))
                self.assertLess(took, 5)
        self.assertEqual(tree(h.home), h.before)

    def test_the_claude_and_gemini_env_changes_nothing_and_nothing_is_written(self):
        plain = gemini_home(self, inherited=False)
        p0, _ = self.door(plain, "check", hook_input("/home/a/my-proj"))
        h = gemini_home(self)
        p1, _ = self.door(h, "check", hook_input("/home/a/my-proj"))
        self.assertEqual(h.env["GEMINI_API_KEY"], "dummy853")  # a dummy value only, never the real key
        self.assertEqual(p1.stdout, p0.stdout)
        self.assertEqual(parsed(p1), expected("SessionStart", "gemini-my-proj"))
        self.assertNotIn(b"dummy853", p1.stdout + p1.stderr)
        self.assertEqual(tree(h.home), h.before)
        self.assertEqual(tree(plain.home), plain.before)

    def run_spy(self, h, mode, *argv, stdin=""):
        spy = os.path.join(h.out, "spy.py")
        record = os.path.join(h.out, "seen.json")
        with open(spy, "w") as f:
            f.write(SPY)
        p, _ = h.run(["python3", "-I", spy, SCRIPT, record, mode] + list(argv), stdin)
        return p, load(record)

    def test_the_claude_path_is_never_reached_and_no_claude_or_gemini_env_is_read(self):
        for verb, ev in (("check", "SessionStart"),):
            with self.subTest(verb):
                h = gemini_home(self)
                p, seen = self.run_spy(h, "go", verb, "--host", "gemini", stdin=hook_input("/home/a/my-proj", ev))
                self.assertEqual(seen, {"reached": [], "env": []})
                self.assertEqual(parsed(p), expected(ev, "gemini-my-proj"))
                self.assertEqual(tree(h.home), h.before)

    def test_other_argument_lists_take_the_claude_path(self):
        """Only the exact argument list is the door: an extra word, the --host=gemini form or `prompt --host gemini`
        (no longer a door form, Plan v1.2) is the Claude path."""
        for argv in (("check", "--host", "gemini", "x"), ("check", "--host=gemini"), ("prompt", "--host", "gemini", "x"),
                     ("prompt", "--host=gemini"), ("prompt", "--host", "gemini")):
            with self.subTest(argv):
                h = gemini_home(self)
                _p, seen = self.run_spy(h, "stop", *argv, stdin=hook_input("/home/a/p"))
                self.assertEqual(seen["reached"], ["take_agent_flag"])

    def test_one_table_with_the_one_codex_row_and_the_one_gemini_row(self):
        mod = ast.parse(plugin_source())
        consts = [n for n in mod.body if isinstance(n, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "HOST_HOOK_ARGS" for t in n.targets)]
        self.assertEqual(len(consts), 1)
        self.assertEqual(ast.literal_eval(consts[0].value), {
            ("check", "--host", "codex"): ("codex", "SessionStart"),
            ("check", "--host", "gemini"): ("gemini", "SessionStart")})
        names = {n.name for n in mod.body if isinstance(n, ast.FunctionDef)}
        self.assertTrue({"app_hook", "app_agent_name"} <= names, "missing app_hook / app_agent_name")
        self.assertEqual(names & {"codex_hook", "codex_agent_name"}, set())  # no second door, no leftover old names
        text = plugin_source()
        for old in ("CODEX_HOOK_ARGS", "CODEX_INSTRUCTION", "CODEX_AGENT_LINE", "CODEX_NOT_NAME"):
            self.assertNotIn(old, text)

    def test_the_door_calls_nothing_that_reads_a_key_file_env_or_network(self):
        mod = ast.parse(plugin_source())
        funcs = {n.name: n for n in mod.body if isinstance(n, ast.FunctionDef)}
        for fn in ("app_hook", "app_agent_name"):
            self.assertTrue(fn in funcs, "the script defines no %s()" % fn)
        names = set()
        for fn in ("app_hook", "app_agent_name"):
            for node in ast.walk(funcs[fn]):
                if isinstance(node, ast.Name):
                    names.add(node.id)
                elif isinstance(node, ast.Attribute):
                    names.add(node.attr)
        self.assertEqual({n for n in names if "environ" in n or "getenv" in n or "open" in n or "subprocess" in n}, set())
        self.assertNotIn("GEMINI_API_KEY", plugin_source().split("def app_hook")[1].split("\ndef main")[0])


class Context(unittest.TestCase):
    """GEMINI.md: the Claude skill's shared Part 1 lines word for word, and no Claude-only step"""

    def test_shared_lines_are_word_for_word(self):
        claude = read(os.path.join(PLUGIN, "skills", "datastash-agent", "SKILL.md"))
        gem = read(CONTEXT)
        part1 = claude.split("\n# Part 1", 1)[1].split("\n## In app chat", 1)[0].splitlines()
        for start in SHARED_BULLETS:
            (line,) = [x for x in part1 if x.startswith(start)]
            self.assertIn("\n" + line + "\n", gem)

    def test_gemini_only_lines_and_no_claude_only_steps(self):
        gem = read(CONTEXT)
        self.assertIn('"gemini-"', gem)
        self.assertIn("/mcp auth datastash", gem)
        for word in ("/datastash:install", "datastash main --on", "headersHelper", "Part 2", "ToolSearch",
                     "datastash fetch", "ledger_agent_key", "ledger_agent_register", "GEMINI_API_KEY", "codex"):
            self.assertNotIn(word, gem)

    def test_no_draft_marker_for_the_owner(self):  # XLI-911
        text = read(CONTEXT)
        self.assertEqual([l for l in text.splitlines() if l.startswith("DRAFT")], [])
        self.assertNotIn("for the owner", text)

    def test_the_not_woken_line_is_in_gemini_md_exactly_once(self):
        """XLI-854 D1: the shared NOT_WOKEN line, word for word, exactly once in GEMINI.md"""
        gem = read(CONTEXT)
        self.assertIn("\n" + NOT_WOKEN + "\n", gem)  # a whole line
        self.assertEqual(gem.count(NOT_WOKEN), 1)  # once (str.count does not overlap: two adjacent lines count as one)

    def test_the_not_woken_line_sits_directly_before_not_in_gemini_cli_yet(self):
        """XLI-854 T3 (Q4): NOT_WOKEN's line is the line directly before the "Not in Gemini CLI yet" line"""
        nxt = line_after(read(CONTEXT), NOT_WOKEN)
        self.assertEqual(nxt[:len("- Not in Gemini CLI yet:")], "- Not in Gemini CLI yet:")

    def test_gemini_docs_name_no_poll_or_watch_step_and_the_manifest_no_readme(self):
        """XLI-854 D2, widened in T3: no *.md anywhere under plugins/datastash/gemini/, nor the manifest's
        contextFileName, names a watch, Monitor-loop or poll step; the manifest names no README"""
        found = docs_under(os.path.join(PLUGIN, "gemini"))
        self.assertIn(CONTEXT, found)  # the glob found the known doc: no empty pass
        named = load(MANIFEST).get("contextFileName")
        self.assertIsInstance(named, str)
        docs = sorted(set(found) | {os.path.join(ROOT, named)})
        for path in docs:
            with self.subTest(os.path.relpath(path, ROOT)):
                text = read(path).lower()
                self.assertEqual([w for w in NO_POLL_WORDS if w in text], [])
        self.assertNotIn("readme", read(MANIFEST).lower())


if __name__ == "__main__":
    unittest.main()
