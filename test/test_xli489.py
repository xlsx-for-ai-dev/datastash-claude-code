#!/usr/bin/env python3
"""Offline tests for XLI-489 (plugin 1.0.74): an agent can no longer change the person's settings, or run any step
only the person may, with a prompt the person did not type.
- The person gate (read in the prompt hook itself) refuses every route a made-up prompt comes by: `claude -p` (any
  -p/--print form), the Agent SDK and stream-json hosts (their options, or an SDK CLAUDE_CODE_ENTRYPOINT), a nested
  Claude Code (another one above it, or one started from inside a Claude Code tool call), and a prompt given as
  Claude Code's own start argument. Refused: a blocked prompt with the fixed Not done line; nothing saved, started or
  sent, per setting and per step.
- Every setting change, on AND off, goes through the same typed check: a piped, made-up hook input (`printf ... |
  datastash prompt`), a line the model echoes, a peer or task-notification line, a queued line from another session:
  nothing changes. The person's own typed line still works the first time, also when typed while a tool call runs.
- The connector's two off calls (sync timers_off, stop_chatstash) go out only after the person's checked typed line.
- 495 review L1: a made-up sign-in line no longer marks its turn (the status reminder stays).
No network, no key; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli489.py"""
import json
import os
import subprocess
import sys
import time
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds, TMP  # noqa: E402  (the same harness and plugin copy)


def cc(*flags, name="claude", pid=None, js=False):
    return {"name": name, "bundle": "", "flags": list(flags), "headless": ds._headless(list(flags)), "pid": pid,
            "sdk": any(f in ds.SDK_HOST_FLAGS for f in flags), "cc_js": js}


SHELL = {"name": "bash", "bundle": "", "flags": ["-c"], "headless": False}
TMUX = {"name": "tmux", "bundle": "", "flags": ["-f"], "headless": False}
TERMINAL = [SHELL, cc("--model", pid=4242), TMUX]  # the person's own terminal (the chain this box's real hook shows)
ROUTES = {  # each route an agent can start a made-up prompt by, as the prompt hook's process table shows it
    "claude -p": [SHELL, cc("-p", "--model")],
    "claude --print": [SHELL, cc("--print")],
    "claude -dp": [SHELL, cc("-dp")],
    "Agent SDK (stream-json, no -p)": [SHELL, cc("--output-format", "--verbose", "--input-format")],
    "a nested claude": [SHELL, cc("--model"), SHELL, cc("--model"), TMUX],
    "a nested native claude": [SHELL, cc(name="2.1.332"), SHELL, cc(name="claude.exe")],
    "a nested npm claude": [SHELL, cc(), SHELL, cc(name="node", js=True)],
}
WANT = {"claude -p": "headless", "claude --print": "headless", "claude -dp": "headless",
        "Agent SDK (stream-json, no -p)": "sdk", "a nested claude": "nested", "a nested native claude": "nested",
        "a nested npm claude": "nested"}


