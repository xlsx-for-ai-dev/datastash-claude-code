#!/usr/bin/env python3
"""lanelock.py: the plugin lane lock by map area (XLI-760, REFACTOR P1-13; stdlib only; ops tooling, moves no code).
It never fetches, pushes or writes inside the repo; its only writes are under STATE, under the flock STATE/lock.
  claim CARD (--head REV | --names N1,N2,...) [--lane L]: REF = `git merge-base REV MAIN` (--head), else MAIN. The map
    is rebuilt in memory from REF's whole program: plugins/datastash/scripts/datastash with its parts pasted back
    (reassemble.py's rule, from git objects; never a saved table): rows = top-level statements, each from the line
    after the previous one's end to its own end; a row's area = the number of "# ---" lines (column 0) at or before its
    first line (decorators included); in_areas of an area = the distinct other areas holding a row that loads a name
    first bound in it; HUBS = the areas with in_areas >= 25. CARD's names: --head: of every REF row holding a changed
    line on REF's side of `git diff -U0 REF REV` in the main file or a part listed at REF, at its program line (a pure
    insertion after line a: rows a and a+1; a row binding no name gives the nearest named row, before it first); its
    paths: every other path the diff modifies or deletes, and every changed scripts/parts/ path that is not a part
    listed at REF (MANIFEST included); --names: the names given (each bound at REF). Every other claim's names are placed on
    the SAME map. HELD (rc 1, no claim written) when another claim shares an area or a path, CARD reaches a hub and
    another claim exists, another claim reaches a hub, or another claim names a name REF does not bind; the hub, area and
    path holds are lifted when CARD and that claim carry one EPM stack line naming both, as does every card it names
    (`stack: <cards> (EPM <n>)` in `~/bin/linear-card comments CARD`, or $LANELOCK_COMMENTS; XLI-1471). Else
    STATE/claims/CARD.json is written with MAIN's sha (a re-claim by the same card replaces its own) and rc 0.
  release CARD: moves STATE/claims/CARD.json to STATE/released/CARD-<UTC>.json (never a delete).
  show: every claim, its areas on MAIN's map ("stale" when older than 3 days; it still holds), then the hubs.
  hubs [--rev REV]: the hubs at REV (default MAIN); needs no STATE.
  common: --repo ROOT (default .) --main REF (default refs/remotes/deploy/main) --state DIR (else $LANELOCK_STATE).
One shared MAIN: claim and show stop (rc 4) when any claim's stored MAIN is not an ancestor of (or is) this run's MAIN.
Then, before claim and show, a claim whose head is not its base and is in MAIN (landed) moves to released/.
Exit: 0 done; 1 held; 3 refused (usage, unknown card or name, no STATE); 4 cannot check, fail closed, no claim written
(git fails; at REF no script, a layout error (reassemble.py's rule), a program that does not parse, a diff that lists
the script or a listed part but has no hunk; an unreadable claim file; a claim under another MAIN; any other error)."""
import argparse
import ast
import bisect
import collections
import datetime
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "split"))
import reassemble as ra  # noqa: E402

MAIN = "plugins/datastash/scripts/datastash"
PARTS = "plugins/datastash/scripts/parts/"
MANIFEST = PARTS + "MANIFEST"
HUB_MIN = 25
STALE_DAYS = 3
CARD = re.compile(r"[A-Z]+-[0-9]+")
SHA = re.compile(r"[0-9a-f]{40}")
TIME = "%Y-%m-%dT%H:%M:%SZ"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
DIFF = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")
STACK = re.compile(r"^stack: ((?:[A-Z]+-[0-9]+ )+)\(EPM ([0-9]+)\)\s*$", re.M)
_stacks = {}


class Stop(Exception):
    """Ends the run: rc and the lines to print."""
    def __init__(self, rc, *lines):
        super().__init__(rc)
        self.rc, self.lines = rc, lines


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(3, f"lanelock: refused: {message}")


def git(root, *args):
    r = subprocess.run(["git", "-C", root, "-c", "color.ui=never", *args], capture_output=True, text=True)
    if r.returncode:
        raise Stop(4, f"lanelock: cannot check: git {args[0]}: {(r.stderr.strip().splitlines() or ['failed'])[0]}")
    return r.stdout


def blob(root, oid):
    """A git blob's bytes; a git error stops the run."""
    r = subprocess.run(["git", "-C", root, "cat-file", "blob", oid], capture_output=True)
    if r.returncode:
        raise Stop(4, f"lanelock: cannot check: git cat-file blob {oid[:12]}")
    return r.stdout


