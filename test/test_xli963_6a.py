#!/usr/bin/env python3
"""Offline tests for XLI-963 part 6a: one identity() path for the in-session callers, pinned once per session.
- identity(folder=None, me=None, inp=None, lookup=False) (parts/comp_id_1.py) answers who a call is: inside a Claude Code
  session its pinned folder and session id (never the cwd, CLAUDE_PROJECT_DIR, a hook's cwd, --folder or
  DATASTASH_FOLDER); with no Claude Code above, an explicit folder (api --folder PATH, else DATASTASH_FOLDER), else the
  cwd. Its mode ("folder" or "key") and slug are written into the session's one pin record (session-start-<sid>.json),
  the first mode wins.
- In folder mode, no agent_id is sent and identity() has no agent_id.
- C2: a detached call in folder mode with no flag, no env and a cwd no datastash session ran in (no agent-c-<hash>.json
  state) is refused here: NoFolder (NO_FOLDER_LINE, code no_folder), exit 1, nothing sent, no retry. A detached keyed
  call, or a known cwd, goes as today; lookups that send nothing keep their own "no agent here" line.
- G1: the plugin's detached jobs (outbox_send, cmd_status_send, the _status_cred callers) keep today's headers; this
  guard is green before and after 6a and uses no 6a name.
New names are looked up at call time, so each test fails on its own while they are missing.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli963_6a.py"""
import io
import json
import os
import sys
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_session_folder_pin as tsp  # noqa: E402  (the module, so its own tests are not collected here)
from test_install import KEY, WB  # noqa: E402
from test_email_signin import ds  # noqa: E402

SID, SID2, PROC = tsp.SID, tsp.SID2, tsp.PROC
INBOX = tsp.INBOX
ROWS = "/api/v1/agent/rows"
ENV = ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID", "DATASTASH_FOLDER", "DATASTASH_AGENT")


class Stop(Exception):
    """A retry loop reached its wait: the test stops it there."""


def field(idn, name):
    """A member of identity()'s answer (an object; a dict is read the same way)."""
    return idn.get(name) if isinstance(idn, dict) else getattr(idn, name)


def has_member(idn, name):
    return name in idn if isinstance(idn, dict) else hasattr(idn, name)


