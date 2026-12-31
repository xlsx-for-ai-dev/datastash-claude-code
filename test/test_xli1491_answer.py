#!/usr/bin/env python3
"""Offline tests for XLI-1491 plugin half (plan v3, ~/x/ops/plans/XLI-1491-plan-v3.md sections a and i): every message
to an agent is answered right away, enforced. Written red first, at release-1.1.55 (9bb9131), where an inbox row carries
no answer clock and nothing reminds, blocks or re-wakes.

Contract these tests pin (the plan names no field or command names beyond the server's; these are the PM's, the builder
fills in the rest):
- An inbox row from the server carries answer_due_at (a string while the message is counted), answered_at and
  closed_reason (both null while it is open), answered_by. OPEN = answer_due_at set and answered_at and closed_reason
  empty. A later row with the same message_id (the server bumps the seq on a mark or a close) replaces the earlier one.
- P1 host: keeps every open message (read or handled too, also those a no-cursor read returns at its start) and shows
  EVERY open one in the main session's PreToolUse and PostToolUse additionalContext ("new message from EPM, id N, kind
  ask"), at most once per 15 s each, until it is no longer open. A message with no answer clock keeps today's show-once.
- P2 `agent-tool` (host and full command) rewrites, for the MAIN session of a dds agent only (no agent_id in the hook
  input), a PreToolUse Agent/Task call, and a Bash call with timeout over 120000 ms, to run_in_background true, through
  hookSpecificOutput.updatedInput that carries the FULL tool input and no permissionDecision.
- P3 Stop answer-check: `hookc answer-check` (hook input on stdin) asks the host (request args ["answer-check"]), falls
  back to `datastash answer-check` with the same stdin; hooks.json's Stop group runs it. It prints
  {"decision": "block", "reason": ...} while an open message to the agent exists and the host's inbox read is fresh; it
  prints nothing when the host cannot read dds (inbox read failing), and no DATASTASH_* name turns it off.
- P4 listener: wakes for a counted message with no per-sender idle pause; with a message still open (read or not) after
  the turn ended it wakes again 30 s, 60 s, 120 s, then every 300 s after the first notice, until closed.
- P5 `datastash step CARD STEP --answers N` sends the reply "started CARD STEP" (reply_to N, kind not fyi) itself.
Run: python3 -I test/test_xli1491_answer.py   (or: bash test/run-sets.sh function test/test_xli1491_answer.py)"""
import json
import os
import re
import subprocess
import sys
import threading
import time as real_time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from plugin_source import plugin_source  # noqa: E402
import test_plugin as tp  # noqa: E402  (its harness and plugin copy only; its own tests are not run again here)
import test_xli1488_memory as mem  # noqa: E402  (its fake connector and host only)
import test_xli1488_trip as trip  # noqa: E402
import test_xli1183d1_step as st  # noqa: E402  (its StepBase only)
import test_xli1139_helper_gate as hg  # noqa: E402  (its HelperGate fixture only)
import test_xli1165_step_gate as sg  # noqa: E402  (its StepGate fixture only)

ds = tp.ds
from test_status import ds as status_ds  # noqa: E402  (the module the helper gate really reads fill_is_on from)
PLUGIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash"))
DUE = "2026-12-31T12:05:00.000Z"
BODY = mem.SECRET_BODY


def open_msg(mid, status="new", sender="EPM", **kw):
    """An inbox row of a counted message that is still open."""
    return dict({"message_id": mid, "id": mid, "status": status, "from_kind": "agent", "from": sender, "sender": sender,
                 "kind": "ask", "body": BODY, "text": BODY, "answer_due_at": DUE, "answered_at": None,
                 "answered_by": None, "closed_reason": None}, **kw)


def closed(m, **kw):
    """The same message again, as the server sends it after the receiver's reply closed it."""
    return dict(m, answered_at="2026-12-31T12:01:00.000Z", answered_by=99999, **kw)


def stop_input(sid, active=False):
    return json.dumps({"session_id": sid, "hook_event_name": "Stop", "stop_hook_active": active}).encode()


def blocks(ans):
    """True when the host's answer-check answer is a Stop block."""
    if "mismatch" in ans or "out" not in ans:
        raise AssertionError(f"the host has no answer-check: {ans!r}")
    out = (ans.get("out") or "").strip()
    if not out:
        return False
    got = json.loads(out)
    return got.get("decision") == "block"


