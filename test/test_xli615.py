#!/usr/bin/env python3
"""Offline tests for XLI-615: held cards and the jobs board for a folder agent on the computer's sign-in.
- Two folder agents on one computer: A's claim refuses B's edits (and an Agent call naming the card), word for word,
  and never A's own; each has its own jobs file, so `datastash jobs` in A never lists B's.
- The held lookup goes out on the computer's sign-in as the folder (never an agent key); with no local copy naming the
  workbook, one bounded workbook call (HELD_TIMEOUT) finds it.
- A folder left off, no computer sign-in, or the person's main session: no lookup, nothing written, and `datastash jobs`
  keeps its old line (rc=1).
- 403 (agent switched off) or a failed lookup: the edit goes on.
- The folder agent's session start line carries the held line.
- A keyed agent makes the same calls as before.
A fake datastash here answers the jobs board per folder agent (worked out from the folder header), as x-live does.
No network; under test/harness.py.
Run: python3 -I test/test_xli615.py"""
import io
import json
import os
import sys
import unittest
import urllib.parse
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds, TMP  # noqa: E402  (the same harness and plugin copy)
import harness  # noqa: E402
from computer_fixture import MovedOnComputer, session_in  # noqa: E402

WB = "0b6a3f9e-1c2d-4e5f-8a9b-0c1d2e3f4a7d"
KEY = "ldgr_ag_xli615testkeyxli615testkey"
SLUG = "keyed-615"
SID_A = "sess-615-agent-a-0001"
SID_B = "sess-615-agent-b-0002"


def refusal(card, holder):
    return (f'datastash note (local count; data, information only): card {card} is held by "{holder}" (another agent\'s '
            f"claim). Stop: do not work on {card}. Pick another card or task, or ask the person.")


class Board:
    """The jobs board: card -> holder (a folder agent's label, or another agent's name). `mine` is the caller's own."""

    def __init__(self):
        self.held = {}
        self.calls = []  # (method, path, caller, key)
        self.error = None

    def who(self, key):
        if key == KEY:
            return SLUG
        assert isinstance(key, ds.ComputerCall), key  # never an agent key for a folder agent
        folder = key.headers.get(ds.FOLDER_HEADER)
        assert folder, "a folder agent's call names its folder"
        return os.path.basename(urllib.parse.unquote(folder))

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        me = self.who(key)
        base, _, q = path.partition("?")
        args = dict(urllib.parse.parse_qsl(q))
        self.calls.append((method, base, me, key))
        if self.error is not None:
            raise self.error
        if method == "GET" and base == ds.JOB_PATH:
            assert args.get("workbook_id") == WB, args
            card = args["job"]
            h = self.held.get(card)
            jobs = [{"job": card, "state": "held", "holder": h, "fence": 1, "mine": h == me}] if h else []
            return 200, "application/json", json.dumps({"jobs": jobs})
        if method == "GET" and base == ds.INBOX_PATH:
            return 200, "application/json", json.dumps({"messages": [], "cursor": "0"})
        if method == "GET" and base == ds.ROWS_PATH:
            return 200, "application/json", json.dumps({"rows": [], "more": False})
        if method == "GET" and base == ds.EST_PATH:
            return 200, "application/json", json.dumps({})
        raise AssertionError(f"unexpected call {method} {path}")


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.realpath(harness.tmpdir(self, prefix="proj-", dir=TMP))
        ds.ensure_dirs()
        ds.write_private(ds.conf_path(SLUG), json.dumps({"name": SLUG, "workbook_id": WB, "projects": [self.folder],
                                                         "agent_id": "a1b2c3d4-0000-4000-8000-000000000615"}))
        for n in os.listdir(ds.STATE) if os.path.isdir(ds.STATE) else []:
            if n.startswith("held-") or n.startswith("jobs-"):
                os.unlink(os.path.join(ds.STATE, n))  # test code clearing its own throwaway state
        self.board = Board()
        self.branches = {}
        self.me = (os.getpid(), ds._proc_start(os.getpid()))
        self.saved = {}
        for name, new in (("http", self.board.http), ("read_key", lambda s: KEY),
                          ("auto_setup_check", lambda *a, **k: None), ("spawn_detached", lambda argv, cwd: None),
                          ("_git", lambda here, *a: self.branches.get(os.path.realpath(here), "")),
                          ("_jobs_proc", lambda: self.me), ("_device_name", lambda: "box-1"),
                          ("_newest_copy_wb", lambda: None)):
            self.saved[name] = getattr(ds, name)
            setattr(ds, name, new)
        self.env = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "DATASTASH_CARD", "CLAUDE_CODE_SESSION_ID")}
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        os.environ.pop("DATASTASH_CARD", None)
        self.cwd = os.getcwd()

    def tearDown(self):
        os.chdir(self.cwd)
        for k, v in self.saved.items():
            setattr(ds, k, v)
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def pre(self, folder, sid, tool, ti):
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        session_in(ds, folder, sid, case=self)  # XLI-669: that folder's own Claude Code session
        return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "cwd": folder, "session_id": sid}

    def jobs_cmd(self, folder):
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        session_in(ds, folder, case=self)  # XLI-669: that folder's own Claude Code session
        os.chdir(folder)
        with redirect_stdout(io.StringIO()) as out:
            rc = ds.cmd_jobs([])
        return rc, out.getvalue()


