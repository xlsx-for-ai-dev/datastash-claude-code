#!/usr/bin/env python3
"""Offline tests for XLI-645: the plugin finds Claude Code's config folder the way Claude Code does, $CLAUDE_CONFIG_DIR
when set (non-empty, absolute after ~ expansion), else ~/.claude. A tester runs two Claude Code accounts on one
computer (the default ~/.claude, and a work account with CLAUDE_CONFIG_DIR=~/.claude-ms); every Claude Code path the
plugin uses (settings.json, plugins/, projects/, skills/, agents/, the needs-auth cache, and the user MCP file
$CLAUDE_CONFIG_DIR/.claude.json) follows it, and the fixed `dds` launcher looks for the plugin copy under
$CLAUDE_CONFIG_DIR/plugins first, then ~/.claude/plugins.
- env unset or empty: every path resolves under HOME/.claude and HOME/.claude.json, as before;
- env set to HOME/.claude-ms (or "~/.claude-ms"): every path resolves there, and nothing under HOME/.claude is read or
  written (HOME/.claude is made read-only and holds files that would change the answers if read);
- the launcher: a copy only under $CLAUDE_CONFIG_DIR/plugins is found; with copies in both, that one wins;
- CLAUDE_CODE_PLUGIN_CACHE_DIR still wins for the plugins folder;
- a source check: no ".claude" join on the home folder is left outside the helpers.
Each case loads the plugin script fresh with its own HOME and environment (in this process: test/harness.py refuses a
process started with CLAUDE_CONFIG_DIR outside the throwaway folder, which the env-unset case needs).
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_claude_config_dir.py"""
import contextlib
import importlib.machinery
import importlib.util
import itertools
import json
import os
import re
import stat
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402

BIN = os.path.join(os.path.dirname(HERE), "plugins", "datastash", "scripts", "datastash")
ENV_KEYS = ("HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_PLUGIN_CACHE_DIR", "CLAUDE_PLUGIN_ROOT", "DATASTASH_RUN_ROOT",
            "CLAUDE_PROJECT_DIR", "DISABLE_UPDATES", "DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")
_n = itertools.count()
UNSET = object()


@contextlib.contextmanager
def env(home, cfg=UNSET, cache=None):
    """HOME=home; CLAUDE_CONFIG_DIR unset (UNSET) or set to cfg (an empty string counts); everything else cleared."""
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    for k in ENV_KEYS:
        os.environ.pop(k, None)
    os.environ["HOME"] = home
    if cfg is not UNSET:
        os.environ["CLAUDE_CONFIG_DIR"] = cfg
    if cache:
        os.environ["CLAUDE_CODE_PLUGIN_CACHE_DIR"] = cache
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def load():
    """The plugin script, loaded fresh under the current environment."""
    name = f"ds_cfgdir_{next(_n)}"
    loader = importlib.machinery.SourceFileLoader(name, BIN)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


def launcher(ds):
    """The fixed `dds` launcher's text, run as a module (not as the program), so its own functions can be called."""
    ns = {"__name__": "ds_launcher", "__file__": os.path.join(ds.CONF, "bin", "datastash")}
    exec(compile(ds.FIXED_LAUNCHER_TEXT, "ds_launcher", "exec"), ns)
    return ns


def plugin_copy(claude_dir, version="1.0.1"):
    """A whole plugin copy in Claude Code's cache under claude_dir, named by its installed_plugins.json."""
    root = os.path.join(claude_dir, "plugins", "cache", "datastash", "datastash", version)
    os.makedirs(os.path.join(root, "scripts"))
    os.makedirs(os.path.join(root, ".claude-plugin"))
    with open(os.path.join(root, "scripts", "datastash"), "w") as f:
        f.write("# a plugin copy\n")
    with open(os.path.join(root, ".claude-plugin", "plugin.json"), "w") as f:
        json.dump({"name": "datastash", "version": version}, f)
    with open(os.path.join(claude_dir, "plugins", "installed_plugins.json"), "w") as f:
        json.dump({"plugins": {"datastash@datastash": [{"version": version, "installPath": root}]}}, f)
    return os.path.realpath(root)


