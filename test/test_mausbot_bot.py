#!/usr/bin/env python3
"""Offline tests for XLI-652 P2: each MausBot bot is its own agent, named after the bot.
folder_key keys a folder in bot mode (new bot_here(folder), a cache over bot_of keyed on bots.json's (path, mtime_ns,
size)) to bot_folder(folder): the bot's set folder (even inside a git repo or inside another bot's folder), else
<data>/workspaces/<botId> for every conversation folder <data>/task-workspaces/<botId>/<threadId>. The first-call
headers (_detached_headers, _folder_headers, FolderCall) add DDS-Folder-Name (FOLDER_NAME_HEADER) = bot_name_header(fk):
the bot's name made a plain agent name, never a reserved or pick word, else "mausbot-bot"; never the bot id. Outside a
bot folder nothing changes. Every temp folder is realpath'd (folder_key realpaths, bot_folder's no-cwd branch joins the
realpath'd data folder), so like is compared with like. No datastash network, no MausBot call.
Run: python3 -I test/test_mausbot_bot.py"""
import builtins
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_plugin as tp  # noqa: E402  (only its harness: its own tests are not run again here)

ds = tp.ds
NOF = "a1a1a1a1-0000-4000-8000-0000000000a1"  # a bot with no folder set
PAR = "b2b2b2b2-0000-4000-8000-0000000000b2"  # a bot whose set folder is a git repo
KID = "b3b3b3b3-0000-4000-8000-0000000000b3"  # a bot whose set folder is inside PAR's
T1 = "f1f1f1f1-0000-4000-8000-0000000000f1"
T2 = "f2f2f2f2-0000-4000-8000-0000000000f2"
SID = "sess-0000-aaaa-bbbb"
NAME_HEAD = "DDS-Folder-Name"


class BotBase(tp.Base):
    def setUp(self):
        super().setUp()
        names = ("computer_cred", "bot_of", "bot_folder", "bot_here", "bot_name_header", "_FOLDER_KEYS")
        keep = {k: getattr(ds, k) for k in names if hasattr(ds, k)}

        def restore():
            for k in names:
                if k in keep:
                    setattr(ds, k, keep[k])
                elif hasattr(ds, k):
                    delattr(ds, k)
        self.addCleanup(restore)
        saved = os.environ.get("OMB_DATA_DIR")
        self.addCleanup(lambda: os.environ.pop("OMB_DATA_DIR", None) if saved is None
                        else os.environ.__setitem__("OMB_DATA_DIR", saved))
        ds._FOLDER_KEYS.clear()
        self.addCleanup(ds._FOLDER_KEYS.clear)
        ds.computer_cred = lambda: True
        self.omb = os.path.realpath(harness.tmpdir(self, prefix="omb-data-"))
        os.environ["OMB_DATA_DIR"] = self.omb
        self.tick = 1_700_000_000_000_000_000

    def write_bots(self, bots):
        """bots.json, with a new mtime_ns each time (a stat-keyed cache always sees the change)."""
        p = os.path.join(self.omb, "bots.json")
        with open(p, "w") as f:
            json.dump(bots, f)
        self.tick += 1_000_000_000
        os.utime(p, ns=(self.tick, self.tick))
        ds._FOLDER_KEYS.clear()  # folder_key's own per-process cache (a new process per change)

    def thread(self, bot, tid):
        p = os.path.join(self.omb, "task-workspaces", bot, tid)
        os.makedirs(p, exist_ok=True)
        return p

    def own(self, bot):
        return os.path.join(self.omb, "workspaces", bot)

    def git_repo(self, prefix):
        p = os.path.realpath(harness.tmpdir(self, prefix=prefix))
        subprocess.run(["git", "init", "-q", p], check=True, capture_output=True)
        return p

    def need(self):
        """The new names exist (red at the base by assertion, never by an AttributeError)."""
        self.assertTrue(callable(getattr(ds, "bot_here", None)), "parts/comp_m.py has no bot_here(folder)")
        self.assertTrue(callable(getattr(ds, "bot_name_header", None)), "parts/comp_h_17.py has no bot_name_header")
        self.assertEqual(getattr(ds, "FOLDER_NAME_HEADER", None), NAME_HEAD, "no FOLDER_NAME_HEADER beside FOLDER_HEADER")

    def heads(self, folder):
        """The three first-call header sets for a call working in folder."""
        return {"_detached_headers": ds._detached_headers(folder),
                "_folder_headers": ds._folder_headers(folder, SID),
                "FolderCall": ds.FolderCall(ds.folder_key(folder)).headers}

    def assert_agent(self, folder, key, name):
        self.assertEqual(ds.folder_key(folder), key, folder)
        for how, h in self.heads(folder).items():
            self.assertEqual(h.get(ds.FOLDER_HEADER), ds.folder_header_value(key), (how, folder))
            self.assertEqual(h.get(NAME_HEAD), name, (how, folder))


