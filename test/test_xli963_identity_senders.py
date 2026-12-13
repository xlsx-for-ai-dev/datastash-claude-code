#!/usr/bin/env python3
"""XLI-963 part 6a, row I4 and the Gates "Arch guard": no new sender outside identity()'s allow-list.
A static scan (Python AST, the script and every scripts/parts/*.py file, through test/plugin_source.py) of every call of
agent_for( / read_key( / ComputerCall( / FolderCall( / session_agent(, grouped by (the innermost enclosing function,
the called name), with the number of calls. Checked against test/identity_senders_baseline.json:
- a pair that is not listed fails (a new sender, in a new or another function);
- a listed pair that no longer exists fails (the list shrinks in the PR that removes a caller);
- more calls in a pair than listed fails (counts never go up);
- the list itself holds at most MAX_PAIRS pairs, so a pair added in the JSON alone still fails.
The baseline is the scan at 8775e02 minus the in-session sites 6a moves into identity() (cmd_api, _own_proof x2,
_own_register_proof, cmd_status_set, _own, _own_agent, lookup_hook, first_hook, own_status_missing, who_prompt_context,
_status_remind; computer_listen x2 and cmd_watch_once x2 for ComputerCall; the key reads of cmd_api, cmd_status_set,
_status_remind and _own), plus identity()'s own pairs (one call each of agent_for, session_agent, read_key and
ComputerCall, in the function named identity). The plugin's detached jobs (_status_cred, cmd_status_send, outbox_send)
keep theirs. The creators half (_next_name( / AGENT_REGISTER_PATH) is 6b.
Run: python3 -m pytest -q test/test_xli963_identity_senders.py"""
import ast
import collections
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # -I leaves the test folder off the path
from plugin_source import plugin_trees  # noqa: E402

BASELINE = os.path.join(HERE, "identity_senders_baseline.json")
NAMES = ("agent_for", "read_key", "ComputerCall", "FolderCall", "session_agent")
MAX_PAIRS = 106  # the baseline's pair count when it was written; it may only go down


def scan(trees):
    """Counter {(function, name): calls} over [(path, tree)]: the innermost def around each call (<module> at the top
    level); a call written as a bare name or as an attribute (x.read_key(...)) both count."""
    out = collections.Counter()

    def visit(node, fn):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(ch, ch.name)
                continue
            if isinstance(ch, ast.Call):
                f = ch.func
                name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if name in NAMES:
                    out[(fn, name)] += 1
            visit(ch, fn)
    for _path, tree in trees:
        visit(tree, "<module>")
    return out


def load_baseline():
    with open(BASELINE, encoding="utf-8") as f:
        raw = json.load(f)
    return {(fn, name): n for name, fns in raw.items() if not name.startswith("_") for fn, n in fns.items()}


def problems(found, allowed):
    """[(kind, function, name, found, allowed)]: new pairs, pairs gone, counts above the list."""
    out = []
    for (fn, name), n in sorted(found.items()):
        if (fn, name) not in allowed:
            out.append(("not listed", fn, name, n, 0))
        elif n > allowed[(fn, name)]:
            out.append(("above the list", fn, name, n, allowed[(fn, name)]))
    for (fn, name), n in sorted(allowed.items()):
        if found.get((fn, name), 0) == 0:
            out.append(("listed but gone", fn, name, 0, n))
    return out


class Senders(unittest.TestCase):
    maxDiff = None
    def test_no_new_sender_outside_the_allow_list(self):
        allowed = load_baseline()
        self.assertEqual(problems(scan(plugin_trees()), allowed), [],
                         "a sender site outside test/identity_senders_baseline.json (6a: only identity() works out "
                         "who a call is; a moved caller's pair leaves the list in the same PR)")

    def test_the_list_never_grows(self):
        allowed = load_baseline()
        self.assertLessEqual(len(allowed), MAX_PAIRS, "pairs added to test/identity_senders_baseline.json")
        with open(BASELINE, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(sorted(k for k in raw if not k.startswith("_")), sorted(NAMES))
        self.assertTrue(all(isinstance(n, int) and n >= 1 for n in allowed.values()))
        self.assertEqual({k: v for k, v in allowed.items() if k[0] == "identity"},
                         {("identity", "agent_for"): 1, ("identity", "session_agent"): 1, ("identity", "read_key"): 1,
                          ("identity", "ComputerCall"): 1})

    def test_the_scan_catches_a_new_or_extra_sender(self):
        allowed = {("f", "agent_for"): 1, ("g", "ComputerCall"): 1}
        src = ("def f(x):\n    return agent_for(x)\n\n"
               "def g(x):\n    def inner():\n        return ds.read_key(x)\n    return ComputerCall(x, None)\n\n"
               "def h(x):\n    '''agent_for(x) in a docstring'''\n    # session_agent(x)\n    return FolderCall(x)\n")
        got = problems(scan([("probe", ast.parse(src))]), allowed)
        self.assertEqual(got, [("not listed", "h", "FolderCall", 1, 0), ("not listed", "inner", "read_key", 1, 0)])
        more = src + "\ndef f2(x):\n    pass\n" + "\nX = agent_for(None)\n"
        got = problems(scan([("probe", ast.parse(more.replace("return agent_for(x)", "return agent_for(agent_for(x))")))]),
                       allowed)
        self.assertIn(("above the list", "f", "agent_for", 2, 1), got)
        self.assertIn(("not listed", "<module>", "agent_for", 1, 0), got)
        gone = problems(scan([("probe", ast.parse("def f(x):\n    return x\n"))]), {("f", "agent_for"): 1})
        self.assertEqual(gone, [("listed but gone", "f", "agent_for", 0, 1)])


if __name__ == "__main__":
    unittest.main()
