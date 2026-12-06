"""The made-up program the split-tools tests (test/test_split_tools.py, XLI-750) move, reassemble and bind-check.

make(root, loader=True, decorated=False, crlf=False, methods=False, longjump=False) writes <root>/prog/main (mode 0755)
with the exact text of ops/plans/xli-750-plan.md "split_fixture.py" (62 \\n lines, 1,044 bytes) and returns (main path, (S, E)), the \\n lines
of area A found from its two marker lines (25, 54 for the plain fixture).
- loader=False drops lines 7-11 only (the `_part` def and the 2 blank lines after it); `import importlib.machinery` stays.
- decorated=True inserts `@staticmethod` before `def wait(n):` (the statement then spans 43-45).
- crlf=True inserts `SEP = "x<U+2028>y"` above line 25 and ends the `TIMEOUT = 20` line (then line 33) in "\\r\\n".
- methods=True (plan Amendment 1) inserts the 7 METHODS lines just before `# area A end`: def cwd (main:55-56) and def
  cwd_local (main:58-60); 69 lines, 1,154 bytes, A = 25-61; after the move cwd is a:31-32, cwd_local a:34-36. cwd calls a
  method on a module imported only in main; cwd_local's local `import os` equals main's top-level import (PUSH_NULL shape).
- longjump=True (plan review 3 M1) inserts the LONGJUMP lines just before `# area A end` (after METHODS if both): def big
  whose `if x:` jumps over 31 `os.getcwd()` calls on a local os equal to main's import. Compiled in main each call has a
  PUSH_NULL and the forward jump needs EXTENDED_ARG 2; compiled alone in a part it has none and EXTENDED_ARG 1.
moved(root, name="a"): runs tools/split/move.py area on A of <root>/prog/main, log <root>/log.json; asserts rc 0.
git_repo(root): git init, add -A, one commit by a made-up writer.
Not a test module (pytest collects test_*.py only). Made-up text; no network; the plugin script is never read."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "split")
START_MARK = "# area A start"
END_MARK = "# area A end"

LOADER = [
    'def _part(name):',
    '    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "parts", name + ".py")',
    '    exec(importlib.machinery.SourceFileLoader("_part_" + name, path).get_code("_part_" + name), globals())',
    '',
    '',
]
METHODS = [
    '',
    'def cwd():',
    '    return os.getcwd()',
    '',
    'def cwd_local(n):',
    '    import os',
    '    return os.getcwd() if n > 0 else None',
]
LONGJUMP = ['', 'def big(x):', '    import os', '    if x:'] + ['        os.getcwd()'] * 31 + ['    return x']
HEAD = [
    '#!/usr/bin/env python3',
    '"""Split-tools fixture program (made up)."""',
    'import os',
    'import importlib.machinery',
    '',
    '',
]
BODY = [
    'HERE = os.path.dirname(os.path.realpath(__file__))',
    'NOTE = "first"',
    'TIMEOUT = 5',
    '',
    '',
    'def _today():',
    '    return "first"',
    '',
    '',
    'def uses_note():',
    '    return NOTE, _today(), TIMEOUT',
    '',
    '',
    START_MARK,
    "CLAUDE_FOLDER_SRC = '''def claude_folder(home):",
    '    return os.path.join(home, ".claude"), False',
    "'''",
    'exec(CLAUDE_FOLDER_SRC)',
    'NOTE = "second"',
    'LINE = f"{NOTE}: ready"',
    'TIMEOUT = 20',
    '',
    '',
    'def _today():',
    '    return "second"',
    '',
    '',
    'def read_rows(t=TIMEOUT):',
    '    return t',
    '',
    '',
    'def wait(n):',
    '    return n',
    '',
    '',
    'def reads_builtins():',
    '    return open, __file__',
    '',
    '',
    'class Box:',
    '    def size(self):',
    '        return len(NOTE)',
    END_MARK,
    '',
    '',
    'def tail():',
    '    return uses_note(), claude_folder("/h"), read_rows(), Box().size()',
    '',
    '',
    'if __name__ == "__main__":',
    '    print(tail())',
]


def lines(loader=True, decorated=False, crlf=False, methods=False, longjump=False):
    """The fixture's lines, each with its own terminator ("\\n", or "\\r\\n" on the crlf variant's TIMEOUT = 20)."""
    body = list(BODY)
    at = body.index(END_MARK)
    body[at:at] = (METHODS if methods else []) + (LONGJUMP if longjump else [])
    out = [l + "\n" for l in HEAD + (LOADER if loader else []) + body]
    if decorated:
        out.insert(out.index("def wait(n):\n"), "@staticmethod\n")
    if crlf:
        out.insert(out.index(START_MARK + "\n"), 'SEP = "x y"\n')
        out[out.index("TIMEOUT = 20\n")] = "TIMEOUT = 20\r\n"
    return out


def text(loader=True, decorated=False, crlf=False, methods=False, longjump=False):
    return "".join(lines(loader, decorated, crlf, methods, longjump))


def area(main):
    """(S, E): the 1-based \\n lines of the two marker lines in main's bytes."""
    with open(main, "rb") as f:
        got = f.read().split(b"\n")
    return got.index(START_MARK.encode()) + 1, got.index(END_MARK.encode()) + 1


def make(root, loader=True, decorated=False, crlf=False, methods=False, longjump=False):
    prog = os.path.join(root, "prog")
    os.makedirs(prog, exist_ok=True)
    main = os.path.join(prog, "main")
    with open(main, "wb") as f:
        f.write(text(loader, decorated, crlf, methods, longjump).encode("utf-8"))
    os.chmod(main, 0o755)
    return main, area(main)


def tool(name, *args, cwd=None):
    """Runs tools/split/<name>.py with python -I; returns the CompletedProcess (bytes)."""
    return subprocess.run([sys.executable, "-I", os.path.join(TOOLS, name + ".py")] + [str(a) for a in args],
                          capture_output=True, cwd=cwd)


def out(p):
    """stdout + stderr of a run, joined, as text."""
    return (p.stdout + p.stderr).decode("utf-8", "replace")


def moved(root, name="a"):
    main = os.path.join(root, "prog", "main")
    s, e = area(main)
    p = tool("move", "area", "--script", main, "--start", s, "--end", e, "--name", name,
             "--log", os.path.join(root, "log.json"), cwd=root)
    assert p.returncode == 0, (p.returncode, out(p))
    return main, p


def git_repo(root):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    for argv in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=Fixture Writer", "-c", "user.email=fixture@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", "-C", root] + argv, check=True, capture_output=True, env=env)
    return root
