"""XLI-756 Part 1: the X0 gate.

Every edge of the area-filtered trace file of record (tools/split/x0/calls.tsv)
must be a static edge of the plugin script at the head or a row of the map's
edges (tools/split/x0/edges.tsv). crosscheck.py is run as a subprocess; the
plugin script is only passed by path, never read here.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "split", "crosscheck.py")
CALLS = os.path.join(ROOT, "tools", "split", "x0", "calls.tsv")
EDGES = os.path.join(ROOT, "tools", "split", "x0", "edges.tsv")
MAIN = os.path.join(ROOT, "plugins", "datastash", "scripts", "datastash")

OK_RE = re.compile(
    r"crosscheck: ok: (\d+) trace edges, all in the map "
    r"\((\d+) static, (\d+) from map edges\)"
)
FAILED_RE = re.compile(
    r"^crosscheck: FAILED: 1 of \d+ trace edges missing from the map$"
)
MISSING_PREFIX = "crosscheck: missing run_refusing -> cmd_week (trace row "


def run_crosscheck(edges_path):
    return subprocess.run(
        [sys.executable, "-I", TOOL,
         "--script", MAIN,
         "--calls", CALLS,
         "--map-edges", edges_path],
        capture_output=True, text=True, timeout=300,
        cwd=tempfile.gettempdir(),
    )


def read_text(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


class X0Gate(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(CALLS) and os.path.isfile(EDGES),
                        "tools/split/x0 record not found")

    def test_every_trace_edge_is_in_the_map(self):
        lines = read_text(CALLS).split("\n")
        rows = [ln for ln in lines[1:] if ln.strip()]
        n = len(rows)
        self.assertGreater(n, 0, "calls.tsv has no data rows")
        r = run_crosscheck(EDGES)
        self.assertEqual(r.returncode, 0,
                         "rc %d\nstdout:\n%s\nstderr:\n%s"
                         % (r.returncode, r.stdout, r.stderr))
        out_lines = r.stdout.splitlines()
        self.assertEqual(len(out_lines), 1,
                         "expected one stdout line, got:\n%s" % r.stdout)
        m = OK_RE.fullmatch(out_lines[0])
        self.assertIsNotNone(m, "unexpected line: %r" % out_lines[0])
        self.assertEqual(int(m.group(1)), n)

    def test_a_planted_missing_edge_fails(self):
        text = read_text(EDGES)
        lines = text.split("\n")

        def is_planted(ln):
            fields = ln.split("\t")
            return (len(fields) >= 2 and fields[0] == "run_refusing"
                    and fields[1] == "cmd_week")

        hits = [ln for ln in lines if is_planted(ln)]
        self.assertEqual(len(hits), 1,
                         "expected exactly one run_refusing -> cmd_week row")
        kept = [ln for ln in lines if not is_planted(ln)]
        tmp = tempfile.mkdtemp(prefix="x0gate-")
        self.addCleanup(shutil.rmtree, tmp, True)
        planted = os.path.join(tmp, "edges.tsv")
        with open(planted, "w", encoding="utf-8", newline="") as f:
            f.write("\n".join(kept))
        r = run_crosscheck(planted)
        self.assertEqual(r.returncode, 1,
                         "rc %d\nstdout:\n%s\nstderr:\n%s"
                         % (r.returncode, r.stdout, r.stderr))
        out_lines = r.stdout.splitlines()
        self.assertTrue(any(ln.startswith(MISSING_PREFIX) for ln in out_lines),
                        "no missing line in:\n%s" % r.stdout)
        self.assertTrue(out_lines, "no stdout")
        self.assertRegex(out_lines[-1], FAILED_RE)

    def test_record_is_the_area_filtered_trace_file(self):
        calls_first = read_text(CALLS).split("\n", 1)[0]
        self.assertEqual(
            calls_first,
            "from_area\tcaller\tcaller_line\tto_area\tcallee\tcallee_line")
        edges_first = read_text(EDGES).split("\n", 1)[0]
        self.assertEqual(edges_first, "caller\tcallee\tsource")


if __name__ == "__main__":
    unittest.main()
