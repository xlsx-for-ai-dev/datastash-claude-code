#!/usr/bin/env python3
"""Offline tests for XLI-932b2 (the file map's fold, local caches and prune): functions only, called by nobody yet (the worker
of card h calls them). The recorder's journal (b1r) is folded into a cache per repo (keys relative to the repo root) and a
private cache per start folder (absolute keys); a daily prune marks vanished keys gone, lets a renamed file take over the old
count, and drops gone keys after 30 days. Paths only. Nothing is printed or sent.
The interface these tests pin (plan v3 D2, v2 D2.2-D2.5; the card table D2.4 has no source after b1r and is NOT tested):
- ds.filemap_fold(U, cache): U = the journal's unit ("r-" or "p-" + 20 hex); cache = the PATH of the cache file the unit's
  journal belongs to (STATE/filemap-repo-<sha256(repo_id)[:20]>.json, or STATE/filemap-private-<slug>.json). The fold renames
  STATE/filemap-journal-<U>.jsonl to <that>.folding-<time_ns>, applies each line, saves the cache with write_private
  (0600, temp + rename), records "last_fold" (that file's name), then deletes the .folding file. A line is applied only when
  comp_a_25's _fm_ok(path, the path's own folder) holds now; any other line is dropped unread into any cache. A "local/" repo
  goes to the private cache. A leftover .folding named in last_fold is deleted unread; any other leftover is folded first.
- ds.filemap_prune(cache): the same cache path; marks a key missing under every recorded root with gone_at (once), lets a
  new key of the same basename in the same repo, first seen within 7 days after gone_at, take the old count (the old key
  goes), drops keys gone for over 30 days. Prune is called here directly (the 24 h schedule is the worker's).
- Cache file (v2 D2.3): {"v": 1, "repo", "roots": {root: last_used}, "paths": {key: [remote_count, unsent, last_seen,
  gone_at]}, "synced_at", "pruned_at", "last_fold", "send_as"}; count = remote_count + unsent; times are epoch seconds
  (the journal's "t"); "send_as" = the start folder S of the newest folded line's session.
- Private slug (E4): computer_agent(S)["slug"] on a computer sign-in (ds.computer_cred()), else agent_for(S)["slug"], else
  "folder-" + sha256(S)[:12], S = _start_rec(sid)["folder"].
- ds._fp_repo(root) names the repo (patched here: fake remotes); the repo id of a clone and of its worktree is the same.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli932_fold.py"""
import contextlib
import hashlib
import io
import json
import os
import stat
import sys
import time
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, WB  # noqa: E402  (the same harness, plugin copy and fixtures)

NEW_NAMES = ("filemap_fold", "filemap_prune")
DAY = 86400


def unit_repo(root):
    return "r-" + hashlib.sha256(root.encode()).hexdigest()[:20]


def unit_plain(folder):
    return "p-" + hashlib.sha256(folder.encode()).hexdigest()[:20]


def repo_cache(repo_id):
    return os.path.join(ds.STATE, "filemap-repo-" + hashlib.sha256(repo_id.encode()).hexdigest()[:20] + ".json")


def private_cache(slug):
    return os.path.join(ds.STATE, f"filemap-private-{slug}.json")


