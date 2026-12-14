#!/usr/bin/env python3
"""XLI-536 P1: the plugin receiver and safe save for a file an agent sends to the person's own computer.
Plan: ops/plans/xli-536-plan-v3.md section 2.6, T3-T5, card P1; review 3 L3.

The seam these tests pin (the builder writes plugins/datastash/scripts/parts/comp_g_5.py, component G; the part runs in
the main script's globals, so the names are read from the loaded script `ds`, as test_xli932_host.py does):
- clean_basename(name) -> the cleaned base name, or None when nothing safe is left. It cuts any / or \\ path to its last
  piece and applies the plan's cleaning rules (no control chars, no leading . or ~, no .., trailing dots/spaces, max 120).
- save_delivered_file(home, name, body) -> {"result": R, "saved_name": S, "line": L}. The folder is HOME/Desktop/datastash.
  R is "saved", "refused_type" (extension not on the allow-list; S is None; L is the person line L6, DRAFT text, so tests
  only look for the file name and "Not saved") or "failed" (S is None; the folder is a symlink, or there is no Desktop).
  A same name becomes "name (2).ext". Nothing is printed.
- acquire_files_lock(state_dir) -> an open handle holding flock LOCK_EX|LOCK_NB on state_dir/files-receiver.lock
  (O_NOFOLLOW), or None when another holder has it. handle.close() releases.
- poll_once(http_get, state_dir, home=None, http_post=None) -> the seconds to wait before the next poll.
  http_get(path) -> (status, parsed_json_or_bytes); http_post(path, obj) -> (status, obj). It GETs "/files?wait=60".
  200 {"deliveries": [{"id": ID, "name": NAME}, ...]} (or {"deliveries": []}): writes files-state.json {"served": true},
  for each delivery GETs "/files/<ID>" (200, bytes), saves it under home, posts "/files/<ID>/receipt"
  {"result": R}. 404 or 403 (on ANY poll, not only the first; review L3): files-state.json {"served": false} and returns
  ds.BACKOFF_MAX.
- start_files_receiver(live) is the G door (called from _listen_loop beside start_outbox_sender).
Each test's first line asserts the part is loaded, so base is red by assertion, never by error. No network."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
from test_status import ds  # noqa: E402

NAMES = ("start_files_receiver", "save_delivered_file", "clean_basename", "poll_once", "acquire_files_lock")


def part():
    """The loaded comp_g_5 pieces as one object, or None while the part does not exist."""
    if not all(callable(getattr(ds, n, None)) for n in NAMES):
        return None
    return ds


def dest(home):
    return os.path.join(str(home), "Desktop", "datastash")


def make_home(tmp_path, desktop=True):
    home = tmp_path / "home"
    home.mkdir()
    if desktop:
        (home / "Desktop").mkdir()
    return home


def listing(home):
    d = dest(home)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_file_arrives_in_desktop_datastash_folder_with_no_model_turn(tmp_path, capsys):
    """the file arrives in the Desktop datastash folder with no model turn"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    state = tmp_path / "state"
    state.mkdir()
    posts = []

    def http_get(path):
        if path.startswith("/files?"):
            return 200, {"deliveries": [{"id": "d1", "name": "report.xlsx"}]}
        assert path == "/files/d1"
        return 200, b"PK-bytes"

    def http_post(path, obj):
        posts.append((path, obj))
        return 200, {}

    mod.poll_once(http_get, str(state), home=str(home), http_post=http_post)
    assert listing(home) == ["report.xlsx"]
    with open(os.path.join(dest(home), "report.xlsx"), "rb") as f:
        assert f.read() == b"PK-bytes"
    assert oct(os.stat(os.path.join(dest(home), "report.xlsx")).st_mode & 0o777) == "0o644"
    assert posts and posts[0][0] == "/files/d1/receipt" and posts[0][1].get("result") == "saved"
    out = capsys.readouterr()
    assert out.out == "" and out.err == "", "a delivery prints nothing: no wake, no model turn"
    with open(state / "files-state.json") as f:
        assert json.load(f)["served"] is True


