#!/usr/bin/env python3
"""Offline tests for XLI-577 (plugin 1.0.99), install 3: plugin signs typed actions part 2.
On the computer's one sign-in (server XLI-575: on the login door a live folder agent of this sign-in signs a note with the
computer login's answer key), what the person types in a folder's session is signed for that folder's agent:
- the typed /datastash:install: the install note, signed by this folder's agent with the login's answer key, on the login;
- the typed "make NAME private|public": the same note proof, kind private or public;
- uninstall (/datastash:uninstall and yes, dds remove NAME) stays signed by the login itself (PM ruling 2);
- "do N" answers stay signed by the login on the bare login; "do K" sets the feed up as this folder's agent;
- no folder agent yet: the first call makes it, then the proof names it; a keyed agent here: unchanged; not signed in:
  the email line; an answer not typed by the person, or to an ask this session did not show, sends nothing.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_typed_sign_part2.py"""
import hashlib
import hmac
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_onboarding as tob  # noqa: E402
import test_typed_sign_part1 as p1  # noqa: E402  (its own test classes are not run again here)
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, ds  # noqa: E402

FA, OTHER, WB = p1.FA, p1.OTHER, p1.WB
LIST_ID = "5e5e5e5e-1111-4222-8333-944445555eee"
INST = "abababab-1111-4222-8333-944445555aaa"
HOOK_ID = "cdcdcdcd-1111-4222-8333-944445555ccc"


def note_mac(key, signer, kind, targets, proof):
    lines = [ds.NOTE_PROOF_LABEL, signer, LIST_ID, kind, ",".join(sorted(targets)), proof["prompt_id"],
             proof["typed_sha256"], str(proof["typed_at"]), str(proof["iat"])]
    return hmac.new(key.encode(), "\n".join(lines).encode(), hashlib.sha256).hexdigest()


class Base(p1.FolderBase):
    EMAIL = True

    def setUp(self):
        super().setUp()
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": LIST_ID, "agents": [
            {"agent_id": FA, "name": "web-app", "visibility": "public"},
            {"agent_id": OTHER, "name": "api", "visibility": "public"}]})

    def notes(self):
        return [c for c in self.calls if c[1] == ds.AGENTS_NOTE_PATH]

    def check_note(self, kind, targets, typed, signer=FA):
        sent = self.notes()
        self.assertEqual(len(sent), 1)
        method, _p, key, body = sent[0]
        self.assertEqual((method, key), ("POST", ACCESS))  # the bare login door, never a folder agent's call
        self.assertEqual((body["kind"], body["list_id"], body["targets"]), (kind, LIST_ID, targets))
        proof = body["typed_proof"]
        self.assertEqual(sorted(proof), ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"])
        self.assertEqual(proof["agent_id"], signer)
        self.assertEqual(proof["typed_sha256"], hashlib.sha256(typed.encode()).hexdigest())
        self.assertEqual(proof["mac"], note_mac(LOGIN_ANSWER, signer, kind, targets, proof))
        lists = [c for c in self.calls if c[1] == ds.AGENTS_LIST_PATH]
        self.assertTrue(lists)
        self.assertTrue(all(c[2] == ACCESS for c in lists))

    def outcomes(self):
        return json.dumps(ds.read_json(ds._outcome_path("s1"), {}))

    def install_typed(self, **change):
        start = len(self.spawned)
        self.slash("/datastash:install", **change)
        self.run_checks(start)


class InstallNote(Base):
    """install 3: plugin signs typed actions part 2 - the install note."""

    def test_typed_install_sends_the_install_note_signed_for_the_folder_agent(self):
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"run_id": LIST_ID, "kind": "install", "targets": [FA]})
        self.install_typed()
        self.check_note("install", [FA], "/datastash:install")
        self.the_list_call_had_this_folder()
        self.assertIn(ds._plain_typed(ds.DONE_LINE), self.outcomes())
        self.assertNotIn(LOGIN_ANSWER, self.outcomes())

    def test_no_folder_agent_yet_the_first_call_makes_it_then_the_note_names_it(self):
        self.agents = [{"agent_id": OTHER, "name": "web-app"},
                       {"agent_id": FA, "name": f"web-app{ds.LABEL_JOIN}{ds._device_name()}"}]
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"run_id": LIST_ID, "kind": "install", "targets": [FA]})
        self.install_typed()
        self.check_note("install", [FA], "/datastash:install")
        self.the_list_call_had_this_folder()

    def test_a_refused_install_note_is_said_and_never_done(self):
        self.answers[ds.AGENTS_NOTE_PATH] = (403, {"code": "not_typed", "message": "Nothing changed."})
        self.install_typed()
        self.assertEqual(len(self.notes()), 1)
        self.assertNotIn(json.dumps(ds._plain_typed(ds.DONE_LINE))[1:-1] + '"', self.outcomes())

    def test_the_model_alone_sends_no_install_note(self):
        self.install_typed(origin=None)
        self.assertEqual(self.notes(), [])


