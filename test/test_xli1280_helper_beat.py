#!/usr/bin/env python3
"""XLI-1280 card P (plan ops/plans/xli-1280-plan-v2.md, sha256 5518c614...): a helper heartbeat, closing dead helpers at
session start, and one warning line.
- A subagent's tool call (PostToolUse) binds it to its helper-pend note by the brief's sha256, and at most every 10
  minutes upserts {step_id, seen} on its Card steps row. A second call inside 10 minutes sends nothing.
- SessionStart: each subagent the jobs board marks died gets {step_id, ended, result: died}; a running one is left alone.
- A spawn with no dds-step line, while lane fill is on, gets one warning line (it also says: spawn fresh, never resume);
  never a block; with fill off, no line.
- dds down raises nothing; no brief text leaves the computer (the row holds only step_id, seen, ended and result).
Run: python3 -m pytest -q test/test_xli1280_helper_beat.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1139_helper_gate as hg  # noqa: E402
from test_status import ds  # noqa: E402

AID = "a1"


class HelperBeat(hg.HelperGate):
    def setUp(self):
        super().setUp()
        self.saved["fill_is_on"] = ds.fill_is_on
        self.fill = False
        ds.fill_is_on = lambda agent, key: self.fill
        self.saved["_jobs_who"] = ds._jobs_who  # the jobs board's own agent lookup is not under test (test_xli397 has it)
        ds._jobs_who = lambda inp: ({"slug": "web-app", "workbook_id": hg.ts.WB if hasattr(hg.ts, "WB") else "w"}, self.folder)
        self.sub = os.path.join(self.folder, hg.SID, "subagents")
        os.makedirs(self.sub, exist_ok=True)
        with open(os.path.join(self.sub, f"agent-{AID}.jsonl"), "w") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": hg.BRIEF}}) + "\n")

    def base(self, ev, **extra):
        inp = {"hook_event_name": ev, "session_id": hg.SID, "cwd": self.folder, "agent_id": AID,
               "transcript_path": os.path.join(self.folder, hg.SID + ".jsonl")}
        inp.update(extra)
        return inp

    def tool(self):
        ds.jobs_tool_hook(self.base("PostToolUse", tool_name="Read", tool_input={"file_path": "/x/a.ts"}))
        stamp = [n for n in os.listdir(ds.STATE) if n.startswith("jobs-seen-")]
        for n in stamp:  # the once-a-minute stamp is not under test here
            os.remove(os.path.join(ds.STATE, n))

    def seen(self):
        return [r for r in self.rows(hg.STEPS) if "seen" in r]

    def age_beat(self, secs):
        for n in os.listdir(ds.STATE):
            if n.startswith(ds.HELPER_PEND):
                p = os.path.join(ds.STATE, n)
                note = json.load(open(p))
                note["beat"] = time.time() - secs
                ds.write_private(p, json.dumps(note))

    def test_a_tool_call_in_the_helper_upserts_seen_once_in_ten_minutes(self):
        self.spawn()
        self.tool()
        self.assertEqual([r["step_id"] for r in self.seen()], [f"XLI-1139/build/{hg.TID}"])
        self.tool()
        self.assertEqual(len(self.seen()), 1)
        self.age_beat(601)
        self.tool()
        self.assertEqual(len(self.seen()), 2)

    def test_the_beat_row_holds_only_step_id_and_seen(self):
        self.spawn()
        self.tool()
        self.assertEqual(sorted(self.seen()[0]), ["seen", "step_id"])
        for word in ("zq-brief-77", "Secret brief", "zq-desc-88"):
            self.assertNotIn(word, json.dumps(self.posts[2:]))

    def test_a_helper_with_no_note_sends_no_beat(self):
        self.tool()
        self.assertEqual(self.seen(), [])

    def test_dds_down_raises_nothing_and_a_stop_still_finds_its_note(self):
        self.spawn()
        self.down = True
        self.tool()
        self.assertEqual(self.seen(), [])
        self.down = False
        names = [n for n in os.listdir(ds.STATE) if n.startswith(ds.HELPER_PEND)]
        self.assertEqual(len(names), 1)
        self.assertIsNone(json.load(open(os.path.join(ds.STATE, names[0]))).get("tp"))

    def test_no_flag_ask_without_a_note_or_before_a_beat_is_due(self):
        self.tool()
        self.assertEqual(self.asked, [])  # no note: only local checks
        self.spawn()
        self.tool()
        self.asked.clear()
        self.tool()
        self.assertEqual(self.asked, [])  # a beat 10 minutes not yet due: no network call

    def test_a_note_already_stopped_is_not_ended_as_died(self):
        self.spawn()
        self.tool()
        self.make_job(dead=True)
        for n in os.listdir(ds.STATE):
            if n.startswith(ds.HELPER_PEND):
                p = os.path.join(ds.STATE, n)
                ds.write_private(p, json.dumps({**json.load(open(p)), "tp": "abc"}))
        ds.jobs_hook(self.base("SessionStart", source="startup"))
        self.assertEqual([r for r in self.rows(hg.STEPS) if r.get("result") == "died"], [])

    def make_job(self, dead):
        ds.jobs_hook(self.base("SubagentStart", agent_type="general-purpose"))
        if dead:
            def fn(st):
                for r in st["jobs"].values():
                    r["pid"], r["pstart"] = 99999999, None
                return True
            ds._jobs_update(self.agent_slug(), fn)

    def agent_slug(self):
        return "web-app"

    def test_a_died_job_ends_its_row_as_died_at_session_start(self):
        self.spawn()
        self.tool()
        self.make_job(dead=True)
        n = len(self.posts)
        ds.jobs_hook(self.base("SessionStart", source="startup"))
        ends = [r for r in self.rows(hg.STEPS) if r.get("result") == "died"]
        self.assertEqual([(r["step_id"], sorted(r)) for r in ends],
                         [(f"XLI-1139/build/{hg.TID}", ["ended", "result", "step_id"])])
        ds.jobs_hook(self.base("SessionStart", source="startup"))
        self.assertEqual(len([r for r in self.rows(hg.STEPS) if r.get("result") == "died"]), 1)
        self.assertGreater(len(self.posts), n)

    def test_a_running_job_is_left_alone(self):
        self.spawn()
        self.tool()
        self.make_job(dead=False)
        ds.jobs_hook(self.base("SessionStart", source="startup"))
        self.assertEqual([r for r in self.rows(hg.STEPS) if r.get("result") == "died"], [])

    def test_session_start_with_dds_down_raises_nothing(self):
        self.spawn()
        self.tool()
        self.make_job(dead=True)
        self.down = True
        ds.jobs_hook(self.base("SessionStart", source="startup"))

    def test_no_dds_step_line_with_fill_on_gives_one_line_and_no_block(self):
        self.fill = True
        out = self.spawn(prompt="Do it.\n", tid="toolu_01noline")
        text = json.dumps(out)
        self.assertIsNone(self.denied(out))
        self.assertIn("no dds-step line", text)
        self.assertIn("spawn a fresh helper", text)  # note 4: a resumed helper holds a lane PT reads as free
        self.assertIn("do not resume", text)

    def test_no_dds_step_line_with_fill_off_gives_no_line(self):
        out = self.spawn(prompt="Do it.\n", tid="toolu_01noline")
        self.assertNotIn("dds-step line", json.dumps(out))

    def test_a_brief_with_the_line_gets_no_warning_even_with_fill_on(self):
        self.fill = True
        self.assertNotIn("dds-step line", json.dumps(self.spawn()))


class FillIsOn(hg.HelperGate):
    def setUp(self):
        super().setUp()
        self.rows_back = []
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if method == "GET" and path.startswith(hg.ROWS + "?") and "Job+facts" in path.replace("%20", "+"):
                return 200, "application/json", json.dumps({"rows": self.rows_back, "more": False})
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = http

    def fill_row(self, result, repo="senoff/x-live"):
        return {"cells": {"key": f"switch / driver / fill / {repo} @ 2026-12-22T10:00:00Z", "result": result}}

    def test_on_shadow_off_and_nothing(self):
        agent = {"workbook_id": "w1"}
        for rows, want in (([self.fill_row("on")], True), ([self.fill_row("shadow")], False), ([], False)):
            self.rows_back = rows
            for n in os.listdir(ds.STATE):
                if n.startswith("fill-on"):
                    os.remove(os.path.join(ds.STATE, n))
            self.assertIs(ds.fill_is_on(agent, "k"), want)


if __name__ == "__main__":
    unittest.main()