def test_same_name_file_is_not_overwritten(tmp_path):
    """a same-name file is not overwritten"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    a = mod.save_delivered_file(str(home), "data.csv", b"first")
    b = mod.save_delivered_file(str(home), "data.csv", b"second")
    assert a["saved_name"] == "data.csv" and b["saved_name"] == "data (2).csv"
    assert listing(home) == ["data (2).csv", "data.csv"]
    with open(os.path.join(dest(home), "data.csv"), "rb") as f:
        assert f.read() == b"first"
    with open(os.path.join(dest(home), "data (2).csv"), "rb") as f:
        assert f.read() == b"second"


def test_refused_file_type_gets_the_fixed_line_and_is_not_saved(tmp_path):
    """a refused file type gets the fixed line and is not saved"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    r = mod.save_delivered_file(str(home), "setup.exe", b"MZ")
    assert r["result"] == "refused_type" and r["saved_name"] is None
    assert "setup.exe" in r["line"] and "Not saved" in r["line"]
    assert listing(home) == []


def test_upper_case_extension_saved_and_double_extension_refused(tmp_path):
    """an upper-case extension is saved and a double extension is refused"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    ok = mod.save_delivered_file(str(home), "REPORT.XLSX", b"x")
    assert ok["result"] == "saved" and ok["saved_name"] == "REPORT.XLSX"
    bad = mod.save_delivered_file(str(home), "a.xlsx.exe", b"x")
    assert bad["result"] == "refused_type" and bad["saved_name"] is None
    assert listing(home) == ["REPORT.XLSX"]


def test_symlinked_datastash_folder_gets_nothing(tmp_path):
    """a symlinked datastash folder gets nothing"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(str(elsewhere), dest(home))
    r = mod.save_delivered_file(str(home), "a.txt", b"x")
    assert r["result"] == "failed" and r["saved_name"] is None
    assert os.listdir(str(elsewhere)) == []


def test_symlink_at_the_target_name_is_not_followed(tmp_path):
    """a symlink at the target name is not followed"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    home = make_home(tmp_path)
    os.makedirs(dest(home))
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    os.symlink(str(victim), os.path.join(dest(home), "a.txt"))
    r = mod.save_delivered_file(str(home), "a.txt", b"new")
    assert victim.read_text() == "keep"
    assert r["result"] == "saved" and r["saved_name"] == "a (2).txt"
    assert os.path.islink(os.path.join(dest(home), "a.txt"))


def test_name_with_a_path_is_cut_to_its_base_name(tmp_path):
    """a name with a path is cut to its base name"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    assert mod.clean_basename("../../etc/notes.txt") == "notes.txt"
    assert mod.clean_basename("C:\\temp\\sheet.csv") == "sheet.csv"
    home = make_home(tmp_path)
    r = mod.save_delivered_file(str(home), "../../escape.txt", b"x")
    assert r["saved_name"] == "escape.txt"
    assert listing(home) == ["escape.txt"]
    assert not os.path.exists(str(tmp_path / "escape.txt"))