def write(path, text="placeholder\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def load(path):
    with open(path) as f:
        return json.load(f)


def count(entry):
    return entry[0] + entry[1]


class FoldBase(Base):
    def setUp(self):
        for name in NEW_NAMES:  # red at base by assertion, never by AttributeError (first, so no state is set up to leak)
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        super().setUp()
        self.world = os.path.realpath(harness.tmpdir(self, prefix="fold-"))
        self.remotes = {}
        self.fp_calls = []
        self.sent = []

        def fake_fp_repo(top):
            self.fp_calls.append(top)
            return self.remotes.get(top, "local/" + os.path.basename(top.rstrip(os.sep)))

        def fake_api(*a, **k):
            self.sent.append(("api_json", a))
            return {}

        def fake_mcp(*a, **k):
            self.sent.append(("mcp_tool", a))
            return {}
        for name, fn in (("_fp_repo", fake_fp_repo), ("api_json", fake_api), ("mcp_tool", fake_mcp)):
            patcher = mock.patch.object(ds, name, fn)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.calls[:] = []  # the harness's own setUp calls are not the fold's

    # --- a world to fold ---
    def repo(self, name, remote=None, worktree=False, main=None):
        root = os.path.join(self.world, name)
        os.makedirs(root)
        if worktree:
            write(os.path.join(root, ".git"), f"gitdir: {main}/.git/worktrees/{name}\n")  # .git is a file in a worktree
        else:
            os.makedirs(os.path.join(root, ".git"))
        if remote:
            self.remotes[root] = remote
        return root

    def mk(self, root, rel, text="x = 1\n"):
        return write(os.path.join(root, rel), text)

    def start(self, sid, name):
        """A session sid that started in a folder of this world (the recorder's start record)."""
        from computer_fixture import session_in  # here: computer_fixture imports this file
        folder = os.path.join(self.world, name)
        os.makedirs(folder, exist_ok=True)
        session_in(ds, folder, sid, case=self)
        self.assertEqual(ds._start_rec(sid)["folder"], folder)
        return folder

    def plant(self, unit, paths, sid="sess1", t=None, kind="r", name=None):
        """Journal lines in the recorder's shape, appended to the unit's journal (or to the file name given)."""
        t = time.time() if t is None else t
        text = "".join(json.dumps({"t": t, "a": "", "p": p, "k": kind, "s": sid}, separators=(",", ":")) + "\n" for p in paths)
        fd = os.open(os.path.join(ds.STATE, name or f"filemap-journal-{unit}.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, text.encode())
        finally:
            os.close(fd)

    # --- the functions, with "nothing printed, nothing sent" checked on every call ---
    def quiet(self, fn, *a):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            fn(*a)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""), "the fold printed something")
        self.assertEqual((self.calls, self.sent), ([], []), "the fold sent something")

    def fold(self, unit, cache):
        self.quiet(ds.filemap_fold, unit, cache)
        return load(cache) if os.path.exists(cache) else None

    def prune(self, cache):
        self.quiet(ds.filemap_prune, cache)
        return load(cache)

    # --- what is on disk ---
    def state_files(self, prefix="filemap-"):
        return sorted(n for n in os.listdir(ds.STATE) if n.startswith(prefix))

    def caches(self, kind):
        return [n for n in self.state_files(f"filemap-{kind}-") if n.endswith(".json")]

    def journals_left(self):
        return [n for n in self.state_files("filemap-journal-")]

    def filemap_text(self):
        out = ""
        for n in self.state_files():
            try:
                with open(os.path.join(ds.STATE, n), errors="replace") as f:
                    out += f.read()
            except OSError:
                pass
        return out

    def shift(self, cache, key, field, days):
        """Set a cache entry's time back by days (the test's stand-in for waiting)."""
        data = load(cache)
        e = data["paths"][key]
        self.assertIsInstance(e[field], (int, float), "times in the cache are epoch seconds")
        e[field] -= days * DAY
        write(cache, json.dumps(data))


class Fold(FoldBase):
    """T1, T10: one repo, one cache, relative keys, whatever the checkout."""

    def test_t1_a_worktree_and_a_clone_of_one_remote_fold_into_one_repo_cache_with_relative_keys(self):
        clone = self.repo("clone", "acme/app")
        tree = self.repo("tree", "acme/app", worktree=True, main=clone)
        a = self.mk(clone, "src/app.py")
        r = self.mk(clone, "README.md")
        b = self.mk(tree, "src/app.py")
        x = self.mk(tree, "lib/x.py")
        self.plant(unit_repo(clone), [a, a, r])
        self.plant(unit_repo(tree), [b, x])
        cache = repo_cache("acme/app")
        self.fold(unit_repo(clone), cache)
        data = self.fold(unit_repo(tree), cache)
        self.assertEqual(self.caches("repo"), [os.path.basename(cache)], "one repo cache, not one per root")
        self.assertEqual(sorted(data["paths"]), ["README.md", "lib/x.py", "src/app.py"])
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {"src/app.py": 3, "README.md": 1, "lib/x.py": 1})
        self.assertEqual(data["repo"], "acme/app")
        self.assertEqual(sorted(data["roots"]), sorted([clone, tree]))
        self.assertFalse(any(k.startswith("/") or self.world in k for k in data["paths"]), "keys are relative to the root")
        self.assertEqual(self.caches("private"), [])

    def test_t10_a_worktree_root_and_its_main_checkout_fold_into_one_repo_cache_file(self):
        main = self.repo("main", "acme/app")
        tree = self.repo("main-wt", "acme/app", worktree=True, main=main)
        self.plant(unit_repo(main), [self.mk(main, "src/a.py")])
        self.plant(unit_repo(tree), [self.mk(tree, "src/a.py"), self.mk(tree, "src/b.py")])
        cache = repo_cache("acme/app")
        self.fold(unit_repo(tree), cache)
        data = self.fold(unit_repo(main), cache)
        self.assertEqual(self.caches("repo"), [os.path.basename(cache)])
        self.assertEqual(sorted(data["roots"]), sorted([main, tree]))
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {"src/a.py": 2, "src/b.py": 1})

    def test_the_key_of_a_symlinked_file_is_the_path_as_named(self):
        """E1: the root is found again from the path as named; the key is relative to that root."""
        root = self.repo("proj", "acme/proj")
        self.mk(root, "src/app.py")
        link = os.path.join(root, "src", "link.py")
        os.symlink("app.py", link)
        self.plant(unit_repo(root), [link])
        data = self.fold(unit_repo(root), repo_cache("acme/proj"))
        self.assertEqual(sorted(data["paths"]), ["src/link.py"])

    def test_the_journal_is_gone_after_a_fold_and_a_second_fold_counts_nothing_twice(self):
        root = self.repo("proj", "acme/proj")
        p = self.mk(root, "src/app.py")
        self.plant(unit_repo(root), [p, p])
        cache = repo_cache("acme/proj")
        data = self.fold(unit_repo(root), cache)
        self.assertEqual(count(data["paths"]["src/app.py"]), 2)
        self.assertEqual(self.journals_left(), [], "no journal and no .folding file is left")
        self.plant(unit_repo(root), [p])
        data = self.fold(unit_repo(root), cache)
        self.assertEqual(count(data["paths"]["src/app.py"]), 3)
        self.assertEqual(self.journals_left(), [])


