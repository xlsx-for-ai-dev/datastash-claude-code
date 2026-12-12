#!/usr/bin/env python3
"""Offline tests for XLI-932b1 (the file-map recorder): the PostToolUse hook notes which files a session touched, in a
journal per unit (a repo root or a start folder), and the Agent/Task PreToolUse hook keeps one small brief record. Paths
only: never file contents or prompt text. A secret path is never recorded. The recorder fails silent.
The interface these tests pin (plan v3 D1, v2 D1.1-D1.3):
- ds.filemap_denied(path, cwd) -> True means never recorded; it calls token_tool_deny, proof_file_deny and key_path_deny
  (with the synthetic Read input), map_skip and _fp_own_file, plus a named list; a raising deny function counts as refused.
- ds.filemap_note(inp) is what cmd_agent_tool calls; it never prints, and cmd_agent_tool never fails because of it.
- Journal: STATE/filemap-journal-<U>.jsonl, U = "r-" + sha256(root)[:20] (root = nearest ancestor holding .git, a pure
  os.path walk, no git process) else "p-" + sha256(start folder of the session, else realpath(cwd))[:20]; lines
  {"t", "a", "p", "k", "s"} (k "r" read, "e" edit, "b" bash), mode 600, a journal over 1 MB is skipped.
- Brief: STATE/filemap-brief-<tool_use_id>.json = {"card", "named", "at"} on PreToolUse of Agent/Task.
No network, no key; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli932_record.py"""
import hashlib
import json
import os
import shlex
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_status import Base, ds, WB  # noqa: E402  (the same harness, plugin copy and fixtures)

OWN_ID = "11111111-aaaa-bbbb-cccc-000000000001"
NEW_NAMES = ("filemap_denied", "filemap_note")
DENY_FUNCS = ("token_tool_deny", "proof_file_deny", "key_path_deny")


def unit_repo(root):
    return "r-" + hashlib.sha256(root.encode()).hexdigest()[:20]


def unit_plain(folder):
    return "p-" + hashlib.sha256(folder.encode()).hexdigest()[:20]


def journal_name(unit):
    return f"filemap-journal-{unit}.jsonl"


def argv0(args):
    first = args.split()[:1] if isinstance(args, str) else list(args)[:1]
    return os.path.basename(str(first[0])) if first else ""


