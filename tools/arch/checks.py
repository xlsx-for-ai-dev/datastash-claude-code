"""ARCH-TOOLS-2 component checks (module-map-v7 A rules) on PLACE's tables. Report-only.

Usage: python3 -I tools/arch/checks.py --place DIR --kset FILE --doors FILE
Inputs: DIR/place.tsv, DIR/ties.tsv, DIR/SOURCE and DIR/manifests/<X>.txt (PLACE's tables); --kset the
kset.txt PLACE used; --doors a TSV (header "component name") of each component's declared door names.
Runs tools/arch/manifests.py (beside this file) into a temporary folder; never writes in DIR.

The 5 checks, in order (components in table order K C W H G L S I P U R A N T Q E M F):
1 manifest      each manifests/<X>.txt exists, lines 1-8 equal manifests.py's, 9-10 start promises:, tables:
2 boundary-out  each tie (from, to) whose to is not in from's may-use (manifest line 8), K or itself
3 boundary-in   W..F: door names that are not the component's names; names used from outside not in its door
4 c-door        C names used from outside that are not C's door; C door names that are not C names
5 k-guard       kset.txt = SOURCE's kset; each kset name placed K; K rows only kset or import; no tie from K
Each check prints its findings, one per line, then a summary line; the last line is
"checks: report-only: <n> findings".

Exit: 0 with or without findings (report-only; a component is turned on to fail closed only by XPM at
its closing card). Usage errors are argparse's (rc 2); other bad input fails with Python's own error.
"""
import argparse, csv, hashlib, os, subprocess, sys, tempfile
ORDER = 'K C W H G L S I P U R A N T Q E M F'.split()
ap = argparse.ArgumentParser()
for o in ('--place', '--kset', '--doors'): ap.add_argument(o, required=True)
a = ap.parse_args()
def tsv(p): return list(csv.DictReader(open(p), delimiter='\t'))
def lines(p): return open(p).read().split('\n')[:-1]
place = tsv(os.path.join(a.place, 'place.tsv'))
ties = tsv(os.path.join(a.place, 'ties.tsv'))
comp = {r['name']: r['component'] for r in place}
total = 0
# 1 manifest: lines 1-8 of each manifests/<X>.txt == manifests.py's from the same tables; 9-10 promises:, tables:
mdir = os.path.join(a.place, 'manifests')
with tempfile.TemporaryDirectory() as t:
    subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'manifests.py'),
                    '--place', a.place, '--out', t], capture_output=True, check=True)
    n = 0
    for c in ORDER:
        p = os.path.join(mdir, c + '.txt')
        if not os.path.isfile(p):
            print(f'manifest: {c}: missing'); n += 1; continue
        got, want = lines(p), lines(os.path.join(t, 'manifests', c + '.txt'))
        got += [''] * (10 - len(got))
        for i in range(8):
            if got[i] != want[i]: print(f'manifest: {c}: line {i + 1} differs'); n += 1
        for i, w in ((8, 'promises:'), (9, 'tables:')):
            if not got[i].startswith(w): print(f'manifest: {c}: line {i + 1} differs'); n += 1
print(f'manifest: 18 components, {n} findings'); total += n
# 2 boundary-out: ties (from, to) with to not in from's may-use (manifest line 8, the component letters)
may = {}
for c in ORDER:
    p = os.path.join(mdir, c + '.txt')
    text = lines(p)[7].split(': ', 1)[1] if os.path.isfile(p) else ''
    may[c] = {w.split()[0] for w in text.replace(';', ',').split(',') if w.split() and w.split()[0] in ORDER}
out = [t for t in ties if t['to'] not in may[t['from']] | {t['from'], 'K'}]
out.sort(key=lambda t: (ORDER.index(t['from']), ORDER.index(t['to'])))
for t in out: print(f"boundary-out: {t['from']} -> {t['to']}: {t['refs']} refs")
print(f"boundary-out: {len(out)} pairs outside may-use, {sum(int(t['refs']) for t in out)} refs"); total += len(out)
# 3 boundary-in (not K, not C): names with refs_in > 0 that are not in the component's declared door
doors = {}
for r in tsv(a.doors): doors.setdefault(r['component'], []).append(r['name'])
ni = ri = ci = 0
for c in ORDER[2:]:
    used = [r for r in place if r['component'] == c and int(r['refs_in']) and r['name'] not in doors.get(c, [])]
    bad = [d for d in doors.get(c, []) if comp.get(d) != c]
    for d in bad: print(f'boundary-in: {c}: door name {d} is not a {c} name')
    if used: print(f"boundary-in: {c}: {len(used)} names used from outside, not in its door ({sum(int(r['refs_in']) for r in used)} refs)")
    ci += bool(used or bad); ni += len(used) + len(bad); ri += sum(int(r['refs_in']) for r in used)
print(f'boundary-in: {ci} components, {ni} names, {ri} refs'); total += ni
# 4 c-door: C names named from another component that are not C's door
cd = doors.get('C', [])
priv = sorted((r for r in place if r['component'] == 'C' and int(r['refs_in']) and r['name'] not in cd),
              key=lambda r: (-int(r['refs_in']), r['name']))
for r in priv: print(f"c-door: {r['name']} {r['refs_in']} {r['users']}")
miss = [d for d in cd if comp.get(d) != 'C']
for d in miss: print(f'c-door: door name {d} is not a C name')
print(f"c-door: {len(priv)} private C names named from outside, {sum(int(r['refs_in']) for r in priv)} refs; "
      f"door {len(cd) - len(miss)} of {len(cd)} defined"); total += len(priv) + len(miss)
# 5 k-guard: K = kset + imports, nothing out of K, kset.txt = the one PLACE used (SOURCE)
kset = open(a.kset).read().strip()[2:].split(',')
src = dict(l.split(' ', 1) for l in lines(os.path.join(a.place, 'SOURCE')))
kf = []
if hashlib.sha256(open(a.kset, 'rb').read()).hexdigest() != src.get('kset'): kf.append('kset.txt differs from SOURCE')
kf += [f'kset name {n} is not placed K' for n in kset if comp.get(n) != 'K']
kn = [r for r in place if r['component'] == 'K']
kf += [f"{r['name']} is K but neither kset nor import" for r in kn if r['why'] not in ('kset', 'import')]
kf += [f"K -> {t['to']}: {t['refs']} refs" for t in ties if t['from'] == 'K']
for f in kf: print(f'k-guard: {f}')
print(f"k-guard: {len(kn)} K names ({sum(r['why'] == 'kset' for r in kn)} kset, {sum(r['why'] == 'import' for r in kn)} import), "
      f'{len(kf)} findings'); total += len(kf)
print(f'checks: report-only: {total} findings')
