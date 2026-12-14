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
# XLI-536 P2: the ask, the typed files answers, dds files off here.
# Plan: ops/plans/xli-536-plan-v3.md sections 2.1, 2.3 item 3, 2.6, T2, T9, card P2, DRAFT lines L1, L4, L6, L11-L15, L18;
# review 3 L3 and L7; P1 review LOW 2.
#
# The seam these tests pin (the builder writes plugins/datastash/scripts/parts/comp_g_6.py, component G; names are read from
# the loaded script `ds`). Every sentence the person sees is a named constant, never hard-coded here (DRAFT wording):
#   FILES_ASK_LINE (L1; has {agent} and {workbook}, and carries the quote marks around "{workbook}"),
#   FILES_YES_LINE (L11), FILES_NO_LINE (L12), FILES_ANSWER_FAILED_LINE (L13), FILES_NO_ASK_LINE (L18), FILES_OFF_LINE (L15)
#   (the last five have no placeholders).
# - poll_once (P1) on 200 {"ask": {"ask_id", "agent_name", "workbook_name"} | null, "deliveries": [...]}: a dict ask is saved
#   in state_dir/files-ask.json as a JSON object with "ask_id" (and the cleaned names); an ask of null (or none) removes the
#   file (the computer no longer holds an ask). Each delivery item may carry "agent"; it is cleaned before it is saved into
#   files-shown.json (P1 review LOW 2).
# - files_show_pending(state_dir) -> list of person lines, then forgets them: the ask line once per ask_id (formatted from
#   the cleaned names), then each line of files-shown.json (list of strings, in order). [] when files-state.json is not
#   {"served": true}. The prompt hook and the Stop hook each call it.
# - files_prompt(prompt, state_dir, tp, pid, find=None, sign=None, http_post=None, login=None) -> None, or
#   {"decision": "block", "reason": TEXT} (TEXT contains the constant; the prompt never reaches the model). find defaults to
#   find_typed (find(tp, pid, prompt) -> (entry, turns) | None | "not person"; entry["timestamp"] is the time typed; the
#   builder may wait inside it as the verifier does, since Claude Code writes the typed entry only after the hook ran),
#   sign defaults to typed_sync_proof (called with its 8 positional arguments), http_post defaults to the files_api POST
#   (http_post(path, obj) -> (status, obj), exactly as P1's poll_once), login defaults to read_answer_key() (key, grant id).
#   It handles four whole prompts (case and outer spaces ignored; "datastash" for "dds"): files yes here, files no,
#   dds files off here. Anything else, and every prompt while files-state.json is not {"served": true}, gives None and
#   touches nothing. files yes here / files no: with an ask held, find first, then sign (action files_yes_here:<ask_id> or
#   files_no:<ask_id>, door "grant:<grant id>", agent id = the grant id, the pid, the typed text, typed_at in ms), then
#   POST "/files" {"answer": "yes_here" | "no", "ask_id": ID, "typed_proof": PROOF}. A confirmed 200 shows FILES_YES_LINE or
#   FILES_NO_LINE and forgets the ask; a failed post shows FILES_ANSWER_FAILED_LINE and keeps the ask. No ask held: block with
#   FILES_NO_ASK_LINE and no post. An entry not confirmed by find: no sign, no post, never the success line.
#   dds files off here: no find, no sign; POST "/files" {"answer": "off_here"} only; FILES_OFF_LINE.
# - test_command_table.py: TYPED_COMMANDS row ("dds files off here", "datastash files off here", "files_off_here").
# Each test's first line asserts the part is loaded, so base is red by assertion, never by error. No network.
import unicodedata  # noqa: E402

from plugin_source import plugin_source  # noqa: E402

P2_NAMES = ("files_prompt", "files_show_pending")
P2_LINES = ("FILES_ASK_LINE", "FILES_YES_LINE", "FILES_NO_LINE", "FILES_ANSWER_FAILED_LINE", "FILES_NO_ASK_LINE",
            "FILES_OFF_LINE")
