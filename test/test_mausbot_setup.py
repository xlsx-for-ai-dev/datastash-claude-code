#!/usr/bin/env python3
"""Offline tests for XLI-660: the person's typed /datastash:install sets up every MausBot bot.
After the one terminal sign-in, the typed install (or the typed code that completes a typed /datastash:install EMAIL)
finds MausBot and, in the detached checker only (never in the hook):
- merges {"enabledPlugins": {"datastash@datastash": true}} into each bot folder's .claude/settings.json, keeping every
  other key, the key order and the file's mode; a malformed, symlinked or non-object settings file (or a symlinked .claude
  folder) is left untouched and the bot named; a missing bot folder is skipped; hidden bots are skipped, the Chief is not;
- turns on MausBot's "Also use my Claude Code MCP servers" switch (features.claudeUserMcp) through MausBot's local API
  (loopback only, no proxy, no redirects, no key read or sent); a switch already on is left on and is not ours;
- keeps an install record (names and paths only), merged on a second install;
- uninstall takes back exactly what install wrote, is safe to run twice, leaves an entry the person changed, and with
  MausBot closed still removes the entries, says the switch is still on and finishes.
No datastash network (faked); the fake MausBot is a real HTTP server on 127.0.0.1, the only address these tests reach.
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
SET_UP = ("MausBot bots set up for datastash: {names}. This also lets your MausBot bots use the other MCP servers of your "
          "Claude Code; datastash turns that off again at uninstall.")
ALREADY_ON = "MausBot already let its bots use your Claude Code MCP servers."
REFUSED = ("MausBot did not let datastash turn on its Also use my Claude Code MCP servers switch, so your bots cannot use "
           "datastash yet.")
NOT_SET_UP = "Not set up (settings file left as it was): {names}."
NO_ANSWER = "MausBot did not answer, so its Also use my Claude Code MCP servers switch is still on."
KEY = "omb-test-key-Hq72nVv3Lp9sWx5Tz1Rb"  # a made-up MausBot key in MausBot's config.json: never read or sent

BOT_A = "a0a0a0a0-0000-4000-8000-0000000000a1"
BOT_B = "b0b0b0b0-0000-4000-8000-0000000000b2"
BOT_C = "c0c0c0c0-0000-4000-8000-0000000000c3"
BOT_H = "d0d0d0d0-0000-4000-8000-0000000000d4"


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
        keep = {k: getattr(ds, k) for k in ("MAUSBOT_TIMEOUT", "_maus_opener", "person_gate")}
        self.addCleanup(lambda: [setattr(ds, k, v) for k, v in keep.items()])
        ds.MAUSBOT_TIMEOUT = 1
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

    def record(self):
        return ds.read_json(ds.mausbot_record_path(), None)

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
    def test_install_writes_each_mausbot_bots_settings_entry_and_turns_the_switch_on(self):
        """install writes each MausBot bot's settings entry and turns the switch on"""
        srv = self.mausbot()
        out = self.install()
        self.assertIn(ds.ALREADY_SET_UP_LINE, json.dumps(out))  # the hook's own line is unchanged
        for folder in (self.bot_a, self.bot_b, self.chief):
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
        # the switch: one PATCH, only the one feature
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}])
        self.assertTrue(srv.features["claudeUserMcp"])
        self.assertEqual(self.lines(), [SET_UP.format(names="Shop bot, Mail bot, Chief")])
        rec = self.record()
        self.assertTrue(rec["switch_ours"])
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b, self.chief)))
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
        self.assertEqual(read(self.settings(self.chief)), {})
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}, {"features": {"claudeUserMcp": False}}])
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
        self.assertEqual(self.lines(), [NOT_SET_UP.format(names="Shop bot, Mail bot, Chief, Link bot")])
        self.assertEqual(srv.patches(), [])  # no bot set up: the switch is not turned on
        self.assertEqual((self.record() or {}).get("files", {}), {})

    def test_a_switch_already_on_is_left_on_and_not_turned_off_at_uninstall(self):
        srv = self.mausbot(on=True)
        self.install()
        self.assertEqual(srv.patches(), [])
        self.assertEqual(self.lines(), [ALREADY_ON])
        self.assertFalse(self.record()["switch_ours"])
        self.assertTrue(self.has_entry(self.bot_b))
        self.uninstall()
        self.assertEqual(srv.patches(), [])
        self.assertTrue(srv.features["claudeUserMcp"])
        self.assertFalse(self.has_entry(self.bot_b))

    def test_a_refused_or_unreadable_switch_records_nothing_as_ours(self):
        for mode in ("refuse", "unreadable"):
            with self.subTest(mode):
                ds._drop(ds.mausbot_record_path())
                ds._drop(ds._outcome_path("s1"))
                srv = self.mausbot(mode)
                self.install()
                self.assertFalse(srv.features["claudeUserMcp"])
                self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}] if mode == "refuse" else [])
                self.assertEqual(self.lines(), [REFUSED])
                self.assertFalse(self.record()["switch_ours"])

    def test_mausbot_not_running_changes_nothing(self):
        os.environ["OPENMAUSBOT_URL"] = f"http://127.0.0.1:{free_port()}"
        self.install()
        self.assertEqual(raw(self.settings(self.bot_a)), self.a_raw)
        self.assertFalse(os.path.exists(os.path.join(self.bot_b, ".claude")))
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
        srv = self.mausbot("redirect", to=capture.url)
        self.install()
        self.assertEqual(capture.requests, [])
        self.assertEqual([r["path"] for r in srv.requests], ["/api/health", "/api/config"])
        self.assertEqual(self.lines(), [REFUSED])
        self.assertFalse(self.record()["switch_ours"])

    def test_uninstall_with_mausbot_closed_removes_the_entries_says_the_switch_is_still_on_and_finishes(self):
        srv = self.mausbot()
        self.install()
        srv.close()
        lines, steps, run = self.uninstall()
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertFalse(self.has_entry(self.bot_b))
        self.assertIn(("mausbot", "ok"), steps)
        self.assertEqual(run["state"], "done")
        self.assertIn(NO_ANSWER, lines)
        self.assertEqual(lines[-1], NO_ANSWER)

    def test_uninstall_twice_is_safe(self):
        srv = self.mausbot()
        self.install()
        self.uninstall()
        a, b = raw(self.settings(self.bot_a)), raw(self.settings(self.bot_b))
        _lines, steps, run = self.uninstall()
        self.assertEqual((raw(self.settings(self.bot_a)), raw(self.settings(self.bot_b))), (a, b))
        self.assertEqual(run["state"], "done")
        self.assertEqual(len(srv.patches()), 2)  # turned off once only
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
        self.install()  # the switch is on now: a second install must keep it as ours
        rec2 = self.record()
        self.assertTrue(rec2["switch_ours"])
        self.assertEqual(rec2["files"], rec1["files"])
        self.assertTrue(rec2["files"][self.settings(self.bot_b)]["plugins_absent"])
        self.uninstall()
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertEqual(read(self.settings(self.bot_b)), {})
        self.assertEqual(read(self.settings(self.chief)), {"enabledPlugins": {ENTRY: True}})  # never ours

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
        """two installs at once keep switch turned on by us"""
        srv = self.mausbot()
        self._a_inside_b("_mausbot_switch")  # B read the old record; A turns the switch on; B's GET says "already"
        self.install()
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}])
        rec = self.record()
        self.assertTrue(rec["switch_ours"])
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b, self.chief)))
        self.assertEqual(self.lines(), [SET_UP.format(names="Shop bot, Mail bot, Chief")])

    def test_two_installs_at_once_keep_the_first_installs_settings_files(self):
        """two installs at once keep switch turned on by us (A runs inside B's first settings write: A's files kept)"""
        self.mausbot()
        self._a_inside_b("_mausbot_entry")
        self.install()
        rec = self.record()
        self.assertTrue(rec["switch_ours"])
        self.assertEqual(sorted(rec["files"]), sorted(self.settings(f) for f in (self.bot_a, self.bot_b, self.chief)))
        self.assertFalse(rec["files"][self.settings(self.bot_a)]["plugins_absent"])
        self.assertTrue(rec["files"][self.settings(self.bot_b)]["plugins_absent"])

    def test_uninstall_after_two_installs_at_once_turns_the_switch_off(self):
        """uninstall after two installs at once turns the switch off"""
        srv = self.mausbot()
        self._a_inside_b("_mausbot_entry")
        self.install()
        lines, steps, run = self.uninstall()
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}, {"features": {"claudeUserMcp": False}}])
        self.assertFalse(srv.features["claudeUserMcp"])
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertFalse(self.has_entry(self.bot_b))
        self.assertFalse(self.has_entry(self.chief))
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

    def test_hidden_bots_are_skipped_the_chief_bot_is_set_up(self):
        self.mausbot()
        self.install()
        self.assertTrue(self.has_entry(self.chief))
        self.assertFalse(os.path.exists(os.path.join(self.bot_h, ".claude")))
        self.assertNotIn("Hidden bot", json.dumps(self.lines()))
        self.assertEqual([b["name"] for b in ds.mausbot_bots()], ["Shop bot", "Mail bot", "Chief"])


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
        for folder in (self.bot_a, self.bot_b, self.chief):
            self.assertTrue(self.has_entry(folder), folder)
        self.assertEqual(srv.patches(), [{"features": {"claudeUserMcp": True}}])
        self.assertIn(SET_UP.format(names="Shop bot, Mail bot, Chief"), json.dumps(self.stop()))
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