class Visibility(Base):
    """The typed make NAME private / public on the computer's sign-in: signed for this folder's agent."""

    def test_make_private_is_signed_for_the_folder_agent_with_the_login_key(self):
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"kind": "private", "changed": ["web-app"],
                                                   "line": '"web-app" is private now: it shares nothing with your other agents.'})
        self.typed_phrase("make web-app private")
        self.check_note("private", [FA], "make web-app private")
        self.assertIn("is private now", self.outcomes())

    def test_make_public_is_signed_for_the_folder_agent(self):
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"kind": "public", "changed": ["api"], "line": '"api" is public now.'})
        self.typed_phrase("make api public")
        self.check_note("public", [OTHER], "make api public")

    def test_a_name_not_on_the_list_sends_nothing(self):
        self.typed_phrase("make nobody-here private")
        self.assertEqual(self.notes(), [])

    def test_the_model_alone_sends_no_visibility_note(self):
        self.prompt("make web-app private", source="sdk")
        self.run_checks()
        self.assertEqual(self.notes(), [])


class Uninstall(Base):
    """Uninstall stays signed by the computer's login itself (agent_id = the sign-in), on the bare login."""

    def test_the_uninstall_yes_is_login_signed_on_the_bare_login(self):
        self.answers[ds.UNINSTALL_ALL_PATH] = (200, {"deleted": True})
        run = {"run_id": LIST_ID, "secret": "s" * 43, "started": int(time.time()), "steps": [], "counts": {}}
        typed_ms = int(time.time() * 1000)
        self.assertEqual(ds._un_server(run, {"pid": "prompt-yes-1", "prompt": "yes"}, typed_ms), "ok")
        sent = [c for c in self.calls if c[1] == ds.UNINSTALL_ALL_PATH]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], ACCESS)
        proof = sent[0][3]["typed_proof"]
        self.assertEqual(proof["agent_id"], GRANT)
        self.assertEqual(proof["mac"], tob.server_mac(LOGIN_ANSWER, f"grant:{GRANT}", GRANT, f"uninstall_all:{LIST_ID}",
                                                      proof["prompt_id"], "yes", proof["typed_at"], proof["iat"]))
        self.assertEqual(self.mcp_calls("ledger_agent_list"), [])  # no folder agent signs it

    def test_dds_remove_name_is_login_signed_on_the_bare_login(self):
        self.answers[ds.AGENT_REMOVE_PATH] = (200, {"removed": True, "agent_id": OTHER, "name": "api"})
        self.typed_phrase("dds remove api")
        sent = [c for c in self.calls if c[1] == ds.AGENT_REMOVE_PATH]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], ACCESS)
        self.assertEqual(sent[0][3]["typed_proof"]["agent_id"], GRANT)
        self.assertEqual(self.notes(), [])


