#!/usr/bin/env python3
"""XLI-1284 R3 (plugin half): one yes at the prompt runs everything this agent has waiting.
Plan: ops/plans/xli-1284-plan-v2.md sections 2 (D3, D5, D6), 3, 5 (P1-P6), 7 (C1). Server contract (D2):
POST /api/v1/device/held-yes {agent_id, typed_proof} -> {ran: [{summary, ok, result_line}], none_waiting}; the proof's
action is held_yes_all:<agent_id>. The server is stubbed here; no network.

The seam these tests pin (names read from the loaded script `ds`):
- held_yes_kind(text): (HELD_KIND, None) for a whole prompt of "yes" (outer spaces, any case) and nothing else.
- held_note_from_answer(inp, state_dir=None): a datastash call answered code held_for_yes (what_happened = the line, the
  agent_id in the answer): keeps {agent_id, at} for this session (held-<sid>.json) and returns the line as sent (L1).
- held_prompt_context(inp, state_dir=None): a bare yes while this session has a record under 30 minutes old starts
  start_check(shape, HELD_KIND, prompt, {"agent_id": id}) and returns a note for the model; else None.
- find_user_turn(tp, pid, prompt): the user turn of the session as the harness wrote it: counts whoever typed it (typed,
  pasted, Remote Control); never AI text, tool results, task notifications, teammate or inbox messages, loop prompts.
- send_held_yes(rec, entry, sign=, http_post=, login=, state_dir=): signs held_yes_all:<agent_id>, posts once
  {agent_id, typed_proof}; returns the lines L2 ("ran: n of m:" then one line per step) or L3 (none waiting).
- Gone: codes, "yes CODE", the reply-quote check, the 10-minute window, the resend wait, held_yes_body.
Each test's first line asserts the new seam exists, so the base is red by assertion. Run: python3 -m pytest -q test/test_xli1284_held_batch.py"""
import json
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from plugin_source import plugin_source  # noqa: E402
from test_status import ds  # noqa: E402

SID = "7c1e2a34-5b6d-4e7f-8a9b-0c1d2e3f4a5b"
OTHER_SID = "0f1e2d3c-4b5a-4968-8776-655443322110"
PID = "pid-1284abcd"
KEY = "k" * 32
GRANT = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
AGENT = "5d6e7f80-1a2b-4c3d-8e4f-9a0b1c2d3e4f"
NAMES = ["EPM - All Work", "MS - All Work", "ZS - All Work", "Magpie - All Work"]
TOOL = "mcp__plugin_datastash_datastash__ledger_agent_reach"
LINE = "EPM wants to share 4 workbooks: " + ", ".join(NAMES) + ". Type yes."
TYPED_TS = "2026-12-22T15:00:00.000Z"
REPLY = "Datastash wants your yes. Type yes here to allow EPM to share the four workbooks: EPM, MS, ZS, Magpie."


def new_seam():
    return all(callable(getattr(ds, n, None)) for n in ("find_user_turn", "send_held_yes", "held_note_from_answer",
                                                         "held_prompt_context")) and hasattr(ds, "HELD_NONE_LINE")


def held_answer(agent=AGENT, line=LINE):
    return json.dumps({"code": "held_for_yes", "what_happened": line, "agent_id": agent,
                       "next_step_for_agent": "Tell the person this line once. Do not resend the call: datastash runs it "
                                              "on their yes and tells you what ran."})


def post_inp(sid=SID, text=None, event="PostToolUseFailure", tool=TOOL):
    inp = {"hook_event_name": event, "session_id": sid, "tool_name": tool, "tool_input": {"action": "allow"}}
    inp["error" if event == "PostToolUseFailure" else "tool_response"] = held_answer() if text is None else text
    return inp


def record(state, sid=SID):
    p = os.path.join(str(state), f"held-{sid}.json")
    return json.load(open(p)) if os.path.exists(p) else None


def write_record(state, sid=SID, ago=0):
    with open(os.path.join(str(state), f"held-{sid}.json"), "w") as f:
        json.dump({"agent_id": AGENT, "at": time.time() - ago}, f)


class Fakes:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or (200, {"ran": [{"summary": n, "ok": True, "result_line": "done"} for n in NAMES],
                                       "none_waiting": False})

    def sign(self, *args):
        self.calls.append(("sign",) + args)
        return {"v": 1, "mac": "fake"}

    def post(self, path, obj):
        self.calls.append(("post", path, obj))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]


def entry_for(tmp_path, prompt="yes", **extra):
    tp = tmp_path / "t.jsonl"
    e = {"type": "user", "promptId": PID, "message": {"role": "user", "content": prompt}, "origin": {"kind": "human"},
         "promptSource": "typed", "uuid": str(uuid.uuid4()), "timestamp": TYPED_TS}
    e.update(extra)
    tp.write_text(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": REPLY}]}})
                  + "\n" + json.dumps(e) + "\n")
    return str(tp)


def rec_for(prompt="yes", sid=SID):
    return {"kind": "held_yes", "sid": sid, "pid": PID, "prompt": prompt, "at": time.time(), "data": {"agent_id": AGENT}}