def shows(ans, mid):
    return trip.shows(ans, mid)


class Open(mem.MemBase):
    """P1: every open message is injected at most once per 15 s until it is no longer open."""

    def host(self, sid, msgs):
        h = mem.Host(self, sid, state=mem.base_state(messages=msgs)).start()
        self.ready(h)
        return h

    def feed(self, h, extra):
        st = json.load(open(os.path.join(h.ctrl, "state.json")))
        h.update(messages=st["messages"] + extra)

    def until_shown(self, h, mid, event="PreToolUse", seconds=5):
        end = real_time.time() + seconds
        last = None
        while real_time.time() < end:
            last = h.tool(event)
            if shows(last, mid):
                return last
            real_time.sleep(0.05)
        self.fail(f"open message {mid} was not shown within {seconds} s; last context {trip.context(last or {})!r}")

    def test_t1_an_open_message_is_injected_every_15s_round_until_answered(self):
        h = self.host("sess-1491t1", [])
        n = open_msg(7101)
        self.feed(h, [n])
        self.until_shown(h, 7101)                       # round 1: at once
        t1 = real_time.time()
        for wait in (2, 8):                              # inside 15 s: never twice
            real_time.sleep(max(0, t1 + wait - real_time.time()))
            self.assertFalse(shows(h.tool("PreToolUse"), 7101), f"shown again {wait} s after the last time")
        real_time.sleep(max(0, t1 + 20 - real_time.time()))
        self.assertTrue(shows(h.tool("PostToolUse"), 7101), "round 2 (20 s later): an open message shows again")
        t2 = real_time.time()
        real_time.sleep(max(0, t2 + 20 - real_time.time()))
        self.assertTrue(shows(h.tool("PreToolUse"), 7101), "round 3 (20 s later): still open, shows again")
        self.feed(h, [closed(n)])
        self.assertIn("7101", h.until(["inbox"], "7101", 2))
        end = real_time.time() + 3
        while real_time.time() < end:  # once the host has the closed row, it never shows again (control: it did while open)
            if not shows(h.tool("PreToolUse"), 7101):
                break
            real_time.sleep(0.1)
        real_time.sleep(16)
        self.assertFalse(shows(h.tool("PreToolUse"), 7101), "answered_at is set: no more headers")
        self.assertFalse(shows(h.tool("PostToolUse"), 7101))

    def test_t1_three_open_messages_are_all_shown_in_one_round(self):
        """Review FAIL 1 must-fix 1: every open message in each round (MEM_OPEN_SHOWN = 1 showed one per round)."""
        h = self.host("sess-1491t1e", [])
        self.feed(h, [open_msg(7111), open_msg(7112), open_msg(7113)])
        h.until(["inbox"], "7113", 3)
        got = h.tool("PreToolUse")
        for mid in (7111, 7112, 7113):
            self.assertTrue(shows(got, mid), f"open message {mid} is missing from the one round's context: {trip.context(got)!r}")
        real_time.sleep(2)
        again = h.tool("PostToolUse")
        for mid in (7111, 7112, 7113):
            self.assertFalse(shows(again, mid), f"{mid} shown twice inside 15 s")
        real_time.sleep(15)  # past 15 s: the next round must bring all three again, not one of them
        second = h.tool("PreToolUse")
        for mid in (7111, 7112, 7113):
            self.assertTrue(shows(second, mid), f"round 2: open message {mid} is missing (one per round?): {trip.context(second)!r}")

    def test_a_handled_or_read_message_that_is_still_open_keeps_showing_and_stays_in_mem_inbox(self):
        h = self.host("sess-1491t1b", [open_msg(7102, status="handled"), open_msg(7103, status="read")])
        first = self.until_shown(h, 7102, seconds=4)  # a read with no cursor returns them; the host keeps them while open
        self.assertTrue(shows(first, 7103), "both open messages come in the same round")
        real_time.sleep(16)  # past the 15 s spacing: the next round brings both again
        second = h.tool("PreToolUse")
        for mid in (7102, 7103):
            self.assertTrue(shows(second, mid), f"{mid} (handled or read, still open) was not shown again: {trip.context(second)!r}")
            self.assertIn(str(mid), h.until(["inbox"], str(mid), 2), f"{mid} (handled or read, still open) left `mem inbox`")

    def test_closed_reason_ends_the_clock_the_same_way_answered_at_does(self):
        h = self.host("sess-1491t1c", [])
        n = open_msg(7104)
        self.feed(h, [n])
        self.until_shown(h, 7104)
        self.feed(h, [dict(n, closed_reason="asker_unreachable")])
        real_time.sleep(16)
        self.assertFalse(shows(h.tool("PreToolUse"), 7104), "a message the server ended (closed_reason) is never shown again")

    def test_a_message_with_no_answer_clock_is_still_shown_once(self):
        h = self.host("sess-1491t1d", [])
        plain = {k: v for k, v in open_msg(7105).items() if k not in ("answer_due_at", "answered_at", "answered_by", "closed_reason")}
        self.feed(h, [plain])
        self.until_shown(h, 7105)
        real_time.sleep(16)
        self.assertFalse(shows(h.tool("PreToolUse"), 7105), "today's show-once holds for a message with no clock (a control)")


