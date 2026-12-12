#!/usr/bin/env python3
"""Offline tests for XLI-942 (the file map's stamp never hashes a file reached through a symlink below the repo root), plan
/home/xpm/x/ops/plans/xli-942-plan.md rev 2. The interface these tests pin (comp_a_29 filemap_stamp, no new name):
- a key whose path under the newest root crosses a symlink at ANY component below the root (a directory in the middle, an alias to a
  directory inside the repo, the file itself) is stored blank, ["", seen], and no byte of what it points at is hashed;
- a failed open or lstat on the way down blanks that one key INSIDE the stamp (stored ["", seen], not dropped by the outer except);
- a key with an empty or "." part is blank; the root itself and everything above it may be a symlink and the file is still hashed;
- the final open carries O_NONBLOCK and O_CLOEXEC; no directory fd is left open.
Red at base by assertion (each test first asserts the plugin has filemap_stamp, then the stamp's value); the green pins are named so.
No network, no key; a throwaway HOME and config folder (test/harness.py).
Run: python3 -I test/test_xli942_symlink.py"""
import os
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_xli936_blob as B  # noqa: E402  (its StampBase: the repo, the stamp helpers; its tests are not re-run here)
from test_status import ds  # noqa: E402

OUT = b"OUTSIDE-BYTES\n"


def fds():
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


