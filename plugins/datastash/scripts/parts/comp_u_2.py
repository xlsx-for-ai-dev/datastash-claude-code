def uninstall_plugin_copies():
    """Claude Code's own `claude plugin uninstall` for every datastash copy this user installed (user, project and local
    scope; never an admin's managed copy). "ok", "no_claude" or "failed"."""
    try:
        entries = installed_entries()[1]
    except Exception:  # noqa: BLE001
        entries = None
    todo = [("user", HOME)]
    for e in entries or []:
        p = e.get("projectPath")
        if e.get("scope") in ("project", "local") and isinstance(p, str) and os.path.isdir(p):
            todo.append((e["scope"], p))
    bad = False
    for scope, cwd in todo:
        rc = _run_claude(["plugin", "uninstall", PLUGIN_ID, "--scope", scope], cwd=cwd)
        if rc == 127:
            return "no_claude"
        if rc != 0 and (scope != "user" or any(e.get("scope") == "user" for e in entries or [])):
            bad = True
    return "failed" if bad else "ok"


def _un_count_text(n, one, many):
    return f"{n} {one if n == 1 else many}"


def _un_finishing_lines(run):
    """The "Not finished yet: ... finishing now…" line when this try had to finish a delete datastash had begun (once)."""
    done = run.pop("finishing", None)
    return [UNINSTALL_FINISHING_LINE.format(done=done)] if isinstance(done, str) and done else []


def uninstall_all_step(rec, typed_ms):
    """The person's own typed yes to the uninstall question (the checker found it). The whole run, logged; plain lines
    (the Stop hook's surface shows no markdown)."""
    return [_plain_typed(x) for x in _uninstall_all_run(rec, typed_ms)]


def _uninstall_all_run(rec, typed_ms):
    run = unfinished_uninstall()
    if run is None or not isinstance(run.get("secret"), str):
        import uuid
        run = {"run_id": str(uuid.uuid4()), "secret": secrets.token_urlsafe(32), "started": int(time.time()),
               "steps": [], "counts": {}}
    run.update(state="running", why=None)
    run.pop("refused", None)
    run.pop("finishing", None)  # only this try's own finishing is shown
    run.pop("mausbot_line", None)  # XLI-660: likewise this try's own MausBot line
    _un_save(run)
    log("uninstall", f"run {run['run_id']}: typed yes, {'going on' if run['steps'] else 'start'}")
    got = _un_step(run, "server_delete", lambda: _un_server(run, rec, typed_ms))
    lines = _un_finishing_lines(run)
    if got != "ok":
        run["state"] = "refused" if run.get("refused") else "stopped"
        _un_save(run)
        if lines:  # XLI-511 (1.0.81): the delete began and part of it is done: the truth, then how to finish
            return lines + [run.get("why") or UNINSTALL_AGAIN_LINE.format(done=_un_so_far(None))]
        if run.get("refused") or got in ("not_signed_in", "fleet_login", "not_typed", "datastash_sync_needed"):
            return [run.get("why") or UNINSTALL_SIGN_IN_LINE]
        if got == "unreachable":
            return [UNINSTALL_UNREACHABLE_LINE]
        return [run.get("why") or UNINSTALL_STOPPED_LINE.format(step=UNINSTALL_STEP_NAMES["server_delete"], why=got, done="")]
    steps = [("stop_listeners", _un_stop_listeners), ("autoupdate", _un_autoupdate)]
    if os.path.exists(mausbot_record_path()):  # XLI-660: only when an install set MausBot bots up (before the state goes)
        steps.append(("mausbot", lambda: _un_mausbot(run)))
    for step, fn in steps + [("local_files", _un_local_files), ("plugin_remove", uninstall_plugin_copies)]:
        got = _un_step(run, step, fn)
        if got not in ("ok", "skipped"):
            run["state"] = "stopped"
            _un_save(run)
            why = ("Claude Code's `claude` command was not found; run **claude plugin uninstall datastash@datastash**"
                   if got == "no_claude" else got)
            return lines + [UNINSTALL_STOPPED_LINE.format(step=UNINSTALL_STEP_NAMES[step], why=why,
                                                          done=UNINSTALL_SERVER_DONE)] + _un_mausbot_lines(run)
    _un_step(run, "done", lambda: "ok")
    run["state"] = "done"
    run.pop("secret", None)  # nothing more to tell datastash: the run's secret goes
    run.pop("posted", None)
    _un_save(run)
    c = run.get("counts") or {}
    return lines + [UNINSTALL_ALL_DONE_LINE.format(agents=_un_count_text(c.get("agents", 0), "agent", "agents"),
                                       workbooks=_un_count_text(c.get("workbooks", 0), "workbook", "workbooks"),
                                       rows=_un_count_text(c.get("rows", 0), "row", "rows"))] + _un_mausbot_lines(run)


