#!/usr/bin/env python3
"""Offline tests for XLI-1231: the computer sign-in listener (computer_listen) backs off its idle poll and heartbeat
without delaying a wake. Plan: xli-1231-plan-v4 (sha256 72db8061...0f7c06), tests 1-9 (test 10 is the test_xli556.py edit).
- the poll holds 60 s (COMPUTER_LISTEN_WAIT 25 -> 60); not idle, a beat is asked at most every 30 s
- idle (600 s with no turn file touched, no page with items, since the listener started): a beat only every 100 s
- a re-beat on the very next poll after a beat that was not confirmed (no last_seen, an HTTP or network error)
- a wake held by WAKE_MIN_SECONDS (or an A/B window) is sent when due: the next poll waits no longer than that
- the bridge keeps its own 25 s hold (BRIDGE_LISTEN_WAIT) while COMPUTER_LISTEN_WAIT is 60
The inbox is faked at fetch_page and the clock is a fake one (a long poll with no mail moves it by its wait), so no real
waits and no network. Expected numbers are the plan's literals, never read from the module under test (except test 9 and
the first-page skip, which read the module defaults on purpose).
Run: python3 -I test/test_xli1231.py"""
import os
import sys
import time as _real_time
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_mausbot_start as ms  # noqa: E402  (its listener harness; its own tests are not run again here)
import test_mausbot_wake as mw  # noqa: E402  (the bridge harness)
import test_plugin as tp  # noqa: E402

ds = tp.ds
DEFAULT_WAIT = ds.COMPUTER_LISTEN_WAIT  # the module's own default, read at import (before any test patches it)
EPS = 1.5  # seconds of slack on a gap (request time, the 25 ms settle)


class _Clock:
    """ds.time as a fake: time() is `now`; everything else is the real time module's."""

    def __init__(self):
        self.now = _real_time.time()

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(_real_time, name)


class Poll:
    def __init__(self, t, wait, beat, timeout):
        self.t, self.wait, self.beat, self.timeout, self.mail = t, wait, beat, timeout, False


class World:
    """The fake inbox on the fake clock. `mail` is [(time offset from clock0, message id)]. A poll holds `wait` seconds
    (the clock moves by it) unless a mail rings first (the clock moves to the mail's time). `confirm(poll_no, poll)` says
    whether a beat is answered with last_seen; `fail(poll_no, poll)` may return an exception to raise instead of an
    answer; `on_poll(poll)` runs before each answer. After `limit` polls, or `until` seconds, it raises tp.Stop."""

    def __init__(self, clock, mail=(), limit=400, until=None, confirm=None, fail=None, on_poll=None):
        self.clock, self.limit = clock, limit
        self.until = None if until is None else clock.now + until
        self.mail = sorted((clock.now + dt, mid) for dt, mid in mail)
        self.confirm = confirm or (lambda n, p: True)
        self.fail = fail or (lambda n, p: None)
        self.on_poll = on_poll or (lambda p: None)
        self.polls = []

    def fetch_page(self, agent, key, cursor, wait, timeout=None, beat=None):
        p = Poll(self.clock.now, wait, beat is not None, timeout)
        self.polls.append(p)
        n = len(self.polls)
        if n > self.limit or (self.until is not None and self.clock.now > self.until):
            raise tp.Stop()
        self.on_poll(p)
        err = self.fail(n, p)
        if err is not None:
            raise err
        items = []
        end = self.clock.now + (wait or 0)
        if self.mail and self.mail[0][0] <= end:
            at, mid = self.mail.pop(0)
            self.clock.now = max(self.clock.now, at) + 0.025
            items = [ms.msg(mid)]
            p.mail = True
        else:
            self.clock.now = end
        if beat is not None and self.confirm(n, p):
            beat["last_seen"] = "2026-12-21T12:00:00Z"
        c = int(cursor or 0)
        return items, str(c + (1 if items else 0)), False

    def asked(self, since=None):
        return [p for p in self.polls if p.beat and (since is None or p.t >= since)]


