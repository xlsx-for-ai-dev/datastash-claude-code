#!/usr/bin/env python3
"""cycles.py --script MAIN --place TSV [--base MAIN_B] [--tests DIR] (XLI-860 rule 4 (d), split tools; stdlib only).
The component graph of a split program, compared before and after a move. Exit codes: 0 ok, 1 a check failed,
3 refused (usage; there is no --ruling), 4 cannot check (a missing or unreadable file, a layout error, a file that
does not parse, an unresolved exec).
- Layout: main and parts/<name>.py by reassemble's rule; names and binding sites from bindcheck's static inventory
  (Side: def, class, import, assign, for, with, except and exec-bound names, in load order).
- A name's COMPONENT is its row in TSV (columns name, component; read by name, lines ignored); a name not in TSV is
  the fixed node "?". A top-level statement (first decorator line to last line; main's _part lines left out) is
  assigned, wherever its text lives, to the components of the names it binds (a binding site lies in it), or to "?"
  when it binds no name.
- EDGES (the (d) count): X -> Y for each statement of component X that loads (ast Name, anywhere in it) a top-level
  name of component Y != X; and "test <file>" -> Y for each DIR/test_*.py using a name of Y (a Name or X.<name>).
  Tests are roots (edges out only). GROUPS: the strongly connected sets of 2 or more components, "?" and tests left
  out. The count is the edge set; groups follow from it.
- Checks: (d) with --base, MAIN's edge set must EQUAL MAIN_B's ("(d): + X -> Y" / "(d): - X -> Y" per change);
  HOME every part file's statements belong to one component, never "?" ("HOME: part <p> holds <c>, <c>");
  NAME with --base, every top-level name has the same binding sequence (kind, ast of the binding statement) in
  load order on both sides ("NAME: <name> binds differently"). Any finding: rc 1.
- Reported only, never gated: the file-level count (each part a node; an edge to the file of a name's last binding;
  main left out): cyclic parts and groups.
- Prints for MAIN_B (with --base) then MAIN: "cycles: <label>: (d) <e> edges, <g> groups (<c> components); file
  level <p> parts, <f> cyclic in <k> groups" and "cycles: <label>: group <c>, <c>..." per group; then one "cycles:
  <finding>" line per finding and "cycles: FAIL: <n> findings" rc 1, or "cycles: ok: (d) equal, homes one component,
  bindings equal" (without --base: "cycles: ok: homes one component") rc 0."""
import ast
import collections
import csv
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bindcheck as bc  # noqa: E402
import reassemble as ra  # noqa: E402

HUB = "?"


def uses(tree, names):
    """Top-level names a tree loads as a Name, anywhere in it."""
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in names}


def test_roots(tests, names):
    """{test file name: the top-level names it uses (a Name, or X.<name>)} for DIR/test_*.py; a file that does not
    parse is skipped."""
    got = {}
    for path in sorted(glob.glob(os.path.join(tests, "test_*.py"))) if tests else []:
        with open(path, "rb") as f:
            try:
                tree = ast.parse(f.read())
            except SyntaxError:
                continue
        got[os.path.basename(path)] = uses(tree, names) | {
            n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr in names}
    return got


def scc(graph):
    """Strongly connected sets: v and w share one when each reaches the other (a walk per node)."""
    reach = {}
    for v in graph:
        seen, todo = set(), [v]
        while todo:
            for w in graph[todo.pop()] - seen:
                seen.add(w)
                todo.append(w)
        reach[v] = seen
    return sorted({tuple(sorted({v} | {w for w in reach[v] if v in reach[w]})) for v in graph})


def groups(edges, nodes):
    graph = {v: set() for v in nodes}
    for a, b in edges:
        if a in graph and b in graph:
            graph[a].add(b)
    return [g for g in scc(graph) if len(g) > 1]


