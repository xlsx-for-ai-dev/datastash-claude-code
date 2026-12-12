#!/usr/bin/env python3
"""Offline tests for XLI-943 (the file map's gate says why a repo is not shared, and `datastash status` shows the counts).
Plan: ops/plans/xli-943-plan.md (PASS), review ideas I1-I7. The interface these tests pin:
- ds.filemap_sync_gate(d) keeps its clauses, their order and its results. In addition, a closed gate sets d["gate"] =
  [code, time.time()] (the dict the worker already saves), a passing gate removes d["gate"]. Codes (fixed list, no free text):
  no_credential, no_folder, main_folder, off, private, local_repo, no_roots, not_linked (consent_for false: the Magpie case),
  stopped_<code> (a refusal code of FM_REFUSALS) or stopped, no_workbook, no_tab, error.
- ds.filemap_status_line() -> "" or one line, built from STATE/filemap-repo-*.json only (local read, no network, no git, read-only):
  File map sharing: <S> repos shared, <N> not shared (<code> <count>, <code> <count>)   (no parenthesis when N is 0)
  S = caches with no gate and a synced_at; N = caches with a gate younger than 7 days; codes by count (largest first), then name.
  Counts and fixed codes only: never a path, repo name or folder name. A code outside the fixed list counts as "error"; a gate
  whose time is not a number is skipped; a corrupt cache is skipped. ds.FM_STATUS_FMT holds the line's text.
- `datastash status` prints that line after the agent lines when it is not empty (its own try: a failure prints nothing).
Every test asserts the new names first, so the base is red by assertion, never by AttributeError.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli943_gatewhy.py"""
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds  # noqa: E402
import test_xli932_push as P  # noqa: E402

REPO_ROOT = os.path.dirname(HERE)
PARTS = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "parts")
SCRIPT = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "datastash")
CODES = ("no_credential", "no_folder", "main_folder", "off", "private", "local_repo", "no_roots", "not_linked", "stopped",
         "no_workbook", "no_tab", "error")
DAY = 86400
MARK = "ZZMARK"


def need_new_names(case):
    case.assertTrue(callable(getattr(ds, "filemap_status_line", None)), "the plugin has no filemap_status_line yet")
    case.assertTrue(isinstance(getattr(ds, "FM_STATUS_FMT", None), str), "the plugin has no FM_STATUS_FMT yet")


