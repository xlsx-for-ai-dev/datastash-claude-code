#!/usr/bin/env python3
"""Offline tests for XLI-419 (plugin 1.0.24): the fleet key.
- `datastash fleet-key create NAME [--expires 1d]`, typed by the person on a signed-in computer: nothing goes out until
  the checker finds it typed by the person; then one create call with a typed proof signed by this computer's login
  answer key (bound to the name and the expiry); the key is shown to the person once (the Stop hook's line, never the
  model's context). A line not typed by the person sends nothing; a machine that itself joined with a fleet key can't.
- `datastash fleet-key list` and `datastash fleet-key revoke NAME`: the list and the revoke on the login.
- Session start on a machine with no login and a fleet key (DATASTASH_FLEET_KEY or the mode-600 file): it joins by
  itself (its own login saved here), then this folder's agent is set up on that login in the background. A file others
  can read is not used; a refused key is said once and not tried again at every start.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_fleet_key.py"""
import hashlib
import hmac
import io
import json
import os
import stat
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ANSWER, KEY, OWN, WB, Base, ds  # noqa: E402

REFRESH, ACCESS = "dsrt_" + "r" * 40, "dsat_" + "a" * 40
LOGIN_ANSWER, GRANT = "dsak_" + "g" * 43, "99999999-8888-7777-6666-555555555555"
FLEET_KEY = "dsfk_" + "F" * 43
FILES = ("LOGIN_FILE", "LOGIN_REFRESH_FILE", "LOGIN_ACCESS_FILE", "LOGIN_LOCK_FILE", "EMAIL_LOGIN_FILE", "FLEET_LOGIN_FILE",
         "FLEET_KEY_FILE")


