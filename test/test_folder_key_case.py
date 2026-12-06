#!/usr/bin/env python3
"""Offline tests for XLI-714: on a Mac, a NEW folder is keyed in the letter case stored on disk.
- Mac folder-key letter case: two cases of one new folder give one key (the disk's case), also after its record is
  written; a git repo typed in two cases gives one key.
- A folder whose key already has a record on this computer (agent state, listener lock, log or folder identity) keeps
  that key with no disk work; a record that cannot be checked (an error other than not found) counts as seen.
- A case-sensitive volume keeps the exact typed name; a folder that cannot be listed, a walk that is not the same
  folder, and a path under /Volumes/ keep today's key.
- Linux is unchanged: the key is os.path.realpath of the typed folder, with no disk work.
The Mac is faked on Linux (sys.platform, os.listdir, os.path.isdir, os.path.samefile); no network, a throwaway HOME and
config folder (test/harness.py).
Run: python3 -I test/test_folder_key_case.py"""
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds, TMP  # noqa: E402  (the same harness and plugin copy)
import harness  # noqa: E402

# The fake Mac disk (case-insensitive, case-preserving): each folder's entries as stored.
DISK = {"/": ["Users", "Volumes", "private"], "/Users": ["Me"], "/Users/Me": ["MyProj", "notes.txt"],
        "/Users/Me/MyProj": ["Src", ".git"], "/Users/Me/MyProj/Src": [], "/Volumes": ["Data"],
        "/Volumes/Data": ["Proj"], "/Volumes/Data/Proj": []}
FOLD = {k.casefold(): k for k in DISK}
DISK_CASE = "/Users/Me/MyProj"


def slug(key):
    return "c-" + hashlib.sha256(key.encode()).hexdigest()[:16]


class FakeMac:
    def __init__(self):
        self.listed = []
        self.isdirs = []

    def listdir(self, p):
        self.listed.append(p)
        if p not in DISK:  # the walk only lists names it read from the parent: exact case
            raise FileNotFoundError(p)
        return list(DISK[p])

    def isdir(self, p):
        self.isdirs.append(p)
        return p.casefold() in FOLD

    def samefile(self, a, b):
        if a.casefold() not in FOLD or b.casefold() not in FOLD:
            raise FileNotFoundError(a)
        return a.casefold() == b.casefold()


