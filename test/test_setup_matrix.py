#!/usr/bin/env python3
"""Tests for the setup test list's own logic (XLI-529): how a typed line is judged from recorded session transcripts,
the secret scan of every file a run leaves, the removal guard for throwaway HOMEs, the account ledger, the table, and
the runner's fixed rules (never a key press but a dialog's option, no token kept, nothing to the trash folder).
Run: python3 -I test/test_setup_matrix.py"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import setup_matrix as sm  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "setup-matrix")
RUNNER = os.path.join(HERE, "setup-matrix.sh")


def lines(name):
    with open(os.path.join(FIX, name)) as f:
        return f.readlines()


def after_last(name, marker):
    """The entries after the last line holding MARKER (where the runner's snap would be)."""
    ls = lines(name)
    i = max(n for n, l in enumerate(ls) if marker in l)
    return ls[i + 1:]


class Rows(unittest.TestCase):
    def test_every_card_case_and_the_extra_rows(self):
        titles = " ".join(r[3] for r in sm.ROWS)
        for case in "abcdefghjklmnopq":
            self.assertRegex(titles, rf"(^| ){case}\. ", case)
        for x in ("i1.", "i2.", "r1.", "r2.", "530.1", "530.2", "530.3", "530.4", "s."):
            self.assertIn(x, titles)

    def test_card_words_its_dod_check_reads(self):
        with open(os.path.join(HERE, "setup_matrix.py")) as f:
            src = f.read()
        for words in ("update mid-session: the dds command still resolves in the running session",
                      "second computer, same folder name: two agents labelled by computer, no -2",
                      "migration dry run maps every agent and changes nothing", "no secret in any output"):
            self.assertIn(words, src)

    def test_lanes_and_states(self):
        for name, lane, needs, _t, _g, state in sm.ROWS:
            self.assertIn(lane, "abcdm")
            self.assertEqual(needs == "mac", lane == "m")
            self.assertRegex(state, r"^\d+$", name)


class JudgeRecordedTranscripts(unittest.TestCase):
    """Recorded 1.0.94 sessions (test/fixtures/setup-matrix, reduced, no email, code or key)."""

    def j(self, entries, line, answer=""):
        return sm.judge_lines(entries, line, answer)

    def test_not_now_is_the_plugins_even_with_the_model_turn_after_its_note(self):
        # review 1: "not now" was scored "went to the model"; its turn holds the plugin's own message and note
        r = self.j(lines("not-now-then-email.jsonl"), "not now", "OK, not now")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})

    def test_the_bare_email_after_not_now_went_to_the_model(self):
        r = self.j(lines("not-now-then-email.jsonl"), "you@example.com", "Check your email")
        self.assertEqual((r["verdict"], r["done"], r["answered"]), ("model", True, False))

    def test_make_private_is_the_plugins_own_steps(self):
        # review 2: the plugin's own-steps note, then the model calling the plugin's own tools: the plugin took it
        r = self.j(lines("make-private.jsonl"), "make sm-nc private", "[Pp]rivate")
        self.assertEqual(r["verdict"], "plugin")
        self.assertTrue(r["done"])

    def test_make_private_while_its_flow_still_runs_is_never_the_model(self):
        ls = lines("make-private.jsonl")
        cut = next(n for n, l in enumerate(ls) if "ledger_agents_list" in l and '"assistant"' in l)
        r = self.j(ls[:cut + 1], "make sm-nc private")
        self.assertEqual((r["verdict"], r["done"]), ("plugin", False))

    def test_a_line_whose_hook_still_runs_is_pending_not_the_model(self):
        # review 1: the status line showed "esc to interrupt" while the plugin's own hook ran
        ls = lines("make-private.jsonl")
        cut = next(n for n, l in enumerate(ls) if '"content": "make sm-nc private"' in l)
        r = self.j(ls[:cut + 1], "make sm-nc private")
        self.assertEqual((r["verdict"], r["done"]), ("pending", False))

    def test_dds_main_went_to_the_model_and_datastash_main_is_the_plugins(self):
        self.assertEqual(self.j(lines("dds-main.jsonl"), "dds main")["verdict"], "model")
        self.assertEqual(self.j(lines("datastash-main.jsonl"), "datastash main")["verdict"], "plugin")

    def test_signed_in_sync_answered_by_the_plugin_and_status_by_the_model(self):
        ls = lines("signed-in-sync-and-status.jsonl")
        r = self.j(ls, "dds sync you@example.com", "[Aa]lready signed in")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})
        r = self.j(ls, "datastash sync you@example.com", "[Aa]lready signed in")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})
        self.assertEqual(self.j(ls, "dds status")["verdict"], "model")

    def test_remove_and_uninstall_forms(self):
        ls = lines("remove-and-uninstall.jsonl")
        self.assertEqual(self.j(ls, "dds remove i-dds-12020534d")["verdict"], "model")
        r = self.j(ls, "datastash remove i-12020534d", "is removed from datastash")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})
        self.assertEqual(self.j(ls, "dds uninstall", "delete everything")["verdict"], "model")

    def test_a_line_the_hook_answers_itself_is_never_recorded_as_a_prompt(self):
        tail = after_last("remove-and-uninstall.jsonl", "turn_duration")
        r = self.j(tail, "datastash uninstall", "delete everything for all of your agents")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})

    def test_the_sign_in_lines(self):
        ls = lines("bare-email-signin.jsonl")
        r = self.j(ls, "you@example.com", "Check your email")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})
        r = self.j(ls, "<code>", "Signed in")
        self.assertEqual(r, {"verdict": "plugin", "done": True, "answered": True})

    def test_a_wake_after_the_line_is_not_the_lines_turn(self):
        # after the code, the listener's Stop-hook wake starts a model turn: it is the wake's, never the line's
        ls = lines("bare-email-signin.jsonl")
        i = next(n for n, l in enumerate(ls) if '"content": "<code>"' in l)
        j = next(n for n, l in enumerate(ls) if "task-notification" in l)
        plain = [l for l in ls[i:j] if "UserPromptSubmit" not in l and "the plugin's own" not in l and '"Stop"' not in l]
        r = self.j(plain + ls[j:], "<code>")
        self.assertEqual(r["verdict"], "model")  # its own turn had a model reply and no plugin handling
        r = self.j(ls[i:i + 1] + ls[j:], "<code>")
        self.assertEqual(r["verdict"], "pending")  # nothing of its own: the wake's model turn does not count
        self.assertTrue(r["done"])

    def test_nothing_after_the_snap_is_pending(self):
        self.assertEqual(self.j([], "dds main"), {"verdict": "pending", "done": False, "answered": False})

    def test_the_judge_prints_no_transcript_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.writelines(lines("bare-email-signin.jsonl"))
            out = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "judge", d],
                                 input=json.dumps({"SM_SNAP": "", "SM_LINE": "you@example.com", "SM_ANSWER": "Check"}),
                                 capture_output=True, text=True).stdout
            self.assertEqual(out.split(), ["verdict=plugin", "done=1", "answered=1"])


