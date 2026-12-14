#!/usr/bin/env python3
"""Offline tests for XLI-652 P1: MausBot bot folders found on the current MausBot (openmausbot 0.1.206).
A bot with no folder set runs each conversation in its own folder, <data>/task-workspaces/<botId>/<threadId> (0.1.206:
index.js:16276-16277 ensureTaskWorkspaceWithSkills, then pinTaskCwd chunk-MOXL2LOG.js:582 `bot.cwd??fallbackCwd`;
chunk-FSZFEBS4.js:389 ensureTaskWorkspace). New `bot_of(folder)` finds the bot from that folder (and from the bot's own
folder) and skips the Chief and hidden bots; new `bot_folder(folder)` is the bot's one folder: realpath(bots.json cwd)
when set, else <data>/workspaces/<botId>, whether or not it exists. mausbot_bot and the bridge are unchanged: they never
call bot_of. MausBot's bot record (bots.json, a JSON array): id, name, cwd, threadId, `hidden` (archived) and
`chiefOfStaff` (the Chief; MOVE_BOT_PARTS, 0.1.206 chunk-OEBLUEUN.js:1092; a real 0.1.194 bots.json has the Chief as
chiefOfStaff:true with no cwd). No datastash network, no MausBot call. Run: python3 -I test/test_mausbot_folder.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_plugin as tp  # noqa: E402  (only its harness: its own tests are not run again here)

ds = tp.ds
WID = "0b0b0b0b-1111-4222-8333-444444444444"
NOF = "a1a1a1a1-0000-4000-8000-0000000000a1"  # a bot with no folder set
SET = "b2b2b2b2-0000-4000-8000-0000000000b2"  # a bot with its own folder set
HID = "d4d4d4d4-0000-4000-8000-0000000000d4"  # a hidden bot with its own folder set
HID2 = "e5e5e5e5-0000-4000-8000-0000000000e5"  # a hidden bot with no folder set
CHIEF = "c0c0c0c0-0000-4000-8000-0000000000c0"  # the Chief as MausBot writes it (chiefOfStaff, no cwd)
CHIEF2 = "c1c1c1c1-0000-4000-8000-0000000000c1"  # a Chief as the plugin's own fixtures write it (chief, a set folder)
T1 = "f1f1f1f1-0000-4000-8000-0000000000f1"
T2 = "f2f2f2f2-0000-4000-8000-0000000000f2"


class Stop(Exception):
    """Ends the bridge's poll loop at its wake call (the bridge test only)."""


class FolderBase(tp.Base):
    def setUp(self):
        super().setUp()
        names = ("computer_cred", "WAKE_MIN_SECONDS", "spawn_detached", "mausbot_bot", "bot_of", "bot_folder",
                 "_bridge_stale", "_bridge_stop_why", "_bot_process_live", "_state_workbook", "load_state",
                 "fetch_page", "apply_page", "ab_off_until", "mausbot_wake", "announce_ids", "_take_bridge_lock",
                 "box_gone", "_lock_held")
        keep = {k: getattr(ds, k) for k in names if hasattr(ds, k)}

        def restore():
            for k in names:
                if k in keep:
                    setattr(ds, k, keep[k])
                elif hasattr(ds, k):
                    delattr(ds, k)
        self.addCleanup(restore)
        envs = ("OMB_DATA_DIR", "OPENMAUSBOT_URL", "OMB_PORT", "OPENMAUSBOT_TOKEN")
        saved_env = {k: os.environ.get(k) for k in envs}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved_env.items()])
        for k in envs:
            os.environ.pop(k, None)
        ds.computer_cred = lambda: True
        self.omb = os.path.realpath(harness.tmpdir(self, prefix="omb-data-"))
        self.set_folder = os.path.realpath(harness.tmpdir(self, prefix="shop-bot-"))
        self.hid_folder = os.path.realpath(harness.tmpdir(self, prefix="old-bot-"))
        self.chief2_folder = os.path.realpath(harness.tmpdir(self, prefix="chief-bot-"))
        self.write_bots([
            {"id": CHIEF, "name": "Chief", "chiefOfStaff": True, "hidden": False, "threadId": T1},
            {"id": CHIEF2, "name": "Chief two", "chief": True, "threadId": T1, "cwd": self.chief2_folder},
            {"id": NOF, "name": "Helper", "threadId": T1},
            {"id": SET, "name": "Shop bot", "threadId": T1, "cwd": self.set_folder},
            {"id": HID, "name": "Old bot", "hidden": True, "threadId": T1, "cwd": self.hid_folder},
            {"id": HID2, "name": "Old helper", "hidden": True, "threadId": T1},
        ])
        os.environ["OMB_DATA_DIR"] = self.omb

    def write_bots(self, bots):
        with open(os.path.join(self.omb, "bots.json"), "w") as f:
            json.dump(bots, f)

    def thread(self, bot, tid, make=True):
        """MausBot's conversation folder for bot's thread tid (made, as ensureTaskWorkspace makes it)."""
        p = os.path.join(self.omb, "task-workspaces", bot, tid)
        if make:
            os.makedirs(p, exist_ok=True)
        return p

    def own(self, bot):
        """MausBot's default folder for a bot with no folder set (not made: bot_folder names it whether or not)."""
        return os.path.join(self.omb, "workspaces", bot)

    def need(self):
        """bot_of and bot_folder exist (red at the base by assertion, never by an AttributeError)."""
        self.assertTrue(callable(getattr(ds, "bot_of", None)), "parts/comp_m.py has no bot_of(folder)")
        self.assertTrue(callable(getattr(ds, "bot_folder", None)), "parts/comp_m.py has no bot_folder(folder)")

    def bot_id(self, folder):
        got = ds.bot_of(folder)
        if got is None:
            return None
        self.assertIsInstance(got, dict, folder)
        return got.get("id")


