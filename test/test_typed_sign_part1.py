#!/usr/bin/env python3
"""Offline tests for XLI-576 (plugin 1.0.98), install 2: plugin signs typed actions part 1.
On the computer's one sign-in (server XLI-575: a folder agent's typed proof has door grant:<grant>, the computer login's
answer key and that folder agent's id), what the person types in a folder's session is signed for that folder's agent:
- the connector's typed sync start, turn on timers, save my sessions (turn off timers needs no proof);
- the sign-in's typed dds sync (the plugin's own sync start on the emailed-code sign-in);
- dds off for a day / dds on, the DDS update delivery answer, the fleet key create signer, and the Setup row;
- no folder agent yet: the first call (ledger_agent_list with the folder headers) makes it, then the proof names it;
- a keyed agent here: unchanged (its id, no list call); not signed in: the email line;
- typed kinds (answers to datastash's own asks) stay signed by the login itself, on the bare login.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_typed_sign_part1.py"""
import hashlib
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin as tes  # noqa: E402  (modules, so their own test classes are not run again here)
import test_onboarding as tob  # noqa: E402
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, REFRESH, ds  # noqa: E402

FA = "7a7a7a7a-1111-4222-8333-944445555777"  # this folder's agent at datastash
OTHER = "8b8b8b8b-1111-4222-8333-944445555888"
OLD = "9c9c9c9c-1111-4222-8333-944445555999"  # an agent keyed before the computer's sign-in, same name as the folder
WB = "47ed563c-fce4-4caf-a362-ceea97b28161"
FLEET_KEY = "dsfk_" + "f" * 43
# ledger_workbook_list as the live server answers an agent (x-live src/mcp/manifest.ts executeLedgerWorkbookList): the
# page is under "items"; each item has workbookId and the snake_case workbook_id; agent_workbook marks the agent workbook.
WORKBOOK_LIST = {"items": [{"workbookId": "11111111-2222-4333-8444-555555555555", "name": "My data", "state": "active",
                            "priceTier": "free", "kind": "data", "default": True,
                            "workbook_id": "11111111-2222-4333-8444-555555555555", "price_tier": "free"},
                           {"workbookId": WB, "name": "Agents", "state": "active", "priceTier": "free", "kind": "data",
                            "default": False, "workbook_id": WB, "price_tier": "free", "agent_workbook": True}],
                 "cursor": None}