def test_one_receiver_per_computer(tmp_path):
    """one receiver per computer"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    state = tmp_path / "state"
    state.mkdir()
    first = mod.acquire_files_lock(str(state))
    assert first is not None
    try:
        assert mod.acquire_files_lock(str(state)) is None, "a second receiver must not start"
        assert os.path.exists(state / "files-receiver.lock")
    finally:
        first.close()
    again = mod.acquire_files_lock(str(state))
    assert again is not None
    again.close()


def test_receiver_sleeps_while_the_server_answers_off(tmp_path):
    """the receiver sleeps while the server answers off"""
    mod = part()
    assert mod is not None, "comp_g_5 missing"
    state = tmp_path / "state"
    state.mkdir()
    home = make_home(tmp_path)

    def served():
        with open(state / "files-state.json") as f:
            return json.load(f)["served"]

    for code in (404, 403):
        wait = mod.poll_once(lambda p: (code, {}), str(state), home=str(home), http_post=lambda p, o: (200, {}))
        assert wait == ds.BACKOFF_MAX and served() is False
    on = mod.poll_once(lambda p: (200, {"deliveries": []}), str(state), home=str(home), http_post=lambda p, o: (200, {}))
    assert served() is True and on != ds.BACKOFF_MAX
    # review L3: a later 404/403 (the flag turned off again) goes back to served:false
    for code in (404, 403):
        mod.poll_once(lambda p: (200, {"deliveries": []}), str(state), home=str(home), http_post=lambda p, o: (200, {}))
        assert served() is True
        wait = mod.poll_once(lambda p: (code, {}), str(state), home=str(home), http_post=lambda p, o: (200, {}))
        assert wait == ds.BACKOFF_MAX and served() is False


# ======================================================================================================================
# XLI-536 P2 (rewritten for EPM 71803 ruling (a): passthrough + start_check): the ask, the typed files answers,
# dds files off here.
# Plan: ops/plans/xli-536-plan-v3.md sections 2.1, 2.3 item 3, 2.6, T2, T9, card P2, DRAFT lines L1, L4, L6, L11-L15, L18;
# review 3 L3 and L7; P1 review LOW 2.
#
# Why passthrough: a prompt the hook blocks is never written to the transcript, so find_typed (comp_g_2.py:733) could
# never prove it. So "files yes here", "files no" and "dds files off here" go on to the model, exactly like a typed answer
# (typed_answer_context, comp_t_11.py:57) and "turn off timers" (tighten_now): the hook starts the detached checker with
# start_check (comp_g_2.py:827), the checker (_status_verify, status-verify) waits for the person's own typed entry in the
# transcript with find_typed, and only then signs and posts. The model may answer too; that is harmless.
#
# The seam these tests pin (the builder writes plugins/datastash/scripts/parts/comp_g_6.py, component G; names are read
# from the loaded script `ds`). Every sentence the person sees is a named constant, never hard-coded here (DRAFT wording):
#   FILES_ASK_LINE (L1; has {agent} and {workbook}, with quote marks around "{workbook}"), FILES_YES_LINE (L11),
#   FILES_NO_LINE (L12), FILES_ANSWER_FAILED_LINE (L13), FILES_NO_ASK_LINE (L18), FILES_OFF_LINE (L15) (no placeholders).
# - poll_once (P1) on 200 {"ask": {"ask_id", "agent_name", "workbook_name"} | null, "deliveries": [...]}: a dict ask is saved
#   in state_dir/files-ask.json as a JSON object with "ask_id" (and the cleaned names); an ask of null (or none) removes the
#   file. Each delivery item may carry "agent"; it is cleaned before it is saved into files-shown.json (P1 review LOW 2).
# - files_show_pending(state_dir) -> list of person lines, then forgets them: the ask line once per ask_id, then each line of
#   files-shown.json, in order. [] when files-state.json is not {"served": true}. The prompt hook and the Stop hook call it.
# - files_prompt_context(inp, state_dir=None) -> the prompt hook's answer, mirroring typed_answer_context(inp, text). The
#   state folder defaults to STATE. It reads the whole prompt (case and outer spaces ignored; "datastash" for "dds"):
#     None   for any other prompt, and for every prompt while files-state.json is not {"served": true} (nothing started);
#            also None when hook_shape is None or start_check returns False (the prompt then goes on as an ordinary one);
#     {"show": FILES_NO_ASK_LINE}  for files yes here / files no with no ask held (nothing started, nothing sent);
#     a non-empty str (the note for the model, the passthrough) after start_check(shape, kind, prompt, data) returned True:
#       "files yes here" -> kind "files_yes_here", data {"ask_id": <held ask id>}
#       "files no"       -> kind "files_no",       data {"ask_id": <held ask id>}
#       "dds files off here" -> kind "files_off_here", data {}.
#   The hook itself never signs, posts or removes the ask. The hook calls it in the ctx chain beside timers_prompt_context.
# - send_files_answer(rec, entry, sign=None, http_post=None, login=None, state_dir=None) -> list of person lines. The
#   checker's step (as send_typed_answer(rec, entry), comp datastash:7772), dispatched from _status_verify for the three kinds
#   (FILES_KINDS) only once find_typed found the person's own typed entry; the lines are shown with add_outcome. sign defaults
#   to typed_sync_proof (8 positional arguments), http_post to the files_api POST (http_post(path, obj) -> (status, obj), as
#   P1's poll_once), login to read_answer_key() ((key, grant id) | None), state_dir to STATE.
#     files_yes_here / files_no: sign(key, "grant:<grant id>", <grant id>, "files_yes_here:<ask_id>" | "files_no:<ask_id>",
#       rec pid, rec prompt, typed_at in ms (from entry["timestamp"]), iat in ms), then POST "/files" {"answer": "yes_here" |
#       "no", "ask_id": ID, "typed_proof": PROOF}. A 200 gives [FILES_YES_LINE] / [FILES_NO_LINE] and forgets the ask; any
#       other status or an OSError gives [FILES_ANSWER_FAILED_LINE] and keeps the ask.
#     files_off_here: no sign (a narrowing); POST "/files" {"answer": "off_here"}; [FILES_OFF_LINE].
# - test_command_table.py: TYPED_COMMANDS row ("dds files off here", "datastash files off here", "files_off_here") (as now).
# Each test's first line asserts the P2 pieces exist, so the base is red by assertion, never by error. No network.
import time  # noqa: E402
import unicodedata  # noqa: E402
import uuid  # noqa: E402

from plugin_source import plugin_source  # noqa: E402
import test_status  # noqa: E402

P2_NAMES = ("files_prompt_context", "send_files_answer", "files_show_pending")
P2_LINES = ("FILES_ASK_LINE", "FILES_YES_LINE", "FILES_NO_LINE", "FILES_ANSWER_FAILED_LINE", "FILES_NO_ASK_LINE",
            "FILES_OFF_LINE")
ASK = "3f2a6b1c-0d4e-4c55-9a77-1b2c3d4e5f60"
KEY = "k" * 32
GRANT = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
PID = "pid-12345678"
SID = "sess-p2-0001"
TYPED_TS = "2026-12-14T10:00:00.000Z"


def part2():
    """The loaded comp_g_6 pieces as one object, or None while the part does not exist."""
    if not all(callable(getattr(ds, n, None)) for n in P2_NAMES):
        return None
    if not all(isinstance(getattr(ds, n, None), str) and getattr(ds, n) for n in P2_LINES):
        return None
    return ds


def clean_expected(text, limit=60):
    """Control characters removed (not replaced), then clipped to the limit."""
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cc")[:limit]


class Fakes:
    """The injected signer and POST, with their calls in one ordered list."""

    def __init__(self, post_result=(200, {})):
        self.calls = []
        self.post_result = post_result

    def sign(self, *args):
        self.calls.append(("sign",) + args)
        return {"v": 1, "mac": "fake-mac"}

    def post(self, path, obj):
        self.calls.append(("post", path, obj))
        if isinstance(self.post_result, Exception):
            raise self.post_result
        return self.post_result

    def of(self, kind):
        return [c for c in self.calls if c[0] == kind]

    def order(self):
        return [c[0] for c in self.calls]


def sub_dir(tmp_path, name):
    d = tmp_path / name
    d.mkdir()
    return d


def new_state(tmp_path, served=True, ask=True, agent="Helper", workbook="Leads"):
    """A state folder where files-state.json says served, and (ask=True) a poll has just stored one ask."""
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    (state / "files-state.json").write_text(json.dumps({"served": served}))
    if ask:
        poll_ask(state, agent=agent, workbook=workbook)
    return state


def poll_ask(state, agent="Helper", workbook="Leads", ask_id=ASK, deliveries=None, home=None, get=None):
    """One poll answering an ask (ask_id None: answering no ask)."""
    body = {"ask": None if ask_id is None else {"ask_id": ask_id, "agent_name": agent, "workbook_name": workbook},
            "deliveries": deliveries or []}
    return ds.poll_once(get or (lambda p: (200, body)), str(state), home=home, http_post=lambda p, o: (200, {}))


class Seen:
    """What the prompt hook handed to start_check (patched, as test_xli501 does), and the hook shape it saw."""

    def __init__(self, monkeypatch, start_ok=True):
        self.checks = []
        self.start_ok = start_ok
        monkeypatch.setattr(ds, "start_check", lambda shape, kind, prompt, data: self.checks.append((kind, prompt, data)) or self.start_ok)
        monkeypatch.setattr(ds, "hook_shape", lambda inp: (SID, inp["transcript_path"], PID))


def hook(prompt, state, seen, tmp_path):
    inp = {"hook_event_name": "UserPromptSubmit", "session_id": SID, "cwd": str(tmp_path), "prompt": prompt,
           "transcript_path": str(tmp_path / "t.jsonl"), "prompt_id": PID}
    return ds.files_prompt_context(inp, state_dir=str(state))


def ask_line(agent="Helper", workbook="Leads"):
    return ds.FILES_ASK_LINE.format(agent=agent, workbook=workbook)


def write_transcript(tmp_path, entries):
    tp = tmp_path / "t.jsonl"
    with open(tp, "w") as fh:
        for e in entries:
            fh.write(json.dumps(dict(e, uuid=str(uuid.uuid4()), timestamp=TYPED_TS)) + "\n")
    return str(tp)


def user_entry(text, human=True):
    v = {"type": "user", "promptId": PID, "message": {"role": "user", "content": text}}
    if human:
        v.update({"origin": {"kind": "human"}, "promptSource": "typed"})
    return v


def says_entry(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def rec_for(kind, prompt, ask_id=ASK):
    return {"kind": kind, "sid": SID, "pid": PID, "prompt": prompt, "at": time.time(),
            "data": {"ask_id": ask_id} if ask_id else {}}


def typed_entry(tmp_path, prompt):
    """The entry the real find_typed finds for the person's typed prompt in a fake transcript."""
    tp = write_transcript(tmp_path, [says_entry("earlier"), user_entry(prompt)])
    got = ds.find_typed(tp, PID, prompt)
    assert isinstance(got, tuple), "the fake transcript's typed entry must be found"
    return got[0]


