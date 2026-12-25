#!/usr/bin/env python3
"""XLI-1208 (XLI-1183d1b; plan ops/plans/xli-1183-plan.md v8, section 1183d1b and PC; rulings M1, N15 deferred to
XLI-1206): the replay of kept step records. Written blind from the card.
Every `dds step` that reaches dds first posts the kept records (STATE/stepcmd-run-*.json), oldest first. A record whose
code is unspent and unexpired posts with it; an expired code or no code posts as an unreachable row (PC); a record with
no end posts exit_code null; code_spent drops the record; any other refusal keeps it. `dds step --replay` does only this
and lists what is left: exit 0 every kept record accepted (or none kept), 5 some still kept, 3 dds unreachable. The
replay that runs before a step never changes that step's exit.
Only HTTP is faked (ds.http); records are written by the test straight into STATE, shaped like the ones the wrapper keeps
(every clear field incl. expires, plus started, ended, exit_code, output_sha256, pass_word once it has ended).
Assumptions the plan does not fix (named on the card): a record stores `expires` (the clear answer's field) and, once
ended, its `pass_word`; the order is by `started`; a refused or failed post of one record does not stop the next.
Run: python3 -m pytest -q test/test_xli1183d1b_replay.py"""
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1183d1_step as d1  # noqa: E402  (its StepBase fakes the api seam; its own tests are not re-collected)
from test_status import ds  # noqa: E402

ROWS, CLEAR, FEATURES, FACTS, WB = d1.ROWS, d1.CLEAR, d1.FEATURES, d1.FACTS, d1.WB
REPO, SHA, SHA2, ISO, PY = d1.REPO, d1.SHA, d1.SHA2, d1.ISO, d1.PY
FUT = "2099-01-01T00:00:00Z"
PAST = "2020-01-01T00:00:00Z"
FUT_MS = "2099-01-01T00:00:00.000Z"  # what the server's new Date(...).toISOString() writes: always milliseconds
PAST_MS = "2020-01-01T00:00:00.000Z"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
CODE_ENDED = {"coded": ("a1" * 16), "b": ("b2" * 16), "c": ("c3" * 16), "d": ("d4" * 16)}
ALL_CODES = list(CODE_ENDED.values())
CODED_KEYS = {"code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word", "output_sha256", "started", "ended"}
UNREACH_KEYS = (CODED_KEYS - {"code"}) | {"unreachable", "record_id"}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def proc_start(pid):
    """The process start time as the OS reports it: /proc/<pid>/stat field 22 (clock ticks since boot), an int."""
    with open(f"/proc/{pid}/stat") as f:
        return int(f.read().rsplit(")", 1)[1].split()[19])


def js_iso(offset_seconds):
    """Exactly what JS new Date(Date.now() + offset).toISOString() prints: 2026-12-20T17:44:53.004Z."""
    t = time.time() + offset_seconds
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % int((t % 1) * 1000)


def iso_ago(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - seconds))


