#!/usr/bin/env python3
"""Offline tests for XLI-936 d1 (the file map's gate and push): functions only, called by nobody yet (d2 puts them in the
worker, inside the cache's lock, on the dict it loaded). A repo cache's unsent counts go to the one "File map" tab of the
account's agent workbook as {"inc": n} rows, on the folder agent's credential, only when a gate of clauses all hold.
Paths only. The interface these tests pin (plan v3 D4, D5.0-D5.3, D5.5-D5.6, N4; amendment A 5.2-5.3; errata E1-E4):
- ds.filemap_box_id() -> "box-" + 12 hex, from STATE/filemap-box-id (random hex from os.urandom, made once, mode 600).
- ds.filemap_sync_gate(d) -> (call, workbook_id) or None, on a loaded cache dict d. All must hold: ds.computer_cred(); d["send_as"]
  absolute, main_root(send_as) is None, not is_off(send_as), not is_private(send_as); d["repo"] set and not "local/";
  consent_for(the cache's most recent root); the workbook = computer_workbook(FolderCall(folder_key(send_as)), timeout <= 20)
  (memo per send_as in STATE/filemap-sync.json, asked again after a day; None -> None); GET /api/v1/agent/rows?workbook_id=..&
  tab=File%20map&limit=1 answers (ApiError 404 or 403 -> None); no stop mark for this plugin version. call = FolderCall(
  folder_key(send_as)): the computer sign-in plus DDS-Folder, never an agent key, never the session chain.
- ds.filemap_push(cache_path, d, call, workbook_id) -> None: keys with unsent > 0, tracked (`_git(root, "ls-files", "-z")` once,
  at the cache's most recent existing root; "" -> send nothing) and _fm_ok(join(root, key), root) true; POST /api/v1/agent/rows
  {"workbook_id", "tab": "File map", "key": "key", "rows": [...]}, 500 rows a call, timeout <= 20; a row is {"key": "<repo>|
  <path>|<box id>", "repo", "path", "kind": "touch", "agent": <box id>, "sha", "count": {"inc": unsent}, "last_seen": {"max":
  iso}}; after each call, for each row written: unsent -= sent, remote_count += sent; then _fmf_save(cache_path, d). A failed
  call or a refused row changes nothing. A refusal code (free_over_limit, row_limit, dev_payment_needed) writes the stop mark
  {"stopped": code, "version": plugin version} into STATE/filemap-sync.json and stops. "sha" is the first item of
  d.get("sha", {}).get(key) when that is a list whose first item is a str, else "" (E2).
- ds.FILEMAP_SYNC_ROWS = 0 (env DATASTASH_FILEMAP_SYNC_ROWS): 0 sends every key, N > 0 only the top N by score log2(1 + count) -
  age_days (count = remote_count + unsent).
- README.md: a "## File map sync" section before "## Lookups kept ready" naming the "box id" and "never".
The fake server answers a whole-call refusal as an ApiError whose body holds the code (error and code), a row it refuses as a
row_results entry with outcome "refused" (rest.ts: a refused row never stops the others).
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli932_push.py"""
import calendar
import json
import math
import os
import re
import stat
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, WB  # noqa: E402  (the same harness, plugin copy and fixtures)

REPO_ROOT = os.path.dirname(HERE)
README = os.path.join(REPO_ROOT, "README.md")
MANIFEST = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "parts", "MANIFEST")
SCRIPT = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "datastash")
NEW_NAMES = ("filemap_box_id", "filemap_sync_gate", "filemap_push")
REFUSALS = ("free_over_limit", "row_limit", "dev_payment_needed")
TAB = "File map"
DAY = 86400
TRACKED = ("src/app.py", "src/util.py", "docs/readme.txt", "lib/mod_a.py", "lib/mod_b.py", ".env.local", "secrets/api_key.txt",
           "lib/gone.py")
UNTRACKED = ("src/untracked.py", "scratch/notes.txt")
ISO = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                           "-C", cwd] + list(args), capture_output=True, text=True, check=True).stdout.strip()


def entry(remote=0, unsent=1, seen=None):
    return [remote, unsent, time.time() if seen is None else seen, None]


