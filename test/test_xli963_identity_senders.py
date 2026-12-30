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
keep theirs.
XLI-1058 (6b slice B): the creators half. The scan also counts every call of _next_name( (a "-N" name maker) and
every Load of the names AGENT_REGISTER_PATH / AGENT_KEY_PATH / PICKUP_PATH (an ast.Name read anywhere, a call's
argument included; the assignments are Store and not counted; HOOK_PICKUP_PATH is another name), in a branch of its
own apart from the call branch. Their pairs are the scan after slice B (XLI-516's _replace_why_not / _heal_replace
pairs gone). MAX_PAIRS rose ONCE here, to the after-B count; every later slice only lowers it (slice C / 7p remove the
key-mode creators).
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
CALL_NAMES = ("agent_for", "read_key", "ComputerCall", "FolderCall", "session_agent", "_next_name")
LOAD_NAMES = ("AGENT_REGISTER_PATH", "AGENT_KEY_PATH", "PICKUP_PATH")  # XLI-1058: creators' routes, any read of the name
NAMES = CALL_NAMES + LOAD_NAMES
MAX_PAIRS = 106 + 17 - 5 + 1 + 1 + 1 + 1  # XLI-1058: 106 senders + 17 creator pairs after slice B; XLI-1432: +1 cmd_savings via ComputerCall (PM ruling, keyscan K1); XLI-1430: +1 cmd_kit via ComputerCall (PM ruling); XLI-1455: +1 cmd_engine_token via ComputerCall (PM ruling); it may only go down; XLI-1442: +1 est_who sign-in estimate read (PM ruling)
# XLI-1376: the five _next_name pairs left with _next_name (the plugin makes no -N agent names)


def scan(trees):
    """Counter {(function, name): uses} over [(path, tree)]: the innermost def around each use (<module> at the top
    level). Call branch: a call of a CALL_NAMES name, written as a bare name or as an attribute (x.read_key(...)).
    Name-Load branch (XLI-1058): a bare-name read of a LOAD_NAMES name (Store, a def's name and other names never)."""
    out = collections.Counter()

    def visit(node, fn):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(ch, ch.name)
                continue
            if isinstance(ch, ast.Call):
                f = ch.func
                name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if name in CALL_NAMES:
                    out[(fn, name)] += 1
            elif isinstance(ch, ast.Name) and isinstance(ch.ctx, ast.Load) and ch.id in LOAD_NAMES:
                out[(fn, ch.id)] += 1
            visit(ch, fn)
    for _path, tree in trees:
        visit(tree, "<module>")
    return out


def load_baseline():
    with open(BASELINE, encoding="utf-8") as f:
        raw = json.load(f)
    # notes are the "_about..." keys (XLI-1058: a name may start with "_", as _next_name does)
    return {(fn, name): n for name, fns in raw.items() if not name.startswith("_about") for fn, n in fns.items()}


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
        self.assertEqual(sorted(k for k in raw if not k.startswith("_about")), sorted(NAMES))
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

    def test_the_scan_catches_a_new_creator(self):
        """XLI-1058: _next_name( is counted as a call; the three routes as any Load of the bare name, apart from calls."""
        src = ("AGENT_REGISTER_PATH = '/r'\nAGENT_KEY_PATH = '/k'\nPICKUP_PATH = '/p'\nHOOK_PICKUP_PATH = '/h'\n"
               "PATHS = (AGENT_REGISTER_PATH, '/j')\n\n"
               "def f(name):\n    return _next_name(name)\n\n"
               "def g(tok):\n    api_json('POST', AGENT_KEY_PATH, tok)\n    return http('POST', PICKUP_PATH)\n\n"
               "def h():\n    '''_next_name(x) and AGENT_KEY_PATH in a docstring'''\n    # PICKUP_PATH\n"
               "    return HOOK_PICKUP_PATH\n")
        found = scan([("probe", ast.parse(src))])
        self.assertEqual(dict(found), {("<module>", "AGENT_REGISTER_PATH"): 1, ("f", "_next_name"): 1,
                                       ("g", "AGENT_KEY_PATH"): 1, ("g", "PICKUP_PATH"): 1})
        allowed = dict(found)
        self.assertEqual(problems(found, allowed), [])
        sixth = src + "\ndef k(name):\n    return _next_name(_next_name(name))\n\ndef m():\n    return AGENT_KEY_PATH\n"
        got = problems(scan([("probe", ast.parse(sixth))]), allowed)
        self.assertEqual(got, [("not listed", "k", "_next_name", 2, 0), ("not listed", "m", "AGENT_KEY_PATH", 1, 0)])

    def test_the_creators_half_lists_no_fresh_agent_maker(self):
        """XLI-1058: after slice B no pair of key heal's old fresh-agent path is listed, and the creators are listed.
        XLI-1376: _next_name is gone, so it is still scanned but has no pair (a new call of it fails as "not listed")."""
        allowed = load_baseline()
        self.assertEqual([k for k in allowed if k[0] in ("_replace_why_not", "_heal_replace")], [])
        self.assertEqual([k for k in allowed if k[1] == "_next_name"], [])
        for name in LOAD_NAMES:
            self.assertTrue([k for k in allowed if k[1] == name], name)


if __name__ == "__main__":
    unittest.main()
