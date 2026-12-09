#!/usr/bin/env python3
"""Offline tests for XLI-390 P2 (plugin 1.0.0): the plugin updates itself, says so once, names its version on every call,
and a release is tagged and pinned only at a reviewed commit.
- Self-update: at most once an hour (XLI-452); only a vX.Y.Z tag newer than this copy counts (a branch head never does, also a
  newer-looking one); then Claude Code's own `claude plugin marketplace update datastash`, and `claude plugin update
  datastash@datastash` only when the refreshed catalog pins exactly that tag's commit. Same, older or untagged: nothing
  runs. A copy not installed from the datastash marketplace never updates itself.
- The next session start of a newer version says "datastash updated to vX" once.
- Every REST call sends X-Datastash-Plugin-Version and a User-Agent with the real version.
- tools/release-gate: refuses to tag (or pin, or approve main) without a recorded PASS at that exact commit; the pin is
  set only by its pin step, and the catalog pins the newest v* tag at that tag's exact commit.
- The person's typed "turn off self-update" / "turn on self-update" is saved by the plugin (only the whole typed prompt
  counts); while it is off, self_update() checks nothing and runs nothing.
No network, no Claude Code run (both are faked); a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_selfupdate.py"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_status import ds, TMP, Base as StatusBase  # noqa: E402  (the same harness and plugin copy)
import harness  # noqa: E402  (tmpdir: a test's own temp folders go when it ends)
import time  # noqa: E402
import uuid  # noqa: E402

ROOT = os.path.join(HERE, "..")
GATE = os.path.join(ROOT, "tools", "release-gate")
PLUGIN_RELEASE = os.path.join(ROOT, "tools", "plugin-release")
BACKSTOP = os.path.join(ROOT, "tools", "backstop.py")
FIX_FILE = "plugin-1.0.0-1-fix-line.md"
STEPS = ("land", "tag", "pin", "main")
IA, IB = "test/test_x.py::T::test_a", "test/test_x.py::T::test_b"  # pytest ids in a full-run record's failed_ids
A, B, C, D = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
CARD_TEST = ("import os\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
             "        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(__file__), '..', 'card-{n}.txt')))\n")
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
          "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_CONFIG_NOSYSTEM": "1"}


def git(cwd, *args):
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-C", cwd] + list(args),
                          capture_output=True, text=True, check=True, env=dict(os.environ, **GIT_ID)).stdout.strip()


def tags(*rows):
    return "".join(f"{sha}\t{ref}\n" for sha, ref in rows)


def catalog(ref, sha, kind="git-subdir"):
    return {"name": "datastash", "plugins": [{"name": "datastash", "source": {
        "source": kind, "url": "https://github.com/xlsx-for-ai-dev/datastash-claude-code.git",
        "path": "plugins/datastash", "ref": ref, "sha": sha}}]}


class Base(unittest.TestCase):
    def patch(self, name, value):
        old = getattr(ds, name)
        setattr(ds, name, value)
        self.addCleanup(setattr, ds, name, old)

    def setUp(self):
        for p in (ds.SELF_UPDATE_FILE, ds.VERSION_SEEN_FILE):
            try:
                os.unlink(p)
            except OSError:
                pass
        if os.path.exists(ds.CONSENT_PATH):  # the person's choices start fresh (self-update on)
            os.replace(ds.CONSENT_PATH, os.path.join(TMP, f"old-consent-{time.time()}"))


class NewestRelease(Base):
    """The fake tag lists: only vX.Y.Z tags count, an annotated tag counts by its commit."""

    def test_newest_tag_wins_and_annotated_tags_peel(self):
        text = tags((A, "refs/tags/v0.9.9"), (B, "refs/tags/v0.9.9^{}"), (C, "refs/tags/v1.0.0"),
                    (D, "refs/tags/v0.10.0"))
        self.assertEqual(ds.newest_release(text), ("1.0.0", C))
        self.assertEqual(ds.newest_release(tags((A, "refs/tags/v1.2.0"), (B, "refs/tags/v1.2.0^{}"))), ("1.2.0", B))
        self.assertEqual(ds.newest_release(tags((A, "refs/tags/v1.2.0^{}"), (B, "refs/tags/v1.2.0"))), ("1.2.0", A))

    def test_heads_and_other_tags_never_count(self):
        text = tags((A, "refs/heads/main"), (B, "refs/heads/v9.0.0"), (C, "refs/tags/v9.0.0-rc1"),
                    (D, "refs/tags/latest"), (D, "refs/pull/1/head"))
        self.assertIsNone(ds.newest_release(text))
        self.assertIsNone(ds.newest_release(""))
        self.assertIsNone(ds.newest_release(None))

    def test_real_git_ls_remote_on_a_local_repo_ignores_the_untagged_head(self):
        repo = os.path.realpath(harness.tmpdir(self, prefix="rel-repo-", dir=TMP))
        git(repo, "init", "-q", "-b", "main")
        commits = []
        for i in range(3):
            with open(os.path.join(repo, "f"), "w") as f:
                f.write(str(i))
            git(repo, "add", "f")
            git(repo, "commit", "-q", "-m", str(i))
            commits.append(git(repo, "rev-parse", "HEAD"))
        git(repo, "tag", "-a", "v0.9.9", "-m", "x", commits[0])
        git(repo, "tag", "v1.0.0", commits[1])  # lightweight
        # commits[2] is main's head, untagged
        got = ds.newest_release(ds._ls_remote(repo))
        self.assertEqual(got, ("1.0.0", commits[1]))
        self.assertNotEqual(got[1], commits[2])

    def test_no_network_in_tests(self):
        self.assertIsNone(ds._ls_remote())  # https under DATASTASH_NO_NETWORK=1: not even tried


class SelfUpdate(Base):
    """The decisions, with the tag list, Claude Code and its catalog faked."""

    def setUp(self):
        super().setUp()
        self.calls, self.ls, self.cat, self.rc = [], tags((A, "refs/tags/v1.0.0")), None, 0
        self.patch("PLUGIN_VERSION", "1.0.0")
        self.patch("installed_from_marketplace", lambda root=None: True)
        self.patch("_ls_remote", lambda repo=ds.RELEASE_REPO: self.calls.append("ls-remote") or self.ls)
        self.patch("_run_claude", lambda args: self.calls.append(" ".join(args)) or self.rc)
        self.patch("marketplace_catalog", lambda: self.cat)

    def state(self):
        return ds.read_json(ds.SELF_UPDATE_FILE, {})

    def test_newer_tag_pinned_in_the_catalog_updates_through_claude_code(self):
        self.ls = tags((A, "refs/tags/v1.0.0"), (B, "refs/tags/v1.0.1"), (C, "refs/tags/v1.0.1^{}"),
                       (D, "refs/heads/main"))
        self.cat = catalog("v1.0.1", C)
        self.assertEqual(ds.self_update(now=1000), "updated")
        self.assertEqual(self.calls, ["ls-remote", "plugin marketplace update datastash",
                                      "plugin update datastash@datastash"])
        self.assertEqual((self.state()["result"], self.state()["updated_to"]), ("updated", "1.0.1"))

    def test_same_version_does_nothing(self):
        self.ls = tags((A, "refs/tags/v1.0.0"))
        self.assertEqual(ds.self_update(now=1000), "current")
        self.assertEqual(self.calls, ["ls-remote"])

    def test_older_version_does_nothing(self):
        self.ls = tags((A, "refs/tags/v0.9.9"), (B, "refs/tags/v0.9.10"))
        self.assertEqual(ds.self_update(now=1000), "current")
        self.assertEqual(self.calls, ["ls-remote"])

    def test_untagged_head_is_ignored(self):
        self.ls = tags((A, "refs/heads/main"), (B, "refs/heads/v2.0.0"), (C, "refs/tags/v0.9.9"))
        self.assertEqual(ds.self_update(now=1000), "current")
        self.ls = tags((A, "refs/heads/main"))
        self.assertEqual(ds.self_update(now=1000 + ds.SELF_UPDATE_EVERY), "no-release")
        self.assertEqual(self.calls, ["ls-remote", "ls-remote"])

    def test_catalog_not_pinned_to_that_tag_is_left_alone(self):
        self.ls = tags((B, "refs/tags/v1.1.0"))
        for i, cat in enumerate((catalog("main", D), catalog("v1.1.0", D), catalog("v1.0.9", B),
                                 {"name": "datastash", "plugins": [{"name": "datastash", "source": "./plugins/datastash"}]},
                                 catalog("v1.1.0", "B" * 40), None)):
            self.calls.clear()
            self.cat = cat
            self.assertEqual(ds.self_update(now=1000 + i * ds.SELF_UPDATE_EVERY), "pin-mismatch", cat)
            self.assertNotIn("plugin update datastash@datastash", self.calls)

    def test_at_most_once_an_hour(self):
        self.assertEqual(ds.SELF_UPDATE_EVERY, 3600)  # XLI-452: once an hour, not once a day
        self.assertEqual(ds.self_update(now=1000), "current")
        self.assertEqual(ds.self_update(now=1000 + 59 * 60), "recent")  # 59 minutes later: no check
        self.assertEqual(self.calls, ["ls-remote"])
        self.assertEqual(ds.self_update(now=1000 + 61 * 60), "current")  # 61 minutes later: one more ls-remote
        self.assertEqual(self.calls, ["ls-remote", "ls-remote"])

    def test_a_newer_release_an_hour_later_is_picked_up(self):
        self.assertEqual(ds.self_update(now=1000), "current")
        self.ls, self.cat = tags((A, "refs/tags/v1.0.0"), (B, "refs/tags/v1.0.1")), catalog("v1.0.1", B)
        self.assertEqual(ds.self_update(now=1000 + 30 * 60), "recent")
        self.assertEqual(ds.self_update(now=1000 + 61 * 60), "updated")
        self.assertEqual(self.calls, ["ls-remote", "ls-remote", "plugin marketplace update datastash",
                                      "plugin update datastash@datastash"])

    def test_a_failed_check_holds_for_the_hour(self):
        cases = (("no-release", dict(ls=None)),
                 ("marketplace-failed", dict(ls=tags((B, "refs/tags/v1.1.0")), rc=1)),
                 ("pin-mismatch", dict(ls=tags((B, "refs/tags/v1.1.0")), cat=catalog("v1.1.0", D))),
                 ("update-failed", None))
        for result, how in cases:
            Base.setUp(self)  # a fresh state file
            self.calls.clear()
            self.ls, self.cat, self.rc = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", B), 0
            if how is None:  # the marketplace refresh works, Claude Code's plugin update fails
                self.patch("_run_claude", lambda args: self.calls.append(" ".join(args)) or (1 if "datastash@datastash" in args else 0))
            else:
                for k, v in how.items():
                    setattr(self, k, v)
            self.assertEqual(ds.self_update(now=1000), result)
            n = len(self.calls)
            # hourly triggers within the hour: no retry, no network (XLI-521: a pin-mismatch only for 15 minutes)
            for minutes in ((1, 14) if result == "pin-mismatch" else (1, 15, 30, 59)):
                self.assertEqual(ds.self_update(now=1000 + minutes * 60), "recent", (result, minutes))
            self.assertEqual(len(self.calls), n, result)
            self.assertEqual(self.state()["result"], result)
            later = 15 * 60 if result == "pin-mismatch" else 61 * 60
            self.assertNotEqual(ds.self_update(now=1000 + later), "recent", result)  # tried again after the wait
            self.assertEqual(self.calls[n], "ls-remote", result)

    def test_failed_claude_steps_stop_there(self):
        self.ls, self.cat, self.rc = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", B), 1
        self.assertEqual(ds.self_update(now=1000), "marketplace-failed")
        self.assertEqual(self.calls, ["ls-remote", "plugin marketplace update datastash"])

    def test_a_development_copy_never_updates_itself(self):
        self.patch("installed_from_marketplace", lambda root=None: False)
        self.assertEqual(ds.self_update(now=1000), "not-installed")
        self.assertEqual(self.calls, [])

    def test_turned_off_by_the_person_nothing_is_checked_or_run(self):
        self.ls, self.cat = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", B)
        ds.set_self_update(False)
        for minutes in (0, 59, 61, 24 * 60 + 1):  # off stays off: hourly or daily, no check at all
            self.assertEqual(ds.self_update(now=1000 + minutes * 60), "off")
        self.assertEqual(self.calls, [])  # no tag check, no Claude Code run
        self.assertEqual(self.state(), {})  # not stamped: turning it back on checks at once
        ds.set_self_update(True)
        self.assertEqual(ds.self_update(now=1000 + 60), "updated")
        self.assertEqual(self.calls, ["ls-remote", "plugin marketplace update datastash",
                                      "plugin update datastash@datastash"])

    def test_hook_prints_nothing_and_exits_0(self):
        self.ls, self.cat = tags((B, "refs/tags/v1.1.0")), catalog("v1.1.0", B)
        self.patch("hook_input", lambda: {})
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ds.cmd_self_update(["--here"]), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.state()["result"], "updated")
        self.patch("self_update", lambda now=None: 1 / 0)
        self.assertEqual(ds.cmd_self_update(["--here"]), 0)


class InstalledFrom(Base):
    def test_only_the_marketplace_cache_copy(self):
        home = os.path.join(TMP, "h")
        self.assertTrue(ds.installed_from_marketplace(os.path.join(home, ".claude/plugins/cache/datastash/datastash/1.0.0")))
        for p in (os.path.join(home, "src/datastash-claude-code/plugins/datastash"),
                  os.path.join(home, ".claude/plugins/cache/other/datastash/1.0.0"),
                  os.path.join(home, ".claude/plugins/marketplaces/datastash/plugins/datastash")):
            self.assertFalse(ds.installed_from_marketplace(p), p)


    def test_the_catalog_is_read_from_the_plugins_folder_it_was_installed_in(self):
        plugins = os.path.realpath(harness.tmpdir(self, prefix="plugins-", dir=TMP))
        market = os.path.join(plugins, "elsewhere", "datastash-market")
        os.makedirs(os.path.join(market, ".claude-plugin"))
        with open(os.path.join(market, ".claude-plugin", "marketplace.json"), "w") as f:
            json.dump(catalog("v1.0.0", A), f)
        with open(os.path.join(plugins, "known_marketplaces.json"), "w") as f:
            json.dump({"datastash": {"installLocation": market}}, f)
        root = os.path.join(plugins, "cache", "datastash", "datastash", "1.0.0")
        self.assertEqual(ds.catalog_pin(ds.marketplace_catalog(root)), ("v1.0.0", A))
        with open(os.path.join(plugins, "known_marketplaces.json"), "w") as f:
            json.dump({}, f)  # no record: Claude Code's default folder
        self.assertIsNone(ds.marketplace_catalog(root))


class UpdatedLine(Base):
    def test_said_once_at_the_first_start_of_a_newer_version(self):
        self.patch("PLUGIN_VERSION", "0.9.10")
        self.assertIsNone(ds.updated_line())  # first start ever: recorded, nothing said
        self.assertIsNone(ds.updated_line())
        ds.PLUGIN_VERSION = "1.0.0"
        self.assertEqual(ds.updated_line(), "datastash updated to v1.0.0")
        self.assertIsNone(ds.updated_line())  # once
        ds.PLUGIN_VERSION = "0.9.10"
        self.assertIsNone(ds.updated_line())  # a step back is not an update

    def test_session_start_shows_it_to_the_person(self):
        self.patch("PLUGIN_VERSION", "1.0.0")
        ds.updated_line()
        ds.PLUGIN_VERSION = "1.0.1"
        folder = harness.tmpdir(self, prefix="upd-", dir=TMP)
        self.patch("hook_input", lambda: {"session_id": "sess-upd", "cwd": folder})
        self.patch("off_here", lambda inp: False)
        self.patch("session_sign_in", lambda inp: (None, None))
        self.patch("resolve", lambda p, me=None: (None, []))
        # XLI-530: a computer not signed in also shows the sign-in ask (test_xli530); pinned here, so no earlier test's
        # leftovers decide it
        self.patch("signin_ask_due", lambda inp: False)
        outs = []
        for _ in range(2):
            out = io.StringIO()
            with redirect_stdout(out):
                ds.cmd_check([])
            outs.append(json.loads(out.getvalue()))
        self.assertEqual(outs[0]["systemMessage"], "datastash updated to v1.0.1")
        self.assertNotIn("datastash updated", outs[1].get("systemMessage", ""))
        ds.PLUGIN_VERSION = "1.0.2"  # with the ask due: the update line first, then the ask, both shown
        ds.signin_ask_due = lambda inp: True
        out = io.StringIO()
        with redirect_stdout(out):
            ds.cmd_check([])
        self.assertEqual(json.loads(out.getvalue())["systemMessage"],
                         "datastash updated to v1.0.2 " + ds.with_mcp_note(ds.NOT_SIGNED_IN_LINE))


class VersionOnEveryCall(Base):
    def test_header_and_user_agent_carry_the_real_version(self):
        with open(os.path.join(ROOT, "plugins", "datastash", ".claude-plugin", "plugin.json")) as f:
            real = json.load(f)["version"]
        self.assertEqual(ds.PLUGIN_VERSION, real)
        seen = []

        class Resp:
            status = 200
            headers = {"Content-Type": "application/json"}

            def read(self):
                return b"{}"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        self.patch("_opener", type("O", (), {"open": lambda self, req, timeout=None: seen.append(req) or Resp()})())
        old = os.environ.get("DATASTASH_NO_NETWORK")
        os.environ["DATASTASH_NO_NETWORK"] = "0"  # the opener is faked: nothing leaves this process
        self.addCleanup(os.environ.__setitem__, "DATASTASH_NO_NETWORK", old)
        ds.http("GET", "/api/v1/agent/inbox", key="k")
        h = {k.lower(): v for k, v in seen[0].header_items()}
        self.assertEqual(h["x-datastash-plugin-version"], real)
        self.assertEqual(h["user-agent"], "datastash-claude-code-plugin/" + real)


class Wiring(Base):
    def test_session_start_runs_it_in_the_background_without_waking_the_session(self):
        with open(os.path.join(ROOT, "plugins", "datastash", "hooks", "hooks.json")) as f:
            hooks = json.load(f)["hooks"]
        ups = [h for ev in hooks for g in hooks[ev] for h in g["hooks"] if h["args"][-1] == "self-update"]
        self.assertEqual(len(ups), 1)
        self.assertIn(ups[0], [h for g in hooks["SessionStart"] for h in g["hooks"]])
        self.assertTrue(ups[0]["async"])
        self.assertNotIn("asyncRewake", ups[0])

    def test_the_catalog_pins_the_newest_tag_at_its_exact_commit(self):
        # Main pins the newest reviewed tag by design; the same check as tools/release-gate main.
        with open(os.path.join(ROOT, ".claude-plugin", "marketplace.json")) as f:
            cat = json.load(f)
        pin = ds.catalog_pin(cat)
        self.assertIsNotNone(pin, "the catalog does not pin a tag and a full commit sha")
        ref, sha = pin
        src = next(p for p in cat["plugins"] if p["name"] == "datastash")["source"]
        self.assertEqual(src["source"], "git-subdir")
        try:
            names = git(ROOT, "tag", "--list", "v*").split()
        except (subprocess.CalledProcessError, OSError):
            names = []
        vt = lambda v: tuple(int(x) for x in v.split("."))  # noqa: E731
        release = {t[1:]: git(ROOT, "rev-list", "-n", "1", t) for t in names
                   if re.fullmatch(r"v\d{1,4}\.\d{1,4}\.\d{1,4}", t)}
        if not release:
            self.skipTest("no v* tags in this checkout (a shallow clone without tags)")
        self.assertTrue(isinstance(ref, str) and ref.startswith("v"), ref)
        self.assertEqual(release.get(ref[1:]), sha, f"the catalog pins {ref} at {sha[:12]}, not that tag's commit")
        newest = max(release, key=vt)
        self.assertEqual(ref[1:], newest, f"the catalog pins {ref}, not the newest release v{newest}")

    def test_the_menu_readme_and_hooks_name_the_off_switch(self):
        # 1.0.18 (owner 11-25): install no longer says the self-update line; the phrases still work (below)
        self.assertFalse(any("self-update" in x for x in ds.INSTALL_TAIL))
        with open(os.path.join(ROOT, "README.md")) as f:
            readme = f.read()
        with open(os.path.join(ROOT, "plugins", "datastash", "hooks", "hooks.json")) as f:
            desc = json.load(f)["description"]
        for text in (readme, desc):
            self.assertIn('"turn off self-update"', text)
            self.assertIn('"turn on self-update"', text)


class OffSwitch(StatusBase):
    """The person's typed phrase, caught and saved like the other setting phrases: only the whole typed prompt."""

    def prompt(self, text, sid="sess1"):
        """XLI-489: as Claude Code does it (the hook, then the person's typed entry, then the checker); the hook's output."""
        super().prompt(text, sid=sid)
        return self.last_hook

    @staticmethod
    def ctx(out):
        return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext") or ""

    def test_on_from_the_start(self):
        self.assertTrue(ds.self_update_on())

    def test_the_phrases_are_recognised_forgivingly(self):
        for t in ("turn off self-update", "Turn off self update.", '  "turn off selfupdate!"', "self-update off",
                  "turn off datastash self-updates"):
            self.assertEqual(ds.self_update_phrase(t), "off", t)
        for t in ("turn on self-update", "Turn on self update", "self-update on"):
            self.assertEqual(ds.self_update_phrase(t), "on", t)
        for t in ("please turn off self-update for the other computer later", "self-update", "turn off updates", "",
                  None, "turn off self-update " + "x" * 300):
            self.assertIsNone(ds.self_update_phrase(t), t)

    def test_turn_off_then_on_is_saved_and_confirmed_in_one_line(self):
        out = self.prompt("turn off self-update")
        self.assertFalse(ds.self_update_on())
        with open(ds.CONSENT_PATH) as f:
            self.assertIs(json.load(f)["self_update"]["on"], False)
        ctx = self.ctx(out)
        self.assertIn(ds.SELF_UPDATE_NOTE, ctx)
        self.assertIn(ds.CLEAN_CHECKING, ctx)  # XLI-489: the checker saves it, then the plugin's own line shows
        self.assertEqual(self.outcomes(), [ds.SELF_UPDATE_OFF_SAY])
        self.prompt("turn on self-update")
        self.assertTrue(ds.self_update_on())
        self.assertEqual(self.outcomes(), [ds.SELF_UPDATE_ON_SAY])

    def test_kept_beside_the_other_per_person_choices(self):
        ds.set_standing_yes(False)
        self.prompt("turn off self-update")
        self.assertFalse(ds.standing_yes())
        self.assertFalse(ds.self_update_on())

    def test_an_ordinary_prompt_or_a_forged_hook_changes_nothing(self):
        self.prompt("can you turn off self-update on my other computer later")
        self.assertTrue(ds.self_update_on())
        self.assertIsNone(ds.self_update_prompt_context({"prompt": "turn off self-update"}))  # not the hook's shape
        self.assertIsNone(ds.self_update_prompt_context({"hook_event_name": "UserPromptSubmit",
                                                         "prompt": "turn off self-update", "session_id": "s"}))
        self.assertTrue(ds.self_update_on())

    def test_a_broken_value_means_on(self):
        ds.write_private(ds.CONSENT_PATH, json.dumps({"self_update": {"on": "no"}}))
        self.assertTrue(ds.self_update_on())
        ds.write_private(ds.CONSENT_PATH, json.dumps({"self_update": False}))
        self.assertTrue(ds.self_update_on())


