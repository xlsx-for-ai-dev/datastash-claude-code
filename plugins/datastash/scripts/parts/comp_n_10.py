def onboard_tool(inp):
    """PreToolUse / PostToolUse of the connector's sync start and start_chatstash (the hook output), else None."""
    kind = _sync_call(inp)
    if kind is None:
        return None
    event, sid = inp.get("hook_event_name"), _sid(inp)
    if event == "PreToolUse":
        deadline = time.time() + 6  # well inside the hook's timeout: a timed-out hook would let the call through
        while sid and _checks_pending(sid, (kind,)) and time.time() < deadline:
            time.sleep(0.2)
        if sid and grant_ok(kind, sid):
            signed = sync_typed_input(inp, kind, sid)  # x-live #519: the person's typed yes rides on the call
            if signed is None:
                return None  # the call goes out as sent; the server says what it needs
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": signed}}
        line = {"sync": SYNC_NOT_TYPED_LINE, "chats": CHATS_NOT_TYPED_LINE, "timers": TIMERS_NOT_TYPED_LINE}.get(
            kind, PERSON_ONLY_LINE)  # XLI-489: an off the person did not type is refused the same way
        return {"systemMessage": _plain_typed(line), "hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": (
                f"{ONBOARD_NOTE}: refused: the person did not type it. Never change this yourself. Say only: \"{line}\"")}}
    if event != "PostToolUse" or not sid or not grant_ok(kind, sid):
        return None
    body = tool_answer(inp.get("tool_response"))
    if not isinstance(body, dict) or body.get("error") or body.get("code"):
        return None  # the connector's own answer says what went wrong
    grant_use(kind, sid)
    timers_server_said(body)  # the server's own word that it takes the timers standing yes (TIMERS_SERVER_CONTRACT)
    if kind in ("timers", "timers_off", "chats_off"):
        return None  # the model says its line, as its note asked (an off: the checker already saved it here)
    if kind == "sync":
        record_sync_on()
        if body.get("sessions") == "on":  # x-live #519: the typed start turned session saving on too (no second call)
            record_sessions(True)
            grant_use("chats", sid)
        hours_wait()  # owner 11-25: up to 15 s, less when the counter is done; never longer
        onboard_set(sid, "status")
        then = SYNC_THEN_CHATS_AI if grant_ok("chats", sid) else ""
        return _post(None, then + ONBOARD_RELAY_AI.format(text=SYNCED_LINE))
    record_sessions(True)
    if onboard_state(sid).get("stage") == "status":
        return None  # the call datastash sync opened: the reply is still the Synced line the plugin gave after start
    return _post(None, ONBOARD_RELAY_AI.format(text=SESSIONS_ON_LINE))