class GateWhy(P.PushBase):
    def setUp(self):
        need_new_names(self)  # first: red by assertion at base
        super().setUp()

    def one(self, **kw):
        return self.cache({"src/app.py": P.entry()}, **kw)

    def closed(self, d, code, prefix=False):
        before = time.time()
        self.assertIsNone(ds.filemap_sync_gate(d))
        g = d.get("gate")
        self.assertTrue(isinstance(g, list) and len(g) == 2, f"no d['gate'] after a closed gate (wanted {code}): {g!r}")
        self.assertTrue(isinstance(g[0], str) and isinstance(g[1], (int, float)) and before - 1 <= g[1] <= time.time() + 1, repr(g))
        if prefix:
            self.assertTrue(g[0].startswith(code), f"gate code {g[0]!r}, wanted {code}...")
        else:
            self.assertEqual(g[0], code)
        self.assertEqual(self.srv.posted(), [], "a closed gate sent rows")

    # --- T1: each clause alone records its own code (break: one code for all; break: a clause not recorded) ---
    def test_t1_no_credential(self):
        with mock.patch.object(ds, "computer_cred", lambda: False):
            self.closed(self.one(), "no_credential")

    def test_t1_no_folder(self):
        for value in ("proj/src", "src", "", None, 7):
            with self.subTest(send_as=value):
                self.closed(self.one(send_as=value), "no_folder")

    def test_t1_main_folder(self):
        with mock.patch.object(ds, "main_root", lambda p: "/the/main" if p == self.send_as else None):
            self.closed(self.one(), "main_folder")

    def test_t1_off(self):
        with mock.patch.object(ds, "is_off", lambda f: f == self.send_as):
            self.closed(self.one(), "off")

    def test_t1_private(self):
        with mock.patch.object(ds, "is_private", lambda f: f == self.send_as):
            self.closed(self.one(), "private")

    def test_t1_local_repo(self):
        for value in ("local/proj", "local/", None, ""):
            with self.subTest(repo=value):
                self.closed(self.one(repo=value), "local_repo")

    def test_t1_no_roots(self):
        for value in ({}, None):
            with self.subTest(roots=value):
                self.closed(self.one(roots=value), "no_roots")

    def test_t1_not_linked_is_the_magpie_case(self):
        with mock.patch.object(ds, "consent_for", lambda folder: False):
            self.closed(self.one(), "not_linked")

    def test_t1_stopped_with_a_refusal_code(self):
        for code in ds.FM_REFUSALS:
            with self.subTest(code=code):
                ds.write_private(self.stop_file(), json.dumps({"stopped": code, "version": ds.PLUGIN_VERSION}))
                self.closed(self.one(), "stopped_" + code)

    def test_t1_stopped_with_any_other_code_is_just_stopped(self):
        ds.write_private(self.stop_file(), json.dumps({"stopped": "/some/path " + MARK, "version": ds.PLUGIN_VERSION}))
        d = self.one()
        self.closed(d, "stopped")
        self.assertEqual(d["gate"][0], "stopped", "free text must never reach the code")

    # --- T4: workbook, tab, anything else ---
    def test_t4_no_workbook_when_the_account_has_none(self):
        self.srv.workbook = None
        self.closed(self.one(), "no_workbook")

    def test_t4_no_workbook_when_the_workbook_call_raises(self):
        with mock.patch.object(ds, "computer_workbook", side_effect=ds.ApiError(500, {"error": "boom"})):
            self.closed(self.one(), "no_workbook")

    def test_t4_no_tab_404_and_403(self):
        for status in (404, 403):
            with self.subTest(status=status):
                self.srv.get_status = status
                self.closed(self.one(), "no_tab")

    def test_t4_no_tab_when_the_get_raises_anything(self):
        with mock.patch.object(ds, "api_json", side_effect=OSError("down")):
            self.closed(self.one(), "no_tab")

    def test_t4_anything_else_is_error(self):
        d = self.one()
        with mock.patch.object(ds, "FolderCall", side_effect=RuntimeError("odd")):
            self.closed(d, "error")
        d = self.one()
        with mock.patch.object(ds, "consent_for", side_effect=RuntimeError("odd")):
            self.closed(d, "error")
        d = self.one()
        with mock.patch.object(ds, "_fms_read", side_effect=ValueError("odd")):
            self.closed(d, "error")

    def test_i3_a_failed_workbook_memo_save_still_gives_none(self):
        d = self.one()
        with mock.patch.object(ds, "write_private", side_effect=OSError("disk")):
            self.closed(d, "error")
        self.assertIsNotNone(ds.filemap_sync_gate(self.one()), "after the failure, a normal round passes")

    # --- T3: the clause order is unchanged: a cache failing two clauses records the first ---
    def test_t3_order_the_first_failing_clause_is_recorded(self):
        no_consent = mock.patch.object(ds, "consent_for", lambda folder: False)
        d = self.one(repo="local/x", roots={})
        self.closed(d, "local_repo")  # repo clause before roots
        d = self.one(send_as="rel", repo="local/x")
        self.closed(d, "no_folder")
        with mock.patch.object(ds, "computer_cred", lambda: False):
            self.closed(self.one(send_as="rel"), "no_credential")
        with no_consent:
            self.closed(self.one(roots={}), "no_roots")  # roots before consent
            ds.write_private(self.stop_file(), json.dumps({"stopped": "row_limit", "version": ds.PLUGIN_VERSION}))
            self.closed(self.one(), "not_linked")  # consent before the stop mark
        with mock.patch.object(ds, "is_off", lambda f: True), mock.patch.object(ds, "is_private", lambda f: True):
            self.closed(self.one(), "off")  # off before private
        with mock.patch.object(ds, "main_root", lambda p: "/m"), mock.patch.object(ds, "is_off", lambda f: True):
            self.closed(self.one(), "main_folder")  # main before off

    def test_t3_stop_mark_before_the_workbook_is_asked(self):
        ds.write_private(self.stop_file(), json.dumps({"stopped": "row_limit", "version": ds.PLUGIN_VERSION}))
        self.srv.workbook = None
        self.closed(self.one(), "stopped_row_limit")
        self.assertEqual(len(self.srv.calls), 0, "no network once a local clause fails")

    # --- T2: a passing gate returns (call, wb) AND takes an old gate off (I1: the old gate is in the cache first) ---
    def test_t2_a_passing_gate_drops_the_old_gate(self):
        d = self.one(gate=["not_linked", time.time() - 100])
        out = ds.filemap_sync_gate(d)
        self.assertIsNotNone(out)
        call, wb = out
        self.assertIsInstance(call, ds.FolderCall)
        self.assertEqual(wb, P.WB)
        self.assertNotIn("gate", d, "a stale gate was kept after a passing check")

    def test_t2_a_closed_gate_replaces_the_old_gate_and_touches_nothing_else(self):
        d = self.one(gate=["private", time.time() - 3 * DAY], send_as="rel")
        rest = {k: v for k, v in d.items() if k != "gate"}
        self.closed(d, "no_folder")
        self.assertEqual({k: v for k, v in d.items() if k != "gate"}, rest)

    def test_t2_a_clean_cache_gets_no_gate_key_when_it_passes(self):
        d = self.one()
        self.assertIsNotNone(ds.filemap_sync_gate(d))
        self.assertNotIn("gate", d)

    def test_the_worker_saves_the_gate_with_the_cache(self):
        """d['gate'] persists through the cache's own save: no new file."""
        d = self.one(send_as="rel")
        self.assertIsNone(ds.filemap_sync_gate(d))
        ds._fmf_save(self.cache_path, d)
        self.assertEqual(ds._fmf_load(self.cache_path)["gate"][0], "no_folder")
        self.assertEqual(sorted(n for n in os.listdir(ds.STATE) if n.startswith("filemap-")), ["filemap-repo-test.json"])


