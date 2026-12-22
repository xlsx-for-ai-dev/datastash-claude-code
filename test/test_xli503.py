#!/usr/bin/env python3
"""Offline tests for XLI-503 (plugin 1.0.69, owner 11-29): the person's typed "datastash implement" (or "dds implement",
case-insensitive, the whole line) sends the agent to the "DDS implementation" tab to decide every item it has not
decided yet.
- The phrase is recognised only as the whole line, in either form and any case.
- Typed by the person: the prompt hook's note names this agent's own open items and the three steps; the checker (the
  same one as "datastash sync") opens ONE `datastash dds implement` run for this session and agent, which lists each
  undecided item with how to do it; each decision goes in its own row; `datastash dds summary` gives the person's short
  lines (adopted, declined, only you can do), bold where the person types.
- Not typed by the person (piped `claude -p`, a made-up hook input, the agent running the command itself, a line with no
  person origin): nothing opens; the run and the summary say the one refusal line.
- No agent in the folder: the install line. Nothing undecided: one line.
No network, no key; a throwaway HOME (test/harness.py). Run: python3 -I test/test_xli503.py"""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import Base, ds  # noqa: E402
from test_xli447 import Server  # noqa: E402
from computer_fixture import MovedOnComputer  # noqa: E402  (XLI-584: the computer sign-in fixture)



def stand_in_login(test):
    """XLI-1269: the typed grant is signed with the login's answer key; a stand-in login when the test has none."""
    real = ds.read_answer_key
    fake = ("dsak_" + "k" * 43, "0b0c0d0e-1111-4222-8333-944445555666")
    p = mock.patch.object(ds, "read_answer_key", lambda: real() or fake)
    p.start()
    test.addCleanup(p.stop)


class TabServer(Server):
    """The fake DDS tab, with the server's rule that setup items A1 to A4 read "adopted (required)"."""
    def put(self, name, r):
        super().put(name, r)
        if r["item"] in ds.DDS_REQUIRED:
            self.rows[f"{name} · {r['item']}"]["decision"] = "adopted (required)"


def cc(*flags):
    return {"name": "claude", "bundle": "", "flags": list(flags), "headless": ds._headless(list(flags))}


SHELL = {"name": "bash", "bundle": "", "flags": ["-c"], "headless": False}
# XLI-1269: the captured shape: Claude Code is the hook's own parent (no shell between)
TERMINAL = [cc("--model"), {"name": "tmux", "bundle": "", "flags": [], "headless": False}]  # the person's terminal
PRINT = [cc("-p", "--model"), SHELL, cc("--model")]  # `claude -p` (here started by another session's tool call)


class Headless(unittest.TestCase):
    def test_the_nearest_claude_code_started_headless(self):
        for flags in (["-p"], ["--print"], ["-dp"], ["--print=x"], ["--model", "-p"]):
            self.assertTrue(ds.headless_host_seen([SHELL, cc(*flags)]), flags)
        self.assertTrue(ds.headless_host_seen(PRINT))

    def test_an_interactive_or_unread_chain_is_not_seen(self):
        for chain in (TERMINAL, [SHELL, cc()], [SHELL, cc("--model"), SHELL, cc("-p")], [SHELL], [], None):
            with mock.patch.object(ds, "process_chain", lambda: chain):
                self.assertFalse(ds.headless_host_seen(), chain)


class Parse(unittest.TestCase):
    def test_both_forms_any_case_whole_line(self):
        for t in ("datastash implement", "dds implement", "DDS Implement", "Datastash IMPLEMENT.", "  dds implement  ",
                  "dds  implement!"):
            self.assertEqual(ds.onboard_phrase(t), "implement", t)

    def test_anything_else_is_not_the_phrase(self):
        for t in ("please datastash implement", "datastash implement now", "datastash implementation", "implement",
                  "dds implements", "datastash dds implement", "datastash implement\nmore", "ddsimplement",
                  "datastash sync"):
            self.assertNotEqual(ds.onboard_phrase(t), "implement", t)


