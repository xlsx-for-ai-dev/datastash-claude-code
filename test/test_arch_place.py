#!/usr/bin/env python3
"""XLI-754 (REFACTOR P1-08 PLACE): tools/arch/place.py, the name-level placement of the plugin program's top-level
names into the v7 A components, run as a program on fixture F (ops/plans/xli-754-plan.md, Appendix A) in temp folders.
Blind tests: written from the plan's Contracts (place.py) and Appendix A before the tool exists; every expected value
is copied from Appendix A, never computed with the tool.
- forced run: two summary lines, nothing written; name-level run: four lines and place.tsv, components.tsv, ties.tsv,
  SOURCE with the exact Appendix A contents; a parts layout gives byte-identical outputs.
- a broken K closure fails (rc 1, nothing written); bad usage or a missing file is refused (rc 3); areas that do not
  match the component table, or leave a line in no area, cannot be checked (rc 4).
- place.py imports only argparse, ast, collections, csv, hashlib, os, sys, keyscan and reassemble.
On the base (no tool) every test fails in setUp by AssertionError "tools/arch/place.py not found".
No network; the tool runs as a subprocess and is never imported; fixture texts live in memory and are only ever
written (the source-readers rule: no datastash path is opened for reading).
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_arch_place.py"""
import ast
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "arch", "place.py")

# ---------------------------------------------------------------- fixture F (Appendix A)
LISTED = {
    1: 'import re',
    2: r'KEY_FUNC_RE = re.compile(r"\b(?:read_key)\b")',
    3: 'class ApiError(Exception): pass',
    4: 'SHARED = 1',
    5: 'TIE = 2',
    6: 'INNER = 3',
    7: 'def FOLLOWER(): return INNER',
    8: 'LONELY = 4',
    9: 'SRC = "def claude_folder(h): return h"',
    10: 'exec(SRC)',
    11: 'def log(m): return m',
    12: 'def gone(): return log(0)',
    15: 'def c4(): return log(1)',
    16: 'def m5(): return TWICE',
    18: 'def a7(): return TIE, ApiError',
    19: 'def a8(): return SHARED',
    21: 'def cursor(): return 0',
    22: 'def h11(): return TIE',
    25: 'def h14(): return SHARED + SHARED',
    26: 'def h15(): return cursor()',
    28: 'def r17(): return claude_folder(1)',
    30: 'def p19(): return FOLLOWER()',
    31: 'TWICE = 1',
    36: 'TWICE = 2',
    40: 'def a29(): return KEY_FUNC_RE',
}
DATASTASH_SHA = "14b95fc2d7450c347f5c22807ebaeb181657a9b31e14bd38ea6cbd183f3f1da7"
AREAS_SHA = "d3bcbacd1acbefcbc28a9ac83367f829a5daa5d80e8cdfadc914561c1ac47c10"
KSET = "K=log\n"
BASE_JSON = '{"D1": {"old_name": 0}}\n'
PART_P1 = "def a29(): return KEY_FUNC_RE\n"
MANIFEST = "p1\n"


def _line(i):
    if i in LISTED:
        return LISTED[i]
    k = 0 if i <= 10 else (1 if i <= 12 else i - 11)
    return "X%d_%d = %d" % (k, i, i)


def datastash_text(parts=False):
    lines = [_line(i) for i in range(1, 115)]
    if parts:
        lines[40 - 1] = '_part("p1")'
    return "\n".join(lines) + "\n"


def areas_rows():
    rows = ["k\tstart\tend", "0\t1\t10", "1\t11\t12"]
    rows += ["%d\t%d\t%d" % (k, k + 11, k + 11) for k in range(2, 104)]
    return rows


def areas_text(rows=None):
    return "\n".join(areas_rows() if rows is None else rows) + "\n"


