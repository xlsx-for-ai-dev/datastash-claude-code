#!/usr/bin/env python3
"""Offline tests for XLI-998 (XLI-401 P9): a MausBot bot added later is set up at the next session start.
After the person's typed /datastash:install set MausBot up once (its install record exists), the SessionStart hook
(cmd_check) of the person's own session, in a folder that is not a bot's, sets up each non-Chief, non-hidden bot that
is not in the install record yet, with exactly the typed install's per-bot writes (its folder's settings entry and the
datastash-only connector entry in its .mcp.json), adds the new paths to the record (every other record key kept), and
puts one line naming those bots in the person's systemMessage. Cheap when nothing changed: a stat key of bots.json is
kept in the plugin's state folder (mausbot-autosetup.json) and bots.json is not read again while it matches. Never
before the typed install, never in a bot's session (its folder, the Chief's or a hidden bot's folder, MausBot's
workspaces or task-workspaces), never a MausBot API call; a bot whose folder does not exist yet is tried again (key not
saved). The typed uninstall takes these bots back with the rest.
No datastash network (faked); the fake MausBot is a real HTTP server on 127.0.0.1 and must get no call at a session
start. Every folder is a made-up temp folder (the fixed launcher's folder too, as in test_mausbot_setup.py).
Run: python3 -I test/test_mausbot_autosetup.py"""
import builtins
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_mausbot_setup as tms  # noqa: E402  (a module: its own test classes are not run again here)

p2, ds = tms.p2, tms.ds
read, raw, head = tms.read, tms.raw, tms.head
BOT_A, BOT_B, BOT_C, BOT_H = tms.BOT_A, tms.BOT_B, tms.BOT_C, tms.BOT_H
BOT_NEWS = "a7a7a7a7-0000-4000-8000-0000000000a7"
BOT_LATE = "b8b8b8b8-0000-4000-8000-0000000000b8"
BOT_BOSS = "c9c9c9c9-0000-4000-8000-0000000000c9"
BOT_SECRET = "dadadada-0000-4000-8000-0000000000da"
BOT_OLD = "ebebebeb-0000-4000-8000-0000000000eb"


