#!/usr/bin/env python3
"""XLI-1507: `datastash` start-up speed. Module-level regexes compile on first use, not at load (plan
ops/plans/XLI-1507-plan.md, section g). Each check loads the program in a fresh python with a throwaway HOME and no network.
Run: python3 -m pytest -q test/test_xli1507_start.py"""
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "plugins", "datastash")
SCRIPTS = os.path.join(PLUGIN, "scripts")
MAIN = os.path.join(SCRIPTS, "datastash")
SHIM = os.path.join(SCRIPTS, "cli", "datastash")

LOAD = r"""
import importlib.machinery, importlib.util, json, re, sys, string, importlib as _il
src, mode = sys.argv[1], sys.argv[2]
orig_compile = re.compile
calls = []
loaded = {"mod": None}
def spy(*a, **k):
    m = loaded["mod"]
    if m is not None and sys._getframe(1).f_globals is m.__dict__:
        calls.append(a[0] if a else "")
    return orig_compile(*a, **k)
re.compile = spy
loader = importlib.machinery.SourceFileLoader("datastash_cli", src)
spec = importlib.util.spec_from_file_location("datastash_cli", src, loader=loader)
mod = importlib.util.module_from_spec(spec)
loaded["mod"] = mod
sys.modules["datastash_cli"] = mod
out = {"stopped": False}
try:
    loader.exec_module(mod)
except RuntimeError as e:
    out["stopped"] = True
    out["err"] = str(e)[:200]
out["load_calls"] = len(calls)
out["compile_same_fn"] = re.compile is spy
re.compile = orig_compile
out["compile_restored"] = re.compile is orig_compile
if mode == "count":
    pass
elif mode == "control":
    p = mod.PICKUP_TOOL_RE
    n0 = len(calls)
    re.compile = spy
    p.fullmatch("mcp__x__ledger_agent_key")
    n1 = len(calls)
    p.fullmatch("mcp__x__ledger_agent_key")
    n2 = len(calls)
    re.compile = orig_compile
    out["first_use_calls"], out["second_use_calls"] = n1 - n0, n2 - n1
elif mode == "walk":
    seen, pats, stack, lazy = set(), [], [], []
    for v in list(mod.__dict__.values()):
        stack.append((v, 0))
    while stack:
        v, d = stack.pop()
        if id(v) in seen:
            continue
        seen.add(id(v))
        if type(v).__name__ == "_LazyPattern":
            lazy.append(v)
        elif d < 2 and isinstance(v, (list, tuple, set, frozenset)):
            stack.extend((x, d + 1) for x in v)
        elif d < 2 and isinstance(v, dict):
            stack.extend((x, d + 1) for x in list(v.values()) + list(v.keys()))
    bad = []
    for p in lazy:
        eager = orig_compile(*p._args)
        if (p.pattern, p.flags) != (eager.pattern, eager.flags):
            bad.append(repr(p._args)[:80])
    out["lazy"], out["mismatch"] = len(lazy), bad
elif mode == "restored":
    out["re_is_module"] = mod.re is re
    exec("_r = re.compile('a+b')", mod.__dict__)
    out["compiled_is_pattern"] = isinstance(mod.__dict__["_r"], re.Pattern)
    _il.reload(string)
    out["string_pat_is_pattern"] = isinstance(string.Template.pattern, re.Pattern)
elif mode == "uses":
    out["rule_pattern"] = mod.RULE_NAME_RE.pattern
    m = mod.KEY_FUNC_RE.search("x = read_main_key(a)")
    out["key_func"] = m.group(0) if m else None
print("@@" + json.dumps(out))
"""


def load(src, mode, home):
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_CACHE_HOME=os.path.join(home, ".cache"),
               PYTHONDONTWRITEBYTECODE="1")
    for k in list(env):
        if k.startswith("DATASTASH") or k.startswith("LEDGER"):
            del env[k]
    p = subprocess.run([sys.executable, "-c", LOAD, src, mode], capture_output=True, text=True, env=env, cwd=home, timeout=120)
    line = [x for x in p.stdout.splitlines() if x.startswith("@@")]
    if not line:
        raise AssertionError("no result: rc=%s stderr=%s" % (p.returncode, p.stderr[-800:]))
    return json.loads(line[-1][2:])


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="x1507-")
        self.addCleanup(shutil.rmtree, self.home, True)


class LoadTime(Base):
    def test_1_no_regex_compiles_at_load(self):
        r = load(MAIN, "count", self.home)
        self.assertFalse(r["stopped"], r)
        self.assertEqual(r["load_calls"], 0, "the program compiled %d patterns while loading" % r["load_calls"])

    def test_1b_pattern_compiles_once_on_first_use(self):
        r = load(MAIN, "control", self.home)
        self.assertEqual(r["load_calls"], 0)
        self.assertEqual(r["first_use_calls"], 1)
        self.assertEqual(r["second_use_calls"], 0)

    def test_2_every_lazy_pattern_matches_eager(self):
        r = load(MAIN, "walk", self.home)
        self.assertGreaterEqual(r["lazy"], 250)
        self.assertEqual(r["mismatch"], [])


class NothingLeaks(Base):
    def test_3_re_module_untouched(self):
        r = load(MAIN, "count", self.home)
        self.assertTrue(r["compile_same_fn"], "re.compile was replaced after the load")
        self.assertTrue(r["compile_restored"])
        r = load(MAIN, "restored", self.home)
        self.assertTrue(r["string_pat_is_pattern"])

    def test_3b_stopped_load_leaves_re_alone(self):
        work = os.path.join(self.home, "scripts")
        shutil.copytree(SCRIPTS, work, ignore=shutil.ignore_patterns("__pycache__"))
        man = os.path.join(work, "parts", "MANIFEST")
        with open(man) as f:
            names = f.read().splitlines()
        names.remove("comp_a_3")
        with open(man, "w") as f:
            f.write("\n".join(names) + "\n")
        r = load(os.path.join(work, "datastash"), "count", self.home)
        self.assertTrue(r["stopped"], r)
        self.assertTrue(r["compile_same_fn"])
        good = load(MAIN, "count", self.home)
        self.assertEqual(good["load_calls"], 0)

    def test_4_module_re_restored_after_load(self):
        r = load(MAIN, "restored", self.home)
        self.assertTrue(r["re_is_module"])
        self.assertTrue(r["compiled_is_pattern"])


class Uses(Base):
    def test_5_attribute_and_search_uses_work(self):
        r = load(MAIN, "uses", self.home)
        self.assertEqual(r["rule_pattern"], r"([A-Za-z][A-Za-z0-9]*-\d+):")
        self.assertEqual(r["key_func"], "read_main_key")


class Budget(Base):
    def test_6_step_help_p50_under_150ms(self):
        cores = os.cpu_count() or 1
        if os.getloadavg()[0] > cores / 2:
            self.skipTest("box too busy for a timing check")
        env = dict(os.environ, HOME=self.home)
        cmd = [sys.executable, SHIM, "step", "--help"]
        subprocess.run(cmd, capture_output=True, env=env, cwd=self.home)
        ts = []
        for _ in range(15):
            t = time.perf_counter()
            subprocess.run(cmd, capture_output=True, env=env, cwd=self.home)
            ts.append((time.perf_counter() - t) * 1000)
        self.assertLess(statistics.median(ts), 150, "p50 %.0f ms" % statistics.median(ts))


if __name__ == "__main__":
    unittest.main()
