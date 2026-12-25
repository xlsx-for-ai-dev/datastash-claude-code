#!/usr/bin/env python3
"""XLI-1207 (XLI-1183d1; plan ops/plans/xli-1183-plan.md v8, section 1183d1 and PC, rulings R7 and R8): `dds step CARD STEP`.
Written blind from the card: the wrapper asks dds to clear the step, writes a local record BEFORE it runs the cleared
argv, runs it (shell off, in the folder's git top level), posts the fact (post contract PC), deletes the record once
the fact is accepted, and exits 0 ok / 1 refused / 2 ran and failed / 3 unreachable, nothing ran / 4 usage / 5 ran,
not recorded. `--ping` is one read-only reachability GET. Unreachable: the cached step list runs with --pr/--sha.
Only HTTP is faked (ds.http, the plugin's api seam); the cleared command is a real child process (a tiny python
script that records what it saw), so shell, cwd, environment and ~ expansion are proved on a real process.
Assumed list shape (the plan does not fix it; the card needs a PM ruling): a JSON list of
{"step", "kind": "run"|"helper", "argv": [template...], "pass_word": str|None, "minutes": int}.
Run: python3 -m pytest -q test/test_xli1183d1_step.py"""
import hashlib
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402

CLEAR = "/api/v1/agent/job/clear"
ROWS = "/api/v1/agent/rows"
FEATURES = "/api/v1/features"
FACTS = "Job facts"
WB = ts.WB
REPO = "senoff/x-live"
REPO2 = "senoff/other"
SHA = "ab" * 20
SHA2 = "cd" * 20
CODE = "c0de" * 8  # 32 hex
PY = sys.executable
ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
OUT_SECRET = "zq-out-secret-4417"
PLUGIN_PARTS = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "parts")
# the child command: records what it saw (cwd, argv, env, the local record files at that moment), prints, exits
CHILD_SRC = r'''
import glob, json, os, sys
out, code, say, state = sys.argv[1:5]
snap = {}
for p in glob.glob(os.path.join(state, "stepcmd-run-*.json")):
    snap[os.path.basename(p)] = open(p).read()
json.dump({"cwd": os.getcwd(), "argv": sys.argv[1:], "env": dict(os.environ), "snap": snap}, open(out, "w"))
sys.stdout.write(say + "\n")
sys.stdout.flush()
if len(sys.argv) > 5 and sys.argv[5].startswith("cat:"):
    sys.stdout.write(open(sys.argv[5][4:]).read() + "\n")
    sys.stdout.flush()
if len(sys.argv) > 5 and sys.argv[5] == "kill-parent":
    os.kill(os.getppid(), 9)
sys.exit(int(code))
'''


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class StepBase(ts.Base):
    def setUp(self):
        super().setUp()
        self.scratch = os.path.realpath(ts.harness.tmpdir(self, prefix="step-", dir=ts.TMP))
        self.child = os.path.join(self.scratch, "child.py")
        self.out = os.path.join(self.scratch, "child-out.json")
        with open(self.child, "w") as f:
            f.write(CHILD_SRC)
        self.reqs = []  # every request the wrapper made: dicts
        self.down = None  # an exception every request raises
        self.nonjson = False  # every request answers 200 with a non-JSON body
        self.clear_fn = lambda body: self.cleared()
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "inserted", "key": "k"}]}
        self.features_fn = lambda: (200, "application/json", json.dumps({"features": ["process-steps"]}))
        self.asked = []
        for k in ("dogfood_on", "_dogfood_names", "step_gate"):
            self.saved[k] = getattr(ds, k)
        had = hasattr(ds, "STEPCMD_POST_RETRY_WAITS")  # XLI-1358: no real waits between in-place post tries
        old = getattr(ds, "STEPCMD_POST_RETRY_WAITS", None)
        ds.STEPCMD_POST_RETRY_WAITS = (0, 0)
        self.addCleanup(lambda: setattr(ds, "STEPCMD_POST_RETRY_WAITS", old) if had else delattr(ds, "STEPCMD_POST_RETRY_WAITS"))
        ds.dogfood_on = lambda name: self.asked.append(name) or True
        ds._dogfood_names = lambda *a, **k: self.asked.append("_dogfood_names") or frozenset({"process-steps"})

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, **kw):
            self.reqs.append({"method": method, "path": path, "key": key, "body": json.loads(json.dumps(body)), "timeout": timeout})
            if self.down is not None:
                raise self.down
            if self.nonjson:
                return 200, "text/html", "<html>gateway</html>"
            if path == CLEAR:
                return 200, "application/json", json.dumps(self.clear_fn(body))
            if path == ROWS and method == "POST":
                return 200, "application/json", json.dumps(self.post_fn(body))
            if path == FEATURES:
                return self.features_fn()
            return 200, "application/json", json.dumps({"ok": True})
        ds.http = fake_http
        self.popens = []
        real = subprocess.Popen
        outer = self

        class Spy(real):
            def __init__(s, *a, **k):
                outer.popens.append((a, k))
                super().__init__(*a, **k)
        subprocess.Popen = Spy
        self.addCleanup(setattr, subprocess, "Popen", real)
        self.use_git_folder()

    # ---- folders
    def use_git_folder(self):
        top = os.path.realpath(ts.harness.tmpdir(self, prefix="top-", dir=ts.TMP))
        sub = os.path.join(top, "pkg", "sub")
        os.makedirs(sub)
        subprocess.run(["git", "init", "-q", top], check=True)
        self.use_folder(sub)
        self.top = top

    def use_folder(self, folder):
        ds.write_private(ds.conf_path("web-app"), json.dumps({"name": "web-app", "workbook_id": WB, "projects": [folder]}))
        ds.record_consent([folder], [])
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        self.session_in(folder)
        self.folder = folder

    # ---- the clear answer and the list
    def lst(self):
        sub = [PY, self.child, self.out]
        return [
            {"step": "merge", "kind": "run", "argv": sub + ["0", "MERGED {pr}", ds.STATE, "{pr}", "{sha}"], "pass_word": "MERGED", "minutes": 30},
            {"step": "deploy", "kind": "run", "argv": sub + ["0", "DEPLOYED {merge}", ds.STATE, "{merge}"], "pass_word": None, "minutes": 10},
            {"step": "prove", "kind": "run", "argv": sub + ["0", "PROVED", ds.STATE], "pass_word": "PROVED", "minutes": 5},
            {"step": "build", "kind": "helper", "pass_word": None, "minutes": 60},
        ]

    def cmd_argv(self, code=0, say="MERGED 123", *extra):
        return [PY, self.child, self.out, str(code), say, ds.STATE, *extra]

    def cleared(self, step="merge", argv=None, cards=("XLI-77",), repo=REPO, pr=42, sha_=SHA, code=CODE, lst=None):
        return {"cleared": True, "code": code, "argv": argv if argv is not None else self.cmd_argv(), "cards": list(cards),
                "step": step, "repo": repo, "pr": pr, "sha": sha_, "expires": "2026-12-20T20:00:00Z",
                "list": lst if lst is not None else self.lst()}

    # ---- running
    def step(self):
        fn = ds.command_table().get("step")
        self.assertIsNotNone(fn, "command_table() has no 'step' entry (cmd_step from parts/comp_t_29.py)")
        return fn

    def run_step(self, *args):
        """(exit code, everything printed: python-level and the process's own stdout and stderr)."""
        fn = self.step()
        saved = [os.dup(1), os.dup(2)]
        tf = tempfile.TemporaryFile()
        os.dup2(tf.fileno(), 1)
        os.dup2(tf.fileno(), 2)
        try:
            rc, out, err = self.run_cmd(fn, list(args))
        finally:
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(saved[0])
            os.close(saved[1])
        tf.seek(0)
        return rc, out + err + tf.read().decode("utf-8", "replace")

    def ran(self):
        if not os.path.exists(self.out):
            return None
        with open(self.out) as f:
            return json.load(f)

    def reset(self):
        self.reqs.clear()
        self.popens.clear()
        if os.path.exists(self.out):
            os.remove(self.out)

    def prime(self, repo=REPO, lst=None, card="XLI-70", step="prove"):
        """One answered clear that runs: it caches the repo's list. Then the request log starts over."""
        self.clear_fn = lambda body: self.cleared(step, self.cmd_argv(0, "PROVED"), (card,), repo, None, None, lst=lst)
        rc, text = self.run_step(card, step)
        self.assertEqual(rc, 0, text)
        self.reset()

    def of(self, path):
        return [r for r in self.reqs if r["path"] == path]

    def posts(self):
        return [r["body"]["rows"][0] if "rows" in r["body"] else r["body"]["row"] for r in self.of(ROWS)]

    def record_files(self):
        return sorted(n for n in os.listdir(ds.STATE) if n.startswith("stepcmd-run-"))

    def records(self):
        out = []
        for n in self.record_files():
            with open(os.path.join(ds.STATE, n)) as f:
                out.append(json.load(f))
        return out

    def assertNothingRan(self, text=""):
        self.assertIsNone(self.ran(), "the command ran, but nothing should have run. " + text)
        self.assertEqual(self.record_files(), [], "a record was written, but nothing ran")
        self.assertEqual(self.of(ROWS), [], "a fact was posted, but nothing ran")

    def say(self, *args):
        """run_step plus the child's seen-record."""
        rc, text = self.run_step(*args)
        return rc, text, self.ran()


