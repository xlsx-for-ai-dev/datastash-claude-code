#!/usr/bin/env python3
"""Offline tests for XLI-501 (plugin 1.0.67): measured waits per agent, no estimates, and the person's typed A/B day.
- Recorded from the hooks as they happen (labels and times only): a notice until the agent's next step; a subagent until
  its result was read (foreground: when it returns; background: the main session's next step after it stopped); the
  agent's turn end until the person's next typed prompt (a wake by anything else is not counted); a subagent's own hooks
  are not the agent's waits.
- Asks: datastash's own ask_opened and answer_given times from the agent's event log, by ask instance.
- Day totals count overlapping waits once and split a wait at midnight (UTC); each wait carries DDS on or off.
- The A/B switch: only the person's typed "datastash dds off for a day" / "datastash dds on" (through the checker), for
  the agent of that session; the measured difference = waiting in the off window minus the same length before it.
- "datastash dds stats" shows only those measurements; the estimated hours line is hidden and its counter never starts.
- The send: rows to "Waits: <name>" (key, label, start, end, seconds, dds) and "Waits per day: <name>", once each; a
  private agent sends nothing.
No network, no key; a throwaway HOME, under test/harness.py.
Run: python3 -I test/test_xli501.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import Base, ds  # noqa: E402

SID = "5e55a501-0000-4000-8000-000000000501"
T0 = 1795900000.0  # 2026-11-29 (UTC)
INST = "aaaaaaaa-bbbb-4ccc-8ddd-000000000501"


class Waits(Base):
    def setUp(self):
        super().setUp()
        self.slug = "web-app"
        self.agent = dict(ds.read_json(ds.conf_path(self.slug), {}), slug=self.slug,
                          agent_id="11111111-aaaa-bbbb-cccc-000000000501")
        saved = {n: getattr(ds, n) for n in ("_own_agent", "is_main_session", "off_here", "mcp_tool", "api_json",
                                             "start_check", "agent_private")}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        ds._own_agent = lambda inp: dict(self.agent)
        ds.is_main_session = lambda me: False
        ds.off_here = lambda inp: False
        ds._WAITS_SAW.clear()
        for p in (ds.AB_PATH,):
            if os.path.exists(p):
                os.replace(p, p + f".old-{time.time()}")

    def hook(self, ev, at, **kw):
        return ds.waits_hook(dict({"hook_event_name": ev, "session_id": SID, "cwd": self.folder}, **kw), now=at)

    def rows(self):
        return ds.waits_rows(self.slug)[0]

    # notice
    def test_notice_until_next_step(self):
        ds.waits_notice(self.slug, now=T0)
        ds.waits_notice(self.slug, now=T0 + 30)  # a second arrival while one waits: the first one's start stands
        self.hook("PostToolUse", T0 + 40, tool_name="Bash", tool_use_id="t0")  # nothing ends here
        self.assertEqual(self.rows(), [])
        self.hook("PreToolUse", T0 + 95, tool_name="Bash", tool_use_id="t1")
        (r,) = self.rows()
        self.assertEqual((r["label"], r["start"], r["end"], r["seconds"], r["dds"]), ("notice", T0, T0 + 95, 95, "on"))
        self.assertEqual(sorted(r), ["dds", "end", "key", "label", "seconds", "start"])  # labels and times only
        self.hook("PreToolUse", T0 + 200, tool_name="Bash", tool_use_id="t2")
        self.assertEqual(len(self.rows()), 1)  # one notice, one wait

    def test_notice_ends_at_the_persons_prompt_too(self):
        ds.waits_notice(self.slug, now=T0)
        self.hook("UserPromptSubmit", T0 + 600, prompt="hi")
        self.assertEqual([(r["label"], r["seconds"]) for r in self.rows()], [("notice", 600)])

    def test_a_subagents_own_hooks_are_not_the_agents_waits(self):
        ds.waits_notice(self.slug, now=T0)
        self.hook("PreToolUse", T0 + 50, tool_name="Bash", tool_use_id="s1", agent_id="sub-1")
        self.assertEqual(self.rows(), [])

    def test_no_agent_here_records_nothing(self):
        ds._own_agent = lambda inp: None
        self.hook("Stop", T0)
        self.hook("UserPromptSubmit", T0 + 60, prompt="hi")
        self.assertEqual(self.rows(), [])

    # subagents
    def test_foreground_subagent_until_it_returns(self):
        self.hook("PreToolUse", T0, tool_name="Agent", tool_use_id="a1")
        self.hook("PostToolUse", T0 + 300, tool_name="Agent", tool_use_id="a1", tool_response={"content": "done"})
        self.assertEqual([(r["label"], r["seconds"]) for r in self.rows()], [("subagent", 300)])

    def test_background_subagent_until_its_result_is_read(self):
        self.hook("PreToolUse", T0, tool_name="Agent", tool_use_id="a2")
        self.hook("PostToolUse", T0 + 1, tool_name="Agent", tool_use_id="a2",
                  tool_response={"isAsync": True, "status": "async_launched", "agentId": "abc123"})
        self.hook("PreToolUse", T0 + 50, tool_name="Bash", tool_use_id="b1")  # still running: nothing ends
        self.assertEqual(self.rows(), [])
        self.hook("SubagentStop", T0 + 900, agent_id="other")  # another subagent: not this one
        self.hook("SubagentStop", T0 + 1000, agent_id="abc123")
        self.assertEqual(self.rows(), [])
        self.hook("PreToolUse", T0 + 1060, tool_name="Read", tool_use_id="r1")  # the main session's next step
        self.assertEqual([(r["label"], r["start"], r["seconds"]) for r in self.rows()], [("subagent", T0, 1060)])

    def test_failed_subagent_call_is_dropped(self):
        self.hook("PreToolUse", T0, tool_name="Task", tool_use_id="a3")
        self.hook("PostToolUseFailure", T0 + 5, tool_name="Task", tool_use_id="a3")
        self.hook("PreToolUse", T0 + 50, tool_name="Bash", tool_use_id="b2")
        self.assertEqual(self.rows(), [])

    # idle
    def test_idle_until_the_person_types(self):
        self.hook("Stop", T0)
        self.hook("Stop", T0 + 10)  # the latest turn end starts the wait
        self.hook("UserPromptSubmit", T0 + 1810, prompt="next card please")
        self.assertEqual([(r["label"], r["start"], r["seconds"]) for r in self.rows()], [("idle", T0 + 10, 1800)])

    def test_a_wake_by_anything_else_is_not_a_wait_on_the_person(self):
        self.hook("Stop", T0)
        self.hook("PreToolUse", T0 + 300, tool_name="Bash", tool_use_id="w1")  # woke by itself (a notice, a timer)
        self.hook("UserPromptSubmit", T0 + 900, prompt="hi")
        self.assertEqual(self.rows(), [])
        self.hook("Stop", T0 + 1000)
        self.hook("UserPromptSubmit", T0 + 1100, prompt="<task-notification>\n<task-id>x</task-id>")
        self.assertEqual(self.rows(), [])

    def test_under_a_second_is_not_a_wait(self):
        ds.waits_notice(self.slug, now=T0)
        self.hook("PreToolUse", T0 + 0.4, tool_name="Bash", tool_use_id="q")
        self.assertEqual(self.rows(), [])

    # asks, from datastash's own times
    def test_asks_from_the_event_log(self):
        pages = [
            {"events": [{"sequence": 1, "kind": "ask_opened", "mine": True, "correlation_id": INST,
                         "at": "2026-11-29T10:00:00.000Z"},
                        {"sequence": 2, "kind": "ask_opened", "correlation_id": INST.replace("501", "777"),
                         "at": "2026-11-29T10:01:00.000Z"},  # another agent's ask
                        {"sequence": 3, "kind": "status_set", "mine": True, "at": "2026-11-29T10:02:00.000Z",
                         "body": {"doc": {"doing": "words never kept"}}}],
             "last_sequence": 3, "more": True},
            {"events": [{"sequence": 4, "kind": "answer_given", "correlation_id": INST, "at": "2026-11-29T10:45:30.000Z"},
                        {"sequence": 5, "kind": "ask_opened", "mine": True, "correlation_id": INST.replace("501", "502"),
                         "at": "2026-11-29T11:00:00.000Z"}],
             "last_sequence": 5, "more": False}]
        got = []

        def api_json(method, path, key, body=None, timeout=40):
            got.append(path)
            return pages[len(got) - 1] if len(got) <= len(pages) else {"events": [], "last_sequence": 5}
        ds.api_json = api_json
        ds.waits_read_asks(self.agent, "ldgr_ag_test")
        self.assertTrue(got[0].startswith(ds.AGENT_EVENTS_PATH + "?") and "since_sequence=0" in got[0])
        self.assertIn("since_sequence=3", got[1])
        (r,) = self.rows()
        self.assertEqual((r["label"], r["key"], r["seconds"]), ("ask", f"ask-{INST}", 2730))
        st = ds._waits_read(self.slug)
        self.assertEqual(st["seq"], 5)
        self.assertEqual(list(st["asks"]), [INST.replace("501", "502")])  # still open: no row yet
        with open(ds._waits_path(self.slug)) as f:
            self.assertNotIn("words never kept", f.read())
        ds.waits_read_asks(self.agent, "ldgr_ag_test")
        self.assertIn("since_sequence=5", got[2])
        self.assertEqual(len(self.rows()), 1)

    # days
    def test_day_totals_count_overlaps_once_and_split_at_midnight(self):
        mid = (int(T0 // 86400) + 1) * 86400.0
        rows = [{"key": "a", "start": mid - 3600, "end": mid + 1800, "dds": "on"},
                {"key": "b", "start": mid - 1800, "end": mid - 600, "dds": "on"},  # inside a: counted once
                {"key": "c", "start": mid + 3600, "end": mid + 7200, "dds": "off"}]
        days = ds.waits_by_day(rows)
        d1, d2 = ds._waits_day(mid - 1), ds._waits_day(mid)
        self.assertEqual(days[d1], {"on": 3600.0, "off": 0.0})
        self.assertEqual(days[d2], {"on": 1800.0, "off": 3600.0})

    # A/B
    def test_typed_switch_only_through_the_checker(self):
        self.assertEqual(ds.ab_kind("datastash dds off for a day"), "dds_ab_off")
        self.assertEqual(ds.ab_kind("DDS off for a day."), "dds_ab_off")
        self.assertEqual(ds.ab_kind("datastash dds on"), "dds_ab_on")
        for t in ("dds off", "turn dds off for a day please", "dds estimates on", "dds stats", None):
            self.assertIsNone(ds.ab_kind(t), t)
        checks = []
        ds.start_check = lambda shape, kind, prompt, data: checks.append((kind, prompt, data)) or True
        inp = {"hook_event_name": "UserPromptSubmit", "session_id": SID, "cwd": self.folder,
               "prompt": "datastash dds off for a day", "transcript_path": os.path.join(self.folder, "t.jsonl")}
        self.addCleanup(setattr, ds, "hook_shape", ds.hook_shape)
        ds.hook_shape = lambda i: (SID, i["transcript_path"], "p-1")
        note = ds.ab_prompt_context(inp)
        self.assertIn(ds.AB_OFF_SAYING, note)
        self.assertEqual(checks, [("dds_ab_off", "datastash dds off for a day", {"slug": self.slug})])
        self.assertFalse(ds.ab_off(self.slug))  # nothing changed in the hook itself

    def test_checker_sets_and_ends_the_off_day(self):
        rec = {"kind": "dds_ab_off", "prompt": "datastash dds off for a day", "data": {"slug": self.slug}}
        (line,) = ds.ab_typed(rec, now=T0)
        self.assertTrue(line.startswith("DDS wake-ups are off for web-app until "), line)
        self.assertTrue(ds.ab_off(self.slug, T0 + 3600) and not ds.ab_off(self.slug, T0 + ds.AB_LENGTH + 1))
        self.assertIn("already off", ds.ab_typed(rec, now=T0 + 60)[0])
        self.assertEqual(ds.ab_typed(dict(rec, prompt="datastash dds on"), now=T0 + 7200), [])  # kind and words differ
        on = {"kind": "dds_ab_on", "prompt": "datastash dds on", "data": {"slug": self.slug}}
        self.assertEqual(ds.ab_typed(on, now=T0 + 7200), ["DDS wake-ups are on again for web-app."])
        self.assertFalse(ds.ab_off(self.slug, T0 + 7300))
        self.assertTrue(ds.ab_off(self.slug, T0 + 3600))  # the hours it was off stay recorded as off
        self.assertEqual(ds.ab_typed(on, now=T0 + 7400), ["DDS wake-ups were already on for web-app. Nothing changed."])

    def test_waits_carry_dds_off_during_the_off_day(self):
        ds._ab_set(self.slug, False, now=T0)
        ds.waits_notice(self.slug, now=T0 + 100)
        self.hook("PreToolUse", T0 + 700, tool_name="Bash", tool_use_id="x")
        self.assertEqual([r["dds"] for r in self.rows()], ["off"])

    # stats
    def stats_with(self, now):
        return ds.dds_stats_text(now=now)

    def test_stats_measured_difference(self):
        a = T0 + 3 * 86400
        st_fix = lambda st: st.update(since=a - 2 * 86400) or True  # noqa: E731  recording since before the window
        ds._waits_update(self.slug, st_fix)
        ds._ab_set(self.slug, False, now=a)
        before = [("notice", a - 7200, a - 3600), ("idle", a - 5400, a - 1800)]  # union 5400 s before (DDS on)
        during = [("notice", a + 3600, a + 3600 + 10800)]  # 10800 s while off

        def add(st):
            for label, x, y in before + during:
                ds._waits_add(st, self.slug, label, x, y)
            return True
        ds._waits_update(self.slug, add)
        text = self.stats_with(a + 2 * 86400)
        self.assertTrue(text.startswith(ds.STATS_HEAD))
        self.assertIn("waited 3 h in 24 h with DDS off, 1.5 h in the 24 h before with DDS on. Measured "
                      "difference: 1.5 h less waiting with DDS on.", text)
        self.assertIn("with DDS off", text)
        self.assertNotIn("estimate", text.lower())
        self.assertNotIn(ds.STATS_NO_AB, text)

    def test_stats_open_short_and_none(self):
        self.assertIn(ds.STATS_NONE, self.stats_with(T0))
        self.assertIn(ds.STATS_NO_AB, self.stats_with(T0))
        ds._ab_set(self.slug, False, now=T0)
        self.assertIn("the difference shows once that ends", self.stats_with(T0 + 60))
        self.assertIn("were not recorded for the whole same length of time before it", self.stats_with(T0 + 2 * 86400))

    def test_stats_phrase(self):
        for t in ("datastash dds stats", "dds stats", "show dds stats", "show datastash stats"):
            self.assertEqual(ds.onboard_phrase(t), "dds_stats", t)

    # the estimate is hidden
    def test_estimated_hours_line_is_hidden(self):
        ds.write_private(ds.HOURS_PATH, json.dumps({"hours": 12.4, "agents": 1, "subagents": 3}))
        self.assertIsNone(ds.hours_text())
        self.assertEqual(ds.hours_status(), "none")
        self.spawned.clear()
        ds.hours_kick()
        self.assertEqual(self.spawned, [])

    # the send
    def test_send_once_to_the_agents_own_tabs(self):
        calls = []
        ds.mcp_tool = lambda key, name, args, timeout=60: calls.append((name, json.loads(json.dumps(args)))) or (False, {})
        tabs = []
        ds.api_json = lambda method, path, key, body=None, timeout=40: tabs.append((method, path, body)) or \
            {"events": [], "last_sequence": 0}
        ds.waits_notice(self.slug, now=T0)
        self.hook("PreToolUse", T0 + 95, tool_name="Bash", tool_use_id="t1")
        self.assertEqual(ds.waits_send(self.agent, "ldgr_ag_test"), 1)
        made = [(b["name"], b["key_column"]) for m, p, b in tabs if p == "/api/v1/agent/tabs"]
        self.assertEqual(made, [("Waits: web-app", "key"), ("Waits per day: web-app", "key")])  # keyed tabs, made once
        (n1, a1), (n2, a2) = calls
        self.assertEqual((n1, a1["tab"], a1["key"]), ("ledger_rows_upsert", "Waits: web-app", "key"))
        (row,) = a1["rows"]
        self.assertEqual(sorted(row), ["dds", "end", "key", "label", "seconds", "start"])
        self.assertEqual((row["label"], row["seconds"], row["dds"]), ("notice to next step", 95, "on"))
        self.assertEqual(a2["tab"], "Waits per day: web-app")
        self.assertEqual((a2["rows"][0]["waited_seconds"], a2["rows"][0]["dds_on_seconds"], a2["rows"][0]["dds_off_seconds"]), (95, 95, 0))
        calls.clear()
        self.assertEqual(ds.waits_send(self.agent, "ldgr_ag_test"), 0)
        self.assertEqual(calls, [])
        ds.waits_notice(self.slug, now=T0 + 500)
        self.hook("PreToolUse", T0 + 560, tool_name="Bash", tool_use_id="t2")
        tabs.clear()
        self.assertEqual(ds.waits_send(self.agent, "ldgr_ag_test"), 1)
        self.assertEqual([p for m, p, b in tabs if p == "/api/v1/agent/tabs"], [])  # not made again
        self.assertEqual([r["seconds"] for r in calls[0][1]["rows"]], [60])  # only the new row

    def test_private_agent_sends_nothing(self):
        calls = []
        ds.mcp_tool = lambda *a, **k: calls.append(a) or (False, {})
        ds.api_json = lambda *a, **k: calls.append(a) or {}
        ds.agent_private = lambda agent: True
        ds.waits_notice(self.slug, now=T0)
        self.hook("PreToolUse", T0 + 95, tool_name="Bash", tool_use_id="t1")
        self.assertEqual(ds.waits_send(self.agent, "ldgr_ag_test"), 0)
        self.assertEqual(calls, [])
        self.assertEqual(len(self.rows()), 1)  # kept on this computer

    def test_compact_keeps_unsent_and_recent_rows(self):
        def add(st):
            for i in range(3):
                ds._waits_add(st, self.slug, "idle", T0 - 60 * 86400 + i * 100, T0 - 60 * 86400 + i * 100 + 50)
            return True
        ds._waits_update(self.slug, add)
        mark = os.path.getsize(ds._waits_rows_path(self.slug))
        ds._waits_update(self.slug, lambda st: st.update(sent_to=mark) or True)
        ds._waits_update(self.slug, lambda st: ds._waits_add(st, self.slug, "idle", T0, T0 + 60))  # not sent yet
        keep = ds.WAITS_COMPACT_BYTES
        ds.WAITS_COMPACT_BYTES = 1
        self.addCleanup(setattr, ds, "WAITS_COMPACT_BYTES", keep)
        self.assertTrue(ds.waits_compact(self.slug, now=T0))
        self.assertEqual([r["start"] for r in self.rows()], [T0])
        rows, _ = ds.waits_rows(self.slug, ds._waits_read(self.slug)["sent_to"])
        self.assertEqual([r["start"] for r in rows], [T0])  # still to send


if __name__ == "__main__":
    unittest.main()
