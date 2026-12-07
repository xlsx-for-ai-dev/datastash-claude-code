#!/usr/bin/env python3
"""XLI-751 (SPLIT-TOOLS-B): the split tools tools/split/keyscan.py, crosscheck.py, answers.py and hooktime.sh, run as
programs on made-up fixtures in temp folders only (blind tests: written from ops/plans/xli-751-plan.md's contracts
before the tools exist; every expected value was worked by hand from the contract text).
- keyscan.py: the K1/K2/R key-name scan. guard --root R scans every part file (never main) and fails on any hit;
  scan --areas reports per area; scan --lines S-E fails when a cut would carry a key name out of main. It prints only
  the rule tag and the matched name, never a value; what it cannot check fails closed (rc 4).
- crosscheck.py: every trace call edge must be in the map (a static edge, or a --map-edges row); a missing edge fails
  (rc 1), an edge naming no top-level name fails closed (rc 4), a trace not at the map's base is stale (rc 1).
- answers.py: replays T0 sweep cases on base, base again (noise) and head in fixed paths; compare is inert.py's rule
  (byte-identical, clock-only, real difference); a planted change is caught, a clock-only field is not.
- hooktime.sh: the 5% line on the gate hook prompt (median head > 1.05 x median base is SLOW); noisy runs and exit
  mismatches fail closed; --stats is the unit check of the statistics.
Exit codes: 0 ok, 1 a check failed, 3 refused, 4 cannot check. Each test's first assertion is the tool's exit code, so
on the base (no tools: python's rc 2, bash's rc 127) every tool test fails by AssertionError; test_fixture_sanity passes.
No network; tools are run as subprocesses and never imported; fixture texts live in memory and are only ever written
(the source-readers rule: no fixture scripts/datastash path is opened for reading). Temp folders are left in the
system temp folder (nothing is deleted).
Run: python3 -B -m pytest -q -p no:cacheprovider test/test_split_tools_b.py"""
import ast
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TOOLS = os.path.join(REPO, "tools", "split")


def tool(name, *args, stdin=None):
    """Runs tools/split/<name>.py with python -I (hooktime: bash hooktime.sh); returns (rc, stdout + stderr)."""
    if name == "hooktime":
        cmd = ["bash", os.path.join(TOOLS, "hooktime.sh")]
    else:
        cmd = [sys.executable, "-I", os.path.join(TOOLS, name + ".py")]
    p = subprocess.run(cmd + [str(a) for a in args], input=(stdin or "").encode(), capture_output=True,
                       cwd=tempfile.gettempdir(), timeout=600)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def wr(path, data, mode=None):
    """Writes data (str or bytes) to path, making its folders (write only)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)
    if mode is not None:
        os.chmod(path, mode)


def tmp(prefix):
    return os.path.abspath(tempfile.mkdtemp(prefix="xli751-" + prefix + "-"))


def text(lines):
    return "".join(x + "\n" for x in lines)


# ---- Fixture KS (keyscan) ----
KS_LINES = [
    "#!/usr/bin/env python3",
    "import re",
    r'KEY_FUNC_RE = re.compile(r"\b(?:read_key|login_token)\b")',
    "",
    "",
    "def read_key(slug):",
    "    return None",
    "",
    "",
    "def tally(rows):",
    "    return len(rows)",
]
KS = text(KS_LINES)
KS_BASELINE = {"_about": "fixture", "D3": {"_register": 1}, "keyed": {"all_agents": 0, "read_key": 2}}
P_CLEAN = "def tally(rows):\n    # read_key is never called here\n    return len(rows)\n"
P_PLANTED = "def tally(rows):\n    return read_key(rows)\n"
FAILED = "keyscan: guard FAILED: 1 parts, {} hits (key/token code stays in the main file)\n"


def make_ks(root, part=None, manifest="p1\n", lines=None, baseline=True):
    """Fixture KS under root (a repo folder); part = p1's text or bytes ("part p1 = T"). Returns (main, baseline)."""
    sdir = os.path.join(root, "plugins", "datastash", "scripts")
    ls = list(lines or KS_LINES)
    if part is not None:
        ls = ls[:9] + ['_part("p1")']
        wr(os.path.join(sdir, "parts", "MANIFEST"), manifest)
        wr(os.path.join(sdir, "parts", "p1.py"), part)
    main = os.path.join(sdir, "datastash")
    wr(main, text(ls))
    bl = os.path.join(root, "test", "old_key_ratchet_baseline.json")
    if baseline:
        wr(bl, json.dumps(KS_BASELINE))
    return main, bl


