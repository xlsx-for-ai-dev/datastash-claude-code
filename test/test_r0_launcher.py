#!/usr/bin/env python3
"""Offline tests for XLI-762 (REFACTOR P1-15, R0): the launchers know scripts/parts/MANIFEST before any part ships.
- parts_whole(scripts, uid=None): a copy with no parts entry is judged as before (True). Else parts/ must be a real
  folder, MANIFEST a plain file of part names ([A-Za-z0-9_-]+, each once; blank and # lines skipped), and every listed
  parts/<name>.py a plain file, none a link; with uid, each owned by uid. A parts folder with no MANIFEST is broken
  (XPM ruling N4 (b), 12-09). Anything else, or an error reading them: False, never an exception.
- The dds launcher (FIXED_LAUNCHER_TEXT) holds the same parts_whole text word for word, and its _whole uses it, so
  pick() never runs a copy with a listed part missing and falls back to the newest whole copy.
- The in-session switch (_usable_copy, through switch_target and follow_target) uses it with this user's uid.
- A copy with no parts entry is judged exactly as before by both (a plain copy, a copy with no script, a copy whose
  plugin.json names another plugin).
- The launcher file runs as a program (python3 -I <launcher>), the way the dds command runs.
No network, no Claude Code run; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_r0_launcher.py"""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import ds, TMP  # noqa: E402

PLUGIN = os.path.join(HERE, "..", "plugins", "datastash")
FAKE = ('import os\n\n\ndef main():\n'
        '    print("ran", os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))\n'
        '    return 0\n')


