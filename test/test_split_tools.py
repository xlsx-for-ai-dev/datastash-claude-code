#!/usr/bin/env python3
"""XLI-750 (REFACTOR P1-04, SPLIT-TOOLS-A): the split tools tools/split/move.py, reassemble.py and bindcheck.py, run as
programs (python3 -I) on the made-up fixture of test/split_fixture.py, in temp folders only.
- move.py area cuts an exact run of lines into parts/<name>.py, leaves a `_part("<name>")` line, keeps MANIFEST in main
  order, writes a rewrite log and refuses (rc 3, nothing written) any cut that splits a statement or clashes.
- move.py copy works on a `git archive` copy of a repo's HEAD and never writes the repo.
- reassemble.py pastes the parts back byte for byte (the same layout rule as test/plugin_source.py), and --check BASE
  compares the two reassembled programs, then the main files' modes: a one-byte change or a mode change is caught.
- bindcheck.py loads base and head and compares every name's bindings (a), globals (b), patch reach (c), holders (d)
  and final values (e): a planted copy, a one-byte change, a planted rebinding and a changed binding order are caught;
  the exec-defined claude_folder is in the inventory; what it cannot check fails closed (rc 4).
- (e) ignores how the same source compiles in main vs alone in a part (PUSH_NULL, EXTENDED_ARG, NULL/method bits, jump
  deltas) but still catches a one-token change; both children hash with one fixed seed (plan Amendment 1, review 3 M1).
Exit codes: 0 ok, 1 a check failed, 3 refused, 4 cannot check. Expected values come from ops/plans/xli-750-plan.md.
Red on the base (no tools): every test but test_fixture_sanity fails its first tool assert, outside any subTest.
No network; the plugin script is never read (the agreement tests write its layout in a temp folder and read it only
through plugin_source(root=) and reassemble's output); made-up text only.
Run: python3 -m pytest -q -p no:cacheprovider test/test_split_tools.py"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source as ps  # noqa: E402
import split_fixture as fx  # noqa: E402
from split_fixture import make, moved, git_repo, tool, out  # noqa: E402

CUT = b"".join(l.encode("utf-8") for l in fx.lines()[24:54])  # program lines 25-54
TAIL_TUPLE = "(('second', 'second', 20), ('/h/.claude', False), 20, 6)"
PART_LINE = b'_part("a")\n'


def rd(path):
    with open(path, "rb") as f:
        return f.read()


def wr(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _split_nl(data):
    """data's \\n lines, each keeping its b"\\n" (a CR or U+2028 stays inside its line)."""
    parts = data.split(b"\n")
    got = [p + b"\n" for p in parts[:-1]]
    return got + ([parts[-1]] if parts[-1] else [])


def set_line(path, n, old, new):
    """Replace \\n line n (1-based) of path, which must read `old` (bytes, no terminator), with `new`."""
    ls = _split_nl(rd(path))
    assert ls[n - 1].rstrip(b"\n") == old, (path, n, ls[n - 1])
    ls[n - 1] = new + b"\n"
    wr(path, b"".join(ls))


def append(path, line):
    wr(path, rd(path) + line + b"\n")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def tree(root):
    """{relative path: (bytes or None for a folder, mode)} of everything under root."""
    got = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            got[os.path.relpath(p, root)] = (None if stat.S_ISDIR(st.st_mode) else rd(p), st.st_mode & 0o7777)
    return got


def work_tree(repo):
    return {k: v for k, v in tree(repo).items() if k != ".git" and not k.startswith(".git" + os.sep)}


def git_status(repo):
    return subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, check=True).stdout


def lines_of(p):
    return out(p).splitlines()


