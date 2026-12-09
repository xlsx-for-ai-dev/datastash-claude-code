#!/usr/bin/env python3
"""roots.py PLUGIN_DIR FN (XLI-764, split tools; stdlib only). Exit codes: 0 ok, 1 a check failed, 3 refused.

The roots check every move card re-runs (XLI-860 Plan v3 amendment 2, K1-K8; XLI-764 ruling 3): start the split
program once by each kind of process root and child listed in test/test_split_roots.py CHILD_KINDS, and show FN, a
function the card moved, is bound in that process from its part (its co_filename names scripts/parts/<p>.py). K1, K2
and K5's exec'd image run `version` (a full load of main and every listed part). PLUGIN_DIR is .../plugins/datastash;
HOME and TMPDIR are a temp folder; no network. Prints "roots: K<n> ok|FAIL rc <rc>: <what>" with up to 3 output lines
each, then "roots: ok (FN)" or "roots: FAIL <n> (FN)"."""
import os
import shutil
import subprocess
import sys
import tempfile

PART = "parts/"


def cases(plugin, fn):
    main = os.path.join(plugin, "scripts", "datastash")
    load = ("import importlib.machinery as m, importlib.util as u, os, sys\n"
            f"p = {main!r}\n"
            "l = m.SourceFileLoader('ds', p)\n"
            "ds = u.module_from_spec(u.spec_from_file_location('ds', p, loader=l))\n"
            "sys.modules['ds'] = ds\n"
            "l.exec_module(ds)\n"
            "def where(f):\n"
            "    return os.path.relpath(f.__code__.co_filename, os.path.dirname(p))\n"
            f"fn = ds.{fn}\n")
    py = sys.executable
    return [
        ("hook / self-run: python3 <main> version", [py, main, "version"], None),
        ("PATH launcher: python3 scripts/cli/datastash version", [py, os.path.join(plugin, "scripts", "cli",
                                                                                   "datastash"), "version"], None),
        ("python -c loader (SourceFileLoader in a -c child)", [py, "-c", load + "print('bound', callable(fn), where(fn))"],
         PART),
        ("runpy.run_path in a child", [py, "-c", f"import os, runpy\ng = runpy.run_path({main!r}, run_name='ds_runpy')\n"
                                                 f"print('bound', callable(g[{fn!r}]), os.path.relpath("
                                                 f"g[{fn!r}].__code__.co_filename, os.path.dirname({main!r})))"], PART),
        ("re-exec: exec_into(root, ['version']) from a loaded copy",
         [py, "-c", load + "print('before exec: bound', where(fn), flush=True)\n"
                           f"ds.exec_into({plugin!r}, ['version'])\nprint('exec failed')"], PART),
        ("os.fork after load", [py, "-c", load + "pid = os.fork()\nif pid == 0:\n"
                                                 "    print('child bound', callable(fn), where(fn), flush=True)\n"
                                                 "    os._exit(0)\nos.waitpid(pid, 0)\n"], PART),
        ("thread after load", [py, "-c", load + "import threading\nout = []\n"
                                                "t = threading.Thread(target=lambda: out.append(where(fn)))\n"
                                                "t.start(); t.join(); print('thread ran', out)"], PART),
        ("multiprocessing (fork context Pool)", [py, "-c", load + "import multiprocessing as mp\n"
                                                                  "with mp.get_context('fork').Pool(1) as pool:\n"
                                                                  "    print('worker', pool.apply(where, (fn,)))\n"], PART),
    ]


def main(argv):
    if len(argv) != 2 or not os.path.isfile(os.path.join(argv[0], "scripts", "datastash")) or \
            not argv[1].isidentifier():
        print("roots: refused: usage: roots.py PLUGIN_DIR FN (PLUGIN_DIR holds scripts/datastash; FN a name)")
        return 3
    plugin, fn = os.path.realpath(argv[0]), argv[1]
    home = tempfile.mkdtemp(prefix="roots-")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8",
           "CLAUDE_PLUGIN_ROOT": plugin}
    bad = 0
    try:
        for i, (what, cmd, need) in enumerate(cases(plugin, fn), 1):
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=home, timeout=120)
            out = [x for x in (p.stdout + p.stderr).splitlines() if x.strip()]
            ok = p.returncode == 0 and bool(out) and (need is None or any(need in x for x in out)) and \
                not any("exec failed" in x or "Traceback" in x for x in out)
            bad += not ok
            print(f"roots: K{i} {'ok' if ok else 'FAIL'} rc {p.returncode}: {what}")
            for x in out[:3]:
                print(f"roots:    | {x[:150]}")
    finally:
        shutil.rmtree(home, True)
    print(f"roots: ok ({fn})" if not bad else f"roots: FAIL {bad} ({fn})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
