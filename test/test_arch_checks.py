#!/usr/bin/env python3
"""XLI-755 (REFACTOR P1-09 ARCH-TOOLS-2, Part 1): tools/arch/checks.py, the five component checks on place.py's tables.
Blind tests: written from the plan's "The checks" and Appendix A before the tool exists; every expected value is copied
from Appendix A, never computed with the tool. Fixture F comes from test/arch_fixture.py; its out folder O comes from
running the committed tools/arch/place.py, then the committed tools/arch/manifests.py --place O --out O.
- manifest, boundary-out, boundary-in, C-door and the K guard each report their planted case; every run exits 0.
- The K guard has one planted test per rule: (i) kset hash, (ii) kset name not placed K, (iii) K but neither kset nor
  import, (iv) a tie from K.
- checks.py writes nothing; a usage error is argparse's own (rc 2); it imports only argparse, csv, hashlib, os,
  subprocess, sys and tempfile.
On the base (no tool) every test fails in setUp by AssertionError "tools/arch/checks.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_arch_checks.py"""
import ast
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "arch", "checks.py")
PLACE = os.path.join(HERE, "..", "tools", "arch", "place.py")
MANIFESTS = os.path.join(HERE, "..", "tools", "arch", "manifests.py")

sys.path.insert(0, HERE)
from arch_fixture import datastash_text, areas_text, KSET, BASE_JSON  # noqa: E402

# Appendix A, Part 1 files and expected values (copied, never computed).
D1 = "component\tname\nW\tApiError\nA\tTIE\nH\tNOPE\nC\tsigned_in\n"
D2 = "component\tname\nC\tKEY_FUNC_RE\n"
K2 = "K=log,gone\n"
K3 = KSET + "\n"
S1 = [
    "manifest: 18 components, 0 findings",
    "boundary-out: H -> A: 1 refs",
    "boundary-out: M -> T: 1 refs",
    "boundary-out: 2 pairs outside may-use, 2 refs",
    "boundary-in: H: door name NOPE is not a H name",
    "boundary-in: H: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: T: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: 2 components, 3 names, 2 refs",
    "c-door: KEY_FUNC_RE 1 A:1",
    "c-door: door name signed_in is not a C name",
    "c-door: 1 private C names named from outside, 1 refs; door 0 of 1 defined",
    "k-guard: 2 K names (1 kset, 1 import), 0 findings",
    "checks: report-only: 7 findings",
]
S2_SIX = [
    "boundary-in: W: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: H: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: A: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: T: 1 names used from outside, not in its door (1 refs)",
    "boundary-in: 4 components, 4 names, 4 refs",
    "c-door: 0 private C names named from outside, 0 refs; door 1 of 1 defined",
]
S2_HEAD = S1[:4] + S2_SIX
S2 = S2_HEAD + [
    "k-guard: 2 K names (1 kset, 1 import), 0 findings",
    "checks: report-only: 6 findings",
]
S3 = ["manifest: A: line 4 differs", "manifest: 18 components, 1 findings"] + S1[1:4] + S2_SIX + [
    "k-guard: kset.txt differs from SOURCE",
    "k-guard: kset name gone is not placed K",
    "k-guard: 2 K names (1 kset, 1 import), 2 findings",
    "checks: report-only: 9 findings",
]
K_I = S2_HEAD + [
    "k-guard: kset.txt differs from SOURCE",
    "k-guard: 2 K names (1 kset, 1 import), 1 findings",
    "checks: report-only: 7 findings",
]
K_II = S2_HEAD + [
    "k-guard: kset name gone is not placed K",
    "k-guard: 2 K names (1 kset, 1 import), 1 findings",
    "checks: report-only: 7 findings",
]
K_III = S2_HEAD + [
    "k-guard: re is K but neither kset nor import",
    "k-guard: 2 K names (1 kset, 0 import), 1 findings",
    "checks: report-only: 7 findings",
]
K_IV = [
    "manifest: K: line 7 differs",
    "manifest: 18 components, 1 findings",
    "boundary-out: K -> A: 1 refs",
    "boundary-out: H -> A: 1 refs",
    "boundary-out: M -> T: 1 refs",
    "boundary-out: 3 pairs outside may-use, 3 refs",
] + S2_SIX + [
    "k-guard: K -> A: 1 refs",
    "k-guard: 2 K names (1 kset, 1 import), 1 findings",
    "checks: report-only: 9 findings",
]
IMPORTS = {"argparse", "csv", "hashlib", "os", "subprocess", "sys", "tempfile"}


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def _read(path):
    with open(path) as f:
        return f.read()