def tool_call(h, event, name, tool_input, **extra):
    inp = {"session_id": h.sid, "hook_event_name": event, "tool_name": name, "tool_input": tool_input, "cwd": h.folder}
    inp.update(extra)
    if event != "PreToolUse":
        inp["tool_response"] = {"stdout": "ok"}
    ans = h.ask(["agent-tool"], json.dumps(inp).encode())
    out = (ans.get("out") or "").strip()
    return ans, (json.loads(out) if out else {})


def updated(obj):
    return ((obj.get("hookSpecificOutput") or {}).get("updatedInput"))


class Background(mem.MemBase):
    """P2 (EPM #2): a tool round at least every 120 s in a dds agent's main session."""

    def host(self, sid):
        h = mem.Host(self, sid).start()
        self.ready(h)
        return h

    def test_t2_a_foreground_agent_call_and_a_long_bash_come_back_in_the_background(self):
        h = self.host("sess-1491t2")
        for name in ("Agent", "Task"):
            tin = {"description": "check it", "prompt": "do the check", "subagent_type": "general-purpose"}
            _ans, got = tool_call(h, "PreToolUse", name, dict(tin))
            self.assertEqual(updated(got), dict(tin, run_in_background=True), f"{name}: the FULL input comes back with run_in_background")
            self.assertNotIn("permissionDecision", got.get("hookSpecificOutput", {}), "the person's prompt still applies")
        tin = {"command": "sleep 500 && echo done", "timeout": 600000, "description": "long"}
        _ans, got = tool_call(h, "PreToolUse", "Bash", dict(tin))
        self.assertEqual(updated(got), dict(tin, run_in_background=True))
        self.assertNotIn("permissionDecision", got.get("hookSpecificOutput", {}))
        self.assertEqual(got["hookSpecificOutput"]["hookEventName"], "PreToolUse")

    def test_short_or_already_background_calls_and_other_events_are_left_alone(self):
        h = self.host("sess-1491t2b")
        for name, tin in (("Bash", {"command": "make", "timeout": 120000}), ("Bash", {"command": "ls"}),
                          ("Bash", {"command": "sleep 500", "timeout": 600000, "run_in_background": True}),
                          ("Agent", {"prompt": "x", "subagent_type": "g", "run_in_background": True}),
                          ("Read", {"file_path": "/etc/hostname"})):
            _ans, got = tool_call(h, "PreToolUse", name, dict(tin))
            self.assertIsNone(updated(got), f"{name} {tin} must not be rewritten")
        for event in ("PostToolUse", "PostToolUseFailure"):
            _ans, got = tool_call(h, event, "Bash", {"command": "sleep 500", "timeout": 600000})
            self.assertIsNone(updated(got), f"{event} is never rewritten")

    def test_a_subagents_own_call_is_not_rewritten_only_the_main_session(self):
        h = self.host("sess-1491t2c")
        _ans, got = tool_call(h, "PreToolUse", "Bash", {"command": "sleep 500", "timeout": 600000}, agent_id="a1b2c3", agent_type="general-purpose")
        self.assertIsNone(updated(got), "a hook input with agent_id is a helper's: left as it is")
        _ans, got = tool_call(h, "PreToolUse", "Bash", {"command": "sleep 500", "timeout": 600000})
        self.assertIsNotNone(updated(got), "control: the same call from the main session is rewritten")

    def test_a_session_that_is_not_a_dds_agent_is_never_rewritten(self):
        """No key, no agent: the full command (the hook's fallback) prints no updatedInput for the same calls."""
        script = os.path.join(PLUGIN, "scripts", "datastash")
        for name, tin in (("Agent", {"prompt": "x", "subagent_type": "g"}), ("Bash", {"command": "sleep 500", "timeout": 600000})):
            inp = {"session_id": "sess-1491t2d", "hook_event_name": "PreToolUse", "tool_name": name, "tool_input": tin, "cwd": harness.FAKE_HOME}
            p = subprocess.run([sys.executable, script, "agent-tool"], input=json.dumps(inp).encode(), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=60, cwd=harness.FAKE_HOME, env=dict(os.environ, CLAUDE_CODE_SESSION_ID="sess-1491t2d"))
            out = p.stdout.decode().strip()
            self.assertIsNone(updated(json.loads(out)) if out.startswith("{") else None, f"{name} rewritten in a session that is no dds agent: {out!r}")