class Fix530(unittest.TestCase):
    """Review fixes: 530.2 is judged from the plugin's own answer in the transcript; 530.4 from the product's word."""

    def j(self, ls, typed, answer=""):
        return sm.judge_lines(ls, typed, answer)

    def test_530_2_nothing_changed_is_read_from_the_transcript_even_after_a_wake(self):
        ls = lines("signed-in-sync-and-status.jsonl")
        rx = "[Aa]lready signed in.*Nothing changed"
        self.assertTrue(self.j(ls, "dds sync you@example.com", rx)["answered"])
        # a wake the runner causes right after (a model turn with its own output) never hides the line's answer
        wake = [l for l in lines("bare-email-signin.jsonl") if "task-notification" in l]
        self.assertTrue(wake)
        r = self.j(ls + wake, "dds sync you@example.com", rx)
        self.assertEqual((r["verdict"], r["answered"]), ("plugin", True))
        # an answer without "Nothing changed" does not match
        cut = [l.replace("Nothing changed", "Something changed") for l in ls]
        self.assertFalse(self.j(cut, "dds sync you@example.com", rx)["answered"])

    def test_530_2_row_uses_no_screen_tail(self):
        with open(RUNNER) as f:
            src = f.read()
        row = src[src.index("row_x530_signin_again() {"):src.index("row_x530_not_now() {")]
        self.assertIn('typed_step "dds sync $EMAIL" "[Aa]lready signed in.*Nothing changed"', row)
        self.assertNotIn("$STEP", row)

    CHECK_YES = "signed in: yes (this computer is signed in to datastash)\nif the datastash connector's tools ...\n"
    CHECK_NO = "signed in: no (run datastash login)\n"
    DOCTOR_YES = "datastash doctor (local setup checks; information only)\nok: sign-in: this computer is signed in to datastash.\n"
    DOCTOR_NO = "datastash doctor (local setup checks; information only)\nnote: uninstall: the last one finished; everything was deleted.\n"

    def test_530_4_sign_in_still_present_fails(self):
        for text in (self.CHECK_YES + self.DOCTOR_YES, self.CHECK_NO + self.DOCTOR_YES,
                     "signed in: waiting (the person has not approved the code yet)\n"):
            why = sm.after_uninstall(text, True)
            self.assertTrue(why.startswith("a sign-in is still present"), why)

    def test_530_4_signed_out_without_the_products_word_is_a_gap_not_a_pass(self):
        self.assertTrue(sm.after_uninstall(self.CHECK_NO + self.DOCTOR_NO, True).startswith(sm.GAP))
        self.assertTrue(sm.after_uninstall("", False).startswith(sm.GAP))
        self.assertEqual(sm.after_uninstall("note: no sign-in material is left on this computer.\n", True), "")

    def test_530_4_never_echoes_the_output(self):
        out = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "after-uninstall", "1"],
                             input=self.CHECK_YES + "secretish-zzz\n", capture_output=True, text=True).stdout
        self.assertIn("a sign-in is still present", out)
        self.assertNotIn("secretish-zzz", out)


