#!/usr/bin/env python3
"""XLI-545 (owner 12-02: "dds and datastash are interchangeable"): every command in both forms gives the same result,
the plugin and its skill teach only the dds form, and the datastash command (and dds) sits at one fixed path, so a
session that updates itself while it runs never loses it.
Run: python3 -m pytest -q test/test_command_table.py"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_source  # noqa: E402
import harness  # noqa: E402,F401  (a throwaway HOME and datastash folder; no network)
import test_status  # noqa: E402
from test_status import ds  # noqa: E402
import test_xli511  # noqa: E402

PLUGIN = os.path.realpath(os.path.join(HERE, "..", "plugins", "datastash"))
SKILL = os.path.join(PLUGIN, "skills", "datastash-agent", "SKILL.md")
TMP = harness.ROOT

# A line that tells the person to type the datastash form (what the plugin shows and the skill teaches is dds X).
TEACHES_DATASTASH = re.compile(r"""\b[Tt]ype:? (?:\*\*|"|'|`|\\")?(?:datastash [a-z@<\[]|(?:main|sync|functions) datastash\b)""")

# XLI-1376 (XPM ruling on the guard, 12-27): the one allowed "datastash logout" is the taken-name stop's step, NAME_STEP,
# word for word with its warning that the logout switches off this computer's other agents. Only that exact statement is
# taken out before the guard reads the program; a changed text (the warning dropped) or the line anywhere else still fails.
ALLOWED_LOGOUT_STEP = ("To set this folder up, type **datastash logout**, then **datastash sync you@email.com**: on that "
                       "sign-in datastash makes each folder its own agent. The logout switches off the other agents this "
                       "computer set up and stops their keys; start a Claude Code session in each of those folders to set "
                       "it up again.")
NAME_STEP_STMT = re.compile(r'^NAME_STEP = (\((?:\s*"(?:[^"\\\n]|\\.)*")+\s*\))\n', re.M)


def without_the_allowed_step(src):
    """The program's text with the NAME_STEP statement taken out, only when its words are exactly ALLOWED_LOGOUT_STEP."""
    out = src
    for m in NAME_STEP_STMT.finditer(src):
        if ast.literal_eval(m.group(1)) == ALLOWED_LOGOUT_STEP:
            out = out.replace(m.group(0), "", 1)
    return out


def teaches_datastash(src):
    """What the guard finds in the program's text: each "type datastash X" line, and each "datastash logout**"."""
    rest = without_the_allowed_step(src)
    return TEACHES_DATASTASH.findall(rest) + ["datastash logout**"] * rest.count("datastash logout**")


def other_form(line):
    """The datastash spelling of a dds line, word for word (what a person may type instead)."""
    return re.sub(r"(?<![\w.-])dds(?![\w.-])", "datastash", line)


class EveryCommandInBothForms(unittest.TestCase):
    """every command in both forms: the one table (TYPED_COMMANDS) reaches the same handler from dds X and datastash X."""

    def test_every_command_in_both_forms_reaches_the_same_handler(self):
        self.assertGreaterEqual(len(ds.TYPED_COMMANDS), 40)
        for dds, long_form, kind in ds.TYPED_COMMANDS:
            with self.subTest(command=dds):
                self.assertTrue(dds.lower().startswith("dds ") or " dds" in dds.lower(), dds)
                self.assertEqual(ds.typed_command_kind(dds), kind)
                self.assertEqual(ds.typed_command_kind(long_form), kind)
                for v in (dds.upper(), "  " + dds + "  ", other_form(dds)):
                    self.assertEqual(ds.typed_command_kind(v), kind, v)

    def test_a_command_reachable_in_one_form_only_fails(self):
        """Each row's datastash form is its dds form word for word, and the person gate sees both the same."""
        for dds, long_form, _kind in ds.TYPED_COMMANDS:
            with self.subTest(command=dds):
                if dds.startswith("Keep my agents"):
                    self.assertEqual(long_form, ds.KEEP_PHRASE)
                else:
                    self.assertEqual(other_form(dds), long_form)
                self.assertEqual(ds.typed_step_phrase(dds), ds.typed_step_phrase(long_form))
                self.assertEqual(ds.onboard_phrase(dds), ds.onboard_phrase(long_form))
                self.assertEqual(ds.status_phrase(dds), ds.status_phrase(long_form))

    def test_the_commands_list_is_all_in_the_table(self):
        """The typed lines of the 12-01 commands list (hook-matched ones) are all rows."""
        kinds = {k for _d, _l, k in ds.TYPED_COMMANDS}
        for k in ("install", "uninstall", "sync", "sync_email", "sync_code", "remove", "main",
                  "fleet_create", "fleet_list", "fleet_revoke", "computers", "computer_remove",
                  "cli_off", "tpc_off", "logout", "functions", "self_update_on", "self_update_off", "keep", "here_off",
                  "leave", "back_on", "add_ds", "dds_stats", "dds_update", "dds_deliver", ds.IMPLEMENT_KIND,
                  "dds_ab_off", "dds_ab_on", "estimates_on", "estimates_off", "estimate_cards", "estimate_recalc"):
            self.assertIn(k, kinds)

    def test_no_overlap_between_two_commands(self):
        self.assertEqual(ds.typed_command_kind("dds off for a day"), "dds_ab_off")  # never "turn off agent 'for a day'"
        self.assertEqual(ds.typed_command_kind("dds off here"), "here_off")
        self.assertEqual(ds.typed_command_kind("add notes to dds"), "add_ds")  # never a folder named "notes to dds"
        self.assertIsNone(ds.typed_command_kind("adds remove x"))
        self.assertIsNone(ds.typed_command_kind("please dds remove x"))


class PromptHookBothForms(test_status.Base):
    """The prompt hook itself answers both forms the same."""

    def setUp(self):
        super().setUp()
        self.folder = harness.tmpdir(self, dir=TMP)

    def test_functions_and_stats_show_the_same_in_both_forms(self):
        for dds in ("dds functions", "functions dds", "dds stats"):
            with self.subTest(command=dds):
                self.assertEqual(self.prompt(dds, sid="s-a"), self.prompt(other_form(dds), sid="s-b"))


class UninstallBothForms(test_xli511.Base511):
    """"dds uninstall" works the same as the slash form: the owner's question, and a typed no deletes nothing."""

    def test_dds_uninstall_asks_the_same_question_and_no_deletes_nothing(self):
        self.signed_in_with_two_agents()
        for typed in ("/datastash:uninstall", "dds uninstall", "datastash uninstall"):
            with self.subTest(typed=typed):
                v, _pid = self.slash(typed) if typed.startswith("/") else self.prompt(typed)
                self.assertEqual(v["decision"], "block")
                self.assertEqual(v["reason"], ds._plain_typed(test_xli511.OWNER_QUESTION))
                v, _pid = self.answer("no")
                self.assertEqual(v["reason"], ds.NOTHING_DELETED_LINE)  # XLI-956: U-NO, "Nothing changed."
                self.assertEqual(self.claude, [])
                self.assertTrue(os.path.isdir(ds.CONF) and ds.login_present())

    def test_dds_remove_takes_the_agent_out_like_datastash_remove(self):
        self.signed_in_with_two_agents()
        v, pid = self.answer("dds remove old-helper")
        self.assertIn("Removing it.", v["hookSpecificOutput"]["additionalContext"])
        sent = self.sent(ds.AGENT_REMOVE_PATH)
        self.assertEqual([s[3]["name"] for s in sent], ["old-helper"])
        self.assertTrue(test_xli511.mac_ok(sent[0][3]["typed_proof"], "agent_remove:old-helper", "dds remove old-helper",
                                           pid))
        self.assertEqual(self.stop()["systemMessage"], 'datastash: "old-helper" is removed from datastash.')
        self.assertIsNone(ds.read_key("old-helper"))

    def test_dds_uninstall_on_a_computer_not_signed_in_is_the_same_line(self):
        out = {}
        for typed in ("/datastash:uninstall", "dds uninstall"):
            v, _pid = self.slash(typed) if typed.startswith("/") else self.prompt(typed)
            out[typed] = v["reason"]
        self.assertEqual(out["dds uninstall"], out["/datastash:uninstall"])
        self.assertEqual(out["dds uninstall"], ds._plain_typed(ds.UNINSTALL_QUESTION_OUT))  # XLI-956: U-Q-OUT


class TeachesTheDdsForm(unittest.TestCase):
    """A unit test that fails if the skill or the plugin's help teaches the datastash form."""

    def test_the_skill_and_commands_teach_only_dds(self):
        files = [SKILL] + [os.path.join(PLUGIN, "commands", n) for n in sorted(os.listdir(os.path.join(PLUGIN, "commands")))]
        for p in files:
            with open(p) as f:
                text = f.read()
            with self.subTest(file=os.path.basename(p)):
                self.assertEqual(TEACHES_DATASTASH.findall(text), [])
                self.assertNotIn("type datastash sync", text)
        with open(SKILL) as f:
            text = f.read()
        self.assertIn('every line the person types works the same as "dds X" and as "datastash X"', text)

    def test_the_plugins_shown_lines_teach_only_dds(self):
        src = plugin_source()
        # XLI-956 (owner 12-13): U-Q dropped its "type **datastash logout** here" hand-off. XLI-1376: the one exception
        # is the taken-name stop's NAME_STEP, exactly as allowed, with its warning
        self.assertEqual(teaches_datastash(src), [])
        self.assertEqual(ds.NAME_STEP, ALLOWED_LOGOUT_STEP)
        self.assertIn("switches off the other agents", ALLOWED_LOGOUT_STEP)
        self.assertEqual(len(NAME_STEP_STMT.findall(src)), 1)  # the one statement the guard leaves out
        for line in (ds.SYNC_TYPE_LINE, ds.FUNCTIONS_AGAIN_LINE, ds.MAIN_READY, ds.REMOVE_USAGE_LINE,
                     ds.FLEET_USAGE_LINE, ds.COMPUTER_USAGE_LINE, ds.TPC_ON_LINE, ds.AB_OFF_DONE,
                     ds.SYNC_NOT_TYPED_LINE, ds.IMPLEMENT_NOT_TYPED_LINE, ds.HEAL_AGAIN_STEPS):
            with self.subTest(line=line[:40]):
                self.assertNotRegex(line, r"\*\*datastash |'datastash |\"datastash ")
                self.assertRegex(line, r"\bdds ")

    def test_a_logout_line_anywhere_else_still_fails(self):
        """XLI-1376: the guard is narrowed to NAME_STEP's exact words only; a logout line elsewhere, or NAME_STEP
        with its warning dropped, is still found."""
        src = plugin_source()
        for extra in ('X_LINE = "Type **datastash logout** here."\n',
                      'X_LINE = "To start again, type **datastash logout**, then sync."\n',
                      'X_AI = "tell the person: datastash logout** first"\n'):
            with self.subTest(extra=extra):
                self.assertNotEqual(teaches_datastash(src + extra), [])
        no_warning = ALLOWED_LOGOUT_STEP.split(" The logout switches off")[0]
        changed = NAME_STEP_STMT.sub(lambda m: "NAME_STEP = (" + json.dumps(no_warning) + ")\n", src)
        self.assertNotEqual(changed, src)
        self.assertNotEqual(teaches_datastash(changed), [])  # the step without its warning is no longer the allowed one


def make_copy(cache, version):
    """A whole plugin copy of `version` in a Claude Code cache folder (the repo's plugin, its plugin.json at that version)."""
    root = os.path.join(cache, version)
    shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("__pycache__"))
    pj = os.path.join(root, ".claude-plugin", "plugin.json")
    with open(pj) as f:
        meta = json.load(f)
    meta["version"] = version
    with open(pj, "w") as f:
        json.dump(meta, f)
    return root


