#!/usr/bin/env python3
"""XLI-764: the real `_part` loader (loader only; ops/plans/xli-764-plan.md Plan v1 and XPM rulings 12-09 (v1)).
`_part(name)` is the main script's first statement after its module docstring. It runs scripts/parts/NAME.py in the
main script's globals, only when parts/MANIFEST lists NAME (read once per process: strip, skip blank and # lines, each
a new [A-Za-z0-9_-]+ name); an unlisted name or a missing or bad MANIFEST raises RuntimeError "datastash: part NAME is
not listed in scripts/parts/MANIFEST" and the program stops (ruling 1). Parts sit next to the REAL main file (never
cwd or argv[0]), are compiled with their own path, and their bytecode is cached in parts/__pycache__ by
SourceFileLoader.get_code (ruling 2). `__file__` is never rebound. This card ships no `_part("...")` line, no parts
folder and no MANIFEST (ruling 4) and gives `_part` one row in tools/arch/out/place.tsv (ruling 5).
- Fixture tests: a made-up main = a docstring, the real script's `_part` source (cut by ast), then made-up lines; run
  as `python3 <main>` in a child (HOME and TMPDIR in a temp folder). Every edge case of the plan's "Edge cases".
- Real move: a copy of plugins/datastash (no parts folder) whose main script is the one at PINNED (`git show`, never
  read by path; XLI-871 B1), with its `_part` def swapped for the live one, and component M moved by
  tools/split/planner.py plan + tools/split/move.py area (the landed tools, unchanged); the copy's `version` equals the
  original's, a moved function is bound from parts/comp_m.py, and the committed tools/split/behave.py (B1-B5, ruling 3)
  and tools/split/roots.py (K1-K8) pass. So it proves the live loader on a real move however far the split has gone.
  One more test asserts PINNED's `_part` def text equals the live one, so a loader change is seen (XLI-871 ruling 1).
- Parts layout (XLI-871 ruling 2): MANIFEST's names == main's `_part("...")` calls in order == the part files
  `git ls-files` lists (MANIFEST aside), read through plugin_source's doors; all three empty before Freeze 1.
Missing names are red by existence asserts (step 4: the land check freezes this file, so no stubs). No network."""
import ast
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "plugins", "datastash")
MAIN = os.path.join(PLUGIN, "scripts", "datastash")
TOOLS = os.path.join(REPO, "tools", "split")
BEHAVE = os.path.join(TOOLS, "behave.py")
ROOTS = os.path.join(TOOLS, "roots.py")
NOT_LISTED = "is not listed in scripts/parts/MANIFEST"
PINNED = "4fab9cda837e25b456c2a266e7b860b5d7facbf1"  # XLI-871 B1: the stack head before Freeze 1 (XLI-764 on it)
# XLI-871 batch 1 delta P1: MANIFEST's names at Freeze 1's latest batch end (plan section 3); later batches extend it.
FREEZE1_PARTS = ["comp_h", "comp_m", "comp_a", "comp_a_2", "comp_a_3", "comp_a_4", "comp_h_2", "comp_h_3", "comp_h_4",
                 "comp_h_5", "comp_h_6", "comp_a_5", "comp_a_6", "comp_a_7", "comp_a_8", "comp_a_9", "comp_h_7",
                 "comp_h_8", "comp_h_9", "comp_h_10", "comp_a_10", "comp_a_29", "comp_r", "comp_s", "comp_s_2", "comp_s_3",
                 "comp_s_4", "comp_s_5", "comp_p", "comp_p_2", "comp_p_3", "comp_p_4", "comp_n", "comp_n_2", "comp_i",
                 "comp_i_2", "comp_h_11", "comp_h_12", "comp_h_13", "comp_h_14", "comp_h_15", "comp_h_16", "comp_h_17",
                 "comp_h_18", "comp_h_19", "comp_h_20", "comp_h_21", "comp_h_22", "comp_h_23", "comp_s_6", "comp_s_7",
                 "comp_t", "comp_t_2", "comp_t_3", "comp_a_11", "comp_a_12", "comp_a_13", "comp_l", "comp_l_2",
                 "comp_g", "comp_t_4", "comp_l_3", "comp_t_5", "comp_t_6", "comp_a_14", "comp_a_30", "comp_a_15", "comp_t_7",
                 "comp_t_8", "comp_t_9", "comp_l_4", "comp_g_2", "comp_t_10", "comp_t_11", "comp_a_16", "comp_a_26", "comp_n_3",
                 "comp_n_4", "comp_n_5", "comp_n_6", "comp_n_7", "comp_q", "comp_a_17", "comp_a_18", "comp_a_19",
                 "comp_a_20", "comp_a_27", "comp_n_8", "comp_p_5", "comp_g_3", "comp_p_6", "comp_p_7", "comp_i_3", "comp_i_4",
                 "comp_q_2", "comp_q_3", "comp_g_4", "comp_q_4", "comp_t_12", "comp_t_13", "comp_t_14", "comp_t_15",
                 "comp_t_16", "comp_s_8", "comp_s_9", "comp_s_10", "comp_s_11", "comp_s_12", "comp_s_13", "comp_s_14",
                 "comp_s_15", "comp_s_16", "comp_a_21", "comp_a_22", "comp_a_23", "comp_f", "comp_f_2", "comp_f_3",
                 "comp_f_4", "comp_f_5", "comp_u", "comp_u_2", "comp_u_3", "comp_s_17", "comp_n_9", "comp_n_10", "comp_person_step",
                 "comp_i_5", "comp_i_6", "comp_i_7", "comp_i_8", "comp_i_9", "comp_i_10", "comp_i_11", "comp_i_12",
                 "comp_i_13", "comp_i_14", "comp_i_15", "comp_n_11", "comp_n_12", "comp_n_13", "comp_n_14",
                 "comp_n_15", "comp_e", "comp_e_2", "comp_e_3", "comp_e_4", "comp_burn_1", "comp_burn_2", "comp_e_5", "comp_e_6", "comp_e_7",
                 "comp_e_8", "comp_e_9", "comp_e_10", "comp_e_11", "comp_h_24", "comp_e_12", "comp_e_13", "comp_p_8",
                 "comp_p_9", "comp_r_2", "comp_i_16", "comp_i_17", "comp_t_17", "comp_t_18", "comp_t_19", "comp_a_24",
                 "comp_a_25",
                 "comp_t_20", "comp_t_21", "comp_t_22", "comp_linear_hook", "comp_h_25", "comp_id_1",
                 "comp_g_5", "comp_g_6", "comp_g_7", "comp_t_23", "comp_t_24", "comp_t_25", "comp_t_26", "comp_t_27", "comp_t_28", "comp_t_29", "comp_t_30", "comp_t_31", "comp_savings", "comp_kit", "comp_engine_token"]
