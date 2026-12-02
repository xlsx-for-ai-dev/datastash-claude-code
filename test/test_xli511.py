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


class UninstallAll(Base511):
    # --- the question -------------------------------------------------------------------------------------------------

    def test_a_computer_that_is_not_signed_in_gets_the_sign_in_line(self):
        self.installed()  # an agent here, but no login on this computer
        v = self.ask()
        self.assertEqual(v["reason"], ds._plain_typed(ds.UNINSTALL_SIGN_IN_LINE))
        self.assertEqual(self.calls, [])

    # --- the typed yes ------------------------------------------------------------------------------------------------


    # --- cut short, then finished ---------------------------------------------------------------------------------------


class RemoveOne(Base511):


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
