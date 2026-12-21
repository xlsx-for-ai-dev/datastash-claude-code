#!/usr/bin/env python3
"""XLI-1165a: a merge, a deploy or a card close that the folder names as a step is stopped when its row breaks a hard rule.
Plan: ops/plans/xli-1165-plan.md (sha256 0823de2d...), part 1165a only; card XLI-1165 PM ruling Q2: a command may carry
DDS_EXEMPT=<reason> before it, which fills the row's `exempt` cell as given (the plugin does not judge it, the workbook does).
Through the real door (cmd_agent_tool, a PreToolUse of a Bash call); a fake http and a fake gh only. No network.
Run: python3 -m pytest -q test/test_xli1165_step_gate.py"""
import json
import os
import sys
import time
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

ROWS, STEPS, SID, TID = "/api/v1/agent/rows", "Card steps", "sess1165", "toolu_01xli1165"
A, B = "a" * 40, "b" * 40
RULE = "rule_broken: dev1 merge: green CI at its head: 0 rows, needs 1. Nothing of this row was saved."
CONF = {"steps": [{"step": "merge", "run": "land-pr {pr}", "repo": "o/r"},
                  {"step": "deploy", "run": "ship-it {head}", "repo": "o/r"},
                  {"step": "close", "run": "card-tool move {card} Done"}]}
XPM = {"steps": [{"step": "merge", "run": "xpm-land-pr {pr}", "repo": "senoff/x-live"},
                 {"step": "deploy", "run": "xlive-deploy-x1 {head}", "repo": "senoff/x-live"},
                 {"step": "close", "run": "linear-card move {card} Done"}]}