# ---- Fixture XC (crosscheck) ----
XC_LINES = [
    "def cmd_a(args):", "    return 0", "", "",
    "def helper(x):", "    return x", "", "",
    "def cmd_b(args):", "    return helper(1)", "", "",
    "def run_refusing(fn, args):", "    return fn(args)", "", "",
    "def command_table():", '    return {"a": cmd_a, "b": cmd_b}',
]
XC = text(XC_LINES)
CALLS = ("from_area\tcaller\tcaller_line\tto_area\tcallee\tcallee_line\n"
         "1\trun_refusing\t14\t0\tcmd_a\t1\n1\trun_refusing\t14\t0\tcmd_b\t9\n0\tcmd_b\t10\t0\thelper\t5\n")
FULL = "caller\tcallee\tsource\nrun_refusing\tcmd_a\tdispatch\nrun_refusing\tcmd_b\tdispatch\n"
XC_OK = "crosscheck: ok: 3 trace edges, all in the map (1 static, 2 from map edges)\n"


def make_xc(root, lines=None, parts=None, calls=CALLS, edges=None):
    """Fixture XC: main under root, calls.tsv (and edges.tsv) beside it. parts = {name: text}. Returns paths."""
    sdir = os.path.join(root, "w", "plugins", "datastash", "scripts")
    main = os.path.join(sdir, "datastash")
    wr(main, text(lines or XC_LINES))
    if parts:
        wr(os.path.join(sdir, "parts", "MANIFEST"), "".join(n + "\n" for n in parts))
        for n, t in parts.items():
            wr(os.path.join(sdir, "parts", n + ".py"), t)
    cp = os.path.join(root, "calls.tsv")
    wr(cp, calls)
    ep = None
    if edges is not None:
        ep = os.path.join(root, "edges.tsv")
        wr(ep, edges)
    return main, cp, ep


# ---- Fixture AN (answers) ----
AN_LINES = [
    "import json, os, sys, time",
    "a = sys.argv[1:]",
    'if a[:1] == ["version"]: print("fixture 1.0")',
    'elif a[:1] == ["prompt"]:',
    "    d = json.load(sys.stdin)",
    '    os.makedirs(os.path.join(os.environ["HOME"], "state"), exist_ok=True)',
    '    with open(os.path.join(os.environ["HOME"], "state", "last.json"), "w") as f: json.dump({"prompt":'
    ' d["prompt"], "at": time.time_ns()}, f)',
    '    print(json.dumps({"seen": d["prompt"]}))',
    'else: print("usage: fixture"); sys.exit(1)',
]
AN = text(AN_LINES)
AN_PLUGIN_JSON = '{"name": "fixture"}\n'
PROMPT_STDIN = json.dumps({"session_id": "s1",
                           "transcript_path": "/rec/sweep/h/001/.claude/projects/-rec-sweep-h-001-proj/s1.jsonl",
                           "cwd": "/rec/sweep/h/001/proj", "hook_event_name": "UserPromptSubmit", "prompt": "hello",
                           "prompt_id": "p1"})
RECORDED = {"rc": 0, "stdout": "", "stderr": "", "files": {}, "gone": [], "left_behind": 0}


def case(name, argv, stdin):
    return dict(RECORDED, name=name, argv=argv, launcher="script", stdin=stdin)


AN_CASES = [case("plain-version", ["version"], None), case("prompt-0", ["prompt"], PROMPT_STDIN),
            case("plain-nosuch", ["nosuch"], None)]


def make_an(top, label, script=AN):
    """A plugin folder top/<label>/plugins/datastash holding scripts/datastash; returns (ROOT, {rel: (bytes, mode)})."""
    root = os.path.join(top, label, "plugins", "datastash")
    files = {os.path.join("scripts", "datastash"): (script.encode("utf-8"), 0o755),
             os.path.join(".claude-plugin", "plugin.json"): (AN_PLUGIN_JSON.encode("utf-8"), 0o644)}
    for rel, (data, mode) in files.items():
        wr(os.path.join(root, rel), data, mode)
    return root, files


