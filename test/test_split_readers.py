#!/usr/bin/env python3
"""XLI-865: the readers see the whole program (main plus its parts, reassemble.py's layout rule), each run the way its
real caller runs it.
Fixture (made up, never the real script): PROGRAM = "import os", two blank lines, then 55 areas of 9 lines each
("# --- area k", def a<k>, def b<k>; a<k> for k in 1..30 calls a18() and a43(), a18 calls only a43), so area k runs
over program lines 4+9(k-1) .. 12+9(k-1) and the hubs are 18 and 43 (test_lanelock's harness). SPLIT = the same
program with program lines 175-190 (area 20's marker to b21's body) in parts/p_b.py and 418-451 (areas 47-50
likewise) in parts/p_a.py (MANIFEST "p_b", "p_a"): main keeps lines 1-174, `_part("p_b")` (main 175), program
191-417 (main 176-402), `_part("p_a")` (main 403), program 452- (main 404-). So b30 (program 270) is main 255, b48
(program 432) is p_a line 15, b20 (program 180) is p_b line 6.
Every expected value below follows from that layout and the tools' documented rules, never from running the tools.
- R: reassemble.line_map is pinned in test_split_units.Reassemble.test_line_map (its Reach check needs it there).
- L: lanelock claim/show/hubs on a temp git repo (base = PROGRAM, split = SPLIT on main), as a lane runs it.
- S: select.py record (as test/run-sets.sh calls it, SELECT_BASE set) and select.py build on a part trace row.
- C: crosscheck.py --trace-hash with one sha256sum line per file (main plus each listed part), as test_x0_gate runs it.
- K: rank.py on a card-1 data folder (as test_arch_rank runs it): a byte-equal move is no churn; a part edit counts.
- P: test_plugin_source.ThisRepo against a split fixture: its three checks run (no skip) and catch a dropped part.
On the base (5c1ced68) every test fails by an assertion. Temp folders are moved aside, never deleted.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_split_readers.py"""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import plugin_source as ps  # noqa: E402
import test_plugin_source as tps  # noqa: E402

LANELOCK = os.path.join(ROOT, "tools", "lanelock.py")
SELECT = os.path.join(ROOT, "tools", "split", "select.py")
CROSSCHECK = os.path.join(ROOT, "tools", "split", "crosscheck.py")
RANK = os.path.join(ROOT, "tools", "arch", "rank.py")
MAIN = "plugins/datastash/scripts/datastash"
PARTS = "plugins/datastash/scripts/parts/"
CUTS = (("p_b", 20, 21), ("p_a", 47, 50))
DROP = ("LANELOCK_STATE", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "SELECT_BASE", "SELECT_LOG_DIR")


def program_lines():
    lines = ["import os", "", ""]
    for k in range(1, 56):
        body = "a43()" if k == 18 else "a18() + a43()" if k <= 30 else "0"
        lines += ["# --- area %d" % k, "def a%d():" % k, "    return " + body, "", "",
                  "def b%d():" % k, "    return %d" % k, "", ""]
    return lines


def text(lines):
    return "".join(x + "\n" for x in lines)


def split_files(lines):
    """{repo path: text} of SPLIT: of each cut, area k1's marker line to b<k2>'s body line leave main for
    parts/<name>.py (b<k2>'s two trailing blank lines stay in main)."""
    main, parts, i = [], {}, 0
    for name, k1, k2 in CUTS:
        a, b = 3 + 9 * (k1 - 1), 3 + 9 * (k2 - 1) + 7
        main += lines[i:a] + ['_part("%s")' % name]
        parts[PARTS + name + ".py"] = text(lines[a:b])
        i = b
    main += lines[i:]
    parts[MAIN] = text(main)
    parts[PARTS + "MANIFEST"] = "".join(n + "\n" for n, _a, _b in CUTS)
    return parts


def body_edit(src, name):
    """src with the one body line under `def <name>():` changed to `... + 1`."""
    lines = src.split("\n")
    i = lines.index("def %s():" % name) + 1
    lines[i] += " + 1"
    return "\n".join(lines)


def env(extra=None):
    e = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("GIT_CONFIG")}
    e.update(extra or {})
    return e


