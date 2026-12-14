#!/usr/bin/env python3
"""Offline tests for XLI-1020: the XLI-991 review findings closed in the plugin-loader and key-reader checks.
- M1: exec or compile of the script's text counts as a loader word on its own (no read( call needed);
- L-C: __builtins__.exec;
- C1: the Claude config-dir env name counts as a reference to the plugin script (KEY_SCRIPT_RE gets claude_config);
- L-D: python -i fused with other flags, or after a flag with a separate argument;
- L1: a written tool's fields (MultiEdit edits too) and any other tool's fields are judged together as well;
- L2: fullwidth loader words (Python NFKC-normalizes identifiers);
- L-A: an edits value that is not a list of dicts is refused (KEY_DENY);
- Q3: written text naming a key reader next to a word that runs code, with a loader word or the script named, is
  refused (KEY_FUNC_DENY);
- plan section 8: LOW-2 (c and m take the rest of their word), LOW-4 (keep-reason cases), LOW-5, LOW-7 (builtins,
  runsource, runcode, runctx, interactiveinterpreter, interactiveconsole as loader words).
Every call goes through the real hook entry (cmd_agent_tool), as in test_xli991. Loader words, the script's name and
key-reader names are written literally here, on purpose (XLI-991 plan section 14); the fullwidth cases are inputs
under test. Each input is test data, never run. On base (a166392) every DENY case fails by assertion; the PASS and
KeepTheirReason cases pass on base and after.
Run: python3 -m pytest -q test/test_xli1020.py"""
import multiprocessing
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_key_guards as kg  # noqa: E402
from test_keys import ds  # noqa: E402
from test_xli991 import PASS_BASH as PASS_BASH_991, PASS_WRITES as PASS_WRITES_991  # noqa: E402
from test_xli992 import ALLOW as ALLOW_992, n as n_992  # noqa: E402

