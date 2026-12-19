#!/usr/bin/env python3
"""XLI-1139a (XLI-1132 F7, part a): the plugin records each helper's start in dds and refuses a start its step breaks.
Plan: ops/plans/xli-1139-plan.md v1 (sha256 47750069...), part 1139a only; card XLI-1139 PM rulings Q1-Q7 (Q3: behind
dogfood_on("process-steps"); Q5: gate only on a dds-step line; Q7: the agent's own workbook).
Expected answers (parent plan section C, EPM 72773): a refused start row = no helper; no dds-step line = recorded, never
gated; datastash unreachable or any other error = the helper starts (fail open).
Every test runs the real door: the tool hook (cmd_agent_tool) on a PreToolUse of an Agent call, in the keyed folder
agent fixture of test_status (keeping on), with a fake http only. The rows go to POST /api/v1/agent/rows (rows form,
ledger_rows_upsert's row_results). No network.
Run: python3 -m pytest -q test/test_xli1139_helper_gate.py"""
import hashlib
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

ROWS = "/api/v1/agent/rows"
HELPERS = "Helper runs"
STEPS = "Card steps"
STEP_WORDS = ("check-first", "plan", "plan-review", "trial", "tests", "build", "review", "prove", "research", "chore")
SID = "sess1139"
TID = "toolu_01ABCDEFxli1139"
BRIEF = "Build the thing for the card.\ndds-step: XLI-1139 build\nSecret brief words zq-brief-77.\n"
DESC = "Build XLI-1139 zq-desc-88"
RULE = "rule_broken: rule build needs a PASS: the plan step has no PASS row. Nothing of this row was saved."