class FixedPath(unittest.TestCase):
    """The shell command resolves after an in-place update with the old version folder removed."""

    def setUp(self):
        self.home = harness.tmpdir(self, dir=TMP)
        self.conf = os.path.join(self.home, "ds-conf")
        self.plugins = os.path.join(self.home, ".claude", "plugins")
        self.cache = os.path.join(self.plugins, "cache", "datastash", "datastash")
        os.makedirs(self.cache)
        self.trash = harness.tmpdir(self, dir=TMP)
        self.saved = ds.CONF, ds.STATE
        ds.CONF, ds.STATE = self.conf, os.path.join(self.conf, "state")
        self.addCleanup(self.restore)

    def restore(self):
        ds.CONF, ds.STATE = self.saved

    def installed(self, version, root):
        with open(os.path.join(self.plugins, "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {"datastash@datastash": [
                {"scope": "user", "version": version, "installPath": root}]}}, f)

    def run_cmd(self, name, run_root, *args):
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": self.home, "DATASTASH_CONFIG_DIR": self.conf,
               "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude"), "DATASTASH_NO_NETWORK": "1",
               "DATASTASH_NO_SWITCH": "1", "TMPDIR": TMP}
        if run_root:
            env["DATASTASH_RUN_ROOT"] = run_root
        return subprocess.run([os.path.join(ds.fixed_command_dir(), name)] + list(args), env=env, cwd=self.home,
                              capture_output=True, text=True, timeout=60)

    def session_line(self, root):
        env_file = os.path.join(self.home, "env")
        keep = {k: os.environ.get(k) for k in ("CLAUDE_ENV_FILE", "DATASTASH_RUN_ROOT", "PATH")}
        os.environ["CLAUDE_ENV_FILE"] = env_file
        os.environ.pop("DATASTASH_RUN_ROOT", None)
        os.environ["PATH"] = f"{root}/scripts/cli:/usr/bin:/bin"
        try:
            ds.put_on_path()
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        with open(env_file) as f:
            return f.read()

    def test_the_session_line_puts_the_fixed_folder_first_and_names_this_copy(self):
        line = self.session_line(PLUGIN)
        got = subprocess.run(["sh", "-c", '. "$1"; printf "%s\\n%s" "$PATH" "$DATASTASH_RUN_ROOT"', "sh",
                              os.path.join(self.home, "env")], env=dict(os.environ, PATH=f"{PLUGIN}/scripts/cli:/usr/bin:/bin"),
                             capture_output=True, text=True, timeout=20).stdout.split("\n")
        self.assertEqual(got[0].split(":")[0], ds.fixed_command_dir())
        self.assertEqual(got[1], os.path.dirname(os.path.dirname(os.path.realpath(ds.__file__))))
        self.assertNotIn("/plugins/cache/", got[0].split(":")[0])
        self.assertEqual(line.count("\n"), 1)
        d = ds.fixed_command_dir()
        with open(os.path.join(d, "datastash")) as f:
            self.assertEqual(f.read(), ds.FIXED_LAUNCHER_TEXT)
        self.assertEqual(os.readlink(os.path.join(d, "dds")), "datastash")
        self.assertEqual(os.stat(d).st_mode & 0o777, 0o700)
        self.assertTrue(os.access(os.path.join(d, "dds"), os.X_OK))
        self.assertIn("bin", ds.KEY_OWN_DIRS)  # kept from tool calls like the rest of the datastash folder

    def test_the_command_resolves_after_an_in_place_update_with_the_old_folder_removed(self):
        old = make_copy(self.cache, "1.0.94")
        self.installed("1.0.94", old)
        self.session_line(old)
        for name in ("datastash", "dds"):
            r = self.run_cmd(name, old, "version")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("running: 1.0.94", r.stdout)
        new = make_copy(self.cache, "1.0.95")  # the update lands: Claude Code installs the new copy...
        self.installed("1.0.95", new)
        r = self.run_cmd("dds", old, "version")  # ...the session still runs the copy it loaded while it is there
        self.assertIn("running: 1.0.94", r.stdout)
        shutil.move(old, os.path.join(self.trash, "1.0.94"))  # ...and later removes the old version folder
        for name in ("datastash", "dds"):
            r = self.run_cmd(name, old, "version")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("running: 1.0.95", r.stdout)
            self.assertIn("installed: user 1.0.95", r.stdout)
        os.unlink(os.path.join(self.plugins, "installed_plugins.json"))  # no list: the newest whole copy there
        self.assertIn("running: 1.0.95", self.run_cmd("dds", old, "version").stdout)

    def test_no_copy_left_says_so_plainly(self):
        self.session_line(PLUGIN)
        r = self.run_cmd("dds", os.path.join(self.cache, "1.0.1"), "version")
        self.assertEqual(r.returncode, 127)
        self.assertIn("Type dds install in Claude Code.", r.stderr)

    def test_dds_is_the_plugins_own_command_and_its_guards_apply(self):
        self.session_line(PLUGIN)
        own = ds._ds_own_files()
        self.assertIn(os.path.realpath(os.path.join(ds.fixed_command_dir(), "dds")), own)
        self.assertIn(os.path.realpath(os.path.join(ds.fixed_command_dir(), "datastash")), own)
        self.assertTrue(ds._plugin_script(os.path.join(ds.fixed_command_dir(), "dds")))
        self.assertIsNotNone(ds.TOKEN_HELPER_RE.search("dds token --header"))
        self.assertIsNone(ds.TOKEN_HELPER_RE.search("adds token"))
        self.assertTrue(ds._touches_datastash_text("dds api GET /api/v1/agent/rows"))
        self.assertFalse(ds._touches_datastash_text("git log --oneline | grep adds"))
        self.assertTrue(ds._CLEAN_DS_PREFIX.match("dds status --all"))


class FilesOffHereRow(unittest.TestCase):
    """XLI-536 P2: dds files off here is one row of the table, in both forms, and overlaps no other command."""

    def test_dds_files_off_here_is_a_row_in_both_forms(self):
        rows = {d: (long_form, kind) for d, long_form, kind in ds.TYPED_COMMANDS}
        self.assertIn("dds files off here", rows)
        self.assertEqual(rows["dds files off here"], ("datastash files off here", "files_off_here"))
        for typed in ("dds files off here", "datastash files off here", "  DDS FILES OFF HERE "):
            self.assertEqual(ds.typed_command_kind(typed), "files_off_here", typed)
        self.assertEqual(ds.typed_command_kind("dds off here"), "here_off")
        self.assertIsNone(ds.typed_command_kind("dds files off"))
        self.assertIsNone(ds.typed_command_kind("please dds files off here"))


if __name__ == "__main__":
    unittest.main()
