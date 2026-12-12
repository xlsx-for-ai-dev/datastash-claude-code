#!/usr/bin/env python3
"""Offline tests for XLI-936 d0 (the file map's freshness field as a git blob hash), plan /home/xpm/x/ops/plans/xli-936-d0-plan.md
rev 3, tests T1, T2, T4, T5, T6, T7 (T3, the pull's merge, lives in test_xli932_pull.py where the retired T17 sha test was).
The interface these tests pin:
- ds.filemap_stamp(cache_path, d) -> None (comp_a_29): no network, no gate. For each key of d["paths"] with e = [count, unsent,
  last_seen, gone_at] a list of 4, e[1] > 0, no e[3] and e[2] later than the key's stored time (d["sha"][key][1], missing: never):
  d["sha"][key] = [blob hash of the file's bytes, e[2]] when the file is allowed (_fm_ok), not a symlink and not modified after e[2],
  else ["", e[2]] (blank = stale). Other keys of d["sha"] stay as they were, keys not in d["paths"] are dropped, a malformed d["sha"]
  becomes {}. The hash form comes from `_git(root, "rev-parse", "--show-object-format")` once per call: sha256 only when the answer is
  sha256, anything else is sha1. A file over ds.FM_BLOB_MAX is never hashed. One odd key never stops the others.
- comp_a_30 prune_own reads state rows of 4 or 5 elements (the 5th is the row's sha).
- comp_a_26 cmd_filemap_work calls filemap_stamp(cache, d) in its own try (failure counted as stage "stamp") inside the sync block of
  a due repo round, before push, whatever the gate says; a round that is not due and a local/ cache never stamp.
- No hook path calls filemap_stamp, filemap_blob or git.
Red at base by assertion (the plugin has no filemap_stamp, so each stamp test fails its own "the plugin has no filemap_stamp yet"
assertion first); the green pins and the guard are named so. No network, no key; a throwaway HOME and config folder (test/harness.py).
Run: python3 -I test/test_xli936_blob.py"""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_xli932_pull as P  # noqa: E402  (its fixtures: the repo, the fake File map tab; its tests are not re-run here)
from test_status import ds, WB  # noqa: E402

