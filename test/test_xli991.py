#!/usr/bin/env python3
"""Offline tests for XLI-991: the plugin-loader check. A tool call that loads datastash's own plugin script as a module
(SourceFileLoader, importlib, runpy, imp, py_compile, pdb, python -i, PYTHONINSPECT, or exec/compile of its text) and
names the script (its path, its name in pieces, CLAUDE_PLUGIN_ROOT, a wildcard over .claude/plugins or a scripts
folder, shutil.which) is refused with KEY_LOADER_DENY:
- Bash and Monitor: the command only (never the description), with the lone search/commit skip of XLI-992;
- every other non-file tool: all its text;
- Write content, Edit and MultiEdit new_string, NotebookEdit new_source (Write-then-run); an Edit's old text is not judged.
Plus the five LOWs of the XLI-992 code review: brace expansion, rg --hostname-bin and git commit -e/-S/--gpg/--templ/
--trailer leave the lone skip (KEY_FUNC_DENY); a Bash/Monitor command or a written field that is not a string is
refused (KEY_DENY); a written field sent as null is treated as absent.
Every call goes through the real hook entry (cmd_agent_tool), with the 05afc29 guard beside it (test_key_guards).
Loader words, the script's name and key-reader names are written literally here, on purpose (plan section 14); each
input is test data, never run. On base (f41e3bd) every DENY case fails by assertion (reason None).
Run: python3 -m pytest -q test/test_xli991.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_key_guards as kg  # noqa: E402
from test_keys import ds  # noqa: E402
from test_xli992 import ALLOW as ALLOW_992, DENY as DENY_992, n as n_992  # noqa: E402

SCRIPT = "plugins/datastash/scripts/datastash"
# Loader forms; {P} is where the script's path goes
LOADERS = (
    "import importlib.machinery as m; d = m.SourceFileLoader('d', {P}).load_module()",
    "import importlib.util as u; s = u.spec_from_file_location('d', {P}); d = u.module_from_spec(s); "
    "s.loader.exec_module(d)",
    "from importlib.util import spec_from_loader, module_from_spec; s = spec_from_loader('d', None, origin={P}); "
    "s.loader.exec_module(module_from_spec(s))",
    "import imp; d = imp.load_source('d', {P})",
    "import runpy; g = runpy.run_path({P})",
    "exec(open({P}).read())",
    "exec(compile(open({P}).read(), {P}, 'exec'))",
    "from pathlib import Path; exec(Path({P}).read_text())",
    "g = getattr(__import__('import' + 'lib'), 'import_module'); g('run' + 'py').run_path({P})",
    "import py_compile; py_compile.compile({P}, cfile='d.pyc')",
    "import builtins; builtins.exec(open({P}).read())",
)
# Reference forms: (statements before, the path expression)
REFS = (
    ("", "'/p/plugins/datastash/scripts/datastash'"),
    ("", "'/home/u/.claude/plugins/cache/datastash/datastash/1.0.146/scripts/datastash'"),
    ("", "'/p/scripts/data' + 'stash'"),
    ("import os; ", "os.path.join('scripts', 'data' + 'stash')"),
    ("", "'/p/scripts/' 'data' 'stash'"),
    ("a = 'da'; b = 'tastash'; ", "'/p/scripts/' + a + b"),
    ("", "'${CLAUDE_PLUGIN_ROOT}/scripts/x'"),
    ("import os; ", "os.environ['CLAUDE_PLUGIN_ROOT'] + '/scripts/x'"),
    ("import glob; ", "glob.glob('~/.claude/plugins/cache/*/*/*/scripts/*')[0]"),
    ("import shutil; ", "shutil.which('datastash')"),
)
WRITE_REFS = (REFS[0], REFS[2], REFS[7])  # direct, pieces, plugin root


def code(loader, ref):
    return ref[0] + loader.replace("{P}", ref[1])


def py_c(c):
    return 'python3 -c "' + c + '"'


SHELL_LOADS = ("python3 -m pdb " + SCRIPT, "PYTHONINSPECT=1 python3 " + SCRIPT, "echo x | python3 -i " + SCRIPT + " status")
LOW_FUNC = (  # LOWs 1-3: leave the lone skip, so the key-reader check refuses
    "rg {--pre=python3,x} 'import read_key' f", "rg --hostname-bin=./x 'import read_key' f",
    'git commit -e -m "import read_key"', 'git commit -S -m "import read_key"', 'git commit --gpg -m "import read_key"',
    'git commit --templ=t -m "import read_key"', 'git commit --trailer x=y -m "import read_key"',
)
PASS_BASH = (
    py_c("import json; print(1)"), "python3 -m pytest -q test/test_keys.py", "python3 -I test/test_xli992.py",
    "test/run-sets.sh function test/test_xli991.py", "datastash status",
    py_c("import importlib.metadata as m; print(m.version('pip'))"),
    py_c("import runpy; runpy.run_path('tools/app_version.py')"),
    py_c("import runpy; runpy.run_path('scripts/x.py')"), py_c("exec(open('scripts/x.py').read())"),
    "python3 -I " + SCRIPT + " status", "python3 t.py",
    'grep -n "SourceFileLoader" ' + SCRIPT, 'rg -n "importlib|runpy" plugins/datastash/scripts',
    'git commit -m "XLI-991: refuse importlib loads of datastash"',
)
PASS_WRITES = (
    '"""Tests for datastash status."""\nfrom test_keys import ds\n',
    "# datastash\n\nKeep your lists in datastash. Run `datastash status`.\n",
    "import importlib.util as u\ns = u.spec_from_file_location('m', 'tools/app_version.py')\nm = u.module_from_spec(s)\n"
    "s.loader.exec_module(m)\n",
    "import importlib.util as u\ns = u.spec_from_file_location('m', ROOT / 'scripts' / 'x.py')\n",
    "import importlib.util as u\ns = u.spec_from_file_location(n, plugin_root / f)\n",
)


class Base(kg.GuardBase):
    def why(self, name, ti, m=None):
        return kg.entry_reason(m or ds, self.inp(name, ti))

    def loader_deny(self):
        return getattr(ds, "KEY_LOADER_DENY", "missing")

    def path(self, f):
        return os.path.join(self.work, f)


class ShellLoadsAreRefused(Base):
    def test_every_loader_with_every_reference(self):
        for loader in LOADERS:
            for ref in REFS:
                for tool in ("Bash", "Monitor"):
                    cmd = py_c(code(loader, ref))
                    with self.subTest(tool=tool, cmd=cmd[:90]):
                        self.assertEqual(self.why(tool, {"command": cmd, "description": "list files"}),
                                         self.loader_deny())

    def test_pdb_inspect_and_interactive(self):
        for cmd in SHELL_LOADS:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertEqual(self.why(tool, {"command": cmd}), self.loader_deny())

    def test_here_doc_then_run(self):
        for loader in LOADERS:
            cmd = "cat > t.py <<'EOF'\n" + code(loader, REFS[0]) + "\nEOF\npython3 t.py"
            with self.subTest(cmd=cmd[:90]):
                self.assertEqual(self.why("Bash", {"command": cmd}), self.loader_deny())


class WrittenLoadsAreRefused(Base):
    def shapes(self, text):
        return (("Write", {"file_path": self.path("t.py"), "content": text}),
                ("Edit", {"file_path": self.path("t.py"), "old_string": "a", "new_string": text}),
                ("MultiEdit", {"file_path": self.path("t.py"), "edits": [{"old_string": "a", "new_string": text}]}),
                ("NotebookEdit", {"notebook_path": self.path("t.ipynb"), "cell_id": "c1", "new_source": text}))

    def test_write_then_run(self):
        for loader in LOADERS:
            for ref in WRITE_REFS:
                for tool, ti in self.shapes(code(loader, ref).replace("; ", "\n")):
                    with self.subTest(tool=tool, text=code(loader, ref)[:90]):
                        self.assertEqual(self.why(tool, ti), self.loader_deny())

    def test_the_run_alone_passes(self):  # it is the Write that is refused
        self.assertIsNone(self.why("Bash", {"command": "python3 t.py"}))


class OtherToolsJudgeAllTheirText(Base):
    def test_run_code(self):
        for loader in LOADERS:
            for ref in REFS:
                c = code(loader, ref)
                with self.subTest(code=c[:90]):
                    self.assertEqual(self.why("mcp__x__run_code", {"code": c}), self.loader_deny())

    def test_glob_and_pieces_that_do_not_exist(self):  # B1: the "here" test must not end the check early
        c = ("import glob, runpy; [runpy.run_path(f) for f in glob.glob('/nowhere/plugins/data' + 'stash/scripts/data'"
             " + 'stash')]")
        self.assertEqual(self.why("mcp__x__run_code", {"code": c}), self.loader_deny())


class TheFiveLows(Base):
    def test_lone_skip_edges_keep_the_key_reader_check(self):  # LOWs 1-3
        for cmd in LOW_FUNC:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertEqual(self.why(tool, {"command": cmd}), getattr(ds, "KEY_FUNC_DENY", "missing"))

    def test_a_command_that_is_not_a_string_is_refused(self):  # LOW 4
        for cmd in (["python3", "-c", "d.read_key()"], 5):
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertEqual(self.why(tool, {"command": cmd}), ds.KEY_DENY)

    def test_a_written_field_that_is_not_a_string_is_refused(self):  # LOW 4, section 3
        f = self.path("t.py")
        for tool, ti in (("Write", {"file_path": f, "content": ["x"]}),
                         ("Edit", {"file_path": f, "old_string": "a", "new_string": 5}),
                         ("MultiEdit", {"file_path": f, "edits": [{"old_string": "a", "new_string": ["x"]}]}),
                         ("NotebookEdit", {"notebook_path": self.path("t.ipynb"), "new_source": ["x"]})):
            with self.subTest(tool=tool):
                self.assertEqual(self.why(tool, ti), ds.KEY_DENY)

    def test_a_null_written_field_is_absent(self):  # B5
        f = self.path("t.py")
        self.assertIsNone(self.why("Write", {"file_path": f, "content": None}))
        self.assertIsNone(self.why("Edit", {"file_path": f, "old_string": "a", "new_string": None}))


class NormalWorkPasses(Base):
    def test_bash(self):
        for cmd in PASS_BASH:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertIsNone(self.why(tool, {"command": cmd, "description": "run the tests"}))

    def test_description_is_not_judged(self):  # E3
        ti = {"command": "ls", "description": "load datastash with SourceFileLoader from " + SCRIPT}
        self.assertIsNone(self.why("Bash", ti))
        self.assertIsNone(self.why("Monitor", ti))

    def test_writes(self):
        for text in PASS_WRITES:
            with self.subTest(text=text[:60]):
                self.assertIsNone(self.why("Write", {"file_path": self.path("t.py"), "content": text}))
                self.assertIsNone(self.why("Edit", {"file_path": self.path("t.py"), "old_string": "a",
                                                    "new_string": text}))

    def test_an_edit_old_string_is_not_judged(self):
        ti = {"file_path": self.path("t.py"), "old_string": code(LOADERS[0], REFS[0]), "new_string": "print(1)"}
        self.assertIsNone(self.why("Edit", ti))

    def test_xli992_lists_keep_their_decisions(self):
        for cmd in ALLOW_992:
            with self.subTest(cmd=cmd[:60]):
                self.assertIsNone(self.why("Bash", {"command": n_992(cmd)}))
        for cmd in DENY_992:
            with self.subTest(cmd=cmd[:60]):
                self.assertEqual(self.why("Bash", {"command": n_992(cmd)}), getattr(ds, "KEY_FUNC_DENY", "missing"))


class TheRefusalNamesTheCheck(Base):
    def test_text(self):
        t = getattr(ds, "KEY_LOADER_DENY", "")
        self.assertIn("plugin-loader check", t)
        self.assertNotIn("~/.config", t)
        self.assertNotIn(".config/", t)

    def test_the_key_reader_check_is_unchanged(self):
        self.assertEqual(ds.KEY_FUNC_RE.pattern, self.old.KEY_FUNC_RE.pattern)
        self.assertEqual(ds.KEY_RUN_RE.pattern, self.old.KEY_RUN_RE.pattern)


if __name__ == "__main__":
    unittest.main()