class GateBase(Base):
    """A throwaway repo for tools/release-gate and tools/plugin-release (XLI-759): its remote "deploy" is a bare repo in
    TMP whose main is the setUp commit M, and a backstop folder in TMP holds a GREEN full-run record for M; gate() and
    pr() pass --records and --backstop. All pushes go to that bare repo, never a real remote."""

    def setUp(self):
        super().setUp()
        self.repo = os.path.realpath(harness.tmpdir(self, prefix="gate-repo-", dir=TMP))
        self.records = os.path.realpath(harness.tmpdir(self, prefix="gate-rec-", dir=TMP))
        git(self.repo, "init", "-q", "-b", "main")
        os.makedirs(os.path.join(self.repo, "plugins/datastash/.claude-plugin"))
        os.makedirs(os.path.join(self.repo, ".claude-plugin"))
        self.write_cat(catalog("v0.9.9", A))
        self.release("0.9.9")
        git(self.repo, "tag", "-a", "v0.9.9", "-m", "x")
        self.main = git(self.repo, "rev-parse", "HEAD")  # M
        self.bare = os.path.realpath(harness.tmpdir(self, prefix="gate-bare-", dir=TMP))
        git(self.bare, "init", "-q", "--bare", "-b", "main")
        git(self.repo, "remote", "add", "deploy", self.bare)
        git(self.repo, "push", "-q", "deploy", "main")
        self.backstop = os.path.realpath(harness.tmpdir(self, prefix="gate-backstop-", dir=TMP))
        self.write_record(self.main, "green")
        self.ncards = 0

    # running the tools
    def run_tool(self, tool, args, backstop=True, env=None):
        extra = ["--records", self.records] + (["--backstop", self.backstop] if backstop else [])
        e = dict(os.environ, **GIT_ID)
        e.pop("RELEASE_GATE_BACKSTOP", None)
        e.update(env or {})
        return subprocess.run([sys.executable, "-I", tool] + list(args) + extra, cwd=self.repo, capture_output=True,
                              text=True, env=e, timeout=300)

    def gate(self, *args, **kw):
        r = self.run_tool(GATE, args, **kw)
        return r.returncode, r.stdout + r.stderr

    def pr(self, *args, **kw):
        r = self.run_tool(PLUGIN_RELEASE, args, **kw)
        return r.returncode, r.stdout + r.stderr

    # the throwaway repo, its remote and the records
    def head(self, rev="HEAD"):
        return git(self.repo, "rev-parse", rev)

    def subject(self, rev="HEAD"):
        return git(self.repo, "log", "-1", "--format=%s", rev)

    def porcelain(self):
        return git(self.repo, "status", "--porcelain")

    def remote_ref(self, ref):
        """The commit the bare remote's ref names (a tag peeled), or None when it has no such ref."""
        r = subprocess.run(["git", "-C", self.bare, "rev-parse", "--verify", "-q", ref + "^{commit}"],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    def break_push(self):
        git(self.repo, "remote", "set-url", "--push", "deploy", os.path.join(TMP, f"no-such-remote-{uuid.uuid4().hex}"))

    def fix_push(self):
        git(self.repo, "remote", "set-url", "--push", "deploy", self.bare)

    def review(self, sha):
        self.record(f"opus review: PASS at {sha}")

    def write_record(self, sha, result="green", failed=(), raw=None):
        d = os.path.join(self.backstop, "records")
        os.makedirs(d, exist_ok=True)
        text = raw if raw is not None else json.dumps(
            {"sha": sha, "kinds": ["main"], "result": result, "why": "" if result == "green" else "function set: exit 1",
             "failed_ids": list(failed)})
        with open(os.path.join(d, sha + ".json"), "w") as f:
            f.write(text)

    def record_gone(self, sha):
        away = harness.tmpdir(self, prefix="gone-", dir=TMP)  # moved, never deleted
        os.replace(os.path.join(self.backstop, "records", sha + ".json"), os.path.join(away, sha + ".json"))

    def note(self, line, name=FIX_FILE):
        path = os.path.join(self.records, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write(line + "\n")

    def fix_line(self, card, ids, sha=None, name=FIX_FILE):
        line = f"fixes red {sha or self.main}: {card} {ids}"
        self.note(line, name)
        return line

    def card(self, subject, reviewed=True, files=None, base=None, tests=True):
        """A card head on its own branch from base (default M); HEAD's branch is left as it was. With tests (XLI-761,
        the card-flow gates): first the card's test-writer commit "<card> T: ..." adds test/test_card_<n>.py, red by
        assertion until card-<n>.txt exists; the card's own commit then writes card-<n>.txt with its files."""
        self.ncards += 1
        n = self.ncards
        here = git(self.repo, "rev-parse", "--abbrev-ref", "HEAD")
        git(self.repo, "checkout", "-q", "-b", f"card-{n}", base or self.main)
        files = dict(files or {})
        if tests:
            os.makedirs(os.path.join(self.repo, "test"), exist_ok=True)
            with open(os.path.join(self.repo, "test", f"test_card_{n}.py"), "w") as f:
                f.write(CARD_TEST.format(n=n))
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-q", "-m", f"{subject.split()[0]} T: card {n}'s test (red until card-{n}.txt)")
        files.setdefault(f"card-{n}.txt", subject + "\n")
        for name, text in files.items():
            path = os.path.join(self.repo, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", subject)
        sha = self.head()
        git(self.repo, "checkout", "-q", here)
        if reviewed:
            self.review(sha)
        return sha

    def stage(self):
        """From M: a reviewed card "XLI-7 B: the fix", release-1.0.0 from M with its --no-ff merge, then the reviewed
        release commit R (1.0.0). HEAD = R on release-1.0.0."""
        self.c7 = self.card("XLI-7 B: the fix")
        git(self.repo, "checkout", "-q", "-b", "release-1.0.0", self.main)
        git(self.repo, "merge", "--no-ff", "-q", "-m", f"Merge XLI-7 ({self.c7}) into release-1.0.0", self.c7)
        self.r = self.release("1.0.0")
        self.review(self.r)

    def hand_pin(self):
        """The pin commit P made by hand on R (catalog pins v1.0.0 at R), reviewed."""
        self.write_cat(catalog("v1.0.0", self.r))
        git(self.repo, "commit", "-q", "-am", "Pin the marketplace to v1.0.0")
        self.p = self.head()
        self.review(self.p)
        return self.p

    def all_four(self, pin_record=None):
        """land XLI-7 <card>; tag; pin v1.0.0 (tagged by hand first if tag was refused); main on a reviewed pin commit
        (committed by hand if pin was refused). pin_record = (result, failed_ids) for the pin commit's own record."""
        out = {"land": self.gate("land", "XLI-7", self.c7), "tag": self.gate("tag")}
        out["tagged"] = "v1.0.0" in self.tag_list()
        if not out["tagged"]:
            git(self.repo, "tag", "-a", "v1.0.0", "-m", "by hand")
        out["pin"] = self.gate("pin", "v1.0.0")
        if out["pin"][0] == 0:
            git(self.repo, "commit", "-q", "-am", "Pin the marketplace to v1.0.0")
            self.p = self.head()
            self.review(self.p)
        else:
            self.hand_pin()
        if pin_record:
            self.write_record(self.p, *pin_record)
        out["main"] = self.gate("main")
        return out

    def assert_steps(self, out, rc, text=None, steps=STEPS):
        for step in steps:
            got, o = out[step]
            self.assertEqual(got, rc, f"{step}: {o}")
            if text is not None:
                self.assertIn(text, o, step)

    def write_cat(self, cat):
        with open(os.path.join(self.repo, ".claude-plugin/marketplace.json"), "w") as f:
            json.dump(cat, f)

    def release(self, v):
        with open(os.path.join(self.repo, "plugins/datastash/.claude-plugin/plugin.json"), "w") as f:
            json.dump({"name": "datastash", "version": v}, f)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", v)
        return git(self.repo, "rev-parse", "HEAD")

    def record(self, line):
        with open(os.path.join(self.records, "review.txt"), "a") as f:
            f.write(line + "\n")

    def tag_list(self):
        return git(self.repo, "tag", "--list").split()


class ReleaseGate(GateBase):
    """tools/release-gate in a throwaway repo (on a green main)."""

    def test_tag_refused_without_a_pass_at_the_head(self):
        self.release("1.0.0")
        rc, out = self.gate("tag")
        self.assertEqual(rc, 1, out)
        self.assertIn("no recorded independent PASS", out)
        self.assertEqual(self.tag_list(), ["v0.9.9"])

    def test_a_pass_for_another_commit_does_not_count(self):
        old = git(self.repo, "rev-parse", "HEAD")
        self.record(f"opus review: PASS at {old}")
        self.release("1.0.0")
        self.assertEqual(self.gate("tag")[0], 1)
        self.assertEqual(self.tag_list(), ["v0.9.9"])

    def test_tag_with_a_pass_and_never_twice(self):
        head = self.release("1.0.0")
        self.record(f"opus review (cycle 2): PASS at {head[:7]}")
        rc, out = self.gate("tag")
        self.assertEqual(rc, 0, out)
        self.assertEqual(git(self.repo, "rev-list", "-n", "1", "v1.0.0"), head)
        self.assertEqual(self.gate("tag")[0], 1)  # v1.0.0 exists

    def test_a_fail_at_the_head_refuses(self):
        head = self.release("1.0.0")
        self.record(f"opus review: PASS at {head}")
        self.record(f"opus review: FAIL at {head}")
        rc, out = self.gate("tag")
        self.assertEqual(rc, 1)
        self.assertIn("FAIL", out)

    def test_version_must_go_up_and_the_tree_be_clean(self):
        head = self.release("0.9.8")
        self.record(f"opus review: PASS at {head}")
        self.assertEqual(self.gate("tag")[0], 1)
        head = self.release("1.0.0")
        self.record(f"opus review: PASS at {head}")
        with open(os.path.join(self.repo, "stray"), "w") as f:
            f.write("x")
        rc, out = self.gate("tag")
        self.assertEqual(rc, 1)
        self.assertIn("not clean", out)

    def test_no_records_folder_refuses(self):
        r = subprocess.run([sys.executable, "-I", GATE, "tag"], cwd=self.repo, capture_output=True, text=True,
                           env=dict(os.environ, **GIT_ID), timeout=60)
        self.assertEqual(r.returncode, 1)

    def test_pin_then_main(self):
        r = self.release("1.0.0")
        self.record(f"opus review: PASS at {r}")
        self.assertEqual(self.gate("tag")[0], 0)
        rc, out = self.gate("pin", "v1.0.0")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.repo, ".claude-plugin/marketplace.json")) as f:
            self.assertEqual(ds.catalog_pin(json.load(f)), ("v1.0.0", r))
        git(self.repo, "commit", "-q", "-am", "pin v1.0.0")
        p = git(self.repo, "rev-parse", "HEAD")
        rc, out = self.gate("main")
        self.assertEqual(rc, 1)  # the pin commit itself is not reviewed yet
        self.record(f"opus review: PASS at {p}")
        rc, out = self.gate("main")
        self.assertEqual(rc, 0, out)

    def test_pin_turns_the_unpinned_catalog_into_the_tag_pin(self):
        self.write_cat({"name": "datastash", "plugins": [{"name": "datastash", "source": "./plugins/datastash",
                                                          "description": "d"}]})
        r = self.release("1.0.0")
        self.record(f"opus review: PASS at {r}")
        self.assertEqual(self.gate("main")[0], 1)  # no pin: main refused
        self.assertEqual(self.gate("tag")[0], 0)
        rc, out = self.gate("pin", "v1.0.0")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.repo, ".claude-plugin/marketplace.json")) as f:
            self.assertEqual(ds.catalog_pin(json.load(f)), ("v1.0.0", r))

    def test_pin_refused_for_an_unreviewed_tag_and_main_for_a_wrong_pin(self):
        r = self.release("1.0.0")
        git(self.repo, "tag", "-a", "v1.0.0", "-m", "made by hand")
        self.assertEqual(self.gate("pin", "v1.0.0")[0], 1)
        self.write_cat(catalog("v1.0.0", "e" * 40))
        git(self.repo, "commit", "-q", "-am", "wrong pin")
        self.record(f"opus review: PASS at {git(self.repo, 'rev-parse', 'HEAD')}")
        self.record(f"opus review: PASS at {r}")
        rc, out = self.gate("main")
        self.assertEqual(rc, 1)
        self.assertIn("not that tag's commit", out)


