#!/usr/bin/env python3
"""Offline tests for XLI-723 part A: the adopted agents' old key files are cleaned up in a detached background helper
("old-keys"), not inside the session-start hook's clock.
Before (Mac, 12-06): the cleanup was the last step of the session start's sign-in thread; the hook waits about 4.5 s and
ends, killing it; on the computer sign-in it looks up every adopted folder before moving anything, so with 3 folders it
never finished and wrote no line.
Now:
- the session start on the computer sign-in (no done mark) starts the helper early (only its run id on argv, a one-time
  run mark of its own kind, mode 600) and moves nothing itself; a slow sign-in step cannot stop the spawn;
- the helper takes its own mark (none, or another kind: refused, nothing done), its own lock, runs the cleanup with its
  own budget and writes exactly one "old key files" line per exit; once nothing adopted is left it writes a done mark,
  so later starts start no helper; a new adopt drops the done mark.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_old_keys_background.py"""
import io
import json
import os
import re
import stat
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, REFRESH  # noqa: E402
from test_install import WB  # noqa: E402
import test_xli493  # noqa: E402  (the module, so its own tests are not collected here)
from test_xli493 import ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

PROOF = "p" * 43
IDS = {"agent-g": "0a0a0a0a-1b1b-4c2c-8d3d-4e4e4e4e4e4e", "spm-2": "0d0d0d0d-4e4e-4f5f-b060-717171717171",
       "test3": "0c0c0c0c-3d3d-4e4e-af5f-606060606060"}
LATE = ("late-4", "0b0b0b0b-2c2c-4d3d-9e4e-5f5f5f5f5f5f")
LINE_RE = re.compile(r"old key files( removed \(\d+\)| kept \(.*\)|: .*)$")


def own_tests_only(cls):
    """Only the class's own tests run here (the base classes' tests are their files')."""
    for base in cls.__mro__[1:]:
        for n in vars(base):
            if n.startswith("test_") and n not in vars(cls):
                setattr(cls, n, None)
    return cls


@own_tests_only
class OldKeys(test_xli493.NewFolderKey):
    """The Mac after the adopt: the computer sign-in, 3 adopted old agents (records, revoked key files, each in its own
    folder), adopted.json naming them. The session runs in another folder."""

    delay = 0.0

    def setUp(self):
        super().setUp()
        for k in ("_folder_agent_lookup", "OLD_KEYS_TRASH", "session_sign_in", "remove_adopted_keys"):
            self.saved.setdefault(k, getattr(ds, k))
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)
        ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": 1}))
        self.assertTrue(ds.computer_cred())
        ds._FOLDER_KEYS.clear()
        self.root = os.path.dirname(self.folder)
        self.trash = os.path.join(self.root, "home-trash")
        os.makedirs(self.trash)
        ds.OLD_KEYS_TRASH = self.trash
        self.folders = {}
        for s, aid in IDS.items():
            self.add(s, aid)
        self.adopted(dict(IDS))
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.looked = []
        main = threading.main_thread()

        def lookup(here, me=None):
            self.looked.append(here)
            if threading.current_thread() is not main:  # the hook's own thread: held until the test ends, no answer
                self.gate.wait(30)
                return None, False
            if self.delay:
                time.sleep(self.delay)
            fk = ds.folder_key(here)
            return next(((IDS.get(s, LATE[1]), True) for s, f in self.folders.items() if ds.folder_key(f) == fk),
                        (None, ds.FOLDER_NOT_FOUND))
        ds._folder_agent_lookup = lookup

    def add(self, s, aid):
        self.folders[s] = os.path.join(self.root, s + "-work")
        os.makedirs(self.folders[s], exist_ok=True)
        ds.save_agent(s, aid, "ldgr_ag_" + s[0] * 40, WB, self.folders[s], proof=PROOF)

    def adopted(self, rec=None):
        path = os.path.join(ds.STATE, "adopted.json")
        if rec is not None:
            ds.write_private(path, json.dumps(rec))
        return ds.read_json(path, {})

    def files_left(self, names=None):
        return sorted(s for s in (names or IDS) if os.path.exists(ds.key_path(s)) or os.path.exists(ds.conf_path(s)))

    def inp(self):
        return {"session_id": "s1", "cwd": self.folder, "hook_event_name": "SessionStart"}

    def start(self):
        """A session start in this folder (the real hook, with its clock). Seconds it took."""
        self.session_in(self.folder)
        inp = self.inp()
        ds.hook_input = lambda: inp
        t0 = time.time()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_check([]), 0)
        return time.time() - t0

    def helpers(self):
        return [a for a, _cwd in self.spawned if "old-keys" in a]

    def run_helper(self, argv=None):
        argv = argv or self.helpers()[-1]
        err = io.StringIO()
        with redirect_stderr(err):
            rc = ds.cmd_old_keys(argv[argv.index("old-keys") + 1:])
        return rc, err.getvalue()

    def kick_and_run(self):
        self.session_in(self.folder)
        n = len(self.helpers())
        self.assertTrue(ds.old_keys_kick(self.inp(), None))
        self.assertEqual(len(self.helpers()), n + 1)
        return self.run_helper()

    def lines(self):
        try:
            with open(ds.log_path("enroll")) as f:
                return [x for x in f.read().splitlines() if LINE_RE.search(x)]
        except OSError:
            return []

    def done(self):
        return os.path.join(ds.STATE, "old-keys-done.json")


