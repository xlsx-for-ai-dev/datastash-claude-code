#!/usr/bin/env python3
"""bindcheck.py --base MAIN_B --head MAIN_H [--names FILE] [--new N ...] [--show N ...] (XLI-750; stdlib only).

Proves a split moved code without changing what any name is bound to. Exit codes: 0 ok, 1 a check failed, 3 refused,
4 cannot check (fails closed). Order: static inventories, the two loads, the run-time cross-check, then (a)-(e).
- Inventory per side, in load order: main's top-level statements, each _part("x") line replaced by part x's; into
  top-level if/try/with/for/while bodies, never into def/class. Sites: def, class, import, assign (incl. augmented,
  annotated, unpacking), for, with, except-as, and a top-level exec(NAME) whose NAME was last bound to a str literal
  (that string's own bindings, at the exec site). Any other top-level exec/eval: rc 4 "unresolved exec at <file>:<line>".
- Each side loads in its own child (python3 -s -P -B bindcheck.py --probe MAIN; env only PATH, HOME and XDG_* in one
  shared temp folder, and PYTHONHASHSEED=0; a child whose hash seed is not fixed: rc 4 "hash seed not fixed (<side>)")
  as module "datastash_bindcheck" from abspath(MAIN). A raise: rc 4 "<side> does not load: <Type>: <msg>".
  A function or class of the module under a name not in the inventory: rc 4 "bound at run time, not in the inventory".
- Checked names: every inventory name, plus __file__, open and each --names line (these three count as present on both
  sides). (a) per name, sites as (kind, sha256 of position-free ast.dump): one side only ("new name, not in base" unless
  --new: then bound once in head's main; "gone from head"), "bound <h> times, base <b>", "binding order changed; last
  binding now <site>, was <site>", else "binding <i> of <n> changed: head <site>, base <site>". (b) every function and
  method's __globals__ is the module dict. (c) a patched module name reaches every function naming it. (d) holders of a
  name's object (defaults, kwdefaults, cells, class and module names; for scalars the AST sites where the bare name is a
  default or a whole top-level or class-level right side) are the same. (e) final values: code fingerprints
  (code_fp), or a canonical text, both path-masked (the shared HOME, then each of the first 4 folders above MAIN where
  the sides differ).
- --show N: "bindcheck: show N: <file>:<line> <kind>; ... (last)" (or one line per side when they differ).
- End: "bindcheck: ok: <names> names, <defs> defs and classes, <P> parts" rc 0, or "bindcheck: FAIL: <k> problems" rc 1."""
import ast
import builtins
import collections
import dis
import hashlib
import importlib.machinery
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reassemble as ra  # noqa: E402

MOD = "datastash_bindcheck"
ALWAYS = ("__file__", "open")
CHILD_FLAGS = ("-s", "-P", "-B")  # -I without -E: -E would drop PYTHONHASHSEED (Amendment 1)
ADDR = re.compile(r" at 0x[0-9a-fA-F]+")
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


class CannotCheck(Exception):
    pass


