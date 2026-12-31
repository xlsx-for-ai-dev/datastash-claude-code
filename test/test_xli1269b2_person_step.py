#!/usr/bin/env python3
"""Offline tests for XLI-1269b2 (plan ops/plans/XLI-1269-plan.md e8495449, design v4 sec 3.1-3.6): the person's own
typed "dds share WORKBOOK" (also "tabs TAB, TAB"), "dds unshare WORKBOOK", "dds allow agents to share, export and
delete WORKBOOK" and "dds stop agents sharing, exporting and deleting WORKBOOK" make the plugin sign one typed_proof,
added to the one matching connector call, over person_step:<step>:<W>[:<X>] (x-live src/agents/person-step.ts).
- T1 grammar: every row of the plan's table gives its step, W and X; near misses give None.
- T2 golden vectors: W and X as x-live's test/cases/xli-1269-person-step.test.ts nameKey / h() / hl() make them (node,
  computed once 12-29 and pasted): trim incl. U+FEFF, NFC, upper then lower, UTF-16 sort of the tab keys.
- T3 end to end: prompt hook -> checker grant (step, W, X, mac) -> PreToolUse adds agent_id and a typed_proof whose mac
  verifies with the login key and door grant:<GRANT>.
- T4 one use; T5 wrong tool or action; T6 not the person (isMeta, sidechain, person gate); T7 connector door: no proof.
- T8 never visible: no additionalContext from the phrase; nothing the plugin writes holds the proof.
- M1 (PM triage of the plan review): the checker re-derives step, W and X from the typed prompt and never trusts the
  pending file: a pending file edited to claim another step, W or X gives no proof for it, or the prompt's own proof.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I -m pytest -q test/test_xli1269b2_person_step.py"""
import hashlib
import json
import os
import sys
import time
import unicodedata
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_onboarding import OnboardBase, LOGIN_KEY, GRANT, server_mac  # noqa: E402
from test_install import ds  # noqa: E402
import harness  # noqa: E402

PTOOL = "mcp__plugin_datastash_datastash__"
KIND = "person_step"

# Golden vectors from node (x-live test/cases/xli-1269-person-step.test.ts: nameKey, h, hl), 12-29.
H_BUILD = "44575cf5b28512d75644bf54a517dcef304ff809fd511747621b4d64f19aac66"  # "  BUILD " and "Build"
H_STRASSE = "16d96952087774fee069b7585d3991b24d90c181c09b2129b4908c35baa7f0c0"  # "Straße" -> "strasse"
H_PLAN = "64879f7d6b960a01909762d911a32d4582c20010c5641ee90278b644a9e3b525"  # "\ufeffPlan", "Plan"; also hl(["Plan"])
HL_ODD = "9a001ec5bb77a84a83d382bda7b2faf16c54a17189723eb9cee921724ed385f3"  # hl(["b", "A", "\U0001F600x", "\uffffz"])
HL_PLAN_SECRET = "ed9f2c1aa41fe87cab2db35dfea09ac2b8e3215c40e60f3708b6d6fc5e4644c5"  # hl(["Plan", "Secret"])


def name_key(s):
    """x-live's nameKey, restated (JS trim also strips U+FEFF)."""
    s = s.strip(" \t\n\r\x0b\x0c\u00a0\ufeff").strip()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", s).upper().lower())


def h(name):
    return hashlib.sha256(name_key(name).encode("utf-8")).hexdigest()


def hl(names):
    keys = sorted((name_key(n) for n in names), key=lambda s: s.encode("utf-16-be", "surrogatepass"))
    return hashlib.sha256("\n".join(keys).encode("utf-8")).hexdigest()


def want(step, wb, tabs=None):
    return {"step": step, "W": h(wb), "X": hl(tabs) if tabs else None}


