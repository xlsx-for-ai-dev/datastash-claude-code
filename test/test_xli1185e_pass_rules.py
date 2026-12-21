#!/usr/bin/env python3
"""XLI-1185e (plan ops/plans/xli-1185de-plan.md v3, section 6; EPM 75354; card comment 01:13:12Z, PM rulings F1 and F5):
`dds step` prove passes only on a whole output line that EQUALS the filled template (`pass: {lines: ["{card}: PASS"]}`), the
`{any40}` placeholder is matched by the hook and never filled or run by `dds step`, and the hook accepts a variable in the
{any40} word. Written blind from the plan and EPM's answers; expected answers are worked out from them, never from the code.
Only HTTP is faked (ds.http, the plugin's api seam), as in test_xli1183d1_step.py; the cleared command is a real child process
that prints exactly the bytes a test hands it. Run: python3 -m pytest -q test/test_xli1185e_pass_rules.py"""
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
import test_xli1183d1_step as d1  # noqa: E402  (only its base class is used; its tests are not collected from here)

ENGINE = "senoff/xlsx-for-ai-server"
CARD = "XLS-1"
SHA, SHA2, PY = d1.SHA, d1.SHA2, d1.PY
H40, M40 = "a1" * 20, "b2" * 20
PASS_LINE = f"{CARD}: PASS"
# the child: prints the chunks it is handed (raw bytes, one flush and a short pause between chunks), records what it saw
CHILD = r'''
import base64, glob, json, os, sys, time
out, code, data, state = sys.argv[1:5]
json.dump({"cwd": os.getcwd(), "argv": sys.argv[1:], "env": dict(os.environ),
           "snap": {os.path.basename(p): open(p).read() for p in glob.glob(os.path.join(state, "stepcmd-run-*.json"))}}, open(out, "w"))
for c in json.load(open(data)):
    sys.stdout.buffer.write(base64.b64decode(c))
    sys.stdout.buffer.flush()
    time.sleep(0.08)
sys.exit(int(code))
'''


class Base(d1.StepBase):
    def setUp(self):
        super().setUp()
        with open(self.child, "w") as f:
            f.write(CHILD)
        self.data = os.path.join(self.scratch, "chunks.json")

    def chunks(self, *chunks):
        import base64
        with open(self.data, "w") as f:
            json.dump([base64.b64encode(c if isinstance(c, bytes) else c.encode()).decode() for c in chunks], f)

    def child_argv(self, code=0, *extra):
        return [PY, self.child, self.out, str(code), self.data, ds.STATE, *extra]

    def prove_item(self, pass_word=None, pass_=("{card}: PASS",), argv=None, step="prove", **more):
        item = {"step": step, "kind": "run", "argv": argv if argv is not None else self.child_argv(), "pass_word": pass_word,
                "minutes": 15}
        if pass_ is not None:
            item["pass"] = {"lines": list(pass_)} if isinstance(pass_, tuple) else pass_  # a tuple: good lines; anything else: as given
        item.update(more)
        return item

    def serve(self, item, card=CARD, step=None, argv=None, repo=ENGINE):
        step = step or item["step"]
        lst = [item, {"step": "merge", "kind": "run", "argv": ["/home/epm/bin/merge-pr", "{head}", "{any40}", "{pr}"],
                      "pass_word": None, "minutes": 90}]
        self.clear_fn = lambda body: self.cleared(step, argv if argv is not None else item["argv"], (card,), repo, None, SHA, lst=lst)

    def prove(self, *chunks, code=0, card=CARD, **kw):
        """Run `dds step XLS-1 prove` over a child printing the chunks. (rc, text, the posted prove row or None)."""
        self.chunks(*chunks)
        kw.setdefault("argv", self.child_argv(code))
        self.serve(self.prove_item(**kw), card=card)
        rc, text = self.run_step(card, "prove")
        posts = self.posts()
        return rc, text, (posts[0] if posts else None)


