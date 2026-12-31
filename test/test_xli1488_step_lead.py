#!/usr/bin/env python3
"""XLI-1488 follow-up, plugin part (plan ops/plans/xli-1488-plugin-step-identity-plan-v1.md, section f; plan review
ops/reviews/xli-1488-plugin-plan-review.md): `datastash step CARD STEP` sends as the lead.
On the computer's sign-in a session started in an engine checkout or worktree is the folder agent of that checkout (no
parent, no rows), so its clear went out as that folder and EPM's Step list rows were never read. Now, when the
session's folder agent has no Step list rows of its own, the step is sent as the lead: the nearest folder above the
session's folder (up to HOME) that started a session on this login, or the one folder DATASTASH_AGENT names.
- A folder agent WITH rows keeps its own identity (the risk rule), and so does one whose rows cannot be read.
- DATASTASH_AGENT must match exactly one folder agent: zero or several fail closed (exit 1, nothing sent).
- The ancestor walk starts strictly above the session's own folder.
- A detached call (no Claude Code process above it) takes its folder from DATASTASH_FOLDER.
- The check is about 3 short calls: the tab list, one rows read per Step list tab, the lead's workbook.
Only HTTP is faked, as in test_xli1183d1_step.py (StepBase); the computer sign-in is test/computer_fixture.py's.
Run: python3 -m pytest -q test/test_xli1488_step_lead.py"""
import json
import os
import subprocess
import sys
import urllib.parse
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
from computer_fixture import on_computer, session_in  # noqa: E402
from test_xli1183d1_step import StepBase, CLEAR, ROWS  # noqa: E402  (names only: its own tests are not re-run here)

TABS = "/api/v1/agent/tabs"
FOLDER = "DDS-Folder"
SESSION = "DDS-Session"
WB_L = "33333333-3333-4333-8333-333333333333"  # the lead's agent workbook (EPM's Step list rows sit here)
WB_E = "22222222-2222-4222-8222-222222222222"  # the engine checkout's folder agent's workbook
WB_S = "44444444-4444-4444-8444-444444444444"
SID_L = "1488aaaa-0000-4000-8000-0000000000a1"
SID_E = "1488aaaa-0000-4000-8000-0000000000e1"
SID_E2 = "1488aaaa-0000-4000-8000-0000000000e2"
SID_S = "1488aaaa-0000-4000-8000-0000000000b1"
SID_X = "1488aaaa-0000-4000-8000-0000000000c1"
ENG_REPO = "xlsx-for-ai-dev/eng-repo"
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env=GIT_ENV)


def row(step, by=None):
    """One Step list row as the rows read answers it: written_by only when another agent saved the row (rest.ts)."""
    r = {"row_id": f"r-{step}", "row_version": 1, "cells": {"repo": ENG_REPO, "step": step, "kind": "run"}}
    if by:
        r["written_by"] = by
    return r


