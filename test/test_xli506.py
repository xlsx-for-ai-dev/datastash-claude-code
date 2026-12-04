#!/usr/bin/env python3
"""Offline tests for XLI-506 (plugin 1.0.73): datastash updates in a running session, with no restart.
- The copy a session loaded is the launcher: between turns (a real session start, the person's prompt) it
  looks at Claude Code's installed_plugins.json and, when the copy a new session in this folder would load is newer and
  usable (same cache folder, its plugin.json says that version, its script a plain file of this user, no link out),
  records that version for the session and runs it in its place: the same process, the same argv, the same hook input.
  Review 1: a compact SessionStart (mid-turn) only follows; a Stop that ends the turn records for the next turn (no
  exec), a Stop that blocks records nothing; housekeeping keeps each live session's loaded and running copies; a
  linked scripts folder never runs.
- Mid-turn hooks (tool hooks), the listener's start and the datastash command only follow that record, so a turn
  never changes version half-way; nothing switches without the record.
- The person's "turn off self-update" holds (no switch); a development copy never switches; DATASTASH_NO_SWITCH=1 too.
- The listener, between two polls, lets go and starts again on the newer copy (cmd_listen's switch).
- The parts a hook can't change (the hook list, skills, commands, subagents, the connector setup) are compared: when
  the new copy changes one, the session is told once (/reload-plugins), the morning update lists the sessions that
  still need it while they run, and a session whose own hooks run the new version drops the record. Only the
  description text of hooks.json changing is not a hook change.
- `datastash self-update --now` runs the pass at once (not the hour) and says what this session gets.
- doctor names the version the session switched to, from which one and when.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli506.py"""
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import ds, TMP  # noqa: E402

PLUGIN = os.path.join(HERE, "..", "plugins", "datastash")
SID = "sess-506"
FAKE = r'''import json, os, sys
raw = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["DS506_OUT"], "w") as f:
    json.dump({"argv": sys.argv[1:], "stdin": raw, "root": os.environ.get("CLAUDE_PLUGIN_ROOT"),
               "loaded": os.environ.get("DATASTASH_LOADED_ROOT"), "from": os.environ.get("DATASTASH_SWITCHED_FROM"),
               "pid": os.getpid()}, f)
'''


def set_version(root, v):
    p = os.path.join(root, ".claude-plugin", "plugin.json")
    with open(p) as f:
        d = json.load(f)
    d["version"] = v
    with open(p, "w") as f:
        json.dump(d, f)