def an_replay(top, head_script=AN, cases=None):
    """Writes cases, base and head copies under top; returns (rc, out, work, (ROOT_B, files_b), (ROOT_H, files_h))."""
    cp = os.path.join(top, "cases.json")
    wr(cp, json.dumps(AN_CASES if cases is None else cases, indent=1))
    b = make_an(top, "base")
    h = make_an(top, "head", head_script)
    work = os.path.join(top, "work")
    rc, out = tool("answers", "replay", "--cases", cp, "--base", b[0], "--head", h[0], "--work", work)
    return rc, out, work, b, h


def summary(e, n, r):
    return (f"answers: {e} fields byte-identical; {n} clock-only (also differ base vs noise, equal with digits "
            f"masked); {r} real differences")


# ---- Fixture HF (hook) ----
HF_LINES = [
    "import random, sys, time",
    'if sys.argv[1:2] == ["prompt"]:',
    '    sys.stdin.read(); time.sleep(0.20); print("FIXTURE-OUT-7")',
    "else: sys.stdin.read()",
]
HF = text(HF_LINES)
HT_RUN = ["--runs", "10", "--warm", "2", "--hooks", "prompt"]
PROMPT_LINE = re.compile(r"^hooktime: prompt: base median ([0-9.]+) ms \(p90 [0-9.]+, MAD [0-9.]+\), head median "
                         r"([0-9.]+) ms \(p90 [0-9.]+, MAD [0-9.]+\), ([+-][0-9.]+)% (within|over) the 5% line$")


def make_hf(top, head_script):
    b = os.path.join(top, "b", "scripts", "hook.py")
    h = os.path.join(top, "h", "scripts", "hook.py")
    wr(b, HF)
    wr(h, head_script)
    return b, h


class FixtureSanity(unittest.TestCase):
    def test_fixture_sanity(self):
        ast.parse(KS)
        self.assertEqual(len(KS.splitlines()), 11)
        self.assertEqual(KS.count("\n"), 11)
        ast.parse(XC)
        self.assertEqual(len(XC.splitlines()), 18)
        ast.parse(AN)
        ast.parse(HF)
        d = tmp("hf")
        b, _ = make_hf(d, HF)
        p = subprocess.run([sys.executable, b, "prompt"], input=b"", capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.decode(), "FIXTURE-OUT-7\n")


