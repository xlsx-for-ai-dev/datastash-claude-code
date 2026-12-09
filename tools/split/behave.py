#!/usr/bin/env python3
"""behave.py BASE_MAIN HEAD_MAIN (XLI-764, split tools; stdlib only). Exit codes: 0 ok, 1 a check failed, 3 refused,
4 cannot check.

The behaviour check every move card re-runs (XLI-860 Plan v3 amendment 1; XLI-764 ruling 3): a byte-equal move into
parts exec'd by `_part` must not change what the program is once loaded. Each side loads in a fresh child (`python3 -I
-B`, HOME and TMPDIR a temp folder, cwd there) the way the tests load `ds` (SourceFileLoader), and is dumped as JSON;
the two dumps are compared (each side's plugin folder written as <ROOT>, so two checkouts compare equal).
- B1 module identity: __name__, __doc__, the recursion limit equal; __file__ printed; the global name set equal except
  `_part` new in head.
- B2 load-time stack depth: the deepest frame seen while the module body runs (sys.setprofile), printed (not judged).
- B3 every top-level function and class bound in base. Functions: kind, __module__, __qualname__, __globals__ is the
  module dict, normalised code (see norm), defaults (only when all are plain values), closure cell count, __wrapped__
  present. Classes: kind, __module__ and __qualname__ only (and whether __wrapped__ is present); a class's body,
  methods, bases and attributes are NOT compared. Prints how many differ in raw co_code and where head's code lives
  (main, part, class).
- B4 module-level state: plain globals by value (repr of str, bytes, int, float, bool, None and tuples, lists, sets,
  dicts of those), and for dict/list/tuple globals holding functions (registries) the members' __qualname__. Non-plain
  globals (compiled regexes, other objects) are NOT compared.
Not a byte check: the byte-exact move proof (proof.py, reassemble.py --check) is what catches a changed class or
non-plain global.
- B5 binding order: the order top-level names were first bound (module dict order), `_part` left out.
Prints one "behave: B<n> ..." line per item, then "behave: ok" or "behave: FAIL <n>"."""
import dis
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

PLAIN = (str, bytes, int, float, bool, type(None))
NEW = "_part"


def plain(v, depth=0):
    if isinstance(v, PLAIN):
        return True
    if depth < 4 and isinstance(v, (tuple, list, set, frozenset)):
        return all(plain(x, depth + 1) for x in v)
    if depth < 4 and isinstance(v, dict):
        return all(plain(k, depth + 1) and plain(x, depth + 1) for k, x in v.items())
    return False


def srepr(v):
    if isinstance(v, (set, frozenset)):
        return type(v).__name__ + repr(sorted(v, key=repr))
    return repr(v)


def norm(code):
    """The instruction stream as (opname, argval), nested code included, with Python 3.12's two spellings of a call
    through a module-level import folded: LOAD_GLOBAL (NULL + re) + LOAD_ATTR sub where `re` is imported in the same
    file, LOAD_GLOBAL re + LOAD_ATTR (NULL|self + sub) in a part (no import of its own). Both look re up at call time."""
    out = []
    for ins in dis.get_instructions(code):
        if ins.opname == "PUSH_NULL":
            continue
        if ins.opcode in dis.hasjrel or ins.opcode in dis.hasjabs:  # targets shift by that one instruction
            out.append((ins.opname, None))
            continue
        out.append((ins.opname, srepr(ins.argval) if not hasattr(ins.argval, "co_code") else "<code>"))
    for c in code.co_consts:
        if hasattr(c, "co_code"):
            out.append(("NESTED", norm(c)))
    return out


