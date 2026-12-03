"""The computer sign-in fixture (XLI-583): a test's folder agent on the computer's one sign-in (plugin 1.0.97 and later),
in place of the keyed-agent fixture (an agent's own key and config saved in the config folder).
- The emailed code's login, saved with computer=True: one sign-in for the computer, no per-agent key kept here.
- The sign-in files live in the test's own config folder (or a folder of their own when the config folder is shared),
  so nothing is left for the next test in the same process.
- The folder agent's workbook (ledger_workbook_list's agent_workbook, one call in real use) is `wb` here.
- Its login answers at datastash (the login's agents list), so the sign-in is live.
- The folder is named `name`, so the folder agent's label is the name the test's assertions use.
Used by the install-set tests moved off the keyed fixture; their assertions are unchanged.
No network; a throwaway HOME and config folder, enforced by test/harness.py."""
import os

import harness
from test_email_signin import ACCESS, FILES, GRANT, LOGIN_ANSWER, REFRESH, ds
from test_status import TMP, WB

LIST_ID = "c0c0c0c0-1111-4222-8333-444444444444"
PATCHED = FILES + ("LOGIN_PREVIOUS_FILE", "_keychain_set", "computer_workbook", "computer_cred")


class OnComputer:
    """A test class's listed tests (ON_COMPUTER: their names) run on the computer sign-in fixture; its other tests keep
    the file's own fixture."""
    ON_COMPUTER = ()

    def moved(self):
        return self._testMethodName in self.ON_COMPUTER


def computer_sign_in(case, name="web-app", wb=WB, drop_keyed=None, save=True):
    """Sign this test's computer in with the computer credential and return its folder agent ({slug, name, workbook_id,
    computer}). `drop_keyed`: a keyed agent's slug the old fixture saved here, moved aside (never deleted). save=False:
    everything but the saved login (the test signs in itself, by the emailed code, which saves it as the computer's)."""
    saved = getattr(case, "saved_files", None)  # EmailSignIn: its own tearDown puts these back
    own = {}
    real_cred = saved.get("computer_cred") if isinstance(saved, dict) else None
    for k in PATCHED:
        if isinstance(saved, dict):
            saved.setdefault(k, getattr(ds, k))
        else:
            own[k] = getattr(ds, k)
    if own:
        case.addCleanup(lambda: [setattr(ds, k, v) for k, v in own.items()])
    if real_cred is not None:
        ds.computer_cred = real_cred
    # the sign-in files sit in the config folder, as in real use, when the test has its own; else in a folder of its own
    own_conf = "CONF" in (getattr(case, "saved", None) or {})
    login_dir = ds.CONF if own_conf else harness.tmpdir(case, prefix="computer-login-", dir=harness.ROOT)
    for k in FILES + ("LOGIN_PREVIOUS_FILE",):
        setattr(ds, k, os.path.join(login_dir, os.path.basename(getattr(ds, k))))
    ds._keychain_set = lambda token: False  # the refresh token goes to the mode-600 file
    ds.computer_workbook = lambda call: wb
    ds._FOLDER_KEYS.clear()
    if drop_keyed:
        for p in (ds.conf_path(drop_keyed), ds.key_path(drop_keyed)):
            if os.path.exists(p):
                os.replace(p, os.path.join(TMP, f"keyed-{os.path.basename(p)}-{os.getpid()}-{id(case)}"))
    if os.path.basename(case.folder) != name:
        case.folder = os.path.join(harness.tmpdir(case, prefix="computer-", dir=harness.ROOT), name)
        os.makedirs(case.folder)
        os.environ["CLAUDE_PROJECT_DIR"] = case.folder
        ds.record_consent([case.folder], [])
    if isinstance(getattr(case, "answers", None), dict):  # the sign-in is live at datastash (its login's agents list)
        case.answers.setdefault(ds.AGENTS_LIST_PATH, (200, {"list_id": LIST_ID, "agents": []}))
    if save:
        ds._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)
    return dict(ds.computer_agent(case.folder), workbook_id=wb)
