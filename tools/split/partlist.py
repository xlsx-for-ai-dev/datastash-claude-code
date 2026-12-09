#!/usr/bin/env python3
"""XLI-871 trial (Freeze 1 Done-test, XLI-871): XPM ruling 5's part-list check (no tool lines; a Done-test command).
  partlist.py --git REPO      files = `git -C REPO ls-files plugins/datastash/scripts/parts`
  partlist.py --dir SCRIPTS   files = the files under SCRIPTS/parts (a scratch copy; __pycache__ left out)
Rule: the files minus MANIFEST must be exactly {<name>.py for each MANIFEST name} (MANIFEST names: non-blank, non-#
lines, reassemble.py's rule), and MANIFEST's names in order must equal the main file's _part("<name>") lines in order
(a line whose text, stripped, is exactly that: reassemble.py's rule). Prints "partlist: ok: <n> listed, <n> files"
rc 0, or one line per stray file / missing listed part / order mismatch and "partlist: FAIL: ..." rc 1. Reads only."""
import os
import re
import subprocess
import sys

mode, where = sys.argv[1], sys.argv[2]
if mode == "--git":
    r = subprocess.run(["git", "-C", where, "ls-files", "plugins/datastash/scripts/parts"], capture_output=True,
                       text=True, check=True)
    files = [os.path.relpath(x, "plugins/datastash/scripts/parts") for x in r.stdout.split()]
    man = os.path.join(where, "plugins/datastash/scripts/parts/MANIFEST")
else:
    pd = os.path.join(where, "parts")
    files = []
    for dp, dns, fns in os.walk(pd):
        dns[:] = [d for d in dns if d != "__pycache__"]
        files += [os.path.relpath(os.path.join(dp, f), pd) for f in fns]
    man = os.path.join(pd, "MANIFEST")
names = []
if os.path.exists(man):
    for ln in open(man, encoding="utf-8").read().split("\n"):
        s = ln.strip()
        if s and not s.startswith("#"):
            names.append(s)
have = set(files) - {"MANIFEST"}
want = {n + ".py" for n in names}
bad = 0
for f in sorted(have - want):
    print(f"partlist: stray file not in MANIFEST: parts/{f}")
    bad += 1
for f in sorted(want - have):
    print(f"partlist: MANIFEST lists a part with no file: parts/{f}")
    bad += 1
main = os.path.join(os.path.dirname(man), os.pardir, "datastash")
calls = [m.group(1) for m in (re.fullmatch(r'_part\("([A-Za-z0-9_-]+)"\)', ln.strip())
                              for ln in open(main, encoding="utf-8").read().split("\n")) if m]
if calls != names:
    i = next((i for i, (a, b) in enumerate(zip(names, calls)) if a != b), min(len(names), len(calls)))
    print(f"partlist: MANIFEST order differs from main's _part lines at {i + 1}: MANIFEST {names[i:i + 1]}, "
          f"main {calls[i:i + 1]}")
    bad += 1
if bad:
    print(f"partlist: FAIL: {bad} problems ({len(names)} listed, {len(have)} files)")
    sys.exit(1)
print(f"partlist: ok: {len(names)} listed, {len(have)} files")
