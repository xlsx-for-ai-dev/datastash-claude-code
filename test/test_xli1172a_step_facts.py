#!/usr/bin/env python3
"""XLI-1172a (cut 1, plugin part; plan ops/plans/xli-1172-cut1-plan.md P1 a-e, release 1.1.22): the facts the process rules need.
a. a recorded command's PostToolUse / PostToolUseFailure writes ended and result "exit <code>" on its row (by tool_use_id);
b. a merge that exited 0 starts a background run that writes merged, head_diff and merged_diff (hashes and shas only);
c. a review verdict with a 40-hex head gets diff_hash on its row (background);
d. the helper's finish row gets branch and head from its folder's git;
e. SessionEnd ends this session's never-stopped helper rows as "gone".
diff_hash = sha256 of the sorted "diff --git" and +/- lines (no ---/+++ headers, no context). A fake http and a fake gh only.
Run: python3 -m pytest -q test/test_xli1172a_step_facts.py"""
import hashlib
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1139b_helper_finish as hf  # noqa: E402
from test_status import ds  # noqa: E402

A, M, P = "a" * 40, "c" * 40, "d" * 40  # the PR head, the merge commit, main before the merge
PASS = f"opus review: PASS at {A}"
STEPS_CONF = {"steps": [{"step": "merge", "run": "land-pr {pr}", "repo": "o/r"}]}
DIFF = "diff --git a/x.py b/x.py\nindex 1..2 100644\n--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n keep\n-old\n+new\n more\n"
DIFF_OTHER_CONTEXT = "diff --git a/x.py b/x.py\nindex 9..8 100644\n--- a/x.py\n+++ b/x.py\n@@ -40,3 +40,3 @@\n other\n-old\n+new\n lines\n"
DIFF_CHANGED = DIFF.replace("+new", "+newer")


