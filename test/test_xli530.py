#!/usr/bin/env python3
"""Offline tests for XLI-530 (plugin 1.0.94), setup stage 1: nothing a person does twice can break setup, and success is
unmistakable.
- Item 1: a sign-in typed on a computer already signed in with the same email changes nothing (no request, no code, no
  new login, no _save_login) and says "Already signed in as <agent> on <computer>"; the exact 12-01 sequence (three
  sign-ins on one computer) ends with one agent and one login. Another email, or a login that can't tell (before 1.0.94),
  asks one fixed question; only the same line typed again within 10 minutes signs in anew. A login datastash ended
  (401) signs in again as before.
- Item 2: after an accepted code one success block (Signed in, the computer, the agent, nothing more to do); a success
  is never a blocked prompt; every line the prompt hook still answers by blocking starts with "This is not an error.";
  a step still running at the turn's end, or a line the checker could not confirm, says so in a fixed line.
- Item 3: on a computer not signed in, just the email, then just the code, sign in (the typed-proof check as always);
  on a signed-in computer an email alone is an ordinary prompt. "datastash:install" without its slash and "dds install"
  are the install line too.
- Item 4: a session restarted between the email and the code finishes it with the same code.
- Item 5a: the register / key refusal never opens or prints the confirm page (test_plugin.py has its own case too).
- Item 6: in an agent's own session, ledger_inbox_read and ledger_inbox_mark with no agent_id carry that agent's proof
  (the server answers its own inbox only); the person's main session and another agent_id carry none.
- Item 7: the sign-in lines use the dds form.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli530.py"""
import io
import json
import os
import sys
import time
import unittest
import uuid
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as tes  # noqa: E402  (the module, so its own tests are not collected here)
from test_email_signin import EMAIL, ds  # noqa: E402
from test_install import signed_in_msg  # noqa: E402

OTHER = "someone-else@example.com"


