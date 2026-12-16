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

SLUG = "web-app"
REASON_RE = r"Your dds status is \d+ min old; set it \(ledger_agent_status set\) before going idle\."


class Stale(MovedOnComputer, Base):
    turn, write, ten_minutes_pass = ts.StopHook.turn, ts.StopHook.write, ts.StopHook.ten_minutes_pass

    def tool_named(self, name):
        ds.hook_input = lambda: {"session_id": "sess1", "hook_event_name": "PostToolUse", "tool_name": name,
                                 "tool_input": {}}
        self.run_cmd(ds.cmd_agent_tool, [])

    def age_status(self, minutes):
        old = time.time() - minutes * 60
        os.utime(ds._written_path(SLUG), (old, old))

    def stop(self, active=False):
        return self.hook(ds.cmd_status_check, {"session_id": "sess1", "cwd": self.folder, "stop_hook_active": active})

    def stale_turn(self, tool="Agent"):
        self.turn()
        self.tool_named("Read")
        self.write()
        self.age_status(31)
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
        ds.set_stale_block(SLUG, True)
        self.stale_turn("Agent")
        self.assertIsNone(self.stop(active=True))
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertRegex(out["reason"], REASON_RE)
        self.assertIsNone(self.stop(active=True))
        self.assertIsNone(self.stop())  # at most once in the turn

    def test_4_hard_mode_off_is_the_old_output(self):
        self.stale_turn("Agent")
        self.assertIsNone(self.stop())  # old behaviour: nothing printed, the reminder waits for the next prompt
        self.assertEqual(ds.take_status_remind("sess1"), ds.STATUS_REMINDER)

    def test_a_due_reminder_never_expires(self):
        ds.status_remind_due("sess1")
        old = time.time() - 7 * 3600
        os.utime(ds._turn_path("sess1", ".remind"), (old, old))
        self.assertEqual(ds.take_status_remind("sess1"), ds.STATUS_REMINDER)


class WakeName(Base):
    def test_wake_line_shows_the_folder_label_not_the_basename(self):
        a = dict(ds.computer_agent("/x"), workbook_id="wb1")
        self.assertIn('as "x"', ds.wake_line(a, 1, ""))  # no label yet: the basename
        ds.ensure_dirs()
        ds.write_private(ds._folder_identity_path(a["slug"]), json.dumps({"sid": "s", "agent_id": "a", "label": "XPM"}))
        self.assertIn('as "XPM"', ds.wake_line(a, 1, ""))


if __name__ == "__main__":
    unittest.main()