def stored(target):
    return [n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


def exec_calls(node):
    """exec/eval calls in statement node's own expressions (not in nested statements, defs, classes or lambdas)."""
    got, todo = [], [node]
    while todo:
        n = todo.pop()
        if isinstance(n, FUNCS) or (n is not node and isinstance(n, (ast.stmt, ast.excepthandler))):
            continue
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("exec", "eval"):
            got.append(n)
        todo.extend(ast.iter_child_nodes(n))
    return got


class Side:
    """One side's static inventory: sites[name] = [(kind, sha, file, line)] in load order, plus its parsed trees."""
    def __init__(self, main):
        self.main = os.path.abspath(main)
        data, manifest, reader, _parts = ra.on_disk(main)
        lines = ra.nl_lines(data)
        self.parts = ra.manifest_names(manifest)
        at = ra.part_lines(lines, self.parts)
        ra.program(data, manifest, reader)  # every listed part file is there
        self.reader, self.sites, self.last, self.trees = reader, collections.defaultdict(list), {}, []
        self.walk(self.parse(data, "main").body, "main", {i + 1: n for n, i in at.items()})

    def parse(self, data, file):
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError) as e:
            raise CannotCheck(f"{file} does not parse: {e}")
        self.trees.append(tree)
        return tree

    def bind(self, name, kind, node, file, line, site):
        kind, file, line = ("exec",) + site if site else (kind, file, line)
        sha = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
        self.sites[name].append((kind, sha, file, line))
        self.last[name] = node

    def walk(self, body, file, part_at=None, site=None):
        for st in body:
            if part_at and isinstance(st, ast.Expr) and st.lineno in part_at:
                name = part_at[st.lineno]
                self.walk(self.parse(self.reader(name), f"part {name}").body, f"part {name}")
                continue
            for call in exec_calls(st):
                src = self.exec_source(st, call)
                where = site or (file, call.lineno)
                if src is None:
                    raise CannotCheck(f"unresolved exec at {where[0]}:{where[1]}")
                self.walk(self.parse(src, f"exec at {where[0]}:{where[1]}").body, file, None, where)
            b = lambda n, kind, node=st: self.bind(n, kind, node, file, st.lineno, site)  # noqa: E731
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                b(st.name, "class" if isinstance(st, ast.ClassDef) else "def")
            elif isinstance(st, (ast.Import, ast.ImportFrom)):
                for a in st.names:
                    if a.name != "*":
                        b(a.asname or a.name.split(".")[0], "import")
            elif isinstance(st, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                if not isinstance(st, ast.AnnAssign) or st.value is not None:
                    for t in getattr(st, "targets", None) or [st.target]:
                        for n in stored(t):
                            b(n, "assign")
            elif isinstance(st, (ast.For, ast.AsyncFor)):
                for n in stored(st.target):
                    b(n, "for")
            elif isinstance(st, (ast.With, ast.AsyncWith)):
                for item in st.items:
                    for n in stored(item.optional_vars) if item.optional_vars else []:
                        b(n, "with")
            elif isinstance(st, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                self.walk(st.body, file, part_at, site)
                for h in st.handlers:
                    if h.name:
                        b(h.name, "except", h)
                    self.walk(h.body, file, part_at, site)
                self.walk(st.orelse + st.finalbody, file, part_at, site)
                continue
            for field in ("body", "orelse"):
                if isinstance(st, (ast.If, ast.While, ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)):
                    self.walk(getattr(st, field, []), file, part_at, site)

    def exec_source(self, st, call):
        """The str an `exec(NAME)` statement runs, or None for any other exec/eval form."""
        last = self.last.get(call.args[0].id) if call.args and isinstance(call.args[0], ast.Name) else None
        if (isinstance(st, ast.Expr) and st.value is call and call.func.id == "exec" and len(call.args) == 1
                and not call.keywords and isinstance(last, ast.Assign) and isinstance(last.value, ast.Constant)
                and isinstance(last.value.value, str)):
            return last.value.value
        return None

    def static_holders(self):
        """{name: [(kind, owner, slot)]}: where the bare name is a default or a whole module/class-level right side."""
        got = collections.defaultdict(list)

        def visit(node, owner, level):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    q = f"{owner}.{getattr(ch, 'name', '<lambda>')}".lstrip(".")
                    a = ch.args
                    pos = a.posonlyargs + a.args
                    for arg, d in list(zip(pos[len(pos) - len(a.defaults):], a.defaults)) + list(
                            zip(a.kwonlyargs, a.kw_defaults)):
                        if isinstance(d, ast.Name):
                            got[d.id].append(("default" if arg in pos else "kwdefault", q, arg.arg))
                    visit(ch, q, False)
                elif isinstance(ch, ast.ClassDef):
                    visit(ch, f"{owner}.{ch.name}".lstrip("."), True)
                else:
                    if level and isinstance(ch, (ast.Assign, ast.AnnAssign)) and isinstance(ch.value, ast.Name):
                        slot = " = ".join(ast.unparse(t) for t in getattr(ch, "targets", None) or [ch.target])
                        got[ch.value.id].append(("assign", owner or "<module>", slot))
                    visit(ch, owner, level)
        for tree in self.trees:
            visit(tree, "", True)
        return got


# ---- the child: load one side and report what (b)-(e) need

def code_fp(c):
    """Amendment 1 rule: instructions as (opname, argval) without PUSH_NULL and EXTENDED_ARG, jumps and exception ranges
    as indices into that list, so the same source compiled in main or alone in a part (NULL/method bits, PUSH_NULL,
    EXTENDED_ARG, jump deltas) gives one fingerprint; co_code, co_exceptiontable, lines, co_stacksize are not used."""
    k = [i for i in dis.get_instructions(c) if i.opname not in ("PUSH_NULL", "EXTENDED_ARG")]

    def pos(off):
        return next((n for n, i in enumerate(k) if i.offset >= off), len(k))
    ops = [(i.opname, ("jump", pos(i.argval)) if i.opcode in dis.hasjrel or i.opcode in dis.hasjabs
            else code_fp(i.argval) if inspect.iscode(i.argval) else canon(i.argval)) for i in k]
    exc = [(pos(e.start), pos(e.end), pos(e.target), e.depth, e.lasti) for e in dis.Bytecode(c).exception_entries]
    consts = [code_fp(x) if inspect.iscode(x) else canon(x) for x in c.co_consts]
    return "|".join(map(str, [ops, exc, consts, c.co_names, c.co_varnames, c.co_freevars, c.co_cellvars, c.co_flags,
                               c.co_argcount, c.co_posonlyargcount, c.co_kwonlyargcount, c.co_qualname]))


def methods(a):
    """The plain functions behind a class attribute (staticmethod, classmethod and property unwrapped)."""
    if isinstance(a, (staticmethod, classmethod)):
        a = a.__func__
    fs = (a.fget, a.fset, a.fdel) if isinstance(a, property) else (a,)
    return [f for f in fs if inspect.isfunction(f)]


def fingerprint(v):
    if inspect.isfunction(v):
        return f"def {code_fp(v.__code__)} defaults {canon(v.__defaults__)} kw {canon(v.__kwdefaults__)}"
    if inspect.isclass(v):
        attrs = [f"{k}={[fingerprint(f) for f in methods(a)] or canon(a)}" for k, a in sorted(vars(v).items())
                 if k not in ("__dict__", "__weakref__")]
        return f"class {[b.__qualname__ for b in v.__bases__]} {attrs}"
    return canon(v)


def canon(v, seen=frozenset()):
    """A canonical text of a value: sets and dicts sorted, containers recursed, " at 0x" reprs as the type name."""
    if id(v) in seen:
        return "<cycle>"
    seen = seen | {id(v)}
    if inspect.isfunction(v):
        return fingerprint(v)
    if inspect.isclass(v):
        return f"<class {v.__module__}.{v.__qualname__}>"
    if isinstance(v, dict):
        return "{" + ", ".join(sorted(f"{canon(k, seen)}: {canon(x, seen)}" for k, x in v.items())) + "}"
    if isinstance(v, (list, tuple)):
        return f"{type(v).__name__}[" + ", ".join(canon(x, seen) for x in v) + "]"
    if isinstance(v, (set, frozenset)):
        return f"{type(v).__name__}{{" + ", ".join(sorted(canon(x, seen) for x in v)) + "}"
    if callable(v) and hasattr(v, "__wrapped__"):
        return f"{type(v).__qualname__} of {canon(v.__wrapped__, seen)}"
    try:
        r = repr(v)
    except Exception:
        return type(v).__qualname__
    return type(v).__qualname__ if ADDR.search(r) else r


def scalar(v):
    return v is None or isinstance(v, (bool, int, float, str, bytes)) or (
        type(v) is tuple and all(scalar(x) for x in v))


def examine(mod, names, mask):
    d = vars(mod)
    defs = sorted(k for k, v in d.items()
                  if (inspect.isfunction(v) or inspect.isclass(v)) and getattr(v, "__module__", None) == MOD)
    funcs = {}
    for k in defs:
        for f in [d[k]] if inspect.isfunction(d[k]) else [f for a in vars(d[k]).values() for f in methods(a)]:
            funcs[id(f)] = f
    funcs = list(funcs.values())
    b = sorted(f.__qualname__ for f in funcs if f.__globals__ is not d)
    reach = collections.defaultdict(list)
    for f in funcs:
        todo, seen = [f.__code__], set()
        while todo:
            c = todo.pop()
            seen.update(c.co_names)
            todo.extend(k for k in c.co_consts if inspect.iscode(k))
        for n in seen:
            reach[n].append(f)
    c, sentinel = [], object()
    for n in names:
        had, old = n in d, d.get(n)
        d[n] = sentinel
        c += [[n, f.__qualname__] for f in reach.get(n, []) if f.__globals__.get(n) is not sentinel]
        if had:
            d[n] = old
        else:
            del d[n]
    hold = collections.defaultdict(list)
    for f in funcs:
        co, q = f.__code__, f.__qualname__
        params = co.co_varnames[:co.co_posonlyargcount + co.co_argcount]
        dflt = f.__defaults__ or ()
        for p, v in zip(params[len(params) - len(dflt):], dflt):
            hold[id(v)].append(("default", q, p))
        for p, v in (f.__kwdefaults__ or {}).items():
            hold[id(v)].append(("kwdefault", q, p))
        for p, cell in zip(co.co_freevars, f.__closure__ or ()):
            try:
                hold[id(cell.cell_contents)].append(("cell", q, p))
            except ValueError:
                pass
    for k in defs:
        if inspect.isclass(d[k]):
            for a, v in vars(d[k]).items():
                hold[id(v)].append(("attr", d[k].__qualname__, a))
    for k, v in d.items():
        hold[id(v)].append(("name", "<module>", k))
    values = {}
    for n in names:
        there = n in d or hasattr(builtins, n)
        v = d[n] if n in d else getattr(builtins, n, None)
        text = fingerprint(v) if there else "<none>"
        for s, tok in mask:
            text = text.replace(s, tok)
        values[n] = {"fp": hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest(),
                     "code": there and (inspect.isfunction(v) or inspect.isclass(v)),
                     "scalar": not there or scalar(v),
                     "holders": [] if not there or scalar(v) else
                     [h for h in hold.get(id(v), []) if h != ("name", "<module>", n)]}
    return {"defs": defs, "b": b, "c": c, "values": values, "seed": sys.flags.hash_randomization}


def child(main):
    req = json.load(sys.stdin)
    out = os.dup(1)
    os.dup2(2, 1)  # whatever the program prints on load goes to stderr
    path = os.path.abspath(main)
    try:
        loader = importlib.machinery.SourceFileLoader(MOD, path)
        mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(MOD, path, loader=loader))
        sys.modules[MOD] = mod
        loader.exec_module(mod)
    except BaseException as e:
        res = {"error": f"{type(e).__name__}: {e}"}
    else:
        res = examine(mod, req["names"], req["mask"])
    with os.fdopen(out, "wb") as f:
        f.write(json.dumps(res).encode())
    os._exit(0)


# ---- the parent

def masks(base, head, home):
    """Per side, the (path, token) replacements of (e): the shared HOME, then the levels where the sides differ."""
    up = [[os.path.dirname(m)] for m in (base, head)]
    for u in up:
        while len(u) < 4:
            u.append(os.path.dirname(u[-1]))
    got = [[], []]
    for k in range(4):
        if up[0][k] == up[1][k]:
            break
        for side in (0, 1):
            u = up[side][k]
            if u != "/":
                got[side] += [(u, f"<UP{k + 1}>"), (os.path.realpath(u), f"<UP{k + 1}>")]
    first = [(home, "<HOME>"), (os.path.realpath(home), "<HOME>")]
    return [first + sorted(set(g), key=lambda p: -len(p[0])) for g in got]


def probe(label, main, names, mask, env):
    p = subprocess.run([sys.executable, *CHILD_FLAGS, os.path.abspath(__file__), "--probe", main], env=env,
                       input=json.dumps({"names": names, "mask": mask}).encode(), capture_output=True, timeout=900)
    try:
        res = json.loads(p.stdout)
    except ValueError:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
        raise CannotCheck(f"{label} probe failed (rc {p.returncode}): {' '.join(tail)}")
    if "error" in res:
        raise CannotCheck(f"{label} does not load: {res['error']}")
    if res.get("seed") != 0:
        raise CannotCheck(f"hash seed not fixed ({label})")
    return res


def loc(site):
    return f"{site[2]}:{site[3]} {site[0]}"


def compare(sides, res, names, present, new):
    (base, head), (rb, rh) = sides, res
    out = []
    holders = [s.static_holders() for s in sides]
    for n in names:
        sb, sh = base.sites.get(n, []), head.sites.get(n, [])
        kb, kh = [s[:2] for s in sb], [s[:2] for s in sh]
        on_b, on_h = bool(sb) or n in present, bool(sh) or n in present
        if on_b != on_h:
            if on_h and n in new:
                if len(sh) != 1 or sh[0][2] != "main":
                    out.append(f"(a) {n}: --new name not bound exactly once, in head's main")
            else:
                out.append(f"(a) {n}: new name, not in base" if on_h else f"(a) {n}: gone from head")
            continue
        if len(kh) != len(kb):
            out.append(f"(a) {n}: bound {len(kh)} times, base {len(kb)}")
        elif kh != kb and collections.Counter(kh) == collections.Counter(kb):
            out.append(f"(a) {n}: binding order changed; last binding now {loc(sh[-1])}, was {loc(sb[-1])}")
        else:
            out += [f"(a) {n}: binding {i} of {len(kh)} changed: head {loc(sh[i - 1])}, base {loc(sb[i - 1])}"
                    for i in range(1, len(kh) + 1) if kh[i - 1] != kb[i - 1]]
        if n in new:
            continue
        hb, hh = (collections.Counter(map(tuple, holders[i].get(n, []) if r["values"][n]["scalar"]
                                          else r["values"][n]["holders"])) for i, r in enumerate(res))
        out += [f"(d) {n}: new holder {h[0]} {h[1]}[{h[2]}]" for h in sorted((hh - hb).elements())]
        out += [f"(d) {n}: holder gone {h[0]} {h[1]}[{h[2]}]" for h in sorted((hb - hh).elements())]
        vb, vh = rb["values"][n], rh["values"][n]
        if vb["fp"] != vh["fp"]:
            out.append(f"(e) {n}: {'code' if vb['code'] or vh['code'] else 'value'} differs")
    for label, r in (("", rh), (" (base)", rb)):
        out += [f"(b) {q}: __globals__ is not the module dict{label}" for q in r["b"]]
        out += [f"(c) {n}: {q} does not see the patch{label}" for n, q in r["c"]]
    return out


def show(sides, n):
    texts = ["; ".join(loc(s) + (" (last)" if i == len(sd.sites.get(n, [])) - 1 else "")
                       for i, s in enumerate(sd.sites.get(n, []))) or "(not bound)" for sd in sides]
    if texts[0] == texts[1]:
        return [f"bindcheck: show {n}: {texts[0]}"]
    return [f"bindcheck: show {n} (base): {texts[0]}", f"bindcheck: show {n} (head): {texts[1]}"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--probe"]:
        return child(argv[1])
    ap = ra.Parser(prog="bindcheck", description="Check that base and head bind every name the same way.")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--names")
    ap.add_argument("--new", action="append", default=[])
    ap.add_argument("--show", action="append", default=[])
    args = ap.parse_args(argv)
    try:
        extra = []
        if args.names:
            with open(args.names, encoding="utf-8") as f:
                extra = [line.strip() for line in f if line.strip()]
        sides = [Side(args.base), Side(args.head)]
    except (OSError, ra.LayoutError) as e:
        print(f"bindcheck: refused: {e}")
        return 3
    except CannotCheck as e:
        print(f"bindcheck: cannot check: {e}")
        return 4
    present = set(ALWAYS) | set(extra)
    names = sorted(set(sides[0].sites) | set(sides[1].sites) | present)
    for n in args.show:
        print("\n".join(show(sides, n)))
    home = tempfile.mkdtemp(prefix="bindcheck-")
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
           "XDG_DATA_HOME": os.path.join(home, ".local", "share"), "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
           "XDG_CACHE_HOME": os.path.join(home, ".cache"), "PYTHONHASHSEED": "0"}  # new dict: no other PYTHON*
    try:
        mask = masks(sides[0].main, sides[1].main, home)
        res = [probe(label, s.main, names, m, env) for label, s, m in zip(("base", "head"), sides, mask)]
        for s, r in zip(sides, res):
            stray = [k for k in r["defs"] if k not in s.sites]
            if stray:
                raise CannotCheck(f"bound at run time, not in the inventory: {', '.join(stray)}")
    except (CannotCheck, subprocess.TimeoutExpired) as e:
        print(f"bindcheck: cannot check: {e}")
        return 4
    finally:
        shutil.rmtree(home, True)
    problems = compare(sides, res, names, present, set(args.new))
    for p in problems:
        print(f"bindcheck: {p}")
    if problems:
        print(f"bindcheck: FAIL: {len(problems)} problems")
        return 1
    print(f"bindcheck: ok: {len(names)} names, {len(res[1]['defs'])} defs and classes, {len(sides[1].parts)} parts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
