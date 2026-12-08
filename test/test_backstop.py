#!/usr/bin/env python3
"""XLI-758: tools/backstop.py, the backstop that runs the install and function sets on every new main head, release
head and release tag of the plugin repo, keeps one record per sha, and reports a release window.
Blind tests: written from the test-writer part of the XLI-758 plan before the tool exists; every expected value is
copied from that part, never computed with the tool. Each test builds a throwaway bare origin and a work repo (three
tiny unittest files and a copy of the repo's own test/run-sets.sh) in one temp folder, and runs the tool against it.
On the base (no tool) every test fails in setUp by AssertionError "tools/backstop.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_backstop.py"""
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "backstop.py")
RUN_SETS = os.path.join(ROOT, "test", "run-sets.sh")

NO_PICKER = "shadow: cannot check (tools/split/select.py not found)"
MARKET = '{"plugins": [{"source": {"ref": "%s"}}]}\n'
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]

PASS = (
    "import unittest\n"
    "\n"
    "\n"
    "class T(unittest.TestCase):\n"
    "    def test_it(self):\n"
    "        self.assertTrue(True)\n"
)
FAIL = (
    "import unittest\n"
    "\n"
    "\n"
    "class T(unittest.TestCase):\n"
    "    def test_it(self):\n"
    "        self.assertEqual(1, 2)\n"
)
HANG = (
    "import os\n"
    "import time\n"
    "import unittest\n"
    "\n"
    "\n"
    "class T(unittest.TestCase):\n"
    "    def test_it(self):\n"
    "        with open(os.environ[\"BACKSTOP_FX_PID\"], \"w\") as f:\n"
    "            f.write(str(os.getpid()))\n"
    "        time.sleep(60)\n"
)
PICKER = (
    "import os\n"
    "import sys\n"
    "import time\n"
    "\n"
    "args = dict(zip(sys.argv[2::2], sys.argv[3::2]))\n"
    "set_name = args[\"--set\"]\n"
    "log_dir = os.environ[\"SELECT_LOG_DIR\"]\n"
    "os.makedirs(log_dir, exist_ok=True)\n"
    "with open(args[\"--failed\"]) as f:\n"
    "    failed = [line.strip() for line in f if line.strip()]\n"
    "path = os.path.abspath(os.path.join(log_dir, \"%d-%s.tsv\" % (time.time_ns(), set_name)))\n"
    "with open(path, \"w\") as f:\n"
    "    f.write(\"base\\t%s\\n\" % (os.environ.get(\"SELECT_BASE\") or \"-\"))\n"
    "    for name in failed:\n"
    "        f.write(\"escape\\t%s\\n\" % name)\n"
    "print(\"select (shadow, nothing skipped): %s set: picked 0 of 1 files; %d failed; %d escapes (%s)\"\n"
    "      % (set_name, len(failed), len(failed), path))\n"
)


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class BackstopTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.exists(TOOL), "tools/backstop.py not found")
        self.tmp = tempfile.mkdtemp(prefix="backstop-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin = os.path.join(self.tmp, "origin.git")
        self.work = os.path.join(self.tmp, "work")
        self.root = os.path.join(self.tmp, "root")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.work], check=True)
        self.git("remote", "add", "origin", self.origin)
        os.makedirs(os.path.join(self.work, "test"))
        shutil.copy2(RUN_SETS, os.path.join(self.work, "test", "run-sets.sh"))
        self.put("test/install-set.txt", "test_c.py\n")
        self.put(".gitignore", "__pycache__/\n")
        for name in ("test_a.py", "test_b.py", "test_c.py"):
            self.put("test/" + name, PASS)

    # --- helpers -------------------------------------------------------------------------------------------------
    def git(self, *args):
        r = subprocess.run(["git"] + GIT_ID + list(args), cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "git %s: %s" % (" ".join(args), r.stderr))
        return r.stdout.strip()

    def put(self, rel, text):
        path = os.path.join(self.work, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def commit(self, ref="main"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        self.git("push", "-q", "--force", "origin", "HEAD:refs/heads/" + ref)
        return self.git("rev-parse", "HEAD")

    def tag(self, name, sha):
        self.git("tag", "-a", name, sha, "-m", name)
        self.git("push", "-q", "origin", "refs/tags/" + name)

    def run_tool(self, *args, env=None, timeout=180):
        r = subprocess.run(["python3", "-I", TOOL] + list(args), cwd=ROOT, capture_output=True, text=True,
                           env=env, timeout=timeout)
        self.last_stderr = r.stderr
        return r

    def pass_(self, *extra):
        r = self.run_tool("pass", "--root", self.root, "--remote", self.origin, *extra)
        return (r.returncode, r.stdout)

    def window(self, since):
        r = self.run_tool("window", "--root", self.root, "--since", since)
        return (r.returncode, r.stdout)

    def plant(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, path):
        with open(path) as f:
            return f.read()

    def records(self):
        d = os.path.join(self.root, "records")
        if not os.path.isdir(d):
            return []
        return sorted(n[:-len(".json")] for n in os.listdir(d) if n.endswith(".json"))

    def record_path(self, sha):
        return os.path.join(self.root, "records", sha + ".json")

    def record(self, sha):
        with open(self.record_path(sha)) as f:
            return json.load(f)

    def totals(self, sha):
        out = {}
        for name, s in self.record(sha)["sets"].items():
            out[name] = (s.get("rc"), s.get("files"), s.get("passed"), s.get("skipped"), s.get("collected"))
        return out

    def seen_rows(self):
        lines = self.read(os.path.join(self.root, "seen.tsv")).splitlines()
        self.assertEqual(lines[0], "time\tref\tsha\thow")
        rows = []
        for line in lines[1:]:
            cols = line.split("\t")
            rows.append((cols[1], cols[2], cols[3]))
        return rows

    def started_lines(self, sha):
        return self.read(os.path.join(self.root, "runs", sha + ".started")).splitlines()

    def green(self, sha, kinds="main"):
        return (0, "backstop: %s green (%s)\n" % (sha[:12], kinds))

    # --- tests ---------------------------------------------------------------------------------------------------
    # B1
    def test_first_pass_records_the_main_head_only(self):
        m0 = self.commit("release-0.1")
        self.tag("v0.1", m0)
        m1 = self.commit("main")
        self.assertEqual(self.pass_(), self.green(m1))
        self.assertEqual(self.records(), [m1])
        rec = self.record(m1)
        self.assertEqual(rec["sha"], m1)
        self.assertEqual(rec["kinds"], ["main"])
        self.assertEqual(rec["result"], "green")
        self.assertEqual(rec["why"], "")
        self.assertEqual(self.totals(m1), {"install": (0, 1, 1, 0, 1), "function": (0, 2, 2, 0, 2)})
        self.assertEqual(rec["failed_files"], [])
        self.assertEqual(rec["failed_ids"], [])
        self.assertEqual(rec["escapes"], [])
        self.assertEqual(rec["select_base"], "-")
        self.assertEqual(rec["picker"], {"install": NO_PICKER, "function": NO_PICKER})
        self.assertEqual(sorted(self.seen_rows()),
                         [("main", m1, "first"), ("release-0.1", m0, "seed"), ("v0.1", m0, "seed")])

    # B2
    def test_a_new_main_head_gets_exactly_one_record(self):
        m1 = self.commit()
        self.pass_()
        m2 = self.commit()
        self.assertEqual(self.pass_(), self.green(m2))
        self.assertEqual(self.records(), sorted([m1, m2]))
        self.assertEqual(self.record(m2)["select_base"], m1)

    # B3
    def test_a_failing_test_makes_the_record_red(self):
        self.commit()
        self.pass_()
        self.put("test/test_b.py", FAIL)
        m2 = self.commit()
        self.assertEqual(self.pass_(), (0, "backstop: %s red (main): function set: exit 1\n" % m2[:12]))
        rec = self.record(m2)
        self.assertEqual(rec["result"], "red")
        self.assertEqual(rec["why"], "function set: exit 1")
        self.assertEqual(rec["sets"]["install"]["rc"], 0)
        self.assertEqual(rec["sets"]["function"]["rc"], 1)
        self.assertEqual(rec["failed_files"], ["test/test_b.py"])
        self.assertEqual(rec["failed_ids"], ["test/test_b.py::T::test_it"])

    # B4
    def test_a_pass_with_no_new_head_writes_nothing(self):
        m1 = self.commit()
        self.pass_()
        with open(self.record_path(m1), "rb") as f:
            before = f.read()
        rows = self.seen_rows()
        self.assertEqual(self.pass_(), (0, ""))
        self.assertEqual(self.records(), [m1])
        with open(self.record_path(m1), "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self.seen_rows(), rows)

    # B5
    def test_a_held_lock_runs_nothing(self):
        m1 = self.commit()
        os.makedirs(self.root)
        lock = open(os.path.join(self.root, "lock"), "a")
        self.addCleanup(lock.close)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.pass_(), (0, "backstop: another pass is running; skipped\n"))
        self.assertEqual(self.records(), [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "seen.tsv")))
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
        self.assertEqual(self.pass_()[0], 0)
        self.assertEqual(self.records(), [m1])

    # B6
    def test_a_planted_escape_is_counted_against_the_selector_log(self):
        self.put("tools/split/select.py", PICKER)
        m1 = self.commit()
        self.pass_()
        rec = self.record(m1)
        self.assertEqual(rec["result"], "green")
        self.assertEqual(rec["escapes"], [])
        self.assertEqual(rec["select_base"], "-")
        self.assertTrue(rec["picker"]["function"].startswith("select (shadow, nothing skipped): function set: "),
                        rec["picker"]["function"])
        self.put("test/test_b.py", FAIL)
        m2 = self.commit()
        self.pass_()
        rec = self.record(m2)
        self.assertEqual(rec["result"], "red")
        self.assertEqual(rec["escapes"], ["test/test_b.py"])
        self.assertEqual(rec["select_base"], m1)
        line = rec["picker"]["function"]
        path = line[line.rindex("(") + 1:line.rindex(")")]
        self.assertTrue(path.startswith(os.path.join(self.root, "selectlog") + "/"), line)
        self.assertEqual(self.read(path).splitlines()[0], "base\t%s" % m1)

    # B7
    def test_release_heads_and_tags_get_one_record_per_sha(self):
        m1 = self.commit()
        self.pass_()
        r = self.commit("release-0.2")
        self.assertEqual(self.pass_(), self.green(r, "release-0.2"))
        self.tag("v0.2", r)
        self.assertEqual(self.pass_(), (0, ""))
        pin = self.commit("release-0.2")
        self.pass_()
        since = utc_now()
        self.git("push", "-q", "--force", "origin", pin + ":refs/heads/main")
        self.assertEqual(self.pass_(), (0, ""))
        self.assertEqual(self.records(), sorted([m1, r, pin]))
        self.assertEqual(self.record(r)["kinds"], ["release-0.2"])
        rows = self.seen_rows()
        self.assertIn(("v0.2", r, "new"), rows)
        self.assertEqual(rows[-1], ("main", pin, "new"))
        self.assertEqual(self.window(since), (0, "backstop: window from %s: main heads 2, releases 1, recorded 2, "
                                                 "red 0, missing 0\n" % since))

    # B8
    def test_a_hung_set_is_killed_and_the_record_is_red(self):
        pid_file = os.path.join(self.tmp, "hung.pid")
        os.environ["BACKSTOP_FX_PID"] = pid_file
        self.addCleanup(os.environ.pop, "BACKSTOP_FX_PID", None)
        self.put("test/test_b.py", HANG)
        m1 = self.commit()
        t0 = time.monotonic()
        got = self.pass_("--set-timeout", "5")
        self.assertLess(time.monotonic() - t0, 40)
        self.assertEqual(got, (0, "backstop: %s red (main): function set: no result in 5 s\n" % m1[:12]))
        rec = self.record(m1)
        self.assertEqual(rec["result"], "red")
        self.assertEqual(rec["sets"]["install"]["rc"], 0)
        self.assertEqual(rec["sets"]["function"]["rc"], "timeout")
        pid = int(self.read(pid_file).strip())
        deadline = time.monotonic() + 5
        while True:
            try:
                state = self.read("/proc/%d/stat" % pid).rsplit(")", 1)[1].split()[0]
            except OSError:
                break
            if state == "Z":
                break
            if time.monotonic() > deadline:
                self.fail("the hung test (pid %d) is still running" % pid)
            time.sleep(0.2)

    # B9
    def test_a_sha_started_twice_is_not_run_again(self):
        m1 = self.commit()
        self.plant("runs/%s.started" % m1, "2026-01-01T00:00:00Z\n2026-01-01T00:10:00Z\n")
        self.assertEqual(self.pass_(), (0, "backstop: %s red (main): started 2 times, never finished\n" % m1[:12]))
        rec = self.record(m1)
        self.assertEqual(rec["result"], "red")
        self.assertEqual(rec["sets"], {})
        self.assertEqual(rec["failed_files"], [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "logs")))

    # B10
    def test_window_needs_a_release_pin_on_main_and_every_record(self):
        def w(h, n, k, x, m):
            return ("backstop: window from %s: main heads %d, releases %d, recorded %d, red %d, missing %d\n"
                    % (since, h, n, k, x, m))
        since = utc_now()
        self.commit()
        self.pass_()
        self.assertEqual(self.window(since), (1, w(1, 0, 1, 0, 0)))
        self.commit()
        self.pass_()
        self.assertEqual(self.window(since), (1, w(2, 0, 2, 0, 0)))
        self.put(".claude-plugin/marketplace.json", MARKET % "v0.2")
        self.commit()
        self.pass_()
        self.assertEqual(self.window(since), (0, w(3, 1, 3, 0, 0)))
        self.put("test/test_b.py", FAIL)
        self.commit()
        self.pass_()
        self.assertEqual(self.window(since), (0, w(4, 1, 4, 1, 0)))
        with open(os.path.join(self.root, "seen.tsv"), "a") as f:
            f.write("%s\tmain\t%s\tnew\n" % (utc_now(), "f" * 40))
        self.assertEqual(self.window(since), (1, w(5, 1, 4, 1, 1)))

    # B11
    def test_run_logs_older_than_3_days_move_to_trash(self):
        m1 = self.commit()
        self.plant("tmp/old/log", "old\n")
        self.plant("tmp/fresh/log", "fresh\n")
        old = os.path.join(self.root, "tmp", "old")
        t = time.time() - 4 * 86400
        os.utime(old, (t, t))
        trash = os.path.join(self.tmp, "trash")
        self.assertEqual(self.pass_("--trash", trash), self.green(m1))
        self.assertFalse(os.path.exists(old))
        self.assertEqual(self.read(os.path.join(self.root, "tmp", "fresh", "log")), "fresh\n")
        entries = os.listdir(trash)
        self.assertEqual(len(entries), 1, entries)
        self.assertTrue(entries[0].startswith("backstop-tmp-"), entries)
        moved = os.path.join(trash, entries[0])
        self.assertEqual(os.listdir(moved), ["old"])
        self.assertEqual(self.read(os.path.join(moved, "old", "log")), "old\n")
        self.assertEqual(self.records(), [m1])
        self.assertEqual(self.pass_("--trash", trash), (0, ""))
        self.assertEqual(os.listdir(trash), entries)

    # B12
    def test_a_rerun_never_starts_beside_a_live_run(self):
        m1 = self.commit()
        self.plant("runs/%s.started" % m1, "2026-01-01T00:00:00Z\n")
        live = "%s-function-1" % m1
        logs = os.path.join(self.root, "logs")
        os.makedirs(os.path.join(logs, live))
        env = dict(os.environ)
        env["OUT"] = os.path.join(logs, live)
        p = subprocess.Popen(["sleep", "60"], env=env, start_new_session=True)

        def stop():
            p.kill()
            p.wait()
        self.addCleanup(stop)
        self.plant("logs/%s/pid" % live, "%d\n" % p.pid)
        self.assertEqual(self.pass_(),
                         (0, "backstop: an earlier run is still going (%s, pid %d); skipped\n" % (live, p.pid)))
        self.assertEqual(self.records(), [])
        self.assertEqual(os.listdir(logs), [live])
        self.assertEqual(len(self.started_lines(m1)), 1)
        p.kill()
        p.wait()
        self.assertEqual(self.pass_(), self.green(m1))
        self.assertEqual(len(self.started_lines(m1)), 2)
        self.assertEqual(sorted(os.listdir(logs)), sorted([live, m1 + "-install-2", m1 + "-function-2"]))

    # B13
    def test_a_rerun_writes_fresh_folders_and_never_reads_the_old_ones(self):
        m1 = self.commit()
        planted = {
            "runs/%s.started" % m1: "2026-01-01T00:00:00Z\n",
            "logs/%s-install-1/log" % m1: "attempt 1 log (planted)\n",
            "logs/%s-install-1/rc" % m1: "0\n",
            "logs/%s-install-1/pid" % m1: "999999\n",
            "logs/%s-function-1/log" % m1: "half\n",
        }
        for rel, text in planted.items():
            self.plant(rel, text)
        self.assertEqual(self.pass_(), self.green(m1))
        self.assertEqual(self.totals(m1), {"install": (0, 1, 1, 0, 1), "function": (0, 2, 2, 0, 2)})
        for rel, text in planted.items():
            if rel.startswith("logs/"):
                self.assertEqual(self.read(os.path.join(self.root, rel)), text, rel)
        self.assertEqual(self.read(os.path.join(self.root, "logs", m1 + "-install-2", "rc")), "0\n")
        self.assertEqual(self.read(os.path.join(self.root, "logs", m1 + "-function-2", "rc")), "0\n")
        self.assertEqual(len(self.started_lines(m1)), 2)

    # B14
    def test_the_select_base_is_the_newest_recorded_main_head_that_is_an_ancestor(self):
        m1 = self.commit()
        self.pass_()
        self.commit()
        self.pass_()
        self.git("checkout", "-q", "-b", "side", m1)
        self.put("test/test_a.py", PASS + "\n")
        r = self.commit("release-0.3")
        self.assertEqual(self.pass_(), self.green(r, "release-0.3"))
        self.assertEqual(self.record(r)["select_base"], m1)

    # B15
    def test_git_over_ssh_is_bounded(self):
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        args_file = os.path.join(self.tmp, "ssh-args")
        ssh = os.path.join(bindir, "ssh")
        with open(ssh, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> %s\nexit 1\n' % args_file)
        os.chmod(ssh, 0o755)
        env = dict(os.environ)
        env["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
        r = self.run_tool("pass", "--root", self.root, "--remote", "ssh://example.invalid/x.git", env=env,
                          timeout=60)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.startswith("backstop: cannot check (git clone --quiet ssh://example.invalid/x.git"),
                        r.stderr)
        self.assertTrue(self.read(args_file).startswith(
            "-o BatchMode=yes -o ConnectTimeout=30 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 "))
        self.assertFalse(os.path.exists(os.path.join(self.root, "clone")))


if __name__ == "__main__":
    unittest.main()