REPO_ROOT = os.path.dirname(HERE)
PARTS = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "parts")
SCRIPT = os.path.join(REPO_ROOT, "plugins", "datastash", "scripts", "datastash")
git = P.git
DAY = 86400
HEX = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class StampBase(P.PullBase):
    def need_stamp(self):
        self.assertTrue(callable(getattr(ds, "filemap_stamp", None)), "the plugin has no filemap_stamp yet")

    def put_file(self, rel, data=b"x = 1\n", age=100):
        """A file in the repo, its mtime `age` seconds ago; returns its path."""
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        t = time.time() - age
        os.utime(path, (t, t))
        return path

    def want(self, rel):
        return git(self.root, "hash-object", os.path.join(self.root, rel))

    def stamp(self, d):
        self.need_stamp()
        self.assertIsNone(ds.filemap_stamp(self.cache_path, d))

    def object_format(self, answer):
        """Make rev-parse --show-object-format answer `answer`; returns the list of its calls."""
        real, seen = ds._git, []

        def fake(here, *a):
            if a[:2] == ("rev-parse", "--show-object-format"):
                seen.append(here)
                return answer
            return real(here, *a)
        patcher = mock.patch.object(ds, "_git", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen

    def spy_blob(self):
        real, seen = ds.filemap_blob, []

        def spy(data, form="sha1"):
            seen.append(bytes(data))
            return real(data, form)
        patcher = mock.patch.object(ds, "filemap_blob", spy)
        patcher.start()
        self.addCleanup(patcher.stop)
        return seen


class Form(StampBase):
    """T1: the hash form."""

    def test_t1_pin_the_blob_hash_equals_git_hash_object_green_at_base(self):
        path = self.put_file("src/app.py", b"hello\nworld \xc3\xa9\x00\r\n")
        data = b"hello\nworld \xc3\xa9\x00\r\n"
        self.assertEqual(ds.filemap_blob(data), git(self.root, "hash-object", path))
        self.assertNotEqual(ds.filemap_blob(data), hashlib.sha1(data).hexdigest(), "the header 'blob <n>\\0' is part of it")

    def test_t1_the_stamp_is_git_hash_object_not_a_bare_hash(self):
        """break: hash without the header."""
        self.need_stamp()
        self.put_file("src/app.py", b"hello\nworld \xc3\xa9\x00\r\n")
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})
        self.assertEqual(len(d["sha"]["src/app.py"][0]), 40)

    def test_t1_a_repo_that_says_sha256_is_hashed_in_sha256(self):
        """break: always sha1."""
        self.need_stamp()
        path = self.put_file("src/app.py", b"abc\n")
        asked = self.object_format("sha256")
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]})
        self.stamp(d)
        want = hashlib.sha256(b"blob 4\0abc\n").hexdigest()
        self.assertEqual(d["sha"]["src/app.py"], [want, seen])
        self.assertTrue(ds.filemap_fresh(want, path), "the reader check reads the form from the length")
        self.assertEqual(asked, [self.root], "asked once, in the cache's newest root")

    def test_t1_a_real_sha256_repo_is_hashed_as_git_hash_object_does(self):
        self.need_stamp()
        root = os.path.join(self.world, "sha256repo")
        os.makedirs(root)
        try:
            git(root, "init", "-q", "--object-format=sha256", "-b", "main")
        except subprocess.CalledProcessError:
            self.skipTest("this git cannot make a sha256 repository")
        path = os.path.join(root, "a.py")
        with open(path, "wb") as f:
            f.write(b"print(1)\n")
        os.utime(path, (time.time() - 100,) * 2)
        want = git(root, "hash-object", path)
        self.assertEqual(len(want), 64)
        seen = time.time()
        d = self.cache({"a.py": [0, 1, seen, None]}, roots={root: seen})
        self.stamp(d)
        self.assertEqual(d["sha"]["a.py"], [want, seen])

    def test_t1_an_answer_that_is_not_sha1_or_sha256_means_sha1(self):
        """The comp_n_8:168 rule: a git that echoes the flag, or says nothing, is sha1."""
        self.need_stamp()
        for answer in ("", "--show-object-format", "sha512", "garbage\n"):
            with self.subTest(answer=answer):
                self.put_file("src/app.py", b"abc\n")
                seen = time.time()
                d = self.cache({"src/app.py": [0, 1, seen, None]})
                patcher = mock.patch.object(ds, "_git", lambda here, *a, _a=answer, _r=ds._git: _a if a[:2] == ("rev-parse", "--show-object-format") else _r(here, *a))
                patcher.start()
                try:
                    self.stamp(d)
                finally:
                    patcher.stop()
                self.assertEqual(d["sha"]["src/app.py"], [hashlib.sha1(b"blob 4\0abc\n").hexdigest(), seen])

    def test_t1_the_format_is_asked_once_per_stamp_call_not_once_per_key(self):
        self.need_stamp()
        asked = self.object_format("sha1")
        seen = time.time()
        d = self.cache({k: [0, 1, seen, None] for k in ("src/app.py", "src/util.py", "lib/mod_a.py")})
        self.stamp(d)
        self.assertEqual(len(asked), 1)
        self.assertEqual(sorted(d["sha"]), ["lib/mod_a.py", "src/app.py", "src/util.py"])


