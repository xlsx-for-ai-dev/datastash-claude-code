#!/usr/bin/env python3
"""Offline tests for XLI-936 d2 (the file map's pull, own-row prune, reader check and the worker's sync lines). Functions in
comp_a_30 plus the worker lines of comp_a_26 (errata E1-E4, EPM option E2, 12-12). The interface these tests pin:
- ds.filemap_pull(cache_path, d, call, workbook_id) -> None. GET /api/v1/agent/rows?workbook_id=W&tab=File%20map&after=<cursor>&
  limit=MAP_PAGE, repeated while the answer's "more" is true (timeout <= 20 each). Answer: {"rows": [{"row_id", "cells": {...},
  "row_version"} | {"row_id", "deleted": true}], "cursor", "more"}. State per repo in STATE/filemap-sync-<sha256(repo)[:20]>.json
  {"cursor": str, "rows": {row_id: [path, box, count, last_seen_epoch, sha]}} (XLI-936 d0: the 5th element is the row's
  sha when it is 40 or 64 lowercase hex, else ""; an old state row has 4 and counts as sha ""). A live row is kept only when cells.kind == "touch",
  cells.repo == d["repo"], cells.path is a relative str (no "..", no NUL), filemap_denied(join(root, path), root) is false at the
  cache's newest existing root, cells.agent matches ^box-[0-9a-f]{12}$ and int(cells.count) works. A deleted row drops. Per path:
  remote = sum of counts, last_seen = max; a new path gets [sum, 0, last_seen, None]; an existing one gets e[0] = sum and
  e[2] = max(e[2], last_seen); unsent (e[1]) is never touched; "sha" is merged, not ignored (E2, XLI-936 d0): per path the sha of the row with the
  greatest last_seen (a tie: the later row) goes to d["sha"][path] = [sha, that last_seen] only when that time is later than the stored
  one, a blank, absent or malformed cell stores ["", t]. Cache and state are saved after each page.
- ds.filemap_prune_own(cache_path, d, call, workbook_id) -> None, daily (state "pruned_own_at"): own rows (box == filemap_box_id())
  whose path is gone locally (e[3] set or absent from d["paths"]) and not in `_git(root, "ls-tree", "-r", "--name-only", "-z",
  "HEAD")` ("" prunes nothing); FILEMAP_SYNC_ROWS N > 0 also prunes own rows past the top N by score; POST /api/v1/agent/rows/
  delete {"workbook_id", "tab": "File map", "keys": [...]}, 1,000 keys a call; never another box's key.
- ds.filemap_blob(data, form="sha1") -> hex of sha1 (or sha256) of b"blob %d\\0" % len(data) + data.
- ds.filemap_fresh(stored, path) -> bool, False unless stored is 40 or 64 lowercase hex, the file is readable and at most 4 MB,
  and its blob hash in the stored form equals stored. No git, no network.
- comp_a_26 cmd_filemap_work: inside the lock, after the prune block, on a repo cache whose synced_at is not a number or over
  600 s old: gate, then push, pull, prune_own (each its own try, failures counted), then synced_at = now (also on a closed gate).
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli932_pull.py"""
import calendar
import fcntl
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import time
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, WB  # noqa: E402  (the same harness, plugin copy and fixtures)

REPO_ROOT = os.path.dirname(HERE)
PARTS = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "parts")
MANIFEST = os.path.join(PARTS, "MANIFEST")
SCRIPT = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "datastash")
NEW_NAMES = ("filemap_pull", "filemap_prune_own", "filemap_blob", "filemap_fresh")
TAB = "File map"
DAY = 86400
BOX_A, BOX_B = "box-aaaaaaaaaaaa", "box-bbbbbbbbbbbb"
T0, T1, T2 = "2026-12-01T10:00:00Z", "2026-12-03T10:00:00Z", "2026-12-05T10:00:00Z"
TRACKED = ("src/app.py", "src/util.py", "docs/readme.txt", "lib/mod_a.py", "lib/mod_b.py", "lib/gone_tracked.py")
UNIT = "r-" + "0" * 20
DELETE_PATH = "/api/v1/agent/rows/delete"


def epoch(iso):
    return calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                           "-C", cwd] + list(args), capture_output=True, text=True, check=True).stdout.strip()