def count(main, place, tests=None):
    """{"edges", "groups", "homes", "binds", "files"} of the layout of MAIN; place is {name: component}."""
    side = bc.Side(main)
    data, _m, reader, _p = ra.on_disk(main)
    files = {"main": data, **{f"part {p}": reader(p) for p in side.parts}}
    comp = {n: place.get(n, HUB) for n in side.sites}
    at = collections.defaultdict(set)
    for n, sites in side.sites.items():
        for _kind, _sha, f, line in sites:
            at[f, line].add(n)
    edges, homes, fedges = set(), {}, {}
    owner = {n: s[-1][2] for n, s in side.sites.items()}
    for f, b in files.items():
        tree = ast.parse(b)
        fedges[f] = {owner[n] for n in uses(tree, owner)} - {f}
        lines = ra.nl_lines(b)
        for st in tree.body:
            a = min([st.lineno] + [d.lineno for d in getattr(st, "decorator_list", [])])
            if f == "main" and ra.part_name(b"".join(lines[a - 1:st.end_lineno])) is not None:
                continue
            home = {comp[n] for i in range(a, st.end_lineno + 1) for n in at.get((f, i), ())} or {HUB}
            homes.setdefault(f, set()).update(home)
            edges |= {(x, comp[n]) for x in home for n in uses(st, comp) if comp[n] != x}
    for t, u in test_roots(tests, comp).items():
        edges |= {(f"test {t}", comp[n]) for n in u}
    parts = [f for f in files if f != "main"]
    fgroups = groups({(f, g) for f in parts for g in fedges[f]}, parts)
    return {"edges": edges, "groups": groups(edges, set(place.values())), "homes": homes, "files": (
        len(parts), sum(len(g) for g in fgroups), len(fgroups)),
        "binds": {n: [(k, sha) for k, sha, _f, _l in s] for n, s in side.sites.items()}}


def show(label, c):
    p, f, k = c["files"]
    print(f"cycles: {label}: (d) {len(c['edges'])} edges, {len(c['groups'])} groups "
          f"({sum(len(g) for g in c['groups'])} components); file level {p} parts, {f} cyclic in {k} groups")
    for g in c["groups"]:
        print(f"cycles: {label}: group {', '.join(g)}")


def main(argv=None):
    ap = ra.Parser(prog="cycles", description="Compare the component graph of a split program before and after a move.")
    ap.add_argument("--script", required=True)
    ap.add_argument("--place", required=True)
    ap.add_argument("--base")
    ap.add_argument("--tests")
    a = ap.parse_args(argv)
    try:
        with open(a.place, encoding="utf-8") as f:
            place = {r["name"]: r["component"] for r in csv.DictReader(f, delimiter="\t")}
        got = [count(m, place, a.tests) for m in ([a.base] if a.base else []) + [a.script]]
    except (OSError, ra.LayoutError, bc.CannotCheck, SyntaxError, KeyError, UnicodeDecodeError) as e:
        print(f"cycles: cannot check: {e}")
        return 4
    for label, c in zip(["base", "head"] if a.base else ["head"], got):
        show(label, c)
    h, out = got[-1], []
    if a.base:
        b = got[0]
        out += [f"(d): + {x} -> {y}" for x, y in sorted(h["edges"] - b["edges"])]
        out += [f"(d): - {x} -> {y}" for x, y in sorted(b["edges"] - h["edges"])]
        out += [f"NAME: {n} binds differently" for n in sorted(set(b["binds"]) | set(h["binds"]))
                if b["binds"].get(n) != h["binds"].get(n)]
    out += [f"HOME: {f} holds {', '.join(sorted(c))}" for f, c in sorted(h["homes"].items())
            if f != "main" and (len(c) > 1 or HUB in c)]
    for line in out:
        print(f"cycles: {line}")
    if out:
        print(f"cycles: FAIL: {len(out)} findings")
        return 1
    print("cycles: ok: (d) equal, homes one component, bindings equal" if a.base else "cycles: ok: homes one component")
    return 0


if __name__ == "__main__":
    sys.exit(main())
