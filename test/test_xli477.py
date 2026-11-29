#!/usr/bin/env python3
"""Offline tests for XLI-477 (plugin 1.0.57): clean sessions ships off, never blocks what it must not, and says so.
- Both choices are off unless the person typed the phrase that turned one on (a 1.0.57+ marker per choice); an entry
  saved before 1.0.57 is unset, so off, and the person is told once per computer.
- When it is on, only the main session's own shell commands and file edits are refused: never a subagent at any depth,
  the datastash command (any run of it, status-set in every form), a declared watcher or a read-only lookup.
- Every refusal adds one record to the refusal log (no command text); the first refusal in a session shows the person
  one line; doctor shows the last 24 hours.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli477.py"""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds  # noqa: E402  (the same harness, plugin copy and fixtures)
from test_clean import bash, denied, SECRET_CMD, WRITE_TOOLS  # noqa: E402

PERSON_LINE = ('datastash clean sessions stopped a command in this session. To turn it off, type '
               '"turn off clean sessions".')
DS_ALWAYS = (  # the datastash command, as agents write it: never refused
    "datastash --help", "datastash doctor", "datastash where", "datastash where src/app.py", "datastash status",
    "datastash", "datastash status-set --same", "datastash status-set -", "datastash heartbeat build",
    "datastash api POST /api/v1/agent/rows '{\"tab\": \"t\", \"note\": \"$5 off! `x` #1\"}'",
    "printf '%s\\n' '{\"doing\": \"x\"}' | datastash status-set -",
    "printf '%s' '{\"doing\": \"x\"}' | datastash status-set -",
    "echo '{\"doing\": \"testing $HOME; `x`\"}' | datastash status-set -",
    "echo -n '{\"doing\": \"x\"}' | datastash status-set -",
    "datastash status-set - <<'EOF'\n{\"doing\": \"x; $(not run)\"}\nEOF",
    "cat <<'JSON' | datastash status-set -\n{\"doing\": \"x\"}\nJSON",
    "datastash status-set - <<'EOF'\n{\"doing\": \"x\"}\nEOF\n",
    "datastash doctor 2>&1", '"${CLAUDE_PLUGIN_ROOT}/scripts/datastash" doctor', "datastash --agent epm status-set --same",
    "datastash timer set 06:00 --repeat daily -- 'wake up'",
)
DS_TRICKS = (  # something besides the datastash command would run: refused, and never runs here
    "datastash status-set - <<'EOF'\n{}\nEOF\ntouch F\nEOF",
    "datastash status-set - <<EOF\n$(touch F)\nEOF",
    "datastash status-set - <<-'EOF'\n{}\n\tEOF\ntouch F",
    "cat <<'EOF' | sh\ntouch F\nEOF",
    "echo '{}' | datastash status-set - ; touch F",
    "echo \"$(touch F)\" | datastash status-set -",
    "datastash doctor; touch F", "datastash doctor && touch F", "datastash doctor | sh", "datastash doctor > F",
    "datastash x \"it's\" ';touch F'", "datastash x \\' ;touch F \\'", "datastash $(touch F)", "datastash `touch F`",
    "datastash doctor 2>&1; touch F", "touch F; datastash doctor", "./datastash doctor",
)


def on():
    ds.set_clean(commands=True, phrase="on")


