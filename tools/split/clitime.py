"""(Freeze 1 Done-test, XLI-871): wall time of the PATH launcher
(scripts/cli/datastash, which keeps main's compiled code in __pycache__) and of a direct run (`python3 <main>`, as the
hooks run it), base vs prototype, `version` subcommand (read only, no network), alternating, after 2 warm-ups each.
Usage: clitime.py BASE_PLUGIN PROTO_PLUGIN [N]"""
import os
import statistics
import subprocess
import sys
import time

base, proto = (os.path.realpath(p) for p in sys.argv[1:3])
n = int(sys.argv[3]) if len(sys.argv) > 3 else 15
home = os.path.join(os.environ["TMPDIR"], "clitime-home")
os.makedirs(home, exist_ok=True)


def once(plugin, how):
    path = os.path.join(plugin, "scripts", "cli", "datastash") if how == "cli" else \
        os.path.join(plugin, "scripts", "datastash")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8",
           "CLAUDE_PLUGIN_ROOT": plugin}
    t = time.perf_counter()
    p = subprocess.run([sys.executable, path, "version"], capture_output=True, env=env, cwd=home)
    dt = time.perf_counter() - t
    if p.returncode:
        sys.exit(f"clitime: rc {p.returncode} {how} {plugin}")
    return dt


for how in ("cli", "direct"):
    got = {"base": [], "proto": []}
    for i in range(n + 2):
        order = (("base", base), ("proto", proto)) if i % 2 == 0 else (("proto", proto), ("base", base))
        for side, plugin in order:
            dt = once(plugin, how)
            if i >= 2:
                got[side].append(dt)
    mb, mp = statistics.median(got["base"]), statistics.median(got["proto"])
    print(f"clitime: {how}: median base {mb * 1000:.0f} ms, prototype {mp * 1000:.0f} ms, x{mp / mb:.2f} (n {n})")