class HelperGate(ts.Base):
    def setUp(self):
        super().setUp()
        self.saved["dogfood_on"] = ds.dogfood_on
        self.saved["is_private"] = ds.is_private
        self.asked, self.posts, self.refuse, self.down, self.tab_status = [], [], {}, False, {}
        ds.dogfood_on = lambda name: self.asked.append(name) or name == "process-steps"
        had = hasattr(ds, "PROCESS_RULES_PATH")  # XLI-1172c: the shipped text checks are not under test here
        self.saved["PROCESS_RULES_PATH"] = ds.PROCESS_RULES_PATH if had else None
        self.no_checks = os.path.join(self.folder, "no-checks.json")
        with open(self.no_checks, "w") as f:
            f.write('{"hardened": [], "text_checks": []}')
        ds.PROCESS_RULES_PATH = self.no_checks

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            self.calls.append((method, path, key, body))
            if self.down:
                raise urllib.error.URLError("down")
            if method == "POST" and path == ROWS:
                self.posts.append(json.loads(json.dumps(body)))
                st = self.tab_status.get(body.get("tab"))
                if st:
                    raise ds.ApiError(st, {"error": "not_found" if st == 404 else "forbidden"})
                why = self.refuse.get(body.get("tab"))
                res = [{"index": i, "outcome": "refused" if why else "inserted", "key": "k", **({"reason": why} if why else {})}
                       for i, _ in enumerate(body.get("rows") or [])]
                return 200, "application/json", json.dumps({"row_results": res, "row_ids": [1]})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http

    def spawn(self, prompt=BRIEF, desc=DESC, tid=TID, **extra):
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": "Agent",
               "tool_use_id": tid, "tool_input": {"description": desc, "prompt": prompt, "subagent_type": "general-purpose",
                                                  "model": "sonnet"}}
        inp.update(extra)
        return self.hook(ds.cmd_agent_tool, inp)

    def rows(self, tab):
        return [r for b in self.posts if b.get("tab") == tab for r in (b.get("rows") or [b.get("row")])]

    @staticmethod
    def denied(out):
        hs = (out or {}).get("hookSpecificOutput") or {}
        return hs.get("permissionDecision")

    def test_start_rows_written_before_the_spawn(self):
        out = self.spawn()
        self.assertEqual(len(self.rows(HELPERS)), 1, "one Helper runs row per spawn")
        self.assertIsNone(self.denied(out))
        h = self.rows(HELPERS)[0]
        self.assertEqual((h["helper"], h["card"], h["step"], h["role"], h["model"], h["gate"]),
                         (TID, "XLI-1139", "build", "general-purpose", "sonnet", "started"))
        self.assertEqual(h["brief_sha256"], hashlib.sha256(BRIEF.encode()).hexdigest())
        self.assertRegex(h["started"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        s = self.rows(STEPS)
        self.assertEqual(len(s), 1, "the dds-step line upserts its step row")
        self.assertEqual({k: v for k, v in s[0].items() if k != "started"},
                         {"step_id": f"XLI-1139/build/{TID}", "card": "XLI-1139", "step": "build", "note": f"helper {TID}"})
        tabs = [b["tab"] for b in self.posts]
        self.assertLess(tabs.index(STEPS), tabs.index(HELPERS), "the step row goes first (its answer gates)")
        self.assertEqual({b["tab"]: b.get("key") for b in self.posts}, {STEPS: "step_id", HELPERS: "helper"})
        self.assertTrue(all(b.get("workbook_id") == ts.WB for b in self.posts))
        self.assertIn("process-steps", self.asked)

    def test_a_refused_step_row_refuses_the_spawn(self):
        self.refuse[STEPS] = RULE
        out = self.spawn()
        self.assertEqual(self.denied(out), "deny")
        self.assertIn(RULE, out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["refused"])

    def test_a_refusal_that_is_not_a_rule_lets_it_go(self):
        self.refuse[STEPS] = "not_found: no such column"
        self.assertIsNone(self.denied(self.spawn()))
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["started"])

    def test_no_step_line_records_the_run_and_never_gates(self):
        self.refuse[STEPS] = RULE
        out = self.spawn(prompt="Look around the repo and report.")
        self.assertIsNone(self.denied(out))
        self.assertEqual(len(self.rows(HELPERS)), 1)
        h = self.rows(HELPERS)[0]
        self.assertEqual((h["card"], h["step"], h["gate"]), ("XLI-1139", "", "started"))  # the card from the description
        self.assertEqual(self.rows(STEPS), [])

    def test_datastash_down_lets_the_helper_start(self):
        self.down = True
        self.assertIsNone(self.denied(self.spawn()))

    def test_unknown_step_word_is_refused_with_the_list(self):
        out = self.spawn(prompt="Do it.\ndds-step: XLI-1139 deploy\n")
        self.assertEqual(self.denied(out), "deny")
        why = out["hookSpecificOutput"]["permissionDecisionReason"]
        for w in STEP_WORDS:
            self.assertIn(w, why)
        self.assertEqual(self.rows(STEPS), [])
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["refused"])

    def test_the_line_wins_over_the_description_and_the_first_line_wins(self):
        out = self.spawn(prompt="dds-step: XLI-77 tests\ndds-step: XLI-88 build\n", desc="Build XLI-1139")
        self.assertIsNone(self.denied(out))
        self.assertEqual([r["step_id"] for r in self.rows(STEPS)], [f"XLI-77/tests/{TID}"])
        self.assertEqual([r["card"] for r in self.rows(HELPERS)], ["XLI-77"])

    def test_off_private_main_and_keeping_off_write_nothing(self):
        cases = []
        sub = os.path.join(self.folder, "left-off")
        os.makedirs(sub, exist_ok=True)
        c = json.loads(open(ds.CONSENT_PATH).read())
        ds.write_private(ds.CONSENT_PATH, json.dumps(dict(c, off={sub: {"name": "left-off"}})))
        cases.append(("off", self.spawn(cwd=sub)))  # the session works in a folder the person left off
        ds.write_private(ds.CONSENT_PATH, json.dumps({"keep": {}, "no": {}}))  # keeping off
        cases.append(("keeping off", self.spawn()))
        ds.record_consent([self.folder], [])
        ds.record_keep_all(True, "typed")
        ds.is_private = lambda folder: True
        cases.append(("private", self.spawn()))
        ds.is_private = self.saved["is_private"]
        proc = ds._claude_chain()[0]
        ds.write_private(ds._main_path(SID), json.dumps({"sid": SID, "pid": proc[0], "start": proc[1]}))
        self.assertTrue(ds.is_main_session(ds.this_session({"session_id": SID})), "the fixture's main session")
        self.saved["agent_for"] = real = ds.agent_for
        ds.agent_for = lambda here, me=None: real(here)  # a lookup that still names the folder's agent in main
        cases.append(("main", self.spawn()))
        ds.agent_for = real
        for name, out in cases:
            self.assertIsNone(self.denied(out), name)
        self.assertEqual(self.posts, [], "nothing is written from an off, keeping-off, private or main folder")
        os.unlink(ds._main_path(SID))  # test code removing its own throwaway record
        self.spawn()
        self.assertEqual(len(self.rows(HELPERS)), 1, "the same folder, kept again, records")

    def test_dogfood_off_writes_nothing(self):
        ds.dogfood_on = lambda name: False
        self.refuse[STEPS] = RULE
        self.assertIsNone(self.denied(self.spawn()))
        self.assertEqual(self.posts, [])

    def test_brief_and_description_text_never_leave(self):
        self.spawn()
        self.spawn(prompt="No step here zq-brief-99.", tid="toolu_02other")
        sent = json.dumps([c[3] for c in self.calls])
        self.assertEqual(len(self.rows(HELPERS)), 2)
        for word in ("zq-brief-77", "zq-brief-99", "zq-desc-88", "Secret brief"):
            self.assertNotIn(word, sent)

    def test_a_resent_pretooluse_keeps_one_row(self):
        self.spawn()
        self.spawn()
        self.assertEqual(len(self.rows(HELPERS)), 2)
        self.assertEqual({r["helper"] for r in self.rows(HELPERS)}, {TID})
        self.assertEqual({r["step_id"] for r in self.rows(STEPS)}, {f"XLI-1139/build/{TID}"})
        self.assertEqual({b.get("key") for b in self.posts}, {"step_id", "helper"})

    def test_a_subagents_own_spawn_is_gated_the_same(self):
        self.refuse[STEPS] = RULE
        out = self.spawn(agent_id="a1b2c3d4", agent_type="general-purpose")
        self.assertEqual(self.denied(out), "deny")

    def test_a_step_tab_this_agent_cannot_write_fails_open_with_one_ai_line(self):
        self.tab_status[STEPS] = 404
        first = self.spawn()
        self.assertIsNone(self.denied(first))
        self.assertTrue(((first or {}).get("hookSpecificOutput") or {}).get("additionalContext"), "the AI is told once")
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["started"])
        second = self.spawn(tid="toolu_03again")
        self.assertIsNone(self.denied(second))
        self.assertFalse(((second or {}).get("hookSpecificOutput") or {}).get("additionalContext"), "once per session")


