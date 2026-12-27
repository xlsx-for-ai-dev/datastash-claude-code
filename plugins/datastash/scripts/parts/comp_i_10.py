def command_prompt(inp):
    """UserPromptSubmit: (line for the person or None, AI context or None, block) for the install or uninstall command,
    or for the person's pick after the uninstall list; None for any other prompt."""
    shape, prompt = hook_shape(inp), inp.get("prompt") if isinstance(inp, dict) else None
    if shape is None:
        return None
    sid, tp, pid = shape
    # XLI-511 r2 (L1): the uninstall question is open for the very next prompt only. It is closed here, before anything
    # else runs, so any other prompt (a datastash command too: sync, fleet-key, computers, install, make private/public)
    # closes it and a later yes does nothing.
    open_q = load_cmd(sid)
    back_q = open_q if isinstance(open_q, dict) and open_q.get("kind") == "agent_move_back" else None  # XLI-1417 P2
    open_q = open_q if isinstance(open_q, dict) and open_q.get("kind") in ("uninstall_all", "agent_move_back") else None
    if open_q is not None:
        _drop(_cmd_path(sid))
        open_q = None if back_q else open_q
    if not isinstance(prompt, str) or len(prompt) > 4000:
        return None
    if back_q is not None:  # XLI-1417 P2: the move-back question's answer, before any other step
        got = move_back_answer(shape, prompt, back_q)
        if got is not None:
            return got
    base = {"sid": sid, "tp": tp, "pid": pid, "prompt": prompt, "at": time.time()}
    got = login_step_prompt(inp, shape, prompt)  # card 1: `datastash sync <email>` / `datastash sync <code>`
    if got is not None:
        return got
    got = fleet_step_prompt(inp, shape, prompt)  # XLI-419: `datastash fleet-key create|list|revoke ...`
    if got is not None:
        return got
    got = computer_step_prompt(inp, shape, prompt)  # XLI-419: `datastash computers` / `datastash computer remove NAME`
    if got is not None:
        return got
    got = remove_prompt(inp, shape, prompt)  # XLI-511: `datastash remove NAME`
    if got is not None:
        return got
    got = move_prompt(inp, shape, prompt)  # XLI-1303b: `datastash move NAME`
    if got is not None:
        return got
    got = account_delete_prompt(inp, shape, prompt)  # XLI-987: `dds delete my account EMAIL`
    if got is not None:
        return got
    got = folder_step_prompt(inp, shape, prompt)  # XLI-579: dds main, dds name NEW, dds private|public
    if got is not None:
        return got
    m = UNINSTALL_RE.fullmatch(prompt)
    email = install_email_of(prompt)  # XLI-470: an email after the install command is a sign-in, never a name
    if email in EXAMPLE_EMAILS:  # XLI-470: the example address: one line, nothing installed, started or sent
        return EXAMPLE_EMAIL_LINE, None, True
    if email is not None:
        _mark_gone(False)  # the person's own install: the plugin may set itself up here again
        if not_signed_in(_own(inp)):  # the email sign-in's first step, exactly as `datastash sync <email>` starts it
            if not start_check(shape, "install_email", prompt, {"email": email}):
                return INSTALL_FAILED_LINE, None, True
            hours_kick()  # XLI-492: the code installs; the onboarding's hours line is counted meanwhile
            return ASKING_CODE_LINE, LOGIN_SHOWN_AI.format(line=ASKING_CODE_LINE), False
        line, ai, block = _install_prompt(inp, shape, base)  # signed in already: the install alone
        if line == with_mcp_note(SIGN_IN_FIRST_LINE):  # XLI-605: a re-locked or revoked sign-in: only the sign-in line
            return line, ai, block
        if line:  # XLI-492: the Done line's first line, then the onboarding lines under it
            head, nl, rest = line.partition("\n")
            line = f"{head} {ALREADY_SIGNED_IN_LINE}{nl}{rest}"
            if not block:  # XLI-530 item 2: the note names the line as shown
                ai = LOGIN_SHOWN_AI.format(line=_plain_typed(line))
        return (line or ALREADY_SIGNED_IN_LINE), ai, block
    im = INSTALL_RE.fullmatch(prompt)
    if im and im.group(1) is not None:  # XLI-470: not an email: one line, nothing done (never a name)
        return INSTALL_EMAIL_ONLY_LINE, None, True
    if im:
        return _install_prompt(inp, shape, base)
    if m:  # XLI-511 (owner 11-30): the one question, word for word; never a list of agents or names
        return uninstall_ask(inp, shape, base)
    v = VISIBILITY_RE.fullmatch(prompt)
    if v and _own(inp) is not None:
        toks, _ = pick_tokens(v.group(1))  # "make this private" alone stays an ordinary prompt; mixed is refused later
        if toks and not (len(toks) == 1 and not toks[0][1] and toks[0][0].casefold() in _RESERVED):
            kind = v.group(2).lower()
            if gate_refused(prompt):  # XLI-489: make private / public only from the person's own typing
                return gate_line(prompt, _GATE.get("route")), None, True
            save_cmd(sid, dict(base, kind=kind, picks=v.group(1)))
            return None, VIS_AI.format(kind=kind), False
    if v and _own(inp) is None and folder_agent_here(project_of(inp), this_session(inp)) is not None:
        # XLI-577: on the computer's sign-in the plugin sends it itself, signed for this folder's agent (the checker)
        toks, _ = pick_tokens(v.group(1))
        if toks and not (len(toks) == 1 and not toks[0][1] and toks[0][0].casefold() in _RESERVED):
            if gate_refused(prompt):
                return gate_line(prompt, _GATE.get("route")), None, True
            if start_check(shape, "login_vis", prompt, {"kind": v.group(2).lower(), "picks": v.group(1),
                                                         "here": project_of(inp)}):
                return None, LOGIN_STEP_AI.format(line="Checking."), False
    if open_q is not None:
        return uninstall_answer(inp, shape, prompt, open_q)  # XLI-511: the person's answer to the uninstall question
    rec = load_cmd(sid)
    if rec and rec.get("kind") == "uninstall" and rec.get("confirm") is not None:
        # 1.0.11 stored-name HIGH: the step "all" opened. Only "remove all N" goes ahead (signed later as the person's
        # own typed prompt, like any pick); any other reply closes the step and removes nothing. No name parsing here.
        if not all_confirmed(prompt, rec):
            _drop(_cmd_path(sid))
            if re.match(r"\s*remove\s+all\b", prompt, re.I):  # a confirm typed wrong: refused, as before
                return _pick_shown(sid, ALL_NOT_CONFIRMED_LINE)
            return PICK_CLOSED_LINE, PICK_CLOSED_AI, False  # XLI-509 D2: any other prompt goes on as usual
        save_cmd(sid, dict(rec, **base, targets=list(rec["confirm"]["ids"]), confirm=None))
        return _login_uninstall_step(shape, prompt) if rec.get("rest") else (None, UNINSTALL_NOTE_AI.format(list=""), False)
    if not rec or rec.get("kind") != "uninstall" or rec.get("picks") or not isinstance(rec.get("list"), dict):
        return None
    own = _own(inp)
    if pick_cancel(prompt):  # XLI-509 D2: "cancel", "never mind": closed, and the prompt goes on as usual
        _drop(_cmd_path(sid))
        return PICK_CLOSED_LINE, PICK_CLOSED_AI, False
    got = resolve_picks(prompt, rec["list"], own["agent_id"].lower() if own else None)
    if got == "none" or (got is None and not names_line(prompt, rec["list"])):
        _drop(_cmd_path(sid))  # XLI-509 D2: a sentence is never a pick: closed, and the prompt goes on as usual
        return PICK_CLOSED_LINE, PICK_CLOSED_AI, False
    if got == "confirm":  # "all" alone: show every agent, remove nothing yet
        save_cmd(sid, dict(rec, at=time.time(), confirm=all_confirm(rec["list"])))
        return _pick_shown(sid, all_confirm_lines(rec["list"]))
    if got is None:
        return _pick_shown(sid, pick_refused_line(prompt, rec["list"], own["agent_id"].lower() if own else None))
    save_cmd(sid, dict(rec, **base, targets=got))
    return _login_uninstall_step(shape, prompt) if rec.get("rest") else (None, UNINSTALL_NOTE_AI.format(list=""), False)


def _pick_shown(sid, line):
    """XLI-509 D7: a blocked uninstall pick line (a refusal, the "all" confirm list): the person sees it now, and the
    model with the next prompt (no model turn runs on a blocked prompt)."""
    try:
        remember_pick(sid, _plain_typed(line) if isinstance(line, str) else line)
    except Exception:  # noqa: BLE001  never in the person's way
        pass
    return line, None, True
