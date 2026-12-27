#!/usr/bin/env python3
"""Offline tests for XLI-470 (plugin 1.0.56): the install command followed by an email (`/datastash:install
you@email.com`, or `datastash install you@email.com`) installs and signs in with that email, never as an agent name.
- Not signed in: the email sign-in's first step, exactly as `datastash sync you@email.com` starts it (the same typed
  check), and the emailed-code line.
- Signed in: the install alone (no name), and one line: this computer is already signed in.
- Any other argument (a name too) gets one line and nothing is done: the plugin names the agent itself, never asks.
- The example address (you@email.com) is never signed in, in the install command or in datastash sync.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_xli470.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
import test_email_signin as signin  # noqa: E402
from test_install import ds, signed_in_msg  # noqa: E402



EMAIL = signin.EMAIL
LINE = "/datastash:install " + EMAIL


class InstallWithEmail(signin.EmailSignIn):
    def no_email_name(self):
        """No agent, key or config anywhere here is named after the email."""
        for _root, dirs, files in os.walk(ds.CONF):
            for n in dirs + files:
                self.assertNotIn("@", n)
                self.assertNotIn("tester", n)

    def test_not_signed_in_starts_the_email_sign_in_and_shows_the_code_line(self):
        v, pid = self.slash(LINE)
        self.assertNotIn("decision", v)  # never the name refusal
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)  # XLI-488: "Check your email" once datastash took it
        self.assertIn(ds.ASKING_CODE_LINE, v["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn(EMAIL, v["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.calls, [])  # nothing goes out before the transcript shows the person typed it
        self.assertEqual(len(self.spawned), 1)  # one step, handed to the checker once
        self.assertIsNone(ds.load_cmd("s1"))  # no install record: the combined line is never handled a second way
        self.check(pid)
        self.assertEqual(self.paths(), [ds.EMAIL_WAIT_PATH, ds.EMAIL_START_PATH])
        self.assertEqual(self.calls[1][3]["email"], EMAIL)
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))  # XLI-488
        self.check(pid)  # the same typed line again: the step is spent, nothing more goes out
        self.assertEqual(len(self.calls), 2)
        self.no_email_name()

    def test_the_plain_form_too_and_the_code_installs_this_folders_agent_by_its_own_name(self):
        v, pid = self.prompt("datastash install " + EMAIL.upper())
        self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE)
        self.check(pid)
        self.assertEqual(self.stop()["systemMessage"], "datastash: " + ds._plain_typed(ds.CHECK_EMAIL_LINE))  # XLI-488
        self.assertEqual(self.calls[1][3]["email"], EMAIL)  # lower case, as the typed sync sends it
        _v, pid = self.prompt("datastash sync 482913")
        self.check(pid)
        reg = [c for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH][0]
        self.assertEqual(reg[3]["name"], "web-app")  # the folder's own name, never the email
        self.assertEqual(self.stop()["systemMessage"], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))  # XLI-492: the onboarding after Done
        self.no_email_name()

    def test_a_line_not_typed_by_the_person_sends_nothing(self):
        _v, pid = self.prompt("datastash install " + EMAIL, source="sdk")
        self.check(pid)
        self.assertEqual(self.calls, [])
        _v, pid = self.slash(LINE, sid="s2", origin=None)
        self.check(pid)
        self.assertEqual(self.calls, [])

    def test_signed_in_it_installs_and_says_so_in_one_line(self):
        self.signed_in_by_code()
        self.stop()
        n = len(self.calls)
        v, _pid = self.slash(LINE)
        self.assertNotIn("decision", v)  # XLI-530 item 2: a success is the plugin's own notice, never a blocked prompt
        self.assertEqual(v["systemMessage"], "Done. " + ds.ALREADY_SIGNED_IN_LINE + "\n" + ds._plain_typed(ds.SYNCED_LINE))  # XLI-492: the onboarding after Done
        self.assertIn("already shown", v["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(ds.ALREADY_SIGNED_IN_LINE, "This computer is already signed in.")
        # no second sign-in; XLI-956 (EPM 4): only the install's one read of the agent list
        self.assertEqual([(c[1], (c[3] or {}).get("params", {}).get("name")) for c in self.calls[n:]],
                         [(ds.MCP_PATH, "ledger_agent_list")])
        self.no_email_name()

    def test_signed_in_on_the_connector_it_installs_with_no_name_argument(self):
        ds.computer_signed_in = lambda deep=False: True
        v, _pid = self.slash(LINE)
        self.assertEqual(v["systemMessage"], ds.ALREADY_SIGNED_IN_LINE)
        ai = v["hookSpecificOutput"]["additionalContext"]
        self.assertIn('ledger_agent_register with name "web-app"', ai)
        self.assertNotIn(EMAIL, ai)
        self.assertEqual(ds.load_cmd("s1")["name"], "web-app")
        self.assertEqual(self.spawned, [])  # no sign-in step

    def test_a_non_email_argument_gets_the_one_line_and_nothing_is_done(self):
        self.assertEqual(ds.INSTALL_EMAIL_ONLY_LINE, "Type **dds install you@email.com** to install and sign in.")
        for arg in ("bad!name", "a@b", "x@y.z", "my-agent", "web-app", "two words"):
            for line in ("/datastash:install " + arg, "datastash install " + arg):
                v, _pid = (self.slash if line.startswith("/") else self.prompt)(line)
                self.assertEqual(v["decision"], "block", line)
                self.assertEqual(v["reason"], ds._plain_typed(ds.INSTALL_EMAIL_ONLY_LINE), line)
                self.assertNotIn("plain agent name", v["reason"])
        self.assertEqual((self.calls, self.spawned), ([], []))
        self.assertIsNone(ds.load_cmd("s1"))
        self.no_email_name()

    def test_a_name_argument_no_longer_sets_a_name(self):
        ds.computer_signed_in = lambda deep=False: True
        v, _pid = self.slash("/datastash:install my-agent")
        self.assertEqual(v["decision"], "block")
        self.assertIsNone(ds.load_cmd("s1"))
        v, _pid = self.slash("/datastash:install")  # with no argument the plugin names the agent itself
        self.assertIn('ledger_agent_register with name "web-app"', v["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(ds.install_email_of("/datastash:install my-agent"))
        self.assertEqual(ds.install_email_of("  /DATASTASH:install " + EMAIL + " "), EMAIL)

    def test_the_example_address_is_never_signed_in(self):
        self.assertEqual(ds.EXAMPLE_EMAIL_LINE, "That's the example address. Type **dds sync** with your own email.")
        for line in ("datastash sync you@email.com", "sync datastash  YOU@Email.COM ", "/datastash:install you@email.com",
                     "datastash install You@email.com"):
            v, _pid = (self.slash if line.startswith("/") else self.prompt)(line)
            self.assertEqual(v["decision"], "block", line)
            self.assertEqual(v["reason"], ds._plain_typed(ds.EXAMPLE_EMAIL_LINE), line)
        self.assertEqual((self.calls, self.spawned), ([], []))

    def test_an_address_like_the_example_is_a_real_one(self):
        for i, line in enumerate(("datastash sync someone@email.com", "/datastash:install someone@email.com")):
            v, pid = (self.slash if line.startswith("/") else self.prompt)(line, sid=f"r{i}")
            self.assertEqual(v["systemMessage"], ds.ASKING_CODE_LINE, line)
            self.check(pid)
            self.assertEqual(self.calls[-1][3]["email"], "someone@email.com")


class NeverAsksForAName(signin.EmailSignIn):
    """Owner (XLI-470): the plugin names the agent itself; the cases that used to ask the person."""
    def test_the_names_it_picks(self):
        from unittest import mock
        home = "/"  # the home folder or "/" with no usable user name: the case that used to ask
        odd = os.path.join(os.path.dirname(self.folder), "odd", "...")
        os.makedirs(odd)
        with mock.patch("getpass.getuser", return_value="..."), mock.patch.object(ds, "HOME", "/"), \
                mock.patch.dict(os.environ, {"DATASTASH_DEVICE_NAME": "Sams MacBook Pro"}):
            k, home_name = ds.auto_name(home, None)
            self.assertEqual(k, "name")
            self.assertRegex(home_name, r"^sams-macbook-pro-[0-9a-f]{4}$")
            k, odd_name = ds.auto_name(odd, None)
            self.assertRegex(odd_name, r"^sams-macbook-pro-[0-9a-f]{4}$")
            self.assertNotEqual(home_name, odd_name)  # two such folders differ
            self.assertEqual(ds._free_name(odd), odd_name)  # self-registration picks the same
            with mock.patch.dict(os.environ, {"DATASTASH_DEVICE_NAME": "..."}):
                self.assertRegex(ds.auto_name(odd, None)[1], r"^computer-[0-9a-f]{4}$")
        print(f"\n  picked: home folder or / (no user name) -> {home_name}; odd folder '...' -> {odd_name}", file=sys.stderr)

    def test_a_taken_name_takes_the_fallback_once_then_the_servers_line(self):
        ds.save_agent("web-app", signin.OWN, signin.KEY, signin.WB, os.path.join(os.path.dirname(self.folder), "other"))
        fb = ds.fallback_name(self.folder)
        self.assertEqual(ds.auto_name(self.folder, None), ("name", fb))  # XLI-1376: held here: the fallback, never -2
        seq = iter([(409, {"code": "agent_name_taken"}), (409, {"code": "agent_name_taken"})])
        inner = ds.http

        def http(method, path, key=None, body=None, **kw):
            if path == ds.AGENT_REGISTER_PATH:
                got = next(seq, None)
                if got:
                    self.calls.append((method, path, key, body))
                    raise ds.ApiError(*got)
            return inner(method, path, key=key, body=body, **kw)
        ds.http = http
        self.signed_in_by_code()
        names = [c[3]["name"] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]
        self.assertEqual(names, [fb])  # XLI-1376: taken by datastash: one POST, never a counter name
        taken = ds.server_refused({"code": "agent_name_taken"}, ds.INSTALL_FAILED_LINE) + " " + ds.NAME_STEP
        self.assertEqual(self.stop()["systemMessage"], signed_in_msg(failed=taken))
        print(f"\n  picked: taken here -> {fb}; taken on datastash -> the server's line and the sign-in step", file=sys.stderr)


class SameFolderOnAnotherComputer(signin.EmailSignIn):
    """Review MEDIUM (1.0.56): the same folder name already an agent on another of the person's computers. The server
    answers XLI-419's line ("web-app is on laptop ... datastash computer remove laptop ... Or pick another name"), only for
    another computer's login. XLI-1376: the plugin makes no counter name; it shows that line plus NAME_STEP (either step
    works), one POST, nothing registered, never a question."""
    def server(self, elsewhere):
        """A register that answers names in elsewhere ({name: (code, computer)}) as on another computer, else made."""
        inner = ds.http

        def http(method, path, key=None, body=None, **kw):
            if path == ds.AGENT_REGISTER_PATH:
                name = body["name"]
                if name in elsewhere:
                    self.calls.append((method, path, key, body))
                    code, pc = elsewhere[name]
                    raise ds.ApiError(409, {"code": code, "message": f"{name} is on {pc} (last seen 3 days ago). Type "
                                            f"**datastash computer remove {pc}** to free it. Or pick another name. Nothing was saved."})
                self.answers[path] = (200, {"agent_id": signin.OWN, "name": name, "notes_tabs": [{"workbook_id": signin.WB}]})
            return inner(method, path, key=key, body=body, **kw)
        ds.http = http

    def names(self):
        return [c[3]["name"] for c in self.calls if c[1] == ds.AGENT_REGISTER_PATH]

    def no_pick_line(self, msg):
        self.assertNotIn("pick another", msg.lower())
        self.assertNotIn("computer remove", msg)

    def refused(self, code, pc):
        """The stop line for the server's answer about another computer: its own line, then NAME_STEP (XLI-1376)."""
        body = {"code": code, "message": f"web-app is on {pc} (last seen 3 days ago). Type **datastash computer remove "
                                         f"{pc}** to free it. Or pick another name. Nothing was saved."}
        return ds.server_refused(body, ds.INSTALL_FAILED_LINE) + " " + ds.NAME_STEP

    def test_a_second_computer_gets_the_servers_line_and_the_sign_in_step(self):
        self.server({"web-app": ("agent_name_taken", "laptop"), "web-app-2": ("agent_name_taken", "laptop")})
        self.signed_in_by_code()
        msg = self.stop()["systemMessage"]
        self.assertEqual(msg, signed_in_msg(failed=self.refused("agent_name_taken", "laptop")))  # XLI-530: the sign-in stands
        self.assertIn(ds._plain_typed(ds.NAME_STEP), msg)
        self.assertEqual(self.names(), ["web-app"])  # XLI-1376: one POST, never "web-app-2"
        self.assertIsNone(ds.read_key("web-app"))
        self.assertIsNone(ds.read_key("web-app-2"))
        print(f"\n  second computer shows: {msg}", file=sys.stderr)

    def test_a_third_computer_bound_name_gets_the_same_step(self):
        self.server({"web-app": ("agent_bound", "desktop"), "web-app-2": ("agent_name_taken", "laptop")})
        self.signed_in_by_code()
        msg = self.stop()["systemMessage"]
        self.assertEqual(msg, signed_in_msg(failed=self.refused("agent_bound", "desktop")))
        self.assertEqual(self.names(), ["web-app"])  # XLI-1376: agent_bound stops too, no "web-app-2" or "-3"

    def test_a_reinstall_on_the_same_computer_reuses_its_name(self):
        self.server({})  # this computer's own agent: the server answers it as existing, never the other-computer line
        self.signed_in_by_code()
        self.assertEqual(self.stop()["systemMessage"], signed_in_msg(ds._plain_typed(ds.SYNCED_LINE)))  # XLI-492: the onboarding after Done
        self.assertEqual(ds.login_install("web-app", self.folder), ds.DONE_LINE)  # again here, local key or not
        self.assertEqual(self.names(), ["web-app", "web-app"])

    def test_no_pick_another_name_line_is_reachable(self):
        src = plugin_source()
        self.assertNotIn("Or pick another name", src)
        self.assertNotIn("_plain_line(msg)  # XLI-419", src)
        self.signed_in_by_code()
        self.stop()
        for code in ("agent_name_taken", "agent_bound"):  # every name on another computer, both codes: never relayed
            self.server({"web-app": (code, "laptop"), **{f"web-app-{i}": (code, "laptop") for i in range(2, 30)}})
            line = ds.login_install("web-app", self.folder)
            self.no_pick_line(line)
            self.assertEqual(line, ds.INSTALL_FAILED_LINE)  # 20 tries all taken: the plain retry line, no name asked


for _n in [n for n in vars(signin.EmailSignIn) if n.startswith("test_")]:  # run only this card's tests here
    setattr(InstallWithEmail, _n, None)
    setattr(NeverAsksForAName, _n, None)
    setattr(SameFolderOnAnotherComputer, _n, None)

if __name__ == "__main__":
    unittest.main()
