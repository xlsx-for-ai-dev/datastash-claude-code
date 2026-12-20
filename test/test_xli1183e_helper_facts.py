#!/usr/bin/env python3
"""XLI-1210 (XLI-1183e; plan ops/plans/xli-1183-plan.md v8, section 1183e and post contract PC): review, plan-review and
build facts from the helper's own end.
Expected answers (from the plan and the card's rulings, never from the code):
 * Nothing is cleared or posted at the helper's start (B5).
 * At a SubagentStop whose note's step is review, plan-review or build the hook asks clear for that step (HELD_TIMEOUT, N13), then
   posts one "Job facts" row (PC): code (the fresh one), cards, step, repo, pr, sha copied from the clear answer, no argv, run_id =
   the Agent call's tool_use_id, verdict (the exact first line, at most 200 chars), verdict_sha (the 40 hex of a review line, else
   null), plan_sha256 (the 64 hex of the "opus plan review ... sha256 <h>" form, else null).
 * review matches only ^opus review: (PASS|FAIL) at [0-9a-f]{40}( \\(plan \\+ code\\))?$ ; plan-review only
   ^plan review: (PASS|FAIL) at Plan v[0-9]+ \\(base [0-9a-f]{7,40}\\)$ or ^opus plan review: (PASS|FAIL) sha256 [0-9a-f]{64}$ ;
   build has no form: any stop with a hand-back posts. Exact FIRST line only. No match: nothing asked, nothing posted, note stays.
 * Each matching stop posts its own fact with a fresh code. A clear that fails or times out keeps "post pending" with the verdict in
   the note; the next SubagentStop or `dds step` (--replay) retries the clear and posts. Never a block. Nothing but the line, hashes
   and ids leaves. Typed "Card steps" rows stay as they are.
Real doors only (cmd_agent_tool, jobs_hook, the step command), fake http. Run: python3 -m pytest -q test/test_xli1183e_helper_facts.py"""
import contextlib
import io
import json
import os
import re
import socket
import sys
import urllib.error
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1139b_helper_finish as hf  # noqa: E402
from test_status import ds  # noqa: E402
import test_status as ts  # noqa: E402

CLEAR = "/api/v1/agent/job/clear"
FACTS = "Job facts"
CARD = "XLI-1210"
REPO = "senoff/x-live"
SHA = "0123456789abcdef0123456789abcdef01234567"
SHA2 = "fedcba9876543210fedcba9876543210fedcba98"
H64 = "ab12" * 16
PLAN_A = "plan review: PASS at Plan v8 (base 81db7247)"
PLAN_B = "opus plan review: PASS sha256 " + H64
REVIEW = f"opus review: PASS at {SHA}"
FIELDS = {"code", "cards", "step", "repo", "pr", "sha", "exit_code", "pass_word", "output_sha256", "started", "ended",
          "run_id", "verdict", "verdict_sha", "plan_sha256"}
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")


def handback(msg, n=0):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": f"hb{n}", "name": "SubagentHandback", "input": {"message": msg}}]}}


def brief(step):
    return f"Do the work for the card.\ndds-step: {CARD} {step}\nSecret brief words zq-brief-77.\n"


