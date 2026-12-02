#!/usr/bin/env python3
"""Offline tests for XLI-502 (plugin 1.0.68, owner 11-29: "can we also accept dds sync?"): the person's typed
"dds sync" works exactly where "datastash sync" works, case-insensitive like it:
- "dds sync" / "sync dds" turns keeping on and opens the one sync start (with the typed proof), like "datastash sync";
- "dds sync tes.EMAIL" asks for the code and "dds sync CODE" signs in, with the same lines, the same Done and onboarding,
  and the same requests to datastash (the server cannot tell the forms apart);
- the same person-typed check refuses a "dds sync" line the person did not type (sdk/piped, a mid-turn line Claude
  Code marks as not typed here, a headless host), exactly as it refuses "datastash sync";
- the sync line names the short form once.
No network, no key; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli502.py"""
import os
import shutil
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as tes  # noqa: E402  (modules, so their own test classes are not run again here)
import test_onboarding as tob  # noqa: E402
import test_xli430 as t430  # noqa: E402
from test_xli432 import MARKS  # noqa: E402
from test_install import ds, signed_in_msg  # noqa: E402

LONG = ("datastash sync", "sync datastash")
SHORT = ("dds sync", "sync dds")
PAIRS = (("datastash sync", "dds sync"), ("sync datastash", "sync dds"))
CASES = ("{}", "{}.", "{}!", "  {}  ", "{U}", "{T}", "{T}.")


def masked(body):
    """A request body with its per-run random values (proofs, PKCE challenge) masked: what is left is what the form
    could change."""
    if not isinstance(body, dict):
        return body
    return {k: ("<random>" if any(w in k for w in ("proof", "challenge", "verifier", "nonce")) else v)
            for k, v in body.items()}


def forms(words):
    return [c.replace("{U}", words.upper()).replace("{T}", words.title()).format(words) for c in CASES]


class Parse(unittest.TestCase):
    def test_every_short_form_parses_like_the_long_form(self):
        for long_w, short_w in PAIRS:
            for lf, sf in zip(forms(long_w), forms(short_w)):
                with self.subTest(long=lf, short=sf):
                    self.assertEqual(ds.onboard_phrase(lf), "sync")
                    self.assertEqual(ds.onboard_phrase(sf), "sync")
                    for tail, email, code in ((" " + tes.EMAIL, tes.EMAIL, None), (" " + tes.EMAIL.upper(), tes.EMAIL, None),
                                              (" 482913", None, "482913"), ("  482913 ", None, "482913")):
                        self.assertEqual((ds.sync_email_of(sf.strip(".! ") + tail),
                                          ds.sync_code_of(sf.strip(".! ") + tail)), (email, code))
                        self.assertEqual((ds.sync_email_of(lf.strip(".! ") + tail),
                                          ds.sync_code_of(lf.strip(".! ") + tail)), (email, code))

    def test_what_the_long_form_refuses_the_short_form_refuses(self):
        for long_w, short_w in PAIRS:
            for pat in ("please {} my stuff", "{}s", "x{}", "{} now", "{} 48291", "{} 4829134", "{} you@",
                        "{}\nmore", "{} " + tes.EMAIL + " 482913", "{}  " + tes.EMAIL):
                lf, sf = pat.format(long_w), pat.format(short_w)
                with self.subTest(long=lf, short=sf):
                    self.assertEqual(ds.onboard_phrase(sf), ds.onboard_phrase(lf))
                    self.assertEqual(ds.sync_email_of(sf), ds.sync_email_of(lf))
                    self.assertEqual(ds.sync_code_of(sf), ds.sync_code_of(lf))
        for t in ("dds", "dds syn", "ddss sync", "d d s sync", "dds sync dds", "datastash dds sync"):
            self.assertIsNone(ds.onboard_phrase(t), t)
            self.assertIsNone(ds.sync_code_of(t + " 482913"), t)

    def test_the_other_dds_phrases_are_untouched(self):
        self.assertEqual(ds.onboard_phrase("dds stats"), "dds_stats")
        self.assertEqual(ds.onboard_phrase("dds update"), "dds_update")
        self.assertTrue(ds.AB_ON_RE.fullmatch("dds on"))
        self.assertFalse(ds.AB_ON_RE.fullmatch("dds sync"))
        self.assertFalse(ds.AB_OFF_RE.fullmatch("dds sync"))

    def test_the_sync_line_names_the_short_form_once(self):
        self.assertEqual(ds.SYNC_TYPE_LINE.count("dds sync"), 1)
        self.assertIn("Type **dds sync** to keep", ds.SYNC_TYPE_LINE)  # XLI-545: the dds form only
        self.assertNotIn("datastash sync", ds.SYNC_TYPE_LINE)


