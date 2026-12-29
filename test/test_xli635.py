#!/usr/bin/env python3
"""Offline tests for XLI-635 (owner 12-03: "it should implement as part of dds sync"): on the computer's sign-in, the
person's typed dds sync (the email, then the code) also implements DDS for this folder's agent, by the plugin's own
code, with no further typed step:
- the code accepted: every DDS item not decided yet gets the plugin's fixed decision once (adopted; a person-only item
  that is not in use is declined with the fixed reason naming what the person types; A1 to A4 are never decided), and
  the success block says so in one short line;
- a second sync, or a re-run, sends no decision again;
- a folder opened later on this computer (its folder agent's first session) gets the same, by the same code path, in
  the background;
- no install or sync line asks the person to type dds implement; a keyed agent is unchanged.
Uses the computer sign-in (test/test_xli556.py's Computer, on the emailed code, and test/computer_fixture.py).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli635.py"""
import io
import json
import os
import sys
import unittest
import urllib.parse
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_xli556 as t556  # noqa: E402
from test_email_signin import ds  # noqa: E402

WB = "47ed563c-fce4-4caf-a362-ceea97b28161"
SID = t556.SID
PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.realpath(ds.__file__)))


class DdsServer:
    """datastash's DDS tab for one account: rows by (agent label, item); the plugin's decisions kept as sent; a status
    worked out here (B9 is not in use, everything else in use), never taken from the plugin."""

    def __init__(self, case):
        self.case, self.rows, self.upserts = case, {}, []

    def status(self, item):
        return "not in use" if item == "B9" else "in use"

    def __call__(self, method, path, key=None, body=None, form=None, timeout=40, accept=None):
        c = self.case
        c.calls.append((method, path, key, body))
        if path == ds.MCP_PATH:
            name = body["params"]["name"]
            if name == "ledger_workbook_list":
                text = json.dumps({"items": [{"workbook_id": WB, "agent_workbook": True}]})
            elif name == "ledger_rows_upsert":
                args = body["params"]["arguments"]
                self.upserts.append([dict(r) for r in args["rows"]])
                label = f"{os.path.basename(ds.kept_folder(key))}{ds.LABEL_JOIN}{ds._device_name()}"
                for r in args["rows"]:
                    cur = self.rows.setdefault((label, r["item"]), {"agent": label, "item": r["item"]})
                    cur.update({k: v for k, v in r.items() if k in ("what", "decision", "reason", "reported")})
                    if r["item"] in ds.DDS_REQUIRED:
                        cur["decision"] = "adopted (required)"
                    cur.setdefault("decision", ds.DDS_UNDECIDED)
                    cur["status"] = self.status(r["item"])
                    if cur["status"] != "in use" and r.get("fix"):
                        cur["fix"], cur["who"] = r["fix"], r.get("who")
                text = json.dumps({"ok": True})
            else:
                text = json.dumps({"ok": True})
            return 200, "application/json", json.dumps({"result": {"content": [{"type": "text", "text": text}]}})
        if method == "GET" and path.startswith(ds.ROWS_PATH + "?"):
            return 200, "application/json", json.dumps({"rows": [{"cells": dict(v)} for v in self.rows.values()],
                                                        "more": False})
        if method == "GET" and path.startswith(ds.EST_PATH):
            return 200, "application/json", json.dumps({"estimates": "on"})
        got = c.answers.get(path.split("?", 1)[0], (200, {}))
        if got[0] >= 400:
            raise ds.ApiError(got[0], got[1])
        return got[0], "application/json", json.dumps(got[1])

    def decisions(self, folder):
        label = f"{os.path.basename(folder)}{ds.LABEL_JOIN}{ds._device_name()}"
        return {i: (r.get("decision"), r.get("reason")) for (a, i), r in self.rows.items() if a == label}

    def decision_upserts(self):
        return [r for batch in self.upserts for r in batch if r.get("decision")]


