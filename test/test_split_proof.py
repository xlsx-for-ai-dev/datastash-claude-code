#!/usr/bin/env python3
"""XLI-860 (Phase 2 splitter, part A): tools/split/proof.py (byte proof of one planned move) and tools/split/cycles.py
(rule 4 (d): the component graph is EQUAL before and after every move), run as programs (python3 -I) on the made-up
fixture of test/split2_fixture.py, in temp folders only. Moves are made with tools/split/move.py from hand-written
plans; no planner is needed (that is XLI-862).
- proof: a clean move passes; a one-byte change, a lost, a doubled and a reformatted statement, a gathered move,
  swapped load lines and a MANIFEST out of order each fail it; a wrong base fails P0; a bad run is refused; from a
  base that already has parts, a changed old part fails P1, P4 and P5.
- cycles: clean moves keep the (d) count equal while the file-level count (reported only) rises; an added name use,
  a removed name use ("(d): -"), a part holding two components or unplaced code ("?") and a changed rebinding order
  each fail; there is no --ruling.
Expected values are worked from the fixture's text (split2_fixture.py docstring) and ops/plans/xli-860-plan.md.
Red on the base (no tools): every test fails its first tool assert (python3 cannot open the tool file, rc 2), and
test_proof_is_separate fails its file-exists assert.
Run: python3 -m pytest -q -p no:cacheprovider test/test_split_proof.py"""
import ast
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import split2_fixture as fx  # noqa: E402
from split_fixture import tool, out  # noqa: E402

TOOLS = os.path.join(os.path.dirname(HERE), "tools", "split")


def rd(path):
    with open(path, "rb") as f:
        return f.read()