class Base(unittest.TestCase):
    def tmp(self):
        d = os.path.abspath(tempfile.mkdtemp(prefix="xli750-"))
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def pair(self, tmp=None):
        """base = make(TMP/base), head = moved(TMP/head): (base main, head main)."""
        tmp = tmp or self.tmp()
        base, _a = make(os.path.join(tmp, "base"))
        make(os.path.join(tmp, "head"))
        head, _p = moved(os.path.join(tmp, "head"))
        return base, head

    def part(self, main, name="a"):
        return os.path.join(os.path.dirname(main), "parts", name + ".py")

    def check(self, main, base):
        return tool("reassemble", "--script", main, "--check", base)

    def bind(self, base, head, *more):
        return tool("bindcheck", "--base", base, "--head", head, *more)

    def assertRc(self, p, rc):
        self.assertEqual(p.returncode, rc, out(p))


class Fixture(Base):
    def test_fixture_sanity(self):
        tmp = self.tmp()
        main, a = make(tmp)
        self.assertEqual(a, (25, 54))
        data = rd(main)
        self.assertEqual((data.count(b"\n"), len(data)), (62, 1044))
        self.assertEqual(os.stat(main).st_mode & 0o777, 0o755)
        p = subprocess.run([sys.executable, "-I", main], capture_output=True, cwd=tmp)
        self.assertEqual(p.returncode, 0, out(p))
        self.assertEqual(p.stdout.decode().strip(), TAIL_TUPLE)
        root = self.tmp()
        wr(os.path.join(root, "plugins", "datastash", "scripts", "datastash"), data)
        self.assertEqual(ps.plugin_source(root), data.decode("utf-8"))