class Private(FoldBase):
    """T2 and the private slug (E4)."""

    def test_t2_a_local_repo_goes_to_the_private_cache(self):
        root = self.repo("scratch")  # no remote: _fp_repo says "local/scratch"
        p = self.mk(root, "src/note.py")
        self.plant(unit_repo(root), [p, p])
        slug = ds.agent_for(self.folder)["slug"]  # sess1 started in self.folder, which has the agent web-app
        cache = private_cache(slug)
        data = self.fold(unit_repo(root), cache)
        self.assertEqual(self.caches("repo"), [], "a local/ repo never makes a repo cache")
        self.assertEqual(self.caches("private"), [os.path.basename(cache)])
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {p: 2}, "private keys are absolute")

    def test_a_non_repo_path_is_folded_into_the_private_cache_with_an_absolute_key(self):
        plain = os.path.join(self.world, "plain")
        p = self.mk(plain, "notes.txt", "plain\n")
        unit = unit_plain(self.folder)
        self.plant(unit, [p])
        cache = private_cache(ds.agent_for(self.folder)["slug"])
        data = self.fold(unit, cache)
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {p: 1})
        self.assertEqual(self.caches("repo"), [])

    def _slug_case(self, folder, expect):
        p = self.mk(os.path.join(self.world, "plain"), "n.txt", "plain\n")
        self.plant(unit_plain(folder), [p], sid="sessS")
        cache = private_cache(expect)
        data = self.fold(unit_plain(folder), cache)
        self.assertEqual(self.caches("private"), [os.path.basename(cache)])
        self.assertEqual(list(data["paths"]), [p])

    def test_the_private_slug_on_a_computer_sign_in_is_the_folder_agents(self):
        folder = self.start("sessS", "startC")
        with mock.patch.object(ds, "computer_cred", lambda: True):
            self._slug_case(folder, ds.computer_agent(folder)["slug"])

    def test_the_private_slug_is_the_agents_without_a_computer_sign_in(self):
        self.assertFalse(ds.computer_cred())
        self.assertEqual(ds.agent_for(self.folder)["slug"], "web-app")
        p = self.mk(os.path.join(self.world, "plain"), "n.txt", "plain\n")
        self.plant(unit_plain(self.folder), [p], sid="sess1")
        self.fold(unit_plain(self.folder), private_cache("web-app"))
        self.assertEqual(self.caches("private"), ["filemap-private-web-app.json"])

    def test_the_private_slug_falls_back_to_folder_and_a_hash(self):
        folder = self.start("sessS", "startD")
        self.assertFalse(ds.computer_cred())
        self.assertIsNone(ds.agent_for(folder))
        self._slug_case(folder, "folder-" + hashlib.sha256(folder.encode()).hexdigest()[:12])

    def test_send_as_is_the_start_folder_of_the_newest_folded_line(self):
        root = self.repo("proj", "acme/proj")
        p = self.mk(root, "src/app.py")
        fa, fb = self.start("sessA", "startA"), self.start("sessB", "startB")
        now = time.time()
        unit = unit_repo(root)
        self.plant(unit, [p], sid="sessA", t=now - 200)
        self.plant(unit, [p], sid="sessA", t=now - 100)
        self.plant(unit, [p], sid="sessB", t=now - 10)
        cache = repo_cache("acme/proj")
        self.assertEqual(self.fold(unit, cache)["send_as"], fb)
        self.plant(unit, [p], sid="sessA", t=now - 5)
        self.assertEqual(self.fold(unit, cache)["send_as"], fa)