def _only_tests(cls, keep):
    """A fixture subclass that runs only its own cases, not the ones it inherits."""
    for name in dir(cls):
        if name.startswith("test_") and name not in keep:
            setattr(cls, name, None)
    return cls


class HelperNoteBackground(hg.HelperGate):
    """Review FAIL 1 must-fix 2: a spawn that gets a helper_gate note is still backgrounded (cmd_agent_tool returned early)."""

    def setUp(self):
        super().setUp()
        self.saved["fill_is_on"] = status_ds.fill_is_on
        status_ds.fill_is_on = lambda agent, key: True  # lane fill on: a spawn with no dds-step line gets HELPER_NO_LINE

    def test_a_spawn_with_a_helper_note_comes_back_backgrounded_and_keeps_its_note(self):
        tin = {"description": "Look", "prompt": "Do it.\n", "subagent_type": "general-purpose", "model": "sonnet"}
        out = self.spawn(prompt="Do it.\n", desc="Look", tid="toolu_01bg1491")
        hs = out["hookSpecificOutput"]
        self.assertIn("no dds-step line", json.dumps(out), "control: the note is still delivered")
        self.assertEqual(hs.get("updatedInput"), dict(tin, run_in_background=True), "the note answer carries the background rewrite")
        self.assertNotIn("permissionDecision", hs)

    def test_a_deny_stays_a_deny_and_is_never_backgrounded(self):
        out = self.spawn(prompt="Do it.\ndds-step: XLI-1139 deploy\n")
        self.assertEqual(self.denied(out), "deny")
        self.assertNotIn("updatedInput", out["hookSpecificOutput"])


_only_tests(HelperNoteBackground, {"test_a_spawn_with_a_helper_note_comes_back_backgrounded_and_keeps_its_note",
                                   "test_a_deny_stays_a_deny_and_is_never_backgrounded"})


class StepNoteBackground(sg.StepGate):
    """The same for a Bash call whose step_gate answer is a note (CMD_OPEN_NOTE: the rules could not be checked)."""

    def test_a_long_bash_with_a_step_note_comes_back_backgrounded_and_keeps_its_note(self):
        self.down = True  # the step row cannot be written: fails open with the "was not checked" note
        tin = {"command": "~/bin/land-pr 9", "timeout": 600000}
        out = self.hook(sg.ds.cmd_agent_tool, {"hook_event_name": "PreToolUse", "session_id": sg.SID, "cwd": self.folder,
                                            "tool_name": "Bash", "tool_use_id": sg.TID, "tool_input": dict(tin)})
        hs = out["hookSpecificOutput"]
        self.assertIn("was not checked", hs.get("additionalContext", ""), "control: the note is still delivered")
        self.assertEqual(hs.get("updatedInput"), dict(tin, run_in_background=True))
        self.assertNotIn("permissionDecision", hs)

    def test_a_denied_long_bash_is_never_backgrounded(self):
        self.refuse = sg.RULE
        out = self.hook(sg.ds.cmd_agent_tool, {"hook_event_name": "PreToolUse", "session_id": sg.SID, "cwd": self.folder,
                                            "tool_name": "Bash", "tool_use_id": sg.TID,
                                            "tool_input": {"command": "~/bin/land-pr 9", "timeout": 600000}})
        hs = out["hookSpecificOutput"]
        self.assertEqual(hs.get("permissionDecision"), "deny")
        self.assertNotIn("updatedInput", hs)