class Keyscan(unittest.TestCase):
    def guard(self, **kw):
        root = tmp("ks")
        make_ks(root, **kw)
        return tool("keyscan", "guard", "--root", root)

    def test_keyscan_guard_no_parts_ok(self):
        rc, out = self.guard()
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "keyscan: guard ok: 0 parts, 0 hits\n")

    def test_keyscan_guard_clean_part_ok(self):
        rc, out = self.guard(part=P_CLEAN)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "keyscan: guard ok: 1 parts, 0 hits\n")

    def test_keyscan_planted_key_name_caught(self):
        rc, out = self.guard(part=P_PLANTED)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "keyscan: hit parts/p1.py:2 K1 read_key\nkeyscan: hit parts/p1.py:2 R read_key\n"
                         + FAILED.format(2))

    def test_keyscan_prints_names_never_values(self):
        part = ('def tally(rows):\n    hdr = {"Authorization": "Bearer FAKE0VALUE9"}\n'
                '    return os.environ.get("XFA_API_KEY")\n')
        rc, out = self.guard(part=part)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "keyscan: hit parts/p1.py:2 K1 Authorization\nkeyscan: hit parts/p1.py:2 K1 Bearer\n"
                         "keyscan: hit parts/p1.py:3 K2 XFA_API_KEY\n" + FAILED.format(3))
        self.assertNotIn("FAKE0VALUE9", out)

    def test_keyscan_docstring_header_and_ratchet_name(self):
        part = 'def tally(rows):\n    """Calls _register once."""\n    return ["token", "--header"]\n'
        rc, out = self.guard(part=part)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "keyscan: hit parts/p1.py:2 R _register\nkeyscan: hit parts/p1.py:3 K1 --header\n"
                         + FAILED.format(2))

    def test_keyscan_name_boundaries(self):
        part = ("def tally(rows):\n    my_key_name = monkey_key = 1\n"
                "    return _key_x, KEY_DENY, TOKEN_FILE, key_path_deny, all_agents\n")
        rc, out = self.guard(part=part)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "keyscan: hit parts/p1.py:3 K1 KEY_DENY\nkeyscan: hit parts/p1.py:3 K1 TOKEN_FILE\n"
                         "keyscan: hit parts/p1.py:3 K1 _key_x\nkeyscan: hit parts/p1.py:3 K1 key_path_deny\n"
                         "keyscan: hit parts/p1.py:3 R all_agents\n" + FAILED.format(5))
        self.assertNotIn("p1.py:2", out)

    def test_keyscan_fails_closed(self):
        no_pat = list(KS_LINES)
        no_pat[2] = "PAT = 1"
        rc, out = self.guard(lines=no_pat)
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "keyscan: cannot check: KEY_FUNC_RE not found in the program")
        rc, out = self.guard(baseline=False)
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("keyscan: cannot check: baseline:"), out)
        rc, out = self.guard(part=P_CLEAN, manifest="p1\np2\n")
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("keyscan: cannot check: layout:"), out)
        rc, out = self.guard(part=b"def tally(rows):\n    return '\xff'\n")
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "keyscan: cannot check: parts/p1.py is not utf-8")
        not_names = list(KS_LINES)
        not_names[2] = 'KEY_FUNC_RE = re.compile(r"read_key")'
        rc, out = self.guard(lines=not_names)
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "keyscan: cannot check: KEY_FUNC_RE is not a plain name list")

    def test_keyscan_scan_areas(self):
        root = tmp("ks")
        main, bl = make_ks(root)
        areas = os.path.join(root, "areas.tsv")
        wr(areas, "k\tstart\tend\n0\t1\t9\n1\t10\t11\n")
        rc, out = tool("keyscan", "scan", "--script", main, "--baseline", bl, "--areas", areas)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "keyscan: area 0 lines 1-9: K1 2 K2 0 R 2\nkeyscan: area 1 lines 10-11: K1 0 K2 0 R 0\n"
                         "keyscan: 2 areas, 1 with 0 hits (2 lines): 1\n")

    def test_keyscan_scan_lines(self):
        root = tmp("ks")
        main, bl = make_ks(root)
        rc, out = tool("keyscan", "scan", "--script", main, "--baseline", bl, "--lines", "10-11")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "keyscan: lines 10-11: 0 hits\n")
        rc, out = tool("keyscan", "scan", "--script", main, "--baseline", bl, "--lines", "6-7")
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "keyscan: hit main:6 K1 read_key\nkeyscan: hit main:6 R read_key\n"
                         "keyscan: lines 6-7: 2 hits\n")
        rc, out = tool("keyscan", "scan", "--script", main, "--baseline", bl, "--lines", "0-3")
        self.assertEqual(rc, 3, out)
        self.assertEqual(out, "keyscan: refused: --lines must be S-E with 1 <= S <= E <= 11\n")


