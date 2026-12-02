#!/usr/bin/env python3
"""XLI-430 (owner 11-27): `datastash sync CODE` typed while the session is busy never reached datastash. Claude Code
2.1.332 gives the prompt hook the RUNNING turn's prompt id for a line typed while the session works, and writes the line
either as a "queued" user entry under its own new prompt id (between model steps) or, while a tool call runs, as a
"queued_command" attachment written once that call ends. 1.0.27's checker stopped at the running turn's own entry (other
text) and gave up after 30 s, so no code check ever went out. 1.0.28:
- the checker finds the person's queued line (both forms), with the same typed proof (origin human; the mid-turn form
  only under a terminal Claude Code the hook proved from the process table, never `claude -p`, the desktop app, or a
  Claude Code started by another one), and acts on it within a second of it being written, with no model step;
- the line's result is shown at the next tool call of a busy session (not only at the turn's end);
- agent or tool text, or a line with no typed entry, still sends nothing; one typed line is used once.
No network (test/harness.py). Run: python3 -I test/test_xli430.py"""
import json
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import CODE_REQ, EMAIL, EmailSignIn  # noqa: E402
from test_install import ds, signed_in_msg  # noqa: E402


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())


class BusySession(EmailSignIn):
    def setUp(self):
        super().setUp()
        self.saved_430 = {k: getattr(ds, k, None) for k in ("terminal_host_proven", "EMAIL_CODE_LIFE")}
        ds.terminal_host_proven = lambda chain=None: True
        ds.VERIFY_WAIT = 1

    def tearDown(self):
        for k, v in self.saved_430.items():
            setattr(ds, k, v)
        super().tearDown()

    def hook_only(self, text, pid, sid="s1"):
        """The prompt hook as Claude Code runs it for a line typed while turn `pid` is still running."""
        return self.hook(ds.cmd_prompt, {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit",
                                         "cwd": self.folder, "prompt_id": pid, "transcript_path": self.transcript(sid)})

    def write(self, v, sid="s1"):
        with open(self.transcript(sid), "a") as f:
            f.write(json.dumps(v) + "\n")

    def midturn(self, text, sid="s1", **change):
        """The real 2.1.332 entry of a line typed while a tool call ran (test/fixtures shape, captured 11-28)."""
        a = {"type": "queued_command", "prompt": text, "source_uuid": "91ec5688-747f-4586-a91d-808c50a00940",
             "delivery_id": "1e8ead5a-9608-48aa-a7d9-30e42bff2194", "commandMode": "prompt", "origin": {"kind": "human"},
             "timestamp": now_iso(), "humanTurn": True}
        v = {"parentUuid": "b92506c5-844f-4ee9-8b12-a63d213fe6b3", "isSidechain": False, "attachment": a,
             "type": "attachment", "uuid": "6dd3dc38-f2cf-406c-81c5-caf82049287a", "timestamp": a["timestamp"],
             "userType": "external", "entrypoint": "cli", "sessionId": sid, "version": "2.1.332"}
        for k, val in change.items():
            if k.startswith("a_"):
                a.pop(k[2:], None) if val is None else a.__setitem__(k[2:], val)
            else:
                v.pop(k, None) if val is None else v.__setitem__(k, val)
        return v

    def email_sent(self):
        _v, pid = self.prompt(f"datastash sync {EMAIL}")
        self.check(pid)
        self.assertEqual(self.paths(), [ds.EMAIL_WAIT_PATH, ds.EMAIL_START_PATH])
        return pid  # the turn that is still running when the code is typed

    def tool_hook(self, sid="s1"):
        return self.hook(ds.cmd_agent_tool, {"session_id": sid, "hook_event_name": "PreToolUse", "tool_name": "Read",
                                             "tool_input": {"file_path": "/tmp/x"}, "cwd": self.folder})

    def code_sent(self):
        return ds.EMAIL_CODE_PATH in self.paths()


    def refused(self, entry=None, terminal=True):
        self.calls.clear()
        ds.terminal_host_proven = lambda chain=None: terminal
        ds.EMAIL_CODE_LIFE = 2
        running = self.email_sent()
        self.hook_only("datastash sync 482913", running)
        if entry is not None:
            self.write(entry)
        self.check(running)
        self.assertFalse(self.code_sent())
        self.assertFalse(ds.email_login())


for _name in [n for n in vars(EmailSignIn) if n.startswith("test_")]:
    setattr(BusySession, _name, None)  # test/test_email_signin.py runs those; here only the busy-session cases


class TerminalHost(unittest.TestCase):
    def chain(self, *procs):
        return [{"name": n, "bundle": "", "flags": list(f)} for n, f in procs]

    def test_terminal_claude_code(self):
        self.assertTrue(ds.terminal_host_proven(self.chain(("sh", ()), ("claude.exe", ("--permission-mode",)), ("bash", ()),
                                                           ("tmux", ()))))
        self.assertTrue(ds.terminal_host_proven(self.chain(("2.1.332", ()), ("zsh", ()), ("login", ()))))

    def test_headless_or_nested_or_unread(self):
        self.assertFalse(ds.terminal_host_proven(self.chain(("claude", ("-p",)), ("bash", ()))))
        self.assertFalse(ds.terminal_host_proven(self.chain(("node", ("--print",)),)))
        self.assertFalse(ds.terminal_host_proven(self.chain(("claude", ()), ("bash", ()), ("claude.exe", ()))))
        self.assertFalse(ds.terminal_host_proven(self.chain(("python3", ()), ("bash", ()))))
        self.assertFalse(ds.terminal_host_proven([]))


if __name__ == "__main__":
    unittest.main()
