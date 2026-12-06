#!/usr/bin/env python3
"""Offline tests for XLI-715 (install 7b): the fleet join says why it did not join.
- Every exit of the join (before and after the request) writes exactly one `fleet:` line in the enroll log (counts
  only: no key, token, hash, path or agent name). A machine with no fleet key and no incoming key writes none.
- XLI-676: the background fleet-join helper and the join over an old sign-in are gone; a machine with no login joins
  in the hook, and these exits are checked on that machine.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_fleet_join_says_why.py"""
import hashlib
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_fleet_key as tfk  # noqa: E402  (the module, so its own tests are not collected here)
from test_install import ds  # noqa: E402

SID = "0f9c2a7e-1b2c-4d5e-8f90-123456789abc"
SECRETS = (tfk.FLEET_KEY, tfk.REFRESH, tfk.ACCESS, tfk.LOGIN_ANSWER, hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16])


def own_tests_only(cls):
    """Only the class's own tests run here (the base classes' tests are their files')."""
    for base in cls.__mro__[1:]:
        for n in vars(base):
            if n.startswith("test_") and n not in vars(cls):
                setattr(cls, n, None)
    return cls


@own_tests_only
class FleetJoinSaysWhy(tfk.FleetKey):
    def setUp(self):
        super().setUp()
        self.saved.setdefault("LOGIN_PREVIOUS_FILE", ds.LOGIN_PREVIOUS_FILE)
        ds.LOGIN_PREVIOUS_FILE = os.path.join(ds.CONF, os.path.basename(ds.LOGIN_PREVIOUS_FILE))
        ds.computer_cred = self.saved["computer_cred"]  # the real one: the sign-in's own record says which it is
        for k in ("_keychain_state", "HOOK_START_SECONDS", "off_here", "recent_folders"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.recent_folders = lambda now=None, days=None: []
        ds._FOLDER_KEYS.clear()
        ds._keychain_state = lambda: "present"  # a sign-in in the keychain; `security` is never run here
        self.root = os.path.dirname(self.folder)

    # --- the fixtures
    def old_signin(self):
        ds._save_login(tfk.REFRESH, tfk.ACCESS, 900, tfk.LOGIN_ANSWER, tfk.GRANT)  # computer=False: the old sign-in
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))

    def hold_key(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (tfk.FLEET_KEY + "\n").encode())
        os.close(fd)

    def no_login(self, hold=False):
        """A machine with no login holding the fleet key (hold: this computer made it, so it waits)."""
        self.hold_key()
        if hold:
            ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]}))
        self.assertFalse(ds.login_present())

    # --- helpers
    def joins(self):
        return [c[3] for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]

    def start(self, cwd=None, sid=SID):
        return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "source": "startup",
                                        "cwd": cwd or self.folder})

    def runs(self, kind="fleet-join"):
        return [a[a.index("--run") + 1] for a, _cwd in self.spawned if kind in a]

    def log_lines(self):
        p = ds.log_path("enroll")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [x.split(" ", 1)[1] for x in f.read().splitlines() if " fleet" in x]

    def new_lines(self, before):
        return self.log_lines()[before:]

    def clean_log(self):
        p = ds.log_path("enroll")
        text = ""
        if os.path.exists(p):
            with open(p) as f:
                text = f.read()
        for s in SECRETS:
            self.assertNotIn(s, text)
        self.assertNotIn(self.root, text)

    # --- every exit of the join writes one fleet line (before and after the request)
    def one_line(self, want, fn=None):
        before = len(self.log_lines())
        (fn or ds.fleet_join)()
        got = self.new_lines(before)
        self.assertEqual(got, [want])
        self.clean_log()

    def test_exit_no_usable_key(self):
        self.no_login()
        os.rename(ds.FLEET_KEY_FILE, ds.FLEET_KEY_FILE + ".x")
        os.symlink(ds.FLEET_KEY_FILE + ".x", ds.FLEET_KEY_FILE)  # a link is never opened: no key read, no line
        self.one_line("fleet: not joined (no fleet key here)")

    def test_exit_made_here(self):
        self.no_login(hold=True)
        self.one_line("fleet: key made on this computer; waits")
        self.assertEqual(self.joins(), [])

    def test_exit_refused_before(self):
        self.no_login()
        ds.write_private(os.path.join(ds.STATE, "fleet-refused.json"),
                         json.dumps({"k": hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]}))
        self.one_line("fleet: not joined (refused before)")

    def raising(self, exc):
        real = ds.http

        def fake(method, path, **kw):
            if path == ds.FLEET_JOIN_PATH:
                self.calls.append((method, path, kw.get("key"), kw.get("body")))
                raise exc
            return real(method, path, **kw)
        ds.http = fake

    def test_exit_no_answer(self):
        import http.client
        self.no_login()
        for exc, name in ((urllib.error.URLError("down"), "URLError"), (ValueError("bad json"), "ValueError"),
                          (http.client.HTTPException("x"), "HTTPException"), (OSError("x"), "OSError"),
                          (TimeoutError("x"), "TimeoutError")):
            with self.subTest(name=name):
                self.raising(exc)
                self.one_line(f"fleet: not joined (no answer: {name})")

    def test_exit_http_status(self):
        self.no_login()
        for status in (500, 429, 503):
            with self.subTest(status=status):
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "x"})
                self.one_line(f"fleet: not joined (no answer: http {status})")

    def test_exit_refused_not_imported(self):
        self.no_login()
        for status in (400, 401, 403):
            with self.subTest(status=status):
                ds._drop(os.path.join(ds.STATE, "fleet-refused.json"))
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "fleet_key_refused"})
                before = len(self.log_lines())
                self.assertEqual(ds.fleet_join(), ds.FLEET_REFUSED_LINE)
                self.assertEqual(self.new_lines(before), [f"fleet: not joined (refused {status})"])
                self.clean_log()

    def test_exit_refused_imported_keeps_its_own_line(self):
        kh = hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]
        for status in (400, 401, 403):
            with self.subTest(status=status):
                self.no_login()
                ds.write_private(ds.FLEET_IMPORTED_FILE, json.dumps({"k": kh}))  # a key that came in before 1.0.129
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "fleet_key_refused"})
                before = len(self.log_lines())
                self.assertIsNone(ds.fleet_join())
                got = self.new_lines(before)
                self.assertEqual(got[-1], "fleet: imported key refused; removed")
                self.assertEqual([x for x in got if "not joined" in x], [])
                self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE))
                self.clean_log()

    def test_exit_bad_answer(self):
        self.no_login()
        self.answers[ds.FLEET_JOIN_PATH] = (200, {"access_token": "nope"})
        self.one_line("fleet: not joined (bad answer)")

    def test_no_fleet_key_no_line(self):
        self.old_signin()
        self.start(cwd=self.folder)
        ds.off_here = lambda inp: True
        self.start(cwd=self.folder)
        ds._forget_login()
        ds.off_here = self.saved["off_here"]
        self.start(cwd=self.folder)  # a machine with no login: the in-hook join, no key: no line
        self.assertEqual(self.log_lines(), [])
        self.assertEqual(self.runs(), [])

    # --- guards (pass on both sides)
    def test_the_made_here_hold_waits_then_joins(self):
        self.no_login(hold=True)
        self.assertIsNone(ds.fleet_join())
        self.assertIn("fleet: key made on this computer; waits", self.log_lines())
        self.assertEqual(self.joins(), [])
        ds._drop(ds.FLEET_MADE_FILE)  # the hold lifted
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        self.assertEqual(len(self.joins()), 1)

    def test_a_machine_with_no_login_joins_in_the_hook(self):
        self.hold_key()
        self.assertFalse(ds.login_present())
        self.start(cwd=self.folder)
        self.assertEqual(len(self.joins()), 1)
        self.assertEqual(self.runs(), [])
        self.assertTrue(ds.computer_cred())


if __name__ == "__main__":
    unittest.main()
