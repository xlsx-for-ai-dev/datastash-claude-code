#!/usr/bin/env python3
"""XLI-913: the agent skill's REST door teaches POST /api/v1/agent/rows/delete and a 48 h prune example (plan v1, Scope 1-2).
Field names are literals equal to the x-live server (XLI-910). Run: python3 -I test/test_xli913.py"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")
ROUTE = "POST /api/v1/agent/rows/delete"


def rest_door():
    with open(SKILL) as f:
        m = re.search(r"^## REST door[^\n]*\n(.*?)(?=^#{1,3} )", f.read(), re.M | re.S)
    assert m, "the skill has a '## REST door' section"
    return m.group(1)


def delete_line():
    return next((ln for ln in rest_door().split("\n") if ROUTE in ln), "")


class DeleteLine(unittest.TestCase):
    def test_the_section_names_the_delete_route(self):
        self.assertIn(ROUTE, rest_door())

    def test_the_delete_line_names_the_three_selectors(self):
        line = delete_line()
        self.assertNotEqual(line, "", "a REST door line names the delete route")
        for needle in ("`keys`", "`row_ids`", "`where`"):
            self.assertIn(needle, line)

    def test_the_delete_line_names_the_answer_fields(self):
        line = delete_line()
        self.assertNotEqual(line, "", "a REST door line names the delete route")
        for needle in ("`deleted`", "`not_found`"):
            self.assertIn(needle, line)

    def test_the_delete_line_names_confirm_and_the_1000_threshold(self):
        line = delete_line()
        self.assertNotEqual(line, "", "a REST door line names the delete route")
        self.assertIn("`confirm`", line)
        self.assertIn("1,000", line)

    def test_the_delete_line_sits_after_the_rows_handled_line(self):
        lines = rest_door().split("\n")
        handled = next((i for i, ln in enumerate(lines) if "POST /api/v1/agent/rows/handled" in ln), -1)
        dele = next((i for i, ln in enumerate(lines) if ROUTE in ln), -1)
        self.assertGreaterEqual(handled, 0, "the rows/handled line is in the section")
        self.assertGreater(dele, handled, "the delete line comes after the rows/handled line")


class PruneExample(unittest.TestCase):
    def test_the_section_has_a_48_hour_where_lt_prune_example(self):
        ex = next((ln for ln in rest_door().split("\n") if '{"lt": [' in ln), "")
        self.assertNotEqual(ex, "", "a line in the section shows a where lt example")
        self.assertIn("48", ex)


if __name__ == "__main__":
    unittest.main()
