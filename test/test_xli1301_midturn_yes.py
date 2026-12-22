#!/usr/bin/env python3
"""XLI-1301: a yes typed while the agent is mid-turn (Claude Code queues it and writes one "queued_command" attachment
entry, never a user entry) counts as the person's typed yes for a held step, once, by its own id; a yes that cannot be
confirmed shows a line; the checker waits long enough for a late entry; the re-send waits, then is told to wait.
Tests 4, 5 and 8 are guards (green before and after); the rest are red until the build commit.
Run: SELECT_BASE=fa2872a3 python3 -m pytest -q test/test_xli1301_midturn_yes.py"""
import json
import os
import sys
import threading
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
import test_status  # noqa: E402
from test_status import ds  # noqa: E402
import test_xli1131_held_yes as t  # noqa: E402

SID = "sess1"
RUN = "run-pid-0001"  # the running turn's prompt id: the hook of a mid-turn yes carries it
DEL = object()


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + ".%03dZ" % int((ts % 1) * 1000)


def mod(d, changes):
    for k, v in (changes or {}).items():
        if v is DEL:
            d.pop(k, None)
        else:
            d[k] = v
    return d


def run_turn(text, ts, pid=RUN):
    return {"type": "user", "promptId": pid, "message": {"role": "user", "content": text}, "origin": {"kind": "human"},
            "promptSource": "typed", "uuid": str(uuid.uuid4()), "timestamp": iso(ts), "isSidechain": False}


def tool_pair(ts):
    return [{"type": "assistant", "uuid": str(uuid.uuid4()), "timestamp": iso(ts), "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": "mcp__x__ledger_workbook_delete", "input": {}}]}},
            {"type": "user", "uuid": str(uuid.uuid4()), "timestamp": iso(ts), "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1", "content": "held"}]}}]


def queued(ts, prompt="yes", src=None, top=None, att=None):
    """One queued_command attachment entry, in the real field set (Claude Code 2.1.330): no promptId."""
    a = {"type": "queued_command", "prompt": prompt, "source_uuid": src or str(uuid.uuid4()), "delivery_id": str(uuid.uuid4()),
         "commandMode": "prompt", "origin": {"kind": "human"}, "timestamp": iso(ts), "humanTurn": True}
    e = {"parentUuid": None, "isSidechain": False, "type": "attachment", "uuid": str(uuid.uuid4()), "timestamp": iso(ts),
         "renderedRole": "system", "userType": "external", "entrypoint": "cli", "sessionId": SID, "version": "2.1.330",
         "attachment": mod(a, att)}
    return mod(e, top)


