#!/usr/bin/env python3
"""Offline tests for XLI-521 (plugin 1.0.92): the plugin really updates itself, and says truthfully when.
- A real session start checks unless a check FINISHED in the last 5 minutes, whoever ran it (a doctor run 49 minutes
  earlier no longer blocks it); the start after a compaction keeps the hourly wait.
- A running listener starts a check once no check finished in the last hour (a listener up 61 minutes has checked), at
  most one look a minute, under the same lock (never two passes at once).
- The person's typed prompt starts one in the background when no check finished in the last hour: no output, no wait;
  never while self-update is off, for a development copy, or with an uninstall typed or unfinished.
- A pin-mismatch is tried again after 15 minutes (not an hour).
- `datastash version` is read only: it changes no file of the state folder (a snapshot before and after), sends and
  runs nothing.
- One log line per check (time, trigger, current, newest, result), trimmed to its newest lines, nothing else removed.
- Doctor says exactly when this session gets an update: with a listener, without one, and what waits for a new
  session (/reload-plugins).
- Fetches stay about one an hour per computer plus session starts.
No network, no Claude Code run (both faked); a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli521.py"""
import io
import json
import os
import re
import sys
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import ds, TMP, Base as StatusBase  # noqa: E402  (the same harness and plugin copy)
from test_selfupdate import Base, tags, catalog, A, B, C  # noqa: E402

MIN = 60
T0 = 1_000_000.0


def state_snapshot():
    """Every file under the datastash folder (state included), with its bytes and mtime."""
    out = {}
    for d, _dirs, names in os.walk(ds.CONF):
        for n in names:
            p = os.path.join(d, n)
            try:
                st = os.lstat(p)
                with open(p, "rb") as f:
                    out[p] = (st.st_size, st.st_mtime_ns, f.read())
            except OSError:
                out[p] = None
    return out


class Faked(Base):
    """The tag list, Claude Code and its catalog faked; this copy is 1.0.0 from the marketplace cache."""

    def setUp(self):
        super().setUp()
        for p in (ds.SELF_UPDATE_LOG,):
            try:
                os.replace(p, os.path.join(TMP, f"old-self-update-log-{time.time()}"))
            except OSError:
                pass
        self.calls, self.ls, self.cat, self.rc = [], tags((A, "refs/tags/v1.0.0")), None, 0
        self.patch("PLUGIN_VERSION", "1.0.0")
        self.patch("installed_from_marketplace", lambda root=None: True)
        self.patch("_ls_remote", lambda repo=ds.RELEASE_REPO: self.calls.append("ls-remote") or self.ls)
        self.patch("_run_claude", lambda args, cwd=None: self.calls.append(" ".join(args)) or self.rc)
        self.patch("marketplace_catalog", lambda: self.cat)
        self.patch("installed_entries", lambda root=None: (None, None))
        self.patch("scopes_signature", lambda: None)
        self.spawned = []
        self.patch("spawn_detached", lambda argv, cwd: self.spawned.append(argv))
        ds._LISTENER_KICK_AT[0] = 0.0

    def state(self):
        return ds.read_json(ds.SELF_UPDATE_FILE, {})

    def fetches(self):
        return self.calls.count("ls-remote")


