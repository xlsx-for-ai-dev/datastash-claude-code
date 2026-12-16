#!/usr/bin/env python3
"""XLI-1100: the plugin sends no person (and no AI) to the /agents or /device pages; both answer 410 on prod (x-live
src/agents/approval.ts GET /agents, src/agents/device-grant.ts /device). Every line that named a page now says the typed
step that exists today, or nothing when no step is needed. The ruled wording (XPM rulings on the card, owner rule: every
typed command in bold) is checked word for word.
Out of this card (XLI-1106 retires the device-code login): the login flow's functions, AGENTS_URL's definition and the
login help text.
Run: HOME=<throwaway> python3 -I test/test_xli1100_no_pages.py"""
import ast
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from plugin_source import plugin_trees  # noqa: E402
import harness  # noqa: E402,F401
from test_status import ds, TMP  # noqa: E402

REPO = os.path.dirname(HERE)
PAGE = re.compile(r"getdatastash\.com/(?:agents|device)\b|(?<![\w/])/(?:agents|device)(?![\w/.-])|\bagents page\b|"
                  r"\bdevice page\b|Turn private on|Don't allow|Allow all|\bwaiting for your OK on\b")
# The device-code login (dead since XLI-390 P1; HOOK_SIGN_IN is False) is XLI-1106's, not this card's.
LOGIN_FLOW = {"_pending_code", "_start_code", "cmd_login", "device_sign_in", "person_sign_in_text"}
DOCS = ["README.md", "plugins/datastash/skills/datastash-agent/SKILL.md", "plugins/datastash/gemini/GEMINI.md",
        "rules/AGENTS.md", "plugins/datastash/codex/skills/datastash/SKILL.md"]


def _hits():
    out = []
    for path, tree in plugin_trees():
        skip = set()
        for f in ast.walk(tree):
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name in LOGIN_FLOW:
                skip.update(id(n) for n in ast.walk(f))
            if isinstance(f, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "AGENTS_URL" for t in f.targets):
                skip.update(id(n) for n in ast.walk(f))  # the definition stays until XLI-1106
        for n in ast.walk(tree):
            if id(n) in skip:
                continue
            if isinstance(n, ast.Name) and n.id == "AGENTS_URL" and isinstance(n.ctx, ast.Load):
                out.append(f"{os.path.basename(path)}:{n.lineno} uses AGENTS_URL")
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and PAGE.search(n.value) \
                    and not n.value.lstrip().startswith(("XLI-", '"""')) and len(n.value) < 2000:
                out.append(f"{os.path.basename(path)}:{n.lineno} {n.value[:70]!r}")
    return out


class NoPagePointers(unittest.TestCase):
    def test_no_string_or_url_points_at_agents_or_device(self):
        self.assertEqual(_hits(), [])

    def test_docs_name_no_page(self):
        for rel in DOCS:
            with open(os.path.join(REPO, rel)) as f:
                bad = [f"{rel}:{i}" for i, line in enumerate(f, 1) if PAGE.search(line)
                       and not (rel == "README.md" and 119 <= i <= 145)]  # README 119-145 is the login: XLI-1106
            with self.subTest(doc=rel):
                self.assertEqual(bad, [])

    def test_docs_say_the_ruled_lines(self):  # Q12
        with open(os.path.join(REPO, "README.md")) as f:
            readme = f.read()
        with open(os.path.join(REPO, "plugins/datastash/skills/datastash-agent/SKILL.md")) as f:
            skill = f.read()
        self.assertIn("3. On a computer signed in with dds sync these agents are on at once; nothing opens in a "
                      "browser.", readme)
        self.assertIn("type **make <name> private**. Until you do, it is on datastash.", readme)
        self.assertIn("(the plugin answers itself: the person types **make <name> private**; you never set private)", skill)
        self.assertIn("(the person made its agent private by typing **make <name> private**)", skill)


