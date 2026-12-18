#!/usr/bin/env python3
"""XLI-1139b (XLI-1132 F7, part b): when a helper stops, the plugin writes the end of its step row in dds.
Plan: ops/plans/xli-1139-plan.md v1 (sha256 47750069...), part 1139b only (SubagentStop: step_id `<CARD>/<step>/<tool_use_id>`
upserted with ended, head, result); card XLI-1139 PM rulings Q1-Q7 and the 1139a reset rulings: nothing happens unless the
folder is kept AND the process-steps flag is on, in that order; fail open; no brief text leaves the computer.
Expected answers (plan section behaviour (3), parent plan C): the helper's start is found by the sha256 of the subagent
transcript's first prompt; head = a 40-hex sha in the last message's first line; result = that first line when it is a
review verdict form ('opus review: PASS|FAIL at ...', 'plan review: PASS|FAIL at ...'), else "other"; a refused end row is
never a block, its reason reaches the parent at its next tool call; no dds-step line = nothing to end; datastash down =
the stop goes on.
Every test runs the real door: the jobs hook (jobs_hook) on a SubagentStop, after the start went through the tool hook
(cmd_agent_tool), in the keyed folder agent fixture of test_status, with a fake http only. Run:
python3 -m pytest -q test/test_xli1139b_helper_finish.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
import test_xli1139_helper_gate as hg  # noqa: E402
from test_status import ds  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
PASS = f"opus review: PASS at {SHA}"
PLAN_PASS = "plan review: PASS at Plan v1 (base 59b16403)"


class HelperFinish(hg.HelperGate):
    def transcript(self, prompt=hg.BRIEF, name="agent-a1.jsonl"):
        p = os.path.join(self.folder, name)
        with open(p, "w") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}}) + "\n")
        return p

    def stop(self, last=PASS, path=None, **extra):
        inp = {"hook_event_name": "SubagentStop", "session_id": hg.SID, "cwd": self.folder, "agent_id": "a1",
               "agent_type": "general-purpose", "agent_transcript_path": path or self.transcript(),
               "last_assistant_message": last}
        inp.update(extra)
        return ds.jobs_hook(inp)

    def ends(self):
        return [r for r in self.rows(hg.STEPS) if "ended" in r]

    def test_a_stop_writes_ended_head_and_result_on_the_same_step_row(self):
        self.spawn()
        self.stop(PASS + "\nmore words zq-last-55")
        ends = self.ends()
        self.assertEqual(len(ends), 1, "one end row for the step")
        e = ends[0]
        self.assertEqual((e["step_id"], e["head"], e["result"]), (f"XLI-1139/build/{hg.TID}", SHA, PASS))
        self.assertRegex(e["ended"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual({b["tab"]: b.get("key") for b in self.posts if "ended" in (b.get("rows") or [{}])[0]},
                         {hg.STEPS: "step_id"})
        self.assertTrue(all(b.get("workbook_id") == ts.WB for b in self.posts))

    def test_a_plan_review_verdict_is_kept_as_it_is(self):
        self.spawn()
        self.stop(PLAN_PASS)
        self.assertEqual(len(self.ends()), 1)
        self.assertEqual((self.ends()[0]["result"], self.ends()[0].get("head")), (PLAN_PASS, None))

    def test_other_words_give_other_and_no_text_leaves(self):
        self.spawn()
        self.stop("All done, thanks. zq-last-66\nopus review: PASS at " + SHA)
        self.assertEqual(len(self.ends()), 1)
        e = self.ends()[0]
        self.assertEqual(e["result"], "other")
        self.assertNotIn("head", e)
        for word in ("zq-last-66", "All done", "zq-brief-77", "Secret brief", "zq-desc-88"):
            self.assertNotIn(word, json.dumps([c[3] for c in self.calls]))

    def test_a_forty_hex_run_inside_a_longer_one_is_not_a_head(self):
        self.spawn()
        self.stop("opus review: PASS at " + SHA + "aa")
        self.assertEqual(len(self.ends()), 1)
        self.assertNotIn("head", self.ends()[0])

    def test_a_refused_end_row_is_never_a_block_and_its_reason_reaches_the_parent(self):
        self.spawn()
        self.refuse[hg.STEPS] = hg.RULE
        self.assertEqual(self.stop(), "", "the stop is never blocked")
        self.assertEqual(len(self.ends()), 1)
        self.assertEqual(ds.take_outcomes(hg.SID), ["datastash: " + hg.RULE])

    def test_a_refusal_that_is_not_a_rule_says_nothing(self):
        self.spawn()
        self.refuse[hg.STEPS] = "not_found: no such column"
        self.stop()
        self.assertEqual(ds.take_outcomes(hg.SID), [])

    def test_no_step_line_leaves_nothing_to_end(self):
        self.spawn(prompt="Look around the repo and report.")
        del self.posts[:]
        self.stop(path=self.transcript("Look around the repo and report."))
        self.assertEqual(self.rows(hg.STEPS), [], "no Card steps row (XLI-1161: the stop may add sizes to the helper's own row)")

    def test_a_stop_whose_brief_matches_no_start_writes_nothing(self):
        self.spawn()
        del self.posts[:]
        self.stop(path=self.transcript("A different brief.\ndds-step: XLI-1139 build\n"))
        self.assertEqual(self.posts, [])

    def test_a_missing_transcript_writes_nothing_and_never_fails(self):
        self.spawn()
        del self.posts[:]
        self.assertEqual(self.stop(path=os.path.join(self.folder, "gone.jsonl")), "")
        self.assertEqual(self.posts, [])

    def test_a_list_form_prompt_finds_its_start(self):
        self.spawn()
        self.stop(path=self.transcript([{"type": "text", "text": hg.BRIEF}]))
        self.assertEqual(len(self.ends()), 1)

    def test_a_second_stop_for_the_same_helper_writes_nothing_more(self):
        self.spawn()
        self.stop()
        self.stop()
        self.assertEqual(len(self.ends()), 1)

    def test_two_helpers_with_one_brief_each_end_their_own_row(self):
        self.spawn()
        self.spawn(tid="toolu_02other")
        self.stop()
        self.stop()
        self.assertEqual(sorted(r["step_id"] for r in self.ends()),
                         sorted([f"XLI-1139/build/{hg.TID}", "XLI-1139/build/toolu_02other"]))

    def test_datastash_down_never_fails_the_stop_and_a_later_stop_still_ends_it(self):
        self.spawn()
        self.down = True
        self.assertEqual(self.stop(), "")
        self.assertEqual(self.ends(), [])
        self.down = False
        self.stop()
        self.assertEqual(len(self.ends()), 1)

    def test_the_flag_off_writes_nothing(self):
        self.spawn()
        ds.dogfood_on = lambda name: False
        del self.posts[:]
        self.stop()
        self.assertEqual(self.posts, [])

    def test_a_refused_start_leaves_nothing_to_end(self):
        self.refuse[hg.STEPS] = hg.RULE
        self.spawn()
        self.refuse.clear()
        del self.posts[:]
        self.stop()
        self.assertEqual(self.posts, [])

    def test_the_note_kept_between_start_and_stop_holds_no_brief_text(self):
        self.spawn()
        notes = [n for n in os.listdir(ds.STATE) if n.startswith("helper-pend-")]
        self.assertEqual(len(notes), 1)
        text = open(os.path.join(ds.STATE, notes[0])).read()
        for word in ("zq-brief-77", "Secret brief", "zq-desc-88", "Build the thing"):
            self.assertNotIn(word, text + notes[0])


class HelperFinishKeptFirst(HelperFinish):
    """The kept-folder check before the flag (1139a reset R1), for the stop: from a folder or session the person kept
    out, the stop makes no flag ask and no call; a kept one asks the flag once, and off means nothing more."""

    def test_keeping_off_asks_and_calls_nothing(self):
        self.spawn()
        self.asked.clear()
        del self.calls[:]
        ds.write_private(ds.CONSENT_PATH, json.dumps({"keep": {}, "no": {}}))
        self.stop()
        self.assertEqual([a for a in self.asked if a == "process-steps"], [])
        self.assertEqual(self.calls, [])

    def test_a_private_folder_asks_and_calls_nothing(self):
        self.spawn()
        self.asked.clear()
        del self.calls[:]
        ds.is_private = lambda folder: True
        self.stop()
        self.assertEqual([a for a in self.asked if a == "process-steps"], [])
        self.assertEqual(self.calls, [])

    def test_the_main_session_asks_and_calls_nothing(self):
        self.spawn()
        self.asked.clear()
        del self.calls[:]
        proc = ds._claude_chain()[0]
        ds.write_private(ds._main_path(hg.SID), json.dumps({"sid": hg.SID, "pid": proc[0], "start": proc[1]}))
        self.addCleanup(os.unlink, ds._main_path(hg.SID))  # test code removing its own throwaway record
        self.stop()
        self.assertEqual([a for a in self.asked if a == "process-steps"], [])
        self.assertEqual(self.calls, [])

    def test_a_kept_folder_with_the_flag_off_asks_once_and_calls_nothing(self):
        self.spawn()
        self.asked.clear()
        del self.calls[:]
        ds.dogfood_on = lambda name: self.asked.append(name) or False
        self.stop()
        self.assertEqual([a for a in self.asked if a == "process-steps"], ["process-steps"])
        self.assertEqual(self.calls, [])


for _name in [n for n in dir(hg.HelperGate) if n.startswith("test_")]:
    setattr(HelperFinish, _name, None)  # the start's cases run once, in test_xli1139_helper_gate
for _name in [n for n in dir(HelperFinish) if n.startswith("test_") and n not in vars(HelperFinishKeptFirst)]:
    setattr(HelperFinishKeptFirst, _name, None)  # the stop's cases above run once, in HelperFinish


if __name__ == "__main__":
    unittest.main()