class Base(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(harness.tmpdir(self, prefix="home-"))
        self.default = os.path.join(self.home, ".claude")
        self.ms = os.path.join(self.home, ".claude-ms")
        self.other_root = harness.tmpdir(self, prefix="notinstalled-")  # a plugin copy not in any Claude Code cache

    def paths(self, ds):
        """Every Claude Code path the plugin uses, as this loaded copy resolves it."""
        return {
            "helper": ds.claude_folder(ds.HOME)[0],
            "CLAUDE_DIR": ds.CLAUDE_DIR,
            "user config": ds.CLAUDE_USER_CONFIG,
            "skills": ds.SKILLS_DIR,
            "claude dirs": ds._claude_dirs(),
            "home dir": ds.claude_home_dir(self.other_root),
            "plugins": ds.claude_plugins_dir(self.other_root),
            "settings": ds._settings_files(None)[0],
            "autoupdate": [f for f, _ in ds._autoupdate_files()],
            "projects": ds._tpc_projects_root(),
        }

    def expect(self, d, user_config):
        r = os.path.realpath(d)
        return {
            "helper": d, "CLAUDE_DIR": d, "user config": user_config, "skills": os.path.join(d, "skills"),
            "claude dirs": [d], "home dir": d, "plugins": os.path.join(d, "plugins"),
            "settings": os.path.join(d, "settings.json"),
            "autoupdate": [os.path.join(d, "settings.json"), os.path.join(d, "plugins", "known_marketplaces.json")],
            "projects": os.path.join(r, "projects"),
        }


class Unset(Base):
    def test_env_unset_every_path_is_home_dot_claude(self):
        with env(self.home):
            ds = load()
            self.assertEqual(self.paths(ds), self.expect(self.default, os.path.join(self.home, ".claude.json")))

    def test_env_empty_is_unset(self):
        with env(self.home, ""):
            ds = load()
            self.assertEqual(self.paths(ds), self.expect(self.default, os.path.join(self.home, ".claude.json")))


class Set(Base):
    def setUp(self):
        super().setUp()
        # HOME/.claude holds what would change the answers if the plugin read it: auto-update turned off, an own skill
        os.makedirs(os.path.join(self.default, "skills", "homeonly"))
        with open(os.path.join(self.default, "skills", "homeonly", "SKILL.md"), "w") as f:
            f.write("# home only\n")
        with open(os.path.join(self.default, "settings.json"), "w") as f:
            json.dump({"env": {"DISABLE_AUTOUPDATER": "1"}}, f)
        os.makedirs(os.path.join(self.ms, "skills", "msonly"))
        with open(os.path.join(self.ms, "skills", "msonly", "SKILL.md"), "w") as f:
            f.write("# ms only\n")
        with open(os.path.join(self.ms, "settings.json"), "w") as f:
            json.dump({}, f)
        self.before = self.snapshot()
        for d, _, _ in os.walk(self.default):
            os.chmod(d, stat.S_IRUSR | stat.S_IXUSR)  # read-only: a write there fails
        self.addCleanup(lambda: [os.chmod(d, stat.S_IRWXU) for d, _, _ in os.walk(self.default)])

    def snapshot(self):
        out = {}
        for d, _, files in os.walk(self.default):
            for n in files:
                p = os.path.join(d, n)
                with open(p, "rb") as f:
                    out[p] = f.read()
        return out

    def test_env_set_every_path_follows_it(self):
        with env(self.home, self.ms):
            ds = load()
            self.assertEqual(self.paths(ds), self.expect(self.ms, os.path.join(self.ms, ".claude.json")))

    def test_tilde_is_expanded(self):
        with env(self.home, "~/.claude-ms"):
            ds = load()
            self.assertEqual(self.paths(ds), self.expect(self.ms, os.path.join(self.ms, ".claude.json")))

    def test_nothing_under_home_dot_claude_is_read_or_written(self):
        with env(self.home, self.ms):
            ds = load()
            self.assertFalse(ds.autoupdate_env_off())  # HOME/.claude/settings.json's env is not read
            self.assertTrue(ds.clean_own_skill({"skill": "msonly"}, cwd=self.other_root))
            self.assertFalse(ds.clean_own_skill({"skill": "homeonly"}, cwd=self.other_root))
            self.assertEqual(ds.recent_folders(), [])
            ds.clear_connector_auth_mark(signed_in_now=True)
        self.assertEqual(self.snapshot(), self.before)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude.json")))

    def test_env_unset_reads_home_dot_claude(self):  # the same files, read when the env is unset (the control)
        with env(self.home):
            ds = load()
            self.assertTrue(ds.autoupdate_env_off())
            self.assertTrue(ds.clean_own_skill({"skill": "homeonly"}, cwd=self.other_root))
            self.assertFalse(ds.clean_own_skill({"skill": "msonly"}, cwd=self.other_root))

    def test_plugin_cache_dir_still_wins(self):
        cache = os.path.join(self.home, "plugin-cache")
        with env(self.home, self.ms, cache=cache):
            ds = load()
            self.assertEqual(ds.claude_plugins_dir(self.other_root), cache)
            self.assertEqual(ds.CLAUDE_DIR, self.ms)


class Launcher(Base):
    def find(self):
        with env(self.home):
            ds = load()
        return launcher(ds)["find_root"]

    def test_copy_only_under_config_dir_is_found(self):
        find = self.find()
        root = plugin_copy(self.ms)
        with env(self.home, self.ms):
            self.assertEqual(find(), root)
        with env(self.home):
            self.assertIsNone(find())  # unset: ~/.claude only, as before

    def test_config_dir_copy_wins_over_home(self):
        find = self.find()
        home_root = plugin_copy(self.default, "1.0.2")
        ms_root = plugin_copy(self.ms, "1.0.1")
        with env(self.home, self.ms):
            self.assertEqual(find(), ms_root)
        with env(self.home):
            self.assertEqual(find(), home_root)
        with env(self.home, ""):
            self.assertEqual(find(), home_root)

    def test_home_copy_found_when_config_dir_has_none(self):
        find = self.find()
        home_root = plugin_copy(self.default)
        with env(self.home, self.ms):
            self.assertEqual(find(), home_root)

    def test_run_root_still_first(self):
        find = self.find()
        plugin_copy(self.ms, "1.0.1")
        run_root = plugin_copy(os.path.join(self.home, "elsewhere"), "1.0.3")
        with env(self.home, self.ms):
            os.environ["DATASTASH_RUN_ROOT"] = run_root
            self.assertEqual(find(), run_root)


class Source(unittest.TestCase):
    def test_no_home_dot_claude_join_outside_the_helpers(self):
        with open(BIN) as f:
            lines = f.read().splitlines()
        join = re.compile(r'os\.path\.join\((?:HOME|home|os\.path\.expanduser\("~"\)), "\.claude')
        allowed = {"claude_folder", "claude_user_config", "claude_dirs"}
        hits = []
        for i, line in enumerate(lines):
            if join.search(line):
                owner = next((m.group(1) for m in (re.match(r"(?:\s*|CLAUDE_FOLDER_SRC = \'\'\')def (\w+)\(", lines[k]) for k in range(i, -1, -1)) if m), None)
                hits.append((i + 1, owner))
        self.assertTrue(hits)
        self.assertEqual([h for h in hits if h[1] not in allowed], [])

    def test_env_is_documented(self):
        with open(BIN) as f:
            src = f.read()
        self.assertIn("CLAUDE_CONFIG_DIR", src)
        self.assertNotIn("the plugin reads no Claude Code env path", src)


if __name__ == "__main__":
    unittest.main()
