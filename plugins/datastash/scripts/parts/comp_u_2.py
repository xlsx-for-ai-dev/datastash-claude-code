def uninstall_plugin_copies():
    """U6: Claude Code's own `claude plugin uninstall` for every datastash copy this user installed (user, project and local
    scope; never an admin's managed copy), each in that copy's folder. "ok", "skipped" (no `claude` command) or the
    (scope, folder) of the first copy that failed."""
    try:
        entries = installed_entries()[1]
    except Exception:  # noqa: BLE001
        entries = None
    todo = [("user", HOME)]
    for e in entries or []:
        p = e.get("projectPath")
        if e.get("scope") in ("project", "local") and isinstance(p, str) and os.path.isdir(p):
            todo.append((e["scope"], p))
    bad = None
    for scope, cwd in todo:
        rc = _run_claude(["plugin", "uninstall", PLUGIN_ID, "--scope", scope], cwd=cwd)
        if rc == 127:  # no `claude` command: the copies stay; not a failure, but not done (U-NOCLAUDE)
            return "skipped"
        if rc != 0 and (scope != "user" or any(e.get("scope") == "user" for e in entries or [])):
            bad = bad or (scope, cwd)
    return bad or "ok"


def _un_marketplace():
    """U7 (carried from XLI-956 P2b d28d334): `claude plugin marketplace remove datastash`, unless another plugin of it is
    installed or the entry is already gone; with no `claude` command it is skipped. "ok", "skipped" or "failed"."""
    root = claude_plugins_dir()
    plugins = read_json(os.path.join(root, "installed_plugins.json"), {}).get("plugins")
    if isinstance(plugins, dict) and any(k != PLUGIN_ID and k.endswith("@" + MARKETPLACE_NAME) and v for k, v in plugins.items()):
        return "skipped"
    known = read_json(os.path.join(root, "known_marketplaces.json"), None)
    if isinstance(known, dict) and MARKETPLACE_NAME not in known:
        return "skipped"
    rc = _run_claude(["plugin", "marketplace", "remove", MARKETPLACE_NAME])
    return "skipped" if rc == 127 else "ok" if rc == 0 else "failed"


def _un_tombstone():
    """U2, first: the gate's tombstone (format 2: PLUGIN_ROOT and each listed entry's installPath, installedAt, lastUpdated)."""
    rows = read_json(os.path.join(claude_plugins_dir(), "installed_plugins.json"), {}).get("plugins")
    rows = rows.get(PLUGIN_ID) if isinstance(rows, dict) else None
    keep = [{k: r.get(k) for k in ("installPath", "installedAt", "lastUpdated")} for r in rows or [] if isinstance(r, dict)]
    _mark_gone(True, json.dumps({"v": 2, "root": PLUGIN_ROOT, "entries": keep}))
    return "ok"


def uninstall_all_step(rec, typed_ms):
    """The person's own typed yes to the uninstall question (the checker found it). The whole run; plain lines (the Stop
    hook's surface shows no markdown)."""
    return [_plain_typed(x) for x in _uninstall_here_run()]


def _uninstall_here_run():
    """XLI-956: U2-U8, each "do if still needed" (a rerun after a kill ends the same); a failed step stops the run."""
    run = {}
    signed = login_present() or fleet_login() is not None
    _un_tombstone()
    steps = [("stop_programs", lambda: _un_stop_listeners(run)), ("autoupdate", _un_autoupdate)]
    if os.path.exists(mausbot_record_path()):  # XLI-660: only when an install set MausBot bots up
        steps.append(("mausbot", lambda: _un_mausbot(run)))
    for step, fn in steps:
        try:
            got = fn()
        except Exception as e:  # noqa: BLE001  a step that broke is a stopped run, never a traceback
            log("uninstall", f"{step}: {type(e).__name__}")
            got = "failed"
        if got not in ("ok", "skipped"):
            return [UNINSTALL_STOPPED_LINE] + _un_mausbot_lines(run)
    got = uninstall_plugin_copies()
    if got == "skipped":
        return [UNINSTALL_NOCLAUDE_LINE]
    if got != "ok":
        line = UNINSTALL_PLUGIN_STOPPED_LINE
        if got[0] == "user":
            return [line.replace(" --scope {scope}", "").replace(" in {folder}", "")]
        return [line.format(scope=got[0], folder=got[1])]
    if _un_marketplace() == "failed":
        return [UNINSTALL_MARKETPLACE_STOPPED_LINE]
    return ([UNINSTALL_DONE_LINE if signed else UNINSTALL_DONE_OUT_LINE, UNINSTALL_WAIT_LINE]
            + ([UNINSTALL_SKIP_LINE] if run.get("skipped") else []) + _un_mausbot_lines(run))


