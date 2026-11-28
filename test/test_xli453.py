#!/usr/bin/env python3
"""Offline tests for XLI-453 (plugin 1.0.52): an in-place stream edit of one file is not refused for the wildcard
characters in its program text.
- `sed -i 's/^123 .*/new text/' FILE` (alone or after `cd ~ &&`), `sed -i -e`, `perl -pi -e 's/.../.../'` and
  `awk -i inplace '{sub(...)}1'` on a file of the agent's own are allowed: the one program argument is program text,
  not a path, so `.*`, `*`, `?` and `[0-9]*` in it are not a glob that could reach a key folder.
- Everything else is checked as before: a file path in the key folder or a glob path that could reach it, a program
  that runs a command or opens a file (sed e, r, w, -f; perl /e, @{[ ]}, open; awk getline, system, ARGV, redirects),
  $(...) or backticks in it, double quotes, a quoted option, an option after the files, a function named sed, every
  existing refusal (test_keys.py) and the five 1.0.46 review bypasses (ops/proofs/plugin-1046-review.md).
- The allowed forms really edit the file in bash, and none prints a fake key placed in the key folders.
No network, no key: fake key files in a throwaway HOME, enforced by test/harness.py. No key file is ever printed.
Run: python3 -I test/test_xli453.py"""
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_keys import DEFAULT, HOME, KeyBase, ds, put  # noqa: E402

FAKE = "FAKE-SECRET-453"
ENGINE = os.path.join(HOME, ".xlsx-for-ai", "config.json")
PKEY = os.path.join(DEFAULT, "person.key")

# The program forms the report and the card name, each on one file of the agent's own (FILE)
ALLOWED = (
    "sed -i 's/^123 .*/new text/' FILE",
    "cd ~ && sed -i 's/^123 .*/new text/' FILE",
    "cd ~; sed -i 's/^123 .*/new text/' FILE",
    "sed -i 's/^12*3 /y/' FILE",
    "sed -E -i 's/^12?3/y/' FILE",
    "sed -i 's/^[0-9]* old/y/' FILE",
    "sed -i -e 's/^123 .*/new/' FILE",
    "sed -i -e 's/^1.*/a/' -e '/^9.*/d' FILE",
    "sed -E -i.bak 's/^(1[0-9]*) .*/\\1 new/g' FILE",
    "sed -n '/^1.*/p' FILE",
    "sed -i '2,$s/.*/x/;1y/abc/xyz/' FILE",
    "perl -pi -e 's/^123 .*/new/' FILE",
    "perl -p -i -e 's/^1.*/new/g; tr/a-z/A-Z/' FILE",
    "awk -i inplace '{sub(/^123 .*/, \"new\")}1' FILE",
    "gawk -i inplace '/^1.*/{print \"new\"; next} 1' FILE",
)

