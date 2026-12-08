"""ARCH-TOOLS-2b reports (module-map-v7 A measures) on PLACE's tables. Report-only, never a gate.

Usage: python3 -I tools/arch/reports.py keys --place DIR --script MAIN --baseline JSON
       python3 -I tools/arch/reports.py counts --place DIR [--base DIR]
Inputs: DIR/place.tsv, DIR/components.tsv, DIR/ties.tsv and DIR/SOURCE (PLACE's tables); MAIN the plugin
script PLACE read (reassembled by tools/split/reassemble.py); JSON the old-key ratchet baseline; --base
another PLACE out folder to compare against. Uses tools/split/keyscan.py and reassemble.py; writes nothing.

The 3 reports (components in table order K C W H G L S I P U R A N T Q E M F):
6 key-placement (keys)  names whose code holds key names by keyscan's rules (K1/K2/R), per component W..F
                        with their areas, then the total and how many sit outside C; if MAIN is not the
                        script SOURCE names, the one line "key-placement: script differs from SOURCE: nothing
                        reported". The count is an upper bound (keyscan's patterns also match names that
                        hold no key).
7 door-width (counts)   the sum of door names, per component (measure b)
8 ties (counts)         pairs and refs not into K (measure a); with --base, the new and gone pairs and the
                        signed change in door names, pairs and refs

Exit: 0 (report-only). Usage errors are argparse's (rc 2); other bad input fails with Python's own error.
"""
import argparse, ast, csv, hashlib, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'split'))
import keyscan as ks  # noqa: E402
import reassemble as ra  # noqa: E402
ORDER = 'K C W H G L S I P U R A N T Q E M F'.split()
ap = argparse.ArgumentParser()
sub = ap.add_subparsers(dest='cmd', required=True)
k = sub.add_parser('keys')
for o in ('--place', '--script', '--baseline'): k.add_argument(o, required=True)
c = sub.add_parser('counts')
c.add_argument('--place', required=True); c.add_argument('--base')
a = ap.parse_args()
def tsv(d, n): return list(csv.DictReader(open(os.path.join(d, n)), delimiter='\t'))
def by(rows): return ', '.join(f'{x} {n}' for x, n in sorted(rows.items(), key=lambda x: ORDER.index(x[0])) if n) or 'none'
if a.cmd == 'keys':
    prog = ra.whole(a.script)[0]
    lines = [x.decode('utf-8').rstrip('\n') for x in ra.nl_lines(prog)]
    src = dict(l.split(' ', 1) for l in open(os.path.join(a.place, 'SOURCE')).read().split('\n') if l)
    if hashlib.sha256(prog).hexdigest() != src['script']:
        print('key-placement: script differs from SOURCE: nothing reported'); sys.exit(0)
    rules = ks.rules_for(ks.key_func_names(ast.parse(prog)), ks.baseline_names(a.baseline))
    per, areas = {}, {}
    for r in tsv(a.place, 'place.tsv'):
        if ks.hits(lines[int(r['line']) - 1:int(r['end'])], rules, int(r['line'])):
            per[r['component']] = per.get(r['component'], 0) + 1
            areas.setdefault(r['component'], set()).add(int(r['area']))
    for x in ORDER[2:]:
        if per.get(x): print(f"key-placement: {x}: {per[x]} names, areas {', '.join(map(str, sorted(areas[x])))}")
    print(f"key-placement: {sum(per.values())} names hold key names: {by(per)}; "
          f"{sum(per.values()) - per.get('C', 0)} outside C")
else:
    def counts(d):
        comps, ties = tsv(d, 'components.tsv'), tsv(d, 'ties.tsv')
        return ({r['component']: int(r['door_names']) for r in comps}, {(t['from'], t['to']): int(t['refs']) for t in ties})
    door, ties = counts(a.place)
    print(f'door-width: {sum(door.values())} door names: {by(door)}')
    print(f'ties: {len(ties)} pairs, {sum(ties.values())} refs not into K')
    if a.base:
        bdoor, bties = counts(a.base)
        new = sorted(set(ties) - set(bties), key=lambda p: (ORDER.index(p[0]), ORDER.index(p[1])))
        gone = sorted(set(bties) - set(ties), key=lambda p: (ORDER.index(p[0]), ORDER.index(p[1])))
        for f, t in new: print(f'ties: new {f} -> {t}: {ties[(f, t)]} refs')
        for f, t in gone: print(f'ties: gone {f} -> {t}')
        print(f'counts vs base: door names {sum(door.values()) - sum(bdoor.values()):+d}, pairs {len(ties) - len(bties):+d} '
              f'({len(new)} new, {len(gone)} gone), refs {sum(ties.values()) - sum(bties.values()):+d}')
