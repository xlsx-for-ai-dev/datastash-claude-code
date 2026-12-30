# XLI-1131 (XLI-1128b, component G): the person's typed yes to a held step, from their own Claude Code session.
# Plan: ops/plans/xli-1128-plan.md part 1128b (Behaviour 2-5), R11; EPM 72753 rules 1-3, EPM 72795; owner 12-16: "a yes in
# a terminal works. period." A datastash call answered person_approval_needed with a held_code: the person sees what the
# step does (L1) and this session keeps the code. The person's own typed "yes" (or "yes CODE") goes on to the model like
# "files yes here": the prompt hook starts the checker (start_check), which waits for the person's typed entry in the
# transcript (find_user_turn: any user turn counts, whoever typed it) and only then signs held_yes:<code> with the login's answer key and POSTs it (send_held_yes). The
# model's own words, tool output, notifications, agent, inbox and loop lines never do.

HELD_KIND = "held_yes"
HELD_YES_PATH = "/held-yes"  # the device API: POST /api/v1/device/held-yes (x-live src/agents/held-yes-routes.ts)
HELD_BARE_WINDOW = 600  # R11: a bare yes needs this session's held record under 10 minutes old
HELD_CODES_WINDOW, HELD_CODES_MAX = 1800, 20# reset R3 (Q3): the codes this session recorded, 30 minutes, newest 20
HELD_POST_WAIT = 75  # reset R2: files_api's 70 s POST + 5: an older held_yes pending file is a dead checker's leftover
HELD_CLIP = 300
HELD_VERIFY_WAIT = HELD_BARE_WINDOW  # XLI-1301: a mid-turn yes is written only when the running call ends (seen 242 s late); look as long as a bare yes counts
HELD_RESEND_WAIT = 10  # XLI-1301: the AI's re-send waits this long at most (the PreToolUse hook's timeout is 15 s)
HELD_OWN_LINE_BOUND = 15  # XLI-1301: a same-turn user entry written this much before the hook is the hook's own line
HELD_UNCONFIRMED_LINE = "not approved: datastash could not confirm that you typed that yes. Nothing was done. Type yes again."  # DRAFT until XLI-1129
HELD_STILL_CHECKING = "datastash is still checking the person's yes. Wait for its approved line, then send this call again, once."
HELD_TIMER_SOURCES = ("loop", "scheduled", "cron", "timer", "task_notification")
HELD_PASTE_MARKS = ("textNotTyped", "fromAnotherSession", "fromConnector")  # C1: pasted and Remote Control count
HELD_YES_RE = re.compile(
    r"(?:yes|y|ok|okay|yep|yeah|yup|sure|yes please|go ahead|do it|approved?)|yes ([0-9a-f]{6})")
HELD_EDGE_RE = re.compile(r"""^[\s"'.!,;:]+|[\s"'.!,;:]+$""")  # outer quotes and trailing punctuation do not matter
HELD_CODE_RE = re.compile(r"[0-9a-f]{6}")
HELD_TOOL_RE = re.compile(r"mcp__[A-Za-z0-9_\-]*datastash[A-Za-z0-9_\-]*__ledger_[a-z_]+")  # a datastash connector call
HELD_NOTE = "datastash note (held step)"
# The person lines (DRAFT until the owner or XLI-1129; shown after "datastash: ").
HELD_LINE = "{summary} Type yes."  # L1
HELD_APPROVED_LINE = "approved: {summary}"  # L2
HELD_NOT_APPROVED_LINE = "not approved: no step is waiting for your yes, or it ran out. Nothing was done."  # L3
HELD_NOT_HERE_LINE = "not approved: {code} is not a step held in this session. Nothing was done."  # reset R3 (Q2)


def held_yes_kind(text):
    """(HELD_KIND, code or None) when the whole prompt, outer spaces and case ignored, is a bare yes (yes, y, ok, okay, yep, yeah, yup, sure, yes please, go ahead, do it, approve) or "yes <6 hex>",
    trailing punctuation and quotes ignored; else
    None (EPM 72753 rule 1: a yes inside a longer prompt does not count). Read only."""
    if not isinstance(text, str) or len(text) > 40:
        return None
    m = HELD_YES_RE.fullmatch(HELD_EDGE_RE.sub("", text.lower()))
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


def _held_codes(state_dir, sid):
    """Reset R3: {code: {at, summary}} this session recorded, under 30 minutes old, the newest 20."""
    path = _held_path(state_dir, sid)
    cur = read_json(path, None) if path else None
    codes = cur.get("codes") if isinstance(cur, dict) and isinstance(cur.get("codes"), dict) else {}
    now = time.time()
    keep = [(c, v) for c, v in codes.items() if isinstance(c, str) and HELD_CODE_RE.fullmatch(c) and isinstance(v, dict)
            and isinstance(v.get("at"), (int, float)) and 0 <= now - v["at"] < HELD_CODES_WINDOW]
    return dict(sorted(keep, key=lambda cv: cv[1]["at"])[-HELD_CODES_MAX:])