class FoundFromConversation(FolderBase):
    def test_a_bot_with_no_folder_set_is_found_from_its_conversation_folder(self):
        """a bot with no folder set is found from its conversation folder"""
        self.need()
        t1 = self.thread(NOF, T1)
        self.assertEqual(self.bot_id(t1), NOF)
        self.assertEqual(ds.bot_of(t1).get("name"), "Helper")
        self.assertEqual(ds.bot_folder(t1), self.own(NOF))
        self.assertFalse(os.path.exists(self.own(NOF)))  # named whether or not it exists; nothing is made
        # the bot's own default folder is the same bot and the same key
        os.makedirs(self.own(NOF))
        self.assertEqual(self.bot_id(self.own(NOF)), NOF)
        self.assertEqual(ds.bot_folder(self.own(NOF)), self.own(NOF))
        # a bot with its folder set: its folder, and a conversation folder of it, key to that folder
        self.assertEqual(self.bot_id(self.set_folder), SET)
        self.assertEqual(ds.bot_folder(self.set_folder), self.set_folder)
        self.assertEqual(self.bot_id(self.thread(SET, T2)), SET)
        self.assertEqual(ds.bot_folder(self.thread(SET, T2)), self.set_folder)
        # only exactly <data>/task-workspaces/<a bot in bots.json>/<thread>
        os.makedirs(os.path.join(t1, "sub"))
        unknown = self.thread("9a9a9a9a-0000-4000-8000-0000000000aa", T1)
        for other in (os.path.join(self.omb, "task-workspaces", NOF), os.path.join(t1, "sub"), unknown,
                      os.path.join(self.omb, "task-workspaces"), self.omb,
                      os.path.realpath(harness.tmpdir(self, prefix="plain-folder-"))):
            self.assertIsNone(ds.bot_of(other), other)
            self.assertIsNone(ds.bot_folder(other), other)


class TwoConversations(FolderBase):
    def test_two_conversations_of_one_bot_give_the_same_bot(self):
        """two conversations of one bot give the same bot"""
        self.need()
        t1, t2 = self.thread(NOF, T1), self.thread(NOF, T2)
        self.assertEqual(self.bot_id(t1), NOF)
        self.assertEqual(self.bot_id(t2), NOF)
        self.assertEqual(ds.bot_folder(t1), ds.bot_folder(t2))
        self.assertEqual(ds.bot_folder(t1), self.own(NOF))
        self.assertNotIn(T1, ds.bot_folder(t1))  # never keyed by a conversation
        s1, s2 = self.thread(SET, T1), self.thread(SET, T2)
        self.assertEqual(ds.bot_folder(s1), ds.bot_folder(s2))
        self.assertEqual(ds.bot_folder(s1), self.set_folder)