class Server:
    """One fake datastash: the File map tab's rows with a change counter, answered the way x-live's rows/since does; the delete
    route. A broken request is recorded in .errors (the plugin may swallow an exception), and tearDown fails on any."""

    def __init__(self):
        self.calls = []
        self.errors = []
        self.rows = {}  # row_id -> (seq, row object)
        self.seq = 0
        self.page = None  # rows a page (None: as many as asked)
        self.issued = {""}
        self.last_cursor = None
        self.gets = 0
        self.before = None  # callable(n of this GET) run before it answers
        self.names = {}  # test name -> the number the server answers (x-live's row_id is a JSON number, B1)

    def wire(self, name):
        """The row_id on the wire: a name the test gave becomes a number, as x-live answers; a non-string is sent as it is."""
        if not isinstance(name, str):
            return name
        return self.names.setdefault(name, 1000 + len(self.names))

    def key(self, name):
        """The state key the plugin must use for that row: str of the number."""
        return str(self.wire(name))

    def put(self, rid, where, who, count, last_seen=T1, repo="acme/proj", kind="touch", **over):
        cells = {"key": f"{repo}|{where}|{who}", "repo": repo, "path": where, "kind": kind, "agent": who, "sha": "",
                 "count": count, "last_seen": last_seen}
        cells.update(over)
        self.seq += 1
        wid = self.wire(rid)
        self.rows[wid] = (self.seq, {"row_id": wid, "cells": cells, "row_version": self.seq})

    def drop(self, rid):
        self.seq += 1
        wid = self.wire(rid)
        self.rows[wid] = (self.seq, {"row_id": wid, "deleted": True})

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        self.calls.append({"method": method, "path": path, "key": key, "body": body, "timeout": timeout})
        route = path.split("?", 1)[0]
        if route == ds.ROWS_PATH and method == "GET":
            return self._get(path)
        if route == DELETE_PATH and method == "POST":
            return self._delete(body)
        self.errors.append(f"unexpected call {method} {path}")
        raise ds.ApiError(404, {"error": "not_found"})

    def _get(self, path):
        q = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])) if "?" in path else {}
        if q.get("workbook_id") != WB or q.get("tab") != TAB or q.get("limit") != str(ds.MAP_PAGE):
            self.errors.append(f"unexpected read {path}")
        after = q.get("after", "")
        if after not in self.issued:
            self.errors.append(f"after={after!r} is not a cursor the server gave")
        self.gets += 1
        if self.gets > 40:  # a pull that never stops reading ends here, as a failure and not a hang
            self.errors.append("the pull kept reading past 40 pages")
            raise ds.ApiError(500, {"error": "too_many_reads"})
        if self.before:
            self.before(self.gets)
        start = int(after) if after.isdigit() else 0
        fresh = sorted((s, r) for s, r in self.rows.values() if s > start)
        size = min(self.page or len(fresh) or 1, ds.MAP_PAGE)
        chunk = fresh[:size]
        cursor = str(chunk[-1][0]) if chunk else (after or str(self.seq))
        self.issued.add(cursor)
        self.last_cursor = cursor
        out = {"rows": [r for _, r in chunk], "cursor": cursor, "more": len(fresh) > size}
        return 200, "application/json", json.dumps(out)

    def _delete(self, body):
        if not isinstance(body, dict) or set(body) != {"workbook_id", "tab", "keys"}:
            self.errors.append(f"bad delete body {sorted(body) if isinstance(body, dict) else body!r}")
            raise ds.ApiError(400, {"error": "bad_request"})
        if body["workbook_id"] != WB or body["tab"] != TAB or not 1 <= len(body["keys"]) <= 1000:
            self.errors.append(f"bad delete {body['workbook_id']!r} {body['tab']!r} {len(body['keys'])} keys")
        mine = ds.filemap_box_id()
        for k in body["keys"]:
            if not (isinstance(k, str) and k.endswith("|" + mine)):
                self.errors.append(f"deleted a key that is not this box's: {k!r}")
        return 200, "application/json", json.dumps({"deleted": len(body["keys"])})

    def reads(self):
        return [c for c in self.calls if c["method"] == "GET"]

    def deletes(self):
        return [c for c in self.calls if c["path"] == DELETE_PATH]

    def deleted_keys(self):
        return [k for c in self.deletes() for k in c["body"]["keys"]]


class PullBase(Base):
    def setUp(self):
        for name in NEW_NAMES:  # red at base by assertion, never by AttributeError (first, so no state is set up to leak)
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        super().setUp()
        self.world = os.path.realpath(harness.tmpdir(self, prefix="pull-"))
        self.root = os.path.join(self.world, "proj")
        self.make_repo()
        self.srv = Server()
        ds.http = self.srv.http  # Base.tearDown puts the real one back
        self.cache_path = os.path.join(ds.STATE, "filemap-repo-test.json")
        self.state_path = os.path.join(ds.STATE, "filemap-sync-" + hashlib.sha256(b"acme/proj").hexdigest()[:20] + ".json")
        self.calls[:] = []

    def tearDown(self):
        super().tearDown()
        self.assertEqual(self.srv.errors[:3], [], f"the plugin sent the server something it must not ({len(self.srv.errors)} times)")

    def make_repo(self):
        os.makedirs(self.root)
        git(self.root, "init", "-q", "-b", "main")
        for rel in TRACKED:
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("x = 1\n")
        git(self.root, "add", "-f", *TRACKED)
        git(self.root, "commit", "-q", "-m", "one")
        os.replace(os.path.join(self.root, "lib/gone_tracked.py"), os.path.join(self.world, "gone_tracked.py"))

    def cache(self, paths, **kw):
        d = {"v": 1, "repo": "acme/proj", "roots": {self.root: time.time()}, "paths": paths, "synced_at": None, "pruned_at": None,
             "last_fold": None, "send_as": os.path.join(self.root, "src")}
        d.update(kw)
        return d

    def call(self):
        return ds.FolderCall(self.root)

    def pull(self, d):
        self.assertIsNone(ds.filemap_pull(self.cache_path, d, self.call(), WB))

    def prune(self, d):
        self.assertIsNone(ds.filemap_prune_own(self.cache_path, d, self.call(), WB))

    def on_disk(self):
        with open(self.cache_path) as f:
            return json.load(f)

    def state(self):
        with open(self.state_path) as f:
            return json.load(f)

    def plant_state(self, rows, **more):
        st = {"cursor": "0", "rows": rows}
        st.update(more)
        ds.write_private(self.state_path, json.dumps(st))

    def ls_tree(self, text):
        real = ds._git
        patcher = mock.patch.object(ds, "_git", lambda here, *a: text if a[:1] == ("ls-tree",) else real(here, *a))
        patcher.start()
        self.addCleanup(patcher.stop)


