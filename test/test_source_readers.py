#!/usr/bin/env python3
"""XLI-749 (SPLIT-P1): every test that reads the plugin script's text reads it through test/plugin_source.py, so a
test still sees the whole program once some of its code lives in part files (scripts/parts/<name>.py).
- scan(test_dir): every by-path read of the plugin script in test_dir/*.py (plugin_source.py itself skipped), by AST,
  and in test_dir's shell files (*.sh, e2e/*.sh), as (file name, line, stripped line text). A read is:
  - open / io.open / codecs.open / tokenize.open (the file given by position or as file=) whose mode has no w, a or x;
    X.open() with such a mode; X.read_text(); X.read_bytes(); runpy.run_path(X); linecache.getline(s)/updatecache(X);
    os.open(X) with no write flag; inspect.getsource/getsourcelines of the script module ds itself;
    a call of a same-file function that reads its own first parameter (like test_nothing_calls_d1's _read);
  - a subprocess call (run, call, check_call, check_output, Popen, os.system, os.popen, getoutput) whose argv list
    starts with a text reader (cat, grep, sed, awk, head, tail, wc, diff, cmp, sha256sum and the like) or whose command
    text starts with one, with the script path among its words;
  - in a shell file: a text reader run on the script path (or on a variable the file binds to one), or `< script`;
  when the path X is a script path: a text ending "scripts/datastash"; os.path.join / os.sep.join ending "scripts",
  "datastash" or with a last part ending "scripts/datastash"; ds.__file__, inspect.getfile(ds); realpath, abspath,
  normpath, str, Path of a script path; Path / a script path; either branch of an if-expression; a name the file
  binds to one, or imports (from M import NAME) from a test module that binds it; a for or comprehension variable
  over a literal tuple or list holding a "...scripts/datastash" text; and (XLI-752):
  (a) a module attribute M.NAME or A.NAME after `import M` or `import M as A`, where test module M binds NAME to one;
  (b) a + chain whose trailing text pieces, joined, end "scripts/datastash", or whose last piece is a script path;
  (c) an f-string by the same rule over its pieces (a formatted value counts as its expression);
  (d) os.path.join / os.sep.join with a starred literal (*[...] or *(...)) among its parts, spread in place first.
  Not seen (stated limit): a python heredoc inside a shell file, eval'd or built-up command texts, a path passed
  through another module's function.
- ALLOW: the 5 kept by-path reads in this repo (not the plugin script, or the helper's own byte-for-byte test, or XLI-842's fixture copy). The
  ops probe ~/x/ops/proofs/xli-645-review-2-guardprobe.py:8 is outside the repo and outside the scan.
- FixturePart: each converted reader's own test, run in this process against a fixture repo whose script loads one
  part (`_part("p1proof")` before the first top-level def), with plugin_source._REPO pointed at the fixture: a clean
  part passes, the case's part fails it exactly once (an AssertionError, no error), and nothing opens the real
  script by path meanwhile. Two readers (T10, T22) only assert that a text is present: their text moves from the
  main file into the part (passes), and with a neutral part they fail once.
No network; temp folders only; made-up texts.
Run: python3 -m pytest -q -p no:cacheprovider test/test_source_readers.py"""
import ast
import builtins
import glob
import importlib
import io
import os
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source as ps  # noqa: E402

SCRIPT_TAIL = "scripts/datastash"
OPENERS = {"open", "io.open", "codecs.open", "tokenize.open"}
LINECACHE = {"linecache.getline", "linecache.getlines", "linecache.updatecache", "getline", "getlines"}
SUBPROCESS = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "getoutput", "getstatusoutput"}
TEXT_READERS = {"cat", "tac", "nl", "grep", "egrep", "fgrep", "rg", "sed", "awk", "gawk", "head", "tail", "wc", "diff",
                "cmp", "sha256sum", "sha1sum", "md5sum", "shasum", "less", "more", "strings", "od", "xxd", "hexdump",
                "cut", "sort", "uniq"}