class PassLine(Base):
    """EPM 75354 and v3 L4: one whole line exactly '{card}: PASS', alone. The seven answers of section 6."""

    def verdict(self, *chunks, **kw):
        rc, text, row = self.prove(*chunks, **kw)
        self.assertIsNotNone(row, f"no fact was posted: rc {rc}: {text}")
        return rc, row["pass_word"], row

    def test_r1_the_exact_line_after_an_echoed_check_line_passes(self):
        rc, word, row = self.verdict("check XLS-1: PASS (echo)\nXLS-1: PASS\n")
        self.assertEqual((rc, word), (0, "yes"))
        self.assertEqual(row["exit_code"], 0)

    def test_r2_leading_spaces_do_not_pass(self):
        self.assertEqual(self.verdict("  XLS-1: PASS\n")[:2], (2, "no"))

    def test_r3_a_line_with_anything_after_does_not_pass(self):
        for tail in (" extra", " ", " (rate limited)", ":", "!"):
            with self.subTest(tail=tail):
                self.reset()
                self.assertEqual(self.verdict(f"XLS-1: PASS{tail}\n")[:2], (2, "no"))

    def test_r3b_a_line_with_anything_before_does_not_pass(self):
        for head in ("check ", "> ", "x"):
            with self.subTest(head=head):
                self.reset()
                self.assertEqual(self.verdict(f"{head}XLS-1: PASS\n")[:2], (2, "no"))

    def test_r4_another_cards_line_does_not_pass(self):
        self.assertEqual(self.verdict("XLS-2: PASS\n")[:2], (2, "no"))
        self.reset()
        self.assertEqual(self.verdict("XLS-11: PASS\nXLS-10: PASS\n")[:2], (2, "no"))

    def test_the_template_is_filled_with_the_commands_own_card(self):
        rc, text, row = self.prove("XLS-7: PASS\n", card="XLS-7")
        self.assertEqual((rc, row["pass_word"]), (0, "yes"), text)
        self.reset()
        rc, text, row = self.prove("XLS-1: PASS\n", card="XLS-7")
        self.assertEqual((rc, row["pass_word"]), (2, "no"), "another card's line is not this card's pass")
        self.reset()
        rc, text, row = self.prove("XLS-17: PASS\nXLS-7 : PASS\n", card="XLS-7")
        self.assertEqual((rc, row["pass_word"]), (2, "no"))

    def test_r5_a_fail_verdict_with_exit_0_is_no(self):
        rc, word, row = self.verdict("XLS-1: FAIL\n")
        self.assertEqual((rc, word, row["exit_code"]), (2, "no", 0))

    def test_r6_the_wrong_case_or_spacing_does_not_pass(self):
        for line in ("xls-1: pass", "XLS-1: pass", "XLS-1:  PASS", "XLS-1 : PASS", "XLS-1:PASS", "XLS-1: PASS."):
            with self.subTest(line=line):
                self.reset()
                self.assertEqual(self.verdict(line + "\n")[:2], (2, "no"))

    def test_r7_a_line_split_across_two_chunks_passes(self):
        self.assertEqual(self.verdict("XLS-1: P", "ASS\n")[:2], (0, "yes"))
        self.reset()
        self.assertEqual(self.verdict("XLS-1", ": ", "PASS", "\n")[:2], (0, "yes"))

    def test_r7b_a_split_cannot_make_two_half_lines_pass(self):
        self.assertEqual(self.verdict("XLS-1: PASS", " extra\n")[:2], (2, "no"))
        self.reset()
        self.assertEqual(self.verdict("X", "\nLS-1: PASS\n")[:2], (2, "no"))

    def test_the_line_may_come_first_last_or_among_others(self):
        for out in ("XLS-1: PASS\nmore\n", "a\nb\nXLS-1: PASS\n", "noise\n\nXLS-1: PASS\n\nmore\n"):
            with self.subTest(out=out):
                self.reset()
                self.assertEqual(self.verdict(out)[:2], (0, "yes"))

    def test_one_trailing_cr_is_dropped_and_no_other_trim_is_done(self):
        self.assertEqual(self.verdict("XLS-1: PASS\r\n")[:2], (0, "yes"))
        for out in ("XLS-1: PASS\r\r\n", "XLS-1: PASS \r\n", "XLS-1: PASS\t\n", "\tXLS-1: PASS\n", "\rXLS-1: PASS\n"):
            with self.subTest(out=out):
                self.reset()
                self.assertEqual(self.verdict(out)[:2], (2, "no"))

    def test_no_output_or_only_other_lines_is_no_not_none(self):
        for out in ("", "\n", "done\n"):
            with self.subTest(out=out):
                self.reset()
                self.assertEqual(self.verdict(out)[:2], (2, "no"))

    def test_a_very_long_line_never_matches_and_never_breaks_the_next_line(self):
        self.assertEqual(self.verdict("x" * 9000 + "\nXLS-1: PASS\n")[:2], (0, "yes"))
        self.reset()
        self.assertEqual(self.verdict("x" * 9000 + " XLS-1: PASS\n")[:2], (2, "no"))
        self.reset()
        self.assertEqual(self.verdict(" " * 5000 + "\n" + "XLS-1: PASS" + " " * 5000 + "\n")[:2], (2, "no"))

    def test_the_tail_of_an_over_long_line_is_never_read_as_a_line_of_its_own(self):
        self.assertEqual(self.verdict("y" * 5000, "XLS-1: PASS\n")[:2], (2, "no"))
        self.reset()
        self.assertEqual(self.verdict("y" * 5000, "z" * 5000, "XLS-1: PASS\nXLS-1: PASS\n")[:2], (0, "yes"))

    def test_bytes_that_are_not_utf8_do_not_break_the_scan(self):
        self.assertEqual(self.verdict(b"\xff\xfe junk\nXLS-1: PASS\n")[:2], (0, "yes"))

    def test_the_command_failing_is_a_fail_whatever_it_printed(self):
        rc, word, row = self.verdict("XLS-1: PASS\n", code=1)
        self.assertEqual(rc, 2)
        self.assertEqual(row["exit_code"], 1)

    def test_every_template_of_the_list_counts_and_any_one_line_may_meet_any_template(self):
        rc, word, _ = self.verdict("OK-1\n", pass_=("{card}: PASS", "OK-1"))
        self.assertEqual((rc, word), (0, "yes"))
        self.reset()
        self.assertEqual(self.verdict("XLS-1: PASS\n", pass_=("{card}: PASS", "OK-1"))[:2], (0, "yes"))
        self.reset()
        self.assertEqual(self.verdict("OK-1 \n", pass_=("{card}: PASS", "OK-1"))[:2], (2, "no"))

    def test_a_pass_with_a_pass_word_needs_both(self):
        both = dict(pass_word="PROVED")
        self.assertEqual(self.verdict("PROVED\nXLS-1: PASS\n", **both)[:2], (0, "yes"))
        self.reset()
        self.assertEqual(self.verdict("XLS-1: PASS\n", **both)[:2], (2, "no"), "the line alone is not enough with a word")
        self.reset()
        self.assertEqual(self.verdict("PROVED\n", **both)[:2], (2, "no"), "the word alone is not enough with a line")
        self.reset()
        self.assertEqual(self.verdict("all PROVED here\nXLS-1: PASS\n", **both)[:2], (0, "yes"), "the word stays a substring")

    def test_the_posted_row_keeps_the_contract_and_no_output_text_leaves(self):
        out = "secret-output-line zq-7781\nXLS-1: PASS\n"
        rc, word, row = self.verdict(out)
        self.assertEqual(set(row), {"code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word",
                                    "output_sha256", "started", "ended"})
        self.assertEqual(row["output_sha256"], d1.sha(out))
        self.assertEqual((row["cards"], row["step"], row["repo"]), ([CARD], "prove", ENGINE))
        self.assertNotIn("zq-7781", json.dumps(self.reqs), "no output text is sent anywhere")
        self.assertNotIn("zq-7781", json.dumps(self.records()))

    def test_the_code_never_appears_in_the_posted_row_except_as_code(self):
        rc, word, row = self.verdict("XLS-1: PASS\n")
        self.assertEqual(row["code"], d1.CODE)
        self.assertNotIn(d1.CODE, json.dumps({k: v for k, v in row.items() if k != "code"}))


