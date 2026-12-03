#!/usr/bin/env python3
"""Offline tests for XLI-579 (plugin 1.0.101): XLI-557 part b, plugin dds main, name, private.
On the computer's one sign-in:
1. the typed dds main marks this session as the person's main view on datastash (x-live POST /api/v1/device/main-session,
   signed by the sign-in itself, action dds_main:<session>) and registers no agent; the marked session's calls send no
   DDS-Folder (they never make or reach the folder's agent); another session in that folder is the folder agent; the
   mark ends with its session (here and on datastash);
2. a typed /datastash:install says "Already set up." and registers or sends nothing;
3. dds name NEW calls x-live XLI-578's name route signed for this folder's agent; dds private / dds public send the
   note for this folder's own agent only, signed as 1.0.98 signs; a keyed agent's session is unchanged;
4. DDS update (typed, and the 6 AM dds-update --auto) for a folder agent reads with the computer sign-in and the
   DDS-Folder header (x-live XLI-604); no folder agent and no key: the existing line;
5. the real e2e: cleanup from a dds main session, its own folder's agent removed last, back to zero agents left.
No network; a throwaway HOME and config folder, enforced by test/harness.py.
Run: python3 -I test/test_dds_main_name_private.py"""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_onboarding as tob  # noqa: E402
import test_typed_sign_part1 as p1  # noqa: E402  (its own test classes are not run again here)
import test_typed_sign_part2 as p2  # noqa: E402
from test_email_signin import ACCESS, GRANT, LOGIN_ANSWER, ds  # noqa: E402

FA, OTHER = p1.FA, p1.OTHER
SID = "sess-main-00000001"  # a Claude Code session id (DDS-Session takes 8 to 128 characters)
SID2 = "sess-other-0000002"


def own_outcomes(sid=SID):
    return json.dumps(ds.read_json(ds._outcome_path(sid), {}))


