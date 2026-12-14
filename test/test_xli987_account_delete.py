#!/usr/bin/env python3
"""Offline tests for XLI-987, plugin part (plan: ops/plans/xli-987-plan.md, tests P1-P8): the person's typed
`dds delete my account EMAIL` (or `datastash delete my account EMAIL`) deletes their datastash account, by their own typed
proof only, no page and no model step.
- The prompt hook handles the line itself: one count_only call (a short timeout), then W1, and the prompt is NOT blocked
  (a blocked prompt is never written to the transcript, so the checker could never find it).
- The Stop-hook step signs `account_delete:<account id from count_only>` over the sha256 of the CLEANED line (rule A: ASCII
  only, whitespace collapsed, A-Z lower-cased), by the login itself (door grant:G, agent id G), and posts
  {email, run_id, secret_sha256, typed_proof}. A 5xx or no answer: one /uninstall-all/resume with the run's secret.
- The words are the owner's approved W1-W7 (ops/plans/xli-987-wording-approved.md), verbatim, with the typed email filled
  in. The server's fleet_login, bad_email, not_this_account and needs_sign_in lines carry the literal you@email.com (the
  server never sends the email): the plugin shows W2/W4/W5 with the typed email. A running job (not_finished) is W7. Any
  other server code keeps the server's own line.
- Rule A is pinned by one fixture shared with x-live: test/fixtures/xli-987-typed-line.json (its sha256 is pinned here).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli987_account_delete.py"""
import contextlib
import hashlib
import json
import os
import sys
import time
import unittest
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli511  # noqa: E402
from test_email_signin import ACCESS, EMAIL as SIGN_IN_EMAIL, ds  # noqa: E402

FIXTURE = os.path.join(HERE, "fixtures", "xli-987-typed-line.json")
FIXTURE_SHA256 = "9a85e7fe9798304cb4aa89dab308f3a34dfc0ef3f7f9942c24e8b2ba58d5a201"
PATH = "/api/v1/device/account/delete"  # the server's contract (section B2), written here independently
ACCOUNT = "abcdef01-2345-4678-89ab-cdef01234567"
EMAIL = "bob@example.com"
LINE = f"dds delete my account {EMAIL}"
COUNTS = {"agents": 3, "workbooks": 12, "tabs": 9, "rows": 1234, "computers": 2, "skills": 0}
DELETED = (200, {"deleted": True, "run_id": "x", "counts": COUNTS})

# The owner's approved words (ops/plans/xli-987-wording-approved.md, 12-13), verbatim, written here independently:
# you@email.com is the person's typed email, 12 their workbook count. The plugin's own plain surface shows **x** as "x".
APPROVED = {
    "W1": "Permanently deleting you@email.com and its 12 workbooks.",
    "W2": "Not deleted. Type **dds delete my account you@email.com** on your own computer.",
    "W3": "Deleted you@email.com. Every computer is signed out.",
    "W4": "Not deleted. Type **dds delete my account you@email.com**, using the email you sign in with.",
    "W5": "Not deleted. Email hello@xlsx-for-ai.dev from your account's email.",
    "W6": "Not deleted. Type the email in plain letters.",
    "W7": "Couldn't reach datastash. Try again in a minute.",
}


def shown_as(w, email=EMAIL):
    """Approved line w as the person sees it: the typed email filled in, on the plugin's plain surface."""
    return ds._plain_typed(APPROVED[w].replace("you@email.com", email))


W1, W2, W3, W4, W5, W6, W7 = (shown_as(f"W{i}") for i in range(1, 8))
W4_NO_EMAIL = ds._plain_typed(APPROVED["W4"])  # no good email typed: the example address stays