class FleetKey(Base):
    def setUp(self):
        super().setUp()
        # XLI-441: added to Base's saved setup (never in place of it), so Base.tearDown still puts back _temp_roots,
        # CONF and STATE for the test files run after this one (test_setup.py's TempAndSystem)
        for k in FILES + ("VERIFY_WAIT", "_keychain_set", "setup_row_kick", "computer_signed_in"):
            self.saved.setdefault(k, getattr(ds, k))
        for k in FILES:
            setattr(ds, k, os.path.join(ds.CONF, os.path.basename(getattr(ds, k))))
        # XLI-697: the made-here marker and the two staging copies, in this test's own throwaway folders
        for k in ("FLEET_MADE_FILE", "FLEET_OUT_FILE", "FLEET_IN_FILE", "FLEET_IMPORTED_FILE", "fleet_key_save"):
            self.saved.setdefault(k, getattr(ds, k, None))
        self.stage = os.path.join(os.path.dirname(ds.CONF), "stage-home")
        ds.FLEET_MADE_FILE = os.path.join(ds.STATE, "fleet-made.json")
        ds.FLEET_IMPORTED_FILE = os.path.join(ds.STATE, "fleet-imported.json")
        ds.FLEET_OUT_FILE = os.path.join(self.stage, ".datastash-outgoing", "fleet.key")
        ds.FLEET_IN_FILE = os.path.join(self.stage, ".datastash-incoming", "fleet.key")
        ds.VERIFY_WAIT = 3
        ds._keychain_set = lambda token: False
        ds.setup_row_kick = lambda agent, here: None
        ds.computer_signed_in = lambda deep=False: None
        # XLI-556 ruling: these tests cover a sign-in made before 1.0.97 (no computer credential), whose per-agent key
        # path stays until XLI-556 part 2; test/test_xli556.py covers the computer credential (it puts this back)
        self.saved.setdefault("computer_cred", ds.computer_cred)
        ds.computer_cred = lambda: False
        self.saved_env = os.environ.pop("DATASTASH_FLEET_KEY", None)
        try:
            with open(ds.CONSENT_PATH, "rb") as f:
                self.saved_consent = f.read()
        except OSError:
            self.saved_consent = None
        self.answers.update({
            ds.FLEET_CREATE_PATH: (200, {"name": "my-fleet", "fleet_key": FLEET_KEY, "expires_at": "2026-11-28T15:00:00Z"}),
            ds.FLEET_JOIN_PATH: (200, {"access_token": ACCESS, "refresh_token": REFRESH, "expires_in": 900,
                                       "answer_key": LOGIN_ANSWER, "grant_id": GRANT, "fleet": "my-fleet"}),
            ds.FLEET_REVOKE_PATH: (200, {"name": "my-fleet", "revoked": True, "signed_out": 2}),
            ds.FLEET_LIST_PATH: (200, {"fleet_keys": [{"name": "my-fleet", "expires_at": "2026-11-28T15:00:00Z",
                                                       "expired": False, "revoked_at": None, "machines": [
                                                           {"device_name": "box-1 / agent", "signed_in": True},
                                                           {"device_name": "box-2 / agent", "signed_in": False}]}]}),
            ds.AGENT_REGISTER_PATH: (200, {"agent_id": OWN, "name": "web-app", "notes_tabs": [{"workbook_id": WB}]}),
            ds.AGENT_KEY_PATH: (200, {"pickup_code": "pickup-code-123456"}),
            ds.PICKUP_PATH: (200, {"agent_id": OWN, "name": "web-app", "key": KEY, "answer_key": ANSWER}),
        })

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ds, k, v)
        os.environ.pop("DATASTASH_FLEET_KEY", None)
        if self.saved_env is not None:
            os.environ["DATASTASH_FLEET_KEY"] = self.saved_env
        try:
            if self.saved_consent is None:
                os.remove(ds.CONSENT_PATH)
            else:
                with open(ds.CONSENT_PATH, "wb") as f:
                    f.write(self.saved_consent)
        except OSError:
            pass
        super().tearDown()

    # --- helpers
    def signed_in_person(self):
        """This computer signed in (the person's own login, emailed code) with this folder's agent keyed."""
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))
        ds.save_agent("web-app", OWN, KEY, WB, self.folder)

    def check(self, pid):
        self.assertTrue(any(a[0][-1] == pid for a in self.spawned), "the prompt hook started no checker")
        self.assertEqual(ds.cmd_status_verify([pid]), 0)

    def stop(self, sid="s1"):
        return self.hook(ds.cmd_status_check, {"session_id": sid, "hook_event_name": "Stop", "cwd": self.folder})

    def paths(self):
        return [c[1] for c in self.calls]

    def mac_ok(self, proof, action, pid, typed):
        lines = [ds.TYPED_SYNC_LABEL, f"grant:{GRANT}", OWN.lower(), action, pid,
                 hashlib.sha256(typed.encode()).hexdigest(), str(proof["typed_at"]), str(proof["iat"])]
        want = hmac.new(LOGIN_ANSWER.encode(), "\n".join(lines).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, proof["mac"])

    # --- the typed lines
    def test_parse_the_typed_lines(self):
        self.assertEqual(ds.fleet_prompt_of("datastash fleet-key create my-fleet"), ("create", "my-fleet", None))
        self.assertEqual(ds.fleet_prompt_of("datastash fleet-key create my-fleet --expires 1d"), ("create", "my-fleet", 86400))
        self.assertEqual(ds.fleet_prompt_of("datastash fleet-key create f2 --expires=12h"), ("create", "f2", 43200))
        self.assertEqual(ds.fleet_prompt_of("datastash fleet-key list"), ("list",))
        self.assertEqual(ds.fleet_prompt_of("datastash fleet-key revoke my-fleet"), ("revoke", "my-fleet"))
        for bad in ("datastash fleet-key create", "datastash fleet-key create My Fleet", "datastash fleet-key create x --expires soon",
                    "datastash fleet-key create x --expires 10s", "datastash fleet-key list all"):
            self.assertEqual(ds.fleet_prompt_of(bad), "usage", bad)
        self.assertIsNone(ds.fleet_prompt_of("please make a fleet key"))

    def no_key_in_files(self, *roots, skip=()):
        """XLI-697: no file under these folders holds the key text, except the saved key files themselves."""
        skip = {os.path.realpath(p) for p in skip}
        for root in roots:
            for d, _subs, files in os.walk(root):
                for n in files:
                    p = os.path.join(d, n)
                    if os.path.realpath(p) in skip:
                        continue
                    try:
                        with open(p, "rb") as f:
                            data = f.read()
                    except OSError:
                        continue
                    self.assertNotIn(FLEET_KEY.encode(), data, p)

    def create(self, name="my-fleet"):
        """The checked create step itself (the typed checker's call), for the file tests."""
        rec = {"data": {"name": name, "agent_id": OWN}, "pid": "p-1", "prompt": f"datastash fleet-key create {name}"}
        return ds.fleet_step(rec, "fleet_create", int(__import__("time").time() * 1000))

    def creates(self):
        return [c for c in self.calls if c[1] == ds.FLEET_CREATE_PATH]

    def mode(self, p):
        return os.lstat(p).st_mode & 0o777

    # XLI-697 1: the typed create saves the key and never shows it
    def test_create_sends_nothing_until_typed_then_saves_the_key_and_never_shows_it(self):
        self.signed_in_person()
        text = "datastash fleet-key create my-fleet --expires 1d"
        err = io.StringIO()
        with redirect_stderr(err):
            v, pid = self.prompt(text)
            ai = v["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Checking.", ai)
            self.assertEqual(self.calls, [])
            out = io.StringIO()
            with redirect_stdout(out):
                self.check(pid)
            create = self.creates()
            self.assertEqual(len(create), 1)
            _m, _p, tok, body = create[0]
            self.assertEqual(tok, ACCESS)
            self.assertEqual((body["name"], body["expires_in_seconds"]), ("my-fleet", 86400))
            self.assertTrue(self.mac_ok(body["typed_proof"], "fleet_key_create:my-fleet:86400", pid, text))
            stop = self.stop()
            again = self.stop()
        self.assertEqual(stop["systemMessage"], "datastash: " + ds.FLEET_SAVED_LINE)  # the one fixed line
        self.assertIsNone(again)  # once
        for x in (v, stop, out.getvalue(), err.getvalue()):
            self.assertNotIn(FLEET_KEY, json.dumps(x))
        # saved, never shown: the two key files only; no log, outcome, state or transcript line carries it
        with open(ds.FLEET_KEY_FILE) as f:
            self.assertEqual(f.read(), FLEET_KEY + "\n")
        with open(ds.FLEET_OUT_FILE) as f:
            self.assertEqual(f.read(), FLEET_KEY + "\n")
        self.no_key_in_files(ds.CONF, os.path.dirname(self.transcript("s1")), skip=(ds.FLEET_KEY_FILE,))
        tmp = __import__("tempfile").gettempdir()
        for n in os.listdir(tmp):
            if n.startswith("datastash-") and os.path.isfile(os.path.join(tmp, n)):
                self.no_key_in_files_one(os.path.join(tmp, n))
        made = ds.read_json(ds.FLEET_MADE_FILE, {})
        self.assertEqual(made, {"k": hashlib.sha256(FLEET_KEY.encode()).hexdigest()[:16], "exp": "2026-11-28T15:00:00Z"})

    def no_key_in_files_one(self, p):
        try:
            with open(p, "rb") as f:
                self.assertNotIn(FLEET_KEY.encode(), f.read(), p)
        except OSError:
            pass

    # XLI-697 2: both files regular, mode 600 whatever the umask, in 700 folders; written atomically (no temp left)
    def test_saved_files_are_mode_600_in_700_folders_under_any_umask(self):
        self.signed_in_person()
        for um in (0o022, 0o077, 0o000):
            for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE, ds.FLEET_MADE_FILE):
                if os.path.lexists(p):
                    os.unlink(p)
            old = os.umask(um)
            try:
                self.assertEqual(self.create(), [ds.FLEET_SAVED_LINE])
            finally:
                os.umask(old)
            for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE):
                st = os.lstat(p)
                self.assertTrue(stat.S_ISREG(st.st_mode), p)
                self.assertEqual(st.st_mode & 0o777, 0o600, (oct(um), p))
                self.assertEqual(st.st_nlink, 1, p)  # the temp name is gone
                self.assertEqual(self.mode(os.path.dirname(p)), 0o700, (oct(um), p))
                with open(p) as f:
                    self.assertEqual(f.read(), FLEET_KEY + "\n")
                self.assertEqual([n for n in os.listdir(os.path.dirname(p)) if n.endswith(".tmp")], [])
        self.assertEqual(ds.fleet_key_held(), (FLEET_KEY, None))  # the unchanged reader reads it

    # XLI-697 3: the made-here marker is there before either key file; a failed marker write saves nothing
    def test_marker_comes_first_and_a_failed_marker_saves_no_key(self):
        self.signed_in_person()
        seen = []

        def save_fails(path, key):
            seen.append((path, os.path.exists(ds.FLEET_MADE_FILE), os.path.lexists(ds.FLEET_KEY_FILE)))
            return False
        ds.fleet_key_save = save_fails
        self.assertEqual(self.create(), [ds.FLEET_SAVE_FAILED_LINE.format(name="my-fleet")])
        self.assertEqual(seen, [(ds.FLEET_KEY_FILE, True, False)])  # marker present, no key file yet
        self.assertTrue(os.path.exists(ds.FLEET_MADE_FILE))
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE) or os.path.lexists(ds.FLEET_OUT_FILE))
        ds.fleet_key_save = self.saved["fleet_key_save"]
        os.unlink(ds.FLEET_MADE_FILE)
        real = ds.write_private

        def marker_fails(path, text):
            if path == ds.FLEET_MADE_FILE:
                raise OSError("disk full")
            return real(path, text)
        ds.write_private = marker_fails
        try:
            self.assertEqual(self.create(), [ds.FLEET_SAVE_FAILED_LINE.format(name="my-fleet")])
        finally:
            ds.write_private = real
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE) or os.path.lexists(ds.FLEET_OUT_FILE))

    # XLI-697 4: a key already here (either file, the env, a symlink or dangling symlink): refused, nothing sent
    def test_a_key_already_here_is_never_overwritten_and_nothing_is_sent(self):
        self.signed_in_person()
        other = "dsfk_" + "o" * 43
        target = os.path.join(self.stage, "elsewhere")
        os.makedirs(self.stage, exist_ok=True)
        cases = ("conf", "out", "env", "conf-link", "out-dangling")
        for case in cases:
            for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE, target):
                if os.path.lexists(p):
                    os.unlink(p)
            os.environ.pop("DATASTASH_FLEET_KEY", None)
            ds.ensure_dirs()
            os.makedirs(os.path.dirname(ds.FLEET_OUT_FILE), mode=0o700, exist_ok=True)
            if case == "env":
                os.environ["DATASTASH_FLEET_KEY"] = other
            elif case in ("conf", "out"):
                p = ds.FLEET_KEY_FILE if case == "conf" else ds.FLEET_OUT_FILE
                with open(p, "w") as f:
                    f.write(other + "\n")
                os.chmod(p, 0o600)
            elif case == "conf-link":
                with open(target, "w") as f:
                    f.write("x")
                os.symlink(target, ds.FLEET_KEY_FILE)
            else:
                os.symlink(target, ds.FLEET_OUT_FILE)  # dangling
            before = {p: open(p).read() for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE, target) if os.path.exists(p)}
            self.calls.clear()
            self.assertEqual(self.create(), [ds.FLEET_FILE_THERE_LINE], case)
            self.assertEqual(self.creates(), [], case)
            self.assertEqual({p: open(p).read() for p in before}, before, case)
            self.assertFalse(os.path.exists(target) and open(target).read() != "x", case)
        os.environ.pop("DATASTASH_FLEET_KEY", None)

    # XLI-697 5: the outgoing copy can't be saved: no key anywhere, no partial or temp file
    def test_a_save_that_fails_leaves_no_key_anywhere(self):
        self.signed_in_person()
        os.makedirs(self.stage, mode=0o700)
        os.chmod(self.stage, 0o500)  # the outgoing folder can't be made
        try:
            self.assertEqual(self.create(), [ds.FLEET_SAVE_FAILED_LINE.format(name="my-fleet")])
        finally:
            os.chmod(self.stage, 0o700)
        self.assertFalse(os.path.lexists(ds.FLEET_KEY_FILE) or os.path.lexists(ds.FLEET_OUT_FILE))
        self.assertEqual(os.listdir(self.stage), [])
        self.assertEqual([n for n in os.listdir(ds.CONF) if "fleet.key" in n], [])  # no partial or temp file
        self.no_key_in_files(ds.CONF, self.stage)
        self.assertNotIn(FLEET_KEY, ds.FLEET_SAVE_FAILED_LINE.format(name="my-fleet"))

    # XLI-697 7: the computer that made the key holds; hold-off lifts it, printing no key
    def test_the_making_computer_holds_until_hold_off(self):
        ds.ensure_dirs()
        self.assertTrue(ds.fleet_key_save(ds.FLEET_KEY_FILE, FLEET_KEY))
        ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": hashlib.sha256(FLEET_KEY.encode()).hexdigest()[:16],
                                                         "exp": None}))
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.calls, [])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_fleet_key(["hold-off"]), 0)
        self.assertEqual(out.getvalue().strip(), ds.FLEET_HOLD_OFF_LINE)
        self.assertFalse(os.path.exists(ds.FLEET_MADE_FILE))
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        self.no_key_in_files(ds.CONF, skip=(ds.FLEET_KEY_FILE,))

    def test_a_marker_for_another_key_does_not_hold(self):
        ds.ensure_dirs()
        self.assertTrue(ds.fleet_key_save(ds.FLEET_KEY_FILE, FLEET_KEY))
        ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": "0" * 16, "exp": None}))
        self.assertEqual(ds.fleet_join(), ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))

    # XLI-697 8: forget removes the key, both staged copies and the marker; prints no key
    def test_forget_removes_all_four_files(self):
        for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE, ds.FLEET_IN_FILE):
            self.assertTrue(ds.fleet_key_save(p, FLEET_KEY))
        ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": "x", "exp": None}))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_fleet_key(["forget"]), 0)
        self.assertEqual(out.getvalue().strip(), ds.FLEET_FORGET_LINE)
        for p in (ds.FLEET_KEY_FILE, ds.FLEET_OUT_FILE, ds.FLEET_IN_FILE, ds.FLEET_MADE_FILE):
            self.assertFalse(os.path.lexists(p), p)
        for args in (["create", "x"], ["list"], ["revoke", "x"], ["hold-off", "x"], []):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ds.cmd_fleet_key(args), 2, args)
        self.assertEqual(self.calls, [])

    # XLI-697 9: the plan's exact carry lines pass the guard; the config folder's copy and file tools on staging don't
    def test_guard_allows_the_carry_lines_and_refuses_the_rest(self):
        ds.FLEET_OUT_FILE = os.path.join(os.environ["HOME"], ".datastash-outgoing", "fleet.key")
        ds.FLEET_IN_FILE = os.path.join(os.environ["HOME"], ".datastash-incoming", "fleet.key")

        def call(tool, args):
            return ds.key_path_deny({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": args,
                                     "cwd": self.folder})
        ok = ("ssh u@box 'test ! -e .datastash-incoming/fleet.key && mkdir -p -m 700 .datastash-incoming'",
              "scp -p ~/.datastash-outgoing/fleet.key u@box:.datastash-incoming/fleet.key",
              "ssh u@box 'chmod 600 .datastash-incoming/fleet.key; stat -c \"%a %U\" .datastash-incoming/fleet.key'",
              "ssh u@box 'test ! -e .datastash-incoming/fleet.key'",
              "datastash fleet-key hold-off", "datastash fleet-key forget")
        for c in ok:
            self.assertIsNone(call("Bash", {"command": c}), c)
        self.assertIsNotNone(call("Bash", {"command": "scp -p " + os.path.join(ds.CONF, "fleet.key") + " u@box:x"}))
        for tool, args in (("Read", {"file_path": ds.FLEET_OUT_FILE}), ("Read", {"file_path": "~/.datastash-incoming/fleet.key"}),
                           ("Write", {"file_path": ds.FLEET_IN_FILE, "content": "x"}),
                           ("Edit", {"file_path": ds.FLEET_OUT_FILE, "old_string": "a", "new_string": "b"}),
                           ("Grep", {"pattern": "dsfk", "path": os.path.dirname(ds.FLEET_OUT_FILE)}),
                           ("Glob", {"pattern": ".datastash-*/*", "path": os.environ["HOME"]})):
            got = call(tool, args)
            self.assertIsNotNone(got, (tool, args))
            self.assertEqual(got["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(call("Read", {"file_path": os.path.join(self.folder, "notes.md")}))

    def test_create_not_typed_by_the_person_sends_nothing(self):
        self.signed_in_person()
        _v, pid = self.prompt("datastash fleet-key create my-fleet", source="sdk")
        self.check(pid)
        self.assertNotIn(ds.FLEET_CREATE_PATH, self.paths())

    def test_create_on_a_computer_not_signed_in_or_on_a_fleet_machine_is_refused(self):
        v, _pid = self.prompt("datastash fleet-key create my-fleet")
        self.assertEqual(v.get("decision"), "block")
        self.assertIn("not signed in", v["reason"])
        self.signed_in_person()
        ds.write_private(ds.FLEET_LOGIN_FILE, json.dumps({"fleet": "other", "at": 1}))
        v, _pid = self.prompt("datastash fleet-key create my-fleet", sid="s2")
        self.assertEqual(v.get("decision"), "block")
        self.assertEqual(self.calls, [])

    def test_list_and_revoke(self):
        self.signed_in_person()
        _v, pid = self.prompt("datastash fleet-key list")
        self.check(pid)
        msg = self.stop()["systemMessage"]
        self.assertIn("my-fleet", msg)
        self.assertIn("1 of 2 machines signed in", msg)
        _v, pid = self.prompt("datastash fleet-key revoke my-fleet")
        self.check(pid)
        rev = [c for c in self.calls if c[1] == ds.FLEET_REVOKE_PATH][0]
        self.assertEqual(rev[3], {"name": "my-fleet"})
        self.assertIn("2 machines signed out", self.stop()["systemMessage"])

    def test_the_terminal_command_does_nothing(self):
        self.assertEqual(ds.cmd_fleet_key(["create", "x"]), 2)
        self.assertEqual(self.calls, [])

    # --- the machine's join at session start
    def test_a_machine_with_the_key_file_joins_by_itself_and_sets_this_folder_up(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, (FLEET_KEY + "\n").encode())
        os.close(fd)
        line = ds.fleet_join()
        self.assertEqual(line, ds.FLEET_JOINED_LINE.format(fleet="my-fleet"))
        join = [c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH][0]
        self.assertEqual(join[3]["fleet_key"], FLEET_KEY)
        self.assertIsNone(join[2])  # no other credential
        self.assertTrue(ds.login_present() and ds.email_login())
        self.assertEqual(ds.fleet_login(), "my-fleet")
        self.assertEqual(ds.read_answer_key(), (LOGIN_ANSWER, GRANT))
        self.assertIsNone(ds.fleet_join())  # signed in: never joins again
        self.assertEqual(len([c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]), 1)
        # This folder's agent: set up on the login in the background, as /datastash:install does.
        ds.fleet_setup_kick({"session_id": "s1", "cwd": self.folder, "hook_event_name": "SessionStart"})
        bg = [a for a, _cwd in self.spawned if "fleet-setup" in a]
        self.assertEqual(len(bg), 1)
        run = bg[0][bg[0].index("--run") + 1]  # XLI-493 review M1: the session start's one-time run mark, never a name
        self.assertEqual(ds.cmd_fleet_setup(["--run", run]), 0)
        self.assertEqual([p for p in self.paths() if p != ds.FLEET_JOIN_PATH][:3],
                         [ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH, ds.PICKUP_PATH])
        self.assertEqual(ds.read_key("web-app"), KEY)
        # The listener never wakes the model to set it up on a fleet login.
        self.assertIsNone(ds.auto_setup_wake({"session_id": "s9", "cwd": self.folder}, self.folder, None))

    def test_the_env_key_joins_and_a_refused_key_is_said_once(self):
        os.environ["DATASTASH_FLEET_KEY"] = FLEET_KEY
        self.answers[ds.FLEET_JOIN_PATH] = (401, {"error": "fleet_key_refused"})
        self.assertEqual(ds.fleet_join(), ds.FLEET_REFUSED_LINE)
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(len([c for c in self.calls if c[1] == ds.FLEET_JOIN_PATH]), 1)
        self.assertFalse(ds.login_present())

    def test_a_key_file_others_can_read_is_not_used(self):
        ds.ensure_dirs()
        fd = os.open(ds.FLEET_KEY_FILE, os.O_WRONLY | os.O_CREAT, 0o644)
        os.write(fd, FLEET_KEY.encode())
        os.close(fd)
        os.chmod(ds.FLEET_KEY_FILE, 0o644)
        self.assertEqual(ds.fleet_join(), ds.FLEET_FILE_OPEN_LINE)
        self.assertEqual(self.calls, [])

    def test_no_key_no_join(self):
        self.assertIsNone(ds.fleet_join())
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
