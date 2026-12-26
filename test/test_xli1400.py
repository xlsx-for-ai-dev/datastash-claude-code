#!/usr/bin/env python3
"""Offline tests for XLI-1400 (plugin part; the server part is senoff/x-live#1022): a renewal race must not end a sign-in,
and an ended sign-in heals itself.
- P1: two config folders of one OS user share ONE keychain item. Their refreshes are serialised by a lock keyed by the
  TOKEN STORE (the keychain item, or the realpath of the refresh file), not by the folder's login.lock: while one folder's
  renewal of T0 is in flight, the other sends no renewal; afterwards it renews the NEW token (T1), never T0 again.
- P2: store=file in two folders: separate copies, separate locks (the plan's honest note: a copy is its own holder).
- P3: a refused renewal (401) whose recorded reason is absent, copied or lifetime calls fleet_join once with the box's
  fleet key and the PREVIOUS refresh token (so the server revives the same grant), then goes on with the new login; a
  reason that is a person's end (sign_out, logout, removed, stop_all, uninstall, fleet_key_revoked) calls nothing.
- The fleet key is read from a mode-600 file (a readable one is not used) and never printed or logged.
Made-up values only. No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1400.py"""
import io
import json
import os
import stat
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import Base, ds  # noqa: E402
import harness  # noqa: E402

T0, T1, T2 = "dsrt_" + "0" * 43, "dsrt_" + "1" * 43, "dsrt_" + "2" * 43
FLEET_KEY = "dsfk_" + "K" * 43
JOIN_RT, JOIN_AT = "dsrt_" + "j" * 43, "dsat_" + "j" * 43
PATHS = (("LOGIN_FILE", "login.json"), ("LOGIN_REFRESH_FILE", "login.refresh"), ("LOGIN_ACCESS_FILE", "login.access.json"),
         ("LOGIN_LOCK_FILE", "login.lock"), ("LOGIN_PREVIOUS_FILE", "login.previous"), ("SIGNED_OUT_FILE", "signed-out.json"),
         ("FLEET_KEY_FILE", "fleet.key"), ("FLEET_LOGIN_FILE", "login.fleet.json"), ("EMAIL_LOGIN_FILE", "login.email.json"),
         ("FLEET_MADE_FILE", "fleet-made.json"), ("FLEET_IMPORTED_FILE", "fleet-imported.json"))
# why recorded for the cut by the server: the plugin heals only these (and an answer with no reason at all)
HEAL_WHY = (None, "copied", "lifetime")
NEVER_HEAL_WHY = ("sign_out", "logout", "removed", "stop_all", "uninstall", "fleet_key_revoked")


