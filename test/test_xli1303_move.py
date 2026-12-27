#!/usr/bin/env python3
"""Offline tests for XLI-1303b: the plugin side of `datastash move NAME`, typed by the person in the agent's NEW session.
The server side (XLI-1303a) is a stub here: POST /api/v1/device/agent/move on this computer's sign-in alone (no folder
headers), body {name, folder, code_challenge, agent_proof, host?, os_user?, typed_proof}. The typed proof is signed by the
login itself for action agent_move:<name lower>:<sha256 of the folder path>. The answer is {agent_id, name,
kind: "folder"|"key", bound, move_id, pickup_code?}; a refusal is a 4xx with {error: CODE}.
There is no CLI verb and no MCP surface: only the person's typed prompt moves an agent.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1303_move.py"""
import hashlib
import io
import json
import os
import stat
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_email_signin import ACCESS  # noqa: E402
from test_install import KEY  # noqa: E402
import test_xli511 as t511  # noqa: E402  (the module, so its test classes are not collected here)

ds, mac_ok = t511.ds, t511.mac_ok

AID = "aaaaaaaa-1111-4222-8333-444444444444"
PICKUP = "pickup-move-123456"
SAID = {"agent_id": AID, "name": "Scout", "kind": "folder", "bound": False, "move_id": "mmmmmmmm-1111-4222-8333-444444444444"}


def own_tests(cls):
    """Only this file's own tests run in a class: the sign-in fixture's inherited tests are other files' (switched off here)."""
    for name in dir(cls):
        if name.startswith("test") and name not in vars(cls) and callable(getattr(cls, name)):
            setattr(cls, name, None)
    return cls


@own_tests
class Move(t511.Base511):
    def setUp(self):
        super().setUp()
        self.signed_in_by_code()
        self.stop()
        self.calls.clear()
        self.spawned.clear()
        self.pickup_forms = []
        self.pickup_answer = (200, "text/plain", KEY + "\n")
        self.answers[ds.AGENT_MOVE_PATH] = (200, dict(SAID))
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.PICKUP_PATH and form is not None:
                self.pickup_forms.append(dict(form))
                if isinstance(self.pickup_answer, Exception):
                    raise self.pickup_answer
                return self.pickup_answer
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http
        for p in (ds.key_path("scout"), ds.conf_path("scout"), ds.proof_path("scout"), ds.proof_path(self.cslug())):
            if os.path.lexists(p):
                os.unlink(p)

    def cslug(self):
        return ds.computer_agent(ds.folder_key(self.folder))["slug"]

    def fk_hash(self):
        return hashlib.sha256(ds.folder_key(self.folder).encode()).hexdigest()

    def move_calls(self):
        return self.sent(ds.AGENT_MOVE_PATH)

    def type_move(self, text="datastash move Scout"):
        return self.answer(text)

    def verifiers(self):
        return [a for a in self.spawned if "status-verify" in a[0]]

    def no_secret_in(self, *texts):
        sent = self.move_calls()
        body = sent[0][3] if sent else {}
        for t in texts:
            self.assertNotIn(KEY, t)
            self.assertNotIn(PICKUP, t)
            self.assertNotIn("ldgr_", t)
            for k in ("agent_proof", "code_challenge"):
                if body.get(k):
                    self.assertNotIn(body[k], t)
            if body.get("typed_proof"):
                self.assertNotIn(body["typed_proof"]["mac"], t)


