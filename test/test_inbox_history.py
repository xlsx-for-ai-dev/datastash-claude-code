#!/usr/bin/env python3
"""XLI-891: the inbox history regression suite (plugin half).
Each held fix in the inbox history with a plugin side (408 outbox replay incl. XLI-612 folder agents, 515 subfolder, 624
status, 632 back-on, 664/668/669 session pin, 681/682 beat, 704 one listener, 818 watch --once, 854 seen rule, 885 skill read fields) is pinned by tests that
already pass at main, reused BY NAME from test/inbox_history_rows.tsv (row, card, file, exact test name);
test/inbox-history-suite.sh runs every listed file plus this one. This file checks:
- the rows list: every line names a file that exists and a test present verbatim in it (a def of that name), and every
  held row has at least one line (a renamed or removed pin turns this red), and no pinned def has a skip decorator
  (skip, skipif, skipIf, skipUnless, xfail, expectedFailure: a pin turned into a skip turns this red too);
- the runner (existence asserts, step 4: the land check freezes this file, so no stubs): it exists, is executable, and
  --list prints exactly the rows files plus this one;
- one new pin, XLI-408/612 identity: a folder agent's kept write, with the computer's sign-in gone, is not sent, stays in
  its place with why "this computer is not signed in now", and no key is read (one identity per agent: never a key);
- XLI-854 (I11, EPM 70106 condition 1), the seen rule for start-only hosts: a Codex or Gemini CLI session has one
  SessionStart hook and no wake path, its door names no listener, watch or Monitor and starts no process, and its doc
  says mail is seen at the next check-in (NOT_WOKEN).
No network, no key; under test/harness.py.
Run: python3 -I test/test_inbox_history.py"""
import ast
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_outbox import Base, ds, SLUG, WB  # noqa: E402  (the same harness, plugin copy and fake datastash)
from computer_fixture import MovedOnComputer  # noqa: E402
import test_codex_plugin as codex_t  # noqa: E402  (XLI-854: the Codex hooks file, doc, door input and NOT_WOKEN)
import test_gemini_extension as gemini_t  # noqa: E402  (XLI-854: the Gemini hooks file, doc and door input)

REPO = os.path.dirname(HERE)
ROWS = "test/inbox_history_rows.tsv"
RUNNER = "test/inbox-history-suite.sh"
SELF = "test/test_inbox_history.py"
# The held history rows with a plugin side (ops/plans/inbox-history.md; XLI-891 plan v1 SCOPE).
# "854": the seen rule for start-only hosts (inbox plan v3 I11; EPM 70106 condition 1 on XLI-854): a Codex or Gemini
# CLI session is never woken and sees mail at the next check-in.
# "885": the Claude Code skill's Inbox section teaches the XLI-879 read fields (test/test_xli885.py; text only).
HELD = ("408", "515", "624", "632", "664/668/669", "681/682", "704", "818", "854", "885")


def rows(case):
    with open(os.path.join(REPO, ROWS)) as f:
        lines = f.read().split("\n")
    case.assertEqual(lines[0], "row\tcard\tfile\ttitle")
    out = []
    for i, text in enumerate(lines[1:], start=2):
        if text == "":
            continue
        f = text.split("\t")
        case.assertEqual(len(f), 4, f"{ROWS} line {i}: four tab-separated fields")
        out.append({"line": i, "row": f[0], "card": f[1], "file": f[2], "title": f[3]})
    return out


def defined_tests(path):
    """The test names a file defines (def test_...), as written."""
    with open(os.path.join(REPO, path)) as f:
        return set(re.findall(r"^\s*def (test_\w+)\(", f.read(), re.M))


# XLI-891 T2 (combined review MED 1): a pin turned into a skip must not leave the suite green. The last name of a
# decorator (pytest.mark.skip, mark.skip, unittest.skipIf, skipIf, ...) is matched, with or without a call.
SKIP_DECORATORS = {"skip", "skipif", "skipIf", "skipUnless", "xfail", "expectedFailure"}


def skipped_defs(text):
    """The names of the defs in this source text that carry a skip decorator in their own decorator lines (the
    contiguous @ lines directly above the def). A pure function of the text."""
    out = set()
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            d = dec.func if isinstance(dec, ast.Call) else dec
            name = d.attr if isinstance(d, ast.Attribute) else d.id if isinstance(d, ast.Name) else None
            if name in SKIP_DECORATORS:
                out.add(node.name)
    return out