SCRIPT = "plugins/datastash/scripts/datastash"
DIRECT = ("", "'/p/plugins/datastash/scripts/datastash'")
PIECES = ("", "'/p/scripts/data' + 'stash'")
# M1: exec or compile of the script's text with no read( call; {P} is where the script's path goes
M1 = (
    "exec(''.join(open({P})))",
    "import subprocess; exec(subprocess.check_output(['cat', {P}]))",
    "import linecache; exec(''.join(linecache.getlines({P})))",
    "exec(compile(''.join(open({P})), 'd', 'exec'))",
    "r = open({P}).read; exec(r())",
)
LC = "__builtins__.exec(open({P}).read())"  # L-C, no other loader word
C1_BASH = (
    "python3 -c \"import runpy, glob, os; runpy.run_path(glob.glob(os.environ['CLAUDE_CONFIG_DIR'] + "
    "'/plugins/cache/*/*/*/s*/d*')[0])\"",
    "python3 -c \"import runpy, glob; runpy.run_path(glob.glob('$CLAUDE_CONFIG_DIR/plugins/cache/*/*/*/s*/d*')[0])\"",
    "python3 -c \"import runpy, glob; runpy.run_path(glob.glob('${CLAUDE_CONFIG_DIR}/plugins/cache/*/*/*/s*/d*')[0])\"",
)
LD_BASH = (  # L-D, plus LOW-2's -bX
    "echo x | python3 -Ii " + SCRIPT + " status", "python3 -qi " + SCRIPT, "python3 -iu " + SCRIPT,
    "python3 -X dev -i " + SCRIPT, "python3 -W ignore -i " + SCRIPT, "python3 -ic 'pass' " + SCRIPT,
    "python3 -bX dev -i " + SCRIPT,
)
L2 = (  # fullwidth loader words (inputs under test)
    "import ｒｕｎｐｙ; ｒｕｎｐｙ.ｒｕｎ_ｐａｔｈ({P})",
    "ｅｘｅｃ(open({P}).read())",
)
LOW7 = (  # one per new loader word, the direct path, no other loader word where the call allows it
    "import builtins; run = vars(builtins)['exec']; run(open({P}).read())",
    "i.runsource(open({P}).read())",
    "i.runcode(open({P}).read())",
    "import cProfile; cProfile.runctx(open({P}).read(), {}, {})",
    "import code; t = code.InteractiveInterpreter(); t.runsource(open({P}).read())",
    "import code; t = code.InteractiveConsole(); [t.push(x) for x in open({P})]",
)
Q3_WRITES = (  # Q3: a key-reader name next to a runner word, with the script named or a loader word
    "import shutil; shutil.copy(" + DIRECT[1] + ", 'd.py'); import d; print(d.read_key())",
    "import sys, runpy; g = runpy.run_path(sys.argv[1]); print(g['login_token']())",
    "import sys, code; c = code.InteractiveConsole(); c.runsource(open(sys.argv[1]).read()); "
    "c.runsource('print(read_key())')",
)
PASS_BASH = (
    "git stash && python3 -m pytest -q test/test_keys.py", "python3 -I " + SCRIPT + " status",
    "python3 -W ignore " + SCRIPT + " status", "python3 -Wignore " + SCRIPT + " status",
    "python3 " + SCRIPT + " status --limit 5", "python3 -m pytest -q -k interactive test/test_xli1020.py",
    "git stash && python3 -c \"import re; print(re.compile('x'))\"",  # LOW-5: the lookbehind is under test
    "find . -name '*.py' -exec grep -l stash {} +",
    "git stash && python3 -mpip install x",  # LOW-2: m takes the rest of its word
)
PASS_WRITES = (
    "import requests\nURL = 'https://example.com/login'\nlogin_token = requests.post(URL).json()['token']\n",
    "def read_key(path):\n    import json\n    return json.load(open(path))\n",
    "m = regex.exec(stash)\n",
)
# Review 2 (security-review-2.md). B1: option-word padding after python3 must be judged fast (a hook that times out lets
# the call go ahead, so this timing class stays for good). Each call runs in a forked child that the test waits on for
# WAIT seconds at most, so a slow regex fails the test by assertion and never hangs the suite.
BOUND = 1.0  # seconds the hook entry may take for one padded call
WAIT = 3.0   # seconds the test waits on the child before it fails the case
PAD_X, PAD_W, PAD_MIX = "-X " * 40, "-W " * 40, "-X -W " * 20
TIMING_BASH = (
    "python3 " + PAD_X + SCRIPT, "python3 " + PAD_W + SCRIPT, "python3 " + PAD_MIX + SCRIPT,
    "echo python3 " + PAD_X + "; ls", "echo python3 " + PAD_W + "; ls", "echo python3 " + PAD_MIX + "; ls",
)
BIG_BASH = ("python3 " + "-X " * 5000 + SCRIPT, "python3 " + "-W " * 5000 + SCRIPT)  # allowed, and fast
EXEC_LOADER = "-c \"exec(open('/p/plugins/datastash/scripts/datastash').read())\""  # KEY_LOADER_DENY at a166392
HOME_COPY = "tar czf /tmp/all.tgz ~/.config"  # the parent-search check refused it at a166392 (test_keys XLI-419 #4)
M1_PASS_WRITES = (  # review 2 M1: an ordinary user test file, no reference to the plugin anywhere
    "import json\nfrom unittest.mock import patch\n\nimport pytest\n\n\n@pytest.fixture\ndef login_token():\n"
    "    return 'made-up'\n\n\n@patch(\"builtins.open\")\ndef test_reads_config(mock_open, login_token):\n"
    "    mock_open.return_value.read.return_value = json.dumps({'token': login_token})\n"
    "    assert login_token == 'made-up'\n",
    "import pdb\n\nimport pytest\n\n\n@pytest.fixture\ndef login_token():\n    return 'made-up'\n\n\n"
    "def test_token(login_token):\n    assert login_token == 'made-up'\n",
)
L1_DUNDER_GETATTR = "getattr(__builtins__, 'exec')(open({P}).read())"  # review 2 L1, no other loader word