sys.path.insert(0, HERE)  # -I leaves the test folder off the path
from plugin_source import PluginSourceError, plugin_files, plugin_source, plugin_trees  # noqa: E402


def real_tree():
    text = plugin_source()
    return text, ast.parse(text)


def loader_source():
    """The real script's `_part` def, exactly as written (None if the script has none)."""
    text, tree = real_tree()
    for st in tree.body:
        if isinstance(st, ast.FunctionDef) and st.name == "_part":
            return "".join(text.splitlines(True)[st.lineno - 1:st.end_lineno])
    return None


def pinned_main():
    """(text, error, old): the main script at PINNED from git in this repo, its `_part` def swapped for the live one;
    old is PINNED's own `_part` def text."""
    p = subprocess.run(["git", "-C", REPO, "show", PINNED + ":plugins/datastash/scripts/datastash"],
                       capture_output=True, timeout=120)
    if p.returncode != 0:
        return None, "git show %s failed: %s" % (PINNED, p.stderr.decode("utf-8", "replace")), None
    text, live = p.stdout.decode("utf-8"), loader_source()
    st = next((s for s in ast.parse(text).body if isinstance(s, ast.FunctionDef) and s.name == "_part"), None)
    if st is None or live is None:
        return None, "no top-level _part at %s or in the live script" % PINNED, None
    lines = text.splitlines(True)
    old = "".join(lines[st.lineno - 1:st.end_lineno])
    return "".join(lines[:st.lineno - 1]) + live + "".join(lines[st.end_lineno:]), "", old