PART = "p1proof"
FIX = "read it through test/plugin_source.py"

# (file, exact stripped line text): the kept by-path reads (not the plugin script, or the helper's own test, or XLI-842 M2's fixture copy).
FX_COPY_READ = 'with open(os.path.join(self.FX, "plugins", "datastash", "scripts", "datastash"), "rb") as f:'
ALLOW = (
    ("test_fingerprint.py",
     'with open(os.path.join(HERE, "..", "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")) as f:'),
    ("test_xli489.py", 'with open(os.path.join(HERE, "fixtures", "desktop-process-chain-2026-11-30.json")) as _f:'),
    ("test_xli435.py", 'with open(os.path.join(ds.VERSIONS_TRASH, t, "scripts", "datastash")) as f:'),
    ("test_plugin_source.py", 'with open(SCRIPT, encoding="utf-8") as f:'),
    # XLI-842 M2: hashes the fixture repo's own made-up script (self.FX = a temp git repo), never the real plugins/ one.
    ("test_split_mutate.py", FX_COPY_READ),
)


# ---------------------------------------------------------------- the scan
def _dotted(f):
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        d = _dotted(f.value)
        return d + "." + f.attr if d else None
    return None


def _script_text(s):
    return isinstance(s, str) and s.rstrip("/").endswith(SCRIPT_TAIL)


def _const(e):
    return e.value if isinstance(e, ast.Constant) else None


def _is_ds(e):
    return isinstance(e, ast.Name) and e.id == "ds"


def _is_path(e, names, loopvars):
    """e evaluates to the plugin script's path."""
    if isinstance(e, ast.Constant):
        return _script_text(e.value)
    if isinstance(e, ast.Name):
        return e.id in names or e.id in loopvars
    if isinstance(e, ast.Attribute):
        return (e.attr == "__file__" and _is_ds(e.value)) or _dotted(e) in names
    if isinstance(e, ast.IfExp):
        return _is_path(e.body, names, loopvars) or _is_path(e.orelse, names, loopvars)
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Div):
        return _is_path(e.right, names, loopvars)
    if (isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add)) or isinstance(e, ast.JoinedStr):
        return _ends_path(_add_pieces(e), names, loopvars)
    if isinstance(e, ast.Call):
        fn = _dotted(e.func) or ""
        if fn in ("inspect.getfile", "inspect.getsourcefile") and e.args and _is_ds(e.args[0]):
            return True
        if fn in ("os.path.realpath", "os.path.abspath", "os.path.normpath", "os.fspath", "str", "Path",
                  "pathlib.Path", "PurePath", "pathlib.PurePath") and e.args:
            return _is_path(e.args[0], names, loopvars)
        if fn in ("os.path.join", "os.sep.join"):
            a = _spread(e.args)
            if fn == "os.sep.join" and len(a) == 1 and isinstance(a[0], (ast.List, ast.Tuple)):
                a = _spread(a[0].elts)
            lits = [_const(x) for x in a]
            if len(a) >= 2 and lits[-2:] == ["scripts", "datastash"]:
                return True
            if a and _script_text(lits[-1]):
                return True
            return any(isinstance(x, ast.Name) and x.id in loopvars for x in a)
    return False


def _add_pieces(e):
    """The pieces of a + chain or an f-string, in order (a formatted value counts as its expression)."""
    if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
        return _add_pieces(e.left) + _add_pieces(e.right)
    if isinstance(e, ast.JoinedStr):
        out = []
        for v in e.values:
            out += [v.value] if isinstance(v, ast.FormattedValue) else _add_pieces(v)
        return out
    return [e]


def _ends_path(pieces, names, loopvars):
    """Joined pieces give a script path: the trailing text pieces end "scripts/datastash", or the last piece is one."""
    tail = []
    for x in reversed(pieces):
        if not (isinstance(x, ast.Constant) and isinstance(x.value, str)):
            break
        tail.insert(0, x.value)
    if tail:
        return _script_text("".join(tail))
    return bool(pieces) and _is_path(pieces[-1], names, loopvars)


