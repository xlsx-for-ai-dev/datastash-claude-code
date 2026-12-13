#!/usr/bin/env python3
"""Offline tests for XLI-511 (owner 11-30, plugin 1.0.79), changed on purpose by XLI-956 (the narrow uninstall): the
uninstall deletes nothing; datastash remove NAME takes one agent out.
- /datastash:uninstall asks U-Q (U-Q-OUT when this computer has no sign-in). No list, no names; nothing is sent.
- Only the person's own TYPED yes (the person gate and the checker; never a piped, echoed or model-made yes) runs it: no
  datastash network call, nothing in datastash's own folder removed, `claude plugin uninstall` for the copy. The full run is
  in test_xli956_narrow.py.
- Any other answer changes nothing and sends nothing.
- datastash remove NAME (typed): one call, signed by the login itself; that agent's files here go to the trash.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli511.py"""
import hashlib
import hmac
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, EmailSignIn, ds  # noqa: E402
from test_install import ANSWER, KEY, OWN, WB  # noqa: E402
from computer_fixture import OnComputer, computer_sign_in  # noqa: E402

OWNER_QUESTION = ("Type **yes** to uninstall datastash from this computer. Your sign-in, workbooks and agents are kept. "
                  "To hand this computer to someone else, first sign it out: type **datastash logout** here, then type "
                  "**/datastash:uninstall** again.")  # XLI-956: U-Q
OLD = "77777777-0000-0000-0000-000000000001"  # an older agent on this computer, keyed through the connector back then
OLD_KEY, OLD_ANSWER = "ldgr_ag_" + "o" * 40, "dsag_" + "o" * 43


def mac_ok(p, action, typed, pid):
    """x-live's checkLoginProof for a login-signed action: the 7 fields, the login's own grant id as the agent, the MAC
    with the login's answer key over typedSyncInput."""
    if sorted(p) != ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"] or p["v"] != 1:
        return False
    if p["agent_id"] != GRANT or p["prompt_id"] != pid or p["typed_sha256"] != hashlib.sha256(typed.encode()).hexdigest():
        return False
    lines = [ds.TYPED_SYNC_LABEL, f"grant:{GRANT}", GRANT, action, pid, p["typed_sha256"], str(p["typed_at"]), str(p["iat"])]
    return hmac.compare_digest(p["mac"], hmac.new(LOGIN_ANSWER.encode(), "\n".join(lines).encode(), hashlib.sha256).hexdigest())


class Base511(EmailSignIn):
    def setUp(self):
        super().setUp()
        self.claude = []
        self.claude_rc = 0
        for k in ("_run_claude", "installed_entries"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))

        def run_claude(args, cwd=None):
            self.claude.append(tuple(args))
            return self.claude_rc
        ds._run_claude = run_claude
        ds.installed_entries = lambda root=None: (None, [{"scope": "user", "version": "1.0.79"}])
        self.answers[ds.AGENT_REMOVE_PATH] = (200, {"removed": True, "name": "old-helper", "agent_id": OLD, "run_id": "r"})
        ds.take_gone_outcome("s1")  # a line an earlier test's uninstall left for its own Stop hook (one temp folder)
        self.addCleanup(ds.take_gone_outcome, "s1")
        self.addCleanup(ds._mark_gone, False)  # XLI-956: an uninstall's tombstone never outlives its test

    def signed_in_with_two_agents(self):
        """This computer: signed in by the emailed code (web-app set up on that login) and an older agent keyed through
        the connector before the login-key flow (its key and answer key here, its own folder)."""
        self.signed_in_by_code()
        self.stop()
        old_folder = os.path.join(os.path.dirname(self.folder), "old-helper")
        os.makedirs(old_folder, exist_ok=True)
        ds.save_agent("old-helper", OLD, OLD_KEY, WB, old_folder)
        c = ds.read_json(ds.conf_path("old-helper"), {})
        c["answer_store"] = ds.save_agent_answer("old-helper", OLD_ANSWER)
        ds.write_private(ds.conf_path("old-helper"), json.dumps(c))
        self.calls.clear()

    def ask(self):
        v, pid = self.slash("/datastash:uninstall")
        self.assertEqual(v["decision"], "block")
        return v

    def answer(self, text, **kw):
        v, pid = self.prompt(text, **kw)
        if any(a[0][-1] == pid for a in self.spawned):
            self.check(pid)
        return v, pid

    def sent(self, path):
        return [c for c in self.calls if c[1] == path]

    def requests(self):
        return [c for c in self.calls if len(c) == 4]


class CodeOnComputer(OnComputer):
    """XLI-583: in the listed tests, the emailed code signs this computer in as its one sign-in (the computer sign-in
    fixture), so web-app is this folder's agent there with no key of its own; the older keyed agent stays as it was."""
    def setUp(self):
        super().setUp()
        if self.moved():
            computer_sign_in(self, save=False)