@own_tests
class Prompt(Move):
    def test_move_prompt_whole_prompt_starts_checker_with_hook_cwd(self):
        for text in ("datastash move Scout", 'dds move "Scout"', "  DDS Move [Scout]  "):
            with self.subTest(text=text):
                self.calls.clear()
                before = len(self.verifiers())
                v, pid = self.prompt(text)
                self.assertFalse((v or {}).get("decision"), "the prompt is not blocked")
                self.assertIn("Moving it here.", v["hookSpecificOutput"]["additionalContext"])
                self.assertEqual(len(self.verifiers()), before + 1)
                rec = ds.read_json(ds._pending_path(pid), None)
                self.assertEqual((rec["kind"], rec["data"]["name"], rec["cwd"]), ("agent_move", "Scout", self.folder))
                self.assertEqual(self.move_calls(), [], "nothing is sent until the checker finds the typed turn")
        for longer in ("please datastash move Scout now", "datastash moves Scout", "ok, dds move Scout"):
            with self.subTest(longer=longer):
                before = len(self.verifiers())
                v, pid = self.prompt(longer)
                self.assertEqual(len(self.verifiers()), before)
                self.assertIsNone(ds.read_json(ds._pending_path(pid), None))

    def test_move_prompt_refused_by_gate_starts_nothing(self):
        self.addCleanup(setattr, ds, "person_gate", ds.person_gate)
        for route in ("headless", "sdk", "nested"):
            with self.subTest(route=route):
                ds._GATE.clear()
                ds.person_gate = lambda prompt=None, chain=None, env=None, r=route: r
                before = len(self.verifiers())
                v, pid = self.prompt("datastash move Scout")
                self.assertEqual(v["decision"], "block")
                self.assertIsNone(ds.read_json(ds._pending_path(pid), None), "no pending file")
                self.assertEqual(len(self.verifiers()), before)
                self.assertEqual(self.move_calls(), [])
        ds._GATE.clear()

    def test_move_usage_without_a_name_is_one_line_and_sends_nothing(self):
        v, pid = self.prompt("datastash move")
        self.assertEqual(v["decision"], "block")
        self.assertIn("dds move", v["reason"])
        self.assertEqual(self.move_calls(), [])
        self.assertEqual(self.verifiers(), [])

    def test_move_refused_in_main_folder_off_folder_or_without_login(self):
        for name in ("main_root", "is_off", "login_present"):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
        ds.main_root = lambda p: "/somewhere/main"
        v, pid = self.prompt("datastash move Scout")
        self.assertEqual(v["decision"], "block")
        ds.main_root = lambda p: None
        ds.is_off = lambda p: True
        v2, pid2 = self.prompt("datastash move Scout")
        self.assertEqual(v2["decision"], "block")
        self.assertNotEqual(v["reason"], v2["reason"])
        ds.is_off = lambda p: False
        ds.login_present = lambda: False
        v3, pid3 = self.prompt("datastash move Scout")
        self.assertEqual(v3["decision"], "block")
        for p in (pid, pid2, pid3):
            self.assertIsNone(ds.read_json(ds._pending_path(p), None))
        self.assertEqual(self.move_calls(), [])
        self.assertEqual(self.verifiers(), [])


