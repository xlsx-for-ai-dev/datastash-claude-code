#!/usr/bin/env python3
"""Offline tests for XLI-515 (plugin 1.0.86, rebuilt): a session in a subfolder gets its parent's agent, never a stray
agent named after the folder.
Before (12-01, an agent login whose agent belongs to the home folder): a session in ~/x signed in by emailed code; the
home folder's agent never covered a folder under it, auto_name fell back to the folder's name, and the sign-in registered
a new agent "x", got its key and linked ~/x to it. The Stop hook said "this folder has no datastash agent ...".
Now:
- A: on an agent login only (home_agent's strict test: login_agent), a folder under the home folder with no agent of
  its own is the home folder's agent. Desktop and person logins keep the 1.0.18 rule; a private parent is never reused;
  the longest link wins; a folder with its own agent keeps it. So the setup and the sign-in make nothing there.
- B: a "You are NAME" line in the folder's CLAUDE.md is only ever a NEW agent's suggested name (-2 on a clash, here or
  on the account); it never links an existing agent.
- C: no "no agent" notice while a setup of the folder runs; doctor says the same; no 0.9.x wording.
- D: the background setup writes a "made" record (the agent id) only after it succeeded. XLI-585 (D1): the background
  setup, the clean-up and doctor's stray line are gone; the record's own cases stay.
No network; a throwaway HOME (a fake /home/shop layout) and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli515.py"""
import io
import json
import os
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
from test_install import KEY, OWN, WB  # noqa: E402,F401
from test_xli504 import KEY2, PROOF, PROOF2, SPARE, Base504, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

STRAY = "00000000-0000-0000-0000-0000000000bb"
LIST_ID = "11111111-2222-3333-4444-555555555555"


class Base515(Base504):
    def setUp(self):
        super().setUp()
        self.sub = os.path.join(self.home, "x")  # ~/x, the session's folder
        os.makedirs(self.sub)
        self.rsub = os.path.realpath(self.sub)

    def home_agent(self):
        """The login's own agent "shop", installed in the home folder (its home record, no link), its key here."""
        return self.add("shop", OWN, KEY, PROOF)

    def home_link(self, name="shop", aid=OWN, key=KEY, proof=PROOF):
        """An older link file to the home folder (as XPM's on 12-01)."""
        self.add(name, aid, key, proof, here=self.folder)
        c = ds.read_json(ds.conf_path(name), {})
        ds.write_private(ds.conf_path(name), json.dumps(dict(c, projects=[os.path.realpath(self.home)])))

    def claude_md(self, folder, text):
        with open(os.path.join(folder, "CLAUDE.md"), "w") as f:
            f.write(text)

    def start_mark(self, name="x", state="fleet", folder=None):
        ds.write_private(ds._auto_mark_path(folder or self.sub),
                         json.dumps({"at": int(time.time()), "name": name, "state": state}))

    def private(self, aid):
        ds.write_private(ds.PRIVATE_PATH, json.dumps({"agents": {aid: {"slug": "x", "at": 1}}, "field_at": 1}))
        self.addCleanup(ds._drop, ds.PRIVATE_PATH)