class NestedBot(BotBase):
    def test_a_nested_bot_is_its_own_agent_named_after_the_bot_never_its_parents(self):
        """a nested bot is its own agent named after the bot, never its parent's"""
        par = self.git_repo("shop-bot-")
        kid = os.path.join(par, "packer")
        os.makedirs(kid)
        self.write_bots([{"id": PAR, "name": "Shop bot", "threadId": T1, "cwd": par},
                         {"id": KID, "name": "Pack Bot", "threadId": T1, "cwd": kid}])
        self.need()
        self.assert_agent(kid, kid, "pack-bot")
        self.assertNotEqual(ds.folder_key(kid), par)
        self.assert_agent(par, par, "shop-bot")
        # a conversation of the nested bot is the nested bot too
        self.assert_agent(self.thread(KID, T1), kid, "pack-bot")


class BotInGit(BotBase):
    def test_a_bot_inside_a_git_repo_is_the_bots_agent_not_the_repos(self):
        """a bot inside a git repo is the bot's agent, not the repo's"""
        repo = self.git_repo("some-repo-")
        bot = os.path.join(repo, "tools", "helper-bot")
        os.makedirs(bot)
        self.write_bots([{"id": PAR, "name": "Helper bot", "threadId": T1, "cwd": bot}])
        self.need()
        self.assert_agent(bot, bot, "helper-bot")
        self.assertNotEqual(ds.folder_key(bot), repo)
        # the repo itself and its other folders stay the repo's agent, with no bot name
        other = os.path.join(repo, "tools")
        for f in (repo, other):
            self.assertEqual(ds.folder_key(f), repo)
            for how, h in self.heads(f).items():
                self.assertNotIn(NAME_HEAD, h, (how, f))


class TwoThreads(BotBase):
    def test_two_thread_folders_of_one_bot_send_one_dds_folder_the_bots_folder(self):
        """two thread folders of one bot send one DDS-Folder (the bot's folder)"""
        self.write_bots([{"id": NOF, "name": "Helper", "threadId": T1}])
        self.need()
        t1, t2 = self.thread(NOF, T1), self.thread(NOF, T2)
        key = self.own(NOF)
        self.assertEqual(ds.folder_key(t1), key)
        self.assertEqual(ds.folder_key(t2), key)
        for t in (t1, t2):
            h = ds._folder_headers(t, SID)
            self.assertEqual(h.get(ds.FOLDER_HEADER), ds.folder_header_value(key), t)
            self.assertEqual(h.get(NAME_HEAD), "helper", t)
            c = ds.FolderCall(ds.folder_key(t)).headers
            self.assertEqual(c.get(ds.FOLDER_HEADER), ds.folder_header_value(key), t)
            self.assertEqual(c.get(NAME_HEAD), "helper", t)
        self.assertEqual(ds._folder_headers(t1, SID), ds._folder_headers(t2, SID))
        self.assertNotIn(T1, ds.folder_key(t1))  # never keyed by a conversation


class NoUsableName(BotBase):
    def test_a_bot_with_no_usable_name_sends_mausbot_bot_never_its_id(self):
        """a bot with no usable name sends mausbot-bot, never its id"""
        self.write_bots([{"id": NOF, "name": "Helper", "threadId": T1}])
        self.need()
        t1 = self.thread(NOF, T1)
        cases = {"": "mausbot-bot", "!!!": "mausbot-bot", "All": "mausbot-bot", "Person": "mausbot-bot",
                 "pers0n": "mausbot-bot", "a11": "mausbot-bot", "helper-pers0n": "mausbot-bot",
                 "data5tash": "mausbot-bot", "datastash-helper": "helper"}
        for name, want in cases.items():
            self.write_bots([{"id": NOF, "name": name, "threadId": T1}])
            fk = ds.folder_key(t1)
            self.assertEqual(fk, self.own(NOF), name)
            self.assertEqual(ds.bot_name_header(fk), want, name)
            for how, h in self.heads(t1).items():
                self.assertEqual(h.get(NAME_HEAD), want, (how, name))
                self.assertNotIn(NOF, h.get(NAME_HEAD) or "", (how, name))
        # no name field at all is the same as an empty one
        self.write_bots([{"id": NOF, "threadId": T1}])
        self.assertEqual(ds.bot_name_header(ds.folder_key(t1)), "mausbot-bot")