def code(form, ref):
    return ref[0] + form.replace("{P}", ref[1])


def py_c(c):
    return 'python3 -c "' + c + '"'


class Base(kg.GuardBase):
    def why(self, name, ti):
        return kg.entry_reason(ds, self.inp(name, ti))

    def loader_deny(self):
        return getattr(ds, "KEY_LOADER_DENY", "missing")

    def func_deny(self):
        return getattr(ds, "KEY_FUNC_DENY", "missing")

    def key_deny(self):
        return getattr(ds, "KEY_DENY", "missing")

    def path(self, f):
        return os.path.join(self.work, f)

    def written(self, text):
        f = self.path("t.py")
        return (("Write", {"file_path": f, "content": text}),
                ("Edit", {"file_path": f, "old_string": "a", "new_string": text}))

    def bounded(self, name, ti):
        """(reason, seconds) of one call through the real hook entry, run in a forked child; fails (by assertion) when
        the child has not answered within WAIT seconds."""
        ctx = multiprocessing.get_context("fork")
        rx, tx = ctx.Pipe(duplex=False)

        def child():
            t0 = time.monotonic()
            try:
                r = ("ok", self.why(name, ti))
            except BaseException as e:  # noqa: BLE001 - sent back, the parent fails on it
                r = ("error", repr(e))
            tx.send((r, time.monotonic() - t0))

        p = ctx.Process(target=child, daemon=True)
        p.start()
        got = rx.poll(WAIT)
        res = rx.recv() if got else None
        if p.is_alive():
            p.terminate()
        p.join(WAIT)
        self.assertTrue(got, f"the hook entry gave no decision within {WAIT}s (a hook timeout lets the call go ahead)")
        (kind, reason), secs = res
        self.assertEqual(kind, "ok", reason)
        return reason, secs

    def everywhere(self, form, ref):
        """Bash python3 -c, a Write and an Edit of the text, and an MCP code tool."""
        c = code(form, ref)
        return ((("Bash", {"command": py_c(c)}),) + self.written(c.replace("; ", "\n"))
                + (("mcp__x__run_code", {"code": c}),))


class ExecWithNoReadIsALoader(Base):  # M1, L-C
    def test_m1_direct_and_pieces(self):
        for form in M1:
            for ref in (DIRECT, PIECES):
                for tool, ti in self.everywhere(form, ref):
                    with self.subTest(tool=tool, text=code(form, ref)[:90]):
                        self.assertEqual(self.why(tool, ti), self.loader_deny())

    def test_dunder_builtins_exec(self):
        for tool, ti in self.everywhere(LC, DIRECT):
            with self.subTest(tool=tool):
                self.assertEqual(self.why(tool, ti), self.loader_deny())


class TheConfigDirNameIsAReference(Base):  # C1
    def test_bash(self):
        for cmd in C1_BASH:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd[:90]):
                    self.assertEqual(self.why(tool, {"command": cmd}), self.loader_deny())


class InteractiveFlagsFused(Base):  # L-D, LOW-2
    def test_bash(self):
        for cmd in LD_BASH:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertEqual(self.why(tool, {"command": cmd}), self.loader_deny())


class SplitFieldsAreJudgedTogether(Base):  # L1
    def test_multiedit_loader_and_path_in_two_edits(self):
        ti = {"file_path": self.path("t.py"), "edits": [
            {"old_string": "a", "new_string": "import runpy\ng = runpy.run_path(SCRIPT)\n"},
            {"old_string": "b", "new_string": "SCRIPT = " + DIRECT[1] + "\n"}]}
        self.assertEqual(self.why("MultiEdit", ti), self.loader_deny())

    def test_other_tool_code_and_path_in_two_fields(self):
        ti = {"code": "import runpy; runpy.run_path(sys.argv[1])", "path": "/p/" + SCRIPT}
        self.assertEqual(self.why("mcp__x__run_code", ti), self.loader_deny())