class ListItemRules(Base):
    """What an item's `pass` may be, and what the plugin refuses to fill."""

    def test_pass_that_is_not_a_dict_with_a_nonempty_list_of_str_is_ignored(self):
        for bad in ("XLS-1: PASS", ["{card}: PASS"], {"lines": []}, {"lines": "{card}: PASS"}, {"lines": None}, {}, 5, {"line": ["x"]}):
            with self.subTest(bad=bad):
                self.reset()
                rc, text, row = self.prove("whatever\n", pass_=bad, pass_word=None)
                self.assertIsNotNone(row, text)
                self.assertEqual((rc, row["pass_word"]), (0, "none"), text)

    def test_x_live_steps_are_unchanged_byte_for_byte(self):
        # a word only
        rc, text, row = self.prove("a PROVED b\n", pass_=None, pass_word="PROVED")
        self.assertEqual((rc, row["pass_word"]), (0, "yes"))
        self.reset()
        rc, text, row = self.prove("nothing\n", pass_=None, pass_word="PROVED")
        self.assertEqual((rc, row["pass_word"]), (2, "no"))
        # neither
        self.reset()
        rc, text, row = self.prove("XLS-1: FAIL\n", pass_=None, pass_word=None)
        self.assertEqual((rc, row["pass_word"]), (0, "none"))
        self.reset()
        rc, text, row = self.prove("XLS-1: PASS\n", pass_=None, pass_word=None)
        self.assertEqual((rc, row["pass_word"]), (0, "none"), "no pass rule: a printed PASS line decides nothing")

    def test_a_template_with_another_slot_is_refused_and_nothing_runs(self):
        for tmpl in ("{card}: PASS {pr}", "{sha}: PASS", "{card}: PASS {any40}", "PASS {nope}", "{head}"):
            with self.subTest(tmpl=tmpl):
                self.reset()
                self.chunks("XLS-1: PASS\n")
                self.serve(self.prove_item(pass_=(tmpl,)))
                rc, text = self.run_step(CARD, "prove")
                self.assertEqual(rc, 1, text)
                self.assertIn("cannot fill", text)
                self.assertIn("pass line", text)
                self.assertNothingRan(text)

    def test_one_unfillable_template_among_good_ones_still_refuses(self):
        self.chunks("XLS-1: PASS\n")
        self.serve(self.prove_item(pass_=("{card}: PASS", "{pr}")))
        rc, text = self.run_step(CARD, "prove")
        self.assertEqual(rc, 1, text)
        self.assertNothingRan(text)

    def test_the_refusal_on_a_cleared_step_makes_no_fact_and_keeps_no_record(self):
        self.chunks("XLS-1: PASS\n")
        self.serve(self.prove_item(pass_=("{pr}",)))
        self.run_step(CARD, "prove")
        self.assertEqual(self.of(d1.ROWS), [])
        self.assertEqual(self.record_files(), [])