class Symlinks(B.StampBase):
    def setUp(self):
        super().setUp()
        self.outside = os.path.join(self.world, "outside")
        os.makedirs(self.outside)
        self.out_blob = ds.filemap_blob(OUT) if callable(getattr(ds, "filemap_blob", None)) else None

    def outside_file(self, rel="m.py", data=OUT):
        path = os.path.join(self.outside, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        os.utime(path, (time.time() - 100,) * 2)
        return path

    def link(self, rel, target):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(target, path)

    def blank_all(self, keys, **kw):
        seen = time.time()
        d = self.cache({k: [0, 1, seen, None] for k in keys}, **kw)
        spy = self.spy_blob()
        self.stamp(d)
        self.assertEqual(d["sha"], {k: ["", seen] for k in keys})
        self.assertEqual(spy, [], "a byte behind a symlink was hashed")
        self.assertNotIn(self.out_blob, str(d["sha"]), "the outside bytes' hash is in the stamp")
        return d

    def test_t1_a_dir_swapped_for_a_symlink_to_an_outside_dir_is_blank(self):
        """break: only the last component checked (= base); break: only islink(f) in the loop."""
        self.need_stamp()
        self.outside_file("m.py")
        self.link("lib2", self.outside)
        self.blank_all(["lib2/m.py"])

    def test_t2_a_symlinked_directory_deeper_down_is_blank(self):
        """break: check only the first component."""
        self.need_stamp()
        self.outside_file("m.py")
        self.put_file("a/real.py")
        self.link("a/b", self.outside)
        self.put_file("d1/d2/real.py")
        self.link("d1/d2/lnk", self.outside)
        self.blank_all(["a/b/m.py", "d1/d2/lnk/m.py"])

    def test_t3_an_alias_to_a_directory_inside_the_repo_is_blank_too(self):
        """fail closed: hashing through an alias would give a path the tracker never read."""
        self.need_stamp()
        self.put_file("src/app.py", b"inside\n")
        self.link("alias", os.path.join(self.root, "src"))
        self.blank_all(["alias/app.py"])

    def test_t4b_pin_the_root_path_itself_a_symlink_is_still_hashed_green_at_base(self):
        """break: O_NOFOLLOW on the root open (rev 1 text) would blank every key of such a repo."""
        self.need_stamp()
        self.put_file("src/app.py", b"ordinary\n")
        alias = os.path.join(self.world, "proj_link")
        os.symlink(self.root, alias)
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]}, roots={alias: seen})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})

    def test_t4_pin_a_root_under_a_symlinked_parent_is_still_hashed_green_at_base(self):
        """break: lstat on the root or above."""
        self.need_stamp()
        self.put_file("src/app.py", b"ordinary\n")
        via = os.path.join(self.world, "via")
        os.symlink(self.world, via)
        root = os.path.join(via, "proj")
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]}, roots={root: seen})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})

    def test_t4c_pin_a_root_that_is_a_symlink_under_a_symlinked_parent_green_at_base(self):
        self.need_stamp()
        self.put_file("src/app.py", b"ordinary\n")
        via = os.path.join(self.world, "via")
        os.symlink(self.world, via)
        alias = os.path.join(self.world, "proj_link")
        os.symlink(os.path.join(via, "proj"), alias)
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]}, roots={alias: seen})
        self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})

    def test_t5_pin_an_ordinary_nested_file_is_hashed_and_a_file_symlink_is_blank_green_at_base(self):
        self.need_stamp()
        self.put_file("a/b/c/deep.py", b"deep\n")
        self.outside_file("f.txt")
        self.link("a/flink.py", os.path.join(self.outside, "f.txt"))
        seen = time.time()
        d = self.cache({"a/b/c/deep.py": [0, 1, seen, None], "a/flink.py": [0, 1, seen, None]})
        self.stamp(d)
        self.assertEqual(d["sha"], {"a/b/c/deep.py": [self.want("a/b/c/deep.py"), seen], "a/flink.py": ["", seen]})

    def test_t6_a_swap_after_the_link_test_is_still_blank_by_the_open_itself(self):
        """The patched lstat says 'not a link' for a dir that is a link; the walk's own no-follow open must still refuse it.
        break: drop the identity or no-follow check (a plain path open after an lstat walk)."""
        self.need_stamp()
        self.outside_file("m.py")
        self.link("lib2", self.outside)
        seen = time.time()
        d = self.cache({"lib2/m.py": [0, 1, seen, None]})
        spy = self.spy_blob()
        with mock.patch.object(os, "lstat", os.stat):
            self.stamp(d)
        self.assertEqual(d["sha"], {"lib2/m.py": ["", seen]})
        self.assertEqual(spy, [])

    def test_t7_pin_an_lstat_failure_raises_nothing_and_the_other_keys_are_still_stamped_green_at_base(self):
        self.need_stamp()
        self.put_file("bad/x.py", b"x\n")
        self.put_file("src/app.py", b"fine\n")
        real = os.lstat

        def lstat(path, *a, **k):
            if "bad" in str(path).split(os.sep):
                raise OSError("boom")
            return real(path, *a, **k)
        seen = time.time()
        d = self.cache({"bad/x.py": [0, 1, seen, None], "src/app.py": [0, 1, seen, None]})
        with mock.patch.object(os, "lstat", lstat):
            self.stamp(d)
        self.assertEqual(d["sha"]["src/app.py"], [self.want("src/app.py"), seen])
        self.assertIn("bad/x.py", d["sha"], "the failed key was dropped, not stored")

    def test_t7_a_failed_open_partway_down_the_walk_stores_the_key_blank_inside_the_stamp(self):
        """The key is stored ['', seen] (not dropped by the loop's outer except), nothing raises, the other keys are stamped."""
        self.need_stamp()
        self.put_file("lib/m.py", b"m\n")
        self.put_file("src/app.py", b"fine\n")
        real = os.open

        def op(path, flags, *a, **k):
            if os.path.basename(str(path)) == "lib" and (k.get("dir_fd") is not None or str(path).startswith(self.root)):
                raise OSError("boom")
            return real(path, flags, *a, **k)
        seen = time.time()
        d = self.cache({"lib/m.py": [0, 1, seen, None], "src/app.py": [0, 1, seen, None]})
        spy = self.spy_blob()
        with mock.patch.object(os, "open", op), mock.patch.object(os, "supports_dir_fd", os.supports_dir_fd | {op}):
            self.stamp(d)
        self.assertEqual(d["sha"], {"lib/m.py": ["", seen], "src/app.py": [self.want("src/app.py"), seen]})
        self.assertEqual(spy, [b"fine\n"])

    def test_t8_a_key_with_an_empty_or_dot_part_is_blank(self):
        """fail closed: the walk never opens the root itself as a file dir."""
        self.need_stamp()
        self.put_file("src/app.py", b"ordinary\n")
        self.blank_all(["src//app.py", "./src/app.py", "src/./app.py"])

    def test_t9_the_final_open_is_nonblocking_and_close_on_exec(self):
        """break: a FIFO swapped in after the isfile check would block the worker on open."""
        self.need_stamp()
        self.put_file("src/app.py", b"ordinary\n")
        real, seen_flags = os.open, []

        def op(path, flags, *a, **k):
            if os.path.basename(str(path)) == "app.py":
                seen_flags.append(flags)
            return real(path, flags, *a, **k)
        seen = time.time()
        d = self.cache({"src/app.py": [0, 1, seen, None]})
        with mock.patch.object(os, "open", op), mock.patch.object(os, "supports_dir_fd", os.supports_dir_fd | {op}):
            self.stamp(d)
        self.assertEqual(d["sha"], {"src/app.py": [self.want("src/app.py"), seen]})
        self.assertEqual(len(seen_flags), 1, "the file was not opened exactly once by name")
        self.assertTrue(seen_flags[0] & getattr(os, "O_NONBLOCK", 0), "no O_NONBLOCK on the final open")
        self.assertTrue(seen_flags[0] & getattr(os, "O_CLOEXEC", 0), "no O_CLOEXEC on the final open")
        self.assertTrue(seen_flags[0] & getattr(os, "O_NOFOLLOW", 0), "no O_NOFOLLOW on the final open")

    def test_t10_pin_no_fd_is_left_open_after_ok_blank_and_failed_keys_green_at_base(self):
        self.need_stamp()
        before = fds()
        if before is None:
            self.skipTest("no /proc/self/fd")
        self.put_file("a/b/c/deep.py", b"deep\n")
        self.outside_file("m.py")
        self.link("lnk", self.outside)
        seen = time.time()
        d = self.cache({"a/b/c/deep.py": [0, 1, seen, None], "lnk/m.py": [0, 1, seen, None], "a/none.py": [0, 1, seen, None]})
        for _ in range(3):
            d["sha"] = {}
            self.stamp(d)
        self.assertEqual(fds(), before, "a file descriptor leaked")


if __name__ == "__main__":
    unittest.main()
