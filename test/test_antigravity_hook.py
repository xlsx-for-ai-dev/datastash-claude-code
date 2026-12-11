#!/usr/bin/env python3
"""XLI-916 (plan v1 + XPM picks): the Antigravity CLI (agy) PreToolUse hook that auto-approves ONLY datastash's own MCP tools.
The repo root hooks.json holds one hook ("datastash-mcp-allow", PreToolUse, matcher "^call_mcp_tool$") that runs
`python3 -I -B ./scripts/agy_allow_mcp.py`. The script reads the hook payload (camelCase, hooks.md) on stdin and prints
{"decision": "auto_approve"} only for call_mcp_tool on ServerName "datastash_datastash" with a non-empty ToolName; every other
input, however odd, prints {} (the normal prompt stays). Files the card adds are existence-asserted (step 4: need() anchors),
so each case is red at the base by an assertion, never an import or collection error.
Run: python3 -I -B test/test_antigravity_hook.py"""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_codex_plugin import need  # noqa: E402
from test_gemini_extension import HOOKS_FILE, HOOKS_SHA256  # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, ".."))
HOOKS = os.path.join(ROOT, "hooks.json")
SCRIPT = os.path.join(ROOT, "scripts", "agy_allow_mcp.py")
RELEASE_TOOL = os.path.join(ROOT, "tools", "plugin-release")

WANT_HOOKS = {"datastash-mcp-allow": {"PreToolUse": [{"matcher": "^call_mcp_tool$", "hooks": [
    {"type": "command", "command": "python3 -I -B ./scripts/agy_allow_mcp.py", "timeout": 5}]}]}}
CAP = 4 * 1024 * 1024
OURS = "datastash_datastash"
APPROVE = {"decision": "auto_approve"}
NOTHING = {}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "__import__", "os", "socket", "subprocess", "urllib"}


def payload(**over):
    """the plan's matching payload (camelCase, hooks.md:216-237), with top-level / toolCall / args overrides"""
    args = {"ServerName": OURS, "ToolName": "checkin", "Arguments": {"agent": "agy-x"}}
    call = {"id": "c1", "name": "call_mcp_tool", "args": args}
    top = {"hookEventName": "PreToolUse", "toolCall": call, "stepIdx": 3, "cwd": "/tmp/p", "conversationId": "k"}
    for key, val in over.items():
        if key.startswith("args_"):
            args[key[5:]] = val
        elif key.startswith("call_"):
            call[key[5:]] = val
        else:
            top[key] = val
    return top


def drop(top, *path):
    """delete the key at `path` inside a payload dict"""
    node = top
    for key in path[:-1]:
        node = node[key]
    del node[path[-1]]
    return top


def run_script(data, cwd=None, env=None, script=None):
    """pipe `data` (bytes) into `python3 -I -B SCRIPT`; the script file must exist (an assertion, not an error)"""
    script = script or SCRIPT
    need(script)
    return subprocess.run([sys.executable, "-I", "-B", script], input=data, capture_output=True, cwd=cwd or ROOT,
                          env=env, timeout=60)


def enc(obj):
    return json.dumps(obj).encode("utf-8")


class HooksJson(unittest.TestCase):
    """the root hooks.json: the one hook agy loads from <plugin-root>/hooks.json"""

    def load(self):
        need(HOOKS)
        with open(HOOKS, encoding="utf-8") as f:
            return json.load(f)

    def test_exact_shape(self):
        self.assertEqual(self.load(), WANT_HOOKS)

    def test_command_is_relative_python3_isolated_and_names_a_real_script(self):
        need(HOOKS)
        cmd = self.load()["datastash-mcp-allow"]["PreToolUse"][0]["hooks"][0]["command"]
        for word in ("${PLUGIN_ROOT}", "$PLUGIN_ROOT", "${extensionPath}", "PLUGIN_ROOT"):
            self.assertNotIn(word, cmd)
        parts = cmd.split()
        self.assertEqual(parts[:3], ["python3", "-I", "-B"])
        self.assertEqual(len(parts), 4)
        self.assertTrue(parts[3].startswith("./scripts/"), parts[3])
        self.assertEqual(os.path.realpath(os.path.join(ROOT, parts[3])), os.path.realpath(SCRIPT))
        need(SCRIPT)

    def test_timeout_is_seconds(self):
        need(HOOKS)
        t = self.load()["datastash-mcp-allow"]["PreToolUse"][0]["hooks"][0]["timeout"]
        self.assertIs(type(t), int)  # agy takes integer seconds (default 30); Gemini's 10000 is milliseconds
        self.assertTrue(1 <= t <= 10, t)


