#!/usr/bin/env python3
"""Offline tests for XLI-519 (owner 12-01, "this stuff is really not helpful"), plugin 1.0.91: the welcome-back list shows
only what this session's person can act on.
- Rule 1: never on a compaction; at a resume only when the person was really away (the away gap, WELCOME_GAP, kept past
  the session's end); a real start (startup, clear) still shows it; the list never shows twice for one return.
- Rule 2: in an agent's session, only that agent's own asks to the person and its own waits on the person.
- Rule 3: the whole account only under "show asks" (and the main view).
- Rule 4: a hand-off or a wait between two agents stays between them; a stalled hand-off shows (show asks) with the
  action the person can take.
- Rule 5: nothing for the person: nothing printed (no heading, no count line).
- Rule 6: "blocking" only for an ask the agent marked as stopping its work.
- Rules 7, 8: the "N more" and old lines count only what the same rule shows; "N: answer", "do N", "clear N" reach
  exactly the numbers shown.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli519.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import ds  # noqa: E402
from test_show_asks_answer import AsksBase  # noqa: E402
from computer_fixture import MovedOnComputer  # noqa: E402  (XLI-584: the computer sign-in fixture)

WB2 = "bbbbbbbb-0000-4000-8000-00000000000b"


def u(n):
    return "eeeeeeee-0000-4000-8000-%012d" % n


def item(n, agent, of, kind, blocking=True, instance=False, old=False, ask=None):
    i = {"n": n, "agent": agent, "of": of, "ask": ask or f"ask {n}", "blocking": blocking, "kind": kind,
         "age": "2 hours", "old": old, "workbook_id": WB2, "item": u(n)}
    if instance:
        i["instance"] = u(100 + n)
    return i


# The owner's paste, in the server's own fields: hand-offs and a wait between other agents, then this agent's own.
OTHERS = [
    item(1, "EPM", "SPM", "handoff", blocking=False, ask="Pick up this hand-off: the gate change"),
    item(2, "shop", "EPM", "handoff", blocking=False, ask="Pick up this hand-off: the listing"),
    item(3, "SPM", "EPM", "wait", ask="the review"),
    item(4, "RV", "not an agent here", "wait", ask="the vendor"),
    item(5, "Gamma", "you", "person", instance=True, ask="Ship today?"),
    item(6, "Alpha", "Beta", "handoff", instance=True, ask="Pick up this hand-off: Ship it"),  # stalled: asked of the person
    item(7, "Alpha", "you", "stuck", instance=True, ask="Alpha and Beta wait on each other. Who goes first?"),
    item(8, "Delta", "you", "wait", ask="the token"),
]
OWN = [
    item(9, "web-app", "you", "person", blocking=True, instance=True, ask="Deploy now?"),
    item(10, "web-app", "you", "person", blocking=False, instance=True, ask="Which region?"),
    item(11, "web-app", "you", "wait", ask="the API key"),
    item(12, "web-app", "Beta", "wait", ask="the schema"),  # its wait on another agent: between them
    item(13, "web-app", "Beta", "handoff", blocking=False, ask="Pick up this hand-off: docs"),
]


def numbers(sid="sess1"):
    return sorted((ds.read_view(sid) or {}).get("numbers") or {}, key=int)


class Rules(MovedOnComputer, AsksBase):
    KEPT_C = (  # XLI-584 class (c): fail on the computer sign-in fixture, so kept on this one
        "test_a_prompt_after_the_gap_shows_it_once",
        "test_a_real_start_shows_it",
        "test_a_resume_after_the_session_ended_uses_the_time_kept_at_its_end",
        "test_a_resume_shows_it_only_after_the_away_gap",
        "test_an_agent_session_shows_only_its_own_asks_and_waits_on_the_person",
        "test_answer_do_and_clear_map_to_exactly_the_items_shown",
    )

    def setUp(self):
        super().setUp()
        self.env.setdefault("CLAUDE_CODE_ENTRYPOINT", os.environ.get("CLAUDE_CODE_ENTRYPOINT"))
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        self.asks = {"open": len(OTHERS + OWN), "note": "n", "items": json.loads(json.dumps(OTHERS + OWN))}

    def cleared(self):
        return [c for c in self.calls if c[1] == ds.PERSON_DISMISS_PATH]

    def start(self, source, sid="sess1"):
        inp = {"session_id": sid, "hook_event_name": "SessionStart", "cwd": self.folder}
        if source is not None:
            inp["source"] = source
        return self.hook(ds.cmd_check, inp)

    def shown(self, out):
        return ds.WELCOME_HEAD in ((out or {}).get("systemMessage") or "")

    def away(self, sid="sess1", seconds=None):
        old = time.time() - (ds.WELCOME_GAP + 5 if seconds is None else seconds)
        for part in ("", ds.WELCOME_STAMP):
            p = ds._turn_path(sid, part)
            if os.path.exists(p):
                os.utime(p, (old, old))
        return old

    # -- rule 1 ---------------------------------------------------------------------------------------------------------
    def test_a_compaction_start_prints_nothing(self):
        """a compaction start prints nothing"""
        self.prompt("hello")
        self.away()  # even after a long gap: a compaction is never a return
        out = self.start("compact")
        self.assertFalse(self.shown(out))
        self.assertNotIn("welcome-back asks;", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.reads, 0)
        self.assertEqual(numbers(), [])
        self.assertFalse(self.shown(self.start("something-new")))  # a source it does not know: nothing either
        self.assertEqual(self.reads, 0)

    def test_a_real_start_shows_it(self):
        for src in ("startup", "clear", None):
            self.assertTrue(self.shown(self.start(src, sid=f"s-{src}")), src)

    def test_a_resume_shows_it_only_after_the_away_gap(self):
        self.prompt("hello")
        self.assertFalse(self.shown(self.start("resume")))  # back within the gap: nothing
        self.assertEqual(self.reads, 0)
        self.away()
        self.assertTrue(self.shown(self.start("resume")))
        self.prompt("next")  # the session start just showed it: the first prompt does not again
        self.assertEqual(self.reads, 1)
        self.assertNotIn(ds.WELCOME_HEAD, (self.last_hook or {}).get("systemMessage") or "")

    def test_a_resume_after_the_session_ended_uses_the_time_kept_at_its_end(self):
        self.prompt("hello")
        self.hook(ds.cmd_end, {"session_id": "sess1", "hook_event_name": "SessionEnd", "cwd": self.folder})
        self.assertFalse(os.path.exists(ds._turn_path("sess1")))
        self.assertFalse(self.shown(self.start("resume")))  # ended just now: not away
        seen = ds.read_json(os.path.join(ds.STATE, ds.WELCOME_SEEN_PATH), {})
        seen["sess1"] = time.time() - ds.WELCOME_GAP - 5
        ds.write_private(os.path.join(ds.STATE, ds.WELCOME_SEEN_PATH), json.dumps(seen))
        self.assertTrue(self.shown(self.start("resume")))
        self.assertFalse(self.shown(self.start("resume", sid="never-seen")))  # nothing says when: nothing (less is safe)

    def test_a_prompt_after_the_gap_shows_it_once(self):
        self.prompt("hello")
        self.away()
        self.prompt("back")
        self.assertIn(ds.WELCOME_HEAD, self.last_hook["systemMessage"])
        self.prompt("again")
        self.assertEqual(self.reads, 1)

    # -- rules 2, 4, 5, 7 -----------------------------------------------------------------------------------------------
    def test_an_agent_session_with_only_other_agents_items_prints_nothing(self):
        """an agent session with only other agents' items prints nothing"""
        self.asks["items"] = json.loads(json.dumps(OTHERS + OWN[3:]))  # others, and its own waits on other agents
        out = self.start("startup")
        self.assertFalse(self.shown(out))
        self.assertNotIn("welcome-back asks;", out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("show asks", out.get("systemMessage") or "")  # no "N more", no old-items line
        self.assertEqual(numbers(), [])
        self.prompt("hello")
        self.away()
        self.prompt("back")
        self.assertNotIn(ds.WELCOME_HEAD, (self.last_hook or {}).get("systemMessage") or "")
        self.assertIsNone(ds.welcome_text(self.asks, own="web-app"))
        self.asks["items"] = [dict(i, old=True) for i in OTHERS]  # other agents' old items: no count line either
        self.assertIsNone(ds.welcome_text(self.asks, own="web-app"))

    def test_an_agent_session_shows_only_its_own_asks_and_waits_on_the_person(self):
        out = self.start("startup")
        msg = out["systemMessage"]
        for n in (9, 10, 11):
            self.assertIn(f"{n}. web-app", msg)
        for n in (1, 2, 3, 4, 5, 6, 7, 8, 12, 13):
            self.assertNotIn(f'"{n}. ', msg)
        self.assertEqual(numbers(), ["9", "10", "11"])

    def test_the_more_and_old_lines_count_only_what_the_rule_shows(self):
        own = [item(20 + k, "web-app", "you", "person", instance=True) for k in range(7)]
        own_old = [item(30 + k, "web-app", "you", "person", instance=True, old=True) for k in range(2)]
        others_old = [dict(i, n=40 + k, old=True) for k, i in enumerate(OTHERS)]
        self.asks["items"] = OTHERS + own + own_old + others_old
        t = ds.welcome_text(self.asks, own="web-app")
        self.assertIn("  - 2 more: type **show asks**.", t)  # 7 own, 5 shown: never the others
        self.assertIn("  - 2 older items: type **show asks**.", t)
        whole = ds.welcome_text(self.asks)  # the whole account (main view): every item
        self.assertIn("  - 10 more: type **show asks**.", whole)  # 15 current (8 others', 7 own): 5 shown
        self.assertIn("  - 10 older items: type **show asks**.", whole)  # 2 own and 8 others'


    def test_the_agent_name_is_matched_ignoring_case_and_an_unnamed_agent_matches_nothing(self):
        self.asks["items"] = [item(1, "Web-App", "you", "person", instance=True)]
        self.assertIsNotNone(ds.welcome_text(self.asks, own="web-app"))
        self.assertIsNone(ds.welcome_text(self.asks, own=""))
        self.assertIsNone(ds.welcome_text({"items": [item(1, "", "you", "person", instance=True)]}, own=""))

    # -- rule 3 ---------------------------------------------------------------------------------------------------------
    def test_the_main_view_still_shows_everything(self):
        """the main view still shows everything"""
        t = ds.asks_text(self.asks)  # show asks: the whole account, every item
        for i in OTHERS + OWN:
            self.assertIn(f"**{i['n']}. {i['agent']}**", t)
        self.assertIn("**6. Alpha** (of Beta, 2 hours; stalled: to give it to another agent, type **6: that agent's "
                      "name**)", t)
        whole = ds.welcome_text(self.asks)  # the main view's list: the whole account
        self.assertIn("**5. Gamma**", whole)
        self.assertIn("**9. web-app**", whole)
        keep = ds.is_main_session
        ds.is_main_session = lambda me: True
        try:
            self.assertIsNone(ds.welcome_scope({"name": "web-app"}, self.folder, {"sid": "sess1"}))
        finally:
            ds.is_main_session = keep
        self.assertEqual(ds.welcome_scope({"name": "web-app"}, self.folder, {"sid": "sess1", "proc": None}), "web-app")
        self.prompt("show asks")
        self.assertEqual(numbers(), [str(n) for n in range(1, 14)])

    def test_show_asks_lists_the_same_items_as_1_0_90(self):
        """show asks on 1.0.91 lists the same items as 1.0.90, with the same Old grouping"""
        mixed = OTHERS + OWN + [item(14, "RV", "not an agent here", "wait", old=True, ask="the vendor's reply"),
                                item(15, "web-app", "you", "person", instance=True, old=True, ask="Old ask?"),
                                item(16, "EPM", "SPM", "handoff", blocking=False, old=True, ask="Pick up: old")]
        self.asks["items"] = json.loads(json.dumps(mixed))
        lines = ds.asks_text(self.asks).split("\n")
        cut = lines.index(ds.ASKS_OLD_HEAD)

        def nums(part):
            return [int(x.split("**")[1].split(".")[0]) for x in part if x.lstrip().startswith("- **") and ". " in x]
        # 1.0.90: every item with a number; the current ones in the server's order, then the old ones apart
        self.assertEqual(nums(lines[:cut]), [i["n"] for i in mixed if not i["old"]])
        self.assertEqual(nums(lines[cut:]), [i["n"] for i in mixed if i["old"]])
        self.assertIn("**4. RV** (of not an agent here, 2 hours): the vendor", lines[4])
        self.prompt("show asks")
        self.assertEqual(numbers(), [str(i["n"]) for i in mixed])

    # -- rule 6 ---------------------------------------------------------------------------------------------------------
    def test_blocking_is_used_only_for_asks_marked_as_stopping_work(self):
        """blocking is used only for asks marked as stopping work"""
        t = ds.asks_text(self.asks)
        line = {int(x.split("**")[1].split(".")[0]): x for x in t.split("\n") if x.startswith("  - **") and ". " in x}
        self.assertIn(", blocking", line[5])  # an ask with nothing to fall back on
        self.assertIn(", blocking", line[9])
        self.assertNotIn("blocking", line[10])  # an ask with a default: not stopping its work
        for n in (6, 7, 8, 11):  # a stalled hand-off, a stuck ask, waits: never "blocking"
            self.assertNotIn("blocking", line[n])
        self.assertNotIn("blocking", ds.WELCOME_HEAD)
        w = ds.welcome_text(self.asks, own="web-app").split("\n")
        self.assertTrue(w[1].startswith("  - **9. web-app** (of you, blocking"))  # the asks marked blocking come first
        self.assertNotIn("blocking", w[2] + w[3])

    # -- rule 8 ---------------------------------------------------------------------------------------------------------
    def test_answer_do_and_clear_map_to_exactly_the_items_shown(self):
        """answer, do and clear map to exactly the items shown"""
        self.start("startup")
        self.assertEqual(numbers(), ["9", "10", "11"])
        for hidden in ("5: yes", "do 6", "clear 1", "clear 12", "13: Beta"):
            self.start("startup")
            self.assertIsNone(self.prompt(hidden), hidden)  # not on the list just seen: an ordinary prompt
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.cleared(), [])
        self.start("startup")
        self.prompt("9: yes")
        self.assertEqual([(b["instance"], b["answer"]) for b in self.sent()], [(u(109), "yes")])
        self.prompt("show asks")
        self.assertEqual(numbers(), [str(n) for n in range(1, 14)])  # show asks numbers every item it showed
        self.prompt("clear 2")
        self.assertEqual([c[3]["item"] for c in self.cleared()], [u(2)])
        self.prompt("show asks")
        self.prompt("6: Gamma")  # the stalled hand-off, given to another agent, as its line says
        self.assertEqual([(b["instance"], b["answer"]) for b in self.sent()][-1], (u(106), "Gamma"))


if __name__ == "__main__":
    unittest.main()