def wr(path, data):
    with open(path, "wb") as f:
        f.write(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xli860-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def fixture(self, **kw):
        self.p = fx.make(self.root, **kw)
        return self.p

    def move(self, runs, label, component="G"):
        """Copies main (and its parts) to <root>/<label>/main, writes the plan, then move.py area per run, last run
        first; returns (plan path, base main path)."""
        main = self.p["main"]
        base = os.path.join(self.root, label, "main")
        os.makedirs(os.path.dirname(base))
        shutil.copy2(main, base)
        if os.path.isdir(self.dir("parts")):
            shutil.copytree(self.dir("parts"), os.path.join(self.root, label, "parts"))
        plan = fx.plan(rd(base), component, runs, os.path.join(self.root, label + ".json"))
        for part, s, e, _st in reversed(runs):
            r = tool("move", "area", "--script", main, "--start", s, "--end", e, "--name", part, "--log",
                     os.path.join(self.root, f"{label}-{part}.log"))
            self.assertEqual(r.returncode, 0, out(r))
        return plan, base

    def dir(self, *names):
        return os.path.join(self.root, "prog", *names)

    def part(self, name):
        return self.dir("parts", name + ".py")

    def proof(self, plan, base, rc):
        r = tool("proof", "--base", base, "--head", self.p["main"], "--plan", plan)
        self.assertEqual(r.returncode, rc, out(r))
        return out(r)

    def cycles(self, base, rc, *extra):
        r = tool("cycles", "--script", self.p["main"], "--place", self.p["place"], "--tests", self.p["tests"],
                 *(["--base", base] if base else []), *extra)
        self.assertEqual(r.returncode, rc, out(r))
        return out(r)


class Proof(Base):
    def moved(self):
        self.fixture()
        return self.move(fx.G_RUNS, "g")

    def test_clean_move(self):
        plan, base = self.moved()
        self.assertIn("proof: ok: 3 runs, 5 statements byte-equal; main = base less 3 runs plus 3 load lines; "
                      "census 18 statements; order kept", self.proof(plan, base, 0))
        b = fx.lines()
        self.assertEqual(rd(self.part("x")), "".join(b[12:24]).encode())
        self.assertEqual(rd(self.dir("parts", "MANIFEST")), b"x\nx_2\nx_3\n")
        self.assertEqual(len(rd(self.p["main"]).splitlines()), 44)

    def test_planted_one_byte_change(self):
        plan, base = self.moved()
        wr(self.part("x_2"), rd(self.part("x_2")).replace(b"os.sep", b"os.seq"))
        r = self.proof(plan, base, 1)
        for want in ("proof: P2: part x_2 is not base lines 31-33", "proof: P4: lost statement main:32",
                     "proof: P4: extra statement parts/x_2.py:2", "proof: P5: the program differs from the base "
                     "program at line 33"):
            self.assertIn(want, r)

    def test_lost_statement(self):
        plan, base = self.moved()
        wr(self.part("x"), rd(self.part("x")).replace(b"def x_two():\n    return 2 if x_four else 0\n", b""))
        r = self.proof(plan, base, 1)
        self.assertIn("proof: P4: lost statement main:18", r)
        self.assertNotIn("extra statement", r)

    def test_doubled_statement(self):
        plan, base = self.moved()
        wr(self.p["main"], rd(self.p["main"]) + b"def x_two():\n    return 2 if x_four else 0\n")
        r = self.proof(plan, base, 1)
        self.assertIn("proof: P3: main differs from base less the runs at line 45", r)
        self.assertIn("proof: P4: extra statement main:45", r)

    def test_reformatted_statement(self):
        plan, base = self.moved()
        wr(self.part("x"), rd(self.part("x")).replace(b"X_LIMIT = (\n    5\n)\n", b"X_LIMIT = 5\n"))
        r = self.proof(plan, base, 1)
        self.assertIn("proof: P2: part x is not base lines 13-24", r)
        self.assertIn("proof: P4: lost statement main:22", r)
        self.assertIn("proof: P4: extra statement parts/x.py:10", r)

    def test_gathered_move_is_caught(self):
        """x_three appended to part x and its run cut from main (one load point) fails P1, P2, P3 and P5."""
        plan, base = self.moved()
        two = rd(self.part("x_2"))
        os.remove(self.part("x_2"))
        wr(self.part("x"), rd(self.part("x")) + two)
        wr(self.dir("parts", "MANIFEST"), b"x\nx_3\n")
        wr(self.p["main"], rd(self.p["main"]).replace(b'_part("x_2")\n', b""))
        r = self.proof(plan, base, 1)
        for want in ("proof: P1: head parts", "proof: P2: part x is not base lines 13-24",
                     "proof: P2: part x_2 is not base lines 31-33", "proof: P3: main differs",
                     "proof: P5: the program differs from the base program at line 25"):
            self.assertIn(want, r)
        self.assertNotIn("P4:", r)

    def test_swapped_load_lines(self):
        """Right bytes, wrong order: the _part lines of x and x_2 swapped (MANIFEST in the new line order)."""
        plan, base = self.moved()
        m = rd(self.p["main"])
        wr(self.p["main"], m.replace(b'_part("x")\n', b"@@\n").replace(b'_part("x_2")\n', b'_part("x")\n')
           .replace(b"@@\n", b'_part("x_2")\n'))
        wr(self.dir("parts", "MANIFEST"), b"x_2\nx\nx_3\n")
        r = self.proof(plan, base, 1)
        self.assertIn("proof: P3: main differs from base less the runs at line 13", r)
        self.assertIn("proof: P5: the program differs from the base program at line 13", r)
        self.assertIn("proof: FAIL: 2 findings", r)

    def test_manifest_out_of_order(self):
        plan, base = self.moved()
        wr(self.dir("parts", "MANIFEST"), b"x_3\nx\nx_2\n")
        r = self.proof(plan, base, 1)
        self.assertIn("proof: P5: MANIFEST order ['x_3', 'x', 'x_2'] is not the _part line order ['x', 'x_2', 'x_3']",
                      r)
        self.assertIn("proof: FAIL: 1 findings", r)

    def test_wrong_base(self):
        plan, _base = self.moved()
        self.assertIn("proof: P0: base is not the plan's base", self.proof(plan, self.p["main"], 1))

    def test_bad_run_refused(self):
        self.fixture()
        plan = fx.plan(rd(self.p["main"]), "G", [("x", 13, 24, []), ("x_2", 20, 33, [])],
                       os.path.join(self.root, "bad.json"))
        self.assertIn("proof: refused: run x lines 13-24 is out of range, overlaps or exists",
                      self.proof(plan, self.p["main"], 3))

    def test_old_part_changed_from_a_base_with_parts(self):
        """Review 1 LOW 1 (a): the 2nd move (L) starts from a base that already has G's parts; it proves clean, then
        an old part (x_2: os.sep -> os.seq) changed in head fails P1, P4 and P5 (appendix B2's messages)."""
        self.moved()
        plan, base = self.move(fx.L_RUNS_AFTER_G, "l", "L")
        self.assertIn("proof: ok: 1 runs, 1 statements byte-equal; main = base less 1 runs plus 1 load lines; "
                      "census 18 statements; order kept", self.proof(plan, base, 0))
        wr(self.part("x_2"), rd(self.part("x_2")).replace(b"os.sep", b"os.seq"))
        r = self.proof(plan, base, 1)
        for want in ("proof: P1: base part parts/x_2.py changed", "proof: P4: lost statement parts/x_2.py:2",
                     "proof: P4: extra statement parts/x_2.py:2",
                     "proof: P5: the program differs from the base program at line 33", "proof: FAIL: 4 findings"):
            self.assertIn(want, r)

    def test_proof_is_separate(self):
        self.assertTrue(os.path.isfile(os.path.join(TOOLS, "proof.py")), "tools/split/proof.py is missing")
        tree = ast.parse(rd(os.path.join(TOOLS, "proof.py")))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(mods & {"move", "planner", "cycles", "bindcheck"}, mods)


class Cycles(Base):
    def test_counts(self):
        self.fixture()
        self.move(fx.G_RUNS, "g")
        r = self.cycles(None, 0)
        self.assertIn("cycles: head: (d) 8 edges, 0 groups (0 components); file level 3 parts, 2 cyclic in 1 groups",
                      r)
        self.assertIn("cycles: ok: homes one component", r)

    def test_clean_moves_keep_the_count(self):
        """G then L on the cycle fixture: the file-level count rises (reported only); (d) stays 9 edges, group G, L."""
        self.fixture(cycle=True)
        _plan, base = self.move(fx.G_RUNS, "g")
        r = self.cycles(base, 0)
        self.assertIn("cycles: base: (d) 9 edges, 1 groups (2 components); file level 0 parts, 0 cyclic in 0 groups",
                      r)
        self.assertIn("cycles: head: (d) 9 edges, 1 groups (2 components); file level 3 parts, 0 cyclic in 0 groups",
                      r)
        _plan, base = self.move(fx.L_RUNS_AFTER_G, "l", "L")
        r = self.cycles(base, 0)
        self.assertIn("cycles: head: (d) 9 edges, 1 groups (2 components); file level 4 parts, 2 cyclic in 1 groups",
                      r)
        self.assertIn("cycles: head: group G, L", r)
        self.assertIn("cycles: ok: (d) equal, homes one component, bindings equal", r)

    def test_added_name_use_fails(self):
        """A non-byte-equal move: part x_3's x_four also names y_one (G -> L, a new tie)."""
        self.fixture()
        _plan, base = self.move(fx.G_RUNS, "g")
        wr(self.part("x_3"), rd(self.part("x_3")).replace(b"return X_LIMIT", b"return X_LIMIT, y_one"))
        r = self.cycles(base, 1)
        for want in ("cycles: (d): + G -> L", "cycles: NAME: x_four binds differently", "cycles: head: group G, L",
                     "cycles: FAIL: 2 findings"):
            self.assertIn(want, r)

    def test_wrong_component_part_fails(self):
        """A byte-equal cut of lines 22-33 (X_LIMIT, y_one, x_three) into one part: G and L in one file."""
        self.fixture()
        _plan, base = self.move([("g", 22, 33, [])], "g")
        r = self.cycles(base, 1)
        self.assertIn("cycles: HOME: part g holds G, L", r)
        self.assertNotIn("(d):", r)
        self.assertIn("cycles: FAIL: 1 findings", r)

    def test_unplaced_name_in_a_part_fails(self):
        """Review 1 LOW 1 (b): a byte-equal cut of line 54 (unplaced_one, in no place.tsv row) into part u."""
        self.fixture()
        _plan, base = self.move([("u", 54, 54, [[54, 54, ["unplaced_one"]]])], "u")
        r = self.cycles(base, 1)
        self.assertIn("cycles: HOME: part u holds ?", r)
        self.assertNotIn("(d):", r)
        self.assertIn("cycles: FAIL: 1 findings", r)

    def test_removed_edge_fails(self):
        """Review 1 LOW 1 (c): a non-byte-equal move: part x_2's x_three no longer uses os (G -> K was its only
        source), so the edge G -> K is gone."""
        self.fixture()
        _plan, base = self.move(fx.G_RUNS, "g")
        wr(self.part("x_2"), rd(self.part("x_2")).replace(b"return os.sep", b"return '/'"))
        r = self.cycles(base, 1)
        for want in ("cycles: (d): - G -> K", "cycles: NAME: x_three binds differently", "cycles: FAIL: 2 findings"):
            self.assertIn(want, r)
        self.assertNotIn("(d): +", r)

    def test_rebinding_order_fails(self):
        """Each x_twice def in its own part, then the two load lines swapped: x_twice ends bound to `return 1`."""
        self.fixture()
        _plan, base = self.move([("a", 40, 41, []), ("b", 44, 45, [])], "ab")
        m = rd(self.p["main"])
        wr(self.p["main"], m.replace(b'_part("a")\n', b"@@\n").replace(b'_part("b")\n', b'_part("a")\n')
           .replace(b"@@\n", b'_part("b")\n'))
        wr(self.dir("parts", "MANIFEST"), b"b\na\n")
        r = self.cycles(base, 1)
        self.assertIn("cycles: NAME: x_twice binds differently", r)
        self.assertNotIn("(d):", r)

    def test_no_ruling_option(self):
        self.fixture()
        r = self.cycles(self.p["main"], 3, "--ruling", "XLI-0000")
        self.assertIn("cycles: refused: unrecognized arguments: --ruling XLI-0000", r)

    def test_cannot_check(self):
        self.fixture()
        os.remove(self.p["place"])
        self.assertIn("cycles: cannot check:", self.cycles(None, 4))


if __name__ == "__main__":
    unittest.main()
