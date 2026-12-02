"""XLI-529: the pure parts of the setup test list (test/setup_matrix.py) and the runner's own rules (test/setup-matrix.sh):
the mask, the secret scan, the research section 4 state classifier, the table and the removals, that the rows are the
card's list (a to r, plus s for the 12-02 dds/datastash ruling), that every typed line uses dds, that sign-ins are paced
under the server's hourly cap, and that cleanup only uses the product's own commands. No network, no Claude session."""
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

    def test_a_bare_code_is_masked(self):
        # 1.0.94 teaches the code typed alone ("Then type just the code here")
        for line in ("typed: 482913", "> 482913", "❯ 482913 ", "code was 482913."):
            self.assertNotIn("482913", sm.mask_line(line), line)
        for keep in ("sm-261201211011-a1", "12345678", "run 20261202-101500Z", "1.0.94", "19:52:54"):
            self.assertEqual(sm.mask_line(keep), keep)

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
    def test_rows_are_the_cards_list(self):
        want = {"new-computer", "second-computer-same-folder", "home-folder", "main-view", "many-sessions",
                "subfolders-worktrees", "second-signin", "reinstall", "uninstall", "restart-mid-signin",
                "update-mid-session", "fleet-key", "private-agent", "rename", "connector-and-command",
                "expired-credential", "migration", "fresh-mac", "laptop-sleep", "both-forms",
                "x530-first-start", "x530-signin-again", "x530-not-now", "x530-uninstall-clean"}
        self.assertEqual(set(sm.ROW_NAMES), want)
        self.assertEqual(len(sm.ROW_NAMES), len(want))
        self.assertEqual({r[0] for r in sm.ROWS if r[2] == "mac"}, {"fresh-mac", "laptop-sleep"})
        letters = sorted(r[3].split(" ")[0].rstrip(".") for r in sm.ROWS)
        self.assertEqual(letters, sorted(list("abcdefghijklmnopq") + ["r1", "r2", "s", "530.1", "530.2", "530.3", "530.4"]))
        names = [r[0] for r in sm.ROWS]
        self.assertLess(names.index("x530-first-start"), names.index("x530-signin-again"))
        self.assertLess(names.index("uninstall"), names.index("x530-uninstall-clean"))  # 530.4 reads row i's uninstall

    def test_every_row_fail_names_a_research_state(self):
        for r in sm.ROWS:
            self.assertRegex(r[5], r"^\d{1,2}$", r[0])
            self.assertTrue(1 <= int(r[5]) <= 30, r[0])

    def test_the_cards_dod_lines_are_in_this_file(self):
        with open(os.path.join(HERE, "setup_matrix.py")) as f:
            text = f.read()
        for line in ("update mid-session: the dds command still resolves in the running session",
                     "second computer, same folder name: two agents labelled by computer, no -2",
                     "migration dry run maps every agent and changes nothing",
                     "no secret in any output"):
            self.assertIn(line, text)

    def test_every_row_has_a_function_in_the_runner(self):
        with open(os.path.join(HERE, "setup-matrix.sh")) as f:
            text = f.read()
        for name in sm.ROW_NAMES:
            self.assertIn(f"row_{name.replace('-', '_')}() {{", text)

    def test_missing_rows_fail_with_their_state_and_mac_rows_are_not_run_never_pass(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "new-computer.tsv"), "w") as f:
                f.write("new-computer\tPASS\t2\t18\t\t\n")
            with open(os.path.join(d, "rename.tsv"), "w") as f:
                f.write("rename\tFAIL\t1\t-\t?\tno answer\n")
            rows = sm.table(sm.read_results(d))
            by = {r[0].split(" ")[0].rstrip("."): r for r in rows}
            self.assertEqual(by["a"][1], "PASS")
            self.assertEqual(by["a"][4], "")
            self.assertEqual(by["r1"][1], "NOT RUN")
            self.assertEqual(by["r2"][1], "NOT RUN")
            self.assertEqual(by["g"][1], "FAIL")
            self.assertEqual(by["g"][4], "2")
            self.assertEqual(by["n"][4], "26")  # "?" from the row: its own state instead

    def test_report_writes_the_proof_masks_it_and_lists_what_was_removed(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "results")
            os.mkdir(res)
            with open(os.path.join(res, "second-signin.tsv"), "w") as f:
                f.write(f"second-signin\tFAIL\t4\t95\t2,1\tasked a new code; key {FAKE_TOKEN}\n")
            with open(os.path.join(res, "removed-b.txt"), "w") as f:
                f.write("account sm-261202101500-b1 (made by this run): everything in it\n")
            out = os.path.join(d, "proof.md")
            p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "report", res, out,
                                "20261202-000000Z", "300", "second-signin"], capture_output=True, text=True, check=True)
            self.assertIn("| g. Second sign-in on a signed-in computer (the 12-01 three sign-ins) | FAIL | 4 | 95 | 2,1 |",
                          p.stdout)
            self.assertIn("0 PASS, 1 FAIL, 0 NOT RUN, 0 BLOCKED-ON-OWNER; 5 min 0 s", p.stdout)
            self.assertIn("- account sm-261202101500-b1 (made by this run)", p.stdout)
            with open(out) as f:
                text = f.read()
            self.assertNotIn(FAKE_TOKEN, text)
            self.assertIn("| FAIL |", text)
            self.assertIn("Removed by this run", text)