class MainGreen(GateBase):
    """XLI-759: release-gate land, and MAIN-GREEN in land, tag, pin and main (the remote main's full-run record)."""

    def test_w1_red_main_without_a_fix_line_refuses_all_four(self):
        self.write_record(self.main, "red", [IA])
        self.stage()
        out = self.all_four(pin_record=("green", []))
        self.assert_steps(out, 1, "is red")
        self.assertFalse(out["tagged"], "tag made v1.0.0 on a red main")

    def test_w2_no_main_record_refuses_all_four(self):
        self.backstop = os.path.realpath(harness.tmpdir(self, prefix="gate-backstop-empty-", dir=TMP))
        os.makedirs(os.path.join(self.backstop, "records"))
        self.stage()
        out = self.all_four()
        self.assert_steps(out, 1, "no full-run record yet")
        self.assertFalse(out["tagged"])

    def test_w3_green_main_allows_all_four_without_a_pin_record(self):
        self.stage()
        out = self.all_four()
        self.assert_steps(out, 0)
        self.assertIn(f"ok: land XLI-7 {self.c7[:12]}", out["land"][1])
        self.assertTrue(out["tagged"])
        self.assertFalse(os.path.exists(os.path.join(self.backstop, "records", self.p + ".json")))

    def test_w4_no_backstop_or_an_unreadable_remote_refuses(self):
        self.stage()
        r = self.run_tool(GATE, ["land", "XLI-7", self.c7], backstop=False)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("--backstop", r.stderr)
        r = self.run_tool(GATE, ["land", "XLI-7", self.c7], backstop=False, env={"RELEASE_GATE_BACKSTOP": self.backstop})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # the env names the folder as well
        rc, out = self.gate("land", "XLI-7", self.c7, "--remote", "nosuch")
        self.assertEqual(rc, 1, out)
        git(self.repo, "remote", "add", "gone", os.path.join(TMP, f"no-such-remote-{uuid.uuid4().hex}"))
        rc, out = self.gate("land", "--remote", "gone", "XLI-7", self.c7)
        self.assertEqual(rc, 1, out)
        rc, out = self.gate("land", "XLI-7", self.c7, "--remote", "deploy")
        self.assertEqual(rc, 0, out)

    def test_w5_land_needs_the_card_s_own_reviewed_head(self):
        x8 = self.card("XLI-8 B: another fix")
        rc, out = self.gate("land", "XLI-7", x8)
        self.assertEqual(rc, 1, out)
        self.assertIn("is not a XLI-7 commit", out)
        u7 = self.card("XLI-7 B: not reviewed", reviewed=False)
        rc, out = self.gate("land", "XLI-7", u7)
        self.assertEqual(rc, 1, out)
        self.assertIn("no recorded independent PASS", out)
        rc, out = self.gate("land", "XLI-70", x8)
        self.assertEqual(rc, 1, out)
        x70 = self.card("XLI-70 B: a card with a longer number")
        rc, out = self.gate("land", "XLI-7", x70)  # "XLI-7" is not a whole word of "XLI-70"
        self.assertEqual(rc, 1, out)
        self.assertIn("is not a XLI-7 commit", out)
        rc, out = self.gate("land", "XLI-70", x70)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"ok: land XLI-70 {x70[:12]}", out)

    def test_w6_red_main_with_its_fix_and_a_green_pin_allows_all_four(self):
        self.write_record(self.main, "red", [IA, IB])
        self.fix_line("XLI-7", IA)
        self.stage()
        self.assert_steps(self.all_four(pin_record=("green", [])), 0)

    def test_w7_the_pin_still_red_on_the_named_id_refuses_main(self):
        self.write_record(self.main, "red", [IA])
        self.fix_line("XLI-7", IA)
        self.stage()
        out = self.all_four(pin_record=("red", [IA]))
        self.assert_steps(out, 0, steps=("land", "tag", "pin"))
        self.assertEqual(out["main"][0], 1, out["main"][1])
        self.assertIn(f"is red on {IA}", out["main"][1])

    def test_w8_the_pin_red_elsewhere_or_unrecorded_refuses_main(self):
        self.write_record(self.main, "red", [IA])
        self.fix_line("XLI-7", IA)
        self.stage()
        out = self.all_four(pin_record=("red", [IB]))
        self.assert_steps(out, 0, steps=("land", "tag", "pin"))
        self.assertEqual(out["main"][0], 1, out["main"][1])
        self.assertIn("is red", out["main"][1])
        self.record_gone(self.p)
        rc, o = self.gate("main")
        self.assertEqual(rc, 1, o)
        self.assertIn("has no full-run record yet", o)

    def test_w9_a_fix_line_naming_an_id_that_is_not_red_refuses(self):
        self.write_record(self.main, "red", [IA])
        self.fix_line("XLI-7", f"{IA} {IB}")
        self.stage()
        self.assert_steps(self.all_four(pin_record=("green", [])), 1, "not red")

    def test_w10_on_a_red_main_only_the_named_fix_lands(self):
        self.write_record(self.main, "red", [IA])
        self.fix_line("XLI-7", IA)
        c7 = self.card("XLI-7 B: the fix")
        rc, out = self.gate("land", "XLI-7", c7)  # no release commit, no pin record yet
        self.assertEqual(rc, 0, out)
        c8 = self.card("XLI-8 B: another fix")
        rc, out = self.gate("land", "XLI-8", c8)
        self.assertEqual(rc, 1, out)
        self.assertIn("only its named fix XLI-7 may land", out)

    def test_w11_the_named_fix_must_be_in_the_release(self):
        self.write_record(self.main, "red", [IA])
        self.fix_line("XLI-8", IA)
        self.stage()
        out = self.all_four(pin_record=("green", []))
        self.assert_steps(out, 1, steps=("land",))
        self.assertIn("only its named fix XLI-8 may land", out["land"][1])
        self.assert_steps(out, 1, "XLI-8 is not in the release", steps=("tag", "pin", "main"))

    def test_w12_one_fix_line_for_main_s_sha(self):
        self.write_record(self.main, "red", [IA])
        c7 = self.card("XLI-7 B: the fix")
        self.fix_line("XLI-7", IA, sha="e" * 40)
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("no line 'fixes red", out)
        line = self.fix_line("XLI-7", IA)
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        self.note(line + " ")  # the same line again: counts once
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        self.fix_line("XLI-9", IA)
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("more than one", out)

    def test_w13_none_only_when_nothing_failed(self):
        self.write_record(self.main, "red", [])
        self.fix_line("XLI-7", "none")
        c7 = self.card("XLI-7 B: the fix")
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        self.write_record(self.main, "red", [IA])
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("not red", out)

    def w19(self, raw, text):
        self.stage()
        self.write_record(self.main, raw=raw)
        for step in ("land", "tag"):
            rc, out = self.gate("land", "XLI-7", self.c7) if step == "land" else self.gate("tag")
            self.assertEqual(rc, 1, f"{step}: {out}")
            self.assertIn(text, out, step)
        self.assertNotIn("v1.0.0", self.tag_list())
        git(self.repo, "tag", "-a", "v1.0.0", "-m", "by hand")
        rc, out = self.gate("pin", "v1.0.0")
        self.assertEqual(rc, 1, out)
        self.assertIn(text, out)
        self.assertEqual(self.porcelain(), "")
        self.hand_pin()
        rc, out = self.gate("main")
        self.assertEqual(rc, 1, out)
        self.assertIn(text, out)

    def test_w19_a_record_that_is_not_json_is_never_read(self):
        self.w19("{not json", "unreadable full-run record")

    def test_w19_a_record_of_another_sha_is_not_main_s(self):
        self.w19(json.dumps({"sha": "e" * 40, "result": "green", "failed_ids": []}), "is not a full-run record")

    def test_w19_a_result_neither_green_nor_red(self):
        self.w19(json.dumps({"sha": self.main, "result": "yellow", "failed_ids": []}), "is not a full-run record")

    def test_w19_a_json_list_is_not_a_record(self):
        self.w19(json.dumps([self.main, "green", []]), "is not a full-run record")

    def test_w21_only_a_fix_line_file_counts(self):
        self.write_record(self.main, "red", [IA])
        c7 = self.card("XLI-7 B: the fix")
        line = f"fixes red {self.main}: XLI-7 {IA}"
        self.note(line, "notes.md")
        self.record(line)  # the review file
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("no line 'fixes red", out)
        self.note(line, os.path.join("plugin-1.0.0", FIX_FILE))
        rc, out = self.gate("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)


class PluginRelease(GateBase):
    """XLI-759: tools/plugin-release start, land, tag, pin and main, pushing only to the throwaway bare remote."""

    def test_w14_a_whole_release_on_a_green_main(self):
        c7 = self.card("XLI-7 B: the fix")
        rc, out = self.pr("start", "1.0.0")
        self.assertEqual(rc, 0, out)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "release-1.0.0")
        self.assertEqual(self.head(), self.main)
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.subject(), f"Merge XLI-7 ({c7}) into release-1.0.0")
        self.assertEqual(self.head("HEAD^2"), c7)
        r = self.release("1.0.0")
        self.review(r)
        rc, out = self.pr("tag")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.remote_ref("refs/tags/v1.0.0"), r)
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 0, out)
        p = self.head()
        self.assertEqual(self.head("HEAD^"), r)
        self.assertEqual(git(self.repo, "diff", "--name-only", r, p), ".claude-plugin/marketplace.json")
        self.assertEqual(self.subject(), "Pin the marketplace to v1.0.0")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), p)
        self.assertEqual(self.remote_ref("refs/heads/main"), self.main)
        self.assertIn("then run plugin-release main", out)
        self.assertNotIn("release-gate main", out)
        self.review(p)
        rc, out = self.pr("main")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.remote_ref("refs/heads/main"), p)

    def test_w15_a_red_main_stops_every_step(self):
        c7 = self.card("XLI-7 B: the fix")
        c8 = self.card("XLI-8 B: another fix")
        self.assertEqual(self.pr("start", "1.0.0")[0], 0)
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        self.write_record(self.main, "red", [IA])  # main turned red; no fix line
        h = self.head()
        rc, out = self.pr("land", "XLI-8", c8)
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.head(), h)
        r = self.release("1.0.0")
        self.review(r)
        rc, out = self.pr("tag")
        self.assertEqual(rc, 1, out)
        self.assertNotIn("v1.0.0", self.tag_list())
        self.assertIsNone(self.remote_ref("refs/tags/v1.0.0"))
        git(self.repo, "tag", "-a", "v1.0.0", "-m", "by hand")
        rc, out = self.pr("tag")
        self.assertEqual(rc, 1, out)
        self.assertIn("is red", out)
        self.assertIsNone(self.remote_ref("refs/tags/v1.0.0"))
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.head(), r)
        self.assertEqual(self.porcelain(), "")
        self.assertIsNone(self.remote_ref("refs/heads/release-1.0.0"))
        self.r = r
        self.hand_pin()
        rc, out = self.pr("main")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.remote_ref("refs/heads/main"), self.main)

    def test_w16_a_card_that_does_not_merge_cleanly_is_aborted(self):
        c7 = self.card("XLI-7 B: the fix", files={"same.txt": "seven\n"})
        c8 = self.card("XLI-8 B: another fix", files={"same.txt": "eight\n"})
        self.assertEqual(self.pr("start", "1.0.0")[0], 0)
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        h = self.head()
        rc, out = self.pr("land", "XLI-8", c8)
        self.assertEqual(rc, 1, out)
        self.assertIn("does not merge cleanly", out)
        self.assertEqual(self.head(), h)
        self.assertEqual(self.porcelain(), "")

    def test_w17_start_needs_a_clean_tree_and_n_n_n(self):
        stray = os.path.join(self.repo, "stray")
        with open(stray, "w") as f:
            f.write("x")
        rc, out = self.pr("start", "1.0.0")
        self.assertEqual(rc, 1, out)
        self.assertIn("not clean", out)
        self.assertEqual(git(self.repo, "branch", "--list", "release-1.0.0"), "")
        os.replace(stray, os.path.join(harness.tmpdir(self, prefix="stray-", dir=TMP), "stray"))
        rc, out = self.pr("start", "v1.0.0")
        self.assertEqual(rc, 2, out)

    def backstop_pass(self, root, trash):
        r = subprocess.run([sys.executable, "-I", BACKSTOP, "pass", "--root", root, "--remote", self.bare, "--trash",
                            trash], capture_output=True, text=True, env=dict(os.environ, **GIT_ID), timeout=600)
        return r.returncode, r.stdout + r.stderr

    def test_w18_the_real_path_through_backstop_records(self):
        test = os.path.join(self.repo, "test")
        os.makedirs(test)
        shutil.copy(os.path.join(ROOT, "test", "run-sets.sh"), os.path.join(test, "run-sets.sh"))
        files = {"install-set.txt": "test_c.py\n",
                 "test_c.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                              "        self.assertTrue(True)\n",
                 "test_a.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                              "        self.assertEqual(1, 2)\n"}
        for name, text in files.items():
            with open(os.path.join(test, name), "w") as f:
                f.write(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "tests: one passing, one failing")
        m = self.main = self.head()
        git(self.repo, "push", "-q", "deploy", "main")
        root = os.path.realpath(harness.tmpdir(self, prefix="bs-root-", dir=TMP))
        trash = os.path.realpath(harness.tmpdir(self, prefix="bs-trash-", dir=TMP))
        self.backstop = root
        rc, out = self.backstop_pass(root, trash)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"backstop: {m[:12]} red (main)", out)
        with open(os.path.join(root, "records", m + ".json")) as f:
            self.assertEqual(json.load(f)["failed_ids"], ["test/test_a.py::T::test_it"])
        self.fix_line("XLI-7", "test/test_a.py::T::test_it")
        c7 = self.card("XLI-7 B: test_a passes", base=m, files={"test/test_a.py": files["test_a.py"].replace(
            "assertEqual(1, 2)", "assertEqual(2, 2)")})
        rc, out = self.pr("start", "1.0.0")
        self.assertEqual(rc, 0, out)
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        r = self.release("1.0.0")
        self.review(r)
        git(self.repo, "push", "-q", "deploy", "HEAD:refs/heads/release-1.0.0")
        rc, out = self.backstop_pass(root, trash)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"backstop: {r[:12]} green (release-1.0.0)", out)
        rc, out = self.pr("tag")
        self.assertEqual(rc, 0, out)
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 0, out)
        p = self.head()
        self.review(p)
        rc, out = self.pr("main")
        self.assertEqual(rc, 1, out)
        self.assertIn("has no full-run record yet", out)
        rc, out = self.backstop_pass(root, trash)
        self.assertEqual(rc, 0, out)
        self.assertIn(f"backstop: {p[:12]} green (release-1.0.0)", out)
        rc, out = self.pr("main")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.remote_ref("refs/heads/main"), p)

    def test_w20_failed_pushes_are_rerun_safely(self):
        c7 = self.card("XLI-7 B: the fix")
        self.assertEqual(self.pr("start", "1.0.0")[0], 0)
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 0, out)
        r = self.release("1.0.0")
        self.review(r)
        self.break_push()
        rc, out = self.pr("tag")
        self.assertEqual(rc, 1, out)
        self.assertIn("v1.0.0", self.tag_list())
        self.assertIsNone(self.remote_ref("refs/tags/v1.0.0"))
        rc, out = self.gate("tag")
        self.assertEqual(rc, 1, out)
        self.assertIn("already exists", out)
        self.fix_push()
        rc, out = self.pr("tag")
        self.assertEqual(rc, 0, out)
        self.assertIn("ok: v1.0.0 already tags", out)
        self.assertEqual(self.remote_ref("refs/tags/v1.0.0"), r)
        self.assertEqual(sorted(self.tag_list()), ["v0.9.9", "v1.0.0"])
        self.break_push()
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 1, out)
        p = self.head()
        self.assertNotEqual(p, r)
        self.assertEqual(self.head("HEAD^"), r)
        self.assertIsNone(self.remote_ref("refs/heads/release-1.0.0"))
        self.fix_push()
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.head(), p)
        self.assertEqual(git(self.repo, "rev-list", "--count", f"{r}..HEAD"), "1")
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), p)
        self.review(p)
        rc, out = self.gate("tag", "--again")
        self.assertEqual(rc, 1, out)
        self.assertIn("does not tag HEAD", out)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "after the pin")
        rc, out = self.pr("pin", "1.0.0")
        self.assertEqual(rc, 1, out)
        self.assertIn("is not its pin commit", out)
        self.assertEqual(self.remote_ref("refs/heads/release-1.0.0"), p)
        git(self.repo, "reset", "-q", "--hard", p)
        self.break_push()
        rc, out = self.pr("main")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.remote_ref("refs/heads/main"), self.main)
        self.fix_push()
        rc, out = self.pr("main")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.remote_ref("refs/heads/main"), p)

    def test_w22_a_builder_edit_of_the_writer_s_test_stops_the_land(self):
        """XLI-761 Done-test: a planted builder test edit makes the script refuse that card's merge."""
        weak = CARD_TEST.format(n=1).replace("self.assertTrue(os.path", "self.assertTrue(True or os.path")
        c7 = self.card("XLI-7 B: the fix and a weaker test", files={"test/test_card_1.py": weak})
        self.assertEqual(self.pr("start", "1.0.0")[0], 0)
        h = self.head()
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("test/test_card_1.py: XLI-7's test writer's", out)
        self.assertNotIn("ok: land", out)
        self.assertEqual(self.head(), h)
        self.assertEqual(self.porcelain(), "")

    def test_w23_a_card_with_no_test_writer_commit_stops_the_land(self):
        c7 = self.card("XLI-7 B: the fix", tests=False)
        self.assertEqual(self.pr("start", "1.0.0")[0], 0)
        h = self.head()
        rc, out = self.pr("land", "XLI-7", c7)
        self.assertEqual(rc, 1, out)
        self.assertIn("XLI-7 has no test-writer commit", out)
        self.assertEqual(self.head(), h)


if __name__ == "__main__":
    unittest.main()
