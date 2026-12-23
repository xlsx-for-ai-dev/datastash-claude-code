#!/usr/bin/env python3
"""XLI-1219 / XLI-1315: `dds step CARD STEP` takes its git top from the current folder (cwd), not the session's pinned start folder.
The agent and its key still come from the session folder. XLI-1315: a cwd git repo OUTSIDE the session folder's tree (a clone in
a temp folder, a symlink out, a dotdot out, a name-prefix sibling) now runs there too; the step list, the card's owner and the
dds clearing are unchanged (dds decides). Rules under test (the outside-tree ones below are XLI-1219's, reversed by XLI-1315):
 - session folder is not a git repo, cwd is inside a git repo under it: the step runs in cwd's git top;
 - cwd's git top outside the session folder's tree (a cwd repo elsewhere, a symlink out, a dotdot out, a name-prefix
   sibling): NOT refused; falls back to the session folder's git top exactly as 1.1.27 does; the run happens there,
   exit 0, never in the outside repo (PM ruling, card XLI-1219);
 - cwd not in git: falls back to the session folder's git top (as before); neither in git: "not in a git project", exit 1;
 - the posted fact still names the repo of the cleared answer.
Fake HTTP and a real child process, as test_xli1183d1_step.py.
Run: python3 -m pytest -q test/test_xli1219_step_folder.py"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_status as ts  # noqa: E402
from test_xli1183d1_step import StepBase, REPO  # noqa: E402,F401

NOGIT = "not in a git project; nothing run."


class StepFolder(StepBase):
    def mk(self, prefix, git=False, name=None):
        d = os.path.realpath(ts.harness.tmpdir(self, prefix=prefix, dir=ts.TMP))
        if name:
            d = os.path.join(d, name)
            os.makedirs(d)
        if git:
            subprocess.run(["git", "init", "-q", d], check=True)
        return d

    def at(self, cwd):
        old = os.getcwd()
        os.chdir(cwd)
        self.addCleanup(os.chdir, old)

    def assertRanIn(self, saw, top):
        self.assertIsNotNone(saw, "the cleared command never ran")
        self.assertEqual(os.path.realpath(saw["cwd"]), os.path.realpath(top))

    def assertRanOutside(self, sess, outside, rc, text, saw):
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, outside)
        self.assertNotEqual(os.path.realpath(saw["cwd"]), os.path.realpath(sess), "fell back to the linked folder")
        self.assertNotIn("not in a git project", text)

    # 1
    def test_session_not_git_cwd_in_git_subfolder_runs_in_cwd_top(self):
        sess = self.mk("sess-")
        repo = os.path.join(sess, "proj")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        deep = os.path.join(repo, "a", "b")
        os.makedirs(deep)
        self.use_folder(sess)
        self.at(deep)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, repo)
        self.assertEqual(self.of("/api/v1/agent/job/clear")[0]["key"], "ldgr_ag_test", "the agent key still comes from the session folder")

    # 2
    def test_cwd_git_repo_outside_session_tree_runs_in_cwd_top(self):
        sess = self.mk("sess-", git=True)
        other = self.mk("other-", git=True)
        self.use_folder(sess)
        self.at(other)
        self.assertRanOutside(sess, other, *self.say("XLI-77", "merge"))

    # XLI-1315: the session folder is not a git repo at all (an agent's home); the cwd is a clone elsewhere
    def test_clone_outside_a_non_git_linked_folder_runs_in_the_clone(self):
        sess = self.mk("home-")
        clone = self.mk("clone-", git=True)
        self.use_folder(sess)
        self.at(clone)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, clone)
        self.assertNotIn("not in a git project", text)
        self.assertEqual(self.of("/api/v1/agent/job/clear")[0]["key"], "ldgr_ag_test", "the agent key still comes from the session folder")

    # 3
    def test_cwd_not_git_falls_back_to_session_git_top(self):
        self.at(self.mk("plain-"))  # setUp's session: subfolder of a git top
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, self.top)

    # 4
    def test_neither_in_git_is_refused_as_before(self):
        self.use_folder(self.mk("sess-"))
        self.at(self.mk("plain-"))
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 1, text)
        self.assertIn(NOGIT, text)
        self.assertNothingRan(text)

    # 5
    def test_posted_fact_names_the_runs_repo(self):
        sess = self.mk("sess-")
        repo = os.path.join(sess, "proj")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        self.use_folder(sess)
        self.at(repo)
        self.clear_fn = lambda body: self.cleared(repo="senoff/other")
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, repo)
        posts = self.posts()
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["repo"], "senoff/other")
        self.assertEqual(posts[0]["exit_code"], 0)

    # 6
    def test_symlink_out_of_session_tree_runs_in_cwd_top(self):
        sess = self.mk("sess-", git=True)
        other = self.mk("other-", git=True)
        link = os.path.join(sess, "sneaky")
        os.symlink(other, link)
        self.use_folder(sess)
        self.at(link)  # getcwd is the real path, outside sess
        self.assertRanOutside(sess, other, *self.say("XLI-77", "merge"))

    def test_dotdot_out_of_session_tree_runs_in_cwd_top(self):
        sess = self.mk("sess-", git=True, name="agent")
        other = os.path.join(os.path.dirname(sess), "elsewhere")
        os.makedirs(other)
        subprocess.run(["git", "init", "-q", other], check=True)
        self.use_folder(sess)
        self.at(os.path.join(sess, "..", "elsewhere"))
        self.assertRanOutside(sess, other, *self.say("XLI-77", "merge"))

    def test_name_prefix_sibling_runs_in_cwd_top(self):
        sess = self.mk("sess-", git=True, name="agent")
        evil = os.path.join(os.path.dirname(sess), "agent-evil")
        os.makedirs(evil)
        subprocess.run(["git", "init", "-q", evil], check=True)
        self.use_folder(sess)
        self.at(evil)
        self.assertRanOutside(sess, evil, *self.say("XLI-77", "merge"))

    def test_symlink_inside_session_tree_to_inside_is_allowed(self):
        sess = self.mk("sess-")
        repo = os.path.join(sess, "proj")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        link = os.path.join(sess, "alias")
        os.symlink(repo, link)
        self.use_folder(sess)
        self.at(link)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, repo)

    def test_session_folder_given_as_symlink_still_contains_its_real_tree(self):
        sess = self.mk("sess-")
        repo = os.path.join(sess, "proj")
        os.makedirs(repo)
        subprocess.run(["git", "init", "-q", repo], check=True)
        alias = os.path.join(self.mk("alias-"), "agent-link")
        os.symlink(sess, alias)
        self.use_folder(alias)
        self.at(repo)
        rc, text, saw = self.say("XLI-77", "merge")
        self.assertEqual(rc, 0, text)
        self.assertRanIn(saw, repo)


if __name__ == "__main__":
    import unittest
    unittest.main()
