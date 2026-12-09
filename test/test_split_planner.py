#!/usr/bin/env python3
"""XLI-862 (Phase 2 splitter, part B): tools/split/planner.py plan|apply, run as a program (python3 -I) on the made-up
fixture of test/split2_fixture.py (unchanged; this file adds the ratchet baseline and the key variant itself), in temp
folders only.
- plan: the runs of one component's contiguous statements (hugging comments travel; a "# ---" marker directly above a
  run stays in main, and a marker between a run's statements travels into the part), the kept reasons (key, twice,
  exec, short run), the default --min-lines 20, refusals (K, C, an unknown letter, a plan inside the script's folder,
  a part name already in MANIFEST), and a plan on a base that already has parts.
- apply: move.py per run, then proof.py, reassemble.py --check and cycles.py --base; a stale plan and a plan that is
  not what plan makes of the script now (a padded statement list, a wrong component, a key statement) are refused
  with nothing moved; there is no --ruling; apply passes only when cycles says "(d) equal" and every tool's rc is 0.
Expected values are worked from the fixture's text (split2_fixture.py docstring) and ops/plans/xli-862-plan.md.
Red on the base (no planner): every test fails its first assert (python3 cannot open the tool file, rc 2, or the
planner file is missing).
Run: python3 -m pytest -q -p no:cacheprovider test/test_split_planner.py"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import split2_fixture as fx  # noqa: E402
from split_fixture import tool, out  # noqa: E402

TOOLS = os.path.join(os.path.dirname(HERE), "tools", "split")
KEY_LINE = '    return "Bearer", X_LIMIT\n'  # x_four (line 51) with a keyscan K1 hit


def rd(path):
    with open(path, "rb") as f:
        return f.read()


def wr(path, data):
    with open(path, "wb") as f:
        f.write(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="xli862-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def fixture(self, key=False, **kw):
        self.p = fx.make(self.root, **kw)
        self.p["baseline"] = os.path.join(self.root, "baseline.json")
        wr(self.p["baseline"], b'{"_note": "made up", "main": {"old_key_name": 1}}\n')
        if key:
            lines = fx.lines(**kw)
            lines[50] = KEY_LINE
            wr(self.p["main"], "".join(lines).encode())
        self.base_bytes = rd(self.p["main"])
        return self.p

    def plan(self, comp="G", name="x", min_lines=1, out_name="plan.json", rc=0):
        plan = os.path.join(self.root, out_name)
        r = tool("planner", "plan", "--script", self.p["main"], "--place", self.p["place"], "--baseline",
                 self.p["baseline"], "--component", comp, "--name", name, "--out", plan, "--tests", self.p["tests"],
                 *(["--min-lines", min_lines] if min_lines is not None else []))
        self.assertEqual(r.returncode, rc, out(r))
        return plan, r

    def apply(self, plan, logs="logs", rc=0, *extra):
        r = tool("planner", "apply", "--script", self.p["main"], "--plan", plan, "--logs",
                 os.path.join(self.root, logs), "--tests", self.p["tests"], *extra)
        self.assertEqual(r.returncode, rc, out(r))
        return r

    def part(self, name):
        return os.path.join(self.root, "prog", "parts", name + ".py")

    def untouched(self):
        self.assertEqual(rd(self.p["main"]), self.base_bytes)
        self.assertFalse(os.path.exists(os.path.join(self.root, "prog", "parts")))


class Plan(Base):
    def test_runs_and_kept(self):
        self.fixture()
        plan, r = self.plan()
        p = json.load(open(plan))
        self.assertEqual([(x["part"], x["start"], x["end"], len(x["statements"])) for x in p["runs"]],
                         [("x", 13, 24, 3), ("x_2", 31, 33, 1), ("x_3", 50, 51, 1)])
        self.assertEqual({k: len(v) for k, v in p["kept"].items()}, {"key": 1, "twice": 2, "exec": 1})
        self.assertEqual(p["runs"][0]["statements"], [[14, 15, ["x_one"]], [18, 19, ["x_two"]], [22, 24, ["X_LIMIT"]]])
        self.assertEqual(p["runs"][0]["tests"], ["test_fx.py"])
        self.assertEqual((p["lines_before"], p["lines_after"]), (58, 58 - 11 - 2 - 1))
        self.assertEqual((p.get("component"), p.get("name"), p.get("min_lines")), ("G", "x", 1))
        self.assertEqual((p.get("place"), p.get("baseline")), (self.p["place"], self.p["baseline"]))
        self.assertIn("planner: G: 3 runs, 5 statements, 17 lines leave main (58 -> 44 lines)", out(r))
        self.assertIn("planner: kept in main: exec 1, twice 2, key 1", out(r))
        self.assertIn("planner: placement: 1 top-level names not in", out(r))
        self.untouched()  # plan writes nothing in the program

    def test_plan_matches_the_hand_plan_proof_reads(self):
        """The runs proof.py reads are the ones split2_fixture.G_RUNS states for the same text (Plan v2 D1 format)."""
        self.fixture()
        plan, _ = self.plan()
        mine = json.load(open(plan))
        hand = json.load(open(fx.plan(self.base_bytes, "G", fx.G_RUNS, os.path.join(self.root, "hand.json"))))
        keys = ("part", "start", "end", "lines", "sha256", "statements")
        self.assertEqual([{k: r[k] for k in keys} for r in mine["runs"]],
                         [{k: r[k] for k in keys} for r in hand["runs"]])
        self.assertEqual(mine["script_sha256"], hand["script_sha256"])

    def test_default_min_lines(self):
        self.fixture()
        plan, r = self.plan(min_lines=None)
        p = json.load(open(plan))
        self.assertEqual((p["runs"], p.get("min_lines")), ([], 20))
        self.assertEqual(len(p["kept"]["short run"]), 5)
        self.assertIn("planner: G: 0 runs, 0 statements, 0 lines leave main (58 -> 58 lines)", out(r))

    def test_refused_key_statement(self):
        self.fixture(key=True)
        plan, _ = self.plan()
        p = json.load(open(plan))
        self.assertEqual([x["part"] for x in p["runs"]], ["x", "x_2"])
        self.assertIn([50, 51, ["x_four"]], p["kept"]["key"])

    def test_refusals(self):
        self.fixture()
        for comp in ("K", "C", "Z"):
            _, r = self.plan(comp=comp, rc=3)
            self.assertIn("planner: refused: component", out(r))
        r = tool("planner", "plan", "--script", self.p["main"], "--place", self.p["place"], "--baseline",
                 self.p["baseline"], "--component", "G", "--name", "x", "--out",
                 os.path.join(self.root, "prog", "plan.json"))
        self.assertEqual(r.returncode, 3, out(r))
        self.assertFalse(os.path.exists(os.path.join(self.root, "prog", "plan.json")))

    def test_plan_on_a_base_with_parts(self):
        """After G moves, L's run y_one is at lines 16-17 (split2_fixture.L_RUNS_AFTER_G); a taken name is refused."""
        self.fixture()
        plan, _ = self.plan()
        self.apply(plan)
        plan_l, r = self.plan(comp="L", name="y", out_name="plan-l.json")
        p = json.load(open(plan_l))
        self.assertEqual([(x["part"], x["start"], x["end"], x["statements"]) for x in p["runs"]], fx.L_RUNS_AFTER_G)
        self.assertIn("planner: L: 1 runs, 1 statements, 2 lines leave main (44 -> 43 lines)", out(r))
        _, r = self.plan(comp="L", name="x_2", out_name="plan-taken.json", rc=3)
        self.assertIn("planner: refused: part name 'x_2' is taken", out(r))


