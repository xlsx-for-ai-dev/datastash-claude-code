#!/usr/bin/env python3
"""XLI-956 narrow uninstall (plan as built v4, EPM conditions 1-4). The typed yes uninstalls datastash from THIS computer and
deletes nothing: no datastash network call, nothing in datastash's own folder removed; stop programs, put auto-update back, take
back MausBot's entries, `claude plugin uninstall` for each copy, remove the marketplace entry. A rerun after a kill ends the same.
G0 (test 5) is first: what an open session creates after the uninstall. Run: python3 -I test/test_xli956_narrow.py"""
import ast
import hashlib
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402
from test_email_signin import ACCESS, LOGIN_ANSWER, ds  # noqa: E402
from test_install import KEY, OWN, WB  # noqa: E402
import test_xli511 as t511  # noqa: E402
from computer_fixture import OnComputer  # noqa: E402
from plugin_source import plugin_trees  # noqa: E402

REAL_ENTRIES = ds.installed_entries
CREATE_PATHS = ("AGENT_REGISTER_PATH", "AGENT_KEY_PATH", "DEVICE_START_PATH", "DEVICE_TOKEN_PATH", "MAIN_SESSION_PATH",
                "EMAIL_START_PATH", "EMAIL_CODE_PATH", "EMAIL_WAIT_PATH", "PICKUP_PATH")
TABLE = {  # the plan's words table, word for word (U-NO-AI is built from U-NO)
    "UNINSTALL_QUESTION": "Type **yes** to uninstall datastash from this computer. Your sign-in, workbooks and agents are kept. "
                          "To hand this computer to someone else, first sign it out: type **datastash logout** here, then type "
                          "**/datastash:uninstall** again.",
    "UNINSTALL_QUESTION_OUT": "Type **yes** to uninstall datastash from this computer. Your workbooks and agents are kept.",
    "NOTHING_DELETED_LINE": "Nothing changed.",
    "UNINSTALL_RUN_LINE": "Uninstalling datastash from this computer, and nothing in your datastash account is being deleted.",
    "UNINSTALL_DONE_LINE": "Plugin uninstalled. Your sign-in, workbooks and agents are still here.",  # the owner's change to U-DONE
    "UNINSTALL_DONE_OUT_LINE": "Plugin uninstalled. Your workbooks and agents are still here.",  # and to U-DONE-OUT
    "UNINSTALL_WAIT_LINE": "Timers and mail for your agents on this computer wait on datastash until you install again.",
    "UNINSTALL_SKIP_LINE": "Some datastash programs on this computer could not be stopped; restarting the computer stops them.",
    "UNINSTALL_STOPPED_LINE": "Not finished: the uninstall stopped while {step}. Your workbooks and agents are kept. Type "
                              "**/datastash:uninstall** and **yes** to finish it.",
    "UNINSTALL_PLUGIN_STOPPED_LINE": "Not finished: the uninstall stopped while uninstalling the plugin. Your workbooks and agents "
                                     "are kept. Type **claude plugin uninstall datastash@datastash --scope {scope}** in {folder} "
                                     "to finish.",
    "UNINSTALL_NOCLAUDE_LINE": "Not finished: Claude Code's `claude` command was not found, so the plugin is still installed. "
                               "Your workbooks and agents are kept. Type **claude plugin uninstall datastash@datastash** to finish.",
    "UNINSTALL_MARKETPLACE_STOPPED_LINE": "Not finished: datastash is uninstalled from this computer except for its marketplace "
                                          "entry. Your workbooks and agents are kept. Type **claude plugin marketplace remove "
                                          "datastash** to finish.",
    # tuned (plan: "if not, the line ends after the names"): "put NAME back on datastash" does not switch a server-off agent
    # back on (for a folder not left off here it answers "already on datastash" and sends nothing)
    "INSTALL_OFF_LINE": "These agents are switched off: {names}.",
    "INSTALL_MISSING_LINE": "These agents are missing from datastash: {names}.",
}
STEPS = {"stop_programs": "stopping datastash's programs", "autoupdate": "putting auto-update back",
         "mausbot": "removing MausBot's settings"}
GONE_LINES = ("UNINSTALL_SIGN_IN_LINE", "UNINSTALL_FLEET_LINE", "UNINSTALL_UNREACHABLE_LINE", "UNINSTALL_SERVER_DONE",
              "UNINSTALL_ALL_DONE_LINE", "UNINSTALL_RESUME_LINE", "UNINSTALL_FINISHING_LINE", "UNINSTALL_AGAIN_LINE",
              "UNINSTALL_NOT_BEGUN_LINE", "DELETING_LINE", "_un_server", "_un_local_files", "unfinished_uninstall",
              "uninstall_log", "uninstall_doctor_line", "_un_finish", "_un_sleep")