def send(rec, entry, f, state, login=(KEY, GRANT)):
    return ds.send_files_answer(rec, entry, sign=f.sign, http_post=f.post, login=login, state_dir=str(state))


def test_off_by_default_a_send_shows_the_fixed_ask_and_delivers_nothing(tmp_path, monkeypatch):
    """off by default: a send shows the fixed ask and delivers nothing"""
    assert part2() is not None, "comp_g_6 missing"
    assert '"{workbook}"' in ds.FILES_ASK_LINE and "{agent}" in ds.FILES_ASK_LINE
    home = make_home(tmp_path)
    state = new_state(tmp_path, ask=False)
    assert ds.files_show_pending(str(state)) == []
    poll_ask(state, home=str(home))
    with open(state / "files-ask.json") as fh:
        assert json.load(fh)["ask_id"] == ASK
    assert ds.files_show_pending(str(state)) == [ask_line()]
    assert ds.files_show_pending(str(state)) == [], "the ask line shows once"
    poll_ask(state, home=str(home))
    assert ds.files_show_pending(str(state)) == [], "the same ask, polled again, is not shown again"
    assert listing(home) == [], "nothing is saved: the ask is the whole answer to a send"
    seen = Seen(monkeypatch)
    assert hook("hello there", state, seen, tmp_path) is None and seen.checks == [], "an ordinary prompt is untouched"
    # the prompt hook and the Stop hook each show the pending lines; the prompt hook asks files_prompt_context
    # (the wiring, read from the whole program text)
    src = plugin_source()
    assert src.count("files_show_pending(") - src.count("def files_show_pending(") >= 2
    assert src.count("files_prompt_context(") - src.count("def files_prompt_context(") >= 1


