#!/usr/bin/env python3
"""Offline tests for XLI-660: the person's typed /datastash:install sets up every MausBot bot.
After the one terminal sign-in, the typed install (or the typed code that completes a typed /datastash:install EMAIL)
finds MausBot and, in the detached checker only (never in the hook):
- merges {"enabledPlugins": {"datastash@datastash": true}} into each bot folder's .claude/settings.json, keeping every
  other key, the key order and the file's mode; a malformed, symlinked or non-object settings file (or a symlinked .claude
  folder) is left untouched and the bot named; a missing set bot folder is never made and the bot named; hidden bots
  and the Chief are skipped (XLI-1065: the Chief gets no settings entry and no name); XLI-1065: a bot with no folder set
  has its MausBot folder workspaces/<botId> made (that one leaf, 0700, never through a link) and is set up;
- XLI-999: writes a datastash-only connector entry (http, the plugin's URL, headersHelper = the fixed launcher) into the
  .mcp.json of each non-Chief bot's set folder and workspaces/<botId> (when it exists), keeping the person's own servers;
  a different datastash entry or an unsafe file is left as it is and the bot named;
- XLI-1055: the same entry in each existing conversation folder task-workspaces/<botId>/<threadId> of a non-Chief bot at
  the install, and in a new one at a bot session start (SessionStart) when the install set that bot up; nothing for a
  bot never set up; no line to the person; an earlier install's switch stays on while a conversation got no entry;
- never turns on MausBot's "Also use my Claude Code MCP servers" switch (features.claudeUserMcp); an earlier install's
  switch (recorded as ours) is turned back off once through MausBot's local API (loopback only, no proxy, no redirects,
  no key read or sent), and only when every set-up non-Chief bot got its entry; a switch the person turned on is his;
- keeps an install record (names and paths only), merged on a second install;
- uninstall takes back exactly what install wrote (settings entries, connector entries, a file it created), is safe to
  run twice, leaves an entry the person changed, and with MausBot not answering still removes the entries, says the
  switch is still on and finishes.
No datastash network (faked); the fake MausBot is a real HTTP server on 127.0.0.1, the only address these tests reach.
The fixed launcher's folder is a made-up temp folder (fixed_command_dir faked), never a real config folder.
Run: python3 -I test/test_mausbot_setup.py"""
import http.server
import json
import os
import stat
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_typed_sign_part2 as p2  # noqa: E402  (its own test classes are not run again here)
import test_xli556 as t556  # noqa: E402  (its own test classes are not run again here)
from test_email_signin import EMAIL, ds  # noqa: E402
from test_mausbot_wake import free_port, loopback_only  # noqa: E402

ENTRY = "datastash@datastash"
OLD_SET_UP_TAIL = "datastash turns that off again at uninstall"  # XLI-660's line: the switch is no longer turned on
NO_ANSWER = "MausBot did not answer, so its Also use my Claude Code MCP servers switch is still on."
KEY = "omb-test-key-Hq72nVv3Lp9sWx5Tz1Rb"  # a made-up MausBot key in MausBot's config.json: never read or sent

BOT_A = "a0a0a0a0-0000-4000-8000-0000000000a1"
BOT_B = "b0b0b0b0-0000-4000-8000-0000000000b2"
BOT_C = "c0c0c0c0-0000-4000-8000-0000000000c3"
BOT_H = "d0d0d0d0-0000-4000-8000-0000000000d4"
BOT_N = "e1e1e1e1-0000-4000-8000-0000000000e5"  # XLI-1055: a bot with no folder set (each conversation its own folder)
BOT_L = "f2f2f2f2-0000-4000-8000-0000000000f6"  # XLI-1055: a no-folder bot made after the install


