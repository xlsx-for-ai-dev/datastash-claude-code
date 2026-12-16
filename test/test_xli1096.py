#!/usr/bin/env python3
"""XLI-1096: a stale status reminds (and, with the opt-in setting, blocks once) after a turn that used any tool.
No network; throwaway HOME. Run: python3 -I test/test_xli1096.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import Base, ds  # noqa: E402
from computer_fixture import MovedOnComputer  # noqa: E402

REASON_RE = r"Your dds status is \d+ min old; set it \(ledger_agent_status set\) before going idle\."
STATUS_TOOL = "mcp__claude_ai_datastash__ledger_agent_status"


class StaleTests:
    """The EPM tests, run on the keyed fixture (Stale) and the computer sign-in folder fixture (StaleFolder)."""
    turn, write = ts.StopHook.turn, ts.StopHook.write

    @property
    def slug(self):
        return self.folder_agent["slug"] if self.folder_agent else "web-app"

    def ten_minutes_pass(self):
        p = os.path.join(ds.STATE, f"status-reminded-{self.slug}")
        if os.path.exists(p):
            os.utime(p, (time.time() - 700, time.time() - 700))

    def tool_named(self, name, tool_input=None):
        ds.hook_input = lambda: {"session_id": "sess1", "hook_event_name": "PostToolUse", "tool_name": name,
                                 "tool_input": tool_input or {}}
        self.run_cmd(ds.cmd_agent_tool, [])

    def age_status(self, minutes):
        old = time.time() - minutes * 60
        os.utime(ds._written_path(self.slug), (old, old))

    def stop(self, active=False):
        return self.hook(ds.cmd_status_check, {"session_id": "sess1", "cwd": self.folder, "stop_hook_active": active})

    def stale_turn(self, tool="Agent", minutes=31):
        self.turn()
        self.tool_named("Read")
        self.write()
        self.age_status(minutes)
        self.ten_minutes_pass()
        self.turn()
        self.tool_named(tool)

    def test_1_agent_and_sendmessage_only_with_old_status_is_due(self):
        self.stale_turn("Agent")
        self.tool_named("SendMessage")
        self.assertIsNone(self.stop())
        self.assertEqual(ds.take_status_remind("sess1"), ds.STATUS_REMINDER)

    def test_2_status_written_this_turn_is_quiet(self):
        self.stale_turn("Agent")
        self.write()
        self.assertIsNone(self.stop())
        self.assertIsNone(ds.take_status_remind("sess1"))

    def test_3_hard_mode_blocks_once_and_never_when_stop_hook_active(self):
        ds.set_stale_block(self.slug, True)
        self.stale_turn("Agent")
        self.assertIsNone(self.stop(active=True))
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertRegex(out["reason"], REASON_RE)
        self.assertIsNone(self.stop(active=True))
        self.assertIsNone(self.stop())  # at most once in the turn

    def test_4_hard_mode_off_is_the_old_output(self):
        """The same Stop input, hard mode off: the output is the old (XLI-518) one, compared with a due reminder of the
        old kind (a status 5 min old, a file edited this turn): nothing printed, the reminder waits for the next prompt."""
        self.stale_turn("Agent")
        new = (self.stop(), ds.take_status_remind("sess1"))
        self.tool_named("Read")
        self.turn()
        self.write()
        self.age_status(5)
        self.ten_minutes_pass()
        self.turn()
        self.tool_named("Edit", {"file_path": os.path.join(self.folder, "a.txt")})
        self.assertEqual(new, (self.stop(), ds.take_status_remind("sess1")))
        self.assertEqual(new, (None, ds.STATUS_REMINDER))

    def test_5_a_status_29_min_old_is_quiet(self):
        self.stale_turn("Agent", minutes=29)
        self.assertIsNone(self.stop())
        self.assertIsNone(ds.take_status_remind("sess1"))

    def test_6_an_mcp_status_set_resets_the_age(self):
        for action in ("set", "checkout"):
            with self.subTest(action):
                ds.set_stale_block(self.slug, True)
                self.stale_turn("Agent")
                self.assertEqual(self.stop()["decision"], "block")
                self.tool_named(STATUS_TOOL, {"action": action})
                self.assertIsNone(self.stop(active=True))
                self.ten_minutes_pass()
                self.turn()
                self.tool_named("Agent")
                self.assertIsNone(self.stop())  # the age was reset by the MCP call
        self.age_status(31)
        self.tool_named(STATUS_TOOL, {"action": "timeline"})  # a read is not a status write
        self.assertGreater(time.time() - os.path.getmtime(ds._written_path(self.slug)), 30 * 60)

    def test_7_the_minutes_in_the_reason_are_true(self):
        ds.set_stale_block(self.slug, True)
        ds._drop(ds._written_path(self.slug))  # no status ever written from this computer
        self.turn()
        self.tool_named("Agent")
        self.assertIn("never set", self.stop()["reason"])  # no status ever written: not "30 min"
        self.assertNotRegex(self.stop(active=True) or "", "min old")
        self.ten_minutes_pass()
        self.turn()
        self.write()
        self.age_status(2)
        self.ten_minutes_pass()
        self.turn()
        self.tool_named("Edit", {"file_path": os.path.join(self.folder, "a.txt")})  # due by a change, status 2 min old
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertNotIn(" 0 min", out["reason"])
        self.assertNotIn("2 min old", out["reason"])


class Stale(StaleTests, MovedOnComputer, Base):
    pass


class StaleFolder(StaleTests, MovedOnComputer, Base):
    ON_COMPUTER = tuple(n for n in dir(StaleTests) if n.startswith("test_"))


class WakeName(Base):
    def test_wake_line_shows_the_folder_label_not_the_basename(self):
        a = dict(ds.computer_agent("/x"), workbook_id="wb1")
        self.assertIn('as "x"', ds.wake_line(a, 1, ""))  # no label yet: the basename
        ds.ensure_dirs()
        ds.write_private(ds._folder_identity_path(a["slug"]), json.dumps({"sid": "s", "agent_id": "a", "label": "XPM"}))
        self.assertIn('as "XPM"', ds.wake_line(a, 1, ""))


if __name__ == "__main__":
    unittest.main()
