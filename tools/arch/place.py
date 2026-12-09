#!/usr/bin/env python3
"""PLACE: name-level placement of the plugin program's top-level names into the v7 A components (XLI-754).

    python3 -I tools/arch/place.py --script MAIN --areas TSV --kset FILE --baseline JSON --out DIR [--forced]

Report-only: it reads the program and three inputs and writes four tables; nothing fails closed because of it.
- Program: reassemble.whole(MAIN) (parts-aware), split into its \\n lines and parsed with ast.
- Inventory: every name bound by a top-level statement (incl. if/try/with/for/while bodies): def, class, import,
  assign (tuple, annotated, augmented) and exec(NAME) where NAME is last bound to a str literal. A name's PLACING
  site is its last binding (load order).
- Areas (TSV with k, start, end) map each line to an area; the areas must be exactly the 104 of the component table.
- Placement, in order: 1 kset name -> K; 2 placing site outside areas 0/1/10 -> its area's component; 3 a name with
  an import site -> K; 4 SEED -> W; 5 a keyscan K1/K2/R hit on the placing site's lines -> C; 6 rounds by users
  (each Load in a top-level statement of known component; K users skipped; most users wins, a tie goes to the
  first using line; round 1 "users", later "follow"); 7 anything left -> C ("unused").
  --forced: areas 0/1/10 -> K, everything else by area; prints the two summary lines and writes nothing.
- Refs: each Load of an inventory name in a top-level statement, from the statement's component to the name's;
  ties and door names count refs not into K. Lines go to the one component of the placing sites covering them,
  else to their area's. K closure: every non-import K name names only K names in its binding statements.
- Writes place.tsv, components.tsv, ties.tsv and SOURCE (the sha256 of the program and the three inputs) in --out.
Exit: 0 ok; 1 K closure broken (nothing written); 3 refused (usage, missing file); 4 cannot check. Never 2.
Imports tools/split/keyscan.py (key rules) and reassemble.py (parts layout) as they are."""
import argparse
import ast
import collections
import csv
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'split'))
import keyscan as ks  # noqa: E402
import reassemble as ra  # noqa: E402

COMP = [('K', [0, 1, 10]), ('C', [2, 3, 4]), ('W', [6]), ('H', [11, 14, 15, 23, 93, 103]),
        ('G', [31, 32, 42, 43, 52, 53, 63]), ('L', [30, 34, 41]), ('S', [18, 24, 68, 69, 74, 75]),
        ('I', [22, 57, 58, 59, 60, 77, 97]), ('P', [19, 51, 54, 55, 56, 95]), ('U', [73]), ('R', [17, 96]),
        ('A', [7, 8, 9, 12, 13, 16, 27, 28, 29, 36, 45, 49, 70, 101]), ('N', [20, 21, 46, 47, 50, 76, 78, 79]),
        ('T', [25, 26, 33, 35, 37, 38, 39, 40, 44, 65, 66, 67, 98, 99, 100, 102]), ('Q', [48, 61, 62, 64]),
        ('E', list(range(80, 93)) + [94]), ('M', [5]), ('F', [71, 72])]
ORDER = [c for c, _ in COMP]
A2M = {a: c for c, ar in COMP for a in ar}
SPLIT = set(COMP[0][1])
SEED = {'ApiError': 'W', 'USER_AGENT': 'W', 'VERSION_HEADER': 'W'}
OUT_FILES = 'place.tsv, components.tsv, ties.tsv, SOURCE'


class Stop(Exception):
    """Ends the run with an exit code after printing its lines."""
    def __init__(self, rc, *lines):
        super().__init__(rc)
        self.rc, self.lines = rc, lines


class Parser(argparse.ArgumentParser):
    """argparse whose usage error is a refusal (rc 3), never rc 2."""
    def error(self, message):
        raise Stop(3, f'place: refused: {message}')


def cannot(msg):
    return Stop(4, f'place: cannot check: {msg}')


def parse_args(argv):
    ap = Parser(prog='place')
    for o in ('--script', '--areas', '--kset', '--baseline', '--out'):
        ap.add_argument(o, required=True)
    ap.add_argument('--forced', action='store_true')
    args = ap.parse_args(argv)
    for p in (args.script, args.areas, args.kset, args.baseline):
        if not os.path.isfile(p):
            raise Stop(3, f'place: refused: no such file: {p}')
    return args


def read_spans(path):
    try:
        with open(path, encoding='utf-8') as f:
            spans = [(int(r['start']), int(r['end']), int(r['k'])) for r in csv.DictReader(f, delimiter='\t')]
    except (KeyError, TypeError, ValueError, UnicodeDecodeError):
        raise cannot('areas do not match the component table')
    if sorted(k for _, _, k in spans) != sorted(A2M):
        raise cannot('areas do not match the component table')
    return spans