class Exists(unittest.TestCase):
    """The names the plan fixes. Red existence asserts, not stubs (step 4)."""

    def test_part_file_and_names(self):
        self.assertTrue(os.path.isfile(os.path.join(PLUGIN_PARTS, "comp_t_29.py")), "parts/comp_t_29.py is missing")
        with open(os.path.join(PLUGIN_PARTS, "MANIFEST")) as f:
            self.assertIn("comp_t_29", f.read().split())
        for name in ("cmd_step", "stepcmd_reachable", "stepcmd_list"):
            self.assertTrue(callable(getattr(ds, name, None)), f"{name} is not defined by the plugin")
        self.assertIn("step", ds.command_table(), "command_table has no 'step' entry")
        self.assertIs(ds.command_table().get("step"), getattr(ds, "cmd_step", None))

    def test_the_hook_files_are_not_edited(self):
        """No edit to comp_t_24 (step_gate is unchanged in cut 1). comp_t_23.py is not pinned any more: XLI-1210 owns it per
        plan v8 (PM ruling on XLI-1210, 12-20); every other hook file keeps its pin."""
        got = {}
        for n in ("comp_t_24.py",):
            with open(os.path.join(PLUGIN_PARTS, n), "rb") as f:
                got[n] = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(got, {"comp_t_24.py": "028de841ed35fad3e14ec004233f3647aaa121dcd347e07b4eea2be284eeb262"})