class KeepOn(tob.OnboardBase):
    def test_typed_dds_sync_turns_on_keep_and_one_sync_start(self):
        for text in ("dds sync", "DDS Sync.", "sync dds", "Sync DDS"):
            with self.subTest(text=text):
                self.tearDown()  # a fresh computer for each form
                self.setUp()
                self.install()
                out = self.typed_phrase(text)
                self.assertEqual(out["hookSpecificOutput"]["additionalContext"], ds.SYNC_TYPED_AI)
                self.assertEqual(ds.keep_state(), "yes")
                self.goes_out(self.sync_call("PreToolUse"))
                post = self.sync_call("PostToolUse", answer={"sync": "on"})
                self.assertIn("----\n" + ds.SYNCED_LINE + "\n----", post["hookSpecificOutput"]["additionalContext"])
                self.assertTrue(ds.sync_on())
                self.assertTrue(ds.timers_choice()["on"])
                self.assertEqual(self.sync_call("PreToolUse")["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_dds_sync_not_typed_by_the_person_turns_nothing_on(self):
        self.install()
        for text in ("dds sync", "sync dds"):
            self.prompt(text, source="sdk")
            self.run_checks()
            self.assertEqual(self.sync_call("PreToolUse")["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertFalse(ds.sync_on())
            self.assertNotEqual(ds.keep_state(), "yes")


class KeepProof(tob.TypedSync):
    def test_the_dds_start_carries_the_login_proof_over_the_typed_text(self):
        ds.read_answer_key = lambda: (tob.LOGIN_KEY, tob.GRANT)
        self.install()
        self.typed_phrase("dds sync")
        self.check_proof(self.sync_call("PreToolUse"), "start", f"grant:{tob.GRANT}", tob.LOGIN_KEY, typed="dds sync")


for _cls, _base in ((KeepOn, tob.OnboardBase), (KeepProof, tob.TypedSync)):
    for _name in [n for n in dir(_base) if n.startswith("test_")]:
        setattr(_cls, _name, None)  # test/test_onboarding.py runs those


class EmailBoth(tes.EmailSignIn):
    def flow(self, word):
        _v, pid = self.prompt(f"{word} {tes.EMAIL}")
        self.check(pid)
        first = self.stop()["systemMessage"]
        v, pid = self.prompt(f"{word} 482913")
        self.check(pid)
        return v, first, self.stop()["systemMessage"], [(c[0], c[1], masked(c[3])) for c in self.calls]

    def test_dds_sync_email_then_code_is_the_same_sign_in(self):
        got = {}
        for word in LONG + SHORT + ("DDS SYNC", "Dds Sync"):
            self.tearDown()  # a fresh computer for each form
            self.setUp()
            got[word] = self.flow(word)
            self.assertTrue(ds.email_login(), word)
            self.assertIsNotNone(ds.read_key("web-app"), word)
        want = got["datastash sync"]
        self.assertEqual(want[1], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))
        self.assertEqual(want[2], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))
        for word, g in got.items():
            with self.subTest(word=word):
                self.assertEqual(g[0], want[0])  # the hook's own lines and AI note
                self.assertEqual(g[1:3], want[1:3])  # Check your email, then Done and the onboarding
                self.assertEqual(g[3], want[3])  # the same requests and bodies: the server gets the same request

    def test_the_short_forms_not_typed_by_the_person_send_nothing(self):
        for text in (f"dds sync {tes.EMAIL}", f"sync dds {tes.EMAIL}", "dds sync 482913"):
            _v, pid = self.prompt(text, source="sdk")
            self.check(pid)
            self.assertEqual(self.calls, [], text)

    def test_the_example_address_is_refused_in_the_short_form_too(self):
        v, _pid = self.prompt("dds sync you@email.com")
        self.assertEqual(v["reason"], ds._plain_typed(ds.EXAMPLE_EMAIL_LINE))
        self.assertEqual(self.calls, [])

    def test_a_dds_code_with_no_code_asked_sends_nothing(self):
        _v, pid = self.prompt("dds sync 482913")
        self.check(pid)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds.NO_CODE_ASKED_LINE)


for _name in [n for n in dir(tes.EmailSignIn) if n.startswith("test_")]:
    setattr(EmailBoth, _name, None)  # test/test_email_signin.py runs those


class BusyBoth(t430.BusySession):
    """The mid-turn (XLI-430) path with the XLI-432 marks: the short form is refused exactly like the long form."""
    def email_sent_as(self, word):
        _v, pid = self.prompt(f"{word} {tes.EMAIL}")
        self.check(pid)
        self.assertEqual(self.paths(), [ds.EMAIL_WAIT_PATH, ds.EMAIL_START_PATH])
        return pid

    def outcome(self, word, entry_of, terminal=True):
        self.calls.clear()
        ds.terminal_host_proven = lambda chain=None: terminal
        ds.EMAIL_CODE_LIFE = 2
        running = self.email_sent_as(word)
        self.hook_only(f"{word} 482913", running)
        e = entry_of(f"{word} 482913")
        if e is not None:
            self.write(e)
        self.check(running)
        return self.code_sent(), ds.email_login()

    def same(self, entry_of, terminal=True, words=SHORT):
        """Each form on a fresh computer (the long form's refusals are test/test_xli430.py and test_xli432.py)."""
        for i, word in enumerate(words):
            self.tearDown()  # a fresh computer for each form
            self.setUp()
            tp = self.transcript("s1")
            if os.path.exists(tp):  # and a fresh session: an earlier case's lines never prove this one (never rm)
                shutil.move(tp, f"{tp}.{time.time():.6f}.{i}.done")
            yield word, self.outcome(word, entry_of, terminal)

    def test_a_plain_midturn_short_form_signs_in(self):
        for word, got in self.same(lambda t: self.midturn(t), words=LONG + SHORT + ("DDS Sync",)):
            self.assertEqual(got, (True, True), word)

    def test_each_not_typed_mark_refuses_the_short_form_like_the_long_form(self):
        for k in MARKS:
            for where in ("a_" + k, k):
                for word, got in self.same(lambda t, w=where: self.midturn(t, **{w: True})):
                    self.assertEqual(got, (False, False), (k, where, word))

    def test_headless_desktop_and_not_human_refuse_the_short_form(self):
        for entry_of, terminal in ((lambda t: self.midturn(t), False),
                                   (lambda t: self.midturn(t, entrypoint="sdk-cli"), True),
                                   (lambda t: self.midturn(t, entrypoint="claude-desktop"), True),
                                   (lambda t: self.midturn(t, a_origin={"kind": "system"}), True),
                                   (lambda t: self.midturn(t, a_commandMode="task-notification"), True),
                                   (lambda t: None, True)):
            for word, got in self.same(entry_of, terminal, words=LONG + SHORT):  # both forms, side by side
                self.assertEqual(got, (False, False), word)

    def test_a_midturn_long_form_never_proves_a_short_form_line(self):
        running = self.email_sent_as("dds sync")
        self.hook_only("dds sync 482913", running)
        self.write(self.midturn("datastash sync 482913"))  # other text than the hook's prompt
        ds.EMAIL_CODE_LIFE = 2
        self.check(running)
        self.assertFalse(self.code_sent())


for _name in [n for n in dir(t430.BusySession) if n.startswith("test_")]:
    setattr(BusyBoth, _name, None)  # test/test_xli430.py runs those


if __name__ == "__main__":
    unittest.main()
