#!/usr/bin/env python3
"""Offline tests for XLI-1488 part T (plan v4, ~/x/ops/plans/xli-1488-plan.md, section c T and section i): a message sent
to a busy agent reaches it at its next tool call, not at its Stop hook.

The receiver's hook server (the host, XLI-1488 3a) already waits on the inbox for part M. When that wait answers with a
new message, the host marks the header pending; the next PreToolUse or PostToolUse answer adds it to the hook's
additionalContext ("new message from EPM, id N, kind ask") and records it as seen.
The server has no "seen" status and a "read" mark would stop the Stop-hook listener waking for the message, so
(PM ruling 12-31) T makes NO POST to /api/v1/agent/inbox/mark: "seen" is recorded locally in the host, and `hookc mem
inbox` lists that header with a numeric `seen_at` timestamp. Each header is shown once across Pre and Post. Builder notes (plan review v4): seen only,
never handled (the Stop hook's listen and the unanswered-message check still list it until it is answered); the header goes
in the plugin's own additionalContext only. The fake connector and host are test_xli1488_memory's.
Run: python3 -I test/test_xli1488_trip.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli1488_memory as mem  # noqa: E402  (its fake connector and host only; its own tests are not run again here)


def context(ans):
    """The additionalContext of one hook answer ('' when it printed none)."""
    out = (ans.get("out") or "").strip()
    if not out:
        return ""
    try:
        got = json.loads(out)
    except ValueError:
        return out
    return str((got.get("hookSpecificOutput") or {}).get("additionalContext") or "")


def find(obj, mid):
    """The dict about message mid anywhere in a parsed `mem inbox` line, or None."""
    if isinstance(obj, dict):
        if str(obj.get("id", obj.get("message_id"))) == str(mid):
            return obj
        obj = list(obj.values())
    if isinstance(obj, list):
        for x in obj:
            got = find(x, mid)
            if got is not None:
                return got
    return None


def shows(ans, mid):
    c = context(ans)
    return str(mid) in c and "EPM" in c and "ask" in c


class Trip(mem.MemBase):
    def marks(self, h):
        return [c for c in h.calls() if c["p"].startswith("/api/v1/agent/inbox/mark")]

    def arrive(self, h, mid):
        msgs = mem.inbox_msgs(0)
        msgs.append({"message_id": mid, "id": mid, "status": "new", "from_kind": "agent", "from": "EPM", "sender": "EPM",
                     "kind": "ask", "body": mem.SECRET_BODY, "text": mem.SECRET_BODY})
        h.update(messages=msgs)

    def wait_for_header(self, h, mid, event="PreToolUse", seconds=4):
        end = time.time() + seconds
        last = None
        while time.time() < end:
            last = h.tool(event)
            if shows(last, mid):
                return last
            time.sleep(0.05)
        self.fail(f"a new message (id {mid}) did not reach the next {event} answer within {seconds} s; last context: "
                  f"{context(last or {})!r}")

    def test_a_new_message_reaches_the_next_pre_tool_use_once(self):
        h = mem.Host(self, "sess-1488t1", state=mem.base_state(messages=[])).start()
        self.ready(h)
        self.assertFalse(shows(h.tool("PreToolUse"), 7001))  # nothing new yet
        self.arrive(h, 7001)
        self.wait_for_header(h, 7001)
        for event in ("PreToolUse", "PreToolUse", "PostToolUse", "PreToolUse"):  # shown once across Pre and Post
            self.assertFalse(shows(h.tool(event), 7001), f"the header showed again on {event}")
        self.assertEqual(self.marks(h), [], "T makes no POST to the inbox mark path (the server has no seen status)")
        got = find(mem.line(h.mem("inbox")), 7001)
        self.assertIsNotNone(got, "the shown message is still listed in `mem inbox` (it is not handled)")
        self.assertIsInstance(got.get("seen_at"), (int, float), f"the local seen record has a timestamp: {got!r}")
        self.assertGreater(got["seen_at"], 1e9)

    def test_a_header_met_first_by_post_is_not_shown_again_by_pre(self):
        h = mem.Host(self, "sess-1488t2", state=mem.base_state(messages=[])).start()
        self.ready(h)
        self.arrive(h, 7002)
        self.wait_for_header(h, 7002, "PostToolUse")
        self.assertFalse(shows(h.tool("PreToolUse"), 7002))
        self.assertFalse(shows(h.tool("PostToolUse"), 7002))
        self.assertEqual(self.marks(h), [], "no POST to the inbox mark path")

    def test_seen_is_not_handled_the_message_stays_listed_until_answered(self):
        h = mem.Host(self, "sess-1488t3", state=mem.base_state(messages=[])).start()
        self.ready(h)
        self.arrive(h, 7003)
        self.wait_for_header(h, 7003)
        self.assertIn("7003", h.until(["inbox"], "7003", 2), "a seen message still shows as unhandled in `mem inbox`")
        self.assertNotIn(mem.SECRET_BODY, context(h.tool("PreToolUse")))  # a header, never the body

    def test_the_header_is_the_plugins_own_context_and_other_hooks_output_is_kept(self):
        h = mem.Host(self, "sess-1488t4", state=mem.base_state(messages=[])).start()
        self.ready(h)
        self.arrive(h, 7004)
        ans = self.wait_for_header(h, 7004)
        got = json.loads(ans["out"])
        self.assertEqual(ans.get("code"), 0)
        self.assertEqual(got["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertIn("hookSpecificOutput", got)


if __name__ == "__main__":
    unittest.main()
