#!/usr/bin/env python3
"""Offline tests for XLI-995 (dogfood feature flags), the plugin part (plan section 8, section 12 LOW 9, section 13):
one helper in the main script, dogfood_on(name), asks datastash which dogfood features are on for the caller's own
account (GET /api/v1/features: 200 {"features": [names]}, 401 {"error": "unauthorized"}) through the existing request
helper, api_json("GET", "/api/v1/features", key):
- the credential is the computer's sign-in only (ComputerCall(here, sid)); an agent's own key is never sent or read
  (XPM ruling: the old-key ratchet is frozen), so a run with no computer sign-in is "no features on" (False);
- one network call per process: the first answer (or failure) is kept for the life of the process;
- True only when name is in a well-formed features list (a list of strings under "features");
- False on [], a missing name, 401, 500, a timeout or URLError, GoneError (uninstalled or gated), ApiError, bad JSON,
  a non-list, non-string items, or ANY other exception (EPM section 13: any error is "no features on");
- never raises and never prints.
Each test loads its own fresh copy of the plugin (a fresh process, as far as the cache goes). http() is stubbed: no
network, no real key (test/harness.py's throwaway HOME and folders). Protected names are joined at run time.
Run: python3 -I test/test_xli995.py"""
import ast
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source  # noqa: E402  (the one way a test reads the script's text or AST)
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network; enforced)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
FEATURES_PATH = "/api/v1/features"
RK = "read" + "_key"
LT = "login" + "_token"
AGENT_KEY = "ldgr_ag_" + "a" * 40
PERSON_TOKEN = "dsat_" + "p" * 40
SESSION_ID = "sess-995"
CLAUDE_PROC = (61995, "start-995")  # the test's fake Claude Code process ([pid, start]), never the real one above
for _k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)

_COPIES = [0]
_ASIDE = [0]  # a fresh name for each set-aside start record (setUp may run again inside one test)


def fresh_plugin():
    """A new copy of the plugin script, as a new process would load it (its cache empty)."""
    _COPIES[0] += 1
    name = f"datastash_xli995_{_COPIES[0]}"
    loader = importlib.machinery.SourceFileLoader(name, BIN)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def ok(body):
    return 200, "application/json", body if isinstance(body, str) else json.dumps(body)