# ---------------------------------------------------------------- expected (copied from Appendix A)
FORCED_STDOUT = [
    "place (forced): 113 names, 114 lines, lines sum 114",
    "place (forced): ties: 1 pairs, 1 refs not into K, 1 door names",
]
NAME_LEVEL_STDOUT = [
    "place: 113 names, 114 lines, lines sum 114",
    "place: ties: 5 pairs, 5 refs not into K, 5 door names",
    "place: K closure: 1 names, 0 outside K",
    "place: ok: 113 names placed; wrote place.tsv, components.tsv, ties.tsv, SOURCE",
]
PLACE_HEADER = ["name", "component", "why", "area", "line", "end", "kind", "sites", "refs_in", "users"]
PLACE_ROWS = [
    ["re", "K", "import", "0", "1", "1", "import", "1", "0", "C:1"],
    ["KEY_FUNC_RE", "C", "key", "0", "2", "2", "assign", "1", "1", "A:1"],
    ["ApiError", "W", "seed", "0", "3", "3", "class", "1", "1", "A:1"],
    ["SHARED", "H", "users", "0", "4", "4", "assign", "1", "1", "A:1"],
    ["TIE", "A", "users", "0", "5", "5", "assign", "1", "1", "H:1"],
    ["INNER", "P", "follow", "0", "6", "6", "assign", "1", "0", ""],
    ["FOLLOWER", "P", "users", "0", "7", "7", "def", "1", "0", ""],
    ["LONELY", "C", "unused", "0", "8", "8", "assign", "1", "0", ""],
    ["SRC", "R", "follow", "0", "9", "9", "assign", "1", "0", ""],
    ["claude_folder", "R", "users", "0", "10", "10", "exec", "1", "0", ""],
    ["log", "K", "kset", "1", "11", "11", "def", "1", "0", "C:2"],
    ["gone", "C", "unused", "1", "12", "12", "def", "1", "0", ""],
    ["cursor", "H", "users", "10", "21", "21", "def", "1", "0", ""],
    ["TWICE", "T", "area", "25", "36", "36", "assign", "2", "1", "M:1"],
    ["a29", "A", "area", "29", "40", "40", "def", "1", "0", ""],
    ["X2_13", "C", "area", "2", "13", "13", "assign", "1", "0", ""],
]
COMPONENTS = [
    "component\tareas\tnames\tlines\tdoor_names\trefs_in\trefs_out",
    "K\t0,1,10\t2\t2\t0\t0\t0",
    "C\t2,3,4\t6\t6\t1\t1\t0",
    "W\t6\t2\t2\t1\t1\t0",
    "H\t11,14,15,23,93,103\t8\t8\t1\t1\t1",
    "G\t31,32,42,43,52,53,63\t7\t7\t0\t0\t0",
    "L\t30,34,41\t3\t3\t0\t0\t0",
    "S\t18,24,68,69,74,75\t6\t6\t0\t0\t0",
    "I\t22,57,58,59,60,77,97\t7\t7\t0\t0\t0",
    "P\t19,51,54,55,56,95\t8\t8\t0\t0\t0",
    "U\t73\t1\t1\t0\t0\t0",
    "R\t17,96\t4\t4\t0\t0\t0",
    "A\t7,8,9,12,13,16,27,28,29,36,45,49,70,101\t15\t15\t1\t1\t3",
    "N\t20,21,46,47,50,76,78,79\t7\t8\t0\t0\t0",
    "T\t25,26,33,35,37,38,39,40,44,65,66,67,98,99,100,102\t16\t16\t1\t1\t0",
    "Q\t48,61,62,64\t4\t4\t0\t0\t0",
    "E\t80,81,82,83,84,85,86,87,88,89,90,91,92,94\t14\t14\t0\t0\t0",
    "M\t5\t1\t1\t0\t0\t1",
    "F\t71,72\t2\t2\t0\t0\t0",
]
TIES = [
    "from\tto\trefs\tnames\ta_names\tb_names",
    "H\tA\t1\t1\th11\tTIE",
    "A\tC\t1\t1\ta29\tKEY_FUNC_RE",
    "A\tW\t1\t1\ta7\tApiError",
    "A\tH\t1\t1\ta8\tSHARED",
    "M\tT\t1\t1\tm5\tTWICE",
]
OUT_FILES = ["SOURCE", "components.tsv", "place.tsv", "ties.tsv"]
IMPORTS = {"argparse", "ast", "collections", "csv", "hashlib", "os", "sys", "keyscan", "reassemble"}


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


