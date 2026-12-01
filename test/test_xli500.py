#!/usr/bin/env python3
"""Offline tests for XLI-500 (plugin 1.0.66): an install or update leaves exactly ONE datastash copy.
- Self-update keeps the user-scope copy at the newest reviewed release (the same release, pin, hour and off rules) and
  removes every other copy (local scope, project scope wherever the list names one) with Claude Code's own
  `claude plugin uninstall datastash@datastash --scope S --keep-data`, run in that project's folder.
- No user copy but a project or local one: the user copy is installed first, then the others go.
- A copy is removed only while the user copy is listed at the release: the last copy is never removed.
- An admin's managed copy, another user's folder and a folder that is gone are left, with why; doctor names each one
  it could not remove with the exact fix.
- A project-scope removal tells the person once which folder's settings file changed (session start or install).
- Old datastash cache folders: only the newest and the running one are kept; no other plugin's cache is read.
- The same copies are tried again only after the hour (no check at every start).
No network, no Claude Code run (faked); a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli500.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds, TMP  # noqa: E402
from test_selfupdate import catalog, A, B  # noqa: E402
import test_xli475  # noqa: E402
import harness  # noqa: E402

PID = "datastash@datastash"
UNINSTALL = f"plugin uninstall {PID} --scope {{}} --keep-data"


class OneCopy(test_xli475.Scopes):
    def setUp(self):
        super().setUp()
        self.loc = os.path.join(self.top, "loc")
        os.makedirs(self.loc)
        if os.path.exists(ds.COPIES_TOLD_FILE):
            os.replace(ds.COPIES_TOLD_FILE, ds.COPIES_TOLD_FILE + f".old-{id(self)}")

    def local(self, v, path=None):
        return {"scope": "local", "version": v, "projectPath": path or self.loc}

    def runs(self):
        return [c for c in self.calls if c[0] != "ls-remote"]

    def scopes(self):
        return [(e["scope"], e["version"]) for e in self.entries()]

    # the owner's cases
    def test_three_copies_leave_one_user_copy_at_the_release(self):
        self.write(self.project("1.0.29"), self.local("1.0.29"), self.user("1.0.54"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.runs(), [
            ("plugin marketplace update datastash", None),
            (f"plugin update {PID} --scope user", ds.HOME),
            (UNINSTALL.format("project"), self.proj),
            (UNINSTALL.format("local"), self.loc)])
        self.assertEqual(self.scopes(), [("user", "1.0.56")])
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        self.assertEqual([r["result"] for r in st["scopes"]], ["updated", "removed", "removed"])
        self.assertEqual(st["scopes"][1]["settings"], os.path.join(self.proj, ".claude", "settings.json"))
        self.assertEqual(st["scopes"][2]["settings"], os.path.join(self.loc, ".claude", "settings.local.json"))

    def test_no_user_copy_is_installed_first_then_the_others_go(self):
        self.user_on(None)  # no user copy: no settings line yet; Claude Code's install turns it on
        self.write(self.project("1.0.29"), self.local("1.0.30"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.runs(), [
            ("plugin marketplace update datastash", None),
            (f"plugin install {PID} --scope user", ds.STATE),
            (UNINSTALL.format("project"), self.proj),
            (UNINSTALL.format("local"), self.loc)])
        self.assertEqual(self.scopes(), [("user", "1.0.56")])

    def test_a_failed_user_install_removes_nothing(self):
        self.write(self.project("1.0.29"))
        self.fail_scope = "user"
        self.assertEqual(ds.self_update(now=1000), "update-failed")
        self.assertFalse([c for c in self.calls if "uninstall" in c[0]])
        self.assertEqual(self.scopes(), [("project", "1.0.29")])

    def test_the_last_copy_is_never_removed_even_if_the_user_copy_vanishes(self):
        self.write(self.user("1.0.56"), self.project("1.0.29"), self.local("1.0.29"))
        real = self.fake_claude

        def claude(args, cwd=None):  # the user copy goes away while the pass runs (another process)
            rc = real(args, cwd)
            if args[1] == "uninstall":
                self.write(*[e for e in self.entries() if e["scope"] != "user"])
            return rc
        self.patch("_run_claude", claude)
        ds.self_update(now=1000)
        self.assertEqual(len([c for c in self.calls if "uninstall" in c[0]]), 1)
        self.assertEqual(self.scopes(), [("local", "1.0.29")])
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        self.assertIn("never removes the last copy", st["scopes"][-1]["why"])

    def test_pin_mismatch_and_no_release_remove_nothing(self):
        self.write(self.user("1.0.54"), self.project("1.0.29"))
        self.patch("marketplace_catalog", lambda: catalog("v1.0.56", A))
        self.assertEqual(ds.self_update(now=1000), "pin-mismatch")
        self.patch("_ls_remote", lambda repo=ds.RELEASE_REPO: None)
        self.assertEqual(ds.self_update(now=1000 + ds.SELF_UPDATE_EVERY), "no-release")
        self.assertFalse([c for c in self.calls if "uninstall" in c[0] or c[0].startswith("plugin update")])
        self.assertEqual(len(self.entries()), 2)

    def test_off_switch_changes_nothing(self):
        self.write(self.user("1.0.54"), self.project("1.0.29"), self.local("1.0.29"))
        ds.set_self_update(False)
        self.assertEqual(ds.self_update(now=1000), "off")
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.entries()), 3)

    def test_an_admins_copy_is_never_removed_and_no_user_copy_is_added_beside_it(self):
        self.write({"scope": "managed", "version": "1.0.56"})
        self.assertIsNone(ds.scopes_signature())
        self.assertEqual(ds.self_update(now=1000), "current")
        self.write({"scope": "managed", "version": "1.0.56"}, self.user("1.0.56"))
        self.assertEqual(ds.self_update(now=1000 + ds.SELF_UPDATE_EVERY), "current")
        self.assertEqual(self.runs(), [])

    def test_another_users_folder_and_a_gone_folder_are_left_with_why(self):
        gone = os.path.join(self.top, "gone")
        self.write(self.user("1.0.56"), self.project("1.0.29", gone), self.local("1.0.29"))
        mine = ds.scope_blocked

        def blocked(e, plugins):
            if e.get("projectPath") == self.loc:
                return f"its project folder ({self.loc}) belongs to another user; that user can update it"
            return mine(e, plugins)
        self.patch("scope_blocked", blocked)
        self.assertEqual(ds.self_update(now=1000), "left")
        self.assertEqual(self.runs(), [])
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        whys = [r["why"] for r in st["scopes"]]
        self.assertIn("is gone, and Claude Code's uninstall runs only in that folder", whys[0])
        self.assertIn("that user can remove it", whys[1])
        lines = ds.version_lines("1.0.56", "1.0.56", self.top, heal=lambda: "recent")
        prob = [t for k, t in lines if k == "problem"]
        fixes = [t for k, t in lines if k == "fix"]
        self.assertEqual(len(prob), 1)
        self.assertIn("should be removed", prob[0])
        self.assertIn("that user can remove it", prob[0])
        self.assertEqual(fixes, [f"mkdir -p {gone} && cd {gone} && claude plugin uninstall {PID} --scope project "
                                 "--keep-data"])  # another user's folder: no command for this user

    # review H1: a user copy that is listed but turned off never lets another copy go
    def test_user_copy_off_or_without_its_line_keeps_the_project_and_local_copies(self):
        for value in (False, None):
            for scope in ("project", "local"):
                with self.subTest(user=value, scope=scope):
                    self.calls[:] = []
                    if os.path.exists(ds.SELF_UPDATE_FILE):
                        os.replace(ds.SELF_UPDATE_FILE, ds.SELF_UPDATE_FILE + f".old-{value}-{scope}")
                    self.user_on(value)
                    other = self.project("1.0.29") if scope == "project" else self.local("1.0.29")
                    self.write(self.user("1.0.56"), other)
                    self.assertEqual(ds.self_update(now=1000), "left")
                    self.assertFalse([c for c in self.calls if "uninstall" in c[0]])
                    self.assertEqual(len(self.entries()), 2)
                    st = ds.read_json(ds.SELF_UPDATE_FILE, {})
                    self.assertIn("the user copy is turned off", st["scopes"][0]["why"])
                    self.assertIsNone(ds.removed_copies_line())
                    lines = ds.version_lines("1.0.56", "1.0.56", self.top, heal=lambda: "recent")
                    prob = [t for k, t in lines if k == "problem"]
                    self.assertEqual(len(prob), 1)
                    self.assertIn("the user copy is turned off", prob[0])
                    fixes = [t for k, t in lines if k == "fix"]
                    self.assertEqual(fixes[0], f"claude plugin enable {PID} --scope user")  # first: one copy that loads
                    self.assertEqual(len(fixes), 2)

    def test_user_copy_off_then_on_the_copy_goes(self):
        self.user_on(False)
        self.write(self.user("1.0.56"), self.project("1.0.29"))
        self.assertEqual(ds.self_update(now=1000), "left")
        self.user_on(True)
        self.assertEqual(ds.self_update(now=1000 + ds.SELF_UPDATE_EVERY), "updated")
        self.assertEqual(self.scopes(), [("user", "1.0.56")])

    # review L1: only project and local entries are ever removed
    def test_a_second_or_crafted_user_entry_is_never_removed_and_does_not_crash(self):
        self.write(self.user("1.0.56"), self.user("1.0.29"), dict(self.user("1.0.29"), projectPath=self.proj),
                   {"scope": "weird", "version": "1.0.29", "projectPath": self.proj})
        self.assertEqual(ds.extra_copies(self.entries()), [])
        ds.self_update(now=1000)
        self.assertFalse([c for c in self.calls if "uninstall" in c[0]])
        self.assertEqual(len(self.entries()), 4)
        ds.version_lines("1.0.56", "1.0.56", self.top, heal=lambda: "recent")  # no crash

    # review L2: a custom Claude Code config folder (the one this copy was installed in) holds the user settings
    def test_the_config_folder_this_copy_was_installed_in_is_honoured(self):
        cfg = os.path.join(self.top, ".claude")  # this copy: <cfg>/plugins/cache/datastash/datastash/1.0.54
        self.assertEqual(ds.claude_home_dir(), ds.CLAUDE_DIR)  # no settings.json there yet: ~/.claude
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            json.dump({"enabledPlugins": {PID: False}}, f)
        self.assertEqual(ds.claude_home_dir(), cfg)
        self.assertEqual(ds._user_settings(), os.path.join(cfg, "settings.json"))
        self.assertFalse(ds._is_user_settings(os.path.join(ds.HOME, ".claude", "settings.json")))
        self.assertIs(ds._user_enabled(), False)  # ~/.claude/settings.json says on, but it is not this config's file
        self.write(self.user("1.0.56"), self.project("1.0.29"))
        self.assertEqual(ds.self_update(now=1000), "left")  # that user copy is off: the project copy stays
        self.assertFalse([c for c in self.calls if "uninstall" in c[0]])

    def test_the_same_copies_wait_for_the_hour(self):
        gone = os.path.join(self.top, "gone")
        self.write(self.user("1.0.56"), self.project("1.0.29", gone))
        self.assertEqual(ds.self_update(now=1000), "left")
        n = len(self.calls)
        self.assertEqual(ds.self_update(now=1100), "recent")
        self.assertEqual(len(self.calls), n)

    def test_one_version_two_copies_is_a_split_one_user_copy_is_not(self):
        self.write(self.user("1.0.56"), self.project("1.0.56"))
        self.assertTrue(ds.scopes_signature())
        self.write(self.project("1.0.56"))
        self.assertTrue(ds.scopes_signature())
        self.write(self.user("1.0.56"))
        self.assertIsNone(ds.scopes_signature())

    # a project copy for the home folder shares ~/.claude/settings.json with the user copy
    def home_case(self, enable_works=True):
        f = os.path.join(ds.CLAUDE_DIR, "settings.json")
        os.makedirs(ds.CLAUDE_DIR, exist_ok=True)
        if os.path.exists(f):
            os.replace(f, f + f".old-{id(self)}")
        with open(f, "w") as fh:
            json.dump({"enabledPlugins": {PID: True, "other@x": True}}, fh)
        real = self.fake_claude

        def claude(args, cwd=None):  # as real Claude Code 2.1.332: the uninstall takes the shared line out
            if args[1] == "enable" and not enable_works:
                self.calls.append((" ".join(args), cwd))
                return 1
            rc = real(args, cwd)
            if args[1] in ("uninstall", "enable"):
                with open(f) as fh:
                    d = json.load(fh)
                if args[1] == "uninstall":
                    d["enabledPlugins"].pop(PID, None)
                elif enable_works:
                    d["enabledPlugins"][PID] = True
                with open(f, "w") as fh:
                    json.dump(d, fh)
            return rc
        self.patch("_run_claude", claude)
        self.write(self.user("1.0.56"), self.project("1.0.56", ds.HOME))
        return f

    def test_home_folder_project_copy_removed_and_the_user_copy_stays_on(self):
        f = self.home_case()
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.runs(), [(UNINSTALL.format("project"), ds.HOME),
                                       (f"plugin enable {PID} --scope user", ds.STATE)])
        with open(f) as fh:
            self.assertEqual(json.load(fh)["enabledPlugins"], {PID: True, "other@x": True})
        self.assertEqual(self.scopes(), [("user", "1.0.56")])

    def test_home_folder_fix_line_turns_the_user_copy_on_again(self):
        self.home_case()
        ds.set_self_update(False)
        lines = ds.version_lines("1.0.56", "1.0.56", self.top, heal=lambda: ds.self_update(now=1000))
        self.assertEqual([t for k, t in lines if k == "fix"], [
            f"cd {ds.HOME} && claude plugin uninstall {PID} --scope project --keep-data && claude plugin enable {PID} "
            "--scope user"])

    def test_home_folder_enable_that_fails_is_named_by_doctor_with_the_fix(self):
        self.home_case(enable_works=False)
        self.assertEqual(ds.self_update(now=1000), "update-failed")
        lines = ds.version_lines("1.0.56", "1.0.56", self.top, heal=lambda: "recent")
        self.assertIn("turned the user copy off", [t for k, t in lines if k == "problem"][0])
        self.assertEqual([t for k, t in lines if k == "fix"], [f"claude plugin enable {PID} --scope user"])

    # the person's line
    def test_project_removal_is_told_once_with_the_settings_file(self):
        self.write(self.user("1.0.56"), self.project("1.0.29"), self.local("1.0.29"))
        ds.self_update(now=1000)
        line = ds.removed_copies_line()
        f = ds._tilde(os.path.join(self.proj, ".claude", "settings.json"))
        self.assertEqual(line, f"Removed another datastash copy in {ds._tilde(self.proj)}; this changed {f}.")
        self.assertIsNone(ds.removed_copies_line())  # once
        self.assertNotIn("settings.local.json", line)  # a local copy is the person's own file: no line

    def test_no_line_when_nothing_was_removed(self):
        self.write(self.user("1.0.54"))
        ds.self_update(now=1000)
        self.assertIsNone(ds.removed_copies_line())

    # doctor
    def test_doctor_fixes_first_and_says_what_it_removed(self):
        self.write(self.project("1.0.29"), self.user("1.0.54"))
        lines = ds.version_lines("1.0.56", "1.0.54", self.proj, heal=lambda: ds.self_update(now=1000))
        kinds = [k for k, _ in lines]
        self.assertNotIn("problem", kinds)
        fixed = [t for k, t in lines if k == "fixed"]
        self.assertTrue(any("removed the other datastash copies (project (" in t and "1.0.29)" in t
                            and t.endswith("one copy is left: user 1.0.56.") for t in fixed), fixed)

    def test_doctor_with_self_update_off_gives_the_exact_fixes(self):
        ds.set_self_update(False)
        self.write(self.project("1.0.29"), self.local("1.0.29"))
        lines = ds.version_lines("1.0.56", "1.0.29", self.proj, heal=lambda: ds.self_update(now=1000))
        prob = [t for k, t in lines if k == "problem"]
        self.assertEqual(len(prob), 1)
        self.assertIn("there is no user-scope copy", prob[0])
        self.assertIn("turn on self-update", prob[0])
        self.assertEqual([t for k, t in lines if k == "fix"], [
            f"claude plugin marketplace update datastash && claude plugin install {PID} --scope user",
            f"cd {self.proj} && claude plugin uninstall {PID} --scope project --keep-data",
            f"cd {self.loc} && claude plugin uninstall {PID} --scope local --keep-data"])

    # the install
    def test_install_kicks_the_pass_only_when_there_is_more_than_one_copy(self):
        spawned = []
        self.patch("spawn_detached", lambda argv, cwd: spawned.append(argv[-4:]))
        self.patch("installed_from_marketplace", lambda root=None: True)
        self.write(self.user("1.0.56"))
        ds.one_copy_kick()
        self.assertEqual(spawned, [])
        self.write(self.user("1.0.56"), self.project("1.0.29"))
        ds.one_copy_kick()
        self.assertEqual(spawned, [["self-update", "--here", "--from", "install"]])
        ds.set_self_update(False)
        ds.one_copy_kick()
        self.assertEqual(len(spawned), 1)


class OldCacheFolders(unittest.TestCase):
    def test_only_the_newest_and_the_running_one_are_kept_never_another_plugin(self):
        plugins = os.path.realpath(harness.tmpdir(self, prefix="x500c-", dir=TMP))
        base = os.path.join(plugins, "cache", "datastash", "datastash")
        other = os.path.join(plugins, "cache", "othermkt", "other", "1.0.0")
        os.makedirs(other)
        for v in ("1.0.29", "1.0.30", "1.0.46", "1.0.60", "1.0.64", "1.0.66"):
            os.makedirs(os.path.join(base, v, "scripts"))
        with open(os.path.join(plugins, "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {PID: [{"scope": "user", "version": "1.0.66"}],
                                                 "other@othermkt": [{"scope": "user", "version": "1.0.0"}]}}, f)
        self.addCleanup(setattr, ds, "VERSIONS_TRASH", ds.VERSIONS_TRASH)
        ds.VERSIONS_TRASH = os.path.join(harness.tmpdir(self, dir=TMP), "trash", "plugin-versions")
        old = os.environ.get("CLAUDE_PLUGIN_ROOT")
        os.environ["CLAUDE_PLUGIN_ROOT"] = os.path.join(base, "1.0.30")  # this process runs 1.0.30
        self.addCleanup(lambda: os.environ.pop("CLAUDE_PLUGIN_ROOT") if old is None
                        else os.environ.__setitem__("CLAUDE_PLUGIN_ROOT", old))
        self.assertEqual(sorted(ds.tidy_old_versions()), ["1.0.29", "1.0.46", "1.0.60", "1.0.64"])
        self.assertEqual(sorted(os.listdir(base)), ["1.0.30", "1.0.66"])
        self.assertTrue(os.path.isdir(other))


if __name__ == "__main__":
    unittest.main()
