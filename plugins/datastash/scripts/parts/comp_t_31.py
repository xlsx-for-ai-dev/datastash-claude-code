# XLI-1303b: `datastash move NAME`. The person types it in the agent's NEW Claude Code session; their typed prompt is the
# say-so (the plugin's person-typed check, as for `datastash remove`), and the folder is where they typed it. The checker signs
# with this computer's login for this name and this folder only, and sends it on the login alone (no folder headers, so
# datastash makes no folder agent here first). There is no CLI verb and no MCP surface. Nothing secret is printed or logged:
# not the prompt, the proof, the verifier, the pickup code or a key.
MOVE_PROMPT_RE = re.compile(r"\s*(?:datastash|dds)\s+move(?:\s+(.*?))?\s*", re.I | re.S)
MOVE_USAGE_LINE = "Not done. Type **dds move NAME** with the agent's name, like **dds move builder**."
MOVE_SIGN_IN_LINE = ("Not done: this computer is not signed in to datastash. Type **dds sync you@email.com** first. "
                     "Nothing was moved.")
MOVE_FAILED_LINE = "Not done: datastash could not be reached. Nothing moved. Try again in a minute."
MOVE_MAIN_LINE = ("Not done: this is your datastash main, and an agent never moves there. Type **dds move NAME** in the "
                  "folder it will work in.")
MOVE_OFF_LINE = "Not done: this folder is off datastash. Type **dds move NAME** in a folder that is on."
MOVE_OLD_SERVER_LINE = "Not moved: datastash is out of date and cannot move agents yet. Nothing moved."
MOVE_BAD_ANSWER_LINE = "Not finished: datastash answered something that is not an agent. Nothing was saved here."
MOVE_KEY_LATE_LINE = ("**{name}** is moved to this computer and folder, but its key could not be fetched yet. It asks again on "
                      "its next call.")
MOVE_DONE_LINE = "**{name}** is moved to this computer and folder; it works here now. The old session is no longer {name}."
MOVE_REFUSED = {  # one plain line each; never the code
    "not_typed": "Not moved: datastash did not take that as typed by you. Type **dds move {name}** yourself in this session.",
    "no_agent": "Not moved: no agent with that name on your account. Check the name, then type **dds move NAME** again.",
    "several_agents": "Not moved: more than one agent has that name{names}. Type **dds move NAME** with its full name.",
    "folder_has_agent": "Not moved: this folder already has an agent that was used. Switch the agent here off first (ask your "
                        "AI to switch it off), then type **dds move {name}** again, or use a new folder.",
    "moves_with_parent": "Not moved: that is a helper; it moves with the agent that started it. Move that agent instead.",
    "proof_needed": "Not moved: that agent is tied to a session proof this move could not carry. Nothing changed.",
    "same_place": "Nothing to move: that agent already works in this folder on this computer.",
    "agent_switched_off": "Not moved: that agent is switched off. Switch it on first, then type **dds move {name}** again.",
    "datastash_sync_needed": "Not moved: this computer needs to sign in again. Type **dds sync you@email.com**, then "
                             "**dds move {name}**.",
    "bad_request": "Not moved: datastash did not understand the move (this plugin or datastash may be out of date). "
                   "Nothing changed.",
}


def move_name_of(text):
    """The agent name in the person's whole prompt `datastash move NAME` (brackets or quotes around it dropped), "usage" for
    one with no usable name, else None. The same rules as remove_name_of."""
    m = MOVE_PROMPT_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 200 else None
    if not m:
        return None
    name = (m.group(1) or "").strip()
    while len(name) >= 2 and name[0] + name[-1] in ('[]', '""', "''", "<>", "“”", "``"):
        name = name[1:-1].strip()
    if not name or len(name) > 64 or "\n" in name or any(unicodedata.category(ch)[0] == "C" for ch in name) \
            or name.lower() in ("agent name", "name", "agent"):
        return "usage"
    return name