class FakeMausBot:
    """MausBot's local API on loopback: /api/health, GET and PATCH /api/config (features merged). mode: "ok", "refuse"
    (PATCH answers 403), "unreadable" (GET /api/config answers 500), "redirect" (every call but health: 307 to `to`)."""

    def __init__(self, mode="ok", on=False, to=None):
        self.mode, self.to, self.requests = mode, to, []
        self.features = {"claudeUserMcp": on, "browser": True}
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                me.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                                    "body": body})
                code, out = 404, {"error": "not found"}
                if self.path == "/api/health":
                    code, out = 200, {"app": "openmausbot", "version": "0.1.194"}
                elif me.mode == "redirect":
                    self.send_response(307)
                    self.send_header("Location", me.to + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                elif self.path == "/api/config" and self.command == "GET":
                    code, out = (500, {"error": "broken"}) if me.mode == "unreadable" else \
                        (200, {"features": dict(me.features), "port": 8799})
                elif self.path == "/api/config" and self.command in ("PATCH", "PUT"):
                    if me.mode == "refuse":
                        code, out = 403, {"error": "refused"}
                    else:
                        me.features.update(json.loads(body).get("features") or {})
                        code, out = 200, {"features": dict(me.features)}
                data = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = do_PATCH = do_CONNECT = _answer

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def patches(self):
        return [json.loads(r["body"]) for r in self.requests if r["method"] in ("PATCH", "PUT")]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def read(path):
    with open(path) as f:
        return json.load(f)


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def mode_of(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def head(template):
    """The fixed part of a line template before {names} (DRAFT wording for the owner: pinned by its constant)."""
    return template.split("{names}")[0]


def line_naming(lines, template, name):
    """True when one of lines is the template's line and names name."""
    return any(ln.startswith(head(template)) and name in ln for ln in lines)


class MausMixin:
    """A MausBot data folder with bots.json, bot folders and a fake MausBot on loopback."""

    def maus_setup(self):
        envs = ("OMB_DATA_DIR", "OPENMAUSBOT_URL", "OMB_PORT", "OPENMAUSBOT_TOKEN", "http_proxy", "HTTP_PROXY",
                "https_proxy", "HTTPS_PROXY", "ALL_PROXY", "all_proxy", "no_proxy", "NO_PROXY")
        saved_env = {k: os.environ.get(k) for k in envs}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved_env.items()])
        for k in envs:
            os.environ.pop(k, None)
        keep = {k: getattr(ds, k) for k in ("MAUSBOT_TIMEOUT", "_maus_opener", "person_gate", "fixed_command_dir",
                                            "ensure_fixed_command")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in keep.items()])
        ds.MAUSBOT_TIMEOUT = 1
        # XLI-999: the fixed launcher's folder is a made-up temp folder (a fake config folder's bin)
        self.fixed_bin = os.path.join(os.path.realpath(harness.tmpdir(self, prefix="fake-conf-")), "bin")
        ds.fixed_command_dir = lambda: self.fixed_bin
        self.helper = 'python3 "' + os.path.join(self.fixed_bin, "datastash") + '" token --header'
        self.conn = {"type": "http", "url": ds.CONNECTOR_URL, "headersHelper": self.helper}
        self.omb = harness.tmpdir(self, prefix="omb-data-")
        self.bot_a = os.path.realpath(harness.tmpdir(self, prefix="shop-bot-"))
        self.bot_b = os.path.realpath(harness.tmpdir(self, prefix="mail-bot-"))
        self.bot_h = os.path.realpath(harness.tmpdir(self, prefix="hidden-bot-"))
        self.chief = os.path.join(self.omb, "workspaces", BOT_C)  # no cwd: MausBot's own default folder
        os.makedirs(self.chief)
        self.bots([{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                   {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                   {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                   {"id": BOT_H, "name": "Hidden bot", "cwd": self.bot_h, "hidden": True}])
        with open(os.path.join(self.omb, "config.json"), "w") as f:
            json.dump({"apiKey": KEY, "token": KEY}, f)
        os.environ["OMB_DATA_DIR"] = self.omb
        # bot A has its own settings (another plugin, a model); B, Chief and the hidden bot have none
        os.makedirs(os.path.join(self.bot_a, ".claude"))
        self.a_before = {"model": "opus", "enabledPlugins": {"other@market": True}, "permissions": {"allow": ["Bash"]}}
        with open(self.settings(self.bot_a), "w") as f:
            json.dump(self.a_before, f, indent=2)
        os.chmod(self.settings(self.bot_a), 0o640)
        self.a_raw = raw(self.settings(self.bot_a))
        # XLI-999: bot A's folder already has a .mcp.json with the person's own server
        self.a_mcp_before = {"mcpServers": {"my-notes": {"type": "stdio", "command": "notes-server", "args": ["--quiet"]}},
                             "note": "mine"}
        with open(self.mcp_file(self.bot_a), "w") as f:
            json.dump(self.a_mcp_before, f, indent=2)
        os.chmod(self.mcp_file(self.bot_a), 0o640)

    def bots(self, rows):
        with open(os.path.join(self.omb, "bots.json"), "w") as f:
            json.dump(rows, f)

    @staticmethod
    def settings(folder):
        return os.path.join(folder, ".claude", "settings.json")

    def mausbot(self, mode="ok", on=False, to=None):
        srv = FakeMausBot(mode, on, to)
        self.addCleanup(srv.close)
        os.environ["OPENMAUSBOT_URL"] = srv.url
        return srv

    @staticmethod
    def mcp_file(folder):
        return os.path.join(folder, ".mcp.json")

    def mcp_servers(self, folder):
        """The mcpServers of a folder's .mcp.json, or None when there is no file."""
        try:
            return read(self.mcp_file(folder)).get("mcpServers")
        except FileNotFoundError:
            return None

    def workspace(self, bid):
        """MausBot's workspaces/<botId> folder (room turns), made now."""
        d = os.path.join(self.omb, "workspaces", bid)
        os.makedirs(d, exist_ok=True)
        return os.path.realpath(d)

    def record(self):
        return ds.read_json(ds.mausbot_record_path(), None)

    # -- XLI-1055: a bot with no folder set runs each conversation in task-workspaces/<botId>/<threadId>
    def with_note_bot(self, more=()):
        """bots.json as set up, plus Note bot (no folder set; MausBot's workspaces/<botId> exists) and `more` rows."""
        self.note = self.workspace(BOT_N)
        self.bots([{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                   {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                   {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                   {"id": BOT_H, "name": "Hidden bot", "cwd": self.bot_h, "hidden": True},
                   {"id": BOT_N, "name": "Note bot"}] + list(more))

    def with_roomless_note_bot(self):
        """XLI-1065: bots.json as set up plus Note bot (no folder set) whose MausBot folder workspaces/<botId> is NOT
        made (MausBot makes it only lazily). That folder's path (not there yet)."""
        self.bots([{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                   {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                   {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                   {"id": BOT_H, "name": "Hidden bot", "cwd": self.bot_h, "hidden": True},
                   {"id": BOT_N, "name": "Note bot"}])
        return os.path.join(os.path.realpath(self.omb), "workspaces", BOT_N)

    def thread(self, bid, tid):
        """A conversation folder task-workspaces/<botId>/<threadId>, made now (as MausBot makes it: empty)."""
        d = os.path.join(self.omb, "task-workspaces", bid, tid)
        os.makedirs(d, exist_ok=True)
        return os.path.realpath(d)

    def bot_session_start(self, folder, sid="b1"):
        """The real SessionStart hook (cmd_check) of a bot turn's own Claude Code process, started in `folder`; its
        output. The test's own session (its folder) is put back after."""
        saved, chain = os.environ.get("CLAUDE_PROJECT_DIR"), ds._claude_chain
        os.environ["CLAUDE_PROJECT_DIR"] = folder
        self.session_in(folder, sid)
        try:
            with loopback_only():
                return self.hook(ds.cmd_check, {"session_id": sid, "hook_event_name": "SessionStart", "cwd": folder,
                                                "source": "startup"})
        finally:
            ds._claude_chain = chain
            if saved is None:
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
            else:
                os.environ["CLAUDE_PROJECT_DIR"] = saved

    def no_maus_line(self, out):
        """No MausBot line reaches the person (or the model) from a bot's session start."""
        said = json.dumps(out or {})
        for name in ("MAUSBOT_SET_UP_LINE", "MAUSBOT_SWITCH_OFF_LINE", "MAUSBOT_NOT_SET_UP_LINE",
                     "MAUSBOT_NO_ANSWER_LINE"):
            self.assertNotIn(head(getattr(ds, name)), said, name)
        self.assertNotIn("MausBot", said)

    def earlier(self, ours):
        """An earlier install's record: switch_ours as given (True: that install turned the switch on)."""
        ds.ensure_dirs()
        ds.write_private(ds.mausbot_record_path(), json.dumps({"files": {}, "switch_ours": ours}))

    def has_entry(self, folder):
        try:
            return read(self.settings(folder)).get("enabledPlugins", {}).get(ENTRY) is True
        except OSError:
            return False

    def no_key_anywhere(self, srv):
        for r in srv.requests:
            self.assertNotIn(KEY, json.dumps(r["headers"]) + r["path"] + r["body"].decode())
            self.assertNotIn("authorization", {k.lower() for k in r["headers"]})
        for n in os.listdir(ds.STATE):
            p = os.path.join(ds.STATE, n)
            if os.path.isfile(p):
                self.assertNotIn(KEY.encode(), raw(p), n)

    def uninstall(self):
        """XLI-956: the narrow uninstall's run (no run log any more): the lines, each step's result in order (the steps
        other than MausBot's faked ok) and {"state": "done"} when it ended with the Done line."""
        names = ("_un_stop_listeners", "_un_autoupdate", "_un_mausbot", "uninstall_plugin_copies", "_un_marketplace")
        keep = {k: getattr(ds, k) for k in names}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in keep.items()])
        self.addCleanup(ds._mark_gone, False)  # the run's tombstone
        steps = []

        def step(name, fn):
            def go(*a):
                steps.append((name, fn(*a)))
                return steps[-1][1]
            return go
        ds._un_stop_listeners = step("stop_programs", lambda run: "ok")
        ds._un_autoupdate = step("autoupdate", lambda: "ok")
        ds._un_mausbot = step("mausbot", keep["_un_mausbot"])
        ds.uninstall_plugin_copies = step("plugin_remove", lambda: "ok")
        ds._un_marketplace = step("marketplace", lambda: "ok")
        try:
            with loopback_only():
                lines = ds._uninstall_here_run()
        finally:
            for k, v in keep.items():
                setattr(ds, k, v)
        done = bool(lines) and lines[0] in (ds.UNINSTALL_DONE_LINE, ds.UNINSTALL_DONE_OUT_LINE)
        return lines, steps, {"state": "done" if done else "stopped"}


class SignedIn(MausMixin, p2.Base):
    """On the computer's live sign-in: the typed /datastash:install."""

    def setUp(self):
        super().setUp()
        self.maus_setup()

    def install(self, **change):
        start = len(self.spawned)
        out, _pid = self.slash("/datastash:install", **change)
        with loopback_only():
            self.run_checks(start)
        return out

    def lines(self):
        return ds.read_json(ds._outcome_path("s1"), {}).get("lines") or []

    # -- the card's dod line first
    def test_install_writes_each_mausbot_bots_settings_entry_and_leaves_the_switch_off(self):
        """install writes each MausBot bot's settings entry (XLI-999: and leaves the switch off)"""
        srv = self.mausbot()
        out = self.install()
        self.assertIn(ds.ALREADY_SET_UP_LINE, json.dumps(out))  # the hook's own line is unchanged
        for folder in (self.bot_a, self.bot_b):  # XLI-1065: not the Chief
            self.assertTrue(self.has_entry(folder), folder)
        # bot A: every other key kept, in order; the file's mode kept
        a = read(self.settings(self.bot_a))
        self.assertEqual(list(a), ["model", "enabledPlugins", "permissions"])
        self.assertEqual(a["enabledPlugins"], {"other@market": True, ENTRY: True})
        self.assertEqual((a["model"], a["permissions"]), ("opus", {"allow": ["Bash"]}))
        self.assertEqual(stat.S_IMODE(os.stat(self.settings(self.bot_a)).st_mode), 0o640)
        # bot B: .claude made private, only the one key
        self.assertEqual(read(self.settings(self.bot_b)), {"enabledPlugins": {ENTRY: True}})
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.bot_b, ".claude")).st_mode), 0o700)
        self.assertFalse(os.path.exists(os.path.join(self.bot_b, ".claude", "settings.local.json")))
        # XLI-999: the switch is never turned on: no PATCH
        self.assertEqual(srv.patches(), [])
        self.assertFalse(srv.features["claudeUserMcp"])
        lines = self.lines()
        self.assertTrue(line_naming(lines, ds.MAUSBOT_SET_UP_LINE, "Shop bot, Mail bot"), lines)
        self.assertNotIn(OLD_SET_UP_TAIL, json.dumps(lines))
        rec = self.record()
        self.assertIsNot(rec.get("switch_ours"), True)
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b)))
        self.assertFalse(rec["files"][self.settings(self.bot_a)]["plugins_absent"])
        self.assertTrue(rec["files"][self.settings(self.bot_b)]["plugins_absent"])
        self.assertEqual(stat.S_IMODE(os.stat(ds.mausbot_record_path()).st_mode), 0o600)
        self.no_key_anywhere(srv)

    def test_uninstall_removes_exactly_what_install_wrote(self):
        srv = self.mausbot()
        self.install()
        lines, steps, run = self.uninstall()
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertEqual(list(read(self.settings(self.bot_a))), list(self.a_before))
        self.assertEqual(stat.S_IMODE(os.stat(self.settings(self.bot_a)).st_mode), 0o640)
        self.assertEqual(read(self.settings(self.bot_b)), {})  # the file stays; only what install wrote goes
        # XLI-999: the connector entries go too (the person's own server stays; the file install made is gone)
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))
        self.assertEqual(srv.patches(), [])  # never turned on, so never turned off
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertIn(("mausbot", "ok"), steps)
        names = [s for s, _r in steps]
        self.assertLess(names.index("autoupdate"), names.index("mausbot"))
        self.assertLess(names.index("mausbot"), names.index("plugin_remove"))  # XLI-956: no local_files step
        self.assertEqual(run["state"], "done")
        self.assertNotIn(NO_ANSWER, lines)
        self.assertIsNone(self.record())

    def test_an_install_that_is_not_typed_writes_nothing_and_patches_nothing(self):
        srv = self.mausbot()
        with self.subTest("no typed entry"):
            self.install(origin=None)
        with self.subTest("gate refused"):
            ds.person_gate = lambda prompt=None, chain=None, env=None: "sdk"
            start = len(self.spawned)
            self.slash("/datastash:install")
            self.assertEqual([a for a in self.spawned[start:] if "status-verify" in a[0]], [])
            with loopback_only():
                self.run_checks(start)
        self.assertEqual(srv.requests, [])
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        for folder in (self.bot_b, self.chief):
            self.assertFalse(os.path.exists(os.path.join(folder, ".claude")))
        self.assertIsNone(self.record())

    def test_a_malformed_bot_settings_file_is_left_untouched_and_named(self):
        srv = self.mausbot()
        with open(self.settings(self.bot_a), "w") as f:
            f.write('{"model": "opus",')  # malformed
        bad = raw(self.settings(self.bot_a))
        os.makedirs(os.path.join(self.bot_b, ".claude"))
        target = os.path.join(self.omb, "elsewhere.json")
        with open(target, "w") as f:
            f.write("{}")
        os.symlink(target, self.settings(self.bot_b))  # a symlink
        os.makedirs(os.path.join(self.chief, ".claude"))
        with open(self.settings(self.chief), "w") as f:
            f.write("[1, 2]")  # a JSON array
        link_bot = os.path.realpath(harness.tmpdir(self, prefix="link-bot-"))
        real_claude = os.path.realpath(harness.tmpdir(self, prefix="real-claude-"))
        os.symlink(real_claude, os.path.join(link_bot, ".claude"))  # a symlinked .claude folder
        gone = os.path.join(self.omb, "no-such-folder")
        self.bots([{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a}, {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                   {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                   {"id": "e0e0e0e0", "name": "Link bot", "cwd": link_bot},
                   {"id": "f0f0f0f0", "name": "Gone bot", "cwd": gone}])
        self.install()
        self.assertEqual(raw(self.settings(self.bot_a)), bad)
        self.assertTrue(os.path.islink(self.settings(self.bot_b)))
        self.assertEqual(raw(target), b"{}")
        self.assertEqual(raw(self.settings(self.chief)), b"[1, 2]")
        self.assertEqual(os.listdir(real_claude), [])
        self.assertFalse(os.path.exists(gone))  # a missing bot folder is never made
        # XLI-1065: the Chief is never named; a missing set folder is
        self.assertIn(ds.MAUSBOT_NOT_SET_UP_LINE.format(names="Shop bot, Mail bot, Link bot, Gone bot"), self.lines())
        self.assertEqual(srv.patches(), [])  # no bot set up: the switch is not turned on
        self.assertEqual((self.record() or {}).get("files", {}), {})

    def test_a_switch_already_on_is_left_on_and_not_turned_off_at_uninstall(self):
        srv = self.mausbot(on=True)
        self.install()
        self.assertEqual(srv.patches(), [])
        self.assertTrue(line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Mail bot"), self.lines())
        self.assertIsNot(self.record().get("switch_ours"), True)
        self.assertTrue(self.has_entry(self.bot_b))
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})
        self.uninstall()
        self.assertEqual(srv.patches(), [])
        self.assertTrue(srv.features["claudeUserMcp"])
        self.assertFalse(self.has_entry(self.bot_b))

    def test_a_refused_or_unreadable_switch_records_nothing_as_ours(self):
        # XLI-999: the install never asks to turn the switch on, so a MausBot that refuses changes or can't show its
        # config gets no PATCH and nothing is recorded as ours
        for mode in ("refuse", "unreadable"):
            with self.subTest(mode):
                ds._drop(ds.mausbot_record_path())
                ds._drop(ds._outcome_path("s1"))
                srv = self.mausbot(mode)
                self.install()
                self.assertFalse(srv.features["claudeUserMcp"])
                self.assertEqual(srv.patches(), [])
                self.assertTrue(line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Mail bot"), self.lines())
                self.assertIsNot(self.record().get("switch_ours"), True)
        with self.subTest("an earlier install's switch, take-back refused"):
            ds._drop(ds._outcome_path("s1"))
            self.earlier(True)
            srv = self.mausbot("refuse", on=True)
            self.install()
            self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": False}}])
            self.assertIn(NO_ANSWER, self.lines())
            self.assertIs(self.record()["switch_ours"], True)  # still ours: tried again at the next install

    def test_mausbot_not_running_changes_nothing(self):
        os.environ["OPENMAUSBOT_URL"] = f"http://127.0.0.1:{free_port()}"
        self.install()
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        self.assertFalse(os.path.exists(os.path.join(self.bot_b, ".claude")))
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertIsNone(self.record())
        self.assertEqual(self.lines(), [])

    def test_not_signed_in_the_sign_in_line_first_nothing_written(self):
        srv = self.mausbot()
        self.answers[ds.AGENTS_LIST_PATH] = (401, {"error": "unauthorized", "message": "Send the person's datastash login."})
        out = self.install()
        self.assertIn("dds sync you@email.com", json.dumps(out))
        self.assertNotIn(ds.ALREADY_SET_UP_LINE, json.dumps(out))
        self.assertEqual(srv.requests, [])
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        self.assertIsNone(self.record())

    def test_openmausbot_url_not_loopback_no_call_nothing_written(self):
        for url in ("http://192.0.2.7:8799", "https://127.0.0.1:8799", "http://user:pw@127.0.0.1:8799"):
            with self.subTest(url):
                os.environ["OPENMAUSBOT_URL"] = url
                self.install()  # loopback_only: any other address is a breach
                self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
                self.assertFalse(os.path.exists(os.path.join(self.bot_b, ".claude")))
                self.assertIsNone(self.record())

    def test_proxy_env_set_and_a_redirect_only_the_loopback_fake_is_reached(self):
        capture = FakeMausBot()
        self.addCleanup(capture.close)
        for k in ("http_proxy", "HTTP_PROXY", "ALL_PROXY"):
            os.environ[k] = capture.url
        self.earlier(True)  # XLI-999: an earlier install's switch: the install's one call is its take-back
        srv = self.mausbot("redirect", to=capture.url)
        self.install()
        self.assertEqual(capture.requests, [])
        self.assertEqual([r["path"] for r in srv.requests], ["/api/health", "/api/config"])
        self.assertIn(NO_ANSWER, self.lines())
        self.assertIs(self.record()["switch_ours"], True)

    def test_uninstall_with_mausbot_closed_removes_the_entries_says_the_switch_is_still_on_and_finishes(self):
        # XLI-999: the switch is ours only from an earlier install whose take-back MausBot refused at this install
        self.earlier(True)
        srv = self.mausbot("refuse", on=True)
        self.install()
        rec = self.record()
        self.assertIs(rec["switch_ours"], True)
        mcp = rec.get("mcp")
        self.assertEqual(sorted(mcp or {}), sorted(self.mcp_file(f) for f in (self.bot_a, self.bot_b)))
        srv.close()
        lines, steps, run = self.uninstall()
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertFalse(self.has_entry(self.bot_b))
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))
        self.assertIn(("mausbot", "ok"), steps)
        self.assertEqual(run["state"], "done")
        self.assertIn(NO_ANSWER, lines)
        self.assertEqual(lines[-1], NO_ANSWER)
        rec = self.record()  # kept so a later run tries the switch again; the mcp record stays with it (review LOW 4)
        self.assertIs(rec["switch_ours"], True)
        self.assertEqual(rec.get("mcp"), mcp)

    def test_uninstall_twice_is_safe(self):
        srv = self.mausbot()
        self.install()
        self.uninstall()
        a, b = raw(self.settings(self.bot_a)), raw(self.settings(self.bot_b))
        _lines, steps, run = self.uninstall()
        self.assertEqual((raw(self.settings(self.bot_a)), raw(self.settings(self.bot_b))), (a, b))
        self.assertEqual(run["state"], "done")
        self.assertEqual(srv.patches(), [])  # XLI-999: the switch was never ours
        self.assertNotIn("mausbot", [s for s, _r in steps])  # no record left: nothing to take back
        # the step itself, run again on the same run (a stopped run re-runs every step): still ok, nothing changed
        self.assertEqual(ds._un_mausbot({}), "ok")
        self.assertEqual((raw(self.settings(self.bot_a)), raw(self.settings(self.bot_b))), (a, b))

    def test_install_twice_then_uninstall_takes_back_the_first_installs_changes(self):
        srv = self.mausbot()
        os.makedirs(os.path.join(self.chief, ".claude"))
        with open(self.settings(self.chief), "w") as f:
            json.dump({"enabledPlugins": {ENTRY: True}}, f)  # already set before datastash's first install
        self.install()
        rec1 = self.record()
        self.assertNotIn(self.settings(self.chief), rec1["files"])
        self.install()  # XLI-999: a second install keeps the first one's record (settings and connector files)
        rec2 = self.record()
        self.assertIsNot(rec2.get("switch_ours"), True)
        self.assertEqual(rec2["files"], rec1["files"])
        self.assertTrue(rec2["files"][self.settings(self.bot_b)]["plugins_absent"])
        self.assertEqual(rec2.get("mcp"), rec1.get("mcp"))
        self.assertIs(rec2["mcp"][self.mcp_file(self.bot_b)]["file_absent"], True)
        self.assertIs(rec2["mcp"][self.mcp_file(self.bot_a)]["file_absent"], False)
        self.uninstall()
        self.assertEqual(srv.patches(), [])
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertEqual(read(self.settings(self.bot_b)), {})
        self.assertEqual(read(self.settings(self.chief)), {"enabledPlugins": {ENTRY: True}})  # never ours
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))

    # -- XLI-724: two typed installs at almost the same time (deterministic interleave: install A runs whole inside B)
    def _a_inside_b(self, name):
        """Wrap ds.<name> so install B's first call to it runs all of install A first, then the real function."""
        real = getattr(ds, name)
        self.addCleanup(setattr, ds, name, real)
        state = {"done": False}

        def wrapped(*a, **k):
            if not state["done"]:
                state["done"] = True
                setattr(ds, name, real)
                try:
                    self.assertTrue(ds.mausbot_setup())  # install A, whole
                finally:
                    setattr(ds, name, wrapped)
            return real(*a, **k)

        setattr(ds, name, wrapped)

    def test_two_installs_at_once_keep_switch_turned_on_by_us(self):
        """two installs at once keep switch turned on by us (XLI-999: an earlier install's switch, taken back by both, is
        recorded as off: B's merge never ORs its stale true back in)"""
        self.earlier(True)
        srv = self.mausbot(on=True)
        self._a_inside_b("_mausbot_switch")  # B read the old record (ours); A takes the switch back whole; then B's call
        self.install()
        self.assertTrue(srv.patches())
        self.assertTrue(all(p == {"features": {"claudeUserMcp": False}} for p in srv.patches()), srv.patches())
        self.assertFalse(srv.features["claudeUserMcp"])
        rec = self.record()
        self.assertIs(rec["switch_ours"], False)
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b)))
        self.assertEqual(sorted(rec.get("mcp") or {}), sorted(self.mcp_file(f) for f in (self.bot_a, self.bot_b)))
        self.assertTrue(line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Shop bot, Mail bot"), self.lines())

    def test_two_installs_at_once_keep_the_first_installs_settings_files(self):
        """two installs at once keep the first install's settings and connector files (A runs inside B's first settings
        write: A's files kept)"""
        self.mausbot()
        self._a_inside_b("_mausbot_entry")
        self.install()
        rec = self.record()
        self.assertIsNot(rec.get("switch_ours"), True)
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b)))
        self.assertFalse(rec["files"][self.settings(self.bot_a)]["plugins_absent"])
        self.assertTrue(rec["files"][self.settings(self.bot_b)]["plugins_absent"])
        mcp = rec.get("mcp") or {}
        self.assertEqual(sorted(mcp), sorted(self.mcp_file(f) for f in (self.bot_a, self.bot_b)))
        self.assertIs(mcp[self.mcp_file(self.bot_b)]["file_absent"], True)  # A's record (it made the file) is the one kept
        self.assertIs(mcp[self.mcp_file(self.bot_a)]["file_absent"], False)

    def test_uninstall_after_two_installs_at_once_turns_the_switch_off(self):
        """uninstall after two installs at once turns the switch off (XLI-999: an earlier install's switch is taken back
        by the installs; uninstall then takes back every entry and has no switch left to turn off)"""
        self.earlier(True)
        srv = self.mausbot(on=True)
        self._a_inside_b("_mausbot_entry")
        self.install()
        installs = list(srv.patches())
        self.assertTrue(installs)
        self.assertTrue(all(p == {"features": {"claudeUserMcp": False}} for p in installs), installs)
        lines, steps, run = self.uninstall()
        self.assertEqual(srv.patches(), installs)  # nothing more at uninstall
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertFalse(self.has_entry(self.bot_b))
        self.assertFalse(self.has_entry(self.chief))
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))
        self.assertIn(("mausbot", "ok"), steps)
        self.assertEqual(run["state"], "done")
        self.assertNotIn(NO_ANSWER, lines)
        self.assertIsNone(self.record())

    def test_an_entry_the_person_changed_to_false_is_left_as_it_is(self):
        self.mausbot()
        self.install()
        s = read(self.settings(self.bot_b))
        s["enabledPlugins"][ENTRY] = False
        with open(self.settings(self.bot_b), "w") as f:
            json.dump(s, f)
        self.uninstall()
        self.assertEqual(read(self.settings(self.bot_b)), {"enabledPlugins": {ENTRY: False}})
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)

    def test_hidden_bots_are_skipped_the_chief_bot_is_not_set_up(self):
        self.mausbot()
        self.install()
        self.assertFalse(self.has_entry(self.chief))  # XLI-1065 ruling 1 (b)
        self.assertFalse(os.path.exists(os.path.join(self.bot_h, ".claude")))
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_h)))  # XLI-999: no connector for a hidden bot
        self.assertNotIn("Hidden bot", json.dumps(self.lines()))
        bots = ds.mausbot_bots()
        self.assertEqual([b["name"] for b in bots], ["Shop bot", "Mail bot", "Chief"])
        self.assertEqual([bool(b.get("chief")) for b in bots], [False, False, True])  # XLI-999: the Chief is marked

    # -- XLI-999 (card titles word for word)
    def test_a_set_up_bot_has_a_datastash_only_connector_in_its_folder(self):
        """a set-up bot has a datastash-only connector in its folder"""
        self.mausbot()
        room = self.workspace(BOT_A)  # Shop bot's room-turn folder exists: it gets the entry too
        self.install()
        # Shop bot: its .mcp.json keeps the person's server and other key, in order, its mode, and gains only datastash
        a = read(self.mcp_file(self.bot_a))
        self.assertEqual(list(a), ["mcpServers", "note"])
        self.assertEqual(list(a["mcpServers"]), ["my-notes", "datastash"])
        self.assertEqual(a["mcpServers"]["my-notes"], self.a_mcp_before["mcpServers"]["my-notes"])
        self.assertEqual(a["mcpServers"]["datastash"], self.conn)
        self.assertEqual(a["note"], "mine")
        self.assertEqual(mode_of(self.mcp_file(self.bot_a)), 0o640)
        # Mail bot and Shop bot's workspace folder: a new private file with only the datastash entry
        for folder in (self.bot_b, room):
            self.assertEqual(read(self.mcp_file(folder)), {"mcpServers": {"datastash": self.conn}}, folder)
            self.assertEqual(mode_of(self.mcp_file(folder)), 0o600, folder)
        # the helper is the fixed launcher (the fake config folder's bin), never a plugin cache path or a plugin variable
        self.assertNotIn("cache", self.helper)
        self.assertNotIn("CLAUDE_PLUGIN_ROOT", json.dumps(read(self.mcp_file(self.bot_b))))
        self.assertTrue(os.path.isfile(os.path.join(self.fixed_bin, "datastash")))  # the install made sure it is there
        rec = self.record()["mcp"]
        self.assertEqual(sorted(rec), sorted(self.mcp_file(f) for f in (self.bot_a, self.bot_b, room)))
        self.assertEqual(rec[self.mcp_file(self.bot_a)], {"entry": self.conn, "file_absent": False, "servers_absent": False})
        self.assertEqual(rec[self.mcp_file(self.bot_b)], {"entry": self.conn, "file_absent": True, "servers_absent": True})

    def test_the_install_leaves_mausbots_all_servers_switch_off(self):
        """the install leaves MausBot's all-servers switch off"""
        srv = self.mausbot()
        self.install()
        self.assertEqual(srv.patches(), [])
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertIsNot(self.record().get("switch_ours"), True)
        self.assertNotIn(OLD_SET_UP_TAIL, ds.MAUSBOT_SET_UP_LINE)
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})

    def test_an_earlier_installs_switch_is_turned_back_off_once(self):
        """an earlier install's switch is turned back off once"""
        off = getattr(ds, "MAUSBOT_SWITCH_OFF_LINE", None)
        self.assertIsNotNone(off, "comp_m.py has no MAUSBOT_SWITCH_OFF_LINE")
        self.earlier(True)
        srv = self.mausbot(on=True)
        self.install()
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": False}}])
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertIs(self.record()["switch_ours"], False)
        self.assertIn(off, self.lines())
        ds._drop(ds._outcome_path("s1"))
        self.install()  # once only
        self.assertEqual(len(srv.patches()), 1)
        self.assertNotIn(off, self.lines())
        # MausBot does not let it change: the no-answer line, still ours, tried again at the next install
        self.earlier(True)
        ds._drop(ds._outcome_path("s1"))
        no = self.mausbot("refuse", on=True)
        self.install()
        self.assertEqual(no.patches(), [{"features": {"claudeUserMcp": False}}])
        self.assertIn(NO_ANSWER, self.lines())
        self.assertIs(self.record()["switch_ours"], True)
        ds._drop(ds._outcome_path("s1"))
        again = self.mausbot(on=True)
        self.install()
        self.assertEqual(again.patches(), [{"features": {"claudeUserMcp": False}}])
        self.assertFalse(again.features["claudeUserMcp"])
        self.assertIs(self.record()["switch_ours"], False)

    def test_a_switch_the_person_turned_on_himself_is_left_alone(self):
        """a switch the person turned on himself is left alone"""
        self.earlier(False)  # an earlier install found it on already: never ours
        srv = self.mausbot(on=True)
        self.install()
        self.assertEqual(srv.patches(), [])
        self.assertIsNot(self.record().get("switch_ours"), True)
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})  # the bots still get their connector
        self.uninstall()
        self.assertEqual(srv.patches(), [])
        self.assertTrue(srv.features["claudeUserMcp"])
        self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))

    def test_uninstall_removes_each_bots_datastash_entry_and_nothing_else(self):
        """uninstall removes each bot's datastash entry and nothing else"""
        self.mausbot()
        room = self.workspace(BOT_A)
        self.install()
        for folder in (self.bot_a, self.bot_b, room):
            self.assertEqual((self.mcp_servers(folder) or {}).get("datastash"), self.conn, folder)
        # the person changes Mail bot's datastash entry after the install: it is his now
        changed = dict(self.conn, headersHelper="my-own-helper")
        with open(self.mcp_file(self.bot_b), "w") as f:
            json.dump({"mcpServers": {"datastash": changed}}, f)
        b_raw = raw(self.mcp_file(self.bot_b))
        lines, _steps, run = self.uninstall()
        self.assertEqual(run["state"], "done")
        a = read(self.mcp_file(self.bot_a))
        self.assertEqual(a, self.a_mcp_before)  # the person's server and other key stay
        self.assertEqual(list(a), list(self.a_mcp_before))
        self.assertEqual(mode_of(self.mcp_file(self.bot_a)), 0o640)
        self.assertFalse(os.path.lexists(self.mcp_file(room)))  # the file install created is gone
        self.assertTrue(os.path.isdir(room))  # its folder stays
        self.assertEqual(raw(self.mcp_file(self.bot_b)), b_raw)  # a datastash entry the person changed stays
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertIsNone(self.record())

    def test_the_chief_bot_gets_no_datastash_connector(self):
        """the Chief bot gets no datastash connector"""
        self.mausbot()
        self.install()
        self.assertFalse(os.path.lexists(self.mcp_file(self.chief)))
        self.assertNotIn(self.mcp_file(self.chief), self.record().get("mcp") or {})
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})

    def test_a_bots_own_datastash_connector_is_not_reported_as_a_hand_added_duplicate(self):
        """a bot's own datastash connector is not reported as a hand-added duplicate"""
        self.mausbot()
        self.install()
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})
        for folder in (self.bot_a, self.bot_b):
            self.assertEqual(ds.duplicate_connectors(folder), [], folder)
        # a hand-added entry at the same URL in a project's .mcp.json is still reported
        project = os.path.realpath(harness.tmpdir(self, prefix="proj-"))
        with open(self.mcp_file(project), "w") as f:
            json.dump({"mcpServers": {"mine": {"type": "http", "url": ds.CONNECTOR_URL}}}, f)
        self.assertEqual([(d["name"], d["scope"]) for d in ds.duplicate_connectors(project)], [("mine", "project")])

    def test_a_different_datastash_entry_in_a_bots_mcp_json_is_left_as_it_is_and_named(self):
        """a different datastash entry in a bot's .mcp.json is left as it is and named"""
        self.mausbot()
        with open(self.mcp_file(self.bot_b), "w") as f:
            json.dump({"mcpServers": {"datastash": {"type": "http", "url": "https://example.invalid/mcp"}}}, f)
        b_raw = raw(self.mcp_file(self.bot_b))
        self.install()
        self.assertEqual(raw(self.mcp_file(self.bot_b)), b_raw)
        lines = self.lines()
        self.assertTrue(line_naming(lines, ds.MAUSBOT_NOT_SET_UP_LINE, "Mail bot"), lines)
        self.assertNotIn(self.mcp_file(self.bot_b), self.record().get("mcp") or {})
        self.assertEqual((self.mcp_servers(self.bot_a) or {}).get("datastash"), self.conn)  # the other bot: as usual

    def test_an_earlier_installs_switch_stays_on_when_a_bot_got_no_entry(self):
        """an earlier install's switch stays on when a bot got no entry (review LOW 3)"""
        with self.subTest("a bot's .mcp.json is left as it is"):
            self.earlier(True)
            srv = self.mausbot(on=True)
            with open(self.mcp_file(self.bot_b), "w") as f:
                f.write('{"mcpServers": ')  # malformed
            self.install()
            self.assertEqual(srv.patches(), [])
            self.assertTrue(srv.features["claudeUserMcp"])
            self.assertIs(self.record()["switch_ours"], True)
            self.assertEqual((self.mcp_servers(self.bot_a) or {}).get("datastash"), self.conn)
        with self.subTest("the fixed launcher can't be made: no entry at all"):
            ds._drop(self.mcp_file(self.bot_b))
            ds._drop(ds.mausbot_record_path())
            ds._drop(ds._outcome_path("s1"))
            self.earlier(True)
            srv = self.mausbot(on=True)
            ds.ensure_fixed_command = lambda: None
            self.install()
            self.assertEqual(srv.patches(), [])
            self.assertTrue(srv.features["claudeUserMcp"])
            self.assertIs(self.record()["switch_ours"], True)
            self.assertFalse(os.path.lexists(self.mcp_file(self.bot_b)))

    # -- XLI-1055 (XLI-999 card B; card titles word for word)
    def test_a_new_conversation_of_a_set_up_bot_gets_the_datastash_only_connector_at_its_session_start(self):
        """a new conversation of a set-up bot gets the datastash-only connector at its session start"""
        self.with_note_bot()
        srv = self.mausbot()
        self.install()
        self.assertEqual(self.mcp_servers(self.note), {"datastash": self.conn})  # card A: the bot's own folder
        t = self.thread(BOT_N, "t-new")  # a conversation MausBot starts after the install
        self.assertFalse(os.path.lexists(self.mcp_file(t)))
        out = self.bot_session_start(t)
        self.assertTrue(os.path.isfile(self.mcp_file(t)), "no .mcp.json written at the conversation's session start")
        self.assertEqual(read(self.mcp_file(t)), {"mcpServers": {"datastash": self.conn}})
        self.assertEqual(mode_of(self.mcp_file(t)), 0o600)
        self.assertEqual(self.record()["mcp"].get(self.mcp_file(t)),
                         {"entry": self.conn, "file_absent": True, "servers_absent": True})
        self.no_maus_line(out)
        # the next session start in the same conversation: nothing more
        before, rec_before = raw(self.mcp_file(t)), raw(ds.mausbot_record_path())
        self.no_maus_line(self.bot_session_start(t, sid="b2"))
        self.assertEqual(raw(self.mcp_file(t)), before)
        self.assertEqual(raw(ds.mausbot_record_path()), rec_before)
        self.assertEqual(srv.patches(), [])  # the switch is never touched at a session start

    def test_a_conversation_of_a_bot_that_was_never_set_up_gets_nothing(self):
        """a conversation of a bot that was never set up gets nothing"""
        self.with_note_bot()
        self.mausbot()
        with self.subTest("no install at all"):
            t = self.thread(BOT_N, "t-none")
            self.no_maus_line(self.bot_session_start(t))
            self.assertFalse(os.path.lexists(self.mcp_file(t)))
            self.assertIsNone(self.record())
        self.install()
        rec = raw(ds.mausbot_record_path())
        with self.subTest("a bot made after the install"):
            self.with_note_bot(more=[{"id": BOT_L, "name": "Late bot"}])
            self.workspace(BOT_L)
            t = self.thread(BOT_L, "t-late")
            self.no_maus_line(self.bot_session_start(t))
            self.assertFalse(os.path.lexists(self.mcp_file(t)))
            self.assertEqual(raw(ds.mausbot_record_path()), rec)
        with self.subTest("the Chief's conversation"):
            t = self.thread(BOT_C, "t-chief")
            self.bot_session_start(t)
            self.assertFalse(os.path.lexists(self.mcp_file(t)))
            self.assertEqual(raw(ds.mausbot_record_path()), rec)
        with self.subTest("a hidden bot's conversation"):
            t = self.thread(BOT_H, "t-hidden")
            self.bot_session_start(t)
            self.assertFalse(os.path.lexists(self.mcp_file(t)))
            self.assertEqual(raw(ds.mausbot_record_path()), rec)
        # the same session start in a conversation of the bot the install did set up: it gets its entry
        t = self.thread(BOT_N, "t-set-up")
        self.bot_session_start(t)
        self.assertEqual(self.mcp_servers(t), {"datastash": self.conn})

    def test_uninstall_removes_the_conversation_folders_entries_too(self):
        """uninstall removes the conversation folders' entries too"""
        self.with_note_bot()
        self.mausbot()
        old = self.thread(BOT_N, "t-old")  # there at the install
        mine = self.thread(BOT_N, "t-mine")  # there at the install, with the person's own server
        mine_before = {"mcpServers": {"my-notes": {"type": "stdio", "command": "notes-server"}}}
        with open(self.mcp_file(mine), "w") as f:
            json.dump(mine_before, f)
        self.install()
        new = self.thread(BOT_N, "t-new")  # started after the install
        self.bot_session_start(new)
        for t in (old, mine, new):
            self.assertEqual((self.mcp_servers(t) or {}).get("datastash"), self.conn, t)
        lines, _steps, run = self.uninstall()
        self.assertEqual(run["state"], "done")
        self.assertNotIn(NO_ANSWER, lines)
        for t in (old, new):
            self.assertFalse(os.path.lexists(self.mcp_file(t)), t)  # the files datastash made are gone
            self.assertTrue(os.path.isdir(t), t)  # the conversation folders stay
        self.assertEqual(read(self.mcp_file(mine)), mine_before)  # the person's own server stays
        self.assertFalse(os.path.lexists(self.mcp_file(self.note)))
        self.assertIsNone(self.record())

    def test_the_install_writes_the_connector_into_each_existing_conversation_of_a_no_folder_bot(self):
        """the install writes the connector into each existing conversation of a no-folder bot"""
        self.with_note_bot()
        self.mausbot()
        t1, t2 = self.thread(BOT_N, "t1"), self.thread(BOT_N, "t2")
        t2_before = {"mcpServers": {"my-notes": {"type": "stdio", "command": "notes-server"}}, "note": "mine"}
        with open(self.mcp_file(t2), "w") as f:
            json.dump(t2_before, f, indent=2)
        os.chmod(self.mcp_file(t2), 0o640)
        chief_t, hidden_t = self.thread(BOT_C, "t1"), self.thread(BOT_H, "t1")
        self.install()
        self.assertTrue(os.path.isfile(self.mcp_file(t1)), "no .mcp.json written in an existing conversation folder")
        self.assertEqual(read(self.mcp_file(t1)), {"mcpServers": {"datastash": self.conn}})
        self.assertEqual(mode_of(self.mcp_file(t1)), 0o600)
        b = read(self.mcp_file(t2))  # the person's server and key kept, in order, the mode kept
        self.assertEqual(list(b), ["mcpServers", "note"])
        self.assertEqual(list(b["mcpServers"]), ["my-notes", "datastash"])
        self.assertEqual(b["mcpServers"]["datastash"], self.conn)
        self.assertEqual(mode_of(self.mcp_file(t2)), 0o640)
        rec = self.record()["mcp"]
        self.assertEqual(rec.get(self.mcp_file(t1)), {"entry": self.conn, "file_absent": True, "servers_absent": True})
        self.assertEqual(rec.get(self.mcp_file(t2)), {"entry": self.conn, "file_absent": False, "servers_absent": False})
        for t in (chief_t, hidden_t):  # never the Chief or a hidden bot
            self.assertFalse(os.path.lexists(self.mcp_file(t)), t)
            self.assertNotIn(self.mcp_file(t), rec)
        self.assertTrue(line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Note bot"), self.lines())

    def test_an_earlier_installs_switch_stays_on_when_a_conversation_got_no_entry(self):
        """an earlier install's switch stays on when a conversation got no entry"""
        self.with_note_bot()
        self.thread(BOT_N, "t-ok")
        bad = self.thread(BOT_N, "t-bad")
        with open(self.mcp_file(bad), "w") as f:
            f.write('{"mcpServers": ')  # malformed: left as it is, so this conversation gets no entry
        self.earlier(True)
        srv = self.mausbot(on=True)
        self.install()
        self.assertEqual(srv.patches(), [])
        self.assertTrue(srv.features["claudeUserMcp"])
        self.assertIs(self.record()["switch_ours"], True)
        self.assertEqual(raw(self.mcp_file(bad)), b'{"mcpServers": ')
        self.assertEqual(self.mcp_servers(self.note), {"datastash": self.conn})  # the bot's own folder: as usual
        # the person fixes that file: the next install gives it the entry and takes the switch back once
        ds._drop(self.mcp_file(bad))
        ds._drop(ds._outcome_path("s1"))
        self.install()
        self.assertEqual(self.mcp_servers(bad), {"datastash": self.conn})
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": False}}])
        self.assertIs(self.record()["switch_ours"], False)

    def test_a_bot_session_start_with_nothing_to_do_writes_nothing(self):
        """a bot session start with nothing to do writes nothing"""
        self.with_note_bot()
        self.mausbot()
        self.install()
        t = self.thread(BOT_N, "t-had")
        with open(self.mcp_file(t), "w") as f:
            json.dump({"mcpServers": {"datastash": self.conn}}, f)  # the exact entry is there already
        for folder in (t, self.note, self.bot_b):
            files = [self.mcp_file(folder), ds.mausbot_record_path()]
            before = {p: (raw(p), os.stat(p).st_mtime_ns) for p in files}
            out = self.bot_session_start(folder)
            self.assertEqual({p: (raw(p), os.stat(p).st_mtime_ns) for p in files}, before, folder)
            self.no_maus_line(out)

    # -- XLI-1065 (plan titles word for word)
    def test_the_install_sets_up_a_bot_with_no_folder_before_its_first_turn(self):
        """the install sets up a bot with no folder before its first turn"""
        room = self.with_roomless_note_bot()
        self.mausbot()
        self.install()
        self.assertTrue(os.path.isdir(room), "the no-folder bot's MausBot folder was not made")
        self.assertEqual(mode_of(room), 0o700)
        self.assertEqual(read(self.settings(room)), {"enabledPlugins": {ENTRY: True}})
        self.assertEqual(mode_of(self.settings(room)), 0o600)
        self.assertEqual(read(self.mcp_file(room)), {"mcpServers": {"datastash": self.conn}})
        rec = self.record()
        self.assertIn(self.settings(room), rec["files"])
        self.assertIn(self.mcp_file(room), rec.get("mcp") or {})
        self.assertTrue(line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Note bot"), self.lines())
        self.assertEqual(sorted(os.listdir(room)), [".claude", ".mcp.json"])  # no MEMORY.md, no memory/

    def test_a_no_folder_bots_first_conversation_gets_the_connector_at_its_session_start(self):
        """a no-folder bot's first conversation gets the connector at its session start"""
        self.with_roomless_note_bot()
        self.mausbot()
        self.install()
        t = self.thread(BOT_N, "t1")
        out = self.bot_session_start(t)
        self.assertEqual((self.record().get("mcp") or {}).get(self.mcp_file(t)),
                         {"entry": self.conn, "file_absent": True, "servers_absent": True},
                         "the no-folder bot's conversation got no recorded connector")
        self.assertEqual(read(self.mcp_file(t)), {"mcpServers": {"datastash": self.conn}})
        self.no_maus_line(out)

    def test_a_bot_whose_set_folder_is_missing_is_named_and_its_folder_is_never_made(self):
        """a bot whose set folder is missing is named and its folder is never made"""
        gone = os.path.join(os.path.realpath(harness.tmpdir(self, prefix="gone-parent-")), "gone-bot")
        self.bots([{"id": BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                   {"id": BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                   {"id": BOT_C, "name": "Chief", "chiefOfStaff": True},
                   {"id": BOT_L, "name": "Gone bot", "cwd": gone}])
        self.mausbot()
        self.install()
        self.assertFalse(os.path.lexists(gone))
        lines = self.lines()
        self.assertTrue(line_naming(lines, ds.MAUSBOT_NOT_SET_UP_LINE, "Gone bot"), lines)
        self.assertFalse(line_naming(lines, ds.MAUSBOT_SET_UP_LINE, "Gone bot"), lines)
        rec = self.record()
        self.assertNotIn(self.settings(gone), rec.get("files") or {})
        self.assertNotIn(self.mcp_file(gone), rec.get("mcp") or {})

    def test_the_chief_gets_no_settings_entry_and_is_never_named(self):
        """the Chief gets no settings entry and is never named"""
        chief = os.path.realpath(self.chief)
        self.mausbot()
        self.install()
        self.assertFalse(os.path.lexists(self.settings(chief)), "the Chief got a settings file")
        rec = self.record()
        for p in list(rec.get("files") or {}) + list(rec.get("mcp") or {}):
            self.assertFalse(p.startswith(chief + os.sep), p)
        self.assertNotIn("Chief", json.dumps(self.lines()))
        # a settings file the Chief has already stays byte for byte
        os.makedirs(os.path.join(chief, ".claude"))
        with open(self.settings(chief), "w") as f:
            json.dump({"model": "opus"}, f)
        before = raw(self.settings(chief))
        ds._drop(ds._outcome_path("s1"))
        self.install()
        self.assertEqual(raw(self.settings(chief)), before)
        self.assertNotIn(self.settings(chief), self.record().get("files") or {})
        self.assertNotIn("Chief", json.dumps(self.lines()))

    def test_uninstall_takes_back_a_made_folders_entries_and_keeps_the_folder(self):
        """uninstall takes back a made folder's entries and keeps the folder"""
        room = self.with_roomless_note_bot()
        self.mausbot()
        self.install()
        self.assertTrue(os.path.isdir(room), "the no-folder bot's MausBot folder was not made")
        _lines, _steps, run = self.uninstall()
        self.assertEqual(run["state"], "done")
        self.assertEqual(read(self.settings(room)), {})  # the file stays; only the entry goes
        self.assertFalse(os.path.lexists(self.mcp_file(room)))
        self.assertTrue(os.path.isdir(room))
        self.assertIsNone(self.record())

    def test_a_workspaces_folder_that_is_a_link_is_never_written_into(self):
        """a workspaces folder that is a link is never written into"""
        ws = os.path.join(self.omb, "workspaces")
        holder = harness.tmpdir(self, prefix="moved-ws-")
        os.rename(ws, os.path.join(holder, "workspaces"))  # the Chief's folder moved out first (plan review LOW)
        target = os.path.realpath(harness.tmpdir(self, prefix="linked-ws-"))
        os.symlink(target, ws)
        self.with_roomless_note_bot()
        self.mausbot()
        self.install()
        self.assertEqual(os.listdir(target), [])  # nothing made or written through the link
        lines = self.lines()
        self.assertTrue(line_naming(lines, ds.MAUSBOT_NOT_SET_UP_LINE, "Note bot"), lines)
        self.assertFalse(line_naming(lines, ds.MAUSBOT_SET_UP_LINE, "Note bot"), lines)
        self.assertTrue(self.has_entry(self.bot_b))  # the other bots: as usual


class CodeCompletesInstall(MausMixin, t556.Computer):
    """The typed code that completes a typed /datastash:install EMAIL (not signed in yet)."""

    def setUp(self):
        super().setUp()
        self.maus_setup()

    def test_the_typed_code_that_completes_datastash_install_email_sets_up_the_bots(self):
        srv = self.mausbot()
        _v, pid = self.slash(f"/datastash:install {EMAIL}")
        with loopback_only():
            self.check(pid)
        self.assertEqual(srv.requests, [])  # the email step alone sets up nothing
        self.stop()
        _v, pid = self.prompt("dds sync 482913")
        with loopback_only():
            self.check(pid)
        self.assertTrue(ds.computer_cred())
        for folder in (self.bot_a, self.bot_b):  # XLI-1065: not the Chief
            self.assertTrue(self.has_entry(folder), folder)
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})  # XLI-999
        self.assertEqual(srv.patches(), [])  # XLI-999: the switch is left off
        self.assertIn(head(ds.MAUSBOT_SET_UP_LINE), json.dumps(self.stop()))
        self.no_key_anywhere(srv)

    def test_a_typed_dds_sync_email_then_code_no_install_sets_up_no_bots(self):
        srv = self.mausbot()
        with loopback_only():
            self.signed_in_by_code()
        self.assertTrue(ds.computer_cred())
        self.assertEqual(srv.requests, [])
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        self.assertFalse(os.path.exists(os.path.join(self.bot_b, ".claude")))
        self.assertIsNone(self.record())


for _n in dir(t556.Computer):  # only this file's own tests run here, never the base's again
    if _n.startswith("test") and _n not in CodeCompletesInstall.__dict__:
        setattr(CodeCompletesInstall, _n, None)


if __name__ == "__main__":
    unittest.main()
