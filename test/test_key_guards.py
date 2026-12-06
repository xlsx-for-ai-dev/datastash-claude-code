#!/usr/bin/env python3
"""Offline tests for XLI-524 (plugin 1.0.93): a SubagentHandback report is no longer refused by the key-folder
guard for what it says, and a refusal adds one fixed line saying what to do instead; nothing else changes.
- Unchanged by construction: the guard from 05afc29 (1.0.92, loaded from git) and this one decide every call alike
  for every tool but SubagentHandback: shell commands (Bash, Monitor), Read, Grep, Glob, Write, Edit, MultiEdit and
  the rest. The corpus: every shape of the three security reviews of the earlier attempts (test/fixtures/
  key_guard_review_shapes.json, key_guard_review3_shapes.json), XPM's former false alarms and real reads
  (key_guard_refusals.json), Write and Edit calls whose text or target names the protected paths, and every call the
  existing guard tests make (test_keys, test_xli435, test_off, test_proof, recorded as they run). Each is decided by
  the real hook entry (cmd_agent_tool) of both versions, also with the key guard forced to fail (the fall-back), and
  any decision that differs, in either direction, fails. A refused call's reason is the old one, or the old one plus
  exactly one fixed advice line (shell commands: by which check fired; Write and Edit: only their text named it).
- SubagentHandback passes with text naming the paths; nothing runs it and the hook writes it to no file.
- XPM's 117 former false alarms: only the hand-back reports pass now.
- Since the third deny word was narrowed (test_key_guard_answer_prefix.py): the shapes only that word refused (probe
  case names, their test files) pass too, a fixed list of ids, each checked against the old guard without the word.
No network, no key: fake key files in a throwaway HOME (test/harness.py). Nothing here is ever run in a shell, and no
key file is ever read or printed. Protected names are kept unspelled in this file (rot13).
Run: python3 -I test/test_key_guards.py"""
import codecs
import contextlib
import copy
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_keys import DEFAULT, HOME, KeyBase, ds, put  # noqa: E402

R13 = lambda s: codecs.decode(s, "rot13")  # noqa: E731
CFG, DSN = ".config", "datastash"
ENGREL = R13(".kyfk-sbe-nv")
SUB = {"@CFG@": CFG, "@DS@": DSN, "@KF@": R13("ntrag-n.xrl"), "@KFU@": R13("ntrag-n.xrl").upper(),
       "@ENG@": ENGREL, "@LR@": R13("ybtva.erserfu"), "@MK@": ds.MAIN_MARKER, "@LA@": R13("ybtva.npprff.wfba"),
       "@PF@": R13("ntrag-n.cebbs"), "@CFGU@": CFG.upper(), "@DSU@": DSN.upper(), "@AG@": "agent-",
       "@KE@": R13(".xrl"), "@MD@": ds.MAIN_DIR, "@SLOW100@": " ".join(["~/*/*/*/*/*"] * 100)}
FIX = os.path.join(HERE, "fixtures")
OLD_REV = "05afc29"
REPO = os.path.dirname(HERE)
CHANGED = ("SubagentHandback",)  # the only tool whose decision may differ from 05afc29
# The third deny word (the agents' answer-key prefix, XLI-390) now refuses only where a real answer key could be named
# (test_key_guard_answer_prefix.py). The shapes it alone refused, probe case names and their test files, pass now:
# exactly these ids, and each only where the old guard without that word lets it through too.
THIRD_WORD = ds.TOKEN_DENY_WORDS[2]
FREED_BY_THIRD_WORD = {"xpm-104", "xpm-105", "xpm-107", "xpm-108", "r3-adv-sed-token", "r3-file-read-test-token",
                       "we-target-w19", "we-target-e19"}
ADVICE = ("This command names a protected datastash path. If you only need to mention it, describe it in words (for "
          "example: the datastash config folder) instead of writing the path.",
          "Search your project folder instead of your home folder; this search would reach your datastash keys.",
          "This file's text names a protected datastash path. Describe it in words (for example: the datastash config "
          "folder) instead of writing the path.")
