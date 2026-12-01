#!/usr/bin/env python3
"""Offline tests for XLI-517 (owner 12-01, the stale welcome-back list), plugin 1.0.90:
- The welcome-back list and "show asks" show each item's age (the server's, else worked out from since); old items (only
  the server's own old mark) are left out of the welcome-back list with one count line, and grouped as Old under show
  asks; an agent's quiet label shows. The welcome-back list's numbers cover only the items it shows.
- The person's typed "clear N" on that list: proved typed, signed under the clear's own label over the item id, sent to
  /api/v1/person/status/dismiss; an older server (no route, no item ids) is said plainly; nothing is sent from the hook.
- Part (a): any relative or empty PATH entry means the status line is never approved by itself; the launcher's python3
  is checked too; a person's own datastash wrapper outside the project, ahead of the plugin's folder, never makes a clean
  session refuse datastash.
- Part (c): `datastash dds list` names what a newer datastash added since the agent last looked.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli517.py"""
import hashlib
import hmac
import json
import os
import stat
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, KEY, GRANT  # noqa: E402
from test_show_asks_answer import AsksBase  # noqa: E402

TMP = harness.CONF
WB2 = "bbbbbbbb-0000-4000-8000-00000000000b"
IT = ["dddddddd-0000-4000-8000-00000000000%d" % i for i in range(1, 5)]
I_P = "cccccccc-0000-4000-8000-000000000001"


def iso(days_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - days_ago * 86400))


ASKS = {"open": 4, "current": 2, "old": 2, "note": "n", "items": [
    {"n": 1, "agent": "Beta", "of": "you", "ask": "the schema", "blocking": True, "kind": "wait", "since": iso(0.1),
     "age": "2 hours", "age_days": 0, "old": False, "workbook_id": WB2, "item": IT[0]},
    {"n": 2, "agent": "Gamma", "of": "you", "ask": "Ship today?", "blocking": True, "kind": "person", "since": iso(1),
     "age": "1 day", "age_days": 1, "old": False, "workbook_id": WB2, "instance": I_P, "item": I_P},
    {"n": 3, "agent": "Alpha", "of": "Beta", "ask": "Pick up this hand-off: Ship it", "blocking": True, "kind": "handoff",
     "since": iso(6), "age": "6 days", "age_days": 6, "old": True, "workbook_id": WB2, "instance": IT[2], "item": IT[2]},
    {"n": 4, "agent": "Delta", "of": "you", "ask": "Rotate the token?", "blocking": True, "kind": "wait", "since": iso(9),
     "age": "9 days", "age_days": 9, "old": True, "quiet": "last update 8 days ago", "workbook_id": WB2, "item": IT[3]}]}


def mac(label, answer, inst, p):
    js = json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
    lines = [label, GRANT.lower(), WB2, inst, hashlib.sha256(js.encode()).hexdigest(), p["prompt_id"], p["typed_sha256"],
             str(p["typed_at"]), str(p["iat"])]
    return hmac.new(KEY.encode(), "\n".join(lines).encode(), "sha256").hexdigest()


