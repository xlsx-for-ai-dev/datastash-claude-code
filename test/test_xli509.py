#!/usr/bin/env python3
"""Offline tests for XLI-509 (plugin 1.0.71): the uninstall pick step, and agents a computer makes by mistake.
Found in the owner's own install and uninstall round on his Mac (11-29, plugin 1.0.67/1.0.68, a session in the home
folder):
- D1: /datastash:uninstall listed every agent on the account (24), not this computer's;
- D2: while the pick was open every prompt was read as names ("Not done: "after" is not on the list") and the session
  took no other input; now a sentence, "cancel" or "never mind" closes it ("Nothing was removed.") and goes on;
- D3: the typed names line was refused not_typed: the signer was this computer's agent keyed through the connector,
  not through this login (datastash: no_key); now each agent here is tried in turn; the model, piped and -p text still
  never pass;
- D4: a session in a git worktree, .claude/worktrees or a temp folder made an agent of its own ("wt-XXXX"); now it is
  the parent repo's session, or no agent's;
- D5: on a person's own computer the home folder never makes an agent (an install, a sign-in, a session);
- D6: the junk agents a computer made go by themselves on that computer (home-folder agents on a person's computer,
  worktree and temp agents never used, XLI-504's unused spares): switched off on datastash on their own key, rows kept,
  files moved to the datastash trash, never while a session listens as one, never another computer's, and this
  computer's login always stays;
- D7: what the plugin shows the person (the list, a refusal, the result) reaches the model's context too.
The range (owner: "it needs to work no matter what"): 1 agent on 1 computer, about 10 on 2, about 10 on 3, 30 on
several; a computer freshly signed in and one already signed in; home, repo and worktree sessions.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli509.py"""
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
import uuid
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_email_signin  # noqa: E402
import test_fleet_key  # noqa: E402
from test_install import ANSWER, LIST_ID, OWN, WB, proof_ok, ds  # noqa: E402

REAL_HERE_LIST = ds.here_list  # test_install's Base sets it to the whole list; these tests keep the real one


class EmailSignIn(test_email_signin.EmailSignIn):
    """test_email_signin's set-up (a computer signed in by the emailed code), without its own tests."""

    def setUp(self):
        super().setUp()
        ds.here_list = REAL_HERE_LIST


for _name in dir(test_email_signin.EmailSignIn):
    if _name.startswith("test_"):
        setattr(EmailSignIn, _name, None)

SESSION_ONE, SESSION_TWO = "s1", "s2"


def aid(n):
    return str(uuid.UUID(int=0x5090000 + n))


def akey(n):
    return "ldgr_ag_" + f"{n:04d}" + "k" * 36


def aanswer(n):
    return f"{n:04d}" + "A" * 39