class DdsMain(p2.Base):
    """XLI-557 part b rule 1: dds main marks this session main; nothing registers."""

    def mains(self):
        return [c for c in self.calls if c[1] == ds.MAIN_SESSION_PATH]

    def test_typed_dds_main_marks_this_session_signed_by_the_sign_in_and_registers_nothing(self):
        self.answers[ds.MAIN_SESSION_PATH] = (200, {"main": True})
        self.typed_phrase("dds main", sid=SID)
        sent = self.mains()
        self.assertEqual(len(sent), 1)
        _m, _p, cred, body = sent[0]
        self.assertIsInstance(cred, ds.ComputerCall)
        self.assertEqual(cred.headers, {"DDS-Session": SID})  # the session only, never the folder
        self.check_sync_proof(body["typed_proof"], f"dds_main:{SID}", "dds main", agent=GRANT)
        self.assertEqual(self.mcp_calls("ledger_agent_list"), [])
        self.assertFalse([c for c in self.calls if c[1] in (ds.AGENT_REGISTER_PATH, ds.AGENTS_NOTE_PATH)])
        self.assertTrue(ds.main_marked(SID))
        self.assertIn(ds.MAIN_READY, own_outcomes())

    def test_the_marked_sessions_calls_never_remake_the_folder_agent_another_session_is_it(self):
        self.answers[ds.MAIN_SESSION_PATH] = (200, {"main": True})
        self.typed_phrase("dds main", sid=SID)
        self.assertEqual(ds.ComputerCall(self.folder, SID).headers, {})  # no DDS-Folder: the sign-in itself
        self.assertIsNone(ds.folder_agent_here(self.folder, {"sid": SID, "proc": None}))
        other = ds.ComputerCall(self.folder, SID2).headers
        self.assertEqual(other["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))
        self.assertIsNotNone(ds.folder_agent_here(self.folder, {"sid": SID2, "proc": None}))

    def test_a_refused_mark_marks_nothing(self):
        self.answers[ds.MAIN_SESSION_PATH] = (403, {"error": "not_typed", "message": "Nothing was marked."})
        self.typed_phrase("dds main", sid=SID)
        self.assertEqual(len(self.mains()), 1)
        self.assertFalse(ds.main_marked(SID))
        self.assertNotIn(ds.MAIN_READY, own_outcomes())

    def test_the_mark_ends_with_its_session_here_and_on_datastash(self):
        self.answers[ds.MAIN_SESSION_PATH] = (200, {"main": True})
        self.answers[ds.MAIN_SESSION_END_PATH] = (200, {"main": False, "ended": True})
        self.typed_phrase("dds main", sid=SID)
        self.hook(ds.cmd_end, {"session_id": SID, "hook_event_name": "SessionEnd", "cwd": self.folder})
        ends = [c for c in self.calls if c[1] == ds.MAIN_SESSION_END_PATH]
        self.assertEqual(len(ends), 1)
        self.assertEqual(ends[0][2].headers, {"DDS-Session": SID})
        self.assertFalse(ds.main_marked(SID))

    def test_the_model_alone_marks_nothing(self):
        self.prompt("dds main", sid=SID, source="sdk")
        self.run_checks()
        self.assertEqual(self.mains(), [])


class InstallSignedIn(p2.Base):
    """Rule 2: a typed install on a computer already signed in: "Already set up.", nothing registered or sent."""

    def install_out(self):
        out, _pid = self.slash("/datastash:install")
        self.run_checks()
        return json.dumps(out)

    def only_the_sign_in_check(self):
        # XLI-579 fix 2: one call, the sign-in's own agents list on the bare login; nothing registered or spawned
        self.assertEqual([(c[0], c[1], c[2]) for c in self.calls], [("GET", ds.AGENTS_LIST_PATH, ACCESS)])
        self.assertEqual(self.spawned, [])

    def test_typed_install_on_a_live_sign_in_says_already_set_up_and_registers_nothing(self):
        out = self.install_out()
        self.assertIn(ds.ALREADY_SET_UP_LINE, out)
        self.only_the_sign_in_check()

    def test_a_re_locked_sign_in_gets_the_email_line_not_already_set_up(self):
        self.answers[ds.AGENTS_LIST_PATH] = (403, {"error": "datastash_sync_needed",
                                                   "message": "This computer is not unlocked for datastash yet."})
        out = self.install_out()
        self.assertNotIn(ds.ALREADY_SET_UP_LINE, out)
        self.assertIn("dds sync you@email.com", out)  # the not-signed-in line (the email line)
        self.only_the_sign_in_check()

    def test_a_revoked_sign_in_gets_the_email_line_not_already_set_up(self):
        self.answers[ds.AGENTS_LIST_PATH] = (401, {"error": "unauthorized", "message": "Send the person's datastash login."})
        out = self.install_out()
        self.assertNotIn(ds.ALREADY_SET_UP_LINE, out)
        self.assertIn("dds sync you@email.com", out)  # the not-signed-in line (the email line)
        self.only_the_sign_in_check()


class NameAndPrivate(p2.Base):
    """Rule 3: dds name NEW (XLI-578 route) and dds private / dds public for this folder's own agent."""

    def test_dds_name_calls_the_name_route_signed_for_the_folder_agent(self):
        self.answers[ds.AGENT_NAME_PATH] = (200, {"agent_id": FA, "name": "research", "changed": True})
        self.typed_phrase("dds name research")
        sent = [c for c in self.calls if c[1] == ds.AGENT_NAME_PATH]
        self.assertEqual(len(sent), 1)
        _m, _p, key, body = sent[0]
        self.assertEqual(key, ACCESS)  # the bare login door
        self.assertEqual(body["name"], "research")
        self.check_sync_proof(body["typed_proof"], "agent_name:research", "dds name research")
        self.the_list_call_had_this_folder()
        self.assertIn('named \\"research\\" now', self.outcomes())
        self.assertNotIn(LOGIN_ANSWER, self.outcomes())
        self.agents = [{"agent_id": FA, "name": "research"}, {"agent_id": OTHER, "name": "api"}]
        self.assertEqual(ds.folder_agent_id(self.folder, {"sid": "s1", "proc": None}), FA)  # found by its new name

    def test_a_taken_name_says_the_servers_reason(self):
        self.answers[ds.AGENT_NAME_PATH] = (409, {"error": "agent_name_taken", "message": "Another agent in this account is "
                                                  'already named "api". Pick another name. Nothing was renamed.'})
        self.typed_phrase("dds name api")
        self.assertIn("Nothing was renamed.", self.outcomes())

    def test_dds_private_and_public_target_this_folders_own_agent_only(self):
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"kind": "private", "changed": ["web-app"], "line": "ok"})
        self.typed_phrase("dds private")
        self.check_note("private", [FA], "dds private")
        self.calls.clear()
        self.answers[ds.AGENTS_NOTE_PATH] = (200, {"kind": "public", "changed": ["web-app"], "line": "ok"})
        self.typed_phrase("dds public")
        self.check_note("public", [FA], "dds public")

    def test_after_a_rename_folder_a_acts_only_on_its_own_agent(self):
        # The review's case: folder A types dds name research; research is removed (datastash frees the name and A's next
        # call makes A a fresh agent); folder B's agent takes "research". dds name, private and public in A: A's own only.
        self.answers[ds.AGENT_NAME_PATH] = (200, {"agent_id": FA, "name": "research", "changed": True})
        self.typed_phrase("dds name research")
        self.assertEqual(len([c for c in self.calls if c[1] == ds.AGENT_NAME_PATH]), 1)
        fresh = "5d5d5d5d-1111-4222-8333-944445555666"
        self.agents = [{"agent_id": OTHER, "name": "research"}, {"agent_id": fresh, "name": "web-app"}]
        self.own = fresh  # datastash's answer for folder A's DDS-Folder; folder B's agent is OTHER
        self.answers[ds.AGENTS_LIST_PATH] = (200, {"list_id": p2.LIST_ID, "agents": [
            {"agent_id": OTHER, "name": "research", "visibility": "public"},
            {"agent_id": fresh, "name": "web-app", "visibility": "public"}]})
        for kind in ("private", "public"):
            self.calls.clear()
            self.answers[ds.AGENTS_NOTE_PATH] = (200, {"kind": kind, "changed": ["web-app"], "line": "ok"})
            self.typed_phrase(f"dds {kind}")
            self.check_note(kind, [fresh], f"dds {kind}", signer=fresh)
        self.calls.clear()
        self.answers[ds.AGENT_NAME_PATH] = (200, {"agent_id": fresh, "name": "notes", "changed": True})
        self.typed_phrase("dds name notes")
        sent = [c for c in self.calls if c[1] == ds.AGENT_NAME_PATH]
        self.assertEqual(len(sent), 1)
        self.check_sync_proof(sent[0][3]["typed_proof"], "agent_name:notes", "dds name notes", agent=fresh)

    def test_this_folders_own_agent_not_found_says_so_and_changes_nothing(self):
        self.own = None  # datastash names no agent of its own for this folder's call
        for typed in ("dds private", "dds public", "dds name research"):
            self.calls.clear()
            self.typed_phrase(typed)
            self.assertFalse([c for c in self.calls if c[1] in (ds.AGENTS_NOTE_PATH, ds.AGENT_NAME_PATH)], typed)
            self.assertIn("could not find this folder's own agent, so nothing was changed", self.outcomes())

    def test_a_keyed_agents_session_is_unchanged(self):
        saved = ds._own
        self.addCleanup(setattr, ds, "_own", saved)
        ds._own = lambda inp: {"slug": "web-app", "agent_id": FA, "name": "web-app"}
        self.typed_phrase("dds name research")
        self.assertFalse([c for c in self.calls if c[1] == ds.AGENT_NAME_PATH])


