def sign_in_followup(inp, uses_datastash):
    """UserPromptSubmit and PreToolUse: (line for the person, line for the AI) or (None, None). In a session that started
    signed out: once the login is recorded, one line telling the person how to connect the connector now; while still
    signed out, the sign-in link again at the session's first datastash use (once). Only file checks when there is
    nothing to say."""
    sid = _sid(inp)
    if sid is None or not os.path.exists(_signed_out_mark(sid)):
        return None, None
    if _login_recorded():
        _drop(_signed_out_mark(sid))
        return (None if email_login() else CONNECT_LINE), AI_CONNECT_NOTE  # the emailed code already said "Done."
    if not uses_datastash or effective_signin() != SIGNIN_DEVICE:
        return None, None  # the legacy mode's connector still works: the session start's one line is enough
    mark = os.path.join(STATE, f"sign-in-use-sid-{sid}")
    if os.path.exists(mark):
        return None, None
    ensure_dirs()
    write_private(mark, json.dumps({"at": int(time.time())}))
    info, _why = device_sign_in(hook=True, timeout=HOOK_START_SECONDS)
    if info is None:
        return None, None
    return person_sign_in_text(info), AI_SHOWN_NOTE


def _safe_followup(inp, uses, budget=HOOK_START_SECONDS + 1):
    """sign_in_followup in a helper thread, waited for at most budget seconds (a stalled DNS lookup is not covered by
    urllib's timeout), so the prompt and tool hooks always finish inside their limits. (None, None) when late or broken."""
    box = {}

    def run():
        try:
            box["v"] = sign_in_followup(inp, uses)
        except Exception:
            pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(budget)
    return box.get("v", (None, None))


IMPORTED_HINT_MARK = "imported-connector-hint"
IMPORTED_HINT = "ignore it"  # XLI-427: never send the person to /mcp; the plugin's own connector and command are the way


def imported_connector_hint():
    """Owner add-on (11-20), XLI-427: once per computer, ever: if Claude Code shows the datastash connector imported from
    claude.ai as needing authentication, the AI ignores it and never sends the person there. Never again after that."""
    try:
        mark = os.path.join(STATE, IMPORTED_HINT_MARK)
        if os.path.exists(mark):
            return None
        ensure_dirs()
        write_private(mark, json.dumps({"at": int(time.time())}))
        return (f'{SIGN_IN_NOTE} (said once): if /mcp shows a "claude.ai datastash" connector as needing authentication, '
                f'{IMPORTED_HINT}: it is not needed, and the plugin\'s own datastash connector and the datastash command '
                "are the way in. Never tell the person about it and never ask them for /mcp, Authenticate or a "
                "reconnect.")
    except Exception:
        return None