class Base(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(harness.tmpdir(self, prefix="cc-", dir=TMP))
        self.plugins = os.path.join(self.top, "plugins")
        self.base = os.path.join(self.plugins, "cache", "datastash", "datastash")
        os.makedirs(self.base)
        ign = shutil.ignore_patterns("__pycache__", "*.pyc")
        self.old = os.path.join(self.base, "1.0.73")
        self.new = os.path.join(self.base, "1.0.74")
        shutil.copytree(PLUGIN, self.old, ignore=ign)
        shutil.copytree(PLUGIN, self.new, ignore=ign)
        set_version(self.old, "1.0.73")
        set_version(self.new, "1.0.74")
        with open(os.path.join(self.new, "scripts", "datastash"), "w") as f:
            f.write(FAKE)
        self.installed("1.0.74")
        self.folder = os.path.realpath(harness.tmpdir(self, prefix="proj-", dir=TMP))
        self.out = os.path.join(self.top, "ran.json")
        for n in os.listdir(ds.STATE) if os.path.isdir(ds.STATE) else []:
            if n.startswith("run-version-"):
                os.replace(os.path.join(ds.STATE, n), os.path.join(self.top, n))
        if os.path.exists(ds.CONSENT_PATH):  # self-update on (the default)
            os.replace(ds.CONSENT_PATH, os.path.join(self.top, "old-consent"))
        self.saved = {k: getattr(ds, k) for k in ("PLUGIN_ROOT", "PLUGIN_VERSION")}

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ds, k, v)
        ds._SWITCH_FAILED[:] = []

    def installed(self, version, scope="user"):
        with open(os.path.join(self.plugins, "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {"datastash@datastash": [
                {"scope": scope, "version": version, "installPath": os.path.join(self.base, version)}]}}, f)

    def as_old(self):
        """The test process acts as the 1.0.73 copy in the cache."""
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.old, "1.0.73"

    def run_copy(self, root, args, inp=None, script=("scripts", "datastash"), **env):
        e = dict(os.environ, DS506_OUT=self.out, CLAUDE_PROJECT_DIR=self.folder, **env)
        for k in ("DATASTASH_LOADED_ROOT", "DATASTASH_SWITCHED_FROM", "CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_SESSION_ID",
                  "DATASTASH_NO_SWITCH"):
            if k not in env:
                e.pop(k, None)
        p = subprocess.Popen([sys.executable, os.path.join(root, *script)] + args, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e, cwd=self.folder, text=True)
        out, err = p.communicate(json.dumps(inp) if inp is not None else "", timeout=120)
        ran = None
        if os.path.exists(self.out):
            with open(self.out) as f:
                ran = json.load(f)
            os.replace(self.out, self.out + ".seen")
        return p, ran, out, err

    def hook_inp(self, **kw):
        return dict({"session_id": SID, "cwd": self.folder, "hook_event_name": "UserPromptSubmit", "prompt": "hi"}, **kw)

    def record(self):
        return ds.read_run_version(SID)

    def write_record(self, version="1.0.74", **kw):
        ds.ensure_dirs()
        rec = dict({"version": version, "from": "1.0.73", "loaded_root": self.old, "reload": [], "at": 1, "told": False,
                    "project": self.folder, "pid": os.getpid(), "start": ds._proc_start(os.getpid())}, **kw)
        ds.write_private(ds._run_version_path(SID), json.dumps(rec))


