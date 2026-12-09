def signin_ask_due(inp):
    """XLI-530 (review 2, XPM ruling 1): True when this session start shows the one fixed ask: a computer that is not
    signed in (no login here, no agent with its own key, no connector sign-in seen), from local files only, so never
    waiting on the background check or its age. Not on a compaction (the same session going on): once per session."""
    if isinstance(inp, dict) and inp.get("source") == "compact":
        return False
    if login_present() or _keyed_agents() or HOOK_SIGN_IN:  # HOOK_SIGN_IN: the old hook sign-in (off) owns the start
        return False
    try:
        if isinstance(inp, dict) and keyed_agent_here(project_of(inp), me=this_session(inp)):
            return False  # XLI-385 item 4: this folder's agent works on its own key
    except Exception:  # noqa: BLE001
        pass
    return signin_known() != "in"


DECLINE_RE = re.compile(r"\s*not now[.!]?\s*", re.I)  # XLI-530 (review 2): no to the ask, for now
DECLINED_LINE = "OK, not now. To sign in later, type **dds sync you@email.com**."


def decline_of(text, sid):
    """XLI-530 (review 2, ruling 1): "not now" typed while this session's ask is open (and no code request is waiting on
    it): ends the window, so later prompts here are ordinary; the ask shows again at the next session start."""
    return isinstance(text, str) and len(text) <= 40 and DECLINE_RE.fullmatch(text) is not None and signin_asked(sid)


def close_signin_ask(sid):
    if isinstance(sid, str) and re.fullmatch(SID_RE, sid):
        _drop(_signin_ask_path(sid))


def bare_email_of(text, own=None, sid=None):
    """XLI-530 item 3: the person's whole prompt is just an email, on a computer nothing here signs in, within 10 minutes
    after the plugin asked this session for it (review ruling 2): that email, lower case, else None. Outside that window,
    or on a signed-in computer, an email alone is an ordinary message; dds sync EMAIL works at any time."""
    m = BARE_EMAIL_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 300 else None
    if not m or not signin_asked(sid) or not not_signed_in(own):
        return None
    return m.group(1).strip().lower()
