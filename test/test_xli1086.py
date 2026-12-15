#!/usr/bin/env python3
"""XLI-1086 (XLI-909 S2b): woken per agent-hour for the burn rows S2a writes (woken None until now). Plan v1 (sha256
7848e6c4), rulings R4, R17, R22, R27-R30 in ops/plans/xli-909-rulings.md.

burn_woken(s, rows, now) -> NEW rows (R30: the input rows are never changed) with "woken" set per whole UTC hour
H = [h, h+1h), from agent s's own finished waits (waits-<s>.rows) and jobs (jobs-<s>.json) only (R27: the open-state
waits-<s>.json is never read, so an idle stretch still open reads None):
True when a notice or subagent span overlaps H, an idle wait ends in H (the person typed then), or a job has
started < h+1h with no ended or ended > h; False only when one finished idle wait has start <= h and end >= h+1h and
nothing is True; else None (R4). Whole hours only: the running hour and later read None (R17). Never raises, never
prints (R22): a bad slug, file or row reads as nothing; a non-dict row is passed through unchanged.
Expected answers are worked by hand from those rules. Planted files in the harness HOME only (a throwaway HOME).
Premise probes (p*) document the records' meaning through the plugin's own hook code and pass at the base.
Run: python3 -I -m pytest -q test/test_xli1086.py"""
import copy
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME and datastash folder; no network)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
NOW = datetime(2026, 12, 15, 18, 5, tzinfo=timezone.utc)
MISSING = "the plugin has no burn_woken(s, rows, now) (XLI-1086)"
S = "pm-one"
SID = "11111111-2222-3333-4444-555555555555"


def load():
    loader = importlib.machinery.SourceFileLoader("datastash_xli1086", BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("datastash_xli1086", loader))
    loader.exec_module(mod)
    return mod


def t(hhmm):
    h, m = hhmm.split(":")
    return datetime(2026, 12, 15, int(h), int(m), tzinfo=timezone.utc).timestamp()


def row(hour, model="opus"):
    return {"key": f"2026-12-15T{hour}:00:00Z|pm one|{model}", "hour": f"2026-12-15T{hour}:00:00Z", "agent": "pm one",
            "model": model, "est_usd": 1.0, "woken": None}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load()

    def setUp(self):
        os.makedirs(self.ds.STATE, exist_ok=True)
        for n in (f"waits-{S}.rows", f"jobs-{S}.json", f"waits-{S}.json"):
            p = os.path.join(self.ds.STATE, n)
            if os.path.exists(p):
                os.remove(p)

    def waits(self, *spans, tail=""):
        with open(os.path.join(self.ds.STATE, f"waits-{S}.rows"), "w") as f:
            for i, (label, a, b) in enumerate(spans):
                f.write(json.dumps({"key": f"{label}-{i}", "label": label, "start": t(a), "end": t(b),
                                    "seconds": int(t(b) - t(a)), "dds": "on"}) + "\n")
            f.write(tail)

    def jobs(self, **jobs):
        with open(os.path.join(self.ds.STATE, f"jobs-{S}.json"), "w") as f:
            json.dump({"jobs": jobs}, f)

    def fn(self):
        fn = getattr(self.ds, "burn_woken", None)
        self.assertTrue(callable(fn), MISSING)
        return fn

    def woken(self, hours):
        out = self.fn()(S, [row(h) for h in hours], NOW)
        return {r["hour"][11:13]: r["woken"] for r in out}

    def hook(self, ev, at, **kw):
        self.ds._waits_agent = lambda inp: S
        self.ds._waits_hook(dict({"hook_event_name": ev, "session_id": SID}, **kw), t(at))


class Premises(Base):
    """Pass at base: the records' own meaning (comp_q_3.py _waits_hook), run through the plugin's hook code."""
    def rows(self):
        return [(r["label"], r["start"], r["end"]) for r in self.ds.waits_rows(S)[0]]

    def test_p1_tool_call_after_stop_ends_idle_with_no_row(self):
        self.hook("Stop", "10:05")
        self.hook("PreToolUse", "13:00", tool_name="Read")
        self.assertEqual(self.rows(), [])

    def test_p2_typed_prompt_after_stop_is_one_idle_row(self):
        self.hook("Stop", "10:05")
        self.hook("UserPromptSubmit", "14:30", prompt="go on")
        self.assertEqual(self.rows(), [("idle", t("10:05"), t("14:30"))])

    def test_p3_prompt_with_no_prior_stop_writes_nothing(self):
        self.hook("UserPromptSubmit", "14:30", prompt="go on")
        self.assertEqual(self.rows(), [])

    def test_p4_no_files_read_as_nothing(self):
        self.assertEqual(self.ds.waits_rows(S), ([], 0))
        self.assertEqual(self.ds._jobs_read(S), {"jobs": {}})