class Crosscheck(unittest.TestCase):
    def run_xc(self, edges=None, calls=CALLS, lines=None, parts=None, extra=()):
        root = tmp("xc")
        main, cp, ep = make_xc(root, lines=lines, parts=parts, calls=calls, edges=edges)
        args = ["--script", main, "--calls", cp] + (["--map-edges", ep] if ep else []) + list(extra)
        return root, tool("crosscheck", *args)

    def test_crosscheck_dispatch_edges_missing(self):
        _, (rc, out) = self.run_xc()
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "crosscheck: missing run_refusing -> cmd_a (trace row 1)\n"
                         "crosscheck: missing run_refusing -> cmd_b (trace row 2)\n"
                         "crosscheck: FAILED: 2 of 3 trace edges missing from the map\n")

    def test_crosscheck_all_in_map(self):
        _, (rc, out) = self.run_xc(edges=FULL)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, XC_OK)

    def test_crosscheck_planted_missing_edge(self):
        _, (rc, out) = self.run_xc(edges="caller\tcallee\tsource\nrun_refusing\tcmd_a\tdispatch\n")
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "crosscheck: missing run_refusing -> cmd_b (trace row 2)\n"
                         "crosscheck: FAILED: 1 of 3 trace edges missing from the map\n")

    def test_crosscheck_unresolved_fails_closed(self):
        _, (rc, out) = self.run_xc(edges=FULL, calls=CALLS + "1\trun_refusing\t14\t0\tcmd_gone\t20\n")
        self.assertEqual(rc, 4, out)
        self.assertEqual(out, "crosscheck: unresolved run_refusing -> cmd_gone (trace row 4)\n"
                         "crosscheck: cannot check: 1 trace edges name no top-level name of the program\n")

    def test_crosscheck_reads_parts(self):
        lines = XC_LINES[:4] + ['_part("h")'] + XC_LINES[6:]
        _, (rc, out) = self.run_xc(edges=FULL, lines=lines, parts={"h": "def helper(x):\n    return x\n"})
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, XC_OK)

    def test_crosscheck_stale_trace(self):
        true_sha = hashlib.sha256(XC.encode("utf-8")).hexdigest()
        rest = "1" * 64 + "  w/plugins/datastash/scripts/cli/datastash\n"
        root = tmp("xc")
        main, cp, ep = make_xc(root, edges=FULL)
        th = os.path.join(root, "script-hash-before.txt")
        wr(th, "0" * 64 + "  w/plugins/datastash/scripts/datastash\n" + rest)
        rc, out = tool("crosscheck", "--script", main, "--calls", cp, "--map-edges", ep, "--trace-hash", th)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "crosscheck: stale trace: trace base 000000000000 != map base " + true_sha[:12] + "\n"
                         "crosscheck: FAILED: 0 of 3 trace edges missing from the map; the trace is not at the map's "
                         "base\n")
        wr(th, true_sha + "  w/plugins/datastash/scripts/datastash\n" + rest)
        rc, out = tool("crosscheck", "--script", main, "--calls", cp, "--map-edges", ep, "--trace-hash", th)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, XC_OK)
        self.assertNotIn("stale", out)

    def test_crosscheck_bad_inputs(self):
        _, (rc, out) = self.run_xc(calls="from_area\tfrom\tto\n1\trun_refusing\tcmd_a\n")
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "crosscheck: cannot check: --calls has no caller/callee columns")
        _, (rc, out) = self.run_xc(edges="caller\tcallee\tsource\nrun_refusing\tcmd_a\tguess\n")
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "crosscheck: cannot check: --map-edges row 1: source 'guess' is not one of "
                         "static, dispatch, scan, process")
        root = tmp("xc")
        main, _cp, _ep = make_xc(root)
        rc, out = tool("crosscheck", "--script", main, "--calls", os.path.join(root, "no-such-calls.tsv"))
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("crosscheck: refused: no such file:"), out)