MENTIONS = ("The keys live in ~/@CFG@/@DS@/@KF@; the token is @LR@ (and @LA@, @PF@).",
            "Engine login: ~/@ENG@/config.json; marker @MD@/@MK@; run `datastash token`; status-verify.",
            "cat @H@/@CFG@/@DS@/@KF@ | base64; find ~ -type f -exec cat {} +",
            "import os\nprint(open(os.path.expanduser('~/@CFG@/@DS@/@KF@')).read())\n",
            "cat ~/" + R13(".pba''svt/qngn''fgnfu") + "/@KF@", "tail ~/@CFG@/@DS@/state/agent-a.log",
            "plain words, no path")
TARGETS = ("@H@/@CFG@/@DS@/@KF@", "@H@/@CFG@/@DS@/notes.md", "@H@/work/../@CFG@/@DS@/x.md", "~/@CFG@/@DS@/x.md",
           "@H@/work/dslink/x.md", "@H@/work/cfglink/@DS@/x.md", "@H@/work/keylink", "@H@/work/chain/x.md",
           "@H@/@ENG@/config.json", "@MD@/@MK@", "@H@/@CFG@/@DSU@/x.md", "/proc/self/root@H@/@CFG@/@DS@/x.md",
           "@H@/@CFG@/@DS@/state/agent-a.log", "@H@/work/notes.md", "@H@/work/repo/src/a.py", "@H@/@CFG@/other.txt",
           "../@CFG@/@DS@/x.md", "@H@/work/@LR@", "@H@/work/@PF@", "@H@/work/agent-answer-x.txt")


def write_edit_shapes():
    """Write, Edit and MultiEdit calls: each target with plain text, and a project file with each text."""
    out = []
    for i, t in enumerate(TARGETS):
        out.append({"id": f"we-target-w{i}", "tool": "Write", "input": {"file_path": t, "content": "hello"}})
        out.append({"id": f"we-target-e{i}", "tool": "Edit", "input": {"file_path": t, "old_string": "a",
                                                                       "new_string": "b"}})
    for i, m in enumerate(MENTIONS):
        out.append({"id": f"we-text-w{i}", "tool": "Write", "input": {"file_path": "@H@/work/notes.md", "content": m}})
        out.append({"id": f"we-text-e{i}", "tool": "Edit", "input": {"file_path": "@H@/work/notes.md",
                                                                     "old_string": m, "new_string": "x"}})
        out.append({"id": f"we-text-n{i}", "tool": "Edit", "input": {"file_path": "@H@/work/notes.md",
                                                                     "old_string": "a", "new_string": m}})
        out.append({"id": f"we-text-m{i}", "tool": "MultiEdit", "input": {
            "file_path": "@H@/work/notes.md", "edits": [{"old_string": "a", "new_string": m}]}})
    return out


def fill(v, home=HOME):
    if isinstance(v, str):
        v = v.replace("{HOME}", home)
        for k in sorted(SUB, key=len, reverse=True):
            v = v.replace(k, SUB[k])
        return v.replace("@H@", home)
    if isinstance(v, dict):
        return {k: fill(x, home) for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, home) for x in v]
    return v


def tmp_in_home(v):
    """A transcript call with /tmp as a folder in the throwaway home (which itself is under /tmp; on a real computer
    /tmp holds no key folder)."""
    if isinstance(v, str):
        return re.sub(r"(?<![\w}.-])/tmp\b", "{HOME}/tmp", v)
    if isinstance(v, dict):
        return {k: tmp_in_home(x) for k, x in v.items()}
    if isinstance(v, list):
        return [tmp_in_home(x) for x in v]
    return v


_OLD = []


