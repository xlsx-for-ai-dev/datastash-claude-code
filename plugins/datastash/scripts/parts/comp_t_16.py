def welcome_due(sid):
    """The person comes back: the previous prompt of this session (or the list shown since) was WELCOME_GAP or more
    ago (read before this prompt's turn_started). A session's first prompt is not (its session start showed the list)."""
    last = _mtime(_turn_path(sid)) if sid else None
    if last is None:
        return False
    shown = _mtime(_turn_path(sid, WELCOME_STAMP))
    return time.time() - max(last, shown or 0) >= WELCOME_GAP


def show_ask_answer_context(inp, text, n, answer, undo, target):
    """The person's typed answer to number n of a Show asks (or welcome-back) list: handed to the checker exactly as
    "Answer my agents" does; a wait (no instance) or an unready login is said plainly; nothing is sent from here."""
    agent = _clean(target.get("agent"), 64) or "the agent"
    wb, inst = target.get("workbook"), target.get("instance")
    if undo:
        return None
    if not (isinstance(inst, str) and re.fullmatch(GRANT_ID_RE, inst) and isinstance(wb, str)
            and re.fullmatch(GRANT_ID_RE, wb)):
        return {"show": ASK_WAIT_LINE.format(n=n, agent=agent)}
    if not answer_key_kept():
        return {"show": ANSWER_NO_KEY_LINE}
    opts = [o for o in target.get("options") or [] if isinstance(o, str)]
    if opts:
        hits = list(dict.fromkeys(o for o in opts if _fold(o) == _fold(answer)))
        if len(hits) != 1:
            return {"show": ANSWER_OPTIONS_LINE.format(n=n, agent=agent, options=", ".join(_clean(o, 80) for o in opts))}
        answer = hits[0]
    shape = hook_shape(inp)
    if shape is None or not start_check(shape, "answer", text, {"workbook": wb, "instance": inst, "answer": answer,
                                                               "agent": agent, "n": n}):
        return None
    return ANSWER_NOTE.format(note=STATUS_NOTE, n=n, agent=agent)


def _grant_path(kind, sid):
    return os.path.join(STATE, f"typed-grant-{kind}-{sid}.json")


GRANT_MAC_LABEL = "datastash-typed-grant/v1"


def _grant_key():
    """XLI-1269: the key a typed grant is signed with, the one its proof is signed with: this computer's login answer
    key, else (a connector sign-in) the session's own agent's. None when there is none. Never printed or logged."""
    try:
        login = read_answer_key()
        if login is not None and login[0]:
            return login[0]
        agent = identity_agent()
        return read_agent_answer(agent["slug"]) if agent is not None and agent.get("slug") else None
    except (Exception, SystemExit):  # noqa: BLE001
        return None