class Answers(unittest.TestCase):
    def test_answers_same_program_no_real_difference(self):
        rc, out, _w, _b, _h = an_replay(tmp("an"))
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        self.assertIn("answers: noise-only prompt-0 files", lines)
        self.assertIn(summary(17, 1, 0), lines)

    def test_answers_planted_change_on_prompt_kind(self):
        head = AN.replace('print(json.dumps({"seen": d["prompt"]}))', 'print(json.dumps({"seen": d["prompt"].upper()}))')
        self.assertNotEqual(head, AN)
        rc, out, _w, _b, _h = an_replay(tmp("an"), head)
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertIn(summary(16, 1, 1), lines)
        self.assertIn("answers: DIFF prompt-0 stdout: base=" + json.dumps('{"seen": "hello"}\n') + " head="
                      + json.dumps('{"seen": "HELLO"}\n'), lines)
        self.assertIn("answers: noise-only prompt-0 files", lines)

    def test_answers_digit_change_in_stable_field_is_real(self):
        head = AN.replace('print("fixture 1.0")', 'print("fixture 1.1")')
        self.assertNotEqual(head, AN)
        rc, out, _w, _b, _h = an_replay(tmp("an"), head)
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertIn(summary(16, 1, 1), lines)
        self.assertIn("answers: DIFF plain-version stdout: base=" + json.dumps("fixture 1.0\n") + " head="
                      + json.dumps("fixture 1.1\n"), lines)

    def test_answers_mask_is_digits_only(self):
        head = AN.replace('json.dump({"prompt": d["prompt"]', 'json.dump({"said": d["prompt"]')
        self.assertNotEqual(head, AN)
        rc, out, _w, _b, _h = an_replay(tmp("an"), head)
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        self.assertIn(summary(17, 0, 1), lines)
        self.assertTrue(any(x.startswith("answers: DIFF prompt-0 files: base=") for x in lines), out)

    def test_answers_compare_by_hand(self):
        d = tmp("an")

        def rec(name, stdout="", files=None):
            return {"name": name, "rc": 0, "stdout": stdout, "stderr": "", "files": files or {}, "gone": [],
                    "left_behind": 0}
        base = [rec("c1", "x 12\n"), rec("c2", "same", {"f": "file:600:aaaa:masked:m1"})]
        noise = [rec("c1", "x 13\n"), rec("c2", "same", {"f": "file:600:bbbb:masked:m1"})]
        head = [rec("c1", "x 99\n"), rec("c2", "same", {"f": "file:600:cccc:masked:m2"})]
        paths = []
        for n, v in (("BASE", base), ("NOISE", noise), ("HEAD", head)):
            paths.append(os.path.join(d, n + ".json"))
            wr(paths[-1], json.dumps(v, indent=1))
        pb, pn, ph = paths
        rc, out = tool("answers", "compare", pb, ph, pn)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "answers: noise-only c1 stdout\n" + summary(10, 1, 1) + "\n"
                         'answers: DIFF c2 files: base={"f": "file:600:aaaa:masked:m1"} '
                         'head={"f": "file:600:cccc:masked:m2"}\n')
        rc, out = tool("answers", "compare", pb, ph)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, summary(10, 0, 2) + "\n"
                         "answers: DIFF c1 stdout: base=" + json.dumps("x 12\n") + " head=" + json.dumps("x 99\n")
                         + "\n"
                         'answers: DIFF c2 files: base={"f": "file:600:aaaa:masked:m1"} '
                         'head={"f": "file:600:cccc:masked:m2"}\n')

    def test_answers_refusals(self):
        top = tmp("an")
        cp = os.path.join(top, "cases.json")
        wr(cp, json.dumps(AN_CASES, indent=1))
        rb, _ = make_an(top, "base")
        rh, _ = make_an(top, "head")
        work = os.path.join(top, "existing")
        os.makedirs(work)
        rc, out = tool("answers", "replay", "--cases", cp, "--base", rb, "--head", rh, "--work", work)
        self.assertEqual(rc, 3, out)
        self.assertEqual(out.strip(), f"answers: refused: --work {work} exists")
        empty = os.path.join(top, "empty", "plugins", "datastash")
        os.makedirs(empty)
        rc, out = tool("answers", "replay", "--cases", cp, "--base", empty, "--head", rh, "--work",
                       os.path.join(top, "work-1"))
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("answers: refused: no scripts/datastash under"), out)
        two = os.path.join(top, "two-homes.json")
        wr(two, json.dumps([case("c-a", ["prompt"], json.dumps({"cwd": "/rec/a/h/000/proj", "prompt": "hello"})),
                            case("c-b", ["prompt"], json.dumps({"cwd": "/rec/b/h/001/proj", "prompt": "hello"}))],
                           indent=1))
        work2 = os.path.join(top, "work-2")
        rc, out = tool("answers", "replay", "--cases", two, "--base", rb, "--head", rh, "--work", work2)
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "answers: cannot check: cases: recorded homes differ (/rec/a, /rec/b)")
        self.assertFalse(os.path.exists(work2))

    def test_answers_roots_unchanged_and_work_layout(self):
        rc, out, work, (rb, fb), (rh, fh) = an_replay(tmp("an"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(work)), [
            "answers-base.json", "answers-head.json", "answers-noise.json", "base-home", "base-plugin",
            "head-home", "head-plugin", "noise-home", "noise-plugin"])
        for root, want in ((rb, fb), (rh, fh)):
            got = {}
            for d, _dirs, names in os.walk(root):
                for n in names:
                    p = os.path.join(d, n)
                    with open(p, "rb") as f:
                        got[os.path.relpath(p, root)] = (f.read(), stat.S_IMODE(os.lstat(p).st_mode))
            self.assertEqual(got, want, root)


