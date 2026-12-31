#!/usr/bin/env python3
"""XLI-860 (Phase 2 splitter, part A): every way the plugin program starts is listed (EPM XLS-12260: a start path
that does not load all parts breaks a split; EPM's own miss was a worker fork). Once XLI-764's `_part` loader exists,
each listed root runs the main file's top-level code with __file__ = the main file, so it loads every part; a new,
unlisted kind of start fails here until it is listed with how it loads the parts (ops/plans/xli-860-plan.md Plan v3).
- inventory(root): (hook commands, hook subcommands, start sites, scripts/ files, scripts/cli/ files) of the plugin
  under root. Hook entries come from hooks/hooks.json; start sites from every file of the program (test/plugin_source.py's
  plugin_trees: main and each part), per top-level statement name (def name or "<module>"), of each SITE kind below.
- kinds(n) gives every kind a node starts: "self-run" a list or tuple whose first item is sys.executable and a later
  item uses __file__; "os.<f>" a call of os.exec*, os.spawn*, os.posix_spawn*, os.fork, os.forkpty, os.system or
  os.popen; "load" a call of SourceFileLoader, spec_from_file_location or exec_module; "runpy" a call of run_path or
  run_module; "launcher text" a str constant holding "SourceFileLoader(" (the fixed launcher's text);
  "multiprocessing" an import of multiprocessing or concurrent.futures; "thread" a call of Thread; "subprocess" a call
  of subprocess.<f>; "-c child" a list or tuple holding the str "-c" whose first item is sys.executable or a str
  starting "python". SITE kinds are all but thread, subprocess and -c child (in the program those run in this process,
  or start the program only through a self-run site).
- child_kinds(root): the set of kinds over the program, every python file under test/ (fixtures left out) and tools/
  (*.py, or a first line "#!...python"), plus "shell" when a *.sh file or a "#!...sh" file is there. Each listed kind
  has a prototype proof in Plan v3 (K1-K8: the all-parts prototype started that way binds a moved name).
- test_real_roots_are_listed: the real plugin's inventory is exactly the pinned one below (12-09, base eeed7d54).
- test_real_child_kinds_are_listed: every kind used by the program, the tests and the tools is in CHILD_KINDS
  (runpy and multiprocessing are proven on the prototype but unused at base: named, so a first use passes).
- test_unlisted_root_is_caught, test_unlisted_child_kind_is_caught: made-up trees with one unlisted start each.
No network; the made-up trees live in a temp folder; the real script is read only through plugin_source."""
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

COMMANDS = [("python3", "${CLAUDE_PLUGIN_ROOT}/scripts/datastash"), ("python3", "${CLAUDE_PLUGIN_ROOT}/scripts/hookc")]
SUBCOMMANDS = ["agent-tool", "answer-check", "check", "end", "jobs hook", "listen", "prompt", "self-update", "session-start", "status-check",
               "time-per-card hook"]
SELF_RUN = ("_heal_kick _jobs_start _map_for_here _spawn_poller _spawn_starter _step_spawn _tpc_hook _waits_kick chat_auto_start cmd_self_update "
            "dds_auto_kick dds_rows_kick filemap_kick hook_server_kick mausbot_bridge_kick one_copy_kick outbox_kick probe_connector resend_unsent "
            "pt_dispatch save_own_status self_update_kick setup_row_kick skills_sync_kick start_check step_touch_hook "
            "tpc_install_kick").split()
STARTS = sorted([("self-run", f, 1) for f in SELF_RUN] + [("os.execve", "exec_into", 1), ("load", "_tab_pages", 3),
                                                          ("load", "_part", 1), ("launcher text", "<module>", 1)])
SCRIPTS = ["cli", "datastash", "hookc", "hours_count.py", "process-rules.json", "study_extract.py",  # XLI-1457: pinned, standalone
           "tab_pages.py"]
CLI = ["datastash"]
NOT_SITES = {"thread", "subprocess", "-c child"}
CHILD_KINDS = {  # kind: the Plan v3 prototype proof that a process started this way binds a moved name
    "self-run": "K1", "subprocess": "K1", "shell": "K1", "launcher text": "K2", "load": "K3", "-c child": "K3",
    "runpy": "K4", "os.execve": "K5", "os.fork": "K6", "thread": "K7", "multiprocessing": "K8"}
OS_STARTS = ("exec", "spawn", "posix_spawn")
OS_CALLS = {"fork", "forkpty", "system", "popen"}


def _uses_file(n):
    return any(isinstance(x, ast.Name) and x.id == "__file__" for x in ast.walk(n))


def _is_exe(n):
    return isinstance(n, ast.Attribute) and n.attr == "executable" and isinstance(n.value, ast.Name) and n.value.id == "sys"