@own_tests_only
class FirstStart(OldKeys):
    def check_first_start(self):
        secs = self.start()
        self.assertLess(secs, ds.HOOK_START_SECONDS + 2)
        self.assertEqual(self.files_left(), sorted(IDS), "the hook itself moved a file")
        self.assertEqual(len(self.helpers()), 1, "the session start started no old-keys helper")
        argv = self.helpers()[0]
        self.assertEqual(argv[-3:-1], ["old-keys", "--run"])
        self.assertRegex(argv[-1], r"^[0-9a-f]{32}$")  # only the run id on argv
        mark = ds._old_keys_run_path(argv[-1])
        self.assertEqual(stat.S_IMODE(os.lstat(mark).st_mode), 0o600)
        rc, _err = self.run_helper()
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.lexists(mark))  # the run mark goes before the work
        self.assertEqual(self.files_left(), [])
        self.assertEqual(self.adopted(), {})
        self.assertIn("old key files removed (3)", self.lines()[-1])
        self.assertEqual(stat.S_IMODE(os.lstat(self.done()).st_mode), 0o600)

    def test_old_key_files_are_moved_by_the_background_helper_at_the_first_start(self):
        self.check_first_start()

    def test_a_slow_sign_in_step_still_starts_the_helper(self):
        real = self.saved["session_sign_in"]
        gate = self.gate

        def slow(inp):
            gate.wait(6)  # a 6 s sign-in step: longer than the hook's clock
            return real(inp)
        ds.session_sign_in = slow
        self.start()
        self.assertEqual(self.files_left(), sorted(IDS))
        self.assertEqual(len(self.helpers()), 1, "a slow sign-in stopped the old-keys helper's start")

    def test_no_key_text_in_the_log_or_argv(self):
        self.check_first_start()
        with open(ds.log_path("enroll")) as f:
            logged = f.read()
        self.assertNotIn("ldgr_ag_", logged + json.dumps(self.spawned))


@own_tests_only
class MacSpeed(FirstStart):
    """Each folder lookup takes 2 s (3 folders: 6 s, longer than the hook's clock)."""
    delay = 2.0

    def test_a_mac_speed_start_still_moves_the_old_key_files(self):
        self.check_first_start()


