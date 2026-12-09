#!/usr/bin/env python3
"""planner.py plan|apply (XLI-862, Phase 2 splitter part B; stdlib only). Exit codes: 0 ok, 1 a check failed,
3 refused, 4 cannot check, 5 apply stopped after runs moved.

planner.py plan --script MAIN --place TSV --baseline JSON --component X --name NAME --out PLAN [--tests DIR]
  [--min-lines N]
- Reads MAIN's own top-level statements (python ast; a statement spans its first decorator line to its end) and the
  placement TSV by NAME (columns name, component; lines are ignored). X is one of W H G L S I P U R A N T Q E M F
  (K moves last, C stays in main: owner ruling D1): else rc 3.
- A statement is a CANDIDATE when it is a def, class or assignment whose bound names are all placed X and none of
  these KEEP reasons holds (first that holds, in this order; counted only for statements binding a name placed X):
  "compound" (if/try/for/while/with/match), "import", "no name" (binds nothing), "exec" (binds a name an exec defines
  or runs, or calls exec/eval), "twice" (a bound name has 2 or more top-level binding sites in the whole program,
  bindcheck's inventory), "unplaced" (a bound name is not in the TSV), "two components", "key" (a keyscan K1/K2/R hit
  on its lines).
- RUNS: each maximal sequence of candidates next to each other in MAIN's body. A run's lines: from its first
  statement, up over the comment lines directly above it (stopping at a blank line, a non-comment line or a "# ---"
  marker), to its last statement's last line; the lines between its statements go with it. A run shorter than
  --min-lines (default 20) stays in main (kept "short run"). One run = one part, named NAME, NAME_2, NAME_3 ... in
  main order; its load point is the run's first line (move.py's rule).
- Writes PLAN (JSON): tool, script_sha256, component, place and baseline (absolute paths), name, min_lines,
  lines_before, lines_after, runs [{part, start, end, lines, sha256, statements [[first, last, names]], tests}], kept
  {reason: [[first, last, names]]}. tests = the DIR/test_*.py files that use a name the run binds (cycles.py's rule).
  Prints "planner: X: <r> runs, <s> statements, <l> lines leave main (<before> -> <after> lines)", "planner: kept in
  main: <reason> <n>, ...", "planner: placement: <u> top-level names not in TSV" and one line per run. rc 0.
- Refused (rc 3), nothing written: a bad name, a missing file, PLAN inside dirname(MAIN), a part name already used.
  Cannot check (rc 4): layout, parse, keyscan or inventory errors.

planner.py apply --script MAIN --plan PLAN --logs DIR [--tests DIR]   (there is no --ruling: rule 4 (d))
- rc 3, nothing moved, when MAIN's sha256 is not the plan's ("stale plan"), the plan has no run, DIR is not new/empty
  or is inside dirname(MAIN), or the plan's runs (part, start, end, lines, sha256, statements) and component are not
  what plan makes of MAIN now from the plan's own place, baseline, name and min_lines ("not what plan makes": a hand
  edit, a padded statement list, a wrong component or a key statement). Copies MAIN and its parts folder into
  DIR/base, then runs move.py area for each run, last run first (log DIR/<part>.json); a failing run stops it (its
  rc while no run has moved, else rc 5 and "runs moved: <k>"; the card restores the worktree with git). Then
  proof.py, reassemble.py --check and cycles.py --base
  --place <the plan's place> (--tests passed), each as python3 -I. Prints "planner: lines left in main: <n> (was
  <m>, -<k>)". rc = the first nonzero rc of the three; else 1 ("planner: FAIL: cycles did not say (d) equal") unless
  cycles printed "cycles: ok: (d) equal"; else 0. A plan file that cannot be read: rc 3."""
import argparse
import ast
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bindcheck as bc  # noqa: E402
import cycles  # noqa: E402
import keyscan as ks  # noqa: E402
import move  # noqa: E402
import reassemble as ra  # noqa: E402

MOVABLE = "W H G L S I P U R A N T Q E M F".split()
KEEP = ("compound", "import", "no name", "exec", "twice", "unplaced", "two components", "key", "short run")
COMPOUND = (ast.If, ast.Try, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, getattr(ast, "Match", ast.If),
            getattr(ast, "TryStar", ast.Try))


class Stop(Exception):
    def __init__(self, rc, msg):
        super().__init__(msg)
        self.rc = rc


def bound(st):
    if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [st.name]
    if isinstance(st, (ast.Assign, ast.AugAssign)) or (isinstance(st, ast.AnnAssign) and st.value is not None):
        return sorted({n for t in getattr(st, "targets", None) or [st.target] for n in bc.stored(t)})
    return []