def _held_known(state_dir, sid, code):
    """Reset R3: this session recorded this code (its codes, or the newest record's code)."""
    rec = _held_record(state_dir, sid)
    return code in _held_codes(state_dir, sid) or (rec is not None and rec["code"] == code)


def held_pending(sid):
    """Reset R2: this session's held_yes check is still pending (until the door answered), and young enough to be a live
    checker (HELD_VERIFY_WAIT + the POST's 75 s); an older file is a killed checker's leftover and is not waited on."""
    for n in os.listdir(STATE):
        if n.startswith("status-pending-"):
            r = read_json(os.path.join(STATE, n), {}) or {}
            if r.get("sid") == sid and r.get("kind") == HELD_KIND and isinstance(r.get("at"), (int, float)) \
                    and 0 <= time.time() - r["at"] < HELD_VERIFY_WAIT + HELD_POST_WAIT:
                return True
    return False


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
    codes = _held_codes(state_dir, inp.get("session_id"))
    codes.pop(code, None)
    codes[code] = {"at": time.time(), "summary": summary}
    write_private(path, json.dumps({"code": code, "at": time.time(), "summary": summary,
                                    "codes": dict(list(codes.items())[-HELD_CODES_MAX:])}))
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
    if code is None:  # XLI-1284 F2: a bare yes takes every step this session has waiting (oldest first)
        rec = _held_record(state_dir, inp.get("session_id"))
        if rec is None or not 0 <= time.time() - rec["at"] < HELD_BARE_WINDOW:
            return None
        now = time.time()  # N3: only steps the server can still hold (its 10-minute life)
        codes = [c for c, v in _held_codes(state_dir, inp.get("session_id")).items() if now - v["at"] < HELD_BARE_WINDOW] or [rec["code"]]
        data = {"codes": codes}
    elif not _held_known(state_dir, inp.get("session_id"), code):
        return {"show": HELD_NOT_HERE_LINE.format(code=code)}  # reset R3 (Q2): no check, the plugin's own line
    else:
        data = {"codes": [code]}
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, HELD_KIND, inp.get("prompt"), data):
        return None
    return (f"{HELD_NOTE}: the person typed \"{inp.get('prompt').strip()}\" to approve what is held. datastash "
            "checks that they typed it, then sends their yes and shows its own line. If it shows approved, send each held call "
            "again, once (datastash holds those calls until its check ends). Never type or send yes "
            "yourself, and do not say it is done. Reply in one short sentence at most.")


def send_held_yes(rec, entry, sign=None, http_post=None, login=None, state_dir=None):
    """The checker's step, only after find_user_turn found the person's user turn (fresh, used once). XLI-1284: the yes
    approves every held step the hook listed (data["codes"]): one proof per code, signed for held_yes:<code> from this
    one prompt, each POSTed to /held-yes (held_yes_body). One line per step: L2 when approved, else the server's own
    line (Q3b) or L3. Approved codes leave this session's record. Never prints a key or token."""
    state_dir = STATE if state_dir is None else state_dir
    if not isinstance(rec, dict) or rec.get("kind") != HELD_KIND:
        return []
    got = held_yes_kind(rec.get("prompt"))
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    codes = [c for c in (d.get("codes") or [d.get("code")]) if isinstance(c, str) and HELD_CODE_RE.fullmatch(c)][:HELD_CODES_MAX]
    if got is None or not codes or got[1] not in (None, codes[0]):
        return []  # not a held yes, or the typed code is not the one the hook started: nothing is signed
    typed_at = _when(entry.get("timestamp")) if isinstance(entry, dict) else None
    if typed_at is None:
        return []
    who = login if login is not None else files_login()
    if not who or not re.fullmatch(GRANT_ID_RE, str(who[1]).lower()):
        return [HELD_NOT_APPROVED_LINE]
    grant, sid, out = str(who[1]).lower(), rec.get("sid"), []
    post = http_post or (lambda p, o: files_api("POST", p, o, error_answer=True))  # reset R1: the server's answer too
    for code in codes:
        if not _held_known(state_dir, sid, code):
            out.append(HELD_NOT_HERE_LINE.format(code=code))
            continue
        proof = (sign or typed_sync_proof)(who[0], "grant:" + grant, grant, f"{HELD_KIND}:{code}", rec["pid"], rec["prompt"],
                                           int(typed_at * 1000), int(time.time() * 1000))
        try:
            status, body = post(HELD_YES_PATH, held_yes_body(code, sid, proof))[:2]
        except Exception:  # noqa: BLE001
            out.append(HELD_NOT_APPROVED_LINE)
            continue
        if status != 200:
            msg = _files_clean(body.get("message") if isinstance(body, dict) else None, HELD_CLIP)  # Q1: cleaned, clipped
            out.append(msg if msg.strip() else HELD_NOT_APPROVED_LINE)  # Q3b: the server's own line
            continue
        held, codes_now = _held_record(state_dir, sid), _held_codes(state_dir, sid)
        summary = _files_clean(body.get("summary") if isinstance(body, dict) else None, HELD_CLIP) \
            or (codes_now.get(code) or {}).get("summary") or (held or {}).get("summary") or ""
        codes_now.pop(code, None)  # only the approved code leaves; the newest record too when it was this one
        left = dict(held, codes=codes_now) if held is not None and held.get("code") != code else {"codes": codes_now}
        if left == {"codes": {}}:
            _drop(_held_path(state_dir, sid))
        else:
            write_private(_held_path(state_dir, sid), json.dumps(left))
        out.append(HELD_APPROVED_LINE.format(summary=summary))
    return out


