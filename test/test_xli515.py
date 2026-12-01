#!/usr/bin/env python3
"""Offline tests for XLI-515 (plugin 1.0.86): a session in a subfolder gets its parent's agent, never a stray agent
named after the folder.
Before (12-01, a fleet box: the agent login's agent belongs to the home folder): a session in ~/x signed in by emailed
code; _resolve ignored the home folder's agent for every folder under it, auto_name fell back to the folder's name, and
the sign-in registered a new agent "x", got its key and linked ~/x to it, so status went to "x". The Stop hook's
listener also told the session "this folder has no datastash agent ... Type /datastash:install" while the setup was in
flight; and `link XPM --project ~/x` left "x" in charge (the agent whose name sorted first kept the folder).
Now:
- D1: on an agent login (no desktop), a folder under the home folder with no link of its own is the home folder's agent
  (the one linked there, or the home folder's own agent); a desktop login keeps the 1.0.18 guard.
- D2: the AI's own known name (the session's agent name, else a "You are NAME" line in CLAUDE.md) comes before the
  folder's name, and when it names an agent this computer has, the folder is linked to that agent.
- D3: no "no agent" notice while the plugin sets the folder up or a setup is in flight; no 0.9.x wording.
- D4: a stray duplicate's link to the folder goes by itself (local files only; nothing deleted on datastash).
- link: the agent linked last is the one in charge of the folder.
No network; a throwaway HOME (a fake /home/shop layout) and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli515.py"""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import KEY, OWN, WB  # noqa: E402
from test_xli504 import KEY2, PROOF, PROOF2, SPARE, Base504, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

STRAY = "00000000-0000-0000-0000-0000000000bb"


class Base515(Base504):
    def setUp(self):
        super().setUp()
        self.sub = os.path.join(self.home, "x")  # ~/x, the session's folder
        os.makedirs(self.sub)

    def home_linked(self):
        """The home folder's own agent "shop" (installed in the home folder on this agent login, its key here)."""
        return self.add("shop", OWN, KEY, PROOF)

    def stray(self):
        """What 1.0.85 made at the email sign-in in ~/x: "x", with its key, linked to ~/x."""
        return self.add("x", STRAY, KEY2, PROOF2, here=self.sub)


class SubfolderReusesParent(Base515):
    def test_root_cause_a_subfolder_of_the_home_folder_is_the_home_folders_agent(self):
        self.home_linked()
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")
        deeper = os.path.join(self.sub, "deep", "er")
        os.makedirs(deeper)
        self.assertEqual(ds.agent_for(deeper)["slug"], "shop")
        self.assertEqual(ds.auto_name(self.sub, None), ("linked", "shop"))  # before: ("name", "x")
        self.assertIn('this folder is "shop"', ds.doctor_agent_line(self.sub, None))

    def test_an_explicit_home_link_is_reused_on_an_agent_login(self):
        a = self.add("worker", OWN, KEY, PROOF, here=self.folder)
        c = ds.read_json(ds.conf_path("worker"), {})
        ds.write_private(ds.conf_path("worker"), json.dumps(dict(c, projects=[os.path.realpath(self.home)])))
        self.assertEqual(a["slug"], "worker")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "worker")

    def test_the_1_0_18_guard_stays_for_a_desktop_login(self):
        self.add("worker", OWN, KEY, PROOF, here=self.folder)
        c = ds.read_json(ds.conf_path("worker"), {})
        ds.write_private(ds.conf_path("worker"), json.dumps(dict(c, projects=[os.path.realpath(self.home)])))
        ds.desktop_login = lambda: True
        self.assertIsNone(ds.agent_for(self.sub))  # a person's home link never makes every repo under it that agent
        self.assertIn("covers only that folder itself", ds.doctor_agent_line(self.sub, None))

    def test_a_folder_of_its_own_keeps_its_own_agent(self):
        self.home_linked()
        self.add("web", SPARE, KEY2, PROOF2, here=self.sub)
        c = ds.read_json(ds.conf_path("web"), {})
        self.assertEqual(ds.agent_for(self.sub)["slug"], "web")
        self.assertEqual(c["projects"], [os.path.realpath(self.sub)])

    def test_two_home_links_are_never_a_guess(self):
        for n, aid, k, p in (("one", OWN, KEY, PROOF), ("two", SPARE, KEY2, PROOF2)):
            self.add(n, aid, k, p, here=self.folder)
            c = ds.read_json(ds.conf_path(n), {})
            ds.write_private(ds.conf_path(n), json.dumps(dict(c, projects=[os.path.realpath(self.home)])))
        self.assertIsNone(ds.home_parent_agent(self.sub))

    def test_the_email_sign_in_in_the_subfolder_registers_nothing_new(self):
        """The incident: email-code sign-in in ~/x with the home folder's agent here (key here)."""
        self.home_linked()
        self.signed_in()
        inp = self.start_inp(folder=self.sub)
        ds.login_setup_kick(inp)
        self.assertEqual(self.bg(), [])  # no background setup of a new agent for ~/x
        self.assertIsNone(ds.auto_setup_name(self.sub, ds.this_session(inp), inp))
        sid = "s-code"
        ds.write_private(ds._code_req_path(sid), json.dumps({"device_code": "d" * 20, "waiting": "w" * 20,
                                                              "until": time.time() + 600}))
        self.answers[ds.EMAIL_CODE_PATH] = (200, {"ok": True})
        ds._pick_up_login = lambda w: True
        self.saved.setdefault("_pick_up_login", ds._pick_up_login)
        kind, name = ds.auto_name(self.sub, None)
        lines = ds.email_sign_in_code(sid, "123456", name, self.sub)
        self.assertTrue(any(ds.DONE_LINE in ln for ln in lines), lines)
        self.assertEqual([c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH], [])
        self.assertFalse(os.path.exists(ds.conf_path("x")))
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")