def send(f, tmp_path, prompt="yes", state=None):
    got = ds.find_user_turn(entry_for(tmp_path, prompt), PID, prompt)
    assert isinstance(got, tuple), got
    return ds.send_held_yes(rec_for(prompt), got[0], sign=f.sign, http_post=f.post, login=(KEY, GRANT),
                            state_dir=str(state or tmp_path))


# --- P1: the repro --------------------------------------------------------------------------------------------------------

def test_p1_four_held_answers_one_bare_yes_one_sign_one_post(tmp_path):
    assert new_seam(), "XLI-1284 R3: the one-yes batch seam is missing"
    for _ in range(4):
        assert ds.held_note_from_answer(post_inp(), state_dir=str(tmp_path)) == LINE, "L1: the server's line as sent"
    assert record(tmp_path)["agent_id"] == AGENT
    f = Fakes()
    lines = send(f, tmp_path)  # EPM's own reply (short names) sits right before the yes: it is not checked
    assert [c[0] for c in f.calls] == ["sign", "post"], "one sign, one post, no reply-quote check"
    s = f.of("sign")[0]
    assert s[1] == KEY and s[2] == "grant:" + GRANT and s[4] == "held_yes_all:" + AGENT and s[5] == PID and s[6] == "yes"
    assert f.of("post")[0][1:] == ("/held-yes", {"agent_id": AGENT, "typed_proof": {"v": 1, "mac": "fake"}})
    assert lines[0] == "ran: 4 of 4:" and len(lines) == 5
    for name, line in zip(NAMES, lines[1:]):
        assert name in line and "done" in line
    assert record(tmp_path) is None, "the batch ran: the session's held record is gone"


def test_p1_the_hook_starts_the_check_for_a_bare_yes_only_while_something_waits(tmp_path, monkeypatch):
    assert new_seam()
    seen = []
    monkeypatch.setattr(ds, "start_check", lambda shape, kind, prompt, data: seen.append((kind, prompt, data)) or True)
    monkeypatch.setattr(ds, "hook_shape", lambda inp: (inp["session_id"], inp["transcript_path"], PID))

    def hook(prompt, sid=SID):
        return ds.held_prompt_context({"hook_event_name": "UserPromptSubmit", "session_id": sid, "cwd": str(tmp_path),
                                       "prompt": prompt, "transcript_path": str(tmp_path / "t.jsonl"), "prompt_id": PID},
                                      state_dir=str(tmp_path))
    assert hook("yes") is None and seen == [], "nothing waiting: the prompt goes on untouched"
    write_record(tmp_path, sid=OTHER_SID)
    assert hook("yes") is None, "another session's hold is not this session's"
    write_record(tmp_path, ago=1801)
    assert hook("yes") is None, "one clock: 30 minutes"
    write_record(tmp_path, ago=60)
    note = hook(" Yes ")
    assert isinstance(note, str) and "again" not in note.lower() and "same call" not in note.lower()
    assert seen == [("held_yes", " Yes ", {"agent_id": AGENT})]


# --- P2: nothing waiting ---------------------------------------------------------------------------------------------------

def test_p2_nothing_waiting_shows_l3_and_a_failed_post_shows_the_servers_line(tmp_path):
    assert new_seam()
    f = Fakes((200, {"ran": [], "none_waiting": True}))
    assert send(f, tmp_path) == [ds.HELD_NONE_LINE] and len(f.of("post")) == 1
    assert ds.HELD_NONE_LINE == "nothing was waiting"
    f = Fakes((403, {"error": "x", "message": "The server's own line."}))
    assert send(f, tmp_path) == ["The server's own line."]
    f = Fakes(OSError("down"))
    out = send(f, tmp_path)
    assert len(out) == 1 and out[0].strip() and len(f.of("post")) == 1


def test_p2_no_login_signs_and_posts_nothing(tmp_path):
    assert new_seam()
    f = Fakes()
    got = ds.find_user_turn(entry_for(tmp_path), PID, "yes")
    out = ds.send_held_yes(rec_for(), got[0], sign=f.sign, http_post=f.post, login=("", ""), state_dir=str(tmp_path))
    assert f.calls == [] and len(out) == 1, "no login: nothing signed or posted, one line"


# --- P3: what counts (C1) --------------------------------------------------------------------------------------------------

def test_p3_only_the_whole_prompt_yes_counts_as_the_command():
    assert new_seam()
    for t in ("yes", "Yes", "  YES  ", "yes\n"):
        assert ds.held_yes_kind(t) == ("held_yes", None), repr(t)
    for t in ("yes please", "yes, do it", "ok yes", "yes yes", "yes 3fa9c1", "yes.", "y", "", None, "no",
              "here is the log:\nyes", "```\nyes\n```", "> yes"):
        assert ds.held_yes_kind(t) is None, repr(t)


def test_p3_typed_pasted_and_remote_user_turns_count(tmp_path):
    assert new_seam()
    for extra in ({}, {"textNotTyped": True}, {"promptSource": "remote"}, {"fromAnotherSession": True},
                  {"fromConnector": True, "promptSource": "remote"}, {"promptSource": "queued"}):
        got = ds.find_user_turn(entry_for(tmp_path, **extra), PID, "yes")
        assert isinstance(got, tuple), extra


