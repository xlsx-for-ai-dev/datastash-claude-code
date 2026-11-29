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
- the home folder is its own agent's by itself (the one named as the user, else the one agent with no folder, its key
  here); a new agent is still never made in the home folder by itself;
- a sign-in or install never makes a "-2" for this computer's own agent (it registers again as itself);
- a spare "<name>-2" the plugin made by mistake (no folder, never used, its key here) is removed by the listener on its
  own key;
- a refused key of this computer's own agent on a signed-in computer gets a new key by itself (register as itself, the
  first key only if it holds none: a key that works elsewhere is never stopped; once per refused key, once a day);
- no notice or doctor line asks the person to link a folder or remove an agent.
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
        for k in ("HOME", "user_name", "listener_running"):
            self.saved.setdefault(k, getattr(ds, k))
        root = os.path.dirname(self.folder)
        self.home = os.path.join(root, "home", "shop")  # a fake /home/shop: the login's HOME, where its sessions run
        os.makedirs(self.home)
        ds.HOME = self.home
        ds.user_name = lambda: "shop"
        ds.listener_running = lambda s: (False, {})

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

    def test_the_one_agent_with_no_folder_is_the_home_folders_when_no_name_matches(self):
        ds.user_name = lambda: "dev"
        self.add("worker", OWN, KEY, PROOF)
        self.assertEqual(ds.agent_for(self.home)["slug"], "worker")
        self.add("helper", SPARE, KEY2, PROOF2)
        self.assertIsNone(ds.agent_for(self.home))  # two and no name match: never a guess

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
        self.assertIn("never gets a new one by itself", ds.doctor_agent_line(self.home, None))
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

    def test_a_spare_made_by_mistake_is_removed_on_its_own_key(self):
        self.shop_like()
        shop = ds.agent_for(self.home)
        self.assertEqual([b["slug"] for b in ds.spare_agents(shop)], ["shop-2"])
        self.assertEqual(ds.drop_spares(shop), ["shop-2"])
        un = [c for c in self.calls if c[1] == ds.UNINSTALL_SELF_PATH]
        self.assertEqual([(c[0], c[2]) for c in un], [("POST", KEY2)])  # the spare's own key, nothing else
        self.assertFalse(os.path.exists(ds.conf_path("shop-2")))
        self.assertIsNone(ds.read_key("shop-2"))
        self.assertEqual(ds.read_key("shop"), KEY)
        self.assertEqual(ds.agent_for(self.home)["slug"], "shop")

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
        self.assertIn("gets this computer's own agent a new key by itself", out["ctx"])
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

        def fetch(agent, key, cursor, wait, timeout=None):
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


RefusedKey.saved_catch_up = ds.catch_up

for _n in [n for n in vars(NewFolderKey) if n.startswith("test_")]:  # run only this card's tests here
    for _c in (Base504, HomeFolder, NoSecondAgent, Spares, RefusedKey):
        setattr(_c, _n, None)
del NewFolderKey  # only this card's classes run here

if __name__ == "__main__":
    unittest.main()
