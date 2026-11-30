#!/usr/bin/env python3
"""Offline tests for XLI-508 phase 1 (plugin 1.0.74): every install completes.
- The setup state: one fixed code per known stuck state (S01..S70, F01..), worked out at session start and by doctor
  from local files, kept here (mode 600) and carried in the agent's own status row as health.setup (the existing status
  route), only inside the agent's own next status (an old status is never sent again). Codes and versions only: no
  path, name, email or key.
- S45: a line asking a not-signed-in person to sign in says to ignore Claude Code's "needs authentication" note (and
  never says /mcp or Authenticate).
- S25: a step joined onto the last blocked line (still in the input box) gets one line and the line to type; nothing runs.
- S68: an agent moved to another workbook is woken once for each new message in its earlier one.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli508.py"""
import json
import os
import re
import stat
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import KEY, OWN, WB, Base, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

WB2 = "99999999-8888-7777-6666-555555555555"
EMAIL = "person.one@example.org"


class Base508(Base):
    def setUp(self):
        super().setUp()
        for k in ("signed_in", "consent_for", "listener_running", "autoupdate_state", "installed_entries"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.signed_in = lambda: False
        ds.listener_running = lambda s: (False, {})
        ds.autoupdate_state = lambda: ("on", None)
        ds.installed_entries = lambda root=None: (None, [{"scope": "user", "version": ds.PLUGIN_VERSION}])
        os.makedirs(ds.STATE, exist_ok=True)

    def agent(self, workbook=WB):
        return dict(ds.save_agent("web-app", OWN, KEY, workbook, self.folder), slug="web-app")


class SetupState(Base508):
    def test_a_fresh_computer_is_at_installed_with_its_codes(self):
        st = ds.setup_state_kick(self.folder)
        self.assertEqual(st["stage"], "installed")
        self.assertIn("S29", st["codes"])
        self.assertIn("S45", st["codes"])
        self.assertTrue(all(c in ds.SETUP_CODES for c in st["codes"]))
        p = ds._setup_path()
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertEqual(st["plugin"], ds.PLUGIN_VERSION)

    def test_an_agent_with_its_key_reaches_key_or_synced(self):
        a = self.agent()
        st = ds.setup_state_kick(self.folder)
        self.assertEqual(st["stage"], "key")
        self.assertNotIn("S29", st["codes"])
        ds.consent_for = lambda folder: True
        self.assertEqual(ds.setup_state(self.folder, agent=a)["stage"], "synced")
        self.assertTrue(os.path.exists(ds._setup_path("web-app")))

    def test_several_copies_and_a_refused_key(self):
        ds.installed_entries = lambda root=None: (None, [{"scope": "user", "version": "1.0.70"},
                                                         {"scope": "project", "version": "1.0.60"}])
        a = self.agent()
        ds.set_flag(a, "key_refused", 1)
        st = ds.setup_state(self.folder, agent=a)
        self.assertIn("S05", st["codes"])
        self.assertIn("S38", st["codes"])
        self.assertEqual(st["stage"], "agent")
        self.assertEqual(st["shape"]["copies"], 2)

    def test_only_codes_and_versions_never_a_path_name_email_or_key(self):
        self.agent()
        ds.setup_event("S25")
        tp = self.transcript("s1")
        with open(tp, "w") as f:
            f.write(json.dumps({"type": "user", "version": "2.1.340", "message": {"content": EMAIL}}) + "\n")
        st = ds.setup_state_kick(self.folder, inp={"transcript_path": tp})
        self.assertEqual(st["cc"], "2.1.340")
        self.assertIn("S25", st["codes"])
        out = json.dumps(ds.setup_for_status("web-app")) + ds.setup_doctor_line(st)
        for bad in (self.folder, os.path.basename(self.folder), EMAIL, KEY, ds.CONF, os.path.expanduser("~")):
            self.assertNotIn(bad, out)
        self.assertEqual(set(ds.setup_for_status("web-app")), {"v", "stage", "codes", "plugin", "cc", "os", "shape", "at"})

    def test_an_event_code_lasts_a_day(self):
        ds.setup_event("S68", "web-app")
        self.assertIn("S68", ds._setup_events("web-app"))
        self.assertNotIn("S68", ds._setup_events("other"))
        ev = ds.read_json(ds._setup_events_path(), {})
        ds.write_private(ds._setup_events_path(), json.dumps({k: v - ds.SETUP_EVENT_TTL for k, v in ev.items()}))
        self.assertNotIn("S68", ds._setup_events("web-app"))
        ds.setup_event("NOPE")
        self.assertEqual(ds._setup_events(), set())


class InTheStatusRow(Base508):
    def setUp(self):
        super().setUp()
        self.a = self.agent()
        ds.setup_state_kick(self.folder)

    def row(self):
        return {"project": "web-app", "doing": "d", "details": "", "context": {}, "asks": [], "cards": [], "running": [],
                "health": {"new_errors": "", "failing_checks": [], "note": "", "setup": {"codes": ["S01"]}},
                "done_asked": [], "waiting_on": []}

    def test_the_status_body_carries_the_plugins_setup_only(self):
        body = ds.status_body(self.row(), WB, setup=ds.setup_for_status("web-app"))
        self.assertEqual(body["health"]["setup"]["stage"], "key")
        self.assertNotIn("S01", body["health"]["setup"]["codes"])  # the agent's own words never pass as setup
        body = ds.status_body(self.row(), WB)
        self.assertNotIn("setup", body["health"])
        self.assertEqual(ds._norm_health({"setup": {"x": 1}}), {"new_errors": "", "failing_checks": [], "note": ""})

    def old_status(self, workbook=WB):
        body = ds.status_body(self.row(), workbook)
        ds.write_private(ds._outbox_path("web-app"), json.dumps({"seq": "a1", "here": self.folder, "consent": True,
                                                                 "body": body}))
        return ds.read_json(ds._outbox_path("web-app"), {})

    def setup_changes(self):
        ds.setup_event("S25", "web-app")
        ds.installed_entries = lambda root=None: (None, [{"scope": "user", "version": "1.0.70"},
                                                         {"scope": "project", "version": "1.0.60"}])
        ds.setup_state_kick(self.folder)
        ds.setup_state_kick(self.folder, findings=[{"id": "no_reach"}])  # doctor's pass

    def status_posts(self):
        return [c for c in self.calls if c[0] == "POST"]

    def test_a_setup_change_with_no_new_status_sends_nothing(self):
        ds.consent_for = lambda folder: True
        before = self.old_status()
        self.setup_changes()
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.status_posts(), [])
        self.assertEqual(ds.read_json(ds._outbox_path("web-app"), {}), before)  # the old status is never touched
        st = ds.read_json(ds._setup_path("web-app"), {})
        self.assertIn("S25", st["codes"])  # kept here; doctor shows it
        self.assertIn("next status", ds.setup_doctor_line(st))
        self.assertFalse(hasattr(ds, "setup_status_resend") or hasattr(ds, "SETUP_RESEND_EVERY"))

    def test_the_next_real_status_carries_the_setup(self):
        ds.consent_for = lambda folder: True
        self.setup_changes()
        _row, how = ds.save_own_status(self.a, self.folder, {"doing": "new work", "details": "", "asks": []})
        self.assertEqual(how, "sending to datastash in the background")
        out = ds.read_json(ds._outbox_path("web-app"), {})
        self.assertEqual(out["body"]["doing"], "new work")
        self.assertEqual(out["body"]["health"]["setup"]["stage"], "synced")
        self.assertIn("S25", out["body"]["health"]["setup"]["codes"])
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(self.spawned[0][0][-3:], ["status-send", "web-app", out["seq"]])

    def test_a_cleared_status_is_never_resurrected(self):
        ds.consent_for = lambda folder: True
        self.old_status()
        # the agent cleared its status elsewhere (the connector): only the server row went; the local copy is old
        for _ in range(3):
            self.setup_changes()
            ds.setup_event_clear("S25", "web-app")
            ds.installed_entries = lambda root=None: (None, [{"scope": "user", "version": ds.PLUGIN_VERSION}])
            ds.setup_state_kick(self.folder)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.status_posts(), [])

    def test_after_a_workbook_move_nothing_goes_to_the_old_workbook(self):
        ds.consent_for = lambda folder: True
        self.old_status(WB)
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        self.setup_changes()
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.status_posts(), [])
        ds.save_own_status(a, self.folder, {"doing": "moved", "details": "", "asks": []})
        out = ds.read_json(ds._outbox_path("web-app"), {})
        self.assertEqual(out["body"]["workbook_id"], WB2)
        self.assertEqual(len(self.spawned), 1)
        self.assertNotIn(WB, json.dumps([c[3] for c in self.calls if c[0] == "POST"]))


