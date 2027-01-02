#!/usr/bin/env python3
"""keyscan.py guard|scan (XLI-751, split tools; stdlib only). Exit codes: 0 ok, 1 a check failed, 3 refused, 4 cannot
check. The K1/K2/R key-name scan of plan-v7 section 2 (module map v7 A: part of the security guard from card 5 on).

Rules, per \\n line of utf-8 text, case-sensitive; a line whose str.strip() starts with "#" is skipped (docstrings and
strings count: fails closed):
- K1 = \\b(?:<names>|KEY_\\w+|_key_\\w+|TOKEN_\\w+|key_path_deny|token_tool_deny|proof_file_deny|Authorization|Bearer)\\b
  |--header, <names> = the 16 key-reader names below (a floor) united with the names of the program's KEY_FUNC_RE.
- K2 = \\b(?:DATASTASH_AGENT_KEY|DATASTASH_FLEET_KEY|api_key|LINEAR_API_KEY|XFA_API_KEY|Jira)\\b.
- R = \\b(?:<every name of the old-key ratchet baseline>)\\b (the keys of every part dict whose key has no leading "_").
A hit = (line, rule, matched text), one per distinct triple, ordered by line, rule (K1, K2, R), then text.
Only the rule tag and the matched NAME are ever printed, never a line of the program.

keyscan.py guard --root R: scans every part file listed in R/plugins/datastash/scripts/parts/MANIFEST (never main: the
  key/token code stays in main) with R/test/old_key_ratchet_baseline.json. "keyscan: hit parts/<name>.py:<line> <rule>
  <match>" per hit, then rc 0 "keyscan: guard ok: <P> parts, 0 hits" or rc 1 "keyscan: guard FAILED: <P> parts, <H>
  hits (key/token code stays in the main file)". No script under R: rc 3.
keyscan.py scan --script MAIN --baseline FILE (--areas TSV | --lines S-E)
  --areas: per area of the TSV (header holding k, start, end; lines of the reassembled program) "keyscan: area <k> lines
  <s>-<e>: K1 <a> K2 <b> R <c>" (lines with a hit of each rule), then "keyscan: <N> areas, <Z> with 0 hits (<L> lines):
  <k list>"; rc 0. --lines: MAIN's own lines S..E (what move.py would cut); one line per hit "keyscan: hit main:<line>
  <rule> <match>", then "keyscan: lines S-E: <H> hits"; rc 1 when H > 0. A missing named file: rc 3.
Cannot check (rc 4 "keyscan: cannot check: <reason>"), in load order: layout (reassemble's rule), a part not utf-8,
main not utf-8, the program does not parse, KEY_FUNC_RE missing or not a plain name list, the baseline unreadable or
without names."""
import argparse
import ast
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

FLOOR = ("read_key", "read_main_key", "_keychain_get", "_answer_kc_get", "read_answer_key", "login_token",
         "_read_key_file", "read_proof", "_kc", "read_agent_answer", "read_verifier", "_chat_sessions",
         "_read_private_json", "_read_private_big", "typed_proof", "_hook_secret_path")
K1_FIXED = ("KEY_\\w+", "_key_\\w+", "TOKEN_\\w+", "key_path_deny", "token_tool_deny", "proof_file_deny",
            "Authorization", "Bearer")
K2 = re.compile(r"\b(?:DATASTASH_AGENT_KEY|DATASTASH_FLEET_KEY|api_key|LINEAR_API_KEY|XFA_API_KEY|Jira)\b")
NAME_LIST = re.compile(r"\\b\(\?:([A-Za-z0-9_|]+)\)\\b")
RULES = ("K1", "K2", "R")
# XLI-1490: served-note text, no key code; XPM ruling 01-02. Exact line texts (parts/comp_p_8.py) that K2 does not count.
K2_ALLOWED_LINES = (
    '    "1.1.60": ("**PT close and prove record your tracker\'s done state:** PT close and prove record your tracker\'s done state for the one card (Linear; Jira: unverified on live: stubbed tests only)."),',
)
SCRIPT = os.path.join("plugins", "datastash", "scripts", "datastash")
BASELINE = os.path.join("test", "old_key_ratchet_baseline.json")