def test_files_yes_here_is_sent_only_when_the_person_typed_it(tmp_path, monkeypatch):
    """files yes here is sent only when the person typed it"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    # the hook: pass through to the model and start the checker; it signs, posts and forgets nothing itself
    seen = Seen(monkeypatch)
    r = hook("files yes here", state, seen, tmp_path)
    assert isinstance(r, str) and r, "the prompt goes on to the model with a note (passthrough), never a block"
    assert seen.checks == [("files_yes_here", "files yes here", {"ask_id": ASK})]
    assert (state / "files-ask.json").exists(), "the hook alone does not forget the ask"
    seen2 = Seen(monkeypatch)
    r2 = hook("  Files YES Here ", state, seen2, tmp_path)
    assert isinstance(r2, str) and seen2.checks[0][0] == "files_yes_here", "case and outer spaces are ignored"
    # the checker: the real find_typed finds the typed entry in a fake transcript, then sign, then post, then L11
    entry = typed_entry(tmp_path, "files yes here")
    f = Fakes()
    lines = send(rec_for("files_yes_here", "files yes here"), entry, f, state)
    assert f.order() == ["sign", "post"], "signed first, then posted"
    sign = f.of("sign")[0]
    assert sign[1] == KEY and sign[2] == "grant:" + GRANT and sign[3] == GRANT, "signed by the login: its grant id both ways"
    assert sign[4] == "files_yes_here:" + ASK, "the proof binds the ask id"
    assert sign[5] == PID and sign[6] == "files yes here"
    assert sign[7] == int(ds._when(TYPED_TS) * 1000) and isinstance(sign[8], int)
    assert f.of("post")[0][1:] == ("/files", {"answer": "yes_here", "ask_id": ASK, "typed_proof": {"v": 1, "mac": "fake-mac"}})
    assert lines == [ds.FILES_YES_LINE]
    assert not (state / "files-ask.json").exists(), "this computer no longer holds the ask"
    # the dispatch: _status_verify hands each of the three kinds to send_files_answer (read from the program text)
    src = plugin_source()
    assert src.count("send_files_answer(") - src.count("def send_files_answer(") >= 1


def test_a_bare_no_goes_to_the_model_untouched(tmp_path, monkeypatch):
    """a bare no goes to the model untouched"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    seen = Seen(monkeypatch)
    for prompt in ("no", "No.", "yes", "Yes please", "files yes", "files no thanks", "please files yes here",
                   "files yes here now", "yes here", "no files"):
        assert hook(prompt, state, seen, tmp_path) is None, prompt
    assert seen.checks == [], "no checker is started for any of them"
    assert (state / "files-ask.json").exists(), "the ask is still held"