ASK = "3f2a6b1c-0d4e-4c55-9a77-1b2c3d4e5f60"
KEY = "k" * 32
GRANT = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
PID = "pid-12345678"
TYPED_AT = 1700000000.0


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
    """The injected find_typed, typed_sync_proof and POST, with their calls in one ordered list."""

    def __init__(self, found="typed", post_result=(200, {})):
        self.calls = []
        self.found = found
        self.post_result = post_result

    def find(self, tp, pid, prompt, *a, **k):
        self.calls.append(("find", pid, prompt))
        if self.found == "typed":
            return {"timestamp": TYPED_AT, "promptId": pid}, []
        return self.found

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


def hook(prompt, state, f, login=(KEY, GRANT)):
    return ds.files_prompt(prompt, str(state), "transcript.jsonl", PID, find=f.find, sign=f.sign, http_post=f.post,
                           login=login)


def ask_line(agent="Helper", workbook="Leads"):
    return ds.FILES_ASK_LINE.format(agent=agent, workbook=workbook)


def test_off_by_default_a_send_shows_the_fixed_ask_and_delivers_nothing(tmp_path):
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
    f = Fakes()
    assert hook("hello there", state, f) is None and f.calls == [], "an ordinary prompt goes to the model untouched"
    # the prompt hook and the Stop hook each show the pending lines (the wiring, read from the whole program text)
    src = plugin_source()
    assert src.count("files_show_pending(") - src.count("def files_show_pending(") >= 2
    assert src.count("files_prompt(") - src.count("def files_prompt(") >= 1


def test_files_yes_here_is_sent_only_when_the_person_typed_it(tmp_path):
    """files yes here is sent only when the person typed it"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    for found in (None, "not person"):
        f = Fakes(found=found)
        r = hook("files yes here", state, f)
        assert f.order() == ["find"], "not confirmed as typed: no proof is signed and nothing is posted"
        assert r is None or ds.FILES_YES_LINE not in r["reason"]
    assert (state / "files-ask.json").exists()
    f = Fakes()
    r = hook("files yes here", state, f)
    assert f.order() == ["find", "sign", "post"], "find_typed first, then the signed proof, then the POST"
    assert f.of("find")[0][1:] == (PID, "files yes here")
    sign = f.of("sign")[0]
    assert sign[1] == KEY and sign[2] == "grant:" + GRANT and sign[3] == GRANT
    assert sign[4] == "files_yes_here:" + ASK and sign[5] == PID and sign[6] == "files yes here"
    assert sign[7] == int(TYPED_AT * 1000) and isinstance(sign[8], int)
    assert f.of("post")[0][1:] == ("/files", {"answer": "yes_here", "ask_id": ASK, "typed_proof": {"v": 1, "mac": "fake-mac"}})
    assert r["decision"] == "block" and ds.FILES_YES_LINE in r["reason"], "blocked from the model, L11 shown"
    assert not (state / "files-ask.json").exists(), "this computer no longer holds the ask"
    # case and outer spaces are ignored, and the datastash spelling of dds is not needed here
    state2 = new_state(sub_dir(tmp_path, "second"))
    f2 = Fakes()
    r2 = hook("  Files YES Here ", state2, f2)
    assert f2.order() == ["find", "sign", "post"] and ds.FILES_YES_LINE in r2["reason"]
    assert f2.of("sign")[0][4] == "files_yes_here:" + ASK


def test_a_bare_no_goes_to_the_model_untouched(tmp_path):
    """a bare no goes to the model untouched"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    for prompt in ("no", "No.", "yes", "Yes please", "files yes", "files no thanks", "please files yes here", "files yes here now",
                   "yes here", "no files"):
        f = Fakes()
        assert hook(prompt, state, f) is None, prompt
        assert f.calls == [], f"{prompt!r}: nothing is looked up, signed or posted"
    assert (state / "files-ask.json").exists(), "the ask is still held"


