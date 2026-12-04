#!/usr/bin/env python3
"""Offline tests for XLI-511 (owner 11-30, plugin 1.0.79): the uninstall deletes everything; datastash remove NAME takes one
agent out.
- /datastash:uninstall asks, word for word: "Do you want to delete everything for all of your agents? If you just want to
  remove an agent, type **datastash remove [agent name]**". No list, no names; nothing is sent.
- Only the person's own TYPED yes (the person gate and the checker; never a piped, echoed or model-made yes) deletes: one
  call on this computer's login, signed by the login itself (agent id = its grant id, action uninstall_all:<run id>, over
  the typed "yes"), then every listener stops, auto-update is put back, the local files go and the plugin is uninstalled.
- Any other answer changes nothing and sends nothing.
- datastash remove NAME (typed): one call, signed by the login itself; that agent's files here go to the trash.
- Logging: one run id; each step's start, end and result in the run's log here and on datastash's record; a run cut short
  (datastash down, a killed session, no `claude` command) is finished by /datastash:uninstall and yes again, with the
  delete on datastash never started twice; doctor names the step it stopped at.
- A fresh sign-in and install on the same computer afterwards works.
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

OWNER_QUESTION = ("Do you want to delete everything for all of your agents? If you just want to remove an agent, type "
                  "**dds remove [agent name]**")  # XLI-545: the dds form (owner 12-01/12-02)
OLD = "77777777-0000-0000-0000-000000000001"  # an older agent on this computer, keyed through the connector back then
OLD_KEY, OLD_ANSWER = "ldgr_ag_" + "o" * 40, "dsag_" + "o" * 43
COUNTS = {"agents": 3, "workbooks": 4, "tabs": 9, "rows": 1234, "computers": 2, "skills": 0}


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
        self.answers[ds.UNINSTALL_ALL_PATH] = (200, {"deleted": True, "run_id": "x", "counts": COUNTS})
        self.answers[ds.UNINSTALL_ALL_STEP_PATH] = (200, {"ok": True})
        self.answers[ds.AGENT_REMOVE_PATH] = (200, {"removed": True, "name": "old-helper", "agent_id": OLD, "run_id": "r"})
        ds.take_gone_outcome("s1")  # a line an earlier test's uninstall left for its own Stop hook (one temp folder)
        self.addCleanup(ds.take_gone_outcome, "s1")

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

    def run_log(self):
        return ds.read_json(ds.uninstall_log_path(), None)

    def sent(self, path):
        return [c for c in self.calls if c[1] == path]

    def doctor_line(self):
        return ds.uninstall_doctor_line()



class CodeOnComputer(OnComputer):
    """XLI-583: in the listed tests, the emailed code signs this computer in as its one sign-in (the computer sign-in
    fixture), so web-app is this folder's agent there with no key of its own; the older keyed agent stays as it was."""
    def setUp(self):
        super().setUp()
        if self.moved():
            computer_sign_in(self, save=False)