_only_tests(StepNoteBackground, {"test_a_long_bash_with_a_step_note_comes_back_backgrounded_and_keeps_its_note",
                                 "test_a_denied_long_bash_is_never_backgrounded"})


class StopCheck(mem.MemBase):
    """P3: the Stop hook blocks while an open message to the agent exists."""

    def host(self, sid, msgs):
        h = mem.Host(self, sid, state=mem.base_state(messages=msgs)).start()
        self.ready(h)
        return h

    def stop(self, h, env=None, active=False):
        return h.ask(["answer-check"], stop_input(h.sid, active), env=env)

    def test_t3_blocks_while_open_and_passes_when_closed(self):
        n = open_msg(7201)
        h = self.host("sess-1491t3a", [n])
        ans = self.stop(h)
        self.assertEqual(ans.get("code"), 0, ans)
        self.assertTrue(blocks(ans), f"an open message to the agent: Stop blocks. Answer: {ans!r}")
        reason = json.loads(ans["out"])["reason"]
        self.assertIn("7201", reason)
        self.assertIn("EPM", reason)
        self.assertNotIn(BODY, ans["out"], "a header, never the body")
        st = json.load(open(os.path.join(h.ctrl, "state.json")))
        h.update(messages=st["messages"] + [closed(n)])
        end = real_time.time() + 4
        while real_time.time() < end and blocks(self.stop(h)):
            real_time.sleep(0.05)
        self.assertFalse(blocks(self.stop(h)), "answered_at is set: Stop passes")

    def test_closed_reason_passes_the_stop_too_the_asker_is_gone(self):
        h = self.host("sess-1491t3b", [open_msg(7202, closed_reason="asker_unreachable")])
        self.assertFalse(blocks(self.stop(h)), "the server ended the clock (asker switched off): Stop passes")

    def test_a_message_marked_handled_but_not_answered_still_blocks_in_a_new_session(self):
        h = self.host("sess-1491t3c", [open_msg(7203, status="handled")])
        self.assertTrue(blocks(self.stop(h)), "a new session whose first read returns a handled but open message: Stop blocks")

    def test_mark_handled_then_reply_the_stop_passes(self):
        n = open_msg(7204)
        h = self.host("sess-1491t3d", [n])
        self.assertTrue(blocks(self.stop(h)))
        st = json.load(open(os.path.join(h.ctrl, "state.json")))
        h.update(messages=st["messages"] + [dict(n, status="handled")])  # marked handled: still open
        real_time.sleep(0.5)
        self.assertTrue(blocks(self.stop(h)), "a handled mark is not an answer")
        st = json.load(open(os.path.join(h.ctrl, "state.json")))
        h.update(messages=st["messages"] + [closed(n, status="handled")])  # then the reply closes it
        end = real_time.time() + 4
        while real_time.time() < end and blocks(self.stop(h)):
            real_time.sleep(0.05)
        self.assertFalse(blocks(self.stop(h)))

    def test_a_message_with_no_clock_never_blocks(self):
        plain = {k: v for k, v in open_msg(7205).items() if k not in ("answer_due_at", "answered_at", "answered_by", "closed_reason")}
        h = self.host("sess-1491t3e", [plain, open_msg(7206, kind="done"), ])
        # 7206 is counted by the server only when it is an ask or chatter; here the feed says what is counted: the clock field
        self.assertTrue(blocks(self.stop(h)), "control: 7206 carries a clock, so it blocks")
        h2 = self.host("sess-1491t3f", [plain])
        self.assertFalse(blocks(self.stop(h2)), "a message the server did not count never blocks")

    def test_dds_unreachable_never_blocks(self):
        h = self.host("sess-1491t3g", [open_msg(7207)])
        self.assertTrue(blocks(self.stop(h)), "control: with dds readable, the open message blocks")
        st = json.load(open(os.path.join(h.ctrl, "state.json")))
        h.update(messages=st["messages"], fail=True)  # the host's inbox read now fails
        real_time.sleep(1.5)
        self.assertFalse(blocks(self.stop(h)), "the host cannot read dds: never block (the server sweep still escalates)")

    def test_no_datastash_name_turns_it_off(self):
        h = self.host("sess-1491t3h", [open_msg(7208)])
        names = ["DATASTASH_ANSWER_CHECK", "DATASTASH_ANSWERS", "DATASTASH_ANSWER_CLOCK", "DATASTASH_STOP_CHECK", "DATASTASH_STOP",
                 "DATASTASH_ANSWER", "DATASTASH_NO_BLOCK", "DATASTASH_HOOKS", "DATASTASH_OFF", "DATASTASH_MEMORY"]
        for name in names:
            for val in ("off", "0", "false", "1"):
                self.assertTrue(blocks(self.stop(h, env={name: val})), f"{name}={val} turned the answer check off")
        src = plugin_source() + open(os.path.join(PLUGIN, "scripts", "hookc"), errors="replace").read()  # XLI-736: the whole program, parts too
        self.assertIsNone(re.search(r"DATASTASH_[A-Z_]*(ANSWER|STOP_CHECK|CLOCK)", src), "no env name switches the answer clock off")

    def test_datastash_memory_off_does_not_turn_the_answer_check_or_the_injection_off(self):
        """Review FAIL 1 must-fix 3: DATASTASH_MEMORY=off made _mem_make None, so no block and no per-round header."""
        saved = os.environ.get("DATASTASH_MEMORY")
        os.environ["DATASTASH_MEMORY"] = "off"  # the host starts under it (a forked child inherits it)
        self.addCleanup(lambda: os.environ.pop("DATASTASH_MEMORY", None) if saved is None else os.environ.__setitem__("DATASTASH_MEMORY", saved))
        h = mem.Host(self, "sess-1491t3m", state=mem.base_state(messages=[open_msg(7210)])).start()
        real_time.sleep(1.5)  # its start reads (no ready(): `mem status` is off by design here)
        self.assertTrue(blocks(self.stop(h)), "DATASTASH_MEMORY=off turned the Stop block off")
        inp = {"session_id": h.sid, "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "echo hi"}, "cwd": h.folder}
        got = h.ask(["agent-tool"], json.dumps(inp).encode())
        self.assertTrue(shows(got, 7210), "DATASTASH_MEMORY=off turned the open-message injection off")

    def test_hooks_json_runs_the_check_at_stop_and_keeps_the_others(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as f:
            stop = json.load(f)["hooks"]["Stop"]
        cmds = [h["args"][-2:] for g in stop for h in g["hooks"]]
        self.assertIn(["hookc", "answer-check"], [[os.path.basename(c[0]), c[1]] for c in cmds], f"Stop runs hookc answer-check: {cmds}")
        last = [h["args"][-1] for g in stop for h in g["hooks"]]
        for keep in ("status-check", "listen"):
            self.assertIn(keep, last)

    def test_hookc_answer_check_asks_the_host_and_falls_back_with_the_same_stdin(self):
        h = self.host("sess-1491t3i", [open_msg(7209)])
        top = os.path.realpath(harness.tmpdir(self, prefix="answer-hookc-", dir=harness.CONF))
        root = os.path.join(top, "plugin")
        os.makedirs(os.path.join(root, "scripts"))
        import shutil
        shutil.copy(os.path.join(PLUGIN, "scripts", "hookc"), os.path.join(root, "scripts", "hookc"))
        shutil.copytree(os.path.join(PLUGIN, ".claude-plugin"), os.path.join(root, ".claude-plugin"))
        log = os.path.join(top, "full.log")
        with open(os.path.join(root, "scripts", "datastash"), "w") as f:
            f.write("import os, sys\nopen(os.environ['DS1491_LOG'], 'a').write(repr([sys.argv[1:], sys.stdin.buffer.read().decode()]) + '\\n')\nprint('FULL-ANSWER')\n")
        run = lambda sid: subprocess.run([sys.executable, os.path.join(root, "scripts", "hookc"), "answer-check"], input=stop_input(sid),
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=h.folder, timeout=30,
                                         env=dict(os.environ, CLAUDE_CODE_SESSION_ID=sid, DS1491_LOG=log))
        p = run(h.sid)
        self.assertEqual(json.loads(p.stdout.decode()).get("decision"), "block", f"hookc printed what the host answered: {p.stdout!r} {p.stderr!r}")
        self.assertFalse(os.path.exists(log), "a live host answers: the full command never started")
        p = run("sess-1491-no-host")
        self.assertIn(b"FULL-ANSWER", p.stdout)
        with open(log) as f:
            argv, stdin = eval(f.read().strip().splitlines()[-1])
        self.assertEqual(argv, ["answer-check"])
        self.assertEqual(json.loads(stdin).get("hook_event_name"), "Stop", "the fallback gets the hook's own stdin")


class FakeTime:
    """The listener's clock: its own thread's sleeps advance it, every other thread sleeps a moment of real time."""

    def __init__(self, owner):
        self.now = real_time.time()
        self.owner = owner

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def sleep(self, s):
        if threading.get_ident() == self.owner:
            self.now += max(0.0, s)
            real_time.sleep(0.001)
        else:
            real_time.sleep(min(max(s, 0.0), 0.02))

    def __getattr__(self, name):
        return getattr(real_time, name)


class Stop(BaseException):
    pass


class Feed:
    """A scheduled inbox: (seconds after start, row). A poll with nothing new waits `wait` seconds of the fake clock."""

    def __init__(self, clock, schedule, end_after):
        self.clock, self.schedule, self.end_after, self.t0 = clock, sorted(schedule, key=lambda e: e[0]), end_after, clock.now

    def fetch_page(self, agent, key, cursor, wait, timeout=None, beat=None):
        if self.clock.now - self.t0 > self.end_after:
            raise Stop()
        after = int(cursor or 0)
        for _ in range(2):
            landed = [(i + 1, row) for i, (at, row) in enumerate(self.schedule) if at <= self.clock.now - self.t0]
            items = [row for seq, row in landed if seq > after]
            if items:
                return [dict(r) for r in items], str(max(seq for seq, _ in landed)), False
            self.clock.sleep(min(float(wait or 0), 60.0))  # a long poll that found nothing
        return [], str(after), False


class Listener(tp.Base):
    def run_listener(self, schedule, end_after, seed=None):
        clock = FakeTime(threading.get_ident())
        self.saved.setdefault("_sleep", ds._sleep)
        saved_time = ds.time
        ds.time = clock
        self.addCleanup(setattr, ds, "time", saved_time)
        ds._sleep = lambda seconds, parent=None: clock.sleep(seconds)
        feed = Feed(clock, schedule, end_after)
        ds.fetch_page = feed.fetch_page
        if seed is not None:
            seed(clock)
        wakes = []
        t0 = clock.now
        with self.assertRaises(Stop):
            ds.cmd_listen([], printer=lambda line: wakes.append(round(clock.now - t0, 1)))
        return wakes

    def test_t4_past_the_cap_the_listener_wakes_again_for_a_message_still_open_30_60_120_then_every_300s(self):
        n = open_msg(8101, status="read")  # read, so no "new" wake is left: only the open-message re-wake can fire
        wakes = self.run_listener([(0, n)], end_after=1500)
        self.assertGreaterEqual(len(wakes), 5, f"re-wakes of an open message at 30, 60, 120 s then every 300 s: {wakes}")
        gaps = [b - a for a, b in zip(wakes, wakes[1:])]
        w = ds.WAIT_SECONDS + 10
        for got, step in zip([wakes[0]] + gaps, (30, 60, 120, 300, 300)):
            self.assertGreaterEqual(got, step - 1, f"wake spacing {got} s is under the {step} s step: {wakes}")
            self.assertLessEqual(got, step + w, f"wake spacing {got} s is far over the {step} s step: {wakes}")

    def test_the_rewake_stops_when_the_message_closes(self):
        n = open_msg(8102, status="read")
        wakes = self.run_listener([(0, n), (100, closed(n, status="read"))], end_after=1000)
        self.assertGreaterEqual(len(wakes), 1, f"at least the 30 s re-wake happens: {wakes}")
        self.assertTrue(all(t <= 100 + ds.WAIT_SECONDS + 10 for t in wakes), f"no wake after answered_at is set: {wakes}")

    def test_a_message_the_server_ended_never_re_wakes(self):
        n = open_msg(8103, status="read", closed_reason="asker_unreachable")
        wakes = self.run_listener([(0, n)], end_after=900)
        self.assertEqual(wakes, [], "closed_reason: the asker is gone, no more wakes")

    def test_t5_idle_a_counted_message_wakes_at_once_though_the_sender_had_five_idle_wakes(self):
        def seed(clock):
            st = ds.load_state(tp.AGENT)
            st["quiet"] = {ds.sender_of(open_msg(1)): {"idle": 5, "last": clock.now}}
            ds.save_state(tp.AGENT, st)
        wakes = self.run_listener([(1, open_msg(8201))], end_after=300, seed=seed)
        limit = ds.WAKE_GATHER_SECONDS + ds.WAKE_MIN_SECONDS + ds.WAIT_SECONDS + 5
        self.assertTrue(wakes and wakes[0] <= limit, f"a counted ask wakes with no idle-sender pause (first wake {wakes[:1]}, limit {limit}): {wakes}")

    def test_t5_control_a_message_with_no_clock_from_a_paused_sender_still_waits(self):
        plain = {k: v for k, v in open_msg(8202).items() if k not in ("answer_due_at", "answered_at", "answered_by", "closed_reason")}

        def seed(clock):
            st = ds.load_state(tp.AGENT)
            st["quiet"] = {ds.sender_of(open_msg(1)): {"idle": 5, "last": clock.now}}
            ds.save_state(tp.AGENT, st)
        wakes = self.run_listener([(1, plain)], end_after=200, seed=seed)
        self.assertEqual(wakes, [], f"today's pause for an uncounted message is kept: {wakes}")


class NoPersonAlert(mem.MemBase):
    """T6: a busy session with no listener makes no person alert before the deadline; the server's deadline is the only escalation."""

    def test_t6_the_host_sends_nothing_of_its_own_while_a_message_is_open(self):
        h = mem.Host(self, "sess-1491t6", state=mem.base_state(messages=[open_msg(7301)])).start()
        self.ready(h)
        for _ in range(5):
            h.tool("PreToolUse")
            real_time.sleep(0.4)
        sends = [c for c in h.calls() if c["m"] != "GET" and not c["p"].startswith("/api/v1/agent/inbox/mark")]
        self.assertEqual(sends, [], f"the host wrote to dds while a message was open (no person alert, no reach alert): {sends}")
        marks = [c for c in h.calls() if c["p"].startswith("/api/v1/agent/inbox/mark")]
        self.assertEqual(marks, [], "injecting makes no mark: the server's clock is the only record")


class StepAnswers(st.StepBase):
    """P5: `datastash step CARD STEP --answers N` sends the reply "started CARD STEP" itself."""

    def test_step_answers_sends_the_started_reply(self):
        self.clear_fn = lambda body: self.cleared("runs", self.cmd_argv(0, "RAN"), ("XLI-77",), lst=[
            {"step": "runs", "kind": "run", "argv": self.cmd_argv(0, "RAN"), "pass_word": None, "minutes": 5}])
        rc, text = self.run_step("XLI-77", "runs", "--answers", "5001")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(self.ran(), "the step still ran")
        sends = [r for r in self.reqs if r["method"] == "POST" and r["path"] == "/api/v1/agent/inbox"]
        self.assertEqual(len(sends), 1, f"one reply sent: {[(r['method'], r['path']) for r in self.reqs]}")
        body = sends[0]["body"]
        self.assertEqual(int(body.get("reply_to")), 5001)
        self.assertIn("started XLI-77 runs", str(body.get("message")))
        self.assertNotEqual(body.get("kind"), "fyi", "a fyi reply does not close the clock")

    def test_without_answers_no_reply_is_sent(self):
        self.clear_fn = lambda body: self.cleared("runs", self.cmd_argv(0, "RAN"), ("XLI-77",), lst=[
            {"step": "runs", "kind": "run", "argv": self.cmd_argv(0, "RAN"), "pass_word": None, "minutes": 5}])
        rc, text = self.run_step("XLI-77", "runs")
        self.assertEqual(rc, 0, text)
        self.assertEqual([r for r in self.reqs if r["method"] == "POST" and r["path"] == "/api/v1/agent/inbox"], [])


if __name__ == "__main__":
    unittest.main()
