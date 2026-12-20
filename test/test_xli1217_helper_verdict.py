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
import socket
import sys
import unittest
import urllib.error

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

# ---- XLI-1217 round 2 (H1): the log records every write of helper_finish, not only the Card steps end row
# PM ruling (XLI-1217 comments): log the outcome of ALL THREE writes (Card steps end row, Job facts fact with its clear and post,
# Helper runs write). Outcome words: posted, refused (with the reason's first word), unreachable, skipped; the fact attempt also
# says dropped (clear said no or refused), kept (clear held, post did not) or pending (clear did not answer). Nothing secret or
# code-bearing: never the 32-hex step code, the reviewed sha, the verdict text, the reason past its first word, or a key.
# The format is the builder's. A line is one write's: the writes are told apart by COUNT (n writes attempted = at least n lines
# naming the full step_id), by the reason word each write was given (distinct per write) and by words only one write can say.
BUILD = ("build", "build", "Built it.", None, None)
ALL_FORMS = FORMS + (BUILD,)
SECRET = "zq-secret-9"  # sits after the first word of every reason: it must never reach the log
KEY = "ldgr_ag_test"


class WriteLog(Verdict):
    def lines_for(self, form, how=None, msg=None):
        """(step_id, [log lines naming it]) for one stop of a helper of this form; how() sets the faults after the start."""
        self.clear_faults()
        name, step, line = form[0], form[1], form[2]
        tid = self.tid_for("wl" + name + str(len(self.attempts)) + str(id(how)))
        sid = f"{f.CARD}/{step}/{tid}"
        self.start(step, tid=tid)
        if how:
            how()
        before = self.snap()
        self.end(tid, line if msg is None else msg)
        after = self.snap()
        text = ""  # the new text of every state file that names the step row (the log); not the session's told-lines file
        for n, data in after.items():
            old = before.get(n, b"")
            new = (data[len(old):] if data.startswith(old) else data).decode("utf-8", "replace")
            if sid in new:
                text += new + "\n"
        return sid, [x for x in text.splitlines() if sid in x], text

    def clear_faults(self):
        self.refuse.clear()
        self.tab_status.clear()
        self.fact_fail = None
        self.clear_fn = self.cleared
        self.down = False
        self.tab_fail = {}
        del self.clears[:], self.posts[:], self.attempts[:]

    def setUp(self):
        super().setUp()
        self.tab_fail = {}
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if path == hg.ROWS and isinstance(body, dict) and body.get("tab") in self.tab_fail:
                self.calls.append((method, path, key, body))
                raise self.tab_fail[body.get("tab")]
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = http

    def words(self, lines, *needles):
        return [x for x in lines if all(n.lower() in x.lower() for n in needles)]

    def assertWrites(self, lines, n, why=""):
        self.assertGreaterEqual(len(lines), n, f"{n} writes were attempted, so at least {n} log lines name the step row; got {lines} {why}")

    # ---- accepted: posted
    def test_h1_every_accepted_write_is_logged_one_line_each(self):
        for form in ALL_FORMS:
            with self.subTest(form=form[0]):
                sid, lines, _ = self.lines_for(form)
                self.assertWrites(lines, 3, "(Card steps end, Job facts fact, Helper runs)")
                self.assertGreaterEqual(len(self.words(lines, "posted")), 2, f"the fact and the Helper runs lines say posted: {lines}")

    def test_h1_the_fact_line_is_the_fact_the_end_row_and_runs_lines_do_not_stand_in_for_it(self):
        # end row and Helper runs both refused (own reason words), fact accepted: the one "posted" line left is the fact's
        for form in ALL_FORMS:
            with self.subTest(form=form[0]):
                def how():
                    self.refuse[hg.STEPS] = "endreason: no such column " + SECRET
                    self.refuse[hg.HELPERS] = "runsreason: not allowed " + SECRET
                sid, lines, _ = self.lines_for(form, how)
                self.assertWrites(lines, 3)
                self.assertTrue(self.words(lines, "refused", "endreason"), f"the end row's refusal is logged: {lines}")
                self.assertTrue(self.words(lines, "refused", "runsreason"), f"the Helper runs refusal is logged: {lines}")
                fact = [x for x in self.words(lines, "posted") if "refused" not in x.lower()]
                self.assertTrue(fact, f"the fact's own line says posted: {lines}")
                self.assertFalse([x for x in fact if "endreason" in x or "runsreason" in x], "and names neither refusal")

    def test_h1_the_helper_runs_line_is_there_at_a_stop_that_makes_no_fact(self):
        sid, lines, _ = self.lines_for(ALL_FORMS[0], msg="I wait for my job.")
        self.assertEqual(self.facts(), [])
        self.assertWrites(lines, 2, "(the end row and the Helper runs write; no fact asked)")
        self.assertEqual(self.attempts, [], "no fact attempt: no fact line is needed")

    # ---- refused with the reason's first word
    def test_h1_a_refused_fact_post_logs_refused_and_the_reasons_first_word(self):
        for form in ALL_FORMS:
            with self.subTest(form=form[0]):
                sid, lines, _ = self.lines_for(form, lambda: self.refuse.update({hg.FACTS if hasattr(hg, "FACTS") else f.FACTS: "factreason: why not " + SECRET}))
                self.assertWrites(lines, 3)
                got = self.words(lines, "refused", "factreason")
                self.assertTrue(got, f"a line says refused and names the reason's first word: {lines}")
                self.assertFalse(self.words(lines, "endreason") + self.words(lines, "runsreason"))

    def test_h1_a_refused_helper_runs_write_logs_refused_and_the_reasons_first_word(self):
        for form in ALL_FORMS:
            with self.subTest(form=form[0]):
                sid, lines, _ = self.lines_for(form, lambda: self.refuse.update({hg.HELPERS: "runsreason: not allowed " + SECRET}))
                self.assertWrites(lines, 3)
                self.assertTrue(self.words(lines, "refused", "runsreason"), f"{lines}")
                self.assertGreaterEqual(len(self.words(lines, "posted")), 1, "the fact still says posted")

    def test_h1_a_helper_runs_tab_that_answers_403_or_404_is_logged(self):
        for st in (403, 404):
            with self.subTest(status=st):
                sid, lines, _ = self.lines_for(ALL_FORMS[0], lambda: self.tab_status.update({hg.HELPERS: st}))
                self.assertWrites(lines, 3)
                self.assertTrue(self.words(lines, str(st)), f"the status is in the Helper runs line: {lines}")

    # ---- unreachable
    def test_h1_an_unreachable_helper_runs_write_is_logged_and_no_longer_raises_unlogged(self):
        errs = {"URLError": urllib.error.URLError("down"), "timeout": socket.timeout("timed out"),
                "5xx": ds.ApiError(502, {"error": "bad gateway"}), "refused": ConnectionRefusedError("no")}
        for form in ALL_FORMS:
            for en, err in errs.items():
                with self.subTest(form=form[0], err=en):
                    sid, lines, _ = self.lines_for(form, lambda err=err: self.tab_fail.update({hg.HELPERS: err}))
                    self.assertWrites(lines, 3)
                    self.assertTrue(self.words(lines, "unreachable"), f"the Helper runs line says unreachable: {lines}")
                    self.assertTrue(self.words(lines, "posted"), "the fact line still says posted")

    def test_h1_an_unreachable_fact_post_after_a_held_clear_is_logged_as_kept(self):
        errs = {"URLError": urllib.error.URLError("down"), "timeout": socket.timeout("timed out"),
                "5xx": ds.ApiError(503, {"error": "down"})}
        for form in ALL_FORMS:
            for en, err in errs.items():
                with self.subTest(form=form[0], err=en):
                    sid, lines, _ = self.lines_for(form, lambda err=err: setattr(self, "fact_fail", err))
                    self.assertWrites(lines, 3)
                    self.assertTrue(self.words(lines, "kept"), f"the fact line says kept (the record is kept for the replay): {lines}")
                    self.assertEqual(len(self.facts()), 0)

    def test_h1_an_unreachable_clear_is_logged_as_pending(self):
        errs = {"URLError": urllib.error.URLError("down"), "timeout": socket.timeout("timed out"),
                "5xx": ds.ApiError(500, {"error": "boom"}), "refused": ConnectionRefusedError("no")}
        for form in ALL_FORMS:
            for en, err in errs.items():
                with self.subTest(form=form[0], err=en):
                    sid, lines, _ = self.lines_for(form, lambda err=err: setattr(self, "clear_fn", lambda body: err))
                    self.assertWrites(lines, 3)
                    self.assertTrue(self.words(lines, "pending"), f"the fact line says pending: {lines}")
                    self.assertEqual(self.attempts, [], "no code, no post attempt")

    def test_h1_a_whole_outage_logs_every_write_attempted(self):
        errs = {"URLError": urllib.error.URLError("down"), "timeout": socket.timeout("timed out")}
        for form in ALL_FORMS:
            for en, err in errs.items():
                with self.subTest(form=form[0], err=en):
                    def how(err=err):
                        self.down = True
                        self.clear_fn = lambda body: err
                    sid, lines, _ = self.lines_for(form, how)
                    self.assertWrites(lines, 3, "(end row down, clear pending, Helper runs unreachable)")
                    self.assertTrue(self.words(lines, "pending"), f"the clear's line: {lines}")
                    self.assertTrue(self.words(lines, "unreachable"), f"the Helper runs line: {lines}")

    # ---- skipped / dropped
    def test_h1_a_clear_that_says_no_is_logged_as_dropped_with_the_reasons_first_word(self):
        said = {"cleared false": lambda body: {"cleared": False, "reason": "dropword: needs a PASS " + SECRET},
                "refused 409": lambda body: ds.ApiError(409, {"reason": "dropword: needs a PASS " + SECRET})}
        for form in ALL_FORMS:
            for name, fn in said.items():
                with self.subTest(form=form[0], said=name):
                    sid, lines, _ = self.lines_for(form, lambda fn=fn: setattr(self, "clear_fn", fn))
                    self.assertWrites(lines, 3)
                    self.assertTrue(self.words(lines, "dropped", "dropword"), f"dropped and the reason's first word: {lines}")
                    self.assertEqual(self.attempts, [])

    def test_h1_a_dropped_fact_with_no_reason_is_still_logged(self):
        sid, lines, _ = self.lines_for(ALL_FORMS[0], lambda: setattr(self, "clear_fn", lambda body: {"cleared": False}))
        self.assertWrites(lines, 3)
        self.assertTrue(self.words(lines, "dropped"), f"{lines}")

    def test_h1_each_fact_outcome_is_its_own_word(self):
        # the same stop with the other two writes accepted: the fact line's word differs per case
        cases = {"pending": lambda: setattr(self, "clear_fn", lambda body: urllib.error.URLError("x")),
                 "dropped": lambda: setattr(self, "clear_fn", lambda body: {"cleared": False, "reason": "no"}),
                 "kept": lambda: setattr(self, "fact_fail", urllib.error.URLError("x")),
                 "posted": lambda: None}
        seen = {}
        for word, how in cases.items():
            sid, lines, _ = self.lines_for(ALL_FORMS[0], how)
            self.assertWrites(lines, 3)
            seen[word] = sorted(re.sub(r"^\S+\s", "", x) for x in lines)  # the lines without their time
        self.assertEqual(len({tuple(v) for v in seen.values()}), 4, f"four outcomes, four different sets of lines: {seen}")
        for word in ("pending", "dropped", "kept"):
            self.assertTrue(any(word in x.lower() for x in seen[word]), f"{word}: {seen[word]}")
            self.assertFalse(any(word in x.lower() for x in seen["posted"]), "the accepted case has none of the failure words")

    # ---- secrecy
    def test_h1_the_log_never_holds_a_code_a_sha_a_verdict_a_key_or_the_reasons_tail(self):
        faults = {
            "accepted": lambda: None,
            "end refused": lambda: self.refuse.update({hg.STEPS: "endreason: x " + SECRET}),
            "fact refused": lambda: self.refuse.update({f.FACTS: "factreason: x " + SECRET}),
            "runs refused": lambda: self.refuse.update({hg.HELPERS: "runsreason: x " + SECRET}),
            "dropped": lambda: setattr(self, "clear_fn", lambda body: {"cleared": False, "reason": "dropword: x " + SECRET}),
            "dropped 409": lambda: setattr(self, "clear_fn", lambda body: ds.ApiError(409, {"reason": "dropword: x " + SECRET})),
            "kept": lambda: setattr(self, "fact_fail", urllib.error.URLError("x " + SECRET)),
            "pending": lambda: setattr(self, "clear_fn", lambda body: urllib.error.URLError("x " + SECRET)),
            "runs unreachable": lambda: self.tab_fail.update({hg.HELPERS: urllib.error.URLError("x " + SECRET)}),
            "runs 5xx": lambda: self.tab_fail.update({hg.HELPERS: ds.ApiError(500, {"error": SECRET})}),
            "outage": lambda: (setattr(self, "down", True), setattr(self, "clear_fn", lambda body: urllib.error.URLError(SECRET))),
        }
        for form in ALL_FORMS:
            for fname, how in faults.items():
                with self.subTest(form=form[0], fault=fname):
                    sid, lines, text = self.lines_for(form, how)
                    self.assertWrites(lines, 3, "(secrecy needs the new lines to exist)")
                    leaks = [SECRET, KEY, "ldgr_ag", SHA, f.SHA2, f.H64, form[2], form[2][:40]]
                    leaks += ["%032x" % (0xC0DE0000 + i) for i in range(1, 12)] + [re.sub(r"^\S+\s", "", form[2])]
                    for leak in leaks:
                        if leak and leak != "Built it.":
                            self.assertNotIn(leak, text, f"the log holds {leak[:12]}...")
                    self.assertNotRegex(text, r"[0-9a-f]{32}(?<![0-9a-f]{33})", "no 32-hex code (or longer hash)")
                    self.assertNotIn("Built it", text, "no hand-back text")
                    self.assertNotIn("zq-brief-77", text)
                    self.assertNotIn("zq-last-55", text)


for _n in [n for n in dir(WriteLog) if n.startswith("test_") and n not in WriteLog.__dict__]:
    setattr(WriteLog, _n, None)
del _n


if __name__ == "__main__":
    unittest.main()
