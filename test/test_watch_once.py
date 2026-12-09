#!/usr/bin/env python3
"""Offline tests for XLI-818: `datastash watch --once [--after N]` waits, with no AI turns, for the next new message in
this folder's agent's inbox (the computer's sign-in only), prints ONE line and exits 0 (plan rulings R1-R12).
- R1 usage: only `--once` and `--once --after N` (N a whole number); anything else, or with --person: the usage, exit 1.
- R2 declines, exit 1, one line each: no computer sign-in; no agent here; no agent workbook. Never an agent key.
- R3 a side reader: runs beside a hook listener (its lock held), never touches the listener's state, sends no beat.
- R4/R5 the starting point: --after N (no cursor), else its own memory (once-<slug>.json, mode 600: workbook_id, last_id,
  cursor), else the first unread. Wakes on an id above the baseline whatever its status; marks of old ones never wake.
- R6 the line: the hook's wake line for this agent (workbook named) + " Newest message id: N."; senders lowercased, at
  most three, no subject or body text. R7 blips back off 5 s doubling to 60 s and keep waiting; NoStartFolder stops with
  its fixed line; the sign-in going or the session turning into the person's main ends it (exit 1). R8 dds off holds it.
- R10 the skill offers it as a background command.
A fake datastash inbox here keeps the server's documented contract (x-live inbox REST: change order, a cursor, no cursor =
the first unread and only unread ones, wait= answers when a message lands). No network; under test/harness.py; made-up
names only.
Run: python3 -m pytest -q -p no:cacheprovider test/test_watch_once.py"""
import io
import json
import os
import stat
import subprocess
import sys
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout, redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_outbox import Base, ds  # noqa: E402  (the same harness and plugin copy)
from computer_fixture import MovedOnComputer  # noqa: E402

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")  # run as a process only, never read
WB = "0c0c0c0c-aaaa-4bbb-8ccc-dddddddddddd"
OTHER_WB = "0d0d0d0d-aaaa-4bbb-8ccc-eeeeeeeeeeee"
NAME = "agent-b"
SID = "sess-818-once-0001"
NO_SIGNIN = ("datastash: watch --once needs this computer's datastash sign-in (datastash login); an agent on an old key "
             "file uses datastash watch under a Monitor")
NO_AGENT = "datastash: no agent for this folder on this computer's sign-in; nothing to wait on"
NO_WORKBOOK = "datastash: no agent workbook in this account yet; nothing to wait on"
SECRET_TEXT = "subject-text-818"
BODY_TEXT = "body-text-818"


class Forever(BaseException):
    """The fake inbox has nothing more to deliver: a real run would keep waiting here (never caught by the command)."""


def line_for(n, who, newest):
    """The expected line (R12(2)): the hook's wake line for a folder agent on the sign-in, plus the newest id."""
    return (f'datastash: {n} new message{"s" if n != 1 else ""} from {who}; read your inbox as "{NAME}" (workbook {WB}) '
            f"(see the datastash-agent skill). Newest message id: {newest}.\n")