class Move(Base):
    def test_area_cut_is_exact(self):
        tmp = self.tmp()
        base, _a = make(os.path.join(tmp, "base"))
        root = os.path.join(tmp, "head")
        main, _a = make(root)
        old = rd(main)
        main, p = moved(root)
        self.assertRc(p, 0)
        want = (f"move: a: lines 25-54 (30 lines, 418 bytes) -> {os.path.abspath(root)}/prog/parts/a.py; "
                "_part line at 25; MANIFEST +1")
        self.assertIn(want, p.stdout.decode().splitlines())
        self.assertEqual(rd(self.part(main)), b"".join(_split_nl(old)[24:54]))
        self.assertEqual(rd(self.part(main)), CUT)
        self.assertEqual(_split_nl(rd(main))[24], PART_LINE)
        self.assertEqual(rd(os.path.join(root, "prog", "parts", "MANIFEST")), b"a\n")
        c = self.check(main, base)
        self.assertRc(c, 0)
        self.assertIn("reassemble: identical (1044 bytes, 1 parts)", out(c))

    def test_modes(self):
        root = self.tmp()
        make(root)
        main, _p = moved(root)
        self.assertEqual(os.stat(main).st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(self.part(main)).st_mode & 0o777, 0o644)

    def refuse(self, s, e, name="a", decorated=False, prep=None, log=None):
        root = self.tmp()
        main, _a = make(root, decorated=decorated)
        if prep:
            prep(root, main)
        before = tree(root)
        p = tool("move", "area", "--script", main, "--start", s, "--end", e, "--name", name,
                 "--log", log(root) if log else os.path.join(root, "log.json"), cwd=root)
        self.assertRc(p, 3)
        self.assertIn("move: refused:", out(p))
        self.assertEqual(tree(root), before)

    def test_refusals(self):
        root = self.tmp()
        main, (s, e) = make(root)
        p = tool("move", "area", "--script", main, "--start", s, "--end", e, "--name", "a",
                 "--log", os.path.join(root, "log.json"), cwd=root)
        self.assertRc(p, 0)
        parts = lambda root: os.path.join(root, "prog", "parts")  # noqa: E731
        cases = [
            ("splits def wait (43-44)", dict(s=25, e=43)),
            ("starts on Box's method line", dict(s=52, e=54)),
            ("starts under the decorator", dict(s=44, e=55, decorated=True)),
            ("past the last line", dict(s=25, e=63)),
            ("start after end", dict(s=30, e=29)),
            ("line 1", dict(s=1, e=1)),
            ("bad name", dict(s=25, e=54, name="A-1")),
            ("part file exists", dict(s=25, e=54, prep=lambda r, m: wr(os.path.join(parts(r), "a.py"), b"x = 1\n"))),
            ("name in MANIFEST", dict(s=25, e=54, prep=lambda r, m: wr(os.path.join(parts(r), "MANIFEST"), b"a\n"))),
            ("_part line exists", dict(s=25, e=54, prep=lambda r, m: append(m, b'_part("a")'))),
            ("log inside the folder", dict(s=25, e=54, log=lambda r: os.path.join(r, "prog", "log.json"))),
        ]
        self.assertEqual(len(cases), 11)
        for label, kw in cases:
            with self.subTest(label):
                self.refuse(**kw)

    def test_second_move_manifest_order(self):
        tmp = self.tmp()
        base, _a = make(os.path.join(tmp, "base"))
        root = os.path.join(tmp, "head")
        make(root)
        main, _p = moved(root)
        for s, e, name in ((28, 29, "b"), (21, 22, "c")):
            p = tool("move", "area", "--script", main, "--start", s, "--end", e, "--name", name,
                     "--log", os.path.join(root, f"log-{name}.json"), cwd=root)
            self.assertRc(p, 0)
        self.assertEqual(rd(os.path.join(root, "prog", "parts", "MANIFEST")), b"c\na\nb\n")
        c = self.check(main, base)
        self.assertRc(c, 0)
        self.assertIn("reassemble: identical (1044 bytes, 3 parts)", out(c))

    def test_bytes_kept(self):
        tmp = self.tmp()
        base, _a = make(os.path.join(tmp, "base"), crlf=True)
        root = os.path.join(tmp, "head")
        _m, a = make(root, crlf=True)
        self.assertEqual(a, (26, 55))
        main, p = moved(root)
        self.assertRc(p, 0)
        part = rd(self.part(main))
        self.assertIn(b"TIMEOUT = 20\r\n", part)
        self.assertEqual(_split_nl(part)[0], b"# area A start\n")
        self.assertEqual(_split_nl(rd(main))[25], PART_LINE)
        c = self.check(main, base)
        self.assertRc(c, 0)
        self.assertIn("reassemble: identical", out(c))

    def test_rewrite_log(self):
        root = self.tmp()
        make(root)
        main, _p = moved(root)
        with open(os.path.join(root, "log.json"), encoding="utf-8") as f:
            log = json.load(f)
        changes = log["changes"]
        self.assertEqual([c["path"] for c in changes], ["main", "parts/MANIFEST", "parts/a.py"])
        by = {c["path"]: c for c in changes}
        part = rd(self.part(main))
        self.assertEqual(by["main"]["sha256_after"], sha(rd(main)))
        self.assertEqual(by["parts/a.py"]["sha256_after"], sha(part))
        self.assertIsNone(by["parts/a.py"]["sha256_before"])
        self.assertIsNone(by["parts/MANIFEST"]["sha256_before"])
        self.assertEqual(log["outside"], [])
        self.assertEqual(log["cut_sha256"], sha(part))
        self.assertEqual(log["cut_lines"], 30)
        self.assertEqual(log["cut_bytes"], 418)