class Fixture(unittest.TestCase):
    """A made-up program in a temp folder with the real loader."""

    def setUp(self):
        self.src = loader_source()
        self.assertIsNotNone(self.src, "plugins/datastash/scripts/datastash defines no top-level _part (XLI-764 D1)")
        self.tmp = tempfile.mkdtemp(prefix="part-loader-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.main = self.prog("prog")

    def prog(self, where, body='X = 1\n_part("a")\nprint("A", A, "X", X, "file", __file__ == FILE0, "doc", __doc__)\n',
             loader=True):
        scripts = os.path.join(self.tmp, where, "scripts")
        os.makedirs(scripts, exist_ok=True)
        main = os.path.join(scripts, "datastash")
        with open(main, "w", encoding="utf-8") as f:
            f.write('"""Fixture doc."""\n' + (self.src if loader else "") + "import os as _o\nFILE0 = __file__\n" + body)
        return main

    def parts(self, main, files, manifest="a\n"):
        folder = os.path.join(os.path.dirname(main), "parts")
        os.makedirs(folder, exist_ok=True)
        if manifest is not None:
            with open(os.path.join(folder, "MANIFEST"), "w", encoding="utf-8") as f:
                f.write(manifest)
        for name, text in files.items():
            with open(os.path.join(folder, name + ".py"), "w", encoding="utf-8") as f:
                f.write(text)
        return folder

    def run_main(self, main=None, flags=(), env=None, cwd=None, argv0=None):
        e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home, "TMPDIR": self.tmp, "LANG": "C.UTF-8"}
        e.update(env or {})
        return subprocess.run([sys.executable, *flags, argv0 or main or self.main], capture_output=True, text=True,
                              env=e, cwd=cwd or self.home, timeout=120)

    def pyc(self, folder):
        cache = os.path.join(folder, "__pycache__")
        return sorted(os.listdir(cache)) if os.path.isdir(cache) else []


class Loads(Fixture):
    def test_listed_part_runs_in_main_globals_and_file_doc_stay(self):
        self.parts(self.main, {"a": "A = X + 41\ndef fa():\n    return A\n"})
        p = self.run_main()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.split(), ["A", "42", "X", "1", "file", "True", "doc", "Fixture", "doc."])

    def test_part_is_compiled_with_its_own_path_and_globals_are_main(self):
        self.parts(self.main, {"a": "A = 1\ndef fa():\n    return 1\n"})
        self.prog("prog", 'X = 1\n_part("a")\nprint(fa.__code__.co_filename)\nprint(fa.__globals__ is globals())\n')
        p = self.run_main()
        self.assertEqual(p.returncode, 0, p.stderr)
        got = p.stdout.splitlines()
        self.assertEqual(got[0], os.path.join(os.path.realpath(os.path.dirname(self.main)), "parts", "a.py"))
        self.assertEqual(got[1], "True")

    def test_no_call_and_no_parts_folder_is_a_no_op(self):
        self.prog("prog", 'print("ran", callable(_part))\n')
        p = self.run_main()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ran True"), p.stderr)

    def test_parts_come_from_the_real_main_folder_not_cwd_or_argv0(self):
        self.parts(self.main, {"a": "A = 7\n"})
        decoy = self.prog("decoy", "")
        self.parts(decoy, {"a": "A = 999\n"})
        link_dir = os.path.join(self.tmp, "decoy", "scripts")
        link = os.path.join(link_dir, "linked")
        os.symlink(self.main, link)
        p = self.run_main(argv0=link, cwd=link_dir)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("A 7 ", p.stdout)

    def test_manifest_read_once_per_process(self):
        folder = self.parts(self.main, {"a": "A = 1\n", "b": "B = 2\n"}, "# parts\n\na\n  b  \n")
        self.prog("prog", '_part("a")\nopen(%r, "w").write("a\\n")\n_part("b")\nprint("B", B)\n'
                  % os.path.join(folder, "MANIFEST"))
        p = self.run_main()
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "B 2"), p.stderr)


