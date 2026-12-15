#!/usr/bin/env python3
"""XLI-1058 (XLI-963 part 6b, slice B), row N1f: a refused key never makes a fresh "-2" agent (the XLI-516 path is gone).
Before (plugin a752f7a8): key_heal on a computer signed in by the emailed code, for a keyed agent whose key datastash
refused with a clear no (agent_not_found, agent_bound, has_key, not_allowed) and that the computer sign-in does not
serve (signin_serves False: the twin case), called _heal_replace -> _login_install(fresh_only=True): a register POST
for "<old>-2", a new agent config here, the old agent's files to the trash.
Now: key_heal answers "refused", registers nothing, makes no agent config, and tells the person one stop line (W6,
DRAFT wording) that names the step that removes the old keyed agent (**dds remove OLD**). The same on an older email
login with no computer sign-in, where the old path was reached too.
The stop line is matched by its stable step fragment, not its DRAFT wording.
No network; a throwaway HOME and config folder, enforced by test/harness.py; made-up names and ids.
Run: python3 -m pytest -q -p no:cacheprovider test/test_xli963_6b.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_no_key_for_adopted as adopted  # noqa: E402  (the modules, so their own tests are not collected here)
import test_refused_key_heals as heals  # noqa: E402
from test_install import KEY  # noqa: E402
from test_xli493 import ds  # noqa: E402
import harness  # noqa: E402,F401  (the throwaway HOME)

FRESH = "00000000-0000-0000-0000-0000000000bb"
WB2 = "22222222-3333-4444-5555-666666666666"
REFUSED = (404, {"code": "agent_not_found", "message": "No agent with that agent_id was registered by this connection."})


def never_made(t, name, here):
    """The N1f outcome: zero register POSTs, no new agent config, the old agent and its key stay, the stop line once."""
    t.assertEqual([c for c in t.calls if c[1] == ds.AGENT_REGISTER_PATH], [], "a register POST: a fresh agent")
    t.assertEqual(sorted(a["slug"] for a in ds.all_agents()), [name], "a new agent config here")
    t.assertFalse(os.path.exists(ds.conf_path(name + "-2")))
    t.assertIsNone(ds.read_json(ds._made_path(here), None))  # no made record: nothing was set up
    t.assertEqual(ds.read_key(name), KEY)  # the old key file stays (never trashed)
    t.assertEqual(ds.take_notices([ds.notice_cause("replaced", name + "-2")]), [])
    told = ds.take_notices([ds.notice_cause("keyheal", name)])
    t.assertEqual(len(told), 1, "the stop line, once")
    t.assertIn(f"**dds remove {name}**", told[0])  # W6 (DRAFT) names the step that removes the old keyed agent
    t.assertNotIn("fresh agent", told[0])
    t.assertNotIn("\n", told[0])
    mark = ds.read_json(ds._heal_mark_path(name), {})
    t.assertEqual((mark.get("result"), mark.get("code")), ("refused", "agent_not_found"))
    t.assertIn(f"**dds remove {name}**", mark.get("stop") or "")  # doctor's line shows the same step


@adopted.own_tests_only
class Creators(adopted.Base):
    """The computer sign-in (emailed code, computer credential): the folder's own agent is another id, so the sign-in
    does not serve this keyed agent (signin_serves False) and its key is refused with agent_not_found."""

    def setUp(self):
        super().setUp()
        self.lookup = {ds.folder_key(self.folder): (adopted.OTHER, True)}  # the folder agent is another agent
        self.answers[ds.AGENT_KEY_PATH] = REFUSED
        self.answers[ds.AGENT_REGISTER_PATH] = (200, {"agent_id": FRESH, "name": adopted.NAME + "-2",
                                                      "registered": True, "notes_tabs": [{"workbook_id": WB2}]})

    def test_refused_key_never_makes_a_fresh_agent(self):
        self.assertTrue(ds.email_login() and ds.computer_cred())
        self.assertIs(ds.signin_serves(self.rec(), self.folder), False)
        self.assertEqual(self.background(), "refused")
        self.assertEqual(len(self.key_calls()), 1)  # the one ask, refused: no fresh agent's first key
        never_made(self, adopted.NAME, self.folder)


@adopted.own_tests_only
class CreatorsOldLogin(heals.Heal):
    """An older email login with no computer sign-in (signin_serves False without a lookup): the old path was reached
    here too."""

    def test_refused_key_never_makes_a_fresh_agent_on_an_older_email_login(self):
        self.signed_in()
        self.assertTrue(ds.email_login())
        self.assertFalse(ds.computer_cred())
        self.assertIs(ds.signin_serves(ds.agent_for(self.folder), self.folder), False)
        self.heal_pickup = False
        self.refused_key(REFUSED, heals.PICKUP_OK)
        self.assertEqual(self.heal(), "refused")
        self.assertEqual(len(self.key_calls()), 1)
        self.assertEqual(ds.agent_for(self.folder)["slug"], heals.NAME)
        never_made(self, heals.NAME, self.folder)


if __name__ == "__main__":
    unittest.main()