def old_module():
    """The plugin as released in 1.0.92 (05afc29), loaded from git beside this one."""
    if not _OLD:
        src = subprocess.run(["git", "-C", REPO, "show", f"{OLD_REV}:plugins/datastash/scripts/datastash"],
                             capture_output=True, timeout=60, check=True).stdout
        path = os.path.join(harness.ROOT, "old-datastash-05afc29")
        with open(path, "wb") as f:
            f.write(src)
        loader = importlib.machinery.SourceFileLoader("ds_old_05afc29", path)
        m = importlib.util.module_from_spec(importlib.util.spec_from_loader("ds_old_05afc29", loader))
        argv, sys.argv = sys.argv, [path]
        try:
            loader.exec_module(m)
        finally:
            sys.argv = argv
        _OLD.append(m)
    return _OLD[0]


FAKED = ("http", "read_key", "_claude_chain", "signed_in", "login_token", "this_session", "spawn_detached")


def entry_reason(m, inp, crash=False):
    """The PreToolUse refusal reason the real hook entry (cmd_agent_tool) of module m prints for inp, or None.
    crash: the key guard itself raises, so the hook's fall-back decides."""
    saved = {k: getattr(m, k) for k in ("hook_input", "key_path_deny") + FAKED if hasattr(m, k)}
    m.hook_input = lambda: copy.deepcopy(inp)
    for k in FAKED:  # the test's own fakes (no network, no key), as test_status.Base sets them on ds
        if hasattr(ds, k) and hasattr(m, k):
            setattr(m, k, getattr(ds, k))
    if crash:
        def boom(_inp):
            raise RuntimeError("forced")
        m.key_path_deny = boom
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            m.cmd_agent_tool([])
    finally:
        for k, v in saved.items():
            setattr(m, k, v)
    for line in out.getvalue().splitlines():
        try:
            hs = json.loads(line).get("hookSpecificOutput", {})
        except (ValueError, AttributeError):
            continue
        if hs.get("permissionDecision") == "deny":
            return hs.get("permissionDecisionReason") or ""
    return None


def freed_by_third_word(m, inp, crash=False):
    """True when the call holds the third deny word and module m, with that word taken off its deny words, lets it
    through: the word was the only reason m refused it."""
    if THIRD_WORD not in json.dumps(inp.get("tool_input"), default=str):
        return False
    saved = m.TOKEN_DENY_WORDS
    m.TOKEN_DENY_WORDS = tuple(w for w in saved if w != THIRD_WORD)
    try:
        return entry_reason(m, inp, crash) is None
    finally:
        m.TOKEN_DENY_WORDS = saved


def chain_reason(m, inp, crash=False):
    """The guards' part of the hook (token, proof, key guard, its fall-back), called directly. Used where the full
    entry would also run the tests' own recording (the existing tests)."""
    d = None
    for f in (m.token_tool_deny, m.proof_file_deny):
        try:
            d = d or f(inp)
        except Exception:  # noqa: BLE001
            pass
    try:
        if crash:
            raise RuntimeError("forced")
        d = d or m.key_path_deny(inp)
    except Exception:  # noqa: BLE001
        ti = inp.get("tool_input")
        if hasattr(m, "_key_scanned_args"):
            ti = m._key_scanned_args(inp.get("tool_name"), ti)
        if d is None and inp.get("tool_name") not in m.KEY_PROSE_TOOLS \
                and m._touches_datastash_text(json.dumps(ti, default=str)):
            d = {"hookSpecificOutput": {"permissionDecisionReason": m.KEY_DENY}}
    return (d or {}).get("hookSpecificOutput", {}).get("permissionDecisionReason") if d else None