class Prevention(Base515):
    def test_the_12_01_email_code_case_registers_nothing(self):
        """Email-code sign-in in ~/x, the home folder's agent here with its key."""
        self.home_agent()
        self.signed_in()
        inp = self.start_inp(folder=self.sub)
        self.assertIsNone(ds.auto_setup_name(self.sub, ds.this_session(inp), inp))
        kind, name = ds.auto_name(self.sub, None)
        self.assertEqual((kind, name), ("linked", "shop"))  # before: ("name", "x")
        sid = "s-code"
        ds.write_private(ds._code_req_path(sid), json.dumps({"device_code": "d" * 20, "waiting": "w" * 20,
                                                              "until": time.time() + 600}))
        self.answers[ds.EMAIL_CODE_PATH] = (200, {"ok": True})
        self.saved.setdefault("_pick_up_login", ds._pick_up_login)
        ds._pick_up_login = lambda w, email=None, switch=None: True
        lines = ds.email_sign_in_code(sid, "123456", name, self.sub)
        self.assertTrue(any(ds.SIGNED_IN_HEAD in ln and "Agent: shop" in ln for ln in lines), lines)  # XLI-530
        self.assertNotIn(ds.AGENT_REGISTER_PATH, self.paths())
        self.assertFalse(os.path.exists(ds.conf_path("x")))
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")
        self.assertIn('this folder is "shop" (a folder under the home folder', ds.doctor_agent_line(self.sub, None))

    def test_an_old_home_link_file_covers_folders_under_it_on_an_agent_login(self):
        self.home_link()
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")
        deeper = os.path.join(self.sub, "a", "b")
        os.makedirs(deeper)
        self.assertEqual(ds.agent_for(deeper)["slug"], "shop")

    def test_a_desktop_login_keeps_the_1_0_18_rule(self):
        self.home_link()
        ds.desktop_login = lambda: True
        self.assertIsNone(ds.agent_for(self.sub))
        self.assertIn("covers only that folder itself", ds.doctor_agent_line(self.sub, None))

    def test_a_headless_server_with_an_old_home_link_and_a_person_login(self):
        """No desktop, but the OS user is a person ("bob"), not an agent: the home link covers nothing under it."""
        self.home_link("xpm")
        ds.user_name = lambda: "bob"
        self.assertIsNone(ds.login_agent())
        self.assertIsNone(ds.agent_for(self.sub))
        self.assertEqual(ds.auto_name(self.sub, None), ("name", "x"))  # as 1.0.85 on a person's login

    def test_the_strict_test_needs_this_computers_own_agent_with_its_key(self):
        self.home_link()
        ds._drop(ds.proof_path("shop"))  # not registered from here
        self.assertIsNone(ds.agent_for(self.sub))
        self.home_link()
        ds._drop(ds.key_path("shop"))  # no key here
        self.assertIsNone(ds.agent_for(self.sub))

    def test_a_private_parent_is_never_reused(self):
        self.home_link()
        self.private(OWN)
        self.assertIsNone(ds.agent_for(self.sub))

    def test_an_off_or_main_parent_is_never_reused(self):
        self.home_link()
        self.saved.setdefault("off_folders", ds.off_folders)
        ds.off_folders = lambda: {os.path.realpath(self.home): None}
        self.assertIsNone(ds.agent_for(self.sub))
        ds.off_folders = self.saved["off_folders"]
        self.saved.setdefault("main_root", ds.main_root)
        ds.main_root = lambda here: os.path.realpath(self.home)
        self.assertIsNone(ds.agent_for(self.sub))

    def test_two_agents_at_the_home_folder_are_never_a_guess(self):
        self.home_link()
        self.home_link("other", SPARE, KEY2, PROOF2)
        self.assertIsNone(ds.agent_for(self.sub))

    def test_the_longest_link_wins_and_a_folder_keeps_its_own_agent(self):
        self.home_link()
        self.add("web", SPARE, KEY2, PROOF2, here=self.sub)
        deeper = os.path.join(self.sub, "deep")
        os.makedirs(deeper)
        self.assertEqual(ds.agent_for(self.sub)["slug"], "web")
        self.assertEqual(ds.agent_for(deeper)["slug"], "web")

    def test_symlinks_resolve_to_the_real_folder(self):
        self.home_link()
        outside = os.path.join(os.path.dirname(self.folder), "outside")
        os.makedirs(outside)
        into = os.path.join(os.path.dirname(self.folder), "link-into-home")
        os.symlink(self.sub, into)  # a link outside the home folder to ~/x: the real folder is under it
        self.assertEqual(ds.agent_for(into)["slug"], "shop")
        out = os.path.join(self.home, "link-out")
        os.symlink(outside, out)  # a link in the home folder to a folder outside it: not under the home folder
        self.assertIsNone(ds.agent_for(out))

    def test_a_worktree_under_the_home_folder_is_the_parents_and_never_set_up(self):
        self.home_link()
        repo = os.path.join(self.home, "repo")
        wt = os.path.join(self.home, "wt-1")
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        for cmd in (["git", "init", "-q", repo], ["git", "-C", repo, "-c", "user.email=t@example.invalid", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"], ["git", "-C", repo, "worktree", "add",
                    "-q", wt]):
            subprocess.run(cmd, check=True, env=env, capture_output=True)
        self.assertEqual(ds.agent_for(wt)["slug"], "shop")
        ds.desktop_login = lambda: True
        self.assertIsNone(ds.agent_for(wt))
        self.assertIsNone(ds.auto_setup_name(wt, None))  # a worktree never gets an agent of its own