class DeletedThread(FolderBase):
    def test_deleting_a_thread_folder_does_not_change_the_bots_agent(self):
        """deleting a thread folder does not change the bot's agent"""
        self.need()
        t1, t2 = self.thread(NOF, T1), self.thread(NOF, T2)
        key = ds.bot_folder(t1)
        self.assertEqual(key, self.own(NOF))
        os.rmdir(t1)  # MausBot deletes a conversation and its folder
        self.assertFalse(os.path.exists(t1))
        self.assertEqual(self.bot_id(t2), NOF)
        self.assertEqual(ds.bot_folder(t2), key)
        self.assertEqual(self.bot_id(t1), NOF)  # a session still pinned to the gone folder: the same bot
        self.assertEqual(ds.bot_folder(t1), key)
        os.rmdir(t2)  # every conversation gone: a new one keys to the same agent
        self.assertEqual(ds.bot_folder(self.thread(NOF, "f3f3f3f3-0000-4000-8000-0000000000f3")), key)


class ChiefAndHidden(FolderBase):
    def test_the_chief_bot_and_hidden_bots_are_never_bot_mode(self):
        """the Chief bot and hidden bots are never bot mode"""
        self.need()
        os.makedirs(self.own(CHIEF))
        never = {
            "the Chief's own folder (chiefOfStaff, as MausBot writes it)": self.own(CHIEF),
            "a Chief conversation (chiefOfStaff)": self.thread(CHIEF, T1),
            "a Chief with a set folder (chief)": self.chief2_folder,
            "a conversation of that Chief (chief)": self.thread(CHIEF2, T1),
            "a hidden bot's set folder": self.hid_folder,
            "a hidden bot's conversation": self.thread(HID, T1),
            "a hidden bot's conversation (no folder set)": self.thread(HID2, T1),
            "a hidden bot's own default folder": self.own(HID2),
        }
        for why, folder in never.items():
            self.assertIsNone(ds.bot_of(folder), why)
            self.assertIsNone(ds.bot_folder(folder), why)
        # hidden:false and chiefOfStaff:false are ordinary bots
        self.write_bots([{"id": NOF, "name": "Helper", "hidden": False, "chiefOfStaff": False, "threadId": T1}])
        self.assertEqual(self.bot_id(self.thread(NOF, T1)), NOF)
        self.assertEqual(ds.bot_folder(self.thread(NOF, T1)), self.own(NOF))


class BrokenBotsJson(FolderBase):
    def test_a_missing_or_broken_bots_json_is_not_bot_mode(self):
        """a missing or broken bots.json is not bot mode"""
        self.need()
        t1 = self.thread(NOF, T1)
        own = self.own(NOF)
        path = os.path.join(self.omb, "bots.json")
        cases = {
            "not JSON": "{not json",
            "empty": "",
            "an object, not a list": json.dumps({"bots": [{"id": NOF, "name": "Helper"}]}),
            "a list of non-records": json.dumps([NOF, 1, None, [NOF]]),
            "a bad bot id": json.dumps([{"id": "../" + NOF, "name": "Helper"}, {"id": 7, "name": "Seven"}]),
            "no id": json.dumps([{"name": "Helper", "threadId": T1}]),
        }
        for why, text in cases.items():
            with open(path, "w") as f:
                f.write(text)
            for folder in (t1, own, self.set_folder):
                self.assertIsNone(ds.bot_of(folder), f"{why}: {folder}")
                self.assertIsNone(ds.bot_folder(folder), f"{why}: {folder}")
        os.remove(path)
        self.assertIsNone(ds.bot_of(t1), "no bots.json")
        self.assertIsNone(ds.bot_folder(t1), "no bots.json")
        os.makedirs(path)  # unreadable: a folder where the file should be
        self.assertIsNone(ds.bot_of(t1), "bots.json is a folder")
        self.assertIsNone(ds.bot_folder(t1), "bots.json is a folder")
        os.environ["OMB_DATA_DIR"] = os.path.join(self.omb, "no-such-folder")
        self.assertIsNone(ds.bot_of(t1), "no MausBot data folder")
        self.assertIsNone(ds.bot_folder(t1), "no MausBot data folder")
        for bad in (None, "", 7):
            self.assertIsNone(ds.bot_of(bad), repr(bad))
            self.assertIsNone(ds.bot_folder(bad), repr(bad))