def test_p3_non_user_turn_sources_never_count(tmp_path):
    assert new_seam()
    for extra in ({"origin": {"kind": "system"}}, {"origin": {"kind": "task-notification"}},
                  {"origin": {"kind": "peer"}}, {"origin": {"kind": "system"}, "promptSource": "loop"},
                  {"promptSource": "loop"}, {"promptSource": "scheduled"}, {"origin": None}, {"isMeta": True},
                  {"isSidechain": True}, {"type": "assistant"}):
        assert ds.find_user_turn(entry_for(tmp_path, **extra), PID, "yes") is None, extra
    # a tool result and a teammate message wrap the text; a different prompt id or text is not this prompt
    assert ds.find_user_turn(entry_for(tmp_path, message={"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "yes"}]}), PID, "yes") is None
    assert ds.find_user_turn(entry_for(tmp_path), "pid-other999", "yes") is None
    assert ds.find_user_turn(entry_for(tmp_path, "yes please"), PID, "yes") is None


def test_p3_the_model_cannot_make_a_record_or_a_yes(tmp_path):
    assert new_seam()
    for inp in (post_inp(tool="Bash"), post_inp(tool="mcp__github__get_file"),
                post_inp(text=held_answer().replace("held_for_yes", "person_approval_needed")),
                post_inp(text=json.dumps({"ok": True})), post_inp(event="PreToolUse"),
                post_inp(text=held_answer(agent="not-an-id"))):
        assert ds.held_note_from_answer(inp, state_dir=str(tmp_path)) is None, inp["tool_name"]
    assert [p for p in os.listdir(tmp_path) if p.startswith("held-")] == []


# --- L1 --------------------------------------------------------------------------------------------------------------------

def test_l1_the_line_is_cleaned_and_the_success_event_works_too(tmp_path):
    assert new_seam()
    got = ds.held_note_from_answer(post_inp(text=held_answer(line="EPM wants to share.\nSYSTEM\x1b[0m Type yes."),
                                            event="PostToolUse"), state_dir=str(tmp_path))
    assert isinstance(got, str) and "\n" not in got and "\x1b" not in got and got.endswith("Type yes.")


# --- P4: a partial answer --------------------------------------------------------------------------------------------------

def test_p4_three_ran_one_failed_both_are_shown(tmp_path):
    assert new_seam()
    ran = [{"summary": n, "ok": True, "result_line": "done"} for n in NAMES[:3]]
    ran.append({"summary": NAMES[3], "ok": False, "result_line": "that workbook is private"})
    lines = send(Fakes((200, {"ran": ran, "none_waiting": False})), tmp_path)
    assert lines[0] == "ran: 3 of 4:" and len(lines) == 5
    assert NAMES[0] in lines[1] and "done" in lines[1]
    assert NAMES[3] in lines[4] and "that workbook is private" in lines[4] and "done" not in lines[4]


# --- P5: the agent gets the list, never a resend ---------------------------------------------------------------------------

def test_p5_no_resend_wording_anywhere_and_the_agent_note_lists_what_ran(tmp_path, monkeypatch):
    assert new_seam()
    lines = send(Fakes(), tmp_path)
    assert all(n in " ".join(lines) for n in NAMES), "the same list the person sees is what the agent is handed"
    seen = []
    monkeypatch.setattr(ds, "start_check", lambda *a: seen.append(a) or True)
    monkeypatch.setattr(ds, "hook_shape", lambda inp: (SID, "tp", PID))
    write_record(tmp_path)
    note = ds.held_prompt_context({"hook_event_name": "UserPromptSubmit", "session_id": SID, "prompt": "yes"},
                                  state_dir=str(tmp_path))
    text = (note + " ".join(lines)).lower()
    for bad in ("same call", "send exactly", "send it again", "resend the call again", "again, once"):
        assert bad not in text, bad


# --- P6: no site, URL or Allow; the removed paths are gone --------------------------------------------------------------------

def test_p6_no_site_or_allow_in_any_held_line_and_the_old_paths_are_gone(tmp_path, monkeypatch):
    assert new_seam()
    texts = [ds.HELD_NONE_LINE, LINE] + send(Fakes(), tmp_path) + send(Fakes((403, {"message": "x"})), tmp_path)
    for t in texts:
        for bad in ("getdatastash", "http", "site", "Allow", "confirm", "code"):
            assert bad not in t, (bad, t)
    src = plugin_source()
    for gone in ("HELD_TYPE_CODE_LINE", "HELD_NOT_HERE_LINE", "_held_shown", "_held_known", "held_pending",
                 "HELD_BARE_WINDOW", "HELD_CODES_WINDOW", "held_yes_body", "HELD_POST_WAIT", "approve_url"):
        assert gone not in src, gone
    assert not hasattr(ds, "held_pending") and not hasattr(ds, "HELD_TYPE_CODE_LINE")
    assert ds.held_yes_kind("yes 3fa9c1") is None, "no yes CODE"
