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
     file, at that commit, in a shared clone under TMPDIR, left in place) and every failure there is an AssertionError
     (or pytest.fail): no other exception, no collection error, no run that collects nothing or times out (1800 s);
     and each card has at least one test that fails that way at its own test-writer commit.
Commits in the range that are ancestors of (or are) the commit that added tools/cardflow.py at HEAD are not checked:
the gates hold for cards built after they exist. Only XPM runs it. Accidental builder test edits only: a commit given
a test-writer subject on purpose is out of scope.
Exit 0 all gates pass (one "ok:" line per card); 1 refused (each reason on stderr) or a git failure; 2 usage."""
import os
import re
import subprocess
import sys
import tempfile

CARD_RE = re.compile(r"^(XLI-\d+)\b")
T_RE = re.compile(r"^XLI-\d+ (?:fix \d+ )?T(?:\d+|-[0-9A-Z]+)?:")
TEST_RE = re.compile(r"^test/(?:.+/)?test_[^/]+\.py$")
SKIP_RE = re.compile(r"^\+.*(?:pytest\.mark\.(?:skip|skipif|xfail)\b|unittest\.(?:skip|skipIf|skipUnless|"
                     r"expectedFailure)\b|\.skipTest\(|pytest\.(?:skip|xfail)\()")
TIMEOUT = 1800


class Refused(Exception):
    pass


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)
    if r.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def blob(rev, path):
    r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{rev}:{path}"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def run_file(clone, sha, path, out):
    """Run one test file at sha in the clone; [(kind, test id, phase, exception)] and a reason when the run is bad."""
    git("checkout", "--quiet", "--force", "--detach", sha, cwd=clone)
    open(out, "w").close()
    env = dict(os.environ, CARDFLOW_OUT=out, PYTHONPATH=os.path.dirname(os.path.abspath(__file__)))
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "cardflow", path],
                           cwd=clone, capture_output=True, text=True, env=env, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return [], f"{path} at {sha[:12]}: no result in {TIMEOUT} s"
    with open(out) as f:
        rows = [line.rstrip("\n").split("\t") for line in f if line.strip()]
    bad = None if r.returncode in (0, 1) else f"{path} at {sha[:12]}: pytest exited {r.returncode}"
    return rows, bad


def check(head, base):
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
        names = git("diff-tree", "--no-commit-id", "-r", "--no-renames", "--name-status", sha).splitlines()
        if T_RE.match(subject):
            card["t"] += 1
            for row in names:
                status, path = row.split("\t", 1)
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
    clone = tempfile.mkdtemp(prefix="cardflow-")
    if runs:
        git("clone", "--quiet", "--shared", "--no-checkout", git("rev-parse", "--show-toplevel").strip(), clone)
    for card, sha, path in runs:
        rows, bad = run_file(clone, sha, path, clone + "-out.tsv")
        why += [bad] if bad else []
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
    print(f"ok: card-flow {base[:12]}..{head[:12]} ({len(before)} commits from before tools/cardflow.py not checked;"
          f" runs kept in {clone})")


def pytest_runtest_makereport(item, call):
    """pytest plugin (-p cardflow at a test-writer commit): one row per exception a test phase raised."""
    if call.excinfo is not None:
        import unittest
        import _pytest.outcomes as oc
        kind = ("skip" if call.excinfo.errisinstance((oc.Skipped, unittest.SkipTest)) else
                "assert" if call.excinfo.errisinstance((AssertionError, oc.Failed)) else "other")
        with open(os.environ["CARDFLOW_OUT"], "a") as f:
            f.write(f"{kind}\t{item.nodeid}\t{call.when}\t{call.excinfo.typename}\n")


def pytest_collectreport(report):
    if report.failed:
        with open(os.environ["CARDFLOW_OUT"], "a") as f:
            f.write(f"other\t{report.nodeid or '(the file)'}\tcollect\ta collection error\n")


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
    try:
        os.chdir(git("rev-parse", "--show-toplevel").strip())
        check(rest[0], base)
    except Refused as e:
        print(f"cardflow: refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