def grant_mac(kind, sid, rec):
    """XLI-1269: the grant's HMAC-SHA256 under the answer key, over the kind and session id of the one reading it and
    the record's own fields (absent ones empty), or None with no key. Only the plugin's own checker can write it."""
    key = _grant_key()
    typed = rec.get("typed") if isinstance(rec, dict) and isinstance(rec.get("typed"), dict) else {}
    if not key:
        return None
    prompt = typed.get("prompt")
    sha = hashlib.sha256(prompt.encode("utf-8", "surrogatepass")).hexdigest() if isinstance(prompt, str) else ""
    at = rec.get("at")
    fields = [GRANT_MAC_LABEL, kind, sid, typed.get("pid"), sha, typed.get("typed_at"), typed.get("step"),
              typed.get("W"), typed.get("X"), typed.get("agent"), repr(at) if isinstance(at, float) else at]
    text = "\n".join("" if f is None else str(f) for f in fields)
    return hmac.new(key.encode("utf-8"), text.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def grant_signed(kind, sid, g):
    """XLI-1269: True when g (a grant file's record) carries the mac the checker wrote for this kind and session."""
    got = g.get("mac") if isinstance(g, dict) else None
    want = grant_mac(kind, sid, g) if isinstance(got, str) else None
    return want is not None and hmac.compare_digest(got, want)


def grant_typed(kind, sid, typed=None):
    """Opens the one connector call for the person's checked typed phrase. typed: {pid, prompt, typed_at (ms)}, what the
    sync typed proof is signed over (x-live #519); kept in this private state file only for the grant's short life.
    XLI-1269: with the answer key's mac; with no key, no grant."""
    ensure_dirs()
    rec = dict({"at": time.time()}, **({"typed": typed} if typed else {}))
    mac = grant_mac(kind, sid, rec)
    if mac is not None:
        write_private(_grant_path(kind, sid), json.dumps(dict(rec, mac=mac)))


def grant_ok(kind, sid):
    g = read_json(_grant_path(kind, sid), {}) if sid else {}
    at = g.get("at") if isinstance(g, dict) else None
    return isinstance(at, (int, float)) and 0 <= time.time() - at <= GRANT_FRESH and not g.get("used") \
        and grant_signed(kind, sid, g)


def grant_use(kind, sid):
    g = read_json(_grant_path(kind, sid), {})
    if isinstance(g, dict) and g.get("at"):
        write_private(_grant_path(kind, sid), json.dumps(dict(g, used=time.time())))


def onboard_prompt_context(inp):
    """The UserPromptSubmit note for the person's typed "datastash sync" or "save my sessions", or None. Nothing is turned
    on here: the checker turns keeping on and opens the one connector call once the transcript shows the person typed it."""
    kind = onboard_phrase(inp.get("prompt") if isinstance(inp, dict) else None)
    if kind is None:
        return None
    if kind == "functions":  # only shows the list: nothing turns on, so no check
        return ONBOARD_RELAY_AI.format(text=features_post())
    if kind == "dds_stats":  # card 8b: only reads (the local counter, the server's counts): nothing turns on, so no check
        return ONBOARD_RELAY_AI.format(text=dds_stats_text())
    if kind == "asks":  # XLI-415: only reads the server's open asks: nothing turns on, so no check
        asks = _asks_read()
        sid = inp.get("session_id")
        save_asks_view(sid if isinstance(sid, str) and re.fullmatch(SID_RE, sid) else None, asks)  # "N: answer" next
        return ONBOARD_RELAY_AI.format(text=asks_text(asks))
    if kind == "dds_update":  # XLI-438: only reads the server's open lists: nothing turns on, so no check
        return ONBOARD_RELAY_AI.format(text=dds_prompt_text(inp))
    if kind == "dds_deliver":  # XLI-439: kept on the account, only after the checker sees the person typed it
        return ONBOARD_RELAY_AI.format(text=dds_deliver_prompt_text(inp))
    if kind == IMPLEMENT_KIND:  # XLI-503: one `datastash dds implement` run, only after the checker sees the person typed it
        return implement_prompt_context(inp)
    shape = hook_shape(inp)
    if kind == "chats_off":  # XLI-489: it undoes the person's choice, so the checker saves it (and opens the one call)
        now = tighten_now(shape, "chats_off", inp["prompt"]) if shape is not None else None
        if now is not None:  # XLI-518: it only stops something, so it applies at once
            return tighten_reply(ONBOARD_NOTE, now, "", "stop_chatstash")
        if shape is None or not start_check(shape, "chats_off", inp["prompt"], {}):
            return None
        return setting_check_ai(ONBOARD_NOTE, "stop saving their sessions", "stop_chatstash")
    if shape is None or not start_check(shape, "sync" if kind == "sync" else "chats", inp["prompt"], {}):
        return None
    return SYNC_TYPED_AI if kind == "sync" else CHATS_TYPED_AI


def onboard_verified(kind, sid, typed=None):
    """The checker found the person's own typed phrase (cmd_status_verify)."""
    if kind == "sync":
        record_keep_all(True, "typed")
        set_timers(True, "sync")  # owner 11-25: "the timers should be turned on with datastash sync"
        grant_typed("chats", sid, typed)  # owner 11-25: and saving their sessions (an older server's start_chatstash)
    grant_typed(kind, sid, typed)