class Gate(unittest.TestCase):
    def test_the_persons_terminal_passes(self):
        for chain in (TERMINAL, [SHELL, cc()], [SHELL, cc(), {"name": "node", "bundle": "", "flags": [], "headless": False}],
                      None, [], [SHELL]):
            self.assertIsNone(ds.person_gate("turn off timers", chain=chain or [], env={}), chain)

    def test_every_route_is_named(self):
        for name, chain in ROUTES.items():
            self.assertEqual(ds.person_gate("turn off timers", chain=chain, env={}), WANT[name], name)

    def test_an_sdk_entrypoint_is_refused(self):
        for ep in ("sdk-cli", "sdk-ts", "sdk-py", "SDK-TS"):
            self.assertEqual(ds.person_gate("x", chain=TERMINAL, env={"CLAUDE_CODE_ENTRYPOINT": ep}), "sdk", ep)
        for ep in ("cli", "claude-vscode", ""):
            self.assertIsNone(ds.person_gate("x", chain=TERMINAL, env={"CLAUDE_CODE_ENTRYPOINT": ep}), ep)

    def test_the_desktop_app_is_not_called_sdk_once_proven(self):
        chain = [SHELL, cc("--input-format", "--output-format"), {"name": "Claude", "bundle": "Claude.app", "flags": [],
                                                                  "headless": False}]
        self.assertEqual(ds.person_gate("x", chain=chain, env={}), "sdk")  # DESKTOP_APP_CHAIN unset: not proven
        with mock.patch.object(ds, "DESKTOP_APP_CHAIN", (("Claude", "Claude.app"),)):
            self.assertIsNone(ds.person_gate("x", chain=chain, env={}))

    def test_a_claude_started_from_a_tool_call_and_a_start_argument(self):
        with mock.patch.object(ds, "_started_in_claude", lambda pid: pid == 4242):
            self.assertEqual(ds.person_gate("turn off timers", chain=TERMINAL, env={}), "nested")
        rows = {4242: (1, "/usr/local/bin/claude", ["claude", "--model", "x", "Turn off  timers"])}
        with mock.patch.object(ds, "_proc_row", lambda pid: rows.get(pid)):
            self.assertEqual(ds.person_gate("turn off timers", chain=TERMINAL, env={}), "argv")
            self.assertIsNone(ds.person_gate("turn on timers", chain=TERMINAL, env={}))

    @unittest.skipUnless(os.path.exists("/proc/self/environ"), "Linux process table")
    def test_the_real_process_table(self):
        """A real child process: its start environment and its start arguments, read as the gate reads them."""
        code = "import time; time.sleep(30)"
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
        kids = [subprocess.Popen([sys.executable, "-c", code, "turn off timers"], cwd=TMP, env=dict(env, CLAUDECODE="1")),
                subprocess.Popen([sys.executable, "-c", code], cwd=TMP, env=env)]
        try:
            time.sleep(0.3)
            self.assertTrue(ds._started_in_claude(kids[0].pid))
            self.assertFalse(ds._started_in_claude(kids[1].pid))
            self.assertTrue(ds._prompt_in_argv(kids[0].pid, "Turn off timers"))
            self.assertFalse(ds._prompt_in_argv(kids[1].pid, "turn off timers"))
            self.assertFalse(ds._started_in_claude(999999999))  # unread: never a refusal by itself
        finally:
            for k in kids:
                k.kill()
                k.wait()

    def test_the_real_chain_carries_pid_and_sdk(self):
        rows = {os.getppid(): (4242, "/usr/local/bin/claude", ["claude", "--input-format", "stream-json"]),
                4242: (1, "/bin/bash", ["bash"])}
        with mock.patch.object(ds, "_proc_row", lambda pid: rows.get(pid)):
            c = ds.process_chain()
        self.assertEqual((c[0]["pid"], c[0]["sdk"], c[0]["cc_js"]), (os.getppid(), True, False))
        self.assertNotIn(str(os.getppid()), ds.chain_line())  # the doctor line shows names and options only


SETTINGS = (  # (the person's phrase, set the other way first, True once it changed)
    ("turn off the standing yes", lambda t: ds.set_standing_yes(True), lambda t: ds.standing_yes() is False),
    ("turn on the standing yes", lambda t: ds.set_standing_yes(False), lambda t: ds.standing_yes() is True),
    ("turn off timers", lambda t: ds.set_timers(True, "sync"), lambda t: ds.timers_choice()["on"] is False),
    ("turn on timers", lambda t: ds.set_timers(False, "typed"), lambda t: ds.timers_choice()["on"] is True),
    ("turn off self-update", lambda t: ds.set_self_update(True), lambda t: ds.self_update_on() is False),
    ("turn on self-update", lambda t: ds.set_self_update(False), lambda t: ds.self_update_on() is True),
    ("do not save my sessions", lambda t: ds.record_sessions(True), lambda t: ds.sessions_on() is False),
    ("turn off clean sessions", lambda t: ds.set_clean(commands=True, phrase="on"),
     lambda t: ds.clean_settings()["commands"] is False),
    ("turn on clean sessions", lambda t: ds.set_clean(commands=False, no_code=False, phrase="off"),
     lambda t: ds.clean_settings()["commands"] is True),
    ("no code in sessions", lambda t: ds.set_clean(no_code=False, phrase="code"),
     lambda t: ds.clean_settings()["no_code"] is True),
    ("code in sessions", lambda t: ds.set_clean(no_code=True, phrase="no_code"),
     lambda t: ds.clean_settings()["no_code"] is False),
    ("leave web-app off", lambda t: None, lambda t: ds.is_off(t.folder)),
    ("datastash off", lambda t: None, lambda t: ds.is_off(t.folder)),
)
STEPS = (  # the person's other steps: each refused by the gate the same way
    "datastash sync", "dds sync", "save my sessions", "datastash sync you@company.test", "datastash sync 482913",
    "/datastash:install", "/datastash:install you@company.test", "/datastash:uninstall", "datastash uninstall web-app",
    "datastash main", "datastash implement", "datastash fleet-key list", "datastash computers",
    "datastash allow watcher /usr/bin/tail -f /tmp/x.log", "datastash disallow watcher /usr/bin/tail",
    "DDS estimates off", "DDS estimate recalc", "datastash dds off for a day", "datastash dds on",
    "put web-app back on datastash", "add web-app to datastash", "morning update here only",
)