class Server:
    """One fake datastash: records every call, answers per test, applies the rows it is sent (inc adds, a plain number replaces,
    max keeps the later time). A broken request is recorded in .errors (the plugin may swallow an exception), and the test's
    tearDown fails on any."""

    def __init__(self):
        self.calls = []
        self.errors = []
        self.rows = {}
        self.workbook = WB  # None: the account has no agent workbook
        self.get_status = None  # 404 or 403: the GET of the tab is refused
        self.refuse = set()  # row keys the server refuses (the others are written)
        self.fail_post = None  # callable(n of this POST) -> an exception to raise, or None
        self.during = None  # callable(body) run while the POST is in flight (before the answer)
        self.delay = 0
        self.posts = 0
        self.mutex = threading.Lock()

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        with self.mutex:
            self.calls.append({"method": method, "path": path, "key": key, "body": body, "timeout": timeout})
        route = path.split("?", 1)[0]
        if route == ds.MCP_PATH:
            return self._mcp(body)
        if route == ds.ROWS_PATH and method == "GET":
            return self._get(path)
        if route == ds.ROWS_PATH and method == "POST":
            return self._post(body)
        self.errors.append(f"unexpected call {method} {path}")
        raise ds.ApiError(404, {"error": "not_found"})

    def _mcp(self, body):
        name = ((body or {}).get("params") or {}).get("name")
        if name != "ledger_workbook_list":
            self.errors.append(f"unexpected connector tool {name}")
        items = [{"workbook_id": self.workbook, "agent_workbook": True}] if self.workbook else []
        text = json.dumps({"items": items})
        return 200, "application/json", json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}})

    def _get(self, path):
        q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else {}
        if q.get("workbook_id") != WB or q.get("tab") != TAB or q.get("limit") != "1":
            self.errors.append(f"unexpected read {path}")
        if self.get_status:
            raise ds.ApiError(self.get_status, {"error": "not_found"})
        return 200, "application/json", json.dumps({"rows": [], "cursor": None, "more": False})

    def _post(self, body):
        with self.mutex:
            self.posts += 1
            n = self.posts
        rows = body.get("rows") if isinstance(body, dict) else None
        if not isinstance(body, dict) or set(body) != {"workbook_id", "tab", "key", "rows"} or not isinstance(rows, list):
            self.errors.append(f"bad body shape {sorted(body) if isinstance(body, dict) else body!r}")
            raise ds.ApiError(400, {"error": "bad_request"})
        if body["workbook_id"] != WB or body["tab"] != TAB or body["key"] != "key" or not 1 <= len(rows) <= 500:
            self.errors.append(f"bad body {body['workbook_id']!r} {body['tab']!r} {body['key']!r} {len(rows)} rows")
        for r in rows:
            self._check_row(r)
        if self.fail_post:
            exc = self.fail_post(n)
            if exc is not None:
                raise exc
        if self.during:
            self.during(body)
        if self.delay:
            time.sleep(self.delay)
        results = []
        with self.mutex:
            for i, r in enumerate(rows):
                k = r.get("key")
                if k in self.refuse:
                    results.append({"index": i, "outcome": "refused", "key": k, "reason": "bad_value"})
                    continue
                new = k not in self.rows
                cells = self.rows.setdefault(k, {"count": 0, "last_seen": None})
                c = r.get("count")
                if isinstance(c, dict):
                    cells["count"] += c.get("inc", 0)
                else:
                    cells["count"] = c  # a plain number replaces the cell (the break the inc tests catch)
                ls = r.get("last_seen")
                ls = ls.get("max") if isinstance(ls, dict) else ls
                if isinstance(ls, str) and (cells["last_seen"] is None or ls > cells["last_seen"]):
                    cells["last_seen"] = ls
                for f in ("repo", "path", "kind", "agent", "sha"):
                    cells[f] = r.get(f)
                results.append({"index": i, "outcome": "inserted" if new else "updated", "key": k, "row_id": len(self.rows)})
        return 200, "application/json", json.dumps({"workbook_id": WB, "row_ids": [x["row_id"] for x in results if "row_id" in x],
                                                    "row_results": results})

    def _check_row(self, r):
        want = {"key", "repo", "path", "kind", "agent", "sha", "count", "last_seen"}
        if not isinstance(r, dict) or set(r) != want:
            self.errors.append(f"bad row fields {sorted(r) if isinstance(r, dict) else r!r}")
            return
        c, ls = r["count"], r["last_seen"]
        if r["kind"] != "touch" or r["key"] != f"{r['repo']}|{r['path']}|{r['agent']}" or not isinstance(r["sha"], str):
            self.errors.append(f"bad row {r['key']!r}")
        if not (isinstance(c, dict) and set(c) == {"inc"} and isinstance(c["inc"], int) and c["inc"] >= 1):
            self.errors.append(f"count is not a plain inc: {c!r}")
        if not (isinstance(ls, dict) and set(ls) == {"max"} and isinstance(ls["max"], str) and ISO.match(ls["max"])):
            self.errors.append(f"last_seen is not a max time: {ls!r}")

    # --- what a test reads back ---
    def posted(self):
        return [c for c in self.calls if c["method"] == "POST" and c["path"] == ds.ROWS_PATH]

    def sent(self):
        return [r for c in self.posted() for r in c["body"]["rows"]]