class UninstallAll(CodeOnComputer, Base511):
    """XLI-956 (changed on purpose): the question, the typed-yes gate and the person gate of the narrow uninstall."""
    ON_COMPUTER = (
        "test_any_other_answer_changes_nothing_and_sends_nothing",
    )  # XLI-583: on the computer sign-in fixture

    # --- the question -------------------------------------------------------------------------------------------------
    def test_the_question_is_u_q_word_for_word_and_sends_nothing(self):
        self.assertEqual(ds.UNINSTALL_QUESTION, OWNER_QUESTION)
        self.signed_in_with_two_agents()
        before = len(self.spawned)
        v = self.ask()
        self.assertEqual(v["reason"], ds._plain_typed(OWNER_QUESTION))
        self.assertNotIn("old-helper", v["reason"])  # no list, no names
        self.assertEqual(self.calls, [])
        self.assertEqual([a for a in self.spawned[before:] if "status-verify" in a[0]], [])  # nothing handed to the checker
        self.assertTrue(os.path.isdir(ds.CONF))

    def test_a_computer_that_is_not_signed_in_gets_the_out_question(self):
        self.installed()  # an agent here, but no login on this computer
        v = self.ask()
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_QUESTION_OUT))
        self.assertEqual(self.calls, [])

    # --- the typed yes ------------------------------------------------------------------------------------------------
    def test_a_typed_yes_uninstalls_here_and_keeps_everything(self):
        self.signed_in_with_two_agents()
        self.ask()
        v, _pid = self.answer("yes")
        self.assertIn(ds.UNINSTALL_RUN_LINE, v["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.requests(), [])  # no datastash network call
        self.assertIn(("stop", "web-app"), self.calls)
        self.assertIn(("stop", "old-helper"), self.calls)
        self.assertEqual(self.claude, [("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "user"),
                                       ("plugin", "marketplace", "remove", ds.MARKETPLACE_NAME)])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())
        self.assertEqual((ds.read_key("web-app"), ds.read_key("old-helper")), (KEY, OLD_KEY))
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(
            ds.UNINSTALL_DONE_LINE + " " + ds.UNINSTALL_WAIT_LINE))

    def test_any_other_answer_changes_nothing_and_sends_nothing(self):
        self.signed_in_with_two_agents()
        for text, blocked in (("no", True), ("cancel", True), ("yes please", False), ("what's left on my list?", False),
                              ("y e s", False), ("sure", False)):
            self.ask()
            v, _pid = self.answer(text)
            if blocked:
                self.assertEqual(v["reason"], ds.NOTHING_DELETED_LINE)
            else:
                self.assertEqual(v["systemMessage"], ds.NOTHING_DELETED_LINE)
                self.assertIn("did not answer yes", v["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.claude, [])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present() and ds.read_key("old-helper") == OLD_KEY)
        # the question is closed: a later yes is an ordinary prompt
        self.answer("yes")
        self.assertEqual(self.claude, [])
        self.assertFalse(os.path.exists(ds._gone_path()))

    def test_the_question_is_open_for_the_very_next_prompt_only(self):
        # XLI-511 r2 (L1): any datastash command typed after the question closes it too; a later yes uninstalls nothing
        self.signed_in_with_two_agents()
        for cmd in ("datastash sync", "datastash sync person@xli511.test", "datastash sync 123456",
                    "datastash fleet-key list", "datastash computers", "/datastash:install", "datastash install",
                    "make web-app private", "make web-app public", "datastash remove nobody"):
            with self.subTest(cmd=cmd):
                self.ask()
                self.answer(cmd)
                rec = ds.load_cmd("s1")
                self.assertNotEqual((rec or {}).get("kind"), "uninstall_all")
                self.answer("yes")
                self.assertEqual(self.claude, [])
                self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())  # (the stub's remove takes old-helper)
        # an ordinary prompt and then yes: still nothing
        self.ask()
        self.answer("what's on my list?")
        self.answer("y")
        self.assertEqual(self.claude, [])
        # yes as the very next prompt runs the uninstall
        self.ask()
        self.answer("yes")
        self.assertIn(("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "user"), self.claude)
        self.assertTrue(ds.login_present())  # the sign-in is kept

    def test_a_piped_echoed_or_sdk_yes_changes_nothing(self):
        self.signed_in_with_two_agents()
        self.ask()
        self.answer("yes", source="sdk")  # Claude Code wrote it, but not as typed by the person
        self.ask()
        self.hook(ds.cmd_prompt, {"session_id": "s1", "prompt": "yes", "hook_event_name": "UserPromptSubmit",
                                  "cwd": self.folder, "prompt_id": "piped-0000-1111", "transcript_path":
                                  self.transcript("s1")})  # a made-up hook input: no typed entry ever appears
        if any(a[0][-1] == "piped-0000-1111" for a in self.spawned):
            self.check("piped-0000-1111")
        self.assertEqual(self.claude, [])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())
        self.assertFalse(os.path.exists(ds._gone_path()))

    def test_a_yes_the_person_gate_refuses_starts_nothing(self):
        self.signed_in_with_two_agents()
        self.ask()
        real = ds.gate_refused
        self.addCleanup(setattr, ds, "gate_refused", real)

        def refused(prompt):
            ds._GATE["route"] = "headless"
            return True
        ds.gate_refused = refused
        v, pid = self.prompt("yes")
        self.assertEqual(v["decision"], "block")
        self.assertFalse(any(a[0][-1] == pid for a in self.spawned))  # no checker started for it
        self.assertEqual(self.claude, [])

    # --- cut short, then finished ---------------------------------------------------------------------------------------
    def test_no_claude_command_says_so_then_the_rerun_finishes(self):
        self.signed_in_with_two_agents()
        self.claude_rc = 127
        self.ask()
        self.answer("yes")
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(ds.UNINSTALL_NOCLAUDE_LINE))
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())
        self.claude_rc = 0
        self.assertEqual(self.ask()["reason"], ds._plain_typed(OWNER_QUESTION))  # no "stopped" head: a rerun just runs
        self.answer("yes")
        self.assertTrue(self.stop()["systemMessage"].startswith("datastash: " + ds._plain_typed(ds.UNINSTALL_DONE_LINE)))

    def test_the_same_computer_afterwards_keeps_its_sign_in_and_keys(self):
        self.signed_in_with_two_agents()
        self.ask()
        self.answer("yes")
        self.stop()
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present() and ds.email_login())  # nothing to sign in again
        self.assertEqual(ds.read_key("web-app"), KEY)
        self.assertEqual(ds.read_key("old-helper"), OLD_KEY)