def calls_exec(node):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("exec", "eval")
               for n in ast.walk(node))


def keep_reason(st, names, place, side, exec_names, rules, lines):
    if isinstance(st, COMPOUND):
        return "compound"
    if isinstance(st, (ast.Import, ast.ImportFrom)):
        return "import"
    if not names:
        return "no name"
    if calls_exec(st) or exec_names & set(names):
        return "exec"
    if any(len(side.sites.get(n, [])) > 1 for n in names):
        return "twice"
    if any(n not in place for n in names):
        return "unplaced"
    if len({place[n] for n in names}) > 1:
        return "two components"
    a, b = move.span(st)
    if ks.hits(lines[a - 1:b], rules, a):
        return "key"
    return None


def first_line(text, a, floor):
    """The run's first line: a, moved up over the comment lines directly above it (never to floor or above)."""
    while a - 1 > floor:
        s = text[a - 2].strip()
        if not s.startswith("#") or s.startswith("# ---"):
            break
        a -= 1
    return a


def compute(a):
    """(the plan dict, the number of top-level names not in the TSV) for args a; writes nothing."""
    if a.component not in MOVABLE:
        raise Stop(3, f"component {a.component!r} is not one of {' '.join(MOVABLE)} (K moves last, C stays: D1)")
    for p in (a.script, a.place, a.baseline):
        if not os.path.isfile(p):
            raise Stop(3, f"no such file: {p}")
    if a.out and os.path.realpath(a.out).startswith(os.path.realpath(os.path.dirname(os.path.abspath(a.script))) +
                                                    os.sep):
        raise Stop(3, f"the plan {a.out} is inside the script's folder")
    with open(a.place, encoding="utf-8") as f:
        place = {r["name"]: r["component"] for r in csv.DictReader(f, delimiter="\t")}
    try:
        side = bc.Side(a.script)
        data = ra.read(a.script)
        tree = ast.parse(data)
        text = [x.decode("utf-8").rstrip("\n") for x in ra.nl_lines(data)]
        rules = ks.load(os.path.abspath(a.script), a.baseline)[4]
    except (OSError, ra.LayoutError, bc.CannotCheck, ks.CannotCheck, SyntaxError, UnicodeDecodeError) as e:
        raise Stop(4, str(e))
    exec_names = {n for n, s in side.sites.items() if any(k == "exec" for k, *_ in s)}
    exec_names |= {c.args[0].id for c in ast.walk(tree) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                   and c.func.id in ("exec", "eval") and c.args and isinstance(c.args[0], ast.Name)}
    runs, kept, cur, prev_end = [], {}, None, 0
    for st in tree.body:
        names = bound(st)
        why = keep_reason(st, names, place, side, exec_names, rules, text)
        s, e = move.span(st)
        if why is None and all(place[n] == a.component for n in names):
            if cur is None:
                cur = {"start": first_line(text, s, prev_end), "statements": []}
                runs.append(cur)
            cur["end"] = e
            cur["statements"].append([s, e, names])
        else:
            cur = None
            if why and any(place.get(n) == a.component for n in names):
                kept.setdefault(why, []).append([s, e, names])
        prev_end = e
    taken = set(ra.manifest_names(ra.on_disk(a.script)[1]))
    roots = cycles.test_roots(a.tests, set(side.sites))
    for r in [r for r in runs if r["end"] - r["start"] + 1 < a.min_lines]:
        runs.remove(r)
        kept.setdefault("short run", []).extend(r["statements"])
    lines = ra.nl_lines(data)
    for i, r in enumerate(runs, 1):
        r["part"] = a.name if i == 1 else f"{a.name}_{i}"
        if r["part"] in taken or not re.fullmatch(r"[a-z][a-z0-9_]*", r["part"]):
            raise Stop(3, f"part name {r['part']!r} is taken or not [a-z][a-z0-9_]*")
        r["lines"] = r["end"] - r["start"] + 1
        r["sha256"] = hashlib.sha256(b"".join(lines[r["start"] - 1:r["end"]])).hexdigest()
        mine = {n for st in r["statements"] for n in st[2]}
        r["tests"] = sorted(t for t, u in roots.items() if u & mine)
    gone = sum(r["lines"] - 1 for r in runs)
    keys = ("part", "start", "end", "lines", "sha256", "statements", "tests")
    out = {"tool": "planner 1", "script_sha256": hashlib.sha256(data).hexdigest(), "component": a.component,
           "place": os.path.abspath(a.place), "baseline": os.path.abspath(a.baseline), "name": a.name,
           "min_lines": a.min_lines, "lines_before": len(lines), "lines_after": len(lines) - gone,
           "runs": [{k: r[k] for k in keys} for r in runs], "kept": kept}
    return out, sum(1 for n in side.sites if n not in place)


