#!/usr/bin/env python3
"""mutate.py: the mutation proof of the selector's set (XLI-842 = XLI-756 Part 2, split tools; stdlib only). Exit: 0 ok,
1 proof failed, 3 refused, 4 cannot check.
  mutate.py run --repo ROOT --out FILE [--area A --name FUNC]
    ROOT = a throwaway git worktree of the plugin repo: HEAD detached and `git status --porcelain` empty (else rc 3,
    "<ROOT> is not a clean detached git worktree"); never a branch's worktree. With --name, one
    planted break: the line `raise RuntimeError("mutate: planted break")` is inserted as the first statement of the
    top-level def FUNC of ROOT's main script (after its docstring, at the body's indent); FUNC must be exactly one
    top-level def (else rc 3). Then test/run-sets.sh install and function run in ROOT with PYTEST_ADDOPTS=ADDOPTS
    (-rA, and a test that runs past 300 s ends its file's process: a break can hang a test) and TMPDIR=FILE.d; the script's bytes are put back (sha256 checked, else rc 4). FILE: "# area A name FUNC" (or
    "# area - name -" with no --name), then one "fail<TAB><test id>" per FAILED or ERROR line of the per-file logs, and
    one "fail<TAB><test file>" per file whose run ended without a summary line, sorted, unique.
  mutate.py compare --sets TSV --base FILE --areas A,B,.. RUN...
    TSV = "area<TAB>test_file" rows (the selector's set; area "*" rows are in every area's set). New fails of a RUN =
    its fail ids not in BASE's. Per RUN in order: none -> "mutate: area A FUNC: fails nothing (replaced)"; else
    "mutate: area A FUNC: <n> new failing tests in <m> files, all in the selector's set (<s> files)" or "mutate: area
    A FUNC: <k> files outside the selector's set: f1, f2" (sorted, ", "-joined). The
    counting run of an area is its last run; earlier runs of that area must fail nothing. Last line: "mutate: ok: <N>
    areas, every failing test in the selector's set" rc 0, or "mutate: FAILED: <reasons>" rc 1 (reasons: "area A has no
    counting break", "area A has <k> files outside", "area A: a break that failed tests was replaced")."""
import argparse
import ast
import glob
import hashlib
import os
import re
import subprocess
import sys

BREAK = 'raise RuntimeError("mutate: planted break")'
ADDOPTS = "-rA -o faulthandler_timeout=300 -o faulthandler_exit_on_timeout=true"
OUTCOME = re.compile(r"^(FAILED|ERROR) (\S+)")
SUMMARY = re.compile(r"(passed|failed|error|skipped|no tests ran).* in [0-9.]+s")


class Refused(Exception):
    """rc 3."""


class CannotCheck(Exception):
    """rc 4."""


def plant(text, name):
    tree = ast.parse(text)
    hits = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if len(hits) != 1:
        raise Refused(f"{len(hits)} top-level defs named {name}")
    body = hits[0].body
    first = body[0]
    doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
    at = body[1] if doc and len(body) > 1 else first
    lines = text.split("\n")
    if doc and len(body) == 1:
        i, indent = first.end_lineno, " " * first.col_offset
    else:
        i, indent = at.lineno - 1, " " * at.col_offset
    lines.insert(i, indent + BREAK)
    return "\n".join(lines)


