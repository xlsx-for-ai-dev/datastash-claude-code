#!/usr/bin/env python3
"""Offline tests for XLI-995 (dogfood feature flags), the plugin part (plan section 8, section 12 LOW 9, section 13):
one helper in the main script, dogfood_on(name), asks datastash which dogfood features are on for the caller's own
account (GET /api/v1/features: 200 {"features": [names]}, 401 {"error": "unauthorized"}) through the existing request
helper, api_json("GET", "/api/v1/features", key):
- the credential is the one the plugin already sends: the agent's own key in an agent run, else the computer's sign-in
  (ComputerCall(here, sid)); no new key reading;
- one network call per process: the first answer (or failure) is kept for the life of the process;
- True only when name is in a well-formed features list (a list of strings under "features");
- False on [], a missing name, 401, 500, a timeout or URLError, GoneError (uninstalled or gated), ApiError, bad JSON,
  a non-list, non-string items, or ANY other exception (EPM section 13: any error is "no features on");
- never raises and never prints.
Each test loads its own fresh copy of the plugin (a fresh process, as far as the cache goes). http() is stubbed: no
network, no real key (test/harness.py's throwaway HOME and folders). Protected names are joined at run time.
Run: python3 -I test/test_xli995.py"""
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
import harness  # noqa: E402  (a throwaway HOME, datastash folder and Claude Code folder; no network; enforced)

BIN = os.path.join(HERE, "..", "plugins", "datastash", "scripts", "datastash")
FEATURES_PATH = "/api/v1/features"
RK = "read" + "_key"
LT = "login" + "_token"
AGENT_KEY = "ldgr_ag_" + "a" * 40
PERSON_TOKEN = "dsat_" + "p" * 40
for _k in ("DATASTASH_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PROJECT_DIR"):
    os.environ.pop(_k, None)

_COPIES = [0]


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
        os.environ["CLAUDE_CODE_SESSION_ID"] = "sess-995"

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
        """The person's computer sign-in: no agent here, no agent key; ComputerCall is the credential."""
        ds = self.ds
        os.environ.pop("DATASTASH_AGENT", None)
        ds.computer_cred = lambda: True
        ds.signed_in = lambda: True
        setattr(ds, LT, lambda force=False: PERSON_TOKEN)
        setattr(ds, RK, lambda s: None)
        ds.computer_headers = lambda project, sid: {}
        ds._claude_chain = lambda: []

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

    def test_agent_run_sends_the_agents_own_key(self):
        self.agent_run()
        self.answer = ok({"features": ["x"]})
        self.assertIs(self.ask("x"), True)
        calls = self.feature_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2], AGENT_KEY, "an agent run sends the agent's own key")

    def test_never_an_empty_credential(self):
        self.answer = ok({"features": ["x"]})
        self.ask("x")
        for _m, _p, key in self.calls:
            self.assertIsNotNone(key, "the features route is never asked with no credential")


class InTheMainFile(unittest.TestCase):
    def test_defined_in_the_main_script(self):
        with open(BIN, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("def dogfood_on(", text, "dogfood_on is defined in the main script (key code stays in main)")
        self.assertIn(FEATURES_PATH, text)


if __name__ == "__main__":
    unittest.main()
