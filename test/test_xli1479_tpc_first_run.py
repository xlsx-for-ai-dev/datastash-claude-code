#!/usr/bin/env python3
"""Offline tests for XLI-1479 (incident XLS-13791): time per card's first read of a transcript starts at its end.
Plugin 1.1.50 (XLI-1442) let folder agents on a shared sign-in start time per card; their first run read whole
transcripts from offset 0 and sent about 10k Burn rows of old work at once. Wanted:
- First run for a session (no saved offset for its transcript): the offset saved is the transcript's size now, and no
  Burn or Cards cost row is written for lines from before.
- A later run reads only from the saved offset: rows for the new lines only.
- The folder-agent path (the hook's est_who(wb=False), the background run's FolderCall) follows the same rule.
- An agent with a saved offset keeps reading from it (unchanged); a saved offset of 0 is a saved offset.
- A transcript missing at the session's first run gets offset 0 saved (the coordinator's ruling): a brand-new session is
  read from its start once its file appears.
- A subagent file that already had lines at the session's first run starts at its end too; a subagent file that
  appears after the first run is a new file and is read from its start.
No network, no key; the fakes of test/test_time_per_card.py and test/test_xli13334_signin_estimate.py. Every name and
value is made up.
Run: python3 -I test/test_xli1479_tpc_first_run.py"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_time_per_card as tpc  # noqa: E402
import test_xli13334_signin_estimate as t13334  # noqa: E402
from test_status import ds  # noqa: E402

OLD, NEW = "xli-9101a", "xli-9102a"  # branches: lines from before the first run, lines after it
OLD_CARD, NEW_CARD = "XLI-9101", "XLI-9102"


def write_old(path, n_edits=3):
    """A transcript that already holds work: a prompt and n_edits model turns with one Edit each."""
    log = tpc.Log(path, branch=OLD)
    log.prompt(0)
    for i in range(n_edits):
        log.turn(5 + 10 * i, [("Edit", {"file_path": f"/old{i}"})])
    return log


def write_new(path, m_edits=2, at=300):
    log = tpc.Log(path, branch=NEW)
    log.prompt(at)
    for i in range(m_edits):
        log.turn(at + 5 + 10 * i, [("Edit", {"file_path": f"/new{i}"})])
    return log


def saved_files(sid):
    return ds.read_json(ds._tpc_state_path(sid), {}).get("files") or {}


def burn_cards(burn):
    return sorted({k.split(" / ")[0] for k in burn})


class FirstRun(tpc.Base):
    def upserts(self, tab="Burn"):
        return [a for n, a in self.fake.calls if n == "ledger_rows_upsert" and a.get("tab") == tab]

    def test_first_run_sends_nothing_and_saves_the_end(self):
        write_old(self.main, n_edits=3)
        size = os.path.getsize(self.main)
        r = self.run_once()
        self.assertEqual(r["burn"], 0, "the first run sent Burn rows for lines from before it")
        self.assertEqual(r["cards"], 0)
        self.assertEqual(self.burn(), {})
        self.assertEqual(self.upserts("Burn"), [])
        self.assertEqual(self.upserts(ds._tpc_card_tab(tpc.WB)), [])
        self.assertEqual(saved_files(tpc.SID)[os.path.realpath(self.main)]["offset"], size)

    def test_second_run_sends_only_the_new_lines(self):
        write_old(self.main, n_edits=3)
        self.run_once()
        write_new(self.main, m_edits=2)
        r = self.run_once()
        self.assertEqual(burn_cards(self.burn()), [NEW_CARD], "rows for lines from before the first run were sent")
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)
        self.assertGreater(r["burn"], 0)
        self.assertNotIn(OLD_CARD, self.cards())
        self.assertEqual(saved_files(tpc.SID)[os.path.realpath(self.main)]["offset"], os.path.getsize(self.main))

    def test_a_saved_offset_keeps_reading_from_it(self):
        write_old(self.main, n_edits=3)
        saved = os.path.getsize(self.main)
        ds.write_private(ds._tpc_state_path(tpc.SID),
                         json.dumps({"files": {os.path.realpath(self.main): {"offset": saved}}}))
        write_new(self.main, m_edits=2)
        self.run_once()
        self.assertEqual(burn_cards(self.burn()), [NEW_CARD])
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)

    def test_a_saved_offset_of_zero_reads_from_the_start(self):
        """A session's own first run on its still-empty transcript saves offset 0: every later line is its own work."""
        ds.write_private(ds._tpc_state_path(tpc.SID),
                         json.dumps({"files": {os.path.realpath(self.main): {"offset": 0}}}))
        write_new(self.main, m_edits=2)
        self.run_once()
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)

    def test_an_empty_transcript_first_then_all_its_lines(self):
        tpc.Log(self.main)  # the file exists, empty, as at a session start
        self.assertEqual(self.run_once()["burn"], 0)
        write_new(self.main, m_edits=2)
        self.run_once()
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)

    def test_a_transcript_missing_at_the_first_run_saves_offset_zero(self):
        """Ruling (XLI-1479): a brand-new session whose transcript is not there yet at its first hook saves offset 0, so
        it is read from its start once the file appears; only a transcript already there starts at its end."""
        self.assertFalse(os.path.exists(self.main))
        self.assertEqual(self.run_once()["burn"], 0)
        self.assertEqual(saved_files(tpc.SID).get(os.path.realpath(self.main)), {"offset": 0},
                         "no offset 0 saved for a transcript missing at the first run")
        write_new(self.main, m_edits=2)
        self.run_once()
        self.assertEqual(burn_cards(self.burn()), [NEW_CARD])
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)

    def test_a_subagent_file_with_lines_at_the_first_run_starts_at_its_end(self):
        write_old(self.main, n_edits=1)
        sub = self.sub("s1", "build XLI-9103")
        sub.prompt(0)
        sub.turn(5, [("Edit", {"file_path": "/sub-old"})])
        r = self.run_once()
        self.assertEqual(r["burn"], 0)
        self.assertEqual(self.burn(), {})
        self.assertEqual(saved_files(tpc.SID)[os.path.realpath(sub.path)]["offset"], os.path.getsize(sub.path))

    def test_a_subagent_file_after_the_first_run_is_read_from_its_start(self):
        write_old(self.main, n_edits=1)
        self.run_once()
        sub = self.sub("s2", "build XLI-9104")
        sub.prompt(400)
        sub.turn(405, [("Edit", {"file_path": "/sub-new"})])
        self.run_once()
        self.assertIn("XLI-9104", burn_cards(self.burn()))