class Copy(Base):
    def copy(self, loader=True, premove=False, s=None, e=None, name="a"):
        tmp = self.tmp()
        repo = os.path.join(tmp, "repo")
        _m, a = make(repo, loader=loader)
        if premove:
            moved(repo)
        git_repo(repo)
        files = work_tree(repo)
        s, e = (s, e) if s else a
        p = tool("move", "copy", "--repo", repo, "--script", "prog/main", "--start", s, "--end", e, "--name", name,
                 "--into", os.path.join(tmp, "copy"), cwd=tmp)
        return tmp, repo, files, p

    def assertRepoUnchanged(self, repo, files):
        self.assertEqual(work_tree(repo), files)
        self.assertEqual(git_status(repo), b"")

    def test_copy_mode(self):
        tmp, repo, files, p = self.copy()
        self.assertRc(p, 0)
        got = out(p)
        for want in ("move: copy at", "reassemble: identical (1044 bytes, 1 parts)", "bindcheck: ok:", "1 parts"):
            self.assertIn(want, got)
        self.assertRepoUnchanged(repo, files)
        self.assertTrue(os.path.isfile(os.path.join(tmp, "copy", "head", "prog", "parts", "a.py")))

    def test_copy_mode_without_loader(self):
        tmp, repo, files, p = self.copy(loader=False)
        self.assertRc(p, 4)
        got = out(p)
        self.assertIn("head does not load: NameError", got)
        self.assertIn("_part", got)
        self.assertRepoUnchanged(repo, files)

    def test_copy_mode_second_part(self):
        tmp, repo, files, p = self.copy(premove=True, s=28, e=29, name="b")
        self.assertRc(p, 0)
        got = out(p)
        for want in ("move: b: lines 28-29 (2 lines, 83 bytes)", "reassemble: identical (1044 bytes, 2 parts)",
                     "bindcheck: ok:", "2 parts"):
            self.assertIn(want, got)
        self.assertRepoUnchanged(repo, files)


class Reassemble(Base):
    def test_reassemble_no_manifest(self):
        root = self.tmp()
        main, _a = make(root)
        p = tool("reassemble", "--script", main)
        self.assertRc(p, 0)
        self.assertEqual(p.stdout, rd(main))

    def test_reassemble_after_move(self):
        base, head = self.pair()
        c = self.check(head, base)
        self.assertRc(c, 0)
        self.assertIn("reassemble: identical (1044 bytes, 1 parts)", out(c))

    def test_one_byte_change(self):
        base, head = self.pair()
        self.assertRc(self.check(head, base), 0)
        cases = [
            ("a.py line 12", lambda h: set_line(self.part(h), 12, b'    return "second"', b'    return "secone"'), 36),
            ("main line 13", lambda h: set_line(h, 13, b'NOTE = "first"', b'NOTE = "firsT"'), 13),
        ]
        for label, plant, line in cases:
            with self.subTest(label):
                base, head = self.pair()
                plant(head)
                c = self.check(head, base)
                self.assertRc(c, 1)
                self.assertIn(f"reassemble: differs at line {line}", out(c))

    def test_mode_change(self):
        base, head = self.pair()
        os.chmod(head, 0o644)
        c = self.check(head, base)
        self.assertRc(c, 1)
        self.assertIn("reassemble: mode differs: base 755 head 644", out(c))

    def test_check_base_with_parts(self):
        def two(tmp):
            make(os.path.join(tmp, "base"))
            base, _p = moved(os.path.join(tmp, "base"))
            make(os.path.join(tmp, "head"))
            head, _p = moved(os.path.join(tmp, "head"))
            p = tool("move", "area", "--script", head, "--start", 28, "--end", 29, "--name", "b",
                     "--log", os.path.join(tmp, "head", "log-b.json"))
            self.assertRc(p, 0)
            return base, head

        base, head = two(self.tmp())
        c = self.check(head, base)
        self.assertRc(c, 0)
        self.assertIn("reassemble: identical (1044 bytes, 2 parts)", out(c))
        with self.subTest("one byte in b.py"):
            base, head = two(self.tmp())
            b = self.part(head, "b")
            self.assertIn(b"uses_note()", rd(b))
            wr(b, rd(b).replace(b"uses_note()", b"uses_notf()"))
            c = self.check(head, base)
            self.assertRc(c, 1)
            self.assertIn("reassemble: differs at line 58", out(c))
        with self.subTest("base layout error"):
            base, head = two(self.tmp())
            append(os.path.join(os.path.dirname(base), "parts", "MANIFEST"), b"zz")
            c = self.check(head, base)
            self.assertRc(c, 3)
            self.assertIn("reassemble: layout: base:", out(c))