@own_tests_only
class HelperLines(OldKeys):
    def one_new_line(self, before):
        new = self.lines()[len(before):]
        self.assertEqual(len(new), 1, new)
        return new[0]

    def test_removed(self):
        before = self.lines()
        self.assertEqual(self.kick_and_run()[0], 0)
        self.assertIn("old key files removed (3)", self.one_new_line(before))
        self.assertTrue(os.path.exists(self.done()))

    def test_kept_when_a_live_keyed_agent_shares_the_folder(self):
        self.adopted({"agent-g": IDS["agent-g"]})
        ds.save_agent("live-x", "0e0e0e0e-5f5f-4a6a-8b7b-8c8c8c8c8c8c", "ldgr_ag_" + "x" * 40, WB,
                      self.folders["agent-g"], proof=PROOF)
        before = self.lines()
        self.kick_and_run()
        self.assertRegex(self.one_new_line(before), r"old key files kept \(.+\)$")
        self.assertEqual(self.files_left(), sorted(IDS))
        self.assertFalse(os.path.exists(self.done()))

    def test_nothing_to_do(self):
        os.rename(os.path.join(ds.STATE, "adopted.json"), os.path.join(self.root, "adopted-aside.json"))
        before = self.lines()
        self.kick_and_run()
        self.assertIn("old key files: nothing to do", self.one_new_line(before))
        self.assertTrue(os.path.exists(self.done()))

    def test_error(self):
        def boom():
            raise RuntimeError("test")
        ds.remove_adopted_keys = boom
        before = self.lines()
        self.kick_and_run()
        self.assertIn("old key files: error RuntimeError", self.one_new_line(before))
        self.assertFalse(os.path.exists(self.done()))

    def test_busy(self):
        import fcntl
        ds.ensure_dirs()
        fd = os.open(os.path.join(ds.STATE, "old-keys.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = self.lines()
        self.assertEqual(self.kick_and_run()[0], 0)
        self.assertIn("old key files: another cleanup running", self.one_new_line(before))
        self.assertEqual(self.files_left(), sorted(IDS))


@own_tests_only
class RunMark(OldKeys):
    def refused(self, args):
        err = io.StringIO()
        with redirect_stderr(err):
            rc = ds.cmd_old_keys(args)
        self.assertEqual((rc, err.getvalue().strip()), (2, ds.OLD_KEYS_REFUSED_LINE))
        self.assertEqual(self.files_left(), sorted(IDS))
        self.assertEqual(self.looked, [])

    def test_the_old_keys_helper_refuses_a_run_without_its_own_mark(self):
        self.refused([])  # by hand
        self.refused(["--run", "0" * 32])  # no mark
        for kind in ("fleet-join", "heal", None):  # a fleet-join mark, a key-heal mark, a setup mark
            run = os.urandom(16).hex()
            ds.ensure_dirs()
            rec = {"folder": self.folder, "at": time.time(), "name": "agent-g"}
            if kind:
                rec["kind"] = kind
            ds.write_private(ds._old_keys_run_path(run), json.dumps(rec))
            self.refused(["--run", run])
            self.assertFalse(os.path.lexists(ds._old_keys_run_path(run)))  # taken (dropped) all the same
        run = os.urandom(16).hex()  # a fleet-join helper's own mark is never an old-keys run
        ds.write_private(ds._fleet_run_path(run), json.dumps({"kind": "fleet-join", "folder": self.folder,
                                                               "at": time.time()}))
        self.refused(["--run", run])

    def test_a_mark_works_once(self):
        self.session_in(self.folder)
        self.assertTrue(ds.old_keys_kick(self.inp(), None))
        argv = self.helpers()[-1]
        self.assertEqual(self.run_helper(argv)[0], 0)
        self.add("spm-2", IDS["spm-2"])  # files back, adopted again
        self.adopted({"spm-2": IDS["spm-2"]})
        self.looked.clear()
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(ds.cmd_old_keys(argv[argv.index("old-keys") + 1:]), 2)
        self.assertEqual(self.files_left(["spm-2"]), ["spm-2"])


@own_tests_only
class DoneMark(OldKeys):
    def test_after_a_clean_run_the_next_start_starts_no_helper_and_a_new_adopt_starts_it_again(self):
        self.start()
        self.assertEqual(len(self.helpers()), 1)
        self.run_helper()
        self.assertTrue(os.path.exists(self.done()))
        self.start()
        self.assertEqual(len(self.helpers()), 1, "a start after a clean run started the helper again")
        self.add(*LATE)
        fk = ds.folder_key(self.folders[LATE[0]])
        ds._record_adopted({"adopted": [{"agent_id": LATE[1], "name": LATE[0], "folder": fk}]}, {fk: LATE[0]})
        self.assertFalse(os.path.exists(self.done()))
        self.start()
        self.assertEqual(len(self.helpers()), 2)
        self.run_helper()
        self.assertEqual(self.files_left([LATE[0]]), [])

    def test_no_helper_off_the_computer_signin(self):
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)  # an old sign-in: no computer credential
        self.start()
        self.assertEqual(self.helpers(), [])


if __name__ == "__main__":
    unittest.main()