class Sums(PullBase):
    """v2 d2 T1, T3, T4: sums per path, deleted rows, the cursor and the pages."""

    def test_t1_two_boxes_rows_are_summed_per_path_and_last_seen_is_the_max(self):
        old = epoch(T0) - 10 * DAY
        late = epoch(T2) + 100
        d = self.cache({"src/app.py": [0, 2, old, None], "src/util.py": [5, 0, late, None], "lib/mod_a.py": [9, 1, old, 777]})
        self.srv.put("r1", "src/app.py", BOX_A, 3, T1)
        self.srv.put("r2", "src/app.py", BOX_B, 4, T2)
        self.srv.put("r3", "src/util.py", BOX_B, 2, T1)
        self.srv.put("r4", "src/mixed.py", BOX_A, "3", T1)  # a count as text still counts
        self.srv.put("r5", "src/mixed.py", BOX_B, 2, T2)
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"], [7, 2, epoch(T2), None], "sum 3+4, unsent kept, the later last_seen")
        self.assertEqual(d["paths"]["src/util.py"], [2, 0, late, None], "the remote sum replaces e[0]; a later local last_seen stays")
        self.assertEqual(d["paths"]["src/mixed.py"], [5, 0, epoch(T2), None], "a new path is [sum, 0, last_seen, None]")
        self.assertEqual(d["paths"]["lib/mod_a.py"], [9, 1, old, 777], "a path the tab has no row for is left as it was")
        self.assertEqual(self.on_disk()["paths"], json.loads(json.dumps(d["paths"])), "the cache on disk is the cache after the pull")

    def test_t1_a_row_that_changed_replaces_its_old_count_it_is_not_added(self):
        d = self.cache({"src/app.py": [0, 0, 1, None]})
        self.srv.put("r1", "src/app.py", BOX_A, 5, T1)
        self.srv.put("r2", "src/app.py", BOX_B, 4, T1)
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][0], 9)
        self.srv.put("r1", "src/app.py", BOX_A, 6, T2)
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][0], 10, "r1 went 5 -> 6: the sum is 6+4, not 5+6+4")

    def test_t3_a_deleted_row_drops_from_the_sum_and_from_the_state(self):
        d = self.cache({"src/app.py": [0, 1, 1, None]})
        self.srv.put("r1", "src/app.py", BOX_A, 3, T1)
        self.srv.put("r2", "src/app.py", BOX_B, 4, T2)
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][0], 7)
        self.srv.drop("r2")
        self.srv.drop("never-seen")
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][:2], [3, 1], "the deleted row no longer counts")
        self.assertEqual(sorted(self.state()["rows"]), [self.srv.key("r1")])

    def test_t4_the_cursor_is_saved_and_reused_and_a_second_pull_reads_only_what_is_new(self):
        d = self.cache({})
        self.srv.put("r1", "src/app.py", BOX_A, 3, T1)
        self.pull(d)
        first = self.srv.last_cursor
        self.assertEqual(len(self.srv.reads()), 1)
        self.assertEqual(self.state()["cursor"], first)
        mode = stat.S_IMODE(os.stat(self.state_path).st_mode)
        self.assertEqual(mode, 0o600, "the state is written private")
        self.srv.put("r2", "src/app.py", BOX_B, 4, T2)
        self.pull(d)
        reads = self.srv.reads()
        self.assertEqual(len(reads), 2)
        self.assertEqual(dict(urllib.parse.parse_qsl(reads[1]["path"].split("?", 1)[1]))["after"], first,
                         "the second pull starts at the saved cursor, not from the top")
        self.assertEqual(d["paths"]["src/app.py"][0], 7, "the rows read before still count")
        self.assertEqual(self.state()["cursor"], self.srv.last_cursor)

    def test_t4_more_pages_are_followed_and_each_page_is_saved(self):
        for i in range(5):
            self.srv.put(f"r{i}", f"p/f{i}.py", BOX_A, i + 1, T1)
        self.srv.page = 2
        seen = {}

        def look(n):
            if n == 2:  # page 1 is already in the state and the cache on disk
                seen["state"] = self.state()
                seen["cache"] = self.on_disk()
        self.srv.before = look
        d = self.cache({})
        self.pull(d)
        self.assertEqual(len(self.srv.reads()), 3, "pages of 2, 2, 1")
        self.assertEqual(sorted(p for p in d["paths"]), [f"p/f{i}.py" for i in range(5)])
        self.assertEqual([d["paths"][f"p/f{i}.py"][0] for i in range(5)], [1, 2, 3, 4, 5])
        self.assertEqual(sorted(seen["state"]["rows"]), sorted([self.srv.key("r0"), self.srv.key("r1")]),"the state was saved after the first page")
        self.assertEqual(sorted(seen["cache"]["paths"]), ["p/f0.py", "p/f1.py"], "the cache was saved after the first page")
        self.assertEqual(self.state()["cursor"], self.srv.last_cursor)


