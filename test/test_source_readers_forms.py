#!/usr/bin/env python3
"""XLI-752: the guard in test_source_readers.scan also sees four more by-path read forms of the plugin script:
- a module attribute (test_a.BIN, or ta.BIN after `import test_a as ta`) where that test module binds a script path;
- a path built with + ending in the constant "/scripts/datastash";
- the same in an f-string;
- an os.path.join whose starred list ends "scripts", "datastash".
Near misses (a run of the script, a non-script name, a write mode, other trailing texts) stay uncaught.
Made-up fixture texts in temp folders; no network.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_source_readers_forms.py"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# scan is the guard under test (XPM ruling R-a, XLI-752), not a by-path read of the plugin script
from test_source_readers import scan  # noqa: E402

A = 'import os\nBIN = os.path.join(R, "plugins", "datastash", "scripts", "datastash")\n'


class NewReadForms(unittest.TestCase):
    def scan_files(self, files):
        d = tempfile.mkdtemp(prefix="p752-forms-")
        self.addCleanup(shutil.rmtree, d, True)
        for name, text in files.items():
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        return scan(d)

    def test_module_attribute_alias(self):
        got = self.scan_files({"test_a.py": A, "test_b.py": "import test_a as ta\nx = open(ta.BIN).read()\n"})
        self.assertEqual(got, [("test_b.py", 2, "x = open(ta.BIN).read()")])

    def test_module_attribute(self):
        got = self.scan_files({"test_a.py": A, "test_b.py": "import test_a\nx = open(test_a.BIN).read()\n"})
        self.assertEqual(got, [("test_b.py", 2, "x = open(test_a.BIN).read()")])

    def test_plus_built(self):
        got = self.scan_files({"test_a.py": 'x = open(PLUGIN + "/scripts/datastash").read()\n'})
        self.assertEqual(got, [("test_a.py", 1, 'x = open(PLUGIN + "/scripts/datastash").read()')])

    def test_fstring(self):
        got = self.scan_files({"test_a.py": 'x = open(f"{PLUGIN}/scripts/datastash").read()\n'})
        self.assertEqual(got, [("test_a.py", 1, 'x = open(f"{PLUGIN}/scripts/datastash").read()')])

    def test_starred_join(self):
        got = self.scan_files({"test_a.py": 'import os\nx = open(os.path.join(R, *["scripts", "datastash"])).read()\n'})
        self.assertEqual(got, [("test_a.py", 2, 'x = open(os.path.join(R, *["scripts", "datastash"])).read()')])

    def test_near_misses_are_not_caught(self):
        test_c = "".join(line + "\n" for line in [
            'import os, subprocess, sys',
            'import test_a as ta',
            'subprocess.Popen([sys.executable, "-I", os.path.realpath(ta.BIN), "status"])',
            'x = open(ta.SKILL).read()',
            'open(ta.BIN, "w").close()',
            'y = open(PLUGIN + "/scripts/datastash.json").read()',
            'z = open(ta.BIN + ".bak").read()',
            'w = open(f"{PLUGIN}/scripts/datastash-notes.txt").read()',
            'v = open(os.path.join(R, *["skills", "SKILL.md"])).read()',
            'u = open(f"{PLUGIN}/scripts/datastash", "w")',
        ])
        got = self.scan_files({
            "test_a.py": A + 'SKILL = os.path.join(R, "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")\n',
            "test_c.py": test_c,
        })
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()