class UninstallAll(CodeOnComputer, Base511):
    ON_COMPUTER = (
        "test_any_other_answer_changes_nothing_and_sends_nothing",
        "test_a_paid_plan_is_refused_plainly_and_nothing_changes",
    )  # XLI-583: on the computer sign-in fixture; class (c), kept on this one:
    # test_a_fresh_sign_in_and_install_on_the_same_computer_afterwards_works,
    # test_a_typed_yes_deletes_everything_signs_out_and_uninstalls_the_plugin

    # --- the question -------------------------------------------------------------------------------------------------
    def test_the_question_is_the_owners_word_for_word_and_sends_nothing(self):
        self.assertEqual(ds.UNINSTALL_QUESTION, OWNER_QUESTION)
        self.signed_in_with_two_agents()
        before = len(self.spawned)
        v = self.ask()
        self.assertEqual(v["reason"], ds._plain_typed(OWNER_QUESTION))
        self.assertNotIn("old-helper", v["reason"])  # no list, no names
        self.assertEqual(self.calls, [])
        self.assertEqual([a for a in self.spawned[before:] if "status-verify" in a[0]], [])  # nothing handed to the checker
        self.assertTrue(os.path.isdir(ds.CONF))

    def test_a_computer_that_is_not_signed_in_gets_the_sign_in_line(self):
        self.installed()  # an agent here, but no login on this computer
        v = self.ask()
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_SIGN_IN_LINE))
        self.assertEqual(self.calls, [])

    # --- the typed yes ------------------------------------------------------------------------------------------------
    def test_a_typed_yes_deletes_everything_signs_out_and_uninstalls_the_plugin(self):
        self.signed_in_with_two_agents()
        self.ask()
        v, pid = self.answer("yes")
        self.assertIn(ds.DELETING_LINE, v["hookSpecificOutput"]["additionalContext"])
        posts = self.sent(ds.UNINSTALL_ALL_PATH)
        self.assertEqual(len(posts), 1)
        _m, _p, key, body = posts[0]
        self.assertEqual(key, ACCESS)  # this computer's own login
        run = body["run_id"]
        self.assertTrue(mac_ok(body["typed_proof"], f"uninstall_all:{run}", "yes", pid))
        self.assertEqual(sorted(body), ["run_id", "secret_sha256", "typed_proof"])
        # every listener stopped, every local file and the login gone, the plugin uninstalled with Claude Code's own command
        self.assertIn(("stop", "web-app"), self.calls)
        self.assertIn(("stop", "old-helper"), self.calls)
        self.assertFalse(os.path.exists(ds.CONF))
        self.assertIsNone(ds.read_key("old-helper"))
        self.assertFalse(ds.login_present())
        self.assertEqual(self.claude, [("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "user")])
        stop = self.stop()
        self.assertEqual(stop["systemMessage"], "datastash: " + ds._plain_typed(ds.UNINSTALL_ALL_DONE_LINE.format(
            agents="3 agents", workbooks="4 workbooks", rows="1234 rows")))
        # the run's log: every step's start, end and result; done; no secret, key, email or name left in it
        log = self.run_log()
        self.assertEqual(log["run_id"], run)
        self.assertEqual(log["state"], "done")
        self.assertEqual([(s["step"], s["result"]) for s in log["steps"]],
                         [("server_delete", "ok"), ("stop_listeners", "ok"), ("autoupdate", "ok"), ("local_files", "ok"),
                          ("plugin_remove", "ok"), ("done", "ok")])
        self.assertTrue(all(isinstance(s["start"], int) and isinstance(s["end"], int) for s in log["steps"]))
        raw = json.dumps(log)
        for secret in (ACCESS, LOGIN_ANSWER, KEY, OLD_KEY, ANSWER, "tester@example.com", "old-helper", "web-app"):
            self.assertNotIn(secret, raw)
        self.assertNotIn("secret", log)
        # each local step went to datastash's record of this run too, with the run's secret (never the login)
        steps = self.sent(ds.UNINSTALL_ALL_STEP_PATH)
        self.assertEqual([(c[3]["step"], c[3]["event"]) for c in steps], [("server_delete", "end")] +
                         [(s, e) for s in ("stop_listeners", "autoupdate", "local_files", "plugin_remove", "done")
                          for e in ("start", "end")])
        self.assertTrue(all(c[2] is None and c[3]["run_id"] == run for c in steps))
        self.assertEqual(hashlib.sha256(steps[0][3]["secret"].encode()).hexdigest(), body["secret_sha256"])
        self.assertEqual(self.doctor_line(), f"note: uninstall: the last one (run {run}) finished; everything was deleted.")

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
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present() and ds.read_key("old-helper") == OLD_KEY)
        # the question is closed: a later yes is an ordinary prompt
        self.answer("yes")
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
        self.assertIsNone(self.run_log())

    def test_the_question_is_open_for_the_very_next_prompt_only(self):
        # XLI-511 r2 (L1): any datastash command typed after the question closes it too; a later yes deletes nothing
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
                self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
                self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())  # (the stub's remove takes old-helper)
                self.assertIsNone(self.run_log())
        # an ordinary prompt and then yes: still nothing
        self.ask()
        self.answer("what's on my list?")
        self.answer("y")
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
        # yes as the very next prompt still deletes everything
        self.ask()
        self.answer("yes")
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_PATH)), 1)
        self.assertFalse(ds.login_present())

    def test_a_piped_echoed_or_sdk_yes_changes_nothing(self):
        self.signed_in_with_two_agents()
        self.ask()
        self.answer("yes", source="sdk")  # Claude Code wrote it, but not as typed by the person
        self.ask()
        v = self.hook(ds.cmd_prompt, {"session_id": "s1", "prompt": "yes", "hook_event_name": "UserPromptSubmit",
                                      "cwd": self.folder, "prompt_id": "piped-0000-1111", "transcript_path":
                                      self.transcript("s1")})  # a made-up hook input: no typed entry ever appears
        if any(a[0][-1] == "piped-0000-1111" for a in self.spawned):
            self.check("piped-0000-1111")
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())
        self.assertNotEqual((self.run_log() or {}).get("state"), "done")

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
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])

    def test_a_paid_plan_is_refused_plainly_and_nothing_changes(self):
        self.signed_in_with_two_agents()
        self.answers[ds.UNINSTALL_ALL_PATH] = (409, {"code": "subscription_active", "error": "subscription_active",
                                                     "message": "This account has a paid plan, which has to be cancelled first."})
        self.ask()
        self.answer("yes")
        self.assertIn("Not done: datastash refused it (subscription_active: This account has a paid plan",
                      self.stop()["systemMessage"])
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present() and ds.read_key("old-helper") == OLD_KEY)
        self.assertEqual(self.claude, [])
        log = self.run_log()
        self.assertEqual(log["state"], "refused")
        self.assertEqual([(s["step"], s["result"]) for s in log["steps"]], [("server_delete", "subscription_active")])
        self.assertEqual(self.doctor_line(), f"note: uninstall: run {log['run_id']} changed nothing: datastash refused it "
                         "(subscription_active).")
        self.assertEqual(self.ask()["reason"], ds._plain_typed(OWNER_QUESTION))  # a new try: no "stopped" line

    # --- cut short, then finished ---------------------------------------------------------------------------------------
    def test_datastash_down_mid_delete_then_the_rerun_finishes_without_a_second_delete(self):
        self.signed_in_with_two_agents()
        self.answers[ds.UNINSTALL_ALL_PATH] = (503, {})
        self.ask()
        self.answer("yes")
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(ds.UNINSTALL_UNREACHABLE_LINE))
        log = self.run_log()
        self.assertEqual((log["state"], log["steps"][-1]["step"], log["steps"][-1]["result"]),
                         ("stopped", "server_delete", "unreachable"))
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())  # nothing here went yet
        self.assertIn("stopped while deleting on datastash (unreachable)", self.doctor_line())
        # the delete began on datastash (the account is closing, its login no longer works): the re-run goes on with it
        self.answers[ds.UNINSTALL_ALL_STATUS_PATH] = (200, {"run_id": log["run_id"], "state": "stopped", "counts": COUNTS})
        self.answers[ds.UNINSTALL_ALL_RESUME_PATH] = (200, {"deleted": True, "run_id": log["run_id"], "counts": COUNTS})
        self.answers[ds.UNINSTALL_ALL_PATH] = (401, {"error": "not_signed_in"})
        v = self.ask()
        self.assertTrue(v["reason"].startswith("An uninstall stopped while deleting on datastash. "))
        self.assertTrue(v["reason"].endswith(ds._plain_typed(OWNER_QUESTION)))
        self.answer("yes")
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_PATH)), 1)  # never started twice
        resumed = self.sent(ds.UNINSTALL_ALL_RESUME_PATH)
        self.assertEqual(len(resumed), 1)
        self.assertEqual((resumed[0][2], resumed[0][3]["run_id"]), (None, log["run_id"]))  # the run's own secret, no login
        self.assertEqual(self.run_log()["state"], "done")
        self.assertEqual(self.run_log()["run_id"], log["run_id"])
        self.assertFalse(os.path.exists(ds.CONF))
        self.assertIn("Done. Everything in datastash is deleted", self.stop()["systemMessage"])

    def test_a_delete_that_never_reached_datastash_is_sent_again_on_the_rerun(self):
        self.signed_in_with_two_agents()
        self.answers[ds.UNINSTALL_ALL_PATH] = (503, {})
        self.ask()
        self.answer("yes")
        self.stop()
        run = self.run_log()["run_id"]
        self.answers[ds.UNINSTALL_ALL_STATUS_PATH] = (404, {"error": "no_run"})
        self.answers[ds.UNINSTALL_ALL_PATH] = (200, {"deleted": True, "run_id": run, "counts": COUNTS})
        self.ask()
        _v, pid = self.answer("Yes")
        posts = self.sent(ds.UNINSTALL_ALL_PATH)
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[1][3]["run_id"], run)  # the same run
        self.assertTrue(mac_ok(posts[1][3]["typed_proof"], f"uninstall_all:{run}", "Yes", pid))  # a fresh typed proof
        self.assertEqual(self.run_log()["state"], "done")

    def test_a_session_killed_mid_uninstall_then_the_rerun_finishes_cleanly(self):
        self.signed_in_with_two_agents()
        real = ds.remove_box
        self.addCleanup(setattr, ds, "remove_box", real)

        def killed():
            raise SystemExit(137)  # the session (and the checker with it) is killed while the local files go
        ds.remove_box = killed
        self.ask()
        _v, pid = self.prompt("yes")
        with self.assertRaises(SystemExit):
            ds.cmd_status_verify([pid])
        log = self.run_log()
        self.assertEqual(log["state"], "running")
        self.assertEqual(log["steps"][-1]["step"], "local_files")
        self.assertNotIn("end", log["steps"][-1])
        self.assertEqual(self.doctor_line(), f"problem: uninstall: run {log['run_id']} stopped while removing the local "
                         "files (never ended (a crash or a hang)). Everything on datastash is already deleted. Fix: type "
                         "/datastash:uninstall and yes to finish it.")
        ds.remove_box = real
        self.answers[ds.UNINSTALL_ALL_PATH] = (401, {"error": "not_signed_in"})  # the account is gone on datastash
        self.ask()
        self.answer("yes")
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_PATH)), 1)
        log = self.run_log()
        self.assertEqual(log["state"], "done")
        self.assertEqual([s["step"] for s in log["steps"]].count("server_delete"), 2)
        self.assertEqual(log["steps"][-1]["step"], "done")
        self.assertFalse(os.path.exists(ds.CONF))
        self.assertEqual(len(self.claude), 1)

    def test_no_claude_command_stops_at_the_plugin_step_with_the_fix_then_the_rerun_finishes(self):
        self.signed_in_with_two_agents()
        self.claude_rc = 127
        self.ask()
        self.answer("yes")
        line = self.stop()["systemMessage"]
        self.assertIn("Not finished: the uninstall stopped while uninstalling the plugin", line)
        self.assertIn("claude plugin uninstall datastash@datastash", line)
        self.assertIn("Everything on datastash is already deleted.", line)
        self.assertFalse(os.path.exists(ds.CONF))
        # the folder is gone, but the run's log is not: /datastash:uninstall still finishes it
        self.claude_rc = 0
        self.assertEqual(self.ask()["reason"][:43], "An uninstall stopped while uninstalling the")
        self.answer("yes")
        self.assertEqual(self.run_log()["state"], "done")
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_PATH)), 1)

    def test_a_fresh_sign_in_and_install_on_the_same_computer_afterwards_works(self):
        self.signed_in_with_two_agents()
        self.ask()
        self.answer("yes")
        self.stop()
        self.assertFalse(os.path.exists(ds.CONF))
        self.calls.clear()
        v = self.signed_in_by_code()
        self.assertIn("Checking the code.", v["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(ds.login_present() and ds.email_login())
        self.assertEqual(ds.read_key("web-app"), KEY)
        self.assertTrue(self.stop()["systemMessage"].startswith("datastash: " + ds.SIGNED_IN_HEAD))  # XLI-530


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
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])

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
    for cls in (UninstallAll, RemoveOne, NotFinished511):
        suite.addTests(cls(n) for n in loader.getTestCaseNames(cls) if n in cls.__dict__)
    return suite