class Facts(hf.HelperFinish):
    def setUp(self):
        super().setUp()
        self.clears, self.n_codes = [], 0
        self.fact_fail, self.attempts = None, []  # an exception every Job facts post raises; every Job facts attempt
        self.clear_fn = self.cleared
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if path == CLEAR:
                self.calls.append((method, path, key, body))
                self.clears.append({"key": key, "body": json.loads(json.dumps(body)), "timeout": timeout, "at": len(self.calls)})
                got = self.clear_fn(body)
                if isinstance(got, BaseException):
                    raise got
                return 200, "application/json", json.dumps(got)
            if path == hg.ROWS and isinstance(body, dict) and body.get("tab") == FACTS:
                self.attempts.append(json.loads(json.dumps(body)))
                if self.fact_fail is not None:
                    self.calls.append((method, path, key, body))
                    raise self.fact_fail
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = http

    # ---- fakes and helpers
    def cleared(self, body):
        self.n_codes += 1
        step = body.get("step")
        review = step == "review"
        return {"cleared": True, "code": "%032x" % (0xC0DE0000 + self.n_codes), "cards": [body.get("job")], "step": step,
                "repo": REPO, "pr": 42 if review else None, "sha": SHA if review else None,
                "expires": "2099-01-01T00:00:00Z", "list": []}

    def start(self, step, tid=hg.TID):
        self.prompts = getattr(self, "prompts", {})
        self.prompts[tid] = brief(step)
        return self.spawn(prompt=brief(step), tid=tid)

    def end(self, tid, *msgs, last="Waiting for my job. zq-last-55"):
        """One SubagentStop of the helper started under tid (msgs = its SubagentHandback messages)."""
        p = os.path.join(self.folder, f"agent-{tid}.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps({"type": "user", "message": {"role": "user", "content": self.prompts[tid]}}) + "\n")
            for n, m in enumerate(msgs):
                f.write(json.dumps(handback(m, n)) + "\n")
        return self.stop(last, path=p)

    def facts(self):
        return [r for r in self.rows(FACTS)]

    def fact_posts(self):
        return [b for b in self.posts if b.get("tab") == FACTS]

    def notes_text(self):
        out = ""
        for n in sorted(os.listdir(ds.STATE)):
            if n.startswith("helper-pend-"):
                with open(os.path.join(ds.STATE, n)) as f:
                    out += f.read()
        return out

    def only_fact(self):
        f = self.facts()
        self.assertEqual(len(f), 1, f"expected one Job facts post, got {f}")
        return f[0]

    def assertNothing(self, why=""):
        self.assertEqual(self.clears, [], "clear was asked: " + why)
        self.assertEqual(self.facts(), [], "a fact was posted: " + why)

    def replay(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ds.command_table()["step"](["--replay"])
        return rc, out.getvalue()

    # ---- B5: nothing at the start
    def test_no_clear_and_no_fact_at_the_helpers_start(self):
        for step in ("review", "plan-review", "build"):
            with self.subTest(step=step):
                out = self.start(step, tid=f"toolu_start_{step}")
                self.assertIsNone(self.denied(out))
                self.assertNothing("at the start of " + step)

    # ---- review: the exact line
    def test_a_review_stop_with_the_exact_line_clears_then_posts_the_fact(self):
        self.start("review")
        self.assertEqual(self.end(hg.TID, REVIEW), "", "never a block")
        self.assertEqual(len(self.clears), 1, "exactly one clear call")
        c = self.clears[0]
        self.assertEqual(c["body"], {"workbook_id": ts.WB, "job": CARD, "step": "review"})
        self.assertEqual(c["timeout"], ds.HELD_TIMEOUT, "clear at the stop is bounded by HELD_TIMEOUT (N13)")
        f = self.only_fact()
        self.assertEqual(f["code"], "%032x" % (0xC0DE0000 + 1), "the fresh code of that clear")
        self.assertEqual((f["cards"], f["step"], f["repo"], f["pr"], f["sha"]), ([CARD], "review", REPO, 42, SHA),
                         "cards, step, repo, pr, sha copied from the clear answer")
        self.assertEqual((f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]), (hg.TID, REVIEW, SHA, None))
        self.assertNotIn("argv", f)
        post = self.fact_posts()[0]
        self.assertEqual((post["workbook_id"], post["tab"], post.get("key")), (ts.WB, FACTS, "key"))
        order = [x[1] for x in self.calls if x[1] in (CLEAR, hg.ROWS) and (x[1] == CLEAR or (x[3] or {}).get("tab") == FACTS)]
        self.assertEqual(order, [CLEAR, hg.ROWS], "clear first, then the post")
        key_post = [x[2] for x in self.calls if x[1] == hg.ROWS and (x[3] or {}).get("tab") == FACTS]
        self.assertEqual(key_post, [c["key"]], "same agent key for the clear and the post")

    def test_the_post_body_has_only_contract_fields_and_the_right_types(self):
        self.start("review")
        self.end(hg.TID, REVIEW)
        f = self.only_fact()
        self.assertLessEqual(set(f), FIELDS, f"fields beyond the post contract: {set(f) - FIELDS}")
        self.assertTrue({"code", "cards", "step", "repo", "pr", "sha", "run_id", "verdict", "verdict_sha", "plan_sha256"} <= set(f))
        self.assertRegex(f["code"], r"^[0-9a-f]{32}$")
        self.assertIsInstance(f["cards"], list)
        if f.get("exit_code") is not None:
            self.assertIs(type(f["exit_code"]), int)
        if "pass_word" in f:
            self.assertIn(f["pass_word"], ("yes", "no", "none"))
        if f.get("output_sha256") is not None:
            self.assertRegex(f["output_sha256"], r"^[0-9a-f]{64}$")
        for k in ("started", "ended"):
            if f.get(k) is not None:
                self.assertRegex(f[k], ISO)

    def test_the_plan_plus_code_suffix_is_accepted(self):
        self.start("review")
        line = REVIEW + " (plan + code)"
        self.end(hg.TID, line)
        f = self.only_fact()
        self.assertEqual((f["verdict"], f["verdict_sha"]), (line, SHA))

    def test_a_fail_review_posts_too(self):
        self.start("review")
        line = f"opus review: FAIL at {SHA2}"
        self.end(hg.TID, line)
        f = self.only_fact()
        self.assertEqual((f["verdict"], f["verdict_sha"]), (line, SHA2))

    def test_review_lines_that_are_not_exact_post_nothing(self):
        bad = {
            "wrong case": f"Opus review: PASS at {SHA}",
            "lower verdict": f"opus review: pass at {SHA}",
            "no sha": "opus review: PASS at",
            "short sha": f"opus review: PASS at {SHA[:39]}",
            "long sha": f"opus review: PASS at {SHA}a",
            "short plain": "opus review: PASS at 0123456",
            "upper hex": f"opus review: PASS at {SHA.upper()}",
            "trailing text": f"opus review: PASS at {SHA} looks fine",
            "bad suffix": f"opus review: PASS at {SHA} (code)",
            "suffix text after": f"opus review: PASS at {SHA} (plan + code) ok",
            "no space before suffix": f"opus review: PASS at {SHA}(plan + code)",
            "bold": f"**opus review: PASS at {SHA}**",
            "bullet": f"- opus review: PASS at {SHA}",
            "quoted": f"`opus review: PASS at {SHA}`",
            "second line": f"Done, report below.\nopus review: PASS at {SHA}",
            "blank then line": f"\n\nx\nopus review: PASS at {SHA}",
            "other word": f"opus review: MAYBE at {SHA}",
            "plan form": PLAN_A,
            "plan sha form": PLAN_B,
        }
        for name, line in bad.items():
            with self.subTest(name):
                tid = "toolu_" + re.sub(r"\W", "", name)
                self.start("review", tid=tid)
                self.assertEqual(self.end(tid, line, last=line), "")
                self.assertNothing(name)

    def test_the_verdict_is_found_in_the_last_message_too(self):
        self.start("review")
        self.end(hg.TID, last=REVIEW + "\nbody words zq-body-99")
        f = self.only_fact()
        self.assertEqual((f["verdict"], f["verdict_sha"]), (REVIEW, SHA))

    # ---- plan-review: both forms
    def test_plan_review_form_a_posts_with_no_hashes(self):
        for line in (PLAN_A, "plan review: FAIL at Plan v12 (base " + SHA + ")", "plan review: PASS at Plan v1 (base 59b1640)"):
            with self.subTest(line=line):
                del self.clears[:], self.posts[:]
                tid = "toolu_pa_" + str(abs(hash(line)))
                self.start("plan-review", tid=tid)
                self.end(tid, line)
                self.assertEqual([c["body"]["step"] for c in self.clears], ["plan-review"])
                f = self.only_fact()
                self.assertEqual((f["step"], f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]),
                                 ("plan-review", tid, line, None, None))

    def test_plan_review_form_b_sends_the_plan_sha256(self):
        for verdict in ("PASS", "FAIL"):
            with self.subTest(verdict=verdict):
                del self.clears[:], self.posts[:]
                line = f"opus plan review: {verdict} sha256 {H64}"
                tid = "toolu_pb_" + verdict
                self.start("plan-review", tid=tid)
                self.end(tid, line)
                f = self.only_fact()
                self.assertEqual((f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]), (tid, line, None, H64))

    def test_plan_review_lines_that_are_not_exact_post_nothing(self):
        bad = {
            "caps": "Plan review: PASS at Plan v8 (base 81db7247)",
            "short base": "plan review: PASS at Plan v8 (base 81db72)",
            "long base": "plan review: PASS at Plan v8 (base " + SHA + "0)",
            "no version number": "plan review: PASS at Plan v (base 81db7247)",
            "upper base": "plan review: PASS at Plan v8 (base 81DB7247)",
            "trailing": PLAN_A + " ok",
            "bold": "**" + PLAN_A + "**",
            "second line": "Reviewed.\n" + PLAN_A,
            "short h": "opus plan review: PASS sha256 " + H64[:63],
            "long h": "opus plan review: PASS sha256 " + H64 + "a",
            "upper h": "opus plan review: PASS sha256 " + H64.upper(),
            "b trailing": PLAN_B + " done",
            "b second line": "x\n" + PLAN_B,
            "b no sha256 word": "opus plan review: PASS " + H64,
            "b at form": "opus plan review: PASS at Plan v8 (base 81db7247)",
            "review line": REVIEW,
        }
        for name, line in bad.items():
            with self.subTest(name):
                tid = "toolu_pn_" + re.sub(r"\W", "", name)
                self.start("plan-review", tid=tid)
                self.assertEqual(self.end(tid, line, last=line), "")
                self.assertNothing(name)

    # ---- build: any stop with a hand-back
    def test_a_build_stop_with_a_handback_posts_the_first_line_and_the_run_id(self):
        self.start("build")
        self.end(hg.TID, "Built it, tests pass. zq-first\nsecond line zq-second")
        self.assertEqual([c["body"]["step"] for c in self.clears], ["build"])
        f = self.only_fact()
        self.assertEqual((f["step"], f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]),
                         ("build", hg.TID, "Built it, tests pass. zq-first", None, None))
        self.assertEqual((f["cards"], f["repo"], f["pr"], f["sha"]), ([CARD], REPO, None, None), "copied from the clear answer")
        self.assertNotIn("zq-second", json.dumps(self.posts + [c["body"] for c in self.clears]))
        self.assertNotIn("argv", f)

    def test_a_build_verdict_is_at_most_200_chars(self):
        self.start("build")
        self.end(hg.TID, "y" * 500 + "\nrest")
        f = self.only_fact()
        self.assertTrue(0 < len(f["verdict"]) <= 200, len(f["verdict"]))
        self.assertTrue(("y" * 500).startswith(f["verdict"]))

    def test_a_build_stop_with_a_review_looking_line_sends_no_verdict_sha(self):
        self.start("build")
        self.end(hg.TID, REVIEW)
        f = self.only_fact()
        self.assertEqual((f["verdict_sha"], f["plan_sha256"]), (None, None), "only a review step reads a sha")

    def test_a_build_stop_with_no_handback_posts_nothing(self):
        self.start("build")
        self.assertEqual(self.end(hg.TID, last="I wait for my background job."), "")
        self.assertNothing("a pause is not a hand-back")

    def test_other_steps_never_clear_or_post(self):
        for step in ("tests", "plan", "check-first", "trial", "prove", "research", "chore"):
            with self.subTest(step=step):
                tid = "toolu_o_" + step
                self.start(step, tid=tid)
                self.end(tid, REVIEW, last=REVIEW)
                self.assertNothing(step)

    # ---- several stops, rounds, no match then match
    def test_a_no_match_stop_then_a_match_posts_once(self):
        self.start("review")
        self.end(hg.TID, "I wait for my background job.")
        self.assertNothing("no match")
        self.assertTrue(self.notes_text(), "the note stays for a later stop")
        self.end(hg.TID, REVIEW)
        self.assertEqual(len(self.clears), 1)
        self.assertEqual(len(self.facts()), 1)
        self.assertEqual(self.only_fact()["verdict"], REVIEW)

    def test_each_matching_stop_posts_its_own_fact_with_a_fresh_code(self):
        self.start("review")
        self.end(hg.TID, REVIEW)
        line2 = f"opus review: FAIL at {SHA2}"
        self.end(hg.TID, REVIEW, line2)  # round 2 (SendMessage): the last hand-back is its verdict
        self.end(hg.TID, REVIEW, line2, REVIEW)  # round 3, the same words as round 1
        f = self.facts()
        self.assertEqual(len(f), 3, f)
        self.assertEqual(len(self.clears), 3)
        self.assertEqual(len({x["code"] for x in f}), 3, "a fresh code each time")
        self.assertEqual([(x["verdict"], x["verdict_sha"]) for x in f], [(REVIEW, SHA), (line2, SHA2), (REVIEW, SHA)])
        self.assertEqual({x["run_id"] for x in f}, {hg.TID})

    def test_two_helpers_of_one_card_leave_facts_with_their_own_run_ids(self):
        self.start("build", tid="toolu_build_A")
        self.start("review", tid="toolu_review_B")
        self.end("toolu_review_B", REVIEW)
        self.end("toolu_build_A", "Built.")
        got = {x["step"]: x["run_id"] for x in self.facts()}
        self.assertEqual(got, {"review": "toolu_review_B", "build": "toolu_build_A"})

    # ---- a failed clear: post pending, retried
    def test_a_failed_or_timed_out_clear_keeps_post_pending_and_the_next_stop_posts(self):
        fails = {"5xx": ds.ApiError(500, {"error": "boom"}), "down": urllib.error.URLError("down"),
                 "timeout": socket.timeout("timed out"), "refused": ConnectionRefusedError("no")}
        for name, err in fails.items():
            with self.subTest(name):
                del self.clears[:], self.posts[:]
                tid = "toolu_f_" + name
                self.start("review", tid=tid)
                self.clear_fn = lambda body, err=err: err
                self.assertEqual(self.end(tid, REVIEW), "", "never a block")
                self.assertEqual(len(self.clears), 1)
                self.assertEqual(self.facts(), [], "no code, no post")
                self.assertIn("post pending", self.notes_text())
                self.assertIn(REVIEW, self.notes_text(), "the pending note keeps the verdict")
                self.clear_fn = self.cleared
                self.assertEqual(self.end(tid, "I wait for my background job."), "")  # the next stop, no verdict this time
                self.assertEqual(len(self.clears), 2, "the next stop retries clear")
                f = self.only_fact()
                self.assertEqual((f["run_id"], f["verdict"], f["verdict_sha"], f["step"]), (tid, REVIEW, SHA, "review"))
                self.assertNotIn("post pending", self.notes_text())
                self.end(tid, "I wait again.")
                self.assertEqual(len(self.facts()), 1, "posted once, not again")
                self.assertEqual(len(self.clears), 2)

    def test_a_pending_build_and_plan_review_are_retried_too(self):
        for step, line, key in (("build", "Built it.", "verdict"), ("plan-review", PLAN_B, "plan_sha256")):
            with self.subTest(step):
                del self.clears[:], self.posts[:]
                tid = "toolu_p_" + step
                self.start(step, tid=tid)
                self.clear_fn = lambda body: ds.ApiError(503, {"error": "down"})
                self.end(tid, line)
                self.assertEqual(self.facts(), [])
                self.clear_fn = self.cleared
                self.end(tid, "still here")
                f = self.only_fact()
                self.assertEqual((f["step"], f["run_id"], f["verdict"]), (step, tid, line))
                self.assertEqual(f["plan_sha256"], H64 if step == "plan-review" else None)

    def test_a_clear_that_keeps_failing_keeps_the_note_and_never_blocks(self):
        self.start("review")
        self.clear_fn = lambda body: urllib.error.URLError("down")
        for _ in range(3):
            self.assertEqual(self.end(hg.TID, REVIEW), "")
        self.assertEqual(self.facts(), [])
        self.assertIn("post pending", self.notes_text())
        self.clear_fn = self.cleared
        self.end(hg.TID, "x")
        self.assertEqual(len(self.facts()), 1)

    def test_dds_step_replay_retries_the_pending_clear_and_posts(self):
        self.start("review")
        self.clear_fn = lambda body: ds.ApiError(500, {"error": "boom"})
        self.end(hg.TID, REVIEW)
        self.assertEqual(self.facts(), [])
        n = len(self.clears)
        self.clear_fn = lambda body: urllib.error.URLError("still down")
        self.replay()
        self.assertGreater(len(self.clears), n, "the replay asks clear again")
        self.assertEqual(self.facts(), [])
        self.assertIn("post pending", self.notes_text(), "a failed retry keeps the note")
        self.clear_fn = self.cleared
        self.replay()
        f = self.only_fact()
        self.assertEqual((f["run_id"], f["verdict"], f["verdict_sha"], f["step"]), (hg.TID, REVIEW, SHA, "review"))
        self.assertNotIn("post pending", self.notes_text())
        self.replay()
        self.assertEqual(len(self.facts()), 1, "posted once")

    # ---- what NOT
    def test_nothing_but_the_line_hashes_and_ids_leaves(self):
        self.start("build")
        self.end(hg.TID, "All good zq-first\nsecret body zq-second", last="final zq-last-66")
        self.start("review", tid="toolu_r2")
        self.end("toolu_r2", REVIEW + "\nmore zq-body-99", last="zq-last-67")
        sent = json.dumps([c[3] for c in self.calls])
        for w in ("zq-second", "zq-body-99", "zq-last-66", "zq-last-67", "zq-brief-77", "Secret brief", "zq-desc-88"):
            self.assertNotIn(w, sent)
        for c in self.clears:
            self.assertEqual(set(c["body"]), {"workbook_id", "job", "step"})

    def test_typed_card_steps_rows_stay_as_history(self):
        self.start("review")
        self.end(hg.TID, REVIEW)
        steps = self.rows(hg.STEPS)
        self.assertTrue(steps and any(r.get("result") == REVIEW for r in steps), "the ended row is written as before")
        for r in steps:
            self.assertFalse({"code", "run_id", "verdict", "verdict_sha", "plan_sha256", "cards"} & set(r), r)
        self.assertEqual(len(self.facts()), 1)

    def test_flag_off_at_the_stop_does_nothing(self):
        self.start("review")
        ds.dogfood_on = lambda name: False
        self.assertEqual(self.end(hg.TID, REVIEW), "")
        self.assertNothing("flag off")

    def test_no_dds_step_line_does_nothing(self):
        prompt = "Look around the repo and report."
        self.spawn(prompt=prompt, tid="toolu_nostep")
        self.prompts = {"toolu_nostep": prompt}
        self.end("toolu_nostep", REVIEW)
        self.assertNothing("no step line")

    # ---- round 2, PM rulings 2 and 3 (card XLI-1210)
    def record_files(self):
        return sorted(n for n in os.listdir(ds.STATE) if n.startswith("stepcmd-run-"))

    def end_say(self, tid, *msgs, **kw):
        """end(), and everything it printed or told the parent: (return value, text)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ret = self.end(tid, *msgs, **kw)
        told = ds.take_outcomes(hg.SID)
        return ret, json.dumps([ret, out.getvalue(), err.getvalue(), told])

    def test_cleared_false_drops_the_post_prints_the_reason_and_never_retries(self):
        cases = (("review", REVIEW, "no review fact for XLI-1210 yet"), ("build", "Built it.", "feature_off"),
                 ("plan-review", PLAN_A, "not cleared for plan-review: no plan row"))
        for step, line, why in cases:
            with self.subTest(step):
                del self.clears[:], self.posts[:], self.attempts[:]
                tid = "toolu_cf_" + step
                self.start(step, tid=tid)
                self.clear_fn = lambda body, why=why: {"cleared": False, "reason": why, "step": body.get("step"),
                                                       "cards": [body.get("job")], "list": []}
                ret, said = self.end_say(tid, line)
                self.assertEqual(ret, "", "never a block")
                self.assertEqual(len(self.clears), 1)
                self.assertEqual((self.attempts, self.facts()), ([], []), "nothing posted")
                self.assertNotIn("post pending", self.notes_text(), "no pending note")
                self.assertEqual(self.record_files(), [], "nothing recorded")
                self.assertIn(why, said, "the reason is printed")
                self.clear_fn = self.cleared  # now clear would answer yes: still no retry
                self.end(tid)  # a stop with no hand-back and no verdict
                self.replay()
                self.assertEqual(len(self.clears), 1, "no retry loop: no second clear call")
                self.assertEqual((self.attempts, self.facts()), ([], []))
                self.assertNotIn("post pending", self.notes_text())

    def test_an_unreachable_server_after_a_good_clear_keeps_the_record_and_the_replay_posts_the_same_code(self):
        faults = {"down": urllib.error.URLError("down"), "5xx": ds.ApiError(503, {"error": "down"}),
                  "timeout": socket.timeout("timed out"), "refused": ConnectionRefusedError("no")}
        for name, err in faults.items():
            with self.subTest(name):
                del self.clears[:], self.posts[:], self.attempts[:]
                tid = "toolu_pf_" + name
                self.start("review", tid=tid)
                self.fact_fail = err
                self.assertEqual(self.end(tid, REVIEW), "", "never a block")
                self.assertEqual(len(self.clears), 1)
                self.assertEqual(self.facts(), [], "not recorded")
                self.assertEqual(len(self.attempts), 1, "the post was tried once")
                code = self.attempts[0]["rows"][0]["code"]
                self.assertRegex(code, r"^[0-9a-f]{32}$")
                self.assertTrue(self.record_files(), "the write-ahead record is kept")
                self.assertIn(code, "".join(open(os.path.join(ds.STATE, n)).read() for n in self.record_files()))
                self.end(tid)  # a stop with no verdict never re-issues a code
                self.assertEqual(len(self.clears), 1, "no re-issue")
                self.fact_fail = None
                self.replay()
                f = self.only_fact()
                self.assertEqual(f["code"], code, "the replay posts the same code")
                self.assertEqual((f["cards"], f["step"], f["repo"], f["pr"], f["sha"]), ([CARD], "review", REPO, 42, SHA))
                self.assertEqual((f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]), (tid, REVIEW, SHA, None))
                self.assertNotIn("argv", f)
                self.assertEqual(len(self.clears), 1, "the replay never clears again")
                self.assertEqual(self.record_files(), [], "dropped once accepted")
                self.replay()
                self.assertEqual(len(self.facts()), 1, "posted once")

    def test_a_kept_record_replays_build_and_plan_review_facts_too(self):
        for step, line, psha in (("build", "Built it.", None), ("plan-review", PLAN_B, H64)):
            with self.subTest(step):
                del self.clears[:], self.posts[:], self.attempts[:]
                tid = "toolu_pr_" + step
                self.start(step, tid=tid)
                self.fact_fail = urllib.error.URLError("down")
                self.end(tid, line)
                code = self.attempts[0]["rows"][0]["code"]
                self.fact_fail = None
                self.replay()
                f = self.only_fact()
                self.assertEqual((f["code"], f["step"], f["run_id"], f["verdict"], f["plan_sha256"]), (code, step, tid, line, psha))
                self.assertEqual(len(self.clears), 1)

    def test_a_posted_fact_leaves_no_record_behind(self):
        self.start("review")
        self.end(hg.TID, REVIEW)
        self.assertEqual(len(self.facts()), 1)
        self.assertEqual(self.record_files(), [], "the record is dropped once the fact is accepted")



class FactsDdsDown(Facts):
    """Round 2 fix, finding H1 (Opus review 1): dds unreachable for the whole stop (the Card steps write and the clear alike) must
    still leave the fact kept as "post pending" with the verdict; the next stop or `dds step` posts it once (plan e, ruling 3)."""

    def setUp(self):
        super().setUp()
        self.down, self.down_tab, self.refused = None, None, []
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            tab = body.get("tab") if isinstance(body, dict) else None
            if self.down is not None or (self.down_tab is not None and path == hg.ROWS and tab == self.down_tab):
                self.refused.append((path, tab))
                err = self.down if self.down is not None else self.down_err
                raise err
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = http

    def outage(self):
        return {"down": urllib.error.URLError("down"), "timeout": socket.timeout("timed out"),
                "5xx": ds.ApiError(503, {"error": "unavailable"})}

    CASES = (("review", REVIEW, SHA, None), ("plan-review A", PLAN_A, None, None), ("plan-review B", PLAN_B, None, H64),
             ("build", "Built it, tests pass.", None, None))

    def test_a_stop_with_dds_wholly_down_keeps_post_pending_then_a_later_stop_posts_once(self):
        for name, line, vsha, psha in self.CASES:
            for kind, err in self.outage().items():
                with self.subTest(case=name, outage=kind):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    for n in os.listdir(ds.STATE):
                        if n.startswith(("helper-pend-", "stepcmd-run-")):
                            os.unlink(os.path.join(ds.STATE, n))
                    tid = "toolu_dn_" + re.sub(r"\W", "", name + kind)
                    step = "plan-review" if name.startswith("plan") else name
                    self.start(step, tid=tid)
                    self.down = err
                    self.assertEqual(self.end(tid, line), "", "never a block")
                    self.assertEqual((self.fact_posts(), self.attempts), ([], []), "nothing could be posted")
                    self.assertIn("post pending", self.notes_text(), "the note keeps the fact pending")
                    self.assertIn(line, self.notes_text(), "the pending note keeps the verdict line")
                    self.down = None
                    self.assertEqual(self.end(tid), "")  # the next stop: no hand-back, no verdict
                    f = self.only_fact()
                    self.assertEqual((f["step"], f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]),
                                     (step, tid, line, vsha, psha))
                    self.assertRegex(f["code"], r"^[0-9a-f]{32}$")
                    self.assertEqual(len(self.clears), 1, "one fresh clear, when no code was held")
                    self.assertNotIn("post pending", self.notes_text())
                    self.end(tid)
                    self.replay()
                    self.assertEqual(len(self.facts()), 1, "posted once")
                    self.assertEqual(len(self.clears), 1)

    def test_a_stop_with_dds_wholly_down_is_retried_and_posted_once_by_dds_step_replay(self):
        for name, line, vsha, psha in self.CASES:
            for kind, err in self.outage().items():
                with self.subTest(case=name, outage=kind):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    for n in os.listdir(ds.STATE):
                        if n.startswith(("helper-pend-", "stepcmd-run-")):
                            os.unlink(os.path.join(ds.STATE, n))
                    tid = "toolu_dr_" + re.sub(r"\W", "", name + kind)
                    step = "plan-review" if name.startswith("plan") else name
                    self.start(step, tid=tid)
                    self.down = err
                    self.assertEqual(self.end(tid, line), "")
                    self.assertIn("post pending", self.notes_text())
                    self.assertIn(line, self.notes_text())
                    self.replay()  # still down: the note stays
                    self.assertIn("post pending", self.notes_text(), "a failed retry keeps the note")
                    self.assertEqual(self.fact_posts(), [])
                    self.down = None
                    self.replay()
                    f = self.only_fact()
                    self.assertEqual((f["step"], f["run_id"], f["verdict"], f["verdict_sha"], f["plan_sha256"]),
                                     (step, tid, line, vsha, psha))
                    self.assertEqual(len(self.clears), 1)
                    self.assertNotIn("post pending", self.notes_text())
                    self.replay()
                    self.assertEqual(len(self.facts()), 1, "a second replay posts nothing more")
                    self.assertEqual(len(self.clears), 1)

    def test_the_card_steps_write_failing_alone_does_not_stop_the_fact(self):
        for kind, err in self.outage().items():
            for name, line, vsha, psha in self.CASES:
                with self.subTest(case=name, outage=kind):
                    del self.clears[:], self.posts[:], self.attempts[:]
                    tid = "toolu_cs_" + re.sub(r"\W", "", name + kind)
                    step = "plan-review" if name.startswith("plan") else name
                    self.start(step, tid=tid)
                    self.down_tab, self.down_err = hg.STEPS, err
                    self.assertEqual(self.end(tid, line), "", "never a block")
                    self.assertTrue(any(t == hg.STEPS for _p, t in self.refused), "the Card steps write was tried and failed")
                    f = [x for x in self.facts() if x["run_id"] == tid]
                    self.assertEqual(len(f), 1, "the fact is posted though the Card steps write failed")
                    self.assertEqual((f[0]["step"], f[0]["verdict"], f[0]["verdict_sha"], f[0]["plan_sha256"]),
                                     (step, line, vsha, psha))
                    self.assertEqual(len(self.clears), 1)
                    self.down_tab = None


# the inherited tests of the fixture's parents belong to their own files
for _c in (Facts, FactsDdsDown):
    for _n in [n for n in dir(_c) if n.startswith("test_") and n not in _c.__dict__]:
        setattr(_c, _n, None)
del _c, _n

if __name__ == "__main__":
    unittest.main()