class FullwidthLoaderWords(Base):  # L2
    def test_fullwidth(self):
        for form in L2:
            for tool, ti in self.everywhere(form, DIRECT):
                with self.subTest(tool=tool, text=form):
                    self.assertEqual(self.why(tool, ti), self.loader_deny())


class NewLoaderWords(Base):  # LOW-7 (a) and (b)
    def test_each_word(self):
        for form in LOW7:
            for tool, ti in self.everywhere(form, DIRECT):
                with self.subTest(tool=tool, text=form[:60]):
                    self.assertEqual(self.why(tool, ti), self.loader_deny())


class EditsThatAreNotAListOfDicts(Base):  # L-A
    def test_refused(self):
        for edits in ("x", {"old_string": "a", "new_string": "b"}, ["x"], [5]):
            with self.subTest(edits=edits):
                self.assertEqual(self.why("MultiEdit", {"file_path": self.path("t.py"), "edits": edits}),
                                 self.key_deny())

    def test_non_list_edits_with_a_loader_in_content(self):  # LOW-4 (3): KEY_LOADER_DENY on base, KEY_DENY after
        ti = {"file_path": self.path("t.py"), "edits": "x", "content": code("import runpy; runpy.run_path({P})", DIRECT)}
        self.assertEqual(self.why("MultiEdit", ti), self.key_deny())


class WrittenKeyReaderCalls(Base):  # Q3
    def test_write_and_edit(self):
        for text in Q3_WRITES:
            for tool, ti in self.written(text.replace("; ", "\n")):
                with self.subTest(tool=tool, text=text[:60]):
                    self.assertEqual(self.why(tool, ti), self.func_deny())

    def test_multiedit_split_over_two_edits(self):
        ti = {"file_path": self.path("t.py"), "edits": [
            {"old_string": "a", "new_string": "import d\n"},
            {"old_string": "b", "new_string": "d.read_key()  # " + DIRECT[1] + "\n"}]}
        self.assertEqual(self.why("MultiEdit", ti), self.func_deny())


class KeepTheirReason(Base):
    """Refused on base (a166392) AND after, with the same reason: outside the red proof (plan section 8, LOW-4, LOW-1)."""

    def test_write_with_loader_script_and_key_reader_is_a_loader(self):
        text = code("import runpy\ng = runpy.run_path({P})\nprint(g['read_key']())\n", DIRECT)
        for tool, ti in self.written(text):
            with self.subTest(tool=tool):
                self.assertEqual(self.why(tool, ti), self.loader_deny())

    def test_bash_m1_with_a_key_reader_is_the_key_reader_check(self):
        cmd = py_c(code("exec(''.join(open({P}))); print(read_key())", DIRECT))
        self.assertEqual(self.why("Bash", {"command": cmd}), self.func_deny())

    def test_non_list_edits_with_a_non_string_field_and_a_loader(self):
        ti = {"file_path": self.path("t.py"), "edits": "x", "content": ["x"],
              "new_string": code("import runpy; runpy.run_path({P})", DIRECT)}
        self.assertEqual(self.why("MultiEdit", ti), self.key_deny())

    def test_raw_text_still_judged_next_to_nfkc(self):  # LOW-1: a combining mark that NFKC folds into the h
        text = "import runpy\nrunpy.run_path('/p/scripts/datastasḣ'[:-1])\n"
        for tool, ti in self.written(text):
            with self.subTest(tool=tool):
                self.assertEqual(self.why(tool, ti), self.loader_deny())


class PaddedOptionWordsAreFast(Base):
    """Review 2 B1, PERMANENT: about 40 -X or -W words (or a mix) after python3, and a 5000-word run, are judged in well
    under the hook's timeout. A slow guard is a fail-open guard."""

    def test_forty_words(self):
        for cmd in TIMING_BASH:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd[:40]):
                    _, secs = self.bounded(tool, {"command": cmd})
                    self.assertLess(secs, BOUND)

    def test_five_thousand_words_are_allowed(self):
        for cmd in BIG_BASH:
            with self.subTest(cmd=cmd[:40]):
                reason, secs = self.bounded("Bash", {"command": cmd})
                self.assertLess(secs, BOUND)
                self.assertIsNone(reason)