class SessionStart(Faked):
    def test_a_doctor_run_49_minutes_before_a_start_no_longer_blocks_its_check(self):
        self.assertEqual(ds.self_update(now=T0, trigger="doctor"), "current")
        self.assertEqual(self.fetches(), 1)
        self.ls, self.cat = tags((A, "refs/tags/v1.0.0"), (B, "refs/tags/v1.0.1")), catalog("v1.0.1", B)
        self.assertEqual(ds.self_update(now=T0 + 49 * MIN, trigger="start"), "updated")  # was "recent" in 1.0.91
        self.assertEqual(self.fetches(), 2)
        self.assertEqual((self.state()["trigger"], self.state()["updated_to"]), ("start", "1.0.1"))

    def test_a_start_waits_only_5_minutes_after_any_finished_check(self):
        for who in ("doctor", "start", "listener", "prompt", "install", "now"):
            with self.subTest(who=who):
                Base.setUp(self)
                self.calls.clear()
                self.assertEqual(ds.self_update(now=T0, trigger=who, force=who == "now"), "current")
                self.assertEqual(ds.self_update(now=T0 + 4 * MIN, trigger="start"), "recent")
                self.assertEqual(ds.self_update(now=T0 + 5 * MIN, trigger="start"), "current")
                self.assertEqual(self.fetches(), 2)

    def test_the_wait_counts_from_when_the_check_finished(self):
        st = {"checked_at": T0, "finished_at": T0 + 120, "result": "current"}
        self.assertEqual(ds.self_update_wait(st, T0 + 6 * MIN, "start"), 60)
        self.assertEqual(ds.self_update_wait(st, T0 + 7 * MIN, "start"), 0)
        self.assertEqual(ds.self_update_wait(st, T0 + 61 * MIN, "listener"), 60)

    def test_an_unfinished_check_never_holds_a_start_back(self):
        ds.ensure_dirs()
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": T0, "result": "checking",
                                                          "finished_at": T0 - 3600}))
        self.assertEqual(ds.self_update(now=T0 + 30, trigger="start"), "current")  # the lock says none runs now

    def test_a_pre_1_0_92_record_counts_its_start_time(self):
        ds.ensure_dirs()
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": T0, "result": "current"}))
        self.assertEqual(ds.self_update(now=T0 + 3 * MIN, trigger="start"), "recent")
        self.assertEqual(ds.self_update(now=T0 + 5 * MIN, trigger="start"), "current")

    def test_the_hook_names_a_real_start_and_a_compaction(self):
        for source, want in (("startup", "start"), ("resume", "start"), ("clear", "start"), ("compact", "compact"),
                             (None, "start")):
            with self.subTest(source=source):
                self.spawned.clear()
                self.patch("hook_input", lambda: {} if source is None else {"source": source})
                with redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(ds.cmd_self_update([]), 0)
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(self.spawned[0][-4:], ["self-update", "--here", "--from", want])

    def test_a_compaction_start_keeps_the_hour(self):
        self.assertEqual(ds.self_update(now=T0, trigger="start"), "current")
        self.assertEqual(ds.self_update(now=T0 + 30 * MIN, trigger="compact"), "recent")
        self.assertEqual(ds.self_update(now=T0 + 60 * MIN, trigger="compact"), "current")

    def test_the_detached_pass_runs_with_its_trigger(self):
        seen = []
        self.patch("self_update_locked", lambda tidy=True, force=False, trigger="hour": seen.append(trigger))
        self.patch("hook_input", lambda: {})
        self.patch("drop_junk", lambda: None)
        for argv, want in ((["--here", "--from", "listener"], "listener"), (["--here", "--from", "prompt"], "prompt"),
                           (["--here"], "start"), (["--here", "--from", "bogus"], "start")):
            ds.cmd_self_update(argv)
            self.assertEqual(seen[-1], want, argv)


class PinMismatch(Faked):
    def test_a_pin_mismatch_is_tried_again_at_15_minutes(self):
        self.ls, self.cat = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", C)
        self.assertEqual(ds.self_update(now=T0, trigger="listener"), "pin-mismatch")
        self.assertEqual(ds.self_update(now=T0 + 14 * MIN, trigger="listener"), "recent")
        self.assertEqual(ds.self_update(now=T0 + 14 * MIN, trigger="prompt"), "recent")
        self.cat = catalog("v1.1.0", B)  # the catalog caught up
        self.assertEqual(ds.self_update(now=T0 + 15 * MIN, trigger="listener"), "updated")
        self.assertEqual(self.fetches(), 2)

    def test_the_listener_kicks_at_15_minutes_after_a_pin_mismatch(self):
        self.ls, self.cat = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", C)
        self.assertEqual(ds.self_update(now=T0, trigger="start"), "pin-mismatch")
        self.assertFalse(ds.listener_self_update_tick("a", now=T0 + 14 * MIN))
        self.assertTrue(ds.listener_self_update_tick("a", now=T0 + 15 * MIN))

    def test_other_failures_keep_the_hour(self):
        self.ls, self.rc = tags((B, "refs/tags/v1.1.0")), 1
        self.assertEqual(ds.self_update(now=T0, trigger="listener"), "marketplace-failed")
        self.assertEqual(ds.self_update(now=T0 + 15 * MIN, trigger="listener"), "recent")
        self.assertEqual(ds.self_update(now=T0 + 60 * MIN, trigger="listener"), "marketplace-failed")


