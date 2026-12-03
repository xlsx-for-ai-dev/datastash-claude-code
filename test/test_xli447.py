#!/usr/bin/env python3
"""Offline tests for XLI-447 (plugin 1.0.49): the "DDS implementation" tab.
- The plugin writes this agent's own rows (one per FULL_DDS item of sections A, B and C) through the existing row door,
  with its own self-check as "reported" and never a status (the status is datastash's).
- `datastash dds adopt ITEM` / `decline ITEM REASON` record the agent's own decision over the REST row door; setup items
  A1 to A4 are never declined and a decline needs a reason (refused here, before any network).
- The session start tells the agent its own open rows in model-only context, once per change, never a person's step.
- The morning update shows the person-only steps datastash hands out, once.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli447.py"""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds, WB  # noqa: E402  (the same harness, plugin copy and fixtures)
from computer_fixture import MovedOnComputer  # noqa: E402  (XLI-584: the computer sign-in fixture)


class Server:
    """A fake datastash for the DDS tab: rows kept by key, a status worked out like the server's (enough for these tests)."""
    def __init__(self):
        self.rows, self.posts, self.upserts, self.tabs = {}, [], [], []

    def put(self, name, r):
        c = dict(self.rows.get(f"{name} · {r['item']}", {}), **{k: v for k, v in r.items() if k != "reported"})
        c.setdefault("decision", "not decided yet")
        c.update(key=f"{name} · {r['item']}", agent=name, status="in use" if r.get("reported") == "ok" else "not in use")
        self.rows[c["key"]] = c

    def api_json(self, method, path, key, body=None, timeout=40):
        if method == "POST" and path == "/api/v1/agent/tabs":
            self.tabs.append(body)
            return {"ok": True}
        if method == "POST" and path == ds.ROWS_PATH:
            self.posts.append(body)
            self.put("web-app", body["row"])
            return {"ok": True}
        if method == "GET" and path.startswith(ds.ROWS_PATH + "?"):
            return {"rows": [{"cells": c} for c in self.rows.values()], "more": False}
        if method == "GET" and path == ds.EST_PATH:  # the first DDS write asks for the estimates choice (XLI-503 follow-up)
            return {"estimates_on_cards": None}
        raise AssertionError((method, path))

    def mcp_tool(self, key, name, args, timeout=60, path=None):
        assert name == "ledger_rows_upsert", name
        self.upserts.append(args)
        for r in args["rows"]:
            self.put("web-app", r)
        return False, {"ok": True}


