def _login_uninstall_step(shape, prompt):
    """Card 1: an uninstall step on an emailed-code login, done by the plugin once the checker found it typed."""
    if not start_check(shape, "login_uninstall", prompt, {}):
        return INSTALL_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Checking."), False


def tool_answer(resp):
    """The one JSON object a connector answer carries (one text block, or the object itself), else None."""
    if isinstance(resp, dict) and not ({"content", "type", "text"} & set(resp)):
        return resp
    texts = [t for t in _strings(resp, []) if t != "text"]
    # 1.0.18 real e2e: the sync answer comes as the JSON block plus a plain-text line ("This person has datastash
    # settings on..."), so the answer is the first block, when it is one JSON object
    try:
        body = json.loads(texts[0]) if texts else None
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _command_origin(v, desktop=False):
    """A plugin slash command's entry as Claude Code writes it when the person types it in an interactive session:
    origin.kind "human", no promptSource (Claude Code marks typed text "typed" and these not at all), entrypoint "cli"
    or (XLI-420) the desktop Code tab's "claude-desktop" only when the hook proved the desktop app from the process table
    (desktop; never sdk-cli or any other headless run), not meta, not a side chain. Anything else fails closed."""
    o = v.get("origin")
    return (isinstance(o, dict) and o.get("kind") == "human" and "promptSource" not in v
            and (v.get("entrypoint") == "cli" or (desktop is True and v.get("entrypoint") in DESKTOP_HOSTS))
            and v.get("turnOrigin", "human") == "human" and not v.get("isMeta") and v.get("isSidechain") is False)


def _typed_entry(rec):
    """The person's own typed entry for the command's prompt (its slash-command form too), or "not person", or None."""
    want = rec["prompt"].strip()
    deadline = time.time() + 3
    while True:
        for v in reversed(_jsonl_tail(rec["tp"], 1024 * 1024) if _transcript_ok(rec["tp"], rec["sid"]) else []):
            t = _typed_text(v)
            if t is None or v.get("promptId") != rec["pid"]:
                continue
            tag = CMD_TAG_RE.fullmatch(t)
            if tag:
                if tag.group(1) != tag.group(2):
                    return None
                t = f"/{tag.group(2)} {(tag.group(3) or '').strip()}".strip()
                if " ".join(t.split()) != " ".join(want.split()):
                    return None
                return v if _command_origin(v, rec.get("desktop") is True) else "not person"
            if t.strip() != want:
                return None
            return v if _person_origin(v, rec.get("desktop") is True) else "not person"
        if time.time() > deadline:
            return None
        time.sleep(0.2)


def note_proof(key, signer, list_id, kind, targets, prompt_id, typed_text, typed_at, iat):
    """The typed proof of an agents note, exactly as X2 checks it (src/agents/agent-notes.ts proofInput): HMAC-SHA256
    with the agent's answer key over 9 lines (the label, signer, list id, kind, the sorted target ids, prompt id, sha256
    of the typed text, typed_at, iat in ms; ids lowercased). The proof is exactly {v, agent_id, prompt_id, typed_sha256,
    typed_at, iat, mac}: the server refuses any other field."""
    typed_sha = hashlib.sha256(typed_text.encode("utf-8", "surrogatepass")).hexdigest()
    lines = [NOTE_PROOF_LABEL, signer.lower(), list_id.lower(), kind, ",".join(sorted(t.lower() for t in targets)),
             prompt_id, typed_sha, str(typed_at), str(iat)]
    mac = hmac.new(key.encode(), "\n".join(lines).encode(), hashlib.sha256).hexdigest()
    return {"v": 1, "agent_id": signer.lower(), "prompt_id": prompt_id, "typed_sha256": typed_sha, "typed_at": typed_at,
            "iat": iat, "mac": mac}


def _deny(line):
    return {"systemMessage": _plain_typed(line), "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                          "permissionDecisionReason": RELAY_AI.format(text=line)}}


def _post(line=None, ai=None, event="PostToolUse"):
    out = {"hookSpecificOutput": {"hookEventName": event, **({"additionalContext": ai} if ai else {})}}
    return dict(out, systemMessage=_plain_typed(line)) if line else out


def _final(text, event="PostToolUse"):
    """1.0.16: an install or uninstall's final result, shown as success: the person's line (systemMessage), the MCP
    tool's own result replaced by that text (so the call reads as the result, never as denied or an error), and the
    model told to reply with exactly that text."""
    out = _post(_plain_typed(text), RELAY_AI.format(text=text), event)  # 1.0.18: the plain line shows no markdown
    if event == "PostToolUse":
        out["hookSpecificOutput"]["updatedMCPToolOutput"] = [{"type": "text", "text": text}]
    return out


def _join_names(names):
    names = [show_name(n) for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def uninstall_line(done, not_removed=(), why="", waiting=(), left=()):
    """1.0.16: the one final uninstall line. done: names removed; not_removed: names datastash kept (why); waiting:
    removed, not yet cleaned up on their own computers; left: removed, files still on this computer."""
    au = autoupdate_uninstall_line() if done else None  # 1.0.17: the last agent here turns auto-update off
    tail = ([ELSEWHERE_LINE.format(names=_join_names(waiting))] if waiting else []) + [CONNECTOR_SAME_LINE] + \
        ([au] if au else [])
    if done and not not_removed and not left:
        return " ".join([UNINSTALL_AGENTS_DONE_LINE.format(names=_join_names(done)).replace(" " + CONNECTOR_SAME_LINE, "")] + tail)
    out = [UNINSTALL_PART_LINE.format(names=_join_names(done)) if done else UNINSTALL_NONE_LINE]
    if not_removed:
        out.append(NOT_REMOVED_LINE.format(names=_join_names(not_removed), why=why or "datastash refused it"))
    if left:
        out.append(LOCAL_LEFT_LINE.format(names=_join_names(left)))
    return " ".join(out + tail)