class Base(tsp.Lookups):
    """The session pin fixture (one Claude Code process, a computer sign-in, folders A and B), plus C: a folder no
    datastash session ever ran in."""

    def setUp(self):
        super().setUp()
        self.saved_env.update({k: os.environ.get(k) for k in ENV})
        for k in ("DATASTASH_FOLDER", "DATASTASH_AGENT"):
            os.environ.pop(k, None)
        for k in ("computer_workbook", "time"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        self.C = os.path.join(os.path.dirname(self.A), "cron-place")
        os.makedirs(self.C, exist_ok=True)
        self.C = os.path.realpath(self.C)

    # --- 6a's new names, looked up at use so a missing one fails only the test that needs it
    def new(self, name):
        got = getattr(ds, name, None)
        if got is None:
            self.fail(f"6a: ds.{name} does not exist yet (parts/comp_id_1.py)")
        return got

    def identity(self, **kw):
        return self.new("identity")(**kw)

    # --- running a command as the CLI does (main's run_refusing), never leaving the test on a SystemExit
    def run_cmd(self, fn, args, stdin=None):
        """(exit code, stdout, stderr); a retry loop's wait ends the run as "retried"."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sys, "stdin", io.StringIO(stdin or "")):
            try:
                rc = ds.run_refusing(fn, args)
            except SystemExit as e:
                rc = e.code
            except Stop:
                rc = "retried"
        return rc, out.getvalue(), err.getvalue()

    def api_args(self, args, cwd, project=None, sid=None, env=None):
        """`datastash api ARGS` from cwd: (exit code, stderr, the calls it sent)."""
        self.set_env(project=project, sid=sid)
        for k, v in (env or {}).items():
            os.environ[k] = v
        os.chdir(cwd)
        self.answers.setdefault(INBOX, (200, {"messages": [], "cursor": "0"}))
        n = len(self.calls)
        rc, _out, err = self.run_cmd(ds.cmd_api, args)
        for k in env or {}:
            os.environ.pop(k, None)
        self.set_env()
        return rc, err, self.calls[n:]

    def folder_head(self, folder):
        return {"DDS-Folder": ds.folder_header_value(folder)}

    def stopping_waits(self):
        """Every wait of a retry loop (the listener's _sleep, watch-once's time.sleep) stops the run: a retry shows."""
        def stop(*_a, **_k):
            raise Stop()
        ds._sleep = stop
        fake_time = mock.Mock(wraps=ds.time)
        fake_time.sleep = stop
        ds.time = fake_time


class One(Base):
    """One session, one folder: every in-session sender goes through identity()."""

    def test_one_session_one_folder_for_api_listener_status(self):
        self.start()  # session SID starts in A
        looked = []
        ds.computer_workbook = lambda call, **kw: looked.append(dict(call.headers)) or WB
        # cmd_api from cwd B with CLAUDE_PROJECT_DIR B: the pinned folder and session
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))
        # status set's own in-session call (its workbook lookup) and the outbox record it writes for the detached send
        self.set_env(project=self.B, sid=SID)
        os.chdir(self.B)
        rc, out, err = self.run_cmd(ds.cmd_status_set, ["-"], stdin=json.dumps(
            {"doing": "testing 6a", "details": "one folder", "asks": []}))
        self.set_env()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(looked, [self.head(self.A)])
        rec = ds.read_json(ds._outbox_path(self.slug(self.A)), None)
        self.assertIsInstance(rec, dict, "status set wrote no outbox record for the pinned folder's agent")
        self.assertEqual((rec["here"], rec.get("computer"), rec.get("sid")), (self.A, self.A, SID))
        self.assertIsNone(ds.read_json(ds._outbox_path(self.slug(self.B)), None))
        # the listener started from a hook whose cwd (and CLAUDE_PROJECT_DIR) is B: A's slug for its lock and state
        looked.clear()
        self.set_env(project=self.B, sid=SID)
        inp = {"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.B}
        self.stopping_waits()
        n = len(self.calls)
        with redirect_stderr(io.StringIO()):
            try:
                ds.computer_listen(inp, self.B, ds.this_session(inp))  # the hook's own folder handed in
            except Stop:
                pass
        self.set_env()
        self.assertEqual(self.locks, [self.slug(self.A)])
        sent = looked + [c[2].headers for c in self.calls[n:] if isinstance(c[2], ds.ComputerCall)]
        self.assertTrue(sent)
        self.assertEqual([h for h in sent if h != self.head(self.A)], [])
        # identity() from that cwd: the same answer every sender above used
        self.set_env(project=self.B, sid=SID)
        os.chdir(self.B)
        idn = self.identity()
        self.set_env()
        self.assertEqual((field(idn, "mode"), field(idn, "folder"), field(idn, "slug"), field(idn, "sid")),
                         ("folder", self.A, self.slug(self.A), SID))
        self.assertEqual(field(idn, "call").headers, self.head(self.A))

    def test_sign_in_appearing_mid_session_keeps_the_pinned_mode(self):
        ds.computer_cred = lambda: False  # a keyed session: no computer sign-in yet
        self.installed()  # web-app's own key, linked to A
        self.start()
        self.set_env(sid=SID)
        os.chdir(self.A)
        first = self.identity()
        self.set_env()
        self.assertEqual((field(first, "mode"), field(first, "slug")), ("key", "web-app"))
        rec = ds.read_json(ds.session_start_path(SID), {})
        self.assertEqual((rec.get("mode"), rec.get("slug"), rec.get("folder"), rec.get("sid")),
                         ("key", "web-app", self.A, SID))
        ds.computer_cred = lambda: True  # the computer signs in mid-session
        self.set_env(sid=SID)
        os.chdir(self.A)
        later = self.identity()
        self.set_env()
        self.assertEqual((field(later, "mode"), field(later, "slug"), field(later, "call")), ("key", "web-app", KEY))
        rec = ds.read_json(ds.session_start_path(SID), {})
        self.assertEqual((rec.get("mode"), rec.get("slug"), rec.get("folder")), ("key", "web-app", self.A))
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.A, sid=SID)
        self.assertEqual((rc, [c[2] for c in calls if c[1] == INBOX]), (0, [KEY]), err)  # its key, as pinned

    def test_listener_after_mid_session_sign_in_polls_as_the_pinned_key(self):
        """Review M1: a session pinned "key" at its first call; the computer signs in later; the listener the hook starts
        (_listen_start) still runs and polls as the pinned keyed agent (its lock slug and its key), the identity
        identity() answers; never a 0 that started nothing, never the folder agent."""
        ds.computer_cred = lambda: False  # a keyed session: no computer sign-in at its first call
        self.installed()  # web-app's own key, linked to A
        self.start()
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.A, sid=SID)  # its first call pins the mode
        self.assertEqual((rc, [c[2] for c in calls if c[1] == INBOX]), (0, [KEY]), err)
        rec = ds.read_json(ds.session_start_path(SID), {})
        self.assertEqual((rec.get("mode"), rec.get("slug")), ("key", "web-app"))
        ds.computer_cred = lambda: True  # the computer signs in mid-session

        class Halt(BaseException):
            """The first poll: the test ends the listener there (past the loops' own catch-alls)."""
        polled = []

        def fetch(agent, cred, *_a, **_k):
            polled.append((agent.get("slug"), cred if isinstance(cred, str) else dict(getattr(cred, "headers", {}))))
            raise Halt()
        quiet = ("start_beat", "start_hello", "start_status_refresher", "start_map_refresher", "start_dds_week",
                 "start_outbox_sender", "start_waits_sender", "drop_spares", "listener_self_update_tick")
        for k in quiet + ("fetch_page",):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        for k in quiet:
            setattr(ds, k, lambda *a, **kw: None)
        ds.fetch_page = fetch
        ds.computer_workbook = lambda call, **kw: WB
        self.stopping_waits()
        self.set_env(sid=SID)
        os.chdir(self.A)
        inp = {"session_id": SID, "hook_event_name": "SessionStart", "source": "startup", "cwd": self.A}
        out, errs = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(errs):
            try:
                rc = ds._listen_start(inp, None, None)
            except (Halt, Stop):
                rc = "polled"
        idn = self.identity()
        self.set_env()
        self.assertEqual((field(idn, "mode"), field(idn, "slug"), field(idn, "call")), ("key", "web-app", KEY))
        self.assertNotEqual(rc, 0, f"the listener started nothing (returned 0); {errs.getvalue()}")
        self.assertEqual(self.locks, ["web-app"], "the listener's lock is not the pinned keyed agent's")
        self.assertTrue(polled, f"the listener never polled; rc={rc}; {errs.getvalue()}")
        self.assertEqual(polled, [("web-app", KEY)] * len(polled), "polled as another identity than the session's pin")

    def test_outbox_replays_the_kept_folder_from_another_cwd(self):
        self.start()
        inner = ds.http

        def down(method, path, key=None, **kw):
            if path == ROWS:
                self.calls.append((method, path, key, kw.get("body")))
                raise ds.urllib.error.URLError("offline")
            return inner(method, path, key=key, **kw)
        ds.http = down
        rc, err, _calls = self.api_args(["POST", ROWS, '{"tab": "Notes", "rows": [{"a": 1}]}'], cwd=self.A, sid=SID)
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(ds.outbox_entries(self.slug(self.A))), 1)  # kept as A's write
        ds.http = inner
        self.answers[ROWS] = (200, {"ok": True})
        ds._claude_chain = lambda: [[5555, "start-R"]]  # a new Claude Code process, session SID2 started in B
        self.start(sid=SID2, project=self.B, cwd=self.B)
        self.set_env(project=self.B, sid=SID2)
        os.chdir(self.B)
        n = len(self.calls)
        with redirect_stderr(io.StringIO()):
            got = ds.outbox_send(self.slug(self.A))
        self.assertEqual(got["sent"], 1)
        sent = [c for c in self.calls[n:] if c[1] == ROWS]
        self.assertEqual(len(sent), 1)
        self.assertIsInstance(sent[0][2], ds.FolderCall)
        self.assertEqual(sent[0][2].headers, self.folder_head(self.A))  # A, no session header: never the cwd's
        idn = self.identity()  # the replaying session itself is B's: the replay never takes its answer
        self.set_env()
        self.assertEqual((field(idn, "folder"), field(idn, "sid")), (self.B, SID2))

    def test_folder_mode_sends_no_agent_id(self):
        self.start()
        allowed = {"DDS-Folder", "DDS-Session"}
        self.answers[ROWS] = (200, {"ok": True})
        given = {"tab": "Notes", "rows": [{"a": 1}]}
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.A, sid=SID)
        rc2, err2, calls2 = self.api_args(["POST", ROWS, json.dumps(given)], cwd=self.A, sid=SID)
        self.assertEqual((rc, rc2), (0, 0), err + err2)
        for _m, path, call, body in calls + calls2:
            self.assertIsInstance(call, ds.ComputerCall)
            self.assertLessEqual(set(call.headers), allowed, path)
            self.assertNotIn("agent_id", path)
            self.assertNotIn("agent_id", json.dumps(body or {}))
        # status set's outbox body (what the detached send posts) and its workbook lookup
        looked = []
        ds.computer_workbook = lambda call, **kw: looked.append(dict(call.headers)) or WB
        os.chdir(self.A)
        self.set_env(sid=SID)
        rc, out, err = self.run_cmd(ds.cmd_status_set, ["-"], stdin=json.dumps({"doing": "x", "details": "y", "asks": []}))
        self.set_env()
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(looked)
        self.assertTrue(all(set(h) <= allowed for h in looked), looked)
        rec = ds.read_json(ds._outbox_path(self.slug(self.A)), {})
        self.assertNotIn("agent_id", json.dumps(rec.get("body")))
        # the listener's calls
        self.set_env(sid=SID)
        _locks, lcalls = self.listen({"session_id": SID, "hook_event_name": "SessionStart", "cwd": self.A})
        self.set_env()
        self.assertTrue(lcalls)
        for _m, path, call, body in lcalls:
            self.assertLessEqual(set(call.headers), allowed, path)
            self.assertNotIn("agent_id", path)
            self.assertNotIn("agent_id", json.dumps(body or {}))
        # a kept write, replayed
        ds.outbox_put(self.slug(self.A), "POST", ROWS, dict(given, idempotency_key="k-963"), "offline", folder=self.A)
        n = len(self.calls)
        with redirect_stderr(io.StringIO()):
            ds.outbox_send(self.slug(self.A))
        replay = [c for c in self.calls[n:] if c[1] == ROWS]
        self.assertEqual(len(replay), 1)
        self.assertEqual(replay[0][2].headers, self.folder_head(self.A))
        self.assertNotIn("agent_id", json.dumps(replay[0][3]))
        # identity() itself: a folder-mode answer has no agent_id at all
        os.chdir(self.A)
        self.set_env(sid=SID)
        idn = self.identity()
        self.set_env()
        self.assertEqual(field(idn, "mode"), "folder")
        self.assertFalse(has_member(idn, "agent_id"))
        self.assertIsNone(field(idn, "agent") if has_member(idn, "agent") else None)
        self.assertLessEqual(set(field(idn, "call").headers), allowed)

    def test_one_pin_file_per_session(self):
        self.start()
        self.assertEqual(self.sent(cwd=self.B, project=self.B), self.head(self.A))
        os.chdir(self.B)
        self.set_env(sid=SID)
        self.identity()
        self.set_env()
        names = sorted(os.listdir(ds.STATE))
        by_sid = [n for n in names if SID in n and not n.startswith(self.NOT_PINS_SID)]
        self.assertEqual(by_sid, [f"{ds.SESSION_STARTS}{SID}.json"], "one pin record per session id")
        proc = os.path.basename(ds._process_start_path(PROC))[len(ds.PROCESS_STARTS):-len(".json")]
        by_proc = [n for n in names if proc in n and not n.startswith(self.NOT_PINS_PROC)]
        self.assertEqual(by_proc, [ds.PROCESS_STARTS + proc + ".json"], "the process's one existing record")
        rec = ds.read_json(ds.session_start_path(SID), {})
        self.assertEqual((rec.get("sid"), rec.get("folder"), rec.get("mode"), rec.get("slug")),
                         (SID, self.A, "folder", self.slug(self.A)))

    # the session- and process-keyed state files 8775e02 writes that are not pins (use marks, the sign-in ask, the
    # connector helper's process records)
    NOT_PINS_SID = ("agent-used-", "signin-ask-", "turn-", "main-mark-")
    NOT_PINS_PROC = ("agent-used-", "computer-session-", "session-plugin-")