class Implement(MovedOnComputer, Base):
    ON_COMPUTER = (  # XLI-584: on the computer sign-in fixture
        "test_a_fresh_agent_note_names_every_item",
        "test_a_line_with_no_person_origin_is_refused",
        "test_a_made_up_hook_input_is_refused",
        "test_a_piped_claude_p_line_is_refused",
        "test_a_typed_line_for_another_session_never_opens_this_one",
        "test_an_sdk_line_is_refused",
        "test_claude_p_is_answered_by_the_hook_itself_and_starts_nothing",
        "test_nothing_undecided_is_one_line",
        "test_the_agent_running_the_command_itself_is_refused",
        "test_the_grant_names_the_agent",
        "test_the_implement_run_gives_b9_its_default_and_the_never_undecided_rule",
        "test_the_phrase_inside_other_words_opens_nothing",
        "test_the_run_opens_once",
    )
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_the_default_decline_reads_plainly_in_the_summary",
        "test_the_person_only_steps_are_listed_with_what_to_type",
        "test_the_whole_flow_every_item_gets_a_decision_row_and_a_summary",
        "test_typed_note_names_this_agents_own_open_items",
    )

    def setUp(self):
        super().setUp()
        stand_in_login(self)
        self.srv = TabServer()
        self.p = [mock.patch.object(ds, "api_json", self.srv.api_json), mock.patch.object(ds, "mcp_tool", self.srv.mcp_tool),
                  mock.patch.object(ds, "VERIFY_WAIT", 0.5), mock.patch.object(ds, "IMPLEMENT_WAIT", 2.0),
                  mock.patch.object(ds, "process_chain", lambda: [dict(c) for c in TERMINAL])]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        super().tearDown()

    def agent(self):
        return ds.agent_for(self.folder)

    def dds(self, *args):
        return self.run_cmd(ds.cmd_dds, list(args) + ["--folder", self.folder])

    def seed(self, rows):
        ds.write_private(ds._dds_cache_path(self.agent()), json.dumps({"at": 1, "rows": rows}))

    # --- typed by the person
    def test_typed_note_names_this_agents_own_open_items(self):
        self.seed({"A1": {"item": "A1", "decision": "adopted (required)"},
                   "C12": {"item": "C12", "decision": "not decided yet"},
                   "C13": {"item": "C13", "decision": "declined", "reason": "solo agent"},
                   "C14": {"item": "C14", "decision": "adopted"}})
        note = self.prompt("datastash implement")
        self.assertTrue(note.startswith(ds.IMPLEMENT_NOTE), note)
        named = note.split("at the last read: ", 1)[1].split(". ", 1)[0].split(", ")
        self.assertIn("C12", named)
        self.assertIn("B8", named)  # no row yet: not decided
        for done in ("A1", "C13", "C14"):
            self.assertNotIn(done, named)
        self.assertIn("datastash --agent web-app dds implement", note)
        self.assertIn("datastash --agent web-app dds summary", note)
        self.assertIn("Never ask the person to fix setup", note)

    def test_a_fresh_agent_note_names_every_item(self):
        note = self.prompt("dds implement")
        named = note.split("at the last read: ", 1)[1].split(". ", 1)[0].split(", ")
        self.assertEqual(named, [it[0] for it in ds.dds_items() if it[0] not in ds.DDS_REQUIRED])

    def test_the_whole_flow_every_item_gets_a_decision_row_and_a_summary(self):
        self.prompt("DDS Implement")
        rc, out, _e = self.dds("implement")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("A1 (", out)  # setup items are adopted (required) by datastash: never undecided
        open_ids = [it[0] for it in ds.dds_items() if it[0] not in ds.DDS_REQUIRED]
        for iid in open_ids:
            self.assertIn(f"  - {iid} (adopt or decline): ", out)
        self.assertIn("How: type **dds time-per-card on** (the agent).", out)
        self.assertIn("datastash --agent web-app dds summary", out)
        for iid in open_ids:
            if iid == "C20":
                rc, o, _e = self.dds("decline", iid, "no", "carveout", "here")
            else:
                rc, o, _e = self.dds("adopt", iid)
            self.assertEqual(rc, 0, o)
        rows = {c["item"]: c for c in self.srv.rows.values()}
        self.assertEqual(sorted(rows), sorted(it[0] for it in ds.dds_items()))
        self.assertFalse([i for i, c in rows.items() if c["decision"] == ds.DDS_UNDECIDED])
        rc, summary, _e = self.dds("summary")
        self.assertEqual(rc, 0, summary)
        lines = summary.strip().split("\n")
        self.assertEqual(lines[0], "**DDS implementation: web-app**")
        self.assertIn("Adopted:", lines)
        self.assertIn("  - Running: B6 wake on messages, B7 heartbeat, B8 time per card, B9 saved chats, B11 offline outbox",
                      lines)
        habits = next(x for x in lines if x.startswith("  - Habits: "))
        self.assertIn("C12 claims, C13 hand-offs", habits)
        self.assertNotIn("C20", habits)
        self.assertIn("Declined:", lines)
        self.assertIn("  - C20 carveout info: no carveout here", lines)
        self.assertNotIn("Not decided yet:", lines)
        for line in lines[1:]:  # short grouped bullets: a group head, or one "ID: line" bullet
            self.assertTrue(line.endswith(":") or line.startswith("  - "), line)
        if "Only you can do:" in lines:  # the person's own steps, with what to type in bold
            i = lines.index("Only you can do:")
            for line in lines[i + 1:]:
                if not line.startswith("  - "):
                    break
                self.assertIn("**", line)

    def test_the_person_only_steps_are_listed_with_what_to_type(self):
        rows = {"A3": {"item": "A3", "decision": "adopted (required)", "status": "not in use", "who": "the person",
                       "fix": "type **datastash sync** in this session"},
                "A4": {"item": "A4", "decision": "adopted (required)", "status": "not in use", "who": "the person",
                       "fix": "sign this computer in to datastash"},
                "B9": {"item": "B9", "decision": "declined", "reason": "x", "status": "not in use", "who": "the person"},
                "C12": {"item": "C12", "decision": "adopted", "status": "not measured"}}
        text = ds.implement_summary_text(self.agent(), rows, ["C12"])
        self.assertEqual(text.split("\n"), [
            "**DDS implementation: web-app**", "Adopted:", "  - Habits: C12 claims", "Only you can do:",
            "  - A3 typed sync: type **dds sync** in this session",
            "  - A4 signed in: type **dds sync you@email.com** on every machine you are using"])

    # --- 1.0.78 (XLI-473): a person-only row that can be declined (B9) always has a clear default decision
    def b9_line(self, row):
        return ds._implement_item_line("B9", row, next(it for it in ds.dds_items() if it[0] == "B9"))

    def test_b9_not_on_defaults_to_the_person_only_decline_with_the_typed_words(self):
        reason = "person-only step, the person turns it on by typing **save my sessions**"
        for row in ({}, {"item": "B9", "decision": "not decided yet"},
                    {"item": "B9", "status": "not in use", "fix": "type **save my sessions**", "who": "the person"},
                    {"item": "B9", "status": "blocked", "why": "x", "who": "the person"},
                    {"item": "B9", "status": "not measured"}):
            line = self.b9_line(row)
            self.assertIn(f'Default: decline it with exactly this reason: "{reason}". Never leave it not decided.', line)
            self.assertNotIn("adopt it", line)

    def test_b9_already_on_defaults_to_adopt(self):
        line = self.b9_line({"item": "B9", "status": "in use"})
        self.assertIn("Default: it is already on (in use), so adopt it. Never leave it not decided.", line)
        self.assertNotIn("decline it", line)

    def test_only_declinable_person_only_rows_get_a_default(self):
        for it in ds.dds_items():
            line = ds._implement_item_line(it[0], {}, it)
            person = ds._fold(it[4]) == "the person"
            self.assertEqual("Default:" in line, person and it[0] not in ds.DDS_REQUIRED, it[0])
        self.assertIn("Default:", self.b9_line({}))

    def test_the_implement_run_gives_b9_its_default_and_the_never_undecided_rule(self):
        self.prompt("datastash implement")
        rc, out, _e = self.dds("implement")
        self.assertEqual(rc, 0, out)
        b9 = next(x for x in out.split("\n") if x.startswith("  - B9 "))
        self.assertIn("How: type **save my sessions** (the person).", b9)
        self.assertIn("Default: ", b9)
        self.assertIn("Every item gets a decision: never leave one not decided", out)
        others = [x for x in out.split("\n") if x.startswith("  - ") and not x.startswith("  - B9 ")]
        self.assertFalse([x for x in others if "Default:" in x])

    def test_the_default_decline_reads_plainly_in_the_summary(self):
        reason = ds._person_only_reason("type **save my sessions**")
        rows = {"B9": {"item": "B9", "decision": "declined", "reason": reason, "status": "not in use",
                       "who": "the person"}}
        self.assertEqual(ds.implement_summary_text(self.agent(), rows, ["B9"]).split("\n"), [
            "**DDS implementation: web-app**", "Declined:",
            "  - B9 saved chats: person-only step, the person turns it on by typing **save my sessions**"])

    def test_nothing_undecided_is_one_line(self):
        for iid in [it[0] for it in ds.dds_items()]:
            self.srv.rows[f"web-app · {iid}"] = {"key": f"web-app · {iid}", "agent": "web-app", "item": iid,
                                                 "decision": "adopted"}
        orig = self.srv.put
        self.srv.put = lambda name, r: (orig(name, r), self.srv.rows[f"{name} · {r['item']}"].update(decision="adopted"))
        self.prompt("datastash implement")
        rc, out, _e = self.dds("implement")
        self.assertEqual((rc, out.strip()), (0, ds.IMPLEMENT_NOTHING_LINE.format(agent="web-app")))

    def test_the_run_opens_once(self):
        self.prompt("datastash implement")
        self.assertEqual(self.dds("implement")[0], 0)
        rc, out, _e = self.dds("implement")
        self.assertEqual((rc, out.strip()), (1, ds.IMPLEMENT_NOT_TYPED_LINE))

    # --- not typed by the person
    def refused(self):
        rc, out, _e = self.dds("implement")
        self.assertEqual((rc, out.strip()), (1, ds.IMPLEMENT_NOT_TYPED_LINE))
        rc, out, _e = self.dds("summary")
        self.assertEqual((rc, out.strip()), (1, ds.IMPLEMENT_NOT_TYPED_LINE))
        self.assertEqual(self.srv.upserts, [])  # nothing was read or written for it

    def test_a_piped_claude_p_line_is_refused(self):
        self.prompt("datastash implement", writer=self.headless)
        self.refused()

    def test_claude_p_is_answered_by_the_hook_itself_and_starts_nothing(self):
        # 1.0.70: the release e2e's `claude -p "datastash implement"`: the model paraphrased the relayed line and could
        # still write decisions in its own turn. Now the hook blocks the prompt: no model turn, the line verbatim.
        n = len(self.spawned)
        with mock.patch.object(ds, "process_chain", lambda: [dict(c) for c in PRINT]):
            for text in ("datastash implement", "DDS Implement"):
                note = self.prompt(text, writer=self.headless)
                self.assertEqual(self.last_hook.get("decision"), "block", self.last_hook)
                self.assertTrue(self.last_hook["hookSpecificOutput"]["suppressOriginalPrompt"])
                self.assertEqual(note, ds._plain_typed(ds.IMPLEMENT_NOT_TYPED_LINE))
                self.assertTrue(note.startswith("Not done: DDS implementation starts only when you type"), note)
                self.assertIn("Nothing changed.", note)
        self.assertEqual([a for a in self.spawned[n:] if "status-verify" in a], [])  # no check started
        self.assertFalse([f for f in os.listdir(ds.STATE) if f.startswith("status-pending-")])
        self.refused()

    def test_an_sdk_line_is_refused(self):
        self.prompt("dds implement", source="sdk")
        self.refused()

    def test_a_line_with_no_person_origin_is_refused(self):
        self.prompt("datastash implement", origin={"kind": "system"})
        self.refused()

    def test_a_made_up_hook_input_is_refused(self):
        self.forged({"session_id": "sess1", "prompt": "datastash implement", "hook_event_name": "UserPromptSubmit",
                     "cwd": self.folder, "prompt_id": "abcdef12-0000-0000-0000-000000000000",
                     "transcript_path": self.transcript("sess1")})
        self.refused()

    def test_the_agent_running_the_command_itself_is_refused(self):
        self.refused()

    def test_a_typed_line_for_another_session_never_opens_this_one(self):
        self.prompt("datastash implement", sid="other")
        self.refused()

    def test_the_grant_names_the_agent(self):
        self.prompt("datastash implement")
        g = ds.read_json(ds._grant_path("implement", "sess1"), {})
        g["typed"]["agent"] = "someone-else"
        ds.write_private(ds._grant_path("implement", "sess1"), json.dumps(g))
        self.refused()

    def test_the_phrase_inside_other_words_opens_nothing(self):
        self.prompt("please datastash implement")
        self.refused()

    # --- no agent here
    def test_no_agent_in_the_folder_is_the_install_line(self):
        other = os.path.realpath(os.path.join(self.folder, "..", "elsewhere-503"))
        os.makedirs(other, exist_ok=True)
        os.environ["CLAUDE_PROJECT_DIR"] = other
        self.session_in(other)  # XLI-669: a session started in that folder
        with mock.patch.object(ds, "_fallback_allowed", lambda p, m: False):
            note = self.hook(ds.cmd_prompt, {"session_id": "sess1", "prompt": "datastash implement",
                                             "hook_event_name": "UserPromptSubmit", "cwd": other,
                                             "prompt_id": "abcdef12-1111-0000-0000-000000000000",
                                             "transcript_path": self.transcript("sess1")})
        ctx = note["hookSpecificOutput"]["additionalContext"]
        self.assertIn("----\n" + ds.IMPLEMENT_NO_AGENT_LINE + "\n----", ctx)
        self.assertEqual(self.spawned, [])  # no check started
        rc, out, _e = self.run_cmd(ds.cmd_dds, ["implement", "--folder", other])
        self.assertEqual((rc, out.strip()), (1, ds.IMPLEMENT_NO_AGENT_LINE))