class Pick(EmailSignIn):
    """The email login's uninstall pick, end to end. XLI-511 (owner 11-30) replaced the pick list with one question and
    the typed yes (test/test_xli511.py); what stays here is the pick's own parsing and what reaches the model."""

    def setUp(self):
        super().setUp()
        self.note_answers = []  # answers for the note POSTs, in turn (else the default answer)
        self.notes = []
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            if path == ds.AGENTS_NOTE_PATH:
                self.notes.append(body)
                if self.note_answers:
                    status, ans = self.note_answers.pop(0)
                    self.calls.append((method, path, key, body))
                    if status >= 400:
                        raise ds.ApiError(status, ans)
                    return status, "application/json", json.dumps(ans)
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http

    def here_agents(self, n, first=1):
        """n more agents set up on this computer (config, id, key and answer key here), each with its own folder."""
        out = []
        for i in range(first, first + n):
            name = f"here-{i}"
            folder = os.path.join(os.path.dirname(self.folder), name)
            os.makedirs(folder, exist_ok=True)
            ds.save_agent(name, aid(i), akey(i), WB, folder)
            c = ds.read_json(ds.conf_path(name), {})
            c["answer_store"] = ds.save_agent_answer(name, aanswer(i))
            ds.write_private(ds.conf_path(name), json.dumps(c))
            out.append((name, aid(i)))
        return out

    def server_list(self, here, elsewhere):
        agents = [{"agent_id": OWN, "name": "web-app", "visibility": "public"}]
        agents += [{"agent_id": i, "name": n, "visibility": "public"} for n, i in here]
        agents += [{"agent_id": aid(900 + j), "name": f"other-{j}", "visibility": "public"} for j in range(elsewhere)]
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": LIST_ID, "expires_in_seconds": 600, "agents": agents})
        return agents

    def open_pick(self, sid=SESSION_ONE):
        v, pid = self.slash("/datastash:uninstall", sid=sid)
        self.assertIn("Checking.", v["hookSpecificOutput"]["additionalContext"])
        self.check(pid)
        return self.stop(sid)["systemMessage"]

    def type_names(self, text, sid=SESSION_ONE, **kw):
        v, pid = self.prompt(text, sid=sid, **kw)
        if not (v or {}).get("decision"):
            if any(a[0][-1] == pid for a in self.spawned):
                self.assertEqual(ds.cmd_status_verify([pid]), 0)
        return v, pid

    # ---------------------------------------------------------------- D1, D3: the real pick flow, over the range
    def run_range(self, n_here, n_elsewhere, sid=SESSION_ONE, fresh=True):
        if fresh:
            self.signed_in_by_code()
            self.stop()
        here = self.here_agents(n_here)
        self.server_list(here, n_elsewhere)
        shown = self.open_pick(sid)
        for n, _ in here:
            self.assertIn(f"- {n} (public)", shown)
        self.assertIn("- web-app (public)", shown)
        for j in range(n_elsewhere):
            self.assertNotIn(f"other-{j}", shown)  # D1: another computer's agent is never on this computer's list
        picks = [n for n, _ in here][: max(1, n_here // 2)] if here else ["web-app"]
        ids = [i for n, i in here if n in picks] or [OWN]
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"run_id": None, "kind": "uninstall", "targets": ids,
                                                   "removed": picks, "this_agent_last": False})
        self.notes.clear()
        typed = ", ".join(picks)
        v, pid = self.type_names(typed, sid=sid)
        self.assertNotIn("decision", v or {})
        self.assertEqual(len(self.notes), 1)
        note = self.notes[0]
        self.assertEqual((note["kind"], sorted(note["targets"])), ("uninstall", sorted(ids)))
        signer = note["typed_proof"]["agent_id"]
        own_answer = ANSWER if signer == OWN else aanswer(next(k for k in range(1, 1000) if aid(k) == signer))
        self.assertTrue(proof_ok(note["typed_proof"], "uninstall", ids, pid, typed, own=signer, answer=own_answer))
        self.assertNotIn(signer, ids if len(ids) < n_here + 1 else [])  # an agent that stays signs first
        result = self.stop(sid)["systemMessage"]
        self.assertIn("Datastash is uninstalled from", result)
        nxt, _ = self.prompt("thanks", sid=sid)  # D7: the list and the result reach the model with the next prompt
        ctx = (nxt or {}).get("hookSpecificOutput", {}).get("additionalContext", "")
        self.assertIn("Datastash is uninstalled from", ctx)
        return note

    # ---------------------------------------------------------------- D2: a sentence or "cancel" closes the pick
    def test_names_line_tells_a_sentence_from_names(self):
        lst = {"list_id": LIST_ID, "agents": [{"id": aid(i), "name": n, "shut": False, "plain": True}
                                              for i, n in enumerate(("shop", "zs", "web-app", "MS"))]}
        for text in ("shop", "shop, zs", "shop and zs", "web-ap", "MS, zs, shop-2", '"shop"', "all", "this", "wt-4hy2"):
            self.assertTrue(ds.names_line(text, lst), text)
        for text in ("ask MS about shop after lunch", "after", "what was that about?", "please remove shop",
                     "hello", " ".join(["word"] * 150), "e.g. shop", "shop, i.e. the old one", "zs etc."):
            self.assertFalse(ds.names_line(text, lst), text)
        for text in ("cancel", "Never mind", "nevermind.", "NO", "stop!"):
            self.assertTrue(ds.pick_cancel(text), text)
        self.assertFalse(ds.pick_cancel("cancel shop"))

    # ---------------------------------------------------------------- D7: the list reaches the model
    def test_only_pick_lines_reach_the_model(self):
        """r2 H1: another line the plugin shows the person (a sign-in step's) never reaches the model's context."""
        self.signed_in_by_code()
        self.stop()
        ds.add_outcome(SESSION_ONE, "a sign-in line for the person only")
        out = self.hook(ds.cmd_agent_tool, {"session_id": SESSION_ONE, "hook_event_name": "PostToolUse",
                                           "tool_name": "Bash", "tool_input": {}, "cwd": self.folder})
        self.assertIn("a sign-in line for the person only", out["systemMessage"])
        self.assertNotIn("a sign-in line", out.get("hookSpecificOutput", {}).get("additionalContext", ""))
        ds.add_outcome(SESSION_ONE, "another line for the person only")
        self.stop()
        nxt, _ = self.prompt("thanks")
        self.assertNotIn("another line", json.dumps(nxt or {}))
        self.assertFalse(os.path.exists(ds._shown_path(SESSION_ONE)))


