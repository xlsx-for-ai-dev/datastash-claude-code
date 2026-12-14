def _chat_key_for(agent, key, sid):
    """This session's chat_key: the one held, else read now (the account's setting with it), else a new one the plugin
    makes in the server's own shape and holds (kept by the next read with ?chat_key=). (key, the account setting or None)."""
    st = None
    try:
        st = chatstash_fetch(agent, key, sid, timeout=10)
    except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError):
        pass
    held = held_chat_key(agent["slug"], sid)
    if held is None:
        held = "c-" + uuid.uuid4().hex[:16]
        _chat_put(agent["slug"], sid, key=held)
    return held, st


def chat_save_body(chat_key, turn, user, reply):
    return {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": CHAT_SAVE_TOOL, "arguments": {
        "chat_key": chat_key, "turn": turn, "user_message": user, "ai_reply": reply}}}


MCP_ACCEPT = "application/json, text/event-stream"


def _chat_job_agent(s, sid, folder):
    """The background job's agent: a folder agent (folder given; XLI-621) when this computer is signed in, the folder
    is not off and its agent is s; else the keyed agent s's local record. None when neither."""
    if folder is None:
        return conf_agent(s)
    if not isinstance(folder, str) or not os.path.isabs(folder) or not computer_cred() or is_off(folder):
        return None
    fa = computer_agent(folder)
    return dict(fa, sid=sid) if fa["slug"] == s else None


def _chat_failed(s, sid, why):
    """XLI-621: this session's last save did not go through (why), so the person is never told it is being saved."""
    try:
        _chat_put(s, sid, failed=why)
    except OSError:
        pass
    return why


def chat_auto_save(s, sid, tp, wait=CHAT_AUTO_WAIT, folder=None):
    """The background job: save this session's last exchange once. Answers what happened (a short word, for the log).
    folder: a folder agent's folder (XLI-621: saved on the computer's sign-in), None for a keyed agent."""
    agent = _chat_job_agent(s, sid, folder)
    if not chat_auto_on(agent, sid):
        return "off"
    if not _transcript_ok(tp, sid):
        return "no transcript"
    with _OutboxLock(s, f"chat-{sid}", wait=False) as held:
        if held is None:
            return "busy"  # another hook's job is saving this session now
        if wait:
            time.sleep(wait)
        ex = last_exchange(tp, bot=folder is not None and bot_here(folder) is not None)
        if ex is None:
            return "nothing new"
        pid, user, reply = ex
        turn, done = _chat_turn(s, sid, pid)
        if done:
            return "saved already"
        key = _chat_cred(agent)
        if key is None:
            return _chat_failed(s, sid, "no key")
        ck, st = _chat_key_for(agent, key, sid)
        if st is not None and st.get("state") == "off":
            return _chat_failed(s, sid, "account off")
        body = chat_save_body(ck, turn, user, reply)
        if folder is None and outbox_entries(s):  # behind kept writes: in line, in order
            outbox_put(s, "POST", MCP_PATH, body, "behind kept writes", accept=MCP_ACCEPT)
            _chat_saved(s, sid, pid)
            outbox_send(s)
            return "kept"
        try:
            _st, _ct, text = http("POST", MCP_PATH, key=key, body=body, timeout=60, accept=MCP_ACCEPT)
        except ApiError as e:
            why = unreachable(e)
            if why is None:
                log(s, f"chat save: refused (HTTP {e.status} {_code(e)})")
                _chat_saved(s, sid, pid)  # a refusal is not sent again
                return _chat_failed(s, sid, "refused")
            if folder is not None:  # XLI-621: a folder agent has no outbox yet (XLI-612): not saved, tried again next turn
                return _chat_failed(s, sid, "not saved (offline)")
            outbox_put(s, "POST", MCP_PATH, body, why, accept=MCP_ACCEPT)
        except (urllib.error.URLError, httpclient.HTTPException, OSError) as e:
            if folder is not None:
                return _chat_failed(s, sid, "not saved (offline)")
            outbox_put(s, "POST", MCP_PATH, body, unreachable(e) or "no answer", accept=MCP_ACCEPT)
        else:
            _chat_saved(s, sid, pid)
            refused = _mcp_refusal(text)
            if refused is not None:
                log(s, f"chat save: refused by datastash ({refused})")
                return _chat_failed(s, sid, "refused")
            _chat_put(s, sid, failed=None)
            return "saved"
        _chat_saved(s, sid, pid)
        return "kept"


def _mcp_refusal(text):
    """The code of a tools/call answer datastash marked isError (a short word), else None."""
    try:
        if text.lstrip().startswith(("event:", "data:")):
            text = "\n".join(x[5:].strip() for x in text.splitlines() if x.startswith("data:"))
        res = json.loads(text).get("result") or {}
    except (ValueError, AttributeError):
        return None
    if not isinstance(res, dict) or not res.get("isError"):
        return None
    try:
        blocks = [c.get("text") for c in res.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
        code = json.loads(blocks[0]).get("code") if blocks else None
    except (ValueError, AttributeError):
        code = None
    return re.sub(r"[^A-Za-z0-9_\-]", "", str(code or "error"))[:60]


def conf_agent(s):
    """The agent record of slug s on this computer (with its slug), or None."""
    if not isinstance(s, str) or not re.fullmatch(r"[a-z0-9\-]{1,64}", s):
        return None
    a = read_json(conf_path(s), None)
    return dict(a, slug=s) if isinstance(a, dict) and isinstance(a.get("agent_id"), str) else None


def cmd_chat_save(args):
    """Internal (started by the Stop and prompt hooks, detached): chat-save <slug> <session id> <transcript> [folder]
    (folder: a folder agent's, saved on the computer's sign-in; XLI-621)."""
    if len(args) not in (3, 4) or not re.fullmatch(SID_RE, args[1]):
        return 1
    try:
        log(args[0] if re.fullmatch(r"[a-z0-9\-]{1,64}", args[0]) else "status",
            "chat save: " + chat_auto_save(args[0], args[1], args[2], folder=args[3] if len(args) == 4 else None))
    except Exception as e:  # noqa: BLE001 — a background job; never in the session's way
        log("status", f"chat save: {type(e).__name__}")
    return 0