class AnyFortySlot(Base):
    """B1: `{any40}` is matched by the hook, never filled by anyone; an argv still holding it is not run (exit 4)."""

    def merge_item(self, argv=None):
        return {"step": "merge", "kind": "run", "pass_word": None, "minutes": 90, "argv": argv if argv is not None else
                [PY, self.child, self.out, "0", self.data, ds.STATE, "{head}", "{any40}", "{pr}"]}

    def test_r8_a_cleared_argv_holding_any40_is_not_run_exit_4(self):
        self.chunks("")
        item = self.merge_item()
        argv = [PY, self.child, self.out, "0", self.data, ds.STATE, SHA, "{any40}", "42"]
        self.serve(item, card="XLS-1", step="merge", argv=argv)
        rc, text = self.run_step(CARD, "merge")
        self.assertEqual(rc, 4, text)
        self.assertIn("{any40}", text)
        self.assertIn("matched, not filled", text)
        self.assertNothingRan(text)
        self.assertNotIn(d1.CODE, text, "the code is never printed")

    def test_r8b_the_code_is_left_unspent_nothing_is_posted_and_the_list_is_still_cached(self):
        self.chunks("")
        argv = [PY, self.child, self.out, "0", self.data, ds.STATE, "{any40}"]
        self.serve(self.merge_item(), card=CARD, step="merge", argv=argv)
        rc, text = self.run_step(CARD, "merge")
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.of(d1.ROWS), [], "no fact, so the code is not spent")
        self.assertEqual(self.record_files(), [], "no record is kept for a run that never started")
        self.assertEqual(len(self.of(d1.CLEAR)), 1, "dds was asked once")

    def test_any_other_unfilled_slot_is_not_run_either(self):
        for slot in ("{pr}", "{head}", "{card}", "{merge}"):
            with self.subTest(slot=slot):
                self.reset()
                self.chunks("")
                argv = [PY, self.child, self.out, "0", self.data, ds.STATE, slot]
                self.serve(self.merge_item(), card=CARD, step="merge", argv=argv)
                rc, text = self.run_step(CARD, "merge")
                self.assertEqual(rc, 4, text)
                self.assertNothingRan(text)

    def test_a_filled_argv_with_ordinary_words_still_runs(self):
        self.chunks("")
        argv = [PY, self.child, self.out, "0", self.data, ds.STATE, "/home/epm/bin/merge-pr", SHA, M40, "42"]
        self.serve(self.merge_item(), card=CARD, step="merge", argv=argv)
        rc, text = self.run_step(CARD, "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.ran()["argv"][-4:], ["/home/epm/bin/merge-pr", SHA, M40, "42"])

    def test_unreachable_a_cached_merge_with_any40_is_not_run_exit_4(self):
        self.chunks("XLS-1: PASS\n")
        self.clear_fn = lambda body: self.cleared("prove", self.child_argv(), (CARD,), ENGINE, None, SHA,
                                                  lst=[self.prove_item(), self.merge_item()])
        rc, text = self.run_step(CARD, "prove")
        self.assertEqual(rc, 0, text)
        self.reset()
        self.down = urllib.error.URLError("refused")
        rc, text = self.run_step(CARD, "merge", "--pr", "42", "--sha", SHA)
        self.assertEqual(rc, 4, text)
        self.assertIn("{any40}", text)
        self.assertIsNone(self.ran(), "the cached merge command ran")
        self.assertEqual(self.record_files(), [])


class UnreachableFill(Base):
    """r10 and the fill rule: the unreachable path also fills {card} (the command's card) and {head} (--sha)."""

    def cache(self, argv):
        item = self.prove_item(argv=argv)
        self.clear_fn = lambda body: self.cleared("prove", self.child_argv(), (CARD,), ENGINE, None, SHA, lst=[item])
        self.chunks("XLS-1: PASS\n")
        rc, text = self.run_step(CARD, "prove")
        self.assertEqual(rc, 0, text)
        self.reset()
        self.down = urllib.error.URLError("refused")

    def test_r10_unreachable_prove_fills_card(self):
        self.cache(self.child_argv(0, "{card}"))
        rc, text, saw = self.say(CARD, "prove")
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw)
        self.assertEqual(saw["argv"][-1], CARD)

    def test_unreachable_fills_head_from_the_sha_flag(self):
        self.cache(self.child_argv(0, "{head}", "{card}"))
        rc, text, saw = self.say(CARD, "prove", "--sha", SHA2)
        self.assertEqual(rc, 5, text)
        self.assertEqual(saw["argv"][-2:], [SHA2, CARD])

    def test_unreachable_head_without_sha_asks_for_it_and_runs_nothing(self):
        self.cache(self.child_argv(0, "{head}"))
        rc, text = self.run_step(CARD, "prove")
        self.assertEqual(rc, 3, text)
        self.assertIn("--sha", text)
        self.assertIsNone(self.ran())

    def test_unreachable_run_scans_the_pass_line_too_and_posts_nothing(self):
        self.cache(self.child_argv(0))
        rc, text, saw = self.say(CARD, "prove")
        self.assertEqual(rc, 5, text)
        recs = self.records()
        self.assertEqual(len(recs), 1, "the record is kept (nothing could be posted)")
        self.assertEqual(recs[0]["pass_word"], "yes")
        self.assertEqual(self.of(d1.ROWS), [])

    def test_unreachable_a_wrong_line_is_no_in_the_kept_record(self):
        self.cache(self.child_argv(0))
        self.chunks("XLS-1: PASS extra\n")
        rc, text, saw = self.say(CARD, "prove")
        self.assertEqual(rc, 5, text)
        self.assertEqual(self.records()[0]["pass_word"], "no")

    def test_unreachable_an_unfillable_pass_line_is_refused_and_runs_nothing(self):
        item = self.prove_item(pass_=("{card}: PASS {pr}",))
        self.clear_fn = lambda body: self.cleared("prove", self.child_argv(), (CARD,), ENGINE, None, SHA, lst=[item])
        self.chunks("XLS-1: PASS\n")
        self.run_step(CARD, "prove")  # refused: but the answered list is cached
        self.reset()
        self.down = urllib.error.URLError("refused")
        rc, text = self.run_step(CARD, "prove")
        self.assertNotEqual(rc, 5, text)
        self.assertIsNone(self.ran(), "the command ran")
        self.assertEqual(self.record_files(), [])


