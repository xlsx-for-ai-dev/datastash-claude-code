#!/usr/bin/env python3
"""Offline tests for XLI-701 (owner 12-05: "remove clean sessions from the product"): delete only.
- A computer that saved a clean sessions choice before this update runs the main session's Bash, Write and Edit.
- The old typed phrases change nothing and get no plugin note; the session start says nothing about it.
- The old local state goes quietly at the first session start: the two consent keys (every other key kept as it was)
  and the three state files.
- Kept as they were: the typed settings' checker and its end-of-turn wait, and the status line's own allow
  (own_status_set_call, ported from the retired clean sessions tests with the same expected results).
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_no_clean_sessions.py"""
import json
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
from test_status import Base, ds  # noqa: E402  (the same harness, plugin copy and fixtures)

ROOT = os.path.join(HERE, "..")
OLD_ON = {"on": True, "at": 1764000000, "version": "1.0.57", "phrase": "on"}
OLD_NO_CODE = {"on": True, "at": 1764000000, "version": "1.0.57", "phrase": "no_code"}
WRITES = {"Edit": {"file_path": "/x/a.py", "old_string": "a", "new_string": "b"},
          "Write": {"file_path": "/x/a.py", "content": "print(1)\n"}}
OLD_PHRASES = ("turn on clean sessions", "no code in sessions", "clean sessions", "turn off clean sessions",
               "dds allow watcher /usr/bin/tail", "datastash allow watcher /usr/bin/tail",
               "dds disallow watcher /usr/bin/tail")
GONE_TEXT = re.compile(r"clean[ -]sessions?|no code in (?:my |the )?sessions?|allow watcher", re.I)


def seed_old_choice(extra=None):
    """The per-person settings file as an older version left it, with clean sessions on (the 1.0.57+ marker)."""
    c = ds.read_json(ds.CONSENT_PATH, {})
    c = c if isinstance(c, dict) else {}
    c["clean_choices"] = {"commands": dict(OLD_ON), "no_code": dict(OLD_NO_CODE)}
    c["clean"] = {"commands": True, "no_code": False, "at": 1}
    c.update(extra or {})
    ds.write_private(ds.CONSENT_PATH, json.dumps(c))
    return c


def call(folder, tool="Bash", tool_input=None, cmd="touch a"):
    return {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": tool_input if tool_input is not None else {"command": cmd}, "tool_use_id": "toolu_1",
            "cwd": folder, "transcript_path": "/nowhere/sess1.jsonl"}


def decision(out):
    return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def all_text(out):
    if not isinstance(out, dict):
        return ""
    return " ".join(str(x) for x in (out.get("systemMessage"), out.get("reason"),
                                       (out.get("hookSpecificOutput") or {}).get("additionalContext")) if x)


class OldChoiceRefusesNothing(Base):
    def setUp(self):
        super().setUp()
        seed_old_choice()

    def test_main_session_bash_runs_with_old_choice_on(self):
        for cmd in ("touch a", "echo hi > f", "npm test", "python3 x.py"):
            self.assertNotEqual(decision(self.hook(ds.cmd_agent_tool, call(self.folder, cmd=cmd))), "deny", cmd)
            bg = {"command": cmd, "run_in_background": True}
            self.assertNotEqual(decision(self.hook(ds.cmd_agent_tool, call(self.folder, tool_input=bg))), "deny", cmd)
        self.assertFalse(os.path.exists(os.path.join(ds.STATE, "clean-refusals.jsonl")))

    def test_main_session_write_and_edit_run_with_old_choice_on(self):
        for tool, ti in WRITES.items():
            self.assertNotEqual(decision(self.hook(ds.cmd_agent_tool, call(self.folder, tool, ti))), "deny", tool)
        self.assertNotEqual(decision(self.hook(ds.cmd_agent_tool, call(self.folder, "Monitor", {
            "command": "tail -f /tmp/x.log", "description": "x"}))), "deny")
        self.assertFalse(os.path.exists(os.path.join(ds.STATE, "clean-refusals.jsonl")))