class Cleared(StepBase):
    """Exit 0 and the flow of a cleared step."""

    def test_clear_call_and_key(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        calls = self.of(CLEAR)
        self.assertEqual(len(calls), 1, "exactly one clear call")
        self.assertEqual(calls[0]["method"], "POST")
        self.assertEqual(calls[0]["body"], {"workbook_id": WB, "job": "XLI-77", "step": "merge"})
        self.assertEqual(calls[0]["key"], "ldgr_ag_test", "the call goes with this folder's agent key")

    def test_runs_the_argv_in_the_git_top_level_without_a_shell(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "the cleared argv was never run")
        self.assertEqual(os.path.realpath(saw["cwd"]), self.top, "cwd is the git top level, not the agent's subfolder")
        self.assertEqual(saw["argv"][:4], [self.out, "0", "MERGED 123", ds.STATE])
        for a, k in self.popens:
            self.assertFalse(k.get("shell"), f"a process was started with a shell: {a!r}")
        mine = [(a, k) for a, k in self.popens if self.child in json.dumps(a[0] if a else k.get("args"), default=str)]
        self.assertEqual(len(mine), 1, "the command is started once")
        args = mine[0][0][0] if mine[0][0] else mine[0][1]["args"]
        self.assertIsInstance(args, list, "the argv is passed as a list")

    def test_nothing_in_the_argv_is_shell_expanded(self):
        argv = self.cmd_argv(0, "MERGED 1", "~/not-home", "$HOME", "a;echo bad", "*", "$(id)")
        self.clear_fn = lambda body: self.cleared(argv=argv)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(saw["argv"][4:], ["~/not-home", "$HOME", "a;echo bad", "*", "$(id)"])

    def test_argv0_tilde_slash_is_expanded_with_no_shell(self):
        tool = os.path.join(os.path.expanduser("~"), "bin", "tool-1207")
        os.makedirs(os.path.dirname(tool), exist_ok=True)
        with open(tool, "w") as f:
            f.write(f"#!{PY}\nimport sys\nsys.argv = [sys.argv[0], *sys.argv[1:]]\n" + CHILD_SRC)
        os.chmod(tool, 0o755)
        self.addCleanup(os.remove, tool)
        argv = ["~/bin/tool-1207", self.out, "0", "MERGED 1", ds.STATE]
        self.clear_fn = lambda body: self.cleared(argv=argv)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertIsNotNone(saw, "argv[0] '~/bin/tool' was not expanded")
        self.assertEqual(saw["argv"], [self.out, "0", "MERGED 1", ds.STATE])
        # the posted fact keeps the argv exactly as the answer gave it
        self.assertEqual(self.posts()[0]["argv"], argv)

    def test_the_command_gets_the_code_in_its_environment_and_nothing_else_new(self):
        before = set(os.environ)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(saw["env"].get("DATASTASH_STEP_CODE"), CODE)
        new = set(saw["env"]) - before - {"LC_CTYPE", "PYTHONCOERCECLOCALE"}
        self.assertEqual(new, {"DATASTASH_STEP_CODE"}, "the child's environment gains only the code")
        self.assertNotIn("DATASTASH_STEP_CODE", os.environ, "the wrapper's own process keeps no code")

    def test_the_post_carries_the_clear_fields_unchanged_and_the_code(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        posts = self.of(ROWS)
        self.assertEqual(len(posts), 1)
        b = posts[0]["body"]
        self.assertEqual((b["workbook_id"], b["tab"], b["key"]), (WB, FACTS, "key"))
        self.assertEqual(len(b["rows"]), 1)
        self.assertEqual(posts[0]["key"], "ldgr_ag_test")
        r = b["rows"][0]
        self.assertEqual(set(r), {"code", "cards", "step", "repo", "pr", "sha", "argv", "exit_code", "pass_word",
                                  "output_sha256", "started", "ended"}, "exactly the coded row of the post contract")
        self.assertEqual((r["code"], r["cards"], r["step"], r["repo"], r["pr"], r["sha"]),
                         (CODE, ["XLI-77"], "merge", REPO, 42, SHA))
        self.assertEqual(r["argv"], self.cmd_argv())
        self.assertIs(type(r["exit_code"]), int)
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["pass_word"], "yes")
        self.assertEqual(r["output_sha256"], sha("MERGED 123\n"))
        self.assertRegex(r["started"], ISO)
        self.assertRegex(r["ended"], ISO)

    def test_null_pr_and_sha_are_sent_as_null(self):
        self.clear_fn = lambda body: self.cleared("prove", self.cmd_argv(0, "PROVED"), pr=None, sha_=None)
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        r = self.posts()[0]
        self.assertIn("pr", r)
        self.assertIn("sha", r)
        self.assertIsNone(r["pr"])
        self.assertIsNone(r["sha"])

    def test_cards_stay_a_list_of_the_answers_cards(self):
        self.clear_fn = lambda body: self.cleared(cards=("XLI-77", "XLI-78"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(self.posts()[0]["cards"], ["XLI-77", "XLI-78"])

    def test_output_reaches_the_terminal(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(0, "MERGED 9 visible-line"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertIn("MERGED 9 visible-line", text)

    def test_no_command_output_or_text_leaves_the_computer(self):
        secret = os.path.join(self.scratch, "secret.txt")
        with open(secret, "w") as f:
            f.write(OUT_SECRET)
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(0, "MERGED ok", "cat:" + secret))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertIn(OUT_SECRET, text, "the output reached the terminal")
        self.assertNotIn(OUT_SECRET, json.dumps(self.reqs), "output text went out in a request")
        self.assertEqual(self.posts()[0]["output_sha256"], sha("MERGED ok\n" + OUT_SECRET + "\n"))
        for root, _d, files in os.walk(ds.STATE):
            for n in files:
                with open(os.path.join(root, n), errors="replace") as f:
                    self.assertNotIn(OUT_SECRET, f.read(), f"output text was saved in {n}")

    def test_no_dogfood_call_and_no_step_gate(self):
        ds.step_gate = lambda inp: self.fail("the wrapper called step_gate")
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.asked, [], "the wrapper asked dogfood_on / the features list")
        self.assertEqual([r["path"] for r in self.reqs], [CLEAR, ROWS])
        self.assertEqual({r["body"]["tab"] for r in self.of(ROWS)}, {FACTS}, "a wrapper run writes no 'Card steps' row")

    def test_the_list_is_cached_privately_by_workbook_and_repo(self):
        rc, text, saw = self.say("XLI-77", "merge")
        path = os.path.join(ds.STATE, f"step-list-{WB}.json")
        self.assertTrue(os.path.exists(path), "no cache file at STATE/step-list-<workbook>.json")
        with open(path) as f:
            self.assertEqual(json.load(f), {REPO: self.lst()})
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o077, 0, "the cache is private")
        self.assertEqual(ds.stepcmd_list(WB, REPO), self.lst())
        self.assertIsNone(ds.stepcmd_list(WB, REPO2))
        self.assertIsNone(ds.stepcmd_list("00000000-0000-0000-0000-000000000000", REPO))

    def test_a_second_repo_adds_to_the_cache(self):
        self.prime(REPO)
        self.prime(REPO2, lst=[{"step": "prove", "kind": "run", "argv": self.cmd_argv(0, "OTHER"), "pass_word": None, "minutes": 1}])
        self.assertEqual(sorted(json.load(open(os.path.join(ds.STATE, f"step-list-{WB}.json")))), sorted([REPO, REPO2]))
        self.assertEqual(ds.stepcmd_list(WB, REPO2)[0]["argv"][3], "0")
        self.assertEqual(ds.stepcmd_list(WB, REPO), self.lst())


class Results(StepBase):
    """Exit 0 / 2 and what the fact says."""

    def test_a_failed_command_exits_2_and_its_fact_is_posted(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(3, "STOP not green"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 2, text)
        r = self.posts()[0]
        self.assertEqual(r["exit_code"], 3, "the command's own exit code is in the fact")
        self.assertEqual(r["pass_word"], "no")
        self.assertEqual(r["code"], CODE)

    def test_exit_0_without_the_pass_word_is_a_fail_too(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(0, "STOP no review"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 2, text)
        self.assertEqual((self.posts()[0]["exit_code"], self.posts()[0]["pass_word"]), (0, "no"))

    def test_a_step_with_no_pass_word_says_none(self):
        self.clear_fn = lambda body: self.cleared("deploy", self.cmd_argv(0, "anything"))
        rc, text, saw = self.say("XLI-77", "deploy")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.posts()[0]["pass_word"], "none")

    def test_the_wrappers_own_exit_is_not_the_commands(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(77, "MERGED"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 2, text)

    def test_an_accepted_fact_deletes_the_record(self):
        for code, want in ((0, 0), (3, 2)):
            with self.subTest(code=code):
                self.reset()
                self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(code, "MERGED"))
                rc, text, saw = self.say("XLI-77", "merge")
                self.assertEqual(rc, want, text)
                self.assertEqual(self.record_files(), [], "an accepted fact leaves no local record")


class Record(StepBase):
    """The write-ahead record: written BEFORE the run, named STEPCMD, kept when not accepted."""

    def test_the_record_is_on_disk_before_the_command_runs(self):
        rc, text, saw = self.say("XLI-77", "merge")
        snap = saw["snap"]
        self.assertEqual(len(snap), 1, "exactly one record file while the command ran")
        (name, content), = snap.items()
        rec = json.loads(content)
        self.assertEqual(rec["code"], CODE)
        for k, v in (("cards", ["XLI-77"]), ("step", "merge"), ("repo", REPO), ("pr", 42), ("sha", SHA), ("argv", self.cmd_argv())):
            self.assertEqual(rec.get(k), v, f"record field {k}")
        self.assertRegex(rec["started"], ISO)
        self.assertIsNone(rec.get("ended"), "a record written before the run has no end yet")
        self.assertNotIn("exit_code", {k for k, v in rec.items() if v is not None})

    def test_record_file_is_named_stepcmd_run_with_the_codes_id16_and_is_private(self):
        rc, text, saw = self.say("XLI-77", "merge")
        (name,) = saw["snap"]
        self.assertEqual(name, f"stepcmd-run-{sha(CODE)[:16]}.json")
        self.assertNotIn(CODE[:16], name, "no part of the code is in the file name")
        self.assertFalse([n for n in os.listdir(ds.STATE) if n.startswith("step-run-")], "the old step-run- name is not used")
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(0, "MERGED"))
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "refused", "reason": "code_mismatch"}]}
        self.run_step("XLI-77", "merge")
        (path,) = [os.path.join(ds.STATE, n) for n in self.record_files()]
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o077, 0, "the record holds the code, so it is private")

    def test_a_wrapper_killed_mid_run_leaves_the_record_with_started_and_no_end(self):
        argv = self.cmd_argv(0, "MERGED", "kill-parent")
        self.clear_fn = lambda body: self.cleared(argv=argv)
        fn = self.step()
        pid = os.fork()
        if pid == 0:  # the wrapper, in its own process; its command kills it
            try:
                self.run_cmd(fn, ["XLI-77", "merge"])
            finally:
                os._exit(0)
        _p, status = os.waitpid(pid, 0)
        self.assertTrue(os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL, "the wrapper was not killed mid-run")
        recs = self.records()
        self.assertEqual(len(recs), 1, "the killed run's record is kept")
        self.assertEqual(recs[0]["code"], CODE)
        self.assertRegex(recs[0]["started"], ISO)
        self.assertIsNone(recs[0].get("ended"), "the record keeps started with no end")

    def test_post_fails_after_the_run_record_kept_exit_5(self):
        self.post_fn = lambda body: self.fail("unused")
        self.down = None
        orig = ds.http

        def flaky(method, path, *a, **k):
            if path == ROWS:
                self.reqs.append({"method": method, "path": path, "key": k.get("key"), "body": k.get("body"), "timeout": k.get("timeout")})
                raise urllib.error.URLError("down after the run")
            return orig(method, path, *a, **k)
        ds.http = flaky
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw, "it ran")
        (rec,) = self.records()
        self.assertEqual(rec["code"], CODE)
        self.assertEqual(rec["exit_code"], 0)
        self.assertEqual(rec["output_sha256"], sha("MERGED 123\n"))
        self.assertRegex(rec["started"], ISO)
        self.assertRegex(rec["ended"], ISO)

    def test_post_answered_5xx_is_exit_5_with_the_record_kept(self):
        def boom(body):
            raise ds.ApiError(503, {"code": "busy"})
        self.post_fn = boom
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.records()), 1)

    def test_post_refused_prints_the_reason_once_exit_5_record_kept(self):
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "refused", "reason": "code_mismatch"}]}
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertEqual(text.count("code_mismatch"), 1, "the refusal is printed once")
        self.assertEqual(len(self.records()), 1)

    def test_post_refused_by_a_4xx_is_exit_5_too(self):
        def refuse(body):
            raise ds.ApiError(403, {"error": "forbidden", "message": "no"})
        self.post_fn = refuse
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        self.assertEqual(len(self.records()), 1)

    def test_a_failed_command_with_a_failed_post_is_exit_5_not_2(self):
        self.clear_fn = lambda body: self.cleared(argv=self.cmd_argv(3, "STOP"))
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "refused", "reason": "code_expired"}]}
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 5, text)
        (rec,) = self.records()
        self.assertEqual(rec["exit_code"], 3)