class Listener(Faked):
    def run_spawned(self, now):
        """What the detached pass would do: the same locked pass, at the simulated time."""
        for argv in self.spawned:
            ds.self_update(now=now, trigger=argv[argv.index("--from") + 1])
        self.spawned.clear()

    def test_a_listener_up_61_minutes_has_checked(self):
        self.assertEqual(ds.self_update(now=T0, trigger="start"), "current")  # the session's own start
        self.ls, self.cat = tags((A, "refs/tags/v1.0.0"), (B, "refs/tags/v1.0.1")), catalog("v1.0.1", B)
        for minute in range(1, 62):
            ds.listener_self_update_tick("a", now=T0 + minute * MIN)
            self.run_spawned(T0 + minute * MIN)
        self.assertEqual(self.state()["result"], "updated")
        self.assertEqual(self.state()["trigger"], "listener")
        self.assertEqual(self.fetches(), 2)  # the start and one hourly check, no more

    def test_at_most_one_look_a_minute(self):
        self.assertTrue(ds.listener_self_update_tick("a", now=T0))
        self.assertFalse(ds.listener_self_update_tick("a", now=T0 + 30))  # the spawned pass hasn't stamped yet
        self.assertEqual(len(self.spawned), 1)

    def test_the_listener_loop_calls_it_between_two_polls(self):
        import inspect
        src = inspect.getsource(ds._listen_loop)
        self.assertIn("listener_self_update_tick(s)", src)
        self.assertLess(src.index("listener_switch_due(session_id)"), src.index("listener_self_update_tick(s)"))

    def test_never_while_off_or_a_development_copy(self):
        ds.set_self_update(False)
        self.assertFalse(ds.listener_self_update_tick("a", now=T0))
        ds.set_self_update(True)
        ds._LISTENER_KICK_AT[0] = 0.0
        self.patch("installed_from_marketplace", lambda root=None: False)
        self.assertFalse(ds.listener_self_update_tick("a", now=T0))
        self.assertEqual(self.spawned, [])

    def test_two_passes_never_run_at_once(self):
        ds.ensure_dirs()
        if ds.fcntl is None:
            self.skipTest("no file locks here")
        fd = os.open(os.path.join(ds.STATE, "self-update.lock"), os.O_WRONLY | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        ds.fcntl.flock(fd, ds.fcntl.LOCK_EX | ds.fcntl.LOCK_NB)  # another session's pass holds it
        self.assertEqual(ds.self_update_locked(trigger="listener"), "busy")
        self.assertEqual(self.calls, [])

    def test_fetches_stay_about_one_an_hour_plus_session_starts(self):
        # three sessions start at once, each with a listener looking every minute and a prompt every 5 minutes, 3 hours
        for _ in range(3):
            ds.self_update(now=T0, trigger="start")
        for minute in range(1, 181):
            now = T0 + minute * MIN
            for _listener in range(3):
                ds._LISTENER_KICK_AT[0] = 0.0
                ds.listener_self_update_tick("a", now=now)
                self.run_spawned(now)
            if minute % 5 == 0:
                ds.self_update_kick("prompt", now=now, prompt="go on")
                self.run_spawned(now)
        self.assertLessEqual(self.fetches(), 1 + 3)  # the first start (the others within 5 minutes) and 3 hourly


class Prompt(StatusBase):
    def setUp(self):
        super().setUp()
        for name, value in (("installed_from_marketplace", lambda root=None: True),):
            old = getattr(ds, name)
            setattr(ds, name, value)
            self.addCleanup(setattr, ds, name, old)
        for p in (ds.SELF_UPDATE_FILE,):
            try:
                os.unlink(p)
            except OSError:
                pass
        if os.path.exists(ds.CONSENT_PATH):
            ds.set_self_update(True)

    def kicks(self):
        return [a for a in self.spawned if a[2:4] == ["self-update", "--here"]]

    def test_a_typed_prompt_starts_a_check_when_none_finished_in_the_hour(self):
        ds.ensure_dirs()
        now = time.time()
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": now - 61 * MIN, "finished_at": now - 61 * MIN,
                                                          "result": "current"}))
        inp = {"session_id": "sess1", "prompt": "fix the build", "hook_event_name": "UserPromptSubmit",
               "cwd": self.folder}
        out_with = self.hook(ds.cmd_prompt, inp)
        self.assertEqual([a[-2:] for a in self.kicks()], [["--from", "prompt"]])
        # nothing visible from it: the same hook output with no check due
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": now, "finished_at": now, "result": "current"}))
        self.spawned.clear()
        out_without = self.hook(ds.cmd_prompt, inp)
        self.assertEqual(self.kicks(), [])
        self.assertEqual(out_with, out_without)

    def test_no_wait_at_the_prompt(self):
        ds.ensure_dirs()
        t = time.monotonic()
        for _ in range(50):
            ds.self_update_kick("prompt", prompt="hello")
        self.assertLess((time.monotonic() - t) / 50, 0.02)  # one small file read; the pass itself is detached

    def test_not_after_a_recent_check_nor_with_an_uninstall(self):
        ds.ensure_dirs()
        now = time.time()
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": now - 59 * MIN, "finished_at": now - 59 * MIN,
                                                          "result": "current"}))
        self.assertFalse(ds.self_update_kick("prompt", prompt="hello"))
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": now - 2 * 3600, "result": "current"}))
        self.assertFalse(ds.self_update_kick("prompt", prompt="/datastash:uninstall"))
        self.assertTrue(ds.self_update_kick("prompt", prompt="hello"))