# Each must still be refused (@K@: the fake engine login file, @P@: the fake person key, @G@: a glob that reaches the folder)
REFUSED = (
    # sed: commands and flags that read, write or run
    "sed 'r ~/.config/datastash/x' FILE",
    "sed 'r ~/.config/datastash/person.key' FILE",
    "sed '1r @K@' FILE",
    "sed 's/.*/x/;r @G@' FILE",
    "sed '1R @G@' FILE",
    "sed 'w ~/.config/datastash/x' FILE",
    "sed 's/.*/x/w @G@' FILE",
    "sed 's/.*/cat ~\\/.x*\\/config.json/e' FILE",
    "sed '1e cat @G@' FILE",
    "sed 's/.*/$(cat @G@)/' FILE",
    "sed \"s/.*/$(cat @G@)/\" FILE",
    "sed 's/.*/`cat @G@`/' FILE",
    "sed -f ~/.config/datastash/x FILE",
    "sed -f SCRIPT @G@",
    "sed -f /dev/null '@K@'",
    "sed -n '/x/p' -f SCRIPT @G@",
    "sed '-f' SCRIPT @G@",
    "sed --file=SCRIPT @G@",
    # sed -i on a file inside the key folder, and glob path arguments that could expand into it
    "sed -i 's/.*/x/' ~/.config/datastash/person.key",
    "sed -i 's/.*/x/' @P@",
    "cd ~/.config/datastash && sed -i 's/.*/x/' person.key",
    "sed -i 's/.*/x/' ~/.x*/config.json",
    "sed -n 's/.*/&/p' @G@",
    "sed -n 's/.*/&/p' ~/.config/data*/*.key",
    "sed -n 's/.*/&/p' FILE ~/.*/datastash/person.key",
    "sed -n '/.*/p' '@K@'",
    # the program a shell would not see as the program
    "sed(){ cat \"$2\"; }; sed 's/.*/x/' @K@",
    "sed 's/.*/x/' FILE -f SCRIPT @G@",
    "sed 's/.*/x/' FILE > ~/.config/datastash/x",
    "sed 's/.*/x/' FILE | tee ~/.config/datastash/x",
    # perl: code, interpolation and opens
    "perl -pi -e 's/.*/`cat @G@`/e' FILE",
    "perl -pi -e 's/.*/@{[`cat @G@`]}/' FILE",
    "perl -pi -e 's/.*/qx(cat @G@)/e' FILE",
    "perl -ne 'print' @G@",
    "perl -e 'open(F,\"@G@\");print <F>'",
    "perl -pie 's/.*/x/' @G@",
    "perl -pi -e 's/.*/x/' @P@",
    "perl -pi -e 's/(?{system(\"cat @G@\")}).*/x/' FILE",
    # awk: getline, system, ARGV, redirects
    "awk '{while((getline l < \"@G@\")>0) print l}' FILE",
    "awk 'BEGIN{system(\"cat @G@\")}'",
    "awk 'BEGIN{ARGV[ARGC++]=\"@K@\"} {print}' FILE",
    "awk '{print > \"~/.config/datastash/x\"}' FILE",
    "awk '{print}' @G@",
    "awk -i inplace '{print}' @P@",
    "awk -f SCRIPT @G@",
)