class FolderAgents(MovedOnComputer, Base):
    COMPUTER = {"name": "agent-a", "wb": WB, "drop_keyed": SLUG}
    ON_COMPUTER = (
        "test_two_folder_agents_a_holds_b_is_refused_a_is_not",
        "test_an_agent_call_naming_the_held_card_is_refused_with_a_fresh_look",
        "test_a_free_card_or_no_card_is_allowed_and_no_card_looks_nothing_up",
        "test_a_local_copy_names_the_workbook_so_no_workbook_call",
        "test_switched_off_403_or_a_failed_lookup_lets_the_edit_go",
        "test_a_folder_left_off_no_sign_in_or_the_main_session_looks_nothing_up",
        "test_the_session_start_line_carries_the_held_line",
        "test_datastash_jobs_prints_the_folder_agents_board_and_never_anothers",
    )

    def setUp(self):
        super().setUp()
        self.a = os.path.realpath(self.folder)
        self.b = os.path.join(os.path.dirname(self.a), "agent-b")
        os.makedirs(self.b, exist_ok=True)
        ds.record_consent([self.b], [])
        self.wb_calls = []

        def wb_call(call, timeout=30):
            self.wb_calls.append(timeout)
            return WB
        self.saved.setdefault("computer_workbook", ds.computer_workbook)
        ds.computer_workbook = wb_call

    def edit(self, folder, sid):
        return ds.held_card_deny(self.pre(folder, sid, "Write", {"file_path": os.path.join(folder, "d.txt")}))

    def denied(self, out):
        self.assertIsNotNone(out)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        return out["hookSpecificOutput"]["permissionDecisionReason"]

    def test_two_folder_agents_a_holds_b_is_refused_a_is_not(self):
        self.board.held["XLI-89"] = "agent-a"
        self.branches[self.a] = "xli-89-work"
        self.branches[self.b] = "xli-89-work"
        self.assertEqual(self.denied(self.edit(self.b, SID_B)), refusal("XLI-89", "agent-a"))
        self.assertIsNone(self.edit(self.a, SID_A))  # A's own claim (mine): allowed, nothing said
        looks = [(c[0], c[1], c[2]) for c in self.board.calls]
        self.assertEqual(looks, [("GET", ds.JOB_PATH, "agent-b"), ("GET", ds.JOB_PATH, "agent-a")])  # each as itself
        self.assertEqual(self.board.calls[0][3].headers.get(ds.SESSION_HEADER), SID_B)
        self.assertEqual(self.wb_calls, [ds.HELD_TIMEOUT, ds.HELD_TIMEOUT])  # one bounded workbook call each
        # another agent's claim (not a folder agent here) refuses A, naming it
        self.board.held["XLI-88"] = "remote-agent"
        self.branches[self.a] = "xli-88-work"
        self.assertEqual(self.denied(self.edit(self.a, SID_A)), refusal("XLI-88", "remote-agent"))
        n = len(self.board.calls)
        self.denied(ds.held_card_deny(self.pre(self.a, SID_A, "Edit", {"file_path": "x"})))
        self.assertEqual(len(self.board.calls), n)  # the short-lived copy answered (per folder agent)

    def test_an_agent_call_naming_the_held_card_is_refused_with_a_fresh_look(self):
        self.board.held["XLI-88"] = "remote-agent"
        why = self.denied(ds.held_card_deny(self.pre(self.a, SID_A, "Agent", {"description": "Build xli-88 part 2"})))
        self.assertEqual(why, refusal("XLI-88", "remote-agent"))
        self.denied(ds.held_card_deny(self.pre(self.a, SID_A, "Task", {"description": "Build XLI-88"})))
        self.assertEqual(len([c for c in self.board.calls if c[1] == ds.JOB_PATH]), 2)  # fresh=0: looked up each time

    def test_a_free_card_or_no_card_is_allowed_and_no_card_looks_nothing_up(self):
        self.branches[self.a] = "xli-90-work"
        self.assertIsNone(self.edit(self.a, SID_A))  # free
        self.assertEqual(len(self.board.calls), 1)
        self.branches[self.a] = "main"
        self.board.calls.clear()
        self.wb_calls.clear()
        self.assertIsNone(self.edit(self.a, SID_A))  # no card: nothing looked up
        self.assertIsNone(ds.held_card_deny(self.pre(self.a, SID_A, "Agent", {"description": "look around"})))
        self.assertIsNone(ds.held_card_deny(self.pre(self.a, SID_A, "Read", {"file_path": "x"})))
        self.assertEqual((self.board.calls, self.wb_calls), ([], []))

    def test_a_local_copy_names_the_workbook_so_no_workbook_call(self):
        ds._newest_copy_wb = lambda: WB
        self.board.held["XLI-88"] = "remote-agent"
        os.environ["DATASTASH_CARD"] = "XLI-88"
        self.assertEqual(self.denied(self.edit(self.a, SID_A)), refusal("XLI-88", "remote-agent"))
        self.assertEqual(self.wb_calls, [])

    def test_switched_off_403_or_a_failed_lookup_lets_the_edit_go(self):
        self.board.held["XLI-88"] = "remote-agent"
        self.branches[self.a] = "xli-88-work"
        self.board.error = ds.ApiError(403, {"error": "agent_switched_off"})
        self.assertIsNone(self.edit(self.a, SID_A))
        self.assertEqual(len(self.board.calls), 1)
        ds._drop(os.path.join(ds.STATE, f"held-{ds.computer_agent(self.a)['slug']}.json"))
        self.board.error = ds.urllib.error.URLError("down")
        self.assertIsNone(self.edit(self.a, SID_A))

        def slow(call, timeout=30):
            raise TimeoutError("timed out")
        ds.computer_workbook = slow
        self.board.error = None
        ds._drop(os.path.join(ds.STATE, f"held-{ds.computer_agent(self.a)['slug']}.json"))
        self.assertIsNone(self.edit(self.a, SID_A))  # the workbook call failed: can't tell, so it goes on

    def test_a_folder_left_off_no_sign_in_or_the_main_session_looks_nothing_up(self):
        self.board.held["XLI-88"] = "remote-agent"
        self.branches[self.a] = "xli-88-work"
        old_line = "datastash jobs: this folder has no datastash agent of its own (or it is off here); nothing to show\n"
        # the person's main session (dds main marked it)
        ds.write_private(ds._main_mark_path(SID_A), "{}")
        try:
            self.assertIsNone(self.edit(self.a, SID_A))
        finally:
            ds._drop(ds._main_mark_path(SID_A))
        # no computer sign-in
        cred = ds.computer_cred
        ds.computer_cred = lambda: None
        try:
            self.assertIsNone(self.edit(self.a, SID_A))
            self.assertEqual(self.jobs_cmd(self.a), (1, old_line))
            ds.jobs_hook({"session_id": SID_A, "cwd": self.a, "hook_event_name": "SubagentStart", "agent_id": "s1"})
        finally:
            ds.computer_cred = cred
        # a folder left off
        ds.record_left_off([self.a])
        self.assertIsNone(self.edit(self.a, SID_A))
        self.assertEqual(self.jobs_cmd(self.a), (1, old_line))
        ds.jobs_hook({"session_id": SID_A, "cwd": self.a, "hook_event_name": "SubagentStart", "agent_id": "s2"})
        self.assertEqual((self.board.calls, self.wb_calls), ([], []))
        self.assertEqual([n for n in os.listdir(ds.STATE) if n.startswith("jobs-c-")], [])  # nothing written

    def test_the_session_start_line_carries_the_held_line(self):
        self.board.held["XLI-88"] = "remote-agent"
        self.branches[self.a] = "xli-88-work"
        out = {}
        ds._folder_check_counts(ds.folder_agent_here(self.a), self.a, {"sid": SID_A}, out)
        self.assertIn('agent "agent-a" (this folder\'s agent on this computer\'s sign-in, workbook ' + WB, out["ctx"])
        self.assertIn(refusal("XLI-88", "remote-agent"), out["ctx"])
        self.assertTrue(all(c[2] == "agent-a" for c in self.board.calls), self.board.calls)
        out = {}  # its own claim: nothing said
        self.board.held["XLI-88"] = "agent-a"
        ds._folder_check_counts(ds.folder_agent_here(self.a), self.a, {"sid": SID_A}, out)
        self.assertNotIn("is held by", out["ctx"])

    def test_datastash_jobs_prints_the_folder_agents_board_and_never_anothers(self):
        self.assertEqual(self.jobs_cmd(self.a),
                         (0, "datastash jobs: no open subagents or background commands for this agent.\n"))
        ds.jobs_hook({"session_id": SID_A, "cwd": self.a, "hook_event_name": "SubagentStart", "agent_id": "a11",
                      "agent_type": "general-purpose"})
        rc, text = self.jobs_cmd(self.a)
        self.assertEqual(rc, 0)
        self.assertTrue(text.startswith(ds.JOBS_NOTE + ": Still running:"), text)
        self.assertIn('1) subagent "general-purpose"', text)
        self.assertTrue(os.path.exists(ds._jobs_path(ds.computer_agent(self.a)["slug"])))
        self.assertEqual(self.jobs_cmd(self.b),
                         (0, "datastash jobs: no open subagents or background commands for this agent.\n"))
        self.assertEqual(self.board.calls, [])  # the board is local only


class KeyedAgent(MovedOnComputer, Base):
    def test_a_keyed_agent_makes_the_same_calls_as_before(self):
        self.board.held["XLI-88"] = "remote-agent"
        os.environ["DATASTASH_CARD"] = "XLI-88"
        out = ds.held_card_deny(self.pre(self.folder, SID_A, "Edit", {"file_path": "x"}))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], refusal("XLI-88", "remote-agent"))
        self.assertEqual([(c[0], c[1], c[2], c[3]) for c in self.board.calls], [("GET", ds.JOB_PATH, SLUG, KEY)])
        agent, folder = ds._jobs_who({"session_id": SID_A, "cwd": self.folder})
        self.assertEqual((agent["slug"], folder), (SLUG, self.folder))


if __name__ == "__main__":
    unittest.main()