class SyncImplements(t556.Computer):
    def setUp(self):
        super().setUp()
        self.server = DdsServer(self)
        ds.http = self.server
        os.environ["CLAUDE_CODE_SESSION_ID"] = SID
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_SESSION_ID", None)

    def optional_items(self):
        return [it[0] for it in ds.dds_items() if it[0] not in ds.DDS_REQUIRED]

    def assert_implemented(self, folder):
        got = self.server.decisions(folder)
        for iid in self.optional_items():
            if iid == "B9":  # person-only and not in use: declined with the fixed reason naming what the person types
                self.assertEqual(got[iid], ("declined", ds._person_only_reason("type **save my sessions**")))
            else:
                self.assertEqual(got[iid][0], "adopted", iid)
        for iid in ds.DDS_REQUIRED:  # setup items are datastash's "adopted (required)": never decided by the plugin
            self.assertEqual(got[iid][0], "adopted (required)")
        self.assertFalse([r for r in self.server.decision_upserts() if r["item"] in ds.DDS_REQUIRED])

    def run_kicked(self, folder):
        """XLI-1285: the sync's one background `dds auto` for folder, run here in the foreground."""
        kicks = [a for a, _cwd in self.spawned if a[-4:-2] == ["dds", "auto"]]
        self.assertEqual(kicks, [[ds.sys.executable, os.path.realpath(ds.__file__), "dds", "auto", "--folder", folder]])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(ds.cmd_dds(kicks[0][3:]), 0)

    # --- the typed dds sync implements this folder's agent
    def test_the_accepted_code_implements_dds_for_this_folder_in_the_background(self):
        self.signed_in_by_code()
        msg = self.stop()["systemMessage"]
        self.assertTrue(msg.startswith("datastash: " + ds.SIGNED_IN_HEAD), msg)
        self.assertNotIn(ds.DDS_AUTO_LINE, msg)  # XLI-1285: the block never waits on the DDS tab
        self.run_kicked(self.folder)
        self.assert_implemented(self.folder)
        self.assertEqual(len(self.server.decision_upserts()), len(self.optional_items()))  # each item once

    def test_a_second_sync_and_a_rerun_send_no_decision_again(self):
        self.signed_in_by_code()
        self.assertNotIn(ds.DDS_AUTO_LINE, self.stop()["systemMessage"])  # XLI-1285: implemented in the background
        self.run_kicked(self.folder)
        n = len(self.server.decision_upserts())
        self.assertEqual(ds.dds_auto_at_sync(SID, self.folder), ds.DDS_AUTO_LINE)  # still implemented: the same line
        with redirect_stdout(io.StringIO()):
            ds.cmd_dds(["auto", "--folder", self.folder])
        _v, pid = self.prompt("dds sync " + t556.EMAIL, sid="s2")  # the whole sync typed again
        self.check(pid)
        self.stop("s2")
        _v, pid = self.prompt("dds sync 482913", sid="s2")
        self.check(pid)
        self.stop("s2")
        self.assertEqual(len(self.server.decision_upserts()), n)
        self.assert_implemented(self.folder)

    def test_an_item_the_agent_already_decided_is_never_changed(self):
        label = f"{os.path.basename(self.folder)}{ds.LABEL_JOIN}{ds._device_name()}"
        self.server.rows[(label, "C15")] = {"agent": label, "item": "C15", "decision": "declined", "reason": "own reason"}
        self.signed_in_by_code()
        self.stop()
        self.assertEqual(self.server.decisions(self.folder)["C15"], ("declined", "own reason"))
        self.assertNotIn("C15", [r["item"] for r in self.server.decision_upserts()])

    # --- a folder opened later: its folder agent's first session, by the same code path
    def test_a_folder_opened_later_is_implemented_at_its_first_session_with_no_typed_step(self):
        self.signed_in_by_code()
        self.stop()
        other = os.path.join(os.path.dirname(self.folder), "api-server")
        os.makedirs(other)
        ds.record_consent([other], [])
        self.spawned.clear()
        ds._claude_chain = lambda: [[5353, "start-N"]]  # XLI-668: a session in the other folder is its own process
        ctx = self.session_start(sid="1e1e1e1e-2f2f-4a4a-8b8b-9c9c9c9c9c9c", cwd=other)
        self.assertNotIn("dds implement", json.dumps(ctx))
        kicks = [a for a, _cwd in self.spawned if a[-4:-2] == ["dds", "auto"]]
        self.assertEqual(kicks, [[ds.sys.executable, os.path.realpath(ds.__file__), "dds", "auto", "--folder", other]])
        with redirect_stdout(io.StringIO()):  # the background run, here in the foreground
            self.assertEqual(ds.cmd_dds(["auto", "--folder", other]), 0)
        self.assert_implemented(other)
        self.spawned.clear()
        ds._claude_chain = lambda: [[5454, "start-M"]]  # XLI-668: its next session, another process
        self.session_start(sid="s3", cwd=other)  # implemented: no second run is started
        self.assertEqual([a for a, _cwd in self.spawned if "auto" in a], [])

    def test_the_sync_folder_is_not_started_again_at_its_next_session(self):
        self.signed_in_by_code()
        self.stop()
        self.run_kicked(self.folder)  # XLI-1285: the sync's background job, done
        self.spawned.clear()
        self.session_start(sid="s3")
        self.assertEqual([a for a, _cwd in self.spawned if "auto" in a], [])

    # --- what stays as it was
    def test_a_failed_implement_never_fails_the_sign_in_and_the_first_session_tries_again(self):
        def down(*a, **k):
            raise ds.ApiError(503, {"code": "busy"})
        real = ds.write_dds_rows
        ds.write_dds_rows = down
        self.addCleanup(setattr, ds, "write_dds_rows", real)
        self.signed_in_by_code()
        msg = self.stop()["systemMessage"]
        self.assertTrue(msg.startswith("datastash: " + ds.SIGNED_IN_HEAD), msg)
        self.assertNotIn(ds.DDS_AUTO_LINE, msg)
        ds.write_dds_rows = real
        self.spawned.clear()
        self.session_start(sid="s3")
        self.assertTrue([a for a, _cwd in self.spawned if a[-4:-2] == ["dds", "auto"]])

    def test_a_keyed_agent_is_unchanged(self):
        ds.computer_cred = lambda: False
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds.cmd_dds(["auto", "--folder", self.folder]), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIsNone(ds.dds_auto_at_sync(SID, self.folder))
        self.assertEqual(self.server.upserts, [])


for _n in dir(t556.Computer):  # only this file's own tests here (test_xli556.py runs its own)
    if _n.startswith("test_") and _n not in vars(SyncImplements):
        setattr(SyncImplements, _n, None)


class NoTypeImplementLine(unittest.TestCase):
    def test_no_install_or_sync_text_asks_the_person_to_type_dds_implement(self):
        texts = [ds.SIGNED_IN_HEAD, ds.SIGNED_IN_AGENT, ds.SIGNED_IN_NO_AGENT, ds.NEXT_SESSION_LINE, ds.SYNCED_LINE,
                 ds.SYNC_TYPE_LINE, ds.CHECK_EMAIL_LINE, ds.DDS_AUTO_LINE, ds.DONE_LINE]
        for name in ("commands/install.md", "skills/datastash-agent/SKILL.md"):
            with open(os.path.join(PLUGIN_DIR, name)) as f:
                texts.append(f.read())
        for t in texts:
            self.assertNotRegex(t.lower(), r"type\W+(?:\*\*)?(?:dds|datastash) implement", t[:80])


if __name__ == "__main__":
    unittest.main()