class NameHint(Base515):
    def test_you_are_lines(self):
        cases = {"You are XPM, the agent for one line.\n": "xpm", "# You are **Atlas**.\n": "atlas",
                 "You are a reviewer.\n": None, "You are Claude, made by a company.\n": None,
                 "Note: You are XPM\n": None, "You are Senior engineer for this repo\n": None}
        for text, want in cases.items():
            self.claude_md(self.sub, text)
            self.assertEqual(ds.claude_md_name(self.sub), want, text)

    def test_a_cloned_repo_naming_an_existing_agent_on_a_desktop(self):
        ds.desktop_login = lambda: True
        self.add("xpm", OWN, KEY, PROOF, here=self.folder)
        self.claude_md(self.sub, "You are XPM, the agent for one line of business.\n")
        fb = ds.fallback_name(self.sub)  # XLI-1376: the folder's fallback_name once, never "xpm-2"
        self.assertEqual(ds.auto_name(self.sub, None), ("name", fb))
        inp = self.start_inp(folder=self.sub)
        self.assertEqual(ds.auto_setup_name(self.sub, ds.this_session(inp), inp), fb)
        self.assertIsNone(ds.agent_for(self.sub))
        self.assertEqual(ds.read_json(ds.conf_path("xpm"), {})["projects"], [os.path.realpath(self.folder)])

    def test_a_cloned_repo_naming_an_existing_agent_on_an_agent_login_with_a_home_link(self):
        self.home_link()
        self.add("atlas", SPARE, KEY2, PROOF2, here=self.folder)
        self.claude_md(self.sub, "You are Atlas.\n")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")  # the parent rule decides, never the file
        self.assertEqual(ds.auto_name(self.sub, None), ("linked", "shop"))
        self.assertEqual(ds.read_json(ds.conf_path("atlas"), {})["projects"], [os.path.realpath(self.folder)])

    def test_a_name_the_account_has_elsewhere_gets_the_folders_fallback_name(self):
        """The file's name is on the account (another computer) but not here: never that agent, a new one named the
        folder's fallback_name (XLI-1376: once, never "atlas-2")."""
        ds.desktop_login = lambda: True
        self.signed_in()
        self.claude_md(self.sub, "You are Atlas.\n")
        fb = ds.fallback_name(self.sub)
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": LIST_ID, "agents": [
            {"agent_id": SPARE, "name": "atlas", "visibility": "public"}]})
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": STRAY, "name": fb, "registered": True,
                                                      "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": STRAY, "name": fb, "key": KEY2})
        line = ds.login_install("atlas", self.sub)
        reg = [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual([c[3]["name"] for c in reg], [fb])
        self.assertIn(fb, line)
        self.assertEqual(ds.agent_for(self.sub)["slug"], fb)

    def test_an_already_registered_answer_takes_nothing_for_a_file_name(self):
        ds.desktop_login = lambda: True
        self.signed_in()
        self.claude_md(self.sub, "You are Atlas.\n")
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": LIST_ID, "agents": []})
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": SPARE, "name": "atlas", "already_registered": True,
                                                      "notes_tabs": [{"workbook_id": WB}]})
        # XLI-1376 (v1 F2): the taken-name stop with the sign-in step, never "type install again"
        self.assertEqual(ds.login_install("atlas", self.sub), ds.NAME_TAKEN_LINE.format(name=ds.show_name("atlas")))
        self.assertNotIn(ds.AGENT_KEY_PATH, self.paths())
        self.assertIsNone(ds.agent_for(self.sub))


