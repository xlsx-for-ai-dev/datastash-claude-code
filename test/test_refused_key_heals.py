#!/usr/bin/env python3
"""Offline tests for XLI-516 (plugin 1.0.87): a refused agent key on a signed-in computer heals itself.
Before (the 12-01 case, agent "helploom-live"): the computer was signed in by the emailed code, the agent was on and
not switched off on datastash, but its id or proof was not on this computer, so the plugin never asked datastash for
a new key and doctor told the person to say a sentence to Claude.
Now, on a computer signed in by the emailed code or a fleet key:
- ASK: the existing key route for this folder's agent on this computer's login (its id from the login's own agent
  list; only_if_no_key), collected by the existing pickup. Healed: no person step.
- When: the listener's refused call (mid-session, at once), the next prompt after a refused send or status, and every
  session start. Two asks per refusal per session at most: the second only after a failure that may pass (not
  reached, 5xx, no answer), a short wait later; then the next session start.
- ELSE REPLACE: when datastash says this sign-in can't have that agent (agent_not_found, agent_bound, has_key,
  not_allowed: never retried), the folder gets a fresh agent through the plugin's own setup (the -2 name, its made
  record), the old agent's local files go to the trash (never deleted), its kept status goes out as the new agent's,
  the listener starts again on it, and doctor and a one-time notice say so with one typed command.
- Never in a private, off or main folder, never for a private agent, never off this computer's login, at most one
  fresh agent per folder ever (until the person installs there), and the clean-up never unlinks it. No notice or doctor line asks the person to say a sentence.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_refused_key_heals.py"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import ANSWER, KEY, OWN, WB  # noqa: E402
from test_xli493 import NewFolderKey, ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

NEW = "00000000-0000-0000-0000-0000000000bb"
WB2 = "22222222-3333-4444-5555-666666666666"
LIST_ID = "12345678-1234-1234-1234-123456789abc"
NEWKEY, FRESHKEY = "ldgr_ag_" + "n" * 40, "ldgr_ag_" + "f" * 40
PROOF = "p" * 43
NAME = "helploom-live"
RECITE = "says to Claude"
PICKUP_OK = (200, {"pickup_code": "pickup-code-123456"})


class Done(BaseException):
    pass


class Heal(NewFolderKey):
    def setUp(self):
        super().setUp()
        for k in ("NOTICES_FILE", "is_private", "agent_private", "listener_running", "main_root", "is_off", "_sleep",
                  "fetch_page", "hook_input", "start_hello", "start_beat", "start_dds_week", "start_waits_sender"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.NOTICES_FILE = os.path.join(ds.STATE, "notices.json")
        ds.listener_running = lambda s: (False, {})
        self.slept = []
        ds._sleep = lambda sec, parent: self.slept.append(sec)
        self.visibility = "public"
        self.key_answers = []  # the key route's answers, in order (then the last one again)
        self.heal_pickup = True  # the first pickup: the healed key (True) or the fresh agent's first key (False)
        self.answers.update({
            ds.AGENTS_LIST_PATH: (200, {"list_id": LIST_ID, "agents": [{"agent_id": OWN, "name": NAME,
                                                                        "visibility": "public"}]}),
            ds.AGENT_REGISTER_PATH: (200, {"agent_id": NEW, "name": NAME + "-2", "registered": True,
                                           "notes_tabs": [{"workbook_id": WB2}]}),
        })
        real = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.AGENTS_LIST_PATH:
                self.answers[path][1]["agents"][0]["visibility"] = self.visibility
            if path == ds.AGENT_KEY_PATH and self.key_answers:
                self.answers[path] = self.key_answers.pop(0) if len(self.key_answers) > 1 else self.key_answers[0]
            if path == ds.PICKUP_PATH and not [c for c in self.calls if c[1] == ds.PICKUP_PATH]:
                self.answers[path] = (200, {"agent_id": OWN if self.heal_pickup else NEW, "name": NAME,
                                            "key": NEWKEY if self.heal_pickup else FRESHKEY, "answer_key": ANSWER})
            return real(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http
        # helploom-live as on 12-01: its key and config here, linked to its folder, but no agent id and no proof
        self.agent = ds.save_agent(NAME, None, KEY, WB, self.folder)
        ds.set_flag(self.agent, "key_refused", 1)

    def refused_key(self, *answers):
        self.key_answers = list(answers)

    def keep_status(self, sent=False):
        ds.write_private(ds._outbox_path(NAME), json.dumps({
            "seq": "aaaaaaaaaaaa", "here": self.folder, "consent": True, "written_at": 1,
            "body": {"workbook_id": WB, "project": "web-app", "doing": "fixing the build", "details": "", "asks": []}}))
        if sent:
            ds.write_private(ds._sent_path(NAME), json.dumps({"seq": "aaaaaaaaaaaa", "tried_at": 1}))

    def heal(self):
        return ds.key_heal(ds.agent_for(self.folder), self.folder)

    def doctor(self):
        return list(ds.rekey_doctor_lines())

    def key_calls(self):
        return [c for c in self.calls if c[1] == ds.AGENT_KEY_PATH]

    def registers(self):
        return [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]

    def sends(self, s):
        return [a for a, _cwd in self.spawned if "status-send" in a and s in a]


class Ask(Heal):
    def test_the_real_case_asks_the_key_route_with_the_id_from_the_login_list_and_heals(self):
        self.signed_in()
        self.keep_status()
        self.refused_key(PICKUP_OK)
        self.assertEqual(self.heal(), "fixed")
        self.assertEqual(ds.read_key(NAME), NEWKEY)
        (key,) = self.key_calls()
        self.assertEqual((key[3]["agent_id"], key[3]["only_if_no_key"], key[3]["name"]), (OWN, True, NAME))
        self.assertNotIn("agent_proof", key[3])  # no proof here: none sent
        self.assertTrue(key[3]["code_challenge"])
        self.assertIsNone(ds.load_state(ds.agent_for(self.folder)).get("key_refused"))
        self.assertEqual(ds.agent_for(self.folder)["slug"], NAME)  # the same agent
        self.assertEqual(self.registers(), [])  # nothing new registered
        self.assertEqual(len(self.sends(NAME)), 1)  # the status kept while refused goes out now
        (kind, text), = self.doctor()
        self.assertEqual(kind, "ok")
        self.assertIn("got it a new key by itself, and it works", text)

    def test_its_own_proof_goes_with_the_ask_when_it_is_here(self):
        self.signed_in()
        ds.write_private(ds.proof_path(NAME), PROOF + "\n")
        self.refused_key(PICKUP_OK)
        self.assertEqual(self.heal(), "fixed")
        self.assertEqual(self.key_calls()[0][3]["agent_proof"], PROOF)

    def test_the_key_never_reaches_the_log(self):
        self.signed_in()
        self.refused_key(PICKUP_OK)
        self.heal()
        with open(ds.log_path(NAME)) as f:
            self.assertNotIn("ldgr_ag_", f.read())


class Replace(Heal):
    def test_the_real_case_agent_not_found_gets_a_fresh_agent(self):
        """helploom-live: on, not switched off, device login, no id or proof here; datastash: agent_not_found."""
        self.signed_in()
        self.keep_status()
        self.heal_pickup = False
        self.refused_key((404, {"code": "agent_not_found", "message": "No agent with that agent_id was registered by "
                                                                      "this connection."}), PICKUP_OK)
        self.assertEqual(self.heal(), "replaced")
        new = ds.agent_for(self.folder)
        self.assertEqual((new["name"], new["agent_id"], new["workbook_id"]), (NAME + "-2", NEW, WB2))
        self.assertEqual(ds.read_key(NAME + "-2"), FRESHKEY)
        self.assertEqual(ds.read_json(ds.conf_path(NAME + "-2"), {}).get("replaces"), NAME)
        (reg,) = self.registers()
        self.assertEqual(reg[3]["name"], NAME + "-2")  # the clash suffix; never the old agent's id
        self.assertNotIn("agent_id", reg[3])
        self.assertEqual(ds.read_json(ds._made_path(self.folder), {}).get("agent_id"), NEW)  # XLI-515's made record
        # the old agent: its files moved to the trash, never deleted; nothing on datastash changed for it
        old_key = os.path.basename(ds.key_path(NAME))
        self.assertFalse(os.path.exists(ds.key_path(NAME)))
        trashed = [n for _d, _s, ns in os.walk(ds.spare_trash_dir()) for n in ns]
        self.assertIn(old_key, trashed)
        self.assertFalse([c for c in self.calls if c[1] in (ds.UNINSTALL_SELF_PATH, ds.AGENT_REMOVE_PATH)])
        # its kept status goes out as the new agent's
        out = ds.read_json(ds._outbox_path(NAME + "-2"), {})
        self.assertEqual((out["body"]["workbook_id"], out["body"]["doing"]), (WB2, "fixing the build"))
        self.assertEqual(len(self.sends(NAME + "-2")), 1)
        # told once, quietly: the one-time notice and doctor, one plain line, one typed command
        told = ds.take_notices([ds.notice_cause("replaced", NAME + "-2")])
        self.assertEqual(len(told), 1)
        self.assertIn(f'now works as datastash agent "{NAME}-2"', told[0])
        self.assertIn(f"**datastash remove {NAME}**", told[0])
        self.assertEqual(ds.take_notices([ds.notice_cause("replaced", NAME + "-2")]), [])
        lines = self.doctor()
        self.assertEqual([k for k, _t in lines], ["ok"])
        self.assertIn(f'now works as "{NAME}-2", because "{NAME}" can\'t be reached from this sign-in', lines[0][1])
        self.assertIn(f"type **datastash remove {NAME}**", lines[0][1])
        self.assertNotIn(RECITE, lines[0][1])

    def test_the_xli515_clean_up_never_unlinks_the_replacement(self):
        """Review M3: a parent folder's agent covers the folder; the replacement's made record says it replaces the old
        one, so the next session start's clean-up keeps it and "now works as NAME-2" stays true."""
        self.signed_in()
        self.heal_pickup = False
        self.refused_key((404, {"code": "agent_not_found"}), PICKUP_OK)
        self.assertEqual(self.heal(), "replaced")
        self.assertEqual(ds.read_json(ds._made_path(self.folder), {}).get("replaces"), NAME)
        self.saved.setdefault("_parent_without", ds._parent_without)
        parent = {"name": "shop", "slug": "shop", "projects": [os.path.dirname(self.folder)]}
        ds._parent_without = lambda a, here, agents=None: parent  # a parent folder's agent covers this folder
        self.assertIsNone(ds.unlink_made_stray(self.folder))
        self.assertEqual(ds.agent_for(self.folder)["slug"], NAME + "-2")
        self.assertTrue(os.path.exists(ds._made_path(self.folder)))
        # without the mark the same record would be unlinked: the mark is what keeps it
        rec = ds.read_json(ds._made_path(self.folder), {})
        rec.pop("replaces")
        ds.write_private(ds._made_path(self.folder), json.dumps(rec))
        self.assertEqual(ds.unlink_made_stray(self.folder), parent)

    def test_once_per_folder_a_refused_replacement_gets_no_third_agent(self):
        """Review M4: the replacement's own key is refused later with a clear no: no "-3"; one plain line."""
        self.signed_in()
        self.heal_pickup = False
        self.refused_key((404, {"code": "agent_not_found"}), PICKUP_OK)
        self.assertEqual(self.heal(), "replaced")
        n = len(self.registers())
        new = ds.agent_for(self.folder)
        ds.set_flag(new, "key_refused", 1)
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": "00000000-0000-0000-0000-0000000000cc",
                                                      "name": NAME + "-3", "registered": True,
                                                      "notes_tabs": [{"workbook_id": WB2}]})
        self.assertEqual(ds.key_heal(new, self.folder), "refused")  # not on the login's list: agent_not_found
        self.assertEqual(len(self.registers()), n)  # never a "-3"
        self.assertEqual(ds.agent_for(self.folder)["slug"], NAME + "-2")
        self.assertFalse(any(a["slug"] == NAME + "-3" for a in ds.all_agents()))
        told = ds.take_notices([ds.notice_cause("keyheal", NAME + "-2")])
        self.assertEqual(len(told), 1)
        self.assertIn("already got a fresh agent from the plugin once", told[0])
        self.assertNotIn("\n", told[0])
        self.assertNotIn(RECITE, told[0])
        # a new session asks again (two tries), but still never replaces
        self.assertTrue(ds.key_heal_kick(self.start_inp("s-next")))
        self.assertEqual(ds.key_heal(new, self.folder), "refused")
        self.assertEqual(len(self.registers()), n)

    def test_after_a_failed_replacement_the_line_never_says_a_fresh_agent_was_made(self):
        """Review LOW: no agent was made, so the next refusal says the try did not finish, never "already got one"."""
        self.signed_in()
        self.heal_pickup = False
        self.saved.setdefault("_login_install", ds._login_install)
        ds._login_install = lambda *a, **k: ds.INSTALL_FAILED_LINE
        self.refused_key((404, {"code": "agent_not_found"}))
        self.assertEqual(self.heal(), "refused")
        self.assertEqual(ds.read_json(ds._replace_mark_path(self.folder), {}).get("state"), "failed")
        ds.take_notices([ds.notice_cause("keyheal", NAME)])
        n = len(self.registers())
        self.assertEqual(self.heal(), "refused")  # the next refusal: no second try
        self.assertEqual(len(self.registers()), n)
        told = ds.take_notices([ds.notice_cause("keyheal", NAME)])
        self.assertEqual(len(told), 1)
        self.assertIn("tried once to give this folder a fresh agent, and it did not finish", told[0])
        self.assertNotIn("already got a fresh agent", told[0])
        self.assertNotIn("\n", told[0])

    def test_agent_bound_has_key_and_not_allowed_replace_too_never_retried(self):
        for code in ("agent_bound", "has_key", "not_allowed"):
            with self.subTest(code=code):
                self.tearDown()
                self.setUp()
                self.signed_in()
                self.heal_pickup = False
                self.refused_key((409 if code == "has_key" else 403, {"code": code}), PICKUP_OK)
                self.assertEqual(self.heal(), "replaced")
                self.assertEqual(ds.agent_for(self.folder)["slug"], NAME + "-2")
                self.assertEqual(len(self.key_calls()), 2)  # the ask, then the fresh agent's first key: no retry

    def test_an_agent_missing_from_the_login_list_is_agent_not_found(self):
        self.signed_in()
        self.heal_pickup = False
        self.answers[ds.AGENTS_LIST_PATH][1]["agents"][0]["name"] = "someone-else"
        self.refused_key(PICKUP_OK)
        self.assertEqual(self.heal(), "replaced")
        self.assertEqual(len(self.key_calls()), 1)  # only the fresh agent's first key

    def test_already_sent_status_is_not_sent_again(self):
        self.signed_in()
        self.keep_status(sent=True)
        self.heal_pickup = False
        self.refused_key((404, {"code": "agent_not_found"}), PICKUP_OK)
        self.assertEqual(self.heal(), "replaced")
        self.assertFalse(os.path.exists(ds._outbox_path(NAME + "-2")))

    def test_never_loops_one_fresh_agent_try_per_folder_per_refused_key(self):
        self.signed_in()
        self.answers[ds.AGENT_REGISTER_PATH] = (500, {})
        self.refused_key((404, {"code": "agent_not_found"}))
        self.assertEqual(self.heal(), "refused")
        n = len(self.registers())
        self.assertGreaterEqual(n, 1)
        self.assertEqual(self.heal(), "refused")  # the next session start: asked again, never a second fresh agent
        self.assertEqual(len(self.registers()), n)
        self.assertEqual(ds.agent_for(self.folder)["slug"], NAME)  # the old one stays as it was
        self.assertEqual(ds.read_key(NAME), KEY)
        text = " ".join(t for _k, t in self.doctor())
        self.assertIn("problem", [k for k, _t in self.doctor()])
        self.assertIn(f"type **datastash remove {NAME}**", text)
        self.assertNotIn(RECITE, text)