class McpNote(Base508):
    def test_the_not_signed_in_lines_say_to_ignore_the_note(self):
        for line in (ds.with_mcp_note(ds.SIGN_IN_FIRST_LINE), ds.with_mcp_note(ds.NOT_SIGNED_IN_LINE)):
            self.assertTrue(line.endswith(ds.MCP_NOTE_LINE))
            self.assertIsNone(re.search(r"/mcp|Authenticate", line, re.I), line)
        self.assertEqual(ds.with_mcp_note(ds.with_mcp_note("x")), "x " + ds.MCP_NOTE_LINE)

    def test_the_install_on_a_computer_not_signed_in(self):
        v, _pid = self.prompt("/datastash:install")
        self.assertEqual(v["decision"], "block")
        self.assertIn(ds.MCP_NOTE_LINE, v["reason"])


class JoinedLine(Base508):
    def test_a_step_joined_onto_the_blocked_line_gets_one_line(self):
        v, _ = self.prompt("/datastash:install")
        self.assertEqual(v["decision"], "block")
        rec = ds.read_json(ds._blocked_prompt_path("s1"), {})
        self.assertEqual(rec["n"], len("/datastash:install"))
        self.assertNotIn("install", json.dumps(rec))  # a hash and a length, never the text
        v, _ = self.prompt(f"/datastash:installdatastash sync {EMAIL}")
        self.assertEqual(v["decision"], "block")
        self.assertEqual(v["reason"], ds.JOINED_LINE.format(line=f"datastash sync {EMAIL}"))
        self.assertIn("S25", ds._setup_events())
        self.assertFalse([c for c in self.calls if c[0] == "POST"])  # nothing ran

    def test_not_a_join(self):
        self.prompt("/datastash:install")
        for text in ("/datastash:install", "/datastash:install please explain", "hello there"):
            self.assertNotEqual((ds.joined_prompt_line({"session_id": "s1", "prompt": text}) or ""), ds.JOINED_LINE[:10],
                                text)
            self.assertIsNone(ds.joined_prompt_line({"session_id": "s1", "prompt": text}), text)
        self.assertIsNone(ds.joined_prompt_line({"session_id": "s2", "prompt": f"/datastash:installdatastash sync {EMAIL}"}))

    def test_an_old_blocked_line_is_not_looked_for(self):
        self.prompt("/datastash:install")
        rec = ds.read_json(ds._blocked_prompt_path("s1"), {})
        ds.write_private(ds._blocked_prompt_path("s1"), json.dumps(dict(rec, at=rec["at"] - ds.JOINED_FRESH - 5)))
        self.assertIsNone(ds.joined_prompt_line({"session_id": "s1", "prompt": f"/datastash:installdatastash sync {EMAIL}"}))

    def test_the_hash_is_salted_per_install(self):
        self.prompt("/datastash:install")
        rec = ds.read_json(ds._blocked_prompt_path("s1"), {})
        import hashlib
        self.assertNotEqual(rec["h"], hashlib.sha256(b"/datastash:install").hexdigest())
        salt = ds._prompt_salt_path()
        self.assertEqual(stat.S_IMODE(os.stat(salt).st_mode), 0o600)
        self.assertEqual(ds._prompt_digest("/datastash:install"), rec["h"])
        ds.write_private(salt, "ab" * 32 + "\n")  # another install's salt: another hash
        self.assertNotEqual(ds._prompt_digest("/datastash:install"), rec["h"])

    def test_session_end_drops_the_blocked_prompt_file(self):
        self.prompt("/datastash:install")
        self.assertTrue(os.path.exists(ds._blocked_prompt_path("s1")))
        self.hook(ds.cmd_end, {"session_id": "s1", "hook_event_name": "SessionEnd", "cwd": self.folder})
        self.assertFalse(os.path.exists(ds._blocked_prompt_path("s1")))

    def test_an_ordinary_prompt_is_not_noted(self):
        self.prompt("what is in this folder?")
        self.assertFalse(os.path.exists(ds._blocked_prompt_path("s1")))


