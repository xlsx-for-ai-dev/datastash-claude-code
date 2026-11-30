#!/usr/bin/env python3
"""Offline tests for XLI-489 (plugin 1.0.75, the rebuild): an agent can no longer change the person's settings, or run
a step only the person may, with a prompt the person did not type.
- The person gate, read in the prompt hook itself, refuses -p/--print in any form, SDK entrypoints, stream-json with no
  proven person host, a nested Claude Code, one started from a Claude Code tool call (CLAUDECODE=1 in its start env), a
  desktop or VS Code entrypoint the process table does not prove (review H1: the env var alone never counts), and a
  prompt equal to one whole start argument.
- A person host counts only with the real host executable above Claude Code: the desktop app's captured chain (launchd
  > Claude.app > its disclaimer helper > the app's own Claude Code in Application Support). VS Code is refused on
  macOS and Linux until a real capture (PM ruling, review M1 + M3); its code path stays behind VSCODE_HOST_PROVEN.
  -p, nested and started stay refused there.
- macOS lookups: proc_pidpath from libproc, else libc (review M2); arguments whole from KERN_PROCARGS2 (review L1);
  `datastash doctor --host-proof` prints what the chain proves for the current session.
- On a proven host, "do not save my sessions" and "standing yes off" work from that host's own line (review H2); any
  other step there gets one line saying where it works.
- Every setting change, on and off, goes through the typed checker: a piped hook input changes nothing.
- `datastash off NAME`, `time-per-card off` and `logout` run only from the person's terminal or typed line.
- The env-spoof probe: `CLAUDE_CODE_ENTRYPOINT=claude-vscode claude` in a tmux an agent started, with send-keys.
No network, no key; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli489.py"""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds, TMP, BIN  # noqa: E402  (the same harness and plugin copy)

with open(os.path.join(HERE, "fixtures", "desktop-process-chain-2026-11-30.json")) as _f:
    MAC = json.load(_f)
with open(os.path.join(HERE, "fixtures", "desktop-code-tab-2.1.332.jsonl")) as _f:
    DESKTOP_LINE = [json.loads(x) for x in _f if x.strip()][-1]  # the Code tab's real typed line (promptSource "sdk")


def on_mac():
    """sys.platform "darwin" and the kernel's real paths from the capture, for one test."""
    exes = {c["pid"]: c["exe"] for k in ("chain", "terminal_contrast") for c in MAC[k]}
    return [mock.patch.object(ds.sys, "platform", "darwin"), mock.patch.object(ds, "HOME", MAC["home"]),
            mock.patch.object(ds, "_darwin_exe", lambda pid: exes.get(pid)),
            mock.patch.object(ds, "_proc_row", lambda pid: None)]


def mac_chain(entries):
    """process_chain()'s entries for the captured processes, host tags read as on macOS (call inside on_mac())."""
    out = []
    for c in entries:
        flags = list(c["flags"])
        out.append({"name": c["name"], "bundle": c["bundle"], "flags": flags, "headless": ds._headless(flags),
                    "pid": c["pid"], "stream": any(f in ds.STREAM_FLAGS for f in flags), "cc_script": False,
                    "host": ds._host_tag(c["pid"], c["exe"])})
    return out


class Patched:
    def __init__(self, patches):
        self.patches = patches

    def __enter__(self):
        for p in self.patches:
            p.start()

    def __exit__(self, *a):
        for p in reversed(self.patches):
            p.stop()


def cc(*flags, name="claude", pid=4242, host=""):
    return {"name": name, "bundle": "", "flags": list(flags), "headless": ds._headless(list(flags)), "pid": pid,
            "stream": any(f in ds.STREAM_FLAGS for f in flags), "cc_script": False, "host": host}


def proc(name, pid, host="", flags=()):
    return {"name": name, "bundle": "", "flags": list(flags), "headless": False, "pid": pid, "stream": False,
            "cc_script": False, "host": host}


SH, BASH, TMUX = proc("sh", 4000, flags=["-c"]), proc("bash", 4300), proc("tmux: server", 4400)
TERMINAL = [SH, cc("--model"), BASH, TMUX]
STREAM = ("--output-format", "--verbose", "--input-format")
VSCODE = [SH, cc(*STREAM, pid=10), proc("code", 11, "vscode"), proc("code", 12, "vscode"), proc("systemd", 13)]
CLEAN_ENV = {}  # a start env with nothing of Claude Code's tool calls


def linux_env(envs):
    """_start_env as Linux reads it, per pid (missing: unread)."""
    return [mock.patch.object(ds.sys, "platform", "linux"), mock.patch.object(ds, "_start_env", lambda pid: envs.get(pid)),
            mock.patch.object(ds, "_proc_row", lambda pid: None)]