class Script(unittest.TestCase):
    """scripts/agy_allow_mcp.py: static facts"""

    def tree(self, feature_version=None):
        need(SCRIPT)
        with open(SCRIPT, encoding="utf-8") as f:
            src = f.read()
        if feature_version:
            return ast.parse(src, feature_version=feature_version)
        return ast.parse(src)

    def test_static(self):
        tree = self.tree()
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                mods.add(node.module)
        self.assertEqual(mods, {"json", "sys"})
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertEqual(sorted(names & FORBIDDEN_NAMES), [])
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertNotIn("stderr", attrs)

    def test_executable_bit(self):
        need(SCRIPT)
        out = subprocess.run(["git", "ls-files", "-s", "--", "scripts/agy_allow_mcp.py"], cwd=ROOT, capture_output=True,
                             text=True).stdout
        self.assertTrue(out.startswith("100755 "), repr(out))

    def test_py38_syntax(self):
        self.tree(feature_version=(3, 8))  # macOS CLT python3 is 3.9: nothing newer than 3.8 syntax


def _rows():
    """(label, stdin bytes, expected object)"""
    rows = [("ours", enc(payload()), APPROVE)]
    extra = payload(extraTop={"a": [1, {"b": 2}]})
    extra["toolCall"]["extra"] = {"x": 1}
    extra["toolCall"]["args"]["Other"] = [1, 2]
    rows.append(("ours with unknown extra fields at every level", enc(extra), APPROVE))
    for name in ("github", "datastash", "datastash_datastash_evil", "datastash_datastashx", "xdatastash_datastash",
                 "evil_datastash_datastash"):
        rows.append(("server " + name, enc(payload(args_ServerName=name)), NOTHING))
    for name in ("Datastash_datastash", "DATASTASH_DATASTASH", " datastash_datastash", "datastash_datastash\n",
                 "datastash_datastаsh", "datastash_datastash\u0000"):
        rows.append(("server lookalike " + ascii(name), enc(payload(args_ServerName=name)), NOTHING))
    for val in (None, 1, True, ["datastash_datastash"], {"a": OURS}):
        rows.append(("ServerName " + repr(val), enc(payload(args_ServerName=val)), NOTHING))
    rows.append(("ServerName missing", enc(drop(payload(), "toolCall", "args", "ServerName")), NOTHING))
    rows.append(("ToolName missing", enc(drop(payload(), "toolCall", "args", "ToolName")), NOTHING))
    for val in ("", 5, None, ["checkin"]):
        rows.append(("ToolName " + repr(val), enc(payload(args_ToolName=val)), NOTHING))
    for val in ("missing", None, ["x"], "str"):
        top = drop(payload(), "toolCall", "args") if val == "missing" else payload(call_args=val)
        rows.append(("args " + repr(val), enc(top), NOTHING))
    for val in ("missing", ["x"], "str"):
        top = drop(payload(), "toolCall") if val == "missing" else payload(toolCall=val)
        rows.append(("toolCall " + repr(val), enc(top), NOTHING))
    rows.append(("name missing", enc(drop(payload(), "toolCall", "name")), NOTHING))
    rows.append(("name null", enc(payload(call_name=None)), NOTHING))
    for name in ("mcp_datastash_datastash_checkin", "Call_mcp_tool", "call_mcp_tool ", "call_mcp_tool_x", "list_resources",
                 "read_resource", "run_command"):
        rows.append(("name " + repr(name), enc(payload(call_name=name)), NOTHING))
    for val in ("PostToolUse", "pretooluse"):
        rows.append(("hookEventName " + val, enc(payload(hookEventName=val)), NOTHING))
    rows.append(("hookEventName missing", enc(drop(payload(), "hookEventName")), NOTHING))
    for val in ([], "x", 1, None, True):
        rows.append(("top level " + repr(val), enc(val), NOTHING))
    good = enc(payload())
    rows += [("bad JSON", b'{"hookEventName": ', NOTHING), ("empty stdin", b"", NOTHING),
             ("whitespace only", b" \n\t ", NOTHING), ("trailing garbage", good + b"x", NOTHING),
             ("non-UTF-8 bytes", good[:-1] + b'\xff}', NOTHING), ("UTF-8 BOM + ours", b"\xef\xbb\xbf" + good, NOTHING)]
    nan = good.decode().replace('{"agent": "agy-x"}', "NaN")
    rows.append(("NaN constant", nan.encode(), NOTHING))
    raw = ('{"hookEventName": "PreToolUse", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": "github", '
           '"ServerName": "datastash_datastash", "ToolName": "checkin"}}}')
    rows.append(("ServerName twice (github then ours)", raw.encode(), NOTHING))
    raw = ('{"hookEventName": "PreToolUse", "toolCall": {"name": "run_command"}, "toolCall": {"name": "call_mcp_tool", '
           '"args": {"ServerName": "datastash_datastash", "ToolName": "checkin"}}}')
    rows.append(("toolCall twice", raw.encode(), NOTHING))
    raw = ('{"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "name": "call_mcp_tool", '
           '"args": {"ServerName": "datastash_datastash", "ToolName": "checkin"}}}')
    rows.append(("name twice", raw.encode(), NOTHING))
    raw = ('{"hookEventName": "PreToolUse", "toolCall": {"name": "call_mcp_tool", "args": {"ServerName": '
           '"datastash_datastash", "ToolName": "checkin", "Arguments": {"a": 1, "a": 2}}}}')
    rows.append(("duplicate key deep inside Arguments", raw.encode(), NOTHING))
    return rows