class ArchPlace(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/arch/place.py not found")

    # ------------------------------------------------------------ helpers
    def _tmp(self):
        d = tempfile.mkdtemp(prefix="xli754-")
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def _fixture(self, parts=False, kset=KSET, areas=None):
        """Build fixture F in a new temp folder; return (folder, paths dict, texts dict)."""
        d = self._tmp()
        script = datastash_text(parts)
        area_text = areas_text() if areas is None else areas
        texts = {"script": script, "areas": area_text, "kset": kset, "baseline": BASE_JSON}
        paths = {"script": os.path.join(d, "datastash"), "areas": os.path.join(d, "areas.tsv"),
                 "kset": os.path.join(d, "kset.txt"), "baseline": os.path.join(d, "base.json"),
                 "out": os.path.join(d, "out")}
        for key in ("script", "areas", "kset", "baseline"):
            _write(paths[key], texts[key])
        if parts:
            _write(os.path.join(d, "parts", "p1.py"), PART_P1)
            _write(os.path.join(d, "parts", "MANIFEST"), MANIFEST)
        else:
            self.assertEqual(_sha(script), DATASTASH_SHA)
        if areas is None:
            self.assertEqual(_sha(area_text), AREAS_SHA)
        return d, paths, texts

    def _run(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL] + [str(a) for a in args], capture_output=True, text=True,
                              timeout=120)

    def _place(self, paths, forced=False):
        args = ["--script", paths["script"], "--areas", paths["areas"], "--kset", paths["kset"],
                "--baseline", paths["baseline"], "--out", paths["out"]]
        if forced:
            args.append("--forced")
        return self._run(*args)

    def _plain(self):
        d, paths, texts = self._fixture()
        p = self._place(paths)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return paths, texts, p

    def _out_lines(self, paths, name):
        with open(os.path.join(paths["out"], name), encoding="utf-8", newline="") as f:
            return f.read().splitlines()

    # ------------------------------------------------------------ T1-T12
    def test_forced(self):
        d, paths, texts = self._fixture()
        p = self._place(paths, forced=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.splitlines(), FORCED_STDOUT)
        self.assertFalse(os.path.exists(paths["out"]))

    def test_summary(self):
        paths, texts, p = self._plain()
        self.assertEqual(p.stdout.splitlines(), NAME_LEVEL_STDOUT)

    def test_rows(self):
        paths, texts, p = self._plain()
        rows = [line.split("\t") for line in self._out_lines(paths, "place.tsv")[1:]]
        by_name = {r[0]: r for r in rows}
        for want in PLACE_ROWS:
            self.assertIn(want[0], by_name)
            self.assertEqual(by_name[want[0]], want)

    def test_every_name_once(self):
        paths, texts, p = self._plain()
        lines = self._out_lines(paths, "place.tsv")
        self.assertEqual(lines[0].split("\t"), PLACE_HEADER)
        rows = [line.split("\t") for line in lines[1:]]
        self.assertEqual(len(rows), 113)
        self.assertEqual(len({r[0] for r in rows}), 113)
        keys = [(int(r[4]), r[0]) for r in rows]
        self.assertEqual(keys, sorted(keys))

    def test_components(self):
        paths, texts, p = self._plain()
        self.assertEqual(self._out_lines(paths, "components.tsv"), COMPONENTS)

    def test_ties(self):
        paths, texts, p = self._plain()
        self.assertEqual(self._out_lines(paths, "ties.tsv"), TIES)

    def test_source(self):
        paths, texts, p = self._plain()
        want = ["script " + _sha(texts["script"]), "areas " + _sha(texts["areas"]),
                "kset " + _sha(texts["kset"]), "baseline " + _sha(texts["baseline"])]
        self.assertEqual(self._out_lines(paths, "SOURCE"), want)

    def test_k_closure_fails(self):
        d, paths, texts = self._fixture(kset="K=log,FOLLOWER\n")
        p = self._place(paths)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual(p.stdout.splitlines()[-1], "place: K closure FAILED: FOLLOWER names INNER")
        self.assertFalse(os.path.exists(os.path.join(paths["out"], "place.tsv")))

    def test_parts_layout(self):
        plain, texts, p = self._plain()
        d, paths, texts2 = self._fixture(parts=True)
        q = self._place(paths)
        self.assertEqual(q.returncode, 0, q.stdout + q.stderr)
        self.assertEqual(sorted(os.listdir(paths["out"])), sorted(os.listdir(plain["out"])))
        self.assertEqual(sorted(os.listdir(plain["out"])), OUT_FILES)
        for name in OUT_FILES:
            with open(os.path.join(plain["out"], name), "rb") as f:
                a = f.read()
            with open(os.path.join(paths["out"], name), "rb") as f:
                b = f.read()
            self.assertEqual(b, a, name)

    def test_refused(self):
        p = self._run()
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertTrue(p.stdout.splitlines()[0].startswith("place: refused:"), p.stdout)
        d, paths, texts = self._fixture()
        missing = os.path.join(d, "no-such-script")
        paths["script"] = missing
        q = self._place(paths)
        self.assertEqual(q.returncode, 3, q.stdout + q.stderr)
        self.assertIn("place: refused: no such file: " + missing, q.stdout.splitlines())

    def test_cannot_check(self):
        rows = areas_rows()
        d, paths, texts = self._fixture(areas=areas_text(rows[:-1]))
        p = self._place(paths)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIn("place: cannot check: areas do not match the component table", p.stdout.splitlines())
        short = rows[:-1] + ["103\t114\t113"]
        d, paths, texts = self._fixture(areas=areas_text(short))
        q = self._place(paths)
        self.assertEqual(q.returncode, 4, q.stdout + q.stderr)
        self.assertIn("place: cannot check: line 114 is in no area", q.stdout.splitlines())

    def test_imports(self):
        with open(TOOL, encoding="utf-8") as f:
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
