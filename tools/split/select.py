#!/usr/bin/env python3
"""select.py: the test picker, run in shadow beside every full set run (XLI-757, split tools; stdlib only; it never
skips a test). Exit: 0 ok, 3 refused (bad arguments or inputs), 4 cannot check.
  select.py build --traces DIR --script FILE --areas TSV --out DIR
    From a trace folder (DIR/sets/*.json test-run records), the traced repo's main script FILE and the map's areas.tsv,
    writes OUT/sets.tsv and OUT/names.tsv. sets.tsv: "area<TAB>test_file", first one "*" row per test file of FILE's
    repo (test/test_*.py) whose records never reach the main script (sorted), then one row per (area, file) a file's
    records reach (by area, int, then file). FILE is read as the whole program (its parts pasted back, reassemble.py's
    rule). A record row counts when its file ends /scripts/datastash (not /cli/datastash) or /scripts/parts/<p>.py
    with p a part of FILE's program, with no /test/ part; its line is taken to the program's line; its key (or the
    record's "test") is the test id, the file is the part before "::"; empty keys and "sweep::" keys are skipped; a
    line's area is the areas.tsv row whose start..end holds it.
    names.tsv: "name<TAB>areas" per name bound by a top-level statement of the program (sorted), areas = every area
    whose lines meet a statement binding it (comma-joined, sorted as ints).
  select.py pick --repo ROOT --base REV [--data DIR]
    Prints the picked test files of ROOT's working tree against REV, one per line, sorted. DIR defaults to
    ROOT/tools/split/select. Picked = the "*" files + test files of ROOT not named in sets.tsv (new since the trace) +
    changed or new test/test_*.py files + the sets of the areas the change reaches in the program (the main script,
    parts/MANIFEST and the parts listed on either side; each side read whole, reassemble.py's rule, and each changed
    line taken to its side's program line). A program
    change reaches the areas of each top-level statement that holds a changed line (base side and working-tree side;
    a line between statements reaches the statements on both sides), by the names the statement binds (names.tsv), so
    code that moved since the trace keeps its area; a statement with no known name takes its nearest known neighbours'.
    Any other changed path (a parts/ file listed on neither side included), or a program that does not parse or
    whose layout is broken, picks every test file.
  select.py record --repo ROOT --set NAME --files LIST --failed LIST --rc N [--log DIR]
    Writes one record for a full set run: LIST files hold one test file per line (the set's files; the failing ones).
    The base is $SELECT_BASE, else `git merge-base HEAD refs/remotes/deploy/main`, else none (every file picked).
    Escapes = failing files not picked and not failing in the newest clean record of the same set at the base's head.
    DIR defaults to $SELECT_LOG_DIR, else ~/.local/state/datastash-tests/select. Writes DIR/<UTC time>-<set>-<head12>.tsv
    and appends a row to DIR/index.tsv; prints "select (shadow, nothing skipped): <set> set: picked <p> of <n> files;
    <f> failed; <e> escapes (<record path>)"."""
import argparse
import ast
import bisect
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

MAIN = "plugins/datastash/scripts/datastash"
PARTS = "plugins/datastash/scripts/parts/"
PART_ROW = re.compile(r"/scripts/parts/([A-Za-z0-9_-]+)\.py")
TEST = re.compile(r"test/test_[^/]*\.py")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
INDEX = ["time", "set", "head", "dirty", "base", "base_from", "rc", "mode", "files", "picked", "failed", "escapes",
         "record"]


class Refused(Exception):
    """rc 3."""


