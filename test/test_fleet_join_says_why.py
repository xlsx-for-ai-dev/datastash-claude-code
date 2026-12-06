#!/usr/bin/env python3
"""Offline tests for XLI-715 (install 7b): the fleet join says why it did not join, and runs out of the hook clock.
- Every exit of the join (before and after the request) writes exactly one `fleet:` line in the enroll log (counts
  only: no key, token, hash, path or agent name). A machine with no fleet key and no incoming key writes none.
- On a login still on an old sign-in with a fleet key (the owner's Mac's shape), the session start only checks a cheap
  gate (file reads, no subprocess) and starts a detached `datastash fleet-join --run <id>` helper with a one-time run
  mark of its own kind; the helper takes a lock, joins with its own budget and writes the line. A start that started
  the helper skips the setup and key-heal kicks. The person's line is shown once at the next session start.
- An agent whose key datastash refused here (state key_refused) is never sent to adopt.
- The Mac's state: g, spm-2 and test3 are adopted; helploom is sent and skipped as retired; dds-test, owner-handle and
  tpm-2 are in no request.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_fleet_join_says_why.py"""
import hashlib
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_fleet_key as tfk  # noqa: E402
import test_xli663 as t663  # noqa: E402
from test_install import WB, ds  # noqa: E402

SID = t663.SID
AGENTS = {  # name: (agent id, key)
    "g": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e01", "ldgr_ag_" + "a" * 40),
    "spm-2": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e02", "ldgr_ag_" + "b" * 40),
    "test3": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e03", "ldgr_ag_" + "c" * 40),
    "dds-test": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e04", "ldgr_ag_" + "d" * 40),
    "owner-handle": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e05", "ldgr_ag_" + "e" * 40),
    "helploom": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e06", "ldgr_ag_" + "f" * 40),
    "tpm-2": ("1a1a1a1a-1b1b-4c2c-8d3d-4e4e4e4e4e07", "ldgr_ag_" + "h" * 40),
}
LIVE = ("g", "spm-2", "test3")
REFUSED = ("dds-test", "owner-handle")
SECRETS = (tfk.FLEET_KEY, tfk.REFRESH, tfk.ACCESS, tfk.LOGIN_ANSWER, hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16])