class Version(Faked):
    def test_datastash_version_changes_no_file_and_sends_nothing(self):
        self.assertEqual(ds.self_update(now=time.time() - 10 * MIN, trigger="listener"), "current")
        ds.self_update_log_line("listener", "current")
        self.calls.clear()
        self.patch("http", lambda *a, **k: self.fail("version sent a call"))
        self.patch("signin_state", lambda **kw: self.fail("version started the sign-in decision"))
        old_argv = sys.argv
        self.addCleanup(setattr, sys, "argv", old_argv)
        before = state_snapshot()
        sys.argv = ["datastash", "version"]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds.main(), 0)
        self.assertEqual(state_snapshot(), before, "datastash version changed a file")
        self.assertEqual((self.calls, self.spawned), ([], []))
        text = out.getvalue()
        self.assertIn("running: 1.0.0", text)
        self.assertIn("installed:", text)
        self.assertIn("newest known: 1.0.0", text)
        self.assertRegex(text, r"last check: \d{4}-\d\d-\d\d \d\d:\d\d \(1\d min ago\), started by listener; result: current")
        self.assertIn("self-update.log", text)

    def test_with_no_check_on_record_and_with_self_update_off(self):
        ds.set_self_update(False)
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_version([])
        self.assertIn("last check: none recorded", out.getvalue())
        self.assertIn("self-update: off", out.getvalue())
        self.assertFalse(os.path.exists(ds.SELF_UPDATE_FILE))

    def test_it_has_a_help_line(self):
        self.assertIn("version", ds.command_table())
        self.assertRegex(ds.__doc__, r"(?m)^  version\s+read only")


class Log(Faked):
    def lines(self):
        with open(ds.SELF_UPDATE_LOG) as f:
            return f.read().splitlines()

    def test_one_line_per_check_with_trigger_versions_and_result(self):
        ds.self_update_locked(trigger="start")
        self.ls, self.cat = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", C)
        ds.self_update_locked(trigger="listener")  # within the hour: recent
        ds.self_update_locked(force=True, trigger="now")
        self.cat = catalog("v1.1.0", B)
        ds.self_update_locked(force=True, trigger="doctor")
        lines = self.lines()
        self.assertEqual(len(lines), 4)
        pat = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ trigger=(\S+) current=1\.0\.0 newest=(\S+) result=(\S+)"
        got = [re.match(pat, x).groups() for x in lines]
        self.assertEqual(got, [("start", "1.0.0", "current"), ("listener", "1.0.0", "recent"),
                               ("now", "1.1.0", "pin-mismatch"), ("doctor", "1.1.0", "installed")])
        self.assertTrue(lines[3].endswith("(updated)"))
        self.assertEqual(os.stat(ds.SELF_UPDATE_LOG).st_mode & 0o777, 0o600)

    def test_an_error_is_logged_as_error_with_its_word(self):
        self.rc = 1
        self.ls = tags((B, "refs/tags/v1.1.0"))
        ds.self_update_locked(trigger="start")
        self.assertTrue(self.lines()[-1].endswith("result=error (marketplace-failed)"))

    def test_kept_small_by_trimming_old_lines_only(self):
        ds.ensure_dirs()
        other = os.path.join(ds.STATE, "agent-x.log")
        with open(other, "w") as f:
            f.write("keep\n")
        for i in range(ds.SELF_UPDATE_LOG_KEEP * 2):
            ds.self_update_log_line("listener", "current", now=T0 + i)
        size = os.path.getsize(ds.SELF_UPDATE_LOG)
        self.assertLessEqual(size, ds.SELF_UPDATE_LOG_MAX_BYTES + 200)
        lines = self.lines()
        self.assertTrue(ds.SELF_UPDATE_LOG_KEEP <= len(lines) < ds.SELF_UPDATE_LOG_KEEP * 2)
        self.assertIn(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(T0 + ds.SELF_UPDATE_LOG_KEEP * 2 - 1)), lines[-1])
        with open(other) as f:
            self.assertEqual(f.read(), "keep\n")
        self.assertEqual(sorted(n for n in os.listdir(ds.STATE) if n.startswith("self-update.log")), ["self-update.log"])