class CannotCheck(Exception):
    """rc 4: the scan cannot be trusted (fails closed)."""


class Refused(Exception):
    """rc 3: bad arguments or a named file missing."""


class Parser(argparse.ArgumentParser):
    """argparse whose usage error exits 3 (refused), never 2."""
    def error(self, message):
        print(f"keyscan: refused: {message}")
        sys.exit(3)


def text_lines(data):
    """The \\n lines of utf-8 bytes, terminators dropped (raises UnicodeDecodeError)."""
    return [x.decode("utf-8").rstrip("\n") for x in ra.nl_lines(data)]


def key_func_names(tree):
    """The names of the program's top-level KEY_FUNC_RE = re.compile(r"\\b(?:a|b)\\b", ...)."""
    for node in tree.body:
        if not (isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "KEY_FUNC_RE" for t in node.targets)):
            continue
        v = node.value
        if (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "compile"
                and isinstance(v.func.value, ast.Name) and v.func.value.id == "re" and v.args
                and isinstance(v.args[0], ast.Constant) and isinstance(v.args[0].value, str)):
            m = NAME_LIST.fullmatch(v.args[0].value)
            if m and all(m.group(1).split("|")):
                return m.group(1).split("|")
        raise CannotCheck("KEY_FUNC_RE is not a plain name list")
    raise CannotCheck("KEY_FUNC_RE not found in the program")


def baseline_names(path):
    """Every name of the ratchet baseline: the keys of each part dict (parts whose key has no leading "_")."""
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise TypeError("not an object")
        names = set()
        for part, uses in data.items():
            if part.startswith("_"):
                continue
            if not isinstance(uses, dict):
                raise TypeError("part is not an object")
            names.update(uses)
    except (OSError, ValueError, TypeError) as e:
        raise CannotCheck(f"baseline: {e.__class__.__name__}")
    if not names:
        raise CannotCheck("baseline has no names")
    return names


def rules_for(key_names, ratchet_names):
    """{rule: compiled regex} for the key-reader names and the baseline's names."""
    k1 = sorted(set(FLOOR) | set(key_names))
    return {
        "K1": re.compile(r"\b(?:" + "|".join([re.escape(n) for n in k1] + list(K1_FIXED)) + r")\b|--header"),
        "K2": K2,
        "R": re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(ratchet_names)) + r")\b"),
    }


def hits(lines, rules, first=1):
    """Sorted distinct (line number, rule, match) for lines numbered from first; comment lines skipped."""
    out = set()
    for n, line in enumerate(lines, first):
        if line.strip().startswith("#"):
            continue
        for rule in RULES:
            for m in ([] if rule == "K2" and line in K2_ALLOWED_LINES else rules[rule].findall(line)):
                out.add((n, rule, m))
    return sorted(out, key=lambda h: (h[0], RULES.index(h[1]), h[2]))


