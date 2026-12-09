"""RANK: rank the plugin script's component ties (tangles) by card 1's cost figures, worst first (XLI-832).

Usage: python3 -I tools/arch/rank.py --place DIR --data DIR --window START END --repo GITDIR --areas TSV --out FILE
Inputs:
  --place   PLACE's out folder (tools/arch/out): place.tsv (name -> component, area), ties.tsv (a_names, b_names, refs).
  --data    card 1's data folder: main_pushes.tsv, commits.tsv, verdicts.tsv.
  --window  START END (UTC, YYYY-MM-DDTHH:MM:SSZ): the cohort = cards whose first land push is in [START, END).
  --repo    the plugin git repo; each cohort card's code commits are diffed against their first parent on the whole
            program (the script with its parts pasted back, reassemble.py's rule; XLI-865): a commit that leaves the
            program byte-equal (a move into parts) is not read; with no parts on either side git's own diff of the
            script is used, else the two programs' lines are compared (difflib).
  --areas   areas table with an edited_by column (open cards per area), for the blocked count.
Output: --out FILE (tab-separated): rank from to fail_rounds cards cards_with_fail collisions blocked main_red_hours refs,
  one row per tie, sorted by fail_rounds, cards, cards_with_fail, collisions, blocked, refs (desc), then table order.
  It writes FILE only (no folders). stdout: card 1 figures, commits read and ties, then "rank: ok: wrote FILE".
Bad input fails with argparse's usage (rc 2) or Python's own error (report tool; plan rulings R-832-3, R-832-5).
"""
import argparse, ast, calendar, collections, csv, difflib, os, re, subprocess, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'split'))
import reassemble as ra  # noqa: E402  (XLI-865: the whole program, main plus its parts, at each revision)
SCRIPT = 'plugins/datastash/scripts/datastash'
PARTS = 'plugins/datastash/scripts/parts/'
ORDER = 'K C W H G L S I P U R A N T Q E M F'.split()
REL = {'pin', 'release', 'mainmerge'}
ap = argparse.ArgumentParser()
for o in ('--place', '--data', '--repo', '--areas', '--out'): ap.add_argument(o, required=True)
ap.add_argument('--window', nargs=2, required=True)
a = ap.parse_args()
def secs(t): return calendar.timegm(time.strptime(t, '%Y-%m-%dT%H:%M:%SZ'))
S, E = secs(a.window[0]), secs(a.window[1])
def tsv(p): return list(csv.DictReader(open(p), delimiter='\t'))
def ids(s): return [x for x in s.split(',') if x]
pushes = sorted((secs(r['timestamp']), r['after']) for r in tsv(f'{a.data}/main_pushes.tsv'))
commits = tsv(f'{a.data}/commits.tsv')
by_push = collections.defaultdict(list)
for c in commits: by_push[c['push_after']].append(c)
land = {}
for t, after in pushes:
    for c in sorted(by_push.get(after, []), key=lambda c: c['sha']):
        if c['kind'] in ('code', 'merge', 'release'):
            for cid in ids(c['card_ids']): land.setdefault(cid, t)
cohort = sorted(c for c, t in land.items() if S <= t < E)
rounds, heads = {}, {}
for v in tsv(f'{a.data}/verdicts.tsv'):
    if v['resolved'] != 'y' or v['commit_kind'] in REL or not v['card'] or v['card'] not in cohort: continue
    if v['source_kind'] == 'linear' and v['linear_time'] and secs(v['linear_time']) >= E: continue
    k = (v['card'], v['sha']); rounds[k] = rounds.get(k, False) or v['verdict'] == 'FAIL'
    heads[k] = (v['parents'], v['patch_id'])
cost = {c: [0, 0, 0] for c in cohort}   # rounds, FAIL rounds, rebased pairs
for (c, s), failed in rounds.items(): cost[c][0] += 1; cost[c][1] += failed
for c in cohort:
    g = collections.defaultdict(list)
    for (c2, s), (par, pid) in sorted(heads.items()):
        if c2 == c and pid: g[pid].append(par)
    cost[c][2] = sum(1 for l in g.values() for i in range(len(l)) for j in range(i + 1, len(l)) if l[i] != l[j])
print(f"rank: card 1 figures: {len(cohort)} cards, {sum(v[0] for v in cost.values())} rounds, "
      f"{sum(v[1] for v in cost.values())} FAIL rounds ({sum(1 for v in cost.values() if v[1])} cards), "
      f"{sum(v[2] for v in cost.values())} collision pairs")
def git(*x): return subprocess.run(['git', '-C', a.repo] + list(x), capture_output=True, text=True, check=True).stdout
memo, blobs, progs = {}, {}, {}
def cat(oid):
    if oid not in blobs:
        blobs[oid] = subprocess.run(['git', '-C', a.repo, 'cat-file', 'blob', oid], capture_output=True, check=True).stdout
    return blobs[oid]
