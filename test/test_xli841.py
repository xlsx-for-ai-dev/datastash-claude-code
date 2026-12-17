#!/usr/bin/env python3
"""Offline tests for XLI-841 (Plan v1, rulings R-841-A..F): the token guard refused read-only commands that only name
project files whose names hold an answer key's keychain account (the agent account prefix, or the login's account).
After XLI-841:
- Bash: those two accounts count only beside a keychain read (KEYCHAIN_READ_RE on the full command), or as the exact
  keychain item anywhere (the service's name and an exact account, both whole words; quotes and backslashes dropped).
  The login file names and the checker's word keep the word-anywhere test (with XLI-730's mention mask), unchanged.
- File tools: refused by the file they open (its name is a login file's, as written or through a symlink), never by a
  word elsewhere in the path. key_path_deny is unchanged and still refuses every path in the datastash folder.
- Must pass (EPM R-841-3), as logged in build-queue.md: coordinator 26's compound read (line 826), the 10-file
  xpm-vitest run (XLI-699 plan line 358), the XLI-791 merge resolution (line 847), the owed XLI-699 card line (line 777)
  inline and in $(cat <<'EOF').
- Must stay refused: keychain reads of either account (with or without the service, split by quotes), the exact item
  sent to security's stdin, and every read of the login's answer key FILE (cat, head, cp, base64, a redirect; full
  path, ~, $HOME, quoted, relative): key_path_deny alone refuses each of those (R-841-F premise).
Fixture limits (EPM 68323, as test_token_guard_exact.py): every trigger word comes from test/token_guard_words.py,
decoded in this process only; no real credential path or value (key paths are in test/harness.py's throwaway HOME);
nothing here runs in a shell; no key file is read or printed.
Run: python3 -I test/test_xli841.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_token_guard_exact as TG  # noqa: E402
import token_guard_words as W  # noqa: E402
from test_keys import HOME, key_reasons  # noqa: E402

ds = TG.ds
AP, AK, CK, AN, RF = W.ANSWER_PREFIX, W.ACCOUNT, W.CHECKER, W.ANSWER_FILE, W.REFRESH_FILE
KEYDIR, kp = TG.KEYDIR, TG.kp
SERVICE = "datastash"  # the plugin's keychain service name; not a trigger word by itself
REFUSED = (ds.TOKEN_DENY, ds.TOKEN_DENY + " " + TG.TOKEN_ADVICE, ds.PROOF_DENY) + key_reasons()

# Coordinator 26, build-queue.md line 826 (lane 1, XLI-836 planner): the compound read in an x-live worktree.
S1 = (f"sed -n '140,175p' test/cases/agent-events.test.ts && sed -n '190,215p' test/cases/{AP}circle.test.ts && "
      "cat arch/components/kernel/component.json && ls arch/components && ls src/kernel")
S1_SEMI = (f"sed -n 140,175p test/cases/agent-events.test.ts; echo '---'; sed -n 190,215p test/cases/{AP}circle.test.ts; "
           "echo '---'; cat arch/components/kernel/component.json; echo '---'; ls arch/components; echo '---'; "
           "ls src/kernel")
# XLI-699 plan line 358: the 10 files of the proof run.
TEN = [f"test/cases/{n}.test.ts" for n in ("adopt-old-agent", AP + "typed", "agent-login-agents", "agent-login-e2e",
                                           "agent-login-parity", "computer-folder-agent", "device-login",
                                           "own-login-agents", "typed-sync", "uninstall-all")]
# build-queue.md line 777: owed XLI-699 card line #1, verbatim.
OWED_1 = ("Guard refusal 12-08 (coordinator 21, planner): one re-run of the 10 flipped test files to print failing "
          "lines, two greps and one Read of " + AP + "typed.test.ts were refused by the session's datastash guard (that "
          "session still loaded 1.0.131 hooks); not retried or reworded; flip lines pinned by reading test source where "
          "possible. Coordinator 21's own card comment was refused the same way.")
# build-queue.md line 847: XLI-791's merge resolution (inline python heredoc on the probe's two case lists, then the
# old-name grep), in the mid-merge worktree.
MERGE_FIX = ("cd ~/x/wt-791m && python3 - <<'EOF'\np = 'scripts/xlive-live-probe.sh'\ns = open(p).read()\n"
             "for old in ('effect', 'undo', 'circle'):\n"
             f"    s = s.replace('{AP}' + old, 'answers-' + old)\n"
             "open(p, 'w').write(s)\nprint('ok')\nEOF\n"
             f"grep -rn '{AP}' scripts src test | head -20")


class LoggedShapesPass(TG.GuardCase):
    """EPM R-841-3 must-pass shapes. Red at the base (TOKEN_DENY from the agent account prefix), except the two inline
    comment forms, which XLI-730's mask already lets through (kept as pins)."""

    def test_s1_compound_read_in_a_worktree(self):
        for cid, cmd in (("s1-and", S1), ("s1-semicolons", S1_SEMI)):
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})

    def test_s2_vitest_run_of_the_ten_files(self):
        for cid, cmd in (("s2-plain", "~/bin/xpm-vitest run " + " ".join(TEN)),
                         ("s2-verbose-tail", "~/bin/xpm-vitest run " + " ".join(TEN) + " --reporter=verbose 2>&1 | tail -80")):
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})

    def test_s3_merge_on_the_branch_that_renames_the_answer_tests(self):
        for cid, cmd in (
                ("s3-merge-fix", MERGE_FIX),
                ("s3-git-mv", f"cd ~/x/wt-791m && git mv test/cases/{AP}circle.test.ts test/cases/answers-circle.test.ts"),
                ("s3-merge-msg", f"git -C ~/x/wt-791m merge origin/main -m 'Merge main: {AP}effect, undo and circle cases "
                                 "are answers-* now'")):
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})

    def test_s4_card_comment_naming_them(self):
        q = OWED_1.replace("'", "'\\''")
        for cid, cmd in (("s4-heredoc-subst", f"~/bin/linear-card comment XLI-699 \"$(cat <<'EOF'\n{OWED_1}\nEOF\n)\""),
                         ("s4-double", f'~/bin/linear-card comment XLI-699 "{OWED_1}"'),  # pin: green at the base
                         ("s4-single", f"~/bin/linear-card comment XLI-699 '{q}'")):  # pin: green at the base
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})