class Filters(PullBase):
    """v2 d2 T2 and T8b: what a pull never takes, and a path this box does not have."""

    def test_t2_other_repos_denied_paths_bad_counts_bad_agents_and_bad_paths_are_skipped_the_rest_taken(self):
        s = self.srv
        s.put("x1", "src/app.py", BOX_B, 100, repo="acme/other")
        s.put("x2", "bad/kind.py", BOX_B, 1, kind="card")
        for i, p in enumerate((".ssh/id_x", "secrets/api_key.txt", ".env.local", ".aws/credentials", "src/my_token.txt")):
            s.put(f"d{i}", p, BOX_B, 1)
        for i, c in enumerate(("abc", None, [], {})):
            s.put(f"c{i}", f"bad/count{i}.py", BOX_B, c)
        for i, a in enumerate(("box-xyz", "BOX-aaaaaaaaaaaa", "box-aaaaaaaaaaa", "box-aaaaaaaaaaaaa", "", None, 5, "agent-1")):
            s.put(f"a{i}", f"bad/agent{i}.py", BOX_B, 1, agent=a)
        for i, p in enumerate(("/etc/passwd", f"{self.root}/src/app.py", "../outside.py", "src/../../outside.py", "..", "a\0b", 123, None)):
            s.put(f"p{i}", "x", BOX_B, 1, path=p)
        s.put("g1", "src/app.py", BOX_A, 3, T1)  # the good rows come last: a bad one never stops them
        s.put("g2", "src/app.py", BOX_B, 4, T2)
        s.put("g3", "src/new.py", BOX_B, 1, T2)
        d = self.cache({"src/app.py": [0, 1, 1, None]})
        self.pull(d)
        self.assertEqual(sorted(d["paths"]), ["src/app.py", "src/new.py"], "nothing bad was taken")
        self.assertEqual(d["paths"]["src/app.py"][0], 7, "the other repo's 100 is not in the sum")
        self.assertEqual(sorted(self.state()["rows"]), sorted(self.srv.key(g) for g in ("g1", "g2", "g3")),"the state keeps only the rows that passed")
        blob = json.dumps([d, self.state()])
        for word in ("passwd", "id_x", "api_key", "credentials", "my_token", "outside"):
            self.assertNotIn(word, blob)

    def test_t2_the_deny_check_runs_at_the_most_recent_root_that_exists(self):
        ghost = os.path.join(self.world, "gone-clone")
        other = os.path.join(self.world, "other")
        os.makedirs(other)
        self.srv.put("g1", "src/app.py", BOX_A, 3)
        d = self.cache({}, roots={other: time.time() - 500, self.root: time.time() - 100, ghost: time.time()})
        real = ds.filemap_denied
        seen = []

        def spy(path, cwd):
            seen.append((path, cwd))
            return real(path, cwd)
        with mock.patch.object(ds, "filemap_denied", spy):
            self.pull(d)
        self.assertEqual(seen, [(os.path.join(self.root, "src/app.py"), self.root)])

    def test_t8b_a_row_for_a_path_not_on_this_boxs_disk_is_taken_as_a_new_key(self):
        self.srv.put("r1", "src/only_on_the_other_box.py", BOX_B, 4, T2)
        self.srv.put("r2", "src/only_on_the_other_box.py", BOX_A, 3, T1)
        self.assertFalse(os.path.exists(os.path.join(self.root, "src/only_on_the_other_box.py")))
        d = self.cache({})
        self.pull(d)
        self.assertEqual(d["paths"]["src/only_on_the_other_box.py"], [7, 0, epoch(T2), None])

    def test_t2_a_numeric_row_id_is_taken_and_a_bool_id_is_skipped(self):
        self.srv.put(7001, "src/app.py", BOX_B, 4, T2)  # an int id from another box, as x-live answers it
        self.srv.put(True, "src/app.py", BOX_B, 50, T2)  # a bool is no row id
        self.srv.put(7002, "src/app.py", BOX_A, 3, T1)
        d = self.cache({})
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][0], 7, "the int-id rows count, the bool-id row does not")
        self.assertEqual(sorted(self.state()["rows"]), ["7001", "7002"], "the state is keyed by str(row_id)")

    def test_t8b_ssh_and_secret_paths_are_never_taken_even_when_the_file_is_there(self):
        for rel in (".ssh/id_x", "secrets/api_key.txt"):
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write("x\n")
            self.srv.put("r" + rel, rel, BOX_B, 9, T2)
        self.srv.put("ok", "src/app.py", BOX_B, 1, T2)
        d = self.cache({})
        self.pull(d)
        self.assertEqual(sorted(d["paths"]), ["src/app.py"])
        self.assertNotIn("ssh", json.dumps(self.on_disk()))
        self.assertNotIn("secret", json.dumps(self.on_disk()))


