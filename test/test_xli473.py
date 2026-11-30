#!/usr/bin/env python3
"""Offline tests for XLI-473 (plugin 1.0.77): a quiet idle listener.
1. The listener's inbox poll waits 60 s and its MAIN poll carries beat=1 and the folder name its status rows carry (the
   agent's linked folder); a page-through read (the page before answered more) never does, and a poll asks for a beat at
   most every POLL_BEAT_MIN_SECONDS.
2. While datastash confirms the poll beat (its answer carries last_seen), the separate 10-minute heartbeat is not sent.
   It is still sent as the fallback: an older datastash (no last_seen), a beat datastash stops confirming, a private
   agent sends neither.
3. An agent's listener re-reads the status list only on a change (items in a poll, the listener's start after a wake), on
   the person's typed status phrase here (a local poke), or every 10 minutes, instead of every minute; the person's own
   listener keeps every minute. The person's fast answer from an older copy waits for the poked read, so it is as fresh
   as before; with no listener here it answers at once from the copy, as before.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli473.py"""
import json
import os
import sys
import threading
import time
import unittest
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_plugin as tp  # noqa: E402

AGENT, Stop, ds = tp.AGENT, tp.Stop, tp.ds


class Base(tp.Xli374):
    """Xli374's setup (a throwaway agent folder, an offline net), without running its own tests again here."""


for _n in dir(tp.Xli374):
    if _n.startswith("test"):
        setattr(Base, _n, None)


def query(path):
    return dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else {}


class PollQuery(Base):
    """fetch_page itself: what goes out and what comes back."""

    def setUp(self):
        super().setUp()
        self.saved["api_json"] = ds.api_json
        self.sent = []
        self.answer = {"messages": [], "cursor": "5", "more": False}
        ds.api_json = lambda method, path, key, body=None, timeout=40: self.sent.append((method, path, timeout)) or dict(self.answer)

    def test_the_wait_is_60_seconds(self):
        self.assertEqual(ds.WAIT_SECONDS, 60)
        ds.fetch_page(AGENT, "ldgr_ag_test", "4", ds.WAIT_SECONDS)
        _m, path, timeout = self.sent[0]
        self.assertEqual(query(path)["wait"], "60")
        self.assertEqual(timeout, 80)  # the client waits longer than the server's longest answer

    def test_a_beat_poll_sends_beat_and_the_project_and_reads_last_seen(self):
        self.answer["last_seen"] = "2026-11-30T12:00:00.000Z"
        b = {"project": "web-app"}
        ds.fetch_page(AGENT, "ldgr_ag_test", "4", 60, beat=b)
        q = query(self.sent[0][1])
        self.assertEqual((q["beat"], q["project"], q["wait"], q["after"]), ("1", "web-app", "60", "4"))
        self.assertEqual(b["last_seen"], "2026-11-30T12:00:00.000Z")

    def test_a_poll_without_beat_sends_neither_and_an_old_server_answer_sets_nothing(self):
        ds.fetch_page(AGENT, "ldgr_ag_test", "4", 60)
        q = query(self.sent[0][1])
        self.assertNotIn("beat", q)
        self.assertNotIn("project", q)
        b = {"project": "web-app"}
        ds.fetch_page(AGENT, "ldgr_ag_test", "4", 60, beat=b)  # an older datastash: no last_seen in its answer
        self.assertNotIn("last_seen", b)

    def test_the_fallback_agent_beats_with_no_project(self):
        b = {"project": None}
        ds.fetch_page(AGENT, "ldgr_ag_test", None, 0, beat=b)
        q = query(self.sent[0][1])
        self.assertEqual(q["beat"], "1")
        self.assertNotIn("project", q)

    def test_the_person_watch_never_beats(self):
        person = {"name": "person", "slug": ds.PERSON_SLUG, "workbook_id": "wb1"}
        self.answer = {"items": [], "cursor": "5", "more": False}
        ds.fetch_page(person, "dsat_x", None, 60, beat={"project": "x"})
        self.assertNotIn("beat", query(self.sent[0][1]))


