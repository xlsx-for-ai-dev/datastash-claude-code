#!/usr/bin/env python3
"""XLI-761: tools/cardflow.py, the card-flow gates (blind writer, land check, assert-fail) that tools/plugin-release
land runs before release-gate land.
Blind tests: written from the test-writer part of the XLI-761 plan before the tool exists; every expected value is
copied from that part, never computed with the tool. Each test builds a throwaway repo (a base commit M, then card
commits on top) in one temp folder and runs the tool there with --base M.
On the base (no tool) every test fails in setUp by AssertionError "tools/cardflow.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_cardflow.py"""
import os
import shutil
import subprocess
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