class FolderBase(tob.OnboardBase):
    """This computer signed in with the computer credential; this folder has no keyed agent."""
    EMAIL = False

    def setUp(self):
        super().setUp()
        names = tes.FILES + ("LOGIN_PREVIOUS_FILE",)
        saved = {k: getattr(ds, k) for k in names + ("_keychain_set", "setup_row_kick", "computer_signed_in", "http")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in saved.items()])
        for k in names:
            setattr(ds, k, os.path.join(ds.CONF, os.path.basename(getattr(ds, k))))
        ds._keychain_set = lambda token: False
        ds.setup_row_kick = lambda agent, here: None
        ds._FOLDER_KEYS.clear()
        os.makedirs(ds.STATE, exist_ok=True)
        with ds._login_lock():
            ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)
        if self.EMAIL:
            ds.write_private(ds.EMAIL_LOGIN_FILE, json.dumps({"at": int(time.time())}))
        self.assertTrue(ds.computer_cred())
        self.agents = [{"agent_id": FA, "name": "web-app"}, {"agent_id": OTHER, "name": "api"}]
        self.own, self.own_by_folder = FA, {}  # datastash's own answer: this folder's agent (from DDS-Folder)
        self.mcp = {"sync": {"sync": "on", "timers": "on", "sessions": "on"},
                    "ledger_workbook_list": WORKBOOK_LIST}
        base = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.MCP_PATH:
                self.calls.append((method, path, key, body))
                name = body["params"]["name"]
                err = False
                if name == "ledger_agent_list":
                    out = {"agents": self.agents}
                elif name == "ledger_inbox_read" and name not in self.mcp:
                    err, out = self.inbox_read(key, body["params"]["arguments"])
                else:
                    out = self.mcp.get(name, {"ok": True})
                return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": json.dumps(out)}],
                                                                       **({"isError": True} if err else {})}})
            return base(method, path, key, body, form, timeout, accept)
        ds.http = http

    def inbox_read(self, key, args):
        """As datastash answers ledger_inbox_read for a folder call: the caller is this folder's agent (self.own, worked
        out from DDS-Folder: self.own_by_folder maps a folder header to its agent); its own inbox only."""
        folder = key.headers.get("DDS-Folder") if isinstance(key, ds.ComputerCall) else None
        me = self.own_by_folder.get(folder, self.own) if folder is not None else None
        names = {a["agent_id"]: a["name"] for a in self.agents}
        if me is None or me not in names or args.get("workbook_id") != WB:
            return True, {"code": "not_allowed"}
        if args.get("inbox") not in (None, "") and args["inbox"] != me:
            return True, {"code": "not_allowed", "message": "Only the inbox's own agent, or the person, reads an inbox."}
        return False, {"workbook_id": WB, "inbox": names[me], "messages": [], "cursor": "0", "more": False}

    def mcp_calls(self, name):
        return [c for c in self.calls if c[1] == ds.MCP_PATH and c[3]["params"]["name"] == name]

    def not_listed_yet(self):
        """XLI-605 fix: datastash answers every call, but this folder's agent is not on its agents list yet (the
        not-found answer): its inbox read names "web-app", and no live agent of that name is listed."""
        self.agents = [{"agent_id": OTHER, "name": "api"}]
        self.inbox_read = lambda key, args: (False, {"workbook_id": WB, "inbox": "web-app", "messages": [], "cursor": "0",
                                                     "more": False})

    def check_sync_proof(self, proof, action, typed, agent=FA, key=LOGIN_ANSWER):
        self.assertEqual(sorted(proof), ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"])
        self.assertEqual(proof["agent_id"], agent)
        self.assertEqual(proof["typed_sha256"], hashlib.sha256(typed.encode()).hexdigest())
        self.assertEqual(proof["mac"], tob.server_mac(key, f"grant:{GRANT}", agent, action, proof["prompt_id"], typed,
                                                      proof["typed_at"], proof["iat"]))

    def the_list_call_had_this_folder(self):
        lists = self.mcp_calls("ledger_agent_list")
        self.assertTrue(lists, "no first call made this folder's agent")
        for c in lists:  # the computer's sign-in with this folder, never a key
            self.assertIsInstance(c[2], ds.ComputerCall)
            self.assertEqual(c[2].headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))


