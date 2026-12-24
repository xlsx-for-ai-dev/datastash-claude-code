#!/usr/bin/env python3
"""XLI-1290 (XLI-1259d; plan ops/plans/xli-1290-plan-v2.md): the listener runs the step of a process-tracking start note by
itself. Written blind from the plan, red first.
Only HTTP is faked (ds.http); `datastash step` runs a real tiny child process, as test_xli1183d1_step.py does.
Class PtStart is card 1290a (the parse, `datastash pt-start`, the once-record, the checks, the folder, handled or a wake line).
Class PtStartListen is card 1290b (the page hook and the wake file in both listener loops, the no-result check, the sweep).
Run: python3 -m pytest -q test/test_xli1259d_pt_start.py"""
import glob
import hashlib
import inspect
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
from test_xli1183d1_step import StepBase, REPO, SHA, SHA2, WB, CLEAR, ROWS, FACTS, PY  # noqa: E402,F401

INBOX = "/api/v1/agent/inbox"
MARK = "/api/v1/agent/inbox/mark"
ROWKEY = ROWS + "/key"
MID = 501
PR = 942
CARD = "XLI-77"


def iso(delta):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def key_of(step="merge", sha=SHA, repo=REPO, pr=PR, card=CARD):
    if step == "close":
        return f"{repo}#{pr} / start / close / {card} @ {sha}"
    return f"{repo}#{pr} / start / {step} @ {sha}"


def text_of(step="merge", sha=SHA, repo=REPO, pr=PR, cards=(CARD,), key=None):
    key = key or key_of(step, sha, repo, pr, cards[0])
    return f"PT start: {key}\ncard: {' '.join(cards)}\nstep: {step}\nrepo: {repo}\nsha: {sha}"


def note(mid=MID, text=None, **kw):
    item = {"message_id": mid, "status": "new", "from_kind": "datastash", "from": "datastash", "kind": "alert",
            "subject": "PT start", "message": text if text is not None else text_of()}
    item.update(kw)
    return item


def wakes():
    out = []
    for p in sorted(glob.glob(os.path.join(ds.STATE, "pt-wake-*.txt"))):
        with open(p) as f:
            out += [x for x in f.read().splitlines() if x]
    return out


class Exists(unittest.TestCase):
    def test_names(self):
        here = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "parts")
        self.assertTrue(os.path.isfile(os.path.join(here, "comp_t_30.py")), "parts/comp_t_30.py is missing")
        with open(os.path.join(here, "MANIFEST")) as f:
            self.assertIn("comp_t_30", f.read().split())
        for n in ("pt_start_of", "cmd_pt_start", "pt_wake_take", "pt_start_check", "pt_dispatch"):
            self.assertTrue(callable(getattr(ds, n, None)), f"{n} is not defined by the plugin")
        self.assertIs(ds.command_table().get("pt-start"), getattr(ds, "cmd_pt_start", None))
        self.assertIn("pt", inspect.signature(ds.cmd_step).parameters)