class ReplayBase(d1.StepBase):
    def setUp(self):
        super().setUp()
        self.verdicts = {}  # card -> "inserted" | ("refused", reason) | ("raise", exception)
        self.post_fn = self.judge
        self.t0 = 1_800_000_000
        p = subprocess.Popen([PY, "-c", "pass"])
        p.wait()
        self.dead_pid = p.pid  # a process that has ended

    def judge(self, body):
        rows = body["rows"] if "rows" in body else [body["row"]]
        res = []
        for i, r in enumerate(rows):
            v = self.verdicts.get(r["cards"][0], "inserted")
            if isinstance(v, tuple) and v[0] == "raise":
                raise v[1]
            if isinstance(v, tuple):
                res.append({"index": i, "outcome": "refused", "reason": v[1]})
            else:
                res.append({"index": i, "outcome": "inserted", "key": f"k{i}"})
        return {"row_results": res}

    # ---- kept records, written straight into STATE
    def put(self, card, step="merge", code=None, expires=FUT, ended=True, exit_code=0, t=0, pr=42, sha_=SHA, repo=REPO,
            out="MERGED 1\n", pass_word="yes", argv=None, started=None, pid="dead", pid_started=None):
        rec = {"cards": [card], "step": step, "repo": repo, "pr": pr, "sha": sha_,
               "argv": argv if argv is not None else [PY, "-c", "raise SystemExit(99)", card, step],
               "started": f"2026-12-20T10:{t:02d}:00Z", "ended": None}
        if started:
            rec["started"] = started
        if not ended and pid:  # a run with no end: its wrapper's pid and start time (default: a wrapper that is gone)
            rec["pid"] = self.dead_pid if pid == "dead" else pid
            rec["pid_started"] = 1 if pid_started is None else pid_started
        if code:
            rec["code"] = code
            rec["expires"] = expires
        if ended:
            rec.update(ended=f"2026-12-20T10:{t:02d}:30Z", exit_code=exit_code, output_sha256=sha(out), pass_word=pass_word)
        name = "stepcmd-run-%s.json" % (sha(code)[:16] if code else sha(json.dumps(rec, sort_keys=True))[:16])
        path = os.path.join(ds.STATE, name)
        ds.write_private(path, json.dumps(rec))
        os.utime(path, (self.t0 + t * 60, self.t0 + t * 60))
        rec["_path"] = path
        return rec

    def raw(self, rec):
        with open(rec["_path"]) as f:
            return f.read()

    def assertOnlyAlerted(self, rec, before):
        """XLI-1358 T4: a kept record is as it was, except that an old one has `alerted` added once."""
        import json
        now = json.loads(self.raw(rec))
        was = json.loads(before)
        self.assertIn("alerted", now, "a kept record older than the alert time is marked alerted")
        now.pop("alerted")
        self.assertEqual(now, was, "a kept record is left as it was, apart from alerted")

    def kept(self, rec):
        return os.path.exists(rec["_path"])

    def all_rows(self):
        out = []
        for r in self.of(ROWS):
            b = r["body"]
            out.extend(b["rows"] if "rows" in b else [b["row"]])
        return out

    def replay(self, *extra):
        self.reset()
        return self.run_step("--replay", *extra)

    def coded_row(self, rec):
        want = {k: rec[k] for k in ("code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word",
                                    "output_sha256", "started", "ended")}
        return want

    def unreach_row(self, rec):
        want = {k: rec[k] for k in ("cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word", "output_sha256",
                                    "started", "ended")}
        want["unreachable"] = True
        return want

    def check_row(self, row, want, with_record_id=False):
        row = dict(row)
        rid = row.pop("record_id", None)
        if with_record_id:
            self.assertRegex(rid or "", HEX64, "an unreachable row carries record_id (64 hex)")
        self.assertEqual(row, want)

    def assertNoCodeOut(self, text):
        blob = json.dumps(self.reqs)
        for c in ALL_CODES:
            self.assertNotIn(c, text, "a code was printed")
            self.assertNotIn(c[:16], text, "part of a code was printed")
        for n in os.listdir(ds.STATE):
            for c in ALL_CODES:
                self.assertNotIn(c[:16], n, "part of a code is in a file name")
        return blob

    def assertDidNothingElse(self):
        self.assertIsNone(self.ran(), "the replay ran a command")
        self.assertEqual(self.of(CLEAR), [], "the replay asked dds to clear a step")
        for a, k in self.popens:
            self.assertNotIn(self.child, json.dumps(a, default=str))

    def go_down(self, kind="connect error"):
        kinds = {"connect error": (urllib.error.URLError("refused"), False), "timeout": (socket.timeout("slow"), False),
                 "5xx": (ds.ApiError(502, {"error": "bad_gateway"}), False), "not json": (None, True)}
        self.down, self.nonjson = kinds[kind]

    def clear_prove(self):
        self.clear_fn = lambda body: self.cleared("prove", self.cmd_argv(0, "PROVED"), ("XLI-77",), REPO, None, None)