def _un_mausbot_lines(run):
    """XLI-660: the MausBot step's own line (MausBot did not answer), carried on the run, once."""
    line = run.get("mausbot_line")
    return [x for x in (line if line == MAUSBOT_NO_ANSWER_LINE else None, run.get("mausbot_accounts_line")) if x]


def uninstall_ask(inp, shape, base):
    """The person's typed /datastash:uninstall: U-Q, or U-Q-OUT when this computer has no sign-in. Nothing changes here."""
    save_cmd(shape[0], dict(base, kind="uninstall_all"))
    return (UNINSTALL_QUESTION if login_present() or fleet_login() is not None else UNINSTALL_QUESTION_OUT), None, True


def uninstall_answer(inp, shape, prompt, rec):
    """The person's answer to the uninstall question: their own typed yes goes to the checker; a typed `datastash logout`
    (the hand-off U-Q names) goes on to its own handler; anything else closes the question and changes nothing."""
    sid = shape[0]
    _drop(_cmd_path(sid))
    if (cli_step_phrase(prompt) or (None,))[0] == "logout":
        return None
    if not yes_answer(prompt):
        if NO_RE.fullmatch(prompt or ""):
            return NOTHING_DELETED_LINE, None, True
        return NOTHING_DELETED_LINE, NOTHING_DELETED_AI, False
    if gate_refused(prompt):  # XLI-489: a yes the person did not type here: nothing starts
        return gate_line(prompt, _GATE.get("route")), None, True
    if not start_check(shape, "uninstall_all", prompt, {}):
        return NOTHING_DELETED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line=UNINSTALL_RUN_LINE), False


def account_delete_step(rec, typed_ms):
    """XLI-987: the person's typed `dds delete my account EMAIL` (the checker found it). Plain lines."""
    return [_plain_typed(x) for x in _account_delete(rec, typed_ms)]


def _account_delete(rec, typed_ms):
    data = rec.get("data") or {}
    email, aid, n = data.get("email"), data.get("account_id"), data.get("workbooks")
    parsed = account_delete_parse(rec.get("prompt"))
    if parsed is None or parsed[0] != "ok" or parsed[2] != email or not isinstance(n, int) \
            or not (isinstance(aid, str) and re.fullmatch(GRANT_ID_RE, aid.lower())):
        return [account_delete_line(ACCOUNT_DELETE_W4, parsed[2] if parsed else None)]
    if not login_present():
        return [REMOVE_SIGN_IN_LINE]
    if fleet_login() is not None:
        return [account_delete_line(ACCOUNT_DELETE_W2, email)]
    failed, done = ACCOUNT_DELETE_W7, account_delete_line(ACCOUNT_DELETE_W3, email)
    import uuid
    run_id, secret = str(uuid.uuid4()), secrets.token_urlsafe(32)
    got = None
    try:  # signed and posted in the main file (the key and the token are used only there)
        got = _account_delete_post(email, aid.lower(), parsed[1], rec["pid"], typed_ms, run_id, secret)
    except ApiError as e:
        log("uninstall", f"account delete: refused {e.status}")
        if e.status < 500:
            return [account_delete_refusal(e, email)]
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        pass
    if got == "not_signed_in":
        return [REMOVE_SIGN_IN_LINE]
    if isinstance(got, dict) and got.get("deleted") is True:
        return [done]
    try:  # a 5xx or no answer: the run's own resume once (its secret, no login: the closing account's login is gone)
        got = api_json("POST", ACCOUNT_DELETE_RESUME_PATH, None, body={"run_id": run_id, "secret": secret}, timeout=120)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [failed]
    return [done] if isinstance(got, dict) and got.get("deleted") is True else [failed]


def agent_remove_step(rec, typed_ms):
    """The person's typed `datastash remove NAME` (the checker found it): signed by this computer's login itself. Plain
    lines."""
    return [_plain_typed(x) for x in _agent_remove(rec, typed_ms)]
