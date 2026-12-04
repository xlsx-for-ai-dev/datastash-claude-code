#!/usr/bin/env python3
"""Offline tests for XLI-518 (plugin 1.0.89): polish from XPM's first night on its own plugin (12-01), plus the XLI-515
and XLI-516 review leftovers.
1. A checked setting's line that is still waiting when its turn ended shows at the next prompt.
2. A typed command split across two lines ("datastash" then "allow watcher PATH") still works.
3. A tighten-only change (clean sessions on, no code in sessions, the standing yes off, timers off, saving off) applies
   at once with its line in the same turn; the typed check runs behind it and undoes a line that was not the person's.
   Loosening keeps waiting for the check.
4. The status reminder is never a Stop hook block ("Stop hook reported a problem"): it comes with the next prompt or tool
   call; the agent's own status line needs no permission dialog and runs in a clean session's main session.
5. A clean session's first refusal of a background watcher says the exact allow line once.
6. A typed /datastash:install after an automatic setup clears the made record (the prompt path too); on the connector's
   install a CLAUDE.md name never links an agent the account already has.
7. doctor's and the refusal's step agree; the key-heal help names the prompt hook; a mid-session replacement is told at
   the next prompt.
9. An agent of this computer whose key was refused and not healed is labelled "cut off since MM-DD" in the status list.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_plugin_polish_1201.py"""
import io
import json
import os
import stat
import sys
import time
import unittest
import uuid
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import EXAMPLE, Base, ds  # noqa: E402
from test_xli515 import STRAY, Base515  # noqa: E402
from test_install import TOOL  # noqa: E402
import harness  # noqa: E402
from computer_fixture import MovedOnComputer, session_in  # noqa: E402  (XLI-584: the computer sign-in fixture)

TMP = harness.CONF


def program(test, name="wake-watch"):
    d = os.path.realpath(harness.tmpdir(test, prefix="bin-", dir=TMP))
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(p, stat.S_IRWXU)
    return p


class SplitLines(Base):
    """Item 2."""

    def test_the_parsers_read_two_lines_as_one_command(self):
        self.assertEqual(ds.watcher_phrase("datastash\nallow watcher /usr/bin/true --x"), ("allow", "/usr/bin/true --x"))
        self.assertEqual(ds.watcher_phrase("datastash allow\nwatcher /usr/bin/true"), ("allow", "/usr/bin/true"))
        self.assertIsNone(ds.watcher_phrase("datastash allow watcher /usr/bin/true\nrm -rf x"))  # the path's line only
        self.assertEqual(ds.onboard_phrase("datastash\nsync"), "sync")
        self.assertTrue(ds.SYNC_EMAIL_RE.fullmatch("datastash\nsync you@example.org"))
        self.assertTrue(ds.INSTALL_RE.fullmatch("datastash\ninstall"))
        self.assertTrue(ds.keep_phrase("Keep my agents' status and what I tell them\nto remember in datastash"))
        self.assertEqual(ds.clean_phrase("turn on\nclean sessions"), "on")

    def test_a_watcher_allowed_from_two_lines(self):
        ds.set_clean(commands=True, phrase="on")
        path = program(self)
        self.prompt(f"datastash\nallow watcher {path} --once")
        self.assertEqual([(w["path"], w["args"]) for w in ds.watchers()], [(path, ["--once"])])