def _un_mausbot_lines(run):
    """XLI-660: the MausBot step's own line (MausBot did not answer), carried on the run, once."""
    line = run.get("mausbot_line")
    return [line] if line == MAUSBOT_NO_ANSWER_LINE else []


def uninstall_doctor_line():
    """doctor: the last uninstall run here and, for one that stopped, the step it stopped at; None when none ran."""
    run = uninstall_log()
    if run is None:
        return None
    last = next((s for s in reversed(run["steps"]) if isinstance(s, dict) and isinstance(s.get("step"), str)), None)
    if run.get("state") == "done":
        return f"note: uninstall: the last one (run {run['run_id']}) finished; everything was deleted."
    if run.get("state") == "refused":
        res = last.get("result") if isinstance(last, dict) and isinstance(last.get("result"), str) else "refused"
        return f"note: uninstall: run {run['run_id']} changed nothing: datastash refused it ({res})."
    if last is None:
        return f"problem: uninstall: run {run['run_id']} started but no step ran. Fix: type /datastash:uninstall and yes."
    name = UNINSTALL_STEP_NAMES.get(last["step"], last["step"])
    res = last.get("result") if isinstance(last.get("result"), str) else "never ended (a crash or a hang)"
    done = " Everything on datastash is already deleted." if run.get("server") == "deleted" else ""
    return (f"problem: uninstall: run {run['run_id']} stopped while {name} ({res}).{done} "
            "Fix: type /datastash:uninstall and yes to finish it.")


def uninstall_ask(inp, shape, base):
    """The person's typed /datastash:uninstall: the owner's question, word for word (a run that stopped is named first).
    Nothing is deleted here."""
    stopped = unfinished_uninstall()
    if stopped is not None and stopped.get("state") == "refused":
        stopped = None  # datastash kept everything last time: a new try, with the same checks as the first
    if stopped is not None:
        _mark_gone(False)  # the person's own command to finish a stopped run: the plugin may write its steps here again
    if stopped is None:
        if not login_present():
            return UNINSTALL_SIGN_IN_LINE, None, True
        if fleet_login() is not None:
            return UNINSTALL_FLEET_LINE, None, True
    save_cmd(shape[0], dict(base, kind="uninstall_all"))
    head = ""
    if stopped is not None:
        last = next((s for s in reversed(stopped["steps"]) if isinstance(s, dict)), None)
        head = UNINSTALL_RESUME_LINE.format(step=UNINSTALL_STEP_NAMES.get((last or {}).get("step"), "starting"))
    return head + UNINSTALL_QUESTION, None, True


def uninstall_answer(inp, shape, prompt, rec):
    """The person's answer to the uninstall question: their own typed yes goes to the checker; anything else closes the
    question and deletes nothing."""
    sid = shape[0]
    _drop(_cmd_path(sid))
    if not yes_answer(prompt):
        if NO_RE.fullmatch(prompt or ""):
            return NOTHING_DELETED_LINE, None, True
        return NOTHING_DELETED_LINE, NOTHING_DELETED_AI, False
    if gate_refused(prompt):  # XLI-489: a yes the person did not type here: nothing starts
        return gate_line(prompt, _GATE.get("route")), None, True
    if not start_check(shape, "uninstall_all", prompt, {}):
        return NOTHING_DELETED_LINE, None, True
    return None, LOGIN_STEP_AI.format(line=DELETING_LINE), False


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
        got = api_json("POST", UNINSTALL_ALL_RESUME_PATH, None, body={"run_id": run_id, "secret": secret}, timeout=120)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [failed]
    return [done] if isinstance(got, dict) and got.get("deleted") is True else [failed]


def agent_remove_step(rec, typed_ms):
    """The person's typed `datastash remove NAME` (the checker found it): signed by this computer's login itself. Plain
    lines."""
    return [_plain_typed(x) for x in _agent_remove(rec, typed_ms)]
