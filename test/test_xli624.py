#!/usr/bin/env python3
"""Offline tests for XLI-624: a folder agent on the computer's sign-in, woken by a message, reads its own inbox.
- The wake line names the folder agent and its agent workbook (it has no link file that names it).
- The session start's line names the folder agent, its workbook and its inbox count (with the read step when mail waits).
- `datastash status` lists this folder's agent (not "no linked agents on this machine").
- Agent A sends to folder agent B; B's listener wakes B; B reads exactly that message as B (the computer's sign-in plus
  B's folder) and marks it handled; A never sees it. Keyed agents are unchanged (their own tests).
A fake datastash here keeps one inbox per folder agent, worked out from the folder header, as x-live does. No network;
under test/harness.py.
Run: python3 -I test/test_xli624.py"""
import io
import json
import os
import sys
import unittest
import urllib.parse
from contextlib import redirect_stdout, redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_outbox import Base, ds  # noqa: E402  (the same harness and plugin copy)
from computer_fixture import MovedOnComputer, session_in  # noqa: E402
import harness  # noqa: E402

WB = "0b6a3f9e-1c2d-4e5f-8a9b-0c1d2e3f4a5b"
SID_A = "sess-624-agent-a-0001"
SID_B = "sess-624-agent-b-0002"


class FolderInboxes:
    """One inbox per folder agent, named by the folder header (its folder's base name is its label)."""

    def __init__(self):
        self.box = {}  # label -> [message]
        self.calls = []  # (method, path, label, session)
        self.marks = []  # (label, message_id, status)
        self.next_id = 100

    def who(self, key):
        assert isinstance(key, ds.ComputerCall), key  # never an agent key on this sign-in
        folder = key.headers.get(ds.FOLDER_HEADER)
        assert folder, "a folder agent's call names its folder"
        return os.path.basename(urllib.parse.unquote(folder))

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        me = self.who(key)
        self.calls.append((method, path.split("?", 1)[0], me, key.headers.get(ds.SESSION_HEADER)))
        base, _, q = path.partition("?")
        args = dict(urllib.parse.parse_qsl(q))
        if method == "GET" and base == ds.INBOX_PATH:
            assert args.get("workbook_id") == WB, args
            after = int(args.get("after") or 0)
            mine = [m for m in self.box.get(me, []) if m["message_id"] > after]
            cur = max([after] + [m["message_id"] for m in mine])
            return 200, "application/json", json.dumps({"inbox": me, "messages": mine, "cursor": str(cur)})
        if method == "POST" and base == ds.INBOX_PATH:
            self.next_id += 1
            m = {"message_id": self.next_id, "from": me, "subject": body.get("subject") or "", "message": body["message"],
                 "status": "new"}
            self.box.setdefault(body["to"], []).append(m)
            return 200, "application/json", json.dumps({"message_id": self.next_id})
        if method == "POST" and base == ds.INBOX_PATH + "/mark":
            mine = {m["message_id"]: m for m in self.box.get(me, [])}
            done = []
            for i in body["message_ids"]:
                if i in mine:  # only the caller's own inbox; another agent's message is not found
                    mine[i]["status"] = body["status"]
                    self.marks.append((me, i, body["status"]))
                    done.append(i)
            return 200, "application/json", json.dumps({"marked": done})
        raise AssertionError(f"unexpected call {method} {path}")


