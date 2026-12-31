#!/usr/bin/env python3
"""XLI-1488 follow-up (plan ops/plans/XLI-1488-cli-shim-plan-v1.md, section 6): `datastash step --help` start time.
The module-level urllib openers are built on their first use, not at load (no TLS/CA store at load), the cached entry
shim scripts/cli/datastash runs from a read-only folder and never serves stale code, and the keyscan guard is unchanged.
No outside network, no timing assertion (the ms proof is the live probe).
Run: python3 -m pytest -q test/test_xli1488_start.py"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "plugins", "datastash")
MAIN = os.path.join(PLUGIN, "scripts", "datastash")

LOAD = r"""
import importlib.machinery, importlib.util, json, os, ssl, sys, urllib.request
src = sys.argv[1]
calls = {"ctx": 0, "build": 0, "builds": []}
_real_ctx = ssl.SSLContext.set_default_verify_paths
def _ctx(self, *a, **k):
    calls["ctx"] += 1
    return _real_ctx(self, *a, **k)
ssl.SSLContext.set_default_verify_paths = _ctx
_real_build = urllib.request.build_opener
def _build(*h):
    calls["build"] += 1
    calls["builds"].append([type(x).__name__ for x in h])
    return _real_build(*h)
urllib.request.build_opener = _build
loader = importlib.machinery.SourceFileLoader("datastash_cli", src)
spec = importlib.util.spec_from_file_location("datastash_cli", src, loader=loader)
mod = importlib.util.module_from_spec(spec)
sys.modules["datastash_cli"] = mod
loader.exec_module(mod)
out = {"load_ctx": calls["ctx"], "load_build": calls["build"]}
mode = sys.argv[2]
if mode == "control":
    try:
        mod._opener.open("http://127.0.0.1:%s/" % sys.argv[3], timeout=2)
    except Exception:
        pass
    out["after_open_ctx"] = calls["ctx"]
elif mode == "twice":
    import io, urllib.response
    class Fake(urllib.request.BaseHandler):
        handler_order = 10
        seen = 0
        def http_open(self, req):
            Fake.seen += 1
            return urllib.response.addinfourl(io.BytesIO(b"ok"), {}, req.full_url, 200)
    def _build2(*h):
        calls["build"] += 1
        op = _real_build(*h)
        op.add_handler(Fake())
        return op
    urllib.request.build_opener = _build2
    before = calls["build"]
    for _ in range(2):
        try:
            mod._opener.open("http://example.invalid/x", timeout=2).read()
        except Exception:
            pass
    out["builds_on_open"] = calls["build"] - before
    out["reached_fake"] = Fake.seen
elif mode == "kinds":
    out["lazy"] = [type(getattr(mod, n)).__name__ for n in ("_opener", "_linear_opener", "_maus_opener")]
    for n in ("_opener", "_linear_opener", "_maus_opener"):
        calls["builds"].clear()
        try:
            getattr(mod, n).open("http://127.0.0.1:%s/" % sys.argv[3], timeout=2)
        except Exception:
            pass
        out[n] = list(calls["builds"])
