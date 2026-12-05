#!/usr/bin/env python3
"""Offline tests for XLI-692: the plugin's three paged tab readers (read_dds_rows, read_setup_rows, load_facts) read
every row of a tab of any size, paged until datastash says there are no more; a tab of 10050 rows (past the old 50-page
stop at 10,000) gives its newest row. A page that fails part-way raises instead of handing back part of the tab; a
repeated cursor (the only loop guard) raises too; no tab at all (403/404 on the first page) answers as before.
No network, no key; a throwaway HOME, under test/harness.py.
Run: python3 -I test/test_tab_read_all_rows.py"""
import os
import sys
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME; no network; enforced)
from test_status import ds  # noqa: E402

AGENT = {"slug": "xpm-test", "name": "xpm-test", "workbook_id": "wb-692"}
TOTAL = 10050  # rows in the fake tab: past the old 50 pages x 200 rows stop


def cells_for(tab, i):
    if tab == ds.DDS_TAB:
        return {"agent": AGENT["name"], "item": f"I{i}", "decision": "yes"}
    if tab == ds.SETUP_TAB:
        return {"agent": f"agent-{i}", "line": f"line {i}"}
    return {"fact": f"fact {i}", "source": "xpm-test", "date": "2026-12-05"}


class FakeServer:
    """The rows GET, paged like datastash: limit rows a page, "more" and an opaque cursor while rows are left."""

    def __init__(self, total=TOTAL, fail_on_page=None, fail_status=500, repeat_cursor_on_page=None, no_tab=False):
        self.total, self.fail_on_page, self.fail_status = total, fail_on_page, fail_status
        self.repeat_cursor_on_page, self.no_tab, self.pages = repeat_cursor_on_page, no_tab, 0

    def __call__(self, method, path, key, body=None, timeout=40):
        assert method == "GET" and path.startswith(ds.ROWS_PATH + "?"), path
        q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1]))
        self.pages += 1
        if self.no_tab:
            raise ds.ApiError(404, {"error": "not_found"})
        if self.fail_on_page is not None and self.pages == self.fail_on_page:
            raise ds.ApiError(self.fail_status, {"error": "boom"})
        start = int(q["after"][1:]) if q.get("after") else 0
        lim = int(q.get("limit") or 200)
        end = min(start + lim, self.total)
        rows = [{"id": f"r{i}", "cells": cells_for(q["tab"], i)} for i in range(start + 1, end + 1)]
        more = end < self.total
        cursor = f"c{end}" if more else None
        if self.repeat_cursor_on_page is not None and self.pages >= self.repeat_cursor_on_page:
            cursor = f"c{start}" if start else "c0"
            more = True
        return {"rows": rows, "more": more, "cursor": cursor}


class Base(unittest.TestCase):
    def serve(self, fake):
        saved = ds.api_json
        ds.api_json = fake
        self.addCleanup(setattr, ds, "api_json", saved)
        return fake


class EveryRow(Base):
    def test_dds_rows_read_past_10000(self):
        fake = self.serve(FakeServer())
        got = ds.read_dds_rows(AGENT, "k")
        self.assertEqual(len(got), TOTAL)
        self.assertIn(f"I{TOTAL}", got)  # the newest row
        self.assertGreater(fake.pages, 50)

    def test_setup_rows_read_past_10000(self):
        self.serve(FakeServer())
        got = ds.read_setup_rows("k", AGENT["workbook_id"])
        self.assertEqual(len(got), TOTAL)
        self.assertIn(f"agent-{TOTAL}", got)

    def test_facts_read_past_10000(self):
        self.serve(FakeServer())
        got = ds.load_facts(AGENT, "k", timeout=60)
        self.assertEqual(len(got), TOTAL)
        self.assertEqual(got[0][0], f"fact {TOTAL}")  # newest first

    def test_a_tab_far_bigger_still_reads_whole(self):
        self.serve(FakeServer(total=25001))
        self.assertEqual(len(ds.read_dds_rows(AGENT, "k")), 25001)


class FailurePartWay(Base):
    def test_a_failed_page_part_way_raises_never_partial(self):
        for read in (lambda: ds.read_dds_rows(AGENT, "k"), lambda: ds.read_setup_rows("k", AGENT["workbook_id"]),
                     lambda: ds.load_facts(AGENT, "k", timeout=60)):
            for status in (500, 404, 403):
                self.serve(FakeServer(fail_on_page=30, fail_status=status))
                with self.assertRaises(ds.ApiError):
                    read()

    def test_a_repeated_cursor_raises(self):
        for read in (lambda: ds.read_dds_rows(AGENT, "k"), lambda: ds.read_setup_rows("k", AGENT["workbook_id"]),
                     lambda: ds.load_facts(AGENT, "k", timeout=60)):
            self.serve(FakeServer(repeat_cursor_on_page=3))
            with self.assertRaises(ValueError):
                read()

    def test_more_without_a_cursor_raises(self):
        def no_cursor(method, path, key, body=None, timeout=40):
            return {"rows": [{"cells": cells_for(ds.DDS_TAB, 1)}], "more": True, "cursor": None}
        self.serve(no_cursor)
        with self.assertRaises(ValueError):
            ds.read_dds_rows(AGENT, "k")

    def test_facts_out_of_time_raises_never_partial(self):
        self.serve(FakeServer())
        with self.assertRaises(OSError):
            ds.load_facts(AGENT, "k", timeout=0.1)

    def test_no_tab_answers_as_before(self):
        self.serve(FakeServer(no_tab=True))
        self.assertIsNone(ds.read_dds_rows(AGENT, "k"))
        self.assertIsNone(ds.read_setup_rows("k", AGENT["workbook_id"]))
        self.assertEqual(ds.load_facts(AGENT, "k", timeout=60), [])

    def test_a_small_tab_reads_as_before(self):
        fake = self.serve(FakeServer(total=7))
        self.assertEqual(len(ds.read_dds_rows(AGENT, "k")), 7)
        self.assertEqual(fake.pages, 1)


class NoCap(unittest.TestCase):
    def test_no_page_cap_left_in_the_readers(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash"), encoding="utf-8") as f:
            text = f.read()
        for name in ("def read_dds_rows", "def read_setup_rows", "def load_facts"):
            body = text[text.index(name):]
            body = body[:body.index("\n\n\n")]
            self.assertNotIn("range(", body, name)


if __name__ == "__main__":
    unittest.main()