class StepFacts(hf.HelperFinish):
    def setUp(self):
        super().setUp()
        self.spawned, self.diffs, self.gh = [], {}, []
        self.saved["_trk_gh"] = ds._trk_gh
        self.old_spawn = getattr(ds, "_step_spawn", None)
        self.merged = True
        self.old_diff = getattr(ds, "_trk_gh_diff", None)
        ds._step_spawn = lambda inp, job: self.spawned.append(job)

        def gh(args, body=None, timeout=30):
            self.gh.append(args[0])
            if args[0].endswith("/pulls/9"):
                return {"title": "XLI-77: a thing", "merged": self.merged, "merge_commit_sha": M, "head": {"sha": A, "ref": "xli-77"}, "base": {"ref": "main"}}
            if args[0].endswith("/commits/" + M):
                return {"parents": [{"sha": P}, {"sha": A}]}
            if args[0] == "repos/o/r":
                return {"default_branch": "main"}
            raise OSError("gh refused")
        ds._trk_gh = gh
        ds._trk_gh_diff = lambda path: self.diffs[path]
        with open(os.path.join(self.folder, ".datastash-steps.json"), "w") as f:
            f.write(json.dumps(STEPS_CONF))

    def tearDown(self):
        ds._step_spawn, ds._trk_gh_diff = self.old_spawn, self.old_diff
        super().tearDown()

    def command(self, event="PreToolUse", tid="toolu_cmd1", cmd="~/bin/land-pr 9", **extra):
        inp = {"hook_event_name": event, "session_id": hg.SID, "cwd": self.folder, "tool_name": "Bash", "tool_use_id": tid,
               "tool_input": {"command": cmd}, **extra}
        return self.hook(ds.cmd_agent_tool, inp)

    def ends(self):
        return [r for r in self.rows(hg.STEPS) if "ended" in r]

    # a
    def test_a_a_merge_commands_end_row_says_exit_0(self):
        self.command("PreToolUse")
        self.command("PostToolUse", tool_response={"stdout": "merged"})
        e = self.ends()
        self.assertEqual([(r["step_id"], r["result"]) for r in e], [("XLI-77/merge/toolu_cmd1", "exit 0")])
        self.assertRegex(e[0]["ended"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_a_failed_command_says_its_exit_code_and_starts_no_facts_run(self):
        self.command("PreToolUse")
        self.command("PostToolUseFailure", error="Exit code 3\nboom")
        self.assertEqual([r["result"] for r in self.ends()], ["exit 3"])
        self.assertEqual(self.spawned, [])

    def test_a_every_command_row_says_its_repo(self):
        self.command("PreToolUse")
        self.assertEqual([r.get("repo") for r in self.rows(hg.STEPS) if r.get("step") == "merge"], ["o/r"])

    def test_a_a_command_that_was_not_recorded_has_no_end(self):
        self.command("PostToolUse", tid="toolu_other")
        self.assertEqual(self.ends(), [])

    # b
    def test_b_a_merge_that_exited_0_starts_the_facts_run(self):
        self.command("PreToolUse")
        self.command("PostToolUse")
        self.assertEqual(self.spawned, [{"kind": "merge", "step_id": "XLI-77/merge/toolu_cmd1", "repo": "o/r", "pr": "9"}])

    def test_b_the_facts_run_writes_merged_head_diff_and_merged_diff(self):
        self.diffs = {f"repos/o/r/compare/{P}...{A}": DIFF, f"repos/o/r/compare/{P}...{M}": DIFF_OTHER_CONTEXT}
        sid = "XLI-77/merge/toolu_cmd1"
        inp = {"hook_event_name": "PostToolUse", "session_id": hg.SID, "cwd": self.folder,
               "step_job": {"kind": "merge", "step_id": sid, "repo": "o/r", "pr": "9"}}
        self.hook(ds.cmd_step_facts, inp)
        r = [x for x in self.rows(hg.STEPS) if "merged" in x][0]
        h = ds.diff_hash("o/r", P, A)
        self.assertEqual((r["step_id"], r["merged"], r["head_diff"], r["merged_diff"]), (sid, M, h, h))

    def test_b_a_diff_github_will_not_give_leaves_the_hash_blank(self):
        sid = "XLI-77/merge/toolu_cmd1"
        self.hook(ds.cmd_step_facts, {"hook_event_name": "PostToolUse", "session_id": hg.SID, "cwd": self.folder,
                                      "step_job": {"kind": "merge", "step_id": sid, "repo": "o/r", "pr": "9"}})
        r = [x for x in self.rows(hg.STEPS) if "merged" in x][0]
        self.assertEqual((r["head_diff"], r["merged_diff"]), ("", ""))

    def test_b_diff_hash_ignores_context_and_headers_but_sees_a_changed_line(self):
        self.diffs = {f"repos/o/r/compare/{P}...{A}": DIFF, f"repos/o/r/compare/{P}...{M}": DIFF_OTHER_CONTEXT,
                      "repos/o/r/compare/x...y": DIFF_CHANGED}
        self.assertEqual(ds.diff_hash("o/r", P, A), ds.diff_hash("o/r", P, M))
        self.assertNotEqual(ds.diff_hash("o/r", P, A), ds.diff_hash("o/r", "x", "y"))
        self.assertRegex(ds.diff_hash("o/r", P, A), r"^[0-9a-f]{64}$")

    # c
    def test_c_a_pass_verdict_at_a_sha_starts_the_review_diff_run(self):
        self.spawn()
        self.stop(PASS)
        self.assertEqual(self.spawned, [{"kind": "review", "step_id": f"XLI-1139/build/{hg.TID}", "repo": "o/r", "head": A}])

    def test_c_the_review_run_writes_diff_hash(self):
        self.diffs = {f"repos/o/r/compare/main...{A}": DIFF}
        sid = f"XLI-1139/build/{hg.TID}"
        self.hook(ds.cmd_step_facts, {"hook_event_name": "SubagentStop", "session_id": hg.SID, "cwd": self.folder,
                                      "step_job": {"kind": "review", "step_id": sid, "repo": "o/r", "head": A}})
        r = [x for x in self.rows(hg.STEPS) if "diff_hash" in x]
        self.assertEqual([(x["step_id"], x["diff_hash"]) for x in r], [(sid, ds.diff_hash("o/r", "main", A))])

    def test_c_a_stop_with_no_head_starts_no_run(self):
        self.spawn()
        self.stop("opus review: PASS at the plan")
        self.assertEqual(self.spawned, [])

    # d
    def test_d_the_finish_row_gets_branch_and_head_from_the_helpers_folder(self):
        repo = os.path.join(self.folder, "wt")
        os.makedirs(repo)
        for args in (["init", "-q", "-b", "xli-77"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", repo, *args], check=True)
        sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.spawn()
        t = os.path.join(self.folder, "agent-a1.jsonl")
        with open(t, "w") as f:
            f.write(json.dumps({"type": "user", "cwd": self.folder, "message": {"role": "user", "content": hg.BRIEF}}) + "\n")
            f.write(json.dumps({"type": "assistant", "cwd": repo, "message": {"role": "assistant", "content": []}}) + "\n")
        self.stop("builder done, no sha here", path=t)
        e = self.ends()[0]
        self.assertEqual((e["branch"], e["head"]), ("xli-77", sha))

    def test_d_a_verdicts_own_head_wins_over_git(self):
        self.spawn()
        self.stop(PASS)
        self.assertEqual(self.ends()[0]["head"], A)

    # e
    def test_e_session_end_closes_this_sessions_open_helper_rows_as_gone(self):
        self.spawn()
        self.hook(ds.cmd_end, {"hook_event_name": "SessionEnd", "session_id": hg.SID, "cwd": self.folder})
        self.assertEqual(self.spawned, [{"kind": "gone", "step_ids": [f"XLI-1139/build/{hg.TID}"]}])

    def test_e_the_gone_run_writes_ended_and_result_gone(self):
        sid = f"XLI-1139/build/{hg.TID}"
        self.hook(ds.cmd_step_facts, {"hook_event_name": "SessionEnd", "session_id": hg.SID, "cwd": self.folder,
                                      "step_job": {"kind": "gone", "step_ids": [sid]}})
        self.assertEqual([(r["step_id"], r["result"]) for r in self.ends()], [(sid, "gone")])

    def test_e_a_helper_that_stopped_is_not_gone(self):
        self.spawn()
        self.stop(PASS)
        self.spawned.clear()
        self.hook(ds.cmd_end, {"hook_event_name": "SessionEnd", "session_id": hg.SID, "cwd": self.folder})
        self.assertEqual(self.spawned, [])

    def test_e_another_sessions_helper_is_left_alone(self):
        self.spawn()
        self.hook(ds.cmd_end, {"hook_event_name": "SessionEnd", "session_id": "other-session", "cwd": self.folder})
        self.assertEqual(self.spawned, [])

    # review follow-ups 1, 2 and 5
    def test_e_session_end_asks_no_flag_in_the_hook_and_the_gone_run_asks_it(self):
        self.spawn()
        n = len(self.asked)
        self.hook(ds.cmd_end, {"hook_event_name": "SessionEnd", "session_id": hg.SID, "cwd": self.folder})
        self.assertEqual(len(self.asked), n, "the flag ask (a network wait) is not in the SessionEnd hook")
        self.assertEqual(len(self.spawned), 1)
        ds.dogfood_on = lambda name: False
        self.hook(ds.cmd_step_facts, {"hook_event_name": "SessionEnd", "session_id": hg.SID, "cwd": self.folder,
                                      "step_job": {"kind": "gone", "step_ids": ["XLI-1139/build/t"]}})
        self.assertEqual(self.ends(), [], "flag off: the background run writes nothing")

    def test_b_a_merge_command_that_did_not_merge_records_no_merged_fact(self):
        self.merged = False
        self.hook(ds.cmd_step_facts, {"hook_event_name": "PostToolUse", "session_id": hg.SID, "cwd": self.folder,
                                      "step_job": {"kind": "merge", "step_id": "XLI-77/merge/toolu_cmd1", "repo": "o/r", "pr": "9"}})
        self.assertEqual([x for x in self.rows(hg.STEPS) if "merged" in x or "head_diff" in x], [])

    def test_b_the_spawn_sends_the_child_no_tool_output(self):
        ds._step_spawn = self.old_spawn
        sent = []

        class P:
            class stdin:
                write = staticmethod(lambda b: sent.append(b))
                close = staticmethod(lambda: None)
        real = ds.subprocess.Popen
        ds.subprocess.Popen = lambda *a, **k: P()
        try:
            ds._step_spawn({"hook_event_name": "PostToolUse", "session_id": hg.SID, "cwd": "/x", "tool_response": {"stdout": "Z" * 500000},
                            "tool_input": {"command": "q" * 5000}, "error": "E" * 9999}, {"kind": "gone", "step_ids": []})
        finally:
            ds.subprocess.Popen = real
        got = json.loads(sent[0])
        self.assertLess(len(sent[0]), 2000)
        self.assertEqual((got["session_id"], got["cwd"], got["step_job"]["kind"]), (hg.SID, "/x", "gone"))
        self.assertTrue(not {"tool_response", "tool_input", "error"} & set(got))


for _n in dir(hf.HelperFinish):  # the parent's own tests run in their own file
    if _n.startswith("test_") and _n not in StepFacts.__dict__:
        setattr(StepFacts, _n, None)

if __name__ == "__main__":
    unittest.main()
