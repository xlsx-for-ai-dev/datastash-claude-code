#!/usr/bin/env python3
"""XLI-871 planner dry run (Freeze 1 Done-test, XLI-871). dry.py BASE DEST FIRST LAST
BASE = the base worktree (tools, place.tsv, baseline, test/ read from it, never written).
DEST = scratch folder; DEST/scripts/datastash is the throwaway copy (made once from BASE when missing).
Runs moves FIRST..LAST (1-based, order M R Q L F W U E N G P S I T H A): planner plan, then apply (when runs > 0),
then movescan on the copy. Prints the tools' summary lines. Writes nothing itself except the one copy; the tools write
their own plans and logs under DEST."""
import os
import shutil
import subprocess
import sys

ORDER = "M R Q L F W U E N G P S I T H A".split()
base, dest, first, last = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
script = os.path.join(dest, "scripts", "datastash")
if not os.path.exists(script):
    os.makedirs(os.path.dirname(script))
    shutil.copy2(os.path.join(base, "plugins/datastash/scripts/datastash"), script)
os.makedirs(os.path.join(dest, "plans"), exist_ok=True)
split = os.path.join(base, "tools", "split")
place = os.path.join(base, "tools/arch/out/place.tsv")
baseline = os.path.join(base, "test/old_key_ratchet_baseline.json")
tests = os.path.join(base, "test")


def run(args):
    r = subprocess.run(["python3", "-I"] + args, capture_output=True, text=True, cwd=dest)
    return r.returncode, r.stdout + r.stderr


def lines():
    with open(script, "rb") as f:
        return f.read().count(b"\n")


for i in range(first, last + 1):
    c = ORDER[i - 1]
    name = "comp_" + c.lower()
    plan = os.path.join(dest, "plans", c + ".json")
    before = lines()
    rc, out = run([os.path.join(split, "planner.py"), "plan", "--script", script, "--place", place, "--baseline",
                   baseline, "--component", c, "--name", name, "--out", plan, "--tests", tests])
    print(f"== {i} {c} main {before} plan rc {rc}")
    for ln in out.splitlines():
        if ln.startswith("planner:") and " run " not in ln[:20]:
            print("  " + ln)
    if rc != 0 or " 0 runs" in out:
        continue
    rc, out = run([os.path.join(split, "planner.py"), "apply", "--script", script, "--plan", plan, "--logs",
                   os.path.join(dest, "logs-" + c), "--tests", tests])
    print(f"  apply rc {rc}")
    for ln in out.splitlines():
        if ln.startswith(("proof:", "reassemble:", "cycles:", "planner:")):
            print("  " + ln)
    rc, out = run([os.path.join(split, "movescan.py"), "--script", script])
    print(f"  movescan rc {rc}")
    for ln in out.splitlines():
        if "parts/" in ln or not ln.startswith("movescan: hit"):
            print("  " + ln)
    print(f"  main after {lines()}")