def wr(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def copy(base, version, script=FAKE, manifest=None, parts=()):
    """A plugin copy <base>/<version>: scripts/datastash, .claude-plugin/plugin.json and, when manifest is given,
    scripts/parts/MANIFEST with that text and a part file per name in parts."""
    root = os.path.join(base, version)
    wr(os.path.join(root, "scripts", "datastash"), script)
    wr(os.path.join(root, ".claude-plugin", "plugin.json"), json.dumps({"name": "datastash", "version": version}))
    if manifest is not None:
        wr(os.path.join(root, "scripts", "parts", "MANIFEST"), manifest)
    for n in parts:
        wr(os.path.join(root, "scripts", "parts", n + ".py"), f"X_{n} = 1\n")
    return root


def pw(*args):
    """ds.parts_whole(*args); a script without it fails the test as an assertion."""
    f = getattr(ds, "parts_whole", None)
    assert callable(f), "the script defines no parts_whole (XLI-762)"
    return f(*args)


def launcher():
    ns = {"__name__": "ds_launcher", "__file__": os.path.join(ds.CONF, "bin", "datastash")}
    exec(compile(ds.FIXED_LAUNCHER_TEXT, "ds_launcher", "exec"), ns)
    return ns


class Base(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(harness.tmpdir(self, prefix="r0-", dir=TMP))
        self.s = os.path.join(self.top, "scripts")
        os.makedirs(self.s)
        wr(os.path.join(self.s, "datastash"), FAKE)

    def parts(self, manifest, names=()):
        wr(os.path.join(self.s, "parts", "MANIFEST"), manifest)
        for n in names:
            wr(os.path.join(self.s, "parts", n + ".py"), "x = 1\n")

    def calls(self, *lines):
        """XLI-873: the copy's main script is FAKE plus these lines (each a _part("<name>") line, as move.py writes)."""
        wr(os.path.join(self.s, "datastash"), FAKE + "".join(x + "\n" for x in lines))


class PartsWhole(Base):
    def test_no_parts_entry_is_todays_rule(self):
        self.assertIs(pw(self.s), True)
        self.assertIs(pw(self.s, os.getuid()), True)
        self.assertIs(pw(os.path.join(self.top, "no-such-folder")), True)

    def test_a_parts_folder_with_no_manifest_fails(self):
        os.makedirs(os.path.join(self.s, "parts", "__pycache__"))
        self.assertIs(pw(self.s), False)
        self.assertIs(pw(self.s, os.getuid()), False)
        wr(os.path.join(self.s, "parts", "fp.py"), "x = 1\n")
        self.assertIs(pw(self.s), False, "a part file but no MANIFEST")

    def test_an_empty_or_comment_only_manifest_is_zero_parts(self):
        for text in ("", "\n\n", "# parts of the datastash script\n\n  # none yet\n"):
            with self.subTest(text=text):
                self.parts(text)
                self.assertIs(pw(self.s), True)

    def test_every_listed_part_present(self):
        self.parts("# list\nfp\n\n  week_a \nz-9\n", ["fp", "week_a", "z-9"])
        self.assertIs(pw(self.s), True)
        self.assertIs(pw(self.s, os.getuid()), True)

    def test_a_missing_part_fails(self):
        self.parts("fp\nweek\n", ["fp"])
        self.assertIs(pw(self.s), False)

    def test_links_never_count(self):
        self.parts("fp\n", [])
        real = os.path.join(self.top, "real-fp.py")
        wr(real, "x = 1\n")
        os.symlink(real, os.path.join(self.s, "parts", "fp.py"))
        self.assertIs(pw(self.s), False, "a part that is a link")
        os.replace(os.path.join(self.s, "parts"), os.path.join(self.top, "parts-elsewhere"))
        os.symlink(os.path.join(self.top, "parts-elsewhere"), os.path.join(self.s, "parts"))
        self.assertIs(pw(self.s), False, "a parts folder that is a link")

    def test_a_linked_or_odd_manifest_or_parts_entry_fails(self):
        wr(os.path.join(self.top, "m"), "fp\n")
        os.makedirs(os.path.join(self.s, "parts"))
        wr(os.path.join(self.s, "parts", "fp.py"), "x = 1\n")
        os.symlink(os.path.join(self.top, "m"), os.path.join(self.s, "parts", "MANIFEST"))
        self.assertIs(pw(self.s), False, "MANIFEST a link")
        os.replace(os.path.join(self.s, "parts", "MANIFEST"), os.path.join(self.top, "m-link"))
        os.makedirs(os.path.join(self.s, "parts", "MANIFEST"))
        self.assertIs(pw(self.s), False, "MANIFEST a folder")
        os.replace(os.path.join(self.s, "parts"), os.path.join(self.top, "parts-old"))
        wr(os.path.join(self.s, "parts"), "not a folder\n")
        self.assertIs(pw(self.s), False, "parts a file")

    def test_a_bad_list_fails(self):
        for text in ("fp\nfp\n", "fp.py\n", "f p\n", "../fp\n"):
            with self.subTest(text=text):
                self.parts(text, ["fp"])
                self.assertIs(pw(self.s), False)
        with open(os.path.join(self.s, "parts", "MANIFEST"), "wb") as f:
            f.write(b"fp\n\xff\n")
        self.assertIs(pw(self.s), False, "not utf-8")

    def test_another_users_parts_fail_only_when_uid_is_asked(self):
        self.parts("fp\n", ["fp"])
        self.assertIs(pw(self.s, os.getuid() + 1), False)
        self.assertIs(pw(self.s), True)

    @unittest.skipIf(os.getuid() == 0, "root reads any folder")
    def test_an_unreadable_parts_folder_fails_without_raising(self):
        self.parts("fp\n", ["fp"])
        p = os.path.join(self.s, "parts")
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o700)
        self.assertIs(pw(self.s), False)

    def test_a_called_part_the_manifest_does_not_list_fails(self):
        """XLI-873: main calls _part("zz") but MANIFEST lists only fp: that copy stops at start (RuntimeError)."""
        self.calls('_part("fp")', '_part("zz")')
        self.parts("fp\n", ["fp"])
        self.assertIs(pw(self.s), False)
        self.assertIs(pw(self.s, os.getuid()), False)
        self.calls('_part("fp")', '    _part("zz")  ')
        self.assertIs(pw(self.s), False, "a part line is judged stripped (reassemble.py's rule)")

    def test_a_called_part_with_no_parts_folder_fails(self):
        """XLI-873: main calls _part("fp") and there is no parts folder: that copy stops at start."""
        self.calls('_part("fp")')
        self.assertIs(pw(self.s), False)
        self.assertIs(pw(self.s, os.getuid()), False)

    def test_a_called_listed_part_whose_file_is_missing_fails(self):
        """XLI-873 (ruling Q2): main calls _part("fp"), MANIFEST lists it, parts/fp.py is not there: broken."""
        self.calls('_part("fp")')
        self.parts("fp\n", [])
        self.assertIs(pw(self.s), False)
        self.assertIs(pw(self.s, os.getuid()), False)

    def test_every_called_part_listed_is_whole(self):
        self.calls('_part("fp")', '_part("week_a")')
        self.parts("fp\nweek_a\nspare\n", ["fp", "week_a", "spare"])
        self.assertIs(pw(self.s), True, "a listed part main never calls does not stop the program")
        self.assertIs(pw(self.s, os.getuid()), True)
        self.calls('x = _part("zz")', '# _part("zz")', 'def _part(name):', '    """_part("zz") once"""')
        self.assertIs(pw(self.s), True, "only a line that is exactly _part(\"<name>\") is a part line")


class Launcher(Base):
    def test_the_launcher_holds_the_same_text_once_and_no_marker(self):
        src = getattr(ds, "PARTS_CHECK_SRC", None)
        self.assertIsInstance(src, str, "the script defines no PARTS_CHECK_SRC (XLI-762)")
        self.assertEqual(ds.FIXED_LAUNCHER_TEXT.count(src), 1)
        self.assertNotIn("# @parts_whole@", ds.FIXED_LAUNCHER_TEXT)
        self.assertIn("\nimport stat\n", ds.FIXED_LAUNCHER_TEXT)
        ns = launcher()
        self.assertIs(ns["parts_whole"](self.s), True)

    def test_whole_needs_every_listed_part(self):
        ns = launcher()
        cache = os.path.join(self.top, "cache")
        plain = copy(cache, "1.0.1")
        good = copy(cache, "1.0.2", manifest="fp\n", parts=["fp"])
        bad = copy(cache, "1.0.3", manifest="fp\nweek\n", parts=["fp"])
        nolist = copy(cache, "1.0.4", parts=["fp"])
        self.assertEqual([ns["_whole"](r) for r in (plain, good, bad, nolist)], [True, True, False, False])

    def test_whole_needs_every_called_part_listed(self):
        """XLI-873: the launcher's _whole and pick() refuse a copy whose main calls a part it cannot load."""
        ns = launcher()
        claude = os.path.join(self.top, "claude")
        cache = os.path.join(claude, "plugins", "cache", "datastash", "datastash")
        old = copy(cache, "1.0.1")
        good = copy(cache, "1.0.2", script=FAKE + '_part("fp")\n', manifest="fp\n", parts=["fp"])
        unlisted = copy(cache, "1.0.3", script=FAKE + '_part("fp")\n_part("zz")\n', manifest="fp\n", parts=["fp"])
        nofolder = copy(cache, "1.0.4", script=FAKE + '_part("fp")\n')
        self.assertEqual([ns["_whole"](r) for r in (old, good, unlisted, nofolder)], [True, True, False, False])
        for bad in (unlisted, nofolder):
            with self.subTest(bad=bad):
                wr(os.path.join(claude, "plugins", "installed_plugins.json"), json.dumps(
                    {"plugins": {"datastash@datastash": [{"version": "9", "installPath": bad}]}}))
                self.assertEqual(ns["pick"](bad, claude), os.path.realpath(good), "the newest whole copy")

    def test_no_parts_entry_is_judged_as_before(self):
        ns = launcher()
        cache = os.path.join(self.top, "cache")
        plain = copy(cache, "1.0.1")
        other = copy(cache, "1.0.2")
        wr(os.path.join(other, ".claude-plugin", "plugin.json"), json.dumps({"name": "not-datastash"}))
        noscript = copy(cache, "1.0.3")
        os.replace(os.path.join(noscript, "scripts", "datastash"), os.path.join(self.top, "script-gone"))
        self.assertEqual([ns["_whole"](r) for r in (plain, other, noscript, "relative/path", None)],
                         [True, False, False, False, False])

    def test_pick_falls_back_past_a_copy_with_a_missing_part(self):
        ns = launcher()
        claude = os.path.join(self.top, "claude")
        cache = os.path.join(claude, "plugins", "cache", "datastash", "datastash")
        old = copy(cache, "1.0.1")
        new = copy(cache, "1.0.2", manifest="fp\n", parts=[])
        wr(os.path.join(claude, "plugins", "installed_plugins.json"), json.dumps(
            {"plugins": {"datastash@datastash": [{"version": "1.0.2", "installPath": new}]}}))
        self.assertEqual(ns["pick"](None, claude), os.path.realpath(old))
        self.assertEqual(ns["pick"](new, claude), os.path.realpath(old))
        wr(os.path.join(new, "scripts", "parts", "fp.py"), "x = 1\n")
        self.assertEqual(ns["pick"](None, claude), os.path.realpath(new))

    def test_the_launcher_file_runs_as_a_program(self):
        claude = os.path.join(self.top, "claude")
        cache = os.path.join(claude, "plugins", "cache", "datastash", "datastash")
        copy(cache, "1.0.1")
        new = copy(cache, "1.0.2", manifest="fp\n", parts=[])
        wr(os.path.join(claude, "plugins", "installed_plugins.json"), json.dumps(
            {"plugins": {"datastash@datastash": [{"version": "1.0.2", "installPath": new}]}}))
        prog = os.path.join(self.top, "bin", "datastash")
        wr(prog, ds.FIXED_LAUNCHER_TEXT)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=claude)
        for k in ("DATASTASH_RUN_ROOT", "CLAUDE_PLUGIN_ROOT"):
            env.pop(k, None)
        p = subprocess.run([sys.executable, "-I", prog], cwd=self.top, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((p.returncode, p.stdout), (0, "ran 1.0.1\n"), p.stderr)
        wr(os.path.join(new, "scripts", "parts", "fp.py"), "x = 1\n")
        p = subprocess.run([sys.executable, "-I", prog], cwd=self.top, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((p.returncode, p.stdout), (0, "ran 1.0.2\n"), p.stderr)


class Switch(unittest.TestCase):
    """The in-session switch (XLI-506) judges the newer copy's parts too (test_xli506.py's layout)."""
    def setUp(self):
        self.top = os.path.realpath(harness.tmpdir(self, prefix="r0sw-", dir=TMP))
        self.plugins = os.path.join(self.top, "plugins")
        self.base = os.path.join(self.plugins, "cache", "datastash", "datastash")
        ign = shutil.ignore_patterns("__pycache__", "*.pyc", "parts")
        self.old = os.path.join(self.base, "1.0.73")
        self.new = os.path.join(self.base, "1.0.74")
        for root, v in ((self.old, "1.0.73"), (self.new, "1.0.74")):
            shutil.copytree(PLUGIN, root, ignore=ign)
            p = os.path.join(root, ".claude-plugin", "plugin.json")
            with open(p) as f:
                d = json.load(f)
            d["version"] = v
            with open(p, "w") as f:
                json.dump(d, f)
            wr(os.path.join(root, "scripts", "datastash"), FAKE)  # no _part line, whatever the real plugin holds
        wr(os.path.join(self.plugins, "installed_plugins.json"), json.dumps({"version": 2, "plugins": {
            "datastash@datastash": [{"scope": "user", "version": "1.0.74", "installPath": self.new}]}}))
        self.folder = os.path.realpath(harness.tmpdir(self, prefix="proj-", dir=TMP))
        if os.path.exists(ds.CONSENT_PATH):  # self-update on (the default)
            os.replace(ds.CONSENT_PATH, os.path.join(self.top, "old-consent"))
        self.saved = {k: getattr(ds, k) for k in ("PLUGIN_ROOT", "PLUGIN_VERSION")}
        ds.PLUGIN_ROOT, ds.PLUGIN_VERSION = self.old, "1.0.73"
        self.sid = "sess-r0"
        ds.ensure_dirs()
        ds.write_private(ds._run_version_path(self.sid), json.dumps({"version": "1.0.74", "from": "1.0.73"}))
        self.addCleanup(lambda: os.path.exists(ds._run_version_path(self.sid))
                        and os.replace(ds._run_version_path(self.sid), os.path.join(self.top, "run-version")))

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ds, k, v)

    def both(self):
        return ds.switch_target(self.folder), ds.follow_target(self.sid)

    def test_no_parts_entry_switches_as_before(self):
        self.assertFalse(os.path.lexists(os.path.join(self.new, "scripts", "parts")))
        self.assertEqual(self.both(), (("1.0.74", self.new),) * 2)

    def test_every_listed_part_present_switches(self):
        wr(os.path.join(self.new, "scripts", "parts", "MANIFEST"), "fp\n")
        wr(os.path.join(self.new, "scripts", "parts", "fp.py"), "x = 1\n")
        self.assertEqual(self.both(), (("1.0.74", self.new),) * 2)

    def test_a_missing_or_linked_part_never_runs(self):
        os.makedirs(os.path.join(self.new, "scripts", "parts"))
        self.assertEqual(self.both(), (None, None), "parts folder with no MANIFEST")
        wr(os.path.join(self.new, "scripts", "parts", "MANIFEST"), "fp\n")
        self.assertEqual(self.both(), (None, None), "missing part")
        real = os.path.join(self.top, "fp.py")
        wr(real, "x = 1\n")
        os.symlink(real, os.path.join(self.new, "scripts", "parts", "fp.py"))
        self.assertEqual(self.both(), (None, None), "linked part")

    def test_a_called_part_not_listed_or_with_no_parts_folder_never_runs(self):
        """XLI-873: the newer copy's main calls _part("fp"); with no parts folder, or fp not listed, it would stop at
        start, so the switch never moves to it; listed and present, it switches."""
        with open(os.path.join(self.new, "scripts", "datastash"), "a", encoding="utf-8") as f:
            f.write('_part("fp")\n')
        self.assertEqual(self.both(), (None, None), "called, no parts folder")
        wr(os.path.join(self.new, "scripts", "parts", "MANIFEST"), "other\n")
        wr(os.path.join(self.new, "scripts", "parts", "other.py"), "x = 1\n")
        self.assertEqual(self.both(), (None, None), "called, not listed")
        wr(os.path.join(self.new, "scripts", "parts", "MANIFEST"), "other\nfp\n")
        wr(os.path.join(self.new, "scripts", "parts", "fp.py"), "x = 1\n")
        self.assertEqual(self.both(), (("1.0.74", self.new),) * 2)


if __name__ == "__main__":
    unittest.main()