def test_files_no_sends_the_no_answer_and_shows_its_line(tmp_path):
    """files no sends the no answer and shows its line"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path)
    f = Fakes()
    r = hook("Files no", state, f)
    assert f.order() == ["find", "sign", "post"]
    assert f.of("sign")[0][4] == "files_no:" + ASK and f.of("sign")[0][2] == "grant:" + GRANT
    assert f.of("post")[0][1:] == ("/files", {"answer": "no", "ask_id": ASK, "typed_proof": {"v": 1, "mac": "fake-mac"}})
    assert r["decision"] == "block" and ds.FILES_NO_LINE in r["reason"]
    assert not (state / "files-ask.json").exists()
    g = Fakes(found=None)
    state2 = new_state(sub_dir(tmp_path, "second"))
    r2 = hook("files no", state2, g)
    assert g.order() == ["find"] and (r2 is None or ds.FILES_NO_LINE not in r2["reason"]), "a no also needs the typed check"


def test_a_failed_answer_post_shows_the_try_again_line(tmp_path):
    """a failed answer post shows the try-again line"""
    assert part2() is not None, "comp_g_6 missing"
    for n, result in enumerate([(500, {}), (403, {"error": "not_typed"}), (404, {}), OSError("down")]):
        sub = tmp_path / f"c{n}"
        sub.mkdir()
        state = new_state(sub)
        f = Fakes(post_result=result)
        r = hook("files yes here", state, f)
        assert f.order() == ["find", "sign", "post"]
        assert r["decision"] == "block" and ds.FILES_ANSWER_FAILED_LINE in r["reason"], repr(result)
        assert ds.FILES_YES_LINE not in r["reason"]
        assert (state / "files-ask.json").exists(), "the ask is kept so the person can type it again"


def test_files_yes_here_with_no_ask_held_gets_the_no_file_line(tmp_path):
    """files yes here with no ask held gets the no-file line"""
    assert part2() is not None, "comp_g_6 missing"
    state = new_state(tmp_path, ask=False)
    for prompt in ("files yes here", "files no"):
        f = Fakes()
        r = hook(prompt, state, f)
        assert r["decision"] == "block" and ds.FILES_NO_ASK_LINE in r["reason"], prompt
        assert f.of("sign") == [] and f.of("post") == [], "nothing is signed or sent"
    # a poll that answers no ask drops a held one: then the same prompt gets the same line
    poll_ask(state)
    assert (state / "files-ask.json").exists()
    poll_ask(state, ask_id=None)
    assert not (state / "files-ask.json").exists()
    f = Fakes()
    r = hook("files yes here", state, f)
    assert ds.FILES_NO_ASK_LINE in r["reason"] and f.of("post") == []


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


def test_dds_files_off_here_turns_this_computer_off(tmp_path):
    """dds files off here turns this computer off"""
    assert part2() is not None, "comp_g_6 missing"
    for n, typed in enumerate(("dds files off here", "datastash files off here", "  DDS Files Off Here ")):
        state = new_state(sub_dir(tmp_path, f"c{n}"), ask=False)
        f = Fakes()
        r = hook(typed, state, f)
        assert f.calls == [("post", "/files", {"answer": "off_here"})], "no typed check and no proof for a narrowing"
        assert r["decision"] == "block" and ds.FILES_OFF_LINE in r["reason"], typed


def test_with_the_server_off_files_yes_here_goes_to_the_model_untouched(tmp_path):
    """with the server off files yes here goes to the model untouched"""
    assert part2() is not None, "comp_g_6 missing"
    prompts = ("files yes here", "files no", "dds files off here", "datastash files off here")
    for n, served in enumerate((False, None)):  # {"served": false} and no files-state.json at all
        sub = tmp_path / f"c{n}"
        sub.mkdir()
        state = new_state(sub, ask=False)
        poll_ask(state)  # an ask is held on disk, but the server is not serving
        if served is None:
            os.remove(state / "files-state.json")
        else:
            (state / "files-state.json").write_text(json.dumps({"served": False}))
        for prompt in prompts:
            f = Fakes()
            assert hook(prompt, state, f) is None, prompt
            assert f.calls == [], f"{prompt!r}: nothing is looked up, signed or posted"
        assert ds.files_show_pending(str(state)) == [], "the ask line stays hidden too"