class Apply(Base):
    def test_clean_move(self):
        self.fixture()
        plan, _ = self.plan()
        self.apply(plan)
        b = fx.lines()
        self.assertEqual(rd(self.part("x")), "".join(b[12:24]).encode())
        self.assertEqual(rd(self.part("x_2")), "".join(b[30:33]).encode())
        self.assertEqual(rd(self.part("x_3")), "".join(b[49:51]).encode())
        main = rd(self.p["main"]).decode().splitlines()
        self.assertEqual(main[11:13], ["# ---- area x ------------------------------------------", '_part("x")'])
        self.assertEqual(rd(os.path.join(self.root, "prog", "parts", "MANIFEST")), b"x\nx_2\nx_3\n")
        self.assertEqual(len(main), 44)
        self.assertEqual(rd(os.path.join(self.root, "logs", "base", "main")), self.base_bytes)
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "logs"))),
                         ["base", "x.json", "x_2.json", "x_3.json"])

    def test_apply_output(self):
        self.fixture()
        plan, _ = self.plan()
        r = out(self.apply(plan))
        for want in ("proof: ok: 3 runs, 5 statements byte-equal; main = base less 3 runs plus 3 load lines",
                     "reassemble: identical", "cycles: ok: (d) equal, homes one component, bindings equal",
                     "planner: lines left in main: 44 (was 58, -14)"):
            self.assertIn(want, r)
        self.assertNotIn("FAIL", r)

    def test_second_move_from_a_base_with_parts(self):
        self.fixture()
        plan, _ = self.plan()
        self.apply(plan)
        plan_l, _ = self.plan(comp="L", name="y", out_name="plan-l.json")
        r = out(self.apply(plan_l, "logs-l"))
        self.assertIn("proof: ok: 1 runs, 1 statements byte-equal", r)
        self.assertIn("cycles: ok: (d) equal", r)
        self.assertIn("planner: lines left in main: 43 (was 44, -1)", r)
        self.assertEqual(rd(os.path.join(self.root, "prog", "parts", "MANIFEST")), b"x\ny\nx_2\nx_3\n")

    def test_stale_plan(self):
        self.fixture()
        plan, _ = self.plan()
        self.base_bytes += b"# later\n"
        wr(self.p["main"], self.base_bytes)
        r = self.apply(plan, rc=3)
        self.assertIn("stale plan", out(r))
        self.untouched()

    def test_hand_edited_plan_refused(self):
        """A padded statement list, a wrong component and a run holding a key statement are each refused, rc 3,
        before anything moves (XLI-860 plan review 1 LOW 2, proof.py:96)."""
        self.fixture(key=True)
        plan, _ = self.plan()
        good = json.load(open(plan))
        padded = json.loads(json.dumps(good))
        padded["runs"][0]["statements"].append([22, 24, ["X_LIMIT"]])
        wrong = dict(good, component="L")
        key = json.loads(json.dumps(good))
        cut = (fx.lines()[49] + KEY_LINE).encode()
        key["runs"].append({"part": "x_3", "start": 50, "end": 51, "lines": 2,
                            "sha256": hashlib.sha256(cut).hexdigest(), "statements": [[50, 51, ["x_four"]]], "tests": []})
        for label, p in (("padded", padded), ("wrong", wrong), ("key", key)):
            path = os.path.join(self.root, f"plan-{label}.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(p, f)
            r = self.apply(path, f"logs-{label}", 3)
            self.assertIn("planner: refused: the plan's runs are not what plan makes of", out(r), label)
            self.untouched()
        self.apply(plan, "logs-good")  # the unedited plan still applies

    def test_no_ruling_option(self):
        self.fixture()
        plan, _ = self.plan()
        r = self.apply(plan, "logs", 3, "--ruling", "XLI-0000")
        self.assertIn("planner: refused: unrecognized arguments: --ruling XLI-0000", out(r))
        self.untouched()

    def test_stop_after_the_first_run(self):
        """Runs move last first: a stray parts/x_2.py not in MANIFEST lets x_3 move, then move.py refuses x_2 (rc 3).
        apply stops with rc 5 and runs no gate tool (XPM rulings 12-09 (review 1) LOW 1)."""
        self.fixture()
        plan, _ = self.plan()
        os.makedirs(os.path.join(self.root, "prog", "parts"))
        wr(self.part("x_2"), b"# stray, not in MANIFEST\n")
        r = out(self.apply(plan, "logs", 5))
        self.assertIn("planner: stopped at run x_2 (rc 3); runs moved: 1; restore the worktree with git", r)
        self.assertNotIn("proof:", r)

    def test_bad_logs_folder_refused(self):
        """A --logs folder that exists and is not empty, or sits inside the script's folder: rc 3, nothing moved
        (review 1 LOW 5)."""
        self.fixture()
        plan, _ = self.plan()
        os.makedirs(os.path.join(self.root, "full"))
        wr(os.path.join(self.root, "full", "old.txt"), b"old\n")
        for logs in ("full", os.path.join("prog", "logs")):
            r = self.apply(plan, logs, 3)
            self.assertIn("planner: refused:", out(r), logs)
            self.untouched()

    def stubbed(self, name, old, new):
        """A copy of tools/split with one tool's text changed (old must be in it); returns the copied planner path."""
        self.assertTrue(os.path.isfile(os.path.join(TOOLS, "planner.py")), "tools/split/planner.py is missing")
        dst = os.path.join(self.root, "tools")
        os.makedirs(dst)
        for f in glob.glob(os.path.join(TOOLS, "*.py")):
            shutil.copy2(f, dst)
        text = rd(os.path.join(dst, name + ".py"))
        self.assertIn(old, text)
        wr(os.path.join(dst, name + ".py"), text.replace(old, new))
        return os.path.join(dst, "planner.py")

    def run_stubbed(self, planner):
        plan, _ = self.plan()
        return subprocess.run([sys.executable, "-I", planner, "apply", "--script", self.p["main"], "--plan", plan,
                               "--logs", os.path.join(self.root, "logs"), "--tests", self.p["tests"]],
                              capture_output=True)

    def test_apply_needs_d_equal(self):
        """cycles rc 0 without its "(d) equal" line (as if --base were dropped) fails apply."""
        self.fixture()
        planner = self.stubbed("cycles",
                               b'print("cycles: ok: (d) equal, homes one component, bindings equal" if a.base',
                               b'print("cycles: ok: homes one component" if a.base')
        r = self.run_stubbed(planner)
        self.assertEqual(r.returncode, 1, out(r))
        self.assertIn("planner: FAIL: cycles did not say (d) equal", out(r))

    def test_apply_forwards_a_failing_gate(self):
        """proof rc 1 is apply's rc, even when cycles says (d) equal."""
        self.fixture()
        old = b"    if out:\n        print(f\"proof: FAIL: {len(out)} findings\")"
        planner = self.stubbed("proof", old, b"    out.append('planted')\n" + old)
        r = self.run_stubbed(planner)
        self.assertEqual(r.returncode, 1, out(r))
        self.assertIn("proof: FAIL: 1 findings", out(r))
        self.assertIn("cycles: ok: (d) equal", out(r))


if __name__ == "__main__":
    unittest.main()