class DdsUpdateFolder(p1.FolderBase):
    """Rule 4: DDS update for a folder agent reads with the computer sign-in and DDS-Folder (x-live XLI-604)."""

    def reads(self):
        return [c for c in self.calls if c[1].startswith(ds.DDS_UPDATE_PATH)]

    def check_read(self, call):
        self.assertIsInstance(call[2], ds.ComputerCall)
        self.assertEqual(call[2].headers["DDS-Folder"], ds.folder_header_value(os.path.realpath(self.folder)))

    def test_typed_dds_update_reads_as_the_folder_agent(self):
        self.answers[ds.DDS_UPDATE_PATH] = (200, {"own": {"name": "web-app", "open": []}, "all": False})
        text = ds.dds_prompt_text({"cwd": self.folder, "session_id": SID})
        self.assertEqual(len(self.reads()), 1)
        self.check_read(self.reads()[0])
        self.assertNotIn("not connected on this computer yet", text)

    def test_the_6am_auto_read_is_the_folder_agents_too(self):
        self.answers[ds.DDS_UPDATE_PATH + "?post=auto"] = (200, {"own": {"name": "web-app", "open": []},
                                                                 "week": {"auto": False}})
        saved = os.environ.get("CLAUDE_PROJECT_DIR")
        os.environ["CLAUDE_PROJECT_DIR"] = self.folder
        self.addCleanup(lambda: os.environ.pop("CLAUDE_PROJECT_DIR") if saved is None else
                        os.environ.__setitem__("CLAUDE_PROJECT_DIR", saved))
        self.assertEqual(ds.cmd_dds_update(["--auto"]), 0)
        self.assertEqual([c[1] for c in self.reads()], [ds.DDS_UPDATE_PATH + "?post=auto"])
        self.check_read(self.reads()[0])


class DdsUpdateNoAgent(tob.OnboardBase):
    def test_no_folder_agent_and_no_key_the_existing_line(self):
        text = ds.dds_prompt_text({"cwd": self.folder, "session_id": SID})
        self.assertIn("not connected on this computer yet", text)
        self.assertFalse([c for c in self.calls if c[1].startswith(ds.DDS_UPDATE_PATH)])


E2E = os.path.join(HERE, "e2e-real.sh")