class HookBase(ts.Base):
    """The PreToolUse step gate (comp_t_24), through the real door: cmd_agent_tool. A fake http and a fake gh only."""
    SID, TID = "sess1185e", "toolu_01xli1185e"

    def setUp(self):
        super().setUp()
        for n in ("dogfood_on", "_trk_gh"):
            self.saved[n] = getattr(ds, n)
        self.posts, self.gh = [], []
        ds.dogfood_on = lambda name: name == "process-steps"
        self.pull = {"title": "XLI-77: a thing", "head": {"sha": H40, "ref": "xli-77"}}

        def gh(args, body=None, timeout=30):
            self.gh.append(args[0])
            return [self.pull] if args[0].endswith("/pulls") else self.pull
        ds._trk_gh = gh

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if method == "POST" and path == "/api/v1/agent/rows":
                self.posts.append(json.loads(json.dumps(body)))
                return 200, "application/json", json.dumps({"row_results": [{"index": 0, "outcome": "inserted"}]})
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http
        had, old = hasattr(ds, "PROCESS_RULES_PATH"), getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        ds.PROCESS_RULES_PATH = os.path.join(self.folder, "rules-fixture.json")
        with open(ds.PROCESS_RULES_PATH, "w") as f:
            f.write(json.dumps({"hardened": [], "text_checks": []}))
        self.conf("merge-pr {head} {any40} {pr}")

    def conf(self, run, repo="o/r"):
        with open(os.path.join(self.folder, ".datastash-steps.json"), "w") as f:
            f.write(json.dumps({"steps": [{"step": "merge", "run": run, "repo": repo}]}))

    def bash(self, cmd, tid=None):
        out = self.hook(ds.cmd_agent_tool, {"hook_event_name": "PreToolUse", "session_id": self.SID, "cwd": self.folder,
                                            "tool_name": "Bash", "tool_use_id": tid or self.TID, "tool_input": {"command": cmd}})
        hs = (out or {}).get("hookSpecificOutput") or {}
        return hs.get("permissionDecision"), hs.get("permissionDecisionReason") or ""

    def rows(self):
        return [r for b in self.posts if b.get("tab") == "Card steps" for r in b["rows"]]