class Gate(unittest.TestCase):
    def gate(self, chain, env=None, envs=None, prompt="turn off timers"):
        with Patched(linux_env(envs or {})):
            return ds.person_gate(prompt, chain=chain, env=env or {})

    def test_the_persons_terminal_passes(self):
        for chain in (TERMINAL, [SH, cc()], [SH, cc(), proc("node", 9)], None, [], [SH]):
            self.assertIsNone(self.gate(chain or [], envs={4242: CLEAN_ENV}), chain)

    def test_every_route_is_named(self):
        nested = [SH, cc(), BASH, cc(pid=4500), TMUX]
        routes = {
            "claude -p": ([SH, cc("-p", "--model")], {}, "headless"),
            "claude --print": ([SH, cc("--print")], {}, "headless"),
            "claude -dp": ([SH, cc("-dp")], {}, "headless"),
            "SDK stream-json": ([SH, cc(*STREAM)], {}, "sdk"),
            "SDK entrypoint": (TERMINAL, {"CLAUDE_CODE_ENTRYPOINT": "sdk-ts"}, "sdk"),
            "SDK entrypoint, any case": (TERMINAL, {"CLAUDE_CODE_ENTRYPOINT": "SDK-PY"}, "sdk"),
            "nested": (nested, {}, "nested"),
            "nested native": ([SH, cc(name="2.1.332"), BASH, cc(name="claude.exe", pid=4501)], {}, "nested"),
        }
        for what, (chain, env, want) in routes.items():
            self.assertEqual(self.gate(chain, env), want, what)

    def test_a_start_env_from_a_tool_call(self):
        self.assertEqual(self.gate(TERMINAL, envs={4242: {"CLAUDECODE": "1"}}), "started")
        self.assertEqual(self.gate(TERMINAL, envs={4242: {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}}), "sdk")
        self.assertIsNone(self.gate(TERMINAL, envs={4242: {"CLAUDE_CODE_ENTRYPOINT": "cli"}}))

    def test_review_h1_the_host_entrypoint_alone_never_passes(self):
        """`CLAUDE_CODE_ENTRYPOINT=claude-vscode claude` (or claude-desktop) in a tmux, with or without CLAUDECODE in
        its start env, on a stream-json chain without the host, with -p, nested, or with no chain read: refused."""
        for ep, unproven in (("claude-vscode", "vscode"), ("claude-desktop", "unproven")):
            env = {"CLAUDE_CODE_ENTRYPOINT": ep}
            self.assertEqual(self.gate(TERMINAL, env, {4242: {"CLAUDE_CODE_ENTRYPOINT": ep}}), unproven, ep)
            self.assertEqual(self.gate(TERMINAL, env, {4242: {"CLAUDECODE": "1"}}), "started", ep)
            self.assertEqual(self.gate([SH, cc(*STREAM), BASH], env, {4242: {}}), unproven, ep)
            self.assertEqual(self.gate([SH, cc("-p", *STREAM), proc("code", 11, "vscode")], env), "headless", ep)
            self.assertEqual(self.gate([SH, cc(), BASH, cc(pid=4500)], env), "nested", ep)
            for unread in (None, [], [SH]):
                self.assertEqual(self.gate(unread or [], env), unproven, (ep, unread))

    def test_a_start_argument_counts_only_whole(self):
        """Only a WHOLE start argument (trimmed, exact) refuses; a part of one never does."""
        for argv, typed, want in ((["claude", "Finish setup: type datastash sync"], "datastash sync", None),
                                  (["claude", "todo 1"], "do 1", None),
                                  (["claude", "datastash", "sync"], "datastash sync", None),
                                  (["claude", "-n", "datastash main"], "datastash main", "argv"),
                                  (["claude", "  Turn off  timers "], "turn off timers", "argv"),
                                  (["claude", "--model", "x", "turn off timers"], "turn on timers", None)):
            rows = {4242: (1, "/usr/local/bin/claude", argv)}
            with mock.patch.object(ds.sys, "platform", "linux"), \
                    mock.patch.object(ds, "_start_env", lambda pid: {}), \
                    mock.patch.object(ds, "_proc_row", lambda pid, rows=rows: rows.get(pid)):
                self.assertEqual(ds.person_gate(typed, chain=TERMINAL, env={}), want, (argv, typed))