class RowsList(unittest.TestCase):
    def test_every_line_names_a_file_that_exists_and_a_test_present_verbatim_in_it(self):
        bad = []
        all_rows = rows(self)
        self.assertTrue(all_rows)
        for r in all_rows:
            if not re.fullmatch(r"XLI-\d+", r["card"]):
                bad.append(f"line {r['line']}: card {r['card']!r} is not XLI-<n>")
            if not os.path.isfile(os.path.join(REPO, r["file"])):
                bad.append(f"line {r['line']}: {r['file']} does not exist")
                continue
            if r["title"] not in defined_tests(r["file"]):
                bad.append(f"line {r['line']}: no test named {r['title']!r} in {r['file']}")
            with open(os.path.join(REPO, r["file"])) as f:
                if r["title"] in skipped_defs(f.read()):
                    bad.append(f"line {r['line']}: {r['title']!r} in {r['file']} has a skip decorator")
        self.assertEqual(bad, [])

    def test_the_skip_check_refuses_each_skip_decorator_and_accepts_a_plain_or_other_decorated_def(self):
        def src(*decorators):
            lines = ["import pytest, unittest", "from unittest import mock, skip, skipIf, expectedFailure",
                     "from pytest import mark", "class T(unittest.TestCase):"]
            lines += [f"    {d}" for d in decorators]
            return "\n".join(lines + ["    def test_pin(self):", "        pass", "", "    def test_other(self):",
                                      "        pass", ""])
        self.assertEqual(skipped_defs(src()), set())  # a plain def
        self.assertEqual(skipped_defs(src('@mock.patch("os.getcwd")')), set())  # one other decorator
        refused = ["@pytest.mark.skip", '@pytest.mark.skip(reason="r")',
                   '@pytest.mark.skipif(\n        True,\n        reason="r")', "@pytest.mark.xfail",
                   '@unittest.skip("r")', '@unittest.skipIf(True, "r")', '@unittest.skipUnless(False, "r")',
                   "@unittest.expectedFailure", "@mark.skip", '@mark.skipif(True, reason="r")', "@mark.xfail",
                   '@skip("r")', '@skipIf(True, "r")', "@expectedFailure"]
        missed = [d for d in refused if skipped_defs(src(d)) != {"test_pin"}]
        self.assertEqual(missed, [])
        # a skip anywhere in the def's own decorator lines, above or below another decorator
        self.assertEqual(skipped_defs(src('@mock.patch("os.getcwd")', "@pytest.mark.skip")), {"test_pin"})
        self.assertEqual(skipped_defs(src("@pytest.mark.skip", '@mock.patch("os.getcwd")')), {"test_pin"})

    def test_every_held_history_row_has_at_least_one_line_and_every_line_is_a_held_row(self):
        named = {r["row"] for r in rows(self)}
        self.assertEqual([h for h in HELD if h not in named], [])
        self.assertEqual(sorted(n for n in named if n not in HELD), [])

    def test_the_name_matcher_finds_only_a_def(self):
        self.assertIn("test_the_name_matcher_finds_only_a_def", defined_tests(SELF))
        self.assertNotIn("test_outbox", defined_tests(SELF))  # in this file, but not a def


class Runner(unittest.TestCase):
    def test_the_runner_exists_and_is_executable(self):
        p = os.path.join(REPO, RUNNER)
        self.assertTrue(os.path.isfile(p), f"{RUNNER} exists")
        self.assertTrue(os.access(p, os.X_OK), f"{RUNNER} is executable")

    def test_list_prints_exactly_the_rows_files_plus_this_one_and_runs_nothing(self):
        self.assertTrue(os.path.isfile(os.path.join(REPO, RUNNER)), f"{RUNNER} exists")
        r = subprocess.run(["bash", RUNNER, "--list"], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        listed = sorted(line for line in r.stdout.split("\n") if line)
        want = sorted({x["file"] for x in rows(self)} | {SELF})
        self.assertEqual(listed, want)


class FolderAgentSignInGone(MovedOnComputer, Base):
    """XLI-408/612 (pin added by XLI-891): a folder agent's write kept while datastash could not be reached is sent only as
    that folder agent, on the computer's sign-in. With the sign-in gone it waits in its place: never sent, never a key."""
    COMPUTER = {"name": SLUG, "wb": WB, "drop_keyed": SLUG}
    ON_COMPUTER = ("test_a_folder_agents_kept_write_waits_while_the_computer_is_not_signed_in_and_reads_no_key",)

    def test_a_folder_agents_kept_write_waits_while_the_computer_is_not_signed_in_and_reads_no_key(self):
        self.fake.down = ds.urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))
        row = {"workbook_id": WB, "tab": "Leads", "row": {"name": "kept offline"}}
        code, out, err = self.api("POST", "/api/v1/agent/rows", row)
        self.assertEqual(code, 0, err)
        self.assertIn(ds.OUTBOX_SAVED, out)
        kept = ds.outbox_entries(self.ob())
        self.assertEqual(len(kept), 1)
        with open(os.path.join(ds.outbox_dir(self.ob()), kept[0])) as f:
            self.assertEqual(json.load(f)["folder"], ds.folder_key(self.folder))  # a folder agent's write
        # the computer's sign-in goes (its record moved aside in this test's own folder); datastash answers again
        os.replace(ds.LOGIN_FILE, ds.LOGIN_FILE + ".gone")
        self.assertFalse(ds.computer_cred())
        self.fake.down = None
        calls, reads = [], []
        real_http, real_read_key, real_key_file = ds.http, ds.read_key, ds._read_key_file
        self.addCleanup(setattr, ds, "_read_key_file", real_key_file)  # Base's tearDown puts http and read_key back
        ds.http = lambda *a, **k: calls.append(a) or real_http(*a, **k)
        ds.read_key = lambda s: reads.append(("read_key", s)) or real_read_key(s)
        ds._read_key_file = lambda *a, **k: reads.append(("key file",) + a[:1]) or real_key_file(*a, **k)
        res = ds.outbox_send(self.ob())
        self.assertEqual((res["sent"], res["left"], res["why"]), (0, 1, "this computer is not signed in now"))
        self.assertEqual(ds.outbox_entries(self.ob()), kept)  # in its place, unchanged
        self.assertEqual((calls, self.fake.applied), ([], []))  # nothing sent
        self.assertEqual(reads, [])  # no key read: never a fall back to a key