class Refused(StepBase):
    """Exit 1: dds answered no (or there is no agent, key or git folder). Nothing runs, nothing is posted."""

    def check_refused(self, text, *want):
        self.assertNothingRan(text)
        for w in want:
            self.assertIn(w, text)

    def test_not_cleared_as_an_error_answer(self):
        def no(body):
            raise ds.ApiError(409, {"code": "not_cleared", "message": "Not cleared for merge: no review fact for XLI-77",
                                    "reason": "no review fact for XLI-77", "step": "merge", "cards": ["XLI-77"], "list": self.lst()})
        self.clear_fn = no
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text, "no review fact for XLI-77")

    def test_not_cleared_as_a_200_answer(self):
        self.clear_fn = lambda body: {"cleared": False, "reason": "no review fact for XLI-77", "step": "merge", "cards": ["XLI-77"], "list": self.lst()}
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text, "no review fact for XLI-77")

    def test_feature_off(self):
        def off(body):
            raise ds.ApiError(403, {"code": "feature_off", "message": '"clear" is not turned on for this account. Nothing changed.'})
        self.clear_fn = off
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text, "steps are off here")

    def test_other_4xx_answers(self):
        for status in (400, 404, 422):
            with self.subTest(status=status):
                def no(body, status=status):
                    raise ds.ApiError(status, {"code": "nope", "message": "dds says no here"})
                self.clear_fn = no
                rc, text = self.run_step("XLI-77", "merge")
                self.assertEqual(rc, 1, text)
                self.check_refused(text)

    def test_busy_429(self):
        def busy(body):
            raise ds.ApiError(429, {"code": "busy", "message": "slow down"})
        self.clear_fn = busy
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text)

    def test_signed_out_401(self):
        def out(body):
            raise ds.ApiError(401, {"error": "signed_out", "message": "this computer is not signed in to datastash"})
        self.clear_fn = out
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text)

    def test_gone_error(self):
        def gone(body):
            raise ds.GoneError("datastash was uninstalled from this computer")
        self.clear_fn = gone
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.check_refused(text)

    def test_no_agent_here(self):
        os.remove(ds.conf_path("web-app"))
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertTrue(text.strip(), "it says why")
        self.assertEqual(self.of(CLEAR), [])
        self.assertNothingRan(text)

    def test_no_key(self):
        ds.read_key = lambda s: None
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertTrue(text.strip(), "it says why")
        self.assertEqual(self.of(CLEAR), [])
        self.assertNothingRan(text)

    def test_not_a_git_folder(self):
        plain = os.path.realpath(ts.harness.tmpdir(self, prefix="plain-", dir=ts.TMP))
        self.use_folder(plain)
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertNothingRan(text)

    def test_a_refusal_does_not_ask_dogfood(self):
        def no(body):
            raise ds.ApiError(409, {"code": "not_cleared", "message": "no"})
        self.clear_fn = no
        self.run_step("XLI-77", "merge")
        self.assertEqual(self.asked, [])