class Base489(Base):
    def setUp(self):
        super().setUp()
        self.chain = [dict(c) for c in TERMINAL]
        p = mock.patch.object(ds, "process_chain", lambda: [dict(c) for c in self.chain])
        p.start()
        self.addCleanup(p.stop)
        for k in ("_started_in_claude", "_prompt_in_argv"):  # the test runner's own Claude Code is never read
            q = mock.patch.object(ds, k, lambda *a: False)
            q.start()
            self.addCleanup(q.stop)
        self.saved_env = os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None)
        self.addCleanup(lambda: os.environ.__setitem__("CLAUDE_CODE_ENTRYPOINT", self.saved_env) if self.saved_env
                        else os.environ.pop("CLAUDE_CODE_ENTRYPOINT", None))

    def pending(self):
        return sorted(n for n in os.listdir(ds.STATE) if n.startswith(("status-pending-", "typed-grant-")))

    def state(self):
        return (ds.read_json(ds.CONSENT_PATH, {}), self.pending(), os.path.exists(ds._cmd_path("sess1")),
                ds.is_off(self.folder))

    def inp(self, text, pid=None, sid="sess1"):
        return {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit", "cwd": self.folder,
                "prompt_id": pid or str(uuid.uuid4()), "transcript_path": self.transcript(sid)}

    def refused_by_gate(self, text, why):
        before, n = self.state(), len(self.spawned)
        note = self.prompt(text)
        self.assertEqual((self.last_hook or {}).get("decision"), "block", (why, text))
        self.assertTrue(self.last_hook["hookSpecificOutput"]["suppressOriginalPrompt"])
        line = ds.IMPLEMENT_NOT_TYPED_LINE if text == "datastash implement" else ds.PERSON_ONLY_LINE
        self.assertEqual(note, ds._plain_typed(line), (why, text))
        self.assertEqual([a for a in self.spawned[n:] if "status-verify" in a], [], (why, text))  # no check started
        self.assertEqual(self.state(), before, (why, text))  # nothing saved
        self.assertEqual(self.outcomes(), [], (why, text))


class RefusedRoutes(Base489):
    """Every route a made-up prompt comes by, for every setting and every step."""
    def each(self, why, apply=None):
        for text, setup, _changed in SETTINGS:
            setup(self)
            self.refused_by_gate(text, why)
        for text in STEPS:
            self.refused_by_gate(text, why)

    def test_claude_p_the_sdk_and_nested_claudes(self):
        for name, chain in ROUTES.items():
            self.chain = [dict(c) for c in chain]
            self.each(name)

    def test_an_sdk_entrypoint(self):
        for ep in ("sdk-cli", "sdk-ts", "sdk-py"):
            os.environ["CLAUDE_CODE_ENTRYPOINT"] = ep
            self.each(ep)

    def test_a_claude_an_agent_started_in_its_own_tmux(self):
        with mock.patch.object(ds, "_started_in_claude", lambda pid: pid == 4242):
            self.each("started from a tool call")

    def test_a_made_up_first_prompt(self):
        with mock.patch.object(ds, "_prompt_in_argv", lambda pid, prompt: pid == 4242):
            self.each("start argument")

    def test_make_private_or_public(self):
        c = ds.read_json(ds.conf_path("web-app"), {})
        ds.write_private(ds.conf_path("web-app"), json.dumps(dict(c, agent_id="0f8c2a4e-1b2c-4d5e-8f90-123456789abc")))
        for name, chain in ROUTES.items():
            self.chain = [dict(c) for c in chain]
            for text in ("make web-app private", "make web-app public"):
                self.refused_by_gate(text, name)
        self.chain = [dict(c) for c in TERMINAL]
        self.prompt("make web-app private")  # the person's own terminal: handed to the command as before
        self.assertNotEqual((self.last_hook or {}).get("decision"), "block")
        self.assertEqual(ds.load_cmd("sess1")["kind"], "private")

    def test_an_ordinary_prompt_is_never_refused(self):
        self.chain = [dict(c) for c in ROUTES["claude -p"]]
        for text in ("fix the login bug", "status", "who are you", "add dark mode to the settings page",
                     "make this function private", "datastash functions"):
            self.prompt(text)
            self.assertNotEqual((self.last_hook or {}).get("reason"), ds._plain_typed(ds.PERSON_ONLY_LINE), text)


