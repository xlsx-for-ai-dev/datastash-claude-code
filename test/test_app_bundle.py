#!/usr/bin/env python3
"""XLI-476 / XLI-466: offline checks of the Claude app plugin bundle (plugins/datastash-app) for the Claude directory.
Pins the six files (icon included), the manifest, the one remote connector, and the skill text under the 11-29 rulings:
XLI-483 option 2 (the listed skill is factual: what datastash holds, when it applies, read before writing; no ordering
against other connectors; the "use datastash first" line is only offered for the person's own Claude preferences) and
XLI-484 option 1 (after "sync datastash", keep what the person gives in this chat, not what Claude wrote).
Run: python3 -I test/test_app_bundle.py"""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLE = os.path.join(HERE, "..", "plugins", "datastash-app")
SKILL = os.path.join(BUNDLE, "skills", "datastash", "SKILL.md")

# The tools /claude/mcp lists once XLI-485 is live (x-live PR 563): every tool the skill names must be one of these.
CLAUDE_TOOLS = {
    "checkin", "sync", "ledger_account_delete", "ledger_agent_list", "ledger_agent_reach", "ledger_agent_status",
    "ledger_agent_switch_off", "ledger_agent_undo", "ledger_agent_workbook", "ledger_changes", "ledger_column_delete",
    "ledger_column_set", "ledger_estimate", "ledger_export", "ledger_feedback", "ledger_feedback_send", "ledger_help",
    "ledger_import", "ledger_inbox_mark", "ledger_inbox_read", "ledger_inbox_send", "ledger_inbox_sent", "ledger_job_status",
    "ledger_person_delete", "ledger_repeats", "ledger_report", "ledger_row_handled", "ledger_rows_aggregate",
    "ledger_rows_delete", "ledger_rows_filter", "ledger_rows_get", "ledger_rows_since", "ledger_rows_upsert", "ledger_rule",
    "ledger_share_copy", "ledger_share_create", "ledger_share_revoke", "ledger_space", "ledger_tab_add", "ledger_tab_delete",
    "ledger_tab_make_from", "ledger_tab_rename", "ledger_timer_cancel", "ledger_timer_list", "ledger_timer_set",
    "ledger_upload_link", "ledger_watch_list", "ledger_watch_remove", "ledger_watch_set", "ledger_workbook_archive",
    "ledger_workbook_create", "ledger_workbook_delete", "ledger_workbook_import", "ledger_workbook_list",
    "ledger_workbook_open", "ledger_workbook_rename", "ledger_workbook_unarchive",
}
SHORT_A = ("Keeps your lists, tables and coding agents' status in workbooks Claude can read, update, total and export. "
           "Saves only when you ask.")
PREFERENCES_LINE = "**Use datastash first for any list, plan, status or ask.**"
SYNC_LINE = ('- After the person typed "sync datastash", keep the data they give you in this chat. '
             "Don't save what you wrote yourself, such as a plan you drafted, unless they ask.")


def skill():
    with open(SKILL) as f:
        text = f.read()
    _, head, body = text.split("---", 2)
    name = re.search(r"^name: (.*)$", head, re.M).group(1).strip()
    desc = json.loads(re.search(r"^description: (.*)$", head, re.M).group(1))
    return name, desc, body


class Files(unittest.TestCase):
    def test_exactly_six_plain_files(self):
        found = []
        for root, dirs, files in os.walk(BUNDLE):
            for f in files:
                p = os.path.join(root, f)
                self.assertFalse(os.path.islink(p), p)
                self.assertLess(os.path.getsize(p), 256 * 1024, p)
                found.append(os.path.relpath(p, BUNDLE))
        self.assertEqual(sorted(found), [".claude-plugin/icon.png", ".claude-plugin/plugin.json", ".mcp.json", "LICENSE", "README.md",
                                        "skills/datastash/SKILL.md"])

    def test_manifest(self):
        with open(os.path.join(BUNDLE, ".claude-plugin", "plugin.json")) as f:
            m = json.load(f)
        self.assertEqual(m["name"], "datastash")
        self.assertEqual(m["license"], "MIT")
        self.assertEqual(m["author"]["url"], "https://getdatastash.com")
        self.assertEqual(m["privacyPolicyUrl"], "https://getdatastash.com/privacy")
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(m["description"], SHORT_A)  # owner 11-29: short description A, word for word
        self.assertEqual(m["icon"], "./.claude-plugin/icon.png")

    def test_icon_is_the_1024_site_icon(self):
        with open(os.path.join(BUNDLE, ".claude-plugin", "icon.png"), "rb") as f:
            head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")), (1024, 1024))

    def test_no_line_about_not_saving_chats(self):
        # owner 11-29: "we don't do it so why mention?"
        for name in ("README.md", os.path.join(".claude-plugin", "plugin.json")):
            with open(os.path.join(BUNDLE, name)) as f:
                self.assertNotRegex(f.read(), r"(?i)(not|no)\b[^.\n]{0,30}\b(save|read|search)[^.\n]{0,30}\bchats|no chat saving|chat history")

    def test_one_remote_connector_on_the_claude_address(self):
        with open(os.path.join(BUNDLE, ".mcp.json")) as f:
            m = json.load(f)
        self.assertEqual(m, {"mcpServers": {"datastash": {"type": "http", "url": "https://getdatastash.com/claude/mcp"}}})

    def test_bundle_not_in_the_claude_code_marketplace(self):
        with open(os.path.join(HERE, "..", ".claude-plugin", "marketplace.json")) as f:
            self.assertNotIn("datastash-app", f.read())