class Ping(StepBase):
    def ping(self):
        return self.run_step("--ping")

    def test_answered_is_0_with_one_keyless_read_only_get_and_a_2s_timeout(self):
        rc, text = self.ping()
        self.assertEqual(rc, 0, text)
        self.assertEqual(len(self.reqs), 1, "one request only: no clear, no post")
        r = self.reqs[0]
        self.assertEqual((r["method"], r["path"]), ("GET", FEATURES))
        self.assertIsNone(r["key"], "no key is sent")
        self.assertIsNone(r["body"])
        self.assertEqual(r["timeout"], 2)

    def test_any_http_status_below_5xx_is_answered(self):
        for status in (200, 401, 403, 404, 429):
            with self.subTest(status=status):
                self.reset()

                def feat(status=status):
                    if status == 200:
                        return 200, "application/json", "{}"
                    raise ds.ApiError(status, {"error": "x"})
                self.features_fn = feat
                rc, text = self.ping()
                self.assertEqual(rc, 0, text)

    def test_unreachable_is_3(self):
        def err(exc):
            def f():
                raise exc
            return f
        cases = {"connect error": err(urllib.error.URLError("refused")), "timeout": err(socket.timeout("slow")),
                 "5xx": err(ds.ApiError(503, {"code": "busy"})), "502": err(ds.ApiError(502, {})),
                 "not json": lambda: (200, "text/html", "<html>gateway</html>")}
        for name, fn in cases.items():
            with self.subTest(name):
                self.reset()
                self.features_fn = fn
                rc, text = self.ping()
                self.assertEqual(rc, 3, text)
                self.assertEqual(len(self.reqs), 1)

    def test_with_the_network_off_it_is_3(self):
        ds.http = self.saved["http"]  # the real http: DATASTASH_NO_NETWORK=1 raises URLError (the prod line's F2)
        self.assertEqual(os.environ.get("DATASTASH_NO_NETWORK"), "1")
        rc, text = self.ping()
        self.assertEqual(rc, 3, text)

    def test_it_spends_nothing_posts_nothing_and_writes_nothing(self):
        before = set(os.listdir(ds.STATE))
        rc, text = self.ping()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.of(CLEAR), [])
        self.assertEqual(self.of(ROWS), [])
        self.assertEqual(set(os.listdir(ds.STATE)), before)
        self.assertEqual(self.asked, [], "it does not go through dogfood_on or _dogfood_names")
        self.assertEqual([a for a, k in self.popens if self.child in repr(a)], [])

    def test_unreachable_clears_nothing_either(self):
        self.down = urllib.error.URLError("down")
        rc, text = self.ping()
        self.assertEqual(rc, 3, text)
        self.assertEqual(self.of(CLEAR), [])
        self.assertEqual(self.of(ROWS), [])

    def test_it_needs_no_agent_and_no_key(self):
        os.remove(ds.conf_path("web-app"))
        ds.read_key = lambda s: None
        rc, text = self.ping()
        self.assertEqual(rc, 0, text)

    def test_stepcmd_reachable_answers_and_passes_its_timeout(self):
        fn = getattr(ds, "stepcmd_reachable", None)
        self.assertTrue(callable(fn), "stepcmd_reachable(timeout) is not defined")
        self.assertTrue(fn(1.5))
        self.assertEqual(self.reqs[-1]["timeout"], 1.5)
        self.assertEqual((self.reqs[-1]["method"], self.reqs[-1]["path"], self.reqs[-1]["key"]), ("GET", FEATURES, None))
        self.down = urllib.error.URLError("down")
        self.assertFalse(fn(1.5))
        self.assertEqual(self.of(CLEAR), [])