def _name(f):
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def kinds(n):
    if isinstance(n, (ast.List, ast.Tuple)) and n.elts:
        if _is_exe(n.elts[0]) and any(map(_uses_file, n.elts[1:])):
            yield "self-run"
        first = n.elts[0]
        if any(isinstance(x, ast.Constant) and x.value == "-c" for x in n.elts) and (_is_exe(first) or (
                isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value.startswith("python"))):
            yield "-c child"
    if isinstance(n, ast.Call):
        f, name = n.func, _name(n.func)
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os" and \
                (f.attr.startswith(OS_STARTS) or f.attr in OS_CALLS):
            yield "os." + f.attr
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "subprocess":
            yield "subprocess"
        if name in ("SourceFileLoader", "spec_from_file_location", "exec_module"):
            yield "load"
        if name in ("run_path", "run_module"):
            yield "runpy"
        if name == "Thread":
            yield "thread"
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
        if any(m.split(".")[0] == "multiprocessing" or m.startswith("concurrent.futures") or m == "concurrent"
               for m in mods):
            yield "multiprocessing"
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
                for k in kinds(n):
                    if k not in NOT_SITES:
                        starts[k, getattr(top, "name", "<module>")] += 1
    return (sorted({(h["command"], h["args"][0]) for h in hooks}), sorted({" ".join(h["args"][1:]) for h in hooks}),
            sorted((k, w, c) for (k, w), c in starts.items()), _listing(os.path.join(plugin, "scripts")),
            _listing(os.path.join(plugin, "scripts", "cli")))


def _first_line(path):
    with open(path, "rb") as f:
        return f.readline(200)


def child_kinds(root=None):
    root = root or os.path.dirname(HERE)
    found = {k for _path, tree in ps.plugin_trees(root if root != os.path.dirname(HERE) else None)
             for n in ast.walk(tree) for k in kinds(n)}
    for top in ("test", "tools"):
        for d, dirs, files in os.walk(os.path.join(root, top)):
            dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", "fixtures"))
            for name in files:
                path = os.path.join(d, name)
                line = _first_line(path)
                if name.endswith(".sh") or (line.startswith(b"#!") and line.rstrip().endswith((b"sh", b"bash"))):
                    found.add("shell")
                elif name.endswith(".py") or (line.startswith(b"#!") and b"python" in line):
                    with open(path, "rb") as f:
                        found |= {k for n in ast.walk(ast.parse(f.read(), path)) for k in kinds(n)}
    return found


def _made_up(root, script):
    plugin = os.path.join(root, "plugins", "datastash")
    os.makedirs(os.path.join(plugin, "hooks"))
    os.makedirs(os.path.join(plugin, "scripts", "cli"))
    with open(os.path.join(plugin, "hooks", "hooks.json"), "w", encoding="utf-8") as f:
        json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python3",
                                                   "args": [COMMANDS[0][1], "end"]}]}]}}, f)
    with open(os.path.join(plugin, "scripts", "datastash"), "w", encoding="utf-8") as f:
        f.write(script)
    with open(os.path.join(plugin, "scripts", "cli", "datastash"), "w", encoding="utf-8") as f:
        f.write("# made up\n")


class Roots(unittest.TestCase):
    def test_real_roots_are_listed(self):
        got = inventory()
        self.assertEqual(got, (COMMANDS, SUBCOMMANDS, STARTS, SCRIPTS, CLI),
                         "a start path changed: list it in test_split_roots.py with how it loads every part")
        self.assertEqual(len(STARTS), 31)

    def test_real_child_kinds_are_listed(self):
        got = child_kinds()
        self.assertEqual(sorted(got - set(CHILD_KINDS)), [],
                         "a new kind of process or child start: prove it loads every part (Plan v3 K1-K8), then list it")
        self.assertEqual(sorted(set(CHILD_KINDS) - got), ["multiprocessing", "runpy"])  # proven, unused at base

    def test_unlisted_root_is_caught(self):
        root = tempfile.mkdtemp(prefix="xli860-roots-")
        self.addCleanup(shutil.rmtree, root, True)
        _made_up(root, "import os\nimport sys\n\n\ndef start_check():\n    return [sys.executable, __file__, 'a']\n\n\n"
                       "def new_worker():\n    os.execv(sys.executable, (sys.executable, os.path.realpath(__file__)))\n")
        hooks, subs, starts, _s, _c = inventory(root)
        self.assertEqual((hooks, subs), (COMMANDS[:1], ["end"]))
        self.assertEqual(sorted(set(starts) - set(STARTS)), [("os.execv", "new_worker", 1), ("self-run", "new_worker", 1)])

    def test_unlisted_child_kind_is_caught(self):
        root = tempfile.mkdtemp(prefix="xli860-kinds-")
        self.addCleanup(shutil.rmtree, root, True)
        _made_up(root, "import os\nimport threading\n\n\ndef worker():\n    if os.fork() == 0:\n        os._exit(0)\n"
                       "    threading.Thread(target=worker).start()\n")
        os.makedirs(os.path.join(root, "test", "fixtures"))
        os.makedirs(os.path.join(root, "tools"))
        with open(os.path.join(root, "test", "test_a.py"), "w", encoding="utf-8") as f:
            f.write("import sys\nfrom concurrent.futures import ProcessPoolExecutor\n"
                    "ARGV = [sys.executable, '-c', 'pass']\n")
        with open(os.path.join(root, "test", "fixtures", "test_b.py"), "w", encoding="utf-8") as f:
            f.write("import pty\npty.spawn(['x'])\nimport os\nos.posix_spawn('x', ['x'], {})\n")
        with open(os.path.join(root, "tools", "go"), "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env python3\nimport os\nos.system('true')\n")
        self.assertEqual(sorted(child_kinds(root)), ["-c child", "multiprocessing", "os.fork", "os.system", "thread"])
        self.assertEqual(sorted(child_kinds(root) - set(CHILD_KINDS)), ["os.system"])
        _hooks, _subs, starts, _s, _c = inventory(root)
        self.assertEqual(starts, [("os.fork", "worker", 1)])


if __name__ == "__main__":
    unittest.main()