class DoctorWords(Faked):
    def test_with_a_listener(self):
        st = {"checked_at": T0, "finished_at": T0, "result": "current"}
        text = ds.self_update_when(True, now=T0 + 10 * MIN, st=st)
        self.assertIn(f"at {ds._hm(T0 + 60 * MIN)} this session's listener checks for it", text)
        self.assertIn("runs it from its next turn, with no restart", text)
        self.assertIn("/reload-plugins or a new session", text)
        self.assertNotIn("within the hour", text)

    def test_without_a_listener(self):
        st = {"checked_at": T0, "finished_at": T0, "result": "current"}
        text = ds.self_update_when(False, now=T0 + 10 * MIN, st=st)
        self.assertIn(f"at the first typed prompt after {ds._hm(T0 + 60 * MIN)}", text)
        self.assertIn("with nobody typing it waits", text)
        due = ds.self_update_when(False, now=T0 + 70 * MIN, st=st)
        self.assertIn("at the next typed prompt", due)

    def test_after_a_pin_mismatch_15_minutes(self):
        st = {"checked_at": T0, "finished_at": T0, "result": "pin-mismatch"}
        self.assertIn(f"at {ds._hm(T0 + 15 * MIN)}", ds.self_update_when(True, now=T0 + MIN, st=st))

    def test_doctor_line_for_an_old_copy_names_this_sessions_real_state(self):
        entries = [{"scope": "user", "version": "1.0.0"}]
        self.patch("installed_entries", lambda root=None: ("/p", entries))
        ds.ensure_dirs()
        now = time.time()
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": now, "finished_at": now, "result": "current"}))
        os.environ["CLAUDE_CODE_SESSION_ID"] = "s-521"
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_SESSION_ID", None)
        for listener, words in ((True, "this session's listener checks"), (False, "first typed prompt after")):
            with self.subTest(listener=listener):
                self.patch("session_has_listener", lambda project, me, _l=listener: _l)
                lines = ds.version_lines("1.0.1", "1.0.0", "/proj", heal=lambda: "recent", me={})
                text = " ".join(t for _k, t in lines)
                self.assertIn(words, text)
                self.assertNotIn("within the hour", text)

    def test_a_session_on_an_older_copy_moves_at_the_end_of_this_turn(self):
        self.patch("switch_target", lambda folder: ("1.0.1", "/new"))
        self.patch("reload_parts", lambda old, new: ["hooks", "skills"])
        line = ds._session_moves_line("/proj", "1.0.1")
        self.assertIn("moves to datastash 1.0.1 at the end of this turn, with no restart", line)
        self.assertIn("hook list and skill text load only with /reload-plugins", line)
        self.patch("switch_target", lambda folder: None)  # e.g. self-update off: only a new session loads it
        self.assertEqual(ds._session_moves_line("/proj", "1.0.1"), ds.NEW_SESSION_LINE.format(version="1.0.1"))


