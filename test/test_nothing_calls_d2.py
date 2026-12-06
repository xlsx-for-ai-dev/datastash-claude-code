#!/usr/bin/env python3
"""Offline tests for XLI-586 (the install delete line, D2): the enroll and approval leaves are gone and nothing still
calls them.
- The 12 D2 names have no def, assignment, name, attribute or string literal equal to them in any file of the program
  (every tree of plugin_trees()): enroll, advance, _first_key, _pickup, _mint_lock, _approval,
  _approval_on_fresh_token, _update_enrolled, AGENT_APPROVAL_PATH, APPROVAL_POLL_SECONDS, _listen_waiting and
  NO_WORKBOOK_RECHECK_SECONDS. "enroll" is checked only as a def, name or attribute: the string "enroll" is a log tag
  (log("enroll", ...)) and stays. Literals are compared whole, never by containment (person_approval_needed and
  main_pickup_code stay).
- The env name DATASTASH_APPROVAL_POLL_SECONDS and the deleted path's text "agent/approval" are gone from the program
  and from test/*.sh. D2 removes no command, so there is no command to look for in SKILL.md or the help text.
- No test reads, patches or saves a D2 name (test/*.py): no attribute of that name on any module alias (ds, ds2, mod,
  ...), no getattr/patch string equal to it. The one exception is the "enroll" log tag passed to log_path().
The script is read only through test/plugin_source.py (XLI-736), never by path. No network.
Run: python3 -I test/test_nothing_calls_d2.py"""
import ast
import glob
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source, plugin_trees  # noqa: E402

GONE = ("enroll", "advance", "_first_key", "_pickup", "_mint_lock", "_approval", "_approval_on_fresh_token",
        "_update_enrolled", "AGENT_APPROVAL_PATH", "APPROVAL_POLL_SECONDS", "_listen_waiting",
        "NO_WORKBOOK_RECHECK_SECONDS")
LOG_TAG = "enroll"  # also the log tag of the kept add/listen/fleet lines: as a string it stays
TEXTS_GONE = ("DATASTASH_APPROVAL_POLL_SECONDS", "agent/approval")
# These name the D2 words on purpose (the ratchet's list and its own fixtures, and this file).
NAMES_ON_PURPOSE = ("test_old_key_ratchet.py", os.path.basename(__file__))


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _uses(tree, tag_ok):
    """(line, name) for every def, name, attribute, argument or string literal equal to a D2 name. tag_ok(node, parent)
    says whether a string "enroll" at node is a log tag."""
    parents = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            parents[c] = p
    found = []
    for n in ast.walk(tree):
        name = None
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = n.name
        elif isinstance(n, ast.Name):
            name = n.id
        elif isinstance(n, ast.Attribute):
            name = n.attr
        elif isinstance(n, ast.arg):
            name = n.arg
        elif isinstance(n, ast.alias):
            name = n.asname or n.name
        elif isinstance(n, ast.keyword):
            name = n.arg
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            if n.value == LOG_TAG and tag_ok(n, parents.get(n)):
                continue
            name = n.value
        if name in GONE:
            found.append((getattr(n, "lineno", 0), name))
    return found


def _texts(tree):
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _func_name(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)


class NamesGone(unittest.TestCase):
    def test_no_d2_name_or_literal_left_in_the_program(self):
        left = []
        for path, tree in plugin_trees():
            left += [f"{os.path.basename(path)}:{line}: {name}"
                     for line, name in _uses(tree, lambda n, p: True)]  # the "enroll" string is a log tag
        self.assertEqual(left, [])

    def test_the_env_name_and_the_approval_path_are_gone(self):
        text = plugin_source()
        self.assertEqual([t for t in TEXTS_GONE if t in text], [])
        for path, tree in plugin_trees():
            self.assertEqual([t for t in _texts(tree) for g in TEXTS_GONE if g in t], [], path)

    def test_no_shell_test_names_the_approval_path(self):
        left = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.sh"))):
            text = _read(path)
            left += [(os.path.basename(path), t) for t in TEXTS_GONE if t in text]
        self.assertEqual(left, [])

    def test_no_test_reads_patches_or_saves_a_d2_name(self):
        def log_tag(node, parent):  # ds.log_path("enroll") reads the kept "enroll" log
            return isinstance(parent, ast.Call) and _func_name(parent) == "log_path" and node in parent.args

        left = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            if os.path.basename(path) in NAMES_ON_PURPOSE:
                continue
            tree = ast.parse(_read(path), filename=path)
            left += [f"{os.path.basename(path)}:{line}: {name}" for line, name in _uses(tree, log_tag)]
            left += [f"{os.path.basename(path)}: {g}" for t in _texts(tree) for g in TEXTS_GONE if g in t]
        self.assertEqual(left, [])

    def test_the_checks_see_a_use(self):
        """The walker is not blind: a call, an attribute, a patch string and a log tag in a snippet."""
        tree = ast.parse('ds.enroll(a)\nadvance()\nsetattr(ds, "_first_key", 1)\nlog("enroll", "x")\n'
                         'ds.log_path("enroll")\nx = "person_approval_needed"\n')
        self.assertEqual(sorted(_uses(tree, lambda n, p: isinstance(p, ast.Call) and _func_name(p) == "log")),
                         [(1, "enroll"), (2, "advance"), (3, "_first_key"), (5, "enroll")])


if __name__ == "__main__":
    unittest.main()
