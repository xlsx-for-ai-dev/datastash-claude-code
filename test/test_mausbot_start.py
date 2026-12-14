#!/usr/bin/env python3
"""Offline tests for XLI-1048 (XLI-652 P5): no startup turn and no timer in a bot.
In a MausBot bot folder (bot_here(project) is not None) the listener the SessionStart hook starts skips its first inbox
page once per process: nothing is announced and no last_wake is set, so the bot gets no extra turn at start (the session
start check already counted those messages). The Stop and Notification listeners never skip; a crash retry inside the
same process does not skip again; a fresh (resumed) process skips once. On the computer sign-in start_dds_week (the
morning-update timer) is never reached. Outside a bot nothing changes.
The bots.json harness is test_mausbot_bot.py's (a temp OMB_DATA_DIR); the inbox is faked at fetch_page, as in
test_mausbot_wake.py. No network, no MausBot call, no real waits.
Run: python3 -I test/test_mausbot_start.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_plugin as tp  # noqa: E402  (only its harness: its own tests are not run again here)

ds = tp.ds
WID = "0d0d0d0d-1111-4222-8333-444444444444"
BOT_ID = "d1d2d3d4-0000-4000-8000-0000000000d1"
THREAD_ID = "e1e2e3e4-0000-4000-8000-0000000000e1"
SID = "sess-1048-aaaa-bbbb"


class Crash(Exception):
    """A fault the listener does not know (cmd_listen's crash retry starts it over)."""


class Inbox:
    """The folder agent's inbox, faked at fetch_page: each poll takes the next entry of `script` (a list of messages, or
    an exception to raise); past the script it raises tp.Stop, which ends the run. Records each poll's wait."""

    def __init__(self, script):
        self.script, self.waits = list(script), []

    def fetch_page(self, agent, key, cursor, wait, timeout=None, beat=None):
        self.waits.append(wait)
        if not self.script:
            raise tp.Stop()
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        n = int(cursor or 0)
        return step, str(n + 1), False


def msg(mid):
    return {"message_id": mid, "status": "new", "from_kind": "agent", "from": "peer-desk", "body": "hi", "subject": "hi"}


class StartBase(tp.Base):
    def setUp(self):
        super().setUp()
        names = ("computer_cred", "computer_workbook", "start_status_refresher", "start_outbox_sender", "start_dds_week",
                 "COMPUTER_LISTEN_WAIT", "WAKE_MIN_SECONDS", "CRASH_BACKOFF_START")
        keep = {k: getattr(ds, k) for k in names}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in keep.items()])
        saved = os.environ.get("OMB_DATA_DIR")
        self.addCleanup(lambda: os.environ.pop("OMB_DATA_DIR", None) if saved is None
                        else os.environ.__setitem__("OMB_DATA_DIR", saved))
        self.fresh_process()
        self.addCleanup(self.fresh_process)
        ds._FOLDER_KEYS.clear()
        self.addCleanup(ds._FOLDER_KEYS.clear)
        ds.computer_cred = lambda: True
        ds.computer_workbook = lambda call: WID
        ds.start_status_refresher = lambda *a, **k: None  # no thread
        ds.start_outbox_sender = lambda *a, **k: None
        self.timers = []
        ds.start_dds_week = lambda *a, **k: self.timers.append(a)
        ds.COMPUTER_LISTEN_WAIT = 0.01  # never a real long poll
        ds.WAKE_MIN_SECONDS = 0
        ds.CRASH_BACKOFF_START = 0.01
        ds._session_pid = lambda: None  # no Claude Code process above the listener: nothing is signalled or waited on
        ds._sleep = lambda seconds, parent=None: None
        self.omb = os.path.realpath(harness.tmpdir(self, prefix="omb-data-"))
        os.environ["OMB_DATA_DIR"] = self.omb
        self.bot = os.path.realpath(harness.tmpdir(self, prefix="shop-bot-"))
        self.plain = os.path.realpath(harness.tmpdir(self, prefix="plain-folder-"))
        with open(os.path.join(self.omb, "bots.json"), "w") as f:
            json.dump([{"id": BOT_ID, "name": "Shop bot", "threadId": THREAD_ID, "cwd": self.bot}], f)

    @staticmethod
    def fresh_process():
        """A new listener process: nothing skipped in it yet (the plan's once-per-process flag; none at the base)."""
        quiet = getattr(ds, "_BOT_START_QUIET", None)
        if isinstance(quiet, list):
            quiet.clear()

    def start_in(self, folder):
        """The test's Claude Code session SID starts in folder; its folder agent's inbox state is empty."""
        self.session_in(folder, SID)
        ds._FOLDER_KEYS.clear()
        self.agent = dict(ds.computer_agent(folder), workbook_id=WID)
        ds.save_state(self.agent, {"sig": f"{WID}|", "cursor": None, "new": [], "announced": []})
        return self.agent

    def inp(self, folder, event):
        return {"session_id": SID, "cwd": folder, "hook_event_name": event}

    def listen(self, folder, event, inbox):
        """One listener (computer_listen) started by the hook `event` in folder. (rc, stderr); rc "stopped" when the
        fake inbox ran out with no wake."""
        ds.fetch_page = inbox.fetch_page
        err = io.StringIO()
        with redirect_stderr(err):
            try:
                rc = ds.computer_listen(self.inp(folder, event), folder, ds.this_session({"session_id": SID}))
            except tp.Stop:
                rc = "stopped"
        return rc, err.getvalue()

    def hook_listen(self, folder, event, inbox):
        """`datastash listen` as the hook runs it (cmd_listen: its crash retry, then _listen_start). (rc, stderr)."""
        ds.fetch_page = inbox.fetch_page
        ds.hook_input = lambda: self.inp(folder, event)
        err = io.StringIO()
        with redirect_stderr(err):
            try:
                rc = ds.cmd_listen([])
            except tp.Stop:
                rc = "stopped"
        return rc, err.getvalue()

    def state(self):
        return ds.load_state(self.agent)

    def assert_woke(self, rc, ids, why):
        self.assertEqual(rc, 2, f"{why}: the listener did not wake the session")
        self.assertEqual(self.state()["announced"], ids, why)
        self.assertTrue(self.state().get("last_wake"), f"{why}: no last_wake recorded")

    def assert_quiet(self, rc, why):
        self.assertNotEqual(rc, 2, f"{why}: the bot's session start woke the session (a startup turn)")
        self.assertEqual(self.state()["announced"], [], f"{why}: the skipped page was marked announced")
        self.assertFalse(self.state().get("last_wake"), f"{why}: the skipped page set last_wake")


