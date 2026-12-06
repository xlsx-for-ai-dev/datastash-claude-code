#!/usr/bin/env python3
"""move.py area|copy (XLI-750, split tools; stdlib only). Exit codes: 0 ok, 1 a check failed, 3 refused, 4 cannot check.

move.py area --script MAIN --start S --end E --name NAME --log LOG
- Cuts \\n lines S..E (exact bytes) into dirname(MAIN)/parts/NAME.py (mode 0644, folder 0755 if made) and leaves one line
  _part("NAME") at S (MAIN's mode kept); MANIFEST gets NAME at its _part line's place among the others (main-file
  order, other lines kept), or is made as "NAME\\n".
- Refused, rc 3 "move: refused: <reason>", nothing written: NAME not [a-z][a-z0-9_]*; S < 2, E past the last line or
  S > E; MAIN does not parse; a top-level statement (first decorator line to end) straddles S or E; the cut does not
  parse alone or holds a _part line; parts/NAME.py, NAME in MANIFEST or a _part("NAME") line exists; the layout fails
  reassemble's rule; LOG inside dirname(MAIN).
- All is computed in memory and the new layout must reassemble to the old program, else rc 4 "move: internal: result
  does not reassemble", nothing written. LOG (JSON): name, start, end, cut_lines, cut_bytes, cut_sha256,
  main_before_sha256, main_after_sha256, part {path, sha256}, manifest_before, manifest_after, changes (every file
  under dirname(MAIN) whose bytes or mode changed: [{path, sha256_before, sha256_after}], paths relative, "/", sorted)
  and outside (main lines changed other than the cut and the _part line: [] for a clean move).
- stdout "move: NAME: lines S-E (<n> lines, <b> bytes) -> <abspath folder>/parts/NAME.py; _part line at S; MANIFEST +1".

move.py copy --repo R --start S --end E --name NAME [--script REL] [--into D] [--new N ...]
- `git archive HEAD` of R extracted into D/base and D/head (D new or empty; default a fresh temp "split-copy-*"); R and
  its git folder are never written; uncommitted changes are noted, not copied. Then area on D/head/REL (log
  D/rewrite-log.json), reassemble --check D/base/REL, bindcheck --base D/base/REL --head D/head/REL (--new passed).
  Prints "move: copy at D (HEAD <sha>)" and each tool's lines; rc 0 if all pass, else the first failing tool's rc.
  D is left for reading."""
import ast
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

SCRIPT = "plugins/datastash/scripts/datastash"


class Refused(Exception):
    pass


class Internal(Exception):
    pass


def sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def snapshot(folder):
    """{relative "/" path: (sha256, mode)} of every file under folder."""
    got = {}
    for d, _dirs, files in os.walk(folder):
        for n in files:
            p = os.path.join(d, n)
            got[os.path.relpath(p, folder).replace(os.sep, "/")] = (sha(ra.read(p)), os.lstat(p).st_mode & 0o7777)
    return got


def span(node):
    """(first line, last line) of a statement, decorators included."""
    return min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]), node.end_lineno


def manifest_with(manifest, names, at, name, s, e):
    """MANIFEST text with name added at the place its _part line at s takes among the others (main-file order)."""
    ml = (manifest or "").splitlines(keepends=True)
    if ml and not ml[-1].endswith("\n"):
        ml[-1] += "\n"
    row = {n: i for i, line in enumerate(ml) for n in [line.strip()] if n in names}
    before = [n for n in names if at[n] < s - 1]
    after = [n for n in names if at[n] > e - 1]
    pos = (row[max(before, key=at.get)] + 1 if before else row[min(after, key=at.get)] if after else len(ml))
    ml.insert(pos, name + "\n")
    return "".join(ml)


