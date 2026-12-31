#!/usr/bin/env python3
"""Offline tests for XLI-1457 X1 (plan ops/plans/XLI-1457-newcust-plan.md v3, Part 1 and Part 6, tests P1-P8): the savings
report with NO sign-in: `dds savings [--show|--yes]`, `dds savings --logs DIR [--show|--yes]`, `dds time study [--show|--yes]`.

What the build does (the test's interface):
  * POST /api/v1/savings/study, body exactly {"v": 1, "totals": [row...]}, sent with NO Authorization header and no folder or
    session header (api_json(..., key=None)). The sign-in store is never read: ds.signed_in and ds.login_token fail here.
  * `--show` prints json.dumps(body, indent=1, sort_keys=True) and stops; nothing is sent.
  * without --yes the body is printed, then "Send these counts to datastash? Nothing is kept. y/N"; only "y" or "yes" sends;
    anything else, an empty line or end of input prints "Nothing was sent." and exits 0. `--yes` skips the question.
  * a 404 prints "The savings report is not on yet."; a 429 prints "Too many reports from this network just now. Try again
    later."; both exit 1 after one call.
  * the pinned extractor runs with `--since <the window's first day>` and STUDY_EXTRACT_CAP_BYTES = STUDY_TOTALS_CAP (2 GiB) in
    the child's environment only; only rows inside the window are kept; if the extractor still trimmed ("Your file starts
    at"), nothing is sent and the line says "Your history is too large to read last week whole. Nothing was sent."
The HTTP layer is the real ds.http with only the urllib opener faked, so the headers are the real ones. Every value is made
up. No network, no key; under test/harness.py. The 70 MB fixture of P7 is made at test time in a temp folder and removed.
Run: python3 -m pytest -q test/test_xli1457_x1.py"""
import io
import json
import os
import shutil
import sys
import time
import urllib.error
import unittest
from datetime import datetime, timedelta, timezone
from email.message import Message

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402
import test_savings_part as sp  # noqa: E402  (shared row rules, a module so its tests are not collected twice)

os.environ["TZ"] = "America/Chicago"
time.tzset()

NEW_PATH = "/api/v1/savings/study"
PROMPT = "Send these counts to datastash? Nothing is kept. y/N"
NOT_SENT = "Nothing was sent."
NOT_ON = "The savings report is not on yet."
TOO_MANY = "Too many reports from this network just now. Try again later."
TOO_LARGE = "Your history is too large to read last week whole. Nothing was sent."
FIXTURE = os.path.join(HERE, "fixtures", "xli1457_logs")
ROOT = os.path.dirname(HERE)
PLANTED = sp.PERSONAL + ["PLANTPROMPT", "PLANTRESULT", "zqmade", "zqproject", "Jane Smith"]
GIB2 = 2 * 1024 ** 3
local, iso = sp.local, sp.iso


def at(epoch):
    """A stand-in for the `time` module the plugin uses, where time.time() is `epoch`."""
    class Clock:
        def __getattr__(self, name):
            return getattr(time, name)

        @staticmethod
        def time():
            return epoch
    return Clock()


class Resp:
    def __init__(self, status, text):
        self.status, self.headers, self._text = status, {"Content-Type": "application/json"}, text

    def read(self):
        return self._text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """Stands in for ds._opener: records each request as sent over the wire, answers as set."""
    def __init__(self):
        self.requests = []
        self.answer = Resp(200, json.dumps(sp.REPLY))

    def open(self, req, timeout=None):
        self.requests.append(req)
        a = self.answer
        if isinstance(a, int):
            hdrs = Message()
            hdrs["Retry-After"] = "30"
            raise urllib.error.HTTPError(req.full_url, a, "x", hdrs, io.BytesIO(b'{"error": "x"}'))
        return a


