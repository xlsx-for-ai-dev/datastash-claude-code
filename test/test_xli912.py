#!/usr/bin/env python3
"""XLI-912: the agent skill teaches the no_reader refusal and the quiet/reach send answer (plan v1, BEHAVIOUR 2), and no
skill copy under plugins/ claims datastash does not say whether a message was read or seen.
Field names are literals equal to the x-live server (inbox.ts). Run: python3 -I test/test_xli912.py"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGINS = os.path.join(HERE, "..", "plugins")
SKILL = os.path.join(PLUGINS, "datastash", "skills", "datastash-agent", "SKILL.md")


def inbox():
    with open(SKILL) as f:
        m = re.search(r"^## Inbox\n(.*?)(?=^#{1,3} )", f.read(), re.M | re.S)
    assert m, "the skill has a '## Inbox' section"
    return m.group(1)


class NoReaderLine(unittest.TestCase):
    def test_the_no_reader_line_names_the_refusal_quiet_last_read_and_reach(self):
        line = next((ln for ln in inbox().split("\n") if "`no_reader`" in ln), "")
        self.assertNotEqual(line, "", "an Inbox line names `no_reader`")
        for needle in ("`no_reader`", "`quiet`", "`last_read`", "`reach`", "nothing is sent"):
            self.assertIn(needle, line)
        self.assertIn("that agent has not read its inbox in a week", line)
        self.assertNotIn("7 days", line)


class NoStaleReadClaim(unittest.TestCase):
    def test_no_skill_copy_says_datastash_does_not_say_whether_read_or_seen(self):
        bad = []
        for root, _, files in os.walk(PLUGINS):
            for name in files:
                if name != "SKILL.md":
                    continue
                path = os.path.join(root, name)
                with open(path) as f:
                    text = f.read().lower()
                if re.search(r"does not say whether (it|a message|the message) was (read|seen)", text) \
                        or "does not say whether it was read or seen" in text:
                    bad.append(os.path.relpath(path, PLUGINS))
        self.assertEqual(bad, [], "skill copies still claim datastash does not say read or seen")


if __name__ == "__main__":
    unittest.main()