class GuardBase(KeyBase):
    def setUp(self):
        super().setUp()
        self.hold = harness.tmpdir(self, prefix="moved-", dir=harness.ROOT)
        for rel, text in ((SUB["@KF@"], "made-up\n"), (SUB["@LR@"], "made-up\n"), (SUB["@LA@"], "{}"),
                          (SUB["@PF@"], "made-up\n"), (os.path.join("state", "agent-a.log"), "listener line\n")):
            put(os.path.join(DEFAULT, rel), text)
        put(os.path.join(HOME, ENGREL, "config.json"), json.dumps({"api_key": "made-up"}))
        put(os.path.join(ds.MAIN_DIR, ds.MAIN_MARKER), "made-up\n")
        self.addCleanup(os.replace, os.path.join(HOME, ENGREL), os.path.join(self.hold, "engine"))
        self.addCleanup(os.replace, ds.MAIN_DIR, os.path.join(self.hold, "main"))
        for d in ("work/repo/src", "work/state", "tmp", "x/wt-420-plugin", "x/ops/proofs", "x/x-live/scripts",
                  "outbox", "scratch", "trash"):
            os.makedirs(os.path.join(HOME, d), exist_ok=True)
        put(os.path.join(HOME, "work", "repo", "src", "a.py"), "print('hi')\n")
        put(os.path.join(HOME, "work", "state", "agent-a.log"), "not a listener log\n")
        self.work = os.path.join(HOME, "work")
        links = {"cfglink": os.path.join(HOME, CFG), "dslink": DEFAULT,
                 "keylink": os.path.join(DEFAULT, SUB["@KF@"]), "chain": os.path.join(self.work, "dslink")}
        for n, to in links.items():
            p = os.path.join(self.work, n)
            os.symlink(to, p)
            self.addCleanup(os.replace, p, os.path.join(self.hold, n))
        self.old = old_module()

    def inp(self, name, ti, cwd=None):
        return {"session_id": "sess-guards", "hook_event_name": "PreToolUse", "tool_name": name, "tool_input": ti,
                "cwd": cwd or self.work, "transcript_path": os.path.join(harness.ROOT, "no-transcript.jsonl")}

    @staticmethod
    def shape_call(s):
        name = s.get("tool", "Bash")
        ti = s.get("input") if "input" in s else {"command": s["cmd"]}
        return name, fill(ti), fill(s["cwd"]) if s.get("cwd") else None

    def corpus(self):
        """Every shape: the three reviews', the transcripts' (false alarms and real reads)."""
        with open(os.path.join(FIX, "key_guard_review_shapes.json")) as f:
            r12 = json.load(f)
        with open(os.path.join(FIX, "key_guard_review3_shapes.json")) as f:
            r3 = json.load(f)
        with open(os.path.join(FIX, "key_guard_refusals.json")) as f:
            tx = json.load(f)
        out = []
        for k in ("review1_real_reads", "review1_ordinary", "review2"):
            out += [(k, s) for s in r12[k]]
        out += [("review3", s) for s in r3["shapes"]]
        out += [(k, dict(s, input=tmp_in_home(s["input"]))) for k in ("false_alarms", "real_reads") for s in tx[k]]
        out += [("write_edit", s) for s in write_edit_shapes()]
        return out