class Denied(FoldBase):
    """T3 (E2): a line is folded only if the full recorder check holds now, on the path as named, every symlink hop and the
    final path; a line that fails is dropped from the journal unread into any cache."""

    def setUp(self):
        super().setUp()
        self.root = self.repo("proj", "acme/proj")
        self.ok = self.mk(self.root, "src/ok.py")
        self.cache = repo_cache("acme/proj")

    def folded(self, *lines):
        """Fold the control line and these lines; the control must be folded (so 'nothing folded' cannot be a dead fold)."""
        self.plant(unit_repo(self.root), [self.ok, *lines])
        data = self.fold(unit_repo(self.root), self.cache)
        self.assertEqual(list(data["paths"]), ["src/ok.py"], "only the plain control file is folded")
        self.assertEqual(self.journals_left(), [], "the denied lines are dropped, not kept")
        return data

    def never_stored(self, *markers):
        text = self.filemap_text()
        for m in markers:
            self.assertNotIn(m, text, f"{m} reached a filemap file")

    def test_t3_a_secret_name_planted_in_a_journal_is_not_folded(self):
        env = self.mk(self.root, ".env", "A=1\n")
        npmrc = self.mk(self.root, ".npmrc", "x\n")
        key = self.mk(self.root, "config/id_ed25519", "k\n")
        self.folded(env, npmrc, key)
        self.never_stored(".env", ".npmrc", "id_ed25519")

    def test_t3_a_symlink_to_a_secret_is_not_folded(self):
        real = self.mk(self.world, "real/.netrc", "machine x\n")  # plain link name, secret final name
        link = os.path.join(self.root, "cfg.txt")
        os.symlink(real, link)
        self.folded(link)
        self.never_stored("cfg.txt", ".netrc")

    def test_t3_a_secret_middle_hop_is_not_folded(self):
        """proj/a -> world/mid/.ssh (a link) -> world/sshreal (a real dir, plain name): only the middle hop is secret."""
        self.mk(self.world, "sshreal/config", "Host x\n")
        os.makedirs(os.path.join(self.world, "mid"))
        os.symlink(os.path.join(self.world, "sshreal"), os.path.join(self.world, "mid", ".ssh"))
        os.symlink(os.path.join(self.world, "mid", ".ssh"), os.path.join(self.root, "a"))
        planted = os.path.join(self.root, "a", "config")
        self.assertTrue(os.path.isfile(planted))
        self.folded(planted)
        self.never_stored("a/config", "sshreal", ".ssh")

    def test_t3_a_link_that_no_longer_resolves_is_not_folded(self):
        link = os.path.join(self.root, "gone.txt")
        os.symlink(os.path.join(self.world, "nowhere"), link)
        self.folded(link)
        self.never_stored("gone.txt")

    def test_t3_the_secret_lines_are_dropped_even_when_only_secrets_were_planted(self):
        env = self.mk(self.root, ".env", "A=1\n")
        self.plant(unit_repo(self.root), [env])
        data = self.fold(unit_repo(self.root), self.cache)
        self.assertEqual(data["paths"] if data else {}, {})
        self.assertEqual(self.journals_left(), [])
        self.never_stored(".env")


