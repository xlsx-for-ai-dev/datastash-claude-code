#!/usr/bin/env python3
"""Offline tests for XLI-997 (XLI-401 P6a): MausBot bots on a second Claude account get datastash (the install half).
A named account is a MausBot instance in its config.json with driver "claudeAgent" and a configDir that does not resolve
to the main Claude folder, used by a bot that is not the Chief (bots.json modelSelection.instanceId). The typed install,
in the detached checker only, runs Claude Code's own plugin commands for each named account, with CLAUDE_CONFIG_DIR = the
account's real path and cwd = the plugin's own state folder (never a bot folder):
  claude plugin marketplace add xlsx-for-ai-dev/datastash-claude-code   (only when the account lacks the marketplace)
  claude plugin install datastash@datastash --scope user
and records {"plugin", "marketplace", "name"} per account next to XLI-999's record keys. An account that already has
datastash costs no call; a recorded account is skipped only when its record says plugin true. claude missing or failing:
one fixed line, the rest of the install goes on. Nothing of MausBot's config.json but driver, name and folder is read.
XLI-1056 (P6b, class TakeBack): uninstall takes back exactly what the record says the install added, per recorded
account with CLAUDE_CONFIG_DIR = the account and cwd = the plugin's state folder (never a bot folder):
  claude plugin uninstall datastash@datastash --scope user   (record plugin true, still listed)
  claude plugin marketplace remove datastash                  (record marketplace true, still known, no "@datastash"
                                                               plugin left there, and never after a failed uninstall)
An account that could not be cleaned is kept in the record (with 999's "mcp") and named in one line.
The `claude` these tests run is a fake: an executable test script in a made-up temp bin folder first on PATH (call log,
writes known_marketplaces.json / installed_plugins.json, FAKE_CLAUDE_FAIL "add", "install", "uninstall" or "remove" makes
that call exit 1, only for the account FAKE_CLAUDE_FAIL_DIR when set). Its uninstall run from a folder with
.claude/settings.json empties that file's enabledPlugins (the spike's trap).
The real Claude Code is never run; every path is a made-up temp path.
Run: python3 -I test/test_mausbot_accounts.py"""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
import test_mausbot_setup as tms  # noqa: E402  (a module: its own test classes are not run again here)

p2, ds, KEY = tms.p2, tms.ds, tms.KEY
read, head, line_naming = tms.read, tms.head, tms.line_naming

SOURCE = "xlsx-for-ai-dev/datastash-claude-code"  # the README's marketplace source
ADD = ["plugin", "marketplace", "add", SOURCE]
INSTALL = ["plugin", "install", "datastash@datastash", "--scope", "user"]
UNINSTALL = ["plugin", "uninstall", "datastash@datastash", "--scope", "user"]  # XLI-1056
REMOVE = ["plugin", "marketplace", "remove", "datastash"]  # XLI-1056

ACCT_WORK = "claude-1a1a1a1a-0000-4000-8000-00000000a001"
ACCT_CHIEF = "claude-2b2b2b2b-0000-4000-8000-00000000a002"
ACCT_PLAIN = "claude-3c3c3c3c-0000-4000-8000-00000000a003"
ACCT_HOME = "claude-4d4d4d4d-0000-4000-8000-00000000a004"
ACCT_TILDE = "claude-5e5e5e5e-0000-4000-8000-00000000a005"
ACCT_OWN = "claude-6f6f6f6f-0000-4000-8000-00000000a006"
ACCT_HAD = "claude-7a7a7a7a-0000-4000-8000-00000000a007"
BOT_D = "d1d1d1d1-0000-4000-8000-0000000000d1"
BOT_E = "e2e2e2e2-0000-4000-8000-0000000000e2"
BOT_F = "f3f3f3f3-0000-4000-8000-0000000000f3"

ACCOUNT_LINE_WORDS = "Claude accounts"  # in both DRAFT account lines; no line before the build has it

