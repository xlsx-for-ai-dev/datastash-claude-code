#!/usr/bin/env python3
"""XLI-1161 prototype (planner): each Helper runs row says the helper's role, from the prompt's ROLE line, at its start, and
how many characters of process rows and card it read, at its stop. Real doors only (cmd_agent_tool, jobs_hook), fake http.
Run: python3 -m pytest -q test/test_xli1161_role_and_reads.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1139b_helper_finish as hf  # noqa: E402

PLAIN = "ROLE: builder\nRead the brief file /home/x/zq-path-31/brief.md and do it.\n"
ROWS_CALL = ("mcp__plugin_datastash_datastash__ledger_rows_filter", {"tab": "One dev process", "where": {"gt": ["step", "-1"]}})
CARD_CALL = ("Bash", {"command": "~/bin/linear-card get XLI-1161"})


class RoleAndReads(hf.HelperFinish):
    def role(self, prompt):
        del self.posts[:]
        self.assertIsNone(self.denied(self.spawn(prompt=prompt)), "recording never blocks")
        rows = self.rows(hg.HELPERS)
        self.assertEqual(len(rows), 1)
        return rows[0].get("brief_role")

    def reads(self, prompt, calls):
        """A transcript: the prompt, then each (name, input, result) as a call and its result."""
        p = os.path.join(self.folder, "agent-r1.jsonl")
        lines = [{"type": "user", "message": {"role": "user", "content": prompt}}]
        for n, (name, inp, result) in enumerate(calls):
            lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": f"t{n}", "name": name, "input": inp}]}})
            lines.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{n}", "content": result}]}})
        with open(p, "w") as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))
        return p

    def sizes(self, calls, prompt=PLAIN):
        self.spawn(prompt=prompt)
        del self.posts[:]
        self.assertEqual(self.stop(path=self.reads(prompt, calls)), "", "the stop is never blocked")
        rows = self.rows(hg.HELPERS)
        self.assertEqual(len(rows), 1, "the stop adds the sizes to the helper's row")
        self.assertEqual(sorted(rows[0]), ["card_chars", "helper", "rules_chars"])
        self.assertEqual(rows[0]["helper"], hg.TID)
        return rows[0]["rules_chars"], rows[0]["card_chars"]

    def test_the_role_line_gives_the_role(self):
        for word in ("planner", "test-writer", "trial-runner", "builder", "reviewer", "pm"):
            self.assertEqual(self.role(f"ROLE: {word}\nDo it."), word)
        self.assertEqual(self.role("# Card brief\nROLE: Reviewer. Model: Opus.\nROLE: builder\n"), "reviewer")

    def test_no_role_line_is_marked_missing(self):
        for prompt in ("Do it.", "Your role: planner, for XPM. Read the brief.", "# Plan (XPM). ROLE: planner. Go.", ""):
            self.assertEqual(self.role(prompt), "missing", prompt)

    def test_a_word_not_on_the_list_is_other_and_never_sent(self):
        self.assertEqual(self.role("ROLE: zq-secret-role\nDo it."), "other")
        self.assertNotIn("zq-secret", json.dumps([c[3] for c in self.calls]))

    def test_the_sizes_count_the_rows_and_the_card_only(self):
        got = self.sizes([(*ROWS_CALL, "r" * 900), (*CARD_CALL, [{"type": "text", "text": "\u00e9" * 70}]),
                          ("Bash", {"command": "git log"}, "g" * 5000),
                          ("mcp__x__ledger_rows_filter", {"tab": "Helper runs"}, "h" * 400)])
        self.assertEqual(got, (900, 70))

    def test_a_result_saved_to_a_file_counts_when_that_file_is_read(self):
        saved = "/home/x/zq-path-31/tool-results/toolu_9.txt"
        note = f"<persisted-output>\nOutput too large (57.3KB). Full output saved to: {saved}\n\nPreview"
        got = self.sizes([(*ROWS_CALL, note), ("Read", {"file_path": saved}, "r" * 5000), ("Read", {"file_path": "/a"}, "a" * 99)])
        self.assertEqual(got, (len(note) + 5000, 0))

    def test_reads_after_the_first_file_change_do_not_count(self):
        got = self.sizes([(*CARD_CALL, "c" * 40), ("Edit", {"file_path": "/a"}, "ok"), (*CARD_CALL, "c" * 500)])
        self.assertEqual(got, (0, 40))

    def test_nothing_read_is_zero_and_no_text_or_path_leaves(self):
        self.assertEqual(self.sizes([("Bash", {"command": "ls /home/x/zq-path-31"}, "zq-out-12")]), (0, 0))
        sent = json.dumps([c[3] for c in self.calls])
        for word in ("zq-path-31", "zq-out-12", "Read the brief"):
            self.assertNotIn(word, sent)

    def test_a_helper_with_a_step_gets_its_end_row_and_its_sizes(self):
        self.spawn()
        del self.posts[:]
        self.stop(path=self.reads(hg.BRIEF, [(*CARD_CALL, "c" * 40)]))
        self.assertEqual(len(self.ends()), 1)
        self.assertEqual([(r["rules_chars"], r["card_chars"]) for r in self.rows(hg.HELPERS)], [(0, 40)])


for _name in [n for n in dir(hf.HelperFinish) if n.startswith("test_")]:
    setattr(RoleAndReads, _name, None)  # their own files run those


if __name__ == "__main__":
    unittest.main()