class ListenerBeat(Base):
    """The listener loop: which polls beat, and when the separate heartbeat goes."""

    def setUp(self):
        super().setUp()
        for k in ("POLL_BEAT_MIN_SECONDS", "POLL_BEAT_COVERS_SECONDS", "POLL_BEAT_GRACE_SECONDS"):
            self.saved[k] = getattr(ds, k)
        self.beats = []
        ds.send_beat = lambda agent, key, project: self.beats.append(project)
        ds.resolve = lambda p, me=None: (dict(AGENT, projects=[self.proj]), [])
        ds._sleep = lambda sec, parent: time.sleep(0.01)

    def run_polls(self, answer, seconds=0.5):
        """Polls for `seconds`; answer(i, beat) gives (items, cursor, more) and may confirm the beat."""
        polls = []
        t0 = time.time()

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            if time.time() - t0 > seconds:
                raise Stop()
            out = answer(len(polls), beat)
            polls.append((wait, None if beat is None else dict(beat)))
            time.sleep(0.01)
            return out
        ds.fetch_page = fetch
        with self.assertRaises(Stop):
            self.listen()
        return polls

    def test_the_main_poll_beats_with_the_folder_name_and_page_through_reads_never(self):
        ds.POLL_BEAT_MIN_SECONDS = 0

        def answer(i, beat):
            if beat is not None:
                beat["last_seen"] = "now"
            return [], str(i), i % 3 != 2  # two page-through pages, then the main poll again
        polls = self.run_polls(answer, seconds=0.3)
        self.assertGreater(len(polls), 6)
        for i, (_wait, beat) in enumerate(polls):
            if i == 0 or i % 3 == 0:  # the first read, and every read after a page that ended the walk
                self.assertEqual(beat, {"project": os.path.basename(self.proj), "last_seen": "now"}, i)
            else:
                self.assertIsNone(beat, i)  # a page-through read
        self.assertEqual(polls[0][0], 0)  # catching up first, as before

    def test_a_subfolder_session_beats_with_its_linked_folder_name(self):
        ds.POLL_BEAT_MIN_SECONDS = 0
        sub = os.path.join(self.proj, "src", "deep")
        os.makedirs(sub, exist_ok=True)
        ds.hook_input = lambda: {"session_id": "s374", "cwd": sub}
        ds.BEAT_SECONDS = 0.02
        ds.POLL_BEAT_GRACE_SECONDS = 0
        polls = self.run_polls(lambda i, beat: ([], str(i), False), seconds=0.3)  # an older datastash: fallback beats
        self.assertEqual({b["project"] for _w, b in polls if b}, {os.path.basename(self.proj)})
        self.assertTrue(self.beats)
        self.assertEqual({ds._project_name(p) for p in self.beats}, {os.path.basename(self.proj)})

    def test_a_beat_is_asked_at_most_every_30_seconds(self):
        self.assertEqual(ds.POLL_BEAT_MIN_SECONDS, 30)
        polls = self.run_polls(lambda i, beat: ([], str(i), False), seconds=0.3)
        self.assertGreater(len(polls), 5)
        self.assertEqual(sum(1 for _w, b in polls if b is not None), 1)

    def test_no_separate_heartbeat_while_the_polls_are_the_beat(self):
        ds.POLL_BEAT_MIN_SECONDS = 0
        ds.BEAT_SECONDS = 0.02  # the old pace would have beaten about 40 times in this run

        def answer(i, beat):
            if beat is not None:
                beat["last_seen"] = "2026-11-30T12:00:00.000Z"
            return [], str(i), False
        polls = self.run_polls(answer, seconds=0.8)
        self.assertGreater(len(polls), 10)
        self.assertEqual(self.beats, [])

    def test_an_old_server_keeps_the_separate_heartbeat(self):
        ds.POLL_BEAT_MIN_SECONDS = 0
        ds.BEAT_SECONDS = 0.05
        polls = self.run_polls(lambda i, beat: ([], str(i), False), seconds=0.6)  # never a last_seen
        self.assertTrue(any(b is not None for _w, b in polls))  # beat=1 is still asked (an old server ignores it)
        self.assertGreaterEqual(len(self.beats), 4)
        self.assertEqual(set(self.beats), {self.proj})

    def test_the_fallback_heartbeat_comes_back_when_datastash_stops_confirming(self):
        ds.POLL_BEAT_MIN_SECONDS = 0
        ds.BEAT_SECONDS = 0.02
        ds.POLL_BEAT_COVERS_SECONDS = 0.15
        stop_at = []

        def answer(i, beat):
            if beat is not None and not stop_at:
                beat["last_seen"] = "x"
            return [], str(i), False
        t0 = time.time()
        threading.Timer(0.4, lambda: stop_at.append(time.time() - t0)).start()
        self.run_polls(answer, seconds=1.0)
        self.assertTrue(self.beats)  # a braked beat (or a server going back) brings the fallback back

    def test_a_private_agent_beats_neither_way(self):
        ds.POLL_BEAT_MIN_SECONDS = 0
        ds.BEAT_SECONDS = 0.02
        self.saved["shares_from"] = ds.shares_from
        ds.shares_from = lambda agent: False
        polls = self.run_polls(lambda i, beat: ([], str(i), False), seconds=0.3)
        self.assertTrue(polls)
        self.assertTrue(all(b is None for _w, b in polls))
        self.assertEqual(self.beats, [])

    def test_the_heartbeat_loop_waits_for_the_first_poll_beat_then_stays_quiet(self):
        waits = []

        class Ev:
            def wait(self, sec):
                waits.append(sec)
                return len(waits) >= 3
        live = {"key": "ldgr_ag_test"}
        ds.send_beat = lambda *a: self.fail("a separate beat while the polls are the beat")
        real = ds.time.time
        live["poll_beat"] = real()
        ds._beat_loop(AGENT, self.proj, live, Ev())
        self.assertEqual(waits, [ds.POLL_BEAT_COVERS_SECONDS] * 3)
        waits.clear()
        sent = []
        ds.send_beat = lambda *a: sent.append(a)
        ds._beat_loop(AGENT, self.proj, {"key": "ldgr_ag_test"}, Ev())  # no poll beat: grace once, then the beat
        self.assertEqual(waits[0], ds.POLL_BEAT_GRACE_SECONDS)
        self.assertEqual(len(sent), 2)
        self.assertEqual(waits[1:], [ds.BEAT_SECONDS, ds.BEAT_SECONDS])