class BotStart(StartBase):
    # -- the card's dod line first
    def test_a_bot_session_start_shows_no_startup_turn_and_sets_no_timer(self):
        """a bot session start shows no startup turn and sets no timer"""
        self.start_in(self.bot)
        self.assertIsNotNone(ds.bot_here(self.bot), "the test's bot folder is not a bot folder")
        inbox = Inbox([[msg(11)]])  # the first page: a message the session start check already counted
        rc, err = self.hook_listen(self.bot, "SessionStart", inbox)
        self.assert_quiet(rc, "SessionStart in a bot folder")
        self.assertEqual(err, "", "a wake line was printed at the bot's session start")
        self.assertEqual(self.state()["new"], ["11"], "the skipped message was dropped (it must stay for a later wake)")
        self.assertEqual(len(inbox.waits), 2, "the listener did not poll again after the skipped first page")
        self.assertEqual(self.timers, [], "start_dds_week (the morning-update timer) ran on the computer sign-in")

    def test_in_bot_mode_a_message_that_arrives_during_a_turn_wakes_the_listener_started_at_stop(self):
        """in bot mode a message that arrives during a turn wakes the listener started at Stop"""
        for n, event in ((21, "Stop"), (22, "Notification")):
            with self.subTest(event=event):
                self.fresh_process()  # each hook starts its own listener process
                self.start_in(self.bot)
                rc, err = self.listen(self.bot, event, Inbox([[msg(n)]]))
                self.assert_woke(rc, [str(n)], f"{event} listener in a bot folder")
                self.assertIn("1 new", err)

    def test_a_crash_retry_does_not_skip_again_a_resumed_process_skips_once(self):
        """a crash retry does not skip again; a resumed process skips once"""
        self.assertIsInstance(getattr(ds, "_BOT_START_QUIET", None), list,
                              "no once-per-process quiet-start flag (_BOT_START_QUIET) in computer_listen's module")
        self.start_in(self.bot)
        # first page skipped; the next poll crashes; cmd_listen starts the listener over in the same process, and that
        # start (still the SessionStart hook's) does not skip: the message the skip left unannounced wakes it
        inbox = Inbox([[msg(31)], Crash("boom"), [], []])
        rc, _err = self.hook_listen(self.bot, "SessionStart", inbox)
        self.assert_woke(rc, ["31"], "the crash retry")
        self.assertEqual(len(inbox.waits), 3, "the retry skipped its first page again (or the first start never skipped)")
        # MausBot resumes the same session id in a fresh process: its SessionStart listener skips once again
        self.fresh_process()
        self.start_in(self.bot)
        rc, _err = self.listen(self.bot, "SessionStart", Inbox([[msg(32)]]))
        self.assert_quiet(rc, "the resumed process's session start")


class OutsideABot(StartBase):
    def test_outside_a_bot_the_session_start_listener_wakes_as_today(self):
        """outside a bot the session start listener wakes as today"""
        self.start_in(self.plain)
        self.assertIsNone(ds.bot_here(self.plain))
        inbox = Inbox([[msg(41)]])
        rc, err = self.hook_listen(self.plain, "SessionStart", inbox)
        self.assert_woke(rc, ["41"], "SessionStart outside a bot")
        self.assertEqual(len(inbox.waits), 1)
        self.assertIn("1 new", err)
        self.assertEqual(self.timers, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