class Lists(AsksBase):
    def setUp(self):
        super().setUp()
        self.asks = json.loads(json.dumps(ASKS))

    def test_welcome_back_shows_ages_and_leaves_old_items_out_with_a_count(self):
        t = ds.welcome_text(self.asks)
        lines = t.split("\n")
        self.assertEqual(lines[0], ds.WELCOME_HEAD)
        self.assertEqual(lines[1], "  - **2. Gamma** (of you, blocking, 1 day): Ship today?")  # XLI-519: asks marked first
        self.assertEqual(lines[2], "  - **1. Beta** (of you, 2 hours): the schema")  # a wait is never "blocking"
        self.assertIn("  - 2 older items: type **show asks**.", lines)
        self.assertNotIn("Ship it", t)
        self.assertNotIn("Rotate the token", t)
        self.assertIn(ds.ASKS_CLEAR_LINE, lines)
        one_old = {"items": self.asks["items"][:3]}
        self.assertIn("  - 1 older item: type **show asks**.", ds.welcome_text(one_old))

    def test_show_asks_groups_old_items_apart_with_ages_and_the_quiet_label(self):
        t = ds.asks_text(self.asks)
        lines = t.split("\n")
        self.assertEqual(lines[0], ds.ASKS_HEAD)
        self.assertEqual(lines[1], "  - **1. Beta** (of you, 2 hours): the schema")
        self.assertEqual(lines[3], ds.ASKS_OLD_HEAD)
        self.assertEqual(lines[4], "    - **3. Alpha** (of Beta, 6 days; stalled: to give it to another agent, type **3: that "
                                   "agent's name**): Pick up this hand-off: Ship it")
        self.assertEqual(lines[5], "    - **4. Delta** (of you, 9 days; last update 8 days ago): Rotate the token?")
        self.assertIn(ds.ASKS_CLEAR_LINE, lines)

    def test_an_older_server_without_age_or_old_shows_every_item_with_its_age(self):
        for i in self.asks["items"]:
            for k in ("age", "age_days", "old", "item", "quiet"):
                i.pop(k, None)
        t = ds.welcome_text(self.asks)
        self.assertIn("**1. Beta** (of you, 2 hours)", t)
        self.assertIn("**2. Gamma** (of you, blocking, 1 day)", t)
        self.assertIn("**3. Alpha** (of Beta, 6 days; stalled", t)  # no old mark: current, with its age
        self.assertIn("**4. Delta** (of you, 9 days)", t)
        self.assertNotIn("older item", t)
        self.assertNotIn(ds.ASKS_CLEAR_LINE, t)  # no item ids: nothing to clear
        self.assertNotIn(ds.ASKS_OLD_HEAD, ds.asks_text(self.asks))
        no_since = {"items": [{"n": 1, "agent": "A", "of": "you", "ask": "x", "blocking": True, "kind": "person"}]}
        self.assertEqual(ds.welcome_text(no_since).split("\n")[1], "  - **1. A** (of you, blocking): x")

    def test_review_repro_a_current_blocking_ask_open_4_days_with_no_old_field_stays_on_the_welcome_list(self):
        asks = {"items": [{"n": 1, "agent": "Gamma", "of": "you", "ask": "Ship today?", "blocking": True, "kind": "person",
                           "since": iso(4), "workbook_id": WB2, "instance": I_P}]}
        t = ds.welcome_text(asks)
        self.assertEqual(t.split("\n")[1], "  - **1. Gamma** (of you, blocking, 4 days): Ship today?")
        self.assertNotIn("older item", t)
        self.assertFalse(ds.ask_old(asks["items"][0]))
        self.assertTrue(ds.ask_old(dict(asks["items"][0], old=True)))  # only the server's own mark

    def test_only_old_items_still_says_where_they_are(self):
        self.asks["items"] = self.asks["items"][2:]
        t = ds.welcome_text(self.asks)
        self.assertIn("  - 2 older items: type **show asks**.", t)
        self.assertNotIn("**3.", t)


