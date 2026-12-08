#!/usr/bin/env python3
"""XLI-755 (REFACTOR P1-09 ARCH-TOOLS-2, Part 2): tools/arch/reports.py, key placement, door width and tie counts.
Blind tests: written from the plan's "The checks" and Appendix A before the tool exists; every expected value is copied
from Appendix A, never computed with the tool. Fixture F comes from test/arch_fixture.py; F2 is F with line 16 replaced
by "def m5(): return SHARED". Their out folders O and O2 come from running the committed tools/arch/place.py.
- keys reports the name holding key names outside C (a29), and nothing when the script differs from SOURCE.
- counts prints door width and tie count, and against a base the new and gone pairs (new M -> H, gone M -> T).
- a usage error is argparse's own (rc 2); it imports only argparse, ast, csv, hashlib, os, sys, keyscan and reassemble.
On the base (no tool) every test fails in setUp by AssertionError "tools/arch/reports.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_arch_reports.py"""
import ast
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "arch", "reports.py")
PLACE = os.path.join(HERE, "..", "tools", "arch", "place.py")

sys.path.insert(0, HERE)
from arch_fixture import datastash_text, areas_text, KSET, BASE_JSON  # noqa: E402

# Appendix A, Part 2 expected values (copied, never computed).
F2_LINE16 = "def m5(): return SHARED"
KEYS = [
    "key-placement: A: 1 names, areas 29",
    "key-placement: 2 names hold key names: C 1, A 1; 1 outside C",
]
OTHER_SCRIPT = ["key-placement: script differs from SOURCE: nothing reported"]
COUNTS = [
    "door-width: 5 door names: C 1, W 1, H 1, A 1, T 1",
    "ties: 5 pairs, 5 refs not into K",
]
COUNTS_BASE = [
    "door-width: 4 door names: C 1, W 1, H 1, A 1",
    "ties: 5 pairs, 5 refs not into K",
    "ties: new M -> H: 1 refs",
    "ties: gone M -> T",
    "counts vs base: door names -1, pairs +0 (1 new, 1 gone), refs +0",
]
IMPORTS = {"argparse", "ast", "csv", "hashlib", "os", "sys", "keyscan", "reassemble"}


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


class ArchReports(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/arch/reports.py not found")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        lines = datastash_text().split("\n")
        lines[15] = F2_LINE16
        self.f, self.o = self._build("f", datastash_text())
        self.f2, self.o2 = self._build("f2", "\n".join(lines))

    def _build(self, name, text):
        f = os.path.join(self.tmp, name)
        os.mkdir(f)
        script = os.path.join(f, "datastash")
        areas = os.path.join(f, "areas.tsv")
        kset = os.path.join(f, "kset.txt")
        base = os.path.join(f, "base.json")
        _write(script, text)
        _write(areas, areas_text())
        _write(kset, KSET)
        _write(base, BASE_JSON)
        out = os.path.join(self.tmp, "o_" + name)
        r = subprocess.run([sys.executable, "-I", PLACE, "--script", script, "--areas", areas, "--kset", kset,
                            "--baseline", base, "--out", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "place.py failed: " + r.stderr)
        return f, out

    def _run(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True)

    def _check(self, args, expected):
        r = self._run(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), expected)

    def test_keys(self):
        self._check(["keys", "--place", self.o, "--script", os.path.join(self.f, "datastash"),
                     "--baseline", os.path.join(self.f, "base.json")], KEYS)

    def test_keys_other_script(self):
        self._check(["keys", "--place", self.o, "--script", os.path.join(self.f2, "datastash"),
                     "--baseline", os.path.join(self.f, "base.json")], OTHER_SCRIPT)

    def test_counts(self):
        self._check(["counts", "--place", self.o], COUNTS)

    def test_counts_base(self):
        self._check(["counts", "--place", self.o2, "--base", self.o], COUNTS_BASE)

    def test_usage(self):
        for argv in ([], ["keys"], ["counts"]):
            r = self._run(*argv)
            self.assertEqual(r.returncode, 2, argv)
            self.assertIn("usage:", r.stderr, argv)

    def test_imports(self):
        with open(TOOL) as f:
            tree = ast.parse(f.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertEqual(names, IMPORTS)


if __name__ == "__main__":
    unittest.main()
