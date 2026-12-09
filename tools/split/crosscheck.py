#!/usr/bin/env python3
"""crosscheck.py --script MAIN --calls TSV [--map-edges TSV] [--trace-hash FILE] (XLI-751, split tools; stdlib only).
Gate X0's check, the map side by name: every runtime call edge of the trace must be in the map. Exit codes: 0 ok,
1 a check failed, 3 refused, 4 cannot check.
- MAIN is read through reassemble's rule (the whole program, parts pasted back).
- Static edges are map.py's (names_bound, loads): caller -> callee is static when callee is a top-level name loaded by
  a top-level statement that binds caller, and not bound by that same statement.
- --calls: header with caller and callee columns (others ignored); data row n = the n-th line after the header.
- --map-edges: header caller, callee, source (static, dispatch, scan or process); a trace row is in the map when it is
  static, else when (caller, callee) is a map-edges row (a row that is both counts as static).
- --trace-hash: sha256sum format; the line whose path ends "/scripts/datastash" names the traced script's sha256. When
  it is not the reassembled program's: "crosscheck: stale trace: trace base <12 hex> != map base <12 hex>", rc 1.
  When MAIN has parts (XLI-865), main and each MANIFEST part, in that order, need their own line (ending
  "/scripts/datastash", "/scripts/parts/<p>.py") naming that file's sha256; each that differs or is missing prints
  "crosscheck: stale trace: <scripts/datastash | scripts/parts/<p>.py> trace <12 hex | none> != map <12 hex>", rc 1.
Output: unresolved rows (caller or callee not a top-level name) fail closed, rc 4; each missing row "crosscheck:
missing <caller> -> <callee> (trace row <n>)"; then rc 0 "crosscheck: ok: <T> trace edges, all in the map (<s> static,
<m> from map edges)" or rc 1 "crosscheck: FAILED: <M> of <T> trace edges missing from the map[; the trace is not at
the map's base]". A missing named file: rc 3."""
import argparse
import ast
import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

SOURCES = ("static", "dispatch", "scan", "process")


class CannotCheck(Exception):
    """rc 4."""


class Parser(argparse.ArgumentParser):
    """argparse whose usage error exits 3 (refused), never 2."""
    def error(self, message):
        print(f"crosscheck: refused: {message}")
        sys.exit(3)


def names_bound(node):
    """map.py lines 49-62: the top-level names a statement binds."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    out = []
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
            out += [x.id for x in ast.walk(t) if isinstance(x, ast.Name)]
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        out += [(a.asname or a.name).split(".")[0] for a in node.names]
    elif isinstance(node, (ast.Try, ast.If)):
        for sub in ast.walk(node):
            if sub is not node and isinstance(sub, (ast.Assign, ast.FunctionDef, ast.Import, ast.ImportFrom)):
                out += names_bound(sub)
    return out


def loads(node):
    """map.py lines 65-66: every name the statement loads."""
    return {x.id for x in ast.walk(node) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}


def static_map(tree):
    """(top-level names, {caller: callees}) of the program's static edges."""
    stmts = [(stmt, names_bound(stmt)) for stmt in tree.body]
    top = {n for _s, bound in stmts for n in bound}
    edges = {}
    for stmt, bound in stmts:
        if not bound:
            continue
        callees = (loads(stmt) & top) - set(bound)
        for caller in bound:
            edges.setdefault(caller, set()).update(callees)
    return top, edges


def read_tsv(path, cols, what):
    """[(data row number, {col: value})] of a TSV whose header holds cols."""
    with open(path, "rb") as f:
        rows = f.read().decode("utf-8", "replace").split("\n")
    head = rows[0].rstrip("\r").split("\t")
    if not all(c in head for c in cols):
        raise CannotCheck(f"{what} has no {'/'.join(cols)} columns")
    at = {c: head.index(c) for c in cols}
    out = []
    for n, row in enumerate(rows[1:], 1):
        if not row.strip():
            continue
        got = row.rstrip("\r").split("\t")
        if len(got) <= max(at.values()):
            raise CannotCheck(f"{what} row {n} has too few columns")
        out.append((n, {c: got[i] for c, i in at.items()}))
    return out