class Stamp(StampBase):
    """T2: which keys are stamped and with what."""

    def test_t2_a_key_with_unsent_touches_and_an_unchanged_file_gets_its_hash_and_e2(self):
        self.need_stamp()
        self.put_file("src/app.py", b"one\n", age=100)
        seen = time.time()
        d = self.cache({"src/app.py": [3, 2, seen, None]})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})
        self.assertEqual(d["paths"]["src/app.py"], [3, 2, seen, None], "the stamp changes nothing but the sha map")

    def test_t2_a_file_modified_after_the_read_gets_a_blank_stamp(self):
        """break: hash by last_seen alone, no mtime check."""
        self.need_stamp()
        self.put_file("src/app.py", b"edited later\n", age=-60)  # mtime a minute after e[2]
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]})
        spy = self.spy_blob()
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": ["", seen]})
        self.assertEqual(spy, [], "the changed bytes were not even hashed")

    def test_t2_gone_keys_keys_already_stamped_for_that_read_and_pulled_only_keys_are_untouched(self):
        """break: no unsent check, no gone check, no stored-time check."""
        self.need_stamp()
        for rel in ("src/app.py", "src/util.py", "lib/mod_a.py", "lib/mod_b.py"):
            self.put_file(rel, b"v\n" + rel.encode())
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, seen - 10],  # gone
                        "src/util.py": [0, 1, seen, None],  # stored time equals e[2]
                        "lib/mod_a.py": [4, 0, seen, None],  # nothing unsent: pulled only
                        "lib/mod_b.py": [0, 1, seen, None]},  # stored time is older: restamped
                       sha={"src/util.py": ["d" * 40, seen], "lib/mod_b.py": ["e" * 40, seen - 500]})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/util.py": ["d" * 40, seen], "lib/mod_b.py": [self.want("lib/mod_b.py"), seen]})

    def test_t2_a_denied_path_and_a_symlink_are_never_hashed(self):
        self.need_stamp()
        self.put_file("secrets/api_key.txt", b"SECRET-BYTES\n")
        outside = os.path.join(self.world, "outside.txt")
        with open(outside, "wb") as f:
            f.write(b"OUTSIDE-BYTES\n")
        os.symlink(outside, os.path.join(self.root, "src/link.py"))
        os.symlink("app.py", os.path.join(self.root, "src/inner_link.py"))
        spy = self.spy_blob()
        seen = time.time()
        d = self.cache({"secrets/api_key.txt": [0, 1, seen, None], "src/link.py": [0, 1, seen, None],
                        "src/inner_link.py": [0, 1, seen, None]})
        self.stamp(d)
        self.assertEqual(d["sha"], {k: ["", seen] for k in ("secrets/api_key.txt", "src/link.py", "src/inner_link.py")})
        self.assertEqual(spy, [], "no byte of a denied file or a link target was hashed")
        self.assertNotIn("SECRET", json.dumps(d))

    def test_t2_a_file_over_4_mb_is_blank_and_one_of_exactly_4_mb_is_hashed(self):
        self.need_stamp()
        limit = ds.FM_BLOB_MAX
        self.put_file("src/app.py", b"a" * (limit + 1))
        self.put_file("src/util.py", b"b" * limit)
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None], "src/util.py": [0, 1, seen, None]})
        self.stamp(d)
        self.assertEqual(d["sha"]["src/app.py"], ["", seen])
        self.assertEqual(d["sha"]["src/util.py"], [self.want("src/util.py"), seen])

    def test_t2_keys_not_in_paths_are_dropped_a_malformed_map_is_replaced_a_missing_or_denied_file_is_blank(self):
        self.need_stamp()
        self.put_file("src/app.py", b"p\n")
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None], "src/vanished.py": [0, 1, seen, None]},
                       sha={"old/other.py": ["f" * 40, 1], "src/app.py": ["a" * 40, seen - 5]})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen], "src/vanished.py": ["", seen]})
        for bad in ("junk", [1], None, 7):
            with self.subTest(bad=bad):
                d = self.cache({"src/app.py": [0, 1, seen, None]}, sha=bad)
                self.stamp(d)
                self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})

    def test_t2_one_odd_key_does_not_stop_the_others(self):
        self.need_stamp()
        self.put_file("src/app.py", b"BOOM\n")
        self.put_file("src/util.py", b"fine\n")
        real = ds.filemap_blob

        def blob(data, form="sha1"):
            if data == b"BOOM\n":
                raise RuntimeError("odd")
            return real(data, form)
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None], "src/odd.py": [0, "many", "never", None],
                        "src/util.py": [0, 1, seen, None]})
        with mock.patch.object(ds, "filemap_blob", blob):
            self.stamp(d)
        self.assertEqual(d["sha"]["src/util.py"], [self.want("src/util.py"), seen])
        for k in ("src/app.py", "src/odd.py"):
            self.assertFalse(HEX.fullmatch((d["sha"].get(k) or [""])[0] or ""), f"{k} holds a hash it should not")

    def test_t2_a_cache_whose_roots_are_all_gone_stamps_blank_and_raises_nothing(self):
        self.need_stamp()
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]}, roots={os.path.join(self.world, "no-such-clone"): seen})
        self.stamp(d)
        self.assertEqual(d.get("sha"), {"src/app.py": ["", seen]})


