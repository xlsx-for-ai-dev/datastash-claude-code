#!/usr/bin/env python3
"""backstop.py: the full test sets once per new deploy/main head and release, one record per sha (XLI-758; stdlib
only; it blocks nothing: card 12b reads the records). XPM's crontab runs `pass` every 10 minutes.
  backstop.py pass --root DIR [--remote URL] [--set-timeout SECONDS] [--trash TRASH]
    One pass under DIR/lock; a second pass while one runs prints "backstop: another pass is running; skipped" and
    exits 0. First it moves every DIR/tmp entry untouched for 3 days into TRASH/backstop-tmp-<UTC time>/ (TRASH
    default ~/trash; never a delete; records stay). While a set an earlier pass started still runs (the leader in
    a DIR/logs/<folder>/pid is alive with OUT = that folder in its environment) it prints "backstop: an earlier run
    is still going (<folder>, pid <pid>); skipped" and exits 0. Fetches DIR/clone (cloned from URL on the first
    pass; git's ssh runs as SSH below, so a dead link ends the call) and
    appends to DIR/seen.tsv one row (time, ref, sha, how) per watched ref whose sha moved: main, release-* heads, v*
    tags (peeled). On the first pass main's row is "first" and every other ref's "seed"; later rows are "new".
    Every sha a first or new row names that has no DIR/records/<sha>.json is run (main rows first, then in row
    order): attempt n (the nth line appended to DIR/runs/<sha>.started) checks DIR/clone out at the sha and runs
    `bash test/run-sets.sh install` then `function`, each in a fresh DIR/logs/<sha>-<set>-<n>/, detached in its
    own session and killed after SECONDS (default 1800), with TMPDIR=DIR/tmp, SELECT_LOG_DIR=DIR/selectlog and
    SELECT_BASE = the newest recorded main head that is an ancestor of the sha (else unset: no base, so no escapes).
    A sha started twice without a record is not run again: its record is red, "started 2 times, never finished".
    Record (JSON): sha, kinds (the refs whose first/new rows name it), start, end, result (green when both sets exit
    0, else red), why, sets (per set: rc, files, passed, skipped, collected, seconds), failed_files, failed_ids,
    picker (per set: the shadow picker's last line, or "no hook"), escapes (the "escape" lines of the selector
    records named on those lines), select_base. Prints "backstop: <sha12> <result>".
  backstop.py window --root DIR --since TIME
    Main heads in the window (the head at TIME plus every main row from TIME on; TIME as in seen.tsv, UTC) and how
    many are releases (a "new" main row that is a release PIN: a release-* row names its sha, or the "ref" values of
    .claude-plugin/marketplace.json there differ from the previous main row's; a plain fast-forward is not one),
    recorded, red and missing. Exit 0 only when the window holds a release and every main head has its record;
    else 1. pass exits 4 when a git call fails ("cannot check"), 2 when there is no clone and no --remote."""
import argparse
import datetime
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

SETS = ("install", "function")
SUMMARY = re.compile(r"^== \w+ set: (\d+) files, (\d+) passed, (\d+) skipped of (\d+) collected, (\d+)s$", re.M)
TOTALS = ("files", "passed", "skipped", "collected", "seconds")
DETACHED = 'echo $$ > "$OUT/pid"; bash test/run-sets.sh "$0" > "$OUT/log" 2>&1; echo $? > "$OUT/rc"'
SSH = "ssh -o BatchMode=yes -o ConnectTimeout=30 -o ServerAliveInterval=15 -o ServerAliveCountMax=4"


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(cwd, *args):
    return subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, check=True).stdout