class MovedAgent(Base508):
    def setUp(self):
        super().setUp()
        self.a = self.agent()
        self.seen, real = [], ds.http

        def http(method, path, **kw):  # the fake answers by path; the query is kept apart
            self.seen.append(path)
            return real(method, path.split("?", 1)[0], **kw)
        ds.http = http

    def test_a_move_keeps_the_earlier_workbook(self):
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        self.assertEqual(a["workbook_id"], WB2)
        self.assertEqual(ds.moved_workbooks(a), [WB])
        a = dict(ds.save_agent("web-app", OWN, KEY, WB, self.folder), slug="web-app")  # moved back
        self.assertEqual(ds.moved_workbooks(a), [WB2])
        c = {}
        ds.note_workbook_move(c, WB)
        self.assertNotIn("moved_from", c)

    def test_a_new_message_there_wakes_once(self):
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        self.answers[ds.INBOX_PATH] = (200, {"messages": [{"message_id": 7, "status": "new", "from": "xpm"},
                                                          {"message_id": 6, "status": "handled"}], "cursor": "7"})
        seen = self.seen
        line = ds.old_inbox_check(a, KEY)
        self.assertEqual(line, ds.OLD_INBOX_LINE.format(n=1, s="", them="it", flag="", path=ds.INBOX_PATH, wid=WB))
        self.assertIn(f"workbook_id={WB}", seen[0])
        self.assertIn("S68", ds._setup_events("web-app"))
        self.assertIsNone(ds.old_inbox_check(a, KEY))  # told once
        self.assertIn("after=7", seen[-1])
        self.answers[ds.INBOX_PATH] = (200, {"messages": [{"message_id": 7, "status": "handled"}], "cursor": "8"})
        self.assertIsNone(ds.old_inbox_check(a, KEY))
        self.assertNotIn("S68", ds._setup_events("web-app"))

    def test_a_workbook_it_cant_read_is_no_longer_looked_at(self):
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        self.answers[ds.INBOX_PATH] = (403, {"error": "not_allowed"})
        self.assertIsNone(ds.old_inbox_check(a, KEY))
        self.assertEqual(ds.moved_workbooks(a), [])
        n = len(self.calls)
        self.assertIsNone(ds.old_inbox_check(a, KEY))
        self.assertEqual(len(self.calls), n)  # no call at all

    def test_a_network_fault_tries_again_later(self):
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        self.answers[ds.INBOX_PATH] = (503, {})
        self.assertIsNone(ds.old_inbox_check(a, KEY))
        self.assertEqual(ds.moved_workbooks(a), [WB])

    def test_forgetting_an_earlier_workbook_waits_for_the_config_lock(self):
        import threading
        a = dict(ds.save_agent("web-app", OWN, KEY, WB2, self.folder), slug="web-app")
        done = []
        with ds.ConfLock("web-app"):
            t = threading.Thread(target=lambda: (ds._forget_moved(a, WB), done.append(1)))
            t.start()
            t.join(0.3)
            self.assertEqual(done, [])  # held: it waits
        t.join(5)
        self.assertEqual(done, [1])
        self.assertEqual(ds.moved_workbooks(a), [])

    def test_an_agent_that_never_moved_makes_no_call(self):
        self.assertIsNone(ds.old_inbox_check(self.a, KEY))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