class Prune(P.PullBase):
    """T4: prune_own reads state rows of 5 elements (the 5th is the sha) and of the old 4."""

    def own(self):
        return ds.filemap_box_id()

    def test_t4_own_rows_of_five_elements_are_pruned_and_another_boxs_never(self):
        """break: len(v) == 4 left in place, so own rows were never pruned."""
        own, now = self.own(), time.time()
        self.plant_state({"o1": ["old/removed.py", own, 1, now, "a" * 40], "o2": ["src/app.py", own, 1, now, ""],
                          "t1": ["old/theirs.py", P.BOX_B, 1, now, "b" * 64]})
        self.ls_tree("x.py\0")
        self.prune(self.cache({"src/app.py": [0, 0, now, None]}))
        self.assertEqual(self.srv.deleted_keys(), [f"acme/proj|old/removed.py|{own}"])

    def test_t4_pin_old_rows_of_four_elements_are_pruned_the_same_green_at_base(self):
        own, now = self.own(), time.time()
        self.plant_state({"o1": ["old/removed.py", own, 1, now], "o2": ["src/app.py", own, 1, now],
                          "t1": ["old/theirs.py", P.BOX_B, 1, now]})
        self.ls_tree("x.py\0")
        self.prune(self.cache({"src/app.py": [0, 0, now, None]}))
        self.assertEqual(self.srv.deleted_keys(), [f"acme/proj|old/removed.py|{own}"])

    def test_t4_a_mix_of_four_and_five_element_rows_both_prune(self):
        own, now = self.own(), time.time()
        self.plant_state({"o1": ["old/a.py", own, 1, now], "o2": ["old/b.py", own, 1, now, "c" * 40]})
        self.ls_tree("x.py\0")
        self.prune(self.cache({}))
        self.assertEqual(sorted(self.srv.deleted_keys()), sorted([f"acme/proj|old/a.py|{own}", f"acme/proj|old/b.py|{own}"]))

    def test_t4_the_top_n_trim_works_with_five_element_rows(self):
        own, now = self.own(), time.time()
        rows = {}
        for i, k in enumerate(P.Prune.SCORES):
            rows[f"o{i}"] = [k, own, 1, now, "a" * 40]
            rows[f"t{i}"] = [k, P.BOX_B, 1, now, ""]
        self.plant_state(rows)
        paths = {k: [r, u, now - a * DAY, None] for k, (r, u, a) in P.Prune.SCORES.items()}
        by_score = ["docs/readme.txt", "lib/mod_a.py", "src/app.py", "lib/mod_b.py", "src/util.py"]
        with mock.patch.object(ds, "FILEMAP_SYNC_ROWS", 2, create=True), mock.patch.dict(os.environ, {"DATASTASH_FILEMAP_SYNC_ROWS": "2"}):
            self.prune(self.cache(paths))
        self.assertEqual(sorted(self.srv.deleted_keys()), sorted(f"acme/proj|{k}|{own}" for k in by_score[2:]))