class MidTurn(test_status.Base):
    def setUp(self):
        super().setUp()
        self.tp = self.transcript(SID)
        self.addCleanup(lambda: os.path.exists(self.tp) and os.remove(self.tp))  # other test files share this transcript
        self.at = time.time()

    def write(self, *entries):
        with open(self.tp, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    def midturn(self, *more, run_text="draft the weekly sheet", run_ts=None):
        at = self.at
        self.write(run_turn(run_text, at - 30 if run_ts is None else run_ts), *tool_pair(at - 1), *more)

    def find(self, prompt="yes", at=DEL, sid=None):
        kw = {"at": self.at if at is DEL else at}
        if sid:
            kw["sid"] = sid
        return ds.find_user_turn(self.tp, RUN, prompt, **kw)

    def used(self, *ids):
        ds.write_private(ds._typed_used_path(SID), json.dumps({"ids": list(ids)}))


class Finder(MidTurn):
    def test_1_midturn_queued_yes_is_found_as_the_typed_turn(self):
        src = str(uuid.uuid4())
        self.midturn(queued(self.at + 1, src=src))
        got = self.find()
        self.assertIsNotNone(got, "a queued_command yes with origin human is the typed turn")
        self.assertEqual(got[0]["attachment"]["source_uuid"], src)

    def test_3_pasted_or_remote_yes_counts(self):
        for mark in ("textNotTyped", "fromAnotherSession", "fromConnector"):
            for where in ("att", "top"):
                self.midturn(queued(self.at + 1, **{where: {mark: True}}))
                self.assertIsNotNone(self.find(), (mark, where))

    def test_4_other_sources_never_count(self):
        bad = [dict(att={"origin": {"kind": "peer"}}), dict(att={"origin": {"kind": "task-notification"}}),
               dict(att={"origin": {"kind": "system"}}), dict(att={"origin": DEL}), dict(att={"origin": None}),
               dict(att={"humanTurn": DEL}), dict(att={"humanTurn": False}), dict(att={"commandMode": "task-notification"}),
               dict(att={"source_uuid": DEL}), dict(top={"isSidechain": True}), dict(top={"isMeta": True}),
               dict(att={"isMeta": True}), dict(att={"promptRewritten": True}), dict(att={"hostsOwnTurn": True}),
               dict(att={"verifiedSlackHumanTurn": True}), dict(top={"promptRewritten": True}),
               dict(att={"prompt": "yes, and also delete the tab"})]
        for i, kw in enumerate(bad):
            self.midturn(queued(self.at + 1, **kw))
            self.assertIsNone(self.find(), (i, kw))
        say = {"type": "assistant", "uuid": "a1", "timestamp": iso(self.at + 1),
               "message": {"role": "assistant", "content": [{"type": "text", "text": "yes"}]}}
        res = {"type": "user", "uuid": "u1", "timestamp": iso(self.at + 1),
               "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "yes"}]}}
        for e in (say, res):
            self.midturn(e)
            self.assertIsNone(self.find(), e["type"])

    def test_5_outside_the_window_or_without_hook_time(self):
        for delta in (60, -10):
            self.midturn(queued(self.at + delta))
            self.assertIsNone(self.find(), delta)
        self.midturn(queued(self.at + 1))
        self.assertIsNone(self.find(at=None), "no hook time")

    def test_6_after_an_earlier_yes_in_the_same_turn(self):
        src = str(uuid.uuid4())
        self.used(RUN)
        self.midturn(queued(self.at + 1, src=src), run_text="yes", run_ts=self.at - 40)
        got = self.find(sid=SID)
        self.assertIsNotNone(got)
        self.assertEqual(got[0].get("type"), "attachment", "the queued line, not the old used entry")
        self.used(RUN, "q:" + src)
        self.assertIsNone(self.find(sid=SID), "the same attachment never approves twice")

    def test_6b_old_same_text_entry_never_wins_over_the_queued_one(self):
        self.midturn(queued(self.at + 1), run_text="yes", run_ts=self.at - 40)
        got = self.find(sid=SID)
        self.assertIsNotNone(got)
        self.assertEqual(got[0].get("type"), "attachment")
        self.midturn(run_text="yes", run_ts=self.at - 40)
        self.assertIsNone(self.find(sid=SID), "no attachment: the old entry is more than 15 s before the hook")

    def test_6c_a_used_attachment_is_skipped_for_a_newer_one(self):
        s1, s2 = str(uuid.uuid4()), str(uuid.uuid4())
        self.used("q:" + s1)
        self.midturn(queued(self.at + 1, src=s1))
        self.assertIsNone(self.find(sid=SID), "only the used one is written")
        self.midturn(queued(self.at + 1, src=s1), queued(self.at + 2, src=s2))
        got = self.find(sid=SID)
        self.assertIsNotNone(got)
        self.assertEqual(got[0]["attachment"]["source_uuid"], s2)

    def test_6d_the_own_line_bound_is_about_fifteen_seconds(self):
        """review N1: an ordinary idle yes written up to 15 s before the hook time is still the hook's own line"""
        self.write(run_turn("yes", self.at - 12))
        self.assertIsNotNone(self.find())


class Checker(MidTurn):
    def setUp(self):
        self.assertIsNotNone(t.part(), "comp_g_7 missing")
        super().setUp()
        self.real = ds.send_held_yes
        self.f = t.Fakes()
        self.sent = []
        saved = {n: getattr(ds, n) for n in ("send_held_yes", "VERIFY_WAIT")}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        ds.VERIFY_WAIT = 0.5
        self.hvw = getattr(ds, "HELD_VERIFY_WAIT", DEL)
        self.addCleanup(lambda: delattr(ds, "HELD_VERIFY_WAIT") if self.hvw is DEL else setattr(ds, "HELD_VERIFY_WAIT", self.hvw))
        ds.HELD_VERIFY_WAIT = 1.5  # the held checks here wait this long at most

        def wrapper(rec, entry, **kw):
            self.sent.append((rec.get("kind"), rec.get("prompt")))
            return self.real(rec, entry, sign=self.f.sign, http_post=self.f.post, login=(t.KEY, t.GRANT),
                             state_dir=str(ds.STATE))

        ds.send_held_yes = wrapper
        inp = dict(t.post_inp(sid=SID), cwd=self.folder)
        self.assertIn(ds.HELD_LINE.format(summary=t.SUMMARY), (self.hook(ds.cmd_agent_tool, inp) or {}).get("systemMessage") or "")

    def check(self, kind="held_yes", pid=RUN, prompt="yes"):
        ds.write_private(ds._pending_path(pid), json.dumps({
            "kind": kind, "sid": SID, "tp": self.tp, "pid": pid, "prompt": prompt, "at": self.at, "data": {"codes": [t.CODE]},
            "desktop": False, "host": None, "midturn": False, "cwd": self.folder, "session": None}))
        return ds.cmd_status_verify([pid])

    def approved(self):
        return [ds.HELD_APPROVED_LINE.format(summary=t.SUMMARY)]

    def test_2_midturn_yes_signs_and_posts_once_through_the_checker(self):
        self.midturn(queued(self.at + 1))
        self.check()
        self.assertEqual(self.sent, [("held_yes", "yes")])
        self.assertEqual([c[0] for c in self.f.calls], ["sign", "post"])
        self.assertEqual(self.f.of("sign")[0][4], "held_yes:" + t.CODE)
        self.assertEqual(self.outcomes(), self.approved())

    def test_6_a_second_yes_in_the_turn_approves_through_the_checker(self):
        src = str(uuid.uuid4())
        self.used(RUN)
        self.midturn(queued(self.at + 1, src=src), run_text="yes", run_ts=self.at - 40)
        self.check()
        self.assertEqual(self.sent, [("held_yes", "yes")], "the earlier yes used the turn's id; this line has its own")
        self.assertEqual(self.outcomes(), self.approved())
        used = json.load(open(ds._typed_used_path(SID)))["ids"]
        self.assertIn("q:" + src, used)

    def test_7_unconfirmed_held_yes_shows_a_line(self):
        self.midturn()
        self.check()
        self.assertEqual(self.outcomes(), [ds.HELD_UNCONFIRMED_LINE])
        self.assertEqual(self.sent, [])
        self.assertIn("no typed entry for held_yes", open(ds.log_path("status")).read())

    def test_7b_a_stale_entry_shows_the_line_too(self):
        self.write(run_turn("yes", self.at + 200))  # the hook's own line, but far too late
        self.check()
        self.assertEqual(self.outcomes(), [ds.HELD_UNCONFIRMED_LINE])
        self.assertEqual(self.sent, [])

    def test_8_the_line_is_only_for_held_yes(self):
        self.midturn()
        self.check(kind="keep", prompt="keep")
        self.assertEqual(self.outcomes(), [])

    def test_9_the_check_waits_for_a_late_midturn_entry(self):
        ds.VERIFY_WAIT = 0.2
        ds.HELD_VERIFY_WAIT = 20  # a ceiling only: the check ends the moment the entry is there
        self.midturn()
        late = queued(self.at + 1)
        timer = threading.Timer(0.8, lambda: open(self.tp, "a").write(json.dumps(late) + "\n"))
        timer.start()
        self.addCleanup(timer.cancel)
        self.check()
        timer.join()
        self.assertEqual(self.outcomes(), self.approved())

    def test_10_held_pending_covers_the_longer_check(self):
        self.assertIsNot(self.hvw, DEL, "HELD_VERIFY_WAIT")
        ds.VERIFY_WAIT, ds.HELD_VERIFY_WAIT = 30, 90
        for age, want in ((ds.HELD_VERIFY_WAIT + 60, True), (ds.HELD_VERIFY_WAIT + ds.HELD_POST_WAIT + 5, False)):
            with open(ds._pending_path("pid-age-0001"), "w") as fh:
                json.dump({"kind": ds.HELD_KIND, "sid": SID, "pid": "pid-age-0001", "at": time.time() - age}, fh)
            self.assertEqual(ds.held_pending(SID), want, age)

    def test_11_resend_waits_then_is_told_to_wait(self):
        self.assertEqual(getattr(ds, "HELD_RESEND_WAIT", None), 10)
        hooks = json.load(open(os.path.join(HERE, "..", "plugins", "datastash", "hooks", "hooks.json")))
        limit = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"]
        self.assertLess(ds.HELD_RESEND_WAIT, limit)
        saved = {n: getattr(ds, n) for n in ("HELD_RESEND_WAIT", "held_pending", "hook_input")}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        ds.HELD_RESEND_WAIT = 0.5
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": t.TOOL,
               "tool_input": {"workbook": "Build"}}

        def run(pending, call):
            ds.held_pending = lambda sid: pending
            ds.hook_input = lambda: call
            rc, out, err = self.run_cmd(ds.cmd_agent_tool, [])
            self.assertEqual(rc, 0, err)
            return out
        out = run(True, inp)
        v = json.loads(out)
        self.assertEqual(v["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("still checking", v["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn("still checking", run(False, inp))
        t0 = time.time()
        self.assertNotIn("still checking", run(True, dict(inp, tool_name="Bash", tool_input={"command": "ls"})))
        self.assertLess(time.time() - t0, 0.45, "a call that is not datastash's never waits")


def _red_by_assertion(cls):
    """Red-first: a call that crashes because the feature is not built yet fails as an assertion, with the cause named."""
    def _callTestMethod(self, method):
        try:
            method()
        except (AssertionError, unittest.SkipTest):
            raise
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"not built yet: {type(e).__name__}: {e}") from e
    cls._callTestMethod = _callTestMethod
    return cls


for _c in list(globals().values()):
    if isinstance(_c, type) and issubclass(_c, unittest.TestCase) and _c.__module__ == __name__:
        _red_by_assertion(_c)


if __name__ == "__main__":
    unittest.main()
