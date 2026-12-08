#!/usr/bin/env python3
"""XLI-834 (REFACTOR P1-08c MANIFESTS, Part M of the XLI-832 plan): tools/arch/manifests.py, the C table and the 18
manifest skeletons built from place.py's out folder.
Blind tests: written from the plan's Contracts (manifests.py) and Appendix A2 before the tool exists; every expected
value is copied from Appendix A2, never computed with the tool. Fixture F is built with the builders of the locked
XLI-754 test (test_arch_place.py); its out folder O comes from running the committed tools/arch/place.py.
- One run writes ctable.tsv (the C names with refs in) and manifests/<X>.txt for the 18 components, 10 lines each.
- --out may be the --place folder: the 4 place files stay byte-unchanged.
- A usage error is argparse's own (rc 2); manifests.py imports only argparse, csv and os.
On the base (no tool) every test fails in setUp by AssertionError "tools/arch/manifests.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_arch_manifests.py"""
import ast
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "arch", "manifests.py")
PLACE = os.path.join(HERE, "..", "tools", "arch", "place.py")

# Reuses fixture F's builders from the locked XLI-754 test (XPM ruling R-832-2); a third user moves them to a shared helper.
sys.path.insert(0, HERE)
from test_arch_place import datastash_text, areas_text, areas_rows, KSET, BASE_JSON  # noqa: E402,F401

# Appendix A2, Part M expected values (copied, never computed).
SUMMARY = ["manifests: ok: ctable.tsv 1 rows; 18 manifests"]
CTABLE = "name\tline\tkind\trefs_in\tusers\n" + "KEY_FUNC_RE\t2\tassign\t1\tA:1\n"
C_TXT = "\n".join([
    "component: C",
    "job: key core and entry (main file, D1)",
    "areas: 2, 3, 4",
    "names: 6",
    "lines: 6",
    "door: 1 names, 1 refs in",
    "uses: none",
    "may use (v7 A): K",
    "promises: none yet",
    "tables: none yet",
]) + "\n"
A_TXT = "\n".join([
    "component: A",
    "job: agents, sessions, folders",
    "areas: 7, 8, 9, 12, 13, 16, 27, 28, 29, 36, 45, 49, 70, 101",
    "names: 15",
    "lines: 15",
    "door: 1 names, 1 refs in",
    "uses: C 1, W 1, H 1",
    "may use (v7 A): K, W, C, T, I, S, H doors",
    "promises: none yet",
    "tables: none yet",
]) + "\n"
COMPONENTS = ["A", "C", "E", "F", "G", "H", "I", "K", "L", "M", "N", "P", "Q", "R", "S", "T", "U", "W"]
CONCAT_SHA = "c4dd11b43e2440444cd1211d0f5899e7c1e44f6e7d8b7bd4f3de2bed4e1969cf"
# Contracts: manifests.py never writes these (place.py's out folder files).
PLACE_FILES = ["SOURCE", "components.tsv", "place.tsv", "ties.tsv"]
IMPORTS = {"argparse", "csv", "os"}


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def _read(path):
    with open(path) as f:
        return f.read()


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


class ArchManifests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/arch/manifests.py not found")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        f = os.path.join(self.tmp, "f")
        os.mkdir(f)
        script = os.path.join(f, "datastash")
        areas = os.path.join(f, "areas.tsv")
        kset = os.path.join(f, "kset.txt")
        base = os.path.join(f, "base.json")
        _write(script, datastash_text())
        _write(areas, areas_text())
        _write(kset, KSET)
        _write(base, BASE_JSON)
        self.o = os.path.join(self.tmp, "o")
        r = subprocess.run([sys.executable, "-I", PLACE, "--script", script, "--areas", areas, "--kset", kset,
                            "--baseline", base, "--out", self.o], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "place.py failed: " + r.stderr)
        self.m = os.path.join(self.tmp, "m")

    def _run(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True)

    def _manifests(self):
        r = self._run("--place", self.o, "--out", self.m)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_summary(self):
        r = self._manifests()
        self.assertEqual(r.stdout.splitlines(), SUMMARY)

    def test_ctable(self):
        self._manifests()
        self.assertEqual(_read(os.path.join(self.m, "ctable.tsv")), CTABLE)

    def test_c_and_a_manifests(self):
        self._manifests()
        self.assertEqual(_read(os.path.join(self.m, "manifests", "C.txt")), C_TXT)
        self.assertEqual(_read(os.path.join(self.m, "manifests", "A.txt")), A_TXT)

    def test_eighteen(self):
        self._manifests()
        d = os.path.join(self.m, "manifests")
        names = sorted(os.listdir(d))
        self.assertEqual(names, sorted(x + ".txt" for x in COMPONENTS))
        for x in COMPONENTS:
            text = _read(os.path.join(d, x + ".txt"))
            self.assertTrue(text.endswith("\n"), x)
            lines = text.split("\n")[:-1]
            self.assertEqual(len(lines), 10, x)
            self.assertEqual(lines[0], "component: " + x)
            self.assertEqual(lines[8:10], ["promises: none yet", "tables: none yet"], x)
        blob = b"".join(_bytes(os.path.join(d, n)) for n in sorted(names))
        self.assertEqual(hashlib.sha256(blob).hexdigest(), CONCAT_SHA)

    def test_out_is_place(self):
        before = {n: _bytes(os.path.join(self.o, n)) for n in PLACE_FILES}
        r = self._run("--place", self.o, "--out", self.o)
        self.assertEqual(r.returncode, 0, r.stderr)
        for n in PLACE_FILES:
            self.assertEqual(_bytes(os.path.join(self.o, n)), before[n], n)
        self.assertEqual(sorted(os.listdir(self.o)), sorted(PLACE_FILES + ["ctable.tsv", "manifests"]))

    def test_usage(self):
        r = self._run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage:", r.stderr)

    def test_imports(self):
        tree = ast.parse(_read(TOOL))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                found.add((node.module or "").split(".")[0])
        self.assertEqual(found, IMPORTS)


if __name__ == "__main__":
    unittest.main()
