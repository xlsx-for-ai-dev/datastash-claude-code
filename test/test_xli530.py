#!/usr/bin/env python3
"""Offline tests for XLI-530 (plugin 1.0.94), setup stage 1: nothing a person does twice can break setup, and success is
unmistakable.
- Item 1: a sign-in typed on a computer already signed in with the same email changes nothing (no request, no code, no
  new login, no _save_login) and says "Already signed in as <agent> on <computer>"; the exact 12-01 sequence (three
  sign-ins on one computer) ends with one agent and one login. Review ruling 1: datastash itself says same account or
  not (POST /api/v1/device/email/same, with this computer's own sign-in), so a sign-in from before 1.0.94 and a
  fleet-key login with no local note end the same way, also with the second and third sign-ins 2 minutes apart. On an
  older datastash with no such check: the local note, else the one fixed question, and a retype that turns out to be
  the same account keeps the existing sign-in (the new grant is signed out again). Another account asks one fixed
  question; only the same line typed again within 10 minutes signs in anew. Not reached, or the sign-in not taken: one
  fixed line, nothing changed. A login datastash ended (its refresh refused) signs in again as before.
  Review 2, XPM ruling 2: on an older datastash with no note of this sign-in's email, a retype never replaces the
  existing sign-in ("Already signed in ... Nothing changed.", no code); a new grant made with no switch the person asked
  for is signed out again and the sign-in kept. Ruling 3: a sign-out that did not go through is tried again at the next
  session start until it goes; a wanted switch whose check can't run does not use the code, and the same code typed again
  switches.
- Item 2: after an accepted code one success block (Signed in, the computer, the agent, nothing more to do); a success
  is never a blocked prompt; every success or information line the prompt hook still answers by blocking starts with
  "This is not an error.", and a refusal never does (review ruling 3);
  a step still running at the turn's end, or a line the checker could not confirm, says so in a fixed line.
- Item 3 (review 2, XPM ruling 1): on a brand-new computer the FIRST session start shows the one fixed ask at once (the
  hook's own systemMessage), with no background check run and after any gap, and opens the 10-minute window; then just
  the email and just the code sign in: two typed lines. "not now" ends the window; the ask shows again at the next
  session start, never on a compaction.
- Item 3: on a computer not signed in, just the email, then just the code, sign in (the typed-proof check as always);
  on a signed-in computer an email alone is an ordinary prompt. Review ruling 2: a bare email or code counts only
  within 10 minutes after the plugin asked this session for it; dds sync EMAIL and dds sync CODE work at any time. "datastash:install" without its slash and "dds install"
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
from test_email_signin import ACCESS, EMAIL, ds  # noqa: E402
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


    # review ruling 1: datastash itself says same account or not, so it holds with no local note
    def new_server(self, account_email=EMAIL):
        """datastash with the same-account check: same only for this account's own sign-in email."""
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            if path == ds.EMAIL_SAME_PATH:
                self.calls.append((method, path, key, body))
                self.assertEqual(key, ds._cached_access())  # asked with this computer's own sign-in
                return 200, "application/json", json.dumps({"same": body["email"].strip().lower() == account_email})
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http

    def no_note(self, fleet=False):
        """A sign-in made before 1.0.94 (or a fleet-key one): no email digest kept on this computer."""
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": int(time.time())}))
        if fleet:
            real = ds.FLEET_LOGIN_FILE
            ds.FLEET_LOGIN_FILE = os.path.join(ds.CONF, "login.fleet.json")
            self.addCleanup(setattr, ds, "FLEET_LOGIN_FILE", real)
            ds.write_private(ds.FLEET_LOGIN_FILE, json.dumps({"fleet": "crew", "at": int(time.time())}))
        self.assertIsNone(ds._login_email_matches(EMAIL))

    def later(self, seconds):
        """This many seconds pass between two typed lines: every open window here (the switch question, the plugin's ask
        for the email or code, a code request) is that much older. The transcript's own times stay real."""
        paths = [ds._switch_ask_file()] + [os.path.join(ds.STATE, n) for n in (os.listdir(ds.STATE) if os.path.isdir(
            ds.STATE) else []) if n.startswith(("signin-ask-", "email-code-"))]
        for p in paths:
            rec = ds._read_private_json(p)
            if isinstance(rec, dict) and isinstance(rec.get("until"), int):
                ds.write_private(p, json.dumps(dict(rec, until=rec["until"] - seconds)))

    def one_login_one_agent(self, lid, saved):
        self.assertEqual(saved, [])  # no _save_login
        self.assertEqual(ds.read_json(ds.LOGIN_FILE, {}).get("login_id"), lid)  # the same sign-in record
        self.assertEqual([a["name"] for a in ds.all_agents() if not ds.is_person(a)], ["web-app"])
        self.assertIsNotNone(ds.read_key("web-app"))  # the agent stays attached to it
        self.assertEqual(self.paths().count(ds.AGENT_REGISTER_PATH), 1)

    def same_email_twice_no_note(self, fleet):
        lid = self.signed_in()
        self.no_note(fleet)
        self.new_server()
        saved = self.saves()
        computer = ds._device_name()
        for sid in ("s2", "s3"):  # the same email typed twice within 10 minutes
            self.later(120)
            v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", sid)
            self.assertEqual(v["systemMessage"], ds.CHECKING_LOGIN_LINE)
            self.assertEqual(out["systemMessage"], f"datastash: Already signed in as web-app on {computer}. "
                                                   + ds.ALREADY_SAME_TAIL)
            paths = [c[1] for c in calls]
            self.assertEqual(paths, [ds.EMAIL_SAME_PATH])  # no request, no code, no new grant
        self.one_login_one_agent(lid, saved)
        self.assertEqual(self.paths().count(ds.DEVICE_TOKEN_PATH), 1)


    def old_server_retype(self, fleet):
        """Review 2, XPM ruling 2: an older datastash (no same-account check), a sign-in with no note: the plugin can't
        tell, so the line and the same line again 2 minutes later each keep the existing sign-in, with no code asked for.
        And a code request this computer still holds with no switch asked for (filed before the sign-in, say): the new
        grant is signed out again and the existing sign-in kept: no second sign-in record, the agent attached."""
        lid = self.signed_in()
        self.no_note(fleet)
        saved = self.saves()
        computer = ds._device_name()
        for sid in ("s2", "s3"):  # 18:33, then the same line again 2 minutes later
            self.later(120)
            _v, out, calls = self.sign_in_again(f"dds sync {EMAIL}", sid)
            self.assertEqual(out["systemMessage"], f"datastash: Already signed in as web-app on {computer}. "
                                                   "Nothing changed.")
            self.assertNotIn(ds.EMAIL_START_PATH, [c[1] for c in calls])
            self.assertNotIn(ds.EMAIL_WAIT_PATH, [c[1] for c in calls])
        self.one_login_one_agent(lid, saved)
        req = {"device_code": tes.CODE_REQ, "waiting": tes.WAITING, "until": int(time.time()) + 300,
               "email": {"salt": "00", "h": "00"}}
        ds.write_private(ds._code_req_path("s3"), json.dumps(req))
        ds.open_signin_ask("s3")
        grant2, refresh2 = "12345678-aaaa-4bbb-8ccc-dddddddddddd", "dsrt_" + "q" * 40
        self.answers[ds.DEVICE_TOKEN_PATH] = (200, {"access_token": "dsat_" + "n" * 40, "refresh_token": refresh2,
                                                    "expires_in": 900, "answer_key": "dsak_" + "h" * 43,
                                                    "grant_id": grant2})
        self.answers[ds.COMPUTERS_PATH] = (200, {"computers": [
            {"id": grant2[:8], "name": computer, "state": "signed in", "this_computer": True},
            {"id": tes.GRANT[:8], "name": computer, "state": "signed in", "this_computer": False}]})
        _v, pid = self.prompt("dds sync 482913", sid="s3")
        n = len(self.calls)
        self.check(pid)
        out = self.stop("s3")
        self.assertEqual(out["systemMessage"], f"datastash: Already signed in as web-app on {computer}. "
                                               + ds.ALREADY_SAME_TAIL)
        logout = [c for c in self.calls[n:] if c[1] == ds.DEVICE_LOGOUT_PATH]
        self.assertEqual([c[3] for c in logout], [{"refresh_token": refresh2}])  # the new grant only
        self.one_login_one_agent(lid, saved)
        self.assertEqual(ds._answer_meta()["grant_id"], tes.GRANT)  # still the first sign-in's grant


    # item 2

    def test_no_agent_in_this_folder_still_one_block(self):
        self.assertEqual(ds.signed_in_block("s1", None, None).split("\n"),
                         [ds.SIGNED_IN_HEAD, "Computer: " + ds._device_name(), ds.SIGNED_IN_NO_AGENT, ds.NEXT_SESSION_LINE])

    def blocked(self, reason):
        return json.dumps({"decision": "block", "reason": reason, "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}) + "\n"

    def test_success_and_information_blocks_start_with_this_is_not_an_error(self):
        once = ds.not_error_head(self.blocked("Fleet key crew made."))
        self.assertEqual(json.loads(once)["reason"], ds.NOT_ERROR_HEAD + "\nFleet key crew made.")
        self.assertEqual(ds.not_error_head(once), once)  # never twice
        question = ds.not_error_head(self.blocked(ds.UNINSTALL_QUESTION))
        self.assertTrue(json.loads(question)["reason"].startswith(ds.NOT_ERROR_HEAD))
        quiet = json.dumps({"systemMessage": "x", "hookSpecificOutput": {"hookEventName": "UserPromptSubmit"}})
        self.assertEqual(ds.not_error_head(quiet), quiet)
        self.assertEqual(ds.not_error_head(""), "")

    def test_a_refusal_never_starts_with_this_is_not_an_error(self):
        """Review ruling 3: a real refusal keeps its own plain first line."""
        for line in ("Not done: x.", ds.EXAMPLE_EMAIL_LINE, ds.JOINED_LINE.format(line="dds sync"), ds.PERSON_ONLY_LINE,
                     ds.NOTHING_DELETED_LINE, ds.INSTALL_FAILED_LINE, ds.MAIN_HERE_LINE, ds.NOT_INSTALLED_LINE,
                     ds.INSTALL_EMAIL_ONLY_LINE, ds.FLEET_USAGE_LINE, ds.UNINSTALL_SIGN_IN_LINE, ds.CHECK_FAILED_LINE,
                     ds._plain_typed(ds.EXAMPLE_EMAIL_LINE), ds.SWITCH_RETRY_LINE,
                     "Not sent: x.", "Not finished: x.", "Not removed: x."):  # review 2, ruling 4
            text = self.blocked(line)
            self.assertEqual(ds.not_error_head(text), text, line)
            self.assertNotIn("This is not an error", ds.not_error_head(text))
        # the real hook: the example address is a refusal: its own plain line, no "This is not an error."
        self.typed("s1", "hello", str(uuid.uuid4()))  # the session's transcript exists
        ds.hook_input = lambda: {"session_id": "s1", "prompt": "dds sync you@email.com", "hook_event_name":
                                 "UserPromptSubmit", "cwd": self.folder, "prompt_id": str(uuid.uuid4()),
                                 "transcript_path": self.transcript("s1")}
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_prompt([])
        v = json.loads(out.getvalue())
        self.assertEqual(v["decision"], "block")
        self.assertEqual(v["reason"], ds._plain_typed(ds.EXAMPLE_EMAIL_LINE))
        self.assertNotIn("This is not an error", v["reason"])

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

    # item 3 (review ruling 2: a bare email or code counts only within 10 minutes after the plugin asked in this session)
    def session_start(self, sid="s1"):
        ds._note_signin("out", "test")  # an earlier check found this computer not signed in
        return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder}) or {}


    def test_six_digits_with_no_open_request_are_an_ordinary_prompt(self):
        ds.open_signin_ask("s1")
        v, _pid = self.prompt("482913")
        self.assertIsNone(v)
        self.assertEqual(self.spawned, [])

    def test_a_bare_email_the_plugin_did_not_ask_for_is_just_a_message(self):
        v, _pid = self.prompt(EMAIL)  # no ask in this session: an ordinary message, nothing sent, the tombstone kept
        self.assertIsNone(v)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.calls, [])
        ds.open_signin_ask("other-session")  # another session's ask does not count here
        self.assertIsNone(self.prompt(EMAIL)[0])
        self.assertEqual(self.spawned, [])

    def test_the_bare_email_window_closes_after_10_minutes(self):
        self.session_start()
        self.later(ds.SIGNIN_ASK_LIFE - 30)
        self.assertTrue(ds.signin_asked("s1"))
        self.later(60)  # 10 minutes and 30 seconds after the ask
        v, _pid = self.prompt(EMAIL)
        self.assertIsNone(v)
        self.assertEqual(self.spawned, [])
        v, pid = self.prompt(f"dds sync {EMAIL}")  # the explicit form works at any time
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)
        self.check(pid)
        self.assertIn(ds.EMAIL_START_PATH, self.paths())

    def test_the_bare_code_window_closes_after_10_minutes(self):
        _v, pid = self.prompt(f"dds sync {EMAIL}")  # explicit: no ask needed
        self.check(pid)
        self.stop()
        self.assertTrue(ds.signin_asked("s1"))  # "Check your email ... type just the code": the plugin asked
        self.later(ds.SIGNIN_ASK_LIFE + 30)
        ds.write_private(ds._code_req_path("s1"), json.dumps(dict(ds._read_private_json(ds._code_req_path("s1")),
                                                                  until=int(time.time()) + 60)))
        v, _pid = self.prompt("482913")  # past the window: an ordinary message
        self.assertIsNone(v)
        v, pid = self.prompt("dds sync 482913")  # the explicit form works at any time
        self.assertEqual(v["systemMessage"], ds.CHECKING_CODE_LINE)

    def test_a_typed_dds_sync_on_a_computer_not_signed_in_asks_for_the_email(self):
        v, _pid = self.prompt("dds sync")
        self.assertIn(ds.NOT_SIGNED_IN_LINE, v["systemMessage"])
        self.assertTrue(ds.signin_asked("s1"))
        v, pid = self.prompt(EMAIL)
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)

    def test_a_bare_email_not_typed_by_the_person_sends_nothing(self):
        ds.open_signin_ask("s1")
        v, pid = self.prompt(EMAIL, source="sdk")
        self.check(pid)
        self.assertEqual(self.calls, [])
        self.assertFalse(ds.login_present())

    def test_the_session_start_asks_for_just_the_email(self):
        self.assertEqual(ds.NOT_SIGNED_IN_LINE,
                         "datastash is installed but this computer is not signed in. Type your email to sign in.")
        self.assertNotIn("datastash sync", ds.NOT_SIGNED_IN_LINE)

    # review 2, XPM ruling 1: the fixed ask at once, on every session start of a computer not signed in
    def first_start(self, sid="s1", **extra):
        """A session start exactly as Claude Code runs it: no sign-in check written by anyone before."""
        return self.hook(ds.cmd_check, dict({"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder,
                                             "source": "startup"}, **extra)) or {}


    def test_the_ask_shows_after_a_7_hour_gap_and_with_a_stale_or_fresh_check(self):
        ds.ensure_dirs()
        for i, age in enumerate((7 * 3600, 0)):
            ds.write_private(ds._signin_check_path(), json.dumps({"state": "out", "at": int(time.time()) - age,
                                                                  "how": "test"}))
            sid = f"g{i}"
            start = self.first_start(sid)
            self.assertTrue(start["systemMessage"].startswith(ds.NOT_SIGNED_IN_LINE), (age, start))
            self.assertTrue(ds.signin_asked(sid))
        v, pid = self.prompt(EMAIL, sid="g0")
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)

    def test_the_ask_shows_in_a_folder_that_already_has_an_agent_record_too(self):
        ds.agent_for = lambda project, me=None: {"name": "web-app", "slug": "web-app", "agent_id": tes.OWN}
        self.addCleanup(setattr, ds, "agent_for", self.saved_agent_for)
        start = self.first_start()
        self.assertIn(ds.NOT_SIGNED_IN_LINE, start.get("systemMessage", ""))
        self.assertTrue(ds.signin_asked("s1"))

    def test_no_ask_on_a_compaction_and_once_per_start(self):
        start = self.first_start("c1", source="compact")
        self.assertNotIn(ds.NOT_SIGNED_IN_LINE, start.get("systemMessage", ""))
        self.assertFalse(ds.signin_asked("c1"))
        start = self.first_start("c2")
        self.assertEqual(start["systemMessage"].count(ds.NOT_SIGNED_IN_LINE), 1)

    def test_a_bare_email_in_a_session_with_no_ask_shown_is_not_a_sign_in(self):
        self.first_start("s1")  # the ask is shown in s1 only
        v, _pid = self.prompt(EMAIL, sid="s2")  # s2 showed no ask
        self.assertIsNone(v)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.calls, [])

    def test_not_now_ends_the_window_and_the_ask_comes_back_next_session(self):
        self.first_start("s1")
        v, _pid = self.prompt("Not now")
        self.assertEqual(v["systemMessage"], ds._plain_typed(ds.DECLINED_LINE))
        self.assertNotIn("decision", v)  # an answer, never a blocked prompt
        self.assertFalse(ds.signin_asked("s1"))
        v, _pid = self.prompt(EMAIL)  # declined: an ordinary prompt now
        self.assertIsNone(v)
        self.assertIsNone(self.prompt("not now")[0])  # no window: an ordinary prompt too
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.calls, [])
        start = self.first_start("s2")  # the next session start asks again
        self.assertTrue(start["systemMessage"].startswith(ds.NOT_SIGNED_IN_LINE))
        v, _pid = self.prompt(f"dds sync {EMAIL}", sid="s1")  # the explicit form works at any time
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)

    def test_other_prompts_while_the_ask_is_open_are_ordinary(self):
        self.first_start("s1")
        for line in ("fix the failing test", "what is datastash?", "123", "not now please"):
            self.assertIsNone(self.prompt(line)[0], line)
        self.assertEqual(self.spawned, [])

    # review 2, XPM ruling 3
    def test_a_failed_sign_out_is_tried_again_at_the_next_session_start_until_it_goes(self):
        refresh2 = "dsrt_" + "z" * 40
        self.answers[ds.DEVICE_LOGOUT_PATH] = (503, {})
        ds._drop_new_grant(refresh2)
        self.assertEqual(ds._pending_signouts(), [refresh2])
        self.assertEqual(os.stat(ds._pending_signout_file()).st_mode & 0o777, 0o600)
        self.assertTrue(ds._pending_signout_file().startswith(ds.LOGIN_REFRESH_FILE))  # under the token guard's names
        self.first_start("r1")  # still not reached: kept
        self.assertEqual(ds._pending_signouts(), [refresh2])
        self.answers[ds.DEVICE_LOGOUT_PATH] = (200, {})
        n = len(self.calls)
        self.first_start("r2")
        self.assertEqual([c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_LOGOUT_PATH], [{"refresh_token": refresh2}])
        self.assertEqual(ds._pending_signouts(), [])
        self.assertFalse(os.path.exists(ds._pending_signout_file()))
        n = len(self.calls)
        self.first_start("r3")  # nothing left: no call
        self.assertNotIn(ds.DEVICE_LOGOUT_PATH, [c[1] for c in self.calls[n:]])

    def test_a_sign_out_datastash_no_longer_knows_is_done(self):
        self.answers[ds.DEVICE_LOGOUT_PATH] = (401, {"error": "invalid_grant"})
        ds._drop_new_grant("dsrt_" + "y" * 40)
        self.assertEqual(ds._pending_signouts(), [])

    # review 3, XPM ruling 2: kept exactly like the login's own token; logout and uninstall try it, then drop it
    def failed_sign_out(self, *tokens):
        self.answers[ds.DEVICE_LOGOUT_PATH] = (503, {})
        for t in tokens:
            ds._drop_new_grant(t)
        self.assertEqual(ds._pending_signouts(), list(tokens))

    def gone(self):
        self.assertEqual(ds._pending_signouts(), [])
        for p in (ds._pending_signout_file(), ds._pending_signout_meta_file()):
            self.assertFalse(os.path.exists(p), p)
        self.assertNotIn(ds.PENDING_SIGNOUT_ACCOUNT, self.kc)

    def test_a_pending_sign_out_goes_to_the_keychain_like_the_login_s_own_token(self):
        self.kc_works = True
        ds._save_login("dsrt_" + "m" * 40, ACCESS, 900)
        t1, t2 = "dsrt_" + "z" * 40, "dsrt_" + "x" * 40
        self.failed_sign_out(t1, t2)
        self.assertEqual(self.kc[ds.PENDING_SIGNOUT_ACCOUNT], f"{t1},{t2}")
        self.assertFalse(os.path.exists(ds._pending_signout_file()))  # no token on disk
        meta = ds._pending_signout_meta_file()
        self.assertEqual(os.stat(meta).st_mode & 0o777, 0o600)
        with open(meta) as f:
            text = f.read()
        self.assertEqual(json.loads(text).get("store"), "keychain")
        self.assertNotIn("dsrt_", text)  # the record says where, never a token
        self.assertTrue(meta.startswith(ds.LOGIN_REFRESH_FILE))
        self.answers[ds.DEVICE_LOGOUT_PATH] = (200, {})
        self.first_start("r1")  # the session-start retry still clears it
        self.gone()

    def test_a_pending_sign_out_file_is_encrypted_where_the_login_s_own_is(self):
        import stat
        import tempfile
        import test_signin_batch as tsb
        bin_dir = tempfile.mkdtemp(prefix="creds-bin-")
        tool = os.path.join(bin_dir, "systemd-creds")
        with open(tool, "w") as f:
            f.write(tsb.FAKE_CREDS)
        os.chmod(tool, 0o755)
        saved = (os.environ.get("PATH", ""), os.environ.get("DATASTASH_NO_CREDS"), ds.sys.platform)

        def restore():
            os.environ["PATH"] = saved[0]
            if saved[1] is None:
                os.environ.pop("DATASTASH_NO_CREDS", None)
            else:
                os.environ["DATASTASH_NO_CREDS"] = saved[1]
            ds.sys.platform = saved[2]
            ds._CREDS_SEEN.clear()
        self.addCleanup(restore)
        os.environ["PATH"] = bin_dir + os.pathsep + saved[0]
        os.environ.pop("DATASTASH_NO_CREDS", None)
        ds.sys.platform = "linux"
        ds._CREDS_SEEN.clear()
        ds._save_login("dsrt_" + "m" * 40, ACCESS, 900)
        with open(ds.LOGIN_REFRESH_FILE) as f:
            self.assertTrue(f.read().startswith("dscred1:"))  # this computer encrypts the login's own token
        t1 = "dsrt_" + "z" * 40
        self.failed_sign_out(t1)
        path = ds._pending_signout_file()
        with open(path) as f:
            text = f.read().strip()
        self.assertTrue(text.startswith("dscred1:"), "the pending token is encrypted the same way")
        self.assertNotIn(t1, text)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        ds._CREDS_SEEN.clear()
        self.assertEqual(ds._pending_signouts(), [t1])  # read back through the same decrypt

    def test_with_no_keychain_and_no_encryption_it_is_the_same_mode_600_file_as_the_login_s(self):
        t1 = "dsrt_" + "z" * 40
        self.failed_sign_out(t1)
        for p in (ds._pending_signout_file(), ds._pending_signout_meta_file()):
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        os.chmod(ds._pending_signout_file(), 0o644)  # a file others can read is never used, as the login's own
        self.assertEqual(ds._pending_signouts(), [])

    def test_logout_tries_the_pending_sign_out_and_drops_it_even_when_not_reached(self):
        for works in (False, True):
            for answer in ((503, {}), (200, {})):
                with self.subTest(keychain=works, answer=answer[0]):
                    self.kc_works = works
                    t1, t2 = "dsrt_" + "z" * 40, "dsrt_" + "x" * 40
                    self.failed_sign_out(t1, t2)
                    self.answers[ds.DEVICE_LOGOUT_PATH] = answer
                    n = len(self.calls)
                    lines = ds.logout_lines()
                    self.assertTrue(lines)
                    sent = [c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_LOGOUT_PATH]
                    # not reached: one try, no more; reached: each one signed out
                    self.assertEqual(sent, [{"refresh_token": t1}] if answer[0] == 503
                                     else [{"refresh_token": t1}, {"refresh_token": t2}])
                    self.gone()

    def test_uninstall_tries_the_pending_sign_out_and_removes_it_with_everything(self):
        self.kc_works = True
        t1 = "dsrt_" + "z" * 40
        self.failed_sign_out(t1)
        self.answers[ds.DEVICE_LOGOUT_PATH] = (503, {})  # still not reached: removed all the same
        n = len(self.calls)
        ds._un_local_files()
        self.assertEqual([c[3] for c in self.calls[n:] if c[1] == ds.DEVICE_LOGOUT_PATH], [{"refresh_token": t1}])
        self.assertFalse(os.path.exists(ds.CONF))
        self.assertEqual(self.kc, {})
        self.assertIn(ds.PENDING_SIGNOUT_ACCOUNT, ds.BOX_KEYCHAIN)  # a bare remove of the box drops it too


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

    # item 6

    def test_the_skill_never_offers_the_persons_connection_for_mail(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:
            skill = f.read()
        self.assertIn("This rule has no exception, not even when the person says yes or asks you to: never read or mark "
                      "your inbox, or any inbox, through the person's own connection", skill)
        self.assertIn("and never offer the person that", skill)
        with open(os.path.join(HERE, "..", "plugins", "datastash", "CHANGELOG.md")) as f:
            log = f.read().split("\n- **1.0.92**")[0]
        self.assertIn("Known limit, owned by setup stage 3", log)  # review item 4: said plainly
        self.assertIn("My datastash inbox can't be read from this session just now; my messages wait there.", skill)

    # item 7

    # e2e step E (ce9d11d): the model called the connector's own sign-in tool between the email and the code

    def setUp(self):
        super().setUp()
        self.saved_wait, self.saved_find, self.saved_agent_for = ds.login_step_wait, ds.find_typed, ds.agent_for


for _n in [n for c in tes.EmailSignIn.__mro__ for n in vars(c) if n.startswith("test_")]:
    if _n not in vars(StageOne):
        setattr(StageOne, _n, None)  # run only this card's tests here


if __name__ == "__main__":
    unittest.main()
