def folder_install_note(here, typed):
    """XLI-577: the person's typed install on the computer's sign-in: the install note for this folder's agent, signed
    for it with the login's answer key, on the login. The person's line."""
    try:
        signer, reached = _folder_note_signer(here, typed.get("sid"))
        if signer is None:
            return folder_not_found_line(reached, typed.get("sid")) or INSTALL_FAILED_LINE
        lst = _login_list()
        if lst is None:
            return INSTALL_FAILED_LINE
        body = _send_folder_note(signer, lst, "install", [signer[0]], typed)
    except (ApiError, ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return INSTALL_FAILED_LINE
    if not isinstance(body, dict) or body.get("error") or body.get("code"):
        return server_refused(body if isinstance(body, dict) else {}, INSTALL_FAILED_LINE)
    return DONE_LINE


def login_visibility(sid, data, typed):
    """XLI-577: the person's typed "make NAME private|public" on the computer's sign-in (the checker found it): the
    names resolved on the login's list, the note signed for this folder's agent with the login's answer key. Lines."""
    kind, picks, here = data.get("kind"), data.get("picks"), data.get("here")
    if kind not in VIS_KINDS or not isinstance(picks, str) or not isinstance(here, str) or not here:
        return [NO_STEP_LINE]
    try:
        signer, _reached = _folder_note_signer(here, sid)
        lst = _login_list() if signer is not None else None
        if lst is None:
            return [LOGIN_SYNC_FAILED_LINE]
        targets = resolve_picks(picks, lst, None, reserved=False)
        if not isinstance(targets, list) or not targets:
            return [vis_refused_line(picks, lst)]
        targets = sorted(t.lower() for t in targets)
        body = _send_folder_note(signer, lst, kind, targets, typed)
    except ApiError as e:
        return [server_refused(e.body)]
    except (ValueError, urllib.error.URLError, httpclient.HTTPException, OSError):
        return [LOGIN_SYNC_FAILED_LINE]
    return [visibility_result({"kind": kind}, lst, targets, body)]


# XLI-579 (XLI-557 part b): on the computer's sign-in the person's typed dds main marks this session as their main view
# (no agent registered; other sessions in the folder stay its folder agent); dds name NEW names this folder's agent
# (x-live XLI-578 route, action agent_name:NEW); dds private / dds public set this folder's own agent only (the note,
# as 1.0.99 signs it). Keyed agents keep their own paths.
AGENT_NAME_PATH = "/api/v1/device/agent/name"
DDS_MAIN_ACTION = "dds_main"
AGENT_NAME_ACTION = "agent_name"
DDS_NAME_RE = re.compile(r"\s*(?:dds|datastash)\s+name\s+(\S[^\n]{0,63}?)\s*", re.I)
DDS_VIS_RE = re.compile(r"\s*(?:dds|datastash)\s+(private|public)\s*[.!]?\s*", re.I)
ALREADY_SET_UP_LINE = "Already set up."
MAIN_FAILED_LINE = "Not done: datastash could not mark this session as your main view. Type **dds main** again in a minute."
NAME_DONE_LINE = 'This folder\'s agent is named "{name}" now.'
NAME_FAILED_LINE = "Not done: datastash could not be reached. Type it again in a minute."
NO_FOLDER_AGENT_LINE = "Not done: this session is not a folder's agent (it is your main view, or the folder is left off)."
FOLDER_SETTING_UP_LINE = "Setting up this folder now. It will be ready on your next message; nothing to type."
FOLDER_NOT_SET_UP_LINE = ("Nothing was changed: this folder isn't set up yet. It will be on your next message, then type "
                          "it again.")
FOLDER_AGENT_NOT_FOUND_LINE = ("Not done: datastash could not find this folder's own agent, so nothing was changed. "
                               "Type it again in a minute.")


def folder_step_prompt(inp, shape, prompt):
    """UserPromptSubmit on the computer's sign-in: the whole prompt dds main, dds name NEW, dds private or dds public,
    handed to the checker. (line, AI, block) or None (any other prompt, or a keyed agent's session)."""
    if not computer_cred():
        return None
    main, n, v = is_main_phrase(prompt), DDS_NAME_RE.fullmatch(prompt), DDS_VIS_RE.fullmatch(prompt)
    if not (main or n or v) or (not main and _own(inp) is not None):
        return None
    if gate_refused(prompt):
        return gate_line(prompt, _GATE.get("route")), None, True
    if main:
        if main_marked(shape[0]):
            return MAIN_READY, None, True
        kind, data = "dds_main", {}
    else:
        here = project_of(inp)
        if folder_agent_here(here, this_session(inp)) is None:
            return NO_FOLDER_AGENT_LINE, None, True
        kind, data = ("dds_name", {"name": n.group(1).strip(), "here": here}) if n else \
            ("dds_vis", {"kind": v.group(1).lower(), "here": here})
    if not start_check(shape, kind, prompt, data):
        return (MAIN_FAILED_LINE if main else NAME_FAILED_LINE), None, True
    return None, LOGIN_STEP_AI.format(line="Checking."), False