class FolderKeyCase(unittest.TestCase):
    def setUp(self):
        ds._FOLDER_KEYS.clear()
        self.addCleanup(ds._FOLDER_KEYS.clear)
        state = harness.tmpdir(self, prefix="fk-state-", dir=TMP)
        for name, val in (("STATE", state), ("_git", lambda here, *a: "")):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
            setattr(ds, name, val)
        self.mac = FakeMac()
        self.platform = "darwin"
        for target, fake in ((os, "listdir"), (os.path, "isdir"), (os.path, "samefile")):
            p = mock.patch.object(target, fake, getattr(self.mac, fake))
            p.start()
            self.addCleanup(p.stop)

    def key(self, typed):
        with mock.patch.object(sys, "platform", self.platform):
            return ds.folder_key(typed)

    def write_record(self, key, kind="agent-{}.json"):
        with open(os.path.join(ds.STATE, kind.format(slug(key))), "w") as f:
            json.dump({}, f)

    # Red first (fail before XLI-714).
    def test_two_cases_of_a_new_folder_give_one_key(self):
        """Mac folder-key letter case: two cases of one new folder give one key"""
        first = self.key("/users/me/myproj")
        self.assertEqual(first, DISK_CASE)
        self.write_record(first)  # the new agent's record is written under the key it was given
        ds._FOLDER_KEYS.clear()
        self.assertEqual(self.key("/USERS/ME/MYPROJ"), DISK_CASE)
        self.assertEqual(self.key(DISK_CASE), DISK_CASE)

    def test_git_repo_in_two_cases_gives_one_key(self):
        """a git repo typed in two cases gives one key"""
        def git(here, *args):  # git answers the common dir in the typed case
            return here[:len(DISK_CASE)] + "/.git" if here.casefold().startswith(DISK_CASE.casefold()) else ""
        ds._git = git
        self.assertEqual(self.key("/users/me/myproj/src"), DISK_CASE)
        ds._FOLDER_KEYS.clear()
        self.assertEqual(self.key("/Users/ME/MyProj/SRC"), DISK_CASE)

    # Guards (pass before and after).
    def test_existing_record_keeps_its_key(self):
        """a folder whose key already has an agent record here keeps that key, even in a different case from the disk"""
        typed = "/users/me/myproj"
        for kind in ("agent-{}.json", "agent-{}.listener.lock", "agent-{}.log", "folder-identity-{}.json"):
            with self.subTest(kind=kind):
                ds._FOLDER_KEYS.clear()
                self.write_record(typed, kind)
                self.assertEqual(self.key(typed), typed)
                self.assertEqual(self.mac.listed, [])
                os.replace(os.path.join(ds.STATE, kind.format(slug(typed))),
                           os.path.join(harness.tmpdir(self, dir=TMP), "moved"))

    def test_record_that_cannot_be_checked_keeps_todays_key(self):
        """a record check that fails with an error other than not found keeps today's key"""
        real_lstat = os.lstat

        def lstat(p, *a, **kw):
            if isinstance(p, str) and p.startswith(ds.STATE + os.sep):
                raise PermissionError(p)
            return real_lstat(p, *a, **kw)
        with mock.patch.object(os, "lstat", lstat):
            self.assertEqual(self.key("/users/me/myproj"), "/users/me/myproj")
        self.assertEqual(self.mac.listed, [])

    def test_case_sensitive_volume_keeps_typed_name(self):
        """a case-sensitive volume keeps the exact typed name"""
        DISK["/Users/Me"].append("myproj")
        self.addCleanup(DISK["/Users/Me"].remove, "myproj")
        DISK["/Users/Me/myproj"] = []
        self.addCleanup(DISK.pop, "/Users/Me/myproj")
        self.mac.isdir = lambda p: p in DISK
        with mock.patch.object(os.path, "isdir", self.mac.isdir), \
                mock.patch.object(os.path, "samefile", lambda a, b: a == b):
            self.assertEqual(self.key("/Users/Me/myproj"), "/Users/Me/myproj")

    def test_unlistable_folder_keeps_todays_key(self):
        """a folder that cannot be listed keeps today's key"""
        def listdir(p):
            raise PermissionError(p)
        with mock.patch.object(os, "listdir", listdir):
            self.assertEqual(self.key("/users/me/myproj"), "/users/me/myproj")

    def test_walk_not_same_folder_keeps_todays_key(self):
        """a walked path that is not the same folder keeps today's key"""
        with mock.patch.object(os.path, "samefile", lambda a, b: False):
            self.assertEqual(self.key("/users/me/myproj"), "/users/me/myproj")

    def test_volumes_path_is_not_walked(self):
        """a path under /Volumes/ keeps today's key with no listdir"""
        self.assertEqual(self.key("/volumes/data/proj"), "/volumes/data/proj")
        self.assertEqual(self.key("/Volumes/data/proj"), "/Volumes/data/proj")
        self.assertEqual(self.mac.listed, [])

    def test_linux_unchanged(self):
        """Linux is unchanged: two keys and no disk work"""
        self.platform = "linux"
        a, b = "/users/me/myproj", "/Users/Me/MyProj"
        self.assertEqual(self.key(a), os.path.realpath(a))
        self.assertEqual(self.key(b), os.path.realpath(b))
        self.assertNotEqual(self.key(a), self.key(b))
        self.assertEqual((self.mac.listed, self.mac.isdirs), ([], []))


if __name__ == "__main__":
    unittest.main(verbosity=2)