class LeadBase(StepBase):
    """L (the lead, a plain folder under HOME) holds ENG (a git checkout with an origin remote); SIB is a sibling of L.
    The lead's folder agent has the rows; ENG's has none unless a test gives it some. The session is started in ENG."""

    def setUp(self):
        super().setUp()
        self.root = os.path.realpath(ts.harness.tmpdir(self, prefix="s1488-", dir=ds.HOME))
        self.L = os.path.join(self.root, "lead")
        self.ENG = os.path.join(self.L, "eng")
        self.SIB = os.path.join(self.root, "sibling")
        for d in (self.ENG, self.SIB):
            os.makedirs(d)
        git("init", "-q", self.ENG)
        git("commit", "-q", "--allow-empty", "-m", "x", cwd=self.ENG)
        git("remote", "add", "origin", f"https://github.com/{ENG_REPO}.git", cwd=self.ENG)
        git("init", "-q", self.SIB)  # a step needs a git project to run in
        self.folder = self.L  # on_computer signs in and starts the first session in it (its name is the folder's)
        on_computer(self, name="lead", wb=WB_L)
        self.wbs = {self.L: WB_L, self.ENG: WB_E, self.SIB: WB_S}
        self.cw_calls = []

        def workbook(call, timeout=30):  # the folder agent's workbook, by the folder the call names
            f = os.path.realpath(urllib.parse.unquote(call.headers.get(FOLDER, "")))
            self.cw_calls.append(f)
            return self.wbs.get(f, WB_S)
        ds.computer_workbook = workbook  # the fixture's own copy is put back when the test ends
        self.tabs, self.rows = {}, {}  # workbook -> tab names (default: "Step list"); (workbook, tab) -> rows
        self.fail_tabs = self.fail_rows = None  # an HTTP status the tab list / the rows read answers
        self.reads, self.order = [], []
        self.serve()
        self.start(self.L, SID_L)
        self.start(self.ENG, SID_E)  # the session under test (a later start() replaces it)

    def start(self, folder, sid):
        """A Claude Code session started in folder (a start record on this login), and the current one."""
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        session_in(ds, folder, sid, case=self)

    # ---- the server: the Step list reads, over StepBase's clear and fact answers
    def serve(self):
        base = ds.http

        def srv(method, path, key=None, body=None, form=None, timeout=40, **kw):
            u = urllib.parse.urlparse(path)
            q = dict(urllib.parse.parse_qsl(u.query))
            if method == "GET" and u.path == TABS:
                return self.tabs_answer(key, q.get("workbook_id"))
            if method == "GET" and u.path == ROWS:
                return self.rows_answer(key, q.get("workbook_id"), q.get("tab"))
            if u.path == "/mcp" and isinstance(body, dict):  # the same reads through the connector, should a build use it
                p = body.get("params") or {}
                a = p.get("arguments") or {}
                text = None
                if p.get("name") == "ledger_workbook_open":
                    text = self.tabs_answer(key, a.get("workbook_id"))[2]
                elif p.get("name") in ("ledger_rows_get", "ledger_rows_filter"):
                    text = self.rows_answer(key, a.get("workbook_id"), a.get("tab") or a.get("tab_name"))[2]
                if text is not None:
                    return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
            if path == CLEAR:
                self.order.append("clear")
            return base(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = srv

    def tabs_answer(self, key, wb):
        self.reads.append({"what": "tabs", "wb": wb, "key": key})
        if self.fail_tabs:
            raise ds.ApiError(self.fail_tabs, {"error": "boom"})
        names = self.tabs.get(wb, ["Step list"])
        return 200, "application/json", json.dumps({"workbook_id": wb, "tabs": [{"name": n, "tab_id": f"t{i}", "key_column": "key"}
                                                                                 for i, n in enumerate(names)]})

    def rows_answer(self, key, wb, tab):
        self.reads.append({"what": "rows", "wb": wb, "tab": tab, "key": key})
        if self.fail_rows:
            raise ds.ApiError(self.fail_rows, {"error": "boom"})
        if tab not in self.tabs.get(wb, ["Step list"]):
            raise ds.ApiError(404, {"error": "not_found"})
        return 200, "application/json", json.dumps({"rows": self.rows.get((wb, tab), []), "more": False})

    # ---- what a test reads back
    def clear_call(self):
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        self.assertIsInstance(calls[0]["key"], ds.ComputerCall, "the clear goes on the computer's sign-in")
        return calls[0]

    def assert_clear_as(self, folder, session=None, wb=None):
        c = self.clear_call()
        h = c["key"].headers
        self.assertEqual(h.get(FOLDER), ds.folder_header_value(folder),
                         f"the clear went as {urllib.parse.unquote(h.get(FOLDER, ''))}, not as {folder}")
        self.assertEqual(h.get(SESSION), session, "DDS-Session: the lead is sent with none; the session's own agent with its session")
        if wb is not None:
            self.assertEqual(c["body"]["workbook_id"], wb)
        return c

    def fact_posts(self):
        return [r for r in self.of(ROWS) if r["method"] == "POST"]

    def run_ok(self, step="tests-red", card="XLI-9"):
        self.clear_fn = lambda body: self.cleared(step, self.cmd_argv(0, "PASS"), (card,), ENG_REPO, None, None)
        rc, text = self.run_step(card, step)
        self.assertEqual(rc, 0, text)
        return text

    def own_row(self, step="tests-red", tab="Step list"):
        self.rows[(WB_E, tab)] = [row(step)]


class SendsAsLead(LeadBase):
    """A folder agent with no Step list rows sends the step as the lead."""

    def test_tests_red_goes_as_the_lead_with_the_lead_workbook_and_the_engine_repo(self):
        self.run_ok("tests-red")
        c = self.assert_clear_as(self.L, None, WB_L)
        self.assertEqual(c["body"]["folder_repo"], ENG_REPO, "the engine checkout's repo goes with the call: the lead picks its own repo's rows")
        self.assertEqual(self.order, ["clear"])

    def test_it_costs_about_three_calls_and_reads_as_the_folder_agent(self):
        self.run_ok("tests-red")
        self.assert_clear_as(self.L)
        self.assertTrue(self.reads, "the folder agent's own Step list is read before the clear")
        self.assertLessEqual(len(self.reads) + len(self.cw_calls), 4, f"about 3 calls: {self.reads} {self.cw_calls}")
        for r in self.reads:
            self.assertEqual(r["wb"], WB_E, "read in the folder agent's own workbook")
            self.assertEqual(r["key"].headers.get(FOLDER), ds.folder_header_value(self.ENG), "read as the folder agent, never as the lead")
        self.assertEqual([r["tab"] for r in self.reads if r["what"] == "rows"], ["Step list"])

    def test_ready_goes_as_the_lead(self):
        self.run_ok("ready")
        self.assert_clear_as(self.L, None, WB_L)

    def test_a_worktree_of_the_engine_checkout_still_goes_as_the_lead(self):
        wt = os.path.join(self.L, "eng-wt")
        git("worktree", "add", "-q", wt, cwd=self.ENG)
        ds._FOLDER_KEYS.clear()
        self.assertEqual(ds.folder_key(wt), self.ENG)
        self.start(os.path.realpath(wt), SID_X)
        self.run_ok("tests-red")
        c = self.assert_clear_as(self.L, None, WB_L)
        self.assertEqual(c["body"]["folder_repo"], ENG_REPO)

    def test_rows_written_only_by_another_agent_count_as_none(self):
        self.rows[(WB_E, "Step list")] = [row("tests-red", by="EPM"), row("ready", by="EPM")]
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def test_rows_in_a_tab_that_is_not_a_step_list_do_not_count(self):
        self.tabs[WB_E] = ["Step list", "Setup"]
        self.rows[(WB_E, "Setup")] = [row("tests-red")]
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def test_the_walk_starts_strictly_above_the_sessions_own_folder(self):
        """ENG has its own start record (another session started there), and this session is pinned in a subfolder of it:
        folder_key maps it to ENG, and ENG's own record is never its own lead."""
        sub = os.path.join(self.ENG, "pkg")
        os.makedirs(sub)
        self.start(self.ENG, SID_E2)
        self.start(sub, SID_X)
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def test_the_fact_is_posted_with_the_same_headers_as_the_clear(self):
        self.run_ok("tests-red")
        clear = self.assert_clear_as(self.L, None, WB_L)
        posts = self.fact_posts()
        self.assertEqual(len(posts), 1, "one fact post")
        self.assertEqual(posts[0]["key"].headers, clear["key"].headers, "the fact goes as the same folder agent as the clear")
        self.assertEqual(posts[0]["key"].headers, ds.FolderCall(self.L).headers)
        self.assertEqual(posts[0]["body"]["workbook_id"], WB_L, "and into the lead's workbook")


class KeepsItsOwnIdentity(LeadBase):
    """The risk rule: a folder agent with rows of its own, or a read that fails, runs as it does today."""

    def test_a_folder_agent_with_a_row_of_its_own_keeps_its_identity(self):
        self.own_row("tests-red")
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)

    def test_a_row_in_a_step_list_dash_tab_is_its_own_row(self):
        self.tabs[WB_E] = ["Step list", "Step list - eng-repo"]
        self.rows[(WB_E, "Step list - eng-repo")] = [row("tests-red")]
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)
        self.assertIn("Step list - eng-repo", [r["tab"] for r in self.reads if r["what"] == "rows"])

    def test_a_set_datastash_agent_does_not_override_its_own_rows(self):
        self.own_row("tests-red")
        os.environ["DATASTASH_AGENT"] = "lead"
        self.addCleanup(os.environ.pop, "DATASTASH_AGENT", None)
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)

    def test_a_failed_rows_read_keeps_the_folder_agent(self):
        self.fail_rows = 500
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)

    def test_a_failed_tab_list_keeps_the_folder_agent(self):
        self.fail_tabs = 500
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)

    def test_no_lead_above_changes_nothing(self):
        """A session in a folder that has no session-start folder above it: nothing to switch to."""
        self.start(self.SIB, SID_S)
        self.run_ok("tests-red")
        self.assert_clear_as(self.SIB, SID_S, WB_S)