class AgreesWithPluginSource(Base):
    """reassemble's stdout, decoded, equals plugin_source(root) on the plugin layout; the layout errors agree."""
    def layout(self, main_lines, parts=(), manifest=None):
        root = self.tmp()
        scripts = os.path.join(root, "plugins", "datastash", "scripts")
        wr(os.path.join(scripts, "datastash"), b"".join(main_lines))
        for name, data in parts:
            wr(os.path.join(scripts, "parts", name + ".py"), data)
        if manifest is not None:
            wr(os.path.join(scripts, "parts", "MANIFEST"), manifest)
        return root, os.path.join(scripts, "datastash")

    def one_part(self, part_line=PART_LINE, above=()):
        ls = [l.encode("utf-8") for l in fx.lines()]
        return self.layout(ls[:24] + list(above) + [part_line] + ls[54:], [("a", CUT)], b"a\n")

    def agrees(self, root, main):
        p = tool("reassemble", "--script", main)
        self.assertRc(p, 0)
        self.assertEqual(p.stdout.decode("utf-8"), ps.plugin_source(root))
        return p

    def test_agrees_with_plugin_source(self):
        ls = [l.encode("utf-8") for l in fx.lines()]
        root, main = self.layout(ls)
        self.agrees(root, main)
        tail = b"".join(ls[56:58])
        cases = [
            ("1 part", lambda: self.one_part()),
            ("2 parts", lambda: self.layout(ls[:24] + [PART_LINE] + ls[54:56] + [b'_part("b")\n'] + ls[58:],
                                            [("a", CUT), ("b", tail)], b"a\nb\n")),
            ("U+2028 above a _part line", lambda: self.one_part(above=['SEP = "x y"\n'.encode("utf-8")])),
            ("indented _part line", lambda: self.one_part(part_line=b'  _part("a")  \n')),
        ]
        for label, build in cases:
            with self.subTest(label):
                root, main = build()
                self.agrees(root, main)

    def test_layout_errors_agree(self):
        root, main = self.one_part()
        self.agrees(root, main)
        ls = [l.encode("utf-8") for l in fx.lines()]
        main_a = ls[:24] + [PART_LINE] + ls[54:]
        cases = [
            ("bad MANIFEST name", lambda: self.layout(main_a, [("a", CUT)], b"a\na.b\n")),
            ("name listed twice", lambda: self.layout(main_a, [("a", CUT)], b"a\na\n")),
            ("_part line twice", lambda: self.layout(main_a + [PART_LINE], [("a", CUT)], b"a\n")),
            ("_part line not in MANIFEST", lambda: self.layout(main_a + [b'_part("b")\n'], [("a", CUT), ("b", b"")],
                                                               b"a\n")),
            ("listed name with no _part line", lambda: self.layout(main_a, [("a", CUT), ("b", b"")], b"a\nb\n")),
            ("listed part file missing", lambda: self.layout(main_a, [], b"a\n")),
        ]
        for label, build in cases:
            with self.subTest(label):
                root, main = build()
                p = tool("reassemble", "--script", main)
                self.assertRc(p, 3)
                self.assertIn("reassemble: layout:", out(p))
                with self.assertRaises(ps.PluginSourceError):
                    ps.plugin_source(root)


