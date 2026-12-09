"""XLI-757: tools/split/select.py, the test picker in shadow beside every full set run.

build writes the picker's data (sets.tsv, names.tsv); pick lists the test files a change picks; record (called only by
test/run-sets.sh after a full set run) writes one record and one index.tsv row and prints the "select (shadow, nothing
skipped)" line. Escapes = failed - picked - prior. A missing, failing or refusing picker leaves the set run's own lines
and exit code as they are and prints one "shadow: cannot check (...)" line.

Every expected value is copied from the plan's Appendix A (fixture FX, S1-S9, S11-S16; no S10).
No network; temp folders only; the plugin script is never read (fixture scripts are written; paths only go to
subprocesses).
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "split", "select.py")
DATA = os.path.join(ROOT, "tools", "split", "select")
RUNSETS = os.path.join(ROOT, "test", "run-sets.sh")

MAIN = "plugins/datastash/scripts/datastash"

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

# SCRIPT lines 1-4, then 10-17 (beta, gamma), then 5-9 (alpha), then 18-19
MOVED_LINES = SCRIPT_LINES[0:4] + SCRIPT_LINES[9:17] + SCRIPT_LINES[4:9] + SCRIPT_LINES[17:19]
MOVED = "\n".join(MOVED_LINES) + "\n"

SETS = "area\ttest_file\n*\ttest/test_c.py\n1\ttest/test_a.py\n3\ttest/test_b.py\n"
NAMES = "name\tareas\nalpha\t1\nbeta\t2\ngamma\t2\nsys\t1\n"

STUB = ('print("select (shadow, nothing skipped): function set: picked 0 of 2 files; 0 failed; 0 escapes (x)")\n'
        'raise RuntimeError("planted picker error")\n')

INDEX_COLUMNS = ["time", "set", "head", "dirty", "base", "base_from", "rc", "mode", "files", "picked", "failed",
                 "escapes", "record"]


def _calls_main(func, expected):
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
        "class T(unittest.TestCase):\n"
        "    def test_it(self):\n"
        "        r = subprocess.run([sys.executable, MAIN, %r], capture_output=True, text=True, timeout=60)\n"
        "        self.assertEqual(r.stdout.strip(), %r)\n"
        "\n"
        "\n"
        "if __name__ == \"__main__\":\n"
        "    unittest.main()\n"
    ) % (func, expected)


def _asserts(value):
    return (
        "import unittest\n"
        "\n"
        "\n"
        "class T(unittest.TestCase):\n"
        "    def test_it(self):\n"
        "        self.assertTrue(%r)\n"
        "\n"
        "\n"
        "if __name__ == \"__main__\":\n"
        "    unittest.main()\n"
    ) % (value,)


FX_FILES = {
    ".gitignore": "__pycache__/\n*.pyc\n",
    MAIN: SCRIPT,
    "test/install-set.txt": "test_c.py\n",
    "test/test_a.py": _calls_main("alpha", "1"),
    "test/test_b.py": _calls_main("beta", "2"),
    "test/test_c.py": _asserts(True),
}

OUTCOME = re.compile(r"(== function set: \d|FAIL |ok: |FAILED: )")
HEAD = "== function set: 2 files, " + (os.environ.get("JOBS") or "8") + " at a time"
PASSING = [HEAD, "== function set: 2 files, 2 passed, 0 skipped of 2 collected", "ok: function set passed"]
FAILING = [HEAD, "FAIL test/test_b.py (exit 1): 1 failed",
           "== function set: 2 files, 1 passed, 0 skipped of 2 collected", "FAILED: function set"]

# XLI-845: the shadow picker's time limit (SELECT_TIMEOUT) and its python3 wrapper
SLEEP_CMDLINE = b"sleep\x0030\x00"
SLOW = "select (shadow, nothing skipped): function set: picked 0 of 2 files; 0 failed; 0 escapes (slow)"
FAST = "select (shadow, nothing skipped): function set: picked 0 of 2 files; 0 failed; 0 escapes (fast)"
TIMEOUT_NOTE = "shadow: SELECT_TIMEOUT is not a positive number of seconds up to 300; using 60"
NO_PYTHON3 = [HEAD, "FAIL test/test_a.py (exit 127): the run ended before its summary line",
              "FAIL test/test_b.py (exit 127): the run ended before its summary line",
              "== function set: 2 files, 0 passed, 0 skipped of 0 collected", "FAILED: function set"]
BAD_TIMEOUTS = ["0", "", "-1", "abc", "301", "1" * 400]


def outcome(lines):
    out = []
    for line in lines:
        if not OUTCOME.match(line):
            continue
        line = re.sub(r" \(each file's log: .*\)$", "", line)
        line = re.sub(r"(, \d+s| in [0-9.]+s)$", "", line)
        out.append(line)
    return out


def _put(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _git(fx, *args):
    return subprocess.run(
        ["git", "-C", fx, "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args),
        capture_output=True, text=True, timeout=120, check=True)


def _tool(*args):
    return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True, timeout=120)


def _log_lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def _hang_picker(pid_file):
    return (
        "import subprocess\n"
        "import time\n"
        "\n"
        "child = subprocess.Popen([\"sleep\", \"30\"])\n"
        "with open(%r, \"w\") as f:\n"
        "    f.write(str(child.pid))\n"
        "print(\"select (shadow, nothing skipped): function set: picked 0 of 2 files; 0 failed; 0 escapes (hang)\",\n"
        "      flush=True)\n"
        "time.sleep(10)\n"
    ) % (pid_file,)


def _slow_picker():
    return "import time\n\ntime.sleep(3)\nprint(%r)\n" % (SLOW,)


def _cmdline_picker(out):
    return (
        "import os\n"
        "\n"
        "with open(\"/proc/%%d/cmdline\" %% os.getppid(), \"rb\") as f:\n"
        "    data = f.read()\n"
        "with open(%r, \"wb\") as f:\n"
        "    f.write(data)\n"
        "print(%r)\n"
    ) % (out, FAST)


def _path_without(folder, left_out):
    """A new PATH folder: a symlink to every executable on PATH (first wins) except the one named left_out."""
    os.makedirs(folder)
    seen = set()
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            full = os.path.join(d, name)
            if name in seen or name == left_out:
                continue
            if os.path.isfile(full) and os.access(full, os.X_OK):
                seen.add(name)
                os.symlink(full, os.path.join(folder, name))
    return folder


class Select(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/split/select.py not found")
        self.tmp = tempfile.mkdtemp(prefix="select-tmp-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = os.path.join(self.tmp, "log")
        self.fx = None

    # fixture helpers

    def make_repo(self, data=True):
        fx = tempfile.mkdtemp(prefix="select-fx-")
        self.addCleanup(shutil.rmtree, fx, True)
        self.fx = fx
        for rel, text in FX_FILES.items():
            _put(fx, rel, text)
        shutil.copy(RUNSETS, os.path.join(fx, "test", "run-sets.sh"))
        os.makedirs(os.path.join(fx, "tools", "split"), exist_ok=True)
        shutil.copy(TOOL, os.path.join(fx, "tools", "split", "select.py"))
        shutil.copy(os.path.join(os.path.dirname(TOOL), "reassemble.py"), os.path.join(fx, "tools", "split"))  # XLI-865
        if data:
            _put(fx, "tools/split/select/sets.tsv", SETS)
            _put(fx, "tools/split/select/names.tsv", NAMES)
        _git(fx, "init", "-q")
        _git(fx, "add", "-A")
        _git(fx, "commit", "-q", "-m", "fixture")
        _git(fx, "checkout", "-q", "--detach")
        return _git(fx, "rev-parse", "HEAD").stdout.strip()

    def commit(self):
        _git(self.fx, "add", "-A")
        _git(self.fx, "commit", "-q", "-m", "change")
        return _git(self.fx, "rev-parse", "HEAD").stdout.strip()

    def write(self, rel, text):
        _put(self.fx, rel, text)

    def pick(self, base):
        r = _tool("pick", "--repo", self.fx, "--base", base)
        return r.returncode, r.stdout.splitlines()

    def runsets(self, base, *extra):
        env = dict(os.environ)
        env.pop("RUN_SETS_DETACHED", None)
        env["SELECT_BASE"] = base
        env["SELECT_LOG_DIR"] = self.log
        r = subprocess.run(["bash", os.path.join(self.fx, "test", "run-sets.sh"), "function"] + list(extra),
                           capture_output=True, text=True, env=env, timeout=300)
        return r.returncode, r.stdout.splitlines()

    def index_rows(self):
        path = os.path.join(self.log, "index.tsv")
        self.assertTrue(os.path.isfile(path), "no index.tsv")
        rows = [line.split("\t") for line in _log_lines(path)
                if line and not line.startswith("time\t") and not line.startswith("#")]
        return [dict(zip(INDEX_COLUMNS, row)) for row in rows]

    def assertRow(self, row, **want):
        self.assertEqual({k: row.get(k) for k in want}, want, row)

    def record_path(self, row):
        rec = row["record"]
        return rec if os.path.isabs(rec) else os.path.join(self.log, rec)

    def record_lines(self, row):
        return _log_lines(self.record_path(row))

    def broken(self, failing, breaks, line):
        base = self.make_repo()
        if failing:
            self.write(MAIN, SCRIPT.replace("return 2", "return 22"))
        want = (1, FAILING) if failing else (0, PASSING)
        rc, control = self.runsets(base)
        self.assertEqual((rc, outcome(control)), want, control)
        breaks()
        rc, run = self.runsets(base)
        self.assertEqual((rc, outcome(run)), want, run)
        self.assertEqual([x for x in run if x.startswith("shadow: ")], [line], run)
        self.assertEqual([x for x in run if "select (shadow" in x or "escapes" in x], [], run)
        self.assertEqual(len(self.index_rows()), 1)

    def no_picker(self):
        os.replace(os.path.join(self.fx, "tools", "split", "select.py"), os.path.join(self.tmp, "select.py"))

    def stub_picker(self):
        self.write("tools/split/select.py", STUB)

    def bad_data(self):
        self.write("tools/split/select/sets.tsv", "area\ttest_file\ngarbage\n")

    # S1
    def test_build_writes_sets_and_names(self):
        self.make_repo(data=False)
        s = os.path.join(self.fx, "test", "..", MAIN)
        traces = os.path.join(self.tmp, "traces")
        os.makedirs(os.path.join(traces, "sets"))
        with open(os.path.join(traces, "sets", "0.json"), "w", encoding="utf-8") as f:
            json.dump({"test": "", "keys": {"test/test_a.py::T::test_it": [[s, "alpha", 7], [s, "<module>", 1]],
                                            "sweep::x": [[s, "beta", 11]]}}, f)
        with open(os.path.join(traces, "sets", "1.json"), "w", encoding="utf-8") as f:
            json.dump({"test": "test/test_b.py::T::test_it",
                       "keys": {"": [[os.path.join(self.tmp, "cli", "datastash"), "b", 11], [s, "beta", 11]]}}, f)
        areas = os.path.join(self.tmp, "areas.tsv")
        with open(areas, "w", encoding="utf-8", newline="") as f:
            f.write("k\tstart\tend\n1\t1\t8\n2\t9\t19\n")
        out = os.path.join(self.tmp, "out")
        r = _tool("build", "--traces", traces, "--script", os.path.join(self.fx, MAIN), "--areas", areas,
                  "--out", out)
        self.assertEqual((r.returncode, r.stdout.splitlines()), (0, [
            "select: build: 2 (area, file) rows, 2 areas, 2 test files, 1 in every set, 4 names"]), r.stderr)
        with open(os.path.join(out, "sets.tsv"), "rb") as f:
            self.assertEqual(f.read(), b"area\ttest_file\n*\ttest/test_c.py\n1\ttest/test_a.py\n2\ttest/test_b.py\n")
        with open(os.path.join(out, "names.tsv"), "rb") as f:
            self.assertEqual(f.read(), NAMES.encode("utf-8"))

    # S2
    def test_committed_sets_reproduce_842(self):
        with open(os.path.join(DATA, "sets.tsv"), "rb") as f:
            raw = f.read()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "5a5b67c2f84f935731badbaad79ff29e9736804580f3d209e21f71201f0cb1e5")
        by_area = {}
        for line in raw.decode("utf-8").splitlines()[1:]:
            area, test_file = line.split("\t")
            by_area.setdefault(area, set()).add(test_file)
        every = by_area.get("*", set())
        got = [len(every | by_area.get(a, set())) for a in ("95", "15", "23", "68", "77", "4")]
        self.assertEqual(got, [100, 63, 113, 95, 117, 116])

    # S3
    def test_pick_by_area(self):
        base = self.make_repo()
        self.assertEqual(self.pick(base), (0, ["test/test_c.py"]))
        self.write(MAIN, SCRIPT.replace("return 1", "return 11"))
        self.assertEqual(self.pick(base), (0, ["test/test_a.py", "test/test_c.py"]))

    # S4
    def test_moved_area_still_found(self):
        self.make_repo()
        self.write(MAIN, MOVED)
        base = self.commit()
        self.write(MAIN, MOVED.replace("return 1", "return 11"))
        self.assertEqual(self.pick(base), (0, ["test/test_a.py", "test/test_c.py"]))

    # S5
    def test_new_test_file_and_other_paths(self):
        base = self.make_repo()
        self.write("test/test_new.py", _asserts(True))
        self.assertEqual(self.pick(base), (0, ["test/test_c.py", "test/test_new.py"]))
        self.write("README.md", "readme\n")
        self.assertEqual(self.pick(base), (0, ["test/test_a.py", "test/test_b.py", "test/test_c.py",
                                               "test/test_new.py"]))

    # S6
    def test_record_beside_a_full_run(self):
        base = self.make_repo()
        rc, out = self.runsets(base, "test/test_a.py")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.log, "index.tsv")))
        rc, out = self.runsets(base)
        self.assertEqual(rc, 0, out)
        rows = self.index_rows()
        self.assertEqual(len(rows), 1, rows)
        self.assertRow(rows[0], set="function", head=base, dirty="0", base=base, base_from="env", rc="0",
                       mode="areas", files="2", picked="0", failed="0", escapes="0")
        rec = os.path.join(self.log, os.path.basename(self.record_path(rows[0])))
        self.assertIn("select (shadow, nothing skipped): function set: picked 0 of 2 files; 0 failed; 0 escapes (%s)"
                      % rec, out)
        self.assertEqual(self.record_lines(rows[0]), [
            "# select record (XLI-757; shadow: nothing was skipped)", "set\tfunction", "head\t" + base, "dirty\t0",
            "base\t" + base, "base_from\tenv", "rc\t0", "mode\tareas"])

    # S7
    def test_planted_escape_is_counted(self):
        base = self.make_repo()
        self.write(MAIN, SCRIPT.replace("return 2", "return 22"))
        rc, out = self.runsets(base)
        self.assertEqual(rc, 1, out)
        rows = self.index_rows()
        self.assertEqual(len(rows), 1, rows)
        self.assertRow(rows[0], dirty="1", rc="1", mode="areas", picked="0", failed="1", escapes="1")
        self.assertEqual(self.record_lines(rows[0])[8:],
                         ["why\tarea 2", "fail\ttest/test_b.py", "escape\ttest/test_b.py"])

    # S8
    def test_failure_at_the_base_is_not_an_escape(self):
        self.make_repo()
        self.write("test/test_d.py", _asserts(False))
        self.write("tools/split/select/sets.tsv", SETS + "3\ttest/test_d.py\n")
        base = self.commit()
        rc, out = self.runsets(base)
        self.assertEqual(rc, 1, out)
        self.write(MAIN, SCRIPT.replace("return 2", "return 22"))
        rc, out = self.runsets(base)
        self.assertEqual(rc, 1, out)
        rows = self.index_rows()
        self.assertEqual(len(rows), 2, rows)
        self.assertRow(rows[0], head=base, dirty="0", failed="1", escapes="1")
        self.assertRow(rows[1], head=base, dirty="1", failed="2", escapes="1")
        self.assertEqual(self.record_lines(rows[1])[8:], [
            "why\tarea 2", "fail\ttest/test_b.py", "fail\ttest/test_d.py", "prior\ttest/test_d.py",
            "escape\ttest/test_b.py"])

    # S9
    def test_unknown_base_cannot_check(self):
        self.make_repo()
        rc, out = self.runsets("no-such-rev")
        self.assertEqual((rc, outcome(out)), (0, PASSING), out)
        self.assertEqual([x for x in out if x.startswith("shadow: ")], [
            "shadow: cannot check (select.py exit 3: select: refused: git rev-parse --verify no-such-rev^{commit}: "
            "fatal: Needed a single revision)"], out)
        self.assertFalse(os.path.exists(os.path.join(self.log, "index.tsv")))

    # S11
    def test_refusals(self):
        out = os.path.join(self.tmp, "out")
        r = _tool("build", "--traces", os.path.join(self.tmp, "none"), "--script", "x", "--areas", "y",
                  "--out", out)
        self.assertEqual((r.returncode, r.stdout), (3, ""), r.stderr)
        self.assertIn("select: refused: no such input", r.stderr)
        self.assertFalse(os.path.exists(out))

    # S12
    def test_missing_picker_leaves_a_passing_run(self):
        self.broken(False, self.no_picker, "shadow: cannot check (tools/split/select.py not found)")

    # S13
    def test_missing_picker_leaves_a_failing_run(self):
        self.broken(True, self.no_picker, "shadow: cannot check (tools/split/select.py not found)")

    # S14
    def test_erroring_picker_leaves_a_passing_run(self):
        self.broken(False, self.stub_picker,
                    "shadow: cannot check (select.py exit 1: RuntimeError: planted picker error)")

    # S15
    def test_erroring_picker_leaves_a_failing_run(self):
        self.broken(True, self.stub_picker,
                    "shadow: cannot check (select.py exit 1: RuntimeError: planted picker error)")

    # S16
    def test_bad_data_leaves_a_failing_run(self):
        self.broken(True, self.bad_data,
                    "shadow: cannot check (select.py exit 4: select: cannot check: "
                    "not enough values to unpack (expected 2, got 1))")

    # XLI-845 helpers

    def runsets_unset(self, base):
        with mock.patch.dict(os.environ):
            os.environ.pop("SELECT_TIMEOUT", None)
            return self.runsets(base)

    def child_gone(self, pid):
        deadline = time.monotonic() + 5
        while True:
            try:
                with open("/proc/%d/stat" % pid, encoding="utf-8") as f:
                    state = f.read().rsplit(")", 1)[1].split()[0]
            except (OSError, IndexError):
                return True
            if state == "Z":
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.1)

    def kill_sleep_child(self, pid_file):
        # only by its own PID, and only if it is still exactly the test's `sleep 30`
        try:
            with open(pid_file, encoding="utf-8") as f:
                pid = int(f.read().strip())
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                cmd = f.read()
        except (OSError, ValueError):
            return
        if cmd == SLEEP_CMDLINE:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def hang(self, failing):
        base = self.make_repo()
        if failing:
            self.write(MAIN, SCRIPT.replace("return 2", "return 22"))
        want = (1, FAILING) if failing else (0, PASSING)
        rc, control = self.runsets_unset(base)
        self.assertEqual((rc, outcome(control)), want, control)
        pid_file = os.path.join(self.tmp, "hang-child.pid")
        self.addCleanup(self.kill_sleep_child, pid_file)
        self.write("tools/split/select.py", _hang_picker(pid_file))
        with mock.patch.dict(os.environ, {"SELECT_TIMEOUT": "2"}):
            rc, run = self.runsets(base)
        self.assertEqual((rc, outcome(run)), want, run)
        self.assertEqual([x for x in run if x.startswith("shadow: ")], ["shadow: cannot check (timeout)"], run)
        self.assertEqual([x for x in run if "select (shadow" in x or "escapes" in x], [], run)
        self.assertEqual(len(self.index_rows()), 1)
        with open(pid_file, encoding="utf-8") as f:
            pid = int(f.read().strip())
        self.assertTrue(self.child_gone(pid), "the hung picker's child %d is still running" % pid)

    # S17
    def test_hanging_picker_leaves_a_passing_run(self):
        self.hang(False)

    # S18
    def test_hanging_picker_leaves_a_failing_run(self):
        self.hang(True)

    # S19
    def test_slow_picker_inside_the_default_limit_is_shown(self):
        base = self.make_repo()
        self.write("tools/split/select.py", _slow_picker())
        rc, run = self.runsets_unset(base)
        self.assertEqual((rc, outcome(run)), (0, PASSING), run)
        self.assertEqual([x for x in run if x.startswith("shadow: ")], [], run)
        self.assertEqual([x for x in run if "select (shadow" in x], [SLOW], run)

    # S20
    def test_no_python3_cannot_check(self):
        base = self.make_repo()
        path = _path_without(os.path.join(self.tmp, "bin-no-python3"), "python3")
        with mock.patch.dict(os.environ, {"PATH": path}):
            os.environ.pop("SELECT_TIMEOUT", None)
            rc, run = self.runsets(base)
            self.assertEqual((rc, outcome(run)), (1, NO_PYTHON3), run)
            self.assertEqual([x for x in run if x.startswith("shadow: ")], ["shadow: cannot check (no python3)"], run)
            self.assertEqual([x for x in run if "select (shadow" in x or "escapes" in x], [], run)
            self.no_picker()
            rc, run = self.runsets(base)
            self.assertEqual((rc, outcome(run)), (1, NO_PYTHON3), run)
        self.assertFalse(os.path.exists(os.path.join(self.log, "index.tsv")))

    # S21
    def test_no_timeout_command_still_checks(self):
        base = self.make_repo()
        path = _path_without(os.path.join(self.tmp, "bin-no-timeout"), "timeout")
        with mock.patch.dict(os.environ, {"PATH": path}):
            os.environ.pop("SELECT_TIMEOUT", None)
            rc, run = self.runsets(base)
        self.assertEqual((rc, outcome(run)), (0, PASSING), run)
        self.assertEqual([x for x in run if x.startswith("shadow: ")], [], run)
        self.assertEqual(len([x for x in run if x.startswith("select (shadow, nothing skipped): function set: ")]), 1,
                         run)
        self.assertEqual(len(self.index_rows()), 1)

    # S22
    def test_bad_timeout_setting_falls_back_to_60_with_a_note(self):
        base = self.make_repo()
        for i, value in enumerate(BAD_TIMEOUTS + ["300"]):
            out = os.path.join(self.tmp, "cmdline-%d" % i)
            self.write("tools/split/select.py", _cmdline_picker(out))
            with mock.patch.dict(os.environ, {"SELECT_TIMEOUT": value}):
                rc, run = self.runsets(base)
            msg = "SELECT_TIMEOUT=%r: %r" % (value, run)
            self.assertEqual((rc, outcome(run)), (0, PASSING), msg)
            shown = [x for x in run if x.startswith("shadow: ") or "select (shadow" in x]
            if value == "300":
                self.assertEqual(shown, [FAST], msg)
                limit = "300"
            else:
                self.assertEqual(shown, [TIMEOUT_NOTE, FAST], msg)
                limit = "60"
            with open(out, "rb") as f:
                items = f.read().decode("utf-8", "replace").split("\0")
            self.assertIn("tools/split/select.py", items, "SELECT_TIMEOUT=%r: %r" % (value, items))
            at = items.index("tools/split/select.py")
            self.assertEqual(items[max(at - 3, 0):at], [limit, "python3", "-I"],
                             "SELECT_TIMEOUT=%r: %r" % (value, items))


if __name__ == "__main__":
    unittest.main()
