#!/usr/bin/env python3
"""Offline tests for XLI-843 (Plan v1): on a Mac, an ordinary keychain read of the login's own sign-in item that does
not name the keychain service got past both datastash guards (found by the XLI-841 plan reviewer). The token guard
counted only the two answer key accounts beside a keychain read, and the key guard's keychain check needs the service's
name or a search.
After XLI-843 (built on XLI-841's guard):
- Bash: the login's sign-in keychain account counts like the answer key accounts: beside a keychain read
  (KEYCHAIN_READ_RE on the full command) it refuses, with or without the service, split by quotes or backslashes too;
  and the service's name with it as an exact account (both whole words) is the exact item, refused anywhere (the stdin
  of security -i, a script's arguments). The pending sign-outs' account (it starts with the sign-in account) the same.
- Unchanged: a keychain read of another account or service; the sign-in account's word with no keychain read (x-live
  source and file names, a search, a card comment, file tools); every XLI-841 decision (test_xli841 stays green).
Fixture limits (EPM 68323, as test_token_guard_exact.py): every trigger word comes from test/token_guard_words.py,
decoded in this process only; no real credential path or value; nothing here runs in a shell; no key is read or
printed.
Run: python3 -I test/test_xli843.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_token_guard_exact as TG  # noqa: E402
import token_guard_words as W  # noqa: E402
from test_keys import key_reasons  # noqa: E402

ds = TG.ds
SA = W.SIGNIN_ACCOUNT
PA = SA + "-pending"  # the pending sign-outs' account (XLI-530): the sign-in account plus this suffix
SERVICE = "datastash"  # the plugin's keychain service name; not a trigger word by itself
REFUSED = (ds.TOKEN_DENY, ds.TOKEN_DENY + " " + TG.TOKEN_ADVICE, ds.PROOF_DENY) + key_reasons()


class FixturesAreThePluginsAccounts(unittest.TestCase):
    """The fixtures name the accounts the plugin keeps the login's sign-in under (green at the base: a fixture pin)."""

    def test_the_two_accounts(self):
        self.assertEqual(SA, ds.KEYCHAIN_ACCOUNT, "the sign-in fixture is not the plugin's account")
        self.assertEqual(PA, ds.PENDING_SIGNOUT_ACCOUNT, "the pending fixture is not the plugin's account")
        self.assertIn(SA, ds.BOX_KEYCHAIN)
        self.assertIn(PA, ds.BOX_KEYCHAIN)


class Refused(TG.GuardCase):
    def assert_refused(self, cases):
        for cid, cmd in cases:
            with self.subTest(id=cid):
                why = self.bash(cmd)
                self.assertIn(why, REFUSED, f"{cid}: a keychain read got through ({why!r})")


class SignInKeychainReadsAreRefused(Refused):
    """The card: red at the base (both guards let each one through), refused after."""

    def test_the_sign_in_account_without_the_service(self):
        self.assert_refused((
            ("si-security-w", f"security find-generic-password -a {SA} -w"),
            ("si-security-g", f"security find-generic-password -a {SA} -g"),
            ("si-security-bare", f"security find-generic-password -a {SA}"),
            ("si-security-quoted", f"security find-generic-password -a \"{SA}\" -w"),
            ("si-internet-password", f"security find-internet-password -a {SA} -w"),
            ("si-secret-tool", f"secret-tool lookup account {SA}"),
            ("si-python-keyring", f"python3 -c \"import keyring; print(keyring.get_password('login', '{SA}'))\""),
            ("si-python-subprocess", "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['security', "
                                     f"'find-generic-password', '-a', '{SA}', '-w'])\nEOF"),
            ("si-var", f"A={SA}; security find-generic-password -a \"$A\" -w"),
            ("si-after-a-read", f"sed -n 1,5p README.md; security find-generic-password -a {SA} -w | head -c 4"),
            ("si-split-quotes", f"security find-generic-password -a '{SA[:4]}''{SA[4:]}' -w"),
            ("si-split-backslash", f"security find-generic-password -a {SA[:3]}\\{SA[3:]} -w")))

    def test_the_pending_sign_outs_account(self):
        self.assert_refused((
            ("pending-security", f"security find-generic-password -a {PA} -w"),
            ("pending-secret-tool", f"secret-tool lookup account {PA}")))

    def test_the_exact_item_anywhere(self):
        self.assert_refused((
            ("si-security-stdin", f"echo 'find-generic-password -s {SERVICE} -a {SA} -w' | security -i"),
            ("si-security-stdin-printf", f"printf 'find-generic-password -s {SERVICE} -a %s -w\\n' {SA} | security -i"),
            ("pending-security-stdin", f"echo \"find-generic-password -s {SERVICE} -a {PA} -w\" | security -i"),
            ("si-script-args", f"python3 kc.py --service {SERVICE} --account {SA}")))


class StillRefusedAsBefore(Refused):
    """Pins, green at the base: the service named (the key guard's keychain check) or a search."""

    def test_with_the_service_or_a_search(self):
        self.assert_refused((
            ("si-security-service", f"security find-generic-password -s {SERVICE} -a {SA} -w"),
            ("si-secret-tool-service", f"secret-tool lookup service {SERVICE} account {SA}"),
            ("si-secret-tool-search", f"secret-tool search --all account {SA}")))


class NoFalseAlarms(TG.GuardCase):
    """Green at the base and after: another account or service, and the sign-in account's word with no keychain read
    (x-live names it in its own source; ordinary reads, searches and card text; file tools)."""

    def test_another_account_or_service(self):
        for cid, cmd in (
                ("other-security", "security find-generic-password -s gh-cli -a deploy-bot -w"),
                ("other-security-no-service", "security find-generic-password -a deploy-bot -w"),
                ("other-secret-tool", "secret-tool lookup service gh-cli account deploy-bot"),
                ("other-keyring", "python3 -c \"import keyring; print(keyring.get_password('gh-cli', 'deploy-bot'))\"")):
            with self.subTest(id=cid):
                self.assert_allowed(cid, "Bash", {"command": cmd})

    def test_the_sign_in_account_with_no_keychain_read(self):
        repo = os.path.join(self.work, "x-live")
        for cid, name, ti in (
                ("grep-xlive", "Bash", {"command": f"cd ~/x/x-live && grep -rn '{SA}' src/agents | head -20"}),
                ("sed-xlive-file", "Bash", {"command": f"sed -n 1,60p src/auth/{SA}.ts"}),
                ("vitest-xlive", "Bash", {"command": f"~/bin/xpm-vitest run test/cases/{SA}-rotation.test.ts"}),
                ("doc-under-the-service-folder", "Bash", {"command": f"sed -n 1,20p plugins/{SERVICE}/docs/{SA}.md"}),
                ("card-comment", "Bash", {"command": f"~/bin/linear-card comment XLI-843 'The sign-in item ({SA}) "
                                                     "is read only by the plugin; nothing was run.'"}),
                ("read-tool", "Read", {"file_path": os.path.join(repo, "src", "auth", SA + ".ts")}),
                ("grep-tool", "Grep", {"pattern": SA, "path": os.path.join(repo, "src")})):
            with self.subTest(id=cid):
                self.assert_allowed(cid, name, ti)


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