def move_prompt(inp, shape, prompt):
    """UserPromptSubmit: the person's whole prompt `datastash move NAME`, handed to the checker (the prompt is not blocked,
    so it reaches the transcript). (line, AI, block) or None."""
    name = move_name_of(prompt)
    if name is None:
        return None
    _drop(_cmd_path(shape[0]))  # an open uninstall question is answered by this
    if name == "usage":
        return MOVE_USAGE_LINE, None, True
    return _move_start(inp, shape, prompt, name)


def _move_start(inp, shape, prompt, name):
    """The move's guards, then the checker for the typed `prompt` (XLI-1504: shared with "put NAME back on dds")."""
    if not login_present():
        return MOVE_SIGN_IN_LINE, None, True
    here = getattr(shape, "cwd", None) or (inp.get("cwd") if isinstance(inp, dict) else None)
    fk = folder_key(here) if isinstance(here, str) and os.path.isdir(here) else None
    if not fk:
        return MOVE_FAILED_LINE, None, True
    try:
        in_main = main_root(fk) is not None or is_main_session(this_session(inp))
    except Exception:  # noqa: BLE001
        in_main = False
    if in_main:
        return MOVE_MAIN_LINE, None, True
    if is_off(fk):
        return MOVE_OFF_LINE, None, True
    if not start_check(shape, "agent_move", prompt, {"name": name}):
        return MOVE_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Moving it here."), False