class DatastashAgent(LeadBase):
    """DATASTASH_AGENT names the lead exactly: one folder agent, else it fails closed."""

    def named(self, name):
        os.environ["DATASTASH_AGENT"] = name
        self.addCleanup(os.environ.pop, "DATASTASH_AGENT", None)

    def label(self, folder, label):
        ds._keep_folder_identity(folder, "any-session-1", "0a1b2c3d-0000-4000-8000-000000000001", label)

    def test_an_exact_match_is_the_lead_even_from_a_sibling_folder(self):
        """L's kept label is EPM; the session sits in a sibling of L, not under it, so no ancestor walk could find L."""
        self.label(self.L, "EPM")
        self.start(self.SIB, SID_S)
        self.named("EPM")
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def test_a_name_that_matches_no_folder_agent_fails_closed(self):
        self.named("nobody")
        rc, text = self.run_step("XLI-9", "tests-red")
        self.assertEqual(rc, 1, text)
        self.assertIn('datastash: DATASTASH_AGENT "nobody" is no folder agent on this computer; nothing run.', text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")
        self.assertNothingRan(text)

    def test_two_folders_with_that_name_fail_closed(self):
        """Two folder agents labelled EPM: never a guess."""
        self.label(self.L, "EPM")
        self.label(self.SIB, "EPM")
        self.start(self.SIB, SID_S)
        self.start(self.ENG, SID_E2)
        self.named("EPM")
        rc, text = self.run_step("XLI-9", "tests-red")
        self.assertEqual(rc, 1, text)
        self.assertIn("DATASTASH_AGENT", text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")
        self.assertNothingRan(text)

    def test_two_clones_sharing_a_folder_name_fail_closed(self):
        """No label is cached, so the name falls back to the folder's basename: a/same and b/same both match."""
        a, b = os.path.join(self.root, "a", "same"), os.path.join(self.root, "b", "same")
        os.makedirs(a)
        os.makedirs(b)
        self.start(a, SID_S)
        self.start(b, SID_X)
        self.start(self.ENG, SID_E2)
        self.named("same")
        rc, text = self.run_step("XLI-9", "tests-red")
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.of(CLEAR), [], "nothing is sent")
        self.assertNothingRan(text)

    def test_a_read_that_fails_does_not_make_a_named_lead_win(self):
        """The read that tells 'no rows' failed: the folder agent stays, and the name is not asked for."""
        self.label(self.L, "EPM")
        self.fail_rows = 500
        self.named("EPM")
        self.run_ok("tests-red")
        self.assert_clear_as(self.ENG, SID_E, WB_E)


class Detached(LeadBase):
    """No Claude Code process above the call: the folder is DATASTASH_FOLDER (an existing absolute folder), as identity() reads it."""

    def detach(self, folder):
        ds._claude_chain = lambda: []  # Base's tearDown puts the real one back
        elsewhere = os.path.join(self.root, "elsewhere")  # a plain folder, not a git project: the cwd says nothing
        os.makedirs(elsewhere, exist_ok=True)
        old = os.getcwd()
        os.chdir(elsewhere)
        self.addCleanup(os.chdir, old)
        os.environ["DATASTASH_FOLDER"] = folder
        self.addCleanup(os.environ.pop, "DATASTASH_FOLDER", None)

    def test_a_detached_call_with_datastash_folder_goes_as_the_lead(self):
        self.detach(self.ENG)
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def test_a_detached_call_with_datastash_folder_keeps_the_caller_when_it_has_rows(self):
        self.own_row("tests-red")
        self.detach(self.ENG)
        self.run_ok("tests-red")
        c = self.assert_clear_as(self.ENG, None, WB_E)  # detached: the folder's agent, no session
        self.assertEqual(c["key"].headers, ds.FolderCall(self.ENG).headers)

    def test_a_detached_call_names_the_lead_with_datastash_agent_alone(self):
        self.label(self.L, "EPM")
        self.detach(self.ENG)
        os.environ["DATASTASH_AGENT"] = "EPM"
        self.addCleanup(os.environ.pop, "DATASTASH_AGENT", None)
        self.run_ok("tests-red")
        self.assert_clear_as(self.L, None, WB_L)

    def label(self, folder, label):
        ds._keep_folder_identity(folder, "any-session-1", "0a1b2c3d-0000-4000-8000-000000000001", label)


if __name__ == "__main__":
    unittest.main()