class Hits(unittest.TestCase):
    """cmd_step_hits: the matcher. r9 and r9b of section 6 and L1, L5."""
    STEPS = [("merge", ["merge-pr", "{head}", "{any40}", "{pr}"], None)]

    def hits(self, cmd, steps=None):
        return ds.cmd_step_hits(cmd, steps or self.STEPS)

    def assertOneRead(self, hits):
        self.assertEqual(len(hits), 1, hits)
        step, repo, got, sets = hits[0]
        self.assertEqual(step, "merge")
        self.assertEqual(got.get("{head}"), H40)
        self.assertEqual(got.get("{pr}"), "12")
        self.assertNotIn(None, got.values(), "nothing is recorded as an unreadable value")

    def test_r9_any_40_hex_word_3_matches(self):
        self.assertOneRead(self.hits(f"merge-pr {H40} {M40} 12"))
        self.assertOneRead(self.hits(f"/home/epm/bin/merge-pr {H40} {'0' * 40} 12"))
        self.assertOneRead(self.hits(f"sudo -n merge-pr {H40} {'f' * 40} 12"))

    def test_r9_the_third_word_may_differ_run_to_run(self):
        a, b = self.hits(f"merge-pr {H40} {'1' * 40} 12"), self.hits(f"merge-pr {H40} {'2' * 40} 12")
        self.assertEqual(len(a), 1)
        self.assertEqual(len(b), 1)

    def test_r9_words_1_and_4_still_match_exactly(self):
        self.assertEqual(self.hits(f"merge-pr {H40}x {M40} 12"), [])
        self.assertEqual(self.hits(f"merge-pr abc {M40} 12"), [])
        self.assertEqual(self.hits(f"merge-pr {H40} {M40} twelve"), [])
        self.assertEqual(self.hits(f"merge-pr {H40} {M40}"), [])
        self.assertEqual(self.hits(f"other-tool {H40} {M40} 12"), [])

    def test_r9_word_3_that_is_not_40_lowercase_hex_does_not_match(self):
        for w3 in ("main", "origin/main", "a" * 39, "a" * 41, "A" * 40, "g" * 40, "HEAD", "-", "a" * 7, ""):
            with self.subTest(word3=w3):
                self.assertEqual(self.hits(f"merge-pr {H40} {w3} 12" if w3 else f"merge-pr {H40} '' 12"), [])

    def test_r9b_a_variable_in_word_3_matches_and_records_nothing_for_it(self):
        for w3 in ('"$(git rev-parse origin/main)"', "'$(git rev-parse origin/main)'", '"$MAIN"', "$MAIN", '"`git rev-parse origin/main`"',
                   '"${MAIN}"'):
            with self.subTest(word3=w3):
                self.assertOneRead(self.hits(f"merge-pr {H40} {w3} 12"))

    def test_r9b_a_variable_in_word_3_never_becomes_the_value_of_another_slot(self):
        hits = self.hits(f'merge-pr {H40} "$X" 12')
        self.assertEqual(len(hits), 1, hits)
        got = hits[0][2]
        self.assertEqual({k: v for k, v in got.items() if k != "{any40}"}, {"{head}": H40, "{pr}": "12"})

    def test_a_variable_in_the_head_word_is_still_unreadable(self):
        hits = self.hits(f'merge-pr "$H" {M40} 12')
        self.assertEqual(len(hits), 1)
        self.assertIn(None, hits[0][2].values(), "{head} stays an unreadable value as today")
        hits = self.hits(f'merge-pr {H40} {M40} "$PR"')
        self.assertIn(None, hits[0][2].values(), "{pr} stays an unreadable value as today")

    def test_a_non_hex_non_variable_word_3_still_breaks_the_match(self):
        self.assertEqual(self.hits(f"merge-pr {H40} main 12"), [])
        hits = self.hits(f"merge-pr {H40} abc$ 12")
        self.assertEqual(len(hits), 1, "a word holding $ is a variable")
        self.assertEqual(hits[0][2].get("{pr}"), "12")