class ReadOncePerChange(BotBase):
    def test_bots_json_is_read_once_per_change(self):
        """bots.json is read once per change"""
        self.write_bots([{"id": NOF, "name": "Helper", "threadId": T1}])
        self.need()
        t1 = self.thread(NOF, T1)
        path = os.path.join(self.omb, "bots.json")
        reads = []
        real_open = builtins.open

        def counting_open(file, *a, **k):
            if isinstance(file, str) and os.path.realpath(file) == path:
                reads.append(file)
            return real_open(file, *a, **k)

        def here_reads(folder):
            del reads[:]
            with mock.patch.object(builtins, "open", counting_open):
                got = ds.bot_here(folder)
            return got, len(reads)

        got, n = here_reads(t1)
        self.assertEqual((got or {}).get("id"), NOF)
        self.assertLessEqual(n, 1)
        for _ in range(4):
            got, n = here_reads(t1)
            self.assertEqual((got or {}).get("id"), NOF)
            self.assertEqual(n, 0, "bots.json read again with no change")
        # a change (new mtime and size) is read once, then cached again
        self.write_bots([{"id": NOF, "name": "Helper two", "threadId": T1}])
        got, n = here_reads(t1)
        self.assertEqual((got or {}).get("name"), "Helper two")
        self.assertEqual(n, 1)
        self.assertEqual(here_reads(t1)[1], 0)
        # same size, new mtime only: still a change
        self.write_bots([{"id": NOF, "name": "Helper six", "threadId": T1}])
        got, n = here_reads(t1)
        self.assertEqual((got or {}).get("name"), "Helper six")
        self.assertEqual(n, 1)
        # the bot gone from bots.json: no bot, and no bots.json at all: None, never an error
        self.write_bots([])
        self.assertIsNone(here_reads(t1)[0])
        os.remove(path)
        got, n = here_reads(t1)
        self.assertIsNone(got)
        self.assertEqual(n, 0)


class OutsideUnchanged(BotBase):
    def test_outside_a_bot_folder_everything_is_unchanged(self):
        """outside a bot folder everything is unchanged"""
        plain = os.path.realpath(harness.tmpdir(self, prefix="plain-folder-"))
        repo = self.git_repo("plain-repo-")
        sub = os.path.join(repo, "src")
        os.makedirs(sub)
        other = os.path.realpath(harness.tmpdir(self, prefix="other-bot-"))
        expect = {plain: plain, repo: repo, sub: repo}

        def check(why):
            ds._FOLDER_KEYS.clear()
            for f, key in expect.items():
                self.assertEqual(ds.folder_key(f), key, (why, f))
                v = ds.folder_header_value(key)
                self.assertEqual(ds._detached_headers(f), {ds.FOLDER_HEADER: v}, (why, f))
                self.assertEqual(ds._folder_headers(f, SID), {ds.FOLDER_HEADER: v, ds.SESSION_HEADER: SID}, (why, f))
                self.assertEqual(ds._folder_headers(f, None), {ds.FOLDER_HEADER: v}, (why, f))
                self.assertEqual(ds.FolderCall(key).headers, {ds.FOLDER_HEADER: v}, (why, f))
                if callable(getattr(ds, "bot_here", None)):
                    self.assertIsNone(ds.bot_here(f), (why, f))
                if callable(getattr(ds, "bot_name_header", None)):
                    self.assertIsNone(ds.bot_name_header(key), (why, f))

        self.assertFalse(os.path.exists(os.path.join(self.omb, "bots.json")))
        check("no bots.json")
        self.write_bots([{"id": PAR, "name": "Other bot", "threadId": T1, "cwd": other},
                         {"id": NOF, "name": "Helper", "threadId": T1}])
        check("a bots.json listing another folder")


if __name__ == "__main__":
    unittest.main()
