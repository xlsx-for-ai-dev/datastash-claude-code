#!/usr/bin/env python3
"""proof.py --base MAIN_B --head MAIN_H --plan PLAN (XLI-860, split tools; stdlib only). The byte proof of one planned
move, separate from the planner and move.py (it imports neither). Exit codes: 0 ok, 1 a check failed, 3 refused,
4 cannot check. Layouts are read by reassemble's rule (main, MANIFEST, parts/<name>.py).
- PLAN (JSON, the format XLI-862's planner writes): script_sha256 (MAIN_B's sha256) and runs [{part, start, end,
  sha256, statements}] (start..end: MAIN_B's 1-based \\n lines; sha256 of those bytes; statements: one entry per moved
  top-level statement); other keys are not read.
- P0: MAIN_B's sha256 is the plan's script_sha256 (else the one finding "P0: base is not the plan's base"). Runs must
  lie in MAIN_B, not overlap and have new part names, else rc 3.
- P1 parts: head's MANIFEST = base's names plus exactly the plan's parts; every base part is byte-equal in head.
- P2 each run: head parts/<part>.py is byte-equal to MAIN_B's \\n lines start..end, and its sha256 is the plan's.
- P3 main: MAIN_H is byte-equal to MAIN_B with each run's lines replaced by the one line _part("<part>")\\n.
- P4 census: over all files of a side (main, then each part), each top-level statement's exact text (first decorator
  line to last line, whole \\n lines), _part lines left out: base and head hold the same texts the same number of
  times. "proof: lost statement <file>:<line>" (in base, not in head) and "proof: extra statement <file>:<line>" (in
  head beyond base: doubled, new or reformatted).
- P5 order: head's MANIFEST lists its parts in the order of their _part lines in MAIN_H, and the head program with
  each part pasted at its _part line (reassemble's rule) is byte-equal to the base program pasted the same way, so
  every statement runs in its old place and order.
- One "proof: <check>: <what>" line per finding, then "proof: FAIL: <n> findings" rc 1, or "proof: ok: <r> runs,
  <s> statements byte-equal; main = base less <r> runs plus <r> load lines; census <c> statements; order kept" rc 0.
  A missing file or a plan that cannot be read: rc 3. A file that does not parse or a layout error: rc 4."""
import ast
import collections
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402


def files(main):
    """([(label, bytes)] of a layout: main, then each MANIFEST part), the part names, the whole program's bytes."""
    data, manifest, reader, _p = ra.on_disk(main)
    names = ra.manifest_names(manifest)
    got = [("main", data)] + [(f"parts/{n}.py", reader(n)) for n in names]
    if any(b is None for _l, b in got):
        raise ra.LayoutError("a listed part file is missing")
    return got, names, ra.program(data, manifest, reader)[0]


def census(side):
    """Counter of top-level statement texts, with {text: first (file, line)}."""
    count, where = collections.Counter(), {}
    for label, data in side:
        lines = ra.nl_lines(data)
        for st in ast.parse(data).body:
            a = min([st.lineno] + [d.lineno for d in getattr(st, "decorator_list", [])])
            seg = b"".join(lines[a - 1:st.end_lineno])
            if ra.part_name(seg) is None:
                count[seg] += 1
                where.setdefault(seg, (label, a))
    return count, where


def prove(base_main, head_main, plan):
    base, bnames, bprog = files(base_main)
    head, hnames, hprog = files(head_main)
    bmain, hmain = base[0][1], head[0][1]
    if hashlib.sha256(bmain).hexdigest() != plan["script_sha256"]:
        return ["P0: base is not the plan's base"], 0
    blines = ra.nl_lines(bmain)
    runs = sorted(plan["runs"], key=lambda r: r["start"])
    for r, nxt in zip(runs, runs[1:] + [None]):
        if not 1 <= r["start"] <= r["end"] <= len(blines) or (nxt and nxt["start"] <= r["end"]) or r["part"] in bnames:
            raise ValueError(f"run {r['part']} lines {r['start']}-{r['end']} is out of range, overlaps or exists")
    out = []
    if sorted(hnames) != sorted(bnames + [r["part"] for r in runs]):
        out.append(f"P1: head parts {sorted(hnames)} are not base parts plus the plan's")
    hd = dict(head)
    out += [f"P1: base part {l} changed" for l, b in base[1:] if hd.get(l) != b]
    want, at = [], 0
    for r in runs:
        cut = b"".join(blines[r["start"] - 1:r["end"]])
        got = hd.get(f"parts/{r['part']}.py")
        if got != cut or hashlib.sha256(cut).hexdigest() != r["sha256"]:
            o = len(os.path.commonprefix([cut, got or b""]))
            out.append(f"P2: part {r['part']} is not base lines {r['start']}-{r['end']} (byte {o})")
        want += blines[at:r["start"] - 1] + [f'_part("{r["part"]}")\n'.encode()]
        at = r["end"]
    want = b"".join(want + blines[at:])
    if want != hmain:
        line = want[:len(os.path.commonprefix([want, hmain]))].count(b"\n") + 1
        out.append(f"P3: main differs from base less the runs at line {line}")
    (cb, wb), (ch, wh) = census(base), census(head)
    out += [f"P4: lost statement {wb[s][0]}:{wb[s][1]}" for s in sorted((cb - ch), key=lambda s: wb[s])]
    out += [f"P4: extra statement {wh[s][0]}:{wh[s][1]}" for s in sorted((ch - cb), key=lambda s: wh[s])]
    order = [n for n in map(ra.part_name, ra.nl_lines(hmain)) if n is not None]
    if order != hnames:
        out.append(f"P5: MANIFEST order {hnames} is not the _part line order {order}")
    if hprog != bprog:
        line = bprog[:len(os.path.commonprefix([bprog, hprog]))].count(b"\n") + 1
        out.append(f"P5: the program differs from the base program at line {line}")
    moved = sum(1 for r in runs for _ in r["statements"])
    return out, (len(runs), moved, sum(ch.values()))


def main(argv=None):
    ap = ra.Parser(prog="proof", description="Prove one planned move byte for byte.")
    for o in ("--base", "--head", "--plan"):
        ap.add_argument(o, required=True)
    a = ap.parse_args(argv)
    try:
        with open(a.plan, encoding="utf-8") as f:
            plan = json.load(f)
        out, n = prove(a.base, a.head, plan)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"proof: refused: {e}")
        return 3
    except (ra.LayoutError, SyntaxError) as e:
        print(f"proof: cannot check: {e}")
        return 4
    for line in out:
        print(f"proof: {line}")
    if out:
        print(f"proof: FAIL: {len(out)} findings")
        return 1
    print(f"proof: ok: {n[0]} runs, {n[1]} statements byte-equal; main = base less {n[0]} runs plus {n[0]} load "
          f"lines; census {n[2]} statements; order kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
