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
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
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

        def no_facts(head):  # XLI-1057: the folder call's host facts aside (test_xli963_6b_facts.py)
            return {k: v for k, v in head.items() if k not in ("DDS-Host", "DDS-OS-User")}

        def check(why):
            ds._FOLDER_KEYS.clear()
            for f, key in expect.items():
                self.assertEqual(ds.folder_key(f), key, (why, f))
                v = ds.folder_header_value(key)
                self.assertEqual(no_facts(ds._detached_headers(f)), {ds.FOLDER_HEADER: v}, (why, f))
                self.assertEqual(no_facts(ds._folder_headers(f, SID)), {ds.FOLDER_HEADER: v, ds.SESSION_HEADER: SID},
                                 (why, f))
                self.assertEqual(no_facts(ds._folder_headers(f, None)), {ds.FOLDER_HEADER: v}, (why, f))
                self.assertEqual(no_facts(ds.FolderCall(key).headers), {ds.FOLDER_HEADER: v}, (why, f))
                if callable(getattr(ds, "bot_here", None)):
                    self.assertIsNone(ds.bot_here(f), (why, f))
                if callable(getattr(ds, "bot_name_header", None)):
                    self.assertIsNone(ds.bot_name_header(key), (why, f))

        self.assertFalse(os.path.exists(os.path.join(self.omb, "bots.json")))
        check("no bots.json")
        self.write_bots([{"id": PAR, "name": "Other bot", "threadId": T1, "cwd": other},
                         {"id": NOF, "name": "Helper", "threadId": T1}])
        check("a bots.json listing another folder")


# --- XLI-652 P3: a status every turn in a bot. In a bot folder (bot_here), the prompt hook gives the folder agent one
# STATUS_REMINDER_BOT line per prompt (bot_status_line, comp_l_4), with the same gates as cmd_status_send (consent,
# the status door, private) and folder_agent_here's (no main or dds-main-marked session); never on top of a due
# STATUS_REMINDER, and never outside a bot.

BOT_SID = "sess-bot-0000-1111"  # long enough to be dds-main-marked (DDS_SESSION_RE)
PRIV_ID = "d4d4d4d4-0000-4000-8000-0000000000d4"