def _user_turn_ok(v):
    """XLI-1284 C1: the entry is a human user turn, whoever typed it (typed, pasted, Remote Control): origin.kind human,
    not a timer source, and none of the host-written or rewritten marks (the paste and connector marks do not refuse)."""
    o = v.get("origin")
    return isinstance(o, dict) and o.get("kind") == "human" and v.get("promptSource") not in HELD_TIMER_SOURCES \
        and not any(v.get(k) not in (None, False) for k in NOT_TYPED_MARKS if k not in HELD_PASTE_MARKS)


def _held_midturn(v, prompt):
    """XLI-1301: a yes the person typed while a tool call was running. Claude Code writes it as one "queued_command"
    attachment (no user entry) once that call ends. The person's own only with origin.kind human, humanTurn, commandMode
    "prompt", exactly this text, an id of its own, and none of the not-typed marks (paste and Remote Control count, C1)."""
    a = v.get("attachment") if v.get("type") == "attachment" and not v.get("isSidechain") else None
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
        return False
    o = a.get("origin")
    marks = [k for k in NOT_TYPED_MARKS if k not in HELD_PASTE_MARKS]
    return (isinstance(o, dict) and o.get("kind") == "human" and a.get("humanTurn") is True
            and isinstance(a.get("prompt"), str) and a["prompt"].strip() == prompt.strip()
            and isinstance(a.get("source_uuid"), str)
            and not any(d.get(k) not in (None, False) for d in (v, a) for k in marks))


def find_user_turn(tp, pid, prompt, at=None, sid=None):
    """XLI-1284 C1: (entry, turns) when the session transcript holds a human user turn with exactly this text for this
    prompt id, or (a yes typed while Claude Code was busy, as find_typed) a "queued" one under another prompt id written
    within -5..+30 s of the hook (at). XLI-1301: also a mid-turn yes (a queued_command attachment, _held_midturn). A
    same-turn entry that is not this hook's own line (written over 15 s before the hook, or its id already used in this
    session, sid) gives way to the newest queued line, and a used line is skipped. Never AI text, a tool result, a task
    notification, a teammate or inbox message, a loop or scheduled prompt. Else None."""
    entries = _jsonl_tail(tp, 1024 * 1024)
    used = read_json(_typed_used_path(sid), {}).get("ids") if sid else None
    used = used if isinstance(used, list) else []
    for i in range(len(entries) - 1, -1, -1):
        v = entries[i]
        txt = _typed_text(v)
        if txt is None or v.get("promptId") != pid or txt.strip() != prompt.strip():
            continue
        w = _when(v.get("timestamp"))
        if at is not None and w is not None and (w < at - HELD_OWN_LINE_BOUND or pid in used):
            break  # an older same-text line of this turn: the newest human-typed entry wins
        return (v, _said_turns(entries, i)) if _user_turn_ok(v) else None
    for i in range(len(entries) - 1, -1, -1):  # the queued line, written under a new prompt id or as an attachment
        v = entries[i]
        if at is None or typed_id(v) in used:
            continue
        if _held_midturn(v, prompt):
            a = v["attachment"]
            w = _when(v.get("timestamp")) if v.get("timestamp") else _when(a.get("timestamp"))
            if w is not None and -5 <= w - at <= 30:
                return v, _said_turns(entries, i)
            continue
        txt = _typed_text(v)
        if txt is None or txt.strip() != prompt.strip() or v.get("promptSource") != "queued" or not _user_turn_ok(v):
            continue
        w = _when(v.get("timestamp"))
        if w is not None and -5 <= w - at <= 30:
            return v, _said_turns(entries, i)
    return None