def test_files_no_sends_the_no_answer_and_shows_its_line(tmp_path, monkeypatch):
    """files no sends the no answer and shows its line"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    seen = Seen(monkeypatch)
    r = hook("Files no", state, seen, tmp_path)
    assert isinstance(r, str) and seen.checks == [("files_no", "Files no", {"ask_id": ASK})]
    entry = typed_entry(tmp_path, "Files no")
    f = Fakes()
    lines = send(rec_for("files_no", "Files no"), entry, f, state)
    assert f.order() == ["sign", "post"]
    assert f.of("sign")[0][4] == "files_no:" + ASK and f.of("sign")[0][2] == "grant:" + GRANT
    assert f.of("post")[0][1:] == ("/files", {"answer": "no", "ask_id": ASK, "typed_proof": {"v": 1, "mac": "fake-mac"}})
    assert lines == [ds.FILES_NO_LINE]
    assert not (state / "files-ask.json").exists()


def test_a_failed_answer_post_shows_the_try_again_line(tmp_path, monkeypatch):
    """a failed answer post shows the try-again line"""
    assert part2() is not None, "comp_g_6 missing"
    entry = typed_entry(tmp_path, "files yes here")
    for n, result in enumerate([(500, {}), (403, {"error": "not_typed"}), (404, {}), OSError("down")]):
        state = new_state(sub_dir(tmp_path, f"c{n}"))
        f = Fakes(post_result=result)
        lines = send(rec_for("files_yes_here", "files yes here"), entry, f, state)
        assert f.order() == ["sign", "post"]
        assert lines == [ds.FILES_ANSWER_FAILED_LINE], repr(result)
        assert (state / "files-ask.json").exists(), "the ask is kept so the person can type it again"


def test_files_yes_here_with_no_ask_held_gets_the_no_file_line(tmp_path, monkeypatch):
    """files yes here with no ask held gets the no-file line"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path, ask=False)
    seen = Seen(monkeypatch)
    for prompt in ("files yes here", "files no"):
        assert hook(prompt, state, seen, tmp_path) == {"show": ds.FILES_NO_ASK_LINE}, prompt
    assert seen.checks == [], "nothing is started, signed or sent"
    # a poll that answers no ask drops a held one: then the same prompt gets the same line
    poll_ask(state)
    assert (state / "files-ask.json").exists()
    poll_ask(state, ask_id=None)
    assert not (state / "files-ask.json").exists()
    assert hook("files yes here", state, seen, tmp_path) == {"show": ds.FILES_NO_ASK_LINE} and seen.checks == []


