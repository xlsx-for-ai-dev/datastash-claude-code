#!/usr/bin/env python3
"""Offline tests for XLI-497 step 1 (plugin 1.0.65): time estimates off until they are fixed.
While datastash's GET /api/v1/agent/estimates answers estimates: "off":
- `datastash estimate` (any form, "done" too) prints exactly "Time estimates are off for now while we improve them."
  and nothing else; no figure is worked out and nothing is written (no Estimates rows, no done marks, no comments).
- a how-long prompt gets the note to answer without `datastash estimate`; typed "DDS estimate <card>" and
  "DDS estimates on/off" get the off line as the whole reply; the 409 estimates_off from the POST is the off line.
- checklist item C23 is not in the checklist, not in the DDS rows written, never pinged, not in `dds list`.
- time per card's background send writes no Estimates rows.
When it answers "on" (no estimates: "off"), `datastash estimate` prints exactly what the 1.0.64 plugin prints.
No network, no key; a throwaway HOME, under test/harness.py.
Run: python3 -I test/test_xli497.py"""
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
import urllib.error
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds  # noqa: E402

DAY = 86400.0
AGENT = {"slug": "xpm-test", "name": "xpm-test", "workbook_id": "wb-1", "agent_id": "11111111-aaaa-bbbb-cccc-000000000497"}
OFF = {"estimates_on_cards": False, "estimates": "off", "message": "Time estimates are off for now while we improve them."}
ON = {"estimates_on_cards": None}


