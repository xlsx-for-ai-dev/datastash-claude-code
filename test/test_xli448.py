#!/usr/bin/env python3
"""Offline tests for XLI-448 (plugin 1.0.44): on a signed-in computer the connector loads by itself.
- Claude Code 2.1.332 reads its needs-auth cache when it dials its connectors, before any SessionStart hook runs, so a
  mark that is fresh when a session starts skips the connector for that whole session. The session start that removes
  such a mark tells the agent plainly: the datastash command works now, a fresh session loads the connector by itself;
  never a person step.
- The listener's background loop removes a stale mark on a signed-in computer within seconds.
- doctor names "connector marked needs sign-in while this computer is signed in" as a problem and removes that one entry.
- The skill, the install command and the fallback lines never ask the person to sign in again or to retype
  /datastash:install; self-check item A1 (auto-update) is the plugin's step, not the person's.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli448.py"""
import io
import json
import os
import sys
import threading
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_install as ti  # noqa: E402
from test_install import ds  # noqa: E402
import harness  # noqa: E402,F401

CACHE = os.path.join(ds.CLAUDE_DIR, ds.NEEDS_AUTH_CACHE)
OTHER = {"timestamp": int(time.time() * 1000)}  # XLI-454: a fresh mark (under 15 minutes)
PLUGIN = os.path.join(HERE, "..", "plugins", "datastash")
PERSON_STEP = ("sign in again", "/datastash:install again", "then **/datastash:install**", "Type /datastash:install")


class Mark(unittest.TestCase):
    def patch(self, name, value):
        old = getattr(ds, name)
        setattr(ds, name, value)
        self.addCleanup(setattr, ds, name, old)

    def write_cache(self, data):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w") as f:
            json.dump(data, f)
        self.addCleanup(lambda: os.path.exists(CACHE) and os.unlink(CACHE))

    def read_cache(self):
        with open(CACHE) as f:
            return json.load(f)


class Doctor(Mark):
    def test_signed_in_with_a_mark_is_a_problem_and_fixed(self):
        self.write_cache({ds.CONNECTOR_SERVER_KEY: dict(OTHER), "plugin:other:other": dict(OTHER)})
        lines = ds.doctor_connector_lines(signed=True)
        self.assertEqual(lines[0], ("problem", ds.MARK_PROBLEM + "."))
        self.assertEqual(ds.MARK_PROBLEM, "connector marked needs sign-in while this computer is signed in")
        self.assertEqual(lines[1], ("fixed", ds.MARK_FIXED))
        self.assertEqual(self.read_cache(), {"plugin:other:other": OTHER})  # only datastash's entry
        self.assertEqual(ds.doctor_connector_lines(signed=True), [])  # nothing left to say

    def test_not_signed_in_the_mark_is_right(self):
        self.write_cache({ds.CONNECTOR_SERVER_KEY: dict(OTHER)})
        self.assertEqual(ds.doctor_connector_lines(signed=False), [])
        self.assertIn(ds.CONNECTOR_SERVER_KEY, self.read_cache())

    def test_no_cache_says_nothing(self):
        self.assertEqual(ds.doctor_connector_lines(signed=True), [])

    def test_the_fix_line_is_no_person_step(self):
        for p in PERSON_STEP + ("datastash sync",):
            self.assertNotIn(p, ds.MARK_FIXED)
        self.assertIn("fresh session", ds.MARK_FIXED)

    def test_doctor_prints_it_and_counts_it(self):
        self.write_cache({ds.CONNECTOR_SERVER_KEY: dict(OTHER)})
        self.patch("login_present", lambda: True)
        self.patch("setup_findings", lambda *a, **k: [])
        self.patch("blocking_findings", lambda *a, **k: [])
        self.patch("signed_in", lambda: True)
        self.patch("published_version", lambda: None)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds.cmd_doctor([]), 0)
        text = out.getvalue()
        self.assertIn("problem: " + ds.MARK_PROBLEM + ".", text)
        self.assertIn("fixed: " + ds.MARK_FIXED, text)
        self.assertNotIn("summary: 0 problems", text)
        self.assertEqual(self.read_cache(), {})