class Boundary(Base):
    def test_a_prompt_runs_the_newer_copy_in_the_same_process_with_the_same_input(self):
        inp = self.hook_inp()
        p, ran, _out, err = self.run_copy(self.old, ["prompt"], inp)
        self.assertIsNotNone(ran, err)
        self.assertEqual(ran["argv"], ["prompt"])
        self.assertEqual(json.loads(ran["stdin"]), inp)
        self.assertEqual(ran["pid"], p.pid)  # exec: the same process Claude Code started
        self.assertEqual(ran["root"], self.new)
        self.assertEqual(ran["loaded"], self.old)
        self.assertEqual(ran["from"], "1.0.73")
        rec = self.record()
        self.assertEqual((rec["version"], rec["from"], rec["loaded_root"], rec["reload"]), ("1.0.74", "1.0.73", self.old, []))

    def test_a_real_session_start_is_a_turn_boundary(self):
        for source in ("startup", "resume", "clear"):
            _p, ran, _o, err = self.run_copy(self.old, ["check"], self.hook_inp(hook_event_name="SessionStart",
                                                                                source=source))
            self.assertEqual((ran or {}).get("argv"), ["check"], err)
            ds._drop(ds._run_version_path(SID))

    def test_a_compact_session_start_mid_turn_never_switches(self):
        for source in ("compact", None):
            _p, ran, _o, _e = self.run_copy(self.old, ["check"], self.hook_inp(hook_event_name="SessionStart",
                                                                                source=source))
            self.assertIsNone(ran)
            self.assertIsNone(self.record())
        _p, ran, _o, _e = self.run_copy(self.old, ["agent-tool"], self.hook_inp(hook_event_name="PreToolUse",
                                                                                 tool_name="Read", tool_input={}))
        self.assertIsNone(ran)  # the rest of that turn stays on the copy it ran

    def test_a_compact_session_start_follows_an_earlier_switch(self):
        self.write_record()
        _p, ran, _o, err = self.run_copy(self.old, ["check"], self.hook_inp(hook_event_name="SessionStart",
                                                                             source="compact"))
        self.assertEqual((ran or {}).get("argv"), ["check"], err)

    def test_a_stop_that_ends_the_turn_records_for_the_next_turn_without_running_it(self):
        _p, ran, _o, err = self.run_copy(self.old, ["status-check"], self.hook_inp(hook_event_name="Stop"))
        self.assertIsNone(ran, err)  # this Stop hook itself still runs the copy the turn ran
        rec = self.record()
        self.assertEqual((rec or {}).get("version"), "1.0.74", err)
        self.assertEqual(rec["loaded_root"], self.old)
        _p, ran, _o, err = self.run_copy(self.old, ["agent-tool"], self.hook_inp(hook_event_name="PreToolUse",
                                                                                   tool_name="Read", tool_input={}))
        self.assertEqual((ran or {}).get("argv"), ["agent-tool"], err)  # the next turn follows it

    def test_a_stop_that_blocks_records_nothing(self):
        self.as_old()
        ds._STOP_SWITCH[:] = [SID, {"cwd": self.folder}]
        self.addCleanup(ds._STOP_SWITCH.clear)
        tee = ds._StopTee(io.StringIO())
        tee.write(json.dumps({"decision": "block", "reason": "status"}) + "\n")
        self.assertTrue(tee.blocked())
        ds.stop_switch_after(tee.blocked())
        self.assertIsNone(self.record())
        tee = ds._StopTee(io.StringIO())
        tee.write(json.dumps({"systemMessage": "x"}) + "\n")
        self.assertFalse(tee.blocked())
        ds.stop_switch_after(False)
        self.assertEqual(self.record()["version"], "1.0.74")

    def test_a_tool_hook_mid_turn_never_switches_without_the_record(self):
        _p, ran, _o, _e = self.run_copy(self.old, ["agent-tool"], self.hook_inp(hook_event_name="PreToolUse",
                                                                                 tool_name="Read", tool_input={}))
        self.assertIsNone(ran)
        self.assertIsNone(self.record())

    def test_tool_hooks_the_listener_and_the_command_follow_the_record(self):
        self.write_record()
        _p, ran, _o, err = self.run_copy(self.old, ["agent-tool"], self.hook_inp(hook_event_name="PreToolUse",
                                                                                   tool_name="Read", tool_input={}))
        self.assertEqual((ran or {}).get("argv"), ["agent-tool"], err)
        _p, ran, _o, err = self.run_copy(self.old, ["listen"], self.hook_inp(hook_event_name="Stop"))
        self.assertEqual((ran or {}).get("argv"), ["listen"], err)
        _p, ran, _o, err = self.run_copy(self.old, ["time-per-card", "hook"], self.hook_inp())
        self.assertEqual((ran or {}).get("argv"), ["time-per-card", "hook"], err)
        _p, ran, _o, err = self.run_copy(self.old, ["where"], None, script=("scripts", "cli", "datastash"),
                                         CLAUDE_CODE_SESSION_ID=SID)
        self.assertEqual((ran or {}).get("argv"), ["where"], err)
        self.assertEqual(ran["stdin"], "")

    def test_self_update_off_holds(self):
        ds.set_self_update(False)
        self.addCleanup(ds.set_self_update, True)
        _p, ran, _o, _e = self.run_copy(self.old, ["prompt"], self.hook_inp())
        self.assertIsNone(ran)
        self.assertIsNone(self.record())

    def test_no_switch_env_holds(self):
        _p, ran, _o, _e = self.run_copy(self.old, ["prompt"], self.hook_inp(), DATASTASH_NO_SWITCH="1")
        self.assertIsNone(ran)

    def test_an_older_or_same_installed_copy_never_runs(self):
        self.installed("1.0.73")
        _p, ran, _o, _e = self.run_copy(self.old, ["prompt"], self.hook_inp())
        self.assertIsNone(ran)
        self.assertIsNone(self.record())