@own_tests
class Checker(Move):
    def test_checker_without_typed_turn_never_signs_or_sends(self):
        for source in ("pasted", "agent"):
            with self.subTest(source=source):
                v, pid = self.prompt("datastash move Scout", source=source)
                if any(a[0][-1] == pid for a in self.spawned):
                    self.check(pid)
                self.assertEqual(self.move_calls(), [])
        # a pending record whose prompt was never typed does nothing when the checker runs it
        pid = "11111111-1111-4111-8111-111111111111"
        ds.write_private(ds._pending_path(pid), json.dumps({"kind": "agent_move", "sid": "s1", "tp": self.transcript("s1"),
                                                            "pid": pid, "prompt": "datastash move Scout", "at": 0,
                                                            "data": {"name": "Scout"}, "cwd": self.folder}))
        ds.cmd_status_verify([pid])
        self.assertEqual(self.move_calls(), [])

    def test_move_step_signs_login_proof_for_name_and_folder(self):
        v, pid = self.type_move("datastash move Scout")
        sent = self.move_calls()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "POST")
        self.assertEqual(sent[0][2], ACCESS)
        self.assertTrue(mac_ok(sent[0][3]["typed_proof"], f"agent_move:scout:{self.fk_hash()}", "datastash move Scout", pid))
        # signed for THIS folder only: the same proof does not fit another folder's action
        other = f"agent_move:scout:{hashlib.sha256(b'/elsewhere').hexdigest()}"
        self.assertFalse(mac_ok(sent[0][3]["typed_proof"], other, "datastash move Scout", pid))

    def test_move_step_sends_no_folder_header_and_header_form_folder(self):
        self.type_move("dds move Scout")
        call = self.move_calls()[0]
        self.assertIsInstance(call[2], str)
        self.assertNotIsInstance(call[2], ds.ComputerCall)  # a bare bearer: no DDS-Folder, so no folder agent made first
        body = call[3]
        self.assertEqual(body["name"], "Scout")
        self.assertEqual(body["folder"], ds.folder_header_value(ds.folder_key(self.folder)))
        self.assertRegex(body["code_challenge"], r"^[A-Za-z0-9_\-]{43}$")
        self.assertRegex(body["agent_proof"], r"^" + ds.PROOF_RE + r"$")
        facts = ds.host_facts()
        if facts.get(ds.HOST_HEADER):
            self.assertEqual(body.get("host"), facts[ds.HOST_HEADER])
        if facts.get(ds.OS_USER_HEADER):
            self.assertEqual(body.get("os_user"), facts[ds.OS_USER_HEADER])

    def test_no_cli_verb_moves_an_agent(self):
        table = ds.command_table()
        for verb in ("move", "move-in"):
            self.assertNotIn(verb, table)
        self.assertFalse(hasattr(ds, "cmd_move_in"))
        self.assertFalse(hasattr(ds, "cmd_move"))
        self.assertNotIn("move-in", ds.__doc__)
        # run from a shell, `datastash move X` is the unknown-command answer (the usage text, rc 1) and sends nothing
        self.addCleanup(setattr, sys, "argv", sys.argv)
        sys.argv = ["datastash", "move", "Scout"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = ds.main()
        self.assertEqual(rc, 1)
        self.assertEqual(self.move_calls(), [])
        self.assertEqual(self.calls, [])


@own_tests
class Answer(Move):
    def test_folder_answer_trashes_folder_local_state(self):
        s = self.cslug()
        mark = ds._fill(ds.FOLDER_AGENT_LOCAL[0], s)
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        ds.write_private(mark, "{}")
        self.type_move()
        self.assertFalse(os.path.lexists(mark), "the folder's old local state is out of the way")
        trashed = [f for d, _s, fs in os.walk(ds.spare_trash_dir()) for f in fs]
        self.assertIn(os.path.basename(mark), trashed)  # moved to the trash, never deleted
        line = self.stop()["systemMessage"]
        self.assertIn("moved", line)
        self.assertIn("Scout", line)
        self.assertEqual(len(line.strip().splitlines()), 1)
        self.assertNotIn("**", line)

    def test_key_answer_fetches_with_verifier_writes_0600_and_links_conf(self):
        self.answers[ds.AGENT_MOVE_PATH] = (200, {**SAID, "kind": "key", "pickup_code": PICKUP})
        self.type_move()
        body = self.move_calls()[0][3]
        self.assertEqual(len(self.pickup_forms), 1)
        form = self.pickup_forms[0]
        self.assertEqual(form["code"], PICKUP)
        self.assertEqual(ds.challenge_of(form["verifier"]), body["code_challenge"])
        key_file = ds.key_path("scout")
        self.assertEqual(open(key_file).read().strip(), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(key_file).st_mode), 0o600)
        c = ds.read_json(ds.conf_path("scout"), {})
        self.assertEqual((c.get("name"), c.get("agent_id")), ("Scout", AID))
        self.assertIn(ds.folder_key(self.folder), c.get("projects") or [])
        leftovers = [os.path.join(d, f) for d, _s, fs in os.walk(ds.CONF) for f in fs
                     if form["verifier"] in open(os.path.join(d, f), errors="ignore").read(1 << 16)]
        self.assertEqual(leftovers, [], "no verifier is left on disk")
        self.no_secret_in(self.stop()["systemMessage"])

    def test_bound_answer_keeps_no_old_key_proof_file(self):
        """The old per-agent proof file is frozen (old-key ratchet): a move never writes one; the login signs for the agent."""
        self.answers[ds.AGENT_MOVE_PATH] = (200, {**SAID, "bound": True})
        self.type_move()
        self.assertEqual(len(self.move_calls()), 1)
        self.assertFalse(os.path.lexists(ds.proof_path(self.cslug())))
        self.assertIn("moved", self.stop()["systemMessage"])

    def test_unbound_answer_keeps_no_proof(self):
        self.type_move()
        self.assertFalse(os.path.lexists(ds.proof_path(self.cslug())))
        self.assertFalse(os.path.lexists(ds.proof_path("scout")))

    def test_a_bad_answer_keeps_nothing(self):
        for bad in ({"agent_id": "nope", "name": "Scout", "kind": "folder"}, {"agent_id": AID, "name": "", "kind": "folder"},
                    {"agent_id": AID, "name": "Scout", "kind": "key"}, {"agent_id": AID, "name": "Scout", "kind": "other"}):
            with self.subTest(bad=bad):
                self.answers[ds.AGENT_MOVE_PATH] = (200, bad)
                self.type_move()
                self.assertFalse(os.path.lexists(ds.key_path("scout")))
                self.assertEqual(self.pickup_forms, [])