class StepGate(ts.Base):
    def setUp(self):
        super().setUp()
        for n in ("dogfood_on", "_trk_gh"):
            self.saved[n] = getattr(ds, n)
        self.flag, self.posts, self.gh, self.refuse, self.down, self.status = [], [], [], None, False, None
        ds.dogfood_on = lambda name: self.flag.append(name) or name == "process-steps"
        self.pull = {"title": "XLI-77: a thing", "head": {"sha": A, "ref": "xli-77"}}

        def gh(args, body=None, timeout=30):
            self.gh.append(args[0])
            if self.pull is None:
                raise OSError("gh refused")
            return [self.pull] if args[0].endswith("/pulls") else self.pull
        ds._trk_gh = gh

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            if self.down:
                raise urllib.error.URLError("down")
            if method == "POST" and path == ROWS:
                if self.status:
                    raise ds.ApiError(self.status, {"error": "not_found"})
                self.posts.append(json.loads(json.dumps(body)))
                out = {"row_results": [
                    {"index": 0, "outcome": "refused", "reason": self.refuse} if self.refuse else {"index": 0, "outcome": "inserted"}]}
                if self.flagged and body.get("tab") == STEPS:  # XLI-1167: the save's own soft-rule flags
                    out["flagged"] = self.flagged
                return 200, "application/json", json.dumps(out)
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http
        self.conf(json.dumps(CONF))
        self.flagged = []  # XLI-1167
        had, old = hasattr(ds, "PROCESS_RULES_PATH"), getattr(ds, "PROCESS_RULES_PATH", None)
        self.addCleanup(lambda: setattr(ds, "PROCESS_RULES_PATH", old) if had else delattr(ds, "PROCESS_RULES_PATH"))
        ds.PROCESS_RULES_PATH = os.path.join(self.folder, "rules-fixture.json")
        self.hard(["EPM-5"])

    def hard(self, ids):
        with open(ds.PROCESS_RULES_PATH, "w") as f:
            f.write(json.dumps({"hardened": ids, "text_checks": []}))

    def conf(self, text):
        with open(os.path.join(self.folder, ".datastash-steps.json"), "w") as f:
            f.write(text)

    def bash(self, cmd, tid=TID, **extra):
        out = self.hook(ds.cmd_agent_tool, {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder,
                                            "tool_name": "Bash", "tool_use_id": tid, "tool_input": {"command": cmd}, **extra})
        hs = (out or {}).get("hookSpecificOutput") or {}
        return hs.get("permissionDecision"), hs.get("permissionDecisionReason") or "", hs.get("additionalContext") or ""

    def rows(self):
        return [r for b in self.posts if b.get("tab") == STEPS for r in b["rows"]]

    def test_g1_a_refused_merge_is_stopped_with_the_rules_reason(self):
        self.refuse = RULE
        deny, why, _ = self.bash("~/bin/land-pr 9")
        self.assertEqual(deny, "deny")
        self.assertIn(RULE, why)

    def test_g2_the_merge_row_has_githubs_head_and_the_prs_card(self):
        self.assertEqual(self.bash("DDS_HEAD=%s ~/bin/land-pr 9" % B)[0], None)
        self.assertEqual(len(self.rows()), 1)
        r = self.rows()[0]
        self.assertRegex(r.pop("started"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(r, {"step_id": f"XLI-77/merge/{TID}", "card": "XLI-77", "step": "merge", "pr": "9", "head": A,
                             "note": f"command {TID}", "repo": "o/r"})
        self.assertEqual(self.gh, ["repos/o/r/pulls/9"])

    def test_g3_deploy_then_close_carry_the_deployed_sha(self):
        self.assertIsNone(self.bash(f"ssh box-1 sudo -n /root/bin/ship-it {B}", tid="t1")[0])
        self.assertIsNone(self.bash("card-tool move XLI-77 Done", tid="t2")[0])
        self.assertIsNone(self.bash(f"DDS_HEAD={A} card-tool move XLI-5 done", tid="t3")[0])
        self.assertIsNone(self.bash("card-tool move XLI-6 Done", tid="t4")[0])
        self.assertEqual([(r["step_id"], r["head"]) for r in self.rows()],
                         [("XLI-77/deploy/t1", B), ("XLI-77/close/t2", B), ("XLI-5/close/t3", A), ("XLI-6/close/t4", "")])

    def test_g4_the_ways_it_is_really_run(self):
        for i, cmd in enumerate(("cd /x && land-pr 9 2>&1 | tail -3", "nohup ~/bin/land-pr 9 > l.log &", "# land it\nland-pr 9",
                                 "timeout 600 land-pr 9", "bash -lc 'cd /x; land-pr 9'", "X=1 land-pr \\\n 9", "(land-pr 9)", "ssh box-1 'cd /x && land-pr 9'",
                                 "ssh -o BatchMode=yes u@box-1 land-pr 9", "out=$(land-pr 9); echo $out", "if land-pr 9; then ls; fi",
                                 "cat <<'E' > b.md\nhello\nE\nland-pr 9")):
            self.assertIsNone(self.bash(cmd, tid=f"w{i}")[0], cmd)
            self.assertEqual(len(self.rows()), i + 1, cmd)

    # Harmless lines from real daily use (git, gh, grep, editors, viewers, scripts that only mention the tool names): none is a step.
    DAILY = ("ls -la", "cat ~/bin/land-pr", "grep -n land-pr 9 x.md", "echo land-pr 9", "land-pr --help", "land-pr",
             "git commit -m 'land-pr 9\nland-pr 9'", "cat <<'E' > brief.md\nland-pr 9\nE", "card-tool move XLI-1 Backlog",
             "card-tool get XLI-1", "grep ship-it " + B, "echo 'unclosed land-pr 9", "vim land-pr 9", "ssh box-1 cat /root/bin/land-pr 9",
             f"ssh box-1 'grep ship-it {B} log'", "sudo cat land-pr 9", "rg -n 'land-pr 9' .", "ls # land-pr 9",
             "git log --oneline -- bin/land-pr", "git add bin/land-pr bin/ship-it", "git diff main -- ~/bin/land-pr",
             "git commit -m 'fix land-pr 9 and card-tool move XLI-3 Done'", "git push deploy trial/land-pr-9",
             "git log -S'ship-it' --oneline | head -5", "gh pr view 9 --json title,headRefName", "gh pr checks 9",
             "gh pr create --title 'land-pr 9' --body-file /tmp/b.md", "grep -rn card-tool move ~/bin", "grep -rn 'ship-it' ~/x/ops | head",
             "nano ~/bin/ship-it", "code ~/bin/land-pr", "less ~/bin/card-tool", "which land-pr", "type ship-it", "man land-pr",
             "bash -n ~/bin/land-pr", "shellcheck ~/bin/ship-it", "chmod +x ~/bin/land-pr", "cp ~/bin/land-pr ~/trash/land-pr.bak",
             "diff ~/bin/land-pr ~/trash/land-pr.bak", "wc -l ~/bin/land-pr ~/bin/ship-it", "tail -f ~/logs/ship-it.log",
             "ls ~/bin | grep land-pr", "echo $(cat ~/bin/land-pr)", "land-pr-notes.sh 9", "./land-pr.sh 9", "xland-pr 9",
             "python3 -I -m pytest -q test/test_land-pr.py", "for f in land-pr ship-it; do head -3 ~/bin/$f; done",
             "head -20 ~/bin/card-tool && echo land-pr 9", "tmux send-keys 'land-pr 9' C-m", "cd ~/x && git status --short",
             "find ~/bin -name 'land-pr*' -o -name 'ship-it*'", "sed -n 1,20p ~/bin/ship-it", "stat ~/bin/card-tool")

    def test_g5_any_other_command_is_untouched(self):
        self.refuse = RULE
        self.assertGreaterEqual(len(self.DAILY), 15 + 17)
        for cmd in self.DAILY:
            self.assertEqual(self.bash(cmd), (None, "", ""), cmd)
        self.assertEqual((self.posts, self.gh, self.flag), ([], [], []), "no row, no GitHub call, no switch ask")
        self.assertEqual(self.bash("land-pr 9")[0], "deny", "(the same folder does stop a real one)")

    def test_g5b_the_real_xpm_file_leaves_daily_commands_alone(self):
        self.conf(json.dumps(XPM))
        self.refuse = RULE
        for cmd in ("git log --oneline -- ~/bin/xpm-land-pr", "grep -rn linear-card ~/x/CLAUDE.md", "~/bin/linear-card get XLI-1165",
                    "linear-card comment XLI-1165 'xpm-land-pr 9 done'", "linear-card move XLI-1165 Backlog", "linear-card comments XLI-1165",
                    "cat ~/bin/xlive-deploy-x1", "vim ~/bin/xpm-land-pr", "git diff -- ~/bin/linear-card", "ls ~/bin | grep xlive-deploy",
                    "sudo -n /root/bin/xlive-deploy-x1 --help", "ssh x-live-1 'tail -50 /var/log/xlive-deploy.log'",
                    "gh pr list --repo senoff/x-live --state merged --limit 5", "bash -n ~/bin/xlive-deploy-x1",
                    "echo xpm-land-pr 9 && echo linear-card move XLI-1 Done", "ssh x-live-1 cat /root/bin/xlive-deploy-x1 " + A):
            self.assertEqual(self.bash(cmd), (None, "", ""), cmd)
        self.assertEqual((self.posts, self.gh, self.flag), ([], [], []))
        self.assertEqual(self.bash("~/bin/xpm-land-pr 869")[0], "deny", "(the real lander line is a step)")
        self.assertEqual(self.bash("linear-card move XLI-1165 Done", tid="t2")[0], "deny", "(and so is a close)")

    def test_g6_a_value_it_cannot_read_or_two_steps_is_refused_plainly(self):
        for cmd in ("land-pr $P", "ship-it $(git rev-parse HEAD)", 'ship-it "$sha"', "ship-it abcdef1", f"land-pr 9 && ship-it {B}",
                    "for p in 1 2; do land-pr $p; done"):
            deny, why, _ = self.bash(cmd)
            self.assertEqual(deny, "deny", cmd)
            self.assertIn("one step per command", why)
        self.assertEqual(self.posts, [])

    def test_g7_no_card_found_runs_with_no_row_and_no_dds_card(self):
        """XLI-1251 (PT simple shape step 2): the deploy's cards come from the server join, never from an agent. A step whose card
        GitHub does not name is not refused and writes no row; DDS_CARD is not read (no agent types a card)."""
        self.pull = {"title": "tidy", "head": {"sha": A, "ref": "tidy"}}
        self.assertEqual(self.bash("land-pr 9"), (None, "", ""))
        self.assertEqual(self.bash(f"ship-it {B}", tid="t2"), (None, "", ""), "a plain deploy with no card named")
        self.conf(json.dumps(XPM))
        self.assertEqual(self.bash(f"sudo -n /root/bin/xlive-deploy-x1 {B}", tid="t3"), (None, "", ""), "the real door line")
        self.assertEqual(self.rows(), [])
        self.conf(json.dumps(CONF))
        self.pull = {"title": "XLI-77: a thing", "head": {"sha": A, "ref": "xli-77"}}
        self.assertIsNone(self.bash("DDS_CARD=XLI-8 land-pr 9", tid="t4")[0])
        self.assertEqual([(r["card"], r["head"]) for r in self.rows()], [("XLI-77", A)], "GitHub names the card, DDS_CARD does not")
        with open(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "parts", "comp_t_24.py")) as f:
            self.assertNotIn("DDS_CARD", f.read(), "the refusal and its DDS_CARD line are gone")

    def test_g8_fails_open_and_says_so_once(self):
        for name, sid in (("down", "s-a"), ("gh", "s-b"), ("status", "s-c"), ("flag", "s-d")):
            self.down, self.status = name == "down", 404 if name == "status" else None
            self.pull = None if name == "gh" else {"title": "XLI-77", "head": {"sha": A, "ref": "x"}}
            if name == "flag":
                ds.dogfood_on = lambda n: False
            first, second = self.bash("land-pr 9", session_id=sid), self.bash("land-pr 9", tid="t2", session_id=sid)
            self.assertEqual((first[0], second), (None, (None, "", "")), name)
            self.assertIn("was not checked", first[2], name)

    def test_g9_a_retry_after_the_fix_goes_through(self):
        self.refuse = RULE
        self.assertEqual(self.bash("land-pr 9", tid="t1")[0], "deny")
        self.refuse = None
        self.assertIsNone(self.bash("land-pr 9", tid="t2")[0])
        self.assertEqual([r["step_id"] for r in self.rows()], ["XLI-77/merge/t1", "XLI-77/merge/t2"])

    def test_g10_no_file_a_bad_file_or_a_folder_not_kept_does_nothing(self):
        self.refuse = RULE
        for text in ("", "{", "[]", '{"steps": 3}', '{"steps": [{"step": "merge"}, 7]}'):
            self.conf(text)
            self.assertIsNone(self.bash("land-pr 9")[0], text)
        self.conf(json.dumps(CONF))
        ds.write_private(ds.CONSENT_PATH, json.dumps({"keep": {}, "no": {}}))
        self.assertIsNone(self.bash("land-pr 9")[0])
        self.assertEqual((self.posts, self.flag), ([], []))
        ds.record_consent([self.folder], [])
        ds.record_keep_all(True, "typed")
        self.assertEqual(self.bash("land-pr 9")[0], "deny", "(the same folder, kept again, stops it)")

    def test_g11_no_command_text_leaves(self):
        self.bash("cd /secret-zq && TOKEN=zq-77 land-pr 9 --why zq-88")
        self.assertEqual(len(self.rows()), 1)
        self.assertNotIn("zq", json.dumps(self.posts) + json.dumps(self.gh))

    def test_g12_the_check_costs_a_normal_command_almost_nothing(self):
        gate = getattr(ds, "step_gate", lambda inp: None)  # a guard: green at the base (nothing to cost), bounded after
        inp = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": self.folder, "tool_name": "Bash", "tool_use_id": TID,
               "tool_input": {"command": "cat land-pr; " + "echo a b c; " * 2000}}
        t = time.time()
        self.assertIsNone(gate(inp))
        named = time.time() - t
        inp["tool_input"]["command"] = "ls -la"
        t = time.time()
        for _ in range(100):
            gate(inp)
        plain = (time.time() - t) / 100
        print(f"TIMING named, 22 KB line: {named * 1000:.1f} ms; a command naming no step: {plain * 1000:.2f} ms")
        self.assertLess(named, 0.5)
        self.assertLess(plain, 0.02)

    # PM ruling Q2 (card XLI-1165): DDS_EXEMPT=<reason> before the command fills the row's exempt cell, as given.
    def test_q1_a_close_with_an_exempt_reason_saves_a_row_with_exempt_and_no_head(self):
        self.assertIsNone(self.bash("DDS_EXEMPT=no-commit card-tool move XLI-6 Done")[0])
        self.assertEqual(len(self.rows()), 1)
        r = self.rows()[0]
        self.assertEqual((r["step_id"], r["card"], r["step"], r["exempt"]), (f"XLI-6/close/{TID}", "XLI-6", "close", "no-commit"))
        self.assertFalse(r.get("head"), "no head: the close had no deploy here")

    def test_q2_a_made_up_reason_is_sent_as_given_and_never_judged(self):
        for i, reason in enumerate(("red-main-fix", "docs-only-skip", "because I said so, zq 9", "x" * 40)):
            self.assertIsNone(self.bash(f"DDS_EXEMPT='{reason}' land-pr 9", tid=f"e{i}")[0], reason)
            self.assertEqual([r.get("exempt") for r in self.rows()][i:], [reason])
        self.assertEqual(self.rows()[0]["pr"], "9")
        self.assertEqual(self.rows()[0]["head"], A, "the PR's own head stays")
        self.refuse = RULE
        deny, why, _ = self.bash("DDS_EXEMPT=whatever land-pr 9", tid="e9")
        self.assertEqual(deny, "deny", "the workbook's rules judge the reason, and may refuse it")
        self.assertIn(RULE, why)

    def test_q3_a_row_without_the_variable_has_no_exempt_cell(self):
        self.assertIsNone(self.bash("land-pr 9", tid="n1")[0])
        self.assertIsNone(self.bash("DDS_EXEMPT= land-pr 9", tid="n2")[0])
        self.assertIsNone(self.bash("land-pr 9 DDS_EXEMPT=late", tid="n3")[0], "after the command it is the command's own word")
        self.assertEqual([("exempt" in r) for r in self.rows()], [False, False, False])

    def test_q4_the_variable_never_reaches_the_commands_words_or_a_log(self):
        self.assertIsNone(self.bash("DDS_EXEMPT=zq-reason-5 card-tool move XLI-6 Done")[0], "it still matches with the variable in front")
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(self.rows()[0]["card"], "XLI-6", "the variable took no place among the command's words")
        sent = [{k: v for k, v in r.items() if k != "exempt"} for r in self.rows()]
        self.assertNotIn("zq-reason-5", json.dumps(sent) + json.dumps([{k: v for k, v in b.items() if k != "rows"} for b in self.posts])
                         + json.dumps(self.gh))
        self.refuse = RULE
        _, why, ctx = self.bash("DDS_EXEMPT=zq-reason-5 land-pr 9", tid="t2")
        self.assertNotIn("zq-reason-5", why + ctx, "not echoed back")
        seen = []
        for root, _dirs, files in os.walk(os.path.dirname(ds.CONSENT_PATH) or self.folder):
            for name in files:
                try:
                    with open(os.path.join(root, name), errors="replace") as f:
                        if "zq-reason-5" in f.read():
                            seen.append(os.path.join(root, name))
                except OSError:
                    pass
        self.assertEqual(seen, [], "no state file, log or note keeps the reason")

    # XLI-1167 (card B): a hardened rule's flag on the step row's own save stops the command.
    FLAG = {"index": 0, "rule": "EPM-5: close needs prod PASS", "rule_id": "r9",
            "reason": "rule EPM-5: close needs prod PASS (soft): 0 prove rows, needs 1. Saved anyway."}

    def test_h1_a_hardened_flag_stops_the_command_and_ends_the_row(self):
        self.flagged = [self.FLAG]
        deny, why, _ = self.bash("land-pr 9")
        self.assertEqual(deny, "deny")
        self.assertIn("EPM-5: close needs prod PASS", why)
        self.assertIn("0 prove rows", why)
        ended = [r for r in self.rows() if r.get("result")]
        self.assertEqual([(r["step_id"], r["result"]) for r in ended], [(f"XLI-77/merge/{TID}", "blocked EPM-5")])
        self.assertFalse(os.path.exists(ds._step_run_path(TID)), "no step-run note: the command never ran")
        trips = [r for b in self.posts if b.get("tab") == "Rule trips" for r in b["rows"]]
        self.assertEqual([(r["rule_id"], r["outcome"]) for r in trips], [("EPM-5", "block")])

    def test_h2_an_unhardened_flag_runs_and_writes_a_flag_trip(self):
        self.flagged = [self.FLAG]
        self.hard([])
        self.assertIsNone(self.bash("land-pr 9")[0])
        self.assertTrue(os.path.exists(ds._step_run_path(TID)))
        trips = [r for b in self.posts if b.get("tab") == "Rule trips" for r in b["rows"]]
        self.assertEqual([(r["rule_id"], r["outcome"]) for r in trips], [("EPM-5", "flag")])

    def test_h3_an_exempt_row_with_no_flag_runs(self):
        self.assertIsNone(self.bash("DDS_EXEMPT=no-commit card-tool move XLI-6 Done")[0])
        self.assertEqual([b for b in self.posts if b.get("tab") == "Rule trips"], [])

    def test_h4_a_bad_rules_file_runs_the_command(self):
        self.flagged = [self.FLAG]
        with open(ds.PROCESS_RULES_PATH, "w") as f:
            f.write("{")
        self.assertIsNone(self.bash("land-pr 9")[0])


if __name__ == "__main__":
    unittest.main()