def _spread(args):
    """Join arguments with each starred literal list or tuple spread in place."""
    out = []
    for x in args:
        out += x.value.elts if isinstance(x, ast.Starred) and isinstance(x.value, (ast.List, ast.Tuple)) else [x]
    return out


def _arg(call, pos, name):
    if len(call.args) > pos:
        return call.args[pos]
    return next((k.value for k in call.keywords if k.arg == name), None)


def _reads_mode(mode):
    """A mode argument that only reads (no mode at all reads)."""
    if mode is None:
        return True
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return not any(c in mode.value for c in "wax")
    return False  # a mode worked out at run time: not counted


def _os_open_reads(flags):
    if flags is None:
        return True
    words = {n.attr for n in ast.walk(flags) if isinstance(n, ast.Attribute)}
    return not (words & {"O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"})


def _bound_names(tree, names=()):
    """Names the file binds (at any level) to a script path, given names already known to be one."""
    own = set(names)
    for _ in range(3):
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                targets, value = n.targets, n.value
            elif isinstance(n, ast.AnnAssign) and n.value is not None:
                targets, value = [n.target], n.value
            else:
                continue
            if _is_path(value, own, set()):
                own |= {t.id for t in targets if isinstance(t, ast.Name)}
    return own


def _loop_vars(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name) \
                and isinstance(n.iter, (ast.Tuple, ast.List)) and any(_script_text(_const(x)) for x in n.iter.elts):
            out.add(n.target.id)
    return out


def _read_of(call, names, loopvars, wrappers):
    """call reads the path names/loopvars mark, by any of the read forms."""
    fn = _dotted(call.func) or ""
    attr = call.func.attr if isinstance(call.func, ast.Attribute) else None
    p = lambda e: e is not None and _is_path(e, names, loopvars)  # noqa: E731
    if fn in OPENERS:
        return p(_arg(call, 0, "file")) and _reads_mode(_arg(call, 1, "mode"))
    if fn == "os.open":
        return p(_arg(call, 0, "path")) and _os_open_reads(_arg(call, 1, "flags"))
    if fn in ("runpy.run_path", "run_path"):
        return p(_arg(call, 0, "path_name"))
    if fn in LINECACHE:
        return p(_arg(call, 0, "filename"))
    if fn in ("inspect.getsource", "inspect.getsourcelines"):
        return bool(call.args) and _is_ds(call.args[0])
    if attr in ("read_text", "read_bytes"):
        return p(call.func.value)
    if attr == "open" and fn not in OPENERS:
        return p(call.func.value) and _reads_mode(_arg(call, 0, "mode"))
    if isinstance(call.func, ast.Name) and call.func.id in wrappers:
        return bool(call.args) and p(call.args[0])
    if (attr or fn) in SUBPROCESS:
        return _subprocess_reads(_arg(call, 0, "args"), names, loopvars)
    return False


def _subprocess_reads(cmd, names, loopvars):
    """A subprocess command that runs a text reader on the script."""
    if isinstance(cmd, (ast.List, ast.Tuple)) and cmd.elts:
        prog = _const(cmd.elts[0])
        return isinstance(prog, str) and os.path.basename(prog) in TEXT_READERS \
            and any(_is_path(x, names, loopvars) for x in cmd.elts[1:])
    pieces = []

    def flat(e):
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            flat(e.left)
            flat(e.right)
        elif isinstance(e, ast.JoinedStr):
            for v in e.values:
                flat(v.value if isinstance(v, ast.FormattedValue) else v)
        elif isinstance(e, ast.Constant) and isinstance(e.value, str):
            pieces.append(e.value)
        else:
            pieces.append(" " + SCRIPT_TAIL + " " if _is_path(e, names, loopvars) else " X ")
    if cmd is None or not isinstance(cmd, (ast.BinOp, ast.JoinedStr, ast.Constant)):
        return False
    flat(cmd)
    return bool(_sh_line_reads("".join(pieces), set()))