class FleetKeyNeverToModel(test_fleet_key.FleetKey):
    """r2 H1: the fleet key never reaches the model's context or a pickup file. XLI-697: nor the person's screen; it is
    saved to the config folder's fleet.key (and the outgoing copy), and those are the only files holding it."""

    def every_file_has_no_key(self):
        for root in {ds.CONF, ds.STATE}:
            for d, _subs, files in os.walk(root):
                for f in files:
                    if os.path.realpath(os.path.join(d, f)) == os.path.realpath(ds.FLEET_KEY_FILE):
                        continue
                    try:
                        with open(os.path.join(d, f), "rb") as fh:
                            data = fh.read()
                    except OSError:
                        continue
                    self.assertNotIn(test_fleet_key.FLEET_KEY.encode(), data, os.path.join(d, f))

    def test_a_fleet_key_line_never_reaches_model_context_or_a_pickup_file(self):
        key = test_fleet_key.FLEET_KEY
        for busy in (True, False):
            self.signed_in_person()
            self.calls.clear()
            with redirect_stdout(io.StringIO()):
                ds.cmd_fleet_key(["forget"])  # XLI-697: the second pass makes a new key (none already here)
            v, pid = self.prompt("datastash fleet-key create my-fleet --expires 1d")
            self.check(pid)
            seen = [v]
            if busy:  # a busy session: the step's line shows at the next tool call
                out = self.hook(ds.cmd_agent_tool, {"session_id": "s1", "hook_event_name": "PostToolUse",
                                                   "tool_name": "Bash", "tool_input": {}, "cwd": self.folder})
                self.assertEqual(out["systemMessage"], "datastash: " + ds.FLEET_SAVED_LINE)  # XLI-697: never shown
                seen.append(out.get("hookSpecificOutput") or {})
            else:
                self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds.FLEET_SAVED_LINE)
            self.every_file_has_no_key()
            seen.append(self.stop() or {})
            nxt, _ = self.prompt("thanks")
            seen.append((nxt or {}).get("hookSpecificOutput") or {})
            for x in seen:
                self.assertNotIn(key, json.dumps(x.get("hookSpecificOutput", x) if isinstance(x, dict) else x))
            self.assertFalse(os.path.exists(ds._shown_path("s1")))
            self.every_file_has_no_key()
        line = f"Fleet key **box** made. Here it is:\n\n{key}\n"  # a key-shaped line (XLI-697: none is made any more)
        ds.remember_pick("s1", line)  # even a caller by mistake: a key-shaped line is never saved or sent
        self.assertFalse(os.path.exists(ds._shown_path("s1")))
        self.assertIsNone(ds.shown_ai(line))


for _name in dir(test_fleet_key.FleetKey):
    if _name.startswith("test_"):
        setattr(FleetKeyNeverToModel, _name, None)