def traced_shas(path):
    """{file: sha256} of a sha256sum file: "scripts/datastash" for the first line ending "/scripts/datastash",
    "scripts/parts/<p>.py" for the first line ending "/scripts/parts/<p>.py"."""
    out = {}
    with open(path, "rb") as f:
        for line in f.read().decode("utf-8", "replace").splitlines():
            got = line.strip().split(None, 1)
            if len(got) == 2:
                tail = re.search(r"/(scripts/datastash|scripts/parts/[A-Za-z0-9_-]+\.py)$", got[1].lstrip("*"))
                if tail:
                    out.setdefault(tail[1], got[0].lower())
    if "scripts/datastash" not in out:
        raise CannotCheck("--trace-hash names no scripts/datastash")
    return out


def traced_sha(path):
    return traced_shas(path)["scripts/datastash"]


def check(args):
    try:
        main_bytes, manifest, reader, _parts = ra.on_disk(args.script)
        prog, _names = ra.program(main_bytes, manifest, reader)
    except (ra.LayoutError, OSError) as e:
        raise CannotCheck(f"layout: {e}")
    try:
        tree = ast.parse(prog)
    except SyntaxError as e:
        raise CannotCheck(f"program does not parse: line {e.lineno or 0}")
    except ValueError:
        raise CannotCheck("program does not parse: line 0")
    calls = read_tsv(args.calls, ("caller", "callee"), "--calls")
    mapped = set()
    if args.map_edges:
        for n, r in read_tsv(args.map_edges, ("caller", "callee", "source"), "--map-edges"):
            if r["source"] not in SOURCES:
                raise CannotCheck(f"--map-edges row {n}: source '{r['source']}' is not one of {', '.join(SOURCES)}")
            mapped.add((r["caller"], r["callee"]))
    stale = False
    if args.trace_hash and not _names:
        traced, ours = traced_sha(args.trace_hash), hashlib.sha256(prog).hexdigest()
        if traced != ours:
            stale = True
            print(f"crosscheck: stale trace: trace base {traced[:12]} != map base {ours[:12]}")
    elif args.trace_hash:
        traced = traced_shas(args.trace_hash)
        for file, data in [("scripts/datastash", main_bytes)] + [(f"scripts/parts/{n}.py", reader(n)) for n in _names]:
            ours = hashlib.sha256(data).hexdigest()
            if traced.get(file) != ours:
                stale = True
                print(f"crosscheck: stale trace: {file} trace {traced.get(file, 'none')[:12]} != map {ours[:12]}")
    top, edges = static_map(tree)
    bad = [(n, r) for n, r in calls if r["caller"] not in top or r["callee"] not in top]
    if bad:
        for n, r in bad:
            print(f"crosscheck: unresolved {r['caller']} -> {r['callee']} (trace row {n})")
        raise CannotCheck(f"{len(bad)} trace edges name no top-level name of the program")
    static = from_map = 0
    missing = []
    for n, r in calls:
        if r["callee"] in edges.get(r["caller"], ()):
            static += 1
        elif (r["caller"], r["callee"]) in mapped:
            from_map += 1
        else:
            missing.append((n, r))
            print(f"crosscheck: missing {r['caller']} -> {r['callee']} (trace row {n})")
    if missing or stale:
        print(f"crosscheck: FAILED: {len(missing)} of {len(calls)} trace edges missing from the map"
              + ("; the trace is not at the map's base" if stale else ""))
        return 1
    print(f"crosscheck: ok: {len(calls)} trace edges, all in the map ({static} static, {from_map} from map edges)")
    return 0


def main(argv=None):
    ap = Parser(prog="crosscheck", description="Every trace call edge must be in the map.")
    ap.add_argument("--script", required=True)
    ap.add_argument("--calls", required=True)
    ap.add_argument("--map-edges")
    ap.add_argument("--trace-hash")
    args = ap.parse_args(argv)
    for k in ("script", "calls", "map_edges", "trace_hash"):
        p = getattr(args, k)
        if p is None:
            continue
        setattr(args, k, os.path.abspath(p))
        if not os.path.isfile(getattr(args, k)):
            print(f"crosscheck: refused: no such file: {getattr(args, k)}")
            return 3
    try:
        return check(args)
    except CannotCheck as e:
        print(f"crosscheck: cannot check: {e}")
        return 4


if __name__ == "__main__":
    sys.exit(main())