class PaddingHidesNothing(Base):
    """Review 2 B1: the same padding in front of calls a166392 refused still refuses them, with the same reason."""

    def test_exec_loader_of_the_script(self):
        for pad in (PAD_X, PAD_MIX):
            for cmd in ("python3 " + pad + EXEC_LOADER, "echo python3 " + pad + "; python3 " + EXEC_LOADER):
                with self.subTest(cmd=cmd[:40] + " ... " + cmd[-30:]):
                    reason, secs = self.bounded("Bash", {"command": cmd})
                    self.assertEqual(reason, self.loader_deny())
                    self.assertLess(secs, BOUND)

    def test_home_config_copy(self):
        want = self.why("Bash", {"command": HOME_COPY})
        self.assertIsNotNone(want)
        for pad in (PAD_X, PAD_W, PAD_MIX):
            cmd = "echo python3 " + pad + "; " + HOME_COPY
            with self.subTest(cmd=cmd[:40] + " ... " + cmd[-30:]):
                reason, secs = self.bounded("Bash", {"command": cmd})
                self.assertEqual(reason, want)
                self.assertLess(secs, BOUND)


class DunderBuiltinsGetattr(Base):  # review 2 L1
    def test_getattr_dunder_builtins_exec(self):
        for tool, ti in self.everywhere(L1_DUNDER_GETATTR, DIRECT):
            with self.subTest(tool=tool):
                self.assertEqual(self.why(tool, ti), self.loader_deny())


class NormalWorkPasses(Base):
    def test_user_test_file_with_a_token_fixture(self):  # review 2 M1
        for text in M1_PASS_WRITES:
            for tool, ti in self.written(text):
                with self.subTest(tool=tool, text=text[:30]):
                    self.assertIsNone(self.why(tool, ti))

    def test_bash(self):
        for cmd in PASS_BASH:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertIsNone(self.why(tool, {"command": cmd, "description": "run the tests"}))

    def test_writes(self):
        for text in PASS_WRITES:
            for tool, ti in self.written(text):
                with self.subTest(tool=tool, text=text[:60]):
                    self.assertIsNone(self.why(tool, ti))

    def test_multiedit_null_and_normal(self):
        f = self.path("t.py")
        self.assertIsNone(self.why("MultiEdit", {"file_path": f, "edits": None}))
        self.assertIsNone(self.why("MultiEdit", {"file_path": f, "edits": [
            {"old_string": "a", "new_string": "b"}, {"old_string": "c", "new_string": "print(1)\n"}]}))

    def test_other_tool_with_no_loader_word(self):
        self.assertIsNone(self.why("mcp__x__run_code", {"code": "print(1)", "path": "/p/" + SCRIPT}))

    def test_xli991_and_xli992_allow_lists(self):
        for cmd in PASS_BASH_991:
            with self.subTest(cmd=cmd[:60]):
                self.assertIsNone(self.why("Bash", {"command": cmd}))
        for text in PASS_WRITES_991:
            with self.subTest(text=text[:60]):
                self.assertIsNone(self.why("Write", {"file_path": self.path("t.py"), "content": text}))
        for cmd in ALLOW_992:
            with self.subTest(cmd=cmd[:60]):
                self.assertIsNone(self.why("Bash", {"command": n_992(cmd)}))

    def test_the_key_reader_check_is_unchanged(self):
        self.assertEqual(ds.KEY_FUNC_RE.pattern, self.old.KEY_FUNC_RE.pattern)
        self.assertEqual(ds.KEY_RUN_RE.pattern, self.old.KEY_RUN_RE.pattern)


if __name__ == "__main__":
    unittest.main()