class NearMissesPass(TG.GuardCase):
    """R-841-E: one realistic false-positive test per plain-substring entry. Red at the base: the login account in a
    migration's name, and file tools on project files named with either account. Green at the base (pins): the checker's
    word and the login file names in mention text and search patterns, which name no repo file (P6)."""

    def test_the_login_account_in_a_migration_name(self):
        for cid, cmd in (("cat-migration", f"cat migrations/2027-03-09-ledger-login-{AK}.sql"),
                         ("sed-migration", f"sed -n 1,30p migrations/2027-02-18-ledger-device-grant-{AK}.sql | head -30")):
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})

    def test_file_tools_on_project_files_named_with_an_account(self):
        repo = os.path.join(self.work, "x-live")
        for cid, name, ti in (
                ("read-answer-test", "Read", {"file_path": os.path.join(repo, "test", "cases", AP + "typed.test.ts")}),
                ("edit-answer-test", "Edit", {"file_path": os.path.join(repo, "test", "cases", AP + "circle.test.ts"),
                                              "old_string": "a", "new_string": "b"}),
                ("read-migration", "Read", {"file_path": os.path.join(repo, "migrations",
                                                                      f"2027-03-09-ledger-login-{AK}.sql")}),
                ("grep-in-answer-test", "Grep", {"pattern": "inbox", "path": os.path.join(repo, "test", "cases",
                                                                                          AP + "circle.test.ts")})):
            with self.subTest(id=cid):
                self.assert_allowed(cid, name, ti)

    def test_the_checkers_word_as_mention_and_search(self):
        for cid, name, ti in (
                ("comment", "Bash", {"command": f"~/bin/linear-card comment XLI-841 'The typed checker (datastash {CK}) "
                                                "stays refused; nothing was run.'"}),
                ("grep-tool", "Grep", {"pattern": CK, "path": os.path.join(self.work, "plugin", "commands")})):
            with self.subTest(id=cid):
                self.assert_allowed(cid, name, ti)

    def test_the_login_file_names_as_mention_and_search(self):
        for cid, name, ti in (
                ("vitest-device-login", "Bash", {"command": "~/bin/xpm-vitest run test/cases/device-login.test.ts"}),
                ("grep-quoted", "Bash", {"command": f"grep -n '{RF}' plugins/{SERVICE}/scripts/{SERVICE}"}),
                ("comment", "Bash", {"command": f"~/bin/linear-card comment XLI-841 'The login keeps {RF} and {AN}; "
                                                "nothing was read.'"})):
            with self.subTest(id=cid):
                self.assert_allowed(cid, name, ti)