class Target(Base):
    def test_a_development_copy_never_switches(self):
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = os.path.realpath(PLUGIN), "1.0.73"
        self.assertIsNone(ds.switch_target(self.folder))
        self.write_record()
        self.assertIsNone(ds.follow_target(SID))

    def test_the_copy_must_be_whole_and_say_its_version(self):
        self.as_old()
        self.assertEqual(ds.switch_target(self.folder), ("1.0.74", self.new))
        set_version(self.new, "1.0.75")  # a folder whose plugin.json says another version
        self.assertIsNone(ds.switch_target(self.folder))
        set_version(self.new, "1.0.74")
        os.replace(os.path.join(self.new, "scripts", "datastash"), os.path.join(self.top, "moved"))
        self.assertIsNone(ds.switch_target(self.folder))

    def test_a_linked_scripts_folder_never_runs(self):
        self.as_old()
        scripts = os.path.join(self.new, "scripts")
        elsewhere = os.path.join(self.top, "scripts-elsewhere")
        os.replace(scripts, elsewhere)
        os.symlink(elsewhere, scripts)
        self.assertIsNone(ds.switch_target(self.folder))

    def test_a_link_out_of_the_cache_never_runs(self):
        self.as_old()
        elsewhere = os.path.join(self.top, "elsewhere")
        os.replace(self.new, elsewhere)
        os.symlink(elsewhere, self.new)
        self.assertIsNone(ds.switch_target(self.folder))

    def test_a_project_copy_counts_only_in_its_folder(self):
        self.as_old()
        with open(os.path.join(self.plugins, "installed_plugins.json"), "w") as f:
            json.dump({"plugins": {"datastash@datastash": [
                {"scope": "project", "projectPath": os.path.join(self.top, "other"), "version": "1.0.74"},
                {"scope": "user", "version": "1.0.73"}]}}, f)
        self.assertIsNone(ds.switch_target(self.folder))

    def test_the_listener_sees_the_switch_between_polls(self):
        self.as_old()
        self.assertFalse(ds.listener_switch_due(SID))
        self.write_record()
        self.assertTrue(ds.listener_switch_due(SID))
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.new, "1.0.74"  # the listener runs 1.0.74 already
        self.assertFalse(ds.listener_switch_due(SID))

    def test_cmd_listen_starts_again_on_the_newer_copy(self):
        calls, results = [], ["switch", 0]
        saved = ds._listen_start, ds.listener_switch, ds._session_pid
        self.addCleanup(lambda: (setattr(ds, "_listen_start", saved[0]), setattr(ds, "listener_switch", saved[1]),
                                 setattr(ds, "_session_pid", saved[2])))
        ds._listen_start = lambda inp, printer, forced: results.pop(0)
        ds.listener_switch = lambda sid, argv: calls.append(sid)
        ds._session_pid = lambda: None
        old = sys.stdin
        sys.stdin = io.StringIO(json.dumps({"session_id": SID}))
        try:
            self.assertEqual(ds.cmd_listen([]), 0)
        finally:
            sys.stdin = old
        self.assertEqual(calls, [SID])

    def test_a_session_on_the_new_version_itself_drops_the_record(self):
        self.write_record()
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.new, "1.0.74"  # its own hooks start from 1.0.74 now (/reload-plugins)
        os.environ.pop("DATASTASH_LOADED_ROOT", None)
        self.assertIsNone(ds.boundary_switch(SID, {"cwd": self.folder}))
        self.assertIsNone(self.record())