class StatusLine(Base):
    def setUp(self):
        need_new_names(self)
        super().setUp()
        self.n = 0

    def plant(self, gate=None, synced=True, name=None, raw=None, **kw):
        self.n += 1
        name = name or f"filemap-repo-{self.n:02d}.json"
        d = {"v": 1, "repo": f"acme/{MARK}-repo-{self.n}", "roots": {f"/x/{MARK}/root{self.n}": time.time()}, "paths": {},
             "synced_at": time.time() - 60 if synced else None, "pruned_at": None, "last_fold": None,
             "send_as": f"/x/{MARK}/folder{self.n}"}
        if gate is not None:
            d["gate"] = gate
        d.update(kw)
        path = os.path.join(ds.STATE, name)
        with open(path, "w") as f:
            f.write(raw if raw is not None else json.dumps(d))
        return path

    def line(self):
        out = ds.filemap_status_line()
        self.assertIsInstance(out, str)
        return out

    def now(self, code, age=60):
        return [code, time.time() - age]

    # --- T5 ---
    def test_t5_three_caches_exact_line_counts_only(self):
        self.plant()  # shared
        self.plant(self.now("not_linked"), synced=False)
        self.plant(self.now("private"))
        self.assertEqual(self.line(), "File map sharing: 1 repos shared, 2 not shared (not_linked 1, private 1)")

    def test_t5_no_path_repo_or_folder_in_the_line(self):
        self.plant()
        self.plant(self.now("not_linked"))
        self.plant(self.now("private"))
        got = self.line()
        self.assertNotEqual(got, "", "the line is missing")
        for bad in (MARK, "acme", "/", "root", "folder", "filemap-repo"):
            self.assertNotIn(bad, got)
        self.assertTrue(re.fullmatch(r"File map sharing: \d+ repos shared, \d+ not shared( \([a-z_]+ \d+(, [a-z_]+ \d+)*\))?", got), got)

    def test_1d_unequal_counts_largest_first(self):
        self.plant(self.now("no_tab"))
        for _ in range(2):
            self.plant(self.now("private"))
        for _ in range(3):
            self.plant(self.now("not_linked"))
        self.assertEqual(self.line(), "File map sharing: 0 repos shared, 6 not shared (not_linked 3, private 2, no_tab 1)")

    def test_1d_count_beats_name_and_ties_go_by_name(self):
        self.plant(self.now("private"))
        self.plant(self.now("private"))
        self.plant(self.now("no_tab"))
        self.plant(self.now("error"))
        self.assertEqual(self.line(), "File map sharing: 0 repos shared, 4 not shared (private 2, error 1, no_tab 1)")

    def test_1d_no_parenthesis_when_none_are_not_shared(self):
        self.plant()
        self.assertEqual(self.line(), "File map sharing: 1 repos shared, 0 not shared")

    def test_1d_zero_shared_one_not(self):
        self.plant(self.now("no_credential"), synced=False)
        self.assertEqual(self.line(), "File map sharing: 0 repos shared, 1 not shared (no_credential 1)")

    def test_1d_the_example_from_the_plan(self):
        for _ in range(2):
            self.plant()
        for _ in range(2):
            self.plant(self.now("not_linked"))
        self.plant(self.now("private"))
        self.assertEqual(self.line(), "File map sharing: 2 repos shared, 3 not shared (not_linked 2, private 1)")

    def test_1d_the_text_lives_in_one_constant(self):
        self.assertIn("File map sharing", ds.FM_STATUS_FMT)

    # --- T6 ---
    def test_t6_a_corrupt_cache_is_skipped(self):
        self.plant()
        self.plant(raw="{not json")
        self.plant(raw="[1, 2]")
        self.plant(raw="")
        self.assertEqual(self.line(), "File map sharing: 1 repos shared, 0 not shared")

    def test_t6_a_gate_older_than_seven_days_is_not_counted(self):
        self.plant()
        self.plant(self.now("not_linked", age=8 * DAY))
        self.plant(self.now("private", age=6 * DAY))
        self.assertEqual(self.line(), "File map sharing: 1 repos shared, 1 not shared (private 1)")

    def test_t6_a_cache_never_due_is_not_counted(self):
        self.plant()
        self.plant(synced=False)
        self.assertEqual(self.line(), "File map sharing: 1 repos shared, 0 not shared")

    def test_i4_only_fixed_codes_reach_the_line_and_bad_times_are_skipped(self):
        self.plant(["/home/someone/" + MARK, time.time() - 60])
        self.plant(["stopped_row_limit", time.time() - 60])
        self.plant(self.now("no_tab"))
        self.plant(["private", "yesterday"])
        self.plant(["private", None])
        self.plant("private")
        self.plant([])
        got = self.line()
        self.assertEqual(got, "File map sharing: 0 repos shared, 3 not shared (error 1, no_tab 1, stopped_row_limit 1)")
        self.assertNotIn(MARK, got)

    def test_i4_stopped_with_an_unknown_refusal_suffix_is_error(self):
        self.plant(["stopped_" + MARK, time.time() - 60])
        self.assertEqual(self.line(), "File map sharing: 0 repos shared, 1 not shared (error 1)")

    def test_t6_no_repo_caches_gives_empty(self):
        self.assertEqual(self.line(), "")
        self.plant(self.now("private"), name="filemap-private-aa.json")  # a private cache is never read
        self.plant(self.now("private"), name="filemap-sync.json")
        self.assertEqual(self.line(), "")

    def test_t6_reading_is_read_only_no_network_no_git(self):
        path = self.plant(self.now("private"))
        with open(path, "rb") as f:
            before = f.read()
        calls = len(self.calls)
        with mock.patch.object(ds, "_git", side_effect=AssertionError("git")), \
                mock.patch.object(ds.subprocess, "run", side_effect=AssertionError("subprocess")), \
                mock.patch.object(ds.subprocess, "Popen", side_effect=AssertionError("subprocess")):
            self.assertNotEqual(self.line(), "")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before, "status rewrote a cache")
        self.assertEqual(len(self.calls), calls, "status called the network")

    # --- T6/T7: through `datastash status` ---
    def status(self):
        rc, out, err = self.run_cmd(ds.cmd_status, [])
        self.assertEqual(rc, 0, err)
        return out

    def test_t6_status_output_is_unchanged_with_no_repo_caches(self):
        first = self.status()
        self.assertNotIn("File map", first)
        self.plant(self.now("private"), name="filemap-private-aa.json")
        self.assertEqual(self.status(), first, "byte for byte, no repo cache: nothing added")

    def test_t6_status_prints_the_line_once_after_the_agent_lines(self):
        base = self.status()
        self.assertTrue(base.endswith("\n") and "web-app" in base)
        self.plant()
        self.plant(self.now("not_linked"))
        got = self.status()
        self.assertEqual(got, base + "File map sharing: 1 repos shared, 1 not shared (not_linked 1)\n")

    def test_t7_status_survives_the_line_raising(self):
        base = self.status()
        self.plant(self.now("private"))
        with mock.patch.object(ds, "filemap_status_line", side_effect=RuntimeError("boom")):
            self.assertEqual(self.status(), base, "a failing line must print nothing and not break status")

    def test_t7_status_prints_what_the_function_returns(self):
        base = self.status()
        with mock.patch.object(ds, "filemap_status_line", return_value="File map sharing: sentinel"):
            self.assertEqual(self.status(), base + "File map sharing: sentinel\n")
        with mock.patch.object(ds, "filemap_status_line", return_value=""):
            self.assertEqual(self.status(), base)


class Wiring(unittest.TestCase):
    """T8: guards, green at base by design (named so): the gate's behaviour is pinned by test_xli932_push; no hook path or the
    worker prints or calls the status line."""

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def func(self, text, name):
        a = text.index(f"def {name}(")
        b = text.find("\ndef ", a + 5)
        return text[a:b if b != -1 else len(text)]

    def test_t8_guard_no_hook_path_or_worker_references_filemap_status_line(self):
        script = self.read(SCRIPT)
        for label, text in (("comp_a_25", self.read(os.path.join(PARTS, "comp_a_25.py"))),
                            ("comp_a_26 (the worker)", self.read(os.path.join(PARTS, "comp_a_26.py"))),
                            ("comp_a_27", self.read(os.path.join(PARTS, "comp_a_27.py"))),
                            ("cmd_agent_tool", self.func(script, "cmd_agent_tool")),
                            ("cmd_check", self.func(script, "cmd_check"))):
            self.assertNotIn("filemap_status_line", text, f"{label} uses filemap_status_line")


if __name__ == "__main__":
    unittest.main()
