#!/usr/bin/env python3
"""XLI-751 builder unit tests (owner item 15): the functions of tools/split/keyscan.py, crosscheck.py and answers.py
with their own logic, run in this process (imported by path from tools/split) on made-up text in temp folders, and
hooktime.sh's --stats and refusals as a program (its python lives inside the shell file).
- keyscan: the KEY_FUNC_RE reader (plain list, implicit concatenation, refusal shapes), the union with the floor, the
  rule regexes on single lines, comment skipping, hit order and de-duplication, the baseline reader, area counting
  (lines, not hits), the areas TSV reader and the load order of the cannot-check reasons.
- crosscheck: names_bound on def/class/assign/import/try/if, the static-edge builder (a name the same statement binds
  is no edge), the TSV readers, the trace-hash reader, a row both static and mapped counts as static.
- answers: the home-base finder, the stdin rewrite (both path forms), the case home, mask and compare on in-memory
  records, the records reader, run_case on a tiny made-up program (the typed transcript line, the fixed launcher with
  none written) and settle stopping a process left in its own home by PID.
test/test_split_tools_b.py runs the same tools as programs on the plan's fixtures. No network; the plugin script is
never read (fixture programs here are not named like it); made-up text only. Temp folders stay in the temp folder.
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_split_units_b.py"""
import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "split")
sys.dont_write_bytecode = True
sys.path.insert(0, TOOLS)
import keyscan as ks  # noqa: E402
import crosscheck as xc  # noqa: E402
import answers as an  # noqa: E402

READER = "read" + "_key"  # a floor key-reader name, spelled in two pieces here


def wr(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)


def tmp():
    return os.path.abspath(tempfile.mkdtemp(prefix="xli751u-"))


