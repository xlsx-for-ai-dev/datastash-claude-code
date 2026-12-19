#!/usr/bin/env python3
"""XLI-1172e (XLI-1172 cut 2b card B): the motion evaluator and the tool facts. Plan: ops/plans/xli-1172-cut2b-plan.md card B and
every ruling after it (EPM C1/C2; tool facts record the tool name, workbook id and tab NAME only, never input or row data).
Every rule comes from the "Motions" tab (path owner-ask, machine columns fact_tab, fact_match, link, when): nothing is coded by
motion id, step word or tool name. Each ask writes one "Motion checks" row per required motion {check_id, ask_id, motion_id,
order, proven yes/no/cant-tell, week}; a mode "flag" miss also writes a "Rule trips" row; "block" works only for a hardened motion
id (the shipped list is empty), otherwise it is a flag plus a cant-tell trip. A PostToolUse of a tool a Motions row names writes a
"Tool facts" row {fact_id, tool, workbook_id, tab, scope, at}. Motions are cached 10 minutes; a missing tab or column fails open.
Also the two lines review 4 of XLI-1172d flagged as untested.
Through the real doors (cmd_status_check, cmd_prompt, cmd_agent_tool, cmd_step_facts), fake http, no network.
Run: python3 -m pytest -q test/test_xli1172e_motions.py"""
import json
import os
import sys
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

ROWS = "/api/v1/agent/rows"
MOTIONS, CHECKS, FACTS, TRIPS, STEPS = "Motions", "Motion checks", "Tool facts", "Rule trips", "Card steps"
SID = "sess1172e"
ASK = "XLI-9 ship 1 or 2?\n1. a\n2. b"
SKILL_MATCH = {"or": [{"contains": ["tool", "Skill"]}, {"contains": ["tool", "skillstash"]}]}
RESEARCH = {"eq": ["step", "research"]}


def motion(mid, order, tab, match, link, when, mode="flag", path="owner-ask", required=True):
    return {"motion_id": mid, "path": path, "order": order, "required": required, "mode": mode,
            "fact_tab": tab, "fact_match": json.dumps(match) if match is not None else None, "link": link, "when": when}


