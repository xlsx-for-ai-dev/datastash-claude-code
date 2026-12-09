#!/usr/bin/env python3
"""XLI-762 (REFACTOR P1-15): tools/split/movescan.py, the moved-code scan, run as a program on made-up programs and on
the real plugin script.
- Rules M (__main__), L (own line numbers or file) and T (traceback parsing) over the AST of main and every listed part;
  docstrings are not scanned; one line per distinct hit, then the summary.
- rc 1 for a hit in a part, or in a main statement binding a --names name; rc 0 otherwise; rc 3 refused; rc 4 cannot
  check (layout, not utf-8, does not parse).
- On the real script: rc 0, and every hit is rule M in the program's last top-level statement (its __main__ block).
Made-up text; no network.
Run: python3 -I test/test_split_movescan.py"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source  # noqa: E402

REPO = os.path.dirname(HERE)
TOOL = os.path.join(REPO, "tools", "split", "movescan.py")

CLEAN = [
    '#!/usr/bin/env python3',
    '"""A made-up program. Traceback (most recent call last) and "__main__" in the module docstring are not scanned."""',
    'import os',
    'import sys',
    '',
    '',
    'def helper(e):',
    '    """Docstrings are skipped: File "x", line 1, in __main__."""',
    '    return type(e).__name__ + os.path.realpath(__file__)',
    '',
    '',
    'def main():',
    '    return 0',
    '',
    '',
    'if __name__ == "__main__":',
    '    sys.exit(main())',
]
CLEAN_OUT = ('movescan: hit main:16 M "__main__" (line 16)\n'
             'movescan: hit main:16 M __name__ (line 16)\n'
             'movescan: 2 hits in 1 statements, 0 parts: M 2 L 0 T 0\n'
             'movescan: ok: no hit in moved or named code\n')
PLANTED = [  # (line text, the hit lines the scan prints for it, line number filled in)
    ('MOD = sys.modules["__main__"]', ['M "__main__" (MOD)']),
    ('import __main__', ['M import __main__ (__main__)']),
    ('def f1(): return sys._getframe().f_lineno', ['L f_lineno (f1)', 'L sys._getframe (f1)']),
    ('def f2(): return inspect.currentframe()', ['L inspect (f2)']),
    ('def f3(fn): return fn.__code__.co_filename', ['L __code__ (f3)', 'L co_filename (f3)']),
    ('import linecache', ['L import linecache (linecache)']),
    ('def f4(): return open(os.path.realpath(__file__)).read()', ['L open(__file__) (f4)']),
    ('def f5(p): return p(__file__).read_text()', ['L open(__file__) (f5)']),
    ('SPEC = __spec__', ['L __spec__ (SPEC)']),
    ('def f6(): return traceback.format_exc()', ['T traceback (f6)']),
    ('def f7(): return sys.exc_info()', ['T sys.exc_info (f7)']),
    ('def f8(e): return e.__traceback__.tb_lineno', ['T __traceback__ (f8)', 'T tb_lineno (f8)']),
    ('TB_HEAD = "Traceback (most recent call last)"', ["T 'Traceback (most recent call last)' (TB_HEAD)"]),
    ("TB_LINE = 'File \"'", ["T 'File \"' (TB_LINE)"]),
    ('import faulthandler', ['T import faulthandler (faulthandler)']),
]


def wr(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    if mode is not None:
        os.chmod(path, mode)


def make(top, lines=CLEAN, parts=None, manifest=None):
    """<top>/scripts/datastash from lines; parts = {name: text} written to scripts/parts/<name>.py, with a MANIFEST
    (manifest text, default the names one per line) and a `_part("<name>")` line inserted before the __main__ block."""
    main = list(lines)
    if parts:
        at = main.index('if __name__ == "__main__":')
        main[at:at] = [f'_part("{n}")' for n in parts] + ['', '']
        for n, text in parts.items():
            wr(os.path.join(top, "scripts", "parts", n + ".py"), text)
        wr(os.path.join(top, "scripts", "parts", "MANIFEST"),
           manifest if manifest is not None else "".join(n + "\n" for n in parts))
    path = os.path.join(top, "scripts", "datastash")
    wr(path, "\n".join(main) + "\n", 0o755)
    return path


def run(*args):
    p = subprocess.run([sys.executable, "-I", "-B", TOOL] + list(args), capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix="movescan-")


class Rules(Base):
    def test_a_clean_program_has_only_its_main_block(self):
        self.assertEqual(run("--script", make(self.top)), (0, CLEAN_OUT))

    def test_each_planted_form_is_caught(self):
        lines = list(CLEAN)
        at = lines.index("def main():")
        add = []
        for text, _ in PLANTED:
            add += [text, "", ""]
        lines[at:at] = add
        rc, out = run("--script", make(self.top, lines))
        want = []
        for k, (text, shown) in enumerate(PLANTED):
            n = at + 1 + 3 * k
            want += [f"movescan: hit main:{n} {s}" for s in shown]
        main_at = lines.index('if __name__ == "__main__":') + 1
        want += [f'movescan: hit main:{main_at} M "__main__" (line {main_at})',
                 f"movescan: hit main:{main_at} M __name__ (line {main_at})"]
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[:-2], want)
        self.assertEqual(out.splitlines()[-2], "movescan: 20 hits in 16 statements, 0 parts: M 4 L 9 T 7")

    def test_a_string_outside_a_docstring_counts(self):
        lines = list(CLEAN)
        at = lines.index("def main():")
        lines[at:at] = ['def g():', '    x = "File \\"a\\", line 2"', '    return x', '', '']
        rc, out = run("--script", make(self.top, lines))
        self.assertIn(f"movescan: hit main:{at + 2} T 'File \"' (g)", out.splitlines())

    def test_an_attribute_named_like_a_rule_name_is_not_a_hit(self):
        lines = list(CLEAN)
        at = lines.index("def main():")
        lines[at:at] = ['def g(o):', '    return o.inspect, o.traceback, o.__name__, sys.version', '', '']
        self.assertEqual(run("--script", make(self.top, lines)), (0, CLEAN_OUT.replace("main:16", f"main:{16 + 4}")
                                                                  .replace("line 16", f"line {16 + 4}")))


class Gate(Base):
    def test_names_fail_only_on_a_named_statement_with_a_hit(self):
        lines = list(CLEAN)
        at = lines.index("def main():")
        lines[at:at] = ['def tb():', '    return traceback.format_exc()', '', '']
        path = make(self.top, lines)
        rc, out = run("--script", path, "--names", "helper,main")
        self.assertEqual((rc, out.splitlines()[-1:]), (0, ["movescan: ok: no hit in moved or named code"]))
        rc, out = run("--script", path, "--names", "helper,tb")
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[-1], "movescan: FAILED: 1 hits in moved or named code (it stays in the main file)")
        self.assertIn(f"movescan: hit main:{at + 2} T traceback (tb)", out.splitlines())

    def test_a_hit_in_a_part_always_fails_with_the_parts_own_line(self):
        path = make(self.top, parts={"p1": "X = 1\n", "p2": "\n\ndef g():\n    return sys.exc_info()\n"})
        rc, out = run("--script", path)
        self.assertEqual(rc, 1)
        self.assertIn("movescan: hit parts/p2.py:4 T sys.exc_info (g)", out.splitlines())
        self.assertEqual(out.splitlines()[-2:], [
            "movescan: 3 hits in 2 statements, 2 parts: M 2 L 0 T 1",
            "movescan: FAILED: 1 hits in moved or named code (it stays in the main file)"])

    def test_clean_parts_pass(self):
        path = make(self.top, parts={"p1": "X = 1\n"})
        rc, out = run("--script", path)
        self.assertEqual((rc, out.splitlines()[-2:]), (0, ["movescan: 2 hits in 1 statements, 1 parts: M 2 L 0 T 0",
                                                           "movescan: ok: no hit in moved or named code"]))


class Refusals(Base):
    def test_refused_and_cannot_check(self):
        path = make(self.top)
        self.assertEqual(run("--script", os.path.join(self.top, "nope")),
                         (3, f"movescan: refused: no file {os.path.join(self.top, 'nope')}\n"))
        self.assertEqual(run("--script", path, "--names", ""), (3, "movescan: refused: --names is empty\n"))
        self.assertEqual(run("--script", path, "--names", "main,zz"),
                         (3, "movescan: refused: no main statement binds zz\n"))
        self.assertEqual(run()[0], 3)
        bad = os.path.join(self.top, "b")
        p = make(bad, parts={"p1": "X = 1\n"}, manifest="p1\np2\n")
        rc, out = run("--script", p)
        self.assertEqual(rc, 4)
        self.assertTrue(out.startswith("movescan: cannot check: layout: "), out)
        p = make(os.path.join(self.top, "c"), parts={"p1": "def (:\n"})
        self.assertEqual(run("--script", p), (4, "movescan: cannot check: parts/p1.py does not parse: line 1\n"))
        p = make(os.path.join(self.top, "d"), parts={"p1": b"X = '\xff'\n"})
        rc, out = run("--script", p)
        self.assertEqual(rc, 4)
        self.assertTrue(out.startswith("movescan: cannot check: not utf-8: "), out)


class RealScript(unittest.TestCase):
    def test_only_the_main_block_hits(self):
        (main, tree), = plugin_source.plugin_trees()[:1]
        rc, out = run("--script", main)
        self.assertEqual(rc, 0, out)
        last = tree.body[-1].lineno
        hits = [x for x in out.splitlines() if x.startswith("movescan: hit ")]
        self.assertTrue(hits)
        for h in hits:
            self.assertRegex(h, rf"^movescan: hit main:{last} M .* \(line {last}\)$")
        self.assertEqual(out.splitlines()[-1], "movescan: ok: no hit in moved or named code")


if __name__ == "__main__":
    unittest.main()