class Prune(FoldBase):
    """T4 and the daily prune (v2 D2.5): gone marks, the 7-day take-over, the 30-day drop."""

    def setUp(self):
        super().setUp()
        self.root = self.repo("proj", "acme/proj")
        self.cache = repo_cache("acme/proj")
        self.unit = unit_repo(self.root)

    def touched(self, rel, times=1):
        p = self.mk(self.root, rel)
        self.plant(self.unit, [p] * times)
        return self.fold(self.unit, self.cache)

    def move(self, old, new):
        os.makedirs(os.path.dirname(os.path.join(self.root, new)), exist_ok=True)
        os.replace(os.path.join(self.root, old), os.path.join(self.root, new))  # a rename: the old key is now missing

    def test_a_key_that_is_present_is_not_marked_gone(self):
        self.touched("src/a.py", 2)
        data = self.prune(self.cache)
        self.assertFalse(data["paths"]["src/a.py"][3])
        self.assertEqual(count(data["paths"]["src/a.py"]), 2)

    def test_a_key_missing_under_every_root_is_marked_gone_once_and_kept(self):
        self.touched("src/a.py", 2)
        self.move("src/a.py", "elsewhere/other.py")
        e = self.prune(self.cache)["paths"]["src/a.py"]
        self.assertIsInstance(e[3], (int, float))
        self.assertLess(abs(time.time() - e[3]), 300)
        first = e[3]
        time.sleep(0.01)
        e = self.prune(self.cache)["paths"]["src/a.py"]
        self.assertEqual(e[3], first, "gone_at is set once")
        self.assertEqual(count(e), 2)

    def test_a_key_present_under_one_of_two_roots_is_not_gone(self):
        other = self.repo("proj2", "acme/proj")
        unit2 = unit_repo(other)
        self.plant(self.unit, [self.mk(self.root, "src/a.py")])
        self.plant(unit2, [self.mk(other, "src/a.py")])
        self.fold(self.unit, self.cache)
        self.fold(unit2, self.cache)
        self.move("src/a.py", "moved/a.py")  # gone under the first root, still there under the second
        data = self.prune(self.cache)
        self.assertEqual(sorted(data["roots"]), sorted([self.root, other]))
        self.assertFalse(data["paths"]["src/a.py"][3])

    def test_t4_a_rename_within_seven_days_takes_over_the_old_count(self):
        self.touched("old/util.py", 3)
        self.move("old/util.py", "new/util.py")
        self.assertTrue(self.prune(self.cache)["paths"]["old/util.py"][3])
        self.touched("new/util.py", 1)
        data = self.prune(self.cache)
        self.assertEqual(sorted(data["paths"]), ["new/util.py"], "the new location replaces the old key")
        self.assertEqual(count(data["paths"]["new/util.py"]), 4, "3 from the old key and the new touch")
        self.assertFalse(data["paths"]["new/util.py"][3])

    def test_a_same_basename_first_seen_after_seven_days_takes_nothing(self):
        self.touched("old/util.py", 3)
        self.move("old/util.py", "new/util.py")
        self.prune(self.cache)
        self.shift(self.cache, "old/util.py", 3, 8)
        self.touched("new/util.py", 1)
        data = self.prune(self.cache)
        self.assertEqual(count(data["paths"]["new/util.py"]), 1)
        self.assertIn("old/util.py", data["paths"], "gone for 8 days: still kept, never taken over")
        self.assertTrue(data["paths"]["old/util.py"][3])

    def test_a_different_basename_takes_nothing(self):
        self.touched("old/util.py", 3)
        self.move("old/util.py", "new/other.py")
        self.prune(self.cache)
        self.touched("new/other.py", 1)
        data = self.prune(self.cache)
        self.assertEqual(count(data["paths"]["new/other.py"]), 1)
        self.assertEqual(count(data["paths"]["old/util.py"]), 3)

    def test_gone_keys_drop_after_thirty_days_and_not_before(self):
        self.touched("src/a.py", 2)
        self.touched("src/b.py", 2)
        self.move("src/a.py", "x/a.py")
        self.move("src/b.py", "x/b.py")
        self.prune(self.cache)
        self.shift(self.cache, "src/a.py", 3, 29)
        self.shift(self.cache, "src/b.py", 3, 31)
        data = self.prune(self.cache)
        self.assertIn("src/a.py", data["paths"], "gone 29 days: kept")
        self.assertNotIn("src/b.py", data["paths"], "gone 31 days: dropped, never counted again")
        self.assertNotIn("src/b.py", self.filemap_text())


