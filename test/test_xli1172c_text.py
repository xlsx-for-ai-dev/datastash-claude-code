#!/usr/bin/env python3
"""XLI-1172c (XLI-1172 cut 2 card C): the text checks. Plan: ops/plans/xli-1172-cut2-plan.md, card C (EPM C1 and C2, the cut 2b
drafts-file ruling). The checks are DATA in scripts/process-rules.json; these tests point ds.PROCESS_RULES_PATH at a copy of the
shipped file with a chosen hardened list. Text is matched on the computer: a trip row holds rule id, card, place, time and the
verdict, never text. Reports are flag only. Through the real doors (cmd_agent_tool, report_check), fake http, no network.
Run: python3 -m pytest -q test/test_xli1172c_text.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

SHIPPED = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "process-rules.json")
ROWS, TRIPS, FACTS = "/api/v1/agent/rows", "Rule trips", "Card text facts"
SID = "sess1172c"
INBOX = "mcp__plugin_datastash_datastash__ledger_inbox_send"
READ = "Read the live One dev process tab in full for your role and the live AI to dev tab in full."


class Text(ts.Base):
    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.posts, self.on, self.jobs, self.n = [], True, [], 0
        ds.dogfood_on = lambda name: self.on and name == "process-steps"
        had = hasattr(ds, "PROCESS_RULES_PATH")
        old = getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        self.rules = os.path.join(self.folder, "rules-fixture.json")
        ds.PROCESS_RULES_PATH = self.rules
        self.hard([])
        old_spawn = getattr(ds, "_step_spawn", None)
        self.addCleanup(lambda: setattr(ds, "_step_spawn", old_spawn))
        ds._step_spawn = lambda inp, job: self.jobs.append(job)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if method == "POST" and path == ROWS:
                self.posts.append(json.loads(json.dumps(body)))
                return 200, "application/json", json.dumps({"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def hard(self, ids):
        with open(SHIPPED) as f:
            data = json.load(f)
        data["hardened"] = ids
        with open(self.rules, "w") as f:
            f.write(json.dumps(data))

    def call(self, tool, ti, **extra):
        self.n += 1
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": tool,
               "tool_use_id": f"toolu_c{self.n}", "tool_input": ti, **extra}
        out = self.hook(ds.cmd_agent_tool, inp)
        hs = (out or {}).get("hookSpecificOutput") or {}
        return hs.get("permissionDecision"), hs.get("permissionDecisionReason") or "", hs.get("additionalContext") or ""

    def bash(self, cmd):
        return self.call("Bash", {"command": cmd})

    def rows(self, tab):
        return [r for b in self.posts if b.get("tab") == tab for r in b.get("rows") or []]

    def trips(self):
        return sorted((r["rule_id"], r["on"], r["outcome"]) for r in self.rows(TRIPS))

    def test_c1_a_timing_word_in_a_card_comment_writes_a_flag_trip_and_runs(self):
        self.assertEqual(self.bash('linear-card comment XLI-1 "ship tomorrow"')[0], None)
        self.assertEqual(self.trips(), [("EPM-1", "card-comment", "flag")])
        self.assertEqual(self.rows(TRIPS)[0]["card"], "XLI-1")

    def test_c2_a_hardened_rule_denies_and_says_why(self):
        self.hard(["EPM-1"])
        deny, why, _ = self.bash('linear-card comment XLI-1 "ship tomorrow"')
        self.assertEqual(deny, "deny")
        self.assertIn("EPM-1", why)
        self.assertEqual(self.trips(), [("EPM-1", "card-comment", "block")])

    def test_c3_a_description_file_is_read_here_and_checked(self):
        p = os.path.join(self.folder, "desc.md")
        with open(p, "w") as f:
            f.write("Plan\nDone tonight.\n")
        self.bash(f'linear-card update XLI-2 --description-file {p}')
        self.assertIn("EPM-1", [t[0] for t in self.trips()])

    def test_c4_a_clean_comment_and_the_c1_word_list_trip_nothing(self):
        for text in ("fixed today", "ship on Monday", "by Friday 12-19", "this is done", "wait until the review"):
            self.bash(f'linear-card comment XLI-1 "{text}"')
        self.assertEqual(self.trips(), [])
        for text in ("by Friday", "before your review", "EOD", "next week"):
            self.bash(f'linear-card comment XLI-1 "{text}"')
        self.assertEqual(len(self.trips()), 4)

    def test_c5_an_abbreviation_in_an_inbox_body_trips_epm6(self):
        self.call(INBOX, {"to": "EPM", "subject": "status", "body": "XLI-9 is WIP"})
        self.assertEqual(self.trips(), [("EPM-6", "inbox", "flag")])

    def test_c6_a_new_feedback_memory_note_trips_epm2_an_old_one_or_a_quoted_one_does_not(self):
        mem = os.path.join(self.folder, "memory")
        os.makedirs(mem)
        new, old = os.path.join(mem, "new-note.md"), os.path.join(mem, "old-note.md")
        with open(old, "w") as f:
            f.write("x")
        body = "---\nname: n\ntype: feedback\n---\nAlways do the thing.\n"
        self.call("Write", {"file_path": old, "content": body})
        self.call("Write", {"file_path": new, "content": body + 'The owner said "do it this way always" on 12-19.\n'})
        self.assertEqual(self.trips(), [])
        self.call("Write", {"file_path": new, "content": body})
        self.assertEqual(self.trips(), [("EPM-2", "memory", "flag")])
        self.hard(["EPM-2"])
        self.assertEqual(self.call("Write", {"file_path": new, "content": body})[0], None, "EPM-2 is never_block")

    def test_c7_the_trip_post_carries_no_text(self):
        self.bash('linear-card comment XLI-1 "zq-secret tomorrow"')
        row = self.rows(TRIPS)[0]
        self.assertEqual(set(row), {"trip", "rule_id", "card", "on", "at", "outcome"})
        self.assertNotIn("zq-secret", json.dumps(self.posts))

    def test_c8_a_brief_without_the_ms1_lines_trips_and_with_them_does_not(self):
        brief = "ROLE: builder\ndds-step: XLI-77 build\nDo the thing.\n"
        ti = {"description": "x", "prompt": brief, "subagent_type": "general-purpose", "model": "sonnet"}
        self.call("Agent", ti)
        self.assertIn(("MS-1", "helper", "flag"), self.trips())
        n = len(self.trips())
        self.call("Agent", dict(ti, prompt=brief + READ))
        self.assertEqual(len(self.trips()), n)

    def test_c9_flag_off_makes_no_call_and_a_bad_file_runs(self):
        self.on = False
        self.assertEqual(self.bash('linear-card comment XLI-1 "ship tomorrow"'), (None, "", ""))
        self.assertEqual(self.posts, [])
        self.on = True
        with open(self.rules, "w") as f:
            f.write("{")
        self.assertEqual(self.bash('linear-card comment XLI-1 "ship tomorrow"')[0], None)
        self.assertEqual(self.posts, [])

    def test_c10_the_plan_section_count_is_written_as_a_fact(self):
        self.bash('linear-card update XLI-5 --description "(a) one\n(b) two\n(c) three\ntext"')
        self.assertEqual([(r["card"], r["plan_sections"]) for r in self.rows(FACTS)], [("XLI-5", 3)])
        self.assertNotIn("three", json.dumps(self.rows(FACTS)))

    def stop(self, text, event="Stop"):
        ds.report_check({"hook_event_name": event, "session_id": SID, "cwd": self.folder, "last_assistant_message": text})

    def test_c11_a_report_is_flag_only_and_its_trip_goes_to_the_background_run(self):
        self.hard(["EPM-6"])
        self.stop("XLI-9: WIP")
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.jobs[0]["kind"], "trips")
        self.assertEqual([(r["rule_id"], r["on"], r["outcome"]) for r in self.jobs[0]["rows"]], [("EPM-6", "report", "flag")])
        self.assertNotIn("WIP", json.dumps(self.jobs))
        self.stop("all clear", "SubagentStop")
        self.assertEqual(len(self.jobs), 1)

    def test_c12_a_fenced_block_with_no_drafts_write_trips_and_with_one_does_not(self):
        block = "Here:\n```\nHi A\n```\n"
        self.stop(block)
        self.assertEqual([r["rule_id"] for j in self.jobs for r in j["rows"]], ["DRAFT-1"])
        self.call("Write", {"file_path": "/home/x/drafts/d1.txt", "content": "Hi A"})
        self.stop(block)
        self.assertEqual(len(self.jobs), 1, "marked turn: no trip")
        self.stop(block)
        self.assertEqual(len(self.jobs), 2, "the mark ends with the turn")

    def test_c13_a_feature_header_next_to_text_trips_ms2(self):
        self.call(INBOX, {"to": "EPM", "subject": "s", "body": "**Feature A**\nline one\n"})
        self.assertIn(("MS-2", "inbox", "flag"), self.trips())
        n = len(self.trips())
        self.call(INBOX, {"to": "EPM", "subject": "s", "body": "intro\n\n**Feature A**\n\nline one\n"})
        self.assertEqual(len(self.trips()), n)

    def both_stop_entries(self, text):
        inp = {"hook_event_name": "Stop", "session_id": SID, "cwd": self.folder, "last_assistant_message": text}
        self.hook(ds.cmd_status_check, dict(inp))
        ds.jobs_hook(dict(inp))

    def test_c15_one_stop_through_both_hook_entries_checks_the_report_once(self):
        self.call("Write", {"file_path": "/home/x/drafts/d2.txt", "content": "Hi A"})
        self.both_stop_entries("Here:\n```\nHi A\n```\n")
        self.assertEqual([r["rule_id"] for j in self.jobs for r in j["rows"]], [], "drafts saved: no DRAFT-1")
        self.both_stop_entries("XLI-9: WIP")
        self.assertEqual([r["rule_id"] for j in self.jobs for r in j["rows"]], ["EPM-6"], "one report post")

    def test_c16_epm2_stays_flag_only_even_when_hardened(self):
        mem = os.path.join(self.folder, "memory")
        os.makedirs(mem)
        new = os.path.join(mem, "n2.md")
        self.hard(["EPM-2"])
        out = self.call("Write", {"file_path": new, "content": "---\nname: n\ntype: feedback\n---\nAlways do the thing.\n"})
        self.assertEqual(out[0], None)
        self.assertEqual(self.trips(), [("EPM-2", "memory", "flag")])

    def test_c17_a_card_connector_tool_name_matches_in_any_case(self):
        self.call("mcp__claude_ai_Linear__create_comment", {"body": "ship tomorrow"})
        self.assertEqual(self.trips(), [("EPM-1", "card-comment", "flag")])

    def test_c14_the_shipped_file_ships_the_hardened_list_empty_and_every_check_a_known_kind(self):
        with open(SHIPPED) as f:
            data = json.load(f)
        self.assertEqual(data["hardened"], [])
        ids = {c["id"] for c in data["text_checks"]}
        self.assertTrue({"EPM-1", "EPM-2", "EPM-6", "MS-1", "MS-2"} <= ids)
        self.assertTrue(all(c["kind"] in ("text", "need", "spacer", "fence") for c in data["text_checks"]))


if __name__ == "__main__":
    unittest.main()