@t663.own_tests_only
class FleetJoinSaysWhy(t663.FleetOverOldSignIn):
    def setUp(self):
        super().setUp()
        for k in ("_keychain_state", "HOOK_START_SECONDS", "off_here", "recent_folders"):
            self.saved.setdefault(k, getattr(ds, k))
        ds._keychain_state = lambda: "present"  # the Mac's sign-in is in the keychain; `security` is never run here
        self.root = os.path.dirname(self.folder)

    put_staged = t663.IncomingFleetKey.put_staged

    # --- the fixture: the owner's Mac's state
    def mac(self, hold=False, keychain=True):
        self.old_signin()
        if keychain:
            rec = ds.read_json(ds.LOGIN_FILE, {})
            rec["store"] = "keychain"
            ds.write_private(ds.LOGIN_FILE, json.dumps(rec))
        for name, (aid, key) in AGENTS.items():
            folder = os.path.join(self.root, name)
            os.makedirs(folder, exist_ok=True)
            ds.save_agent(name, aid, key, WB, folder)
            if name == "owner-handle":  # no folder at all
                c = ds.read_json(ds.conf_path(name), {})
                c["projects"] = []
                ds.write_private(ds.conf_path(name), json.dumps(c))
            if name in REFUSED:
                self.refuse(name)
        os.rename(os.path.join(self.root, "tpm-2"), os.path.join(self.root, "gone-tpm-2"))  # moved away
        self.hold_key()
        if hold:
            ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]}))
        self.assertTrue(ds.login_present())
        self.assertFalse(ds.computer_cred())
        self.answers[ds.FLEET_JOIN_PATH] = (200, dict(self.answers[ds.FLEET_JOIN_PATH][1], adopted=[
            {"agent_id": AGENTS[n][0], "name": n, "folder": self.fk(n)} for n in LIVE],
            skipped=[{"folder": self.fk("helploom"), "why": "retired"}]))

    def refuse(self, name):
        agent = ds.read_json(ds.conf_path(name), {})
        agent["slug"] = name
        st = ds.load_state(agent)
        st["key_refused"] = int(time.time())
        ds.write_private(ds.state_path(name), json.dumps(st))

    def fk(self, name):
        return ds.folder_key(os.path.join(self.root, name))

    # --- helpers
    def start(self, cwd=None, sid=SID):
        return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "source": "startup",
                                        "cwd": cwd or os.path.join(self.root, "test3")})

    def runs(self, kind="fleet-join"):
        return [a[a.index("--run") + 1] for a, _cwd in self.spawned if kind in a]

    def helper(self, run=None):
        run = run or self.runs()[-1]
        return ds.cmd_fleet_join(["--run", run])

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
        for s in SECRETS + tuple(k for _a, k in AGENTS.values()):
            self.assertNotIn(s, text)
        for name in (n for n in AGENTS if len(n) > 2):  # "g" is a letter of many words
            for x in self.log_lines():
                self.assertNotIn(name, x.replace("fleet: joined my-fleet", ""))
        self.assertNotIn(self.root, text)

    def sent_folders(self):
        return [sorted(e["folder"] for e in b.get("adopt", [])) for b in self.joins()]

    # --- red first (fail on 1.0.123, pass after)
    def test_the_macs_state_joins_from_the_background_helper(self):
        """fleet join says why: the Mac's state joins from the background helper"""
        self.mac()
        self.start()
        self.assertEqual(self.joins(), [])  # nothing sent from the hook itself
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual([a for a, _c in self.spawned if "fleet-setup" in a or "key-heal" in a], [])  # note B
        self.assertEqual(self.helper(), 0)
        self.assertEqual(self.sent_folders(), [sorted(self.fk(n) for n in LIVE + ("helploom",))])
        self.assertIn("fleet: joined my-fleet", self.log_lines())
        self.assertTrue(ds.computer_cred())
        adopted = ds.read_json(os.path.join(ds.STATE, "adopted.json"), {})
        for n in LIVE:
            self.assertEqual(adopted.get(n), AGENTS[n][0])
        self.assertTrue(adopted.get("helploom") == "retired" or not os.path.exists(ds.conf_path("helploom")))
        for n in REFUSED + ("tpm-2",):
            self.assertNotIn(n, adopted)
        body = json.dumps(self.joins())  # the adopt request: none of the three is in it
        for n in REFUSED + ("tpm-2",):
            self.assertNotIn(AGENTS[n][1], body)
        self.clean_log()

    def test_a_key_refused_here_is_never_sent_to_adopt(self):
        self.mac()
        slugs = [e["slug"] for e in ds.adopt_entries()]
        self.assertEqual(sorted(slugs), sorted(LIVE + ("helploom",)))
        ds.fleet_join()
        body = json.dumps(self.calls, default=str)
        keyfiles = {os.path.realpath(ds.key_path(n)) for n in REFUSED}
        for n in REFUSED:
            self.assertNotIn(AGENTS[n][1], body)
            for d, _subs, files in os.walk(ds.CONF):
                for f in files:
                    p = os.path.join(d, f)
                    if os.path.realpath(p) not in keyfiles:
                        with open(p, "rb") as fh:
                            self.assertNotIn(AGENTS[n][1].encode(), fh.read(), p)

    def test_the_mac_folder_path(self):
        """adopt_entries on darwin (XLI-714's folder case) sends the Mac fixture's folders"""
        self.mac()
        ds._FOLDER_KEYS.clear()
        with mock.patch.object(sys, "platform", "darwin"):
            got = {e["slug"]: e["folder"] for e in ds.adopt_entries()}
        self.assertEqual(got, {n: os.path.realpath(os.path.join(self.root, n)) for n in LIVE + ("helploom",)})

    def test_a_slow_step_still_joins(self):
        """the 30-day transcript scan sleeping past the hook clock: the helper still joins"""
        self.mac()
        ds.HOOK_START_SECONDS = 0.2

        def slow(now=None, days=None):
            time.sleep(1.0)
            return []
        ds.recent_folders = slow
        self.start()
        self.assertEqual(self.helper(), 0)
        self.assertEqual(len(self.joins()), 1)
        self.assertIn("fleet: joined my-fleet", self.log_lines())

    def test_two_helpers_at_once_send_one_join(self):
        self.mac()
        self.start()
        self.start(sid=SID[:-1] + "d")
        first, second = self.runs()
        posting, done = threading.Event(), threading.Event()
        real = ds.http

        def slow_http(method, path, **kw):
            if path == ds.FLEET_JOIN_PATH:
                posting.set()
                done.wait(5)
            return real(method, path, **kw)
        ds.http = slow_http
        t = threading.Thread(target=self.helper, args=(first,))
        t.start()
        self.assertTrue(posting.wait(5))
        before = len(self.log_lines())
        self.assertEqual(self.helper(second), 0)
        self.assertEqual(self.new_lines(before), ["fleet: not joined (another join running)"])
        done.set()
        t.join(10)
        self.assertEqual(len(self.joins()), 1)

    # --- every exit of the join writes one fleet line (before and after the request)
    def one_line(self, want, fn=None):
        before = len(self.log_lines())
        (fn or ds.fleet_join)()
        got = self.new_lines(before)
        self.assertEqual(got, [want])
        self.clean_log()

    def test_exit_computer_sign_in(self):
        self.mac()
        rec = ds.read_json(ds.LOGIN_FILE, {})
        rec["computer"] = True
        ds.write_private(ds.LOGIN_FILE, json.dumps(rec))
        self.one_line("fleet: not joined (computer sign-in already)", fn=lambda: ds.fleet_join(helper=True))

    # --- code review findings 1 and 2
    def kicks(self):
        return [a for a, _c in self.spawned if "fleet-setup" in a or "key-heal" in a]

    def test_a_parked_join_starts_no_helper_and_keeps_the_kicks(self):
        """made here, refused before, a key file not usable: no helper, and setup + key heal run as before"""
        kh = hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]
        for case in ("made here", "refused before", "not usable"):
            with self.subTest(case=case):
                if not ds.login_present():
                    self.mac()
                for p in (ds.FLEET_MADE_FILE, os.path.join(ds.STATE, "fleet-refused.json")):
                    ds._drop(p)
                os.chmod(ds.FLEET_KEY_FILE, 0o600)
                if case == "made here":
                    ds.write_private(ds.FLEET_MADE_FILE, json.dumps({"k": kh}))
                elif case == "refused before":
                    ds.write_private(os.path.join(ds.STATE, "fleet-refused.json"), json.dumps({"k": kh}))
                else:
                    os.chmod(ds.FLEET_KEY_FILE, 0o644)
                self.spawned.clear()
                for p in os.listdir(ds.STATE):
                    if p.startswith("auto-") or "heal" in p:
                        ds._drop(os.path.join(ds.STATE, p))
                self.start(cwd=self.folder)  # a folder with no agent yet
                self.assertEqual(self.runs(), [])
                self.assertTrue(self.kicks(), case)
                self.assertEqual(self.joins(), [])

    def test_an_empty_adopt_list_lets_later_starts_run_the_kicks(self):
        self.old_signin()
        self.hold_key()
        self.start(cwd=self.folder)
        self.assertEqual(len(self.runs()), 1)
        self.assertEqual(self.kicks(), [])
        self.assertEqual(self.helper(), 0)
        self.assertIn("adopt list empty", self.log_lines()[-1])
        self.spawned.clear()
        self.start(cwd=self.folder, sid=SID[:-1] + "e")
        self.assertTrue(self.kicks())

    def test_a_joined_machine_start_writes_no_fleet_line(self):
        self.mac()
        self.start()
        self.assertEqual(self.helper(), 0)
        self.assertTrue(ds.computer_cred())
        before = len(self.log_lines())
        self.start()
        self.start(cwd=self.folder)
        self.assertEqual(self.new_lines(before), [])

    def test_exit_no_usable_key(self):
        self.mac()
        os.rename(ds.FLEET_KEY_FILE, ds.FLEET_KEY_FILE + ".x")
        os.environ["DATASTASH_FLEET_KEY"] = "not-a-key"
        self.one_line("fleet: not joined (no fleet key here)")

    def test_exit_made_here(self):
        self.mac(hold=True)
        self.one_line("fleet: key made on this computer; waits")
        self.assertEqual(self.joins(), [])

    def test_exit_refused_before(self):
        self.mac()
        ds.write_private(os.path.join(ds.STATE, "fleet-refused.json"),
                         json.dumps({"k": hashlib.sha256(tfk.FLEET_KEY.encode()).hexdigest()[:16]}))
        self.one_line("fleet: not joined (refused before)")

    def test_exit_adopt_list_empty_with_each_cause(self):
        self.old_signin()
        self.hold_key()
        mk = lambda n: os.makedirs(os.path.join(self.root, n), exist_ok=True) or os.path.join(self.root, n)  # noqa: E731
        ds.save_agent("a-nofolder", AGENTS["g"][0], AGENTS["g"][1], WB, mk("a-nofolder"))
        c = ds.read_json(ds.conf_path("a-nofolder"), {})
        c["projects"] = []
        ds.write_private(ds.conf_path("a-nofolder"), json.dumps(c))
        ds.save_agent("b-missing", AGENTS["spm-2"][0], AGENTS["spm-2"][1], WB, mk("b-missing"))
        os.rename(os.path.join(self.root, "b-missing"), os.path.join(self.root, "gone-b"))
        ds.save_agent("c-home", AGENTS["test3"][0], AGENTS["test3"][1], WB, mk("c-home"))
        c = ds.read_json(ds.conf_path("c-home"), {})
        c["projects"] = [ds.CONF]  # inside the datastash folder: never linkable
        ds.write_private(ds.conf_path("c-home"), json.dumps(c))
        ds.save_agent("d-nokey", AGENTS["helploom"][0], AGENTS["helploom"][1], WB, mk("d-nokey"))
        os.rename(ds.key_path("d-nokey"), os.path.join(self.root, "moved-key"))
        ds.save_agent("e-refused", AGENTS["dds-test"][0], AGENTS["dds-test"][1], WB, mk("e-refused"))
        self.refuse("e-refused")
        self.one_line("fleet: not joined (adopt list empty: 1 no folder, 1 folder missing, 1 not linkable, "
                      "1 no key file, 1 key refused here)")

    def test_exit_exception_in_the_join(self):
        self.mac()

        def boom():
            raise RuntimeError("x")
        self.saved.setdefault("adopt_entries", ds.adopt_entries)
        ds.adopt_entries = boom
        self.one_line("fleet: not joined (error RuntimeError)")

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
        for exc, name in ((urllib.error.URLError("down"), "URLError"), (ValueError("bad json"), "ValueError"),
                          (http.client.HTTPException("x"), "HTTPException"), (OSError("x"), "OSError"),
                          (TimeoutError("x"), "TimeoutError")):
            with self.subTest(name=name):
                if not ds.login_present():
                    self.mac()
                self.raising(exc)
                self.one_line(f"fleet: not joined (no answer: {name})")

    def test_exit_http_status(self):
        self.mac()
        for status in (500, 429, 503):
            with self.subTest(status=status):
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "x"})
                self.one_line(f"fleet: not joined (no answer: http {status})")

    def test_exit_refused_not_imported(self):
        for status in (400, 401, 403):
            with self.subTest(status=status):
                self.mac() if not ds.login_present() else None
                ds._drop(os.path.join(ds.STATE, "fleet-refused.json"))
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "fleet_key_refused"})
                before = len(self.log_lines())
                self.assertEqual(ds.fleet_join(), ds.FLEET_REFUSED_LINE)
                self.assertEqual(self.new_lines(before), [f"fleet: not joined (refused {status})"])
                self.clean_log()

    def test_exit_refused_imported_keeps_its_own_line(self):
        for status in (400, 401, 403):
            with self.subTest(status=status):
                self.mac() if not ds.login_present() else None
                ds._drop(ds.FLEET_KEY_FILE)
                self.put_staged()
                self.answers[ds.FLEET_JOIN_PATH] = (status, {"error": "fleet_key_refused"})
                before = len(self.log_lines())
                self.assertIsNone(ds.fleet_join())
                got = self.new_lines(before)
                self.assertEqual(got[-1], "fleet: imported key refused; removed")
                self.assertEqual([x for x in got if "not joined" in x], [])
                self.clean_log()

    def test_exit_bad_answer(self):
        self.mac()
        self.answers[ds.FLEET_JOIN_PATH] = (200, {"access_token": "nope"})
        self.one_line("fleet: not joined (bad answer)")

    def test_exit_helper_could_not_start(self):
        self.mac()

        def no_spawn(argv, cwd):
            raise OSError("no")
        ds.spawn_detached = no_spawn
        before = len(self.log_lines())
        self.start()
        self.assertEqual(self.new_lines(before), ["fleet: not joined (helper could not start)"])
        self.assertEqual(self.joins(), [])
        self.assertEqual([n for n in os.listdir(ds.STATE) if n.startswith("setup-run-")], [])

    def test_exit_another_join_running_and_folder_off(self):
        self.mac()
        self.start()
        lock = os.open(os.path.join(ds.STATE, "fleet-join.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.one_line("fleet: not joined (another join running)", fn=lambda: self.helper())
        finally:
            os.close(lock)
        self.assertEqual(self.joins(), [])
        ds.off_here = lambda inp: True
        before = len(self.log_lines())
        self.start()
        self.assertEqual(self.new_lines(before), ["fleet: not joined (folder off)"])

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
        self.mac(hold=True)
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

    def test_the_helper_by_hand_or_with_another_kind_is_refused(self):
        self.mac()
        from contextlib import redirect_stderr
        import io
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_fleet_join([]), 2)
            self.assertEqual(ds.cmd_fleet_join(["--run", "0" * 32]), 2)
            for kind in (None, "heal"):  # a fleet-setup mark (no kind) and a key-heal mark
                run = os.urandom(16).hex()
                rec = {"name": "x", "folder": self.folder, "at": time.time()}
                if kind:
                    rec["kind"] = kind
                ds.write_private(ds._setup_run_path(run), json.dumps(rec))
                self.assertEqual(ds.cmd_fleet_join(["--run", run]), 2)
            self.start()
            run = self.runs()[-1]
            self.assertEqual(ds.cmd_fleet_setup(["--run", run]), 2)  # a fleet-join mark is refused by the others
            self.start()
            self.assertEqual(ds.cmd_key_heal(["--run", self.runs()[-1]]), 2)
        self.assertEqual(self.joins(), [])

    def test_the_cheap_gate_runs_no_subprocess(self):
        self.mac()

        def no(*a, **k):
            raise AssertionError("subprocess in the gate")
        with mock.patch("subprocess.run", no), mock.patch("subprocess.Popen", no), \
                mock.patch("subprocess.check_output", no):
            ds._keychain_state = no
            self.assertTrue(ds.fleet_join_gate())
        ds._keychain_state = lambda: "present"

    def test_a_refused_key_in_the_helper_is_shown_once_at_the_next_start(self):
        self.mac()
        self.answers[ds.FLEET_JOIN_PATH] = (401, {"error": "fleet_key_refused"})
        self.start()
        self.assertEqual(self.helper(), 0)
        v = self.start()
        self.assertIn(ds.FLEET_REFUSED_LINE, v.get("systemMessage", ""))
        v = self.start()
        self.assertNotIn(ds.FLEET_REFUSED_LINE, (v or {}).get("systemMessage", ""))

    def test_after_the_helpers_join_the_same_session_works(self):
        self.mac()
        self.start()
        self.assertEqual(self.helper(), 0)
        self.assertTrue(ds.computer_cred())
        rec = ds.read_json(ds._proc_map_path([4242, "start-A"]), {})
        inp = {"session_id": SID, "hook_event_name": "SessionStart", "cwd": os.path.join(self.root, "test3")}
        self.assertEqual((rec.get("sid"), rec.get("folder")), (SID, os.path.realpath(ds.project_of(inp))))
        v = self.start()
        self.assertIn(ds.FLEET_JOINED_LINE.format(fleet="my-fleet"), v.get("systemMessage", ""))
        for n in LIVE:
            agent = ds.read_json(ds.conf_path(n), None)
            if agent:
                agent["slug"] = n
                self.assertFalse(ds.load_state(agent).get("key_refused"), n)


if __name__ == "__main__":
    unittest.main()
