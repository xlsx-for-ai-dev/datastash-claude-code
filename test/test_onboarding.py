"""Offline tests for plugin 1.0.18: the install onboarding (owner 11-25, verbatim), one step at a time.
- Every install ends with the sync line while sync is off; with sync on, the "Synced" line and the status ask.
- "datastash sync" typed by the person (checked in the transcript) turns keeping on and opens ONE connector sync start;
  the model can never turn it on (no typed phrase: refused). The old long keep phrase still works.
- After sync: held up to the pad while the hours counter runs, then the "Synced" line, relayed word for word.
- owner 11-25 (opt-out, not an ask): "datastash sync" also opens one start_chatstash and turns timers on. After the
  status: the feature list (one table, bold names), the sessions line, the hours line (only from the counter's totals,
  never made up) and how to see the list again, last. No transcripts: no hours line. A counter still running: the line
  comes at the next turn. "do not save my sessions" / "save my sessions"; "turn off timers" / "turn on timers".
- "datastash functions" shows the list again. The clean-sessions guard lets the agent's own skills run.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_onboarding.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import Base, LIST, TOOL, ds  # noqa: E402
import harness  # noqa: E402


class OnboardBase(Base):
    def setUp(self):
        super().setUp()
        self.keep = {k: getattr(ds, k) for k in ("CONSENT_PATH", "HOURS_PATH", "HOURS_RUN_PATH", "ONBOARD_PAD")}
        ds.CONSENT_PATH = os.path.join(ds.CONF, "status-consent.json")
        ds.HOURS_PATH = os.path.join(ds.CONF, "hours-estimate.json")
        ds.HOURS_RUN_PATH = os.path.join(ds.STATE, "hours-run.json")
        ds.ONBOARD_PAD = 0.6
        os.makedirs(ds.STATE, exist_ok=True)

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(ds, k, v)
        super().tearDown()

    def run_checks(self, start=0):
        for argv, _cwd in list(self.spawned[start:]):
            if len(argv) > 3 and argv[2] == "status-verify":
                ds.cmd_status_verify([argv[3]])

    def typed_phrase(self, text, sid="s1"):
        start = len(self.spawned)
        out, _pid = self.prompt(text, sid=sid)
        self.run_checks(start)
        return out

    def install(self):
        self.installed()
        self.slash("/datastash:install")
        out = self.tool("PostToolUse", "ledger_agents_list", {}, dict(LIST, agents=LIST["agents"][:1]))
        text = out["hookSpecificOutput"]["updatedMCPToolOutput"][0]["text"]  # what the model relays (markdown)
        self.assertEqual(out["systemMessage"], ds._plain_typed(text))  # the plain line: no "**" there
        self.assertNotIn("**", out["systemMessage"])
        return text

    def hours(self, h=33.04, **more):
        ds.write_private(ds.HOURS_PATH, json.dumps(dict({"hours": h, "plans": 1, "agents": 2, "subagents": 9}, **more)))

    def sync_call(self, event, action="start", answer=None):
        return self.tool(event, "sync", {"action": action}, answer)

    def goes_out(self, out, action="start"):
        """The call goes out: as sent, or with the plugin's typed_proof added (x-live #519), never denied."""
        if out is not None:
            hs = out["hookSpecificOutput"]
            self.assertNotIn("permissionDecision", hs)
            self.assertEqual(hs["updatedInput"]["action"], action)
            self.assertIn("typed_proof", hs["updatedInput"])


class SyncOff(OnboardBase):


    def test_sync_datastash_word_order_too(self):
        self.assertEqual(ds.onboard_phrase("sync datastash"), "sync")
        self.assertEqual(ds.onboard_phrase("please datastash sync my stuff"), None)