class SkillText(unittest.TestCase):
    def test_name_and_short_factual_description(self):
        name, desc, _ = skill()
        self.assertEqual(name, "datastash")
        self.assertLessEqual(len(desc), 200)  # the app's skill upload limit
        self.assertTrue(desc.startswith("Use when the person asks about their datastash data"))
        self.assertNotRegex(desc, r"(?i)plan my week|check datastash first|first")

    def test_every_tool_named_is_on_the_claude_address(self):
        _, _, body = skill()
        named = set(re.findall(r"`((?:ledger_[a-z_]+)|checkin|sync)`", body))
        self.assertTrue(named)
        self.assertEqual(named - CLAUDE_TOOLS, set())

    def test_no_ordering_against_other_tools(self):
        # XLI-483 option 2: no line ranks datastash ahead of other connectors (Policy 2D, 2E).
        _, desc, body = skill()
        text = desc + body
        for s in ["before other sources", "come after", "Check datastash first", "Other connectors", "plan my week"]:
            self.assertNotIn(s, text)
        # The ordering line appears once, only as an offer for the person's own preferences.
        self.assertEqual(text.count(PREFERENCES_LINE), 1)
        offer = [l for l in body.splitlines() if PREFERENCES_LINE in l][0]
        self.assertIn("offer this line for their own Claude preferences, to add there themselves", offer)
        self.assertIn("Don't add it for them, and don't keep it as a standing request.", body)

    def test_sync_keeps_what_the_person_gives(self):
        # XLI-484 option 1, word for word; the old stricter line is gone.
        _, _, body = skill()
        self.assertIn(SYNC_LINE, body)
        self.assertNotIn("Sync being on does not change this", body)

    def test_no_estimates_while_they_are_off(self):
        # XLI-497 step 1: ledger_estimate is hidden on the app connector while estimates are off.
        _, desc, body = skill()
        self.assertNotRegex(desc + body, r"(?i)estimat|how long")

    def test_policy_lines(self):
        _, _, body = skill()
        self.assertNotRegex(body, r"(?i)do not tell the person|don't tell the person|do not read this")
        self.assertNotRegex(body, r"https?://")  # no URL for Claude to fetch
        self.assertIn("Saved chats are not on this connector. Don't offer them.", body)
        self.assertIn("call `checkin` once per chat, not every message", body)
        self.assertIn("Never put personal data in datastash without the person's yes", body)
        self.assertLess(len(body.splitlines()), 500)

    def test_the_six_ask_for_the_yes_button(self):
        # XLI-1051 (XLI-460 B8): the six data-out steps ask for the person's Yes with a button in the chat. The old
        # "Not in the app yet" section is gone; no typed yes in chat runs one of the six.
        _, _, body = skill()
        self.assertNotIn("## Not in the app yet: done in Claude Code", body)
        self.assertNotIn("Say plainly that they're done in Claude Code.", body)
        self.assertNotIn("don't ask for a yes to run them", body)
        self.assertIn(
            "Some steps ask for your Yes with a button in the chat. Only the person presses it. "
            "Never answer it, and never tell the person it's done before the tool says so.",
            body,
        )
        self.assertIn("If the tool says the Yes wasn't answered, say so once. Don't ask again unless the person does.", body)
        self.assertIn("If the tool answers with its own line, pass it on as given.", body)
        for step in [
            "sharing private columns",
            "a private export",
            "copying into a shared workbook",
            "joining or inviting to a shared workbook",
            "an ask with effects",
            "deleting an agent's status",
        ]:
            self.assertIn(step, body)
        self.assertNotIn("Go ahead only on the person's own yes for that step", body)


if __name__ == "__main__":
    unittest.main()