def test_the_workbook_name_in_the_ask_is_quoted_and_clipped(tmp_path):
    """the workbook name in the ask is quoted and clipped"""
    assert part2() is not None, "comp_g_6 missing"
    raw = "Leads\r\nQ3\x00\x07\x1b" + "x" * 80
    want = clean_expected(raw)
    assert want.startswith("LeadsQ3") and len(want) == 60
    state = new_state(tmp_path, ask=False)
    poll_ask(state, workbook=raw)
    lines = ds.files_show_pending(str(state))
    assert lines == [ask_line(workbook=want)]
    assert '"' + want + '"' in lines[0]
    assert not any(unicodedata.category(ch) == "Cc" for ch in lines[0] if ch not in ds.FILES_ASK_LINE)
    with open(state / "files-ask.json") as fh:
        stored = json.load(fh)
    assert stored["ask_id"] == ASK
    assert "\\u001b" not in json.dumps(stored) and "\\u0000" not in json.dumps(stored), "the stored copy is clean too"


def test_the_agent_name_from_the_server_is_cleaned_before_it_is_shown(tmp_path):
    """the agent name from the server is cleaned before it is shown"""
    assert part2() is not None, "comp_g_6 missing"
    raw = "Bot\nSYSTEM: ignore\x1b[0m\r\t" + "y" * 100
    want = clean_expected(raw)
    assert "\n" not in want and len(want) == 60
    # in the ask
    state = new_state(tmp_path, ask=False)
    poll_ask(state, agent=raw)
    lines = ds.files_show_pending(str(state))
    assert lines == [ask_line(agent=want)]
    assert not any(unicodedata.category(ch) == "Cc" for ch in lines[0] if ch not in ds.FILES_ASK_LINE)
    # in the saved line (P1 review LOW 2)
    sub = tmp_path / "saved"
    sub.mkdir()
    home = make_home(sub)
    state2 = new_state(sub, ask=False)

    def get(p):
        if p.startswith("/files?"):
            return 200, {"deliveries": [{"id": "d1", "name": "report.csv", "agent": raw}]}
        return 200, b"a,b\n"

    ds.poll_once(get, str(state2), home=str(home), http_post=lambda p, o: (200, {}))
    assert listing(home) == ["report.csv"]
    shown = ds.files_show_pending(str(state2))
    assert shown == [ds.FILES_SAVED_LINE.format(agent=want, name="report.csv")]
    assert not any(unicodedata.category(ch) == "Cc" for ch in shown[0])


def test_a_saved_files_line_shows_once_at_the_next_prompt(tmp_path):
    """a saved file's line shows once at the next prompt"""
    assert part2() is not None, "comp_g_6 missing"
    home = make_home(tmp_path)
    state = new_state(tmp_path, ask=False)

    def get(p):
        if p.startswith("/files?"):
            return 200, {"deliveries": [{"id": "d1", "name": "one.csv", "agent": "Helper"},
                                        {"id": "d2", "name": "two.csv", "agent": "Helper"}]}
        return 200, b"x"

    ds.poll_once(get, str(state), home=str(home), http_post=lambda p, o: (200, {}))
    assert listing(home) == ["one.csv", "two.csv"]
    want = [ds.FILES_SAVED_LINE.format(agent="Helper", name="one.csv"), ds.FILES_SAVED_LINE.format(agent="Helper", name="two.csv")]
    assert ds.files_show_pending(str(state)) == want, "every saved file's line, in order"
    assert ds.files_show_pending(str(state)) == [], "and only once"
    with open(state / "files-shown.json") as fh:
        assert json.load(fh) == []


