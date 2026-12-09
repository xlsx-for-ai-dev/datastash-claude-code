"""XLI-842 (XLI-756 Part 2): tools/split/mutate.py plants one break per area
and fails when a newly failing test file is outside that area's set.

Every expected value is copied from the plan's Appendix A (fixture FX, RUNS,
M1-M8).
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "split", "mutate.py")

SCRIPT_LINES = [
    "#!/usr/bin/env python3",
    "import sys",
    "",
    "",
    "def alpha():",
    '    """Alpha."""',
    "    return 1",
    "",
    "",
    "def beta():",
    "    return 2",
    "",
    "",
    "def gamma():",
    "    return 3",
    "",
    "",
    'if __name__ == "__main__":',
    "    print(globals()[sys.argv[1]]())",
]
SCRIPT = "\n".join(SCRIPT_LINES) + "\n"

SETS = "area\ttest_file\n*\ttest/test_c.py\n1\ttest/test_a.py\n2\ttest/test_c.py\n"


def _calls_test(cls_name, test_name, func, expected):
    return (
        "import os\n"
        "import subprocess\n"
        "import sys\n"
        "import unittest\n"
        "\n"
        "HERE = os.path.dirname(os.path.abspath(__file__))\n"
        "MAIN = os.path.join(os.path.dirname(HERE), \"plugins\", \"datastash\", \"scripts\", \"datastash\")\n"
        "\n"
        "\n"
        "class %s(unittest.TestCase):\n"
        "    def %s(self):\n"
        "        r = subprocess.run([sys.executable, MAIN, %r], capture_output=True, text=True, timeout=60)\n"
        "        self.assertEqual(r.stdout.strip(), %r)\n"
        "\n"
        "\n"
        "if __name__ == \"__main__\":\n"
        "    unittest.main()\n"
    ) % (cls_name, test_name, func, expected)


TEST_C = (
    "import unittest\n"
    "\n"
    "\n"
    "class C(unittest.TestCase):\n"
    "    def test_c(self):\n"
    "        self.assertTrue(True)\n"
    "\n"
    "\n"
    "if __name__ == \"__main__\":\n"
    "    unittest.main()\n"
)

FX_FILES = {
    ".gitignore": "__pycache__/\n*.pyc\n",
    "plugins/datastash/scripts/datastash": SCRIPT,
    "test/install-set.txt": "test_a.py\n",
    "test/test_a.py": _calls_test("A", "test_alpha", "alpha", "1"),
    "test/test_b.py": _calls_test("B", "test_beta", "beta", "2"),
    "test/test_c.py": TEST_C,
}

RUNS = [
    ("base", []),
    ("a1", ["--area", "1", "--name", "alpha"]),
    ("b2", ["--area", "2", "--name", "beta"]),
    ("g1", ["--area", "1", "--name", "gamma"]),
]

M3_FIRST = ("mutate: area 1 alpha: 1 new failing tests in 1 files, all in the "
            "selector's set (2 files)")
M3_LAST = "mutate: ok: 1 areas, every failing test in the selector's set"
G1_LINE = "mutate: area 1 gamma: fails nothing (replaced)"


def _git(fx, *args):
    return subprocess.run(
        ["git", "-C", fx, "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args),
        capture_output=True, text=True, timeout=120, check=True)


def _tool(*args, timeout=60):
    return subprocess.run([sys.executable, "-I", TOOL] + list(args),
                          capture_output=True, text=True, timeout=timeout)


class Mutate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.FX = tempfile.mkdtemp(prefix="mutate-fx-")
        cls.TMP = tempfile.mkdtemp(prefix="mutate-tmp-")
        for rel, text in FX_FILES.items():
            path = os.path.join(cls.FX, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        shutil.copy(os.path.join(ROOT, "test", "run-sets.sh"),
                    os.path.join(cls.FX, "test", "run-sets.sh"))
        _git(cls.FX, "init", "-q")
        _git(cls.FX, "add", "-A")
        _git(cls.FX, "commit", "-q", "-m", "fixture")
        _git(cls.FX, "checkout", "-q", "--detach")
        cls.results = {}
        cls.out = {}
        if os.path.isfile(TOOL):
            for key, extra in RUNS:
                out = os.path.join(cls.TMP, key + ".tsv")
                cls.out[key] = out
                cls.results[key] = _tool("run", "--repo", cls.FX, "--out", out, *extra,
                                         timeout=600)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.FX, ignore_errors=True)
        shutil.rmtree(cls.TMP, ignore_errors=True)

    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/split/mutate.py not found")

    def _lines(self, key):
        with open(self.out[key], encoding="utf-8") as f:
            return f.read().splitlines()

    def _compare(self, areas, keys, sets=SETS):
        d = tempfile.mkdtemp(prefix="mutate-sets-")
        self.addCleanup(shutil.rmtree, d, True)
        sets_path = os.path.join(d, "sets.tsv")
        with open(sets_path, "w", encoding="utf-8", newline="") as f:
            f.write(sets)
        r = _tool("compare", "--sets", sets_path, "--base", self.out["base"],
                  "--areas", areas, *[self.out[k] for k in keys])
        return r.returncode, r.stdout.splitlines()

    # M1
    def test_run_records_failing_tests(self):
        base = self.results["base"]
        self.assertEqual((base.returncode, base.stdout.splitlines()),
                         (0, ["mutate: run: area - -: 0 failing"]), base.stderr)
        self.assertEqual(self._lines("base"), ["# area - name -"])
        a1 = self.results["a1"]
        self.assertEqual((a1.returncode, a1.stdout.splitlines()),
                         (0, ["mutate: run: area 1 alpha: 1 failing"]), a1.stderr)
        self.assertEqual(self._lines("a1"),
                         ["# area 1 name alpha", "fail\ttest/test_a.py::A::test_alpha"])
        self.assertEqual(self._lines("b2"),
                         ["# area 2 name beta", "fail\ttest/test_b.py::B::test_beta"])
        self.assertEqual(self._lines("g1"), ["# area 1 name gamma"])

    # M2
    def test_script_is_put_back(self):
        with open(os.path.join(self.FX, "plugins", "datastash", "scripts", "datastash"), "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(got, hashlib.sha256(SCRIPT.encode("utf-8")).hexdigest())
        st = subprocess.run(["git", "-C", self.FX, "status", "--porcelain"],
                            capture_output=True, text=True, timeout=120)
        self.assertEqual(st.stdout, "")

    # M3
    def test_compare_ok(self):
        self.assertEqual(self._compare("1", ["a1"]), (0, [M3_FIRST, M3_LAST]))

    # M4
    def test_compare_escape(self):
        self.assertEqual(self._compare("1,2", ["a1", "b2"]), (1, [
            M3_FIRST,
            "mutate: area 2 beta: 1 files outside the selector's set: test/test_b.py",
            "mutate: FAILED: area 2 has 1 files outside",
        ]))

    # M5
    def test_every_area_rows(self):
        self.assertEqual(self._compare("2", ["b2"], SETS + "*\ttest/test_b.py\n"), (0, [
            "mutate: area 2 beta: 1 new failing tests in 1 files, all in the selector's set (2 files)",
            M3_LAST,
        ]))

    # M6
    def test_break_that_fails_nothing_is_replaced(self):
        self.assertEqual(self._compare("1", ["g1", "a1"]), (0, [G1_LINE, M3_FIRST, M3_LAST]))
        self.assertEqual(self._compare("1", ["g1"]), (1, [
            G1_LINE,
            "mutate: FAILED: area 1 has no counting break",
        ]))

    # M7
    def test_counting_break_cannot_be_replaced(self):
        self.assertEqual(self._compare("1", ["a1", "g1"]), (1, [
            M3_FIRST,
            G1_LINE,
            "mutate: FAILED: area 1: a break that failed tests was replaced; "
            "area 1 has no counting break",
        ]))

    # M8
    def test_refusals(self):
        x = os.path.join(self.TMP, "x.tsv")
        r = _tool("run", "--repo", self.FX, "--out", x, "--area", "1", "--name", "delta",
                  timeout=600)
        self.assertEqual((r.returncode, r.stdout.splitlines()),
                         (3, ["mutate: refused: 0 top-level defs named delta"]), r.stderr)
        refusal = "mutate: refused: %s is not a clean detached git worktree" % self.FX
        stray = os.path.join(self.FX, "stray.txt")
        with open(stray, "w", encoding="utf-8") as f:
            f.write("stray\n")
        try:
            r = _tool("run", "--repo", self.FX, "--out", x, timeout=600)
        finally:
            os.replace(stray, os.path.join(self.TMP, "stray.txt"))
        self.assertEqual((r.returncode, r.stdout.splitlines()), (3, [refusal]), r.stderr)
        _git(self.FX, "checkout", "-q", "-B", "work")
        try:
            r = _tool("run", "--repo", self.FX, "--out", x, timeout=600)
        finally:
            _git(self.FX, "checkout", "-q", "--detach")
        self.assertEqual((r.returncode, r.stdout.splitlines()), (3, [refusal]), r.stderr)
        self.assertFalse(os.path.exists(x))


if __name__ == "__main__":
    unittest.main()