def _wrappers(tree):
    """Same-file functions that read their own first parameter."""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.args.args:
            first = n.args.args[0].arg
            if any(isinstance(c, ast.Call) and _read_of(c, {first}, set(), set()) for c in ast.walk(n)):
                out.add(n.name)
    return out


_SH_SPLIT = re.compile(r"\|\|?|&&|;|\$\(|`|[(){}]")
_SH_ASSIGN = re.compile(r"(?:^|[\s;(])(?:export\s+|local\s+|readonly\s+)?([A-Za-z_]\w*)=(.*)")


def _sh_ref(word, shvars):
    w = word.strip("\"'")
    return w.rstrip("/").endswith(SCRIPT_TAIL) or any(w in ("$" + v, "${" + v + "}") for v in shvars)


def _sh_line_reads(line, shvars):
    """A shell command line that runs a text reader on the script (or reads it with <)."""
    if line.lstrip().startswith("#"):
        return False
    for seg in _SH_SPLIT.split(line):
        words = seg.split()
        for i, w in enumerate(words):
            if w == "<" and i + 1 < len(words) and _sh_ref(words[i + 1], shvars):
                return True
            if w.startswith("<") and not w.startswith("<<") and len(w) > 1 and _sh_ref(w[1:], shvars):
                return True
        while words and (re.match(r"[A-Za-z_]\w*=", words[0]) or words[0] in ("sudo", "env", "command", "exec")):
            words = words[1:]
        if words and os.path.basename(words[0].strip("\"'")) in TEXT_READERS \
                and any(_sh_ref(w, shvars) for w in words[1:]):
            return True
    return False


def _scan_sh(path, label):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    shvars = set()
    for line in lines:
        for m in _SH_ASSIGN.finditer(line):
            if re.search(r"scripts/datastash(?![\w.-])", m.group(2)):
                shvars.add(m.group(1))
    return [(label, i, line.strip()) for i, line in enumerate(lines, 1) if _sh_line_reads(line, shvars)]


def scan(test_dir):
    """[(file name, line, stripped line text)] for every by-path read of the plugin script in test_dir."""
    files = sorted(f for f in os.listdir(test_dir) if f.endswith(".py") and f != "plugin_source.py")
    texts, trees = {}, {}
    for f in files:
        with open(os.path.join(test_dir, f), encoding="utf-8") as fh:
            texts[f] = fh.read()
        trees[f] = ast.parse(texts[f], filename=f)
    own = {f: _bound_names(t) for f, t in trees.items()}
    hits = set()
    for f, tree in trees.items():
        names = set(own[f])
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module and n.module + ".py" in own:
                names |= {a.asname or a.name for a in n.names if a.name in own[n.module + ".py"]}
            if isinstance(n, ast.Import):
                for a in n.names:
                    if a.name + ".py" in own:
                        names |= {(a.asname or a.name) + "." + b for b in own[a.name + ".py"]}
        names = _bound_names(tree, names)
        loopvars, wrappers = _loop_vars(tree), _wrappers(tree)
        lines = texts[f].split("\n")
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and _read_of(n, names, loopvars, wrappers):
                hits.add((f, n.lineno, lines[n.lineno - 1].strip()))
    shells = sorted(glob.glob(os.path.join(test_dir, "*.sh")) + glob.glob(os.path.join(test_dir, "e2e", "*.sh")))
    for path in shells:
        for hit in _scan_sh(path, os.path.relpath(path, test_dir)):
            hits.add(hit)
    return sorted(hits)


