def undo_phrase(text):
    """XLI-388: n for the person's whole prompt "undo N", else None."""
    if not isinstance(text, str) or len(text) > 200:
        return None
    m = UNDO_RE.fullmatch(_phrase(text))
    return int(m.group(1)) if m else None


def _fold(v):
    """As the server folds an answer against an option (NFKC, trimmed, lower case)."""
    return unicodedata.normalize("NFKC", v).strip().lower() if isinstance(v, str) else ""


def person_answer_context(inp, text, n, answer, undo, target, view):
    """XLI-388: the prompt hook's answer to a typed answer on one of datastash's own asks (a stalled hand-off, a stuck
    ask) or a typed "undo N" on a default taken, numbered in this session's fresh list. Handed to the checker exactly as
    a plain ask's answer is (the transcript proves the person typed it; the checker signs it); never sent from here."""
    kind = target.get("person_ask")
    agent = _clean(target.get("agent"), 64) or "the agent"
    wb, inst = view.get("workbook_id"), target.get("instance")
    if not (kind in PERSON_ASK_KINDS and isinstance(inst, str) and re.fullmatch(GRANT_ID_RE, inst.lower())
            and isinstance(wb, str) and re.fullmatch(GRANT_ID_RE, wb.lower()) and answer_key_kept()):
        return None  # as for a plain ask without the answer key: the prompt goes on as an ordinary one
    if kind == "default":
        if not undo:
            return {"show": UNDO_ONLY_LINE.format(n=n, agent=agent)}
        shape = hook_shape(inp)
        if shape is None or not start_check(shape, "undo_default", text, {"workbook": wb, "instance": inst, "agent": agent,
                                                                        "n": n}):
            return None
        return UNDO_NOTE.format(note=STATUS_NOTE, n=n, agent=agent)
    if undo:
        return None  # "undo N" is only for a default taken: an ordinary prompt
    opts = [o for o in target.get("options") or [] if isinstance(o, str)]
    allowed = opts + [target["to"]] if kind == "handoff" and isinstance(target.get("to"), str) else opts
    t = _phrase(text).replace("\u2019", "'")
    words = not (DO_RE.fullmatch(t) or ANSWER_NO_RE.fullmatch(t))  # only "N: <text>" names an option or gives words
    hits = list(dict.fromkeys(o for o in allowed if _fold(o) == _fold(answer))) if words else []
    free = kind == "stuck" and target.get("stuck") in ("circle", "chatter")
    if len(hits) == 1:
        answer = hits[0]
    elif free and words and not hits:
        answer = answer.strip()
    else:
        line = PERSON_OPTIONS_WORDS_LINE if free else ANSWER_OPTIONS_LINE
        return {"show": line.format(n=n, agent=agent, options=", ".join(_clean(o, 80) for o in opts))}
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, "answer", text, {"workbook": wb, "instance": inst, "answer": answer,
                                                               "agent": agent, "n": n, "person_ask": kind}):
        return None
    return ANSWER_NOTE.format(note=STATUS_NOTE, n=n, agent=agent)


def typed_answer_context(inp, text):
    """The prompt hook's answer to a typed answer phrase on an ask of this session's fresh list, or None (not one: the
    prompt goes on as before). A plain ask with the answer key kept: handed to the checker and passed through to the AI
    with a note (a blocked prompt is never in the transcript, so it could never be proved). Else the "do N" answer and
    the site line; nothing is sent."""
    undo = undo_phrase(text)
    got = answer_phrase(text) if undo is None else (undo, TYPED_UNDO_DEFAULT_ANSWER)
    if got is None:
        return None
    n, answer = got
    sid = inp.get("session_id") if isinstance(inp.get("session_id"), str) and re.fullmatch(SID_RE, inp.get("session_id")) else None
    view = read_view(sid)
    target = (view or {}).get("numbers", {}).get(str(n))
    if isinstance(target, dict) and target.get("show_ask"):
        return show_ask_answer_context(inp, text, n, answer, undo is not None, target)  # XLI-415: from the Show asks list
    if isinstance(target, dict) and target.get("person_ask") and not target.get("lookup"):
        return person_answer_context(inp, text, n, answer, undo is not None, target, view)  # XLI-388
    if undo is not None or not isinstance(target, dict) or not target.get("ask") or target.get("lookup"):
        return None
    agent = _clean(target.get("agent"), 64)
    wb, inst = view.get("workbook_id"), target.get("instance")
    if not (target.get("plain") is True and isinstance(inst, str) and re.fullmatch(GRANT_ID_RE, inst.lower())
            and isinstance(wb, str) and re.fullmatch(GRANT_ID_RE, wb.lower()) and answer_key_kept()):
        return None  # M1: not answered from here; the prompt goes on exactly as in 0.9.8
    opts = target.get("options")
    if isinstance(opts, list) and opts:
        hits = [o for o in opts if isinstance(o, str) and o.strip().lower() == answer.strip().lower()]
        if len(hits) != 1:
            return {"show": ANSWER_OPTIONS_LINE.format(n=n, agent=agent, options=", ".join(_clean(o, 80) for o in opts))}
        answer = hits[0]
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, "answer", text, {"workbook": wb, "instance": inst, "answer": answer,
                                                               "agent": agent, "n": n}):
        return None
    return ANSWER_NOTE.format(note=STATUS_NOTE, n=n, agent=agent)


