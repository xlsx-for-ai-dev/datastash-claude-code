#!/usr/bin/env python3
"""Offline tests for XLI-1376 (comms P1): the plugin makes no -N (counter) agent names.
Before: a reserved, held, gone-elsewhere or server-"taken" name made robin-2, robin-3 ...; on a key-mode login the
server refuses every new name (folder_agent_only, XLI-881/958), so the person was left on a dead end line.
Now:
- no path makes a counter name: a reserved or held name takes the folder's fallback_name once; a server "taken", "bound"
  or folder_agent_only answer is never retried under another name (one POST);
- each such stop shows the server's line plus NAME_STEP: **datastash logout**, then **datastash sync you@email.com**,
  and the plain cost (the logout switches off this computer's other agents; a session in each folder sets them up again);
- a free name changes nothing.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_p1_no_counter_names.py"""
import json
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import KEY, OWN, TOOL, WB, ds  # noqa: E402
from test_xli493 import ACCESS, GRANT, LOGIN_ANSWER, REFRESH, NewFolderKey  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

STRAY = "00000000-0000-0000-0000-0000000000cc"
TAKEN_LINE = ('Another connection in this account already registered "robin". Pick another name. Nothing was saved.')
REFUSED_LINE = ("Nothing was made: on this computer's sign-in each folder already is its agent. Start a Claude Code "
                "session in that folder.")
LOGOUT = "**datastash logout**"
SYNC = "**datastash sync you@email.com**"
COUNTER = re.compile(r"-\d+$")


class NoCounterNames(NewFolderKey):
    def setUp(self):
        super().setUp()
        for k in ("login_token", "computer_cred", "_login_list"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.login_token = lambda *a, **k: "stub-not-a-token"  # a key-mode login (a sign-in without the computer flag)
        ds.computer_cred = lambda: False
        self.refuse = {}  # name -> (status, body): the server's answer to a register of that name
        inner = ds.http

        def http(method, path, key=None, body=None, **kw):
            if path == ds.AGENT_REGISTER_PATH:
                got = self.refuse.get(body["name"])
                if got:
                    self.calls.append((method, path, key, body))
                    raise ds.ApiError(*got)
            return inner(method, path, key=key, body=body, **kw)
        ds.http = http

    def names(self):
        return [c[3]["name"] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]

    def sub(self, name):
        d = os.path.join(os.path.dirname(self.folder), name)
        os.makedirs(d, exist_ok=True)
        return d

    def only_plain(self, names, *taken):
        """No name posted is a counter name made from a taken one."""
        for n in names:
            for t in taken:
                self.assertFalse(re.fullmatch(re.escape(t) + r"-\d+", n), f"{n} was made from taken {t}")

    def step_in(self, line):
        self.assertIn(LOGOUT, line)
        self.assertIn(SYNC, line)
        self.assertIn("switches off the other agents", line)  # D5: what the logout costs, plainly
        self.assertIn("start a Claude Code session in each", line)


class KeyModeStops(NoCounterNames):
    def test_t1_a_taken_name_is_one_post_and_the_servers_line_plus_the_step(self):
        folder = self.sub("robin")
        self.refuse["robin"] = (409, {"code": "agent_name_taken", "message": TAKEN_LINE})
        line = ds._login_install("robin", folder)
        self.assertEqual(self.names(), ["robin"])  # never robin-2
        self.assertIn("Pick another name", line)  # the server's own line
        self.step_in(line)

    def test_t1_agent_bound_and_another_computer_line_are_one_post_too(self):
        folder = self.sub("robin")
        far = ("robin is on laptop (last seen 3 days ago). Type **datastash computer remove laptop** to free it. Or pick "
               "another name. Nothing was saved.")
        self.refuse["robin"] = (409, {"code": "agent_bound", "message": far})
        line = ds._login_install("robin", folder)
        self.assertEqual(self.names(), ["robin"])
        self.assertIn("datastash computer remove laptop", line)
        self.step_in(line)

    def test_t2_folder_agent_only_ends_with_the_step(self):
        folder = self.sub("robin")
        self.refuse["robin"] = (403, {"code": "folder_agent_only", "message": REFUSED_LINE})
        line = ds._login_install("robin", folder)
        self.assertEqual(self.names(), ["robin"])
        self.assertIn("each folder already is its agent", line)
        self.step_in(line)
        self.assertTrue(line.rstrip().endswith(getattr(ds, "NAME_STEP", "NAME_STEP missing")), line)

    def test_t2_a_server_refusal_of_another_kind_keeps_its_old_line(self):
        folder = self.sub("robin")
        self.refuse["robin"] = (500, {"code": "oops", "message": "datastash had a problem."})
        line = ds._login_install("robin", folder)
        self.assertEqual(self.names(), ["robin"])
        self.assertNotIn(LOGOUT, line)

    def test_t3_the_step_is_two_real_typed_commands(self):
        step = getattr(ds, "NAME_STEP", None)
        self.assertIsInstance(step, str, "NAME_STEP does not exist")
        bold = re.findall(r"\*\*(.+?)\*\*", step)
        self.assertEqual(bold, ["datastash logout", "datastash sync you@email.com"])
        self.assertEqual(ds.cli_step_phrase(bold[0]), ("logout", None))
        self.assertTrue(ds.SYNC_EMAIL_RE.fullmatch(bold[1]))
        self.assertNotIn("dds name", step)
        self.assertNotIn("datastash move", step)
        self.assertIn("switches off the other agents", step)
        self.assertIn("start a Claude Code session in each", step)

    def test_t3_after_the_computer_sign_in_the_install_registers_nothing(self):
        folder = self.sub("robin")
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)  # as the email sign-in saves it
        ds.computer_cred = lambda: True
        self.assertEqual(ds.login_install("robin", folder), ds.DONE_LINE)
        self.assertEqual(self.names(), [])

    def test_t4_register_once_is_one_post_and_enroll_says_taken(self):
        folder = self.sub("robin")
        self.refuse["robin"] = (409, {"code": "agent_name_taken", "message": TAKEN_LINE})
        with self.assertRaises(ds.ApiError):
            ds._register_once("tok", folder)
        self.assertEqual(self.names(), ["robin"])  # no retry under robin-2
        del self.calls[:]
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)
        self.assertEqual(ds.enroll_folder(folder), "taken")
        self.assertEqual(self.names(), ["robin"])
        line = "\n".join(ds.install_answer("taken", {"name": "robin"})) if not isinstance(
            ds.install_answer("taken", {"name": "robin"}), str) else ds.install_answer("taken", {"name": "robin"})
        self.assertNotIn("was not reached", line)
        self.step_in(line)

    def test_t4_enroll_says_taken_for_folder_agent_only_too(self):
        folder = self.sub("robin")
        self.refuse["robin"] = (403, {"code": "folder_agent_only", "message": REFUSED_LINE})
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT)
        self.assertEqual(ds.enroll_folder(folder), "taken")