# XLI-854: each start-only host's hooks file, doc, door stdin and HOME maker (module level, so a check can point a
# host at a copy of its files).
START_ONLY_HOSTS = {
    "codex": {"hooks": codex_t.HOOKS_FILE, "doc": os.path.join(codex_t.CODEX, "skills", "datastash", "SKILL.md"),
              "stdin": codex_t.hook_input, "home": lambda case: codex_t.Home(case)},
    "gemini": {"hooks": gemini_t.HOOKS_FILE, "doc": gemini_t.CONTEXT, "stdin": gemini_t.hook_input,
               "home": gemini_t.gemini_home},
}
# Runs main() of the script with spies on subprocess.Popen and, in the os module the door calls them through, os.fork,
# os.system, os.posix_spawn, os.posix_spawnp and every os.spawn* name (only the names this platform has): any process
# the door starts is recorded (widened in T3, XPM pick on the combined review's LOW).
NO_PROCESS_SPY = r'''
import importlib.machinery, importlib.util, json, os, subprocess, sys
script, record = sys.argv[1], sys.argv[2]
loader = importlib.machinery.SourceFileLoader("ds_start_only_spy", script)
spec = importlib.util.spec_from_loader("ds_start_only_spy", loader)
ds = importlib.util.module_from_spec(spec)
loader.exec_module(ds)
seen = {"popen": [], "os": []}
real_popen = subprocess.Popen
class Popen(real_popen):
    def __init__(self, *a, **k):
        seen["popen"].append(repr(a[:1])[:200])
        super().__init__(*a, **k)
def watch(name, real):
    def spy(*a, **k):
        seen["os"].append(name)
        return real(*a, **k)
    return spy
names = ["fork", "system", "posix_spawn", "posix_spawnp"] + sorted(n for n in dir(os) if n.startswith("spawn"))
real_os = {n: getattr(os, n) for n in names if hasattr(os, n)}
subprocess.Popen = Popen
for n, real in real_os.items():
    setattr(os, n, watch(n, real))
sys.argv = [script] + sys.argv[3:]
try:
    rc = ds.main()
finally:
    subprocess.Popen = real_popen
    for n, real in real_os.items():
        setattr(os, n, real)
    with open(record, "w") as f:
        json.dump(seen, f)
sys.exit(rc)
'''


class StartOnlyHosts(unittest.TestCase):
    """XLI-854 (inbox plan v3 I11; EPM 70106 condition 1): the seen rule for Codex and Gemini CLI. Nothing wakes such a
    session: mail waits until the person next types, and the check-in before the reply returns it."""

    def test_codex_and_gemini_sessions_are_never_woken_and_see_mail_at_the_next_check_in(self):
        for host, files in START_ONLY_HOSTS.items():
            with self.subTest(host):
                # one event, SessionStart, with one handler that runs the door: no wake path
                cfg = codex_t.load(files["hooks"])
                self.assertEqual(list(cfg.get("hooks", {})), ["SessionStart"])
                (group,) = cfg["hooks"]["SessionStart"]
                (handler,) = group["hooks"]
                self.assertIn(f"check --host {host}", handler["command"])
                # the door's output names no listener, watch or Monitor, and the door starts no process
                h = files["home"](self)
                spy = os.path.join(h.out, "spy.py")
                record = os.path.join(h.out, "seen.json")
                with open(spy, "w") as f:
                    f.write(NO_PROCESS_SPY)
                p, _ = h.run(["python3", "-I", spy, codex_t.SCRIPT, record, "check", "--host", host],
                             files["stdin"]("/home/a/my-proj"))
                self.assertEqual((p.returncode, p.stderr), (0, b""))
                out = codex_t.parsed(p)["hookSpecificOutput"]
                self.assertEqual(out["hookEventName"], "SessionStart")
                self.assertEqual([w for w in ("listener", "watch", "monitor") if w in out["additionalContext"].lower()],
                                 [])
                self.assertEqual(codex_t.load(record), {"popen": [], "os": []})
                self.assertEqual(codex_t.tree(h.home), h.before)
                # the host's doc says it: mail is seen at the next check-in, nothing wakes the session
                self.assertIn("\n" + codex_t.NOT_WOKEN + "\n", codex_t.read(files["doc"]))


if __name__ == "__main__":
    unittest.main()
