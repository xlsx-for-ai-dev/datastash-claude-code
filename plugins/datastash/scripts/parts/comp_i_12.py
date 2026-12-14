def _note_ok(note):
    """X2's note shape (src/agents/agent-notes.ts takeAgentNote): {note_id, run_id, kind, agent_id, sent_by}; only an
    install note the person sent counts here (an uninstall reaches an agent only as its own key's 410)."""
    return (isinstance(note, dict) and note.get("kind") == "install" and note.get("sent_by") == "person"
            and all(isinstance(note.get(k), str) and re.fullmatch(GRANT_ID_RE, note[k].lower()) for k in ("note_id", "agent_id")))


def _notes_seen_path(sid):
    return os.path.join(STATE, f"notes-seen-{sid}.json")


def result_notes(inp):
    """EPM MUST 3: install notes only from the dedicated `_meta.datastash_note` field of a datastash connector call's
    result: the hook's own tool_response when it carries `_meta`, or the result entry Claude Code writes to this
    session's transcript (its `mcpMeta._meta`, which only the MCP server sets; never the model's text, a row, a message
    or a result's text). The entry's tool_use_id must be a call of this session (not a side chain), and the connector
    must be datastash's by its configured URL (_trusted_connector), never by its name."""
    notes = []
    tr = inp.get("tool_response")
    meta = tr.get("_meta") if isinstance(tr, dict) else None
    name = str(inp.get("tool_name") or "")
    if isinstance(meta, dict) and _note_ok(meta.get(NOTE_FIELD)) and _trusted_connector(inp, name):
        notes.append(meta[NOTE_FIELD])
    sid, tp = _sid(inp), inp.get("transcript_path")
    if not sid or not isinstance(tp, str) or not _transcript_ok(tp, sid):
        return notes
    try:
        with open(tp, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 512 * 1024))
            if b'"' + NOTE_FIELD.encode() + b'"' not in f.read():
                return notes  # the common case: no note anywhere near, nothing parsed
    except OSError:
        return notes
    entries = _jsonl_tail(tp, 512 * 1024)
    calls = {}
    for v in entries:
        if v.get("type") == "assistant" and not v.get("isSidechain"):
            msg = v.get("message") if isinstance(v.get("message"), dict) else {}
            for c in msg.get("content") if isinstance(msg.get("content"), list) else []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and isinstance(c.get("id"), str):
                    calls[c["id"]] = str(c.get("name") or "")
    for v in entries:
        mm = v.get("mcpMeta")
        if v.get("type") != "user" or v.get("isSidechain") or not isinstance(mm, dict) or not isinstance(mm.get("_meta"), dict):
            continue
        msg = v.get("message") if isinstance(v.get("message"), dict) else {}
        c = msg.get("content")
        ids = [x.get("tool_use_id") for x in c if isinstance(x, dict) and x.get("type") == "tool_result"] if isinstance(c, list) else []
        call = calls.get(ids[0], "") if len(ids) == 1 and isinstance(ids[0], str) else ""
        if _note_ok(mm["_meta"].get(NOTE_FIELD)) and _trusted_connector(inp, call):
            notes.append(mm["_meta"][NOTE_FIELD])
    return notes


def _own_agent(inp):
    """This session's own agent (its local record with an agent_id; a key is not needed), or None."""
    a = identity_agent(inp)  # XLI-963: the folder's keyed agent, else the session's own install's
    return a if a is not None and not is_person(a) and isinstance(a.get("agent_id"), str) \
        and re.fullmatch(GRANT_ID_RE, a["agent_id"].lower()) else None
