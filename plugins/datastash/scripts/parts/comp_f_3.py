def cmd_computers(_args):
    """`datastash computers` / `datastash computer remove NAME` in a terminal: only the person's own typed line in their
    Claude Code session does this."""
    print("datastash: type dds computers, or dds computer remove NAME, in your own Claude Code session; the "
          "plugin checks you typed it. Nothing was done.")
    return 2


def cmd_remove(_args):
    """XLI-511: `datastash remove NAME` in a terminal: only the person's own typed line in their Claude Code session does
    this."""
    print("datastash: type dds remove NAME in your own Claude Code session; the plugin checks you typed it. "
          "Nothing was done.")
    return 2


def cmd_fleet_key(args):
    """`datastash fleet-key` in a terminal: only the person's own typed line in their Claude Code session does create,
    list and revoke. XLI-697: two local steps an agent may run, which touch no key text and print none: `hold-off` lifts
    the made-here hold (this computer joins at its next session start); `forget` removes this computer's fleet key, its
    outgoing and incoming copies and the hold marker (never a revoke)."""
    if list(args or []) == ["hold-off"]:
        _drop(FLEET_MADE_FILE)
        print(FLEET_HOLD_OFF_LINE)
        return 0
    if list(args or []) == ["forget"]:
        for p in (FLEET_KEY_FILE, FLEET_OUT_FILE, FLEET_IN_FILE, FLEET_MADE_FILE, FLEET_IMPORTED_FILE):
            _drop(p)
        print(FLEET_FORGET_LINE)
        return 0
    if list(args or []) == ["self"]:
        line = fleet_self_key()
        print(line)
        return 0 if line.startswith("Box key ") else 1
    print("datastash: type dds fleet-key create NAME, list or revoke NAME in your own Claude Code session; the "
          "plugin checks you typed it. Nothing was done.")
    return 2


def fleet_self_key():
    """XLI-1406: this box's own key from its live typed login (no proof), saved to fleet.key only (no copy, no hold)."""
    if not login_present() or fleet_login() is not None:
        return FLEET_NO_LOGIN_LINE
    if os.path.lexists(FLEET_KEY_FILE) or os.environ.get("DATASTASH_FLEET_KEY", "").strip():
        return FLEET_FILE_THERE_LINE
    try:
        tok = login_token()
        got = api_json("POST", FLEET_CREATE_PATH, tok, body={"self": True}, timeout=30) if tok else None
    except ApiError as e:
        return FLEET_SELF_THERE_LINE if e.status == 409 else server_refused(e.body, FLEET_FAILED_LINE)
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return FLEET_FAILED_LINE
    if got is None:
        return FLEET_NO_LOGIN_LINE
    key, name, tok = (got.get("fleet_key"), got.get("name"), None) if isinstance(got, dict) else (None, None, None)
    if not (isinstance(key, str) and re.fullmatch(FLEET_KEY_RE, key) and isinstance(name, str) and re.fullmatch(FLEET_NAME_RE, name)):
        return FLEET_FAILED_LINE
    return FLEET_SELF_SAVED_LINE.format(name=name) if fleet_key_save(FLEET_KEY_FILE, key) else FLEET_SAVE_FAILED_LINE.format(name=name)