class Posting(ReplayBase):
    """What each kind of kept record posts (red at base: unspent code, expired code, no end)."""

    def test_unspent_unexpired_code_posts_with_the_code(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=FUT)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertEqual(set(row), CODED_KEYS, "exactly the coded row of the post contract")
        self.assertEqual(row, self.coded_row(rec))
        self.assertIs(type(row["exit_code"]), int)
        self.assertIs(type(row["pr"]), int)
        for r in self.of(ROWS):
            self.assertEqual((r["body"]["workbook_id"], r["body"]["tab"], r["body"]["key"]), (WB, FACTS, "key"))
            self.assertEqual(r["method"], "POST")
            self.assertEqual(r["key"], "ldgr_ag_test", "the post goes with this folder's agent key")

    def test_a_failed_command_record_posts_its_own_exit_and_word(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], exit_code=3, pass_word="no", out="STOP\n")
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.all_rows(), [self.coded_row(rec)])
        self.assertEqual(self.all_rows()[0]["exit_code"], 3)

    def test_an_expired_code_posts_as_unreachable_without_the_code(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=PAST)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertNotIn("code", row, "an expired code is never sent")
        self.assertEqual(set(row), UNREACH_KEYS)
        self.check_row(row, self.unreach_row(rec), with_record_id=True)
        self.assertIs(row["unreachable"], True)
        blob = self.assertNoCodeOut(text)
        self.assertNotIn(CODE_ENDED["coded"], blob, "the expired code went out in a request")

    def test_no_code_posts_as_unreachable(self):
        rec = self.put("XLI-81", step="deploy", pr=7, sha_=SHA2, out="DEPLOYED x\n", pass_word="none")
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertEqual(set(row), UNREACH_KEYS)
        self.check_row(row, self.unreach_row(rec), with_record_id=True)
        self.assertEqual((row["cards"], row["pr"], row["sha"]), (["XLI-81"], 7, SHA2))

    def test_a_null_pr_and_sha_stay_null(self):
        rec = self.put("XLI-81", step="prove", code=CODE_ENDED["coded"], pr=None, sha_=None, pass_word="none")
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertIn("pr", row)
        self.assertIn("sha", row)
        self.assertIsNone(row["pr"])
        self.assertIsNone(row["sha"])

    def test_a_record_with_no_end_posts_exit_code_null(self):
        for label, kw in (("coded unexpired", {"code": CODE_ENDED["coded"], "expires": FUT}),
                          ("coded expired", {"code": CODE_ENDED["coded"], "expires": PAST}), ("no code", {})):
            with self.subTest(label):
                self.reset()
                for n in os.listdir(ds.STATE):
                    if n.startswith("stepcmd-run-"):
                        os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, **kw)
                rc, text = self.replay()
                self.assertEqual(rc, 0, text)
                (row,) = self.all_rows()
                self.assertIn("exit_code", row, "exit_code is sent, as null")
                self.assertIsNone(row["exit_code"], "no end means exit_code null (didnt_finish), never 0")
                self.assertIsNone(row["ended"])
                self.assertRegex(row["started"], ISO)
                self.assertEqual((row["cards"], row["step"], row["repo"], row["pr"], row["sha"]),
                                 (["XLI-81"], "merge", REPO, 42, SHA))
                if kw.get("code") and kw["expires"] == FUT:
                    self.assertEqual(row["code"], CODE_ENDED["coded"])
                    self.assertNotIn("unreachable", row)
                else:
                    self.assertNotIn("code", row)
                    self.assertIs(row["unreachable"], True)
                    self.assertRegex(row["record_id"], HEX64)
                self.assertFalse(self.kept(rec), "an accepted record is deleted")

    def test_a_replay_posts_only_and_runs_and_clears_nothing(self):
        self.prime()
        self.put("XLI-81", code=CODE_ENDED["coded"])
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertDidNothingElse()
        self.assertEqual([r["method"] + " " + r["path"] for r in self.reqs if r["path"] != FEATURES], ["POST " + ROWS])

    def test_no_code_text_or_file_name_leaks(self):
        self.put("XLI-81", code=CODE_ENDED["coded"], expires=PAST)
        self.put("XLI-82", code=CODE_ENDED["b"], t=1)
        self.verdicts["XLI-82"] = ("refused", "code_mismatch")
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        blob = self.assertNoCodeOut(text)
        self.assertNotIn(CODE_ENDED["coded"], blob)

    # ---- H1 (review 1): the server's expires always carries milliseconds
    def test_an_unspent_code_with_a_millisecond_expires_in_the_future_posts_with_the_code(self):
        for label, exp in (("2099 .000Z", FUT_MS), ("an hour ahead, JS shape", js_iso(3600))):
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                self.assertRegex(exp, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
                rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=exp)
                rc, text = self.replay()
                self.assertEqual(rc, 0, text)
                (row,) = self.all_rows()
                self.assertEqual(set(row), CODED_KEYS, "the coded row, as plan d1b says")
                self.assertEqual(row, self.coded_row(rec))

    def test_an_unspent_code_with_a_millisecond_expires_in_the_past_posts_unreachable_without_the_code(self):
        for label, exp in (("2020 .000Z", PAST_MS), ("an hour ago, JS shape", js_iso(-3600))):
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=exp)
                rc, text = self.replay()
                self.assertEqual(rc, 0, text)
                (row,) = self.all_rows()
                self.assertNotIn("code", row)
                self.assertEqual(set(row), UNREACH_KEYS)
                self.check_row(row, self.unreach_row(rec), with_record_id=True)
                self.assertNotIn(CODE_ENDED["coded"], json.dumps(self.reqs))

    def test_second_precision_expires_still_works_both_ways(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=FUT)
        rec2 = self.put("XLI-82", code=CODE_ENDED["b"], expires=PAST, t=1)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        a, b = self.all_rows()
        self.assertEqual(a, self.coded_row(rec))
        self.assertNotIn("code", b)
        self.assertIs(b["unreachable"], True)

    def test_a_malformed_expires_posts_unreachable_without_the_code(self):
        bad = ["2099-01-01", "garbage", "", "2099-01-01T00:00:00.000", "2099-01-01T00:00:00.Z", "2099-13-45T99:99:99.000Z",
               "2099-01-01 00:00:00.000Z", 12345, None]
        for exp in bad:
            with self.subTest(repr(exp)):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", code=CODE_ENDED["coded"], expires=exp)
                rc, text = self.replay()
                self.assertEqual(rc, 0, text)
                (row,) = self.all_rows()
                self.assertNotIn("code", row)
                self.assertIs(row["unreachable"], True)
                self.assertNotIn(CODE_ENDED["coded"], json.dumps(self.reqs))