class FailsClosed(Fixture):
    def stops(self, p, want=NOT_LISTED):
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("A ", p.stdout)  # nothing after the call ran
        self.assertIn(want, p.stderr)

    def test_no_parts_folder_called_stops(self):
        p = self.run_main()
        self.stops(p)
        self.assertIn("RuntimeError: datastash: part a " + NOT_LISTED, p.stderr)

    def test_missing_manifest_stops(self):
        self.parts(self.main, {"a": "A = 1\n"}, manifest=None)
        self.stops(self.run_main())

    def test_empty_manifest_stops(self):
        self.parts(self.main, {"a": "A = 1\n"}, manifest="")
        self.stops(self.run_main())

    def test_bad_manifest_stops(self):
        for bad in ("a\na\n", "a\nb c\n", "a\n../x\n", "a.py\n", b"a\n\xff\n"):
            with self.subTest(manifest=bad):
                folder = self.parts(self.main, {"a": "A = 1\n"}, manifest=None)
                with open(os.path.join(folder, "MANIFEST"), "wb") as f:
                    f.write(bad if isinstance(bad, bytes) else bad.encode())
                self.stops(self.run_main())

    def test_unlisted_name_called_stops(self):
        self.parts(self.main, {"a": "A = 1\n", "b": "B = 1\n"}, manifest="b\n")
        self.stops(self.run_main())

    def test_unlisted_part_file_is_never_loaded(self):
        self.parts(self.main, {"a": "A = 1\n", "zz_stray": "raise SystemExit('STRAY RAN')\n"})
        p = self.run_main()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("STRAY", p.stdout + p.stderr)

    def test_listed_part_file_missing_raises(self):
        self.parts(self.main, {}, manifest="a\n")
        self.stops(self.run_main(), "FileNotFoundError")

    def test_part_that_raises_propagates_naming_the_part(self):
        self.parts(self.main, {"a": "A = 1\nraise ValueError('boom in a')\n"})
        p = self.run_main()
        self.stops(p, "ValueError: boom in a")
        self.assertIn(os.path.join("parts", "a.py") + '", line 2', p.stderr)


class Cache(Fixture):
    def test_bytecode_is_cached_in_parts_pycache_and_recompiled_when_stale(self):
        folder = self.parts(self.main, {"a": "A = 1\n"})
        self.assertEqual(self.run_main().returncode, 0)
        self.assertEqual(self.pyc(folder), ["a.cpython-%d%d.pyc" % sys.version_info[:2]])
        with open(os.path.join(folder, "a.py"), "w", encoding="utf-8") as f:
            f.write("A = 12345\n")
        p = self.run_main()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("A 12345 ", p.stdout)

    def test_no_write_with_dash_B_or_env_and_no_error(self):
        for flags, env in (((("-B",)), None), ((), {"PYTHONDONTWRITEBYTECODE": "1"})):
            with self.subTest(flags=flags, env=env):
                folder = self.parts(self.main, {"a": "A = 3\n"})
                shutil.rmtree(os.path.join(folder, "__pycache__"), True)
                p = self.run_main(flags=flags, env=env)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("A 3 ", p.stdout)
                self.assertEqual(self.pyc(folder), [])

    def test_unwritable_parts_folder_compiles_without_error(self):
        if os.geteuid() == 0:
            self.fail("run as a normal user: root ignores the folder mode this test relies on")
        folder = self.parts(self.main, {"a": "A = 4\n"})
        os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, folder, 0o755)
        p = self.run_main()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("A 4 ", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(folder, "__pycache__")))


