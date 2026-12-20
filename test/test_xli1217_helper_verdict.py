#!/usr/bin/env python3
"""XLI-1217 (from XLI-1216; research ops/plans/xli-1216-research.md U1 and xli-1216-u2.md U2): two helper-finish defects.
Expected answers (from the card and the research, never from the code):
 U1: a verdict wrapped in code marks (backticks, any run of them) and whitespace reads as the verdict it wraps: the first line has
     its leading and trailing backticks and whitespace stripped before the match, for every form (opus review, plan review,
     opus plan review sha256). The posted fact and the Card steps row carry the STRIPPED line, exactly as the unwrapped line would.
     Anything that is not the exact line after that strip (bold, a bullet, backticks mid-line, text after, a second-line verdict)
     still reads "other" and posts nothing (XLI-1210's tests pin that).
 U2: a row-level "refused" answer to the end row is NOT posted: the verdict stays unsaved in the note, so the next stop writes the end
     again; an accepted answer still counts (no second write). Every write outcome and every early return of helper_finish writes
     a line to the plugin's local log. The research pins no file or line format, so the log checks here read every state file that
     is new or grown during the stop (note files excluded) and ask only that it names the step row and the outcome (see LOG below).
Real doors only (jobs_hook on a SubagentStop), fake http. Run: python3 -m pytest -q test/test_xli1217_helper_verdict.py"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1183e_helper_facts as f  # noqa: E402
from test_status import ds  # noqa: E402

SHA, REVIEW, PLAN_A, PLAN_B = f.SHA, f.REVIEW, f.PLAN_A, f.PLAN_B
FORMS = (("review", "review", REVIEW, SHA, None), ("plan A", "plan-review", PLAN_A, None, None),
         ("plan B", "plan-review", PLAN_B, None, f.H64))


class Verdict(f.Facts):
    def tid_for(self, name):
        return "toolu_" + re.sub(r"\W", "", name)

    def wrapped_run(self, step, line, name, **kw):
        tid = self.tid_for(name)
        self.start(step, tid=tid)
        self.end(tid, line, **kw)
        return tid

    def end_rows(self):
        return [r for r in self.rows(hg.STEPS) if "ended" in r]

    def snap(self):
        out = {}
        for n in os.listdir(ds.STATE):
            p = os.path.join(ds.STATE, n)
            if not n.startswith(("helper-pend-", "stepcmd-")) and os.path.isfile(p):  # notes and fact records are state, not a log
                with open(p, "rb") as fh:
                    out[n] = fh.read()
        return out

    # LOG: the text written to the plugin's local state (any file but the helper-pend notes) during `act`.
    def logged(self, act):
        before = self.snap()
        act()
        after = self.snap()
        text = ""
        for n, data in after.items():
            old = before.get(n, b"")
            if data != old:
                text += data[len(old):].decode("utf-8", "replace") if data.startswith(old) else data.decode("utf-8", "replace")
        return text

    def note_verdicts(self):
        out = []
        for n in sorted(os.listdir(ds.STATE)):
            if n.startswith("helper-pend-"):
                with open(os.path.join(ds.STATE, n)) as fh:
                    out.append(json.load(fh).get("verdict"))
        return out

    # ---- U1: wrapped verdicts read as the verdict
    def test_u1_code_marked_verdicts_post_as_the_stripped_line(self):
        wraps = {"single": ("`", "`"), "double": ("``", "``"), "triple": ("```", "```"),
                 "trailing space": ("`", "` "), "trailing newline": ("`", "`\n"), "leading spaces": ("  `", "`"),
                 "spaces inside": ("` ", " `"), "crlf": ("`", "`\r\n"), "uneven": ("``", "`")}
        for form, step, line, vsha, psha in FORMS:
            for wname, (a, b) in wraps.items():
                with self.subTest(form=form, wrap=wname):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    tid = self.wrapped_run(step, a + line + b, form + wname)
                    fact = self.only_fact()
                    self.assertEqual((fact["run_id"], fact["step"], fact["verdict"], fact["verdict_sha"], fact["plan_sha256"]),
                                     (tid, step, line, vsha, psha))
                    ends = self.end_rows()
                    self.assertEqual(len(ends), 1)
                    if form != "plan B":  # the end row's own loose pattern has no "opus plan review" form (not this card's)
                        self.assertEqual(ends[0]["result"], line, "the Card steps result is the stripped line, not other")
                    if vsha:
                        self.assertEqual(ends[0].get("head"), vsha)
                    if form != "plan B":
                        self.assertEqual(self.note_verdicts()[-1], line)

    def test_u1_wrapped_is_posted_exactly_as_the_unwrapped_line_is(self):
        for form, step, line, vsha, psha in FORMS:
            with self.subTest(form=form):
                runs = []
                for name, text in (("plain", line), ("wrapped", "```" + line + "```\n")):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    self.wrapped_run(step, text, form + name)
                    fact = dict(self.only_fact())
                    for k in ("code", "run_id", "started", "ended"):
                        fact.pop(k)
                    end = {k: v for k, v in self.end_rows()[0].items() if k not in ("step_id", "ended")}
                    runs.append((fact, end, len(self.clears)))
                self.assertEqual(runs[0], runs[1])

    def test_u1_wrapped_verdict_in_the_last_message_without_a_handback_counts_too(self):
        for form, step, line, vsha, psha in FORMS:
            with self.subTest(form=form):
                del self.clears[:], self.posts[:], self.attempts[:]
                tid = self.tid_for("last" + form)
                self.start(step, tid=tid)
                self.end(tid, last="`" + line + "`\nbody words")
                self.assertEqual(self.only_fact()["verdict"], line)
                if form != "plan B":
                    self.assertEqual(self.end_rows()[0]["result"], line)

    def test_u1_what_is_not_the_exact_line_after_the_strip_still_posts_nothing(self):
        bad = {
            "mid-line ticks": f"opus review: PASS at `{SHA}`",
            "ticks inside words": f"opus `review`: PASS at {SHA}",
            "text before the ticks": f"see `{REVIEW}`",
            "text after the ticks": f"`{REVIEW}` looks fine",
            "bold in ticks": f"`**{REVIEW}**`",
            "ticks in bold": f"**`{REVIEW}`**",
            "bold": f"**{REVIEW}**",
            "bullet then ticks": f"- `{REVIEW}`",
            "second line": f"Done.\n`{REVIEW}`",
            "ticks line first, verdict second": f"```\n{REVIEW}\n```",
            "short sha in ticks": f"`opus review: PASS at {SHA[:39]}`",
            "caps in ticks": f"`Opus review: PASS at {SHA}`",
            "other word in ticks": f"`opus review: MAYBE at {SHA}`",
            "only ticks": "``````",
        }
        for name, line in bad.items():
            with self.subTest(name=name):
                del self.clears[:], self.posts[:], self.attempts[:]
                self.wrapped_run("review", line, "bad" + name, last=line)
                self.assertNothing(name)

    def test_u1_wrapped_plan_review_lines_that_are_not_exact_post_nothing(self):
        bad = {"A trailing": "`" + PLAN_A + " ok`", "A bold": "`**" + PLAN_A + "**`", "A second line": "x\n`" + PLAN_A + "`",
               "B trailing": "`" + PLAN_B + " done`", "B second line": "x\n`" + PLAN_B + "`", "B short": "`" + PLAN_B[:-1] + "`",
               "A mid ticks": "plan review: PASS at `Plan v8 (base 81db7247)`"}
        for name, line in bad.items():
            with self.subTest(name=name):
                del self.clears[:], self.posts[:], self.attempts[:]
                self.wrapped_run("plan-review", line, "pbad" + name)
                self.assertNothing(name)

    # ---- U2: a refused end is not posted
    def stop_with(self, tid, line):
        return self.end(tid, line)

    def test_u2_a_refused_end_row_keeps_the_verdict_unsaved_and_the_next_stop_writes_it_again(self):
        for reason in ("not_found: no such column", hg.RULE, "refused"):
            for form, step, line, vsha, psha in FORMS:
                with self.subTest(form=form, reason=reason[:20]):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    for n in os.listdir(ds.STATE):
                        if n.startswith(("helper-pend-", "stepcmd-run-")):
                            os.unlink(os.path.join(ds.STATE, n))
                    tid = self.tid_for("u2" + form + reason[:6])
                    self.start(step, tid=tid)
                    self.refuse[hg.STEPS] = reason
                    self.assertEqual(self.end(tid, line), "", "never a block")
                    self.assertEqual(len(self.end_rows()), 1)
                    self.assertFalse(self.note_verdicts()[-1], "a refused end leaves the verdict unsaved in the note")
                    want = line if form != "plan B" else "other"  # the end row's own loose pattern has no plan-B form
                    self.refuse.clear()
                    self.end(tid, line)
                    ends = self.end_rows()
                    self.assertEqual(len(ends), 2, "the next stop writes the end again")
                    self.assertEqual(ends[1]["result"], want)
                    if form != "plan B":
                        self.assertEqual(self.note_verdicts()[-1], line, "accepted now: saved")
                    self.end(tid, line)
                    if form != "plan B":  # a non-"verdict" result (plan B reads other) is rewritten at every stop, as before
                        self.assertEqual(len(self.end_rows()), 2, "an accepted end is not written a third time")

    def test_u2_every_stop_is_retried_while_the_answer_stays_refused(self):
        tid = self.tid_for("u2keep")
        self.start("review", tid=tid)
        self.refuse[hg.STEPS] = "not_found: no such column"
        for n in (1, 2, 3):
            self.end(tid, REVIEW)
            self.assertEqual(len(self.end_rows()), n)
        self.refuse.clear()
        self.end(tid, REVIEW)
        self.end(tid, REVIEW)
        self.assertEqual(len(self.end_rows()), 4)

    def test_u2_an_accepted_end_still_counts_as_posted(self):
        tid = self.tid_for("u2ok")
        self.start("review", tid=tid)
        self.end(tid, REVIEW)
        self.end(tid, REVIEW)
        self.assertEqual(len(self.end_rows()), 1)
        self.assertEqual(self.note_verdicts()[-1], REVIEW)

    def test_u2_a_rule_refusal_is_still_told_to_the_parent_once_and_the_fact_still_posts(self):
        tid = self.tid_for("u2tell")
        self.start("review", tid=tid)
        self.refuse[hg.STEPS] = hg.RULE
        self.end(tid, REVIEW)
        self.assertEqual(ds.take_outcomes(hg.SID), ["datastash: " + hg.RULE])
        self.assertEqual(self.only_fact()["verdict"], REVIEW)

    def test_u2_a_swallowed_403_or_404_keeps_the_old_answer_and_never_blocks(self):
        for st in (403, 404):
            with self.subTest(status=st):
                tid = self.tid_for("u2st%d" % st)
                self.start("review", tid=tid)
                self.tab_status[hg.STEPS] = st
                self.assertEqual(self.end(tid, REVIEW), "")
                self.tab_status.clear()

    # ---- U2: the log
    def test_u2_each_write_outcome_is_logged_with_the_step_row(self):
        cases = {"accepted": (None, None), "refused": ("refuse", "refused"), "403": ("status", "403"), "404": ("status", "404")}
        for name, (how, word) in cases.items():
            with self.subTest(outcome=name):
                tid = self.tid_for("log" + name)
                self.start("review", tid=tid)
                if how == "refuse":
                    self.refuse[hg.STEPS] = "not_found: no such column"
                elif how == "status":
                    self.tab_status[hg.STEPS] = int(word)
                text = self.logged(lambda: self.end(tid, REVIEW))
                self.refuse.clear()
                self.tab_status.clear()
                self.assertIn(f"{f.CARD}/review/{tid}", text, "the line names the step row")
                if word:
                    self.assertIn(word, text, "the line names the outcome")

    def test_u2_dds_down_is_logged_with_the_step_row(self):
        tid = self.tid_for("logdown")
        self.start("review", tid=tid)
        self.down = True
        text = self.logged(lambda: self.end(tid, REVIEW))
        self.down = False
        self.assertIn(f"{f.CARD}/review/{tid}", text)

    def test_u2_each_early_return_is_logged(self):
        def other_transcript():
            tid = self.tid_for("logother")
            self.start("review", tid=tid)
            for n in os.listdir(ds.STATE):
                if n.startswith("helper-pend-"):
                    p = os.path.join(ds.STATE, n)
                    note = json.load(open(p))
                    note["tp"] = "0123456789abcdef"
                    ds.write_private(p, json.dumps(note))
            return lambda: self.end(tid, REVIEW)

        def no_agent():
            tid = self.tid_for("lognoagent")
            self.start("review", tid=tid)
            keep = ds._helper_agent
            ds._helper_agent = lambda inp: (None, None)
            self.addCleanup(setattr, ds, "_helper_agent", keep)
            return lambda: self.end(tid, REVIEW)

        def no_note():
            self.start("review", tid=self.tid_for("lognonote"))
            return lambda: self.stop(f.REVIEW, path=self.transcript("A different brief.\ndds-step: XLI-1210 review\n"))

        for name, make in (("every note belongs to another transcript", other_transcript), ("no agent", no_agent),
                           ("no local note", no_note)):
            with self.subTest(early=name):
                act = make()
                text = self.logged(act)
                self.assertRegex(text, r"(?i)helper|SubagentStop|finish", "an early return writes a line saying where")
                self.assertEqual(self.end_rows(), [], "(the early return still writes nothing else)")


# the inherited tests of the fixture's parents belong to their own files
for _n in [n for n in dir(Verdict) if n.startswith("test_") and n not in Verdict.__dict__]:
    setattr(Verdict, _n, None)
del _n

if __name__ == "__main__":
    unittest.main()