class Base(unittest.TestCase):
    """A fresh plugin copy whose http() answers from self.answer (a (status, ctype, text) tuple or an exception)."""

    def setUp(self):
        self.ds = fresh_plugin()
        self.calls = []
        self.answer = ok({"features": []})
        self.env = {k: os.environ.get(k) for k in ("DATASTASH_AGENT", "CLAUDE_PROJECT_DIR", "CLAUDE_CODE_SESSION_ID")}
        self.addCleanup(self._restore_env)
        self.folder = os.path.realpath(harness.tmpdir(self, prefix="proj-", dir=harness.CONF))
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        os.environ["CLAUDE_CODE_SESSION_ID"] = SESSION_ID

        def fake_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.calls.append((method, path, key))
            if isinstance(self.answer, BaseException):
                raise self.answer
            return self.answer
        self.ds.http = fake_http
        self.computer_run()

    def _restore_env(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def computer_run(self):
        """The person's computer sign-in: no agent here, no agent key; ComputerCall is the credential. XLI-1027: the
        real shape dogfood_on runs in (hooks and session commands): a Claude Code process above the call, whose session
        (SESSION_ID) started in self.folder, as test/computer_fixture.py session_in() pins it."""
        ds = self.ds
        os.environ.pop("DATASTASH_AGENT", None)
        ds.computer_cred = lambda: True
        ds.signed_in = lambda: True
        setattr(ds, LT, lambda force=False: PERSON_TOKEN)
        setattr(ds, RK, lambda s: None)
        ds.computer_headers = lambda project, sid: {}
        ds._claude_chain = lambda: [list(CLAUDE_PROC)]
        self.pin_session(self.folder)

    def pin_session(self, folder):
        """The session's SessionStart pin for folder (earlier start records set aside first); put back after the test."""
        ds = self.ds
        ds.ensure_dirs()
        for p in (ds.session_start_path(SESSION_ID), ds._process_start_path(CLAUDE_PROC)):
            _ASIDE[0] += 1
            aside = f"{p}.before-995-{_ASIDE[0]}"
            had = os.path.exists(p)
            if had:
                os.replace(p, aside)
            self.addCleanup(self._put_back, p, aside, had)
        ds.pin_start(SESSION_ID, list(CLAUDE_PROC), folder)

    @staticmethod
    def _put_back(path, aside, had):
        if had:
            os.replace(aside, path)
        elif os.path.exists(path):
            os.unlink(path)

    def no_claude_code(self):
        """A run with no Claude Code above it, in a folder nothing names (no agent record, no session ran there)."""
        self.ds._claude_chain = lambda: []
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.folder)

    def agent_run(self):
        """An agent run: DATASTASH_AGENT names an agent of this computer whose own key is here (no computer sign-in)."""
        ds = self.ds
        ds.computer_cred = lambda: False
        ds.signed_in = lambda: False
        setattr(ds, LT, lambda force=False: None)
        ds.ensure_dirs()
        ds.write_private(ds.conf_path("web-app"), json.dumps(
            {"name": "web-app", "workbook_id": "11111111-2222-3333-4444-555555555555", "projects": [self.folder]}))
        setattr(ds, RK, lambda s: AGENT_KEY if s == "web-app" else None)
        os.environ["DATASTASH_AGENT"] = "web-app"

    def helper(self):
        self.assertTrue(hasattr(self.ds, "dogfood_on"), "the plugin has no dogfood_on(name) helper (XLI-995)")
        self.assertTrue(callable(self.ds.dogfood_on), "dogfood_on is not a function")
        return self.ds.dogfood_on

    def ask(self, name):
        """dogfood_on(name), asserting it neither raises nor prints."""
        fn = self.helper()
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                got = fn(name)
        except BaseException as e:  # noqa: BLE001
            self.fail(f"dogfood_on({name!r}) raised {type(e).__name__}: it must never raise")
        self.assertEqual(out.getvalue(), "", "dogfood_on printed to stdout")
        self.assertEqual(err.getvalue(), "", "dogfood_on printed to stderr")
        return got

    def feature_calls(self):
        return [c for c in self.calls if c[1] == FEATURES_PATH]


class ListedIsOn(Base):
    def test_listed_name_is_true(self):
        self.answer = ok({"features": ["chat-files", "new-inbox"]})
        self.assertIs(self.ask("new-inbox"), True)
        self.assertIs(self.ask("chat-files"), True)

    def test_the_request_is_a_get_of_the_features_route(self):
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), True)
        self.assertEqual([(m, p) for m, p, _k in self.calls], [("GET", FEATURES_PATH)])

    def test_name_not_listed_is_false(self):
        self.answer = ok({"features": ["chat-files"]})
        self.assertIs(self.ask("new-inbox"), False)

    def test_empty_list_is_false(self):
        self.answer = ok({"features": []})
        self.assertIs(self.ask("new-inbox"), False)

    def test_not_a_name_is_false(self):
        self.helper()  # red by assertion as a whole test, not only in its subtests
        self.answer = ok({"features": ["x"]})
        for bad in (None, 5, "", ["x"]):
            with self.subTest(name=bad):
                self.assertIs(self.ask(bad), False)