class HelperGateKeptFirst(HelperGate):
    """XLI-1139a reset (R1): the kept-folder check comes before the flag. A folder or session the person kept out (off,
    keeping off, private, main folder, main session, main mark) makes no flag ask, no call and no row; a kept one asks
    the flag first (off: nothing more), on: one Helper runs row. Same fixture as above; the inherited cases run once there."""

    def run_spawn(self, **extra):
        """helper_gate alone (the hook's other parts make their own calls): (its flag asks, its http calls), its answer."""
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": "Agent",
               "tool_use_id": TID, "tool_input": {"description": DESC, "prompt": BRIEF, "subagent_type": "general-purpose",
                                                  "model": "sonnet"}}
        inp.update(extra)
        self.asked.clear()
        del self.calls[:]
        out = ds.helper_gate(inp)
        return ([a for a in self.asked if a == "process-steps"], [(m, p) for m, p, *_ in self.calls]), out

    def assertSilent(self, why):
        got, out = self.run_spawn()
        self.assertEqual(got, ([], []), why)
        self.assertIsNone(out, why)
        self.assertEqual(self.posts, [], why)

    def test_an_off_folder_asks_nothing(self):
        sub = os.path.join(self.folder, "left-off")
        os.makedirs(sub, exist_ok=True)
        c = json.loads(open(ds.CONSENT_PATH).read())
        ds.write_private(ds.CONSENT_PATH, json.dumps(dict(c, off={sub: {"name": "left-off"}})))
        got, out = self.run_spawn(cwd=sub)
        self.assertEqual(got, ([], []))
        self.assertIsNone(out)
        self.assertEqual(self.posts, [])

    def test_keeping_off_asks_nothing(self):
        ds.write_private(ds.CONSENT_PATH, json.dumps({"keep": {}, "no": {}}))
        self.assertSilent("keeping off")

    def test_a_private_folder_asks_nothing(self):
        ds.is_private = lambda folder: True
        self.assertSilent("private")

    def test_the_main_folder_asks_nothing(self):
        path = ds.MAIN_CONF
        ds.write_private(path, json.dumps({"dir": self.folder}))
        self.addCleanup(os.unlink, path)  # test code removing its own throwaway record
        self.assertSilent("main folder")

    def test_the_main_session_asks_nothing(self):
        proc = ds._claude_chain()[0]
        ds.write_private(ds._main_path(SID), json.dumps({"sid": SID, "pid": proc[0], "start": proc[1]}))
        self.assertTrue(ds.is_main_session(ds.this_session({"session_id": SID})), "the fixture's main session")
        self.assertSilent("main session")

    def test_a_main_marked_session_asks_nothing_and_writes_no_row(self):
        ds.write_private(ds._main_mark_path(SID), "{}")
        self.assertTrue(ds.main_marked(SID))
        self.assertFalse(ds.is_main_session(ds.this_session({"session_id": SID})), "marked only, no session record")
        self.assertSilent("main mark")

    def test_a_kept_folder_with_the_flag_off_asks_once_and_does_no_more(self):
        ds.dogfood_on = lambda name: self.asked.append(name) or False
        got, out = self.run_spawn()
        self.assertEqual(got, (["process-steps"], []))
        self.assertIsNone(out)

    def test_a_kept_folder_with_the_flag_on_records_one_helper_row(self):
        got, out = self.run_spawn()
        self.assertEqual(got[0], ["process-steps"])
        self.assertEqual(len(self.rows(HELPERS)), 1)
        self.assertIsNone(out)