class Cron(Base):
    """No Claude Code process above the call (cron, a script, setsid)."""

    def setUp(self):
        super().setUp()
        self.detached()

    def test_folder_flag_and_env_are_honored(self):
        rc, err, calls = self.api_args(["--folder", self.A, "GET", INBOX], cwd=self.B)
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[2].headers for c in calls if c[1] == INBOX], [self.folder_head(self.A)])
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.B, env={"DATASTASH_FOLDER": self.A})
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[2].headers for c in calls if c[1] == INBOX], [self.folder_head(self.A)])
        missing = os.path.join(self.C, "not-here")
        rc, err, calls = self.api_args(["--folder", missing, "GET", INBOX], cwd=self.B)
        self.assertEqual((rc, calls), (1, []), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("--folder", err)
        # inside a session the flag and the env are ignored: a session never moves
        ds._claude_chain = lambda: [list(PROC)]
        self.start()
        rc, err, calls = self.api_args(["--folder", self.B, "GET", INBOX], cwd=self.B, sid=SID)
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[2].headers for c in calls if c[1] == INBOX], [self.head(self.A)])
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.B, sid=SID, env={"DATASTASH_FOLDER": self.B})
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[2].headers for c in calls if c[1] == INBOX], [self.head(self.A)])

    def test_no_flag_unknown_cwd_is_refused_nothing_sent(self):
        # B1: a detached KEYED call (DATASTASH_AGENT, no computer sign-in) from the unknown cwd goes as today, on its key
        ds.computer_cred = lambda: False
        self.installed()
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.C, env={"DATASTASH_AGENT": "web-app"})
        self.assertEqual((rc, [c[2] for c in calls if c[1] == INBOX]), (0, [KEY]), err)
        # folder mode (the computer's sign-in), no flag, no env, a cwd no session ran in: refused here, nothing sent
        ds.computer_cred = lambda: True
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.C)
        self.assertEqual((rc, calls), (1, []), err)
        self.assertIn(self.new("NO_FOLDER_LINE"), err)
        self.assertNotIn(ds.NO_START_FOLDER_LINE, err)
        # a known cwd (its folder agent's listener state is here) still goes, as that folder
        self.known(self.C)
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.C)
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[2].headers for c in calls if c[1] == INBOX], [self.folder_head(self.C)])

    def test_signed_in_linked_keyed_folder_goes_as_today(self):
        """Review H1 (C2): a computer sign-in AND a folder linked to a keyed agent, detached, no flag, no env, no local
        record of the folder's folder agent: not refused; sent exactly as on 8775e02 (folder mode from the cwd)."""
        self.assertTrue(ds.computer_cred())
        self.installed()  # web-app's own key; its link to A recorded by the product's own save (its projects list)
        owner = ds._link_owner(self.A, ds.all_agents(), ds._person_conf())
        self.assertEqual((owner or {}).get("slug"), "web-app", "A is not linked to the keyed agent")
        self.assertFalse(ds.is_person(owner))
        self.assertFalse(os.path.exists(ds.state_path(self.slug(self.A))), "A must have no agent-c state")
        self.assertEqual(ds._claude_chain(), [])
        rc, err, calls = self.api_args(["GET", INBOX], cwd=self.A)
        line = getattr(ds, "NO_FOLDER_LINE", None)
        if line is not None:
            self.assertNotIn(line, err)
        self.assertEqual(rc, 0, err)
        sent = [c for c in calls if c[1] == INBOX]
        self.assertEqual(len(sent), 1, err)
        self.assertIsInstance(sent[0][2], ds.ComputerCall)
        self.assertEqual(sent[0][2].headers, self.folder_head(self.A))

    def test_refusal_is_not_swallowed_and_lookups_keep_their_line(self):
        line = self.new("NO_FOLDER_LINE")
        no_folder = self.new("NoFolder")
        self.assertTrue(issubclass(no_folder, ds.NoStartFolder))
        e = no_folder()
        self.assertEqual((e.body.get("code") or e.body.get("error"), e.body.get("message")), ("no_folder", line))
        self.stopping_waits()
        os.chdir(self.C)
        # watch --once: one try, exit 1 with the line, nothing sent
        n = len(self.calls)
        rc, _out, err = self.run_cmd(ds.cmd_watch_once, ["--once"])
        self.assertEqual((rc, self.calls[n:]), (1, []), err)
        self.assertIn(line, err)
        # the listener (its start, as the listen hook runs it): the same
        inp = {"hook_event_name": "SessionStart", "cwd": self.C}
        rc, _out, err = self.run_cmd(lambda _a: ds._listen_start(inp, None, None), [])
        self.assertEqual((rc, self.calls[n:]), (1, []), err)
        self.assertIn(line, err)
        self.assertEqual(self.locks, [])
        # a lookup that sends nothing is not refused: `datastash jobs` says its own "no agent here" line
        rc, out, err = self.run_cmd(ds.cmd_jobs, [])
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn(line, out + err)
        self.assertIn("this folder has no datastash agent of its own", out)
        self.assertEqual(self.calls[n:], [])


