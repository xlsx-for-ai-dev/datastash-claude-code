#!/usr/bin/env python3
"""XLI-905 slice 1 (trial tests): the datastash plugin for Antigravity CLI (agy). The REPO ROOT is the plugin: agy reads
.antigravity-plugin/plugin.json (name, version, description only), the plugin's own mcp_config.json (the datastash remote
server, no credential of any kind: the person signs in with /plugin, datastash, Sign in) and the always-on rule file
rules/AGENTS.md (no frontmatter). XLI-916 adds ONE hook, the root hooks.json "datastash-mcp-allow" (PreToolUse only; its
tests live in test_antigravity_hook.py), and the Gemini hooks file hooks/hooks.json is untouched (its pin lives in
test_gemini_extension.py). AGENTS.md's shared section must equal GEMINI.md's
shared section line for line (the XLI-853 drift pattern). Files the card adds are existence-asserted (step 4), so each
case is red at the base by an assertion, never an import or collection error.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_antigravity_plugin.py"""
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_codex_plugin import NO_POLL_WORDS, NOT_WOKEN, line_after, load, need, read  # noqa: E402
from test_gemini_extension import HOOKS_FILE, HOOKS_SHA256  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, ".."))
PLUGIN = os.path.join(ROOT, "plugins", "datastash")
MANIFEST = os.path.join(ROOT, ".antigravity-plugin", "plugin.json")
MCP_CONFIG = os.path.join(ROOT, "mcp_config.json")
RULES = os.path.join(ROOT, "rules", "AGENTS.md")
GEMINI_MD = os.path.join(PLUGIN, "gemini", "GEMINI.md")
CLAUDE_MANIFEST = os.path.join(PLUGIN, ".claude-plugin", "plugin.json")

MANIFEST_KEYS = {"name", "version", "description"}
SIGN_IN_LINE = ("- Connector missing or needing sign-in: tell the person, in one line, to sign datastash in for Antigravity CLI "
                "by typing `/plugin`, picking datastash and choosing Sign in, then wait for them. Never sign in for them.")
SHARED_START = "## Shared rules"
HOST_START = "## Antigravity CLI only"
GEMINI_HOST_START = "## Gemini CLI only"
# Words no part of the connector entry may carry: it holds the server url and nothing else.
CREDENTIAL_WORDS = ("header", "token", "authorization", "bearer", "apikey", "api_key", "env", "clientid", "client_id",
                    "secret", "password", "oauth")


def section(text, start, end):
    """the lines from the line starting with `start` up to (not including) the line starting with `end`; a missing or
    repeated heading fails as an assertion"""
    lines = text.splitlines()
    first = [i for i, x in enumerate(lines) if x.startswith(start)]
    last = [i for i, x in enumerate(lines) if x.startswith(end)]
    if len(first) != 1 or len(last) != 1 or last[0] <= first[0]:
        raise AssertionError("headings %r / %r not found once each, in order" % (start, end))
    return lines[first[0]:last[0]]


class Manifest(unittest.TestCase):
    """.antigravity-plugin/plugin.json: the keys agy needs and nothing else"""

    def test_exact_keys_and_version_never_ahead_of_the_claude_plugins(self):
        man = load(MANIFEST)
        self.assertEqual(set(man), MANIFEST_KEYS)
        self.assertEqual(man["name"], "datastash")
        from test_app_version import app_version  # XLI-895: never ahead of the Claude version, not equal
        av, claude = app_version(), load(CLAUDE_MANIFEST)["version"]
        self.assertTrue(av.plain(man["version"]), man["version"])
        self.assertTrue(av.never_ahead(man["version"], claude), (man["version"], claude))
        self.assertIsInstance(man["description"], str)
        self.assertTrue(man["description"].strip())

    def test_no_second_manifest_at_the_root(self):
        need(MANIFEST)  # the precedence rule makes .antigravity-plugin/ the one manifest; a root plugin.json is not added
        self.assertFalse(os.path.exists(os.path.join(ROOT, "plugin.json")))


class McpConfig(unittest.TestCase):
    """mcp_config.json at the repo root: the one datastash server, no credential"""

    def test_exactly_one_datastash_server_with_the_prod_url(self):
        cfg = load(MCP_CONFIG)
        claude = load(os.path.join(PLUGIN, ".mcp.json"))["mcpServers"]["datastash"]
        self.assertEqual(claude["url"], "https://getdatastash.com/mcp")
        self.assertEqual(set(cfg), {"mcpServers"})
        self.assertEqual(cfg["mcpServers"], {"datastash": {"serverUrl": claude["url"]}})

    def test_no_credential_like_word_anywhere(self):
        raw = read(MCP_CONFIG).lower()
        for word in CREDENTIAL_WORDS:
            self.assertNotIn(word, raw)