def _snapshot(top):
    out = {}
    for root, _dirs, files in os.walk(top):
        for name in files:
            p = os.path.join(root, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, top)] = f.read()
    return out


class ArchChecks(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/arch/checks.py not found")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        f = os.path.join(self.tmp, "f")
        os.mkdir(f)
        script = os.path.join(f, "datastash")
        areas = os.path.join(f, "areas.tsv")
        self.kset = os.path.join(f, "kset.txt")
        base = os.path.join(f, "base.json")
        _write(script, datastash_text())
        _write(areas, areas_text())
        _write(self.kset, KSET)
        _write(base, BASE_JSON)
        self.o = os.path.join(self.tmp, "o")
        r = subprocess.run([sys.executable, "-I", PLACE, "--script", script, "--areas", areas, "--kset", self.kset,
                            "--baseline", base, "--out", self.o], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "place.py failed: " + r.stderr)
        r = subprocess.run([sys.executable, "-I", MANIFESTS, "--place", self.o, "--out", self.o],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "manifests.py failed: " + r.stderr)
        self.d1 = os.path.join(self.tmp, "d1.tsv")
        self.d2 = os.path.join(self.tmp, "d2.tsv")
        self.k2 = os.path.join(self.tmp, "k2.txt")
        self.k3 = os.path.join(self.tmp, "k3.txt")
        _write(self.d1, D1)
        _write(self.d2, D2)
        _write(self.k2, K2)
        _write(self.k3, K3)

    def _run(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True)

    def _check(self, kset, doors, expected):
        r = self._run("--place", self.o, "--kset", kset, "--doors", doors)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), expected)

    def _replace_once(self, path, old, new):
        text = _read(path)
        self.assertEqual(text.count(old), 1)
        _write(path, text.replace(old, new))

    def test_report(self):
        self._check(self.kset, self.d1, S1)

    def test_declared_doors(self):
        self._check(self.kset, self.d2, S2)

    def test_planted_manifest_and_kset(self):
        self._replace_once(os.path.join(self.o, "manifests", "A.txt"), "names: 15\n", "names: 16\n")
        self._check(self.k2, self.d2, S3)

    def test_writes_nothing(self):
        before = _snapshot(self.tmp)
        r = self._run("--place", self.o, "--kset", self.kset, "--doors", self.d1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(_snapshot(self.tmp), before)

    def test_usage(self):
        r = self._run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage:", r.stderr)

    def test_imports(self):
        tree = ast.parse(_read(TOOL))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertEqual(names, IMPORTS)

    def test_kguard_kset_hash(self):
        self._check(self.k3, self.d2, K_I)

    def test_kguard_kset_name_not_placed(self):
        source = os.path.join(self.o, "SOURCE")
        lines = _read(source).split("\n")
        hits = [i for i, line in enumerate(lines) if line.startswith("kset ")]
        self.assertEqual(len(hits), 1)
        with open(self.k2, "rb") as fh:
            lines[hits[0]] = "kset " + hashlib.sha256(fh.read()).hexdigest()
        _write(source, "\n".join(lines))
        self._check(self.k2, self.d2, K_II)

    def test_kguard_k_not_kset_or_import(self):
        self._replace_once(os.path.join(self.o, "place.tsv"), "re\tK\timport\t", "re\tK\tarea\t")
        self._check(self.kset, self.d2, K_III)

    def test_kguard_tie_from_k(self):
        with open(os.path.join(self.o, "ties.tsv"), "a") as fh:
            fh.write("K\tA\t1\t1\tre\tTIE\n")
        self._check(self.kset, self.d2, K_IV)


if __name__ == "__main__":
    unittest.main()