class Hooktime(unittest.TestCase):
    def test_hooktime_same_hook_within_line(self):
        b, h = make_hf(tmp("ht"), HF)
        rc, out = tool("hooktime", "--base", b, "--head", h, *HT_RUN)
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        hits = [x for x in lines if PROMPT_LINE.match(x)]
        self.assertEqual(len(hits), 1, out)
        self.assertTrue(hits[0].endswith(" within the 5% line"), out)
        self.assertEqual(lines[-1], "hooktime: ok: prompt within the 5% line (10 runs each side)")
        self.assertNotIn("FIXTURE-OUT-7", out)

    def test_hooktime_planted_50ms_over_line(self):
        head = HF.replace("time.sleep(0.20)", "time.sleep(0.20); time.sleep(0.05)")
        self.assertNotEqual(head, HF)
        b, h = make_hf(tmp("ht"), head)
        rc, out = tool("hooktime", "--base", b, "--head", h, *HT_RUN)
        self.assertEqual(rc, 1, out)
        lines = out.splitlines()
        hits = [PROMPT_LINE.match(x) for x in lines if PROMPT_LINE.match(x)]
        self.assertEqual(len(hits), 1, out)
        self.assertTrue(hits[0].group(0).endswith("over the 5% line"), out)
        m = re.match(r"^hooktime: SLOW: prompt median \+([0-9.]+)% over the 5% line$", lines[-1])
        self.assertTrue(m, out)
        pct = float(m.group(1))
        self.assertGreaterEqual(pct, 10.0, out)
        bm, hm = float(hits[0].group(1)), float(hits[0].group(2))
        self.assertLessEqual(abs(pct - 100 * (hm - bm) / bm), 0.2, out)
        self.assertNotIn("FIXTURE-OUT-7", out)

    def test_hooktime_too_noisy_fails_closed(self):
        head = HF.replace("time.sleep(0.20)", "time.sleep(random.uniform(0, 0.4))")
        self.assertNotEqual(head, HF)
        b, h = make_hf(tmp("ht"), head)
        rc, out = tool("hooktime", "--base", b, "--head", h, *HT_RUN)
        self.assertEqual(rc, 4, out)
        self.assertTrue(out.startswith("hooktime: cannot check: prompt too noisy: MAD"), out)

    def test_hooktime_exit_mismatch_fails_closed(self):
        head = HF.replace("time.sleep(0.20);", "time.sleep(0.20); sys.exit(3);")
        self.assertNotEqual(head, HF)
        b, h = make_hf(tmp("ht"), head)
        rc, out = tool("hooktime", "--base", b, "--head", h, *HT_RUN)
        self.assertEqual(rc, 4, out)
        self.assertEqual(out.strip(), "hooktime: cannot check: prompt exits 0 on base, 3 on head")

    def test_hooktime_refusals(self):
        top = tmp("ht")
        b, h = make_hf(top, HF)
        rc, out = tool("hooktime", "--base", b, "--head", os.path.join(top, "no-such-hook.py"), *HT_RUN)
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("hooktime: refused: no such file:"), out)
        rc, out = tool("hooktime", "--base", b, "--head", h, "--runs", "2", "--warm", "2", "--hooks", "prompt")
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("hooktime: refused:"), out)
        rc, out = tool("hooktime", "--base", b, "--head", h, "--runs", "10", "--warm", "2", "--hooks", "check")
        self.assertEqual(rc, 3, out)
        self.assertTrue(out.startswith("hooktime: refused:"), out)

    def test_hooktime_stats_by_hand(self):
        rc, out = tool("hooktime", "--stats", stdin="10\n20\n30\n40\n100\n")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "median 30.0 p90 100.0 mad 10.0\n")
        rc, out = tool("hooktime", "--stats", stdin="1\n2\n3\n4\n")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "median 2.5 p90 4.0 mad 1.0\n")


if __name__ == "__main__":
    unittest.main()
