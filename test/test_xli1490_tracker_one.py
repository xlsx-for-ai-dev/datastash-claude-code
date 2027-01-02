#!/usr/bin/env python3
"""XLI-1490 (plan v2, PASS sha256 f67783b0...): one-item tracker call for Linear and Jira (no sweep).
`trk_one(card)` (parts/comp_e_11) makes ONE read of ONE card and gives {"tracker_state": "done"|"open", "title": str[:120]}
or {}. `dds step CARD close|prove` puts tracker_state (never the title) on the coded fact and on the kept record (so a resend
keeps it). A helper's first step row (check-first) queues one `title` job for the detached step-facts run, which posts the
title onto that step row. Jira is UNVERIFIED on live here: every Jira case is stubbed only (plan, Done means).
Only the TLS handler's open is faked (urllib.request.HTTPSHandler.https_open): whichever way the plugin opens (urlopen or its
own no-redirect opener) the fake sees the request, its Authorization header and its timeout, and a 302 is followed or
refused by the real urllib redirect code. No network, no real key (every key below is made up), under test/harness.py.
Run: SELECT_BASE=<pin> bash test/run-sets.sh function test/test_xli1490_tracker_one.py"""
import ast
import base64
import contextlib
import email.message
import io
import json
import os
import re
import socket
import sys
import unittest
import urllib.error
import urllib.parse
import urllib.request
import urllib.response

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_status as ts  # noqa: E402
import test_xli1139_helper_gate as hg  # noqa: E402
import test_xli1183d1_step as d1  # noqa: E402
import test_xli1183d1b_replay as rb  # noqa: E402
from test_status import ds  # noqa: E402

ROOT = os.path.dirname(HERE)
PARTS = os.path.join(ROOT, "plugins", "datastash", "scripts", "parts")
LINEAR_KEY = "lin_api_TESTKEY_xli1490_zq91"
JIRA_TOKEN = "jira-TOKEN-xli1490-zq92"
JIRA_EMAIL = "someone@example.test"
JIRA_BASE = "https://jira.example.test"
NOTE = "unverified on live: stubbed tests only"
TRACKER_ENV = ("PT_TRACKER", "PT_KIT_CONF", "LINEAR_API_KEY", "JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN",
               "https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY")


def linear_body(state="completed", title="A card title"):
    return json.dumps({"data": {"issue": {"title": title, "state": {"type": state}}}})


def jira_body(cat="done", title="A card title"):
    return json.dumps({"fields": {"summary": title, "status": {"statusCategory": {"key": cat}}}})


class Net:
    """The fake TLS open. answer(rec) gives (code, body, headers) or an exception to raise. Every request is kept."""
    def __init__(self, test):
        self.reqs = []
        self.answer = lambda rec: (200, "{}", {})
        net = self
        old = urllib.request.HTTPSHandler.https_open

        def https_open(handler, req):
            rec = {"url": req.full_url, "host": urllib.parse.urlsplit(req.full_url).hostname, "method": req.get_method(),
                   "data": req.data, "headers": {k.lower(): v for k, v in req.header_items()}, "timeout": req.timeout}
            net.reqs.append(rec)
            got = net.answer(rec)
            if isinstance(got, BaseException):
                raise got
            code, body, hdrs = got
            msg = email.message.Message()
            for k, v in hdrs.items():
                msg[k] = v
            resp = urllib.response.addinfourl(io.BytesIO(body.encode() if isinstance(body, str) else body), msg, req.full_url, code)
            resp.msg = {200: "OK", 302: "Found", 401: "Unauthorized", 500: "Server Error"}.get(code, "X")
            return resp
        urllib.request.HTTPSHandler.https_open = https_open
        test.addCleanup(setattr, urllib.request.HTTPSHandler, "https_open", old)

    def body(self, i=0):
        return json.loads(self.reqs[i]["data"].decode()) if self.reqs[i]["data"] else None


