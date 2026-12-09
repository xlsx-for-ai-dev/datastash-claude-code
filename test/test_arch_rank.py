#!/usr/bin/env python3
"""XLI-832 (REFACTOR P1-08b RANK, Part R of the XLI-832 plan): tools/arch/rank.py, the ranked list of ties from card 1
figures, the script lines each card touched and the open cards blocked.
Blind tests: written from the plan's Contracts (rank.py) and Appendix A2 before the tool exists; every expected value
is copied from Appendix A2, never computed with the tool. Fixture F is built with the builders of the locked XLI-754
test (test_arch_place.py); its out folder O comes from running the committed tools/arch/place.py. setUp also builds
the temp git repo (F plus two commits), the card-1-shaped data folder and areas-rank.tsv of Appendix A2.
- One run prints the 3 summary lines and writes rank.tsv (5 ties, sorted, ranked).
- Two runs give byte-equal files.
- A usage error is argparse's own (rc 2); rank.py imports only the stdlib plus our reassemble.py (XLI-865).
On the base (no tool) every test fails in setUp by AssertionError "tools/arch/rank.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_arch_rank.py"""
import ast
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "arch", "rank.py")
PLACE = os.path.join(HERE, "..", "tools", "arch", "place.py")

# Fixture F's builders live in test/arch_fixture.py (moved there by the XLI-755 untangle, XPM ruling R-832-2).
sys.path.insert(0, HERE)
from arch_fixture import datastash_text, areas_text, areas_rows, KSET, BASE_JSON  # noqa: E402,F401

# Appendix A2, Part R fixture and expected values (copied, never computed).
SCRIPT_PATH = "plugins/datastash/scripts/datastash"
WINDOW = ["2026-11-06T15:00:00Z", "2026-12-06T15:00:00Z"]
T0 = "2026-11-01T00:00:00Z"
X0, XA, XB, XD, XE, XF = ("0" * 40, "a" * 40, "b" * 40, "d" * 40, "e" * 40, "f" * 40)
EDITED_BY = {0: "XLI-50,XLI-51,XLI-53", 5: "XLI-52", 8: "XLI-51", 11: "XLI-50", 25: "XLI-52", 29: "XLI-53"}
STDOUT_12 = [
    "rank: card 1 figures: 2 cards, 3 rounds, 1 FAIL rounds (1 cards), 1 collision pairs",
    "rank: 2 code commits read, 2 cards touch the script; 5 ties, 2 with no card on both sides",
]
RANK_TSV = "\n".join("\t".join(r.split(" ")) for r in [
    "rank from to fail_rounds cards cards_with_fail collisions blocked main_red_hours refs",
    "1 H A 1 1 1 1 1 - 1",
    "2 A H 0 1 0 0 1 - 1",
    "3 M T 0 1 0 0 1 - 1",
    "4 A C 0 0 0 0 1 - 1",
    "5 A W 0 0 0 0 0 - 1",
]) + "\n"
IMPORTS = {"argparse", "ast", "calendar", "collections", "csv", "re", "subprocess", "time",
           "difflib", "os", "sys", "reassemble"}  # XLI-865 ruling 3 (b): the whole program via tools/split/reassemble.py


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def _read(path):
    with open(path) as f:
        return f.read()


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _tsv(path, rows):
    _write(path, "".join("\t".join(r) + "\n" for r in rows))


def _edit(lines, changes, delete=None):
    out = list(lines)
    for n, text in changes.items():
        out[n - 1] = text
    if delete is not None:
        del out[delete - 1]
    return out


