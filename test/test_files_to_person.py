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
  for each delivery GETs "/files/<ID>/bytes" (200, bytes), saves it under home, posts "/files/<ID>/receipt"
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
        assert path == "/files/d1/bytes"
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
