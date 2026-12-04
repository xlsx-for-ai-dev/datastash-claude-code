"""The computer sign-in fixture (XLI-583): a test's folder agent on the computer's one sign-in (plugin 1.0.97 and later),
in place of the keyed-agent fixture (an agent's own key and config saved in the config folder).
- The emailed code's login, saved with computer=True: one sign-in for the computer, no per-agent key kept here.
- The sign-in files live in the test's own config folder (or a folder of their own when the config folder is shared),
  so nothing is left for the next test in the same process.
- The folder agent's workbook (ledger_workbook_list's agent_workbook, one call in real use) is `wb` here.
- Its login answers at datastash (the login's agents list), so the sign-in is live.
- The folder is named `name`, so the folder agent's label is the name the test's assertions use.
Used by the install-set (XLI-583) and function-set (XLI-584) tests moved off the keyed fixture; their assertions are
unchanged.
No network; a throwaway HOME and config folder, enforced by test/harness.py."""
import os

import harness

LIST_ID = "c0c0c0c0-1111-4222-8333-444444444444"


class OnComputer:
    """A test class's listed tests (ON_COMPUTER: their names) run on the computer sign-in fixture; its other tests keep
    the file's own fixture."""
    ON_COMPUTER = ()

    def moved(self):
        return self._testMethodName in self.ON_COMPUTER


class MovedOnComputer(OnComputer):
    """XLI-584: the listed tests (ON_COMPUTER) of a function-set class run on the computer sign-in fixture, as COMPUTER
    (on_computer's arguments: the keyed slug the file's fixture saved, the folder's name and workbook) says. KEPT_C:
    class (c) tests, which fail on this fixture and stay on the file's own (reported, not fixed). Every listed name must
    be a test of the class, so a misspelt name can't quietly leave a test on the old fixture (583 review L4)."""
    KEPT_C = ()
    COMPUTER = {}

    def setUp(self):
        super().setUp()
        own = {"ON_COMPUTER", "KEPT_C"} & set(vars(type(self)))  # checked where the lists are written
        missing = [n for n in self.ON_COMPUTER + self.KEPT_C if own and not callable(getattr(type(self), n, None))]
        assert not missing, f"not a test of {type(self).__name__}: {missing}"
        self.folder_agent = on_computer(self, **self.COMPUTER) if self.moved() else None

    def own_sess(self, keyed="web-app"):
        """XLI-613: the session a test reads the status list as: the folder agent (its workbook not yet known: the read
        works it out) when moved, else the file's keyed agent."""
        return dict(self.folder_agent, workbook_id=None) if self.folder_agent else {"slug": keyed, "workbook_id": WB}


def start_session(d, folder, sid=None, case=None):
    """XLI-668: the test's Claude Code process (d._claude_chain()'s first) starts session sid in folder, as a real
    SessionStart records it: the start folder every call of the session sends. Called again (a test whose folder
    changes), it is a new session start there: the earlier start's records are set aside first."""
    sid = sid or os.environ.get("CLAUDE_CODE_SESSION_ID") or "s1"  # the test's own session id, as its hooks send
    if getattr(d._claude_chain, "__module__", None) == d.__name__ or not d._claude_chain():
        return session_in(d, folder, sid, case)  # XLI-669: no test process faked (CI, or a real one above): one of its own
    proc = d._claude_chain()[0]
    for p in (d.session_start_path(sid), d._process_start_path(proc)):
        if os.path.exists(p):
            os.replace(p, p + ".before")
    d.pin_start(sid, proc, folder)


_FOLDER_PROCS = {}


def session_in(d, folder, sid=None, case=None):
    """XLI-669: a fresh Claude Code session started in folder, as a test that stands in for an agent of another folder
    needs: its own Claude Code process (one fake process per folder, never the real one above the test run), whose
    SessionStart pins folder (the session's earlier start record set aside first). Every later call of the test runs in
    that session until the next session_in. A test whose session already started in folder keeps it. case: puts the test's Claude Code process back after the test."""
    sid = sid or os.environ.get("CLAUDE_CODE_SESSION_ID") or "s1"
    real = os.path.realpath(folder)
    chain = d._claude_chain() if getattr(d._claude_chain, "__module__", None) != d.__name__ else []
    pin = d.pinned_session({"sid": sid, "proc": chain[0], "chain": chain}, adopt=False) if chain else None
    if pin is not None and os.path.realpath(pin["folder"]) == real:
        return  # the test's session already started there: it stays that session
    proc = _FOLDER_PROCS.setdefault(real, [60000 + len(_FOLDER_PROCS), "start-" + str(len(_FOLDER_PROCS))])
    if case is not None:
        case.addCleanup(setattr, d, "_claude_chain", d._claude_chain)
    d._claude_chain = lambda: [list(proc)]
    for p in (d.session_start_path(sid), d._process_start_path(proc)):
        if os.path.exists(p):
            os.replace(p, p + ".before")
    d.pin_start(sid, proc, real)