class Hands(PullBase):
    """T17 (E2, XLI-936 d0): a pull never changes what this box has not sent; it merges the newest row's sha (T3)."""

    def test_t17_unsent_and_gone_are_never_touched_by_a_pull(self):
        d = self.cache({"src/app.py": [1, 7, 5, None], "src/util.py": [0, 3, 5, 888], "lib/mod_a.py": [4, 0, 5, 999]})
        self.srv.put("r1", "src/app.py", BOX_B, 10, T1)
        self.srv.put("r2", "src/util.py", BOX_B, 20, T1)
        self.srv.put("r3", "lib/mod_a.py", BOX_B, 30, T1)
        self.pull(d)
        self.assertEqual([d["paths"][k][1] for k in ("src/app.py", "src/util.py", "lib/mod_a.py")], [7, 3, 0])
        self.assertEqual([d["paths"][k][3] for k in ("src/app.py", "src/util.py", "lib/mod_a.py")], [None, 888, 999])
        self.assertEqual([d["paths"][k][0] for k in ("src/app.py", "src/util.py", "lib/mod_a.py")], [10, 20, 30])

    def sha_cell_gone(self, name):
        del self.srv.rows[self.srv.wire(name)][1]["cells"]["sha"]  # a row whose tab has no sha cell at all

    def test_t3_the_newest_rows_sha_is_merged_and_a_tie_goes_to_the_later_row(self):
        """XLI-936 d0 T3 (replaces the retired T17 'sha is ignored'). break: last row wins."""
        self.srv.put("r1", "src/app.py", BOX_B, 4, T2, sha="b" * 40)  # the newest row comes FIRST
        self.srv.put("r2", "src/app.py", BOX_A, 4, T1, sha="a" * 40)
        self.srv.put("r3", "src/util.py", BOX_A, 1, T1, sha="a" * 64)
        self.srv.put("r4", "src/util.py", BOX_B, 1, T1, sha="b" * 64)  # same time: the later row
        d = self.cache({"src/app.py": [0, 1, 1, None]})
        self.pull(d)
        want = {"src/app.py": ["b" * 40, epoch(T2)], "src/util.py": ["b" * 64, epoch(T1)]}
        self.assertEqual(d.get("sha"), want)
        self.assertEqual(self.on_disk().get("sha"), want, "the merge is saved with the page")

    def test_t3_a_newer_local_stamp_is_never_overwritten_an_older_or_equal_one_is_taken_or_kept(self):
        self.srv.put("r1", "src/app.py", BOX_B, 4, T2, sha="b" * 40)
        self.srv.put("r2", "src/util.py", BOX_B, 4, T2, sha="c" * 40)
        self.srv.put("r3", "lib/mod_a.py", BOX_B, 4, T2, sha="a" * 40)
        d = self.cache({"src/app.py": [0, 1, 1, None], "src/util.py": [0, 1, 1, None], "lib/mod_a.py": [0, 1, 1, None]},
                       sha={"src/app.py": ["d" * 40, epoch(T2) + 500], "src/util.py": ["e" * 40, epoch(T0)],
                            "lib/mod_a.py": ["f" * 40, epoch(T2)]})
        self.pull(d)
        self.assertEqual(d["sha"]["src/app.py"], ["d" * 40, epoch(T2) + 500], "a newer local stamp stays")
        self.assertEqual(d["sha"]["src/util.py"], ["c" * 40, epoch(T2)], "an older one is replaced")
        self.assertEqual(d["sha"]["lib/mod_a.py"], ["f" * 40, epoch(T2)], "an equal time is not later: kept")

    def test_t3_a_blank_absent_or_malformed_sha_cell_stores_a_blank_and_nothing_else_changes(self):
        """The old T17's blank-sha case: it stores ["", t] and the counts are as before."""
        self.srv.put("r1", "src/app.py", BOX_B, 4, T2, sha="")
        self.srv.put("r2", "src/util.py", BOX_B, 4, T2)
        self.sha_cell_gone("r2")
        for i, bad in enumerate(("A" * 40, "a" * 39, "a" * 41, 123, None, ["a" * 40], "a" * 40 + "\n")):
            self.srv.put(f"b{i}", f"bad/sha{i}.py", BOX_B, 1, T2, sha=bad)
        d = self.cache({"src/app.py": [0, 1, 1, None]}, sha={"src/app.py": ["c" * 40, epoch(T0)]})
        self.pull(d)
        self.assertEqual(d.get("sha"), {k: ["", epoch(T2)] for k in ["src/app.py", "src/util.py"] + [f"bad/sha{i}.py" for i in range(7)]})
        self.assertEqual(d["paths"]["src/app.py"], [4, 1, epoch(T2), None])
        self.assertNotIn("a" * 40, json.dumps(d))

    def test_t3_a_malformed_sha_map_in_the_cache_is_replaced(self):
        self.srv.put("r1", "src/app.py", BOX_B, 4, T2, sha="b" * 40)
        for bad in ("junk", [1, 2], 7, None):
            with self.subTest(bad=bad):
                d = self.cache({"src/app.py": [0, 1, 1, None]}, sha=bad)
                if os.path.exists(self.state_path):  # a fresh state: read the tab from the top again
                    os.replace(self.state_path, os.path.join(self.world, f"state-{type(bad).__name__}.json"))
                self.pull(d)
                self.assertEqual(d.get("sha"), {"src/app.py": ["b" * 40, epoch(T2)]})

    def test_t3_the_state_keeps_the_sha_as_a_fifth_element(self):
        self.srv.put("r1", "src/app.py", BOX_B, 4, T2, sha="b" * 40)
        self.srv.put("r2", "src/util.py", BOX_B, 4, T2, sha="x")
        d = self.cache({})
        self.pull(d)
        rows = self.state()["rows"]
        self.assertEqual(rows[self.srv.key("r1")], ["src/app.py", BOX_B, 4, epoch(T2), "b" * 40])
        self.assertEqual(rows[self.srv.key("r2")], ["src/util.py", BOX_B, 4, epoch(T2), ""])

    def test_t3_pin_an_old_four_element_state_loads_and_counts_green_at_base(self):
        self.plant_state({"1": ["src/app.py", BOX_B, 4, epoch(T1)]}, cursor="")
        self.srv.put("r2", "src/app.py", BOX_A, 3, T2)
        d = self.cache({})
        self.pull(d)
        self.assertEqual(d["paths"]["src/app.py"][0], 7, "the old row still counts with the new one")

    def test_t3_an_old_four_element_row_counts_as_a_blank_sha_when_it_is_the_newest(self):
        self.plant_state({"1": ["src/app.py", BOX_B, 4, epoch(T2)]}, cursor="")
        self.srv.put("r2", "src/app.py", BOX_A, 3, T1, sha="a" * 40)
        d = self.cache({})
        self.pull(d)
        self.assertEqual(d.get("sha"), {"src/app.py": ["", epoch(T2)]})