class Detached(Base):
    """G1: the plugin's detached jobs send exactly today's headers (green before and after 6a; no 6a name used)."""

    def test_detached_jobs_send_todays_headers(self):
        s = self.slug(self.A)
        self.answers[ROWS] = (200, {"ok": True})
        self.answers[ds.STATUS_PATH] = (200, {"ok": True})
        # outbox_send: the recorded folder, no session header; from a session in B and from a detached run in C
        for chain, cwd in (([[5555, "start-R"]], self.B), ([], self.C)):
            ds._claude_chain = lambda c=chain: c
            if chain:
                self.start(sid=SID2, project=self.B, cwd=self.B)
            os.chdir(cwd)
            ds.outbox_put(s, "POST", ROWS, {"tab": "Notes", "rows": [{"a": 1}], "idempotency_key": "k-" + cwd[-4:]},
                          "offline", folder=self.A)
            n = len(self.calls)
            with redirect_stderr(io.StringIO()):
                got = ds.outbox_send(s)
            self.assertEqual(got["sent"], 1, cwd)
            sent = [c for c in self.calls[n:] if c[1] == ROWS]
            self.assertEqual(len(sent), 1, cwd)
            self.assertIsInstance(sent[0][2], ds.FolderCall)
            self.assertEqual(sent[0][2].headers, self.folder_head(self.A), cwd)
        # cmd_status_send (review 2's row): detached, cwd elsewhere, no agent-c state anywhere: sent as out["here"]
        self.detached()
        os.chdir(self.C)
        for f in (self.A, self.B, self.C):
            self.assertFalse(os.path.exists(ds.state_path(self.slug(f))))
        ds.record_consent([self.A], [])
        body = {"workbook_id": WB, "doing": "kept", "details": "", "asks": []}
        ds.ensure_dirs()
        ds.write_private(ds._outbox_path(s), json.dumps({"seq": "abc123abc123", "here": self.A, "computer": self.A,
                                                         "sid": SID, "body": body, "consent": True}))
        n = len(self.calls)
        rc, out, err = self.run_cmd(ds.cmd_status_send, [s, "abc123abc123"])
        self.assertEqual(rc, 0, out + err)
        posted = [c for c in self.calls[n:] if c[1] == ds.STATUS_PATH]
        self.assertEqual(len(posted), 1, "status-send was refused or sent nothing")
        self.assertIsInstance(posted[0][2], ds.ComputerCall)
        self.assertEqual((posted[0][0], posted[0][2].headers, posted[0][3]), ("POST", self.folder_head(self.A), body))
        # the _status_cred callers: the status refresher's read and the chat credential, as today
        sess = {"slug": s, "name": "web-app", "computer": self.A, "sid": SID, "workbook_id": WB}
        self.assertEqual(ds._status_cred(sess)[0].headers, self.folder_head(self.A))
        self.assertEqual(ds._chat_cred(sess).headers, self.folder_head(self.A))
        n = len(self.calls)
        with redirect_stderr(io.StringIO()):
            try:
                ds.fetch_status(dict(sess), timeout=5)
            except Exception:  # noqa: BLE001  only the call it sent is checked here
                pass
        read = [c for c in self.calls[n:] if c[1].split("?", 1)[0] == ds.STATUS_PATH]
        self.assertTrue(read, "the status read sent nothing")
        self.assertEqual(urllib.parse.parse_qs(read[0][1].split("?", 1)[1]).get("workbook_id"), [WB])
        self.assertEqual(read[0][2].headers, self.folder_head(self.A))
        # in a session (pinned to A), the same callers send that session's folder and id, as today
        ds._claude_chain = lambda: [list(PROC)]
        self.start()
        self.assertEqual(ds._status_cred(sess)[0].headers, self.head(self.A))
        self.assertEqual(ds._chat_cred(sess).headers, self.head(self.A))


for _cls in (One, Cron, Detached):  # each class runs only its own tests (the fixture files run theirs)
    for _name in dir(_cls):
        if _name.startswith("test_") and _name not in vars(_cls):
            setattr(_cls, _name, None)
for _name in dir(Base):
    if _name.startswith("test_"):
        setattr(Base, _name, None)
del _cls, _name  # never collected as a test class of its own


if __name__ == "__main__":
    unittest.main()