def is_in(root, sha, main):
    """True when sha is an ancestor of (or is) main; a git error stops the run."""
    r = subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", sha, main], capture_output=True)
    if r.returncode not in (0, 1):
        raise Stop(4, f"lanelock: cannot check: git merge-base --is-ancestor {sha[:12]} {main[:12]}")
    return r.returncode == 0


def names_bound(node):
    """map.py's rule: the names a top-level statement binds."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    out = []
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
            out += [x.id for x in ast.walk(t) if isinstance(x, ast.Name)]
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        out += [(a.asname or a.name).split(".")[0] for a in node.names]
    elif isinstance(node, (ast.Try, ast.If)):
        for sub in ast.walk(node):
            if sub is not node and isinstance(sub, (ast.Assign, ast.FunctionDef, ast.Import, ast.ImportFrom)):
                out += names_bound(sub)
    return out


class Map:
    """The area map of the main script at one sha, rebuilt from git objects."""
    def __init__(self, root, sha):
        self.sha = sha
        blobs = {p: b.split(" ")[2] for b, p in (row.split("\t", 1) for row in
                                                  git(root, "ls-tree", "-r", sha, "--", MAIN, PARTS).splitlines())}
        if MAIN not in blobs:
            raise Stop(4, f"lanelock: cannot check: no {MAIN} at {sha[:12]}")

        def read(path):
            return blob(root, blobs[path]) if path in blobs else None
        try:
            manifest = read(MANIFEST)
            prog, self.parts, self.at = ra.line_map(read(MAIN), None if manifest is None else manifest.decode("utf-8"),
                                                    lambda name: read(PARTS + name + ".py"))
        except (ra.LayoutError, UnicodeDecodeError) as e:
            raise Stop(4, f"lanelock: cannot check: layout at {sha[:12]}: {e}")
        src = prog.decode("utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            raise Stop(4, f"lanelock: cannot check: the script does not parse at {sha[:12]}: line {e.lineno}")
        marks = [1] + [i for i, line in enumerate(src.splitlines(), 1) if line.startswith("# ---")]
        self.rows, prev = [], 0
        for node in tree.body:
            first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            self.rows.append((prev + 1, node.end_lineno, names_bound(node), bisect.bisect_right(marks, first) - 1, node))
            prev = node.end_lineno
        if not self.rows:
            raise Stop(4, f"lanelock: cannot check: the script has no statements at {sha[:12]}")
        self.ends = [r[1] for r in self.rows]
        defined = {}
        for i, r in enumerate(self.rows):
            for n in r[2]:
                defined.setdefault(n, i)
        ins = collections.defaultdict(set)
        for r in self.rows:
            for n in {x.id for x in ast.walk(r[4]) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)} - set(r[2]):
                if n in defined and self.rows[defined[n]][3] != r[3]:
                    ins[self.rows[defined[n]][3]].add(r[3])
        self.area = collections.defaultdict(set)  # a name bound in several areas maps to every one of them
        for r in self.rows:
            for n in r[2]:
                self.area[n].add(r[3])
        self.area = dict(self.area)
        self.hubs = sorted(k for k, v in ins.items() if len(v) >= HUB_MIN)

    def keys_at(self, line):
        """Names of the row holding line (a nameless row: its nearest named row, before it first)."""
        i = min(bisect.bisect_left(self.ends, max(line, 1)), len(self.rows) - 1)
        for j in [i] + list(range(i - 1, -1, -1)) + list(range(i + 1, len(self.rows))):
            if self.rows[j][2]:
                return set(self.rows[j][2])
        return set()

    def areas(self, names):
        """(areas, names this map does not bind)."""
        return set().union(*(self.area[n] for n in names if n in self.area)), sorted(n for n in names if n not in self.area)


def diff_keys(root, m, head):
    names, paths, lines, listed, hunks = set(), set(), set(), [], False
    prog = {MAIN: ""} | {PARTS + n + ".py": n for n in m.parts}  # the program's files at REF: path -> line_map file
    for row in git(root, *DIFF, "--name-status", "--no-renames", m.sha, head).splitlines():
        st, p = row.split("\t", 1)
        if p in prog:
            listed.append(p)
        elif st[0] in "MDT" or p.startswith(PARTS):
            paths.add(p)
    file = None
    for row in git(root, *DIFF, "-U0", m.sha, head, "--", MAIN, PARTS).splitlines():
        if row.startswith("diff --git a/"):
            file = prog.get(row[len("diff --git a/"):].split(" b/")[0])
        h = HUNK.match(row)
        if h and file is not None:
            hunks = True
            a, n = int(h[1]), 1 if h[2] is None else int(h[2])
            lines.update(x for x in (m.at(file, k) for k in (range(a, a + n) if n else (a, a + 1))) if x)
    if listed and not hunks:
        raise Stop(4, f"lanelock: cannot check: the diff lists {listed[0]} but no hunk parses")
    for ln in lines:
        names |= m.keys_at(ln)
    return names, paths


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def strs(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def read_claims(state):
    out = {}
    d = os.path.join(state, "claims")
    for f in sorted(os.listdir(d)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                c = json.load(fh)
            if not (isinstance(c, dict) and c.get("card") == f[:-5] and strs(c.get("names")) and strs(c.get("paths"))
                    and all(isinstance(c.get(k), str) and SHA.fullmatch(c[k]) for k in ("base", "main"))
                    and (c.get("head") is None or isinstance(c["head"], str) and SHA.fullmatch(c["head"]))
                    and isinstance(c.get("lane"), str) and isinstance(c.get("time"), str)):
                raise ValueError("not a claim")
            datetime.datetime.strptime(c["time"], TIME)
        except (OSError, ValueError) as e:
            raise Stop(4, f"lanelock: cannot check: unreadable claim {f}: {e}")
        out[c["card"]] = c
    return out


def one_main(root, claims, main):
    """Every claim was made under this run's MAIN or an ancestor of it, else stop (one shared MAIN, moving forward)."""
    for card, c in sorted(claims.items()):
        if not is_in(root, c["main"], main):
            raise Stop(4, f"lanelock: cannot check: {card} was claimed under MAIN {c['main'][:12]}, "
                          f"not in this run's MAIN {main[:12]}")