class NotFinished511(Base511):
    """XLI-511 (1.0.81): datastash began the delete but answered not_finished (the 1.0.80 e2e: "1 workbook was deleted so
    far ... Call again to finish"). Never "Nothing changed": how far it got, then the run's own resume until it is done."""

    NF1 = {"code": "not_finished", "error": "not_finished", "run_id": "x",
           "message": "1 workbook was deleted so far, but the rest could not be finished just now (a workbook was busy "
                      "with another change, or storage was briefly unavailable). The account is marked for deletion, so "
                      "nothing new can be saved to it. Call again to finish."}
    NF3 = dict(NF1, message=NF1["message"].replace("1 workbook was", "3 workbooks were"))

    def setUp(self):
        super().setUp()
        self.slept = []
        self.addCleanup(setattr, ds, "_un_sleep", ds._un_sleep)
        ds._un_sleep = self.slept.append
        self.resumes = []  # answers for the resume calls, in order (the last one repeats)
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.UNINSTALL_ALL_RESUME_PATH and self.resumes:
                self.answers[path] = self.resumes.pop(0) if len(self.resumes) > 1 else self.resumes[0]
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http
        self.answers[ds.UNINSTALL_ALL_PATH] = (409, self.NF1)

    def test_not_finished_shows_how_far_it_got_then_finishes_by_itself(self):
        self.signed_in_with_two_agents()
        self.resumes = [(409, self.NF3), (200, {"deleted": True, "run_id": "x", "counts": COUNTS})]
        self.ask()
        self.answer("yes")
        msg = self.stop()["systemMessage"]
        self.assertNotIn("Nothing changed", msg)
        self.assertNotIn("refused", msg)
        self.assertIn(ds._plain_typed(ds.UNINSTALL_FINISHING_LINE.format(done="3 workbooks deleted so far")), msg)
        self.assertIn("Done. Everything in datastash is deleted: 3 agents, 4 workbooks and 1234 rows.", msg)
        self.assertLess(msg.index("Not finished yet"), msg.index("Done."))
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_PATH)), 1)  # the delete is started once
        resumed = self.sent(ds.UNINSTALL_ALL_RESUME_PATH)
        self.assertEqual(len(resumed), 2)
        self.assertTrue(all(r[2] is None and sorted(r[3]) == ["run_id", "secret"] for r in resumed))  # no login, the run's secret
        self.assertEqual(self.slept, list(ds.UNINSTALL_RESUME_WAITS[:2]))  # a short wait before each try
        self.assertEqual(self.run_log()["state"], "done")
        self.assertFalse(os.path.exists(ds.CONF))
        self.assertFalse(ds.login_present())
        self.assertIn(("plugin", "uninstall", "datastash@datastash", "--scope", "user"), self.claude)

    def test_still_not_finished_after_the_tries_one_line_to_type_uninstall_again_and_that_finishes_it(self):
        self.signed_in_with_two_agents()
        self.resumes = [(409, self.NF1), (503, {}), (409, self.NF3)]
        self.ask()
        self.answer("yes")
        msg = self.stop()["systemMessage"]
        self.assertNotIn("Nothing changed", msg)
        self.assertIn(ds._plain_typed(ds.UNINSTALL_FINISHING_LINE.format(done="3 workbooks deleted so far")), msg)
        self.assertIn(ds._plain_typed(ds.UNINSTALL_AGAIN_LINE.format(done="3 workbooks deleted so far")), msg)
        self.assertIn('Type "/datastash:uninstall" again', msg)
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_RESUME_PATH)), len(ds.UNINSTALL_RESUME_WAITS))
        self.assertEqual(self.slept, list(ds.UNINSTALL_RESUME_WAITS))
        log = self.run_log()
        self.assertEqual((log["state"], log["steps"][-1]["step"], log["steps"][-1]["result"]),
                         ("stopped", "server_delete", "not_finished"))
        self.assertNotIn("finishing", log)
        self.assertTrue(os.path.isdir(ds.CONF))  # nothing here goes until datastash is done
        self.assertEqual(self.claude, [])
        # the person types /datastash:uninstall again: the same run goes on through its resume, never a second delete
        self.calls.clear()
        self.slept.clear()
        self.answers[ds.UNINSTALL_ALL_STATUS_PATH] = (200, {"run_id": log["run_id"], "state": "stopped", "counts": COUNTS})
        self.resumes = [(200, {"deleted": True, "run_id": log["run_id"], "counts": COUNTS})]
        v = self.ask()
        self.assertTrue(v["reason"].startswith("An uninstall stopped while deleting on datastash. "))
        self.answer("yes")
        msg = self.stop()["systemMessage"]
        self.assertNotIn("Not finished", msg)
        self.assertIn("Done. Everything in datastash is deleted", msg)
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_RESUME_PATH)), 1)
        self.assertEqual(self.run_log()["state"], "done")
        self.assertFalse(os.path.exists(ds.CONF))

    def test_a_resume_that_is_not_finished_on_the_rerun_also_finishes_by_itself(self):
        self.signed_in_with_two_agents()
        self.answers[ds.UNINSTALL_ALL_PATH] = (503, {})
        self.ask()
        self.answer("yes")
        self.stop()
        run = self.run_log()["run_id"]
        self.answers[ds.UNINSTALL_ALL_STATUS_PATH] = (200, {"run_id": run, "state": "stopped", "counts": COUNTS})
        self.resumes = [(409, self.NF1), (200, {"deleted": True, "run_id": run, "counts": COUNTS})]
        self.ask()
        self.answer("yes")
        msg = self.stop()["systemMessage"]
        self.assertIn(ds._plain_typed(ds.UNINSTALL_FINISHING_LINE.format(done="1 workbook deleted so far")), msg)
        self.assertIn("Done. Everything in datastash is deleted", msg)
        self.assertNotIn("Nothing changed", msg)
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_RESUME_PATH)), 2)
        self.assertEqual(self.run_log()["state"], "done")

    def test_not_finished_before_anything_began_says_nothing_was_deleted(self):
        self.signed_in_with_two_agents()
        self.answers[ds.UNINSTALL_ALL_PATH] = (409, {"code": "not_finished", "error": "not_finished", "message":
                                                     "Skills storage is briefly unavailable, so nothing was deleted yet. "
                                                     "Call again in a moment."})
        self.resumes = [(409, {"error": "not_resumable", "message": "This uninstall never began deleting."})]
        self.ask()
        self.answer("yes")
        msg = self.stop()["systemMessage"]
        self.assertNotIn("finishing now", msg)
        self.assertIn(ds._plain_typed(ds.UNINSTALL_NOT_BEGUN_LINE), msg)
        self.assertEqual(len(self.sent(ds.UNINSTALL_ALL_RESUME_PATH)), 1)
        self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())

    def test_a_not_finished_refusal_line_never_says_nothing_changed(self):
        line = ds.server_refused(self.NF1)
        self.assertNotIn("Nothing changed", line)
        self.assertTrue(line.startswith("Not finished yet ("))


