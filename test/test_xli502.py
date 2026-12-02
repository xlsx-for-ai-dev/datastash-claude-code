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
    pass


class KeepProof(tob.TypedSync):
    pass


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


for _name in [n for n in dir(t430.BusySession) if n.startswith("test_")]:
    setattr(BusyBoth, _name, None)  # test/test_xli430.py runs those


if __name__ == "__main__":
    unittest.main()
