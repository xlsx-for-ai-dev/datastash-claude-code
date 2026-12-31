#!/usr/bin/env python3
"""Offline tests for XLI-1457b (plan ops/plans/xli-1457b-plan.md, Opus PASS 226f7762, plugin tests T1-T8; EPM 88207 and 88220):
`dds savings` counts whole helper runs, not tool calls, and reports benefits.

The unit (EPM 88207): one subagent transcript (a subagents/*.jsonl file) is one run, from its first record to its last; the
main session is no run and adds nothing. A run's kind comes from the (tool, program) pair that holds the most minutes in it
(ties to the pair seen first); a run with no tool call is not counted; only runs that START in the last full local week count.
The body is v 2: the old row keys plus `runs` (a whole number >= 1), the same allow-list, no file name or run id.
Display words: orient "plan and research", coordinate "hand-off", check state "status check"; build, test, review, ship as named.
The printed report is benefit-only (no fix, redo, retry, retries, error, errors, failed, wasted, slow, estimate) and says
"not measured yet" for hours the server has not measured. Every value is made up. No network, no key; under test/harness.py.
Run: python3 -m pytest -q test/test_xli1457_runs.py"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402
import test_savings_part as sp  # noqa: E402  (shared row rules; a module, so its tests are not collected twice)

Needs, SAVINGS_PATH, iso = sp.Needs, sp.SAVINGS_PATH, sp.iso

os.environ["TZ"] = "America/Chicago"
time.tzset()

BANNED = re.compile(r"\b(fix|fixes|redo|retry|retries|error|errors|failed|wasted|slow|estimate)\b", re.I)
PROJ = "-home-zqmade-work"
SESSION = "0b7d3c1e-1111-4222-8333-444455556601"
SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"
PLANTED = ["PLANTPROMPT", "PLANTRESULT", "zqmade", "zq.made", "zqagent", "example.com", "notes.txt", ".jsonl", "0b7d3c1e",
           "agent-", "subagents", "-home-zqmade-work", "/home/"]
NO_HISTORY = "No helper runs found last week. Run it again after your helpers have worked."
NOT_MEASURED_LINE = ("Time datastash gives back: not measured yet. We only quote runs we have measured on our own helpers.")
UPDATING = "The savings report is being updated. Try again later."
REPLY2 = {"title": "savings report", "runs_per_week": 13,
          "top3": [{"kind": "build", "runs_per_week": 6}, {"kind": "review", "runs_per_week": 4},
                   {"kind": "orient", "runs_per_week": 3}],
          "dds_hours": 2.1, "pt_hours": 0.9, "compare_line": "On our own helpers, a whole run took 38% less time with datastash.",
          "next_step": "Your next build can start from the saved plan and files."}
REPLY2_NOT = {"title": "savings report", "runs_per_week": 10,
              "top3": [{"kind": "build", "runs_per_week": 6}, {"kind": "check state", "runs_per_week": 3},
                       {"kind": "coordinate", "runs_per_week": 1}],
              "dds_hours": "not measured yet", "pt_hours": "not measured yet",
              "compare_line": "Our own helpers' before and after for these kinds: not measured yet.",
              "next_step": "Your next build can start from the saved plan and files."}

EDIT = ("Edit", {"file_path": "/home/zqmade/private/notes.txt", "old_string": "PLANTPROMPT", "new_string": "x"})
GIT = ("Bash", {"command": "git status /home/zqmade/private"})
NPM = ("Bash", {"command": "npm test -- zq.made@example.com"})
GH = ("Bash", {"command": "gh pr view 7"})
READ = ("Read", {"file_path": "/home/zqmade/private/notes.txt"})
GREP = ("Grep", {"pattern": "PLANTPROMPT"})


def week_start(offset_weeks=0):
    """Monday 00:00 local of the last full week (offset 0), the one before (-1) or this week (+1)."""
    today = datetime.fromtimestamp(time.time()).replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=today.weekday()) + timedelta(weeks=offset_weeks - 1)).timestamp()


class RunsBase(Base, Needs):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.reply = dict(REPLY2)
        self.status = 200
        self.no_http = False

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if self.no_http:
                self.sent.append((method, path, "REFUSED", body))
                raise AssertionError("an HTTP call was made")
            self.sent.append((method, path, key, body))
            if self.status != 200:
                raise ds.ApiError(self.status, {"error": "not_content_free", "field": "v"})
            return 200, "application/json", json.dumps(self.reply)
        ds.http = fake_http
        self.mon = week_start(0)
        self.last_monday = datetime.fromtimestamp(self.mon).strftime("%Y-%m-%d")
        self.n = 0
        # a fresh Claude Code folder per test: nothing leaks from one test to the next
        self._claude_dir = ds.CLAUDE_DIR
        ds.CLAUDE_DIR = harness.tmpdir(self, prefix="claude-")
        self.root = os.path.join(ds.CLAUDE_DIR, "projects")
        os.makedirs(self.root)

    def tearDown(self):
        ds.CLAUDE_DIR = self._claude_dir
        super().tearDown()

    # --- fixtures ------------------------------------------------------------------------------------------------
    def records(self, tag, t0, calls):
        """Back-to-back tool calls from t0: calls is [(tool_spec, seconds, model)] (model default sonnet)."""
        out, t = [], t0
        for i, c in enumerate(calls):
            (name, inp), secs = c[0], c[1]
            model = c[2] if len(c) > 2 else SONNET
            tid = f"toolu_{tag}_{i}"
            out.append({"type": "assistant", "timestamp": iso(t), "sessionId": SESSION, "uuid": f"a-{tag}-{i}",
                        "message": {"id": f"msg_{tag}_{i}", "model": model, "usage": {"input_tokens": 10, "output_tokens": 5},
                                    "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
            t += secs
            out.append({"type": "user", "timestamp": iso(t), "sessionId": SESSION, "uuid": f"u-{tag}-{i}",
                        "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "PLANTRESULT",
                                                 **({"is_error": True} if len(c) > 3 and c[3] else {})}]}})
        return out, t

    def write(self, rel, recs, base=None):
        path = os.path.join(base or self.root, PROJ, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in recs))
        end = _epoch(recs[-1]["timestamp"]) if recs else time.time()
        os.utime(path, (end + 1, end + 1))
        return path

    def run_file(self, calls, t0=None, base=None, name=None):
        """One helper run: a subagent transcript of back-to-back calls starting at t0 (default Tuesday of last week)."""
        self.n += 1
        t0 = t0 if t0 is not None else self.mon + 86400 + 10 * 3600 + self.n * 7200
        recs, end = self.records(f"s{self.n}", t0, calls)
        self.write(os.path.join(SESSION, "subagents", f"agent-{name or 'zqagent' + str(self.n)}.jsonl"), recs, base)
        return end

    def main_session(self, calls, t0=None, base=None):
        recs, end = self.records("main", t0 if t0 is not None else self.mon + 2 * 86400 + 9 * 3600, calls)
        self.write(SESSION + ".jsonl", recs, base)
        return end

    # --- running -------------------------------------------------------------------------------------------------
    def savings(self, args, stdin=None):
        return self.run_cmd(self.part("cmd_savings"), args, stdin=stdin)

    def posts(self):
        return [c for c in self.sent if c[1] == SAVINGS_PATH]

    def body(self, args=("--yes",)):
        rc, out, err = self.savings(list(args))
        self.assertEqual(rc, 0, out + err)
        calls = self.posts()
        self.assertEqual(len(calls), 1, self.sent)
        b = calls[0][3]
        return json.loads(b) if isinstance(b, (bytes, str)) else b

    def assert_v2(self, body):
        self.assertEqual(sorted(body), ["totals", "v"])
        self.assertEqual(body["v"], 2)
        self.assertTrue(body["totals"])
        for r in body["totals"]:
            self.assertIsInstance(r.get("runs"), int, r)
            self.assertNotIsInstance(r.get("runs"), bool)
            self.assertGreaterEqual(r.get("runs", 0), 1, r)
        self.assert_allowed([{k: v for k, v in r.items() if k != "runs"} for r in body["totals"]])

    def assert_allowed(self, totals):
        for r in totals:
            self.assertEqual(sorted(r), sp.ROW_KEYS, r)
        self.assertEqual({r["week"] for r in totals}, {self.last_monday})

    @staticmethod
    def by_pair(body):
        """Runs by (tool, program). The extractor emits only a family name ("sonnet") for the model, so the two paths are
        matched on the pair, and on the family only where both name one (never on the full claude-* id)."""
        out = {}
        for r in body["totals"]:
            k = (r["tool"], r["program"])
            out[k] = out.get(k, 0) + r.get("runs", 0)
        return out


def _epoch(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=__import__("datetime").timezone.utc).timestamp()


class T1CountedFromTranscripts(RunsBase):
    def test_two_subagent_files_and_a_main_session_give_a_v2_body_of_two_runs(self):
        self.run_file([(EDIT, 120), (GIT, 60)])
        self.run_file([(READ, 90)])
        self.main_session([(GREP, 300), (GREP, 300)])  # the person's own work: no run, no row
        body = self.body()
        self.assert_v2(body)
        self.assertEqual(sum(r.get("runs", 0) for r in body["totals"]), 2)

    def test_the_main_session_adds_none_and_its_tools_are_not_reported(self):
        self.run_file([(EDIT, 120)])
        self.main_session([(GREP, 600), (("Write", {"file_path": "/home/zqmade/x"}), 600)])
        body = self.body()
        self.assertEqual(sum(r.get("runs", 0) for r in body["totals"]), 1)
        self.assertEqual({r["tool"] for r in body["totals"]}, {"Edit"})

    def test_one_run_is_counted_once_however_many_calls_it_holds(self):
        self.run_file([(EDIT, 30)] * 6 + [(READ, 30)] * 4)
        self.assertEqual(sum(r.get("runs", 0) for r in self.body()["totals"]), 1)

    def test_two_runs_of_one_pair_are_one_row_with_runs_2_and_summed_minutes(self):
        self.run_file([(EDIT, 120)])
        self.run_file([(EDIT, 180)])
        body = self.body()
        self.assert_v2(body)
        rows = [r for r in body["totals"] if r["tool"] == "Edit"]
        self.assertEqual(len(rows), 1, body)
        self.assertEqual(rows[0].get("runs"), 2)
        self.assertAlmostEqual(rows[0]["minutes"], 5.0, delta=0.1)

    def test_v2_is_additive_the_old_twelve_keys_are_all_still_there(self):
        self.run_file([(EDIT, 120), (GIT, 60)])
        for r in self.body()["totals"]:
            self.assertEqual(sorted(r), sorted(sp.ROW_KEYS + ["runs"]))


class T2TheKind(RunsBase):
    def one_row(self, calls):
        self.run_file(calls)
        body = self.body()
        self.assert_v2(body)
        self.assertEqual(len(body["totals"]), 1, body)
        self.assertEqual(body["totals"][0].get("runs"), 1)
        return body["totals"][0]

    def test_the_pair_with_the_most_minutes_picks_the_kind_edit_is_build(self):
        r = self.one_row([(EDIT, 180), (GIT, 60)])  # 3 Edit minutes, 1 Bash git minute
        self.assertEqual((r["tool"], r["program"]), ("Edit", None))
        self.assertAlmostEqual(r["minutes"], 4.0, delta=0.1)  # the run's last record minus its first

    def test_it_is_minutes_not_order_git_after_a_short_edit_is_ship(self):
        r = self.one_row([(EDIT, 60), (GIT, 180)])
        self.assertEqual((r["tool"], r["program"]), ("Bash", "git"))

    def test_a_tie_goes_to_the_pair_seen_first(self):
        r = self.one_row([(EDIT, 120), (GIT, 120)])
        self.assertEqual(r["tool"], "Edit")

    def test_the_other_order_of_the_same_tie_takes_git(self):
        r = self.one_row([(GIT, 120), (EDIT, 120)])
        self.assertEqual((r["tool"], r["program"]), ("Bash", "git"))

    def test_the_pair_is_tool_and_program_two_programs_of_bash_do_not_merge(self):
        r = self.one_row([(NPM, 100), (GIT, 70), (GH, 70)])  # git + gh = 140 > npm 100, but they are different pairs
        self.assertEqual((r["tool"], r["program"]), ("Bash", "npm"))

    def test_the_model_is_the_runs_most_used_claude_id(self):
        r = self.one_row([(EDIT, 100, SONNET), (EDIT, 100, SONNET), (EDIT, 100, OPUS)])
        self.assertEqual(r["model"], SONNET)

    def test_a_run_with_no_tool_call_is_not_counted(self):
        self.n += 1
        recs = [{"type": "assistant", "timestamp": iso(self.mon + 90000), "sessionId": SESSION,
                 "message": {"id": "msg_t", "model": SONNET, "usage": {"input_tokens": 5, "output_tokens": 5},
                             "content": [{"type": "text", "text": "PLANTANSWER"}]}}]
        self.write(os.path.join(SESSION, "subagents", "agent-zqagent-text.jsonl"), recs)
        self.run_file([(READ, 60)])
        self.assertEqual(sum(r.get("runs", 0) for r in self.body()["totals"]), 1)


class T3TheWeek(RunsBase):
    def test_only_runs_that_start_in_the_last_full_week_count_and_one_that_crosses_the_end_counts_once(self):
        mon = self.mon
        self.run_file([(EDIT, 600)], t0=mon + 86400 + 36000)                       # Tuesday of the week: counted
        self.run_file([(READ, 1800)], t0=mon + 7 * 86400 - 600)                    # starts Sunday 23:50, ends Monday: counted once
        self.run_file([(("Glob", {"pattern": "*"}), 1800)], t0=mon - 600)          # starts the Sunday before: not counted
        self.run_file([(("Write", {"file_path": "/home/zqmade/x"}), 600)], t0=mon + 7 * 86400 + 3600)  # this week: not counted
        body = self.body()
        self.assert_v2(body)
        self.assertEqual({r["tool"] for r in body["totals"]}, {"Edit", "Read"})
        self.assertEqual(sum(r.get("runs", 0) for r in body["totals"]), 2)

    def test_runs_of_a_week_before_only_leave_nothing_to_send(self):
        self.run_file([(EDIT, 600)], t0=self.mon - 3 * 86400)
        self.no_http = True
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [])
        self.assertIn(NO_HISTORY, out)


class T4TheLogsPath(RunsBase):
    def logs_dir(self):
        d = os.path.join(harness.tmpdir(self, prefix="logs-"), "projects")
        os.makedirs(d)
        return d

    def test_logs_dir_and_time_study_give_the_same_run_rows_as_the_bare_command(self):
        # the same two runs and one main session, under this computer's folder and under a given logs folder
        other = self.logs_dir()
        for base in (None, other):
            self.n = 0
            self.run_file([(EDIT, 180), (GIT, 60)], base=base, name="zqagent1")
            self.run_file([(GH, 120)], base=base, name="zqagent2")
            self.main_session([(GREP, 300)], base=base)
        bare = self.body()
        self.assert_v2(bare)
        want = {k: v for k, v in self.by_pair(bare).items()}
        self.assertEqual(sum(want.values()), 2)
        for label, run in (("--logs", lambda: self.savings(["--logs", other, "--yes"])),
                           ("time study", lambda: self.run_cmd(ds.command_table()["time"], ["study", "--yes"]))):
            self.sent.clear()
            rc, out, err = run()
            self.assertEqual(rc, 0, label + out + err)
            calls = self.posts()
            self.assertEqual(len(calls), 1, (label, self.sent))
            b = calls[0][3]
            b = json.loads(b) if isinstance(b, (bytes, str)) else b
            self.assert_v2(b)
            self.assertEqual(self.by_pair(b), want, label)
            self.assertNotIn(("Grep", None), self.by_pair(b), label + ": the main session is no run")

    def test_logs_preview_without_yes_sends_nothing_and_shows_v2_rows(self):
        other = self.logs_dir()
        self.run_file([(EDIT, 180)], base=other)
        self.no_http = True
        rc, out, err = self.savings(["--logs", other, "--show"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [])
        self.assertIn('"runs"', out)


class T5ContentFree(RunsBase):
    def check(self, body):
        text = json.dumps(body)
        for s in PLANTED:
            self.assertNotIn(s, text)
        self.assertNotRegex(text, r"[0-9a-f]{8}-[0-9a-f]{4}-", "no session or run id")
        self.assertNotRegex(text, r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])", "no salted key")
        self.assertNotRegex(text, r"agent[-_]", "no file name")

    def test_planted_text_paths_names_and_run_ids_are_in_none_of_the_sent_bytes(self):
        self.run_file([(EDIT, 180), (GIT, 60), (NPM, 30)], name="zqagent-777")
        self.run_file([(READ, 120)])
        self.main_session([(GREP, 100)])
        self.assert_v2(self.body())
        self.check(self.posts()[0][3] if isinstance(self.posts()[0][3], dict) else json.loads(self.posts()[0][3]))

    def test_the_logs_path_sends_none_either(self):
        d = os.path.join(harness.tmpdir(self, prefix="logs-"), "projects")
        os.makedirs(d)
        self.run_file([(EDIT, 180), (GIT, 60)], base=d, name="zqagent-888")
        rc, out, err = self.savings(["--logs", d, "--yes"])
        self.assertEqual(rc, 0, out + err)
        b = self.posts()[0][3]
        b = json.loads(b) if isinstance(b, (bytes, str)) else b
        self.assert_v2(b)
        self.check(b)
        for s in PLANTED + ["zqagent"]:
            self.assertNotIn(s, out + err)


class T6NoHistory(RunsBase):
    def test_a_main_session_alone_has_no_runs_so_the_line_prints_nothing_is_sent_and_it_exits_0(self):
        self.main_session([(EDIT, 300), (GIT, 300)])
        self.no_http = True
        for args, stdin in ((["--yes"], None), (["--show"], None), ([], "y\n"), ([], "")):
            self.sent.clear()
            rc, out, err = self.savings(args, stdin=stdin)
            self.assertEqual(rc, 0, (args, out, err))
            self.assertEqual(self.sent, [], args)
            self.assertIn(NO_HISTORY, out, args)

    def test_no_transcripts_at_all_is_the_same_line(self):
        self.no_http = True
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [])
        self.assertIn(NO_HISTORY, out)

    def test_with_runs_show_sends_nothing_a_no_sends_nothing_and_a_y_sends_one_v2_post(self):
        self.run_file([(EDIT, 180)])
        self.no_http = True
        rc, out, err = self.savings(["--show"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [])
        self.assertEqual(json.loads(out)["v"], 2)
        for stdin in ("n\n", "\n", ""):
            rc, out, err = self.savings([], stdin=stdin)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(self.sent, [])
            self.assertIn("Nothing was sent.", out)
        self.no_http = False
        rc, out, err = self.savings([], stdin="y\n")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.posts()), 1)
        b = self.posts()[0][3]
        self.assertEqual((json.loads(b) if isinstance(b, (bytes, str)) else b)["v"], 2)
        self.assertIn(ds.SAVINGS_PROMPT, out)


class T7BenefitsOnly(RunsBase):
    def test_a_report_for_runs_that_had_errors_prints_no_banned_word_and_the_display_words(self):
        self.run_file([(EDIT, 180, SONNET, True), (EDIT, 60, SONNET, True), (GIT, 30, SONNET, True)])
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertNotRegex(out + err, BANNED)
        self.assertIn("Last week your helpers did 13 runs: 6 build, 4 review, 3 plan and research", out)
        self.assertNotIn("orient", out)
        self.assertIn("Time datastash gives back on runs like these: about 2.1 hours a week.", out)
        self.assertIn("Time process tracking gives back: about 0.9 hours a week.", out)
        self.assertIn(REPLY2["compare_line"], out)
        self.assertIn(REPLY2["next_step"], out)
        self.assertNotIn("h a week", out)  # the old per-call lines are gone

    def test_the_other_kinds_use_their_display_words(self):
        self.run_file([(EDIT, 60)])
        self.reply = dict(REPLY2_NOT)
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("10 runs: 6 build, 3 status check, 1 hand-off", out)
        for raw in ("check state", "coordinate"):
            self.assertNotIn(raw, out)

    def test_every_plugin_line_about_savings_is_free_of_banned_words_and_names_helper_runs(self):
        self.part("cmd_savings")
        texts = {k: v for k, v in vars(ds).items() if re.match(r"(SAVINGS|STUDY)_", k) and isinstance(v, str)}
        self.assertTrue(texts)
        for k, v in texts.items():
            self.assertNotRegex(v, BANNED, k)
        self.assertIn("helper runs", ds.SAVINGS_USAGE)
        self.assertIn("helper runs", ds.SAVINGS_SENT_LINE)
        self.assertEqual(ds.SAVINGS_PROMPT, "Send these counts to datastash? Nothing is kept. y/N")
        rc, out, err = self.run_cmd(ds.cmd_savings, ["--help"])
        self.assertNotRegex(out + err, BANNED)

    def test_the_preview_a_person_reads_before_sending_says_runs_not_tool_calls(self):
        self.run_file([(EDIT, 180)])
        self.no_http = True
        rc, out, err = self.savings([], stdin="n\n")
        self.assertEqual(rc, 0, out + err)
        self.assertIn('"runs"', out)


class T8NotMeasured(RunsBase):
    def test_not_measured_hours_print_the_not_measured_line_and_never_a_number(self):
        self.run_file([(EDIT, 180)])
        self.reply = dict(REPLY2_NOT)
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertIn(NOT_MEASURED_LINE, out)
        self.assertNotRegex(out, r"\d+(\.\d+)? hours a week")
        self.assertNotRegex(out, r"\d\s*%")
        self.assertNotIn("about", out)
        self.assertNotRegex(out + err, BANNED)

    def test_no_percent_is_printed_while_the_server_says_not_measured(self):
        self.run_file([(EDIT, 180)])
        self.reply = dict(REPLY2_NOT, compare_line="Our own helpers' before and after for these kinds: not measured yet.")
        rc, out, err = self.savings(["--yes"])
        self.assertNotRegex(out, r"\d\s*%")

    def test_an_old_server_that_refuses_v2_prints_the_updating_line_after_one_call(self):
        self.run_file([(EDIT, 180)])
        self.status = 400
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(len(self.posts()), 1)
        self.assertIn(UPDATING, out)
        self.assertNotIn("HTTP 400", out)

    def test_x1_lines_for_404_and_429_stay(self):
        self.run_file([(EDIT, 180)])
        for status, line in ((404, ds.SAVINGS_NOT_ON), (429, ds.SAVINGS_TOO_MANY)):
            self.sent.clear()
            self.status = status
            rc, out, err = self.savings(["--yes"])
            self.assertEqual(rc, 1, out + err)
            self.assertIn(line, out)
            self.assertEqual(len(self.posts()), 1)


class NextStepNeedsNoSave(RunsBase):
    """EPM 88220: a next_step line is printed as the server gave it, and the plugin never adds a gain of its own."""

    def test_the_plugin_adds_no_automatic_gain_claim_around_the_servers_line(self):
        self.run_file([(EDIT, 180)])
        self.reply = dict(REPLY2, next_step="Your next build can start from the saved plan and files.")
        rc, out, err = self.savings(["--yes"])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("can start from", out)
        self.assertNotRegex(out, r"(?i)\b(automatic(ally)?|always|guarantee[sd]?)\b")


if __name__ == "__main__":
    unittest.main()