def sha(data):
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


class Fixture(unittest.TestCase):
    """A temp git repo: commit base (PROGRAM) and commit split (SPLIT) on main."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xli865-")
        self.addCleanup(self._move_aside)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.write(MAIN, text(program_lines()))
        for t in ("test/test_t20.py", "test/test_t30.py", "test/test_t48.py"):
            self.write(t, "")
        names = "".join("%s%d\t%d\n" % (x, k, k) for k in range(1, 56) for x in "ab")
        self.write("tools/split/select/names.tsv", "name\tareas\n" + names)
        self.write("tools/split/select/sets.tsv", "area\ttest_file\n20\ttest/test_t20.py\n30\ttest/test_t30.py\n"
                                                  "48\ttest/test_t48.py\n")
        self.base = self.commit("base")
        self.files = split_files(program_lines())
        for p, t in self.files.items():
            self.write(p, t)
        self.split = self.commit("split")

    def _move_aside(self):
        trash = os.path.join(tempfile.gettempdir(), "xli865-test-trash")
        os.makedirs(trash, exist_ok=True)
        shutil.move(self.tmp, os.path.join(trash, os.path.basename(self.tmp)))

    def git(self, *args):
        p = subprocess.run(["git", *args], cwd=self.repo, env=env(), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()

    def write(self, rel, content):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def card(self, branch, edits, frm=None):
        """A branch from frm (default split) with each (repo path, def name) body edited; returns its sha."""
        self.git("checkout", "-q", "-b", branch, frm or self.split)
        for path, name in edits:
            self.write(path, body_edit(self.files[path], name))
        out = self.commit(branch)
        self.git("checkout", "-q", "main")
        return out

    def run_tool(self, tool, *args, extra=None):
        p = subprocess.run([sys.executable, "-I", tool, *args], env=env(extra), capture_output=True, text=True,
                           timeout=300, cwd=self.tmp)
        return p.returncode, (p.stdout + p.stderr).strip()


class LaneLock(Fixture):
    def claim(self, card, head, main=None, state="state"):
        return self.run_tool(LANELOCK, "claim", card, "--head", head, "--repo", self.repo, "--main", main or self.split,
                             "--state", os.path.join(self.tmp, state))

    def test_l1_hubs_of_a_split_program_are_the_programs(self):
        for rev in (self.base, self.split):
            self.assertEqual(self.run_tool(LANELOCK, "hubs", "--rev", rev, "--repo", self.repo),
                             (0, "lanelock: hubs at %s (2 areas, in_areas >= 25): 18,43" % rev[:12]))

    def test_l2_a_part_edit_claims_its_area_and_holds_the_next(self):
        c1 = self.card("c1", [(PARTS + "p_a.py", "b48")])
        c2 = self.card("c2", [(PARTS + "p_a.py", "a48")])
        self.assertEqual(self.claim("XLI-1", c1), (0, "lanelock: claimed XLI-1 at %s: areas 48; hubs none; paths 0"
                                                   % self.split[:12]))
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 48"))
        rc, out = self.run_tool(LANELOCK, "show", "--repo", self.repo, "--main", self.split, "--state",
                                os.path.join(self.tmp, "state"))
        self.assertEqual((rc, out.splitlines()), (0, ["lanelock: XLI-1 lane - areas 48",
                                                      "lanelock: hubs at %s: 18,43" % self.split[:12]]))

    def test_l3_a_main_line_after_a_part_keeps_its_area(self):
        c = self.card("c1", [(MAIN, "b30")])
        self.assertEqual(self.claim("XLI-1", c), (0, "lanelock: claimed XLI-1 at %s: areas 30; hubs none; paths 0"
                                                  % self.split[:12]))

    def test_l4_across_the_split_the_moved_areas_and_part_list_are_claimed(self):
        self.assertEqual(self.claim("XLI-1", self.split, main=self.base),
                         (0, "lanelock: claimed XLI-1 at %s: areas 20,21,47,48,49,50; hubs none; paths 3"
                          % self.base[:12]))

    def test_l5_two_cards_changing_the_part_list_are_held(self):
        def move(branch, k, name):
            self.git("checkout", "-q", "-b", branch, self.split)
            lines = self.files[MAIN].split("\n")
            a = lines.index("# --- area %d" % k)
            self.write(PARTS + name + ".py", text(lines[a:a + 7]))
            self.write(MAIN, "\n".join(lines[:a] + ['_part("%s")' % name] + lines[a + 7:]))
            self.write(PARTS + "MANIFEST", self.files[PARTS + "MANIFEST"] + name + "\n")
            out = self.commit(branch)
            self.git("checkout", "-q", "main")
            return out
        m1, m2 = move("m1", 5, "p_c"), move("m2", 40, "p_d")
        self.assertEqual(self.claim("XLI-1", m1), (0, "lanelock: claimed XLI-1 at %s: areas 5; hubs none; paths 2"
                                                   % self.split[:12]))
        self.assertEqual(self.claim("XLI-2", m2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds path %s" % (
            PARTS + "MANIFEST")))

    def test_l6_a_listed_part_missing_fails_closed(self):
        self.git("rm", "-q", PARTS + "p_a.py")
        bad = self.commit("bad")
        rc, out = self.run_tool(LANELOCK, "hubs", "--rev", bad, "--repo", self.repo)
        self.assertEqual(rc, 4, out)
        self.assertIn("lanelock: cannot check: ", out)
        self.assertIn("p_a", out)


class Select(Fixture):
    def record(self, base):
        log = os.path.join(self.tmp, "log")
        files, failed = os.path.join(self.tmp, "files"), os.path.join(self.tmp, "failed")
        with open(files, "w", encoding="utf-8") as f:
            f.write("test/test_t20.py\ntest/test_t30.py\ntest/test_t48.py\n")
        with open(failed, "w", encoding="utf-8") as f:
            f.write("")
        rc, out = self.run_tool(SELECT, "record", "--repo", self.repo, "--set", "function", "--files", files,
                                "--failed", failed, "--rc", "0", "--log", log, extra={"SELECT_BASE": base})
        self.assertEqual(rc, 0, out)
        rec = [n for n in os.listdir(log) if n != "index.tsv"]
        self.assertEqual(len(rec), 1, rec)
        with open(os.path.join(log, rec[0]), encoding="utf-8") as f:
            return [x.rstrip("\n") for x in f if x.startswith(("mode\t", "why\t", "pick\t"))]

    def test_s1_a_part_edit_picks_its_areas_tests(self):
        self.write(PARTS + "p_a.py", body_edit(self.files[PARTS + "p_a.py"], "b48"))
        self.assertEqual(self.record(self.split), ["mode\tareas", "why\tarea 48", "pick\ttest/test_t48.py"])

    def test_s2_a_move_picks_the_moved_areas_not_every_file(self):
        self.git("checkout", "-q", "--detach", self.split)
        got = self.record(self.base)
        self.assertEqual(got[0], "mode\tareas", got)
        areas = {int(x.split(" ")[1]) for x in got if x.startswith("why\t")}
        self.assertTrue({20, 21, 47, 48, 49, 50} <= areas <= set(range(19, 23)) | set(range(46, 52)), got)
        self.assertIn("pick\ttest/test_t20.py", got)
        self.assertIn("pick\ttest/test_t48.py", got)

    def test_s6_a_part_listed_but_missing_at_the_base_picks_every_file(self):
        # XLI-865 S6 (XPM ruling 12-09 round 2): the base's program cannot be read (MANIFEST lists p_a, the file is
        # gone), so p_a.py is no program file and falls to the "path" rule: every file is picked (fail closed).
        self.git("checkout", "-q", "--detach", self.split)
        self.git("rm", "-q", PARTS + "p_a.py")
        bad = self.commit("bad")
        self.write(PARTS + "p_a.py", self.files[PARTS + "p_a.py"])
        self.assertEqual(self.record(bad), ["mode\tall", "why\tpath %sp_a.py" % PARTS, "pick\ttest/test_t20.py",
                                            "pick\ttest/test_t30.py", "pick\ttest/test_t48.py"])

    def test_s7_a_part_file_not_in_the_manifest_picks_every_file(self):
        # XLI-865 S7 (XPM ruling 12-09 round 2): a parts/ file listed on neither side is no program file: "path" rule.
        self.write(PARTS + "p_x.py", "def zz():\n    return 1\n")
        self.assertEqual(self.record(self.split), ["mode\tall", "why\tpath %sp_x.py" % PARTS,
                                                   "pick\ttest/test_t20.py", "pick\ttest/test_t30.py",
                                                   "pick\ttest/test_t48.py"])

    def test_s3_build_maps_part_and_main_rows_to_program_lines(self):
        traces = os.path.join(self.tmp, "traces", "sets")
        os.makedirs(traces)
        main, part = os.path.join(self.repo, MAIN), os.path.join(self.repo, PARTS, "p_a.py")
        with open(os.path.join(traces, "a.json"), "w", encoding="utf-8") as f:
            f.write('{"keys": {"test/test_t48.py::T::t": [["%s", "b48", 15]], "test/test_t30.py::T::t": [["%s", "b30", '
                    '255]]}}' % (part, main))
        areas = os.path.join(self.tmp, "areas.tsv")
        with open(areas, "w", encoding="utf-8") as f:
            f.write("start\tend\tk\n1\t3\t0\n" + "".join("%d\t%d\t%d\n" % (4 + 9 * (k - 1), 12 + 9 * (k - 1), k)
                                                       for k in range(1, 56)))
        out_dir = os.path.join(self.tmp, "data")
        rc, out = self.run_tool(SELECT, "build", "--traces", os.path.dirname(traces), "--script", main, "--areas", areas,
                                "--out", out_dir)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(out_dir, "sets.tsv"), encoding="utf-8") as f:
            sets = [x.rstrip("\n") for x in f][1:]
        self.assertEqual([x for x in sets if not x.startswith("*")], ["30\ttest/test_t30.py", "48\ttest/test_t48.py"])
        with open(os.path.join(out_dir, "names.tsv"), encoding="utf-8") as f:
            names = dict(x.rstrip("\n").split("\t") for x in f)
        self.assertEqual((names.get("b48"), names.get("a20"), names.get("b30")), ("48", "20", "30"))


class CrossCheck(Fixture):
    def check(self, lines):
        calls, th = os.path.join(self.tmp, "calls.tsv"), os.path.join(self.tmp, "hash.txt")
        with open(calls, "w", encoding="utf-8") as f:
            f.write("caller\tcallee\na20\ta18\na1\ta43\n")
        with open(th, "w", encoding="utf-8") as f:
            f.write("".join("%s  w/%s\n" % (h, p) for h, p in lines))
        return self.run_tool(CROSSCHECK, "--script", os.path.join(self.repo, MAIN), "--calls", calls,
                             "--trace-hash", th)

    def test_c1_a_trace_of_the_split_tree_is_fresh(self):
        lines = [(sha(self.files[p]), p) for p in (MAIN, PARTS + "p_b.py", PARTS + "p_a.py")]
        self.assertEqual(self.check(lines), (0, "crosscheck: ok: 2 trace edges, all in the map (2 static, 0 from map "
                                                "edges)"))

    def test_c2_each_part_is_checked(self):
        pb, pa = sha(self.files[PARTS + "p_b.py"]), sha(self.files[PARTS + "p_a.py"])
        rc, out = self.check([(sha(self.files[MAIN]), MAIN), ("0" * 64, PARTS + "p_a.py")])
        self.assertEqual((rc, out.splitlines()), (1, [
            "crosscheck: stale trace: scripts/parts/p_b.py trace none != map %s" % pb[:12],
            "crosscheck: stale trace: scripts/parts/p_a.py trace 000000000000 != map %s" % pa[:12],
            "crosscheck: FAILED: 0 of 2 trace edges missing from the map; the trace is not at the map's base"]))
        rc, out = self.check([("1" * 64, MAIN), (pb, PARTS + "p_b.py"), (pa, PARTS + "p_a.py")])
        self.assertEqual(out.splitlines()[0], "crosscheck: stale trace: scripts/datastash trace 111111111111 != map %s"
                         % sha(self.files[MAIN])[:12])


class Rank(Fixture):
    def test_k1_a_byte_equal_move_is_no_churn_and_a_part_edit_counts(self):
        c1 = self.card("c1", [(PARTS + "p_b.py", "b20"), (PARTS + "p_a.py", "b48")])
        d, place = os.path.join(self.tmp, "data"), os.path.join(self.tmp, "place")
        os.makedirs(d)
        os.makedirs(place)
        tsv = {
            os.path.join(d, "main_pushes.tsv"): "timestamp\tafter\n2026-12-09T10:00:00Z\tp1\n",
            os.path.join(d, "commits.tsv"): "sha\tpush_after\tkind\tcard_ids\tparents\n%s\tp1\tcode\tXLI-2\t%s\n"
                                            "%s\tp1\tcode\tXLI-1\t%s\n" % (self.split, self.base, c1, self.split),
            os.path.join(d, "verdicts.tsv"): "resolved\tcommit_kind\tcard\tsource_kind\tlinear_time\tsha\tverdict\t"
                                             "parents\tpatch_id\ny\tcode\tXLI-2\tpr\t\t%s\tPASS\t%s\tq2\n"
                                             "y\tcode\tXLI-1\tpr\t\t%s\tFAIL\t%s\tq1\n" % (self.split, self.base, c1,
                                                                                         self.split),
            os.path.join(place, "place.tsv"): "name\tcomponent\tarea\nb20\tH\t20\nb48\tA\t48\n",
            os.path.join(place, "ties.tsv"): "from\tto\trefs\tnames\ta_names\tb_names\nH\tA\t1\t1\tb20\tb48\n",
            os.path.join(self.tmp, "areas.tsv"): "k\tedited_by\n48\tXLI-9\n"}
        for p, t in tsv.items():
            with open(p, "w", encoding="utf-8") as f:
                f.write(t)
        out = os.path.join(self.tmp, "rank.tsv")
        rc, got = self.run_tool(RANK, "--place", place, "--data", d, "--window", "2026-12-09T00:00:00Z",
                                "2026-12-10T00:00:00Z", "--repo", self.repo, "--areas", os.path.join(self.tmp, "areas.tsv"),
                                "--out", out)
        self.assertEqual((rc, got.splitlines()), (0, [
            "rank: card 1 figures: 2 cards, 2 rounds, 1 FAIL rounds (1 cards), 0 collision pairs",
            "rank: 1 code commits read, 1 cards touch the script; 1 ties, 0 with no card on both sides",
            "rank: ok: wrote " + out]))
        with open(out, encoding="utf-8") as f:
            self.assertEqual(f.read().split("\n")[1], "1\tH\tA\t1\t1\t1\t0\t0\t-\t1")


class ThisRepoOnASplit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xli865-ps-")
        self.addCleanup(lambda: shutil.move(self.tmp, os.path.join(tempfile.gettempdir(), "xli865-test-trash",
                                                                     os.path.basename(self.tmp))))
        os.makedirs(os.path.join(tempfile.gettempdir(), "xli865-test-trash"), exist_ok=True)
        files = split_files(program_lines() + ["def main():", "    pass"])
        for p, t in files.items():
            path = os.path.join(self.tmp, p)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(t)
        for patch in (mock.patch.object(tps, "SCRIPT", os.path.join(self.tmp, MAIN)),
                      mock.patch.object(tps, "MANIFEST", os.path.join(self.tmp, PARTS, "MANIFEST")),
                      mock.patch.object(ps, "_REPO", self.tmp)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_this_repo(self):
        res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(tps.ThisRepo))
        return res.testsRun, len(res.skipped), len(res.failures), len(res.errors)

    def test_p1_the_three_checks_run_on_a_split_program(self):
        self.assertEqual(self.run_this_repo(), (3, 0, 0, 0))

    def test_p2_a_dropped_part_fails_the_source_check(self):
        whole = ps.plugin_source

        def dropped(root=None):
            return whole(root).replace("def b48():", "def b48_gone():")
        with mock.patch.object(ps, "plugin_source", dropped):
            self.assertEqual(self.run_this_repo(), (3, 0, 1, 0))


if __name__ == "__main__":
    unittest.main()