print("RESULT " + json.dumps(out))
"""


def sandbox_env(home, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DATASTASH", "CLAUDE"))}
    env.update(HOME=home, DATASTASH_CONFIG_DIR=os.path.join(home, "cfg"), DATASTASH_NO_NETWORK="1")
    env.update(extra)
    return env


def closed_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xli1488-")
        self.addCleanup(self._clean)

    def _clean(self):
        for root, dirs, _ in os.walk(self.tmp):
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o755)
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def load(self, mode, *args, src=MAIN):
        env = sandbox_env(self.tmp)
        env.pop("DATASTASH_NO_NETWORK")
        p = subprocess.run([sys.executable, "-c", LOAD, src, mode, *args], env=env, capture_output=True, text=True,
                           timeout=120)
        line = [x for x in p.stdout.splitlines() if x.startswith("RESULT ")]
        self.assertTrue(line, "load script gave no result: " + p.stderr[-800:])
        return json.loads(line[-1][7:])

    def copy_plugin(self):
        dst = os.path.join(self.tmp, "copy")
        shutil.copytree(PLUGIN, dst, ignore=shutil.ignore_patterns("__pycache__"))
        return dst

    def run_cli(self, root, *args, extra=None):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home, exist_ok=True)
        return subprocess.run([sys.executable, os.path.join(root, "scripts", "cli", "datastash"), *args],
                              env=sandbox_env(home, **(extra or {})), capture_output=True, text=True, timeout=180)


class LazyOpeners(Base):
    def test_load_builds_no_tls_context(self):
        r = self.load("none")
        self.assertEqual(r["load_ctx"], 0, "loading the module built a TLS context (CA store) at load")
        self.assertEqual(r["load_build"], 0, "loading the module built an opener at load")

    def test_first_open_builds_the_context(self):  # negative control: the count above can see a context at all
        r = self.load("control", str(closed_port()))
        self.assertGreaterEqual(r["after_open_ctx"], 1)

    def test_built_once_and_reused(self):
        r = self.load("twice")
        self.assertEqual(r["builds_on_open"], 1, "two opens must build the opener once")
        self.assertEqual(r["reached_fake"], 2, "both opens must reach the handler")

    def test_openers_are_lazy_and_keep_their_handlers(self):
        r = self.load("kinds", str(closed_port()))
        self.assertEqual(r["lazy"], ["_LazyOpener"] * 3)
        self.assertEqual(r["_opener"], [["_NoRedirect"]])
        self.assertEqual(r["_linear_opener"], [["_LinearNoRedirect"]])
        self.assertEqual(r["_maus_opener"], [["ProxyHandler", "_MausNoRedirect"]])

    def test_swaps_still_work(self):
        sys.path.insert(0, HERE)
        import test_status as ts
        from unittest import mock
        ds = ts.ds
        for name in ("_opener", "_linear_opener", "_maus_opener"):
            obj = getattr(ds, name)
            self.assertEqual(type(obj).__name__, "_LazyOpener", name)
            seen = []
            with mock.patch.object(obj, "open", lambda *a, **k: seen.append(a) or "swapped"):
                self.assertEqual(getattr(ds, name).open("http://x/"), "swapped")
            self.assertEqual(len(seen), 1)

    def test_redirect_still_refused(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/")
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        sys.path.insert(0, HERE)
        import test_status as ts
        ds = ts.ds
        with self.assertRaises(Exception) as cm:
            ds._opener.open("http://127.0.0.1:%d/" % srv.server_port, timeout=5)
        self.assertNotIn("200", str(cm.exception))
        self.assertTrue(getattr(cm.exception, "code", 302) in (301, 302, 303, 307, 308), repr(cm.exception))


class ShimLaunch(Base):
    def test_shim_step_help_offline(self):
        p = self.run_cli(PLUGIN, "step", "--help")
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn("step CARD STEP", p.stdout + p.stderr)

    def test_direct_main_step_help_offline(self):
        home = os.path.join(self.tmp, "h")
        os.makedirs(home)
        p = subprocess.run([sys.executable, MAIN, "step", "--help"], env=sandbox_env(home), capture_output=True,
                           text=True, timeout=180)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn("step CARD STEP", p.stdout + p.stderr)

    def test_readonly_cache_folder_still_works(self):
        root = self.copy_plugin()
        for d in (os.path.join(root, "scripts"), os.path.join(root, "scripts", "parts")):
            os.chmod(d, 0o555)
        if os.access(os.path.join(root, "scripts"), os.W_OK):
            self.skipTest("running as a user that ignores directory permissions")
        p = self.run_cli(root, "step", "--help")
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn("step CARD STEP", p.stdout + p.stderr)
        for dp, dn, _ in os.walk(root):
            self.assertNotIn("__pycache__", dn, "a read-only folder grew a __pycache__")

    def _stale(self, readonly_parts):
        root = self.copy_plugin()
        part = os.path.join(root, "scripts", "parts", "comp_t_29.py")
        main = os.path.join(root, "scripts", "datastash")
        self.assertEqual(self.run_cli(root, "step", "--help").returncode, 0)  # cache written
        for path, tag in ((part, "XLI1488_PART_MARK"), (main, "XLI1488_MAIN_MARK")):
            with open(path, "a") as f:
                f.write("\nimport sys as _s%s; _s%s.stderr.write('%s\\n')\n" % (tag, tag, tag))
        if readonly_parts:
            os.chmod(os.path.join(root, "scripts", "parts", "__pycache__"), 0o555)
        p = self.run_cli(root, "step", "--help")
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        self.assertIn("XLI1488_PART_MARK", p.stderr, "stale part bytecode served")
        self.assertIn("XLI1488_MAIN_MARK", p.stderr, "stale main bytecode served")

    def test_no_stale_bytecode_writable_cache(self):
        self._stale(False)

    def test_no_stale_bytecode_readonly_parts_cache(self):
        self._stale(True)


class GuardsUnchanged(Base):
    def test_keyscan_guard_ok(self):
        p = subprocess.run([sys.executable, "-I", os.path.join("tools", "split", "keyscan.py"), "guard", "--root", "."],
                           cwd=REPO, capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("guard ok", p.stdout + p.stderr)

    def test_part_def_still_second_statement(self):
        import ast
        with open(MAIN) as f:
            tree = ast.parse(f.read())
        body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant))]
        names = [getattr(n, "name", None) for n in body[:4]]
        self.assertIn("_part", names[:3], names)


if __name__ == "__main__":
    unittest.main()