def program(rev):
    """(key, program bytes, part names): the whole program at rev (reassemble.py's rule, from git objects)."""
    t = {p: b.split()[2] for b, p in (x.split('\t', 1) for x in git('ls-tree', '-r', rev, '--', SCRIPT, PARTS).splitlines())}
    key = tuple(sorted(t.items()))
    if SCRIPT not in t: progs[key] = (b'', [])
    if key not in progs:
        m = t.get(PARTS + 'MANIFEST')
        progs[key] = ra.program(cat(t[SCRIPT]), None if m is None else cat(m).decode('utf-8'),
                                lambda n: cat(t[PARTS + n + '.py']) if PARTS + n + '.py' in t else None)
    return (key,) + progs[key]
def name_spans(rev):
    blob, src, _names = program(rev)
    if blob not in memo:
        out = []
        def walk(body):
            for st in body:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): ns = [st.name]
                elif isinstance(st, (ast.Import, ast.ImportFrom)): ns = [(x.asname or x.name).split('.')[0] for x in st.names]
                elif isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    ns = [n.id for t in (st.targets if isinstance(st, ast.Assign) else [st.target]) for n in ast.walk(t)
                          if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
                else:
                    for f in ('body', 'orelse', 'finalbody'): walk(getattr(st, f, []) or [])
                    for h in getattr(st, 'handlers', []) or []: walk(h.body)
                    continue
                out.extend((st.lineno, st.end_lineno, n) for n in ns)
        walk(ast.parse(src).body)
        memo[blob] = out
    return memo[blob]
HUNK = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@', re.M)
touched = collections.defaultdict(set); nread = 0
for c in commits:
    mine = [x for x in ids(c['card_ids']) if x in cost]
    if c['kind'] != 'code' or not mine: continue
    parent = c['parents'].split()[0]
    (_k0, p0, n0), (_k1, p1, n1) = program(parent), program(c['sha'])
    if p0 == p1: continue  # no program change (a byte-equal move of code into parts is no churn)
    nread += 1
    if not n0 and not n1:  # no parts on either side: the program is the main file, read by git's own diff
        d = git('diff', '-U0', '--no-color', parent, c['sha'], '--', SCRIPT)
        new = [(int(m[3]), int(m[3]) + int(m[4] or 1) - 1) for m in HUNK.finditer(d) if int(m[4] or 1)]
        old = [(int(m[1]), int(m[1]) + int(m[2] or 1) - 1) for m in HUNK.finditer(d) if int(m[2] or 1)]
    else:  # the two programs' changed line ranges (common head and tail first, then difflib)
        x, y = p0.split(b'\n'), p1.split(b'\n')
        i = next((k for k in range(min(len(x), len(y))) if x[k] != y[k]), min(len(x), len(y)))
        j = next((k for k in range(min(len(x), len(y)) - i) if x[-1 - k] != y[-1 - k]), min(len(x), len(y)) - i)
        ops = [o for o in difflib.SequenceMatcher(None, x[i:len(x) - j], y[i:len(y) - j], autojunk=False).get_opcodes()
               if o[0] != 'equal']
        old = [(i + o[1] + 1, i + o[2]) for o in ops if o[2] > o[1]]
        new = [(i + o[3] + 1, i + o[4]) for o in ops if o[4] > o[3]]
    got = set()
    for rev, rs in ((c['sha'], new), (parent, old)):
        if rs: got |= {n for l, e, n in name_spans(rev) if any(l <= y and x <= e for x, y in rs)}
    for x in mine: touched[x] |= got
place = {r['name']: r for r in tsv(f'{a.place}/place.tsv')}
pending = collections.defaultdict(set)
for r in tsv(a.areas):
    for cid in ids(r['edited_by']): pending[cid].add(int(r['k']))
rows = []
for t in tsv(f'{a.place}/ties.tsv'):
    A, B = set(ids(t['a_names'])), set(ids(t['b_names']))
    ch = [c for c in cohort if touched[c] & A and touched[c] & B]
    aa, ba = {int(place[n]['area']) for n in A}, {int(place[n]['area']) for n in B}
    rows.append((sum(cost[c][1] for c in ch), len(ch), sum(1 for c in ch if cost[c][1]), sum(cost[c][2] for c in ch),
                 sum(1 for ar in pending.values() if ar & aa and ar & ba), int(t['refs']), t['from'], t['to']))
rows.sort(key=lambda r: (-r[0], -r[1], -r[2], -r[3], -r[4], -r[5], ORDER.index(r[6]), ORDER.index(r[7])))
with open(a.out, 'w') as f:
    f.write('rank\tfrom\tto\tfail_rounds\tcards\tcards_with_fail\tcollisions\tblocked\tmain_red_hours\trefs\n')
    for i, r in enumerate(rows, 1):
        f.write(f'{i}\t{r[6]}\t{r[7]}\t{r[0]}\t{r[1]}\t{r[2]}\t{r[3]}\t{r[4]}\t-\t{r[5]}\n')
print(f"rank: {nread} code commits read, {sum(1 for c in cohort if touched[c])} cards touch the script; "
      f"{len(rows)} ties, {sum(1 for r in rows if r[1] == 0)} with no card on both sides")
print(f"rank: ok: wrote {a.out}")