class Gate(HookBase):
    """The same through the hook: a variable word 3 does not stop the merge, an unquoted command substitution does (F1)."""

    def test_r9_through_the_hook_a_hex_word_3_records_the_step_row(self):
        deny, why = self.bash(f"merge-pr {H40} {M40} 12")
        self.assertIsNone(deny, why)
        self.assertEqual(len(self.rows()), 1)
        r = self.rows()[0]
        self.assertEqual((r["card"], r["step"], r["pr"], r["head"], r["repo"]), ("XLI-77", "merge", "12", H40, "o/r"))

    def test_r9b_through_the_hook_a_variable_word_3_is_not_refused_and_the_row_is_recorded(self):
        for w3 in ('"$(git rev-parse origin/main)"', "'$(git rev-parse origin/main)'", '"$MAIN"', '"`git rev-parse origin/main`"'):
            with self.subTest(word3=w3):
                self.posts.clear()
                deny, why = self.bash(f"merge-pr {H40} {w3} 12", tid="t" + str(abs(hash(w3)) % 10 ** 6))
                self.assertIsNone(deny, f"refused: {why}")
                self.assertNotIn("no variable", why)
                self.assertEqual(len(self.rows()), 1, "the merge step row is recorded")
                self.assertEqual(self.rows()[0]["pr"], "12")
                self.assertEqual(self.rows()[0]["head"], H40)

    def test_r9_a_word_3_that_is_not_hex_or_a_variable_does_not_hit_so_nothing_is_recorded_or_refused(self):
        for w3 in ("main", "a" * 39, "A" * 40, "a" * 41):
            with self.subTest(word3=w3):
                self.posts.clear()
                deny, why = self.bash(f"merge-pr {H40} {w3} 12")
                self.assertEqual((deny, self.rows()), (None, []))

    def test_a_variable_in_the_head_word_is_still_refused_as_today(self):
        self.conf("merge-pr {head} {pr}")
        deny, why = self.bash('merge-pr "$H" 12')
        self.assertEqual(deny, "deny")
        self.assertIn("no variable", why)
        self.assertEqual(self.rows(), [])

    def test_a_variable_in_the_head_word_is_still_refused_with_any40_in_the_file(self):
        deny, why = self.bash(f'merge-pr "$H" {M40} 12')
        self.assertEqual(deny, "deny")
        self.assertEqual(self.rows(), [])

    def test_f1_an_unquoted_command_substitution_in_word_3_is_refused_not_run_unrecorded(self):
        for cmd in (f"merge-pr {H40} $(git rev-parse origin/main) 12", f"merge-pr {H40} `git rev-parse origin/main` 12",
                    f"merge-pr {H40} $(git rev-parse  origin/main)   12"):
            with self.subTest(cmd=cmd):
                self.posts.clear()
                deny, why = self.bash(cmd)
                self.assertEqual(deny, "deny", "an unquoted substitution splits into words and would run with no step row")
                self.assertEqual(self.rows(), [])

    def test_f1_a_plain_other_command_with_a_substitution_is_untouched(self):
        deny, why = self.bash("echo $(git rev-parse origin/main) 12")
        self.assertEqual((deny, self.rows()), (None, []))


if __name__ == "__main__":
    unittest.main()