class Default(Base):
    def test_a_fresh_install_refuses_nothing_and_logs_nothing(self):
        for cmd in ("echo hi", "touch a", "npm test", SECRET_CMD):
            self.assertIsNone(self.hook(ds.cmd_agent_tool, bash(cmd=cmd, cwd=self.folder)), cmd)
        for tool, ti in WRITE_TOOLS.items():
            self.assertFalse(denied(self.hook(ds.cmd_agent_tool, bash(tool=tool, tool_input=ti, cwd=self.folder))))
        self.assertFalse(os.path.exists(ds.CLEAN_LOG))
        self.assertEqual(ds.clean_doctor_lines(), [])

    def test_an_old_default_written_entry_is_unset(self):
        # 1.0.56: typing "no code in sessions" saved {"commands": true, "no_code": true}: neither is a 1.0.57 choice
        ds.write_private(ds.CONSENT_PATH, json.dumps({"clean": {"commands": True, "no_code": True, "at": 1}}))
        self.assertEqual(ds.clean_settings(), {"commands": False, "no_code": False})
        self.assertIsNone(self.hook(ds.cmd_agent_tool, bash(cmd="touch a", cwd=self.folder)))

    def test_typing_no_code_never_turns_commands_on(self):
        self.prompt("no code in sessions")
        with open(ds.CONSENT_PATH) as f:
            c = json.load(f)[ds.CLEAN_KEY]
        self.assertEqual(list(c), ["no_code"])
        self.assertEqual(ds.clean_settings(), {"commands": False, "no_code": True})

    def test_the_status_reminder_never_says_subagent(self):
        self.assertNotIn("subagent", ds.STATUS_REMINDER)
        self.assertFalse(hasattr(ds, "STATUS_VIA_SUBAGENT"))

    def test_no_a5_and_no_clean_sessions_in_the_checklist(self):
        ids = [it[0] for _h, items in ds.FULL_DDS for it in items]
        self.assertNotIn("A5", ids)
        text = ds.checklist_text(ds.agent_for(self.folder), self.folder)
        self.assertNotIn("clean sessions", text.lower())
        self.assertNotIn("subagent", text.split("What's new")[-1].lower())