class RemoveOne(CodeOnComputer, Base511):
    ON_COMPUTER = (
        "test_no_name_a_line_not_typed_and_an_unknown_name_change_nothing",
    )  # XLI-583: on the computer sign-in fixture; class (c), kept on this one:
    # test_after_a_remove_the_folder_installs_the_same_name_again_never_a_dash_2,
    # test_datastash_remove_takes_one_old_agent_out_signed_by_the_login

    def test_datastash_remove_takes_one_old_agent_out_signed_by_the_login(self):
        self.signed_in_with_two_agents()
        v, pid = self.answer("datastash remove old-helper")
        self.assertIn("Removing it.", v["hookSpecificOutput"]["additionalContext"])
        sent = self.sent(ds.AGENT_REMOVE_PATH)
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0][2], sent[0][3]["name"]), (ACCESS, "old-helper"))
        self.assertTrue(mac_ok(sent[0][3]["typed_proof"], "agent_remove:old-helper", "datastash remove old-helper", pid))
        self.assertEqual(self.stop()["systemMessage"], 'datastash: "old-helper" is removed from datastash.')  # no markdown
        self.assertIsNone(ds.read_key("old-helper"))  # its files went to the datastash trash
        self.assertTrue(os.listdir(ds.spare_trash_dir()))
        self.assertEqual(ds.read_key("web-app"), KEY)  # the other agent and this computer's login stay
        self.assertTrue(ds.login_present())

    def test_remove_name_clears_its_local_job_files_and_only_its_own(self):
        """XLI-514 (1.0.84): its jobs file, lock and paths file go to the trash, and 1.0.83's jobs-paths-<name>.json too;
        another agent's job files stay, and an agent named paths-X never takes X's old paths file (nor X paths-X's)."""
        self.signed_in_with_two_agents()
        st = ds.STATE
        own = {"jobs-old-helper.json": json.dumps({"jobs": {"sub:a1": {"id": "sub:a1"}}}),
               "jobs-old-helper.json.lock": "", "jobs-old-helper.paths.json": json.dumps({"sub:a1": "/x/a.jsonl"}),
               "jobs-paths-old-helper.json": json.dumps({"sub:a0": "/x/b.jsonl"})}  # 1.0.83's name for its paths file
        other = {"jobs-web-app.json": json.dumps({"jobs": {}}), "jobs-web-app.paths.json": json.dumps({}),
                 "jobs-paths-web-app.json": json.dumps({"jobs": {"sub:p1": {"id": "sub:p1"}}})}  # agent paths-web-app's jobs
        for n, body in {**own, **other}.items():
            ds.write_private(os.path.join(st, n), body)
        self.answer("datastash remove old-helper")
        self.stop()
        for n in own:
            self.assertFalse(os.path.exists(os.path.join(st, n)), n)
        for n in other:
            self.assertTrue(os.path.exists(os.path.join(st, n)), n)  # a jobs-shaped file is never taken for a paths file
        trashed = [f for d, _s, fs in os.walk(ds.spare_trash_dir()) for f in fs]
        self.assertIn("jobs-old-helper.json", trashed)
        self.assertIn("jobs-old-helper.paths.json", trashed)  # 1.0.83's entries joined it before the move
        # an agent named paths-X: X's old paths file moves to X's new name first, so removing paths-X never takes it
        ds.write_private(os.path.join(st, "jobs-paths-solo.json"), json.dumps({"sub:s1": "/x/s.jsonl"}))
        ds._jobs_old_paths_here("paths-solo")
        self.assertFalse(os.path.exists(os.path.join(st, "jobs-paths-solo.json")))
        self.assertEqual(ds.read_json(os.path.join(st, "jobs-solo.paths.json"), {}), {"sub:s1": "/x/s.jsonl"})

    def test_after_a_remove_the_folder_installs_the_same_name_again_never_a_dash_2(self):
        """XLI-511 (1.0.79 e2e R): the removed agent's name record keeps its folder and its folder link goes, so the next
        session there does not set it up under "-2" by itself, and /datastash:install there sends the same name first
        (datastash makes it a new agent: new id, no old key)."""
        self.signed_in_with_two_agents()
        old_folder = os.path.realpath(os.path.join(os.path.dirname(self.folder), "old-helper"))
        self.answer("datastash remove old-helper")
        self.stop()
        rows = ds.read_json(ds._last_names_path(), {})["names"]
        self.assertEqual([(r["name"], r["folders"]) for r in rows if r["name"] == "old-helper"], [("old-helper", [old_folder])])
        self.assertFalse(os.path.exists(ds.map_local_path(old_folder)))
        self.assertTrue(ds._folder_uninstalled(old_folder))
        self.assertIsNone(ds.auto_setup_name(old_folder, None))  # the session start never takes a "-2" there
        self.assertEqual(ds.auto_name(old_folder, None), ("name", "old-helper"))
        new = "77777777-0000-0000-0000-0000000000aa"
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": new, "name": "old-helper", "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": new, "name": "old-helper", "key": KEY, "answer_key": ANSWER})
        self.calls.clear()
        self.folder = old_folder
        self.session_in(self.folder)  # XLI-669: a session started in that folder
        _v, pid = self.slash("/datastash:install")
        self.check(pid)
        reg = self.sent(ds.AGENT_REGISTER_PATH)
        self.assertEqual([c[3]["name"] for c in reg], ["old-helper"])
        self.assertNotIn("agent_id", reg[0][3])  # a new agent: never the removed one's id
        self.assertEqual(ds.read_key("old-helper"), KEY)

    def test_the_question_and_brackets_typed_as_shown(self):
        self.signed_in_with_two_agents()
        self.ask()
        self.answer("datastash remove [old-helper]")
        self.assertEqual(self.sent(ds.AGENT_REMOVE_PATH)[0][3]["name"], "old-helper")
        self.assertEqual(self.claude, [])  # XLI-956: the question was closed; nothing was uninstalled

    def test_no_name_a_line_not_typed_and_an_unknown_name_change_nothing(self):
        self.signed_in_with_two_agents()
        for text in ("datastash remove", "datastash remove [agent name]"):
            v, _pid = self.answer(text)
            self.assertEqual(v["reason"], ds._plain_typed(ds.REMOVE_USAGE_LINE))
        self.answer("datastash remove old-helper", source="sdk")
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds.NOT_PERSON_LINE)
        self.assertEqual(self.sent(ds.AGENT_REMOVE_PATH), [])
        self.answers[ds.AGENT_REMOVE_PATH] = (404, {"error": "no_agent", "message": "No agent is named nobody. Nothing was removed."})
        self.answer("datastash remove nobody")
        self.assertEqual(self.stop()["systemMessage"], "datastash: No agent is named nobody. Nothing was removed.")
        self.assertEqual(ds.read_key("old-helper"), OLD_KEY)

    def test_in_a_terminal_it_only_says_where_to_type_it(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds.cmd_remove(["old-helper"]), 2)
        self.assertIn("in your own Claude Code session", out.getvalue())


def load_tests(loader, _tests, _pattern):
    """Only this card's own tests (the email sign-in's are run by test_email_signin.py)."""
    suite = unittest.TestSuite()
    for cls in (UninstallAll, RemoveOne):
        suite.addTests(cls(n) for n in loader.getTestCaseNames(cls) if n in cls.__dict__)
    return suite


if __name__ == "__main__":
    unittest.main()
