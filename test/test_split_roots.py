#!/usr/bin/env python3
"""XLI-860 (Phase 2 splitter, part A): every way the plugin program starts is listed (EPM XLS-12260: a start path
that does not load all parts breaks a split; EPM's own miss was a worker fork). Once XLI-764's `_part` loader exists,
each listed root runs the main file's top-level code with __file__ = the main file, so it loads every part; a new,
unlisted kind of start fails here until it is listed with how it loads the parts (ops/plans/xli-860-plan.md Plan v2).
- inventory(root): (hook commands, hook subcommands, self-start sites, scripts/ files, scripts/cli/ files) of the
  plugin under root. Hook entries come from hooks/hooks.json; self-start sites from every file of the program
  (test/plugin_source.py's plugin_trees: main and each part), per top-level statement name (def name or "<module>"):
  "self-run" a list or tuple whose first item is sys.executable and a later item uses __file__; "os.exec*" a call of
  os.execv/execve/execl...; "load" a SourceFileLoader call; "launcher text" a str constant holding
  "SourceFileLoader(" (the fixed launcher's text).
- test_real_roots_are_listed: the real plugin's inventory is exactly the pinned one below (12-09, base eeed7d54).
- test_unlisted_root_is_caught: a made-up plugin with one listed and one unlisted self-run reports the unlisted one.
No network; the made-up plugin lives in a temp folder; the real script is read only through plugin_source."""
import ast
import collections
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin_source as ps  # noqa: E402

COMMANDS = [("python3", "${CLAUDE_PLUGIN_ROOT}/scripts/datastash")]
SUBCOMMANDS = ["agent-tool", "check", "end", "jobs hook", "listen", "prompt", "self-update", "status-check",
               "time-per-card hook"]
SELF_RUN = ("_heal_kick _jobs_start _map_for_here _spawn_poller _spawn_starter _tpc_hook _waits_kick chat_auto_start cmd_self_update "
            "dds_auto_kick dds_rows_kick mausbot_bridge_kick one_copy_kick outbox_kick probe_connector resend_unsent "
            "save_own_status self_update_kick setup_row_kick skills_sync_kick start_check step_touch_hook "
            "tpc_install_kick").split()
STARTS = sorted([("self-run", f, 1) for f in SELF_RUN] + [("os.execve", "exec_into", 1), ("load", "_tab_pages", 1),
                                                          ("launcher text", "<module>", 1)])
SCRIPTS = ["cli", "datastash", "hours_count.py", "tab_pages.py"]
CLI = ["datastash"]


def _uses_file(n):
    return any(isinstance(x, ast.Name) and x.id == "__file__" for x in ast.walk(n))


def _is_exe(n):
    return isinstance(n, ast.Attribute) and n.attr == "executable" and isinstance(n.value, ast.Name) and n.value.id == "sys"


def _kinds(n):
    if isinstance(n, (ast.List, ast.Tuple)) and n.elts and _is_exe(n.elts[0]) and any(map(_uses_file, n.elts[1:])):
        yield "self-run"
    if isinstance(n, ast.Call):
        f = n.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os" and \
                f.attr.startswith("exec"):
            yield "os." + f.attr
        if (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")) == "SourceFileLoader":
            yield "load"
    if isinstance(n, ast.Constant) and isinstance(n.value, str) and "SourceFileLoader(" in n.value:
        yield "launcher text"


def _listing(path):
    return sorted(n for n in os.listdir(path) if n not in ("parts", "__pycache__"))


def inventory(root=None):
    plugin = os.path.join(root or os.path.dirname(HERE), "plugins", "datastash")
    with open(os.path.join(plugin, "hooks", "hooks.json"), encoding="utf-8") as f:
        hooks = [h for ev in json.load(f)["hooks"].values() for m in ev for h in m["hooks"]]
    starts = collections.Counter()
    for _path, tree in ps.plugin_trees(root):
        for top in tree.body:
            for n in ast.walk(top):
                for k in _kinds(n):
                    starts[k, getattr(top, "name", "<module>")] += 1
    return (sorted({(h["command"], h["args"][0]) for h in hooks}), sorted({" ".join(h["args"][1:]) for h in hooks}),
            sorted((k, w, c) for (k, w), c in starts.items()), _listing(os.path.join(plugin, "scripts")),
            _listing(os.path.join(plugin, "scripts", "cli")))


class Roots(unittest.TestCase):
    def test_real_roots_are_listed(self):
        got = inventory()
        self.assertEqual(got, (COMMANDS, SUBCOMMANDS, STARTS, SCRIPTS, CLI),
                         "a start path changed: list it in test_split_roots.py with how it loads every part")
        self.assertEqual(len(STARTS), 26)

    def test_unlisted_root_is_caught(self):
        root = tempfile.mkdtemp(prefix="xli860-roots-")
        self.addCleanup(shutil.rmtree, root, True)
        plugin = os.path.join(root, "plugins", "datastash")
        os.makedirs(os.path.join(plugin, "hooks"))
        os.makedirs(os.path.join(plugin, "scripts", "cli"))
        with open(os.path.join(plugin, "hooks", "hooks.json"), "w", encoding="utf-8") as f:
            json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3",
                                                       "args": [COMMANDS[0][1], "end"]}]}]}}, f)
        with open(os.path.join(plugin, "scripts", "datastash"), "w", encoding="utf-8") as f:
            f.write("import os\nimport sys\n\n\ndef start_check():\n    return [sys.executable, __file__, 'a']\n\n\n"
                    "def new_worker():\n    os.execv(sys.executable, (sys.executable, os.path.realpath(__file__)))\n")
        with open(os.path.join(plugin, "scripts", "cli", "datastash"), "w", encoding="utf-8") as f:
            f.write("# made up\n")
        hooks, subs, starts, _s, _c = inventory(root)
        self.assertEqual((hooks, subs), (COMMANDS, ["end"]))
        self.assertEqual(sorted(set(starts) - set(STARTS)), [("os.execv", "new_worker", 1), ("self-run", "new_worker", 1)])


if __name__ == "__main__":
    unittest.main()