class AnyErrorIsOff(Base):
    def check_off(self, answer):
        self.answer = answer
        self.assertIs(self.ask("x"), False)

    def test_401(self):
        self.check_off(self.ds.ApiError(401, {"error": "unauthorized"}))

    def test_500(self):
        self.check_off(self.ds.ApiError(500, {"error": "internal"}))

    def test_other_api_error(self):
        self.check_off(self.ds.ApiError(429, {"error": "rate_limited"}))

    def test_timeout(self):
        self.check_off(socket.timeout("timed out"))

    def test_timeout_error(self):
        self.check_off(TimeoutError("timed out"))

    def test_url_error(self):
        self.check_off(urllib.error.URLError("no route"))

    def test_gone_error_uninstalled(self):
        self.check_off(self.ds.GoneError("datastash was uninstalled from this computer"))

    def test_any_other_exception(self):
        self.helper()  # red by assertion as a whole test, not only in its subtests
        for exc in (RuntimeError("boom"), KeyError("k"), ValueError("v"), TypeError("t"), OSError("o")):
            with self.subTest(exc=type(exc).__name__):
                self.setUp()
                self.check_off(exc)

    def test_bad_json(self):
        self.check_off((200, "text/html", "<html>not json</html>"))

    def test_empty_body(self):
        self.check_off((200, "application/json", ""))

    def test_not_a_list(self):
        self.helper()  # red by assertion as a whole test, not only in its subtests
        for body in ({"features": "x"}, {"features": {"x": True}}, {"features": None}, {"features": 1}, ["x"], "x",
                     None, {}, {"feature": ["x"]}):
            with self.subTest(body=body):
                self.setUp()
                self.check_off(ok(body))

    def test_non_string_items(self):
        self.helper()  # red by assertion as a whole test, not only in its subtests
        for items in ([1, "x"], [["x"]], [{"name": "x"}], [None, "x"], [True]):
            with self.subTest(items=items):
                self.setUp()
                self.check_off(ok({"features": items}))

    def test_gated_copy_is_off_without_an_exception(self):
        """An uninstalled (gated) copy: the real gate in http() raises GoneError; dogfood_on gives False."""
        ds = self.ds
        ds.gated = lambda: True

        def gate_http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            self.calls.append((method, path, key))
            if isinstance(key, ds.ComputerCall) and ds.gated():
                raise ds.GoneError("datastash was uninstalled from this computer")
            return ok({"features": ["x"]})
        ds.http = gate_http
        self.assertIs(self.ask("x"), False)

    def test_credential_failure_is_off(self):
        """A failure while working out the credential (no start folder, a broken sign-in) is no feature on."""
        def boom(*a, **k):
            raise RuntimeError("no sign-in")
        self.ds.computer_headers = boom
        setattr(self.ds, LT, boom)
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), False)


class OneCallPerProcess(Base):
    def test_one_network_call_for_many_questions(self):
        self.answer = ok({"features": ["a"]})
        self.assertIs(self.ask("a"), True)
        self.assertIs(self.ask("b"), False)
        self.assertIs(self.ask("a"), True)
        self.assertEqual(len(self.calls), 1, f"expected one network call, got {len(self.calls)}")

    def test_the_answer_is_kept_even_if_the_server_changes(self):
        self.answer = ok({"features": ["a"]})
        self.assertIs(self.ask("a"), True)
        self.answer = ok({"features": []})
        self.assertIs(self.ask("a"), True)
        self.assertEqual(len(self.calls), 1)

    def test_a_failure_is_kept_too(self):
        self.answer = self.ds.ApiError(500, {"error": "internal"})
        self.assertIs(self.ask("a"), False)
        self.answer = ok({"features": ["a"]})
        self.assertIs(self.ask("a"), False)
        self.assertEqual(len(self.calls), 1, "a failed answer is kept for the process: no retry")

    def test_a_new_process_asks_again(self):
        self.answer = ok({"features": ["a"]})
        self.assertIs(self.ask("a"), True)
        self.setUp()  # a fresh copy of the plugin: a new process
        self.answer = ok({"features": []})
        self.assertIs(self.ask("a"), False)
        self.assertEqual(len(self.calls), 1)