class PtStart(StepBase):
    """Card 1290a."""

    def setUp(self):
        super().setUp()
        self.sess = os.path.realpath(ts.harness.tmpdir(self, prefix="ptsess-", dir=ts.TMP))
        self.repo_dir = self.mkrepo("x-live", "https://github.com/senoff/x-live.git")
        self.use_folder(self.sess)
        self.old_cwd = os.getcwd()
        self.addCleanup(os.chdir, self.old_cwd)
        self.pages = [[note()]]
        self.cells = self.row_cells()
        self.row_status = 200
        self.marks = []
        base = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            p = path.split("?", 1)[0]
            if method == "GET" and p == INBOX:
                q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else {}
                self.reqs.append({"method": method, "path": INBOX, "key": key, "body": None, "timeout": timeout, "q": q})
                if self.down is not None:
                    raise self.down
                after = q.get("after")
                i = int(after[1:]) + 1 if after and after.startswith("p") else 0
                if i >= len(self.pages):
                    return 200, "application/json", json.dumps({"messages": [], "cursor": "p9", "more": False})
                return 200, "application/json", json.dumps({"messages": self.pages[i], "cursor": f"p{i}", "more": i + 1 < len(self.pages)})
            if method == "GET" and p == ROWKEY:
                self.reqs.append({"method": method, "path": ROWKEY, "key": key, "body": None, "timeout": timeout,
                                  "q": dict(urllib.parse.parse_qsl(path.split("?", 1)[1]))})
                if self.row_status != 200:
                    raise ds.ApiError(self.row_status, {"error": "no"})
                return 200, "application/json", json.dumps({"row_version": 1, "cells": self.cells})
            if method == "POST" and p == MARK:
                self.reqs.append({"method": method, "path": MARK, "key": key, "body": json.loads(json.dumps(body)), "timeout": timeout})
                self.marks.append(body)
                return 200, "application/json", json.dumps({"ok": True})
            return base(method, path, key=key, body=body, form=form, timeout=timeout, **kw)
        ds.http = http

    def mkrepo(self, name, url):
        d = os.path.join(self.sess, name)
        os.makedirs(d)
        subprocess.run(["git", "init", "-q", d], check=True)
        if url:
            subprocess.run(["git", "-C", d, "remote", "add", "origin", url], check=True)
        return d

    def row_cells(self, step="merge", sha=SHA, repo=REPO, cards=CARD, **kw):
        c = {"key": key_of(step, sha, repo, PR, cards.split()[0]), "step": "start", "result": "started", "for_step": step,
             "cards": cards, "repo": repo, "pr": PR, "sha": sha, "expires": iso(600)}
        c.update(kw)
        return c

    def pt(self, mid=MID, after="c0", extra=()):
        args = ["--folder", self.sess] + (["--after", after] if after else []) + list(extra) + [str(mid)]
        fn = ds.command_table().get("pt-start")
        self.assertIsNotNone(fn, "command_table() has no 'pt-start' entry")
        saved = [os.dup(1), os.dup(2)]
        tf = tempfile.TemporaryFile()
        os.dup2(tf.fileno(), 1)
        os.dup2(tf.fileno(), 2)
        try:
            rc, out, err = self.run_cmd(fn, args)
        finally:
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(saved[0])
            os.close(saved[1])
        tf.seek(0)
        return rc, out + err + tf.read().decode("utf-8", "replace")

    def clear_for(self, step="merge", **kw):
        self.clear_fn = lambda body: self.cleared(step=step, cards=(CARD,), pr=PR, **kw)

    def records(self):
        return sorted(glob.glob(os.path.join(ds.STATE, "pt-start-*.json")))

    def assertNoRun(self):
        self.assertIsNone(self.ran(), "the step ran")
        self.assertEqual(self.of(CLEAR), [], "clear was asked")
        self.assertEqual(self.marks, [], "a message was marked")

    # 1
    def test_exact_note_runs_step_once(self):
        self.pages = [[{"message_id": 400, "status": "new", "from_kind": "agent", "from": "friend"}], [note()]]
        rc, text = self.pt()
        self.assertEqual(rc, 0, text)
        saw = self.ran()
        self.assertIsNotNone(saw, "the step never ran")
        self.assertEqual(os.path.realpath(saw["cwd"]), self.repo_dir)
        self.assertEqual(len(self.of(CLEAR)), 1)
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": CARD, "step": "merge", "folder_repo": "senoff/x-live"})
        reads = [r["q"] for r in self.of(INBOX)]
        self.assertEqual(reads[0].get("after"), "c0", "the child reads from the cursor the listener held")
        self.assertEqual(reads[1].get("after"), "p0", "and follows more")
        self.assertEqual(self.marks, [{"workbook_id": WB, "message_ids": [MID], "status": "handled"}])
        self.assertEqual(len(self.of(ROWKEY)), 1)
        self.assertEqual(self.of(ROWKEY)[0]["q"], {"workbook_id": WB, "tab": FACTS, "key": key_of()})
        recs = self.records()
        self.assertEqual(len(recs), 1)
        body = open(recs[0]).read()
        self.assertEqual(json.loads(body)["exit"], 0)
        self.assertNotIn("PT start:", body, "the note's text is never kept")
        self.assertEqual(wakes(), [])

    def test_runs_without_an_after_cursor(self):
        rc, text = self.pt(after=None)
        self.assertEqual(rc, 0, text)
        self.assertNotIn("after", self.of(INBOX)[0]["q"])

    # 1b
    def test_close_note_runs_step_once(self):
        lst = self.lst() + [{"step": "close", "kind": "run", "argv": [PY, self.child, self.out, "0", "CLOSED", ds.STATE],
                             "pass_word": None, "minutes": 5}]
        self.pages = [[note(text=text_of("close", cards=("XLI-1",)))]]
        self.cells = self.row_cells("close", cards="XLI-1")
        self.clear_fn = lambda body: self.cleared(step="close", argv=self.cmd_argv(0, "CLOSED"), cards=("XLI-1",), lst=lst)
        rc, text = self.pt()
        self.assertEqual(rc, 0, text + str(wakes()))
        self.assertEqual(self.of(CLEAR)[0]["body"], {"workbook_id": WB, "job": "XLI-1", "step": "close", "folder_repo": "senoff/x-live"})
        self.assertIsNotNone(self.ran())
        self.assertEqual(len(self.marks), 1)

    # 1c
    def test_note_not_in_inbox_runs_nothing(self):
        self.pages = [[{"message_id": 400, "status": "new", "from_kind": "agent", "from": "friend"}]]
        rc, text = self.pt()
        self.assertEqual(rc, 1)
        self.assertNoRun()
        self.assertEqual(wakes(), [f"PT start not run: message {MID} (not found)"])

    def test_handled_note_runs_nothing_and_says_nothing(self):
        self.pages = [[note(status="handled")]]
        rc, text = self.pt()
        self.assertNoRun()
        self.assertEqual(wakes(), [])

    def test_unreadable_inbox_wakes(self):
        import urllib.error
        self.down = urllib.error.URLError("down")
        rc, text = self.pt()
        self.assertNoRun()
        self.assertEqual(wakes(), [f"PT start not run: message {MID} (dds unreachable)"])

    # 2
    def test_agent_sent_copy_runs_nothing(self):
        for extra in ({"from_kind": "agent", "from": "friend"}, {"from_label_claimed": "datastash"}, {"kind": "message"},
                      {"status": "read"}):
            self.assertIsNone(ds.pt_start_of(note(**extra)), extra)
        self.pages = [[note(from_kind="agent")]]
        rc, text = self.pt()
        self.assertNoRun()
        self.assertEqual(self.of(ROWKEY), [])

    # 3
    def test_claimed_start_runs_nothing(self):
        self.cells = self.row_cells(code="c0de" * 8)
        rc, text = self.pt()
        self.assertNoRun()
        self.assertEqual(len(wakes()), 1)
        self.assertTrue(wakes()[0].startswith(f"PT start not run: {key_of()} ("), wakes())

    def test_row_that_differs_from_the_note_runs_nothing(self):
        for bad in ({"sha": SHA2}, {"result": "shadow"}, {"for_step": "deploy"}, {"repo": "senoff/other"}, {"cards": "XLI-5"},
                    {"expires": None}):
            for p in glob.glob(os.path.join(ds.STATE, "pt-*")):
                os.unlink(p)
            self.cells = self.row_cells(**bad)
            rc, text = self.pt()
            self.assertNoRun()
            self.assertEqual(len(wakes()), 1, bad)
            self.assertTrue(wakes()[0].startswith(f"PT start not run: {key_of()} ("), (bad, wakes()))

    def test_no_row_runs_nothing(self):
        self.row_status = 404
        rc, text = self.pt()
        self.assertNoRun()
        self.assertTrue(wakes()[0].startswith(f"PT start not run: {key_of()} ("), wakes())

    # 4
    def test_second_delivery_runs_nothing(self):
        self.assertEqual(self.pt()[0], 0)
        self.reset()
        self.marks.clear()
        self.pages = [[note(mid=777)]]  # the same key delivered again as another message
        rc, text = self.pt(mid=777)
        self.assertNoRun()
        self.assertEqual(wakes(), [])
        self.assertEqual(len(self.records()), 1)
        self.reset()
        rc, text = self.pt(mid=777)  # and again, as a fresh process would find the record on disk
        self.assertNoRun()

    # 5
    def test_sha_mismatch_runs_nothing(self):
        self.clear_fn = lambda body: self.cleared(cards=(CARD,), pr=PR, sha_=SHA2)
        rc, text = self.pt()
        self.assertEqual(rc, 1, text)
        self.assertIsNone(self.ran())
        self.assertEqual(self.record_files(), [], "a step record was written")
        self.assertEqual(self.marks, [], "the message stays new")
        self.assertEqual(len(wakes()), 1)
        self.assertTrue(wakes()[0].startswith(f"PT start not run: {key_of()} ("), wakes())

    # 6
    def test_expired_start_wakes_with_line(self):
        self.cells = self.row_cells(expires=iso(-60))
        rc, text = self.pt()
        self.assertEqual(self.of(CLEAR), [], "no clear for an expired start")
        self.assertIsNone(self.ran())
        self.assertEqual(self.marks, [])
        self.assertEqual(wakes(), [f"PT start expired: {key_of()}"])

    # 7
    def test_non_run_entry_runs_nothing(self):
        lst = [{"step": "merge", "kind": "helper", "pass_word": None, "minutes": 5}]
        self.clear_fn = lambda body: self.cleared(cards=(CARD,), pr=PR, lst=lst)
        rc, text = self.pt()
        self.assertIsNone(self.ran())
        self.assertEqual(self.record_files(), [])
        self.assertEqual(self.marks, [])

    # 7b: a failed clear on a PT start never falls back to the offline cache
    def _clear_fails(self, exc):
        lst = self.lst() + [{"step": "close", "kind": "run", "argv": [PY, self.child, self.out, "0", "CLOSED", ds.STATE],
                             "pass_word": None, "minutes": 5}]  # a close step needs no pr or sha offline
        ds._stepcmd_cache_put(WB, REPO, lst)
        self.pages = [[note(text=text_of("close", cards=("XLI-1",)))]]
        self.cells = self.row_cells("close", cards="XLI-1")

        def boom(body):
            raise exc
        self.clear_fn = boom
        rc, text = self.pt()
        self.assertEqual(rc, 3, text)
        self.assertIsNone(self.ran(), "the step ran")
        self.assertEqual(self.record_files(), [], "a step record was written")
        self.assertEqual(self.marks, [], "the message stays new")

    def test_clear_5xx_on_pt_start_returns_3_and_runs_nothing(self):
        self._clear_fails(ds.ApiError(503, {"code": "busy"}))

    def test_clear_timeout_on_pt_start_returns_3_and_runs_nothing(self):
        import socket
        self._clear_fails(socket.timeout("timed out"))

    # 8
    def test_nonzero_exit_wakes_and_stays_new(self):
        self.clear_fn = lambda body: self.cleared(cards=(CARD,), pr=PR, argv=self.cmd_argv(3, "STOP not green"))
        rc, text = self.pt()
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.marks, [])
        self.assertEqual(wakes(), [f"PT start ran, exit 2: {key_of()}"])

    # 9
    def test_not_exact_form_is_ignored(self):
        good = text_of()
        self.assertEqual(ds.pt_start_of(note(text=good))["key"], key_of())
        self.assertEqual(ds.pt_start_of(note(text=good))["card"], CARD)
        two = text_of(cards=("XLI-1", "XLI-2"))
        self.assertEqual(ds.pt_start_of(note(text=two))["card"], "XLI-1")
        bad = {
            "lane fill": f"start {CARD} merge\n{good}",
            "extra line": good + "\nnote: more",
            "short": "\n".join(good.split("\n")[:4]),
            "bad sha": text_of(sha="ab" * 19 + "AB"),
            "key mismatch": text_of(key=key_of(sha=SHA2)),
            "key step mismatch": text_of(key=key_of("deploy")),
            "close, plain key": text_of("close", key=key_of("merge")),
            "close, two cards": text_of("close", cards=("XLI-1", "XLI-2"), key=key_of("close", card="XLI-1")),
            "deploy, close key": text_of("deploy", key=key_of("close")),
            "bad card": good.replace("card: XLI-77", "card: xli-77"),
            "bad step": good.replace("step: merge", "step: Merge"),
            "bad repo": good.replace("repo: senoff/x-live", "repo: senoff"),
            "order": "\n".join([good.split("\n")[0], good.split("\n")[2], good.split("\n")[1]] + good.split("\n")[3:]),
        }
        for why, t in bad.items():
            self.assertIsNone(ds.pt_start_of(note(text=t)), why)
        self.assertIsNone(ds.pt_start_of({"message_id": 1}))
        self.assertIsNone(ds.pt_start_of(None))

    # 10
    def test_no_repo_folder_wakes(self):
        self.cells = self.row_cells()
        subprocess.run(["git", "-C", self.repo_dir, "remote", "set-url", "origin", "https://github.com/senoff/other.git"], check=True)
        rc, text = self.pt()
        self.assertIsNone(self.ran())
        self.assertEqual(self.of(CLEAR), [])
        self.assertEqual(wakes(), [f"PT start not run: {key_of()} (no folder for {REPO})"])

    def test_the_folder_named_for_the_repo_is_picked_first(self):
        other = self.mkrepo("a-copy", "git@github.com:senoff/x-live.git")
        rc, text = self.pt()
        self.assertEqual(rc, 0, text)
        self.assertEqual(os.path.realpath(self.ran()["cwd"]), self.repo_dir)
        self.assertNotEqual(self.repo_dir, other)

    # 11
    def test_step_without_pt_unchanged(self):
        self.use_git_folder()
        rc, text, saw = self.say(CARD, "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual([r["path"] for r in self.reqs], [CLEAR, ROWS])
        self.reset()
        fn = ds.command_table()["step"]
        self.assertEqual(self.run_cmd(lambda a: fn(a, pt=None), [CARD, "merge"])[0], 0)


class PtStartListen(ts.Base):
    """Card 1290b: the listeners. The plugin's loops run on the plugin copy test_status loads, with a fake inbox."""

    def setUp(self):
        super().setUp()
        self.agent = {"name": "web-app", "slug": "web-app", "workbook_id": WB}
        self.popens = []
        real = subprocess.Popen
        outer = self

        def Spy(argv, *a, **k):
            if isinstance(argv, list) and "pt-start" in argv:
                outer.popens.append((list(argv), k))  # the background child is only recorded, never started
                return None
            return real(argv, *a, **k)
        subprocess.Popen = Spy
        self.addCleanup(setattr, subprocess, "Popen", real)
        for k in ("fetch_page", "_sleep", "WAKE_GATHER_SECONDS", "WAKE_MIN_SECONDS", "_session_pid", "start_status_refresher",
                  "start_map_refresher", "start_outbox_sender", "start_files_receiver", "start_waits_sender",
                  "start_burn_hourly", "start_hello", "start_beat", "start_dds_week", "drop_spares", "hello_stop",
                  "listener_self_update_tick", "_take_listener_lock", "computer_cred", "computer_agent", "identity",
                  "main_root", "is_main_session", "main_marked", "_project_name", "_parent_alive"):
            if hasattr(ds, k):
                self.saved[k] = getattr(ds, k)
        ds.WAKE_GATHER_SECONDS, ds.WAKE_MIN_SECONDS = 0.1, 0.1
        for k in ("start_status_refresher", "start_map_refresher", "start_outbox_sender", "start_files_receiver",
                  "start_waits_sender", "start_burn_hourly", "start_dds_week", "drop_spares"):
            setattr(ds, k, lambda *a, **kw: None)
        ds.start_hello = lambda *a, **kw: None
        ds.start_beat = lambda *a, **kw: None
        ds.listener_self_update_tick = lambda s: None
        self.cursors = []
        self.pages = []

        class Stop(BaseException):
            pass
        self.Stop = Stop

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            self.cursors.append(cursor)
            if not self.pages:
                raise Stop()
            return self.pages.pop(0)
        ds.fetch_page = fetch
        ds._sleep = lambda sec, parent: None

    def listen(self, session="sess1"):
        err = io.StringIO()
        lines = []
        try:
            with redirect_stderr(err):
                rc = ds._listen_loop(self.agent, self.agent["slug"], session, None, project=self.folder)
        except self.Stop:
            rc = "stop"
        return rc, err.getvalue()

    # 12
    def test_listener_dispatches_and_does_not_wake(self):
        agent_msg = {"message_id": 902, "status": "new", "from_kind": "agent", "from": "friend"}
        self.pages = [([note(901), agent_msg], "2", False)]
        rc, err = self.listen()
        self.assertEqual(rc, 2, err)
        runs = [a for a, k in self.popens if "pt-start" in a]
        self.assertEqual(len(runs), 1, self.popens)
        argv = runs[0]
        self.assertEqual(argv[argv.index("pt-start"):], ["pt-start", "--folder", self.folder, "901"])
        k = [k for a, k in self.popens if "pt-start" in a][0]
        self.assertTrue(k.get("start_new_session"))
        self.assertFalse(k.get("shell"))
        st = ds.load_state(self.agent)
        self.assertIn("901", st["announced"])
        self.assertEqual(st["announced"].count("902"), 1)
        self.assertIn("read your inbox", err, "the agent's own message still wakes the session")

    def test_dispatch_passes_the_cursor_held_before_the_page(self):
        ds.save_state(self.agent, dict(ds.load_state(self.agent), cursor="7"))
        self.pages = [([note(901)], "8", False)]
        self.listen()
        argv = [a for a, k in self.popens if "pt-start" in a][0]
        self.assertEqual(argv[argv.index("pt-start"):], ["pt-start", "--folder", self.folder, "--after", "7", "901"])

    def test_the_lone_pt_note_wakes_nobody(self):
        self.pages = [([note(901)], "1", False)]
        rc, err = self.listen()
        self.assertEqual(rc, "stop", err)
        self.assertEqual(err.strip(), "")

    def test_only_exact_notes_are_dispatched(self):
        self.pages = [([note(901, from_kind="agent"), note(902, text="start XLI-1 merge\n" + text_of())], "2", False)]
        rc, err = self.listen()
        self.assertEqual([a for a, k in self.popens if "pt-start" in a], [])
        self.assertEqual(rc, 2)

    # 13
    def test_wake_file_wakes_session(self):
        ds._pt_wake(f"PT start expired: {key_of()}")
        self.pages = []
        rc, err = self.listen()
        self.assertEqual(rc, 2)
        self.assertIn(f"PT start expired: {key_of()}", err)
        self.assertEqual(wakes(), [])
        self.assertEqual(self.cursors, [], "the line goes out before the next read")

    def test_wake_file_with_a_printer_prints_and_goes_on(self):
        ds._pt_wake("PT start ran, exit 2: k")
        got = []
        try:
            ds._listen_loop(self.agent, "web-app", "sess1", got.append, project=self.folder)
        except self.Stop:
            pass
        self.assertIn("PT start ran, exit 2: k", got)
        self.assertEqual(wakes(), [])

    # 14
    def test_computer_listen_dispatches(self):
        ds.computer_cred = lambda: True
        ds.main_root = lambda p: None
        ds.is_main_session = lambda me: False
        ds.main_marked = lambda sid: False
        ds._project_name = lambda c: "p"
        ds._parent_alive = lambda p: True
        ds._session_pid = os.getpid
        ds._take_listener_lock = lambda s, sid: os.open(os.devnull, os.O_RDONLY)
        agent = {"slug": "folder-pt", "name": "pt", "workbook_id": WB, "computer": {}}
        ds.computer_agent = lambda p: agent
        ds.identity = lambda me=None, inp=None: type("I", (), {"mode": "folder", "folder": self.folder, "call": "call"})()
        self.pages = [([note(901)], "1", False)]
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                ds.computer_listen({"session_id": "sess1"}, self.folder, {"sid": "sess1"})
        except self.Stop:
            pass
        runs = [a for a, k in self.popens if "pt-start" in a]
        self.assertEqual(len(runs), 1, self.popens)
        self.assertEqual(runs[0][runs[0].index("pt-start"):], ["pt-start", "--folder", self.folder, "901"])
        self.assertIn("901", ds.load_state(agent)["announced"])
        self.assertEqual(err.getvalue().strip(), "")

    # 15
    def test_no_result_record_wakes_once(self):
        key = key_of()
        path = os.path.join(ds.STATE, "pt-start-" + hashlib.sha256(key.encode()).hexdigest()[:16] + ".json")
        old = time.time() - 4000
        ds.write_private(path, json.dumps({"key": key, "id": "501", "started": old, "expires": old + 600, "exit": None}))
        fresh = os.path.join(ds.STATE, "pt-start-" + hashlib.sha256(b"other").hexdigest()[:16] + ".json")
        ds.write_private(fresh, json.dumps({"key": "other", "id": "5", "started": time.time(), "expires": time.time() + 600, "exit": None}))
        ds.pt_start_check()
        self.assertEqual(wakes(), [f"PT start not run: {key} (no result)"])
        ds.pt_start_check()
        self.assertEqual(len(wakes()), 1, "told once")

    def test_old_records_are_swept(self):
        path = os.path.join(ds.STATE, "pt-start-" + hashlib.sha256(b"k").hexdigest()[:16] + ".json")
        ds.write_private(path, json.dumps({"key": "k", "id": "1", "started": time.time() - 8 * 86400, "expires": None, "exit": 0}))
        keep = os.path.join(ds.STATE, "pt-start-" + hashlib.sha256(b"j").hexdigest()[:16] + ".json")
        ds.write_private(keep, json.dumps({"key": "j", "id": "2", "started": time.time() - 86400, "expires": None, "exit": 0}))
        ds.pt_start_check()
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(keep))
        self.assertEqual(wakes(), [])


def _red_by_assertion(cls):
    """Red-first: a call that crashes because the feature is not built yet fails as an assertion, with the cause named."""
    def _callTestMethod(self, method):
        try:
            method()
        except (AssertionError, unittest.SkipTest):
            raise
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"not built yet: {type(e).__name__}: {e}") from e
    cls._callTestMethod = _callTestMethod
    return cls


for _c in list(globals().values()):
    if isinstance(_c, type) and issubclass(_c, unittest.TestCase) and _c.__module__ == __name__:
        _red_by_assertion(_c)


if __name__ == "__main__":
    unittest.main()