class WorkerBase(P.PullBase):
    """The worker with its fold, prune and gate stubbed; the stamp is recorded, the three sync stages too."""

    def setUp(self):
        super().setUp()
        self.cache_file = ds._fmf_repo_path("acme/proj")
        self.open_gate = True
        self.log = []
        self.boom = set()
        for name, fn in (("_fmw_first", lambda U: {"p": os.path.join(self.root, "src/app.py"), "s": None}),
                         ("_fmw_cache", lambda rec: self.cache_file), ("filemap_fold", lambda U, cache: None),
                         ("filemap_prune", lambda cache: None), ("filemap_sync_gate", self.gate)):
            self.patch(name, fn)
        for stage, name in (("push", "filemap_push"), ("pull", "filemap_pull"), ("prune_own", "filemap_prune_own")):
            self.patch(name, self.stage(stage))
        patcher = mock.patch.object(ds, "filemap_stamp", self.stage("stamp", stamp=True), create=True)  # base has none: no AttributeError
        patcher.start()
        self.addCleanup(patcher.stop)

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
        return (object(), WB) if self.open_gate else None

    def stage(self, name, stamp=False):
        def run(cache_path, d, *rest):
            self.log.append((name, self.locked()))
            self.assertEqual(cache_path, self.cache_file)
            self.assertIsInstance(d["paths"], dict)
            if stamp:
                self.assertEqual(rest, (), "the stamp takes no gate, no call and no workbook")
                d["sha"] = {"marker": ["", 1.0]}
            if name in self.boom:
                raise RuntimeError(name)
        return run

    def plant(self, synced_at, repo="acme/proj", path=None):
        d = self.cache({}, synced_at=synced_at, repo=repo)
        ds.write_private(path or self.cache_file, json.dumps(d))

    def names(self):
        return [n for n, _ in self.log]

    def work(self):
        self.assertEqual(ds.cmd_filemap_work([P.UNIT]), 0)

    def failed(self, stage):
        try:
            with open(os.path.join(ds.STATE, "filemap-stats.json")) as f:
                return (json.load(f).get("failed") or {}).get(stage, 0)
        except (OSError, ValueError):
            return 0


class Worker(WorkerBase):
    """T5."""

    def test_t5_a_due_round_stamps_inside_the_lock_before_push_and_the_stamp_is_saved(self):
        """break: stamp after push."""
        self.plant(None)
        self.work()
        names = self.names()
        self.assertIn("stamp", names, "the worker never called filemap_stamp")
        self.assertLess(names.index("stamp"), names.index("push"))
        self.assertEqual(names, ["gate", "stamp", "push", "pull", "prune_own"])
        self.assertEqual([x for _, x in self.log], [True] * 5, "a step ran outside the cache's lock")
        with open(self.cache_file) as f:
            self.assertEqual(json.load(f).get("sha"), {"marker": ["", 1.0]}, "the stamp was not saved with the round")

    def test_t5_a_stamp_failure_is_counted_and_push_pull_and_prune_own_still_run(self):
        """break: one try for all."""
        self.boom = {"stamp"}
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), ["gate", "stamp", "push", "pull", "prune_own"])
        self.assertEqual((self.failed("stamp"), self.failed("push"), self.failed("sync")), (1, 0, 0))

    def test_t5_a_stamp_failure_and_a_push_failure_are_counted_apart(self):
        self.boom = {"stamp", "push"}
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), ["gate", "stamp", "push", "pull", "prune_own"])
        self.assertEqual((self.failed("stamp"), self.failed("push")), (1, 1))

    def test_t5_the_stamp_needs_no_credential_it_runs_with_the_gate_closed_and_nothing_is_sent(self):
        self.open_gate = False
        self.plant(None)
        self.work()
        self.assertEqual(self.names(), ["gate", "stamp"], "gate closed: stamp, but no push, pull or prune")

    def test_t5_a_round_that_is_not_due_does_not_stamp(self):
        """break: stamp on every run."""
        self.plant(time.time() - 10)
        self.work()
        self.assertEqual(self.names(), [])
        self.plant(time.time() - 601)
        self.work()
        self.assertEqual(self.names(), ["gate", "stamp", "push", "pull", "prune_own"], "a due round after 601 s stamps")

    def test_t5_a_local_or_missing_repo_cache_never_stamps(self):
        for repo in (None, "local/proj"):
            with self.subTest(repo=repo):
                self.log.clear()
                private = os.path.join(ds.STATE, "filemap-private-test.json")
                self.cache_file = private
                self.plant(None, repo=repo, path=private)
                self.work()
                self.assertEqual(self.log, [])