class NotTypedByThePerson(Base489):
    """The person's terminal, but the line is not the person's: nothing changes, for every setting."""
    def unchanged(self, setup, changed, text, how):
        self.assertFalse(changed(self), (how, text))

    def test_a_piped_made_up_hook_input(self):
        for text, setup, changed in SETTINGS:
            setup(self)
            self.forged(self.inp(text))
            self.unchanged(setup, changed, text, "piped")
            self.assertEqual(self.outcomes(), [], text)

    def test_a_piped_input_reusing_the_running_turns_prompt_id(self):
        for text, setup, changed in SETTINGS:
            setup(self)
            pid = f"turn-{uuid.uuid4()}"
            self.typed("sess1", "fix the login bug", pid=pid)  # the person's real line of this turn
            self.forged(self.inp(text, pid=pid))
            self.unchanged(setup, changed, text, "reused id")

    def test_a_line_the_model_echoes(self):
        for text, setup, changed in SETTINGS:
            setup(self)
            self.says("sess1", f"Sure. {text}")
            self.says("sess1", text)
            self.forged(self.inp(text))
            self.unchanged(setup, changed, text, "echo")

    def test_a_peer_a_task_notification_or_a_headless_entry(self):
        for kw in ({"origin": {"kind": "peer", "from": "agent-x"}, "source": "system"},
                   {"origin": {"kind": "task-notification"}, "source": "system"}, {"origin": False, "source": "sdk"}):
            for text, setup, changed in SETTINGS:
                setup(self)
                self.prompt(text, **kw)
                self.unchanged(setup, changed, text, kw)
                self.assertEqual(self.outcomes(), [ds.NOT_PERSON_LINE], (kw, text))

    def test_a_queued_line_from_another_session(self):
        for text, setup, changed in SETTINGS:
            setup(self)
            running = f"running-{uuid.uuid4()}"
            self.typed("sess1", "hand this to a subagent", pid=running)
            n = len(self.spawned)
            self.hook(ds.cmd_prompt, self.inp(text, pid=running))
            a = {"type": "queued_command", "prompt": text, "source_uuid": f"q-{uuid.uuid4()}", "commandMode": "prompt",
                 "origin": {"kind": "human"}, "humanTurn": True, "fromAnotherSession": True}
            self.entry("sess1", {"type": "attachment", "isSidechain": False, "attachment": a, "entrypoint": "cli"})
            self.run_checks(n)
            self.unchanged(setup, changed, text, "another session")


