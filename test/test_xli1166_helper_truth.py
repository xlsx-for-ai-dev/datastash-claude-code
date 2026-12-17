#!/usr/bin/env python3
"""XLI-1166 (plan: card XLI-1166 and its PM scope comment, 12-17): helper rows tell the truth.
A. A refused "Helper runs" write is told to the AI once per session (as a refused "Card steps" write is), never a block.
B. The verdict is found: a helper's final report is a SubagentHandback tool call, so at the stop the LAST handback message
   in the helper's own transcript is read first (else last_assistant_message); only its first line may be kept or sent.
C. A pause does not close the row for good: a later stop of the same helper updates ended, result and head on the same
   row; a stop without a verdict never overwrites a saved verdict; old local notes are swept by age.
Plus the two gaps of ops/plans/xli-1161-review-1.md (green guards on the XLI-1161 code): a refused step tab at the stop
keeps the sizes, and a failed Helper runs start leaves no partial row at the stop.
Real doors only (cmd_agent_tool, jobs_hook), fake http, invented text. Run: python3 -m pytest -q test/test_xli1166_helper_truth.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1139b_helper_finish as hf  # noqa: E402
from test_status import ds  # noqa: E402

SHA, SHA2 = hf.SHA, "fedcba9876543210fedcba9876543210fedcba98"
PASS, FAIL = hf.PASS, f"opus review: FAIL at {SHA2}"
CARD_CALL = ("Bash", {"command": "~/bin/linear-card get XLI-1166"}, "c" * 40)


def handback(msg, n=0):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": f"hb{n}", "name": "SubagentHandback", "input": {"message": msg}}]}}


class HelperTruth(hf.HelperFinish):
    def tx(self, *lines, prompt=hg.BRIEF, name="agent-a1.jsonl"):
        """A transcript: the prompt, then each given line (a dict is one JSON line, a str is written as it is)."""
        p = os.path.join(self.folder, name)
        with open(p, "w") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}) + "\n")
            for x in lines:
                f.write((json.dumps(x) if isinstance(x, dict) else x) + "\n")
        return p

    def with_handbacks(self, *msgs, last="Waiting for my job. zq-last-55", **kw):
        self.spawn()
        del self.posts[:]
        self.stop(last, path=self.tx(*[handback(m, n) for n, m in enumerate(msgs)], **kw))
        return self.ends()

    def sent(self):
        return json.dumps([c[3] for c in self.calls])

    def notes(self):
        return sorted(n for n in os.listdir(ds.STATE) if n.startswith("helper-pend-"))

    # A: a refused Helper runs write is told once
    def test_a_refused_helper_runs_write_is_told_once_and_never_blocks(self):
        for status in (403, 404):
            with self.subTest(status=status):
                self.tab_status = {hg.HELPERS: status}
                for f in os.listdir(ds.STATE):
                    if f.startswith("helper-") and "-told-" in f:
                        os.unlink(os.path.join(ds.STATE, f))
                first = self.spawn(tid=f"toolu_a{status}")
                self.assertIsNone(self.denied(first), "the helper starts")
                text = ((first or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""
                self.assertIn(hg.HELPERS, text, "the AI is told which tab refused")
                self.assertNotIn("zq-brief-77", text)
                second = self.spawn(tid=f"toolu_b{status}")
                self.assertIsNone(self.denied(second))
                self.assertFalse(((second or {}).get("hookSpecificOutput") or {}).get("additionalContext"), "once per session")

    def test_a_helper_runs_row_the_tab_refuses_is_told_once_too(self):
        self.refuse[hg.HELPERS] = "not_found: no such column"
        first = self.spawn()
        self.assertIsNone(self.denied(first))
        self.assertIn(hg.HELPERS, ((first or {}).get("hookSpecificOutput") or {}).get("additionalContext") or "")
        self.assertFalse(((self.spawn(tid="toolu_again") or {}).get("hookSpecificOutput") or {}).get("additionalContext"))

    def test_a_helper_runs_write_that_works_tells_nothing(self):
        self.assertFalse(((self.spawn() or {}).get("hookSpecificOutput") or {}).get("additionalContext"))

    # B: the verdict is found in the handback
    def test_a_handback_verdict_gives_result_and_head(self):
        e = self.with_handbacks(PASS + "\nbody words zq-body-99")[-1]
        self.assertEqual((e["result"], e.get("head")), (PASS, SHA))
        self.assertNotIn("zq-body-99", self.sent())

    def test_the_last_handback_wins(self):
        e = self.with_handbacks(PASS, FAIL)[-1]
        self.assertEqual((e["result"], e.get("head")), (FAIL, SHA2))

    def test_a_plan_review_handback_is_kept_as_it_is(self):
        e = self.with_handbacks(hf.PLAN_PASS)[-1]
        self.assertEqual((e["result"], e.get("head")), (hf.PLAN_PASS, None))

    def test_no_handback_falls_back_to_the_last_message(self):
        self.spawn()
        del self.posts[:]
        self.stop(PASS, path=self.tx({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "SubagentHandback is just a word here"}]}}))
        self.assertEqual((self.ends()[-1]["result"], self.ends()[-1].get("head")), (PASS, SHA))

    def test_a_handback_that_is_no_verdict_is_other_and_no_text_leaves(self):
        e = self.with_handbacks("All done zq-hand-11\n" + PASS, last=PASS)[-1]
        self.assertEqual(e["result"], "other")
        self.assertNotIn("head", e)
        self.assertNotIn("zq-hand-11", self.sent())

    def test_a_hostile_transcript_neither_raises_nor_leaks_past_the_first_line(self):
        junk = ["SubagentHandback not json at all {", json.dumps([1, 2]), json.dumps({"message": "x"}),
                json.dumps({"type": "assistant", "message": {"content": "SubagentHandback"}})]
        later = [handback(12345), handback(None), handback(["zq-leak-list"]), handback({"zq-leak": 1}),
                 {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "SubagentHandback", "input": [FAIL]}]}},
                 {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "SendMessage", "input": {"to": "SubagentHandback", "message": FAIL}}]}},
                 {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x",
                                                           "content": "SubagentHandback " + FAIL}]}}]
        self.spawn()
        del self.posts[:]
        p = self.tx(*junk, handback(PASS + "\n" + "zq-leak-" * 200000, 9), *later)
        with open(p, "ab") as f:
            f.write(b"\xff\xfe SubagentHandback \xc3\n")
        self.stop("waiting zq-last-56", path=p)
        self.assertEqual((self.ends()[-1]["result"], self.ends()[-1].get("head")), (PASS, SHA))
        self.assertNotIn("zq-leak", self.sent())
        self.assertLess(len(self.sent()), 20000)

    def test_a_huge_first_line_is_other_and_sends_no_text(self):
        e = self.with_handbacks("x" * 2000000 + "\n" + PASS)[-1]
        self.assertEqual(e["result"], "other")
        self.assertLess(len(self.sent()), 20000)

    # C: a pause does not close the row for good
    def test_a_pause_then_the_finish_updates_the_same_row(self):
        self.spawn()
        del self.posts[:]
        self.stop("I wait for my background job.", path=self.tx())
        self.assertEqual(self.ends()[-1]["result"], "other")
        self.stop("done", path=self.tx(handback(PASS)))
        self.assertEqual({e["step_id"] for e in self.ends()}, {f"XLI-1139/build/{hg.TID}"})
        last = self.ends()[-1]
        self.assertEqual((last["result"], last.get("head")), (PASS, SHA))
        self.assertRegex(last["ended"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_stop_without_a_verdict_never_overwrites_a_saved_verdict(self):
        self.spawn()
        del self.posts[:]
        self.stop("done", path=self.tx(handback(PASS)))
        self.stop("I wait again.", path=self.tx({"type": "system"}))
        self.stop("still waiting", path=self.tx())
        for e in self.ends():
            self.assertEqual((e.get("result", PASS), e.get("head", SHA)), (PASS, SHA))

    def test_the_later_stop_keeps_the_sizes_right(self):
        reads = [{"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "t0", "name": CARD_CALL[0], "input": CARD_CALL[1]}]}},
                 {"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t0", "content": CARD_CALL[2]}]}}]
        self.spawn()
        self.stop("waiting", path=self.tx(*reads))
        self.stop("done", path=self.tx(*reads, handback(PASS)))
        last = [r for r in self.rows(hg.HELPERS) if "rules_chars" in r][-1]
        self.assertEqual((last["helper"], last["rules_chars"], last["card_chars"]), (hg.TID, 0, 40))
        self.assertEqual(self.ends()[-1]["result"], PASS)

    def test_a_pause_of_one_helper_is_finished_on_its_own_row_not_on_a_later_same_brief_one(self):
        self.spawn()
        self.stop("waiting", path=self.tx(name="agent-pa.jsonl"))
        self.spawn(tid="toolu_02other")
        self.stop("done", path=self.tx(handback(PASS), name="agent-pa.jsonl"))
        mine = [e for e in self.ends() if e["step_id"] == f"XLI-1139/build/{hg.TID}"]
        self.assertEqual((mine[-1]["result"], mine[-1].get("head")), (PASS, SHA))
        self.assertEqual([e for e in self.ends() if e["step_id"].endswith("toolu_02other")], [])

    def test_a_stop_whose_every_note_belongs_to_another_transcript_writes_nothing_and_does_not_raise(self):
        self.spawn()
        self.stop(PASS, path=self.tx(name="agent-pa.jsonl"))
        del self.posts[:]
        ds.helper_finish({"hook_event_name": "SubagentStop", "session_id": hg.SID, "cwd": self.folder, "agent_id": "b",
                          "agent_transcript_path": self.tx(name="agent-pb.jsonl"), "last_assistant_message": "waiting"})
        self.assertEqual(self.posts, [])

    def test_notes_do_not_pile_up(self):
        self.spawn()
        for n in range(5):
            self.stop("waiting", path=self.tx())
        self.assertEqual(len(self.notes()), 1, "one note for the helper, however many stops")
        old = os.path.join(ds.STATE, "helper-pend-" + "0" * 32 + "-" + "1" * 16)
        ds.write_private(old, json.dumps({"step_id": "XLI-1/build/x", "helper": "x"}))
        t = time.time() - 30 * 86400
        os.utime(old, (t, t))
        self.stop("waiting", path=self.tx())
        self.assertFalse(os.path.exists(old), "a note nothing ever finished is swept by its age")
        self.assertEqual(len(self.notes()), 1)

    # XLI-1161 review gaps (green guards on the XLI-1161 code)
    def test_a_step_tab_that_refuses_at_the_stop_keeps_the_sizes(self):
        self.spawn()
        del self.posts[:]
        self.tab_status = {hg.STEPS: 404}
        self.stop("done", path=self.tx({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t0", "name": CARD_CALL[0], "input": CARD_CALL[1]}]}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t0", "content": CARD_CALL[2]}]}}))
        self.assertEqual([(r["rules_chars"], r["card_chars"]) for r in self.rows(hg.HELPERS) if "rules_chars" in r], [(0, 40)])

    def test_a_failed_helper_runs_start_leaves_no_partial_row_at_the_stop(self):
        self.tab_status = {hg.HELPERS: 500}
        out = self.spawn()
        self.assertFalse(((out or {}).get("hookSpecificOutput") or {}).get("additionalContext"), "only a refusal is told")
        self.tab_status = {}
        del self.posts[:]
        self.stop("done", path=self.tx())
        self.assertEqual([r for r in self.rows(hg.HELPERS)], [], "no sizes row for a helper whose start row was never written")


for _name in [n for n in dir(hf.HelperFinish) if n.startswith("test_")]:
    setattr(HelperTruth, _name, None)  # their own files run those


if __name__ == "__main__":
    unittest.main()