def rows(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [x.rstrip("\n").split("\t") for x in f if x.strip() and not x.startswith("time\t")]


def record_path(root, sha):
    return os.path.join(root, "records", sha + ".json")


def sight(root, clone):
    """Append one seen.tsv row per watched ref whose sha moved; return every row."""
    path = os.path.join(root, "seen.tsv")
    first = not os.path.exists(path)
    last = {r[1]: r[2] for r in rows(path)}
    out = git(clone, "for-each-ref", "--format=%(refname)\t%(objectname)\t%(*objectname)", "refs/remotes/origin/main",
              "refs/remotes/origin/release-*", "refs/tags/v*")
    t = now()
    with open(path, "a", encoding="utf-8") as f:
        if first:
            f.write("time\tref\tsha\thow\n")
        for ref, sha, peeled in (x.split("\t") for x in out.splitlines()):
            ref, sha = re.sub(r"^refs/(remotes/origin|tags)/", "", ref), peeled or sha
            if last.get(ref) != sha:
                f.write(f"{t}\t{ref}\t{sha}\t{('first' if ref == 'main' else 'seed') if first else 'new'}\n")
    return rows(path)


def sweep(root, trash, days=3):
    """Move DIR/tmp entries untouched for `days` days to TRASH/backstop-tmp-<UTC time>/ (never a delete)."""
    tmp, cut = os.path.join(root, "tmp"), time.time() - days * 86400
    old = [n for n in sorted(os.listdir(tmp)) if os.lstat(os.path.join(tmp, n)).st_mtime < cut] if os.path.isdir(
        tmp) else []
    dest = os.path.join(trash, "backstop-tmp-" + now().replace(":", ""))
    for n in old:
        os.makedirs(dest, exist_ok=True)
        shutil.move(os.path.join(tmp, n), os.path.join(dest, n))


def live_run(root):
    """The first DIR/logs folder (by name) whose set leader is still alive with OUT = that folder, else None."""
    logs = os.path.join(root, "logs")
    for name in sorted(os.listdir(logs)) if os.path.isdir(logs) else []:
        try:
            pid = int(open(os.path.join(logs, name, "pid")).read())
            env = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
        except (OSError, ValueError):
            continue
        if ("OUT=" + os.path.join(logs, name)).encode() in env:
            return name, pid
    return None


def run_set(clone, name, env, out, limit):
    """One set, detached in its own session (no Claude Code above the tests); killed with its group after limit s."""
    os.makedirs(out, exist_ok=True)
    subprocess.run(["setsid", "-f", "sh", "-c", DETACHED, name], cwd=clone, env=dict(env, OUT=out),
                   stdin=subprocess.DEVNULL, check=True)
    rc_file, end = os.path.join(out, "rc"), time.time() + limit
    while not (os.path.exists(rc_file) and os.path.getsize(rc_file)):
        if time.time() > end:
            try:
                os.killpg(int(open(os.path.join(out, "pid")).read()), signal.SIGKILL)
            except (OSError, ValueError):
                pass
            return "timeout"
        time.sleep(1)
    return int(open(rc_file).read())


def run_one(root, clone, sha, seen, limit):
    started, rec = os.path.join(root, "runs", sha + ".started"), {"sha": sha, "start": now()}
    rec["kinds"] = sorted({r[1] for r in seen if r[2] == sha and r[3] != "seed"})
    sets, failed_files, failed_ids, picker, escapes, why = {}, [], [], {}, [], []
    mains = [r[2] for r in seen if r[1] == "main" and r[2] != sha and os.path.exists(record_path(root, r[2]))]
    base = next((m for m in reversed(mains) if subprocess.run(["git", "-C", clone, "merge-base", "--is-ancestor", m,
                                                               sha], capture_output=True).returncode == 0), None)
    if len(rows(started)) >= 2:
        why.append("started 2 times, never finished")
    else:
        os.makedirs(os.path.dirname(started), exist_ok=True)
        with open(started, "a", encoding="utf-8") as f:
            f.write(now() + "\n")
        n = len(rows(started))
        git(clone, "checkout", "--quiet", "--detach", "--force", sha)
        env = {k: v for k, v in os.environ.items() if k not in ("SELECT_BASE", "RUN_SETS_DETACHED", "GIT_SSH_COMMAND")}
        env.update(TMPDIR=os.path.join(root, "tmp"), SELECT_LOG_DIR=os.path.join(root, "selectlog"),
                   RUN_SETS_DETACHED="1", **({"SELECT_BASE": base} if base else {}))
        os.makedirs(env["TMPDIR"], exist_ok=True)
        for name in SETS:
            out = os.path.join(root, "logs", f"{sha}-{name}-{n}")
            rc = run_set(clone, name, env, out, limit)
            log = open(os.path.join(out, "log"), encoding="utf-8", errors="replace").read()
            m = SUMMARY.search(log)
            sets[name] = dict(rc=rc, **dict(zip(TOTALS, map(int, m.groups()))) if m else {})
            failed_files += re.findall(r"^FAIL (\S+) \(exit", log, re.M)
            failed_ids += re.findall(r"^\s+(?:FAILED|ERROR) (\S+)", log, re.M)
            lines = [x for x in log.splitlines() if x.startswith(("select (shadow", "shadow: "))]
            picker[name] = lines[-1] if lines else "no hook"
            m = re.search(r"\((/[^()]+\.tsv)\)$", picker[name])
            if m and os.path.exists(m[1]):
                escapes += [x.split("\t", 1)[1].rstrip("\n") for x in open(m[1], encoding="utf-8")
                            if x.startswith("escape\t")]
            if rc != 0:
                why.append(f"{name} set: " + (f"no result in {limit} s" if rc == "timeout" else f"exit {rc}"))
    rec.update(end=now(), result="red" if why else "green", why="; ".join(why), sets=sets,
               failed_files=failed_files, failed_ids=failed_ids, picker=picker, escapes=escapes,
               select_base=base or "-")
    path = record_path(root, sha)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    os.replace(path + ".part", path)
    print(f"backstop: {sha[:12]} {rec['result']} ({', '.join(rec['kinds']) or '-'}){': ' + rec['why'] if why else ''}")


def do_pass(a):
    root = os.path.abspath(a.root)
    os.makedirs(root, exist_ok=True)
    lock = open(os.path.join(root, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("backstop: another pass is running; skipped")
        return 0
    sweep(root, os.path.abspath(a.trash))
    busy = live_run(root)
    if busy:
        print(f"backstop: an earlier run is still going ({busy[0]}, pid {busy[1]}); skipped")
        return 0
    os.environ["GIT_SSH_COMMAND"] = SSH
    clone = os.path.join(root, "clone")
    if not os.path.isdir(clone):
        if not a.remote:
            print("backstop: no clone yet: give --remote URL", file=sys.stderr)
            return 2
        subprocess.run(["git", "clone", "--quiet", a.remote, clone], check=True, capture_output=True, text=True)
    git(clone, "fetch", "--quiet", "--prune", "--force", "--tags", "origin")
    seen = sight(root, clone)
    todo = []
    for r in sorted(seen, key=lambda r: r[1] != "main"):
        if r[3] != "seed" and r[2] not in todo and not os.path.exists(record_path(root, r[2])):
            todo.append(r[2])
    for sha in todo:
        run_one(root, clone, sha, seen, a.set_timeout)
    return 0


def market(root, sha):
    """The "ref" values of .claude-plugin/marketplace.json at sha ([] when the clone or the file has none)."""
    r = subprocess.run(["git", "-C", os.path.join(root, "clone"), "show", sha + ":.claude-plugin/marketplace.json"],
                       capture_output=True, text=True)
    return re.findall(r'"ref"\s*:\s*"([^"]*)"', r.stdout) if r.returncode == 0 else []


def window(a):
    root = os.path.abspath(a.root)
    seen = rows(os.path.join(root, "seen.tsv"))
    main, cut = [r for r in seen if r[1] == "main"], {r[2] for r in seen if r[1].startswith("release-")}
    before = [r[2] for r in main if r[0] < a.since]
    pins = [r[2] for i, r in enumerate(main) if r[0] >= a.since and r[3] == "new" and (
        r[2] in cut or market(root, r[2]) not in ([], market(root, main[i - 1][2]) if i else []))]
    heads = list(dict.fromkeys(before[-1:] + [r[2] for r in main if r[0] >= a.since]))
    recs = [json.load(open(record_path(root, h))) for h in heads if os.path.exists(record_path(root, h))]
    red = sum(r["result"] != "green" for r in recs)
    print(f"backstop: window from {a.since}: main heads {len(heads)}, releases {len(pins)}, recorded {len(recs)}, "
          f"red {red}, missing {len(heads) - len(recs)}")
    return 0 if pins and len(recs) == len(heads) else 1


def main():
    ap = argparse.ArgumentParser(prog="backstop.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pass")
    p.add_argument("--root", required=True)
    p.add_argument("--remote")
    p.add_argument("--set-timeout", type=int, default=1800)
    p.add_argument("--trash", default=os.path.expanduser("~/trash"))
    w = sub.add_parser("window")
    w.add_argument("--root", required=True)
    w.add_argument("--since", required=True)
    a = ap.parse_args()
    try:
        return do_pass(a) if a.cmd == "pass" else window(a)
    except subprocess.CalledProcessError as e:
        print(f"backstop: cannot check ({' '.join(e.cmd[:4])}: {(e.stderr or '').strip()[-200:]})", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