class Reload(Base):
    def test_only_parts_claude_code_reads_at_start_count(self):
        self.assertEqual(ds.reload_parts(self.old, self.new), [])
        hooks = os.path.join(self.new, "hooks", "hooks.json")
        with open(hooks) as f:
            d = json.load(f)
        d["description"] += " 1.0.74: more words."
        with open(hooks, "w") as f:
            json.dump(d, f)
        self.assertEqual(ds.reload_parts(self.old, self.new), [])  # the description is not a hook
        with open(os.path.join(self.new, "skills", "datastash-agent", "SKILL.md"), "a") as f:
            f.write("\nnew line\n")
        self.assertEqual(ds.reload_parts(self.old, self.new), ["skills"])
        d["hooks"]["Stop"][0]["hooks"].pop()
        with open(hooks, "w") as f:
            json.dump(d, f)
        with open(os.path.join(self.new, ".mcp.json"), "a") as f:
            f.write("\n")
        self.assertEqual(ds.reload_parts(self.old, self.new), ["hooks", "skills", "connector"])

    def test_the_switch_records_what_waits_and_says_it_once(self):  # noqa: D102
        with open(os.path.join(self.new, "commands", "install.md"), "a") as f:
            f.write("\nmore\n")
        _p, ran, _o, err = self.run_copy(self.old, ["prompt"], self.hook_inp())
        self.assertIsNotNone(ran, err)
        self.assertEqual(self.record()["reload"], ["commands"])
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.new, "1.0.74"  # the 1.0.74 copy, now running the prompt
        person, ai = ds.reload_told(SID)
        self.assertIn("/reload-plugins", person)
        self.assertIn("slash commands", person)
        self.assertNotIn("restart", person.replace("no restart", ""))
        self.assertEqual(person, "datastash updated to v1.0.74 in this session, with no restart. Its new slash commands "
                                 "load with /reload-plugins: type /reload-plugins here (or start a new session).")
        for want in ("stop at the nearest safe point", "save your results, status and memory", "restart at once",
                     "resume from what you saved"):
            self.assertIn(want, ai)  # XLI-688: an agent alone saves and restarts at once, not at a later seam
        self.assertNotIn("next seam", ai)
        self.assertNotIn("never mid-work", ai)
        self.assertIsNone(ds.reload_told(SID))  # once
        _p, ran, _o, err = self.run_copy(self.old, ["prompt"], self.hook_inp())  # the next turn: same version, same parts
        self.assertTrue(self.record()["told"])

    def test_no_line_when_nothing_waits(self):
        self.write_record(reload=[])
        ds.PLUGIN_VERSION = "1.0.74"
        self.assertIsNone(ds.reload_told(SID))

    def test_the_morning_update_lists_live_sessions_until_done(self):
        self.assertEqual(ds.reload_report_lines(), [])
        self.write_record(reload=["skills", "connector"])
        lines = ds.reload_report_lines()
        self.assertEqual(len(lines), 1)
        self.assertIn("datastash 1.0.74", lines[0])
        self.assertIn("/reload-plugins", lines[0])
        self.assertIn("skill text and connector setup", lines[0])
        self.assertIn(os.path.basename(self.folder), lines[0])
        text = ds.dds_update_text({"own": {}, "agents": []})
        self.assertIn(lines[0], text)
        self.write_record(reload=[])
        self.assertEqual(ds.reload_report_lines(), [])
        self.assertNotIn("reload-plugins", ds.dds_update_text({"own": {}, "agents": []}))

    def test_an_ended_session_is_never_listed(self):
        self.write_record(reload=["skills"], pid=2 ** 22 + 12345, start="gone")
        self.assertEqual(ds.reload_report_lines(), [])
        self.assertIsNone(self.record())  # its record went

    def test_session_end_drops_the_record(self):
        self.write_record()
        old = sys.stdin
        sys.stdin = io.StringIO(json.dumps({"session_id": SID}))
        try:
            ds.cmd_end([])
        finally:
            sys.stdin = old
        self.assertIsNone(self.record())


