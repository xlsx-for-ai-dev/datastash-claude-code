#!/usr/bin/env python3
"""XLI-1328: `dds step CARD STEP` posts the git HEAD of the folder the step runs in as `head` with the step's fact.
 (a) a run posts head equal to the folder's HEAD (40 hex, lower case), and the kept record carries it too;
 (b) a folder with no commit yet sends no head (the key is absent, not null);
 (c) a kept older record without head replays exactly as before (no head key);
 (d) a kept record with head replays carrying it, coded and unreachable alike; a malformed head is dropped.
Fake HTTP and a real child process, as test_xli1183d1_step.py.
Run: python3 -m pytest -q test/test_xli1328_step_head.py"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_status import ds  # noqa: E402
from test_xli1183d1_step import StepBase, REPO, CODE, SHA  # noqa: E402,F401

HEX40 = re.compile(r"^[0-9a-f]{40}$")
FUT = "2999-01-01T00:00:00Z"
PAST = "2000-01-01T00:00:00Z"


def commit(top):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
    subprocess.run(["git", "-C", top, "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
    return subprocess.run(["git", "-C", top, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


class StepHead(StepBase):
    def put(self, **extra):
        rec = {"cards": ["XLI-77"], "step": "merge", "repo": REPO, "pr": 42, "sha": SHA,
               "argv": [sys.executable, "-c", "raise SystemExit(99)"], "started": "2026-12-20T10:00:00Z",
               "ended": "2026-12-20T10:00:30Z", "exit_code": 0, "output_sha256": "ab" * 32, "pass_word": "yes"}
        rec.update(extra)
        name = "stepcmd-run-%s.json" % (CODE if "code" in rec else "nocode")[:16]
        ds.write_private(os.path.join(ds.STATE, name), json.dumps(rec))
        return rec

    def replayed(self):
        rc, text = self.run_step("--replay")
        self.assertEqual(rc, 0, text)
        (row,) = self.posts()
        return row

    # (a)
    def test_run_posts_head_of_the_folder(self):
        want = commit(self.top)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        (row,) = self.posts()
        self.assertIn("head", row)
        self.assertEqual(row["head"], want)
        self.assertRegex(row["head"], HEX40)

    def test_head_is_read_before_the_command_runs(self):
        first = commit(self.top)
        argv = [sys.executable, "-c",
                "import subprocess,sys;subprocess.run(['git','-C',sys.argv[1],'commit','-q','--allow-empty','-m','y'],check=True,"
                "env=dict(__import__('os').environ,GIT_AUTHOR_NAME='t',GIT_AUTHOR_EMAIL='t@e.com',GIT_COMMITTER_NAME='t',GIT_COMMITTER_EMAIL='t@e.com'));print('PROVED')",
                self.top]
        self.clear_fn = lambda body: self.cleared("prove", argv)
        rc, text = self.run_step("XLI-77", "prove")
        self.assertEqual(rc, 0, text)
        (row,) = self.posts()
        self.assertIn("head", row)
        self.assertEqual(row["head"], first)

    # (b)
    def test_no_commit_sends_no_head(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        (row,) = self.posts()
        self.assertNotIn("head", row)

    # (c)
    def test_older_record_without_head_replays_unchanged(self):
        self.put(code=CODE, expires=FUT)
        row = self.replayed()
        self.assertNotIn("head", row)
        self.assertEqual(row["code"], CODE)

    def test_older_unreachable_record_without_head_replays_unchanged(self):
        self.put(code=CODE, expires=PAST)
        self.assertNotIn("head", self.replayed())

    # (d)
    def test_record_with_head_replays_carrying_it(self):
        h = "ab12" * 10
        self.put(code=CODE, expires=FUT, head=h)
        self.assertEqual(self.replayed().get("head"), h)

    def test_unreachable_record_with_head_replays_carrying_it(self):
        h = "cd34" * 10
        self.put(code=CODE, expires=PAST, head=h)
        self.assertEqual(self.replayed().get("head"), h)

    def test_malformed_head_in_a_record_is_not_sent(self):
        self.put(code=CODE, expires=FUT, head="not-a-sha")
        self.assertNotIn("head", self.replayed())

    def test_failed_post_keeps_the_record_with_its_head(self):
        want = commit(self.top)
        self.post_fn = lambda body: {"row_results": [{"index": 0, "outcome": "error", "error": "boom"}]}
        self.say("XLI-77", "merge")
        recs = [r for r in self.records()]
        self.assertTrue(recs and all(r.get("head") == want for r in recs), recs)


class FolderRepo(StepBase):
    """The clear body carries folder_repo (OWNER/NAME from the folder's remote), never repo."""
    CLEAR = "/api/v1/agent/job/clear"

    def remote(self, name, url):
        subprocess.run(["git", "-C", self.top, "remote", "add", name, url], check=True)

    def body(self):
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        return self.of(self.CLEAR)[0]["body"]

    # (e)
    def test_clear_body_carries_repo_of_origin(self):
        self.remote("deploy", "https://example.com/other/thing.git")
        self.remote("origin", "https://github.com/senoff/x-live.git")
        self.assertEqual(self.body().get("folder_repo"), "senoff/x-live")

    def test_only_remote_is_used_when_no_origin(self):
        self.remote("deploy", "https://git.example.org/acme/Some-Repo.v2/")
        self.assertEqual(self.body().get("folder_repo"), "acme/Some-Repo.v2")

    def test_two_remotes_without_origin_sends_none(self):
        self.remote("a", "https://github.com/o/a.git")
        self.remote("b", "https://github.com/o/b.git")
        self.assertNotIn("folder_repo", self.body())

    # (f)
    def test_no_remote_sends_no_folder_repo(self):
        self.assertNotIn("folder_repo", self.body())

    def test_unparseable_remote_sends_none(self):
        self.remote("origin", "https://github.com/just-one-part")
        self.assertNotIn("folder_repo", self.body())

    # (g)
    def test_ssh_forms_are_parsed(self):
        for url in ("git@github.com:senoff/x-live.git", "git@github-alias:senoff/x-live", "ssh://git@host.example/senoff/x-live.git"):
            with self.subTest(url=url):
                self.reqs.clear()
                subprocess.run(["git", "-C", self.top, "remote", "remove", "origin"], capture_output=True)
                self.remote("origin", url)
                self.assertEqual(self.body().get("folder_repo"), "senoff/x-live")

    # (h)
    def test_clear_body_never_carries_repo(self):
        self.remote("origin", "https://github.com/senoff/x-live.git")
        body = self.body()
        self.assertNotIn("repo", body)
        self.assertEqual(set(body) - {"folder_repo"}, {"workbook_id", "job", "step"})
