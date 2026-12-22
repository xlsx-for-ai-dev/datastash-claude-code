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
                             state_dir=str(tmp_path), said=[REPLY])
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
    for word in ("yes please", "okay", "yeah", "y y", "ok then"):
        assert t.hook(word, tmp_path, tmp_path) is None, word


def test_f2_partial_answers_show_one_line_per_step(tmp_path):
    assert seam()
    hold_four(tmp_path)
    answers = iter([(200, {"summary": "Share EPM - All Work."})] * 3 + [(403, {"message": "That one is not allowed."})])
    f = t.Fakes()
    f.post = lambda path, obj: (f.calls.append(("post", path, obj)), next(answers))[1]
    lines = ds.send_held_yes(rec(), entry(tmp_path), sign=f.sign, http_post=f.post, login=(t.KEY, t.GRANT),
                             state_dir=str(tmp_path), said=[])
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