class Outcomes(ReplayBase):
    """code_spent drops it; other refusals and failures keep it."""

    def test_accepted_deletes_the_record(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        rec2 = self.put("XLI-82", t=1)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertFalse(self.kept(rec) or self.kept(rec2), "accepted records are deleted")
        self.assertEqual(self.record_files(), [])

    def test_code_spent_drops_it_and_exits_0(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        self.verdicts["XLI-81"] = ("refused", "code_spent")
        rc, text = self.replay()
        self.assertEqual(rc, 0, "code_spent means it is already recorded: nothing is left, " + text)
        self.assertFalse(self.kept(rec), "code_spent drops the local record")
        self.assertEqual(self.record_files(), [])
        self.assertEqual(len(self.all_rows()), 1)

    def test_other_refusals_keep_the_record_unchanged_and_print_the_reason_once(self):
        for reason in ("code_mismatch", "code_expired", "bad_row", "not_recorded", "feature_off"):
            with self.subTest(reason):
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", code=CODE_ENDED["coded"])
                before = self.raw(rec)
                self.verdicts["XLI-81"] = ("refused", reason)
                rc, text = self.replay()
                self.assertEqual(rc, 5, text)
                self.assertTrue(self.kept(rec), f"a {reason} refusal keeps the record")
                self.assertOnlyAlerted(rec, before)
                self.assertEqual(text.count(reason), 1, "the refusal is printed once")
                self.assertNoCodeOut(text)

    def test_an_error_answer_keeps_the_record_and_exits_5(self):
        for exc in (ds.ApiError(403, {"error": "forbidden", "message": "no"}), ds.ApiError(429, {"error": "busy"}),
                    ds.ApiError(503, {"code": "busy"})):
            with self.subTest(status=exc.status if hasattr(exc, "status") else str(exc)):
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", code=CODE_ENDED["coded"])
                before = self.raw(rec)
                self.verdicts["XLI-81"] = ("raise", exc)
                rc, text = self.replay()
                self.assertEqual(rc, 5, text)
                self.assertOnlyAlerted(rec, before)

    def test_the_same_record_id_is_sent_on_every_try(self):
        rec = self.put("XLI-81", expires=PAST)
        self.verdicts["XLI-81"] = ("refused", "busy_try_later")
        rc1, t1 = self.replay()
        self.assertEqual(rc1, 5, t1)
        self.assertEqual(len(self.all_rows()), 1, "the record was posted")
        first = self.all_rows()[0]
        rc2, t2 = self.replay()
        self.assertEqual(rc2, 5, t2)
        self.assertEqual(len(self.all_rows()), 1, "the record was posted again")
        second = self.all_rows()[0]
        self.assertEqual(first["record_id"], second["record_id"], "a retried record keeps its id (the server dedupes on it)")
        self.verdicts.clear()
        rc3, t3 = self.replay()
        self.assertEqual(rc3, 0, t3)
        self.assertEqual(self.all_rows()[0]["record_id"], first["record_id"])
        self.assertFalse(self.kept(rec))

    def test_two_different_records_have_different_ids(self):
        self.put("XLI-81", expires=PAST, t=0)
        self.put("XLI-82", t=1)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        ids = [r["record_id"] for r in self.all_rows()]
        self.assertEqual(len(ids), 2)
        self.assertNotEqual(ids[0], ids[1])

    def test_one_refusal_does_not_stop_the_others(self):
        a = self.put("XLI-81", code=CODE_ENDED["coded"], t=0)
        b = self.put("XLI-82", code=CODE_ENDED["b"], t=1)
        c = self.put("XLI-83", t=2)
        self.verdicts["XLI-81"] = ("refused", "code_mismatch")
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertTrue(self.kept(a))
        self.assertFalse(self.kept(b), "the record after a refused one was still posted and deleted")
        self.assertFalse(self.kept(c))
        self.assertEqual({r["cards"][0] for r in self.all_rows()}, {"XLI-81", "XLI-82", "XLI-83"})

    def test_a_second_replay_has_nothing_left_to_post(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.assertEqual(self.replay()[0], 0)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(ROWS), [], "nothing is posted twice")


class Order(ReplayBase):
    def test_oldest_first(self):
        # file names (id16) and creation order are shuffled against the started times
        self.put("XLI-83", code=CODE_ENDED["c"], t=5)
        self.put("XLI-81", t=1, expires=PAST)
        self.put("XLI-84", code=CODE_ENDED["d"], ended=False, t=7)
        self.put("XLI-82", code=CODE_ENDED["b"], t=3)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual([r["cards"][0] for r in self.all_rows()], ["XLI-81", "XLI-82", "XLI-83", "XLI-84"])

    def test_oldest_first_is_by_started_not_by_name(self):
        # the newest started gets the first file name and the oldest the last, so name order is the reverse of time order
        by_name = sorted(ALL_CODES, key=lambda c: sha(c)[:16])
        for rank, c in enumerate(by_name):
            self.put(f"XLI-9{rank}", code=c, t=40 - 10 * rank)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual([r["cards"][0] for r in self.all_rows()], ["XLI-93", "XLI-92", "XLI-91", "XLI-90"])


class ReplayExit(ReplayBase):
    """`dds step --replay`: 0 all accepted or none kept, 5 some still kept, 3 dds unreachable; it lists what is left."""

    def test_none_kept_is_0(self):
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(ROWS), [])
        self.assertDidNothingElse()

    def test_all_accepted_is_0(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.put("XLI-82", t=1)
        self.assertEqual(self.replay()[0], 0)

    def test_some_still_kept_is_5(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.put("XLI-82", t=1)
        self.verdicts["XLI-82"] = ("refused", "code_mismatch")
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.record_files()), 1)

    def test_every_record_kept_is_5(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.put("XLI-82", t=1)
        self.verdicts.update({"XLI-81": ("refused", "code_mismatch"), "XLI-82": ("refused", "bad_row")})
        self.assertEqual(self.replay()[0], 5)
        self.assertEqual(len(self.record_files()), 2)

    def test_only_code_spent_refusals_is_0(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.put("XLI-82", code=CODE_ENDED["b"], t=1)
        self.verdicts.update({"XLI-81": ("refused", "code_spent"), "XLI-82": ("refused", "code_spent")})
        self.assertEqual(self.replay()[0], 0)
        self.assertEqual(self.record_files(), [])

    def test_dds_unreachable_is_3_and_every_record_is_kept(self):
        for kind in ("connect error", "timeout", "5xx", "not json"):
            with self.subTest(kind):
                self.down, self.nonjson = None, False
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                a = self.put("XLI-81", code=CODE_ENDED["coded"])
                b = self.put("XLI-82", t=1, expires=PAST)
                before = (self.raw(a), self.raw(b))
                self.go_down(kind)
                rc, text = self.replay()
                self.assertEqual(rc, 3, text)
                self.assertEqual((self.raw(a), self.raw(b)), before, "an unreachable replay keeps every record as it was")
                self.assertDidNothingElse()
                self.assertNoCodeOut(text)

    def test_it_lists_what_is_left(self):
        self.put("XLI-81", code=CODE_ENDED["coded"], t=0)
        self.put("XLI-82", step="deploy", t=1)
        self.put("XLI-83", code=CODE_ENDED["c"], t=2)
        self.verdicts.update({"XLI-82": ("refused", "bad_row"), "XLI-83": ("refused", "code_mismatch")})
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertIn("XLI-82", text)
        self.assertIn("XLI-83", text)
        self.assertIn("deploy", text)
        self.assertNotIn("XLI-81", text, "an accepted record is not listed as left")
        self.assertNoCodeOut(text)

    def test_it_says_when_nothing_is_left(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertTrue(text.strip(), "it says something")
        self.assertNotIn("XLI-81", text)

    def test_ping_does_not_replay(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        self.reset()
        rc, text = self.run_step("--ping")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(ROWS), [], "--ping posts nothing")
        self.assertTrue(self.kept(rec))

    def test_a_replay_changes_nothing_in_the_step_list_cache(self):
        self.prime()
        path = os.path.join(ds.STATE, f"step-list-{WB}.json")
        with open(path) as f:
            before = f.read()
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.replay()
        with open(path) as f:
            self.assertEqual(f.read(), before)


class BeforeAStep(ReplayBase):
    """Every `dds step` that reaches dds first posts the kept records; the step's own exit does not change."""

    def paths(self):
        return [(r["method"], r["path"]) for r in self.reqs if r["path"] != FEATURES]

    def test_the_kept_records_are_posted_before_the_step_is_cleared_and_run(self):
        a = self.put("XLI-81", code=CODE_ENDED["coded"], t=0)
        b = self.put("XLI-82", t=1, expires=PAST)
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "the step ran")
        post = ("POST", ROWS)
        self.assertEqual(self.paths()[-3:], [post, ("POST", CLEAR), post], self.paths())
        self.assertEqual(self.paths()[0], post, "the kept records go first")
        rows = self.all_rows()
        self.assertEqual([r["cards"][0] for r in rows], ["XLI-81", "XLI-82", "XLI-77"], "kept ones oldest first, then the new fact")
        self.assertEqual(rows[0], self.coded_row(a))
        self.assertIs(rows[1]["unreachable"], True)
        self.assertEqual(rows[2]["step"], "prove")
        self.assertEqual(rows[2]["code"], d1.CODE)
        self.assertEqual(self.record_files(), [], "replayed and finished: no record is left")
        self.assertFalse(self.kept(a) or self.kept(b))

    def test_the_steps_own_record_is_not_replayed(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.clear_prove()
        self.say("XLI-77", "prove")
        self.assertEqual([r["cards"][0] for r in self.all_rows()], ["XLI-81", "XLI-77"], "the kept fact, then the new fact exactly once")

    def test_the_step_exit_is_the_steps_own_whatever_the_replay_did(self):
        cases = (("replay refused", ("refused", "code_mismatch")), ("replay post errored", ("raise", ds.ApiError(403, {"error": "forbidden"}))),
                 ("replay accepted", "inserted"))
        for label, verdict in cases:
            for cmd_code, word, want in ((0, "PROVED", 0), (3, "STOP", 2)):
                with self.subTest(label, command_exit=cmd_code):
                    for n in self.record_files():
                        os.remove(os.path.join(ds.STATE, n))
                    self.reset()
                    self.verdicts = {"XLI-81": verdict}
                    self.put("XLI-81", code=CODE_ENDED["coded"])
                    self.clear_fn = lambda body, c=cmd_code, w=word: self.cleared("prove", self.cmd_argv(c, w), ("XLI-77",), REPO, None, None)
                    rc, text, saw = self.say("XLI-77", "prove")
                    self.assertEqual(rc, want, f"{label}: {text}")
                    self.assertIsNotNone(saw, "the step ran")
                    self.assertEqual([r["cards"][0] for r in self.all_rows()][:1], ["XLI-81"], "the kept record was tried first")

    def test_a_kept_record_stays_kept_when_its_replay_is_refused_and_the_step_still_runs(self):
        a = self.put("XLI-81", code=CODE_ENDED["coded"])
        self.verdicts["XLI-81"] = ("refused", "code_mismatch")
        before = self.raw(a)
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        self.assertEqual([r["cards"][0] for r in self.all_rows()][:1], ["XLI-81"], "the kept record was tried first")
        self.assertOnlyAlerted(a, before)
        self.assertEqual(self.record_files(), [os.path.basename(a["_path"])])

    def test_a_step_dds_refuses_still_exits_1(self):
        self.put("XLI-81", code=CODE_ENDED["coded"])
        self.clear_fn = lambda body: {"cleared": False, "reason": "merge needs an independent PASS", "list": self.lst()}
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertIsNone(saw, "nothing ran")

    def test_a_usage_error_makes_no_request_and_replays_nothing(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        self.reset()
        rc, text = self.run_step("XLI-77")
        self.assertEqual(rc, 4, text)
        self.assertEqual(self.reqs, [])
        self.assertTrue(self.kept(rec))

    def test_with_dds_down_the_step_exits_as_before_and_the_old_record_waits(self):
        self.prime()
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        before = self.raw(rec)
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 5, "unreachable run from the cache: exit 5 as without kept records. " + text)
        self.assertIsNotNone(saw)
        self.assertEqual(self.raw(rec), before)
        self.assertEqual(len(self.record_files()), 2, "the old record and the new unreachable one")

    def test_with_dds_down_and_no_cache_the_step_exits_3_and_the_record_waits(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 3, text)
        self.assertIsNone(saw)
        self.assertTrue(self.kept(rec))
        self.assertEqual(len(self.record_files()), 1)

    def test_a_step_with_no_kept_records_posts_only_its_own_fact(self):
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.paths(), [("POST", CLEAR), ("POST", ROWS)])


class ProdLine(ReplayBase):
    """prod line: d1's unreachable run is posted by the next `dds step` with dds up, and reads not recorded."""

    def test_an_unreachable_run_is_posted_by_the_next_step(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.record_files()), 1, "the unreachable run left its record")
        self.down = None
        self.reset()
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        rows = self.all_rows()
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertIs(first["unreachable"], True, "the earlier run reads as not recorded (unreachable)")
        self.assertNotIn("code", first)
        self.assertRegex(first["record_id"], HEX64)
        self.assertEqual((first["cards"], first["step"], first["repo"], first["pr"], first["sha"]),
                         (["XLI-77"], "merge", REPO, 7, SHA))
        self.assertEqual(first["argv"], [PY, self.child, self.out, "0", "MERGED 7", ds.STATE, "7", SHA])
        self.assertEqual((first["exit_code"], first["pass_word"], first["output_sha256"]), (0, "yes", sha("MERGED 7\n")))
        self.assertRegex(first["started"], ISO)
        self.assertRegex(first["ended"], ISO)
        self.assertEqual((rows[1]["step"], rows[1]["code"]), ("prove", d1.CODE))
        self.assertEqual(self.record_files(), [], "posted: nothing is kept")

    def test_a_killed_wrapper_run_is_posted_with_exit_code_null(self):
        # the record a killed wrapper leaves: started, no end (step 105: restarts are normal)
        self.prime()
        rec = self.put("XLI-80", step="merge", ended=False, code=CODE_ENDED["coded"], expires=PAST)
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        first = self.all_rows()[0]
        self.assertIsNone(first["exit_code"])
        self.assertIsNone(first["ended"])
        self.assertIs(first["unreachable"], True)
        self.assertFalse(self.kept(rec))


class StillRunning(ReplayBase):
    """Fix round 1 (PM ruling, XLI-1208): a record with no end is replayed as didnt_finish only when its process is gone
    (pid not alive, or alive with a different start time = pid reuse) or the record is older than the step's minutes
    (from the cached list) plus STEPCMD_REPLAY_MARGIN seconds. Never while the run may still be going.
    Names chosen: record fields `pid` and `pid_started` (the string _proc_start returns); module constant
    STEPCMD_REPLAY_MARGIN (seconds, a number); minutes from the cached step list (stepcmd_list)."""

    def setUp(self):
        super().setUp()
        self.prime()  # caches the list: merge = 30 minutes
        self.me = os.getpid()
        self.mine = ds._proc_start(self.me)  # round 2 (H2): the plugin's cross-platform helper, a string; was an int from /proc
        self.assertIsInstance(self.mine, str)

    def margin(self):
        m = getattr(ds, "STEPCMD_REPLAY_MARGIN", None)
        self.assertIsInstance(m, (int, float), "the margin is a named module constant, STEPCMD_REPLAY_MARGIN (seconds)")
        self.assertGreater(m, 0)
        return m

    def keeps(self, rec):
        before = self.raw(rec)
        rc, text = self.replay()
        self.assertEqual(rc, 5, "a run that may still be going counts as kept: " + text)
        self.assertEqual(self.all_rows(), [], "it was posted although its run may still be going")
        self.assertEqual(self.raw(rec), before)
        self.assertNoCodeOut(text)

    def posts_null(self, rec):
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertIn("exit_code", row)
        self.assertIsNone(row["exit_code"], "didnt_finish: exit_code null")
        self.assertIsNone(row["ended"])
        self.assertFalse(self.kept(rec))

    KINDS = {"coded": {"code": CODE_ENDED["coded"], "expires": FUT}, "no code": {}}

    def test_the_margin_is_a_named_constant(self):
        self.margin()

    def test_alive_with_the_matching_start_and_young_is_not_replayed(self):
        for label, kw in self.KINDS.items():
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, started=iso_ago(60), pid=self.me, pid_started=self.mine, **kw)
                self.keeps(rec)

    def test_it_stays_kept_and_unposted_when_replayed_with_other_records(self):
        run = self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(120), pid=self.me, pid_started=self.mine)
        done = self.put("XLI-82", t=1)
        rc, text = self.replay()
        self.assertEqual(rc, 5, text)
        self.assertEqual([r["cards"][0] for r in self.all_rows()], ["XLI-82"])
        self.assertTrue(self.kept(run))
        self.assertFalse(self.kept(done))

    def test_a_dead_pid_is_replayed_as_didnt_finish(self):
        for label, kw in self.KINDS.items():
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, started=iso_ago(60), pid=self.dead_pid, pid_started=self.mine, **kw)
                self.posts_null(rec)

    def test_a_reused_pid_with_a_different_start_time_is_replayed(self):
        for label, kw in self.KINDS.items():
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, started=iso_ago(60), pid=self.me, pid_started=self.mine + "-reused", **kw)
                self.posts_null(rec)

    def test_older_than_minutes_plus_the_margin_is_replayed_even_if_the_pid_looks_alive(self):
        age = 2 * 30 * 60 + self.margin() + 120
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(age), pid=self.me, pid_started=self.mine)
        self.posts_null(rec)

    def test_past_the_minutes_but_inside_the_margin_is_still_kept(self):
        age = 30 * 60 + self.margin() / 2
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(age), pid=self.me, pid_started=self.mine)
        self.keeps(rec)

    def test_the_age_limit_is_the_steps_own_minutes(self):
        # prove is 5 minutes in the cached list: 10 minutes old is past it plus the margin only when the margin is under 5 minutes
        age = 2 * 5 * 60 + self.margin() + 120
        rec = self.put("XLI-81", step="prove", code=CODE_ENDED["coded"], ended=False, started=iso_ago(age), pid=self.me,
                       pid_started=self.mine)
        self.posts_null(rec)
        rec2 = self.put("XLI-82", step="merge", code=CODE_ENDED["b"], ended=False, started=iso_ago(age), pid=self.me,
                        pid_started=self.mine)
        self.reset()
        self.keeps(rec2)

    def test_a_record_with_an_end_never_waits_on_its_pid(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"])
        rec["pid"], rec["pid_started"] = self.me, self.mine
        ds.write_private(rec["_path"], json.dumps({k: v for k, v in rec.items() if k != "_path"}))
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.all_rows()[0]["exit_code"], 0)

    def test_the_replay_before_a_step_leaves_a_running_record_alone(self):
        run = self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(60), pid=self.me, pid_started=self.mine)
        before = self.raw(run)
        self.clear_prove()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, "the step's exit is unchanged: " + text)
        self.assertEqual([r["cards"][0] for r in self.all_rows()], ["XLI-77"], "the running record was posted")
        self.assertEqual(self.raw(run), before)

    def test_a_fresh_write_ahead_record_carries_pid_and_pid_started(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        (rec,) = [json.loads(c) for c in saw["snap"].values()]
        self.assertEqual(rec.get("pid"), self.me, "the wrapper's own pid")
        self.assertIsInstance(rec.get("pid_started"), str, "whatever _proc_start returns (a string)")
        self.assertEqual(rec["pid_started"], self.mine, "the wrapper's start time as _proc_start reports it")
        self.assertIsNone(rec.get("ended"))

    def test_the_unreachable_write_ahead_record_carries_them_too(self):
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 5, text)
        (rec,) = [json.loads(c) for c in saw["snap"].values()]
        self.assertEqual((rec.get("pid"), rec.get("pid_started")), (self.me, self.mine))

    def test_the_kept_record_after_the_run_keeps_them(self):
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        (rec,) = self.records()
        self.assertEqual((rec.get("pid"), rec.get("pid_started")), (self.me, self.mine))


