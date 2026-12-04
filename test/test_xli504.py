#!/usr/bin/env python3
"""Offline tests for XLI-504 (plugin 1.0.70): agent logins that work in their home folder, no spare "-2" agents, and a
refused key fixed by the plugin itself. No person steps.
Before (a fleet box like Shop's: the login "shop", its sessions in /home/shop, the HOME folder):
- the home folder can never be linked, so the agent "shop" had no folder; the email sign-in in the home folder named the
  agent after the computer's user ("shop"), found "shop" on this computer but not linked to the home folder, and so
  registered "shop-2" (auto_name's -2 rule). With two agents and no folder, the session got neither (no guessing) and
  doctor said "this folder has no datastash agent"; the notice asked the person to link the folder.
- a refused key (Magpie's) parked the listener until the person asked for a new key.
Now:
- on an agent login only (no desktop; exactly one agent named as the OS user, registered from here with its key here;
  no agent here with a folder), the home folder is that agent by itself; on a laptop the home folder stays as in 1.0.69
  and "datastash main" works there (r2, H1); a new agent is still never made in the home folder by itself;
- a sign-in or install never makes a "-2" for this computer's own agent (it registers again as itself);
- a spare "<name>-2" the plugin made by mistake (no folder, never used here, nothing of its own on datastash, its key
  here) is removed by the listener on its own key, under the spare's own listener lock, its files moved to the trash;
- a refused key of this computer's own agent on a computer with its own login gets one try at a new key by itself
  (register as itself, the first key only if it holds none: a key that works elsewhere is never stopped; once per
  refused key, once a day), and doctor says whether it worked or why not;
- no notice or doctor line asks the person to link a folder or remove an agent, or promises a setup that won't come.
No network; a throwaway HOME (a fake /home/shop layout) and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli504.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ANSWER, KEY, OWN, WB  # noqa: E402
from test_xli493 import NewFolderKey, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

SPARE = "00000000-0000-0000-0000-0000000000aa"
KEY2, NEWKEY = "ldgr_ag_" + "s" * 40, "ldgr_ag_" + "n" * 40
PROOF, PROOF2 = "p" * 43, "q" * 43


class Base504(NewFolderKey):
    def setUp(self):
        super().setUp()
        for k in ("HOME", "user_name", "listener_running", "desktop_login"):
            self.saved.setdefault(k, getattr(ds, k))
        root = os.path.dirname(self.folder)
        self.home = os.path.join(root, "home", "shop")  # a fake /home/shop: the login's HOME, where its sessions run
        os.makedirs(self.home)
        ds.HOME = self.home
        ds.user_name = lambda: "shop"
        ds.listener_running = lambda s: (False, {})
        ds.desktop_login = lambda: False  # a fleet box's agent login (no desktop); the laptop tests turn it on
        self.saved.setdefault("NOTICES_FILE", ds.NOTICES_FILE)
        ds.NOTICES_FILE = os.path.join(ds.STATE, "notices.json")  # this test's own notices (they are really read)

    def add(self, name, agent_id, key, proof, here=None):
        return ds.save_agent(name, agent_id, key, WB, here or self.home, proof=proof)

    def shop_like(self):
        """Shop's computer after 1.0.66: "shop" and the spare "shop-2", both with keys here and no folder."""
        self.add("shop", OWN, KEY, PROOF)
        self.add("shop-2", SPARE, KEY2, PROOF2)


