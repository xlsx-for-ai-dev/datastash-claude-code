FOLDER_AGENT_LOCAL = ("{st}/agent-{s}.json", "{st}/status-sent-{s}.json", "{st}/status-written-{s}",
                      "{st}/status-out-{s}.json", "{st}/status-snap-{s}.json", "{st}/status-reminded-{s}",
                      "{st}/dds-tab-{s}.json", "{st}/dds-{s}.json", "{st}/dds-seen-{s}.json",
                      "{st}/agent-{s}.mausbot-bridge.lock")  # XLI-653: the bot's bridge entry (pid, start, bot, slug)


def forget_folder_agents_here(*names):
    """XLI-556 (server #607): after the person's typed remove, the removed folder agent's local records on this computer
    (the listener's cursor, its saved status, its DDS marks) are MOVED to the datastash trash, so the folder's new agent
    starts fresh (its first status is seeded again). Its listener lock stays (a running listener goes on, as the new
    agent). The folders are this computer's session records' folders whose name, or datastash's label of it
    ("FOLDER · COMPUTER"), is a name given. The folders moved for."""
    want = {_fold(n) for n in names if isinstance(n, str) and n.strip()}
    folders = set()
    for f in os.listdir(STATE) if os.path.isdir(STATE) else []:
        if not (f.startswith(COMPUTER_SESSIONS) and f.endswith(".json")):
            continue
        rec = read_json(os.path.join(STATE, f), None)
        folder = rec.get("folder") if isinstance(rec, dict) else None
        if not (isinstance(folder, str) and os.path.isabs(folder)):
            continue
        fk = folder_key(folder) if os.path.isdir(folder) else os.path.realpath(folder)
        base = _fold(os.path.basename(fk or ""))
        if base and any(w == base or w.startswith(base + _fold(LABEL_JOIN)) for w in want):
            folders.add(fk)
    stop_mausbot_bridges({computer_agent(fk)["slug"] for fk in folders})  # XLI-653: a removed bot is never woken
    for fk in sorted(folders):
        s = computer_agent(fk)["slug"]
        dest = os.path.join(spare_trash_dir(), f"{s}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
        for t in FOLDER_AGENT_LOCAL:
            p = _fill(t, s)
            if os.path.lexists(p):
                os.makedirs(dest, mode=0o700, exist_ok=True)
                os.rename(p, os.path.join(dest, os.path.basename(p)))  # same disk: a move, never a delete
    return sorted(folders)


def remove_prompt(inp, shape, prompt):
    """UserPromptSubmit: the person's whole prompt `datastash remove NAME`, handed to the checker. (line, AI, block) or
    None."""
    name = remove_name_of(prompt)
    if name is None:
        return None
    _drop(_cmd_path(shape[0]))  # an open uninstall question is answered by this
    if name == "usage":
        return REMOVE_USAGE_LINE, None, True
    if not login_present() or fleet_login() is not None:
        return REMOVE_SIGN_IN_LINE, None, True
    if not start_check(shape, "agent_remove", prompt, {"name": name}):
        return REMOVE_FAILED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line="Removing it."), False


def account_delete_prompt(inp, shape, prompt):
    """XLI-987, UserPromptSubmit: the person's whole prompt `dds delete my account EMAIL`. One count_only call (short
    timeout), then W1; the prompt is NOT blocked (a blocked prompt never reaches the transcript, so the checker could not
    find it). (line, AI, block) or None."""
    got = account_delete_parse(prompt)
    if got is None:
        return None
    _drop(_cmd_path(shape[0]))  # an open uninstall question is answered by this
    why, _clean, email = got
    if not login_present():
        return REMOVE_SIGN_IN_LINE, None, True
    if fleet_login() is not None:
        return account_delete_line(ACCOUNT_DELETE_W2, email), None, True
    if why == "ascii":
        return ACCOUNT_DELETE_W6, None, True
    if why != "ok":
        return account_delete_line(ACCOUNT_DELETE_W4), None, True
    if email in EXAMPLE_EMAILS:
        return EXAMPLE_EMAIL_LINE, None, True
    if gate_refused(prompt):
        return gate_line(prompt, _GATE.get("route")), None, True
    failed = ACCOUNT_DELETE_W7
    try:
        counted = _account_delete_count(email)  # in the main file: the login's token is used only there
    except ApiError as e:
        return account_delete_refusal(e, email), None, True
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return failed, None, True
    aid = counted.get("account_id") if isinstance(counted, dict) else None
    n = counted.get("workbooks") if isinstance(counted, dict) else None
    if not (isinstance(aid, str) and re.fullmatch(GRANT_ID_RE, aid.lower()) and isinstance(n, int)
            and not isinstance(n, bool) and n >= 0):
        return failed, None, True
    if not start_check(shape, "account_delete", prompt, {"email": email, "account_id": aid.lower(), "workbooks": n}):
        return ACCOUNT_DELETE_NOT_STARTED_LINE.format(email=email), None, True
    line = account_delete_line(ACCOUNT_DELETE_W1, email, _un_count_text(n, "workbook", "workbooks"))
    return line, LOGIN_SHOWN_AI.format(line=line), False