def _trash_folder_local(s):
    """Move folder agent `s`'s local records (its saved status, DDS marks and cursors) to the datastash trash, so the folder
    starts fresh as the moved agent; never deleted."""
    dest = os.path.join(spare_trash_dir(), f"{s}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
    for t in FOLDER_AGENT_LOCAL:
        p = _fill(t, s)
        if os.path.lexists(p):
            os.makedirs(dest, mode=0o700, exist_ok=True)
            os.rename(p, os.path.join(dest, os.path.basename(p)))


def _move_refusal(e, name):
    code, body = _body_code(e), e.body if isinstance(e.body, dict) else {}
    if e.status == 404 and not code:
        return MOVE_OLD_SERVER_LINE  # a server without the move route
    words = MOVE_REFUSED.get(code)
    if words is None:
        return server_refused(body, f"Not moved: datastash answered HTTP {e.status}. Nothing changed.")
    names = body.get("names")
    shown = ", ".join(show_name(n) for n in names[:5] if isinstance(n, str)) if isinstance(names, list) else ""
    return words.format(name=disp(name), names=f" ({shown})" if shown else "")


def _agent_move(rec, typed_ms):
    name = (rec.get("data") or {}).get("name")
    if not isinstance(name, str) or not name:
        return [MOVE_USAGE_LINE]
    if not login_present():
        return [MOVE_SIGN_IN_LINE]
    here = rec.get("cwd")
    fk = folder_key(here) if isinstance(here, str) and os.path.isdir(here) else None
    if not fk:
        return [MOVE_FAILED_LINE]
    if main_root(fk) is not None:
        return [MOVE_MAIN_LINE]
    if is_off(fk):
        return [MOVE_OFF_LINE]
    verifier = secrets.token_urlsafe(48)  # memory only: a keyed agent's pickup needs it, nothing else does
    agent_proof = secrets.token_urlsafe(32)
    try:
        signed, got = _agent_move_send(rec, typed_ms, name, fk, verifier, agent_proof)
    except ApiError as e:
        log("uninstall", f"move: refused {e.status}")
        return [_move_refusal(e, name)]
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [MOVE_FAILED_LINE]
    if not signed:
        return [MOVE_SIGN_IN_LINE]
    got = got if isinstance(got, dict) else {}
    moved, kind, pick, aid = got.get("name"), got.get("kind"), got.get("pickup_code"), got.get("agent_id")
    if not (isinstance(moved, str) and moved.strip() and len(moved) <= 64 and not re.search(r"[\x00-\x1f\x7f]", moved)
            and slug(moved) and kind in ("folder", "key") and isinstance(aid, str) and re.fullmatch(AGENT_ID_RE, aid)
            and (kind == "folder" or (isinstance(pick, str) and re.fullmatch(r"[A-Za-z0-9_\-]{6,200}", pick)))):
        return [MOVE_BAD_ANSWER_LINE]
    shown = show_name(moved)
    try:
        ensure_dirs()
        if kind == "folder":
            s = computer_agent(fk)["slug"]
            _trash_folder_local(s)
        else:
            s = slug(moved)
            try:
                _fetch_key(s, pick, verifier)
            except SystemExit:  # the pickup was refused: the agent has moved, its key heal asks again
                return [MOVE_KEY_LATE_LINE.format(name=shown)]
            with ConfLock(s):
                c = read_json(conf_path(s), {})
                c["name"], c["agent_id"] = moved, aid.lower()
                c["projects"] = [p for p in (c.get("projects") or []) if p != fk] + [fk]
                write_private(conf_path(s), json.dumps(c, indent=2))
    except OSError as e:
        log("uninstall", f"move: local files not saved ({type(e).__name__})")
        return [MOVE_BAD_ANSWER_LINE]
    finally:
        verifier = pick = agent_proof = None
    log("uninstall", "move: done")
    return [MOVE_DONE_LINE.format(name=shown)]


def agent_move_step(rec, typed_ms):
    """The person's typed `datastash move NAME` (the checker found it): signed by this computer's login itself. Plain
    lines."""
    return [_plain_typed(x) for x in _agent_move(rec, typed_ms)]


# XLI-1417 P1-P3: an agent whose sign-in ended and whose folder a new agent took over. datastash marks it was_here on this
# folder's agent list (x-live XLI-1417 S5); the session start asks once, and the very next typed yes sends the move above.
MOVE_BACK_ASK_LINE = "{name} used to work in this folder. Move it back here? Type yes."


def _move_back_told_path(sid):
    return os.path.join(STATE, f"move-back-told-{sid}")


def move_back_name(call, project, me, sid):
    """The one agent datastash marks was_here for this folder (one ledger_agent_list call, made with `call`), or None:
    none or two, a main folder or session, a folder left off, or already asked in this session."""
    if not (isinstance(sid, str) and re.fullmatch(SID_RE, sid)) or os.path.exists(_move_back_told_path(sid)):
        return None
    if main_root(project) is not None or is_main_session(me) or is_off(folder_key(project)):
        return None
    is_err, got = mcp_tool(call, "ledger_agent_list", {}, timeout=FOLDER_ID_TIMEOUT)
    rows = got.get("agents") if not is_err and isinstance(got, dict) else None
    names = [a["name"] for a in rows or [] if isinstance(a, dict) and a.get("was_here") is True
             and isinstance(a.get("name"), str) and a["name"].strip() and len(a["name"]) <= 64
             and not re.search(r"[\x00-\x1f\x7f]", a["name"])]
    return names[0].strip() if len(names) == 1 else None


def move_back_ask(sid, name):
    """Shown at this session's start: the question stays open for the very next prompt only. The line, or None."""
    try:
        ensure_dirs()
        write_private(_move_back_told_path(sid), "1")
        save_cmd(sid, {"kind": "agent_move_back", "data": {"name": name}, "at": time.time()})
    except OSError:
        return None
    return MOVE_BACK_ASK_LINE.format(name=show_name(name))


def move_back_answer(shape, prompt, rec):
    """The very next prompt after the question: a plain yes sends the move (the checker signs it for this typed yes);
    anything else closes the question and goes on as usual (None)."""
    name = (rec.get("data") or {}).get("name")
    if not yes_answer(prompt) or not isinstance(name, str) or not name:
        return None
    if gate_refused(prompt):  # a yes the person did not type here: nothing starts
        return gate_line(prompt, _GATE.get("route")), None, True
    if not start_check(shape, "agent_move", prompt, {"name": name}):
        return MOVE_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Moving it here."), False