class Rules(unittest.TestCase):
    """rules/AGENTS.md: always-on, no frontmatter, the shared lines word for word, the Antigravity CLI lines"""

    def test_exists_without_frontmatter_and_names_the_host(self):
        text = read(RULES)
        self.assertFalse(text.lstrip().startswith("---"))
        self.assertIn("Antigravity CLI", text)
        self.assertIn('"agy-"', text)

    def test_shared_section_equals_gemini_mds_shared_section(self):
        mine = section(read(RULES), SHARED_START, HOST_START)
        theirs = section(read(GEMINI_MD), SHARED_START, GEMINI_HOST_START)
        self.assertEqual(mine, theirs)

    def test_host_section_signs_in_through_plugin_sign_in_and_names_no_other_host(self):
        """XLI-916 T2: the one sign-in line says /plugin > datastash > Sign in (not /mcp, not Authenticate)"""
        text = read(RULES)
        host = text.split(HOST_START, 1)[1]
        line = [x for x in host.splitlines() if x.startswith("- Connector missing or needing sign-in:")]
        self.assertEqual(line, [SIGN_IN_LINE])
        self.assertNotIn("/mcp", line[0])
        self.assertNotIn("Authenticate", line[0])
        self.assertNotIn("/mcp auth", text)
        for word in ("gemini", "codex"):
            self.assertNotIn(word, text.lower())
        for word in ("/datastash:install", "datastash main --on", "headersHelper", "Part 2", "ToolSearch", "datastash fetch",
                     "ledger_agent_key", "ledger_agent_register", "API_KEY"):
            self.assertNotIn(word, text)

    def test_host_section_carries_the_checkin_line_and_the_agy_name_rule(self):
        """XLI-905 T3 (review F1): with no hook, these lines alone carry the check-in behaviour. They are derived from
        GEMINI.md's host section, so a drift in either file fails here."""
        mine = read(RULES).split(HOST_START, 1)[1].splitlines()
        theirs = read(GEMINI_MD).split(GEMINI_HOST_START, 1)[1].splitlines()
        checkin = [x for x in theirs if x.startswith("- Before every reply, make one `checkin` call")]
        self.assertEqual(len(checkin), 1)
        self.assertNotIn("emini", checkin[0])  # the line names no host; if it ever does, this case needs the host word swapped
        self.assertIn(checkin[0], mine)  # (i) the checkin line, and in it the first-reply unread-count sentence
        self.assertIn("tell the person in one line how many unread inbox messages the check-in names.", checkin[0])
        name = [x for x in theirs if x.startswith("- You are this folder's datastash agent.")]
        self.assertEqual(len(name), 1)
        want = name[0].split(" A note at session start")[0].replace("gemini", "agy")
        self.assertIn(want, mine)  # (iii) the "agy-" name and folder rule, as GEMINI.md's with gemini -> agy
        self.assertIn('(just "agy" when nothing is left)', want)  # (ii) the fallback name
        self.assertIn('(just "agy" when nothing is left)', "\n".join(mine))

    def test_no_session_start_note_since_slice_1_has_no_hook(self):
        host = read(RULES).split(HOST_START, 1)[1]
        self.assertNotIn("A note at session start", host)

    def test_the_not_woken_line_is_there_once_directly_before_not_in_antigravity_cli_yet(self):
        text = read(RULES)
        self.assertIn("\n" + NOT_WOKEN + "\n", text)
        self.assertEqual(text.count(NOT_WOKEN), 1)
        nxt = line_after(text, NOT_WOKEN)
        self.assertEqual(nxt[:len("- Not in Antigravity CLI yet:")], "- Not in Antigravity CLI yet:")

    def test_no_poll_or_watch_step_and_no_readme(self):
        text = read(RULES).lower()
        self.assertEqual([w for w in NO_POLL_WORDS if w in text], [])

    def test_typed_dds_line_is_there(self):
        self.assertIn("- Typed dds commands work here:", read(RULES))

    def test_no_draft_marker_for_the_owner(self):  # XLI-911
        text = read(RULES)
        self.assertEqual([l for l in text.splitlines() if l.startswith("DRAFT")], [])
        self.assertNotIn("for the owner", text)


class RootHook(unittest.TestCase):
    """XLI-916: the root hooks.json holds exactly one hook, PreToolUse only (no SessionStart: the rule file still carries
    the check-in), and the Gemini hooks file is the pinned one"""

    def test_root_hooks_json_has_exactly_the_one_pre_tool_use_hook(self):
        path = os.path.join(ROOT, "hooks.json")
        need(path)
        hooks = load(path)
        self.assertEqual(list(hooks), ["datastash-mcp-allow"])
        self.assertEqual(list(hooks["datastash-mcp-allow"]), ["PreToolUse"])

    def test_gemini_hooks_file_is_unchanged(self):
        need(MANIFEST)
        with open(HOOKS_FILE, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), HOOKS_SHA256)


if __name__ == "__main__":
    unittest.main()