class DoN(Base):
    """do N: signed by the login (grant, workbook, ask, answer) and sent on the bare login, as today."""

    def show(self, sid="s1"):
        ds.save_view(sid, WB, {"2": {"ask": True, "plain": True, "instance": INST, "agent": "api", "text": "Ship it?"}})

    def test_typed_do_n_in_the_folder_agents_session_is_signed_by_the_login(self):
        self.answers[ds.PERSON_ANSWER_PATH] = (200, {"ok": True})
        self.show()
        self.typed_phrase("do 2")
        sent = [c for c in self.calls if c[1] == ds.PERSON_ANSWER_PATH]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], ACCESS)  # the bare login, never the folder agent's call
        body = sent[0][3]
        self.assertEqual((body["workbook_id"], body["instance"], body["answer"]), (WB, INST, "yes"))
        p = body["typed_proof"]
        want = ds.typed_proof(LOGIN_ANSWER, GRANT, WB, INST, "yes", p["prompt_id"], "do 2", p["typed_at"], p["iat"])
        self.assertEqual(p["mac"], want["mac"])

    def test_do_n_not_typed_by_the_person_sends_nothing(self):
        self.answers[ds.PERSON_ANSWER_PATH] = (200, {"ok": True})
        self.show()
        self.prompt("do 2", source="sdk")
        self.run_checks()
        self.assertEqual([c for c in self.calls if c[1] == ds.PERSON_ANSWER_PATH], [])

    def test_do_n_on_an_ask_another_session_showed_sends_nothing(self):
        self.answers[ds.PERSON_ANSWER_PATH] = (200, {"ok": True})
        self.show(sid="s2")
        self.typed_phrase("do 2")
        self.assertEqual([c for c in self.calls if c[1] == ds.PERSON_ANSWER_PATH], [])


class DoK(Base):
    """do K: the feed is set up as this folder's agent (the computer's sign-in with this folder), in its workbook."""

    def setUp(self):
        super().setUp()
        saved = (ds.LOOKUPS_PATH, ds.LOOKUP_OFFERS_PATH)
        self.addCleanup(lambda: (setattr(ds, "LOOKUPS_PATH", saved[0]), setattr(ds, "LOOKUP_OFFERS_PATH", saved[1])))
        ds.LOOKUPS_PATH, ds.LOOKUP_OFFERS_PATH = (os.path.join(ds.CONF, os.path.basename(p)) for p in saved)

    def offer(self):
        for _ in range(ds.LOOKUP_OFFER_AFTER + 2):
            ds.lookup_hook({"session_id": "s1", "hook_event_name": "PostToolUse", "tool_name": "Bash",
                            "tool_input": {"command": "gh pr view 1"}, "cwd": self.folder})
        numbers = {}
        self.assertIsNotNone(ds.lookup_offer_line(numbers))
        ds.save_view("s1", WB, numbers)
        return max(int(k) for k in numbers)

    def test_typed_do_k_sets_the_feed_up_as_the_folder_agent(self):
        self.mcp["ledger_feeds_setup"] = {"feeds": [{"service": "github", "ok": True, "hook_id": HOOK_ID, "tab": "PRs"}]}
        k = self.offer()
        self.typed_phrase(f"do {k}")
        setup = self.mcp_calls("ledger_feeds_setup")
        self.assertEqual(len(setup), 1)
        self.assertIsInstance(setup[0][2], ds.ComputerCall)
        self.assertEqual(setup[0][2].headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        args = setup[0][3]["params"]["arguments"]
        self.assertEqual((args["workbook_id"], args["services"]), (WB, ["github"]))
        self.assertEqual(ds.read_offers()["github"]["state"], "set_up")

    def test_do_k_not_typed_by_the_person_sends_nothing(self):
        k = self.offer()
        self.prompt(f"do {k}", source="sdk")
        self.run_checks()
        self.assertEqual(self.mcp_calls("ledger_feeds_setup"), [])


class KeyedAndSignedOut(tob.OnboardBase):
    """A keyed agent here: its own install (the connector's note, signed by its own answer key) is unchanged; not
    signed in: the email line."""

    def test_a_keyed_agents_install_is_unchanged(self):
        text = self.install()
        self.assertTrue(text.startswith("Done."), text)
        self.assertFalse([c for c in self.calls if c[1] == ds.AGENTS_NOTE_PATH])  # the connector sends it, not REST

    def test_not_signed_in_install_says_the_email_line(self):
        self.CONNECTOR_SIGNED_IN = False
        saved = ds.computer_signed_in
        self.addCleanup(setattr, ds, "computer_signed_in", saved)
        ds.computer_signed_in = lambda deep=False: False
        v, _pid = self.slash("/datastash:install")
        self.assertIn("on every machine you are using", json.dumps(v))


if __name__ == "__main__":
    unittest.main()