class Renewal(Base):
    SESSION_STARTED = False

    def setUp(self):
        super().setUp()
        for k in ("CONF", "STATE", "http", "_keychain_set", "_keychain_get", "_keychain_del", "_keychain_state", "LOGIN_LOCK_WAIT",
                  "setup_row_kick", "computer_signed_in", "computer_cred") + tuple(k for k, _ in PATHS):
            self.saved.setdefault(k, getattr(ds, k))
        self.saved_env = os.environ.pop("DATASTASH_FLEET_KEY", None)
        self.addCleanup(self._put_env_back)
        self.root = os.path.realpath(harness.tmpdir(self, prefix="xli1400-", dir=harness.ROOT))
        self.item = {}  # the fake OS keychain item: ONE per OS user, shared by every config folder
        ds._keychain_get = lambda: self.item.get("rt")
        ds._keychain_set = lambda t: self.item.__setitem__("rt", t) or True
        ds._keychain_del = lambda: self.item.pop("rt", None)
        ds._keychain_state = lambda: "present" if "rt" in self.item else "missing"
        ds.setup_row_kick = lambda agent, here: None
        ds.computer_signed_in = lambda deep=False: None
        ds.computer_cred = lambda: False
        ds.LOGIN_LOCK_WAIT = 0.3
        self.refresh_bodies, self.join_bodies, self.on_refresh = [], [], None
        self.refuse = {}  # refresh token -> (status, body): this token's renewal is refused
        self.n = 0
        ds.http = self.fake_http

    def _put_env_back(self):
        os.environ.pop("DATASTASH_FLEET_KEY", None)
        if self.saved_env is not None:
            os.environ["DATASTASH_FLEET_KEY"] = self.saved_env

    def fake_http(self, method, path, key=None, body=None, form=None, timeout=40, accept=None):
        self.calls.append((method, path, key, body))
        if path == ds.DEVICE_REFRESH_PATH:
            self.refresh_bodies.append(dict(body))
            if body["refresh_token"] in self.refuse:
                st, err = self.refuse[body["refresh_token"]]
                raise ds.ApiError(st, err)
            if self.on_refresh:
                hook, self.on_refresh = self.on_refresh, None
                hook()
            self.n += 1
            nxt = {T0: T1, T1: T2}.get(body["refresh_token"], "dsrt_" + str(self.n + 2) * 43)
            return 200, "application/json", json.dumps({"access_token": "dsat_" + str(self.n) * 43, "refresh_token": nxt,
                                                        "expires_in": 900})
        raise AssertionError(path)

    # --- one config folder = its own paths (CONF, login.lock, login files), as a different DATASTASH_CONFIG_DIR gives
    def use(self, name):
        d = os.path.join(self.root, name)
        ds.CONF, ds.STATE = d, os.path.join(d, "state")
        for k, n in PATHS:
            setattr(ds, k, os.path.join(d, n))
        ds.ensure_dirs()

    def sign_in(self, name, store, token=T0, expired=True):
        """This folder holds a login whose refresh token is `token`, kept in the shared keychain item or its own file."""
        self.use(name)
        if store == "keychain":
            self.item["rt"] = token
            ds.write_private(ds.LOGIN_FILE, json.dumps({"store": "keychain", "at": int(time.time()), "login_id": name * 16}))
        else:
            ds.write_private(ds.LOGIN_REFRESH_FILE, ds._key_file_text(token))
            ds.write_private(ds.LOGIN_FILE, json.dumps({"store": "file", "at": int(time.time()), "login_id": name * 16}))
        ds.write_private(ds.LOGIN_ACCESS_FILE, json.dumps({"token": "dsat_" + "o" * 43,
                                                           "exp": int(time.time()) + (30 if expired else 600)}))
        self.assertEqual(ds.refresh_token(), token)

    def sent(self):
        return [b["refresh_token"] for b in self.refresh_bodies]

    # --- P1
    def test_two_folders_on_one_keychain_item_renew_one_after_the_other(self):
        """P1. While folder A's renewal of T0 is on the wire, folder B (same OS user, same keychain item, its own
        login.lock) must not send a renewal: it would present T0 again and the server reads it as a copied token. After A
        saved T1, B renews T1, never T0."""
        self.sign_in("a", "keychain")
        self.sign_in("b", "keychain")
        seen = {}

        def b_while_a_is_in_flight():
            self.use("b")
            seen["b_token"] = ds.login_token()  # waits on the store lock (0.3 s) and gives up: no renewal, no token
            seen["during"] = self.sent()
            self.use("a")

        self.on_refresh = b_while_a_is_in_flight
        self.use("a")
        self.assertRegex(ds.login_token() or "", ds.ACCESS_RE)
        self.assertEqual(seen["during"], [T0], "folder B sent its own renewal while A's was in flight (the same T0 twice)")
        self.assertIsNone(seen["b_token"])
        self.assertEqual(self.item["rt"], T1)
        self.use("b")
        self.assertRegex(ds.login_token() or "", ds.ACCESS_RE)  # B reads the new token A saved, and renews it
        self.assertEqual(self.sent(), [T0, T1])
        self.assertEqual(self.item["rt"], T2)

    def test_the_store_lock_is_released_when_the_renewal_ends(self):
        """P1: no folder is locked out after a renewal, a refused one, or one that raised."""
        self.sign_in("a", "keychain")
        self.sign_in("b", "keychain")
        self.use("a")
        self.assertRegex(ds.login_token(force=True) or "", ds.ACCESS_RE)
        self.use("b")
        self.assertRegex(ds.login_token(force=True) or "", ds.ACCESS_RE)
        self.use("a")
        self.assertRegex(ds.login_token(force=True) or "", ds.ACCESS_RE)
        self.assertEqual(self.sent(), [T0, T1, T2])

    # --- P2
    def test_two_folders_with_their_own_token_files_have_separate_locks(self):
        """P2: store=file in two folders is two separate copies (two holders): each renews its own token; the lock is
        keyed by the store, and these are two stores. (The server's grace is what covers two copies.)"""
        self.sign_in("a", "file")
        self.sign_in("b", "file")
        seen = {}

        def b_while_a_is_in_flight():
            self.use("b")
            seen["b_token"] = ds.login_token()
            self.use("a")

        self.on_refresh = b_while_a_is_in_flight
        self.use("a")
        self.assertRegex(ds.login_token() or "", ds.ACCESS_RE)
        self.assertRegex(seen["b_token"] or "", ds.ACCESS_RE)
        self.assertEqual(self.sent(), [T0, T0])

    # --- P3: the heal
    def refused(self, why, token=T0, status=401):
        err = {"error": "invalid_grant"}
        if why is not None:
            err["signed_out"] = {"at": "2026-12-26T11:18:24Z", "why": why}
        self.refuse[token] = (status, err)

    def with_fleet_key(self, mode=0o600):
        ds.write_private(ds.FLEET_KEY_FILE, FLEET_KEY + "\n")
        os.chmod(ds.FLEET_KEY_FILE, mode)

    def joining(self):
        """The fleet join answers with a new login; each join body is kept."""
        def post_json(path, body, timeout=None, **kw):
            self.calls.append(("POST", path, None, body))
            self.assertEqual(path, ds.FLEET_JOIN_PATH)
            self.join_bodies.append(dict(body))
            return {"access_token": JOIN_AT, "refresh_token": JOIN_RT, "expires_in": 900, "answer_key": "dsak_" + "g" * 43,
                    "grant_id": "99999999-8888-7777-6666-555555555555", "fleet": "my-fleet"}
        self.saved.setdefault("_post_json", ds._post_json)
        ds._post_json = post_json

    def heal_run(self, why):
        self.sign_in("h", "file")
        self.with_fleet_key()
        self.joining()
        self.refused(why)
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            tok = ds.login_token(force=True)
        return tok, out.getvalue() + err.getvalue()

    def check_heals(self, why):
        tok, said = self.heal_run(why)
        self.assertEqual(len(self.join_bodies), 1, f"why={why!r}: fleet_join was not called exactly once")
        self.assertRegex(tok or "", ds.ACCESS_RE, f"why={why!r}: no live sign-in after the heal")
        self.assertEqual(ds.refresh_token(), JOIN_RT)  # the new login is kept
        self.assertNotIn(FLEET_KEY, said)

    def test_heal_runs_when_the_reason_is_absent(self):
        self.check_heals(None)

    def test_heal_runs_when_the_reason_is_copied(self):
        self.check_heals("copied")

    def test_heal_runs_when_the_reason_is_lifetime(self):
        self.check_heals("lifetime")

    def test_heal_never_runs_after_a_recorded_person_sign_out(self):
        for why in NEVER_HEAL_WHY:
            with self.subTest(why=why):
                self.join_bodies.clear()
                tok, _ = self.heal_run(why)
                self.assertEqual(self.join_bodies, [], f"why={why!r}: healed after a person's end")
                self.assertIsNone(tok)
                self.assertFalse(ds.login_present())  # the login is gone and stays gone
                self.assertEqual(ds.read_json(ds.SIGNED_OUT_FILE, {}).get("why"), why)

    def test_heal_only_on_a_401_not_on_a_server_error(self):
        self.sign_in("h", "file")
        self.with_fleet_key()
        self.joining()
        self.refuse[T0] = (500, {"error": "server_error"})
        self.assertIsNone(ds.login_token(force=True))
        self.assertEqual(self.join_bodies, [])
        self.assertEqual(ds.refresh_token(), T0)  # nothing was forgotten

    def test_the_heal_carries_the_previous_refresh_token(self):
        self.heal_run("copied")
        self.assertEqual(len(self.join_bodies), 1)
        self.assertEqual(self.join_bodies[0].get("previous_refresh_token"), T0,
                         "the join must name the cut grant so the server revives it, not a new one (a twin)")
        self.assertEqual(self.join_bodies[0].get("fleet_key"), FLEET_KEY)

    def test_a_refused_heal_is_tried_once_and_leaves_the_box_signed_out(self):
        self.sign_in("h", "file")
        self.with_fleet_key()
        self.joining()
        self.refused("lifetime")

        def refusing(path, body, timeout=None, **kw):
            self.join_bodies.append(dict(body))
            raise ds.ApiError(401, {"error": "invalid_fleet_key"})
        ds._post_json = refusing
        self.assertIsNone(ds.login_token(force=True))
        self.assertEqual(len(self.join_bodies), 1)
        self.assertFalse(ds.login_present())

    # --- the fleet key file
    def test_the_fleet_key_is_read_from_a_mode_600_file_and_never_printed(self):
        self.sign_in("h", "file")
        self.with_fleet_key(0o600)
        self.assertEqual(stat.S_IMODE(os.stat(ds.FLEET_KEY_FILE).st_mode), 0o600)
        self.joining()
        self.refused("copied")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            tok = ds.login_token(force=True)
        self.assertRegex(tok or "", ds.ACCESS_RE)
        self.assertEqual(self.join_bodies[0].get("fleet_key"), FLEET_KEY)  # read from the file, sent in the join only
        self.assertNotIn(FLEET_KEY, out.getvalue() + err.getvalue())
        for d, _subs, files in os.walk(self.root):  # nor kept in any other file or log
            for n in files:
                p = os.path.join(d, n)
                if os.path.realpath(p) == os.path.realpath(os.path.join(self.root, "h", "fleet.key")):
                    continue
                with open(p, "rb") as f:
                    self.assertNotIn(FLEET_KEY.encode(), f.read(), p)

    def test_a_fleet_key_file_others_can_read_is_not_used_by_the_heal(self):
        self.sign_in("h", "file")
        self.with_fleet_key(0o644)
        self.joining()
        self.refused("copied")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(ds.login_token(force=True))
        self.assertEqual(self.join_bodies, [])
        self.assertNotIn(FLEET_KEY, out.getvalue() + err.getvalue())

    def test_no_fleet_key_no_join_and_the_box_stays_signed_out(self):
        self.sign_in("h", "file")
        self.joining()
        self.refused("copied")
        self.assertIsNone(ds.login_token(force=True))
        self.assertEqual(self.join_bodies, [])
        self.assertFalse(ds.login_present())


if __name__ == "__main__":
    unittest.main()