class Prune(PullBase):
    """v2 d2 T5, T6: own rows only, gone and untracked only, daily, the top N by score, 1,000 keys a call."""

    def own(self):
        return ds.filemap_box_id()

    def test_t5_only_own_rows_of_gone_untracked_paths_are_deleted(self):
        own, now = self.own(), time.time()
        s = self.srv
        s.put("r1", "src/app.py", own, 2)  # present: kept
        s.put("r2", "lib/gone_tracked.py", own, 2)  # gone from the disk but still in HEAD: kept
        s.put("r3", "old/removed.py", own, 2)  # gone, not in HEAD: deleted
        s.put("r4", "old/absent.py", own, 2)  # no longer in the cache, not in HEAD: deleted
        s.put("r5", "old/removed.py", BOX_B, 2)  # another box's row of the same path: never
        s.put("r6", "old/theirs.py", BOX_B, 2)  # another box's row, gone and untracked: never
        d = self.cache({"src/app.py": [0, 0, now, None], "lib/gone_tracked.py": [0, 0, now, now - DAY],
                        "old/removed.py": [0, 0, now, now - DAY]})
        self.pull(d)
        del d["paths"]["old/absent.py"]
        self.srv.calls.clear()
        seen = []
        real = ds._git
        with mock.patch.object(ds, "_git", lambda here, *a: (seen.append((here,) + a), real(here, *a))[1]):
            self.prune(d)
        self.assertEqual([s_ for s_ in seen if s_[1:2] == ("ls-tree",)], [(self.root, "ls-tree", "-r", "--name-only", "-z", "HEAD")])
        self.assertEqual(len(self.srv.deletes()), 1)
        body = self.srv.deletes()[0]["body"]
        self.assertEqual({k: v for k, v in body.items() if k != "keys"}, {"workbook_id": WB, "tab": TAB})
        self.assertEqual(sorted(body["keys"]), sorted([f"acme/proj|old/removed.py|{own}", f"acme/proj|old/absent.py|{own}"]))

    def test_t5_it_runs_daily_not_on_every_call(self):
        own, now = self.own(), time.time()
        d = self.cache({})
        self.plant_state({"r1": ["old/a.py", own, 1, now]})
        self.prune(d)
        self.assertEqual(len(self.srv.deletes()), 1)
        at = self.state().get("pruned_own_at")
        self.assertTrue(isinstance(at, (int, float)) and abs(at - time.time()) < 60, f"pruned_own_at is {at!r}")
        st = self.state()
        st["rows"]["r2"] = ["old/b.py", own, 1, now]
        ds.write_private(self.state_path, json.dumps(st))
        self.prune(d)
        self.assertEqual(len(self.srv.deletes()), 1, "a second call within the day deletes nothing")
        st["pruned_own_at"] = time.time() - 2 * DAY
        ds.write_private(self.state_path, json.dumps(st))
        self.prune(d)
        self.assertEqual(len(self.srv.deletes()), 2, "a call a day later runs again")
        self.assertIn(f"acme/proj|old/b.py|{own}", self.srv.deletes()[1]["body"]["keys"])

    def test_t5_an_empty_tracked_list_prunes_nothing(self):
        own, now = self.own(), time.time()
        self.plant_state({"r1": ["old/a.py", own, 1, now]})
        self.ls_tree("")
        self.prune(self.cache({}))
        self.assertEqual(self.srv.deletes(), [], "git said nothing: every gone key might still be tracked")

    def test_t5_keys_go_out_1000_a_call(self):
        own, now = self.own(), time.time()
        self.plant_state({f"r{i}": [f"old/f{i}.py", own, 1, now] for i in range(2300)})
        self.ls_tree("x.py\0")
        self.prune(self.cache({}))
        self.assertEqual([len(c["body"]["keys"]) for c in self.srv.deletes()], [1000, 1000, 300])
        self.assertEqual(len(set(self.srv.deleted_keys())), 2300)

    SCORES = {  # path: (remote, unsent, age in days); score log2(1 + count) - age: 1.0, -23.3, 2.17, 2.0, -10.03
        "src/app.py": (0, 1, 0), "src/util.py": (90, 10, 30), "docs/readme.txt": (5, 3, 1), "lib/mod_a.py": (0, 3, 0),
        "lib/mod_b.py": (990, 10, 20)}

    def scored(self):
        own, now = self.own(), time.time()
        rows = {}
        for i, k in enumerate(self.SCORES):
            rows[f"o{i}"] = [k, own, 1, now]
            rows[f"t{i}"] = [k, BOX_B, 1, now]
        self.plant_state(rows)
        paths = {k: [r, u, now - a * DAY, None] for k, (r, u, a) in self.SCORES.items()}
        return self.cache(paths)

    def test_t6_a_switch_of_n_prunes_own_rows_past_the_top_n_by_score(self):
        own = self.own()
        by_score = ["docs/readme.txt", "lib/mod_a.py", "src/app.py", "lib/mod_b.py", "src/util.py"]
        got = {k: math.log2(1 + r + u) - a for k, (r, u, a) in self.SCORES.items()}
        self.assertEqual(sorted(got, key=got.get, reverse=True), by_score)
        for n in (2, 1, 3, 5):
            with self.subTest(n=n):
                self.srv.calls.clear()
                if os.path.exists(self.state_path):
                    os.replace(self.state_path, os.path.join(self.world, f"state-{n}.json"))
                d = self.scored()
                with mock.patch.object(ds, "FILEMAP_SYNC_ROWS", n, create=True), \
                        mock.patch.dict(os.environ, {"DATASTASH_FILEMAP_SYNC_ROWS": str(n)}):
                    self.prune(d)
                want = sorted(f"acme/proj|{k}|{own}" for k in by_score[n:])
                self.assertEqual(sorted(self.srv.deleted_keys()), want, "only own rows past the top N, never another box's")

    def test_t6_a_switch_of_zero_prunes_nothing_of_present_tracked_paths(self):
        d = self.scored()
        with mock.patch.object(ds, "FILEMAP_SYNC_ROWS", 0, create=True), mock.patch.dict(os.environ, {"DATASTASH_FILEMAP_SYNC_ROWS": "0"}):
            self.prune(d)
        self.assertEqual(self.srv.deletes(), [])