class Motions(ts.Base):
    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.posts, self.jobs, self.gets, self.n, self.flags, self.refuse = [], [], [], 0, {"process-steps", "owner-words"}, set()
        self.tabs = {MOTIONS: []}
        ds.dogfood_on = lambda name: name in self.flags
        old_spawn = getattr(ds, "_step_spawn", None)
        self.addCleanup(lambda: setattr(ds, "_step_spawn", old_spawn))
        ds._step_spawn = lambda inp, job: self.jobs.append((dict(inp), job))
        os.environ.pop("DATASTASH_CARD", None)
        self.hard = frozenset()
        old_hard = getattr(ds, "hardened_ids", None)
        self.addCleanup(lambda: setattr(ds, "hardened_ids", old_hard))
        ds.hardened_ids = lambda: self.hard

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if method == "POST" and path == ROWS:
                if body.get("tab") in self.refuse:
                    raise ds.ApiError(404, {"error": "no_tab"})
                self.posts.append(json.loads(json.dumps(body)))
                return 200, "application/json", json.dumps({"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]})
            if method == "GET" and path.startswith(ROWS + "?"):
                tab = urllib.parse.parse_qs(path.split("?", 1)[1]).get("tab", [""])[0]
                self.gets.append(tab)
                if tab not in self.tabs:
                    raise ds.ApiError(404, {"error": "no_tab"})
                return 200, "application/json", json.dumps(
                    {"rows": [{"row_id": i + 1, "cells": c} for i, c in enumerate(self.tabs[tab])], "more": False})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def tearDown(self):
        os.environ.pop("DATASTASH_CARD", None)
        super().tearDown()

    def stop(self, text, **extra):
        self.hook(ds.cmd_status_check, {"hook_event_name": "Stop", "session_id": SID, "cwd": self.folder,
                                        "last_assistant_message": text, **extra})

    def prompt(self, text):
        self.hook(ds.cmd_prompt, {"hook_event_name": "UserPromptSubmit", "session_id": SID, "cwd": self.folder, "prompt": text})

    def tool(self, event, name, ti, **extra):
        self.n += 1
        return self.hook(ds.cmd_agent_tool, {"hook_event_name": event, "session_id": SID, "cwd": self.folder, "tool_name": name,
                                             "tool_use_id": f"toolu_e{self.n}", "tool_input": ti, **extra})

    def run_jobs(self):
        todo, self.jobs = self.jobs, []
        for inp, job in todo:
            self.hook(ds.cmd_step_facts, {**inp, "step_job": job})

    def rows(self, tab):
        return [r for b in self.posts if b.get("tab") == tab for r in b.get("rows") or []]

    def ask(self, text=ASK):
        self.stop(text)
        self.run_jobs()

    def age_cache(self):
        p = os.path.join(ds.STATE, "motions-cache.json")
        old = json.load(open(p))
        old["at"] = old["at"] - 700
        ds.write_private(p, json.dumps(old))

    def checks(self):
        return {r["motion_id"]: r for r in self.rows(CHECKS)}

    def test_e1_a_required_motion_with_no_fact_writes_proven_no_and_one_trip(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask")]
        self.tabs[STEPS] = []
        self.ask()
        row = self.checks()["ASK-2"]
        self.assertEqual((row["proven"], row["order"]), ("no", 2))
        self.assertEqual(set(row), {"check_id", "ask_id", "motion_id", "order", "proven", "week"})
        self.assertEqual(row["ask_id"], self.rows("Owner asks")[0]["ask_id"])
        self.assertRegex(row["week"], r"^\d{4}-W\d\d$")
        trips = self.rows(TRIPS)
        self.assertEqual([(t["rule_id"], t["outcome"]) for t in trips], [("ASK-2", "flag")])

    def test_e2_the_fact_row_makes_it_yes_with_no_trip(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask")]
        self.tabs[STEPS] = [{"step_id": "XLI-9/research/t1", "card": "XLI-9", "step": "research", "started": "2020-01-01T00:00:00Z"}]
        self.ask()
        self.assertEqual(self.checks()["ASK-2"]["proven"], "yes")
        self.assertEqual(self.rows(TRIPS), [])

    def test_e3_a_fact_of_another_card_does_not_prove_it(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask")]
        self.tabs[STEPS] = [{"step_id": "XLI-5/research/t1", "card": "XLI-5", "step": "research", "started": "2020-01-01T00:00:00Z"}]
        self.ask()
        self.assertEqual(self.checks()["ASK-2"]["proven"], "no")

    def test_e4_a_deleted_motion_row_is_not_checked_next_time_and_a_new_one_is(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask"),
                              motion("ASK-5", 5, "Owner asks", {"ne": ["ask_id", ""]}, "ask_id", "any", mode="count")]
        self.tabs[STEPS] = []
        self.ask()
        self.assertEqual(set(self.checks()), {"ASK-2", "ASK-5"})
        self.assertEqual(self.checks()["ASK-5"]["proven"], "yes")
        self.posts.clear()
        self.tabs[MOTIONS] = [motion("ASK-7", 7, STEPS, {"eq": ["step", "x"]}, "card", "before ask", mode="count")]
        self.age_cache()
        self.stop("XLI-9 and again, 1 or 2?\n1. a\n2. b")
        self.run_jobs()
        self.assertEqual(set(self.checks()), {"ASK-7"})

    def test_e5_motions_are_read_once_in_ten_minutes_and_once_per_fact_tab(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask"),
                              motion("ASK-3", 3, STEPS, {"eq": ["step", "build"]}, "card", "before ask")]
        self.tabs[STEPS] = []
        self.ask()
        self.ask("XLI-9 and the other, 1 or 2?\n1. a\n2. b")
        self.assertEqual(self.gets.count(MOTIONS), 1)
        self.assertEqual(self.gets.count(STEPS), 2, "one read of the fact tab per ask, not per motion")

    def test_e6_block_without_the_hardened_id_is_a_flag_plus_a_cant_tell_trip(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask", mode="block")]
        self.tabs[STEPS] = []
        self.ask()
        self.assertEqual(self.checks()["ASK-2"]["proven"], "no")
        self.assertEqual(sorted(t["outcome"] for t in self.rows(TRIPS)), ["cant-tell", "flag"])

    def test_e7_block_on_a_hardened_id_on_a_shown_ask_trips_as_would_block(self):
        self.hard = frozenset({"ASK-2"})
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask", mode="block")]
        self.tabs[STEPS] = []
        self.ask()
        self.assertEqual([t["outcome"] for t in self.rows(TRIPS)], ["would-block"], "the ask is already on his screen: nothing is stopped")

    def test_e8_count_mode_and_blank_machine_columns(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask", mode="count"),
                              motion("ASK-9", 9, None, None, None, None, mode="flag")]
        self.tabs[STEPS] = []
        self.ask()
        self.assertEqual((self.checks()["ASK-2"]["proven"], self.checks()["ASK-9"]["proven"]), ("no", "cant-tell"))
        self.assertEqual(self.rows(TRIPS), [], "count mode and a cant-tell write no trip")

    def test_e9_other_paths_and_optional_motions_are_not_checked(self):
        self.tabs[MOTIONS] = [motion("card-1", 1, STEPS, RESEARCH, "card", "any", path="card"),
                              motion("ASK-4", 4, STEPS, RESEARCH, "card", "any", required=False)]
        self.ask()
        self.assertEqual(self.rows(CHECKS), [])

    def test_e10_a_fact_tab_the_workbook_lacks_is_cant_tell(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, "No such tab", RESEARCH, "card", "before ask")]
        self.ask()
        self.assertEqual(self.checks()["ASK-2"]["proven"], "cant-tell")

    def test_e11_a_missing_checks_tab_or_motions_tab_fails_open_and_writes_nothing_else_new(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask")]
        self.tabs[STEPS] = []
        self.refuse = {CHECKS, TRIPS}
        self.ask()
        self.assertEqual(len(self.rows("Owner asks")), 1, "the ask row still goes")
        self.assertEqual(self.rows(CHECKS), [])
        self.refuse, self.posts = set(), []
        del self.tabs[MOTIONS]
        self.age_cache()
        self.ask("XLI-9 and more, 1 or 2?\n1. a\n2. b")
        self.assertEqual(self.rows(CHECKS), [])
        self.assertEqual(len(self.rows("Owner asks")), 1)

    def test_e12_flag_off_reads_and_writes_nothing(self):
        self.flags = set()
        self.tabs[MOTIONS] = [motion("ASK-3", 3, FACTS, SKILL_MATCH, "scope", "before ask")]
        self.ask()
        self.tool("PostToolUse", "Skill", {"skill": "x"})
        self.run_jobs()
        self.assertEqual((self.posts, self.gets), ([], []))

    def test_e13_a_skill_call_writes_a_tool_fact_with_no_input(self):
        self.tabs[MOTIONS] = [motion("ASK-3", 3, FACTS, SKILL_MATCH, "scope", "before ask")]
        self.tool("PostToolUse", "Skill", {"skill": "zq-secret-skill-args", "args": "zq-private-args"})
        self.run_jobs()
        (row,) = self.rows(FACTS)
        self.assertEqual(set(row), {"fact_id", "tool", "workbook_id", "tab", "scope", "at"})
        self.assertEqual((row["tool"], row["tab"]), ("Skill", ""))
        self.assertRegex(row["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotIn("zq-", json.dumps(self.posts))

    def test_e14_a_tool_no_motion_names_writes_nothing_and_starts_nothing_once_warm(self):
        self.tabs[MOTIONS] = [motion("ASK-3", 3, FACTS, SKILL_MATCH, "scope", "before ask")]
        self.tool("PostToolUse", "Skill", {})
        self.run_jobs()
        self.posts.clear()
        self.tool("PostToolUse", "Read", {"file_path": "/x"})
        self.assertEqual(self.jobs, [], "the cached Motions rule it out with no call")
        self.run_jobs()
        self.assertEqual(self.rows(FACTS), [])

    def test_e15_a_datastash_call_records_the_tool_workbook_and_tab_name_only(self):
        self.tabs[MOTIONS] = [motion("ASK-7", 7, FACTS, {"and": [{"eq": ["tab", "Marketing Playbook"]}, {"contains": ["tool", "upsert"]}]},
                                     "card", "after answer")]
        name = "mcp__plugin_datastash_datastash__ledger_rows_upsert"
        self.tool("PostToolUse", name, {"workbook_id": "wb-1", "tab": "Marketing Playbook", "rows": [{"lesson": "zq-row-data"}]})
        self.tool("PostToolUse", name, {"workbook_id": "wb-1", "tab": "Other tab", "rows": [{"lesson": "zq-row-data"}]})
        self.run_jobs()
        (row,) = self.rows(FACTS)
        self.assertEqual((row["tool"], row["workbook_id"], row["tab"]), (name, "wb-1", "Marketing Playbook"))
        self.assertNotIn("zq-row-data", json.dumps(self.posts))

    def test_e16_a_tool_fact_before_the_ask_proves_a_scope_linked_motion(self):
        self.tabs[MOTIONS] = [motion("ASK-3", 3, FACTS, SKILL_MATCH, "scope", "before ask")]
        self.tool("PostToolUse", "Skill", {})
        self.run_jobs()
        self.tabs[FACTS] = [dict(r, **{}) for r in self.rows(FACTS)]
        self.tabs[FACTS][0]["scope"] = "XLI-9"
        self.ask()
        self.assertEqual(self.checks()["ASK-3"]["proven"], "yes")

    def test_e17_a_step_word_only_motions_know_is_accepted_by_the_helper_gate(self):
        self.tabs[MOTIONS] = [motion("ASK-6", 6, STEPS, {"eq": ["step", "predict"]}, "card", "before ask")]
        brief = "ROLE: builder\ndds-step: XLI-9 predict\nbody\n"
        out = self.tool("PreToolUse", "Agent", {"description": "d", "prompt": brief, "subagent_type": "general-purpose", "model": "sonnet"})
        self.assertIsNone(((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"))
        out = self.tool("PreToolUse", "Agent", {"description": "d", "prompt": brief.replace("predict", "zzword"),
                                                "subagent_type": "general-purpose", "model": "sonnet"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    # --- the two lines review 4 of XLI-1172d flagged as untested
    def test_d_gate_check_runs_only_when_an_ask_is_open(self):
        seen = []
        real = ds.gate_refused
        self.addCleanup(setattr, ds, "gate_refused", real)
        ds.gate_refused = lambda prompt: seen.append(prompt) or False
        self.prompt("no ask open")
        self.assertEqual(seen, [])
        self.stop("XLI-9 go ahead?")
        self.run_jobs()
        self.prompt("yes")
        self.assertEqual(seen, ["yes"])

    def test_d_the_next_prompt_drops_a_leftover_tool_ask(self):
        ti = {"questions": [{"question": "Which?", "options": [{"label": "Alpha"}, {"label": "Beta"}]}]}
        self.tool("PreToolUse", "AskUserQuestion", ti)
        self.run_jobs()
        self.assertTrue(any(n.startswith("owner-ask-") for n in os.listdir(ds.STATE)))
        self.prompt("yes")
        self.run_jobs()
        self.assertFalse(any(n.startswith("owner-ask-") for n in os.listdir(ds.STATE)), "the leftover tool ask is dropped")
        self.assertEqual(self.rows("Owner decisions"), [], "and it is never a decision")

    # --- XLI-1172e fix round 1
    def test_f1_flag_off_makes_at_most_one_network_call_over_many_tool_calls(self):
        self.flags = set()
        seen = []
        ds.dogfood_on = lambda name: seen.append(name) or False
        self.tabs[MOTIONS] = [motion("ASK-3", 3, FACTS, SKILL_MATCH, "scope", "before ask")]
        for _ in range(6):
            self.tool("PostToolUse", "Read", {"file_path": "/x"})
        self.assertLessEqual(len(seen), 1, "a local off mark, checked before any network call")
        self.assertEqual((self.jobs, self.gets), ([], []))

    def test_f1b_a_slow_flag_check_obeys_the_two_second_cap(self):
        ds.MOTIONS_CAP = 0.2
        self.addCleanup(setattr, ds, "MOTIONS_CAP", 2.0)
        ds.dogfood_on = lambda name: time.sleep(1.5) or True
        t0 = time.time()
        self.tool("PostToolUse", "Read", {"file_path": "/x"})
        self.assertLess(time.time() - t0, 1.0)

    def _after_answer(self, tab=None, match=None, link="ask_id"):
        self.tabs[MOTIONS] = [motion("ASK-6", 6, tab or "Owner decisions", match or {"ne": ["outcome", ""]}, link, "after answer")]
        self.tabs[tab or "Owner decisions"] = []
        self.ask()
        self.ask_id = self.rows("Owner asks")[0]["ask_id"]

    def mine(self, motion_id="ASK-6"):
        return [r for r in self.rows(CHECKS) if r["motion_id"] == motion_id and r["ask_id"] == self.ask_id]

    def test_f2_an_after_answer_motion_is_cant_tell_at_the_ask(self):
        self._after_answer()
        self.assertEqual([r["proven"] for r in self.mine()], ["cant-tell"])

    def test_f2_an_outcome_row_written_after_the_answer_flips_the_check_to_yes(self):
        self._after_answer()
        self.tabs["Owner decisions"] = [{"ask_id": self.ask_id, "outcome": "shipped", "date": time.strftime("%Y-%m-%d", time.gmtime())}]
        self.prompt("yes")
        self.run_jobs()
        got = self.mine()
        self.assertEqual(got[-1]["proven"], "yes")
        self.assertEqual({r["check_id"] for r in got}, {f"{self.ask_id}:ASK-6"}, "the same row, updated by check_id")

    def test_f2_at_the_answer_a_missing_outcome_stays_cant_tell_then_the_next_ask_settles_it(self):
        self._after_answer()
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.mine()[-1]["proven"], "cant-tell", "not recorded yet is not no")
        self.tabs["Owner decisions"] = [{"ask_id": self.ask_id, "outcome": "shipped", "date": time.strftime("%Y-%m-%d", time.gmtime())}]
        self.ask("XLI-9 and one more, 1 or 2?\n1. a\n2. b")
        self.assertEqual(self.mine()[-1]["proven"], "yes")

    def test_f2_at_the_next_ask_no_linked_fact_row_at_all_is_no(self):
        self._after_answer()
        self.prompt("yes")
        self.run_jobs()
        self.ask("XLI-9 and one more, 1 or 2?\n1. a\n2. b")
        self.assertEqual(self.mine()[-1]["proven"], "no")

    def test_f2_an_after_answer_fact_must_be_at_or_after_the_ask(self):
        self._after_answer(STEPS, {"eq": ["step", "lesson"]}, "card")
        self.tabs[STEPS] = [{"step_id": "s1", "card": "XLI-9", "step": "lesson", "started": "2020-01-01T00:00:00Z"}]
        self.prompt("yes")
        self.run_jobs()
        self.ask("XLI-9 and one more, 1 or 2?\n1. a\n2. b")
        self.assertEqual(self.mine()[-1]["proven"], "no", "a fact from before the ask is no proof")

    def test_f2_an_after_answer_fact_written_after_the_ask_proves_it_at_the_answer(self):
        self._after_answer(STEPS, {"eq": ["step", "lesson"]}, "card")
        self.tabs[STEPS] = [{"step_id": "s2", "card": "XLI-9", "step": "lesson", "started": "2999-01-01T00:00:00Z"}]
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.mine()[-1]["proven"], "yes")

    def test_f4_a_before_ask_fact_written_after_the_ask_does_not_prove_it(self):
        self.tabs[MOTIONS] = [motion("ASK-2", 2, STEPS, RESEARCH, "card", "before ask")]
        self.tabs[STEPS] = [{"step_id": "XLI-9/research/t1", "card": "XLI-9", "step": "research", "started": "2999-01-01T00:00:00Z"}]
        self.ask()
        self.assertEqual(self.checks()["ASK-2"]["proven"], "no")

    # XLI-1172e-r1: after the answer the real fact tab row is read (the in-memory ask is used only at ask time), and a miss is
    # "no" only when the row's matched columns are filled; a blank or missing column is cant-tell. Shown for three fact tabs.
    def _live(self, tab, match, link="ask_id"):
        self._after_answer(tab, match, link)
        self.asked = self.rows("Owner asks")[0]

    def next_ask(self):
        self.prompt("yes")
        self.run_jobs()
        self.ask("XLI-9 and one more, 1 or 2?\n1. a\n2. b")
        return self.mine()[-1]["proven"]

    def test_g1_live_ask6_an_outcome_written_on_the_owner_asks_row_is_yes_at_the_answer(self):
        self._live("Owner asks", {"ne": ["outcome", ""]})
        self.tabs["Owner asks"] = [dict(self.asked, outcome="shipped")]
        self.prompt("yes")
        self.run_jobs()
        self.assertEqual(self.mine()[-1]["proven"], "yes")

    def test_g1_live_ask6_an_outcome_written_on_the_owner_asks_row_is_yes_at_the_next_ask(self):
        self._live("Owner asks", {"ne": ["outcome", ""]})
        self.tabs["Owner asks"] = [dict(self.asked, outcome="shipped")]
        self.assertEqual(self.next_ask(), "yes")

    def test_g2_live_ask6_a_blank_outcome_is_cant_tell_not_no(self):
        self._live("Owner asks", {"ne": ["outcome", ""]})
        self.tabs["Owner asks"] = [dict(self.asked, outcome="")]
        self.assertEqual(self.next_ask(), "cant-tell")

    def test_g2_live_ask6_a_missing_outcome_column_is_cant_tell_not_no(self):
        self._live("Owner asks", {"ne": ["outcome", ""]})
        self.tabs["Owner asks"] = [{k: v for k, v in self.asked.items() if k != "outcome"}]
        self.assertEqual(self.next_ask(), "cant-tell")

    def test_g3_live_ask6_shape_a_filled_value_that_fails_the_match_is_no(self):
        self._live("Owner asks", {"eq": ["outcome", "shipped"]})
        self.tabs["Owner asks"] = [dict(self.asked, outcome="dropped")]
        self.assertEqual(self.next_ask(), "no")

    def _decision(self, outcome):
        row = {"ask_id": self.ask_id, "date": time.strftime("%Y-%m-%d", time.gmtime())}
        return row if outcome is None else dict(row, outcome=outcome)

    def test_g4_second_tab_owner_decisions_blank_outcome_is_cant_tell(self):
        self._live("Owner decisions", {"eq": ["outcome", "shipped"]})
        self.tabs["Owner decisions"] = [self._decision("")]
        self.assertEqual(self.next_ask(), "cant-tell")

    def test_g4_second_tab_owner_decisions_missing_column_is_cant_tell(self):
        self._live("Owner decisions", {"eq": ["outcome", "shipped"]})
        self.tabs["Owner decisions"] = [self._decision(None)]
        self.assertEqual(self.next_ask(), "cant-tell")

    def test_g4_second_tab_owner_decisions_written_is_yes(self):
        self._live("Owner decisions", {"eq": ["outcome", "shipped"]})
        self.tabs["Owner decisions"] = [self._decision("shipped")]
        self.assertEqual(self.next_ask(), "yes")

    def test_g4_second_tab_owner_decisions_filled_non_matching_is_no(self):
        self._live("Owner decisions", {"eq": ["outcome", "shipped"]})
        self.tabs["Owner decisions"] = [self._decision("dropped")]
        self.assertEqual(self.next_ask(), "no")

    def test_g5_third_tab_card_steps_blank_step_column_is_cant_tell(self):
        self._live(STEPS, {"eq": ["step", "lesson"]}, "card")
        self.tabs[STEPS] = [{"step_id": "s3", "card": "XLI-9", "step": "", "started": "2999-01-01T00:00:00Z"}]
        self.assertEqual(self.next_ask(), "cant-tell")

    def test_g5_third_tab_card_steps_filled_other_step_is_no(self):
        self._live(STEPS, {"eq": ["step", "lesson"]}, "card")
        self.tabs[STEPS] = [{"step_id": "s3", "card": "XLI-9", "step": "research", "started": "2999-01-01T00:00:00Z"}]
        self.assertEqual(self.next_ask(), "no")


if __name__ == "__main__":
    unittest.main()
