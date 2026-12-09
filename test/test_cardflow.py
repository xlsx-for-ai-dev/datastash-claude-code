#!/usr/bin/env python3
"""XLI-761: tools/cardflow.py, the card-flow gates (blind writer, land check, assert-fail) that tools/plugin-release
land runs before release-gate land.
Blind tests: written from the test-writer part of the XLI-761 plan before the tool exists; every expected value is
copied from that part, never computed with the tool. Each test builds a throwaway repo (a base commit M, then card
commits on top) in one temp folder and runs the tool there with --base M.
On the base (no tool) every test fails in setUp by AssertionError "tools/cardflow.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_cardflow.py"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "cardflow.py")
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]

RED = ("import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
       "        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(__file__), '..', 'done.txt')))\n")
GREEN = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue(True)\n"
WEAK = RED.replace("self.assertTrue(os.path", "self.assertTrue(True or os.path")
CRASH = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        1 / 0\n"
NO_IMPORT = "import no_such_module_xli761\n\n\ndef test_it():\n    assert True\n"
SETUP_RED = ("import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def setUp(self):\n"
             "        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(__file__), '..', 'done.txt')),"
             " 'tools/x.py not found')\n\n    def test_it(self):\n        pass\n")
SKIPPED = RED.replace("    def test_it", "    @unittest.skip('later')\n    def test_it")


class CardFlow(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(TOOL), "tools/cardflow.py not found")
        self.tmp = tempfile.mkdtemp(prefix="cardflow-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.work = os.path.join(self.tmp, "work")
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        self.put(".gitignore", "__pycache__/\n")
        self.put("test/test_old.py", GREEN)
        self.base = self.commit("base")

    def git(self, *args):
        r = subprocess.run(["git"] + GIT_ID + list(args), cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "git %s: %s" % (" ".join(args), r.stderr))
        return r.stdout.strip()

    def put(self, rel, text):
        path = os.path.join(self.work, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit(self, subject, **files):
        for rel, text in files.items():  # test__test_card -> test/test_card.py; "done.txt" as given
            self.put(rel.replace("__", "/") + ".py" if "__" in rel else rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def flow(self, head="HEAD", base=None):
        env = dict(os.environ, TMPDIR=self.tmp)
        r = subprocess.run([sys.executable, "-I", TOOL, head, "--base", base or self.base], cwd=self.work,
                           capture_output=True, text=True, env=env, timeout=300)
        return r.returncode, r.stdout + r.stderr

    def good_card(self, card="XLI-7"):
        self.commit(f"{card} T: the test (red at the base)", test__test_card=RED)
        return self.commit(f"{card} B: the fix", **{"done.txt": "yes\n"})

    # --- the clean path --------------------------------------------------------------------------------------------
    def test_c1_a_clean_card_passes(self):
        self.good_card()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertIn("ok: XLI-7: 1 test-writer commits, 1 tests fail by assertion there, none changed after", out)

    def test_c2_a_test_writer_commit_after_the_builder_is_what_lands(self):
        self.good_card()
        self.commit("XLI-7 T2: one more case (red at B)", test__test_card=RED + "\n    def test_more(self):\n"
                    "        self.assertEqual(1, 2)\n")
        self.commit("XLI-7 B2: the second fix", **{"more.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertIn("ok: XLI-7: 2 test-writer commits, 2 tests fail by assertion there, none changed after", out)

    def test_c3_every_test_writer_label_counts(self):
        for card, label in (("XLI-1", "T"), ("XLI-2", "T2"), ("XLI-3", "T-1"), ("XLI-4", "T-M"),
                            ("XLI-5", "fix 1 T")):
            self.commit(f"{card} {label}: test", **{f"test__test_{card[4:]}": RED.replace("done.txt", card)})
            self.commit(f"{card} B: fix", **{card: "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        for card in ("XLI-1", "XLI-2", "XLI-3", "XLI-4", "XLI-5"):
            self.assertIn(f"ok: {card}: 1 test-writer commits", out)

    def test_c4_a_setup_assertion_counts_as_red(self):
        self.commit("XLI-7 T: setUp red", test__test_card=SETUP_RED)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)

    # --- blind writer ----------------------------------------------------------------------------------------------
    def test_c5_a_card_without_a_test_writer_commit_is_refused(self):
        self.commit("XLI-7 B: the fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("XLI-7 has no test-writer commit", out)

    def test_c6_every_card_in_the_range_needs_its_own(self):
        self.good_card("XLI-7")
        self.commit("XLI-8 B: rides on 7", **{"eight.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("XLI-8 has no test-writer commit", out)
        self.assertNotIn("XLI-7 has no", out)

    # --- land check ------------------------------------------------------------------------------------------------
    def test_c7_a_builder_edit_of_the_writer_s_test_is_refused(self):
        self.commit("XLI-7 T: the test", test__test_card=RED)
        b = self.commit("XLI-7 B: the fix and a weaker test", test__test_card=WEAK, **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("test/test_card.py: XLI-7's test writer's", out)
        self.assertIn("is not what XLI-7 lands", out)
        self.assertIn(b[:7], out)

    def test_c8_a_builder_delete_of_the_writer_s_test_is_refused(self):
        self.commit("XLI-7 T: the test", test__test_card=RED)
        self.put("done.txt", "x\n")
        self.git("rm", "-q", "test/test_card.py")
        self.commit("XLI-7 B: drop it")
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("test/test_card.py: XLI-7's test writer's", out)

    def test_c9_a_later_card_changing_an_earlier_card_s_test_is_its_own_change(self):
        self.good_card("XLI-7")
        self.commit("XLI-8 T: its test", test__test_eight=RED.replace("done.txt", "eight.txt"))
        self.commit("XLI-8 U: repoint 7's test", test__test_card=RED + "\n# repointed\n", **{"eight.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)
        self.assertIn("ok: XLI-7:", out)
        self.assertIn("ok: XLI-8:", out)

    def test_c10_a_builder_edit_before_the_writer_rewrites_the_file_passes(self):
        self.commit("XLI-7 U: untangle (moves the old test)", test__test_card=GREEN)
        self.good_card()
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)

    def test_c11_a_builder_skip_line_is_refused(self):
        self.good_card()
        self.commit("XLI-7 B2: skip the old one", test__test_old=GREEN.replace(
            "    def test_it", "    @unittest.skip('flaky')\n    def test_it"))
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("adds a skip or xfail line to a test file", out)

    def test_c12_the_writer_may_skip(self):
        self.commit("XLI-7 T: tests", test__test_card=RED, test__test_later=SKIPPED)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, out)

    # --- assert-fail -----------------------------------------------------------------------------------------------
    def test_c13_a_test_that_crashes_at_its_commit_is_refused(self):
        self.commit("XLI-7 T: the test", test__test_card=CRASH)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("raised ZeroDivisionError, not an assertion", out)

    def test_c14_a_test_file_that_does_not_import_is_refused(self):
        self.commit("XLI-7 T: tests", test__test_card=RED, test__test_bad=NO_IMPORT)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("test/test_bad.py at", out)
        self.assertIn("a collection error, not an assertion", out)

    def test_c15_tests_that_all_pass_at_their_commit_prove_nothing(self):
        self.commit("XLI-7 T: the test", test__test_card=GREEN)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("XLI-7: no test-writer test fails by assertion at its own commit", out)

    def test_c18_cards_from_before_the_gate_are_not_checked(self):
        self.commit("XLI-5 B: an old card, no test writer", **{"five.txt": "x\n"})
        self.commit("XLI-761 B: the gate arrives", tools__cardflow=open(TOOL).read())
        self.commit("XLI-8 B: a new card, no test writer", **{"eight.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("XLI-8 has no test-writer commit", out)
        self.assertNotIn("XLI-5", out)
        self.assertNotIn("XLI-761", out)

    # --- shape and usage -------------------------------------------------------------------------------------------
    def test_c16_a_commit_naming_no_card_or_a_merge_is_refused(self):
        self.good_card()
        self.commit("tidy up")
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("is a merge or names no card", out)

    def test_c17_usage(self):
        r = subprocess.run([sys.executable, "-I", TOOL], cwd=self.work, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        rc, out = self.flow(base=self.git("rev-parse", "HEAD"))
        self.assertEqual(rc, 1, out)
        self.assertIn("has no commit that is not already on", out)


# --- T2 (XPM rulings 12-09 v1.1 R1, R3 and v1.2 R5, plus the 12-09 symlink ruling on the card) -------------------------
# Expected values are copied from the plan text: only a run where cardflow exits 0 deletes its clone; every refusal and
# a git failure keep it, and the path goes on stderr as exactly "cardflow: kept <dir> for debugging"; the out file
# lives inside the clone; no clone is made when there are no test runs; clones are named cardflow-clone-*; at the start
# of every run but a usage error (exit 2), cardflow deletes only real directories directly in TMPDIR named
# cardflow-clone-* that contain a .git and whose folder mtime is more than 259200 s old (lstat: a symlink is never
# followed or deleted); a writer-file run whose pytest session never ends is refused with
# "<file>: pytest ended without its session end". On B (c89c8652) each T2 case fails by AssertionError.
DAY = 86400
OLD = 4 * DAY
YOUNG = 2 * DAY
CLONE_PREFIX = "cardflow-clone-"
KEPT = re.compile(r"^cardflow: kept (.+) for debugging$")

# A writer test that fails by assertion and leaves the clone's index locked, so the next checkout there fails in git.
LOCKER = ("import os\nimport subprocess\n\n\ndef test_it():\n"
          "    here = os.path.dirname(os.path.abspath(__file__))\n"
          "    lock = subprocess.run(['git', 'rev-parse', '--git-path', 'index.lock'], cwd=here,"
          " capture_output=True, text=True).stdout.strip()\n"
          "    open(os.path.join(here, lock), 'w').close()\n"
          "    assert False, 'red at its commit'\n")
# An assertion failure, then a test that ends the pytest process with os._exit(1) before its session ends.
DIES = ("import os\n\n\ndef test_a_red():\n    assert False, 'red at its commit'\n\n\n"
        "def test_b_dies():\n    os._exit(1)\n")


class CardFlowClones(unittest.TestCase):
    """R1, R3, R5 and the symlink ruling. Each case runs cardflow with TMPDIR = self.tmp, as CardFlow.flow does."""
    setUp, git, put, commit, good_card = (CardFlow.setUp, CardFlow.git, CardFlow.put, CardFlow.commit,
                                          CardFlow.good_card)

    def flow_split(self, head="HEAD", base=None, argv=None):
        env = dict(os.environ, TMPDIR=self.tmp)
        args = argv if argv is not None else [head, "--base", base or self.base]
        r = subprocess.run([sys.executable, "-I", TOOL] + args, cwd=self.work, capture_output=True, text=True,
                           env=env, timeout=300)
        return r.returncode, r.stdout, r.stderr

    def entries(self):
        return set(os.listdir(self.tmp))

    def plant(self, name, age, git=True, parent=None):
        path = os.path.join(parent or self.tmp, name)
        os.mkdir(path)
        if git:
            os.mkdir(os.path.join(path, ".git"))
            with open(os.path.join(path, ".git", "HEAD"), "w") as f:
                f.write("ref: refs/heads/main\n")
            t = time.time() - age
            os.utime(os.path.join(path, ".git"), (t, t))
        t = time.time() - age
        os.utime(path, (t, t))
        return path

    def assert_kept(self, rc, out, err, before):
        self.assertEqual(rc, 1, out + err)
        new = self.entries() - before
        self.assertEqual(len(new), 1, f"want exactly one new entry in TMPDIR (the kept clone, its out file inside it),"
                                      f" got {sorted(new)}\n{err}")
        name = new.pop()
        clone = os.path.join(self.tmp, name)
        self.assertTrue(name.startswith(CLONE_PREFIX), f"kept {name} is not named {CLONE_PREFIX}*")
        self.assertTrue(os.path.isdir(clone) and not os.path.islink(clone), f"{name} is not a directory")
        self.assertTrue(os.path.exists(os.path.join(clone, ".git")), f"{name} has no .git: not a clone")
        kept = [m.group(1) for m in map(KEPT.match, err.splitlines()) if m]
        self.assertEqual(len(kept), 1, f"want one 'cardflow: kept <dir> for debugging' line on stderr:\n{err}")
        self.assertEqual(os.path.realpath(kept[0]), os.path.realpath(clone), err)
        self.assertNotIn("for debugging", out, "the kept line belongs on stderr only")

    # --- R1: only an exit-0 run deletes its clone --------------------------------------------------------------------
    def test_c19_a_passing_run_leaves_no_clone(self):
        self.good_card()
        before = self.entries()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([n for n in self.entries() if n.startswith(CLONE_PREFIX)], [], "a passing run kept a clone")
        self.assertEqual(sorted(self.entries() - before), [], "a passing run left something in TMPDIR")
        self.assertNotIn("for debugging", out + err)

    def test_c20_a_refused_run_keeps_its_clone_and_says_where_on_stderr(self):
        self.commit("XLI-7 T: the test", test__test_card=CRASH)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        before = self.entries()
        rc, out, err = self.flow_split()
        self.assertIn("raised ZeroDivisionError, not an assertion", err)
        self.assert_kept(rc, out, err, before)

    def test_c21_a_git_failure_inside_a_run_keeps_the_clone(self):
        self.commit("XLI-7 T: the first test (locks the clone's index)", test__test_one=LOCKER)
        self.commit("XLI-7 T2: the second test (its checkout fails)", test__test_two=LOCKER)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        before = self.entries()
        rc, out, err = self.flow_split()
        self.assert_kept(rc, out, err, before)

    def test_c22_a_run_with_no_test_runs_makes_no_clone(self):
        self.commit("XLI-7 B: the fix, no test writer", **{"done.txt": "x\n"})
        before = self.entries()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("XLI-7 has no test-writer commit", err)
        self.assertEqual(sorted(self.entries() - before), [], "a run with no test runs made something in TMPDIR")
        self.assertNotIn("for debugging", out + err)

    # --- R5: the 3-day cleanup ---------------------------------------------------------------------------------------
    def test_c23_an_old_clone_goes_at_run_start_a_young_one_stays(self):
        old = self.plant(CLONE_PREFIX + "old", OLD)
        young = self.plant(CLONE_PREFIX + "young", YOUNG)
        self.good_card()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.isdir(os.path.join(young, ".git")), "a clone younger than 3 days was removed")
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    def test_c24_an_old_cardflow_test_folder_stays(self):
        other = self.plant("cardflow-test-x", OLD)
        old = self.plant(CLONE_PREFIX + "old", OLD)
        self.good_card()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.isdir(os.path.join(other, ".git")), "an old cardflow-test-x folder was removed")
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    def test_c25_an_old_clone_named_folder_with_no_git_stays(self):
        bare = self.plant(CLONE_PREFIX + "x", OLD, git=False)
        old = self.plant(CLONE_PREFIX + "old", OLD)
        self.good_card()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(os.path.isdir(bare), "an old cardflow-clone-x folder with no .git was removed")
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    def test_c26_a_non_cardflow_folder_of_any_age_stays(self):
        keep = [self.plant("other-old", OLD), self.plant("other-young", YOUNG), self.plant("clone-old", OLD),
                self.plant("x-cardflow-clone-old", OLD)]
        old = self.plant(CLONE_PREFIX + "old", OLD)
        self.good_card()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        for path in keep:
            self.assertTrue(os.path.isdir(os.path.join(path, ".git")), f"{os.path.basename(path)} was removed")
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    def test_c27_a_clone_named_symlink_is_never_followed_or_deleted(self):
        target = tempfile.mkdtemp(prefix="cardflow-test-target-")  # outside the run's TMPDIR (self.tmp)
        self.addCleanup(shutil.rmtree, target, True)
        os.mkdir(os.path.join(target, ".git"))
        with open(os.path.join(target, ".git", "HEAD"), "w") as f:
            f.write("ref: refs/heads/main\n")
        t = time.time() - OLD
        os.utime(os.path.join(target, ".git"), (t, t))
        os.utime(target, (t, t))
        link = os.path.join(self.tmp, CLONE_PREFIX + "link")
        os.symlink(target, link)
        if os.utime in os.supports_follow_symlinks:
            os.utime(link, (t, t), follow_symlinks=False)
        target_mtime = os.stat(target).st_mtime
        git_mtime = os.stat(os.path.join(target, ".git")).st_mtime
        old = self.plant(CLONE_PREFIX + "old", OLD)
        self.good_card()
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, "the run's exit code changed because of the link\n" + out + err)
        self.assertTrue(os.path.islink(link), "the cardflow-clone-* symlink was removed")
        self.assertEqual(os.readlink(link), target)
        self.assertTrue(os.path.isdir(target), "the symlink's target was removed")
        self.assertTrue(os.path.isdir(os.path.join(target, ".git")), "the target's .git was removed")
        with open(os.path.join(target, ".git", "HEAD")) as f:
            self.assertEqual(f.read(), "ref: refs/heads/main\n")
        self.assertEqual(os.listdir(os.path.join(target, ".git")), ["HEAD"])
        self.assertEqual(os.stat(target).st_mtime, target_mtime, "the target folder was changed")
        self.assertEqual(os.stat(os.path.join(target, ".git")).st_mtime, git_mtime, "the target's .git was changed")
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    def test_c28_a_usage_error_removes_nothing(self):
        old = self.plant(CLONE_PREFIX + "old", OLD)
        before = self.entries()
        rc, out, err = self.flow_split(argv=[])
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.entries(), before, "a usage error changed TMPDIR")
        self.assertTrue(os.path.isdir(os.path.join(old, ".git")))
        self.good_card()  # the same folder goes at the start of a run that is not a usage error
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(os.path.lexists(old), "a cardflow-clone-* folder with a .git, 4 days old, is still there")

    # --- R3: a run that never reaches its session end ----------------------------------------------------------------
    def test_c29_a_writer_file_that_dies_before_its_session_end_is_refused(self):
        self.commit("XLI-7 T: the test", test__test_card=DIES)
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out, err = self.flow_split()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("test/test_card.py: pytest ended without its session end", err)


# --- T3 (XPM rulings 12-09 on the code review FAIL at 5187b4bf, item 1) ------------------------------------------------
# Expected values come from Plan v1.2 gate 3 ("each path the card's writer commits touched is, at the card's last
# commit, byte-equal (blob) to its last writer commit") and gate 4 (each test/**/test_*.py a writer commit added or
# changed runs with pytest at that commit; refused on any non-AssertionError exception), and from the ruling: every git
# file-list read uses -z, and a git failure refuses, never reads as "absent". A writer file whose name git would quote
# (non-ASCII, newline) or that holds a space is a writer file like any other. At 5187b4bf the cafe and newline cases
# fail by assertion (git C-quotes those names without -z); git does not quote a space, so the space cases pass there
# and guard the fix (a -z list must not be split on whitespace).
CAFE = "test/test_café.py"
SPACE = "test/test_with space.py"
NEWLINE = "test/test_new\nline.py"


class CardFlowOddNames(unittest.TestCase):
    """The reviewer's cafe case and the same with a space and a newline in the writer file's name (git accepts a newline
    in a path on this box: checked in the T3 scratch before these cases were written)."""
    setUp, git, put, commit, flow = CardFlow.setUp, CardFlow.git, CardFlow.put, CardFlow.commit, CardFlow.flow

    def weakened(self, name):
        """Gate 3: the writer adds name (red) and test/test_ok.py (red); the builder weakens name -> refused, naming it."""
        self.commit("XLI-7 T: tests", **{name: RED, "test/test_ok.py": RED.replace("done.txt", "d2.txt")})
        self.commit("XLI-7 B: build (weakens one writer test)", **{name: WEAK, "done.txt": "x\n", "d2.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, f"a builder weakened the writer's {name!r}: want rc 1 (gate 3)\n{out}")
        self.assertIn(f"{name}: XLI-7's test writer's", out)
        self.assertIn("is not what XLI-7 lands", out)

    def run_red(self, name):
        """Gate 4: a card whose only writer test is name, red by assertion at its commit -> passes."""
        self.commit("XLI-7 T: the test", **{name: RED})
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 0, f"{name!r} fails by assertion at the writer commit: want rc 0 (gate 4 runs it)\n{out}")
        self.assertIn("ok: XLI-7: 1 test-writer commits, 1 tests fail by assertion there, none changed after", out)

    def run_crash(self, name):
        """Gate 4: the same file failing by a non-assertion exception -> refused, naming it."""
        self.commit("XLI-7 T: the test", **{name: CRASH})
        self.commit("XLI-7 B: fix", **{"done.txt": "x\n"})
        rc, out = self.flow()
        self.assertEqual(rc, 1, out)
        self.assertIn("raised ZeroDivisionError, not an assertion", out,
                      f"{name!r} raises ZeroDivisionError at the writer commit: gate 4 must run it and refuse")
        self.assertIn(f"{name} at ", out)

    def test_c30_a_builder_weakening_test_cafe_is_refused(self):
        self.weakened(CAFE)

    def test_c31_gate_4_runs_test_cafe_red_by_assertion(self):
        self.run_red(CAFE)

    def test_c32_gate_4_refuses_test_cafe_raising_another_error(self):
        self.run_crash(CAFE)

    def test_c33_a_builder_weakening_a_test_with_a_space_is_refused(self):
        self.weakened(SPACE)

    def test_c34_gate_4_runs_a_test_with_a_space_red_by_assertion(self):
        self.run_red(SPACE)

    def test_c35_gate_4_refuses_a_test_with_a_space_raising_another_error(self):
        self.run_crash(SPACE)

    def test_c36_a_builder_weakening_a_test_with_a_newline_is_refused(self):
        self.weakened(NEWLINE)

    def test_c37_gate_4_runs_a_test_with_a_newline_red_by_assertion(self):
        self.run_red(NEWLINE)

    def test_c38_gate_4_refuses_a_test_with_a_newline_raising_another_error(self):
        self.run_crash(NEWLINE)


if __name__ == "__main__":
    unittest.main()