class NoByPathRead(unittest.TestCase):
    def test_no_by_path_read_of_the_script(self):
        left = [h for h in scan(HERE) if (h[0], h[2]) not in ALLOW]
        if left:
            self.fail("%d by-path reads of the plugin script; %s:\n%s"
                      % (len(left), FIX, "\n".join("  %s:%d  %s" % h for h in left)))

    def test_allow_list_is_exact(self):
        for name, text in ALLOW:
            with self.subTest(file=name):
                with open(os.path.join(HERE, name), encoding="utf-8") as f:
                    found = [line.strip() for line in f.read().split("\n")].count(text)
                self.assertEqual(found, 1, "ALLOW entry %s: %r is stale or moved" % (name, text))

    def test_fx_copy_allow_does_not_cover_the_real_script(self):
        # XLI-842: the ALLOW entry names only M2's fixture copy; the same read of the real script from that file is refused.
        real = 'with open(os.path.join(ROOT, "plugins", "datastash", "scripts", "datastash"), "rb") as f:'
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        _write(d, "test_split_mutate.py",
               "import os\nROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n\n\nclass M:\n"
               "    def a(self):\n        " + FX_COPY_READ + "\n            return f.read()\n\n"
               "    def b(self):\n        " + real + "\n            return f.read()\n")
        hits = scan(d)
        self.assertEqual([h[1] for h in hits], [7, 11])
        self.assertEqual([h[2] for h in hits if (h[0], h[2]) not in ALLOW], [real])


def _write(folder, name, text):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(text))
    return path


# Each planted form: {file name: text}; each gives exactly 1 hit.
PLANTED = {
    "literal": {"test_a.py": 'x = open("plugins/datastash/scripts/datastash").read()\n'},
    "join": {"test_a.py": 'import os\nwith open(os.path.join(R, "plugins", "datastash", "scripts", "datastash")) as f:'
                          '\n    f.read()\n'},
    "join_last_part": {"test_a.py": 'import os\nx = open(os.path.join(R, "plugins/datastash/scripts/datastash")).read()\n'},
    "ds_file": {"test_a.py": "x = open(ds.__file__, encoding='utf-8').read()\n"},
    "realpath": {"test_a.py": "import os\nx = open(os.path.realpath(ds.__file__)).read()\n"},
    "path_read_text": {"test_a.py": "from pathlib import Path\nx = Path(ds.__file__).read_text()\n"},
    "path_div_read_bytes": {"test_a.py": 'from pathlib import Path\nx = (Path(R) / "plugins/datastash/scripts/datastash")'
                                         '.read_bytes()\n'},
    "if_expression": {"test_a.py": 'import os\nx = open(ds.__file__ if ok else os.path.join(R, "scripts", "datastash"))'
                                   '.read()\n'},
    "bound_name": {"test_a.py": 'import os\nBIN = os.path.join(R, "scripts", "datastash")\nSCRIPT = BIN\n'
                                'with open(SCRIPT) as f:\n    f.read()\n'},
    "imported_name": {"test_a.py": 'import os\nBIN = os.path.join(R, "scripts", "datastash")\n',
                      "test_b.py": "from test_a import BIN\nwith open(BIN, 'r') as f:\n    f.read()\n"},
    "loop_variable": {"test_a.py": 'import os\nfor rel in ("x/SKILL.md", "plugins/datastash/scripts/datastash"):\n'
                                   '    with open(os.path.join(R, rel)) as f:\n        f.read()\n'},
    "same_file_reader": {"test_a.py": "def _read(path):\n    with open(path, encoding='utf-8') as f:\n"
                                      "        return f.read()\n\n\nx = _read(ds.__file__)\n"},
    "io_open_keywords": {"test_a.py": "import io\nx = io.open(file=ds.__file__, mode='rb').read()\n"},
    "codecs_open": {"test_a.py": "import codecs\nx = codecs.open(ds.__file__).read()\n"},
    "tokenize_open": {"test_a.py": "import tokenize\nx = tokenize.open(ds.__file__).read()\n"},
    "path_open": {"test_a.py": "import pathlib\nwith pathlib.Path(ds.__file__).open() as f:\n    f.read()\n"},
    "runpy": {"test_a.py": "import runpy\nx = runpy.run_path(ds.__file__)\n"},
    "linecache": {"test_a.py": "import linecache\nx = linecache.getlines(ds.__file__)\n"},
    "getsource_of_module": {"test_a.py": "import inspect\nx = inspect.getsource(ds)\n"},
    "os_open": {"test_a.py": "import os\nfd = os.open(ds.__file__, os.O_RDONLY)\n"},
    "subprocess_cat": {"test_a.py": 'import subprocess\nBIN = ds.__file__\nx = subprocess.run(["cat", BIN], '
                                    'capture_output=True)\n'},
    "subprocess_grep": {"test_a.py": 'import subprocess\nx = subprocess.check_output(["/bin/grep", "-c", "def ", '
                                     '"plugins/datastash/scripts/datastash"])\n'},
    "subprocess_shell_text": {"test_a.py": 'import subprocess\nBIN = ds.__file__\n'
                                           'x = subprocess.run(f"grep -n cmd_ {BIN}", shell=True)\n'},
    "shell_cat": {"run-x.sh": 'n=$(cat "$REPO/plugins/datastash/scripts/datastash" | wc -l)\n'},
    "shell_grep_variable": {"run-x.sh": 'BIN="$REPO/plugins/datastash/scripts/datastash"\n'
                                        'grep -q "def main" "$BIN" || exit 1\n'},
    "shell_redirect": {"e2e/run-y.sh": 'BIN="$REPO/plugins/datastash/scripts/datastash"\n'
                                       'while read -r l; do :; done < "$BIN"\n'},
}