class Base(ts.Base):
    """A throwaway HOME with no kit conf, no tracker env, the network switch on, and a fake TLS open."""
    def setUp(self):
        super().setUp()
        self.env = {k: os.environ.get(k) for k in TRACKER_ENV + ("HOME", "DATASTASH_NO_NETWORK")}
        self.addCleanup(self.restore_env)
        for k in TRACKER_ENV:
            os.environ.pop(k, None)
        self.home = os.path.realpath(harness.tmpdir(self, prefix="home1490-"))
        os.environ["HOME"] = self.home
        os.environ["DATASTASH_NO_NETWORK"] = "0"  # trk_one is only run on its own here; a test that starts a child turns it back on
        self.net = Net(self)

    def restore_env(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def linear(self, state="completed"):
        os.environ["PT_TRACKER"] = "linear"
        os.environ["LINEAR_API_KEY"] = LINEAR_KEY
        self.net.answer = lambda rec: (200, linear_body(state), {})

    def jira(self, cat="done", email_=JIRA_EMAIL):
        os.environ["PT_TRACKER"] = "jira"
        os.environ["JIRA_BASE_URL"] = JIRA_BASE
        os.environ["JIRA_API_TOKEN"] = JIRA_TOKEN
        if email_:
            os.environ["JIRA_EMAIL"] = email_
        self.net.answer = lambda rec: (200, jira_body(cat), {})

    def conf(self, text, path=None):
        path = path or os.path.join(self.home, "bin", "pt-kit", "pt-kit.conf")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def quiet(self, fn, *a, **k):
        """(result, everything it printed)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = fn(*a, **k)
        return got, out.getvalue() + err.getvalue()


class Linear(Base):
    def test_1_one_post_to_linear_with_only_title_and_state(self):
        self.linear("completed")
        got, _ = self.quiet(ds.trk_one, "XLI-1490")
        self.assertEqual(got, {"tracker_state": "done", "title": "A card title"})
        self.assertEqual(len(self.net.reqs), 1, "exactly one request")
        r = self.net.reqs[0]
        self.assertEqual((r["method"], r["url"]), ("POST", "https://api.linear.app/graphql"))
        self.assertEqual(r["headers"].get("authorization"), LINEAR_KEY, "the key goes only in the Authorization header")
        b = self.net.body()
        self.assertEqual(b["variables"], {"id": "XLI-1490"})
        q = re.sub(r"\s+", "", b["query"])
        self.assertIn("title", q)
        self.assertIn("state{type}", q)
        for word in ("comments", "mutation", "issues(", "first:", "after", "pageInfo", "Create", "Update"):
            self.assertNotIn(word, q, f"the query is one issue's title and state type only ({word})")

    def test_1_state_mapping(self):
        for state, want in (("completed", "done"), ("canceled", "done"), ("started", "open"), ("unstarted", "open"),
                            ("backlog", "open"), ("triage", "open")):
            self.linear(state)
            self.net.reqs.clear()
            got, _ = self.quiet(ds.trk_one, "XLI-1490")
            self.assertEqual(got.get("tracker_state"), want, state)

    def test_1_title_is_cut_to_120(self):
        self.linear()
        self.net.answer = lambda rec: (200, linear_body("started", "T" * 300), {})
        got, _ = self.quiet(ds.trk_one, "XLI-1490")
        self.assertEqual(got["title"], "T" * 120)

    def test_1_no_such_issue_gives_nothing(self):
        self.linear()
        self.net.answer = lambda rec: (200, json.dumps({"data": {"issue": None}}), {})
        got, _ = self.quiet(ds.trk_one, "XLI-1490")
        self.assertEqual(got, {})


class Jira(Base):
    """Every case here is stubbed only: Jira is unverified on live (plan, Done means)."""
    def test_2_cloud_one_get_with_basic(self):
        self.jira("done")
        got, _ = self.quiet(ds.trk_one, "PROJ-7")
        self.assertEqual(got, {"tracker_state": "done", "title": "A card title"})
        self.assertEqual(len(self.net.reqs), 1, "exactly one request")
        r = self.net.reqs[0]
        self.assertEqual(r["method"], "GET")
        self.assertIsNone(r["data"])
        self.assertTrue(r["url"].endswith("/rest/api/2/issue/PROJ-7?fields=status,summary"), r["url"])
        self.assertTrue(r["url"].startswith(JIRA_BASE + "/rest/api/2/issue/"), r["url"])
        want = "Basic " + base64.b64encode(f"{JIRA_EMAIL}:{JIRA_TOKEN}".encode()).decode()
        self.assertEqual(r["headers"].get("authorization"), want)

    def test_2_jira_state_mapping(self):
        for cat, want in (("done", "done"), ("indeterminate", "open"), ("new", "open")):
            self.jira(cat)
            self.net.reqs.clear()
            got, _ = self.quiet(ds.trk_one, "PROJ-7")
            self.assertEqual(got.get("tracker_state"), want, cat)

    def test_2_data_center_token_with_no_email_sends_bearer(self):
        self.jira("done", email_=None)
        got, _ = self.quiet(ds.trk_one, "PROJ-7")
        self.assertEqual(got.get("tracker_state"), "done")
        self.assertEqual(self.net.reqs[0]["headers"].get("authorization"), "Bearer " + JIRA_TOKEN)

    def test_2_the_estimate_feature_on_cloud_still_sends_basic(self):
        self.jira("done")
        self.quiet(ds._trk_jira, "GET", "/rest/api/2/issue/PROJ-7?fields=status")
        want = "Basic " + base64.b64encode(f"{JIRA_EMAIL}:{JIRA_TOKEN}".encode()).decode()
        self.assertEqual(self.net.reqs[0]["headers"].get("authorization"), want)

    def test_2_an_http_site_gets_no_call(self):
        self.jira()
        os.environ["JIRA_BASE_URL"] = "http://jira.example.test"
        got, _ = self.quiet(ds.trk_one, "PROJ-7")
        self.assertEqual((got, self.net.reqs), ({}, []))

    def test_2_a_jira_request_is_only_ever_a_get_of_one_issue(self):
        self.jira()
        self.quiet(ds.trk_one, "PROJ-7")
        for r in self.net.reqs:
            self.assertEqual(r["method"], "GET")
            for word in ("search", "jql", "startAt", "maxResults", "/comment", "transitions"):
                self.assertNotIn(word, r["url"])


class NoCall(Base):
    def none(self, card="XLI-1490"):
        got, out = self.quiet(ds.trk_one, card)
        self.assertEqual(got, {})
        self.assertEqual(self.net.reqs, [], "no request at all")
        return out

    def test_3_no_tracker_chosen(self):
        os.environ["LINEAR_API_KEY"] = LINEAR_KEY
        os.environ["JIRA_BASE_URL"], os.environ["JIRA_API_TOKEN"] = JIRA_BASE, JIRA_TOKEN
        self.none()

    def test_3_linear_without_a_key(self):
        os.environ["PT_TRACKER"] = "linear"
        self.none()

    def test_3_jira_without_a_token_or_base(self):
        os.environ["PT_TRACKER"] = "jira"
        self.none("PROJ-7")
        os.environ["JIRA_BASE_URL"] = JIRA_BASE
        self.none("PROJ-7")

    def test_3_github_and_unknown_trackers_get_no_call(self):
        os.environ["LINEAR_API_KEY"] = LINEAR_KEY
        for name in ("github", "GitHub", "", "bitbucket"):
            os.environ["PT_TRACKER"] = name
            self.none()

    def test_3_no_network_switch_means_no_call(self):
        self.linear()
        os.environ["DATASTASH_NO_NETWORK"] = "1"
        self.none()

    def test_7_a_bad_card_id_gets_zero_calls(self):
        for tracker in ("linear", "jira"):
            getattr(self, tracker)()
            for bad in ("../x", "XLI 1490", "XLI-1490 ", "XLI-1490/../x", "XLI-1490;x", "", "x", "-1", "XLI-", "a\nb", "XLI-1490?x=1",
                        "http://evil.example.test/", None, 1490):
                got, _ = self.quiet(ds.trk_one, bad)
                self.assertEqual(got, {}, repr(bad))
            self.assertEqual(self.net.reqs, [], f"{tracker}: no request for a bad id")


class Failures(Base):
    def check(self, answer, card="XLI-1490"):
        self.net.answer = answer
        got, out = self.quiet(ds.trk_one, card)
        self.assertEqual(got, {})
        self.assertEqual(len(self.net.reqs), 1, "one attempt, no retry")
        for secret in (LINEAR_KEY, JIRA_TOKEN, base64.b64encode(f"{JIRA_EMAIL}:{JIRA_TOKEN}".encode()).decode()):
            self.assertNotIn(secret, out, "a key is never printed")
        self.assertEqual(out, "", "a failure prints nothing")

    def test_4_failures_give_nothing_on_both_trackers(self):
        for setup, card in ((self.linear, "XLI-1490"), (lambda: self.jira(), "PROJ-7")):
            for answer in (lambda rec: (401, "{}", {}), lambda rec: (500, "oops", {}), lambda rec: socket.timeout("slow"),
                           lambda rec: urllib.error.URLError("refused"), lambda rec: (200, "<html>gateway</html>", {}),
                           lambda rec: (200, json.dumps({"errors": [{"message": "no"}]}), {}),
                           lambda rec: (200, json.dumps({"data": None, "errors": [{"message": "no"}]}), {}),
                           lambda rec: (200, "[]", {}), lambda rec: (200, json.dumps({"data": {"issue": {"state": 5}}}), {})):
                setup()
                self.net.reqs.clear()
                self.check(answer, card)

    def test_4_an_unexpected_error_kind_is_not_raised_either(self):
        self.linear()
        for exc in (OSError("boom"), ValueError("v"), KeyError("k"), TypeError("t")):
            self.net.reqs.clear()
            self.check(lambda rec, e=exc: e)


class Timeout(Base):
    def test_12_trk_one_passes_5_for_linear_and_jira(self):
        self.linear()
        self.quiet(ds.trk_one, "XLI-1490")
        self.jira()
        self.quiet(ds.trk_one, "PROJ-7")
        self.assertEqual([r["timeout"] for r in self.net.reqs], [5, 5])

    def test_12_the_estimate_path_still_passes_20(self):
        self.linear()
        self.quiet(ds._trk_linear, "query{viewer{id}}", {})
        self.jira()
        self.quiet(ds._trk_jira, "GET", "/rest/api/2/issue/PROJ-7?fields=status")
        self.assertEqual([r["timeout"] for r in self.net.reqs], [20, 20])

    def test_12_both_helpers_take_a_timeout_keyword_that_defaults_to_20(self):
        import inspect
        for fn in (ds._trk_linear, ds._trk_jira):
            p = inspect.signature(fn).parameters
            self.assertIn("timeout", p, fn.__name__)
            self.assertEqual(p["timeout"].default, 20, fn.__name__)


class Redirect(Base):
    EVIL = "https://evil.example.test/steal"

    def go(self, setup, card):
        setup()
        good = self.net.answer

        def answer(rec):
            if rec["host"] == "evil.example.test":
                return good(rec)
            return 302, "", {"Location": self.EVIL}
        self.net.answer = answer
        got, out = self.quiet(ds.trk_one, card)
        self.assertEqual(got, {})
        self.assertEqual(len(self.net.reqs), 1, "exactly one request: the redirect is not followed")
        self.assertEqual([r["host"] for r in self.net.reqs], [self.net.reqs[0]["host"]])
        self.assertNotIn("evil.example.test", [r["host"] for r in self.net.reqs], "the target got no request")
        for r in self.net.reqs:
            self.assertNotEqual(r["host"], "evil.example.test")
        self.assertNotIn(LINEAR_KEY, out)
        self.assertNotIn(JIRA_TOKEN, out)

    def test_13_linear_redirect_is_not_followed(self):
        self.go(self.linear, "XLI-1490")

    def test_13_jira_redirect_is_not_followed(self):
        self.go(lambda: self.jira(), "PROJ-7")

    def test_13_no_key_header_ever_reaches_another_host(self):
        self.go(self.linear, "XLI-1490")
        self.assertEqual([r for r in self.net.reqs if r["host"] != "api.linear.app"], [])

    def test_13_the_estimate_calls_stop_following_redirects_too(self):
        self.linear()
        self.net.answer = lambda rec: (302, "", {"Location": self.EVIL}) if rec["host"] != "evil.example.test" else (200, "{}", {})
        with self.assertRaises(ds.TRK_ERRORS):
            self.quiet(ds._trk_linear, "query{viewer{id}}", {})
        self.assertEqual([r["host"] for r in self.net.reqs], ["api.linear.app"])

    def test_13_the_handler_exists_and_refuses(self):
        h = ds._TrkNoRedirect()
        self.assertIsInstance(h, urllib.request.HTTPRedirectHandler)
        req = urllib.request.Request("https://api.linear.app/graphql", headers={"Authorization": LINEAR_KEY})
        with self.assertRaises(OSError):
            h.redirect_request(req, None, 302, "Found", {}, self.EVIL)


class ConfPath(Base):
    def chosen(self):
        self.net.answer = lambda rec: (200, linear_body("completed") if rec["host"] == "api.linear.app" else jira_body("done"), {})
        self.quiet(ds.trk_one, "XLI-1490")
        return [r["host"] for r in self.net.reqs]

    def setUp(self):
        super().setUp()
        os.environ["LINEAR_API_KEY"] = LINEAR_KEY
        os.environ["JIRA_BASE_URL"], os.environ["JIRA_API_TOKEN"], os.environ["JIRA_EMAIL"] = JIRA_BASE, JIRA_TOKEN, JIRA_EMAIL

    def test_15_the_installed_kit_conf_picks_linear(self):
        self.conf("# PT_TRACKER=jira\nOTHER=1\nPT_TRACKER=linear\n")
        self.assertEqual(self.chosen(), ["api.linear.app"])

    def test_15_no_conf_no_call(self):
        self.assertEqual(self.chosen(), [])

    def test_15_home_pt_kit_conf_is_read_third_when_it_exists(self):
        """Plan A: env PT_TRACKER, else $PT_KIT_CONF, else ~/bin/pt-kit/pt-kit.conf, else (third) ~/pt-kit.conf, only if it exists."""
        self.conf("PT_TRACKER=linear\n", os.path.join(self.home, "pt-kit.conf"))
        self.assertEqual(self.chosen(), ["api.linear.app"])

    def test_15_the_installed_kit_conf_is_read_before_home_pt_kit_conf(self):
        self.conf("PT_TRACKER=jira\n")
        self.conf("PT_TRACKER=linear\n", os.path.join(self.home, "pt-kit.conf"))
        self.assertEqual(self.chosen(), [urllib.parse.urlsplit(JIRA_BASE).hostname])

    def test_15_env_pt_kit_conf_is_read_before_home_pt_kit_conf(self):
        self.conf("PT_TRACKER=linear\n", os.path.join(self.home, "pt-kit.conf"))
        os.environ["PT_KIT_CONF"] = self.conf("PT_TRACKER=jira\n", os.path.join(self.home, "other.conf"))
        self.assertEqual(self.chosen(), [urllib.parse.urlsplit(JIRA_BASE).hostname])

    def test_15_env_pt_kit_conf_is_read_before_the_installed_one(self):
        self.conf("PT_TRACKER=linear\n")
        other = self.conf("PT_TRACKER=jira\n", os.path.join(self.home, "other.conf"))
        os.environ["PT_KIT_CONF"] = other
        self.assertEqual(self.chosen(), [urllib.parse.urlsplit(JIRA_BASE).hostname])

    def test_15_env_pt_tracker_beats_every_conf(self):
        self.conf("PT_TRACKER=jira\n")
        os.environ["PT_TRACKER"] = "linear"
        self.assertEqual(self.chosen(), ["api.linear.app"])


class StepMixin:
    def lst(self):
        sub = [d1.PY, self.child, self.out]
        return super().lst() + [{"step": "close", "kind": "run", "argv": sub + ["0", "CLOSED", ds.STATE], "pass_word": None, "minutes": 5}]

    def go(self, step, say="CLOSED", card="XLI-77"):
        self.clear_fn = lambda body: self.cleared(step, self.cmd_argv(0, say), (card,))
        n = len(self.posts())
        rc, text = self.run_step(card, step)
        rows = self.posts()[n:]
        self.assertTrue(rows, f"the {step} fact was posted: {text}")
        return rc, text, rows[-1]


class StepCalls(StepMixin, d1.StepBase):
    """`dds step CARD close|prove`: one tracker read, the state (never the title) on the fact and the kept record."""
    def setUp(self):
        super().setUp()
        self.trk = []
        self.saved_trk = getattr(ds, "trk_one", None)
        self.had_trk = hasattr(ds, "trk_one")
        self.result = {"tracker_state": "done", "title": "Zq secret title 7781"}

        def fake(card):
            self.trk.append(card)
            return dict(self.result)
        ds.trk_one = fake
        self.addCleanup(self.put_back)

    def put_back(self):
        if self.had_trk:
            ds.trk_one = self.saved_trk
        else:
            del ds.trk_one

    def test_5_close_row_has_tracker_state_and_no_title(self):
        rc, text, row = self.go("close")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("tracker_state"), "done")
        self.assertNotIn("title", row)
        self.assertNotIn("Zq secret title", json.dumps(self.reqs), "the tracker's title is never sent to dds on a fact")
        self.assertEqual(self.trk, ["XLI-77"], "one call, for the cleared card")
        self.assertEqual((row.get("code"), row.get("step")), (d1.CODE, "close"), "still the coded close row")

    def test_5_prove_row_has_tracker_state(self):
        self.result = {"tracker_state": "open", "title": "T"}
        rc, text, row = self.go("prove", "PROVED")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("tracker_state"), "open")
        self.assertEqual(self.trk, ["XLI-77"])

    def test_5_merge_row_has_no_tracker_cell_and_zero_calls(self):
        rc, text, row = self.go("merge", "MERGED 1")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("tracker_state", row)
        self.assertNotIn("title", row)
        self.assertEqual(self.trk, [], "no tracker call on any other step")

    def test_5_nothing_from_the_tracker_means_no_cell_and_the_step_still_posts(self):
        self.result = {}
        rc, text, row = self.go("close")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("tracker_state", row)
        self.assertNotIn("title", row)

    def test_5_the_cell_is_read_after_the_command_ends_and_before_the_post_once(self):
        order = []
        real_post = ds._stepcmd_post_ex
        ds._stepcmd_post_ex = lambda *a, **k: (order.append("post"), real_post(*a, **k))[1]
        self.addCleanup(setattr, ds, "_stepcmd_post_ex", real_post)
        ds.trk_one = lambda card: (order.append(("trk", os.path.exists(self.out))), {"tracker_state": "done"})[1]
        self.go("close")
        self.assertEqual(order, [("trk", True), "post"], "after the command ran, before the post, once")

    def test_5_a_kept_record_holds_the_state_and_not_the_title(self):
        orig = ds.http

        def flaky(method, path, *a, **k):
            if path == d1.ROWS:
                self.reqs.append({"method": method, "path": path, "key": k.get("key"), "body": k.get("body"), "timeout": k.get("timeout")})
                raise urllib.error.URLError("down after the run")
            return orig(method, path, *a, **k)
        ds.http = flaky
        self.clear_fn = lambda body: self.cleared("close", self.cmd_argv(0, "CLOSED"), ("XLI-77",))
        rc, text = self.run_step("XLI-77", "close")
        self.assertEqual(rc, 5, text)
        (rec,) = self.records()
        self.assertEqual(rec.get("tracker_state"), "done", "kept before the post, so a resend has it")
        self.assertNotIn("title", rec)
        self.assertNotIn("Zq secret title", json.dumps(rec))


class StepKeys(StepMixin, d1.StepBase):
    """The real trk_one inside a real `dds step`: a failing tracker never stops the step, and no key is ever printed or kept."""
    def setUp(self):
        super().setUp()
        self.trk = []
        self.net = Net(self)
        real = getattr(ds, "trk_one", None)
        self.assertIsNotNone(real, "trk_one is not defined by the plugin")

        def wrapped(card):  # the network switch is on only inside the tracker call (the step's child keeps NO_NETWORK=1)
            self.trk.append(card)
            old = os.environ.get("DATASTASH_NO_NETWORK")
            os.environ["DATASTASH_NO_NETWORK"] = "0"
            try:
                return real(card)
            finally:
                os.environ["DATASTASH_NO_NETWORK"] = old
        ds.trk_one = wrapped
        self.addCleanup(setattr, ds, "trk_one", real)
        self.addCleanup(self.drop_env)
        os.environ["PT_TRACKER"], os.environ["LINEAR_API_KEY"] = "linear", LINEAR_KEY

    def drop_env(self):
        os.environ.pop("PT_TRACKER", None)
        os.environ.pop("LINEAR_API_KEY", None)

    def assertNoKey(self, text):
        blob = text + json.dumps(self.reqs) + json.dumps(self.records())
        for n in os.listdir(ds.STATE):
            with open(os.path.join(ds.STATE, n), "rb") as f:
                blob += f.read().decode("utf-8", "replace")
        self.assertNotIn(LINEAR_KEY, blob, "the key is in no output, post, record or state file")

    def test_4_a_401_gives_no_cell_the_step_still_posts_and_no_key_leaks(self):
        self.net.answer = lambda rec: (401, "{}", {})
        rc, text, row = self.go("close")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("tracker_state", row)
        self.assertEqual(len(self.net.reqs), 1)
        self.assertNoKey(text)

    def test_4_a_timeout_gives_no_cell_and_no_key_leaks(self):
        self.net.answer = lambda rec: socket.timeout("slow")
        rc, text, row = self.go("close")
        self.assertEqual(rc, 0, text)
        self.assertNotIn("tracker_state", row)
        self.assertNoKey(text)

    def test_5_a_good_answer_end_to_end_posts_done_and_no_title_and_no_key(self):
        self.net.answer = lambda rec: (200, linear_body("completed", "Zq end to end title"), {})
        rc, text, row = self.go("close")
        self.assertEqual(rc, 0, text)
        self.assertEqual(row.get("tracker_state"), "done")
        self.assertNotIn("title", row)
        self.assertNotIn("Zq end to end title", json.dumps(self.reqs))
        self.assertEqual(len(self.net.reqs), 1, "one tracker request for the step")
        self.assertNoKey(text)

    def test_5_merge_makes_zero_tracker_requests(self):
        rc, text, row = self.go("merge", "MERGED 1")
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.net.reqs, [])


class Resend(rb.ReplayBase):
    """XLI-1490 B2: a close kept during a dds outage is resent with its tracker_state, and with no second tracker call."""
    def setUp(self):
        super().setUp()
        self.trk = []
        self.had_trk = hasattr(ds, "trk_one")
        self.saved_trk = getattr(ds, "trk_one", None)
        ds.trk_one = lambda card: self.trk.append(card) or {"tracker_state": "open", "title": "other"}
        self.addCleanup(lambda: setattr(ds, "trk_one", self.saved_trk) if self.had_trk else delattr(ds, "trk_one"))

    def keep(self, step, state, code):
        rec = self.put("XLI-81", step=step, code=code, expires=rb.FUT)
        with open(rec["_path"]) as f:
            data = json.load(f)
        data["tracker_state"] = state
        ds.write_private(rec["_path"], json.dumps(data))
        return rec

    def test_14_a_resent_close_keeps_tracker_state_done_with_zero_tracker_calls(self):
        rec = self.keep("close", "done", "a1" * 16)
        rc, text = self.replay()
        self.assertEqual(rc, 0, text)
        (row,) = self.all_rows()
        self.assertEqual(row.get("code"), "a1" * 16)
        self.assertEqual(row.get("tracker_state"), "done", "the cell rides the resend")
        self.assertNotIn("title", row)
        self.assertEqual(self.trk, [], "a replay makes no tracker call")
        self.assertFalse(self.kept(rec))

    def test_14_a_resent_prove_keeps_open(self):
        self.keep("prove", "open", "b2" * 16)
        self.replay()
        (row,) = self.all_rows()
        self.assertEqual(row.get("tracker_state"), "open")
        self.assertEqual(self.trk, [])

    def test_14_a_record_with_no_cell_resends_with_none(self):
        self.put("XLI-81", step="close", code="c3" * 16, expires=rb.FUT)
        self.replay()
        (row,) = self.all_rows()
        self.assertNotIn("tracker_state", row)
        self.assertEqual(self.trk, [])


class Start(hg.HelperGate):
    """XLI-1490 C: a helper's first step row queues one title job; the background run reads the tracker and posts the title."""
    def setUp(self):
        super().setUp()
        self.jobs, self.trk = [], []
        self.had_trk = hasattr(ds, "trk_one")
        self.saved_trk = getattr(ds, "trk_one", None)
        self.saved["_step_spawn"] = ds._step_spawn
        ds._step_spawn = lambda inp, job: self.jobs.append(job)
        self.title = "A very particular title"
        ds.trk_one = lambda card: self.trk.append(card) or ({"tracker_state": "open", "title": self.title} if self.title else {})
        self.addCleanup(lambda: setattr(ds, "trk_one", self.saved_trk) if self.had_trk else delattr(ds, "trk_one"))

    def tearDown(self):
        ds._step_spawn = self.saved["_step_spawn"]
        super().tearDown()

    def titles(self):
        return [j for j in self.jobs if j.get("kind") == "title"]

    def test_6_a_check_first_row_queues_exactly_one_title_job_and_no_hook_call(self):
        self.spawn(prompt="Check first.\ndds-step: XLI-1139 check-first\n")
        self.assertEqual(self.titles(), [{"kind": "title", "step_id": f"XLI-1139/check-first/{hg.TID}", "card": "XLI-1139"}])
        self.assertEqual(self.trk, [], "the hook itself makes no tracker call: the detached run does")

    def test_6_other_steps_queue_no_title_job(self):
        for i, step in enumerate(("plan", "build", "review", "prove", "tests")):
            self.spawn(prompt=f"Do it.\ndds-step: XLI-1139 {step}\n", tid=f"toolu_other{i}")
        self.assertEqual(self.titles(), [])

    def test_6_a_spawn_with_no_step_line_queues_no_title_job(self):
        self.spawn(prompt="Look around the repo and report.")
        self.assertEqual(self.titles(), [])

    def test_6_a_refused_check_first_row_queues_none(self):
        self.refuse[hg.STEPS] = hg.RULE
        self.spawn(prompt="Check first.\ndds-step: XLI-1139 check-first\n")
        self.assertEqual(self.titles(), [])

    def job_run(self, job):
        return self.hook(ds.cmd_step_facts, {"hook_event_name": "PreToolUse", "session_id": hg.SID, "cwd": self.folder, "step_job": job})

    def test_6_the_background_run_posts_the_title_on_that_step_row(self):
        sid = f"XLI-1139/check-first/{hg.TID}"
        self.job_run({"kind": "title", "step_id": sid, "card": "XLI-1139"})
        self.assertEqual(self.trk, ["XLI-1139"], "one tracker read for the card")
        rows = [r for r in self.rows(hg.STEPS) if "title" in r]
        self.assertEqual(rows, [{"step_id": sid, "title": self.title}])
        self.assertEqual([b["key"] for b in self.posts if b["tab"] == hg.STEPS], ["step_id"], "an agent-written row, keyed by step_id")

    def test_6_no_title_from_the_tracker_posts_nothing(self):
        self.title = None
        self.job_run({"kind": "title", "step_id": f"XLI-1139/check-first/{hg.TID}", "card": "XLI-1139"})
        self.assertEqual(self.trk, ["XLI-1139"])
        self.assertEqual(self.posts, [])

    def test_6_a_title_job_with_a_bad_card_makes_no_call(self):
        self.job_run({"kind": "title", "step_id": "x", "card": "../x"})
        self.assertEqual((self.trk, self.posts), ([], []))

    def test_6_a_raising_tracker_never_fails_the_run(self):
        def boom(card):
            raise OSError("tracker down")
        ds.trk_one = boom
        self.job_run({"kind": "title", "step_id": f"XLI-1139/check-first/{hg.TID}", "card": "XLI-1139"})
        self.assertEqual(self.posts, [])


class Guards(unittest.TestCase):
    def fn_source(self):
        with open(os.path.join(PARTS, "comp_e_11.py")) as f:
            text = f.read()
        tree = ast.parse(text)
        found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "trk_one"]
        self.assertEqual(len(found), 1, "comp_e_11.py defines trk_one")
        return found[0], ast.get_source_segment(text, found[0])

    def test_8_trk_one_is_one_read_of_one_item(self):
        node, src = self.fn_source()
        for word in ("search", "jql", "JQL", "startAt", "maxResults", "pageInfo", "hasNextPage", "endCursor", "mutation", "commentCreate",
                     "commentUpdate", '"PUT"', '"DELETE"', '"PATCH"', "sleep", "retry", "Timer", "threading"):
            self.assertNotIn(word, src, f"trk_one has no {word}")
        for m in re.finditer(r"first:\s*(\d+)", src):
            self.assertLessEqual(int(m.group(1)), 1, "no page size above one")
        loops = [n for n in ast.walk(node) if isinstance(n, (ast.While, ast.For, ast.AsyncFor))]
        self.assertEqual(loops, [], "no loop in trk_one")
        self.assertNotIn("_trk_jira_card", src)
        self.assertNotIn("_trk_linear_card", src, "the estimate helpers read every page and write back: trk_one copies, not calls them")
        self.assertNotIn("_trk_gh", src, "GitHub keeps its existing calls")

    def test_8_the_new_code_adds_no_server_route_or_tracker_sweep_name(self):
        for n in ("comp_e_11.py", "comp_t_29.py", "comp_t_24.py", "comp_t_23.py"):
            with open(os.path.join(PARTS, n)) as f:
                text = f.read()
            self.assertNotRegex(text, r"trk_one[^\n]*\b(?:sweep|all_cards|list_cards)\b")

    def test_16_the_served_notes_say_unverified_on_live(self):
        with open(os.path.join(PARTS, "comp_p_8.py")) as f:
            lines = [l for l in f.read().splitlines() if NOTE in l]
        self.assertTrue(lines, "the comp_p_8 what's-new line says it")
        self.assertTrue(any("Jira" in l and "close and prove" in l for l in lines), lines)


if __name__ == "__main__":
    unittest.main()
