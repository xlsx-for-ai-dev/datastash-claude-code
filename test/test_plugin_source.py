#!/usr/bin/env python3
"""Pins test/plugin_source.py (XLI-736, split step H0), the one way a test reads the plugin script's text or AST.
- This repository, when there is no MANIFEST: plugin_source() is the script's own text byte for byte, plugin_files() is
  the script alone, and plugin_trees() is its one tree (top-level defs include "main"). With parts (XLI-865), the same
  three checks against the program this test builds itself from the layout rule (never skipped).
- A made-up plugin folder (root=<temp folder>) with a MANIFEST and part files: files follow MANIFEST order, each part is
  pasted back in place of its _part("<name>") line, each file gets its own tree, and every mismatch raises: a listed
  part with no _part line, a _part line not listed, a name listed twice, a _part line twice, a listed part file missing.
Nothing is imported from the script; no network; temp folders only.
Run: python3 -I test/test_plugin_source.py"""
import ast
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source as ps  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(HERE), "plugins", "datastash", "scripts", "datastash")
MANIFEST = os.path.join(os.path.dirname(SCRIPT), "parts", "MANIFEST")

MAIN = ('"""made-up main"""\n'
        'def _part(name):\n'
        '    pass\n'
        'A = 1\n'
        '_part("alpha")\n'
        'B = 2\n'
        '_part("beta")  \n'
        'def main():\n'
        '    return A + B\n')
ALPHA = 'def alpha():\n    return "a"\n'
BETA = 'class Beta:\n    pass\n'


def top_level_defs(tree):
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def layout():
    """(part names in MANIFEST order, {name: part text}) of the real script, by the layout rule itself (XLI-865): one
    name per non-blank, non-# MANIFEST line; parts/<name>.py beside it. No MANIFEST: no parts."""
    if not os.path.exists(MANIFEST):
        return [], {}
    with open(MANIFEST, encoding="utf-8") as f:
        names = [x.strip() for x in f if x.strip() and not x.strip().startswith("#")]
    texts = {}
    for n in names:
        with open(os.path.join(os.path.dirname(MANIFEST), n + ".py"), encoding="utf-8") as f:
            texts[n] = f.read()
    return names, texts