def write(path, text="placeholder\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class RecBase(Base):
    def setUp(self):
        for name in NEW_NAMES:  # red at base by assertion, never by AttributeError (first, so no state is set up to leak)
            self.assertTrue(callable(getattr(ds, name, None)), f"the plugin has no {name} yet")
        super().setUp()
        self.world = os.path.realpath(harness.tmpdir(self, prefix="fm-"))
        self.repo1 = os.path.join(self.world, "repo1")
        self.repo2 = os.path.join(self.world, "repo2")
        self.plain = os.path.join(self.world, "plain")
        os.makedirs(os.path.join(self.repo1, ".git"))
        os.makedirs(self.repo2)
        write(os.path.join(self.repo2, ".git"), "gitdir: /elsewhere/.git/worktrees/repo2\n")  # a worktree: .git is a file
        self.app = write(os.path.join(self.repo1, "src", "app.py"), "print('hi')\n")
        self.util = write(os.path.join(self.repo2, "lib", "util.py"), "x = 1\n")
        self.notes = write(os.path.join(self.plain, "notes.txt"), "plain\n")
        self.git_calls = []
        real_init = subprocess.Popen.__init__

        def spy(proc, args, *a, **k):
            self.git_calls.append(args)
            return real_init(proc, args, *a, **k)
        patcher = mock.patch.object(subprocess.Popen, "__init__", spy)
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- inputs and the hook ---
    def inp(self, tool, event="PostToolUse", sid="sess1", cwd=None, **tool_input):
        d = {"session_id": sid, "hook_event_name": event, "tool_name": tool, "tool_input": tool_input,
             "cwd": cwd or self.repo1}
        if event.startswith("PostToolUse"):
            d["tool_response"] = {"output": "ok"}
        return d

    def run_hook(self, inp):
        ds.hook_input = lambda: inp
        return self.run_cmd(ds.cmd_agent_tool, [])

    def post(self, tool, **kw):
        rc, out, err = self.run_hook(self.inp(tool, **kw))
        self.assertEqual((rc, out, err), (0, "", ""))

    # --- what was recorded ---
    def journals(self):
        out = {}
        for n in sorted(os.listdir(ds.STATE)):
            if n.startswith("filemap-journal-") and n.endswith(".jsonl"):
                with open(os.path.join(ds.STATE, n)) as f:
                    out[n] = [json.loads(x) for x in f.read().splitlines() if x.strip()]
        return out

    def lines(self):
        return [x for v in self.journals().values() for x in v]

    def paths(self):
        return [x["p"] for x in self.lines()]

    def control(self):
        """A normal touch must be recorded (so a test of 'nothing recorded' is red where nothing records at all)."""
        before = len(self.lines())
        self.post("Read", file_path=self.app)
        self.assertEqual(len(self.lines()), before + 1, "a plain Read of a tracked file was not recorded")
        self.assertEqual(self.lines()[-1]["p"], self.app)


class Touches(RecBase):
    """T1: a Read, Edit or Bash on a file is recorded; a Bash token that is not a file is not."""

    def test_read_and_edit_record_the_real_path_with_exactly_five_keys(self):
        self.post("Read", file_path=self.app)
        self.post("Edit", file_path=self.util, cwd=self.repo2, old_string="x", new_string="y")
        by_path = {x["p"]: x for x in self.lines()}
        self.assertEqual(sorted(by_path), sorted([self.app, self.util]))
        for x in by_path.values():
            self.assertEqual(sorted(x), ["a", "k", "p", "s", "t"])
            self.assertEqual(x["s"], "sess1")
            self.assertEqual(x["a"], "")
            self.assertIsInstance(x["t"], (int, float))
            self.assertFalse(isinstance(x["t"], bool))
            self.assertLess(abs(time.time() - x["t"]), 300)
        self.assertEqual(by_path[self.app]["k"], "r")
        self.assertEqual(by_path[self.util]["k"], "e")

    def test_a_helper_call_carries_its_agent_id(self):
        inp = self.inp("Read", file_path=self.app)
        inp["agent_id"] = "agentabc123"
        rc, out, err = self.run_hook(inp)
        self.assertEqual((rc, out, err), (0, "", ""))
        (line,) = self.lines()
        self.assertEqual((line["a"], line["p"]), ("agentabc123", self.app))

    def test_write_multiedit_notebook_grep_and_glob_on_a_file_record_it(self):
        nb = write(os.path.join(self.repo1, "nb.ipynb"), "{}")
        write(os.path.join(self.repo1, "src", "new.py"), "a = 1\n")
        self.post("Write", file_path=os.path.join(self.repo1, "src", "new.py"), content="a = 1\n")
        self.post("MultiEdit", file_path=self.app, edits=[{"old_string": "a", "new_string": "b"}])
        self.post("NotebookEdit", notebook_path=nb, new_source="1")
        self.post("Grep", pattern="hi", path=self.util, cwd=self.repo2)
        got = set(self.paths())
        self.assertEqual(got, {os.path.join(self.repo1, "src", "new.py"), self.app, nb, self.util})

    def test_grep_and_glob_on_a_folder_or_with_no_path_record_nothing(self):
        self.control()
        n = len(self.lines())
        self.post("Grep", pattern="hi", path=os.path.join(self.repo1, "src"))
        self.post("Grep", pattern="hi")
        self.post("Glob", pattern="**/*.py", path=self.repo1)
        self.post("Glob", pattern="**/*.py")
        self.assertEqual(len(self.lines()), n)

    def test_a_path_through_a_symlink_is_recorded_as_its_real_path(self):
        link = os.path.join(self.world, "link-to-repo1")
        os.symlink(self.repo1, link)
        self.post("Read", file_path=os.path.join(link, "src", "app.py"))
        self.assertEqual(self.paths(), [self.app])
        self.assertIn(journal_name(unit_repo(self.repo1)), self.journals())

    def test_bash_records_existing_files_only(self):
        self.post("Bash", command=f"cat {self.app} {self.repo1}/src/missing.py {os.path.join(self.repo1, 'src')} "
                                   "https://example.com/a/b.html hello/world")
        self.assertEqual(self.paths(), [self.app])
        self.assertEqual(self.lines()[0]["k"], "b")

    def test_bash_joins_relative_tokens_to_the_cwd(self):
        self.post("Bash", command="python3 -m pytest src/app.py nothere.py", cwd=self.repo1)
        self.assertEqual(self.paths(), [self.app])

    def test_bash_with_only_non_file_tokens_records_nothing(self):
        self.control()
        n = len(self.lines())
        self.post("Bash", command="ls -la src/ && echo done/now && git status")
        self.post("Bash", command="echo 'unterminated")
        self.assertEqual(len(self.lines()), n)


class SecretPaths(RecBase):
    """T2: one test per secret item; each is never recorded. Each also holds when the other layers are switched off, so
    dropping that clause turns exactly that test red."""

    def layer_off(self, group):
        off = {"map_skip": lambda p: False, "_fp_own_file": lambda p: False}
        none = lambda inp: None  # noqa: E731
        if group == "i":  # the three deny functions are the only layer left
            pass
        elif group == "ii":  # map_skip is the only layer left
            off.pop("map_skip")
            off.update({n: none for n in DENY_FUNCS})
        elif group == "ssh":  # the dot-folder list is the only layer left
            off.update({n: none for n in DENY_FUNCS})
        else:  # "iii": the named list is the only layer left
            off.update({n: none for n in DENY_FUNCS})
        stack = [mock.patch.object(ds, k, v) for k, v in off.items()]
        for p in stack:
            p.start()
            self.addCleanup(p.stop)

    def secret_case(self, group, path):
        write(path)
        self.control()
        n = len(self.lines())
        self.assertTrue(ds.filemap_denied(path, self.repo1), path)
        self.assertFalse(ds.filemap_denied(self.app, self.repo1))
        self.post("Read", file_path=path)
        self.post("Edit", file_path=path, old_string="a", new_string="b")
        self.post("Bash", command=f"cat {path}")
        self.assertEqual(len(self.lines()), n, "a secret path was recorded: " + path)
        if group is None:  # no layer is switched off: the existing layers alone must refuse it
            return
        self.layer_off(group)
        self.assertTrue(ds.filemap_denied(path, self.repo1), "not refused by its own layer: " + path)
        self.post("Read", file_path=path)
        self.assertEqual(len(self.lines()), n, "a secret path was recorded: " + path)

    def test_credentials_json(self):
        # XLI-932b1 ruling 3: the name leaves the named list; the "credential" substring in the secret-store guard's
        # named list (not map_skip) still refuses it, with every layer ON (no clause (iii) only isolation).
        self.secret_case(None, os.path.join(os.environ["HOME"], ".claude", ".credentials.json"))
        self.secret_case(None, os.path.join(self.repo1, ".credentials.json"))

    def test_git_credentials(self):
        self.secret_case("iii", os.path.join(self.repo1, ".git-credentials"))

    def test_pgpass(self):
        self.secret_case("iii", os.path.join(self.repo1, ".pgpass"))

    def test_netrc(self):
        self.secret_case("iii", os.path.join(self.repo1, ".netrc"))

    def test_my_token_txt(self):
        self.secret_case("iii", os.path.join(self.repo1, "my_token.txt"))

    def test_gh_hosts_yml(self):
        self.secret_case("iii", os.path.join(os.environ["HOME"], ".config", "gh", "hosts.yml"))

    def test_env_local(self):
        self.secret_case("iii", os.path.join(self.repo1, ".env.local"))

    def test_a_name_ending_dot_env(self):
        self.secret_case("iii", os.path.join(self.repo1, "prod.env"))

    def test_api_key_txt(self):
        self.secret_case("iii", os.path.join(self.repo1, "api_key.txt"))

    def test_a_folder_named_keys(self):
        self.secret_case("iii", os.path.join(self.repo1, "keys", "a.json"))

    def test_the_named_list_ignores_letter_case(self):
        self.secret_case("iii", os.path.join(self.repo1, ".PgPass"))

    def test_id_ed25519(self):
        self.secret_case("ii", os.path.join(self.repo1, "id_ed25519"))

    def test_server_key(self):
        self.secret_case("ii", os.path.join(self.repo1, "certs", "server.key"))

    def test_a_secrets_folder(self):
        self.secret_case("ii", os.path.join(self.repo1, "secrets", "notes.txt"))

    def test_ssh_config(self):
        self.secret_case("ssh", os.path.join(os.environ["HOME"], ".ssh", "config"))

    def test_the_login_token_file(self):
        self.secret_case("i", os.path.join(ds.CONF, "login.access.json"))

    def test_an_agent_proof_file(self):
        self.secret_case("i", ds.proof_path("x"))

    def test_an_agent_key_file(self):
        self.secret_case("i", ds.key_path("web-app"))

    def test_the_three_deny_functions_are_called_with_the_synthetic_read_input(self):
        seen = {}

        def spy(name):
            def f(inp):
                seen.setdefault(name, []).append(inp)
                return None
            return f
        with mock.patch.multiple(ds, **{n: spy(n) for n in DENY_FUNCS}):
            self.assertFalse(ds.filemap_denied(self.app, self.repo1))
        want = {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": self.app},
                "cwd": self.repo1}
        for n in DENY_FUNCS:
            self.assertEqual(seen.get(n), [want], n)

    def test_a_deny_function_that_raises_refuses_the_path(self):
        self.control()
        n = len(self.lines())
        for name in DENY_FUNCS:
            with self.subTest(name):
                def boom(inp):
                    raise RuntimeError("cannot tell")
                with mock.patch.object(ds, name, boom):
                    self.assertTrue(ds.filemap_denied(self.app, self.repo1))
                    self.post("Read", file_path=self.app)
                    self.post("Bash", command=f"cat {self.app}")
                self.assertEqual(len(self.lines()), n, name + " raised and the path was recorded")


class Guards(RecBase):
    """T3: the person's main session, an off folder and a private folder record nothing."""

    def set_off(self, folder):
        before = ds.read_json(ds.CONSENT_PATH, {})
        self.addCleanup(ds.write_private, ds.CONSENT_PATH, json.dumps(before))
        c = json.loads(json.dumps(before))
        c.setdefault("off", {})[folder] = {"name": "web-app"}
        ds.write_private(ds.CONSENT_PATH, json.dumps(c))
        self.assertTrue(ds.is_off(folder))

    def test_the_persons_main_session_records_nothing(self):
        self.control()
        n = len(self.lines())
        ds.write_private(ds._main_path("main1"), "{}")
        self.post("Read", sid="main1", file_path=self.util)
        self.post("Bash", sid="main1", command=f"cat {self.util}")
        self.assertEqual(len(self.lines()), n)

    def test_an_off_folder_records_nothing(self):
        self.control()
        n = len(self.lines())
        self.set_off(self.folder)
        self.post("Read", file_path=self.util, cwd=self.folder)
        self.post("Bash", command=f"cat {self.util}", cwd=self.folder)
        self.assertEqual(len(self.lines()), n)

    def test_a_private_folder_records_nothing(self):
        self.control()
        n = len(self.lines())
        ds.write_private(ds.conf_path("web-app"), json.dumps({"name": "web-app", "agent_id": OWN_ID, "workbook_id": WB,
                                                              "projects": [self.folder]}))
        self.addCleanup(ds._drop, ds.PRIVATE_PATH)
        self.assertTrue(ds.note_private({"agent_id": OWN_ID, "private": True}, OWN_ID))
        self.assertTrue(ds.is_private(self.folder))
        self.post("Read", file_path=self.util, cwd=self.folder)
        self.post("Bash", command=f"cat {self.util}", cwd=self.folder)
        self.assertEqual(len(self.lines()), n)


class Brief(RecBase):
    """T4: the Agent/Task PreToolUse hook keeps the card and the named paths, never the prompt text."""

    def brief_input(self, tool="Agent", tid="toolu_01abc", description="XLI-123 fix the thing", prompt=None, cwd=None):
        prompt = prompt if prompt is not None else (
            f"ZEBRAQUOKKA please change {self.app} and ~/notes/plan.md, and check {self.repo1}/.env.local and "
            "~/.ssh/config. Keep this sentence out of any file.")
        d = self.inp(tool, event="PreToolUse", cwd=cwd, description=description, prompt=prompt,
                     subagent_type="general-purpose")
        d["tool_use_id"] = tid
        return d

    def brief(self, tid="toolu_01abc"):
        p = os.path.join(ds.STATE, f"filemap-brief-{tid}.json")
        self.assertTrue(os.path.exists(p), "no brief record at " + p)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        with open(p) as f:
            text = f.read()
        return json.loads(text), text

    def test_the_brief_holds_the_card_and_the_filtered_named_paths(self):
        home = os.environ["HOME"]
        write(os.path.join(home, "notes", "plan.md"))
        write(os.path.join(self.repo1, ".env.local"))
        write(os.path.join(home, ".ssh", "config"))
        for tool in ("Agent", "Task"):
            with self.subTest(tool):
                rc, out, err = self.run_hook(self.brief_input(tool=tool, tid="toolu_" + tool))
                self.assertEqual((rc, out, err), (0, "", ""))
                rec, text = self.brief("toolu_" + tool)
                self.assertEqual(sorted(rec), ["at", "card", "named"])
                self.assertEqual(rec["card"], "XLI-123")
                self.assertEqual(sorted(rec["named"]), sorted([self.app, os.path.join(home, "notes", "plan.md")]))
                self.assertIsInstance(rec["at"], (int, float))
                for bad in ("ZEBRAQUOKKA", "Keep this sentence", "please change", "fix the thing", ".env.local",
                            ".ssh"):
                    self.assertNotIn(bad, text)

    def test_the_card_comes_from_the_first_400_characters_of_the_prompt_when_the_description_has_none(self):
        self.run_hook(self.brief_input(tid="toolu_p1", description="fix the thing", prompt="card XLI-456 " + "x " * 50))
        self.assertEqual(self.brief("toolu_p1")[0]["card"], "XLI-456")
        self.run_hook(self.brief_input(tid="toolu_p2", description="fix the thing", prompt="y " * 300 + " XLI-789"))
        self.assertIsNone(self.brief("toolu_p2")[0]["card"])

    def test_a_brief_is_only_for_agent_and_task_calls_and_records_no_journal_line(self):
        self.run_hook(self.brief_input(tid="toolu_ok"))
        self.brief("toolu_ok")
        self.assertEqual(self.lines(), [])
        before = sorted(os.listdir(ds.STATE))
        for tool, tid in (("Read", "toolu_r"), ("Bash", "toolu_b")):
            d = self.inp(tool, event="PreToolUse", file_path=self.app, command="ls")
            d["tool_use_id"] = tid
            self.run_hook(d)
        self.assertEqual([n for n in os.listdir(ds.STATE) if n.startswith("filemap-")],
                         [n for n in before if n.startswith("filemap-")])

    def brief_file(self, tid):
        return os.path.join(ds.STATE, f"filemap-brief-{tid}.json")

    def test_b_control_a_normal_folder_writes_a_brief(self):
        self.run_hook(self.brief_input(tid="toolu_ctl", cwd=self.folder))
        self.assertTrue(os.path.exists(self.brief_file("toolu_ctl")))

    def test_b_off_an_off_folder_writes_no_brief(self):
        before = ds.read_json(ds.CONSENT_PATH, {})
        self.addCleanup(ds.write_private, ds.CONSENT_PATH, json.dumps(before))
        c = json.loads(json.dumps(before))
        c.setdefault("off", {})[self.folder] = {"name": "web-app"}
        ds.write_private(ds.CONSENT_PATH, json.dumps(c))
        self.assertTrue(ds.is_off(self.folder))
        rc, out, err = self.run_hook(self.brief_input(tid="toolu_off", cwd=self.folder))
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertFalse(os.path.exists(self.brief_file("toolu_off")))

    def test_b_private_a_private_folder_writes_no_brief(self):
        ds.write_private(ds.conf_path("web-app"), json.dumps({"name": "web-app", "agent_id": OWN_ID, "workbook_id": WB,
                                                              "projects": [self.folder]}))
        self.addCleanup(ds._drop, ds.PRIVATE_PATH)
        self.assertTrue(ds.note_private({"agent_id": OWN_ID, "private": True}, OWN_ID))
        self.assertTrue(ds.is_private(self.folder))
        rc, out, err = self.run_hook(self.brief_input(tid="toolu_priv", cwd=self.folder))
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertFalse(os.path.exists(self.brief_file("toolu_priv")))


class Speed(RecBase):
    """T5: a 64 KB Bash command records in under 50 ms, and the shell split is bounded."""

    def test_a_64kb_bash_command_records_in_under_50_ms(self):
        cmd = f"cat {self.app} " + "ab " * 21000
        self.assertGreater(len(cmd), 60000)
        inp = self.inp("Bash", command=cmd)
        seen = []
        real_split = shlex.split

        def spy(s, *a, **k):
            seen.append(len(s))
            return real_split(s, *a, **k)
        best = None
        with mock.patch.object(shlex, "split", spy):
            for _ in range(5):
                t0 = time.perf_counter()
                ds.filemap_note(inp)
                took = time.perf_counter() - t0
                best = took if best is None else min(best, took)
        self.assertEqual(set(self.paths()), {self.app}, "the 64 KB command did not record its file")
        self.assertLess(best, 0.05)
        self.assertTrue(all(n <= 4000 for n in seen), f"shlex.split got {max(seen)} characters (limit 4000)")


class Units(RecBase):
    """T6: one journal per unit (repo root or start folder), never per session; no git process in the hook."""

    def test_two_repos_and_one_plain_path_land_in_three_unit_journals(self):
        self.post("Read", file_path=self.app)
        self.post("Read", file_path=self.util, cwd=self.repo2)
        self.post("Read", file_path=self.notes, cwd=self.plain)
        start = ds._start_rec("sess1")["folder"]
        self.assertNotEqual(start, self.plain)
        want = {journal_name(unit_repo(self.repo1)): [self.app], journal_name(unit_repo(self.repo2)): [self.util],
                journal_name(unit_plain(start)): [self.notes]}
        got = {n: [x["p"] for x in v] for n, v in self.journals().items()}
        self.assertEqual(got, want)
        self.assertEqual([c for c in self.git_calls if argv0(c) == "git"], [], "a git process ran in the hook")

    def test_one_bash_command_naming_files_of_two_repos_writes_to_both(self):
        self.post("Bash", command=f"diff {self.app} {self.util}", cwd=self.world)
        got = {n: [x["p"] for x in v] for n, v in self.journals().items()}
        self.assertEqual(got, {journal_name(unit_repo(self.repo1)): [self.app],
                               journal_name(unit_repo(self.repo2)): [self.util]})

    def test_the_root_is_the_nearest_ancestor_holding_dot_git(self):
        inner = os.path.join(self.repo1, "vendor-lib")
        os.makedirs(os.path.join(inner, ".git"))
        f = write(os.path.join(inner, "deep", "mod", "m.py"))
        self.post("Read", file_path=f)
        self.post("Read", file_path=self.app)
        got = {n: [x["p"] for x in v] for n, v in self.journals().items()}
        self.assertEqual(got, {journal_name(unit_repo(inner)): [f], journal_name(unit_repo(self.repo1)): [self.app]})

    def test_a_session_with_no_start_record_uses_its_cwd(self):
        self.assertIsNone(ds._start_rec("nostart9"))
        self.post("Read", sid="nostart9", file_path=self.notes, cwd=self.plain)
        self.assertEqual(list(self.journals()), [journal_name(unit_plain(self.plain))])
        (line,) = self.lines()
        self.assertEqual((line["s"], line["p"]), ("nostart9", self.notes))

    def test_two_sessions_share_one_unit_journal(self):
        self.post("Read", sid="sess1", file_path=self.app)
        self.post("Read", sid="sess2", file_path=self.app)
        j = self.journals()
        self.assertEqual(list(j), [journal_name(unit_repo(self.repo1))])
        self.assertEqual(sorted(x["s"] for x in j[journal_name(unit_repo(self.repo1))]), ["sess1", "sess2"])


class Files(RecBase):
    """The journal file: mode 600, skipped over 1 MB; PreToolUse and failures record nothing."""

    def test_the_journal_is_mode_600(self):
        self.post("Read", file_path=self.app)
        p = os.path.join(ds.STATE, journal_name(unit_repo(self.repo1)))
        self.assertTrue(os.path.exists(p))
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.post("Read", file_path=self.app)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertEqual(len(self.journals()[journal_name(unit_repo(self.repo1))]), 2)

    def test_a_journal_over_1mb_is_skipped(self):
        self.control()
        p = os.path.join(ds.STATE, journal_name(unit_repo(self.repo1)))
        with open(p, "wb") as f:
            f.write(b"x" * 1_100_000)
        os.chmod(p, 0o600)
        self.post("Read", file_path=self.app)
        self.post("Bash", command=f"cat {self.app}")
        self.assertEqual(os.path.getsize(p), 1_100_000)

    def test_nothing_is_recorded_before_the_tool_ran_or_when_it_failed(self):
        self.control()
        n = len(self.lines())
        for tool, kw in (("Read", {"file_path": self.util}), ("Edit", {"file_path": self.util}),
                         ("Bash", {"command": f"cat {self.util}"}), ("Grep", {"pattern": "x", "path": self.util})):
            self.post(tool, event="PreToolUse", cwd=self.repo2, **kw)
            self.post(tool, event="PostToolUseFailure", cwd=self.repo2, **kw)
        self.assertEqual(len(self.lines()), n)
        self.assertEqual([x for x in os.listdir(ds.STATE) if x.startswith("filemap-brief-")], [])


class Silent(RecBase):
    """The recorder fails silent: the hook prints nothing and its answer is unchanged."""

    INPUTS = (
        ("PostToolUse", "Read"), ("PostToolUse", "Bash"), ("PostToolUse", "Edit"), ("PreToolUse", "Read"),
        ("PreToolUse", "Agent"), ("PostToolUseFailure", "Bash"),
    )

    def make(self, event, tool):
        kw = {"Read": {"file_path": self.app}, "Edit": {"file_path": self.app, "old_string": "a", "new_string": "b"},
              "Bash": {"command": f"cat {self.app}"},
              "Agent": {"description": "XLI-1 x", "prompt": f"see {self.app}"}}[tool]
        d = self.inp(tool, event=event, **kw)
        d["tool_use_id"] = "toolu_silent"
        return d

    def test_the_answer_is_the_same_with_and_without_the_recorder_and_prints_nothing(self):
        recorded_any = False
        for event, tool in self.INPUTS:
            with self.subTest(event=event, tool=tool):
                with mock.patch.object(ds, "filemap_note", lambda inp: None):
                    without = self.run_hook(self.make(event, tool))
                before = len(self.lines())
                with_it = self.run_hook(self.make(event, tool))
                recorded_any = recorded_any or len(self.lines()) > before
                self.assertEqual(with_it, without)
                self.assertEqual(with_it, (0, "", ""))
        self.assertTrue(recorded_any, "the recorder recorded nothing")

    def test_a_recorder_that_raises_never_fails_or_prints(self):
        self.control()
        for exc in (RuntimeError("boom"), OSError("disk"), SystemExit(3)):
            with self.subTest(type(exc).__name__):
                def boom(inp, exc=exc):
                    raise exc
                with mock.patch.object(ds, "filemap_note", boom):
                    self.assertEqual(self.run_hook(self.make("PostToolUse", "Read")), (0, "", ""))

    def test_a_journal_that_cannot_be_opened_does_not_fail_the_hook(self):
        self.control()
        p = os.path.join(ds.STATE, journal_name(unit_repo(self.repo1)))
        os.replace(p, p + ".moved")
        os.mkdir(p)  # a folder where the journal file should be: the append fails
        self.assertEqual(self.run_hook(self.make("PostToolUse", "Read")), (0, "", ""))
        self.assertEqual(self.run_hook(self.make("PostToolUse", "Bash")), (0, "", ""))


if __name__ == "__main__":
    unittest.main(verbosity=1)
