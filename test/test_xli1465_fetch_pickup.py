#!/usr/bin/env python3
"""Offline tests for XLI-1465: `datastash fetch NAME [-|CODE]` and `datastash move NAME` (kind key) trade a one-time pickup
code at POST /api/v1/agent/pickup. The server picks the answer's form by the Accept header (x-live src/agents/rest.ts:675-685,
XLI-417): Accept with application/json -> JSON {agent_id, name, key}; otherwise text/plain "<key>\\n". _fetch_key reads the
bare key, so it must ask for text/plain; the setup (_login_install), heal (_heal_ask) and rekey (_rekey) pickups read JSON
and keep asking for it. The fake pickup below copies that Accept switch, so a call that sends http()'s default
(application/json) gets JSON back, as on prod.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli1465_fetch_pickup.py"""
import ast
import io
import json
import os
import stat
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_install import KEY  # noqa: E402
import test_xli1303_move as t1303  # noqa: E402  (the module, so its test classes are not collected here)

ds, own_tests = t1303.ds, t1303.own_tests
AID, PICKUP, SAID = t1303.AID, t1303.PICKUP, t1303.SAID
SCRIPT = os.path.join(os.path.dirname(HERE), "plugins", "datastash", "scripts", "datastash")


@own_tests
class Pickup(t1303.Move):
    """XLI-1465: the 1303 harness's fixed pickup stub is replaced by one that answers by Accept, as the server does."""

    def setUp(self):
        super().setUp()
        self.pickup_accepts = []
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            if path == ds.PICKUP_PATH and form is not None:
                self.pickup_accepts.append(accept)
                self.pickup_forms.append(dict(form))
                if "application/json" in (accept or ""):
                    return 200, "application/json", json.dumps({"agent_id": AID, "name": "Scout", "key": KEY})
                return 200, "text/plain; charset=utf-8", KEY + "\n"
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http

    def fetch(self, args, stdin=None):
        saved = sys.stdin
        sys.stdin = io.StringIO(stdin or "")
        try:
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                try:
                    rc = ds.cmd_fetch(args)
                except SystemExit as e:
                    rc = ("died", e.code)
        finally:
            sys.stdin = saved
        return rc, out.getvalue(), err.getvalue()

    def assert_key_saved(self):
        key_file = ds.key_path("scout")
        self.assertTrue(os.path.exists(key_file), "the agent key is saved")
        self.assertEqual(open(key_file).read().strip(), KEY)
        self.assertEqual(stat.S_IMODE(os.stat(key_file).st_mode), 0o600)
        self.assertEqual(len(self.pickup_accepts), 1, "one pickup")
        self.assertNotIn("application/json", self.pickup_accepts[0] or "", "XLI-1465: the fetch asks for the text key")

    def no_key_shaped(self, *texts):
        for t in texts:
            self.assertNotIn(KEY, t)
            self.assertNotIn(PICKUP, t)
            self.assertNotIn("ldgr_", t)

    def test_fetch_with_the_code_saves_the_key(self):
        rc, out, err = self.fetch(["Scout", PICKUP])
        self.assertEqual(rc, 0, err)
        self.assert_key_saved()
        self.assertIn("saved the agent key", out)
        self.no_key_shaped(out, err)

    def test_fetch_with_the_code_on_stdin_saves_the_key(self):
        rc, out, err = self.fetch(["Scout", "-"], stdin=PICKUP + "\n")
        self.assertEqual(rc, 0, err)
        self.assert_key_saved()
        self.assertEqual(self.pickup_forms[0]["code"], PICKUP)
        self.no_key_shaped(out, err)

    def test_move_kind_key_saves_the_key_and_says_done(self):
        self.answers[ds.AGENT_MOVE_PATH] = (200, {**SAID, "kind": "key", "pickup_code": PICKUP})
        self.type_move()
        self.assert_key_saved()
        c = ds.read_json(ds.conf_path("scout"), {})
        self.assertEqual((c.get("name"), c.get("agent_id")), ("Scout", AID))
        line = self.stop()["systemMessage"]
        self.assertIn("moved", line)
        self.assertNotIn("could not be fetched", line, "not MOVE_KEY_LATE_LINE")
        self.no_key_shaped(line)

    def test_a_non_key_answer_saves_nothing_and_prints_nothing_key_shaped(self):
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            if path == ds.PICKUP_PATH and form is not None:
                return 200, "application/json", json.dumps({"agent_id": AID, "name": "Scout", "key": KEY})
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http
        rc, out, err = self.fetch(["Scout", PICKUP])
        self.assertEqual(rc[0], "died")
        self.assertFalse(os.path.exists(ds.key_path("scout")), "nothing saved")
        self.assertIn("not an agent key", err)
        self.no_key_shaped(out, err)


class JsonPickupsStay(unittest.TestCase):
    """The three pickups that read JSON (setup XLI-493, key heal, rekey XLI-516) still ask for it; only _fetch_key changes."""

    def pickup_accepts(self):
        tree = ast.parse(open(SCRIPT).read())
        got = {}
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "http"
                        and any(isinstance(a, ast.Name) and a.id == "PICKUP_PATH" for a in node.args)):
                    acc = [k.value for k in node.keywords if k.arg == "accept"]
                    got.setdefault(fn.name, []).append(acc[0].value if acc and isinstance(acc[0], ast.Constant) else None)
        return got

    def test_setup_heal_and_rekey_still_ask_for_json(self):
        got = self.pickup_accepts()
        for name in ("_login_install", "_heal_ask", "_rekey"):
            with self.subTest(name=name):
                self.assertEqual(got.get(name), ["application/json"])

    def test_fetch_key_asks_for_the_text_key(self):
        self.assertEqual(self.pickup_accepts().get("_fetch_key"), ["text/plain"])


if __name__ == "__main__":
    unittest.main()