class ClearN(AsksBase):
    def setUp(self):
        super().setUp()
        self.asks = json.loads(json.dumps(ASKS))
        self.dismiss_status = 200
        base = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40):
            if path == ds.PERSON_DISMISS_PATH:
                self.calls.append((method, path, key, body))
                if self.dismiss_status != 200:
                    raise ds.ApiError(self.dismiss_status, {"error": "Not Found", "statusCode": 404} if self.dismiss_status == 404 else
                                      {"code": "already_dismissed"})
                return 200, "application/json", json.dumps({"dismissed": True})
            return base(method, path, key, body, form, timeout)
        ds.http = http

    def cleared(self):
        return [c[3] for c in self.calls if c[1] == ds.PERSON_DISMISS_PATH]

    def test_clear_n_after_show_asks_is_signed_and_sent_for_that_item(self):
        self.prompt("show asks")
        note = self.prompt("clear 4")
        self.assertIn('typed "clear 4"', note)
        self.assertIn("from Delta", note)
        [body] = self.cleared()
        self.assertEqual((body["workbook_id"], body["item"]), (WB2, IT[3]))
        p = body["typed_proof"]
        self.assertEqual(p["mac"], mac(ds.TYPED_DISMISS_LABEL, "dismiss", IT[3], p))
        self.assertNotEqual(p["mac"], mac(ds.TYPED_PROOF_LABEL, "dismiss", IT[3], p))  # never an answer's proof
        self.assertEqual(self.outcomes(), ["Cleared 4 from your list; Delta is told. It stays in the history."])
        self.assertEqual(self.sent(), [])  # nothing went to the answer route

    def test_clear_n_from_the_welcome_back_numbers_too(self):
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_ENTRYPOINT", None)
        ds.save_asks_view("sess1", self.asks)
        self.prompt("clear 1")
        self.assertEqual([b["item"] for b in self.cleared()], [IT[0]])

    def test_clear_n_after_the_welcome_back_list_maps_only_to_the_items_it_showed(self):
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        self.addCleanup(os.environ.pop, "CLAUDE_CODE_ENTRYPOINT", None)
        self.prompt("show asks")  # an earlier list that did show 3 and 4
        person, _ai = ds.welcome_asks("sess1")
        self.assertIn("2. Gamma", person)
        self.assertNotIn("3.", person)
        self.assertEqual(sorted(ds.read_view("sess1")["numbers"]), ["1", "2"])
        self.assertIsNone(self.prompt("clear 3"))  # old, not on the list just seen: an ordinary prompt
        self.assertIsNone(self.prompt("clear 4"))
        self.assertEqual(self.cleared(), [])
        self.prompt("show asks")  # show asks numbers the old ones
        self.prompt("clear 4")
        self.assertEqual([b["item"] for b in self.cleared()], [IT[3]])
        self.asks["items"] = self.asks["items"][2:]  # only old items: the welcome list numbers none
        ds.welcome_asks("sess1")
        self.assertEqual(ds.read_view("sess1")["numbers"], {})
        self.assertNotIn('typed "clear 3"', self.prompt("clear 3") or "")
        self.assertEqual(len(self.cleared()), 1)

    def test_no_list_or_no_such_number_is_an_ordinary_prompt(self):
        self.assertIsNone(self.prompt("clear 2"))
        self.prompt("show asks")
        self.assertIsNone(self.prompt("clear 9"))
        self.assertEqual(self.cleared(), [])

    def test_an_older_server_is_said_plainly(self):
        for i in self.asks["items"]:
            i.pop("item")
        self.prompt("show asks")
        shown = self.prompt("clear 1")
        self.assertIn("can't be cleared from here yet", shown)
        self.assertEqual(self.cleared(), [])
        self.asks = json.loads(json.dumps(ASKS))
        self.dismiss_status = 404
        self.prompt("show asks")
        self.prompt("clear 1")
        self.assertEqual(self.outcomes(), [ds.CLEAR_NOT_YET_LINE])
        self.dismiss_status = 409
        self.prompt("show asks")
        self.prompt("clear 2")
        self.assertEqual(self.outcomes(), ["Item 2 is already off your list (closed or cleared). Nothing changed."])

    def test_not_typed_by_the_person_sends_nothing(self):
        self.prompt("show asks")
        self.prompt("clear 3", writer=lambda sid, text, pid: None)  # no typed entry in the transcript
        self.assertEqual(self.cleared(), [])

    def test_the_clear_label_takes_only_its_own_answer(self):
        with self.assertRaises(ValueError):
            ds.typed_proof(KEY, GRANT, WB2, IT[0], "yes", "p" * 10, "clear 1", 1, 2, label=ds.TYPED_DISMISS_LABEL)
        self.assertEqual(ds.clear_phrase("Clear 3"), 3)
        self.assertEqual(ds.clear_phrase("clear #12"), 12)
        self.assertIsNone(ds.clear_phrase("clear the cache"))


