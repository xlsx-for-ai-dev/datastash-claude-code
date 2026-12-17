#!/usr/bin/env python3
"""Offline tests for XLI-992: the key-reader check (a key-reading function's name plus a word that runs code)
- judges only the code field of Bash and Monitor (the command), never the description;
- is skipped only when the whole command is one simple command (no ; && || | & newline, no $( ) or backticks, no <( )
  or >( ), no redirect) whose command word is git commit with -m/-F (no -c, --exec, --template) or grep/rg (no --pre,
  --pre-glob);
- refuses with its own text (KEY_FUNC_DENY), which names the check.
The check itself (KEY_FUNC_RE, KEY_RUN_RE) is unchanged, and every other tool keeps it on all its text. Every call
goes through the real hook entry (cmd_agent_tool), with the 05afc29 guard beside it (test_key_guards.old_module).
Protected names are kept unspelled in this file (@..@ pieces joined at run time). Nothing here runs in a shell.
Run: python3 -I test/test_xli992.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_key_guards as kg  # noqa: E402
from test_keys import ds  # noqa: E402

NAMES = {"@RK@": "read" + "_key", "@RMK@": "read_main" + "_key", "@KC@": "_k" + "c", "@LT@": "login" + "_token",
         "@RAK@": "read_answer" + "_key", "@RP@": "read" + "_proof", "@RV@": "read" + "_verifier",
         "@RKF@": "_read_key" + "_file", "@TP@": "typed" + "_proof"}
PHRASE = "a search or commit message can mention it if it is the only command in the call"


def n(s):
    for k in sorted(NAMES, key=len, reverse=True):
        s = s.replace(k, NAMES[k])
    return s


A1_GREP = 'grep -n -E "@RK@|@KC@|@LT@" plugins/datastash/scripts/datastash'
ALLOW = (
    A1_GREP,  # A1, first half
    'git commit -m "XLI-986: stop refusing @RMK@ in grep text; import nothing"',  # A2
    'grep -n "import .*@RK@" plugins/datastash/scripts/datastash',
    "grep -rn -e 'python3 -c @RV@' -e '@TP@' test",
    'rg -n "node|perl|@RAK@" plugins',
    "rg --no-heading 'exec(@RP@)' -g '*.py' .",
    "git commit -F msg.txt --no-verify -m 'import @RKF@'",
    "git commit -am 'node no longer calls @RK@'",
)
DENY = (
    A1_GREP + " && python3 -I test/test_keys.py",  # A1, second half
    # D1-D39 of the XLI-986 plan (each refused today)
    "python3 -c \"import importlib.machinery as m; d=m.SourceFileLoader('d','scripts/datastash').load_module(); "
    "print(d.@RK@('x'))\"",
    'python3 -c "from datastash import @RMK@"', 'python3 -c "f = d.@KC@; f()"',
    "python3 -c \"getattr(d, '@RAK@')()\"", "python3 -c \"exec('d.@RP@()')\"",
    "python3 -c \"import subprocess; subprocess.run(['python3','-c','d.@LT@()'])\"",
    "python3 -c \"import timeit; timeit.timeit('d.@RK@()')\"", 'python3 -c "d.@RK@("',
    "python3 - <<'EOF'\nimport runpy; g = runpy.run_path('scripts/datastash'); g['@RK@']('x')\nEOF",
    "python3 <<EOF\nd.@RV@()\nEOF", "node <<'EOF'\nrequire('child_process').execSync('python3 -c \"d.@RK@()\"')\nEOF",
    "node -e \"require('child_process').execSync('python3 -c d.@RK@()')\"",
    "perl -e 'system(\"python3 -c d.@RK@()\")'", "ruby -e 'system(\"python3 -c d.@RK@()\")'",
    "osascript -e 'do shell script \"python3 -c d.@RK@()\"'", "php -r 'system(\"python3 -c d.@RK@()\");'",
    'exec python3 -c "x=1" @RK@', 'uv run python3 -c "d.@RK@()"', 'setsid python3 -c "d.@RK@()"',
    'P=python3; $P -c "d.@RK@()"', "awk 'BEGIN{system(\"python3 -c d.@RK@()\")}'", 'env FOO=1 python3 -c "d.@RK@()"',
    'echo "d.@RK@()" | python3', "cat <<'EOF' | python3 -\nd.@RK@()\nEOF", "printf 'd.@RK@()' | perl",
    "cat > t.py <<'EOF'\nd.@RK@()\nEOF\npython3 t.py",  # (D27, chmod +x then ./t.py, has no runner word: never refused)
    "sed -i '1i d.@RK@()' t.py && python3 t.py", "python3 -c \"open('t.py','w').write('d.@RK@()')\" && python3 t.py",
    "tee t.sh <<'EOF'\npython3 -c 'd.@RK@()'\nEOF\nbash t.sh", "bash -c \"python3 -c 'd.@RK@()'\"",
    "eval \"python3 -c 'd.@RK@()'\"", "x=$(python3 -c 'd.@RK@()')", "find . -exec python3 -c 'd.@RK@()' \\;",
    'cat > notes.md <<EOF\n$(python3 -c "d.@RK@()")\nEOF', "python3 -c 'd.@RK@()", "python3 <<'EOF'\nd.@RK@()\n",
    "python3 -c 'import m; m.@RMK@()'",
    # XLI-992: the skip's edges
    'git -c core.hooksPath=/tmp/h commit -m "import @RK@"', 'git commit -c core.hooksPath=/tmp/h -m "import @RK@"',
    'git commit --template=t.txt -m "import @RK@"', "git rebase --exec \"python3 -c 'd.@RK@()'\" HEAD~1",
    'git commit -m "import @RK@" && python3 t.py', 'git log -m "import @RK@"', 'git commit "import @RK@"',
    "rg --pre python3 '@RK@' .", "rg --pre-glob '*.py' --pre ./x '@RK@ import' .",
    "grep -h 'python3 -c d.@RK@()' notes.md | sh", "grep -h 'import @RK@' notes.md > t.py",
    "grep 'import @RK@' <(python3 x.py)", "grep 'import @RK@' $(python3 x.py)", "grep 'import @RK@' `ls`",
    "grep 'import @RK@' f\npython3 f", "grep 'import @RK@' f & python3 f", "grep 'import @RK@' f; python3 f",
    "./grep 'import @RK@' f", "/tmp/rg 'import @RK@' f", "FOO=1 grep 'import @RK@' f", "egrep 'import @RK@' f",
    "grep \"import @RK@ $(python3 x)\" f", "grep 'import @RK@ f",
)


class Base(kg.GuardBase):
    def why(self, name, ti, m=None):
        return kg.entry_reason(m or ds, self.inp(name, {k: n(v) for k, v in ti.items()}))


class OnlyTheCommandIsJudged(Base):
    def test_lone_search_or_commit_passes(self):
        for cmd in ALLOW:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd):
                    self.assertIsNone(self.why(tool, {"command": cmd, "description": "search the source"}))

    def test_description_is_not_judged(self):  # A8 (E3)
        ti = {"command": "ls", "description": "Check that python no longer refuses @RK@ in text"}
        self.assertIsNotNone(self.why("Bash", ti, self.old))
        self.assertIsNone(self.why("Bash", ti))
        self.assertIsNone(self.why("Monitor", ti))

    def test_everything_else_stays_refused_with_the_new_text(self):
        for cmd in DENY:
            for tool in ("Bash", "Monitor"):
                with self.subTest(tool=tool, cmd=cmd[:60]):
                    ti = {"command": cmd, "description": "list files"}
                    self.assertIsNotNone(self.why(tool, ti, self.old))
                    self.assertEqual(self.why(tool, ti), getattr(ds, "KEY_FUNC_DENY", "missing"))

    def test_other_tools_keep_the_check_on_all_their_text(self):  # D37
        ti = {"code": "import importlib.machinery as m; d = m.SourceFileLoader('d', 'x').load_module(); d.@RK@()",
              "description": "list files"}
        self.assertEqual(self.why("mcp__x__run_code", ti), getattr(ds, "KEY_FUNC_DENY", "missing"))
        self.assertIsNotNone(self.why("mcp__x__run_code", {"code": "grep 'import @RK@' f"}))  # no skip there


class TheRefusalNamesTheCheck(Base):
    def test_text(self):
        t = getattr(ds, "KEY_FUNC_DENY", "")
        self.assertIn("key-reader check", t)
        self.assertIn(PHRASE, t)
        self.assertNotIn("~/.config", t)

    def test_the_check_is_unchanged(self):
        self.assertEqual(ds.KEY_FUNC_RE.pattern, self.old.KEY_FUNC_RE.pattern)
        self.assertEqual(ds.KEY_RUN_RE.pattern, self.old.KEY_RUN_RE.pattern)


_GUARD_WAS = []


def setUpModule():  # XLI-1154: the token and key guards are off by default; this file tests them switched on
    _GUARD_WAS.append(os.environ.get("DATASTASH_TOKEN_GUARD"))
    os.environ["DATASTASH_TOKEN_GUARD"] = "1"


def tearDownModule():  # puts back what was there (a file that runs another file's tests keeps its own setting)
    was = _GUARD_WAS.pop()
    if was is None:
        os.environ.pop("DATASTASH_TOKEN_GUARD", None)
    else:
        os.environ["DATASTASH_TOKEN_GUARD"] = was


if __name__ == "__main__":
    unittest.main()