class Keep(FoldBase):
    """T5, T8: no cap, and fast."""

    def files(self, root, n):
        paths = []
        for i in range(n):
            paths.append(os.path.join(root, f"d{i // 300}", f"f{i}.txt"))
        for d in sorted({os.path.dirname(p) for p in paths}):
            os.makedirs(d)
        for p in paths:
            with open(p, "w") as f:
                f.write("x\n")
        return paths

    def test_t5_thirty_thousand_keys_are_all_kept(self):
        root = self.repo("big", "acme/big")
        self.plant(unit_repo(root), self.files(root, 30000))
        # The files are real, so the check passes either way; the stub only keeps the run short (the check itself is T3's).
        with mock.patch.object(ds, "_fm_ok", lambda named, cwd: True):
            data = self.fold(unit_repo(root), repo_cache("acme/big"))
        self.assertEqual(len(data["paths"]), 30000)
        self.assertEqual(sum(count(v) for v in data["paths"].values()), 30000)
        self.assertEqual(len(self.prune(repo_cache("acme/big"))["paths"]), 30000, "a prune keeps them too")

    def test_t8_a_fold_of_ten_thousand_lines_takes_under_a_second(self):
        root = self.repo("busy", "acme/busy")
        paths = self.files(root, 200)  # a journal repeats paths: the check (about 1 ms a path) must not be paid per line
        self.plant(unit_repo(root), paths * 50)
        cache = repo_cache("acme/busy")
        t0 = time.perf_counter()
        ds.filemap_fold(unit_repo(root), cache)
        took = time.perf_counter() - t0
        data = load(cache)
        self.assertEqual(sum(count(v) for v in data["paths"].values()), 10000)
        self.assertLess(took, 1.0, f"10,000 lines folded in {took:.2f} s")


class Leftovers(FoldBase):
    """T9: a killed fold leaves a .folding file."""

    def setUp(self):
        super().setUp()
        self.root = self.repo("proj", "acme/proj")
        self.unit = unit_repo(self.root)
        self.cache = repo_cache("acme/proj")
        self.a = self.mk(self.root, "src/a.py")
        self.b = self.mk(self.root, "src/b.py")
        self.c = self.mk(self.root, "src/c.py")

    def test_the_cache_records_the_folded_file_name_and_the_file_is_gone(self):
        self.plant(self.unit, [self.a])
        last = self.fold(self.unit, self.cache)["last_fold"]
        self.assertIsInstance(last, str)
        self.assertTrue(os.path.basename(last).startswith(f"filemap-journal-{self.unit}.folding-"), last)
        self.assertFalse(os.path.exists(os.path.join(ds.STATE, last)))

    def test_t9_a_folding_file_named_in_last_fold_is_deleted_unread(self):
        self.plant(self.unit, [self.a])
        last = self.fold(self.unit, self.cache)["last_fold"]  # killed after the save: this name is back on disk
        leftover = os.path.join(ds.STATE, last)
        self.plant(None, [self.a, self.a], name=os.path.basename(last))
        self.plant(self.unit, [self.b])  # an ordinary journal, so the fold has work
        data = self.fold(self.unit, self.cache)
        self.assertEqual(count(data["paths"]["src/a.py"]), 1, "the leftover was read twice")
        self.assertEqual(count(data["paths"]["src/b.py"]), 1)
        self.assertFalse(os.path.exists(leftover))
        self.assertEqual(self.journals_left(), [])

    def test_t9_any_other_leftover_is_folded_first(self):
        self.plant(None, [self.a, self.a], name=f"filemap-journal-{self.unit}.folding-1")
        self.plant(self.unit, [self.b])
        data = self.fold(self.unit, self.cache)
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {"src/a.py": 2, "src/b.py": 1})
        self.assertEqual(self.journals_left(), [])

    def test_a_leftover_alone_is_folded_when_there_is_no_journal(self):
        self.plant(None, [self.c], name=f"filemap-journal-{self.unit}.folding-7")
        data = self.fold(self.unit, self.cache)
        self.assertEqual({k: count(v) for k, v in data["paths"].items()}, {"src/c.py": 1})
        self.assertEqual(self.journals_left(), [])