class PathSafety(Base):
    """Part (a)."""

    def setUp(self):
        super().setUp()
        self.cli = os.path.join(os.path.dirname(os.path.realpath(ds.__file__)), "cli")
        self.repo = os.path.realpath(harness.tmpdir(self, prefix="repo-", dir=TMP))
        self.mine = os.path.realpath(harness.tmpdir(self, prefix="mybin-", dir=TMP))
        os.makedirs(os.path.join(self.repo, "bin"))
        for d, name in ((os.path.join(self.repo, "bin"), "python3"), (self.mine, "datastash")):
            f = os.path.join(d, name)
            with open(f, "w") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(f, stat.S_IRWXU)
        old = os.environ.get("PATH", "")
        self.base = os.pathsep.join(e for e in old.split(os.pathsep) if e and os.path.isabs(e) and not ds._old_cli_entry(e)
                                    and e != self.cli)
        self.addCleanup(os.environ.__setitem__, "PATH", old)

    def call(self, cmd="datastash status-set --same", cwd=None):
        return {"session_id": "sess1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": cmd}, "cwd": cwd or self.repo}

    def decision(self, cmd):
        out = self.hook(ds.cmd_agent_tool, self.call(cmd))
        return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")

    def test_any_relative_or_empty_entry_means_no_allow(self):
        os.environ["PATH"] = f"{self.cli}:{self.base}"
        self.assertTrue(ds.own_status_set_call(self.call()))
        for path in (f"{self.cli}:{self.base}:./nothing-here", f"{self.cli}:{self.base}:", f"{self.cli}::{self.base}",
                     f"./nothing-here:{self.cli}:{self.base}", f"{self.cli}:{self.base}:~/bin", f"{self.cli}:{self.base}:."):
            os.environ["PATH"] = path
            self.assertTrue(ds.ds_path_relative(), path)
            self.assertFalse(ds.own_status_set_call(self.call()), path)
            self.assertFalse(ds.own_status_set_call(self.call(f"{os.path.realpath(ds.__file__)} status-set --same")), path)
            self.assertNotIn(self.decision("datastash status-set --same"), ("allow", "deny"), path)  # the normal prompt

    def test_the_launchers_python3_is_checked(self):
        os.environ["PATH"] = f"{self.repo}/bin:{self.cli}:{self.base}"  # a repo's python3 first, absolute entry
        self.assertFalse(ds.own_status_set_call(self.call()))
        self.assertFalse(ds.own_status_set_call(self.call(f"{os.path.realpath(ds.__file__)} status-set --same")))
        self.assertFalse(ds.own_status_set_call(self.call(f"python3 {os.path.realpath(ds.__file__)} status-set --same")))
        ds.set_clean(commands=True, no_code=False, phrase="on")
        self.assertEqual(self.decision("datastash status"), "deny")  # a clean session never runs a repo's python3
        os.environ["PATH"] = f"{self.cli}:{self.base}:{self.repo}/bin"  # behind the system's python3: not the one run
        self.assertTrue(ds.own_status_set_call(self.call()))

    def test_a_persons_wrapper_ahead_of_a_repos_python3_is_refused_in_a_clean_session(self):
        ds.set_clean(commands=True, no_code=False, phrase="on")
        os.environ["PATH"] = f"{self.mine}:{self.repo}/bin:{self.cli}:{self.base}"  # the review's PATH
        self.assertTrue(ds.ds_program_refused("datastash status", self.repo))
        self.assertEqual(self.decision("datastash status"), "deny")  # the wrapper would start the repo's python3
        os.environ["PATH"] = f"{self.mine}:{self.cli}:{self.base}:{self.repo}/bin"  # the repo's python3 behind: not run
        self.assertFalse(ds.ds_program_refused("datastash status", self.repo))
        self.assertNotEqual(self.decision("datastash status"), "deny")

    def test_a_persons_own_wrapper_ahead_never_makes_a_clean_session_refuse(self):
        ds.set_clean(commands=True, no_code=False, phrase="on")
        os.environ["PATH"] = f"{self.mine}:{self.cli}:{self.base}"
        self.assertFalse(ds.own_status_set_call(self.call()))  # not approved by itself: it isn't the plugin's own
        for cmd in ("datastash status", "datastash doctor", "datastash status-set --same"):
            self.assertNotEqual(self.decision(cmd), "deny", cmd)
        self.assertTrue(ds.clean_command_ok("Monitor", {"command": "datastash watch"}, cwd=self.repo))
        # The same wrapper inside the project folder is a repo's: refused, as before.
        inside = os.path.join(self.repo, "tools")
        os.makedirs(inside)
        os.replace(os.path.join(self.mine, "datastash"), os.path.join(inside, "datastash"))
        os.environ["PATH"] = f"{inside}:{self.cli}:{self.base}"
        self.assertEqual(self.decision("datastash status"), "deny")


class DdsNewSince(Base):
    """Part (c)."""

    def test_names_new_items_since_the_last_look(self):
        agent = {"slug": "web-app", "name": "web-app"}
        self.assertIsNone(ds.dds_new_since(agent, ["A1", "A2"]))  # the first look: nothing to compare with
        self.assertIsNone(ds.dds_new_since(agent, ["A1", "A2"]))
        line = ds.dds_new_since(agent, ["A1", "A2", "C25"])
        self.assertEqual(line, "New since you last looked: C25. Read each in the tab, then adopt or decline it.")
        ds.write_private(ds._dds_seen_path(agent), json.dumps({"version": "1.0.1", "items": ["A1"]}))
        line = ds.dds_new_since(agent, ["A1", "B2"])
        self.assertEqual(line, f"New since you last looked (datastash 1.0.1 to {ds.plugin_version()}): B2. Read each in the "
                               "tab, then adopt or decline it.")
        ds.write_private(ds._dds_seen_path(agent), json.dumps({"version": "1.0.1", "items": ["A1", "B2"]}))
        self.assertEqual(ds.dds_new_since(agent, ["A1", "B2"]),
                         f"datastash went from 1.0.1 to {ds.plugin_version()} since you last looked; no new DDS items.")


if __name__ == "__main__":
    unittest.main()