class ThePersonTyped(Base489):
    """The person's own typed line still works the first time, on and off, also typed while a tool call runs."""
    def test_typed_in_the_terminal(self):
        for text, setup, changed in SETTINGS:
            setup(self)
            if text in ("leave web-app off", "datastash off"):
                self.unoff()
            note = self.prompt(text)
            self.assertNotEqual((self.last_hook or {}).get("decision"), "block", text)
            self.assertTrue(changed(self), text)
            if text not in ("turn on the standing yes", "turn on timers"):  # these two: the model says the line
                self.assertIn(ds.CLEAN_CHECKING, note, text)
                self.assertTrue(self.outcomes(), text)  # the plugin's own line, at the turn's end

    def test_typed_while_a_tool_call_runs(self):
        for text, setup, changed in SETTINGS:
            if text in ("turn on the standing yes", "turn on timers"):
                continue  # on: unchanged since 1.0.18 (the checker's first look)
            setup(self)
            if text in ("leave web-app off", "datastash off"):
                self.unoff()
            running = f"running-{uuid.uuid4()}"
            self.typed("sess1", "hand this to a subagent", pid=running)
            n = len(self.spawned)
            self.hook(ds.cmd_prompt, self.inp(text, pid=running))
            a = {"type": "queued_command", "prompt": text, "source_uuid": f"q-{uuid.uuid4()}", "commandMode": "prompt",
                 "origin": {"kind": "human"}, "humanTurn": True}
            self.entry("sess1", {"type": "attachment", "isSidechain": False, "attachment": a, "entrypoint": "cli"})
            self.run_checks(n)
            self.assertTrue(changed(self), text)

    def test_a_typed_line_is_used_once(self):
        ds.set_timers(True, "sync")
        pid = "typed-once-489"
        n = len(self.spawned)
        self.hook(ds.cmd_prompt, self.inp("turn off timers", pid=pid))
        self.typed("sess1", "turn off timers", pid=pid)
        self.run_checks(n)
        self.assertFalse(ds.timers_choice()["on"])
        ds.set_timers(True, "sync")
        n = len(self.spawned)
        self.hook(ds.cmd_prompt, self.inp("turn off timers", pid=pid))  # a replay of the same typed line
        self.run_checks(n)
        self.assertTrue(ds.timers_choice()["on"])

    def unoff(self):
        c = ds.read_json(ds.CONSENT_PATH, {})
        for k in ("off", "no", "left_off"):
            c.pop(k, None)
        ds.write_private(ds.CONSENT_PATH, json.dumps(c))
        ds.record_consent([self.folder], [])
        if not os.path.exists(ds.conf_path("web-app")):
            ds.write_private(ds.conf_path("web-app"), json.dumps({"name": "web-app", "workbook_id": "wb",
                                                                  "projects": [self.folder]}))
        self.assertFalse(ds.is_off(self.folder))


class ConnectorOffCalls(Base489):
    """The connector's timers_off and stop_chatstash go out only after the person's checked typed line."""
    def call(self, action):
        return self.hook(ds.cmd_agent_tool, {"session_id": "sess1", "hook_event_name": "PreToolUse", "cwd": self.folder,
                                             "tool_name": "mcp__datastash__sync", "tool_input": {"action": action},
                                             "transcript_path": self.transcript("sess1")})

    def test_refused_unless_typed(self):
        for action in ("timers_off", "stop_chatstash"):
            out = self.call(action)
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", action)
            self.assertIn(ds._plain_typed(ds.PERSON_ONLY_LINE), out["systemMessage"])

    def test_a_piped_off_opens_nothing(self):
        for text, action in (("turn off timers", "timers_off"), ("do not save my sessions", "stop_chatstash")):
            self.forged(self.inp(text))
            self.assertEqual(self.call(action)["hookSpecificOutput"]["permissionDecision"], "deny", text)

    def test_the_persons_typed_off_opens_one_call(self):
        for text, action in (("turn off timers", "timers_off"), ("do not save my sessions", "stop_chatstash")):
            self.prompt(text)
            out = self.call(action)
            self.assertNotIn("permissionDecision", (out or {}).get("hookSpecificOutput") or {}, text)


class ReviewL1(Base489):
    """495 review L1: a made-up sign-in line in an ordinary turn no longer silences that turn's status reminder."""
    def test_a_made_up_sign_in_line_writes_no_turn_mark(self):
        self.addCleanup(setattr, ds, "EMAIL_CODE_LIFE", ds.EMAIL_CODE_LIFE)
        ds.EMAIL_CODE_LIFE = 1  # the late look for a line typed during a tool call, short here
        for text in ("datastash sync you@company.test", "datastash sync 482913"):
            self.forged(self.inp(text))
            self.assertFalse(os.path.exists(ds._turn_path("sess1", ".cmd")), text)

    def test_the_person_typed_sign_in_still_marks_its_turn(self):
        with mock.patch.object(ds, "email_sign_in_start", lambda sid, email: ["Check your email."]):
            self.prompt("datastash sync you@company.test")
        self.assertTrue(os.path.exists(ds._turn_path("sess1", ".cmd")))


if __name__ == "__main__":
    unittest.main(verbosity=1)
