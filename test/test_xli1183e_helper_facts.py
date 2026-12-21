#!/usr/bin/env python3
"""XLI-1210 (XLI-1183e; plan ops/plans/xli-1183-plan.md v8, section 1183e and post contract PC): review, plan-review and
build facts from the helper's own end.
XLI-1253: the helper's end no longer sends a Job facts fact (the server reads the review row from the PR's verdict comment). The base
class here is the helpers' shared fake door; the one test pins that a stop clears nothing and posts nothing.
Real doors only (cmd_agent_tool, jobs_hook, the step command), fake http. Run: python3 -m pytest -q test/test_xli1183e_helper_facts.py"""
import contextlib
import io
import json
import os
import re
import sys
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

    # ---- XLI-1253: the review row comes from the PR's verdict comment; the plugin sends no helper fact
    def test_a_helper_stop_clears_nothing_and_posts_no_fact(self):
        for step, line, tid in (("review", REVIEW, "toolu_r1"), ("plan-review", PLAN_B, "toolu_p1"), ("build", "Built it. zq-first", "toolu_b1")):
            with self.subTest(step=step):
                self.start(step, tid=tid)
                self.assertEqual(self.end(tid, line), "", "never a block")
                self.assertNothing("a stop of " + step)
                self.assertEqual(self.replay()[0], 0)


if __name__ == "__main__":
    unittest.main()