class FakeInbox:
    """One agent inbox with the server's contract: every change (a message landing, a mark) gets the next seq; a read
    with a cursor answers the changes after it in seq order (statuses included); with no cursor it starts at the first
    unread and answers only unread ones; wait= answers the moment a message lands. `arrivals`: what lands while a long
    poll waits (one per empty long poll); `fail`: errors the next reads raise first."""

    def __init__(self, case):
        self.case = case
        self.msgs = []  # [message dict incl. seq]
        self.seq = 1000
        self.next_id = 100
        self.reads = []  # parsed query dicts of each inbox read
        self.keys = []
        self.arrivals = []
        self.fail = []
        self.page = None

    def add(self, sender="Epm", status="new", kind="agent", mid=None):
        self.seq += 1
        self.next_id = mid if mid is not None else self.next_id + 1
        m = {"message_id": self.next_id, "from": sender, "from_kind": kind, "subject": SECRET_TEXT,
             "message": BODY_TEXT, "status": status, "seq": self.seq}
        self.msgs.append(m)
        return self.next_id

    def mark(self, mid, status):
        self.seq += 1
        m = next(x for x in self.msgs if x["message_id"] == mid)
        m["status"], m["seq"] = status, self.seq

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        base, _, q = path.partition("?")
        if not (method == "GET" and base == ds.INBOX_PATH):
            raise AssertionError(f"watch --once made another call: {method} {base}")
        self.case.assertIsInstance(key, ds.ComputerCall)  # R2: the computer's sign-in only, never an agent key
        args = dict(urllib.parse.parse_qsl(q))
        self.reads.append(args)
        if self.fail:
            raise self.fail.pop(0)
        self.case.assertEqual(args.get("workbook_id"), WB)
        while True:
            answer = self.answer(args.get("after"))
            if answer or not int(args.get("wait") or 0):
                break
            if not self.arrivals:
                raise Forever()
            if self.arrivals.pop(0)() == "empty":  # the poll's wait ends with nothing (an empty page)
                break
        more = self.page is not None and len(answer) > self.page
        answer = answer[:self.page] if more else answer
        cur = max([m["seq"] for m in answer]) if answer else (int(args["after"]) if args.get("after") else self.seq)
        out = [{k: v for k, v in m.items() if k != "seq"} for m in answer]
        return 200, "application/json", json.dumps({"messages": out, "cursor": str(cur), "more": more})

    def answer(self, after):
        if after is None:
            unread = [m for m in self.msgs if m["status"] == "new"]
            return sorted(unread, key=lambda m: m["seq"])
        return sorted([m for m in self.msgs if m["seq"] > int(after)], key=lambda m: m["seq"])