class Blob(unittest.TestCase):
    """T18: the hash H and the reader check, which fails closed."""

    def setUp(self):
        for name in NEW_NAMES:
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        self.world = os.path.realpath(harness.tmpdir(self, prefix="blob-"))
        self.path = os.path.join(self.world, "fixture.txt")
        self.data = b"hello\nworld \xc3\xa9\x00\r\n" * 3
        with open(self.path, "wb") as f:
            f.write(self.data)

    def test_t18_the_blob_hash_equals_git_hash_object(self):
        want = git(self.world, "hash-object", self.path)
        self.assertEqual(ds.filemap_blob(self.data), want)
        self.assertEqual(ds.filemap_blob(self.data, "sha1"), want)
        self.assertEqual(ds.filemap_blob(b"hello\n"), "ce013625030ba8dba906f756967f9e9ca394464a")
        self.assertEqual(ds.filemap_blob(b""), "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391")
        self.assertNotEqual(ds.filemap_blob(b"hello\n"), hashlib.sha1(b"hello\n").hexdigest(), "the header 'blob <n>\\0' is part of it")

    def test_t18_the_sha256_form_is_the_same_header_and_data(self):
        want = hashlib.sha256(b"blob %d\0" % len(self.data) + self.data).hexdigest()
        self.assertEqual(ds.filemap_blob(self.data, "sha256"), want)
        self.assertEqual(len(want), 64)
        self.assertTrue(ds.filemap_fresh(want, self.path))

    def test_t18_fresh_is_true_for_the_files_own_hash(self):
        self.assertTrue(ds.filemap_fresh(ds.filemap_blob(self.data), self.path))
        self.assertTrue(ds.filemap_fresh(git(self.world, "hash-object", self.path), self.path))

    def test_t18_fresh_fails_closed_on_a_blank_or_malformed_stored_hash(self):
        good = ds.filemap_blob(self.data)
        for bad in ("", None, "zz..", good[:39], good + "a", good.upper(), "g" * 40, "a" * 64, 123, [good], good.encode(), {}, " " + good):
            with self.subTest(stored=repr(bad)[:20]):
                self.assertIs(ds.filemap_fresh(bad, self.path), False)

    def test_t18_fresh_is_false_for_a_changed_file_a_missing_one_and_a_folder(self):
        good = ds.filemap_blob(self.data)
        with open(self.path, "wb") as f:
            f.write(self.data[:-1] + b"X")  # one byte changed
        self.assertIs(ds.filemap_fresh(good, self.path), False)
        self.assertIs(ds.filemap_fresh(good, os.path.join(self.world, "missing.txt")), False)
        self.assertIs(ds.filemap_fresh(good, self.world), False)
        self.assertIs(ds.filemap_fresh(good, None), False)

    def test_t18_fresh_is_false_for_a_file_over_4_mb_even_with_the_right_hash(self):
        big = os.path.join(self.world, "big.bin")
        data = b"a" * 5_000_000
        with open(big, "wb") as f:
            f.write(data)
        self.assertIs(ds.filemap_fresh(ds.filemap_blob(data), big), False)

    def test_t18_fresh_is_false_for_a_file_it_cannot_read(self):
        if os.geteuid() == 0:
            self.skipTest("root reads everything")
        good = ds.filemap_blob(self.data)
        os.chmod(self.path, 0)
        self.addCleanup(os.chmod, self.path, 0o600)
        self.assertIs(ds.filemap_fresh(good, self.path), False)

    def test_t18_fresh_needs_no_git_and_no_network(self):
        good = ds.filemap_blob(self.data)
        boom = AssertionError("git or network")
        with mock.patch.object(ds, "_git", side_effect=boom), mock.patch.object(ds, "http", side_effect=boom), \
                mock.patch.object(ds, "api_json", side_effect=boom), mock.patch.object(subprocess, "run", side_effect=boom):
            self.assertIs(ds.filemap_fresh(good, self.path), True)
            self.assertIs(ds.filemap_fresh("", self.path), False)