class NoReplace(Heal):
    def test_the_server_refusing_shows_its_reason_in_one_plain_line(self):
        self.signed_in()
        self.refused_key((403, {"code": "agent_waiting_for_person"}))
        self.assertEqual(self.heal(), "refused")
        self.assertEqual(self.registers(), [])
        (kind, text), = self.doctor()
        self.assertEqual(kind, "problem")
        self.assertIn("won't give this sign-in a new one: it waits for the person's OK on the datastash site", text)
        self.assertNotIn("\n", text)
        self.assertNotIn(RECITE, text)
        told = ds.take_notices([ds.notice_cause("keyheal", NAME)])  # could not heal: the person's one plain line
        self.assertEqual(len(told), 1)
        self.assertIn("could not get it a new one by itself (it waits for the person's OK", told[0])

    def test_a_switched_off_agent_plain_line_and_no_retry_storm(self):
        self.signed_in()
        self.refused_key((403, {"code": "agent_switched_off"}))
        inp = self.start_inp("s-one")
        self.assertTrue(ds.key_heal_kick(inp))
        argv = [a for a, _c in self.spawned if "key-heal" in a][-1]
        self.assertEqual(ds.cmd_key_heal(argv[argv.index("key-heal") + 1:]), 1)
        for _ in range(5):
            self.assertFalse(ds.key_heal_kick(inp))  # a clear no: never again in this session
        self.assertEqual(len(self.key_calls()), 1)
        self.assertEqual(self.registers(), [])
        (kind, text), = self.doctor()
        self.assertIn("the agent is switched off", text)
        self.assertNotIn(RECITE, text)
        self.assertTrue(ds.key_heal_kick(self.start_inp("s-two")))  # the next session start asks again

    def test_a_private_agent_is_never_asked_for_nor_replaced(self):
        self.signed_in()
        self.visibility = "private"  # private on datastash (the login's list says so): no key ask, no replace
        self.refused_key(PICKUP_OK)
        self.assertEqual(self.heal(), "refused")
        self.assertEqual(self.key_calls(), [])
        self.assertEqual(self.registers(), [])
        self.assertEqual(ds.read_key(NAME), KEY)
        (kind, text), = self.doctor()
        self.assertIn("it is a private agent, and the plugin never asks for a private agent's key by itself", text)
        self.assertEqual(len(ds.take_notices([ds.notice_cause("keyheal", NAME)])), 1)  # one plain line
        self.visibility = "public"
        ds.agent_private = lambda a: True  # private as recorded on this computer: nothing is even listed
        self.calls.clear()
        self.assertEqual(self.heal(), "private")
        self.assertFalse(ds.key_heal_kick(self.start_inp("s-private")))
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s-private", None))
        self.assertEqual((self.calls, self.spawned), ([], []))
        # the plain one-line notice only: no promise that the plugin asks
        t = ds.notice_text("dead", agent=self.agent)
        self.assertIn(ds.KEY_FIX_PRIVATE, t)
        self.assertNotIn("nothing to do on this signed-in computer", t)
        self.assertEqual(ds.take_notices([ds.notice_cause("keyheal", NAME)]), [])
        (kind, text), = self.doctor()
        self.assertEqual(kind, "problem")
        self.assertIn(ds.KEY_FIX_PRIVATE, text)

    def test_the_listener_of_a_private_agent_never_asks_and_tells_the_plain_line(self):
        self.signed_in()
        ds.agent_private = lambda a: True
        self.refused_key(PICKUP_OK)

        class Parked(BaseException):
            pass

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            raise ds.ApiError(401, {})
        ds._sleep = lambda sec, parent: (_ for _ in ()).throw(Parked())
        ds.start_hello = ds.start_beat = lambda *a, **k: None
        ds.start_dds_week = ds.start_waits_sender = lambda *a, **k: None
        ds.fetch_page = fetch
        ds.hook_input = lambda: {"session_id": "s516", "cwd": self.folder}
        out = io.StringIO()
        with redirect_stderr(out):
            try:
                rc = ds._listen_start({"session_id": "s516", "cwd": self.folder}, None, None)
            except Parked:
                rc = None
        self.assertEqual((self.key_calls(), self.registers()), ([], []))
        self.assertEqual(ds.read_key(NAME), KEY)
        if rc == 2:
            self.assertIn(ds.KEY_FIX_PRIVATE, out.getvalue())

    def test_never_in_a_private_off_or_main_folder(self):
        self.signed_in()
        self.refused_key((404, {"code": "agent_not_found"}))
        ds.is_private = lambda f: True  # a private folder: no ask, no replace
        self.assertEqual(self.heal(), "private")
        self.assertFalse(ds.key_heal_kick(self.start_inp("s-priv")))
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s-priv", None))
        self.assertEqual((self.key_calls(), self.spawned), ([], []))
        ds.is_private = self.saved["is_private"]
        self.assertEqual(self.registers(), [])
        ds.main_root = lambda p: p
        self.assertFalse(ds.key_heal_kick(self.start_inp("s-main")))  # the main folder: never asked
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s-main", None))
        ds.main_root = self.saved["main_root"]
        ds.is_off = lambda f: True
        self.assertFalse(ds.key_heal_kick(self.start_inp("s-off")))
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s-off", None))

    def test_not_signed_in_nothing_is_asked_and_the_sync_line(self):
        self.assertFalse(ds.key_heal_kick(self.start_inp()))
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s1", None))
        self.assertEqual((self.spawned, self.calls), ([], []))
        (kind, text), = self.doctor()
        self.assertEqual(kind, "problem")
        self.assertIn("**datastash sync you@email.com**", text)
        self.assertNotIn(RECITE, text)

    def test_not_reached_or_5xx_replaces_nothing(self):
        for answer in ((503, {}), (429, {"code": "rate_limit_exceeded"}), (401, {"error": "unauthorized"})):
            with self.subTest(answer=answer):
                self.tearDown()
                self.setUp()
                self.signed_in()
                self.refused_key(answer)
                self.assertEqual(self.heal(), "later")
                self.assertEqual(self.registers(), [])
                (kind, _text), = self.doctor()
                self.assertEqual(kind, "note")