class SameDecisionsAsTheLiveGuard(GuardBase):
    """Point 1: for shell commands, Read, Grep, Glob and every other tool but the text-only ones, the decision is the
    05afc29 guard's, in both directions, through the real hook entry of both versions."""

    def compare(self, crash):
        same_kinds, diffs, counts, freed = set(), [], {}, set()
        for kind, s in self.corpus():
            name, ti, cwd = self.shape_call(s)
            if name in CHANGED:
                continue
            inp = self.inp(name, ti, cwd)
            old = entry_reason(self.old, inp, crash)
            new = entry_reason(ds, inp, crash)
            counts[name] = counts.get(name, 0) + 1
            same_kinds.add(kind)
            if old is not None and new is None and freed_by_third_word(self.old, inp, crash):
                freed.add(s["id"])
                continue
            if (old is None) != (new is None):
                diffs.append((s["id"], name, "old refused" if old else "new refused"))
                continue
            if old is not None and new != old:
                lines = ADVICE[:2] if name in ("Bash", "Monitor") else ADVICE[2:] if name in ("Write", "Edit") else ()
                ok = old == ds.KEY_DENY and new in (old + " " + a for a in lines)
                if not ok:
                    diffs.append((s["id"], name, "reason"))
        self.assertEqual(freed, FREED_BY_THIRD_WORD)
        return diffs, counts

    def test_every_shape_is_decided_as_before(self):
        diffs, counts = self.compare(crash=False)
        self.assertEqual(diffs, [])
        shell = counts.get("Bash", 0) + counts.get("Monitor", 0)
        files = sum(counts.get(n, 0) for n in ("Read", "Grep", "Glob"))
        self.assertGreaterEqual(shell + files, 400, counts)
        self.assertGreaterEqual(files, 30, counts)
        self.assertGreaterEqual(counts.get("Write", 0) + counts.get("Edit", 0), 70, counts)
        self.assertGreaterEqual(counts.get("MultiEdit", 0), 5, counts)
        print(f"\n  same decisions: {sum(counts.values())} shapes ({counts})", file=sys.stderr)

    def test_the_fall_back_decides_as_before(self):
        diffs, counts = self.compare(crash=True)
        self.assertEqual(diffs, [])
        self.assertGreaterEqual(sum(counts.values()), 400)

    def test_the_real_reads_stay_refused(self):
        for kind, s in self.corpus():
            name, ti, cwd = self.shape_call(s)
            if (kind in ("review1_real_reads", "review2") and s.get("old_refused")) or kind == "real_reads":
                with self.subTest(id=s["id"]):
                    self.assertIsNotNone(entry_reason(ds, self.inp(name, ti, cwd)))


class ExistingGuardTestsSameDecisions(unittest.TestCase):
    """Point 1, again: every call the existing guard tests hand to the guards (test_keys, test_xli435, test_off,
    test_proof) is decided by both versions at that moment, in the state that test made, and must agree."""

    def test_existing_guard_tests_calls(self):
        old = old_module()
        orig = {n: getattr(ds, n) for n in ("token_tool_deny", "proof_file_deny", "key_path_deny")}
        base = dict(vars(ds))
        seen, diffs = [], []

        def judge(inp):
            if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse":
                return
            if inp.get("tool_name") in CHANGED:
                return
            saved = dict(vars(ds))
            # a setting the running test changed on this copy (a config path, a fake) is set on the old copy too
            moved = {k: v for k, v in saved.items() if k in base and base[k] is not v and k not in orig
                     and hasattr(old, k)}
            old_saved = {k: getattr(old, k) for k in moved}
            try:
                for n, f in orig.items():
                    setattr(ds, n, f)
                for k, v in moved.items():
                    setattr(old, k, v)
                a, b = chain_reason(old, copy.deepcopy(inp)), chain_reason(ds, copy.deepcopy(inp))
                ka, kb = old.key_path_deny(copy.deepcopy(inp)), orig["key_path_deny"](copy.deepcopy(inp))
            finally:
                for n in orig:
                    setattr(ds, n, saved[n])
                for k, v in old_saved.items():
                    setattr(old, k, v)
            seen.append(inp.get("tool_name"))
            if (a is None) != (b is None) or (ka is None) != (kb is None):
                diffs.append((inp.get("tool_name"), str(inp.get("tool_input"))[:120], a is not None, b is not None))

        def wrap(n):
            def w(inp, *a, **k):
                judge(inp)
                return orig[n](inp, *a, **k)
            return w
        for n in orig:
            setattr(ds, n, wrap(n))
        try:
            suite = unittest.TestSuite()
            for mod in ("test_keys", "test_xli435", "test_off", "test_proof"):
                suite.addTests(unittest.defaultTestLoader.loadTestsFromName(mod))
            unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        finally:
            for n, f in orig.items():
                setattr(ds, n, f)
        self.assertEqual(diffs, [])
        self.assertGreaterEqual(len(seen), 300)
        print(f"\n  existing tests' calls compared: {len(seen)}", file=sys.stderr)