class BridgeUnchanged(FolderBase):
    def count(self):
        """mausbot_bot counted (it still answers as today); bot_of, when it exists, counted too."""
        self.calls = {"mausbot_bot": 0, "bot_of": 0}
        real_mb = ds.mausbot_bot

        def mb(folder):
            self.calls["mausbot_bot"] += 1
            return real_mb(folder)
        ds.mausbot_bot = mb
        real_bo = getattr(ds, "bot_of", None)
        if callable(real_bo):
            def bo(folder):
                self.calls["bot_of"] += 1
                return real_bo(folder)
            ds.bot_of = bo

    def test_the_bridges_answers_are_unchanged_for_a_thread_folder_and_a_hidden_bot(self):
        """the bridge's answers are unchanged for a thread folder and a hidden bot"""
        thread = self.thread(NOF, T1)
        hidden = self.hid_folder
        self.count()
        ds._bridge_stale = lambda: None
        ds.box_gone = lambda: False
        ds._lock_held = lambda path: False

        # comp_m :74 mausbot_bridge_kick: no bridge for a thread folder; a hidden bot's set folder gets one, as today
        spawned = []
        ds.spawn_detached = lambda argv, cwd, env=None: spawned.append(argv)
        before = self.calls["mausbot_bot"]
        self.assertFalse(ds.mausbot_bridge_kick(thread))
        self.assertEqual(spawned, [])
        self.assertTrue(ds.mausbot_bridge_kick(hidden))
        self.assertEqual(len(spawned), 1)
        self.assertEqual(spawned[0][-2:], ["mausbot-bridge", hidden])
        self.assertGreaterEqual(self.calls["mausbot_bot"] - before, 2, "mausbot_bridge_kick asks mausbot_bot")

        # comp_m :185 _bridge_stop_why: a thread folder's bot is "gone"; a hidden bot's is not
        before = self.calls["mausbot_bot"]
        self.assertEqual(ds._bridge_stop_why(thread), "the bot is gone from MausBot")
        self.assertIsNone(ds._bridge_stop_why(hidden))
        self.assertEqual(self.calls["mausbot_bot"] - before, 2, "_bridge_stop_why asks mausbot_bot")

        # comp_m :567 cmd_mausbot_bridge: 0 with no bridge lock for a thread folder; a hidden bot's goes on, as today
        locks = []
        ds._take_bridge_lock = lambda s, bot: locks.append(bot["id"])
        before = self.calls["mausbot_bot"]
        self.assertEqual(ds.cmd_mausbot_bridge([thread]), 0)
        self.assertEqual(locks, [])
        self.assertEqual(ds.cmd_mausbot_bridge([hidden]), 0)
        self.assertEqual(locks, [HID])
        self.assertEqual(self.calls["mausbot_bot"] - before, 2, "cmd_mausbot_bridge asks mausbot_bot")

        # comp_m :646 _bridge_hold's wake re-check: a thread folder wakes nothing; a hidden bot is woken, as today
        ds._bridge_stop_why = lambda folder: None
        ds._bot_process_live = lambda fk: False
        ds._state_workbook = lambda s: WID
        ds.load_state = lambda agent: {"cursor": None, "new": ["7"], "announced": [], "from": {}, "last_wake": 0}
        ds.fetch_page = lambda *a, **k: ([], None, False)
        ds.apply_page = lambda *a, **k: None
        ds.ab_off_until = lambda *a, **k: None
        ds.announce_ids = lambda *a, **k: None
        ds.WAKE_MIN_SECONDS = 0
        woke = []

        def wake(s, bot):
            woke.append(bot["id"])
            raise Stop()
        ds.mausbot_wake = wake
        before = self.calls["mausbot_bot"]
        agent = dict(ds.computer_agent(thread), workbook_id=WID)
        self.assertFalse(ds._bridge_hold(agent, thread, ds.folder_key(thread)))
        self.assertEqual(woke, [])
        agent = dict(ds.computer_agent(hidden), workbook_id=WID)
        with self.assertRaises(Stop):
            ds._bridge_hold(agent, hidden, ds.folder_key(hidden))
        self.assertEqual(woke, [HID])
        self.assertEqual(self.calls["mausbot_bot"] - before, 2, "_bridge_hold's re-check asks mausbot_bot")

        # XLI-652 ruling 6: in P2 folder_key asks bot_here (so bot_of) on any folder, so bot_of's count is not pinned;
        # the four callers' answers and their mausbot_bot asks above are
        self.assertTrue(callable(getattr(ds, "bot_of", None)), "parts/comp_m.py has no bot_of(folder)")


if __name__ == "__main__":
    unittest.main()