NOISE = ("agent-uninstall.log", ".log", ".lock", ".pid")  # the hooks' own logs and locks may change; nothing else may
SESSION_NOISE = ("status-typed-", "status-prompts-", "turn-")  # tuned: each prompt turn's own bookkeeping, not the uninstall's


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def snapshot(root):
    """{relative path: (size, sha256)} of every file under root, except the hooks' own logs and locks."""
    out = {}
    for d, _s, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            if not os.path.islink(p) and not n.endswith(NOISE) and not n.startswith(SESSION_NOISE):
                out[os.path.relpath(p, root)] = (os.path.getsize(p), sha(p))
    return out


class Narrow(t511.CodeOnComputer, t511.Base511):
    ON_COMPUTER = ()
    CALLS = []

    def setUp(self):
        super().setUp()
        self.claude_calls, self.claude_rc = [], {}
        ds.installed_entries = REAL_ENTRIES
        ds._run_claude = self.fake_claude
        self.addCleanup(setattr, ds, "installed_entries", REAL_ENTRIES)
        self.seed_claude()
        self.signed_in_with_two_agents()
        self.calls.clear()

    # --- a fake `claude` that edits installed_plugins.json and known_marketplaces.json the way Claude Code does ----------------
    def jpath(self, name):
        return os.path.join(ds.claude_plugins_dir(), name)

    def seed_claude(self, project=None):
        stamp = {"installedAt": "2026-12-01T00:00:00.000Z", "lastUpdated": "2026-12-01T00:00:00.000Z"}
        rows = [dict(scope="user", installPath=ds.PLUGIN_ROOT, version="1.0.144", **stamp)]
        if project:
            os.makedirs(project, exist_ok=True)
            rows.append(dict(scope="project", projectPath=project, installPath=ds.PLUGIN_ROOT, version="1.0.144", **stamp))
        os.makedirs(ds.claude_plugins_dir(), exist_ok=True)
        ds.write_private(self.jpath("installed_plugins.json"), json.dumps({"version": 2, "plugins": {ds.PLUGIN_ID: rows}}))
        ds.write_private(self.jpath("known_marketplaces.json"), json.dumps({ds.MARKETPLACE_NAME: {"source": {}}}))

    def fake_claude(self, args, cwd=None):
        self.claude_calls.append((tuple(args), cwd))
        scope = args[args.index("--scope") + 1] if "--scope" in args else None
        rc = self.claude_rc.get((args[0], args[1], scope), self.claude_rc.get("all", 0))
        if rc != 0:
            return rc
        if args[:2] == ["plugin", "uninstall"]:
            scope = args[args.index("--scope") + 1] if "--scope" in args else "user"
            data = ds.read_json(self.jpath("installed_plugins.json"), {})
            rows = [r for r in data.get("plugins", {}).get(ds.PLUGIN_ID, [])
                    if not (r.get("scope") == scope and (scope == "user" or r.get("projectPath") == cwd))]
            data.setdefault("plugins", {})
            if len(rows) == len(data["plugins"].get(ds.PLUGIN_ID, [])):
                return 1  # Claude Code: not installed
            data["plugins"][ds.PLUGIN_ID] = rows
            if not rows:
                del data["plugins"][ds.PLUGIN_ID]
            ds.write_private(self.jpath("installed_plugins.json"), json.dumps(data))
        if args[:3] == ["plugin", "marketplace", "remove"]:
            known = ds.read_json(self.jpath("known_marketplaces.json"), {})
            if args[3] not in known:
                return 1
            known.pop(args[3])
            ds.write_private(self.jpath("known_marketplaces.json"), json.dumps(known))
        return 0

    def listed(self):
        return ds.read_json(self.jpath("installed_plugins.json"), {}).get("plugins", {}).get(ds.PLUGIN_ID, [])

    def requests(self):
        return [c for c in self.calls if len(c) == 4]

    def go(self, text="yes"):
        self.ask()
        v, pid = self.answer(text)
        return (self.stop() or {}).get("systemMessage", ""), pid

    def line(self, name, **kw):
        return "datastash: " + ds._plain_typed(TABLE[name].format(**kw))

    def put(self, path, text="x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ds.write_private(path, text)

    def uninstalled(self):
        """The state an uninstall leaves: the real typed run (the copy is no longer listed)."""
        if hasattr(ds, "_uninstall_here_run"):
            self.go()
        else:  # (before the narrow uninstall exists: the same end state, made by hand)
            data = ds.read_json(self.jpath("installed_plugins.json"), {})
            data["plugins"].pop(ds.PLUGIN_ID, None)
            ds.write_private(self.jpath("installed_plugins.json"), json.dumps(data))


for _n in dir(t511.Base511):  # the inherited tests are those files' own: only this file's tests run here
    if _n.startswith("test") and callable(getattr(t511.Base511, _n)):
        setattr(Narrow, _n, None)


class OpenSession(Narrow):
    """Test 5, G0 (EPM 2): after the uninstall, this copy's folder is still on disk and its hooks may still run. In a folder with
    no agent, its session start, prompt, Stop, `token --header` and one listener poll must create nothing (no ComputerCall, no
    real token for a folder, no register, key, sign-in or registration request)."""
    FOLDER = "fresh-folder"

    def creates(self, folder):
        want = {getattr(ds, n) for n in CREATE_PATHS if hasattr(ds, n)} | set(getattr(ds, "NEW_NAME_PATHS", ()))
        out = []
        for c in self.requests():
            if isinstance(c[2], ds.ComputerCall):
                out.append(("ComputerCall", c[1], type(c[2]).__name__))
            elif c[1] in want:
                out.append(("create path", c[1]))
        return out

    def run_hooks(self):
        # tuned: the harness's fake server replaces http() whole, so http()'s own gate never ran. Each call now goes
        # through the real http() first, with a door where the network is: its refusal (GoneError) stands; a call it lets
        # through stops at the door and is then answered (and recorded) by the fake server as before.
        real_http, fake = self.saved["http"], ds.http

        class AtTheDoor(Exception):
            pass

        class Door:
            def open(self, req, timeout=None):
                raise AtTheDoor()

        def through_gate(method, path, key=None, **kw):
            opener, was = ds._opener, os.environ.pop("DATASTASH_NO_NETWORK", None)
            ds._opener = Door()
            try:
                real_http(method, path, key=key, **kw)
            except AtTheDoor:
                pass
            finally:
                ds._opener = opener
                if was is not None:
                    os.environ["DATASTASH_NO_NETWORK"] = was
            return fake(method, path, key=key, **kw)
        ds.http = through_gate
        other = os.path.join(os.path.dirname(self.folder), self.FOLDER)
        os.makedirs(other, exist_ok=True)
        self.folder = other
        self.session_in(other, "s2")
        self.answers["/mcp"] = (200, {"result": {"content": [{"type": "text", "text": json.dumps(
            {"items": [{"agent_workbook": True, "workbook_id": WB}]})}]}})
        self.hook(ds.cmd_check, {"session_id": "s2", "hook_event_name": "SessionStart", "cwd": other})
        self.prompt("hello", sid="s2")
        self.stop("s2")
        token = StringIO()
        with mock.patch.object(ds, "connector_helper_call", lambda: True), mock.patch.dict(
                os.environ, {"CLAUDE_PROJECT_DIR": other}), redirect_stdout(token):
            ds.cmd_token(["--header"])
        real = ("token", token.getvalue().strip()) if "Bearer dsat_" in token.getvalue() else None
        inner = ds.http

        class Enough(BaseException):
            pass

        def one_poll(method, path, key=None, **kw):
            if getattr(self, "_polled", 0) >= 2:
                raise Enough()
            self._polled = getattr(self, "_polled", 0) + 1
            return inner(method, path, key=key, **kw)
        ds.http = one_poll
        self.addCleanup(setattr, ds, "http", inner)
        self.hook_listen({"session_id": "s2", "hook_event_name": "SessionStart", "cwd": other}, Enough)
        ds.http = inner
        return other, real

    def hook_listen(self, inp, stop):
        ds.hook_input = lambda: inp
        try:
            with mock.patch.object(ds, "_sleep", lambda *a: (_ for _ in ()).throw(stop())):
                ds.cmd_listen([])
        except stop:
            pass
        except Exception as e:  # noqa: BLE001  a listener that cannot start here is a poll that made nothing
            self.listen_error = type(e).__name__

    def test_g0_an_open_session_creates_nothing(self):
        self.uninstalled()
        self.calls.clear()
        other, real = self.run_hooks()
        got = self.creates(other) + ([real] if real else [])
        self.assertEqual(got, [], f"G0 saw creates: {got}")


class OpenSessionOnComputer(OpenSession):
    ON_COMPUTER = ("test_g0_an_open_session_creates_nothing",)

    def setUp(self):
        super().setUp()
        if self.moved():
            ds.computer_workbook = self.saved_files["computer_workbook"]  # the real lookup: one ComputerCall


class Recorder:
    """Stands where the network is: every request that reaches it is logged."""
    def __init__(self):
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url))
        raise ds.urllib.error.URLError("recorder: no network")


