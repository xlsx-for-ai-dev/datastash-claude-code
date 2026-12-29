#!/usr/bin/env python3
"""XLI-1461: the status nudge counts only the agent's own work since its last status save. A helper's (subagent's)
tool call, which carries the parent's session_id plus an agent_id, is not the parent's work; the agent's own dds mail
sent, hand-off, timer set or job claim is. The XLI-1096 age path (a status over 30 min old is due after any tool) stays.
No network; throwaway HOME. Run: python3 -I test/test_xli1461_status_own_work.py"""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import Base, ds  # noqa: E402
from computer_fixture import MovedOnComputer  # noqa: E402

DDS = "mcp__claude_ai_datastash__"
HELPER = {"agent_id": "a1"}


class OwnWorkTests:
    """Run on the keyed fixture (OwnWork) and the computer sign-in folder fixture (OwnWorkFolder), as test_xli1096."""
    turn, write = ts.StopHook.turn, ts.StopHook.write

    @property
    def slug(self):
        return self.folder_agent["slug"] if self.folder_agent else "web-app"

    def ten_minutes_pass(self):
        p = os.path.join(ds.STATE, f"status-reminded-{self.slug}")
        if os.path.exists(p):
            os.utime(p, (time.time() - 700, time.time() - 700))

    def tool_named(self, name, tool_input=None, extra=None):
        hook = dict({"session_id": "sess1", "hook_event_name": "PostToolUse", "tool_name": name,
                     "tool_input": tool_input or {}}, **(extra or {}))
        ds.hook_input = lambda: hook
        self.run_cmd(ds.cmd_agent_tool, [])

    def age_status(self, minutes):
        old = time.time() - minutes * 60
        os.utime(ds._written_path(self.slug), (old, old))

    def stop(self, active=False):
        return self.hook(ds.cmd_status_check, {"session_id": "sess1", "cwd": self.folder, "stop_hook_active": active})

    def saved_then_new_turn(self, minutes):
        """A status saved in an earlier turn, `minutes` old; the reminder window passed; a new turn starts."""
        self.turn()
        self.tool_named("Read")
        self.write()
        self.age_status(minutes)
        self.ten_minutes_pass()
        self.turn()

    def due(self):
        """(Stop output, the reminder taken) for this turn's Stop, hard mode off."""
        return self.stop(), ds.take_status_remind("sess1")

    def test_1_a_helpers_work_is_not_the_parents(self):
        cases = (("Edit", {"file_path": os.path.join(self.folder, "a.txt")}),
                 ("Bash", {"command": "git commit -m x"}),
                 ("Bash", {"command": "python3 -m pytest"}))
        for name, ti in cases:
            with self.subTest(name=name, ti=ti):
                self.saved_then_new_turn(5)
                self.tool_named(name, ti, HELPER)
                self.assertEqual(self.due(), (None, None), "a helper's tool call marked the parent's work")

    def test_1b_a_helpers_work_does_not_block_in_hard_mode(self):
        ds.set_stale_block(self.slug, True)
        self.saved_then_new_turn(5)
        self.tool_named("Edit", {"file_path": os.path.join(self.folder, "a.txt")}, HELPER)
        self.tool_named("Bash", {"command": "git commit -m x"}, HELPER)
        self.assertIsNone(self.stop(), "a helper's work blocked the parent's Stop")

    def test_2_the_age_path_stays(self):
        ds.set_stale_block(self.slug, True)
        self.saved_then_new_turn(31)
        self.tool_named("Agent")
        out = self.stop()
        self.assertEqual((out or {}).get("decision"), "block")
        self.assertIn("is 31 min old", out["reason"])

    def test_2b_a_helpers_tool_call_still_opens_the_age_path(self):
        self.saved_then_new_turn(31)
        self.tool_named("Read", {}, HELPER)
        self.assertEqual(self.due(), (None, ds.STATUS_REMINDER))

    def test_3_own_work_still_nudges(self):
        ds.set_stale_block(self.slug, True)
        self.saved_then_new_turn(31)
        self.tool_named("Edit", {"file_path": os.path.join(self.folder, "a.txt")})
        out = self.stop()
        self.assertEqual((out or {}).get("decision"), "block")
        self.assertRegex(out["reason"], r"31 min old")

    def test_3b_own_edit_with_a_fresh_status_is_due(self):
        self.saved_then_new_turn(5)
        self.tool_named("Edit", {"file_path": os.path.join(self.folder, "a.txt")})
        self.assertEqual(self.due(), (None, ds.STATUS_REMINDER))

    def test_4_dds_work_is_work(self):
        cases = ((DDS + "ledger_inbox_send", {"to": "EPM", "text": "x"}),
                 (DDS + "ledger_agent_handoff", {"to": "EPM", "text": "x"}),
                 (DDS + "ledger_timer_set", {"minutes": 5}),
                 (DDS + "ledger_agent_job", {"action": "claim"}))
        for name, ti in cases:
            with self.subTest(name=name):
                self.saved_then_new_turn(5)
                self.tool_named(name, ti)
                self.assertEqual(self.due(), (None, ds.STATUS_REMINDER), f"{name} is not counted as work")

    def test_4b_a_job_renew_is_not_work(self):
        self.saved_then_new_turn(5)
        self.tool_named(DDS + "ledger_agent_job", {"action": "renew"})
        self.assertEqual(self.due(), (None, None))

    def test_4c_a_helpers_dds_send_is_not_the_parents(self):
        self.saved_then_new_turn(5)
        self.tool_named(DDS + "ledger_inbox_send", {"to": "EPM", "text": "x"}, HELPER)
        self.assertEqual(self.due(), (None, None))

    def test_5_never_set_still_nudges(self):
        ds.set_stale_block(self.slug, True)
        ds._drop(ds._written_path(self.slug))
        self.turn()
        self.tool_named("Agent")
        out = self.stop()
        self.assertEqual((out or {}).get("decision"), "block")
        self.assertIn("was never set", out["reason"])


class OwnWork(OwnWorkTests, MovedOnComputer, Base):
    pass


class OwnWorkFolder(OwnWorkTests, MovedOnComputer, Base):
    ON_COMPUTER = tuple(n for n in dir(OwnWorkTests) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
