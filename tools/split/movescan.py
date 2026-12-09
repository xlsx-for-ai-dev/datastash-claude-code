#!/usr/bin/env python3
"""movescan.py --script MAIN [--names N1,N2,...] (XLI-762, split tools; stdlib only). Exit codes: 0 ok, 1 a check
failed, 3 refused, 4 cannot check.

The moved-code scan: code that would behave differently once it runs from a part (scripts/parts/<name>.py, exec'd into
the main script's globals at its `_part("<name>")` line) than from the main file. Three rules, over the python AST of
the main file and of every part its parts/MANIFEST lists (reassemble.py's layout rule), per top-level statement:
- M (__main__): a load of the name `__name__`, the constant "__main__", or an import of `__main__`. In a part, an
  `if __name__ == "__main__":` block runs at the part's line, before the rest of the program is defined.
- L (own line numbers or file): an attribute f_lineno, f_code, f_back, co_filename, co_firstlineno, co_lines,
  co_positions, co_lnotab or __code__; sys._getframe; any use or import of the modules inspect or linecache; the names
  __loader__ or __spec__; open(...), .read_text, .read_bytes or .open with `__file__` anywhere in its arguments or
  receiver. In a part these name the part file and its own lines, not the main file's (or read the main file, which
  no longer holds the code).
- T (traceback parsing): any use or import of the modules traceback or faulthandler; an attribute tb_lineno, tb_frame,
  tb_next, tb_lasti or __traceback__; sys.exc_info, sys.excepthook, sys.last_traceback, sys.last_exc; a str constant
  holding "Traceback (most recent call last)" or 'File "'. A traceback from a part names the part file.
Docstrings (the first statement of the module, a def or a class, when a str constant) are not scanned. A hit = (file,
line, rule, what), one per distinct tuple; file is "main" or "parts/<name>.py", line is that file's own line.

Output: one line per hit, in file order (main first, then parts in MANIFEST order), then line, rule, what:
  "movescan: hit <file>:<line> <rule> <what> (<statement>)", <statement> = the names the top-level statement binds,
  comma-joined, or "line <first line>" when it binds none; then the summary
  "movescan: <H> hits in <S> statements, <P> parts: M <m> L <l> T <t>".
rc 1 when a hit is in a part (code already moved), or when --names is given and a hit is in a main statement that
binds one of those names (the statements a move would cut); the last line is then "movescan: FAILED: <K> hits in moved
or named code (it stays in the main file)". Else rc 0, last line "movescan: ok: no hit in moved or named code".
Refused (rc 3 "movescan: refused: <reason>"): bad arguments, no file at MAIN, a --names name no main statement binds.
Cannot check (rc 4 "movescan: cannot check: <reason>"): the layout (reassemble.py's rule), a file not utf-8, a file
that does not parse."""
import argparse
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

RULES = ("M", "L", "T")
L_ATTRS = {"f_lineno", "f_code", "f_back", "co_filename", "co_firstlineno", "co_lines", "co_positions", "co_lnotab",
           "__code__"}
T_ATTRS = {"tb_lineno", "tb_frame", "tb_next", "tb_lasti", "__traceback__"}
MODULES = {"inspect": "L", "linecache": "L", "traceback": "T", "faulthandler": "T"}
SYS_ATTRS = {"_getframe": "L", "exc_info": "T", "excepthook": "T", "last_traceback": "T", "last_exc": "T"}
T_TEXT = ("Traceback (most recent call last)", 'File "')
OPENERS = {"read_text", "read_bytes", "open"}


class CannotCheck(Exception):
    """rc 4."""


class Refused(Exception):
    """rc 3."""


class Parser(argparse.ArgumentParser):
    """argparse whose usage error exits 3 (refused), never 2."""
    def error(self, message):
        print(f"movescan: refused: {message}")
        sys.exit(3)