def git(root, *args):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    if r.returncode:
        raise Refused(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def bound(stmt):
    """Names a top-level statement binds (a def or class: its own name only)."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {stmt.name}
    out, todo = set(), [stmt]
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
            continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.add(n.id)
        elif isinstance(n, ast.alias):
            out.add((n.asname or n.name).split(".")[0])
        todo.extend(ast.iter_child_nodes(n))
    return out


def units(src):
    """(first line incl. decorators, last line, names) per top-level statement, in order."""
    return [(min([s.lineno] + [d.lineno for d in getattr(s, "decorator_list", [])]), s.end_lineno, bound(s))
            for s in ast.parse(src).body]


def build(a):
    for p in (a.traces, a.script, a.areas):
        if not os.path.exists(p):
            raise Refused(f"no such input: {p}")
    areas = []
    with open(a.areas, encoding="utf-8") as f:
        head = f.readline().rstrip("\n").split("\t")
        for line in f:
            r = dict(zip(head, line.rstrip("\n").split("\t")))
            areas.append((int(r["start"]), int(r["end"]), int(r["k"])))
    areas.sort()
    starts = [s for s, _e, _k in areas]

    def area_of(line):
        i = bisect.bisect_right(starts, line) - 1
        return areas[i][2] if i >= 0 and areas[i][1] >= line else None

    data, manifest, reader, _parts = ra.on_disk(a.script)
    prog, parts, at = ra.line_map(data, manifest, reader)
    sets = collections.defaultdict(set)
    for p in sorted(glob.glob(os.path.join(a.traces, "sets", "*.json"))):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        for key, rows in d.get("keys", {}).items():
            k = key or d.get("test") or ""
            if not k or k.startswith("sweep::"):
                continue
            for fn, _q, line in rows:
                fn = os.path.normpath(fn)
                if "/test/" in fn:
                    continue
                part = PART_ROW.search(fn)
                if fn.endswith("/scripts/datastash") and not fn.endswith("/cli/datastash"):
                    pl = at("", line) if parts else line
                elif part and fn.endswith(part[0]) and part[1] in parts:
                    pl = at(part[1], line)
                else:
                    continue
                ar = area_of(pl) if pl is not None else None
                if ar is not None:
                    sets[ar].add(k.split("::")[0])
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(a.script)))))
    seen = {t for v in sets.values() for t in v}
    always = [t for t in sorted(os.path.relpath(p, repo) for p in glob.glob(os.path.join(repo, "test", "test_*.py")))
              if t not in seen]
    names = collections.defaultdict(set)
    for s, e, ns in units(prog.decode("utf-8")):
        for n in ns:
            names[n].update(k for st, en, k in areas if st <= e and en >= s)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "sets.tsv"), "w", encoding="utf-8", newline="") as f:
        f.write("area\ttest_file\n")
        f.writelines(f"*\t{t}\n" for t in always)
        f.writelines(f"{k}\t{t}\n" for k in sorted(sets) for t in sorted(sets[k]))
    with open(os.path.join(a.out, "names.tsv"), "w", encoding="utf-8", newline="") as f:
        f.write("name\tareas\n")
        f.writelines(f"{n}\t{','.join(map(str, sorted(names[n])))}\n" for n in sorted(names) if names[n])
    print(f"select: build: {sum(len(v) for v in sets.values())} (area, file) rows, {len(sets)} areas, "
          f"{len(seen)} test files, {len(always)} in every set, {sum(1 for v in names.values() if v)} names")


def load(data):
    sets, names = collections.defaultdict(set), {}
    with open(os.path.join(data, "sets.tsv"), encoding="utf-8") as f:
        next(f)
        for line in f:
            k, t = line.rstrip("\n").split("\t")
            sets[k].add(t)
    with open(os.path.join(data, "names.tsv"), encoding="utf-8") as f:
        next(f)
        for line in f:
            n, ks = line.rstrip("\n").split("\t")
            names[n] = set(ks.split(","))
    return sets, names


def show(root, rev, path):
    """path's bytes at rev, or None."""
    r = subprocess.run(["git", "-C", root, "show", f"{rev}:{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def side(root, rev):
    """(units, line map, part names) of the whole program at rev, or in the working tree (rev None)."""
    if rev is None:
        data, manifest, reader, _parts = ra.on_disk(os.path.join(root, MAIN))
    else:
        data, manifest = show(root, rev, MAIN), show(root, rev, PARTS + "MANIFEST")
        if data is None:
            raise OSError(f"no {MAIN} at {rev}")
        manifest = None if manifest is None else manifest.decode("utf-8")

        def reader(name):
            return show(root, rev, PARTS + name + ".py")
    prog, parts, at = ra.line_map(data, manifest, reader)
    return units(prog.decode("utf-8")), at, parts


def script_areas(root, base, names, sides):
    """Areas a change of the program's files reaches (each side's lines mapped to its program's lines)."""
    hit, key = [set(), set()], None
    for line in git(root, "diff", "--no-renames", "-U0", base, "--", MAIN, PARTS).splitlines():
        if line.startswith("diff --git a/"):
            p = line[len("diff --git a/"):].split(" b/")[0]
            key = "" if p == MAIN else p[len(PARTS):-3] if p.startswith(PARTS) and p.endswith(".py") else None
        m = HUNK.match(line)
        if m and key is not None:
            for s, (a, n) in enumerate([(m[1], m[2]), (m[3], m[4])]):
                a, n = int(a), 1 if n is None else int(n)
                at = sides[s][1]
                hit[s].update(x for x in (at(key, k) for k in (range(a, a + n) if n else [a, a + 1])) if x is not None)
    out = set()
    for us, lines in zip((s[0] for s in sides), hit):
        known = [i for i, u in enumerate(us) if any(n in names for n in u[2])]
        for ln in lines:
            i = bisect.bisect_right([u[0] for u in us], ln) - 1
            for j in {i, i + 1} if i < 0 or us[i][1] < ln else {i}:
                if not 0 <= j < len(us):
                    continue
                ks = set().union(*(names.get(n, set()) for n in us[j][2]))
                if not ks:
                    p, q = bisect.bisect_left(known, j) - 1, bisect.bisect_right(known, j)
                    for k in [known[x] for x in (p, q) if 0 <= x < len(known)]:
                        ks |= set().union(*(names.get(n, set()) for n in us[k][2]))
                out |= ks
    return out


def pick(root, base, data):
    """(picked files, mode, why): mode "areas" or "all"."""
    sets, names = load(data)
    tests = sorted(os.path.relpath(p, root) for p in glob.glob(os.path.join(root, "test", "test_*.py")))
    known = set().union(*sets.values())
    picked = set(sets.get("*", set())) | (set(tests) - known)
    why, paths = [], []
    for line in git(root, "diff", "--name-status", "-M", base).splitlines():
        paths.extend(line.split("\t")[1:])
    paths += git(root, "ls-files", "--others", "--exclude-standard").splitlines()
    sides, prog = None, set()
    if any(p == MAIN or p.startswith(PARTS) for p in paths):
        try:
            sides = [side(root, base), side(root, None)]
            prog = {MAIN, PARTS + "MANIFEST"} | {PARTS + n + ".py" for s in sides for n in s[2]}
        except (SyntaxError, OSError, ValueError, ra.LayoutError):
            prog = {MAIN, PARTS + "MANIFEST"}
    done = False
    for p in sorted(set(paths)):
        if p in prog:
            if done:
                continue
            done = True  # the program is read once, at its first changed file
            if sides is None:
                why.append("script does not parse")
            else:
                ks = script_areas(root, base, names, sides)
                why.extend(f"area {k}" for k in sorted(ks, key=int))
                picked |= set().union(*(sets.get(k, set()) for k in ks))
        elif TEST.fullmatch(p):
            picked.add(p)
        else:
            why.append(f"path {p}")
    mode = "all" if any(not w.startswith("area ") for w in why) else "areas"
    return sorted(set(tests) if mode == "all" else picked & set(tests)), mode, why


def record(a):
    root = os.path.abspath(a.repo)
    log = a.log or os.environ.get("SELECT_LOG_DIR") or os.path.expanduser("~/.local/state/datastash-tests/select")
    head = git(root, "rev-parse", "HEAD").strip()
    dirty = "1" if git(root, "status", "--porcelain").strip() else "0"
    base, src = os.environ.get("SELECT_BASE", ""), "env"
    if not base:
        r = subprocess.run(["git", "-C", root, "merge-base", "HEAD", "refs/remotes/deploy/main"],
                           capture_output=True, text=True)
        base, src = (r.stdout.strip(), "merge-base") if r.returncode == 0 else ("", "none")
    base = git(root, "rev-parse", "--verify", f"{base}^{{commit}}").strip() if base else "-"
    files, failed = ([x for x in open(p, encoding="utf-8").read().split("\n") if x] for p in (a.files, a.failed))
    if base == "-":
        picked, mode, why = sorted(files), "all", ["no base"]
    else:
        picked, mode, why = pick(root, base, os.path.join(root, "tools", "split", "select"))
    os.makedirs(log, exist_ok=True)
    idx = os.path.join(log, "index.tsv")
    prior = set()
    if os.path.exists(idx):
        with open(idx, encoding="utf-8") as f:
            rows = [dict(zip(INDEX, x.rstrip("\n").split("\t"))) for x in f if not x.startswith("time\t")]
        for r in reversed(rows):
            if r["set"] == a.set and r["head"] == base and r["dirty"] == "0":
                with open(os.path.join(log, r["record"]), encoding="utf-8") as f:
                    prior = {x.split("\t")[1].rstrip("\n") for x in f if x.startswith("fail\t")}
                break
    inset = sorted(set(picked) & set(files))
    esc = sorted(set(failed) - set(picked) - prior)
    now = datetime.datetime.now(datetime.timezone.utc)
    name = f"{now:%Y%m%dT%H%M%S%fZ}-{a.set}-{head[:12]}.tsv"
    with open(os.path.join(log, name), "w", encoding="utf-8") as f:
        f.write("# select record (XLI-757; shadow: nothing was skipped)\n")
        for k, v in [("set", a.set), ("head", head), ("dirty", dirty), ("base", base), ("base_from", src),
                     ("rc", str(a.rc)), ("mode", mode)]:
            f.write(f"{k}\t{v}\n")
        for k, vs in [("why", why), ("pick", inset), ("fail", sorted(failed)), ("prior", sorted(prior & set(failed))),
                      ("escape", esc)]:
            f.writelines(f"{k}\t{v}\n" for v in vs)
    new = not os.path.exists(idx)
    with open(idx, "a", encoding="utf-8") as f:
        if new:
            f.write("\t".join(INDEX) + "\n")
        f.write("\t".join([f"{now:%Y-%m-%dT%H:%M:%SZ}", a.set, head, dirty, base, src, str(a.rc), mode,
                           str(len(files)), str(len(inset)), str(len(failed)), str(len(esc)), name]) + "\n")
    print(f"select (shadow, nothing skipped): {a.set} set: picked {len(inset)} of {len(files)} files; "
          f"{len(failed)} failed; {len(esc)} escapes ({os.path.join(log, name)})")


def main():
    ap = argparse.ArgumentParser(prog="select.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    for o in ("--traces", "--script", "--areas", "--out"):
        b.add_argument(o, required=True)
    p = sub.add_parser("pick")
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--data")
    r = sub.add_parser("record")
    for o in ("--repo", "--set", "--files", "--failed"):
        r.add_argument(o, required=True)
    r.add_argument("--rc", type=int, required=True)
    r.add_argument("--log")
    a = ap.parse_args()
    try:
        if a.cmd == "build":
            build(a)
        elif a.cmd == "pick":
            root = os.path.abspath(a.repo)
            files, _m, _w = pick(root, git(root, "rev-parse", "--verify", f"{a.base}^{{commit}}").strip(),
                                 a.data or os.path.join(root, "tools", "split", "select"))
            print("\n".join(files))
        else:
            record(a)
    except Refused as e:
        print(f"select: refused: {e}", file=sys.stderr)
        return 3
    except (OSError, ValueError, ra.LayoutError) as e:
        print(f"select: cannot check: {e}", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