class StatusReads(Base):
    """The status refresher's pace and the person's fast answer."""

    WB = "wb1"

    def setUp(self):
        super().setUp()
        for k in ("STATUS_REFRESH_SECONDS", "STATUS_IDLE_REFRESH_SECONDS", "STATUS_POKE_CHECK_SECONDS", "keep_state",
                  "_copy_fresh", "fetch_status", "shares_from", "resend_unsent"):
            self.saved[k] = getattr(ds, k)
        ds.STATUS_REFRESH_SECONDS = 60
        ds.keep_state = lambda: "yes"
        ds.shares_from = lambda a: True
        ds.resend_unsent = lambda s: False
        self.reads = []

        def fetch(sess, timeout=10, asked=False):
            self.reads.append(time.time())
            return ds.save_status_cache(sess["workbook_id"], [], time.time())
        ds.fetch_status = fetch

    def run_refresher(self, sess, seconds, during=None):
        wake, stop = threading.Event(), threading.Event()
        th = threading.Thread(target=ds.status_refresher, args=(sess, wake, stop, {"key": "k"}), daemon=True)
        th.start()
        time.sleep(0.15)
        if during is not None:
            during(wake)
        time.sleep(seconds)
        stop.set()
        wake.set()
        th.join(3)
        return wake

    def test_defaults(self):
        self.assertEqual(self.saved["STATUS_IDLE_REFRESH_SECONDS"], 600)
        self.assertEqual(ds.STATUS_FRESH_SECONDS, 120)

    def test_an_idle_agent_listener_reads_once_at_start_and_not_every_minute(self):
        ds.STATUS_REFRESH_SECONDS = 0.05  # "every minute", sped up: the old pace would read about 10 times here
        ds.STATUS_IDLE_REFRESH_SECONDS = 30
        ds._copy_fresh = lambda wb: False
        self.run_refresher({"slug": "tester", "workbook_id": self.WB}, 0.5)
        self.assertEqual(len(self.reads), 1)  # the start (the listener's start after a wake)

    def test_the_person_listener_keeps_every_minute(self):
        ds.STATUS_REFRESH_SECONDS = 0.05
        ds.STATUS_IDLE_REFRESH_SECONDS = 30
        ds._copy_fresh = lambda wb: False
        self.run_refresher({"slug": ds.PERSON_SLUG, "workbook_id": self.WB}, 0.5)
        self.assertGreater(len(self.reads), 4)

    def test_a_change_reads_at_once(self):
        ds._copy_fresh = lambda wb: False
        self.run_refresher({"slug": "tester", "workbook_id": self.WB}, 0.2, during=lambda wake: wake.set())
        self.assertEqual(len(self.reads), 2)

    def test_the_fallback_reads_every_10_minutes(self):
        ds.STATUS_REFRESH_SECONDS = 0.01
        ds.STATUS_IDLE_REFRESH_SECONDS = 0.1  # 10 minutes, sped up
        ds._copy_fresh = lambda wb: False
        self.run_refresher({"slug": "tester", "workbook_id": self.WB}, 0.5)
        self.assertGreaterEqual(len(self.reads), 3)

    def test_a_poke_reads_within_a_second_unless_another_session_just_read(self):
        ds.STATUS_POKE_CHECK_SECONDS = 0.05
        fresh = [False]
        ds._copy_fresh = lambda wb: fresh[0]
        self.run_refresher({"slug": "tester", "workbook_id": self.WB}, 0.3, during=lambda wake: ds.status_poke())
        self.assertEqual(len(self.reads), 2)
        self.reads.clear()
        fresh[0] = True  # the shared copy was just read by another session: a poke reads nothing more

        def poke_after_start(wake):
            time.sleep(0.05)
            ds.status_poke()
        self.run_refresher({"slug": "tester", "workbook_id": self.WB}, 0.3, during=poke_after_start)
        self.assertEqual(self.reads, [])

    def write_copy(self, age):
        return ds.save_status_cache(self.WB, [], time.time() - age, merge=False)

    def test_the_fast_answer_waits_for_the_poked_read(self):
        self.write_copy(300)  # five minutes old: a listener here keeps it (its 10-minute pace)
        ds.STATUS_POKE_CHECK_SECONDS = 0.05
        ds._copy_fresh = self.saved["_copy_fresh"]
        wake, stop = threading.Event(), threading.Event()
        th = threading.Thread(target=ds.status_refresher, args=({"slug": "tester", "workbook_id": self.WB}, wake, stop,
                                                                {"key": "k"}), daemon=True)
        ds.fetch_status, real_fetch = (lambda sess, timeout=10, asked=False: self.reads.append(1)
                                       or ds.save_status_cache(self.WB, [], time.time() - 300, merge=False)), ds.fetch_status
        th.start()  # its start read leaves the copy as it was (as old as before)
        time.sleep(0.2)
        self.reads.clear()
        ds.fetch_status = real_fetch
        try:
            t = time.time()
            c = ds._poked_copy(self.WB, ds.read_status_cache(self.WB))
            took = time.time() - t
        finally:
            stop.set()
            wake.set()
            th.join(3)
        self.assertLess(time.time() - c["fetched_at"], 5)  # the answer shows the read the poke made
        self.assertEqual(len(self.reads), 1)
        self.assertLess(took, ds.STATUS_POKE_WAIT_SECONDS)

    def test_no_wait_for_a_fresh_copy_or_with_no_listener_here(self):
        c = self.write_copy(30)
        t = time.time()
        self.assertIs(ds._poked_copy(self.WB, c), c)
        c = self.write_copy(4 * 3600)  # no listener has kept it for hours: answered at once, as before
        self.assertIs(ds._poked_copy(self.WB, c), c)
        self.assertLess(time.time() - t, 0.2)
        self.assertFalse(os.path.exists(ds.STATUS_POKE_PATH))

    def test_a_listener_that_does_not_answer_the_poke_costs_at_most_the_wait(self):
        c = self.write_copy(300)
        t = time.time()
        self.assertIs(ds._poked_copy(self.WB, c), c)  # no refresher runs in this test
        self.assertLess(time.time() - t, ds.STATUS_POKE_WAIT_SECONDS + 0.5)
        self.assertTrue(os.path.exists(ds.STATUS_POKE_PATH))


if __name__ == "__main__":
    unittest.main()