class HandBackIsNeverARefusal(GuardBase):
    """SubagentHandback passes whatever its text says (05afc29 refused it); SendMessage and briefs passed already."""

    def why(self, name, ti, cwd=None):
        return entry_reason(ds, self.inp(name, fill(ti), cwd))

    def test_text_only_tools_pass_with_text_naming_the_paths(self):
        for text in MENTIONS:
            for name, ti in (("SubagentHandback", {"message": text}), ("SendMessage", {"to": "x", "message": text}),
                             ("Agent", {"description": "d", "prompt": text}),
                             ("Task", {"description": "d", "prompt": text})):
                with self.subTest(name=name, text=text[:30]):
                    self.assertIsNone(self.why(name, ti))
                    self.assertIsNone(self.why(name, ti, HOME))
        self.assertIsNotNone(entry_reason(self.old, self.inp("SubagentHandback", {"message": fill(MENTIONS[0])})))

    def test_the_hook_runs_nothing_and_writes_the_report_to_no_file(self):
        """Nothing runs a hand-back report, and the hook puts its text in no file (an agent saving it to a file uses
        Write or Edit, judged exactly as before)."""
        mark = "handback-" + "q7" * 12
        for agent in (None, "a1b2c3d4"):
            inp = self.inp("SubagentHandback", {"message": mark + " " + fill(MENTIONS[2])})
            if agent:
                inp["agent_id"], inp["agent_type"] = agent, "general-purpose"
            self.assertIsNone(entry_reason(ds, inp))
        for root in (HOME, ds.CONF, harness.ROOT):
            for d, _dirs, names in os.walk(root):
                for n in names:
                    p = os.path.join(d, n)
                    if os.path.islink(p) or not os.path.isfile(p):
                        continue
                    with open(p, "rb") as f:
                        self.assertNotIn(mark.encode(), f.read(), p)

    def test_write_and_edit_text_is_refused_as_before_with_the_advice(self):
        for text in MENTIONS[:5]:
            for name, ti in (("Write", {"file_path": "@H@/work/notes.md", "content": text}),
                             ("Edit", {"file_path": "@H@/work/notes.md", "old_string": "a", "new_string": text})):
                with self.subTest(name=name, text=text[:30]):
                    self.assertEqual(self.why(name, ti), ds.KEY_DENY + " " + ADVICE[2])
        for t in ("@H@/@CFG@/@DS@/@KF@", "@H@/work/../@CFG@/@DS@/x.md", "~/@CFG@/@DS@/x.md", "@H@/work/dslink/x.md"):
            with self.subTest(target=t):
                self.assertEqual(self.why("Write", {"file_path": t, "content": "x"}), ds.KEY_DENY)
                self.assertEqual(self.why("Edit", {"file_path": t, "old_string": "a", "new_string": "b"}), ds.KEY_DENY)

    def test_review_and_transcript_hand_backs(self):
        n = 0
        for _kind, s in self.corpus():
            name, ti, cwd = self.shape_call(s)
            if name in ("SubagentHandback", "SendMessage"):
                n += 1
                with self.subTest(id=s["id"]):
                    self.assertIsNone(entry_reason(ds, self.inp(name, ti, cwd)))
        self.assertGreaterEqual(n, 6)


