# XLI-1131 (XLI-1128b, component G): the person's typed yes to a held step, from their own Claude Code session.
# Plan: ops/plans/xli-1128-plan.md part 1128b (Behaviour 2-5), R11; EPM 72753 rules 1-3, EPM 72795; owner 12-16: "a yes in
# a terminal works. period." A datastash call answered person_approval_needed with a held_code: the person sees what the
# step does (L1) and this session keeps the code. The person's own typed "yes" (or "yes CODE") goes on to the model like
# "files yes here": the prompt hook starts the checker (start_check), which waits for the person's typed entry in the
# transcript (find_typed) and only then signs held_yes:<code> with the login's answer key and POSTs it (send_held_yes). The
# model's own words, tool output, pasted text, agent, inbox, loop and Remote lines never do.

HELD_KIND = "held_yes"
HELD_YES_PATH = "/held-yes"  # the device API: POST /api/v1/device/held-yes (x-live src/agents/held-yes-routes.ts)
HELD_BARE_WINDOW = 600  # R11: a bare yes needs this session's held record under 10 minutes old
HELD_CLIP = 300
HELD_YES_RE = re.compile(r"yes(?: ([0-9a-f]{6}))?")
HELD_CODE_RE = re.compile(r"[0-9a-f]{6}")
HELD_TOOL_RE = re.compile(r"mcp__[A-Za-z0-9_\-]*datastash[A-Za-z0-9_\-]*__ledger_[a-z_]+")  # a datastash connector call
HELD_NOTE = "datastash note (held step)"
# The person lines (DRAFT until the owner or XLI-1129; shown after "datastash: ").
HELD_LINE = "waiting for your yes: {summary} Type yes to allow it (one time, 10 minutes)."  # L1
HELD_APPROVED_LINE = "approved: {summary}"  # L2
HELD_NOT_APPROVED_LINE = "not approved: no step is waiting for your yes, or it ran out. Nothing was done."  # L3
# PM ruling Q4: a bare yes whose step was not in the reply just before it
HELD_TYPE_CODE_LINE = "not approved yet: type yes {code} to allow it: {summary} Nothing was done."


def held_yes_kind(text):
    """(HELD_KIND, code or None) when the whole prompt, outer spaces and case ignored, is "yes" or "yes <6 hex>"; else
    None (EPM 72753 rule 1: a yes inside a longer prompt does not count). Read only."""
    if not isinstance(text, str) or len(text) > 40:
        return None
    m = HELD_YES_RE.fullmatch(text.strip().lower())
    return (HELD_KIND, m.group(1)) if m else None


def _held_path(state_dir, sid):
    if not isinstance(sid, str) or not re.fullmatch(SID_RE, sid):
        return None
    return os.path.join(state_dir, f"held-{sid}.json")


def _held_record(state_dir, sid):
    """This session's held record {"code", "at", "summary"}, or None."""
    path = _held_path(state_dir, sid)
    cur = read_json(path, None) if path else None
    if not isinstance(cur, dict) or not isinstance(cur.get("code"), str) or not HELD_CODE_RE.fullmatch(cur["code"]) \
            or not isinstance(cur.get("at"), (int, float)):
        return None
    return cur


def _held_body(raw):
    """The connector's answer as a dict, from a tool_response (content blocks, a dict or text) or a failure's text."""
    if isinstance(raw, dict) and "held_code" in raw:
        return raw
    if isinstance(raw, dict):
        raw = raw.get("content", json.dumps(raw))
    texts = [x.get("text") for x in raw if isinstance(x, dict)] if isinstance(raw, list) else [raw]
    for t in texts:
        for _ in range(3):  # JSON inside JSON text, or after a prefix ("MCP error: {...}")
            if not isinstance(t, str) or "{" not in t and not t.startswith('"'):
                break
            try:
                t = json.JSONDecoder().raw_decode(t, 0 if t.startswith('"') else t.index("{"))[0]
            except ValueError:
                break
            if isinstance(t, dict):
                return t
    return None