def write_claim(state, rec):
    path = os.path.join(state, "claims", rec["card"] + ".json")
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(path + ".part", path)


def move_out(state, card, why):
    src = os.path.join(state, "claims", card + ".json")
    dst = os.path.join(state, "released", f"{card}-{now():%Y%m%dT%H%M%S%fZ}.json")
    os.replace(src, dst)
    return f"lanelock: released {card} ({why})"


def sweep(root, state, main, claims, out):
    for card, c in list(claims.items()):
        h = c["head"]
        if h and h != c["base"] and is_in(root, h, main):
            out.append(move_out(state, card, f"landed: {h[:12]} is in {main}"))
            del claims[card]


def stack(card):
    if card not in _stacks:
        cmd = shlex.split(os.environ.get("LANELOCK_COMMENTS") or os.path.expanduser("~/bin/linear-card") + " comments")
        try:
            r = subprocess.run(cmd + [card], capture_output=True, text=True, timeout=60)
            by = {}  # the newest comment (by its "--- <time>" header) with a stack line is the card's stack
            for t, body in [] if r.returncode else re.findall(r"(?:^--- (\S+).*\n|\A)((?:(?!--- ).*\n?)*)", r.stdout, re.M):
                by.setdefault(t, set()).update((frozenset(c.split()), n) for c, n in STACK.findall(body))
            found = by[max((t for t in by if by[t]), default="")] if any(by.values()) else set()
        except (OSError, subprocess.SubprocessError):
            found = set()
        _stacks[card] = found.pop() if len(found) == 1 else None
    return _stacks[card]


def stacked(x, y):
    s = stack(x)
    return bool(s) and {x, y} <= s[0] and all(stack(z) == s for z in s[0])


def fmt(ks):
    return ",".join(map(str, sorted(ks))) or "none"