class Usage(StepBase):
    def check_usage(self, *args):
        self.reset()
        rc, text = self.run_step(*args)
        self.assertEqual(rc, 4, f"{args!r}: {text}")
        self.assertTrue(text.strip(), "it says what was wrong")
        self.assertEqual(self.reqs, [], f"{args!r}: a usage error makes no request")
        self.assertNothingRan(text)

    def test_bad_arguments_are_4(self):
        for args in ((), ("XLI-77",), ("XLI-77", "merge", "extra"), ("XLI-77", "merge", "--bogus"), ("--bogus",),
                     ("XLI-77", "merge", "--pr", "abc"), ("XLI-77", "merge", "--pr"), ("XLI-77", "merge", "--sha", "abc123"),
                     ("XLI-77", "merge", "--sha", "g" * 40), ("XLI-77", "merge", "--sha", SHA + "0")):
            with self.subTest(args=args):
                self.check_usage(*args)

    def test_pr_sha_repo_while_dds_answers_are_refused_with_4_and_nothing_runs(self):
        for flags in (("--pr", "7"), ("--sha", SHA), ("--repo", REPO), ("--pr", "7", "--sha", SHA, "--repo", REPO)):
            with self.subTest(flags=flags):
                self.reset()
                rc, text = self.run_step("XLI-77", "merge", *flags)
                self.assertEqual(rc, 4, text)
                self.assertTrue(text.strip())
                self.assertIsNone(self.ran(), "the command ran")
                self.assertEqual(self.of(ROWS), [], "nothing is posted")
                self.assertEqual(self.record_files(), [])


class Unreachable(StepBase):
    """dds does not answer: the cached list runs with --pr/--sha; the record is kept; exit 5. Nothing to run: exit 3."""

    def down_kinds(self):
        return {"connect error": ("raise", urllib.error.URLError("refused")), "timeout": ("raise", socket.timeout("slow")),
                "5xx": ("raise", ds.ApiError(502, {"error": "bad_gateway"})), "not json": ("nonjson", None)}

    def go_down(self, kind=None):
        how, exc = self.down_kinds()[kind or "connect error"]
        self.down, self.nonjson = (exc, False) if how == "raise" else (None, True)

    def test_with_the_cache_it_runs_the_filled_template_and_exits_5(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 5, text)
        self.assertIsNotNone(saw, "the cached step ran")
        self.assertEqual(saw["argv"], [self.out, "0", "MERGED 7", ds.STATE, "7", SHA], "{pr} and {sha} filled")
        self.assertEqual(os.path.realpath(saw["cwd"]), self.top)
        self.assertNotIn("DATASTASH_STEP_CODE", saw["env"], "there is no code in the unreachable run")

    def test_deploy_fills_merge_from_the_sha(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "deploy", "--sha", SHA2)
        self.assertEqual(rc, 5, text)
        self.assertEqual(saw["argv"][4:], [SHA2])

    def test_a_step_with_no_slots_needs_no_flags(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 5, text)
        self.assertEqual(saw["argv"][:3], [self.out, "0", "PROVED"])

    def test_every_kind_of_unreachable_runs_and_exits_5(self):
        for kind in self.down_kinds():
            with self.subTest(kind):
                self.reset()
                self.down, self.nonjson = None, False
                self.prime()
                self.go_down(kind)
                for n in self.record_files():
                    os.remove(os.path.join(ds.STATE, n))
                rc, text, saw = self.say("XLI-77", "prove")
                self.assertEqual(rc, 5, text)
                self.assertIsNotNone(saw)

    def test_the_record_is_written_before_the_run_and_kept_with_repo_and_pr(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        (name, content), = saw["snap"].items()
        rec = json.loads(content)
        self.assertRegex(rec["started"], ISO)
        self.assertIsNone(rec.get("ended"))
        kept = self.records()
        self.assertEqual(len(kept), 1, "the record is kept")
        for r in (rec, kept[0]):
            self.assertEqual((r["cards"], r["step"], r["repo"], r["pr"], r["sha"]), (["XLI-77"], "merge", REPO, 7, SHA))
            self.assertEqual(r["argv"], [PY, self.child, self.out, "0", "MERGED 7", ds.STATE, "7", SHA])
            self.assertIs(type(r["pr"]), int)
            self.assertFalse(r.get("code"), "no code")
        self.assertRegex(kept[0]["ended"], ISO)
        self.assertEqual(kept[0]["exit_code"], 0)
        self.assertEqual(kept[0]["output_sha256"], sha("MERGED 7\n"))
        self.assertTrue(name.startswith("stepcmd-run-") and name.endswith(".json"))

    def test_no_cache_means_nothing_runs_and_exit_3(self):
        self.go_down()
        rc, text = self.run_step("XLI-77", "merge", "--pr", "7", "--sha", SHA)
        self.assertEqual(rc, 3, text)
        self.assertIn("no step list yet; run once with dds reachable", text)
        self.assertNothingRan(text)

    def test_a_cache_for_another_workbook_is_no_cache(self):
        self.prime()
        other = "99999999-8888-7777-6666-555555555555"
        os.replace(os.path.join(ds.STATE, f"step-list-{WB}.json"), os.path.join(ds.STATE, f"step-list-{other}.json"))
        self.go_down()
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 3, text)
        self.assertNothingRan(text)

    def test_a_missing_pr_is_named_and_nothing_runs(self):
        self.prime()
        self.go_down()
        rc, text = self.run_step("XLI-77", "merge", "--sha", SHA)
        self.assertEqual(rc, 3, text)
        self.assertIn("--pr", text)
        self.assertNothingRan(text)

    def test_a_missing_sha_is_named_and_nothing_runs(self):
        self.prime()
        self.go_down()
        for step, extra in (("merge", ("--pr", "7")), ("deploy", ())):
            with self.subTest(step):
                rc, text = self.run_step("XLI-77", step, *extra)
                self.assertEqual(rc, 3, text)
                self.assertIn("--sha", text)
                self.assertNothingRan(text)

    def test_several_repos_need_repo_named(self):
        self.prime(REPO)
        other = [{"step": "prove", "kind": "run", "argv": self.cmd_argv(0, "OTHER-PROOF"), "pass_word": None, "minutes": 1}]
        self.prime(REPO2, lst=other, card="XLI-71")
        self.go_down()
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 3, text)
        self.assertIn("--repo", text)
        self.assertNothingRan(text)
        rc, text, saw = self.say("XLI-77", "prove", "--repo", REPO2)
        self.assertEqual(rc, 5, text)
        self.assertEqual(saw["argv"][2], "OTHER-PROOF", "the named repo's list ran")
        self.assertEqual(self.records()[0]["repo"], REPO2)

    def test_one_repo_in_the_cache_is_used_without_repo(self):
        self.prime()
        self.go_down()
        rc, text, saw = self.say("XLI-77", "prove")
        self.assertEqual(rc, 5, text)

    def test_bad_flags_are_usage_4_even_when_dds_is_down(self):
        self.prime()
        self.go_down()
        for args in (("--sha", "abc"), ("--pr", "x"), ("--bogus",)):
            with self.subTest(args):
                rc, text = self.run_step("XLI-77", "merge", *args)
                self.assertEqual(rc, 4, text)
                self.assertNothingRan(text)

    def test_ping_still_works_apart_from_the_cache(self):
        self.down = urllib.error.URLError("down")
        rc, text = self.run_step("--ping")
        self.assertEqual(rc, 3, text)