class OldPhrasesAreInert(Base):
    def test_typed_phrases_change_nothing(self):
        seed_old_choice()
        watchers = os.path.join(ds.CONF, "clean-watchers.json")
        for text in OLD_PHRASES:
            with open(ds.CONSENT_PATH, "rb") as f:
                before = f.read()
            n = len(self.spawned)
            ctx = self.prompt(text) or ""
            out = all_text(self.last_hook)
            for said in (ctx, out):
                self.assertIsNone(GONE_TEXT.search(said), (text, said[:200]))
                self.assertNotIn("checking that you typed it", said, text)
                self.assertNotIn("watcher", said.lower(), text)
            self.assertEqual([a for a in self.spawned[n:] if "status-verify" in a], [], text)
            with open(ds.CONSENT_PATH, "rb") as f:
                self.assertEqual(f.read(), before, text)
            self.assertFalse(os.path.exists(watchers), text)
            self.assertEqual(self.outcomes(), [], text)
            self.assertIsNone(ds.typed_command_kind(text), text)
            self.assertFalse(ds.typed_step_phrase(text), text)


class SessionStart(Base):
    def start(self, sid="sess1"):
        return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder})

    def test_no_clean_note_at_session_start(self):
        seed_old_choice()
        for sid in ("sess1", "sess2"):
            text = all_text(self.start(sid))
            self.assertIsNone(GONE_TEXT.search(text), text[:300])
            for said in ("Commands through subagents", "subagent (Agent tool)", "turned clean"):
                self.assertNotIn(said, text)

    def test_old_state_dropped_other_settings_kept(self):
        c = seed_old_choice({"standing_yes": {"on": False, "at": 5}, "timers": {"on": False, "at": 6}})
        keep = {k: json.dumps(v, sort_keys=True) for k, v in c.items() if k not in ("clean", "clean_choices")}
        self.assertIn("all", keep)
        files = (os.path.join(ds.CONF, "clean-watchers.json"), os.path.join(ds.STATE, "clean-refusals.jsonl"),
                 os.path.join(ds.STATE, "clean-legacy-told"))
        for p in files:
            ds.write_private(p, "[]")
        text = all_text(self.start())
        after = ds.read_json(ds.CONSENT_PATH, {})
        self.assertNotIn("clean", after)
        self.assertNotIn("clean_choices", after)
        self.assertEqual({k: json.dumps(v, sort_keys=True) for k, v in after.items()}, keep)
        for p in files:
            self.assertFalse(os.path.exists(p), p)
        self.assertIsNone(GONE_TEXT.search(text), text[:300])
        with open(ds.CONSENT_PATH, "rb") as f:
            once = f.read()
        self.start("sess2")  # nothing left to drop: the file stays as it is
        with open(ds.CONSENT_PATH, "rb") as f:
            self.assertEqual(f.read(), once)

    def test_a_file_with_nothing_old_is_never_rewritten(self):
        with open(ds.CONSENT_PATH, "rb") as f:
            before = f.read()
        old = time.time() - 100
        os.utime(ds.CONSENT_PATH, (old, old))
        self.start()
        with open(ds.CONSENT_PATH, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertLess(os.path.getmtime(ds.CONSENT_PATH), old + 1)


class NoTextLeft(unittest.TestCase):
    def test_no_clean_text_left(self):
        texts = [("plugins/datastash/scripts/datastash", plugin_source())]
        for rel in ("plugins/datastash/skills/datastash-agent/SKILL.md",
                    "plugins/datastash-app/skills/datastash/SKILL.md", "plugins/datastash/hooks/hooks.json"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                texts.append((rel, f.read()))
        for rel, text in texts:
            hits = [(i + 1, m.group(0)) for i, line in enumerate(text.splitlines(True))
                    for m in GONE_TEXT.finditer(line)]
            self.assertEqual(hits, [], rel)


class TypedSettingsKept(Base):
    """F1-F3: the checker every person setting uses, and the Stop hook's wait for it, stay as they were."""
    def test_standing_yes_off_shows_its_line_in_the_same_turn(self):
        ds.set_standing_yes(True)
        self.prompt("standing yes off")
        self.assertFalse(ds.standing_yes())
        self.assertIn(ds.STANDING_OFF_SAY, " ".join(self.outcomes()) + " " + all_text(self.last_hook))

    def test_a_loosening_setting_checks_then_shows_its_line_at_the_turns_end(self):
        ctx = self.prompt("turn off self-update")
        self.assertIn(ds.CLEAN_CHECKING, ctx)
        out = self.hook(ds.cmd_status_check, {"session_id": "sess1", "hook_event_name": "Stop", "cwd": self.folder,
                                              "stop_hook_active": True})
        self.assertIn(ds.SELF_UPDATE_OFF_SAY, out["systemMessage"])

    def test_the_stop_hook_waits_for_a_settings_check_only_briefly(self):
        self.assertEqual(set(ds.TYPED_WAIT_KINDS), set(ds.PERSON_SETTING_KINDS))
        ds.ensure_dirs()
        ds.write_private(ds._pending_path("pend-0001-x"), json.dumps({"kind": "standing_off", "sid": "sess1",
                                                                     "at": time.time() - 0.05}))
        t = time.time()
        ds.clean_check_wait("sess1", limit=0.5)
        took = time.time() - t
        self.assertGreaterEqual(took, 0.45)  # it waited for the check
        self.assertLess(took, 1.5)


# Ported from the retired test/test_clean.py and test/test_xli477.py (XLI-477, XLI-518): the status line's own
# allow, its accepted shapes and its refused tricks, with the same expected results.
STATUS_ALLOWED = (
    "datastash status-set --same", "datastash status-set -",
    "printf '%s\\n' '{\"doing\": \"x\"}' | datastash status-set -",
    "printf '%s' '{\"doing\": \"x\"}' | datastash status-set -",
    "printf '%s' '{\"doing\": \"x; y\"}' | datastash status-set -",
    "echo '{\"doing\": \"testing $HOME; `x`\"}' | datastash status-set -",
    "echo -n '{\"doing\": \"x\"}' | datastash status-set -",
    "datastash status-set - <<'EOF'\n{\"doing\": \"x; $(not run)\"}\nEOF",
    "cat <<'JSON' | datastash status-set -\n{\"doing\": \"x\"}\nJSON",
    "datastash status-set - <<'EOF'\n{\"doing\": \"x\"}\nEOF\n",
)
STATUS_REFUSED = (
    "datastash status-set - <<'EOF'\n{}\nEOF\ntouch F\nEOF",
    "datastash status-set - <<EOF\n$(touch F)\nEOF",
    "datastash status-set - <<-'EOF'\n{}\n\tEOF\ntouch F",
    "echo '{}' | datastash status-set - ; touch F",
    "echo \"$(touch F)\" | datastash status-set -",
    "printf '%s' '{}' | datastash status-set - ; touch F",
    "printf '%s' '{}' | datastash status-set - | sh",
    "printf '%s' 'a' 'b' | datastash status-set -", "printf \"%s\" '{}' | datastash status-set -",
    "printf '%s' \"$(touch F)\" | datastash status-set -", "printf '%d' '{}' | datastash status-set -",
    "datastash status-set", "datastash status-set - --project", "datastash status-set --bogus",
    "printf '%s\\n' '{\"doing\": \"x\"}' | datastash --agent epm status-set - --project /x/y",
    "datastash --agent epm status-set --same", "./datastash status-set --same",
    "printf '%s' '{}' | datastash status-send", "datastash status-set - < /tmp/s.json",
)


class StatusLineAllowKept(Base):
    def inp(self, cmd, **ti):
        return {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": dict({"command": cmd}, **ti), "cwd": self.folder}

    def test_the_status_line_is_allowed(self):
        self.assertIn("datastash status-set - <<'EOF'", ds.STATUS_REMINDER)  # the reminder's own form is allowed
        for cmd in STATUS_ALLOWED:
            self.assertTrue(ds.own_status_set_call(self.inp(cmd)), repr(cmd))
            self.assertEqual(decision(self.hook(ds.cmd_agent_tool, self.inp(cmd))), "allow", repr(cmd))

    def test_anything_else_is_not_allowed(self):
        for cmd in STATUS_REFUSED:
            self.assertFalse(ds.own_status_set_call(self.inp(cmd)), repr(cmd))
            self.assertNotEqual(decision(self.hook(ds.cmd_agent_tool, self.inp(cmd))), "allow", repr(cmd))
        self.assertFalse(ds.own_status_set_call(self.inp("datastash status-set --same", run_in_background=True)))


if __name__ == "__main__":
    unittest.main()