class ArchRank(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/arch/rank.py not found")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # F and O (place.py's out folder).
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
        # The repo: c0 = F, c1, c2.
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self._git("init", "-q")
        c0_lines = datastash_text().split("\n")[:-1]
        self.assertEqual(c0_lines[35], "TWICE = 2")
        c1_lines = _edit(c0_lines, {5: "TIE = 20", 22: "def h11(): return TIE or 0"})
        c2_lines = _edit(c1_lines, {4: "SHARED = 10", 16: "def m5(): return TWICE or 0",
                                    19: "def a8(): return SHARED or 0"}, delete=36)
        self.assertEqual(len(c2_lines), 113)
        c0 = self._commit("\n".join(c0_lines) + "\n")
        c1 = self._commit("\n".join(c1_lines) + "\n")
        c2 = self._commit("\n".join(c2_lines) + "\n")
        # The card-1-shaped data folder.
        self.data = os.path.join(self.tmp, "data")
        os.mkdir(self.data)
        _tsv(os.path.join(self.data, "main_pushes.tsv"), [
            ["timestamp", "type", "before", "after"],
            ["2026-11-01T00:00:00Z", "push", X0, c0],
            ["2026-11-10T00:00:00Z", "push", c0, c1],
            ["2026-11-20T00:00:00Z", "push", c1, c2],
            ["2026-12-06T15:00:00Z", "push", c2, XE],
        ])
        _tsv(os.path.join(self.data, "commits.tsv"), [
            ["push_after", "sha", "parents", "author_time", "committer_time", "kind", "card_ids", "patch_id"],
            [c0, c0, "", T0, T0, "code", "XLI-9", "p0"],
            [c1, c1, c0, T0, T0, "code", "XLI-1", "p1"],
            [c2, c2, c1, T0, T0, "code", "XLI-2", "p2"],
            [XE, XE, c2, T0, T0, "code", "XLI-8", "p8"],
        ])
        _tsv(os.path.join(self.data, "verdicts.tsv"), [
            ["source_kind", "source_ref", "card", "verdict", "sha", "resolved", "commit_kind", "parents", "patch_id",
             "linear_time"],
            ["proof", "r1", "XLI-1", "FAIL", XA, "y", "code", XB, "q1", ""],
            ["proof", "r2", "XLI-1", "PASS", c1, "y", "code", c0, "q1", ""],
            ["proof", "r3", "XLI-2", "PASS", c2, "y", "code", c1, "q2", ""],
            ["proof", "r4", "XLI-2", "FAIL", XD, "n", "code", c1, "q3", ""],
            ["proof", "r5", "XLI-2", "FAIL", XF, "y", "release", c1, "q4", ""],
            ["linear", "r6", "XLI-2", "FAIL", XB, "y", "code", c1, "q5", "2026-12-07T00:00:00Z"],
            ["proof", "r7", "XLI-9", "FAIL", c0, "y", "code", "", "q6", ""],
            ["proof", "r8", "", "FAIL", XE, "y", "code", c1, "q7", ""],
        ])
        # areas-rank.tsv: areas_rows() with a 4th column edited_by.
        rows = areas_rows()
        self.assertEqual(rows[0], "k\tstart\tend")
        out = [rows[0] + "\tedited_by"]
        for row in rows[1:]:
            out.append(row + "\t" + EDITED_BY.get(int(row.split("\t")[0]), ""))
        self.areas = os.path.join(self.tmp, "areas-rank.tsv")
        _write(self.areas, "\n".join(out) + "\n")

    def _git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_COMMITTER_NAME="t",
                   GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_EMAIL="t@example.invalid")
        r = subprocess.run(["git", "-C", self.repo, "-c", "commit.gpgsign=false"] + list(args),
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, "git %s failed: %s" % (args[0], r.stderr))
        return r.stdout

    def _commit(self, text):
        path = os.path.join(self.repo, SCRIPT_PATH)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write(path, text)
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "F")
        return self._git("rev-parse", "HEAD").strip()

    def _run(self, *args):
        return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True)

    def _rank(self, name="rank.tsv"):
        out = os.path.join(self.tmp, name)
        r = self._run("--place", self.o, "--data", self.data, "--window", WINDOW[0], WINDOW[1], "--repo", self.repo,
                      "--areas", self.areas, "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r, out

    def test_summary(self):
        r, out = self._rank()
        self.assertEqual(r.stdout.splitlines(), STDOUT_12 + ["rank: ok: wrote " + out])

    def test_rows(self):
        _, out = self._rank()
        self.assertEqual(_read(out), RANK_TSV)

    def test_regenerates(self):
        _, one = self._rank("one.tsv")
        _, two = self._rank("two.tsv")
        self.assertEqual(_bytes(one), _bytes(two))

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