LEAK = "9f3a61b7d2c84e05a7b1c93d4e6f8021"  # a made-up 32-hex code, distinct from CODE so no other hex run can match it


def code_runs(code=LEAK):
    """The whole code and every run of 8 hex chars inside it."""
    return [code[i:i + 8] for i in range(len(code) - 7)]


class NoCodeLeak(StepBase):
    """XLI-1207 fix round 2, finding H1 (opus review 1): `dds step` never prints the single-use code, whole or in any run of 8+
    hex chars, in stdout or stderr, and a refusal that ran nothing writes it to no file (name or contents) under STATE.
    The code may sit only inside the run record's own contents when a command ran; never in a file name."""

    def assertNoLeak(self, text, what=""):
        low = text.lower()
        for run in code_runs():
            self.assertNotIn(run, low, f"{what}: part of the code ({run}...) was printed: {text!r}".replace(LEAK, "<code>"))

    def state_files(self):
        out = []
        for d, _, names in os.walk(ds.STATE):
            for n in names:
                out.append(os.path.join(d, n))
        return out

    def assertNoLeakOnDisk(self, what="", contents=True):
        for path in self.state_files():
            name = os.path.relpath(path, ds.STATE).lower()
            for run in code_runs():
                self.assertNotIn(run, name, f"{what}: the code is in a file name: {name}")
            if contents:
                with open(path, "rb") as f:
                    body = f.read().decode("utf-8", "replace").lower()
                for run in code_runs():
                    self.assertNotIn(run, body, f"{what}: the code was written into {name}")

    def refused_no_run(self, step, answer, what):
        self.clear_fn = lambda body: answer
        rc, text = self.run_step("XLI-77", step)
        self.assertEqual(rc, 1, f"{what}: {text}".replace(LEAK, "<code>"))
        self.assertNothingRan(what)
        self.assertNoLeak(text, what)
        self.assertNoLeakOnDisk(what)
        self.assertTrue(text.strip(), f"{what}: it printed nothing, a refusal must say why")
        self.assertIn(step, text, f"{what}: the refusal names the step")
        return text

    def test_a_helper_step_clear_with_no_argv_prints_no_code(self):
        for step in ("build", "review", "plan-review"):
            with self.subTest(step=step):
                self.reset()
                ans = {"cleared": True, "code": LEAK, "cards": ["XLI-77"], "step": step, "repo": REPO, "pr": None,
                       "sha": None, "expires": "2026-12-20T20:00:00Z", "list": self.lst()}
                self.refused_no_run(step, ans, f"helper step {step}, no argv key")

    def test_argv_null_empty_or_not_strings_prints_no_code(self):
        bad = {"null": None, "empty list": [], "numbers": [1, 2], "mixed": ["tool", 3], "a string": "tool --x",
               "a dict": {"0": "tool"}, "nested": [["tool"]], "nulls": [None]}
        for name, argv in bad.items():
            with self.subTest(argv=name):
                self.reset()
                ans = self.cleared("merge", code=LEAK)
                ans["argv"] = argv
                self.refused_no_run("merge", ans, f"cleared with argv {name}")

    def test_a_helper_step_with_argv_null_prints_no_code(self):
        ans = {"cleared": True, "code": LEAK, "argv": None, "cards": ["XLI-77"], "step": "build", "repo": REPO,
               "pr": None, "sha": None, "list": self.lst()}
        self.refused_no_run("build", ans, "helper step, argv null")

    def test_the_refusal_prints_at_most_the_id16_of_the_code(self):
        ans = {"cleared": True, "code": LEAK, "cards": ["XLI-77"], "step": "build", "repo": REPO, "pr": None, "sha": None,
               "list": self.lst()}
        text = self.refused_no_run("build", ans, "id16 only")
        self.assertNoLeak(text.replace(sha(LEAK)[:16], ""), "after removing the id16")
        self.assertEqual([h for h in re.findall(r"[0-9a-f]{17,}", text.lower())], [], "no long hex run in the refusal")

    def test_the_cached_list_is_kept_and_holds_no_code_when_the_clear_refused_the_run(self):
        ans = {"cleared": True, "code": LEAK, "cards": ["XLI-77"], "step": "build", "repo": REPO, "pr": None, "sha": None,
               "list": self.lst()}
        self.refused_no_run("build", ans, "cache")
        self.assertTrue([p for p in self.state_files() if "step-list" in p], "the answer's list is still cached")

    def test_not_cleared_with_a_stray_code_and_no_reason_prints_no_code(self):
        for name, ans in {
            "code only": {"cleared": False, "code": LEAK, "step": "merge", "cards": ["XLI-77"], "list": self.lst()},
            "code and empty message": {"cleared": False, "code": LEAK, "message": "", "step": "merge", "cards": ["XLI-77"]},
            "code and empty error": {"cleared": False, "code": LEAK, "error": "", "step": "merge"},
        }.items():
            with self.subTest(answer=name):
                self.reset()
                self.clear_fn = lambda body, ans=ans: ans
                rc, text = self.run_step("XLI-77", "merge")
                self.assertEqual(rc, 1, text.replace(LEAK, "<code>"))
                self.assertNothingRan(name)
                self.assertNoLeak(text, name)
                self.assertNoLeakOnDisk(name)

    def test_not_cleared_with_a_reason_and_a_stray_code_prints_the_reason_only(self):
        self.clear_fn = lambda body: {"cleared": False, "code": LEAK, "reason": "no review fact for XLI-77", "step": "merge",
                                      "cards": ["XLI-77"], "list": self.lst()}
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertIn("no review fact for XLI-77", text)
        self.assertNoLeak(text, "reason plus stray code")
        self.assertNothingRan(text)
        self.assertNoLeakOnDisk("reason plus stray code")

    def test_a_refusing_4xx_with_a_stray_code_field_prints_no_code(self):
        for status in (400, 403, 409, 422):
            with self.subTest(status=status):
                self.reset()

                def no(body, status=status):
                    raise ds.ApiError(status, {"code": LEAK, "step": "merge", "cards": ["XLI-77"], "list": self.lst()})
                self.clear_fn = no
                rc, text = self.run_step("XLI-77", "merge")
                self.assertEqual(rc, 1, text.replace(LEAK, "<code>"))
                self.assertNothingRan(str(status))
                self.assertNoLeak(text, f"{status} with a code field")
                self.assertNoLeakOnDisk(f"{status} with a code field")

    def test_a_refusing_4xx_with_a_code_field_whose_text_echoes_it_prints_no_part_of_it(self):
        def no(body):
            raise ds.ApiError(409, {"code": LEAK, "message": f"step merge refused for code {LEAK}", "step": "merge",
                                    "reason": f"code {LEAK[:12]} is not valid", "list": self.lst()})
        self.clear_fn = no
        rc, text = self.run_step("XLI-77", "merge")
        self.assertEqual(rc, 1, text.replace(LEAK, "<code>"))
        self.assertNothingRan("echo")
        self.assertNoLeak(text, "an echoed code")
        self.assertNoLeakOnDisk("an echoed code")

    # ---- a command ran: the code may be in the record's contents, never in the output, never in a file name
    def ran_merge(self):
        self.clear_fn = lambda body: self.cleared(code=LEAK)
        return self.say("XLI-77", "merge")

    def test_a_post_refused_with_the_code_echoed_prints_no_part_of_it(self):
        echoes = {"whole code": f"code_mismatch {LEAK}", "first 12": f"bad code {LEAK[:12]}...",
                  "inside": f"({LEAK[10:22]}) is spent elsewhere"}
        for name, reason in echoes.items():
            with self.subTest(echo=name):
                self.reset()
                self.post_fn = lambda body, reason=reason: {"row_results": [{"index": 0, "outcome": "refused", "reason": reason}]}
                rc, text, saw = self.ran_merge()
                self.assertEqual(rc, 5, text.replace(LEAK, "<code>"))
                self.assertIsNotNone(saw, "the command ran")
                self.assertNoLeak(text, f"post refused, echo {name}")
                self.assertNoLeakOnDisk(f"post refused, echo {name}", contents=False)
                (rec,) = self.records()
                self.assertEqual(rec["code"], LEAK, "the record keeps the code in its contents")

    def test_a_failed_post_error_answer_with_the_code_prints_no_part_of_it(self):
        bodies = {"message": {"error": "forbidden", "message": f"no for {LEAK}"},
                  "error": {"error": f"bad {LEAK}"},
                  "code": {"code": LEAK},
                  "message and code": {"code": LEAK, "message": f"echo {LEAK[4:20]}"}}
        for name, body in bodies.items():
            with self.subTest(body=name):
                self.reset()

                def refuse(b, body=body):
                    raise ds.ApiError(403, body)
                self.post_fn = refuse
                rc, text, saw = self.ran_merge()
                self.assertEqual(rc, 5, text.replace(LEAK, "<code>"))
                self.assertNoLeak(text, f"post 4xx, {name}")
                self.assertNoLeakOnDisk(f"post 4xx, {name}", contents=False)

    def test_a_post_refusal_without_a_code_still_prints_its_reason(self):
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "refused", "reason": "code_expired"}]}
        rc, text, saw = self.ran_merge()
        self.assertEqual(rc, 5, text)
        self.assertIn("code_expired", text, "hiding the code must not hide the reason")
        self.assertNoLeak(text, "a plain reason")

    def test_a_good_run_prints_no_code_in_the_wrappers_own_lines(self):
        rc, text, saw = self.ran_merge()
        self.assertEqual(rc, 0, text)
        self.assertNoLeak(text, "a good run")
        self.assertNoLeakOnDisk("a good run", contents=False)


if __name__ == "__main__":
    unittest.main()