def _keep_norm(text):
    t = re.sub(r"[\u2018\u2019`]", "'", text.lower())
    t = re.sub(r"\bagent(?:'s|s'|s)(?=\W|$)", "agents", t)
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", t)).strip()


def keep_phrase(text):
    """True when the person's whole prompt is the keep phrase (forgiving: case, punctuation, quotes, "my agent's" /
    "my agents'", a trailing period)."""
    if not isinstance(text, str) or len(text) > 200 or text.strip().count("\n") > 2:  # XLI-518: two lines are one
        return False
    return _keep_norm(text) in (_keep_norm(KEEP_PHRASE), _keep_norm(KEEP_PHRASE_DDS))


BACK_ON_NOTE = ('{note}: the person typed "put {name} back on datastash". The plugin checks it was typed by them, '
                "then puts that folder back on and its agent joins again; the person allows it on {url}. Tell the person "
                "that in one plain line. Never register an agent or get a key yourself.")
ADD_NOTE = ('{note}: the person typed "add {name}". The plugin checks it was typed by them, then that folder\'s agent '
            "joins datastash; the person allows it on {url}. Tell the person that in one plain line. Never register an "
            "agent or get a key yourself.")
KEEP_NOTE = (f"{STATUS_NOTE}: the person typed \"{KEEP_PHRASE}\". The plugin checks it was typed by them. Run "
             "`datastash keep --on` once now and do what it prints.")


def own_status_missing(here, me):
    """(agent, True) when keeping is on for this folder and its agent has no saved status from this computer yet;
    (None, True) when keeping is on and this folder has no agent yet; else (agent or None, False)."""
    if main_root(os.path.realpath(here)) is not None or is_off(here):
        return None, False
    if computer_cred():  # XLI-556: this folder's agent is datastash's folder agent (no register, no key here)
        agent = computer_agent(here)
        if not consent_for(here):
            return agent, False
        return agent, not os.path.exists(_written_path(agent["slug"]))
    try:
        agent = agent_for(here, me=me)
    except Exception:
        agent = None
    if agent is None:
        return None, keep_state() == "yes"
    if is_person(agent) or not consent_for(linked_folder(agent, here)):
        return agent, False
    return agent, not os.path.exists(_written_path(agent["slug"]))


SEED_NOTE = ("Keeping is on and this agent has no saved status yet: in this same turn, answer the person with your own "
             "status from what you already know in this session, and save it by piping it to `datastash status-set -` "
             "(datastash-agent skill, \"Your status line\"; register first if this folder has no agent, "
             "\"Self-registration\"), then run `datastash status --all` and show the person what it prints, as it is.")
SEED_NOTE_COMPUTER = ("Keeping is on and this agent has no saved status yet: in this same turn, answer the person with "
                      "your own status from what you already know in this session, and save it by piping it to "
                      "`datastash status-set -` (datastash-agent skill, \"Your status line\"; this folder is already its "
                      "agent on this computer's sign-in: never register or get a key), then run `datastash status --all` "
                      "and show the person what it prints, as it is.")


def seed_note():
    """SEED_NOTE for this computer: on the computer's sign-in the folder is its agent, so it never says register."""
    return SEED_NOTE_COMPUTER if computer_cred() else SEED_NOTE