def load(main, baseline):
    """(main lines, {part: lines}, part names in MANIFEST order, program lines, rules) after the load-order checks."""
    try:
        data, manifest, reader, _parts = ra.on_disk(main)
        prog, names = ra.program(data, manifest, reader)
    except ra.LayoutError as e:
        raise CannotCheck(f"layout: {e}")
    except OSError as e:
        raise CannotCheck(f"layout: {e}")
    parts = {}
    for name in names:
        try:
            parts[name] = text_lines(reader(name))
        except UnicodeDecodeError:
            raise CannotCheck(f"parts/{name}.py is not utf-8")
    try:
        main_lines = text_lines(data)
    except UnicodeDecodeError:
        raise CannotCheck("main is not utf-8")
    text = prog.decode("utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        raise CannotCheck(f"program does not parse: line {e.lineno or 0}")
    except ValueError:
        raise CannotCheck("program does not parse: line 0")
    rules = rules_for(key_func_names(tree), baseline_names(baseline))
    return main_lines, parts, names, text_lines(prog), rules


def guard(root):
    main = os.path.join(root, SCRIPT)
    if not os.path.isfile(main):
        raise Refused(f"no plugin script under {root}")
    _main, parts, names, _prog, rules = load(main, os.path.join(root, BASELINE))
    total = 0
    for name in names:
        for n, rule, m in hits(parts[name], rules):
            print(f"keyscan: hit parts/{name}.py:{n} {rule} {m}")
            total += 1
    if total:
        print(f"keyscan: guard FAILED: {len(names)} parts, {total} hits (key/token code stays in the main file)")
        return 1
    print(f"keyscan: guard ok: {len(names)} parts, 0 hits")
    return 0


def read_areas(path, last):
    """[(k, start, end)] of an areas TSV (header holding k, start, end), each within 1..last."""
    with open(path, "rb") as f:
        rows = [x for x in f.read().decode("utf-8", "replace").split("\n")]
    head = rows[0].rstrip("\r").split("\t") if rows else []
    if not all(c in head for c in ("k", "start", "end")):
        raise CannotCheck("--areas has no k/start/end columns")
    ik, i_s, ie = head.index("k"), head.index("start"), head.index("end")
    out = []
    for n, row in enumerate(rows[1:], 1):
        if not row.strip():
            continue
        cols = row.rstrip("\r").split("\t")
        try:
            k, s, e = cols[ik], int(cols[i_s]), int(cols[ie])
        except (IndexError, ValueError):
            raise CannotCheck(f"--areas row {n} has no k/start/end values")
        if not 1 <= s <= e <= last:
            raise CannotCheck(f"--areas row {n}: lines {s}-{e} are not in the program (1-{last})")
        out.append((k, s, e))
    return out


def scan(args):
    for p in (args.script, args.baseline, args.areas):
        if p is not None and not os.path.isfile(p):
            raise Refused(f"no such file: {p}")
    main_lines, _parts, _names, prog, rules = load(args.script, args.baseline)
    if args.areas is not None:
        areas = read_areas(args.areas, len(prog))
        found = hits(prog, rules)
        zero = []
        for k, s, e in areas:
            got = [h for h in found if s <= h[0] <= e]
            counts = [len({h[0] for h in got if h[1] == rule}) for rule in RULES]
            print(f"keyscan: area {k} lines {s}-{e}: K1 {counts[0]} K2 {counts[1]} R {counts[2]}")
            if not got:
                zero.append((k, e - s + 1))
        print(f"keyscan: {len(areas)} areas, {len(zero)} with 0 hits ({sum(n for _, n in zero)} lines): "
              + ",".join(k for k, _ in zero))
        return 0
    last = len(main_lines)
    m = re.fullmatch(r"(\d+)-(\d+)", args.lines)
    if not m or not 1 <= int(m.group(1)) <= int(m.group(2)) <= last:
        raise Refused(f"--lines must be S-E with 1 <= S <= E <= {last}")
    s, e = int(m.group(1)), int(m.group(2))
    found = hits(main_lines[s - 1:e], rules, s)
    for n, rule, name in found:
        print(f"keyscan: hit main:{n} {rule} {name}")
    print(f"keyscan: lines {s}-{e}: {len(found)} hits")
    return 1 if found else 0


def main(argv=None):
    ap = Parser(prog="keyscan", description="The K1/K2/R key-name scan (security guard: no key code in a part).")
    sub = ap.add_subparsers(dest="mode", required=True, parser_class=Parser)
    g = sub.add_parser("guard")
    g.add_argument("--root", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--script", required=True)
    s.add_argument("--baseline", required=True)
    one = s.add_mutually_exclusive_group(required=True)
    one.add_argument("--areas")
    one.add_argument("--lines")
    args = ap.parse_args(argv)
    try:
        if args.mode == "guard":
            return guard(os.path.abspath(args.root))
        args.script, args.baseline = os.path.abspath(args.script), os.path.abspath(args.baseline)
        if args.areas is not None:
            args.areas = os.path.abspath(args.areas)
        return scan(args)
    except Refused as e:
        print(f"keyscan: refused: {e}")
        return 3
    except CannotCheck as e:
        print(f"keyscan: cannot check: {e}")
        return 4


if __name__ == "__main__":
    sys.exit(main())