for _name in [n for n in dir(HelperGate) if n.startswith("test_")]:
    setattr(HelperGateKeptFirst, _name, None)  # the inherited cases run once, in HelperGate


class HelperGateFolderAgent(HelperGate):
    """XLI-1139a code review N1: the folder agent on the computer's sign-in (the likely prod path: no agent key, the
    call names its folder), through the hook, folder kept, flag on, a helper description that names no card. One Helper
    runs row goes to the folder agent's workbook; a refused step is denied with the rule's words."""

    def setUp(self):
        super().setUp()
        from computer_fixture import on_computer  # here: computer_fixture imports test_status
        self.agent = on_computer(self, name="web-app", wb=ts.WB, drop_keyed="web-app")
        self.addCleanup(setattr, ds, "computer_workbook", ds.computer_workbook)
        ds.computer_workbook = lambda call, timeout=30: ts.WB  # the held lookup passes its bound

    def test_a_folder_agents_helper_start_writes_its_helper_runs_row(self):
        out = self.spawn(prompt="Look around the repo and report.", desc="Look around the repo")
        self.assertIsNone(self.denied(out))
        self.assertEqual(self.agent["slug"], ds.computer_agent(self.folder)["slug"])
        self.assertIsNone(ds.agent_for(self.folder), "no keyed agent here: the folder agent is on the computer's sign-in")
        rows = self.rows(HELPERS)
        self.assertEqual(len(rows), 1, "one Helper runs row for a start whose description names no card")
        self.assertEqual((rows[0]["helper"], rows[0]["card"], rows[0]["step"], rows[0]["gate"]), (TID, "", "", "started"))
        post = [c for c in self.calls if c[0] == "POST" and c[1] == ROWS]
        self.assertEqual(len(post), 1)
        self.assertIsInstance(post[0][2], ds.ComputerCall, "the folder agent's call rides the computer's sign-in")
        self.assertEqual(post[0][3]["workbook_id"], ts.WB)
        self.assertEqual(self.rows(STEPS), [])

    def test_a_folder_agents_refused_step_is_denied_with_the_rules_words(self):
        self.refuse[STEPS] = RULE
        out = self.spawn(prompt="Do it.\ndds-step: XLI-1139 build\n", desc="Do the work")
        self.assertEqual(self.denied(out), "deny")
        self.assertIn(RULE, out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertEqual([r["step_id"] for r in self.rows(STEPS)], [f"XLI-1139/build/{TID}"])
        self.assertEqual([r["gate"] for r in self.rows(HELPERS)], ["refused"])
        self.assertTrue(all(b.get("workbook_id") == ts.WB for b in self.posts))


for _name in [n for n in dir(HelperGate) if n.startswith("test_") and n not in vars(HelperGateFolderAgent)]:
    setattr(HelperGateFolderAgent, _name, None)  # the keyed cases run once, in HelperGate


if __name__ == "__main__":
    unittest.main()
