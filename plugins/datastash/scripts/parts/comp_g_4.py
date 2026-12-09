def ab_kind(prompt):
    if not isinstance(prompt, str) or len(prompt) > 60:
        return None
    if AB_OFF_RE.fullmatch(prompt):
        return "dds_ab_off"
    if AB_ON_RE.fullmatch(prompt):
        return "dds_ab_on"
    return None


def ab_prompt_context(inp):
    """The prompt hook's note for the person's typed **datastash dds off for a day** / **datastash dds on**, or None.
    Nothing changes here: the checker sets it once the transcript shows the person typed it."""
    prompt = inp.get("prompt") if isinstance(inp, dict) else None
    kind = ab_kind(prompt)
    if kind is None or off_here(inp):
        return None
    agent = _own_agent(inp) or folder_agent_here(project_of(inp), this_session(inp))  # XLI-576: or this folder's agent
    shape = hook_shape(inp)
    if agent is None or shape is None:
        return ("datastash dds: nothing changed. Make no datastash calls and run no command for it. Your whole reply is "
                "exactly this line: \"" + (AB_NO_AGENT if agent is None else AB_NOT_READ) + "\"")
    data = {"slug": agent["slug"]}
    if isinstance(agent.get("computer"), str):
        data["folder"] = agent["computer"]
    if not start_check(shape, kind, prompt, data):
        return None
    return ("datastash dds: the plugin itself does this once it has checked the person typed it. Make no datastash calls "
            "and run no command for it. Your whole reply is exactly this line: \""
            + (AB_OFF_SAYING if kind == "dds_ab_off" else AB_ON_SAYING) + "\"")


def ab_typed(rec, now=None):
    """The checker, after the person's own typed A/B phrase (their typed entry, fresh, used once): the switch for the
    agent of the session it was typed in. The line for the person."""
    kind = rec.get("kind")
    d = rec.get("data") if isinstance(rec.get("data"), dict) else {}
    s = d.get("slug")
    if kind not in AB_KINDS or ab_kind(rec.get("prompt")) != kind or not isinstance(s, str) \
            or not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", s):
        return []
    agent = read_json(conf_path(s), None)
    fk = d.get("folder")
    if not agent and isinstance(fk, str) and computer_cred() and computer_agent(fk)["slug"] == s:
        agent = computer_agent(fk)  # XLI-576: the folder agent of the session it was typed in (computer's sign-in)
    if not agent or is_person(dict(agent, slug=s)):
        return [AB_NO_AGENT]
    name = disp(agent.get("name") or s)
    changed, until = _ab_set(s, kind == "dds_ab_on", now)
    log(s, f"dds a/b: wake-ups {'on' if kind == 'dds_ab_on' else 'off'} ({'changed' if changed else 'unchanged'}), "
           "typed by the person")
    if kind == "dds_ab_off":
        return [(AB_OFF_DONE if changed else AB_OFF_ALREADY).format(agent=name, until=_mdh(until))]
    return [(AB_ON_DONE if changed else AB_ON_ALREADY).format(agent=name)]