class NowAndDoctor(Base):
    def test_self_update_now_skips_only_the_hour_and_says_what_this_session_gets(self):
        self.as_old()
        seen = []
        saved = ds.self_update_locked
        self.addCleanup(setattr, ds, "self_update_locked", saved)
        ds.self_update_locked = lambda tidy=True, force=False, **kw: seen.append(force) or "updated"
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_self_update(["--now"])
        self.assertEqual(seen, [True])
        self.assertIn("v1.0.74 is installed", out.getvalue())
        self.assertIn("no restart", out.getvalue())
        self.installed("1.0.73")
        ds.self_update_locked = lambda tidy=True, force=False, **kw: "current"
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_self_update(["--now"])
        self.assertIn("newest reviewed release", out.getvalue())

    def test_self_update_now_respects_off(self):
        ds.set_self_update(False)
        self.addCleanup(ds.set_self_update, True)
        saved = ds.self_update_locked
        self.addCleanup(setattr, ds, "self_update_locked", saved)
        ds.self_update_locked = lambda **k: self.fail("ran while off")
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_self_update(["--now"])
        self.assertIn("Self-update is off", out.getvalue())

    def test_force_skips_the_hour_but_not_off(self):
        ds.write_private(ds.SELF_UPDATE_FILE, json.dumps({"checked_at": 10 ** 10 - 5, "result": "current"}))
        self.assertEqual(ds.self_update(now=10 ** 10), "recent")
        self.assertNotEqual(ds.self_update(now=10 ** 10, force=True), "recent")
        ds.set_self_update(False)
        self.addCleanup(ds.set_self_update, True)
        self.assertEqual(ds.self_update(now=10 ** 10, force=True), "off")

    def test_doctor_names_the_switch(self):
        self.write_record(reload=["skills"], at=1764460800)
        ds.PLUGIN_VERSION = "1.0.74"
        lines = ds.switched_doctor_lines(SID)
        self.assertEqual(lines[0][0], "ok")
        self.assertIn("runs datastash 1.0.74; switched from 1.0.73 at", lines[0][1])
        self.assertIn("/reload-plugins", lines[1][1])
        ds.PLUGIN_VERSION = "1.0.73"
        self.assertEqual(ds.switched_doctor_lines(SID), [])

    def test_tidy_keeps_the_copy_a_switched_session_loaded(self):
        older = os.path.join(self.base, "1.0.72")
        shutil.copytree(self.old, older)
        set_version(older, "1.0.72")
        self.write_record(loaded_root=older)
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.new, "1.0.74"
        env = os.environ.pop("CLAUDE_PLUGIN_ROOT", None)
        try:
            moved = ds.tidy_old_versions()
        finally:
            if env is not None:
                os.environ["CLAUDE_PLUGIN_ROOT"] = env
        self.assertNotIn("1.0.72", moved)
        self.assertTrue(os.path.isdir(older))
        self.assertIn("1.0.73", moved)  # not installed, not loaded by a running session: moved aside as before

    def test_tidy_keeps_the_copy_a_switched_session_runs_now(self):
        newest = os.path.join(self.base, "1.0.75")
        shutil.copytree(self.new, newest)
        set_version(newest, "1.0.75")
        self.installed("1.0.75")
        self.write_record(version="1.0.74", loaded_root=self.old)  # loaded 1.0.73, switched to 1.0.74
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = newest, "1.0.75"  # another session's pass, from 1.0.75
        env = os.environ.pop("CLAUDE_PLUGIN_ROOT", None)
        try:
            moved = ds.tidy_old_versions()
        finally:
            if env is not None:
                os.environ["CLAUDE_PLUGIN_ROOT"] = env
        self.assertEqual(moved, [])
        for v in ("1.0.73", "1.0.74", "1.0.75"):
            self.assertTrue(os.path.isdir(os.path.join(self.base, v)), v)


if __name__ == "__main__":
    unittest.main()