class TwoTries(Heal):
    def test_the_first_ask_fails_and_the_second_heals(self):
        self.signed_in()
        self.refused_key((503, {}), PICKUP_OK)
        self.assertEqual(ds._listen_heal(self.agent, self.folder, "s1", None), "fixed")
        self.assertEqual(len(self.key_calls()), 2)
        self.assertEqual(self.slept, [ds.HEAL_RETRY_WAIT])  # a short wait between them
        self.assertEqual(ds.read_key(NAME), NEWKEY)
        self.assertEqual(ds.take_notices([ds.notice_cause("keyheal", NAME)]), [])  # healed: nobody told

    def test_both_fail_backs_off_and_tells_one_plain_line(self):
        self.signed_in()
        self.refused_key((503, {}))
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s1", None))
        self.assertEqual(len(self.key_calls()), 2)  # never a third in this session
        self.assertIsNone(ds._listen_heal(self.agent, self.folder, "s1", None))
        self.assertFalse(ds.key_heal_kick(self.start_inp("s1")))
        self.assertEqual(len(self.key_calls()), 2)
        told = ds.take_notices([ds.notice_cause("keyheal", NAME)])
        self.assertEqual(len(told), 1)
        self.assertIn("asks again at the next session start", told[0])
        self.assertNotIn(RECITE, told[0])
        self.assertEqual(self.registers(), [])
        self.assertTrue(ds.key_heal_kick(self.start_inp("s2")))  # the next session start asks again

    def test_a_hook_takes_the_second_ask_only_after_the_wait(self):
        self.signed_in()
        self.refused_key((503, {}), PICKUP_OK)
        inp = self.start_inp("s1")
        self.assertTrue(ds.key_heal_kick(inp))
        self.assertEqual(self.heal(), "later")
        self.assertFalse(ds.key_heal_kick(inp))  # too soon
        m = ds.read_json(ds._heal_mark_path(NAME), {})
        ds.write_private(ds._heal_mark_path(NAME), json.dumps(dict(m, next_at=0)))
        self.assertTrue(ds.key_heal_kick(inp))  # the next hook after the wait: the second ask
        self.assertEqual(self.heal(), "fixed")