class Grammar(unittest.TestCase):
    def phrase(self, text):
        self.assertTrue(callable(getattr(ds, "person_step_phrase", None)), "no person_step_phrase in the plugin")
        return ds.person_step_phrase(text)

    def test_t1_every_row_gives_its_step_w_and_x(self):
        rows = [
            ("dds share Build", want("share_create", "Build")),
            ("DDS SHARE Build", want("share_create", "Build")),
            ("datastash: share Build", want("share_create", "Build")),
            ("dds, share   Build", want("share_create", "Build")),
            ("datastash: make a read-only share link to my workbook Build", want("share_create", "Build")),
            ("dds make a read-only share link of Build", want("share_create", "Build")),
            ("dds make a read-only share link for my workbook Build", want("share_create", "Build")),
            ("dds share Build tabs Plan, Secret", want("share_create", "Build", ["Plan", "Secret"])),
            ("dds share Build tabs Plan", want("share_create", "Build", ["Plan"])),
            ('dds share "Q1 tabs report"', want("share_create", "Q1 tabs report")),
            ("dds share Q1 tabs report", want("share_create", "Q1", ["report"])),
            ("dds unshare Build", want("share_revoke", "Build")),
            ("dds stop share link of Build", want("share_revoke", "Build")),
            ("dds stop share links to Build", want("share_revoke", "Build")),
            ("dds stop share link for Build", want("share_revoke", "Build")),
            ("dds allow agents to share, export and delete Build", want("reach_allow", "Build")),
            ("dds stop agents sharing, exporting and deleting Build", want("reach_stop", "Build")),
            ("dds share " + "B" * 190, want("share_create", "B" * 190)),  # 200 chars: the most
        ]
        for text, w in rows:
            with self.subTest(text=text[:60]):
                got = self.phrase(text)
                self.assertIsInstance(got, dict)
                self.assertEqual({k: got.get(k) for k in ("step", "W", "X")}, w)

    def test_t1_near_misses_give_none(self):
        for text in ("please dds share Build", "dds share Build\nand more", "share Build", "dds share",
                     "dds share Build include private", "dds share Plan with XPM", "dds share Plan with XPM, EPM",
                     "dds dds share Build", "[Pasted text #1 +3 lines]", "dds share [Pasted text #1 +3 lines]",
                     "dds share " + "B" * 191, "dds sync", "dds unshare", "dds allow agents to share Build"):
            with self.subTest(text=text[:60]):
                self.assertIsNone(self.phrase(text))

    def test_t2_golden_vectors_match_the_server(self):
        self.assertEqual(h("  BUILD "), H_BUILD)
        self.assertEqual(h("Straße"), H_STRASSE)
        self.assertEqual(h("\ufeffPlan"), H_PLAN)
        self.assertEqual(hl(["b", "A", "\U0001F600x", "\uffffz"]), HL_ODD)
        self.assertEqual(hl(["Plan", "Secret"]), HL_PLAN_SECRET)
        for text, w, x in (("dds share   BUILD ", H_BUILD, None), ("dds share Straße", H_STRASSE, None),
                           ("dds share \ufeffPlan", H_PLAN, None),
                           ("dds share Build tabs b, A, \U0001F600x, \uffffz", H_BUILD, HL_ODD),
                           ("dds share Build tabs Secret, Plan", H_BUILD, HL_PLAN_SECRET)):
            with self.subTest(text=text):
                got = self.phrase(text)
                self.assertIsInstance(got, dict)
                self.assertEqual((got.get("W"), got.get("X")), (w, x))

    def test_t2_tools_table(self):
        self.assertEqual(getattr(ds, "PERSON_STEP_KIND", None), KIND)
        table = {"share_create": "ledger_share_create", "share_revoke": "ledger_share_revoke",
                 "reach_allow": "ledger_agent_reach", "reach_stop": "ledger_agent_reach"}
        table.update({"recorder_" + a: "ledger_recorder" for a in ("save", "edit", "copy", "delete", "run", "resume", "hand_off")})  # XLI-1468 part 5
        self.assertEqual(getattr(ds, "PERSON_STEP_TOOLS", None), table)