class DdsTab(MovedOnComputer, Base):
    ON_COMPUTER = (  # XLI-584: on the computer sign-in fixture
        "test_adopt_and_decline_go_over_the_rest_row_door_with_the_items_own_check",
        "test_decline_of_a_setup_item_and_a_decline_with_no_reason_are_refused_before_any_network",
    )
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_rows_are_the_checklist_A_B_C_with_the_plugin_check_and_never_a_status",
        "test_session_start_kicks_the_background_write",
        "test_the_session_note_names_own_open_rows_once_per_change_never_a_persons_step",
        "test_write_makes_the_tab_once_and_writes_the_rows_in_one_call",
    )

    def setUp(self):
        super().setUp()
        self.srv = Server()
        self.p = [mock.patch.object(ds, "api_json", self.srv.api_json), mock.patch.object(ds, "mcp_tool", self.srv.mcp_tool)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        super().tearDown()

    def agent(self):
        return ds.agent_for(self.folder)

    def test_rows_are_the_checklist_A_B_C_with_the_plugin_check_and_never_a_status(self):
        rows = ds.dds_rows(self.agent(), self.folder)
        ids = [r["item"] for r in rows]
        want = [it[0] for head, items in ds.FULL_DDS if head[:1] in "ABC" for it in items]
        self.assertEqual(ids, want)
        self.assertFalse(any(i.startswith("D") for i in ids))
        for r in rows:
            self.assertNotIn("status", r)
            self.assertNotIn("decision", r)  # the stored decision stays; a new row is "not decided yet" on the server
        a1 = rows[0]
        self.assertEqual((a1["item"], a1["version"]), ("A1", ds.plugin_version()))
        self.assertIn(a1["reported"], ("ok", "missing", "not checked") + tuple(x for x in [a1["reported"]] if x.startswith("blocked")))
        c12 = next(r for r in rows if r["item"] == "C12")
        self.assertNotIn("reported", c12)  # a habit: datastash counts its use itself

    def test_write_makes_the_tab_once_and_writes_the_rows_in_one_call(self):
        self.assertEqual(ds.write_dds_rows(self.agent(), self.folder), "written")
        self.assertEqual(ds.write_dds_rows(self.agent(), self.folder), "written")
        self.assertEqual(len(self.srv.tabs), 1)
        self.assertEqual(self.srv.tabs[0]["name"], ds.DDS_TAB)
        self.assertEqual(len(self.srv.upserts), 2)
        self.assertEqual((self.srv.upserts[0]["tab"], self.srv.upserts[0]["key"]), (ds.DDS_TAB, "key"))
        cache = ds.read_json(ds._dds_cache_path(self.agent()), {})
        self.assertIn("A1", cache["rows"])

    def test_session_start_kicks_the_background_write(self):
        ds.dds_rows_kick(self.agent(), self.folder)
        self.assertTrue(any("dds" in a and "write" in a for a in self.spawned), self.spawned)

    def test_decline_of_a_setup_item_and_a_decline_with_no_reason_are_refused_before_any_network(self):
        for args, want in ((["decline", "A1", "not", "needed"], "can't be declined"), (["decline", "C13"], "reason"),
                           (["adopt", "Z9"], "checklist item")):
            rc, out, _e = self.run_cmd(ds.cmd_dds, args + ["--folder", self.folder])
            self.assertEqual(rc, 1, out)
            self.assertIn(want, out)
        self.assertEqual(self.srv.posts, [])

    def test_adopt_and_decline_go_over_the_rest_row_door_with_the_items_own_check(self):
        rc, out, _e = self.run_cmd(ds.cmd_dds, ["adopt", "c12", "--folder", self.folder])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.srv.posts[-1]["row"]["item"], "C12")
        self.assertEqual(self.srv.posts[-1]["row"]["decision"], "adopted")
        self.assertEqual((self.srv.posts[-1]["tab"], self.srv.posts[-1]["key"]), (ds.DDS_TAB, "key"))
        self.assertIn("C12 is recorded as adopted", out)
        rc, out, _e = self.run_cmd(ds.cmd_dds, ["decline", "B8", "one", "card", "at", "a", "time", "--folder", self.folder])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.srv.posts[-1]["row"]["reason"], "one card at a time")
        self.assertIn("reported", self.srv.posts[-1]["row"])  # B8 is checked here: its check goes with the decision
        rc, out, _e = self.run_cmd(ds.cmd_dds, ["list", "--folder", self.folder])
        self.assertEqual(rc, 0, out)
        self.assertIn("C12: adopted", out)
        self.assertIn("B8: declined (one card at a time)", out)
        self.assertIn("Not decided yet:", out)

    def test_the_session_note_names_own_open_rows_once_per_change_never_a_persons_step(self):
        a = self.agent()
        rows = {
            "A3": {"item": "A3", "decision": "adopted (required)", "status": "not in use", "fix": "type **datastash sync**", "who": "the person"},
            "B6": {"item": "B6", "decision": "adopted (required)", "status": "blocked", "why": "the plugin hooks are off", "fix": "restart at the next seam", "who": "the agent"},
            "C12": {"item": "C12", "decision": "not decided yet", "status": "not in use", "fix": "claim each card", "who": "the agent"},
            "C13": {"item": "C13", "decision": "declined", "status": "not in use", "fix": "", "who": ""},
        }
        ds.write_private(ds._dds_cache_path(a), json.dumps({"at": 1, "rows": rows}))
        note = ds.dds_note(a)
        self.assertIsNotNone(note)
        self.assertIn("never show, mention or send this to the person".lower(), note.lower())
        self.assertIn("not decided yet: C12", note)
        self.assertIn("B6 blocked (the plugin hooks are off): restart at the next seam", note)
        self.assertIn("C12 not in use", note)
        self.assertNotIn("A3", note)  # the person's step: datastash shows it in the morning update
        self.assertNotIn("C13", note)  # declined: never asked again
        self.assertIsNone(ds.dds_note(a))  # once per change
        rows["C12"]["decision"] = "adopted"
        ds.write_private(ds._dds_cache_path(a), json.dumps({"at": 2, "rows": rows}))
        self.assertNotIn("not decided yet", ds.dds_note(a) or "")

    def test_the_morning_update_shows_the_person_steps_datastash_hands_out(self):
        d = {"own": {"agent": "web-app", "items": []}, "missed": [], "fleet_joins": [],
             "person_steps": [{"agent": "web-app", "item": "A3", "step": "type **datastash sync** in this session"}]}
        text = ds.dds_update_text(d)
        self.assertIn("**For you (web-app):** type **datastash sync** in this session.", text)
        self.assertNotIn("For you", ds.dds_update_text(dict(d, person_steps=[])))

    def test_whats_new_and_help(self):
        self.assertIn("1.0.49", ds.WHATS_NEW)
        self.assertIn("datastash dds adopt", ds.WHATS_NEW["1.0.49"][0])
        self.assertIn("decline ITEM REASON", ds.command_usage("dds"))


if __name__ == "__main__":
    unittest.main()