class X1Base(Base, sp.Needs):
    def setUp(self):
        super().setUp()

        def boom(*a, **k):
            raise AssertionError("the sign-in store was read: this run must need no account")
        ds.signed_in = boom
        ds.login_token = boom
        real_http = self.saved["http"]
        self.opener = FakeOpener()
        self._old_opener = ds._opener
        ds._opener = self.opener

        def real_http_with_network_on(*a, **k):  # the real ds.http, with the test guard's env switch down for this call only
            os.environ.pop("DATASTASH_NO_NETWORK", None)
            try:
                return real_http(*a, **k)
            finally:
                os.environ["DATASTASH_NO_NETWORK"] = "1"
        ds.http = real_http_with_network_on
        self.addCleanup(setattr, ds, "_opener", self._old_opener)
        self.logs = os.path.join(harness.tmpdir(self, prefix="logs-"), "projects")
        shutil.copytree(FIXTURE, self.logs)
        self.old_clock = ds.time
        self.addCleanup(setattr, ds, "time", self.old_clock)
        self.write_last_week_session()

    def now(self, epoch):
        ds.time = at(epoch)

    def write_last_week_session(self):
        """One Claude Code session of the last full week, in a folder named for a made-up person, full of planted values."""
        proj = os.path.join(ds.CLAUDE_DIR, "projects", "-Users-jane-smith-zqproject")
        os.makedirs(proj, exist_ok=True)
        today = datetime.fromtimestamp(time.time()).replace(hour=0, minute=0, second=0, microsecond=0)
        monday = today - timedelta(days=today.weekday() + 7)
        self.week = monday.strftime("%Y-%m-%d")
        t = (monday + timedelta(days=2, hours=10)).timestamp()
        sid = "0b7d3c1e-1111-4222-8333-444455556666"
        rows = [
            {"type": "user", "timestamp": iso(t), "sessionId": sid, "cwd": "/Users/jane smith/zqproject", "uuid": "u-0",
             "origin": {"kind": "human"}, "message": {"role": "user", "content": "PLANTPROMPT look at /Users/jane smith/notes.txt"}},
            {"type": "assistant", "timestamp": iso(t + 30), "sessionId": sid, "cwd": "/Users/jane smith/zqproject",
             "message": {"id": "msg_1", "model": "claude-opus-5-5", "usage": {"input_tokens": 100, "output_tokens": 50},
                         "content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash",
                                      "input": {"command": "git status /Users/jane smith/zqproject"}}]}},
            {"type": "user", "timestamp": iso(t + 40), "sessionId": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "PLANTRESULT On branch main, box-1.example.com"}]}},
            {"type": "assistant", "timestamp": iso(t + 60), "sessionId": sid,
             "message": {"id": "msg_2", "model": "claude-opus-5-5", "usage": {"input_tokens": 80, "output_tokens": 20},
                         "content": [{"type": "tool_use", "id": "toolu_2", "name": "Read",
                                      "input": {"file_path": "/Users/jane smith/notes.txt"}},
                                     {"type": "tool_use", "id": "toolu_3", "name": "mcp__acme__x",
                                      "input": {"who": "Jane Smith"}}]}},
            {"type": "user", "timestamp": iso(t + 70), "sessionId": sid, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "toolu_2", "content": "jane smith's notes"},
                {"type": "tool_result", "tool_use_id": "toolu_3", "content": "ok", "is_error": True}]}},
        ]
        # XLI-1457b plan part 1: only a subagent transcript is a run; the main session is none, so the session is a subagent file
        os.makedirs(os.path.join(proj, sid, "subagents"), exist_ok=True)
        path = os.path.join(proj, sid, "subagents", "agent-zqrun1.jsonl")
        with open(path, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        os.utime(path, (t + 80, t + 80))

    def command(self, args, stdin=None):
        return self.run_cmd(self.part("cmd_savings"), args, stdin=stdin)

    def sent(self):
        return self.opener.requests

    @staticmethod
    def headers(req):
        return {k.lower(): v for k, v in req.header_items()}

    def body_of(self, req):
        return json.loads(req.data.decode())

    def one_call(self):
        self.assertEqual(len(self.sent()), 1, [r.full_url for r in self.sent()])
        req = self.sent()[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertTrue(req.full_url.endswith(NEW_PATH), req.full_url)
        return req

    def assert_no_account(self, req):
        h = self.headers(req)
        self.assertNotIn("authorization", h, "no sign-in is sent")
        allowed = {"accept", "user-agent", "content-type", ds.VERSION_HEADER.lower()}
        self.assertLessEqual(set(h), allowed, "no folder, session or other identity header: " + ", ".join(sorted(set(h) - allowed)))


class P1NoAccountRun(X1Base):
    def test_yes_makes_one_post_with_no_authorization_in_a_home_that_never_signed_in(self):
        rc, out, err = self.command(["--yes"])
        self.assertEqual(rc, 0, out + err)
        req = self.one_call()
        self.assert_no_account(req)
        body = self.body_of(req)
        self.assertEqual(sorted(body), ["totals", "v"])
        self.assertEqual(body["v"], 2)
        self.assertTrue(body["totals"])
        self.assert_allowed(body["totals"])
        self.assertEqual({r["week"] for r in body["totals"]}, {self.week})
        self.assertIn("savings report", out)
        self.assertNotIn(PROMPT, out, "--yes skips the question")
        self.assertNotIn("Sign in first", out + err)
        self.assertNotRegex(out + err, r"(?i)estimat")

    def test_the_sent_line_says_counts_and_fixed_labels_and_nothing_kept(self):
        rc, out, err = self.command(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(ds.SAVINGS_SENT_LINE, "Read on this computer from last week's helper runs; only counts and "
                                               "fixed labels were sent, and nothing was kept.")
        self.assertIn(ds.SAVINGS_SENT_LINE, out)
        self.assertFalse(hasattr(ds, "SAVINGS_SIGN_IN"), "the sign-in line goes")

    def test_usage_names_show_the_question_and_the_preview_only_logs(self):
        rc, out, err = self.command(["--help"])
        self.assertEqual(rc, 0, out + err)
        for w in ("--show", "--yes", "y/N"):
            self.assertIn(w, out)
        self.assertRegex(out, r"(?is)--logs DIR.*(preview|only shows|shows the)")
        self.assertEqual(self.sent(), [])


class P2Show(X1Base):
    def test_show_prints_the_exact_body_and_sends_nothing(self):
        rc, out, err = self.command(["--show"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent(), [], "--show sends nothing")
        shown = json.loads(out)
        self.assertEqual(sorted(shown), ["totals", "v"])
        self.assertEqual(out.strip(), json.dumps(shown, indent=1, sort_keys=True))
        rc, out2, err = self.command(["--yes"])
        self.assertEqual(rc, 0, out2 + err)
        self.assertEqual(shown, self.body_of(self.one_call()), "what --show prints is what --yes sends")

    def test_show_works_with_logs_and_with_time_study(self):
        self.now(local(2026, 12, 16, 12))
        rc, out, err = self.command(["--logs", self.logs, "--show"])
        self.assertEqual(rc, 0, out + err)
        shown = json.loads(out[out.index("{"):])
        self.assertEqual(shown["v"], 2)
        self.assertTrue(shown["totals"])
        proj = os.path.join(ds.CLAUDE_DIR, "projects")
        shutil.rmtree(proj, ignore_errors=True)
        shutil.copytree(FIXTURE, proj)
        rc, out, err = self.run_cmd(ds.command_table()["time"], ["study", "--show"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(json.loads(out[out.index("{"):])["v"], 2)
        self.assertEqual(self.sent(), [])


class P3TheQuestion(X1Base):
    def test_anything_but_y_or_yes_sends_nothing_and_says_so(self):
        for stdin in ("n\n", "\n", "", "no\n", "maybe\n", "ye\n"):
            rc, out, err = self.command([], stdin=stdin)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(self.sent(), [])
            self.assertIn(NOT_SENT, out)
            self.assertIn(PROMPT, out)
            self.assertEqual(json.loads(out[out.index("{"):out.rindex("}") + 1])["v"], 2, "the counts are shown first")
            self.assertLess(out.index('"totals"'), out.index(PROMPT))

    def test_y_and_yes_send_once(self):
        for stdin in ("y\n", "yes\n"):
            self.opener.requests.clear()
            rc, out, err = self.command([], stdin=stdin)
            self.assertEqual(rc, 0, out + err)
            self.assert_no_account(self.one_call())
            self.assertNotIn(NOT_SENT, out)
            self.assertIn("savings report", out)


class P3bNoTerminalNoYes(X1Base):
    def test_no_terminal_and_no_yes_prints_the_body_and_says_to_rerun_with_yes_and_sends_nothing(self):
        rc, out, err = self.command([], stdin="")  # end of input at once: no terminal to ask
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent(), [], "nothing leaves the computer without a yes")
        self.assertEqual(json.loads(out[out.index("{"):out.rindex("}") + 1])["v"], 2, "the counts are shown")
        self.assertIn("--yes", out, "it says to run again with --yes")


class P4OnlyCountsAndFixedLabels(X1Base):
    def test_planted_text_paths_project_and_person_names_are_in_none_of_the_sent_bytes(self):
        rc, out, err = self.command(["--yes"])
        self.assertEqual(rc, 0, out + err)
        req = self.one_call()
        body_text, wire = req.data.decode(), req.data.decode() + json.dumps(self.headers(req))
        for s in PLANTED:
            self.assertNotIn(s, wire)
        for s in ("http", "://", "/Users", "/home", "\\/"):
            self.assertNotIn(s, body_text, "the body (not the URL) holds no URL, path or host")
        got = {(r["event"], r["tool"], r["program"]) for r in self.body_of(req)["totals"]}
        self.assertEqual(got, {("tool", "Bash", "git")}, "one run, one row: its dominant (tool, program) pair (plan 1457b part 1)")


class P5LogsAndTimeStudy(X1Base):
    def test_logs_yes_and_time_study_yes_send_with_no_sign_in(self):
        self.now(local(2026, 12, 16, 12))  # the last full week is Mon 2026-12-07 .. Sun 12-13
        rc, out, err = self.command(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 0, out + err)
        req = self.one_call()
        self.assert_no_account(req)
        body = self.body_of(req)
        self.assertEqual((sorted(body), body["v"]), (["totals", "v"], 2))
        self.assertEqual({r["week"] for r in body["totals"]}, {"2026-12-07"}, "only the window's week")
        for s in PLANTED + ["zqacme", "example.com"]:
            self.assertNotIn(s, json.dumps(body))
        self.opener.requests.clear()
        proj = os.path.join(ds.CLAUDE_DIR, "projects")
        shutil.rmtree(proj, ignore_errors=True)
        shutil.copytree(FIXTURE, proj)
        rc, out, err = self.run_cmd(ds.command_table()["time"], ["study", "--yes"])
        self.assertEqual(rc, 0, out + err)
        req = self.one_call()
        self.assert_no_account(req)
        self.assertEqual(self.body_of(req)["v"], 2)

    def test_logs_without_a_flag_still_only_previews(self):
        self.now(local(2026, 12, 16, 12))
        rc, out, err = self.command(["--logs", self.logs])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent(), [])
        self.assertIn("Nothing has been sent", out)


class P6Refusals(X1Base):
    def test_404_says_not_on_yet_and_429_says_try_later_each_after_one_call_and_exit_1(self):
        for status, line in ((404, NOT_ON), (429, TOO_MANY)):
            self.opener.requests.clear()
            self.opener.answer = status
            rc, out, err = self.command(["--yes"])
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(len(self.sent()), 1, "one call, no retry")
            self.assertIn(line, out)
            self.assertNotIn(ds.SAVINGS_SENT_LINE, out)


# --- P7 and P8: the extractor's own byte cap must not cut the window --------------------------------------------------

def make_logs(root, per_day):
    """Session logs under root/projects: {(y, m, d): number of Read calls} at local noon, 4 files a day. Plain string
    formatting (fast); every value made up. Each call is one tool_use and one tool_result, about 280 bytes of extractor CSV."""
    proj = os.path.join(root, "projects", "-home-zqmade-work")
    os.makedirs(proj, exist_ok=True)
    n = 0
    for day, calls in per_day.items():
        t0 = time.mktime((day[0], day[1], day[2], 12, 0, 0, 0, 0, -1))
        files, made = 4, 0
        for fi in range(files):
            sid = f"0b7d3c1e-1111-4222-8333-{day[1]:02d}{day[2]:02d}{fi:08d}"
            count = calls // files if fi < files - 1 else calls - made
            out = []
            for i in range(count):
                n += 1
                t = t0 + fi * 3600 + i * 0.05
                out.append('{"type":"assistant","timestamp":"%s","sessionId":"%s","uuid":"a%d","message":{"id":"m%d","model":"claude-opus-5-5",'
                           '"usage":{"input_tokens":10,"output_tokens":5},"content":[{"type":"tool_use","id":"t%d","name":"Read","input":{"file_path":"/x"}}]}}'
                           % (iso(t), sid, n, n, n))
                out.append('{"type":"user","timestamp":"%s","sessionId":"%s","uuid":"u%d","message":{"content":[{"type":"tool_result","tool_use_id":"t%d","content":"ok"}]}}'
                           % (iso(t + 0.02), sid, n, n))
            made += count
            os.makedirs(os.path.join(proj, sid, "subagents"), exist_ok=True)  # XLI-1457b: a subagent file is one run
            with open(os.path.join(proj, sid, "subagents", "agent-zq%d.jsonl" % fi), "w") as f:
                f.write("\n".join(out) + "\n")


class P7ALargeHistoryKeepsTheWholeWeek(X1Base):
    NOW = local(2026, 12, 23, 12)  # a Wednesday: the last full week is Mon 2026-12-14 .. Sun 12-20
    WINDOW_DAY_CALLS = 5400

    def tearDown(self):
        shutil.rmtree(getattr(self, "big", ""), ignore_errors=True)
        super().tearDown()

    def test_a_70_mb_history_sends_all_7_days_of_the_window_and_only_that_week(self):
        self.big = os.path.join(harness.tmpdir(self, prefix="big-"), "logs")
        per_day = {}
        for d in range(10, 14):
            per_day[(2026, 12, d)] = 1800  # before the window
        for d in range(14, 21):
            per_day[(2026, 12, d)] = self.WINDOW_DAY_CALLS  # the window, 7 days
        for d in range(21, 24):
            per_day[(2026, 12, d)] = 68000  # after it, the newest days: the extractor's 60 MB cap keeps these first
        make_logs(self.big, per_day)
        self.assertNotIn("STUDY_EXTRACT_CAP_BYTES", os.environ)
        self.now(self.NOW)
        rc, out, err = self.command(["--logs", os.path.join(self.big, "projects"), "--yes"])
        self.assertEqual(rc, 0, out + err)
        req = self.one_call()
        self.assert_no_account(req)
        totals = self.body_of(req)["totals"]
        self.assertEqual({r["week"] for r in totals}, {"2026-12-14"}, "only the window's week")
        tools = sum(r["count"] for r in totals if r["event"] == "tool")
        self.assertEqual(tools, 7 * self.WINDOW_DAY_CALLS, "all 7 days of the window were read, none cut by the byte cap")
        self.assertNotIn(TOO_LARGE, out)


class P7BTheChildGetsTheWindowAndTheCap(X1Base):
    def test_the_extractor_runs_with_since_the_window_first_day_and_a_2_gib_cap_in_its_own_environment_only(self):
        note = os.path.join(harness.tmpdir(self, prefix="note-"), "argv.json")
        script = ("import json, os, sys\n"
                  f"json.dump({{'argv': sys.argv[1:], 'cap': os.environ.get('STUDY_EXTRACT_CAP_BYTES')}}, open({note!r}, 'w'))\n"
                  "sys.exit(1)\n")
        path = os.path.join(harness.tmpdir(self, prefix="fake-ex-", dir=harness.ROOT), "study_extract.py")
        with open(path, "w") as f:
            f.write(script)
        old = ds.STUDY_EXTRACT
        self.addCleanup(setattr, ds, "STUDY_EXTRACT", old)
        ds.STUDY_EXTRACT = path
        self.now(local(2026, 12, 23, 12))
        self.command(["--logs", self.logs, "--yes"])
        seen = json.load(open(note))
        argv = seen["argv"]
        self.assertIn("--since", argv)
        self.assertEqual(argv[argv.index("--since") + 1], "2026-12-14", "the Monday of the last full week")
        self.assertEqual(getattr(ds, "STUDY_TOTALS_CAP", None), GIB2)
        self.assertEqual(seen["cap"], str(GIB2))
        self.assertNotIn("STUDY_EXTRACT_CAP_BYTES", os.environ, "the parent's own environment is untouched")


class P8ATrimmedReadIsNotSent(X1Base):
    def test_when_the_extractor_still_trims_nothing_is_sent_and_the_line_says_so(self):
        big = os.path.join(harness.tmpdir(self, prefix="trim-"), "logs")
        per_day = {(2026, 12, d): 1500 for d in range(14, 21)}
        make_logs(big, per_day)
        self.old_cap = getattr(ds, "STUDY_TOTALS_CAP", None)
        ds.STUDY_TOTALS_CAP = 700_000  # a few days fit, not the week: the extractor says "Your file starts at"
        self.addCleanup(lambda: setattr(ds, "STUDY_TOTALS_CAP", self.old_cap) if self.old_cap is not None else delattr(ds, "STUDY_TOTALS_CAP"))
        self.now(local(2026, 12, 23, 12))
        rc, out, err = self.command(["--logs", os.path.join(big, "projects"), "--yes"])
        self.assertEqual(self.sent(), [], "a cut-off week is never sent")
        self.assertEqual(rc, 1, out + err)
        self.assertIn(TOO_LARGE, out)


if __name__ == "__main__":
    unittest.main()
