#!/usr/bin/env python3
"""XLI-1493 (plan ops/plans/xli-1493-hand-close-plan.md v1, section 3A and tests H1-H5): `dds step CARD hand-close`.
When dds refuses hand-close with "step not in your list", the plugin writes the agent's own Step list row once
(id AGENT/REPO/hand-close), clears a second time, and runs. Only hand-close, only that reason, never a PT start.
Review build notes (ops/reviews/xli-1493-hand-close-plan-review.md): the row id is agent-unique (AGENT/REPO/hand-close, with an
agent cell), and the row is written only when the agent already has its own Step list row for that repo (H6: the helper shadow).
Fake values only. Run: SELECT_BASE=80779cf bash test/run-sets.sh function test/test_xli1493_hand_close.py"""
import json
import os
import sys
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_xli1183d1_step import StepBase, CLEAR, ROWS, WB, REPO, SHA, ds  # noqa: E402

CARD = "XLI-77"
TABS = "/api/v1/agent/tabs"
MISSING = "that step isn't in your list (step not in your list)"


def own(repo=REPO, step="prove", by=None):
    """One Step list row as the rows read answers it: written_by only when another agent saved the row."""
    r = {"row_id": "r-" + step, "row_version": 1, "cells": {"repo": repo, "step": step, "kind": "run"}}
    if by:
        r["written_by"] = by
    return r


class HandClose(StepBase):
    def setUp(self):
        super().setUp()
        self.step_rows = [own()]  # the agent's own Step list rows; a test changes them
        self.rows_fail = False
        base = ds.http
        outer = self

        def srv(method, path, key=None, body=None, form=None, timeout=40, **kw):
            u = urllib.parse.urlparse(path)
            if method == "GET" and u.path == TABS:
                return 200, "application/json", json.dumps({"tabs": [{"name": "Step list", "tab_id": "t0", "key_column": "id"}]})
            if method == "GET" and u.path == ROWS:
                outer.reqs.append({"method": method, "path": u.path, "key": key, "body": None, "timeout": timeout})
                if outer.rows_fail:
                    raise ds.ApiError(500, {"error": "boom"})
                return 200, "application/json", json.dumps({"rows": outer.step_rows, "more": False})
            return base(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = srv

    def agent_name(self):
        return ds._agent_here([])[0]["name"]

    def hc_list(self):
        return self.lst() + [{"step": "hand-close", "kind": "run", "argv": [], "pass_word": None, "minutes": 5}]

    def missing(self, step="hand-close", reason=MISSING):
        return {"cleared": False, "repo": REPO, "reason": reason, "step": step, "cards": [CARD], "list": self.lst()}

    def hc_cleared(self):
        return self.cleared("hand-close", self.cmd_argv(0, "hand close " + CARD), (CARD,), REPO, None, None, lst=self.hc_list())

    def row_posts(self):
        return [r for r in self.of(ROWS) if r["method"] == "POST" and r["body"].get("tab") == "Step list"]

    def refuse_then(self, second):
        self.answers = []

        def fn(body):
            self.answers.append(body)
            return self.missing() if len(self.answers) == 1 else second()
        self.clear_fn = fn

    def test_h1_missing_row_is_written_once_then_cleared_and_run(self):
        self.refuse_then(self.hc_cleared)
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 0, text)
        posts = self.row_posts()
        self.assertEqual(len(posts), 1, "exactly one Step list row write")
        self.assertEqual(posts[0]["body"], {"workbook_id": WB, "tab": "Step list", "key": "id", "rows": [
            {"id": self.agent_name() + "/" + REPO + "/hand-close", "agent": self.agent_name(), "repo": REPO, "step": "hand-close",
             "command": "echo hand close " + CARD, "minutes": 5}]})
        self.assertEqual(len(self.of(CLEAR)), 2, "cleared a second time")
        self.assertEqual(self.of(CLEAR)[0]["body"], self.of(CLEAR)[1]["body"], "the clear body is unchanged")
        self.assertEqual(posts[0]["key"], self.of(CLEAR)[0]["key"], "the agent's own key")
        self.assertIsNotNone(self.ran(), "the cleared command ran")
        self.assertEqual(len([r for r in self.of(ROWS) if r["method"] == "POST" and r["body"].get("tab") != "Step list"]), 1, "the fact was posted")

    def test_h2_second_clear_also_refused_no_loop(self):
        self.refuse_then(self.missing)
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertIn("step not in your list", text)
        self.assertEqual(len(self.row_posts()), 1)
        self.assertEqual(len(self.of(CLEAR)), 2)
        self.assertIsNone(self.ran())
        self.assertEqual(self.record_files(), [])

    def test_h3_row_write_fails_no_second_clear_nothing_runs(self):
        for name, exc in (("403", ds.ApiError(403, {"code": "forbidden", "message": "no"})), ("raises", OSError("boom"))):
            with self.subTest(write=name):
                self.reset()
                self.clear_fn = lambda body: self.missing()

                def post(body, exc=exc):
                    raise exc
                self.post_fn = post
                rc, text = self.run_step(CARD, "hand-close")
                self.assertEqual(rc, 1, text)
                self.assertIn("step refused", text)
                self.assertIn("step not in your list", text)
                self.assertEqual(len(self.row_posts()), 1, "the row write was tried once")
                self.assertEqual(len(self.of(CLEAR)), 1, "no second clear")
                self.assertIsNone(self.ran())
                self.assertEqual(self.record_files(), [])

    def test_h4_guard_other_step_or_other_reason_writes_no_row(self):
        self.clear_fn = lambda body: self.missing("close")
        rc, text = self.run_step(CARD, "close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [], "another step never gets a row")
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.reset()
        self.clear_fn = lambda body: self.missing("hand-close", "feature_off")
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [], "another reason never writes a row")
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.reset()
        self.clear_fn = lambda body: self.missing("hand-close", "no live-after pass for XLI-77 in senoff/x-live")
        rc, text = self.run_step(CARD, "hand-close")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.row_posts(), [])

    def test_h6_helper_shadow_no_own_row_for_the_repo_writes_nothing(self):
        cases = {"no rows": [], "another repo only": [own("senoff/other")], "another agent's row only": [own(by="spm-2")]}
        for name, rows in cases.items():
            with self.subTest(rows=name):
                self.reset()
                self.step_rows = rows
                self.clear_fn = lambda body: self.missing()
                rc, text = self.run_step(CARD, "hand-close")
                self.assertEqual(rc, 1, text)
                self.assertIn("step not in your list", text)
                self.assertEqual(self.row_posts(), [], "a list with no own row for the repo is never started with hand-close")
                self.assertEqual(len(self.of(CLEAR)), 1)
                self.assertIsNone(self.ran())
        with self.subTest(rows="read fails"):
            self.reset()
            self.rows_fail = True
            rc, text = self.run_step(CARD, "hand-close")
            self.assertEqual(rc, 1, text)
            self.assertEqual(self.row_posts(), [], "fail closed when the own-row read fails")
            self.assertEqual(len(self.of(CLEAR)), 1)

    def test_h5_pt_start_writes_no_row(self):
        self.clear_fn = lambda body: self.missing()
        agent, here = ds._agent_here([])
        rc, out, err = self.run_cmd(lambda a: ds.cmd_step(a, pt={"agent": agent, "here": here, "sha": SHA}), [CARD, "hand-close"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.row_posts(), [], "a PT start never writes a Step list row")
        self.assertEqual(len(self.of(CLEAR)), 1)


if __name__ == "__main__":
    unittest.main()