FA_WB = "47ed563c-fce4-4caf-a362-ceea97b28161"


class FolderTabServer(TabServer):
    """The DDS tab of a folder agent: datastash names its rows by the folder (its agent), never "web-app"."""
    def __init__(self, name):
        super().__init__()
        self.name, self.keys = name, []

    def put(self, _name, r):
        super().put(self.name, r)

    def api_json(self, method, path, key, body=None, timeout=40):
        self.keys.append(key)
        return super().api_json(method, path, key, body, timeout)

    def mcp_tool(self, key, name, args, timeout=60, path=None):
        self.keys.append(key)
        return super().mcp_tool(key, name, args, timeout, path)


class FolderAgentImplement(Base):
    """XLI-556 piece 6d (the 1.0.97 e2e-implement red): on a computer signed in by the computer sign-in, the typed
    "datastash implement" runs as this folder's folder agent (no keyed agent, no key file), also in the session that did
    the sign-in; its first call (the agent workbook) makes the agent when it is not made yet."""
    dds, refused = Implement.dds, Implement.refused

    def setUp(self):
        super().setUp()
        stand_in_login(self)
        self.name = os.path.basename(self.folder)
        self.srv = FolderTabServer(self.name)
        self.wb_calls = []

        def workbook(call):
            self.wb_calls.append(call)
            return FA_WB
        self.p2 = [mock.patch.object(ds, "VERIFY_WAIT", 0.5), mock.patch.object(ds, "IMPLEMENT_WAIT", 2.0),
                   mock.patch.object(ds, "process_chain", lambda: [dict(c) for c in TERMINAL]),
                   mock.patch.object(ds, "computer_cred", lambda: True),
                   mock.patch.object(ds, "computer_workbook", workbook),
                   mock.patch.object(ds, "api_json", self.srv.api_json), mock.patch.object(ds, "mcp_tool", self.srv.mcp_tool),
                   mock.patch.object(ds, "read_key", lambda s: None)]  # no key file on this computer
        for x in self.p2:
            x.start()
        self.assertIsNone(ds.agent_for(self.folder))  # no keyed agent here: the folder agent only

    def tearDown(self):
        for x in self.p2:
            x.stop()
        super().tearDown()

    def agent(self):
        return ds.computer_agent(self.folder)

    def test_the_typed_line_runs_as_the_folder_agent(self):
        note = self.prompt("datastash implement")
        self.assertTrue(note.startswith(ds.IMPLEMENT_NOTE), note)
        self.assertNotIn(ds.IMPLEMENT_NO_AGENT_LINE, note)
        self.assertIn("`datastash dds implement`", note)
        self.assertIn("`datastash dds summary`", note)
        rc, out, _e = self.dds("implement")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.wb_calls)  # the first call: datastash makes the folder agent and its workbook
        open_ids = [it[0] for it in ds.dds_items() if it[0] not in ds.DDS_REQUIRED]
        for iid in open_ids:
            self.assertIn(f"  - {iid} (adopt or decline): ", out)
        for iid in open_ids:
            rc, o, _e = self.dds("adopt", iid)
            self.assertEqual(rc, 0, o)
        rc, summary, _e = self.dds("summary")
        self.assertEqual(rc, 0, summary)
        lines = summary.strip().split("\n")
        self.assertEqual(lines[0], f"**DDS implementation: {self.name}**")
        self.assertIn("Adopted:", lines)
        self.assertNotIn("Not decided yet:", lines)
        self.assertTrue(self.srv.keys)
        for k in self.srv.keys:  # every call: the computer's sign-in with this folder, never an agent key
            self.assertIsInstance(k, ds.ComputerCall)
            self.assertEqual(k.headers["DDS-Folder"], ds.folder_header_value(self.folder))

    def test_still_only_when_typed_by_the_person(self):
        self.prompt("datastash implement", writer=self.headless)
        self.refused()

    def test_the_datastash_main_folder_keeps_the_install_line(self):
        with mock.patch.object(ds, "main_root", lambda p: p):
            note = self.prompt("datastash implement")
        self.assertIn(ds.IMPLEMENT_NO_AGENT_LINE, note)

    def test_a_computer_without_the_new_sign_in_keeps_the_keyed_agent(self):
        with mock.patch.object(ds, "computer_cred", lambda: False), \
                mock.patch.object(ds, "read_key", lambda s: "ldgr_ag_test"):
            note = self.prompt("datastash implement")
        self.assertIn("datastash --agent web-app dds implement", note)  # 1.0.96: the keyed agent, as before


if __name__ == "__main__":
    unittest.main()