class JudgeFromASnap(unittest.TestCase):
    def test_only_lines_after_the_snap_count_and_new_files_count_whole(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "p"))
            a = os.path.join(d, "p", "a.jsonl")
            ls = lines("signed-in-sync-and-status.jsonl")
            i = next(n for n, l in enumerate(ls) if '"content": "dds status"' in l)
            with open(a, "w") as f:
                f.writelines(ls[:i])
            before = sm.snap(d)
            self.assertEqual(before, {a: i})
            r = sm.judge_root(d, before, "dds sync you@example.com", "[Aa]lready")
            self.assertEqual(r["verdict"], "pending")  # the earlier sign-in line is before the snap
            with open(a, "a") as f:
                f.writelines(ls[i:])
            self.assertEqual(sm.judge_root(d, before, "dds status")["verdict"], "model")
            b = os.path.join(d, "p", "b.jsonl")
            with open(b, "w") as f:
                f.writelines(lines("datastash-main.jsonl"))
            self.assertEqual(sm.judge_root(d, before, "datastash main")["verdict"], "plugin")
            self.assertEqual(sm.woke(d, before), 2)
            self.assertEqual(sm.woke(d, sm.snap(d)), 0)
            self.assertEqual(sm._parse_snap(f"{a}\t3\n"), {a: 3})


