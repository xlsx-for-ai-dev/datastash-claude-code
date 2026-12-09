def chat_told(s, sid, told):
    """Records that this session was shown the chatstash note `told` (after it was shown). Never in the way."""
    try:
        _chat_put(s, sid, told=told)
    except OSError:
        pass


def _datastash_call(inp, name):
    return _trusted_connector(inp, name)


def chat_key_binding(inp, args):
    """PreToolUse of a datastash connector's chat_save: args with chat_key set to the key the plugin holds for this
    session (any chat_key the AI sent is replaced; read now when none is held yet), or None when nothing changes."""
    if not isinstance(inp, dict) or inp.get("hook_event_name") != "PreToolUse" or not isinstance(args, dict):
        return None
    name = str(inp.get("tool_name") or "")
    sid = _sid(inp)
    if not CHAT_SAVE_RE.fullmatch(name) or not sid or not _datastash_call(inp, name):
        return None
    own = _chat_own(inp)
    if own is None:
        return None
    held = held_chat_key(own["slug"], sid)
    if held is None:
        try:
            chatstash_fetch(own, _chat_cred(own), sid, timeout=5)
        except (ApiError, urllib.error.URLError, httpclient.HTTPException, OSError, ValueError):
            return None
        held = held_chat_key(own["slug"], sid)
    if held is None:
        return None
    out = dict(args, chat_key=held)
    return out if out != args else None


def _swap(v, old, new):
    if isinstance(v, str):
        return v.replace(old, new)
    if isinstance(v, list):
        return [_swap(x, old, new) for x in v]
    if isinstance(v, dict):
        return {k: _swap(x, old, new) for k, x in v.items()}
    return v


def chat_key_hidden(inp):
    """PostToolUse of a datastash connector call: its output with this session's held chat_key taken out, or None."""
    name = str(inp.get("tool_name") or "")
    sid, tr = _sid(inp), inp.get("tool_response")
    if inp.get("hook_event_name") != "PostToolUse" or not sid or tr is None or not _datastash_call(inp, name):
        return None
    own = _own_agent(inp) or _chat_folder_sess(inp)
    held = held_chat_key(own["slug"], sid) if own else None
    if held is None or held not in json.dumps(tr, ensure_ascii=False):
        return None
    return _swap(tr, held, CHAT_KEY_HIDDEN)