def run(fn, *args):
    """(rc, stdout) of fn(*args); an argparse exit gives its code."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = fn(*args)
        except SystemExit as e:
            rc = e.code
    return rc, out.getvalue()


def tree(src):
    return ast.parse(src)


PROGRAM = ("import re\n"
           'KEY_FUNC_RE = re.compile(r"\\b(?:' + READER + '|extra_reader"\n'
           '                         r"|other_reader)\\b")\n'
           "\n"
           "def tally(rows):\n"
           "    return len(rows)\n")
BASELINE = {"_about": "made up", "P1": {"_reg": 1, "old_name": 0}, "P2": {"gone_name": 0}}


def layout(top, program=PROGRAM, parts=None, baseline=BASELINE):
    """A program at top/s/main.py (parts beside it) and a baseline file; returns (main, baseline path)."""
    main = os.path.join(top, "s", "main.py")
    wr(main, program)
    if parts is not None:
        wr(os.path.join(top, "s", "parts", "MANIFEST"), "".join(n + "\n" for n in parts))
        for n, t in parts.items():
            wr(os.path.join(top, "s", "parts", n + ".py"), t)
    bl = os.path.join(top, "baseline.json")
    if baseline is not None:
        wr(bl, json.dumps(baseline) if isinstance(baseline, dict) else baseline)
    return main, bl


class KeyFuncNames(unittest.TestCase):
    def test_plain_list_across_implicit_concatenation(self):
        self.assertEqual(ks.key_func_names(tree(PROGRAM)), [READER, "extra_reader", "other_reader"])

    def test_flags_argument_allowed(self):
        src = 'import re\nKEY_FUNC_RE = re.compile(r"\\b(?:a1|b_2)\\b", re.M)\n'
        self.assertEqual(ks.key_func_names(tree(src)), ["a1", "b_2"])

    def test_not_found(self):
        for src in ("PAT = 1\n", "def f():\n    KEY_FUNC_RE = 1\n", "x = 1\n"):
            with self.assertRaises(ks.CannotCheck) as c:
                ks.key_func_names(tree(src))
            self.assertEqual(str(c.exception), "KEY_FUNC_RE not found in the program")

    def test_not_a_plain_name_list(self):
        for src in ('import re\nKEY_FUNC_RE = re.compile(r"' + READER + '")\n',
                    'import re\nKEY_FUNC_RE = re.compile(r"\\b(?:a||b)\\b")\n',
                    'import re\nKEY_FUNC_RE = re.compile(r"\\b(?:a|b.c)\\b")\n',
                    'import re\nKEY_FUNC_RE = re.compile(r"\\b(?:a|b)\\b|x")\n',
                    'KEY_FUNC_RE = compile_it(r"\\b(?:a|b)\\b")\n',
                    'import re\nKEY_FUNC_RE = re.compile(NAMES)\n',
                    'import re\nKEY_FUNC_RE = re.compile(b"\\\\b(?:a|b)\\\\b")\n',
                    "KEY_FUNC_RE = None\n"):
            with self.assertRaises(ks.CannotCheck, msg=src) as c:
                ks.key_func_names(tree(src))
            self.assertEqual(str(c.exception), "KEY_FUNC_RE is not a plain name list")


class Rules(unittest.TestCase):
    def rules(self, names=("extra_reader",), ratchet=("old_name", "_reg")):
        return ks.rules_for(names, ratchet)

    def test_k1_unites_floor_and_program_names(self):
        r = self.rules()["K1"]
        self.assertEqual(r.findall("x = typed_proof(1)"), ["typed_proof"])
        self.assertEqual(r.findall("x = extra_reader(1)"), ["extra_reader"])
        self.assertEqual(r.findall("x = unknown_reader(1)"), [])
        self.assertEqual(len(ks.FLOOR), 16)

    def test_k1_fixed_shapes_and_header(self):
        r = self.rules()["K1"]
        self.assertEqual(r.findall('h = {"Authorization": "Bearer X"}'), ["Authorization", "Bearer"])
        self.assertEqual(r.findall('a = ["token", "--header"]'), ["--header"])
        self.assertEqual(r.findall("KEY_A TOKEN_B _key_c proof_file_deny token_tool_deny"),
                         ["KEY_A", "TOKEN_B", "_key_c", "proof_file_deny", "token_tool_deny"])
        self.assertEqual(r.findall("MYKEY_A my_key_c key_A token_B monkey_key"), [])

    def test_k2_names(self):
        r = self.rules()["K2"]
        self.assertEqual(r.findall("api_key Jira XFA_API_KEY DATASTASH_FLEET_KEY LINEAR_API_KEY"),
                         ["api_key", "Jira", "XFA_API_KEY", "DATASTASH_FLEET_KEY", "LINEAR_API_KEY"])
        self.assertEqual(r.findall("my_api_key Jiras jira"), [])

    def test_r_escapes_and_bounds(self):
        r = ks.rules_for((), ("a.b", "_reg"))["R"]
        self.assertEqual(r.findall("a.b axb _reg _regs"), ["a.b", "_reg"])

    def test_hits_skip_comments_order_and_dedup(self):
        rules = self.rules()
        lines = ["# extra_reader here", "    # " + READER, "x = 'old_name' + old_name + KEY_Z + api_key",
                 '"""extra_reader in a docstring"""', ""]
        self.assertEqual(ks.hits(lines, rules, 10), [
            (12, "K1", "KEY_Z"), (12, "K2", "api_key"), (12, "R", "old_name"), (13, "K1", "extra_reader")])

    def test_hits_sort_text_plainly(self):
        rules = self.rules(names=("zeta", "Alpha", "_mid"))
        self.assertEqual([h[2] for h in ks.hits(["zeta _mid Alpha"], rules)], ["Alpha", "_mid", "zeta"])

    def test_text_lines(self):
        self.assertEqual(ks.text_lines(b"a\nb\r\nc"), ["a", "b\r", "c"])
        self.assertEqual(ks.text_lines(b""), [])
        with self.assertRaises(UnicodeDecodeError):
            ks.text_lines(b"\xff\n")


class Baseline(unittest.TestCase):
    def path(self, data):
        p = os.path.join(tmp(), "b.json")
        wr(p, data)
        return p

    def test_names_of_every_part(self):
        self.assertEqual(ks.baseline_names(self.path(json.dumps(BASELINE))), {"_reg", "old_name", "gone_name"})

    def test_fails_closed(self):
        cases = {"missing": (os.path.join(tmp(), "none.json"), "baseline: FileNotFoundError"),
                 "not json": (self.path("{"), "baseline: JSONDecodeError"),
                 "list": (self.path("[]"), "baseline: TypeError"),
                 "part not object": (self.path('{"P": [1]}'), "baseline: TypeError"),
                 "no names": (self.path('{"_about": "x", "P": {}}'), "baseline has no names"),
                 "not utf-8": (self.path(b'{"P": {"\xff": 1}}'), "baseline: UnicodeDecodeError")}
        for what, (p, want) in cases.items():
            with self.assertRaises(ks.CannotCheck, msg=what) as c:
                ks.baseline_names(p)
            self.assertEqual(str(c.exception), want, what)


class Load(unittest.TestCase):
    def test_load_reads_parts_and_program(self):
        prog = PROGRAM.replace("def tally(rows):\n    return len(rows)\n", '_part("p1")\n')
        main, bl = layout(tmp(), prog, parts={"p1": "def tally(rows):\n    return old_name\n"})
        m, parts, names, whole, rules = ks.load(main, bl)
        self.assertEqual(names, ["p1"])
        self.assertEqual(parts["p1"], ["def tally(rows):", "    return old_name"])
        self.assertEqual(m[-1], '_part("p1")')
        self.assertEqual(whole[-1], "    return old_name")
        self.assertEqual(rules["K1"].findall("other_reader"), ["other_reader"])

    def test_load_order(self):
        prog = PROGRAM.replace("def tally(rows):\n    return len(rows)\n", '_part("p1")\n')
        bad_main = prog.encode() + b"x = '\xff'\n"
        cases = [
            ("part before main", layout(tmp(), bad_main, parts={"p1": b"x = '\xff'\n"}), "parts/p1.py is not utf-8"),
            ("main", layout(tmp(), bad_main, parts={"p1": "x = 1\n"}), "main is not utf-8"),
            ("parse", layout(tmp(), PROGRAM + "def (\n"), "program does not parse: line 7"),
            ("pattern before baseline", layout(tmp(), "x = 1\n", baseline=None), "KEY_FUNC_RE not found in the program"),
            ("layout", layout(tmp(), prog, parts={}), "layout: main:5: _part('p1') is not listed in MANIFEST"),
        ]
        for what, (main, bl), want in cases:
            with self.assertRaises(ks.CannotCheck, msg=what) as c:
                ks.load(main, bl)
            self.assertEqual(str(c.exception), want, what)


class Areas(unittest.TestCase):
    def test_read_areas(self):
        p = os.path.join(tmp(), "a.tsv")
        wr(p, "title\tk\tend\tstart\nx\t0\t3\t1\n\ny\t1\t6\t4\n")
        self.assertEqual(ks.read_areas(p, 6), [("0", 1, 3), ("1", 4, 6)])
        for body, last, want in (("k\tstart\n0\t1\n", 6, "--areas has no k/start/end columns"),
                                 ("k\tstart\tend\n0\t1\t7\n", 6, "--areas row 1: lines 1-7 are not in the program (1-6)"),
                                 ("k\tstart\tend\n0\t3\t2\n", 6, "--areas row 1: lines 3-2 are not in the program (1-6)"),
                                 ("k\tstart\tend\n0\tx\t2\n", 6, "--areas row 1 has no k/start/end values")):
            wr(p, body)
            with self.assertRaises(ks.CannotCheck) as c:
                ks.read_areas(p, last)
            self.assertEqual(str(c.exception), want)

    def test_area_counts_lines_not_hits(self):
        top = tmp()
        main, bl = layout(top, PROGRAM + "y = old_name + gone_name + api_key + api_key\n")
        areas = os.path.join(top, "a.tsv")
        wr(areas, "k\tstart\tend\nA\t1\t3\nB\t4\t6\nC\t7\t7\n")
        rc, out = run(ks.main, ["scan", "--script", main, "--baseline", bl, "--areas", areas])
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "keyscan: area A lines 1-3: K1 2 K2 0 R 0\nkeyscan: area B lines 4-6: K1 0 K2 0 R 0\n"
                              "keyscan: area C lines 7-7: K1 0 K2 1 R 1\nkeyscan: 3 areas, 1 with 0 hits (3 lines): B\n")

    def test_scan_refuses_missing_named_files(self):
        top = tmp()
        main, bl = layout(top)
        for args in (["--script", os.path.join(top, "none"), "--baseline", bl, "--lines", "1-2"],
                     ["--script", main, "--baseline", os.path.join(top, "none"), "--lines", "1-2"],
                     ["--script", main, "--baseline", bl, "--areas", os.path.join(top, "none")]):
            rc, out = run(ks.main, ["scan"] + args)
            self.assertEqual(rc, 3, out)
            self.assertTrue(out.startswith("keyscan: refused: no such file: " + top), out)

    def test_lines_shapes_refused(self):
        main, bl = layout(tmp())
        for lines in ("2", "3-2", "1-7", "a-b", "0-0", " 1-2"):
            rc, out = run(ks.main, ["scan", "--script", main, "--baseline", bl, "--lines", lines])
            self.assertEqual(rc, 3, lines)
            self.assertEqual(out, "keyscan: refused: --lines must be S-E with 1 <= S <= E <= 6\n", lines)

    def test_usage_errors_are_refusals(self):
        for argv in ([], ["scan", "--script", "x", "--baseline", "y"], ["guard"], ["nosuch"]):
            rc, out = run(ks.main, argv)
            self.assertEqual(rc, 3, argv)
            self.assertTrue(out.startswith("keyscan: refused:"), out)

    def test_guard_refuses_a_root_without_script(self):
        top = tmp()
        rc, out = run(ks.main, ["guard", "--root", top])
        self.assertEqual((rc, out), (3, f"keyscan: refused: no plugin script under {top}\n"))


class NamesBound(unittest.TestCase):
    def bound(self, src):
        return xc.names_bound(tree(src).body[0])

    def test_shapes(self):
        self.assertEqual(self.bound("def f(a):\n    b = 1\n"), ["f"])
        self.assertEqual(self.bound("async def g():\n    pass\n"), ["g"])
        self.assertEqual(self.bound("class C(B):\n    x = 1\n"), ["C"])
        self.assertEqual(self.bound("a, (b, c) = d = 1, (2, 3)\n"), ["a", "b", "c", "d"])
        self.assertEqual(self.bound("a.b = c[d] = 1\n"), ["a", "c", "d"])
        self.assertEqual(self.bound("n: int = 1\n"), ["n"])
        self.assertEqual(self.bound("n += 1\n"), ["n"])
        self.assertEqual(self.bound("import os.path, json as j\n"), ["os", "j"])
        self.assertEqual(self.bound("from x import y, z as w\n"), ["y", "w"])
        self.assertEqual(self.bound("try:\n    import fast as f\nexcept ImportError:\n    f = None\n"
                                    "    def g():\n        pass\n"), ["f", "f", "g"])
        self.assertEqual(self.bound("if X:\n    A = 1\nelse:\n    class K:\n        pass\n"), ["A"])
        self.assertEqual(self.bound("print(1)\n"), [])

    def test_loads(self):
        self.assertEqual(xc.loads(tree("a = b(c.d, e=f)\n").body[0]), {"b", "c", "f"})


class StaticMap(unittest.TestCase):
    def test_edges(self):
        src = ("import os\n"
               "def helper(x):\n    return os.sep + x\n"
               "def cmd(args):\n    return helper(args)\n"
               "def table():\n    return {'c': cmd}\n"
               "a = b = 1\n"
               "c = a + c_undefined\n"
               "def rec():\n    return rec()\n")
        top, edges = xc.static_map(tree(src))
        self.assertEqual(top, {"os", "helper", "cmd", "table", "a", "b", "c", "rec"})
        self.assertEqual(edges["helper"], {"os"})
        self.assertEqual(edges["cmd"], {"helper"})
        self.assertEqual(edges["table"], {"cmd"})
        self.assertEqual(edges["a"], set())
        self.assertEqual(edges["c"], {"a"})
        self.assertEqual(edges["rec"], set())
        self.assertNotIn("helper", edges["table"])


class Tsv(unittest.TestCase):
    def test_read_tsv(self):
        p = os.path.join(tmp(), "c.tsv")
        wr(p, "x\tcallee\tcaller\n1\tb\ta\n\n2\td\tc\r\n")
        self.assertEqual(xc.read_tsv(p, ("caller", "callee"), "--calls"),
                         [(1, {"caller": "a", "callee": "b"}), (3, {"caller": "c", "callee": "d"})])
        wr(p, "caller\tto\n")
        with self.assertRaises(xc.CannotCheck) as c:
            xc.read_tsv(p, ("caller", "callee"), "--calls")
        self.assertEqual(str(c.exception), "--calls has no caller/callee columns")
        wr(p, "caller\tcallee\tsource\na\tb\n")
        with self.assertRaises(xc.CannotCheck) as c:
            xc.read_tsv(p, ("caller", "callee", "source"), "--map-edges")
        self.assertEqual(str(c.exception), "--map-edges row 1 has too few columns")

    def test_traced_sha(self):
        p = os.path.join(tmp(), "h.txt")
        wr(p, "AA  w/scripts/cli/datastash\nBB *w/plugins/datastash/scripts/datastash\nCC  x/scripts/datastash\n")
        self.assertEqual(xc.traced_sha(p), "bb")
        wr(p, "AA  w/scripts/datastash.bak\n\n")
        with self.assertRaises(xc.CannotCheck) as c:
            xc.traced_sha(p)
        self.assertEqual(str(c.exception), "--trace-hash names no scripts/datastash")


class CrosscheckRuns(unittest.TestCase):
    def files(self, program, calls, edges=None):
        top = tmp()
        main = os.path.join(top, "s", "main.py")
        wr(main, program)
        cp = os.path.join(top, "calls.tsv")
        wr(cp, calls)
        args = ["--script", main, "--calls", cp]
        if edges is not None:
            wr(os.path.join(top, "e.tsv"), edges)
            args += ["--map-edges", os.path.join(top, "e.tsv")]
        return args

    def test_static_and_mapped_counts_static(self):
        args = self.files("def h():\n    return 1\ndef c():\n    return h()\n", "caller\tcallee\nc\th\n",
                          "caller\tcallee\tsource\nc\th\tscan\n")
        self.assertEqual(run(xc.main, args), (0, "crosscheck: ok: 1 trace edges, all in the map (1 static, 0 from "
                                                 "map edges)\n"))

    def test_program_does_not_parse(self):
        args = self.files("def h(:\n", "caller\tcallee\nc\th\n")
        self.assertEqual(run(xc.main, args), (4, "crosscheck: cannot check: program does not parse: line 1\n"))

    def test_layout_error(self):
        args = self.files('_part("gone")\n', "caller\tcallee\nc\th\n")
        rc, out = run(xc.main, args)
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("crosscheck: cannot check: layout: main:1:"), out)

    def test_usage_error_is_refusal(self):
        rc, out = run(xc.main, ["--script", "x"])
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("crosscheck: refused:"), out)


class HomeBase(unittest.TestCase):
    def cases(self, *stdins):
        return [(i, {"name": f"c{i}", "stdin": s}) for i, s in enumerate(stdins)]

    def test_found(self):
        self.assertIsNone(an.home_base(self.cases(None, "")))
        self.assertEqual(an.home_base(self.cases(None, json.dumps({"cwd": "/r/s/h/007/proj"}),
                                                 json.dumps({"cwd": "/r/s/chain/flow/proj"}))), "/r/s")

    def test_refusals(self):
        for stdin in ("not json", "[1]", json.dumps({"cwd": "/r/s/h/07/proj"}), json.dumps({"cwd": "/r/s/proj"}),
                      json.dumps({"x": 1}), json.dumps({"cwd": 5})):
            with self.assertRaises(an.CannotCheck, msg=stdin) as c:
                an.home_base(self.cases(stdin))
            self.assertEqual(str(c.exception),
                             "cases: case c0: cwd is not <home>/h/NNN/proj or <home>/chain/flow/proj")
        with self.assertRaises(an.CannotCheck) as c:
            an.home_base(self.cases(*(json.dumps({"cwd": f"/r/{x}/h/000/proj"}) for x in "abc")))
        self.assertEqual(str(c.exception), "cases: recorded homes differ (/r/a, /r/b)")

    def test_rewrite_both_forms(self):
        stdin = json.dumps({"cwd": "/rec/sweep/h/001/proj",
                            "transcript_path": "/rec/sweep/h/001/.claude/projects/-rec-sweep-h-001-proj/s.jsonl"})
        got = json.loads(an.rewrite(stdin, "/rec/sweep", "/w/x_1/home"))
        self.assertEqual(got, {"cwd": "/w/x_1/home/h/001/proj",
                               "transcript_path": "/w/x_1/home/h/001/.claude/projects/-w-x-1-home-h-001-proj/s.jsonl"})
        self.assertIsNone(an.rewrite(None, "/rec", "/w"))
        self.assertEqual(an.rewrite("", "/rec", "/w"), "")
        self.assertEqual(an.rewrite("/rec/x", None, "/w"), "/rec/x")

    def test_home_of(self):
        self.assertEqual(an.home_of("/w", 7, {"name": "plain-x"}), "/w/h/007")
        self.assertEqual(an.home_of("/w", 7, {"name": "flow-stop"}), "/w/chain/flow")
        self.assertEqual(an.proj_key("/a.b/c_d-1"), "-a-b-c-d-1")


class Compare(unittest.TestCase):
    def rec(self, name, **kw):
        r = {"name": name, "rc": 0, "stdout": "", "stderr": "", "files": {}, "gone": [], "left_behind": 0}
        r.update(kw)
        return r

    def test_mask(self):
        self.assertEqual(an.mask({"f": "file:600:ab:masked:m1", "d": "dir:755"}), '{"d": "dir:755", "f": "m1"}')
        self.assertEqual(an.mask("at 12:30 id deadbeef01 cafe"), '"at #:# id # cafe"')
        self.assertEqual(an.mask(["x", 3]), '["x", #]')

    def test_case_lists_differ(self):
        rc, out = run(an.compare, [self.rec("a"), self.rec("b")], [self.rec("b"), self.rec("c")])
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines(), [
            "answers: 6 fields byte-identical; 0 clock-only (also differ base vs noise, equal with digits masked); "
            "1 real differences", "answers: DIFF case lists differ: only base ['a'], only head ['c']"])

    def test_noise_equal_to_base_is_real(self):
        base, head = [self.rec("a", stdout="t 1")], [self.rec("a", stdout="t 2")]
        rc, out = run(an.compare, base, head, [self.rec("a", stdout="t 1")])
        self.assertEqual(rc, 1)
        self.assertIn('answers: DIFF a stdout: base="t 1" head="t 2"', out)
        rc, out = run(an.compare, base, head, [self.rec("a", stdout="t 3")])
        self.assertEqual((rc, out.splitlines()[0]), (0, "answers: noise-only a stdout"))

    def test_masked_differs_is_real_and_clipped(self):
        long = "y" * 500
        rc, out = run(an.compare, [self.rec("a", stdout="1" + long)], [self.rec("a", stdout="x" + long)],
                      [self.rec("a", stdout="2" + long)])
        self.assertEqual(rc, 1)
        line = [x for x in out.splitlines() if x.startswith("answers: DIFF")][0]
        self.assertEqual(line, "answers: DIFF a stdout: base=" + json.dumps("1" + long)[:400] + " head="
                         + json.dumps("x" + long)[:400])

    def test_ruling5_moving_relative_time_is_clock_only(self):
        # Code review 1 MED-1: base and noise say "9 s ago", head "8 s ago"; same program, so no real difference.
        for b_text, h_text in (("hooks last ran 9 s ago\n", "hooks last ran 8 s ago\n"),
                               ("seen 3 min ago", "seen 12 minutes ago"),
                               ("x\n1 h ago\n", "x\n2 hours ago\n"),
                               ("synced 1.5 days ago", "synced 2 d ago")):
            rc, out = run(an.compare, [self.rec("a", stdout=b_text)], [self.rec("a", stdout=h_text)],
                          [self.rec("a", stdout=b_text)])
            self.assertEqual((rc, out.splitlines()), (0, [
                "answers: noise-only a stdout",
                "answers: 5 fields byte-identical; 1 clock-only (also differ base vs noise, equal with digits masked); "
                "0 real differences"]), (b_text, h_text))
        rc, out = run(an.compare, [self.rec("a", stderr="9 sec ago")], [self.rec("a", stderr="10 seconds ago")])
        self.assertEqual((rc, out.splitlines()[0]), (0, "answers: noise-only a stderr"))

    def test_ruling5_real_change_beside_relative_time_is_real(self):
        # A text change on the same line or the next line: real, whether noise moved or not. A digit change outside
        # the phrase ("3 rows" -> "4 rows", "9 s" without "ago"): real when noise equals base (the mask stays narrow;
        # with a moving noise it is inert.py's stated limit, unchanged).
        cases = (("ran 9 s ago (ok)", "ran 8 s ago (bad)", True),
                 ("ran 9 s ago\nstatus ok\n", "ran 8 s ago\nstatus bad\n", True),
                 ("ran 9 s ago, 3 rows", "ran 8 s ago, 4 rows", False),
                 ("ran 9 s", "ran 8 s", False))
        for b_text, h_text, moving_too in cases:
            for noise in (b_text, b_text.replace("9", "7"))[:2 if moving_too else 1]:
                rc, out = run(an.compare, [self.rec("a", stdout=b_text)], [self.rec("a", stdout=h_text)],
                              [self.rec("a", stdout=noise)])
                lines = out.splitlines()
                self.assertEqual(rc, 1, (b_text, noise))
                self.assertEqual(lines[0], "answers: 5 fields byte-identical; 0 clock-only (also differ base vs "
                                 "noise, equal with digits masked); 1 real differences", (b_text, noise))
                self.assertEqual(lines[1:], [f"answers: DIFF a stdout: base={json.dumps(b_text)} "
                                             f"head={json.dumps(h_text)}"], (b_text, noise))

    def test_load_records(self):
        top = tmp()
        for body in ("{}", "[1]", '[{"x": 1}]', '[{"name": 3}]', "nope"):
            p = os.path.join(top, "r.json")
            wr(p, body)
            with self.assertRaises(an.CannotCheck) as c:
                an.load_records(p)
            self.assertEqual(str(c.exception), f"{p}: not a sweep answers file")
        wr(p, '[{"name": "a"}]')
        self.assertEqual(an.load_records(p), [{"name": "a"}])

    def test_compare_refusals(self):
        top = tmp()
        p = os.path.join(top, "a.json")
        wr(p, "[]")
        self.assertEqual(run(an.main, ["compare", p])[0], 3)
        self.assertEqual(run(an.main, ["compare", p, p, p, p])[0], 3)
        rc, out = run(an.main, ["compare", p, os.path.join(top, "none.json")])
        self.assertEqual((rc, out), (3, f"answers: refused: no such file: {os.path.join(top, 'none.json')}\n"))


TINY = ("import json, os, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:1] == ['prompt']:\n"
        "    d = json.load(sys.stdin); print(d['cwd'] == os.getcwd(), os.environ['CLAUDE_PLUGIN_ROOT'])\n"
        "else:\n"
        "    print('plain', a)\n")


class RunCase(unittest.TestCase):
    def test_prompt_case_typed_line_and_paths(self):
        top = tmp()
        plugin = os.path.join(top, "plugin")
        wr(os.path.join(plugin, "scripts", "datastash"), TINY)
        homes = os.path.join(top, "home")
        stdin = json.dumps({"session_id": "s1", "cwd": "/rec/h/002/proj", "hook_event_name": "UserPromptSubmit",
                            "transcript_path": "/rec/h/002/.claude/projects/-rec-h-002-proj/s1.jsonl",
                            "prompt": "hi", "prompt_id": "p9"})
        rec = an.run_case(2, {"name": "prompt-0", "argv": ["prompt"], "launcher": "script", "stdin": stdin},
                          plugin, homes, "/rec", "2026-01-02T03:04:05.000Z")
        self.assertEqual(rec["rc"], 0, rec)
        self.assertEqual(rec["stdout"], f"True {plugin}\n")
        self.assertEqual(rec["files"], {})
        self.assertEqual(rec["left_behind"], 0)
        self.assertEqual(json.loads(rec["stdin"])["cwd"], os.path.join(homes, "h", "002", "proj"))
        tp = os.path.join(homes, "h", "002", ".claude", "projects", an.proj_key(homes) + "-h-002-proj", "s1.jsonl")
        with open(tp) as f:
            line = json.loads(f.read())
        self.assertEqual(line, {"type": "user", "promptId": "p9", "message": {"role": "user", "content": "hi"},
                                "promptSource": "typed", "origin": {"kind": "human"},
                                "timestamp": "2026-01-02T03:04:05.000Z"})

    def test_fixed_launcher_none_written(self):
        top = tmp()
        rec = an.run_case(0, {"name": "flow-fixed-launcher", "argv": ["version"], "launcher": "fixed", "stdin": None},
                          os.path.join(top, "plugin"), os.path.join(top, "home"), None, "now")
        self.assertEqual(rec["rc"], "no fixed launcher written")
        self.assertTrue(os.path.isdir(os.path.join(top, "home", "chain", "flow", "tmp")))

    def test_settle_stops_a_leftover_by_pid(self):
        home = tmp()
        self.assertEqual(an.procs_of(home), [])
        p = subprocess.Popen(["sleep", "60"], env={"HOME": home, "PATH": "/usr/bin:/bin"})
        try:
            self.assertEqual(an.procs_of(home), [p.pid])
            t0 = time.time()
            self.assertEqual(an.settle(home), 1)
            self.assertGreater(time.time() - t0, 2.5)
            self.assertIsNotNone(p.wait(timeout=10))
            self.assertEqual(an.procs_of(home), [])
        finally:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=10)


def ago_script(counter, word):
    """A program that prints "<word> N s ago": N is 9, 9, 8 on its 1st, 2nd, 3rd run (count kept in counter)."""
    return ("import os, sys\n"
            f"p = {counter!r}\n"
            "n = int(open(p).read()) if os.path.exists(p) else 0\n"
            "open(p, 'w').write(str(n + 1))\n"
            f"print('the plugin hooks {word} %d s ago' % [9, 9, 8, 7][min(n, 3)])\n")


class ReplayRelativeTime(unittest.TestCase):
    """XPM ruling 5 on a real replay: base and noise print "9 s ago", head "8 s ago" (MED-1's shape)."""

    def replay(self, head_word):
        top = tmp()
        counter = os.path.join(top, "count")
        b = os.path.join(top, "b", "plugins", "datastash")
        h = os.path.join(top, "h", "plugins", "datastash")
        wr(os.path.join(b, "scripts", "datastash"), ago_script(counter, "last ran"))
        wr(os.path.join(h, "scripts", "datastash"), ago_script(counter, head_word))
        cases = os.path.join(top, "cases.json")
        wr(cases, json.dumps([{"name": "flow-doctor", "argv": ["doctor"], "launcher": "script", "stdin": None}]))
        rc, out = run(an.main, ["replay", "--cases", cases, "--base", b, "--head", h, "--work", os.path.join(top, "w")])
        with open(counter) as f:
            self.assertEqual(f.read(), "3")
        return rc, out.splitlines()[1:]

    def test_identical_scripts_moving_relative_time_compare_clean(self):
        self.assertEqual(self.replay("last ran"), (0, [
            "answers: noise-only flow-doctor stdout",
            "answers: 5 fields byte-identical; 1 clock-only (also differ base vs noise, equal with digits masked); "
            "0 real differences"]))

    def test_text_change_next_to_relative_time_is_real(self):
        self.assertEqual(self.replay("last run"), (1, [
            "answers: 5 fields byte-identical; 0 clock-only (also differ base vs noise, equal with digits masked); "
            "1 real differences",
            'answers: DIFF flow-doctor stdout: base="the plugin hooks last ran 9 s ago\\n" '
            'head="the plugin hooks last run 8 s ago\\n"']))


class HooktimeStats(unittest.TestCase):
    def ht(self, *args, stdin=""):
        p = subprocess.run(["bash", os.path.join(TOOLS, "hooktime.sh")] + list(args), input=stdin.encode(),
                           capture_output=True, timeout=60)
        return p.returncode, (p.stdout + p.stderr).decode()

    def test_stats_hand_cases(self):
        for stdin, want in (("7\n", "median 7.0 p90 7.0 mad 0.0"),
                            ("5\n1\n3\n", "median 3.0 p90 5.0 mad 2.0"),
                            ("".join(f"{i}\n" for i in range(1, 11)), "median 5.5 p90 9.0 mad 2.5"),
                            ("".join(f"{i}\n" for i in range(1, 21)), "median 10.5 p90 18.0 mad 5.0"),
                            ("0.25\n0.75\n", "median 0.5 p90 0.8 mad 0.2"),
                            ("100\n\n200\n", "median 150.0 p90 200.0 mad 50.0")):
            self.assertEqual(self.ht("--stats", stdin=stdin), (0, want + "\n"), stdin)

    def test_stats_refusals(self):
        for stdin in ("", "\n", "1\nx\n", "nan\n", "inf\n"):
            self.assertEqual(self.ht("--stats", stdin=stdin),
                             (3, "hooktime: refused: --stats needs numbers, one per line\n"), stdin)

    def test_argument_refusals(self):
        top = tmp()
        f = os.path.join(top, "h.py")
        wr(f, "pass\n")
        for args in (["--base", f, "--head", f, "--warm", "-1"], ["--base", f, "--head", f, "--runs", "x"],
                     ["--base", f, "--head", f, "--hooks", "prompt,prompt"],
                     ["--base", f, "--head", f, "--hooks", "prompt,nosuch"], ["--base", f, "--head"],
                     ["--base", f], ["--base", f, "--head", f, "--speed", "1"],
                     ["--base", os.path.join(top, "none"), "--head", f]):
            rc, out = self.ht(*args)
            self.assertEqual(rc, 3, args)
            self.assertTrue(out.startswith("hooktime: refused: "), out)
            self.assertEqual(len(out.splitlines()), 1, out)


if __name__ == "__main__":
    unittest.main()