class PushBase(Base):
    def setUp(self):
        for name in NEW_NAMES:  # red at base by assertion, never by AttributeError (first, so no state is set up to leak)
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        super().setUp()
        self.world = os.path.realpath(harness.tmpdir(self, prefix="push-"))
        self.root = os.path.join(self.world, "proj")
        self.other = os.path.join(self.world, "other")
        os.makedirs(self.other)
        self.make_repo()
        self.send_as = os.path.join(self.root, "src")
        ds._FOLDER_KEYS.clear()
        self.srv = Server()
        ds.http = self.srv.http  # Base.tearDown puts the real one back
        patcher = mock.patch.object(ds, "computer_cred", lambda: True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cache_path = os.path.join(ds.STATE, "filemap-repo-test.json")
        self.calls[:] = []

    def tearDown(self):
        super().tearDown()
        self.assertEqual(self.srv.errors[:3], [], f"the plugin sent the server something it must not ({len(self.srv.errors)} times)")

    # --- a world to push ---
    def make_repo(self):
        os.makedirs(self.root)
        git(self.root, "init", "-q", "-b", "main")
        for rel in TRACKED + UNTRACKED:
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("x = 1\n")
        git(self.root, "add", "-f", *TRACKED)
        git(self.root, "commit", "-q", "-m", "one")
        os.replace(os.path.join(self.root, "lib/gone.py"), os.path.join(self.world, "gone.py"))  # tracked, but not on disk now

    def cache(self, paths, **kw):
        d = {"v": 1, "repo": "acme/proj", "roots": {self.root: time.time()}, "paths": paths, "synced_at": None, "pruned_at": None,
             "last_fold": None, "send_as": self.send_as}
        d.update(kw)
        return d

    def call(self):
        return ds.FolderCall(self.root)

    def push(self, d):
        self.assertIsNone(ds.filemap_push(self.cache_path, d, self.call(), WB))

    def round(self, d):
        """What the worker will do: the gate, then the push when the gate answers."""
        out = ds.filemap_sync_gate(d)
        if out:
            self.assertIsNone(ds.filemap_push(self.cache_path, d, *out))
        return out

    def on_disk(self):
        with open(self.cache_path) as f:
            return json.load(f)

    def tracked_only(self, keys):
        """The cache's keys all tracked and present, whatever the repo holds (for tests of 500-row calls)."""
        real = ds._git
        text = "\0".join(keys) + "\0"
        patchers = [mock.patch.object(ds, "_git", lambda here, *a: text if a[:1] == ("ls-files",) else real(here, *a)),
                    mock.patch.object(ds, "_fm_ok", lambda *a: True)]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def stop_file(self):
        return os.path.join(ds.STATE, "filemap-sync.json")

    def spy_git(self):
        real = ds._git
        seen = []

        def spy(here, *a):
            seen.append((here,) + a)
            return real(here, *a)
        patcher = mock.patch.object(ds, "_git", spy)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen


class Gate(PushBase):
    """T4' and the gate's other clauses: each clause off -> None and nothing sent."""

    def one(self, **kw):
        return self.cache({"src/app.py": entry()}, **kw)

    def assertClosed(self, d, calls=None):
        self.assertIsNone(ds.filemap_sync_gate(d))
        self.assertEqual(self.srv.posted(), [], "a closed gate sent rows")
        if calls is not None:
            self.assertEqual(len(self.srv.calls), calls)
        self.assertIsNone(self.round(d))
        self.assertEqual(self.srv.posted(), [], "a closed gate sent rows")

    def test_all_clauses_hold_gives_the_folder_call_and_the_workbook(self):
        d = self.cache({"src/app.py": entry()}, roots={self.other: time.time() - 100, self.root: time.time()})
        with mock.patch.object(ds, "consent_for", wraps=ds.consent_for) as consent:
            out = ds.filemap_sync_gate(d)
        self.assertIsNotNone(out, "all the clauses hold: the gate opens")
        call, wb = out
        self.assertIsInstance(call, ds.FolderCall)
        self.assertEqual(wb, WB)
        self.assertEqual([c.args[0] for c in consent.call_args_list], [self.root], "consent is asked for the most recent root")
        kinds = [(c["method"], c["path"].split("?")[0]) for c in self.srv.calls]
        self.assertEqual(kinds, [("POST", ds.MCP_PATH), ("GET", ds.ROWS_PATH)])
        self.assertEqual(self.srv.posted(), [], "the gate itself sends no rows")

    def test_t4_no_computer_sign_in(self):
        with mock.patch.object(ds, "computer_cred", lambda: False):
            self.assertClosed(self.one(), calls=0)

    def test_t4_send_as_in_the_main_folder(self):
        with mock.patch.object(ds, "main_root", lambda p: "/the/main" if p == self.send_as else None):
            self.assertClosed(self.one(), calls=0)

    def test_t4_send_as_off(self):
        with mock.patch.object(ds, "is_off", lambda f: f == self.send_as):
            self.assertClosed(self.one(), calls=0)

    def test_t4_send_as_private(self):
        with mock.patch.object(ds, "is_private", lambda f: f == self.send_as):
            self.assertClosed(self.one(), calls=0)

    def test_t4_send_as_relative_or_missing(self):
        for value in ("proj/src", "src", "", None):
            with self.subTest(send_as=value):
                self.assertClosed(self.one(send_as=value), calls=0)

    def test_t4_a_repo_that_is_local_or_unnamed(self):
        for value in ("local/proj", "local/", None, ""):
            with self.subTest(repo=value):
                self.assertClosed(self.one(repo=value), calls=0)

    def test_t4_no_consent_for_the_repos_most_recent_root(self):
        seen = []

        def no(folder):
            seen.append(folder)
            return False
        with mock.patch.object(ds, "consent_for", no):
            self.assertClosed(self.one())
        self.assertIn(self.root, seen, "the gate asked consent_for the cache's root")

    def test_t4_the_account_has_no_agent_workbook(self):
        self.srv.workbook = None
        self.assertClosed(self.one())

    def test_t4_the_tab_is_missing_404(self):
        self.srv.get_status = 404
        self.assertClosed(self.one())

    def test_t4_the_tab_is_not_shared_403(self):
        self.srv.get_status = 403
        self.assertClosed(self.one())

    def test_t4_a_stop_mark_for_this_plugin_version(self):
        self.assertIsInstance(ds.PLUGIN_VERSION, str)
        ds.write_private(self.stop_file(), json.dumps({"stopped": "row_limit", "version": ds.PLUGIN_VERSION}))
        self.assertClosed(self.one())

    def test_a_stop_mark_of_another_plugin_version_does_not_stop(self):
        ds.write_private(self.stop_file(), json.dumps({"stopped": "row_limit", "version": "0.0.1"}))
        self.assertIsNotNone(ds.filemap_sync_gate(self.one()))

    def test_the_workbook_is_asked_once_a_day_per_send_as(self):
        d = self.one()
        self.assertIsNotNone(ds.filemap_sync_gate(d))
        self.assertIsNotNone(ds.filemap_sync_gate(d))
        asked = lambda: len([c for c in self.srv.calls if c["path"] == ds.MCP_PATH])  # noqa: E731
        self.assertEqual(asked(), 1, "the workbook is remembered within the day")
        with mock.patch("time.time", return_value=time.time() + 2 * DAY):
            self.assertIsNotNone(ds.filemap_sync_gate(d))
        self.assertEqual(asked(), 2, "the workbook is asked again after a day")


class Credential(PushBase):
    """T9 and T15: the folder agent's credential only; every call within 20 seconds."""

    def full_round(self):
        self.tracked_only([f"src/f{i}.py" for i in range(600)])
        d = self.cache({f"src/f{i}.py": entry(unsent=2) for i in range(600)})
        out = self.round(d)
        self.assertIsNotNone(out)
        return d

    def test_t9_every_call_goes_as_the_folder_key_of_send_as(self):
        self.assertNotEqual(ds.folder_key(self.send_as), self.send_as, "the fixture's send_as is inside the repo")
        with mock.patch.object(ds, "read_key", side_effect=AssertionError("read_key")) as rk, \
                mock.patch.object(ds, "computer_headers", side_effect=AssertionError("computer_headers")) as ch, \
                mock.patch.object(ds, "key_path", side_effect=AssertionError("key_path")) as kp:
            self.full_round()
        for m in (rk, ch, kp):
            m.assert_not_called()
        head = {ds.FOLDER_HEADER: ds.folder_header_value(self.root)}
        self.assertGreaterEqual(len(self.srv.calls), 4)
        for c in self.srv.calls:
            self.assertIsInstance(c["key"], ds.FolderCall, f"{c['method']} {c['path']}: not a FolderCall")
            self.assertEqual({k: v for k, v in c["key"].headers.items() if k not in ("DDS-Host", "DDS-OS-User")},
                             head)  # XLI-1057: the folder call's host facts aside (test_xli963_6b_facts.py)

    def test_t15_every_network_call_has_a_timeout_of_20_seconds_or_less(self):
        self.full_round()
        self.assertGreaterEqual(len(self.srv.posted()), 2)
        for c in self.srv.calls:
            self.assertLessEqual(c["timeout"], 20, f"{c['method']} {c['path']} timeout {c['timeout']}")


class Safe(PushBase):
    """T1, T2: no tab means nothing sent and never a tab made; only tracked, never denied paths."""

    def test_t1_a_missing_tab_sends_nothing_and_never_makes_one(self):
        self.srv.get_status = 404
        d = self.cache({"src/app.py": entry(0, 3)})
        self.assertIsNone(self.round(d))
        self.assertEqual(d["paths"]["src/app.py"][:2], [0, 3])
        tools = [((c["body"] or {}).get("params") or {}).get("name") for c in self.srv.calls if c["path"] == ds.MCP_PATH]
        self.assertEqual(tools, ["ledger_workbook_list"], "no tab is made, shared or renamed")
        self.assertEqual(self.srv.posted(), [])

    def test_t1_a_tab_that_goes_missing_during_the_push_changes_nothing(self):
        self.srv.fail_post = lambda n: ds.ApiError(404, {"error": "not_found"})
        d = self.cache({"src/app.py": entry(2, 3)})
        self.push(d)
        self.assertEqual(d["paths"]["src/app.py"][:2], [2, 3])
        self.assertEqual(len(self.srv.posted()), 1, "no retry, no other route")
        self.assertEqual([c for c in self.srv.calls if c["path"] == ds.MCP_PATH], [])

    def test_t2_only_tracked_files_are_sent_never_a_denied_path(self):
        d = self.cache({"src/app.py": entry(5, 3), "src/util.py": entry(0, 2),
                        "src/untracked.py": entry(0, 4), "scratch/notes.txt": entry(0, 4),
                        ".env.local": entry(0, 9), "secrets/api_key.txt": entry(0, 9), "lib/gone.py": entry(0, 9),
                        "docs/readme.txt": entry(4, 0)})
        before = {k: list(v) for k, v in d["paths"].items()}
        self.push(d)
        self.assertEqual(sorted(r["path"] for r in self.srv.sent()), ["src/app.py", "src/util.py"])
        for k in ("src/untracked.py", "scratch/notes.txt", ".env.local", "secrets/api_key.txt", "lib/gone.py", "docs/readme.txt"):
            self.assertEqual(d["paths"][k], before[k], f"{k} was touched")
        self.assertNotIn(".env", json.dumps(self.srv.sent()))
        self.assertNotIn("secret", json.dumps(self.srv.sent()))

    def test_t2_the_tracked_list_is_asked_once_at_the_most_recent_existing_root(self):
        seen = self.spy_git()
        ghost = os.path.join(self.world, "gone-clone")  # the newest root, but it is not on disk any more
        d = self.cache({"src/app.py": entry(0, 1), "src/util.py": entry(0, 1)},
                       roots={self.other: time.time() - 500, self.root: time.time() - 100, ghost: time.time()})
        self.push(d)
        asks = [s for s in seen if s[1:2] == ("ls-files",)]
        self.assertEqual(asks, [(self.root, "ls-files", "-z")], "one ls-files, at the newest root that exists")
        self.assertEqual(len(self.srv.sent()), 2)

    def test_t2_a_deny_function_that_raises_sends_nothing(self):
        d = self.cache({"src/app.py": entry(0, 1)})
        with mock.patch.object(ds, "_secret_tool_deny", side_effect=RuntimeError("boom")):
            self.push(d)
        self.assertEqual(self.srv.posted(), [])
        self.assertEqual(d["paths"]["src/app.py"][:2], [0, 1])

    def test_t2_a_denied_path_is_never_sent_even_when_tracked_and_present(self):
        d = self.cache({"src/app.py": entry(0, 1)})
        real = ds.filemap_denied
        with mock.patch.object(ds, "filemap_denied", lambda p, c: True if p.endswith("src/app.py") else real(p, c)):
            self.push(d)
        self.assertEqual(self.srv.posted(), [])

    def test_t2_a_failed_tracked_list_sends_nothing(self):
        real = ds._git
        with mock.patch.object(ds, "_git", lambda here, *a: "" if a[:1] == ("ls-files",) else real(here, *a)):
            d = self.cache({"src/app.py": entry(0, 1)})
            self.push(d)
        self.assertEqual(self.srv.posted(), [])
        self.assertEqual(d["paths"]["src/app.py"][:2], [0, 1])

    def test_nothing_unsent_means_no_call(self):
        self.push(self.cache({"src/app.py": entry(7, 0), "src/util.py": entry(3, 0)}))
        self.assertEqual(self.srv.calls, [])

    def test_t7_nothing_is_ever_written_to_a_project_map_tab(self):
        d = self.cache({"src/app.py": entry(0, 2), "src/util.py": entry(0, 1)})
        self.assertIsNotNone(self.round(d))
        tabs = set()
        for c in self.srv.calls:
            if c["path"] == ds.MCP_PATH:
                tabs.add(((c["body"] or {}).get("params") or {}).get("arguments", {}).get("tab"))
            elif c["method"] == "GET":
                tabs.add(dict(urllib.parse.parse_qsl(c["path"].split("?", 1)[1]))["tab"])
            else:
                tabs.add(c["body"]["tab"])
        tabs.discard(None)
        self.assertEqual(tabs, {TAB})
        self.assertFalse([t for t in tabs if t.startswith("Project map")])
        self.assertEqual([c["path"] for c in self.srv.calls if c["method"] == "POST" and c["path"] != ds.MCP_PATH], [ds.ROWS_PATH])


class Subtract(PushBase):
    """T3: subtract only on a written row, only what that row sent."""

    def test_t3_a_written_row_moves_its_count_from_unsent_to_remote_and_is_saved(self):
        d = self.cache({"src/app.py": entry(5, 3), "src/util.py": entry(0, 2)})
        self.push(d)
        self.assertEqual([d["paths"]["src/app.py"][:2], d["paths"]["src/util.py"][:2]], [[8, 0], [2, 0]])
        self.assertEqual(self.on_disk(), json.loads(json.dumps(d)), "the cache on disk is the cache after the push")
        self.assertEqual(sorted(r["count"]["inc"] for r in self.srv.sent()), [2, 3])

    def test_t3_a_refused_row_keeps_its_unsent_the_others_are_written(self):
        d = self.cache({"src/app.py": entry(5, 3), "src/util.py": entry(1, 2), "docs/readme.txt": entry(0, 4)})
        box = ds.filemap_box_id()
        self.srv.refuse = {f"acme/proj|src/util.py|{box}"}
        self.push(d)
        self.assertEqual(d["paths"]["src/util.py"][:2], [1, 2], "a refused row keeps its unsent")
        self.assertEqual(d["paths"]["src/app.py"][:2], [8, 0])
        self.assertEqual(d["paths"]["docs/readme.txt"][:2], [4, 0])
        self.assertEqual(self.on_disk()["paths"]["src/util.py"][:2], [1, 2])

    def test_t3_a_failed_call_changes_nothing(self):
        for exc in (ds.ApiError(500, {"error": "boom"}), ds.ApiError(503, {"error": "busy"}), OSError("down")):
            with self.subTest(exc=repr(exc)):
                self.srv.fail_post = lambda n, exc=exc: exc
                d = self.cache({"src/app.py": entry(5, 3)})
                self.push(d)
                self.assertEqual(d["paths"]["src/app.py"][:2], [5, 3])

    def test_t3_unsent_is_not_cleared_before_the_answer(self):
        d = self.cache({"src/app.py": entry(5, 3), "src/util.py": entry(0, 2)})
        seen = []
        self.srv.during = lambda body: seen.append(({k: list(v[:2]) for k, v in d["paths"].items()}))
        self.push(d)
        self.assertEqual(seen, [{"src/app.py": [5, 3], "src/util.py": [0, 2]}], "while the call is out, nothing is subtracted")

    def test_t3_a_touch_that_lands_during_the_call_is_kept(self):
        d = self.cache({"src/app.py": entry(5, 3)})

        def late(body):
            d["paths"]["src/app.py"][1] += 2  # a fold into the same cache while the call is out
        self.srv.during = late
        self.push(d)
        self.assertEqual(d["paths"]["src/app.py"][:2], [8, 2], "only the 3 that were sent leave unsent")
        self.assertEqual(self.srv.sent()[0]["count"], {"inc": 3})

    def test_t3_five_hundred_rows_a_call_and_each_call_is_kept_when_a_later_one_fails(self):
        keys = [f"src/f{i}.py" for i in range(600)]
        self.tracked_only(keys)
        self.srv.fail_post = lambda n: ds.ApiError(500, {"error": "boom"}) if n == 2 else None
        d = self.cache({k: entry(0, 1) for k in keys})
        self.push(d)
        self.assertEqual([len(c["body"]["rows"]) for c in self.srv.posted()][0], 500)
        done = [k for k, e in d["paths"].items() if e[:2] == [1, 0]]
        rest = [k for k, e in d["paths"].items() if e[:2] == [0, 1]]
        self.assertEqual((len(done), len(rest)), (500, 100), "the first call's rows are subtracted, the failed call's are not")
        self.assertEqual(self.on_disk()["paths"], json.loads(json.dumps(d["paths"])), "saved after each call")

    def test_t3_all_rows_of_a_big_cache_go_out_in_batches_of_at_most_500(self):
        keys = [f"src/f{i}.py" for i in range(1203)]
        self.tracked_only(keys)
        d = self.cache({k: entry(0, 1) for k in keys})
        self.push(d)
        self.assertEqual([len(c["body"]["rows"]) for c in self.srv.posted()], [500, 500, 203])
        self.assertEqual(len({r["path"] for r in self.srv.sent()}), 1203)
        self.assertTrue(all(e[:2] == [1, 0] for e in d["paths"].values()))


class Race(PushBase):
    """T5: two pushers against one server, folds between, under the worker's lock: the server's count is the recorded touches."""

    def test_t5_two_pushers_and_folds_between_the_server_count_is_exactly_the_touches(self):
        keys = ["src/app.py", "src/util.py", "docs/readme.txt"]
        box = ds.filemap_box_id()
        other_box_row = f"acme/proj|src/app.py|box-otherbox0001"
        self.srv.rows[other_box_row] = {"count": 10, "last_seen": None}  # another box's count, pulled into remote_count
        self.srv.delay = 0.002
        d0 = self.cache({k: entry(10 if k == "src/app.py" else 0, 0) for k in keys})
        ds._fmf_save(self.cache_path, d0)
        touched = {k: 0 for k in keys}
        errors = []

        def round_once(fold):
            with ds._FileMapLock(self.cache_path) as got:
                if not got:
                    return False
                d = ds._fmf_load(self.cache_path)
                d["send_as"] = self.send_as
                for k in fold:
                    d["paths"][k][1] += 1
                    d["paths"][k][2] = time.time()
                    touched[k] += 1
                ds.filemap_push(self.cache_path, d, self.call(), WB)
                return True

        def pusher(start):
            try:
                for i in range(12):
                    fold = [keys[(start + i + j) % 3] for j in range(1 + i % 3)]
                    for _ in range(2000):
                        if round_once(fold):
                            break
                        time.sleep(0.001)
                    else:
                        errors.append("the lock never came free")
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))
        threads = [threading.Thread(target=pusher, args=(s,)) for s in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        self.assertEqual(errors, [])
        self.assertTrue(round_once([]), "a last round sends what is left")
        final = ds._fmf_load(self.cache_path)
        for k in keys:
            mine = self.srv.rows[f"acme/proj|{k}|{box}"]["count"]
            self.assertEqual(mine, touched[k], f"{k}: the server holds {mine}, this box recorded {touched[k]}")
            self.assertEqual(final["paths"][k][1], 0, f"{k}: still unsent")
            self.assertEqual(final["paths"][k][0], touched[k] + (10 if k == "src/app.py" else 0))
        self.assertEqual(self.srv.rows[other_box_row]["count"], 10, "another box's row is never touched")
        self.assertGreater(len(self.srv.posted()), 6, "the pushers really pushed")

    def test_t5_every_row_is_an_inc_never_a_total(self):
        d = self.cache({"src/app.py": entry(10, 3)})  # 10 of the 13 came from other boxes
        self.push(d)
        self.assertEqual(self.srv.sent()[0]["count"], {"inc": 3})
        box = ds.filemap_box_id()
        self.assertEqual(self.srv.rows[f"acme/proj|src/app.py|{box}"]["count"], 3)


class Stop(PushBase):
    """T6: a limit or pay refusal writes the stop mark; the next round sends nothing."""

    def test_t6_each_refusal_code_writes_the_stop_mark_and_stops(self):
        for code in REFUSALS:
            with self.subTest(code=code):
                if os.path.exists(self.stop_file()):
                    os.replace(self.stop_file(), os.path.join(self.world, f"was-{code}.json"))
                self.srv.calls.clear()
                self.srv.posts = 0
                self.srv.fail_post = lambda n, code=code: ds.ApiError(402, {"error": code, "code": code})
                keys = [f"src/f{i}.py" for i in range(600)]
                self.tracked_only(keys)
                d = self.cache({k: entry(0, 1) for k in keys})
                self.push(d)
                self.assertEqual(len(self.srv.posted()), 1, "the first refusal stops the push")
                self.assertTrue(all(e[:2] == [0, 1] for e in d["paths"].values()), "a refused call changes nothing")
                self.assertTrue(os.path.exists(self.stop_file()), "no stop mark was written")
                with open(self.stop_file()) as f:
                    mark = json.load(f)
                self.assertEqual((mark.get("stopped"), mark.get("version")), (code, ds.PLUGIN_VERSION))
                self.srv.calls.clear()
                self.srv.fail_post = None
                self.assertIsNone(self.round(d), "the next round is closed by the mark")
                self.assertEqual(self.srv.posted(), [])

    def test_t6_a_failure_that_is_not_a_refusal_writes_no_mark(self):
        self.srv.fail_post = lambda n: ds.ApiError(500, {"error": "boom"})
        self.push(self.cache({"src/app.py": entry(0, 1)}))
        if os.path.exists(self.stop_file()):
            with open(self.stop_file()) as f:
                self.assertNotIn("stopped", json.load(f))
        self.assertIsNotNone(ds.filemap_sync_gate(self.cache({"src/app.py": entry(0, 1)})))


class Rows(PushBase):
    """T8, T11, T14: how many keys, the sha column, the box id."""

    SCORES = {  # key: (remote, unsent, age in days) -> score log2(1 + count) - age: 1.0, -23.3, 2.17, 2.0, -10.03
        "src/app.py": (0, 1, 0), "src/util.py": (90, 10, 30), "docs/readme.txt": (5, 3, 1), "lib/mod_a.py": (0, 3, 0),
        "lib/mod_b.py": (990, 10, 20)}

    def scored(self):
        now = time.time()
        return self.cache({k: [r, u, now - a * DAY, None] for k, (r, u, a) in self.SCORES.items()})

    def sent_paths(self):
        return sorted(r["path"] for r in self.srv.sent())

    def test_t8_the_default_is_zero_and_sends_all(self):
        self.assertEqual(getattr(ds, "FILEMAP_SYNC_ROWS", None), 0)
        self.push(self.scored())
        self.assertEqual(self.sent_paths(), sorted(self.SCORES))

    def test_t8_a_switch_of_two_sends_the_top_two_by_score_not_by_count_or_recency(self):
        for n, expect in ((2, ["docs/readme.txt", "lib/mod_a.py"]), (1, ["docs/readme.txt"]), (3, ["docs/readme.txt", "lib/mod_a.py", "src/app.py"])):
            with self.subTest(n=n):
                self.srv.calls.clear()
                d = self.scored()
                with mock.patch.object(ds, "FILEMAP_SYNC_ROWS", n, create=True), \
                        mock.patch.dict(os.environ, {"DATASTASH_FILEMAP_SYNC_ROWS": str(n)}):
                    self.push(d)
                self.assertEqual(self.sent_paths(), expect)
                left = sorted(k for k, e in d["paths"].items() if e[1] > 0)
                self.assertEqual(left, sorted(set(self.SCORES) - set(expect)), "the keys not sent keep their unsent")

    def test_t8_the_fixture_ranks_by_score_differently_from_count_or_recency(self):
        got = {k: math.log2(1 + r + u) - a for k, (r, u, a) in self.SCORES.items()}
        by_score = sorted(got, key=got.get, reverse=True)[:2]
        by_count = sorted(got, key=lambda k: -sum(self.SCORES[k][:2]))[:2]
        by_age = sorted(got, key=lambda k: self.SCORES[k][2])[:2]
        self.assertEqual(sorted(by_score), ["docs/readme.txt", "lib/mod_a.py"])
        self.assertNotEqual(sorted(by_count), sorted(by_score))
        self.assertNotEqual(sorted(by_age), sorted(by_score))

    def test_t11_the_sha_column_is_blank_unless_the_cache_holds_one(self):
        d = self.scored()
        self.push(d)
        self.assertEqual({r["sha"] for r in self.srv.sent()}, {""}, "nothing fills cache['sha'] today: every row sends a blank sha")

    def test_t11_a_sha_in_the_cache_rides_on_its_own_row(self):
        d = self.scored()
        d["sha"] = {"src/app.py": ["abc123", 5], "src/util.py": "zzz", "docs/readme.txt": [], "lib/mod_a.py": [123, 5],
                    "lib/mod_b.py": {"sha": "dict"}, "src/other.py": ["not-a-row", 5]}
        self.push(d)
        by = {r["path"]: r["sha"] for r in self.srv.sent()}
        self.assertEqual(by, {"src/app.py": "abc123", "src/util.py": "", "docs/readme.txt": "", "lib/mod_a.py": "", "lib/mod_b.py": ""})
        self.assertEqual(d["sha"]["src/app.py"], ["abc123", 5], "the sha map is left as it was")

    def test_row_fields_are_the_plans(self):
        t = time.time() - 3600
        d = self.cache({"src/app.py": entry(5, 3, t)})
        self.push(d)
        (row,) = self.srv.sent()
        box = ds.filemap_box_id()
        self.assertEqual({k: v for k, v in row.items() if k != "last_seen"},
                         {"key": f"acme/proj|src/app.py|{box}", "repo": "acme/proj", "path": "src/app.py", "kind": "touch",
                          "agent": box, "sha": "", "count": {"inc": 3}})
        self.assertEqual(set(row["last_seen"]), {"max"})
        self.assertAlmostEqual(calendar.timegm(time.strptime(row["last_seen"]["max"][:19], "%Y-%m-%dT%H:%M:%S")), t, delta=2)
        body = self.srv.posted()[0]["body"]
        self.assertEqual({k: v for k, v in body.items() if k != "rows"}, {"workbook_id": WB, "tab": TAB, "key": "key"})

    def test_t14_the_box_id_is_made_once_random_and_private(self):
        first, second = ds.filemap_box_id(), ds.filemap_box_id()
        self.assertEqual(first, second)
        self.assertRegex(first, r"^box-[0-9a-f]{12}$")
        path = os.path.join(ds.STATE, "filemap-box-id")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as f:
            self.assertIn(first[4:], f.read())
        os.replace(path, os.path.join(self.world, "old-box-id"))
        third = ds.filemap_box_id()
        self.assertRegex(third, r"^box-[0-9a-f]{12}$")
        self.assertNotEqual(third, first, "a new box makes its own id")

    def test_t14_every_row_is_keyed_and_signed_by_the_box_id(self):
        box = ds.filemap_box_id()
        self.push(self.scored())
        self.assertEqual(len(self.srv.sent()), 5)
        for r in self.srv.sent():
            self.assertTrue(r["key"].endswith("|" + box), r["key"])
            self.assertEqual(r["key"], f"acme/proj|{r['path']}|{box}")
            self.assertEqual(r["agent"], box)


class Wiring(unittest.TestCase):
    """T16 and the part's own anchors (errata E1, E4)."""

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_t16_the_readme_has_a_file_map_sync_section_before_lookups_kept_ready(self):
        text = self.read(README)
        self.assertTrue("\n## File map sync" in text, "README.md has no '## File map sync' section")
        a, b = text.index("\n## File map sync"), text.index("\n## Lookups kept ready")
        self.assertTrue(a < b, "the section comes before '## Lookups kept ready'")
        nxt = text.find("\n## ", a + 5)
        section = text[a:nxt if nxt != -1 else len(text)].lower()
        self.assertEqual(nxt, b, "the section sits right before '## Lookups kept ready'")
        self.assertTrue("box id" in section, "the section does not name the box id")
        self.assertTrue("never" in section, "the section does not say what is never sent")

    def test_the_part_is_listed_right_after_comp_a_10_in_the_manifest_and_called_right_after_it_in_the_script(self):
        names = [n.strip() for n in self.read(MANIFEST).splitlines() if n.strip()]
        self.assertTrue("comp_a_29" in names, "comp_a_29 is not in parts/MANIFEST")
        self.assertEqual(names.index("comp_a_29"), names.index("comp_a_10") + 1)
        found = re.search(r'_part\("comp_a_10"\)\s*\n\s*_part\("comp_a_29"\)', self.read(SCRIPT))
        self.assertTrue(found is not None, 'scripts/datastash has no _part("comp_a_29") right after _part("comp_a_10")')


if __name__ == "__main__":
    unittest.main()