def docstrings(tree):
    """ids of the str constants that are docstrings (first statement of the module, a def or a class)."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def has_file(node):
    return any(isinstance(n, ast.Name) and n.id == "__file__" for n in ast.walk(node))


def node_hits(stmt, skip):
    """Distinct (line, rule, what) in one top-level statement."""
    out = set()
    for n in ast.walk(stmt):
        line = getattr(n, "lineno", None)
        if isinstance(n, ast.Name):
            if n.id == "__name__":
                out.add((line, "M", "__name__"))
            elif n.id in MODULES:
                out.add((line, MODULES[n.id], n.id))
            elif n.id in ("__loader__", "__spec__"):
                out.add((line, "L", n.id))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            if n.value == "__main__":
                out.add((line, "M", '"__main__"'))
            for t in T_TEXT:
                if t in n.value:
                    out.add((line, "T", repr(t)))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                top = m.split(".")[0]
                if top == "__main__":
                    out.add((line, "M", "import __main__"))
                elif top in MODULES:
                    out.add((line, MODULES[top], "import " + top))
        elif isinstance(n, ast.Attribute):
            if n.attr in L_ATTRS:
                out.add((line, "L", n.attr))
            elif n.attr in T_ATTRS:
                out.add((line, "T", n.attr))
            elif n.attr in SYS_ATTRS and isinstance(n.value, ast.Name) and n.value.id == "sys":
                out.add((line, SYS_ATTRS[n.attr], "sys." + n.attr))
        elif isinstance(n, ast.Call):
            f = n.func
            opener = (isinstance(f, ast.Name) and f.id == "open") or (isinstance(f, ast.Attribute) and f.attr in OPENERS)
            inside = list(n.args) + [k.value for k in n.keywords] + ([f.value] if isinstance(f, ast.Attribute) else [])
            if opener and any(has_file(a) for a in inside):
                out.add((line, "L", "open(__file__)"))
    return out


def binds(stmt):
    """The names a top-level statement binds, in source order."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    names = []
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split(".")[0] for a in stmt.names]
    targets = stmt.targets if isinstance(stmt, ast.Assign) else (
        [stmt.target] if isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) else [])
    for t in targets:
        for n in ast.walk(t):
            if isinstance(n, ast.Name) and n.id not in names:
                names.append(n.id)
    return names


def files(main):
    """[(label, text)] for main then each listed part, after reassemble's layout checks."""
    try:
        data, manifest, reader, _parts = ra.on_disk(main)
        _program, names = ra.program(data, manifest, reader)
    except ra.LayoutError as e:
        raise CannotCheck(f"layout: {e}")
    out = [("main", data)] + [(f"parts/{n}.py", reader(n)) for n in names]
    try:
        return [(label, b.decode("utf-8")) for label, b in out]
    except UnicodeDecodeError as e:
        raise CannotCheck(f"not utf-8: {e.reason}")


def scan(main):
    """(hits, statements binding each name in main, parts count); hits = [(order, file, line, rule, what, stmt label,
    stmt names)]."""
    hits, bound = [], {}
    labelled = files(main)
    for order, (label, text) in enumerate(labelled):
        try:
            tree = ast.parse(text, filename=label)
        except SyntaxError as e:
            raise CannotCheck(f"{label} does not parse: line {e.lineno}")
        skip = docstrings(tree)
        for stmt in tree.body:
            names = binds(stmt)
            if order == 0:
                for n in names:
                    bound.setdefault(n, []).append(stmt.lineno)
            tag = ",".join(names) if names else f"line {stmt.lineno}"
            for line, rule, what in node_hits(stmt, skip):
                hits.append((order, label, line, rule, what, tag, names, stmt.lineno))
    hits.sort(key=lambda h: (h[0], h[2], RULES.index(h[3]), h[4]))
    return hits, bound, len(labelled) - 1


def main(argv=None):
    ap = Parser(prog="movescan", description="The moved-code scan: __main__, own line numbers or file, tracebacks.")
    ap.add_argument("--script", required=True)
    ap.add_argument("--names")
    args = ap.parse_args(argv)
    want = [n for n in (args.names or "").split(",") if n] if args.names is not None else None
    if args.names is not None and not want:
        print("movescan: refused: --names is empty")
        return 3
    if not os.path.isfile(args.script):
        print(f"movescan: refused: no file {args.script}")
        return 3
    try:
        hits, bound, nparts = scan(args.script)
    except CannotCheck as e:
        print(f"movescan: cannot check: {e}")
        return 4
    unknown = [n for n in want or [] if n not in bound]
    if unknown:
        print(f"movescan: refused: no main statement binds {', '.join(unknown)}")
        return 3
    bad = 0
    for order, label, line, rule, what, tag, names, _first in hits:
        print(f"movescan: hit {label}:{line} {rule} {what} ({tag})")
        if order > 0 or (want and set(names) & set(want)):
            bad += 1
    count = {r: sum(1 for h in hits if h[3] == r) for r in RULES}
    stmts = len({(h[0], h[7]) for h in hits})
    print(f"movescan: {len(hits)} hits in {stmts} statements, {nparts} parts: M {count['M']} L {count['L']} "
          f"T {count['T']}")
    if bad:
        print(f"movescan: FAILED: {bad} hits in moved or named code (it stays in the main file)")
        return 1
    print("movescan: ok: no hit in moved or named code")
    return 0


if __name__ == "__main__":
    sys.exit(main())
