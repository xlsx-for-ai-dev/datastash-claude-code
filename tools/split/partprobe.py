#!/usr/bin/env python3
"""XLI-871 part-list probe (Freeze 1 Done-test, XLI-871). partprobe.py TREE BASE_MAIN FCDIR PART
Makes three scratch copies of TREE's HEAD under FCDIR (git archive HEAD plugins/datastash
test/old_key_ratchet_baseline.json | tar -x; never the worktree) and changes each copy only:
  missing  : parts/PART.py moved to FCDIR/aside-PART.py (PART stays listed in MANIFEST)
  stray    : an unlisted parts/zz_stray.py holding X = 'Bearer'
  unlisted : PART's line dropped from MANIFEST (parts/PART.py and main's _part("PART") line stay)
Then per copy runs ruling 5's part-list check (tools/split/partlist.py --dir, from this file's own folder), the
landed readers (TREE's tools/split: reassemble --check against TREE's main, movescan, keyscan guard, bindcheck) and
the program itself
(`python3 -I <main> version`, the v2 loader), printing rc and last line of each. HOME/TMPDIR = a scratch home."""
import os
import subprocess
import sys

trial, base_main, fc, part = sys.argv[1:5]
old = os.path.dirname(os.path.abspath(__file__))
split = os.path.join(trial, "tools", "split")
clean_main = os.path.join(trial, "plugins", "datastash", "scripts", "datastash")
home = os.path.join(os.environ["TMPDIR"], "probe-home")
os.makedirs(home, exist_ok=True)
for case in ("missing", "stray", "unlisted"):
    root = os.path.join(fc, case)
    os.makedirs(root)
    arch = subprocess.run(["git", "-C", trial, "archive", "HEAD", "plugins/datastash",
                           "test/old_key_ratchet_baseline.json"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", root], input=arch, check=True)
    scripts = os.path.join(root, "plugins", "datastash", "scripts")
    pd = os.path.join(scripts, "parts")
    if case == "missing":
        os.rename(os.path.join(pd, part + ".py"), os.path.join(fc, "aside-" + part + ".py"))
    elif case == "stray":
        with open(os.path.join(pd, "zz_stray.py"), "w", encoding="utf-8") as f:
            f.write("X = 'Bearer'\n")
    else:
        man = os.path.join(pd, "MANIFEST")
        with open(man, encoding="utf-8") as f:
            kept = [x for x in f.read().split("\n") if x.strip() != part]
        with open(man, "w", encoding="utf-8") as f:
            f.write("\n".join(kept))
    main = os.path.join(scripts, "datastash")
    print(case)
    for name, argv in (
            ("partlist (ruling 5 check)", [os.path.join(old, "partlist.py"), "--dir", scripts]),
            ("reassemble --check", [os.path.join(split, "reassemble.py"), "--script", main, "--check", clean_main]),
            ("movescan", [os.path.join(split, "movescan.py"), "--script", main]),
            ("keyscan guard", [os.path.join(split, "keyscan.py"), "guard", "--root", root]),
            ("bindcheck", [os.path.join(split, "bindcheck.py"), "--base", base_main, "--head", main, "--new",
                           "_part"]),
            ("program version (v2 loader)", [main, "version"])):
        r = subprocess.run(["python3", "-I"] + argv, capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8"})
        lines = (r.stdout + r.stderr).strip().splitlines()
        print(f"  {name}: rc {r.returncode}: {lines[-1][:230] if lines else ''}")