class AnyKeyFake(tpc.Fake):
    """test_time_per_card's fake datastash, taking the folder agent's sign-in call (a ComputerCall) as its key."""

    def __init__(self):
        super().__init__()
        self.keys = []

    def mcp_tool(self, key, name, args, timeout=60):
        self.keys.append(key)
        return super().mcp_tool(tpc.KEY, name, args, timeout)


class FolderFirstRun(t13334.SignIn):
    """The folder agent on the computer's one sign-in (XLI-1442 d3): the hook's est_who(wb=False), then the background
    run's FolderCall, with the real tpc_run."""
    SID2 = "7c1e2a90-1479-4f00-8a00-00000000a479"

    def setUp(self):
        super().setUp()
        self.dsfake = AnyKeyFake()
        self.addCleanup(setattr, ds, "mcp_tool", ds.mcp_tool)
        ds.mcp_tool = self.dsfake.mcp_tool
        self.addCleanup(setattr, ds.CiClient, "sleep", ds.CiClient.__dict__["sleep"])
        ds.CiClient.sleep = staticmethod(lambda s: None)
        ds.ensure_dirs()
        for n in os.listdir(ds.STATE):
            if n.startswith("tpc-"):
                os.unlink(os.path.join(ds.STATE, n))
        ds._tpc_update(lambda s: s["projects"].__setitem__(self.folder, {"on": True, "at": int(time.time())}))
        self.tp = self.transcript(self.SID2)
        self.addCleanup(lambda: os.path.exists(self.tp) and os.unlink(self.tp))

    def hook_then_run(self, event="SessionEnd"):
        ds.hook_input = lambda: {"session_id": self.SID2, "transcript_path": self.tp, "hook_event_name": event,
                                 "cwd": self.folder}
        n = len(self.spawned)
        rc, _out, err = self.run_cmd(ds.cmd_time_per_card, ["hook"])
        self.assertEqual(rc, 0, err)
        runs = [a for a in self.spawned[n:] if a[2:4] == ["time-per-card", "run"]]
        self.assertEqual(len(runs), 1, "the hook starts one run for the folder agent")
        self.assertEqual(ds._tpc_bg(runs[0][4:8]), 0)
        with open(ds.log_path(self.agent["slug"])) as f:
            return [x for x in f.read().splitlines() if "time per card" in x][-1]

    def burn(self):
        return self.dsfake.tabs.get("Burn", {})

    def test_folder_agent_first_run_sends_nothing_then_only_new_lines(self):
        write_old(self.tp, n_edits=3)
        size = os.path.getsize(self.tp)
        line = self.hook_then_run()
        self.assertIn("time per card: sent 0 Burn", line)
        self.assertEqual(self.burn(), {}, "the folder agent's first run sent rows for lines from before it")
        self.assertEqual(saved_files(self.SID2)[os.path.realpath(self.tp)]["offset"], size)
        write_new(self.tp, m_edits=2)
        self.hook_then_run()
        self.assertEqual(burn_cards(self.burn()), [NEW_CARD])
        self.assertEqual(sum(row.get("calls") or 0 for row in self.burn().values()), 2)
        self.assertTrue(self.dsfake.keys and all(isinstance(k, ds.ComputerCall) for k in self.dsfake.keys))


for _n in [n for n in dir(t13334.SignIn) if n.startswith("test_")]:
    setattr(FolderFirstRun, _n, None)  # only this file's test runs here, not SignIn's own


if __name__ == "__main__":
    unittest.main()
