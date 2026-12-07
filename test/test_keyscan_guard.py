#!/usr/bin/env python3
"""XLI-751: keyscan.py guard is part of the security guard (install set, next to the old-key ratchet): no part file of
the plugin script may hold key/token code (the K1/K2/R names); key code stays in the main file.
- G1: `python3 -I tools/split/keyscan.py guard --root <this repo>` exits 0 and its last line says 0 hits. Any hit
  (rc 1), anything it cannot check (rc 4) or a missing tool (rc 2) fails the install set.
- G2: the same guard on a made-up fixture repo whose one part calls a key reader exits 1, so a guard that always says
  ok cannot pass.
The test passes the repo ROOT to the tool only; it reads no script text and imports no tool. The fixture is made-up
text, written (never read) in a temp folder that is left in the system temp folder.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_keyscan_guard.py"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
KEYSCAN = os.path.join(REPO, "tools", "split", "keyscan.py")

FIXTURE_MAIN = "".join(x + "\n" for x in [
    "#!/usr/bin/env python3",
    "import re",
    r'KEY_FUNC_RE = re.compile(r"\b(?:read_key|login_token)\b")',
    "",
    "",
    "def read_key(slug):",
    "    return None",
    "",
    "",
    '_part("p1")',
])
FIXTURE_PART = "def tally(rows):\n    return read_key(rows)\n"
FIXTURE_BASELINE = {"_about": "fixture", "D3": {"_register": 1}, "keyed": {"all_agents": 0, "read_key": 2}}


def wr(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data)


def guard(root):
    p = subprocess.run([sys.executable, "-I", KEYSCAN, "guard", "--root", root], capture_output=True,
                       cwd=tempfile.gettempdir(), timeout=300)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


class KeyscanGuard(unittest.TestCase):
    def test_real_plugin_has_no_key_code_in_a_part(self):
        rc, out = guard(REPO)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.splitlines(), out)
        self.assertTrue(re.fullmatch(r"keyscan: guard ok: \d+ parts, 0 hits", out.splitlines()[-1]), out)

    def test_guard_fails_on_a_planted_key_name(self):
        root = os.path.abspath(tempfile.mkdtemp(prefix="xli751-guard-"))
        sdir = os.path.join(root, "plugins", "datastash", "scripts")
        wr(os.path.join(sdir, "datastash"), FIXTURE_MAIN)
        wr(os.path.join(sdir, "parts", "MANIFEST"), "p1\n")
        wr(os.path.join(sdir, "parts", "p1.py"), FIXTURE_PART)
        wr(os.path.join(root, "test", "old_key_ratchet_baseline.json"), json.dumps(FIXTURE_BASELINE))
        rc, out = guard(root)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out.splitlines()[-1],
                         "keyscan: guard FAILED: 1 parts, 2 hits (key/token code stays in the main file)")


if __name__ == "__main__":
    unittest.main()