class Once(MovedOnComputer, Base):
    COMPUTER = {"name": NAME, "wb": WB, "drop_keyed": "outbox-agent"}
    KEYED = ("test_no_computer_signin_declines_and_reads_no_key",)

    def setUp(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID
        super().setUp()
        self.env.setdefault("CLAUDE_CODE_SESSION_ID", None)
        self.inbox = FakeInbox(self)
        self.slept = []
        self.on_sleep = self.slept.append  # every wait (backoff, dds-off recheck) goes here, whichever sleep it uses
        for name, new in (("http", self.inbox.http), ("_sleep", lambda secs, parent=None: self.on_sleep(secs)),
                          ("read_key", lambda s: self.fail("watch --once read an agent key")),
                          ("all_agents", lambda: self.fail("watch --once listed keyed agents"))):
            self.saved.setdefault(name, getattr(ds, name))
            setattr(ds, name, new)
        real_sleep = ds.time.sleep
        ds.time.sleep = lambda secs: self.on_sleep(secs)
        self.addCleanup(setattr, ds.time, "sleep", real_sleep)
        if self.folder_agent:
            self.agent = self.folder_agent

    def run_once(self, *extra):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            try:
                rc = ds.run_refusing(ds.cmd_watch, ["--once", *extra])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def mark_main(self):
        """The person's typed dds main marked this session (as XLI-579 records it); the test's own file, removed after."""
        path = ds._main_mark_path(SID)
        ds.write_private(path, "{}")
        self.addCleanup(lambda: os.path.exists(path) and os.unlink(path))

    def memory_path(self):
        return os.path.join(ds.STATE, f"once-{self.agent['slug']}.json")

    def memory(self):
        with open(self.memory_path()) as f:
            return json.load(f)

    # ---------------------------------------------------------------- R1 usage
    def test_other_arguments_answer_the_usage_and_exit_1(self):
        for extra in (["--bogus"], ["--after"], ["--after", "-1"], ["--after", "x"], ["--after", "3", "4"],
                      ["--person"], ["--after", "2.5"]):
            rc, out, err = self.run_once(*extra)
            self.assertEqual(rc, 1, extra)
            self.assertEqual(out, "", extra)
            self.assertIn("watch --once", err, extra)
            self.assertIn("--after", err, extra)
        self.assertEqual(self.inbox.reads, [])

    def test_help_names_the_once_mode(self):
        r = subprocess.run([sys.executable, "-I", BIN, "help", "watch"], capture_output=True, text=True,
                           env=dict(os.environ, DATASTASH_NO_NETWORK="1"), timeout=60)
        self.assertIn("watch --once", r.stdout)
        self.assertIn("--after", r.stdout)

    def test_a_bad_argument_as_a_process_is_the_usage_too(self):
        r = subprocess.run([sys.executable, "-I", BIN, "watch", "--once", "--bogus"], capture_output=True, text=True,
                           env=dict(os.environ, DATASTASH_NO_NETWORK="1"), timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("watch --once", r.stderr)

    # ---------------------------------------------------------------- R2 declines
    def test_no_computer_signin_declines_and_reads_no_key(self):
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_SIGNIN + "\n"))
        self.assertEqual(self.inbox.reads, [])

    def test_the_persons_main_session_has_no_agent_to_wait_on(self):
        self.mark_main()
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_AGENT + "\n"))
        self.assertEqual(self.inbox.reads, [])

    def test_no_agent_workbook_declines(self):
        ds.computer_workbook = lambda call, timeout=30: None
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_WORKBOOK + "\n"))
        self.assertEqual(self.inbox.reads, [])

    # ---------------------------------------------------------------- R5/R6 waking and the line
    def test_a_message_landing_wakes_it_with_one_line_and_exit_0(self):
        self.inbox.arrivals = [lambda: self.inbox.add("Epm", mid=68026)]
        rc, out, err = self.run_once()
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, line_for(1, '"epm"', 68026))
        for text in (SECRET_TEXT, BODY_TEXT):
            self.assertNotIn(text, out + err)

    def test_an_unread_message_already_waiting_wakes_it_at_once_from_the_first_unread(self):
        self.inbox.add("Builder")
        rc, out, _err = self.run_once()
        self.assertEqual(rc, 0)
        self.assertEqual(out, line_for(1, '"builder"', self.inbox.next_id))
        self.assertNotIn("after", self.inbox.reads[0])  # no memory, no --after: the server's first unread

    def test_two_messages_one_line_newest_id(self):
        self.inbox.arrivals = [lambda: (self.inbox.add("Zed"), self.inbox.add("Amy"))]
        rc, out, _err = self.run_once()
        self.assertEqual(rc, 0)
        self.assertEqual(out, line_for(2, '"amy", "zed"', self.inbox.next_id))

    def test_senders_most_first_at_most_three_then_more(self):
        def land():
            for s in ("dd", "cc", "cc", "bb", "aa", "aa", "aa"):
                self.inbox.add(s)
        self.inbox.arrivals = [land]
        rc, out, _err = self.run_once()
        self.assertEqual(out, line_for(7, '"aa", "cc", "bb" +1 more', self.inbox.next_id))

    def test_a_sender_name_is_made_safe_to_show(self):
        self.inbox.arrivals = [lambda: self.inbox.add('Ev"il`x')]
        rc, out, _err = self.run_once()
        self.assertEqual(out, line_for(1, '"ev il x"', self.inbox.next_id))

    def test_more_pages_are_read_at_once_and_counted_in_one_line(self):
        self.inbox.page = 2
        for s in ("a1", "a2", "a3"):
            self.inbox.add(s)
        rc, out, _err = self.run_once()
        self.assertEqual(out, line_for(3, '"a1", "a2", "a3"', self.inbox.next_id))
        self.assertEqual([r.get("wait") for r in self.inbox.reads[1:]], [None])  # the next page at once, no wait

    def test_with_no_memory_a_message_already_read_does_not_wake(self):
        old = self.inbox.add("Old", status="read")
        self.inbox.arrivals = [lambda: self.inbox.add("Fresh")]
        rc, out, _err = self.run_once()
        self.assertEqual(out, line_for(1, '"fresh"', self.inbox.next_id))
        self.assertGreater(self.inbox.next_id, old)

    # ---------------------------------------------------------------- R4 memory and --after
    def test_the_memory_is_kept_private_and_a_restart_waits_for_a_newer_message(self):
        self.inbox.arrivals = [lambda: self.inbox.add("Epm")]
        self.run_once()
        first = self.inbox.next_id
        m = self.memory()
        self.assertEqual((m["workbook_id"], m["last_id"]), (WB, first))
        self.assertIsInstance(m["cursor"], str)
        self.assertEqual(stat.S_IMODE(os.stat(self.memory_path()).st_mode), 0o600)
        n = len(self.inbox.reads)
        self.inbox.arrivals = [lambda: self.inbox.mark(first, "handled"), lambda: self.inbox.add("Spm")]
        rc, out, _err = self.run_once()
        self.assertEqual(out, line_for(1, '"spm"', self.inbox.next_id))  # the mark of the woken one never woke it
        self.assertEqual(self.inbox.reads[n].get("after"), m["cursor"])
        self.assertEqual(self.memory()["last_id"], self.inbox.next_id)

    def test_a_new_message_read_elsewhere_meanwhile_still_wakes(self):
        self.inbox.arrivals = [lambda: self.inbox.add("Epm")]
        self.run_once()
        self.inbox.arrivals = [lambda: self.inbox.add("Spm", status="read")]
        rc, out, _err = self.run_once()
        self.assertEqual((rc, out), (0, line_for(1, '"spm"', self.inbox.next_id)))

    def test_after_sets_the_baseline_and_reads_from_no_cursor(self):
        self.inbox.add("Low", mid=104)
        self.inbox.add("High", mid=106)
        rc, out, _err = self.run_once("--after", "105")
        self.assertEqual(out, line_for(1, '"high"', 106))
        self.assertNotIn("after", self.inbox.reads[0])

    def test_after_above_every_id_keeps_waiting(self):
        self.inbox.add("Low", mid=104)
        with self.assertRaises(Forever):
            self.run_once("--after", "999")

    def test_a_memory_for_another_workbook_or_misshapen_is_no_memory(self):
        for text in (json.dumps({"workbook_id": OTHER_WB, "last_id": 1, "cursor": "5"}), "{not json", "[]",
                     json.dumps({"workbook_id": WB, "last_id": "7", "cursor": "5"})):
            ds.write_private(self.memory_path(), text)
            self.inbox.reads.clear()
            self.inbox.msgs.clear()
            self.inbox.add("Epm")
            rc, out, _err = self.run_once()
            self.assertEqual((rc, out), (0, line_for(1, '"epm"', self.inbox.next_id)), text)
            self.assertNotIn("after", self.inbox.reads[0], text)

    def test_a_memory_that_cannot_be_written_still_prints_the_line(self):
        def refuse(path, text):
            raise OSError("read-only")
        self.saved.setdefault("write_private", ds.write_private)
        ds.write_private = refuse
        self.inbox.add("Epm")
        rc, out, _err = self.run_once()
        self.assertEqual((rc, out), (0, line_for(1, '"epm"', self.inbox.next_id)))

    # ---------------------------------------------------------------- R3 side reader
    def test_it_runs_beside_a_hook_listener_and_leaves_its_state_alone(self):
        lock = ds._take_listener_lock(self.agent["slug"], "sess-818-listener-9")
        self.assertIsNotNone(lock)
        state = ds.state_path(self.agent["slug"])
        before = open(state, "rb").read() if os.path.exists(state) else None
        self.inbox.arrivals = [lambda: self.inbox.add("Epm")]
        rc, out, _err = self.run_once()
        self.assertEqual((rc, out), (0, line_for(1, '"epm"', self.inbox.next_id)))
        self.assertEqual(open(state, "rb").read() if os.path.exists(state) else None, before)
        self.assertTrue(all("beat" not in r for r in self.inbox.reads), self.inbox.reads)

    # ---------------------------------------------------------------- R7 waiting
    def test_network_blips_back_off_doubling_to_60_and_keep_waiting(self):
        self.inbox.fail = [urllib.error.URLError("down"), ds.ApiError(503, {}), ds.ApiError(429, {}),
                           ds.ApiError(401, {"error": "signed_out"}), ds.ApiError(403, {}), ds.ApiError(410, {}),
                           OSError("reset")]
        self.inbox.add("Epm")
        rc, out, _err = self.run_once()
        self.assertEqual((rc, out), (0, line_for(1, '"epm"', self.inbox.next_id)))
        self.assertEqual(self.slept, [5, 10, 20, 40, 60, 60, 60])

    def test_no_start_folder_stops_with_its_fixed_line(self):
        self.inbox.fail = [ds.NoStartFolder()]
        rc, out, err = self.run_once()
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(err, ds.NO_START_FOLDER_LINE + "\n")

    def test_the_signin_going_between_polls_ends_it(self):
        def gone():
            ds.computer_cred = lambda: False
            return "empty"
        self.inbox.arrivals = [gone]
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_SIGNIN + "\n"))

    def test_the_session_turning_into_the_persons_main_ends_it(self):
        real = ds.computer_workbook

        def marked_after_start(call, timeout=30):
            self.mark_main()
            return real(call)
        ds.computer_workbook = marked_after_start
        self.inbox.arrivals = [lambda: "empty"]  # a first read that long-polls ends empty, then the check (R7)
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_AGENT + "\n"))

    # ---------------------------------------------------------------- R7 the startup workbook lookup (review H1)
    def lookup_failing_first(self, *errors, then=WB):
        """The startup workbook lookup raises `errors` in turn (as http does for a blip), then answers `then`."""
        left, calls = list(errors), []

        def lookup(call, timeout=30):
            self.assertIsInstance(call, ds.ComputerCall)
            calls.append(call)
            if left:
                raise left.pop(0)
            return then
        ds.computer_workbook = lookup
        return calls

    def assert_lookup_blip_backs_off_then_wakes(self, *errors):
        calls = self.lookup_failing_first(*errors)
        self.inbox.arrivals = [lambda: self.inbox.add("Epm", mid=68031)]
        rc, out, err = self.run_once()
        self.assertEqual((rc, out), (0, line_for(1, '"epm"', 68031)), err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(calls), len(errors) + 1)  # asked again after each blip
        self.assertEqual(self.slept[:len(errors)], [5, 10, 20, 40, 60, 60][:len(errors)])

    def test_a_network_error_at_the_startup_lookup_backs_off_and_keeps_waiting(self):
        self.assert_lookup_blip_backs_off_then_wakes(urllib.error.URLError("down"))

    def test_an_os_error_then_a_5xx_at_the_startup_lookup_back_off_doubling(self):
        self.assert_lookup_blip_backs_off_then_wakes(OSError("reset"), ds.ApiError(503, {}), ds.ApiError(429, {}))

    def test_a_503_at_the_startup_lookup_backs_off_and_keeps_waiting(self):
        self.assert_lookup_blip_backs_off_then_wakes(ds.ApiError(503, {}))

    def test_a_401_at_the_startup_lookup_backs_off_and_keeps_waiting(self):
        self.assert_lookup_blip_backs_off_then_wakes(ds.ApiError(401, {"error": "signed_out"}))

    def test_a_403_at_the_startup_lookup_backs_off_and_keeps_waiting(self):
        self.assert_lookup_blip_backs_off_then_wakes(ds.ApiError(403, {}))

    def test_a_lookup_blip_then_no_agent_workbook_still_declines(self):
        self.lookup_failing_first(urllib.error.URLError("down"), then=None)
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", NO_WORKBOOK + "\n"))
        self.assertEqual(self.slept, [5])
        self.assertEqual(self.inbox.reads, [])

    def test_no_start_folder_at_the_startup_lookup_stops_with_its_fixed_line(self):
        self.lookup_failing_first(ds.NoStartFolder())
        rc, out, err = self.run_once()
        self.assertEqual((rc, out, err), (1, "", ds.NO_START_FOLDER_LINE + "\n"))
        self.assertEqual(self.inbox.reads, [])

    # ---------------------------------------------------------------- R8 dds off
    def test_dds_off_holds_the_line_until_the_window_ends(self):
        ds._ab_set(self.agent["slug"], False)
        self.addCleanup(ds._ab_set, self.agent["slug"], True)
        seen = []

        def recheck(secs):
            seen.append(secs)
            ds._ab_set(self.agent["slug"], True)
        self.on_sleep = recheck
        self.inbox.add("Epm")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            rc = ds.run_refusing(ds.cmd_watch, ["--once"])
            held = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [ds.AB_RECHECK_SECONDS])
        self.assertEqual(held, line_for(1, '"epm"', self.inbox.next_id))

    # ---------------------------------------------------------------- R10 skill
    def test_the_skill_offers_it_as_a_background_command(self):
        with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:
            part2 = f.read().split("# Part 2:", 1)[1]
        self.assertIn("`datastash watch --once`", part2)
        self.assertIn("background command", part2)
        self.assertNotIn("poll with `datastash watch` in a Monitor", part2)


Once.ON_COMPUTER = tuple(n for n in dir(Once) if n.startswith("test_") and n not in Once.KEYED)

if __name__ == "__main__":
    unittest.main()