class HomeFolder(Base504):
    def test_the_home_folder_is_its_own_agents_by_itself(self):
        self.shop_like()
        a = ds.agent_for(self.home)
        self.assertEqual(a["slug"], "shop")
        self.assertIsNone(a.get("via"))  # this folder's own agent, not a guess
        self.assertNotIn("projects", ds.read_json(ds.conf_path("shop"), {}))  # no link file written
        self.assertIn('"shop" (the home folder: its own agent, linked by itself)', ds.doctor_agent_line(self.home, None))
        sub = os.path.join(self.home, "repo")
        os.makedirs(sub)
        self.assertIsNone(ds.resolve(sub)[0])  # never every folder under the home folder

    def test_an_agent_not_named_as_the_login_is_never_the_home_folders(self):
        """r2 (H1): the one agent with no folder is no longer taken: only the login's own name is an agent login."""
        ds.user_name = lambda: "dev"
        self.add("worker", OWN, KEY, PROOF)
        self.assertIsNone(ds.agent_for(self.home))
        got = ds.listen_target(self.home)
        self.assertEqual((got["slug"], got.get("via")), ("worker", "only-agent"))  # 1.0.69's fallback, never marked

    def test_the_agent_login_signal_needs_every_part(self):
        self.add("shop", OWN, KEY, PROOF)
        self.assertEqual(ds.read_json(ds.conf_path("shop"), {}).get("home"), os.path.realpath(self.home))  # the record
        self.assertEqual(ds.home_agent()["slug"], "shop")
        ds.desktop_login = lambda: True  # a person's desktop (macOS, Windows, a graphical session)
        self.assertIsNone(ds.home_agent())
        ds.desktop_login = lambda: False
        self.add("other", SPARE, KEY2, PROOF2, here=self.folder)  # any agent here with a folder: a person's computer
        self.assertIsNone(ds.home_agent())
        os.replace(ds.conf_path("other"), ds.conf_path("other") + ".x")
        self.assertEqual(ds.home_agent()["slug"], "shop")
        c = ds.read_json(ds.conf_path("shop"), {})
        ds.write_private(ds.conf_path("shop"), json.dumps(dict(c, home="/elsewhere")))  # installed in another home
        self.assertIsNone(ds.home_agent())
        ds.write_private(ds.conf_path("shop"), json.dumps(c))
        os.replace(ds.proof_path("shop"), ds.proof_path("shop") + ".x")  # not registered from this login
        self.assertIsNone(ds.home_agent())

    def test_the_desktop_signal(self):
        ds.desktop_login = self.saved["desktop_login"]
        env = {k: os.environ.pop(k, None) for k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")}
        try:
            self.assertEqual(ds.desktop_login(), sys.platform == "darwin" or sys.platform.startswith("win"))
            for k, v in (("DISPLAY", ":0"), ("WAYLAND_DISPLAY", "wayland-0"), ("XDG_SESSION_TYPE", "x11")):
                os.environ[k] = v
                self.assertTrue(ds.desktop_login(), k)
                os.environ.pop(k)
            os.environ["XDG_SESSION_TYPE"] = "tty"
            self.assertEqual(ds.desktop_login(), sys.platform == "darwin" or sys.platform.startswith("win"))
        finally:
            for k, v in env.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v

    def test_an_agent_without_its_key_here_is_not_the_home_folders(self):
        self.add("shop", OWN, KEY, PROOF)
        os.replace(ds.key_path("shop"), ds.key_path("shop") + ".gone")
        self.assertIsNone(ds.agent_for(self.home))

    def test_a_laptops_home_folder_never_gets_a_new_agent_by_itself(self):
        self.signed_in()
        inp = self.start_inp(folder=self.home)
        self.assertIsNone(ds.auto_setup_name(self.home, ds.this_session(inp), inp))
        ds.login_setup_kick(inp)
        self.assertEqual(self.bg(), [])
        self.assertIn("never sets up an agent in by itself", ds.doctor_agent_line(self.home, None))
        self.assertNotIn("Link", ds.doctor_agent_line(self.home, None))

    def test_status_shows_the_home_folder_for_its_agent(self):
        self.shop_like()
        from contextlib import redirect_stdout
        import io
        with redirect_stdout(io.StringIO()) as out:
            ds.cmd_status([])
        lines = {ln.split(":", 1)[0]: ln for ln in out.getvalue().splitlines()}
        self.assertIn("folders: ~ (the home folder, by itself)", lines['"shop"'])
        self.assertIn("folders: none", lines['"shop-2"'])


class LaptopHome(Base504):
    """r2 (H1): a person's laptop. The home folder never quietly becomes an agent, and "datastash main" works there,
    exactly as in 1.0.69 (the one-agent fallback listens without marking the session)."""

    def setUp(self):
        super().setUp()
        for k in ("hook_input", "catch_up"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.catch_up = lambda *a, **k: ([], None)

    def session_start_then_main(self, sid):
        import io
        from contextlib import redirect_stdout
        ds.hook_input = lambda: {"session_id": sid, "cwd": self.home, "hook_event_name": "SessionStart"}
        old = {k: os.environ.get(k) for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID")}
        os.environ.update({"CLAUDE_PROJECT_DIR": self.home, "CLAUDE_CODE_SESSION_ID": sid})
        self.session_in(self.home, sid)  # XLI-669: a new session's own Claude Code process, started in that folder
        try:
            with redirect_stdout(io.StringIO()):
                ds.cmd_check([])
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(ds.cmd_main([]), 0)
        finally:
            for k, v in old.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v
        return ds.main_refusal(ds.this_session({"session_id": sid})), out.getvalue()

    def test_datastash_main_works_in_a_laptop_home_folder_with_one_agent_with_no_folder(self):
        ds.desktop_login = lambda: True
        ds.user_name = lambda: "alice"
        self.add("api", OWN, KEY, PROOF)  # the one keyed agent with no folder
        self.assertIsNone(ds.agent_for(self.home))
        self.assertEqual(ds.listen_target(self.home)["via"], "only-agent")
        why, out = self.session_start_then_main("s-laptop-1")
        self.assertIsNone(why)
        self.assertNotIn("can't become", out)
        self.assertNotIn('linked to the agent "api"', out)

    def test_even_an_agent_named_as_the_user_leaves_a_laptops_home_folder_the_persons(self):
        ds.desktop_login = lambda: True  # a Mac, Windows or a desktop session
        ds.user_name = lambda: "shop"
        self.add("shop", OWN, KEY, PROOF)  # an earlier /datastash:install in the home folder
        self.assertIsNone(ds.agent_for(self.home))
        why, out = self.session_start_then_main("s-laptop-2")
        self.assertIsNone(why)
        self.assertNotIn("can't become", out)

    def test_a_headless_login_whose_agent_is_not_its_own_name_is_also_left_alone(self):
        ds.user_name = lambda: "alice"  # no desktop, but the one agent is not named as the login
        self.add("api", OWN, KEY, PROOF)
        why, _out = self.session_start_then_main("s-laptop-3")
        self.assertIsNone(why)

    def test_on_an_agent_login_the_home_folder_is_the_agent(self):
        self.add("shop", OWN, KEY, PROOF)
        why, out = self.session_start_then_main("s-shop")
        self.assertIsNotNone(why)  # this session is the agent "shop" (the login's own), never the person's main
        self.assertIn('linked to the agent "shop"', out)


class Notices(Base504):
    """r2 (L1): lines promise self-setup only where it really happens."""

    def test_the_unlinked_notice_and_doctor_promise_setup_only_where_it_happens(self):
        ds.user_name = lambda: "dev"
        self.add("alpha", OWN, KEY, PROOF)
        self.add("beta", SPARE, KEY2, PROOF2)
        me = ds.this_session({"session_id": "s-l1"})
        home = ds._no_agent_notices(self.home, me)
        self.assertEqual(len(home), 1)
        self.assertNotIn("sets this folder's agent up", home[0])
        self.assertIn("nor sets up an agent in this folder by itself", home[0])
        self.assertNotIn("Link this folder", home[0])
        self.assertIn("never sets up an agent in by itself", ds.doctor_agent_line(self.home, None))
        mine = ds._no_agent_notices(self.folder, me)  # a folder of its own: the plugin really sets it up
        self.assertIn("sets this folder's agent up by itself on a signed-in computer", mine[0])
        self.assertIn("the plugin sets it up by itself", ds.doctor_agent_line(self.folder, None))

    def test_doctor_says_no_agent_here_for_a_folder_that_is_never_set_up(self):
        tmp = os.path.join(self.home, "scratch")
        os.makedirs(tmp)
        real = ds.temp_or_system
        ds.temp_or_system = lambda p: True
        try:
            line = ds.doctor_agent_line(tmp, None)
        finally:
            ds.temp_or_system = real
        self.assertIn("none here: datastash does not set up an agent in this folder by itself", line)
        self.assertNotIn("sets it up by itself", line)


class NoSecondAgent(Base504):
    def test_root_cause_sign_in_in_the_home_folder_made_shop_2(self):
        """The email sign-in's install name in the home folder: before, "shop-2" (shop was here, but unlinked)."""
        self.add("shop", OWN, KEY, PROOF)
        self.assertEqual(ds.auto_name(self.home, None), ("linked", "shop"))
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN, "name": "shop", "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.AGENT_KEY_PATH] = (409, {"error": "has_key"})
        self.assertEqual(ds.login_install("shop", self.home), ds.DONE_LINE)
        regs = [c[3] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual([(r["name"], r.get("agent_id"), r["agent_proof"]) for r in regs], [("shop", OWN, PROOF)])
        self.assertFalse(os.path.exists(ds.conf_path("shop-2")))  # no second agent
        self.assertEqual(ds.read_key("shop"), KEY)

    def test_an_install_of_this_computers_own_agent_registers_it_again_as_itself(self):
        self.add("web-app", OWN, KEY, PROOF, here=self.folder)
        os.replace(ds.key_path("web-app"), ds.key_path("web-app") + ".gone")  # the key file went (the restart path)
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_bound", "message": "web-app is on laptop. Or pick "
                                                      "another name."})
        line = ds.login_install("web-app", self.folder)
        self.assertEqual(line, ds.INSTALL_FAILED_LINE)  # plain, no name line
        regs = [c[3] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual(len(regs), 1)
        self.assertEqual((regs[0]["name"], regs[0]["agent_id"], regs[0]["agent_proof"]), ("web-app", OWN, PROOF))
        self.assertFalse(os.path.exists(ds.conf_path("web-app-2")))

    def test_no_shop_2_in_the_home_folder_when_the_key_file_is_missing(self):
        """r2 (L2): the home folder's install name is this computer's own agent again, with or without its key file."""
        self.add("shop", OWN, KEY, PROOF)
        os.replace(ds.key_path("shop"), ds.key_path("shop") + ".gone")
        self.assertIsNone(ds.agent_for(self.home))
        self.signed_in()
        self.assertEqual(ds.auto_name(self.home, None), ("name", "shop"))  # never "shop-2"
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN, "name": "shop", "notes_tabs": [{"workbook_id": WB}]})
        self.answers[ds.PICKUP_PATH] = (200, {"agent_id": OWN, "name": "shop", "key": NEWKEY, "answer_key": ANSWER})
        self.assertEqual(ds.login_install("shop", self.home), ds.DONE_LINE)
        regs = [c[3] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual([(r["name"], r.get("agent_id"), r["agent_proof"]) for r in regs], [("shop", OWN, PROOF)])
        self.assertFalse(os.path.exists(ds.conf_path("shop-2")))
        self.assertEqual(ds.read_key("shop"), NEWKEY)
        self.assertEqual(ds.agent_for(self.home)["slug"], "shop")

    def test_the_connectors_install_keeps_the_2_rule_in_the_home_folder(self):
        self.add("shop", OWN, None or KEY, PROOF)
        os.replace(ds.key_path("shop"), ds.key_path("shop") + ".gone")
        self.assertEqual(ds.auto_name(self.home, None), ("name", "shop-2"))  # no login of its own: as before

    def test_a_new_folder_still_gets_its_own_agent(self):
        self.signed_in()
        ds.login_setup_kick(self.start_inp())
        self.assertEqual(self.run_bg(), 0)
        self.assertEqual(ds.agent_for(self.folder)["name"], "web-app")
        self.assertNotIn("agent_id", [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH][0][3])


class Spares(Base504):
    def setUp(self):
        super().setUp()
        self.answers[ds.UNINSTALL_SELF_PATH] = (200, {"removed": True})
        # r2 (L3): datastash, asked on the spare's own key, shows nothing it wrote
        self.status_q = ds.STATUS_PATH + "?workbook_id=" + WB
        self.sent_q = ds.INBOX_SENT_PATH + "?workbook_id=" + WB + "&limit=1"
        self.events_q = ds.AGENT_EVENTS_PATH + "?workbook_id=" + WB + "&since_sequence=0"
        self.answers[self.status_q] = (200, {"statuses": [{"agent_id": OWN, "name": "shop"}]})
        self.answers[self.sent_q] = (200, {"workbook_id": WB, "sent": [], "more": False})
        self.answers[self.events_q] = (200, {"events": [{"kind": "status_set", "actor": "shop"}], "last_sequence": 1,
                                             "more": False})

    def trashed(self):
        out = []
        for root, _dirs, files in os.walk(ds.spare_trash_dir()):
            out += [os.path.join(os.path.basename(root), f) for f in files]
        return sorted(out)

    def test_a_spare_made_by_mistake_is_removed_on_its_own_key(self):
        self.shop_like()
        shop = ds.agent_for(self.home)
        self.assertEqual([b["slug"] for b in ds.spare_agents(shop)], ["shop-2"])
        self.assertEqual(ds.drop_spares(shop), ["shop-2"])
        un = [c for c in self.calls if c[1] == ds.UNINSTALL_SELF_PATH]
        self.assertEqual([(c[0], c[2]) for c in un], [("POST", KEY2)])  # the spare's own key, nothing else
        self.assertEqual({c[2] for c in self.calls if c[0] == "GET"}, {KEY2})  # the server check: on its own key too
        self.assertFalse(os.path.exists(ds.conf_path("shop-2")))
        self.assertIsNone(ds.read_key("shop-2"))
        self.assertEqual(ds.read_key("shop"), KEY)
        self.assertEqual(ds.agent_for(self.home)["slug"], "shop")

    def test_the_spares_files_are_moved_to_the_trash_never_deleted(self):
        """r2 (L3)."""
        self.shop_like()
        self.kc["agent-answer-shop-2"] = "answer-of-the-spare"
        self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), ["shop-2"])
        got = self.trashed()
        for f in ("datastash/agent-shop-2.key", "datastash/agent-shop-2.json", "datastash/agent-shop-2.proof",
                  "agent-answer-shop-2.keychain"):
            self.assertTrue(any(g.endswith(f) for g in got), f)
        d = [r for r, _d, fs in os.walk(ds.spare_trash_dir()) if "agent-shop-2.key" in fs][0]
        with open(os.path.join(d, "agent-shop-2.key")) as f:
            self.assertEqual(f.read().strip(), KEY2)
        self.assertEqual(oct(os.stat(ds.spare_trash_dir()).st_mode & 0o777), "0o700")
        self.assertNotIn("agent-answer-shop-2", self.kc)

    def test_a_spare_datastash_shows_as_used_stays(self):
        """r2 (L3): a status row, a sent message or an event of its own on the server: it was used, so it stays."""
        for key, answer in ((self.status_q, (200, {"statuses": [{"agent_id": SPARE, "name": "shop-2"}]})),
                            (self.sent_q, (200, {"sent": [{"message_id": 7}], "more": False})),
                            (self.events_q, (200, {"events": [{"kind": "presence_changed", "mine": True}],
                                                   "last_sequence": 3, "more": False})),
                            (self.events_q, (404, {})),  # can't tell: it stays
                            (self.events_q, (200, {"events": [], "last_sequence": 0, "more": True}))):  # no end
            with self.subTest(key=key, answer=answer[0]):
                self.shop_like()
                saved = self.answers[key]
                self.answers[key] = answer
                ds._drop(ds._spare_check_path("shop-2"))
                self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), [])
                self.assertEqual(ds.read_key("shop-2"), KEY2)
                self.assertNotIn(ds.UNINSTALL_SELF_PATH, self.paths())
                self.answers[key] = saved
        n = len(self.calls)
        self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), [])  # looked at again at most once a day
        self.assertEqual(self.calls[n:], [])

    def test_the_timing_window_is_closed_by_the_spares_own_lock(self):
        """r2 (L4): a listener of the spare holds its lock: it stays. A session that starts as the spare while the
        server is asked (its state appears): looked at again under the lock, so it stays."""
        self.shop_like()
        fd = ds._take_listener_lock("shop-2", "another-session")
        try:
            self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), [])
        finally:
            os.close(fd)
        self.assertEqual(ds.read_key("shop-2"), KEY2)
        real = ds.spare_unused_on_server
        held = []

        def meanwhile(b):
            held.append(ds._take_listener_lock("shop-2", "late") is None)  # nobody else gets its lock now
            ds.write_private(ds.state_path("shop-2"), json.dumps({}))  # a session started as shop-2 meanwhile
            return real(b)
        ds.spare_unused_on_server = meanwhile
        try:
            self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), [])
        finally:
            ds.spare_unused_on_server = real
        self.assertEqual(held, [True])
        self.assertEqual(ds.read_key("shop-2"), KEY2)
        self.assertNotIn(ds.UNINSTALL_SELF_PATH, self.paths())

    def test_a_used_linked_or_foreign_agent_is_never_a_spare(self):
        self.shop_like()
        shop = ds.agent_for(self.home)
        ds.write_private(ds.state_path("shop-2"), json.dumps({}))  # a session or listener ran as it
        self.assertEqual(ds.spare_agents(shop), [])
        os.replace(ds.state_path("shop-2"), ds.state_path("shop-2") + ".x")
        self.add("shop-2", SPARE, KEY2, PROOF2, here=self.folder)  # it has a folder of its own
        self.assertEqual(ds.spare_agents(shop), [])
        self.add("shop-3", "00000000-0000-0000-0000-0000000000bb", "ldgr_ag_" + "t" * 40, None)  # no proof: not made here
        self.assertEqual(ds.spare_agents(shop), [])
        self.add("shopper", "00000000-0000-0000-0000-0000000000cc", "ldgr_ag_" + "u" * 40, PROOF)  # not "<name>-N"
        self.assertEqual(ds.spare_agents(shop), [])

    def test_a_refused_removal_keeps_the_spare_and_tells_nobody(self):
        self.shop_like()
        self.answers[ds.UNINSTALL_SELF_PATH] = (500, {})
        self.assertEqual(ds.drop_spares(ds.agent_for(self.home)), [])
        self.assertEqual(ds.read_key("shop-2"), KEY2)
        self.assertEqual(ds._read_notices(), {})