class WokenFolderAgent(MovedOnComputer, Base):
    COMPUTER = {"name": "agent-b", "wb": WB, "drop_keyed": "outbox-agent"}
    ON_COMPUTER = (
        "test_a_sends_to_b_b_is_woken_and_reads_exactly_that_message_as_b",
        "test_the_session_start_names_the_folder_agent_its_workbook_and_count",
        "test_status_lists_this_folders_agent",
        "test_the_session_start_names_the_folder_label_not_the_basename",
    )

    def setUp(self):
        super().setUp()
        self.b = os.path.realpath(self.folder)
        self.a = os.path.join(os.path.dirname(self.b), "agent-a")
        os.makedirs(self.a, exist_ok=True)
        ds.record_consent([self.a], [])
        self.inboxes = FolderInboxes()
        ds.http = self.inboxes.http
        for name, new in (("_session_pid", lambda: None), ("start_status_refresher", lambda *a, **k: None),
                          ("start_outbox_sender", lambda *a, **k: None), ("WAKE_MIN_SECONDS", 0)):
            self.saved.setdefault(name, getattr(ds, name))
            setattr(ds, name, new)
        self.env.setdefault("CLAUDE_CODE_SESSION_ID", os.environ.get("CLAUDE_CODE_SESSION_ID"))

    def as_folder(self, folder, sid):
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid
        session_in(ds, folder, sid, case=self)  # XLI-669: that folder's own Claude Code session

    def listen(self, folder, sid):
        session_in(ds, folder, sid, case=self)  # XLI-669: the listener of that folder's own session
        err = io.StringIO()
        with redirect_stderr(err):
            rc = ds.computer_listen({"session_id": sid, "cwd": folder}, folder, ds.this_session({"session_id": sid}))
        return rc, err.getvalue()

    def test_a_sends_to_b_b_is_woken_and_reads_exactly_that_message_as_b(self):
        self.as_folder(self.a, SID_A)
        code, _out, err = self.api("POST", ds.INBOX_PATH, {"workbook_id": WB, "to": "agent-b", "message": "hand-off: card 7"})
        self.assertEqual(code, 0, err)
        rc, line = self.listen(self.b, SID_B)
        self.assertEqual(rc, 2)  # B's session is woken
        self.assertIn('datastash: 1 new message from "agent-a"; read your inbox as "agent-b" (workbook ' + WB + ")", line)
        self.as_folder(self.b, SID_B)
        code, out, err = self.api("GET", f"{ds.INBOX_PATH}?workbook_id={WB}")
        self.assertEqual(code, 0, err)
        got = json.loads(out[out.index("{"):out.rindex("}") + 1])
        self.assertEqual([(m["from"], m["message"]) for m in got["messages"]], [("agent-a", "hand-off: card 7")])
        mid = got["messages"][0]["message_id"]
        code, _out, err = self.api("POST", ds.INBOX_PATH + "/mark",
                                   {"workbook_id": WB, "message_ids": [mid], "status": "handled"})
        self.assertEqual(code, 0, err)
        self.assertEqual(self.inboxes.marks, [("agent-b", mid, "handled")])
        reads = [c for c in self.inboxes.calls if c[0] == "GET"]
        self.assertTrue(reads and all(c[2] == "agent-b" for c in reads), reads)  # every read was B's own, as B
        self.assertEqual(reads[-1][3], SID_B)
        self.as_folder(self.a, SID_A)  # A never sees B's mail
        code, out, _err = self.api("GET", f"{ds.INBOX_PATH}?workbook_id={WB}")
        self.assertNotIn("hand-off: card 7", out)

    def test_the_session_start_names_the_folder_agent_its_workbook_and_count(self):
        self.as_folder(self.a, SID_A)
        self.api("POST", ds.INBOX_PATH, {"workbook_id": WB, "to": "agent-b", "message": "one"})
        self.as_folder(self.b, SID_B)
        old = ds.hook_input
        ds.hook_input = lambda: {"session_id": SID_B, "hook_event_name": "SessionStart", "cwd": self.b}
        try:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                ds.cmd_check([])
        finally:
            ds.hook_input = old
        ctx = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        self.assertIn(f'agent "agent-b" (this folder\'s agent on this computer\'s sign-in, workbook {WB}): 1 new message '
                      "in its inbox.", ctx)
        self.assertIn(f'read the inbox now with datastash api GET "{ds.INBOX_PATH}?workbook_id={WB}"', ctx)
        self.assertNotIn("not a datastash agent yet", ctx)
        st = ds.load_state(dict(ds.computer_agent(self.b), workbook_id=WB))  # told at the start: no second wake for it
        self.assertEqual((len(st["new"]), st["announced"]), (1, st["new"]))

    def test_the_session_start_names_the_folder_label_not_the_basename(self):
        """XLI-1096: when datastash gave this folder's agent a label, the start note names that label."""
        self.as_folder(self.a, SID_A)
        self.api("POST", ds.INBOX_PATH, {"workbook_id": WB, "to": "agent-b", "message": "one"})
        self.as_folder(self.b, SID_B)
        ds.write_private(ds._folder_identity_path(ds.computer_agent(self.b)["slug"]),
                         json.dumps({"sid": SID_B, "agent_id": "a", "label": "XPM"}))
        old = ds.hook_input
        ds.hook_input = lambda: {"session_id": SID_B, "hook_event_name": "SessionStart", "cwd": self.b}
        try:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                ds.cmd_check([])
        finally:
            ds.hook_input = old
        ctx = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
        self.assertIn('agent "XPM" (this folder\'s agent on this computer\'s sign-in', ctx)

    def status(self):
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_status([])
        return out.getvalue()

    def test_status_lists_this_folders_agent(self):
        self.as_folder(self.b, SID_B)
        n = len(self.inboxes.calls)
        text = self.status()  # local only: before its listener's first read the workbook is not known here
        self.assertEqual(len(self.inboxes.calls), n)
        self.assertNotIn("no linked agents on this machine", text)
        self.assertEqual(text.count("\n"), 1, text)
        self.assertTrue(text.startswith('"agent-b": workbook not known here yet (its listener learns it at its first '
                                        "read); this folder's agent on this computer's sign-in (no key of its own); "
                                        f"folders: {self.b}; "), text)
        self.as_folder(self.a, SID_A)
        self.api("POST", ds.INBOX_PATH, {"workbook_id": WB, "to": "agent-b", "message": "one"})
        self.assertEqual(self.listen(self.b, SID_B)[0], 2)
        self.as_folder(self.b, SID_B)
        text = self.status()
        self.assertIn(f'"agent-b": workbook {WB}; this folder\'s agent on this computer\'s sign-in (no key of its own); ',
                      text)
        self.assertIn("new: 1", text)


if __name__ == "__main__":
    unittest.main()