class KnownName(Base515):
    def claude_md(self, folder, text):
        with open(os.path.join(folder, "CLAUDE.md"), "w") as f:
            f.write(text)

    def test_you_are_lines(self):
        cases = {"# XPM\n\nYou are XPM, the agent for one line of business.\n": "xpm",
                 "You are **Builder-7**.\n": "builder-7",
                 "  You are Atlas\n": "atlas",
                 "You are a reviewer.\n": None,
                 "You are Claude, an AI.\n": None,
                 "You are XPM's builder on the box.\n": None,
                 "Nothing here.\n": None}
        for text, want in cases.items():
            self.claude_md(self.sub, text)
            self.assertEqual(ds.claude_md_name(self.sub), want, text)

    def test_a_parent_claude_md_names_the_folder_up_to_the_home_folder(self):
        deeper = os.path.join(self.sub, "src")
        os.makedirs(deeper)
        self.claude_md(self.sub, "You are Atlas, the build agent.\n")
        self.assertEqual(ds.claude_md_name(deeper), "atlas")
        outside = os.path.join(os.path.dirname(self.home), "CLAUDE.md")
        with open(outside, "w") as f:
            f.write("You are Outsider.\n")
        os.replace(os.path.join(self.sub, "CLAUDE.md"), os.path.join(self.sub, "CLAUDE.old"))
        self.assertIsNone(ds.claude_md_name(deeper))  # never above the home folder

    def test_the_known_name_comes_before_the_folder_name(self):
        ds.desktop_login = lambda: True  # no home folder agent: only the name rule
        self.claude_md(self.sub, "You are Atlas, the build agent.\n")
        self.assertEqual(ds.auto_name(self.sub, None), ("name", "atlas"))  # before: "x"
        self.assertEqual(ds.auto_name(self.sub, None, session_name="pilot"), ("name", "pilot"))

    def test_a_known_name_of_an_agent_here_links_the_folder_to_it(self):
        ds.desktop_login = lambda: True
        self.add("atlas", OWN, KEY, PROOF, here=self.folder)
        self.claude_md(self.sub, "You are Atlas, the build agent.\n")
        self.assertEqual(ds.auto_name(self.sub, None), ("link", "atlas"))
        inp = self.start_inp(folder=self.sub)
        self.assertIsNone(ds.auto_setup_name(self.sub, ds.this_session(inp), inp))  # never a registration
        a = ds.link_known_kick(self.sub, ds.this_session(inp), inp)
        self.assertEqual(a["slug"], "atlas")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "atlas")
        self.assertEqual(self.calls, [])  # local files only

    def test_the_sign_in_links_to_the_known_agent_never_a_second_one(self):
        ds.desktop_login = lambda: True
        self.add("atlas", OWN, KEY, PROOF, here=self.folder)
        self.claude_md(self.sub, "You are Atlas.\n")
        self.signed_in()
        kind, name = ds.auto_name(self.sub, None)
        self.assertEqual((kind, name), ("link", "atlas"))
        self.assertEqual(ds.login_install(name, self.sub), ds.DONE_LINE)
        self.assertEqual([c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH], [])
        self.assertEqual(ds.agent_for(self.sub)["slug"], "atlas")

    def test_the_auto_name_command_links_through_the_known_name(self):
        ds.desktop_login = lambda: True
        self.add("atlas", OWN, KEY, PROOF, here=self.folder)
        self.claude_md(self.sub, "You are Atlas.\n")
        os.environ["CLAUDE_PROJECT_DIR"] = self.sub
        self.addCleanup(os.environ.pop, "CLAUDE_PROJECT_DIR", None)
        self.saved.setdefault("auto_setup_check", ds.auto_setup_check)
        ds.auto_setup_check = lambda here, me=None: None
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_auto_name([])
        self.assertIn('linked: "atlas"', out.getvalue())
        self.assertEqual(ds.agent_for(self.sub)["slug"], "atlas")


