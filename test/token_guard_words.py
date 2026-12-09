"""The token guard's trigger words for test_token_guard_exact.py (XLI-730, fixture limits EPM 68323).

The guard refuses a shell command whose text holds one of these words, so this repository keeps them unspelled: each
one below is the base64 of the word written backwards (the limit-4 ruling: a different encoding from test_key_guards.py's
rot13, so no encoded form here can equal an older one). They are decoded only inside the test process, by word(), and
never put on a shell command line. Only trigger words live here: no credential path, no credential value.
- HELPER, HELPER_SHORT: the plugin command (long and short name) followed by its token subcommand.
- CHECKER: the plugin's status-verify subcommand word.
- ACCOUNT: the keychain account constant of the login's answer key.
- ANSWER_PREFIX: the start of an agent answer file's name.
- ACCESS_FILE, REFRESH_FILE, ANSWER_FILE: the names of the computer login's access, refresh and answer files.
- SIGNIN_ACCOUNT: the keychain account constant of the login's sign-in (refresh token) item (XLI-843).
If XLI-730 is rolled back, this file goes with it."""
import base64

ENCODED = {
    "HELPER": "bmVrb3QgaHNhdHNhdGFk",
    "HELPER_SHORT": "bmVrb3Qgc2Rk",
    "CHECKER": "eWZpcmV2LXN1dGF0cw==",
    "ACCOUNT": "eWVrLXJld3NuYQ==",
    "ANSWER_PREFIX": "LXJld3NuYS10bmVnYQ==",
    "ACCESS_FILE": "bm9zai5zc2VjY2Eubmlnb2w=",
    "REFRESH_FILE": "aHNlcmZlci5uaWdvbA==",
    "ANSWER_FILE": "cmV3c25hLm5pZ29s",
    "SIGNIN_ACCOUNT": "bmVrb3QtaHNlcmZlcg==",
}


def word(name):
    """The trigger word called name, decoded (in this process only)."""
    return base64.b64decode(ENCODED[name]).decode("utf-8")[::-1]


HELPER = word("HELPER")
HELPER_SHORT = word("HELPER_SHORT")
CHECKER = word("CHECKER")
ACCOUNT = word("ACCOUNT")
ANSWER_PREFIX = word("ANSWER_PREFIX")
ACCESS_FILE = word("ACCESS_FILE")
REFRESH_FILE = word("REFRESH_FILE")
ANSWER_FILE = word("ANSWER_FILE")
LOGIN_FILES = (ACCESS_FILE, REFRESH_FILE, ANSWER_FILE)
SIGNIN_ACCOUNT = word("SIGNIN_ACCOUNT")