class ReviewFixes(Faked):
    """The 1.0.92 review: a parked listener checks too; a development copy is never promised a retry; no log line is
    lost to a trim."""

    def test_a_parked_listener_up_61_minutes_has_checked_and_asked_for_no_key(self):
        clock = [T0]

        class Done(Exception):
            pass

        def fake_sleep(seconds, parent):
            clock[0] += seconds
            if clock[0] > T0 + 62 * MIN:
                raise Done()
        self.assertEqual(ds.self_update(now=T0, trigger="start"), "current")
        self.ls, self.cat = tags((A, "refs/tags/v1.0.0"), (B, "refs/tags/v1.0.1")), catalog("v1.0.1", B)
        sent = []
        self.patch("_sleep", fake_sleep)
        self.patch("PARK_CHECK_SECONDS", 60)
        self.patch("raise_notice", lambda cause, text: None)
        self.patch("take_notices", lambda causes: [])
        self.patch("read_key", lambda s: None)  # the key stays missing: the listener stays parked
        self.patch("http", lambda *a, **k: sent.append(a) or self.fail("a parked listener sent a datastash call"))
        tick = ds.listener_self_update_tick

        def timed_tick(s, now=None):
            started = tick(s, now=clock[0])
            for argv in list(self.spawned):  # what the detached pass does, at the simulated time
                ds.self_update(now=clock[0], trigger=argv[argv.index("--from") + 1])
            self.spawned.clear()
            return started
        self.patch("listener_self_update_tick", timed_tick)
        with self.assertRaises(Done):
            ds._park({"name": "a", "slug": "a"}, "a", "missing", None, None, lambda text: None)
        self.assertEqual((self.state()["result"], self.state()["trigger"]), ("updated", "listener"))
        self.assertEqual(self.fetches(), 2)
        self.assertEqual(sent, [])
        self.assertNotIn("plugin install", " ".join(self.calls))

    def test_a_development_copy_is_never_promised_a_retry(self):
        entries = [{"scope": "user", "version": "1.0.0"}]
        self.patch("installed_entries", lambda root=None: ("/p", entries))
        lines = ds.version_lines("1.0.1", "1.0.0", "/proj", heal=lambda: "not-installed", me={})
        text = " ".join(t for _k, t in lines)
        self.assertIn("a development copy never updates itself", text)
        self.assertNotIn("tries again by itself", text)

    def test_no_log_line_is_lost_with_writers_at_once(self):
        if ds.fcntl is None or not hasattr(os, "fork"):
            self.skipTest("no file locks or fork here")
        ds.ensure_dirs()

        def writers(n, each):
            pids = []
            for w in range(n):
                pid = os.fork()
                if pid == 0:
                    try:
                        for i in range(each):
                            ds.self_update_log_line(f"w{w}", "current", now=T0 + i)
                    finally:
                        os._exit(0)
                pids.append(pid)
            for pid in pids:
                os.waitpid(pid, 0)

        self.patch("SELF_UPDATE_LOG_MAX_BYTES", 1 << 20)
        writers(4, 150)  # no trim: every line of every writer is there, whole
        with open(ds.SELF_UPDATE_LOG) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 600)
        for w in range(4):
            self.assertEqual(sum(1 for x in lines if f" trigger=w{w} " in x), 150)
        self.patch("SELF_UPDATE_LOG_MAX_BYTES", 4000)  # trims often now
        self.patch("SELF_UPDATE_LOG_KEEP", 20)
        writers(4, 150)
        with open(ds.SELF_UPDATE_LOG) as f:
            text = f.read()
        self.assertTrue(text.endswith("\n"))
        self.assertLessEqual(len(text), 4000 + 200)
        pat = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ trigger=w\d current=\S+ newest=\S+ result=current")
        for line in text.splitlines():
            self.assertRegex(line, pat)  # no torn or half line


class Release(unittest.TestCase):
    def test_version_and_notes(self):
        self.assertGreaterEqual(ds.version_tuple(ds.PLUGIN_VERSION), (1, 0, 92))  # 1.0.93 (XLI-524) came after it
        self.assertIn("1.0.92", ds.WHATS_NEW)
        self.assertIn("datastash version", ds.WHATS_NEW["1.0.92"][0])
        self.assertEqual(ds.SELF_UPDATE_START_GAP, 5 * MIN)
        self.assertEqual(ds.SELF_UPDATE_PIN_RETRY, 15 * MIN)
        self.assertEqual(ds.SELF_UPDATE_EVERY, 60 * MIN)

    def test_no_new_hook(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "hooks", "hooks.json")) as f:
            hooks = json.load(f)["hooks"]
        ups = [h for ev in hooks for g in hooks[ev] for h in g["hooks"] if "self-update" in h["args"]]
        self.assertEqual(len(ups), 1)  # still only the SessionStart one; the listener and prompt reuse their own hooks


if __name__ == "__main__":
    unittest.main()
