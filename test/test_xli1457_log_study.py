#!/usr/bin/env python3
"""Offline tests for XLI-1457 Part P (plan ops/plans/XLI-1457-plan.md, Part P tests 1-6, D1, D2, D5, D6; PM build notes
F3 and EPM 83639): `dds savings --logs DIR [--yes]` and its alias `dds time study`.

The plugin runs EPM's pinned extractor (Part E: senoff/bin-instruments study-extract.py at a87666754c77, XLS-13561),
vendored as plugins/datastash/scripts/study_extract.py, on an agent's own Claude Code logs. Its CLI is
    study-extract.py --logs DIR --out CSV
and its CSV starts with the line `#header-version=1`, then the 47 column names. The plugin checks that line and refuses
any other version. It collapses the rows into the XLI-1432 total rows (exactly ROW_KEYS, the same value rules), prints
what it would send and "Nothing has been sent", and sends one POST /api/v1/agent/savings only with --yes. The sent line
prints only after a 200. The extractor's own output never reaches the screen, and its temp CSV is deleted (F3).

The names the build adds (the test's interface):
  ds.STUDY_EXTRACT                 the vendored extractor's path (the plugin runs it as sys.executable -I PATH ...)
  ds.STUDY_EXTRACT_COMMIT          the bin-instruments commit it is copied from (starts a87666754c77)
  ds.STUDY_EXTRACT_HEADER_VERSION  the header version the plugin accepts (1)
  ds.cmd_savings(["--logs", DIR] [+ ["--yes"]])  and  ds.command_table()["time"](["study"] [+ ["--yes"]])
`dds time study` is typed as `datastash time study`: main() runs table["time"] with args ["study"].
Part S (steps_cut, dds_steps, pt_steps) is on hold (EPM 83872): nothing here needs those keys.
Every value is made up. No network, no key; under test/harness.py. The fixture logs are test/fixtures/xli1457_logs.
Run: python3 -m pytest -q test/test_xli1457_log_study.py"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network)
from test_status import Base, ds  # noqa: E402
import test_savings_part as sp  # noqa: E402  (the shared row and value rules; a module, so its tests are not collected twice)

Needs, REPLY, SAVINGS_PATH = sp.Needs, sp.REPLY, sp.SAVINGS_PATH

os.environ["TZ"] = "America/Chicago"
time.tzset()

ROOT = os.path.dirname(HERE)
VENDORED = os.path.join(ROOT, "plugins", "datastash", "scripts", "study_extract.py")
PIN_SHA256 = "780603bb7b64b3872369ba4bbaac036bede467ae7940631f7e5e5c1e4d627413"  # study-extract.py at a87666754c77
PIN_COMMIT = "a87666754c77"
FIXTURE = os.path.join(HERE, "fixtures", "xli1457_logs")
# two made-up sessions, Wed 2026-12-02 and Wed 2026-12-09 18:00Z: two local (Chicago) ISO weeks
WEEKS = {"2026-12-07"}  # XLI-1457 X1: only the window's week (the last full week at NOW) is read and sent
NOW = sp.local(2026, 12, 16, 12)  # a Wednesday: the last full week is Mon 2026-12-07 .. Sun 12-13
# made-up values planted in the fixture logs: none may leave the computer or reach the screen
PLANTED = ["PLANTPROMPT", "PLANTRESULT", "PLANTANSWER", "zqmade", "zq.made", "example.com", "zqbox", "zqacme",
           "/home/", "notes.txt", ".jsonl", "0b7d3c1e", "-home-zqmade-work"]
# what the extractor itself prints: never shown by the plugin
EXTRACTOR_SAYS = ["SELF-TEST PASS", "This file holds numbers only", "Wrote file", "Columns (47)"]
SALTED = re.compile(r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])")


class Base1457(Base, Needs):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.fail_post = None
        self.no_http = False
        reply = dict(REPLY)

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if self.no_http:
                self.sent.append((method, path, "REFUSED", body))
                raise AssertionError("an HTTP call was made before the person's yes")
            self.sent.append((method, path, key, body))
            if self.fail_post is not None and path == SAVINGS_PATH:
                raise self.fail_post
            return 200, "application/json", json.dumps(reply)
        ds.http = fake_http
        self.logs = os.path.join(harness.tmpdir(self, prefix="logs-"), "projects")
        shutil.copytree(FIXTURE, self.logs)
        # a fresh temp folder and working folder: after a run, the extractor's CSV must be gone (F3)
        self.tmp = harness.tmpdir(self, prefix="study-tmp-")
        self.cwd = harness.tmpdir(self, prefix="study-cwd-")
        self.old = (tempfile.tempdir, os.environ.get("TMPDIR"), os.getcwd())
        tempfile.tempdir = self.tmp
        os.environ["TMPDIR"] = self.tmp
        os.chdir(self.cwd)
        self.saved_extract = getattr(ds, "STUDY_EXTRACT", None)
        self.real_time = ds.time
        self.at_now()

    def at_now(self):
        """The plugin's clock reads NOW, so the log study's window is the week of 2026-12-07."""
        class Clock:
            def __getattr__(self, name):
                return getattr(time, name)

            @staticmethod
            def time():
                return NOW
        ds.time = Clock()

    def tearDown(self):
        ds.time = self.real_time
        tempfile.tempdir, tmpdir_env, cwd = self.old
        os.environ["TMPDIR"] = tmpdir_env or harness.ROOT
        os.chdir(cwd)
        if self.saved_extract is not None:
            ds.STUDY_EXTRACT = self.saved_extract
        super().tearDown()

    def posts(self):
        return [c for c in self.sent if c[1] == SAVINGS_PATH]

    def body_of(self, call):
        body = call[3]
        return json.loads(body) if isinstance(body, (bytes, str)) else body

    def study(self, args):
        cmd = self.part("cmd_savings")
        return self.run_cmd(cmd, args)

    def no_leftovers(self):
        self.assertEqual(sorted(os.listdir(self.tmp)), [], "the extractor's temp CSV is deleted (F3)")
        self.assertEqual(sorted(os.listdir(self.cwd)), [], "nothing is written in the working folder")

    def fake_extractor(self, script):
        """A stand-in for the vendored extractor (same CLI: --logs DIR --out CSV), for the failure paths."""
        self.assertTrue(hasattr(ds, "STUDY_EXTRACT"), "ds.STUDY_EXTRACT (the vendored extractor's path) is not built")
        path = os.path.join(harness.tmpdir(self, prefix="fake-ex-", dir=harness.ROOT), "study_extract.py")
        with open(path, "w") as f:
            f.write(script)
        ds.STUDY_EXTRACT = path
        return path


FAKE_HEAD = r'''import sys
a = sys.argv[1:]
out = a[a.index("--out") + 1] if "--out" in a else "study.csv"
print("PLANTSTDOUT zq.made@example.com /home/zqmade/private")
'''


class ThePin(Base1457):  # test 1 (and EPM 83639: pin E's sha, its CLI and the header version)
    def test_the_vendored_extractor_is_the_pinned_copy_of_part_e(self):
        self.assertTrue(os.path.isfile(VENDORED), "plugins/datastash/scripts/study_extract.py (the vendored copy)")
        with open(VENDORED, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), PIN_SHA256,
                             "the copy is byte for byte study-extract.py at bin-instruments a87666754c77")
        self.assertEqual(os.path.realpath(getattr(ds, "STUDY_EXTRACT", "")), os.path.realpath(VENDORED))
        self.assertTrue(str(getattr(ds, "STUDY_EXTRACT_COMMIT", "")).startswith(PIN_COMMIT),
                        "ds.STUDY_EXTRACT_COMMIT names the bin-instruments commit")
        self.assertEqual(getattr(ds, "STUDY_EXTRACT_HEADER_VERSION", None), 1)

    def test_the_new_code_has_a_study_function_and_no_send_wording_before_a_send(self):
        self.assertTrue(callable(getattr(ds, "savings_study", None)), "ds.savings_study (the dod-check reads it)")
        if os.path.isfile(VENDORED):
            with open(VENDORED) as f:
                self.assertNotIn("Sent file", f.read())


class ThePreview(Base1457):  # test 2 (D5: the log study previews first)
    def test_logs_without_yes_sends_nothing_and_says_so(self):
        self.no_http = True
        rc, out, err = self.study(["--logs", self.logs])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [], "no HTTP call without --yes")
        self.assertIn("Nothing has been sent", out)
        self.assertIn("--yes", out)
        for w in WEEKS:
            self.assertIn(w, out, "the preview names the weeks it would send")
        for s in PLANTED + EXTRACTOR_SAYS:
            self.assertNotIn(s, out + err)
        self.no_leftovers()

    def test_a_missing_folder_is_one_line_and_nothing_runs(self):
        self.no_http = True
        rc, out, err = self.study(["--logs", os.path.join(self.logs, "not-here"), "--yes"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.sent, [])
        self.assertNotIn("Nothing has been sent", out)
        self.assertTrue(out.strip(), "one line says why")
        self.assertNotIn("not-here", out + err, "no path is echoed")
        self.no_leftovers()

    def test_logs_with_no_folder_given_is_the_usage(self):
        self.no_http = True
        rc, out, err = self.study(["--logs"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.sent, [])
        self.assertIn("--logs", out, "the usage names the new flag")


class TheSend(Base1457):  # tests 3 and 4
    def test_yes_sends_one_post_of_allow_listed_totals_from_the_real_extractor(self):
        rc, out, err = self.study(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 0, out + err)
        calls = self.posts()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertEqual(calls[0][0], "POST")
        body = self.body_of(calls[0])
        self.assertEqual(sorted(body), ["totals", "v"])
        self.assertEqual(body["v"], 1)
        self.assertTrue(body["totals"])
        self.assert_allowed(body["totals"])
        self.assertEqual({r["week"] for r in body["totals"]}, WEEKS, "Monday of each row's local time")
        text = json.dumps(body)
        for s in PLANTED:
            self.assertNotIn(s, text)
        self.assertIsNone(SALTED.search(text), "no salted key is sent")
        for w in WEEKS:
            rows = [r for r in body["totals"] if r["week"] == w]
            by = {}
            for r in rows:
                k = (r["event"], r["tool"], r["program"])
                by[k] = by.get(k, 0) + r["count"]
            self.assertEqual(by.get(("tool", "Bash", "git")), 1, (w, by))
            self.assertEqual(by.get(("tool", "Read", None)), 1, (w, by))
            self.assertEqual(by.get(("tool", "mcp", None)), 1, (w, by))
            self.assertEqual(sum(n for (e, _t, _p), n in by.items() if e == "tool"), 3, (w, by))
            self.assertEqual(by.get(("prompt", None, None)), 1, (w, by))
            self.assertTrue(any(e == "msg" for (e, _t, _p) in by), (w, by))
            mcp_errors = sum(r["errors"] for r in rows if r["tool"] == "mcp")
            self.assertEqual(mcp_errors, 1, "the failed MCP call counts one error")
        # the report as given, the sent line only after the 200, never the extractor's own words
        self.assertIn("savings report", out)
        self.assertNotIn("Nothing has been sent", out)
        self.assertRegex(out, r"(?i)\bsent\b")
        self.assertNotRegex(out + err, r"(?i)estimat")
        for s in PLANTED + EXTRACTOR_SAYS:
            self.assertNotIn(s, out + err)
        self.no_leftovers()

    def test_a_failed_post_prints_no_sent_line_and_tries_once(self):
        self.fail_post = ds.ApiError(503, {"error": "busy"})
        rc, out, err = self.study(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(len(self.posts()), 1, "one call, no retry")
        self.assertNotIn(ds.SAVINGS_SENT_LINE, out)
        self.assertNotRegex(out, r"(?i)(totals|they) (were|have been) sent")
        self.assertIn("did not come back", out)
        for s in PLANTED + EXTRACTOR_SAYS:
            self.assertNotIn(s, out + err)
        self.no_leftovers()


class TheFailures(Base1457):  # test 5, the header-version check (EPM 83639) and the extractor's stdout (test 4)
    def test_a_failed_self_test_sends_nothing_and_says_the_study_did_not_run(self):
        self.fake_extractor(FAKE_HEAD + 'print("SELF-TEST FAIL: planted")\nsys.exit(1)\n')
        rc, out, err = self.study(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.posts(), [])
        self.assertIn("the study did not run", out.lower())
        self.assertNotIn("PLANTSTDOUT", out + err)
        self.assertNotIn("SELF-TEST FAIL", out + err)
        self.no_leftovers()

    def test_another_header_version_is_refused_and_nothing_is_sent(self):
        self.fake_extractor(FAKE_HEAD + r'''
with open(out, "w") as f:
    f.write("#header-version=2\nagent,record_type,block_type,ts_ms,tool_name,bash_cmd,is_error\n")
    f.write("dev,assistant,tool_use,1796234420000,Bash,git,\n")
sys.exit(0)
''')
        rc, out, err = self.study(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.posts(), [], "a header version other than 1 is refused")
        self.assertRegex(out, r"(?i)version")
        self.assertNotIn("PLANTSTDOUT", out + err)
        self.no_leftovers()

    def test_no_header_version_line_is_refused(self):
        self.fake_extractor(FAKE_HEAD + r'''
with open(out, "w") as f:
    f.write("agent,record_type,block_type,ts_ms,tool_name,bash_cmd,is_error\n")
    f.write("dev,assistant,tool_use,1796234420000,Bash,git,\n")
sys.exit(0)
''')
        rc, out, err = self.study(["--logs", self.logs, "--yes"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.posts(), [])
        self.no_leftovers()


class TheAlias(Base1457):  # test 6 (D6: dds time study absorbs XLI-1265)
    def put_logs_in_claude_dir(self):
        proj = os.path.join(ds.CLAUDE_DIR, "projects")
        if os.path.isdir(proj):
            os.replace(proj, os.path.join(harness.tmpdir(self, prefix="old-proj-", dir=harness.ROOT), "projects"))
        shutil.copytree(FIXTURE, proj)

    def test_time_study_is_savings_logs_on_this_computers_projects(self):
        table = ds.command_table()
        self.assertIn("time", table, "`datastash time study` runs table['time'] with ['study']")
        self.put_logs_in_claude_dir()
        self.no_http = True
        rc, out, err = self.run_cmd(table["time"], ["study"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.sent, [])
        self.assertIn("Nothing has been sent", out)
        for w in WEEKS:
            self.assertIn(w, out)
        self.no_http = False
        rc, out, err = self.run_cmd(table["time"], ["study", "--yes"])
        self.assertEqual(rc, 0, out + err)
        calls = self.posts()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertEqual({r["week"] for r in self.body_of(calls[0])["totals"]}, WEEKS)
        self.no_leftovers()

    def test_plain_savings_is_unchanged_one_send_of_last_week(self):
        ds.time = self.real_time  # plain savings reads the real last week
        self.put_logs_in_claude_dir()  # these weeks are older than last week: plain savings sends none of them
        rc, out, err = self.run_cmd(ds.cmd_savings, ["--yes"])  # no terminal: only --yes sends
        self.assertEqual(rc, 0, out + err)
        calls = self.posts()
        self.assertEqual(len(calls), 1, self.sent)
        self.assertFalse({r["week"] for r in self.body_of(calls[0])["totals"]} & WEEKS)
        self.assertNotIn("Nothing has been sent", out)


if __name__ == "__main__":
    import unittest
    unittest.main()