# Forms that are not a read of the script's text: 0 hits.
CLEAN = {
    "test_a.py": """\
        import os, shutil, subprocess, sys
        from pathlib import Path
        from plugin_source import plugin_source, plugin_trees
        BIN = os.path.join(R, "plugins", "datastash", "scripts", "datastash")
        SKILL = os.path.join(R, "plugins", "datastash", "skills", "datastash-agent", "SKILL.md")


        def _write(path, text):
            with open(path, "w") as f:
                f.write(text)


        with open(SKILL) as f:
            f.read()
        with open(BIN, "w") as f:
            f.write("x")
        open(BIN, mode="a").close()
        Path(BIN).open("wb").close()
        _write(BIN, "x")
        src = plugin_source()
        trees = plugin_trees()
        subprocess.run([sys.executable, "-I", BIN, "status"])
        subprocess.run([sys.executable, BIN, "doctor"], capture_output=True)
        shutil.copy(BIN, "/tmp/x")
        subprocess.run(["git", "show", "HEAD:plugins/datastash/scripts/datastash"], capture_output=True)
        os.chmod(BIN, 0o755)
        os.path.exists(BIN)
        """,
    "run-x.sh": """\
        BIN="$REPO/plugins/datastash/scripts/datastash"
        python3 "$BIN" status | grep -q "signed in"
        pkill -f "$WORK/.*scripts/datastash listen" 2>/dev/null
        bin="$(find "$h/.claude/plugins" -path '*/scripts/datastash' -type f 2>/dev/null | head -n 1)"
        git -C "$REPO" show "$SHA:plugins/datastash/scripts/datastash" > "$COPY"
        # cat "$BIN" in a comment
        cp "$BIN" "$COPY"
        """,
}


class ScanForms(unittest.TestCase):
    def folder(self):
        d = tempfile.mkdtemp(prefix="p1-scan-")
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def test_planted_reads_are_caught(self):
        for form, files in PLANTED.items():
            with self.subTest(form=form):
                d = self.folder()
                for name, text in files.items():
                    _write(d, name, text)
                self.assertEqual(len(scan(d)), 1, "%s: %r" % (form, scan(d)))

    def test_clean_forms_are_not_caught(self):
        d = self.folder()
        for name, text in CLEAN.items():
            _write(d, name, text)
        _write(d, "plugin_source.py", "x = open(ds.__file__).read()\n")  # the helper itself is never scanned
        self.assertEqual(scan(d), [])