class Written(FoldBase):
    """Caches go through write_private; nothing is printed or sent (every call here is checked by quiet())."""

    def test_caches_are_written_by_write_private_mode_600_and_no_half_file_is_left(self):
        root = self.repo("proj", "acme/proj")
        p = self.mk(root, "src/a.py")
        self.plant(unit_repo(root), [p])
        wrote = []
        real = ds.write_private

        def spy(path, text):
            wrote.append(path)
            return real(path, text)
        cache = repo_cache("acme/proj")
        with mock.patch.object(ds, "write_private", spy):
            self.fold(unit_repo(root), cache)
            self.prune(cache)
        self.assertIn(cache, wrote)
        for n in self.state_files():
            if not n.endswith(".lock"):
                mode = stat.S_IMODE(os.stat(os.path.join(ds.STATE, n)).st_mode)
                self.assertEqual(mode, 0o600, f"{n} is {oct(mode)}")
        self.assertEqual([n for n in os.listdir(ds.STATE) if n.endswith(".tmp")], [], "a temp file was left")
        self.assertEqual(load(cache)["paths"].keys(), {"src/a.py"})

    def test_a_cache_is_never_half_written_when_the_save_fails(self):
        root = self.repo("proj", "acme/proj")
        p = self.mk(root, "src/a.py")
        cache = repo_cache("acme/proj")
        self.plant(unit_repo(root), [p])
        self.fold(unit_repo(root), cache)
        before = load(cache)
        self.plant(unit_repo(root), [p])

        def boom(path, text):
            raise OSError("disk full")
        with mock.patch.object(ds, "write_private", boom):
            try:
                self.quiet(ds.filemap_fold, unit_repo(root), cache)
            except OSError:
                pass
        self.assertEqual(load(cache), before, "the last whole cache stands")

    def test_a_fold_prints_nothing_and_sends_nothing_with_every_kind_of_line(self):
        root = self.repo("proj", "acme/proj")
        ok = self.mk(root, "src/a.py")
        env = self.mk(root, ".env", "A=1\n")
        self.plant(unit_repo(root), [ok, env, os.path.join(root, "src", "missing.py")])
        data = self.fold(unit_repo(root), repo_cache("acme/proj"))  # quiet(): stdout, stderr, http, api_json, mcp_tool
        self.assertEqual(list(data["paths"]), ["src/a.py"])
        self.prune(repo_cache("acme/proj"))


class Uninstall(Base):
    """T7: the private cache is on the uninstall table, so removing an agent removes its file and nobody else's."""

    def test_t7_uninstall_removes_filemap_private_slug_json(self):
        self.assertIn("{st}/filemap-private-{s}.json", ds.AGENT_FILES, "the private cache has no AGENT_FILES row")
        ds.save_agent("other", str(uuid.UUID(int=5)), "ldgr_ag_" + "y" * 40, WB, self.folder + "-2")
        mine, theirs = private_cache("web-app"), private_cache("other")
        for p in (mine, theirs):
            ds.write_private(p, json.dumps({"v": 1, "paths": {}}))
        self.assertEqual(ds._fill("{st}/filemap-private-{s}.json", "web-app"), mine)
        self.assertFalse(ds.remove_agent_here("web-app"))  # another agent is left: the box stays
        self.assertFalse(os.path.exists(mine), "the removed agent's private file map is still there")
        self.assertTrue(os.path.exists(theirs), "another agent's private file map went too")


if __name__ == "__main__":
    unittest.main()
