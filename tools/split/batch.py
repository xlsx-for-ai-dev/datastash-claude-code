#!/usr/bin/env python3
"""XLI-871 batch driver (Freeze 1 Done-test, XLI-871). batch.py --batch N --trailers FILE [--trial] TREE SCRATCH COMP...
Per component, in the order given, at the current build head: planner.py plan then planner.py apply (the landed
planner in TREE/tools/split; pinned TREE/tools/arch/out/place.tsv, TREE/test/old_key_ratchet_baseline.json,
--tests TREE/test, default --min-lines), exactly the invocation of tools/split/dry.py. Then one
git commit of plugins/datastash/scripts made from the tools' output, its message holding the tools' result lines.
Subject "XLI-871 batch N: move component C into parts/ by planner.py" (--trial: the trial's own subject and line);
FILE's text (the attribution lines) is appended to each message as is. rc 2, before any plan or commit, when --batch
(a number) or --trailers is missing, or FILE is missing or empty.
Stops at the first rc other than 0 (prints STOP). A component whose plan has 0 runs is skipped (no apply, no commit).
Plans and apply logs go to SCRATCH/plans and SCRATCH/logs-<C> (the tools write them)."""
import os
import subprocess
import sys

opts, pos, i, argv = {}, [], 0, sys.argv[1:]
while i < len(argv):
    if argv[i] == "--trial":
        opts["trial"], i = True, i + 1
    elif argv[i] in ("--batch", "--trailers") and i + 1 < len(argv):
        opts[argv[i][2:]], i = argv[i + 1], i + 2
    else:
        pos.append(argv[i])
        i += 1
why = None
if not opts.get("batch", "").isdigit():
    why = "--batch <N> (a number) is required"
elif not opts.get("trailers"):
    why = "--trailers <file> is required"
elif not os.path.isfile(opts["trailers"]):
    why = f"the trailers file {opts['trailers']} is missing"
else:
    with open(opts["trailers"], encoding="utf-8") as f:
        trailers = f.read()
    if not trailers.strip():
        why = f"the trailers file {opts['trailers']} is empty"
if why:
    print(f"batch.py: refused: {why}; nothing planned or committed", file=sys.stderr)
    sys.exit(2)
batch, trial_mode = opts["batch"], opts.get("trial", False)
trial, scratch, comps = pos[0], pos[1], pos[2:]
roots = [r for r in dict.fromkeys([os.path.abspath(trial) + "/", trial.rstrip("/") + "/"]) if r != "/"]


def rel(text):  # the commit body is repo-relative: TREE's root prefix (absolute, then as given) becomes nothing
    for r in roots:
        text = text.replace(r, "")
    return text


script = os.path.join(trial, "plugins/datastash/scripts/datastash")
split = os.path.join(trial, "tools", "split")
place = os.path.join(trial, "tools/arch/out/place.tsv")
baseline = os.path.join(trial, "test/old_key_ratchet_baseline.json")
tests = os.path.join(trial, "test")
os.makedirs(os.path.join(scratch, "plans"), exist_ok=True)


_log = open(os.path.join(scratch, "batch-" + "".join(comps) + ".log"), "a", encoding="utf-8")
_print = print


def print(*a):  # noqa: A001  (also into the batch log, for a run the harness may background)
    s = " ".join(str(x) for x in a)
    _print(s, flush=True)
    _log.write(s + "\n")
    _log.flush()


def run(args, cwd=scratch):
    r = subprocess.run(["python3", "-I"] + args, capture_output=True, text=True, cwd=cwd)
    return r.returncode, r.stdout + r.stderr


def git(*args, inp=None):
    r = subprocess.run(["git", "-C", trial] + list(args), capture_output=True, text=True, input=inp)
    return r.returncode, (r.stdout + r.stderr).strip()


def lines():
    with open(script, "rb") as f:
        return f.read().count(b"\n")


for c in comps:
    name = "comp_" + c.lower()
    plan = os.path.join(scratch, "plans", c + ".json")
    logs = os.path.join(scratch, "logs-" + c)
    before = lines()
    _, head = git("rev-parse", "HEAD")
    pargs = [os.path.join(split, "planner.py"), "plan", "--script", script, "--place", place, "--baseline", baseline,
             "--component", c, "--name", name, "--out", plan, "--tests", tests]
    rc, out = run(pargs)
    print(f"== {c} at {head[:12]} main {before}: plan rc {rc}")
    summary = [ln for ln in out.splitlines() if ln.startswith("planner:") and " run " not in ln[:20]]
    for ln in out.splitlines():
        print("  " + ln)
    if rc != 0:
        print(f"STOP: {c} plan rc {rc}")
        sys.exit(rc)
    if " 0 runs" in out:
        print(f"  {c}: 0 runs, skipped (no apply, no commit)")
        continue
    rc, aout = run([os.path.join(split, "planner.py"), "apply", "--script", script, "--plan", plan, "--logs", logs,
                    "--tests", tests])
    print(f"  apply rc {rc}")
    with open(os.path.join(scratch, f"apply-{c}.out"), "w", encoding="utf-8") as f:
        f.write(aout)
    res = [ln for ln in aout.splitlines() if ln.startswith(("proof:", "reassemble:", "cycles:", "planner:"))]
    for ln in aout.splitlines():
        print("  " + ln)
    if rc != 0:
        print(f"STOP: {c} apply rc {rc}")
        sys.exit(rc)
    after = lines()
    subject = (f"TRIAL-ONLY: move component {c} into parts/ by planner.py (XLI-871 trial/freeze1)" if trial_mode
               else f"XLI-871 batch {batch}: move component {c} into parts/ by planner.py")
    never = ("\n\nNever lands as is: each batch PR is rebuilt on the real loader (XLI-764) at its own base (XPM rulings 2, 4)."
             if trial_mode else "")
    msg = rel(subject + "\n\n"
           f"Made by the landed planner at {head}, nothing by hand:\n"
           f"python3 -I tools/split/planner.py plan --script plugins/datastash/scripts/datastash"
           f" --place tools/arch/out/place.tsv --baseline test/old_key_ratchet_baseline.json --component {c}"
           f" --name {name} --out <scratch>/plans/{c}.json --tests test   (rc 0)\n"
           f"python3 -I tools/split/planner.py apply --script plugins/datastash/scripts/datastash"
           f" --plan <scratch>/plans/{c}.json --logs <scratch>/logs-{c} --tests test   (rc 0)\n"
           f"main {before} -> {after} lines\n\nplan:\n" + "\n".join(summary) + "\n\napply:\n" + "\n".join(res) +
           never) + "\n\n" + trailers
    rc, o = git("add", "-A", "plugins/datastash/scripts")
    if rc:
        print("STOP: git add", o)
        sys.exit(rc)
    rc, o = git("commit", "-q", "-F", "-", inp=msg)
    if rc:
        print("STOP: git commit", o)
        sys.exit(rc)
    _, new = git("rev-parse", "HEAD")
    _, files = git("show", "--stat", "--format=", "HEAD")
    print(f"  commit {new} ({files.splitlines()[-1] if files else ''})")
