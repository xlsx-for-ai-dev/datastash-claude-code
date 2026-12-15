#!/usr/bin/env python3
"""XLI-859 (blind tests, small-card fast path, Build plan v1): the Codex skill's text follows x-live's typed dds map
(help-cursor.ts ddsTypedHelpText, topic "dds"). In plugins/datastash/codex/skills/datastash/SKILL.md the "Not in Codex
yet" line, directly after XLI-854's NOT_WOKEN line, becomes D2, and D1 goes on a new line directly after D2. D1 and D2
are the plan's FINAL DRAFTS (ops/plans/xli-859-plan.md, coordinator 150), copied character for character: DRAFT owner
wording. The old Claude-Code-only phrase '"dds status", "do N"' is gone. D1 and D2 hold no NO_POLL_WORDS word (a guard).
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_codex_typed_dds.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_codex_plugin import NO_POLL_WORDS, NOT_WOKEN, line_after, read  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, ".."))
SKILL = os.path.join(ROOT, "plugins", "datastash", "codex", "skills", "datastash", "SKILL.md")

# FINAL DRAFTS (plan, coordinator 150): D1 has no host name; D2 names the host.
D1 = ("- Typed dds commands work here: when the person's own message starts with dds, call ledger_help with topic "
      "\"dds\" for the one call that answers it (\"dds status\", \"dds show asks\", \"dds do N\", \"dds no to N\", "
      "\"dds N: <answer>\", \"dds clear N\", \"dds stats\", \"dds update\" and the rest) and send their message as "
      "person_words. They need the dds prefix: if the person types a bare \"do 3\", ask them to type \"dds do 3\".")
# XLI-1079 (XLI-899c, plan v3 section 8 L6, owner O1): D2 no longer names "dds main"; dds main now works in Codex.
D2 = ("- Not in Codex yet: \"dds install\", \"dds status of AGENT\", \"dds full context of N\", "
      "\"dds more of N\", the background inbox wake-ups and the `datastash` command run in Claude Code only. When the "
      "person asks for one, say only \"That runs in Claude Code.\"")
OLD = "\"dds status\", \"do N\""


class CodexTypedDds(unittest.TestCase):
    def test_d2_directly_after_not_woken(self):
        self.assertEqual(line_after(read(SKILL), NOT_WOKEN), D2)

    def test_d1_directly_after_d2(self):
        self.assertEqual(line_after(read(SKILL), D2), D1)

    def test_old_claude_code_only_phrase_gone(self):
        self.assertNotIn(OLD, read(SKILL))

    def test_drafts_hold_no_poll_word(self):
        # A guard over the test's own constants: green at the base by design.
        for name, line in (("D1", D1), ("D2", D2)):
            for word in NO_POLL_WORDS:
                self.assertNotIn(word, line.lower(), "%s names %r" % (name, word))


if __name__ == "__main__":
    unittest.main()