class Notices(Base515):
    def test_no_no_agent_notice_while_a_setup_is_in_flight(self):
        self.signed_in()
        inp = self.start_inp(folder=self.folder)
        ds.login_setup_kick(inp)  # the background setup starts (its mark says so)
        self.assertTrue(ds.setup_in_flight(self.folder))
        self.saved.setdefault("_sets_up_here", ds._sets_up_here)
        ds._sets_up_here = lambda project, me=None: False  # the setup name went (set up meanwhile): still in flight
        self.assertIn("a setup of it is running now", ds.doctor_agent_line(self.folder, None))

    def test_the_lock_and_a_typed_step_count_as_in_flight(self):
        self.assertFalse(ds.setup_in_flight(self.folder))
        with ds._FolderSetupLock(self.folder) as held:
            self.assertTrue(held)
            import subprocess
            env = dict(os.environ, DATASTASH_NO_NETWORK="1")
            code = ("import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_WRONLY)\n"
                    "try:\n fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB); print('free')\nexcept OSError: print('held')")
            got = subprocess.run([sys.executable, "-I", "-c", code, ds._FolderSetupLock(self.folder).path], env=env,
                                 capture_output=True, text=True).stdout.strip()
            self.assertEqual(got, "held")
        ds.write_private(ds._step_busy_path("s-typed"), json.dumps({"at": time.time()}))
        self.assertTrue(ds.setup_in_flight(self.folder))

    def test_the_stop_hooks_notice_has_no_0_9_wording(self):
        text = ds.notice_text("oldlogin")
        self.assertNotIn("0.9", text)
        self.assertNotIn(" older ", text)
        with open(ds.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("an older (0.9.x) login", src)
        self.assertNotIn("listen: older login", src)

    def test_the_listener_tells_nothing_where_the_plugin_sets_up_or_a_setup_runs(self):
        self.signed_in()
        raised = []
        self.saved.setdefault("raise_notice", ds.raise_notice)
        ds.raise_notice = lambda cause, text: raised.append(cause)
        me = ds.this_session({"session_id": "s-l"})
        self.assertTrue(ds._sets_up_here(self.folder, me))
        inp = {"session_id": "s-l", "cwd": self.folder, "hook_event_name": "Stop"}
        self.saved.setdefault("hook_input", ds.hook_input)
        with redirect_stdout(io.StringIO()):
            ds._listen_start(inp, None, None)
        self.assertNotIn("oldlogin", raised)
        self.saved.setdefault("_sets_up_here", ds._sets_up_here)
        ds._sets_up_here = lambda project, me=None: False
        ds.write_private(ds._auto_mark_path(self.folder), json.dumps({"at": int(time.time()), "name": "web-app",
                                                                      "state": "fleet"}))
        with redirect_stdout(io.StringIO()):
            ds._listen_start(inp, None, None)
        self.assertNotIn("oldlogin", raised)  # a background setup of it started a moment ago
        ds._drop(ds._auto_mark_path(self.folder))
        from contextlib import redirect_stderr
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            ds._listen_start(inp, None, None)
        self.assertIn("oldlogin", raised)  # neither: told once to type /datastash:install, as before


class StrayCleanup(Base515):
    def explicit_home(self):
        a = self.add("xpm", OWN, KEY, PROOF, here=self.folder)
        c = ds.read_json(ds.conf_path("xpm"), {})
        ds.write_private(ds.conf_path("xpm"), json.dumps(dict(c, projects=[os.path.realpath(self.home)])))
        return a

    def test_a_stray_duplicate_is_unlinked_and_the_folder_is_the_parents_again(self):
        self.explicit_home()
        self.stray()
        self.assertEqual(ds.agent_for(self.sub)["slug"], "x")  # 1.0.85's state
        got = ds.unlink_stray_duplicate(self.sub)
        self.assertEqual(got["slug"], "xpm")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "xpm")
        c = ds.read_json(ds.conf_path("x"), {})
        self.assertEqual(c.get("projects"), [])
        self.assertEqual(c.get("duplicate_of"), "xpm")
        self.assertEqual(ds.read_key("x"), KEY2)  # its key and files stay
        self.assertEqual(self.calls, [])  # nothing sent, nothing deleted on datastash
        self.assertNotIn("x", [a["slug"] for a in ds.unlinked_agents()])  # never the one-agent fallback

    def test_the_home_folders_own_agent_needs_the_setup_mark_to_call_one_a_stray(self):
        self.home_linked()
        self.stray()
        self.assertIsNone(ds.unlink_stray_duplicate(self.sub))  # could be the person's own install: kept
        ds.write_private(ds._auto_mark_path(self.sub), json.dumps({"at": int(time.time()), "name": "x", "state": "fleet"}))
        self.assertEqual(ds.unlink_stray_duplicate(self.sub)["slug"], "shop")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "shop")

    def test_an_agent_of_its_own_name_or_with_other_folders_is_never_a_stray(self):
        self.explicit_home()
        self.add("web", STRAY, KEY2, PROOF2, here=self.sub)  # not the folder's name
        self.assertIsNone(ds.unlink_stray_duplicate(self.sub))
        ds.write_private(ds.conf_path("web"), json.dumps(dict(ds.read_json(ds.conf_path("web"), {}), name="x")))
        os.replace(ds.conf_path("web"), ds.conf_path("x"))
        c = ds.read_json(ds.conf_path("x"), {})
        ds.write_private(ds.conf_path("x"), json.dumps(dict(c, projects=c["projects"] + [self.folder])))
        self.assertIsNone(ds.unlink_stray_duplicate(self.sub))

    def test_never_on_a_desktop_login(self):
        self.explicit_home()
        self.stray()
        ds.desktop_login = lambda: True
        self.assertIsNone(ds.unlink_stray_duplicate(self.sub))
        self.assertEqual(ds.agent_for(self.sub)["slug"], "x")

    def test_the_claude_md_named_agent_takes_the_folder_from_a_stray(self):
        ds.desktop_login = lambda: True
        self.add("atlas", OWN, KEY, PROOF, here=self.folder)
        self.stray()
        with open(os.path.join(self.sub, "CLAUDE.md"), "w") as f:
            f.write("You are Atlas, the build agent.\n")
        self.assertEqual(ds.unlink_stray_duplicate(self.sub)["slug"], "atlas")
        self.assertEqual(ds.agent_for(self.sub)["slug"], "atlas")


class LinkInCharge(Base515):
    def test_the_agent_linked_last_is_in_charge(self):
        self.add("xpm", OWN, KEY, PROOF, here=self.folder)
        self.stray()
        os.environ["CLAUDE_PROJECT_DIR"] = self.sub
        self.addCleanup(os.environ.pop, "CLAUDE_PROJECT_DIR", None)
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_link(["xpm", "--project", self.sub])
        self.assertIn('No longer linked there: "x"', out.getvalue())
        self.assertEqual(ds.agent_for(self.sub)["slug"], "xpm")  # before: "x" (its name sorts first)
        self.assertEqual(ds.read_key("x"), KEY2)


if __name__ == "__main__":
    unittest.main()
