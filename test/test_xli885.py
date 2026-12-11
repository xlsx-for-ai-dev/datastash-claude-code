#!/usr/bin/env python3
"""XLI-885: the Claude Code skill's Inbox section teaches the XLI-879 inbox read fields (plan v1, picks QA-QG).
Model-facing text only: the "## Inbox" section of plugins/datastash/skills/datastash-agent/SKILL.md names the fresh-read
fields (hidden, hidden_hint, other_workbooks, after=0), cursor use (more, cursor, same door), the "no new messages is
not nothing came" rule, and the sent state (XLI-912: five states). Field names are literals equal to the x-live server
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
        # XPM pick 12-10 NIT: "none of these" (three things are left out), not "neither"
        self.assertIn("A read with `after` carries none of these", fresh)
        self.assertNotIn("neither", fresh)

    def test_no_new_messages_is_not_nothing_came(self):
        text = inbox()
        self.assertIn("nothing came", text)
        line = next((ln for ln in text.split("\n") if "nothing came" in ln), "")
        self.assertIn("`messages` is empty", line)
        self.assertIn("`hidden`", line)
        self.assertIn("`other_workbooks`", line)

    def test_the_sent_line_teaches_the_five_states_seen_at_handled_and_reach(self):
        sent = next((ln for ln in inbox().split("\n") if "/api/v1/agent/inbox/sent" in ln), "")
        self.assertNotEqual(sent, "", "the sent line is in the Inbox section")
        for needle in ("`state`", "`delivered`", "`seen`", "`read`", "`handled`", "`bounced`", "`seen_at`",
                       "`handled_at`", "`reach`", "`listening`", "`not_listening`", "`start_only`", "`last_seen`"):
            self.assertIn(needle, sent)
        self.assertNotIn("does not say whether it was read", sent)

    def test_an_empty_fresh_read_does_not_trigger_an_automatic_after_0_read(self):
        # XPM pick 12-10: after=0 only when the person asks about missing mail or a sender says it sent something;
        # otherwise the hidden counts get one line at most. Meaning is pinned by parts, not one exact sentence.
        text = inbox()
        line = next((ln for ln in text.split("\n") if "nothing came" in ln), "")
        self.assertNotEqual(line, "", "the 'nothing came' rule is in the Inbox section")
        low = line.lower()
        self.assertIn("`after=0`", line, "the rule says when after=0 is read")
        self.assertRegex(low, r"person asks|asks about|asked about|person asked", "after=0 when the person asks")
        self.assertRegex(low, r"sender|sent", "after=0 when a sender says it sent something")
        self.assertRegex(low, r"one line|a line|one short line", "otherwise the counts get one line at most")
        # the old rule sent every empty read to the hidden mail and to the other workbooks' history
        self.assertNotIn("read those before", low)
        self.assertNotRegex(low, r"(always|every|each)[^.]*`after=0`")
        # nowhere else in the section may an empty read be told to go and read the history by itself
        for ln in text.split("\n"):
            if "`after=0`" in ln and ln != line and "`hidden_hint`" not in ln:
                self.fail("after=0 appears outside the hidden_hint line and the nothing-came rule: " + ln)

    def test_the_first_page_is_unread_only_and_later_pages_show_read_and_handled_marked_by_status(self):
        read = bullet("- Read:")
        self.assertNotEqual(read, "", "an Inbox bullet starting '- Read:'")
        self.assertIn("first page", read)
        self.assertIn("later pages", read)
        low = read.lower()
        self.assertIn("read and handled", low)
        self.assertIn("`status`", read)
        self.assertIn("unread messages only", low)

    def test_the_watch_lines_are_still_there(self):
        text = skill()
        self.assertIn("run `datastash watch --person` in a background monitor", text)
        _, part2 = text.split("# Part 2", 1)
        self.assertIn("`datastash watch --once`", part2)


if __name__ == "__main__":
    unittest.main()
