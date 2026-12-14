# XLI-536 P2 (component G): the ask, the typed files answers and dds files off here.
# Plan: ops/plans/xli-536-plan-v3.md sections 2.1, 2.3 item 3, 2.6 and T2; EPM 71803 (passthrough + start_check). The
# person's own typed "files yes here" / "files no" / "dds files off here" go on to the model like a typed answer or "turn
# off timers": the prompt hook starts the detached checker (start_check), which waits for the person's typed entry in the
# session transcript (find_typed) and only then signs and posts (send_files_answer). The model's own words never do.
# Every action here acts only while files-state.json says served: true.

FILES_ASK_FILE = "files-ask.json"  # the ask the last poll held: {"ask_id", "agent_name", "workbook_name", "shown"}
FILES_KINDS = ("files_yes_here", "files_no", "files_off_here")
FILES_PHRASES = {"files yes here": "files_yes_here", "files no": "files_no"}
FILES_OFF_RE = re.compile(r"(?:dds|datastash) files off here")
FILES_CLIP = 60
FILES_DEFAULT_WORKBOOK = "this workbook"
FILES_ASK_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
FILES_NOTE = "datastash note (files on this computer's Desktop)"
# The person lines (DRAFT wording from the plan, section 5, without the DRAFT mark; the owner may change each one here).
FILES_ASK_LINE = ('{agent} wants to put a file from "{workbook}" in a datastash folder on this computer\'s Desktop. '
                  "Type **files yes here** to allow it on this computer, or **files no**. Files can include private "
                  "columns (emails, phone numbers). Each of your computers asks for itself. Turn it off any time with "
                  "**dds files off here**.")  # L1
FILES_YES_LINE = ("Done. Agents can now put files in datastash on this computer's Desktop. Ask your agent to send the "
                  "file again.")  # L11
FILES_NO_LINE = "OK, nothing was sent. Files to this computer stay off."  # L12
FILES_ANSWER_FAILED_LINE = "Not saved: datastash could not save your answer just now. Type it again in a minute."  # L13
FILES_OFF_LINE = "Files to this computer are off."  # L15
FILES_NO_ASK_LINE = "No file is waiting for an answer right now."  # L18


def _files_clean(text, limit=FILES_CLIP):
    """A name the server sent, for a line the person reads: control characters, newlines and line separators removed (not
    replaced), then clipped. A name that is empty afterwards is ''."""
    if not isinstance(text, str):
        return ""
    return "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Zl", "Zp"))[:limit]


def _files_read_list(path):
    """A JSON list from a private state file, or [] (read_json answers a dict only)."""
    try:
        with open(path) as f:
            cur = json.load(f)
    except (OSError, ValueError):
        return []
    return [x for x in cur if isinstance(x, str)] if isinstance(cur, list) else []


def _files_served(state_dir):
    cur = read_json(os.path.join(state_dir, FILES_STATE_FILE), None)
    return isinstance(cur, dict) and cur.get("served") is True


def files_hold_ask(state_dir, ask):
    """Keep (or drop) the ask a poll answered. A new ask id is not shown yet; the same id keeps what it showed."""
    path = os.path.join(state_dir, FILES_ASK_FILE)
    aid = ask.get("ask_id") if isinstance(ask, dict) else None
    if not isinstance(aid, str) or not FILES_ASK_ID_RE.fullmatch(aid.lower()):
        try:
            os.unlink(path)
        except OSError:
            pass
        return
    cur = read_json(path, None)
    shown = isinstance(cur, dict) and cur.get("ask_id") == aid and cur.get("shown") is True
    write_private(path, json.dumps({"ask_id": aid, "agent_name": _files_clean(ask.get("agent_name")) or FILES_DEFAULT_AGENT,
                                    "workbook_name": _files_clean(ask.get("workbook_name")) or FILES_DEFAULT_WORKBOOK,
                                    "shown": shown}))


def _held_ask(state_dir):
    cur = read_json(os.path.join(state_dir, FILES_ASK_FILE), None)
    aid = cur.get("ask_id") if isinstance(cur, dict) else None
    return cur if isinstance(aid, str) and FILES_ASK_ID_RE.fullmatch(aid.lower()) else None