class E2eReal(unittest.TestCase):
    """Rules 5 and 6 (test scripts are code): the e2e cleanup and the key-file check."""

    def src(self):
        with open(E2E) as f:
            return f.read()

    def fn(self, name):
        m = re.search(r"^" + name + r"\(\) \{.*?^\}", self.src(), re.S | re.M)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_cleanup_types_dds_main_first_and_removes_its_own_folder_agent_last(self):
        body = self.fn("remove_on")
        self.assertIn('type_line "dds main"', body)
        self.assertLess(body.index('type_line "dds main"'), body.index('remove $n"'))
        self.assertIn("e2e-cleanup", body)

    def test_final_check_expects_zero_agents_left(self):
        body = self.fn("final_check")
        self.assertNotIn("allowed, exact labels only", body)
        self.assertIn("e2e-cleanup", body)

    def dry_walk(self, before, during, after, done):
        """XLI-579 fix 2: the real remove_on/cl_own/final_check/remove_said run in bash with the account list, the
        session and the screen stubbed: returns (typed removes, output)."""
        fns = "\n".join(self.fn(n) for n in ("removed_line", "remove_said", "remove_on", "cl_own", "final_check"))
        wait = re.search(r"^wait_until\(\) \{.*\}$", self.src(), re.M).group(0)
        stub = r'''
set -uo pipefail
RS=r1203; FOLDER="e2eapp-$RS"; CLEAN_DIR="e2e-cleanup-$RS"; WORK=/nonexistent; H_A=/h; declare -A CL_OWN=(); form=datastash
FAILS=0; TYPED=(); LIST="$BEFORE"
say() { echo "$*"; }; pass() { echo "PASS $*"; }; fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
trust_folder() { :; }; idle() { :; }; stop() { :; }; show_tail() { :; }
start() { LIST="$DURING"; }
type_line() { TYPED+=("$1"); [[ "$1" == "dds main" ]] && SCREEN="Your datastash main is ready." && return
  local n="${1#* remove }"; if [[ " $DONE " == *"|$n|"* ]]; then SCREEN="$SCREEN $n is removed from datastash."
  LIST="$(python3 -I -c 'import json,sys; print(json.dumps([x for x in json.loads(sys.argv[1]) if x != sys.argv[2]]))' "$LIST" "$n")"
  else SCREEN="$SCREEN Stop says: datastash: No agent is named $n on this computer. Nothing was removed."; fi; }
flat() { printf '%s' "$SCREEN"; }
account_names() { printf '%s\n' "$LIST"; }
on_account() { python3 -I -c 'import json,sys; sys.exit(0 if sys.argv[2] in json.loads(sys.argv[1]) else 1)' "$LIST" "$2"; }
run_names() { python3 -I -c 'import json,sys
for n in json.loads(sys.argv[1]):
    if n.split(" · ", 1)[0] in ("e2eapp-r1203", "keep-r1203") and n.endswith(sys.argv[2]): print(n)' "$LIST" "${2:-}"; }
''' + wait + "\n" + fns + '''
SECONDS=0; remove_on A Z ""; final_check A; echo "ELAPSED $SECONDS"
printf 'TYPED %s\n' "${TYPED[@]}"
'''
        env = dict(os.environ, BEFORE=json.dumps(before), DURING=json.dumps(during), DONE=" ".join("|%s|" % d for d in done))
        out = subprocess.run(["bash", "-c", stub], capture_output=True, text=True, env=env, timeout=60).stdout
        return [l[6:] for l in out.splitlines() if l.startswith("TYPED ")], out

    def test_cleanup_removes_only_this_runs_agents_and_its_own_cleanup_agent_last(self):
        old = ["e2e-cleanup", "e2e-cleanup · e2e-desktop-b", "e2e-cleanup · e2e-laptop-a · 04604d", "other-app"]
        mine = ["e2eapp-r1203 · e2e-laptop-a", "keep-r1203"]
        typed, out = self.dry_walk(old + mine, old + mine + ["e2e-cleanup-r1203 · e2e-laptop-a"],
                                   None, mine + ["e2e-cleanup-r1203 · e2e-laptop-a"])
        removes = [t.split(" remove ", 1)[1] for t in typed if " remove " in t]
        self.assertEqual(sorted(removes[:-1]), sorted(mine))
        self.assertEqual(removes[-1], "e2e-cleanup-r1203 · e2e-laptop-a")
        self.assertNotIn("FAIL", out)
        self.assertIn("info: 3 older cleanup agents", out)

    def test_a_not_found_remove_is_one_bounded_fail_then_final_check(self):
        mine = ["e2eapp-r1203 · e2e-laptop-a"]
        typed, out = self.dry_walk(mine, mine + ["e2e-cleanup-r1203 · e2e-laptop-a"], None, [])
        self.assertEqual(len([t for t in typed if " remove " in t]), 2)  # one try each
        self.assertLessEqual(int(re.search(r"ELAPSED (\d+)", out).group(1)), 10)  # not-found ends the wait at once
        self.assertIn("FAIL Z: this run's agents are still on the test account", out)
        self.assertIn("FAIL Z: this run's cleanup agents are still on the test account", out)


if __name__ == "__main__":
    unittest.main()
