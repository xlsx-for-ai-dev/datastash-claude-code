def _setup_same(a, b):
    return isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) == b.get(k) for k in
                                                              ("v", "stage", "codes", "plugin", "cc", "os", "shape"))


def setup_state_save(st, s=None):
    """Keep it here (mode 600). True when it differs from the one kept before."""
    prev = read_json(_setup_path(s), None)
    try:
        ensure_dirs()
        write_private(_setup_path(s), json.dumps(st))
    except OSError:
        return False
    return not _setup_same(prev, st)


def setup_for_status(s):
    """The kept setup state for agent s, as the status row's health.setup (only the fixed keys), or None."""
    st = read_json(_setup_path(s), None)
    if not isinstance(st, dict) or st.get("v") != SETUP_STATE_V:
        return None
    codes = [c for c in st.get("codes") or [] if c in SETUP_CODES] if isinstance(st.get("codes"), list) else []
    shape = st.get("shape") if isinstance(st.get("shape"), dict) else {}
    return {"v": SETUP_STATE_V, "stage": st.get("stage") if st.get("stage") in SETUP_STAGES else "installed",
            "codes": codes, "plugin": _setup_word(st.get("plugin")), "cc": _setup_word(st.get("cc")),
            "os": _setup_word(st.get("os")),
            "shape": {k: (shape.get(k) if k == "copies" and isinstance(shape.get(k), int) and not isinstance(shape.get(k), bool)
                          else _setup_word(shape.get(k))) for k in ("signin", "update", "copies")},
            "at": st.get("at") if _num_ok(st.get("at")) else 0}


def setup_state_kick(project, me=None, inp=None, agent=None, deep=False, findings=None):
    """Work out the setup state and keep it here. Returns the state, or None. Never raises (the session start and
    doctor go on whatever this hits). Nothing is sent from here: an old status is never sent again. The kept state goes
    out only inside the agent's own next status (save_own_status, the usual route); until then it stays here and doctor
    shows it."""
    try:
        if agent is not None and is_person(agent):
            agent = None
        st = setup_state(project, me=me, inp=inp, agent=agent, deep=deep, findings=findings)
        a = agent
        if a is None and st["stage"] in ("agent", "key", "synced"):
            a = agent_for(project, me=me)
        setup_state_save(st, a["slug"] if a else None)
        return st
    except (Exception, SystemExit) as e:  # noqa: BLE001
        log("status", f"setup state: {type(e).__name__}")
        return None


def setup_doctor_line(st):
    """doctor's one line: the stage and the codes, each with its short name."""
    if not st:
        return "note: setup state: could not be worked out here."
    codes = "; ".join(f"{c} {SETUP_CODES[c]}" for c in st["codes"]) or "none"
    return (f"note: setup state (codes and versions only; kept here, it goes with this agent's next status): stage {st['stage']}; "
            f"codes: {codes}; datastash {st['plugin']}, Claude Code {st['cc']}, {st['os']}.")
