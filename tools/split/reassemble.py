#!/usr/bin/env python3
"""reassemble.py --script MAIN [--out FILE] [--check BASE] (XLI-750, split tools; stdlib only).

Pastes the parts of a split program back, byte for byte, by test/plugin_source.py's layout rule: parts live in
dirname(MAIN)/parts, MANIFEST lists one name per non-blank, non-# line (each [A-Za-z0-9_-]+), and a main line is a part
line when its text, stripped, is exactly _part("<name>"). Each part line (its terminator included) becomes the part
file's bytes. Lines are \\n lines (a CR or U+2028 stays inside its line). No MANIFEST and no part line: MAIN's bytes.
- Without --check: the program to --out, or to stdout (messages then go to stderr). rc 0.
- --check BASE: BASE is reassembled by the same rule from its own parts folder; the two programs are compared byte for
  byte, then the st_mode & 0o777 of MAIN and BASE. "reassemble: identical (<B> bytes, <P> parts)" rc 0 (P = MAIN's
  MANIFEST count); "reassemble: differs at line <L> (byte <O>): base <60 bytes> head <60 bytes>" rc 1; "reassemble: mode
  differs: base <m> head <m>" rc 1 (m as "%o").
- A layout error: rc 3 "reassemble: layout: <reason>" ("layout: base: <reason>" for BASE); bad input rc 3; never rc 2."""
import argparse
import os
import re
import sys

NAME = r"[A-Za-z0-9_-]+"
PART_LINE = re.compile(r'_part\("(' + NAME + r')"\)')


class LayoutError(Exception):
    """MANIFEST, the _part lines and the part files do not agree."""


class Parser(argparse.ArgumentParser):
    """argparse whose usage error exits 3 (refused), never 2."""
    def error(self, message):
        print(f"{self.prog}: refused: {message}")
        sys.exit(3)


def read(path):
    """path's bytes, or None when there is no such file."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def nl_lines(data):
    """data split after each b"\\n", every terminator kept."""
    got = data.split(b"\n")
    return [x + b"\n" for x in got[:-1]] + ([got[-1]] if got[-1] else [])


def manifest_names(text):
    """The names MANIFEST text lists, in order ([] for None)."""
    names = []
    for n, line in enumerate((text or "").splitlines(), 1):
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        if not re.fullmatch(NAME, name):
            raise LayoutError(f"MANIFEST:{n}: {name!r} is not a part name")
        if name in names:
            raise LayoutError(f"MANIFEST:{n}: part {name!r} is listed twice")
        names.append(name)
    return names


def part_name(line):
    m = PART_LINE.fullmatch(line.decode("utf-8", "replace").strip())
    return m.group(1) if m else None


def part_lines(lines, names):
    """{name: 0-based line index} of the part lines, after the agreement checks."""
    at = {}
    for i, line in enumerate(lines):
        name = part_name(line)
        if name is None:
            continue
        if name in at:
            raise LayoutError(f"main:{i + 1}: _part({name!r}) appears twice (first at line {at[name] + 1})")
        if name not in names:
            raise LayoutError(f"main:{i + 1}: _part({name!r}) is not listed in MANIFEST")
        at[name] = i
    for name in names:
        if name not in at:
            raise LayoutError(f"MANIFEST lists part {name!r} but the main file has no _part({name!r}) line")
    return at


def program(main, manifest, read_part):
    """(the whole program's bytes, part names) for main bytes, MANIFEST text (or None) and a part reader."""
    lines = nl_lines(main)
    names = manifest_names(manifest)
    at = part_lines(lines, names)
    by = {}
    for name in names:
        data = read_part(name)
        if data is None:
            raise LayoutError(f"MANIFEST lists part {name!r} but parts/{name}.py is missing")
        by[at[name]] = data
    return b"".join(by.get(i, line) for i, line in enumerate(lines)), names


def line_map(main, manifest, read_part):
    """(program bytes, part names, at) by program()'s rule: at(file, n) is the program line of line n of file ("" =
    the main file, else a part name; a _part line maps to its part's first line), or None outside that file."""
    cache = {}

    def read(name):
        if name not in cache:
            cache[name] = read_part(name)
        return cache[name]
    data, names = program(main, manifest, read)
    lines = nl_lines(main)
    at_line = {i: n for n, i in part_lines(lines, names).items()}
    mains, first, size, n = [], {}, {}, 1
    for i in range(len(lines)):
        mains.append(n)
        if i in at_line:
            first[at_line[i]], size[at_line[i]] = n, len(nl_lines(cache[at_line[i]]))
            n += size[at_line[i]]
        else:
            n += 1

    def at(file, k):
        if file == "":
            return mains[k - 1] if 1 <= k <= len(mains) else None
        return first[file] + k - 1 if file in first and 1 <= k <= size[file] else None
    return data, names, at


def on_disk(main):
    """(main bytes, MANIFEST text or None, part reader, parts folder) of the main file at path main."""
    data = read(main)
    if data is None:
        raise OSError(f"cannot read {main}")
    parts = os.path.join(os.path.dirname(os.path.abspath(main)), "parts")
    raw = read(os.path.join(parts, "MANIFEST"))
    try:
        manifest = None if raw is None else raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise LayoutError(f"MANIFEST is not utf-8: {e}")
    return data, manifest, lambda name: read(os.path.join(parts, name + ".py")), parts


def whole(main):
    data, manifest, reader, _parts = on_disk(main)
    return program(data, manifest, reader)


def main(argv=None):
    ap = Parser(prog="reassemble", description="Paste a split program's parts back; --check compares with BASE.")
    ap.add_argument("--script", required=True)
    ap.add_argument("--out")
    ap.add_argument("--check")
    args = ap.parse_args(argv)
    msg = sys.stderr if args.check is None and args.out is None else sys.stdout
    try:
        data, names = whole(args.script)
    except LayoutError as e:
        print(f"reassemble: layout: {e}", file=msg)
        return 3
    except OSError as e:
        print(f"reassemble: refused: {e}", file=msg)
        return 3
    if args.check is None:
        if args.out:
            with open(args.out, "wb") as f:
                f.write(data)
        else:
            sys.stdout.flush()
            sys.stdout.buffer.write(data)
            sys.stdout.flush()
        return 0
    try:
        base, _ = whole(args.check)
    except LayoutError as e:
        print(f"reassemble: layout: base: {e}")
        return 3
    except OSError as e:
        print(f"reassemble: refused: base: {e}")
        return 3
    if base != data:
        o = len(os.path.commonprefix([base, data]))
        line = data[:o].count(b"\n") + 1
        print(f"reassemble: differs at line {line} (byte {o}): "
              f"base {base[o:o + 60]!r} head {data[o:o + 60]!r}")
        return 1
    mb, mh = (os.stat(p).st_mode & 0o777 for p in (args.check, args.script))
    if mb != mh:
        print(f"reassemble: mode differs: base {mb:o} head {mh:o}")
        return 1
    print(f"reassemble: identical ({len(data)} bytes, {len(names)} parts)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