class Bindcheck(Base):
    def ok(self, base, head, *more):
        p = self.bind(base, head, *more)
        self.assertRc(p, 0)
        self.assertIn("bindcheck: ok:", out(p))
        return p

    def planted(self, plant, rc, *wants, more=()):
        base, head = self.pair()
        plant(head)
        p = self.bind(base, head, *more)
        self.assertRc(p, rc)
        for want in wants:
            self.assertIn(want, out(p))
        return p

    def test_bindcheck_clean_move(self):
        base, head = self.pair()
        p = self.ok(base, head)
        self.assertIn("1 parts", out(p))

    def test_planted_copy(self):
        self.ok(*self.pair())
        cases = [
            ("default holds uses_note", 15, b"def read_rows(t=TIMEOUT):", b"def read_rows(t=TIMEOUT, _u=uses_note):",
             "bindcheck: (d) uses_note: new holder"),
            ("default holds TIMEOUT", 19, b"def wait(n):", b"def wait(n, t=TIMEOUT):", "bindcheck: (d) TIMEOUT: new holder"),
            ("default holds open", 23, b"def reads_builtins():", b"def reads_builtins(_o=open):",
             "bindcheck: (d) open: new holder"),
        ]
        for label, n, old, new, want in cases:
            with self.subTest(label):
                self.planted(lambda h: set_line(self.part(h), n, old, new), 1, want)

    def test_one_byte_change_bindcheck(self):
        base, head = self.pair()
        set_line(self.part(head), 12, b'    return "second"', b'    return "secone"')
        p = self.bind(base, head)
        self.assertRc(p, 1)
        self.assertIn("bindcheck: (a) _today: binding 2 of 2 changed: head part a:11 def, base main:35 def", out(p))
        self.assertIn("bindcheck: (e) _today: code differs", out(p))

    def test_planted_rebinding(self):
        self.ok(*self.pair())
        cases = [
            ("NOTE bound a third time", b'NOTE = "third"', "bindcheck: (a) NOTE: bound 3 times, base 2"),
            ("open bound", b"open = open", "bindcheck: (a) open: bound 1 times, base 0"),
        ]
        for label, line, want in cases:
            with self.subTest(label):
                self.planted(lambda h: append(self.part(h), line), 1, want)

    def test_last_binding_wins(self):
        base, head = self.pair()
        ls = _split_nl(rd(head))
        self.assertEqual(ls[24], PART_LINE)
        del ls[24]
        ls.insert(9, PART_LINE)
        wr(head, b"".join(ls))
        self.assertEqual(_split_nl(rd(head))[13], b'NOTE = "first"\n')
        p = self.bind(base, head)
        self.assertRc(p, 1)
        got = lines_of(p)
        for name in ("NOTE", "_today", "TIMEOUT"):
            self.assertTrue(any(l.startswith(f"bindcheck: (a) {name}: binding order changed") for l in got), (name, got))
        self.assertIn("bindcheck: (a) NOTE: binding order changed; last binding now main:14 assign, was main:30 assign", got)

    def test_exec_defined_name(self):
        base, head = self.pair()
        p = self.ok(base, head, "--show", "claude_folder")
        self.assertIn("bindcheck: show claude_folder (base): main:29 exec (last)", out(p))
        self.assertIn("bindcheck: show claude_folder (head): part a:5 exec (last)", out(p))
        cases = [
            ("exec with globals", lambda h: set_line(self.part(h), 5, b"exec(CLAUDE_FOLDER_SRC)",
                                                     b"exec(CLAUDE_FOLDER_SRC, globals())"),
             "unresolved exec at part a:5"),
            ("bound through globals()", lambda h: append(self.part(h), b'globals()["sneaky"] = lambda: 1'),
             "not in the inventory: sneaky"),
        ]
        for label, plant, want in cases:
            with self.subTest(label):
                self.planted(plant, 4, want)

    def test_wrong_loader(self):
        base, head = self.pair()
        set_line(head, 9,
                 b'    exec(importlib.machinery.SourceFileLoader("_part_" + name, path).get_code("_part_" + name), globals())',
                 b'    ns = dict(globals())\n'
                 b'    exec(importlib.machinery.SourceFileLoader("_part_" + name, path).get_code("_part_" + name), ns)\n'
                 b'    globals().update(ns)')
        p = self.bind(base, head)
        self.assertRc(p, 1)
        self.assertIn("bindcheck: (b) read_rows:", out(p))
        self.assertIn("bindcheck: (c) NOTE:", out(p))

    def test_new_name_flag(self):
        tmp = self.tmp()
        base, _a = make(os.path.join(tmp, "base"), loader=False)
        make(os.path.join(tmp, "head"))
        head, _p = moved(os.path.join(tmp, "head"))
        p = self.bind(base, head)
        self.assertRc(p, 1)
        problems = [l for l in lines_of(p) if l.startswith("bindcheck: (")]
        self.assertEqual(problems, ["bindcheck: (a) _part: new name, not in base"])
        self.ok(base, head, "--new", "_part")

    def test_load_failure(self):
        base, head = self.pair()
        ls = _split_nl(rd(head))
        at = ls.index(b"def tail():\n")
        ls.insert(at, b"1/0\n")
        wr(head, b"".join(ls))
        p = self.bind(base, head)
        self.assertRc(p, 4)
        self.assertIn("head does not load: ZeroDivisionError", out(p))

    def test_paths_masked(self):
        def sides():
            tmp = self.tmp()
            base, _a = make(os.path.join(tmp, "p", "base"))
            make(os.path.join(tmp, "q", "head"))
            head, _p = moved(os.path.join(tmp, "q", "head"))
            return base, head

        self.ok(*sides())
        with self.subTest("HERE one folder up"):
            base, head = sides()
            set_line(head, 12, b"HERE = os.path.dirname(os.path.realpath(__file__))",
                     b"HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))")
            p = self.bind(base, head)
            self.assertRc(p, 1)
            self.assertIn("bindcheck: (e) HERE: value differs", out(p))
            self.assertIn("bindcheck: (a) HERE: binding 1 of 1 changed: head main:12 assign, base main:12 assign", out(p))

    def no_e_line(self, p):
        self.assertEqual([l for l in lines_of(p) if l.startswith("bindcheck: (e)")], [], out(p))

    def test_compile_context_ignored(self):
        """Amendment 1, (e) code rule: the same source compiled in main and alone in a part (NULL/method bits,
        PUSH_NULL, EXTENDED_ARG, jump deltas) is not a change; a one-token change still is."""
        def sides(**kw):
            tmp = self.tmp()
            base, _a = make(os.path.join(tmp, "base"), **kw)
            make(os.path.join(tmp, "head"), **kw)
            head, _p = moved(os.path.join(tmp, "head"))
            return base, head

        base, head = sides(methods=True)
        p = self.ok(base, head)
        self.assertIn("1 parts", out(p))
        self.no_e_line(p)
        self.assertEqual(fx.area(base), (25, 61))
        # Review 3 M1: big's `if x:` jump spans 31 dropped PUSH_NULLs; its EXTENDED_ARG is 2 in main, 1 in the part.
        p = self.ok(*sides(longjump=True))
        self.no_e_line(p)
        cases = [
            ("cwd: getcwd -> getcwdb", 32, b"    return os.getcwd()", b"    return os.getcwdb()", "cwd", 31, 55),
            ("cwd_local: > -> <", 36, b"    return os.getcwd() if n > 0 else None",
             b"    return os.getcwd() if n < 0 else None", "cwd_local", 34, 58),
        ]
        for label, n, old, new, name, at_h, at_b in cases:
            with self.subTest(label):
                base, head = sides(methods=True)
                set_line(self.part(head), n, old, new)
                p = self.bind(base, head)
                self.assertRc(p, 1)
                self.assertIn(f"bindcheck: (e) {name}: code differs", out(p))
                self.assertIn(f"bindcheck: (a) {name}: binding 1 of 1 changed: head part a:{at_h} def, base main:{at_b} def",
                              out(p))
                self.assertIn("bindcheck: FAIL: 2 problems", out(p))

    def test_hash_seed_fixed(self):
        """Amendment 1, child loads: a set's order is the same in both children (hash seed fixed), 5 runs."""
        base, head = self.pair()
        order = b'ORDER = list({"alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta"})'
        append(base, order)
        append(head, order)
        self.assertEqual((_split_nl(rd(base))[62], _split_nl(rd(head))[33]), (order + b"\n", order + b"\n"))
        for _run in range(5):
            p = self.ok(base, head)
            self.assertNotIn("(e) ORDER", out(p))


if __name__ == "__main__":
    unittest.main()