def plan(a):
    out, unplaced = compute(a)
    runs, kept, before, after = out["runs"], out["kept"], out["lines_before"], out["lines_after"]
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    print(f"planner: {a.component}: {len(runs)} runs, {sum(len(r['statements']) for r in runs)} statements, "
          f"{sum(r['lines'] for r in runs)} lines leave main ({before} -> {after} lines)")
    print("planner: kept in main: " + (", ".join(f"{k} {len(kept[k])}" for k in KEEP if k in kept) or "none"))
    print(f"planner: placement: {unplaced} top-level names not in {a.place}")
    for r in runs:
        print(f"planner: run {r['part']} lines {r['start']}-{r['end']} ({r['lines']} lines, "
              f"{len(r['statements'])} statements, {len(r['tests'])} test files)")
    return 0


def tool(name, *args):
    p = subprocess.run([sys.executable, "-I", os.path.join(HERE, name + ".py"), *args], capture_output=True, text=True)
    print((p.stdout + p.stderr).rstrip())
    return p.returncode, p.stdout


def apply(a):
    with open(a.plan, encoding="utf-8") as f:
        p = json.load(f)
    data = ra.read(a.script)
    folder = os.path.dirname(os.path.abspath(a.script))
    if data is None or hashlib.sha256(data).hexdigest() != p["script_sha256"]:
        raise Stop(3, "stale plan: the script is not the plan's base")
    if not p["runs"]:
        raise Stop(3, "the plan has no run")
    if (os.path.exists(a.logs) and os.listdir(a.logs)) or \
            os.path.realpath(a.logs).startswith(os.path.realpath(folder) + os.sep):
        raise Stop(3, f"{a.logs} is not a new or empty folder outside {folder}")
    fresh, _u = compute(argparse.Namespace(script=a.script, out=None, tests=None, **{
        k: p[k] for k in ("place", "baseline", "component", "name", "min_lines")}))
    same = ("part", "start", "end", "lines", "sha256", "statements")
    if [{k: r[k] for k in same} for r in p["runs"]] != [{k: r[k] for k in same} for r in fresh["runs"]]:
        raise Stop(3, f"the plan's runs are not what plan makes of {a.script} now (a hand edit?)")
    base = os.path.join(a.logs, "base", os.path.basename(a.script))
    os.makedirs(os.path.dirname(base))
    shutil.copy2(a.script, base)
    if os.path.isdir(os.path.join(folder, "parts")):
        shutil.copytree(os.path.join(folder, "parts"), os.path.join(a.logs, "base", "parts"))
    for done, r in enumerate(reversed(p["runs"])):
        rc = move.area(a.script, r["start"], r["end"], r["part"], os.path.join(a.logs, r["part"] + ".json"))
        if rc:
            print(f"planner: stopped at run {r['part']} (rc {rc}); runs moved: {done}; restore the worktree with git")
            return 5 if done else rc
    sys.stdout.flush()
    got = [tool("proof", "--base", base, "--head", a.script, "--plan", a.plan),
           tool("reassemble", "--script", a.script, "--check", base),
           tool("cycles", "--base", base, "--script", a.script, "--place", p["place"],
                *(["--tests", a.tests] if a.tests else []))]
    left = len(ra.nl_lines(ra.read(a.script)))
    print(f"planner: lines left in main: {left} (was {p['lines_before']}, -{p['lines_before'] - left})")
    rc = next((r for r, _o in got if r), 0)
    if not rc and "cycles: ok: (d) equal" not in got[2][1]:
        print("planner: FAIL: cycles did not say (d) equal")
        rc = 1
    return rc


def main(argv=None):
    ap = ra.Parser(prog="planner", description="Plan and apply a Phase 2 move of one component.")
    sub = ap.add_subparsers(dest="mode", required=True, parser_class=ra.Parser)
    pl = sub.add_parser("plan")
    for o in ("--script", "--place", "--baseline", "--component", "--name", "--out"):
        pl.add_argument(o, required=True)
    pl.add_argument("--min-lines", type=int, default=20)
    ag = sub.add_parser("apply")
    for o in ("--script", "--plan", "--logs"):
        ag.add_argument(o, required=True)
    for s in (pl, ag):
        s.add_argument("--tests")
    a = ap.parse_args(argv)
    try:
        return plan(a) if a.mode == "plan" else apply(a)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"planner: refused: {e}")
        return 3
    except Stop as e:
        print(f"planner: {'refused' if e.rc == 3 else 'cannot check'}: {e}")
        return e.rc


if __name__ == "__main__":
    sys.exit(main())