class Worker(PullBase):
    """T7: the worker syncs when synced_at is over 600 s old, in order, inside the lock, each stage its own try."""

    def setUp(self):
        super().setUp()
        self.cache_file = ds._fmf_repo_path("acme/proj")
        self.token = object()
        self.open_gate = True
        self.log = []
        self.fail_stages = set()
        for name, fn in (("_fmw_first", lambda U: {"p": os.path.join(self.root, "src/app.py"), "s": None}),
                         ("_fmw_cache", lambda rec: self.cache_file), ("filemap_fold", lambda U, cache: None),
                         ("filemap_prune", lambda cache: None), ("filemap_sync_gate", self.gate)):
            self.patch(name, fn)
        for stage, name in (("push", "filemap_push"), ("pull", "filemap_pull"), ("prune_own", "filemap_prune_own")):
            self.patch(name, self.stage(stage))

    def patch(self, name, fn):
        patcher = mock.patch.object(ds, name, fn)
        patcher.start()
        self.addCleanup(patcher.stop)

    def locked(self):
        fd = os.open(self.cache_file + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except OSError:
            return True
        finally:
            os.close(fd)

    def gate(self, d):
        self.log.append(("gate", self.locked()))
        return (self.token, WB) if self.open_gate else None

    def stage(self, name):
        def run(cache_path, d, call, workbook_id):
            self.log.append((name, self.locked()))
            self.assertEqual((cache_path, call, workbook_id), (self.cache_file, self.token, WB))
            self.assertIsInstance(d["paths"], dict)
            if name in self.fail_stages:
                raise RuntimeError(name)
        return run

    def plant(self, synced_at, repo="acme/proj", path=None):
        d = self.cache({}, synced_at=synced_at, repo=repo)
        ds.write_private(path or self.cache_file, json.dumps(d))

    def synced_at(self):
        with open(self.cache_file) as f:
            return json.load(f)["synced_at"]

    def work(self):
        self.assertEqual(ds.cmd_filemap_work([UNIT]), 0)

    def names(self):
        return [n for n, _ in self.log]

    def failed(self, stage):
        try:
            with open(os.path.join(ds.STATE, "filemap-stats.json")) as f:
                return (json.load(f).get("failed") or {}).get(stage, 0)
        except (OSError, ValueError):
            return 0

    ORDER = ["gate", "push", "pull", "prune_own"]

    def test_t7_it_syncs_only_when_synced_at_is_over_600_seconds_old_in_order(self):
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), self.ORDER)
        self.assertLess(abs(self.synced_at() - time.time()), 60, "synced_at is set after a sync")
        self.plant(time.time() - 10)  # the next run, 10 s later
        self.work()
        self.assertEqual(self.names(), self.ORDER, "a run 10 s after a sync syncs again: it must not")
        self.plant(time.time() - 601)
        self.work()
        self.assertEqual(self.names(), self.ORDER * 2, "a run 601 s after a sync syncs")
        self.plant("yesterday")  # synced_at that is not a number counts as never
        self.work()
        self.assertEqual(self.names(), self.ORDER * 3)

    def test_t7_every_stage_runs_inside_the_lock(self):
        self.plant(None)
        self.work()
        self.assertEqual(self.log, [(n, True) for n in self.ORDER], "a stage ran outside the cache's lock")
        self.assertFalse(self.locked(), "the lock is released after the run")

    def test_t7_a_held_lock_means_no_sync_at_all(self):
        self.plant(None)
        fd = os.open(self.cache_file + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.work()
        self.assertEqual(self.log, [], "another worker holds the lock: nothing syncs")
        self.assertIsNone(self.synced_at())

    def test_t7_a_closed_gate_is_asked_again_only_after_600_seconds(self):
        self.open_gate = False
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), ["gate"], "a closed gate runs no stage")
        self.assertLess(abs(self.synced_at() - time.time()), 60, "synced_at is set when the gate said no")
        self.plant(time.time() - 10)
        self.work()
        self.assertEqual(self.names(), ["gate"], "not asked again 10 s later")
        self.plant(time.time() - 601)
        self.work()
        self.assertEqual(self.names(), ["gate", "gate"])

    def test_t7_a_push_failure_still_lets_pull_and_prune_own_run(self):
        self.fail_stages = {"push"}
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), self.ORDER)
        self.assertEqual(self.failed("push"), 1)
        self.assertLess(abs(self.synced_at() - time.time()), 60, "the round counts as done")

    def test_t7_a_pull_failure_still_lets_prune_own_run_and_each_failure_is_counted(self):
        self.fail_stages = {"pull", "prune_own"}
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), self.ORDER)
        self.assertEqual((self.failed("pull"), self.failed("prune_own"), self.failed("push")), (1, 1, 0))

    def test_t7_a_cache_that_is_not_a_repo_cache_never_syncs(self):
        for repo in (None, "local/proj"):
            with self.subTest(repo=repo):
                self.log.clear()
                private = os.path.join(ds.STATE, "filemap-private-test.json")
                self.cache_file = private
                self.plant(None, repo=repo, path=private)
                self.work()
                self.assertEqual(self.log, [])


class Wiring(unittest.TestCase):
    """T19 and the part's anchors (errata E2)."""

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_the_part_is_listed_right_after_comp_a_14_in_the_manifest_and_called_right_after_it_in_the_script(self):
        names = [n.strip() for n in self.read(MANIFEST).splitlines() if n.strip()]
        self.assertTrue("comp_a_30" in names, "comp_a_30 is not in parts/MANIFEST")
        self.assertEqual(names.index("comp_a_30"), names.index("comp_a_14") + 1)
        found = re.search(r'_part\("comp_a_14"\)\s*\n\s*_part\("comp_a_30"\)', self.read(SCRIPT))
        self.assertTrue(found is not None, 'scripts/datastash has no _part("comp_a_30") right after _part("comp_a_14")')

    def test_t19_no_hook_entry_point_reaches_the_pull_the_prune_or_the_gate(self):
        self.assertTrue(os.path.exists(os.path.join(PARTS, "comp_a_30.py")), "comp_a_30.py does not exist")
        script = self.read(SCRIPT)
        a = script.index("def cmd_agent_tool(")
        body = script[a:script.index("\ndef ", a + 5)]
        for name in ("filemap_pull", "filemap_prune_own", "filemap_sync_gate", "filemap_push"):
            self.assertNotIn(name, body, f"cmd_agent_tool references {name}")
            self.assertNotIn(name, self.read(os.path.join(PARTS, "comp_a_25.py")), f"the recorder references {name}")

    def test_t19_the_reader_check_has_no_git_and_no_network_in_its_source(self):
        self.assertTrue(os.path.exists(os.path.join(PARTS, "comp_a_30.py")), "comp_a_30.py does not exist")
        text = self.read(os.path.join(PARTS, "comp_a_30.py"))
        a = text.index("def filemap_fresh(")
        nxt = text.find("\ndef ", a + 5)
        body = text[a:nxt if nxt != -1 else len(text)]
        for word in ("_git", "subprocess", "http", "api_json", "urlopen", "socket"):
            self.assertNotIn(word, body, f"filemap_fresh uses {word}")


class Timeouts(PullBase):
    """T19: every network call of a pull and a prune is within 20 seconds."""

    def test_t19_every_network_call_of_a_pull_and_a_prune_has_a_timeout_of_20_seconds_or_less(self):
        own = ds.filemap_box_id()
        for i in range(5):
            self.srv.put(f"r{i}", f"p/f{i}.py", BOX_B if i % 2 else own, i + 1)
        self.srv.put("gone", "old/x.py", own, 1)
        self.srv.page = 2
        d = self.cache({})
        self.pull(d)
        del d["paths"]["old/x.py"]
        self.prune(d)
        self.assertGreaterEqual(len(self.srv.reads()), 3)
        self.assertEqual(len(self.srv.deletes()), 1)
        for c in self.srv.calls:
            self.assertLessEqual(c["timeout"], 20, f"{c['method']} {c['path']} timeout {c['timeout']}")


if __name__ == "__main__":
    unittest.main()