FAKE_CLAUDE = '''#!{python}
"""A fake Claude Code for XLI-997's tests: logs each call, writes the plugin files a real call would write."""
import json
import os
import sys

KEY = {key!r}
args = sys.argv[1:]
d = os.environ.get("CLAUDE_CONFIG_DIR")
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": args, "config_dir": d, "cwd": os.getcwd(),
                        "key_seen": any(KEY in v for v in os.environ.values())}}) + "\\n")
fail = os.environ.get("FAKE_CLAUDE_FAIL", "")
if os.environ.get("FAKE_CLAUDE_FAIL_DIR") and os.environ["FAKE_CLAUDE_FAIL_DIR"] != d:
    fail = ""
plugins = os.path.join(d, "plugins") if d else None


def put(name, obj):
    os.makedirs(plugins, exist_ok=True)
    with open(os.path.join(plugins, name), "w") as f:
        json.dump(obj, f)


def get(name):
    try:
        with open(os.path.join(plugins, name)) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {{}}
    return got if isinstance(got, dict) else {{}}


if plugins and args[:2] == ["plugin", "uninstall"]:
    if fail == "uninstall":
        sys.exit(1)
    here = os.path.join(os.getcwd(), ".claude", "settings.json")  # the spike's trap: the cwd's enabledPlugins emptied
    try:
        with open(here) as f:
            obj = json.load(f)
        if isinstance(obj, dict) and "enabledPlugins" in obj:
            obj["enabledPlugins"] = {{}}
            with open(here, "w") as f:
                json.dump(obj, f)
    except (OSError, ValueError):
        pass
    got = get("installed_plugins.json")
    if isinstance(got.get("plugins"), dict):
        got["plugins"].pop(args[2], None)
        put("installed_plugins.json", got)
elif plugins and args[:3] == ["plugin", "marketplace", "remove"]:
    if fail == "remove":
        sys.exit(1)
    got = get("known_marketplaces.json")
    got.pop(args[3], None)
    put("known_marketplaces.json", got)
elif plugins and args[:3] == ["plugin", "marketplace", "add"]:
    if fail == "add":
        sys.exit(1)
    put("known_marketplaces.json", {{"datastash": {{"source": {{"source": "github", "repo": args[3]}},
                                                  "installLocation": os.path.join(plugins, "marketplaces", "datastash")}}}})
elif plugins and args[:2] == ["plugin", "install"]:
    if fail == "install":
        sys.exit(1)
    put("installed_plugins.json", {{"version": 2, "plugins": {{args[2]: [{{
        "scope": "user", "version": "9.9.9",
        "installPath": os.path.join(plugins, "cache", "datastash", "datastash", "9.9.9")}}]}}}})
sys.exit(0)
'''