class TheCredential(Base):
    def test_computer_run_sends_the_computer_sign_in(self):
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), True)
        calls = self.feature_calls()
        self.assertEqual(len(calls), 1)
        self.assertIsInstance(calls[0][2], self.ds.ComputerCall, "on the computer's sign-in the key is a ComputerCall")

    def test_agent_key_run_never_sends_the_agents_key(self):
        """XPM ruling (the old-key ratchet is frozen): dogfood_on asks on the computer's sign-in only. A run that has an
        agent's own key never sends it and never reads it: with no computer sign-in it is "no features on" (False,
        failing closed); with one it may ask on that sign-in (a ComputerCall) and nothing else."""
        self.helper()  # red by assertion as a whole test, not only in its subtests
        for signed_in in (False, True):
            with self.subTest(computer_sign_in=signed_in):
                self.setUp()
                self.agent_run()
                if signed_in:
                    self.ds.computer_cred = lambda: True
                    self.ds.signed_in = lambda: True
                    setattr(self.ds, LT, lambda force=False: PERSON_TOKEN)
                    self.ds.computer_headers = lambda project, sid: {}
                key_reads = []

                def counted_read_key(s, _reads=key_reads):
                    _reads.append(s)
                    return AGENT_KEY if s == "web-app" else None
                setattr(self.ds, RK, counted_read_key)
                self.answer = ok({"features": ["x"]})
                got = self.ask("x")
                self.assertIn(got, (True, False))
                for _m, _p, key in self.calls:
                    self.assertNotEqual(key, AGENT_KEY, "no request carries the agent's own key")
                    self.assertNotIn(AGENT_KEY, repr(key), "no request carries the agent's own key")
                    headers = getattr(key, "headers", None) or {}
                    self.assertNotIn(AGENT_KEY, json.dumps(headers, default=str), "no header carries the agent's key")
                for _m, _p, key in self.feature_calls():
                    self.assertIsInstance(key, self.ds.ComputerCall, "the features route is asked on the sign-in only")
                self.assertEqual(key_reads, [], "dogfood_on reads no agent key (no new key-reading call)")
                if not signed_in:
                    self.assertIs(got, False, "an agent run with no computer sign-in fails closed: no features on")
                    self.assertEqual(self.feature_calls(), [], "with no computer sign-in nothing is asked")
                elif got:
                    self.assertEqual(len(self.feature_calls()), 1, "True only from a ComputerCall answer")

    def test_no_claude_code_in_a_folder_nothing_names_is_off(self):
        """XLI-1027 (963 C2, fail closed): the computer's sign-in but no Claude Code session above the call, in a folder
        nothing names (no agent record, no session ran there): no features on, nothing asked, never raises or prints."""
        self.no_claude_code()
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), False)
        self.assertEqual(self.calls, [], "with no folder identity nothing is asked")

    def test_key_pinned_session_is_off_and_never_reads_the_key(self):
        """XLI-1027: the computer's sign-in, but this session is pinned to key mode (an agent's own key is here for its
        folder): no features on, no request carries the agent's key, and the agent's key is never read."""
        ds = self.ds
        conf = ds.conf_path("web-app")
        _ASIDE[0] += 1
        aside = f"{conf}.before-995-{_ASIDE[0]}"
        had = os.path.exists(conf)
        if had:
            os.replace(conf, aside)
        self.addCleanup(self._put_back, conf, aside, had)
        ds.write_private(conf, json.dumps(
            {"name": "web-app", "workbook_id": "11111111-2222-3333-4444-555555555555", "projects": [self.folder]}))
        ds._pin_mode(SESSION_ID, "key", "web-app")
        self.assertEqual(ds.read_json(ds.session_start_path(SESSION_ID), {}).get("mode"), "key", "the session is keyed")
        key_reads = []

        def counted_read_key(s):
            key_reads.append(s)
            return AGENT_KEY if s == "web-app" else None
        setattr(ds, RK, counted_read_key)
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), False, "a key-mode session has no features on (an agent key is never sent)")
        for _m, _p, key in self.calls:
            self.assertNotEqual(key, AGENT_KEY, "no request carries the agent's own key")
            self.assertNotIn(AGENT_KEY, repr(key), "no request carries the agent's own key")
            headers = getattr(key, "headers", None) or {}
            self.assertNotIn(AGENT_KEY, json.dumps(headers, default=str), "no header carries the agent's key")
        self.assertEqual(len(key_reads), 0, f"dogfood_on reads no agent key (read {len(key_reads)} times)")

    def test_never_an_empty_credential(self):
        self.answer = ok({"features": ["x"]})
        self.ask("x")
        for _m, _p, key in self.calls:
            self.assertIsNotNone(key, "the features route is never asked with no credential")


class InTheMainFile(unittest.TestCase):
    def test_defined_in_the_main_script(self):
        _main, main_tree = plugin_source.plugin_trees()[0]  # the main script, never a part file
        top = [n.name for n in main_tree.body if isinstance(n, ast.FunctionDef)]
        self.assertTrue("dogfood_on" in top, "dogfood_on is defined in the main script (key code stays in main)")
        self.assertIn(FEATURES_PATH, plugin_source.plugin_source())


if __name__ == "__main__":
    unittest.main()