class StageOne(tes.EmailSignIn):
    def signed_in(self):
        """The person's first sign-in on this computer (email, then code) in session s1."""
        self.signed_in_by_code()
        self.assertEqual(self.stop()["systemMessage"], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))
        return ds.read_json(ds.LOGIN_FILE, {}).get("login_id")

    def sign_in_again(self, line, sid):
        v, pid = self.prompt(line, sid=sid)
        n = len(self.calls)
        self.check(pid)
        return v, self.stop(sid), self.calls[n:]

    def saves(self):
        got = []
        real = ds._save_login
        ds._save_login = lambda *a, **k: got.append(1) or real(*a, **k)
        self.addCleanup(setattr, ds, "_save_login", real)
        return got

    # item 1
    def test_the_12_01_sequence_ends_with_one_agent_and_one_login(self):
        lid = self.signed_in()  # 18:31
        saved = self.saves()
        computer = ds._device_name()
        for sid in ("s2", "s3"):  # 18:33 and 18:46, in the same folder
            v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", sid)
            self.assertEqual(v["systemMessage"], ds.CHECKING_LOGIN_LINE)
            self.assertEqual(out["systemMessage"], f"datastash: Already signed in as web-app on {computer}. "
                                                   + ds.ALREADY_SAME_TAIL)
            paths = [c[1] for c in calls]
            self.assertNotIn(ds.EMAIL_WAIT_PATH, paths)
            self.assertNotIn(ds.EMAIL_START_PATH, paths)
            self.assertNotIn(ds.DEVICE_TOKEN_PATH, paths)
        self.assertEqual(saved, [])  # no _save_login, so no new login id
        self.assertEqual(ds.read_json(ds.LOGIN_FILE, {}).get("login_id"), lid)
        self.assertEqual([a["name"] for a in ds.all_agents() if not ds.is_person(a)], ["web-app"])
        self.assertIsNotNone(ds.read_key("web-app"))
        self.assertEqual(self.paths().count(ds.AGENT_REGISTER_PATH), 1)
        self.assertEqual(self.paths().count(ds.DEVICE_TOKEN_PATH), 1)
        # the agent's session reads only its own inbox: its proof rides on a read with no agent_id
        inp = {"hook_event_name": "PreToolUse", "tool_name": "mcp__plugin_datastash_datastash__ledger_inbox_read",
               "tool_input": {"workbook_id": tes.WB}, "session_id": "s3", "cwd": self.folder}
        got = ds.proof_binding(inp, inp["tool_input"])
        self.assertEqual(got[ds.PROOF_ARG], ds.read_proof("web-app"))

    def test_every_form_of_the_sign_in_is_the_same_no_op(self):
        self.signed_in()
        saved = self.saves()
        for i, line in enumerate((f"datastash sync {EMAIL}", f"sync dds {EMAIL}", EMAIL.upper(), f"/datastash:install {EMAIL}")):
            v, pid = (self.slash(line, sid=f"t{i}") if line.startswith("/") else self.prompt(line, sid=f"t{i}"))
            if line == EMAIL.upper():
                self.assertIsNone(v)  # a bare email on a signed-in computer is an ordinary prompt: nothing done
                continue
            if "sync" in line:
                self.check(pid)
            out = self.stop(f"t{i}")
            self.assertIn("Already signed in" if "sync" in line else ds.ALREADY_SIGNED_IN_LINE,
                          json.dumps(out) + json.dumps(v))
        self.assertEqual(saved, [])
        self.assertNotIn(ds.EMAIL_START_PATH, self.paths()[2:])

    def test_another_email_asks_once_and_only_the_same_line_again_switches(self):
        self.signed_in()
        _v, out, calls = self.sign_in_again(f"dds sync {OTHER}", "s2")
        self.assertIn("with a different email. Nothing changed.", out["systemMessage"])
        self.assertIn("type the same line again within 10 minutes", out["systemMessage"])
        self.assertNotIn(ds.EMAIL_START_PATH, [c[1] for c in calls])
        _v, out, calls = self.sign_in_again(f"dds sync {OTHER}", "s2")  # the person's own second line: the switch
        self.assertEqual([c[1] for c in calls if c[1].startswith("/api/v1/device/email")],
                         [ds.EMAIL_WAIT_PATH, ds.EMAIL_START_PATH])
        self.assertEqual(out["systemMessage"], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))

    def test_the_question_lapses_and_a_different_email_never_counts(self):
        self.signed_in()
        self.sign_in_again(f"dds sync {OTHER}", "s2")
        _v, out, calls = self.sign_in_again(f"dds sync third@example.com", "s2")  # another email: asked again
        self.assertIn("Nothing changed", out["systemMessage"])
        self.assertNotIn(ds.EMAIL_START_PATH, [c[1] for c in calls])
        rec = ds._read_private_json(ds._switch_ask_file())
        ds.write_private(ds._switch_ask_file(), json.dumps(dict(rec, until=int(time.time()) - 1)))
        _v, out, calls = self.sign_in_again(f"dds sync third@example.com", "s2")  # too late: asked again
        self.assertNotIn(ds.EMAIL_START_PATH, [c[1] for c in calls])
        self.assertNotIn(EMAIL, json.dumps(ds._read_private_json(ds._switch_ask_file())))  # a digest only

    def test_a_login_from_before_1_0_94_asks_before_any_new_sign_in(self):
        self.signed_in()
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": int(time.time())}))  # no email digest kept
        self.assertIsNone(ds._login_email_matches(EMAIL))
        _v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", "s2")
        self.assertIn("Already signed in as web-app", out["systemMessage"])
        self.assertIn("Only if that is another datastash account", out["systemMessage"])
        self.assertNotIn(ds.EMAIL_START_PATH, [c[1] for c in calls])

    def test_a_login_datastash_ended_signs_in_again(self):
        self.signed_in()
        self.answers[ds.COMPUTERS_PATH] = (401, {"error": "not_signed_in"})
        _v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", "s2")
        self.assertIn(ds.EMAIL_START_PATH, [c[1] for c in calls])
        self.assertEqual(out["systemMessage"], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))

    def test_datastash_unreachable_changes_nothing(self):
        self.signed_in()
        del self.answers[ds.EMAIL_WAIT_PATH]
        self.answers[ds.COMPUTERS_PATH] = (503, {})
        _v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", "s2")
        self.assertIn("Already signed in", out["systemMessage"])
        self.assertNotIn(ds.EMAIL_WAIT_PATH, [c[1] for c in calls])

    def test_the_login_keeps_a_salted_digest_never_the_email(self):
        self.signed_in()
        with open(ds.EMAIL_LOGIN_FILE) as f:
            text = f.read()
        self.assertNotIn(EMAIL, text)
        self.assertTrue(ds._login_email_matches(EMAIL))
        self.assertTrue(ds._login_email_matches("  " + EMAIL.upper()))
        self.assertFalse(ds._login_email_matches(OTHER))

    # item 2
    def test_the_success_block_names_the_computer_and_the_agent(self):
        self.signed_in_by_code()
        msg = self.stop()["systemMessage"]
        first = msg.split("\n")
        self.assertEqual(first[:4], ["datastash: " + ds.SIGNED_IN_HEAD, "Computer: " + ds._device_name(),
                                     "Agent: web-app", ds.NEXT_SESSION_LINE])
        self.assertNotIn("error", msg.lower())
        self.assertNotIn("Not done", msg)

    def test_no_agent_in_this_folder_still_one_block(self):
        self.assertEqual(ds.signed_in_block("s1", None, None).split("\n"),
                         [ds.SIGNED_IN_HEAD, "Computer: " + ds._device_name(), ds.SIGNED_IN_NO_AGENT, ds.NEXT_SESSION_LINE])

    def test_every_blocked_answer_starts_with_this_is_not_an_error(self):
        blocked = json.dumps({"decision": "block", "reason": "Not done: x.", "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}) + "\n"
        once = ds.not_error_head(blocked)
        self.assertTrue(json.loads(once)["reason"].startswith("This is not an error."))
        self.assertEqual(json.loads(once)["reason"], ds.NOT_ERROR_HEAD + "\nNot done: x.")
        self.assertEqual(ds.not_error_head(once), once)  # never twice
        quiet = json.dumps({"systemMessage": "x", "hookSpecificOutput": {"hookEventName": "UserPromptSubmit"}})
        self.assertEqual(ds.not_error_head(quiet), quiet)
        self.assertEqual(ds.not_error_head(""), "")
        # the real hook: the example address is a blocked answer
        self.typed("s1", "hello", str(uuid.uuid4()))  # the session's transcript exists
        ds.hook_input = lambda: {"session_id": "s1", "prompt": "dds sync you@email.com", "hook_event_name":
                                 "UserPromptSubmit", "cwd": self.folder, "prompt_id": str(uuid.uuid4()),
                                 "transcript_path": self.transcript("s1")}
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_prompt([])
        v = json.loads(out.getvalue())
        self.assertEqual(v["decision"], "block")
        self.assertTrue(v["reason"].startswith("This is not an error."))

    def test_a_step_still_running_at_the_turns_end_says_so(self):
        ds.login_step_wait = lambda sid, limit=0: "timeout"
        self.addCleanup(setattr, ds, "login_step_wait", self.saved_wait)
        out = self.stop()
        self.assertEqual(out["systemMessage"], "datastash: " + ds.STILL_CHECKING_LINE)

    def test_a_line_the_checker_cannot_confirm_says_so(self):
        ds.find_typed = lambda *a, **k: None
        self.addCleanup(setattr, ds, "EMAIL_CODE_LIFE", ds.EMAIL_CODE_LIFE)
        ds.EMAIL_CODE_LIFE = 2  # a line typed mid-turn is looked for while its code could be used: short here
        self.addCleanup(setattr, ds, "find_typed", self.saved_find)
        _v, pid = self.prompt(f"dds sync {EMAIL}")
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds.NOT_CONFIRMED_LINE)
        self.assertEqual(self.calls, [])

    # item 3
    def test_just_the_email_then_just_the_code(self):
        v, pid = self.prompt(EMAIL)
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], "datastash: Check your email for a 6-digit code. Then type just "
                                                       "the code here.")
        v, pid = self.prompt("482913")
        self.assertEqual(v["systemMessage"], ds.CHECKING_CODE_LINE)
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))
        self.assertTrue(ds.login_present() and ds.email_login())
        self.assertEqual(self.calls[2][3], {"device_code": tes.CODE_REQ, "code": "482913"})

    def test_six_digits_with_no_open_request_are_an_ordinary_prompt(self):
        v, _pid = self.prompt("482913")
        self.assertIsNone(v)
        self.assertEqual(self.spawned, [])

    def test_a_bare_email_not_typed_by_the_person_sends_nothing(self):
        v, pid = self.prompt(EMAIL, source="sdk")
        self.check(pid)
        self.assertEqual(self.calls, [])
        self.assertFalse(ds.login_present())

    def test_the_session_start_asks_for_just_the_email(self):
        self.assertIn("type your email address here (just the email)", ds.NOT_SIGNED_IN_LINE)
        self.assertNotIn("datastash sync", ds.NOT_SIGNED_IN_LINE)

    def test_the_install_line_with_or_without_its_slash_and_as_dds_install(self):
        for line in ("/datastash:install", "datastash:install", "datastash install", "dds install", "DDS Install"):
            self.assertTrue(ds.INSTALL_RE.fullmatch(line), line)
            self.assertTrue(ds.typed_step_phrase(line), line)
        for line in (f"dds install {EMAIL}", f"datastash:install {EMAIL}", f"/datastash:install {EMAIL}"):
            self.assertEqual(ds.install_email_of(line), EMAIL, line)
        self.assertFalse(ds.INSTALL_RE.fullmatch("please install dds"))

    def test_datastash_install_without_the_slash_signs_in_like_the_command(self):
        v, pid = self.prompt(f"datastash:install {EMAIL}")
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)

    # item 4
    def test_a_restart_between_the_email_and_the_code_needs_no_new_code(self):
        _v, pid = self.prompt(f"dds sync {EMAIL}", sid="s1")
        self.check(pid)
        self.stop("s1")
        v, pid = self.prompt("482913", sid="s9")  # a new session: just the code
        self.assertEqual(v["systemMessage"], ds.CHECKING_CODE_LINE)
        self.check(pid)
        self.assertEqual(self.stop("s9")["systemMessage"], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))
        self.assertEqual(self.paths().count(ds.EMAIL_START_PATH), 1)  # one code only
        self.assertIsNone(ds._open_code_req("s9"))  # used up on this computer

    # item 6
    def test_inbox_calls_carry_only_this_agents_own_proof(self):
        self.signed_in()

        def bind(tool, args, sid="s5"):
            inp = {"hook_event_name": "PreToolUse", "tool_name": f"mcp__plugin_datastash_datastash__{tool}",
                   "tool_input": args, "session_id": sid, "cwd": self.folder}
            return ds.proof_binding(inp, args)
        proof = ds.read_proof("web-app")
        self.assertEqual(bind("ledger_inbox_read", {"workbook_id": tes.WB})[ds.PROOF_ARG], proof)
        self.assertEqual(bind("ledger_inbox_mark", {"workbook_id": tes.WB, "message_ids": [1], "status": "read"})[ds.PROOF_ARG], proof)
        self.assertEqual(bind("ledger_inbox_read", {"workbook_id": tes.WB, "agent_id": tes.OWN})[ds.PROOF_ARG], proof)
        other = bind("ledger_inbox_read", {"workbook_id": tes.WB, "agent_id": "11111111-2222-4333-8444-555555555555"})
        self.assertTrue(other is None or ds.PROOF_ARG not in other)
        self.assertTrue(bind("ledger_inbox_send", {"workbook_id": tes.WB, "to": "x"}) is None)
        # the person's main session has no agent: no proof
        ds.agent_for = lambda project, me=None: None
        self.addCleanup(setattr, ds, "agent_for", self.saved_agent_for)
        self.assertIsNone(bind("ledger_inbox_read", {"workbook_id": tes.WB}))

    def test_the_skill_never_offers_the_persons_connection_for_mail(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:
            skill = f.read()
        self.assertIn("Never read your inbox, or any inbox, through the person's own connection, and never offer", skill)
        self.assertIn("My datastash inbox can't be read from this session just now; my messages wait there.", skill)

    # item 7
    def test_the_sign_in_lines_use_the_dds_form(self):
        for name in ("SIGN_IN_FIRST_LINE", "NO_CONNECTOR_LINE", "CHECK_EMAIL_LINE", "NO_CODE_ASKED_LINE", "BAD_CODE_LINE",
                     "SIGN_IN_FAILED_LINE", "LOGIN_SYNC_FAILED_LINE", "EXAMPLE_EMAIL_LINE", "INSTALL_EMAIL_ONLY_LINE",
                     "NOT_SIGNED_IN_LINE", "SWITCH_OTHER_TAIL", "SWITCH_UNKNOWN_TAIL", "NOT_CONFIRMED_LINE",
                     "UNINSTALL_SIGN_IN_LINE", "REMOVE_SIGN_IN_LINE", "FLEET_NO_LOGIN_LINE", "LOGIN_APPROVE_NONE"):
            text = getattr(ds, name)
            self.assertNotIn("datastash sync", text, name)
            self.assertNotIn("/datastash:install", text, name)

    def setUp(self):
        super().setUp()
        self.saved_wait, self.saved_find, self.saved_agent_for = ds.login_step_wait, ds.find_typed, ds.agent_for


for _n in [n for c in tes.EmailSignIn.__mro__ for n in vars(c) if n.startswith("test_")]:
    if _n not in vars(StageOne):
        setattr(StageOne, _n, None)  # run only this card's tests here


if __name__ == "__main__":
    unittest.main()