class Woken(Base):
    def test_w1_idle_row_covering_whole_hours_is_false(self):
        self.waits(("idle", "10:05", "14:30"))
        self.assertEqual(self.woken(["11", "12", "13"]), {"11": False, "12": False, "13": False})

    def test_w2_typed_prompt_hour_is_true_and_part_hour_not_false(self):
        self.waits(("idle", "10:05", "14:30"))
        w = self.woken(["10", "14"])
        self.assertIsNone(w["10"], "an hour the idle wait covers only in part is unknown")
        self.assertIs(w["14"], True, "the person typed in this hour")

    def test_w3_notice_or_subagent_overlap_is_true(self):
        self.waits(("idle", "09:05", "16:30"), ("notice", "11:50", "12:10"), ("subagent", "14:20", "14:40"))
        self.assertEqual(self.woken(["11", "12", "13", "14", "15"]),
                         {"11": True, "12": True, "13": False, "14": True, "15": False})

    def test_w4_running_or_late_ended_job_is_true(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs(**{"sh:a": {"kind": "shell", "started": t("10:30"), "ended": t("11:10")},
                     "sub:b": {"kind": "subagent", "started": t("13:40")}})
        self.assertEqual(self.woken(["10", "11", "12", "13", "15"]),
                         {"10": True, "11": True, "12": False, "13": True, "15": True})

    def test_w5_no_records_is_none_never_false(self):
        self.assertEqual(self.woken(["11", "12"]), {"11": None, "12": None})

    def test_w6_bad_files_never_raise_and_read_none(self):
        with open(os.path.join(self.ds.STATE, f"waits-{S}.rows"), "w") as f:
            f.write('not json\n{"label": "idle", "start": "x", "end": 5}\n')
        with open(os.path.join(self.ds.STATE, f"jobs-{S}.json"), "w") as f:
            f.write("[1, 2")
        self.assertEqual(self.woken(["11"]), {"11": None})

    def test_w7_bad_slug_reads_nothing(self):
        self.waits(("idle", "09:05", "16:30"))
        os.makedirs(os.path.join(self.ds.STATE, "waits-.."), exist_ok=True)  # what "../x" would reach unchecked
        with open(os.path.join(self.ds.STATE, "waits-..", "x.rows"), "w") as f:
            f.write(json.dumps({"key": "i", "label": "idle", "start": t("09:05"), "end": t("16:30")}) + "\n")
        out = self.fn()("../x", [row("11")], NOW)
        self.assertEqual([r["woken"] for r in out], [None])


class Rulings(Base):
    def test_r30_input_rows_are_never_changed(self):
        self.waits(("idle", "09:05", "16:30"), ("notice", "11:50", "12:10"))
        rows = [row("11"), row("13"), row("09")]
        before = copy.deepcopy(rows)
        out = self.fn()(S, rows, NOW)
        self.assertEqual(rows, before, "R30: burn_woken never changes the input rows")
        self.assertEqual([r["woken"] for r in out], [True, False, None])
        for a, b in zip(out, rows):
            self.assertIsNot(a, b, "R30: new rows, not the input dicts")
            self.assertEqual({k: v for k, v in a.items() if k != "woken"}, {k: v for k, v in b.items() if k != "woken"})

    def test_r27_open_idle_stretch_is_none_not_false(self):
        self.hook("Stop", "10:05")  # the open idle lives only in waits-<s>.json; no finished row
        self.assertTrue(os.path.exists(os.path.join(self.ds.STATE, f"waits-{S}.json")))
        self.assertEqual(self.ds.waits_rows(S)[0], [])
        self.assertEqual(self.woken(["11", "12", "13"]), {"11": None, "12": None, "13": None},
                         "R27: an open idle stretch counts only once it closes")

    def test_r22_never_prints(self):
        self.waits(("idle", "09:05", "16:30"))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.fn()(S, [row("11"), "x", None], NOW)
            self.fn()(S, None, NOW)
            self.fn()(None, [row("11")], "not a time")
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_r17_running_hour_and_later_are_none(self):
        self.jobs(**{"sub:b": {"kind": "subagent", "started": t("13:40")}})
        self.assertEqual(self.woken(["17", "18"]), {"17": True, "18": None})


class BadJobsR33(Base):
    """R33: a bad jobs file makes the hour None, never False (False needs proof). Bad = the file EXISTS but is not a
    JSON object whose "jobs" is an object of good entries (good: object, number "started", "ended" number or absent)."""
    def jobs_raw(self, text):
        with open(os.path.join(self.ds.STATE, f"jobs-{S}.json"), "w") as f:
            f.write(text)

    def test_r33_jobs_not_json_idle_hour_is_none(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs_raw("this is not json")
        self.assertEqual(self.woken(["11", "12"]), {"11": None, "12": None}, "R33: a jobs file that is not JSON")

    def test_r33_jobs_half_written_idle_hour_is_none(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs_raw('{"jobs": {"sh:a": {"kind": "shell", "started": %d' % t("10:30"))
        self.assertEqual(self.woken(["11", "12"]), {"11": None, "12": None}, "R33: a half-written jobs file")

    def test_r33_jobs_not_an_object_idle_hour_is_none(self):
        self.waits(("idle", "09:05", "16:30"))
        for text in ('{"jobs": [1, 2]}', '{"jobs": "none"}', '{"jobs": null}'):
            self.jobs_raw(text)
            self.assertEqual(self.woken(["11"]), {"11": None}, "R33: jobs is not an object: " + text)

    def test_r33_one_bad_entry_among_good_ones_is_none(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs(**{"sh:a": {"kind": "shell", "started": t("10:30"), "ended": t("10:50")},
                     "sub:b": {"kind": "subagent", "started": t("14:10"), "ended": t("14:20")},
                     "bad": {"kind": "shell", "started": "10:00"}})
        w = self.woken(["11", "12", "13"])
        self.assertEqual(w, {"11": None, "12": None, "13": None}, "R33: one bad entry means no hour can be False")

    def test_r33_good_job_keeps_true_beside_a_bad_entry(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs(**{"sh:a": {"kind": "shell", "started": t("10:30"), "ended": t("11:10")}, "bad": "x"})
        w = self.woken(["10", "11", "12"])
        self.assertEqual(w, {"10": True, "11": True, "12": None}, "R33: a good job still proves woken; other hours None")

    def test_r33_notice_overlap_stays_true_with_bad_jobs_file(self):
        self.waits(("idle", "09:05", "16:30"), ("notice", "11:50", "12:10"), ("subagent", "14:20", "14:40"))
        self.jobs_raw("[1, 2")
        self.assertEqual(self.woken(["11", "12", "13", "14"]), {"11": True, "12": True, "13": None, "14": True},
                         "R33: a waits record still proves woken; an idle-only hour is None")

    def test_r33_idle_ending_in_hour_stays_true_with_bad_jobs_file(self):
        self.waits(("idle", "10:05", "14:30"))
        self.jobs_raw("not json")
        self.assertEqual(self.woken(["12", "14"]), {"12": None, "14": True}, "R33: the typed prompt hour is still True")

    def test_r33_absent_jobs_file_is_not_bad_idle_hour_is_false(self):
        self.waits(("idle", "09:05", "16:30"))
        self.assertFalse(os.path.exists(os.path.join(self.ds.STATE, f"jobs-{S}.json")))
        self.assertEqual(self.woken(["11", "12"]), {"11": False, "12": False}, "R33: an absent jobs file means no jobs")

    def test_r33_empty_jobs_object_is_good_idle_hour_is_false(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs()
        self.assertEqual(self.woken(["11"]), {"11": False}, "R33: {'jobs': {}} is a good file with no jobs")


class AskR32(Base):
    """R32: an "ask" wait (the agent waiting on the person) neither marks the hour woken (True) nor proves it idle
    (False). It is ignored."""
    def test_r32_only_an_ask_wait_is_none(self):
        self.waits(("ask", "11:10", "11:40"))
        self.assertEqual(self.woken(["11", "12"]), {"11": None, "12": None}, "R32: an ask alone proves nothing")

    def test_r32_ask_covering_whole_hours_is_not_idle_proof(self):
        self.waits(("ask", "10:05", "14:30"))
        self.assertEqual(self.woken(["11", "12", "13"]), {"11": None, "12": None, "13": None},
                         "R32: an ask wait covering the hour does not prove it idle")

    def test_r32_ask_inside_idle_covered_hour_is_still_false(self):
        self.waits(("idle", "09:05", "16:30"), ("ask", "12:10", "12:20"))
        self.assertEqual(self.woken(["11", "12", "13"]), {"11": False, "12": False, "13": False},
                         "R32: an ask inside an idle-covered hour is ignored, so the hour stays False")

    def test_r32_ask_ending_inside_hour_is_not_true(self):
        self.waits(("idle", "09:05", "16:30"), ("ask", "11:30", "12:20"))
        w = self.woken(["11", "12"])
        self.assertIsNot(w["12"], True, "R32: an ask ending in the hour is not a typed prompt")
        self.assertEqual(w, {"11": False, "12": False}, "R32: the ask is ignored, the idle wait still covers")
        self.waits(("ask", "11:30", "12:20"))
        self.assertEqual(self.woken(["12"]), {"12": None}, "R32: an ask ending in the hour, no idle, is not True")

    def test_r32_ask_does_not_cut_an_idle_cover(self):
        self.waits(("idle", "09:05", "16:30"), ("ask", "11:00", "13:00"))
        self.assertEqual(self.woken(["11", "12"]), {"11": False, "12": False}, "R32: an ask never ends or splits idle")


class Edges(Base):
    def test_idle_ending_exactly_at_next_hour_covers(self):
        self.waits(("idle", "10:05", "13:00"))
        self.assertEqual(self.woken(["12", "13"]), {"12": False, "13": True})

    def test_idle_starting_exactly_at_hour_covers(self):
        self.waits(("idle", "11:00", "12:30"))
        self.assertEqual(self.woken(["11", "12"]), {"11": False, "12": True})

    def test_spans_touching_only_the_edge_do_not_wake(self):
        self.waits(("idle", "09:05", "16:30"), ("notice", "10:30", "11:00"), ("subagent", "13:00", "13:20"))
        self.jobs(**{"sh:a": {"kind": "shell", "started": t("13:40"), "ended": t("14:00")},
                     "sh:b": {"kind": "shell", "started": t("16:00"), "ended": t("16:10")}})
        self.assertEqual(self.woken(["11", "12", "14", "15"]), {"11": False, "12": False, "14": False, "15": False})

    def test_two_models_in_one_hour_get_the_same_woken(self):
        self.waits(("idle", "09:05", "16:30"), ("notice", "12:10", "12:20"))
        out = self.fn()(S, [row("11", "opus"), row("11", "sonnet"), row("12", "opus"), row("12", "haiku")], NOW)
        self.assertEqual([r["woken"] for r in out], [False, False, True, True])

    def test_half_written_last_line_is_not_read(self):
        self.waits(("idle", "09:05", "16:30"), tail='{"key": "n", "label": "notice", "start": %d, "end": %d'
                   % (t("11:10"), t("11:20")))
        self.assertEqual(self.woken(["11"]), {"11": False})

    def test_jobs_file_not_a_dict_reads_none_r33(self):
        self.waits(("idle", "09:05", "16:30"))
        with open(os.path.join(self.ds.STATE, f"jobs-{S}.json"), "w") as f:
            f.write("[1, 2]")
        self.assertEqual(self.woken(["11"]), {"11": None}, "R33: a jobs file that is a list is bad, never False")

    def test_bad_job_entries_read_none_r33(self):
        self.waits(("idle", "09:05", "16:30"))
        self.jobs(**{"a": "x", "b": {"started": "10:00"}, "c": {"started": True}, "d": {"ended": t("11:30")}})
        self.assertEqual(self.woken(["11"]), {"11": None}, "R33: bad job entries make the hour None, never False")

    def test_non_dict_and_bad_hour_rows(self):
        self.waits(("idle", "09:05", "16:30"))
        bad = dict(row("11"), hour="soon")
        out = self.fn()(S, ["x", None, 5, bad, row("12")], NOW)
        self.assertEqual(out[:3], ["x", None, 5], "a non-dict row is passed through unchanged")
        self.assertIsNone(out[3]["woken"])
        self.assertIs(out[4]["woken"], False)


if __name__ == "__main__":
    unittest.main()