class AutoSetup(tms.MausMixin, p2.Base):
    """The person's typed install with the fake MausBot (Shop, Mail, Chief, Hidden bots), then session starts."""

    def setUp(self):
        super().setUp()
        self.maus_setup()
        self.rows = [{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                     {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                     {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                     {"id": BOT_H, "name": "Hidden bot", "cwd": self.bot_h, "hidden": True}]

    def install(self, **change):
        start = len(self.spawned)
        out, _pid = self.slash("/datastash:install", **change)
        with tms.loopback_only():
            self.run_checks(start)
        return out

    def add_bot(self, bid, name, folder=True, **more):
        """A bot added to bots.json now: its own folder (made now, no .claude) unless folder is False. Its folder."""
        row = {"id": bid, "name": name, **more}
        path = None
        if folder:
            path = os.path.realpath(harness.tmpdir(self, prefix="added-bot-"))
            row["cwd"] = path
        self.rows.append(row)
        self.bots(self.rows)
        return path

    def news_bot(self):
        self.news = self.add_bot(BOT_NEWS, "News bot")
        return self.news

    def start(self, folder=None, sid="p1"):
        """The real SessionStart hook (cmd_check) of a session started in folder (default: the person's own folder)."""
        return self.bot_session_start(folder or self.folder, sid=sid)

    @staticmethod
    def said(out):
        return (out or {}).get("systemMessage") or ""

    def new_line(self, names):
        t = getattr(ds, "MAUSBOT_NEW_BOTS_LINE", None)
        self.assertIsNotNone(t, "comp_m.py has no MAUSBOT_NEW_BOTS_LINE")
        return t.format(names=names)

    def no_new_line(self, out, *names):
        said = self.said(out)
        t = getattr(ds, "MAUSBOT_NEW_BOTS_LINE", None)
        if t is not None:
            self.assertNotIn(head(t), said)
        for n in names:
            self.assertNotIn(n, said)

    @staticmethod
    def key_file():
        return os.path.join(ds.STATE, "mausbot-autosetup.json")

    @staticmethod
    def snap(paths):
        return {p: (raw(p), os.stat(p).st_mtime_ns) if os.path.lexists(p) else None for p in paths}

    def bot_files(self, *folders):
        return [f for d in folders for f in (self.settings(d), self.mcp_file(d))]

    def set_up_now(self, folder):
        """folder's bot got its settings entry and the datastash-only .mcp.json, both paths in the record."""
        self.assertTrue(self.has_entry(folder), "no settings entry written at the session start")
        self.assertEqual(self.mcp_servers(folder), {"datastash": self.conn})
        rec = self.record() or {}
        self.assertIn(self.settings(folder), rec.get("files") or {})
        self.assertEqual((rec.get("mcp") or {}).get(self.mcp_file(folder)),
                         {"entry": self.conn, "file_absent": True, "servers_absent": True})

    def nothing_for(self, folder):
        self.assertFalse(os.path.lexists(os.path.join(folder, ".claude")), folder)
        self.assertFalse(os.path.lexists(self.mcp_file(folder)), folder)

    # -- the card's titles word for word
    def test_a_bot_added_after_the_install_is_set_up_at_the_next_session_start(self):
        """a bot added after the install is set up at the next session start"""
        srv = self.mausbot()
        self.install()
        others = self.snap(self.bot_files(self.bot_a, self.bot_b, self.chief))
        news = self.news_bot()
        calls = len(srv.requests)
        out = self.start()
        self.set_up_now(news)
        self.assertIn(self.new_line("News bot"), self.said(out))
        for n in ("Shop bot", "Mail bot", "Chief", "Hidden bot"):
            self.assertNotIn(n, self.said(out))
        self.assertEqual(self.snap(self.bot_files(self.bot_a, self.bot_b, self.chief)), others)
        self.assertEqual(len(srv.requests), calls, "a session start called MausBot")
        self.assertEqual(srv.patches(), [])
        self.nothing_for(self.bot_h)

    def test_a_session_start_with_no_new_bot_writes_nothing(self):
        """a session start with no new bot writes nothing"""
        self.mausbot()
        self.install()
        news = self.news_bot()
        self.start()
        self.set_up_now(news)
        self.assertTrue(os.path.isfile(self.key_file()), "no bots.json key saved in mausbot-autosetup.json")
        paths = [ds.mausbot_record_path(), self.key_file()] + self.bot_files(news, self.bot_a, self.bot_b, self.chief)
        before = self.snap(paths)
        real_open, opened = builtins.open, []

        def counting(file, *a, **k):
            if isinstance(file, (str, bytes, os.PathLike)) and os.path.basename(os.fsdecode(file)) == "bots.json":
                opened.append(file)
            return real_open(file, *a, **k)
        # XLI-653's bridge kick reads bots.json for a folder agent on its own (not this card's): held still here
        with mock.patch("builtins.open", counting), mock.patch.object(ds, "mausbot_bridge_kick", lambda here: None):
            out = self.start(sid="p2")
        self.assertEqual(self.snap(paths), before)
        self.assertEqual(opened, [], "bots.json read although its key did not change")
        self.no_new_line(out, "News bot")

    def test_no_setup_runs_before_the_persons_typed_install(self):
        """no setup runs before the person's typed install"""
        srv = self.mausbot()
        news = self.news_bot()
        out = self.start()
        self.nothing_for(news)
        for folder in (self.bot_b, self.chief):
            self.nothing_for(folder)
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        self.assertIsNone(self.record())
        self.assertFalse(os.path.lexists(self.key_file()))
        self.no_new_line(out, "News bot")
        self.assertEqual(srv.requests, [])
        # then the typed install (News bot with it), and a newer bot: the next session start sets that one up
        self.install()
        late = self.add_bot(BOT_LATE, "Late bot")
        out = self.start(sid="p2")
        self.set_up_now(late)
        self.assertIn(self.new_line("Late bot"), self.said(out))
        self.assertNotIn("News bot", self.said(out))

    def test_a_bot_session_start_never_runs_the_setup(self):
        """a bot session start never runs the setup"""
        self.mausbot()
        self.install()
        news = self.news_bot()
        for i, folder in enumerate((self.bot_a, self.chief, self.bot_h, self.thread(BOT_C, "t-chief"),
                                    self.thread(BOT_A, "t-shop"))):  # t-shop: XLI-1055 gives it its own entry only
            out = self.start(folder, sid=f"b{i}")
            self.nothing_for(news)
            self.assertFalse(os.path.lexists(self.key_file()), folder)
            rec = self.record()
            self.assertNotIn(self.settings(news), rec.get("files") or {}, folder)
            self.assertNotIn(self.mcp_file(news), rec.get("mcp") or {}, folder)
            self.no_new_line(out, "News bot")
        self.nothing_for(self.bot_h)
        out = self.start(sid="p1")
        self.set_up_now(news)
        self.assertIn(self.new_line("News bot"), self.said(out))

    def test_uninstall_takes_back_a_bot_set_up_at_session_start(self):
        """uninstall takes back a bot set up at session start"""
        self.mausbot()
        self.install()
        news = self.news_bot()
        self.start()
        self.set_up_now(news)
        lines, _steps, run = self.uninstall()
        self.assertEqual(run["state"], "done")
        self.assertNotIn(tms.NO_ANSWER, lines)
        self.assertEqual(read(self.settings(news)), {})  # the file stays; only what was written goes
        self.assertFalse(os.path.lexists(self.mcp_file(news)))
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))
        self.assertIsNone(self.record())

    # -- extra
    def test_a_new_bot_whose_folder_appears_later_is_set_up_at_a_later_session_start(self):
        """a new bot whose folder appears later is set up at a later session start (XLI-1065: a set folder that is
        missing; a bot with no folder set has its folder made now)"""
        self.mausbot()
        self.install()
        news_ok = self.news_bot()  # proves the session start ran
        late = os.path.join(os.path.realpath(harness.tmpdir(self, prefix="late-parent-")), "late-bot")
        self.add_bot(BOT_LATE, "Late bot", folder=False, cwd=late)  # its set folder: not made yet
        out = self.start()
        self.set_up_now(news_ok)
        self.assertFalse(os.path.lexists(late))  # a set folder that is missing is never made
        self.assertNotIn("Late bot", self.said(out))
        self.assertFalse(os.path.lexists(self.key_file()), "key saved although a new bot's folder is missing")
        bots_json = os.path.join(self.omb, "bots.json")
        st = os.stat(bots_json)
        os.mkdir(late)  # the person makes it later
        out = self.start(sid="p2")
        self.assertEqual((os.stat(bots_json).st_mtime_ns, os.stat(bots_json).st_size), (st.st_mtime_ns, st.st_size))
        self.set_up_now(late)
        self.assertIn(self.new_line("Late bot"), self.said(out))
        self.assertTrue(os.path.isfile(self.key_file()))

    def test_a_no_folder_bot_added_after_the_install_is_set_up_at_the_next_session_start(self):
        """a no-folder bot added after the install is set up at the next session start"""
        self.mausbot()
        self.install()
        self.add_bot(BOT_LATE, "Late bot", folder=False)  # no folder set: MausBot's workspaces/<id>, not made yet
        room = os.path.join(os.path.realpath(self.omb), "workspaces", BOT_LATE)
        out = self.start()
        self.assertTrue(os.path.isdir(room), "the no-folder bot's MausBot folder was not made at the session start")
        self.assertEqual(tms.mode_of(room), 0o700)
        self.set_up_now(room)
        self.assertIn(self.new_line("Late bot"), self.said(out))
        self.assertTrue(os.path.isfile(self.key_file()), "no bots.json key saved after the no-folder bot was set up")

    def test_a_chief_or_hidden_bot_added_later_gets_nothing(self):
        """a Chief or hidden bot added later gets nothing"""
        self.mausbot()
        self.install()
        chief = self.snap(self.bot_files(self.chief))
        boss = self.add_bot(BOT_BOSS, "Boss bot", chief=True)
        secret = self.add_bot(BOT_SECRET, "Secret bot", hidden=True)
        news = self.news_bot()  # proves the session start ran
        out = self.start()
        self.set_up_now(news)
        for folder in (boss, secret):
            self.nothing_for(folder)
            self.assertNotIn(self.settings(folder), self.record().get("files") or {})
        for n in ("Boss bot", "Secret bot", "Chief"):
            self.assertNotIn(n, self.said(out))
        self.assertEqual(self.snap(self.bot_files(self.chief)), chief)

    def test_the_session_start_setup_keeps_the_install_records_other_keys(self):
        """the session start setup keeps the install record's other keys"""
        srv = self.mausbot()
        self.install()
        old = self.add_bot(BOT_OLD, "Old bot")  # set up by an older install: its settings entry only
        os.makedirs(os.path.join(old, ".claude"))
        with open(self.settings(old), "w") as f:
            json.dump({"enabledPlugins": {tms.ENTRY: True}}, f)
        acct = os.path.realpath(harness.tmpdir(self, prefix="made-up-account-"))
        rec = self.record()
        rec["files"][self.settings(old)] = {"plugins_absent": True}
        rec["switch_ours"] = True
        rec["accounts"] = {acct: {"plugin": True, "marketplace": False, "name": "Work"}}
        ds.write_private(ds.mausbot_record_path(), json.dumps(rec))
        news = self.news_bot()
        out = self.start()
        self.set_up_now(news)
        now = self.record()
        self.assertIs(now.get("switch_ours"), True)
        self.assertEqual(now.get("accounts"), rec["accounts"])
        for path, info in rec["files"].items():
            self.assertEqual(now["files"].get(path), info, path)
        for path, info in rec["mcp"].items():
            self.assertEqual(now["mcp"].get(path), info, path)
        self.assertEqual(sorted(now["files"]), sorted(list(rec["files"]) + [self.settings(news)]))
        self.assertEqual(sorted(now["mcp"]), sorted(list(rec["mcp"]) + [self.mcp_file(news)]))
        self.assertFalse(os.path.lexists(self.mcp_file(old)))
        self.assertIn(self.new_line("News bot"), self.said(out))
        self.assertNotIn("Old bot", self.said(out))
        self.assertEqual(srv.patches(), [])


if __name__ == "__main__":
    unittest.main()