class SyncOn(OnboardBase):
    def turn_on(self):
        ds.record_keep_all(True, "typed")
        ds.record_sync_on()


    def test_do_not_save_my_sessions_and_save_my_sessions(self):
        ds.record_sessions(True)
        for phrase in ("do not save my sessions", "Don't save my sessions."):
            out = self.typed_phrase(phrase)
            ai = out["hookSpecificOutput"]["additionalContext"]
            self.assertIn('"stop_chatstash"', ai)
            self.assertIn("made the change at once", ai)  # XLI-518: off only stops something: saved now, line now
            self.assertIn(ds._plain_typed(ds.SESSIONS_OFF_LINE), out["systemMessage"])
            self.assertFalse(ds.sessions_on())
            pre = self.sync_call("PreToolUse", "stop_chatstash")  # the one call goes out
            self.assertTrue(pre is None or "permissionDecision" not in pre["hookSpecificOutput"])
            ds.record_sessions(True)
        self.assertEqual(ds.SESSIONS_OFF_LINE, "Session saving is off. To turn it back on, type **save my sessions**.")
        self.typed_phrase("save my sessions")
        self.goes_out(self.sync_call("PreToolUse", "start_chatstash"), "start_chatstash")
        post = self.sync_call("PostToolUse", "start_chatstash", {"chatstash": "on"})
        self.assertIn("----\n" + ds.SESSIONS_ON_LINE + "\n----", post["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(ds.sessions_on())

    def test_the_shown_status_goes_through_the_model_so_the_bold_renders(self):
        ds.onboard_set("s1", "status")
        inp = {"session_id": "s1", "prompt": "status of all my agents"}
        got = ds.onboard_after_status(inp, {"show": "Your agents:\n- api: working"})
        self.assertIsInstance(got, str)
        self.assertIn("----\nYour agents:\n- api: working\n\n" + ds.features_post(), got)

    def test_save_my_sessions_untyped_is_refused(self):
        out = self.sync_call("PreToolUse", "start_chatstash")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(out["systemMessage"], ds._plain_typed(ds.CHATS_NOT_TYPED_LINE))


class Hours(OnboardBase):
    """The hidden estimate's own rules, as they stay behind HOURS_ESTIMATE_SHOWN (XLI-501: off)."""
    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, ds, "HOURS_ESTIMATE_SHOWN", ds.HOURS_ESTIMATE_SHOWN)
        ds.HOURS_ESTIMATE_SHOWN = True

    def test_hidden_by_default(self):
        ds.HOURS_ESTIMATE_SHOWN = False
        self.hours(33.04)
        self.assertIsNone(ds.hours_text())
        self.assertEqual(ds.hours_status(), "none")

    def test_no_transcripts_no_line(self):
        ds.write_private(ds.HOURS_PATH, json.dumps({"none": True}))
        self.assertIsNone(ds.hours_text())
        self.assertEqual(ds.hours_status(), "none")

    def test_no_result_file_no_line(self):
        self.assertIsNone(ds.hours_text())

    def test_small_or_bad_numbers_no_line(self):
        for h in (0.2, -1, "33", True, float("nan")):
            self.hours(h)
            self.assertIsNone(ds.hours_text(), h)

    def test_formats(self):
        for h, x in ((33.04, "33"), (2.54, "2.5"), (3.0, "3"), (9.96, "10")):
            self.hours(h)
            self.assertIn(f"**{x}** more hours", ds.hours_text())


    def test_kick_skips_a_recent_result_and_a_running_count(self):
        self.hours()
        ds.hours_kick()
        self.assertFalse(self.spawned)
        os.utime(ds.HOURS_PATH, (time.time() - 7200, time.time() - 7200))
        ds.write_private(ds.HOURS_RUN_PATH, json.dumps({"at": time.time()}))
        ds.hours_kick()
        self.assertFalse(self.spawned)


class Timers(OnboardBase):
    def test_never_chosen_no_rule(self):
        self.assertEqual(ds.timers_rule(), "")

    def test_turn_off_then_turn_on_timers(self):
        ds.set_timers(True, "sync")
        out = self.typed_phrase("turn off timers")
        ai = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("made the change at once", ai)  # XLI-518: off only tightens: saved now, the check behind it
        self.assertIn('action "timers_off"', ai)  # x-live #519: the server clears its timers yes too
        self.assertEqual(ds.timers_rule(), ds.TIMERS_OFF_RULE)
        self.assertEqual(out["systemMessage"], "datastash: " + ds._plain_typed(ds.TIMERS_OFF_LINE))
        self.assertEqual(ds.take_outcomes("s1"), [])
        out = self.typed_phrase("Turn on timers.")
        self.assertIn(ds.TIMERS_ON_LINE, out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(ds.timers_rule(), ds.TIMERS_ON_RULE)
        self.assertIn("**turn off timers**", ds.TIMERS_ON_LINE)

    def test_turn_on_timers_untyped_does_nothing(self):
        ds.set_timers(False, "typed")
        self.prompt("turn on timers", source="sdk")
        self.run_checks()
        self.assertEqual(ds.timers_rule(), ds.TIMERS_OFF_RULE)
        out = self.sync_call("PreToolUse", "timers_on")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(out["systemMessage"], ds._plain_typed(ds.TIMERS_NOT_TYPED_LINE))

    def test_server_that_says_timers_gets_the_calls(self):
        ds.set_timers(True, "sync")
        ds.timers_server_said({"timers": "on"})
        self.assertTrue(ds.server_takes_timers())
        out = self.typed_phrase("turn off timers")
        self.assertIn('action "timers_off"', out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(out["systemMessage"], "datastash: " + ds._plain_typed(ds.TIMERS_OFF_LINE))  # XLI-518: now
        pre = self.sync_call("PreToolUse", "timers_off")  # XLI-518: open at once; undone if no typed line is found
        self.assertTrue(pre is None or "permissionDecision" not in pre["hookSpecificOutput"])
        self.assertIsNone(self.sync_call("PostToolUse", "timers_off", {"timers": "off"}))
        self.assertEqual(self.sync_call("PreToolUse", "timers_off")["hookSpecificOutput"]["permissionDecision"], "deny")
        out = self.typed_phrase("turn on timers")
        self.assertIn('action "timers_on"', out["hookSpecificOutput"]["additionalContext"])
        self.goes_out(self.sync_call("PreToolUse", "timers_on"), "timers_on")
        self.assertIsNone(self.sync_call("PostToolUse", "timers_on", {"timers": "on"}))
        self.assertEqual(self.sync_call("PreToolUse", "timers_on")["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_an_answer_without_the_field_never_opens_it(self):
        ds.set_timers(True, "sync")
        for body in ({}, {"timers": "yes"}, {"timers": True}, None):
            ds.timers_server_said(body)
        self.assertNotIn("server", ds.timers_choice())


GRANT = "0b0c0d0e-1111-4222-8333-944445555666"
LOGIN_KEY = "dsak_" + "k" * 43


def server_mac(key, door, agent_id, action, pid, typed_text, typed_at, iat):
    """x-live #519 src/agents/typed-sync.ts typedSyncInput, written out here on its own."""
    import hashlib
    import hmac
    sha = hashlib.sha256(typed_text.encode()).hexdigest()
    msg = "\n".join(["datastash-typed-sync/v1", door, agent_id.lower(), action, pid, sha, str(typed_at), str(iat)])
    return hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()


class TypedSync(OnboardBase):
    """x-live #519: the person's typed datastash sync rides on the sync call as the plugin's typed_proof."""
    def setUp(self):
        super().setUp()
        self.keep_keys = (ds.read_answer_key, ds.read_agent_answer)

    def tearDown(self):
        ds.read_answer_key, ds.read_agent_answer = self.keep_keys
        super().tearDown()

    def check_proof(self, out, action, door, key, typed="datastash sync"):
        ti = out["hookSpecificOutput"]["updatedInput"]
        proof = ti["typed_proof"]
        self.assertEqual({k: v for k, v in ti.items() if k != "typed_proof"}, {"action": action})
        self.assertEqual(sorted(proof), ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"])
        own = ds._own({"session_id": "s1", "cwd": self.folder})
        self.assertEqual(proof["agent_id"], own["agent_id"].lower())
        self.assertLessEqual(0, proof["iat"] - proof["typed_at"])
        self.assertEqual(proof["mac"], server_mac(key, door, own["agent_id"], action, proof["prompt_id"], typed,
                                                  proof["typed_at"], proof["iat"]))
        self.assertNotIn(key, json.dumps(out["hookSpecificOutput"].get("additionalContext") or ""))


class SecondInstallSeed(OnboardBase):
    """Real e2e 11-25 (A home, second install): a new session after a re-install, with no status saved from this
    computer yet: the status step must answer in its own turn (the plugin seeds the status), never by the seed note."""


class Functions(OnboardBase):
    def test_the_gated_lines_wait_for_their_cards(self):
        names = [n for _h, items in ds.features() for n, _t in items]
        self.assertIn("Show asks", names)  # XLI-415: its gate is open
        self.assertIn("Show DDS stats", names)  # card 8b: its gate is open (1.0.19)
        self.assertEqual([n for n, _t in dict(ds.features())["Cost"]], ["Time per card", "Show DDS stats"])
        self.assertIn("  - **Show DDS stats:** the hours your agents waited, measured, with DDS on and off, any time.",
                      ds.features_post())
        keep = ds.FEATURES_LIVE
        try:
            ds.FEATURES_LIVE = frozenset({"card 8b"})
            self.assertNotIn("Show asks", [n for _h, items in ds.features() for n, _t in items])
            ds.FEATURES_LIVE = frozenset({"XLI-415", "card 8b"})
            got = dict(ds.features())
            seeing = [n for n, _t in got["Seeing your agents"]]
            self.assertEqual(seeing[seeing.index("Morning update") + 1], "Show asks")
            self.assertEqual([n for n, _t in got["Cost"]], ["Time per card", "Show DDS stats"])
            self.assertIn("**Show asks:** every open ask across all your agents in one list.", ds.features_post())
        finally:
            ds.FEATURES_LIVE = keep

    def test_plain_clean_sessions_turns_it_on(self):
        self.assertEqual(ds.clean_phrase("clean sessions"), "on")
        self.assertEqual(ds.clean_phrase("Clean sessions."), "on")
        self.assertEqual(ds.clean_phrase("turn off clean sessions"), "off")
        self.assertIsNone(ds.clean_phrase("quiet sessions"))

    def test_datastash_functions_shows_the_list(self):
        for phrase in ("datastash functions", "Functions datastash"):
            out, _ = self.prompt(phrase)
            self.assertIn("----\n" + ds.features_post() + "\n----", out["hookSpecificOutput"]["additionalContext"])

    def test_the_list_is_one_table_with_bold_names(self):
        post = ds.features_post()
        self.assertTrue(post.startswith("Seeing your agents\n  - **Datastash main:** one main session that sees and "
                                        "answers all your agents.\n  - **Status of all my agents:** every agent's "
                                        "progress in half a second."))
        self.assertIn("  - **Time per card:** time and tokens for each piece of work.", post)
        self.assertIn('  - **Lists:** "keep a list of…", for leads, contacts, anything.', post)
        n = sum(len(items) for _h, items in ds.features())
        self.assertEqual(post.count("  - **"), n)


USAGE = {"last_24_hours": {"calls": 9, "most_used": [{"tool": "ledger_rows_get", "calls": 6}, {"tool": "checkin", "calls": 3}]},
         "last_7_days": {"calls": 40, "agents": 2, "most_used": [{"tool": "ledger_report", "calls": 20},
                                                                {"tool": "ledger_rows_get", "calls": 17}, {"tool": "checkin", "calls": 3}]}}
BY = {"missed": 2.0, "lookups": 1.5, "polling": 0.0, "lost": 0.5, "asks": 0.2, "watchers": 0.1}


ASKS = {"open": 3, "note": "n", "items": [
    {"n": 1, "agent": "Alpha", "of": "Beta", "ask": "Pick up this hand-off: Ship the report", "blocking": False, "kind": "handoff"},
    {"n": 2, "agent": "Beta", "of": "Alpha", "ask": "the schema", "blocking": True, "kind": "wait"},
    {"n": 3, "agent": "Gamma", "of": "you", "ask": "Which domain\ngoes live?", "blocking": True, "kind": "person",
     "instance": "i-1"}]}


class ShowAsks(OnboardBase):
    """XLI-415 (owner 11-25): "show asks" lists every open ask across all agents from checkin's asks, word for word."""
    def test_the_phrases(self):
        for t in ("show asks", "Show asks.", "show my asks", "SHOW  ASKS!"):
            self.assertEqual(ds.onboard_phrase(t), "asks", t)
        for t in ("asks", "show asks for api please", "why does it show asks?", "show the asks"):
            self.assertNotEqual(ds.onboard_phrase(t), "asks", t)

    def test_the_lines(self):
        self.assertEqual(ds.asks_text(ASKS), "\n".join([
            "Open asks",
            "  - **1. Alpha** (of Beta): Pick up this hand-off: Ship the report",
            "  - **2. Beta** (of Alpha): the schema",  # XLI-519: a wait is never "blocking"
            "  - **3. Gamma** (of you, blocking): Which domain goes live?"]))

    def test_none_and_not_there_say_so(self):
        self.assertEqual(ds.asks_text({"open": 0, "items": []}), "Open asks\n" + ds.ASKS_NONE)
        self.assertEqual(ds.asks_text("not connected on this computer yet"),
                         "Open asks\n  - **Asks:** not connected on this computer yet")


class DdsStats(OnboardBase):
    """Card 8b (owner 11-25): "show dds stats" shows plain lines the model relays word for word. XLI-501 (owner 11-29):
    only measured waits (test_xli501.py has the numbers); no estimate, no network."""
    def test_the_phrases(self):
        for t in ("show dds stats", "dds stats", "Show DDS stats.", "show datastash stats", "SHOW  dds  stats!",
                  "datastash dds stats"):
            self.assertEqual(ds.onboard_phrase(t), "dds_stats", t)
        for t in ("dds", "show stats", "show dds stats for api please", "how are the dds stats computed?"):
            self.assertNotEqual(ds.onboard_phrase(t), "dds_stats", t)

    def test_nothing_measured_yet_and_no_call(self):
        calls = []
        keep = ds.mcp_tool
        ds.mcp_tool = lambda *a, **k: calls.append(a) or (False, {})
        try:
            self.hours(5.0, by=BY)  # an estimate on this computer is never shown
            out, _ = self.prompt("show dds stats")
        finally:
            ds.mcp_tool = keep
        ai = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("----\n" + "\n".join([ds.STATS_HEAD, ds.STATS_NONE, ds.STATS_NO_AB, ds.STATS_FOOT]) + "\n----", ai)
        self.assertNotIn("Hours saved", ai)
        self.assertNotIn("estimate", ai.split("----")[1].lower())
        self.assertEqual(calls, [])


class CleanOwnSkills(OnboardBase):
    def setUp(self):
        super().setUp()
        self.home = harness.tmpdir(self, prefix="skills-", dir=harness.ROOT)
        self.old_home = ds.HOME
        ds.HOME = self.home
        os.makedirs(os.path.join(self.home, ".claude", "skills", "rehydrate"))
        open(os.path.join(self.home, ".claude", "skills", "rehydrate", "SKILL.md"), "w").close()

    def tearDown(self):
        ds.HOME = self.old_home
        super().tearDown()

    def test_own_skill_runs_others_stay_refused(self):
        self.assertTrue(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "rehydrate"}}))
        self.assertFalse(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "someplugin:rehydrate"}}))
        self.assertFalse(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "unknown"}}))
        self.assertFalse(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "../skills/rehydrate"}}))

    def test_a_project_skill_counts_too(self):
        os.makedirs(os.path.join(self.folder, ".claude", "skills", "proj"))
        open(os.path.join(self.folder, ".claude", "skills", "proj", "SKILL.md"), "w").close()
        self.assertTrue(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "proj"}, "cwd": self.folder}))
        self.assertFalse(ds.clean_tool_ok({"tool_name": "Skill", "tool_input": {"skill": "proj"}}))


if __name__ == "__main__":
    unittest.main()