class MidSession(Heal):
    def listen(self, fetch):
        ds.start_hello = ds.start_beat = lambda *a, **k: None
        ds.start_dds_week = ds.start_waits_sender = lambda *a, **k: None
        ds.fetch_page = fetch
        ds.hook_input = lambda: {"session_id": "s516", "cwd": self.folder}
        return ds._listen_start({"session_id": "s516", "cwd": self.folder}, lambda line: None, None)

    def test_the_listeners_refused_call_heals_at_once_and_goes_on(self):
        self.signed_in()
        self.keep_status()
        self.refused_key(PICKUP_OK)
        used = []

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            used.append(key)
            if key == KEY:
                raise ds.ApiError(401, {})
            raise Done()
        with self.assertRaises(Done):
            self.listen(fetch)
        self.assertEqual(used, [KEY, NEWKEY])  # refused, healed by itself, polls on with the new key
        self.assertEqual(len(self.sends(NAME)), 1)
        self.assertEqual(ds._read_notices(), {})  # healed: nobody told

    def test_the_listener_starts_again_on_a_fresh_agent(self):
        self.signed_in()
        self.heal_pickup = False
        self.refused_key((404, {"code": "agent_not_found"}), PICKUP_OK)

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            if key == KEY:
                raise ds.ApiError(401, {})
            raise Done()
        self.assertEqual(self.listen(fetch), ds.LISTEN_RESTART)
        self.assertEqual(ds.listen_target(self.folder)["slug"], NAME + "-2")
        with self.assertRaises(Done):
            self.listen(fetch)  # the same session's listener, on the fresh agent's key

    def test_no_loop_the_listener_parks_after_two_asks(self):
        self.signed_in()
        self.refused_key((503, {}))
        polls = []

        class Parked(BaseException):
            pass

        def fetch(agent, key, cursor, wait, timeout=None, beat=None):
            polls.append(key)
            raise ds.ApiError(401, {})
        ds._sleep = lambda sec, parent: (self.slept.append(sec), None)[1] if sec == ds.HEAL_RETRY_WAIT else \
            (_ for _ in ()).throw(Parked())
        out = io.StringIO()
        with redirect_stderr(out):
            try:
                self.listen(fetch)
            except Parked:
                pass
        self.assertEqual(len(self.key_calls()), 2)
        try:
            self.listen(fetch)
        except Parked:
            pass
        self.assertEqual(len(self.key_calls()), 2)  # the restart parks: no third ask this session

    def test_a_refused_status_send_marks_the_key_and_the_next_prompt_asks(self):
        self.signed_in()
        ds.set_flag(self.agent, "key_refused", None)
        self.keep_status()
        self.answers[ds.STATUS_PATH] = (401, {})
        for k in ("consent_for", "door_missing", "shares_from"):
            self.saved.setdefault(k, getattr(ds, k))
        ds.consent_for, ds.door_missing, ds.shares_from = (lambda f: True), (lambda: False), (lambda a: True)
        ds.STATUS_SEND_RETRIES, retries = (), ds.STATUS_SEND_RETRIES
        try:
            ds.cmd_status_send([NAME, "aaaaaaaaaaaa"])
        finally:
            ds.STATUS_SEND_RETRIES = retries
        self.assertIsNotNone(ds.load_state(self.agent).get("key_refused"))
        self.assertTrue(ds.key_heal_kick(self.start_inp("s1")))  # what the prompt hook runs first