def run_sets(root, out):
    logs = out + ".d"
    os.makedirs(logs, exist_ok=True)
    env = dict(os.environ, PYTEST_ADDOPTS=ADDOPTS, TMPDIR=logs)
    for s in ("install", "function"):
        subprocess.run(["bash", "test/run-sets.sh", s], cwd=root, env=env, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    fails = set()
    for log in glob.glob(os.path.join(logs, "tmp.*", "*.py.log")):
        with open(log, encoding="utf-8", errors="replace") as f:
            text = f.read()
        ids = [m.group(2) for m in map(OUTCOME.match, text.splitlines()) if m]
        fails.update(ids)
        if not SUMMARY.search(text):
            fails.add("test/" + os.path.basename(log)[:-len(".log")])
    return fails


def cmd_run(a):
    root = os.path.abspath(a.repo)
    st = subprocess.run(["git", "-C", root, "status", "--porcelain"], capture_output=True, text=True)
    br = subprocess.run(["git", "-C", root, "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True)
    if st.returncode != 0 or st.stdout.strip() or br.returncode == 0:
        raise Refused(f"{root} is not a clean detached git worktree")
    script = os.path.join(root, "plugins", "datastash", "scripts", "datastash")
    with open(script, "rb") as f:
        before = f.read()
    try:
        if a.name:
            with open(script, "w", encoding="utf-8") as f:
                f.write(plant(before.decode("utf-8"), a.name))
        fails = run_sets(root, os.path.abspath(a.out))
    finally:
        with open(script, "wb") as f:
            f.write(before)
    with open(script, "rb") as f:
        if hashlib.sha256(f.read()).digest() != hashlib.sha256(before).digest():
            raise CannotCheck("the script was not put back")
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(f"# area {a.area or '-'} name {a.name or '-'}\n")
        f.writelines(f"fail\t{t}\n" for t in sorted(fails))
    print(f"mutate: run: area {a.area or '-'} {a.name or '-'}: {len(fails)} failing")
    return 0


def read_run(path):
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    m = re.fullmatch(r"# area (\S+) name (\S+)", lines[0]) if lines else None
    if not m:
        raise CannotCheck(f"{path}: no '# area A name FUNC' line")
    return m.group(1), m.group(2), {x.split("\t", 1)[1] for x in lines[1:] if x.startswith("fail\t")}


def cmd_compare(a):
    sets = {}
    with open(a.sets, encoding="utf-8") as f:
        for row in f.read().splitlines()[1:]:
            if row.strip():
                k, tf = row.split("\t")[:2]
                sets.setdefault(k, set()).add(tf)
    every = sets.pop("*", set())
    sets = {k: v | every for k, v in sets.items()}
    _ba, _bn, base = read_run(a.base)
    areas = a.areas.split(",")
    last, bad = {}, []
    for path in a.run:
        area, name, fails = read_run(path)
        new = fails - base
        files = {t.split("::")[0] for t in new}
        if area in last and last[area][1]:
            bad.append(f"area {area}: a break that failed tests was replaced")
        if not new:
            print(f"mutate: area {area} {name}: fails nothing (replaced)")
            last[area] = (name, 0, set())
            continue
        out = sorted(files - sets.get(area, set()))
        if out:
            print(f"mutate: area {area} {name}: {len(out)} files outside the selector's set: {', '.join(out)}")
        else:
            print(f"mutate: area {area} {name}: {len(new)} new failing tests in {len(files)} files, all in the "
                  f"selector's set ({len(sets.get(area, ()))} files)")
        last[area] = (name, len(new), set(out))
    for area in areas:
        if area not in last or not last[area][1]:
            bad.append(f"area {area} has no counting break")
        elif last[area][2]:
            bad.append(f"area {area} has {len(last[area][2])} files outside")
    if bad:
        print("mutate: FAILED: " + "; ".join(bad))
        return 1
    print(f"mutate: ok: {len(areas)} areas, every failing test in the selector's set")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mutate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--repo", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--area")
    r.add_argument("--name")
    c = sub.add_parser("compare")
    c.add_argument("--sets", required=True)
    c.add_argument("--base", required=True)
    c.add_argument("--areas", required=True)
    c.add_argument("run", nargs="+")
    a = ap.parse_args(argv)
    try:
        return cmd_run(a) if a.cmd == "run" else cmd_compare(a)
    except Refused as e:
        print(f"mutate: refused: {e}")
        return 3
    except CannotCheck as e:
        print(f"mutate: cannot check: {e}")
        return 4


if __name__ == "__main__":
    sys.exit(main())