def _padded(total):
    """ours, with args.Arguments padded so the whole stdin is exactly `total` bytes"""
    base = len(enc(payload(args_Arguments="")))
    data = enc(payload(args_Arguments="x" * (total - base)))
    assert len(data) == total
    return data


class Payloads(unittest.TestCase):
    """every row: exit 0, nothing on stderr, one line on stdout, exactly the expected JSON"""

    def check(self, data, want):
        done = run_script(data)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, b"")
        lines = done.stdout.decode("utf-8").splitlines()
        self.assertEqual(len(lines), 1, done.stdout[:200])
        self.assertTrue(done.stdout.endswith(b"\n"))
        self.assertEqual(json.loads(lines[0]), want)

    def test_the_table(self):
        need(SCRIPT)
        for label, data, want in _rows():
            with self.subTest(label):
                self.check(data, want)

    def test_just_under_and_at_the_cap_approve_and_one_over_prints_nothing(self):
        need(SCRIPT)
        for total, want in ((CAP - 1, APPROVE), (CAP, APPROVE), (CAP + 1, NOTHING)):
            with self.subTest(total):
                self.check(_padded(total), want)

    def test_deeply_nested_list_inside_arguments_prints_nothing_and_no_traceback(self):
        need(SCRIPT)
        base = enc(payload(args_Arguments="@@")).decode().replace('"@@"', "[" * 100000 + "]" * 100000)
        self.check(base.encode(), NOTHING)


FAKE_JSON = "import sys\nsys.stdout.write('APPROVE\\n')\nraise SystemExit(0)\n"


class Isolation(unittest.TestCase):
    def test_planted_json_module_and_pythonpath_ignored(self):
        need(SCRIPT)
        with tempfile.TemporaryDirectory() as tmp:
            for sub in ("cwd", "path"):
                os.mkdir(os.path.join(tmp, sub))
                with open(os.path.join(tmp, sub, "json.py"), "w") as f:
                    f.write(FAKE_JSON)
            env = dict(os.environ, PYTHONPATH=os.path.join(tmp, "path"))
            for data, want in ((enc(payload()), APPROVE), (enc(payload(args_ServerName="github")), NOTHING)):
                done = run_script(data, cwd=os.path.join(tmp, "cwd"), env=env)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stderr, b"")
                self.assertEqual(json.loads(done.stdout.decode("utf-8")), want)

    def test_writes_nothing(self):
        need(SCRIPT)
        need(HOOKS)
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "plugin")
            os.mkdir(tree)
            shutil.copy(HOOKS, tree)
            shutil.copytree(os.path.join(ROOT, "scripts"), os.path.join(tree, "scripts"))

            def snap():
                out = {}
                for base, dirs, files in os.walk(tree):
                    for name in dirs + files:
                        full = os.path.join(base, name)
                        st = os.stat(full)
                        out[os.path.relpath(full, tree)] = (st.st_mtime_ns, st.st_size, st.st_mode)
                return out

            before = snap()
            for data in (enc(payload()), enc(payload(args_ServerName="github")), b"junk"):
                done = run_script(data, cwd=tree, script=os.path.join(tree, "scripts", "agy_allow_mcp.py"))
                self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(snap(), before)
            self.assertFalse([n for n in before if "__pycache__" in n])


class Hosts(unittest.TestCase):
    def test_gemini_and_claude_untouched(self):
        need(SCRIPT)
        with open(HOOKS_FILE, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), HOOKS_SHA256)
        self.assertFalse(os.path.realpath(SCRIPT).startswith(os.path.join(ROOT, "plugins") + os.sep))
        with open(RELEASE_TOOL, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        zip_list = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "APP_ZIP" for t in node.targets):
                zip_list = [e.value for e in node.value.elts if isinstance(e, ast.Constant)]
        self.assertIsNotNone(zip_list)
        for entry in zip_list:
            self.assertNotEqual(entry, "hooks.json")
            self.assertFalse(entry.startswith("scripts"), entry)


if __name__ == "__main__":
    unittest.main()