class WhenOn(Base):
    def setUp(self):
        super().setUp()
        on()

    def call(self, cmd=None, **kw):
        return self.hook(ds.cmd_agent_tool, bash(cmd=cmd, cwd=self.folder, **kw) if cmd is not None
                         else bash(cwd=self.folder, **kw))

    def test_the_datastash_command_is_never_refused(self):
        for cmd in DS_ALWAYS:
            self.assertTrue(ds.clean_ds_command_ok(cmd), repr(cmd))
            self.assertFalse(denied(self.call(cmd)), repr(cmd))
            self.assertFalse(denied(self.call(tool_input={"command": cmd, "run_in_background": True})), repr(cmd))
            self.assertFalse(denied(self.call(tool="Monitor", tool_input={"command": cmd, "description": "x"})), repr(cmd))
        ds.set_clean(no_code=True, phrase="no_code")
        for cmd in DS_ALWAYS[:5]:
            self.assertFalse(denied(self.call(cmd)), repr(cmd))

    def test_no_trick_runs_anything_else(self):
        from harness import tmpdir
        d = tmpdir(self, prefix="clean-ds-")
        for cmd in DS_TRICKS:
            self.assertFalse(ds.clean_ds_command_ok(cmd), repr(cmd))
            out = self.call(cmd)
            self.assertTrue(denied(out), repr(cmd))
        for cmd in DS_TRICKS:  # proof the check, not luck, stops them: these really do run touch
            if cmd.startswith(("datastash status-set - <<'EOF'\n{}\nEOF\ntouch", "cat <<'EOF' | sh")):
                subprocess.run(["bash", "-c", cmd.replace("datastash", "true")], cwd=d, capture_output=True, timeout=10)
                self.assertTrue(os.path.exists(os.path.join(d, "F")), repr(cmd))
                os.unlink(os.path.join(d, "F"))

    def test_main_session_commands_and_edits_are_still_refused(self):
        for cmd in ("echo hi", "touch a", "npm test"):
            self.assertTrue(denied(self.call(cmd)), cmd)
        for tool, ti in WRITE_TOOLS.items():
            self.assertTrue(denied(self.call(tool=tool, tool_input=ti)), tool)
        for cmd in ("ls", "git status", "cat a.py"):
            self.assertFalse(denied(self.call(cmd)), cmd)

    def test_subagents_at_any_depth_are_never_refused(self):
        for aid, typ in (("a1", "general-purpose"), ("a1b2c3d4e5", "Explore"), ("nested-2", "general-purpose")):
            for cmd in ("echo hi", "touch a", SECRET_CMD):
                for ti in ({"command": cmd}, {"command": cmd, "run_in_background": True}):
                    inp = bash(cmd=cmd, agent_id=aid, cwd=self.folder, tool_input=ti)
                    inp["agent_type"] = typ
                    self.assertFalse(denied(self.hook(ds.cmd_agent_tool, inp)), (aid, cmd))
            for tool, ti in WRITE_TOOLS.items():
                self.assertFalse(denied(self.hook(ds.cmd_agent_tool, bash(tool=tool, tool_input=ti, agent_id=aid,
                                                                          cwd=self.folder))), tool)
        self.assertFalse(os.path.exists(ds.CLEAN_LOG))

    def test_a_subagent_reaching_a_refusal_is_let_through_and_logged_as_a_bug(self):
        saved = ds.clean_block
        ds.clean_block = lambda inp: ds.CLEAN_DENY  # a future mistake: the check refuses a subagent
        try:
            out = self.hook(ds.cmd_agent_tool, bash(cmd="touch a", agent_id="a1", cwd=self.folder))
        finally:
            ds.clean_block = saved
        self.assertFalse(denied(out))
        recs = ds.clean_refusals()
        self.assertEqual(len(recs), 1)
        self.assertEqual((recs[0]["session"], recs[0]["person_told"]), ("subagent", False))
        self.assertIn("bug", recs[0])
        self.assertIn("BUG", "\n".join(ds.clean_doctor_lines()))

    def test_a_refusal_writes_one_record_with_no_command_text(self):
        os.environ["CLAUDE_PROJECT_DIR"] = "/nowhere/code/my-app"  # Base restores it
        out = self.call(SECRET_CMD)
        self.assertTrue(denied(out))
        with open(ds.CLEAN_LOG) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        rec = json.loads(lines[0])
        self.assertEqual(set(rec), {"at", "t", "folder", "session", "depth", "tool", "action", "program", "choice",
                                    "person_told"})
        self.assertEqual((rec["session"], rec["depth"], rec["tool"], rec["action"], rec["program"], rec["choice"]),
                         ("main", 0, "Bash", "shell command", "curl", "commands"))
        self.assertEqual(rec["folder"], "my-app")
        self.assertTrue(rec["person_told"])
        for leak in ("sk-secret-value", "Authorization", "example.invalid", "/nowhere"):
            self.assertNotIn(leak, lines[0])
        self.assertEqual(os.stat(ds.CLEAN_LOG).st_mode & 0o777, 0o600)

    def test_kinds_of_action_and_no_program_that_could_hold_a_value(self):
        self.call(tool="Edit", tool_input=WRITE_TOOLS["Edit"])
        self.call("TOKEN=abc123 make deploy")
        self.call(tool_input={"command": "echo hi", "run_in_background": True})
        self.call(tool="Monitor", tool_input={"command": "/opt/x/watcher --key abc", "description": "x"})
        recs = ds.clean_refusals()
        self.assertEqual([r["action"] for r in recs], ["file edit", "shell command", "background command",
                                                       "watcher not allowed"])
        self.assertNotIn("program", recs[0])
        self.assertNotIn("program", recs[1])  # TOKEN=abc123 is not a program name
        self.assertEqual((recs[2]["program"], recs[3]["program"]), ("echo", "watcher"))
        self.assertNotIn("abc", json.dumps(recs))
        self.assertNotIn("a.py", json.dumps(recs))

    def test_the_person_sees_one_line_once_per_session(self):
        first = self.call("touch a")
        self.assertEqual(first["systemMessage"], PERSON_LINE)
        self.assertEqual(first["hookSpecificOutput"]["permissionDecisionReason"], ds.CLEAN_BLOCK)
        second = self.call("touch b")
        self.assertTrue(denied(second))
        self.assertNotIn("systemMessage", second)
        other = self.hook(ds.cmd_agent_tool, bash(sid="sess2", tool="Write", tool_input=WRITE_TOOLS["Write"],
                                                  cwd=self.folder))
        self.assertEqual(other["systemMessage"], PERSON_LINE.replace("a command", "a file edit"))
        self.assertEqual([r["person_told"] for r in ds.clean_refusals()], [True, False, True])

    def test_the_agent_text_names_datastash_and_how_to_turn_it_off(self):
        self.assertIn("datastash clean sessions", ds.CLEAN_BLOCK)
        self.assertIn("turn off clean sessions", ds.CLEAN_BLOCK)
        self.assertEqual(ds.clean_phrase(ds.CLEAN_OFF_PHRASE), "off")  # the exact phrase the plugin takes
        self.assertEqual(ds.clean_phrase(ds.CLEAN_ON_PHRASE), "on")

    def test_doctor_shows_the_count_and_the_last_few(self):
        for cmd in ("touch a", "npm test", "make", "rm x"):
            self.call(cmd)
        lines = ds.clean_doctor_lines()
        self.assertTrue(lines[0].startswith("clean sessions refused 4 tool calls in the last 24 hours"))
        self.assertEqual(len(lines), 4)
        self.assertIn("(rm)", lines[-1])
        self.assertNotIn("rm x", "\n".join(lines))
        for name in ("setup_findings", "blocking_findings", "doctor_connector_lines", "doctor_probe_lines",
                     "published_version"):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
            setattr(ds, name, (lambda *a, **k: None) if name == "published_version" else (lambda *a, **k: []))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds.cmd_doctor([]), 0)
        self.assertIn("note: clean sessions refused 4 tool calls", out.getvalue())

    def test_an_old_record_is_not_counted(self):
        ds._clean_log_write({"at": "2026-01-01T00:00:00+0000", "t": 1, "session": "main", "tool": "Bash"})
        self.assertEqual(ds.clean_doctor_lines(), [])

    def test_the_log_rotates(self):
        rec = {"at": "x", "t": 2 ** 31, "session": "main", "tool": "Bash", "pad": "p" * 500}
        while not os.path.exists(ds.CLEAN_LOG + ".1"):
            ds._clean_log_write(rec)
        self.assertLessEqual(os.path.getsize(ds.CLEAN_LOG + ".1"), ds.CLEAN_LOG_MAX + 1024)
        self.assertLess(os.path.getsize(ds.CLEAN_LOG), 2048)
        self.assertGreater(len(ds.clean_refusals()), 100)  # both files are read
        n = len(ds.clean_refusals())
        while os.path.getsize(ds.CLEAN_LOG) <= ds.CLEAN_LOG_MAX:
            ds._clean_log_write(rec)
        ds._clean_log_write(rec)
        self.assertLess(len(ds.clean_refusals()), n * 2 + 10)  # one older file only

    def test_turning_it_off_ends_every_refusal(self):
        self.prompt("turn off clean sessions")
        self.assertIsNone(self.call("touch a"))


class Notice(Base):
    def start(self, sid):
        return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder})

    def test_once_per_computer_for_an_old_on_choice(self):
        ds.write_private(ds.CONSENT_PATH, json.dumps(dict(json.load(open(ds.CONSENT_PATH)),
                                                          clean={"commands": True, "no_code": False, "at": 1})))
        self.assertIn('datastash turned clean sessions off in this update. To turn it back on, type '
                      '"turn on clean sessions".', self.start("s1")["systemMessage"])
        self.assertNotIn("clean sessions", (self.start("s2") or {}).get("systemMessage") or "")

    def test_never_for_an_old_off_choice_or_a_new_person(self):
        self.assertNotIn("clean sessions", (self.start("s1") or {}).get("systemMessage") or "")
        ds.write_private(ds.CONSENT_PATH, json.dumps(dict(json.load(open(ds.CONSENT_PATH)),
                                                          clean={"commands": False, "no_code": False, "at": 1})))
        self.assertIsNone(ds.clean_legacy_line())


if __name__ == "__main__":
    unittest.main()
