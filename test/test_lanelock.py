#!/usr/bin/env python3
"""XLI-760: tools/lanelock.py, the lane lock for plugin cards (claim, release, show, hubs).
Blind tests: written from the test-writer part of the plan before the tool exists; every expected value is copied
from the plan's promises, never computed with the tool.
Harness: a throwaway git repo per test whose plugins/datastash/scripts/datastash is made up: "import os", two blank
lines, then 55 areas ("# --- area k", def a<k>, def b<k>), where a<k> for k in 1..30 calls a18() and a43() (a18 calls
only a43), so area 18 has 29 calling areas and area 43 has 30: the two hubs. A card is a branch changing one line.
The tool runs with sys.executable -I, --repo the temp repo, --main main (or a given sha), --state a temp folder.
Temp folders are moved aside after each test (never deleted).
On the base (no tool) every test fails in setUp by AssertionError "tools/lanelock.py not found".
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_lanelock.py"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(os.path.join(HERE, "..", "tools", "lanelock.py"))
SCRIPT = "plugins/datastash/scripts/datastash"
MANIFEST = "plugins/datastash/scripts/parts/MANIFEST"
DROP = ("LANELOCK_STATE", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k not in DROP and not k.startswith("GIT_CONFIG")}
    env.update(extra or {})
    env.setdefault("LANELOCK_COMMENTS", "false")  # XLI-1471: no Linear read; no stack, today's rule
    return env


def script_lines(callers=30, inserted_after=None, rename=None, extra=None):
    """The made-up script as a list of lines. callers: areas 1..callers call a18 and a43. inserted_after: put three
    new areas after area N. rename: (old, new) def name. extra: {area: [statement, ...]} appended at the end of that
    area (each followed by two blank lines)."""
    extra = extra or {}
    lines = ["import os", "", ""]
    for k in range(1, 56):
        if k == 18:
            body = "a43()"
        elif k <= callers:
            body = "a18() + a43()"
        else:
            body = "0"
        lines += ["# --- area %d" % k, "def a%d():" % k, "    return " + body, "", "",
                  "def b%d():" % k, "    return %d" % k, "", ""]
        for stmt in extra.get(k, []):
            lines += [stmt, "", ""]
        if inserted_after == k:
            for x in (1, 2, 3):
                lines += ["# --- new area %d" % x, "def n%d():" % x, "    return 0", "", ""]
    if rename:
        lines = ["def %s():" % rename[1] if ln == "def %s():" % rename[0] else ln for ln in lines]
    return lines


def text(lines):
    return "\n".join(lines) + "\n"


def base_ranges_tsv():
    """The base's line ranges (a stale snapshot): area k runs over lines 4+9(k-1) .. 12+9(k-1)."""
    rows = ["area\tfirst\tlast", "0\t1\t3"]
    for k in range(1, 56):
        rows.append("%d\t%d\t%d" % (k, 4 + 9 * (k - 1), 12 + 9 * (k - 1)))
    return "\n".join(rows) + "\n"


class LaneLockTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(TOOL), "tools/lanelock.py not found")
        self.tmp = tempfile.mkdtemp(prefix="lanelock-")
        self.addCleanup(self._move_aside)
        self.repo = os.path.join(self.tmp, "repo")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(os.path.join(self.repo, os.path.dirname(SCRIPT)))
        self.git("init", "-q", "-b", "main")
        self.write(SCRIPT, text(script_lines()))
        self.write("README.md", "# test repo\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "base")
        self.base = self.rev("main")
        self.base12 = self.base[:12]
        self.n = 0

    def _move_aside(self):
        trash = os.path.join(tempfile.gettempdir(), "lanelock-test-trash")
        os.makedirs(trash, exist_ok=True)
        shutil.move(self.tmp, os.path.join(trash, os.path.basename(self.tmp)))

    # --- git and files
    def git(self, *args):
        p = subprocess.run(["git"] + list(args), cwd=self.repo, env=clean_env(), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, "git %s: %s" % (" ".join(args), p.stderr))
        return p.stdout.strip()

    def rev(self, ref):
        return self.git("rev-parse", ref)

    def write(self, rel, content):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)

    def read(self, rel):
        with open(os.path.join(self.repo, rel)) as f:
            return f.read()

    def edit(self, kind, k):
        """Change the one body line under def <kind><k>() (e.g. "    return 48" -> "    return 48 + 1")."""
        lines = self.read(SCRIPT).split("\n")
        i = lines.index("def %s%d():" % (kind, k)) + 1
        lines[i] = lines[i] + " + 1"
        self.write(SCRIPT, "\n".join(lines))

    def commit(self, branch, frm, change):
        """Make one commit on branch (new from frm, or main itself) with change(self); return its full sha."""
        if branch == "main":
            self.git("checkout", "-q", "main")
        else:
            self.git("checkout", "-q", "-b", branch, frm)
        change()
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", branch)
        sha = self.rev("HEAD")
        self.git("checkout", "-q", "main")
        return sha

    def card(self, kind, k=None, frm="main"):
        """A card branch from frm: kind "a"/"b" changes that def's body in area k; "readme" appends to README.md."""
        self.n += 1
        if kind == "readme":
            return self.commit("card%d" % self.n, frm,
                               lambda: self.write("README.md", self.read("README.md") + "line %d\n" % self.n))
        return self.commit("card%d" % self.n, frm, lambda: self.edit(kind, k))

    # --- the tool
    def run_tool(self, *args, main="main", state=True, env=None, rev_main=True):
        cmd = [sys.executable, "-I", TOOL] + list(args) + ["--repo", self.repo]
        if rev_main:
            cmd += ["--main", main]
        if state:
            cmd += ["--state", self.state if state is True else state]
        p = subprocess.run(cmd, env=clean_env(env), capture_output=True, text=True, timeout=300)
        return p.returncode, (p.stdout + p.stderr).strip()

    def claim(self, card, head, **kw):
        return self.run_tool("claim", card, "--head", head, **kw)

    def claims(self, state=None):
        d = os.path.join(state or self.state, "claims")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def released(self, state=None):
        d = os.path.join(state or self.state, "released")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def load_claim(self, card):
        with open(os.path.join(self.state, "claims", card + ".json")) as f:
            return json.load(f)

    def save_claim(self, name, data):
        with open(os.path.join(self.state, "claims", name + ".json"), "w") as f:
            json.dump(data, f)

    def claimed(self, card, ref12, areas, hubs="none", paths=0):
        return "lanelock: claimed %s at %s: areas %s; hubs %s; paths %d" % (card, ref12, areas, hubs, paths)

    # --- W1-W18
    def test_w01_two_cards_on_different_areas_both_claim(self):
        c1 = self.card("b", 48)
        c2 = self.card("b", 50)
        self.assertEqual(self.claim("XLI-1", c1), (0, self.claimed("XLI-1", self.base12, "48")))
        self.assertEqual(self.claim("XLI-2", c2)[0], 0)
        self.assertEqual(self.claims(), ["XLI-1.json", "XLI-2.json"])

    def test_w02_two_cards_on_one_area_second_is_held(self):
        c1 = self.card("b", 48)
        c2 = self.card("a", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 48"))
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_w03_hub_cards_hold_and_are_held(self):
        c1 = self.card("b", 50)
        c2 = self.card("b", 18)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-2", c2),
                         (1, "lanelock: held: XLI-2 waits: XLI-2 reaches hub area 18 and XLI-1 holds the lock"))
        self.assertEqual(self.run_tool("release", "XLI-1")[0], 0)
        c3 = self.card("b", 43)
        self.assertEqual(self.claim("XLI-3", c3)[0], 0)
        c4 = self.card("b", 50)
        self.assertEqual(self.claim("XLI-4", c4), (1, "lanelock: held: XLI-4 waits: XLI-3 holds hub area 43"))

    def test_w04_hubs_come_from_the_map(self):
        self.assertEqual(self.run_tool("hubs", state=False),
                         (0, "lanelock: hubs at %s (2 areas, in_areas >= 25): 18,43" % self.base12))
        new = self.commit("main", None, lambda: self.write(SCRIPT, text(script_lines(callers=25))))
        self.assertEqual(self.run_tool("hubs", state=False),
                         (0, "lanelock: hubs at %s (1 areas, in_areas >= 25): 43" % new[:12]))
        rc, out = self.run_tool("hubs", "--rev", self.base, state=False)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.endswith("18,43"), out)

    def test_w05_moved_area_follows_the_names_not_a_snapshot(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)

        def move():
            self.write(SCRIPT, text(script_lines(inserted_after=10)))
            self.write("tools/arch/out/areas.tsv", base_ranges_tsv())
        s1 = self.commit("main", None, move)
        with open(os.path.join(self.state, "areas.tsv"), "w") as f:
            f.write(base_ranges_tsv())
        c2 = self.card("a", 48, frm=s1)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 51"))
        c3 = self.card("b", 45, frm=s1)
        self.assertEqual(self.claim("XLI-3", c3), (0, self.claimed("XLI-3", s1[:12], "48")))

    def test_w06_fail_closed_on_a_bad_ref(self):
        def no_script():
            os.rename(os.path.join(self.repo, SCRIPT), os.path.join(self.tmp, "script-aside"))

        def broken():
            self.write(SCRIPT, self.read(SCRIPT) + "def broken(:\n")

        def split():
            self.write(MANIFEST, "one\n")
        for i, change in enumerate((no_script, broken, split)):
            m = self.commit("bad%d" % i, self.base, change)
            c = self.card("readme", frm=m)
            rc, out = self.claim("XLI-%d" % (i + 1), c, main=m)
            self.assertEqual(rc, 4, out)
            self.assertIn("lanelock: cannot check: ", out)
            self.assertEqual(self.claims(), [])
        rc, out = self.claim("XLI-9", "no-such-rev")
        self.assertEqual(rc, 4, out)
        self.assertEqual(self.claims(), [])

    def test_w07_comment_only_manifest_is_not_a_split(self):
        m = self.commit("nosplit", self.base, lambda: self.write(MANIFEST, "# no parts yet\n"))
        c = self.card("b", 48, frm=m)
        self.assertEqual(self.claim("XLI-1", c, main=m), (0, self.claimed("XLI-1", m[:12], "48")))

    def test_w08_unreadable_claim_fails_closed(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        with open(os.path.join(self.state, "claims", "XLI-7.json"), "w") as f:
            f.write("{not json")
        c2 = self.card("b", 50)
        rc, out = self.claim("XLI-2", c2)
        self.assertEqual(rc, 4, out)
        self.assertIn("lanelock: cannot check: unreadable claim XLI-7.json", out)
        self.assertEqual(self.claims(), ["XLI-1.json", "XLI-7.json"])

    def test_w09_stored_name_no_longer_bound_holds(self):
        self.assertEqual(self.run_tool("claim", "XLI-1", "--names", "b48")[0], 0)
        s1 = self.commit("main", None, lambda: self.write(SCRIPT, text(script_lines(rename=("b48", "c48")))))
        c2 = self.card("b", 10, frm=s1)
        self.assertEqual(self.claim("XLI-2", c2),
                         (1, "lanelock: held: XLI-2 waits: XLI-1 names b48, not bound at %s" % s1[:12]))

    def test_w10_no_state_is_refused(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1, state=False),
                         (3, "lanelock: refused: give --state DIR or LANELOCK_STATE"))

    def test_w11_landed_claim_is_released_and_old_claim_is_stale(self):
        ca = self.card("b", 48)
        cb = self.card("b", 50)
        self.assertEqual(self.claim("XLI-1", ca)[0], 0)
        self.assertEqual(self.claim("XLI-2", cb)[0], 0)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff", "-m", "land",
                 "card1")
        m2 = self.rev("main")
        c3 = self.card("a", 48, frm=m2)
        rc, out = self.claim("XLI-3", c3)
        self.assertEqual(rc, 0, out)
        self.assertIn("lanelock: released XLI-1 (landed: %s is in %s)" % (ca[:12], m2), out)
        self.assertEqual(len(self.released()), 1)
        data = self.load_claim("XLI-2")
        data["time"] = "2026-01-01T00:00:00Z"
        self.save_claim("XLI-2", data)
        rc, out = self.run_tool("show")
        self.assertEqual(rc, 0, out)
        self.assertIn("lanelock: XLI-2 lane - areas 50 stale", out)
        c4 = self.card("a", 50, frm=m2)
        self.assertEqual(self.claim("XLI-4", c4), (1, "lanelock: held: XLI-4 waits: XLI-2 holds area 50"))

    def _start(self, card, head):
        cmd = [sys.executable, "-I", TOOL, "claim", card, "--head", head, "--repo", self.repo, "--main", "main",
               "--state", self.state]
        return subprocess.Popen(cmd, env=clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_w12_claims_wait_for_the_lock_and_never_race(self):
        c1 = self.card("b", 48)
        c2 = self.card("a", 48)
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, "lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = self._start("XLI-1", c1)
            try:
                with self.assertRaises(subprocess.TimeoutExpired):
                    p.wait(timeout=3)
                self.assertEqual(self.claims(), [])
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
            p.communicate(timeout=300)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self.run_tool("release", "XLI-1")[0], 0)
        p1 = self._start("XLI-1", c1)
        p2 = self._start("XLI-2", c2)
        p1.communicate(timeout=300)
        p2.communicate(timeout=300)
        self.assertEqual(sorted([p1.returncode, p2.returncode]), [0, 1])
        self.assertEqual(len(self.claims()), 1)

    def test_w13_reclaim_and_release_by_hand(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        self.assertEqual(self.claims(), ["XLI-1.json"])
        self.assertEqual(self.run_tool("release", "XLI-1"), (0, "lanelock: released XLI-1 (by hand)"))
        self.assertEqual(self.run_tool("release", "XLI-1"), (3, "lanelock: refused: no claim for XLI-1"))
        c2 = self.card("a", 48)
        self.assertEqual(self.claim("XLI-2", c2)[0], 0)

    def test_w14_names_claims_and_path_claims(self):
        self.assertEqual(self.run_tool("claim", "XLI-1", "--names", "b48,a50"),
                         (0, self.claimed("XLI-1", self.base12, "48,50")))
        self.assertEqual(self.run_tool("claim", "XLI-2", "--names", "nosuch"),
                         (3, "lanelock: refused: not a top-level name at %s: nosuch" % self.base12))
        r1 = self.card("readme")
        r2 = self.card("readme")
        self.assertEqual(self.claim("XLI-3", r1)[0], 0)
        self.assertEqual(self.claim("XLI-4", r2), (1, "lanelock: held: XLI-4 waits: XLI-3 holds path README.md"))

    def test_w15_claim_under_a_main_not_in_this_one_fails_closed(self):
        m1 = self.commit("main", None, lambda: self.write("README.md", self.read("README.md") + "m1\n"))
        ca = self.card("b", 48, frm=m1)
        self.assertEqual(self.claim("XLI-1", ca)[0], 0)
        self.assertEqual(self.load_claim("XLI-1")["main"], m1)
        side = self.commit("side", self.base, lambda: self.write("README.md", self.read("README.md") + "side\n"))
        cb = self.card("b", 50, frm=m1)
        for other in (self.base, side):
            want = (4, "lanelock: cannot check: XLI-1 was claimed under MAIN %s, not in this run's MAIN %s"
                    % (m1[:12], other[:12]))
            self.assertEqual(self.claim("XLI-2", cb, main=other), want)
            self.assertEqual(self.run_tool("show", main=other), want)
        self.assertEqual(self.claims(), ["XLI-1.json"])
        self.assertEqual(self.released(), [])
        data = self.load_claim("XLI-1")
        data["main"] = "0" * 40
        self.save_claim("XLI-1", data)
        rc, out = self.claim("XLI-2", cb)
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("lanelock: cannot check: git merge-base --is-ancestor 000000000000 "), out)
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_w16_git_config_cannot_hide_the_diff(self):
        c1 = self.card("b", 48)
        c2 = self.card("a", 48)
        for i, (key, value) in enumerate((("color.ui", "always"), ("color.diff", "always"),
                                          ("diff.external", "true"))):
            env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": key, "GIT_CONFIG_VALUE_0": value}
            state = os.path.join(self.tmp, "state-%d" % i)
            self.assertEqual(self.claim("XLI-1", c1, state=state, env=env),
                             (0, self.claimed("XLI-1", self.base12, "48")), key)
            self.assertEqual(self.claim("XLI-2", c2, state=state, env=env),
                             (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 48"), key)
        c3 = self.commit("modeonly", "main", lambda: os.chmod(os.path.join(self.repo, SCRIPT), 0o755))
        self.assertEqual(self.git("ls-tree", c3, SCRIPT).split()[0], "100755")
        self.assertEqual(self.claim("XLI-3", c3), (4, "lanelock: cannot check: the diff lists " + SCRIPT
                                                   + " but no hunk parses"))
        self.assertEqual(self.claims(), [])

    def test_w17_bad_claims_and_other_errors_are_rc4_never_a_traceback(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        good = self.load_claim("XLI-1")
        c50 = self.card("b", 50)
        for field, value, run in (("names", [["b48"]], lambda: self.claim("XLI-2", c50)),
                                  ("head", 5, lambda: self.claim("XLI-2", c50)),
                                  ("time", "yesterday", lambda: self.run_tool("show"))):
            bad = dict(good, card="XLI-7")
            bad[field] = value
            self.save_claim("XLI-7", bad)
            rc, out = run()
            self.assertEqual(rc, 4, (field, out))
            self.assertTrue(out.startswith("lanelock: cannot check: unreadable claim XLI-7.json: "), (field, out))
            self.assertNotIn("Traceback", out)
        os.rename(os.path.join(self.state, "claims", "XLI-7.json"), os.path.join(self.tmp, "XLI-7.json"))
        released = os.path.join(self.state, "released")
        os.makedirs(released, exist_ok=True)
        os.chmod(released, 0o555)
        self.addCleanup(os.chmod, released, 0o755)
        rc, out = self.run_tool("release", "XLI-1")
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("lanelock: cannot check: PermissionError: "), out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.claims(), ["XLI-1.json"])

    def test_w18_main_moving_forward_keeps_the_claim(self):
        c1 = self.card("b", 48)
        self.assertEqual(self.claim("XLI-1", c1)[0], 0)
        m2 = self.commit("main", None, lambda: self.write("README.md", self.read("README.md") + "m2\n"))
        c2 = self.card("a", 48, frm=m2)
        self.assertEqual(self.claim("XLI-2", c2), (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 48"))
        c3 = self.card("b", 50, frm=m2)
        self.assertEqual(self.claim("XLI-3", c3), (0, self.claimed("XLI-3", m2[:12], "50")))
        rc, out = self.run_tool("show")
        self.assertEqual(rc, 0, out)
        self.assertIn("lanelock: XLI-1 lane - areas 48", out)
        self.assertEqual(self.claims(), ["XLI-1.json", "XLI-3.json"])
        self.assertEqual(self.load_claim("XLI-1")["main"], self.base)

    def _set_line(self, old, new):
        lines = self.read(SCRIPT).split("\n")
        self.assertEqual(lines.count(old), 1, old)
        lines[lines.index(old)] = new
        self.write(SCRIPT, "\n".join(lines))

    def test_w19_a_name_bound_in_two_areas_maps_to_both(self):
        # T2 (XPM ruling 12-09): DUP is bound in areas 48 and 50; HUBDUP in area 18 (a hub) and area 52;
        # T3: LATEHUB in area 10 and area 43 (a hub; the later binding).
        extra = {48: ["DUP = 1"], 50: ["DUP = 2"], 18: ["HUBDUP = 1"], 52: ["HUBDUP = 2"],
                 10: ["LATEHUB = 1"], 43: ["LATEHUB = 2"]}
        m = self.commit("main", None, lambda: self.write(SCRIPT, text(script_lines(extra=extra))))
        m12 = m[:12]
        later = self.commit("dup-later", m, lambda: self._set_line("DUP = 2", "DUP = 2 + 1"))
        self.assertEqual(self.claim("XLI-1", later), (0, self.claimed("XLI-1", m12, "48,50")))
        self.assertEqual(self.claim("XLI-2", self.card("b", 48, frm=m)),
                         (1, "lanelock: held: XLI-2 waits: XLI-1 holds area 48"))
        self.assertEqual(self.claim("XLI-3", self.card("b", 50, frm=m)),
                         (1, "lanelock: held: XLI-3 waits: XLI-1 holds area 50"))
        self.assertEqual(self.claims(), ["XLI-1.json"])
        self.assertEqual(self.run_tool("release", "XLI-1")[0], 0)
        first = self.commit("dup-first", m, lambda: self._set_line("DUP = 1", "DUP = 1 + 1"))
        self.assertEqual(self.claim("XLI-4", first), (0, self.claimed("XLI-4", m12, "48,50")))
        self.assertEqual(self.claim("XLI-5", self.card("b", 50, frm=m)),
                         (1, "lanelock: held: XLI-5 waits: XLI-4 holds area 50"))
        self.assertEqual(self.run_tool("release", "XLI-4")[0], 0)
        hub = self.commit("hubdup", m, lambda: self._set_line("HUBDUP = 2", "HUBDUP = 2 + 1"))
        self.assertEqual(self.claim("XLI-6", hub), (0, self.claimed("XLI-6", m12, "18,52", hubs="18")))
        self.assertEqual(self.claim("XLI-7", self.card("b", 54, frm=m)),
                         (1, "lanelock: held: XLI-7 waits: XLI-6 holds hub area 18"))
        self.assertEqual(self.claims(), ["XLI-6.json"])
        self.assertEqual(self.run_tool("release", "XLI-6")[0], 0)
        # T3: LATEHUB's LATER binding is in area 43 (a hub): a card on it is a hub card, held and holding.
        self.assertEqual(self.claim("XLI-8", self.card("b", 54, frm=m)), (0, self.claimed("XLI-8", m12, "54")))
        late = self.commit("latehub", m, lambda: self._set_line("LATEHUB = 2", "LATEHUB = 2 + 1"))
        self.assertEqual(self.claim("XLI-9", late),
                         (1, "lanelock: held: XLI-9 waits: XLI-9 reaches hub area 43 and XLI-8 holds the lock"))
        self.assertEqual(self.claims(), ["XLI-8.json"])
        self.assertEqual(self.run_tool("release", "XLI-8")[0], 0)
        self.assertEqual(self.claim("XLI-9", late), (0, self.claimed("XLI-9", m12, "10,43", hubs="43")))
        self.assertEqual(self.claim("XLI-10", self.card("b", 54, frm=m)),
                         (1, "lanelock: held: XLI-10 waits: XLI-9 holds hub area 43"))
        self.assertEqual(self.claims(), ["XLI-9.json"])

    def test_w20_claim_with_an_empty_head_is_rc4_one_line(self):
        # T2 (XPM ruling 12-09): --head "" fails closed with one clean line: no traceback, no leaked "...Error".
        cmd = [sys.executable, "-I", TOOL, "claim", "XLI-1", "--head", "", "--repo", self.repo, "--main", "main",
               "--state", self.state]
        p = subprocess.run(cmd, env=clean_env(), capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertNotIn("Error", p.stderr)  # XPM ruling 12-09: a clean refusal, not a leaked exception
        self.assertEqual(len(p.stderr.strip().splitlines()), 1, p.stderr)
        self.assertTrue(p.stderr.startswith("lanelock: cannot check: "), p.stderr)
        self.assertEqual(self.claims(), [])


if __name__ == "__main__":
    unittest.main()