class BotStatusBase(BotBase):
    run_hook = tp.SignInHint.run_hook  # test_plugin's hook runner (hook_input faked, stdout read as JSON)

    def setUp(self):
        super().setUp()
        env = dict(os.environ, CLAUDE_CODE_SESSION_ID=BOT_SID)
        self.addCleanup(lambda e=dict(os.environ): (os.environ.clear(), os.environ.update(e)))
        from computer_fixture import on_computer  # here: it imports test_status, which sets its own folders
        os.environ.clear()
        os.environ.update(env)
        self.fa = on_computer(self, name="helper", wb="wb1", drop_keyed="tester", mod=ds)
        os.environ.clear()
        os.environ.update(env)
        ds.resolve = self.saved["resolve"]
        for k in ("http", "spawn_detached"):
            self.saved.setdefault(k, getattr(ds, k))
        self.posts, self.spawned = [], []

        def http(method, path, key=None, body=None, **kw):
            if method == "POST":
                self.posts.append((path, body))
                return {}
            raise ds.urllib.error.URLError("offline test")
        ds.http = http
        ds.spawn_detached = lambda argv, cwd, env=None: self.spawned.append(list(argv))
        self.folder = os.path.realpath(self.folder)
        self.write_bots([{"id": PAR, "name": "Helper", "threadId": T1, "cwd": self.folder}])

    def need_bot_line(self):
        """The new names exist (red at the base by assertion, never by an import or attribute error)."""
        self.assertIsInstance(getattr(ds, "STATUS_REMINDER_BOT", None), str,
                              "parts/comp_l_4.py has no STATUS_REMINDER_BOT")
        self.assertTrue(callable(getattr(ds, "bot_status_line", None)), "parts/comp_l_4.py has no bot_status_line")
        self.assertNotEqual(ds.STATUS_REMINDER_BOT, ds.STATUS_REMINDER)

    def prompt(self, text="go on with the work", sid=BOT_SID):
        """One prompt through the UserPromptSubmit hook: (bot lines, STATUS_REMINDER lines) in what the AI is given."""
        got = self.run_hook(ds.cmd_prompt, {"session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": text,
                                            "cwd": self.folder})
        ctx = ((got or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""
        bot = getattr(ds, "STATUS_REMINDER_BOT", None)
        return (ctx.count(bot) if isinstance(bot, str) else 0), ctx.count(ds.STATUS_REMINDER)

    def status_set(self, doing):
        """The agent answers the line: datastash status-set - with its JSON, then the background sender runs."""
        self.spawned.clear()
        orig = sys.stdin
        sys.stdin = io.StringIO(json.dumps({"doing": doing}))
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                try:
                    rc = ds.cmd_status_set(["-"])
                except SystemExit as e:
                    rc = e.code
        finally:
            sys.stdin = orig
        self.assertEqual(rc, 0, err.getvalue())
        for argv in self.spawned:
            i = argv.index("status-send")
            ds.cmd_status_send(argv[i + 1:i + 3])


class BotStatusEveryTurn(BotStatusBase):
    def test_in_a_bot_folder_the_status_is_sent_at_every_turn_end(self):
        """in a bot folder the status is sent at every turn end"""
        self.need_bot_line()
        self.assertIsNotNone(ds.bot_here(self.folder))
        bots = reminds = 0
        for i in range(4):
            b, r = self.prompt(f"step {i + 1} of the work")
            self.assertEqual((b, r), (1, 0), f"prompt {i + 1}: one bot status line, never also STATUS_REMINDER")
            bots, reminds = bots + b, reminds + r
            self.status_set(f"Turn {i + 1}: did step {i + 1}.")
        self.assertEqual((bots, reminds), (4, 0))
        sent = [b for p, b in self.posts if p == ds.STATUS_PATH]
        self.assertEqual(len(sent), 4, self.posts)
        self.assertEqual([b.get("doing") for b in sent], [f"Turn {i + 1}: did step {i + 1}." for i in range(4)])
        # a turn whose STATUS_REMINDER is due gets that one line only, never the bot line on top
        ds.status_remind_due(BOT_SID, self.fa["slug"])
        self.assertEqual(self.prompt("and the next step"), (0, 1))

    # XLI-1069 (XLI-1066 option A): the bot line names the "doing" field status-set needs, so the first call saves.
    # The approved text, character for character; STATUS_REMINDER (not a bot) stays as it was at 1ef8dba1.
    BOT_LINE_1069 = ("datastash: before you end this turn, update your status: pipe one JSON object with a \"doing\" "
                     "field (two or three plain sentences: what you are doing, why, and where it stands) to "
                     "`datastash status-set -` (for example `datastash status-set - <<'EOF'` with the JSON, then EOF "
                     "on its own line; other fields in the datastash-agent skill). It runs in this session and needs "
                     "no approval. Say nothing about it to the person; then go on with what they asked.")
    REMINDER_AT_BASE = ("datastash: your work changed since your last status, so update it now: pipe one JSON object "
                        "to `datastash status-set -` (for example `datastash status-set - <<'EOF'` with the JSON, then "
                        "EOF on its own line; fields in the datastash-agent skill). It runs in this session and needs "
                        "no approval. Say nothing about it to the person; then go on with what they asked.")

    def test_the_bot_status_line_names_the_doing_field(self):
        """the bot status line names the doing field; the other reminder is unchanged"""
        self.need_bot_line()
        self.assertEqual(ds.STATUS_REMINDER, self.REMINDER_AT_BASE, "STATUS_REMINDER must not change")
        self.assertEqual(ds.STATUS_REMINDER_BOT, self.BOT_LINE_1069, "STATUS_REMINDER_BOT is not the approved text")
        self.assertEqual(self.prompt("step 1 of the work"), (1, 0), "a bot prompt gives the new line once")


class BotStatusNotGiven(BotStatusBase):
    def test_the_status_line_is_not_given_where_it_must_not_be(self):
        """the status line is not given in a folder the person said no to, while datastash has no status door, for a
        private agent, in a main or dds-main-marked session, or outside a bot"""
        self.need_bot_line()
        self.assertEqual(self.prompt(), (1, 0), "control: a bot folder gets the line")
        me = ds.this_session({"session_id": BOT_SID})

        def no_line(why, undo):
            self.assertEqual(self.prompt()[0], 0, why)
            here = os.path.realpath(ds.session_here({"session_id": BOT_SID}))
            in_bot = ds.bot_here(here) is not None
            self.assertIsNone(ds.bot_status_line({"session_id": BOT_SID}, here, in_bot), why)
            undo()
            self.assertEqual(self.prompt()[0], 1, f"back after: {why}")

        # the person's no to keeping (this computer's answer), with this folder never named: its agent is still here
        # (a "no" record per folder now reads as left off, which folder_agent_here already covers)
        was = ds.read_json(ds.CONSENT_PATH, {})
        c = json.loads(json.dumps(was))
        c.setdefault("keep", {}).pop(self.folder, None)
        c["all"] = {"keep": False}
        ds.write_private(ds.CONSENT_PATH, json.dumps(c))
        self.assertFalse(ds.consent_for(self.folder))
        self.assertFalse(ds.is_off(self.folder))
        self.assertIsNotNone(ds.folder_agent_here(self.folder, me))
        no_line("a folder the person said no to", lambda: ds.write_private(ds.CONSENT_PATH, json.dumps(was)))
        ds.note_door(False)
        no_line("datastash has no status door", lambda: ds.note_door(True))
        ds.note_private({"private": True, "agent_id": PRIV_ID}, PRIV_ID, self.fa["slug"])
        no_line("a private agent", lambda: ds.note_private({"private": False, "agent_id": PRIV_ID}, PRIV_ID))
        main = ds._main_path(BOT_SID)
        ds.write_private(main, json.dumps({"sid": BOT_SID, "pid": me["proc"][0], "start": me["proc"][1]}))
        self.assertTrue(ds.is_main_session(me))
        no_line("a main session", lambda: os.replace(main, main + ".gone"))
        mark = ds._main_mark_path(BOT_SID)
        ds.write_private(mark, "{}")
        self.assertTrue(ds.main_marked(BOT_SID))
        no_line("a dds-main-marked session", lambda: os.replace(mark, mark + ".gone"))
        self.write_bots([{"id": PAR, "name": "Other bot", "threadId": T1,
                          "cwd": os.path.realpath(harness.tmpdir(self, prefix="other-bot-"))}])
        self.assertIsNone(ds.bot_here(self.folder))
        no_line("outside a bot", lambda: self.write_bots([{"id": PAR, "name": "Helper", "threadId": T1,
                                                           "cwd": self.folder}]))


if __name__ == "__main__":
    unittest.main()