class ThisRepo(unittest.TestCase):
    """The real script, read through the helper with root=None, from a working folder that is not the repository.
    With no MANIFEST part: the script itself. With parts (XLI-865): the program the layout rule gives, built here."""
    def setUp(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(os.path.dirname(os.path.dirname(HERE)))
        self.names, self.parts = layout()

    def test_source_is_the_script_byte_for_byte_when_there_is_no_manifest(self):
        with open(SCRIPT, encoding="utf-8") as f:
            want = f.read()
        lines = [x + "\n" for x in want.split("\n")]  # \n lines (the layout rule), each terminator kept
        lines[-1] = lines[-1][:-1]
        for n in self.names:
            lines = [self.parts[n] if x.strip() == '_part("%s")' % n else x for x in lines]
        self.assertEqual(ps.plugin_source(), "".join(lines))

    def test_files_is_the_script_alone_when_there_is_no_manifest(self):
        self.assertEqual(ps.plugin_files(), [SCRIPT] + [os.path.join(os.path.dirname(MANIFEST), n + ".py")
                                                        for n in self.names])

    def test_trees_is_one_tree_of_the_script(self):
        trees = ps.plugin_trees()
        self.assertEqual([path for path, _tree in trees], ps.plugin_files())
        self.assertEqual(len(trees), 1 + len(self.names))
        self.assertTrue(all(isinstance(t, ast.Module) for _p, t in trees))
        self.assertIn("main", set().union(*(top_level_defs(t) for _p, t in trees)))


class MadeUpParts(unittest.TestCase):
    """A fake plugin folder under a temp folder, passed as root; nothing in this module is patched."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ds-plugin-source-")
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.scripts = os.path.join(self.root, "plugins", "datastash", "scripts")
        self.parts = os.path.join(self.scripts, "parts")
        os.makedirs(self.parts)
        self.write("datastash", MAIN)
        self.write("parts/alpha.py", ALPHA)
        self.write("parts/beta.py", BETA)
        self.write("parts/MANIFEST", "# parts, in load order\nalpha\n\nbeta\n")

    def write(self, rel, text):
        with open(os.path.join(self.scripts, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def raises(self, *words):
        for fn in (ps.plugin_files, ps.plugin_source, ps.plugin_trees):
            with self.subTest(fn=fn.__name__):
                with self.assertRaises(ps.PluginSourceError) as cm:
                    fn(root=self.root)
                for w in words:
                    self.assertIn(w, str(cm.exception))

    def test_files_follow_manifest_order(self):
        self.assertEqual(ps.plugin_files(root=self.root), [os.path.join(self.scripts, "datastash"),
                                                           os.path.join(self.parts, "alpha.py"),
                                                           os.path.join(self.parts, "beta.py")])
        self.write("parts/MANIFEST", "beta\nalpha\n")
        self.assertEqual(ps.plugin_files(root=self.root)[1:], [os.path.join(self.parts, "beta.py"),
                                                               os.path.join(self.parts, "alpha.py")])

    def test_source_pastes_each_part_at_its_part_line(self):
        want = MAIN.replace('_part("alpha")\n', ALPHA).replace('_part("beta")  \n', BETA)
        self.assertEqual(ps.plugin_source(root=self.root), want)
        self.assertIn('def _part(name):\n', want)  # the loader's own def is never taken for a _part line

    def test_trees_one_per_file(self):
        trees = ps.plugin_trees(root=self.root)
        self.assertEqual([p for p, _t in trees], ps.plugin_files(root=self.root))
        self.assertEqual([top_level_defs(t) for _p, t in trees], [{"_part", "main"}, {"alpha"}, {"Beta"}])

    def test_no_manifest_reads_the_main_file_alone(self):
        os.rename(os.path.join(self.parts, "MANIFEST"), os.path.join(self.root, "MANIFEST.off"))
        self.write("datastash", "def main():\n    pass\n")
        self.assertEqual(ps.plugin_files(root=self.root), [os.path.join(self.scripts, "datastash")])
        self.assertEqual(ps.plugin_source(root=self.root), "def main():\n    pass\n")
        self.assertEqual(len(ps.plugin_trees(root=self.root)), 1)

    def test_listed_part_with_no_part_line_raises(self):
        self.write("parts/MANIFEST", "alpha\nbeta\ngamma\n")
        self.write("parts/gamma.py", "G = 3\n")
        self.raises("gamma", "no _part")

    def test_part_line_not_in_manifest_raises(self):
        self.write("parts/MANIFEST", "alpha\n")
        self.raises("beta", "not listed")

    def test_part_line_with_no_manifest_raises(self):
        os.rename(os.path.join(self.parts, "MANIFEST"), os.path.join(self.root, "MANIFEST.off"))
        self.raises("alpha", "not listed")

    def test_name_listed_twice_raises(self):
        self.write("parts/MANIFEST", "alpha\nbeta\nalpha\n")
        self.raises("alpha", "twice")

    def test_part_line_twice_raises(self):
        self.write("datastash", MAIN + '_part("alpha")\n')
        self.raises("alpha", "twice")

    def test_listed_part_file_missing_raises(self):
        os.rename(os.path.join(self.parts, "beta.py"), os.path.join(self.root, "beta.py.off"))
        self.raises("beta", "missing")


class NoSideEffects(unittest.TestCase):
    def test_module_defines_only_its_helpers_and_never_imports_the_script(self):
        public = sorted(n for n in vars(ps) if not n.startswith("_") and n not in ("ast", "os", "re"))
        self.assertEqual(public, ["PluginSourceError", "plugin_files", "plugin_source", "plugin_trees"])
        self.assertNotIn("datastash", sys.modules)


if __name__ == "__main__":
    unittest.main()