def plan(main, s, e, name, log):
    """Everything a move writes, computed and checked in memory; raises Refused or Internal."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise Refused(f"name {name!r} is not [a-z][a-z0-9_]*")
    try:
        old, manifest, reader, parts = ra.on_disk(main)
        before_prog, names = ra.program(old, manifest, reader)
    except (OSError, ra.LayoutError) as x:
        raise Refused(f"layout: {x}")
    lines = ra.nl_lines(old)
    if s < 2 or e > len(lines) or s > e:
        raise Refused(f"lines {s}-{e}: need 2 <= start <= end <= {len(lines)}")
    try:
        tree = ast.parse(old)
    except (SyntaxError, ValueError) as x:
        raise Refused(f"main does not parse: {x}")
    for node in tree.body:
        a, b = span(node)
        if a < s <= b or a <= e < b:
            raise Refused(f"the statement at lines {a}-{b} straddles the cut {s}-{e}")
    cut = b"".join(lines[s - 1:e])
    try:
        ast.parse(cut)
    except (SyntaxError, ValueError) as x:
        raise Refused(f"the cut does not parse alone: {x}")
    at = ra.part_lines(lines, names)
    if any(s - 1 <= i <= e - 1 for i in at.values()):
        raise Refused("the cut holds a _part line")
    part = os.path.join(parts, name + ".py")
    if os.path.lexists(part) or name in names or any(ra.part_name(line) == name for line in lines):
        raise Refused(f"part {name!r} exists already (part file, MANIFEST or _part line)")
    folder = os.path.realpath(os.path.dirname(os.path.abspath(main)))
    if os.path.realpath(log).startswith(folder + os.sep):
        raise Refused(f"the log {log} is inside {folder}")
    new_lines = lines[:s - 1] + [f'_part("{name}")\n'.encode()] + lines[e:]
    new = b"".join(new_lines)
    new_manifest = manifest_with(manifest, names, at, name, s, e)
    got, _ = ra.program(new, new_manifest, lambda n: cut if n == name else reader(n))
    if got != before_prog:
        raise Internal("result does not reassemble")
    p = 0
    while p < min(len(lines), len(new_lines)) and lines[p] == new_lines[p]:
        p += 1
    q = 0
    while q < min(len(lines), len(new_lines)) - p and lines[-1 - q] == new_lines[-1 - q]:
        q += 1
    outside = [n for n in range(p + 1, len(lines) - q + 1) if not s <= n <= e]
    return dict(old=old, new=new, cut=cut, part=part, parts=parts, manifest=manifest, new_manifest=new_manifest,
                outside=outside)


def area(main, s, e, name, log):
    try:
        m = plan(main, s, e, name, log)
    except Refused as x:
        print(f"move: refused: {x}")
        return 3
    except Internal as x:
        print(f"move: internal: {x}")
        return 4
    folder = os.path.dirname(os.path.abspath(main))
    before = snapshot(folder)
    if not os.path.isdir(m["parts"]):
        os.makedirs(m["parts"])
        os.chmod(m["parts"], 0o755)
    with open(m["part"], "xb") as f:
        f.write(m["cut"])
    os.chmod(m["part"], 0o644)
    with open(os.path.join(m["parts"], "MANIFEST"), "w", encoding="utf-8", newline="") as f:
        f.write(m["new_manifest"])
    with open(main, "r+b") as f:  # in place: the main file keeps its mode
        f.write(m["new"])
        f.truncate()
    after = snapshot(folder)
    changes = [{"path": p, "sha256_before": (before.get(p) or (None,))[0], "sha256_after": (after.get(p) or (None,))[0]}
               for p in sorted(set(before) | set(after)) if before.get(p) != after.get(p)]
    cut = m["cut"]
    record = dict(name=name, start=s, end=e, cut_lines=e - s + 1, cut_bytes=len(cut), cut_sha256=sha(cut),
                  main_before_sha256=sha(m["old"]), main_after_sha256=sha(m["new"]),
                  part={"path": m["part"], "sha256": sha(cut)}, manifest_before=m["manifest"],
                  manifest_after=m["new_manifest"], changes=changes, outside=m["outside"])
    with open(log, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=1)
        f.write("\n")
    print(f"move: {name}: lines {s}-{e} ({e - s + 1} lines, {len(cut)} bytes) -> {folder}/parts/{name}.py; "
          f"_part line at {s}; MANIFEST +1")
    return 0


def copy(repo, s, e, name, rel, into, new):
    import bindcheck
    repo = os.path.abspath(repo)

    def git(*argv):
        return subprocess.run(["git", "--no-optional-locks", "-C", repo] + list(argv), capture_output=True)
    head = git("rev-parse", "HEAD")
    tar = git("archive", "--format=tar", "HEAD")
    if head.returncode or tar.returncode:
        print(f"move: refused: {repo} is not a git repo with a HEAD commit")
        return 3
    sha1 = head.stdout.decode().strip()
    d = os.path.abspath(into) if into else tempfile.mkdtemp(prefix="split-copy-")
    if os.path.exists(d) and (not os.path.isdir(d) or os.listdir(d)):
        print(f"move: refused: {d} is not a new or empty folder")
        return 3
    for side in ("base", "head"):
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
            t.extractall(os.path.join(d, side), filter="tar")
    print(f"move: copy at {d} (HEAD {sha1})")
    if git("status", "--porcelain").stdout.strip():
        print(f"move: note: the copy is HEAD {sha1}; uncommitted changes are not in it")
    base_main, head_main = (os.path.join(d, side, rel) for side in ("base", "head"))
    rc = area(head_main, s, e, name, os.path.join(d, "rewrite-log.json"))
    if rc:
        return rc
    sys.stdout.flush()
    rcs = [ra.main(["--script", head_main, "--check", base_main])]
    sys.stdout.flush()
    rcs.append(bindcheck.main(["--base", base_main, "--head", head_main] + [x for n in new for x in ("--new", n)]))
    return next((r for r in rcs if r), 0)


def main(argv=None):
    ap = ra.Parser(prog="move", description="Move an exact run of lines into a part file (area), or do it on a copy.")
    sub = ap.add_subparsers(dest="mode", required=True, parser_class=ra.Parser)
    a = sub.add_parser("area")
    a.add_argument("--script", required=True)
    a.add_argument("--log", required=True)
    c = sub.add_parser("copy")
    c.add_argument("--repo", required=True)
    c.add_argument("--script", default=SCRIPT)
    c.add_argument("--into")
    c.add_argument("--new", action="append", default=[])
    for p in (a, c):
        p.add_argument("--start", type=int, required=True)
        p.add_argument("--end", type=int, required=True)
        p.add_argument("--name", required=True)
    args = ap.parse_args(argv)
    if args.mode == "area":
        return area(args.script, args.start, args.end, args.name, args.log)
    return copy(args.repo, args.start, args.end, args.name, args.script, args.into, args.new)


if __name__ == "__main__":
    sys.exit(main())