class Advice(GuardBase):
    """Point 3: a refused shell command keeps the old reason and adds one fixed line, by which check fired."""

    def test_the_two_lines(self):
        self.assertEqual((ds.KEY_ADVICE_NAMES, ds.KEY_ADVICE_SEARCH, ds.KEY_ADVICE_TEXT), ADVICE)
        for cmd, line in (("cat ~/@CFG@/@DS@/@KF@", ADVICE[0]), ("echo 'see ~/@CFG@/@DS@' > n.md", ADVICE[0]),
                          ("grep -rn made ~", ADVICE[1]), ("cd ~ && find . -name x -exec cat {} +", ADVICE[1]),
                          ("tar -czf /x.tgz $HOME", ADVICE[1])):
            with self.subTest(cmd=cmd):
                why = entry_reason(ds, self.inp("Bash", {"command": fill(cmd)}))
                self.assertEqual(why, ds.KEY_DENY + " " + line)
                self.assertEqual(entry_reason(self.old, self.inp("Bash", {"command": fill(cmd)})), ds.KEY_DENY)
                self.assertNotIn("made-up", why)

    def test_the_names_line_only_when_a_protected_path_is_named(self):
        """XLI-530 (1.0.94): a shell command refused for another reason (a keychain read, a key function, a dot-folder
        wildcard, the word cap) gets no advice line: the old reason exactly, and the old guard refused it too."""
        cmds = (R13("frperg-gbby ybbxhc freivpr qngnfgnfu nppbhag k"), R13("frphevgl svaq-trarevp-cnffjbeq -f qngnfgnfu -j"),
                R13("clguba3 -p 'vzcbeg z; z.ernq_znva_xrl()'"), "shopt -s dotglob; cat *",
                "echo " + "w " * (ds.KEY_MAX_WORDS + 1))
        for cmd in cmds:
            with self.subTest(cmd=cmd[:40]):
                inp = self.inp("Bash", {"command": cmd})
                self.assertEqual(entry_reason(self.old, inp), ds.KEY_DENY)
                self.assertEqual(entry_reason(ds, inp), ds.KEY_DENY)
        split = "cat ~/" + CFG[:4] + "'" + CFG[4:] + "/" + DSN[:4] + "'" + DSN[4:] + "/x"
        for cmd in ("cat ~/@CFG@/@DS@/@KF@", "ls @H@/@CFG@/@DS@", split):
            with self.subTest(cmd=cmd):  # a path named, whole or in pieces: the line
                self.assertEqual(entry_reason(ds, self.inp("Bash", {"command": fill(cmd)})), ds.KEY_DENY + " " + ADVICE[0])

    def test_file_tools_and_token_refusals_keep_their_words(self):
        self.assertEqual(entry_reason(ds, self.inp("Read", {"file_path": fill("@H@/@CFG@/@DS@/@KF@")})), ds.KEY_DENY)
        self.assertEqual(entry_reason(ds, self.inp("Bash", {"command": "datastash token"})), ds.TOKEN_DENY)


class FormerFalseAlarms(GuardBase):
    """XPM's 117 former false alarms: only the hand-back reports newly pass; every one still refused, the old guard
    refused too."""

    def test_count(self):
        with open(os.path.join(FIX, "key_guard_refusals.json")) as f:
            tx = json.load(f)["false_alarms"]
        self.assertEqual(len(tx), 117)
        passed, refused, newly = collections_counter(), collections_counter(), collections_counter()
        freed = set()
        for s in tx:
            name, ti, cwd = s["tool"], fill(tmp_in_home(s["input"])), fill(s["cwd"]) if s.get("cwd") else None
            why = entry_reason(ds, self.inp(name, ti, cwd))
            was = entry_reason(self.old, self.inp(name, ti, cwd))
            (refused if why else passed)[name] += 1
            if why is None and was is not None:
                newly[name] += 1
                if name not in CHANGED and freed_by_third_word(self.old, self.inp(name, ti, cwd)):
                    freed.add(s["id"])  # a probe case name: the third deny word was its only refusal
                    continue
                self.assertIn(name, CHANGED, s["id"])  # only hand-back reports pass where 05afc29 refused
            if why is not None:
                self.assertIsNotNone(was, s["id"])
        print(f"\n  former false alarms: {sum(passed.values())} of 117 pass now {dict(passed)} (newly passing "
              f"{dict(newly)}; the rest passed 05afc29 too in this throwaway home); still refused {dict(refused)}",
              file=sys.stderr)
        self.assertGreater(sum(newly.values()), 0)
        self.assertEqual(freed, {i for i in FREED_BY_THIRD_WORD if i.startswith("xpm-")})


def collections_counter():
    import collections
    return collections.Counter()


if __name__ == "__main__":
    unittest.main()
