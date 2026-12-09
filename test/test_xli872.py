#!/usr/bin/env python3
"""XLI-872: the uninstall e2e copies the target's WHOLE program (ops/plans/xli-872-plan.md Plan v1 and XPM rulings 12-09
(v1)). test/e2e-uninstall.sh has `copy_target <sha> <dir>`: the target's main script to <dir>/datastash and, when the
target has scripts/parts/MANIFEST, that MANIFEST to <dir>/parts/MANIFEST and every part it lists (the loader's name
rule: strip, skip blank and # lines, each a new [A-Za-z0-9_-]+ name) to <dir>/parts/<name>.py. Any error stops the run:
"CAN'T RUN: ...", exit 2 (ruling 2). PLUGIN_COPY is "$WORK/plugin-target/datastash" always (ruling 4).
- copy_target is cut out of e2e-uninstall.sh by regex (as test_xli693.Wiring.step_F) and run by bash on a throwaway git
  repo whose main holds the real script's `_part` def (text through test/plugin_source.py, cut by ast) and one
  `_part("p_a")` line. Every case of the plan's "Edge cases", and the copy loads the home_py way and runs a part.
- Ruling 1 pin: `_ds_own_files` is unchanged. On a split copy of the real program (its `_ds_own_files` def cut into
  parts/comp_l.py, as Freeze 1 batch 1 moves it) no part file is in `_ds_own_files()`, and ds_program_own of a part
  by its path is not True. Green at base by design.
A missing copy_target is red by an existence assert (step 4: the land check freezes this file, so no stubs). No
network, no account, no sign-in: the e2e script itself is never run."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
E2E = os.path.join(HERE, "e2e-uninstall.sh")
SRC = "plugins/datastash/scripts"
sys.path.insert(0, HERE)  # -I leaves the test folder off the path
from plugin_source import plugin_source  # noqa: E402

# The home_py load (e2e-uninstall.sh home_py): SourceFileLoader on the copied main, then eval of an expression over m.
HOME_PY = """import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader("dsm", sys.argv[1])
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("dsm", loader))
loader.exec_module(m)
print(eval(sys.argv[2]))
"""


def _harness():
    with open(E2E, encoding="utf-8") as f:
        return f.read()


def _lines(text):
    """TEXT's lines as ast counts them (\\n only; splitlines would also split at form feeds and the like)."""
    return re.split(r"(?<=\n)", text)


