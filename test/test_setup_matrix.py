"""XLI-529: the pure parts of the setup matrix (test/setup_matrix.py): the mask, the secret scan, the review A state
classifier, the table, and that the runner's rows match the plan's matrix. No network, no Claude session."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import setup_matrix as sm  # noqa: E402

FAKE_TOKEN = "dsat_" + "A1b2C3d4" * 4
FAKE_AGENT = "ldgr_ag_" + "Zz9Yy8Xx" * 4
FAKE_FLEET = "dsfk_" + "q" * 43


class MaskTest(unittest.TestCase):
    def test_codes_emails_keys_tokens_are_masked(self):
        line = (f"typed: datastash sync 123456 for selftest-oauth-setup-matrix-a@example.invalid with {FAKE_TOKEN} "
                f"and {FAKE_AGENT} and {FAKE_FLEET}; mail a.person@company.co")
        out = sm.mask_line(line)
        for s in ("123456", "selftest-oauth", FAKE_TOKEN, FAKE_AGENT, FAKE_FLEET, "a.person@company.co"):
            self.assertNotIn(s, out)
        self.assertIn("datastash sync <code>", out)
        self.assertIn("<test email>", out)

    def test_plain_lines_and_example_address_stay(self):
        line = "Type /datastash:install you@email.com to install and sign in; 18 s; port 443; row 123"
        self.assertEqual(sm.mask_line(line), line)

    def test_mask_command(self):
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "mask"],
                           input=f"code 654321 {FAKE_TOKEN}\n", capture_output=True, text=True, check=True)
        self.assertNotIn("654321", p.stdout)
        self.assertNotIn(FAKE_TOKEN, p.stdout)


class ScanTest(unittest.TestCase):
    def test_scan_finds_shapes_and_exact_values_and_never_prints_them(self):
        exact = "a-secret-value-of-the-run-1234567890"
        with tempfile.TemporaryDirectory() as d:
            sec = os.path.join(d, "values")
            with open(sec, "w") as f:
                f.write(exact + "\n")
            logs = os.path.join(d, "logs")
            os.mkdir(logs)
            with open(os.path.join(logs, "clean.log"), "w") as f:
                f.write("[12:00:00Z] ROW fresh-linux: FAIL (typed lines 2, seconds 41, state 1)\n")
            p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "scan", sec, logs],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout)
            with open(os.path.join(logs, "leak.log"), "w") as f:
                f.write(f"ok\nthe key {FAKE_AGENT}\nvalue {exact}\nsync 112233\n")
            p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "scan", sec, logs],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("leak.log:2: agent key", p.stdout)
            self.assertIn("leak.log:3: exact secret", p.stdout)
            self.assertIn("leak.log:4: code", p.stdout)
            for s in (FAKE_AGENT, exact, "112233"):
                self.assertNotIn(s, p.stdout)


class ClassifyTest(unittest.TestCase):
    def test_signs(self):
        self.assertEqual(sm.classify("register refused: agent_not_found", "?"), "2")
        self.assertEqual(sm.classify('this is the person\'s "datastash main" folder: it never acts as an agent', "?"), "6")
        self.assertEqual(sm.classify("key refused: another sign-in made that agent", "?"), "7")
        self.assertEqual(sm.classify("sync_needed", "?"), "30")
        self.assertEqual(sm.classify("HTTP 409 agent_bound", "?"), "18")

    def test_home_folder_bound_is_row_4(self):
        self.assertEqual(sm.classify("install refused: agent_bound", "4"), "4")

    def test_default_when_nothing_clearer(self):
        self.assertEqual(sm.classify("nothing to see", "16"), "16")
        self.assertEqual(sm.classify("", ""), "?")


class TableTest(unittest.TestCase):
    def test_rows_are_the_plans_matrix(self):
        want = {"fresh-mac", "fresh-linux", "home-folder", "main-view", "same-folder-two-computers", "second-signin",
                "restart-mid-signin", "update-mid-session", "two-agents", "signed-out-then-in", "fleet-key",
                "laptop-sleep", "uninstall-reinstall"}
        self.assertEqual(set(sm.ROW_NAMES), want)
        self.assertEqual({r[0] for r in sm.ROWS if r[2] == "mac"}, {"fresh-mac", "laptop-sleep"})

    def test_every_row_has_a_function_in_the_runner(self):
        with open(os.path.join(HERE, "setup-matrix.sh")) as f:
            text = f.read()
        for name in sm.ROW_NAMES:
            self.assertIn(f"row_{name.replace('-', '_')}() {{", text)

    def test_missing_rows_fail_and_mac_rows_are_not_run_never_pass(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "fresh-linux.tsv"), "w") as f:
                f.write("fresh-linux\tPASS\t2\t18\t\t\n")
            rows = sm.table(sm.read_results(d))
            by = {r[0]: r for r in rows}
            self.assertEqual(by["Fresh Linux user"][1], "PASS")
            self.assertEqual(by["Fresh Mac user"][1], "NOT RUN")
            self.assertEqual(by["Laptop sleep / network change"][1], "NOT RUN")
            self.assertEqual(by["Second sign-in (the 12-01 three sign-ins)"][1], "FAIL")
            self.assertEqual(by["Second sign-in (the 12-01 three sign-ins)"][4], "?")

    def test_report_writes_the_proof_and_masks_it(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "results")
            os.mkdir(res)
            with open(os.path.join(res, "second-signin.tsv"), "w") as f:
                f.write(f"second-signin\tFAIL\t4\t95\t2,1\tasked a new code; key {FAKE_TOKEN}\n")
            out = os.path.join(d, "proof.md")
            p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "report", res, out,
                                "20261201-000000Z", "300", "second-signin"], capture_output=True, text=True, check=True)
            self.assertIn("| Second sign-in (the 12-01 three sign-ins) | FAIL | 4 | 95 | 2,1 |", p.stdout)
            self.assertIn("0 PASS, 1 FAIL, 0 NOT RUN; 5 min 0 s", p.stdout)
            with open(out) as f:
                text = f.read()
            self.assertNotIn(FAKE_TOKEN, text)
            self.assertIn("| FAIL |", text)


class OwnedTest(unittest.TestCase):
    """The runner deletes only accounts it made (the local ledger), and makes a new label per run."""

    def run_owned(self, ledger, *args):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "owned", ledger, *args],
                              capture_output=True, text=True)

    def test_labels_are_new_per_run_and_never_a_shared_label(self):
        self.assertEqual(sm.make_label("261201203015", "a", 1), "sm-261201203015-a1")
        for bad in (("x", "a", 1), ("261201203015", "A", 1), ("261201203015", "a-b", 1)):
            with self.assertRaises(ValueError):
                sm.make_label(*bad)
        for shared in ("plugin-e2e", "plugin-e2e-408a", "default", "probe", "setup-matrix-a"):
            self.assertIsNone(sm.LABEL_RE.match(shared))

    def test_only_made_and_not_deleted_is_mine(self):
        with tempfile.TemporaryDirectory() as d:
            led = os.path.join(d, "owned.tsv")
            self.assertEqual(self.run_owned(led, "mine", "sm-261201203015-a1").returncode, 1)
            self.assertEqual(self.run_owned(led, "made", "sm-261201203015-a1").returncode, 0)
            self.assertEqual(self.run_owned(led, "made", "sm-261201203015-b2").returncode, 0)
            self.assertEqual(self.run_owned(led, "mine", "sm-261201203015-a1").returncode, 0)
            self.assertEqual(self.run_owned(led, "deleted", "sm-261201203015-a1").returncode, 0)
            self.assertEqual(self.run_owned(led, "mine", "sm-261201203015-a1").returncode, 1)
            self.assertEqual(self.run_owned(led, "left").stdout.split(), ["sm-261201203015-b2"])
            # a label the runner did not make is never noted, so never "mine"
            self.assertEqual(self.run_owned(led, "made", "plugin-e2e-408a").returncode, 2)
            self.assertEqual(self.run_owned(led, "mine", "plugin-e2e-408a").returncode, 1)
            self.assertEqual(self.run_owned(led, "mine", "plugin-e2e").returncode, 1)
            self.assertEqual(os.stat(led).st_mode & 0o777, 0o600)

    def test_runner_guards_every_delete_with_the_ledger(self):
        with open(os.path.join(HERE, "setup-matrix.sh")) as f:
            text = f.read()
        body = text[text.index("delete_account() {"):text.index("# ---------------------------------------------------------------- the Mac rows")]
        guard = body.find('owned_mine "$ACCOUNT" ||')
        self.assertGreater(guard, 0)
        self.assertLess(guard, body.index("typed_uninstall"))
        self.assertNotIn("SM_LABEL_", text)
        self.assertIn('owned_note deleted "$ACCOUNT"', text)


if __name__ == "__main__":
    unittest.main()