class AccountsBase(tms.MausMixin, p2.Base):
    """On the computer's live sign-in: MausBot bots on Claude accounts, the fake claude (setup and helpers only)."""

    def setUp(self):
        super().setUp()
        self.maus_setup()
        envs = ("PATH", "FAKE_CLAUDE_LOG", "FAKE_CLAUDE_FAIL", "FAKE_CLAUDE_FAIL_DIR", "CLAUDE_CONFIG_DIR")
        saved = {k: os.environ.get(k) for k in envs}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in saved.items()])
        os.environ.pop("FAKE_CLAUDE_FAIL", None)
        os.environ.pop("FAKE_CLAUDE_FAIL_DIR", None)
        tmp = os.path.realpath(harness.tmpdir(self, prefix="fake-claude-"))
        self.fake_bin, self.no_bin = os.path.join(tmp, "bin"), os.path.join(tmp, "empty-bin")
        os.makedirs(self.fake_bin)
        os.makedirs(self.no_bin)
        self.fake = os.path.join(self.fake_bin, "claude")
        with open(self.fake, "w") as f:
            f.write(FAKE_CLAUDE.format(python=sys.executable, key=KEY))
        os.chmod(self.fake, 0o755)
        self.log = os.path.join(tmp, "calls.jsonl")
        os.environ["FAKE_CLAUDE_LOG"] = self.log
        # only the fake on PATH: never a real Claude Code (its own folder is not put on PATH)
        self.rest_path = [os.path.dirname(os.path.realpath(sys.executable)), "/usr/bin", "/bin"]
        os.environ["PATH"] = os.pathsep.join([self.fake_bin] + self.rest_path)
        # the harness refuses to start anything named claude; this test's own fake (this exact path) may start
        guard = subprocess.Popen.__init__
        self.addCleanup(setattr, subprocess.Popen, "__init__", guard)
        me = self.fake

        def init(popen, args, *a, **k):
            argv0 = args if isinstance(args, str) else (list(args)[0] if args else "")
            if argv0 == me:
                env = os.environ if k.get("env") is None else k["env"]
                for name in ("HOME", "CLAUDE_CONFIG_DIR", "DATASTASH_CONFIG_DIR"):
                    if name in env and not harness._under_tmp(env[name]):
                        raise harness._breach(f"the fake claude started with {name} outside the throwaway folder")
                return harness._real_popen_init(popen, args, *a, **k)
            return guard(popen, args, *a, **k)
        subprocess.Popen.__init__ = init
        self.work = self.account_dir("work-acct-")

    # -- helpers
    def account_dir(self, prefix):
        return os.path.realpath(harness.tmpdir(self, prefix=prefix))

    def no_claude(self):
        os.environ["PATH"] = os.pathsep.join([self.no_bin] + self.rest_path)
        self.assertIsNone(shutil.which("claude"))

    def accounts(self, instances, uses, more=()):
        """MausBot's config.json: its made-up key plus these instances (the default "claude" instance too);
        bots.json as set up, each bot on the instance uses[bot id] (none: no modelSelection), plus `more` rows."""
        inst = {"claude": {"driver": "claudeAgent", "displayName": "Claude", "config": {}}}
        inst.update(instances)
        with open(os.path.join(self.omb, "config.json"), "w") as f:
            json.dump({"apiKey": KEY, "token": KEY, "instances": inst}, f)
        rows = [{"id": tms.BOT_A, "name": "Shop bot", "cwd": self.bot_a, "threadId": "t1"},
                {"id": tms.BOT_B, "name": "Mail bot", "cwd": self.bot_b},
                {"id": tms.BOT_C, "name": "Chief", "chiefOfStaff": True},
                {"id": tms.BOT_H, "name": "Hidden bot", "cwd": self.bot_h, "hidden": True}] + list(more)
        for r in rows:
            if uses.get(r["id"]):
                r["modelSelection"] = {"instanceId": uses[r["id"]], "model": "sonnet"}
        self.bots(rows)

    @staticmethod
    def instance(name, config_dir, **more):
        return {"driver": "claudeAgent", "displayName": name, "config": dict({"configDir": config_dir}, **more)}

    def work_on_shop_bot(self):
        self.accounts({ACCT_WORK: self.instance("Work account", self.work)}, {tms.BOT_A: ACCT_WORK})

    def install(self, **change):
        start = len(self.spawned)
        out, _pid = self.slash("/datastash:install", **change)
        with tms.loopback_only():
            self.run_checks(start)
        return out

    def lines(self):
        return ds.read_json(ds._outcome_path("s1"), {}).get("lines") or []

    def claude_calls(self):
        """The fake claude's calls, in order (self.calls is the base's datastash API call list)."""
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    def account_record(self):
        rec = self.record() or {}
        return rec.get("accounts") if isinstance(rec.get("accounts"), dict) else {}

    def line_const(self, name):
        tmpl = getattr(ds, name, None)
        self.assertIsInstance(tmpl, str, f"ds.{name} (the DRAFT line) is missing")
        return tmpl


