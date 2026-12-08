#!/usr/bin/env python3
"""MANIFESTS: the C table and the 18 component manifest skeletons from PLACE's tables (XLI-834, Part M of XLI-832).

    python3 -I tools/arch/manifests.py --place DIR --out DIR

Report-only: it reads PLACE's tables and writes two products; nothing fails closed because of it.
- Inputs (in --place): place.tsv, components.tsv and ties.tsv, as tools/arch/place.py writes them.
- ctable.tsv (in --out): header name, line, kind, refs_in, users; every place.tsv row of component C with
  refs_in > 0, by refs_in descending, then name.
- manifests/<X>.txt (in --out, made if missing), one per v7 A component, 10 lines: component, job, areas, names,
  lines, door (names, refs in), uses (ties from X by refs descending, then table order; "none" if none), may use
  (module-map-v7 section A word for word), promises and tables ("none yet").
- --out may equal --place; place.tsv, components.tsv, ties.tsv and SOURCE are never written.
- stdout: "manifests: ok: ctable.tsv <n> rows; 18 manifests", rc 0. Usage errors are argparse's (rc 2); any other
  bad input fails with Python's own error.
"""
import argparse, csv, os
JOBS = [  # (id, job, may use) = module-map-v7.md section A, word for word
    ('K', 'kernel: paths, file and state I/O, log, registries, token slot', 'nothing outside K'),
    ('C', 'key core and entry (main file, D1)', 'K'),
    ('W', 'API client', 'K, token slot'),
    ('H', 'hook dispatcher', 'K, registry, H output helpers, G door'),
    ('G', 'person gate, settings', 'K, W, C, A, P, T doors'),
    ('L', 'listener, turn end', 'K, W, C, A, T'),
    ('S', 'sign in', 'K, W, C, A, P; tells I by registry event'),
    ('I', 'install, setup row, self-check', 'K, W, C, A, P, N, T'),
    ('P', 'self-update, launcher, versions, checklist', 'K, W, C, A'),
    ('U', 'uninstall', 'K, W, C, M, P, F'),
    ('R', 'support report, doctor', 'K, A, P, T, E, I (install-log reader), H output helpers, registered check()s'),
    ('A', 'agents, sessions, folders', 'K, W, C, T, I, S, H doors'),
    ('N', 'data, connector, chats', 'K, W, C, A, T, I'),
    ('T', 'status and asks', 'K, W, C, A, G, I, E'),
    ('Q', 'measurements', 'K, W, C, A, T'),
    ('E', 'developer feeds, estimates', 'K, W, C, A, H output helpers'),
    ('M', 'MausBot wake', 'K, W, C'),
    ('F', 'multi-machine', 'K, W, C'),
]
ORDER = [j[0] for j in JOBS]
ap = argparse.ArgumentParser()
ap.add_argument('--place', required=True); ap.add_argument('--out', required=True)
a = ap.parse_args()
def tsv(n): return list(csv.DictReader(open(os.path.join(a.place, n)), delimiter='\t'))
place, comps, ties = tsv('place.tsv'), {r['component']: r for r in tsv('components.tsv')}, tsv('ties.tsv')
os.makedirs(os.path.join(a.out, 'manifests'), exist_ok=True)
with open(os.path.join(a.out, 'ctable.tsv'), 'w') as f:
    f.write('name\tline\tkind\trefs_in\tusers\n')
    for r in sorted((r for r in place if r['component'] == 'C' and int(r['refs_in'])), key=lambda r: (-int(r['refs_in']), r['name'])):
        f.write(f"{r['name']}\t{r['line']}\t{r['kind']}\t{r['refs_in']}\t{r['users']}\n")
for c, job, may in JOBS:
    k = comps[c]
    out = sorted(((int(t['refs']), t['to']) for t in ties if t['from'] == c), key=lambda x: (-x[0], ORDER.index(x[1])))
    text = [f'component: {c}', f'job: {job}', f"areas: {k['areas'].replace(',', ', ')}", f"names: {k['names']}",
            f"lines: {k['lines']}", f"door: {k['door_names']} names, {k['refs_in']} refs in",
            'uses: ' + (', '.join(f'{t} {n}' for n, t in out) or 'none'), f'may use (v7 A): {may}',
            'promises: none yet', 'tables: none yet']
    with open(os.path.join(a.out, 'manifests', c + '.txt'), 'w') as f:
        f.write('\n'.join(text) + '\n')
print(f"manifests: ok: ctable.tsv {sum(1 for r in place if r['component'] == 'C' and int(r['refs_in']))} rows; 18 manifests")