# ---------------------------------------------------------------- fixture-part proofs
HELPER = object()  # the needle is a second copy of test_plugin.CLAUDE_FOLDER_HELPER
# case: (the reader's own test, "plant" or "move", the part's text; for "move" the text the reader asserts present)
CASES = {
    "t01": ("test_claude_config_dir.Source.test_no_home_dot_claude_join_outside_the_helpers", "plant",
            'def p1_probe():\n    return os.path.join(HOME, ".claude")\n'),
    "t02": ("test_claude_config_dir.Source.test_env_is_documented", "plant",
            "# the plugin reads no Claude Code env path\n"),
    "t03": ("test_command_table.TeachesTheDdsForm.test_the_plugins_shown_lines_teach_only_dds", "plant",
            "# Type datastash sync\n"),
    "t04": ("test_install.NothingLeft.test_no_login_path_is_left", "plant",
            "def cmd_keep(p1):\n    return cmd_login(p1)\n"),
    "t05": ("test_no_clean_sessions.NoTextLeft.test_no_clean_text_left", "plant", "# clean sessions\n"),
    "t06": ("test_nothing_calls_d1.NamesGone.test_no_d1_name_or_literal_left_in_the_script", "plant",
            "cmd_auto" + "_name = None\n"),  # in two pieces: test_nothing_calls_d1 scans test files for the name
    "t07": ("test_nothing_calls_switch.SwitchNamesGone.test_no_switch_name_or_literal_left_in_the_script", "plant",
            "adopt" + "_entries = None\n"),
    "t08": ("test_off.GitBlanks.test_every_git_call_goes_through_the_one_helper", "plant", 'P1 = ["git"]\n'),
    "t09": ("test_old_key_ratchet.OldKeyRatchet.test_real_script_passes_at_the_committed_baseline", "plant",
            "def p1_probe(folder):\n    return _register(folder)\n"),
    "t10": ("test_plugin.ApiBody.test_usage_names_stdin_and_file", "move", "api METHOD PATH [JSON | - | @FILE]"),
    "t11": ("test_plugin.Transition.test_no_command_switches_it_back", "plant", "# mode=SIGNIN_LEGACY\n"),
    "t12": ("test_plugin.Xli375.test_the_only_key_ask_in_the_plugin_is_the_first_key", "plant",
            "def p1_probe():\n    return AGENT_KEY_PATH\n"),
    "t13": ("test_plugin.AllowRules.test_every_model_run_datastash_command_matches_the_allow_rule", "plant",
            "# run `DATASTASH_AGENT=p1 datastash status` here\n"),
    "t14": ("test_plugin.ConfigFolderGuard."
            "test_planted_reads_through_the_helper_are_caught_wherever_the_constants_are", "plant", HELPER),
    "t15": ("test_plugin.ConfigFolderGuard.test_an_edit_to_the_helper_fails_the_guard", "plant", HELPER),
    "t16": ("test_plugin.ConfigFolderGuard.test_the_banned_name_outside_the_helper_still_fails", "plant", HELPER),
    "t17": ("test_plugin_polish_1201.ReviewLows.test_doctor_and_the_refusal_name_the_same_step", "plant",
            "# HEAL_AGAIN_STEPS.format(\n"),
    "t18": ("test_private.NeverSetsPrivate.test_no_request_the_plugin_sends_carries_private", "plant",
            "# note_private(\n"),
    "t19": ("test_session_folder_pin.Lookups.test_no_site_left_outside_session_here", "plant",
            'def p1_probe():\n    return os.environ.get("CLAUDE_PROJECT_DIR")\n'),
    "t20": ("test_status.ZzAnswerRoute.test_no_answer_command_in_the_plugin", "plant", '# "answer": cmd_answer\n'),
    "t21": ("test_tab_read_all_rows.NoCap.test_no_page_cap_left_in_the_readers", "plant",
            "def read_dds_rows_p1():\n    return range(3)\n\n\n"),
    "t22": ("test_xli427.UtcLabelled.test_doctor_and_help_name_the_override", "move",
            'print("note: time zone: " + EST_TZ_LINE)'),
    "t23": ("test_xli470.SameFolderOnAnotherComputer.test_no_pick_another_name_line_is_reachable", "plant",
            "# Or pick another name\n"),
    "t24": ("test_xli515.Notes.test_no_0_9_wording", "plant", "# older (0.9.x) login\n"),
}
NEUTRAL = "P1_PROOF = 1\n"