class Accounts(AccountsBase):
    """On the computer's live sign-in: the typed /datastash:install, with MausBot bots on Claude accounts."""

    # -- the card's test title 1 (install half, reworded for route (b))
    def test_a_bot_on_a_named_mausbot_account_gets_datastash_added_to_that_account(self):
        """a bot on a named MausBot account gets datastash added to that account"""
        srv = self.mausbot()
        self.work_on_shop_bot()
        self.install()
        calls = self.claude_calls()
        self.assertEqual([c["argv"] for c in calls], [ADD, INSTALL], calls)
        bot_folders = {self.bot_a, self.bot_b, self.chief, self.bot_h}
        for c in calls:
            self.assertEqual(c["config_dir"], self.work)
            self.assertEqual(os.path.realpath(c["cwd"]), os.path.realpath(ds.STATE))
            self.assertNotIn(os.path.realpath(c["cwd"]), bot_folders)
        info = self.account_record().get(self.work)
        self.assertIsInstance(info, dict, self.record())
        self.assertEqual((info.get("plugin"), info.get("marketplace"), info.get("name")), (True, True, "Work account"))
        self.assertTrue(line_naming(self.lines(), self.line_const("MAUSBOT_ACCOUNTS_LINE"), "Work account"),
                        self.lines())
        self.assertTrue(tms.line_naming(self.lines(), ds.MAUSBOT_SET_UP_LINE, "Shop bot, Mail bot"), self.lines())
        self.no_key_anywhere(srv)

    # -- kept green (ruling 11): green before the build, must stay green
    def test_no_named_account_nothing_extra_is_written(self):
        """no named account: nothing extra is written"""
        self.mausbot()
        self.accounts({}, {tms.BOT_A: "claude", tms.BOT_B: "claude"})
        self.install()
        self.assertEqual(self.claude_calls(), [])
        rec = self.record()
        self.assertEqual(sorted(rec), ["files", "mcp", "switch_ours"])  # what XLI-999 writes: no "accounts" key
        lines = self.lines()
        self.assertNotIn(ACCOUNT_LINE_WORDS, json.dumps(lines))
        self.assertEqual([ln for ln in lines if "MausBot" in ln],
                         [ds.MAUSBOT_SET_UP_LINE.format(names="Shop bot, Mail bot")])  # XLI-999's lines only (1065: no Chief)

    def test_an_account_only_the_chief_uses_no_configdir_or_the_main_claude_folder_is_skipped(self):
        """an account only the Chief uses, no configDir, or the main Claude folder is skipped"""
        self.mausbot()
        own = self.account_dir("own-claude-")
        os.environ["CLAUDE_CONFIG_DIR"] = own  # the account the install itself runs under
        os.makedirs(os.path.join(ds.HOME, ".claude"), exist_ok=True)
        chief_acct = self.account_dir("chief-acct-")
        folders = {b: os.path.realpath(harness.tmpdir(self, prefix="bot-")) for b in (BOT_D, BOT_E, BOT_F)}
        self.accounts({ACCT_WORK: self.instance("Work account", self.work),
                       ACCT_CHIEF: self.instance("Chief account", chief_acct),
                       ACCT_PLAIN: {"driver": "claudeAgent", "displayName": "Plain account", "config": {}},
                       ACCT_HOME: self.instance("Home folder account", os.path.join(ds.HOME, ".claude")),
                       ACCT_TILDE: self.instance("Tilde account", "~/.claude"),
                       ACCT_OWN: self.instance("Own account", own)},
                      {tms.BOT_A: ACCT_WORK, tms.BOT_C: ACCT_CHIEF, tms.BOT_B: ACCT_PLAIN, BOT_D: ACCT_HOME,
                       BOT_E: ACCT_TILDE, BOT_F: ACCT_OWN},
                      more=[{"id": b, "name": f"Bot {b[:2]}", "cwd": f} for b, f in folders.items()])
        self.install()
        calls = self.claude_calls()
        self.assertTrue(calls, "the one named account (the control) got no call")
        self.assertEqual({c["config_dir"] for c in calls}, {self.work})
        self.assertEqual(sorted(self.account_record()), [self.work])
        said = json.dumps(self.lines())
        self.assertTrue(line_naming(self.lines(), self.line_const("MAUSBOT_ACCOUNTS_LINE"), "Work account"), said)
        for name in ("Chief account", "Plain account", "Home folder account", "Tilde account", "Own account"):
            self.assertNotIn(name, said)
        for d in (chief_acct, own, os.path.join(ds.HOME, ".claude")):
            self.assertFalse(os.path.exists(os.path.join(d, "plugins", "installed_plugins.json")), d)

    def test_an_account_that_already_has_datastash_is_left_alone(self):
        """an account that already has datastash is left alone"""
        self.mausbot()
        had = self.account_dir("had-acct-")
        os.makedirs(os.path.join(had, "plugins"))
        installed = {"version": 2, "plugins": {"datastash@datastash": [
            {"scope": "user", "version": "1.2.3", "installPath": os.path.join(had, "plugins", "cache", "x")}]}}
        with open(os.path.join(had, "plugins", "installed_plugins.json"), "w") as f:
            json.dump(installed, f)
        self.accounts({ACCT_HAD: self.instance("Set up account", had)}, {tms.BOT_A: ACCT_HAD})
        self.install()
        self.assertEqual(self.claude_calls(), [])
        self.assertNotIn(had, self.account_record())
        self.assertEqual(read(os.path.join(had, "plugins", "installed_plugins.json")), installed)
        self.assertTrue(line_naming(self.lines(), self.line_const("MAUSBOT_ACCOUNTS_LINE"), "Set up account"),
                        self.lines())

    def test_no_claude_command_one_line_the_rest_of_the_install_goes_on(self):
        """no claude command: one line, the rest of the install goes on"""
        self.mausbot()
        self.work_on_shop_bot()
        self.no_claude()
        self.install()
        lines = self.lines()
        failed = self.line_const("MAUSBOT_ACCOUNTS_FAILED_LINE")
        self.assertEqual(len([ln for ln in lines if ln.startswith(head(failed))]), 1, lines)
        self.assertTrue(line_naming(lines, failed, "Work account"), lines)
        for folder in (self.bot_a, self.bot_b):  # XLI-1065: not the Chief
            self.assertTrue(self.has_entry(folder), folder)
        self.assertEqual(self.mcp_servers(self.bot_b), {"datastash": self.conn})  # XLI-999's connector still set up
        self.assertTrue(line_naming(lines, ds.MAUSBOT_SET_UP_LINE, "Shop bot, Mail bot"), lines)
        self.assertNotIn("Traceback", json.dumps(lines))
        self.assertIsNot(self.account_record().get(self.work, {}).get("plugin"), True)

    def test_a_failed_account_is_tried_again_at_the_next_install(self):
        """a failed account is tried again at the next install"""
        self.mausbot()
        self.work_on_shop_bot()
        os.environ["FAKE_CLAUDE_FAIL"] = "install"
        self.install()
        self.assertEqual([c["argv"] for c in self.claude_calls()], [ADD, INSTALL])
        info = self.account_record().get(self.work)
        self.assertIsInstance(info, dict, self.record())
        self.assertEqual((info.get("plugin"), info.get("marketplace")), (False, True))
        self.assertTrue(line_naming(self.lines(), self.line_const("MAUSBOT_ACCOUNTS_FAILED_LINE"), "Work account"),
                        self.lines())
        os.environ.pop("FAKE_CLAUDE_FAIL")
        first = len(self.claude_calls())
        self.install()
        again = self.claude_calls()[first:]
        self.assertEqual([c["argv"] for c in again], [INSTALL])  # the marketplace is there: only install runs
        self.assertEqual({c["config_dir"] for c in again}, {self.work})
        info = self.account_record().get(self.work)
        self.assertEqual((info.get("plugin"), info.get("marketplace")), (True, True))

    def test_a_second_install_keeps_the_first_installs_account_record_and_999s_mcp_record(self):
        """a second install keeps the first install's account record and 999's mcp record"""
        self.mausbot()
        self.work_on_shop_bot()
        self.install()
        rec1 = self.record()
        self.assertIn(self.work, rec1.get("accounts") or {}, rec1)
        self.assertTrue(rec1.get("mcp"))
        first = len(self.claude_calls())
        self.install()
        rec2 = self.record()
        self.assertEqual(self.claude_calls()[first:], [])  # recorded with plugin true: no second call
        self.assertEqual(rec2.get("accounts"), rec1.get("accounts"))
        self.assertEqual(rec2.get("mcp"), rec1.get("mcp"))
        self.assertEqual(rec2.get("files"), rec1.get("files"))

    def test_mausbots_key_is_never_read_into_the_record_or_the_calls(self):
        """MausBot's key is never read into the record or the calls"""
        srv = self.mausbot()
        self.accounts({ACCT_WORK: self.instance("Work account", self.work, apiKey=KEY)}, {tms.BOT_A: ACCT_WORK})
        with open(os.path.join(self.omb, "config.json")) as f:
            cfg = json.load(f)
        cfg["instances"][ACCT_WORK]["environment"] = {"ANTHROPIC_API_KEY": KEY}
        with open(os.path.join(self.omb, "config.json"), "w") as f:
            json.dump(cfg, f)
        self.install()
        calls = self.claude_calls()
        self.assertTrue(calls, "the named account got no call")
        with open(self.log) as f:
            self.assertNotIn(KEY, f.read())
        for c in calls:
            self.assertNotIn(KEY, json.dumps(c["argv"]) + str(c["config_dir"]) + c["cwd"])
            self.assertIs(c["key_seen"], False)
        self.assertNotIn(KEY, json.dumps(self.record()))
        self.assertNotIn(KEY, json.dumps(self.lines()))
        self.no_key_anywhere(srv)