class AccountDelete(test_xli511.Base511):
    def setUp(self):
        for name in ("UNINSTALL_ALL_PATH", "UNINSTALL_ALL_RESUME_PATH"):  # the product pieces every test needs
            self.assertTrue(hasattr(ds, name), f"the plugin has no {name}")
        super().setUp()
        self.count = (200, {"account_id": ACCOUNT, "workbooks": 12})
        self.delete = DELETED
        self.timeouts = []
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path != PATH:
                return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
            self.calls.append((method, path, key, body))
            self.timeouts.append((bool(body.get("count_only")), timeout))
            got = self.count if body.get("count_only") else self.delete
            if isinstance(got, BaseException):
                raise got
            if got[0] >= 400:
                raise ds.ApiError(got[0], got[1])
            return got[0], "application/json", json.dumps(got[1])
        ds.http = http
        self.answers[ds.UNINSTALL_ALL_RESUME_PATH] = (200, {"deleted": True, "run_id": "x", "counts": COUNTS})
        self.signed_in_by_code()
        self.stop()
        self.calls.clear()

    @contextlib.contextmanager
    def sub(self, **kw):
        """A labelled case of a loop. Not unittest's subTest: plain pytest does not fail a test for a failed subTest."""
        try:
            yield
        except AssertionError as e:
            raise AssertionError(f"{kw}: {e}") from None

    def counted(self):
        return [c for c in self.calls if c[1] == PATH and c[3].get("count_only")]

    def posted(self):
        return [c for c in self.calls if c[1] == PATH and not c[3].get("count_only")]

    def one_post(self):
        """The one delete post: its body. A missing post is an assertion, never an IndexError."""
        p = self.posted()
        self.assertEqual(len(p), 1, "not exactly one delete post")
        return p[0]

    def one_count(self):
        c = self.counted()
        self.assertEqual(len(c), 1, "not exactly one count_only call")
        return c[0]

    def resumed(self):
        return self.sent(ds.UNINSTALL_ALL_RESUME_PATH)

    def out(self, v):
        """The prompt hook's answer, as a dict: no answer at all is an assertion."""
        self.assertIsInstance(v, dict, "the prompt hook gave no answer for the line")
        return v

    def blocked(self, v):
        """(decision, reason) of a prompt hook answer."""
        v = self.out(v)
        return v.get("decision"), v.get("reason")

    def shown(self):
        got = self.stop()
        self.assertIsInstance(got, dict, "the Stop hook showed nothing")
        self.assertIn("systemMessage", got, "the Stop hook showed nothing")
        return got["systemMessage"]

    def proof(self, body):
        self.assertIsInstance(body.get("typed_proof"), dict, "the delete post has no typed proof")
        return body["typed_proof"]

    def parse(self, line):
        """The plugin's rule-A cleaning of a typed line (P5). Missing is an assertion."""
        fn = getattr(ds, "account_delete_parse", None)
        self.assertTrue(callable(fn), "the plugin has no account_delete_parse")
        return fn(line)

    # --- P1: only the person's own typed line starts the step ----------------------------------------------------------
    def test_p1_a_line_not_typed_by_the_person_never_starts_the_step(self):
        for source in ("sdk", "tool"):  # a headless line; a line a tool result carries
            self.calls.clear()
            self.answer(LINE, source=source)
            self.stop()
            self.assertEqual(self.posted(), [], source)
            self.assertEqual(self.resumed(), [], source)
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])

    def test_p1_the_models_own_text_never_starts_the_step(self):
        pid = str(uuid.uuid4())
        inp = {"session_id": "s1", "prompt": LINE, "hook_event_name": "UserPromptSubmit", "cwd": self.folder,
               "prompt_id": pid, "transcript_path": self.transcript("s1")}
        self.hook(ds.cmd_prompt, inp)
        with open(self.transcript("s1"), "a") as f:  # the line is in the transcript, but as the model's text
            f.write(json.dumps({"type": "assistant", "promptId": pid, "timestamp": time.strftime(
                "%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "message": {"role": "assistant", "content": [
                    {"type": "text", "text": LINE}]}}) + "\n")
        self.check(pid)
        self.stop()
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.resumed(), [])

    # --- P2: no email, a bad one, a letter that is not plain ASCII: a line, and nothing is sent ----------------------------
    def test_p2_no_email_a_bad_one_or_non_ascii_sends_nothing(self):
        before = len(self.spawned)
        cases = (("dds delete my account", W4_NO_EMAIL), ("dds delete my account bob", W4_NO_EMAIL),
                 ("dds delete my account bob@example", W4_NO_EMAIL),
                 ("dds delete my account bob@example.com please", W4_NO_EMAIL),
                 ("dds delete my account bob@example.com amy@example.com", W4_NO_EMAIL),
                 ("dds delete my account bоb@example.com", W6),  # a Cyrillic o
                 ("dds delete my account bob＠example.com", W6),  # a full-width @
                 ("dds delete my account boK@example.com", W6),  # the Kelvin sign: str.lower would make it a k
                 ("dds delete my account boſ@example.com", W6),  # the long s: casefold would make it an s
                 ("datastash delete my account Bob@Exämple.com", W6),
                 ("dds delete my account you@email.com", ds.EXAMPLE_EMAIL_LINE))
        for text, line in cases:
            with self.sub(text=text):
                v, _pid = self.prompt(text)
                self.assertEqual(self.blocked(v), ("block", ds._plain_typed(line)))
        self.assertEqual(self.calls, [])
        self.assertEqual([a for a in self.spawned[before:] if "status-verify" in a[0]], [])  # no checker was handed anything

    # --- P3 and P8: W1 right away, and it does not block the prompt ----------------------------------------------------
    def test_p3_p8_w1_is_shown_before_the_delete_post_and_the_prompt_is_not_blocked(self):
        v, pid = self.prompt(LINE)
        v = self.out(v)
        self.assertNotIn("decision", v)  # a blocked prompt is never written to the transcript: the step would never run
        self.assertEqual(v.get("systemMessage"), W1)
        self.assertIn(W1, (v.get("hookSpecificOutput") or {}).get("additionalContext") or "")
        self.assertEqual(len(self.counted()), 1)
        self.assertEqual(self.posted(), [])  # W1 is shown first: nothing is deleted yet
        self.assertTrue(any(a[0][-1] == pid for a in self.spawned), "the prompt hook started no checker")
        self.check(pid)  # the checker finds the typed entry in the transcript and the step runs
        self.assertEqual(len(self.posted()), 1)
        self.assertEqual(self.shown(), "datastash: " + W3)

    def test_p3_w1_names_the_typed_email(self):
        email = "amy.b@example.org"
        v, _pid = self.prompt(f"dds delete my account {email}")
        self.assertEqual(self.out(v).get("systemMessage"), shown_as("W1", email))

    def test_p3_one_workbook_reads_in_the_singular(self):
        self.count = (200, {"account_id": ACCOUNT, "workbooks": 1})
        v, _pid = self.prompt(LINE)
        self.assertEqual(self.out(v).get("systemMessage"), W1.replace("12 workbooks", "1 workbook"))

    def test_p3_w1_only_after_the_check_started(self):
        real = ds.start_check
        self.addCleanup(setattr, ds, "start_check", real)
        ds.start_check = lambda shape, kind, prompt, data: False
        v, _pid = self.prompt(LINE)
        line = getattr(ds, "ACCOUNT_DELETE_NOT_STARTED_LINE", None)
        self.assertIsInstance(line, str, "the plugin has no ACCOUNT_DELETE_NOT_STARTED_LINE")
        decision, reason = self.blocked(v)
        self.assertEqual((decision, reason), ("block", ds._plain_typed(line.format(email=EMAIL))))
        self.assertNotIn("deleting", reason.lower())
        self.assertEqual(self.posted(), [])

    # --- the count_only call: short timeout; no answer is W7 and nothing is recorded ------------------------------------------
    def test_count_only_has_a_short_timeout_and_the_login_and_only_the_email(self):
        self.prompt(LINE)
        c = self.one_count()
        self.assertEqual((c[0], c[2], c[3]), ("POST", ACCESS, {"email": EMAIL, "count_only": True}))
        self.assertLessEqual([t for t in self.timeouts if t[0]][0][1], 10)

    def test_count_only_with_no_answer_is_w7_and_records_nothing(self):
        before = len(self.spawned)
        for bad in (OSError("down"), (502, {"error": "bad_gateway"}), (200, {"nope": 1}),
                    (200, {"account_id": "x", "workbooks": 12})):
            with self.sub(bad=repr(bad)):
                self.count = bad
                v, _pid = self.prompt(LINE)
                decision, reason = self.blocked(v)
                self.assertEqual((decision, reason), ("block", W7))
                self.assertTrue(ds.is_refusal_line(reason))  # shown plain, never under "This is not an error"
        self.assertEqual([a for a in self.spawned[before:] if "status-verify" in a[0]], [])
        self.assertEqual(self.posted(), [])

    # --- P4: the proof is over the CLEANED line -------------------------------------------------------------------------------
    def test_p4_the_proof_signs_the_cleaned_line_for_this_accounts_action(self):
        raw = "DDS  Delete my Account Bob@X.com "
        clean = "dds delete my account bob@x.com"
        v, pid = self.answer(raw)
        self.assertEqual(self.shown(), "datastash: " + shown_as("W3", "bob@x.com"))
        _m, _p, key, body = self.one_post()
        self.assertEqual(key, ACCESS)  # this computer's own login
        self.assertEqual(sorted(body), ["email", "run_id", "secret_sha256", "typed_proof"])
        self.assertEqual(body["email"], "bob@x.com")
        self.assertRegex(body["run_id"], ds.GRANT_ID_RE)
        self.assertRegex(body["secret_sha256"], r"[0-9a-f]{64}")
        p = self.proof(body)
        self.assertEqual(p.get("typed_sha256"), hashlib.sha256(clean.encode()).hexdigest())
        self.assertNotEqual(p.get("typed_sha256"), hashlib.sha256(raw.encode()).hexdigest())
        self.assertTrue(test_xli511.mac_ok(p, f"account_delete:{ACCOUNT}", clean, pid))
        self.assertFalse(test_xli511.mac_ok(p, "account_delete", clean, pid))  # never a bare action
        self.assertNotIn(raw, json.dumps(body))
        self.assertEqual(self.sent(ds.UNINSTALL_ALL_PATH), [])

    def test_p4_the_account_id_is_the_one_count_only_answered_in_lower_case(self):
        self.count = (200, {"account_id": ACCOUNT.upper(), "workbooks": 12})
        _v, pid = self.answer(LINE)
        p = self.proof(self.one_post()[3])
        self.assertTrue(test_xli511.mac_ok(p, f"account_delete:{ACCOUNT}", LINE, pid))

    def test_p4_the_datastash_form_is_the_same_line_with_its_own_word(self):
        line = "datastash delete my account " + EMAIL
        _v, pid = self.answer(line)
        p = self.proof(self.one_post()[3])
        self.assertTrue(test_xli511.mac_ok(p, f"account_delete:{ACCOUNT}", line, pid))

    # --- P5: the cleaning, case for case, against the shared fixture ------------------------------------------------------------
    def test_p5_the_shared_fixture_is_the_one_both_sides_pin(self):
        with open(FIXTURE, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), FIXTURE_SHA256)

    def test_p5_every_fixture_case_cleans_as_the_fixture_says(self):
        with open(FIXTURE, encoding="utf-8") as f:
            cases = json.load(f)["cases"]
        self.assertGreaterEqual(len(cases), 16)
        for c in cases:
            with self.sub(case=c["name"]):
                got = self.parse(c["line"])
                if c["clean"] is None:
                    self.assertTrue(got is None or got[0] != "ok", got)
                else:
                    self.assertEqual(got, ("ok", c["clean"], c["email"]))

    def test_p5_non_ascii_is_refused_before_any_folding(self):
        self.assertEqual((self.parse("dds delete my account boK@example.com") or (None,))[0], "ascii")
        self.assertEqual((self.parse("dds delete my account boſ@example.com") or (None,))[0], "ascii")
        self.assertEqual(self.parse("dds delete my account BOB@EXAMPLE.COM"),
                         ("ok", "dds delete my account bob@example.com", EMAIL))
        self.assertEqual(self.parse("dds delete my account bad"), ("email", None, None))
        self.assertIsNone(self.parse("please delete my account bob@example.com"))
        self.assertIsNone(self.parse("remove my account"))

    # --- P6: the coded refusals are the approved lines; any other refusal shows the server's line; a 5xx calls resume once ------
    def test_p6_each_coded_refusal_is_the_approved_line_with_the_typed_email(self):
        # the server sends the example address in its own words (it never sends the email): the plugin fills the typed one
        email = "amy.b@example.org"
        line = f"dds delete my account {email}"
        cases = (("fleet_login", 403, "W2"), ("bad_email", 400, "W4"), ("not_this_account", 403, "W4"),
                 ("needs_sign_in", 409, "W5"), ("not_finished", 409, "W7"))
        for code, status, w in cases:
            body = {"error": code, "code": code, "message": APPROVED[w]}
            want = shown_as(w, email)
            with self.sub(code=code, at="count_only"):
                self.calls.clear()
                self.count, self.delete = (status, body), DELETED
                v, _pid = self.prompt(line)
                decision, reason = self.blocked(v)
                self.assertEqual((decision, reason), ("block", want))
                self.assertNotIn("you@email.com", reason)
                self.assertEqual(self.posted(), [])
            with self.sub(code=code, at="delete"):
                self.calls.clear()
                self.count, self.delete = (200, {"account_id": ACCOUNT, "workbooks": 12}), (status, body)
                self.answer(line)
                self.assertEqual(self.shown(), "datastash: " + want)
                self.assertEqual(len(self.posted()), 1)
                self.assertEqual(self.resumed(), [])

    def test_p6_a_refusal_at_count_only_shows_the_servers_line(self):
        msg = "Nothing was deleted, because the account is locked."
        self.count = (403, {"error": "datastash_sync_needed", "message": msg})
        v, _pid = self.prompt(LINE)
        self.assertEqual(self.blocked(v), ("block", msg))
        self.assertEqual(self.posted(), [])

    def test_p6_a_refusal_at_the_delete_shows_the_servers_line(self):
        msg = "Nothing was deleted, because the account has a paid plan."
        self.delete = (409, {"error": "subscription_active", "code": "subscription_active", "message": msg})
        self.answer(LINE)
        self.assertEqual(self.shown(), "datastash: " + msg)
        self.assertEqual(self.resumed(), [])
        self.assertEqual(len(self.posted()), 1)

    def test_p6_a_refusal_with_no_words_is_the_plugins_own_refusal_line(self):
        self.delete = (403, {"error": "not_typed"})
        self.answer(LINE)
        self.assertEqual(self.shown(), "datastash: " + ds._plain_typed(ds.server_refused({"error": "not_typed"})))

    def test_p6_a_running_job_is_w7(self):
        self.delete = (409, {"error": "not_finished", "code": "not_finished",
                             "message": "Wait a minute, then call again to finish deleting."})
        self.answer(LINE)
        self.assertEqual(self.shown(), "datastash: " + W7)  # never "call again", which means nothing to the person
        self.assertEqual(self.resumed(), [])

    def test_p6_a_5xx_or_no_answer_calls_resume_once_with_the_runs_secret_then_w3(self):
        for bad in ((502, {"error": "bad_gateway"}), OSError("dropped"), (500, {})):
            with self.sub(bad=repr(bad)):
                self.calls.clear()
                self.delete = bad
                self.answer(LINE)
                self.assertEqual(self.shown(), "datastash: " + W3)
                r = self.resumed()
                self.assertEqual(len(r), 1)
                post = self.one_post()[3]
                self.assertEqual((r[0][2], sorted(r[0][3])), (None, ["run_id", "secret"]))  # no login: the run's own secret
                self.assertEqual(r[0][3]["run_id"], post["run_id"])
                self.assertEqual(hashlib.sha256(r[0][3]["secret"].encode()).hexdigest(), post["secret_sha256"])

    def test_p6_a_resume_that_does_not_finish_is_w7(self):
        self.delete = OSError("dropped")
        for resume in ((409, {"error": "not_finished"}), (500, {}), (200, {"deleted": False})):
            with self.sub(resume=repr(resume)):
                self.calls.clear()
                self.answers[ds.UNINSTALL_ALL_RESUME_PATH] = resume
                self.answer(LINE)
                self.assertEqual(self.shown(), "datastash: " + W7)
                self.assertEqual(len(self.resumed()), 1)

    def test_p6_w3_names_the_typed_email(self):
        email = "amy.b@example.org"
        for got in ((200, {"deleted": True, "run_id": "x", "counts": dict(COUNTS, workbooks=1)}),
                    (200, {"deleted": True, "run_id": "x"})):
            with self.sub(got=repr(got)):
                self.delete = got
                self.answer("DDS delete my account  Amy.B@Example.org")
                self.assertEqual(self.shown(), "datastash: " + shown_as("W3", email))

    # --- P7: a fleet login or no login never calls the server --------------------------------------------------------------------
    def test_p7_a_fleet_login_never_calls_the_server(self):
        real = ds.fleet_login
        self.addCleanup(setattr, ds, "fleet_login", real)
        ds.fleet_login = lambda: "build-fleet"
        v, _pid = self.prompt(LINE)
        self.assertEqual(self.blocked(v), ("block", W2))
        self.assertEqual(self.calls, [])

    def test_p7_no_login_never_calls_the_server(self):
        real = ds.login_present
        self.addCleanup(setattr, ds, "login_present", real)
        ds.login_present = lambda *a, **k: False
        v, _pid = self.prompt(LINE)
        self.assertEqual(self.blocked(v), ("block", ds._plain_typed(ds.REMOVE_SIGN_IN_LINE)))
        self.assertEqual(self.calls, [])

    def test_the_sign_in_email_is_never_used_in_place_of_the_typed_one(self):
        self.answer(f"dds delete my account {SIGN_IN_EMAIL}")
        self.assertEqual(self.one_post()[3]["email"], SIGN_IN_EMAIL)
        self.assertEqual(self.one_count()[3]["email"], SIGN_IN_EMAIL)


# pytest collects what AccountDelete inherits from the email sign-in's own tests too (run by test_email_signin.py):
# they are not this card's, so they are not run again here
for _name in dir(test_xli511.Base511):
    if _name.startswith("test") and _name not in vars(AccountDelete):
        setattr(AccountDelete, _name, None)


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite()
    suite.addTests(AccountDelete(n) for n in loader.getTestCaseNames(AccountDelete) if n in AccountDelete.__dict__)
    return suite


if __name__ == "__main__":
    unittest.main()