class NoProc(StillRunning):
    """Round 2 (H2): the still-running check must work without /proc (macOS). The helper _proc_start is faked as the OS
    would answer: a ps -o lstart= string, or None when it cannot tell at all."""
    LSTART = "Sun Dec 20 10:00:00 2026"

    def setUp(self):
        super().setUp()
        self._real = ds._proc_start
        self.addCleanup(setattr, ds, "_proc_start", self._real)
        self.mine = self.LSTART
        self.fake_ps()

    def fake_ps(self):
        """macOS: ps answers for the live wrapper (this pid) only; a gone pid prints nothing -> None."""
        ds._proc_start = lambda pid: self.LSTART if pid == self.me else None

    def cannot_tell(self):
        ds._proc_start = lambda pid: None

    def run_record(self, age, **kw):
        return self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(age), pid=self.me,
                        pid_started=self.LSTART, **kw)

    def blank_start(self, rec):
        """A record the wrapper wrote when the helper could not tell: pid_started null."""
        d = {k: v for k, v in rec.items() if k != "_path"}
        d["pid_started"] = None
        ds.write_private(rec["_path"], json.dumps(d))

    # the three cases of the review, with the helper answering like ps
    def test_no_proc_live_pid_matching_start_and_young_is_kept(self):
        for label, kw in self.KINDS.items():
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, started=iso_ago(60), pid=self.me, pid_started=self.LSTART, **kw)
                self.keeps(rec)

    def test_no_proc_live_pid_with_a_different_start_string_is_replayed(self):
        for label, kw in self.KINDS.items():
            with self.subTest(label):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.put("XLI-81", ended=False, started=iso_ago(60), pid=self.me, pid_started="Sat Dec 19 08:00:00 2026", **kw)
                self.posts_null(rec)

    def test_no_proc_a_gone_pid_is_replayed(self):
        rec = self.put("XLI-81", code=CODE_ENDED["coded"], ended=False, started=iso_ago(60), pid=self.dead_pid, pid_started=self.LSTART)
        self.posts_null(rec)

    def test_no_proc_older_than_minutes_plus_margin_is_replayed(self):
        rec = self.run_record(2 * 30 * 60 + self.margin() + 120)
        self.posts_null(rec)

    def test_no_proc_inside_the_margin_is_still_kept(self):
        self.keeps(self.run_record(30 * 60 + self.margin() / 2))

    # fail closed: the helper cannot tell for the live pid
    def test_undeterminable_young_record_is_kept_even_with_a_recorded_start(self):
        rec = self.run_record(60)
        self.cannot_tell()
        self.keeps(rec)

    def test_undeterminable_with_a_blank_recorded_start_young_is_kept(self):
        rec = self.run_record(60)
        self.blank_start(rec)
        self.cannot_tell()
        self.keeps(rec)

    def test_undeterminable_is_kept_until_minutes_plus_margin(self):
        rec = self.run_record(30 * 60 + self.margin() / 2)
        self.blank_start(rec)
        self.cannot_tell()
        self.keeps(rec)

    def test_undeterminable_is_replayed_after_minutes_plus_margin(self):
        for blank in (True, False):
            with self.subTest("blank recorded start" if blank else "recorded start"):
                self.reset()
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rec = self.run_record(2 * 30 * 60 + self.margin() + 120)
                if blank:
                    self.blank_start(rec)
                self.cannot_tell()
                self.posts_null(rec)

    def test_undeterminable_uses_the_steps_own_minutes(self):
        age = 2 * 5 * 60 + self.margin() + 120  # prove is 5 minutes in the cached list, merge 30
        rec = self.put("XLI-81", step="prove", code=CODE_ENDED["coded"], ended=False, started=iso_ago(age), pid=self.me,
                       pid_started=None)
        self.cannot_tell()
        self.posts_null(rec)
        rec2 = self.put("XLI-82", step="merge", code=CODE_ENDED["b"], ended=False, started=iso_ago(age), pid=self.me,
                        pid_started=None)
        self.blank_start(rec2)
        self.reset()
        self.keeps(rec2)

    def test_a_fresh_write_ahead_record_holds_what_the_helper_returns(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        (rec,) = [json.loads(c) for c in saw["snap"].values()]
        self.assertEqual((rec.get("pid"), rec.get("pid_started")), (self.me, self.LSTART))

    def test_a_fresh_record_when_the_helper_cannot_tell_has_a_null_start(self):
        self.cannot_tell()
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        (rec,) = [json.loads(c) for c in saw["snap"].values()]
        self.assertEqual(rec.get("pid"), self.me)
        self.assertIsNone(rec.get("pid_started"))