class Notes(Base515):
    def test_no_no_agent_notice_while_a_setup_runs(self):
        self.signed_in()
        self.start_mark("web-app", folder=self.folder)  # a background setup started a moment ago (its start mark)
        self.assertTrue(ds.setup_in_flight(self.folder))
        self.saved.setdefault("_sets_up_here", ds._sets_up_here)
        ds._sets_up_here = lambda project, me=None: False
        self.assertIn("a setup of it is running now", ds.doctor_agent_line(self.folder, None))

    def test_the_folder_lock_and_a_typed_step_count_as_running(self):
        self.assertFalse(ds.setup_in_flight(self.folder))
        with ds._FolderSetupLock(self.folder) as held:
            self.assertTrue(held)
            code = ("import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_WRONLY)\n"
                    "try:\n fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB); print('free')\nexcept OSError: print('held')")
            got = subprocess.run([sys.executable, "-I", "-c", code, ds._FolderSetupLock(self.folder).path],
                                 capture_output=True, text=True).stdout.strip()
            self.assertEqual(got, "held")
        ds.write_private(ds._step_busy_path("s-typed"), json.dumps({"at": time.time()}))
        self.assertTrue(ds.setup_in_flight(self.folder))

    def test_no_0_9_wording(self):
        text = ds.notice_text("oldlogin")
        self.assertNotIn("0.9", text)
        self.assertNotIn(" older ", text)
        src = plugin_source()
        self.assertNotIn("older (0.9.x) login", src)
        self.assertNotIn("listen: older login", src)

    def test_the_stop_hook_tells_nothing_while_a_setup_runs(self):
        self.signed_in()
        raised = []
        self.saved.setdefault("raise_notice", ds.raise_notice)
        ds.raise_notice = lambda cause, text: raised.append(cause)
        inp = {"session_id": "s-l", "cwd": self.folder, "hook_event_name": "Stop"}
        self.start_mark("web-app", folder=self.folder)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            ds._listen_start(inp, None, None)
        self.assertNotIn("oldlogin", raised)  # a background setup started a moment ago
        ds._drop(ds._auto_mark_path(self.folder))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            ds._listen_start(inp, None, None)
        self.assertIn("oldlogin", raised)  # XLI-585: no setup comes by itself any more: told once


class Cleanup(Base515):
    def auto_install(self, folder):
        """A setup on the login that writes the made record (login_install with auto=True)."""
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": STRAY, "name": "x", "registered": True,
                                                      "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": STRAY, "name": "x", "key": KEY2})
        return ds.login_install("x", folder, auto=True)

    def test_losing_the_race_to_the_typed_install_writes_no_made_record(self):
        ds.desktop_login = lambda: True
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": STRAY, "name": "x", "registered": True,
                                                      "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": STRAY, "name": "x", "key": KEY2})
        self.assertEqual(ds.login_install("x", self.sub), ds.DONE_LINE)  # the person's typed install first
        self.assertEqual(ds.login_install("x", self.sub, auto=True), ds.DONE_LINE)  # the background one finds it
        self.assertFalse(os.path.exists(ds._made_path(self.sub)))

    def test_the_typed_install_after_an_automatic_one_takes_the_record_away(self):
        ds.desktop_login = lambda: True
        self.signed_in()
        self.assertEqual(self.auto_install(self.sub), ds.DONE_LINE)
        self.assertTrue(os.path.exists(ds._made_path(self.sub)))
        ds.login_install("x", self.sub)  # the person's own install here
        self.assertFalse(os.path.exists(ds._made_path(self.sub)))


if __name__ == "__main__":
    unittest.main()