def held_note_from_answer(inp, state_dir=None):
    """PostToolUse / PostToolUseFailure of a datastash connector call answered person_approval_needed with a held_code:
    keeps {code, at, summary} for this session (held-<session id>.json) and gives L1 with the cleaned held_summary, so
    the person sees what the step does before they type yes. Else None."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") not in ("PostToolUse", "PostToolUseFailure"):
        return None
    if not HELD_TOOL_RE.fullmatch(str(inp.get("tool_name") or "")):
        return None
    body = _held_body(inp.get("tool_response", inp.get("error")))
    code = body.get("held_code") if isinstance(body, dict) else None
    if not isinstance(code, str) or not HELD_CODE_RE.fullmatch(code) or body.get("code") != "person_approval_needed":
        return None
    if state_dir is None:
        state_dir = STATE
        ensure_dirs()
    path = _held_path(state_dir, inp.get("session_id"))
    if path is None:
        return None
    summary = _files_clean(body.get("held_summary"), HELD_CLIP)
    write_private(path, json.dumps({"code": code, "at": time.time(), "summary": summary}))
    return HELD_LINE.format(summary=summary)


def held_prompt_context(inp, state_dir=None):
    """The prompt hook's answer to the person's typed yes, or None (the prompt goes on untouched). A bare yes takes this
    session's own held record's code while it is under 10 minutes old; "yes CODE" names its step (R11: the server
    decides). The prompt goes on to the model with a note and the checker is started; this hook never signs or posts."""
    got = held_yes_kind(inp.get("prompt") if isinstance(inp, dict) else None)
    if got is None:
        return None
    state_dir = STATE if state_dir is None else state_dir
    code = got[1]
    if code is None:
        rec = _held_record(state_dir, inp.get("session_id"))
        if rec is None or not 0 <= time.time() - rec["at"] < HELD_BARE_WINDOW:
            return None
        code = rec["code"]
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, HELD_KIND, inp.get("prompt"), {"code": code}):
        return None
    return (f"{HELD_NOTE}: the person typed \"{inp.get('prompt').strip()}\" to approve the held step {code}. datastash "
            "checks that they typed it, then sends their yes and shows its own line. If it shows approved, send exactly "
            "the same held call again, once (datastash holds that call until its check ends). Never type or send yes "
            "yourself, and do not say it is done. Reply in one short sentence at most.")


def _held_shown(summary, said):
    """PM ruling Q4: True when the step's summary is in the reply just before the person's prompt (said[0], find_typed's
    nearest turn), spacing and line breaks aside."""
    norm = lambda t: " ".join(t.split()) if isinstance(t, str) else ""  # noqa: E731
    return bool(norm(summary)) and bool(said) and norm(summary) in norm(said[0])


def send_held_yes(rec, entry, sign=None, http_post=None, login=None, state_dir=None, said=None):
    """The checker's step, only after find_typed found the person's own typed entry (fresh, used once); said = its turns.
    A bare yes goes on only when this session's held step was shown in the reply just before it (Q4), else the person is
    told to type yes CODE. Signs the login's proof for held_yes:<code> (typed_sync_proof, door grant:<grant id>) and
    POSTs /held-yes (held_yes_body). 200: L2 and this session's held record goes; any other answer: the server's own
    line (Q3b), or L3 with none. Never prints a key or token."""
    state_dir = STATE if state_dir is None else state_dir
    if not isinstance(rec, dict) or rec.get("kind") != HELD_KIND:
        return []
    got = held_yes_kind(rec.get("prompt"))
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    code = d.get("code")
    if got is None or not isinstance(code, str) or not HELD_CODE_RE.fullmatch(code) or got[1] not in (None, code):
        return []  # not a held yes, or the typed code is not the one the hook started: nothing is signed
    if got[1] is None:
        held = _held_record(state_dir, rec.get("sid"))
        summary = held.get("summary") if held is not None and held.get("code") == code else None
        if not _held_shown(summary, said):
            return [HELD_TYPE_CODE_LINE.format(code=code, summary=summary or "the held step.")]
    typed_at = _when(entry.get("timestamp")) if isinstance(entry, dict) else None
    if typed_at is None:
        return []
    who = login if login is not None else files_login()
    if not who or not re.fullmatch(GRANT_ID_RE, str(who[1]).lower()):
        return [HELD_NOT_APPROVED_LINE]
    grant = str(who[1]).lower()
    proof = (sign or typed_sync_proof)(who[0], "grant:" + grant, grant, f"{HELD_KIND}:{code}", rec["pid"], rec["prompt"],
                                       int(typed_at * 1000), int(time.time() * 1000))
    who = None
    post = http_post or (lambda p, o: files_api("POST", p, o))
    try:
        status, body = post(HELD_YES_PATH, held_yes_body(code, rec.get("sid"), proof))[:2]
    except Exception:  # noqa: BLE001
        return [HELD_NOT_APPROVED_LINE]
    if status != 200:
        msg = body.get("message") if isinstance(body, dict) else None
        return [msg if isinstance(msg, str) and msg.strip() else HELD_NOT_APPROVED_LINE]  # Q3b: the server's own line
    held = _held_record(state_dir, rec.get("sid"))
    summary = _files_clean(body.get("summary") if isinstance(body, dict) else None, HELD_CLIP) \
        or (held or {}).get("summary") or ""
    if held is not None and held.get("code") == code:
        _drop(_held_path(state_dir, rec.get("sid")))
    return [HELD_APPROVED_LINE.format(summary=summary)]