@own_tests
class Refusals(Move):
    def refuse(self, status, code, **more):
        self.answers[ds.AGENT_MOVE_PATH] = (status, {"error": code, **more})
        self.type_move()
        return self.stop()["systemMessage"]

    def test_refusals_are_one_plain_line_and_keep_nothing(self):
        seen = set()
        for status, code in ((403, "not_typed"), (409, "folder_has_agent"), (404, "no_agent"), (409, "several_agents"),
                             (409, "moves_with_parent"), (409, "proof_needed"), (400, "same_place"),
                             (409, "agent_switched_off"), (403, "datastash_sync_needed"), (400, "bad_request")):
            with self.subTest(code=code):
                self.calls.clear()
                line = self.refuse(status, code)
                self.assertEqual(len(line.strip().splitlines()), 1)
                self.assertNotIn("**", line)
                self.assertNotIn(code, line)  # plain words, never the code
                seen.add(line)
                self.assertFalse(os.path.lexists(ds.key_path("scout")))
                self.assertFalse(os.path.lexists(ds.proof_path(self.cslug())))
                self.assertEqual(self.pickup_forms, [])
        self.assertEqual(len(seen), 10, "every refusal has its own words")

    def test_folder_has_agent_tells_the_person_to_switch_the_agent_here_off_first(self):
        line = self.refuse(409, "folder_has_agent").lower()
        self.assertIn("switch", line)
        self.assertIn("off", line)
        self.assertIn("new folder", line)
        self.assertIn("dds move", line)

    def test_several_agents_with_names_says_to_type_the_full_name(self):
        line = self.refuse(409, "several_agents", names=["Scout - MBP", "Scout - Mini"])
        self.assertEqual(len(line.strip().splitlines()), 1)
        self.assertIn("full name", line)

    def test_old_server_answers_404_on_the_new_path_and_says_out_of_date(self):
        self.answers.pop(ds.AGENT_MOVE_PATH)  # the fake answers 404 with no body
        self.type_move()
        line = self.stop()["systemMessage"].lower()
        self.assertIn("out of date", line)
        self.assertIn("nothing moved", line)

    def test_unreachable_server_is_one_line(self):
        inner = ds.http

        def down(method, path, *a, **k):
            if path == ds.AGENT_MOVE_PATH:
                raise OSError("down")
            return inner(method, path, *a, **k)
        ds.http = down
        self.type_move()
        self.assertEqual(len(self.stop()["systemMessage"].strip().splitlines()), 1)


@own_tests
class Secrets(Move):
    def test_nothing_secret_printed_or_logged(self):
        self.answers[ds.AGENT_MOVE_PATH] = (200, {**SAID, "kind": "key", "bound": True, "pickup_code": PICKUP})
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            v, pid = self.type_move()
            msg = self.stop()["systemMessage"]
        blob = json.dumps(v) + msg + out.getvalue() + err.getvalue()
        log = ""
        for d, _s, fs in os.walk(ds.CONF):
            for f in fs:
                if f.endswith(".log"):
                    log += open(os.path.join(d, f), errors="ignore").read()
        body = self.move_calls()[0][3]
        for t in (blob, log):
            self.no_secret_in(t)
            self.assertNotIn(body["typed_proof"]["typed_sha256"], t)
            self.assertNotIn("dsak_", t)
        self.assertNotIn("datastash move Scout", log)


class FetchStillWorks(unittest.TestCase):
    def test_fetch_key_is_one_helper_for_cmd_fetch_and_move(self):
        self.assertTrue(callable(getattr(ds, "_fetch_key", None)))


if __name__ == "__main__":
    unittest.main()
