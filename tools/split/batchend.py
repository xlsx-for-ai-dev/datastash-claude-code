#!/usr/bin/env python3
"""XLI-871 batch-end checks (Freeze 1 Done-test, XLI-871). batchend.py TREE BASE SCRATCH TAG FN [a,b,c,d,e,f,g]
TREE = the batch worktree (batch-end tree), BASE = the base worktree (its commit: `git -C BASE rev-parse HEAD`),
FN = a function this batch moved. The tools named below are in TREE/tools/split; partlist.py and clitime.py are in
this file's own folder (tools/split once committed).
Runs, on that exact tree, each check named (default all but g), prints "## <item>: <command>" and the key output, and
writes the same to SCRATCH/end-<TAG>.log. Reads only (the tools and pytest write their own temp files under TMPDIR).
  a movescan.py --script MAIN
  b part list vs files: `git ls-files plugins/datastash/scripts/parts` minus MANIFEST == MANIFEST's names (partlist.py)
  c pins: keyscan guard test, old-key ratchet, test_source_readers(_forms), test_plugin_source (-rs: skips shown),
    keyscan.py guard --root, reports.py counts, the (d) lines of this batch's cycles runs (from the apply logs), and
    `git diff --stat <BASE's commit> HEAD -- test tools` (the allowlists)
  d bindcheck.py --base <BASE main> --head <TREE main> --new _part
  e behave.py BASE_MAIN TREE_MAIN
  f roots.py TREE/plugins/datastash FN
  g hooktime.sh --base --head --runs 20 --warm 3, then clitime.py BASE_PLUGIN TREE_PLUGIN"""
import os
import subprocess
import sys

trial, base, scratch, tag, fn = sys.argv[1:6]
items = sys.argv[6].split(",") if len(sys.argv) > 6 else list("abcdef")
here = os.path.dirname(os.path.abspath(__file__))
tm = os.path.join(trial, "plugins/datastash/scripts/datastash")
bm = os.path.join(base, "plugins/datastash/scripts/datastash")
split = os.path.join(trial, "tools", "split")
logf = open(os.path.join(scratch, f"end-{tag}.log"), "a", encoding="utf-8")


def say(s=""):
    print(s, flush=True)
    logf.write(s + "\n")
    logf.flush()


def run(title, argv, cwd=trial, keep=None, tail=None):
    say(f"## {title}: {' '.join(argv)}  (cwd {cwd})")
    r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
    lines = (r.stdout + r.stderr).splitlines()
    shown = [x for x in lines if keep(x)] if keep else lines
    if tail:
        shown = shown[-tail:]
    for x in shown:
        say("   " + x[:300])
    say(f"   rc {r.returncode}")
    return r.returncode, lines


_, head = subprocess.run(["git", "-C", trial, "rev-parse", "HEAD"], capture_output=True, text=True).returncode, \
    subprocess.run(["git", "-C", trial, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
say(f"#### batch end {tag}: head {head}; base {bm}")
if "a" in items:
    run("a movescan", ["python3", "-I", os.path.join(split, "movescan.py"), "--script", tm])
if "b" in items:
    run("b part list vs git files", ["python3", "-I", os.path.join(here, "partlist.py"), "--git", trial])
if "c" in items:
    run("c pins pytest", ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs",
                          "test/test_keyscan_guard.py", "test/test_old_key_ratchet.py", "test/test_source_readers.py",
                          "test/test_source_readers_forms.py", "test/test_plugin_source.py"],
        keep=lambda x: "passed" in x or "failed" in x or "SKIP" in x or x.startswith(("FAILED", "ERROR")))
    for f in ("test_keyscan_guard.py", "test_old_key_ratchet.py", "test_source_readers.py",
              "test_source_readers_forms.py", "test_plugin_source.py"):
        run(f"c {f}", ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "test/" + f],
            keep=lambda x: " passed" in x or " failed" in x or "SKIP" in x)
    run("c keyscan guard", ["python3", "-I", os.path.join(split, "keyscan.py"), "guard", "--root", trial], tail=2)
    run("c tie report", ["python3", "-I", "tools/arch/reports.py", "counts", "--place", "tools/arch/out"],
        keep=lambda x: x.startswith(("ties", "door")) or "total" in x.lower())
    for d in sorted(os.listdir(scratch)):
        if d.startswith("apply-") and d.endswith(".out"):
            for x in open(os.path.join(scratch, d), encoding="utf-8").read().splitlines():
                if x.strip().startswith(("cycles:", "proof:", "reassemble:")) or "(d)" in x:
                    say(f"   {d}: {x.strip()[:300]}")
    base_sha = subprocess.run(["git", "-C", base, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    run("c allowlists: test/ and tools/ unchanged since base", ["git", "diff", "--stat", base_sha, "HEAD",
                                                                "--", "test", "tools"])
if "d" in items:
    run("d bindcheck", ["python3", "-I", os.path.join(split, "bindcheck.py"), "--base", bm, "--head", tm, "--new",
                        "_part"], tail=4)
if "e" in items:
    run("e behave B1-B5", ["python3", "-I", os.path.join(split, "behave.py"), bm, tm], cwd=scratch)
if "f" in items:
    run("f roots K1-K8", ["python3", "-I", os.path.join(split, "roots.py"), os.path.join(trial, "plugins/datastash"),
                          fn], cwd=scratch)
if "g" in items:
    run("g hooktime", ["bash", os.path.join(split, "hooktime.sh"), "--base", bm, "--head", tm, "--runs", "20",
                       "--warm", "3"])
    run("g clitime", ["python3", "-I", os.path.join(here, "clitime.py"), os.path.join(base, "plugins/datastash"),
                      os.path.join(trial, "plugins/datastash")], cwd=scratch)
say("#### done")
