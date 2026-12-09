"""The made-up program the Phase 2 proof and cycle tests (test/test_split_proof.py, XLI-860) move, prove and count.

make(root, cycle=False) writes <root>/prog/main (mode 0755), <root>/place.tsv and <root>/tests/test_fx.py, and returns
their paths as a dict (main, place, tests). Moves are made with tools/split/move.py (unchanged) from hand-written
plans in the format of ops/plans/xli-860-plan.md Plan v2 section 3 (the format XLI-862's planner will write).
- Components by place.tsv: G (x_one, x_two, X_LIMIT, x_three, x_key, x_twice, CODE, x_exec, x_four), L (y_one),
  C (read_key, KEY_FUNC_RE), K (os, re). `unplaced_one` is in no row: the node "?".
- G_RUNS: the three runs of G on the base text: x = lines 13-24 (comment 13, x_one, x_two, X_LIMIT), x_2 = 31-33
  (comment 31, x_three), x_3 = 50-51 (x_four). After them main has 58 - 11 - 2 - 1 = 44 lines and y_one is at 16-17
  (L_RUNS_AFTER_G).
- The (d) edges of the base, worked from the text: C -> K (KEY_FUNC_RE uses re), L -> G (y_one uses x_one), G -> K
  (x_three uses os), G -> C (x_key uses read_key), ? -> K (unplaced_one uses os), ? -> G (the __main__ block),
  test test_fx.py -> G and -> L (ds.x_one, ds.y_one): 8 edges, no group. cycle=True: x_two uses y_one instead of
  x_four, adding G -> L: 9 edges, one group G, L.
- File level after G_RUNS: parts x and x_3 read each other (x_two names x_four, x_four names X_LIMIT): 3 parts,
  2 cyclic in 1 group. cycle=True (x_two names y_one, not x_four): after G_RUNS only x_3 -> x, 0 cyclic; then
  L_RUNS_AFTER_G (part y): x -> y -> x: 4 parts, 2 cyclic in 1 group.
Not a test module. Made-up text; no network; the plugin script is never read."""
import hashlib
import json
import os

LINES = [
    '#!/usr/bin/env python3',                                    # 1
    '"""Proof fixture program (made up)."""',                    # 2
    'import os',                                                 # 3
    'import re',                                                 # 4
    '',                                                          # 5
    'KEY_FUNC_RE = re.compile(r"\\b(?:read_key)\\b")',           # 6
    '',                                                          # 7
    '',                                                          # 8
    'def read_key():',                                           # 9
    '    return "k"',                                            # 10
    '',                                                          # 11
    '# ---- area x ------------------------------------------',  # 12
    '# helper comment for x_one',                                # 13
    'def x_one():',                                              # 14
    '    return x_two() + 1',                                    # 15
    '',                                                          # 16
    '',                                                          # 17
    'def x_two():',                                              # 18
    '    return 2 if x_four else 0',                             # 19
    '',                                                          # 20
    '',                                                          # 21
    'X_LIMIT = (',                                               # 22
    '    5',                                                     # 23
    ')',                                                         # 24
    '',                                                          # 25
    '# ---- area y ------------------------------------------',  # 26
    'def y_one():',                                              # 27
    '    return x_one()',                                        # 28
    '',                                                          # 29
    '',                                                          # 30
    '# x three hugging comment',                                 # 31
    'def x_three():',                                            # 32
    '    return os.sep',                                         # 33
    '',                                                          # 34
    '',                                                          # 35
    'def x_key():',                                              # 36
    '    return read_key()',                                     # 37
    '',                                                          # 38
    '',                                                          # 39
    'def x_twice():',                                            # 40
    '    return 1',                                              # 41
    '',                                                          # 42
    '',                                                          # 43
    'def x_twice():',                                            # 44
    '    return 2',                                              # 45
    '',                                                          # 46
    '',                                                          # 47
    'CODE = "def x_exec():\\n    return 3\\n"',                  # 48
    'exec(CODE)',                                                # 49
    'def x_four():',                                             # 50
    '    return X_LIMIT',                                        # 51
    '',                                                          # 52
    '',                                                          # 53
    'unplaced_one = os.sep',                                     # 54
    '',                                                          # 55
    '',                                                          # 56
    'if __name__ == "__main__":',                                # 57
    '    print(x_one(), x_three(), x_four())',                   # 58
]
PLACE = [("os", "K"), ("re", "K"), ("KEY_FUNC_RE", "C"), ("read_key", "C"), ("x_one", "G"), ("x_two", "G"),
         ("X_LIMIT", "G"), ("y_one", "L"), ("x_three", "G"), ("x_key", "G"), ("x_twice", "G"), ("CODE", "G"),
         ("x_exec", "G"), ("x_four", "G")]
TEST = 'import fx_main as ds\n\n\ndef test_one():\n    assert ds.x_one() == 3 and ds.y_one\n'
G_RUNS = [("x", 13, 24, [[14, 15, ["x_one"]], [18, 19, ["x_two"]], [22, 24, ["X_LIMIT"]]]),
          ("x_2", 31, 33, [[32, 33, ["x_three"]]]),
          ("x_3", 50, 51, [[50, 51, ["x_four"]]])]
L_RUNS_AFTER_G = [("y", 16, 17, [[16, 17, ["y_one"]]])]


def lines(cycle=False):
    got = list(LINES)
    if cycle:
        got[18] = '    return 2 if y_one else 0'
    return [x + "\n" for x in got]


def make(root, cycle=False):
    os.makedirs(os.path.join(root, "prog"), exist_ok=True)
    os.makedirs(os.path.join(root, "tests"), exist_ok=True)
    paths = {k: os.path.join(root, v) for k, v in (("main", "prog/main"), ("place", "place.tsv"), ("tests", "tests"))}
    with open(paths["main"], "wb") as f:
        f.write("".join(lines(cycle)).encode("utf-8"))
    os.chmod(paths["main"], 0o755)
    with open(paths["place"], "w", encoding="utf-8") as f:
        f.write("name\tcomponent\tline\n" + "".join(f"{n}\t{c}\t0\n" for n, c in PLACE))
    with open(os.path.join(paths["tests"], "test_fx.py"), "w", encoding="utf-8") as f:
        f.write(TEST)
    return paths


def plan(base_bytes, component, runs, path):
    """Writes the hand-written plan of runs [(part, start, end, statements)] on base_bytes to path; returns path."""
    lines_ = base_bytes.split(b"\n")[:-1]
    cut = [(p, s, e, st, b"".join(x + b"\n" for x in lines_[s - 1:e])) for p, s, e, st in runs]
    gone = sum(e - s for _p, s, e, _st, _c in cut)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"tool": "hand", "script_sha256": hashlib.sha256(base_bytes).hexdigest(), "component": component,
                   "place": "", "name": runs[0][0], "lines_before": len(lines_), "lines_after": len(lines_) - gone,
                   "runs": [{"part": p, "start": s, "end": e, "lines": e - s + 1,
                             "sha256": hashlib.sha256(c).hexdigest(), "statements": st, "tests": []}
                            for p, s, e, st, c in cut], "kept": {}}, f, indent=1)
    return path