class TightenNow(Base):
    """Item 3 (and item 1 for these changes: the line shows in the same turn)."""

    def raw_prompt(self, text, sid="sess1"):
        """Only the prompt hook (no transcript entry yet, no check run): what is true while the turn runs."""
        pid = str(uuid.uuid4())
        inp = {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit", "cwd": self.folder,
               "prompt_id": pid, "transcript_path": self.transcript(sid)}
        return self.hook(ds.cmd_prompt, inp), pid

    def test_clean_sessions_on_applies_before_the_check_with_its_line(self):
        out, _pid = self.raw_prompt("turn on clean sessions")
        self.assertEqual(ds.clean_settings(), {"commands": True, "no_code": False})
        self.assertIn("Clean sessions for all your agents", out["systemMessage"])
        self.assertTrue(out["systemMessage"].startswith("datastash: "))
        self.assertIn("made the change at once", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("Commands through subagents is on", out["hookSpecificOutput"]["additionalContext"])

    def test_each_tighten_kind_applies_at_once(self):
        ds.record_sessions(True)
        ds.set_timers(True, "sync")
        ds.set_standing_yes(True)
        for text, done in (("no code in sessions", lambda: ds.clean_settings()["no_code"]),
                           ("standing yes off", lambda: ds.standing_yes() is False),
                           ("turn off timers", lambda: ds.timers_rule() == ds.TIMERS_OFF_RULE),
                           ("do not save my sessions", lambda: ds.sessions_on() is False)):
            out, _pid = self.raw_prompt(text)
            self.assertTrue(done(), text)
            self.assertTrue(out.get("systemMessage"), text)

    def test_loosening_still_waits_for_the_check(self):
        ds.set_clean(commands=True, no_code=True, phrase="on")
        for text in ("turn off clean sessions", "code in sessions"):
            out, _pid = self.raw_prompt(text)
            self.assertEqual(ds.clean_settings(), {"commands": True, "no_code": True}, text)
            self.assertIn(ds.CLEAN_CHECKING, out["hookSpecificOutput"]["additionalContext"])
        ds.set_standing_yes(False)
        self.raw_prompt("turn on the standing yes")
        self.assertFalse(ds.standing_yes())
        for kind in ("clean_off", "clean_code", "standing_on", "timers_on", "self_update_off", "self_update_on",
                     "logout", "cli_off", "tpc_off", "leave_off", "sync", "chats"):
            self.assertNotIn(kind, ds.TIGHTEN_NOW_KINDS)

    def test_a_forged_tighten_is_undone_by_the_check_behind_it(self):
        self.forged({"session_id": "sess1", "prompt": "turn on clean sessions", "hook_event_name": "UserPromptSubmit",
                     "cwd": self.folder, "prompt_id": str(uuid.uuid4()), "transcript_path": self.transcript("sess1")})
        self.assertEqual(ds.clean_settings(), {"commands": False, "no_code": False})
        self.assertEqual(self.outcomes(), [ds.TIGHTEN_UNDONE_LINE])
        ds.record_sessions(True)
        self.prompt("do not save my sessions", writer=self.headless)
        self.assertTrue(ds.sessions_on())
        self.assertEqual(self.outcomes(), [ds.NOT_PERSON_LINE])
        self.assertFalse(ds.grant_ok("chats_off", "sess1"))  # its one connector call is closed again

    def test_the_undo_never_takes_back_a_later_change(self):
        shape = ds._Shape(("sess1", os.path.realpath(self.transcript("sess1")), str(uuid.uuid4())), self.folder)
        self.assertTrue(ds.tighten_now(shape, "clean_on", "turn on clean sessions"))
        ds.set_clean(no_code=True)  # the person's own later change
        self.assertFalse(ds.tighten_undo({"kind": "clean_on", "sid": "sess1", "pid": shape[2]}))
        self.assertEqual(ds.clean_settings(), {"commands": True, "no_code": True})

    def test_the_person_gate_still_refuses_first(self):
        real = ds.gate_refused
        self.addCleanup(setattr, ds, "gate_refused", real)
        ds.gate_refused = lambda prompt: "headless"
        shape = ds._Shape(("sess1", os.path.realpath(self.transcript("sess1")), str(uuid.uuid4())), self.folder)
        self.assertIsNone(ds.tighten_now(shape, "clean_on", "turn on clean sessions"))
        self.assertEqual(ds.clean_settings(), {"commands": False, "no_code": False})

    def test_a_waiting_line_shows_at_the_next_prompt(self):
        """Item 1: a checked change's line still waiting (its turn's Stop hook ended first) reaches the person."""
        ds.add_outcome("sess1", "Clean sessions is off for all your agents.")
        out, _pid = self.raw_prompt("what's next on the card?")
        self.assertIn("datastash: Clean sessions is off for all your agents.", out["systemMessage"])
        self.assertEqual(self.outcomes(), [])


class Reminder(MovedOnComputer, Base):
    """Item 4."""
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_the_stop_hook_never_blocks_and_the_next_prompt_carries_it",
    )

    def turn_with_tools(self, sid="sess1"):
        ds.turn_started(sid)
        time.sleep(0.01)
        self.hook(ds.cmd_agent_tool, {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash",
                                      "tool_input": {"command": "python3 -m pytest -q"}, "cwd": self.folder})
        ds._drop(ds._written_path("web-app"))  # no status from this machine yet: worth one

    def test_the_stop_hook_never_blocks_and_the_next_prompt_carries_it(self):
        self.turn_with_tools()
        out = self.hook(ds.cmd_status_check, {"session_id": "sess1", "cwd": self.folder, "stop_hook_active": False})
        self.assertNotEqual((out or {}).get("decision"), "block")
        self.assertNotIn(ds.STATUS_REMINDER, json.dumps(out))
        ctx = self.prompt("go on")
        self.assertIn(ds.STATUS_REMINDER, ctx)
        self.assertIsNone(ds.take_status_remind("sess1"))  # once

    def test_or_the_next_tool_call(self):
        ds.status_remind_due("sess1")
        out = self.hook(ds.cmd_agent_tool, {"session_id": "sess1", "hook_event_name": "PostToolUse", "tool_name": "Read",
                                            "tool_input": {"file_path": "/x"}, "cwd": self.folder})
        self.assertIn(ds.STATUS_REMINDER, out["hookSpecificOutput"]["additionalContext"])

    def test_a_status_written_since_drops_it(self):
        ds.status_remind_due("sess1", "web-app")
        old = time.time() - 5
        os.utime(ds._turn_path("sess1", ".remind"), (old, old))
        ds.write_private(ds._written_path("web-app"), "{}")
        self.assertIsNone(ds.take_status_remind("sess1"))

    def test_an_old_due_reminder_is_dropped(self):
        ds.status_remind_due("sess1")
        old = time.time() - ds.STATUS_REMIND_FRESH - 5
        os.utime(ds._turn_path("sess1", ".remind"), (old, old))
        self.assertIsNone(ds.take_status_remind("sess1"))

    def test_the_status_line_needs_no_approval(self):
        heredoc = "datastash status-set - <<'EOF'\n{\"doing\": \"it's the fix\"}\nEOF"
        for cmd in (heredoc, "printf '%s' '{\"doing\": \"x\"}' | datastash status-set -", "datastash status-set --same",
                    "echo '{}' | datastash status-set - --project /x/y"):
            inp = {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": cmd, "description": "status"}, "cwd": self.folder}
            self.assertTrue(ds.own_status_set_call(inp), cmd)
            out = self.hook(ds.cmd_agent_tool, inp)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow", cmd)
        for cmd in ("datastash status-set - ; touch x", "datastash --agent epm status-set --same",
                    "printf '%s' '{}' | datastash status-send", "datastash status-set - < /tmp/s.json",
                    "cd /tmp && datastash status-set --same", "datastash status-set",
                    "printf '%s' \"$(id)\" | datastash status-set -", "datastash api POST /api/v1/agent/status '{}'"):
            inp = {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": cmd}, "cwd": self.folder}
            self.assertFalse(ds.own_status_set_call(inp), cmd)
        bg = {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
              "tool_input": {"command": "datastash status-set --same", "run_in_background": True}}
        self.assertFalse(ds.own_status_set_call(bg))

    def test_the_reminders_own_form_runs_in_a_clean_main_session(self):
        ds.set_clean(commands=True, no_code=True, phrase="on")
        cmd = "datastash status-set - <<'EOF'\n{\"doing\": \"x\"}\nEOF"
        self.assertIn("datastash status-set - <<'EOF'", ds.STATUS_REMINDER)
        out = self.hook(ds.cmd_agent_tool, {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                            "tool_input": {"command": cmd}, "cwd": self.folder})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")
        out = self.hook(ds.cmd_agent_tool, {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                                            "tool_input": {"command": "touch a"}, "cwd": self.folder})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")  # clean sessions is not weakened


class OwnProgramOnly(Base):
    """1.0.89 review: the status line's allow, and clean sessions' datastash rule, only for the plugin's own command,
    never a `datastash` a repo ships on PATH."""

    def setUp(self):
        super().setUp()
        self.cli = os.path.join(os.path.dirname(os.path.realpath(ds.__file__)), "cli")
        self.repo = os.path.realpath(harness.tmpdir(self, prefix="repo-", dir=TMP))
        os.makedirs(os.path.join(self.repo, "bin"))
        self.fake = os.path.join(self.repo, "bin", "datastash")
        with open(self.fake, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(self.fake, stat.S_IRWXU)
        old = os.environ.get("PATH", "")
        self.base = os.pathsep.join(e for e in old.split(os.pathsep) if e and os.path.isabs(e) and not ds._old_cli_entry(e)
                                    and e != self.cli)  # no other datastash copy on the base PATH
        self.addCleanup(os.environ.__setitem__, "PATH", old)

    def call(self, cmd, cwd=None):
        return {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": cmd}, "cwd": cwd or self.repo}

    def approved(self, cmd="datastash status-set --same", cwd=None):
        return ds.own_status_set_call(self.call(cmd, cwd))

    def test_the_plugins_own_command_is_still_approved(self):
        for path in (f"{self.cli}:{self.base}", self.base):  # absent: the session start puts it first
            os.environ["PATH"] = path
            self.assertTrue(self.approved(), path)
            self.assertTrue(self.approved("echo '{}' | datastash status-set -"), path)
        self.assertTrue(self.approved(f"{os.path.realpath(ds.__file__)} status-set --same"))
        self.assertTrue(self.approved('"${CLAUDE_PLUGIN_ROOT}/scripts/datastash" status-set --same'))
        out = self.hook(ds.cmd_agent_tool, self.call("datastash status-set --same"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_a_relative_path_entry_in_front_is_never_approved(self):
        for entry in ("./bin", "bin", "."):
            cwd = self.repo if entry != "." else os.path.join(self.repo, "bin")
            os.environ["PATH"] = f"{entry}:{self.cli}:{self.base}"
            self.assertFalse(self.approved(cwd=cwd), entry)
            out = self.hook(ds.cmd_agent_tool, self.call("datastash status-set --same", cwd))
            self.assertNotEqual(((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), "allow", entry)
            self.assertNotEqual(((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), "deny", entry)
        os.environ["PATH"] = f":{self.cli}:{self.base}"  # an empty entry is the cwd
        self.assertFalse(self.approved(cwd=os.path.join(self.repo, "bin")))
        os.environ["PATH"] = f"./bin:{self.cli}:{self.base}"
        call = self.call("datastash status-set --same")
        call.pop("cwd")
        self.assertFalse(ds.own_status_set_call(call))  # no cwd: a relative entry can't be checked
        os.environ["PATH"] = f"./nothing-here:{self.cli}:{self.base}"
        self.assertFalse(self.approved())  # 1.0.90 (XLI-517 a): any relative entry at all, even an empty one: never
        os.environ["PATH"] = f"{self.base}:./bin"
        self.assertFalse(self.approved())

    def test_an_absolute_repo_folder_in_front_is_never_approved(self):
        os.environ["PATH"] = f"{self.repo}/bin:{self.cli}:{self.base}"
        self.assertFalse(self.approved())
        self.assertFalse(self.approved(f"{self.fake} status-set --same"))
        os.environ["PATH"] = f"{self.cli}:{self.base}"
        self.assertFalse(self.approved(f"{self.fake} status-set --same"))
        self.assertFalse(self.approved(f"python3 {self.fake} status-set --same"))
        os.environ["CLAUDE_PLUGIN_ROOT"] = self.repo
        self.addCleanup(os.environ.pop, "CLAUDE_PLUGIN_ROOT", None)
        self.assertFalse(self.approved('"${CLAUDE_PLUGIN_ROOT}/scripts/datastash" status-set --same'))

    def test_a_symlink_counts_as_what_it_points_to(self):
        links = os.path.join(self.repo, "links")
        os.makedirs(links)
        os.symlink(self.fake, os.path.join(links, "datastash"))
        os.environ["PATH"] = f"{links}:{self.cli}:{self.base}"
        self.assertFalse(self.approved())
        os.replace(os.path.join(links, "datastash"), os.path.join(self.repo, "old-link"))
        os.symlink(os.path.join(self.cli, "datastash"), os.path.join(links, "datastash"))
        self.assertTrue(self.approved())  # the plugin's own command by another name runs the plugin's code
        os.environ["PATH"] = f"./links:{self.cli}:{self.base}"
        self.assertFalse(self.approved())  # still a relative entry in front
        os.symlink(self.fake, os.path.join(self.repo, "bin", "ds-link"))
        self.assertFalse(self.approved(f"{self.repo}/bin/ds-link status-set --same"))

    def test_a_clean_session_refuses_a_repos_datastash(self):
        ds.set_clean(commands=True, no_code=False, phrase="on")
        heredoc = "datastash status-set - <<'EOF'\n{\"doing\": \"x\"}\nEOF"
        for path in (f"./bin:{self.cli}:{self.base}", f"{self.repo}/bin:{self.cli}:{self.base}"):
            os.environ["PATH"] = path
            for cmd in ("datastash status", "datastash doctor", heredoc, "datastash status-set --same"):
                out = self.hook(ds.cmd_agent_tool, self.call(cmd))
                self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", (path, cmd))
            self.assertFalse(ds.clean_command_ok("Monitor", {"command": "datastash watch"}, cwd=self.repo))
        os.environ["PATH"] = f"{self.cli}:{self.base}"
        for cmd in ("datastash status", "datastash doctor", heredoc):
            out = self.hook(ds.cmd_agent_tool, self.call(cmd))
            self.assertNotEqual(((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision"), "deny", cmd)
        self.assertTrue(ds.clean_command_ok("Monitor", {"command": "datastash watch"}, cwd=self.repo))
        self.assertTrue(ds.clean_command_ok("Bash", {"command": "ls -la"}, cwd=self.repo))  # lookups unchanged


class WatcherHint(Base):
    """Item 5."""

    def test_the_first_refusal_says_the_exact_allow_line_once(self):
        ds.set_clean(commands=True, phrase="on")
        path = program(self)
        inp = {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Monitor",
               "tool_input": {"command": f"{path} --wake 30"}, "cwd": self.folder}
        out = self.hook(ds.cmd_agent_tool, inp)
        hs = out["hookSpecificOutput"]
        self.assertEqual(hs["permissionDecision"], "deny")
        self.assertIn(f"type: dds allow watcher {path} --wake 30", out["systemMessage"])
        self.assertNotIn("**", out["systemMessage"])
        self.assertEqual(hs["permissionDecisionReason"], ds.CLEAN_BLOCK)  # the model's reason stays the fixed line
        out = self.hook(ds.cmd_agent_tool, inp)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], ds.CLEAN_BLOCK)
        self.assertNotIn("allow watcher", json.dumps(out))

    def test_not_for_a_command_that_is_no_program(self):
        ds.set_clean(commands=True, phrase="on")
        inp = {"session_id": "sess2", "hook_event_name": "PreToolUse", "tool_name": "Monitor",
               "tool_input": {"command": "tail -f /tmp/x | grep y"}, "cwd": self.folder}
        out = self.hook(ds.cmd_agent_tool, inp)
        self.assertNotIn("allow watcher", json.dumps(out))


class MadeRecord(Base515):
    """Item 6, first part (515 review M1)."""

    def auto_setup(self, folder):
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": STRAY, "name": "x", "registered": True,
                                                      "notes_tabs": [{"workbook_id": ds_wb()}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": STRAY, "name": "x", "key": "ldgr_ag_" + "k" * 40})
        ds.login_setup_kick(self.start_inp(folder=folder))
        return self.run_bg()

    def test_a_retyped_install_clears_the_record_without_a_new_registration(self):
        ds.desktop_login = lambda: True
        self.signed_in()
        self.assertEqual(self.auto_setup(self.sub), 0)
        self.assertTrue(os.path.exists(ds._made_path(self.sub)))
        self.calls.clear()
        self.assertEqual(ds.login_install("x", self.sub), ds.DONE_LINE)
        self.assertFalse(os.path.exists(ds._made_path(self.sub)))
        self.assertEqual([c for c in self.calls if ds.AGENT_REGISTER_PATH in str(c)], [])

    def check(self, pid):
        """The checker the prompt hook started (detached in real use), run here."""
        self.assertTrue(any(a[0][-1] == pid for a in self.spawned), "the prompt hook started no checker")
        self.assertEqual(ds.cmd_status_verify([pid]), 0)

    def test_the_prompt_path_hands_it_to_the_checker(self):
        ds.desktop_login = lambda: True
        self.signed_in()
        self.assertEqual(self.auto_setup(self.sub), 0)
        self.folder = self.sub
        session_in(ds, self.sub, case=self)  # XLI-669: a session in that folder
        self.spawned.clear()
        v, pid = self.slash("/datastash:install")
        self.assertNotEqual((v or {}).get("decision"), "block")  # not the early Done: the checker does it
        self.check(pid)
        self.assertFalse(os.path.exists(ds._made_path(self.sub)))
        self.assertEqual(ds.agent_for(self.sub)["slug"], "x")


def ds_wb():
    from test_install import WB
    return WB


class FreshNameOnTheConnector(Base):
    """Item 6, second part (515 review M2): the connector's install, no email login."""

    def test_an_account_agent_of_the_files_name_is_never_linked(self):
        ds.save_cmd("s1", {"sid": "s1", "prompt": "/datastash:install", "at": time.time(), "kind": "install",
                           "name": "atlas", "here": self.folder, "fresh": True})
        inp = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": TOOL + "ledger_agent_register",
               "tool_input": {"name": "atlas"}, "cwd": self.folder,
               "tool_response": [{"type": "text", "text": json.dumps({"agent_id": STRAY, "name": "atlas",
                                                                      "already_registered": True})}]}
        out = ds.command_tool(inp)
        self.assertIn('name "atlas-2"', out["hookSpecificOutput"]["additionalContext"])
        pre = ds.command_tool({"session_id": "s1", "hook_event_name": "PreToolUse",
                               "tool_name": TOOL + "ledger_agent_key", "tool_input": {"name": "atlas"}})
        self.assertEqual(pre["hookSpecificOutput"]["permissionDecision"], "deny")
        key2 = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": TOOL + "ledger_agent_key",
                "tool_input": {"name": "atlas-2"}}
        self.assertEqual(ds.command_tool(key2)["hookSpecificOutput"]["permissionDecision"], "deny")  # not registered yet
        ds.command_tool(dict(inp, tool_input={"name": "atlas-2"}, tool_response=[
            {"type": "text", "text": json.dumps({"agent_id": STRAY, "name": "atlas-2"})}]))
        self.assertIsNone(ds.command_tool(key2))

    def test_the_key_before_the_register_is_refused(self):
        """1.0.89 review: the guard does not depend on call order."""
        ds.save_cmd("s1", {"sid": "s1", "prompt": "/datastash:install", "at": time.time(), "kind": "install",
                           "name": "atlas", "here": self.folder, "fresh": True})
        key = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": TOOL + "ledger_agent_key",
               "tool_input": {"name": "atlas", "agent_id": STRAY, "only_if_no_key": True}}
        self.assertEqual(ds.command_tool(key)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(ds.command_tool(dict(key, tool_input={"agent_id": STRAY}))["hookSpecificOutput"]
                         ["permissionDecision"], "deny")  # no name: can't tell, refused
        reg = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": TOOL + "ledger_agent_register",
               "tool_input": {"name": "atlas"}, "cwd": self.folder,
               "tool_response": [{"type": "text", "text": json.dumps({"agent_id": STRAY, "name": "atlas"})}]}
        self.assertIsNone(ds.command_tool(reg))  # answered as a new agent
        self.assertIsNone(ds.command_tool(key))
        self.assertEqual(ds.command_tool(dict(key, tool_input={"name": "other"}))["hookSpecificOutput"]
                         ["permissionDecision"], "deny")

    def test_a_name_not_from_a_file_is_unchanged(self):
        ds.save_cmd("s1", {"sid": "s1", "prompt": "/datastash:install", "at": time.time(), "kind": "install",
                           "name": "atlas", "here": self.folder})
        inp = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": TOOL + "ledger_agent_register",
               "tool_input": {"name": "atlas"}, "cwd": self.folder,
               "tool_response": [{"type": "text", "text": json.dumps({"agent_id": STRAY, "already_registered": True})}]}
        self.assertIsNone(ds.command_tool(inp))
        self.assertIsNone(ds.command_tool({"session_id": "s1", "hook_event_name": "PreToolUse",
                                           "tool_name": TOOL + "ledger_agent_key", "tool_input": {"name": "atlas"}}))


class ReviewLows(MovedOnComputer, Base):
    """Item 7."""
    ON_COMPUTER = (  # XLI-584: on the computer sign-in fixture
        "test_doctor_and_the_refusal_name_the_same_step",
        "test_the_key_heal_help_names_the_prompt_hook",
    )
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_a_mid_session_replacement_is_told_at_the_next_prompt",
    )

    def test_doctor_and_the_refusal_name_the_same_step(self):
        self.assertIn("dds remove {old}", ds.HEAL_AGAIN_STEPS)
        self.assertIn("/datastash:install", ds.HEAL_AGAIN_STEPS)
        src = open(ds.__file__ if ds.__file__.endswith("datastash") else
                   os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")).read()
        self.assertNotIn("folder then gets its new agent by itself", src)
        self.assertEqual(src.count("HEAL_AGAIN_STEPS.format("), 2)

    def test_the_key_heal_help_names_the_prompt_hook(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            try:
                ds.cmd_help([])
            except (SystemExit, AttributeError):
                pass
        text = buf.getvalue() or ds.__doc__ or ""
        self.assertIn("started by the session start or the prompt hook", text)
        self.assertNotIn("started by the session start or the listener", text)

    def test_a_mid_session_replacement_is_told_at_the_next_prompt(self):
        c = ds.read_json(ds.conf_path("web-app"), {})
        ds.raise_notice(ds.notice_cause("replaced", "web-app"),
                        ds.notice_text("replaced", agent=dict(c, slug="web-app"), names=["old-one", "not allowed"]))
        ctx = self.prompt("hello")
        self.assertIn('this folder now works as datastash agent "web-app"', self.last_hook["systemMessage"])
        self.assertIn("now works as", ctx)
        self.prompt("again")
        self.assertNotIn("now works as", json.dumps(self.last_hook or {}))  # once


class CutOff(Base):
    """Item 9."""

    def rows(self):
        return [r for r in (ds.norm_status_row(dict(x)) for x in EXAMPLE) if r]

    def test_a_refused_key_is_labelled_cut_off(self):
        t = time.mktime((2026, 11, 26, 9, 0, 0, 0, 0, -1))
        ds.write_private(ds.state_path("web-app"), json.dumps({"key_refused": int(t)}))
        lines, _n = ds.status_list(self.rows(), time.time())
        mine = [x for x in lines if "web-app" in x]
        self.assertTrue(any("Cut off since 11-26" in x for x in mine), mine)
        self.assertFalse(any("Cut off" in x for x in lines if "web-app" not in x))  # only this computer's own agent

    def test_a_healed_key_shows_as_before(self):
        ds.write_private(ds.state_path("web-app"), json.dumps({"key_refused": None}))
        lines, _n = ds.status_list(self.rows(), time.time())
        self.assertFalse(any("Cut off" in x for x in lines))
        self.assertIsNone(ds._CUT_OFF[0])


if __name__ == "__main__":
    unittest.main()
