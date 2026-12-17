#!/usr/bin/env python3
"""Offline tests for what stays of XLI-991 after XLI-1046 removed its plugin-loader check (owner):
the five LOWs of the XLI-992 code review: brace expansion, rg --hostname-bin and git commit -e/-S/--gpg/--templ/
--trailer leave the lone skip (KEY_FUNC_DENY); a Bash/Monitor command or a written field that is not a string is
refused (KEY_DENY); a written field sent as null is treated as absent. Normal work passes, and (XLI-1046) a
TypeScript-like file that runs a regex, reads a file and names datastash is not refused.
Every call goes through the real hook entry (cmd_agent_tool), with the 05afc29 guard beside it (test_key_guards).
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


def py_c(c):
    return 'python3 -c "' + c + '"'


LOW_FUNC = (  # LOWs 1-3: leave the lone skip, so the key-reader check refuses
    "rg {--pre=python3,x} 'import read_key' f", "rg --hostname-bin=./x 'import read_key' f",
    'git commit -e -m "import read_key"', 'git commit -S -m "import read_key"', 'git commit --gpg -m "import read_key"',
    'git commit --templ=t -m "import read_key"', 'git commit --trailer x=y -m "import read_key"',
)
PASS_BASH = (
    py_c("import json; print(1)"), "python3 -m pytest -q test/test_keys.py", "python3 -I test/test_xli992.py",
    "test/run-sets.sh function test/test_xli991.py", "datastash status",
    "python3 -I " + SCRIPT + " status", "python3 t.py",
)
PASS_WRITES = (
    '"""Tests for datastash status."""\nfrom test_keys import ds\n',
    "# datastash\n\nKeep your lists in datastash. Run `datastash status`.\n",
)


def typescript_text():
    """XLI-1046: a TypeScript-like file: a regex exec call, a readFile call and the word datastash."""
    run, read, name = "exec", "readFile", "datastash"
    return ("import { promises as fs } from 'fs';\n"
            "// keep the " + name + " notes in order\n"
            "export async function count(p: string): Promise<number> {\n"
            "  const text = await fs." + read + "(p, 'utf8');\n"
            "  const m = /rows: (\\d+)/." + run + "(text);\n"
            "  return m ? Number(m[1]) : 0;\n"
            "}\n")


class Base(kg.GuardBase):
    def why(self, name, ti, m=None):
        return kg.entry_reason(m or ds, self.inp(name, ti))

    def path(self, f):
        return os.path.join(self.work, f)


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

    def test_writes(self):
        for text in PASS_WRITES:
            with self.subTest(text=text[:60]):
                self.assertIsNone(self.why("Write", {"file_path": self.path("t.py"), "content": text}))
                self.assertIsNone(self.why("Edit", {"file_path": self.path("t.py"), "old_string": "a",
                                                    "new_string": text}))

    def test_a_typescript_file_with_regex_and_read_is_not_refused(self):  # XLI-1046
        text, f = typescript_text(), self.path("count.ts")
        self.assertIsNone(self.why("Write", {"file_path": f, "content": text}))
        self.assertIsNone(self.why("Edit", {"file_path": f, "old_string": "a", "new_string": text}))

    def test_xli992_lists_keep_their_decisions(self):
        for cmd in ALLOW_992:
            with self.subTest(cmd=cmd[:60]):
                self.assertIsNone(self.why("Bash", {"command": n_992(cmd)}))
        for cmd in DENY_992:
            with self.subTest(cmd=cmd[:60]):
                self.assertEqual(self.why("Bash", {"command": n_992(cmd)}), getattr(ds, "KEY_FUNC_DENY", "missing"))


class TheKeyReaderCheckIsUnchanged(Base):
    def test_patterns(self):
        self.assertEqual(ds.KEY_FUNC_RE.pattern, self.old.KEY_FUNC_RE.pattern)
        self.assertEqual(ds.KEY_RUN_RE.pattern, self.old.KEY_RUN_RE.pattern)

    def test_the_loader_check_is_gone(self):  # XLI-1046
        self.assertFalse(hasattr(ds, "KEY_LOADER_DENY"))


_GUARD_WAS = []


def setUpModule():  # XLI-1154: the token and key guards are off by default; this file tests them switched on
    _GUARD_WAS.append(os.environ.get("DATASTASH_TOKEN_GUARD"))
    os.environ["DATASTASH_TOKEN_GUARD"] = "1"


def tearDownModule():  # puts back what was there (a file that runs another file's tests keeps its own setting)
    was = _GUARD_WAS.pop()
    if was is None:
        os.environ.pop("DATASTASH_TOKEN_GUARD", None)
    else:
        os.environ["DATASTASH_TOKEN_GUARD"] = was


if __name__ == "__main__":
    unittest.main()