class RealScript(unittest.TestCase):
    def test_part_is_the_first_statement_after_the_docstring(self):
        _text, tree = real_tree()
        self.assertIsInstance(tree.body[0], ast.Expr)
        self.assertIsInstance(tree.body[0].value, ast.Constant)
        self.assertIsInstance(tree.body[0].value.value, str, "the script starts with its module docstring")
        self.assertIsInstance(tree.body[1], ast.FunctionDef, "statement 2 is not a def")
        self.assertEqual(tree.body[1].name, "_part")

    def test_manifest_part_calls_and_git_listed_part_files_agree(self):
        try:
            files, trees = plugin_files(), plugin_trees()
        except PluginSourceError as e:
            self.fail("plugin_source refuses the parts layout: %s" % e)
        manifest = [os.path.basename(p)[:-len(".py")] for p in files[1:]]
        found = sorted((n for n in ast.walk(trees[0][1]) if isinstance(n, ast.Call)
                        and getattr(n.func, "id", None) == "_part"), key=lambda n: (n.lineno, n.col_offset))
        calls = [getattr(n.args[0], "value", None) if n.args else None for n in found]
        p = subprocess.run(["git", "-C", REPO, "ls-files", "-z", "--", "plugins/datastash/scripts/parts"],
                           capture_output=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        rel = [f[len("plugins/datastash/scripts/parts/"):] for f in p.stdout.decode("utf-8").split("\0") if f]
        py = sorted(f[:-len(".py")] for f in rel if f.endswith(".py") and "/" not in f)
        self.assertEqual(calls, manifest, "main's _part(...) calls in order vs MANIFEST's names")
        self.assertEqual(py, sorted(manifest), "git-listed scripts/parts/*.py vs MANIFEST's names")
        self.assertEqual(sorted(f for f in rel if f != "MANIFEST" and not (f.endswith(".py") and "/" not in f)), [],
                         "git-listed files in scripts/parts that are neither MANIFEST nor a part")
        self.assertEqual("MANIFEST" in rel, bool(manifest), "MANIFEST is git-listed exactly when parts exist")

    def test_freeze1_batch_end_part_list(self):
        try:
            files = plugin_files()
        except PluginSourceError as e:
            self.fail("plugin_source refuses the parts layout: %s" % e)
        manifest = [os.path.basename(p)[:-len(".py")] for p in files[1:]]
        self.assertEqual(manifest, FREEZE1_PARTS,
                         "MANIFEST's names vs XLI-871 batch 4's end part list (plan section 3); later batch writers "
                         "extend FREEZE1_PARTS in their own test commit")

    def test_part_has_one_row_in_place_tsv(self):
        with open(os.path.join(REPO, "tools", "arch", "out", "place.tsv"), encoding="utf-8") as f:
            rows = [line.split("\t") for line in f.read().splitlines()]
        self.assertEqual(len([r for r in rows if r[0] == "_part"]), 1, "tools/arch/out/place.tsv has no _part row")


class Behave(Fixture):
    """tools/split/behave.py BASE HEAD on made-up programs: the same code with and without one part."""

    def pair(self, head_extra=""):
        self.assertTrue(os.path.isfile(BEHAVE), "tools/split/behave.py is missing (XLI-764 ruling 3)")
        body_a = "A = X + 1\ndef fa(v=(1, 2)):\n    return A + v[0]\nREG = [fa]\n"
        base = self.prog("base", "X = 1\n" + body_a + "Z = fa()\n", loader=False)
        head = self.prog("head", "X = 1\n_part(\"a\")\n" + head_extra + "Z = fa()\n")
        self.parts(head, {"a": body_a})
        e = dict(os.environ, TMPDIR=self.tmp, HOME=self.home)
        return subprocess.run([sys.executable, "-I", BEHAVE, base, head], capture_output=True, text=True, env=e,
                              timeout=300)

    def test_same_program_moved_into_a_part_is_ok(self):
        p = self.pair()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("behave: B1 globals: base", p.stdout)
        self.assertIn("only in head ['_part']", p.stdout)
        self.assertIn("behave: B5 first-binding order", p.stdout)
        self.assertTrue(p.stdout.rstrip().endswith("behave: ok"), p.stdout)

    def test_an_extra_global_or_a_changed_value_fails(self):
        for extra in ("NEW = 1\n", "X = 2\n"):
            with self.subTest(extra=extra):
                p = self.pair(extra)
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                self.assertIn("behave: FAIL", p.stdout)


class RealMove(unittest.TestCase):
    """Component M moved by the landed planner and move.py in a temp copy of the plugin whose main script is PINNED's
    with the live loader (XLI-871 B1: the live script has no M run left once Freeze 1 batch 1 lands)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="part-move-")
        cls.base = os.path.join(cls.tmp, "base", "datastash")
        cls.head = os.path.join(cls.tmp, "head", "datastash")
        cls.pinned, cls.pin_error, cls.pinned_loader = pinned_main()
        for d in (cls.base, cls.head):
            shutil.copytree(PLUGIN, d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "parts"))
            if cls.pinned is not None:
                with open(os.path.join(d, "scripts", "datastash"), "w", encoding="utf-8") as f:
                    f.write(cls.pinned)
        cls.env = dict(os.environ, TMPDIR=cls.tmp, HOME=os.path.join(cls.tmp, "home"))
        os.makedirs(cls.env["HOME"])
        main = os.path.join(cls.head, "scripts", "datastash")
        plan = os.path.join(cls.tmp, "M.json")
        cls.plan = None if cls.pinned is None else subprocess.run(
            [sys.executable, "-I", os.path.join(TOOLS, "planner.py"), "plan", "--script", main, "--place",
             os.path.join(REPO, "tools", "arch", "out", "place.tsv"), "--baseline",
             os.path.join(REPO, "test", "old_key_ratchet_baseline.json"), "--component", "M", "--name", "comp_m",
             "--out", plan], capture_output=True, text=True, env=cls.env, timeout=600)
        cls.moves = []
        if cls.plan is not None and cls.plan.returncode == 0:
            with open(plan, encoding="utf-8") as f:
                runs = json.load(f)["runs"]
            for r in sorted(runs, key=lambda r: -r["start"]):
                cls.moves.append(subprocess.run(
                    [sys.executable, "-I", os.path.join(TOOLS, "move.py"), "area", "--script", main, "--start",
                     str(r["start"]), "--end", str(r["end"]), "--name", r["part"], "--log",
                     os.path.join(cls.tmp, r["part"] + ".log")], capture_output=True, text=True, env=cls.env,
                    timeout=600))
        cls.moved = None
        part = os.path.join(cls.head, "scripts", "parts", "comp_m.py")
        if os.path.isfile(part):
            with open(part, encoding="utf-8") as f:
                cls.moved = next((st.name for st in ast.parse(f.read()).body if isinstance(st, ast.FunctionDef)), None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self.assertIsNotNone(loader_source(), "plugins/datastash/scripts/datastash defines no top-level _part")
        self.assertIsNotNone(self.pinned, self.pin_error)
        self.assertEqual(self.plan.returncode, 0, self.plan.stdout + self.plan.stderr)
        self.assertTrue(self.moves and all(m.returncode == 0 for m in self.moves),
                        [m.stdout + m.stderr for m in self.moves])
        self.assertIsNotNone(self.moved, "parts/comp_m.py holds no function")

    def run_tool(self, *argv):
        return subprocess.run([sys.executable, "-I", *argv], capture_output=True, text=True, env=self.env,
                              cwd=self.env["HOME"], timeout=600)

    def test_pinned_and_live_loader_texts_are_equal(self):
        self.assertEqual(self.pinned_loader, loader_source(),
                         "the live _part def differs from PINNED's (%s): RealMove proves the live loader, so a loader "
                         "change must be seen and ruled (XLI-871 ruling 1)" % PINNED)

    def test_moved_copy_runs_version_like_the_original(self):
        a = self.run_tool(os.path.join(self.base, "scripts", "datastash"), "version")
        b = self.run_tool(os.path.join(self.head, "scripts", "datastash"), "version")
        self.assertEqual((b.returncode, b.stdout), (a.returncode, a.stdout), b.stderr)
        self.assertTrue(os.path.isdir(os.path.join(self.head, "scripts", "parts", "__pycache__")))

    def test_behave_base_vs_moved_copy_is_ok(self):
        self.assertTrue(os.path.isfile(BEHAVE), "tools/split/behave.py is missing")
        p = self.run_tool(BEHAVE, os.path.join(self.base, "scripts", "datastash"),
                          os.path.join(self.head, "scripts", "datastash"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("behave: B1 doc: same", p.stdout)
        self.assertIn("only in head []; only in base []", p.stdout)
        self.assertTrue(p.stdout.rstrip().endswith("behave: ok"), p.stdout)

    def test_roots_k1_to_k8_bind_the_moved_function(self):
        self.assertTrue(os.path.isfile(ROOTS), "tools/split/roots.py is missing (XLI-764 ruling 3)")
        p = self.run_tool(ROOTS, self.head, self.moved)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for k in range(1, 9):
            self.assertIn(f"roots: K{k} ok", p.stdout)
        self.assertIn("parts/comp_m.py", p.stdout)
        self.assertIn(f"roots: ok ({self.moved})", p.stdout)


if __name__ == "__main__":
    unittest.main()
