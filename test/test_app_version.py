#!/usr/bin/env python3
"""XLI-895 (Plan v1, fast path): the Codex and Gemini app manifests may trail the Claude plugin version but never lead
it. tools/app_version.py (plain stdlib) holds two names:
- plain(v): True only for x.y.z with digits ("1.0.137"); a suffix ("1.0.137-r2"), a "v" prefix, "1.0" or "" is not.
- never_ahead(app, claude): True when app <= claude compared as numbers (1.0.10 is above 1.0.9); False (fail closed)
  when either side is not plain.
test_codex_plugin.py and test_gemini_extension.py assert, for their manifest, plain(app) and never_ahead(app, claude)
in place of "equal". The tool is loaded by path (app_version() below); while it is missing, every test that needs it
fails by an existence assert, never an import error. The planted release shape copies the three real manifests into a
temp folder: a Claude-only patch bump (the old equal rule fails there, never_ahead passes) and an app bumped past Claude
(never_ahead fails).
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_app_version.py"""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
TOOL = os.path.join(ROOT, "tools", "app_version.py")
CLAUDE = os.path.join("plugins", "datastash", ".claude-plugin", "plugin.json")
APPS = (os.path.join("plugins", "datastash", ".codex-plugin", "plugin.json"), "gemini-extension.json",
        os.path.join(".antigravity-plugin", "plugin.json"))  # XLI-905: the Antigravity manifest follows the same rule

_mod = []


def app_version():
    """tools/app_version.py loaded by path; missing, or without plain and never_ahead, fails as an assertion."""
    if not _mod:
        if not os.path.isfile(TOOL):
            raise AssertionError("missing: tools/app_version.py")
        spec = importlib.util.spec_from_file_location("xli895_app_version", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in ("plain", "never_ahead"):
            if not callable(getattr(mod, name, None)):
                raise AssertionError("tools/app_version.py exports no %s()" % name)
        _mod.append(mod)
    return _mod[0]


def version(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["version"]


def set_version(path, v):
    with open(path, encoding="utf-8") as f:
        man = json.load(f)
    man["version"] = v
    with open(path, "w", encoding="utf-8") as f:
        json.dump(man, f, indent=2)


class Plain(unittest.TestCase):
    def test_plain_versions(self):
        av = app_version()
        for v in ("1.0.137", "0.0.0", "1.0.10", "2.0.0", "10.20.30"):
            with self.subTest(v):
                self.assertTrue(av.plain(v))

    def test_not_plain(self):
        av = app_version()
        for v in ("1.0.137-r2", "v1.0.1", "1.0", "", "1.0.1.2", "1..1", "a.b.c", "1.0.x"):
            with self.subTest(v):
                self.assertFalse(av.plain(v))


class NeverAhead(unittest.TestCase):
    def test_equal_and_behind_pass(self):
        av = app_version()
        for app, claude in (("1.0.137", "1.0.137"), ("1.0.137", "1.0.138"), ("1.0.9", "1.0.10"),
                            ("1.9.9", "2.0.0"), ("0.9.0", "1.0.0")):
            with self.subTest(app=app, claude=claude):
                self.assertTrue(av.never_ahead(app, claude))

    def test_ahead_fails(self):
        av = app_version()
        for app, claude in (("1.0.138", "1.0.137"), ("1.0.10", "1.0.9"), ("2.0.0", "1.9.9"), ("1.1.0", "1.0.99")):
            with self.subTest(app=app, claude=claude):
                self.assertFalse(av.never_ahead(app, claude))

    def test_not_plain_on_either_side_fails_closed(self):
        av = app_version()
        for app, claude in (("1.0.137-r2", "1.0.137"), ("1.0.137", "1.0.137-r2"), ("1.0.136-r2", "1.0.137"),
                            ("v1.0.1", "1.0.1"), ("1.0.1", "v1.0.1"), ("1.0", "1.0.1"), ("1.0.1", "1.0"),
                            ("", "1.0.1"), ("1.0.1", ""), ("", "")):
            with self.subTest(app=app, claude=claude):
                self.assertFalse(av.never_ahead(app, claude))


class PlantedRelease(unittest.TestCase):
    """copies of the three real manifests in a temp folder, with the versions a release or an app day could leave"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xli895-release-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for rel in (CLAUDE,) + APPS:
            if not os.path.isfile(os.path.join(ROOT, rel)):  # an existence assert, never a copy error
                raise AssertionError("missing: " + rel)
            os.makedirs(os.path.dirname(os.path.join(self.tmp, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, rel), os.path.join(self.tmp, rel))
        self.claude = version(os.path.join(ROOT, CLAUDE))
        x, y, z = self.claude.split(".")
        self.next = "%s.%s.%d" % (x, y, int(z) + 1)

    def test_claude_only_bump_fails_the_old_rule_and_passes_never_ahead(self):
        av = app_version()
        self.assertTrue(av.plain(self.claude))
        set_version(os.path.join(self.tmp, CLAUDE), self.next)
        claude = version(os.path.join(self.tmp, CLAUDE))
        self.assertEqual(claude, self.next)
        for rel in APPS:
            with self.subTest(rel):
                app = version(os.path.join(self.tmp, rel))
                self.assertNotEqual(app, claude)  # the old assertEqual rule goes red on this release
                self.assertTrue(av.plain(app))
                self.assertTrue(av.never_ahead(app, claude))

    def test_app_bumped_past_claude_fails(self):
        av = app_version()
        for rel in APPS:
            with self.subTest(rel):
                set_version(os.path.join(self.tmp, rel), self.next)
                app = version(os.path.join(self.tmp, rel))
                self.assertTrue(av.plain(app))
                self.assertFalse(av.never_ahead(app, version(os.path.join(self.tmp, CLAUDE))))


if __name__ == "__main__":
    unittest.main()