class FixturePart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real = os.path.realpath(ps._paths(None)[0])
        cls.text = ps.plugin_source()  # the real program's text, taken once through the helper
        tree = ast.parse(cls.text)
        first = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        cls.at = min([first.lineno] + [d.lineno for d in first.decorator_list]) - 1  # 0-based line index

    def fixture(self, part, cut=None):
        """A temp repo root: the main script loads part `p1proof` before its first top-level def."""
        main = self.text
        if cut is not None:
            self.assertEqual(main.count(cut), 1, "the moved text is not in the program exactly once: %r" % cut)
            main = main.replace(cut, "", 1)
        lines = main.splitlines(keepends=True)
        lines.insert(self.at, '_part("%s")\n' % PART)
        root = tempfile.mkdtemp(prefix="p1-fixture-")
        self.addCleanup(shutil.rmtree, root, True)
        scripts = os.path.join(root, "plugins", "datastash", "scripts")
        os.makedirs(os.path.join(scripts, "parts"))
        with open(os.path.join(scripts, "datastash"), "w", encoding="utf-8") as f:
            f.write("".join(lines))
        with open(os.path.join(scripts, "parts", "MANIFEST"), "w", encoding="utf-8") as f:
            f.write(PART + "\n")
        with open(os.path.join(scripts, "parts", PART + ".py"), "w", encoding="utf-8") as f:
            f.write(part)
        return root

    def run_reader(self, name, root):
        """Run the reader's own test in this process, with plugin_source pointed at root; (result, by-path opens)."""
        suite = unittest.defaultTestLoader.loadTestsFromName(name)
        opened, real_open = [], builtins.open

        def spy(file, *a, **k):
            try:
                if not isinstance(file, int) and os.path.realpath(os.fspath(file)) == self.real:
                    opened.append(os.fspath(file))
            except (TypeError, ValueError):
                pass
            return real_open(file, *a, **k)
        result = unittest.TestResult()
        with mock.patch.object(ps, "_REPO", root), mock.patch.object(builtins, "open", spy), \
                mock.patch.object(io, "open", spy):
            suite.run(result)
        self.assertEqual((result.testsRun, len(result.skipped)), (1, 0), name)
        return result, opened

    @staticmethod
    def said(result):
        return "\n".join(tb.strip().splitlines()[-1] for _t, tb in result.failures + result.errors)

    def check(self, case):
        name, kind, needle = CASES[case]
        importlib.import_module(name.split(".")[0])
        if needle is HELPER:
            needle = sys.modules["test_plugin"].CLAUDE_FOLDER_HELPER
        if kind == "plant":
            clean, failing = self.fixture(NEUTRAL), self.fixture(needle)
        else:
            clean, failing = self.fixture("# " + needle + "\n", cut=needle), self.fixture(NEUTRAL, cut=needle)
        result, opened_clean = self.run_reader(name, clean)
        self.assertTrue(result.wasSuccessful(), "%s: the clean part fails the reader:\n%s" % (name, self.said(result)))
        result, opened = self.run_reader(name, failing)
        self.assertEqual((len(result.failures), len(result.errors)), (1, 0),
                         "%s: the part (%s) should fail the reader exactly once by an assertion; got %d failures, "
                         "%d errors: the reader does not see the part, %s\n%s"
                         % (name, kind, len(result.failures), len(result.errors), FIX, self.said(result)))
        self.assertEqual(opened_clean + opened, [], "%s opened the script by path; %s" % (name, FIX))


def _case_test(case):
    def test(self):
        self.check(case)
    test.__doc__ = CASES[case][0]
    return test


for _case in CASES:
    setattr(FixturePart, "test_%s_%s" % (_case, CASES[_case][0].rsplit(".", 1)[-1][5:45]), _case_test(_case))


if __name__ == "__main__":
    unittest.main()