def load_program(path):
    try:
        prog = ra.whole(path)[0]
    except ra.LayoutError as e:
        raise cannot(f'layout: {e}')
    try:
        text = prog.decode('utf-8')
    except UnicodeDecodeError:
        raise cannot('program does not parse: line 0')
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        raise cannot(f'program does not parse: line {e.lineno or 0}')
    return prog, [x.decode('utf-8').rstrip('\n') for x in ra.nl_lines(prog)], tree


def stored(t):
    return [n.id for n in ast.walk(t) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


def inventory(tree):
    """name -> [(line, end, kind, top statement)] in load order."""
    sites, lits = collections.defaultdict(list), {}

    def walk(body):
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                sites[st.name].append((st.lineno, st.end_lineno, 'class' if isinstance(st, ast.ClassDef) else 'def', st))
            elif isinstance(st, (ast.Import, ast.ImportFrom)):
                for a in st.names:
                    sites[(a.asname or a.name).split('.')[0]].append((st.lineno, st.end_lineno, 'import', st))
            elif isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for t in (st.targets if isinstance(st, ast.Assign) else [st.target]):
                    for n in stored(t):
                        sites[n].append((st.lineno, st.end_lineno, 'assign', st))
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name) \
                        and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                    lits[st.targets[0].id] = st.value.value
            elif isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) and getattr(st.value.func, 'id', '') == 'exec' \
                    and st.value.args and isinstance(st.value.args[0], ast.Name) and st.value.args[0].id in lits:
                try:
                    inner = ast.parse(lits[st.value.args[0].id]).body
                except SyntaxError:
                    raise cannot(f'program does not parse: line {st.lineno}')
                for s2 in inner:
                    if isinstance(s2, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        sites[s2.name].append((st.lineno, st.end_lineno, 'exec', st))
            else:
                for fld in ('body', 'orelse', 'finalbody'):
                    walk(getattr(st, fld, []) or [])
                for h in getattr(st, 'handlers', []) or []:
                    walk(h.body)
    walk(tree.body)
    return sites


def read_kset(path, sites):
    with open(path, encoding='utf-8') as f:
        text = f.read().strip()
    if not text.startswith('K='):
        raise cannot('kset: not a K= line')
    kset = text[2:].split(',')
    for n in kset:
        if n not in sites:
            raise cannot(f'kset: {n} is not a top-level name')
    return set(kset)


def run(args):
    spans = read_spans(args.areas)
    prog, lines, tree = load_program(args.script)
    by_line = {}
    for s, e, k in spans:
        for i in range(max(s, 1), min(e, len(lines)) + 1):
            by_line.setdefault(i, k)
    for i in range(1, len(lines) + 1):
        if i not in by_line:
            raise cannot(f'line {i} is in no area')

    def area(ln):
        return by_line[ln]

    def comp_of_area(a):
        return 'K' if a in SPLIT else A2M[a]

    sites = inventory(tree)
    kset = read_kset(args.kset, sites)
    try:
        rules = ks.rules_for(ks.key_func_names(tree), ks.baseline_names(args.baseline))
    except ks.CannotCheck as e:
        raise cannot(f'keyscan: {e}')
    last = {n: v[-1] for n, v in sites.items()}
    holds = collections.defaultdict(set)   # top-level statement -> names whose placing site lies inside it
    for st in tree.body:
        for n, (ln, _e, _k, _s) in last.items():
            if st.lineno <= ln <= st.end_lineno:
                holds[id(st)].add(n)
    uses = [(st, nd.id) for st in tree.body for nd in ast.walk(st)
            if isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load) and nd.id in sites]
    pl, why = {}, {}

    def comp_of(st):
        cs = {pl.get(n) for n in holds[id(st)]}
        if len(cs) == 1 and None not in cs:
            return cs.pop()
        return comp_of_area(area(st.lineno))

    # rules 1-5 (or --forced)
    for n in sorted(sites):
        a = area(last[n][0])
        if args.forced:
            pl[n], why[n] = (A2M[a], 'area') if a not in SPLIT else ('K', 'forced')
        elif n in kset:
            pl[n], why[n] = 'K', 'kset'
        elif a not in SPLIT:
            pl[n], why[n] = A2M[a], 'area'
        elif any(k == 'import' for _, _, k, _ in sites[n]):
            pl[n], why[n] = 'K', 'import'
        elif n in SEED:
            pl[n], why[n] = SEED[n], 'seed'
        elif ks.hits(lines[last[n][0] - 1:last[n][1]], rules, last[n][0]):
            pl[n], why[n] = 'C', 'key'
    # rule 6: rounds by users, each decided from the previous round's state
    rnd = 0
    while not args.forced:
        rnd += 1
        new = {}
        for n in sorted(x for x in sites if x not in pl):
            count, first = collections.Counter(), {}
            for st, x in uses:
                if x != n or (area(st.lineno) in SPLIT and not (holds[id(st)] and all(m in pl for m in holds[id(st)]))):
                    continue
                m = comp_of(st)
                if m != 'K':
                    count[m] += 1
                    first.setdefault(m, st.lineno)
            if count:
                top = max(count.values())
                new[n] = min((first[m], m) for m in count if count[m] == top)[1]
        if not new:
            break
        for n, m in new.items():
            pl[n], why[n] = m, 'users' if rnd == 1 else 'follow'
    # rule 7
    for n in sites:
        if n not in pl:
            pl[n], why[n] = 'C', 'unused'
    # refs, ties, door names
    pair, users, refs_in = collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter()
    door, aside, bside = collections.defaultdict(set), collections.defaultdict(set), collections.defaultdict(set)
    for st, x in uses:
        f, t = comp_of(st), pl[x]
        if f == t:
            continue
        users[x][f] += 1
        if t != 'K':
            pair[(f, t)] += 1
            refs_in[x] += 1
            door[t].add(x)
            bside[(f, t)].add(x)
            aside[(f, t)] |= {n for n in holds[id(st)] if pl[n] == f}
    # lines
    cover = collections.defaultdict(set)
    for n, (ln, e, _k, _s) in last.items():
        for i in range(ln, e + 1):
            cover[i].add(pl[n])
    lc = collections.Counter()
    for i in range(1, len(lines) + 1):
        lc[next(iter(cover[i])) if len(cover[i]) == 1 else comp_of_area(area(i))] += 1
    tag = 'place (forced)' if args.forced else 'place'
    out = [f'{tag}: {len(pl)} names, {len(lines)} lines, lines sum {sum(lc.values())}',
           f'{tag}: ties: {len(pair)} pairs, {sum(pair.values())} refs not into K, '
           f'{sum(len(v) for v in door.values())} door names']
    if args.forced:
        return out
    # K closure (kcheck's rule)
    kn = sorted(n for n in pl if pl[n] == 'K' and why[n] != 'import')
    bad = [(n, x) for n in kn for x in sorted({nd.id for _l, _e, _k, s in sites[n] for nd in ast.walk(s)
           if isinstance(nd, ast.Name) and nd.id in sites and nd.id != n and pl[nd.id] != 'K'})]
    if bad:
        raise Stop(1, *out, *(f'place: K closure FAILED: {n} names {x}' for n, x in bad))
    out.append(f'place: K closure: {len(kn)} names, 0 outside K')
    write_tables(args, prog, pl, why, sites, last, area, users, refs_in, lc, door, pair, aside, bside)
    out.append(f'place: ok: {len(pl)} names placed; wrote {OUT_FILES}')
    return out