class SecretScan(unittest.TestCase):
    """The scan the run ends with: every file the run left, secret shapes and the exact values (by pipe)."""

    def tree(self, d, files):
        for rel, text in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def run_scan(self, paths, exact=""):
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "scan", *paths],
                              input=exact, capture_output=True, text=True)

    def test_each_secret_shape_and_value_fails_the_scan_and_none_is_printed(self):
        planted = {
            "logs/lane-a.log": "ok\nkey dsfk_" + "A" * 43 + "\n",
            "logs/lane-b.log": "token dsrt_abcdefghijklmnop\n",
            "logs/lane-c.log": "typed: selftest-oauth-sm-261202061000-a1@example.invalid\n",
            "logs/lane-d.log": "typed: 482913\n",
            "proof.md": "| a | PASS |\nagent key ldgr_agent_abcdefghijk\n",
            "state/ledger": "claude sk-ant-oat01-abcdefghijklmnop\n",
            "state/other": "the selftest value: q9Zk3vLmP0aRtY7u\n",
        }
        with tempfile.TemporaryDirectory() as d:
            self.tree(d, planted)
            r = self.run_scan([os.path.join(d, "logs"), os.path.join(d, "proof.md"), os.path.join(d, "state")],
                              "q9Zk3vLmP0aRtY7u\n")
            self.assertEqual(r.returncode, 1)
            self.assertIn("7 findings", r.stdout)
            for secret in ("dsfk_", "dsrt_abc", "selftest-oauth", "482913", "ldgr_", "sk-ant", "q9Zk3vLmP0aRtY7u"):
                self.assertNotIn(secret, r.stdout + r.stderr)
            self.assertIn("exact value", r.stdout)

    def test_a_clean_run_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.tree(d, {"logs/run.log": "[06:10:00Z] typed: dds sync <email>\n[06:10:05Z] typed: <code>\n"
                                          "removed: account sm-261202061000-a1 (made by this run)\n1764655800\n",
                          "proof.md": "| a. New computer | PASS | 2 | 27 |\nyou@email.com noreply@anthropic.com\n"})
            r = self.run_scan([d], "q9Zk3vLmP0aRtY7u\n")
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 findings", r.stdout)

    def test_what_a_run_left_is_listed_by_time(self):
        with tempfile.TemporaryDirectory() as d:
            self.tree(d, {"old": "x", "new/a": "y"})
            t = time.time()
            os.utime(os.path.join(d, "old"), (t - 3600, t - 3600))
            self.assertEqual(sm.leftovers(t - 10, [d, os.path.join(d, "missing")]), [os.path.join(d, "new", "a")])

    def test_the_mask_never_stops_on_bytes_that_are_not_utf8(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "setup_matrix.py"), "mask"],
                           input=b"cut \xe2\x94 line\ncode 123456\n", capture_output=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.decode().splitlines()[1], "code <code>")

    def test_the_mask(self):
        line = "typed: dds sync selftest-oauth-x@example.invalid then 123456, key dsfk_" + "b" * 30
        m = sm.mask_line(line)
        self.assertNotIn("selftest-oauth", m)
        self.assertNotIn("123456", m)
        self.assertNotIn("dsfk_", m)
        self.assertEqual(sm.mask_line("dds sync you@email.com at 06:10:00 run 20261202-061000Z"),
                         "dds sync you@email.com at 06:10:00 run 20261202-061000Z")
        self.assertEqual(sm.find_secrets(m), [])