class Run(Narrow):
    # --- 1, 2, 3: no network, nothing in the folder deleted, nothing else outside touched ------------------------------------
    def test_1_a_typed_yes_makes_no_datastash_network_call(self):
        msg, _pid = self.go()
        self.assertEqual(msg, self.line("UNINSTALL_DONE_LINE") + " " + ds._plain_typed(TABLE["UNINSTALL_WAIT_LINE"]))
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.listed(), [])

    def test_2_nothing_in_datastashs_own_folder_is_deleted(self):
        self.kc_works = True
        ops = []
        keep = ds._kc
        ds._kc = lambda op, account, value=None: (ops.append(op), keep(op, account, value))[1]
        self.put(ds.FLEET_KEY_FILE, "dsfk_" + "f" * 43)
        for rel in ("off/a.json", "trash/t.txt", "pending/p.json", "bin/datastash", "notes-by-the-person.txt"):
            self.put(os.path.join(ds.CONF, rel))
        before = snapshot(ds.CONF)
        self.go()
        after = snapshot(ds.CONF)
        self.assertEqual({k: v for k, v in before.items() if after.get(k) != v}, {})
        self.assertTrue(ds.login_present() and ds.read_key("web-app") == KEY and ds.read_key("old-helper"))
        self.assertEqual([o for o in ops if o not in ("get",)], [])  # the keychain seam saw no put and no drop

    def test_3_nothing_else_outside_is_touched_and_each_copy_gets_its_one_call(self):
        project = os.path.join(os.path.dirname(self.folder), "proj")
        self.seed_claude(project)
        mine = {os.path.join(ds.MAIN_DIR, ds.MAIN_MARKER): "m", os.path.join(ds.HOME, ".claude", "skills", "mine", "SKILL.md"): "s",
                os.path.join(project, ".claude", "settings.json"): "{}", ds.FLEET_IN_FILE: "f"}
        for p, t in mine.items():
            self.put(p, t)
        self.go()
        self.assertEqual({p: (open(p).read() if os.path.exists(p) else None) for p in mine}, mine)
        self.assertEqual(self.claude_calls, [
            (("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "user"), ds.HOME),
            (("plugin", "uninstall", ds.PLUGIN_ID, "--scope", "project"), project),
            (("plugin", "marketplace", "remove", ds.MARKETPLACE_NAME), None)])

    # --- 4: killed at every step, then rerun -----------------------------------------------------------------------------------
    def killed_at(self, name):
        self.put(ds.mausbot_record_path(), json.dumps({"files": {}}))
        before = snapshot(ds.CONF)
        self.assertTrue(hasattr(ds, name), name + " is a step of the run")
        real = getattr(ds, name)

        def killed(*a, **k):
            real(*a, **k)  # the step did its work; the process died before it was noted
            raise SystemExit(137)
        setattr(ds, name, killed)
        with self.assertRaises(SystemExit):
            self.go()
        setattr(ds, name, real)
        msg, _pid = self.go()
        self.assertEqual(msg, self.line("UNINSTALL_DONE_LINE") + " " + ds._plain_typed(TABLE["UNINSTALL_WAIT_LINE"]))
        self.assertEqual((self.listed(), ds.read_json(self.jpath("known_marketplaces.json"), None)), ([], {}))
        after = snapshot(ds.CONF)
        mausbot = os.path.relpath(ds.mausbot_record_path(), ds.CONF)  # tuned: the real record's name (state/mausbot-setup.json)
        self.assertEqual({k: v for k, v in before.items() if after.get(k) != v and k != mausbot}, {})
        self.assertEqual(self.requests(), [])

    def test_4_a_kill_at_stop_programs_then_rerun(self):
        self.killed_at("_un_stop_listeners")

    def test_4_a_kill_at_autoupdate_then_rerun(self):
        self.killed_at("_un_autoupdate")

    def test_4_a_kill_at_mausbot_then_rerun(self):
        self.killed_at("_un_mausbot")

    def test_4_a_kill_at_plugin_remove_then_rerun(self):
        self.killed_at("uninstall_plugin_copies")

    def test_4_a_kill_at_marketplace_then_rerun(self):
        self.killed_at("_un_marketplace")

    def test_4_a_kill_at_the_tombstone_then_rerun(self):
        self.killed_at("_un_tombstone")

    # --- 12: a computer with no POSIX calls ------------------------------------------------------------------------------------
    def test_12_windows_gives_done_with_the_skip_line_and_no_traceback(self):
        ds._stop_listener = self.saved["_stop_listener"]  # the real one: it calls os.kill
        ds.write_private(ds.lock_path("web-app"), json.dumps({"pid": 99999}))
        for name, val in (("_lock_held", lambda p: True), ("_is_listener", lambda pid: True), ("_proc_start", lambda pid: None)):
            self.addCleanup(setattr, ds, name, getattr(ds, name))
            setattr(ds, name, val)
        self.ask()
        self.assertTrue(hasattr(ds, "_uninstall_here_run"), "the checker runs the uninstall as its own step, _uninstall_here_run (plan U1)")
        real_run, folder = ds._uninstall_here_run, os.path.dirname(ds._gone_path())

        def on_windows():  # tuned: the run itself has no POSIX calls (the prompt hook and checker around it are not under test)
            with mock.patch.object(os, "kill", None), mock.patch.object(os, "getuid", None, create=True), \
                    mock.patch.object(ds, "fcntl", None), mock.patch.object(ds, "_gone_path", self.saved["_gone_path"]), \
                    mock.patch.object(ds.tempfile, "gettempdir", lambda: folder):  # the real tombstone path, in this test's folder
                return real_run()
        self.addCleanup(setattr, ds, "_uninstall_here_run", real_run)
        ds._uninstall_here_run = on_windows
        self.answer("yes")
        msg = (self.stop() or {}).get("systemMessage", "")
        self.assertEqual(msg, self.line("UNINSTALL_DONE_LINE") + " " + ds._plain_typed(TABLE["UNINSTALL_WAIT_LINE"]) + " "
                         + ds._plain_typed(TABLE["UNINSTALL_SKIP_LINE"]))
        self.assertNotIn("Traceback", msg)

    # --- 13: signed out and fleet ------------------------------------------------------------------------------------------------
    def test_13_signed_out_uses_the_out_lines_and_a_fleet_sign_in_is_allowed(self):
        with mock.patch.object(ds, "login_present", lambda: False), mock.patch.object(ds, "fleet_login", lambda: None):
            v = self.ask()
            self.assertEqual(v["reason"], ds._plain_typed(TABLE["UNINSTALL_QUESTION_OUT"]))
            self.assertEqual(self.go()[0], self.line("UNINSTALL_DONE_OUT_LINE") + " " + ds._plain_typed(TABLE["UNINSTALL_WAIT_LINE"]))
        self.seed_claude()
        self.put(ds.FLEET_KEY_FILE, "dsfk_" + "f" * 43)
        with mock.patch.object(ds, "fleet_login", lambda: ("fleet", "x")):
            v = self.ask()
            self.assertEqual(v["reason"], ds._plain_typed(TABLE["UNINSTALL_QUESTION"]))
            self.assertEqual(self.go()[0], self.line("UNINSTALL_DONE_LINE") + " " + ds._plain_typed(TABLE["UNINSTALL_WAIT_LINE"]))
        self.assertTrue(os.path.isfile(ds.FLEET_KEY_FILE))
        self.assertNotIn("sign-in", TABLE["UNINSTALL_QUESTION_OUT"] + TABLE["UNINSTALL_DONE_OUT_LINE"])

    # --- 14: the plugin copies and the marketplace entry ------------------------------------------------------------------------
    def test_14_no_claude_gives_the_noclaude_line_not_done(self):
        self.claude_rc["all"] = 127
        self.assertEqual(self.go()[0], self.line("UNINSTALL_NOCLAUDE_LINE"))

    def test_14_a_failed_project_copy_names_its_scope_and_folder(self):
        project = os.path.join(os.path.dirname(self.folder), "proj")
        self.seed_claude(project)
        self.claude_rc[("plugin", "uninstall", "project")] = 1
        self.assertEqual(self.go()[0], self.line("UNINSTALL_PLUGIN_STOPPED_LINE", scope="project", folder=project))

    def test_14_a_failed_user_copy_leaves_out_scope_and_folder(self):
        self.claude_rc[("plugin", "uninstall", "user")] = 1
        want = TABLE["UNINSTALL_PLUGIN_STOPPED_LINE"].replace(" --scope {scope}", "").replace(" in {folder}", "")
        self.assertEqual(self.go()[0], "datastash: " + ds._plain_typed(want))

    def test_14_a_failed_marketplace_removal_and_a_failed_step_say_so(self):
        self.claude_rc[("plugin", "marketplace", None)] = 1
        self.assertEqual(self.go()[0], self.line("UNINSTALL_MARKETPLACE_STOPPED_LINE"))
        self.seed_claude()
        self.addCleanup(setattr, ds, "_un_autoupdate", ds._un_autoupdate)  # (tuned: the real one, saved before it is replaced)
        ds._un_autoupdate = lambda: "failed"
        self.assertEqual(self.go()[0], self.line("UNINSTALL_STOPPED_LINE", step=STEPS["autoupdate"]))

    def test_14_the_marketplace_entry_stays_while_another_plugin_of_it_is_installed(self):
        data = ds.read_json(self.jpath("installed_plugins.json"), {})
        data["plugins"]["other@" + ds.MARKETPLACE_NAME] = [{"scope": "user", "version": "1.0.0"}]
        ds.write_private(self.jpath("installed_plugins.json"), json.dumps(data))
        msg, _pid = self.go()
        self.assertTrue(msg.startswith(self.line("UNINSTALL_DONE_LINE")))
        self.assertEqual([c[0][:2] for c in self.claude_calls], [("plugin", "uninstall")])

    # --- 16: not a yes ------------------------------------------------------------------------------------------------------------
    def test_16_not_yes_changes_nothing_and_writes_no_tombstone(self):
        self.put(ds._gone_path(), json.dumps({"v": 2, "root": "/elsewhere"}))
        standing = open(ds._gone_path()).read()
        for text, source in (("no", "typed"), ("maybe", "typed"), ("yes", "sdk")):
            v = self.ask()
            self.assertEqual(v["reason"], ds._plain_typed(TABLE["UNINSTALL_QUESTION"]))
            self.assertEqual(open(ds._gone_path()).read(), standing)  # U-Q itself writes nothing
            self.answer(text, source=source)
            self.assertEqual((self.requests(), self.claude_calls, len(self.listed())), ([], [], 1))
            self.assertEqual(open(ds._gone_path()).read(), standing)

    # --- 17: the U-Q hand-off ------------------------------------------------------------------------------------------------------
    def test_17_a_typed_logout_after_u_q_signs_out_and_is_not_an_answer(self):
        self.answers[ds.DEVICE_LOGOUT_PATH if hasattr(ds, "DEVICE_LOGOUT_PATH") else "/api/v1/device/logout"] = (200, {"ok": True})
        self.ask()
        v, pid = self.prompt("datastash logout")
        if any(a[0][-1] == pid for a in self.spawned):
            self.check(pid)
        self.assertNotEqual((v or {}).get("reason"), ds._plain_typed(TABLE["NOTHING_DELETED_LINE"]))
        self.assertFalse(ds.login_present())
        self.assertEqual(self.claude_calls, [])
        self.assertEqual(self.ask()["reason"], ds._plain_typed(TABLE["UNINSTALL_QUESTION_OUT"]))


class Gate(Narrow):
    """Tests 6, 7, 8 (G0 showed creates): the open session's creates are refused from U2 on; the gate lifts by a reinstall."""
    def door(self):
        real = self.saved["http"]
        self.rec = Recorder()
        self.addCleanup(setattr, ds, "_opener", ds._opener)
        ds._opener = self.rec

        def through(*a, **k):
            was = os.environ.pop("DATASTASH_NO_NETWORK", None)
            try:
                return real(*a, **k)
            finally:
                if was is not None:
                    os.environ["DATASTASH_NO_NETWORK"] = was
        ds.http = through

    def refused(self):
        calls = [("POST", ds.AGENT_REGISTER_PATH, ACCESS), ("POST", ds.AGENT_KEY_PATH, ACCESS), ("POST", ds.DEVICE_START_PATH, None),
                 ("POST", ds.DEVICE_TOKEN_PATH, None), ("POST", ds.MAIN_SESSION_PATH, ACCESS),
                 ("POST", "/api/v1/agent/join/redeem", ACCESS), ("POST", "/mcp", ds.ComputerCall(self.folder, "s1")),
                 ("GET", "/api/v1/agent/inbox", ds.FolderCall(self.folder))]
        out = []
        for m, p, k in calls:
            try:
                ds.http(m, p, key=k, body={})
                out.append(p)
            except ds.GoneError:
                pass
            except Exception:  # noqa: BLE001  (the recorder's no-network error: it left)
                out.append(p)
        return out, self.rec.requests

    def test_6_a_kill_after_the_tombstone_still_refuses_an_open_sessions_creates(self):
        self.door()
        real = ds.uninstall_plugin_copies
        ds.uninstall_plugin_copies = lambda *a: (_ for _ in ()).throw(SystemExit(137))
        self.addCleanup(setattr, ds, "uninstall_plugin_copies", real)
        with self.assertRaises(SystemExit):
            self.go()
        self.assertEqual(len(self.listed()), 1)  # the copy is still listed, and the gate is on
        self.assertEqual(self.refused(), ([], []))

    def test_7_the_gate_lifts_by_a_reinstall_a_typed_install_or_a_copy_it_does_not_name(self):
        self.assertTrue(hasattr(ds, "gated"))
        self.go()
        self.assertTrue(ds.gated())
        self.assertTrue(os.path.exists(ds._gone_path()))
        with mock.patch.object(ds, "PLUGIN_ROOT", os.path.join(ds.CONF, "other-copy")):
            self.assertFalse(ds.gated())  # a copy the tombstone does not name
        data = {"version": 2, "plugins": {ds.PLUGIN_ID: [{"scope": "user", "installPath": ds.PLUGIN_ROOT, "version": "1.0.144",
                                                           "installedAt": "2026-12-13T00:00:00.000Z",
                                                           "lastUpdated": "2026-12-13T00:00:00.000Z"}]}}
        ds.write_private(self.jpath("installed_plugins.json"), json.dumps(data))
        self.assertFalse(ds.gated())  # the same path, a new installedAt: reinstalled, no typed command
        data["plugins"][ds.PLUGIN_ID][0]["installedAt"] = "2026-12-01T00:00:00.000Z"
        data["plugins"][ds.PLUGIN_ID][0]["lastUpdated"] = "2026-12-01T00:00:00.000Z"
        ds.write_private(self.jpath("installed_plugins.json"), json.dumps(data))
        self.assertTrue(ds.gated())  # the path alone is not an identity
        self.slash("/datastash:install")
        self.assertFalse(os.path.exists(ds._gone_path()))
        self.assertFalse(ds.gated())
        ds.write_private(ds._gone_path(), "1700000000\n")  # a 1.0.14x tombstone: a time only
        self.assertFalse(ds.gated())
        self.assertFalse(os.path.exists(ds._gone_path()))

    def test_8_token_header_while_gated_prints_the_signed_out_placeholder(self):
        self.go()
        out = StringIO()
        with mock.patch.object(ds, "connector_helper_call", lambda: True), redirect_stdout(out):
            ds.cmd_token(["--header"])
        self.assertEqual(json.loads(out.getvalue()), {"Authorization": "Bearer " + ds.SIGNED_OUT_BEARER})


class Cycles(Narrow):
    def norm(self, root):
        import re
        return {re.sub(r"\d{4,}|[0-9a-f]{8}-[0-9a-f-]{27}", "N", rel) for rel in snapshot(root)}

    def cycle(self):
        self.go()
        self.seed_claude()  # tuned: Claude Code's own reinstall lists the copy again (the fake `claude` only uninstalls)
        v, pid = self.slash("/datastash:install")
        if any(a[0][-1] == pid for a in self.spawned):
            self.check(pid)
        self.stop()

    def test_9a_uninstall_install_uninstall_install_ends_clean(self):
        self.cycle()
        first, slugs = self.norm(ds.CONF), sorted(a["slug"] for a in ds.all_agents() if not ds.is_person(a))
        self.cycle()
        self.assertEqual(self.norm(ds.CONF), first)
        self.assertEqual(sorted(a["slug"] for a in ds.all_agents() if not ds.is_person(a)), slugs)
        self.assertEqual([c for c in self.requests() if c[1] in (ds.AGENT_REGISTER_PATH, ds.AGENT_KEY_PATH)], [])
        self.assertFalse(os.path.exists(ds._gone_path()))
        self.assertEqual(len(self.listed()), 1)

    def test_9b_a_waiting_agent_is_registered_once_across_two_cycles(self):
        """9b (EPM 3, plan R2-3): agent A is registered and waiting for the person's OK at the first uninstall (its record
        in the waiting-agents file: name, id and the verifier it registered with). Across uninstall, typed install,
        uninstall, typed install, with A's folder asking to join after each install (enroll_folder: the step the typed
        "add <folder>" and "put NAME back on datastash" run), there is exactly one register for A and its record and
        verifier are the ones it registered with. This plugin never asks a key for a waiting agent (no key or pickup
        request: the agents page's OK gives it, D2), so there is no pickup to count. Break: delete the waiting-agents
        file in the run (A registers a second time)."""
        a_id = "77777777-0000-0000-0000-0000000000a9"
        folder = os.path.realpath(os.path.join(os.path.dirname(self.folder), "waiting-a"))
        os.makedirs(folder, exist_ok=True)
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": a_id, "name": "waiting-a"})
        self.calls.clear()
        self.assertEqual(ds.enroll_folder(folder), "joined")
        kept = ds._enrolled().get(folder)
        self.assertEqual((kept or {}).get("agent_id"), a_id)
        for _ in range(2):
            self.cycle()
            self.assertIn(ds.enroll_folder(folder), ("already", "joined"))
            self.assertEqual(ds._enrolled().get(folder), kept)  # the same record, the same verifier
        regs = [c for c in self.requests() if c[1] == ds.AGENT_REGISTER_PATH and (c[3] or {}).get("name") == "waiting-a"]
        self.assertEqual(len(regs), 1)  # datastash was asked to make A once: its list has one A
        self.assertEqual(regs[0][3].get("agent_proof"), kept["proof"])
        self.assertEqual([c for c in self.requests() if c[1] in (ds.AGENT_KEY_PATH, ds.PICKUP_PATH)], [])


class InstallAgents(Narrow):
    """Tests 10, 11 (EPM 4): the install's line about this computer's agents only."""
    B = "88888888-0000-0000-0000-00000000000b"
    C = "88888888-0000-0000-0000-00000000000c"

    def server_lists(self, agents, **more):
        self.answers["/mcp"] = (200, {"result": {"content": [{"type": "text", "text": json.dumps(dict({"agents": agents}, **more))}]}})

    def agents(self, a_off=True):
        ds.save_agent("b-agent", self.B, KEY, WB, self.folder)  # this computer's B: the server will not list it
        return [{"agent_id": OWN, "name": "web-app"}, {"agent_id": "77777777-0000-0000-0000-000000000001", "name": "old-helper",
                                                      "switched_off": a_off}, {"agent_id": self.C, "name": "other-pc", "switched_off": True}]

    def install(self):
        v, pid = self.slash("/datastash:install")
        if any(a[0][-1] == pid for a in self.spawned):
            self.check(pid)
        v = v or {}
        shown = v.get("reason") or "", v.get("systemMessage") or "", (v.get("hookSpecificOutput") or {}).get("additionalContext") or ""
        return shown + ((self.stop() or {}).get("systemMessage", ""),)

    def test_10_only_this_computers_agents_are_named(self):
        self.server_lists(self.agents())
        text = " ".join(self.install())
        self.assertIn(ds._plain_typed(TABLE["INSTALL_OFF_LINE"].format(names="old-helper")), text)
        self.assertIn(ds._plain_typed(TABLE["INSTALL_MISSING_LINE"].format(names="b-agent")), text)
        self.assertNotIn("other-pc", text)

    def test_10_a_paged_or_cut_answer_gives_no_missing_line(self):
        for extra in ({"more": True}, {"next_cursor": "c2"}, {"truncated": True}):
            self.server_lists(self.agents(), **extra)
            text = " ".join(self.install())
            self.assertIn("old-helper", text)
            self.assertNotIn("missing from datastash", text)

    def test_11_a_failed_list_read_changes_nothing(self):
        for fail in ((500, {}), (504, {"error": "timeout"})):
            self.answers["/mcp"] = fail
            self.calls.clear()
            text = " ".join(self.install())
            self.assertTrue([c for c in self.requests() if c[1] == "/mcp"], "the install asked datastash for its agent list")
            self.assertIn(ds._plain_typed(ds.DONE_LINE), text)
            self.assertNotIn("switched off:", text)
            self.assertNotIn("missing from datastash", text)


class Words(unittest.TestCase):
    def test_15_each_table_line_is_found_once_among_the_plugins_strings_and_the_old_ones_are_gone(self):
        for name, text in TABLE.items():
            self.assertEqual(getattr(ds, name, None), text, name)
        self.assertEqual({k: v for k, v in getattr(ds, "UNINSTALL_STEP_NAMES", {}).items() if k in STEPS}, STEPS)
        trees = [t for _p, t in plugin_trees()]
        strings = [n.value for t in trees for n in ast.walk(t) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        assigned = [tg.id for t in trees for n in ast.walk(t) if isinstance(n, ast.Assign) for tg in n.targets
                    if isinstance(tg, ast.Name)]
        for name, text in TABLE.items():
            self.assertEqual(assigned.count(name), 1, name)
            if len(text) >= 40:
                self.assertEqual(len([s for s in strings if text in s]), 1, name)
        self.assertIn(f'"{ds.NOTHING_DELETED_LINE}"', getattr(ds, "NOTHING_DELETED_AI", ""))
        self.assertEqual([s for s in strings if '"Nothing changed."' in s], [])
        for gone in GONE_LINES:
            self.assertFalse(hasattr(ds, gone), gone)
        self.assertIn("datastash logout", ds.UNINSTALL_QUESTION)


class Commands(unittest.TestCase):
    def test_the_command_description_says_what_is_kept(self):
        path = os.path.join(HERE, "..", "plugins", "datastash", "commands", "uninstall.md")
        self.assertIn("Uninstall datastash from this computer (asks first; your sign-in, workbooks and agents are kept)",
                      open(path).read())

if __name__ == "__main__":
    unittest.main()