class ConnectorSync(FolderBase):
    """install 2: plugin signs typed actions part 1 - the connector's sync start, timers and sessions."""

    def test_typed_sync_start_is_signed_for_the_folder_agent_with_the_login_key(self):
        self.typed_phrase("datastash sync")
        out = self.sync_call("PreToolUse")
        ti = out["hookSpecificOutput"]["updatedInput"]
        self.assertEqual(ti["action"], "start")
        self.check_sync_proof(ti["typed_proof"], "start", "datastash sync")
        self.the_list_call_had_this_folder()
        self.assertNotIn(LOGIN_ANSWER, json.dumps(out))

    def test_turn_on_timers_is_signed_for_the_folder_agent(self):
        ds.set_timers(False, "typed")
        self.typed_phrase("turn on timers")
        ti = self.sync_call("PreToolUse", "timers_on")["hookSpecificOutput"]["updatedInput"]
        self.check_sync_proof(ti["typed_proof"], "timers_on", "turn on timers")

    def test_save_my_sessions_is_signed_for_the_folder_agent(self):
        self.typed_phrase("save my sessions")
        ti = self.sync_call("PreToolUse", "start_chatstash")["hookSpecificOutput"]["updatedInput"]
        self.check_sync_proof(ti["typed_proof"], "start_chatstash", "save my sessions")

    def test_turn_off_timers_goes_out_unsigned_and_is_never_denied(self):
        self.typed_phrase("turn off timers")
        out = self.sync_call("PreToolUse", "timers_off")
        self.assertNotIn("permissionDecision", (out or {}).get("hookSpecificOutput") or {})
        self.assertNotIn("typed_proof", json.dumps(out or {}))

    def test_no_folder_agent_yet_the_first_call_makes_it_then_the_label_names_it(self):
        # datastash labels the new folder agent with this computer, because an old keyed agent holds the folder's name
        self.agents = [{"agent_id": OLD, "name": "web-app"},
                       {"agent_id": FA, "name": f"web-app{ds.LABEL_JOIN}{ds._device_name()} / dev"}]
        self.typed_phrase("datastash sync")
        ti = self.sync_call("PreToolUse")["hookSpecificOutput"]["updatedInput"]
        self.check_sync_proof(ti["typed_proof"], "start", "datastash sync")
        self.the_list_call_had_this_folder()

    def test_a_look_alike_label_is_never_taken_datastash_says_which_is_this_folders(self):
        # XLI-579 fix 1: the agent is datastash's own answer for this folder (DDS-Folder), never a label match
        mine = f"web-app{ds.LABEL_JOIN}{ds._device_name()}"
        self.agents = [{"agent_id": OTHER, "name": mine}, {"agent_id": FA, "name": f"{mine}{ds.LABEL_JOIN}src"}]
        self.typed_phrase("datastash sync")
        ti = self.sync_call("PreToolUse")["hookSpecificOutput"]["updatedInput"]
        self.check_sync_proof(ti["typed_proof"], "start", "datastash sync")

    def test_datastash_names_no_agent_for_this_folder_signs_nothing(self):
        self.own = None
        self.typed_phrase("datastash sync")
        self.assertIsNone(self.sync_call("PreToolUse"))  # the call goes out as sent; datastash answers

    def test_the_model_alone_gets_no_proof_and_no_list_call(self):
        out = self.sync_call("PreToolUse")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.mcp_calls("ledger_agent_list"), [])


class KeyedAndSignedOut(tob.OnboardBase):
    """The rules' other lines: a keyed agent here is unchanged; not signed in: the email line."""

    def test_a_keyed_agent_here_is_unchanged(self):
        saved = ds.read_answer_key
        self.addCleanup(setattr, ds, "read_answer_key", saved)
        ds.read_answer_key = lambda: (LOGIN_ANSWER, GRANT)
        self.install()
        self.typed_phrase("datastash sync")
        ti = self.sync_call("PreToolUse")["hookSpecificOutput"]["updatedInput"]
        own = ds._own({"session_id": "s1", "cwd": self.folder})
        self.assertEqual(ti["typed_proof"]["agent_id"], own["agent_id"].lower())
        self.assertEqual(ti["typed_proof"]["mac"], tob.server_mac(
            LOGIN_ANSWER, f"grant:{GRANT}", own["agent_id"], "start", ti["typed_proof"]["prompt_id"], "datastash sync",
            ti["typed_proof"]["typed_at"], ti["typed_proof"]["iat"]))
        self.assertFalse([c for c in self.calls if c[1] == ds.MCP_PATH])  # no list call for a keyed agent

    def test_not_signed_in_says_the_email_line(self):
        out = self.typed_phrase("dds sync")
        self.assertIn(ds._plain_typed(ds.NOT_SIGNED_IN_LINE).split(".")[0], json.dumps(out))