class NotSignedIn511(Base511):
    """XLI-511 (1.0.82), found in the 1.0.81 e2e-install step 6: on a computer where the plugin is installed but not
    signed in, with no agent here, /datastash:uninstall said "Datastash isn't installed on this agent. Nothing was
    removed." Now it says the sign-in line ("Not done: this computer is not signed in to datastash. ... Nothing was
    deleted."), sends nothing and deletes nothing. The old line stays only for a computer the uninstall just emptied."""

    def snapshot(self):
        out = []
        for root in (ds.CONF, ds.STATE):
            for d, _dirs, files in os.walk(root):
                out += [os.path.join(d, f) for f in files]
        return sorted(out)

    def test_not_signed_in_and_no_agent_gets_the_sign_in_line_and_deletes_nothing(self):
        self.assertFalse(ds.installed_here() or ds.login_present())
        os.makedirs(ds.CONF, exist_ok=True)
        before = self.snapshot()
        v, _ = self.prompt("/datastash:uninstall")
        self.assertEqual((v["decision"], v["reason"]), ("block", ds._plain_typed(ds.UNINSTALL_SIGN_IN_LINE)))
        self.assertIn("Not done: this computer is not signed in to datastash", v["reason"])
        self.assertTrue(v["reason"].endswith("Nothing was deleted."))
        self.assertNotIn(ds.NOT_INSTALLED_LINE, v["reason"])
        self.assertNotIn("Do you want to delete everything", v["reason"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.claude, [])
        self.assertTrue(os.path.isdir(ds.CONF))
        self.assertFalse(os.path.exists(ds._gone_path()))
        self.assertEqual([f for f in before if not os.path.exists(f)], [])

    def test_no_config_folder_yet_also_gets_the_sign_in_line(self):
        ds._mark_gone(False)
        if os.path.isdir(ds.CONF):
            self.assertFalse(ds.box_gone())
        v, _ = self.prompt("/datastash:uninstall")
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_SIGN_IN_LINE))
        self.assertEqual(self.calls, [])

    def test_right_after_an_uninstall_the_old_line_stays(self):
        real = ds.box_gone
        self.addCleanup(setattr, ds, "box_gone", real)
        ds.box_gone = lambda: True  # the tombstone stands and the plugin's folder is gone
        v, _ = self.prompt("/datastash:uninstall")
        self.assertEqual(v["reason"], ds.NOT_INSTALLED_LINE)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
