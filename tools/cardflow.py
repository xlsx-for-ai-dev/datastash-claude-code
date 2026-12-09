#!/usr/bin/env python3
"""cardflow.py: the card-flow gates (XLI-761), run by tools/plugin-release land before release-gate land.
  cardflow.py HEAD [--base REV]
The card commits are base..HEAD (base default HEAD: the release branch the card lands on), oldest first. Every one must
be a plain commit (one parent) whose subject starts with its card id (XLI-<n>). A test-writer commit is one whose
subject starts "XLI-<n> T:", "XLI-<n> T2:", "XLI-<n> T-1:", "XLI-<n> T-M:" or "XLI-<n> fix <k> T:"; every other card
commit is a builder commit. Refused (exit 1) unless all three gates pass:
  1. blind writer: every card in the range has a test-writer commit.
  2. land check, per card: every path the card's test-writer commits wrote is, at the card's last commit in the range,
     exactly as its last test-writer commit that touched it left it (absent if that commit deleted it); and no builder
     commit adds a skip or xfail line to a test/*.py file. (A later card's commit that changes an earlier card's test
     is that later card's own change, reviewed with it.)
  3. assert-fail: each test/**/test_*.py file a test-writer commit added or changed is run with pytest (one process per
     file, at that commit, in a shared clone TMPDIR/cardflow-clone-*) and every failure there is an AssertionError
     (or pytest.fail): no other exception, no collection error, no run that collects nothing or times out (1800 s),
     no run that ends without its pytest session end; and each card has at least one test that fails that way at its
     own test-writer commit.
The clone (and the per-run out file inside it, one JSON row per line) is made only when there are test runs. A run
that exits 0 deletes it; any refusal, git failure, other exception or timeout keeps it and prints "cardflow: kept
<dir> for debugging" on stderr. At the start of every run but a usage error, kept clones are cleaned up: only real
directories (lstat: a symlink is never followed or deleted) directly in TMPDIR named cardflow-clone-* that contain a
.git and whose folder mtime is more than 3 days (259200 s) old are deleted; nothing else is touched.
Commits in the range that are ancestors of (or are) the commit that added tools/cardflow.py at HEAD are not checked:
the gates hold for cards built after they exist. Only XPM runs it. Accidental builder test edits only: a commit given
a test-writer subject on purpose is out of scope.
Exit 0 all gates pass (one "ok:" line per card); 1 refused (each reason on stderr) or a git failure; 2 usage."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

CARD_RE = re.compile(r"^(XLI-\d+)\b")
T_RE = re.compile(r"^XLI-\d+ (?:fix \d+ )?T(?:\d+|-[0-9A-Z]+)?:")
TEST_RE = re.compile(r"^test/(?:.+/)?test_[^/]+\.py$")
SKIP_RE = re.compile(r"^\+.*(?:pytest\.mark\.(?:skip|skipif|xfail)\b|unittest\.(?:skip|skipIf|skipUnless|"
                     r"expectedFailure)\b|\.skipTest\(|pytest\.(?:skip|xfail)\()")
TIMEOUT = 1800
CLONE_PREFIX = "cardflow-clone-"
KEEP_FOR = 259200  # 3 days


class Refused(Exception):
    pass


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


_trees = {}


def blob(rev, path):
    """The object at path in commit rev, or None when the commit's tree has no such path; a git failure refuses."""
    if rev not in _trees:
        listing = git("ls-tree", "-r", "-z", "--full-tree", rev).split("\0")[:-1]
        _trees[rev] = {name: info.split()[2] for info, name in (entry.split("\t", 1) for entry in listing)}
    return _trees[rev].get(path)


def run_file(clone, sha, path, out):
    """Run one test file at sha in the clone; [(kind, test id, phase, exception)] and the reasons the run is bad."""
    git("checkout", "--quiet", "--force", "--detach", sha, cwd=clone)
    open(out, "w").close()
    env = dict(os.environ, CARDFLOW_OUT=out, PYTHONPATH=os.path.dirname(os.path.abspath(__file__)))
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "cardflow", path],
                           cwd=clone, capture_output=True, text=True, env=env, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return [], [f"{path} at {sha[:12]}: no result in {TIMEOUT} s"]
    with open(out) as f:
        rows = [json.loads(line) for line in f if line.strip()]
    bad = [] if r.returncode in (0, 1) else [f"{path} at {sha[:12]}: pytest exited {r.returncode}"]
    if not any(row[0] == "end" for row in rows):
        bad.append(f"{path}: pytest ended without its session end")
    return rows, bad


def cleanup():
    """Delete kept clones older than 3 days: real directories directly in TMPDIR named cardflow-clone-* with a .git."""
    tmp, now = tempfile.gettempdir(), time.time()
    for name in sorted(os.listdir(tmp)):
        if not name.startswith(CLONE_PREFIX):
            continue
        path = os.path.join(tmp, name)
        st = os.lstat(path)
        if (stat.S_ISDIR(st.st_mode) and os.path.lexists(os.path.join(path, ".git"))
                and st.st_mtime < now - KEEP_FOR):
            shutil.rmtree(path)