def claim(a, root, state, main, out):
    if a.head is not None:
        if not a.head:
            raise Stop(4, "lanelock: cannot check: --head is empty")
        head = git(root, "rev-parse", "--verify", f"{a.head}^{{commit}}").strip()
        m = Map(root, git(root, "merge-base", head, main).strip())
        names, paths = diff_keys(root, m, head)
    else:
        head, m = None, Map(root, main)
        names, paths = set(x for x in a.names.split(",") if x), set()
        bad = sorted(n for n in names if n not in m.area)
        if not names or bad:
            raise Stop(3, f"lanelock: refused: not a top-level name at {m.sha[:12]}: {fmt(bad) if bad else '(none given)'}")
    mine, _ = m.areas(names)
    claims = read_claims(state)
    one_main(root, claims, main)
    sweep(root, state, main, claims, out)
    claims.pop(a.card, None)
    why = []
    for card, c in sorted(claims.items()):
        theirs, gone = m.areas(c["names"])
        if gone:
            why.append(f"{card} names {fmt(gone)}, not bound at {m.sha[:12]}")
            continue
        w = []
        if theirs & set(m.hubs):
            w.append(f"{card} holds hub area {fmt(theirs & set(m.hubs))}")
        elif mine & set(m.hubs):
            w.append(f"{a.card} reaches hub area {fmt(mine & set(m.hubs))} and {card} holds the lock")
        elif mine & theirs or paths & set(c["paths"]):
            both = [f"area {fmt(mine & theirs)}"] * bool(mine & theirs) + [f"path {fmt(paths & set(c['paths']))}"] * bool(
                paths & set(c["paths"]))
            w.append(f"{card} holds {', '.join(both)}")
        if w and stacked(a.card, card):
            out.append(f"lanelock: {a.card} stacks with {card} (EPM {stack(a.card)[1]})")
        elif w:
            why += w
    if why:
        raise Stop(1, *out, *(f"lanelock: held: {a.card} waits: {w}" for w in why))
    write_claim(state, {"card": a.card, "lane": a.lane, "base": m.sha, "head": head, "main": main, "names": sorted(names),
                        "paths": sorted(paths), "areas_at_base": sorted(mine), "time": f"{now():{TIME}}"})
    out.append(f"lanelock: claimed {a.card} at {m.sha[:12]}: areas {fmt(mine)}; hubs {fmt(mine & set(m.hubs))}; "
               f"paths {len(paths)}")


def show(root, state, main, out):
    m = Map(root, main)
    claims = read_claims(state)
    one_main(root, claims, main)
    sweep(root, state, main, claims, out)
    for card, c in sorted(claims.items()):
        theirs, gone = m.areas(c["names"])
        age = now() - datetime.datetime.strptime(c["time"], TIME).replace(tzinfo=datetime.timezone.utc)
        out.append(f"lanelock: {card} lane {c['lane'] or '-'} areas {fmt(theirs)}"
                   + (f" (unbound {fmt(gone)})" if gone else "") + (" stale" if age.days >= STALE_DAYS else ""))
    out.append(f"lanelock: hubs at {m.sha[:12]}: {fmt(m.hubs)}")


def run(argv):
    ap = Parser(prog="lanelock")
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=Parser)
    cmds = {c: sub.add_parser(c) for c in ("claim", "release", "show", "hubs")}
    for c in ("claim", "release"):
        cmds[c].add_argument("card")
    one = cmds["claim"].add_mutually_exclusive_group(required=True)
    one.add_argument("--head")
    one.add_argument("--names")
    cmds["claim"].add_argument("--lane", default="")
    cmds["hubs"].add_argument("--rev")
    for p in cmds.values():
        p.add_argument("--repo", default=".")
        p.add_argument("--main", default="refs/remotes/deploy/main")
        p.add_argument("--state", default=os.environ.get("LANELOCK_STATE", ""))
    a = ap.parse_args(argv)
    root = os.path.abspath(a.repo)
    if getattr(a, "card", None) is not None and not CARD.fullmatch(a.card):
        raise Stop(3, f"lanelock: refused: not a card id: {a.card}")
    if a.cmd == "hubs":
        m = Map(root, git(root, "rev-parse", "--verify", f"{a.rev or a.main}^{{commit}}").strip())
        return [f"lanelock: hubs at {m.sha[:12]} ({len(m.hubs)} areas, in_areas >= {HUB_MIN}): {fmt(m.hubs)}"]
    if not a.state:
        raise Stop(3, "lanelock: refused: give --state DIR or LANELOCK_STATE")
    main = git(root, "rev-parse", "--verify", f"{a.main}^{{commit}}").strip()
    try:
        for d in ("claims", "released"):
            os.makedirs(os.path.join(a.state, d), exist_ok=True)
        lock = open(os.path.join(a.state, "lock"), "a")
    except OSError as e:
        raise Stop(4, f"lanelock: cannot check: state {a.state}: {e}")
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        out = []
        if a.cmd == "claim":
            claim(a, root, a.state, main, out)
        elif a.cmd == "show":
            show(root, a.state, main, out)
        elif not os.path.exists(os.path.join(a.state, "claims", a.card + ".json")):
            raise Stop(3, f"lanelock: refused: no claim for {a.card}")
        else:
            out.append(move_out(a.state, a.card, "by hand"))
        return out


def main(argv=None):
    try:
        out, rc = run(sys.argv[1:] if argv is None else argv), 0
    except Stop as s:
        out, rc = s.lines, s.rc
    except Exception as e:  # any other error: fail closed, never rc 1 ("held")
        out, rc = [f"lanelock: cannot check: {type(e).__name__}: {e}"], 4
    for line in out:
        print(line, file=sys.stderr if rc else sys.stdout)
    return rc


if __name__ == "__main__":
    sys.exit(main())