class RuledWording(unittest.TestCase):
    """The lines the owner's rulings fixed (Q2-Q11), word for word."""

    def test_off_waiting_is_gone(self):  # Q2: no new line either
        self.assertFalse(hasattr(ds, "OFF_WAITING"))

    def test_private_lines(self):  # Q3-Q7
        self.assertEqual(ds.PRIVATE_LINK, "To keep {name} private, type **make {name} private**. Until you do, it is on "
                                          "datastash.")
        self.assertEqual(ds.PRIVATE_ALREADY, '"{name}" is private: datastash shares nothing from it with your other '
                                             "agents. To change that, type **make {name} public**.")
        self.assertTrue(ds.PRIVATE_REFUSAL.endswith("(only the person changes private, by typing **make <name> "
                                                    "public**)"), ds.PRIVATE_REFUSAL)
        self.assertTrue(ds.PRIVATE_STATUS.endswith("(the person changes private by typing **make <name> public**)"),
                        ds.PRIVATE_STATUS)
        self.assertTrue(ds.PRIVATE_DENY.endswith("Only the person changes private, by typing **make <name> public**."),
                        ds.PRIVATE_DENY)
        for name in ("PRIVATE_LINK", "PRIVATE_ALREADY", "PRIVATE_REFUSAL", "PRIVATE_STATUS", "PRIVATE_DENY"):
            self.assertNotIn("{url}", getattr(ds, name), name)

    def test_the_notes_to_the_ai_drop_the_allow_clause(self):  # Q8
        self.assertEqual(ds.BACK_ON_NOTE.format(note="N", name="web", url="URL"),
                         'N: the person typed "put web back on datastash". The plugin checks it was typed by them, '
                         "then puts that folder back on and its agent joins again. Tell the person that in one plain "
                         "line. Never register an agent or get a key yourself.")
        self.assertEqual(ds.ADD_NOTE.format(note="N", name="web", url="URL"),
                         'N: the person typed "add web". The plugin checks it was typed by them, then that folder\'s '
                         "agent joins datastash. Tell the person that in one plain line. Never register an agent or "
                         "get a key yourself.")

    def test_heal_why_for_a_waiting_agent(self):  # Q11
        self.assertEqual(ds.HEAL_WHY.get("agent_waiting_for_person"),
                         "it is not switched on yet: the person types **dds install** in its session")


class FixedLinesInUse(unittest.TestCase):
    """The functions that print those lines, run for real (module state patched, nothing sent)."""

    def test_private_answer(self):
        with mock.patch.object(ds, "_leave_folders", return_value=["/work/web"]), \
                mock.patch.object(ds, "is_private", return_value=True):
            self.assertEqual(ds.private_answer("web"), '"web" is private: datastash shares nothing from it with your '
                                                       "other agents. To change that, type **make web public**.")
        with mock.patch.object(ds, "_leave_folders", return_value=["/work/web"]), \
                mock.patch.object(ds, "is_private", return_value=False), \
                mock.patch.object(ds, "private_field_seen", return_value=True):
            self.assertEqual(ds.private_answer("web"), "To keep web private, type **make web private**. Until you do, "
                                                       "it is on datastash.")

    def test_private_link_refusal(self):
        with mock.patch.object(ds, "is_private", return_value=True):
            line = ds.private_link_refusal(None, "/work/b", "/work/a")
        self.assertEqual(line, "/work/a: this folder's agent is private, so it is never put into another folder and no "
                               "other agent is linked here (only the person changes private, by typing **make <name> "
                               "public**)")

    def test_back_on_says_the_install_step_for_an_agent_not_on_yet(self):  # Q9
        with mock.patch.object(ds, "record_back_on"), mock.patch.object(ds, "pin_on_session"), \
                mock.patch.object(ds, "enroll_folder", return_value="joined"), \
                mock.patch.object(ds, "install_update_lines", return_value=[]):
            out = ds.install_answer("back_on", {"name": "web", "folders": ["/work/web"]})
        self.assertEqual(out, ['"web" is back on datastash. Type **dds install** in its session to switch it on.'])

    def test_the_updated_list_says_the_install_step_for_an_agent_not_on_yet(self):  # Q10
        ds.ensure_dirs()
        ds.write_private(ds.INSTALL_ASKED_PATH, json.dumps({"at": int(time.time()), "sid": "sess1"}))
        if os.path.exists(ds.INSTALL_UPDATED_PATH):
            os.replace(ds.INSTALL_UPDATED_PATH, os.path.join(TMP, f"old-updated-{time.time()}"))
        with mock.patch.object(ds, "all_agents", return_value=[]), \
                mock.patch.object(ds, "_enrolled", return_value={"/work/docs": {"name": "docs"}}), \
                mock.patch.object(ds, "is_off", return_value=False), \
                mock.patch.object(ds, "is_private", return_value=False), \
                mock.patch.object(ds, "_folder_has_agent", return_value=False), \
                mock.patch.object(ds, "off_folders", return_value={}):
            lines = ds.install_update_lines()
        self.assertEqual(lines, ["Your agents on datastash now: docs (not on yet: type **dds install** in its "
                                 "session)."])

    def test_no_approve_url_from_the_server_means_none_not_a_page(self):
        got = ds.norm_listening({"waiting_agents": [{"name": "Docs", "server": "Desk"}]})
        self.assertIsNone(got["approve_url"])


if __name__ == "__main__":
    unittest.main()
