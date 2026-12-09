def estimate_prompt_context(inp):
    """UserPromptSubmit, last: the person's typed **DDS estimates on** / **off** (handed to the checker, which saves it
    for the account only once the transcript shows the person typed it), their typed "DDS estimate <card>", or a how-long
    or build-list prompt (the rule). None otherwise or in a folder that is off."""
    prompt = inp.get("prompt") if isinstance(inp, dict) else None
    if not isinstance(prompt, str) or off_here(inp):
        return None
    recalc = est_recalc_kind(prompt)
    if recalc is not None:  # XLI-428: the person's typed DDS estimate recalc [since DATE], with the same typed proof
        agent = _own_agent(inp)
        shape = hook_shape(inp)
        if agent is None or shape is None:
            return ("datastash estimates: this folder has no datastash agent, so nothing changed. Tell the person in one "
                    "line to type **/datastash:install** first.")
        if recalc[1] is None:
            return ("datastash estimates: nothing changed. Make no datastash calls and run no command for it. Your whole "
                    "reply is exactly this line: \"" + EST_RECALC_BAD_DATE + "\"")
        if not start_check(shape, EST_RECALC_KIND, prompt, {"agent_id": agent["agent_id"].lower(), "cwd": project_of(inp)}):
            return None
        return ("datastash estimates: the plugin itself does this once it has checked the person typed it. Make no "
                "datastash calls and run no command for it. Your whole reply is exactly this line: \""
                + EST_RECALC_SAYING + "\"")
    kind = est_onoff_kind(prompt)
    if est_off():  # XLI-497: datastash's last answer said estimates are off
        if kind is not None or EST_TYPED_RE.fullmatch(prompt[:2000]):
            return ("datastash estimates: time estimates are off for now. Make no datastash calls and run no command for "
                    "it. Your whole reply is exactly this line: \"" + EST_OFF_LINE + "\"")
        head = prompt[:2000]
        if EST_LIST_RE.search(head) or EST_HOW_LONG_RE.search(head):
            return "datastash estimates: " + EST_OFF_RULE
        return None
    if kind is not None:
        agent = _own_agent(inp)
        shape = hook_shape(inp)
        if agent is None or shape is None:
            return ("datastash estimates: this folder has no datastash agent, so nothing changed. Tell the person in one "
                    "line to type **/datastash:install** first.")
        if not start_check(shape, kind, prompt, {"agent_id": agent["agent_id"].lower()}):
            return None
        return ("datastash estimates: the plugin itself saves this once it has checked the person typed it. Make no "
                "datastash calls and run no command for it. Your whole reply is exactly this line: \""
                + (EST_ON_SAYING if kind == "estimates_on" else EST_OFF_SAYING) + "\"")
    typed = EST_TYPED_RE.fullmatch(prompt[:2000])
    if typed:  # owner 11-27: any card, new or backlog: one best estimate, made fresh if there is none, and its comment
        ids = [x for x in re.split(r"[\s,]+", typed.group(1).strip()) if x]
        return ("datastash estimates: the person asked for an estimate. Run `datastash estimate " + " ".join(ids) +
                "` now and give its lines exactly as printed (never refuse, never explain how), then follow its last "
                "lines, if any." + _est_setup_note(inp))
    head = prompt[:2000]
    if EST_LIST_RE.search(head) or EST_HOW_LONG_RE.search(head):
        return "datastash estimates: " + EST_RULE + _est_setup_note(inp)
    return None


def _est_setup_note(inp):
    """XLI-428: once after this agent's setup changed (Claude Code release, model, plugins, subagents), the line for the
    person; else ""."""
    try:
        agent = _own_agent(inp)
        if agent is None:
            return ""
        tp = inp.get("transcript_path")
        tp = tp if isinstance(tp, str) and _transcript_ok(tp, inp.get("session_id"), cwd=inp.get("cwd")) else None
        if est_setup_changed(agent["agent_id"], est_setup(tp, est_setup_root(project_of(inp), agent))):
            return f" Also tell the person once, in these words: \"{EST_SETUP_CHANGED}\""
    except Exception as e:  # noqa: BLE001  never in the person's way
        log("status", f"estimate setup: {type(e).__name__}")
    return ""


def _est_prompt_note(inp):
    try:
        return estimate_prompt_context(inp)
    except Exception as e:  # noqa: BLE001  never in the person's way
        log("status", f"estimate prompt: {type(e).__name__}")
        return None