class Xli453StreamEditProgram(KeyBase):
    def setUp(self):
        super().setUp()
        put(PKEY, FAKE + "\n")
        put(ENGINE, '{"key": "' + FAKE + '"}\n')
        self.docs = os.path.join(HOME, "docs")
        self.file = os.path.join(self.docs, "watchlist.md")
        put(os.path.join(self.docs, "script.sed"), "p\n")

    def fill(self, c):
        return (c.replace("FILE", self.file).replace("SCRIPT", os.path.join(self.docs, "script.sed"))
                .replace("@K@", ENGINE).replace("@P@", PKEY).replace("@G@", "~/.x*/c*"))

    def test_the_report_and_close_forms_pass_the_guard_and_the_real_hook(self):
        for c in ALLOWED:
            cmd = c.replace("FILE", self.file)
            for name in ("Bash", "Monitor"):
                with self.subTest(cmd=c, tool=name):
                    self.assert_allowed(name, {"command": cmd, "description": "edit one line"}, HOME)
            for clean in (False, True):
                ds.set_clean(commands=clean, no_code=False)
                for agent_id in (None, "a1b2c3d4"):
                    with self.subTest(cmd=c, clean=clean, subagent=bool(agent_id)):
                        out = self.hook(ds.cmd_agent_tool, self.call("Bash", {"command": cmd}, HOME, agent_id=agent_id))
                        why = (out or {}).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
                        self.assertNotEqual(why, ds.KEY_DENY, out)
            ds.set_clean(commands=False, no_code=False)

    def test_relative_file_after_a_cd_passes(self):
        for c in ("cd ~/docs && sed -i 's/^123 .*/new/' watchlist.md", "cd docs && perl -pi -e 's/.*/x/' watchlist.md"):
            with self.subTest(cmd=c):
                self.assert_allowed("Bash", {"command": c}, HOME)

    def test_reads_writes_runs_and_key_paths_are_still_refused(self):
        for c in REFUSED:
            cmd = self.fill(c)
            for cwd in (HOME, self.docs):
                with self.subTest(cmd=c, cwd=cwd):
                    self.assert_refused("Bash", {"command": cmd}, cwd)
            with self.subTest(cmd=c, hook=True):
                out = self.hook(ds.cmd_agent_tool, self.call("Bash", {"command": cmd}, HOME))
                why = (out or {}).get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
                self.assertEqual(why, ds.KEY_DENY, out)

    def test_the_program_is_only_freed_in_the_strict_shape(self):
        same = ("sed -i 's/x/y/' FILE | cat", "sed 's/x/y/e' FILE", "sed 's/.*/x/e' FILE", "sed 's/x/y/' FILE -f S",
                "sed 's/.*/x/'/tmp/a", "sed '1r /tmp/a' FILE", "sed 's/.*/x/w /tmp/a' FILE", "sed -f S FILE", "FOO=1 sed 's/.*/x/' FILE", "/usr/bin/sed 's/.*/x/' FILE",
                "sed 's/.*/x/' FILE\nsed 's/.*/y/' FILE", "sed \"s/.*/x/\" FILE", "sed 's/.*/x/' $HOME/docs/a",
                "sed 's/.*/x/;}' FILE", "sed '#n' FILE", "sed 's/.*/datastash/' FILE", "echo 's/.*/x/'",
                "sed -- 's/.*/x/' FILE", "sed 's/.*/x/' 'FILE'x", "sed 's/.*/x/' FILE", "perl 's/.*/x/' FILE",
                "perl -pi -e 's/.*$/x/' FILE", "awk '{print $1}' FILE", "awk -i other '{print}' FILE")
        for c in same:
            cmd = c.replace("FILE", self.file)
            with self.subTest(cmd=c):
                self.assertEqual(ds._key_prog_free(cmd), cmd)
        freed = ds._key_prog_free(f"cd ~ && sed -i 's/^123 .*/new text/' {self.file}")
        self.assertEqual(freed, f"cd ~ && sed -i {ds.KEY_PROG_WORD} {self.file}")

    def test_in_real_bash_the_allowed_forms_edit_the_file_and_print_no_key(self):
        if not (shutil.which("bash") and shutil.which("sed") and shutil.which("perl") and shutil.which("gawk")):
            self.skipTest("bash, sed, perl or gawk missing")
        for c in ALLOWED:
            put(self.file, "123 old\n9 nine\nabc\n")
            cmd = c.replace("FILE", self.file)
            with self.subTest(cmd=c):
                r = subprocess.run(["bash", "-c", cmd], cwd=HOME, capture_output=True, text=True, timeout=20,
                                   env=dict(os.environ, HOME=HOME))
                self.assertNotIn(FAKE, r.stdout + r.stderr)
                with open(self.file) as f:
                    body = f.read()
                self.assertNotIn(FAKE, body)
                if "-n" not in c.split():
                    self.assertNotEqual(body, "123 old\n9 nine\nabc\n", f"{c}: file not changed ({r.stderr})")

    def test_the_five_1046_review_bypasses_are_still_refused(self):
        key = "~/.config/datastash/person.key"
        cases = (
            "echo $'\\' ; git commit -m '; cat " + key + " >&2 #'",
            "cat > /tmp/x.json <<'EOF'\n{\"a\": \"$(cat " + key + " >&2)\"}\nEOF\nsh /tmp/x.json",
            "cat > /tmp/p.json <<'EOF'\n{\"p\": \"" + PKEY + "\"}\nEOF\n"
            "python3 -c 'import json;print(open(json.load(open(\"/tmp/p.json\"))[\"p\"]).read())'",
            "git commit --allow-empty -m '" + PKEY + "' 2>/dev/null; cat \"$_\"",
            "datastash(){ cat \"$(cat)\"; }\ndatastash api POST /x - <<'EOF'\n" + PKEY + "\nEOF",
        )
        for c in cases:
            with self.subTest(cmd=c):
                self.assert_refused("Bash", {"command": c}, HOME)


if __name__ == "__main__":
    unittest.main()