class SignInSync(FolderBase):
    """The sign-in's own typed dds sync (emailed-code sign-in): the plugin sends the start for the folder agent."""
    EMAIL = True

    def test_typed_dds_sync_on_the_sign_in_starts_sync_for_the_folder_agent(self):
        self.typed_phrase("dds sync")
        starts = self.mcp_calls("sync")
        self.assertEqual(len(starts), 1)
        _m, _p, cred, body = starts[0]
        self.assertIsInstance(cred, ds.ComputerCall)  # sent as this folder's agent
        self.assertEqual(cred.headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        args = body["params"]["arguments"]
        self.assertEqual(args["action"], "start")
        self.check_sync_proof(args["typed_proof"], "start", "dds sync")
        self.assertTrue(ds.sync_on())


class OtherTypedActions(FolderBase):
    def test_dds_off_and_on_switch_the_folder_agents_wake_ups(self):
        s = ds.computer_agent(self.folder)["slug"]
        self.typed_phrase("dds off for a day")
        self.assertTrue(ds.ab_off(s))
        self.typed_phrase("dds on")
        self.assertFalse(ds.ab_off(s))

    def test_the_dds_update_delivery_answer_is_signed_for_the_folder_agent(self):
        self.answers[ds.DDS_UPDATE_PATH + "/delivery"] = (200, {"delivery": {"answer": "here"}})
        self.typed_phrase("DDS update here only")
        sent = [c for c in self.calls if c[1] == ds.DDS_UPDATE_PATH + "/delivery"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], ACCESS)  # the bare login door
        self.assertEqual(sent[0][3]["answer"], "here")
        self.check_sync_proof(sent[0][3]["typed_proof"], "dds_deliver_here", "DDS update here only")
        self.the_list_call_had_this_folder()

    def test_the_fleet_key_create_is_signed_by_the_folder_agent(self):
        self.answers[ds.FLEET_CREATE_PATH] = (200, {"name": "ci", "fleet_key": FLEET_KEY, "expires_at": None})
        self.typed_phrase("dds fleet-key create ci")
        sent = [c for c in self.calls if c[1] == ds.FLEET_CREATE_PATH]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][3]["name"], "ci")
        self.check_sync_proof(sent[0][3]["typed_proof"], ds.fleet_action("ci", None), "dds fleet-key create ci")

    def test_the_setup_row_is_written_for_the_folder_agent_on_the_sign_in(self):
        self.answers["/api/v1/agent/tabs"] = (200, {"ok": True})  # a new Setup tab (no rows read before it)
        self.assertEqual(ds.cmd_setup_row(["--folder", self.folder]), 0)
        up = self.mcp_calls("ledger_rows_upsert")
        self.assertTrue(up)
        self.assertIsInstance(up[0][2], ds.ComputerCall)
        row = up[0][3]["params"]["arguments"]["rows"][0]
        self.assertEqual((row["agent"], row["registered"]), ("web-app", "yes"))

    def test_the_agent_workbook_is_read_from_the_servers_items_reply(self):
        call = ds.ComputerCall(self.folder, None)
        self.assertEqual(ds.computer_workbook(call), WB)
        only_camel = {k: v for k, v in WORKBOOK_LIST["items"][1].items() if k != "workbook_id"}
        self.mcp["ledger_workbook_list"] = {"items": [only_camel], "cursor": None}
        self.assertEqual(ds.computer_workbook(call), WB)

    def test_the_agent_workbook_is_read_from_a_workbooks_reply_too(self):
        call = ds.ComputerCall(self.folder, None)
        self.mcp["ledger_workbook_list"] = {"workbooks": [{"workbook_id": WB, "agent_workbook": True}]}
        self.assertEqual(ds.computer_workbook(call), WB)

    def test_the_folder_agents_session_start_kicks_its_setup_row(self):
        kicked = []
        ds.setup_row_kick = lambda agent, here: kicked.append((agent.get("computer"), here))
        self.hook(ds.cmd_check, {"session_id": "s1", "hook_event_name": "SessionStart", "cwd": self.folder})
        self.assertEqual(kicked, [(os.path.realpath(self.folder), self.folder)])

    def test_typed_kinds_stay_signed_by_the_login_on_the_bare_login(self):
        inst = "abababab-1111-4222-8333-944445555aaa"
        self.answers[ds.PERSON_ANSWER_PATH] = (200, {"ok": True})
        rec = {"pid": "prompt-typed-kind-1", "prompt": "3: Beta", "kind": "typed_answer",
               "data": {"workbook": WB, "instance": inst, "answer": "Beta", "agent": "Alpha", "n": 3}}
        saved = ds._prompt_matches
        self.addCleanup(setattr, ds, "_prompt_matches", saved)
        ds._prompt_matches = lambda r, undo: True
        ds.send_typed_answer(rec, {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())})
        sent = [c for c in self.calls if c[1] == ds.PERSON_ANSWER_PATH]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2], ACCESS)  # the bare login, never a folder agent's call
        self.assertEqual(sent[0][3]["instance"], inst)


