#!/usr/bin/env python3
"""Offline tests for XLI-475 (plugin 1.0.60): datastash installed in more than one Claude Code scope.
- A new session loads the FIRST entry of installed_plugins.json that applies to its folder (real Claude Code 2.1.332;
  test/e2e-scopes.sh proves it): next_session_version says which.
- Self-update brings the user entry to the reviewed release with `claude plugin update --scope user`, with the same pin
  check, hour and off switch; XLI-500 (1.0.66): every other copy is then removed (test/test_xli500.py has the rest); a
  scope this user may not change (managed, another user's folder, a folder that is gone) is left and recorded with why.
- "Start a new session to use datastash X" only when a new session here really loads X.
- doctor: a problem only when the fix could not be done, naming the scopes, versions, the loaded copy and who can fix;
  an agent line always, also for a folder that is an agent through a link.
No network, no Claude Code run (faked); a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli475.py"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds, TMP  # noqa: E402
from test_selfupdate import Base, catalog, tags, A, B  # noqa: E402
import harness  # noqa: E402

PID = "datastash@datastash"


class Scopes(Base):
    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(harness.tmpdir(self, prefix="x475-", dir=TMP))
        self.plugins = os.path.join(self.top, ".claude", "plugins")
        self.root = os.path.join(self.plugins, "cache", "datastash", "datastash", "1.0.54")
        os.makedirs(self.root)
        self.proj = os.path.join(self.top, "proj")
        os.makedirs(os.path.join(self.proj, "sub"))
        old = os.environ.get("CLAUDE_PLUGIN_ROOT")
        os.environ["CLAUDE_PLUGIN_ROOT"] = self.root
        self.addCleanup(lambda: os.environ.pop("CLAUDE_PLUGIN_ROOT") if old is None
                        else os.environ.__setitem__("CLAUDE_PLUGIN_ROOT", old))
        self.calls = []
        self.patch("PLUGIN_VERSION", "1.0.54")
        self.patch("_ls_remote", lambda repo=ds.RELEASE_REPO: self.calls.append(("ls-remote",)) or
                   tags((A, "refs/tags/v1.0.54"), (B, "refs/tags/v1.0.56")))
        self.patch("marketplace_catalog", lambda: catalog("v1.0.56", B))
        self.patch("_run_claude", self.fake_claude)
        self.fail_scope = None
        self.settings = os.path.join(ds.claude_home_dir(), "settings.json")
        os.makedirs(os.path.dirname(self.settings), exist_ok=True)
        if os.path.exists(self.settings):
            os.replace(self.settings, self.settings + f".old-{id(self)}")
        self.user_on(True)  # XLI-500 review H1: the user copy is turned on, as Claude Code's install leaves it

    def user_on(self, value):
        """Claude Code's user settings: datastash's enabledPlugins line True / False, or None for no line."""
        d = ds.read_json(self.settings, {}) if os.path.exists(self.settings) else {}
        d.setdefault("enabledPlugins", {}).pop(PID, None)
        if value is not None:
            d["enabledPlugins"][PID] = value
        with open(self.settings, "w") as f:
            json.dump(d, f)

    def write(self, *entries):
        with open(os.path.join(self.plugins, "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {PID: list(entries)}}, f)

    def entries(self):
        return ds.installed_entries()[1]

    def fake_claude(self, args, cwd=None):  # Claude Code's update, install and uninstall: only the --scope entry
        self.calls.append((" ".join(args), cwd))   # (project/local: the one for cwd), as real Claude Code 2.1.332
        if args[:2] == ["plugin", "enable"]:
            self.user_on(True)
            return 0
        if args[:2] not in (["plugin", "update"], ["plugin", "install"], ["plugin", "uninstall"]):
            return 0
        scope = args[args.index("--scope") + 1]
        if scope == self.fail_scope:
            return 1
        p = os.path.join(self.plugins, "installed_plugins.json")
        with open(p) as f:
            d = json.load(f)
        rows = d["plugins"][PID]
        mine = [e for e in rows if e["scope"] == scope and (scope == "user" or e.get("projectPath") == cwd)]
        if args[1] == "update":
            for e in mine:
                e["version"] = "1.0.56"
        elif args[1] == "install":
            if mine:
                return 1
            rows.append({"scope": scope, "version": "1.0.56"} if scope == "user"
                        else {"scope": scope, "version": "1.0.56", "projectPath": cwd})
            if scope == "user":
                self.user_on(True)
        else:
            if not mine:
                return 1
            d["plugins"][PID] = [e for e in rows if e not in mine]
        with open(p, "w") as f:
            json.dump(d, f)
        return 0

    def user(self, v):
        return {"scope": "user", "version": v}

    def project(self, v, path=None):
        return {"scope": "project", "version": v, "projectPath": path or self.proj}

    # which copy a new session loads
    def test_first_entry_that_applies_wins(self):
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        self.assertEqual(ds.next_session_version(self.proj), "1.0.54")
        self.write(self.project("1.0.54"), self.user("1.0.55"))
        self.assertEqual(ds.next_session_version(self.proj), "1.0.54")
        self.assertEqual(ds.next_session_version(os.path.join(self.proj, "sub")), "1.0.54")
        self.assertEqual(ds.next_session_version(self.top), "1.0.55")  # the project entry is not for this folder

    def test_unreadable_list_is_unknown(self):
        self.assertIsNone(ds.next_session_version(self.proj))
        self.write({"scope": "user", "version": "junk"})
        self.assertIsNone(self.entries())

    # self-update
    def test_user_copy_is_updated_and_the_project_copy_removed_in_its_folder(self):  # XLI-500: was updated too
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.calls[1:], [
            ("plugin marketplace update datastash", None),
            (f"plugin update {PID} --scope user", ds.HOME),
            (f"plugin uninstall {PID} --scope project --keep-data", self.proj)])
        self.assertEqual([(e["scope"], e["version"]) for e in self.entries()], [("user", "1.0.56")])
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        self.assertEqual([r["result"] for r in st["scopes"]], ["updated", "removed"])

    def test_single_user_scope_still_updates(self):
        self.write(self.user("1.0.54"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.calls[-1], (f"plugin update {PID} --scope user", ds.HOME))

    def test_running_copy_current_but_other_scope_old_is_healed(self):
        self.patch("PLUGIN_VERSION", "1.0.56")
        self.write(self.user("1.0.54"), self.project("1.0.56"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual([c[0] for c in self.calls[1:]], ["plugin marketplace update datastash",
                                                          f"plugin update {PID} --scope user",
                                                          f"plugin uninstall {PID} --scope project --keep-data"])

    def test_all_current_one_copy_runs_nothing(self):
        self.write(self.user("1.0.56"))
        self.assertEqual(ds.self_update(now=1000), "current")
        self.assertEqual(self.calls, [("ls-remote",)])

    def test_all_current_two_copies_removes_the_other_without_a_catalog_refresh(self):  # XLI-500
        self.write(self.user("1.0.56"), self.project("1.0.56"))
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.calls, [("ls-remote",), (f"plugin uninstall {PID} --scope project --keep-data", self.proj)])

    def test_pin_mismatch_updates_nothing(self):
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        self.patch("marketplace_catalog", lambda: catalog("v1.0.56", A))
        self.assertEqual(ds.self_update(now=1000), "pin-mismatch")
        self.assertFalse([c for c in self.calls if c[0].startswith("plugin update")])

    def test_off_means_no_check(self):
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        ds.set_self_update(False)
        self.assertEqual(ds.self_update(now=1000), "off")
        self.assertEqual(self.calls, [])

    def test_a_scope_that_may_not_be_updated_is_left_with_why(self):
        gone = os.path.join(self.top, "gone")
        self.write(self.user("1.0.54"), {"scope": "managed", "version": "1.0.50"}, self.project("1.0.55", gone))
        self.assertEqual(ds.self_update(now=1000), "partial")
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        got = {r["scope"]: (r["result"], r.get("why", "")) for r in st["scopes"]}
        self.assertEqual(got["user"][0], "updated")
        self.assertEqual(got["managed"][0], "left")
        self.assertIn("admin", got["managed"][1])
        self.assertEqual([v[0] for k, v in got.items() if k.startswith("project")], ["left"])
        self.assertIn("is gone", [v[1] for k, v in got.items() if k.startswith("project")][0])
        self.assertFalse([c for c in self.calls if "--scope managed" in c[0] or "--scope project" in c[0]])

    def test_nothing_writable_runs_no_claude_code(self):
        self.write({"scope": "managed", "version": "1.0.50"})
        self.assertEqual(ds.self_update(now=1000), "left")
        self.assertEqual(self.calls, [("ls-remote",)])

    def test_failed_removal_is_recorded(self):
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        self.fail_scope = "project"
        self.assertEqual(ds.self_update(now=1000), "partial")
        st = ds.read_json(ds.SELF_UPDATE_FILE, {})
        self.assertEqual([r["result"] for r in st["scopes"]], ["updated", "failed"])

    def test_failed_user_update_removes_nothing(self):  # XLI-500: never the last copy, never a newer one for an old one
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        self.fail_scope = "user"
        self.assertEqual(ds.self_update(now=1000), "update-failed")
        self.assertFalse([c for c in self.calls if "uninstall" in c[0]])
        self.assertEqual(len(self.entries()), 2)

    def test_a_new_split_is_healed_at_once_not_after_the_hour(self):
        self.write(self.user("1.0.56"))
        self.assertEqual(ds.self_update(now=1000), "current")
        self.write(self.user("1.0.56"), self.project("1.0.54"))  # a second copy turns up within the hour
        self.assertEqual(ds.self_update(now=1100), "updated")
        self.assertEqual([e["version"] for e in self.entries()], ["1.0.56"])

    def test_the_same_split_waits_for_the_hour(self):
        gone = os.path.join(self.top, "gone")
        self.write(self.user("1.0.56"), self.project("1.0.54", gone))  # a copy the plugin may not change
        self.assertEqual(ds.self_update(now=1000), "left")
        n = len(self.calls)
        self.assertEqual(ds.self_update(now=1100), "recent")  # no check at every start for the same split
        self.assertEqual(len(self.calls), n)
        self.assertEqual(ds.self_update(now=1000 + ds.SELF_UPDATE_EVERY), "left")

    def test_a_pre_1060_record_does_not_hold_the_split_for_the_hour(self):
        ds.ensure_dirs()
        with open(ds.SELF_UPDATE_FILE, "w") as f:
            json.dump({"checked_at": 1000, "result": "updated", "updated_to": "1.0.56"}, f)
        self.write(self.user("1.0.54"), self.project("1.0.56"))
        self.assertEqual(ds.self_update(now=1100), "updated")
        self.assertEqual([e["version"] for e in self.entries()], ["1.0.56"])

    def test_a_check_in_progress_still_holds(self):
        ds.ensure_dirs()
        with open(ds.SELF_UPDATE_FILE, "w") as f:
            json.dump({"checked_at": 1000, "result": "checking"}, f)
        self.write(self.user("1.0.54"), self.project("1.0.56"))
        self.assertEqual(ds.self_update(now=1100), "recent")

    # the new-session line
    def test_new_session_line_only_when_a_new_session_loads_it(self):
        self.write(self.user("1.0.54"), self.project("1.0.56"))
        self.assertIsNone(ds.new_session_line({"session_id": "t475-a", "cwd": self.proj}, None))
        self.write(self.user("1.0.56"), self.project("1.0.54"))
        self.assertEqual(ds.new_session_line({"session_id": "t475-b", "cwd": self.proj}, None),
                         "Start a new session to use datastash 1.0.56.")

    def test_new_session_line_only_for_the_newest_copy(self):
        other = os.path.join(self.top, "other")
        os.makedirs(other)
        self.write(self.user("1.0.55"), self.project("1.0.56", other))  # here: 1.0.55 loads, but 1.0.56 is installed
        self.assertIsNone(ds.new_session_line({"session_id": "t475-c", "cwd": self.proj}, None))

    # doctor
    def test_doctor_a_copy_newer_than_the_release_is_not_a_problem(self):
        self.write(self.user("1.0.56"), self.project("1.0.57"))  # a local build above the newest release
        lines = ds.version_lines("1.0.56", "1.0.56", self.proj, heal=lambda: "current")
        self.assertNotIn("problem", [k for k, _ in lines])
        self.assertNotIn("Start a new session", " ".join(t for _, t in lines))

    def test_doctor_fixes_first_and_says_fixed(self):
        self.write(self.user("1.0.54"), self.project("1.0.55"))
        lines = ds.version_lines("1.0.56", "1.0.54", self.proj, heal=lambda: ds.self_update(now=1000))
        kinds = [k for k, _ in lines]
        self.assertNotIn("problem", kinds)
        self.assertIn("fixed", kinds)
        self.assertIn("a new session here loads 1.0.56", lines[0][1])
        self.assertIn("Start a new session to use datastash 1.0.56.", lines[0][1])

    def test_doctor_names_what_it_could_not_fix_and_who_can(self):
        ds.set_self_update(False)
        self.write(self.user("1.0.54"), self.project("1.0.56"))
        lines = ds.version_lines("1.0.56", "1.0.54", self.proj, heal=lambda: ds.self_update(now=1000))
        prob = [t for k, t in lines if k == "problem"]
        self.assertEqual(len(prob), 1)
        self.assertIn("user 1.0.54 is older than 1.0.56", prob[0])
        self.assertIn("this session loaded 1.0.54 (the user copy)", prob[0])
        self.assertIn("a new session here loads 1.0.54", prob[0])
        self.assertIn("turn on self-update", prob[0])
        self.assertIn("project (", prob[0])
        self.assertIn("should be removed", prob[0])
        self.assertIn(("fix", f"claude plugin marketplace update datastash && claude plugin update {PID} --scope user"),
                      lines)
        self.assertIn(("fix", f"cd {self.proj} && claude plugin uninstall {PID} --scope project --keep-data"), lines)
        self.assertNotIn("Start a new session", " ".join(t for _, t in lines))

    def test_doctor_managed_scope_names_the_admin(self):
        self.write({"scope": "managed", "version": "1.0.50"}, self.user("1.0.56"))
        lines = ds.version_lines("1.0.56", "1.0.50", self.proj, heal=lambda: ds.self_update(now=1000))
        prob = [t for k, t in lines if k == "problem"]
        self.assertEqual(len(prob), 1)
        self.assertIn("only an admin can update it", prob[0])
        self.assertFalse([t for k, t in lines if k == "fix"])

    def test_doctor_one_current_copy_is_ok(self):
        self.write(self.user("1.0.56"))
        ran = []
        lines = ds.version_lines("1.0.56", "1.0.56", self.proj, heal=lambda: ran.append(1))
        self.assertEqual([k for k, _ in lines], ["ok"])
        self.assertEqual(ran, [])


class AgentLine(Base):
    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(harness.tmpdir(self, prefix="x475a-", dir=TMP))
        self.real = os.path.join(self.top, "real")
        os.makedirs(self.real)
        self.link = os.path.join(self.top, "dev")
        os.symlink(self.real, self.link)
        self.conf = os.path.join(ds.CONF, "agent-ms475.json")
        self.addCleanup(lambda: os.path.exists(self.conf) and os.replace(self.conf, self.conf + ".old"))

    def agent(self, *projects):
        ds.ensure_dirs()
        with open(self.conf, "w") as f:
            json.dump({"name": "ms475", "agent_id": "a1", "workbook_id": "11111111-2222-3333-4444-555555555555",
                       "projects": list(projects)}, f)

    def test_a_folder_that_is_an_agent_through_a_link(self):
        self.agent(self.link)
        line = ds.doctor_agent_line(self.link, None)
        self.assertTrue(line.startswith('ok: agent: this folder is "ms475"'), line)
        self.assertIn("a link to", line)
        self.assertTrue(ds.doctor_agent_line(self.real, None).startswith('ok: agent: this folder is "ms475"'))

    def test_no_agent_says_so(self):
        other = os.path.join(self.top, "other")
        os.makedirs(other)
        self.agent(self.link)
        self.assertTrue(ds.doctor_agent_line(other, None).startswith("note: agent:"))


if __name__ == "__main__":
    unittest.main()