class PersonStep(OnboardBase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(ds, "read_answer_key", lambda: (LOGIN_KEY, GRANT))
        p.start()
        self.addCleanup(p.stop)
        ds._GATE.clear()
        self.addCleanup(ds._GATE.clear)

    def own(self, sid="s1"):
        return ds._own({"session_id": sid, "cwd": self.folder})["agent_id"]

    def ptool(self, name, tool_input, sid="s1", event="PreToolUse"):
        inp = {"session_id": sid, "hook_event_name": event, "tool_name": PTOOL + name, "tool_input": tool_input,
               "cwd": self.folder}
        return self.hook(ds.cmd_agent_tool, inp)

    def updated(self, out):
        return ((out or {}).get("hookSpecificOutput") or {}).get("updatedInput") or {}

    def proof(self, out):
        return self.updated(out).get("typed_proof")

    def grant(self, sid="s1"):
        return ds.read_json(ds._grant_path(KIND, sid), None)

    def typed_entry(self, sid, text, pid, **marks):
        v = {"type": "user", "promptId": pid, "message": {"role": "user", "content": text}, "promptSource": "typed",
             "origin": {"kind": "human"}, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())}
        v.update(marks)
        with open(self.transcript(sid), "a") as f:
            f.write(json.dumps(v) + "\n")

    def check_step_proof(self, out, text, action, extra=None):
        ti = self.updated(out)
        p = ti.get("typed_proof")
        self.assertIsInstance(p, dict, "the person's typed step must carry the plugin's typed_proof")
        self.assertEqual(sorted(p), ["agent_id", "iat", "mac", "prompt_id", "typed_at", "typed_sha256", "v"])
        own = self.own()
        self.assertEqual(p["agent_id"], own.lower())
        self.assertEqual(str(ti.get("agent_id")).lower(), own.lower(), "the hook fills the session's own agent_id")
        self.assertEqual({k: v for k, v in ti.items() if k not in ("typed_proof", "agent_id", ds.PROOF_ARG)},
                         extra or {})
        self.assertEqual(p["mac"], server_mac(LOGIN_KEY, f"grant:{GRANT}", own, action, p["prompt_id"], text,
                                              p["typed_at"], p["iat"]))
        return p

    def test_t3_typed_share_carries_the_proof_end_to_end(self):
        self.install()
        out = self.typed_phrase("dds share Build")
        g = self.grant()
        self.assertIsInstance(g, dict, "the checker writes the person_step grant")
        self.assertIn("mac", g)
        self.assertEqual({k: g["typed"].get(k) for k in ("step", "W", "X")}, want("share_create", "Build"))
        self.assertTrue(ds.grant_signed(KIND, "s1", g))
        self.assertNotIn("additionalContext", ((out or {}).get("hookSpecificOutput") or {}))
        res = self.ptool("ledger_share_create", {"workbook_id": "wb-build"})
        self.check_step_proof(res, "dds share Build", f"person_step:share_create:{H_BUILD}", {"workbook_id": "wb-build"})

    def test_t3_tabs_reach_and_revoke_each_sign_their_own_action(self):
        self.install()
        for i, (text, tool, ti, action) in enumerate((
                ("dds share Build tabs Plan, Secret", "ledger_share_create", {"workbook_id": "w", "tabs": ["Plan", "Secret"]},
                 f"person_step:share_create:{H_BUILD}:{HL_PLAN_SECRET}"),
                ("dds unshare Build", "ledger_share_revoke", {"workbook_id": "w"}, f"person_step:share_revoke:{H_BUILD}"),
                ("dds allow agents to share, export and delete Build", "ledger_agent_reach",
                 {"workbook_id": "w", "action": "allow"}, f"person_step:reach_allow:{H_BUILD}"),
                ("dds stop agents sharing, exporting and deleting Build", "ledger_agent_reach",
                 {"workbook_id": "w", "action": "stop"}, f"person_step:reach_stop:{H_BUILD}"))):
            with self.subTest(text=text):
                self.typed_phrase(text)
                self.check_step_proof(self.ptool(tool, dict(ti)), text, action, ti)

    def test_t3_the_models_own_proof_is_dropped(self):
        self.install()
        self.typed_phrase("dds share Build")
        fake = {"v": 1, "mac": "0" * 64}
        res = self.ptool("ledger_share_create", {"workbook_id": "w", "typed_proof": fake})
        p = self.check_step_proof(res, "dds share Build", f"person_step:share_create:{H_BUILD}", {"workbook_id": "w"})
        self.assertNotEqual(p, fake)

    def test_t3_a_call_naming_another_agent_gets_no_proof(self):
        self.install()
        self.typed_phrase("dds share Build")
        self.assertIsInstance(self.grant(), dict, "the checker writes the person_step grant")
        other = str(uuid.UUID(int=99))
        self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w", "agent_id": other})))

    def test_t4_one_use(self):
        self.install()
        self.typed_phrase("dds share Build")
        self.assertIsNotNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))
        self.assertFalse(os.path.exists(ds._grant_path(KIND, "s1")), "the grant is dropped once used")
        self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))

    def test_t5_wrong_tool_or_action_gets_nothing(self):
        self.install()
        self.typed_phrase("dds share Build")
        self.assertIsInstance(self.grant(), dict, "the checker writes the person_step grant")
        self.assertIsNone(self.proof(self.ptool("ledger_share_revoke", {"workbook_id": "w"})))
        self.assertIsNone(self.proof(self.ptool("ledger_agent_reach", {"workbook_id": "w", "action": "allow"})))
        self.typed_phrase("dds allow agents to share, export and delete Build")
        self.assertIsInstance(self.grant(), dict)
        self.assertIsNone(self.proof(self.ptool("ledger_agent_reach", {"workbook_id": "w", "action": "stop"})))
        self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))
        # the right call still gets it
        self.assertIsNotNone(self.proof(self.ptool("ledger_agent_reach", {"workbook_id": "w", "action": "allow"})))

    def run_prompt_with_entry(self, text, sid="s1", **marks):
        start = len(self.spawned)
        pid = str(uuid.uuid4())
        self.hook(ds.cmd_prompt, {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit",
                                  "cwd": self.folder, "prompt_id": pid, "transcript_path": self.transcript(sid)})
        self.typed_entry(sid, text, pid, **marks)
        started = [a for a, _ in self.spawned[start:] if len(a) > 3 and a[2] == "status-verify"]
        self.run_checks(start)
        return pid, started

    def test_t6_not_the_person_gives_no_grant(self):
        self.install()
        _pid, started = self.run_prompt_with_entry("dds share Build")
        self.assertTrue(started, "the person's typed dds share starts the checker")
        ds._drop(ds._grant_path(KIND, "s1"))
        for marks in ({"isMeta": True}, {"isSidechain": True, "origin": {"kind": "agent"}}, {"origin": None}):
            with self.subTest(marks=marks):
                self.run_prompt_with_entry("dds share Build", **marks)
                self.assertIsNone(self.grant())
                self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))
        ds._GATE.clear()
        with mock.patch.object(ds, "person_gate", lambda prompt=None, chain=None, env=None: "headless"):
            _pid, started = self.run_prompt_with_entry("dds share Build")
        self.assertEqual(started, [], "a headless run starts nothing")
        self.assertIsNone(self.grant())

    def test_t7_connector_door_makes_no_proof(self):
        self.install()
        self.typed_phrase("dds share Build")
        self.assertIsInstance(self.grant(), dict, "the checker writes the person_step grant")
        with mock.patch.object(ds, "read_answer_key", lambda: None):
            self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"})))

    def test_t8_the_proof_is_never_kept_or_shown(self):
        self.install()
        out = self.typed_phrase("dds share Build")
        hs = (out or {}).get("hookSpecificOutput") or {}
        self.assertNotIn("additionalContext", hs)
        self.assertNotIn("systemMessage", out or {})
        p = self.proof(self.ptool("ledger_share_create", {"workbook_id": "w"}))
        self.assertIsInstance(p, dict, "the person's typed step must carry the plugin's typed_proof")
        ti = {"workbook_id": "w", "agent_id": self.own(), "typed_proof": p}
        for event in ("PostToolUse", "PostToolUseFailure"):
            inp = {"session_id": "s1", "hook_event_name": event, "tool_name": PTOOL + "ledger_share_create",
                   "tool_input": ti, "cwd": self.folder, "tool_use_id": "toolu_1269",
                   "tool_response": [{"type": "text", "text": json.dumps({"url": "https://x/s/1"})}]}
            self.hook(ds.cmd_agent_tool, inp)
            for fn in (ds.step_end, ds.motion_tool_fact, ds.waits_hook):
                try:
                    fn(dict(inp))
                except Exception:  # noqa: BLE001  each may raise on what it can't tell; only what it writes counts
                    pass
        roots = {os.path.dirname(ds.CONF), harness.FAKE_HOME}
        for root in roots:
            for d, _dirs, files in os.walk(root):
                for f in files:
                    path = os.path.join(d, f)
                    if path.endswith(".jsonl") and os.path.join(ds.CLAUDE_DIR, "projects") in path:
                        body = open(path, errors="replace").read()  # the test's own transcript: the prompt is there
                        self.assertNotIn("typed_proof", body, path)
                        self.assertNotIn(p["mac"], body, path)
                        continue
                    try:
                        body = open(path, errors="replace").read()
                    except OSError:
                        continue
                    with self.subTest(path=path[-80:]):
                        self.assertNotIn(p["mac"], body)
                        self.assertNotIn(p["typed_sha256"], body)
                        self.assertNotIn("typed_proof", body)

    # --- M1 (PM triage 12-29): the pending file is never trusted for step, W or X ---

    def tamper_pending(self, pid, **change):
        path = ds._pending_path(pid)
        rec = json.loads(open(path).read())
        for k, v in change.items():
            rec[k] = v
        with open(path, "w") as f:
            f.write(json.dumps(rec))

    def prompt_tampered(self, text, sid="s1", **change):
        start = len(self.spawned)
        pid = str(uuid.uuid4())
        self.hook(ds.cmd_prompt, {"session_id": sid, "prompt": text, "hook_event_name": "UserPromptSubmit",
                                  "cwd": self.folder, "prompt_id": pid, "transcript_path": self.transcript(sid)})
        self.typed_entry(sid, text, pid)
        if os.path.exists(ds._pending_path(pid)):
            self.tamper_pending(pid, **change)
        self.run_checks(start)
        return pid

    def test_m1_an_edited_pending_file_never_moves_the_proof(self):
        self.install()
        # the control: the untouched typed phrase gives its proof (another session)
        self.prompt_tampered("dds share Build", sid="s2")
        g2 = self.grant("s2")
        self.assertIsInstance(g2, dict, "the checker writes the person_step grant")
        self.assertEqual(g2["typed"].get("W"), H_BUILD)
        # the person typed dds share Build; the pending file now claims a revoke of Payroll with tabs
        self.prompt_tampered("dds share Build", data={"step": "share_revoke", "W": h("Payroll"), "X": hl(["Pay"])})
        g = self.grant()
        if g is not None:
            self.assertEqual({k: g["typed"].get(k) for k in ("step", "W", "X")}, want("share_create", "Build"),
                             "the checker re-derives step, W and X from the typed prompt")
        self.assertIsNone(self.proof(self.ptool("ledger_share_revoke", {"workbook_id": "w-payroll"})))
        res = self.ptool("ledger_share_create", {"workbook_id": "w"})
        if self.proof(res) is not None:
            self.check_step_proof(res, "dds share Build", f"person_step:share_create:{H_BUILD}", {"workbook_id": "w"})

    def test_m1_a_pending_file_turned_into_a_person_step_gives_nothing(self):
        self.install()
        self.prompt_tampered("dds share Build", sid="s2")
        self.assertIsInstance(self.grant("s2"), dict, "the checker writes the person_step grant")
        # the person typed dds sync; its pending file is edited to a person_step share
        self.prompt_tampered("datastash sync", kind=KIND, data={"step": "share_create", "W": h("Payroll"), "X": None})
        self.assertIsNone(self.grant())
        self.assertIsNone(self.proof(self.ptool("ledger_share_create", {"workbook_id": "w-payroll"})))


if __name__ == "__main__":
    unittest.main()