class Folders(EmailSignIn):
    """D4 and D5: worktree, temp and home-folder sessions never make agents of their own."""

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                       env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull))

    def repo_with_worktree(self):
        repo = os.path.join(os.path.dirname(self.folder), "repo")
        os.makedirs(repo)
        self.git("init", "-q", cwd=repo)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x",
                 cwd=repo)
        wt = os.path.join(os.path.dirname(self.folder), "wt-4HY2")
        self.git("worktree", "add", "-q", wt, cwd=repo)
        return repo, wt

    def test_a_worktree_uses_the_parent_repos_folder(self):
        repo, wt = self.repo_with_worktree()
        sub = os.path.join(wt, "src")
        os.makedirs(sub)
        cc = os.path.join(repo, ".claude", "worktrees", "agent-a1b2")
        os.makedirs(os.path.join(cc, "lib"))
        for folder in (wt, sub, cc, os.path.join(cc, "lib")):
            self.assertEqual(ds.worktree_parent(folder), os.path.realpath(repo), folder)
            self.session_in(folder)  # XLI-669: a session started in that folder
            self.assertEqual(ds.project_of({"cwd": folder}), os.path.realpath(repo), folder)
            self.assertFalse(ds.linkable(folder), folder)
            self.assertTrue(ds.throwaway_folder(folder), folder)
            self.assertIsNone(ds.auto_setup_name(folder, None), folder)
        self.assertIsNone(ds.worktree_parent(repo))  # the main checkout is a project of its own
        self.assertTrue(ds.linkable(repo))
        self.assertIsNone(ds.worktree_parent(self.folder))  # no git at all

    def test_a_worktree_session_is_its_repos_agent_and_never_registers(self):
        repo, wt = self.repo_with_worktree()
        ds.save_agent("repo", aid(1), akey(1), WB, repo)
        self.session_in(wt)  # XLI-669: a session started in the worktree
        got = ds.agent_for(ds.project_of({"cwd": wt}))
        self.assertEqual(got["slug"], "repo")
        self.assertEqual(ds.auto_name(ds.project_of({"cwd": wt}), None), ("linked", "repo"))

    def test_a_worktree_with_its_own_agent_keeps_it(self):
        """r2 M1: only a worktree with no agent of its own maps to the parent repo's agent."""
        repo, wt = self.repo_with_worktree()
        ds.save_agent("repo-agent", aid(1), akey(1), WB, repo)
        ds.save_agent("builder", aid(2), akey(2), WB, None)
        c = ds.read_json(ds.conf_path("builder"), {})
        c["projects"] = [os.path.realpath(wt)]  # a fleet builder's own long-lived worktree, linked before 1.0.71
        ds.write_private(ds.conf_path("builder"), json.dumps(c))
        sub = os.path.join(wt, "src")
        os.makedirs(sub)
        for folder in (wt, sub):
            self.session_in(folder)  # XLI-669: a session started in that folder
            self.assertEqual(ds.project_of({"cwd": folder}), folder)
            self.assertEqual(ds.agent_for(ds.project_of({"cwd": folder}))["slug"], "builder", folder)
        other = os.path.join(repo, ".claude", "worktrees", "agent-x")  # a worktree with no agent: the repo's
        os.makedirs(other)
        self.session_in(other)  # XLI-669: a session started in that folder
        self.assertEqual(ds.project_of({"cwd": other}), os.path.realpath(repo))
        self.assertEqual(ds.agent_for(ds.project_of({"cwd": other}))["slug"], "repo-agent")

    def test_a_worktree_of_a_repo_with_no_agent_makes_none(self):
        repo, wt = self.repo_with_worktree()
        self.signed_in_by_code()
        self.stop()
        before = {a["slug"] for a in ds.all_agents()}
        self.assertIsNone(ds.auto_setup_name(wt, None))
        self.assertEqual({a["slug"] for a in ds.all_agents()}, before)

    def test_a_submodule_is_not_a_worktree(self):
        sub = os.path.join(os.path.dirname(self.folder), "outer", "inner")
        os.makedirs(os.path.join(os.path.dirname(sub), ".git", "modules", "inner"))
        os.makedirs(sub)
        with open(os.path.join(sub, ".git"), "w") as f:
            f.write("gitdir: ../.git/modules/inner\n")
        self.assertIsNone(ds.worktree_parent(sub))

    def test_a_temp_folder_is_throwaway(self):
        with mock.patch.object(ds, "_temp_roots", lambda: [os.path.dirname(self.folder)]), \
                mock.patch.object(ds, "HOME", "/nonexistent-home"):
            self.assertTrue(ds.throwaway_folder(self.folder))
            self.assertIsNone(ds.auto_setup_name(self.folder, None))

    def test_home_on_a_person_computer_never_makes_an_agent(self):
        with mock.patch.object(ds, "desktop_login", lambda: True):
            self.assertEqual(ds.auto_name(ds.HOME, None), ("main", None))
            self.assertEqual(ds.auto_name("/", None), ("main", None))
            self.assertIsNone(ds.auto_setup_name(ds.HOME, None))
            self.folder = ds.HOME
            self.session_in(self.folder)  # XLI-669: a session started in that folder
            v, _ = self.signed_in_by_code()  # sign in from the home folder: the computer signs in, no agent is made
            self.stop()
            self.assertTrue(ds.email_login())
            self.assertNotIn(ds.AGENT_REGISTER_PATH, self.paths())
            self.assertEqual([a for a in ds.all_agents() if not ds.is_person(a)], [])
            v, _ = self.slash("/datastash:install")
            self.assertEqual(v["reason"], ds._plain_typed(ds.MAIN_HERE_LINE))
            self.assertNotIn(ds.AGENT_REGISTER_PATH, self.paths())
        # an agent login (a fleet box's dedicated user, no desktop) keeps XLI-504's rule: the home folder is its agent's
        with mock.patch.object(ds, "desktop_login", lambda: False):
            self.assertEqual(ds.auto_name(ds.HOME, None)[0], "name")

    def test_a_repo_folder_on_a_person_computer_still_gets_its_agent(self):
        with mock.patch.object(ds, "desktop_login", lambda: True):
            self.assertEqual(ds.auto_name(self.folder, None), ("name", "web-app"))