def write_tables(args, prog, pl, why, sites, last, area, users, refs_in, lc, door, pair, aside, bside):
    os.makedirs(args.out, exist_ok=True)

    def fmt(c):
        return ','.join(f'{m}:{v}' for m, v in sorted(c.items(), key=lambda kv: (-kv[1], ORDER.index(kv[0]))))

    def table(name, header, rows):
        with open(os.path.join(args.out, name), 'w', encoding='utf-8', newline='\n') as f:
            f.write('\t'.join(header) + '\n')
            for r in rows:
                f.write('\t'.join(str(x) for x in r) + '\n')

    table('place.tsv', ['name', 'component', 'why', 'area', 'line', 'end', 'kind', 'sites', 'refs_in', 'users'],
          [(n, pl[n], why[n], area(last[n][0]), last[n][0], last[n][1], last[n][2], len(sites[n]), refs_in[n],
            fmt(users[n])) for n in sorted(pl, key=lambda n: (last[n][0], n))])
    table('components.tsv', ['component', 'areas', 'names', 'lines', 'door_names', 'refs_in', 'refs_out'],
          [(c, ','.join(map(str, ar)), sum(1 for n in pl if pl[n] == c), lc[c], len(door[c]),
            sum(v for (a, b), v in pair.items() if b == c), sum(v for (a, b), v in pair.items() if a == c))
           for c, ar in COMP])
    table('ties.tsv', ['from', 'to', 'refs', 'names', 'a_names', 'b_names'],
          [(a, b, pair[(a, b)], len(bside[(a, b)]), ','.join(sorted(aside[(a, b)])), ','.join(sorted(bside[(a, b)])))
           for a, b in sorted(pair, key=lambda p: (-pair[p], ORDER.index(p[0]), ORDER.index(p[1])))])
    with open(os.path.join(args.out, 'SOURCE'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'script {hashlib.sha256(prog).hexdigest()}\n')
        for k, p in (('areas', args.areas), ('kset', args.kset), ('baseline', args.baseline)):
            with open(p, 'rb') as g:
                f.write(f'{k} {hashlib.sha256(g.read()).hexdigest()}\n')


def main(argv=None):
    try:
        out = run(parse_args(argv))
        rc = 0
    except Stop as s:
        out, rc = s.lines, s.rc
    for line in out:
        print(line)
    return rc


if __name__ == '__main__':
    sys.exit(main())