class TakeBack(AccountsBase):
    """XLI-1056 (P6b): uninstall takes datastash back out of the second Claude accounts the install added it to."""

    def take_back(self):
        """The uninstall (MausMixin's run: the main account's own plugin steps faked ok); its lines, its run and the
        fake claude's calls made during it."""
        first = len(self.claude_calls())
        lines, _steps, run = self.uninstall()
        return lines, run, self.claude_calls()[first:]

    def by_account(self, calls):
        out = {}
        for c in calls:
            out.setdefault(c["config_dir"], []).append(c["argv"])
        return out

    def plugin_file(self, d, name):
        return os.path.join(d, "plugins", name)

    def left_line(self):
        return self.line_const("MAUSBOT_ACCOUNTS_LEFT_LINE")

    # -- the card's test title 1 (uninstall half, reworded)
    def test_a_bot_on_a_named_mausbot_account_loses_datastash_at_uninstall(self):
        """a bot on a named MausBot account loses datastash at uninstall"""
        self.mausbot()
        self.work_on_shop_bot()
        self.install()
        info = self.account_record().get(self.work)
        self.assertEqual((info or {}).get("plugin"), True, self.record())  # P6a's install added both
        self.assertEqual((info or {}).get("marketplace"), True, self.record())
        lines, run, calls = self.take_back()
        self.assertEqual([c["argv"] for c in calls], [UNINSTALL, REMOVE], calls)
        bot_folders = {self.bot_a, self.bot_b, self.chief, self.bot_h}
        for c in calls:
            self.assertEqual(c["config_dir"], self.work)
            self.assertEqual(os.path.realpath(c["cwd"]), os.path.realpath(ds.STATE))
            self.assertNotIn(os.path.realpath(c["cwd"]), bot_folders)
        # the bot folders' settings end exactly as XLI-999's bot-folder take-back leaves them (the trap empties them)
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)
        self.assertEqual(read(self.settings(self.bot_b)), {})  # XLI-1065: the Chief has no settings file now
        self.assertNotIn("datastash@datastash", read(self.plugin_file(self.work, "installed_plugins.json"))["plugins"])
        self.assertNotIn("datastash", read(self.plugin_file(self.work, "known_marketplaces.json")))
        self.assertEqual(run["state"], "done")
        self.assertNotIn(ACCOUNT_LINE_WORDS, json.dumps(lines))
        self.assertIsNone(self.record())  # nothing of any key left

    # -- kept green (ruling 11): green before the build, must stay green
    def test_an_account_the_person_set_up_himself_is_left_alone(self):
        """an account the person set up himself is left alone"""
        self.mausbot()
        had = self.account_dir("had-acct-")
        os.makedirs(os.path.join(had, "plugins"))
        installed = {"version": 2, "plugins": {"datastash@datastash": [
            {"scope": "user", "version": "1.2.3", "installPath": os.path.join(had, "plugins", "cache", "x")}]}}
        known = {"datastash": {"source": {"source": "github", "repo": SOURCE}}}
        with open(self.plugin_file(had, "installed_plugins.json"), "w") as f:
            json.dump(installed, f)
        with open(self.plugin_file(had, "known_marketplaces.json"), "w") as f:
            json.dump(known, f)
        before = {n: tms.raw(self.plugin_file(had, n)) for n in ("installed_plugins.json", "known_marketplaces.json")}
        self.accounts({ACCT_HAD: self.instance("Set up account", had), ACCT_WORK: self.instance("Work account", self.work)},
                      {tms.BOT_A: ACCT_HAD, tms.BOT_B: ACCT_WORK})
        self.install()
        got = self.by_account(self.claude_calls())
        self.assertEqual(got.get(self.work), [ADD, INSTALL])  # the control: the other account was set up
        self.assertNotIn(had, got)
        _lines, run, calls = self.take_back()
        self.assertNotIn(had, self.by_account(calls), calls)
        self.assertEqual(run["state"], "done")
        for n, b in before.items():
            self.assertEqual(tms.raw(self.plugin_file(had, n)), b, n)

    def test_a_marketplace_the_person_added_himself_stays(self):
        """a marketplace the person added himself stays (ruling 13: also never with another "@datastash" plugin left in
        that account, and never after a failed plugin uninstall)"""
        self.mausbot()
        own = self.account_dir("own-market-acct-")  # the person added the marketplace before the install
        os.makedirs(os.path.join(own, "plugins"))
        with open(self.plugin_file(own, "known_marketplaces.json"), "w") as f:
            json.dump({"datastash": {"source": {"source": "github", "repo": SOURCE}}}, f)
        other = self.account_dir("other-plugin-acct-")  # the install added the marketplace; he adds a plugin of it
        broken = self.account_dir("broken-acct-")  # the install added both; the plugin uninstall fails there
        bot_d = os.path.realpath(harness.tmpdir(self, prefix="bot-"))
        self.accounts({ACCT_OWN: self.instance("Own market account", own),
                       ACCT_WORK: self.instance("Other plugin account", other),
                       ACCT_PLAIN: self.instance("Broken account", broken)},
                      {tms.BOT_A: ACCT_OWN, tms.BOT_B: ACCT_WORK, BOT_D: ACCT_PLAIN},
                      more=[{"id": BOT_D, "name": "Bot d1", "cwd": bot_d}])
        self.install()
        got = self.by_account(self.claude_calls())
        self.assertEqual((got.get(own), got.get(other), got.get(broken)), ([INSTALL], [ADD, INSTALL], [ADD, INSTALL]))
        rec = self.account_record()
        self.assertEqual([(rec.get(d) or {}).get("marketplace") for d in (own, other, broken)], [False, True, True], rec)
        inst = read(self.plugin_file(other, "installed_plugins.json"))
        inst["plugins"]["sheets@datastash"] = [{"scope": "user", "version": "1.0.0", "installPath": "/x"}]
        with open(self.plugin_file(other, "installed_plugins.json"), "w") as f:
            json.dump(inst, f)
        os.environ["FAKE_CLAUDE_FAIL"], os.environ["FAKE_CLAUDE_FAIL_DIR"] = "uninstall", broken
        _lines, run, calls = self.take_back()
        got = self.by_account(calls)
        self.assertEqual((got.get(own), got.get(other), got.get(broken)), ([UNINSTALL], [UNINSTALL], [UNINSTALL]),
                         calls)
        for d in (own, other, broken):
            self.assertIn("datastash", read(self.plugin_file(d, "known_marketplaces.json")), d)
        self.assertNotIn("datastash@datastash", read(self.plugin_file(own, "installed_plugins.json"))["plugins"])
        self.assertIn("sheets@datastash", read(self.plugin_file(other, "installed_plugins.json"))["plugins"])
        self.assertEqual(run["state"], "done")
        self.assertEqual(sorted(self.account_record()), [broken])  # the failed one is kept for a later run

    def test_uninstall_with_no_claude_command_still_finishes_and_keeps_the_account_and_999s_mcp_record(self):
        """uninstall with no claude command still finishes and keeps the account and 999's mcp record"""
        self.mausbot()
        self.work_on_shop_bot()
        self.install()
        rec = self.record()
        self.assertTrue(rec.get("mcp"), rec)
        info = (rec.get("accounts") or {}).get(self.work)
        self.assertIsInstance(info, dict, rec)
        self.no_claude()
        lines, run, calls = self.take_back()
        self.assertEqual(calls, [])
        self.assertEqual(run["state"], "done")
        self.assertNotIn("Traceback", json.dumps(lines))
        left = self.left_line()
        self.assertEqual(len([ln for ln in lines if ln.startswith(head(left))]), 1, lines)
        self.assertTrue(line_naming(lines, left, "Work account"), lines)
        self.assertEqual(read(self.settings(self.bot_a)), self.a_before)  # XLI-999's take-back still ran
        self.assertEqual(read(self.mcp_file(self.bot_a)), self.a_mcp_before)
        after = self.record()
        self.assertIsInstance(after, dict, "the record was dropped with an account left")
        self.assertEqual((after.get("accounts") or {}).get(self.work), info)
        self.assertEqual(after.get("mcp"), rec["mcp"])

    def test_uninstall_twice_runs_no_second_claude_call(self):
        """uninstall twice runs no second claude call"""
        self.mausbot()
        self.work_on_shop_bot()
        self.install()
        _lines, _run, calls = self.take_back()
        self.assertTrue(calls, "the first uninstall made no claude call (the control)")
        files = {n: tms.raw(self.plugin_file(self.work, n)) for n in ("installed_plugins.json", "known_marketplaces.json")}
        _lines, run, again = self.take_back()
        self.assertEqual(again, [])
        self.assertEqual(run["state"], "done")
        first = len(self.claude_calls())
        self.assertEqual(ds._un_mausbot({}), "ok")  # the step itself again (a stopped run re-runs every step)
        self.assertEqual(self.claude_calls()[first:], [])
        for n, b in files.items():
            self.assertEqual(tms.raw(self.plugin_file(self.work, n)), b, n)


if __name__ == "__main__":
    unittest.main()