class SessionStart(ti.Base):
    def write_cache(self, data):
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w") as f:
            json.dump(data, f)
        self.addCleanup(lambda: os.path.exists(CACHE) and os.unlink(CACHE))

    def start(self):
        v = self.hook(ds.cmd_check, {"session_id": "s1", "hook_event_name": "SessionStart", "cwd": self.folder}) or {}
        return json.dumps(v)

    def test_a_cleared_mark_tells_the_agent_to_connect_now(self):
        real = ds.login_present
        ds.login_present = lambda: True
        self.addCleanup(setattr, ds, "login_present", real)
        self.write_cache({ds.CONNECTOR_SERVER_KEY: dict(OTHER)})
        out = self.start()
        self.assertIn(json.dumps(ds.RECONNECT_AI)[1:-1], out)
        with open(CACHE) as f:
            self.assertEqual(json.load(f), {})
        self.assertNotIn(json.dumps(ds.RECONNECT_AI)[1:-1], self.start())  # no mark, no note

    def test_no_mark_no_note(self):
        self.assertNotIn("stale mark", self.start())

    def test_the_note_is_no_person_step(self):
        self.assertIn("datastash command", ds.RECONNECT_AI)
        self.assertIn("the connector loads by itself", ds.RECONNECT_AI)
        self.assertIn("never ask the person to sign in", ds.RECONNECT_AI)
        self.assertIn("never call the connector's authenticate tool", ds.RECONNECT_AI.replace("Never", "never"))


class Listener(Mark):
    def test_the_background_loop_clears_a_stale_mark(self):
        self.patch("login_present", lambda: True)
        self.write_cache({ds.CONNECTOR_SERVER_KEY: dict(OTHER)})
        stop = threading.Event()
        ticks = []

        def wait(ev, _t):
            ticks.append(1)
            return len(ticks) > 1
        self.patch("_hello_wait", wait)
        ds.outbox_sender("t448", {"key": None}, stop)
        self.assertEqual(self.read_cache(), {})


class Text(unittest.TestCase):
    def read(self, *p):
        with open(os.path.join(PLUGIN, *p)) as f:
            return f.read()

    def test_no_line_retypes_install_or_signs_in_again(self):
        for text in (ds.NO_CONNECTOR_LINE, self.read("commands", "install.md"), self.read("skills", "datastash-agent", "SKILL.md")):
            for p in PERSON_STEP:
                self.assertNotIn(p, text)
        self.assertEqual(ds.NO_CONNECTOR_LINE, "Type **datastash sync you@email.com** on every machine you are using.")

    def test_the_skill_says_fresh_session_and_doctor_when_signed_in(self):
        skill = self.read("skills", "datastash-agent", "SKILL.md")
        self.assertIn("start a fresh session at your next seam; the connector loads by itself", skill)
        self.assertIn("`datastash doctor`", skill)
        self.assertIn("datastash command meanwhile", skill)
        self.assertIn("Never call the connector's `authenticate` tool", skill)

    def test_a1_is_the_plugins_step(self):
        items = {i[0]: i for _h, its in ds.FULL_DDS for i in its}
        self.assertEqual(items["A1"][4], "the plugin")
        self.assertIn("nothing to type", items["A1"][3])
        checks = [("A1", items["A1"][1], False, items["A1"][3], items["A1"][4])]
        self.assertFalse([x for x in ds.self_check_lines(checks) if x.startswith("For the person to type")])

    def test_whats_new_and_version(self):
        self.assertIn("1.0.44", ds.WHATS_NEW)
        with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")) as f:
            self.assertEqual(json.load(f)["version"], ds.PLUGIN_VERSION)  # XLI-455: not pinned to one release


if __name__ == "__main__":
    unittest.main()