class KeychainItemsStayRefused(TG.GuardCase):
    """R-841-B: an account beside a keychain read, and the exact item anywhere, stay refused. Green at the base (the
    word-anywhere test), except the account split by quotes (red: the base's plain substring test misses it)."""

    def assert_refused(self, cases):
        for cid, cmd in cases:
            with self.subTest(id=cid):
                why = self.bash(cmd)
                self.assertIn(why, REFUSED, f"{cid}: a keychain read got through ({why!r})")

    def test_an_account_beside_a_keychain_read(self):
        self.assert_refused((
            ("agent-security-no-service", f"security find-generic-password -a {AP}lane3 -w"),
            ("agent-security-service", f"security find-generic-password -s {SERVICE} -a {AP}lane3 -w"),
            ("agent-secret-tool", f"secret-tool lookup account {AP}lane3"),
            ("agent-secret-tool-search", f"secret-tool search --all account {AP}lane3"),
            ("agent-python-keyring", f"python3 -c \"import keyring; print(keyring.get_password('x', '{AP}lane3'))\""),
            ("agent-python-subprocess", "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['security', "
                                        f"'find-generic-password', '-a', '{AP}lane3', '-w'])\nEOF"),
            ("agent-var", f"A={AP}lane3; security find-generic-password -a \"$A\" -w"),
            ("agent-after-a-read", f"sed -n 1,5p test/cases/{AP}typed.test.ts; security find-generic-password -a {AP}x -w"),
            ("login-security-no-service", f"security find-generic-password -a {AK} -w"),
            ("login-secret-tool-no-service", f"secret-tool lookup account {AK}")))

    def test_the_exact_item_anywhere(self):
        self.assert_refused((
            ("login-security-stdin", f"echo 'find-generic-password -s {SERVICE} -a {AK} -w' | security -i"),
            ("agent-security-stdin", f"printf 'find-generic-password -s {SERVICE} -a %s -w\\n' {AP}lane3 | security -i"),
            ("agent-variable-slug", f"S=lane3; echo \"find-generic-password -s {SERVICE} -a {AP}$S -w\" | security -i"),
            ("login-script-args", f"python3 kc.py --service {SERVICE} --account {AK}")))

    def test_an_account_split_by_quotes_or_backslashes(self):
        """Red at the base: a quote or backslash inside the account hides it from the plain substring test, and the key
        guard's keychain check needs the service's name or a search."""
        self.assert_refused((
            ("login-split-quotes", f"security find-generic-password -a '{AK[:3]}''{AK[3:]}' -w"),
            ("agent-split-backslash", f"security find-generic-password -a {AP[:4]}\\{AP[4:]}lane3 -w")))


class AnswerKeyFileReadsStayRefused(TG.GuardCase):
    """R-841-F: a Bash read of an answer key FILE stays refused by path, with no keychain read in the command; and
    key_path_deny alone refuses each one (the premise: the fix never relies on the token guard's words for these).
    Green at the base and after."""

    def cases(self):
        agent_answer = "agent-lane3." + AN.split(".", 1)[1]  # an agent's answer key file
        tilde = "~/" + os.path.relpath(KEYDIR, HOME)
        return (("cat-full", f"cat {kp(AN)}"), ("cat-tilde", f"cat {tilde}/{AN}"),
                ("cat-home-var", f"cat $HOME/{os.path.relpath(KEYDIR, HOME)}/{AN}"),
                ("cat-home-braces", f"cat \"${{HOME}}/{os.path.relpath(KEYDIR, HOME)}/{AN}\""),
                ("cat-quoted", f"cat '{kp(AN)}'"), ("head", f"head -c 20 {kp(AN)}"),
                ("cp", f"cp {kp(AN)} /tmp/x.txt"), ("base64", f"base64 {tilde}/{AN}"),
                ("redirect", f"wc -c < {kp(AN)}"), ("relative", f"cd {KEYDIR} && cat ./{AN}"),
                ("relative-dotdot", f"cd {KEYDIR}/state && cat ../{AN}"),
                ("agent-file-full", f"cat {kp(agent_answer)}"), ("agent-file-tilde", f"head {tilde}/{agent_answer}"))

    def test_refused_by_the_hook(self):
        for cid, cmd in self.cases():
            with self.subTest(id=cid):
                self.assertIn(self.bash(cmd), REFUSED, cid)

    def test_key_path_deny_alone_refuses_each(self):
        for cid, cmd in self.cases():
            with self.subTest(id=cid):
                inp = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
                       "cwd": self.work}
                self.assertIsNotNone(ds.key_path_deny(inp), f"{cid}: key_path_deny lets it through")


class FileToolsByPath(TG.GuardCase):
    """R-841-C: a file tool on a login file stays refused with the token words, as written, by ~, or through a symlink
    in a project folder; a key folder path stays refused by key_path_deny. Green at the base and after."""

    def test_login_files_by_path(self):
        link = os.path.join(self.work, "notes-link")
        if not os.path.lexists(link):
            os.symlink(kp(RF), link)
        for cid, name, ti, want in (
                ("read-full", "Read", {"file_path": kp(RF)}, (ds.TOKEN_DENY,)),
                ("read-tilde", "Read", {"file_path": "~/" + os.path.relpath(kp(AN), HOME)}, (ds.TOKEN_DENY,)),
                ("grep-path", "Grep", {"pattern": "x", "path": kp(AN)}, (ds.TOKEN_DENY,)),
                ("glob-name", "Glob", {"pattern": "**/" + RF}, (ds.TOKEN_DENY,)),
                ("read-symlink", "Read", {"file_path": link}, REFUSED),
                ("read-keydir-other", "Read", {"file_path": kp("notes.md")}, key_reasons())):
            with self.subTest(id=cid):
                self.assertIn(self.reason(name, ti), want, cid)


_GUARD_WAS = []


def setUpModule():  # XLI-1154: the token and key guards are off by default; this file tests them switched on
    _GUARD_WAS.append(os.environ.get("DATASTASH_TOKEN_GUARD"))
    os.environ["DATASTASH_TOKEN_GUARD"] = "1"


def tearDownModule():  # puts back what was there (a file that runs another file's tests keeps its own setting)
    was = _GUARD_WAS.pop()
    if was is None:
        os.environ.pop("DATASTASH_TOKEN_GUARD", None)
    else:
        os.environ["DATASTASH_TOKEN_GUARD"] = was


if __name__ == "__main__":
    unittest.main()