def files_show_pending(state_dir=None):
    """The person lines waiting to be shown, then forgotten: the ask line once per ask, then each saved or refused file's
    line in order. [] while files-state.json is not {"served": true}. The prompt hook and the Stop hook call it."""
    state_dir = STATE if state_dir is None else state_dir
    if not _files_served(state_dir):
        return []
    lines = []
    ask = _held_ask(state_dir)
    if ask is not None and ask.get("shown") is not True:
        lines.append(FILES_ASK_LINE.format(agent=_files_clean(ask.get("agent_name")) or FILES_DEFAULT_AGENT,
                                           workbook=_files_clean(ask.get("workbook_name")) or FILES_DEFAULT_WORKBOOK))
        write_private(os.path.join(state_dir, FILES_ASK_FILE), json.dumps(dict(ask, shown=True)))
    later = _files_read_list(os.path.join(state_dir, FILES_SHOWN_FILE))
    if later:
        write_private(os.path.join(state_dir, FILES_SHOWN_FILE), "[]")
    return lines + later


def files_kind(text):
    """The kind of the person's whole prompt when it is one of the three files phrases (case and outer spaces ignored),
    else None. Read only."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    t = " ".join(text.lower().split())
    if FILES_OFF_RE.fullmatch(t):
        return "files_off_here"
    return FILES_PHRASES.get(t)


def files_prompt_context(inp, state_dir=None):
    """The prompt hook's answer to the person's typed files phrase, or None (not one, or the server is not serving: the
    prompt goes on untouched). The prompt is passed on to the model with a note and the checker is started; this hook
    never signs, posts or forgets the ask. With no ask held, yes and no get the fixed line and nothing is started."""
    kind = files_kind(inp.get("prompt") if isinstance(inp, dict) else None)
    state_dir = STATE if state_dir is None else state_dir
    if kind is None or not _files_served(state_dir):
        return None
    data = {}
    if kind != "files_off_here":
        ask = _held_ask(state_dir)
        if ask is None:
            return {"show": FILES_NO_ASK_LINE}
        data = {"ask_id": ask["ask_id"]}
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, kind, inp.get("prompt"), data):
        return None
    what = {"files_yes_here": "allow files on this computer's Desktop", "files_no": "refuse files on this computer's Desktop",
            "files_off_here": "turn files to this computer's Desktop off"}[kind]
    return (f"{FILES_NOTE}: the person typed \"{inp.get('prompt').strip()}\" to {what}. datastash checks that they typed "
            "it, then answers for this computer and shows its own line. Do not call any tool for it, do not say it is done, "
            "and do not repeat the line. Reply in one short sentence at most.")


def send_files_answer(rec, entry, sign=None, http_post=None, login=None, state_dir=None):
    """The checker's step, only after find_typed found the person's own typed entry (fresh, used once). yes and no sign
    the login's typed proof for files_yes_here:<ask id> / files_no:<ask id> (typed_sync_proof, door grant:<grant id>) and
    POST it to /files; off here is a narrowing and sends no proof. The person lines. Never prints a key or token."""
    state_dir = STATE if state_dir is None else state_dir
    kind = rec.get("kind") if isinstance(rec, dict) else None
    if kind not in FILES_KINDS or files_kind(rec.get("prompt")) != kind or not _files_served(state_dir):
        return []
    post = http_post or (lambda p, o: files_api("POST", p, o))
    if kind == "files_off_here":
        try:
            status = post("/files", {"answer": "off_here"})[0]
        except Exception:  # noqa: BLE001
            return [FILES_ANSWER_FAILED_LINE]
        return [FILES_OFF_LINE] if status == 200 else [FILES_ANSWER_FAILED_LINE]
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    aid = d.get("ask_id")
    held = _held_ask(state_dir)
    if not isinstance(aid, str) or held is None or held.get("ask_id") != aid:
        return [FILES_NO_ASK_LINE]  # the ask is gone or changed since the prompt: nothing is signed
    typed_at = _when(entry.get("timestamp")) if isinstance(entry, dict) else None
    if typed_at is None:
        return []
    got = login if login is not None else files_login()
    if not got or not re.fullmatch(GRANT_ID_RE, str(got[1]).lower()):
        return [FILES_ANSWER_FAILED_LINE]
    answer = "yes_here" if kind == "files_yes_here" else "no"
    iat = int(time.time() * 1000)
    signer = sign or typed_sync_proof
    proof = signer(got[0], "grant:" + str(got[1]).lower(), str(got[1]).lower(), f"{kind}:{aid}", rec["pid"], rec["prompt"],
                   int(typed_at * 1000), iat)
    got = None
    try:
        status = post("/files", files_answer_body(answer, aid, proof))[0]
    except Exception:  # noqa: BLE001
        return [FILES_ANSWER_FAILED_LINE]
    if status != 200:
        return [FILES_ANSWER_FAILED_LINE]
    try:
        os.unlink(os.path.join(state_dir, FILES_ASK_FILE))
    except OSError:
        pass
    return [FILES_YES_LINE if kind == "files_yes_here" else FILES_NO_LINE]
