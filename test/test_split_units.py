#!/usr/bin/env python3
"""XLI-750 builder unit tests: every function of tools/split/reassemble.py, move.py and bindcheck.py, run in this
process (imported by path from tools/split) on made-up fixtures in temp folders, so each function's own logic is
checked directly (test/test_split_tools.py runs the same tools as programs). test_every_function_reached runs the
other classes here under sys.settrace and asserts every function of the three tools (by AST) was called.
Covers what the program-level tests cannot reach: "cut does not parse alone" (a coding line the cut leaves behind), the
in-memory reassemble guard, the path mask on unequal-depth sides and a "/" level, and the probe child's own steps.
No network; the plugin script is never read; made-up text only.
Run: python3 -m pytest -q -p no:cacheprovider test/test_split_units.py"""
import ast
import contextlib
import dis
import inspect
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "split")
sys.path.insert(0, HERE)
sys.path.insert(0, TOOLS)
import split_fixture as fx  # noqa: E402
import reassemble as ra  # noqa: E402
import move  # noqa: E402
import bindcheck as bc  # noqa: E402


def wr(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def run(fn, *args):
    """(rc, stdout text, stdout bytes written to .buffer) of fn(*args); an argparse exit gives its code."""
    raw = io.BytesIO()
    buf = io.TextIOWrapper(raw, encoding="utf-8", write_through=True)
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = fn(*args)
        except SystemExit as e:
            rc = e.code
        buf.flush()
    data = raw.getvalue()
    return rc, data.decode("utf-8", "replace"), data


class T(unittest.TestCase):
    def tmp(self):
        d = tempfile.mkdtemp(prefix="xli750u-")
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def fixture(self, **kw):
        root = self.tmp()
        main, a = fx.make(root, **kw)
        return root, main, a


class Reassemble(T):
    def test_read_and_lines(self):
        root = self.tmp()
        self.assertIsNone(ra.read(os.path.join(root, "none")))
        self.assertIsNone(ra.read(root))
        self.assertEqual(ra.nl_lines("a\r\nb\u2028c\nd".encode()), [b"a\r\n", "b\u2028c\n".encode(), b"d"])
        self.assertEqual(ra.nl_lines(b""), [])

    def test_manifest_and_part_lines(self):
        self.assertEqual(ra.manifest_names(None), [])
        self.assertEqual(ra.manifest_names("# c\n\n a \nb-1\n"), ["a", "b-1"])
        for bad in ("a.b\n", "a\na\n"):
            with self.assertRaises(ra.LayoutError):
                ra.manifest_names(bad)
        self.assertEqual(ra.part_name(b'  _part("x")  \n'), "x")
        self.assertIsNone(ra.part_name(b'y = _part("x")\n'))
        self.assertEqual(ra.part_lines([b"a\n", b'_part("x")\n'], ["x"]), {"x": 1})
        for lines, names in (([b'_part("x")\n'] * 2, ["x"]), ([b'_part("x")\n'], []), ([b"a\n"], ["x"])):
            with self.assertRaises(ra.LayoutError):
                ra.part_lines(lines, names)

    def test_line_map(self):  # XLI-865: at(file, n) = the program line of line n of file ("" = main)
        self.assertTrue(hasattr(ra, "line_map"), "reassemble.line_map not found")
        parts = {"x": b"x1\nx2\n", "y": b"y1\n"}
        prog, names, at = ra.line_map(b'A\n_part("x")\nB\n_part("y")\nC\n', "x\ny\n", parts.get)
        self.assertEqual((prog, names), (b"A\nx1\nx2\nB\ny1\nC\n", ["x", "y"]))
        self.assertEqual([at("", n) for n in range(0, 7)], [None, 1, 2, 4, 5, 6, None])
        self.assertEqual([at("x", n) for n in range(0, 4)], [None, 2, 3, None])
        self.assertEqual([at("y", 1), at("y", 2), at("z", 1)], [5, None, None])
        prog, names, at = ra.line_map(b"A\nB\n", None, parts.get)
        self.assertEqual((prog, names, at("", 2), at("", 3)), (b"A\nB\n", [], 2, None))
        with self.assertRaises(ra.LayoutError):
            ra.line_map(b'A\n_part("x")\n', "x\n", {}.get)

    def test_program_and_disk(self):
        self.assertEqual(ra.program(b"a\n", None, None), (b"a\n", []))
        self.assertEqual(ra.program(b'a\n_part("x")\nc', "x\n", lambda n: b"X\r\n"), (b"a\nX\r\nc", ["x"]))
        with self.assertRaises(ra.LayoutError):
            ra.program(b'_part("x")\n', "x\n", lambda n: None)
        root = self.tmp()
        with self.assertRaises(OSError):
            ra.on_disk(os.path.join(root, "main"))
        wr(os.path.join(root, "main"), b"x = 1\n")
        wr(os.path.join(root, "parts", "MANIFEST"), b"\xff\n")
        with self.assertRaises(ra.LayoutError):
            ra.whole(os.path.join(root, "main"))

    def test_main(self):
        _r, main, _a = self.fixture()
        base = fx.make(self.tmp())[0]
        self.assertEqual(run(ra.main, ["--bogus"])[0], 3)
        rc, _t, data = run(ra.main, ["--script", main])
        self.assertEqual((rc, data), (0, ra.read(main)))
        out = os.path.join(self.tmp(), "out")
        self.assertEqual(run(ra.main, ["--script", main, "--out", out])[0], 0)
        self.assertEqual(ra.read(out), ra.read(main))
        self.assertEqual(run(ra.main, ["--script", main + "x"])[0], 3)
        self.assertEqual(run(ra.main, ["--script", main, "--check", base + "x"])[0], 3)
        self.assertIn("identical (1044 bytes, 0 parts)", run(ra.main, ["--script", main, "--check", base])[1])
        wr(main, ra.read(main) + b"x = 2\n")
        rc, text, _d = run(ra.main, ["--script", main, "--check", base])
        self.assertEqual(rc, 1)
        self.assertIn("differs at line 63 (byte 1044): base b'' head b'x = 2\\n'", text)
        wr(main, ra.read(base))
        os.chmod(main, 0o700)
        self.assertIn("mode differs: base 755 head 700", run(ra.main, ["--script", main, "--check", base])[1])
        good = fx.make(self.tmp())[0]
        wr(os.path.join(os.path.dirname(main), "parts", "MANIFEST"), b"zz\n")
        self.assertEqual(run(ra.main, ["--script", main])[0], 3)
        rc, text, _d = run(ra.main, ["--script", good, "--check", main])
        self.assertEqual(rc, 3)
        self.assertIn("reassemble: layout: base: MANIFEST lists part 'zz'", text)


class Move(T):
    def area(self, main, s, e, name="a", log=None):
        return run(move.area, main, s, e, name, log or os.path.join(os.path.dirname(os.path.dirname(main)), "l.json"))

    def test_small_helpers(self):
        self.assertIsNone(move.sha(None))
        root = self.tmp()
        wr(os.path.join(root, "d", "f"), b"x")
        self.assertEqual(list(move.snapshot(root)), ["d/f"])
        node = ast.parse("@a\n@b\ndef f():\n    pass\n").body[0]
        self.assertEqual(move.span(node), (1, 4))
        at = {"a": 5, "b": 9}
        self.assertEqual(move.manifest_with("# k\na\nb", ["a", "b"], at, "n", 7, 8), "# k\na\nn\nb\n")
        self.assertEqual(move.manifest_with("a\nb\n", ["a", "b"], at, "n", 2, 3), "n\na\nb\n")
        self.assertEqual(move.manifest_with("a\nb\n", ["a", "b"], at, "n", 11, 12), "a\nb\nn\n")
        self.assertEqual(move.manifest_with(None, [], {}, "n", 2, 3), "n\n")

    def test_refusals_in_memory(self):
        _r, main, (s, e) = self.fixture()
        log = os.path.join(self.tmp(), "l.json")
        for args, why in (((s, e, "A"), "name"), ((1, 2, "a"), "need 2"), ((25, 43, "a"), "straddles"),
                          ((s, e, "a", os.path.join(os.path.dirname(main), "l")), "inside")):
            with self.assertRaises(move.Refused) as c:
                move.plan(main, *(args + (log,))[:4])
            self.assertIn(why, str(c.exception))
        root = self.tmp()
        wr(os.path.join(root, "main"), b"# -*- coding: latin-1 -*-\nx = 1\ny = '\xe9'\n")
        with self.assertRaisesRegex(move.Refused, "does not parse alone"):
            move.plan(os.path.join(root, "main"), 3, 3, "a", log)
        wr(os.path.join(root, "main"), b"x = (\ny\n")
        with self.assertRaisesRegex(move.Refused, "main does not parse"):
            move.plan(os.path.join(root, "main"), 2, 2, "a", log)
        wr(os.path.join(root, "main"), b'x = 1\n_part("b")\ny = 2\n')
        wr(os.path.join(root, "parts", "MANIFEST"), b"b\n")
        wr(os.path.join(root, "parts", "b.py"), b"z = 3\n")
        with self.assertRaisesRegex(move.Refused, "holds a _part line"):
            move.plan(os.path.join(root, "main"), 2, 3, "a", log)
        os.remove(os.path.join(root, "parts", "b.py"))
        with self.assertRaisesRegex(move.Refused, "layout"):
            move.plan(os.path.join(root, "main"), 3, 3, "a", log)

    def test_area(self):
        root, main, (s, e) = self.fixture()
        rc, text, _d = self.area(main, s, e)
        self.assertEqual(rc, 0, text)
        with open(os.path.join(root, "l.json")) as f:
            log = json.load(f)
        self.assertEqual((log["start"], log["end"], log["outside"], log["manifest_before"]), (25, 54, [], None))
        self.assertEqual(self.area(main, 30, 29)[0], 3)
        with mock.patch.object(move.ra, "program", side_effect=[(b"x", ["a"]), (b"y", ["a", "b"])]):
            rc, text, _d = self.area(main, 28, 29, "b")
        self.assertEqual(rc, 4)
        self.assertIn("move: internal: result does not reassemble", text)
        self.assertFalse(os.path.exists(os.path.join(root, "prog", "parts", "b.py")))

    def test_copy_and_main(self):
        tmp = self.tmp()
        repo = os.path.join(tmp, "repo")
        fx.make(repo)
        fx.git_repo(repo)
        wr(os.path.join(repo, "untracked"), b"x")
        argv = ["copy", "--repo", repo, "--script", "prog/main", "--start", "25", "--end", "54", "--name", "a"]
        rc, text, _d = run(move.main, argv + ["--into", os.path.join(tmp, "c1")])
        self.assertEqual(rc, 0, text)
        self.assertIn("uncommitted changes are not in it", text)
        self.assertEqual(run(move.main, argv + ["--into", os.path.join(tmp, "c1")])[0], 3)
        self.assertEqual(run(move.main, argv[:-1] + ["A-1", "--into", os.path.join(tmp, "c2")])[0], 3)
        self.assertEqual(run(move.main, ["copy", "--repo", tmp] + argv[3:])[0], 3)
        self.assertEqual(run(move.main, [])[0], 3)
        main, (s, e) = fx.make(os.path.join(tmp, "f"))
        self.assertEqual(run(move.main, ["area", "--script", main, "--start", str(s), "--end", str(e), "--name", "a",
                                         "--log", os.path.join(tmp, "l.json")])[0], 0)


SRC = '''import os, sys as system
from os import path as p, sep
from x import *
A = B = 1
(C, [D, *E]) = 1, [2, 3]
F: int = 1
G: int
A += 1
SRC = "def made(): return 1"
exec(SRC)
try:
    import fcntl
except ImportError as err:
    fcntl = None
else:
    H = 1
finally:
    I = 1
with open("f") as (w1, w2):
    J = 1
for K in ():
    L = 1
else:
    M = 1
while False:
    N = 1
if True:
    O = p
else:
    P = 1
def f(a, b=A, *, c=C, d=1):
    def inner(e=A):
        pass
    return lambda g=A: g
class Q:
    R = A
    S: int = A
    def m(self, h=A):
        pass
'''


class Bindcheck(T):
    def side(self, text, parts=()):
        root = self.tmp()
        wr(os.path.join(root, "main"), text.encode())
        if parts:
            wr(os.path.join(root, "parts", "MANIFEST"), "".join(n + "\n" for n, _t in parts).encode())
            for n, t in parts:
                wr(os.path.join(root, "parts", n + ".py"), t.encode())
        return bc.Side(os.path.join(root, "main"))

    def test_inventory(self):
        s = self.side(SRC)
        kinds = {n: [x[0] for x in v] for n, v in s.sites.items()}
        for n, k in (("os", ["import"]), ("system", ["import"]), ("p", ["import"]), ("sep", ["import"]),
                     ("A", ["assign", "assign"]), ("E", ["assign"]), ("F", ["assign"]), ("made", ["exec"]),
                     ("fcntl", ["import", "assign"]), ("err", ["except"]), ("H", ["assign"]), ("I", ["assign"]),
                     ("w2", ["with"]), ("J", ["assign"]), ("K", ["for"]), ("M", ["assign"]), ("N", ["assign"]),
                     ("O", ["assign"]), ("P", ["assign"]), ("f", ["def"]), ("Q", ["class"])):
            self.assertEqual(kinds.get(n), k, n)
        self.assertNotIn("G", kinds)
        self.assertNotIn("inner", kinds)
        self.assertEqual(s.sites["made"][0][2:], ("main", 10))
        h = s.static_holders()
        self.assertEqual(sorted(h["A"]), [("assign", "Q", "R"),
                                          ("assign", "Q", "S"), ("default", "Q.m", "h"), ("default", "f", "b"),
                                          ("default", "f.<lambda>", "g"), ("default", "f.inner", "e")])
        self.assertEqual(h["C"], [("kwdefault", "f", "c")])
        self.assertEqual(h["p"], [("assign", "<module>", "O")])
        s2 = self.side('X = 1\n_part("a")\n', [("a", "Y = 2\n")])
        self.assertEqual(s2.sites["Y"][0][2:], ("part a", 1))
        self.assertEqual(s2.parts, ["a"])

    def test_inventory_refuses(self):
        for text, why in (("x = eval('1')\n", "unresolved exec at main:1"), ("S = 1\nexec(S)\n", "unresolved"),
                          ("exec('x = 1')\n", "unresolved"), ("S = 'x'\nexec(S, {})\n", "unresolved"),
                          ("S = 'exec(T)'\nexec(S)\n", "unresolved exec at main:2"), ("x = (\n", "does not parse")):
            with self.assertRaisesRegex(bc.CannotCheck, why):
                self.side(text)
        self.assertEqual(len(bc.exec_calls(ast.parse("if exec(a):\n    exec(b)\nf = lambda: exec(c)\n").body[0])), 1)
        self.assertEqual(bc.stored(ast.parse("a.b, c[0], d = 1").body[0].targets[0]), ["d"])

    def test_fingerprints(self):
        class K:
            s = staticmethod(lambda: 1)
            c = classmethod(lambda cls: 1)

            @property
            def p(self):
                return 1

        self.assertEqual([len(bc.methods(K.__dict__[n])) for n in ("s", "c", "p")], [1, 1, 1])
        loop = []
        loop.append(loop)
        self.assertEqual(bc.canon(loop), "list[<cycle>]")
        self.assertEqual(bc.canon({2: {3}, 1: (1,)}), "{1: tuple[1], 2: set{3}}")
        self.assertEqual(bc.canon(object()), "object")
        self.assertEqual(bc.canon(K), f"<class {K.__module__}.{K.__qualname__}>")

        class Bad:
            def __repr__(self):
                raise ValueError

        self.assertEqual(bc.canon(Bad()), Bad.__qualname__)
        import functools
        w = functools.lru_cache()(lambda: 1)
        self.assertTrue(bc.canon(w).startswith("_lru_cache_wrapper of def "))
        self.assertNotEqual(bc.fingerprint(lambda: "a"), bc.fingerprint(lambda: "b"))
        self.assertIn("class ['object']", bc.fingerprint(K))
        self.assertTrue(bc.code_fp((lambda: (lambda: 1)).__code__))
        self.assertTrue(bc.scalar((1, ("a", None))))
        self.assertFalse(bc.scalar([1]))

    def test_code_rule(self):
        """Amendment 1 (e) code rule: main vs part compiles are equal; one-token plants differ."""
        def fcode(body, top=True, name="g"):
            co = compile(("import os\n" if top else "") + body, "x", "exec")
            return next(k for k in co.co_consts if inspect.iscode(k) and k.co_name == name)

        def same(body):
            a, b = fcode(body), fcode(body, top=False)
            self.assertNotEqual(a.co_code, b.co_code, body)
            self.assertEqual(bc.code_fp(a), bc.code_fp(b), body)
            return a

        same("def g():\n    return os.getcwd()\n")  # NULL/method bits only
        tried = ("def g(x):\n    import os\n    os.getcwd()\n    try:\n        return x()\n"
                 "    except ValueError:\n        return os.getcwd() if x else 1\n")
        self.assertTrue(dis.Bytecode(same(tried)).exception_entries)  # PUSH_NULL before a jump and a try range
        big = "def g(x):\n    import os\n    if x:\n" + "        os.getcwd()\n" * 31 + "    return x\n"
        ext = [[i.argval for i in dis.get_instructions(c) if i.opname == "EXTENDED_ARG"]
               for c in (fcode(big), fcode(big, top=False))]
        self.assertNotEqual(ext[0], ext[1])
        same(big)
        base = fcode(tried)
        for old, new in (("x()", "x(1)"), ("else 1", "else 2"), ("getcwd() if", "getcwdb() if"),
                         ("ValueError", "KeyError"), ("try:\n", "x = 1\n    try:\n")):
            with self.subTest(old):
                self.assertNotEqual(bc.code_fp(base), bc.code_fp(fcode(tried.replace(old, new, 1))))
        out_of_try = tried.replace("    os.getcwd()\n    try:\n        return x()\n", "    try:\n        os.getcwd()\n"
                                   "        return x()\n")
        self.assertNotEqual(bc.code_fp(base), bc.code_fp(fcode(out_of_try)))
        for a, b in (("def g(a):\n    if not a:\n        a = 1\n    return a\n",
                      "def g(a):\n    if a:\n        a = 1\n    return a\n"),
                     ("def g(a):\n    return a > 0\n", "def g(a):\n    return a < 0\n"),
                     ("def g():\n    return lambda: 1\n", "def g():\n    return lambda: 2\n"),
                     ("def g(a):\n    if a:\n        a = 1\n        a = 2\n    return a\n",
                      "def g(a):\n    if a:\n        a = 1\n    a = 2\n    return a\n")):
            with self.subTest(b):
                self.assertNotEqual(bc.code_fp(fcode(a)), bc.code_fp(fcode(b)))

    def test_examine(self):
        m = types.ModuleType(bc.MOD)
        exec("X = 1\nL = []\ndef f(a=L, *, k=L):\n    return X\nclass C:\n    d = L\n    def g(self):\n"
             "        return X\ndef mk():\n    y = L\n    def h():\n        return y\n    return h\nH = mk()\n", vars(m))
        exec("def alien():\n    return X\n", {"__name__": bc.MOD, "X": 2}, vars(m))
        r = bc.examine(m, ["X", "L", "nothing", "open"], [("x", "y")])
        self.assertEqual(r["b"], ["alien"])
        self.assertEqual(r["c"], [["X", "alien"]])
        self.assertEqual(sorted(map(tuple, r["values"]["L"]["holders"])),
                         [("attr", "C", "d"), ("cell", "mk.<locals>.h", "y"), ("default", "f", "a"),
                          ("kwdefault", "f", "k")])
        self.assertTrue(r["values"]["X"]["scalar"])
        self.assertEqual(r["values"]["nothing"]["holders"], [])
        self.assertFalse(r["values"]["open"]["scalar"])
        self.assertEqual(vars(m)["X"], 1)
        self.assertNotIn("nothing", vars(m))

    def child(self, main, names):
        """bindcheck.child run in this process: its result fd is a temp file, os._exit raises SystemExit."""
        res = os.path.join(self.tmp(), "res")
        keep = os.dup(1)
        with open(res, "wb") as f:
            os.dup2(f.fileno(), 1)
        try:
            with mock.patch.object(bc.sys, "stdin", io.StringIO(json.dumps({"names": names, "mask": []}))), \
                    mock.patch.object(bc.os, "_exit", side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    bc.main(["--probe", main])
        finally:
            os.dup2(keep, 1)
            os.close(keep)
            sys.modules.pop(bc.MOD, None)
        with open(res) as f:
            return json.load(f)

    def test_child(self):
        _r, main, _a = self.fixture()
        got = self.child(main, ["NOTE", "__file__"])
        self.assertIn("tail", got["defs"])
        wr(main, b"1/0\n")
        self.assertEqual(self.child(main, []), {"error": "ZeroDivisionError: division by zero"})

    def test_masks(self):
        mb, mh = bc.masks("/t/p/base/prog/main", "/t/q/x/y/head/prog/main", "/h")
        self.assertEqual(mb[:2], [("/h", "<HOME>"), (os.path.realpath("/h"), "<HOME>")])
        self.assertEqual([t for _p, t in mb[2:]], ["<UP1>", "<UP2>", "<UP3>", "<UP4>"])
        self.assertEqual(dict(mh[2:])["/t/q/x/y"], "<UP3>")
        self.assertEqual(dict(mh[2:])["/t/q/x"], "<UP4>")
        self.assertNotIn("/", dict(bc.masks("/a/main", "/b/c/main", "/h")[0]))
        self.assertEqual(bc.masks("/a/b/main", "/a/b/main", "/h")[0][2:], [])

    def test_probe_and_main(self):
        root, main, _a = self.fixture()
        res = bc.probe("base", main, ["NOTE"], [], {"PATH": os.defpath, "PYTHONHASHSEED": "0"})
        self.assertEqual((len(res["defs"]), res["seed"]), (9, 0))
        with self.assertRaisesRegex(bc.CannotCheck, r"hash seed not fixed \(base\)"):
            bc.probe("base", main, [], [], {"PATH": os.defpath})
        with mock.patch.object(bc.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"boom\n")):
            with self.assertRaisesRegex(bc.CannotCheck, "probe failed .rc 1.: boom"):
                bc.probe("head", main, [], [], {})
        bad = os.path.join(self.tmp(), "bad")
        wr(bad, b"1/0\n")
        with self.assertRaisesRegex(bc.CannotCheck, "head does not load: ZeroDivisionError"):
            bc.probe("head", bad, [], [], {})
        names = os.path.join(root, "names")
        wr(names, b"EXTRA\n\n")
        rc, text, _d = run(bc.main, ["--base", main, "--head", main, "--names", names, "--show", "NOTE"])
        self.assertEqual(rc, 0, text)
        self.assertIn("bindcheck: show NOTE: main:13 assign; main:30 assign (last)", text)
        self.assertEqual(run(bc.main, ["--base", main, "--head", main + "x"])[0], 3)
        self.assertEqual(run(bc.main, ["--base", main])[0], 3)
        with mock.patch.object(bc, "CHILD_FLAGS", ("-I", "-B")):  # -I implies -E: the env seed is ignored
            rc, text, _d = run(bc.main, ["--base", main, "--head", main])
        self.assertEqual((rc, text.strip()), (4, "bindcheck: cannot check: hash seed not fixed (base)"))
        with mock.patch.object(bc, "probe", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertEqual(run(bc.main, ["--base", main, "--head", main])[0], 4)
        with mock.patch.object(bc, "probe", return_value={"defs": ["zz"]}):
            self.assertIn("not in the inventory: zz", run(bc.main, ["--base", main, "--head", main])[1])

    def test_compare_and_show(self):
        def side(sites, holders=None):
            return types.SimpleNamespace(sites=sites, static_holders=lambda: holders or {})

        def site(kind, sha, file="main", line=1):
            return (kind, sha, file, line)

        def val(fp="x", code=False, scalar=True, holders=()):
            return {"fp": fp, "code": code, "scalar": scalar, "holders": list(holders)}

        base = side({"A": [site("assign", 1)], "B": [site("def", 1), site("def", 2, line=5)], "C": [site("assign", 1)],
                     "G": [site("assign", 1)], "S": [site("assign", 1)]}, {"S": [("default", "f", "t")]})
        head = side({"A": [site("assign", 1), site("assign", 2)], "B": [site("def", 2, line=3), site("def", 1, line=9)],
                     "C": [site("assign", 9)], "N": [site("def", 1)], "M": [site("def", 1, "part a")],
                     "S": [site("assign", 1)]}, {"S": [("default", "g", "t")]})
        names = ["A", "B", "C", "G", "M", "N", "S", "open"]
        vb = {n: val() for n in names}
        vh = dict(vb, C=val("y", code=True), open=val(scalar=False, holders=[("default", "f", "o")]))
        rb = {"values": vb, "b": ["q"], "c": [["A", "q"]]}
        rh = {"values": vh, "b": [], "c": []}
        got = bc.compare([base, head], [rb, rh], names, {"open"}, {"N", "M"})
        self.assertEqual(got, [
            "(a) A: bound 2 times, base 1",
            "(a) B: binding order changed; last binding now main:9 def, was main:5 def",
            "(a) C: binding 1 of 1 changed: head main:1 assign, base main:1 assign",
            "(e) C: code differs",
            "(a) G: gone from head",
            "(a) M: --new name not bound exactly once, in head's main",
            "(d) S: new holder default g[t]",
            "(d) S: holder gone default f[t]",
            "(d) open: new holder default f[o]",
            "(b) q: __globals__ is not the module dict (base)",
            "(c) A: q does not see the patch (base)"])
        self.assertEqual(bc.compare([base, head], [rh, rh], ["N"], set(), set()), ["(a) N: new name, not in base"])
        self.assertEqual(bc.loc(site("exec", 1, "part a", 5)), "part a:5 exec")
        self.assertEqual(bc.show([base, head], "S"), ["bindcheck: show S: main:1 assign (last)"])
        self.assertEqual(bc.show([base, head], "N"), ["bindcheck: show N (base): (not bound)",
                                                      "bindcheck: show N (head): main:1 def (last)"])


class Reach(unittest.TestCase):
    def test_every_function_reached(self):
        want = {}
        for name in ("reassemble", "move", "bindcheck"):
            path = os.path.join(TOOLS, name + ".py")
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    want[(os.path.realpath(path), n.lineno)] = f"{name}.{n.name}"
        seen = set()

        def trace(frame, event, arg):
            if event == "call":
                seen.add((os.path.realpath(frame.f_code.co_filename), frame.f_code.co_firstlineno))
            return None
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c)
                                   for c in (Reassemble, Move, Bindcheck))
        old = sys.gettrace()
        sys.settrace(trace)
        try:
            result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        finally:
            sys.settrace(old)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        missed = sorted(v for k, v in want.items() if k not in seen)
        print(f"reached {len(want) - len(missed)}/{len(want)} functions")
        self.assertEqual(missed, [])


if __name__ == "__main__":
    unittest.main()