class NoSentence(Heal):
    def test_no_notice_asks_the_person_to_say_a_sentence(self):
        a = {"name": NAME, "slug": NAME}
        for kind in ("dead", "missing", "haskey", "keyfailed"):
            self.assertNotIn(RECITE, ds.notice_text(kind, agent=a), kind)
        self.assertIn("**datastash sync you@email.com**", ds.notice_text("dead", agent=a))  # not signed in
        self.signed_in()
        self.assertIn("nothing to do on this signed-in computer", ds.notice_text("dead", agent=a))
        self.assertIn("**/datastash:install**", ds.notice_text("missing", agent=a))

    def test_doctor_prints_the_heal_line(self):
        self.signed_in()
        self.refused_key((403, {"code": "agent_switched_off"}))
        self.heal()
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        try:
            with redirect_stdout(io.StringIO()) as out:
                ds.cmd_doctor([])
        finally:
            os.environ.pop("CLAUDE_PROJECT_DIR")
        self.assertIn(f'problem: key: "{NAME}": datastash refuses its key and won\'t give this sign-in a new one: the '
                      "agent is switched off", out.getvalue())
        self.assertNotIn(RECITE, out.getvalue())

    def test_by_hand_never_and_a_heal_run_is_no_setup_run(self):
        self.signed_in()
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(ds.cmd_key_heal(["--run", "0" * 32]), 2)
        self.assertIn("runs only from the plugin's own session start", err.getvalue())
        ds.key_heal_kick(self.start_inp())
        argv = [a for a, _c in self.spawned if "key-heal" in a][-1]
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ds.cmd_fleet_setup(argv[argv.index("key-heal") + 1:]), 2)
        self.assertEqual(self.calls, [])


for _n in [n for n in vars(NewFolderKey) if n.startswith("test_")]:  # run only this card's tests here
    for _c in (Heal, Ask, Replace, NoReplace, TwoTries, MidSession, NoSentence):
        setattr(_c, _n, None)
del NewFolderKey

if __name__ == "__main__":
    unittest.main()