class Homes(unittest.TestCase):
    """A HOME is removed only when it lies in this run's root and carries this run's marker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        os.makedirs(self.root)
        with open(os.path.join(self.root, sm.MARKER), "w") as f:
            f.write("run-1\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_and_remove(self):
        h = sm.new_home(self.root, "run-1", "a/nc")
        with open(os.path.join(h, "the-credential"), "w") as f:
            f.write("secret")
        sm.remove_home(self.root, "run-1", h)
        self.assertFalse(os.path.exists(h))

    def test_refusals(self):
        h = sm.new_home(self.root, "run-1", "a/bs1")
        with self.assertRaises(ValueError):
            sm.remove_home(self.root, "run-2", h)  # another run's id
        outside = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(outside)
        with open(os.path.join(outside, sm.MARKER), "w") as f:
            f.write("run-1\n")
        with self.assertRaises(ValueError):
            sm.remove_home(self.root, "run-1", outside)  # not in the root
        bare = os.path.join(self.root, "a", "nomark")
        os.makedirs(bare)
        with self.assertRaises(ValueError):
            sm.remove_home(self.root, "run-1", bare)  # no marker
        with self.assertRaises(ValueError):
            sm.remove_home(self.root, "run-1", self.root)
        with self.assertRaises(ValueError):
            sm.new_home(self.root, "run-1", "../x")
        self.assertTrue(os.path.isdir(h) and os.path.isdir(outside) and os.path.isdir(bare))

    def test_the_root_goes_only_when_empty(self):
        h = sm.new_home(self.root, "run-1", "a/nc")
        with self.assertRaises(ValueError):
            sm.remove_root(self.root, "run-1")
        sm.remove_home(self.root, "run-1", h)
        with self.assertRaises(ValueError):
            sm.remove_root(self.root, "run-2")
        sm.remove_root(self.root, "run-1")
        self.assertFalse(os.path.exists(self.root))


class Ledger(unittest.TestCase):
    def test_made_deleted_left(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "owned.tsv")
            a, b = sm.make_label("261202061000", "a", 1), sm.make_label("261202061000", "b", 2)
            sm.owned_note(p, "made", a)
            sm.owned_note(p, "made", b)
            sm.owned_note(p, "deleted", a)
            self.assertEqual(sm.owned_left(p), [b])
            with self.assertRaises(ValueError):
                sm.owned_note(p, "made", "someone-else")
            with self.assertRaises(ValueError):
                sm.make_label("2612", "a", 1)


class Table(unittest.TestCase):
    def test_report(self):
        with tempfile.TemporaryDirectory() as d:
            res = os.path.join(d, "results")
            os.makedirs(res)
            with open(os.path.join(res, "new-computer.tsv"), "w") as f:
                f.write("new-computer\tPASS\t2\t27\t\tok\n")
            with open(os.path.join(res, "reinstall-new-account.tsv"), "w") as f:
                f.write("reinstall-new-account\tBLOCKED-ON-OWNER\t-\t-\t\topen decision\n")
            with open(os.path.join(res, "removed-a.txt"), "w") as f:
                f.write("account sm-261202061000-a1 (made by this run)\n")
            out = os.path.join(d, "p.md")
            buf = io.StringIO()
            old = sys.stdout
            sys.stdout = buf
            try:
                sm.report(res, out, "20261202-061000Z", 754, [])
            finally:
                sys.stdout = old
            with open(out) as f:
                t = f.read()
            self.assertIn("| a. New computer (fresh Linux user) | PASS | 2 | 27 |", t)
            self.assertIn("| BLOCKED-ON-OWNER |", t)
            self.assertRegex(t, r"\| r1\. Fresh Mac user \| NOT RUN \|")
            self.assertRegex(t, r"\| c\. Home folder \| FAIL \| - \| - \| 4 \| the row did not finish")
            self.assertIn("run time 12 min 34 s", t)
            self.assertIn("- account sm-261202061000-a1 (made by this run)", t)


class RunnerRules(unittest.TestCase):
    def setUp(self):
        with open(RUNNER) as f:
            self.src = f.read()
        self.code = "\n".join(l for l in self.src.splitlines() if not l.lstrip().startswith("#"))

    def test_bash_syntax(self):
        self.assertEqual(subprocess.run(["bash", "-n", RUNNER]).returncode, 0)

    def test_never_a_key_that_interrupts(self):
        self.assertNotRegex(self.code, r"send-keys[^\n]*\b(Escape|C-c)\b")
        self.assertNotIn("busy()", self.code)

    def test_secrets_stay_in_the_homes(self):
        self.assertIn("E2E_SERVER_TOKEN_FILE=/dev/null", self.code)
        self.assertNotRegex(self.code, r"(mv|cp)[^\n]*trash")
        self.assertNotIn("scan-values", self.code)
        self.assertNotIn(".secret\"", self.code.replace('selftest-oauth.secret"', ""))
        self.assertNotRegex(self.code, r"code=\"\$\(selftest_code")  # the code goes by pipe into a tmux buffer
        self.assertIn("tm load-buffer", self.code)
        self.assertIn("TMPDIR='$h/tmp'", self.code)

    def test_typed_lines_use_dds_but_where_a_row_compares_or_an_old_release_asks(self):
        # the datastash form is typed only by row s (it compares the two forms), by the fleet-key row's fallback after
        # the dds form was not taken (a FAIL already), and by row k on a release that asks for it (code_form)
        s_row = self.code[self.code.index("row_both_forms() {"):self.code.index("UNINSTALLED=")]
        rest = self.code.replace(s_row, "")
        typed = re.findall(r'(?:person|typed_step) "((?:dds|datastash)[^"]*)"', rest)
        self.assertIn("dds sync $EMAIL", typed)
        self.assertEqual([t for t in typed if not t.startswith("dds ")], ["datastash fleet-key create $f"])
        self.assertIn('the datastash form was used to go on" 10\n    typed_step "datastash fleet-key create', rest)
        # row s types each command once in each form: sync EMAIL and status by name, the rest in loops over $form
        self.assertEqual(len(re.findall(r'typed_step "datastash', s_row)), len(re.findall(r'typed_step "dds', s_row)))

    def test_removals_are_guarded_and_recorded(self):
        self.assertIn('sm remove-home "$ROOT" "$RUNID"', self.code)
        self.assertNotRegex(self.code, r"\brm -")
        self.assertIn('removed "account $ACCOUNT', self.code)


class E2EInstallStep5(unittest.TestCase):
    def test_step_5_expects_the_dds_form(self):
        with open(os.path.join(HERE, "e2e-install.sh")) as f:
            src = f.read()
        self.assertIn('grep -qF -- "dds sync you@email.com"', src)
        self.assertNotIn('grep -qF -- "datastash sync you@email.com"', src)


if __name__ == "__main__":
    unittest.main()