from test_status import TMP, WB, ds  # noqa: E402  (after the classes: test_status imports them once its Base is defined)


def on_computer(case, name="web-app", wb=WB, drop_keyed="web-app", mod=None):
    """computer_sign_in for a function-set test: the keyed agent's "already saved a status" mark goes to the folder
    agent, and an agent's own key reads as None (only the person's login has a token), so a call that wrongly reads a
    per-agent key on the folder-agent path is caught (583 review L1). mod: a file's own plugin copy (test_plugin's)."""
    d = mod or ds
    wrote = bool(drop_keyed) and os.path.exists(d._written_path(drop_keyed))
    if not hasattr(case, "folder"):
        case.folder = harness.tmpdir(case, prefix="computer-", dir=harness.ROOT)
    agent = computer_sign_in(case, name=name, wb=wb, drop_keyed=drop_keyed, mod=d)
    if wrote:
        d.write_private(d._written_path(agent["slug"]), "{}")
    if isinstance(getattr(case, "saved", None), dict) and "read_key" in case.saved:  # the file's tearDown puts it back
        keyed = d.read_key
        d.read_key = lambda s: keyed(s) if d.person_slug(s) else None
    return agent


def computer_sign_in(case, name="web-app", wb=WB, drop_keyed=None, save=True, mod=None):
    """Sign this test's computer in with the computer credential and return its folder agent ({slug, name, workbook_id,
    computer}). `drop_keyed`: a keyed agent's slug the old fixture saved here, moved aside (never deleted). save=False:
    everything but the saved login (the test signs in itself, by the emailed code, which saves it as the computer's)."""
    d = mod or ds  # XLI-584: the plugin copy to sign in (test_status's, unless a file has its own)
    from test_email_signin import ACCESS, FILES, GRANT, LOGIN_ANSWER, REFRESH  # here: test_install imports test_status
    PATCHED = FILES + ("LOGIN_PREVIOUS_FILE", "_keychain_set", "computer_workbook", "computer_cred")
    saved = getattr(case, "saved_files", None)  # EmailSignIn: its own tearDown puts these back
    own = {}
    real_cred = saved.get("computer_cred") if isinstance(saved, dict) else None
    for k in PATCHED:
        if isinstance(saved, dict):
            saved.setdefault(k, getattr(d, k))
        else:
            own[k] = getattr(d, k)
    if own:
        case.addCleanup(lambda: [setattr(d, k, v) for k, v in own.items()])
    if real_cred is not None:
        d.computer_cred = real_cred
    # the sign-in files sit in the config folder, as in real use, when the test has its own; else in a folder of its own
    own_conf = "CONF" in (getattr(case, "saved", None) or {})
    login_dir = d.CONF if own_conf else harness.tmpdir(case, prefix="computer-login-", dir=harness.ROOT)
    for k in FILES + ("LOGIN_PREVIOUS_FILE",):
        setattr(d, k, os.path.join(login_dir, os.path.basename(getattr(d, k))))
    d._keychain_set = lambda token: False  # the refresh token goes to the mode-600 file
    d.computer_workbook = lambda call: wb
    d._FOLDER_KEYS.clear()
    if drop_keyed:
        for p in (d.conf_path(drop_keyed), d.key_path(drop_keyed)):
            if os.path.exists(p):
                os.replace(p, os.path.join(TMP, f"keyed-{os.path.basename(p)}-{os.getpid()}-{id(case)}"))
    if os.path.basename(case.folder) != name:
        case.folder = os.path.join(harness.tmpdir(case, prefix="computer-", dir=harness.ROOT), name)
        os.makedirs(case.folder)
        os.environ["CLAUDE_PROJECT_DIR"] = case.folder
        d.record_consent([case.folder], [])
    start_session(d, case.folder, case=case)  # XLI-668: the test's Claude Code session starts in its folder
    if isinstance(getattr(case, "answers", None), dict):  # the sign-in is live at datastash (its login's agents list)
        case.answers.setdefault(d.AGENTS_LIST_PATH, (200, {"list_id": LIST_ID, "agents": []}))
    if save:
        d._save_login(REFRESH, ACCESS, 900, LOGIN_ANSWER, GRANT, computer=True)
    return dict(d.computer_agent(case.folder), workbook_id=wb)