class Junk(EmailSignIn):
    """D6: this computer's junk agents go by themselves, on their own keys; nothing else does."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
            os.environ.pop(k, None)  # a person at their own desktop, unless a test says otherwise
        self.signed_in_by_code()  # web-app: this computer's real agent, in its repo folder
        self.stop()
        self.used = set()  # agent ids datastash shows real use for
        inner = ds.http

        def http(method, path, key=None, body=None, form=None, timeout=40, accept="application/json"):
            who = next((a for a in ds.all_agents() if ds.read_key(a["slug"]) == key), None)
            me = str((who or {}).get("agent_id") or "").lower()
            if path.startswith(ds.STATUS_PATH):
                rows = [{"agent_id": me}] if me in self.used else []
                return 200, "application/json", json.dumps({"statuses": rows})
            if path.startswith(ds.INBOX_SENT_PATH):
                return 200, "application/json", json.dumps({"sent": []})
            if path.startswith(ds.AGENT_EVENTS_PATH):
                return 200, "application/json", json.dumps({"events": [{"kind": "presence_changed", "mine": True}],
                                                            "more": False})
            if path == ds.UNINSTALL_SELF_PATH:
                self.calls.append((method, path, key, body))
                return 200, "application/json", "{}"
            return inner(method, path, key=key, body=body, form=form, timeout=timeout, accept=accept)
        ds.http = http

    def agent(self, n, name, folder=None, home=None):
        ds.save_agent(name, aid(n), akey(n), WB, None)
        c = ds.read_json(ds.conf_path(name), {})
        if home is not None:
            c["home"] = home
        if folder is not None:  # as an older release saved it (1.0.71 never links a worktree)
            c["projects"] = [os.path.realpath(folder)]
        ds.write_private(ds.conf_path(name), json.dumps(c))
        return name

    def removed_keys(self):
        return [c[2] for c in self.calls if c[1] == ds.UNINSTALL_SELF_PATH]

    def test_junk_agents_go_on_a_person_computer(self):
        user = ds.slug(ds.user_name())
        gone_wt = os.path.join(os.path.dirname(self.folder), "wt-DDfJ")  # its worktree was removed since
        repo = os.path.join(os.path.dirname(self.folder), "repo")
        cc_wt = os.path.join(repo, ".claude", "worktrees", "x1")
        os.makedirs(cc_wt)
        self.agent(1, user, home=ds.HOME)
        self.agent(2, f"{user}-2")
        self.agent(3, f"{user}-3", home=ds.HOME)
        self.agent(4, "wt-ddfj", gone_wt)
        self.agent(5, "x1", cc_wt)
        self.agent(6, "used-wt", os.path.join(os.path.dirname(self.folder), "wt-gone2"))
        self.used.add(aid(6))
        ds.write_private(ds.conf_path("elsewhere"), json.dumps({"name": "elsewhere", "agent_id": aid(7),
                                                               "workbook_id": WB}))  # no key here: another computer's
        with mock.patch.object(ds, "desktop_login", lambda: True):
            done = ds.drop_junk(force=True)
        self.assertEqual(sorted(done), sorted([user, f"{user}-2", f"{user}-3", "wt-ddfj", "x1"]))
        self.assertEqual(sorted(self.removed_keys()), sorted(akey(n) for n in (1, 2, 3, 4, 5)))  # each on its own key
        left = {a["slug"] for a in ds.all_agents()}
        self.assertIn("web-app", left)  # this computer's real agent stays
        self.assertIn("used-wt", left)  # datastash shows it was used: kept
        self.assertIn("elsewhere", left)  # another computer's: never touched
        self.assertTrue(ds.email_login())  # the login stays
        trash = os.listdir(ds.spare_trash_dir())
        for s in (user, "wt-ddfj", "x1"):
            self.assertTrue(any(t.startswith(s + "-") for t in trash), (s, trash))
            self.assertIsNone(ds.read_key(s))

    def test_junk_agents_go_even_when_they_are_the_last_ones_and_the_login_stays(self):
        user = ds.slug(ds.user_name())
        ds.remove_agent_here("web-app", keep_box=True)
        self.agent(1, user, home=ds.HOME)
        self.agent(2, f"{user}-2")
        with mock.patch.object(ds, "desktop_login", lambda: True):
            self.assertEqual(len(ds.drop_junk(force=True)), 2)
        self.assertTrue(ds.email_login())
        self.assertTrue(os.path.isdir(ds.CONF))

    def test_home_agents_stay_on_an_agent_login(self):
        user = ds.slug(ds.user_name())
        self.agent(1, user, home=ds.HOME)
        with mock.patch.object(ds, "desktop_login", lambda: False):
            self.assertEqual(ds.drop_junk(force=True), [])
        self.assertIsNotNone(ds.read_key(user))

    def test_a_junk_agent_a_session_listens_as_is_kept(self):
        user = ds.slug(ds.user_name())
        self.agent(1, user, home=ds.HOME)
        fd = ds._take_listener_lock(user, "a-session")
        try:
            with mock.patch.object(ds, "desktop_login", lambda: True), \
                    mock.patch.object(ds, "_take_listener_lock", lambda s, sid: None):
                self.assertEqual(ds.drop_junk(force=True), [])
        finally:
            os.close(fd)
        self.assertIsNotNone(ds.read_key(user))

    def test_a_used_home_agent_on_a_person_computer_is_kept(self):
        """r2 H2: a home-folder agent with real use (status rows) is never removed by the sweep."""
        user = ds.slug(ds.user_name())
        self.agent(1, user, home=ds.HOME)
        self.agent(2, f"{user}-2")
        self.used.add(aid(1))
        with mock.patch.object(ds, "desktop_login", lambda: True):
            self.assertEqual(ds.drop_junk(force=True), [f"{user}-2"])
        self.assertIsNotNone(ds.read_key(user))
        self.assertNotIn(akey(1), self.removed_keys())

    def test_a_fleet_box_over_ssh_x_keeps_shop_zs_rv_and_magpie(self):
        """r2 H2: DISPLAY over ssh (ssh -X, or a tmux started from it) is never a person's desktop."""
        os.environ.update({"DISPLAY": "localhost:10.0", "SSH_CONNECTION": "10.0.0.5 50122 10.0.0.9 22",
                           "SSH_TTY": "/dev/pts/3"})
        for k in ("WAYLAND_DISPLAY", "XDG_SESSION_TYPE"):
            os.environ.pop(k, None)
        self.assertTrue(ds.desktop_login())
        self.assertFalse(ds.person_desktop())
        for n, name in enumerate(("shop", "zs", "rv", "magpie"), start=1):
            self.agent(n, name, home=ds.HOME)
            with mock.patch.object(ds, "user_name", lambda name=name: name):
                self.assertIsNone(ds.junk_kind(ds.read_json(ds.conf_path(name), {}) | {"slug": name}), name)
                self.assertEqual(ds.drop_junk(force=True), [], name)
            self.assertIsNotNone(ds.read_key(name), name)
        self.assertEqual(self.removed_keys(), [])

    def test_a_folder_on_an_unmounted_drive_is_unknown_and_kept(self):
        """r2 L2: a folder whose drive is not mounted is unknown, never gone, and its agent is never removed."""
        empty_mount = os.path.join(os.path.dirname(self.folder), "drive-mount")
        os.makedirs(empty_mount)
        folders = ["/Volumes/Backup-Drive/proj-x", "/media/someone/usb/proj-y", os.path.join(empty_mount, "proj-z"),
                   "/no-such-top-folder-509/proj-w"]
        for n, folder in enumerate(folders, start=1):
            self.assertFalse(ds.folder_gone(folder), folder)
            self.agent(n, f"far-{n}", folder)
        self.assertTrue(ds.folder_gone(os.path.join(os.path.dirname(self.folder), "wt-removed")))
        self.assertEqual(ds.drop_junk(force=True), [])
        for n in range(1, len(folders) + 1):
            self.assertIsNotNone(ds.read_key(f"far-{n}"))

    def test_once_an_hour(self):
        self.agent(4, "wt-ddfj", os.path.join(os.path.dirname(self.folder), "wt-DDfJ"))
        self.assertEqual(ds.drop_junk(), ["wt-ddfj"])
        self.agent(5, "wt-abcd", os.path.join(os.path.dirname(self.folder), "wt-ABcd"))
        self.assertEqual(ds.drop_junk(), [])  # the next sweep waits its hour
        self.assertEqual(ds.drop_junk(force=True), ["wt-abcd"])

    def test_junk_agents_go_over_the_range(self):
        # 30 agents on this computer: 12 worktree agents (as one computer made in an afternoon), 3 used ones, 15 real
        base = os.path.dirname(self.folder)
        for n in range(1, 13):
            self.agent(n, f"wt-{n:04d}", os.path.join(base, f"wt-{n:04d}-gone"))
        for n in range(13, 16):
            self.agent(n, f"wt-{n:04d}", os.path.join(base, f"wt-{n:04d}-gone"))
            self.used.add(aid(n))
        for n in range(16, 31):
            folder = os.path.join(base, f"real-{n}")
            os.makedirs(folder)
            self.agent(n, f"real-{n}", folder)
        done = ds.drop_junk(force=True)
        self.assertEqual(sorted(done), sorted(f"wt-{n:04d}" for n in range(1, 13)))
        left = {a["slug"] for a in ds.all_agents()}
        self.assertEqual(len([s for s in left if s.startswith("real-")]), 15)
        self.assertEqual(len([s for s in left if s.startswith("wt-")]), 3)

    def test_the_session_start_pass_runs_the_sweep(self):
        self.agent(4, "wt-ddfj", os.path.join(os.path.dirname(self.folder), "wt-DDfJ"))
        with mock.patch.object(ds, "self_update_locked", lambda tidy=True, **kw: None):
            ds.hook_input = lambda: {"hook_event_name": "SessionStart"}
            self.assertEqual(ds.cmd_self_update(["--here"]), 0)
        self.assertIsNone(ds.read_key("wt-ddfj"))


if __name__ == "__main__":
    unittest.main()