def load_1064():
    """The 1.0.64 plugin (deploy/main's parent of this change) as a module, for the "on" comparison; None if git can't."""
    root = os.path.join(HERE, "..")
    try:
        src = subprocess.run(["git", "-C", root, "show", "c411f31:plugins/datastash/scripts/datastash"],
                             capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    path = os.path.join(harness.ROOT, "datastash-1.0.64")
    with open(path, "wb") as f:
        f.write(src)
    loader = importlib.machinery.SourceFileLoader("datastash_1064", path)
    spec = importlib.util.spec_from_loader("datastash_1064", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def spans():
    now = time.time()
    return {f"SV-{i}": [[40.0, now - 2 * DAY - 2400, now - 2 * DAY, ["server"]]] for i in range(6)}


class Stubbed(Base):
    """The plugin with this folder's agent and key stubbed, and datastash's estimates GET answering as given."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.clear_state)

    def clear_state(self):
        if os.path.exists(ds.EST_STATE_PATH):
            os.replace(ds.EST_STATE_PATH, ds.EST_STATE_PATH + ".old")  # throwaway HOME; never rm

    def stub(self, mod, answer):
        names = ("_own_agent", "read_key", "api_json", "est_lookback", "est_spans", "trk_card", "trk_comment")
        saved = {n: getattr(mod, n) for n in names}
        self.addCleanup(lambda: [setattr(mod, n, v) for n, v in saved.items()])
        self.calls = []

        def api_json(method, path, key, body=None, timeout=40):
            self.calls.append((method, path))
            if method == "GET" and path == mod.EST_PATH and answer is not None:
                return json.loads(json.dumps(answer))
            raise urllib.error.URLError("offline test")
        mod._own_agent = lambda inp: dict(AGENT)
        mod.read_key = lambda slug: "dsk_" + "t" * 40
        mod.api_json = api_json
        mod.est_lookback = lambda save=True: {}
        mod.est_spans = lambda files: spans()
        mod.trk_card = lambda c: None
        mod.trk_comment = lambda *a, **k: None

    def run_est(self, mod, args):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = mod.cmd_estimate(list(args))
        return rc, out.getvalue()

    def forbid(self, *names):
        for n in names:
            saved = getattr(ds, n)
            self.addCleanup(setattr, ds, n, saved)

            def boom(*a, _n=n, **k):
                raise AssertionError(f"{_n} called while estimates are off")
            setattr(ds, n, boom)


class EstimateCommandOff(Stubbed):
    def setUp(self):
        super().setUp()
        self.stub(ds, OFF)
        self.forbid("est_record", "est_estimate", "est_figure", "est_tab", "est_history")

    def test_off_prints_only_the_line(self):
        for args in (["XLI-1"], ["XLI-1", "XLI-2=both"], [], ["--lists"], ["XLI-1", "--local"], ["done", "XLI-1"]):
            rc, out = self.run_est(ds, args)
            self.assertEqual((rc, out), (0, ds.EST_OFF_LINE + "\n"), args)
        self.assertEqual(ds.EST_OFF_LINE, OFF["message"])
        self.assertFalse(os.path.exists(ds.EST_DONE_PATH))  # "estimate done" kept no mark
        self.assertTrue(all(c == ("GET", ds.EST_PATH) for c in self.calls), self.calls)  # one read, nothing written
        self.assertTrue(ds.est_off())

    def test_off_kept_when_datastash_cannot_be_reached(self):
        self.run_est(ds, ["XLI-1"])
        self.stub(ds, None)  # no answer now: the last one counts
        self.assertEqual(self.run_est(ds, ["XLI-1"]), (0, ds.EST_OFF_LINE + "\n"))

    def test_help_and_usage_still_work(self):
        rc, out = self.run_est(ds, ["--help"])
        self.assertEqual((rc, out.strip()), (0, ds.EST_USAGE))


class EstimateCommandOn(Stubbed):
    def test_on_prints_what_1064_prints(self):
        old = load_1064()
        if old is None:
            self.skipTest("git can't show the 1.0.64 plugin here")
        self.stub(ds, ON)
        self.stub(old, ON)
        for args in (["XLI-1", "--local"], ["SV-1", "XLI-2=both", "--local"], ["SV-1", "SV-2", "SV-3", "--local"]):
            rc_new, out_new = self.run_est(ds, args)
            rc_old, out_old = self.run_est(old, args)
            # XLI-1433 Part A (PM ruling 12-28): a list total with time left is the lane line by design; --local with no
            # live helper is 1 lane and no landing tail (plan v2 a/c, E1, E8). Every other line is 1.0.64's.
            want = [re.sub(r"^(All \d+ cards: about (.+?) left)(?: \((.+)\))?(; done around .+)$",
                           lambda m: f"{m.group(1)} in 1 lane ({m.group(2)} of card work"
                                     f"{'; ' + m.group(3) if m.group(3) else ''}){m.group(4)}", x)
                    for x in out_old.splitlines()]
            self.assertEqual((rc_new, out_new.splitlines()), (rc_old, want), args)
            self.assertNotIn(ds.EST_OFF_LINE, out_new)
            self.assertIn("XLI-" if "XLI-1" in args else "SV-1:", out_new)
        self.assertFalse(ds.est_off())

    def test_on_after_off_is_back_to_normal(self):
        self.stub(ds, OFF)
        self.run_est(ds, ["XLI-1", "--local"])
        self.assertTrue(ds.est_off())
        self.stub(ds, ON)
        rc, out = self.run_est(ds, ["SV-1", "--local"])
        self.assertNotIn(ds.EST_OFF_LINE, out)
        self.assertRegex(out, r"^SV-1: ")
        self.assertFalse(ds.est_off())


class OffState(Stubbed):
    def set_off(self, off):
        ds.ensure_dirs()
        ds.write_private(ds.EST_STATE_PATH, json.dumps({"off": off, "at": int(time.time())}))

    def ctx(self, prompt):
        saved = ds.off_here
        ds.off_here = lambda inp: False
        try:
            return ds.estimate_prompt_context({"prompt": prompt, "cwd": os.getcwd()})
        finally:
            ds.off_here = saved


class PromptAndChoice(OffState):
    def test_how_long_while_off(self):
        self.set_off(True)
        note = self.ctx("how long will XLI-12 take?")
        self.assertEqual(note, "datastash estimates: " + ds.EST_OFF_RULE)
        self.assertIn("without `datastash estimate`", note)
        for typed in ("DDS estimate XLI-12", "DDS estimates on", "datastash estimates off"):
            note = self.ctx(typed)
            self.assertTrue(note.endswith("\"" + ds.EST_OFF_LINE + "\""), typed)
        self.assertIsNone(self.ctx("fix the login page"))

    def test_how_long_while_on_is_the_old_rule(self):
        self.set_off(False)
        self.assertTrue(self.ctx("how long will XLI-12 take?").startswith("datastash estimates: " + ds.EST_RULE))

    def test_409_estimates_off_is_the_off_line(self):
        names = ("read_answer_key", "typed_sync_proof", "login_token", "http")
        saved = {n: getattr(ds, n) for n in names}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        ds.read_answer_key = lambda: ("k" * 43, AGENT["agent_id"])
        ds.typed_sync_proof = lambda *a: "proof"
        ds.login_token = lambda: "dsat_" + "t" * 40

        def http(*a, **k):
            raise ds.ApiError(409, {"error": "estimates_off", "code": "estimates_off", "message": OFF["message"]})
        ds.http = http
        rec = {"kind": "estimates_on", "prompt": "DDS estimates on", "data": {"agent_id": AGENT["agent_id"]}}
        typed = {"pid": "p1", "prompt": "DDS estimates on", "typed_at": int(time.time() * 1000)}
        self.assertEqual(ds.send_estimates_choice(rec, typed), [ds.EST_OFF_LINE])

        def http500(*a, **k):
            raise ds.ApiError(500, {})
        ds.http = http500
        self.assertEqual(ds.send_estimates_choice(rec, typed), [ds.EST_ONOFF_FAILED])

    def test_after_send_writes_nothing_while_off(self):
        self.stub(ds, OFF)
        self.forbid("est_tab", "est_rows", "est_record")

        class Client:
            key = "dsk_" + "t" * 40
        ds.est_after_send(Client(), [{"card": "XLI-1"}], dict(AGENT))  # est_tab would raise if reached (logged, not raised)
        self.assertTrue(ds.est_off())
        logged = []
        saved = ds.log
        ds.log = lambda *a: logged.append(a)
        try:
            ds.est_after_send(Client(), [{"card": "XLI-1"}], dict(AGENT))
        finally:
            ds.log = saved
        self.assertEqual(logged, [])  # returned before any estimate step


class Checklist(OffState):
    def test_c23_hidden_only_while_off(self):
        self.set_off(True)
        self.assertNotIn("C23", [it[0] for it in ds.dds_items()])
        text = ds.checklist_text(None, None, version="1.0.65")
        self.assertNotIn("C23", text)
        self.assertNotIn("datastash estimate", text.split("What's new")[0])
        self.assertIn("C24", text)
        rows = {"C23": {"item": "C23", "decision": ds.DDS_UNDECIDED, "status": "not in use"},
                "C24": {"item": "C24", "decision": ds.DDS_UNDECIDED, "status": "not in use"}}
        self.assertEqual(ds._dds_open(rows)[0], ["C24"])
        self.set_off(False)
        self.assertIn("C23", [it[0] for it in ds.dds_items()])
        self.assertIn("C23", ds.checklist_text(None, None, version="1.0.65"))
        self.assertEqual(ds._dds_open(rows)[0], ["C23", "C24"])

    def test_dds_rows_written_while_the_choice_is_unknown_ask_first(self):
        # XLI-503 e2e triage: the first DDS write, before any session start fetched the choice, sent a C23 row
        self.clear_state()
        self.stub(ds, OFF)
        sent = []
        saved = (ds.mcp_tool, ds.read_dds_rows, ds._ensure_dds_tab)
        self.addCleanup(lambda: (setattr(ds, "mcp_tool", saved[0]), setattr(ds, "read_dds_rows", saved[1]),
                                 setattr(ds, "_ensure_dds_tab", saved[2])))
        ds.mcp_tool = lambda key, tool, args, timeout=None: sent.append(args) or (False, {})
        ds.read_dds_rows = lambda agent, key: None
        ds._ensure_dds_tab = lambda agent, key: None
        self.assertEqual(ds.write_dds_rows(dict(AGENT), harness.ROOT), "written")
        self.assertIn(("GET", ds.EST_PATH), self.calls)
        self.assertTrue(ds.est_off())
        self.assertNotIn("C23", [r.get("item") for r in sent[0]["rows"]])
        self.calls.clear()
        ds.write_dds_rows(dict(AGENT), harness.ROOT)  # known now: not asked again
        self.assertNotIn(("GET", ds.EST_PATH), self.calls)

    def test_whats_new_and_version(self):
        self.assertIn("1.0.65", ds.WHATS_NEW)
        self.assertIn("Time estimates are off for now while we improve them", ds.WHATS_NEW["1.0.65"][0])


class Skills(unittest.TestCase):
    def test_agent_skill_says_answer_without_it_while_off(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:
            line = [x for x in f.read().splitlines() if x.startswith("- Estimates:")][0]
        self.assertIn('while datastash says "Time estimates are off for now"', line)
        self.assertIn("answer how-long questions without `datastash estimate`", line)


if __name__ == "__main__":
    unittest.main()