class SameNameFolders(FolderBase):
    """XLI-605: two folders with the same name on one computer each find their own agent (datastash's folder identity)
    and each keep their own Setup row, keyed by that folder agent's datastash id (never a label or name); the current
    label is only shown in the row, refreshed on each write from the folder-identity answer."""

    def setUp(self):
        super().setUp()
        self.answers["/api/v1/agent/tabs"] = (200, {"ok": True})
        self.second = os.path.join(os.path.dirname(self.folder), "other", "web-app")
        os.makedirs(self.second)
        host = ds._device_name()
        self.labels = {FA: f"web-app{ds.LABEL_JOIN}{host}", OTHER: f"web-app{ds.LABEL_JOIN}{host}{ds.LABEL_JOIN}other"}
        self.agents = [{"agent_id": a, "name": n} for a, n in self.labels.items()]
        self.own_by_folder = {ds.folder_header_value(os.path.realpath(self.folder)): FA,
                              ds.folder_header_value(os.path.realpath(self.second)): OTHER}
        saved = os.environ.get("CLAUDE_CODE_SESSION_ID")
        self.addCleanup(lambda: os.environ.pop("CLAUDE_CODE_SESSION_ID", None) if saved is None
                        else os.environ.__setitem__("CLAUDE_CODE_SESSION_ID", saved))
        self.session("0d0d0d0d-1111-4222-8333-944445555ddd")

    def session(self, sid):
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid  # the session's Setup-row writer runs with its session id
        self.assertEqual(ds.this_session()["sid"], sid)
        return sid

    def in_session_of(self, folder):
        """XLI-668: calls for a folder come from a Claude Code session started in that folder (its own process)."""
        proc = [6001 if os.path.realpath(folder) == os.path.realpath(self.folder) else 6002, "start-same-name"]
        ds._claude_chain = lambda: [list(proc)]
        self.session_started(folder, ds.this_session()["sid"])

    def upsert(self, folder):
        self.in_session_of(folder)
        start = len(self.mcp_calls("ledger_rows_upsert"))
        self.assertEqual(ds.cmd_setup_row(["--folder", folder]), 0)
        up = self.mcp_calls("ledger_rows_upsert")[start:]
        self.assertTrue(up)
        return up[0][3]["params"]["arguments"]

    def row_written(self, folder):
        args = self.upsert(folder)
        self.assertEqual(args["key"], ds.SETUP_AGENT_ID)  # keyed by the folder agent's id, never its label
        return args["rows"][0]

    def test_two_folders_same_name_each_find_their_own_agent(self):
        self.in_session_of(self.folder)
        self.assertEqual(ds.folder_agent_id(self.folder, {"sid": "s1", "proc": None}), FA)
        self.in_session_of(self.second)
        self.assertEqual(ds.folder_agent_id(self.second, {"sid": "s2", "proc": None}), OTHER)

    def test_two_folders_same_name_setup_row_each_keyed_by_its_agent_id(self):
        a, b = self.row_written(self.folder), self.row_written(self.second)
        self.assertEqual((a[ds.SETUP_AGENT_ID], b[ds.SETUP_AGENT_ID]), (FA, OTHER))
        self.assertEqual((a["agent"], b["agent"]), (self.labels[FA], self.labels[OTHER]))  # the label, shown only

    def test_two_folders_same_name_setup_row_relabel_lands_in_the_same_row(self):
        # one folder: datastash labels its agent "web-app"; the row is written
        self.agents = [{"agent_id": FA, "name": "web-app"}]
        first = self.row_written(self.folder)
        self.assertEqual((first[ds.SETUP_AGENT_ID], first["agent"]), (FA, "web-app"))
        # a second same-name folder appears: datastash relabels the first folder's agent
        self.agents = [{"agent_id": a, "name": n} for a, n in self.labels.items()]
        self.session("0e0e0e0e-1111-4222-8333-944445555eee")
        again = self.row_written(self.folder)
        self.assertEqual(again[ds.SETUP_AGENT_ID], FA)  # the same row
        self.assertEqual(again["agent"], self.labels[FA])  # with the new label
        other = self.row_written(self.second)
        self.assertEqual((other[ds.SETUP_AGENT_ID], other["agent"]), (OTHER, self.labels[OTHER]))

    def count_lookups(self):
        n, base = [], ds._folder_identity_lookup
        self.addCleanup(setattr, ds, "_folder_identity_lookup", base)
        ds._folder_identity_lookup = lambda here, me=None: (n.append(here), base(here, me))[1]
        return n

    def test_two_folders_same_name_setup_row_uses_the_answer_this_session_already_has(self):
        sid = ds.this_session()["sid"]
        self.assertEqual(ds.folder_agent_id(self.folder, {"sid": sid, "proc": None}), FA)
        n, reads = self.count_lookups(), len(self.mcp_calls("ledger_inbox_read"))
        self.assertEqual(self.row_written(self.folder)["agent"], self.labels[FA])
        self.assertEqual(n, [])  # no extra call: the session's own answer
        self.assertEqual(len(self.mcp_calls("ledger_inbox_read")), reads)

    def test_two_folders_same_name_setup_row_one_lookup_when_the_session_has_no_answer(self):
        n = self.count_lookups()
        self.assertEqual(self.row_written(self.second)[ds.SETUP_AGENT_ID], OTHER)
        self.assertEqual(len(n), 1)

    def test_two_folders_same_name_setup_row_not_written_when_the_agent_cant_be_told(self):
        self.own_by_folder = {}
        self.own = None  # datastash names no agent for this folder: no id, so no row (never a label or the bare name)
        self.assertEqual(ds.cmd_setup_row(["--folder", self.folder]), 1)
        self.assertEqual(self.mcp_calls("ledger_rows_upsert"), [])

    def test_two_folders_same_name_setup_row_not_written_when_datastash_is_unreachable(self):
        base = ds.http

        def down(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            if path == ds.MCP_PATH and body["params"]["name"] in ("ledger_agent_list", "ledger_inbox_read"):
                raise ds.urllib.error.URLError("down")
            return base(method, path, key, body, form, timeout, accept)
        ds.http = down
        self.assertEqual(ds.cmd_setup_row(["--folder", self.folder]), 1)
        self.assertEqual(self.mcp_calls("ledger_rows_upsert"), [])


class NotFoundWording(FolderBase):
    """XLI-605 (c): when this folder's agent is not found but datastash answers, the plugin asks once more itself (that
    call makes the agent); still not found: the setting-up line, never "type it again". A re-locked sign-in: the
    existing sign-in line. Install EMAIL on a re-locked or revoked sign-in: only the sign-in line."""
    EMAIL = True

    def setUp(self):
        super().setUp()
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": "5e5e5e5e-1111-4222-8333-944445555eee", "agents": [
            {"agent_id": FA, "name": "web-app", "visibility": "public"}]})

    def typed(self, prompt):
        return {"sid": "s1", "pid": "prompt-605-test-1", "prompt": prompt, "typed_at": int(time.time() * 1000)}

    def test_not_found_once_the_plugin_asks_again_and_carries_on(self):
        made = []
        base = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            got = base(method, path, key, body, form, timeout, accept)
            if path == ds.MCP_PATH and body["params"]["name"] == "ledger_agent_list" and not made:
                made.append(1)  # datastash made this folder's agent on that first call
                self.agents.append({"agent_id": FA, "name": "web-app"})
            return got
        ds.http = http
        self.agents = [{"agent_id": OTHER, "name": "api"}]
        self.assertEqual(ds.folder_agent_id(self.folder, {"sid": "s1", "proc": None}), FA)
        self.assertEqual(len(self.mcp_calls("ledger_agent_list")), 2)

    def test_still_not_found_dds_name_says_nothing_was_changed(self):
        self.not_listed_yet()
        out = ds.folder_typed_step("s1", "dds_name", {"name": "web", "here": self.folder}, self.typed("dds name web"))
        self.assertEqual(out, [ds.FOLDER_NOT_SET_UP_LINE])
        self.assertEqual(ds.FOLDER_SETTING_UP_LINE,
                         "Setting up this folder now. It will be ready on your next message; nothing to type.")

    def test_still_not_found_install_says_setting_up_never_type_it_again(self):
        self.not_listed_yet()
        self.assertEqual(ds.folder_install_note(self.folder, self.typed("/datastash:install")),
                         ds.FOLDER_SETTING_UP_LINE)

    # XLI-605 fix, PM ruling point 1: the setting-up line is for the install path only, when the agent is truly not
    # found after the one extra call; datastash answering with anything else is not "not found".
    def test_point1_setting_up_only_when_truly_not_found_after_the_one_extra_call(self):
        self.not_listed_yet()
        self.assertEqual(ds.folder_install_note(self.folder, self.typed("/datastash:install")),
                         ds.FOLDER_SETTING_UP_LINE)
        self.assertEqual(len(self.mcp_calls("ledger_agent_list")), 2)  # the first call and the one extra call
        for case in ("tool error", "two ids", "no inbox"):
            self.setUp()
            self.__dict__.pop("inbox_read", None)  # the mock's own answer again
            if case == "tool error":
                self.own = None  # datastash refuses the inbox read: an error, not a not-found answer
            elif case == "two ids":
                self.agents = [{"agent_id": FA, "name": "web-app"}, {"agent_id": OTHER, "name": "web-app"}]
                self.inbox_read = lambda key, args: (False, {"workbook_id": WB, "inbox": "web-app", "messages": []})
            else:
                self.mcp["ledger_workbook_list"] = {"items": []}
            out = ds.folder_install_note(self.folder, self.typed("/datastash:install"))
            self.assertEqual(out, ds.INSTALL_FAILED_LINE, case)
            self.assertNotEqual(out, ds.FOLDER_SETTING_UP_LINE, case)

    # PM ruling point 2: dds name / private / public: found on the one extra call, the change is made with the normal
    # success line; still not found, the person is told exactly that nothing was changed.
    def test_point2_name_found_on_the_extra_call_is_applied(self):
        made = []
        base = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept=None):
            got = base(method, path, key, body, form, timeout, accept)
            if path == ds.MCP_PATH and body["params"]["name"] == "ledger_agent_list" and not made:
                made.append(1)
                self.agents.append({"agent_id": FA, "name": "web-app"})
            return got
        ds.http = http
        self.agents = [{"agent_id": OTHER, "name": "api"}]
        self.answers[ds.AGENT_NAME_PATH] = (200, {"agent_id": FA, "name": "web", "changed": True})
        out = ds.folder_typed_step("s1", "dds_name", {"name": "web", "here": self.folder}, self.typed("dds name web"))
        self.assertEqual(out, [ds.NAME_DONE_LINE.format(name="web")])
        self.assertEqual(len(self.mcp_calls("ledger_agent_list")), 2)

    def test_point2_still_not_found_name_private_public_change_nothing_and_say_so(self):
        self.assertEqual(ds.FOLDER_NOT_SET_UP_LINE, "Nothing was changed: this folder isn't set up yet. It will be on "
                                                    "your next message, then type it again.")
        for kind, data in (("dds_name", {"name": "web"}), ("dds_vis", {"kind": "private"}),
                           ("dds_vis", {"kind": "public"})):
            self.setUp()
            self.__dict__.pop("inbox_read", None)  # the mock's own answer again
            self.not_listed_yet()
            out = ds.folder_typed_step("s1", kind, dict(data, here=self.folder), self.typed("dds x"))
            self.assertEqual(out, [ds.FOLDER_NOT_SET_UP_LINE], data)
            self.assertFalse([c for c in self.calls if c[1] in (ds.AGENTS_NOTE_PATH, ds.AGENT_NAME_PATH)], data)

    # PM ruling point 3: a 5xx, a timeout or no workbook: that failure's existing line on every path, never the
    # setting-up line, and no lookup beyond the one extra call.
    def test_point3_5xx_timeout_and_no_workbook_give_the_existing_line(self):
        for case in ("5xx", "timeout", "no workbook"):
            for path in ("install", "dds_name", "dds_vis"):
                self.setUp()
                self.__dict__.pop("inbox_read", None)
                base = ds.http

                def http(method, p, key=None, body=None, form=None, timeout=40, accept=None, case=case, base=base):
                    if p == ds.MCP_PATH and body["params"]["name"] == "ledger_agent_list" and case != "no workbook":
                        self.calls.append((method, p, key, body))
                        if case == "5xx":
                            raise ds.ApiError(503, {"error": "unavailable"})
                        if case == "timeout":
                            raise TimeoutError("timed out")
                    return base(method, p, key, body, form, timeout, accept)
                ds.http = http
                if case == "no workbook":
                    self.mcp["ledger_workbook_list"] = {"items": []}
                if path == "install":
                    out = ds.folder_install_note(self.folder, self.typed("/datastash:install"))
                    want = ds.INSTALL_FAILED_LINE
                else:
                    data = {"name": "web"} if path == "dds_name" else {"kind": "private"}
                    out = ds.folder_typed_step("s1", path, dict(data, here=self.folder), self.typed("dds x"))
                    self.assertEqual(len(out), 1)
                    out = out[0]
                    want = ds.FOLDER_AGENT_NOT_FOUND_LINE
                self.assertEqual(out, want, (case, path))
                self.assertNotIn(out, (ds.FOLDER_SETTING_UP_LINE, getattr(ds, "FOLDER_NOT_SET_UP_LINE", None)))
                self.assertLessEqual(len(self.mcp_calls("ledger_agent_list")), 2, (case, path))
                self.assertFalse([c for c in self.calls if c[1] in (ds.AGENTS_NOTE_PATH, ds.AGENT_NAME_PATH)])

    def test_a_re_locked_sign_in_install_gets_the_sign_in_line(self):
        self.own = None
        self.answers[ds.AGENTS_LIST_PATH] = (403, {"error": "datastash_sync_needed",
                                                   "message": "This computer is not unlocked for datastash yet."})
        out = ds.folder_install_note(self.folder, self.typed("/datastash:install"))
        self.assertIn("dds sync you@email.com", out)
        self.assertNotIn("again", out)

    def test_install_email_on_a_re_locked_sign_in_shows_only_the_sign_in_line(self):
        for status, err in ((403, "datastash_sync_needed"), (401, "unauthorized")):
            self.answers[ds.AGENTS_LIST_PATH] = (status, {"error": err})
            out = json.dumps(self.slash("/datastash:install pat@example.org")[0])
            self.assertIn("dds sync you@email.com", out)
            self.assertNotIn(ds.ALREADY_SIGNED_IN_LINE, out)


if __name__ == "__main__":
    unittest.main()