def dump(path):
    loader = importlib.machinery.SourceFileLoader("ds", path)
    spec = importlib.util.spec_from_file_location("ds", path, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ds"] = mod
    deepest = [0]

    def depth(frame):
        d = 0
        while frame is not None:
            d, frame = d + 1, frame.f_back
        return d

    start = depth(sys._getframe())

    def prof(frame, event, arg):
        if event == "call":
            deepest[0] = max(deepest[0], depth(frame))

    sys.setprofile(prof)
    try:
        loader.exec_module(mod)
    finally:
        sys.setprofile(None)
    g = vars(mod)
    here = os.path.realpath(path)
    out = {"name": g.get("__name__"), "doc": g.get("__doc__"), "file": g.get("__file__"), "names": list(g),
           "depth": deepest[0] - start, "limit": sys.getrecursionlimit(), "objs": {}, "plain": {}, "registries": {}}
    for k, v in g.items():
        if isinstance(v, (types.FunctionType, type)):
            code = getattr(v, "__code__", None)
            fn = os.path.realpath(code.co_filename) if code else None
            out["objs"][k] = {
                "kind": type(v).__name__, "module": getattr(v, "__module__", None), "qualname": v.__qualname__,
                "globals_is_module": (v.__globals__ is g) if code else None,
                "code": repr(norm(code)) if code else None, "code_raw": code.co_code.hex() if code else None,
                "defaults": repr(v.__defaults__) if code and plain(v.__defaults__ or ()) else None,
                "closure": len(v.__closure__ or ()) if code else None, "wrapped": hasattr(v, "__wrapped__"),
                "file": None if fn is None else ("main" if fn == here else "part" if fn.startswith(
                    os.path.join(os.path.dirname(here), "parts", "")) else "other")}
        elif plain(v) and not k.startswith("__"):
            out["plain"][k] = srepr(v)
        elif isinstance(v, (dict, list, tuple)):
            fns = [x.__qualname__ for x in (v.values() if isinstance(v, dict) else v) if isinstance(x, types.FunctionType)]
            if fns:
                out["registries"][k] = fns
    return out


def child(path, home):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8"}
    p = subprocess.run([sys.executable, "-I", "-B", os.path.abspath(__file__), "--dump", path], capture_output=True,
                       text=True, env=env, cwd=home)
    if p.returncode:
        print(f"behave: cannot load {path}: {p.stderr[-2000:]}")
        sys.exit(4)
    root = os.path.dirname(os.path.dirname(os.path.realpath(path)))
    return json.loads(p.stdout.replace(json.dumps(root)[1:-1], "<ROOT>"))


def compare(b, h):
    bad = []
    for k in ("name", "doc", "limit"):
        print(f"behave: B1 {k}: {'same' if b[k] == h[k] else 'DIFFERS'}")
        bad += [k] if b[k] != h[k] else []
    print(f"behave: B1 __file__ base {os.path.basename(b['file'] or '')} head {os.path.basename(h['file'] or '')}")
    extra = sorted(set(h["names"]) - set(b["names"]))
    lost = sorted(set(b["names"]) - set(h["names"]))
    print(f"behave: B1 globals: base {len(b['names'])} head {len(h['names'])}; only in head {extra}; only in base {lost}")
    bad += lost + [x for x in extra if x != NEW]
    print(f"behave: B2 load-time max stack depth: base {b['depth']} head {h['depth']} (limit {h['limit']})")
    diffs, files, raw = [], {}, 0
    for k, o in b["objs"].items():
        p = h["objs"].get(k)
        if p is None:
            diffs.append(f"{k}: missing")
            continue
        diffs += [f"{k}: {f}" for f in ("kind", "module", "qualname", "globals_is_module", "code", "defaults",
                                        "closure", "wrapped") if o[f] != p[f]]
        raw += o["code_raw"] != p["code_raw"]
        where = "class" if p["file"] is None else p["file"]
        files[where] = files.get(where, 0) + 1
    print(f"behave: B3 {len(b['objs'])} functions/classes compared: {len(diffs)} differ {diffs[:10]}; raw co_code "
          f"differs in {raw} (import-call spelling only, see norm); head co_filename {files}; all globals_is_module "
          f"{all(o['globals_is_module'] in (True, None) for o in h['objs'].values())}")
    bad += diffs
    pd = [k for k in b["plain"] if b["plain"][k] != h["plain"].get(k)]
    pd += [k for k in h["plain"] if k not in b["plain"] and k != NEW]
    rd = [k for k in b["registries"] if b["registries"][k] != h["registries"].get(k)]
    print(f"behave: B4 plain globals {len(b['plain'])}: {len(pd)} differ {pd[:10]}; registries {len(b['registries'])}: "
          f"{len(rd)} differ {rd[:10]}")
    bad += pd + rd
    order_b = [n for n in b["names"] if n != NEW]
    order_h = [n for n in h["names"] if n != NEW]
    print(f"behave: B5 first-binding order of {len(order_b)} names: {'same' if order_b == order_h else 'DIFFERS'}")
    bad += [] if order_b == order_h else ["order"]
    print("behave: ok" if not bad else f"behave: FAIL {len(bad)}")
    return 1 if bad else 0


def main(argv):
    if len(argv) == 2 and argv[0] == "--dump":
        print(json.dumps(dump(argv[1])))
        return 0
    if len(argv) != 2 or not all(os.path.isfile(p) for p in argv):
        print("behave: refused: usage: behave.py BASE_MAIN HEAD_MAIN (two existing files)")
        return 3
    home = tempfile.mkdtemp(prefix="behave-")
    try:
        return compare(child(os.path.abspath(argv[0]), home), child(os.path.abspath(argv[1]), home))
    finally:
        shutil.rmtree(home, True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