class NoCounterAnywhere(NoCounterNames):
    def test_t5_a_name_held_by_another_agent_here_takes_the_fallback_name(self):
        folder = self.sub("notes")
        ds.save_agent("notes", OWN, KEY, WB, self.sub("elsewhere"))
        fb = ds.fallback_name(folder)
        self.assertEqual(ds._free_name(folder), fb)
        self.assertEqual(ds.auto_name(folder, None), ("name", fb))
        self.assertEqual(self.names(), [])

    def test_t5_a_folder_called_all_never_gets_all_2(self):
        folder = self.sub("all")
        self.assertEqual(ds._free_name(folder), ds.fallback_name(folder))
        self.assertEqual(ds.auto_name(folder, None), ("name", ds.fallback_name(folder)))
        self.assertEqual(ds._free_name(folder, prefer="all"), ds.fallback_name(folder))

    def test_t5_register_once_posts_the_fallback_name_for_a_held_name(self):
        folder = self.sub("notes")
        ds.save_agent("notes", OWN, KEY, WB, self.sub("elsewhere"))
        ds._register_once("tok", folder)
        self.assertEqual(self.names(), [ds.fallback_name(folder)])
        self.only_plain(self.names(), "notes")

    def test_t5_a_name_gone_elsewhere_takes_the_fallback_name(self):
        folder = self.sub("atlas")
        ds._name_gone_elsewhere = lambda n, p: n == "atlas"
        self.saved.setdefault("_name_gone_elsewhere", None)
        ds.desktop_login = lambda: True
        inp = self.start_inp(folder=folder)
        self.assertEqual(ds.auto_setup_name(folder, ds.this_session(inp), inp), ds.fallback_name(folder))

    def test_t5_fallback_gone_too_sets_nothing_up(self):
        folder = self.sub("atlas")
        fb = ds.fallback_name(folder)
        ds._name_gone_elsewhere = lambda n, p: n in ("atlas", fb)
        self.saved.setdefault("_name_gone_elsewhere", None)
        inp = self.start_inp(folder=folder)
        self.assertIsNone(ds.auto_setup_name(folder, ds.this_session(inp), inp))

    def test_t7_no_counter_helper_is_left(self):
        self.assertFalse(hasattr(ds, "_next_name"))


