#!/usr/bin/env python3
"""Offline tests for XLI-625: dds main on the computer's one sign-in makes the session the person's main.
- The typed dds main's mark (main-mark-<sid>.json) makes the session main only when this Claude Code process's own
  session record names the same session, and only on the computer's sign-in (a stray mark elsewhere is ignored).
- The mark picks the account's one agent workbook for the person's watch at once; with several or none, datastash main
  prints the existing lines and --workbook works in the marked session.
- In the marked session list calls the person's watch on the bare sign-in (no DDS-Folder); an unmarked folder session
  is still refused; the listener watches the person; the session's end drops the mark and the person's state.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli625.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_typed_sign_part2 as p2  # noqa: E402  (its own test classes are not run again here)
from test_email_signin import ACCESS, ds  # noqa: E402

WB = p2.WB
WB2 = "58fe674d-0df5-4d9b-b473-dffb08c39272"
SID = "sess-main-00000625"
SID2 = "sess-other-0000625"
PROC = [4242, "start-A"]  # test_install.Base's Claude Code process (ds._claude_chain)
ONE = {"agent_workbooks": [{"workbook_id": WB, "name": "Agents"}]}
TWO = {"agent_workbooks": [{"workbook_id": WB, "name": "Agents"}, {"workbook_id": WB2, "name": "Other agents"}]}


class Base(p2.Base):
    def setUp(self):
        super().setUp()
        self.env_sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
        self.addCleanup(self._put_env)
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID
        self.answers[ds.MAIN_SESSION_PATH] = (200, {"main": True})
        self.answers[ds.MAIN_SESSION_END_PATH] = (200, {"main": False, "ended": True})

    def _put_env(self):
        if self.env_sid is None:
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
        else:
            os.environ["CLAUDE_CODE_SESSION_ID"] = self.env_sid

    def me(self, sid=SID):
        return {"sid": sid, "proc": list(PROC), "chain": [list(PROC)]}

    def proc_names(self, sid):
        """This Claude Code process's own session record (SessionStart's note_session_folder)."""
        ds.write_private(ds._proc_map_path(PROC), json.dumps({"sid": sid, "folder": self.folder, "at": 1}))

    def main_typed(self, books=ONE):
        if books is not None:
            self.answers[ds.PERSON_WORKBOOKS_PATH] = (200, books)
        self.proc_names(SID)
        self.typed_phrase("dds main", sid=SID)
        self.assertTrue(ds.main_marked(SID))

    def run_cmd(self, fn, args=()):
        out, err = io.StringIO(), io.StringIO()
        code = None
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = fn(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def person_conf(self):
        return ds.read_json(ds.conf_path(ds.PERSON_SLUG), None)


class MarkedIsMain(Base):
    def test_marked_session_is_main(self):
        self.main_typed()
        self.assertTrue(ds.is_main_session(self.me()))
        _c, out, _e = self.run_cmd(ds.cmd_main)
        self.assertIn("this session is the person's datastash main: yes", out)

    def test_mark_needs_same_process_sid(self):
        self.main_typed()
        self.proc_names(SID2)  # the process's record names another session
        self.assertFalse(ds.is_main_session(self.me()))
        ds._drop(ds._proc_map_path(PROC))  # no record at all
        self.assertFalse(ds.is_main_session(self.me()))
        self.assertFalse(ds.is_main_session({"sid": SID, "proc": None, "chain": []}))  # the session id alone
        _c, out, _e = self.run_cmd(ds.cmd_main)
        self.assertIn("this session is the person's datastash main: no", out)

    def test_mark_ignored_without_computer_sign_in(self):
        self.main_typed()
        self.assertTrue(ds.is_main_session(self.me()))
        real = ds.computer_cred
        self.addCleanup(setattr, ds, "computer_cred", real)
        ds.computer_cred = lambda: False
        self.assertFalse(ds.is_main_session(self.me()))


class WorkbookPick(Base):
    def test_dds_main_mark_picks_the_one_workbook(self):
        self.main_typed(ONE)
        self.assertEqual(self.person_conf()["workbook_id"], WB)
        picks = [c for c in self.calls if c[1] == ds.PERSON_WORKBOOKS_PATH]
        self.assertEqual([(c[0], c[2]) for c in picks], [("GET", ACCESS)])  # the sign-in itself, no folder
        self.assertIn(ds.MAIN_READY, json.dumps(ds.read_json(ds._outcome_path(SID), {})))

    def test_two_workbooks_pick_none_and_main_says_several(self):
        self.main_typed(TWO)
        self.assertIsNone(self.person_conf())
        _c, out, _e = self.run_cmd(ds.cmd_main)
        self.assertIn("several agent workbooks; ask the person which one, then run datastash main --workbook ID", out)
        self.assertIn(WB2, out)
        code, out, err = self.run_cmd(ds.cmd_main, ["--workbook", WB2])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.person_conf()["workbook_id"], WB2)

    def test_no_workbook_still_ready(self):
        self.main_typed({"agent_workbooks": []})
        self.assertIsNone(self.person_conf())
        self.assertIn(ds.MAIN_READY, json.dumps(ds.read_json(ds._outcome_path(SID), {})))
        _c, out, _e = self.run_cmd(ds.cmd_main)
        self.assertIn("no agent workbook in this account yet: nothing to watch until one is made", out)

    def test_main_picks_once_when_the_mark_could_not(self):
        self.main_typed(None)  # datastash did not answer the pick at the mark (404 in the fake)
        self.assertIsNone(self.person_conf())
        self.answers[ds.PERSON_WORKBOOKS_PATH] = (200, ONE)
        _c, out, _e = self.run_cmd(ds.cmd_main)
        self.assertEqual(self.person_conf()["workbook_id"], WB)
        self.assertIn("person watch set up on this machine: yes", out)


class PersonCalls(Base):
    def test_list_in_marked_session_calls_person_watch_with_login_and_no_folder_header(self):
        self.main_typed(ONE)
        self.answers[f"{ds.PERSON_WATCH_PATH}?action=list&workbook_id={WB}"] = (200, {"items": []})
        code, _out, err = self.run_cmd(ds.cmd_list)
        self.assertEqual(code, 0, err)
        watch = [c for c in self.calls if c[1].startswith(ds.PERSON_WATCH_PATH)]
        self.assertEqual(len(watch), 1)
        self.assertEqual(watch[0][2], ACCESS)  # Bearer sign-in, never a ComputerCall: no DDS-Folder header
        self.assertNotIsInstance(watch[0][2], ds.ComputerCall)
        self.assertIn(f"workbook_id={WB}", watch[0][1])

    def test_unmarked_folder_session_list_still_refused(self):
        self.answers[ds.PERSON_WORKBOOKS_PATH] = (200, ONE)
        self.proc_names(SID)
        code, _out, err = self.run_cmd(ds.cmd_list)
        self.assertEqual(code, 1)
        self.assertIn('only the person\'s datastash main session acts as the person (the person types "datastash main")',
                      err)
        self.assertFalse([c for c in self.calls if c[1].startswith(ds.PERSON_WATCH_PATH)])


class ListenAndEnd(Base):
    def test_listen_start_in_marked_session_watches_person_no_install_notice(self):
        self.main_typed(ONE)
        seen, folder_listens = [], []
        saved = {k: getattr(ds, k) for k in ("_listen_loop", "computer_listen", "_session_pid")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        ds._listen_loop = lambda agent, s, sid, printer, me=None, mine=None, project=None: seen.append((agent, s)) or 0
        ds.computer_listen = lambda *a, **k: folder_listens.append(a) or 0
        ds._session_pid = lambda: None
        inp = {"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.folder}
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(ds._listen_start(inp, None, None), 0)
        self.assertEqual(folder_listens, [])
        self.assertEqual(len(seen), 1)
        self.assertTrue(ds.is_person(seen[0][0]))
        self.assertEqual(seen[0][1], f"{ds.PERSON_SLUG}-{SID}")
        self.assertNotIn("/datastash:install", err.getvalue())

    def test_session_end_drops_mark_and_person_state(self):
        self.main_typed(ONE)
        person_state = ds.state_path(f"{ds.PERSON_SLUG}-{SID}")
        ds.write_private(person_state, "{}")
        self.hook(ds.cmd_end, {"session_id": SID, "hook_event_name": "SessionEnd", "cwd": self.folder})
        self.assertFalse(ds.main_marked(SID))
        self.assertFalse(os.path.exists(person_state))
        self.assertEqual(len([c for c in self.calls if c[1] == ds.MAIN_SESSION_END_PATH]), 1)


if __name__ == "__main__":
    unittest.main()