class Hooks(unittest.TestCase):
    """T6: a guard, green at base by design (named so): no hook path hashes a file or runs git."""

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def func(self, text, name):
        a = text.index(f"def {name}(")
        b = text.find("\ndef ", a + 5)
        return text[a:b if b != -1 else len(text)]

    def test_t6_guard_no_hook_path_calls_filemap_stamp_filemap_blob_or_git(self):
        recorder = self.read(os.path.join(PARTS, "comp_a_25.py"))
        kick = self.func(self.read(os.path.join(PARTS, "comp_a_26.py")), "filemap_kick")
        hook = self.func(self.read(SCRIPT), "cmd_agent_tool")
        for label, text in (("comp_a_25 (the recorder)", recorder), ("filemap_kick", kick)):
            for word in ("filemap_stamp", "filemap_blob", "_git(", "git_argv", "subprocess"):
                self.assertNotIn(word, text, f"{label} uses {word}")
        for word in ("filemap_stamp", "filemap_blob"):
            self.assertNotIn(word, hook, f"cmd_agent_tool uses {word}")
        for word in ("filemap_stamp", "filemap_blob"):  # and the part that holds the push: only the worker may reach the stamp
            for part in ("comp_a_25.py", "comp_a_27.py"):
                self.assertNotIn(word, self.read(os.path.join(PARTS, part)), f"{part} uses {word}")


class FullServer(P.Server):
    """The File map tab as x-live keeps it: the pull's GET plus an upsert that adds counts, keeps the later time and writes sha."""

    def http(self, method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
        if method == "POST" and path.split("?", 1)[0] == ds.ROWS_PATH:
            self.calls.append({"method": method, "path": path, "key": key, "body": body, "timeout": timeout})
            return self._upsert(body)
        return super().http(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)

    def _upsert(self, body):
        out = []
        for i, r in enumerate(body["rows"]):
            had = self.rows.get(self.wire(r["key"]))
            cells = had[1]["cells"] if had else {"count": 0, "last_seen": ""}
            when = r["last_seen"]["max"]
            self.put(r["key"], r["path"], r["agent"], cells["count"] + r["count"]["inc"], max(cells["last_seen"], when),
                     repo=r["repo"], sha=r["sha"])
            out.append({"index": i, "outcome": "updated" if had else "inserted", "key": r["key"]})
        return 200, "application/json", json.dumps({"workbook_id": WB, "row_results": out})


class EndToEnd(P.PullBase):
    """T7: a read file is stamped by the worker, pushed, pulled by another box, and the reader check holds."""

    def setUp(self):
        super().setUp()
        self.srv = FullServer()
        ds.http = self.srv.http
        self.cache_file = ds._fmf_repo_path("acme/proj")
        for name, fn in (("_fmw_first", lambda U: {"p": os.path.join(self.root, "src/app.py"), "s": None}),
                         ("_fmw_cache", lambda rec: self.cache_file), ("filemap_fold", lambda U, cache: None),
                         ("filemap_prune", lambda cache: None), ("filemap_sync_gate", lambda d: (self.call(), WB))):
            patcher = mock.patch.object(ds, name, fn)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_t7_the_pushed_sha_cell_is_git_hash_object_and_another_box_gets_a_fresh_check(self):
        path = os.path.join(self.root, "src/app.py")
        with open(path, "wb") as f:
            f.write(b"print('hello')\n")
        os.utime(path, (time.time() - 100,) * 2)
        want = git(self.root, "hash-object", path)
        seen = time.time()
        ds.write_private(self.cache_file, json.dumps(self.cache({"src/app.py": [0, 1, seen, None]})))
        self.assertEqual(ds.cmd_filemap_work([P.UNIT]), 0)
        cells = [r["cells"] for _, r in self.srv.rows.values() if r["cells"]["path"] == "src/app.py"]
        self.assertEqual(len(cells), 1, "the worker pushed no row for the read file")
        self.assertEqual(cells[0]["sha"], want, "the pushed sha cell is not the blob hash of the file")
        self.assertEqual(cells[0]["count"], 1)
        # another box: a new box id, its own cache and no pull state of the first box
        ds.write_private(os.path.join(ds.STATE, "filemap-box-id"), "b" * 16 + "\n")
        os.replace(self.state_path, os.path.join(self.world, "state-box-a.json"))
        d2 = self.cache({})
        self.pull(d2)
        self.assertEqual(d2["sha"]["src/app.py"][0], want)
        self.assertTrue(ds.filemap_fresh(d2["sha"]["src/app.py"][0], path), "the same bytes must read as fresh")
        with open(path, "ab") as f:
            f.write(b"#")
        self.assertFalse(ds.filemap_fresh(d2["sha"]["src/app.py"][0], path), "one byte changed must read cold")


if __name__ == "__main__":
    unittest.main()