class Fresh(NoCounterNames):
    """XLI-515 B: a name that came from a file (CLAUDE.md) is only ever a new agent's."""

    def listing(self, *names):
        ds._login_list = lambda: {"list_id": "11111111-2222-3333-4444-555555555555",
                                  "agents": [{"agent_id": STRAY, "name": n, "visibility": "public"} for n in names]}

    def test_t6_key_mode_name_on_the_account_takes_the_fallback_once(self):
        folder = self.sub("atlas")
        fb = ds.fallback_name(folder)
        self.listing("atlas")
        ds._login_install("atlas", folder, fresh_only=True)
        self.assertEqual(self.names(), [fb])
        self.only_plain(self.names(), "atlas")

    def test_t6_key_mode_name_and_fallback_both_on_the_account_stops_with_the_step(self):
        folder = self.sub("atlas")
        self.listing("atlas", ds.fallback_name(folder))
        line = ds._login_install("atlas", folder, fresh_only=True)
        self.assertEqual(self.names(), [])  # nothing is posted
        self.assertNotEqual(line, ds.INSTALL_FAILED_LINE)
        self.assertIn('"atlas" is already an agent on your account', line)
        self.step_in(line)

    def test_t6_key_mode_already_registered_answer_is_the_step_never_install_again(self):
        folder = self.sub("atlas")
        self.listing()
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": STRAY, "name": "atlas", "already_registered": True,
                                                      "notes_tabs": [{"workbook_id": WB}]})
        line = ds._login_install("atlas", folder, fresh_only=True)
        self.assertNotEqual(line, ds.INSTALL_FAILED_LINE)
        self.step_in(line)

    def reg_call(self, name, body):
        inp = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": TOOL + "ledger_agent_register",
               "tool_input": {"name": name}, "cwd": self.folder,
               "tool_response": [{"type": "text", "text": json.dumps(body)}]}
        return ds.command_tool(inp)

    def test_t6_connector_a_file_name_the_account_has_registers_the_fallback_once(self):
        folder = self.folder
        ds.save_cmd("s1", {"sid": "s1", "prompt": "/datastash:install", "at": time.time(), "kind": "install",
                           "name": "atlas", "here": folder, "fresh": True})
        out = self.reg_call("atlas", {"agent_id": STRAY, "name": "atlas", "already_registered": True})
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn('name "%s"' % ds.fallback_name(folder), ctx)
        self.assertNotRegex(ctx, r'name "atlas-\d+"')

    def test_t6_connector_with_the_fallback_taken_too_suggests_no_name(self):
        folder = self.folder
        fb = ds.fallback_name(folder)
        ds.save_cmd("s1", {"sid": "s1", "prompt": "/datastash:install", "at": time.time(), "kind": "install",
                           "name": "atlas", "here": folder, "fresh": True, "taken": [fb]})
        out = self.reg_call("atlas", {"agent_id": STRAY, "name": "atlas", "already_registered": True})
        ctx = out["hookSpecificOutput"]["additionalContext"]
        self.step_in(ctx)
        self.assertNotIn("Call ledger_agent_register again", ctx)
        self.assertNotRegex(ctx, r'name "[a-z0-9-]+-\d+"')


class FreeName(NoCounterNames):
    def test_a_free_name_is_the_folders_own_and_one_post(self):
        folder = self.sub("robin")
        self.assertEqual(ds._free_name(folder), "robin")
        self.assertEqual(ds._free_name(folder, prefer="robin"), "robin")
        self.assertEqual(ds.auto_name(folder, None), ("name", "robin"))
        ds._register_once("tok", folder)
        self.assertEqual(self.names(), ["robin"])

    def test_a_free_name_installs_as_it_did(self):
        folder = self.sub("robin")
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN, "name": "robin", "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": OWN, "name": "robin", "key": KEY, "answer_key": "x"})
        line = ds._login_install("robin", folder)
        self.assertEqual(self.names(), ["robin"])
        self.assertNotIn(LOGOUT, line)

    def test_a_fresh_free_name_is_one_post_of_that_name(self):
        folder = self.sub("atlas")
        ds._login_list = lambda: {"list_id": "11111111-2222-3333-4444-555555555555", "agents": []}
        ds._login_install("atlas", folder, fresh_only=True)
        self.assertEqual(self.names(), ["atlas"])


if __name__ == "__main__":
    unittest.main()