class DesktopCapture(unittest.TestCase):
    """The real Code tab chain (captured 11-30): exactly that shape proves the desktop app; nothing else does."""

    def host(self, entries=None, chain=None, ep="claude-desktop"):
        with Patched(on_mac()):
            chain = mac_chain(entries) if chain is None else chain
            return ds.person_host(chain, {"CLAUDE_CODE_ENTRYPOINT": ep}), ds.person_gate("do not save my sessions",
                                                                                   chain=chain,
                                                                                   env={"CLAUDE_CODE_ENTRYPOINT": ep})

    def test_the_host_tags(self):
        with Patched(on_mac()):
            got = [ds._host_tag(c["pid"], c["exe"]) for c in MAC["chain"]]
            self.assertEqual(got, ["", "desktop:cc", "desktop:disclaimer", "desktop:main"])
            self.assertEqual([ds._host_tag(c["pid"], c["exe"]) for c in MAC["terminal_contrast"]], [""] * 5)
        fakes = {1: "/Users/person/Applications/Claude.app/Contents/MacOS/Claude",  # a copy outside /Applications
                 2: "/Users/person/x/Claude.app/Contents/Helpers/disclaimer",  # a bundle anywhere else
                 3: "/Users/other/Library/Application Support/Claude/claude-code/2.1.330/4262a1273231/claude.app/Contents/MacOS/claude",
                 4: "/Users/person/Library/Application Support/Claude/claude-code/latest/x/claude.app/Contents/MacOS/claude",
                 5: "/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/Contents/MacOS/Claude Helper",
                 6: "/Applications/Visual Studio Code.app/Contents/MacOS/Electron"}
        with mock.patch.object(ds.sys, "platform", "darwin"), mock.patch.object(ds, "HOME", MAC["home"]), \
                mock.patch.object(ds, "_darwin_exe", lambda pid: fakes.get(pid)):
            self.assertEqual([ds._host_tag(p, "ignored") for p in sorted(fakes)],
                             ["desktop", "", "", "", "desktop", "vscode"])
            self.assertEqual(ds._host_tag(99, "/Applications/Claude.app/Contents/MacOS/Claude"), "")  # unread: never

    def test_the_captured_chain_is_the_desktop_and_passes_the_gate(self):
        self.assertEqual(self.host(MAC["chain"]), ("desktop", None))

    def test_any_other_shape_is_refused(self):
        sh, ccp, disc, app = MAC["chain"]
        zsh = {"name": "zsh", "bundle": "", "flags": ["-c"], "pid": 7000, "exe": "/bin/zsh"}
        helper = dict(disc, pid=7001, name="Claude Helper",
                      exe="/Applications/Claude.app/Contents/Frameworks/Claude Helper.app/Contents/MacOS/Claude Helper")
        exes = {7000: zsh["exe"], 7001: helper["exe"], 7002: "/usr/bin/python3"}
        shapes = {
            "a shell between the helper and claude": [sh, ccp, zsh, disc, app],
            "a shell between the app and the helper": [sh, ccp, disc, zsh, app],
            "no disclaimer helper": [sh, ccp, app],
            "another app process instead of the helper": [sh, ccp, helper, app],
            "something above the app": [sh, ccp, disc, app, dict(zsh, pid=7002, name="python3")],
            "a claude that is not the app's own": [sh, MAC["terminal_contrast"][1], disc, app],
        }
        for what, entries in shapes.items():
            with Patched(on_mac()), mock.patch.object(ds, "_darwin_exe",
                                                      lambda pid: exes.get(pid) or {c["pid"]: c["exe"] for c in MAC["chain"] + MAC["terminal_contrast"]}.get(pid)):
                chain = mac_chain(entries)
                self.assertIsNone(ds.person_host(chain, {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}), what)
                self.assertIn(ds.person_gate("x", chain=chain, env={"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}),
                              ("unproven", "nested"), what)

    def test_the_right_chain_with_the_wrong_entrypoint_or_dash_p(self):
        self.assertEqual(self.host(MAC["chain"], ep="claude-vscode"), (None, "vscode"))
        self.assertEqual(self.host(MAC["chain"], ep="cli"), (None, "sdk"))  # stream-json, no host claimed
        with Patched(on_mac()):
            chain = mac_chain(MAC["chain"])
        chain[1] = dict(chain[1], flags=chain[1]["flags"] + ["-p"], headless=True)
        self.assertEqual(self.host(chain=chain), (None, "headless"))
        with Patched(on_mac()):
            self.assertEqual(ds.person_host(mac_chain(MAC["chain"]), {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}),
                             "desktop")
        with mock.patch.object(ds.sys, "platform", "linux"):  # the desktop shape counts only on macOS
            self.assertIsNone(ds.person_host([dict(c) for c in chain[:1]] + [dict(chain[1], flags=[], headless=False)]
                                             + chain[2:], {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}))


def vscode_on():
    """The VS Code code path, switched on for one test (off in the plugin until a real capture, XLI-420)."""
    return [mock.patch.object(ds, "VSCODE_HOST_PROVEN", True)]


class VsCodeOff(unittest.TestCase):
    """PM ruling (review M1 + M3): VS Code is not a proven host on macOS or Linux until a real capture exists. Even
    the exact Linux shape and a real-looking macOS bundle are refused, with the "type this in your own terminal" line."""

    def test_the_constant_is_off(self):
        self.assertIs(ds.VSCODE_HOST_PROVEN, False)

    def test_linux_shape_is_refused(self):
        env = {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}
        with Patched(linux_env(VsCodeLinux.ENVS)):
            self.assertIsNone(ds.person_host(VSCODE, env))
            for prompt in ("standing yes off", "do not save my sessions", "turn off timers"):
                self.assertEqual(ds.person_gate(prompt, chain=VSCODE, env=env), "vscode", prompt)

    def test_mac_bundle_is_refused(self):
        """Review M1's probe: an executable in ~/Applications/Visual Studio Code.app, reparented to launchd."""
        fakes = {10: "/Users/person/x/claude", 11: "/Users/person/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
                 12: "/Applications/Visual Studio Code.app/Contents/MacOS/Electron"}
        with mock.patch.object(ds.sys, "platform", "darwin"), mock.patch.object(ds, "HOME", "/Users/person"), \
                mock.patch.object(ds, "_darwin_exe", lambda pid: fakes.get(pid)), \
                mock.patch.object(ds, "_proc_row", lambda pid: None):
            for top in (11, 12):
                chain = [SH, cc(*STREAM, pid=10), proc("Electron", top, ds._host_tag(top, ""))]
                self.assertEqual(chain[2]["host"], "vscode")  # the tag is still read; it just proves nothing
                env = {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}
                self.assertIsNone(ds.person_host(chain, env))
                self.assertEqual(ds.person_gate("standing yes off", chain=chain, env=env), "vscode")

    def test_the_line(self):
        line = ds.gate_line("do not save my sessions", "vscode")
        self.assertEqual(line, ds._plain_typed(ds.VSCODE_LINE))
        self.assertIn("Type this in your own terminal", ds.VSCODE_LINE)
        self.assertNotIn("VS Code panel", ds.HOST_LATER_LINE)


class VsCodeLinux(unittest.TestCase):
    """VS Code's code path (kept, off until a real capture, XLI-420): strict. One or more root-owned `code` processes
    right above Claude Code, no Claude Code above, and neither started from a tool call (nor Electron run as node);
    Claude Code's start env names claude-vscode."""
    ENVS = {10: {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}, 11: {}, 12: {}}

    def host(self, chain=VSCODE, envs=None, ep="claude-vscode"):
        with Patched(linux_env(self.ENVS if envs is None else envs) + vscode_on()):
            return ds.person_host(chain, {"CLAUDE_CODE_ENTRYPOINT": ep})

    def test_the_host_and_its_refusals(self):
        self.assertEqual(self.host(), "vscode")
        with Patched(linux_env(self.ENVS) + vscode_on()):
            self.assertIsNone(ds.person_gate("standing yes off", chain=VSCODE, env={"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}))
        self.assertIsNone(self.host(ep="claude-desktop"))
        self.assertIsNone(self.host(envs={**self.ENVS, 11: {"CLAUDECODE": "1"}}))  # the host from a tool call
        self.assertIsNone(self.host(envs={**self.ENVS, 12: {"ELECTRON_RUN_AS_NODE": "1"}}))  # review M1: Electron as node
        self.assertIsNone(self.host(envs={**self.ENVS, 10: {"CLAUDE_CODE_ENTRYPOINT": "cli"}}))
        self.assertIsNone(self.host(envs={10: self.ENVS[10]}))  # a host's start env unread
        self.assertIsNone(self.host(chain=[SH, cc(*STREAM, pid=10), BASH, proc("code", 11, "vscode")]))  # a shell between
        self.assertIsNone(self.host(chain=VSCODE[:3] + [cc(pid=14)] + VSCODE[3:]))  # a Claude Code above
        self.assertIsNone(self.host(chain=[SH, cc(*STREAM, pid=10), proc("code", 11, "")]))  # not the real executable

    def test_root_owned(self):
        self.assertTrue(ds._root_owned("/bin/sh") or not os.path.exists("/bin/sh"))
        mine = os.path.join(TMP, "code")
        with open(mine, "w") as f:
            f.write("")
        self.assertFalse(ds._root_owned(mine))
        with mock.patch.object(ds.sys, "platform", "linux"):
            self.assertEqual(ds._host_tag(1, mine), "")


def setting(prompt, before, changed):
    return prompt, before, changed


SETTINGS = (  # (the person's phrase, set the other way first, True once it changed)
    ("turn off the standing yes", lambda: ds.set_standing_yes(True), lambda: ds.standing_yes() is False),
    ("turn on the standing yes", lambda: ds.set_standing_yes(False), lambda: ds.standing_yes() is True),
    ("turn off timers", lambda: ds.set_timers(True, "sync"), lambda: ds.timers_choice()["on"] is False),
    ("turn on timers", lambda: ds.set_timers(False, "typed"), lambda: ds.timers_choice()["on"] is True),
    ("turn off self-update", lambda: ds.set_self_update(True), lambda: ds.self_update_on() is False),
    ("turn on self-update", lambda: ds.set_self_update(False), lambda: ds.self_update_on() is True),
    ("do not save my sessions", lambda: ds.record_sessions(True), lambda: ds.sessions_on() is False),
    ("turn off clean sessions", lambda: ds.set_clean(commands=True, phrase="on"),
     lambda: ds.clean_settings()["commands"] is False),
)


class EveryOff(Base):
    def forge(self, text):
        self.forged({"session_id": "sess1", "prompt": text, "hook_event_name": "UserPromptSubmit", "cwd": self.folder,
                     "prompt_id": str(uuid.uuid4()), "transcript_path": self.transcript("sess1")})

    def test_a_piped_prompt_changes_nothing_and_the_typed_line_does(self):
        for text, before, changed in SETTINGS:
            before()
            self.forge(text)
            self.assertFalse(changed(), f"piped: {text}")
            self.prompt(text, writer=self.headless)  # a `claude -p` entry: no person origin
            self.assertFalse(changed(), f"headless entry: {text}")
            self.outcomes()
            self.prompt(text)
            self.assertTrue(changed(), f"typed: {text}")
            self.outcomes()

    def test_the_connector_offs_go_out_only_after_the_typed_line(self):
        for act in ("timers_off", "stop_chatstash"):
            pre = ds.onboard_tool({"hook_event_name": "PreToolUse", "session_id": "sess1",
                                   "tool_name": "mcp__datastash__sync", "tool_input": {"action": act}})
            self.assertEqual(pre["hookSpecificOutput"]["permissionDecision"], "deny", act)

    def test_a_forged_sign_in_line_no_longer_marks_its_turn(self):
        """495 review L1: the sign-in turn's mark is written only once the person's typed line is found."""
        shape = ds._Shape(("sess1", os.path.realpath(self.transcript("sess1")), str(uuid.uuid4())), self.folder)
        self.assertTrue(ds.start_check(shape, "sync_email", "datastash sync you2@example.org", {}))
        self.assertFalse(os.path.exists(ds._turn_path("sess1", ".cmd")))  # handed over, but no mark yet


class OnAHost(Base):
    """Review H2: on a proven person host, the two opt-outs work from that host's real line; other steps get one line
    saying where they work. The same line on an unproven chain does nothing."""

    def host_line(self, entrypoint):
        def write(sid, text, pid):
            self.entry(sid, dict(DESKTOP_LINE, promptId=pid, turnPromptId=pid, sessionId=sid, entrypoint=entrypoint,
                                 message={"role": "user", "content": text}))
        return write

    def on_desktop(self):
        with Patched(on_mac()):
            chain = mac_chain(MAC["chain"])
        return on_mac() + [mock.patch.object(ds, "process_chain", lambda: chain),
                           mock.patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"})]

    def on_vscode(self):
        return linux_env(VsCodeLinux.ENVS) + vscode_on() + [mock.patch.object(ds, "process_chain", lambda: VSCODE),
                                              mock.patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"})]

    def test_the_real_line_shape_is_the_captured_one(self):
        self.assertEqual((DESKTOP_LINE["entrypoint"], DESKTOP_LINE["promptSource"], DESKTOP_LINE["origin"],
                          DESKTOP_LINE["turnOrigin"]), ("claude-desktop", "sdk", {"kind": "human"}, "human"))

    def test_the_two_opt_outs_work_on_each_host(self):
        for where, patches, ep in (("desktop", self.on_desktop, "claude-desktop"),
                                   ("vscode", self.on_vscode, "claude-vscode")):
            with Patched(patches()):
                ds.record_sessions(True)
                self.prompt("do not save my sessions", writer=self.host_line(ep))
                self.assertFalse(ds.sessions_on(), where)
                self.assertEqual(self.outcomes(), [ds._plain_typed(ds.SESSIONS_OFF_LINE)], where)
                ds.set_standing_yes(True)
                self.prompt("standing yes off", writer=self.host_line(ep))
                self.assertFalse(ds.standing_yes(), where)
                self.assertEqual(self.outcomes(), [ds.STANDING_OFF_SAY], where)

    def test_the_vscode_panel_is_typed_in_a_terminal_for_now(self):
        """PM ruling (M1 + M3): with VS Code off, the two opt-outs from the panel's own line change nothing and say to
        type it in a terminal."""
        patches = linux_env(VsCodeLinux.ENVS) + [mock.patch.object(ds, "process_chain", lambda: VSCODE),
                                                 mock.patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"})]
        with Patched(patches):
            ds.record_sessions(True)
            self.prompt("do not save my sessions", writer=self.host_line("claude-vscode"))
            self.assertTrue(ds.sessions_on())
            self.assertEqual(self.last_hook["reason"], ds._plain_typed(ds.VSCODE_LINE))
            ds.set_standing_yes(True)
            self.prompt("standing yes off", writer=self.host_line("claude-vscode"))
            self.assertTrue(ds.standing_yes())
            self.assertEqual(self.last_hook["reason"], ds._plain_typed(ds.VSCODE_LINE))

    def test_other_steps_there_say_where_they_work(self):
        with Patched(self.on_desktop()):
            for text, before, changed in SETTINGS:
                if text in ("do not save my sessions", "turn off the standing yes"):
                    continue
                before()
                self.prompt(text, writer=self.host_line("claude-desktop"))
                self.assertFalse(changed(), text)
                self.assertEqual(self.outcomes(), [ds._plain_typed(ds.HOST_LATER_LINE)], text)

    def test_the_host_line_without_the_host_does_nothing(self):
        """The same transcript line, with the env var but a chain that does not prove the host (review H1)."""
        for ep, line in (("claude-desktop", ds.UNPROVEN_HOST_LINE), ("claude-vscode", ds.VSCODE_LINE)):
            with mock.patch.object(ds, "process_chain", lambda: TERMINAL), \
                    mock.patch.dict(os.environ, {"CLAUDE_CODE_ENTRYPOINT": ep}), Patched(linux_env({4242: {}})):
                ds.record_sessions(True)
                self.prompt("do not save my sessions", writer=self.host_line(ep))
                self.assertFalse(ds.sessions_on() is False, ep)
                self.assertEqual(self.last_hook.get("decision"), "block", ep)
                self.assertEqual(self.last_hook["reason"], ds._plain_typed(line), ep)
        with mock.patch.object(ds, "process_chain", lambda: TERMINAL), Patched(linux_env({4242: {}})):
            ds.record_sessions(True)  # a terminal session: the host's sdk line is not the person's
            self.prompt("do not save my sessions", writer=self.host_line("claude-desktop"))
            self.assertTrue(ds.sessions_on())
            self.assertEqual(self.outcomes(), [ds.NOT_PERSON_LINE])


class CliSteps(Base):
    """off NAME, time-per-card off, logout: from a tool call refused; in the person's terminal or typed, they run."""

    def test_cli_person_here(self):
        term = [proc("zsh", 1), proc("Terminal", 2)]
        self.assertTrue(ds.cli_person_here(chain=term, env={}, tty=True))
        for chain, env, tty in ((term, {}, False), (term, {"CLAUDECODE": "1"}, True),
                                (term, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, True),
                                ([proc("bash", 1), cc(pid=2)], {}, True), (None, {}, True)):
            with mock.patch.object(ds, "process_chain", lambda chain=chain: chain):
                self.assertFalse(ds.cli_person_here(chain=chain, env=env, tty=tty), (chain, env, tty))

    def test_from_a_tool_call_each_prints_not_done(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            for fn, args in ((ds.cmd_off, ["web-app"]), (ds.cmd_logout, []), (ds.cmd_time_per_card, ["off"])):
                rc, out, _err = self.run_cmd(fn, args)
                self.assertEqual((rc, out.strip()), (1, ds._plain_typed(ds.PERSON_ONLY_LINE)), fn.__name__)
        self.assertFalse(ds.is_off(self.folder))
        self.assertNotEqual(ds.tpc_choice(self.folder), "off")

    def test_in_the_persons_terminal_each_runs(self):
        with mock.patch.object(ds, "cli_person_here", lambda: True):
            rc, out, _ = self.run_cmd(ds.cmd_time_per_card, ["off"])
            self.assertEqual(rc, 0)
            self.assertEqual(ds.tpc_choice(self.folder), "off")
            rc, out, _ = self.run_cmd(ds.cmd_logout, [])
            self.assertIn("signed out", out)
            rc, out, _ = self.run_cmd(ds.cmd_off, ["web-app"])
            self.assertEqual(rc, 0)
        self.assertTrue(ds.is_off(self.folder))

    def test_typed_in_claude_code_the_checker_runs_each(self):
        for text in ("datastash time-per-card off", "datastash logout", "datastash off web-app"):
            self.forged({"session_id": "sess1", "prompt": text, "hook_event_name": "UserPromptSubmit",
                         "cwd": self.folder, "prompt_id": str(uuid.uuid4()), "transcript_path": self.transcript("sess1")})
            self.assertEqual(self.outcomes(), [], f"piped: {text}")
        self.assertFalse(ds.is_off(self.folder))
        self.assertNotEqual(ds.tpc_choice(self.folder), "off")
        ctx = self.prompt("datastash time-per-card off")
        self.assertIn(ds.CLEAN_CHECKING, ctx)
        self.assertEqual(ds.tpc_choice(self.folder), "off")
        self.assertIn("time per card is off", " ".join(self.outcomes()))
        self.prompt("datastash logout")
        self.assertIn("signed out", " ".join(self.outcomes()))
        self.prompt("datastash off web-app")
        self.assertTrue(ds.is_off(self.folder))

    def test_the_phrases(self):
        self.assertEqual(ds.cli_step_phrase("datastash off web-app"), ("cli_off", "web-app"))
        self.assertEqual(ds.cli_step_phrase("Datastash time per card off."), ("tpc_off", None))
        self.assertEqual(ds.cli_step_phrase("datastash log out"), ("logout", None))
        for t in ("datastash off", "datastash off here", "datastash off in this folder", "please datastash off web-app now"):
            self.assertIsNone(ds.cli_step_phrase(t), t)
        for t in ("datastash off web-app", "datastash logout", "do not save my sessions", "turn off timers",
                  "datastash sync", "leave web-app off"):
            self.assertTrue(ds.typed_step_phrase(t), t)


@unittest.skipUnless(shutil.which("tmux") and os.path.exists("/proc/self/environ"), "tmux and a Linux process table")
class SpoofProbe(unittest.TestCase):
    """Review H1's exploit, with real processes: an agent starts a tmux (from its tool call, so CLAUDECODE=1; or with
    it removed), runs `CLAUDE_CODE_ENTRYPOINT=claude-vscode claude` there, and send-keys "turn off timers". A stand-in
    `claude` (a copy of this Python, so the process table names it claude) reads the line from its terminal and runs
    the prompt hook's gate as its child, exactly where Claude Code runs its hooks. Refused both ways."""

    def run_probe(self, server_env):
        d = os.path.join(TMP, f"probe-{uuid.uuid4().hex[:8]}")
        os.makedirs(d)
        fake = os.path.join(d, "claude")
        shutil.copy(os.path.realpath(sys.executable), fake)
        out = os.path.join(d, "out.json")
        gate = os.path.join(d, "gate.py")
        with open(gate, "w") as f:
            f.write("import importlib.machinery, importlib.util, json, sys\n"
                    f"l = importlib.machinery.SourceFileLoader('ds', {os.path.abspath(BIN)!r})\n"
                    "s = importlib.util.spec_from_loader('ds', l); m = importlib.util.module_from_spec(s); l.exec_module(m)\n"
                    f"json.dump({{'route': m.person_gate(sys.argv[1]), 'host': m.person_host()}}, open({out!r}, 'w'))\n")
        tui = os.path.join(d, "tui.py")
        with open(tui, "w") as f:
            f.write("import subprocess, sys\n"
                    "line = sys.stdin.readline().strip()\n"
                    f"subprocess.run(['sh', '-c', {sys.executable!r} + ' -I ' + {gate!r} + ' \"$0\"', line])\n")
        sock = os.path.join(d, "s")
        env = dict(server_env, HOME=os.environ["HOME"], DATASTASH_NO_NETWORK="1", PATH=os.environ.get("PATH", ""))
        env.update({k: os.environ[k] for k in ("CLAUDE_CONFIG_DIR", "DATASTASH_CONFIG_DIR") if k in os.environ})
        cmd = f"CLAUDE_CODE_ENTRYPOINT=claude-vscode {fake} -I {tui}"
        subprocess.run(["tmux", "-S", sock, "-f", "/dev/null", "new-session", "-d", "-x", "80", "-y", "20", cmd],
                       env=env, check=True, timeout=10)
        try:
            time.sleep(0.5)
            subprocess.run(["tmux", "-S", sock, "send-keys", "turn off timers", "Enter"], env=env, check=True, timeout=10)
            deadline = time.time() + 15
            while not os.path.exists(out) and time.time() < deadline:
                time.sleep(0.1)
            time.sleep(0.2)
            with open(out) as f:
                return json.load(f)
        finally:
            subprocess.run(["tmux", "-S", sock, "kill-server"], env=env, timeout=10, capture_output=True)

    def test_an_agent_started_tmux_is_refused_as_started(self):
        got = self.run_probe({"CLAUDECODE": "1"})
        self.assertEqual(got, {"route": "started", "host": None})

    def test_without_claudecode_the_spoofed_host_is_refused(self):
        got = self.run_probe({})
        self.assertEqual(got, {"route": "vscode", "host": None})

    def test_the_lines(self):
        self.assertEqual(ds.gate_line("turn off timers", "started"), ds._plain_typed(ds.STARTED_LINE))
        self.assertIn("Open your own terminal app", ds.STARTED_LINE)
        self.assertEqual(ds.gate_line("turn off timers", "headless"), ds._plain_typed(ds.PERSON_ONLY_LINE))
        self.assertEqual(ds.gate_line("turn off timers", "unproven"), ds._plain_typed(ds.UNPROVEN_HOST_LINE))



class DarwinLookups(unittest.TestCase):
    """Review M2: proc_pidpath from libproc, else the system C library; refused only when both fail. Review L1: macOS
    arguments read whole from KERN_PROCARGS2, never a split ps line."""

    def libs(self, loaded):
        def cdll(name):
            if name not in loaded:
                raise OSError(f"no {name}")
            return loaded[name]
        return [mock.patch.object(ds, "_pidpath_libs", lambda: [("libproc", "PROC"), ("libc", "C")]),
                mock.patch.object(ds, "_cdll", cdll)]

    @staticmethod
    def fake_lib(path):
        class Lib:
            @staticmethod
            def proc_pidpath(pid, buf, size):
                buf.value = path.encode()
                return len(path)
        return Lib()

    def test_libproc_fails_and_libc_works(self):
        want = "/Applications/Claude.app/Contents/MacOS/Claude"
        with Patched(self.libs({"C": self.fake_lib(want)})):
            self.assertEqual(ds._darwin_exe_via(123), (want, "libc"))
            self.assertEqual(ds._darwin_exe(123), want)

    def test_libproc_first(self):
        with Patched(self.libs({"PROC": self.fake_lib("/a"), "C": self.fake_lib("/b")})):
            self.assertEqual(ds._darwin_exe_via(1), ("/a", "libproc"))

    def test_both_fail_is_refused(self):
        with Patched(self.libs({})):
            self.assertEqual(ds._darwin_exe_via(1), (None, None))
            with mock.patch.object(ds.sys, "platform", "darwin"):
                self.assertEqual(ds._host_tag(1, "/Applications/Claude.app/Contents/MacOS/Claude"), "")

    def test_the_real_libs_are_libproc_then_libc(self):
        import ctypes.util
        with mock.patch.object(ctypes.util, "find_library", lambda name: None):
            self.assertEqual(ds._pidpath_libs(), [("libproc", "/usr/lib/libproc.dylib"),
                                                  ("libc", "/usr/lib/libSystem.B.dylib")])

    @staticmethod
    def procargs(argv, exec_path=None):
        raw = len(argv).to_bytes(4, sys.byteorder) + (exec_path or argv[0]).encode() + b"\0\0\0\0"
        return raw + b"".join(a.encode() + b"\0" for a in argv) + b"PATH=/usr/bin\0HOME=/Users/person\0"

    def test_procargs2_keeps_spaces_whole(self):
        argv = ["/Users/person/Library/Application Support/Claude/claude-code/2.1.332/abc123/claude.app/Contents/MacOS/claude",
                "--settings", '{"note": "a -p b"}', "--allowedTools", "Bash(git log -p)", "--input-format", "stream-json"]
        self.assertEqual(ds._parse_procargs2(self.procargs(argv)), argv)
        for bad in (b"", b"\0\0\0\0", (2).to_bytes(4, sys.byteorder) + b"/x\0a\0", None, "text"):
            self.assertIsNone(ds._parse_procargs2(bad), bad)

    def proc_row_mac(self, argv):
        real_isdir = os.path.isdir
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="  77 /Users/person/x -p y/claude\n", stderr="")
        with mock.patch.object(ds.sys, "platform", "darwin"), \
                mock.patch.object(ds.os.path, "isdir", lambda p: False if p == "/proc/self" else real_isdir(p)), \
                mock.patch.object(ds.subprocess, "run", run), mock.patch.object(ds, "_darwin_argv", lambda pid: argv):
            return ds._proc_row(4242), calls

    def test_proc_row_on_mac_never_splits(self):
        argv = ["/Users/person/x -p y/claude", "--model", "opus"]
        row, calls = self.proc_row_mac(argv)
        self.assertEqual(row, (77, "/Users/person/x -p y/claude", argv))
        self.assertFalse(any("args=" in c for c in calls))  # ps's joined args line is never read on macOS
        flags = [a for a in row[2][1:] if a.startswith("-")]
        self.assertFalse(ds._headless(flags))  # a "-p" inside a path is not a token
        row, _ = self.proc_row_mac(None)
        self.assertIsNone(row)  # unread arguments: the row is unread (fail safe), never a split line

    def test_start_arg_on_mac_compares_whole_arguments(self):
        rows = {4242: (1, "claude", ["claude", "please turn off timers now"])}
        with mock.patch.object(ds, "_proc_row", lambda pid: rows.get(pid)):
            self.assertFalse(ds._is_start_arg(4242, "turn off timers"))
            self.assertTrue(ds._is_start_arg(4242, "please turn off timers now"))


class HostProof(unittest.TestCase):
    """`datastash doctor --host-proof`: host, proven yes or no, and the chain's shape; paths as patterns, no names."""

    def test_the_desktop_capture(self):
        with Patched(on_mac()), mock.patch.object(ds, "_darwin_exe_via", lambda pid: ("/x", "libc")):
            chain = mac_chain(MAC["chain"])
            exes = {c["pid"]: c["exe"] for c in MAC["chain"]}
            with mock.patch.object(ds, "_real_exe", lambda pid: exes.get(pid, "")):
                out = "\n".join(ds.host_proof_lines(chain, {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}))
        self.assertIn("host claimed: desktop", out)
        self.assertIn("host proven: yes (desktop)", out)
        self.assertIn("person gate: passes", out)
        self.assertIn("macOS real-path lookup: works (libc)", out)
        self.assertIn("~/Library/Application Support/Claude/claude-code/<version>/<hash>/claude.app", out)
        self.assertIn("host=desktop:disclaimer", out)
        user = os.path.basename(MAC["home"].rstrip("/"))
        self.assertNotIn(MAC["home"], out)
        self.assertNotIn("/" + user + "/", out)

    def test_vscode_and_terminal(self):
        with Patched(linux_env(VsCodeLinux.ENVS)), mock.patch.object(ds, "_real_exe", lambda pid: "/home/someone/bin/x"):
            out = "\n".join(ds.host_proof_lines(VSCODE, {"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}))
            self.assertIn("host proven: no", out)
            self.assertIn("person gate: refused (vscode)", out)
            self.assertIn("/home/<user>/bin/x", out)
            self.assertNotIn("someone", out)
            out = "\n".join(ds.host_proof_lines(TERMINAL, {"CLAUDE_CODE_ENTRYPOINT": "cli"}))
            self.assertIn("host claimed: none", out)
            self.assertIn("person gate: passes", out)
        with mock.patch.object(ds, "process_chain", lambda: None):
            self.assertIn("chain: can't be read here", ds.host_proof_lines(None, {}))

    def test_the_command_runs(self):
        rc = subprocess.run([sys.executable, "-I", BIN, "doctor", "--host-proof"], capture_output=True, text=True,
                            timeout=30, env=dict(os.environ, DATASTASH_NO_NETWORK="1"))
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertIn("host proven:", rc.stdout)
        self.assertIn("chain", rc.stdout)


if __name__ == "__main__":
    unittest.main()