class Listen(ms.StartBase):
    """computer_listen in a plain (non-bot) folder on the fake clock."""

    def setUp(self):
        super().setUp()
        self.clock = _Clock()
        self.addCleanup(setattr, ds, "time", ds.time)
        ds.time = self.clock
        self.addCleanup(setattr, ds, "ab_off_until", ds.ab_off_until)
        ds.ab_off_until = lambda s, at=None: None
        for k in ("POLL_BEAT_MIN_SECONDS", "WAKE_MIN_SECONDS", "COMPUTER_LISTEN_WAIT"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.POLL_BEAT_MIN_SECONDS = 30  # the plan's number, whatever an earlier test left
        ds.WAKE_MIN_SECONDS = 30
        # the module's own hold (test_mausbot_start's setUp set a tiny one for its own sake)
        ds.COMPUTER_LISTEN_WAIT = DEFAULT_WAIT
        self.folder = self.plain
        self.start_in(self.folder)
        self.t0 = self.clock.now

    def run_listener(self, world, event="Stop"):
        ds.fetch_page = world.fetch_page
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with redirect_stderr(err):
            try:
                rc = ds.computer_listen(self.inp(self.folder, event), self.folder,
                                        ds.this_session({"session_id": ms.SID}))
            except tp.Stop:
                rc = "stopped"
        return rc

    def turn_file(self, part="", sid=None, at=None):
        path = ds._turn_path(sid or ms.SID, part)
        with open(path, "w") as f:
            f.write("1")
        t = self.clock.now if at is None else at
        os.utime(path, (t, t))
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        return path

    def gaps(self, polls):
        return [round(b.t - a.t, 1) for a, b in zip(polls, polls[1:])]


class Holds(Listen):
    # 1. the poll asks for wait=60; not idle, a beat is asked at most every 30 s
    def test_the_poll_asks_for_a_60_second_hold_and_not_idle_beats_at_most_every_30_seconds(self):
        w = World(self.clock, limit=12)
        self.assertEqual(self.run_listener(w), "stopped")
        held = [p for p in w.polls[1:11]]
        self.assertEqual([p.wait for p in held], [60] * 10, "every idle poll after the first holds 60 s")
        self.assertEqual([p.timeout for p in held], [80] * 10)  # wait + 20, as before
        asked = w.asked()
        self.assertGreaterEqual(len(asked), 3)
        for a, b in zip(asked, asked[1:]):
            self.assertGreaterEqual(b.t - a.t, 30 - EPS, "a beat is never asked more often than every 30 s")
        # not idle (the first 600 s): every 60 s poll is past the 30 s gap, so every poll beats
        early = [p for p in w.polls[2:] if p.t - self.t0 < 590]  # polls[1] is the page-through-free second read at once
        self.assertTrue(early and all(p.beat for p in early), self.gaps(w.polls))

    # 2. after 600 s with no activity and no items a beat is asked only when 100 s or more have passed
    def test_after_600_idle_seconds_a_beat_is_asked_only_every_100_seconds(self):
        self.turn_file(at=self.t0 - 5000)  # an old turn: idle counts from the listener start
        w = World(self.clock, until=1400)
        self.run_listener(w)
        idle = [p for p in w.polls if p.t - self.t0 >= 600 + EPS]
        asked = [p for p in idle if p.beat]
        self.assertGreaterEqual(len(asked), 4, "the idle loop still beats")
        for a, b in zip(asked, asked[1:]):
            self.assertGreaterEqual(b.t - a.t, 100 - EPS, f"idle beats: gaps {self.gaps(asked)}")
            self.assertLessEqual(b.t - a.t, 125 + EPS, "and no slower than every second 60 s poll")
        self.assertLess(len(asked), len(idle), "polls in between ask no beat")

    # 3. any activity resets to fast at once
    def idle_then(self, reset, expect_fast, mail=()):
        """Runs idle; at the first beat-asking idle poll after 650 s `reset(world)` runs; True when the NEXT poll beats."""
        state = {"done": False, "next": None, "armed": False}

        def on_poll(p):
            if state["done"] and state["next"] is None:
                state["next"] = p
            if not state["done"] and p.beat and p.t - self.t0 >= 650:
                state["done"] = True
                before = [q for q in w.polls if q.beat]
                self.assertGreaterEqual(before[-1].t - before[-2].t, 100 - EPS,
                                        "idle was never reached: the beat pace was still fast before the reset")
                reset()

        w = self.world = World(self.clock, until=1500, on_poll=on_poll, mail=mail)
        self.turn_file(at=self.t0 - 5000)
        self.run_listener(w)
        self.assertTrue(state["done"] and state["next"] is not None, "the loop never got idle")
        self.assertEqual(state["next"].beat, expect_fast, self.gaps(w.polls))
        return w

    def test_an_idle_loop_with_no_activity_keeps_the_slow_beat_pace(self):
        # the control: nothing resets, the poll after an idle beat asks none (60 s < 100 s)
        self.idle_then(lambda: None, expect_fast=False)

    def test_a_newer_turn_file_of_this_session_resets_to_fast_at_once(self):
        self.idle_then(lambda: self.turn_file(), expect_fast=True)

    def test_a_newer_turn_tools_file_of_this_session_resets_to_fast_at_once(self):
        self.idle_then(lambda: self.turn_file(".tools"), expect_fast=True)

    def test_another_sessions_turn_files_do_not_count(self):
        self.idle_then(lambda: (self.turn_file(sid="some-other-session"), self.turn_file(".tools", sid="some-other-session")),
                       expect_fast=False)

    def test_a_page_with_items_resets_to_fast(self):
        ds.ab_off_until = lambda s, at=None: self.clock.now + 100000  # the mail is held, the listener keeps running
        # a mail rings the held poll of the first idle beat after 650 s, at its end: a page with items
        self.idle_then(lambda: self.world.mail.append((self.clock.now + 59, 999)), expect_fast=True)

    def test_a_new_listener_starts_fast(self):
        w = World(self.clock, until=900)
        self.turn_file(at=self.t0 - 5000)
        self.run_listener(w)  # runs well past 600 s idle
        self.assertGreater(self.clock.now - self.t0, 700)
        w2 = World(self.clock, until=330)
        self.run_listener(w2)
        polls = w2.polls[2:]
        self.assertTrue(all(p.beat for p in polls), f"a fresh listener is not idle: {self.gaps(w2.polls)}")

    # 4. missing turn files: idle runs from the listener start, nothing crashes
    def test_with_no_turn_files_idle_runs_from_the_listener_start(self):
        for part in ("", ".tools"):
            self.assertFalse(os.path.exists(ds._turn_path(ms.SID, part)))
        w = World(self.clock, until=1400)
        self.assertEqual(self.run_listener(w), "stopped")
        early = [p for p in w.polls[2:] if p.t - self.t0 < 590]
        late_asked = [p for p in w.polls if p.t - self.t0 >= 600 + EPS and p.beat]
        self.assertTrue(all(p.beat for p in early), "before 600 s from the start: fast")
        for a, b in zip(late_asked, late_asked[1:]):
            self.assertGreaterEqual(b.t - a.t, 100 - EPS)


class Rebeat(Listen):
    def rebeat(self, make_failure):
        """From 650 s on, the first beat asked gets `make_failure` (None: asked, answered with no last_seen); the poll
        after it must ask a beat again."""
        hit = {}

        def confirm(n, p):
            if p.beat and p.t - self.t0 >= 650 and "first" not in hit:
                hit["first"] = p
                return False
            return True

        def fail(n, p):
            if make_failure is not None and p.beat and p.t - self.t0 >= 650 and "first" not in hit:
                hit["first"] = p
                return make_failure()
            return None
        w = World(self.clock, until=1400, confirm=confirm, fail=fail)
        self.turn_file(at=self.t0 - 5000)
        self.run_listener(w)
        first = hit.get("first")
        self.assertIsNotNone(first, "no beat was asked after 650 s")
        after = w.polls[w.polls.index(first) + 1]
        self.assertTrue(after.beat, "the poll right after an unconfirmed beat asks again")

    def test_a_beat_answered_with_no_last_seen_is_asked_again_on_the_next_poll(self):
        self.rebeat(None)

    def test_a_beat_that_failed_with_an_http_error_is_asked_again_on_the_next_poll(self):
        self.rebeat(lambda: ds.ApiError(503, {"error": "busy"}))

    def test_a_beat_that_failed_with_a_network_error_is_asked_again_on_the_next_poll(self):
        self.rebeat(lambda: urllib.error.URLError("down"))

    def test_a_confirmed_beat_is_not_asked_again_at_once_while_idle(self):
        # the other side of the re-beat: an answer WITH last_seen keeps the slow pace
        w = World(self.clock, until=1400)
        self.turn_file(at=self.t0 - 5000)
        self.run_listener(w)
        late = [p for p in w.polls if p.t - self.t0 >= 700]
        for a, b in zip(late, late[1:]):
            self.assertFalse(a.beat and b.beat, "two beats in a row though the first was confirmed")


class WakeDue(Listen):
    def held_after_wake(self, mail_after, *, hold=None):
        """The last wake was `1 s` ago; new mail arrives `mail_after` s after the wake. Returns (rc, world, wake_at)."""
        wake_at = self.clock.now - 1
        agent = self.agent
        st = ds.load_state(agent)
        st["last_wake"] = wake_at
        ds.save_state(agent, st)
        w = World(self.clock, mail=[(mail_after - 1, 777)], limit=15)
        if hold:
            hold(w)
        rc = self.run_listener(w)
        return rc, w, wake_at

    def poll_after_mail(self, w):
        """The poll that follows the one whose answer brought the mail (None would fail the test below)."""
        i = next(i for i, p in enumerate(w.polls) if p.mail)
        self.assertLess(i + 1, len(w.polls), "no poll after the mail's poll")
        return w.polls[i + 1]

    def test_new_mail_5_seconds_after_a_wake_wakes_at_30_seconds_not_60(self):
        rc, w, wake_at = self.held_after_wake(5)
        self.assertEqual(rc, 2)
        woke = self.clock.now
        self.assertLessEqual(woke - wake_at, 31 + EPS, "the held wake goes out when due, no later")
        self.assertGreaterEqual(woke - wake_at, 30 - EPS)
        # the poll that carried the mail is followed by one that waits for the due time (at most 25 s)
        self.assertLessEqual(self.poll_after_mail(w).wait, 25 + EPS)

    def test_new_mail_10_seconds_after_a_wake_gets_a_poll_that_waits_only_until_the_wake_is_due(self):
        rc, w, wake_at = self.held_after_wake(10)
        self.assertEqual(rc, 2)
        self.assertLessEqual(self.poll_after_mail(w).wait, 20 + EPS)
        self.assertLessEqual(self.clock.now - wake_at, 31 + EPS)

    def test_a_window_ending_in_10_seconds_gets_a_poll_that_waits_only_until_it_ends(self):
        end = self.clock.now + 12
        ds.ab_off_until = lambda s, at=None: end if self.clock.now < end else None
        w = World(self.clock, mail=[(2, 888)], limit=15)
        ds.WAKE_MIN_SECONDS = 0
        rc = self.run_listener(w)
        self.assertEqual(rc, 2)
        self.assertLessEqual(self.poll_after_mail(w).wait, 10 + EPS, "the A/B window ends in ~10 s: the next poll waits no longer")
        self.assertLessEqual(self.clock.now - end, 1 + EPS, "the held wake goes out when the window ends")


class Unchanged(Listen):
    # 7. a message on an idle loop wakes on the poll that brings it
    def test_a_message_on_an_idle_loop_wakes_on_the_poll_that_brings_it(self):
        ds.WAKE_MIN_SECONDS = 0
        self.turn_file(at=self.t0 - 5000)
        w = World(self.clock, mail=[(900, 4242)], until=1500)
        rc = self.run_listener(w)
        self.assertEqual(rc, 2)
        self.assertLessEqual(self.clock.now - (self.t0 + 900), 1 + EPS, "woke at the mail's time: no extra delay")
        self.assertEqual(ds.load_state(self.agent)["announced"], ["4242"])

    # 8. the person's main session and the bot's first-page skip
    def test_the_persons_main_session_never_polls(self):
        self.addCleanup(setattr, ds, "is_main_session", ds.is_main_session)
        ds.is_main_session = lambda me: True
        w = World(self.clock, limit=5)
        self.assertEqual(self.run_listener(w), 0)
        self.assertEqual(w.polls, [])


class BotFirstPage(ms.StartBase):
    def test_the_bots_first_page_is_skipped_and_the_next_poll_holds_the_full_wait(self):
        for k in ("COMPUTER_LISTEN_WAIT", "WAKE_MIN_SECONDS"):
            self.addCleanup(setattr, ds, k, getattr(ds, k))
        ds.COMPUTER_LISTEN_WAIT = DEFAULT_WAIT
        self.start_in(self.bot)
        inbox = ms.Inbox([[ms.msg(1)], [], []])
        rc, _err = self.listen(self.bot, "SessionStart", inbox)
        self.assertGreaterEqual(len(inbox.waits), 2, f"the first page was not skipped (rc {rc})")
        self.assertEqual(inbox.waits[0], 0)
        self.assertEqual(inbox.waits[1], ds.COMPUTER_LISTEN_WAIT, "no short cap on the skipped page's next poll")


class BridgeKeepsItsHold(mw.BridgeBase):
    """9. _bridge_hold asks wait=25, timeout=45 from the module defaults, while the computer listener's hold is 60."""

    def test_the_bridge_polls_with_25_and_45_seconds_from_the_module_defaults(self):
        for k in ("COMPUTER_LISTEN_WAIT", "BRIDGE_LISTEN_WAIT"):  # the module defaults, as imported (BridgeBase set tiny ones)
            if k in self.keep:
                setattr(ds, k, self.keep[k])
        if "BRIDGE_LISTEN_WAIT" not in self.keep and hasattr(ds, "BRIDGE_LISTEN_WAIT"):
            self.addCleanup(setattr, ds, "BRIDGE_LISTEN_WAIT", ds.BRIDGE_LISTEN_WAIT)
            del ds.BRIDGE_LISTEN_WAIT
        calls = []

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            calls.append((wait, timeout))
            if len(calls) > 2:
                raise tp.Stop()
            return [], str(cursor or 0), False
        ds.WAKE_MIN_SECONDS = 0
        srv = self.mausbot()
        os.environ["OPENMAUSBOT_URL"] = srv.url
        ds.fetch_page = fetch
        import io
        from contextlib import redirect_stderr, redirect_stdout
        with mw.loopback_only(), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            try:
                ds.cmd_mausbot_bridge([self.folder])
            except tp.Stop:
                pass
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(calls[:2], [(25, 45), (25, 45)])


if __name__ == "__main__":
    unittest.main()