def check(head, base, made):
    """The three gates; a clone it makes is appended to made (the caller deletes or keeps it)."""
    head, base = git("rev-parse", head + "^{commit}").strip(), git("rev-parse", base + "^{commit}").strip()
    log = git("log", "--reverse", "--format=%H%x00%P%x00%s", f"{base}..{head}").splitlines()
    if not log:
        raise Refused(f"{head[:12]} has no commit that is not already on {base[:12]}")
    why, cards, last_t, runs = [], {}, {}, []
    born = git("log", "-1", "--diff-filter=A", "--format=%H", head, "--", "tools/cardflow.py").strip()
    before = set(git("rev-list", f"{base}..{born}").split()) if born else set()
    for line in log:
        sha, parents, subject = line.split("\0", 2)
        if sha in before:
            continue
        m = CARD_RE.match(subject)
        if len(parents.split()) != 1 or not m:
            raise Refused(f"{sha[:12]} ('{subject}') is a merge or names no card (XLI-<n>)")
        card = cards.setdefault(m.group(1), {"t": 0, "asserts": 0, "tip": sha})
        card["tip"] = sha
        fields = git("diff-tree", "--no-commit-id", "-r", "--no-renames", "--name-status", "-z", sha).split("\0")[:-1]
        if T_RE.match(subject):
            card["t"] += 1
            for status, path in zip(fields[0::2], fields[1::2]):
                last_t[(m.group(1), path)] = sha
                if status != "D" and TEST_RE.match(path):
                    runs.append((m.group(1), sha, path))
        else:
            diff = git("show", "--format=", "-U0", sha, "--", "test/*.py", "test/**/*.py")
            if any(SKIP_RE.match(x) for x in diff.splitlines()):
                why.append(f"{sha[:12]} ('{subject}'), a builder commit, adds a skip or xfail line to a test file")
    for card, c in cards.items():
        if not c["t"]:
            why.append(f"{card} has no test-writer commit ('{card} T: ...') in {base[:12]}..{head[:12]}")
    for (card, path), t in sorted(last_t.items()):
        tip = cards[card]["tip"]
        if blob(t, path) != blob(tip, path):
            later = git("log", "--format=%h %s", f"{t}..{tip}", "--", path).strip().replace("\n", "; ")
            why.append(f"{path}: {card}'s test writer's {t[:12]} is not what {card} lands (changed by: {later})")
    if runs:
        clone = tempfile.mkdtemp(prefix=CLONE_PREFIX)
        made.append(clone)
        git("clone", "--quiet", "--shared", "--no-checkout", git("rev-parse", "--show-toplevel").strip(), clone)
    for card, sha, path in runs:
        rows, bad = run_file(clone, sha, path, os.path.join(clone, ".git", "cardflow-out.jsonl"))
        why += bad
        why += [f"{path} at {sha[:12]}: {r[1]} ({r[2]}) raised {r[3]}, not an assertion"
                for r in rows if r[0] == "other"]
        cards[card]["asserts"] += sum(1 for r in rows if r[0] == "assert")
    for card, c in cards.items():
        if c["t"] and not c["asserts"]:
            why.append(f"{card}: no test-writer test fails by assertion at its own commit")
    if why:
        raise Refused("\n  ".join(why))
    for card, c in cards.items():
        print(f"ok: {card}: {c['t']} test-writer commits, {c['asserts']} tests fail by assertion there, "
              "none changed after")
    print(f"ok: card-flow {base[:12]}..{head[:12]} ({len(before)} commits from before tools/cardflow.py not checked)")


def pytest_runtest_makereport(item, call):
    """pytest plugin (-p cardflow at a test-writer commit): one row per exception a test phase raised."""
    if call.excinfo is not None:
        import unittest
        import _pytest.outcomes as oc
        kind = ("skip" if call.excinfo.errisinstance((oc.Skipped, unittest.SkipTest)) else
                "assert" if call.excinfo.errisinstance((AssertionError, oc.Failed)) else "other")
        with open(os.environ["CARDFLOW_OUT"], "a") as f:
            f.write(json.dumps([kind, item.nodeid, call.when, call.excinfo.typename]) + "\n")


def pytest_collectreport(report):
    if report.failed:
        with open(os.environ["CARDFLOW_OUT"], "a") as f:
            f.write(json.dumps(["other", report.nodeid or "(the file)", "collect", "a collection error"]) + "\n")


def pytest_sessionfinish(session, exitstatus):
    """The end-of-session row: a run whose out file lacks it never reached its session end."""
    with open(os.environ["CARDFLOW_OUT"], "a") as f:
        f.write(json.dumps(["end", "(session)", "finish", int(exitstatus)]) + "\n")


def main(argv):
    rest, base = [], "HEAD"
    it = iter(argv)
    for a in it:
        if a == "--base":
            base = next(it, "")
        else:
            rest.append(a)
    if len(rest) != 1 or not base:
        print(__doc__, file=sys.stderr)
        return 2
    made, rc = [], None
    try:
        cleanup()
        os.chdir(git("rev-parse", "--show-toplevel").strip())
        check(rest[0], base, made)
        rc = 0
    except Refused as e:
        print(f"cardflow: refused: {e}", file=sys.stderr)
        rc = 1
    finally:
        for clone in made:
            if rc == 0:
                shutil.rmtree(clone)
            else:
                print(f"cardflow: kept {clone} for debugging", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