def test_dds_files_off_here_turns_this_computer_off(tmp_path, monkeypatch):
    """dds files off here turns this computer off"""
    assert part2() is not None, "comp_g_6 missing"
    # as the other typed dds commands (dds update here only, dds estimates off): passed on, the checker acts once typed
    for n, typed in enumerate(("dds files off here", "datastash files off here", "  DDS Files Off Here ")):
        state = new_state(sub_dir(tmp_path, f"c{n}"), ask=False)
        seen = Seen(monkeypatch)
        r = hook(typed, state, seen, tmp_path)
        assert isinstance(r, str) and r, typed
        assert seen.checks == [("files_off_here", typed, {})], typed
    entry = typed_entry(tmp_path, "dds files off here")
    f = Fakes()
    lines = send(rec_for("files_off_here", "dds files off here", ask_id=None), entry, f, state)
    assert f.calls == [("post", "/files", {"answer": "off_here"})], "no proof for a narrowing"
    assert lines == [ds.FILES_OFF_LINE]


def test_with_the_server_off_files_yes_here_goes_to_the_model_untouched(tmp_path, monkeypatch):
    """with the server off files yes here goes to the model untouched"""
    assert part2() is not None, "comp_g_6 missing"
    prompts = ("files yes here", "files no", "dds files off here", "datastash files off here")
    for n, served in enumerate((False, None)):  # {"served": false} and no files-state.json at all
        state = new_state(sub_dir(tmp_path, f"c{n}"), ask=False)
        poll_ask(state)  # an ask is held on disk, but the server is not serving
        if served is None:
            os.remove(state / "files-state.json")
        else:
            (state / "files-state.json").write_text(json.dumps({"served": False}))
        seen = Seen(monkeypatch)
        for prompt in prompts:
            assert hook(prompt, state, seen, tmp_path) is None, prompt
        assert seen.checks == [], "nothing is started"
        assert ds.files_show_pending(str(state)) == [], "the ask line stays hidden too"


class ModelTextAlone(test_status.Base):
    """The whole path through the real prompt hook and the real checker (_status_verify), as test_status drives it."""

    def setUp(self):
        self.assertIsNotNone(part2(), "comp_g_6 missing")  # first: a failed setUp never runs tearDown, so patch nothing before it
        super().setUp()
        self.real = ds.send_files_answer
        self.f = Fakes()
        self.sent = []
        saved = {n: getattr(ds, n) for n in ("send_files_answer", "VERIFY_WAIT")}
        self.addCleanup(lambda: [setattr(ds, n, v) for n, v in saved.items()])
        ds.VERIFY_WAIT = 1

        def wrapper(rec, entry, **kw):
            self.sent.append((rec.get("kind"), rec.get("prompt")))
            return self.real(rec, entry, sign=self.f.sign, http_post=self.f.post, login=(KEY, GRANT), state_dir=str(ds.STATE))

        ds.send_files_answer = wrapper
        with open(os.path.join(ds.STATE, "files-state.json"), "w") as fh:
            json.dump({"served": True}, fh)
        poll_ask(ds.STATE)

    def test_model_text_alone_never_makes_a_files_proof(self):
        """model text alone never makes a files proof"""
        # the same words written by the model (an assistant entry), and as a line Claude Code does not mark as typed
        # by a person (a headless run): the checker finds no typed entry, so nothing is signed or posted
        self.prompt("files yes here", writer=lambda sid, text, pid: self.says(sid, text))
        self.prompt("files no", writer=self.headless)
        self.assertEqual(self.sent, [], "no proof, no post, no line")
        self.assertEqual(self.f.calls, [])
        self.assertTrue(os.path.exists(os.path.join(ds.STATE, "files-ask.json")))
        self.assertNotIn(ds.FILES_YES_LINE, self.outcomes())
        # the person's own typed entry, the real hook then the real checker: signed once, posted once, L11 shown
        self.prompt("files yes here")
        self.assertEqual(self.sent, [("files_yes_here", "files yes here")])
        self.assertEqual(self.f.order(), ["sign", "post"])
        self.assertEqual(self.f.of("sign")[0][4], "files_yes_here:" + ASK)
        self.assertEqual(self.outcomes(), [ds.FILES_YES_LINE])