class RefusedKey(Base504):
    def setUp(self):
        super().setUp()
        self.answers.update({
            ds.AGENT_REGISTER_PATH: (200, {"agent_id": OWN, "name": "helploom-live", "already_registered": True,
                                           "notes_tabs": [{"workbook_id": WB}]}),
            ds.PICKUP_PATH: (200, {"agent_id": OWN, "name": "helploom-live", "key": NEWKEY, "answer_key": ANSWER}),
        })
        self.agent = self.add("helploom-live", OWN, KEY, PROOF, here=self.folder)

    def test_a_refused_key_gets_a_new_key_by_itself_on_this_computers_login(self):
        self.signed_in()
        ds.set_flag(self.agent, "key_refused", 1)
        self.assertTrue(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        self.assertEqual(ds.read_key("helploom-live"), NEWKEY)
        reg = [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH][0]
        key = [c for c in self.calls if c[1] == ds.AGENT_KEY_PATH][0]
        self.assertEqual((reg[3]["agent_id"], reg[3]["agent_proof"]), (OWN, PROOF))  # itself, with its own proof
        self.assertEqual((key[3]["agent_id"], key[3]["only_if_no_key"], key[3]["agent_proof"]), (OWN, True, PROOF))
        self.assertIsNone(ds.load_state(self.agent).get("key_refused"))
        self.assertEqual(ds.agent_for(self.folder)["slug"], "helploom-live")  # the same agent and name (owner: keep it)
        self.assertEqual(ds.read_proof("helploom-live"), PROOF)

    def test_a_key_that_works_elsewhere_is_never_stopped(self):
        self.signed_in()
        self.answers[ds.AGENT_KEY_PATH] = (409, {"error": "has_key"})
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        self.assertEqual(ds.read_key("helploom-live"), KEY)
        self.assertNotIn(ds.PICKUP_PATH, self.paths())
        n = len(self.calls)
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))  # once per refused key
        self.assertEqual(self.calls[n:], [])

    def test_at_most_once_a_day(self):
        self.signed_in()
        self.assertTrue(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        n = len(self.calls)
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(NEWKEY)))  # refused again soon: no swap war
        self.assertEqual(self.calls[n:], [])

    def test_never_without_this_computers_login_or_for_an_agent_made_elsewhere(self):
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))  # not signed in
        self.signed_in()
        os.replace(ds.proof_path("helploom-live"), ds.proof_path("helploom-live") + ".x")  # its proof is not here
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        self.assertEqual(self.calls, [])

    def test_a_switched_off_or_waiting_agent_gets_nothing(self):
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (409, {"code": "agent_switched_off"})
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        self.assertNotIn(ds.AGENT_KEY_PATH, self.paths())
        os.replace(ds._rekey_mark_path("helploom-live"), ds._rekey_mark_path("helploom-live") + ".x")
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": OWN, "approval": "waiting_for_person"})
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        self.assertNotIn(ds.AGENT_KEY_PATH, self.paths())

    def test_the_session_start_tells_nobody_while_the_plugin_fixes_it(self):
        self.signed_in()
        ds.catch_up = lambda *a, **k: (_ for _ in ()).throw(ds.ApiError(401, {}))
        out = {}
        try:
            ds._check_counts(self.agent, KEY, "helploom-live", out)
        finally:
            ds.catch_up = self.saved_catch_up
        self.assertIn("tries to get this computer's own agent a new key by itself", out["ctx"])
        self.assertIn("`datastash doctor` says whether it worked, and why not", out["ctx"])  # r2 (M1): no claim
        self.assertNotIn("To fix it", out["ctx"])
        self.assertEqual(ds._read_notices(), {})

    def test_the_listener_gets_the_new_key_and_goes_on_with_no_notice(self):
        self.signed_in()
        for k in ("fetch_page", "_sleep", "hook_input", "start_hello", "start_beat", "start_dds_week", "start_waits_sender"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.start_hello = ds.start_beat = lambda *a, **k: None
        ds.start_dds_week = ds.start_waits_sender = lambda *a, **k: None
        ds._sleep = lambda sec, parent: (_ for _ in ()).throw(AssertionError("parked"))
        used = []

        class Done(BaseException):
            pass

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            used.append(key)
            if key == KEY:
                raise ds.ApiError(401, {})
            raise Done()
        ds.fetch_page = fetch
        ds.hook_input = lambda: {"session_id": "s504", "cwd": self.folder}
        with self.assertRaises(Done):
            ds._listen_start({"session_id": "s504", "cwd": self.folder}, lambda line: None, None)
        self.assertEqual(used, [KEY, NEWKEY])  # refused, a new key by itself, polls on with it
        self.assertEqual(ds._read_notices(), {})


class RekeyDoctor(RefusedKey):
    """r2 (M1): doctor says what happened to a refused key: fixed, or why the plugin can't fix it, with the one fix."""

    def lines(self):
        return [(k, t) for k, t in ds.rekey_doctor_lines() if "helploom-live" in t]

    def test_fixed(self):
        self.signed_in()
        ds.set_flag(self.agent, "key_refused", 1)
        self.assertEqual(self.lines()[0][0], "note")  # not tried yet: it will be, at the listener's next start
        self.assertTrue(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        (kind, text), = self.lines()
        self.assertEqual(kind, "ok")
        self.assertIn("the plugin got it a new key by itself, and it works", text)

    def test_cannot_fix_and_why(self):
        """Magpie's likely case: the key died with an older login, so register as itself is refused."""
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (404, {"code": "agent_not_found"})
        ds.set_flag(self.agent, "key_refused", 1)
        self.assertFalse(ds.own_rekey(self.agent, ds._key_digest(KEY)))
        (kind, text), = self.lines()
        self.assertEqual(kind, "note")  # XLI-516: the session start asks again (and may give the folder a fresh agent)
        self.assertIn("the plugin asks datastash for a new key by itself at the next session start", text)
        self.assertNotIn("says to Claude", text)  # XLI-516: never a sentence to recite
        self.assertEqual(ds.read_key("helploom-live"), KEY)

    def test_cannot_fix_without_this_computers_own_login(self):
        ds.set_flag(self.agent, "key_refused", 1)
        (kind, text), = self.lines()
        self.assertEqual(kind, "problem")
        self.assertIn("this computer is not signed in to datastash, so the plugin can't ask for a new one", text)
        self.assertIn("**dds sync you@email.com**", text)  # XLI-516: one typed command

    def test_doctor_prints_it_and_counts_it(self):
        import io
        from contextlib import redirect_stdout
        ds.set_flag(self.agent, "key_refused", 1)
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        try:
            with redirect_stdout(io.StringIO()) as out:
                ds.cmd_doctor([])
        finally:
            os.environ.pop("CLAUDE_PROJECT_DIR")
        self.assertIn('problem: key: "helploom-live": datastash refuses its key', out.getvalue())


RefusedKey.saved_catch_up = ds.catch_up

for _n in [n for n in vars(NewFolderKey) if n.startswith("test_")]:  # run only this card's tests here
    for _c in (Base504, HomeFolder, LaptopHome, Notices, NoSecondAgent, Spares, RefusedKey, RekeyDoctor):
        setattr(_c, _n, None)
for _n in [n for n in vars(RefusedKey) if n.startswith("test_")]:  # RekeyDoctor shares only RefusedKey's setUp
    setattr(RekeyDoctor, _n, None)
del NewFolderKey  # only this card's classes run here

if __name__ == "__main__":
    unittest.main()