def _def_text(text, name):
    """The source lines of the top-level def NAME in TEXT (cut by ast), and its (first, last) line numbers."""
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            lines = _lines(text)
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            return "".join(lines[first - 1:node.end_lineno]), first, node.end_lineno
    raise AssertionError(f"the plugin script defines no top-level {name}")


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class CopyTarget(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="x872-")
        self.addCleanup(shutil.rmtree, self.top, True)
        self.repo = os.path.join(self.top, "repo")
        os.makedirs(self.repo)
        self.git("init", "-q")
        part_def, _first, _last = _def_text(plugin_source(), "_part")
        self.main = ("#!/usr/bin/env python3\n\"\"\"a made-up main with the real loader (XLI-872 test).\"\"\"\n\n\n"
                     + part_def + "\n\nMAIN_SAYS = \"main\"\n_part(\"p_a\")\n")
        self.part = "def p_a_says():\n    return \"p_a ran in \" + MAIN_SAYS\n"

    def git(self, *args):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
                            "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                           cwd=self.repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, files, drop=()):
        """Write FILES {path under scripts/: text} into the repo, remove DROP, commit; the commit's sha."""
        for rel in drop:
            self.git("rm", "-q", "-r", f"{SRC}/{rel}")
        for rel, text in files.items():
            _write(os.path.join(self.repo, SRC, rel), text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def split(self, manifest="p_a\n", parts=None, extra=None):
        files = {"datastash": self.main, "parts/MANIFEST": manifest}
        files.update({f"parts/{n}.py": t for n, t in (parts if parts is not None else {"p_a": self.part}).items()})
        files.update(extra or {})
        return self.commit(files)

    def copy(self, sha, dest=None):
        """copy_target <sha> <dest> cut out of e2e-uninstall.sh and run on this repo: (exit code, output, dest)."""
        body = re.search(r"\ncopy_target\(\) \{.*?\n\}\n", _harness(), re.S)
        self.assertIsNotNone(body, "no copy_target() in e2e-uninstall.sh")
        dest = dest or os.path.join(self.top, "work", "plugin-target")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        stubs = f'set -uo pipefail; REPO="{self.repo}"\n'
        r = subprocess.run(["bash", "-c", stubs + body.group(0) + 'copy_target "$1" "$2"; echo "rc=$?"', "x", sha, dest],
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr, dest

    def files(self, d):
        return sorted(os.path.relpath(os.path.join(p, n), d) for p, _ds, ns in os.walk(d) for n in ns)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def cant_run(self, sha):
        rc, out, dest = self.copy(sha)
        self.assertEqual(rc, 2, out)
        self.assertIn("CAN'T RUN", out)
        self.assertNotIn("rc=", out)  # the run stops: nothing after copy_target runs
        return out, dest

    def test_whole_program_copied(self):
        rc, out, dest = self.copy(self.split())
        self.assertEqual((rc, out.strip()), (0, "rc=0"))
        self.assertEqual(self.files(dest), ["datastash", "parts/MANIFEST", "parts/p_a.py"])
        self.assertEqual(self.read(os.path.join(dest, "datastash")), self.main)
        self.assertEqual(self.read(os.path.join(dest, "parts", "MANIFEST")), "p_a\n")
        self.assertEqual(self.read(os.path.join(dest, "parts", "p_a.py")), self.part)

    def test_copy_loads_the_home_py_way_and_runs_a_part(self):
        rc, out, dest = self.copy(self.split())
        self.assertEqual(rc, 0, out)
        home = os.path.join(self.top, "home")
        os.makedirs(home)
        r = subprocess.run(["env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", f"HOME={home}", "python3", "-I", "-",
                            os.path.join(dest, "datastash"), "m.p_a_says()"],
                           input=HOME_PY, capture_output=True, text=True, timeout=60, cwd=self.top)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1:], ["p_a ran in main"], r.stderr)

    def test_no_parts_folder_copies_main_alone(self):
        rc, out, dest = self.copy(self.commit({"datastash": self.main}))
        self.assertEqual((rc, out.strip()), (0, "rc=0"))
        self.assertEqual(self.files(dest), ["datastash"])
        self.assertFalse(os.path.exists(os.path.join(dest, "parts")))

    def test_older_release_with_no_parts(self):
        old = self.commit({"datastash": self.main})  # an older release (1.0.131 has no parts), the repo split after it
        self.split()
        rc, out, dest = self.copy(old)
        self.assertEqual((rc, out.strip()), (0, "rc=0"))
        self.assertEqual(self.files(dest), ["datastash"])
        self.assertEqual(self.read(os.path.join(dest, "datastash")), self.main)

    def test_empty_manifest(self):
        for manifest in ("", "\n# no parts yet\n   \n"):
            with self.subTest(manifest=manifest):
                rc, out, dest = self.copy(self.split(manifest=manifest, parts={}),
                                          os.path.join(self.top, f"w{len(manifest)}", "plugin-target"))
                self.assertEqual((rc, out.strip()), (0, "rc=0"))
                self.assertEqual(self.files(dest), ["datastash", "parts/MANIFEST"])
                self.assertEqual(self.read(os.path.join(dest, "parts", "MANIFEST")), manifest)

    def test_listed_part_missing_at_the_sha(self):
        self.cant_run(self.split(manifest="p_a\np_b\n"))

    def test_unlisted_file_and_pycache_not_copied(self):
        sha = self.split(extra={"parts/stray.py": "X = 1\n", "parts/__pycache__/p_a.cpython-312.pyc": "not code\n",
                                "parts/notes.txt": "x\n"})
        rc, out, dest = self.copy(sha)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.files(dest), ["datastash", "parts/MANIFEST", "parts/p_a.py"])

    def test_bad_names_stop_and_write_nothing_outside(self):
        bad = {"dotdot": "p_a\n../../x\n", "space": "p_a\na b\n", "repeat": "p_a\np_a\n", "slash": "p_a\nsub/p_a\n"}
        evil = {"x.py": "EVIL = 1\n", "parts/sub/p_a.py": self.part}
        for why, manifest in bad.items():
            with self.subTest(why=why):
                sha = self.split(manifest=manifest, extra=evil)
                before = self.files(self.top)
                out, dest = self.cant_run(sha)
                after = [f for f in self.files(self.top) if f not in before]
                outside = [f for f in after if not f.startswith(os.path.relpath(dest, self.top) + os.sep)]
                self.assertEqual(outside, [], out)
                self.assertNotIn("x.py", [os.path.basename(f) for f in after], out)
                shutil.move(os.path.join(self.top, "work"), os.path.join(self.top, "done-" + why))

    def test_harness_wiring(self):
        src = _harness()
        self.assertIsNotNone(re.search(r"\ncopy_target\(\) \{", src), "no copy_target() in e2e-uninstall.sh")
        self.assertIn('PLUGIN_COPY="$WORK/plugin-target/datastash"\n', src)  # ruling 4: always this path
        self.assertIn('copy_target "$TARGET_SHA" "$WORK/plugin-target"\n', src)
        self.assertNotIn('scripts/datastash" > "$PLUGIN_COPY"', src)  # the main-only copy (base line 139) is gone


class OwnFilesPin(unittest.TestCase):
    """Ruling 1 (a): `_ds_own_files` stays as it is; on a split copy no part file counts as this copy's own command."""

    def test_no_part_file_is_own_on_a_split_copy(self):
        top = tempfile.mkdtemp(prefix="x872o-")
        self.addCleanup(shutil.rmtree, top, True)
        text = plugin_source()
        own_def, first, last = _def_text(text, "_ds_own_files")
        lines = _lines(text)
        scripts = os.path.join(top, "plugin", "scripts")
        main = os.path.join(scripts, "datastash")
        _write(main, "".join(lines[:first - 1]) + '_part("comp_l")\n' + "".join(lines[last:]))
        _write(os.path.join(scripts, "parts", "MANIFEST"), "comp_l\n")
        part = os.path.join(scripts, "parts", "comp_l.py")
        _write(part, own_def)
        home = os.path.join(top, "home")
        os.makedirs(home)
        expr = ("m.json.dumps({'own': sorted(m._ds_own_files()), 'at': m._ds_own_files.__code__.co_filename, "
                f"'part': m.ds_program_own('python3 {part} status-set -', '/'), "
                f"'main': m.ds_program_own('python3 {main} status-set -', '/')}})")
        r = subprocess.run(["env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", f"HOME={home}", "python3", "-I", "-",
                            main, expr], input=HOME_PY, capture_output=True, text=True, timeout=300, cwd=top)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["at"], part)  # the copy is split: _ds_own_files itself is bound from the part
        self.assertIn(os.path.realpath(main), got["own"])
        parts_dir = os.path.realpath(os.path.join(scripts, "parts")) + os.sep
        self.assertEqual([p for p in got["own"] if p.startswith(parts_dir)], [])
        self.assertIsNot(got["part"], True)
        self.assertIs(got["main"], True)  # control: the main script by its path is this copy's own command


if __name__ == "__main__":
    unittest.main()
