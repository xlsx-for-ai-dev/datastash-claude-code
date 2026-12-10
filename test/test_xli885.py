#!/usr/bin/env python3
"""XLI-885: the Claude Code skill's Inbox section teaches the XLI-879 inbox read fields (plan v1, picks QA-QG).
Model-facing text only: the "## Inbox" section of plugins/datastash/skills/datastash-agent/SKILL.md names the fresh-read
fields (hidden, hidden_hint, other_workbooks, after=0), cursor use (more, cursor, same door), the "no new messages is
not nothing came" rule, and the handled-only sent state. Field names are literals equal to the x-live server
(inbox.ts hiddenHint/unseenMail/otherWorkbooksUnread, sent reply handled and handled_at).
Run: python3 -I test/test_xli885.py"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")


def skill():
    with open(SKILL) as f:
        return f.read()


def inbox():
    """The text of the "## Inbox" section: its heading to the next heading."""
    m = re.search(r"^## Inbox\n(.*?)(?=^#{1,3} )", skill(), re.M | re.S)
    assert m, "the skill has a '## Inbox' section"
    return m.group(1)


def bullet(prefix):
    """The one Inbox bullet that starts with this text, or ''."""
    for line in inbox().split("\n"):
        if line.startswith(prefix):
            return line
    return ""


class InboxTeachesTheReadFields(unittest.TestCase):
    def test_the_read_bullet_names_the_cursor_paging_and_the_one_door(self):
        read = bullet("- Read:")
        self.assertNotEqual(read, "", "an Inbox bullet starting '- Read:'")
        for needle in ("`after`", "`more`", "`cursor`", "no `after`", "unread", "same read"):
            self.assertIn(needle, read)
        for needle in ("`message_id`", "`from`", "`subject`", "`message`", "`status`"):
            self.assertIn(needle, read)

    def test_a_read_with_no_after_teaches_hidden_hidden_hint_after_0_and_other_workbooks(self):
        text = inbox()
        for needle in ("`hidden`", "`hidden_hint`", "`after=0`", "`other_workbooks`", "`workbook_id`", "`name`",
                       "`unread`"):
            self.assertIn(needle, text)
        fresh = next((ln for ln in text.split("\n") if "`hidden_hint`" in ln), "")
        self.assertIn("no `after`", fresh)
        self.assertIn("A read with `after` carries neither", fresh)

    def test_no_new_messages_is_not_nothing_came(self):
        text = inbox()
        self.assertIn("nothing came", text)
        line = next((ln for ln in text.split("\n") if "nothing came" in ln), "")
        self.assertIn("`messages` is empty", line)
        self.assertIn("`hidden`", line)
        self.assertIn("`other_workbooks`", line)

    def test_the_sent_line_teaches_handled_and_handled_at_and_that_read_is_not_said(self):
        sent = next((ln for ln in inbox().split("\n") if "/api/v1/agent/inbox/sent" in ln), "")
        self.assertNotEqual(sent, "", "the sent line is in the Inbox section")
        for needle in ("`handled`", "`handled_at`", "does not say whether it was read"):
            self.assertIn(needle, sent)

    def test_the_watch_lines_are_still_there(self):
        text = skill()
        self.assertIn("run `datastash watch --person` in a background monitor", text)
        _, part2 = text.split("# Part 2", 1)
        self.assertIn("`datastash watch --once`", part2)


if __name__ == "__main__":
    unittest.main()