class RunnerRulesTest(unittest.TestCase):
    """The runner's own rules, read from test/setup-matrix.sh."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(HERE, "setup-matrix.sh")) as f:
            cls.text = f.read()

    def body(self, fn):
        t = self.text
        a = t.index(f"\n{fn}() {{")
        b = t.find("\n}\n", a)
        return t[a:b]

    def test_every_typed_line_uses_dds_except_row_s_and_named_fallbacks(self):
        import re
        bad = []
        for m in re.finditer(r'(?m)^(.*?)\b(person|typed_step|type_raw|signin [^"]*)\s+"(datastash[ :]|/datastash:install)', self.text):
            line_start = self.text.rfind("\n", 0, m.start()) + 1
            fn = self.text[:m.start()].rfind("\nrow_")
            fname = self.text[fn + 1:self.text.index("(", fn)] if fn >= 0 else ""
            line = self.text[line_start:self.text.find("\n", m.start())]
            if fname == "row_both_forms" and "row_both_forms" == self.text[fn + 1:].split("(")[0]:
                continue
            if "fleet-key create" in line or "/datastash:uninstall" in line:
                continue  # the named fallbacks: the row has already FAILed on the dds form
            bad.append(line.strip())
        self.assertEqual(bad, [])
        self.assertIn('first="${3:-dds sync $EMAIL}"', self.text)

    def test_sign_ins_are_paced_under_the_hourly_cap(self):
        acq = self.body("acquire")
        self.assertLess(acq.index("pace_signin"), acq.index("e2e_server.py"))
        self.assertIn('E2E_SIGNIN_LEDGER=""', acq)  # counted once, by the runner's own ledger
        self.assertIn("pace_signin", self.body("pace_codes"))
        self.assertIn("SM_SIGNINS_PER_HOUR:-18", self.text)
        self.assertIn("pace_signin", self.body("ensure_account"))

    def test_cleanup_uses_only_the_products_own_commands_and_records_removals(self):
        import re
        for forbidden in (r"tab_delete", r"workbook_delete", r"drop-tab", r"DELETE\s+/api/v1/agent/tabs",
                          r"api DELETE", r"disconnect-all", r"disconnect-others", r"\brm\s+-"):
            self.assertIsNone(re.search(forbidden, self.text), forbidden)
        self.assertIn('removed "account $ACCOUNT', self.body("typed_uninstall"))
        self.assertIn('removed "agent $nm', self.body("row_both_forms"))
        self.assertIn("removed-zz.txt", self.text)

    def test_the_530_rows_make_their_own_account_first(self):
        # the release's card-check script never made its throwaway account; here every lane's account is made by the
        # selftest sign-in (acquire) before the lane starts, and the lane refuses a label it did not make
        main = self.text[self.text.index("\nmain() {"):]
        self.assertLess(main.index('acquire "$label"'), main.index('exec "$0" --lane $line'))
        self.assertIn("owned_mine \"$ACCOUNT\"", self.body("lane_setup"))
        self.assertIn('signin x1 "530.1: the bare email" "$EMAIL"', self.text)

    def test_a_dds_line_the_plugin_does_not_take_is_stopped_not_run_by_the_model(self):
        ts = self.body("typed_step")
        self.assertIn("Escape", ts)
        self.assertIn("return 2", ts)

    def test_a_model_turn_is_read_from_the_transcript_never_from_the_status_line(self):
        # review 1, HIGH: "esc to interrupt" also shows while the plugin's own hook runs
        ts = self.body("typed_step")
        self.assertNotIn("esc to interrupt", ts)
        self.assertIn("model_turn", ts)
        self.assertIn("hook_running", ts)
        self.assertLess(ts.index("model_turn"), ts.index("Escape"))
        self.assertIn("! hook_running", self.body("busy"))
        # the typed line's own echo is left out, not every line holding it ("OK, not now" holds "not now")
        self.assertNotIn('grep -vF -- "$1"', ts)
        self.assertIn("s == t", self.body("answer_count"))

    def test_the_code_is_typed_in_the_form_the_plugin_asks_for(self):
        si = self.body("signin")
        self.assertIn('type "datastash sync CODE"', si)
        self.assertIn("tested: $v1 updated to $TARGET_VERSION", self.body("row_update_mid_session"))

    def test_row_i_reinstall_half_is_blocked_on_the_owner_not_a_fail(self):
        ui = self.body("row_uninstall")
        self.assertIn("BLOCKED-ON-OWNER", ui)
        self.assertNotIn("signin ", ui)  # no code asked for the half that waits on the owner

    def test_a_refused_account_try_never_uses_up_the_sign_in_cap(self):
        for fn in ("acquire", "ensure_account"):
            b = self.body(fn)
            self.assertIn("pace_signin wait", b)
            self.assertLess(b.index("e2e_server.py"), b.index("note_signin"))

    def test_no_secret_value_is_written_to_a_file(self):
        mc = self.body("main_cleanup")
        self.assertNotIn('> "$sec"', mc)
        self.assertNotIn("scan-values.done", mc)
        self.assertIn('scan <(', mc)
        self.assertIn(": > \"$f\"", mc)

    def test_the_mac_rows_run_only_inside_a_temp_home_this_run_made(self):
        mf = self.body("mac_fresh")
        self.assertIn("mktemp -d", mf)
        self.assertIn("refused", mf)
        for never in ("_forget_login", "plugin uninstall", 'datastash main"'):
            self.assertNotIn(never, mf)
        ls = self.body("row_laptop_sleep")
        self.assertNotIn("pgrep -u", ls)
        self.assertIn("pane_pid", ls)

    def test_the_install_e2e_step5_expects_the_dds_line_the_plugin_shows(self):
        with open(os.path.join(HERE, "e2e-install.sh")) as f:
            e2e = f.read()
        self.assertIn('grep -qF -- "dds sync you@email.com"', e2e)
        self.assertNotIn('grep -qF -- "datastash sync you@email.com"', e2e)
        with open(os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")) as f:
            plugin = f.read()
        self.assertIn('SIGN_IN_FIRST_LINE = "Type **dds sync you@email.com**', plugin)


class TurnTest(unittest.TestCase):
    def test_hook_answer_and_model_message_after_the_last_typed_line(self):
        import json
        rec = lambda **k: json.dumps(k)
        lines = [
            rec(type="user", message={"role": "user", "content": "not now"}),
            rec(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "old"}]}),
            rec(type="user", message={"role": "user", "content": "not now"}),
            rec(type="attachment", attachment={"type": "hook_system_message", "content": "OK, not now."}),
            rec(type="attachment", attachment={"type": "hook_additional_context", "content": ["say nothing"]}),
        ]
        self.assertEqual(sm.turn(lines, "not now"), (2, False, ["OK, not now."]))
        lines.append(rec(type="assistant", message={"role": "assistant", "content": [{"type": "text", "text": "ok"}]}))
        self.assertEqual(sm.turn(lines, "not now")[:2], (2, True))
        self.assertEqual(sm.turn(lines, "dds main"), (0, False, []))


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
