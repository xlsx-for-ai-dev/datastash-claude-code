#!/usr/bin/env python3
"""XLI-1284 plugin hotfix: a bare yes approves every step this session has waiting, with no reply-quote check.
F1 (the summary-in-the-reply check is gone), F2 (every held code, one proof per code from the one typed prompt), C1 (a
pasted or Remote Control user turn counts; AI text, tool results, notifications, inbox, teammate and loop prompts never),
F5 (no site text, no "yes CODE" instruction). Each test starts with a seam assertion, so the base is red by assertion.
Run: python3 -m pytest -q test/test_xli1284_hotfix.py"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from plugin_source import plugin_source  # noqa: E402
from test_status import ds  # noqa: E402
import test_xli1131_held_yes as t  # noqa: E402

CODES = ["7464d3", "9a2e5c", "1b50bf", "2ad09c"]
NAMES = ["EPM", "MS", "ZS", "Magpie"]
REPLY = "Type yes here to allow EPM to share the four workbooks: EPM, MS, ZS, Magpie."  # no step summary word for word


def seam():
    return callable(getattr(ds, "find_user_turn", None))


def hold_four(tmp_path):
    for c, n in zip(CODES, NAMES):
        assert ds.held_note_from_answer(t.post_inp(text=t.held_answer(code=c, summary=f"Share {n} - All Work.")),
                                        state_dir=str(tmp_path))


def entry(tmp_path, prompt="yes"):
    return t.typed_entry(tmp_path, prompt)


def data_codes():
    return {"codes": list(CODES)}


def rec(prompt="yes"):
    r = t.rec_for(prompt, code=CODES[0])
    r["data"] = data_codes()
    return r


def test_f1_f2_one_bare_yes_signs_and_posts_every_held_code(tmp_path):
    assert seam(), "XLI-1284 hotfix: find_user_turn missing"
    hold_four(tmp_path)
    f = t.Fakes()
    lines = ds.send_held_yes(rec(), entry(tmp_path), sign=f.sign, http_post=f.post, login=(t.KEY, t.GRANT),
                             state_dir=str(tmp_path))
    assert [s[4] for s in f.of("sign")] == ["held_yes:" + c for c in CODES], "one proof per code"
    assert all(s[5] == t.PID and s[6] == "yes" for s in f.of("sign")), "all from the one typed prompt"
    assert [p[2]["code"] for p in f.of("post")] == CODES
    assert len(lines) == 4 and all(l.startswith("approved") for l in lines)


def test_f2_the_hook_hands_every_waiting_code_to_the_check(tmp_path, monkeypatch):
    assert seam()
    hold_four(tmp_path)
    seen = t.Seen(monkeypatch)
    for word in ("yes", "y", "OK", " ok "):
        seen.checks.clear()
        assert isinstance(t.hook(word, tmp_path, tmp_path), str)
        assert seen.checks == [("held_yes", word, data_codes())], word
    for word in ("y y", "ok then", "yes but wait"):
        assert t.hook(word, tmp_path, tmp_path) is None, word


def test_f2_partial_answers_show_one_line_per_step(tmp_path):
    assert seam()
    hold_four(tmp_path)
    answers = iter([(200, {"summary": "Share EPM - All Work."})] * 3 + [(403, {"message": "That one is not allowed."})])
    f = t.Fakes()
    f.post = lambda path, obj: (f.calls.append(("post", path, obj)), next(answers))[1]
    lines = ds.send_held_yes(rec(), entry(tmp_path), sign=f.sign, http_post=f.post, login=(t.KEY, t.GRANT),
                             state_dir=str(tmp_path))
    assert len(lines) == 4 and lines[3] == "That one is not allowed." and len(f.of("post")) == 4
    assert all(l.startswith("approved") for l in lines[:3])


def test_c1_pasted_and_remote_turns_count_other_sources_do_not(tmp_path):
    assert seam()
    import uuid
    def put(**extra):
        e = {"type": "user", "promptId": t.PID, "message": {"role": "user", "content": "yes"}, "origin": {"kind": "human"},
             "promptSource": "typed", "uuid": str(uuid.uuid4()), "timestamp": t.TYPED_TS}
        e.update(extra)
        p = tmp_path / "x.jsonl"
        p.write_text(json.dumps(e) + "\n")
        return ds.find_user_turn(str(p), t.PID, "yes")
    for extra in ({}, {"textNotTyped": True}, {"fromAnotherSession": True}, {"fromConnector": True},
                  {"promptSource": "remote"}, {"promptSource": "queued"}):
        assert isinstance(put(**extra), tuple), extra
    for extra in ({"origin": {"kind": "system"}}, {"origin": {"kind": "peer"}}, {"origin": None}, {"promptSource": "loop"},
                  {"promptSource": "scheduled"}, {"isMeta": True}, {"type": "assistant"}, {"hostsOwnTurn": True},
                  {"message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "yes"}]}}):
        assert put(**extra) is None, extra


def test_f5_no_site_text_and_no_yes_code_instruction():
    assert seam()
    for name in ("HELD_LINE", "CLEAR_HELD_LINE", "ANSWER_HELD_LINE", "ANSWER_HELD_NOLINK"):
        v = getattr(ds, name)
        for bad in ("site", "http", "{url}", "10 minutes", "Allow"):
            assert bad not in v, (name, bad)
    assert ds.HELD_LINE.format(summary="X.").endswith("Type yes.")
    src = plugin_source()
    for gone in ("HELD_TYPE_CODE_LINE", "_held_shown", "type yes {code}"):
        assert gone not in src, gone


def _queued(tmp_path, origin, at, source="queued", new_pid="pid-queued9"):
    """A task-notification turn runs (the hook's prompt id); the person's yes is written under a NEW prompt id."""
    import uuid
    run = {"type": "user", "promptId": t.PID, "message": {"role": "user", "content": "task done"},
           "origin": {"kind": "task-notification"}, "promptSource": "queued", "uuid": str(uuid.uuid4()), "timestamp": t.TYPED_TS}
    yes = {"type": "user", "promptId": new_pid, "message": {"role": "user", "content": "yes"}, "origin": origin,
           "promptSource": source, "uuid": str(uuid.uuid4()), "timestamp": t.TYPED_TS}
    p = tmp_path / "q.jsonl"
    p.write_text(json.dumps(run) + "\n" + json.dumps(yes) + "\n")
    return str(p)


def test_b1_a_queued_yes_under_a_new_prompt_id_counts_only_from_a_human(tmp_path):
    assert seam()
    at = ds._when(t.TYPED_TS)
    got = ds.find_user_turn(_queued(tmp_path, {"kind": "human"}, at), t.PID, "yes", at=at + 2)
    assert isinstance(got, tuple) and got[0]["promptId"] == "pid-queued9"
    for origin in ({"kind": "task-notification"}, {"kind": "peer"}, {"kind": "system"}, None):
        assert ds.find_user_turn(_queued(tmp_path, origin, at), t.PID, "yes", at=at + 2) is None, origin
    assert ds.find_user_turn(_queued(tmp_path, {"kind": "human"}, at), t.PID, "yes", at=at + 60) is None, "too late"
    assert ds.find_user_turn(_queued(tmp_path, {"kind": "human"}, at), t.PID, "yes") is None, "no hook time"
    assert ds.find_user_turn(_queued(tmp_path, {"kind": "human"}, at, source="typed"), t.PID, "yes", at=at) is None


def test_b1_a_queued_yes_signs_and_posts_once(tmp_path):
    assert seam()
    hold_four(tmp_path)
    at = ds._when(t.TYPED_TS)
    got = ds.find_user_turn(_queued(tmp_path, {"kind": "human"}, at), t.PID, "yes", at=at)
    f = t.Fakes()
    lines = ds.send_held_yes(rec(), got[0], sign=f.sign, http_post=f.post, login=(t.KEY, t.GRANT), state_dir=str(tmp_path))
    assert len(f.of("post")) == 4 and len(lines) == 4


def test_n3_only_codes_the_server_can_still_hold_are_sent(tmp_path, monkeypatch):
    assert seam()
    hold_four(tmp_path)
    p = os.path.join(str(tmp_path), f"held-{t.SID}.json")
    d = json.load(open(p))
    for c in CODES[:2]:
        d["codes"][c]["at"] -= 700
    json.dump(d, open(p, "w"))
    seen = t.Seen(monkeypatch)
    assert isinstance(t.hook("yes", tmp_path, tmp_path), str)
    assert seen.checks[0][2] == {"codes": CODES[2:]}


def test_typed_yes_ignores_trailing_punctuation_and_quotes():
    """a bare yes in any of its forms, with trailing . or ! or quotes, counts; anything longer does not"""
    forms = ("yes", "y", "ok", "okay", "yep", "yeah", "yup", "sure", "yes please", "go ahead", "do it", "approved",
             "approve")
    for f in forms:
        for tail in ("", ".", "!", "!!", ",", ";", ":", " ."):
            assert ds.held_yes_kind(f + tail) == ("held_yes", None), repr(f + tail)
            assert ds.held_yes_kind(f.upper() + tail) == ("held_yes", None), repr(f.upper() + tail)
    assert ds.held_yes_kind('"yes."') == ("held_yes", None)
    assert ds.held_yes_kind("yes.") == ("held_yes", None)
    assert ds.held_yes_kind("yes 3fa9c1.") == ("held_yes", "3fa9c1")
    assert ds.held_yes_kind("Yes 3FA9C1!") == ("held_yes", "3fa9c1")
    for text in ("no", "no.", "yes but wait", "not yes", "yes, but not now.", "yes 3fa9c.", "yes 3fa9c1a!",
                 "yes it is fine to go ahead", "ok yes", "please do it now", ".", "!", "", "yes\nyes"):
        assert ds.held_yes_kind(text) is None, repr(text)
